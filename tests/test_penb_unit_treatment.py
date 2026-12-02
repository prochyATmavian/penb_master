"""Independent single-unit total-flow heat/water budgets before distribution."""
from copy import deepcopy
import json
import pytest
from backend import penb_unit_treatment as unit
from test_penb_active_ahu_annual import coil
from test_penb_cooling_storage_state import BASIS


def heater(**updates):
    v=dict(source_basis=BASIS,fluid_boundary_basis=BASIS,temperature_efficiency=.8,maximum_fluid_inlet_c=[40.]*8760,
        available_useful_capacity_kw=[10.]*8760,controller='modulate_useful_heat_to_supply_target_with_documented_hot_limit')
    v.update(updates);return v


def request(**updates):
    v=dict(method=unit.METHOD,source_basis=BASIS,physical_device_id='one-central-unit',equipment_owner_room_id='real-Z1',role='actual',
        hour_of_year=1,site_altitude_m=0.,actual_unit_supply_flow_m3_h=47.,actual_flow_basis=BASIS,
        actual_before_coils=dict(temperature_c=10.,humidity_ratio_kg_kg=.002),upstream_state_basis=BASIS,
        required_minimum_supply_humidity_ratio_kg_kg=0.,required_maximum_supply_humidity_ratio_kg_kg=.5,humidity_request_basis=BASIS,
        required_final_supply_temperature_c=20.,temperature_control_basis=BASIS,cooling_coil=None,heating_coil=heater(),
        heating_coil_position='after_humidifier',heating_coil_position_basis=BASIS,humidifier=None,steam_generation=None,
        adiabatic_reheat_service=None,adiabatic_reheat_allocation_basis=None,dehumidification_reheat_service=None,
        dehumidification_reheat_allocation_basis=None,actual_supply_fan_temperature_rise_k=0.,fan_heat_basis=BASIS)
    v.update(updates);return v


def test_source_coil_uses_actual_unit_flow_including_duct_leaks_not_only_terminals():
    v=request();before=deepcopy(v);r=unit.calculate(v)
    expected=1.204*47*.000279*10.
    assert r['served_heating_kwh']==pytest.approx(expected,abs=1e-14)
    assert r['served_heating_kwh']!=pytest.approx(1.204*40*.000279*10.)
    assert r['actual_supply_temperature_c']==pytest.approx(20.)and r['actual_supply_humidity_ratio_kg_kg']==.002
    assert r['coil_useful_heat_by_service_kwh']==dict(heating=pytest.approx(expected),humidity=0.)
    assert r['actual_source_total_water_kg_h']==0. and r['generated_humidifier_water_kg']==0.
    assert abs(r['air_side_first_law_residual_kwh'])<1e-13
    assert not r['room_water_storage_or_ideal_need_added']and not r['fan_electricity_added']
    assert v==before and not r['can_issue']


def test_real_unit_capacity_is_shared_once_and_unmet_temperature_is_retained():
    r=unit.calculate(request(heating_coil=heater(available_useful_capacity_kw=[.03]*8760)))
    assert r['served_heating_kwh']==.03
    assert r['actual_supply_temperature_c']==pytest.approx(10.+.03/(1.204*47*.000279))
    assert 'actual_unit_heating_target_unmet'in r['requirements']
    assert 'actual_unit_supply_temperature_target_unmet'in r['requirements']
    assert abs(r['air_side_first_law_residual_kwh'])<1e-13


def test_no_heater_keeps_actual_unheated_supply_and_does_not_create_fuel():
    r=unit.calculate(request(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None))
    assert r['served_heating_kwh']==0. and r['actual_supply_temperature_c']==10.
    assert 'actual_unit_heating_target_unmet'in r['requirements']
    assert not r['generation_carrier_heat_inferred']


def test_dry_coil_and_downstream_fan_heat_share_one_declared_air_heat_budget():
    r=unit.calculate(request(actual_before_coils=dict(temperature_c=30.,humidity_ratio_kg_kg=.002),
        required_final_supply_temperature_c=21.,actual_supply_fan_temperature_rise_k=1.,cooling_coil=coil().model_dump(mode='json')))
    expected=1.204*47*.000279*10.
    assert r['served_cooling_kwh']==pytest.approx(expected,abs=1e-12)
    assert r['actual_supply_temperature_c']==pytest.approx(21.)
    assert r['served_heating_kwh']==0. and r['condensed_coil_water_kg']==0.
    assert abs(r['air_side_first_law_residual_kwh'])<1e-13
    assert not r['fan_electricity_added']


def steam_source():
    return dict(source_basis=BASIS,performance=dict(method='documented-electric-steam-generation-efficiency',source_basis=BASIS,
        generation_efficiency=.95,role='actual',technology='electric_electrode_or_resistance_steam'),
        energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input'))


def test_steam_water_capacity_and_generator_use_true_unit_flow_once():
    v=request(required_minimum_supply_humidity_ratio_kg_kg=.008,
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    r=unit.calculate(v)
    assert r['generated_humidifier_water_kg']==pytest.approx(.002)
    assert r['steam_electricity_kwh']==pytest.approx(.002*.680,abs=1e-14)
    assert r['actual_supply_humidity_ratio_kg_kg']==pytest.approx(.002+.002/(1.204*47))
    assert r['steam_generation_receipt']['total_actual_airflow_m3_h']==47.
    assert r['actual_source_total_water_kg_h']==pytest.approx(.002,abs=1e-14)
    assert 'actual_unit_humidification_target_unmet'in r['requirements']
    assert abs(r['air_side_first_law_residual_kwh'])<1e-13


def test_independent_reference_cannot_borrow_actual_steam_performance():
    v=request(role='classification',required_minimum_supply_humidity_ratio_kg_kg=.008,
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    with pytest.raises(ValueError,match='stejné skutečné nebo referenční roli'):unit.calculate(v)


@pytest.mark.parametrize('position',['before_humidifier','after_humidifier'])
def test_adiabatic_evaporation_and_reheat_close_without_extra_steam(position):
    v=request(required_minimum_supply_humidity_ratio_kg_kg=.003,heating_coil_position=position,
        humidifier=dict(kind='adiabatic',source_basis=BASIS,maximum_water_kg_h=.1,design_water_kg_h=.1,
            design_airflow_m3_h=100.,specific_pump_energy_wh_m3=.1,pump_control='SPEED'),
        adiabatic_reheat_service='humidity',adiabatic_reheat_allocation_basis=BASIS)
    r=unit.calculate(v);water=1.204*47*.001
    assert r['generated_humidifier_water_kg']==pytest.approx(water)
    assert r['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-10)
    assert r['steam_electricity_kwh']==0.
    assert r['coil_useful_heat_by_service_kwh']['humidity']==pytest.approx(water*.680,abs=1e-12)
    assert abs(r['air_side_first_law_residual_kwh'])<1e-13


def downstream_water(source,upstream):
    from backend import penb_leaky_duct_water as w
    from test_penb_leaky_duct_water import request as network
    value=network();value['air']['actual_outside_air']=deepcopy(upstream)
    value['air']['actual_supply_duct_inlet']=dict(temperature_c=source['actual_supply_temperature_c'],
        humidity_ratio_kg_kg=source['actual_supply_humidity_ratio_kg_kg'])
    return w.calculate(value)


def test_real_predicted_source_to_duct_to_pressure_and_room_water_has_one_heat_budget():
    v=request();source=unit.calculate(v);actual=downstream_water(source,v['actual_before_coils'])
    assert source['served_heating_kwh']==pytest.approx(1.204*47*.000279*10.,abs=1e-13)
    assert actual['actual_source_treatment_water_kg_h']==0.
    assert actual['rooms'][0]['actual_humidity_ratio_kg_kg']==pytest.approx((100*.006+20*.002)/120.,abs=1e-12)
    assert actual['pressure']['rooms'][0]['infiltration_mass_kg_h']==pytest.approx(1.204*10.,abs=1e-10)
    assert abs(actual['global_water_balance_residual_kg'])<1e-12
    assert not source['room_water_storage_or_ideal_need_added']


def test_real_steam_source_production_includes_the_part_that_escapes_outside():
    v=request(required_minimum_supply_humidity_ratio_kg_kg=.003,
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=10.,energy_carrier='electricity'),steam_generation=steam_source())
    source=unit.calculate(v);actual=downstream_water(source,v['actual_before_coils'])
    raw=unit.calculate(request());untreated=downstream_water(raw,v['actual_before_coils'])
    source_water=1.204*47*.001;lost_water=1.204*6*.001
    actual_increase=sum(a['incoming_air_water_kg_h']-b['incoming_air_water_kg_h']for a,b in zip(actual['rooms'],untreated['rooms']))
    assert actual['actual_source_treatment_water_kg_h']==pytest.approx(source_water,abs=1e-13)
    assert source['generated_humidifier_water_kg']==pytest.approx(source_water,abs=1e-13)
    assert source['steam_electricity_kwh']==pytest.approx(source_water*.680,abs=1e-13)
    assert actual_increase==pytest.approx(1.204*41*.001,abs=1e-13)
    assert actual_increase+lost_water==pytest.approx(source_water,abs=1e-13)
    assert abs(actual['global_water_balance_residual_kg'])<1e-12


def test_real_condensing_coil_source_and_room_water_remove_the_same_actual_water():
    v=request(actual_before_coils=dict(temperature_c=30.,humidity_ratio_kg_kg=.012),
        required_final_supply_temperature_c=18.,required_maximum_supply_humidity_ratio_kg_kg=.008,
        cooling_coil=coil().model_dump(mode='json'),dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=BASIS)
    source=unit.calculate(v);actual=downstream_water(source,v['actual_before_coils'])
    assert source['condensed_coil_water_kg']>0.
    assert actual['actual_source_treatment_water_kg_h']==pytest.approx(-source['condensed_coil_water_kg'],abs=1e-12)
    assert source['generated_humidifier_water_kg']==source['steam_electricity_kwh']==0.
    assert abs(source['air_side_first_law_residual_kwh'])<1e-12
    assert abs(actual['global_water_balance_residual_kg'])<1e-12


def test_zero_actual_flow_has_no_imposed_air_state_or_invented_standby():
    r=unit.calculate(request(actual_unit_supply_flow_m3_h=0.))
    assert r['actual_supply_temperature_c']is None and r['actual_supply_humidity_ratio_kg_kg']is None
    assert r['served_heating_kwh']==r['served_cooling_kwh']==r['steam_electricity_kwh']==0.
    assert not r['standby_or_fan_electricity_inferred']
    json.dumps(r,allow_nan=False)


@pytest.mark.parametrize('fault',['humidity_conflict','heater_position','missing_basis','orphan_steam','wrong_air_number','supersaturation'])
def test_unit_source_domain_is_not_repaired_with_assumed_equipment(fault):
    v=request()
    if fault=='humidity_conflict':v['required_minimum_supply_humidity_ratio_kg_kg']=.008;v['required_maximum_supply_humidity_ratio_kg_kg']=.002
    elif fault=='heater_position':v['heating_coil_position']=None
    elif fault=='missing_basis':v.pop('actual_flow_basis')
    elif fault=='orphan_steam':v['steam_generation']=steam_source()
    elif fault=='wrong_air_number':v['actual_before_coils']['temperature_c']=True
    elif fault=='supersaturation':v['actual_before_coils']['humidity_ratio_kg_kg']=.5
    with pytest.raises(ValueError):unit.calculate(v)
