"""Exact vertex-plane regressions; no private building data or relaxed tolerances."""
import numpy as np
import pytest
from shapely.geometry import Polygon,box
from backend.building_completion import mesh_from_polygon
from backend.physical_sealing import _Solid


def slab(poly):
    vertices,faces=mesh_from_polygon(poly,-.2,0)
    return _Solid(dict(id='notched-slab',kind='slab',vertices=vertices,faces=faces),1e-6)


@pytest.mark.parametrize('hole',[False,True])
def test_notched_slab_section_at_exact_vertex_is_closed_and_cache_is_separate(hole):
    poly=Polygon([(0,0),(2,0),(2,1),(4,1),(4,4),(0,4)])
    if hole:poly=poly.difference(box(.5,2,1.5,3))
    s=slab(poly)
    assert s.section(0,2-1e-5).area==pytest.approx(.8)
    assert s.section(0,2).area==pytest.approx(.8)
    assert s.section(0,2+1e-5).area==pytest.approx(.6)
    assert not s.failed_sections
    # A hole ending exactly on the section plane stays a boundary of the
    # closed solid, not an unclosed chain or an invented material buffer.
    if hole:
        assert s.section(0,1).area==pytest.approx(.6)
        assert s.section(0,1.5).area==pytest.approx(.8)


def test_exact_event_does_not_bridge_a_real_gap_between_disconnected_pieces():
    poly=Polygon([(0,0),(2,0),(2,1),(4,1),(4,4),(0,4)])
    poly=poly.difference(box(-1,2,5,2.0001))
    s=slab(poly)
    section=s.section(0,2)
    assert section.area==pytest.approx((4-.0001)*.2)
    assert section.intersection(box(2, -.2,2.0001,0)).area==0
    assert len(section.geoms)==2


def test_event_section_comes_from_saved_triangles_after_rotation():
    poly=Polygon([(0,0),(2,0),(2,1),(4,1),(4,4),(0,4)])
    s=slab(poly)
    # Exchange XY instead of reading a polygon label or using the bbox.
    vertices=s.vertices[:,[1,0,2]].tolist()
    exchanged=_Solid(dict(id='exchanged',kind='slab',vertices=vertices,faces=s.faces.tolist()),1e-6)
    assert exchanged.section(1,2).area==pytest.approx(.8)
