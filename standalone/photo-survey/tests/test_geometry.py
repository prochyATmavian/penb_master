"""Analytical geometry, missing-data semantics and reference transfer regressions."""
import math

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from photo_survey.geometry import (camera_rays, facade_areas, plane_from_lines,
    polygon_area_3d, project, rectify_points, solve_scale_graph, triangulate)
from photo_survey.map_analysis import fit_height_plane


def camera(center=(0,0,0), k=0):
    return dict(camera_model="SIMPLE_RADIAL",width=2000,height=1500,
                camera_params=[1200,1000,750,k],rotation=np.eye(3).tolist(),
                translation=(-np.asarray(center,dtype=float)).tolist())


@pytest.mark.parametrize("k",[0,-.02,.04])
def test_radial_projection_and_ray_inversion(k):
    c=camera(k=k);xyz=np.array([[1,2,10],[-3,1,8],[0,0,5.]])
    rays=camera_rays(c,project(c,xyz))
    np.testing.assert_allclose(rays,xyz/xyz[:,2,None],atol=1e-8)


def test_multiview_triangulation_against_known_world():
    cams={"left":camera((-1,0,0)),"right":camera((1,0,0)),"upper":camera((0,1,0))}
    xyz=np.array([.4,.6,10.])
    observations={n:project(c,[xyz])[0].tolist() for n,c in cams.items()}
    result=triangulate(cams,observations)
    np.testing.assert_allclose(result["xyz"],xyz,atol=1e-8)
    assert result["max_triangulation_angle_deg"]>10


def test_reject_near_zero_parallax():
    cams={"a":camera(),"b":camera((.0001,0,0))}
    observations={n:project(c,[[0,0,10.]])[0] for n,c in cams.items()}
    with pytest.raises(ValueError,match="angle|infinity"):
        triangulate(cams,observations)


def test_reject_inconsistent_correspondence():
    cams={"a":camera((-1,0,0)),"b":camera((1,0,0))}
    observations={n:project(c,[[0,0,10.]])[0] for n,c in cams.items()}
    observations["b"][1]+=.03
    with pytest.raises(ValueError,match="Inconsistent"):
        triangulate(cams,observations)


@pytest.mark.parametrize("tilt",[0,25,50])
def test_metric_rectification_preserves_known_aspect_ratio(tilt):
    c=camera(k=-.01)
    rotation=Rotation.from_euler("yx",[tilt,12],degrees=True).as_matrix()
    xy=np.array([[-2,-1.5],[2,-1.5],[2,1.5],[-2,1.5]])
    xyz=np.column_stack((xy,np.zeros(4)))@rotation.T+[0,0,11]
    uv=project(c,xyz)
    plane=plane_from_lines(c,[uv[[0,1]],uv[[3,2]]],[uv[[0,3]],uv[[1,2]]])
    flat=rectify_points(plane,uv)
    width=np.linalg.norm(flat[1]-flat[0]);height=np.linalg.norm(flat[3]-flat[0])
    assert width/height==pytest.approx(4/3,rel=1e-7)
    assert flat[1,0]>flat[0,0] and flat[3,1]>flat[0,1]


def test_reject_duplicate_vanishing_guides():
    c=camera();line=[[.2,.2],[.8,.2]]
    with pytest.raises(ValueError,match="duplicates"):
        plane_from_lines(c,[line,line],[[[.2,.2],[.2,.8]],[[.8,.2],[.8,.8]]])


def test_scale_transfers_and_preserves_unanchored_components():
    result=solve_scale_graph(["front","side","rear"],
        [dict(id="window",node="front",length_units=2,length_m=1)],
        [dict(id="corner",a="front",b="side",length_a=10,length_b=2)])
    assert result["scales_m_per_unit"]==pytest.approx({"front":.5,"side":2.5})
    assert result["unresolved_components"]==[["rear"]]


def test_contradictory_references_have_nonzero_residuals():
    result=solve_scale_graph(["front"],[dict(id="a",node="front",length_units=1,length_m=1),
        dict(id="b",node="front",length_units=1,length_m=2)],[])
    assert max(abs(r["relative_mismatch"]) for r in result["residuals"])>.25


def test_invalid_reference_rejected():
    with pytest.raises(ValueError,match="Positive"):
        solve_scale_graph(["a"],[dict(id="bad",node="a",length_units=0,length_m=1)],[])
    with pytest.raises(ValueError,match="unknown"):
        solve_scale_graph(["a"],[dict(id="bad",node="b",length_units=1,length_m=1)],[])


def test_areas_use_gross_denominator_and_keep_glazed_doors_separate():
    boundary=[[0,0],[10,0],[10,5],[0,5]]
    openings=[dict(id="w",kind="window",polygon=[[1,1],[3,1],[3,3],[1,3]]),
              dict(id="d",kind="glazed_door",polygon=[[5,2],[7,2],[7,5],[5,5]])]
    r=facade_areas(boundary,openings)
    assert r["gross_area"]==50 and r["openings_area"]==10
    assert r["window_to_wall_ratio"]==.08
    assert r["window_and_glazed_door_ratio"]==.2
    assert r["opaque_area"] is None and r["opaque_area_upper_bound"]==40
    assert r["ratios_are_lower_bounds"]


def test_repeated_or_overlapping_openings_are_not_double_counted():
    boundary=[[0,0],[10,0],[10,5],[0,5]]
    opening=dict(id="w",kind="window",polygon=[[1,1],[3,1],[3,3],[1,3]])
    with pytest.raises(ValueError,match="Duplicate"):
        facade_areas(boundary,[opening,opening])
    with pytest.raises(ValueError,match="overlap"):
        facade_areas(boundary,[opening,dict(opening,id="second")])


def test_3d_polygon_area_is_rotation_invariant():
    rectangle=np.array([[0,0,0],[4,0,0],[4,3,0],[0,3,0.]])
    rotated=rectangle@Rotation.from_euler("xyz",[20,40,10],degrees=True).as_matrix().T
    assert polygon_area_3d(rotated)["area"]==pytest.approx(12)


def test_height_plane_ignores_isolated_chimney_cells():
    x,y=np.meshgrid(np.arange(8),np.arange(8));xy=np.column_stack((x.ravel(),y.ravel()))
    z=.2*xy[:,0]-.1*xy[:,1]+460
    z[::8]+=2
    fit=fit_height_plane(xy,z)
    assert fit["slope_deg"]==pytest.approx(math.degrees(math.atan(math.hypot(.2,.1))))
    assert fit["inlier_fraction"]==pytest.approx(.875)
