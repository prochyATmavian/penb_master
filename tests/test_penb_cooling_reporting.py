from copy import deepcopy

import pytest

from backend import penb_cooling_reporting as reporting


def accepted():
    return dict(phase='results', normative_cooling_method_accepted=True, results_checked=True,
        input_binding_verified=True, current_case_binding_verified=True, accepted_scope_sha256='c'*64)


def heating():
    leaf=dict(status='verified_component_for_declared_scope', reason='Independent H evidence.')
    return dict(actual=deepcopy(leaf), references={'classification':deepcopy(leaf)},
        other_used_branches=['cooling'],
        combined=dict(status='method_evidence_missing', reason='cooling'))


@pytest.mark.parametrize('missing', ['normative_cooling_method_accepted','results_checked',
    'input_binding_verified','current_case_binding_verified','accepted_scope_sha256'])
def test_incomplete_cooling_proof_cannot_change_the_existing_heating_decision(missing):
    proof=accepted();proof.pop(missing)
    source=heating();before=deepcopy(source)
    result,observation=reporting.compose(source,None,proof)
    assert result is source and result==before and observation is None


def test_preview_and_absent_service_preserve_existing_decisions_exactly():
    source=heating()
    proof=accepted();proof['phase']='inputs'
    for candidate in (None,proof):
        result,observation=reporting.compose(source,None,candidate)
        assert result is source and observation is None


def test_verified_cooling_covers_only_cooling_and_never_mutates_heating_evidence():
    source=heating();before=deepcopy(source)
    result,observation=reporting.compose(source,None,accepted())
    assert source==before
    assert result['actual']==source['actual'] and result['references']==source['references']
    assert result['other_used_branches']==[]
    assert result['combined']['status']=='verified_component_for_declared_scope'
    assert observation['combined_verified'] and not observation['cooling_room_need_verified']
    assert not observation['heating_and_DHW_math_changed'] and not observation['can_issue']


@pytest.mark.parametrize('uncovered',['ventilation','pv','storage','dhw','unrecognised_future_service'])
def test_other_used_services_are_not_silently_accepted(uncovered):
    source=heating();source['other_used_branches'].append(uncovered)
    result,observation=reporting.compose(source,None,accepted())
    assert result['other_used_branches']==[uncovered]
    assert not observation['combined_verified']


def test_failed_heating_leaf_cannot_be_promoted_by_a_valid_cooling_receipt():
    source=heating();source['references']['classification'].update(
        status='input_context_missing',reason='Missing own reference source.')
    result,observation=reporting.compose(source,None,accepted())
    assert result['combined']['status']=='method_evidence_missing'
    assert not observation['upstream_source_components_verified']
    assert 'Missing own reference source.' in result['combined']['reason']


def test_shared_H_TV_proof_is_separate_from_its_uncovered_service_list():
    source=heating()
    shared=dict(shared_H_TV_component={'status':'verified_component_for_declared_scope'},
        unsupported_used_components=['cooling needs separate proof','mechanical ventilation needs separate proof'])
    before=deepcopy(shared)
    result,observation=reporting.compose(source,shared,accepted())
    assert not observation['combined_verified']
    assert observation['remaining_used_components']==['mechanical ventilation needs separate proof']
    result,observation=reporting.compose(source,shared,accepted(),ventilation_verified=True)
    assert observation['combined_verified']
    assert shared==before and result['actual']==source['actual']


def test_unknown_shared_service_or_unverified_H_TV_is_not_cleared():
    source=heating()
    shared=dict(shared_H_TV_component={'status':'method_evidence_missing'},
        unsupported_used_components=['cooling needs separate proof','different equipment needs its own proof'])
    result,observation=reporting.compose(source,shared,accepted(),ventilation_verified=True,photovoltaic_verified=True)
    assert not observation['combined_verified']
    assert observation['remaining_used_components']==['different equipment needs its own proof']
    assert result['combined']['status']=='method_evidence_missing'
