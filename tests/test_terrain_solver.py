import copy
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
from backend import terrain_solver


def fixture(height):
    surfaces={};size=8
    for x in range(size):
        for y in range(size):
            if 2<=x<4 and 2<=y<4:continue
            for points in [[(x,y),(x+1,y),(x+1,y+1)],[(x,y),(x+1,y+1),(x,y+1)]]:
                key='map-terrain-'+str(len(surfaces));surfaces[key]=dict(number_of_vertices=3,transmittance_schedule_name='',vertices=[dict(vertex_x_coordinate=a,vertex_y_coordinate=b,vertex_z_coordinate=height(a,b)) for a,b in points])
    return {'Shading:Building:Detailed':surfaces}


def domain(model):return unary_union([Polygon([(q['vertex_x_coordinate'],q['vertex_y_coordinate']) for q in s['vertices']]) for s in model['Shading:Building:Detailed'].values()])


def test_planar_terrain_reduction_preserves_hole_and_source_boundary():
    p=fixture(lambda x,y:2+.02*x+.01*y);old=copy.deepcopy(p);a=terrain_solver.simplify(p,.02)
    assert a['applied'] and a['output_faces']<a['input_faces'] and a['max_vertical_error_m']<1e-10
    assert domain(old).symmetric_difference(domain(p)).area<1e-10
    assert not domain(p).covers(Polygon([(2.1,2.1),(3.9,2.1),(3.9,3.9),(2.1,3.9)]))


def test_nonlinear_terrain_common_refinement_bound_and_exact_disable():
    p=fixture(lambda x,y:2+.1*np.sin(x/2)*np.cos(y/3));old=copy.deepcopy(p)
    a=terrain_solver.simplify(p,.015)
    assert a['applied'] and a['max_vertical_error_m']<=.01500001 and a['refinements']>0
    assert domain(old).symmetric_difference(domain(p)).area<1e-10
    unchanged=copy.deepcopy(old);assert not terrain_solver.simplify(unchanged,0)['applied'] and unchanged==old


def test_bad_legacy_nearvertical_terrain_requires_rebuilding_context():
    import pytest
    p=fixture(lambda x,y:2)
    p['Shading:Building:Detailed']['map-terrain-bad']={'vertices':[dict(vertex_x_coordinate=x,vertex_y_coordinate=y,vertex_z_coordinate=z) for x,y,z in [(0,0,0),(1,0,1),(2,1e-7,1)]],'number_of_vertices':3}
    with pytest.raises(ValueError,match='Přegenerujte kontext'):terrain_solver.simplify(p,0)
