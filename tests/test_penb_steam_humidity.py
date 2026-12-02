from fractions import Fraction

import pytest

from backend import penb_humidity_path as moisture
from backend import penb_steam_humidity as steam


BASIS = dict(title='Synthetic electric steam component fixture', edition='test-2026', sha256='2' * 64,
             locator='Independent rational ledger; not a building or vendor result')


def case(role='actual', **changes):
    h = moisture.ZoneHour(zone_id='a', hour=1, source_basis=BASIS, air_volume_m3=100., site_altitude_m=0.,
        air_temperature_c=20., previous_humidity_ratio_kg_kg=.006,
        minimum_relative_humidity_percent=30., maximum_relative_humidity_percent=60.,
        outdoor=dict(temperature_c=0., relative_humidity_percent=0., source_basis=BASIS),
        mechanical_flow_m3_h=100., infiltration_and_other_outdoor_flow_m3_h=0., adjacent_air=[],
        internal_water_kg_h=0., material_absorption=dict(method='ISO52016-B20-default-zero', water_kg_h=0.))
    actual = moisture.ActualZoneHour(boundary=h, treatment='central', actual_device_source=BASIS,
        actual_mechanical_supply_humidity_ratio_kg_kg=.006)
    if role == 'actual':
        performance = dict(method='CSN730331-A82-electric-electrode-resistance', role=role,
            technology='electric_electrode_or_resistance_steam', applicability_basis=BASIS)
        recovery = dict(method='source-prescribed-actual-moisture-recovery-boundary', role=role,
            applied_moisture_recovery_efficiency=.5, before_steam_humidity_ratio_kg_kg=.003, source_basis=BASIS)
    else:
        performance = dict(method='264-2020-Annex1-Table1-electric-steam-reference', role=role,
            technology='electric_electrode_or_resistance_steam', carrier_selection_basis=BASIS)
        recovery = dict(method='source-prescribed-reference-moisture-recovery-boundary', role=role,
            applied_moisture_recovery_efficiency=.20, before_steam_humidity_ratio_kg_kg=.0012, source_basis=BASIS)
    d = dict(role=role, generator_component_id='steam-a', source_basis=BASIS, actual_moisture=actual, performance=performance, moisture_recovery=recovery,
        air_boundary=dict(method='conventional-AHU-isothermal-steam-source-prescribed-supply-air', role=role,
            zone_id='a', hour=1, flow_scope='single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
            steam_stage_temperature_c=20., final_zone_supply_temperature_c=20., source_basis=BASIS),
        auxiliaries=[], generator_accounting='standalone_humidity_generator_excludes_other_AHU_energy')
    d.update(changes)
    return steam.ElectricSteamHour.model_validate(d)


@pytest.mark.parametrize('role', ['actual', 'classification_reference', 'requirement_reference'])
def test_performance_and_recovery_parameters_are_role_specific(role):
    c = case(role)
    assert steam.efficiency(c.performance) == (.86 if role == 'actual' else .70)
    assert c.moisture_recovery.applied_moisture_recovery_efficiency == (.5 if role == 'actual' else .20)
    assert steam.REFERENCE_DEHUMIDIFICATION_GENERATION_EFFICIENCY == .65


def test_actual_source_efficiency_does_not_change_reference():
    c = case(performance=dict(method='documented-electric-steam-generation-efficiency', role='actual',
        technology='electric_electrode_or_resistance_steam', generation_efficiency=.91, source_basis=BASIS))
    assert steam.efficiency(c.performance) == .91
    assert steam.efficiency(case('classification_reference').performance) == .70


@pytest.mark.parametrize('field', ['performance', 'moisture_recovery', 'air_boundary'])
def test_reference_refuses_an_actual_boundary_or_parameter(field):
    actual = case()
    with pytest.raises(ValueError, match='own performance'):
        case('classification_reference', **{field: getattr(actual, field)})


def test_reference_recovery_rejects_the_mistaken_zero_value():
    d = case('classification_reference').model_dump(mode='json')
    d['moisture_recovery']['applied_moisture_recovery_efficiency'] = 0.
    with pytest.raises(ValueError):
        steam.ElectricSteamHour.model_validate(d)


def test_auxiliary_fraction_ledgers_add_only_the_separate_humidity_route():
    rows = [steam.Auxiliary(component_id='integrated_control', source_basis=BASIS, power_w=30., hourly_operation_fraction=.25,
                accounting='included_in_generation_input'),
            steam.Auxiliary(component_id='feed_pump', source_basis=BASIS, power_w=40., hourly_operation_fraction=.75,
                accounting='separate_humidity_electricity'),
            steam.Auxiliary(component_id='ventilation_fan', source_basis=BASIS, power_w=90., hourly_operation_fraction=.5,
                accounting='existing_external_energy_ledger', external_ledger_id='ventilation.fan-a')]
    r = steam.auxiliary_ledger(rows)
    expected = dict(included_in_generation_input=Fraction(30) * Fraction(1, 4) / 1000,
                    separate_humidity_electricity=Fraction(40) * Fraction(3, 4) / 1000,
                    existing_external_energy_ledger=Fraction(90) * Fraction(1, 2) / 1000)
    assert r['totals_by_accounting_boundary_kwh'] == pytest.approx({key: float(value) for key, value in expected.items()})
    assert r['additive_humidity_electricity_kwh'] == pytest.approx(float(expected['separate_humidity_electricity']))
    with pytest.raises(ValueError, match='only once'):
        steam.auxiliary_ledger(rows + rows[:1])


@pytest.mark.parametrize('changes', [
    dict(accounting='existing_external_energy_ledger', external_ledger_id=None),
    dict(accounting='separate_humidity_electricity', external_ledger_id='ventilation.fan-a'),
    dict(accounting='separate_humidity_electricity', hourly_operation_fraction=1.01),
])
def test_auxiliary_boundary_and_operation_require_valid_input(changes):
    d = dict(component_id='p', source_basis=BASIS, power_w=10., hourly_operation_fraction=1.)
    d.update(changes)
    with pytest.raises(ValueError):
        steam.Auxiliary.model_validate(d)


def test_local_device_and_undocumented_room_heat_are_not_invented():
    d = case().model_dump(mode='json')
    d['actual_moisture'].update(treatment='local', actual_mechanical_supply_humidity_ratio_kg_kg=None, local_added_water_kg_h=.1)
    with pytest.raises(ValueError, match='not a local room'):
        steam.ElectricSteamHour.model_validate(d)
    d = case().model_dump(mode='json')
    d['air_boundary']['additional_room_sensible_gain_w'] = 0.
    with pytest.raises(ValueError, match='room sensible gain'):
        steam.ElectricSteamHour.model_validate(d)


def test_supersaturation_and_steam_water_removal_are_rejected():
    d = case().model_dump(mode='json')
    d['actual_moisture']['actual_mechanical_supply_humidity_ratio_kg_kg'] = .02
    with pytest.raises(ValueError, match='supersaturated'):
        steam.ElectricSteamHour.model_validate(d)
    d['actual_moisture']['actual_mechanical_supply_humidity_ratio_kg_kg'] = .002
    with pytest.raises(ValueError, match='cannot remove water'):
        steam.ElectricSteamHour.model_validate(d)


def with_energy(role='actual', method='ratio', numerator='ISO52016-produced-steam-latent-effect', **changes):
    c = case(role)
    d = c.model_dump(mode='json')
    d['air_boundary'].update(additional_room_sensible_gain_w=0., room_sensible_gain_source=BASIS)
    if method == 'direct':
        d['energy_method'] = dict(method='EN16798-Eq82-direct-delivered-steam-input')
    else:
        d['energy_method'] = dict(method='source-declared-useful-output-to-electricity-input-ratio',
            useful_output_definition=numerator,
            input_definition='generator_electricity_including_declared_integrated_auxiliaries', definition_basis=BASIS)
    d.update(changes)
    return steam.ElectricSteamHour.model_validate(d)


def test_typical_a82_parameter_alone_does_not_invent_an_energy_numerator():
    r = steam.calculate(case())
    assert r['performance_parameter']['generation_efficiency'] == .86
    assert r['performance_parameter']['applied_efficiency'] is None
    assert r['generator_electricity_kwh'] is None
    assert r['humidity_delivered_energy_by_carrier_kwh'] is None
    assert r['room_boundary']['additional_room_sensible_gain_w'] is None
    assert {row['code'] for row in r['requirements']} == {
        'humidity.generator_useful_output_input_boundary', 'humidity.room_sensible_boundary'}


def test_direct_eq82_uses_its_own_water_and_enthalpy_convention_without_eta_division():
    c = with_energy(method='direct')
    r = steam.calculate(c)
    mass = Fraction(301, 250) * 100 * Fraction(3, 1000)
    expected = mass * Fraction(17, 25)
    assert r['generator_electricity_kwh'] == pytest.approx(float(expected))
    assert r['performance_parameter']['applied_efficiency'] is None
    assert r['generator_electricity_kwh'] != pytest.approx(float(expected / Fraction(43, 50)))
    assert r['generation_conversion_loss_kwh'] is None  # No unmodelled physical loss is invented as zero.
    assert r['requirements'] == []
    c.performance = steam.ActualDocumentedElectricSteam(method='documented-electric-steam-generation-efficiency',
        role='actual', technology='electric_electrode_or_resistance_steam', generation_efficiency=.51, source_basis=BASIS)
    assert steam.calculate(c)['generator_electricity_kwh'] == pytest.approx(float(expected))


@pytest.mark.parametrize('role', ['actual', 'classification_reference', 'requirement_reference'])
@pytest.mark.parametrize('numerator', ['ISO52016-produced-steam-latent-effect', 'EN16798-produced-steam-vapour-energy'])
def test_independent_fraction_generation_and_loss_ledgers(role, numerator):
    c = with_energy(role=role, numerator=numerator)
    r = steam.calculate(c)
    dx = Fraction(3, 1000) if role == 'actual' else Fraction(48, 10000)
    mass = Fraction(301, 250) * 100 * dx
    useful = mass * (Fraction(137, 200) if numerator.startswith('ISO') else Fraction(17, 25))
    eta = Fraction(43, 50) if role == 'actual' else Fraction(7, 10)
    generator = useful / eta
    assert r['generator_electricity_kwh'] == pytest.approx(float(generator))
    assert r['latent_ledger']['ratio_useful_output_kwh'] == pytest.approx(float(useful))
    assert r['generation_conversion_loss_kwh'] == pytest.approx(float(generator - useful))
    assert r['latent_ledger']['ratio_useful_output_kwh'] + r['generation_conversion_loss_kwh'] == pytest.approx(r['generator_electricity_kwh'])
    assert r['performance_parameter']['applied_efficiency'] == float(eta)
    assert r['room_boundary']['generator_loss_to_room_assignment'] == 'not_inferred'
    assert r['room_boundary']['additional_room_sensible_gain_w'] == 0.
    assert r['requirements'] == []


def test_documented_actual_ratio_applies_its_own_source_parameter_not_reference_value():
    c = with_energy(performance=dict(method='documented-electric-steam-generation-efficiency', role='actual',
        technology='electric_electrode_or_resistance_steam', generation_efficiency=.91, source_basis=BASIS))
    expected = Fraction(301, 250) * 100 * Fraction(3, 1000) * Fraction(137, 200) / Fraction(91, 100)
    r = steam.calculate(c)
    assert r['generator_electricity_kwh'] == pytest.approx(float(expected))
    assert r['performance_parameter']['applied_efficiency'] == .91


@pytest.mark.parametrize('role', ['classification_reference', 'requirement_reference'])
def test_direct_eq82_does_not_silently_implement_a_reference_eta_bridge(role):
    r = steam.calculate(with_energy(role, method='direct'))
    assert r['generator_electricity_kwh'] is None
    assert r['performance_parameter']['generation_efficiency'] == .70
    assert [q['code'] for q in r['requirements']] == ['humidity.reference_generation_efficiency_boundary']


def test_recovered_water_is_not_sold_again_as_steam_generator_output():
    r = steam.calculate(with_energy())
    ledger = r['water_ledger']
    total = Fraction(301, 250) * 100 * Fraction(6, 1000)
    assert ledger['iso_total_central_signed_kg'] == pytest.approx(float(total))
    assert ledger['iso_upstream_moisture_transfer_kg'] == pytest.approx(float(total / 2))
    assert ledger['iso_generated_steam_kg'] == pytest.approx(float(total / 2))
    assert abs(ledger['iso_split_residual_kg']) < 1e-15
    assert r['latent_ledger']['iso_total_system_latent_effect_kwh'] == pytest.approx(2 * r['latent_ledger']['iso_generated_steam_effect_kwh'])
    assert r['moisture_recovery']['upstream_state_calculation'] == 'source_prescribed_not_predicted_from_parameter_here'


def test_auxiliary_fraction_ledger_is_added_once_to_generation_electricity():
    c = with_energy(auxiliaries=[
        dict(component_id='included', source_basis=BASIS, power_w=30., hourly_operation_fraction=.25, accounting='included_in_generation_input'),
        dict(component_id='separate', source_basis=BASIS, power_w=40., hourly_operation_fraction=.75, accounting='separate_humidity_electricity'),
        dict(component_id='external', source_basis=BASIS, power_w=90., hourly_operation_fraction=.5, accounting='existing_external_energy_ledger', external_ledger_id='ventilation.fan-a')])
    r = steam.calculate(c)
    generator = Fraction(301, 250) * 100 * Fraction(3, 1000) * Fraction(137, 200) / Fraction(43, 50)
    separate = Fraction(40) * Fraction(3, 4) / 1000
    assert r['humidity_delivered_energy_by_carrier_kwh']['electricity'] == pytest.approx(float(generator + separate))
    assert r['separately_known_humidity_auxiliary_electricity_kwh'] == pytest.approx(float(separate))
    c.auxiliaries[0].power_w = 100000.
    with pytest.raises(ValueError, match='exceeds the complete generator'):
        steam.calculate(c)


def test_pressure_density_basis_and_heater_loss_room_port_remain_separate():
    c = with_energy(method='direct')
    c.actual_moisture.boundary.site_altitude_m = 1000.
    r = steam.calculate(c)
    ledger = r['water_ledger']
    assert ledger['density_iso_kg_m3'] == pytest.approx(1.204 * (1 - .00651 * 1000 / 288) ** 4.255)
    assert ledger['density_en16798_kg_m3'] == pytest.approx(1.204 * (1 - .00651 * 1000 / 293) ** 4.255)
    assert ledger['iso_generated_steam_kg'] != pytest.approx(ledger['en16798_generated_steam_kg'])
    assert r['generator_electricity_kwh'] == pytest.approx(ledger['en16798_generated_steam_kg'] * .680)
    assert r['room_boundary']['additional_room_sensible_gain_w'] == 0.


def test_wrong_performance_object_and_missing_ratio_definition_are_rejected():
    with pytest.raises(ValueError, match='performance model'):
        steam.efficiency(case().moisture_recovery)
    d = with_energy().model_dump(mode='json')
    del d['energy_method']['definition_basis']
    with pytest.raises(ValueError):
        steam.ElectricSteamHour.model_validate(d)


def test_public_calculation_revalidates_mutated_role_boundaries():
    c = with_energy('classification_reference')
    c.moisture_recovery.applied_moisture_recovery_efficiency = 0.
    with pytest.warns(UserWarning, match='Pydantic serializer'):
        with pytest.raises(ValueError):
            steam.calculate(c)
