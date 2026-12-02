import copy,hashlib
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from backend import store,scan_thermal as st,scan_assembly as sa,glb_structure,thermal_zoning,zone_editing
from backend.app import app
from backend.models import Document,Room
from test_glb_structure import fixture


def project(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init();c=TestClient(app,base_url='http://127.0.0.1:8765')
    d=Document.model_validate(c.post('/api/projects',json={'name':'Synthetic registered scans','demo':False}).json());sources=[]
    for j,aid in enumerate(['a','b']):
        path=store.DATA/'evidence'/d.id/aid/'scan.glb';path.parent.mkdir(parents=True);fixture(path,door=True,window=True)
        d.evidence.append(dict(id=aid,filename='scan.glb',kind='mesh',sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        info=sa.inspect(d,aid);info['placement']=sa.resolved(sa.Placement(asset_id=aid,basis='estimated',note='Synthetic fixed-scale source pose',translation=(-10+4*j,0,0)));sources.append(info)
    d.scan_assembly=dict(asset_id='combined',sources=sources);d.rooms=[Room(id='reference',name='Exterior reference',polygon=[(0,0),(8,0),(8,5),(0,5)],height=3)]
    _,p=sa.source(d,'a');_,parts=glb_structure.geometry(p);w=copy.deepcopy(next(p for p in parts if p['name']=='Window0'));w['vertices']=(w['vertices']+[-10,0,0]).tolist();w['faces']=w['faces'].tolist();w.update(id='photo-window',kind='window',source_ids=['photo'],provenance='inferred',room_ids=['reference'],color='#789abc',details={},closure={})
    d.evidence.append(dict(id='photo',filename='source.png',kind='photo',sha256='synthetic-test-only'));d.building=dict(parts=[w],apertures=[dict(id='photo-window')],status='draft',input_rooms=[r.model_dump(mode='json') for r in d.rooms],footprint=d.rooms[0].polygon,envelope_closure=dict(volume_m3=120))
    d=store.save(d,expected=d.revision)
    req=st.Request(revision=d.revision,scans=[st.Scan(asset_id=aid,name='Room '+aid,story=0,height_m=3,note='Synthetic known ceiling; no real thermal-regime claim') for aid in ['a','b']],photo_links=[st.PhotoLink(asset_id='a',part_name='Window0',building_part_id='photo-window',note='Synthetic explicit identity; original photographic estimate remains provenance.')],note='Synthetic source ordering and height assumptions; preserve all originals.')
    return d,req,c


def test_canonical_window_cuts_wall_and_has_same_thermal_identity(tmp_path,monkeypatch):
    d,req,c=project(tmp_path,monkeypatch);before=d.model_dump(mode='json');result=st.preview(d,req);draft=Document.model_validate(result['preview_document'])
    assert d.model_dump(mode='json')==before and result['preview_sha256']==st.preview(d,req)['preview_sha256']
    windows=[o for o in result['report']['canonical_openings'] if o['kind']=='window'];assert len(windows)==2
    linked=next(o for o in windows if o['asset_id']=='a');assert linked['source_ids']==['a','photo'] and len(linked['photo_links'])==1
    assert len({o['id'] for o in windows})==2 and 'photo-window' not in {p['id'] for p in draft.building['parts']}
    thermal_ids={o.id for r in draft.thermal_zones for o in r.openings}
    for o in windows:
        assert o['physical_part_ids'] and set(o['thermal_opening_ids'])<=thermal_ids
        glass=[p for p in draft.building['parts'] if p['id'] in o['physical_part_ids']]
        assert all(p['details']['canonical_opening_id']==o['id'] for p in glass)
        assert sum(p['closure']['volume_m3']/.036 for p in glass)==pytest.approx(o['width']*o['height'],abs=1e-5)
        walls=[p for p in draft.building['parts'] if o['id'] in p['details'].get('opening_ids',[])]
        assert walls and all(p['details']['profile_area_after_m2']<p['details']['profile_area_before_m2'] for p in walls)
        assert all(p['closure']['volume_m3']/req.wall_thickness_m==pytest.approx(p['details']['profile_area_after_m2'],abs=1e-5) for p in walls)
    assert thermal_zoning.current(draft)
    changed=draft.model_copy(deep=True);changed.scan_assembly['sources'][0]['placement']['translation'][0]+=.1;assert not thermal_zoning.current(changed)
    assert draft.rooms==d.rooms and draft.model_dump(mode='json')['scan_assembly']==before['scan_assembly']


def test_api_exact_preview_guard_reversible_building_and_zone_merge(tmp_path,monkeypatch):
    d,req,c=project(tmp_path,monkeypatch);url=f'/api/projects/{d.id}/scan-thermal'
    assert c.get(url+'/schema').status_code==200
    response=c.post(url+'/preview',json=req.model_dump(mode='json'));assert response.status_code==200,response.text
    result=response.json();assert store.get(d.id).revision==d.revision
    bad=c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':'wrong'});assert bad.status_code==422 and store.get(d.id).revision==d.revision
    saved=c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':result['preview_sha256']});assert saved.status_code==200,saved.text
    after=Document.model_validate(saved.json());assert after.revision==d.revision+1 and after.approved_revision is None
    assert after.zoning['source_building']==d.model_dump(mode='json')['building'] and after.rooms==d.rooms
    merged=zone_editing.merge(after,[r.id for r in after.thermal_zones],'Shared test zone','Synthetic same-temperature adjoining rooms')
    assert len(merged.thermal_zones)==1 and merged.building==after.building
    restored=zone_editing.split(merged,merged.thermal_zones[0].id)
    assert len(restored.thermal_zones)==len(after.thermal_zones) and restored.building==after.building
    assert st.preview(after,req.model_copy(update={'revision':after.revision}))['preview_sha256']==result['preview_sha256']
    assert c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':result['preview_sha256']}).status_code==409
    for aid in ['a','b']:sa.source(after,aid)
    reset=c.post(f'/api/projects/{d.id}/thermal-zoning/reset',json={'revision':after.revision});assert reset.status_code==200,reset.text
    assert reset.json()['building']==d.model_dump(mode='json')['building'] and reset.json()['thermal_zones'] is None


def test_duplicate_photo_opening_and_missing_scan_are_rejected(tmp_path,monkeypatch):
    d,req,c=project(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='znovu'):st.preview(d,req.model_copy(update={'photo_only_ids':['photo-window']}))
    with pytest.raises(ValueError,match='právě všechny'):st.preview(d,req.model_copy(update={'scans':req.scans[:1]}))


def test_nearby_parallel_room_wall_does_not_duplicate_window(tmp_path,monkeypatch):
    d,req,_=project(tmp_path,monkeypatch)
    d.scan_assembly['sources'][1]['placement']['translation']=[-10,5.2,0]
    result=st.preview(d,req)
    windows=[o for o in result['report']['canonical_openings'] if o['kind']=='window']
    assert len(windows)==2
    for o in windows:
        assert o['physical_area_m2']==pytest.approx(o['measured_area_m2'],abs=1e-5)
        assert len(o['physical_part_ids'])==1
    with pytest.raises(ValueError,match='revizí'):st.preview(d,req.model_copy(update={'revision':d.revision+1}))
