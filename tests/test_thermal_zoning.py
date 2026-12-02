import copy
import json
import subprocess
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from backend.models import Document,Room,Opening
from backend import thermal_zoning as z,store,energy
from backend.geometry import validate,segments,horizontal_faces,area
from backend.ifc import export_ifc
from backend.app import app


def wall(rid,index,a,b):
    return dict(room_id=rid,kind='wall',source_identifier=f'{rid}-wall-{index}',vertices=[[*a,0.],[*b,0.],[*b,3.],[*a,3.]])


def fixture(lines,upper=None):
    room=Room(id='room-1',name='Floor',polygon=[(0,0),(8,0),(8,6),(0,6)],height=3,elevation=0,story=0,origin='roomplan',source_ids=['source'])
    room.openings=[Opening(id='window-left',wall=0,offset=1,width=1,height=1),Opening(id='window-right',wall=0,offset=6,width=1,height=1)]
    surfaces=[wall(room.id,i,a,b) for i,(a,b) in enumerate(lines)]
    rooms=[room]
    if upper is not None:
        other=room.model_copy(deep=True);other.id='room-2';other.story=1;other.elevation=3.;other.openings=[];rooms.append(other)
        for i,(a,b) in enumerate(upper):
            surface=wall(other.id,i,a,b);surface['vertices']=[[x,y,v+3] for x,y,v in surface['vertices']];surfaces.append(surface)
    return Document(id='partitions',name='Partition test',rooms=rooms,reconstruction=dict(roomplan_report=dict(source_surfaces=surfaces,interior_features=[],issues=[],scans=[])))


def apply_preview(doc,**kwargs):
    return Document.model_validate(z.preview(doc,**kwargs)['preview_document'])


def test_four_closed_partitions_form_a_room_and_surrounding_space_with_hole():
    d=fixture([((2,2),(4,2)),((4,2),(4,4)),((4,4),(2,4)),((2,4),(2,2))]);before=d.model_dump()
    result=apply_preview(d,infer_doorways=False)
    assert d.model_dump()==before
    assert len(result.thermal_zones)==2
    assert sorted(area(r) for r in result.thermal_zones)==[4,44]
    assert sum(len(r.holes) for r in result.thermal_zones)==1
    assert validate(result)['valid'],validate(result)
    assert len([f for f in segments(result) if f['adjacent']])==8


def test_small_gap_is_reported_and_dangling_wall_does_not_invent_a_room():
    d=fixture([((4,0),(4,5.92))]);result=apply_preview(d,infer_doorways=False)
    assert len(result.thermal_zones)==2 and sum(area(r) for r in result.thermal_zones)==48
    assert max(c['distance_m'] for c in result.zoning['floors'][0]['corrections'])==pytest.approx(.08)
    d=fixture([((4,0),(4,3))]);assert len(apply_preview(d,infer_doorways=False).thermal_zones)==1


def test_larger_gap_requires_decision_and_can_be_open_air_or_omitted():
    d=fixture([((4,0),(4,2.5)),((4,3.4),(4,6))]);draft=apply_preview(d)
    assert len(draft.thermal_zones)==2
    assert not validate(draft)['valid']
    gid=draft.zoning['virtual_boundaries'][0]['id']
    air=apply_preview(d,boundary_decisions={gid:'air'});assert validate(air)['valid'],validate(air)
    ep,_=energy.epjson(air,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert ep['Construction:AirBoundary']['open-passage']['air_exchange_method']=='SimpleMixing'
    assert sum(f.get('air_boundary',False) for f in segments(air))==2
    omitted=apply_preview(d,boundary_decisions={gid:'omit'})
    assert len(omitted.thermal_zones)==1 and validate(omitted)['valid']


def test_opening_crossing_a_room_junction_is_split_without_losing_area():
    d=fixture([((4,0),(4,6)),((4,3),(8,3))])
    d.reconstruction['roomplan_report']['interior_features']=[dict(id='door',room_id='room-1',kind='door',height_m=2.,width_m=1.,parent_identifier='room-1-wall-0',vertices=[[4,2.5,0],[4,3.5,0],[4,3.5,2],[4,2.5,2]])]
    result=apply_preview(d,infer_doorways=False)
    assert not result.zoning['unresolved_openings']
    assert validate(result)['valid'],validate(result)
    doors=[o for r in result.thermal_zones for o in r.openings if o.kind=='door']
    assert len(doors)==2 and sum(o.width*o.height for o in doors)==pytest.approx(2.)
    assert len([o for f in segments(result) for o in f['openings'] if o.kind=='door'])==4


def test_different_room_layouts_across_storeys_have_reciprocal_horizontal_faces():
    d=apply_preview(fixture([((4,0),(4,6))],upper=[((0,3),(8,3))]),infer_doorways=False)
    assert len(d.thermal_zones)==4 and validate(d)['valid'],validate(d)
    faces=horizontal_faces(d);by_id={f['id']:f for f in faces}
    for f in faces:
        if f['adjacent']:
            p=by_id[f['adjacent']];assert p['adjacent']==f['id']
            assert set(map(tuple,f['vertices']))==set(map(tuple,p['vertices']))
    assert sum(Polygon([v[:2] for v in f['vertices']]).area for f in faces if f['boundary']=='Surface' and f['kind']=='Ceiling')==48


def test_source_geometry_change_invalidates_derived_zones():
    d=apply_preview(fixture([((4,0),(4,6))]),infer_doorways=False);assert z.current(d)
    d.reconstruction['roomplan_report']['source_surfaces'][0]['vertices'][0][0]+=.1
    assert not z.current(d)
    assert any('zastaralé' in e['message'] for e in validate(d)['errors'])


def test_api_preview_is_read_only_and_apply_preserves_source_building_and_context(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=fixture([((4,0),(4,6))]);d=store.save(d)
    client=TestClient(app,base_url='http://127.0.0.1:8765');body=dict(revision=d.revision,infer_doorways=False)
    r=client.post(f'/api/projects/{d.id}/thermal-zoning/preview',json=body);assert r.status_code==200,r.text
    assert store.get(d.id).thermal_zones is None
    r=client.post(f'/api/projects/{d.id}/thermal-zoning/apply',json=body);assert r.status_code==200,r.text
    current=store.get(d.id);assert current.rooms==d.rooms and current.evidence==d.evidence
    assert current.building==d.building and current.site_context==d.site_context and current.approved_revision is None
    assert client.post(f'/api/projects/{d.id}/thermal-zoning/apply',json=body).status_code==409


def test_ifc_exports_spaces_with_holes_and_partial_storey_slabs(tmp_path):
    import ifcopenshell,ifcopenshell.validate
    d=apply_preview(fixture([((2,2),(4,2)),((4,2),(4,4)),((4,4),(2,4)),((2,4),(2,2))]),infer_doorways=False)
    path=tmp_path/'zones.ifc';export_ifc(d,path);f=ifcopenshell.open(path)
    assert len(f.by_type('IfcSpace'))==2
    logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(f,logger)
    assert not [s for s in logger.statements if s['level']=='error']


@pytest.mark.parametrize('layout',['storeys','enclosed-room','open-passage'])
def test_energyplus_accepts_partitioned_storeys(tmp_path,layout):
    if not energy.binary().exists():pytest.skip('EnergyPlus not installed')
    if layout=='storeys':d=apply_preview(fixture([((4,0),(4,6))],upper=[((0,3),(8,3))]),infer_doorways=False)
    elif layout=='enclosed-room':d=apply_preview(fixture([((2,2),(4,2)),((4,2),(4,4)),((4,4),(2,4)),((2,4),(2,2))]),infer_doorways=False)
    else:
        source=fixture([((4,0),(4,2.5)),((4,3.4),(4,6))]);proposal=z.preview(source)
        d=apply_preview(source,boundary_decisions={g['id']:'air' for g in proposal['report']['virtual_boundaries']})
    try:ep,weather=energy.epjson(d)
    except ValueError as e:pytest.skip(str(e))
    ep['RunPeriod']['annual'].update(begin_month=10,begin_day_of_month=15,end_month=10,end_day_of_month=15)
    p=tmp_path/'input.epJSON';p.write_text(json.dumps(ep))
    r=subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(tmp_path),str(p)],capture_output=True,text=True,timeout=60)
    assert r.returncode==0,(tmp_path/'eplusout.err').read_text()[-6000:]
