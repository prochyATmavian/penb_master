"""Synthetic functional tests. No assertion of an actual visit or expert review."""
import copy
import pytest
from fastapi.testclient import TestClient
from backend import data_collection as c,store,model_review
from backend.models import Document,Room,Opening
from backend.app import app

def model():
    return Document(id='collection-test',name='Synthetic survey test',rooms=[Room(id='r',name='Synthetic office',polygon=[(0,0),(10,0),(10,8),(0,8)],story=1,height=3,
        openings=[Opening(id='w',wall=0,offset=2,width=2,height=1,sill=1)])])

def change(d,op,payload=None):
    q=c.Change(revision=d.revision,collection_sha256=c.state(d)['collection_sha256'],operation=op,payload=payload or {})
    return c.apply(d,c.Apply(**q.model_dump(),preview_sha256=c.preview(d,q)['preview_sha256']))

def populated():return change(model(),'prepare')

def edited(d,id_=None):
    l=c.ledger(d);t=l.types[id_ or next(i for i,x in l.types.items() if x.kind=='wall')]
    t.u=c.NumberValue(value=1.25,origin='expert_estimate',note='Synthetic expert scenario, not a measured wall or real building.')
    return change(d,'upsert_type',t.model_dump(mode='json')),t.id

def accepted(d,id_):
    t=next(t for t in c.state(d)['types'] if t['id']==id_)
    return c.review(d,c.ReviewRequest(revision=d.revision,type_id=id_,snapshot_sha256=t['snapshot_sha256'],decision='accepted',specialist='SYNTHETIC TEST REVIEWER',note='Synthetic review on disposable test data; exact hidden layers remain unknown.',confirm_review=True))

def test_exact_gross_minus_openings_not_mesh_shell_and_read_only():
    d=model();before=d.model_dump();s=c.state(d);assert d.model_dump()==before
    wall=next(r for r in s['rows'] if r['id']=='surface:r_wall_0_0')
    assert wall['gross_area_m2']==pytest.approx(30)
    assert wall['openings_area_m2']==pytest.approx(2)
    assert wall['net_area_m2']==pytest.approx(28)
    assert sum(r['net_area_m2'] for r in s['rows'] if r['kind']=='window')==pytest.approx(2)
    assert not s['energy_inputs_applied'] and not s['collection_ready_for_transfer']

def test_shared_internal_face_and_opening_counted_once():
    d=model();d.rooms[0].openings=[];d.rooms.append(Room(id='s',name='Adjacent synthetic space',polygon=[(10,0),(15,0),(15,8),(10,8)],height=3,story=1))
    s=c.state(d);internal=[r for r in s['rows'] if r['boundary']=='Surface']
    assert len(internal)==1 and internal[0]['gross_area_m2']==pytest.approx(24)

def test_prepare_is_idempotent_and_does_not_invent_values_or_visits():
    d=populated();s=c.state(d);again=change(d,'prepare');a=c.state(again)
    assert len(a['types'])==len(s['types']) and len(a['tasks'])==len(s['tasks'])
    assert not a['visits'] and all(t['u']['value'] is None and t['material']['value'] is None for t in a['types'])
    assert a['summary']['unassigned_rows']==0 and not a['summary']['duplicate_rows']
    assert d.rooms==model().rooms and d.settings==model().settings and d.model_review is None

def test_expert_acceptance_is_independent_of_origin_and_does_not_require_invented_layers():
    d,id_=edited(populated());out=accepted(d,id_);s=c.state(out);t=next(t for t in s['types'] if t['id']==id_)
    assert t['u']['origin']=='expert_estimate' and t['review_status']=='accepted'
    assert t['material']['value'] is None and t['assembly_level']=='unknown' and not t['assembly_known']
    assert not t['energy_inputs_applied'] and out.construction_inputs is None and out.model_review is None
    assert s['summary']['accepted_energy_area_m2']==pytest.approx(t['net_area_m2'])

def test_changed_value_source_or_geometry_stales_review_and_reopens_linked_task():
    d,id_=edited(populated());d=accepted(d,id_)
    for patch in ('value','source','geometry'):
        out=d.model_copy(deep=True)
        if patch=='value':out.data_collection['types'][id_]['u']['value']=.9
        elif patch=='source':out.evidence=[dict(id='new',filename='new.txt',kind='document',sha256='x',pages=1)]
        else:out.rooms[0].height=3.1
        s=c.state(out);assert next(t for t in s['types'] if t['id']==id_)['review_status']=='stale'
        assert next(t for t in s['tasks'] if t['type_id']==id_)['effective_status']=='needs_more'

def test_unconfirmed_visit_or_missing_source_cannot_impersonate_evidence():
    d=populated()
    with pytest.raises(ValueError,match='Dokončenou'):change(d,'plan_visit',dict(id='v',label='Synthetic visit',status='completed'))
    obs=dict(id='obs',target_kind='project',target_id=d.id,subject='material',value='Synthetic tapped wall',origin='site_observation',author='Synthetic test',state='existing',note='Synthetic onsite statement without a completed visit.')
    with pytest.raises(ValueError,match='prohlídku'):change(d,'upsert_observation',obs)
    obs.update(origin='document')
    with pytest.raises(ValueError,match='zdroj'):change(d,'upsert_observation',obs)
    with pytest.raises(ValueError,match='prohlídku'):change(d,'resolve_task',dict(id='site-visit',status='resolved',resolution='Synthetic attempt without a real visit.'))

def test_split_and_merge_are_atomic_and_never_drop_quantities():
    d=populated();l=c.ledger(d);id_=next(i for i,t in l.types.items() if t.kind=='wall');row=l.types[id_].row_ids[0]
    out=change(d,'split_type',dict(type_id=id_,row_ids=[row],new_id='separate',name='Separate synthetic wall'))
    s=c.state(out);assert s['summary']['unassigned_rows']==0 and not s['summary']['duplicate_rows']
    out=change(out,'merge_types',dict(type_ids=[id_,'separate']));assert c.state(out)['summary']['unassigned_rows']==0
    t=c.ledger(out).types[id_];t.row_ids.append(t.row_ids[0])
    with pytest.raises(ValueError):change(out,'upsert_type',t.model_dump(mode='json'))

def test_api_persistence_optimistic_guard_visit_and_review_cannot_be_forged(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());client=TestClient(app,base_url='http://127.0.0.1:8765');url='/api/projects/'+d.id+'/data-collection'
    s=client.get(url).json();q=dict(revision=d.revision,collection_sha256=s['collection_sha256'],operation='prepare',payload={})
    pre=client.post(url+'/preview',json=q);assert pre.status_code==200
    res=client.post(url+'/apply',json={**q,'preview_sha256':pre.json()['preview_sha256']});assert res.status_code==200
    assert client.post(url+'/apply',json={**q,'preview_sha256':pre.json()['preview_sha256']}).status_code==409
    d=store.get(d.id);out,id_=edited(d);d=store.save(out,expected=d.revision,actor='data-collection')
    forged=accepted(d,id_)
    with pytest.raises(ValueError,match='vyhrazené'):store.save(forged,expected=d.revision)
    with pytest.raises(ValueError,match='člověk'):store.save(forged,expected=d.revision,actor='data-collection')
    t=next(t for t in client.get(url).json()['types'] if t['id']==id_)
    res=client.post(url+'/reviews',json=dict(revision=d.revision,type_id=id_,snapshot_sha256=t['snapshot_sha256'],decision='accepted',specialist='SYNTHETIC REVIEWER',note='Disposable API test, not a real professional acceptance.',confirm_review=True));assert res.status_code==200,res.text
    d=store.get(d.id);assert next(t for t in c.state(d)['types'] if t['id']==id_)['review_status']=='accepted'
    lost=d.model_copy(deep=True);lost.data_collection=None;store.save(lost,expected=d.revision)
    assert store.get(d.id).data_collection['reviews']

def test_completed_visit_and_scoped_observation_with_real_uploaded_photo_record(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=model();d.evidence=[dict(id='p',filename='synthetic.png',kind='photo',sha256='a'*64)];d=store.save(d)
    client=TestClient(app,base_url='http://127.0.0.1:8765');url='/api/projects/'+d.id+'/data-collection';s=client.get(url).json()
    visit=dict(id='v',label='SYNTHETIC fixture visit',status='completed',date='2020-01-01',specialist='SYNTHETIC TESTER',note='Synthetic test record; never a claim about actual field work.',photo_ids=['p'],target_ids=['r'])
    res=client.post(url+'/visits',json=dict(revision=d.revision,collection_sha256=s['collection_sha256'],visit=visit,confirm_site_visit=True));assert res.status_code==200,res.text
    d=store.get(d.id);out=change(d,'upsert_observation',dict(id='obs',target_kind='space',target_id='r',origin='site_observation',visit_id='v',subject='material',value='Synthetic observation, hidden composition unknown.',note='Non destructive synthetic observation for the test only.',author='SYNTHETIC TESTER',state='existing'))
    assert c.state(out)['observations'][0]['context']['story_label']=='1. NP'

def test_collection_changes_do_not_invalidate_geometry_review():
    d=model();before=model_review.signature(d);d=populated();assert model_review.signature(d)==before
    d,_=edited(d);assert model_review.signature(d)==before

def test_native_parts_without_analytical_faces_remain_in_material_inventory():
    from test_drawing_workspace import model as drawing_model
    d=drawing_model();part=copy.deepcopy(d.building['parts'][0]);part.update(id='synthetic-partition',kind='partition',name='Synthetic internal partition');d.building['parts'].append(part)
    d=change(d,'prepare');s=c.state(d)
    parts={p['id'] for p in d.building['parts'] if p['kind'] in ('facade','partition','slab','roof','window','door','stair')}
    assert parts=={i for t in s['types'] for i in t['target_ids']}
    assert s['summary']['unassigned_physical_parts']==0
    assert all(t['quantity_status']=='not_in_energy_takeoff' for t in s['types'] if not t['rows'])
    assert any('synthetic-partition' in t['target_ids'] and not t['rows'] for t in s['types'])

def test_empty_physical_type_and_fabricated_complete_layers_cannot_be_accepted():
    from test_drawing_workspace import model as drawing_model
    d=drawing_model();part=copy.deepcopy(d.building['parts'][0]);part.update(id='synthetic-partition',kind='partition',name='Synthetic internal partition');d.building['parts'].append(part)
    d=change(d,'prepare');t=next(t for t in c.state(d)['types'] if not t['rows'])
    with pytest.raises(ValueError,match='prázdný'):accepted(d,t['id'])
    raw=c.ledger(d).types[t['id']].model_dump(mode='json');raw.update(assembly_level='complete',layers=[{'name':'Hypothetical layer'}])
    with pytest.raises(ValueError,match='tloušťky'):change(d,'upsert_type',raw)

def test_onsite_measurement_in_proposal_requires_explicit_retained_existing_scope():
    d=model();d.evidence=[dict(id='plan',filename='synthetic.txt',kind='document',pages=1,sha256='a'*64)]
    d.source_data=dict(version=1,facts=[],pages=[],model_context=dict(state='proposed',note='Synthetic proposed building for model-state regression.',source_refs=[dict(asset_id='plan',page=1,locator='Synthetic proposed scope',method='text')],source_hashes={'plan':'a'*64}))
    d=change(d,'prepare');visit=c.VisitRequest(revision=d.revision,collection_sha256=c.state(d)['collection_sha256'],confirm_site_visit=True,
        visit=c.Visit(id='v',label='Synthetic visit',status='completed',date='2020-01-01',specialist='SYNTHETIC TESTER',note='Synthetic observation only for retained existing walls.'))
    d=c.record_visit(d,visit);t=next(t for t in c.ledger(d).types.values() if t.kind=='wall')
    t.thickness=c.NumberValue(value=.45,origin='site_measurement',visit_id='v',note='Synthetic measurement of an existing retained construction.')
    with pytest.raises(ValueError,match='Prohlídka nedokládá'):change(d,'upsert_type',t.model_dump(mode='json'))
    t.existing_retained=True;out=change(d,'upsert_type',t.model_dump(mode='json'))
    assert c.ledger(out).types[t.id].thickness.origin=='site_measurement'

def test_ui_project_summary_preserves_selection_without_downloading_all_models(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d=store.save(model());client=TestClient(app,base_url='http://127.0.0.1:8765')
    full=client.get('/api/projects').json();summary=client.get('/api/projects?summary=true').json()
    assert full[0]['rooms'] and summary[0]['id']==d.id and summary[0]['name']==d.name
    assert 'rooms' not in summary[0] and 'building' not in summary[0] and 'evidence' not in summary[0]
    assert store.get(d.id).rooms==d.rooms
