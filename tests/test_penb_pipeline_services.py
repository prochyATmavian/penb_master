"""Independent review of the opt-in cooling hook before carrier/PV accounting."""
import ast
from copy import deepcopy
from fractions import Fraction as F
import hashlib
from pathlib import Path

import pytest

from backend import epb_building,penb_pipeline_services as services_hook
from backend import penb_pipeline_coupling as coupling_hook,penb_pipeline_technologies as cooling
from backend import penb_systems as closed,penb_assessment_calc as closed_coupling
from backend.penb_assessment_models import Generator,HotWater,Photovoltaic
from test_penb_assessment import service_fixture
from test_penb_pipeline_technologies import native_case,profile,basis


@pytest.mark.parametrize('variant',['baseline','gas_dhw','heatpump_pv','gas_dhw_pv','classification','requirement'])
def test_omitted_cooling_is_exact_unchanged_8760_original_accounting(variant):
    cfg,services,thermal=service_fixture()
    for i,row in enumerate(thermal['hourly']):row['zones']['z']['power_w']=float([1000,500,0,-250][i%4])
    if 'gas_dhw' in variant:
        cfg.heating=Generator(kind='boiler',carrier='gas',performance=.94,distribution_efficiency=.91,
            emission_efficiency=.89,auxiliary_active_w=13.)
        cfg.hot_water=HotWater(storage_l=100.,storage_loss_wh_l_day=2.,pipe_length_m=3.,
            generator=Generator(kind='boiler',carrier='gas',performance=.88,
                distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=3.))
        services['zones']['z']['dhw_l']=[0. if i%24<7 else 1. for i in range(8760)]
    if 'pv' in variant:
        cfg.pv=Photovoltaic(capacity_kwp=1.,performance_ratio=.95)
        services['pv_irradiation_w_m2']=[600. if i%24 in (10,11,12,13) else 0. for i in range(8760)]
    reference=variant in ('classification','requirement')
    purpose=variant if reference else None
    before=(cfg.model_dump_json(),deepcopy(services),deepcopy(thermal))
    expected=closed.calculate(thermal,services,cfg,reference=reference,reference_purpose=purpose)
    actual=services_hook.calculate(thermal,services,cfg,reference=reference,reference_purpose=purpose)
    assert actual==expected
    assert len(actual['hourly'])==8760
    assert (cfg.model_dump_json(),services,thermal)==before


def test_no_cooling_path_really_delegates_to_the_closed_function(monkeypatch):
    sentinel=object();seen=[]
    cfg,services,thermal=service_fixture()
    def calculate(*args,**kwargs):seen.append((args,kwargs));return sentinel
    monkeypatch.setattr(closed,'calculate',calculate)
    assert services_hook.calculate(thermal,services,cfg) is sentinel
    assert seen==[((thermal,services,cfg),dict(reference=False,reference_purpose=None))]


def _function(path,name):
    return next(node for node in ast.parse(Path(path).read_text()).body if isinstance(node,ast.FunctionDef) and node.name==name)


def _carrier_weighting_body(fn):
    body=deepcopy(fn.body)
    def named_assignment(node,name):
        return isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in node.targets)
    # The source composers now intentionally implement different services.
    # Protect the common carrier/primary-weighting operator, rather than
    # assert that the entire upstream composer is still a copied function.
    # Numerical route and source tests above/below cover the complete books.
    start=next(i for i,node in enumerate(body) if named_assignment(node,'carriers'))
    stop=next(i for i,node in enumerate(body) if named_assignment(node,'recover'))
    return ast.dump(ast.Module(body=body[start:stop],type_ignores=[]),include_attributes=False)


def test_AST_common_carrier_weighting_has_no_drift_from_closed_operator():
    original=_function('backend/penb_systems.py','calculate')
    selected=_function('backend/penb_pipeline_services.py','_with_cooling')
    assert _carrier_weighting_body(original)==_carrier_weighting_body(selected)


def test_AST_fixed_point_recovery_math_has_no_drift_from_closed_operator():
    # The public closed entry point now delegates to emitter-specific paths.
    # Compare the common convergence operator at its actual implementation.
    original=_function('backend/penb_assessment_calc.py','_coupled_systems_legacy')
    selected=_function('backend/penb_pipeline_coupling.py','coupled_systems')
    def kernel(fn):
        loop=next(n for n in fn.body if isinstance(n,ast.For))
        def assignment(key):
            return next(n for n in loop.body if isinstance(n,ast.Assign) and
                any(isinstance(t,ast.Name) and t.id==key for t in n.targets))
        converged=next(n for n in loop.body if isinstance(n,ast.If) and
            any(isinstance(v,ast.Name) and v.id=='error' for v in ast.walk(n.test)))
        exhausted=next(n for n in fn.body if isinstance(n,ast.Raise))
        return ast.dump(ast.Tuple(elts=[loop.iter,assignment('next_gains'),assignment('error'),
            converged.test,assignment('gains'),exhausted],ctx=ast.Load()),include_attributes=False)
    assert kernel(original)==kernel(selected)


@pytest.fixture(scope='module')
def selected_chain():
    case=native_case();case.zones=case.zones[:1]
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    cfg,old_services,_=service_fixture()
    cfg.heating=Generator(kind='resistance',carrier='electricity',performance=1.,
        distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.)
    cfg.hot_water.enabled=False
    cfg.cooling_eer=20.;cfg.cooling_emission=cfg.cooling_distribution=1.
    services=deepcopy(old_services);services['zones']={'Z1':services['zones'].pop('z')}
    services['zones']['Z1']['residential']=False
    thermal=epb_building.calculate(case,include_hourly=True)
    source=profile(case,services).model_dump(mode='python')
    source['network']=dict(kind='direct_expansion_room',source_basis=basis('single-DX'),
        control_basis=basis('single-DX-controller'),room_cooling_setpoint_c=26.)
    source['compressor'].update(rated_evaporator_outlet_c=26.,minimum_outlet_c=20.)
    for i in (0,1):source['operations'][i].update(assigned_before_operation_kwh=5.,operation_fraction=1.)
    return cfg,case,thermal,services,cooling.AnnualCooling.model_validate(source)


def test_actual_8760_singleDX_replaces_scalar_EER_in_main_carrier_and_primary_book(selected_chain):
    cfg,case,thermal,services,source=selected_chain
    before=source.model_dump_json()
    r=services_hook.calculate(thermal,services,cfg,case=case,cooling=source)
    expected=F(10,3)+F(17,50)
    assert r['end_uses']['cooling']==pytest.approx(float(expected),abs=1e-8)
    assert r['zones']['Z1']['cooling_kwh']==pytest.approx(float(expected),abs=1e-8)
    assert r['carrier_end_uses_kwh']['electricity']['cooling']==pytest.approx(float(expected),abs=1e-8)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(float(expected*F(21,10)),abs=1e-8)
    assert r['annual_delivered_kwh']==pytest.approx(float(expected),abs=1e-8)
    assert len(r['hourly'])==8760 and r['hourly'][2]['cooling_kwh']==0.
    assert r['selected_annual_cooling']['annual']['generator_removed_heat_kwh']==10.
    assert closed.calculate(thermal,services,cfg)['end_uses']['cooling']==pytest.approx(.4,abs=1e-8)
    assert source.model_dump_json()==before


def test_selected_cooling_is_included_before_PV_allocation_not_added_afterwards(selected_chain):
    cfg,case,thermal,services,source=selected_chain
    cfg=cfg.model_copy(deep=True);services=deepcopy(services)
    cfg.pv=Photovoltaic(capacity_kwp=1.,performance_ratio=1.)
    services['pv_irradiation_w_m2']=[1000.,1000.]+[0.]*8758
    source=source.model_copy(deep=True);source.services_sha256=cooling.network.digest(services)
    r=services_hook.calculate(thermal,services,cfg,case=case,cooling=source)
    expected=F(551,150)
    assert r['end_uses']['cooling']==pytest.approx(float(expected),abs=1e-8)
    assert r['carrier_end_uses_kwh']['onsite_solar']['cooling']==pytest.approx(2.)
    assert r['carrier_end_uses_kwh']['electricity']['cooling']==pytest.approx(float(expected-2),abs=1e-8)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(float((expected-2)*F(21,10)),abs=1e-8)
    assert r['maximum_carrier_use_balance_error_kwh']<1e-10


def test_unmet_selected_cooling_must_abort_main_ideal_temperature_book(selected_chain):
    cfg,case,thermal,services,source=selected_chain;source=source.model_copy(deep=True)
    source.operations[1].operation_fraction=.5
    with pytest.raises(ValueError,match='nepokryl'):services_hook.calculate(thermal,services,cfg,case=case,cooling=source)


def test_selected_cooling_does_not_erase_residential_reference_exclusion(selected_chain):
    cfg,case,thermal,services,source=selected_chain
    services=deepcopy(services);services['zones']['Z1']['residential']=True
    source=source.model_copy(deep=True);source.role='classification'
    source.services_sha256=cooling.network.digest(services)
    # A legal exclusion can be enforced by an explicit rejection of this
    # unfit detailed profile or by a zero cooling book; positive energy fails.
    try:r=services_hook.calculate(thermal,services,cfg,case=case,cooling=source,reference=True,reference_purpose='classification')
    except ValueError:return
    assert r['end_uses']['cooling']==0.
    assert r['carrier_end_uses_kwh']['electricity']['cooling']==0.


def test_selected_cooling_checks_original_service_binding_then_uses_reference_fan_flow(selected_chain):
    cfg, case, thermal, baseline, source = selected_chain
    services = deepcopy(baseline)
    zone = services['zones']['Z1']
    zone.update(outdoor_flow_m3_h=[60.]*8760, mechanical_flow_m3_h=[60.]*8760,
                reference_outdoor_flow_m3_h=[30.]*8760)
    original = deepcopy(services)
    source = source.model_copy(update={'role': 'classification', 'services_sha256': cooling.network.digest(services)})
    result = services_hook.calculate(thermal, services, cfg, case=case, cooling=source,
                                     reference=True, reference_purpose='classification')
    assert result['reference_ventilation_fan_audit']['Z1']['profile_peak_flow_m3_h'] == 30.
    assert result['selected_annual_cooling']['annual']['generator_removed_heat_kwh'] == 10.
    assert services == original
    compiled = {
        'pipeline_cooling_profiles': {'classification': source.model_dump(mode='json')},
        'pipeline_cooling_original_services': services,
        'pipeline_cooling_original_thermal_sha256_by_role': {
            'classification': hashlib.sha256(case.model_dump_json().encode()).hexdigest()},
    }
    replay = services_hook.recalculate_bound(cfg, compiled, {'physical_input': case, 'thermal': thermal},
                                             reference=True, purpose='classification')
    assert replay['reference_ventilation_fan_audit'] == result['reference_ventilation_fan_audit']
    assert replay['selected_cooling_fixed_point_binding']['original_physical_input_sha256'] == (
        source.physical_input_sha256)
    compiled['pipeline_cooling_original_thermal_sha256_by_role']['classification'] = '0'*64
    with pytest.raises(ValueError, match='Původní zdroj chlazení'):
        services_hook.recalculate_bound(cfg, compiled, {'physical_input': case, 'thermal': thermal},
                                        reference=True, purpose='classification')


def test_foreign_profile_cannot_be_blindly_relabelled_to_another_building(selected_chain):
    cfg,case,thermal,services,source=selected_chain;source=source.model_copy(deep=True)
    source.physical_input_sha256='e'*64
    with pytest.raises(ValueError):services_hook.calculate(thermal,services,cfg,case=case,cooling=source)


def test_no_cooling_fixed_point_runtime_matches_the_closed_operator_exactly(selected_chain):
    cfg,case,_,services,_=selected_chain
    original=closed_coupling.coupled_systems(case,services,cfg)
    selected=coupling_hook.coupled_systems(case,services,cfg)
    assert selected==original
    assert selected['physical_input'].model_dump_json()==case.model_dump_json()


def test_source_bound_cooling_fixed_point_preserves_original_identity_and_current_hash(selected_chain):
    cfg,case,_,services,source=selected_chain
    before=source.model_dump_json()
    result=coupling_hook.coupled_systems(case,services,cfg,cooling=source)
    bound=result['systems']['selected_cooling_fixed_point_binding']
    assert bound['source_profile_sha256']==cooling.network.digest(source.model_dump(mode='json'))
    assert bound['original_physical_input_sha256']==source.physical_input_sha256
    current=hashlib.sha256(result['physical_input'].model_dump_json().encode()).hexdigest()
    assert bound['current_physical_input_sha256']==current
    assert result['systems']['selected_annual_cooling']['binding']['physical_input_sha256']==current
    assert result['systems']['end_uses']['cooling']==pytest.approx(float(F(551,150)),abs=1e-8)
    assert source.model_dump_json()==before
    foreign=source.model_copy(deep=True);foreign.services_sha256='a'*64
    with pytest.raises(ValueError,match='Původní'):coupling_hook.coupled_systems(case,services,cfg,cooling=foreign)
