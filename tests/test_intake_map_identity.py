import copy
import pytest
from fastapi.testclient import TestClient
from backend import intake_flow as flow,intake_questions as q,intake_audit as audit,store
from backend.app import app
from test_intake_audit import building,finished

def location(doc,**patch):
    return flow.record_location(doc,flow.LocationRequest(revision=doc.revision,address='SYNTHETIC testovací budova',latitude=49.8,longitude=15.3,**patch))

def test_map_selection_reuses_identity_and_preserves_audited_sources(building):
    doc=finished(building);before=copy.deepcopy(doc.model_dump());form=q.state(doc)
    out=location(doc);new=q.state(out);identity=next(item for item in new['questions'] if item['requirement_id']=='identity.address')
    assert new['available'] and new['external_sha256']==form['external_sha256']
    answer=new['answers'][identity['id']]
    assert answer['value']['use_map_location'] and answer['basis']=='user_map_selection'
    assert answer['selected_location']['legal_identifiers_verified'] is False
    assert identity['map_identity']['latitude']==49.8 and 'znovu' in identity['instruction']
    assert not q.ledger(out).get('answers') # Read-only derived response; no invented user answer batch.
    asset=out.evidence[-1];assert asset['map_location'] and asset['owner_requirement_ids']==['identity.address','climate.dataset']
    raw=(store.DATA/'evidence'/out.id/asset['id']/asset['filename']).read_text();assert 'user_map_selection' in raw
    assert audit.state(out)['original_counts']==audit.state(doc)['original_counts']
    assert out.rooms==doc.rooms and out.source_data==doc.source_data and out.approved_revision==doc.approved_revision
    assert doc.model_dump()==before
    # Explicit map answers cannot be forged for an outdated point or another requirement.
    request=dict(revision=out.revision,questionnaire_sha256=new['questionnaire_sha256'],answers=[dict(question_id=identity['id'],value=answer['value'])])
    q.record(out,q.Record(**request),defer=True)
    request['answers'][0]['value']={**answer['value'],'location_sha256':'0'*64}
    with pytest.raises(ValueError,match='aktuální'):q.record(out,q.Record(**request),defer=True)

def test_legacy_saved_map_is_reused_and_existing_document_answers_are_retained(building):
    doc=finished(building);doc.intake_flow={**(doc.intake_flow or {}),'location':dict(address='',latitude=49.8,longitude=15.3)}
    form=q.state(doc);identity=next(item for item in form['questions'] if item['requirement_id']=='identity.address')
    assert form['answers'][identity['id']]['value']['use_map_location']
    actual=q.record(doc,q.Record(revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],answers=[dict(question_id=identity['id'],value=dict(document=dict(asset_id='building',page=1)))]),defer=True)
    assert q.state(actual)['answers'][identity['id']]['value']==dict(document=dict(asset_id='building',page=1))
    # A mere weather coordinate or map camera is not a confirmed building choice.
    doc.intake_flow=None;doc.settings.latitude=49.8;doc.settings.longitude=15.3
    assert q.map_identity(doc) is None

def test_map_before_first_audit_does_not_unlock_questions_and_api_guards_revision(building):
    out=location(building);assert not q.state(out)['available'] and not audit.state(out)['complete']
    saved=store.save(building);client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{saved.id}/intake-flow/location'
    body=dict(revision=saved.revision,address='',latitude=49.8,longitude=15.3)
    response=client.post(url,json=body);assert response.status_code==200,response.text
    assert client.post(url,json=body).status_code==409
    assert response.json()['settings']['location_label']=='Budova vybraná na mapě'
