import copy
import pytest
from fastapi.testclient import TestClient
from backend import model_review as m,building_presets as p,store
from backend.app import app
from backend.models import Document,Room


def fixture():return Document(id='review-test',name='Synthetic model',rooms=[Room(id='r',name='Kancelář',polygon=[(0,0),(8,0),(8,6),(0,6)],story=2)])
def review(d):return m.record(d,m.Request(revision=d.revision,geometry_sha256=m.signature(d),extraction_checked=True,model_checked=True,scope_note='Synthetic model and source comparison for this isolated test.'))
def choice(d):return p.Request(revision=d.revision,choices=[dict(category='usage',target_kind='space',target_id='r',preset_id='mpo:Adm2',note='Synthetic office purpose in the source floor plan.')])


def test_unreviewed_model_blocks_preset_writes_but_allows_inspecting_sources():
 d=fixture();s=p.state(d);assert not s['model_review']['current'] and len(s['catalogue']['entries'])>100
 with pytest.raises(ValueError,match='Nejprve'):p.preview(d,choice(d))
 with pytest.raises(ValueError,match='Nejprve'):p.save_type(d,p.TypeRequest(revision=d.revision,entry=p.Entry(id='user:x',category='heating',label='Synthetic heater',values={'performance':.9})))
 assert d.model_review is None


def test_geometry_review_survives_energy_parameter_changes_but_not_changed_geometry_or_source():
 d=review(fixture());assert m.state(d)['current']
 d.settings.setpoint=19;d.settings.wall_u=1.2;assert m.state(d)['current']
 d=Document.model_validate_json(d.model_dump_json());assert m.state(d)['current']
 d.rooms[0].height+=.2;assert m.state(d)['status']=='stale'
 d=review(fixture());d.evidence.append(dict(id='new-source',sha256='a'*64));assert not m.state(d)['current']
 other=review(fixture());other.id='another-building';assert not m.state(other)['current']


def test_api_review_then_presets_and_old_client_persistence(tmp_path,monkeypatch):
 monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(fixture());c=TestClient(app,base_url='http://127.0.0.1:8765');url='/api/projects/'+d.id
 assert c.post(url+'/building-presets/preview',json=choice(d).model_dump()).status_code==422
 s=c.get(url+'/model-review').json()
 body=dict(revision=d.revision,geometry_sha256=s['geometry_sha256'],extraction_checked=True,model_checked=True,scope_note='User UI test on synthetic geometry, no actual human claim for any real building.')
 bad={**body,'model_checked':False};assert c.post(url+'/model-review',json=bad).status_code==422
 res=c.post(url+'/model-review',json=body);assert res.status_code==200,res.text
 d=store.get(d.id);assert m.state(d)['current']
 assert c.post(url+'/building-presets/preview',json=choice(d).model_dump()).status_code==200
 d.model_review=None;store.save(d,expected=d.revision);assert m.state(store.get(d.id))['current']


def test_generic_project_edit_cannot_fabricate_user_confirmation(tmp_path,monkeypatch):
 monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(fixture());forged=review(d)
 with pytest.raises(ValueError,match='vyhrazený'):store.save(forged,expected=d.revision)
 assert store.get(d.id).model_review is None


def test_assignment_context_identifies_exact_floor_part_and_source_without_changing_model():
 from test_drawing_workspace import model
 d=model();before=d.model_dump();targets=p.targets(d)
 element=next(t for t in targets if t['kind']=='element' and t.get('part_kind')=='window')
 assert element['context']['story_label']=='1. NP'
 assert element['context']['footprint'] and element['context']['source_url']
 assert 'part='+element['id'] in element['context']['model_url']
 assert element['context']['host_labels'] and (element['id'] in element['display_label'] or element['label'] in element['display_label'])
 assert 'drawing=' in element['context']['source_url'] and 'feature=' in element['context']['source_url']
 assert d.model_dump()==before
