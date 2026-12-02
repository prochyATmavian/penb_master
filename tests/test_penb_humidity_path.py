import copy

import pytest

from backend import penb_humidity_path as m


BASIS = dict(title='Independent component fixture and equipment result', edition='test-2026',
             sha256='1' * 64, locator='Analytical fixture; no building or vendor acceptance')


def zone(**changes):
    row = dict(zone_id='a', hour=1, source_basis=BASIS, air_volume_m3=100., site_altitude_m=0.,
        air_temperature_c=0., previous_humidity_ratio_kg_kg=.002,
        minimum_relative_humidity_percent=30., maximum_relative_humidity_percent=60.,
        outdoor=dict(temperature_c=0., relative_humidity_percent=40., atmospheric_pressure_pa=101325., source_basis=BASIS),
        mechanical_flow_m3_h=60., infiltration_and_other_outdoor_flow_m3_h=10., adjacent_air=[],
        internal_water_kg_h=0., material_absorption=dict(method='ISO52016-B20-default-zero', water_kg_h=0.))
    row.update(changes)
    return m.ZoneHour.model_validate(row)


def ahu(**changes):
    row = dict(zone_id='a', hour=1, source_basis=BASIS, site_altitude_m=0., airflow_m3_h=100.,
        flow_scope='single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
        supply_fan_temperature_rise_k=0., fan_heat_result_source=BASIS, fan_energy_accounting='separate_existing_ventilation_ledger',
        fan_heat_boundary='downstream_of_heater_not_in_upstream_states',
        before_cooling=dict(temperature_c=20., humidity_ratio_kg_kg=.004),
        minimum_supply_humidity_ratio_kg_kg=.006,
        humidifier=dict(kind='steam', source_basis=BASIS, maximum_water_kg_h=1., energy_carrier='external_steam'),
        heater_target_temperature_c=20., actual_heater_thermal_kwh=0., heater_result_source=BASIS)
    row.update(changes)
    return m.AirTreatmentHour.model_validate(row)


def x_at_zero(rh):
    # Direct independent formula at0C: no implementation saturation function.
    partial = 611.2 * rh / 100
    return .622 * partial / (101325 - partial)


@pytest.mark.parametrize('outdoor_rh,internal', [(0., 0.), (40., 0.), (100., 0.), (40., .5)])
@pytest.mark.parametrize('altitude', [0., 1000.])
def test_iso_need_expanded_equations_and_physical_units(outdoor_rh, internal, altitude):
    h = zone(site_altitude_m=altitude, internal_water_kg_h=internal)
    h.outdoor.relative_humidity_percent = outdoor_rh
    r = m.zone_need(h)
    rho = 1.204 * (1 - .00651 * altitude / 288) ** 4.255
    add = max(rho * 70 * (x_at_zero(30) - x_at_zero(outdoor_rh)) - internal
              + rho * 100 * (x_at_zero(30) - .002), 0.)
    remove = max(rho * 70 * (x_at_zero(outdoor_rh) - x_at_zero(60)) + internal
                 + rho * 100 * (.002 - x_at_zero(60)), 0.)
    assert r['humidification_need_water_kg_h'] == pytest.approx(add, abs=1e-15)
    assert r['dehumidification_need_water_kg_h'] == pytest.approx(remove, abs=1e-15)
    assert not (add and remove)
    assert r['humidification_need_latent_w'] == pytest.approx(add * 2466000 / 3600)
    assert r['humidification_need_latent_kwh'] == pytest.approx(add * 2466000 / 3600000)
    assert r['required_mechanical_supply_minimum_x'] == pytest.approx(x_at_zero(outdoor_rh) + add / (60 * rho))
    assert r['required_mechanical_supply_maximum_x'] == pytest.approx(x_at_zero(outdoor_rh) - remove / (60 * rho))


def test_need_uses_previous_adjacent_air_and_signed_material_exchange():
    h = zone(minimum_relative_humidity_percent=50., maximum_relative_humidity_percent=50.,
        adjacent_air=[dict(zone_id='b', flow_m3_h=30., previous_hour_humidity_ratio_kg_kg=.003, source_basis=BASIS)],
        material_absorption=dict(method='externally_calculated_material_exchange', water_kg_h=.04, source_basis=BASIS))
    r = m.zone_need(h)
    expected = max(1.204 * 70 * (x_at_zero(50) - x_at_zero(40))
                   + 1.204 * 30 * (x_at_zero(50) - .003) + .04 + 120.4 * (x_at_zero(50) - .002), 0.)
    assert r['humidification_need_water_kg_h'] == pytest.approx(expected)
    h.material_absorption.water_kg_h = -.04
    assert m.zone_need(h)['humidification_need_water_kg_h'] < r['humidification_need_water_kg_h']


@pytest.mark.parametrize('treatment', ['central', 'local'])
def test_attained_result_hits_limit_only_when_actual_production_supplies_the_need(treatment):
    h = zone(minimum_relative_humidity_percent=50., maximum_relative_humidity_percent=50.)
    need = m.zone_need(h)
    if treatment == 'central':
        c = m.ActualZoneHour(boundary=h, treatment=treatment, actual_device_source=BASIS,
            actual_mechanical_supply_humidity_ratio_kg_kg=need['required_mechanical_supply_minimum_x'])
    else:
        c = m.ActualZoneHour(boundary=h, treatment=treatment, actual_device_source=BASIS,
            local_added_water_kg_h=need['humidification_need_water_kg_h'])
    r = m.zone_actual(c)
    assert r['actual_relative_humidity_percent'] == pytest.approx(50.)
    assert abs(r['water_balance_residual_kg']) < 1e-15
    assert r['delivered_device_energy_kwh'] is None
    # A real unit achieving half the requested water is not silently idealized.
    if treatment == 'central':
        xe = need['outdoor_humidity_ratio_kg_kg']
        c.actual_mechanical_supply_humidity_ratio_kg_kg = (xe + c.actual_mechanical_supply_humidity_ratio_kg_kg) / 2
    else:
        c.local_added_water_kg_h /= 2
    partial = m.zone_actual(c)
    assert partial['below_minimum']
    assert partial['actual_system_added_water_kg_h'] == pytest.approx(need['humidification_need_water_kg_h'] / 2)


def test_local_dehumidification_and_storage_conserve_water():
    h = zone(internal_water_kg_h=.5, minimum_relative_humidity_percent=50., maximum_relative_humidity_percent=50.)
    need = m.zone_need(h)
    c = m.ActualZoneHour(boundary=h, treatment='local', actual_device_source=BASIS,
        local_removed_water_kg_h=need['dehumidification_need_water_kg_h'])
    r = m.zone_actual(c)
    assert r['actual_relative_humidity_percent'] == pytest.approx(50.)
    assert r['actual_system_latent_effect_kwh'] < 0
    assert abs(r['water_balance_residual_kg']) < 1e-15


def test_no_flow_returns_no_fictitious_supply_request_and_supersaturation_is_not_clipped():
    h = zone(mechanical_flow_m3_h=0., infiltration_and_other_outdoor_flow_m3_h=0., internal_water_kg_h=1.)
    r = m.zone_actual(m.ActualZoneHour(boundary=h, treatment='unconditioned'))
    assert r['required_mechanical_supply_minimum_x'] is None
    assert r['required_mechanical_supply_maximum_x'] is None
    assert r['actual_relative_humidity_percent'] > 100.
    assert r['above_maximum']
    assert r['unresolved_requirements'] == ['zone_condensation_model']
    assert r['actual_system_added_water_kg_h'] == 0
    assert abs(r['water_balance_residual_kg']) < 1e-15


@pytest.mark.parametrize('change', [
    dict(material_absorption=dict(method='ISO52016-B20-default-zero', water_kg_h=.1)),
    dict(material_absorption=dict(method='externally_calculated_material_exchange', water_kg_h=.1)),
    dict(minimum_relative_humidity_percent=70.), dict(air_volume_m3=0.),
    dict(outdoor=dict(temperature_c=0., relative_humidity_percent=40., atmospheric_pressure_pa=90000., source_basis=BASIS)),
    dict(interval_seconds=1800),
    dict(adjacent_air=[dict(zone_id='a', flow_m3_h=30., previous_hour_humidity_ratio_kg_kg=.003, source_basis=BASIS)]),
])
def test_missing_source_or_invalid_zone_input_is_rejected(change):
    with pytest.raises(ValueError):
        zone(**change)


def test_mutated_inputs_and_negative_water_are_rechecked_at_public_boundary():
    h = zone()
    h.mechanical_flow_m3_h = float('nan')
    with pytest.raises(ValueError):
        m.zone_need(h)
    h = zone(material_absorption=dict(method='externally_calculated_material_exchange', water_kg_h=100., source_basis=BASIS))
    with pytest.raises(ValueError, match='negative water'):
        m.zone_need(h)


def test_steam_uses_explicit_carrier_and_en16798_constants_not_iso_latent_conversion():
    r = m.air_treatment(ahu())
    water = 1.204 * 100 * .002
    assert r['humidification_water_kg'] == pytest.approx(water)
    assert r['steam_delivered_energy_kwh'] == pytest.approx(water * .680)
    assert r['ahu_total_delivered_energy_by_carrier_kwh'] == pytest.approx(dict(external_steam=water * .680))
    assert r['humidification_sensible_effect_kwh'] == 0
    assert r['final_supply_temperature_c'] == 20.
    assert r['steam_delivered_energy_kwh'] != pytest.approx(water * 2466000 / 3600000)


@pytest.mark.parametrize('control,power', [('NO_CTRL', 0.), ('ON_OFF', 1.), ('SPEED', 2.5)])
def test_adiabatic_reheat_latent_sensible_and_pump_control_are_independent(control, power):
    latent = 1.204 * 100 * .002 * .680
    c = ahu(humidifier=dict(kind='adiabatic', source_basis=BASIS, maximum_water_kg_h=1.,
        design_water_kg_h=1.,
        pump_control=control, design_airflow_m3_h=100., specific_pump_energy_wh_m3=.1),
        actual_heater_thermal_kwh=latent)
    r = m.air_treatment(c)
    pump = .01 * (.2408 ** power)
    assert r['humidifier_auxiliary_electricity_kwh'] == pytest.approx(pump)
    assert r['steam_delivered_energy_kwh'] == 0
    assert r['humidification_sensible_effect_kwh'] == pytest.approx(-latent)
    assert r['required_reheat_thermal_kwh'] == pytest.approx(latent)
    assert r['final_supply_temperature_c'] == pytest.approx(20.)
    assert r['humidifier_temperature_drop_k'] == pytest.approx(.680 * .002 / .000279)
    assert r['ahu_total_delivered_energy_by_carrier_kwh'] == pytest.approx(dict(electricity=pump))
    assert r['unresolved_requirements'] == ['heating_generation_carrier_energy', 'PENB_end_use_allocation_of_AHU_thermal_and_carrier_totals']


def test_cooling_thermal_exchange_is_not_compressor_electricity_and_binds_actual_source_result():
    sensible = 120.4 * .000279 * 13
    latent = 120.4 * .680 * .005
    c = ahu(before_cooling=dict(temperature_c=25., humidity_ratio_kg_kg=.012),
        cooling_outlet=dict(temperature_c=12., humidity_ratio_kg_kg=.007), cooling_outlet_source=BASIS,
        minimum_supply_humidity_ratio_kg_kg=.006, humidifier=None, heater_target_temperature_c=12.,
        generator_energy=[dict(service='cooling', served_thermal_kwh=sensible + latent, carrier='electricity',
                              delivered_kwh=.19, source_basis=BASIS)])
    r = m.air_treatment(c)
    assert r['cooling_sensible_exchange_kwh'] == pytest.approx(sensible)
    assert r['cooling_latent_exchange_kwh'] == pytest.approx(latent)
    assert r['cooling_total_exchange_kwh'] == pytest.approx(sensible + latent)
    assert r['ahu_total_delivered_energy_by_carrier_kwh'] == dict(electricity=.19)
    assert r['unresolved_requirements'] == ['cooling_vs_dehumidification_purpose_allocation_Eq81', 'PENB_end_use_allocation_of_AHU_thermal_and_carrier_totals']
    c.generator_energy[0].served_thermal_kwh += .1
    with pytest.raises(ValueError, match='exact AHU'):
        m.air_treatment(c)


def test_absent_humidifier_and_unproven_generation_do_not_disappear_as_zero_energy():
    r = m.air_treatment(ahu(humidifier=None, actual_heater_thermal_kwh=.1))
    assert r['final_supply_humidity_ratio_kg_kg'] == .004
    assert r['humidification_water_kg'] == 0
    assert r['unresolved_requirements'] == ['heating_generation_carrier_energy', 'PENB_end_use_allocation_of_AHU_thermal_and_carrier_totals']


def test_ahu_capacity_is_checked_without_inventing_a_clamp_or_a_perfect_actual_state():
    c = ahu()
    c.humidifier.maximum_water_kg_h = .1
    with pytest.raises(ValueError, match='exceeds documented'):
        m.air_treatment(c)


def test_distinct_altitude_conventions_and_exact_central_zone_hour_flow_binding():
    h = zone(mechanical_flow_m3_h=100., site_altitude_m=1000.)
    c = ahu(site_altitude_m=1000.)
    r = m.bind_central_supply(h, c)
    assert r['zone']['density_kg_m3'] == pytest.approx(1.204 * (1 - .00651 * 1000 / 288) ** 4.255)
    assert r['air_treatment']['constants']['density_kg_m3'] == pytest.approx(1.204 * (1 - .00651 * 1000 / 293) ** 4.255)
    assert r['zone']['actual_humidity_ratio_kg_kg'] != .006  # A supply value is not the zone humidity.
    for attr, value in [('hour', 2), ('zone_id', 'b'), ('airflow_m3_h', 99.), ('site_altitude_m', 0.)]:
        changed = copy.deepcopy(c)
        setattr(changed, attr, value)
        with pytest.raises(ValueError):
            m.bind_central_supply(h, changed)


def test_invalid_route_and_unsupported_coil_or_reheat_states_fail_explicitly():
    with pytest.raises(ValueError):
        m.ActualZoneHour(boundary=zone(), treatment='unconditioned', local_added_water_kg_h=.1)
    with pytest.raises(ValueError):
        m.ActualZoneHour(boundary=zone(), treatment='central', actual_mechanical_supply_humidity_ratio_kg_kg=.01)
    with pytest.raises(ValueError):
        ahu(cooling_outlet=dict(temperature_c=10., humidity_ratio_kg_kg=.004))
    with pytest.raises(ValueError, match='must not heat'):
        m.air_treatment(ahu(cooling_outlet=dict(temperature_c=21., humidity_ratio_kg_kg=.004), cooling_outlet_source=BASIS))
    with pytest.raises(ValueError, match='reheat stage'):
        m.air_treatment(ahu(heater_target_temperature_c=19.))


@pytest.mark.parametrize('kind', ['steam', 'adiabatic'])
def test_impossible_saturated_supply_is_not_labelled_as_attained(kind):
    device = dict(kind=kind, source_basis=BASIS, maximum_water_kg_h=10.)
    if kind == 'steam':
        device['energy_carrier'] = 'electricity'
    else:
        device.update(design_water_kg_h=10., pump_control='ON_OFF', design_airflow_m3_h=100., specific_pump_energy_wh_m3=.1)
    with pytest.raises(ValueError, match='attained vapour-only'):
        m.air_treatment(ahu(minimum_supply_humidity_ratio_kg_kg=.02, humidifier=device))


def test_pump_design_water_and_available_production_capacity_are_distinct():
    device = dict(kind='adiabatic', source_basis=BASIS, maximum_water_kg_h=1., design_water_kg_h=.5,
        pump_control='ON_OFF', design_airflow_m3_h=100., specific_pump_energy_wh_m3=.1)
    r = m.air_treatment(ahu(humidifier=device))
    assert r['humidifier_auxiliary_electricity_kwh'] == pytest.approx(.01 * .2408 / .5)
    device['design_water_kg_h'] = .2
    with pytest.raises(ValueError, match='design flow'):
        m.air_treatment(ahu(humidifier=device))


def test_supply_fan_heat_is_bound_but_its_electricity_keeps_existing_fan_ledger():
    r = m.air_treatment(ahu(supply_fan_temperature_rise_k=2.))
    assert r['final_supply_temperature_c'] == 22.
    assert r['fan_energy_accounting'] == 'separate_existing_ventilation_ledger'
    assert 'electricity' not in r['ahu_total_delivered_energy_by_carrier_kwh']
    with pytest.raises(ValueError):
        ahu(flow_scope='recirculating_shared_AHU')
    with pytest.raises(ValueError):
        ahu(fan_heat_boundary='already_in_before_cooling')


def test_off_route_keeps_external_standby_and_never_creates_a_supply_state():
    c = m.InactiveAirTreatmentHour(zone_id='a', hour=1, source_basis=BASIS, site_altitude_m=0.,
        flow_scope='single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
        standby_method='externally_calculated_standby', standby_delivered_energy_by_carrier_kwh=dict(electricity=.002))
    r = m.bind_central_supply(zone(mechanical_flow_m3_h=0.), c)
    assert r['air_treatment']['final_supply_temperature_c'] is None
    assert r['air_treatment']['final_supply_humidity_ratio_kg_kg'] is None
    assert r['air_treatment']['ahu_total_delivered_energy_by_carrier_kwh'] == dict(electricity=.002)
    assert r['zone']['treatment'] == 'unconditioned'
    assert r['zone']['actual_system_added_water_kg_h'] == 0.
    c.airflow_m3_h = 1.
    with pytest.raises(ValueError):
        m.air_treatment(c)
