"""Integration acceptance of declared purpose and persistent input evidence.

These tests do not promote the engine's normative capability or vendor parity.
"""
import json,os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import store,penb,penb_questions as q,penb_workflow as w
from backend import penb_assessment as assess,penb_assessment_calc as calc
from backend.models import demo_document
from backend.app import app
from backend.penb_assessment_models import RunRequest
from backend.penb_document import DocumentData
from backend.penb_requirements import Route
from test_penb_document_data import metadata
from test_penb_questions import missing_capacity,question,record
from test_penb_workflow import supplied,replace
from penb_examples import candidate
from test_epb_building import BASIS


def fixture(purpose='major_change',after=90):
    doc=demo_document('purpose-specific-e2e')
    cfg=candidate(doc);cfg.include_sensitivity=False;cfg.include_gain_attribution=False
    cfg.energy_reference_area_m2=90
    cfg.document_data=DocumentData.model_validate(metadata(list(cfg.zones)))
    route=dict(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose=purpose,exemptions_claimed=False)
    if purpose in ['major_change','other_change']:
        route['change']=dict(source_basis=BASIS,original_energy_reference_area_m2=90,
            resulting_energy_reference_area_m2=after)
    cfg.requirement_route=Route.model_validate(route)
    return doc,cfg


def test_preview_refuses_wrong_reference_and_wrong_document_area():
    from backend.penb_project_adapter import compile_project
    doc,cfg=fixture();compiled=compile_project(doc,cfg)
    assert calc.reference_plan(compiled,cfg)['requirement_regime']=='existing_or_changed'
    cfg.requirement_reference_regime='nzeb_2022'
    with pytest.raises(ValueError,match='referenční režim odporuje'):
        calc.reference_plan(compiled,cfg)
    cfg.requirement_reference_regime=None
    cfg.requirement_route.change.resulting_energy_reference_area_m2=91
    with pytest.raises(ValueError,match='neodpovídá'):
        calc.reference_plan(compiled,cfg)
    cfg.requirement_route.change.resulting_energy_reference_area_m2=90
    cfg.document_data=None
    with pytest.raises(ValueError,match='plocha místností ji nenahrazuje'):
        calc.reference_plan(compiled,cfg)


def test_geometry_and_reference_identity_survive_json_storage_roundtrip():
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_models import Assessment
    from backend import penb_reference_calculation as refs
    doc,cfg=fixture()
    before=compile_project(doc,cfg)
    restored=type(doc).model_validate_json(doc.model_dump_json())
    restored_cfg=Assessment.model_validate_json(cfg.model_dump_json())
    after=compile_project(restored,restored_cfg)
    assert before['geometry_audit']['xml_sha256']==after['geometry_audit']['xml_sha256']
    assert before['actual'].model_dump(mode='json')==after['actual'].model_dump(mode='json')
    a=refs.build_references(before,cfg,requirement_regime='existing_or_changed')
    b=refs.build_references(after,restored_cfg,requirement_regime='existing_or_changed')
    assert {k:r['thermal_input_sha256'] for k,r in a.items()}=={k:r['thermal_input_sha256'] for k,r in b.items()}


def test_ledger_survives_old_client_and_rejects_edit_of_prior_answer(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('ledger-old-client'))
    original=store.save(replace(supplied(base),'opaque',lambda row:row['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k')),expected=base.revision)
    old_client=original.model_copy(deep=True)
    current=store.save(record(original,'unknown'),expected=original.revision)
    saved=store.save(old_client,expected=current.revision)
    assert question(saved)['status']=='unknown'
    assert len(saved.penb['question_ledger']['events'])==1
    corrupted=saved.model_copy(deep=True)
    corrupted.penb['question_ledger']['events'][0]['note']='Changed historical note without a new event'
    with pytest.raises(ValueError,match='historii dotazů'):
        store.save(corrupted,expected=saved.revision)
    assert store.get(saved.id).model_dump_json()==saved.model_dump_json()


def test_http_question_import_input_review_and_revision_lock(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    base=store.save(demo_document('ledger-http'))
    doc=store.save(replace(supplied(base),'opaque',lambda row:row['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k')),expected=base.revision)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        base=f'/api/projects/{doc.id}/penb'
        assert client.get('/api/penb/questions-schema').status_code==200
        questions=client.get(base+'/questions').json()
        item=next(r for r in questions['questions'] if r['path']=='constructions.wall.capacity_j_m2k')
        event={k:item[k] for k in ['question_id','context_sha256']}
        event.update(status='unknown',note='The construction cannot currently be surveyed.')
        response=client.post(base+'/questions',json=dict(revision=doc.revision,events=[event]))
        assert response.status_code==200,response.text
        current=store.get(doc.id)
        assert not client.get(base).json()['questions']
        assert not client.post(base+'/input-review/preview',json=dict(revision=current.revision)).json()['ready']
        assert client.post(base+'/questions',json=dict(revision=doc.revision,events=[event])).status_code==409
        complete=store.save(supplied(current),expected=current.revision)
        preview=client.post(base+'/input-review/preview',json=dict(revision=complete.revision)).json()
        assert preview['ready']
        body=dict(revision=complete.revision,preview_sha256=preview['preview_sha256'],
            critical_operand_paths=preview['critical_operand_paths'],reviewer_role='agent',
            note='Synthetic complete input review; no normative acceptance.',
            acknowledgement='input_review_only_not_normative_acceptance')
        response=client.post(base+'/input-review/accept',json=body)
        assert response.status_code==200,response.text
        state=client.get(base+'/questions').json()
        assert state['input_review']['current'] and not state['can_issue']
        store.save(store.get(doc.id),expected=complete.revision+1)
        assert not client.get(base+'/questions').json()['input_review']['current']


def test_actual_and_two_references_reach_annual_protocol_pdf_and_replay(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    doc,cfg=fixture();doc=store.save(doc)
    before=doc.model_dump_json()
    raw=cfg.model_dump(mode='json')
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json=dict(revision=doc.revision,configuration=raw))
        assert response.status_code==200,response.text
        preview=response.json()
        assert preview['reference_plan']['requirement_regime']=='existing_or_changed'
        inputs=preview['reference_inputs']
        assert inputs['classification']['thermal_input_sha256']!=inputs['requirement']['thermal_input_sha256']
        job=store.new_job(doc.id,'penb-assessment',doc.revision)
        assess.worker(job,doc,RunRequest(revision=doc.revision,configuration=cfg,
            preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft'),preview)
        saved=store.get_job(job['id']);assert saved['status']=='complete',saved.get('error')
        result=saved['result'];refs=result['reference_calculations']
        from xml.etree import ElementTree as ET
        xml_response=client.get(result['files']['enex-draft.xml'])
        assert xml_response.status_code==200 and ET.fromstring(xml_response.content).tag=='penb'
        export_audit=client.get(result['files']['enex-export-audit.json']).json()
        assert not export_audit['can_submit'] and not export_audit['development_blocking']
        assert export_audit['verification_status']=='active_export_implementation'
        assert export_audit['portal_submission']=='TODO_deferred_by_user'
        assert float(ET.fromstring(xml_response.content).findtext('mernaPotrebaTeplaVyt'))==pytest.approx(
            result['cases']['actual']['thermal']['annual_heating_need_kwh']/90,abs=.05)
        assert any(row['id']=='enex' and row['status']=='deferred' for row in result['verification'])
        assert len(result['cases'])==5
        assert refs['classification']['annual_heating_need_kwh']!=refs['requirement']['annual_heating_need_kwh']
        for purpose,expected in [('classification',.7),('requirement',1)]:
            assert refs[purpose]['parameters']['envelope_reduction_factor']==expected
            assert refs[purpose]['thermal_input_sha256']==inputs[purpose]['thermal_input_sha256']
            assert not refs[purpose]['complete_reference_calculation_accepted']
        req=result['requirement_indicators']
        assert req['delivered']['reference']==pytest.approx(result['cases']['reference_requirement']['systems']['annual_delivered_kwh']/90)
        assert result['indicators']['actual']['delivered']['reference']==pytest.approx(result['cases']['reference']['systems']['annual_delivered_kwh']/90)
        protocol=result['protocol']['requirement_assessment']
        assert protocol['reference_contract']['requirement_regime']=='existing_or_changed'
        assert next(r for r in protocol['checks'] if r['indicator']=='delivered')['maximum']==req['delivered']['reference']
        assert len(protocol['branches'])==3
        import fitz
        with fitz.open(stream=client.get(result['files']['report.pdf']).content,filetype='pdf') as pdf:
            text=''.join(page.get_text() for page in pdf)
            assert 'Samostatné výpočty referenčních budov' in text
            assert 'existing_or_changed' in text and 'changed_elements_and_systems' in text
        source=store.DATA/'penb-assessments'/doc.id/job['id']
        from scripts.replay_penb_assessment import replay
        reproduced=replay(source/'replay.zip')
        assert reproduced['cases']==5 and reproduced['hours_per_case']==8760
        if os.environ.get('REBUILD_PENB_QA_ROOT'):
            target=Path(os.environ['REBUILD_PENB_QA_ROOT'])/'purpose-specific-references'
            target.mkdir(parents=True,exist_ok=True)
            for name in ['report.pdf','result.json','configuration.json','protocol-data.json','replay.zip','enex-draft.xml','enex-export-audit.json']:
                (target/name).write_bytes((source/name).read_bytes())
            (target/'replay-verification.json').write_text(json.dumps(reproduced,ensure_ascii=False,indent=2))
        assert not result['can_issue'] and not result['full_czech_penb_validated']
        assert all(v=='' for v in result['protocol']['signature_block'].values())
    assert store.get(doc.id).model_dump_json()==before
