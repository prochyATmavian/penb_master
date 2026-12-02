"""Explicit proof that optional active-AHU code preserves the closed core.

The original source and AST fingerprints come from frozen runtime009. Only
ten exact, reviewed additions are removed by the AST projection. The new
source pin is a committed review decision, never a digest supplied by a user
or refreshed from the running file. Original acceptance modules stay intact.
"""
from __future__ import annotations

import ast
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

from . import penb_actual_ventilation_acceptance as legacy_ventilation
from . import penb_passive_heat_recovery as passive
from . import penb_ventilation_standard as standard
from .penb_actual_ventilation_acceptance import (
    _Rejected, _need, _raw, _sha, _flow_sha, _finite, _output_finite, _close,
    _series, _building, _without_coupled_gains, _oracle, _check_quality,
    _result_review, SCOPE, SOURCE_REVIEW, KERNEL_REVIEW, YEAR, WARMUP)


METHOD = 'reviewed-optional-active-AHU-preserves-closed-runtime009-v1'
ORIGINAL_SOURCE_SHA256 = 'be4d66a27b9dac5abf03e92d0e9f54a905c48423118af9740c5b0a2767d2b27a'
ORIGINAL_AST_SHA256 = 'ae0b7077872fa9625f21a47dd0ff67db5a109b2321d2a9da0ddee2f3abe2d3e7'
ORIGINAL_ENGINE_ZIP_SHA256 = 'ec9cc27be3ec421533fc704233b23cc2b3a2d32fd2fedb64b15a8edcdaedd182'
REVIEWED_EXTENDED_CORE_SHA256 = '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def'
REVIEWED_GROUND_PROOF_SHA256 = 'ed81c4b053d738d8841b1b52561c329b317f44e130c3477446ad4032094ea145'
REVIEWED_ACTIVE_PORT_SHA256 = 'd4c8f643b279456ae54ec491f6ae05d6bdf107297fffb37ad2cc8b70246b147a'
REVIEWED_LEGACY_PROOF_SHA256 = '74b717b16d7173251ba744948834f637a69f04a2a44e41b637408b2008152128'
# The exact original equations are reused below with this independent new
# review pin. The original module's globals/pins/functions are never changed.
REVIEWED_SOURCES = {
    'epb_building.py': REVIEWED_EXTENDED_CORE_SHA256,
    'penb_passive_heat_recovery.py': '7c3c186b8dc0dc486d3726b0f3d78056f079728d124d65ed9e93b904281a3b90',
    'penb_ventilation_fans.py': '2cf10b78ab8b38d62140ce895d4e3ce711181124670bea308d34b50733a998b9',
    'penb_ventilation_standard.py': '1c3e28ea7d69b25beb94f34dcdb7fcdd36a01f8f34a222d3bcede9699e5b77cb',
}
EXPECTED_REMOVALS = {
    'import': 1, 'dependency': 1, 'optional_field': 1,
    'validate_zone_self': 1, 'validate_case_self': 1, 'validate_case_argument': 1,
    'audit_initialization': 1, 'conditional_forcing': 1,
    'conditional_accumulation': 1, 'optional_output': 1,
}


def _dump(node):
    return ast.dump(node, include_attributes=False)


def _stmt(source):
    return _dump(ast.parse(source).body[0])


STMT_REMOVALS = {
    _stmt('from . import penb_active_ahu_models'): 'import',
    _stmt('active_ahu_supply: penb_active_ahu_models.BoundActiveSupply | None = Field(default=None, exclude_if=lambda value: value is None)'): 'optional_field',
    _stmt('penb_active_ahu_models.validate_zone(self)'): 'validate_zone_self',
    _stmt('penb_active_ahu_models.validate_case(self)'): 'validate_case_self',
    _stmt('penb_active_ahu_models.validate_case(case)'): 'validate_case_argument',
    _stmt('active_ahu_audit=penb_active_ahu_models.audit_rows(zones)'): 'audit_initialization',
    _stmt('if active_ahu_audit:\n    supply_forcing+=np.array([penb_active_ahu_models.forcing(z,h,n) for z,h in zip(zones,hs)])'): 'conditional_forcing',
    _stmt('if z.id in active_ahu_audit:\n    penb_active_ahu_models.accumulate(active_ahu_audit[z.id],z,hs[i],n,float(actual[i]))'): 'conditional_accumulation',
}
OPTIONAL_OUTPUT = _dump(ast.parse(
    'dict(**(dict(active_ahu_supply_audit=active_ahu_audit) if active_ahu_audit else {}))'
).body[0].value.keywords[0])


class _ProjectReviewedOptionalAdditions(ast.NodeTransformer):
    def __init__(self):
        self.removed = Counter()

    def visit(self, node):
        if isinstance(node, ast.stmt):
            label = STMT_REMOVALS.get(_dump(node))
            if label:
                self.removed[label] += 1
                return None
        return super().visit(node)

    def visit_Assign(self, node):
        if (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == 'IMPLEMENTATION_SHA256'):
            for item in ast.walk(node.value):
                if isinstance(item, ast.List):
                    before = len(item.elts)
                    item.elts = [x for x in item.elts if not (
                        isinstance(x, ast.Constant) and x.value == 'penb_active_ahu_models.py')]
                    self.removed['dependency'] += before-len(item.elts)
        return self.generic_visit(node)

    def visit_keyword(self, node):
        if _dump(node) == OPTIONAL_OUTPUT:
            self.removed['optional_output'] += 1
            return None
        return self.generic_visit(node)


def project_source(source):
    """Pure source observation, not an acceptance override or executable code."""
    from . import penb_ground_core_preservation as ground
    tree, ground_removals = ground.project_tree(source)
    visitor = _ProjectReviewedOptionalAdditions()
    tree = visitor.visit(tree)
    representation = _dump(tree)
    ground_inventory_matches = not ground_removals or ground_removals == ground.EXPECTED_REMOVALS
    return dict(normalized_ast_sha256=hashlib.sha256(representation.encode()).hexdigest(),
        exact_removed_additions=dict(visitor.removed),
        exact_addition_inventory_matches=(dict(visitor.removed) == EXPECTED_REMOVALS and ground_inventory_matches),
        ground_extension_projection=dict(exact_removed_additions=ground_removals,
            exact_addition_inventory_matches=ground_inventory_matches))


def review():
    folder = Path(__file__).parent
    source = (folder/'epb_building.py').read_bytes()
    observed = hashlib.sha256(source).hexdigest()
    port = hashlib.sha256((folder/'penb_active_ahu_models.py').read_bytes()).hexdigest()
    legacy = hashlib.sha256((folder/'penb_actual_ventilation_acceptance.py').read_bytes()).hexdigest()
    from . import penb_ground_core_preservation as ground
    ground_review = ground.review()
    ground_proof_sha = hashlib.sha256(Path(ground.__file__).read_bytes()).hexdigest()
    reasons = []
    try:
        projection = project_source(source.decode())
        if ground_proof_sha != REVIEWED_GROUND_PROOF_SHA256 or not ground_review['verified']:
            reasons.append('unreviewed_optional_ground_preservation_chain')
        if observed != REVIEWED_EXTENDED_CORE_SHA256:
            reasons.append('unreviewed_extended_kernel_source_revision')
        if port != REVIEWED_ACTIVE_PORT_SHA256:
            reasons.append('unreviewed_active_port_or_none_branch_revision')
        if legacy != REVIEWED_LEGACY_PROOF_SHA256:
            reasons.append('original_passive_equation_proof_changed')
        if projection['normalized_ast_sha256'] != ORIGINAL_AST_SHA256:
            reasons.append('an_old_equation_or_operand_changed_outside_exact_optional_additions')
        if not projection['exact_addition_inventory_matches']:
            reasons.append('unexpected_optional_extension_inventory')
    except (ValueError, TypeError, SyntaxError) as error:
        projection = {}
        reasons.append('unreadable_kernel_source_projection: '+str(error))
    return dict(method=METHOD, verified=not reasons,
        original_source_sha256=ORIGINAL_SOURCE_SHA256,
        original_normalized_ast_sha256=ORIGINAL_AST_SHA256,
        frozen_engine_zip_sha256=ORIGINAL_ENGINE_ZIP_SHA256,
        reviewed_current_kernel_sha256=REVIEWED_EXTENDED_CORE_SHA256,
        observed_kernel_sha256=observed, observed_active_port_sha256=port,
        projection=projection, reasons=reasons,
        ground_extension_preservation=ground_review,
        observed_ground_proof_sha256=ground_proof_sha,
        inactive_optional_port_has_no_numeric_effect=not reasons,
        old_globals_or_expected_pins_modified=False,
        active_forcing_physics_accepted_by_this_proof=False,
        unchanged_legacy_scope_only=True, whole_PENB_accepted=False, can_issue=False)


def passive_review(configuration, compiled, system_cases=None):
    """Recheck the exact original passive equations under the reviewed kernel.

    A source-copy of the old proof body below is deliberately AST-identical.
    Its independent helpers and all old leaf source pins remain unchanged.
    Only this new module owns the separately reviewed extended-kernel pin.
    """
    preservation = review()
    if not preservation['verified']:
        return dict(status='method_evidence_missing', scope=SCOPE,
            reasons=[dict(code='core_preservation', detail='; '.join(preservation['reasons']))],
            accepted_scope_sha256=None, core_preservation=preservation)
    result = _original_passive_equations(configuration, compiled, system_cases)
    result['core_preservation'] = preservation
    result['extended_kernel_scope'] = 'original_selected_passive_equations_and_original_input_results_only'
    result['old_globals_modified'] = False
    return result


def capacity_review(configuration, compiled, reference_result, *, source_document=None):
    """Preserve the original capacity checks; bridge only the one core pin."""
    from . import penb_capacity_acceptance as legacy
    result = legacy.evaluate(configuration, compiled, reference_result,
        source_document=source_document)
    preservation = review()
    result['core_preservation'] = preservation
    source = Path(legacy.__file__).read_bytes()
    if (not preservation['verified'] or hashlib.sha256(source).hexdigest() !=
            '8436e16fac590719476dbb0d0c900d4b2d3cedebb802fe04dffc08a4faa41fdf'):
        return result
    dependencies = result['dependency_observation']['files']
    # Never waive another source/mapper dependency, area fact or scope reason.
    original = {
        'epb_building.py': ORIGINAL_SOURCE_SHA256,
        'penb_hourly.py': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961',
        'penb_capacity.py': '1c58700c66aa88a5ba2d06d2ae72a38d63dc0aeb5a3eec9edd8e2e1a6b281d1e',
        'geometry.py': 'c78833911348fc73824928abeb49df77d65333e1bc943980bba77dccf5f35b23',
    }
    if (legacy.REVIEWED_CORE_SHA256 != original
            or dependencies.get('epb_building.py') != REVIEWED_EXTENDED_CORE_SHA256
            or any(dependencies.get(k) != v for k, v in original.items() if k != 'epb_building.py')
            or result['standard_mapping_reasons'] != ['reviewed_numerical_core_changed']):
        return result
    result['original_standard_mapping_reasons'] = list(result['standard_mapping_reasons'])
    result['standard_mapping_reasons'] = []
    result['standard_node_mapping_verified'] = True
    mapping = (not result['reference_mapping_reasons']
               and result['model_compiler_Ause_binding_verified'])
    component = mapping and result['useful_internal_area_source_verified']
    result.update(reference_internal_aggregate_mapping_verified=bool(mapping),
        reference_internal_aggregate_component_verified=bool(component),
        status=('verified_component_for_declared_scope' if component else
                'method_evidence_missing' if result['reference_mapping_reasons'] else 'input_context_missing'),
        kernel_extension_is_only_waived_dependency=True, old_globals_modified=False)
    result['accepted_scope_sha256'] = _sha({k:v for k,v in result.items() if k != 'accepted_scope_sha256'})
    return result


def _original_passive_equations(configuration, compiled, system_cases=None):
    """Review fresh source-bound actual operands and optional computed results."""
    result = dict(method=standard.METHOD, scope=SCOPE, status='input_context_missing',
        phase='results' if system_cases is not None else 'inputs_and_operator_only', reasons=[],
        actual_ventilation_operator_verified=False, current_hour_matrix_addition_verified=False,
        actual_fans_verified=False, fan_results_checked=False, room_boundary_results_checked=False,
        operating_domain_checked=False, quality_report_checked=False, coupled_gain_binding_verified=False,
        observations_by_zone={}, accepted_scope_sha256=None, whole_room_solver_verified=False,
        whole_AHU_method_accepted=False, actual_product_verification=False, can_issue=False,
        physical_baseline_requires_separate_acceptance=True,
        supported_range=dict(zone_count=1, heated=True, cooling=False, coupling='uncoupled_iso52016',
            actual_method=standard.METHOD, balanced_flow='source design or exactlyoff',
            fan_count=2, equal_per_fan_SFP=True, core_fan_heat_fractions_each_maximum=.5,
            unit_test_boundary='residential EN13141-7/-8; zero extraSUP/ETA fan temperature effects'),
        source_review=SOURCE_REVIEW, kernel_review=KERNEL_REVIEW,
        limitations=['Independent source-bound current-air ventilation port and selected matrix insertion only; the physical envelope/storage/thermostat solver requires separate acceptance.',
            'Unit-test temperature effectiveness is not a full AHU first-law or product authenticity proof.',
            'No variable off-design flow, latent/active treatment, frost outside declared domain, shared/multizone/pressure/directed or cooling method is accepted.',
            'Input phase has no computed return-temperature/fan/room-boundary result verification.'],
        roundoff_policy=dict(relative=2e-12, absolute=1e-8, normative_or_vendor_tolerance=False))
    try:
        from .penb_air_properties import calculate as air_properties
        observed = {name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in REVIEWED_SOURCES}
        result['reviewed_implementation_hashes'] = observed
        _need(observed == REVIEWED_SOURCES, 'unreviewed_kernel_revision',
            'A selected kernel/passive/fan/standard implementation differs from its independently reviewed revision.', method=True)
        _need(compiled.get('configuration_sha256') == _sha(configuration.model_dump(mode='json')),
            'stale_compiled_configuration', 'Fresh compiled configuration identity does not match the current typed configuration.')
        case = _building(compiled['actual'])
        if not any(u.mechanical_ventilation for u in configuration.zones.values()):
            result['status'] = 'not_applicable'
            return result
        _need(len(case.zones) == 1 and len(configuration.zones) == 1,
            'actual_multizone_outside_scope', 'This actual ventilation-port proof is restricted to one zone.', method=True)
        zone = case.zones[0]
        zid = zone.id
        _need(set(configuration.zones) == {zid} and set(compiled['services']['zones']) == {zid},
            'actual_zone_context', 'Current use, physical zone and compiled services do not share exactly one identity.')
        use, service = configuration.zones[zid], compiled['services']['zones'][zid]
        _need(case.partition_coupling == 'uncoupled_iso52016' and configuration.zone_coupling == 'uncoupled_iso52016',
            'actual_coupling_outside_scope', 'Only the independently reviewed uncoupled single-zone kernel insertion is accepted.', method=True)
        _need(case.directed_airflow is None and configuration.directed_airflow is None and
            not case.air_links and not case.thermal_links and not case.external_unconditioned and
            zone.pressure_infiltration is None and use.pressure_infiltration is None,
            'actual_airflow_network_outside_scope', 'Pressure/directed/interzone/buffer combinations require a separate composition proof.', method=True)
        _need(type(use.mechanical_ventilation) is bool and use.mechanical_ventilation and
            type(service.get('mechanical_ventilation')) is bool and service['mechanical_ventilation'] and
            use.heating_enabled and zone.heating_capacity_w > 0,
            'actual_mechanical_context', 'The sourced actual system must mechanically ventilate a heated zone.')
        _need(not use.cooling_enabled and zone.cooling_capacity_w == 0 and not any(h.cooling_enabled for h in zone.hours),
            'actual_cooling_outside_scope', 'The selected actual composition is annual heating-only.', method=True)
        _need(use.passive_balanced_heat_recovery is not None and zone.passive_balanced_heat_recovery is not None,
            'missing_actual_native_component', 'Provide an explicit native actual design/test/fan-heat boundary; mechanical/scalar flags are not a substitute.')
        component = passive.PassiveBalancedHeatRecovery.model_validate(_raw(use.passive_balanced_heat_recovery, python=True))
        bound = passive.BoundPassiveBalancedHeatRecovery.model_validate(_raw(zone.passive_balanced_heat_recovery, python=True))
        _need(component.method == standard.METHOD and component.efficiency_test_standard in ('EN308_core','EN13141-7_unit','EN13141-8_unit'),
            'actual_test_boundary_outside_scope', 'Only the selected source-bound core or residential unit test boundary is accepted.', method=True)
        unit = component.efficiency_test_standard in ('EN13141-7_unit','EN13141-8_unit')
        _need(type(service.get('residential')) is bool and type(use.residential) is bool and
            service['residential'] == use.residential, 'actual_typology_context', 'Current physical use and compiled typology disagree.')
        _need(not unit or use.residential, 'unit_test_residential_context', 'EN13141 unit boundary in this reviewed scope requires residential use.', method=True)
        f = component.fan_heat_allocation
        _need(unit or f.downstream_supply_fraction <= .5 and f.upstream_extract_fraction <= .5,
            'actual_fan_heat_topology', 'Each equal-power fan owns at most half of the total two-fan input; source fractions cannot assign more.', method=True)
        _need(component.choices_basis is not None and component.zero_other_treatments_basis is not None,
            'missing_actual_choice_source', 'Actual test/operating choices and unused treatments need their own source basis.')
        _need(bound.role == 'actual' and bound.zone_id == zid and bound.component == component and
            bound.annual_heating_recovery_efficiency is None and bound.reference_parameter_basis is None and
            bound.component_to_annual_parameter_basis is None,
            'actual_component_source_context', 'Bound actual component is stale or inherits a reference parameter.')
        _need(use.heat_recovery_efficiency == 0 and zone.ventilation_heat_recovery is None and
            zone.reference_ventilation_recovery is None and zone.ventilation_supply_profile is None and
            use.ventilation_supply_profile is None and
            not any(h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h for h in zone.hours),
            'duplicate_actual_operator', 'Scalar/prescribed/reference/legacy mechanical recovery would duplicate the actual current-air port.')
        _need(type(use.fan_count) is int and type(service.get('fan_count')) is int and
            use.fan_count == service['fan_count'] == bound.fan_count == 2 and
            use.fan_sfp_ws_m3 == service.get('fan_sfp_ws_m3') == bound.fan_sfp_ws_m3,
            'actual_fan_source_context', 'Exactly two equal source-declared per-fan SFP operands must match the actual service ledger.')
        flows = _series(service.get('mechanical_flow_m3_h'), 'Actual mechanical flow')
        outdoor = _series(service.get('outdoor_flow_m3_h'), 'Actual outdoor ventilation flow')
        infiltration = service.get('infiltration_flow_m3_h')
        _need(flows == outdoor == list(bound.eligible_flow_m3_h) and
            _finite(infiltration) and infiltration >= 0 and infiltration == bound.unrecovered_flow_m3_h,
            'actual_physical_flow_context', 'Actual fan/eligible/outdoor/infiltration streams do not match the bound physical source.')
        _need(zone.air_capacity_wh_m3k == air_properties(configuration.air_properties)['air_capacity_wh_m3k'],
            'actual_air_property_context', 'Current actual port C differs from the selected ISO physical air-property input.')
        _need(bound.calendar == 'hourly_nonleap_2001_no_DST' and bound.warmup == 'repeat_final_744_hours' and
            bound.fan_rated_flow_m3_h == max(flows), 'actual_flow_clock_context', 'Actual flow/clock binding is stale.')
        climate = [[h.month, h.hour_ending, float(h.temperature_c)] for h in zone.hours[WARMUP:]]
        climate_sha = hashlib.sha256(json.dumps(climate, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        _need(bound.climate_sha256 == climate_sha, 'actual_climate_source_context', 'Actual component climate hash differs from the current physical calendar/temperature input.')
        domain = component.frost_free_domain
        maximum_error = 0.
        for n, h in enumerate(zone.hours):
            i = (n-WARMUP) % YEAR
            source_hour = zone.hours[WARMUP+i]
            q = flows[i]
            _need(q == 0 or q == component.design_flow_m3_h,
                'actual_off_design_flow', f'Physical row{n+1}: only exact design flow oroff is covered.', method=True)
            _need(_close(h.airflow_m3_h, q+infiltration) and
                (h.month,h.hour_ending,h.temperature_c) == (source_hour.month,source_hour.hour_ending,source_hour.temperature_c),
                'actual_physical_flow_context', f'Physical row{n+1}: changed physical flow or nonrepeated warmup climate.')
            _need(q == 0 or domain.minimum_outdoor_c <= h.temperature_c <= domain.maximum_outdoor_c,
                'actual_outdoor_outside_domain', f'Physical row{n+1}: outdoor temperature is outside the sourced dry/frost-free domain.', method=True)
            H, P = q*zone.air_capacity_wh_m3k, 2.*q*bound.fan_sfp_ws_m3/3600.
            offset = f.upstream_extract_fraction*P/H if H else 0.
            probes = [domain.minimum_return_air_c-offset, domain.maximum_return_air_c-offset]
            for air in probes:
                wanted = _oracle(q=q, infiltration=infiltration, capacity=zone.air_capacity_wh_m3k,
                    eta=component.design_temperature_efficiency, sfp=bound.fan_sfp_ws_m3,
                    supply_fraction=f.downstream_supply_fraction, extract_fraction=f.upstream_extract_fraction,
                    outdoor=h.temperature_c, air=air)
                reduction, extra = passive.coefficients(zone,h,n)
                _need(_close(reduction, wanted['reduction_w_k']) and _close(extra, wanted['extra_rhs_w']),
                    'actual_affine_operator_equation', f'Physical row{n+1}: current-air diagonal/RHS differs from the independent port equation.', method=True)
                calculated = passive.step(zone,h,n,air)
                for key in ('supply_c','return_hr_c','exhaust_hr_c','fan_electric_power_w','heat_recovery_power_w',
                    'signed_supply_forcing_w','eligible_net_heat_w','unrecovered_net_heat_w','component_first_law_residual_w'):
                    _need(_close(calculated.get(key), wanted[key]), 'actual_port_equation',
                        f'Physical row{n+1}: {key} differs from the independent current-air equation.', method=True)
                    maximum_error = max(maximum_error, abs(calculated[key]-wanted[key]))
                _need(_close(wanted['eligible_net_heat_w']+wanted['unrecovered_net_heat_w'], wanted['ventilation_net_heat_w']),
                    'actual_room_port_identity', 'Independent stream and matrix forms do not close.', method=True)
        observed_zone = dict(component_sha256=_sha(component.model_dump(mode='json')),
            climate_sha256=climate_sha, flow_sha256=_flow_sha(flows),
            design_flow_m3_h=component.design_flow_m3_h, effective_design_efficiency=component.design_temperature_efficiency,
            test_standard=component.efficiency_test_standard, fan_count=2, per_fan_sfp_ws_m3=bound.fan_sfp_ws_m3,
            air_capacity_wh_m3k=zone.air_capacity_wh_m3k, infiltration_flow_m3_h=infiltration,
            physical_operator_hours_checked=YEAR+WARMUP, independent_probe_count=2,
            maximum_operator_roundoff=maximum_error, actual_product_verification=False,
            unit_test_normalized_temperature_boundary=unit, nominal_reference_eta_used=False)
        result['observations_by_zone'][zid] = observed_zone
        result.update(actual_ventilation_operator_verified=True,
            current_hour_matrix_addition_verified=True, actual_fans_verified=True)
        if system_cases is not None:
            _need(isinstance(system_cases, dict), 'missing_actual_result', 'Actual result roles are missing.')
            observed_zone['results'] = _result_review(system_cases.get('actual'), configuration,
                case, service, component, bound, flows, infiltration, unit)
            result.update(fan_results_checked=True, room_boundary_results_checked=True,
                operating_domain_checked=True, quality_report_checked=True, coupled_gain_binding_verified=True)
        result['accepted_scope_sha256'] = _sha(dict(method=standard.METHOD, scope=SCOPE,
            configuration_sha256=compiled['configuration_sha256'],
            actual_physical_sha256=_sha(case.model_dump(mode='json')), implementation=observed,
            phase=result['phase'], observations=result['observations_by_zone']))
        result['status'] = 'verified_component_for_declared_scope'
    except _Rejected as exc:
        result['status'] = 'method_evidence_missing' if exc.method else 'input_context_missing'
        result['reasons'].append(dict(code=exc.code,detail=exc.detail))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError) as exc:
        result['status'] = 'input_context_missing'
        result['reasons'].append(dict(code='invalid_or_missing_typed_context', detail=f'{type(exc).__name__}: {str(exc)[:600]}'))
    return result
