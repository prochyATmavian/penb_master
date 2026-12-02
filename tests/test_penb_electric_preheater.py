"""Current water-store equation with causal electric backup/PV/battery."""
import math
import pytest
from backend import penb_thermal_store_project as project
from test_penb_thermal_store_project import main_context


@pytest.mark.parametrize('battery,cop',[(False,1.),(True,3.)])
def test_electric_dhw_and_surplus_preheater_share_physical_hour_once(battery,cop,record_property):
    cfg,services,thermal,calculator=main_context(battery)
    cfg.hot_water.generator.carrier='electricity'
    cfg.hot_water.generator.kind='heat_pump' if cop>1 else 'resistance'
    cfg.hot_water.generator.performance=cop
    cfg.hot_water.generator.auxiliary_input=None
    cfg.hot_water.generator.auxiliary_active_w=13.6
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    original=project.digest(services)
    result,context=project.calculate_main(thermal,services,cfg,calculator,with_context=True)
    record=result['photovoltaic_thermal_store']
    control=record['causal_electric_DHW_control']
    assert control['maximum_joint_state_residual']<1e-8
    assert record['totals']['heater_ac_kwh']>0
    source=project._pre_PV_source_operands(context['residual_parent_systems'])
    loss=(cfg.hot_water.storage_l*cfg.hot_water.storage_loss_wh_l_day+
          cfg.hot_water.pipe_length_m*cfg.hot_water.pipe_loss_wh_m_day)/24000
    for i,row in enumerate(record['hourly']):
        need=sum(record['original_useful_dhw_by_zone_kwh'][z][i] for z in services['zones'])
        residual=need+loss-row['preheat_delivered_kwh']
        expected=residual/cop+(.0136 if residual>1e-9 else 0.)
        assert source['epb_electricity_kwh']['dhw'][i]==pytest.approx(expected,abs=1e-8)
        assert row['heater_ac_kwh']<=cfg.pv.thermal_preheater.heater_ac_power_kw+1e-10
    physical=(result['photovoltaic_battery_subsystem']['input']['physical'] if battery
              else result['photovoltaic_accounting']['input'])
    assert sum(physical['epb_electricity_kwh']['dhw'])==pytest.approx(
        sum(source['epb_electricity_kwh']['dhw'])+record['totals']['heater_ac_kwh'])
    assert sum(v['dhw_generator_input_kwh'] for v in result['zones'].values())==pytest.approx(
        control['downstream_generator_input_kwh'])
    assert result['maximum_carrier_use_balance_error_kwh']<1e-8
    assert project.digest(services)==original
    assert record['actual_dhw_l']=={z:s['dhw_l'] for z,s in services['zones'].items()}
    assert record['actual_dhw_zone_source_allocation']['source_carrier']=='electricity'
    assert sum(m['delivered_kwh'] for m in result['monthly'])==pytest.approx(result['annual_delivered_kwh'])
    # Both references use their own source/control, without the actual PV tank.
    for purpose in ('classification','requirement'):
        reference=calculator(thermal,services,cfg,reference=True,reference_purpose=purpose)
        assert 'photovoltaic_thermal_store' not in reference
        assert all(row['immersion_kwh']==0 for row in reference['hourly'])
    from backend import penb_protocol_acceptance as protocol
    from test_penb_protocol_acceptance import result as document_fixture
    report=document_fixture()
    report['cases']['actual']['systems']=result
    tables=protocol.energy_tables(report)
    assert tables['B']['total_mwh']*1000==pytest.approx(result['annual_delivered_kwh'])
    assert tables['C']['total_mwh']*1000==pytest.approx(result['annual_nonrenewable_primary_kwh'])
    record_property('hours_checked',8760)
    record_property('heater_ac_kwh',record['totals']['heater_ac_kwh'])
    record_property('generator_kwh',control['downstream_generator_input_kwh'])
    record_property('primary_kwh',result['annual_nonrenewable_primary_kwh'])


@pytest.mark.parametrize('carrier,kind,factor',[('fuel_oil','boiler',.86),('district_other','district',.93)])
def test_same_thermal_contract_handles_other_carriers_and_stops_backup_auxiliary(carrier,kind,factor):
    cfg,services,thermal,calculator=main_context(False)
    cfg.hot_water.generator.kind=kind;cfg.hot_water.generator.carrier=carrier
    cfg.hot_water.generator.performance=factor
    cfg.hot_water.generator.auxiliary_input=None;cfg.hot_water.generator.auxiliary_active_w=13.6
    cfg.hot_water.storage_l=0.;cfg.hot_water.pipe_length_m=0.
    cfg.pv.thermal_preheater.store.heat_loss_w_k=0.
    services['pv_irradiation_w_m2']=[1000.]*8760
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    result,trace=project.calculate_main(thermal,services,cfg,calculator,with_context=True)
    record=result['photovoltaic_thermal_store'];source=project._pre_PV_source_operands(trace['residual_parent_systems'])
    assert record['causal_DHW_control']['source_carrier']==carrier
    for i,row in enumerate(record['hourly']):
        need=sum(q[i]for q in record['original_useful_dhw_by_zone_kwh'].values())
        residual=need-row['preheat_delivered_kwh']
        assert source['other_carriers_kwh'][carrier]['dhw'][i]==pytest.approx(residual/factor,abs=1e-8)
        assert source['epb_electricity_kwh']['dhw'][i]==pytest.approx(.0136 if residual>1e-9 else 0.)
    assert sum(source['epb_electricity_kwh']['dhw'])==pytest.approx(0.,abs=1e-8)
    assert record['actual_dhw_zone_source_allocation']['source_carrier']==carrier
    assert result['maximum_carrier_use_balance_error_kwh']<1e-8


def test_non_electric_response_converts_declared_HHV_to_LHV_once():
    from types import SimpleNamespace
    from backend.penb_assessment_models import Generator
    from backend import penb_electric_preheater
    g=Generator(kind='boiler',carrier='fuel_oil',performance=.9,auxiliary_active_w=13.6,
        fuel_energy_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.06)
    water=SimpleNamespace(generator=g,storage_l=0.,storage_loss_wh_l_day=0.,
        pipe_length_m=0.,pipe_loss_wh_m_day=0.,shared_detailed_scope=None)
    cfg=SimpleNamespace(hot_water=water,dhw_distribution=None,zones={})
    response=penb_electric_preheater.response(cfg,[1.]*8760)
    fuel,aux=response(0,.25)
    assert fuel==pytest.approx(.75/.9/1.06)and aux==.0136
