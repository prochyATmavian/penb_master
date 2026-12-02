import copy
import math
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon,box
from backend.models import Document,Room,Opening
from backend import building_completion as b,store
from backend.app import app,CompletionParameters


def fixture():
    rooms=[Room(id=f'room-{i+1}',name=f'Floor {i}',story=i,elevation=i*3.2,polygon=[(0,0),(6,0),(6,10),(0,10)],height=2.7,source_ids=['scan']) for i in range(3)]
    rooms[-1].openings=[Opening(id='calibration-window',wall=1,width=2,height=1,offset=2)]
    return Document(id='isolated',name='Completion fixture',rooms=rooms,evidence=[dict(id='photo',kind='photo',sha256='abc',filename='source.jpg')],reconstruction={'source_ids':['scan']})


def recipe(doc):
    doc=b.bind_photos(doc,[dict(asset_id='photo',part_ids=['roof','facade-front'])])
    return b.save_recipe(doc,CompletionParameters(roof_eave_z=9.1).model_dump(),[dict(part_id='roof',source_ids=['photo'],observation='Visible gable',uncertainty='Unmeasured pitch')],'Codex')


def stairs(doc):
    return [dict(room_id=r.id,identifier=r.id+'-stairs',dimensions=[1.,2.,3.],center=[2.,5.,r.elevation+1.6],axis=[0,1],confidence={'high':{}},source_id='scan') for r in doc.rooms[:-1]]


def test_construction_mesh_preserves_holes_and_is_watertight():
    poly=box(0,0,6,8).difference(box(1,2,2,4));v,f=b.mesh_from_polygon(poly,0,.4)
    report=b.closure(np.asarray(v),f)
    assert report['boundary_edges']==report['nonmanifold_edges']==0
    assert report['volume_m3']==pytest.approx(poly.area*.4)


def test_completion_retains_levels_fills_packages_and_keeps_two_sloping_roofs(monkeypatch):
    doc=recipe(fixture());original=doc.model_dump();monkeypatch.setattr(b,'source_stairs',stairs)
    result=b.build(doc)
    assert doc.model_dump()==original
    assert result['envelope_closure']['boundary_edges']==0
    assert not result['energy_ready']
    assert all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in result['parts'])
    roofs=[p for p in result['parts'] if p['kind']=='roof'];assert len(roofs)==2
    assert all(np.ptp(np.asarray(p['vertices'])[:,2])>.5 for p in roofs)
    assert len([p for p in result['parts'] if p['kind']=='stair'])==2
    for lower,upper,connection in zip(doc.rooms,doc.rooms[1:],result['level_connections']):
        assert connection['from_z']==pytest.approx(lower.elevation+lower.height)
        assert connection['to_z']==upper.elevation and connection['unfilled_gap_m']==0
        stair=next(p for p in result['parts'] if p['id']==f'stair-{lower.id}-{upper.id}')
        assert stair['details']['lower_z']==lower.elevation and stair['details']['upper_z']==upper.elevation


def test_photo_or_geometry_change_invalidates_review_and_build(monkeypatch):
    doc=recipe(fixture());doc.building=b.build(doc)
    assert b.status(doc)['building_current']
    edited=b.bind_photos(doc,[dict(asset_id='photo',part_ids=['roof'])]);assert not b.status(edited)['recipe_current']
    with pytest.raises(ValueError,match='zastaralý'):b.build(edited)
    doc.rooms[0].elevation+=.1;assert not b.status(doc)['building_current']
    with pytest.raises(ValueError,match='zastaralý'):b.build(doc)
    with pytest.raises(ValueError,match='existující'):b.bind_photos(doc,[dict(asset_id='missing',part_ids=['roof'])])


def test_rectified_photo_trace_drives_roof_profile_not_a_fixed_default():
    doc=fixture()
    fit=dict(asset_id='photo',opening_id='calibration-window',window_corners=[[.6,.4],[.4,.4],[.4,.5],[.6,.5]],roof_trace=[[.9,.3],[.5,.15],[.1,.3]])
    result=b.fit_roof_photo(doc,fit)
    assert result['ridge_fraction']==pytest.approx(.5)
    assert result['rise_per_span']==pytest.approx(1.5/8.)
    fit['roof_trace'][1][1]=.1
    assert b.fit_roof_photo(doc,fit)['pitches_deg'][0]>result['pitches_deg'][0]
    fit['window_corners']=[[.5,.5]]*4
    with pytest.raises(ValueError,match='degenerované'):b.fit_roof_photo(doc,fit)


def test_ifc_contains_semantic_roof_stairs_and_source_provenance(tmp_path,monkeypatch):
    import ifcopenshell,ifcopenshell.validate
    doc=recipe(fixture());monkeypatch.setattr(b,'source_stairs',stairs);doc.building=b.build(doc)
    path=tmp_path/'completed.ifc';b.write_ifc(doc,path);f=ifcopenshell.open(path)
    assert len(f.by_type('IfcRoof'))==2 and len(f.by_type('IfcStairFlight'))==2 and len(f.by_type('IfcSlab'))==3
    logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(f,logger);assert not logger.statements
    assert any(p.Name=='Pset_RebuildEvidence' for p in f.by_type('IfcPropertySet'))


def test_api_preview_read_only_revision_guard_and_export_staleness(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(recipe(fixture()),description='test fixture')
    with TestClient(app,base_url='http://127.0.0.1:8765') as c:
        base=f'/api/projects/{d.id}/building';history=store.history(d.id)
        r=c.post(base+'/preview',json={'revision':d.revision});assert r.status_code==200,r.text
        assert store.get(d.id)==d and store.history(d.id)==history
        assert c.post(base+'/apply',json={'revision':d.revision-1}).status_code==409
        r=c.post(base+'/apply',json={'revision':d.revision});assert r.status_code==200,r.text
        saved=r.json();assert saved['revision']==d.revision+1 and saved['approved_revision'] is None
        assert c.get(base+'/obj').status_code==200 and c.get(base+'/ifc').status_code==200
        saved['rooms'][0]['height']=2.6;c.put(f'/api/projects/{d.id}',json=saved)
        assert not c.get(base).json()['building_current']
        assert c.get(base+'/ifc').status_code==422


def test_photo_roof_is_lifted_above_measured_upper_walls_without_trimming_them():
    doc=recipe(fixture());surface=dict(room_id='room-3',kind='wall',vertices=[[1.,9.,6.4],[2.,9.,6.4],[2.,9.,10.2],[1.,9.,10.2]])
    doc.reconstruction['roomplan_report']={'source_surfaces':[surface]}
    before=copy.deepcopy(surface);result=b.build(doc)
    roofs=[p for p in result['parts'] if p['kind']=='roof']
    assert all(p['details']['scan_clearance_adjustment_m']>0 for p in roofs)
    assert surface==before and result['warnings']
    assert result['envelope_closure']['boundary_edges']==0


def site_recipe(doc):
    doc.rooms[-1].openings.append(Opening(id='party-false-window',wall=3,offset=3,width=1,height=1))
    doc=b.bind_photos(doc,[dict(asset_id='photo',part_ids=['roof','terrain','facade-left'])])
    params=CompletionParameters(roof_eave_z=9.1,facade_boundaries={'facade-left':'party'},terrain={'front_z':-.05,'back_z':3.15}).model_dump()
    decisions=[dict(part_id=part,source_ids=['photo'],observation='Evidence reviewed for '+part,uncertainty='Proposal, not measured') for part in ['roof','terrain','facade-left']]
    return b.save_recipe(doc,params,decisions,'Codex')


def test_party_wall_excludes_scan_window_and_terrain_splits_contact_without_changing_source():
    doc=site_recipe(fixture());before=doc.model_dump();result=b.build(doc)
    assert doc.model_dump()==before
    assert not any(o['id']=='party-false-window' for o in result['apertures'])
    assert result['suppressed_openings'][0]['id']=='party-false-window'
    assert any(o.id=='party-false-window' for o in doc.rooms[-1].openings)
    party=next(c for c in result['facade_contacts'] if c['part_id']=='facade-left')
    assert party['boundary_type']=='party' and party['outdoor_area_m2']==0 and party['party_area_m2']>0 and not party['energy_applied']
    rear=next(c for c in result['facade_contacts'] if c['part_id']=='facade-back')
    front=next(c for c in result['facade_contacts'] if c['part_id']=='facade-front')
    assert rear['ground_contact_area_m2']>front['ground_contact_area_m2']+10
    terrain=[p for p in result['parts'] if p['kind']=='terrain'];assert len(terrain)>=3
    assert all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in terrain)
    assert result['envelope_closure']['boundary_edges']==0


def test_site_constraints_require_photo_review():
    doc=recipe(fixture());params=CompletionParameters(roof_eave_z=9.1,terrain={'front_z':0,'back_z':3}).model_dump()
    with pytest.raises(ValueError,match='Terén vyžaduje'):b.save_recipe(doc,params,doc.reconstruction['completion_recipe']['decisions'],'Codex')
    params['terrain']=None;params['facade_boundaries']={'facade-left':'party'}
    with pytest.raises(ValueError,match='Společná stěna vyžaduje'):b.save_recipe(doc,params,doc.reconstruction['completion_recipe']['decisions'],'Codex')


@pytest.mark.parametrize('with_photo_annotation',[False,True])
def test_replay_bundle_pins_code_sources_and_reproduces_geometry_offline(tmp_path,monkeypatch,with_photo_annotation):
    import json,zipfile,subprocess,sys
    from pathlib import Path
    from backend.replay import export_bundle
    doc=fixture()
    import hashlib
    raw=b'original pixels fixture';doc.evidence[0]['sha256']=hashlib.sha256(raw).hexdigest()
    doc=site_recipe(doc);doc.building=b.build(doc)
    doc.building_presets={'version':1,'types':{},'assignments':{},'events':[]}
    from backend.data_collection import Stored as Collection
    from backend.intake_flow import Stored as Flow
    from backend.model_review import Ledger as ModelReview
    doc.data_collection=Collection().model_dump(mode='json')
    doc.intake_flow=Flow().model_dump(mode='json')
    doc.model_review=ModelReview().model_dump(mode='json')
    if with_photo_annotation:
        from backend import photo_evidence
        host=next(p['id'] for p in doc.building['parts'] if p['kind']=='facade')
        doc=photo_evidence.change(doc,photo_evidence.Change(revision=doc.revision,evidence_sha256=photo_evidence.signature(doc),annotation=photo_evidence.Annotation(asset_id='photo',part_id=host,label='Synthetic photographed facade',region=[(.1,.1),(.8,.1),(.8,.8),(.1,.8)])))
    monkeypatch.setattr(store,'DATA',tmp_path/'data');source=store.DATA/'evidence'/doc.id/'photo'/'source.jpg';source.parent.mkdir(parents=True);source.write_bytes(raw)
    bundle=tmp_path/'replay.zip';manifest=export_bundle(doc,bundle)
    extracted=tmp_path/'extracted'
    with zipfile.ZipFile(bundle) as z:z.extractall(extracted)
    assert json.loads((extracted/'snapshot.json').read_text())['photo_evidence']==doc.photo_evidence
    r=subprocess.run([sys.executable,str(extracted/'scripts/replay_building.py'),'--bundle',str(extracted),'--output',str(tmp_path/'reproduced')],capture_output=True,text=True)
    assert r.returncode==0,r.stderr
    report=json.loads(r.stdout);assert report['geometry_matches'] and report['geometry_sha256']==manifest['geometry_sha256']
    (extracted/'snapshot.json').write_text('{}')
    r=subprocess.run([sys.executable,str(extracted/'scripts/replay_building.py'),'--bundle',str(extracted),'--output',str(tmp_path/'bad')],capture_output=True,text=True)
    assert r.returncode!=0 and 'Neshoda hashe' in r.stderr


def test_clearance_profile_keeps_full_basement_window_above_grade_without_a_light_well():
    doc=fixture();doc.rooms[0].openings=[Opening(id='basement',wall=1,offset=2,width=2,height=.5,sill=1.8)]
    doc=site_recipe(doc);params=copy.deepcopy(doc.reconstruction['completion_recipe']['parameters']);params['terrain'].update(clearance_opening_ids=['basement'],clearance_m=.12)
    doc=b.save_recipe(doc,params,doc.reconstruction['completion_recipe']['decisions'],'Codex');before=doc.model_dump();result=b.build(doc)
    assert result['below_grade_openings']==[] and doc.model_dump()==before
    rule=result['terrain_profile']['clearances'][0]
    assert rule['minimum_clearance_m']>=.12-1e-8
    assert len(result['terrain_profile']['knots'])>2
    assert not any('well' in p['id'] for p in result['parts'])
    assert all(p['closure']['boundary_edges']==0 for p in result['parts'])


def photo_fit_fixture():
    apertures=[dict(id='anchor',part_id='facade-front',room_id='room-1',kind='window',offset=1.,width=2.,height=1.,z=1.,source_ids=['scan']),
               dict(id='target',part_id='facade-front',room_id='room-1',kind='window',offset=4.,width=1.,height=1.,z=1.,source_ids=['scan'])]
    fit=dict(asset_id='photo',part_id='facade-front',anchor_opening_id='anchor',anchor_corners=[[.1,.1],[.3,.1],[.3,.2],[.1,.2]],openings=[
        dict(id='target',opening_ids=['target'],corners=[[.4,.1],[.7,.1],[.7,.3],[.4,.3]],segments=[dict(start=0.,end=.5,fill='glass'),dict(start=.5,end=.7,fill='opaque'),dict(start=.7,end=1.,fill='glass')])])
    return apertures,dict(facade_photo_fits=[fit]),[dict(id='facade-front',a=[0.,0.],b=[10.,0.])]


def test_photo_rectification_changes_window_proportions_and_preserves_opaque_area_and_scan():
    apertures,params,edges=photo_fit_fixture();before=copy.deepcopy(apertures)
    result,audit=b.fit_apertures(apertures,params,edges,{})
    window=next(o for o in result if o['id']=='target')
    assert window['width']==pytest.approx(3.) and window['height']==pytest.approx(2.) and window['z']==pytest.approx(0.)
    assert window['glazed_area_m2']==pytest.approx(4.8) and apertures==before
    assert 'photo' in window['source_ids'] and audit[0]['rectangle_residual_m']<1e-8
    params['facade_photo_fits'][0]['openings'][0]['corners'][1][0]=.8
    params['facade_photo_fits'][0]['openings'][0]['corners'][2][0]=.8
    changed,_=b.fit_apertures(apertures,params,edges,{})
    assert next(o for o in changed if o['id']=='target')['width']==pytest.approx(4.)


def test_photo_fit_rejects_degenerate_calibration_and_outside_wall_proposals():
    apertures,params,edges=photo_fit_fixture()
    params['facade_photo_fits'][0]['anchor_corners']=[[.1,.1]]*4
    with pytest.raises(ValueError,match='degenerované'):b.fit_apertures(apertures,params,edges,{})
    apertures,params,edges=photo_fit_fixture();params['facade_photo_fits'][0]['openings'][0]['corners']=[[.4,.1],[1.1,.1],[1.1,.3],[.4,.3]]
    with pytest.raises(ValueError,match='překračuje'):b.fit_apertures(apertures,params,edges,{})
