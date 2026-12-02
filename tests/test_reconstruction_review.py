import hashlib
import importlib.util
import json
from pathlib import Path
import httpx
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from backend import store, reconstruction_review as review, document_building as drawing, workflow
from backend.models import Document
from backend.app import app

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('document_bridge',ROOT/'integrations/mcp_server.py')
bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)


@pytest.fixture
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    c=TestClient(app,base_url='http://127.0.0.1:8765')
    class Context:
        def __enter__(self):return c
        def __exit__(self,*args):pass
    monkeypatch.setattr(bridge.httpx,'Client',lambda **kwargs:Context())
    plan=tmp_path/'plan.png';Image.new('RGB',(1000,1000),'white').save(plan)
    note=tmp_path/'readme.txt';note.write_text('Synthetic building sources; geometry not yet interpreted.')
    return c,plan,note


def test_document_only_intake_schema_and_order_independent_resume(local):
    c,plan,note=local
    a=bridge.prepare_building_intake('Drawings only',document_paths=[str(plan),str(note)])
    assert a['plan']['route']=='documents' and not a['plan']['visual_draft_ready']
    doc=store.get(a['project_id']);assert doc.rooms==[] and len(doc.evidence)==2
    assert all(x['asset_ids'] for x in a['assets'])
    assert all(e['kind']=='document' for e in doc.evidence)
    b=bridge.prepare_building_intake('Drawings only',document_paths=[str(note),str(plan)])
    assert (a['project_id'],a['revision'])==(b['project_id'],b['revision'])
    schema=bridge.get_document_building_schema();assert 'blocks' in schema['recipe']['properties']
    before=len(store.list_projects())
    with pytest.raises(ValueError):bridge.prepare_building_intake('No files')
    with pytest.raises(ValueError):bridge.prepare_building_intake('Duplicates',document_paths=[str(plan)],photo_paths=[str(plan)])
    assert len(store.list_projects())==before


def test_photos_without_scale_stop_at_sources_and_explicit_missing_register(local):
    _,plan,_=local
    result=bridge.prepare_building_intake('Photos only',photo_paths=[str(plan)])
    doc=store.get(result['project_id']);assert not doc.rooms
    report=bridge.get_reconstruction_report(doc.id)
    assert not report['reviewed'] and report['counts']['missing']==len(review.TOPICS)
    assert not result['plan']['visual_draft_ready'] and not result['plan']['energy_ready']
    assert any('metrick' in step['reason'] for step in result['plan']['steps'])


def item(status='missing',**extra):
    data=dict(id='height',topic='levels',status=status,description='Storey height is absent from the source.',
              value=None,basis='unknown',uncertainty='No section or surveyed height.',next_action='Obtain a control height or record an explicit provisional estimate.')
    data.update(extra);return data


def test_review_status_semantics_prevent_false_documented_or_measured_values():
    with pytest.raises(ValueError):review.Item.model_validate(item('documented'))
    with pytest.raises(ValueError):review.Item.model_validate(item('missing',value='3 m'))
    with pytest.raises(ValueError):review.Item.model_validate(item('estimated',basis='assumption'))
    assert review.Item.model_validate(item('estimated',value='3 m',basis='assumption')).status=='estimated'


def test_review_revision_integrity_freshness_and_export(local):
    c,plan,_=local;r=bridge.prepare_building_intake('Register',document_paths=[str(plan)])
    d=store.get(r['project_id']);asset=d.evidence[0]['id']
    items=[item('estimated',value='3 m',basis='assumption',source_refs=[dict(asset_id=asset,page=1)])]
    body=dict(revision=d.revision,scope='Source-based draft with explicitly assumed height.',items=items,inspected_pages=[dict(asset_id=asset,page=1)])
    base=f'/api/projects/{d.id}/reconstruction-report'
    bad={**body,'inspected_pages':[dict(asset_id=asset,page=2)]}
    assert c.post(base,json=bad).status_code==422 and store.get(d.id).revision==d.revision
    assert c.post(base,json=body).status_code==200
    assert c.post(base,json=body).status_code==409
    report=c.get(base).json();assert report['report_current'] and report['counts']['estimated']==1
    assert report['counts']['missing']==8
    before=store.get(d.id);before.settings.setpoint=20
    store.save(before,expected=before.revision)
    assert c.get(base).json()['report_current']
    before=store.get(d.id);before.evidence[0]['sha256']='changed';store.save(before,expected=before.revision)
    assert not c.get(base).json()['report_current']
    assert c.get(base+'/export').json()['items'][0]['stale']


def test_document_recipe_is_visible_as_model_and_estimates_are_not_omitted(local):
    c,plan,_=local;result=bridge.prepare_building_intake('Drawing model',document_paths=[str(plan)])
    d=store.get(result['project_id']);asset=d.evidence[0]['id']
    raw=json.loads((ROOT/'integrations/plugins/rebuild-assistant/skills/reconstruct-building/references/drawing-example.json').read_text())
    def replace(v):
        if isinstance(v,dict):return {k:(asset if k=='asset_id' else replace(x)) for k,x in v.items()}
        if isinstance(v,list):return [replace(x) for x in v]
        return v
    raw=replace(raw);preview=bridge.preview_document_building(d.id,d.revision,raw)
    assert store.get(d.id).revision==d.revision
    saved=bridge.apply_document_building(d.id,d.revision,raw)
    assert saved['approved_revision'] is None
    p=bridge.get_reconstruction_plan(d.id)
    assert p['route']=='documents' and p['visual_draft_ready'] and not p['energy_ready']
    report=bridge.get_reconstruction_report(d.id);assert report['recipe_estimates']
    assert report['counts']['missing']==9
    before=store.get(d.id);items=[item('estimated',value='3 m',basis='assumption')]
    bridge.record_reconstruction_review(d.id,before.revision,'Synthetic test geometry with missing height evidence.',items,[dict(asset_id=asset,page=1)])
    before=store.get(d.id);before.rooms[0].height=3.1;store.save(before,expected=before.revision)
    assert not bridge.get_reconstruction_report(d.id)['report_current']
