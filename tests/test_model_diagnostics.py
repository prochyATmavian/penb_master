import pytest
from backend import model_diagnostics as audit,geometry,reconstruction_review
from backend.models import Document,Room


def document():
    return Document(id='synthetic-diagnostic-test',name='Synthetic audit',revision=7,
        rooms=[Room(id='a',name='A',polygon=[(0,0),(4,0),(4,4),(0,4)],height=3),
               Room(id='b',name='B',polygon=[(4.1,0),(8,0),(8,4),(4.1,4)],height=3)],
        evidence=[dict(id='raw',filename='synthetic.glb',kind='mesh',sha256='test-only',pages=None)])


def test_real_capture_labels_never_waive_validation_and_original_is_preserved():
    d=document();before=d.model_dump(mode='json');saved=audit.capture(d,audit.Capture(revision=7,note='Synthetic actual validator capture'))
    assert d.model_dump(mode='json')==before
    state=audit.state(saved);assert len(state['items'])==1
    issue=state['items'][0]['issue'];decision=dict(id=issue['id'],status='estimated',value='0.1 m existing gap; ownership not measured',note='Synthetic working gap without a known partition assembly',next_action='Obtain measured partition faces and correspondence',source_refs=[dict(asset_id='raw',page=1)])
    reviewed=audit.review(saved,audit.Review(revision=7,snapshot_id=state['snapshot_id'],items=[decision]))
    result=audit.state(reviewed);assert result['review_current'] and result['items'][0]['still_reported']
    assert audit.issues(reviewed)==audit.issues(saved)
    assert reviewed.reconstruction['diagnostic_audit']['issues']==saved.reconstruction['diagnostic_audit']['issues']
    with pytest.raises(ValueError,match='stále existuje'):audit.review(saved,audit.Review(revision=7,snapshot_id=state['snapshot_id'],items=[{**decision,'status':'corrected'}]))
    with pytest.raises(ValueError,match='právě všechna'):audit.review(saved,audit.Review(revision=7,snapshot_id=state['snapshot_id'],items=[{**decision,'id':'fake'}]))
    with pytest.raises(ValueError,match='již existuje'):audit.capture(saved,audit.Capture(revision=7,note='Cannot replace the original audit'))
    changed=reviewed.model_copy(deep=True);changed.evidence[0]['sha256']='changed';assert not audit.state(changed)['review_current']


def test_corrected_needs_actual_change_and_distinguishes_validator_from_geometry(monkeypatch):
    d=document();saved=audit.capture(d,audit.Capture(revision=7,note='Synthetic initial room gap'))
    state=audit.state(saved);item=state['items'][0]['issue'];body=audit.Review(revision=7,snapshot_id=state['snapshot_id'],items=[dict(id=item['id'],status='corrected',note='Synthetic removal of a spurious validator finding',next_action='Retain this exact regression case for replay')])
    monkeypatch.setattr(audit,'issues',lambda doc:[])
    with pytest.raises(ValueError,match='Chybí skutečná'):audit.review(saved,body)
    monkeypatch.setattr(audit,'implementation',lambda:'synthetic-new-validator')
    r=audit.review(saved,body);proof=r.reconstruction['diagnostic_audit']['reviews'][-1]['items'][0]['proof']
    assert proof['kind']=='validator' and proof['absent_from_current_validation']
    assert audit.state(r)['review_current']


def test_facing_gap_rejects_corner_proximity_and_keeps_small_real_wall_spans():
    d=document();a,b=d.rooms
    gaps=geometry.facing_wall_gaps(a,b);assert len(gaps)==1 and gaps[0]['span_m']==pytest.approx(4)
    corner=b.model_copy(update={'polygon':[(4.1,4.1),(8,4.1),(8,8),(4.1,8)]})
    assert geometry.room_polygon(a).distance(geometry.room_polygon(corner))<.35
    assert geometry.facing_wall_gaps(a,corner)==[]
    assert not any('Mezera' in i['message'] for i in geometry.validate(d.model_copy(update={'rooms':[a,corner]}))['errors'])
    # Even a short real opposing face remains unresolved; never tune the span
    # threshold to remove inconvenient narrow faces in a particular project.
    short=b.model_copy(update={'polygon':[(4.1,3.99),(8,3.99),(8,8),(4.1,8)]})
    assert geometry.facing_wall_gaps(a,short)[0]['span_m']==pytest.approx(.01)


def test_contained_virtual_boundary_is_one_diagnostic_but_other_zones_remain():
    data=[dict(id='long',zone_ids=['a','b'],points=[[0,0],[0,2]],length_m=2,status='unverified'),
          dict(id='short',zone_ids=['b','a'],points=[[0,.5],[0,1]],length_m=.5,status='unverified'),
          dict(id='other',zone_ids=['b','c'],points=[[0,.5],[0,1]],length_m=.5,status='unverified')]
    result=geometry.canonical_virtual_boundaries(data)
    assert {i['id'] for i in result}=={'long','other'}
    assert result[0]['contained_source_ids']==['short']
    assert all('contained_source_ids' not in i for i in data)


def test_reconstruction_register_accepts_real_glb_asset_references_and_zone_ids():
    d=document();d.thermal_zones=[d.rooms[0].model_copy(update={'id':'derived-zone'})]
    item=dict(id='scan',topic='interior',status='documented',basis='trace',description='Geometry is encoded in original GLB',value='Metric source coordinates',uncertainty='Registration and real-world accuracy remain unknown',next_action='Verify one independent control distance',source_refs=[dict(asset_id='raw',page=1)],element_ids=['derived-zone'])
    body=reconstruction_review.Request(revision=7,scope='Actual source reference validation test',items=[item])
    saved=reconstruction_review.save(d,body);assert saved.reconstruction['evidence_review']['items'][0]['source_refs']==[dict(asset_id='raw',page=1)]
    item['source_refs'][0]['page']=2
    with pytest.raises(ValueError,match='neexistující'):reconstruction_review.save(d,reconstruction_review.Request(revision=7,scope=body.scope,items=[item]))


def test_api_capture_review_revision_guards_preserve_model_and_snapshot(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend import store
    from backend.app import app
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init();d=document();d.revision=0;d=store.save(d,expected=0)
    c=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}/model-diagnostics'
    response=c.post(url+'/capture',json=dict(revision=d.revision,note='Capture actual synthetic API findings'));assert response.status_code==200,response.text
    saved=response.json();state=c.get(url).json();assert len(state['items'])==1
    decision=dict(id=state['items'][0]['issue']['id'],status='missing',note='Unknown real-world boundary behind the synthetic gap',next_action='Obtain a measured wall-to-wall interface and source correspondence')
    response=c.post(url+'/review',json=dict(revision=saved['revision'],snapshot_id=state['snapshot_id'],items=[decision]));assert response.status_code==200,response.text
    assert response.json()['rooms']==saved['rooms'] and response.json()['approved_revision'] is None
    assert c.get(url).json()['items'][0]['still_reported']
    assert c.post(url+'/review',json=dict(revision=saved['revision'],snapshot_id=state['snapshot_id'],items=[decision])).status_code==409
