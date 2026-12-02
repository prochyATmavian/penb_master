"""Fixed denominator, source files and separation of implementation/validation."""
from copy import deepcopy
import json
import pytest
from backend import penb_functional_inventory as i


def manifest():
    return json.loads(i.PATH.read_text())


def test_inventory_preserves_all_areas_and_real_source_files_without_promoting_acceptance():
    result=i.inspect()
    assert result['retained_area_count']==23
    assert result['leaf_function_count']>=49
    assert result['remaining_functions'] and result['source_file_sha256']
    assert not result['implementation_complete'] and not result['can_begin_full_flow_test_campaign']
    assert not result['independent_normative_validation_complete'] and not result['whole_PENB_accepted']
    assert result['percentage_not_inferred_from_headings']
    references = [url for row in result['leaves'] for url in row['external_references']]
    assert references and all(url.startswith('https://') for url in references)
    assert set(references).isdisjoint(result['source_file_sha256'])
    for metadata in ('accepted_special_envelope_scope', 'vacancy_handoff_status'):
        declared_scope = next(row for row in manifest()['leaves'] if metadata in row)
        parsed_scope = next(row for row in result['leaves'] if row['id'] == declared_scope['id'])
        assert parsed_scope[metadata] == declared_scope[metadata]


@pytest.mark.parametrize('change',[
    lambda m:m['retained_areas'].pop(),
    lambda m:m['leaves'].append(deepcopy(m['leaves'][0])),
    lambda m:m['leaves'][0].update(area='renamed-smaller-scope'),
    lambda m:m['leaves'][0].update(implementation_location=['backend/no-such-method.py']),
    lambda m:m['leaves'][0].update(implementation_location=['/etc/passwd']),
    lambda m:next(x for x in m['leaves'] if not x['implementation_complete']).update(implementation_complete=True),
])
def test_missing_evidence_or_changed_denominator_cannot_claim_completion(change):
    raw=manifest();change(raw)
    with pytest.raises(ValueError):i.inspect(raw)


def test_a_single_top_level_complete_flag_cannot_open_whole_building_test_phase():
    raw=manifest();raw.update(implementation_complete=True,scope_audit_complete=True)
    result=i.inspect(raw)
    assert not result['can_begin_full_flow_test_campaign'] and not result['can_issue']


def test_phase_B_does_not_require_its_own_normative_validation_to_have_finished():
    raw=manifest();raw.update(implementation_complete=True,scope_audit_complete=True)
    # Hypothetical future state isolates the dependency, not current actual
    # readiness: all real methods implemented, ISO source/acceptance review
    # still pending in the expressly designated next test phase.
    for leaf in raw['leaves']:
        if leaf['work_kind']!='independent_validation':
            leaf.update(implementation_complete=True,work_kind='none_for_declared_scope',remaining_work=[])
    result=i.inspect(raw)
    assert result['remaining_independent_validation']
    assert not result['remaining_implementation_functions']
    assert result['can_begin_full_flow_test_campaign']
    assert not result['independent_normative_validation_complete']
    assert not result['whole_PENB_accepted'] and not result['can_issue']


def test_real_missing_algorithms_and_source_interpretations_still_block_phase_B():
    result=i.inspect()
    expected=[r for r in result['remaining_functions'] if r['work_kind']!='independent_validation']
    assert result['remaining_implementation_functions']==expected
    assert expected and not result['can_begin_full_flow_test_campaign']


def test_explicitly_excluded_PCM_remains_visible_but_is_not_a_required_algorithm_gap():
    result=i.inspect()
    pcm,=result['optional_extensions']
    assert pcm['id']=='cooling_humidity.storage_PCM'
    assert not pcm['implementation_complete'] and not pcm['independent_validation_complete']
    assert pcm['remaining_work'] and pcm['scope_decision_evidence']
    assert result['required_leaf_function_count']==result['leaf_function_count']-1
    assert pcm['id'] not in {row['id'] for row in result['remaining_functions']}
    assert pcm['id'] not in {row['id'] for row in result['remaining_implementation_functions']}
    assert not result['can_issue']


@pytest.mark.parametrize('fault',['missing_decision','wrong_leaf','no_instruction'])
def test_optional_status_cannot_silently_hide_another_missing_method(fault,tmp_path,monkeypatch):
    raw=manifest();pcm=next(row for row in raw['leaves'] if row['id']=='cooling_humidity.storage_PCM')
    if fault=='missing_decision':pcm.pop('scope_decision_evidence')
    else:
        original=i._source_file
        decision=json.loads(original(pcm['scope_decision_evidence']).read_text())
        if fault=='wrong_leaf':decision['leaf_id']='ground.other_method'
        else:decision.pop('user_instruction')
        path=tmp_path/'decision.json';path.write_text(json.dumps(decision))
        monkeypatch.setattr(i,'_source_file',lambda relative:path if relative==pcm['scope_decision_evidence'] else original(relative))
    with pytest.raises(ValueError):i.inspect(raw)
