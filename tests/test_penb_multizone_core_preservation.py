"""Live source-only B7 and strict stale-pin mutants; no PDE/vendor target."""
from copy import deepcopy

import pytest

from backend import epb_building,penb_workflow,penb_project_adapter
from backend import penb_assessment_calc,penb_reference_calculation
from backend import penb_multizone_acceptance as closed
from backend import penb_multizone_reporting
from backend import penb_multizone_core_preservation as overlay
from penb_floor_store_b7_sources import prepared_api_case


@pytest.fixture(scope='module')
def original(tmp_path_factory):
    patch=pytest.MonkeyPatch()
    # Keep calculate's inspected source intact: replacing that callable with
    # forbidden would invalidate the capacity assembly SOURCE observation.
    patch.setattr(epb_building,'splu',lambda *a,**k:pytest.fail('No PDE factorization in source-only B7 review.'))
    _,doc,_=prepared_api_case(tmp_path_factory.mktemp('B7-core-preservation'),patch)
    cfg=penb_workflow.configuration(doc);compiled=penb_project_adapter.compile_project(doc,cfg)
    plan=penb_assessment_calc.reference_plan(compiled,cfg)
    refs=penb_reference_calculation.build_references(compiled,cfg,
        requirement_regime=plan['requirement_regime'],requirement_applicable=plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    yield doc,cfg,compiled,refs
    patch.undo()


@pytest.fixture
def case(original):
    return deepcopy(original)


def evaluate(case):
    doc,cfg,compiled,refs=case
    return overlay.evaluate(cfg,compiled,refs,source_document=doc)


def test_real_B7_only_stale_kernel_reason_is_removed_without_relabelling_files_or_reference_decisions(case):
    doc,cfg,compiled,refs=case
    before=closed.evaluate(cfg,compiled,refs,source_document=doc)
    pins=deepcopy(closed.REVIEWED_CORE_SHA256)
    assert before['reasons']==['reviewed_numerical_core_changed']
    after=evaluate(case);proof=after['inactive_multizone_core_preservation']
    assert proof['verified'] and proof['removed_reason_ids']==['reviewed_numerical_core_changed']
    assert after['uncoupled_operator_mapping_verified']
    assert after['reference_contexts_verified'] and after['selected_czech_default_route_verified']
    assert penb_multizone_reporting.operator_verified(after)
    assert after['dependencies']['files']==before['dependencies']['files']
    assert not after['dependencies']['literal_reviewed_core_match']
    assert after['dependencies']['reviewed_core_match']
    assert after['dependencies']['files']==overlay.REVIEWED_CURRENT_CORE_SHA256
    assert after['dependencies']['reviewed_core_match_basis']=='exact_reviewed_current_partition_operator_and_capacity_operands'
    assert proof['current_partition_operator_review']['dispatch_verified']
    assert proof['current_partition_operator_review']['capacity_operands']['reviewed_operands_match']
    assert proof['whole_kernel_preservation'] is None
    for key in ['actual','references','reference_reasons','reference_capacity_contexts',
                'reference_capacity_convention_verified','national_method_selection_verified',
                'normative_zone_delineation_verified','full_thermal_solver_verified']:
        assert after[key]==before[key]
    assert closed.REVIEWED_CORE_SHA256==pins
    assert not after['full_thermal_solver_verified'] and not after['national_method_selection_verified']
    assert not after['can_issue'] and not proof['whole_PENB_accepted']
    assert proof['raw_leaf_observation_sha256']==closed.digest(before)


@pytest.mark.parametrize('damage',['leaf_source','capacity_source','kernel_source','other_dependency','loaded_dispatch'])
def test_unreviewed_source_or_single_other_dependency_never_waives_the_leaf_block(case,monkeypatch,tmp_path,damage):
    original=overlay._sources
    def changed():
        row=original()
        if damage=='leaf_source':row['leaf_sha256']='0'*64
        elif damage=='kernel_source':row['core_files']['epb_building.py']='0'*64
        elif damage=='other_dependency':row['core_files']['penb_zone_coupling.py']='0'*64
        return row
    monkeypatch.setattr(overlay,'_sources',changed)
    if damage=='capacity_source':
        changed_source=tmp_path/'capacity.py'
        changed_source.write_text('# Altered physical capacity observer.\n')
        monkeypatch.setattr(overlay.penb_multizone_capacity_acceptance,'__file__',str(changed_source))
    elif damage=='loaded_dispatch':
        monkeypatch.setattr(epb_building,'calculate',lambda *_:None)
    after=evaluate(case)
    assert not after['inactive_multizone_core_preservation']['verified']
    assert 'reviewed_numerical_core_changed' in after['reasons']
    assert not penb_multizone_reporting.operator_verified(after)


def test_failed_full_AST_chain_and_changed_closed_expected_pins_never_waive_block(case,monkeypatch):
    old_files={**overlay.ORIGINAL_LEAF_CORE_SHA256,'epb_building.py':overlay.CURRENT_KERNEL_SHA256}
    old_observation={**overlay._sources(),'core_files':old_files}
    monkeypatch.setattr(overlay,'_sources',lambda:old_observation)
    monkeypatch.setattr(closed,'dependency_observation',lambda:dict(files=old_files,reviewed_core_match=False))
    monkeypatch.setattr(overlay.kernel_preservation,'review',lambda:dict(verified=False))
    proof=evaluate(case)['inactive_multizone_core_preservation']
    assert not proof['verified'] and 'full_kernel_preservation_chain_unverified' in proof['reasons']
    monkeypatch.undo()
    monkeypatch.setattr(closed,'REVIEWED_CORE_SHA256',dict(closed.REVIEWED_CORE_SHA256,**{'penb_hourly.py':'0'*64}))
    assert not evaluate(case)['inactive_multizone_core_preservation']['verified']


@pytest.mark.parametrize('role',['actual','classification'])
@pytest.mark.parametrize('port',['active_ahu_supply','ground_source_packages','temperature_control'])
def test_even_empty_new_ports_on_actual_or_reference_are_not_the_None_branch(case,role,port):
    _,_,compiled,refs=case
    model=compiled['actual'] if role=='actual' else refs[role]['case']
    setattr(model.zones[0],port,[] if port=='ground_source_packages' else {})
    after=evaluate(case);proof=after['inactive_multizone_core_preservation']
    assert not proof['verified']
    assert any('new_optional_port_not_absent' in r for r in proof['reasons'])
    assert not penb_multizone_reporting.operator_verified(after)


def test_new_source_inventory_option_is_not_accepted_by_the_old_capacity_scope(case):
    case[1].internal_mass_inventories_by_role={}
    after=evaluate(case)
    assert not after['inactive_multizone_core_preservation']['verified']
    assert any('new_source_input_method_outside_preserved_scope' in r
        for r in after['inactive_multizone_core_preservation']['reasons'])


def test_other_leaf_source_and_reference_reasons_survive_exactly(case):
    doc,cfg,compiled,refs=case
    compiled['configuration_sha256']='0'*64
    refs['classification']['audit']['parameters']['purpose']='requirement'
    before=closed.evaluate(cfg,compiled,refs,source_document=doc)
    after=evaluate(case)
    assert after['reasons']==[r for r in before['reasons'] if r!='reviewed_numerical_core_changed']
    assert after['reference_reasons']==before['reference_reasons']
    assert after['reference_capacity_contexts']==before['reference_capacity_contexts']
    assert not after['uncoupled_operator_mapping_verified']
    assert after['status']=='method_or_context_missing'


def test_cached_approval_and_presentation_booleans_are_not_operands(case):
    before=evaluate(case)
    case[2].update(core_approved=True,multizone_operator_accepted=True,
        reviewed_core_match=True,reference_capacity_acceptance={'accepted':True})
    after=evaluate(case)
    assert after==before


def test_omitting_explicit_requirement_context_does_not_silently_inherit_classification(case):
    case[3].pop('requirement')
    after=evaluate(case)
    assert not after['inactive_multizone_core_preservation']['verified']
    assert 'current_two_reference_purposes_required' in after['inactive_multizone_core_preservation']['reasons']
    assert not penb_multizone_reporting.operator_verified(after)
