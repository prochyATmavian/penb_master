import asyncio,importlib.util
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import actual_state,photo_evidence,store,intake_agent as agent,intake_chat as chat
from backend.models import demo_document
from backend.app import app

@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=demo_document('panel-synthetic');doc.rooms=[]
    doc.evidence=[dict(id='source',filename='synthetic.txt',kind='document',pages=0,sha256='a'*64)]
    return store.save(doc)

def start(doc,request='ui-click'):
    return agent.start(doc,agent.Run(revision=doc.revision,stage='analysis',execution='chat',request_id=request),'http://127.0.0.1:8765')

def update(doc,job,action,**changes):
    return chat.update(doc.id,job['id'],chat.Update(request_id=job['claim_token'],action=action,**changes))

def test_click_is_idempotent_and_does_not_start_a_cli_worker(project,monkeypatch):
    def no_process(*args,**kwargs):raise AssertionError('Panel must not create a hidden background agent')
    monkeypatch.setattr(agent.threading,'Thread',no_process)
    monkeypatch.setattr(agent.model_feedback,'codex_binary',lambda:None)
    job=start(project);assert job['status']=='queued' and job['execution']=='chat'
    assert start(project)['id']==job['id'];assert len(store.jobs(project.id))==1
    assert job['authorization']['source']=='mcp-app-user-click'
    with pytest.raises(ValueError,match='probíhá'):start(project,'other-click')
    assert store.get(project.id).model_dump()==project.model_dump()

def test_claim_progress_cancel_and_exact_handoff_identity(project):
    job=start(project)
    with pytest.raises(ValueError,match='Neplatný'):chat.update(project.id,job['id'],chat.Update(request_id='wrong',action='claim'))
    with pytest.raises(ValueError,match='nepatří'):chat.update('other-project',job['id'],chat.Update(request_id=job['claim_token'],action='claim'))
    claimed=update(project,job,'claim');assert claimed['job']['status']=='running'
    assert 'VŠECHNY podklady' in claimed['instructions'] and 'MCP funkce RE:BUILD' in claimed['instructions']
    with pytest.raises(ValueError,match='přijata'):update(project,job,'claim')
    assert update(project,job,'progress',message='Prověřuji další list.')['job']['progress']=='Prověřuji další list.'
    agent.cancel(project.id,job['id'])
    with pytest.raises(ValueError,match='zastavena'):update(project,job,'complete',message='Done')

def test_delivery_failure_is_not_running_or_success(project):
    job=start(project)
    with pytest.raises(ValueError,match='převzít'):update(project,job,'complete')
    failed=update(project,job,'delivery_failed',message='Host refused ui/message')['job']
    assert failed['status']=='failed' and 'Host refused' in failed['error']
    with pytest.raises(ValueError,match='přijata'):update(project,job,'claim')

def test_textual_completion_does_not_override_an_unfinished_audit(project):
    job=start(project);update(project,job,'claim')
    final=update(project,job,'complete',message='The agent says everything is finished')['job']
    assert final['status']=='failed' and final['result']['audit_complete'] is False
    assert store.get(project.id).approved_revision is None

def test_existing_photo_mark_can_be_processed_with_first_audit_pending(project):
    project.rooms=demo_document(project.id).rooms[:1]
    project.evidence.append(dict(id='site-image',filename='synthetic.png',kind='photo',pages=1,sha256='b'*64))
    project.building={'parts':[dict(id='window',kind='window',name='Synthetic window',
        vertices=[[0,0,1],[1,0,1],[1,0,2]],faces=[[0,1,2]],room_ids=[])]}
    mark=photo_evidence.Annotation(asset_id='site-image',part_id='window',depicted_state='existing',absent_in_reality=True)
    body=photo_evidence.Change(revision=project.revision,evidence_sha256=photo_evidence.signature(project),annotation=mark)
    project=store.save(photo_evidence.change(project,body),expected=project.revision,actor='photo-evidence')
    job=agent.start(project,agent.Run(revision=project.revision,stage='actual',execution='chat',request_id='photos'),'http://127.0.0.1:8765')
    claimed=update(project,job,'claim')
    assert 'photo_absence_ids' in claimed['instructions']
    receipt=actual_state.Record(revision=project.revision,job_id=job['id'],input_sha256=job['actual_input_sha256'],
        photos=[dict(asset_id='site-image',observation='Whole wall is visible in this synthetic test.')])
    store.save(actual_state.record(project,receipt,claimed['job']),expected=project.revision,actor='photo-evidence')
    completed=update(project,job,'complete',message='The photo review is recorded')['job']
    assert completed['status']=='complete' and completed['result']['audit_complete'] is False

def test_api_records_chat_job_and_rejects_stale_revision(project):
    client=TestClient(app,base_url='http://127.0.0.1:8765');base=f'/api/projects/{project.id}/intake-flow'
    response=client.post(base+'/run',json=dict(revision=project.revision+1,stage='analysis',execution='chat',request_id='click'))
    assert response.status_code==409
    response=client.post(base+'/run',json=dict(revision=project.revision,stage='analysis',execution='chat',request_id='click'))
    assert response.status_code==200,response.text
    job=response.json();response=client.post(base+f'/jobs/{job["id"]}/chat',json=dict(request_id=job['claim_token'],action='claim'))
    assert response.status_code==200 and response.json()['job']['status']=='running'

def test_mcp_panel_is_a_thread_entrypoint_and_uses_narrow_local_csp():
    from mcp.server.fastmcp import FastMCP
    spec=importlib.util.spec_from_file_location('panel_under_test',Path('integrations/intake_panel.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    mcp=FastMCP('panel-test');module.register(mcp,lambda *a,**k:[], 'http://127.0.0.1:8765')
    tools=asyncio.run(mcp.list_tools());tool=next(t for t in tools if t.name=='open_rebuild_panel')
    assert tool.meta['openai/ui']['entrypoints']==[{'type':'thread'}]
    assert next(t for t in tools if t.name=='prepare_intake_chat_run').meta['ui']['visibility']==['app']
    resources=list(asyncio.run(mcp.read_resource(module.URI)));assert len(resources)==1
    assert resources[0].mime_type=='text/html;profile=mcp-app'
    assert resources[0].meta['ui']['csp']['frameDomains']==['http://127.0.0.1:8765']
    html=resources[0].content
    assert '/*REBUILD_' not in html and "target:'active',send:true" in html
    assert "event.origin!==REBUILD_ORIGIN" in html and "event.source!==frame.contentWindow" in html
    with pytest.raises(ValueError):module.register(FastMCP('unsafe'),lambda:None,'https://third-party.example')
