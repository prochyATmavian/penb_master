import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import store,model_feedback as f
from backend.models import demo_document,Document
from backend.app import app


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=store.save(demo_document('feedback-test'));return doc,TestClient(app,base_url='http://127.0.0.1:8765')


def request(doc):
    return dict(revision=doc.revision,center=[2,2,1],radius_m=1.5,scope='room',room_id=doc.rooms[0].id,description='Synthetic user report: verify the room height against a missing drawing.',view=dict(position=[2,2,0],yaw_deg=90,pitch_deg=0,eyeHeight=1.65))


def test_annotation_roundtrip_and_revision_guard_do_not_change_geometry(project):
    doc,c=project;url=f'/api/projects/{doc.id}/model-feedback';before=f.geometry_hash(doc)
    r=c.post(url,json=request(doc));assert r.status_code==200,r.text
    saved=Document.model_validate(r.json());assert saved.revision==doc.revision+1 and saved.approved_revision is None
    assert f.geometry_hash(saved)==before and saved.rooms==doc.rooms
    assert c.post(url,json=request(doc)).status_code==409
    state=c.get(url).json();assert state['items'][0]['origin']=='human-reported' and not state['items'][0]['geometry_changed']
    assert state['items'][0]['view']['position']==[2,2,0]
    body=request(saved);body['part_id']='invented';assert c.post(url,json=body).status_code==422
    body=request(saved);body['center']=[float('inf'),0,0]
    with pytest.raises(ValueError):f.Record.model_validate(body)


def test_resolved_requires_actual_different_current_saved_geometry(project):
    doc,c=project;url=f'/api/projects/{doc.id}/model-feedback'
    saved=Document.model_validate(c.post(url,json=request(doc)).json());item=saved.model_feedback[0];review=url+'/'+item['id']+'/review'
    body=dict(revision=saved.revision,status='resolved',note='Do not claim a repair just because a note was saved.',applied_revision=saved.revision)
    assert c.post(review,json=body).status_code==422
    info=dict(revision=saved.revision,status='needs-information',note='Provide the actual measured room height or a calibrated section.')
    missing=Document.model_validate(c.post(review,json=info).json());assert missing.model_feedback[0]['status']=='needs-information'
    # Name-only edits are not geometry proof.
    rename=missing.model_copy(deep=True);rename.rooms[0].name='Synthetic renamed room';rename=store.save(rename,expected=missing.revision)
    assert f.geometry_hash(rename)==f.geometry_hash(doc)
    assert c.post(review,json={**body,'revision':rename.revision,'applied_revision':rename.revision}).status_code==422
    changed=rename.model_copy(deep=True);changed.rooms[0].height+=.1;changed=store.save(changed,expected=rename.revision,actor='synthetic-geometry-compiler')
    response=c.post(review,json={**body,'revision':changed.revision,'applied_revision':changed.revision});assert response.status_code==200,response.text
    item=response.json()['model_feedback'][0];assert item['status']=='resolved' and item['reviews'][-1]['proof']['operation']['actor']=='synthetic-geometry-compiler'


def test_imported_zone_wall_is_a_persistent_exact_feedback_target(project):
    doc,c=project
    wall=dict(id='gbxml_shared_wall',name='Z01/Z02',kind='partition',room_ids=[doc.rooms[0].id],
        vertices=[[1,0,0],[1,2,0],[1,2,3],[1,0,3]],faces=[[0,1,2],[0,2,3]])
    doc.zoning={'gbxml_geometry':{'display_parts':[wall],'exterior_parts':[]}}
    doc=store.save(doc,expected=doc.revision);before=f.geometry_hash(doc)
    body=request(doc);body.update(scope='part',part_id=wall['id'])
    url=f'/api/projects/{doc.id}/model-feedback'
    response=c.post(url,json=body);assert response.status_code==200,response.text
    saved=Document.model_validate(response.json());assert f.geometry_hash(saved)==before
    state=c.get(url).json();item=state['items'][-1]
    assert item['part_id']==wall['id'] and item['target_present'] and not item['geometry_changed']
    # An imported-wall change is geometry, even with the original scans untouched.
    changed=saved.model_copy(deep=True);changed.zoning['gbxml_geometry']['display_parts'][0]['vertices'][0][0]+=.1
    changed=store.save(changed,expected=saved.revision)
    assert c.get(url).json()['items'][-1]['geometry_changed']
    changed.zoning['gbxml_geometry']['display_parts']=[];store.save(changed,expected=changed.revision)
    assert not c.get(url).json()['items'][-1]['target_present']


def test_agent_queue_blocks_duplicates_and_stale_revision_without_spawning(project,monkeypatch):
    doc,c=project;saved=Document.model_validate(c.post(f'/api/projects/{doc.id}/model-feedback',json=request(doc)).json());fid=saved.model_feedback[0]['id'];url=f'/api/projects/{doc.id}/model-feedback/{fid}/run'
    monkeypatch.setattr(f,'codex_binary',lambda:'/known/codex')
    class Thread:
        def __init__(self,**kwargs):pass
        def start(self):pass
    monkeypatch.setattr(f.threading,'Thread',Thread)
    assert c.post(url,json=dict(revision=doc.revision)).status_code==409
    r=c.post(url,json=dict(revision=saved.revision));assert r.status_code==200,r.text
    assert r.json()['feedback_id']==fid and r.json()['status']=='queued'
    assert c.post(url,json=dict(revision=saved.revision)).status_code==422
    assert c.post('/api/jobs/'+r.json()['id']+'/model-feedback/cancel').json()['status']=='cancelled'


def test_one_annotation_keeps_all_selected_parts_points_and_one_description(project):
    doc,c=project
    parts=[dict(id=pid,kind='partition',vertices=[[x,0,0],[x,2,0],[x,2,3]],faces=[[0,1,2]])
        for x,pid in enumerate(('wall-left','wall-right'))]
    doc.zoning={'gbxml_geometry':{'display_parts':parts,'exterior_parts':[]}}
    doc=store.save(doc,expected=doc.revision);url=f'/api/projects/{doc.id}/model-feedback'
    targets=[dict(part_id=p['id'],center=[i,1,2],room_id=doc.rooms[0].id,part_name=p['id']) for i,p in enumerate(parts)]
    body={**request(doc),'scope':'parts','part_id':'wall-right','targets':targets}
    before=f.geometry_hash(doc)
    response=c.post(url,json=body);assert response.status_code==200,response.text
    saved=response.json();assert len(saved['model_feedback'])==1
    item=c.get(url).json()['items'][0]
    assert item['targets']==targets and item['description']==body['description']
    assert item['scope']=='parts' and item['target_present'] and not item['missing_part_ids']
    assert f.geometry_hash(Document.model_validate(saved))==before
    # A single missing member must not be reported as a fully present selection.
    changed=Document.model_validate(saved);changed.zoning['gbxml_geometry']['display_parts']=parts[:1]
    store.save(changed,expected=changed.revision)
    item=c.get(url).json()['items'][0];assert not item['target_present'] and item['missing_part_ids']==['wall-right']


def test_multiple_selection_rejects_missing_duplicate_and_unknown_targets(project):
    doc,c=project
    doc.building={'parts':[dict(id='p1'),dict(id='p2')]};doc=store.save(doc,expected=doc.revision)
    url=f'/api/projects/{doc.id}/model-feedback'
    target=dict(part_id='p1',center=[1,2,3]);body={**request(doc),'scope':'parts','part_id':'p1'}
    for targets in ([],[target],[target,target],[target,{**target,'part_id':'invented'}]):
        response=c.post(url,json={**body,'targets':targets});assert response.status_code==422,response.text
    assert not c.get(url).json()['items']


def test_agent_success_does_not_resolve_unmodified_geometry_and_failure_keeps_issue(project,monkeypatch):
    doc,c=project;saved=Document.model_validate(c.post(f'/api/projects/{doc.id}/model-feedback',json=request(doc)).json());fid=saved.model_feedback[0]['id']
    monkeypatch.setattr(f,'command',lambda output:['stub','-o',str(output)])
    class Process:
        pid=0
        def __init__(self,args,**kwargs):self.path=Path(args[-1]);self.returncode=0
        def communicate(self,prompt,timeout):assert fid in prompt;self.path.write_text('No change: missing measurement.')
        def poll(self):return self.returncode
    monkeypatch.setattr(f.subprocess,'Popen',Process)
    job=store.new_job(doc.id,'model-feedback',saved.revision);job['feedback_id']=fid;store.put_job(job);f.worker(job,fid)
    result=store.get_job(job['id']);assert result['status']=='complete' and result['result']['feedback_status']=='open'
    assert store.get(doc.id).revision==saved.revision
    class Failure(Process):
        def communicate(self,*args,**kwargs):self.returncode=1
    monkeypatch.setattr(f.subprocess,'Popen',Failure)
    job=store.new_job(doc.id,'model-feedback',saved.revision);f.worker(job,fid)
    assert store.get_job(job['id'])['status']=='failed' and store.get(doc.id).model_feedback[0]['status']=='open'


def test_worker_command_has_read_only_sandbox_and_uses_configured_model(monkeypatch,tmp_path):
    monkeypatch.setattr(f,'codex_binary',lambda:'/known/codex');monkeypatch.setenv('CODEX_HOME',str(tmp_path))
    (tmp_path/'config.toml').write_text('[mcp_servers.unrelated]\ncommand="secret-not-emitted"\n[plugins."unrelated@market"]\nenabled=true\n')
    command=f.command(tmp_path/'answer.txt')
    assert command[command.index('--sandbox')+1]=='read-only' and '--model' not in command
    assert '--ignore-user-config' in command
    assert all('secret-not-emitted' not in a for a in command)


def test_annotation_survives_real_fusion_preview_apply_and_receives_actual_revision_proof(tmp_path,monkeypatch):
    from test_building_fusion import fusion_project
    doc,req,c=fusion_project(tmp_path,monkeypatch);base=f'/api/projects/{doc.id}'
    body=req.model_dump(mode='json');preview=c.post(base+'/building-fusion/preview',json=body).json()
    applied=c.post(base+'/building-fusion/apply',json={**body,'preview_sha256':preview['preview_sha256']});assert applied.status_code==200,applied.text
    doc=Document.model_validate(applied.json());part=next(p for p in doc.building['parts'] if p['kind']=='frame')
    note=request(doc);note.update(scope='part',room_id=None,part_id=part['id'],description='Synthetic user correction: change the explicitly assumed frame width to 0.08 m; keep original scans and apertures.')
    saved=c.post(base+'/model-feedback',json=note);assert saved.status_code==200,saved.text
    saved=Document.model_validate(saved.json());fid=saved.model_feedback[0]['id']
    before_zones=saved.thermal_zones;before_sources=saved.evidence
    body['revision']=saved.revision;body['envelope']['frame_width_m']=.08
    preview=c.post(base+'/building-fusion/preview',json=body);assert preview.status_code==200,preview.text
    changed=c.post(base+'/building-fusion/apply',json={**body,'preview_sha256':preview.json()['preview_sha256']});assert changed.status_code==200,changed.text
    changed=Document.model_validate(changed.json());assert changed.model_feedback[0]['id']==fid
    assert changed.thermal_zones==before_zones and changed.evidence==before_sources
    response=c.post(base+'/model-feedback/'+fid+'/review',json=dict(revision=changed.revision,status='resolved',applied_revision=changed.revision,note='The implemented fusion preview/apply changed assumed frame width to 0.08 m; thermal zones and sources were preserved.'))
    assert response.status_code==200,response.text
    item=response.json()['model_feedback'][0];assert item['reviews'][-1]['proof']['operation']['actor']=='building-fusion'
    assert response.json()['approved_revision'] is None
