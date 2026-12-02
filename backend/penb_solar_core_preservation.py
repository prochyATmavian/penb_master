"""Exact legacy-None compiler preservation for the closed solar component.

This is a separately reviewed source bridge, not a replacement solar method.
The complete compiler ASTs, specialized only at the literal reviewed opt-in
additions, must retain the old module ASTs. Both new configuration ports and
every applicable actual/reference ground port must be strictly None. New mass
inventories and source-ground packages receive no acceptance here.

The review decision is encoded below; no saved PASS, artifact, vendor total,
annual solver result or user-supplied digest is used as an acceptance input.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path


METHOD = 'exact-legacy-None-solar-source-preservation-v1'
BASIS = 'strict_None_whole_AST_compiler_and_ground_active_kernel_preservation'
OLD_SOURCES = {
    'epb_building.py': '6dfd4276c04b746769db9d360e08f91d5e11984c73a45e9a6717074a931e95f3',
    'penb_solar.py': 'ce5484c10959285bcdec6d6c9501dcbc4d823dab19ef5855f743807df24fe78c',
    'penb_solar_iso.py': 'e54f02b2a568a3de3dfcdf07ab8d9abeaec9fb372208d57765178277a3431ffa',
    'penb_shading.py': '3cc65ff7b94c56179d7c8073bb2d33f26437c31fa26682b7e4749bcd27fdbe84',
    'penb_project_adapter.py': '0327953f4cafa22d02ac9aa97ca1ae92352c74f4a9663e2428d9aed055880c6c',
    'penb_reference_calculation.py': '1b85f2a5ecffdb5c10c08a911aedeefbc226ab07dbc0b4b53ba8e78a6ca794db',
    'penb_solar_shading.py': 'd01ec5a156cc56dd05a3bd421e0180fd0fd665fd3b0cd61a9d4747d86b8d64d3',
}
# Only these three revisions are bridged. All other original source pins must
# still match literally; a changed later revision needs another review.
CHANGED_SOURCES = {
    'epb_building.py': '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def',
    'penb_project_adapter.py': '8ea59b5a90677e06cc88916faf8b9671a7ff4aa9919db5635d0d72fc46faf5f2',
    'penb_reference_calculation.py': 'df31c8480b968ab46c57016f87db46bd87f450ccb5f049ee1e8d13af6beb9502',
}
SUPPORT_SOURCES = {
    'penb_assessment_models.py': '6c5acfa5fe992ed0c0364325f391f9dc62aaf592a96c8bd7ed1c91dc2eb15cbd',
    'penb_reference_mass_inventory.py': 'b3f329eeea6577b6e853ede22e2bf07d0394a23997d9053d3c256995671e7e92',
    'penb_ground_property_package.py': 'e6684f17b8664c903cf7219231b698d8fc43a75d0f26c5f380e7469016bbeea5',
    'penb_ground_core_preservation.py': 'ed81c4b053d738d8841b1b52561c329b317f44e130c3477446ad4032094ea145',
    'penb_active_core_preservation.py': '2b21d11bc844dec52f27b9cdada2f7b3b99ee97254e654a816a6dad58a412dd6',
}
OLD_AST_SHA256 = {
    'penb_project_adapter.py': '1e529bfaa9ef592c4494c4f451956aad979e674446b37cc2da71585351e0444d',
    'penb_reference_calculation.py': '9a5029262d0d416a20d4faf6c09d7b407aff1c0f31fc2a4624625cc60e6f06c0',
}
REVIEW_EVIDENCE = {
    'semantic_review': 'artifacts/penb-independent-acceptance-2026-10-29/document-vendor001/none-input-semantic-review001.json',
    'semantic_review_sha256': '9e08c7606a4ce902088050e00cac926c0f96fde1053f1f6941b94042dfdd7bc3',
    'compiler_operand_witness': 'artifacts/penb-independent-acceptance-2026-10-29/none-solar-preservation001/receipt.json',
    'compiler_operand_witness_sha256': 'be56423eec4b672ddd301ea586465c54d80b9e5ebc37e4988019c675edca1c58',
    'witness_cases': 8, 'witness_roles': 24,
    'artifact_status_consumed_at_runtime': False,
}
CONFIG_PORTS = ('internal_mass_inventories_by_role', 'ground_property_packages_by_role')
CURRENT_BASIS = 'current_single_zone_outdoor_constant_coefficient_solar_ports'
# The current path rechecks the actual and reference hourly operands. The
# historical whole-AST review above keeps its original source boundaries.
CURRENT_SOURCES = {
    **OLD_SOURCES,
    'epb_building.py': 'f863f4f89ced78401b97f52f371ff1fe690b63c4d12f608ce1c66f8a82775db0',
    'penb_solar.py': 'f6db05d96b5c792e323d2e26379c3fa12968bf9473b9f84ec091502dc567a399',
    'penb_project_adapter.py': '69314469c2da8b5d63736634477b62811a6f5c40fd6a7c28f59055dae2f9ab03',
    'penb_reference_calculation.py': '67ef04431b5bc03997f20dddcbe8022f1e669ab39f27b16beed2c14897454183',
    'penb_solar_shading.py': 'd1228c39fd1894415af526720dae5de29533347cbbcb94137678e562d354496c',
    'penb_assessment_models.py': 'df41950b38ceef1225fb597d61f9c397bd8797cf23bc7eab84357a30105994e4',
    'penb_ground_property_package.py': '4d8d638c8162d1ceaca6e2be78737663039ee9556d5f13fb3f4b0ca98e4948df',
    'penb_reference_mass_inventory.py': 'aa351a06f48a2fa3198a0139fa6ca0042175472284f8d05cf4ed413c7d4728f2',
    'penb_ground_core_preservation.py': SUPPORT_SOURCES['penb_ground_core_preservation.py'],
    'penb_active_core_preservation.py': SUPPORT_SOURCES['penb_active_core_preservation.py'],
    'penb_climate.py': 'd98a959ab9cae59b6a99393b27f4b46ff7fdd70a115506e3b964fd4e33ace03b',
    'penb_solar_acceptance.py': 'be6eaba651fd5eed90b6ad04f052f23759547ea4171edfa577653e602891c453',
    'penb_assessment_calc.py': '18e0190937c37103618a16cc3c200e3c5bc1b1f6e53b0078f1b3dab6af9b9c15',
    'penb_exchange.py': 'a9035392a8747496d2d50719adfc26afa47c27c6c510486c77d1c6c521df583a',
    'penb_hourly.py': 'f3a29debe65e2d2b142ac3b6733f6d959281131a40b3925d77e76853a268d700',
    'penb_surface_assignments.py': 'c3ced56355b5dd64c934ea431e8a26f7e932c98f4acf07ea4177a64484609454',
}


def _dump(node):
    return ast.dump(node, include_attributes=False)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _read_source(name):
    return (Path(__file__).parent / name).read_bytes()


def _statements(text):
    return ast.parse(text).body


def _target(node):
    return ast.unparse(node.targets[0]) if isinstance(node, ast.Assign) else None


def _exact(observed, expected, label, checks):
    good = [_dump(n) for n in observed] == [_dump(n) for n in _statements(expected)]
    checks.append(dict(check=label, verified=good, removed_statements=len(observed)))
    if not good:
        raise ValueError('unreviewed_exact_addition: ' + label)


def project_compiler_source(name, source):
    """Specialize literal None-only no-ops; check the entire remaining AST."""
    if name not in OLD_AST_SHA256:
        raise ValueError('unsupported_compiler_projection')
    from .penb_temperature_control_preservation import legacy_source
    if hashlib.sha256(Path(__file__).with_name('penb_temperature_control_preservation.py').read_bytes()).hexdigest() != '3bf0b94783bc5db28ded97bc6a20c23a77c8e149681ca7f160a6835f23a9de99':
        raise ValueError('unreviewed_temperature_proof')
    source = legacy_source(name, source)
    tree = ast.parse(source.decode() if isinstance(source, bytes) else source)
    checks = []
    imports = [n for n in tree.body if isinstance(n, ast.ImportFrom)
        and n.level == 1 and n.module is None
        and [(a.name, a.asname) for a in n.names] == [
            ('penb_reference_mass_inventory', None), ('penb_ground_property_package', None)]]
    _exact(imports, 'from . import penb_reference_mass_inventory, penb_ground_property_package',
        'exact_optional_helper_import', checks)
    tree.body = [n for n in tree.body if n not in imports]
    function_name = 'compile_project' if name == 'penb_project_adapter.py' else 'build_reference'
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function_name]
    if len(functions) != 1:
        raise ValueError('non_unique_compiler_entry')
    function = functions[0]
    if name == 'penb_project_adapter.py':
        start = next(i for i, n in enumerate(function.body) if _target(n) == 'actual_raw')
        end = next(i for i, n in enumerate(function.body[start:], start) if _target(n) == 'actual')
        block = function.body[start:end + 1]
        _exact(block[1:-1], '''explicit_inventory_audit={}
actual_inventories=(config.internal_mass_inventories_by_role or {}).get('actual',{})
if actual_inventories:
    actual_raw,explicit_inventory_audit=penb_reference_mass_inventory.apply_to_case(actual_raw,actual_inventories)
    for zid,audit_row in explicit_inventory_audit.items():
        declared=config.zones[zid].internal_capacity
        if declared is not None and not math.isclose(declared.capacity_j_m2k,audit_row['environment_areal_capacity_j_m2k'],rel_tol=0,abs_tol=1e-8):
            raise ValueError('Declared internal aggregate contradicts its explicit physical mass inventory.')
actual_packages=(config.ground_property_packages_by_role or {}).get('actual',{})
for zone in actual_raw['zones']:
    if zone['id'] in actual_packages:
        zone['ground_source_packages']=[p.model_dump(mode='json') for p in actual_packages[zone['id']]]
''', 'exact_adapter_None_derived_maps_and_guarded_calls', checks)
        _exact([block[-1]], 'actual=epb_building.Building.model_validate(actual_raw)',
            'exact_original_validation_call', checks)
        if (not isinstance(block[0], ast.Assign) or len(block[0].targets) != 1
                or _target(block[0]) != 'actual_raw'):
            raise ValueError('unreviewed_original_raw_argument_shape')
        replacement = _statements('actual=epb_building.Building.model_validate(actual_raw)')[0]
        replacement.value.args[0] = deepcopy(block[0].value)
        function.body[start:end + 1] = [replacement]
        extra = [n for n in function.body if isinstance(n, ast.If)
            and ast.unparse(n.test) in ('explicit_inventory_audit', 'actual_packages')]
        _exact(extra, '''if explicit_inventory_audit:
    compiled['explicit_internal_mass_inventory_audit']=dict(actual=explicit_inventory_audit)
if actual_packages:
    compiled['source_ground_property_package_audit']=dict(actual={z.id:penb_ground_property_package.build_for_zone(z,calculation_role='actual')['audit'] for z in actual.zones if z.ground_source_packages is not None})
''', 'exact_adapter_guarded_audit_writes', checks)
    else:
        start = next(i for i, n in enumerate(function.body) if _target(n) == 'actual_source_package_zones')
        _exact(function.body[start:start + 2], '''actual_source_package_zones={z['id'] for z in raw['zones'] if z.get('ground_source_packages') is not None}
for zone in raw['zones']:
    zone.pop('ground_source_packages',None)
''', 'exact_reference_serialized_None_detection_and_noop_pop', checks)
        del function.body[start:start + 2]
        start = next(i for i, n in enumerate(function.body) if _target(n) == 'role_inventories')
        end = next(i for i, n in enumerate(function.body[start:], start)
            if isinstance(n, ast.AugAssign) and ast.unparse(n.target) == "raw['name']")
        _exact(function.body[start:end], '''role_inventories=(c.internal_mass_inventories_by_role or {}).get(purpose,{})
role_inventory_audit={}
if role_inventories:
    raw,role_inventory_audit=penb_reference_mass_inventory.apply_to_case(raw,role_inventories)
    compiled.setdefault('explicit_internal_mass_inventory_audit',{})[purpose]=role_inventory_audit
role_packages=(c.ground_property_packages_by_role or {}).get(purpose,{})
if actual_source_package_zones-set(role_packages):
    raise ValueError('An actual source ground package needs an independently rebuilt package for each reference purpose; legacy fallback is not selected silently.')
for zone in raw['zones']:
    if zone['id'] in role_packages:
        zone['ground_source_packages']=[p.model_dump(mode='json') for p in role_packages[zone['id']]]
''', 'exact_reference_None_role_maps_and_guarded_calls', checks)
        del function.body[start:end]
        extra = [n for n in function.body if isinstance(n, ast.If)
            and ast.unparse(n.test) in ('role_inventory_audit', 'role_packages')]
        _exact(extra, '''if role_inventory_audit:
    audit['explicit_internal_mass_inventory']=role_inventory_audit
if role_packages:
    package_audit={z.id:penb_ground_property_package.build_for_zone(z,calculation_role=purpose)['audit'] for z in case.zones if z.ground_source_packages is not None}
    compiled.setdefault('source_ground_property_package_audit',{})[purpose]=package_audit
    audit['source_ground_property_package']=package_audit
''', 'exact_reference_guarded_audit_writes', checks)
    function.body = [n for n in function.body if n not in extra]
    digest = _sha(_dump(tree).encode())
    return dict(verified=digest == OLD_AST_SHA256[name],
        original_module_ast_sha256=OLD_AST_SHA256[name], specialized_module_ast_sha256=digest,
        exact_specialization_checks=checks, original_equations_and_operator_order_preserved=digest == OLD_AST_SHA256[name])


def _typed_none_case(value, label):
    from .epb_building import Building
    if not isinstance(value, (Building, dict)):
        raise ValueError(label + ': physical_input_not_typed_or_raw_Building')
    raw = value.model_dump(mode='python') if isinstance(value, Building) else deepcopy(value)
    if not isinstance(raw.get('zones'), list) or not raw['zones']:
        raise ValueError(label + ': missing_physical_zones')
    for zone in raw['zones']:
        if not isinstance(zone, dict) or zone.get('ground_source_packages') is not None:
            raise ValueError(label + ': ground_source_packages_is_not_None')
        if zone.get('active_ahu_supply') is not None:
            raise ValueError(label + ': active_ahu_supply_is_not_None')
    # Validate a dictionary, never trust a model_construct/model_copy instance.
    typed = Building.model_validate(raw)
    if any(z.ground_source_packages is not None or z.active_ahu_supply is not None for z in typed.zones):
        raise ValueError(label + ': typed_optional_zone_port_is_not_None')
    return typed


def review(configuration, compiled, observed):
    """Fresh exact source and input review; performs no annual heat calculation."""
    result = dict(method=METHOD, verified=False, preservation_basis=BASIS, reasons=[],
        literal_reviewed_sources_match=False, original_expected_sources=dict(OLD_SOURCES),
        observed_solar_sources=deepcopy(observed), source_preservation_only=True,
        compiler_projections={}, typed_None_ports_verified=False, reviewed_roles=[],
        review_evidence=deepcopy(REVIEW_EVIDENCE), source_files_read_at_runtime=False,
        new_inventory_or_ground_methods_accepted=False, original_pins_or_globals_modified=False,
        annual_solver_called=False, whole_PENB_accepted=False, can_issue=False)
    try:
        from . import penb_solar_acceptance as legacy
        from . import penb_ground_core_preservation as ground
        from . import penb_active_core_preservation as active
        from .penb_assessment_models import Assessment
        from .epb_building import Zone
        from .penb_assessment_calc import reference_plan
        from .penb_reference_calculation import build_references
        if legacy.REVIEWED_SOURCES != OLD_SOURCES:
            raise ValueError('original_solar_source_pins_changed')
        sources = {name: _read_source(name) for name in OLD_SOURCES.keys() | SUPPORT_SOURCES.keys()}
        result['source_files_read_at_runtime'] = True
        hashes = {name: _sha(value) for name, value in sources.items()}
        result['freshly_observed_sources'] = hashes
        fresh_solar = {name: hashes[name] for name in OLD_SOURCES}
        if type(observed) is not dict or observed != fresh_solar:
            raise ValueError('supplied_observed_hashes_differ_from_fresh_source_bytes')
        expected = {**OLD_SOURCES, **CHANGED_SOURCES, **SUPPORT_SOURCES}
        if hashes != expected:
            result['mismatched_source_names'] = sorted(name for name in expected if hashes.get(name) != expected[name])
            raise ValueError('unreviewed_solar_or_support_source_revision')
        projections = {name: project_compiler_source(name, sources[name]) for name in OLD_AST_SHA256}
        result['compiler_projections'] = projections
        if not all(p['verified'] for p in projections.values()):
            raise ValueError('original_compiler_AST_changed_outside_reviewed_None_additions')
        result['ground_core_preservation'] = ground.review()
        result['active_core_preservation'] = active.review()
        if (result['ground_core_preservation'].get('verified') is not True
                or result['active_core_preservation'].get('verified') is not True):
            raise ValueError('current_ground_or_active_whole_AST_preservation_failed')
        if type(configuration) is not Assessment:
            raise ValueError('configuration_must_be_a_validated_Assessment')
        if any(getattr(configuration, name) is not None for name in CONFIG_PORTS):
            raise ValueError('new_configuration_port_is_not_None')
        # Explicitly verify the typed None/serialization contract used in the
        # whole-AST specialization; empty containers remain different inputs.
        for model, names in ((Assessment, CONFIG_PORTS), (Zone, ('ground_source_packages',))):
            for name in names:
                field = model.model_fields[name]
                if (field.default is not None or field.exclude_if(None) is not True
                        or field.exclude_if({}) is not False or field.exclude_if([]) is not False):
                    raise ValueError('typed_None_default_or_serialization_contract_changed')
        raw = configuration.model_dump(mode='python')
        config = Assessment.model_validate(raw)
        if any(getattr(config, name) is not None for name in CONFIG_PORTS):
            raise ValueError('revalidated_configuration_port_is_not_None')
        configuration_sha = _sha(json.dumps(config.model_dump(mode='json'), ensure_ascii=False,
            sort_keys=True, separators=(',', ':'), allow_nan=False).encode())
        if compiled.get('configuration_sha256') != configuration_sha:
            raise ValueError('stale_compiled_configuration')
        actual = _typed_none_case(compiled['actual'], 'actual')
        if len(actual.zones) != 1 or set(config.zones) != {actual.zones[0].id}:
            raise ValueError('preserved_solar_scope_requires_one_physical_zone')
        context = {**compiled, 'actual': actual}
        plan = reference_plan(context, config)
        purposes = ['classification'] + (['requirement'] if plan['requirement_applicable'] else [])
        references = build_references(context, config,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],
            selection_policy=config.reference_selection_policy,
            boundary_contexts=config.reference_boundary_contexts)
        result['reviewed_roles'] = ['actual']
        for purpose in purposes:
            case = _typed_none_case(references[purpose]['case'], purpose)
            if [z.id for z in case.zones] != [z.id for z in actual.zones]:
                raise ValueError(purpose + ': reference_zone_identity_changed')
            result['reviewed_roles'].append(purpose)
        result['typed_None_ports_verified'] = True
        result['configuration_sha256'] = configuration_sha
        result['verified'] = True
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, StopIteration, SyntaxError, OSError) as error:
        result['reasons'].append(str(error))
    return result


def review_current(configuration, compiled, observed):
    """Qualify the current optical/irradiance ports, independently of the old AST proof."""
    from . import penb_solar_acceptance as legacy
    from .penb_assessment_models import Assessment
    from .penb_assessment_calc import reference_plan
    from .penb_reference_calculation import build_references

    result = dict(method='current-single-zone-solar-port-source-v1', verified=False, reasons=[],
        preservation_basis=CURRENT_BASIS, historical_kernel_preservation_claimed=False,
        compiled_source_semantics_certified=False, whole_room_solver_verified=False,
        detailed_C5b_accepted=False, whole_PENB_accepted=False, can_issue=False)
    try:
        if legacy.REVIEWED_SOURCES != OLD_SOURCES:
            raise ValueError('original_solar_source_pins_changed')
        hashes = {name: _sha(_read_source(name)) for name in CURRENT_SOURCES}
        result['freshly_observed_sources'] = hashes
        if type(observed) is not dict or observed != {name: hashes[name] for name in OLD_SOURCES}:
            raise ValueError('supplied_observed_hashes_differ_from_fresh_source_bytes')
        if hashes != CURRENT_SOURCES:
            result['mismatched_source_names'] = sorted(name for name, sha in CURRENT_SOURCES.items() if hashes[name] != sha)
            raise ValueError('unreviewed_current_solar_port_source_revision')
        if type(configuration) is not Assessment:
            raise ValueError('configuration_must_be_a_validated_Assessment')
        cfg = Assessment.model_validate(configuration.model_dump(mode='python'))
        if any(getattr(cfg, name) is not None for name in (*CONFIG_PORTS,
                'numerical_ground_domains_by_role','external_unconditioned_neighbours','surface_boundary_iteration')):
            raise ValueError('current_solar_optional_configuration_outside_scope')
        if cfg.solar_evidence is None or cfg.solar_evidence.method not in (
                'cz264_annex5_c5_simplified','iso52016_eq69_constant_direct_obstacle'):
            raise ValueError('current_solar_constant_coefficient_method_required')
        if cfg.element_shading or cfg.element_near_shading:
            raise ValueError('current_solar_detailed_or_duplicate_obstacle_outside_scope')
        configuration_sha = legacy._sha(cfg.model_dump(mode='json'))
        if compiled.get('configuration_sha256') != configuration_sha:
            raise ValueError('stale_compiled_configuration')
        actual = _typed_none_case(compiled['actual'], 'actual')
        if len(actual.zones) != 1 or set(cfg.zones) != {actual.zones[0].id}:
            raise ValueError('current_solar_scope_requires_one_physical_zone')
        plan = reference_plan(compiled, cfg)
        references = build_references(compiled, cfg,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
            boundary_contexts=cfg.reference_boundary_contexts)
        cases = {'actual': actual}
        for purpose, reference in references.items():
            if reference is not None:
                cases[purpose] = _typed_none_case(reference['case'], purpose)
        expected_roles = {'actual','classification'} | ({'requirement'} if plan['requirement_applicable'] else set())
        if set(cases) != expected_roles:
            raise ValueError('current_solar_applicable_role_inventory')
        for role, case in cases.items():
            if [z.id for z in case.zones] != [actual.zones[0].id] or case.partition_coupling!='uncoupled_iso52016':
                raise ValueError(role + ': current_solar_single_zone_identity')
            if (case.partitions or case.internal_masses or case.thermal_links or case.air_links or
                    case.external_unconditioned or case.directed_airflow is not None or
                    case.surface_boundary_iteration is not None):
                raise ValueError(role + ': current_solar_coupled_boundaries_outside_scope')
            zone = case.zones[0]
            if (zone.unconditioned or zone.cooling_capacity_w or any(
                    getattr(zone, port) is not None for port in (
                        'ground','ground_hourly_interface','pressure_infiltration','active_ground_airflow_seed',
                        'signed_room_system_heat','temperature_control','ventilation_supply_profile',
                        'passive_balanced_heat_recovery','ventilation_heat_recovery')) or
                    any(s.boundary not in ('outdoors','adiabatic') or s.thermal_shutter is not None for s in zone.surfaces)):
                raise ValueError(role + ': current_solar_selected_outdoor_ports_required')
        if hashes != {name: _sha(_read_source(name)) for name in CURRENT_SOURCES}:
            raise ValueError('current_solar_sources_changed_during_review')
        result.update(verified=True,configuration_sha256=configuration_sha,reviewed_roles=list(cases),
            typed_outdoor_ports_verified=True, independent_hourly_optical_checks_still_required=True)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OSError) as error:
        result['reasons'].append(str(error))
    return result
