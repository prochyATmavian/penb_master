"""Known one-path pressure roots using real terminal plus leakage streams."""
from copy import deepcopy
import math
import pytest
from backend import penb_duct_pressure as joined
from test_penb_duct_leakage_flow import request as flows
from test_penb_cooling_storage_state import BASIS


def envelope(**updates):
    v=dict(method='EN16798-7:2017-explicit-envelope-leaks',source_basis=BASIS,n50_air_changes_h=1.,
        air_volume_m3=100.,exponent=.667,other_pressure_dependent_paths_absent_confirmed=True,
        paths=[dict(id='one-real-envelope-path',fraction=1.,height_m=0.,wind_pressure_coefficient=0.)])
    v.update(updates);return v


def request(**updates):
    v=dict(method=joined.METHOD,source_basis=BASIS,flow=flows(),current_outdoor_temperature_c=20.,
        current_site_wind_m_s=0.,weather_basis=BASIS,isolation_basis=BASIS,
        pressure_isolated_rooms_without_other_known_flows_confirmed=True,
        rooms=[dict(zone_id=z,source_basis=BASIS,current_air_temperature_c=20.,envelope=envelope())for z in ['Z1','Z2','Z3']])
    v.update(updates);return v


def test_analytic_independent_pressure_roots_include_leaks_in_their_real_rooms():
    v=request();before=deepcopy(v);out=joined.calculate(v);rows=out['rooms']
    coefficient=100./50.**.667
    for row,net in zip(rows,[-10.,6.,1.]):
        assert row['known_supply_reference_m3_h']-row['known_extract_reference_m3_h']==pytest.approx(net)
        expected=math.copysign((abs(net)/coefficient)**(1/.667),net)
        assert row['reference_pressure_pa']==pytest.approx(expected,abs=1e-10)
        assert row['infiltration_mass_kg_h']==pytest.approx(max(-net,0.)*1.204,abs=1e-9)
        assert row['exfiltration_mass_kg_h']==pytest.approx(max(net,0.)*1.204,abs=1e-9)
        assert abs(row['complete_room_mass_balance_error_kg_h'])<1e-9
    assert not out['makeup_air_guessed'] and not out['main_native_thermal_feedback_integrated']
    assert v==before and not out['can_issue']


def test_density_changes_preserve_mass_not_incompatible_hot_and_cold_volumes():
    v=request(current_outdoor_temperature_c=-5.)
    r=joined.calculate(v)['rooms'][0]
    assert r['infiltration_mass_kg_h']==pytest.approx(10.*1.204,abs=1e-9)
    assert r['infiltration_m3_h']<10.
    assert r['infiltration_equivalent_reference_m3_h']==pytest.approx(10.)


def test_explicit_altitude_uses_the_same_reference_density_in_both_sources():
    v=request();v['flow']['site_altitude_m']=600.
    for z in v['rooms']:
        z['envelope']['altitude_density']=dict(method='EN16798-7:2017-table-11-altitude',altitude_m=600.,source_basis=BASIS,
            same_reference_density_for_known_flows_confirmed=True)
    r=joined.calculate(v);rho=1.204*(1-.00651*600/293.)**4.255
    assert r['reference_density_kg_m3']==rho
    assert r['rooms'][0]['infiltration_mass_kg_h']==pytest.approx(10.*rho,abs=1e-9)


def test_zero_envelope_leakage_does_not_invent_a_makeup_path():
    v=request();v['rooms'][0]['envelope']['n50_air_changes_h']=0.
    with pytest.raises(ValueError,match='Nulová netěsnost'):joined.calculate(v)


@pytest.mark.parametrize('fault',['missing','duplicate','altitude','other_flow','current_temperature'])
def test_nonmatching_or_unowned_room_pressure_sources_fail(fault):
    v=request()
    if fault=='missing':v['rooms'].pop()
    elif fault=='duplicate':v['rooms'][-1]=deepcopy(v['rooms'][0])
    elif fault=='altitude':v['flow']['site_altitude_m']=600.
    elif fault=='other_flow':v['pressure_isolated_rooms_without_other_known_flows_confirmed']=False
    elif fault=='current_temperature':v['rooms'][0].pop('current_air_temperature_c')
    with pytest.raises(ValueError):joined.calculate(v)


def test_current_wind_and_stack_are_still_solved_not_replaced_by_net_makeup():
    v=request(current_outdoor_temperature_c=-10.,current_site_wind_m_s=4.)
    v['rooms'][0]['envelope']['paths']=[dict(id='low',fraction=.5,height_m=0.,wind_pressure_coefficient=.5),
        dict(id='high',fraction=.5,height_m=4.,wind_pressure_coefficient=-.5)]
    row=joined.calculate(v)['rooms'][0]
    assert row['infiltration_mass_kg_h']>10.*1.204 and row['exfiltration_mass_kg_h']>0
    assert row['infiltration_mass_kg_h']-row['exfiltration_mass_kg_h']==pytest.approx(12.04,abs=1e-8)


def test_extended_pressure_composition_is_available_but_not_a_thermal_shortcut():
    from backend import penb_extended_methods as ext
    assert ext.calculate(dict(operation='detailed_duct_pressure',payload=request()))==joined.calculate(request())
    assert not ext.contract()['detailed_duct_pressure']['main_integration_complete']
