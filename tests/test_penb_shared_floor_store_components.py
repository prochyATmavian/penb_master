"""SourceD1 component specimens with PRESCRIBED thermal ports, never M2.

The D1 workflow conflict is retained. The explicitly declared legal request
supplies its typed Route to the calculation specimen only; this is not an
intake/workflow PASS. Real annual thermal/API/document/replay is root-owned.
"""
from copy import deepcopy
import hashlib
import math
from pathlib import Path

import pytest

from backend import penb_workflow, penb_project_adapter, penb_assessment_calc as calc
from backend import penb_systems, penb_reference_calculation as reference, epb_building
from backend import penb_shared_floor_store as route
from backend import penb_shared_floor_store_acceptance as acceptance
from backend import penb_thermal_store_project as project
from backend.penb_assessment_models import Assessment
from backend.penb_requirements import Route
from backend import penb_legal_scope as legal
from penb_shared_floor_store_sources import prepared_shared_case


def prescribed(physical, watts):
    """Authored source-boundary rows; explicitly not a thermal prediction."""
    hourly = []
    for n in range(8760):
        hourly.append(dict(hour_of_year=n + 1, zones={z.id:dict(
            power_w=float(watts[z.id]), air_temperature_c=20.,
            operative_temperature_c=max(20., z.hours[n + 744].heating_setpoint_c)) for z in physical.zones}))
    return dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
        implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        engine=epb_building.VERSION, hours_calculated=8760, warmup_hours=744,
        annual_heating_need_kwh=sum(watts.values()) * 8.760, hourly=hourly,
        specimen_is_prescribed_not_a_thermal_prediction=True)


@pytest.fixture(scope='module')
def specimen(tmp_path_factory):
    patch = pytest.MonkeyPatch()
    try:
        _, doc, body, facts = prepared_shared_case(tmp_path_factory.mktemp('sourceD1-component'), patch)
        workflow = penb_workflow.report(doc)
        # Preserve, document and assert the real D1 intake failure. A direct
        # mathematical specimen does not bypass/retag the public workflow.
        assert workflow['calculation']['ready_for_working_preview'] is False
        config = Assessment.model_validate(workflow['calculation']['draft'])
        legal_result = legal.evaluate(legal.Request.model_validate(body['legal_scope']))
        config.requirement_route = Route.model_validate(legal_result['requirement_route'])
        compiled = penb_project_adapter.compile_project(doc, config)
        binding = legal.bind(body['legal_scope'], config.requirement_route,
            compiled_energy_reference_area_m2=compiled['energy_reference_area_m2'])
        assert binding['assessment_binding_verified'], binding
        physical = compiled['actual']
        thermal = prescribed(physical, {'z': 600., 'z2': 400.})
        first = route.calculate_main(thermal, compiled['services'], config, penb_systems.calculate)
        applied = first['recoverable_zone_kwh']
        current = calc.recoverable_case(physical, applied, config)
        thermal = prescribed(current, {'z': 600., 'z2': 400.})
        systems, trace = route.calculate_main(thermal, compiled['services'], config, penb_systems.calculate, with_context=True)
        assert project.digest(applied) == project.digest(systems['recoverable_zone_kwh'])
        cases = dict(actual=dict(physical_input=current, thermal=thermal, systems=systems,
            applied_recoveries_kwh=deepcopy(applied), recoverable_loss_iterations=2,
            maximum_recoverable_iteration_difference_kwh=0., services=compiled['services']))
        plan = calc.reference_plan(compiled, config)
        refs = reference.build_references(compiled, config,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'], selection_policy=config.reference_selection_policy,
            boundary_contexts=config.reference_boundary_contexts)
        for purpose in ('classification', 'requirement'):
            assert refs[purpose] is not None
            native = refs[purpose]['case']
            t = prescribed(native, {'z': 300., 'z2': 200.})
            s = penb_systems.calculate(t, compiled['services'], config, reference=True, reference_purpose=purpose)
            role = 'reference' if purpose == 'classification' else 'reference_requirement'
            cases[role] = dict(physical_input=native, thermal=t, systems=s, services=compiled['services'])
        yield dict(configuration=config, compiled=compiled, cases=cases, trace=trace,
            source_facts=facts, workflow_admission=False, annual_PDE_calls=0)
    finally:
        patch.undo()


def test_declared_source_D1_specimen_composes_current_books_but_cannot_claim_workflow_or_M2(specimen):
    c, compiled, cases = (specimen[k] for k in ('configuration', 'compiled', 'cases'))
    result = acceptance.evaluate(c, compiled, cases)
    assert result['source_bound_hourly_factor_verified'], result['reasons']
    assert result['actual_hourly_gas_transfer_verified'] and result['reference_policy_verified']
    assert result['thermal_store_review']['room_feedback_verified'] is True
    assert result['actual_transfer']['eta_gen_H_from_physical_shared_source'] == .9
    assert c.heating.performance == c.hot_water.generator.performance == 1.
    assert result['actual_transfer']['auxiliary_and_heater_are_distinct'] is True
    assert set(result['references']) == {'classification', 'requirement'}
    assert specimen['workflow_admission'] is False and specimen['annual_PDE_calls'] == 0
    assert result['upstream_M2_whole_method_accepted'] is False
    assert result['whole_PENB_accepted'] is False and result['can_issue'] is False


def test_shared_gas_and_preheater_keep_gross_ports_separate_from_battery_losses(specimen):
    from backend import penb_shared_constant_gas_proof as shared
    from test_penb_battery_book import spec

    c = specimen['configuration'].model_copy(deep=True)
    c.pv.battery_subsystem = spec()
    c = Assessment.model_validate(c.model_dump(mode='json'))
    compiled = dict(specimen['compiled'], configuration_sha256=project.digest(c.model_dump(mode='json')))
    services = compiled['services']
    first = route.calculate_main(specimen['cases']['actual']['thermal'], services, c, penb_systems.calculate)
    applied = first['recoverable_zone_kwh']
    physical = calc.recoverable_case(compiled['actual'], applied, c)
    thermal = prescribed(physical, {'z': 600., 'z2': 400.})
    systems, trace = route.calculate_main(thermal, services, c, penb_systems.calculate, with_context=True)
    battery = systems['photovoltaic_battery_subsystem']['calculation']
    assert battery['annual_battery_loss_kwh'] > 0.
    assert systems['photovoltaic_thermal_store']['totals']['heater_ac_kwh'] > 0.

    source = shared.verify(trace['configuration_without_preheater'], thermal,
        trace['residual_services'], trace['residual_parent_systems'], c.shared_constant_gas_evidence)
    audit = acceptance._final_service_books(c, thermal, services, systems, trace, source)
    assert audit['verified']
    losses = audit['annual_allocated_battery_loss_kwh']
    assert sum(losses.values()) > 0.
    assert losses == {use: battery['annual_battery_loss_by_slot_kwh'][use] for use in losses}
    for use, loss in losses.items():
        gross = source['annual_kwh']['auxiliary_' + use]
        if use == 'dhw':
            gross += audit['annual_heater_AC_kwh']
        assert systems['end_uses'][use] == pytest.approx(source['annual_kwh']['gas_' + use] + gross + loss)

    cases = dict(specimen['cases'], actual=dict(specimen['cases']['actual'], physical_input=physical,
        thermal=thermal, systems=systems, applied_recoveries_kwh=applied))
    proof = acceptance.evaluate(c, compiled, cases)
    assert proof['source_bound_hourly_factor_verified'], proof['reasons']
    assert proof['thermal_store_review']['room_feedback_verified']
    assert set(proof['references']) == {'classification', 'requirement'}

    # A same-annual-total edit of the physical electrical port must fail.
    physical_grid = battery['terminal_carrier_end_uses_kwh']['electricity']['heating']
    donor = next(n for n, amount in enumerate(physical_grid) if amount >= .001)
    physical_grid[donor] -= .001
    physical_grid[(donor + 1) % 8760] += .001
    with pytest.raises(ValueError, match='terminal_gross_AC:heating'):
        acceptance._final_service_books(c, thermal, services, systems, trace, source)


def test_shared_gas_battery_and_preheater_close_native_room_feedback(specimen):
    from test_penb_battery_book import spec

    c = specimen['configuration'].model_copy(deep=True)
    c.pv.battery_subsystem = spec()
    c = Assessment.model_validate(c.model_dump(mode='json'))
    compiled = dict(specimen['compiled'], configuration_sha256=project.digest(c.model_dump(mode='json')))
    services = compiled['services']
    cases = {'actual': calc.coupled_systems(compiled['actual'], services, c)}
    for role, purpose in [('reference', 'classification'), ('reference_requirement', 'requirement')]:
        physical = specimen['cases'][role]['physical_input']
        cases[role] = calc.coupled_systems(physical, services, c, is_reference=True, reference_purpose=purpose)
        assert 'photovoltaic_battery_subsystem' not in cases[role]['systems']
        assert 'photovoltaic_thermal_store' not in cases[role]['systems']

    actual = cases['actual']
    assert actual['recoverable_loss_iterations'] > 1
    assert all(len(case['thermal']['hourly']) == 8760 for case in cases.values())
    store = actual['systems']['photovoltaic_thermal_store']
    assert min(store['input']['ambient_c']) < max(store['input']['ambient_c'])
    assert store['totals']['heater_ac_kwh'] > 0.
    assert actual['systems']['photovoltaic_battery_subsystem']['calculation']['annual_battery_loss_kwh'] > 0.
    proof = acceptance.evaluate(c, compiled, cases)
    assert proof['source_bound_hourly_factor_verified'], proof['reasons']
    assert proof['thermal_store_review']['room_feedback_verified']
    assert all(loss > 0. for loss in proof['actual_transfer']['annual_allocated_battery_loss_kwh'].values())


@pytest.mark.parametrize('mutation,reason', [
    ('eta_H', 'documented seasonal heating_performance'),
    ('eta_TV', 'documented seasonal dhw_performance'),
    ('neutral_H', 'neutral_aggregate_performance1'),
    ('neutral_TV', 'neutral_aggregate_performance1'),
    ('source_aux', 'nealokovaná zdrojová pomocná energie'),
    ('two_sources', 'právě jeden fyzický'),
    ('floor_factor', 'A24_selected_efficiency'),
    ('floor_zones', 'exact_served_floor_zones'),
    ('other_room_recovery', 'bez využitelných soustavových ztrát'),
])
def test_source_contract_mutants_fail_before_any_calculation(specimen, mutation, reason):
    c = specimen['configuration'].model_copy(deep=True)
    s = c.shared_heating_dhw_supply.sources[0]
    if mutation == 'eta_H': s.heating_performance = .91
    if mutation == 'eta_TV': s.dhw_performance = .91
    if mutation == 'neutral_H': c.heating.performance = .9
    if mutation == 'neutral_TV': c.hot_water.generator.performance = .9
    if mutation == 'source_aux': s.auxiliary_active_w = 2.
    if mutation == 'two_sources': c.shared_heating_dhw_supply.sources.append(s.model_copy(update={'id':'second'}))
    if mutation == 'floor_factor': c.heating.emission_efficiency = .88
    if mutation == 'floor_zones': c.heating_emission_factor.served_zone_ids = ['z']
    if mutation == 'other_room_recovery': c.heating.recoverable_distribution_fraction = .1
    with pytest.raises(ValueError, match=reason):
        route.validate_configuration(c)


def test_shared_capacity_is_one_physical_budget_not_two_service_hours(specimen):
    c = specimen['configuration'].model_copy(deep=True)
    c.shared_heating_dhw_supply.sources[0].available_hours = 0.
    with pytest.raises(ValueError, match='nepokryjí'):
        route.calculate_main(specimen['cases']['actual']['thermal'], specimen['compiled']['services'], c, penb_systems.calculate)


def test_demand_driven_TV_pump_full_preheat_must_keep_acyclic_AC_guard(specimen):
    c = specimen['configuration'].model_copy(deep=True)
    # New explicit source specimen: instantaneous downstream gas heater,
    # no central standing loss, demand-triggered pump. No annual target fit.
    c.hot_water.storage_l = 0.
    c.hot_water.pipe_length_m = 0.
    c.shared_constant_gas_evidence.hot_water.storage_l = 0.
    c.shared_constant_gas_evidence.hot_water.pipe_length_m = 0.
    c.hot_water.generator.auxiliary_input.operation = 'when_service_demand'
    c.shared_constant_gas_evidence.dhw_pump.operation = 'when_service_demand'
    with pytest.raises(ValueError, match='Source electricity changed dhw'):
        route.calculate_main(specimen['cases']['actual']['thermal'], specimen['compiled']['services'], c, penb_systems.calculate)


@pytest.mark.parametrize('mutation,reason', [
    ('heater_as_aux', 'final_auxiliary_excludes_heater:dhw'),
    ('heater_twice', 'final_TV_service_hour'),
    ('ownership', 'shared_TV_zone_fuel_owner'),
    ('actual_litres', 'original_actual_tapping_changed'),
])
def test_final_books_preserve_distinct_source_aux_heater_and_original_owners(specimen, mutation, reason):
    systems = deepcopy(specimen['cases']['actual']['systems'])
    c = specimen['configuration']
    trace = specimen['trace']
    from backend import penb_shared_constant_gas_proof as shared
    source = shared.verify(trace['configuration_without_preheater'], specimen['cases']['actual']['thermal'],
        trace['residual_services'], trace['residual_parent_systems'], c.shared_constant_gas_evidence)
    heater = systems['photovoltaic_thermal_store']['totals']['heater_ac_kwh']
    assert heater > 0.
    if mutation == 'heater_as_aux': systems['auxiliary_by_end_use_kwh']['dhw'] += heater
    if mutation == 'heater_twice':
        n = next(n for n,h in enumerate(systems['hourly']) if h['immersion_kwh'] > 0.)
        systems['hourly'][n]['dhw_kwh'] += systems['hourly'][n]['immersion_kwh']
    if mutation == 'ownership':
        systems['zones']['z']['dhw_generator_input_kwh'] += .1
        systems['zones']['z2']['dhw_generator_input_kwh'] -= .1
    if mutation == 'actual_litres': systems['photovoltaic_thermal_store']['actual_dhw_l']['z'][0] += 1.
    with pytest.raises(ValueError, match=reason):
        acceptance._final_service_books(c, specimen['cases']['actual']['thermal'], specimen['compiled']['services'], systems, trace, source)


def test_same_total_wrong_original_water_loss_weights_are_rejected(specimen):
    c = specimen['configuration']
    systems = deepcopy(specimen['cases']['actual']['systems'])
    audit = systems['photovoltaic_thermal_store']['actual_dhw_zone_source_allocation']
    old = dict(audit['retained_central_loss_weights'])
    audit['retained_central_loss_weights']['z'] += .1
    audit['retained_central_loss_weights']['z2'] -= .1
    assert math.fsum(old.values()) == pytest.approx(math.fsum(audit['retained_central_loss_weights'].values()))
    with pytest.raises(ValueError, match='shared_TV_original_loss_weight'):
        acceptance._water_ownership(c, specimen['compiled']['services'], systems,
            specimen['trace'], c.shared_heating_dhw_supply.sources[0].dhw_performance)


def test_reference_virtual_DHW_cannot_become_a_coherent_accepted_reference_service(specimen):
    cases = deepcopy(specimen['cases'])
    services = specimen['trace']['residual_services']
    cases['reference']['services'] = services
    cases['reference']['systems'] = penb_systems.calculate(cases['reference']['thermal'], services,
        specimen['configuration'], reference=True, reference_purpose='classification')
    report = acceptance.evaluate(specimen['configuration'], specimen['compiled'], cases)
    assert report['source_bound_hourly_factor_verified'] is False
    assert report['reasons'] == ['shared_floor_store_reference_inherits_virtual_or_changed_services:classification']


def test_a_coherently_clipped_negative_room_port_does_not_pass_the_full_composition(specimen):
    c, compiled = specimen['configuration'], specimen['compiled']
    cases = deepcopy(specimen['cases'])
    row = cases['actual']
    s = row['systems']
    store = s['photovoltaic_thermal_store']
    negative = [n for n,h in enumerate(store['hourly']) if h['recoverable_to_room_kwh'] < 0.]
    assert negative
    for n in negative:
        store['hourly'][n]['recoverable_to_room_kwh'] = 0.
        s['recoverable_zone_kwh']['z'][n] = 0.
    row['applied_recoveries_kwh'] = deepcopy(s['recoverable_zone_kwh'])
    row['physical_input'] = calc.recoverable_case(compiled['actual'], row['applied_recoveries_kwh'], c)
    row['thermal']['input_sha256'] = hashlib.sha256(row['physical_input'].model_dump_json().encode()).hexdigest()
    report = acceptance.evaluate(c, compiled, cases)
    assert report['source_bound_hourly_factor_verified'] is False
    assert report['reasons'] == ['shared_floor_store_current_book_or_metadata_differs_from_fresh_calculation']


@pytest.mark.parametrize('mutation', ['source_in_reference','missing_requirement','changed_setpoint','not_converged'])
def test_current_case_and_reference_boundaries_are_never_optional(specimen, mutation):
    cases = deepcopy(specimen['cases'])
    if mutation == 'source_in_reference':
        cases['reference']['systems']['shared_heating_dhw_dispatch'] = deepcopy(cases['actual']['systems']['shared_heating_dhw_dispatch'])
    if mutation == 'missing_requirement': cases.pop('reference_requirement')
    if mutation == 'changed_setpoint': cases['actual']['physical_input'].zones[0].hours[744].heating_setpoint_c += 1.
    if mutation == 'not_converged': cases['actual']['applied_recoveries_kwh']['z'][0] += .01
    report = acceptance.evaluate(specimen['configuration'], specimen['compiled'], cases)
    assert report['source_bound_hourly_factor_verified'] is False, report
    assert report['reasons']
