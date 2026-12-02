"""Negative controls for actual-triangle geometric sealing, not closure labels."""
import pytest
from shapely.geometry import Point, box
from backend import physical_sealing as sealing
from backend.building_completion import mesh_from_polygon


def part(id, bounds, kind='facade'):
    x0, y0, z0, x1, y1, z1 = bounds
    v, f = mesh_from_polygon(box(x0, y0, x1, y1), z0, z1)
    return dict(id=id, kind=kind, vertices=v, faces=f,
                closure=dict(boundary_edges=0, volume_m3=999), details={})


def shell():
    parts = [part('floor', (0, 0, -.2, 4, 4, 0), 'slab'),
             part('roof', (0, 0, 3, 4, 4, 3.2), 'roof'),
             part('left', (0, 0, 0, .2, 4, 3)),
             part('right', (3.8, 0, 0, 4, 4, 3)),
             part('back', (0, 3.8, 0, 4, 4, 3)),
             part('front-left', (0, 0, 0, 1, .2, 3)),
             part('front-right', (3, 0, 0, 4, .2, 3)),
             part('sill', (1, 0, 0, 3, .2, 1)),
             part('head', (1, 0, 2, 3, .2, 3)),
             part('fill', (1, 0, 1, 3, .036, 2), 'window')]
    return dict(reconstruction=dict(method='document-building'),
                building=dict(parts=parts, geometry_hash='unchanged-label'),
                rooms=[dict(id='room', polygon=[[0, 0], [4, 0], [4, 4], [0, 4]], holes=[], elevation=0, height=3)])


def move(doc, id, axis, delta):
    p = next(p for p in doc['building']['parts'] if p['id'] == id)
    for v in p['vertices']:
        v[axis] += delta


def test_saved_geometry_passes_and_never_claims_measured_airtightness():
    result = sealing.assess(shell())
    assert result['passed'], result['issues']
    assert result['summary']['axes'] == ['x', 'y', 'z']
    assert result['summary']['section_count'] > 0
    assert not result['summary']['can_claim_physical_airtightness']
    assert not result['summary']['all_possible_3d_air_paths_proved']
    assert result['tolerances']['positive_material_buffer_m'] == 0


@pytest.mark.parametrize('target,axis', [('fill', 0), ('head', 2), ('front-right', 0), ('floor', 2)])
@pytest.mark.parametrize('gap', [.0001, .001])
def test_100micron_and_1mm_moved_fill_head_jamb_or_floor_are_detected(target, axis, gap):
    doc = shell()
    move(doc, target, axis, -gap if target == 'floor' else gap)
    # Still-marked closed parts and an unchanged geometry hash cannot pass.
    assert all(p['closure']['boundary_edges'] == 0 for p in doc['building']['parts'])
    result = sealing.assess(doc)
    assert not result['passed']
    leaks = [i for i in result['issues'] if i['code'] == 'physical_geometric_leak']
    assert leaks
    assert all(i['axis'] in 'xyz' and isinstance(i['position_m'], float) and i['element_id'] == 'room' for i in leaks)


def test_vertical_sections_find_floor_wall_join_missed_by_horizontal_only():
    doc = shell(); move(doc, 'floor', 2, -.0001)
    assert sealing.assess(doc, axes=('z',))['passed']
    result = sealing.assess(doc)
    assert not result['passed']
    assert any(i.get('axis') in ('x', 'y') for i in result['issues'])


def test_circle_hole_and_fill_pass_but_deleted_fill_leaks():
    doc = shell()
    doc['building']['parts'] = [p for p in doc['building']['parts'] if p['id'] not in {'front-left', 'front-right', 'sill', 'head', 'fill'}]
    circle = Point(2, 1.5).buffer(.6, quad_segs=16)
    profile = box(0, 0, 4, 3).difference(circle)
    def wall(id, polygon, depth, kind):
        v, f = mesh_from_polygon(polygon, 0, depth, mapper=lambda u, z, n: (u, n, z))
        return dict(id=id, kind=kind, vertices=v, faces=f, details={})
    doc['building']['parts'].extend([wall('circular-host', profile, .2, 'facade'), wall('circle-fill', circle, .036, 'window')])
    result = sealing.assess(doc)
    assert result['passed'], result['issues']
    doc['building']['parts'] = [p for p in doc['building']['parts'] if p['id'] != 'circle-fill']
    result = sealing.assess(doc)
    assert not result['passed'] and any(i['code'] == 'physical_geometric_leak' for i in result['issues'])


def test_exterior_seal_does_not_prove_required_interior_shared_wall_joint():
    doc = shell()
    doc['building']['parts'].extend([part('inner-low', (2, 1, 0, 2.2, 3, 2), 'partition'),
                                    part('inner-head', (2, 1, 2.01, 2.2, 3, 3), 'partition')])
    assert sealing.assess(doc)['passed']
    joint = dict(id='source-required-shared-wall', axis='x', positions_m=[2.02, 2.1, 2.18],
                 required_profile=dict(points=[[1, 0], [3, 0], [3, 3], [1, 3]]))
    result = sealing.assess(doc, expected_joints=[joint])
    assert not result['passed']
    assert result['summary']['exterior_flood_passed']
    assert not result['summary']['required_joints_passed']
    assert len(result['joint_checks']) == 3
    assert all(abs(c['missing_area_m2'] - .02) < 1e-9 for c in result['joint_checks'])
    # A source-supported passage may be deliberately open; never auto-fill it.
    joint['allowed_openings'] = [dict(points=[[1, 2], [3, 2], [3, 2.01], [1, 2.01]])]
    assert sealing.assess(doc, expected_joints=[joint])['passed']


def test_subgrid_face_gap_reported_separately_from_snapped_exterior_flood():
    doc = shell(); move(doc, 'head', 2, .0000001)
    result = sealing.assess(doc)
    assert result['passed'], result['issues']
    gaps = [g for g in result['micro_face_gaps'] if set(g['part_ids']) == {'head', 'fill'}]
    assert gaps and gaps[0]['positive_void_area_m2'] > 0
    assert abs(gaps[0]['separation_m'] - 1e-7) < 1e-12
    assert gaps[0]['may_be_collapsed_by_snap']
    assert result['summary']['omitted_subgrid_events_are_not_proved_sealed']


def test_missing_triangle_is_not_accepted_as_box_from_eight_vertices_or_metadata():
    doc = shell(); p = next(p for p in doc['building']['parts'] if p['id'] == 'head')
    assert sealing._box_proven(__import__('numpy').asarray(p['vertices']), __import__('numpy').asarray(p['faces']))
    p['faces'].pop()
    assert not sealing._box_proven(__import__('numpy').asarray(p['vertices']), __import__('numpy').asarray(p['faces']))
    result = sealing.assess(doc)
    assert not result['passed']


def test_actual_vertices_and_cells_invalidate_cache_and_results_are_detached():
    doc = shell(); first = sealing.assess(doc)
    first['summary']['axes'].append('fake')
    assert sealing.assess(doc)['summary']['axes'] == ['x', 'y', 'z']
    move(doc, 'fill', 0, .0001)
    second = sealing.assess(doc)
    assert second['geometry_cache_key'] != first['geometry_cache_key']
    assert not second['passed']
    doc = shell(); first = sealing.assess(doc); doc['rooms'][0]['polygon'][1][0] += 1
    assert sealing.assess(doc)['geometry_cache_key'] != first['geometry_cache_key']


def test_model_or_json_contract_and_precision_validation():
    class Model:
        def model_dump(self, **kwargs):
            return shell()
    assert sealing.assess(Model())['passed']
    assert not sealing.assess(dict(reconstruction={}))['applicable']
    with pytest.raises(ValueError, match='precision'):
        sealing.assess(shell(), snap_precision_m=.01)
    with pytest.raises(ValueError, match='axis'):
        sealing.assess(shell(), axes=['a'])


def test_probe_frame_includes_cells_beyond_all_saved_mesh_bounds():
    doc = shell()
    doc['rooms'].append(dict(id='unmodelled', polygon=[[20, 20], [22, 20], [22, 22], [20, 22]], holes=[], elevation=0, height=3))
    result = sealing.assess(doc)
    assert not result['passed']
    assert any(i.get('element_id') == 'unmodelled' and i['code'] == 'physical_geometric_leak' for i in result['issues'])


def test_empty_doorway_section_with_only_proved_subgrid_jamb_is_classified():
    doc = shell()
    # A genuinely closed saved host can leave only a100nm jamb below its
    # head. After1um snapping that slice is empty; a finer closed-chain check
    # must explain the collapse instead of accepting an unresolved network.
    profile = box(1, 0, 2, 3).difference(box(1.0000001, 0, 2, 2.2))
    v, f = mesh_from_polygon(profile, 2, 2.1, mapper=lambda u, z, n: (u, n, z))
    doc['building']['parts'].append(dict(id='thin-jamb-host', kind='partition', vertices=v, faces=f, details={}))
    result = sealing.assess(doc)
    assert result['passed'], result['issues']
    diagnostic = [d for d in result['subgrid_section_diagnostics'] if d['part_id'] == 'thin-jamb-host']
    assert diagnostic and all(d['finer_chains_closed'] for d in diagnostic)


def test_rotated_saved_solids_are_sectioned_from_triangles_without_axis_bbox_fill():
    import math
    doc = shell(); angle = math.radians(27)
    def rotate(point):
        x, y = point[:2]
        point[:2] = [x * math.cos(angle) - y * math.sin(angle), x * math.sin(angle) + y * math.cos(angle)]
    for p in doc['building']['parts']:
        for v in p['vertices']:
            rotate(v)
    for v in doc['rooms'][0]['polygon']:
        rotate(v)
    result = sealing.assess(doc)
    assert result['passed'], result['issues']
    fill = next(p for p in doc['building']['parts'] if p['id'] == 'fill')
    for v in fill['vertices']:
        v[0] += .001 * math.cos(angle)
        v[1] += .001 * math.sin(angle)
    assert not sealing.assess(doc)['passed']


def test_raw_ray_triangle_junction_does_not_remove_a_disconnected_window_pier():
    from test_drawing_stairs import stair_fixture
    from backend import document_building as drawing
    source, recipe = stair_fixture()
    doc = drawing.save(source, recipe); doc.building = drawing.build(doc)
    wall = next(p for p in doc.building['parts'] if p['id'] == 'ground-wall-0')
    solid = sealing._Solid(wall, 1e-6)
    # The ray lands on a triangle junction at Y0.1025. Before canonical ray
    # parity this lost the entire0.6m2 left pier even though its chain closed.
    cross_section = solid.section(2, 1.025)
    assert cross_section.area == pytest.approx(2.4)
    assert len(sealing._polygons(cross_section)) == 2
    result = sealing.assess(doc)
    assert result['passed'], result['issues']


def test_derived_rotated_thermal_cells_do_not_replace_saved_source_probe_cells():
    from test_document_building import fixture
    from backend import document_building as drawing, thermal_zoning
    from backend.models import Document
    source, recipe = fixture(); recipe.sheets[0].rotation_deg = 27
    doc = drawing.save(source, recipe); doc.building = drawing.build(doc)
    before = sealing.assess(doc)
    zoned = Document.model_validate(thermal_zoning.preview(doc, infer_doorways=False)['preview_document'])
    after = sealing.assess(zoned)
    assert before['passed'] and after['passed'], after['issues']
    assert before['geometry_cache_key'] == after['geometry_cache_key']
    assert {id for c in after['checks'] for id in c['active_cells']} == {'ground'}
    # Explicitly different solver planes cannot change a physical source test.
    changed = zoned.model_dump(mode='json')
    changed['zoning']['base_zones'] = changed['thermal_zones']
    changed['zoning']['base_zones'][0]['polygon'][0][0] += .001
    assert sealing.assess(changed)['geometry_cache_key'] == after['geometry_cache_key']
