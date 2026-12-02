"""Common actual-room inverse requests; source choices are not guessed."""
from copy import deepcopy
import pytest
from backend import penb_leaky_ahu_controller as control,penb_humidity_path as moisture
from test_penb_leaky_duct_water import request as water_request
from test_penb_cooling_storage_state import BASIS


def rh(x,t=20.):
    return 100.*101325.*x/(.622+x)/moisture.saturation_pressure_pa(t)


def request(**updates):
    w=water_request();v=dict(method=control.METHOD,source_basis=BASIS,flow=w['air']['flow'],
        actual_outdoor_air=w['air']['actual_outside_air'],weather_basis=BASIS,current_site_wind_m_s=0.,
        pressure_isolated_rooms_without_other_known_flows_confirmed=True,isolation_basis=BASIS,
        rooms=[dict(state=deepcopy(s),storage=deepcopy(z))for s,z in zip(w['air']['rooms'],w['rooms'])],
        control='intersection_of_served_room_supply_limits',critical_room_id=None,control_basis=BASIS)
    # Invert the independent attained first-room target at a known supply x.
    v['rooms'][0]['storage']['minimum_relative_humidity_percent']=rh((100*.006+10*.004+10*.002)/120.)
    v.update(updates);return v


def test_common_request_inverts_actual_pressure_makeup_and_outgoing_room_mass():
    v=request();before=deepcopy(v);r=control.calculate(v)
    assert r['room_supply_request_interval_usable']
    assert r['required_minimum_supply_humidity_ratio_kg_kg']==pytest.approx(.004,abs=1e-13)
    row=r['rooms'][0]
    assert row['actual_supply_dry_air_mass_kg_h']==pytest.approx(10.*1.204)
    assert row['actual_outgoing_dry_air_mass_kg_h']==pytest.approx(20.*1.204)
    assert row['non_supply_water_rhs_kg']==pytest.approx(1.204*(100*.006+10*.002),abs=1e-12)
    assert not r['actual_achieved_unit_capacity_or_phase_inferred']and not r['critical_room_inferred']
    assert v==before and not r['can_issue']


def test_source_control_to_actual_unit_to_real_room_water_meets_the_derived_target():
    from backend import penb_unit_treatment as unit,penb_leaky_duct_water as water
    from test_penb_unit_treatment import request as stage,steam_source
    c=request();r=control.calculate(c)
    u=stage(actual_before_coils=c['actual_outdoor_air'],
        required_minimum_supply_humidity_ratio_kg_kg=r['required_minimum_supply_humidity_ratio_kg_kg'],
        required_maximum_supply_humidity_ratio_kg_kg=r['required_maximum_supply_humidity_ratio_kg_kg'],
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=10.,energy_carrier='electricity'),steam_generation=steam_source())
    # The outdoor state is20C here, so the room controller requests water,
    # while no source heater energy is needed for the identical target20C.
    source=unit.calculate(u);w=water_request();w['air']['actual_supply_duct_inlet']=dict(
        temperature_c=source['actual_supply_temperature_c'],humidity_ratio_kg_kg=source['actual_supply_humidity_ratio_kg_kg'])
    w['rooms'][0]['minimum_relative_humidity_percent']=c['rooms'][0]['storage']['minimum_relative_humidity_percent']
    actual=water.calculate(w)
    assert source['generated_humidifier_water_kg']==pytest.approx(1.204*47*.002,abs=1e-12)
    assert source['served_heating_kwh']==0.
    assert actual['rooms'][0]['actual_humidity_ratio_kg_kg']==pytest.approx((100*.006+10*.004+10*.002)/120.,abs=1e-12)
    assert not actual['rooms'][0]['below_minimum']
    assert abs(actual['global_water_balance_residual_kg'])<1e-12


def test_conflicting_room_requests_remain_a_conflict_not_an_average():
    v=request();v['rooms'][0]['storage']['minimum_relative_humidity_percent']=rh((100*.006+10*.010+10*.002)/120.)
    v['rooms'][1]['storage']['maximum_relative_humidity_percent']=rh((100*.008+30*.002)/130.)
    r=control.calculate(v)
    assert not r['room_supply_request_interval_usable']
    assert r['required_minimum_supply_humidity_ratio_kg_kg']==pytest.approx(.010,abs=1e-12)
    assert r['required_maximum_supply_humidity_ratio_kg_kg']==pytest.approx(.002,abs=1e-12)
    assert 'source_room_supply_humidity_intervals_conflict'in r['requirements']
    v['control']='source_selected_critical_room';v['critical_room_id']='Z1'
    chosen=control.calculate(v)
    assert chosen['room_supply_request_interval_usable']and chosen['selected_room_ids']==['Z1']
    assert chosen['required_minimum_supply_humidity_ratio_kg_kg']==pytest.approx(.010,abs=1e-12)


def test_an_inactive_source_critical_room_cannot_be_replaced_silently():
    v=request(control='source_selected_critical_room',critical_room_id='Z3')
    p=v['flow']['terminals'][0]['supply_leak_locations'][0];p['destination']='outside_thermal_model';p['thermal_zone_id']=None
    v['rooms'][2]['storage']['minimum_relative_humidity_percent']=60.
    r=control.calculate(v)
    assert not r['room_supply_request_interval_usable']and r['required_minimum_supply_humidity_ratio_kg_kg']is None
    assert 'source_critical_room_has_no_actual_supply_actuator'in r['requirements']
    assert 'Z3'in r['target_not_addressable_room_ids']and r['selected_room_ids']==[]


def test_explicit_no_room_humidity_control_is_distinct_from_missing_operands():
    r=control.calculate(request(control='no_room_humidity_control'))
    assert r['room_supply_request_interval_usable']and r['no_control_is_an_explicit_source_selection']
    assert r['required_minimum_supply_humidity_ratio_kg_kg']==0. and r['required_maximum_supply_humidity_ratio_kg_kg']==.5
    assert r['selected_room_ids']==[]


def test_unrepresentable_zero_flow_water_does_not_become_a_nonfinite_JSON_value():
    v=request(control='no_room_humidity_control')
    v['flow']['actual_supply_duct_inlet_m3_h']=v['flow']['actual_extract_duct_outlet_m3_h']=0.
    for z in v['rooms']:
        z['storage']['envelope']['n50_air_changes_h']=0.
        z['storage']['air_volume_m3']=z['storage']['envelope']['air_volume_m3']=5e-324
        z['storage']['internal_water_kg_h']=1e6
    with pytest.raises(ValueError,match='konečný numerický rozsah'):control.calculate(v)


@pytest.mark.parametrize('fault',['missing_room','duplicate_room','wrong_state','unknown_critical','orphan_critical','missing_control_basis','boolean_weather'])
def test_real_sources_and_controller_identity_are_not_substituted(fault):
    v=request()
    if fault=='missing_room':v['rooms'].pop()
    elif fault=='duplicate_room':v['rooms'][-1]=deepcopy(v['rooms'][0])
    elif fault=='wrong_state':v['rooms'][0]['state']['zone_id']='Z2'
    elif fault=='unknown_critical':v['control']='source_selected_critical_room';v['critical_room_id']='not-in-building'
    elif fault=='orphan_critical':v['critical_room_id']='Z1'
    elif fault=='missing_control_basis':v.pop('control_basis')
    elif fault=='boolean_weather':v['actual_outdoor_air']['temperature_c']=True
    with pytest.raises(ValueError):control.calculate(v)
