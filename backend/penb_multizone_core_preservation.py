"""Review the live partition operator without promoting the full kernel.

No equation, standard selection, input/source check or closed module/global
is changed. The complete existing evaluator runs first against live operands.
Only its literal old-kernel-pin reason can be superseded, using either the
historical whole-AST preservation chain or the reviewed live B.7 operands.
The current review covers the transform and its consumer, not the annual
thermal recurrence, and retains the actual source identities.
"""
from copy import deepcopy
import hashlib
import inspect
from pathlib import Path

from . import epb_building, penb_multizone_capacity_acceptance
from . import penb_multizone_acceptance as closed
from . import penb_active_core_preservation as kernel_preservation
from .epb_building import Building

METHOD='reviewed-inactive-optional-kernel-preserves-multizone-leaf-v1'
REVIEWED_LEAF_SHA256='9ec0cf4d6504e0b77e876cc1cd78c12ff6efa1a972cfd16f7a57f6094dd5094b'
REVIEWED_PRESERVATION_SHA256='2b21d11bc844dec52f27b9cdada2f7b3b99ee97254e654a816a6dad58a412dd6'
CURRENT_KERNEL_SHA256='9184317072eace243d49f5a182830db96e6ce07776c49a4d55c632f0b31f1def'
ORIGINAL_LEAF_CORE_SHA256={
    'epb_building.py':'be4d66a27b9dac5abf03e92d0e9f54a905c48423118af9740c5b0a2767d2b27a',
    'penb_zone_coupling.py':'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'penb_hourly.py':'6ec524d4ee9fe81eb1d9848cfac9c4d422430ff23dd7cb01576b59f084d64961'}
REVIEWED_CURRENT_CORE_SHA256={
    'epb_building.py':'f863f4f89ced78401b97f52f371ff1fe690b63c4d12f608ce1c66f8a82775db0',
    'penb_zone_coupling.py':'a70d60d4238c60841c5ec1804d9d04c08462b575993355a3bd772e31731abfea',
    'penb_hourly.py':'f3a29debe65e2d2b142ac3b6733f6d959281131a40b3925d77e76853a268d700'}
# The direct solver now calls this helper before preparing the partition cuts.
# The normal assessment passes no diagnostic cuts and takes its empty branch.
REVIEWED_BOUNDARY_INTERVENTION_SHA256='99508c357f81dba08a0b09c51a6a9eae7031c2f69f781ba9e754bb062efdd807'
REVIEWED_CAPACITY_SOURCE_SHA256='7310ebb75499deeac8e4e932677f126f1c89a869ab06a8308b6cb90db58845bc'
CURRENT_DISPATCH='    case,coupling_audit=penb_zone_coupling.prepare(case)\n    zones=case.zones;'
STALE_PIN_REASON='reviewed_numerical_core_changed'


def _sources():
    folder=Path(__file__).parent
    return dict(leaf_sha256=hashlib.sha256(Path(closed.__file__).read_bytes()).hexdigest(),
        preservation_sha256=hashlib.sha256(Path(kernel_preservation.__file__).read_bytes()).hexdigest(),
        core_files={name:hashlib.sha256((folder/name).read_bytes()).hexdigest()
            for name in ORIGINAL_LEAF_CORE_SHA256})


def _inactive_case_review(compiled,references,configuration):
    """A previous-kernel proof is inapplicable to any new forcing/package."""
    cases=[('actual',compiled.get('actual'))]
    if not isinstance(references,dict) or set(references)!=set(closed.PURPOSES):
        return dict(verified=False,reasons=['current_two_reference_purposes_required'],cases=[])
    for purpose,row in references.items():
        if purpose=='requirement' and row is None:
            continue
        cases.append((purpose,row.get('case') if isinstance(row,dict) else None))
    reasons=[];rows=[]
    for role,case in cases:
        if not isinstance(case,Building):
            reasons.append('typed_current_case_required:'+role)
            continue
        ports=['surface_boundary_iteration'] if case.surface_boundary_iteration is not None else []
        if case.operative_bridge_links is not None:
            ports.append('operative_bridge_links')
        for zone in case.zones:
            for key in ('active_ahu_supply','ground_source_packages','temperature_control',
                        'signed_room_system_heat','active_ground_airflow_seed'):
                if getattr(zone,key,None) is not None:
                    ports.append(zone.id+':'+key)
            ports.extend(zone.id+':'+surface.id+':thermal_shutter'
                         for surface in zone.surfaces if surface.thermal_shutter is not None)
        if ports:reasons.append('new_optional_port_not_absent:'+role)
        rows.append(dict(role=role,input_sha256=closed.digest(case.model_dump(mode='json')),
            zone_ids=[z.id for z in case.zones],nonempty_optional_port_paths=ports))
    for key in ('ground_property_packages_by_role','internal_mass_inventories_by_role'):
        if getattr(configuration,key,None) is not None:
            reasons.append('new_source_input_method_outside_preserved_scope:'+key)
    return dict(verified=not reasons,reasons=reasons,cases=rows)


def _current_operator_review():
    """Check the live transform, its dispatch and physical capacity operands."""
    capacity=penb_multizone_capacity_acceptance
    reasons=[];dispatch=False;operands={};boundary_sha256=None
    try:
        if hashlib.sha256(Path(capacity.__file__).read_bytes()).hexdigest()!=REVIEWED_CAPACITY_SOURCE_SHA256:
            reasons.append('unreviewed_current_capacity_observer_source')
        boundary_source=Path(epb_building.__file__).with_name('penb_boundary_intervention.py')
        boundary_sha256=hashlib.sha256(boundary_source.read_bytes()).hexdigest()
        dispatch=inspect.getsource(epb_building.calculate).count(CURRENT_DISPATCH)==1
        operands=capacity.dependency_observation()
    except (OSError,TypeError):
        reasons.append('current_partition_operands_source_unavailable')
    if not dispatch:
        reasons.append('current_partition_dispatch_not_verified')
    if not operands.get('reviewed_operands_match'):
        reasons.append('current_partition_capacity_operands_not_verified')
    if boundary_sha256!=REVIEWED_BOUNDARY_INTERVENTION_SHA256:
        reasons.append('unreviewed_current_boundary_intervention_source')
    return dict(verified=not reasons,reasons=reasons,dispatch_verified=dispatch,capacity_operands=operands,
        boundary_intervention_sha256=boundary_sha256)


def evaluate(configuration,compiled,references=None,*,source_document=None):
    """Fresh closed checks plus one independently proved dependency waiver.

    This function cannot accept a saved observation or a client approval flag.
    The existing multi-zone capacity/geometry/reference/source checks remain
    live; their reasons and all reference rows are retained without changes.
    """
    baseline=closed.evaluate(configuration,compiled,references,source_document=source_document)
    result=deepcopy(baseline)
    observed=_sources()
    inactive=_inactive_case_review(compiled,references,configuration)
    reasons=[]
    expected_current={**ORIGINAL_LEAF_CORE_SHA256,'epb_building.py':CURRENT_KERNEL_SHA256}
    current_operator=observed['core_files']==REVIEWED_CURRENT_CORE_SHA256
    proof=None if current_operator else kernel_preservation.review()
    operator=_current_operator_review() if current_operator else None
    if observed['leaf_sha256']!=REVIEWED_LEAF_SHA256:
        reasons.append('closed_multizone_leaf_source_changed')
    if current_operator:
        reasons.extend(operator['reasons'])
    elif observed['preservation_sha256']!=REVIEWED_PRESERVATION_SHA256 or not proof.get('verified'):
        reasons.append('full_kernel_preservation_chain_unverified')
    if closed.REVIEWED_CORE_SHA256!=ORIGINAL_LEAF_CORE_SHA256:
        reasons.append('closed_expected_dependency_inventory_changed')
    if not current_operator and observed['core_files']!=expected_current:
        reasons.append('unreviewed_current_kernel_or_other_dependency')
    dependencies=baseline.get('dependencies',{})
    if dependencies.get('files')!=observed['core_files'] or dependencies.get('reviewed_core_match') is not False:
        reasons.append('fresh_leaf_dependency_observation_differs')
    if not inactive['verified']:
        reasons.extend(inactive['reasons'])
    audit=dict(method=METHOD,verified=not reasons,reasons=reasons,
        raw_leaf_observation_sha256=closed.digest(baseline),raw_leaf_reasons=list(baseline.get('reasons',[])),
        source_files=observed,original_leaf_core_sha256=deepcopy(ORIGINAL_LEAF_CORE_SHA256),
        whole_kernel_preservation=proof,current_partition_operator_review=operator,inactive_new_ports=inactive,
        removed_reason_ids=[],changed_decision_paths=[],
        old_leaf_sources_pins_and_globals_modified=False,
        new_ground_active_or_inventory_physics_accepted=False,
        full_thermal_solver_accepted=False,whole_PENB_accepted=False,can_issue=False)
    result['inactive_multizone_core_preservation']=audit
    if reasons or STALE_PIN_REASON not in baseline.get('reasons',[]):
        return result
    result['reasons']=[reason for reason in baseline['reasons'] if reason!=STALE_PIN_REASON]
    # Keep the original literal comparison and actual source identities.
    result['dependencies']=dict(dependencies,literal_reviewed_core_match=False,
        reviewed_core_match=True,
        reviewed_core_match_basis=('exact_reviewed_current_partition_operator_and_capacity_operands'
            if current_operator else 'exact_verified_whole_kernel_preservation_fc_to_6df_to_be4'))
    result['uncoupled_operator_mapping_verified']=not result['reasons']
    result['status']=('verified_operator_for_declared_scope'
        if result['uncoupled_operator_mapping_verified'] and result['reference_contexts_verified']
        else 'method_or_context_missing')
    result['selected_czech_default_route_verified']=bool(result['uncoupled_operator_mapping_verified']
        and baseline['hour_clock_verified'] and getattr(configuration,'zone_coupling',None)==closed.METHOD)
    audit['removed_reason_ids']=[STALE_PIN_REASON]
    audit['changed_decision_paths']=['reasons','dependencies.reviewed_core_match',
        'uncoupled_operator_mapping_verified','status','selected_czech_default_route_verified']
    audit['remaining_leaf_reasons_preserved']=result['reasons']==[r for r in baseline['reasons'] if r!=STALE_PIN_REASON]
    audit['reference_rows_and_capacity_decisions_unchanged']=(
        result['references']==baseline['references'] and
        result['reference_capacity_contexts']==baseline['reference_capacity_contexts'] and
        result['reference_capacity_convention_verified']==baseline['reference_capacity_convention_verified'])
    return result
