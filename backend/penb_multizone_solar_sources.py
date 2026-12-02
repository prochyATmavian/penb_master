"""STAGED source contract for the two-zone uncoupled C5 solar component.

The literal production-module pin is intentionally unreleased. Nothing in a
saved observation, caller digest, staging test, or witness JSON can open it.
The short Fraction witness is a reviewed numerical revision fact; its files
are never opened here and it does not accept annual weather or whole PENB.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

METHOD = 'reviewed-two-zone-C5-solar-source-contract-v1-draft'
SOLAR_MODULE = 'penb_multizone_solar_acceptance.py'
REVIEWED_SOLAR_MODULE_SHA256 = '9737a513f86ff18dc9cfcf99eba14a7ebefdb39dbf5fcd3b5a20409a7ecb1d0c'
REVIEWED_STORE_NONE_BRIDGE_SHA256 = '5a60671de7f8c743c687cddb9fa370e492ca7cdb848efff71aa76d2ab423eb3b'
REVIEWED_SHARED_ROOM_ADAPTER_SHA256 = 'cd1a2a77a81156716ebc4e5fd954925c81f3874d6e579f6b1668412c2e8bb899'
CONFIG_PORTS = ('internal_mass_inventories_by_role', 'ground_property_packages_by_role')
ZONE_PORTS = ('ground_source_packages', 'active_ahu_supply')
REVIEWED_SOURCES = {
    'epb_arithmetic.py': '5ad726059e36fbaf9f8db89e2c687d874c9a8dabd8951300e089641a9ef6400a',
    'epb_building.py': '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def',
    'epb_ground.py': 'ad24d80a8e2004b143ad01b9378b1dea7ace7ff0dba3ad8467bd49304315e6de',
    'epb_research.py': '2191b1c1235396a56bf314fe5609d3336db92a103306eaf0732603c693697f98',
    'geometry.py': 'c78833911348fc73824928abeb49df77d65333e1bc943980bba77dccf5f35b23',
    'models.py': '1895ab28ed700c6435f86e178d1fd9117042f2cc430d1c03386a1fd5c06fdf5f',
    'penb_active_ahu_models.py': 'd4c8f643b279456ae54ec491f6ae05d6bdf107297fffb37ad2cc8b70246b147a',
    'penb_active_core_preservation.py': '2b21d11bc844dec52f27b9cdada2f7b3b99ee97254e654a816a6dad58a412dd6',
    'penb_actual_ventilation_acceptance.py': '74b717b16d7173251ba744948834f637a69f04a2a44e41b637408b2008152128',
    'penb_air_properties.py': '18936628d7d93f20b9dd4cc649c06d7ef4bbc288929dec06aa8ad6294351a981',
    'penb_airflow.py': '7346b4a0ace2cd1072b9b8f1860ea873665e460e5c87c9f990bf4771ae676370',
    'penb_assessment_calc.py': '492cda973b0646766a4a3f74e613d99cf69ea6f79498a1aa0d9ee39334ce1f7f',
    'penb_assessment_models.py': '6c5acfa5fe992ed0c0364325f391f9dc62aaf592a96c8bd7ed1c91dc2eb15cbd',
    'penb_capacity.py': '1c58700c66aa88a5ba2d06d2ae72a38d63dc0aeb5a3eec9edd8e2e1a6b281d1e',
    'penb_capacity_acceptance.py': '8436e16fac590719476dbb0d0c900d4b2d3cedebb802fe04dffc08a4faa41fdf',
    'penb_climate.py': '75a86e8c5860b93aa03b41a759fb3355cc3bd843652c360b96b5c795e00377f5',
    'penb_czech.py': '4b431e61f1e4f5bc464e2f8cba39e8a311b2569b7412d5243a574296270ec4d0',
    'penb_declared_profiles.py': '442c6a9011eb3b77c98b76ae75aef9393773f9c80460648a870cd187fa02c52f',
    'penb_exchange.py': '8d125236903ac60500612269663226647c80e5107274755c69c183a4b0b5d8b9',
    'penb_glazing_inclination.py': '195cf02629a58971765f23c117bc0b0ce63987434968b5ca32816397db7e3813',
    'penb_ground_allocation.py': '6016517210b7646a8f1fc91c40c81ae74435b92111054bb49346eb0c1051a744',
    'penb_ground_basement.py': '59d6b33b5e9ec826f0144da971aaeede203f4365dd950ec55307c4f446c18005',
    'penb_ground_core_preservation.py': 'ed81c4b053d738d8841b1b52561c329b317f44e130c3477446ad4032094ea145',
    'penb_ground_hourly.py': '1514f8a6618c7c9961b053d29ed34ad2a60b82d0187f85a1b9dcb31a2963fd9f',
    'penb_ground_property_package.py': 'e6684f17b8664c903cf7219231b698d8fc43a75d0f26c5f380e7469016bbeea5',
    'penb_hourly.py': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961',
    'penb_internal_gains.py': '66fe94861b83e39df3daee8baed6b7976d3f0cb1cc53259f4f2fd9ec8327dd98',
    'penb_lighting.py': 'ee7165cd4b9192e5968e7ac9b5f13a09c29675f02681b1a9327f1fdce5ab34bb',
    'penb_multizone_acceptance.py': '9ec0cf4d6504e0b77e876cc1cd78c12ff6efa1a972cfd16f7a57f6094dd5094b',
    'penb_multizone_capacity_acceptance.py': '7310ebb75499deeac8e4e932677f126f1c89a869ab06a8308b6cb90db58845bc',
    'penb_multizone_core_preservation.py': '9cded3ab604a51bf89d38f804429447c2f555744c0755f7aae486a2bb4b17fc3',
    'penb_multizone_reporting.py': '0cf7dd61a6270608f3f78718ecee919b368e6c9a6646061b400845ead3d17acf',
    'penb_normative.py': '5f5fd390130d2b1b2fbf37e8b7c871145d8f076f252c62a4eccd9c7c9adfafa3',
    'penb_passive_heat_recovery.py': '7c3c186b8dc0dc486d3726b0f3d78056f079728d124d65ed9e93b904281a3b90',
    'penb_pressure_airflow.py': 'c0c36c8f48aefad6af60a03917c9da8c9a0d725e63e47150274b1c111da90df8',
    'penb_profiles.py': '6597abe86388550d7708bca05a62587abf802eba7d951f39f8e27934d346a67e',
    'penb_project_adapter.py': '8ea59b5a90677e06cc88916faf8b9671a7ff4aa9919db5635d0d72fc46faf5f2',
    'penb_recovery_binding.py': '6e31d466e36e3628b8fe4ea446ee79d7dc03c4c26ac792b12d39d9f7be01c80a',
    'penb_reference_area_binding.py': 'dfdabf0ef6e83e4d776117cbcf4feb3e6bf170de841e4b3d5fd1c3ab79a9c0f9',
    'penb_reference_area_multizone.py': 'bf6f567d195dc6849551a53bb6fc4a084d18be928cdf415343674c8053035afd',
    'penb_reference_calculation.py': 'df31c8480b968ab46c57016f87db46bd87f450ccb5f049ee1e8d13af6beb9502',
    'penb_reference_mass_inventory.py': 'b3f329eeea6577b6e853ede22e2bf07d0394a23997d9053d3c256995671e7e92',
    'penb_reference_values.py': '8128ce1734094a7dd4b4f5cd5e79758d1748cefa5a9c94d4661df962c2078eb3',
    'penb_reference_ventilation.py': '7f9277f606a6f68b8eb2958f38c82d2a689e7472266d83074d7faa3c5e03b7b6',
    'penb_shading.py': '3cc65ff7b94c56179d7c8073bb2d33f26437c31fa26682b7e4749bcd27fdbe84',
    'penb_solar.py': 'ce5484c10959285bcdec6d6c9501dcbc4d823dab19ef5855f743807df24fe78c',
    'penb_solar_acceptance.py': '9ab0ffdf1eb1fd7c3fe99f1a945b38fcb32862049da8e25f4aac8880d0be56b3',
    'penb_solar_core_preservation.py': 'a9cbab921c7705ee1059dcaf52c19479ea6709371813461f266d36c8419d2da8',
    'penb_solar_iso.py': 'e54f02b2a568a3de3dfcdf07ab8d9abeaec9fb372208d57765178277a3431ffa',
    'penb_solar_shading.py': 'd01ec5a156cc56dd05a3bd421e0180fd0fd665fd3b0cd61a9d4747d86b8d64d3',
    'penb_solar_weather.py': '14d21f8cf50809abf61ad459c4d287feff45bf3e79c226f8ac9c6c69573c71dd',
    'penb_supply_air.py': '3abfa2f227df147f88e676c55b432d96a20c30d5b78e4618b27b834e6b25de89',
    'penb_surface_assignments.py': 'f17e4d82e4172d08dbae9c2b7e6fd792d497f1f41d766a6cf19e9b0068c420b3',
    'penb_surface_iteration.py': '2b019cc62e2080c8f5456d1bb1053e7a5ba9fc317a365ee9bb4e50b7a45b366b',
    'penb_surface_lag.py': '8cd805a2001cf13f1698e932ed5872e068d004cd340f5bb4860e1da9590b178a',
    'penb_systems.py': '1747aaa390012ff136f077cc350a5541e80811a4d28ae3baa255594902f9c9fe',
    'penb_thermal_store15316.py': '7e3b12da8a4aead91565e42bfb4f18fbfaaa0e1a97d43fab7bbc97d8cd5dc58a',
    'penb_thermal_store_acceptance.py': '179bbadabaf6dc6064f4b54ac3c92b6e654227f65960fcafec17665c747907a9',
    'penb_thermal_store_project.py': '67540f8400faaea832ba75dd9ef92086665153ad28043bb65bb6f8638fcc1356',
    'penb_unconditioned.py': '200d4f29c8f6db4a977e018912875f0ae86d9cfb2f00336d64c0f9c6448b7077',
    'penb_useful_area_binding.py': '4afc44115f6a643b0fcc213f083e97666a9a5094c4f7df4552c39b6cdc9f65ba',
    'penb_ventilation_fans.py': '2cf10b78ab8b38d62140ce895d4e3ce711181124670bea308d34b50733a998b9',
    'penb_ventilation_standard.py': '1c3e28ea7d69b25beb94f34dcdb7fcdd36a01f8f34a222d3bcede9699e5b77cb',
    'penb_zone_coupling.py': 'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'penb_zone_delineation.py': 'ca87df2ed6413b47a806d0b21ccd3e6cec399b5c8638d8dcba18840c84a7c9f2',
    'source_data.py': 'd2265c8cae6934b63347a09a2e2c13ed5b4515f776819e0abc980b300ccd4885',
}
CLIMATE_RELATIVE_PATH = 'validation/penb/mpo-2022/ENB2023-klima_data-csv.csv'
REVIEWED_CLIMATE_SHA256 = '557e1f8bbb835252aab4d791f18b3d594facc6af33aa4fe4d697231248a06837'
NUMERICAL_REVIEW_FACTS = {
    'witness': 'independent_Fraction_eight_node_two_zone_two_step_v1',
    'reviewed_kernel_sha256': '9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def',
    'reviewed_zone_coupling_sha256': 'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'reviewed_hourly_sha256': '6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961',
    'reviewed_receipt_sha256': 'cc792e3bc0b7ea5af542dd74121c5bed4bcaaf48a8a8d92ecd049a0bbeda6765',
    'cases': 4, 'genuine_steps': 8, 'scalar_temperature_checks': 128,
    'expectations': 'Independent Fraction Gaussian elimination; all eight room nodes and exact energy balance; no production matrix helper used to form expectations.',
    'scope': 'Two genuine steps, authored constant boundary and solar port, no annual or MPO/weather acceptance.',
    'runtime_artifact_lookup': False,
}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _backend_folder():
    from . import epb_building
    return Path(epb_building.__file__).resolve().parent


def _read_source(name):
    return (_backend_folder() / name).read_bytes()


def _require_none(value, path):
    if value is not None:
        raise ValueError(path + ': strict_None_required_not_empty_or_false_like')


def _fresh_source_review(configuration):
    """Read bytes each call; there is no observed-hash or root argument."""
    sources = {name: _read_source(name) for name in REVIEWED_SOURCES}
    observed = {name: hashlib.sha256(raw).hexdigest() for name, raw in sources.items()}
    mismatches = sorted(name for name, expected in REVIEWED_SOURCES.items()
        if observed[name] != expected)
    store_None_bridge = None
    shared_source_composition = None
    if 'penb_thermal_store_project.py' in mismatches:
        if configuration.shared_heating_dhw_supply is None:
            store_None_bridge = dict(verified=False, reasons=['store_None_bridge_literal_pin_unreleased'])
            if re.fullmatch(r'[0-9a-f]{64}', REVIEWED_STORE_NONE_BRIDGE_SHA256) is not None:
                bridge_raw = _read_source('penb_multizone_solar_store_none_bridge.py')
                if hashlib.sha256(bridge_raw).hexdigest() == REVIEWED_STORE_NONE_BRIDGE_SHA256:
                    from . import penb_multizone_solar_store_none_bridge as store_None
                    store_None_bridge = store_None.review(configuration)
                    if (store_None_bridge.get('verified') is True and
                            store_None_bridge.get('observed_source_sha256') == observed['penb_thermal_store_project.py']):
                        mismatches.remove('penb_thermal_store_project.py')
                else:
                    store_None_bridge['reasons'] = ['store_None_bridge_literal_pin_mismatch']
        else:
            shared_source_composition = dict(verified=False, reasons=['shared_room_adapter_literal_pin_unreleased'])
            if re.fullmatch(r'[0-9a-f]{64}', REVIEWED_SHARED_ROOM_ADAPTER_SHA256) is not None:
                adapter_raw = _read_source('penb_multizone_solar_shared_room.py')
                if hashlib.sha256(adapter_raw).hexdigest() == REVIEWED_SHARED_ROOM_ADAPTER_SHA256:
                    from . import penb_multizone_solar_shared_room as shared_room
                    shared_source_composition = shared_room.review_sources(configuration)
                    if (shared_source_composition.get('verified') is True and
                            shared_source_composition.get('observed_project_source_sha256') == observed['penb_thermal_store_project.py']):
                        mismatches.remove('penb_thermal_store_project.py')
                else:
                    shared_source_composition['reasons'] = ['shared_room_adapter_literal_pin_mismatch']
    climate = (_backend_folder().parent / CLIMATE_RELATIVE_PATH).read_bytes()
    climate_sha = hashlib.sha256(climate).hexdigest()
    if climate_sha != REVIEWED_CLIMATE_SHA256:
        mismatches.append(CLIMATE_RELATIVE_PATH)
    return dict(verified=not mismatches, freshly_read_sources=observed,
        mismatched_sources=mismatches, climate_sha256=climate_sha, store_None_bridge=store_None_bridge, shared_source_composition=shared_source_composition), sources


def _new_module_pin():
    # Check the literal's format independently. Even a missing/new file whose
    # observed SHA is available cannot turn the placeholder into authority.
    reviewed = re.fullmatch(r'[0-9a-f]{64}', REVIEWED_SOLAR_MODULE_SHA256) is not None
    try:
        observed = hashlib.sha256(_read_source(SOLAR_MODULE)).hexdigest()
    except OSError:
        observed = None
    return dict(verified=reviewed and observed == REVIEWED_SOLAR_MODULE_SHA256,
        literal_review_pin_released=reviewed, expected=REVIEWED_SOLAR_MODULE_SHA256,
        observed=observed, source=SOLAR_MODULE)


def _serialization_contract():
    from .penb_assessment_models import Assessment
    from .epb_building import Zone
    rows = {}
    for model, names in ((Assessment, CONFIG_PORTS), (Zone, ZONE_PORTS)):
        for name in names:
            field = model.model_fields[name]
            ok = (field.default is None and callable(field.exclude_if)
                and field.exclude_if(None) is True and field.exclude_if({}) is False
                and field.exclude_if([]) is False)
            rows[model.__name__ + '.' + name] = ok
    if not all(rows.values()):
        raise ValueError('typed_None_default_or_serialization_contract_changed')
    return rows


def _typed_configuration(configuration):
    from .penb_assessment_models import Assessment
    if type(configuration) is not Assessment:
        raise ValueError('validated_Assessment_required')
    for name in CONFIG_PORTS:
        _require_none(getattr(configuration, name), 'configuration.' + name)
    raw = configuration.model_dump(mode='python')
    typed = Assessment.model_validate(raw)
    for name in CONFIG_PORTS:
        _require_none(getattr(typed, name), 'validated_configuration.' + name)
    return typed


def _typed_case(case, role):
    from .epb_building import Building
    if type(case) is not Building:
        raise ValueError(role + ': validated_Building_required')
    for zone in case.zones:
        for name in ZONE_PORTS:
            _require_none(getattr(zone, name), role + '.' + zone.id + '.' + name)
    # Passing a raw dictionary forces validation even for a model_copy or
    # model_construct instance. The exact input model fields remain intact.
    typed = Building.model_validate(case.model_dump(mode='python'))
    for zone in typed.zones:
        for name in ZONE_PORTS:
            _require_none(getattr(zone, name), 'validated_' + role + '.' + zone.id + '.' + name)
    return typed


def _input_review(context, *, source_document):
    from .models import Document
    from .penb_assessment_calc import reference_plan
    from . import penb_multizone_reporting as reporting
    if type(source_document) is not Document:
        raise ValueError('fresh_typed_source_document_required')
    cfg = _typed_configuration(context.configuration)
    serialization = _serialization_contract()
    compiled = context.compiled
    if compiled.get('configuration_sha256') != _digest(cfg.model_dump(mode='json')):
        raise ValueError('stale_compiled_configuration')
    actual = _typed_case(compiled['actual'], 'actual')
    ids = {z.id for z in actual.zones}
    if (len(actual.zones) != 2 or len(ids) != 2 or set(cfg.zones) != ids
            or cfg.zone_coupling != 'uncoupled_iso52016'
            or actual.partition_coupling != 'uncoupled_iso52016'):
        raise ValueError('exact_two_zone_uncoupled_context_required')
    if (cfg.solar_evidence is None or cfg.solar_evidence.method != 'cz264_annex5_c5_simplified'
            or cfg.element_shading):
        raise ValueError('source_selected_C5_no_extra_geometry_required')
    plan = reference_plan(compiled, cfg)
    references = context.references
    if type(references) is not dict or set(references) != {'classification', 'requirement'}:
        raise ValueError('one_global_reference_pair_inventory_required')
    expected_roles = {'actual'}
    purposes = ['classification'] + (['requirement'] if plan['requirement_applicable'] else [])
    if not plan['requirement_applicable'] and references['requirement'] is not None:
        raise ValueError('nonapplicable_requirement_must_be_None')
    reviewed_cases = {'actual': actual}
    for purpose in purposes:
        item = references[purpose]
        if type(item) is not dict or item.get('purpose') != purpose:
            raise ValueError('global_reference_purpose_mismatch:' + purpose)
        case = _typed_case(item['case'], purpose)
        key = 'reference' if purpose == 'classification' else 'reference_requirement'
        expected_roles.add(key)
        if (len(case.zones) != 2 or {z.id for z in case.zones} != ids
                or case.partition_coupling != 'uncoupled_iso52016'
                or item.get('thermal_input_sha256') != _digest(case.model_dump(mode='json'))):
            raise ValueError('global_reference_input_binding_mismatch:' + purpose)
        reviewed_cases[key] = case
    if type(context.cases) is not dict or set(context.cases) != expected_roles:
        raise ValueError('current_actual_and_applicable_reference_roles_required')
    for role, expected in reviewed_cases.items():
        current = _typed_case(context.cases[role], role)
        if _digest(current.model_dump(mode='json')) != _digest(expected.model_dump(mode='json')):
            raise ValueError('context_case_differs_from_global_pair:' + role)
    # Reuse the ONE full-project pair built in build_context. This call reads
    # current source bytes through the source-owned delineation/area proof.
    observation = reporting.observe(cfg, {**compiled, 'actual': actual},
        source_document=source_document, references=references)
    if (not reporting.operator_verified(observation)
            or not reporting.physical_capacity_verified(observation)
            or observation.get('selected_zone_delineation_criteria_verified') is not True):
        raise ValueError('fresh_source_owned_multizone_observation_not_verified')
    return dict(verified=True, serialization=serialization,
        configuration_sha256=_digest(cfg.model_dump(mode='json')),
        source_document_id=source_document.id, source_document_revision=source_document.revision,
        roles={r:_digest(c.model_dump(mode='json')) for r,c in reviewed_cases.items()},
        fresh_multizone_observation_sha256=_digest(observation),
        cached_context_observation_ignored=True, global_reference_rebuild_calls=0,
        per_zone_project_or_reference_slicing=False)


def review(context, *, source_document):
    """Fresh source-owned review; public acceptance stays closed while staged."""
    result = dict(method=METHOD, verified=False, reasons=[],
        independent_two_zone_numeric_witness_verified=False,
        numerical_review_facts=deepcopy(NUMERICAL_REVIEW_FACTS),
        source_files_read_at_runtime=False, caller_hashes_or_saved_PASS_consumed=False,
        whole_PENB_accepted=False, can_issue=False)
    try:
        fresh, sources = _fresh_source_review(context.configuration)
        result['source_files_read_at_runtime'] = True
        result['source_observation'] = fresh
        pin = _new_module_pin();result['production_solar_module_pin'] = pin
        if not pin['verified']:
            result['reasons'].append('production_solar_module_literal_pin_unreleased_or_mismatched')
        if not fresh['verified']:
            raise ValueError('reviewed_dependency_or_climate_bytes_changed')
        from . import penb_solar_core_preservation as projection
        from . import penb_active_core_preservation as active
        from . import penb_ground_core_preservation as ground
        # Only the exact whole-AST projection function is reused. Its one-zone
        # review() entrypoint is not applicable and is never invoked here.
        projected = {name:projection.project_compiler_source(name, sources[name])
            for name in ('penb_project_adapter.py','penb_reference_calculation.py')}
        result['compiler_projections'] = projected
        if not all(row.get('verified') is True for row in projected.values()):
            raise ValueError('reviewed_None_whole_AST_compiler_projection_failed')
        result['active_core_review'] = active.review()
        result['ground_core_review'] = ground.review()
        if (result['active_core_review'].get('verified') is not True
                or result['ground_core_review'].get('verified') is not True):
            raise ValueError('reviewed_active_and_ground_kernel_preservation_failed')
        result['input_review'] = _input_review(context, source_document=source_document)
        final, _ = _fresh_source_review(context.configuration)
        if final != fresh or _new_module_pin() != pin:
            raise ValueError('source_bytes_changed_during_review')
        revision = NUMERICAL_REVIEW_FACTS
        bound = all(fresh['freshly_read_sources'][name] == revision[key] for name,key in (
            ('epb_building.py','reviewed_kernel_sha256'),
            ('penb_zone_coupling.py','reviewed_zone_coupling_sha256'),
            ('penb_hourly.py','reviewed_hourly_sha256')))
        result['independent_two_zone_numeric_witness_verified'] = bound
        if not bound:
            raise ValueError('reviewed_short_numerical_witness_revision_changed')
        result['verified'] = pin['verified'] and not result['reasons']
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,StopIteration,SyntaxError) as error:
        result['reasons'].append(str(error))
    return result
