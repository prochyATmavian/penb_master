"""Drawing floor contacts preserve partial footprints before room zoning."""
from collections import defaultdict
import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union
from backend.models import Room
from backend import document_building as db, construction_inputs as ci
from backend.geometry import horizontal_faces
from backend.thermal_mesh import vector_area
from test_document_building import fixture


def rooftop():
    doc, recipe = fixture()
    doc = db.save(doc, recipe)
    doc.building = db.build(doc)
    # The lower L footprint is 64 m²; the head covers exactly 4 m².
    doc.rooms.append(Room(id='head', name='Rooftop head',
        polygon=[(0, 0), (2, 0), (2, 2), (0, 2)], elevation=3, height=2))
    return doc


def test_partial_rooftop_contact_is_reciprocal_and_every_plane_is_covered_once():
    doc = rooftop(); before = doc.model_dump()
    faces = horizontal_faces(doc); by = {f['id']: f for f in faces}
    sections = defaultdict(list)
    for face in faces:
        poly = Polygon([p[:2] for p in face['vertices']])
        sections[(face['room'], face['kind'] == 'Floor')].append(poly)
        if face['adjacent']:
            peer = by[face['adjacent']]
            assert peer['adjacent'] == face['id']
            assert face['boundary'] == peer['boundary'] == 'Surface'
            assert face['construction'] == peer['construction'] == 'internal'
            assert set(map(tuple, face['vertices'])) == set(map(tuple, peer['vertices']))
            assert vector_area(face['vertices'])[2] == pytest.approx(-vector_area(peer['vertices'])[2])
    for room in doc.rooms:
        for side in (True, False):
            pieces = sections[(room.id, side)]
            expected = Polygon(room.polygon, room.holes)
            assert unary_union(pieces).symmetric_difference(expected).area < 1e-8
            assert sum(p.area for p in pieces) == pytest.approx(expected.area)
    assert sum(Polygon([v[:2] for v in f['vertices']]).area for f in faces
        if f['room'] == 'ground' and f['kind'] == 'Ceiling') == pytest.approx(4)
    assert sum(Polygon([v[:2] for v in f['vertices']]).area for f in faces
        if f['room'] == 'ground' and f['kind'] == 'Roof') == pytest.approx(60)
    assert doc.model_dump() == before


def test_vertical_gap_does_not_become_a_fictitious_shared_slab():
    doc = rooftop(); doc.rooms[-1].elevation += .1
    assert not any(f['adjacent'] for f in horizontal_faces(doc))


def test_existing_single_drawing_floor_keeps_analytical_assignment_ids():
    doc = rooftop(); doc.rooms.pop()
    assert {f['id'] for f in horizontal_faces(doc)} == {'ground_floor', 'ground_roof'}


def test_source_catalog_can_enumerate_actual_setback_surfaces():
    doc = rooftop()
    inventory = ci.surface_inventory(doc)
    assert inventory['available']
    assert any(s['kind'] == 'roof' for s in inventory['surfaces'])

