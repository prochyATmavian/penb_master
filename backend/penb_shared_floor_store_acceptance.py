"""Fresh bounded composition acceptance; no saved PASS or vendor targets.

The physical shared source, original water ownership, selected A24 factor,
MethodB store, PV service book, signed room port and independent references
are all necessary. This component cannot accept an upstream thermal method
or issue a complete PENB.
"""
from __future__ import annotations

import math

from . import penb_shared_floor_store as route
from . import penb_emission_main_acceptance as common
from . import penb_thermal_store_project as project


METHOD = route.METHOD
YEAR = 8760


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _series(values, label, *, signed=False):
    _check(isinstance(values, (list, tuple)) and len(values) == YEAR, label + ':8760_required')
    _check(all(type(v) in (int, float) and math.isfinite(v) and (signed or v >= 0.)
        for v in values), label + ':finite_numeric_required')
    return list(values)


def _same(values, wanted, label):
    _check(len(values) == len(wanted), label + ':clock_mismatch')
    maximum = 0.
    for found, expected in zip(values, wanted):
        common._scalar(found, expected, label)
        maximum = max(maximum, abs(found - expected))
    return maximum


def _reference_plan(configuration, compiled):
    from .penb_assessment_calc import reference_plan
    _check(configuration.requirement_route is not None,
        'shared_floor_store_explicit_reference_requirement_route_required')
    plan = reference_plan(compiled, configuration)
    _check(type(plan.get('requirement_applicable')) is bool,
        'shared_floor_store_reference_applicability_not_explicit')
    return plan


def _water_ownership(configuration, services, systems, trace, eta_TV):
    """Independent original-tapping ownership, not a virtual-volume split."""
    c = configuration
    water = c.hot_water
    ids = sorted(c.zones)
    draws = {z: _series(services['zones'][z]['dhw_l'], 'actual_tapping:' + z) for z in ids}
    record = systems['photovoltaic_thermal_store']
    _check(project.digest(record['actual_dhw_l']) == project.digest(draws),
        'shared_floor_store_original_actual_tapping_changed')
    annual = {z: math.fsum(draws[z]) for z in ids}
    total = math.fsum(annual.values())
    central = water.storage_l * water.storage_loss_wh_l_day / 24000. + water.pipe_length_m * water.pipe_loss_wh_m_day / 24000.
    _check(total > 0. or central == 0.,
        'shared_floor_store_zero_draw_central_loss_owner_is_not_defined')
    shares = {z: annual[z] / total if total else 0. for z in ids}
    factor = 4.18 * (water.hot_c - water.cold_c) / 3600.
    preheat = _series([r['preheat_delivered_kwh'] for r in record['hourly']], 'actual_preheat', signed=True)
    source = project._pre_PV_source_operands(systems)
    fuel = _series(source['other_carriers_kwh']['gas']['dhw'], 'actual_TV_fuel')
    allocated = {z: [] for z in ids}
    for n, supplied in enumerate(preheat):
        original_useful = {z: draws[z][n] * factor for z in ids}
        total_useful = math.fsum(original_useful.values())
        if not total_useful:
            common._scalar(supplied, 0., 'shared_preheat_without_water_draw')
            ratio = 1.
        else:
            ratio = (total_useful - supplied) / total_useful
        _check(ratio >= 0., 'shared_preheat_exceeds_actual_useful_water')
        for z in ids:
            allocated[z].append((original_useful[z] * ratio + shares[z] * central) / eta_TV)
        common._scalar(math.fsum(allocated[z][n] for z in ids), fuel[n],
            'shared_TV_hourly_original_owner_fuel_sum')
    audit = record['actual_dhw_zone_source_allocation']
    _check(set(audit['retained_central_loss_weights']) == set(ids), 'shared_TV_loss_owner_inventory')
    for z in ids:
        common._scalar(audit['retained_central_loss_weights'][z], shares[z], 'shared_TV_original_loss_weight:' + z)
        common._scalar(audit['actual_annual_tapping_l_by_zone'][z], annual[z], 'shared_TV_original_annual_draw:' + z)
        expected = math.fsum(allocated[z])
        common._scalar(systems['zones'][z]['dhw_generator_input_kwh'], expected, 'shared_TV_zone_fuel_owner:' + z)
        common._scalar(audit['allocated_annual_gas_input_by_zone_kwh'][z], expected,
            'shared_TV_record_zone_fuel_owner:' + z)
    common._scalar(audit['retained_annual_central_tank_loss_kwh'],
        water.storage_l * water.storage_loss_wh_l_day * 365. / 1000., 'shared_TV_retained_tank_loss')
    common._scalar(audit['retained_annual_continuous_pipe_loss_kwh'],
        water.pipe_length_m * water.pipe_loss_wh_m_day * 365. / 1000., 'shared_TV_retained_pipe_loss')
    _check(project.digest(record['residual_virtual_dhw_l']) == project.digest(
        {z: trace['residual_services']['zones'][z]['dhw_l'] for z in ids}), 'shared_TV_residual_trace_mismatch')
    return dict(verified=True, actual_annual_tapping_l_by_zone=annual,
        retained_central_loss_weights_from_original_tapping=shares,
        independent_annual_gas_by_zone={z: math.fsum(v) for z, v in allocated.items()},
        independent_hourly_zone_allocation_sha256=project.digest(allocated),
        virtual_litres_are_not_actual_tapping=True,
        same_global_total_alone_is_not_sufficient=True)


def _final_service_books(configuration, thermal, services, systems, trace, source_review):
    """Separate actual TV source fuel, its auxiliaries and heater AC once."""
    c = configuration
    source = c.shared_heating_dhw_supply.sources[0]
    record = systems['photovoltaic_thermal_store']
    heater = _series([h['heater_ac_kwh'] for h in record['hourly']], 'heater_AC')
    totals = source_review['annual_kwh']
    parent = trace['residual_parent_systems']
    parent_source = project._pre_PV_source_operands(parent)
    final_source = project._pre_PV_source_operands(systems)
    source_electric = parent_source['epb_electricity_kwh']
    gross_electricity = {}
    for use in source_electric:
        expected = [value + (heater[n] if use == 'dhw' else 0.) for n, value in enumerate(source_electric[use])]
        _same(final_source['epb_electricity_kwh'][use], expected, 'final_source_AC:' + use)
        gross_electricity[use] = expected
    losses = {use: [0.] * YEAR for use in ('heating', 'dhw')}
    if c.pv.battery_subsystem is not None:
        book = systems['photovoltaic_battery_subsystem']['calculation']
        terminal = book['terminal_carrier_end_uses_kwh']
        for use in losses:
            losses[use] = _series(book['battery_loss_by_slot_kwh'][use], 'battery_loss:' + use)
            grid = _series(terminal['electricity'][use], 'terminal_grid:' + use)
            pv = _series(terminal['onsite_solar'][use], 'terminal_PV:' + use)
            _same([a + b for a, b in zip(grid, pv, strict=True)], gross_electricity[use],
                'terminal_gross_AC:' + use)
    h_fuel = _series(final_source['other_carriers_kwh']['gas']['heating'], 'final_H_gas')
    w_fuel = _series(final_source['other_carriers_kwh']['gas']['dhw'], 'final_TV_gas')
    for n, row in enumerate(systems['hourly']):
        common._scalar(row['heating_kwh'], h_fuel[n] + gross_electricity['heating'][n] + losses['heating'][n], 'final_H_service_hour')
        common._scalar(row['dhw_kwh'], w_fuel[n] + gross_electricity['dhw'][n] + losses['dhw'][n], 'final_TV_service_hour')
        common._scalar(row['immersion_kwh'], heater[n], 'final_heater_AC_port')
    annual_loss = {use: math.fsum(values) for use, values in losses.items()}
    for use in ('heating', 'dhw'):
        common._scalar(systems['auxiliary_by_end_use_kwh'][use], totals['auxiliary_' + use],
            'final_auxiliary_excludes_heater:' + use)
        common._scalar(systems['carrier_end_uses_kwh']['gas'][use], totals['gas_' + use], 'final_gas:' + use)
        electricity = systems['carrier_end_uses_kwh'].get('electricity', {}).get(use, 0.)
        onsite = systems['carrier_end_uses_kwh'].get('onsite_solar', {}).get(use, 0.)
        addition = (math.fsum(heater) if use == 'dhw' else 0.) + annual_loss[use]
        common._scalar(electricity + onsite, totals['auxiliary_' + use] + addition, 'final_gross_AC:' + use)
        common._scalar(systems['end_uses'][use], totals['gas_' + use] + totals['auxiliary_' + use] + addition,
            'final_end_use_once:' + use)
    for z in c.zones:
        heat = math.fsum(max(0., row['zones'][z]['power_w']) / 1000. for row in thermal['hourly'])
        expected = heat / .83 / c.heating.distribution_efficiency / source.heating_performance
        common._scalar(systems['zones'][z]['heating_generator_input_kwh'], expected,
            'shared_floor_H_zone_fuel_uses_physical_eta_H:' + z)
    ownership = _water_ownership(c, services, systems, trace, source.dhw_performance)
    return dict(verified=True, eta_gen_H_from_physical_shared_source=source.heating_performance,
        eta_gen_TV_from_physical_shared_source=source.dhw_performance,
        neutral_aggregate_performance_preserved=c.heating.performance == c.hot_water.generator.performance == 1.,
        annual_heater_AC_kwh=math.fsum(heater), auxiliary_and_heater_are_distinct=True,
        annual_allocated_battery_loss_kwh=annual_loss,
        hourly_service_rows_checked=YEAR, original_water_and_loss_ownership=ownership)


def evaluate(configuration, compiled, system_cases=None):
    from . import penb_emission_czech as floor
    from . import penb_floor_store_composition as floor_store
    from . import penb_thermal_store_acceptance as store
    from . import penb_shared_constant_gas_proof as shared
    from . import penb_systems
    from .penb_solar_acceptance import _building
    result = dict(method=METHOD, scope='declared_shared_seasonal_Hi_A24_MethodB_B7_composition',
        phase='input' if system_cases is None else 'result', applicable=True,
        source_row_and_configuration_verified=False, source_bound_hourly_factor_verified=False,
        actual_native_source_binding_verified=False, actual_hourly_gas_transfer_verified=False,
        reference_policy_verified=False, actual_original_target_attained=False,
        reference_targets_attained=False, input_binding_verified=False,
        native_hourly_need_preserved=True, monthly_disaggregation_used=False,
        literal_EN15316_2_hourly_Eq20_used=False, PV_method_accepted=False,
        upstream_M2_whole_method_accepted=False, whole_PENB_accepted=False,
        can_issue=False, reasons=[])
    try:
        selection = route.validate_configuration(configuration)
        _check(compiled['configuration_sha256'] == project.digest(configuration.model_dump(mode='json')),
            'shared_floor_store_stale_compiled_configuration')
        plan = _reference_plan(configuration, compiled)
        result['source_preservation'] = route.source_review()
        result['selection_audit'] = selection['audit']
        origin = _building(compiled['actual'])
        _check(compiled.get('pipeline_active_systems') is None
            and all(z.active_ahu_supply is None for z in origin.zones),
            'shared_floor_store_installed_active_AHU_or_CHP_requires_own_composition')
        floor._clock(origin)
        result['input_binding_verified'] = True
        result['source_row_and_configuration_verified'] = True
        if system_cases is None:
            result['reasons'] = ['current_real_actual_and_reference_native_results_and_converged_store_required']
            return result
        actual = system_cases['actual']
        physical = _building(actual['physical_input'])
        heat = floor._need(physical, actual['thermal'], set(selection['floor'].served_zone_ids))
        boundary = floor_store.native_boundary(configuration, compiled, actual)
        _check(store._room_check(configuration, compiled, system_cases) is True,
            'shared_floor_store_current_signed_room_feedback_required')
        result['native_room_boundary'] = boundary
        result['actual_native_source_binding_verified'] = True
        expected, trace = route.calculate_main(actual['thermal'], compiled['services'], configuration,
            penb_systems.calculate, with_context=True)
        _check(project.digest(actual['systems']) == project.digest(expected),
            'shared_floor_store_current_book_or_metadata_differs_from_fresh_calculation')
        parent = trace['configuration_without_preheater']
        _check(parent.shared_heating_dhw_supply is not None and
            project.digest(parent.shared_heating_dhw_supply.model_dump(mode='json')) ==
            project.digest(configuration.shared_heating_dhw_supply.model_dump(mode='json')),
            'shared_floor_store_physical_source_was_removed_or_rewritten')
        source = shared.verify(parent, actual['thermal'], trace['residual_services'],
            trace['residual_parent_systems'], selection['evidence'])
        result['actual_shared_source_review'] = source
        result['actual_transfer'] = _final_service_books(configuration, actual['thermal'], compiled['services'],
            actual['systems'], trace, source)
        store_review = store.evaluate(configuration, compiled, system_cases=system_cases)
        _check(store_review.get('status') == 'verified_component_for_declared_scope'
            and store_review.get('results_checked') is True and store_review.get('room_feedback_verified') is True,
            'shared_floor_store_fresh_store_PV_and_room_acceptance_required:' + str(store_review.get('reasons')))
        result['thermal_store_review'] = store_review
        result['PV_method_accepted'] = True
        result['actual_hourly_gas_transfer_verified'] = True
        target = floor._attainment(physical, actual['thermal'], selection['floor'].served_zone_ids)
        _check(target['attained'], 'shared_floor_store_actual_original_target_not_attained')
        result['actual_target_attainment'] = target
        result['actual_original_target_attained'] = True
        from .penb_reference_calculation import build_references
        purposes = ['classification'] + (['requirement'] if plan['requirement_applicable'] else [])
        refs = build_references(compiled, configuration,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],
            selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
        result['references'] = {}
        result['reference_target_attainment'] = {}
        for purpose in purposes:
            role = 'reference' if purpose == 'classification' else 'reference_requirement'
            case = system_cases[role]
            native = _building(case['physical_input'])
            _check(common._native(native) == common._native(refs[purpose]['case']),
                'shared_floor_store_reference_native_input_changed:' + purpose)
            _check(case['systems'].get('shared_heating_dhw_dispatch') is None
                and 'photovoltaic_thermal_store' not in case['systems']
                and case['systems'].get('photovoltaic_accounting') is None
                and case['systems'].get('photovoltaic_battery_subsystem') is None,
                'shared_floor_store_reference_inherits_actual_source_or_PV:' + purpose)
            floor._need(native, case['thermal'], set(selection['floor'].served_zone_ids))
            own_services = case.get('services', compiled['services'])
            _check(project.digest(own_services) == project.digest(compiled['services']),
                'shared_floor_store_reference_inherits_virtual_or_changed_services:' + purpose)
            own = shared.verify(configuration, case['thermal'], own_services, case['systems'],
                selection['evidence'], purpose=purpose)
            result['references'][purpose] = own
            target = floor._attainment(native, case['thermal'], selection['floor'].served_zone_ids)
            _check(target['attained'], 'shared_floor_store_reference_target_not_attained:' + purpose)
            result['reference_target_attainment'][purpose] = target
        result['reference_policy_verified'] = True
        result['reference_targets_attained'] = True
        result['source_bound_hourly_factor_verified'] = True
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, OSError) as error:
        result['reasons'] = [str(error)]
    result['accepted_scope_sha256'] = common._digest(result)
    return result
