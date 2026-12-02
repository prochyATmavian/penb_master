"""Independent Eq35/36/37/38 mixing budgets and disclosed proposal difference."""
from copy import deepcopy
import json
import pytest
from backend import penb_ahu_recirculation as rca
from test_penb_cooling_storage_state import BASIS


def request(**changes):
    value=dict(method=rca.METHOD,source_basis=BASIS,physical_device_id='one-authored-AHU',role='actual',hour_of_year=1,
        position='downstream_of_heat_recovery_or_no_recovery',flow_boundary='tight_balanced_common_return_no_internal_leakage',
        recirculation_control='VARIABLE',control_basis=BASIS,supply_temperature_control='NO_CTRL',heat_recovery_control='NO_CTRL',
        controlled_temperature_interpretation='printed_Eq36b',interpretation_basis=BASIS,
        nominal_supply_flow_m3_h=100.,site_altitude_m=0.,preheated_outdoor_temperature_c=0.,required_AHU_temperature_c=14.,
        operating_sensible_recovery_effectiveness=.5,
        actual_after_recovery_basis=BASIS,actual_return_basis=BASIS,
        actual_after_recovery=dict(temperature_c=10.,humidity_ratio_kg_kg=.002),
        actual_return=dict(temperature_c=20.,humidity_ratio_kg_kg=.006),
        branches=[dict(zone_id='Z1',source_basis=BASIS,actual_supply_flow_m3_h=40.,required_outdoor_flow_m3_h=10.,design_required_outdoor_flow_m3_h=10.),
            dict(zone_id='Z2',source_basis=BASIS,actual_supply_flow_m3_h=60.,required_outdoor_flow_m3_h=12.,design_required_outdoor_flow_m3_h=15.)])
    value.update(changes);return value


def test_variable_fresh_share_is_maximum_branch_ratio_not_total_required_ratio():
    value=request();before=deepcopy(value);r=rca.calculate(value)
    assert r['minimum_outdoor_fraction']==.25 # max10/40,12/60; not22/100
    assert r['actual_outdoor_fraction']==.25
    assert r['attained_mixture_temperature_c']==17.5
    assert r['attained_mixture_humidity_ratio_kg_kg']==pytest.approx(.005,abs=1e-15)
    assert r['outdoor_flow_m3_h']==25. and r['recirculated_flow_m3_h']==75.
    assert r['branches'][0]['outdoor_flow_m3_h']==10. and r['branches'][1]['outdoor_flow_m3_h']==15.
    assert r['physically_usable_mixing_result'] and r['requirements']==[]
    assert abs(r['mass_balance_residual_kg_h'])<1e-12
    assert abs(r['water_balance_residual_kg_h'])<1e-12
    assert abs(r['sensible_balance_residual_kwh'])<1e-12
    assert not r['fan_electricity_or_generator_heat_added'] and value==before


def test_fixed_minimum_uses_design_flows_and_actual_flow_shortfall_stays_visible():
    v=request(recirculation_control='FIX')
    for b in v['branches']:b['actual_supply_flow_m3_h']/=2
    r=rca.calculate(v)
    assert r['minimum_outdoor_fraction']==.25 # design25 / nominal100, not / actual50
    assert r['outdoor_flow_m3_h']==12.5
    assert r['branches'][0]['unmet_outdoor_flow_m3_h']==5.
    assert not r['physically_usable_mixing_result']
    assert 'outdoor_ventilation_requirement_not_met:Z1' in r['requirements']


def test_physical_frost_boundary_selects_printed_38a_at_equal_temperatures():
    value=request(actual_after_recovery=dict(temperature_c=20.,humidity_ratio_kg_kg=.002))
    result=rca.calculate(value,physical_frost_boundary=True)
    assert result['minimum_outdoor_fraction']==.25
    assert result['actual_outdoor_fraction']==.25
    assert result['attained_mixture_temperature_c']==20.
    assert result['attained_mixture_humidity_ratio_kg_kg']==pytest.approx(.005,abs=1e-15)
    assert result['recirculated_flow_m3_h']==75.


def test_printed_controlled_equation_cannot_create_an_impossible_cold_source():
    v=request(recirculation_control='FIX',supply_temperature_control='controlled',heat_recovery_control='controlled')
    literal=rca.calculate(v)
    assert literal['required_after_recovery_temperature_c']==-4.
    assert literal['requested_after_recirculation_temperature_c']==-4.
    assert literal['attained_mixture_temperature_c']==10.
    assert literal['requested_minus_attained_temperature_c']==-14.
    assert not literal['physically_usable_mixing_result']
    assert 'requested_Eq36_temperature_is_not_attainable_by_the_Eq38_mixing_fraction' in literal['requirements']
    v['controlled_temperature_interpretation']='EPB_Center_2022_comment10_proposal'
    proposal=rca.calculate(v)
    assert proposal['requested_after_recirculation_temperature_c']==14.
    assert proposal['attained_mixture_temperature_c']==14.
    assert proposal['actual_outdoor_fraction']==pytest.approx(.6)
    assert proposal['attained_mixture_humidity_ratio_kg_kg']==pytest.approx(.0036)
    assert proposal['physically_usable_mixing_result']
    assert not proposal['source_review']['comment_is_official_corrigendum']
    assert proposal['interpretation_is_not_Czech_national_acceptance'] and not proposal['can_issue']


def test_equal_temperature_streams_keep_minimum_share_and_real_water_mixing():
    v=request();v['actual_after_recovery']['temperature_c']=20.
    r=rca.calculate(v)
    assert r['attained_mixture_temperature_c']==20. and r['actual_outdoor_fraction']==.25
    assert r['attained_mixture_humidity_ratio_kg_kg']==pytest.approx(.005,abs=1e-15)


def test_zero_flow_and_positive_required_air_never_divide_by_zero_or_disappear():
    v=request()
    for b in v['branches']:b['actual_supply_flow_m3_h']=0.
    r=rca.calculate(v)
    assert r['supply_flow_m3_h']==0 and r['outdoor_flow_m3_h']==0 and r['recirculated_flow_m3_h']==0
    assert r['zero_flow_has_no_attained_thermal_transport']
    assert not r['physically_usable_mixing_result'] and r['branches'][0]['unmet_outdoor_flow_m3_h']==10.
    json.dumps(r,allow_nan=False)


def test_absent_recirculation_keeps_the_actual_all_outdoor_source_state():
    r=rca.calculate(request(recirculation_control='absent'))
    assert r['actual_outdoor_fraction']==1. and r['recirculated_flow_m3_h']==0.
    assert r['attained_mixture_temperature_c']==10. and r['attained_mixture_humidity_ratio_kg_kg']==.002


def test_no_relative_temperature_origin_can_change_the_flow_or_heat_budget():
    v=request();a=rca.calculate(v)
    for f in ('preheated_outdoor_temperature_c','required_AHU_temperature_c'):v[f]+=5.
    for f in ('actual_after_recovery','actual_return'):v[f]['temperature_c']+=5.
    b=rca.calculate(v)
    assert b['actual_outdoor_fraction']==a['actual_outdoor_fraction']
    assert b['required_after_recovery_temperature_c']==pytest.approx(a['required_after_recovery_temperature_c']+5.)
    assert b['attained_mixture_temperature_c']==pytest.approx(a['attained_mixture_temperature_c']+5.)


@pytest.mark.parametrize('change',['duplicate','capacity','boolean','missing_basis','other_position','condensation'])
def test_source_capacity_and_physical_domain_guards(change):
    v=request()
    if change=='duplicate':v['branches'].append(deepcopy(v['branches'][0]))
    elif change=='capacity':v['nominal_supply_flow_m3_h']=50.
    elif change=='boolean':v['actual_return']['temperature_c']=True
    elif change=='missing_basis':v.pop('interpretation_basis')
    elif change=='other_position':v['position']='before_recovery_frost_protection'
    elif change=='condensation':
        v['actual_return']['humidity_ratio_kg_kg']=.2
        r=rca.calculate(v);assert 'mixed_air_needs_explicit_condensation_or_fog_treatment' in r['requirements'];return
    with pytest.raises(ValueError):rca.calculate(v)


def test_extended_operation_declares_its_bounded_main_route_not_normative_acceptance():
    from backend import penb_extended_methods as ext
    out=ext.calculate(dict(operation='tight_AHU_recirculation',payload=request()))
    assert out==rca.calculate(request())
    c=ext.contract()['tight_AHU_recirculation']
    assert c['main_integration_complete'] and 'central_groups' in c['main_route']
    assert 'frost-free' in c['main_scope'] and not c['full_normative_network_accepted']
