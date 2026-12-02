import copy,hashlib,json
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import scan_assembly as assembly,store,glb_structure
from backend.models import Document,Room
from backend.app import app
from test_glb_structure import fixture


def test_lossless_scene_merge_preserves_node_geometry_faces_and_rigid_scale(tmp_path):
    a=tmp_path/'a.glb';b=tmp_path/'b.glb';fixture(a);fixture(b)
    _,old=glb_structure.geometry(a);out=tmp_path/'combined.glb'
    placements=[dict(asset_id='a',rotation_deg=0,translation=[0,0,0]),dict(asset_id='b',rotation_deg=90,translation=[20,5,3])]
    out.write_bytes(assembly.combine([a,b],placements));_,parts=glb_structure.geometry(out)
    assert len(parts)==2*len(old)
    for source,first,second in zip(old,parts[:len(old)],parts[len(old):]):
        assert np.array_equal(first['vertices'],source['vertices'])
        assert np.array_equal(second['faces'],source['faces'])
        v=source['vertices'];expected=np.c_[-v[:,1]+20,v[:,0]+5,v[:,2]+3]
        assert np.allclose(second['vertices'],expected)
    assert a.read_bytes()==b.read_bytes()


def test_fixed_scale_registration_recovers_known_pose_and_rejects_stretch():
    points=np.array([[0,0,0],[4,0,0],[0,3,2]],float);target=np.c_[-points[:,1]+5,points[:,0]+7,points[:,2]+3]
    p=assembly.Placement(asset_id='a',basis='control-points',source_points=points.tolist(),target_points=target.tolist());r=assembly.resolved(p)
    assert r['scale']==1 and r['rotation_deg']==pytest.approx(90) and r['translation']==pytest.approx([5,7,3]) and r['rmse_m']<1e-12
    with pytest.raises(ValueError,match='RMSE'):assembly.resolved(p.model_copy(update={'target_points':(target*1.5).tolist()}))
    with pytest.raises(ValueError,match='nekolineární'):assembly.resolved(p.model_copy(update={'source_points':[[0,0,0]]*3}))
    with pytest.raises(ValueError,match='nejistotu'):assembly.resolved(assembly.Placement(asset_id='x',basis='estimated'))


def test_api_preview_apply_guard_originals_and_exterior_candidates(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data')
    store.init();c=TestClient(app,base_url='http://127.0.0.1:8765')
    d=c.post('/api/projects',json={'name':'Scans','demo':False}).json();pid=d['id'];path=tmp_path/'source.glb';fixture(path);raw=path.read_bytes()
    for name in ['a.glb','b.glb']:
        response=c.post(f'/api/projects/{pid}/assets',files=[('files',(name,raw,'model/gltf-binary'))]);assert response.status_code==200,response.text
        d=response.json()
    info=c.get(f'/api/projects/{pid}/scan-assembly').json();assert len(info['sources'])==2
    ids=[s['asset_id'] for s in info['sources']];placements=[dict(asset_id=i) for i in ids]
    recipe=dict(revision=d['revision'],placements=placements)
    preview=c.post(f'/api/projects/{pid}/scan-assembly/preview',json=recipe).json();assert not preview['all_registered'];assert c.get(preview['preview_url']).content[:4]==b'glTF'
    assert store.get(pid).revision==d['revision']
    response=c.post(f'/api/projects/{pid}/scan-assembly/apply',json={**recipe,'preview_sha256':preview['preview_sha256']});assert response.status_code==422,response.text
    placements=[dict(asset_id=i,basis='estimated',note='Synthetic known test layout; not a measured building',translation=[j*7,0,0]) for j,i in enumerate(ids)];recipe['placements']=placements
    preview=c.post(f'/api/projects/{pid}/scan-assembly/preview',json=recipe).json()
    bad=c.post(f'/api/projects/{pid}/scan-assembly/apply',json={**recipe,'preview_sha256':'wrong'});assert bad.status_code==422
    response=c.post(f'/api/projects/{pid}/scan-assembly/apply',json={**recipe,'preview_sha256':preview['preview_sha256']});assert response.status_code==200,response.text
    final=response.json();assert final['revision']==d['revision']+1 and final['approved_revision'] is None and final['rooms']==d['rooms']
    assert final['scan_assembly']['position_estimates']==2
    for i in ids:assert c.get(f'/api/projects/{pid}/assets/{i}').content==raw
    assert c.post(f'/api/projects/{pid}/scan-assembly/apply',json={**recipe,'preview_sha256':preview['preview_sha256']}).status_code==409

def test_exterior_fit_remains_ambiguous_and_preserves_source(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);d=Document(id='candidate',name='Candidate',rooms=[Room(id='r',name='Envelope',polygon=[(0,0),(15,0),(15,10),(0,10)],height=3)])
    p=tmp_path/'evidence/candidate/source/a.glb';p.parent.mkdir(parents=True);fixture(p);d.evidence=[dict(id='source',filename='a.glb',sha256=hashlib.sha256(p.read_bytes()).hexdigest(),kind='mesh')];before=d.model_dump()
    result=assembly.candidates(d,'source');assert result['ambiguous'] and result['does_not_establish_storey']
    assert len(result['candidates'])==4 and all(p['basis']=='estimated' for p in result['candidates'])
    assert d.model_dump()==before


def test_layout_hypothesis_is_repeatable_and_keeps_uncertainty(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    d=Document(id='layout',name='Layout',rooms=[Room(id='r',name='Envelope',polygon=[(-2,-2),(18,-2),(18,14),(-2,14)],height=3)])
    for asset_id in ['anchor','moving']:
        p=tmp_path/'evidence/layout'/asset_id/'a.glb';p.parent.mkdir(parents=True);fixture(p)
        d.evidence.append(dict(id=asset_id,filename='a.glb',sha256=hashlib.sha256(p.read_bytes()).hexdigest(),kind='mesh'))
    floor=assembly.inspect(d,'anchor')['floor_z_m']
    req=assembly.LayoutRequest(revision=d.revision,anchor=assembly.Placement(asset_id='anchor',basis='estimated',note='Explicit synthetic anchor; no real building',translation=(0,0,-floor)),moving_asset_ids=['moving'],floor_elevation_m=0,note='Explicit synthetic shared floor hypothesis, no feature correspondence.')
    before=d.model_dump();a=assembly.layout_candidates(d,req);b=assembly.layout_candidates(d,req)
    assert a==b and a['ambiguous'] and not a['physical_registration_established']
    assert a['candidates'][0]['outside_m2']<.01 and a['candidates'][0]['same_storey_overlap_m2']<.01
    assert all(p['basis']=='estimated' for p in a['candidates'][0]['placements'])
    assert d.model_dump()==before
    with pytest.raises(ValueError,match='revizí'):assembly.layout_candidates(d,req.model_copy(update={'revision':d.revision+1}))
    with pytest.raises(ValueError,match='výškově'):assembly.layout_candidates(d,req.model_copy(update={'floor_elevation_m':10}))


def test_named_opening_and_floor_shape_resolve_front_back_without_rescaling(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    d=Document(id='openings',name='Opening fit',rooms=[Room(id='r',name='Envelope',polygon=[(0,0),(8,0),(8,6),(0,6)],height=3)])
    path=tmp_path/'evidence/openings/source/a.glb';path.parent.mkdir(parents=True);fixture(path,door=True)
    d.evidence=[dict(id='source',filename='a.glb',sha256=hashlib.sha256(path.read_bytes()).hexdigest(),kind='mesh')]
    _,parts=glb_structure.geometry(path);door=copy.deepcopy(next(p for p in parts if p['name']=='Door0'));door['vertices']=(door['vertices']+[-10,.5,0]).tolist();door['faces']=door['faces'].tolist();door.update(id='front-entry',kind='door',provenance='inferred',source_ids=['photo']);d.building={'parts':[door]}
    matches=[assembly.OpeningMatch(source_name='Door0',target=assembly.OpeningReference(building_part_id='front-entry'),note='Inspected synthetic front entry; exterior location is a photographic estimate.')]
    req=assembly.OpeningFitRequest(revision=d.revision,asset_id='source',matches=matches,floor_elevation_m=0,note='Explicit synthetic floor and opening identity; no dimension changes.')
    before=d.model_dump();result=assembly.fit_openings(d,req);best=result['candidates'][0]
    assert best['opening_constraints_passed'] and best['outline_passed']
    assert abs(best['placement']['rotation_deg'])<1e-5
    assert best['opening_checks'][0]['center_error_m']<.02
    assert best['placement']['basis']=='estimated' and result['scale_preserved']
    opposite=next(c for c in result['candidates'] if abs(abs(c['placement']['rotation_deg'])-180)<1e-5)
    assert opposite['opening_constraints_passed'] and not opposite['outline_passed']
    good=assembly.Placement.model_validate(best['placement']);other=assembly.Placement(asset_id='other')
    second=tmp_path/'evidence/openings/other/a.glb';second.parent.mkdir(parents=True);second.write_bytes(path.read_bytes());d.evidence.append(dict(id='other',filename='a.glb',sha256=d.evidence[0]['sha256'],kind='mesh'))
    preview=assembly.preview(d,assembly.Request(revision=d.revision,placements=[good,other]));assert preview['opening_constraints_passed'] and preview['opening_checks']
    bad=good.model_copy(update={'rotation_deg':180})
    assert not assembly.preview(d,assembly.Request(revision=d.revision,placements=[bad,other]))['opening_constraints_passed']
    reversed_at_same_door=assembly.Placement.model_validate(opposite['placement'])
    rejected=assembly.preview(d,assembly.Request(revision=d.revision,placements=[reversed_at_same_door,other]))
    assert rejected['opening_checks'][0]['center_error_m']<.1 and not rejected['opening_constraints_passed']
    assert not rejected['opening_outline_checks'][0]['passed']
    assert d.rooms==Document.model_validate(before).rooms
    assert path.read_bytes()==second.read_bytes()
    with pytest.raises(ValueError,match='revizí'):assembly.fit_openings(d,req.model_copy(update={'revision':d.revision+1}))
    with pytest.raises(ValueError,match='jednoznačný'):assembly.fit_openings(d,req.model_copy(update={'matches':[assembly.OpeningMatch(source_name='Missing',target=matches[0].target,note='Explicit invalid test reference')]}))


def test_opening_source_targets_require_real_registered_identity(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    d=Document(id='refs',name='References')
    for aid in ['a','b']:
        path=tmp_path/'evidence/refs'/aid/'a.glb';path.parent.mkdir(parents=True);fixture(path,door=True);d.evidence.append(dict(id=aid,filename='a.glb',sha256=hashlib.sha256(path.read_bytes()).hexdigest(),kind='mesh'))
    ref=assembly.OpeningReference(asset_id='b',part_name='Door0')
    with pytest.raises(ValueError,match='určenou polohu'):assembly._target_opening(d,ref,{})
    poses=assembly._poses(d,[assembly.Placement(asset_id='b',basis='estimated',note='Explicit synthetic target pose',translation=(-10,1,0))]);feature=assembly._target_opening(d,ref,poses)
    assert feature['center'][0]==pytest.approx(.05,abs=1e-5) and feature['center'][1]==pytest.approx(3.5)
    inventory=assembly.opening_inventory(d);assert len(inventory['sources'])==2 and inventory['sources'][0]['openings'][0]['source_sha256']==d.evidence[0]['sha256']
    with pytest.raises(ValueError,match='vlastním'):assembly._opening_checks(d,'b',poses['b'],[assembly.OpeningMatch(source_name='Door0',target=ref,note='Invalid self reference test')],poses)
