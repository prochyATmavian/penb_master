"""Staged whole-project binding of the independently reviewed D thermal proof.

One current Document/configuration compilation and one global reference pair.
No source case, reference, or assessment is split into smaller projects.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Literal

from backend import epb_building,penb_multizone_solar_acceptance as solar
from backend import penb_declared_profiles,penb_project_adapter,penb_workflow,source_data,store
from backend import penb_multizone_acceptance,penb_reference_calculation,penb_zone_delineation
from backend import penb_multizone_solar_current_room
from backend import penb_pv_accounting,penb_shared_floor_store,penb_thermal_store_acceptance,penb_thermal_store_project
from backend.penb_assessment_calc import reference_plan
from backend import penb_pipeline_measures as measures
from backend import penb_multizone_solar_sources as solar_sources
from backend import penb_multizone_solar_shared_room as shared_room
from backend import penb_multizone_solar_store_none_bridge as store_None
from backend.models import Model
from backend.models import Document
from backend.penb_assessment_models import Assessment
from . import penb_multizone_thermal_acceptance as thermal
from . import penb_multizone_thermal_equations as equations

METHOD='source_bound_two_zone_D_uncoupled_thermal_composition_applicable_references_v2'
SCOPE='whole_current_actual_and_applicable_global_references_D_thermal_recurrence'
PASS='verified_component_for_declared_scope'
ROLES=('actual','reference','reference_requirement')
FLAGS=('inputs_verified','block_structure_verified','independent_prediction_complete',
       'thermal_results_verified','selected_physical_solution_verified','verified')
SOURCE_PINS={
    'penb_multizone_thermal_acceptance.py':'2fb183556fee937361bd32334df6bdd12aedd0aff68fbd326eef1ee9eba601d3',
    'penb_multizone_thermal_equations.py':'8623714db590d835680f17fbc1d5f8380f78ee5eeee331e054223aaf5ff8a22f',
    'penb_multizone_solar_acceptance.py':'9737a513f86ff18dc9cfcf99eba14a7ebefdb39dbf5fcd3b5a20409a7ecb1d0c',
    'penb_multizone_solar_sources.py':'0f207a00fcfd4bfefe25e4b716d6a37add17ce8703f59bc8f32938f93e78f25a',
    'penb_multizone_solar_shared_room.py':'cd1a2a77a81156716ebc4e5fd954925c81f3874d6e579f6b1668412c2e8bb899',
    'penb_multizone_solar_store_none_bridge.py':'5a60671de7f8c743c687cddb9fa370e492ca7cdb848efff71aa76d2ab423eb3b',
    # Current source-intake revision adds group ownership and rejects inconsistent
    # OZE/timestep inputs. The current package parser has a larger domain, which
    # _registered_variant keeps outside this bounded thermal proof.
    'penb_workflow.py':'8c915ed512d246945a505d074e87e602bfe6a217b2a3111b420562f28fe777b8',
    'penb_pipeline_measures.py':'3a8ef8c0a92ccbf68728355b999656625b8d45a7e71712cb205f8164e71066ec',
    'source_data.py':'d2265c8cae6934b63347a09a2e2c13ed5b4515f776819e0abc980b300ccd4885',
    'penb_multizone_acceptance.py':'9ec0cf4d6504e0b77e876cc1cd78c12ff6efa1a972cfd16f7a57f6094dd5094b',
    'penb_zone_delineation.py':'ca87df2ed6413b47a806d0b21ccd3e6cec399b5c8638d8dcba18840c84a7c9f2',
    'penb_project_adapter.py':'8e2c47194fa3dda9ba81df5fd7ee7c0e293c011f5ab66863308dbc8045c2ddb8',
    'penb_declared_profiles.py':'8234bbd46affed739123fc92589463049be3245aae4e147a01ec21d07aaf7f2f',
    # The new reference path for mixed curtain-wall doors is outside this D proof.
    'penb_reference_calculation.py':'57455bde06a186130f2e9995f720e479130bd0815f947f18453457f15c4bc1b3',
    'penb_solar_acceptance.py':'be6eaba651fd5eed90b6ad04f052f23759547ea4171edfa577653e602891c453',
    'penb_climate.py':'d98a959ab9cae59b6a99393b27f4b46ff7fdd70a115506e3b964fd4e33ace03b',
    'penb_thermal_store_acceptance.py':'179bbadabaf6dc6064f4b54ac3c92b6e654227f65960fcafec17665c747907a9',
    'penb_shared_floor_store.py':'24262329d8ad4378ace43b8b2597dca6f674182477dfc70f7bb2abae4b0f161d',
    'penb_thermal_store_project.py':'5d74b3f843a5eec37c66e6910edec2e188fa337fdbe44b9d789c2e72fe6ae849',
    'penb_pv_accounting.py':'8436bcdaa4f811656cafeb72f35f6dc9864f83a4af6c852894ee6873060b7e98',
    'penb_multizone_solar_current_room.py':'b9858bb2c10f7bea5645e1315176936a2cf970fa1c6f663b911c7ee76adda8a2',
}
UPDATED_COMPONENT_IDS=('interzone','thermal','capacity')
C5_COMPONENT_IDS=('solar','reference_shading','solar_obstacle_operator_definition')

class VariantSourceContext(Model):
    package: measures.Package
    fact_id: str
    stage: Literal['whole_package','before_alternatives'] = 'whole_package'


def variant_target(package_id):
    return '/penb/measures_source_packages/'+package_id.replace('~','~0').replace('/','~1')



def need(condition,code,detail=None):
    equations.require(condition,code,detail)


def native(case):return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def normalize(value):
    if hasattr(value,'model_dump'):return value.model_dump(mode='json')
    if isinstance(value,dict):return {k:normalize(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [normalize(v) for v in value]
    if hasattr(value,'tolist'):return normalize(value.tolist())
    return value


def digest(value):
    return hashlib.sha256(json.dumps(normalize(value),ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _sources():
    modules={'penb_multizone_thermal_acceptance.py':thermal,
        'penb_multizone_thermal_equations.py':equations,'penb_multizone_solar_acceptance.py':solar,
        'penb_multizone_solar_sources.py':solar_sources,'penb_multizone_solar_shared_room.py':shared_room,
        'penb_multizone_solar_store_none_bridge.py':store_None,'penb_workflow.py':penb_workflow,
        'penb_pipeline_measures.py':measures,'source_data.py':source_data,
        'penb_multizone_acceptance.py':penb_multizone_acceptance,'penb_zone_delineation.py':penb_zone_delineation,
        'penb_project_adapter.py':penb_project_adapter,'penb_reference_calculation.py':penb_reference_calculation,
        'penb_declared_profiles.py':penb_declared_profiles,
        'penb_solar_acceptance.py':solar.scalar,'penb_climate.py':solar.penb_climate,
        'penb_thermal_store_acceptance.py':penb_thermal_store_acceptance,'penb_shared_floor_store.py':penb_shared_floor_store,
        'penb_thermal_store_project.py':penb_thermal_store_project,'penb_pv_accounting.py':penb_pv_accounting,
        'penb_multizone_solar_current_room.py':penb_multizone_solar_current_room}
    current={name:hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() for name,module in modules.items()}
    changed = [name for name, expected in SOURCE_PINS.items() if current.get(name) != expected]
    need(current==SOURCE_PINS,'unreviewed_outer_dependency_source',changed)
    return current


def _registered_package(document,variant_context):
    need(type(variant_context) in (VariantSourceContext,dict),'typed_variant_source_context_required')
    raw=variant_context.model_dump(mode='python') if type(variant_context) is VariantSourceContext else variant_context
    typed=VariantSourceContext.model_validate(raw)
    package=measures.Package.model_validate(typed.package.model_dump(mode='python'))
    review=source_data.assess(document)
    need(review.get('ready') is True,'variant_source_ledger_not_current')
    facts=[f for f in review['facts'] if f['id']==typed.fact_id]
    need(len(facts)==1,'registered_variant_fact_missing')
    fact=facts[0];target=variant_target(package.id)
    need(fact.get('status')=='documented' and fact.get('disposition')=='use' and
        fact.get('scope')=='whole_building' and fact.get('state')==source_data.model_state(document) and
        fact.get('transfer_status') in ('documented_used','documented_registered') and
        fact.get('targets')==[target], 'registered_global_package_fact_required')
    stored=source_data.pointer(document,target)
    need(stored==package.model_dump(mode='json') and fact.get('value')==stored,
        'registered_package_value_differs')
    assets=source_data.assets(document);pages={(r['asset_id'],r['page']):r for r in review['pages']}
    refs=fact.get('source_refs') or [];hashes=fact.get('source_hashes') or {}
    need(refs and set(hashes)=={r['asset_id'] for r in refs},'variant_fact_source_hash_inventory')
    for ref in refs:
        asset=assets.get(ref['asset_id']);page=pages.get((ref['asset_id'],ref['page']))
        need(asset is not None and page is not None,'variant_fact_source_page_missing')
        path=store.DATA/'evidence'/document.id/asset['id']/asset['filename']
        sha=hashlib.sha256(path.read_bytes()).hexdigest()
        need(sha==hashes[asset['id']]==asset['sha256']==page['sha256'], 'variant_fact_source_bytes_changed')
        saved=page.get('review') or {}
        need(page.get('status')=='extracted' and saved.get('sha256')==sha and
            typed.fact_id in saved.get('fact_ids',[]),'variant_fact_page_not_reviewed')
    need(package.source_basis.sha256 in set(hashes.values()),'package_basis_not_owned_by_registered_sources')
    return typed,package,fact,target,hashes


def effective_package(package,stage='whole_package'):
    need(stage in ('whole_package','before_alternatives'),'unknown_variant_stage')
    if stage=='whole_package':return measures.Package.model_validate(package.model_dump(mode='python'))
    need(package.included_alternative_ids,'before_alternatives_without_registered_alternatives')
    excluded={ident for ids in package.alternative_measure_ids.values() for ident in ids}
    retained=[c for c in package.changes if c.id not in excluded]
    need(retained,'before_alternatives_is_unchanged_baseline_no_variant_context')
    value=package.model_copy(update=dict(changes=retained,
        measures=[m for m in package.measures if m.id not in excluded],
        included_alternative_ids=[],alternative_measure_ids={},chp_designs={},solar_designs={}))
    return measures.Package.model_validate(value.model_dump(mode='python'))


def variant_context_for(source_document,package,*,stage='whole_package'):
    """Return JSON source context; no compile, reference or annual solve.

    The argument must equal the deterministic package for the requested stage.
    Context always retains the registered FULL package; no arbitrary subset is
    transported. An empty pre-alternative package is the unchanged baseline.
    """
    _sources()
    need(type(source_document) is Document and type(package) is measures.Package,
        'typed_variant_factory_inputs_required')
    document=Document.model_validate(source_document.model_dump(mode='python'))
    supplied=measures.Package.model_validate(package.model_dump(mode='python'))
    stored=source_data.pointer(document,variant_target(supplied.id))
    full=measures.Package.model_validate(stored)
    candidates=[f for f in (document.source_data or {}).get('facts',[]) if f.get('targets')==[variant_target(full.id)] and f.get('value')==stored]
    need(len(candidates)==1,'unique_registered_full_package_fact_required')
    context=VariantSourceContext(package=full,fact_id=candidates[0]['id'],stage=stage)
    _,full,_,_,_=_registered_package(document,context)
    effective=effective_package(full,context.stage)
    need(supplied.model_dump(mode='json')==effective.model_dump(mode='json'),
        'caller_package_is_not_exact_registered_effective_stage')
    return context.model_dump(mode='json')


def _registered_variant(document,base,configuration,variant_context):
    typed,full,fact,target,hashes=_registered_package(document,variant_context)
    package=effective_package(full,typed.stage)
    paths=[change.path.split('.') for change in package.changes]
    need(not package.chp_designs and not package.solar_designs and all(
        path[0]!='detailed_thermal_bridges' and (path[0]!='zones' or path[2]!='lighting_regions')
        for path in paths), 'variant_uses_unreviewed_thermal_proof_extension')
    applied=measures.apply(base,package)
    need(applied.model_dump(mode='json')==configuration.model_dump(mode='json'),
        'variant_cfg_differs_from_fresh_registered_apply')
    # Explicitly retain the source/global context used by every reference.
    invariant=('method','address','purpose','energy_reference_area_m2','residential_units',
        'zone_coupling','directed_airflow','solar_perez','solar_transposition',
        'reference_selection_policy','reference_boundary_contexts','reference_capacity_inputs',
        'reference_glazing_optics','reference_un20','document_data','requirement_route','requirement_reference_regime')
    for key in invariant:
        need(normalize(getattr(base,key))==normalize(getattr(applied,key)),
            'variant_changed_global_source_or_reference_context',key)
    need(set(base.zones)==set(applied.zones),'variant_zone_inventory_changed')
    return dict(fact_id=typed.fact_id,target=target,registered_package_sha256=digest(full),effective_package_sha256=digest(package),stage=typed.stage,
        registered_fact_sha256=digest({k:v for k,v in fact.items() if k not in ('actual_targets','transfer_status','transfer_label')}),
        source_hashes=hashes,base_configuration_sha256=digest(base),applied_configuration_sha256=digest(applied),
        fresh_registered_apply_verified=True,whole_source_document_retained=True)


def _source_configuration(document,configuration,variant_context=None):
    # Preserve the ordinary full source workflow, including its independent
    # whole-project reference-input preflight; do not suppress that audit.
    workflow=penb_workflow.report(document)
    raw=workflow.get('calculation',{}).get('configuration')
    need(type(raw) is dict,'source_document_configuration_missing')
    expected=Assessment.model_validate(raw)
    if expected.requirement_route is None:
        expected.requirement_route=configuration.requirement_route
    if variant_context is None:
        need(expected.model_dump(mode='json')==configuration.model_dump(mode='json'),
            'configuration_differs_from_complete_document_source')
        return dict(kind='exact_current_document_configuration',configuration_sha256=digest(expected))
    return dict(kind='registered_source_measures_package',
        **_registered_variant(document,expected,configuration,variant_context))


def _services_binding(supplied,fresh,system_cases):
    if digest(supplied)==digest(fresh):
        return dict(source_services_sha256=digest(fresh),computed_annotations_present=False)
    projected=deepcopy(supplied)
    need(type(projected) is dict and set(projected.get('zones',{}))==set(fresh['zones']),
        'source_service_operands_changed')
    for zid,row in projected['zones'].items():
        need(type(row.get('hourly_gain_sources_w')) is dict and
            set(row['hourly_gain_sources_w'])==set(fresh['zones'][zid]['hourly_gain_sources_w']),
            'source_service_operands_changed')
        row['hourly_gain_sources_w']['applied_system_recoveries']=deepcopy(fresh['zones'][zid]['hourly_gain_sources_w']['applied_system_recoveries'])
        if 'gain_sources_stage' in fresh['zones'][zid]:row['gain_sources_stage']=fresh['zones'][zid]['gain_sources_stage']
        else:row.pop('gain_sources_stage',None)
    need(digest(projected)==digest(fresh),'source_service_operands_changed')
    need(type(system_cases) is dict and type(system_cases.get('actual')) is dict,
        'computed_service_annotations_require_current_actual_result')
    actual=system_cases['actual'];recoveries=actual.get('applied_recoveries_kwh')
    need(type(recoveries) is dict and set(recoveries)==set(fresh['zones']),
        'computed_service_recovery_owner_inventory')
    expected=deepcopy(fresh)
    for zid,row in expected['zones'].items():
        need(set(row.get('hourly_gain_sources_w',{}))=={'people','equipment','lighting','applied_system_recoveries'},
            'source_service_gain_inventory')
        returned=solar.series(recoveries[zid],'service-annotation/'+zid)
        row['hourly_gain_sources_w']['applied_system_recoveries']=[v*1000 for v in returned]
        row['gain_sources_stage']='actually_applied_coupled_actual_input'
    need(digest(supplied)==digest(expected),'computed_service_annotation_or_source_mismatch')
    return dict(source_services_sha256=digest(fresh),provided_annotated_services_sha256=digest(supplied),
        computed_annotations_present=True,exact_computed_fields=['zones.*.hourly_gain_sources_w.applied_system_recoveries','zones.*.gain_sources_stage'],
        source_people_equipment_lighting_and_all_other_operands_preserved=True,
        final_actual_source_and_recovery_binding_still_required=True)


def _roles_for_plan(plan):
    need(type(plan) is dict and type(plan.get('requirement_applicable')) is bool,
        'explicit_current_reference_plan_required')
    if not plan['requirement_applicable']:
        need(plan.get('purpose')=='existing_sale_or_rent' and plan.get('evaluation')=='not_applicable' and
            plan.get('requirement_regime') is None,'explicit_existing_nonapplicable_reference_plan_required')
    return ROLES if plan['requirement_applicable'] else ROLES[:2]


def _current_roles(context):
    # Recompute legal applicability from this complete current typed context.
    # Missing result keys or caller flags never choose a smaller role set.
    plan=reference_plan(context.compiled,context.configuration)
    roles=_roles_for_plan(plan)
    references=context.references
    need(type(references) is dict and set(references)=={'classification','requirement'},
        'exact_global_reference_inventory_required')
    need(references['classification'] is not None,'global_classification_reference_required')
    if plan['requirement_applicable']:
        need(references['requirement'] is not None,'applicable_global_requirement_reference_required')
    else:
        need(references['requirement'] is None,'nonapplicable_global_requirement_must_be_None')
    need(type(context.cases) is dict and set(context.cases)==set(roles),
        'actual_and_exact_applicable_global_reference_roles_required')
    return roles,plan


def _fresh_compiled_context(configuration,compiled,source_document,system_cases,variant_context):
    need(type(configuration) is Assessment and type(source_document) is Document,'typed_document_configuration_required')
    need(not any(use.unoperated_existing_use is not None or
        (use.declared_profile is not None and use.declared_profile.individual_use is not None) or use.future_fitout is not None
        for use in configuration.zones.values()),'statutory_individual_use_outside_reviewed_thermal_scope')
    need(not any('mixed' in wall.door_part_kinds.values() for wall in (configuration.curtain_walls or {}).values()),
        'mixed_curtain_wall_doors_outside_reviewed_thermal_scope')
    need(not any(wall.net_glass_rectangles for wall in (configuration.curtain_walls or {}).values()),
        'curtain_wall_glass_aperture_outside_reviewed_thermal_scope')
    for port in ('internal_mass_inventories_by_role','ground_property_packages_by_role'):
        need(getattr(configuration,port) is None,'strict_None_configuration_extension',port)
    cfg=Assessment.model_validate(configuration.model_dump(mode='python'))
    document=Document.model_validate(source_document.model_dump(mode='python'))
    configuration_binding=_source_configuration(document,cfg,variant_context)
    need(type(compiled) is dict and compiled.get('pipeline_active_systems') is None,'inactive_whole_compiled_context_required')
    fresh=penb_project_adapter.compile_project(document,cfg)
    # Extra cached observations are ignored. Every actual source-derived key is
    # required to agree, including full services/envelope/source identities.
    service_binding=None
    for key,value in fresh.items():
        need(key in compiled,'compiled_source_key_missing',key)
        if key=='services':service_binding=_services_binding(compiled[key],value,system_cases)
        else:need(digest(compiled[key])==digest(value),'compiled_differs_from_fresh_whole_source',key)
    return cfg,document,fresh,configuration_binding,service_binding


def observe_current_thermal_inputs(configuration,compiled,*,source_document,system_cases=None,variant_context=None):
    """Recompute topology and hourly gain inputs without consuming the old C5 receipt."""
    before=_sources()
    cfg,document,fresh,configuration_binding,service_binding=_fresh_compiled_context(
        configuration,compiled,source_document,system_cases,variant_context)
    need(cfg.solar_evidence is not None and cfg.solar_evidence.method=='cz264_annex5_c5_simplified'
        and not cfg.element_shading and not cfg.element_near_shading
        and 0<=cfg.fixed_shading_factor<=.75
        and cfg.solar_evidence.fixed_shading_factor.value==cfg.fixed_shading_factor,
        'source_selected_C5_no_extra_geometry_required')
    plan=reference_plan(fresh,cfg)
    roles=_roles_for_plan(plan)
    no_other_return=(cfg.heating.recoverable_distribution_fraction==0 and cfg.hot_water.recoverable_loss_fraction==0
        and cfg.heating_supply is None and not cfg.heating_circuits
        and cfg.dedicated_dhw_supply is None and cfg.dhw_distribution is None
        and cfg.combined_stratified_store is None and cfg.stratified_dhw_store is None
        and compiled.get('pipeline_solar_thermal') is None)
    return_flow_absent=no_other_return and cfg.pv.thermal_preheater is None and cfg.shared_heating_dhw_supply is None
    signed_store=no_other_return and penb_shared_floor_store.selected(cfg)
    verify_results=system_cases is not None and (return_flow_absent or signed_store)
    if verify_results:
        need(type(system_cases) is dict and set(system_cases)==set(roles),'exact_current_result_role_set')
    references=penb_reference_calculation.build_references(fresh,cfg,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    actual=fresh['actual']
    cases={'actual':actual}
    topology={'actual':penb_multizone_acceptance.inspect_case(actual)}
    need(not penb_multizone_acceptance._compiler_binding(cfg,fresh,actual),
        'current_partition_construction_binding_failed')
    for purpose in ('classification','requirement'):
        reference=references[purpose]
        role=solar.ROLE[purpose]
        need((role in roles)==(reference is not None),'current_reference_applicability_mismatch',purpose)
        if reference is None:
            continue
        observation=penb_multizone_acceptance.reference_context_observation(actual,reference,purpose=purpose)
        need(observation['reference_context_verified'],'current_reference_topology_failed',observation['reasons'])
        cases[role]=reference['case']
        topology[role]=observation['operator']
    delineation=penb_zone_delineation.evaluate(cfg,fresh,source_document=document)
    need(delineation['data_binding_verified'] and delineation['selected_zoning_criteria_verified'],
        'current_source_zone_delineation_failed')
    for role,case in cases.items():
        observed=topology[role]
        need(observed.get('uncoupled_operator_mapping_verified') is True and
            observed.get('physical_partition_bookkeeping_verified') is True and
            observed.get('capacity_observation',{}).get('standard_class_scope') is True,
            'current_midplane_or_capacity_check_failed',role)
        need(all(zone.solar_convective_fraction==.1 for zone in case.zones),'current_solar_gain_split_outside_scope',role)
        thermal._typed(case)
    entries={(item['zone_id'],item['id']):item for item in fresh['envelope']}
    need(len(entries)==len(fresh['envelope']),'duplicate_surface_owner')
    for role,case in cases.items():
        need({(zone.id,surface.id) for zone in case.zones for surface in zone.surfaces}==set(entries),
            'current_solar_surface_ownership_mismatch',role)
    context=solar.Context(cfg,fresh,references,cases,entries,{zone.id for zone in actual.zones},topology,{})
    store_review=None
    if verify_results and signed_store:
        penb_shared_floor_store.validate_configuration(cfg)
        store_review=penb_thermal_store_acceptance.evaluate(cfg,fresh,system_cases=system_cases)
        need(store_review['status']==PASS and store_review['results_checked'] is True
            and store_review['room_feedback_verified'] is True and bool(store_review['accepted_scope_sha256'])
            and store_review['whole_PENB_accepted'] is False and store_review['can_issue'] is False,
            'current_signed_store_annual_proof_failed',store_review['reasons'])
        need(set(store_review['required_reference_purposes'])==
            {purpose for purpose,role in solar.ROLE.items() if role in roles},
            'current_signed_store_reference_scope_mismatch')
    climate,planes=solar.observe_climate(context)
    gain_ledgers={}
    solar_results={}
    physical_results={}
    for role in roles:
        ledger=solar.observe_zone_ports(context,role,climate,planes)
        gain_ledgers[role]=digest(ledger)
        if verify_results:
            row=system_cases[role]
            if role!='actual' or return_flow_absent:
                applied=row.get('applied_recoveries_kwh') if isinstance(row,dict) else None
                need(isinstance(applied,dict) and set(applied)==context.zone_ids and all(
                    all(value==0 for value in solar.series(values,role+'/'+zid))
                    for zid,values in applied.items()), 'nonzero_applied_room_recovery_outside_scope',role)
            if signed_store and role=='actual':
                binding=penb_multizone_solar_current_room.check_result(context,role,row,ledger)
            else:
                binding=solar.check_result(context,role,row,ledger)
            solar_results[role]=binding
    solar_review=None
    if verify_results:
        need(set(solar_results)==set(roles),'current_C5_result_roles_incomplete')
        solar_review=dict(method='CZ264_Annex5_C5a_simplified_aggregate',
            legal_source='264/2020 Sb., příloha č. 5 C.5 písm. a), příloha č. 1 tabulka 1',
            blind_source='ČSN EN ISO 52016-1:2019, G.2.2.1.2 a tabulka B.24',
            blind_irradiance_basis='incident_on_opening_after_fixed_before_active',
            source_document_sha256=native(document),configuration_sha256=digest(cfg),
            fixed_shading_factor=cfg.fixed_shading_factor,applicable_result_roles=list(roles),
            solar_input_ledgers_sha256=gain_ledgers,result_ledgers=solar_results,
            result_ledgers_checked=True,detailed_C5b_operator_accepted=False)
        solar_review['accepted_scope_sha256']=digest(dict(review=solar_review,source_pins=before))
        for role in roles:
            row=system_cases[role]
            binding=solar_results[role]
            result_case=solar.scalar._building(row['physical_input'])
            proof=thermal.evaluate_building(result_case,row['thermal'])
            need(binding['physical_input_sha256']==native(result_case)==proof.get('input_sha256'),
                'current_final_gain_input_identity',role)
            need(all(proof.get(flag) is True for flag in FLAGS),'fresh_physical_solution_comparison_failed',
                dict(role=role,reason=proof.get('reason')))
            physical_results[role]=dict(proof,result_gain_binding_sha256=digest(binding))
    need(_sources()==before,'sources_changed_during_outer_evaluation')
    return dict(configuration_binding=configuration_binding,services_binding=service_binding,
        source_document_sha256=native(document),applicable_roles=list(roles),reference_plan=normalize(plan),
        topology_by_role={role:digest(value) for role,value in topology.items()},
        native_case_sha256={role:native(case) for role,case in cases.items()},
        source_zone_delineation_sha256=digest(delineation),hourly_solar_input_ledger_sha256=gain_ledgers,
        independent_topology_and_solar_input_checks_passed=True,
        historic_C5_acceptance_used=False,zero_room_recovery_scope=return_flow_absent,
        signed_store_scope=signed_store,signed_store_annual_proof_sha256=digest(store_review) if store_review is not None else None,
        current_C5a_result_review=solar_review,
        physical_results_by_role=physical_results,thermal_results_verified=bool(physical_results),
        verified=bool(physical_results),can_issue=False)


def prepare_context(configuration,compiled,*,source_document,system_cases=None,variant_context=None):
    cfg,document,fresh,configuration_binding,service_binding=_fresh_compiled_context(
        configuration,compiled,source_document,system_cases,variant_context)
    context=solar.build_context(cfg,fresh,source_document=document)
    roles,plan=_current_roles(context)
    source=solar.review_current_sources(context,source_document=document)
    need(source.get('verified') is True,'current_global_source_contract_failed',source.get('reason'))
    for role,case in context.cases.items():
        need(type(case) is epb_building.Building,'typed_global_case_required',role)
        equations.validate_domain(case.model_dump(mode='json'))
    identity=dict(source_document_sha256=native(document),source_document_id=document.id,
        source_document_revision=document.revision,configuration_sha256=digest(cfg),
        fresh_compiled_source_sha256=digest(fresh),global_reference_geometry=context.global_reference_geometry,
        reference_plan=normalize(plan),applicable_result_roles=list(roles),
        global_case_native_sha256={role:native(case) for role,case in context.cases.items()},
        primary_global_construction=1,independently_revalidated_global_pairs=1,global_reference_preparations=2,
        global_reference_audits=['whole_document_workflow_preflight','whole_selected_C5_reference_pair'],
        configuration_binding=configuration_binding,services_binding=service_binding,
        per_zone_project_or_reference_slicing=False)
    return context,document,identity,source


def _evaluate_with_capability(configuration,compiled,system_cases,*,source_document,capability,variant_context=None):
    """Private test seam; public evaluate always supplies the pinned real module."""
    result=dict(method=METHOD,scope=SCOPE,status='input_context_missing',reasons=[],
        inputs_verified=False,source_binding_verified=False,independent_prediction_complete=False,
        thermal_results_verified=False,selected_physical_solution_verified=False,verified=False,
        observations_by_role={},accepted_scope_sha256=None,updated_component_ids=[],
        phase='results' if system_cases is not None else 'inputs_only',
        upstream_system_physics_accepted=False,whole_PENB_accepted=False,can_issue=False)
    try:
        before=_sources()
        context,document,identity,source=prepare_context(configuration,compiled,source_document=source_document,system_cases=system_cases,variant_context=variant_context)
        roles=_roles_for_plan(identity['reference_plan'])
        need(identity['applicable_result_roles']==list(roles),'fresh_role_inventory_differs_from_current_plan')
        result.update(inputs_verified=True,source_binding_verified=True,source_context=identity,current_source_contract=source)
        if system_cases is not None:
            need(type(system_cases) is dict and set(system_cases)==set(roles),'exact_current_result_role_set')
            climate,planes=solar.observe_climate(context)
        for role in roles:
            if system_cases is None:
                case=context.cases[role];outputs=None
            else:
                row=system_cases[role]
                ledger=solar.observe_zone_ports(context,role,climate,planes)
                binding=solar.check_result(context,role,row,ledger)
                case=solar.scalar._building(row['physical_input']);outputs=row['thermal']
                need(binding['physical_input_sha256']==native(case),'current_final_gain_input_identity',role)
            proof=capability.evaluate_building(case,outputs)
            need(type(proof) is dict and proof.get('input_sha256')==native(case),'fresh_thermal_proof_identity',role)
            first=('inputs_verified','block_structure_verified','independent_prediction_complete')
            need(all(proof.get(flag) is True for flag in first),'fresh_thermal_input_math_failed',dict(role=role,reason=proof.get('reason')))
            result['observations_by_role'][role]=proof
            if system_cases is not None:
                need(all(proof.get(flag) is True for flag in FLAGS),'fresh_physical_solution_comparison_failed',dict(role=role,reason=proof.get('reason')))
        need(_sources()==before,'sources_changed_during_outer_evaluation')
        result['independent_prediction_complete']=True
        if system_cases is not None:
            result.update(status=PASS,thermal_results_verified=True,selected_physical_solution_verified=True,verified=True,
                accepted_scope_sha256=digest(dict(method=METHOD,source_context=identity,roles=result['observations_by_role'],source_pins=before)),
                reason=('fresh_whole_actual_and_both_global_references_verified' if identity['reference_plan']['requirement_applicable']
                    else 'fresh_whole_actual_and_global_classification_verified_requirement_not_applicable'))
        else:
            result.update(status='method_evidence_missing',reason='fresh_inputs_verified_current_8760_results_required')
        return result
    except (equations.Rejected,solar.Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,OSError) as exc:
        result['reasons'].append(dict(code=getattr(exc,'code','invalid_current_outer_context'),detail=str(exc)))
        result['reason']=getattr(exc,'code','invalid_current_outer_context')
        if result['reason'] in ('current_uncoupled_partition_proof','current_global_source_contract_failed'):
            try:
                result['current_thermal_input_observation']=observe_current_thermal_inputs(configuration,compiled,
                    source_document=source_document,system_cases=system_cases,variant_context=variant_context)
                fresh=result['current_thermal_input_observation']
                if fresh['thermal_results_verified']:
                    observations=fresh['physical_results_by_role']
                    identity=dict(reference_plan=fresh['reference_plan'],applicable_result_roles=fresh['applicable_roles'],
                        global_case_native_sha256=fresh['native_case_sha256'],source_document_sha256=fresh['source_document_sha256'])
                    result.update(status=PASS,reason=('fresh_current_D_thermal_results_verified_with_signed_store'
                        if fresh['signed_store_scope'] else 'fresh_current_D_thermal_results_verified_without_recovery'),
                        inputs_verified=True,source_binding_verified=True,independent_prediction_complete=True,
                        thermal_results_verified=True,selected_physical_solution_verified=True,verified=True,
                        observations_by_role=observations,source_context=identity,accepted_scope_sha256=digest(fresh),
                        historic_C5_rejection=result['reasons'],reasons=[])
            except (equations.Rejected,solar.Rejected,ValueError,TypeError,KeyError,AttributeError,IndexError,OSError) as stage_error:
                result['current_thermal_input_observation']=dict(verified=False,can_issue=False,
                    reason=getattr(stage_error,'code','invalid_current_outer_context'),detail=str(stage_error))
        return result


def evaluate(configuration,compiled,system_cases=None,*,source_document=None,variant_context=None):
    return _evaluate_with_capability(configuration,compiled,system_cases,
        source_document=source_document,capability=thermal,variant_context=variant_context)


def overlay(report,review):
    """Change only three declared rows after fresh complete all-role proof.

    The legacy source dispatcher supplies this result directly from evaluate;
    neither the caller nor saved compiled observations supply an approval.
    """
    result=deepcopy(report)
    result['multizone_thermal_runtime']=deepcopy(review)
    solar_review=(review.get('current_thermal_input_observation') or {}).get('current_C5a_result_review')
    if solar_review and solar_review.get('result_ledgers_checked') is True and solar_review.get('accepted_scope_sha256'):
        result['current_C5a_acceptance']=deepcopy(solar_review)
        result['solar_acceptance']=dict(status=PASS,scope=solar_review['method'],
            selected_obstacle_operator='cz264_C5_aggregate_total_irradiance',
            observations_by_role=deepcopy(solar_review['result_ledgers']),heat_results_checked=True,
            source_contract_verified=True,legal_operator_choice_fully_verified=True,
            accepted_scope_sha256=solar_review['accepted_scope_sha256'],
            detailed_C5b_operator_accepted=False,can_issue=False,reasons=[])
        changed=[]
        for row in result['components']:
            if row['id'] not in C5_COMPONENT_IDS:
                continue
            obstacle=row['id']=='solar_obstacle_operator_definition'
            row.update(applicability='absent' if obstacle else 'present',
                status='not_applicable' if obstacle else PASS,
                scope=solar_review['method'],
                reason=('Je zvolen souhrnný postup C.5(a). Podrobný operátor C.5(b) se pro tento případ nepoužije.'
                    if obstacle else 'Hodinové ozáření, optika, pevné stínění a řízení referenčních clon byly přepočteny pro všechny použité budovy.'),
                evidence=[solar_review['legal_source'],solar_review['blind_source'],
                    solar_review['accepted_scope_sha256']])
            changed.append(row['id'])
        result['current_C5a_acceptance']['updated_component_ids']=changed
    ready=all(review.get(flag) is True for flag in ('inputs_verified','source_binding_verified',
        'independent_prediction_complete','thermal_results_verified','selected_physical_solution_verified','verified'))
    ready=ready and review.get('status')==PASS and bool(review.get('accepted_scope_sha256'))
    if not ready:return result
    identity=review.get('source_context') or {}
    roles=_roles_for_plan(identity.get('reference_plan'))
    need(identity.get('applicable_result_roles')==list(roles) and
        set(identity.get('global_case_native_sha256',{}))==set(roles),'fresh_complete_applicable_role_identity_required')
    observations=review.get('observations_by_role',{})
    need(set(observations)==set(roles) and all(all(observations[role].get(flag) is True for flag in FLAGS) for role in roles),
        'complete_all_role_fresh_math_flags_required')
    before={row['id']:deepcopy(row) for row in result['components']}
    need(len(before)==len(result['components']) and set(UPDATED_COMPONENT_IDS)<=set(before),'legacy_component_inventory_changed')
    role_description=('skutečnost a obě globální reference' if identity['reference_plan']['requirement_applicable']
        else 'skutečnost a globální klasifikační reference; požadavková reference se podle aktuálního plánu nepoužije')
    reasons={
        'interzone':'Zvolená nepropojená D větev má čerstvě ověřené vlastnictví obou adiabatických polovin fyzických příček a přesný blokový rozklad jednoho úplného operátoru.',
        'thermal':'Úplná '+role_description+' prošly nezávislou rekurencí 9504 kroků a porovnáním 8760 výstupů řízení, teplot a odvozených bilancí.',
        'capacity':'Původní D kapacitní vektor a fyzická kapacita obou polovin příček jsou zachovány; čerstvá rekurence ověřuje i jejich akumulaci a vnitřní radiační vazbu.'}
    for row in result['components']:
        if row['id'] in UPDATED_COMPONENT_IDS:
            row.update(status=PASS,scope=SCOPE+':'+row['id'],reason=reasons[row['id']],
                evidence=['Independent complete-case D equations; current native inputs and outputs for exactly: '+', '.join(roles)+'.',
                    'Fresh source/clock/owner/adiabatic storage/IEEE control comparison: '+review['accepted_scope_sha256']])
    after={row['id']:row for row in result['components']}
    changed=sorted(key for key in before if before[key]!=after.get(key))
    need(set(before)==set(after) and set(changed)==set(UPDATED_COMPONENT_IDS),'unexpected_outer_component_change')
    result['multizone_thermal_runtime']['updated_component_ids']=changed
    # Component acceptance is not whole-method or document issuance acceptance.
    result['calculation_methods_accepted']=False;result['can_issue']=False
    return result
