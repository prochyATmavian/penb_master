import copy
import json
import os
import subprocess
import sys
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import building_completion as b, site_context as s, store, energy
from backend.app import app, CompletionParameters
from backend.models import Document, Room, Opening, demo_document


def fixture(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    d=Document(id='test-house',name='House',rooms=[Room(id='r',name='Room',polygon=[(0,0),(6,0),(6,10),(0,10)],height=3,
        openings=[Opening(id='w',wall=0,offset=2,width=2,height=1,sill=1)])],evidence=[dict(id='photo',kind='photo',sha256='test',filename='photo.jpg')])
    d=b.bind_photos(d,[dict(asset_id='photo',part_ids=['roof','terrain'])])
    p=CompletionParameters(roof_eave_z=3.1,terrain=dict(enabled=True,front_facade='facade-front',front_z=0,back_z=0,margin_m=2.5)).model_dump()
    d=b.save_recipe(d,p,[dict(part_id=k,source_ids=['photo'],observation='Test evidence',uncertainty='Assumed fixture') for k in ['roof','terrain']],'test');d.building=b.build(d)
    bid=str(uuid4());out=s.folder(bid);out.mkdir(parents=True);x,y=-596217.,-1148167.
    extent=dict(xmin=x-30,xmax=x+30,ymin=y-30,ymax=y+30)
    a=np.full((30,30),450,dtype=np.float32)
    for name in ['dmr5g','dmp']:np.savez_compressed(out/(name+'.npz'),heights_bpv_m=a,valid=np.ones(a.shape,dtype=bool))
    Image.new('RGB',(1200,1200),'green').save(out/'ortho.png')
    points=[[v[0]+x,v[1]+y] for v in d.building['footprint']]
    buildings=[dict(id='own',name='Own',polygon=points,holes=[],area_m2=70),dict(id='neighbor',name='Neighbor',polygon=[[p[0]-6.5,p[1]] for p in points],holes=[],area_m2=70)]
    (out/'buildings.json').write_text(json.dumps(buildings))
    m=dict(bundle_id=bid,origin=dict(x=x,y=y),radius_m=30,datasets={k:dict(extent=extent) for k in ['terrain','surface']},files_sha256={p.name:s.sha(p) for p in out.iterdir()})
    (out/'manifest.json').write_text(json.dumps(m))
    return d,bid


def test_clipped_dmr_is_a_continuous_height_field_without_vertical_slivers(tmp_path,monkeypatch):
    d,bid=fixture(tmp_path,monkeypatch);registration=s.preview(d,bid,'own')['registration'];d.building['terrain']['enabled']=False
    out=s.folder(bid);yy,xx=np.mgrid[:30,:30];height=(450+.015*xx**2+.025*yy**2).astype(np.float32)
    np.savez_compressed(out/'dmr5g.npz',heights_bpv_m=height,valid=np.ones(height.shape,dtype=bool))
    manifest=json.loads((out/'manifest.json').read_text());manifest['files_sha256']['dmr5g.npz']=s.sha(out/'dmr5g.npz');(out/'manifest.json').write_text(json.dumps(manifest))
    scene=s.compile_scene(d,out,manifest,json.loads((out/'buildings.json').read_text()),'own',registration)
    terrain=next(p for p in scene['parts'] if p['id']=='map-terrain');v=np.asarray(terrain['vertices']);tri=v[np.asarray(terrain['faces'])]
    normals=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    assert all(abs(normals[:,2])>1e-4*np.linalg.norm(normals,axis=1))
    from shapely.geometry import Polygon
    footprint=s.footprint_geometry(d)
    assert max(Polygon(q[:,:2]).intersection(footprint).area for q in tri)<1e-7
    assert 'source-triangle-plane-2' in terrain['interpolation']


def test_registration_preserves_scale_sources_and_attached_neighbor(tmp_path,monkeypatch):
    d,bid=fixture(tmp_path,monkeypatch);original=d.model_dump()
    p=s.preview(d,bid,'own',0)
    assert d.model_dump()==original
    assert p['registration']['scale']==1
    assert p['registration']['rmse_m']<.01
    assert p['scene']['neighbors']==1
    assert 'own' not in [part['id'] for part in p['scene']['parts']]
    assert 'neighbor' in [part['id'] for part in p['scene']['parts']]
    applied=s.apply(d,p)
    assert applied.rooms==d.rooms and applied.evidence==d.evidence
    assert applied.approved_revision is None
    assert s.scene_data(applied)==p['scene']
    applied.rooms[0].height+=.1
    assert not s.state(applied)['current']
    with pytest.raises(ValueError,match='zastaralé'):s.scene_data(applied)


def test_registration_rejects_wrong_points_and_tampered_sources(tmp_path,monkeypatch):
    d,bid=fixture(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='Odchylka'):
        s.preview(d,bid,'own',0,source_points=[[0,0],[1,0],[0,1]],target_points=[[-596217,-1148167],[-596200,-1148167],[-596217,-1148150]])
    (s.folder(bid)/'ortho.png').write_bytes(b'changed')
    with pytest.raises(ValueError,match='hash'):s.preview(d,bid,'own',0)
    with pytest.raises(ValueError,match='ID'):s.folder('../../escape')


def test_solar_clock_handles_prague_dst_and_north():
    noon=s.solar(49.3,16.6,'2026-03-20',12)
    assert 38<noon['altitude_deg']<43
    assert 170<noon['azimuth_deg']<190
    assert s.solar(49.3,16.6,'2026-06-21',12)['utc'].endswith('10:00:00+00:00')
    assert s.solar(49.3,16.6,'2026-12-21',12)['utc'].endswith('11:00:00+00:00')
    assert s.solar(49.3,16.6,'2026-06-21',8)['enu'][0]>0
    assert s.solar(49.3,16.6,'2026-06-21',18)['enu'][0]<0


def test_ray_preview_changes_when_real_occluder_hidden(monkeypatch):
    glass=dict(id='w',name='Glass',kind='window',vertices=[[2,0,1],[4,0,1],[4,0,2],[2,0,2]],faces=[[0,1,2],[0,2,3]],details=dict(part_id='front'))
    facade=dict(id='front',kind='facade',vertices=[],faces=[],details=dict(a=[0,0],b=[6,0]))
    occluder=dict(id='neighbor',kind='neighbor',vertices=[[0,-3,0],[6,-3,0],[6,-3,10],[0,-3,10]],faces=[[0,1,2],[0,2,3]])
    d=Document(id='rays',name='Test',building=dict(parts=[glass,facade]))
    monkeypatch.setattr(s,'scene_data',lambda d:dict(parts=[occluder]))
    monkeypatch.setattr(s,'sun',lambda *args:dict(direction_scan=[0,-2**-.5,2**-.5]))
    blocked=s.shade(d,'2026-06-21',12)
    clear=s.shade(d,'2026-06-21',12,include_neighbors=False)
    assert blocked['windows'][0]['sunlit_fraction']==0
    assert clear['windows'][0]['sunlit_fraction']==1


def test_http_conflict_and_apply_recomputes_proposal(tmp_path,monkeypatch):
    d,bid=fixture(tmp_path,monkeypatch);store.init();d=store.save(d)
    c=TestClient(app,base_url='http://127.0.0.1:8765');body=dict(revision=d.revision,bundle_id=bid,target_id='own',front_edge=0)
    bad=c.post(f'/api/projects/{d.id}/context/apply',json={**body,'revision':0})
    assert bad.status_code==409
    result=c.post(f'/api/projects/{d.id}/context/apply',json=body)
    assert result.status_code==200,result.text
    current=store.get(d.id);assert current.revision==d.revision+1
    assert c.get(f'/api/projects/{d.id}/context/scene').status_code==200
    assert c.get(f'/api/projects/{d.id}/context/sun?hour=24').status_code==422
    assert current.rooms==d.rooms


def test_energy_export_uses_site_north_location_and_context(monkeypatch):
    d=demo_document('ep');d.site_context=dict(registration=dict(north_deg=23,vertical_offset_bpv_m=453))
    fragment={'Shading:Building:Detailed':{'neighbor':{'vertices':[dict(vertex_x_coordinate=x,vertex_y_coordinate=y,vertex_z_coordinate=z) for x,y,z in [(0,-1,0),(0,-1,4),(4,-1,0)]]}}}
    monkeypatch.setattr(s,'scene_data',lambda d:dict(latitude=49.309,longitude=16.616))
    monkeypatch.setattr(s,'shading_fragment',lambda d:fragment)
    ep,_=energy.epjson(d,resolved_weather=dict(latitude=49.1,longitude=16.7,elevation=240))
    assert ep['Building']['building']['north_axis']==23
    assert ep['Site:Location']['location']['latitude']==49.309
    assert ep['Site:Location']['location']['keep_site_location_information']=='Yes'
    assert ep['Site:Location']['location']['elevation']==453
    assert ep['Shading:Building:Detailed']==fragment['Shading:Building:Detailed']


def test_shading_export_omits_energyplus_degenerate_slivers(monkeypatch):
    part=dict(id='terrain',kind='map-terrain',vertices=[[0,0,0],[6,0,0],[6,.0001,0],[6,6,0]],faces=[[0,1,2],[0,1,3]])
    monkeypatch.setattr(s,'scene_data',lambda d:dict(parts=[part]))
    fragment=s.shading_fragment(Document(id='slivers',name='Test'))
    assert set(fragment['Shading:Building:Detailed'])=={'terrain-1'}


def test_energyplus_accepts_context_fragment(tmp_path,monkeypatch):
    if not energy.binary().exists():pytest.skip('EnergyPlus unavailable')
    d,bid=fixture(tmp_path,monkeypatch);d=s.apply(d,s.preview(d,bid,'own',0))
    try:ep,weather=energy.epjson(d)
    except ValueError as e:pytest.skip(str(e))
    ep['RunPeriod']['annual'].update(begin_month=10,begin_day_of_month=15,end_month=10,end_day_of_month=15)
    out=tmp_path/'energyplus';out.mkdir();p=out/'input.epJSON';p.write_text(json.dumps(ep))
    result=subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(out),str(p)],capture_output=True,text=True,timeout=60)
    assert result.returncode==0,(out/'eplusout.err').read_text()[-6000:]


def test_document_context_uses_irregular_union_dmr_and_keeps_unmodelled_wing(tmp_path,monkeypatch):
    from test_document_building import fixture as drawing_fixture
    from backend import document_building
    _,bid=fixture(tmp_path,monkeypatch)
    doc,recipe=drawing_fixture();doc=document_building.save(doc,recipe);doc.building=b.build(doc)
    out,m,buildings=s.bundle(bid);x,y=m['origin']['x'],m['origin']['y']
    from shapely.geometry import Polygon,box
    own=s.footprint_geometry(doc)
    # Same public feature contains an omitted wing; it must not disappear.
    public=own.union(box(-4,0,0,4))
    buildings=[dict(id='own',name='Own plus unmodelled wing',polygon=[[px+x,py+y] for px,py in list(public.exterior.coords)[:-1]],holes=[])]
    (out/'buildings.json').write_text(json.dumps(buildings))
    heights=np.tile(np.linspace(448,452,30,dtype=np.float32),(30,1))
    np.savez_compressed(out/'dmr5g.npz',heights_bpv_m=heights)
    m['files_sha256']={p.name:s.sha(p) for p in out.iterdir() if p.name!='manifest.json'};(out/'manifest.json').write_text(json.dumps(m))
    source=[[0,0],[10,0],[10,4],[4,4],[4,10],[0,10]];target=[[px+x,py+y] for px,py in source]
    anchor=dict(point=[0,0,0],sample_point=[-2,-2],note='Synthetic entrance floor provisional at nearby DMR level; no survey.')
    before=doc.model_dump()
    with pytest.raises(ValueError,match='kontrolní'):s.preview(doc,bid,'own')
    with pytest.raises(ValueError,match='ground_anchor'):s.preview(doc,bid,'own',source_points=source,target_points=target)
    with pytest.raises(ValueError,match='otevřené'):s.preview(doc,bid,'own',source_points=source,target_points=target,ground_anchor={**anchor,'sample_point':[2,2]})
    p=s.preview(doc,bid,'own',source_points=source,target_points=target,ground_anchor=anchor)
    assert doc.model_dump()==before and own.area==64
    assert p['registration']['height_verified'] is False
    assert p['registration']['ground_anchor']==anchor
    assert p['scene']['neighbors']==1 # retained wing of selected public feature
    assert len(p['scene']['own_footprint_sjtsk'])==6
    terrain=p['scene']['parts'][0]
    assert 'fotograf' not in terrain['name'] and np.ptp(np.array(terrain['vertices'])[:,2])>3
    # No triangle in the cut-out fills the missing corner of the L-shaped model.
    assert any(Polygon([terrain['vertices'][k][:2] for k in face]).contains(__import__('shapely').geometry.Point(7,7)) for face in terrain['faces'])
    applied=s.apply(doc,p)
    from backend.source_data import Ledger,StoredFact
    applied.source_data=Ledger(facts=[StoredFact(id='context-geometry',subject='Synthetic source context',
        property='geometry-context',status='estimated',value='retained context',unit='enum',
        note='Source checklist context retained without claiming measured geometry.',
        source_hashes={},requirement_links=[dict(requirement_id='geometry.audit',role='context')])]).model_dump(mode='json')
    package=tmp_path/'context.zip';s.export_bundle(applied,package)
    import zipfile
    from scripts.replay_context import replay
    unpacked=tmp_path/'unpacked'
    with zipfile.ZipFile(package) as z:z.extractall(unpacked)
    assert replay(unpacked,tmp_path/'reproduced')['geometry_matches']
    # A fresh process cannot borrow already imported modules from this repo.
    isolated=tmp_path/'isolated-replay'
    run=subprocess.run([sys.executable,str(unpacked/'scripts/replay_context.py'),'--bundle',str(unpacked),'--output',str(isolated)],cwd=tmp_path,env={**os.environ,'PYTHONPATH':''},capture_output=True,text=True,timeout=30)
    assert run.returncode==0,run.stderr
    assert json.loads((isolated/'report.json').read_text())['geometry_matches']


def test_document_glass_and_rooflight_have_solar_normals(monkeypatch):
    glass=dict(id='w',name='Glass',kind='window',vertices=[[2,0,1],[4,0,1],[4,0,2],[2,0,2]],faces=[[0,1,2],[0,2,3]],details={})
    light=dict(id='sky',name='Skylight',kind='window',vertices=[[2,2,3],[4,2,3],[4,4,3],[2,4,3]],faces=[[0,1,2],[0,2,3]],details=dict(shape='box approximation'))
    d=Document(id='draw-rays',name='Test',rooms=[Room(id='r',name='Room',polygon=[(0,0),(6,0),(6,6),(0,6)],height=3,openings=[Opening(id='w',wall=0,offset=2,width=2,height=1,sill=1)])],building=dict(parts=[glass,light]))
    monkeypatch.setattr(s,'scene_data',lambda d:dict(parts=[]))
    monkeypatch.setattr(s,'sun',lambda *args:dict(direction_scan=[0,-2**-.5,2**-.5]))
    result=s.shade(d,'2026-06-21',12)
    assert [w['sunlit_fraction'] for w in result['windows']]==[1,1]
    assert not result['skipped_glazing']
