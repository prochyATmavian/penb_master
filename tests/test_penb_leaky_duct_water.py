"""Independent implicit water recurrences, actual pressure and lag closure."""
from copy import deepcopy
import json
import pytest
from backend import penb_leaky_duct_water as water
from test_penb_leaky_duct_states import request as air
from test_penb_duct_pressure import envelope
from test_penb_cooling_storage_state import BASIS


def request(**updates):
    v=dict(method=water.METHOD,source_basis=BASIS,air=air(),current_site_wind_m_s=0.,wind_basis=BASIS,
        pressure_isolated_rooms_without_other_known_flows_confirmed=True,isolation_basis=BASIS,
        moisture_storage_boundary='ISO52016_Table20_air_only_at_288_reference_density',
        rooms=[dict(zone_id=z,air_volume_m3=100.,volume_basis=BASIS,internal_water_kg_h=0.,internal_water_basis=BASIS,
            material_absorption=dict(method='ISO52016-B20-default-zero',water_kg_h=0.),minimum_relative_humidity_percent=0.,
            maximum_relative_humidity_percent=100.,humidity_control_basis=BASIS,envelope=envelope())for z in ['Z1','Z2','Z3']])
    # Equal indoor/outdoor pressure density makes each one-path root and
    # reference-volume recurrence analytically transparent.
    v['air']['actual_outside_air']['temperature_c']=20.
    for z in v['air']['rooms']:z['current_native_air_temperature_c']=20.
    v.update(updates);return v


def test_actual_airborne_water_and_storage_close_without_synthetic_duct_capacity():
    v=request();before=deepcopy(v);r=water.calculate(v)
    expected=[(100*.006+10*.004+10*.002)/120.,(100*.008+30*.004)/130.,(100*.005+1*.004)/101.]
    for row,x in zip(r['rooms'],expected):
        assert row['actual_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-13)
        assert row['air_water_storage_coefficient_kg']==pytest.approx(120.4)
        assert abs(row['water_balance_residual_kg'])<1e-12
    assert r['actual_source_treatment_water_kg_h']==pytest.approx(1.204*47*(.004-.002))
    expected_lag=1.204*(20*(.006-expected[0])+24*(.008-expected[1]))
    assert r['previous_return_boundary_water_kg_h']==pytest.approx(expected_lag,abs=1e-12)
    assert r['total_storage_change_water_kg']==pytest.approx(r['external_air_water_kg_h']+r['actual_source_treatment_water_kg_h']+
        r['internal_minus_adsorbed_water_kg_h']+expected_lag,abs=1e-12)
    assert abs(r['global_water_balance_residual_kg'])<1e-12
    assert not r['duct_water_storage_invented']and not r['source_water_is_delivered_energy']and not r['can_issue']
    assert v==before


def test_untreated_need_is_not_actual_AHU_water_production_or_extra_flow():
    v=request()
    for z in v['rooms']:z['minimum_relative_humidity_percent']=70.
    r=water.calculate(v)
    assert sum(z['humidification_need_water_kg_h']for z in r['rooms'])>r['actual_source_treatment_water_kg_h']
    assert all(z['below_minimum']for z in r['rooms'])
    assert r['pressure']['rooms'][0]['known_supply_reference_m3_h']==pytest.approx(10.)
    assert r['air_state']['duct_flow']['requested_supply_duct_inlet_m3_h']==pytest.approx(47.)


def test_repeated_actual_steps_use_the_same_previous_return_and_no_future_room_water():
    v=request();x=[.006,.008,.005]
    for _ in range(12):
        expected=[(100*x[0]+10*.004+10*.002)/120.,(100*x[1]+30*.004)/130.,(100*x[2]+.004)/101.]
        r=water.calculate(v)
        assert [z['actual_humidity_ratio_kg_kg']for z in r['rooms']]==pytest.approx(expected,abs=1e-12)
        # Extract mixture belongs to the same frozen preceding dictionary.
        assert r['air_state']['actual_normalized_extract_outlet_humidity_ratio_kg_kg']==pytest.approx((20*x[0]+24*x[1]+4*.002)/48.,abs=1e-12)
        assert abs(r['global_water_balance_residual_kg'])<1e-12
        for z,new in zip(v['air']['rooms'],expected):z['preceding_return_humidity_ratio_kg_kg']=new
        x=expected


def test_at_altitude_ISO_storage_and_M5_transported_mass_are_not_conflated():
    v=request();v['air']['flow']['site_altitude_m']=600.
    for z in v['rooms']:z['envelope']['altitude_density']=dict(method='EN16798-7:2017-table-11-altitude',altitude_m=600.,
        source_basis=BASIS,same_reference_density_for_known_flows_confirmed=True)
    r=water.calculate(v);rm5=1.204*(1-.00651*600/293.)**4.255;riso=1.204*(1-.00651*600/288.)**4.255
    assert r['transport_reference_density_kg_m3']==rm5 and r['room_storage_density_kg_m3']==riso
    x=(riso*100*.006+rm5*(10*.004+10*.002))/(riso*100+rm5*20)
    assert r['rooms'][0]['actual_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-12)
    assert abs(r['global_water_balance_residual_kg'])<1e-12


def test_zero_mechanical_flow_and_closed_envelope_only_keep_actual_room_storage():
    v=request();v['air']['flow']['actual_supply_duct_inlet_m3_h']=v['air']['flow']['actual_extract_duct_outlet_m3_h']=0.
    for z in v['rooms']:z['envelope']['n50_air_changes_h']=0.
    r=water.calculate(v)
    assert [z['actual_humidity_ratio_kg_kg']for z in r['rooms']]==pytest.approx([.006,.008,.005])
    assert abs(r['total_storage_change_water_kg'])<1e-12 and abs(r['global_water_balance_residual_kg'])<1e-12
    assert r['actual_source_treatment_water_kg_h']==0.
    json.dumps(r,allow_nan=False)


def test_actual_saturation_is_reported_without_clipping_or_fake_condensate():
    v=request();v['rooms'][0]['internal_water_kg_h']=100.
    r=water.calculate(v)
    assert 'actual_zone_condensation_method:Z1'in r['requirements']
    assert r['rooms'][0]['actual_relative_humidity_percent']>100.
    assert abs(r['global_water_balance_residual_kg'])<1e-12


def test_supersaturated_outdoor_source_is_not_hidden_when_it_enters_through_pressure():
    v=request();v['air']['actual_outside_air']['humidity_ratio_kg_kg']=.1
    # Remove the outside extract leak so the standalone extract mixture does
    # not itself observe the bad outside state; actual pressure still does.
    t=v['air']['flow']['terminals'][1];t['extract_leakage_factor']=1.;t['extract_leak_locations']=[]
    v['air']['flow']['actual_extract_duct_outlet_m3_h']=44.
    with pytest.raises(ValueError,match='venkovní zdroj je přesycený'):water.calculate(v)


@pytest.mark.parametrize('fault',['missing_room','duplicate_room','other_volume','other_flows','negative_water','printed_imbalance'])
def test_a_source_or_equation_error_is_not_repaired_by_extra_water_or_air(fault):
    v=request()
    if fault=='missing_room':v['rooms'].pop()
    elif fault=='duplicate_room':v['rooms'][-1]=deepcopy(v['rooms'][0])
    elif fault=='other_volume':v['rooms'][0]['air_volume_m3']=150.
    elif fault=='other_flows':v['pressure_isolated_rooms_without_other_known_flows_confirmed']=False
    elif fault=='negative_water':v['rooms'][0]['material_absorption']=dict(method='externally_calculated_material_exchange',water_kg_h=100.,source_basis=BASIS)
    elif fault=='printed_imbalance':v['air']['extract_water_interpretation']='printed_Eq20'
    with pytest.raises(ValueError):water.calculate(v)


def test_joint_extended_component_reports_actual_water_and_not_complete_main():
    from backend import penb_extended_methods as ext
    assert ext.calculate(dict(operation='leaky_duct_room_water',payload=request()))==water.calculate(request())
    assert not ext.contract()['leaky_duct_room_water']['main_integration_complete']
