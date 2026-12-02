"""Bounded declared seasonal shared-gas / A24 floor / MethodB adapter.

The original MethodB/PV composition body is reused in a local namespace.
Only its exact shared-source exclusion is specialized, after the independent
source validator below. No configuration loses its physical shared source,
no eta is substituted into aggregate Generator.performance and no upstream
electricity, tapping, periodic-state or signed-room guard is removed.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import math
from pathlib import Path


METHOD = 'shared-seasonal-Hi-A24-floor-MethodB-preheater-v1'
ORIGINAL_PROJECT_SOURCE_SHA256 = '67540f8400faaea832ba75dd9ef92086665153ad28043bb65bb6f8638fcc1356'
ORIGINAL_PROJECT_AST_SHA256 = '5294e72755d12d6b3d3a6c1cdc06027acdf8888a63e303778573bb2ca89dccd9'
ORIGINAL_CALCULATE_AST_SHA256 = '6fb242ef57106afe31b10da2a0ce76a5c9975ddf8f4e0bf206b78e7e98c95499'

ORIGINAL_GUARD = '''if any(getattr(configuration,key) is not None for key in ['dhw_distribution','shared_heating_dhw_supply','dedicated_dhw_supply']):
    raise ValueError('Výslovný rozvod, sdílená nebo vyhrazená zdrojová soustava TV vyžaduje vlastní navazující přejímku předehřevu.')'''
SPECIALIZED_GUARD = '''if any(getattr(configuration,key) is not None for key in ['dhw_distribution','dedicated_dhw_supply']):
    raise ValueError('Výslovný rozvod, sdílená nebo vyhrazená zdrojová soustava TV vyžaduje vlastní navazující přejímku předehřevu.')'''
VALIDATOR_CALL = '_SHARED_FLOOR_STORE_SOURCE_VALIDATOR(configuration)'
# The proposed canonical entry hook may be present after root review. It is
# removed only as this exact statement; every remaining module AST is pinned.
ENTRY_HOOK = '''if configuration.shared_heating_dhw_supply is not None:
    from . import penb_shared_floor_store
    return penb_shared_floor_store.calculate_main(thermal,services,configuration,calculator,with_context=with_context)'''


def _dump(node):
    return ast.dump(node, include_attributes=False)


def _statement(text):
    return ast.parse(text).body[0]


def _digest(source):
    return hashlib.sha256(source).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, label, *, low=0., high=None):
    _require(type(value) in (int, float) and math.isfinite(value)
        and value >= low and (high is None or value <= high), label)
    return float(value)


def _series(value, label, *, fraction=False):
    values = value if isinstance(value, list) else [value] * 8760
    _require(len(values) == 8760, label + ':8760_required')
    return [_number(v, label + ':finite_numeric_required', high=1. if fraction else None) for v in values]


def selected(configuration):
    return (getattr(configuration, 'shared_heating_dhw_supply', None) is not None
        and getattr(configuration.pv, 'thermal_preheater', None) is not None)


def validate_configuration(configuration):
    """Validate the actual physical composition; no approval flag is an input."""
    from . import penb_emission_czech as floor
    from . import penb_floor_store_composition as floor_store
    from . import penb_shared_constant_gas_proof as shared
    c = configuration
    _require(selected(c), 'shared_floor_store_requires_physical_source_and_current_store')
    _require(c.shared_constant_gas_evidence is not None, 'shared_floor_store_requires_seasonal_Hi_source_evidence')
    _require(c.heating_emission_factor is not None, 'shared_floor_store_requires_selected_A24_floor_facts')
    spec = floor.FloorEmissionEvidence.model_validate(c.heating_emission_factor.model_dump(mode='python'))
    store = floor_store.validate_selection(c)
    heated = {zid for zid, use in c.zones.items() if use.heating_enabled}
    _require(heated == set(spec.served_zone_ids), 'shared_floor_store_exact_served_floor_zones_required')
    _require(c.zone_coupling == 'uncoupled_iso52016', 'shared_floor_store_initial_scope_requires_selected_B7')
    _require(c.heating_emission is None and not c.heating_circuits,
        'shared_floor_store_detailed_emitter_or_circuit_would_duplicate_factor')
    _require(not any(use.cooling_enabled for use in c.zones.values()),
        'shared_floor_store_initial_scope_is_H_only')
    for name in ('heating_supply', 'dedicated_dhw_supply', 'dhw_distribution',
            'active_systems', 'local_heating_generators', 'cooling_storage'):
        _require(not getattr(c, name, None), 'shared_floor_store_excludes_' + name)
    for label, generator in (('heating', c.heating), ('dhw', c.hot_water.generator)):
        _require(_number(generator.performance, label + ':neutral_performance_required') == 1.,
            label + ':shared_source_requires_neutral_aggregate_performance1')
        _require(_number(generator.auxiliary_active_w, label + ':aggregate_aux_required') == 0.,
            label + ':aggregate_aux_would_be_counted_twice')
        _require(generator.kind == 'boiler' and generator.carrier == 'gas'
            and generator.fuel_energy_basis == 'net_calorific_value'
            and generator.fuel_hhv_lhv_ratio is None
            and generator.seasonal_heat_pump is None and generator.seasonal_gas_heating is None,
            label + ':fixed_net_gas_aggregate_required')
    _require(_number(c.heating.emission_efficiency, 'floor_factor') == floor.EFFICIENCY,
        'shared_floor_store_A24_selected_efficiency_must_be_0.83')
    evidence, source = shared.validate_inputs(c, c.shared_constant_gas_evidence)
    for name in ('heating_performance', 'dhw_performance'):
        _number(getattr(source, name), 'source.' + name, low=1e-12, high=1.2)
    _require(_number(source.auxiliary_active_w, 'source.active_aux') == 0.
        and _number(source.auxiliary_standby_w, 'source.standby_aux') == 0.,
        'shared_floor_store_unallocated_source_auxiliary_is_outside_scope')
    for name in ('heating_available_kw', 'dhw_available_kw', 'available_hours', 'standby_heating_fraction'):
        _series(getattr(source, name), 'source.' + name,
            fraction=name in ('available_hours', 'standby_heating_fraction'))
    for label, auxiliary, facts in (
            ('heating', c.heating.auxiliary_input, evidence.heating_pump),
            ('dhw', c.hot_water.generator.auxiliary_input, evidence.dhw_pump)):
        _require(auxiliary is not None, label + ':explicit_source_owned_auxiliary_required')
        for key in ('pump_rated_power_w', 'pump_control_factor', 'regulation_power_w', 'other_power_w'):
            _number(getattr(auxiliary, key), label + '.' + key)
            _number(getattr(facts, key), label + '.facts.' + key)
        _series(auxiliary.operating_fraction, label + '.calendar', fraction=True)
        _series(facts.operating_fraction, label + '.source_calendar', fraction=True)
        # This checks the exact fact/operand contract only. The real operating
        # heat and electricity are independently recomputed from current Q.
        shared._pump(auxiliary, facts, [0.] * 8760)
    return dict(floor=spec, source=source, evidence=evidence, store=store,
        audit=dict(method=METHOD, physical_source_id=source.id,
            physical_source_eta_H_Hi=source.heating_performance,
            physical_source_eta_TV_Hi=source.dhw_performance,
            aggregate_generation_performances_remain_one=True,
            source_auxiliary_is_explicitly_zero=True,
            floor_eta_is_selected_row=floor.EFFICIENCY,
            exact_served_zone_ids=sorted(heated), preheater_zone_id=store.zone_id,
            acyclic_upstream_electricity_guard_required=True,
            documentary_facts_authenticated=False, whole_PENB_accepted=False, can_issue=False))


def _reviewed_original_tree(source):
    tree = ast.parse(source.decode())
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'calculate_main']
    _require(len(functions) == 1, 'shared_floor_store_original_entry_not_unique')
    function = functions[0]
    hook = _dump(_statement(ENTRY_HOOK))
    hooks = [n for n in function.body if _dump(n) == hook]
    _require(len(hooks) <= 1, 'shared_floor_store_duplicate_entry_dispatch')
    if hooks:
        # Only the exact source-reviewed insertion immediately after its
        # original docstring can be removed from the whole-module projection.
        _require(function.body[1] is hooks[0], 'shared_floor_store_entry_dispatch_moved')
        function.body.remove(hooks[0])
    _require(_digest(_dump(tree).encode()) == ORIGINAL_PROJECT_AST_SHA256,
        'shared_floor_store_original_project_module_AST_changed')
    _require(_digest(_dump(function).encode()) == ORIGINAL_CALCULATE_AST_SHA256,
        'shared_floor_store_original_MethodB_body_changed')
    return tree, function, len(hooks)


def source_review():
    from . import penb_thermal_store_project as project
    source = Path(project.__file__).read_bytes()
    _, original, hook_count = _reviewed_original_tree(source)
    return dict(verified=True, observed_project_source_sha256=_digest(source),
        original_project_source_sha256=ORIGINAL_PROJECT_SOURCE_SHA256,
        original_project_AST_sha256=ORIGINAL_PROJECT_AST_SHA256,
        original_calculate_AST_sha256=ORIGINAL_CALCULATE_AST_SHA256,
        root_entry_hook_count=hook_count,
        numerical_body_retained=True, shared_supply_or_global_pins_modified=False,
        no_configuration_source_removed=True, whole_PENB_accepted=False, can_issue=False)


def _local_calculator():
    from . import penb_thermal_store_project as project
    _, original, _ = _reviewed_original_tree(Path(project.__file__).read_bytes())
    changed = deepcopy(original)
    old, new = _statement(ORIGINAL_GUARD), _statement(SPECIALIZED_GUARD)
    indices = [i for i, n in enumerate(changed.body) if _dump(n) == _dump(old)]
    _require(len(indices) == 1, 'shared_floor_store_original_shared_exclusion_changed')
    index = indices[0]
    validator = _statement(VALIDATOR_CALL)
    changed.body[index:index + 1] = [new, validator]
    reversed_body = deepcopy(changed)
    _require(_dump(reversed_body.body[index]) == _dump(new)
        and _dump(reversed_body.body[index + 1]) == _dump(validator),
        'shared_floor_store_guard_projection_inventory_changed')
    reversed_body.body[index:index + 2] = [deepcopy(old)]
    _require(_dump(reversed_body) == _dump(original),
        'shared_floor_store_changed_a_MethodB_equation_or_operand')
    namespace = dict(vars(project))
    namespace['_SHARED_FLOOR_STORE_SOURCE_VALIDATOR'] = validate_configuration
    module = ast.fix_missing_locations(ast.Module(body=[changed], type_ignores=[]))
    exec(compile(module, '<reviewed-shared-floor-MethodB-composition>', 'exec', dont_inherit=True), namespace)
    return namespace['calculate_main']


def calculate_main(thermal, services, configuration, calculator, *, with_context=False):
    _require(selected(configuration), 'shared_floor_store_route_not_selected')
    result = _local_calculator()(thermal, services, configuration, calculator,
        with_context=with_context)
    # Source/time/floor/store/PV acceptance is separate and must be requested
    # on the real current native result. Calculation success is not a PASS.
    return result


def upstream_source_review(configuration, thermal, services, systems):
    """Non-circular source leaf: all OTHER room-return ports must be zero.

    This never calls C5, a general scope evaluator, a thermal solver, or the
    store acceptance evaluator. The C5 caller must independently prove the
    single signed store port and its zone/ambient/mix/convergence binding.
    """
    from . import penb_systems
    from . import penb_shared_constant_gas_proof as shared
    from . import penb_thermal_store_project as project
    result = dict(method=METHOD + ':fresh-upstream-zero-other-returns',
        verified=False, reasons=[], other_recoverable_room_ports_verified_zero=False,
        source_H_TV_book_verified=False, fresh_source_recalculated=False,
        floor_method_accepted=False, PV_method_accepted=False, store_method_accepted=False,
        upstream_thermal_method_accepted=False, whole_PENB_accepted=False, can_issue=False)
    try:
        selection = validate_configuration(configuration)
        ids = set(configuration.zones)
        _require(isinstance(thermal.get('hourly'), list) and len(thermal['hourly']) == 8760
            and all(set(row.get('zones', {})) == ids for row in thermal['hourly'])
            and set(services.get('zones', {})) == ids and set(systems.get('zones', {})) == ids,
            'shared_floor_source_leaf_exact_8760_zone_inventory_required')
        current, trace = calculate_main(thermal, services, configuration, penb_systems.calculate,
            with_context=True)
        _require(project.digest(current) == project.digest(systems),
            'shared_floor_source_leaf_stale_current_full_book')
        result['fresh_source_recalculated'] = True
        parent = trace['configuration_without_preheater']
        _require(parent.shared_heating_dhw_supply is not None and
            project.digest(parent.shared_heating_dhw_supply.model_dump(mode='json')) ==
            project.digest(configuration.shared_heating_dhw_supply.model_dump(mode='json')),
            'shared_floor_source_leaf_physical_source_changed')
        residual = trace['residual_parent_systems']
        source = shared.verify(parent, thermal, trace['residual_services'], residual,
            selection['evidence'])
        # Establish zero at each possible source cause, before inspecting a
        # summed zone port: +loss/-loss cancellation is not a zero-return proof.
        causes = dict(heating_distribution_fraction=parent.heating.recoverable_distribution_fraction,
            central_DHW_fraction=parent.hot_water.recoverable_loss_fraction)
        _require(all(type(v) in (int, float) and v == 0. for v in causes.values()),
            'shared_floor_source_leaf_nonzero_recoverable_source_cause')
        _require(selection['source'].boiler is None
            and parent.heating_supply is None and parent.dedicated_dhw_supply is None
            and not parent.heating_circuits and parent.dhw_distribution is None
            and not getattr(parent, 'local_heating_generators', None)
            and getattr(parent, 'active_systems', None) is None,
            'shared_floor_source_leaf_unreviewed_other_recovery_source')
        for key in ('CHP_annual_physical', 'CHP_national_accounting', 'CHP_PV_composition'):
            _require(residual.get(key) is None and systems.get(key) is None,
                'shared_floor_source_leaf_active_CHP_outside_scope:' + key)
        dispatch = residual['shared_heating_dhw_dispatch']
        _require(len(dispatch['sources']) == 1,
            'shared_floor_source_leaf_one_source_return_inventory_required')
        service_rows = dispatch['sources'][0]['services']
        _require(set(service_rows) == {'heating', 'dhw'},
            'shared_floor_source_leaf_shared_service_inventory')
        for service, row in service_rows.items():
            _require(row.get('equipment_calculation') is None
                and _number(row.get('ambient_input_kwh'), service + ':source_ambient') == 0.
                and _number(row.get('auxiliary_kwh'), service + ':source_auxiliary') == 0.,
                'shared_floor_source_leaf_nonempty_source_recovery_channel:' + service)
        recovery = residual.get('recoverable_zone_kwh')
        _require(isinstance(recovery, dict) and set(recovery) == ids,
            'shared_floor_source_leaf_other_return_zone_inventory')
        for zid, values in recovery.items():
            _require(isinstance(values, (list, tuple)) and len(values) == 8760,
                'shared_floor_source_leaf_other_return_clock:' + zid)
            _require(all(type(v) in (int, float) and math.isfinite(v) and v == 0. for v in values),
                'shared_floor_source_leaf_nonzero_other_room_return:' + zid)
        result.update(verified=True, source_H_TV_book_verified=True,
            other_recoverable_room_ports_verified_zero=True,
            other_return_zone_hours_checked=8760 * len(ids), zone_ids=sorted(ids),
            structural_zero_other_return_causes=causes,
            per_source_recoverable_channels_absent=True,
            physical_source_id=selection['source'].id,
            fresh_shared_source_book={key: source[key] for key in (
                'annual_kwh', 'operating_hours', 'operating_mean_power_w',
                'maximum_shared_hourly_runtime', 'parameters')},
            fresh_shared_source_review_sha256=project.digest(source),
            zero_other_room_returns_sha256=project.digest(recovery),
            configuration_sha256=project.digest(configuration.model_dump(mode='json')),
            thermal_sha256=project.digest(thermal), services_sha256=project.digest(services),
            current_systems_sha256=project.digest(systems),
            physical_source_sha256=project.digest(parent.shared_heating_dhw_supply.model_dump(mode='json')),
            independent_store_signed_room_proof_still_required=True,
            source_review=source_review())
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, OSError) as error:
        result['reasons'] = [str(error)]
    return result
