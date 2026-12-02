from copy import deepcopy

from fastapi.testclient import TestClient

from backend import intake_flow, intake_penb, penb, penb_pipeline, store
from backend.app import POOL, app
from backend.models import demo_document
from test_penb_document_data import metadata
from test_penb_legal_scope import request
from test_penb_workflow import replace, supplied


def prepared_document(doc=None):
    doc = supplied(doc or demo_document('synthetic-wizard-preflight'), profile='Obyt1', residential=True)
    scope = request(area=90)
    scope['building_id'] = doc.id
    return replace(doc, 'purpose', lambda row: row['value'].update(pipeline_request={'legal_scope': scope}))


def test_bookkeeping_does_not_expire_documented_operands():
    doc = prepared_document()
    assert set(penb.current_inputs(doc)) == set(penb.input_map(doc))
    audit_changed = doc.model_copy(update={'intake_flow': {'audit': {'reviews': {'checked': True}}, 'gaps': {}}})
    assert set(penb.current_inputs(audit_changed)) == set(penb.input_map(doc))
    assert penb.signature(audit_changed) != penb.signature(doc)
    answered = audit_changed.model_copy(update={'intake_flow': {'questionnaire': {'answers': {'heat': True}}}})
    assert not penb.current_inputs(answered)
    changed = doc.model_copy(deep=True)
    changed.rooms[0].height += .2
    assert not penb.current_inputs(changed)


def test_final_action_checks_document_inputs_and_launches_the_real_preflight(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    store.init()
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    base = store.save(demo_document('synthetic-wizard-preflight'))
    doc = store.save(prepared_document(base), expected=base.revision)
    url = f'/api/projects/{doc.id}/intake-flow/generate-penb'
    audit = {'complete': True}

    # Isolate the intake approval gate. Everything downstream uses the actual
    # typed PENB workflow, compilation and preview, with no annual solver.
    launches = []
    monkeypatch.setattr(POOL, 'submit', lambda *args: launches.append(args))
    incomplete = intake_penb.inspect(doc, audit, [])
    assert not incomplete['ready']
    assert any(item['path'] == 'configuration.document_data' for group in incomplete['groups'] for item in group['items'])
    monkeypatch.setattr(intake_flow, 'state', lambda _: {'calculation': incomplete})
    assert client.post(url, json=dict(revision=doc.revision, preview_sha256='a'*64)).status_code == 422
    assert not launches

    fields = metadata([room.id for room in doc.rooms])
    fields['postal_code'] = '11000'
    updated = replace(doc, 'identity', lambda row: row['value']['calculation'].update(document_data=fields))
    doc = store.save(updated, expected=doc.revision)
    result = intake_penb.inspect(doc, audit, [])
    assert result['ready'], result
    monkeypatch.setattr(intake_flow, 'state', lambda _: {'calculation': result})
    assert client.post(url, json=dict(revision=doc.revision-1, preview_sha256=result['preview_sha256'])).status_code == 409
    assert client.post(url, json=dict(revision=doc.revision, preview_sha256='b'*64)).status_code == 422
    assert not launches
    response = client.post(url, json=dict(revision=doc.revision, preview_sha256=result['preview_sha256']))
    assert response.status_code == 200, response.text
    job = response.json()
    assert job['intake_wizard'] and job['kind'] == 'penb-pipeline'
    worker, _, _, request_body, preview = launches[0]
    assert worker is penb_pipeline.worker
    assert request_body.preview_sha256 == preview['preview_sha256'] == result['preview_sha256']
    assert client.post(url, json=dict(revision=doc.revision, preview_sha256=result['preview_sha256'])).status_code == 422
    assert len(launches) == 1

    done = deepcopy(job)
    done.update(status='complete', result={'pipeline_readiness': {
        'can_generate_complete_unsigned_penb': True, 'rendered_current_template_verified': True,
    }, 'files': {'penb.pdf': '/verified.pdf'}})
    store.put_job(done)
    compact = store.jobs(doc.id, omit_penb_results=True)[0]
    assert compact['verified_penb_pdf'] == '/verified.pdf' and 'result' not in compact
