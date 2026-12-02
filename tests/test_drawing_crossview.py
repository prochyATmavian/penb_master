"""Cross-view safety contracts; synthetic data do not measure LLM accuracy."""
import copy
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1]/'integrations/plugins/rebuild-assistant/scripts/drawing_crossview.py'
SPEC = importlib.util.spec_from_file_location('drawing_crossview', SCRIPT)
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


def observation():
    return dict(state='existing', variant=None, floor='2NP', host='rear-facade',
                kind='window', projection='orthographic', registered=True, interval=[2, 3.5])


def test_mirrored_axis_and_independent_check():
    r = m.register_axis([[0, 20], [10, 10], [20, 0]], .001)
    assert r['slope'] == -1 and r['mirrored']
    assert r['status'] == 'checked_geometry' and not r['semantic_association_verified']
    assert m.register_axis([[0, 20], [10, 10]], .001)['status'] == 'two_anchor_unchecked'
    assert m.register_axis([[0, 20], [10, 10], [20, 4]], .1)['status'] == 'inconsistent'


def test_collinear_station_not_euclidean_distance_or_plan_y_height():
    assert m.station([[10, 2], [10, 8]], [0, 0], [0, -1]) == [-2, -8]
    assert m.scale_from_dimension([[0, 0], [3, 4]], 10) == 2


def test_known_plan_width_calibrates_both_target_axes_without_overriding_scale():
    ruler=m.calibrate_from_known_span([[20,10],[320,10]],1.5,
        source_ref='plan p1 W1 width',span_kind='full frame width',
        same_physical_span=True,check_points=[[0,0],[0,600]],check_length_m=3)
    assert ruler['status']=='checked_calibration'
    assert ruler['scale_m_per_unit']==pytest.approx(.005)
    # A horizontal ruler measures a vertical feature in the same isotropic view.
    h=m.resolve_measurement([[100,40],[100,400]],fallback_scale_m_per_pt=ruler['scale_m_per_unit'])
    assert h['method']=='derived_calibration_fallback' and h['value_m']==pytest.approx(1.8)
    assert not h['semantic_association_verified']
    preferred=m.resolve_measurement([[100,40],[100,400]],printed_scale=125,
        fallback_scale_m_per_pt=ruler['scale_m_per_unit'])
    assert preferred['method']=='printed_scale' and preferred['conflicts']
    assert m.resolve_measurement([[100,40],[100,400]],dimension_m=1.7,
        printed_scale=125,fallback_scale_m_per_pt=ruler['scale_m_per_unit'])['value_m']==1.7


def test_known_span_rejects_wrong_span_perspective_stretch_and_self_check():
    args=dict(points=[[0,0],[100,0]],length_m=1.5,source_ref='plan W1',
              span_kind='frame width',same_physical_span=True)
    for patch in [dict(same_physical_span=False),dict(orthographic=False),dict(isotropic=False),dict(source_ref='')]:
        with pytest.raises(ValueError):m.calibrate_from_known_span(**dict(args,**patch))
    with pytest.raises(ValueError,match='independent'):
        m.calibrate_from_known_span(**args,check_points=[[100,0],[0,0]],check_length_m=1.5)
    r=m.calibrate_from_known_span(**args,check_points=[[0,0],[0,100]],check_length_m=2)
    assert r['status']=='conflict' and not r['independent_check']['passed']


def test_measurement_priority_dimension_then_own_scale_then_fallback():
    args = dict(points=[[0, 0], [0, 72]], printed_scale=100,
                fallback_scale_m_per_pt=.1)
    r = m.resolve_measurement(**args, dimension_m=2.6)
    assert r['method'] == 'explicit_dimension' and r['value_m'] == 2.6
    assert r['conflicts'] and not r['semantic_association_verified']
    r = m.resolve_measurement(**args)
    assert r['method'] == 'printed_scale' and r['value_m'] == pytest.approx(2.54)
    r = m.resolve_measurement([[0,0],[0,72]], fallback_scale_m_per_pt=.1)
    assert r['method'] == 'derived_calibration_fallback' and r['value_m'] == pytest.approx(7.2)


def test_explicit_levels_conflict_is_not_averaged_and_perspective_rejected():
    assert m.resolve_measurement([[0,0],[0,72]], level_pair_m=[-1,2])['value_m'] == 3
    r = m.resolve_measurement([[0,0],[0,72]], dimension_m=2, level_pair_m=[0,3])
    assert r['status'] == 'conflict' and r['value_m'] is None
    assert m.resolve_measurement([[0,0],[0,72]])['status'] == 'missing'
    with pytest.raises(ValueError, match='orthographic'):
        m.resolve_measurement([[0,0],[0,72]], printed_scale=125, orthographic=False)


def test_perfect_fit_to_repeated_anchors_cannot_override_view_arrow():
    wrong = m.register_axis([[0, 10], [10, 20], [20, 30]], .001)
    assert wrong['status'] == 'checked_geometry'
    assert not m.check_view_axis([-1,0], [0,1], wrong)['orientation_consistent']
    correct = m.register_axis([[0, 30], [10, 20], [20, 10]], .001)
    assert m.check_view_axis([-1,0], [0,1], correct)['orientation_consistent']
    assert m.check_view_axis([0,1], [1,0], correct)['orientation_consistent']


def test_axis_in_view_depth_cannot_locate_facade_apertures():
    with pytest.raises(ValueError, match='view depth'):
        m.check_view_axis([-1,0], [1,0], {'slope':1})


@pytest.mark.parametrize('anchors', [[], [[0, 1]], [[0, 1], [0, 2]], [[0, 2], [1, 2]]])
def test_bad_registration_rejected(anchors):
    with pytest.raises(ValueError):
        m.register_axis(anchors, .1)


def test_no_forced_far_match_or_identity_even_when_single_candidate():
    o = observation()
    p = dict(o, id='W1', interval=[20, 21.5])
    r = m.opening_candidates(o, [p], .05)
    assert r['status'] == 'no_candidate' and r['accepted_plan_id'] is None
    p['interval'] = [2, 3.5]
    r = m.opening_candidates(o, [p], .05)
    assert r['status'] == 'single_candidate_requires_source_review' and r['accepted_plan_id'] is None
    assert m.opening_candidates(o, [p, dict(p, id='W2')], .05)['status'] == 'ambiguous'


@pytest.mark.parametrize('change', [dict(kind='door'), dict(state='proposed', variant=1),
                                  dict(floor='1NP'), dict(host='street-facade'), dict(variant=2)])
def test_geometry_does_not_override_wrong_type_state_floor_host_variant(change):
    o = observation()
    assert not m.opening_candidates(o, [dict(o, id='wrong', **change)], .1)['candidates']


@pytest.mark.parametrize('change,status', [(dict(floor='unknown'), 'missing_context'),
    (dict(projection='perspective'), 'unregistered_or_perspective'),
    (dict(registered=False), 'unregistered_or_perspective')])
def test_unresolved_context_cannot_transfer_dimensions(change, status):
    o = dict(observation(), **change)
    assert m.opening_candidates(o, [], .1)['status'] == status


def proposals():
    return [dict(agent_id=f'A{i}', run_id=f'R{i}', scope_id='scope', source_sha256='a'*64,
        claims=[dict(id='opening-1', decision='missing', target_ids=[], source_refs=['p8'],
                     dimensions={'height_m':None}, transfer_allowed=False)]) for i in range(3)]


def test_common_omission_blocked_by_inventory_and_unknown_kept_unknown():
    p = proposals()
    r = m.compare_claims(p, .01, ['opening-1', 'opening-2'])
    assert r['status'] == 'needs_review' and not r['groups'][1]['declarations_agree']
    r = m.compare_claims(p, .01, ['opening-1'])
    assert r['status'] == 'declarations_agree_requires_source_review'
    assert not r['consensus_verified'] and not r['source_truth_verified']


def test_no_majority_or_numeric_tolerance_chain():
    p = proposals()
    for i, q in enumerate(p):
        q['claims'][0]['dimensions']['height_m'] = i*.08
    assert m.compare_claims(p, .1, [])['status'] == 'needs_review'
    p = proposals()
    p[2]['claims'][0]['target_ids'] = ['wrong-window']
    assert m.compare_claims(p, .1, [])['status'] == 'needs_review'


def test_missing_source_unknown_or_conflict_cannot_be_transferred():
    p = proposals()
    p[0]['claims'][0]['transfer_allowed'] = True
    assert m.compare_claims(p, .1, [])['problems']
    p = proposals()
    p[1]['run_id'] = p[0]['run_id']
    with pytest.raises(ValueError, match='distinct run_id'):
        m.compare_claims(p, .1, [])


def test_original_pdf_measurement_provenance(tmp_path):
    import fitz
    f = tmp_path/'source.pdf'
    d = fitz.open(); p = d.new_page(); p.draw_rect(fitz.Rect(10,20,40,70)); d.save(f); d.close()
    r = m.pdf_measure(f, 1, [0], .01)
    assert r['bbox'] == [10,20,40,70] and r['width_m'] == .3 and r['height_m'] == .5
    assert len(r['source_sha256']) == 64 and r['paths'][0]['path_id'] == 0
    assert m.pdf_check_vertical_edges(f,1,[10,20,40,70],[0])['source_edges_present']
    # The same Y coordinates are not evidence of an opening at another X.
    assert not m.pdf_check_vertical_edges(f,1,[60,20,80,70],[0])['source_edges_present']
    assert not m.pdf_check_vertical_edges(f,1,[10,30,40,60],[0])['source_edges_present']
    with pytest.raises(ValueError):
        m.pdf_measure(f, 1, [-1], .01)
