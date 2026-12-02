import importlib.util,json,hashlib
from pathlib import Path
from PIL import Image
import httpx,pytest
from fastapi.testclient import TestClient
from backend import store,workflow
from backend.models import Document
from backend.app import app

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('rebuild_bridge',ROOT/'integrations/mcp_server.py');bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)


@pytest.fixture
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    class Context:
        def __enter__(self):return client
        def __exit__(self,*args):pass
    monkeypatch.setattr(bridge.httpx,'Client',lambda **kwargs:Context())
    photo=tmp_path/'front.png';Image.new('RGB',(20,20),(180,180,180)).save(photo)
    return client,photo,tmp_path


def test_intake_preflight_import_hashes_and_resume_without_duplicates(local):
    client,photo,tmp=local
    model=ROOT/'samples/demo-roomplan.json'
    r=bridge.prepare_building_intake('New house',str(model),[str(photo)],facts={'floors_share_outline':True,'party_wall':False})
    d=store.get(r['project_id']);revision=d.revision
    assert d.intake['stage']=='uploaded' and d.intake['facts']['party_wall'] is False
    assert len(d.rooms)==3 and len([e for e in d.evidence if e['kind']=='photo'])==1
    assert d.approved_revision is None and not r['plan']['visual_draft_ready']
    for p in [model,photo]:
        digest=hashlib.sha256(p.read_bytes()).hexdigest();e=next(e for e in d.evidence if e['sha256']==digest)
        assert (store.DATA/'evidence'/d.id/e['id']/e['filename']).read_bytes()==p.read_bytes()
    again=bridge.prepare_building_intake('New house',str(model),[str(photo)],facts={'floors_share_outline':True,'party_wall':False})
    assert again['project_id']==d.id and again['revision']==revision
    assert len(store.list_projects())==1


def test_missing_file_and_invalid_roomplan_do_not_create_project(local):
    _,photo,tmp=local
    with pytest.raises(ValueError):bridge.prepare_building_intake('Bad',str(tmp/'absent.json'),[str(photo)])
    bad=tmp/'wrong.json';bad.write_text('{"unrelated":"valid JSON"}')
    with pytest.raises(httpx.HTTPStatusError):bridge.prepare_building_intake('Bad',str(bad),[str(photo)])
    assert not store.list_projects()


def test_invalid_facts_do_not_create_project(local):
    _,photo,_=local
    with pytest.raises(httpx.HTTPStatusError):bridge.prepare_building_intake('Bad',str(ROOT/'samples/demo-roomplan.json'),[str(photo)],facts={'latitude':49})
    assert not store.list_projects()


def test_existing_populated_project_is_not_replaced_by_intake(local):
    _,photo,_=local;first=bridge.prepare_building_intake('First',str(ROOT/'samples/demo-roomplan.json'),[str(photo)])
    before=store.get(first['project_id']).model_dump_json()
    with pytest.raises(ValueError,match='jinému'):bridge.prepare_building_intake('Different',str(ROOT/'samples/demo-roomplan.json'),[str(photo)],project_id=first['project_id'])
    assert store.get(first['project_id']).model_dump_json()==before


def test_workflow_keeps_unknown_facts_and_separates_visual_and_energy_readiness(local):
    _,photo,_=local;r=bridge.prepare_building_intake('Unknown',str(ROOT/'samples/demo-roomplan.json'),[str(photo)])
    plan=bridge.get_reconstruction_plan(r['project_id']);facts=plan['facts']
    assert facts['floors_share_outline'] is None and facts['stair_shape']=='unknown' and facts['party_wall'] is None
    assert any(s['id']=='photo_interpretation' and s['status']=='codex_review' for s in plan['steps'])
    assert not plan['visual_draft_ready'] and not plan['approved']
    assert any(q['id']=='party_wall' for q in plan['questions'])


def test_intake_revision_conflicts_and_other_bundle_keys_are_rejected(local):
    client,_,_=local;d=store.save(Document(id='intake-conflict',name='Empty'));base=f'/api/projects/{d.id}/intake'
    body=dict(revision=d.revision,key='a'*64,facts={})
    assert client.post(base,json=body).status_code==200
    assert client.post(base,json=body).status_code==409
    body.update(revision=store.get(d.id).revision,key='b'*64)
    assert client.post(base,json=body).status_code==422


def test_different_house_does_not_inherit_first_house_metadata(local):
    _,photo,_=local
    a=bridge.prepare_building_intake('One',str(ROOT/'samples/demo-roomplan.json'),[str(photo)],facts={'party_wall':True,'roof_shape':'symmetric-gable'})
    b=bridge.prepare_building_intake('Two',str(ROOT/'samples/demo-roomplan.json'),[str(photo)])
    assert a['project_id']!=b['project_id']
    assert b['plan']['facts']['party_wall'] is None and b['plan']['facts']['roof_shape']=='unknown'


def test_construction_documents_are_optional_and_manual_parameters_roundtrip(local):
    client,photo,_=local;r=bridge.prepare_building_intake('No assemblies',str(ROOT/'samples/demo-roomplan.json'),[str(photo)])
    plan=r['plan'];assert 'building_sections' in plan['optional_documents']
    assert next(s for s in plan['steps'] if s['id']=='thermal_parameters')['status']=='ready'
    assert not any(q['id'] in ('sections','assemblies','materials') for q in plan['questions'])
    before=store.get(r['project_id']);changed=bridge.update_settings(before.id,before.revision,{'door_u':1.1,'wall_insulation_mm':120,'parameter_basis':'user'})
    assert changed['settings']['door_u']==1.1 and changed['settings']['wall_insulation_mm']==120
    assert changed['rooms']==[room.model_dump(mode='json') for room in before.rooms]
    assert changed['approved_revision'] is None
    assert client.get(f'/api/projects/{before.id}/scan-stairs').status_code==200
