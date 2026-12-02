"""Printed Eq59/60 and sourced calendars are distinct electric inputs."""
from copy import deepcopy
import pytest
from backend import penb_solar_auxiliary as aux, penb_solar_thermal_hourly as solar
from test_penb_solar_thermal_hourly import spec


def choice(method,n=2):
    raw=dict(method=method,source_basis=spec().source_basis)
    if method=='documented_operating_calendar':
        raw.update(pump_runtime_h=[.5,0.]*(n//2),controller_runtime_h=[1.]*n)
    return aux.Accounting.model_validate(raw)


def rows():
    return [dict(accepted_solar_kwh=.4,collector_kwh=.5,loop_loss_kwh=.1,
                 pump_runtime_h=.5,pump_kwh=.01,controller_kwh=.001),
            dict(accepted_solar_kwh=0.,collector_kwh=0.,loop_loss_kwh=0.,
                 pump_runtime_h=0.,pump_kwh=0.,controller_kwh=.001)]


@pytest.mark.parametrize('method,expected,delta',[
    ('printed_EN15316-4-3_Eq59_60',[0.,.02],0.),
    ('documented_operating_calendar',[.01,0.],.01)])
def test_explicit_auxiliary_selection_reproduces_source_equations(method,expected,delta):
    collector=spec().collector;collector.auxiliary_accounting=choice(method)
    series=rows();aux.apply(collector,series)
    assert [r['pump_kwh'] for r in series]==pytest.approx(expected)
    assert [r['pump_runtime_h'] for r in series]==[.5,0.]
    audit=solar.auxiliary_equation_comparison(collector,series)
    assert audit['applied_basis']==method
    assert audit['printed_minus_applied_kwh']==pytest.approx(delta)
    assert audit['printed_comparison_used_for_delivered_energy']==(method=='printed_EN15316-4-3_Eq59_60')
    with pytest.raises(ValueError,match='podruhé'):aux.apply(collector,series)
    series[0]['pump_kwh']+=.001
    with pytest.raises(ArithmeticError,match='zdrojovému postupu'):
        solar.auxiliary_equation_comparison(collector,series)


@pytest.mark.parametrize('fault',['missing','one_only','wrong_length','over_hour','not_selected'])
def test_auxiliary_calendar_requires_own_complete_source(fault):
    raw=choice('documented_operating_calendar').model_dump(mode='json')
    if fault=='missing':raw.pop('source_basis')
    if fault=='one_only':raw.pop('controller_runtime_h')
    if fault=='wrong_length':raw['controller_runtime_h']=[1.]
    if fault=='over_hour':raw['pump_runtime_h'][0]=1.1
    if fault=='not_selected':raw['method']='printed_EN15316-4-3_Eq59_60'
    with pytest.raises(ValueError):aux.Accounting.model_validate(raw)


def test_calendar_cannot_shift_an_annual_input_into_a_shorter_component():
    collector=spec().collector;collector.auxiliary_accounting=choice('documented_operating_calendar',4)
    with pytest.raises(ValueError,match='počtu kroků'):aux.apply(collector,rows())
    collector.auxiliary_accounting=choice('documented_operating_calendar')
    short=rows();short[0]['duration_h']=.25
    with pytest.raises(ValueError,match='délku kroku'):aux.apply(collector,short)


@pytest.mark.parametrize('method',['printed_EN15316-4-3_Eq59_60','documented_operating_calendar'])
def test_standalone_auxiliary_choice_preserves_the_physical_heat_balance(method):
    s=spec();s.cold_start_boundary_basis=s.source_basis
    h=[.1]*4;w=[.1]*4;ir=[800.,0.]*2;ta=[10.]*4
    before=solar.calculate(s,h,w,ir,ta)
    s.collector.auxiliary_accounting=choice(method,4)
    after=solar.calculate(s,h,w,ir,ta)
    assert after['final_layer_temperatures_c']==before['final_layer_temperatures_c']
    for key in ['heating_kwh','dhw_kwh','accepted_solar_kwh','store_loss_kwh','storage_change_kwh']:
        assert after['annual'][key]==before['annual'][key]
    aux.validate(s.collector,after['hourly'])


def test_collector_project_shading_choice_does_not_claim_a_national_default():
    from backend import penb_solar_thermal_main as main,penb_workflow
    from backend.penb_assessment_models import Assessment
    from backend.penb_solar_weather import DistantShading
    from test_penb_solar_thermal_main import document_with_solar
    doc,s=document_with_solar()
    cfg=Assessment.model_validate(main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    s.collector.distant_shading=DistantShading(method='iso52010_distant_method1',source_basis=s.source_basis,
        surface_base_height_m=0,surface_vertical_height_m=2,
        skyline=[dict(upper_azimuth_deg=360.,obstacle_height_m=1,horizontal_distance_m=10)])
    s.collector.distant_shading_selection_basis=s.source_basis
    source=main.context(cfg,s)['source']['distant_shading']
    assert source['project_method_choice_verified']
    assert not source['czech_method_choice_verified']
    assert source['project_method_choice_basis']==s.source_basis.model_dump(mode='json')
    s.collector.distant_shading=None
    with pytest.raises(ValueError,match='obzor kolektoru'):solar.Collector.model_validate(s.collector.model_dump(mode='json'))


@pytest.mark.parametrize('method',['printed_EN15316-4-3_Eq59_60','documented_operating_calendar'])
def test_selected_auxiliary_reaches_annual_module6_once(method,record_property):
    from backend import penb_solar_thermal_services as services
    from test_penb_solar_shared_store import system
    from test_penb_solar_electric_composition import prepared
    cfg,meta,thermal=prepared(False);s=system(8760)
    s.collector.auxiliary_accounting=choice(method,8760)
    ctx=dict(system=s,irradiance=[200.,0.]*4380,outdoor=[10.]*8760,
             source=dict(SYNTHETIC_PORTS=True,no_legal_building_acceptance=True))
    before=deepcopy(meta)
    out=services.calculate(thermal,meta,cfg,solar_context=ctx)
    book=out['solar_thermal'];a=book['annual'];series=book['hourly']
    pump=controller=0.
    for i,row in enumerate(series):
        expected=(.02 if row['collector_kwh']-row['loop_loss_kwh']==0. else 0.) if method.startswith('printed_') else (.01 if not i%2 else 0.)
        assert row['pump_kwh']==pytest.approx(expected)
        assert row['controller_kwh']==pytest.approx(.001)
        assert row['auxiliary_input']['physical_pump_kwh']==pytest.approx(.02*row['pump_runtime_h'])
        pump+=expected;controller+=.001
    assert a['pump_kwh']==pytest.approx(pump)
    assert a['controller_kwh']==pytest.approx(controller)
    pre=out['photovoltaic_accounting']['input']['epb_electricity_kwh']
    assert sum(pre['dhw'])==pytest.approx(a['resistance_input_kwh']+pump+controller,abs=1e-7)
    assert out['maximum_carrier_use_balance_error_kwh']<1e-9
    assert meta==before
    record_property('hours_checked',8760)
    record_property('pump_kwh',pump)
    record_property('controller_kwh',controller)
