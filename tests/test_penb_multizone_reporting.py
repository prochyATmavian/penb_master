"""Main evidence integration; no annual, native application or PDF campaign."""
from backend import penb_multizone_reporting as reporting
from backend import penb_verification_scope as scope
from backend import penb_assessment
from backend.penb_assessment_models import PreviewRequest
from backend.penb_project_adapter import compile_project
from test_penb_multizone_capacity_acceptance import compiled_two_zones
from test_penb_verification_scope import minimum
from test_penb_zone_delineation import make


def component(report, ident):
    return next(row for row in report['components'] if row['id'] == ident)


def test_current_source_operator_and_inventory_are_separate_from_actual_zone_delineation(compiled_two_zones):
    doc,cfg,compiled,_=compiled_two_zones()
    cfg.requirement_reference_regime='existing_or_changed'
    compiled=compile_project(doc,cfg)
    result=scope.report(cfg,compiled,source_document=doc)
    proof=result['multizone_acceptance']
    assert reporting.operator_verified(proof)
    assert reporting.physical_capacity_verified(proof)
    assert component(result,'multizone_operator')['status']=='verified_component_for_declared_scope'
    assert component(result,'capacity')['status']=='verified_component_for_declared_scope'
    assert component(result,'thermal')['status']=='method_evidence_missing'
    assert component(result,'multizone_method_selection')['status']=='verified_component_for_declared_scope'
    assert component(result,'multizone_delineation')['status']=='input_context_missing'
    for purpose in ['classification','requirement']:
        cap=proof['reference_capacity_contexts'][purpose]
        assert cap['useful_internal_area_source_verified']
        assert cap['reference_zone_areal_capacity_mapping_verified']
        assert cap['reference_internal_aggregate_component_verified']
        assert component(result,'reference_internal_aggregate_'+purpose)['status']=='verified_component_for_declared_scope'
    assert not result['calculation_methods_accepted'] and not result['can_issue']


def test_changed_source_geometry_is_observed_even_when_numerical_operator_stays_valid(compiled_two_zones):
    doc,cfg,compiled,_=compiled_two_zones()
    doc.rooms[0].polygon[1]=(4.1,0)
    result=scope.report(cfg,compiled,source_document=doc)
    assert reporting.operator_verified(result['multizone_acceptance'])
    contexts=result['multizone_acceptance']['reference_capacity_contexts']
    assert not any(row['useful_internal_area_source_verified'] for row in contexts.values())
    assert not any(row['reference_internal_aggregate_component_verified'] for row in contexts.values())
    assert not result['calculation_methods_accepted']


def test_no_current_source_document_cannot_inherit_saved_compiled_approval(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones()
    saved=reporting.observe(cfg,compiled,source_document=doc,references=refs)
    compiled['multizone_acceptance']=saved
    saved['national_method_selection_verified']=True
    saved['reference_capacity_convention_verified']=True
    current=reporting.observe(cfg,compiled)
    assert current['reference_capacity_contexts']=={}
    assert not current['national_method_selection_verified']
    assert not current['reference_capacity_convention_verified']
    assert 'live_source_document_capacity_context_not_supplied' in reporting.pending_details(current)


def test_mutated_actual_cannot_reuse_previously_verified_operator(compiled_two_zones):
    doc,cfg,compiled,refs=compiled_two_zones()
    assert reporting.operator_verified(reporting.observe(cfg,compiled,source_document=doc,references=refs))
    compiled['actual'].partitions[0].capacity_j_m2k+=1
    current=reporting.observe(cfg,compiled,source_document=doc,references=refs)
    assert not reporting.operator_verified(current)
    assert not reporting.physical_capacity_verified(current)


def test_current_reference_build_error_stays_missing_not_approved(compiled_two_zones,monkeypatch):
    _,cfg,compiled,_=compiled_two_zones()
    from backend import penb_reference_calculation
    def unavailable(*args,**kwargs):
        raise ValueError('missing current test source')
    monkeypatch.setattr(penb_reference_calculation,'build_references',unavailable)
    current=reporting.observe(cfg,compiled)
    assert current['status']=='input_context_missing'
    assert not reporting.operator_verified(current)
    assert not reporting.physical_capacity_verified(current)
    assert not current['can_issue']


def test_source_context_reaches_main_preview_without_running_thermal_year(compiled_two_zones):
    doc,cfg,_,_=compiled_two_zones()
    body=PreviewRequest(revision=doc.revision,configuration=cfg)
    result=penb_assessment.preview(doc,body)
    proof=result['multizone_acceptance']
    assert proof['reference_contexts_verified']
    assert all(row['useful_internal_area_source_verified']
        for row in proof['reference_capacity_contexts'].values())
    assert proof['reference_capacity_convention_verified']
    assert all(row['reference_internal_aggregate_component_verified']
        for row in result['reference_capacity_acceptance_by_purpose'].values())
    assert not result['can_issue']


def test_schema_states_component_boundary_and_has_no_approval_switch():
    contract=penb_assessment.schema()['multizone_verification']
    assert contract['supported_operator']=='uncoupled_iso52016'
    assert contract['source_bound_useful_area_required']
    assert not contract['public_approval_flag']
    assert not contract['full_thermal_solver_verified']
    assert not contract['can_issue']
    assert contract['zoning_input']['facts']['property']=='penb.zone_delineation'


def test_single_zone_does_not_acquire_unused_multi_zone_gap(compiled_two_zones):
    _,cfg,compiled,_=compiled_two_zones()
    compiled['actual'].zones=compiled['actual'].zones[:1]
    compiled['actual'].partitions=[]
    assert reporting.observe(cfg,compiled) is None


def test_multiple_disconnected_zones_do_not_acquire_an_unused_partition_gate(compiled_two_zones):
    _,cfg,compiled,_=compiled_two_zones()
    compiled['actual'].partitions=[]
    assert reporting.observe(cfg,compiled) is None
    report=scope.report(cfg,compiled)
    assert 'multizone_acceptance' not in report
    assert not any(row['id'].startswith('multizone_') for row in report['components'])


def test_applicable_gaps_identify_specific_used_method_without_reopening_services(compiled_two_zones):
    doc,cfg,compiled,_=compiled_two_zones()
    gaps=scope.applicable_gaps([('thermal','legacy generic reason')],cfg,compiled,source_document=doc)
    ids={key for key,_ in gaps}
    assert 'multizone_method_selection' not in ids
    assert 'multizone_delineation' in ids
    assert 'multizone_operator' not in ids
    assert 'thermal' in ids
    assert not any('heat_pump' in key or 'storage' in key for key in ids)


def test_legacy_positive_reference_receipt_cannot_replace_current_multizone_source(compiled_two_zones):
    _,cfg,compiled,_=compiled_two_zones()
    forged={role:dict(status='verified_component_for_declared_scope',scope='legacy-single-zone',
        reference_internal_aggregate_component_verified=True,accepted_scope_sha256='0'*64)
        for role in ['classification','requirement']}
    result=scope.report(cfg,compiled,reference_capacity_acceptance=forged)
    assert component(result,'reference_internal_aggregate_classification')['status']=='input_context_missing'
    assert not any(row['id']=='reference_internal_aggregate_requirement' for row in result['components'])
    assert not result['calculation_methods_accepted']


def test_existing_single_zone_capacity_observation_is_preserved_exactly(minimum):
    cfg,compiled=minimum
    from backend import penb_capacity_acceptance,penb_reference_calculation
    refs=penb_reference_calculation.build_references(compiled,cfg,requirement_regime='existing_or_changed')
    expected={purpose:penb_capacity_acceptance.evaluate(cfg,compiled,item)
        for purpose,item in refs.items() if item is not None}
    assert reporting.reference_capacity_observations(cfg,compiled,refs)==expected


def test_sourced_zone_facts_are_consumed_by_main_report(make):
    doc,cfg,compiled,_=make()
    result=scope.report(cfg,compiled,source_document=doc)
    assert reporting.operator_verified(result['multizone_acceptance'])
    assert result['multizone_acceptance']['selected_czech_default_route_verified']
    assert result['multizone_acceptance']['selected_zone_delineation_criteria_verified']
    assert component(result,'multizone_delineation')['status']=='verified_component_for_declared_scope'
    assert not result['calculation_methods_accepted'] and not result['can_issue']


def test_missing_delineation_is_a_concrete_building_input_gap(compiled_two_zones):
    doc,cfg,compiled,_=compiled_two_zones()
    from backend import penb_assessment_calc
    rows=penb_assessment_calc.verification_gaps(cfg,compiled,source_document=doc)
    gap=next(row for row in rows if row['id']=='multizone_delineation')
    assert gap['scope']=='building_input'
    assert 'informace o budově' in gap['dependency']
    assert gap['proposed_resolution'] and gap['acceptance_criteria']


def test_bad_input_delineation_cannot_invalidate_a_correct_numerical_operator(compiled_two_zones,monkeypatch):
    doc,cfg,compiled,refs=compiled_two_zones()
    from backend import penb_zone_delineation
    def unavailable(*args,**kwargs):
        raise ValueError('Explicit synthetic zoning input is missing.')
    monkeypatch.setattr(penb_zone_delineation,'evaluate',unavailable)
    observed=reporting.observe(cfg,compiled,source_document=doc,references=refs)
    assert reporting.operator_verified(observed)
    assert not observed['selected_zone_delineation_criteria_verified']
    assert observed['zone_delineation']['requests'][0]['code']=='zoning_source_context_failed'


def test_source_bound_actual_stair_inventory_reaches_main_preview(make):
    doc,cfg,compiled,_=make(stair=True)
    result=penb_assessment.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))
    zoning=result['multizone_acceptance']['zone_delineation']
    assert zoning['selected_zoning_criteria_verified']
    assert zoning['stairs'][0]['current_geometry_binding_verified']
    assert not result['can_issue']
