import copy
import json
import pytest
import ifcopenshell
from collections import Counter
from backend.models import Document, Room, Variant
from backend.geometry import validate
from backend.energy import epjson, binary, weather_catalog, compare
from backend.ifc import export_ifc
from backend import store, energy


def stack():
    rooms=[]
    for level,(z,h) in enumerate([(0,3),(3,4)]):
        for side,poly in [('a',[(0,0),(5,0),(5,8),(0,8)]),('b',[(5,0),(10,0),(10,8),(5,8)])]:
            rooms.append(Room(id=f'l{level}{side}',name=f'{level}{side}',polygon=poly,elevation=z,height=h,story=level))
    return Document(id='stacked',name='Stacked geometry regression',rooms=rooms,variants=[Variant(id='insulation',name='Izolace',wall_insulation_mm=160)])


def test_stacked_floor_boundaries_are_reciprocal_and_walls_do_not_cross_levels(tmp_path):
    doc=stack();assert validate(doc)['valid']
    p,_=epjson(doc);surfaces=p['BuildingSurface:Detailed']
    assert len(p['Zone'])==4
    assert surfaces['l0a_roof']['surface_type']=='Ceiling'
    assert surfaces['l0a_roof']['outside_boundary_condition_object']=='l1a_floor'
    assert surfaces['l1a_floor']['outside_boundary_condition_object']=='l0a_roof'
    assert surfaces['l0a_floor']['outside_boundary_condition']=='Ground'
    assert surfaces['l1a_roof']['outside_boundary_condition']=='Outdoors'
    for name,s in surfaces.items():
        if s['outside_boundary_condition']=='Surface':
            peer=surfaces[s['outside_boundary_condition_object']]
            assert peer['outside_boundary_condition_object']==name
            assert {tuple(v.values()) for v in s['vertices']}=={tuple(v.values()) for v in peer['vertices']}
    path=tmp_path/'stacked.ifc';export_ifc(doc,path);f=ifcopenshell.open(path)
    assert len(f.by_type('IfcBuildingStorey'))==2
    assert len(f.by_type('IfcSlab'))==6  # floor, intermediate slab, roof per column
    assert len(f.by_type('IfcWall'))==14  # no wall reused on another level


def test_partial_vertical_coverage_and_wrong_story_overlap_are_rejected():
    doc=stack();doc.rooms=doc.rooms[:2]+[Room(id='upper',name='Partial',polygon=[(0,0),(10,0),(10,8),(0,8)],elevation=3,height=4)]
    report=validate(doc)
    assert not report['valid'] and any('shodné půdorysy' in e['message'] for e in report['errors'])
    doc=stack();doc.rooms[2].elevation=1
    assert not validate(doc)['valid']


def test_oblique_wall_endpoints_exactly_close_floor_and_ceiling():
    doc=Document(id='closed',name='Oblique endpoint regression',rooms=[Room(id='zone',name='Zone',polygon=[(0,0),(43.252480822896,0),(39.252480822896,4),(4,4)],height=5)])
    p,_=epjson(doc);edges=Counter()
    for surface in p['BuildingSurface:Detailed'].values():
        v=[tuple(q.values()) for q in surface['vertices']]
        for a,b in zip(v,v[1:]+v[:1]):edges[tuple(sorted((a,b)))]+=1
    assert all(n==2 for n in edges.values())


def test_real_energyplus_annual_multilevel_run(tmp_path,monkeypatch):
    if not binary().is_file() or not weather_catalog():pytest.skip('Native EnergyPlus/weather unavailable')
    monkeypatch.setattr(store,'DATA',tmp_path);monkeypatch.setattr(energy,'DATA',tmp_path);store.init()
    doc=stack();job=store.new_job(doc.id,'simulation',1);job['test_mode']=True;compare(job,doc)
    assert job['status']=='complete',job['error']
    assert job['result']['test_mode']
    base,variant=job['result']['variants']
    assert 0<variant['heating_kwh']<base['heating_kwh']
    assert len(base['monthly'])==12 and base['weather_sha256']==variant['weather_sha256']
    baseline=json.loads((tmp_path/'runs'/job['id']/'baseline/input.epJSON').read_text())
    variant=json.loads((tmp_path/'runs'/job['id']/'insulation/input.epJSON').read_text())
    assert baseline['BuildingSurface:Detailed']==variant['BuildingSurface:Detailed']
