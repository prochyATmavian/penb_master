"""Question history is not input transfer or normative acceptance."""
import copy
import pytest
from pydantic import ValidationError
from backend import penb, penb_questions as q, penb_workflow as w, store
from backend.models import demo_document
from test_penb_workflow import supplied, replace


def missing_capacity():
    doc=supplied(demo_document('question-contract'))
    return replace(doc,'opaque',lambda row:row['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k'))


def question(doc):
    return next(row for row in q.state(doc)['questions'] if row['path']=='constructions.wall.capacity_j_m2k')


def record(doc,status,**kwargs):
    row=question(doc)
    return q.record(doc,q.RecordRequest(revision=doc.revision,events=[dict(
        question_id=row['question_id'],context_sha256=row['context_sha256'],status=status,
        note='Explicit test of preserved answers, not real building evidence.',**kwargs)]))


def accept_request(doc,**changes):
    preview=q.acceptance_preview(doc)
    body=dict(revision=doc.revision,preview_sha256=preview['preview_sha256'],
        critical_operand_paths=preview['critical_operand_paths'],reviewer_role='agent',
        note='Reviewed explicit transport fixture values; this does not accept a real PENB.',
        acknowledgement='input_review_only_not_normative_acceptance')
    body.update(changes)
    return q.AcceptanceRequest(**body)


def test_exact_missing_path_is_not_hidden_by_generic_group_question():
    doc=missing_capacity();report=w.report(doc);row=report['questions'][0]
    exact=question(doc)
    assert row['id']=='opaque'  # Preserve the old API group identifier.
    assert row['missing_parameters']==['constructions.wall.capacity_j_m2k']
    assert row['question_ids']==[exact['question_id']]
    assert exact['path'] in row['consequence']
    assert exact['status']=='unasked' and exact['should_ask']
    assert not exact['required_input_satisfied']


def test_asked_and_unknown_survive_save_reload_without_satisfying_inputs(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('question-contract'))
    prepared=replace(supplied(base),'opaque',lambda row:row['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k'))
    doc=store.save(prepared,expected=base.revision)
    doc=store.save(record(doc,'asked'),expected=doc.revision)
    assert question(store.get(doc.id))['status']=='asked'
    assert not w.report(doc)['questions']
    with pytest.raises(ValueError,match='znovu'):
        record(doc,'asked')
    doc=store.save(record(doc,'unknown'),expected=doc.revision)
    restored=store.get(doc.id);report=w.report(restored)
    assert question(restored)['status']=='unknown'
    assert not report['questions']
    assert not report['building_inputs']['complete']
    assert not report['calculation']['ready_for_working_preview']
    assert not q.acceptance_preview(restored)['ready']
    assert [e['status'] for e in q.state(restored)['history']]==['asked','unknown']
    assessment=penb.state(restored)
    assert not assessment['questions']
    assert assessment['question_lifecycle']['questions'][0]['status']=='unknown'
    assert not assessment['question_lifecycle']['questions'][0]['required_input_satisfied']


def test_answer_does_not_write_configuration_or_close_required_parameter():
    doc=missing_capacity();before=copy.deepcopy(penb.input_map(doc))
    answered=record(doc,'answered',answer=123456)
    assert penb.input_map(answered)==before
    assert question(answered)['status']=='answered_pending_transfer'
    assert not w.report(answered)['questions']
    assert not w.report(answered)['building_inputs']['complete']
    with pytest.raises(ValueError,match='neúplné'):
        q.accept(answered,accept_request(answered))


def test_unknown_is_reopened_only_for_changed_source_context():
    doc=record(missing_capacity(),'unknown')
    old=question(doc)
    changed=replace(doc,'opaque',lambda row:row.update(source_note='New inspected survey with additional construction evidence.'))
    new=question(changed)
    assert new['question_id']==old['question_id']
    assert new['context_sha256']!=old['context_sha256']
    assert new['should_ask'] and new['status']=='unasked'
    assert q.state(changed)['history'][0]['resolution_status']=='stale_context'


def test_conflicting_answers_are_retained_without_last_write_wins():
    doc=record(missing_capacity(),'answered',answer=110000)
    doc=record(doc,'conflict',answer=[110000,165000])
    report=q.state(doc)
    assert [e['answer'] for e in report['history']]==[110000,[110000,165000]]
    assert question(doc)['status']=='conflict'
    assert not w.report(doc)['building_inputs']['complete']
    with pytest.raises(ValidationError,match='alespoň dvě'):
        record(doc,'conflict',answer=[110000])


def test_real_input_transfer_closes_issue_but_retains_answer_history():
    doc=record(missing_capacity(),'answered',answer=110000)
    transferred=replace(doc,'opaque',lambda row:row['value']['calculation']['constructions']['wall'].update(capacity_j_m2k=110000))
    report=w.report(transferred)
    assert report['building_inputs']['complete']
    assert not report['question_lifecycle']['questions']
    history=report['question_lifecycle']['history'][0]
    assert history['resolution_status']=='issue_no_longer_reported'
    assert history['answer']==110000 and not history['resolution_is_normative_acceptance']
    assert report['calculation']['configuration']['constructions']['wall']['capacity_j_m2k']==110000


def test_event_refuses_wrong_revision_context_and_unknown_question():
    doc=missing_capacity();item=question(doc)
    body=dict(question_id=item['question_id'],context_sha256=item['context_sha256'],status='unknown',note='Explicit unknown test answer.')
    for changes in [dict(question_id='pq-made-up'),dict(context_sha256='0'*64)]:
        with pytest.raises(ValueError,match='aktuální'):
            q.record(doc,q.RecordRequest(revision=doc.revision,events=[{**body,**changes}]))
    with pytest.raises(ValueError,match='revizí'):
        q.record(doc,q.RecordRequest(revision=doc.revision-1,events=[body]))
    with pytest.raises(ValidationError):
        q.RecordRequest(revision=doc.revision,events=[{**body,'answer':0}])


def test_event_sources_must_exist_and_changed_answer_source_reopens_question():
    doc=record(missing_capacity(),'asked');item=question(doc)
    event=dict(question_id=item['question_id'],context_sha256=item['context_sha256'],status='unknown',
        note='Survey note explicitly cannot establish the hidden capacity.',
        source_refs=[dict(asset_id='survey',page=1,locator='Survey conclusion paragraph',method='text')])
    with pytest.raises(ValueError,match='neexistující originál'):
        q.record(doc,q.RecordRequest(revision=doc.revision,events=[event]))
    doc.evidence.append(dict(id='survey',kind='document',filename='survey.txt',sha256='a'*64,pages=1))
    event['context_sha256']=question(doc)['context_sha256']
    doc=q.record(doc,q.RecordRequest(revision=doc.revision,events=[event]))
    assert not question(doc)['should_ask']
    doc.evidence[-1]['sha256']='b'*64
    assert question(doc)['should_ask']
    with pytest.raises(ValueError,match='aktuální'):
        q.record(doc,q.RecordRequest(revision=doc.revision,events=[event]))


def test_acceptance_requires_exact_list_and_fresh_preview():
    doc=supplied(demo_document('critical-operand-contract'))
    preview=q.acceptance_preview(doc)
    assert preview['ready'] and len(preview['critical_operand_paths'])>20
    assert all(r['transfer_verified'] for r in preview['critical_operands'])
    for change in [dict(critical_operand_paths=preview['critical_operand_paths'][:-1]),
                   dict(critical_operand_paths=preview['critical_operand_paths']+['configuration.fake']),
                   dict(critical_operand_paths=preview['critical_operand_paths']+[preview['critical_operand_paths'][0]])]:
        with pytest.raises(ValueError,match='přesný seznam'):
            q.accept(doc,accept_request(doc,**change))
    with pytest.raises(ValueError,match='otisky'):
        q.accept(doc,accept_request(doc,preview_sha256='0'*64))
    with pytest.raises(ValueError,match='revizí'):
        q.accept(doc,accept_request(doc,revision=doc.revision-1))


def test_input_acceptance_is_saved_and_stales_on_any_later_revision(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('accepted-inputs'))
    doc=store.save(supplied(base),expected=base.revision)
    before=doc.revision
    doc=store.save(q.accept(doc,accept_request(doc)),expected=doc.revision)
    report=q.state(store.get(doc.id));receipt=report['input_review']['receipt']
    assert report['input_review']['current']
    assert receipt['accepted_input_revision']==before and receipt['receipt_revision']==doc.revision
    assert receipt['critical_operand_paths']==q.acceptance_preview(doc)['critical_operand_paths']
    assert not report['input_review']['normative_engine_accepted'] and not report['can_issue']
    doc=store.save(doc,expected=doc.revision)
    assert not q.state(doc)['input_review']['current']
    assert len(doc.penb['question_ledger']['acceptances'])==1


def test_changed_source_or_configuration_refuses_old_acceptance_without_revision_shortcut():
    doc=supplied(demo_document('stale-accepted-inputs'))
    request=accept_request(doc)
    changed=replace(doc,'reference_area',lambda row:row['value'].update(value_m2=91))
    with pytest.raises(ValueError,match='otisky'):
        q.accept(changed,request)
    changed=doc.model_copy(deep=True);changed.source_data=dict(version=1,facts=[],pages=[])
    with pytest.raises(ValueError,match='otisky'):
        q.accept(changed,request)


def test_question_contract_implementation_change_stales_acceptance(monkeypatch):
    doc=supplied(demo_document('changed-question-implementation'))
    request=accept_request(doc)
    monkeypatch.setattr(q,'IMPLEMENTATION_SHA256','f'*64)
    with pytest.raises(ValueError,match='otisky'):
        q.accept(doc,request)


def test_operand_transfer_uses_validated_values_and_opaque_construction_ids():
    audit=q.operand_bindings({'constructions':{'wall.external':{'u_w_m2k':.2}}},
        {'constructions.wall.external':'opaque'}, {'constructions':{'wall.external':{'u_w_m2k':.2,'other_default':1}}})
    assert audit['ready']
    assert audit['operands'][0]['path']=='configuration.constructions.wall.external'
    assert not audit['schema_defaults_are_source_evidence'] and not audit['solver_execution_verified']
    bad=q.operand_bindings({'heating':{'enabled':False}}, {'heating':'heating'}, {'heating':{'enabled':0}})
    assert not bad['ready']


def test_unavailable_and_engine_gaps_do_not_create_repeated_user_questions():
    doc=replace(supplied(demo_document('unavailable-input')), 'opaque',
        lambda row:row.update(status='unknown',value=None,basis='unknown',availability='unavailable'))
    report=w.report(doc)
    assert not any(item['group']=='opaque' for item in report['question_lifecycle']['pending_questions'])
    assert not report['building_inputs']['complete']
    doc=replace(supplied(demo_document('engine-only')), 'climate',lambda row:row['value'].update(sha256='a'*64))
    report=w.report(doc)
    assert report['building_inputs']['complete'] and not report['question_lifecycle']['questions']
    assert report['engine']['unsupported_inputs'] and not report['calculation']['ready_for_working_preview']


def test_new_reference_fields_have_explicit_evidence_owners():
    owners=w.contract()['fields_by_group']
    assert 'reference_selection_policy' in owners['opaque']
    assert 'reference_boundary_contexts' in owners['boundaries']
    assert 'requirement_reference_regime' in owners['purpose']
    doc=supplied(demo_document('reference-ownership'))
    report=w.report(doc)
    fields=report['calculation']['field_sources']
    assert fields['reference_selection_policy']=='opaque'
    assert fields['reference_boundary_contexts']=='boundaries'
    assert fields['requirement_reference_regime']=='purpose'
    assert not any(row['path'] in ['reference_selection_policy','reference_boundary_contexts','requirement_reference_regime']
        for row in report['building_inputs']['conflicts'])


def test_public_http_lifecycle_requires_real_transfer_and_exact_acceptance(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import app
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('http-question-contract'))
    prepared=replace(supplied(base),'opaque',lambda row:row['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k'))
    doc=store.save(prepared,expected=base.revision)
    url=f'/api/projects/{doc.id}/penb'
    with TestClient(app,base_url='http://127.0.0.1') as client:
        assert client.get('/api/penb/questions-schema').status_code==200
        raw=client.get(url+'/questions').json()
        item=next(r for r in raw['questions'] if r['path']=='constructions.wall.capacity_j_m2k')
        response=client.post(url+'/questions',json=dict(revision=doc.revision,events=[dict(
            question_id=item['question_id'],context_sha256=item['context_sha256'],status='answered',answer=110000,
            note='Explicit synthetic HTTP contract response; not a real survey or normative approval.')]))
        assert response.status_code==200,response.text
        doc=store.get(doc.id)
        response=client.get(url+'/workflow').json()
        assert not response['building_inputs']['complete'] and not response['questions']
        assert 'capacity_j_m2k' not in penb.input_map(doc)['opaque']['value']['calculation']['constructions']['wall']
        # Transfer uses the existing public endpoint, never the answer ledger.
        row=copy.deepcopy(penb.input_map(doc)['opaque'])
        row['value']['calculation']['constructions']['wall']['capacity_j_m2k']=110000
        response=client.post(url+'/inputs',json=dict(revision=doc.revision,inputs=[row],engine='custom'))
        assert response.status_code==200,response.text
        doc=store.get(doc.id)
        preview=client.post(url+'/input-review/preview',json=dict(revision=doc.revision))
        assert preview.status_code==200,preview.text
        preview=preview.json();assert preview['ready']
        request=accept_request(doc).model_dump(mode='json')
        response=client.post(url+'/input-review/accept',json={**request,'critical_operand_paths':request['critical_operand_paths'][:-1]})
        assert response.status_code==422,response.text
        response=client.post(url+'/input-review/accept',json=request)
        assert response.status_code==200,response.text
        current=client.get(url+'/questions').json()
        assert current['input_review']['current'] and not current['input_review']['normative_engine_accepted']
        assert current['history'][0]['answer']==110000
        assert current['history'][0]['resolution_status']=='issue_no_longer_reported'
        assert client.post(url+'/input-review/accept',json=request).status_code==409
