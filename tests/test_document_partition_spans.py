import itertools

import pytest

from backend import document_building as d, thermal_zoning as z
from backend.models import Document


def fixture(**span):
    ref = dict(asset_id='plan', page=1, basis='traced',
               observation='Measured wall profile and vertical levels on the source section.',
               uncertainty='Source construction and thermal regime remain unapproved.')
    recipe = d.Recipe.model_validate(dict(
        address='Measured test building', state_date='2021',
        scope='Measured partition segment, not an approved thermal model.',
        sheets=[dict(**ref, id='plan', image_size=[1000, 1000],
                     anchor=[[.1, .9], [.9, .9]], length_m=8, origin=[.1, .9])],
        blocks=[dict(id='host', name='Source floor', story=1, elevation=7, height=4,
                     trace=dict(sheet_id='plan', points=[[.1, .9], [.9, .9], [.9, .3], [.1, .3]]),
                     reference=ref, roof_kind='flat', roof_reference=ref)],
        partitions=[dict(id='wall', block_id='host', thickness_m=.2,
                         trace=dict(sheet_id='plan', points=[[.5, .9], [.5, .3]]),
                         reference=ref, **span)],
        warnings=['Source geometry and energy inputs are not approved.']))
    doc = Document(id='partition-spans', name='Partition spans', evidence=[
        dict(id='plan', kind='document', pages=1, sha256='source', filename='plan.pdf')])
    return doc, recipe


def part(building, ident):
    return next(p for p in building['parts'] if p['id'] == ident)


def vertex_set(vertices):
    return {tuple(round(float(v), 8) for v in point) for point in vertices}


def test_partial_partition_exact_vertices_volume_closure_and_source_floor():
    doc, recipe = fixture(bottom_m=1.25, height_m=1.5)
    before = doc.model_dump()
    draft = d.save(doc, recipe)
    building = d.build(draft)
    wall = part(building, 'wall')
    assert vertex_set(wall['vertices']) == set(itertools.product([3.8, 4.], [0., 6.], [8.25, 9.75]))
    assert wall['closure']['volume_m3'] == pytest.approx(6 * .2 * 1.5)
    assert wall['closure']['boundary_edges'] == wall['closure']['nonmanifold_edges'] == 0
    details = wall['details']
    assert details['partition_bottom_m'] == 1.25
    assert details['partition_height_m'] == 1.5
    assert details['partition_base_elevation_m'] == 8.25
    assert details['partition_top_elevation_m'] == 9.75
    assert details['partial_height'] and details['energy_applied'] is False
    assert details['thermal_span_supported'] is False
    # Segment base does not move the complete source floor or create a new one.
    assert draft.rooms[0].elevation == 7 and draft.rooms[0].height == 4
    slab = part(building, 'host-floor')
    assert min(v[2] for v in slab['vertices']) == pytest.approx(6.88)
    assert max(v[2] for v in slab['vertices']) == 7
    assert not building['energy_ready']
    assert doc.model_dump() == before


def test_omitted_height_extends_from_segment_bottom_to_host_top():
    doc, recipe = fixture(bottom_m=1.25)
    wall = part(d.build(d.save(doc, recipe)), 'wall')
    assert {v[2] for v in wall['vertices']} == {8.25, 11.}
    assert wall['details']['partition_height_m'] == 2.75
    assert wall['closure']['volume_m3'] == pytest.approx(6 * .2 * 2.75)


def test_aperture_sill_and_height_are_relative_to_partition_base():
    doc, recipe = fixture(bottom_m=1.25, height_m=1.5)
    recipe.partitions[0].openings = [d.Aperture(
        id='door', kind='door', wall=0, offset=1, width=1, height=1, sill=.25,
        reference=recipe.blocks[0].reference)]
    draft = d.save(doc, recipe)
    building = d.build(draft)
    door = part(building, 'door')
    assert {v[2] for v in door['vertices']} == {8.5, 9.5}
    assert door['details']['height_m'] == 1
    assert door['details']['partition_height_m'] == 1.5
    assert door['details']['aperture_sill_reference'] == 'partition_base'
    assert part(building, 'wall')['closure']['volume_m3'] == pytest.approx((6 * 1.5 - 1) * .2)
    assert all(p['closure']['boundary_edges'] == p['closure']['nonmanifold_edges'] == 0
               for p in building['parts'])
    feature = z.interior_doors(draft, draft.rooms[0])[0]
    assert {v[2] for v in feature['vertices']} == {8.5, 9.5}


@pytest.mark.parametrize('span', [dict(bottom_m=-.1), dict(height_m=0), dict(height_m=-1),
                                 dict(bottom_m=float('nan')), dict(height_m=float('inf'))])
def test_partition_fields_reject_invalid_numbers(span):
    with pytest.raises(ValueError):
        fixture(**span)


@pytest.mark.parametrize('span', [dict(bottom_m=4), dict(bottom_m=4.1),
                                 dict(bottom_m=1, height_m=3.01), dict(height_m=4.01)])
def test_partition_span_must_fit_its_own_host(span):
    doc, recipe = fixture(**span)
    with pytest.raises(ValueError, match='Svislý rozsah příčky'):
        d.save(doc, recipe)


@pytest.mark.parametrize('height,sill,offset,width', [(1.6, 0, 1, 1), (1, .6, 1, 1), (1, 0, 5.5, 1)])
def test_openings_must_fit_the_segment_in_both_axes(height, sill, offset, width):
    doc, recipe = fixture(bottom_m=2, height_m=1.5)
    recipe.partitions[0].openings = [d.Aperture(
        id='too-large', kind='door', wall=0, offset=offset, width=width,
        height=height, sill=sill, reference=recipe.blocks[0].reference)]
    with pytest.raises(ValueError, match='Otvor přesahuje stěnu'):
        d.save(doc, recipe)


def test_old_recipe_defaults_preserve_mesh_openings_and_full_height_zoning():
    doc, legacy = fixture()
    legacy.partitions[0].openings = [d.Aperture(
        id='door', kind='door', wall=0, offset=2, width=1, height=2, sill=0,
        reference=legacy.blocks[0].reference)]
    explicit = legacy.model_copy(deep=True)
    explicit.partitions[0].bottom_m = 0
    explicit.partitions[0].height_m = 4
    old_doc, new_doc = d.save(doc, legacy), d.save(doc, explicit)
    old, new = d.build(old_doc), d.build(new_doc)
    assert old['parts'] == new['parts']
    assert old['apertures'] == new['apertures']
    assert old['envelope_closure'] == new['envelope_closure']
    assert 'partial_height' not in part(old, 'wall')['details']
    lines, ignored = z.source_lines(old_doc, old_doc.rooms[0], .75)
    assert [line['id'] for line in lines] == ['wall'] and ignored == []
    result = z.preview(old_doc, infer_doorways=False)
    assert len(result['zones']) == 2


@pytest.mark.parametrize('span', [dict(bottom_m=1, height_m=3), dict(height_m=2), dict(bottom_m=.01)])
def test_partial_height_never_becomes_a_full_floor_thermal_barrier(span):
    doc, recipe = fixture(**span)
    draft = d.save(doc, recipe)
    before = draft.model_dump()
    lines, ignored = z.source_lines(draft, draft.rooms[0], .75)
    assert lines == [] and [i['id'] for i in ignored] == ['wall']
    assert 'není celopodlažní' in ignored[0]['reason']
    with pytest.raises(ValueError, match='Tepelné zónování nepodporuje částečný svislý rozsah'):
        z.preview(draft, infer_doorways=False)
    assert draft.model_dump() == before


def test_source_wall_footprint_samples_only_the_actual_partition_z_span():
    from backend.drawing_comparison import wall_footprints, svg
    from shapely.geometry import box

    doc, recipe = fixture(bottom_m=1.25, height_m=1.5)
    draft = d.save(doc, recipe)
    _, polygons = d.prepare(draft, recipe)
    sample = box(3.7, 2, 4.1, 4)  # Away from the complete block facade.
    assert wall_footprints(recipe, polygons, 7.5).intersection(sample).area == 0
    assert wall_footprints(recipe, polygons, 8.5).intersection(sample).area == pytest.approx(.4)
    assert wall_footprints(recipe, polygons, 10).intersection(sample).area == 0
    overlay = svg(draft, 'plan', b'source image')
    assert 'Z 8.25–9.75 m' in overlay and 'není celopodlažní bariéra' in overlay


def test_physical_gate_does_not_expect_an_opaque_host_for_a_fully_open_segment():
    from backend.physical_integrity import assess

    doc, recipe = fixture(bottom_m=1, height_m=2)
    recipe.partitions[0].openings = [d.Aperture(
        id='full-opening', kind='door', wall=0, offset=0, width=6, height=2, sill=0,
        reference=recipe.blocks[0].reference)]
    draft = d.save(doc, recipe)
    draft.building = d.build(draft)
    assert not any(p['id'] == 'wall' for p in draft.building['parts'])
    gate = assess(draft)
    assert gate['passed'], gate['issues']
    check = next(c for c in gate['partition_checks'] if c['partition_id'] == 'wall')
    assert check['expected_material_area_m2'] == check['actual_projected_area_m2'] == 0
    assert check['apertures'][0]['matches']


def test_physical_gate_compares_actual_partial_vertices_to_the_expected_profile():
    from backend.physical_integrity import assess

    doc, recipe = fixture(bottom_m=1.25, height_m=1.5)
    draft = d.save(doc, recipe)
    draft.building = d.build(draft)
    assert assess(draft)['passed']
    # Preserve source recipe, IDs and even metadata; only alter actual triangles.
    for vertex in part(draft.building, 'wall')['vertices']:
        vertex[2] += .5
    gate = assess(draft)
    assert not gate['passed']
    assert any(i['code'] == 'physical_partition_span_conflict' and i['element_id'] == 'wall'
               for i in gate['issues'])


def test_physical_gate_still_requires_a_nonempty_partial_opaque_host():
    from backend.physical_integrity import assess

    doc, recipe = fixture(bottom_m=1, height_m=2)
    draft = d.save(doc, recipe)
    draft.building = d.build(draft)
    draft.building['parts'] = [p for p in draft.building['parts'] if p['id'] != 'wall']
    gate = assess(draft)
    assert not gate['passed']
    assert any(i['code'] == 'physical_element_missing' and i['element_id'] == 'wall'
               for i in gate['issues'])


@pytest.mark.parametrize('material_present', [True, False])
def test_physical_gate_rejects_shifted_apertures_on_partial_hosts(material_present):
    from backend.physical_integrity import assess

    doc, recipe = fixture(bottom_m=1, height_m=2)
    recipe.partitions[0].material_present = material_present
    recipe.partitions[0].openings = [d.Aperture(
        id='raised-door', kind='door', wall=0, offset=1, width=1, height=1.5, sill=.25,
        reference=recipe.blocks[0].reference)]
    draft = d.save(doc, recipe)
    draft.building = d.build(draft)
    assert assess(draft)['passed']
    for vertex in part(draft.building, 'raised-door')['vertices']:
        vertex[2] -= 1  # Incorrectly use the block floor instead of segment base.
    gate = assess(draft)
    assert not gate['passed']
    assert any(i['code'] == 'physical_partition_aperture_span_conflict'
               for i in gate['issues'])


def test_opening_records_separate_block_floor_segment_base_and_physical_z():
    from backend import document_openings as op

    doc, recipe = fixture(bottom_m=1.35, height_m=2.65)
    recipe.partitions[0].openings = [d.Aperture(
        id='door', kind='door', wall=0, offset=1, width=1, height=2.2, sill=0,
        reference=recipe.blocks[0].reference)]
    draft = d.save(doc, recipe)
    draft.building = d.build(draft)
    row = op.opening_records(recipe)['door']
    assert row['sill'] == 0 and row['aperture_sill_reference'] == 'partition_base'
    assert row['source_floor_elevation_m'] == 7
    assert row['aperture_base_elevation_m'] == pytest.approx(8.35)
    assert row['sill_above_source_floor_m'] == pytest.approx(1.35)
    assert row['actual_host_wall_height_m'] == 2.65
    assert row['opening_bottom_elevation_m'] == pytest.approx(8.35)
    # Audit reads saved physical vertices as well as the independently described base.
    audited = op.audit(draft)['partition_openings'][0]
    assert audited['physical_opening_min_z_m'] == pytest.approx(8.35)
    assert audited['physical_opening_max_z_m'] == pytest.approx(10.55)
    assert audited['source_floor_elevation_m'] == 7


def test_native_opening_repair_keeps_sill_relative_to_partial_segment_base():
    from backend import document_openings as op

    doc, recipe = fixture(bottom_m=1.35, height_m=2.65)
    recipe.partitions[0].openings = [d.Aperture(
        id='door', kind='door', wall=0, offset=1, width=1, height=2.2, sill=0,
        reference=recipe.blocks[0].reference)]
    draft = d.save(doc, recipe)
    draft.building = d.build(draft)
    before = draft.model_dump()
    changed = recipe.model_copy(deep=True)
    changed.partitions[0].openings[0].height = 1.5
    changed.partitions[0].openings[0].sill = .4
    request = op.Request(revision=draft.revision, recipe=changed)
    preview = op.preview(draft, request)
    row = next(c['after'] for c in preview['changes'] if c['id'] == 'door')
    assert row['sill'] == .4
    assert row['sill_above_source_floor_m'] == pytest.approx(1.75)
    assert draft.model_dump() == before
    repaired = op.apply(draft, op.Apply(**request.model_dump(), preview_sha256=preview['preview_sha256']))
    pane = part(repaired.building, 'door')
    assert min(v[2] for v in pane['vertices']) == pytest.approx(8.75)
    assert max(v[2] for v in pane['vertices']) == pytest.approx(10.25)
    assert repaired.rooms[0].elevation == 7
    assert repaired.reconstruction['document_recipe']['parameters']['partitions'][0]['bottom_m'] == 1.35
    assert not repaired.building['energy_ready']
