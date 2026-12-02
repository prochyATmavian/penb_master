import copy,json
from pathlib import Path
import numpy as np
import pytest
from shapely.geometry import Polygon
from shapely.ops import unary_union
from backend import shading_compiler as compiler


def surface(points,schedule=''):
    return dict(transmittance_schedule_name=schedule,number_of_vertices=len(points),vertices=[{'vertex_'+a+'_coordinate':v for a,v in zip('xyz',p)} for p in points])


def test_same_plane_object_and_transmittance_union_is_exact():
    model={'Shading:Building:Detailed':{
        'tree-0':surface([[0,0,1],[2,0,1],[2,3,1]],'leaves'),
        'tree-1':surface([[0,0,1],[2,3,1],[0,3,1]],'leaves'),
        'different-object-0':surface([[2,0,1],[4,0,1],[2,3,1]],'leaves'),
        'tree-2':surface([[0,0,2],[2,0,2],[2,3,2]],'leaves'),
        'tree-3':surface([[0,0,1],[2,0,1],[2,-3,1]],''),
    }}
    old=copy.deepcopy(model);audit=compiler.compile_context(model)
    assert audit['input_faces']==5 and audit['output_faces']==4 and audit['max_union_residual_m2']==0
    merged=next(v for k,v in model['Shading:Building:Detailed'].items() if 'coplanar' in k)
    assert merged['transmittance_schedule_name']=='leaves'
    assert Polygon(compiler._vertices(merged)[:,:2]).area==6
    assert all(v[2]==1 for v in compiler._vertices(merged))
    assert model['Shading:Building:Detailed']['different-object-0']==old['Shading:Building:Detailed']['different-object-0']


def test_concave_or_hole_union_is_convex_partition_without_filling_holes():
    p=Polygon([(0,0),(4,0),(4,4),(0,4)],holes=[[(1,1),(1,2),(2,2),(2,1)]])
    patches=compiler.convex_parts(p)
    assert unary_union(patches).symmetric_difference(p).area==0
    assert sum(q.area for q in patches)==15
    assert all(not q.interiors and q.convex_hull.area-q.area<1e-9 for q in patches)


@pytest.mark.parametrize('seasonal',[False,True])
def test_native_algorithms_preserve_energy_on_shaded_fixture(tmp_path,seasonal):
    import json
    from backend import energy,solver_runner
    from test_composite_zones import compound_fixture
    if not energy.binary().is_file():pytest.skip('Native EnergyPlus required')
    doc=compound_fixture();base,weather=energy.epjson(doc)
    shade={'neighbor-0':surface([[0,-1,0],[0,-1,8],[10,-1,8]]),'neighbor-1':surface([[0,-1,0],[10,-1,8],[10,-1,0]])}
    if seasonal:
        for raw in shade.values():raw['transmittance_schedule_name']='leaves'
        base['Schedule:Compact']={'leaves':dict(schedule_type_limits_name='fraction',data=[{'field':'Through: 4/30'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.7},{'field':'Through: 10/31'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.15},{'field':'Through: 12/31'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.7}])}
    outputs=[]
    for algorithm,merged in [('ConvexWeilerAtherton',False),('SlaterBarskyandSutherlandHodgman',True),('receiver-oriented',True)]:
        p=copy.deepcopy(base);p['Shading:Building:Detailed']=copy.deepcopy(shade)
        if merged:compiler.compile_context(p)
        if algorithm=='receiver-oriented':compiler.orient_for_receivers(p)
        p['ShadowCalculation']={'context':dict(shading_calculation_method='PolygonClipping',polygon_clipping_algorithm='SlaterBarskyandSutherlandHodgman' if algorithm=='receiver-oriented' else algorithm,maximum_figures_in_shadow_overlap_calculations=50000)}
        root=tmp_path/algorithm;root.mkdir();path=root/'input.epJSON';path.write_text(json.dumps(p))
        result=solver_runner.run([str(energy.binary()),'-w',weather['path'],'-d',str(root),str(path)],root,max_seconds=30)
        assert result['returncode']==0,(root/'eplusout.err').read_text()
        outputs.append(energy.read_results(root/'eplusout.sql'))
    assert outputs[0]['heating_kwh']==pytest.approx(outputs[1]['heating_kwh'],abs=.01)
    assert outputs[0]['heating_kwh']==pytest.approx(outputs[2]['heating_kwh'],abs=.01)
    assert outputs[0]['cooling_kwh']==pytest.approx(outputs[2]['cooling_kwh'],abs=.01)


def test_receiver_halfspace_preserves_casting_side_and_ambiguous_planes():
    thermal=surface([[0,0,0],[2,0,0],[2,2,2],[0,2,2]])
    model={'Building':{'building':{'solar_distribution':'FullExterior'}},'BuildingSurface:Detailed':{'room':thermal},
           'Shading:Building:Detailed':{'away':surface([[-2,3,0],[3,3,0],[3,3,5]],'leaves'),
                                      'through':surface([[1,-2,0],[1,4,0],[1,4,5]],'leaves')}}
    before=copy.deepcopy(model);audit=compiler.orient_for_receivers(model)
    assert audit['proven_single_sided']==1 and audit['explicit_two_sided']==1
    assert len(model['Shading:Building:Detailed'])==3
    assert all(s['transmittance_schedule_name']=='leaves' for s in model['Shading:Building:Detailed'].values())
    rng=np.random.default_rng(12)
    for _ in range(100):
        # Every convex combination of thermal vertices is covered by the proof.
        weights=rng.dirichlet(np.ones(4));receiver=weights@compiler._vertices(thermal)
        for name,raw in before['Shading:Building:Detailed'].items():
            original=compiler._vertices(raw);normal=compiler._normal(original)
            directions=rng.normal(size=(20,3));directions[:,2]=abs(directions[:,2])
            for direction in directions:
                dot=normal@direction
                if abs(dot)<1e-10:continue
                distance=normal@(original[0]-receiver)/dot
                if distance<=0:continue
                candidates=[v for key,v in model['Shading:Building:Detailed'].items() if key==name or key==name+'-receiver-opposite']
                assert any(compiler._normal(compiler._vertices(s))@direction<0 for s in candidates)


def test_overlap_diagnostics_never_waive_thermal_or_unknown_receivers():
    p={'Building':{'building':{'solar_distribution':'FullExterior'}},'Shading:Building:Detailed':{'tree':{}}}
    warning='** Warning ** Too many figures [>=200000] in a shadow overlap\n ** ~~~ ** Figure being Overlapped=TREE, Surface Class=[Detached Shading:Building]\n'
    assert not compiler.diagnostic_audit(p,warning)['thermal_receivers_valid']  # stock native IDs are wrong
    a=compiler.diagnostic_audit(p,warning,receiver_ids_verified=True)
    assert a['thermal_receivers_valid'] and a['unused_context_receiver_groups']==1
    mixed=warning+' ** ~~~ ** Figure being Overlapped=WALL, Surface Class=[Wall]\n'
    assert not compiler.diagnostic_audit(p,mixed)['thermal_receivers_valid']
    assert not compiler.diagnostic_audit(p,'** Warning ** Too many figures in a shadow overlap')['thermal_receivers_valid']
    p['Building']['building']['solar_distribution']='FullExteriorWithReflections'
    assert not compiler.diagnostic_audit(p,warning)['thermal_receivers_valid']
    p['Building']['building']['solar_distribution']='FullExterior';p['Generator:Photovoltaic']={}
    assert not compiler.diagnostic_audit(p,warning)['thermal_receivers_valid']
