"""Synthetic geometry contracts, not measured LLM extraction accuracy."""
import copy
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'integrations/plugins/rebuild-assistant/scripts/compare_drawing_proposals.py'
spec = importlib.util.spec_from_file_location('drawing_proposal_comparison', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def proposals():
    return [dict(agent_id=f'agent-{i}', run_id=f'run-{i}', scope_id='synthetic-floor',
                 source_sha256='a'*64, page=1, coordinate_system='pdf-points', gaps=[],
                 elements=[dict(id=f'window-{i}', kind='window',
                                points=[[0, 0], [10, 0], [10, 2], [0, 2]],
                                basis='source_geometry', source_path_ids=[5])]) for i in range(3)]


def test_three_agree_without_claiming_correctness_or_mutating_coordinates():
    p = proposals(); original = copy.deepcopy(p)
    result = module.compare(p, .1)
    assert result['agreed_groups'] == 1
    assert result['status'] == 'ready_for_source_review'
    assert not result['consensus_verified'] and not result['independence_verified']
    assert p == original


def test_missing_element_stays_in_union_instead_of_majority_acceptance():
    p = proposals(); p[2]['elements'] = []
    result = module.compare(p, .1)
    assert result['status'] == 'needs_review' and result['agreed_groups'] == 0
    assert len(result['groups'][0]['members']) == 2


def test_same_count_different_location_is_not_agreement():
    p = proposals(); p[2]['elements'][0]['points'] = [[20, 0], [30, 0], [30, 2], [20, 2]]
    result = module.compare(p, .1)
    assert result['status'] == 'needs_review' and len(result['groups']) == 2


def test_wrong_opening_orientation_and_kind_are_disputed():
    p = proposals(); p[2]['elements'][0]['points'] = [[0, 0], [2, 0], [2, 10], [0, 10]]
    assert module.compare(p, .1)['agreed_groups'] == 0
    p = proposals(); p[2]['elements'][0]['kind'] = 'door'
    assert module.compare(p, .1)['agreed_groups'] == 0


def test_matching_bounding_boxes_do_not_hide_different_wall_outlines():
    p = proposals()
    for q in p:
        q['elements'][0].update(kind='outline', points=[[0,0],[10,0],[10,10],[0,10]])
    p[2]['elements'][0]['points'] = [[0,0],[10,0],[10,4],[4,4],[4,10],[0,10]]
    assert module.compare(p, .1)['agreed_groups'] == 0


def test_cyclic_reordering_and_reversed_ring_are_equivalent():
    p = proposals(); p[1]['elements'][0]['points'] = [[10,2],[10,0],[0,0],[0,2]]
    assert module.compare(p, .1)['agreed_groups'] == 1


def test_transitive_tolerance_chain_is_not_unanimous_pairwise_agreement():
    p = proposals()
    for index, q in enumerate(p):
        q['elements'][0]['points'] = [[x+index*.08, y] for x, y in q['elements'][0]['points']]
    assert module.compare(p, .1)['agreed_groups'] == 0


def test_duplicate_ambiguous_element_does_not_silently_disappear():
    p = proposals(); duplicate = copy.deepcopy(p[0]['elements'][0]); duplicate['id'] = 'duplicate'
    p[0]['elements'].append(duplicate)
    assert module.compare(p, .1)['agreed_groups'] == 0


@pytest.mark.parametrize('key,value', [('source_sha256','b'*64), ('page',2), ('coordinate_system','pixels'), ('scope_id','other-floor')])
def test_different_sources_or_frames_are_rejected(key, value):
    p = proposals(); p[2][key] = value
    with pytest.raises(ValueError, match='Different source/frame/scope'):
        module.compare(p, .1)


def test_three_renamed_copies_with_same_run_are_not_three_runs():
    p = proposals(); p[2]['run_id'] = p[1]['run_id']
    with pytest.raises(ValueError, match='distinct run_id'):
        module.compare(p, .1)


def test_untraced_geometry_and_gaps_cannot_become_accepted_facts():
    p = proposals(); p[1]['elements'][0]['source_path_ids'] = []
    assert module.compare(p, .1)['agreed_groups'] == 0
    p = proposals(); p[0]['gaps'] = ['Unreviewed source region']
    assert module.compare(p, .1)['status'] == 'needs_review'


def test_invalid_nonfinite_coordinates_are_rejected():
    p = proposals(); p[0]['elements'][0]['points'][0][0] = float('nan')
    with pytest.raises(ValueError, match='coordinate'):
        module.compare(p, .1)


def perimeter_fixture():
    p = proposals()
    boundaries = [dict(side='top', points=[[0,0],[10,0]]), dict(side='right',points=[[10,0],[10,10]]),
                  dict(side='bottom',points=[[10,10],[0,10]]), dict(side='left',points=[[0,10],[0,0]])]
    inventory = dict(source_sha256='a'*64, page=1, coordinate_system='pdf-points', boundaries=boundaries,
                     candidates=[dict(id='source-window-5', side='left', points=[[0,0],[10,0],[10,2],[0,2]], source_path_ids=[5])])
    for q in p:
        q['elements'][0]['side'] = 'left'
        q['coverage_by_side'] = [dict(side=b['side'], status='complete', boundary=b['points'],
                                      source_path_ids=[100], unresolved_candidates=[],
                                      element_ids=[q['elements'][0]['id']] if b['side']=='left' else []) for b in boundaries]
    return p, inventory


def test_common_omission_is_blocked_even_when_all_three_agree():
    p, inventory = perimeter_fixture()
    inventory['candidates'].append(dict(id='missed-bottom-window',side='bottom',
                                        points=[[4,9],[7,9],[7,10],[4,10]],source_path_ids=[6]))
    result = module.compare(p, .1, True, inventory)
    assert result['agreed_groups'] == 1 and result['status'] == 'needs_review'
    assert not result['coverage_audit']['complete']
    assert any('missed-bottom-window' in problem for problem in result['coverage_audit']['problems'])


def test_only_one_facade_and_missing_inventory_cannot_pass_full_perimeter():
    p, inventory = perimeter_fixture()
    for q in p:
        q['coverage_by_side'] = [c for c in q['coverage_by_side'] if c['side']=='left']
    assert module.compare(p, .1, True, inventory)['status'] == 'needs_review'
    assert module.compare(p, .1, True)['status'] == 'needs_review'


def test_source_covered_perimeter_is_ready_only_for_source_review():
    p, inventory = perimeter_fixture()
    result = module.compare(p, .1, True, inventory)
    assert result['coverage_audit']['complete'] and result['status'] == 'ready_for_source_review'
    assert not result['consensus_verified']


def test_cropped_boundary_and_wrong_inventory_frame_are_rejected():
    p, inventory = perimeter_fixture()
    p[0]['coverage_by_side'][0]['boundary'] = [[0,0],[5,0]]
    assert module.compare(p, .1, True, inventory)['status'] == 'needs_review'
    inventory['page'] = 2
    with pytest.raises(ValueError, match='inventory frame'):
        module.compare(p, .1, True, inventory)


def test_material_union_accepts_different_segmentation_of_same_wall():
    p=proposals()
    for q in p:q['elements'][0]['kind']='partition'
    p[2]['elements'][0]['points']=[[0,0],[5,0],[5,2],[0,2]]
    e=copy.deepcopy(p[2]['elements'][0]);e.update(id='right-half',points=[[5,0],[10,0],[10,2],[5,2]])
    p[2]['elements'].append(e)
    r=module.compare_material_unions(p,.001)
    assert r['geometric_agreement'] and r['proposals'][2]['elements']==2
    assert all(pair['symmetric_difference_source_units2']==0 for pair in r['pairs'])


def test_material_union_rejects_filled_hole_despite_same_outer_ring():
    p=proposals()
    for q in p:
        q['elements'][0].update(kind='partition',points=[[0,0],[10,0],[10,10],[0,10]],holes=[[[2,2],[4,2],[4,4],[2,4]]])
    assert module.compare_material_unions(p,.001)['geometric_agreement']
    p[2]['elements'][0]['holes']=[]
    assert not module.compare_material_unions(p,.001)['geometric_agreement']
    # The generic outer-boundary matcher must never certify these holed walls.
    assert module.compare(p,.001)['agreed_groups']==0
