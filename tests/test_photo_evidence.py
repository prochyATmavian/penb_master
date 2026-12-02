"""Correspondence contract; synthetic evidence never asserts an actual site visit."""
import copy,io,json
from pathlib import Path
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from backend import photo_evidence as p,store,intake_flow
from backend.models import Document,Room
from backend.app import app

def model():
 def part(id_,kind,x0,x1,z0,z1,opening=None):
  return dict(id=id_,name=id_,kind=kind,vertices=[[x0,0,z0],[x1,0,z0],[x1,0,z1],[x0,0,z1]],faces=[[0,1,2],[0,2,3]],room_ids=['r'],details={'source_opening_id':opening} if opening else {})
 return Document(id='photo-test',name='SYNTHETIC photo test',rooms=[Room(id='r',name='Synthetic room ·1NP',story=1,polygon=[(0,0),(10,0),(10,8),(0,8)])],building=dict(parts=[part('wall','facade',0,10,0,3),part('w1','window',2,3,1,2,'W1'),part('w2','window',3,4,1,2,'W1'),part('door','door',6,7,0,2)]),evidence=[dict(id='photo',filename='SYNTHETIC.png',kind='photo',sha256='a'*64),dict(id='pdf',filename='drawing.pdf',kind='document',sha256='b'*64)])

def change(doc,annotation=None,**kwargs):
 return p.change(doc,p.Change(revision=doc.revision,evidence_sha256=p.signature(doc),annotation=annotation,**kwargs))

def record(part='wall',**kwargs):return p.Annotation(asset_id='photo',part_id=part,region=[(.1,.2),(.7,.2),(.7,.8),(.1,.8)],depicted_state='proposed',**kwargs)

def test_wall_window_door_links_preserve_geometry_and_opening_groups():
 d=model();before=d.model_dump(mode='json');wall=record(model_point=(1,0,1));d=change(d,wall);d=change(d,record('w2',model_point=(3.5,0,1.5)));d=change(d,record('door'))
 state=p.state(d);assert len(state['annotations'])==3 and all(a['current'] for a in state['annotations'])
 assert next(a for a in state['annotations'] if a['part_id']=='w2')['part_ids']==['w1','w2']
 assert all(d.model_dump(mode='json')[key]==value for key,value in before.items() if key!='photo_evidence')
 assert p.ledger(d).annotations[wall.id].source_sha256=='a'*64 and len(p.ledger(d).events)==3
 assert d.data_collection is None and d.model_review is None and d.approved_revision is None

def test_validates_actual_photo_target_and_true_mesh_point():
 d=model()
 for a,match in [(p.Annotation(asset_id='pdf',part_id='wall'),'fotografii'),(p.Annotation(asset_id='other-project-photo',part_id='wall'),'fotografii'),(record('fake'),'neexistuje'),(record(model_point=(1,.2,1)),'povrchu'),(record(model_point=(12,0,1)),'povrchu')]:
  with pytest.raises(ValueError,match=match):change(d,a)
 d.evidence[0]['generated']=True
 with pytest.raises(ValueError,match='fotografii'):change(d,record())
 for region in [[(0,0),(1,1)],[(0,0),(1,0),(2,1)],[(0,0),(1,1),(1,0),(0,1)],[(.2,.2),(.2,.2),(.2,.2)]]:
  with pytest.raises(ValueError):p.Annotation(asset_id='photo',part_id='wall',region=region)
 assert p.distance_to_mesh([1,0,1],model().building['parts'][0])==pytest.approx(0)

def test_revision_and_content_guards_refuse_stale_edit():
 d=model();body=p.Change(revision=d.revision,evidence_sha256=p.signature(d),annotation=record());d.revision+=1
 with pytest.raises(ValueError,match='revize'):p.change(d,body)
 d.revision-=1;d.evidence[0]['sha256']='c'*64
 with pytest.raises(ValueError,match='revize'):p.change(d,body)

def test_mark_missing_door_requires_existing_state_and_host_wall():
 d=model()
 mark=p.Annotation(asset_id='photo',part_id='wall',depicted_state='existing',missing_kind='door',
                   region=[(.1,.2),(.7,.2),(.7,.8),(.1,.8)],model_point=(1,0,1))
 with pytest.raises(ValueError):change(d,mark.model_copy(update={'depicted_state':'proposed'}))
 with pytest.raises(ValueError):change(d,mark.model_copy(update={'part_id':'door','model_point':None}))
 saved=p.state(change(d,mark))['annotations'][0]
 assert saved['missing_kind']=='door' and saved['part_ids']==['wall'] and saved['current']

def test_changed_source_or_target_retains_stale_history_without_retargeting():
 d=change(model(),record('w1'))
 assert p.state(d)['annotations'][0]['current']
 other=d.model_copy(deep=True);other.building['parts'][0]['vertices'][0][0]=-.1
 assert p.state(other)['annotations'][0]['current'] # unrelated wall change
 for patch in ('source','geometry','missing'):
  x=d.model_copy(deep=True)
  if patch=='source':x.evidence[0]['sha256']='c'*64
  elif patch=='geometry':x.building['parts'][1]['vertices'][0][2]=.5
  else:x.building['parts']=x.building['parts'][:1]
  a=p.state(x)['annotations'][0];assert not a['current'] and a['issues'] and a['part_id']=='w1'

def test_manual_protection_archiving_and_old_client_preservation():
 a=record();d=change(model(),a)
 for op in ('edit','archive'):
  with pytest.raises(ValueError,match='AI nesmí'):
   if op=='edit':change(d,a.model_copy(update={'origin':'ai'}),actor='ai')
   else:change(d,operation='archive',annotation_id=a.id,actor='ai')
 archived=change(d,operation='archive',annotation_id=a.id);assert p.ledger(archived).annotations[a.id].archived
 assert p.ledger(archived).events[-1]['before']==p.ledger(d).annotations[a.id].model_dump(mode='json')
 old=d.model_copy(deep=True);old.photo_evidence=None;p.preserve(d,old,'web');assert old.photo_evidence==d.photo_evidence
 with pytest.raises(ValueError,match='vyhrazenou'):p.preserve(d,archived,'web')
 old=archived.model_copy(deep=True);old.photo_evidence['events'][0]['operation']='bad'
 with pytest.raises(ValueError,match='Historii'):p.preserve(d,old,'photo-evidence')

def test_http_upload_save_reload_archive_and_hash_guards(tmp_path,monkeypatch):
 monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=model();d.evidence=[];d=store.save(d)
 client=TestClient(app,base_url='http://127.0.0.1:8765');image=io.BytesIO();Image.new('RGB',(100,80),'#4e8768').save(image,'PNG')
 r=client.post('/api/projects/photo-test/assets',files=[('files',('SYNTHETIC.png',image.getvalue(),'image/png'))],data={'role':'photo'});assert r.status_code==200,r.text
 d=r.json();s=client.get('/api/projects/photo-test/photo-evidence').json();assert len(s['photos'])==1 and len(s['targets'])==3
 a=record('w1').model_dump(mode='json');a['asset_id']=s['photos'][0]['id']
 body=dict(revision=s['revision'],evidence_sha256=s['evidence_sha256'],operation='upsert',annotation=a)
 r=client.post('/api/projects/photo-test/photo-evidence',json=body);assert r.status_code==200,r.text
 assert r.json()['building']==d['building'] and r.json()['settings']==d['settings']
 assert client.post('/api/projects/photo-test/photo-evidence',json=body).status_code==409
 saved=client.get('/api/projects/photo-test/photo-evidence').json();assert saved['annotations'][0]['current']
 assert client.get(saved['photos'][0]['preview_url']).status_code==200
 archive=dict(revision=saved['revision'],evidence_sha256=saved['evidence_sha256'],operation='archive',annotation_id=a['id'])
 assert client.post('/api/projects/photo-test/photo-evidence',json=archive).status_code==200
 assert client.get('/api/projects/photo-test/photo-evidence').json()['annotations'][0]['archived']

def test_handoff_contains_photo_links_without_claiming_visit():
 d=change(model(),record());bundle=intake_flow.handoff(d)
 assert bundle['photo_evidence']['annotations'][0]['part_id']=='wall'
 assert not bundle['visits'] and bundle['processing']['calculation_performed'] is False

def test_real_pozlovice_target_inventory_has_every_physical_window_and_door():
 snapshot=Path('artifacts/photo-model-review-2026-10-29/project-before.json')
 if not snapshot.exists():pytest.skip('Local real-data regression snapshot is not distributed.')
 d=Document.model_validate_json(snapshot.read_text());s=p.state(d)
 physical={x['id'] for x in d.building['parts'] if x['kind'] in ('window','door','facade','partition')}
 represented={id_ for t in s['targets'] for id_ in t['part_ids']}
 assert physical<=represented and not s['photos'] and len(s['targets'])>100

def test_one_photo_polygon_covers_several_targets_and_stales_if_any_changes():
 d=model();a=record(target_ids=['wall','w2','door'],label='SYNTHETIC whole front',model_point=(1,0,1));before=d.model_dump(mode='json');out=change(d,a)
 saved=p.state(out)['annotations'][0]
 assert saved['current'] and saved['target_label']=='SYNTHETIC whole front'
 assert set(saved['part_ids'])=={'wall','w1','w2','door'} and len(saved['target_ids'])==3
 assert out.building==d.building and out.rooms==d.rooms
 for id_ in ('wall','w1','w2','door'):
  moved=out.model_copy(deep=True);next(x for x in moved.building['parts'] if x['id']==id_)['vertices'][0][2]+=.1
  assert not p.state(moved)['annotations'][0]['current']
 assert d.model_dump(mode='json')==before


def test_area_target_order_and_opening_piece_aliases_are_canonical():
 d=model();a=record(target_ids=['wall','w1','w2','door']);first=change(d,a)
 b=a.model_copy(update={'target_ids':['door','w2','wall']});second=change(d,b)
 x=p.ledger(first).annotations[a.id];y=p.ledger(second).annotations[a.id]
 assert x.target_geometry_sha256==y.target_geometry_sha256 and x.part_ids==y.part_ids
 assert len(x.target_ids)==3
 with pytest.raises(ValueError,match='součástí'):change(d,record(target_ids=['w1']))
 with pytest.raises(ValueError,match='neexistuje'):change(d,record(target_ids=['wall','missing']))


def test_old_single_target_records_remain_current_without_migration():
 a=record('w2');out=change(model(),a)
 original=p.ledger(out).annotations[a.id].target_geometry_sha256
 out.photo_evidence['annotations'][a.id].pop('target_ids');out.photo_evidence['annotations'][a.id].pop('label')
 s=p.state(out)['annotations'][0]
 assert s['current'] and s['target_geometry_sha256']==original and s['part_ids']==['w1','w2']
