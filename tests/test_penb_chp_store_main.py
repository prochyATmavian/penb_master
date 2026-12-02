"""Independent checks of the actual native CHP and collector connection."""
from copy import deepcopy
import hashlib
import math

import pytest

from backend import epb_building, penb_chp_annual, penb_chp_store_main as main, penb_climate
from backend.penb_assessment_models import Assessment
from test_penb_chp_store_electricity import PRIORITY
from test_penb_chp_store_port import charger
from test_penb_pipeline_technologies import native_case
from test_penb_solar_thermal_hourly import spec
from test_penb_stratified_store15316 import basis


def _series(first=0., second=0.):
    return [first, second] + [0.] * 8758


def _configuration():
    return Assessment(
        constructions={'wall': {'kind': 'wall', 'u_w_m2k': 1., 'capacity_j_m2k': 0.}},
        reference_un20={'wall': .3},
        reference_values_basis='Synthetic witness reference placeholder',
        zones={'Z1': {'profile_id': 'Obyt1'}},
        heating={'distribution_efficiency': .8, 'emission_efficiency': .625,
                 'auxiliary_active_w': 0.},
        hot_water={'hot_c': 50., 'storage_l': 0., 'storage_loss_wh_l_day': 0.,
                   'pipe_length_m': 6., 'pipe_loss_wh_m_day': 120.,
                   'pipe_loss_operation': 'draw_hours', 'pipe_loss_basis': basis(),
                   'generator': {'distribution_efficiency': 1., 'emission_efficiency': 1.,
                                 'auxiliary_active_w': 0.}},
    )


@pytest.fixture(scope='module')
def source():
    raw = native_case().model_dump(mode='python')
    raw['zones'] = raw['zones'][:1]
    zone = raw['zones'][0]
    zone.update(heating_capacity_w=5000., cooling_capacity_w=0.)
    climate = penb_climate.hourly()
    for index, (hour, weather) in enumerate(zip(zone['hours'], climate[-744:] + climate, strict=True)):
        hour.update(temperature_c=weather['temperature_c'], internal_gains_w=0., airflow_m3_h=5.,
                    heating_enabled=index == 744, cooling_enabled=False)
    case = epb_building.Building.model_validate(raw)
    thermal = epb_building.calculate(case, include_hourly=True)
    services = {'zones': {'Z1': {'dhw_l': _series(10.), 'lighting_kwh': _series(.2, .25),
                                 'mechanical_flow_m3_h': _series()}},
                'other_electricity_kwh': _series(.3, .1)}
    return dict(case=case, thermal=thermal, services=services, configuration=_configuration())


def _design(source):
    unit = charger()
    unit['profile'].location = 'EXT'
    unit['profile'].recoverable_zone_id = None
    collector = spec().collector.model_dump(mode='python')
    collector.update(area_m2=1., loop_location={'code': 'OUT', 'source_basis': basis()})
    return dict(source_basis=basis(), charger=unit,
                collector={'product': collector, 'solar_heat_exchanger_w_k': 250.,
                           'connection_basis': basis(), 'interpretation_basis': basis()},
                physical_input_sha256=hashlib.sha256(source['case'].model_dump_json().encode()).hexdigest(),
                services_sha256=penb_chp_annual.digest(source['services']),
                configuration_sha256=penb_chp_annual.digest(source['configuration'].model_dump(mode='json')),
                initial_layer_temperatures_c=[60., 60.], initial_collector_return_c=30.,
                initial_stock_basis=basis(), available_power_kw=_series(0., 2.),
                availability_basis=basis(), electrical_service_priority=PRIORITY[:],
                electrical_priority_basis=basis(), collector_auxiliary_service='dhw',
                collector_auxiliary_basis=basis())


def test_prepare_uses_native_heat_and_taps_without_inventing_a_generator(source):
    request, _ = main.prepare(_design(source), **source)
    thermal = source['thermal']['hourly'][0]['zones']['Z1']['power_w'] / 1000
    assert thermal > 0.
    hour, idle = request.schedule.hours[:2]
    assert hour.heating_draw_kwh == pytest.approx(2. * thermal)
    assert hour.dhw_draw_kwh == pytest.approx(10. * 4.18 * 40. / 3600. + .03)
    assert idle.heating_draw_kwh == idle.dhw_draw_kwh == 0.
    assert request.electricity.hours[0].service_load_kwh['lighting'] == .2
    assert request.electricity.hours[1].non_epb_load_kwh == .1
    assert all(row.accepted_solar_input_kwh == 0. for row in request.schedule.hours)
    assert hour.solar.incident_irradiance_w_m2 == 0.
    assert any(row.solar.incident_irradiance_w_m2 > 0. for row in request.schedule.hours)
    assert [row.id for row in request.schedule.hours] == [row.hour_id for row in request.electricity.hours]
    assert len(request.schedule.hours) == 8760


@pytest.mark.parametrize('changed', ['services', 'configuration', 'thermal', 'duplicate_auxiliary'])
def test_mismatched_or_overlapping_current_source_boundaries_are_rejected(source, changed):
    design = _design(source)
    operands = dict(source)
    if changed == 'services':
        operands['services'] = deepcopy(source['services'])
        operands['services']['zones']['Z1']['dhw_l'][0] += 1.
    elif changed == 'configuration':
        operands['configuration'] = source['configuration'].model_copy(deep=True)
        operands['configuration'].heating.emission_efficiency = .7
    elif changed == 'thermal':
        operands['thermal'] = dict(source['thermal'], input_sha256='0' * 64)
    else:
        operands['configuration'] = source['configuration'].model_copy(deep=True)
        operands['configuration'].hot_water.generator.auxiliary_active_w = 12.
        design['configuration_sha256'] = penb_chp_annual.digest(
            operands['configuration'].model_dump(mode='json'))
    with pytest.raises(ValueError):
        main.prepare(design, **operands)


def _assert_stock_and_electrical_closure(book):
    thermal, electricity = book['store'], book['hourly']
    assert len(thermal['hourly']) == len(electricity) == 8760
    assert thermal['full_year']
    assert thermal['totals']['CHP_charge_kwh'] > 0.
    assert thermal['totals']['accepted_solar_input_kwh'] > 0.
    assert thermal['totals']['dhw_output_kwh'] > 0.
    for index, (heat, power) in enumerate(zip(thermal['hourly'], electricity, strict=True)):
        tank, product, collector = heat['tank'], heat['CHP'], heat['collector']
        assert heat['hour_id'] == power['hour_id']
        opening = heat['storage_stock_start_relative_to_cold_inlet_kwh']
        closing = heat['storage_stock_end_relative_to_cold_inlet_kwh']
        assert opening + heat['CHP_charge_kwh'] + collector['accepted_solar_kwh'] == pytest.approx(
            closing + tank['heating_output_kwh'] + tank['dhw_output_kwh'] + tank['signed_loss_kwh'],
            abs=1e-8)
        if index:
            assert opening == thermal['hourly'][index - 1]['storage_stock_end_relative_to_cold_inlet_kwh']
        assert product['fuel_input_kwh'] == pytest.approx(
            heat['CHP_charge_kwh'] + product['electric_output_kwh'] + product['generation_loss_kwh'])
        assert power['electrical_load_by_service_kwh']['dhw'] == pytest.approx(
            collector['pump_kwh'] + collector['controller_kwh'])
        assert product['electric_output_kwh'] + power['total_grid_input_kwh'] == pytest.approx(
            math.fsum(power['electrical_load_by_service_kwh'].values()) + power['non_epb_load_kwh']
            + product['auxiliary_electricity_kwh'] + power['physical_grid_export_kwh'], abs=1e-12)
    assert not book['method_normative_acceptance']
    assert not book['can_issue']


def test_committed_actual_year_closes_both_services_and_terminal_bus(source, monkeypatch):
    original = main.store.calculate_joint_schedule
    invocations = []

    def solve(schedule):
        invocations.append(schedule)
        return original(schedule)

    monkeypatch.setattr(main.store, 'calculate_joint_schedule', solve)
    design = _design(source)
    design['trace_heat_origins'] = True
    design['charge_service_evidence'] = dict(source_basis=basis(),
        boundary='controller_assigned_CHP_output_at_store_inlet',
        hours={'2': [dict(heating_kwh=.5, dhw_kwh=1.5)]})
    design['chp_resource_split'] = dict(source_basis=basis(), thermal_fuel_fraction=.8,
        fuel_carrier='gas', fuel_carrier_basis=basis(), export_evidence=dict(source_basis=basis(),
            grid_connection_basis=basis(), production_location='on_assessed_building',
            producer_allocation='only_assessed_building', connection='surplus_to_public_grid',
            surplus_handling='all_unconsumed_net_CHP_production_exported_to_grid', non_epb_local_benefit='not_claimed'))
    design['collector_service_allocation'] = dict(source_basis=basis(), default_service='dhw',
        boundary='controller_assigned_collector_heat_at_store_inlet')
    result = main.calculate(design, **source)
    assert len(invocations) == 1
    assert result['actual_only'] and not result['can_issue']
    assert not result['method_normative_acceptance']
    assert result['source_binding']['services_sha256'] == design['services_sha256']
    assert result['source_binding']['weather']['climate_sha256'] == penb_climate.EXPECTED_SHA256

    expected = {'heating': 2. * source['thermal']['annual_heating_need_kwh'],
                'dhw': 10. * 4.18 * 40. / 3600. + .03}
    for service, port in result['thermal_service_ports'].items():
        assert port['required_kwh'] == pytest.approx(expected[service])
        assert port['delivered_kwh'] + port['unmet_kwh'] == pytest.approx(expected[service])
        assert port['physical_withdrawal_kwh_by_origin'] == pytest.approx(dict(
            initial=port['delivered_kwh'], chp=0., collector=0., unattributed_ambient=0.))

    book = result['physical_result']
    charge = result['CHP_charge_service_output']
    assert charge['totals'] == dict(heating_kwh=.5, dhw_kwh=1.5)
    fuel = result['CHP_fuel_resources']
    assert fuel['totals'] == pytest.approx(dict(heating_fuel_lhv_kwh=.83, dhw_fuel_lhv_kwh=2.49,
                                             electricity_production_fuel_lhv_kwh=.83))
    assert fuel['charge_evidence_sha256'] == charge['evidence_sha256']
    destinations = result['CHP_electricity_fuel_destinations']['totals_fuel_lhv_kwh']
    assert destinations == pytest.approx(dict(EPB_self_use=.83*.251/.94, non_EPB_self_use=.83*.1/.94,
        physical_grid_export=.83*.589/.94, unassigned_zero_NET=0.))
    auxiliaries = result['CHP_auxiliary_service_electricity']['totals_kwh']
    assert auxiliaries['indexed'] == auxiliaries['own'] == pytest.approx(dict(heating=.015, dhw=.045))
    assert auxiliaries['grid'] == dict(heating=0., dhw=0.)
    indicators = result['CHP_working_energy_subtotals']
    retained = 3.32 + .83*.251/.94
    pump = .02 * math.fsum(row['collector']['pump_runtime_h'] for row in book['store']['hourly'])
    assert indicators['retained_fuel_lhv_kwh'] == pytest.approx(retained)
    assert indicators['fuel_and_electricity_delivered_subtotal_kwh'] == pytest.approx(retained + .45 + 8.76 + pump + .06)
    assert indicators['nonrenewable_primary_step_A_subtotal_kwh'] == pytest.approx(retained + 2.1*(.45 + 8.76 + pump - .251))
    assert indicators['includes_optional_step_B_credit']
    assert indicators['grid_step_A_credit_kwh'] == pytest.approx(.83*.589/.94)
    assert indicators['grid_step_B_credit_kwh'] == pytest.approx(.589*2.1)
    assert indicators['nonrenewable_primary_step_B_subtotal_kwh'] == pytest.approx(
        4.15 + 2.1*(.45 + 8.76 + pump - .251) - .83*.1/.94 - .589*2.1)
    policy = main.Design.model_validate(design).chp_resource_split.model_copy(update={'export_evidence': None})
    without_export = main._energy_subtotals(policy, fuel, result['CHP_electricity_fuel_destinations'],
        result['CHP_auxiliary_service_electricity'], book)
    assert without_export['nonrenewable_primary_step_B_subtotal_kwh'] == pytest.approx(
        indicators['nonrenewable_primary_step_A_subtotal_kwh'])
    solar_heat = math.fsum(row['collector']['collector_kwh'] - row['collector']['loop_loss_kwh']
                           for row in book['store']['hourly'])
    assert solar_heat > 0.
    assert indicators['solar_thermal_delivered_kwh'] == pytest.approx(dict(heating=0., dhw=solar_heat))
    assert indicators['delivered_including_solar_thermal_kwh'] == pytest.approx(
        indicators['fuel_and_electricity_delivered_subtotal_kwh'] + solar_heat)
    assert book['store']['hourly'][1]['tank']['dhw_output_kwh'] == 0.
    _assert_stock_and_electrical_closure(book)
    first, second = book['hourly'][:2]
    assert first['total_grid_input_kwh'] == pytest.approx(.501)
    assert second['gross_electric_output_kwh'] == pytest.approx(1.)
    assert second['external_generator_auxiliary_kwh'] == pytest.approx(.06)
    assert second['EPB_self_use_kwh'] == pytest.approx(.251)
    assert second['non_EPB_self_use_kwh'] == pytest.approx(.1)
    assert second['total_grid_input_kwh'] == 0.
    assert second['physical_grid_export_kwh'] == pytest.approx(.589)


def test_initially_cold_tank_reports_both_unserved_needs_without_fallback(source):
    design = _design(source)
    design['initial_layer_temperatures_c'] = [25., 25.]
    design['available_power_kw'] = _series(2.)
    result = main.calculate(design, **source)
    for service, port in result['thermal_service_ports'].items():
        assert port['required_kwh'] > 0., service
        assert port['delivered_kwh'] == 0., service
        assert port['unmet_kwh'] == port['required_kwh'], service
    thermal = result['physical_result']['store']
    assert thermal['hourly'][0]['CHP_charge_kwh'] == pytest.approx(2.)
    assert thermal['hourly'][0]['tank']['stored_energy_change_kwh'] == pytest.approx(2.)
    assert thermal['totals']['CHP_fuel_lhv_kwh'] == pytest.approx(4.15)
    assert not result['can_issue']


def _with_subhour_profile(source, hour_id='1'):
    design = _design(source)
    design['charger']['control'] = 'whole_interval_heat_led_deenergize_below_minimum'
    design['split_hours'] = {hour_id: {
        'thermal': {'profile_basis': basis(), 'portions': [
            {'duration_fraction': .25, 'heating_fraction': .4, 'dhw_fraction': .8},
            {'duration_fraction': .75, 'heating_fraction': .6, 'dhw_fraction': .2},
        ]},
        'electrical': {'source_basis': basis(), 'portions': [
            {'service_load_fraction': dict.fromkeys(PRIORITY, .25) | {'lighting': .75}, 'non_epb_load_fraction': 0.},
            {'service_load_fraction': dict.fromkeys(PRIORITY, .75) | {'lighting': .25}, 'non_epb_load_fraction': 1.},
        ]},
    }}
    return design


def test_project_annual_split_preserves_native_heat_and_electricity(source):
    design = _with_subhour_profile(source)
    design['collector_service_allocation'] = dict(source_basis=basis(), default_service='dhw',
        boundary='controller_assigned_collector_heat_at_store_inlet', hours={'1': ['heating', 'dhw']})
    result = main.calculate(design, **source)
    physical = result['physical_result']
    heat, power = physical['store']['hourly'], physical['hourly']
    assert len(heat) == len(power) == 8760
    assert physical['store']['full_year']
    first_hour = heat[0]
    assert first_hour['heating_requested_kwh'] == pytest.approx(2. * source['thermal']['annual_heating_need_kwh'])
    assert first_hour['dhw_requested_kwh'] == pytest.approx(10. * 4.18 * 40. / 3600. + .03)
    assert [p['dhw_requested_kwh'] for p in first_hour['subintervals']] == pytest.approx(
        [.8 * first_hour['dhw_requested_kwh'], .2 * first_hour['dhw_requested_kwh']])
    assert heat[1]['collector']['previous_return_c'] == first_hour['collector']['return_c']
    assert power[0]['electrical_load_by_service_kwh']['lighting'] == pytest.approx(.2)
    assert power[0]['non_epb_load_kwh'] == pytest.approx(.3)
    assert [p['electrical_load_by_service_kwh']['lighting'] for p in power[0]['subintervals']] == pytest.approx([.15, .05])
    assert [p['non_epb_load_kwh'] for p in power[0]['subintervals']] == pytest.approx([0., .3])
    assert power[0]['collector_auxiliary_service'] == 'mixed'
    assert power[0]['electrical_load_by_service_kwh']['heating'] == pytest.approx(.00025)
    assert power[0]['electrical_load_by_service_kwh']['dhw'] == pytest.approx(.00075)
    assert power[0]['total_grid_input_kwh'] == pytest.approx(.501)
    assert physical['store']['storage_balance_residual_kwh'] == pytest.approx(0., abs=1e-9)
    expected_profiles = main.Design.model_validate(design).model_dump(mode='json')['split_hours']
    assert result['source_binding']['split_hour_profiles_sha256'] == penb_chp_annual.digest(expected_profiles)
    assert not result['can_issue'] and not result['method_normative_acceptance']
    design['split_hours']['1']['electrical']['portions'][0]['collector_auxiliary_service'] = 'dhw'
    with pytest.raises(ValueError, match='odporuje doložené službě kolektoru'):
        main.prepare(design, **source)


def test_project_rejects_split_profile_outside_native_year(source):
    with pytest.raises(ValueError, match='existující hodiny nativního roku'):
        main.prepare(_with_subhour_profile(source, '8761'), **source)


def test_collector_assignment_can_use_different_services_in_one_hour(source):
    design = _with_subhour_profile(source)
    design['collector_service_allocation'] = dict(source_basis=basis(), default_service='dhw',
        boundary='controller_assigned_collector_heat_at_store_inlet', hours={'1': ['heating', 'dhw']})
    allocation = main.Design.model_validate(design).collector_service_allocation
    parts = [dict(collector=dict(accepted_solar_kwh=kwh)) for kwh in (.25, .5)]
    book = dict(hourly=[dict(hour_id='1', subintervals=parts)], totals=dict(accepted_solar_input_kwh=.75))
    assert main._collector_charge_by_service(allocation, book)['totals_kwh'] == dict(heating=.25, dhw=.5)
    design['collector_service_allocation']['hours']['1'].pop()
    with pytest.raises(ValueError, match='všechny kroky'):
        main.Design.model_validate(design)


@pytest.mark.parametrize(('hours', 'message'), [
    ({'2': [dict(heating_kwh=0., dhw_kwh=0.)]}, 'chybí doložený rozpis'),
    ({'1': [dict(heating_kwh=1., dhw_kwh=1.5)]}, 'krok 1'),
    ({'1': [dict(heating_kwh=1., dhw_kwh=1.)], '2': [dict(heating_kwh=1e-15, dhw_kwh=0.)]}, 'stav vypnutí'),
])
def test_charge_evidence_must_match_committed_charging(hours, message):
    evidence = main.ChargeServiceEvidence(source_basis=basis(),
        boundary='controller_assigned_CHP_output_at_store_inlet', hours=hours)
    book = {'hourly': [dict(hour_id='1', CHP_charge_kwh=2.), dict(hour_id='2', CHP_charge_kwh=0.)]}
    with pytest.raises(ValueError, match=message):
        main._charge_service_output(evidence, book)


def test_fuel_split_requires_service_evidence(source):
    design = _design(source)
    design['chp_resource_split'] = dict(source_basis=basis(), thermal_fuel_fraction=.8)
    with pytest.raises(ValueError, match='vyžaduje doložený rozpis nabíjení'):
        main.Design.model_validate(design)


def test_fuel_split_uses_each_subinterval_fuel_rate_before_summing():
    evidence = main.ChargeServiceEvidence(source_basis=basis(),
        boundary='controller_assigned_CHP_output_at_store_inlet',
        hours={'1': [dict(heating_kwh=1., dhw_kwh=0.), dict(heating_kwh=0., dhw_kwh=1.)]})
    committed = {'hourly': [dict(hour_id='1', subintervals=[
        dict(CHP_charge_kwh=1., CHP_fuel_lhv_kwh=2.), dict(CHP_charge_kwh=1., CHP_fuel_lhv_kwh=3.)])],
        'totals': {'CHP_fuel_lhv_kwh': 5.}}
    policy = main.CHPResourceSplit(source_basis=basis(), thermal_fuel_fraction=.5)
    allocation = main._allocate_fuel_resources(policy, main._charge_service_output(evidence, committed), committed)
    assert allocation['totals'] == dict(heating_fuel_lhv_kwh=1., dhw_fuel_lhv_kwh=1.5,
                                         electricity_production_fuel_lhv_kwh=2.5)


def test_electric_fuel_destinations_keep_zero_net_fuel_separate_and_use_actual_subintervals():
    fuel = {'hourly': {'1': [dict(electricity_production_fuel_lhv_kwh=1.),
                             dict(electricity_production_fuel_lhv_kwh=2.)]},
            'totals': {'electricity_production_fuel_lhv_kwh': 3.}}
    electrical = {'hourly': [dict(hour_id='1', subintervals=[
        dict(usable_NET_electricity_kwh=1., EPB_self_use_kwh=0., non_EPB_self_use_kwh=.25,
             physical_grid_export_kwh=.75),
        dict(usable_NET_electricity_kwh=0., EPB_self_use_kwh=0., non_EPB_self_use_kwh=0.,
             physical_grid_export_kwh=0.)])], 'electricity_input_sha256': 'a'*64}
    result = main._electricity_fuel_destinations(fuel, electrical)
    assert result['totals_fuel_lhv_kwh'] == dict(EPB_self_use=0., non_EPB_self_use=.25,
                                               physical_grid_export=.75, unassigned_zero_NET=2.)
    assert not result['statutory_destination_allocation_complete']


def test_net_product_books_only_external_grid_auxiliary_deficit():
    charge = {'hourly': {'1': [dict(heating_kwh=0., dhw_kwh=1.)]}, 'evidence_sha256': 'a'*64}
    electric = {'hourly': [dict(hour_id='1', external_generator_auxiliary_kwh=.2,
                                generator_auxiliary_grid_input_kwh=.05)],
                'electrical_output_boundary': 'net_product_output_active_aux_already_included',
                'totals': dict(external_generator_auxiliary_kwh=.2, generator_auxiliary_grid_input_kwh=.05)}
    actual = main._auxiliary_service_electricity(charge, electric)['totals_kwh']
    assert actual['indexed'] == actual['grid'] == dict(heating=0., dhw=.05)
    assert actual['own'] == dict(heating=0., dhw=0.)


def test_project_initializes_method_a_from_the_heater_and_its_affected_layers(source):
    design = _design(source)
    layout = design['charger']['layout']
    heater, = layout.heaters_in_priority_order
    heater.layer = layout.heating_connection_layer = 2
    design['method_a_initialization'] = dict(source_basis=basis(), heater_id_by_layer={2: heater.physical_source_id})
    with pytest.raises(ValueError, match='jediný zdroj teplot'):
        main.prepare(design, **source)
    del design['initial_layer_temperatures_c'], design['initial_stock_basis']
    request, binding = main.prepare(design, **source)
    assert request.schedule.initial_layer_temperatures_c == [10., 60.]
    assert binding['stock_boundary'] == 'method_a_declared_heater_setpoints'
    design['method_a_initialization']['heater_id_by_layer'][1] = heater.physical_source_id
    with pytest.raises(ValueError, match='právě všem ovlivněným vrstvám'):
        main.prepare(design, **source)


def test_multiple_native_zones_use_one_shared_store_and_one_pipe_loss(source):
    operands = dict(source)
    raw = source['case'].model_dump(mode='python')
    second = deepcopy(raw['zones'][0])
    second['id'] = 'Z2'
    raw['zones'].append(second)
    operands['case'] = epb_building.Building.model_validate(raw)
    operands['thermal'] = epb_building.calculate(operands['case'], include_hourly=True)
    operands['services'] = deepcopy(source['services'])
    operands['services']['zones']['Z2'] = dict(dhw_l=_series(20.), lighting_kwh=_series(.3),
                                               mechanical_flow_m3_h=_series())
    operands['configuration'] = source['configuration'].model_copy(deep=True)
    operands['configuration'].zones['Z2'] = operands['configuration'].zones['Z1'].model_copy()
    request, binding = main.prepare(_design(operands), **operands)
    assert binding['thermal_zone_ids'] == ['Z1', 'Z2']
    hour = request.schedule.hours[0]
    assert hour.heating_draw_kwh == pytest.approx(4. * source['thermal']['annual_heating_need_kwh'])
    assert hour.dhw_draw_kwh == pytest.approx(30. * 4.18 * 40. / 3600. + .03)
    assert request.electricity.hours[0].service_load_kwh['lighting'] == pytest.approx(.5)


def test_working_reference_roles_use_physical_tank_volume_without_actual_sources(source):
    from backend import penb_project_adapter, penb_workflow
    from backend.models import demo_document
    from test_penb_workflow import supplied

    doc = supplied(demo_document('Reference store witness'), profile='Obyt1', residential=True)
    cfg = penb_workflow.configuration(doc)
    cfg.hot_water.enabled = True
    cfg.hot_water.storage_l = 0.
    cfg.requirement_reference_regime = 'nzeb_2022'
    compiled = penb_project_adapter.compile_project(doc, cfg)
    result = main.calculate_reference_cases(main.Design.model_validate(_design(source)), compiled, cfg)
    assert set(result['cases']) == {'classification', 'requirement'}
    assert result['reference_physical_store_volume_l'] == 200.
    assert cfg.hot_water.storage_l == 0.
    assert not result['actual_sources_inherited'] and not result['can_issue']
    for case in result['cases'].values():
        assert case['reference_dhw_storage_loss_kwh'] == pytest.approx(200. * 7 * 365 / 1000)
        assert case['annual_delivered_kwh'] > 0.
    actual = dict(CHP_working_energy_subtotals=dict(delivered_including_solar_thermal_kwh=5000.,
        nonrenewable_primary_step_A_subtotal_kwh=8000.),
        thermal_service_ports={'heating': {'unmet_kwh': 1.5}, 'dhw': {'unmet_kwh': 0.}})
    comparison = main.compare_working_indicators(actual, result, 200.)
    assert comparison['actual_unmet_thermal_need_kwh'] == {'heating': 1.5, 'dhw': 0.}
    for role, values in comparison['cases'].items():
        assert values['delivered']['actual_kwh_m2_year'] == 25.
        expected = result['cases'][role]['nonrenewable_primary_reference_kwh'] / 200.
        assert values['nonrenewable_primary']['difference_kwh_m2_year'] == pytest.approx(40. - expected)
    assert not comparison['can_issue']
