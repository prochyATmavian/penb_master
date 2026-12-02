"""Real API/source and failed-job checkpoint transport; no annual/PENB claim."""
from copy import deepcopy
from pathlib import Path
import json,shutil
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from backend import store,penb_alternative_study as studies,penb_alternative_jobs as jobs,penb_alternative_intake as intake
from backend import app as application,penb_pipeline,penb_pipeline_checkpoint as checkpoints
ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def source(tmp_path,monkeypatch,refresh_archived_penb_inputs):
    from backend import epb_building,epb_research,penb_hourly,penb_systems,penb_pipeline_calculation
    data=tmp_path/'data';shutil.copytree(ROOT/'artifacts/penb-h1-implementation-2026-10-30/h2-pv-scenario015/prepared015/data',data)
    monkeypatch.setattr(store,'DATA',data)
    def forbidden(*a,**kw):pytest.fail('API/control tests must not run a year')
    for m in(epb_building,epb_research,penb_hourly,penb_systems,penb_pipeline_calculation):
        if hasattr(m,'calculate'):monkeypatch.setattr(m,'calculate',forbidden)
    archived=store.get(store.list_projects()[0]['id'])
    doc=store.save(refresh_archived_penb_inputs(archived),expected=archived.revision)
    study=next(iter(doc.penb[intake.REGISTRY].values()))
    return doc,study


@pytest.mark.parametrize('queue_transport', [False, True])
def test_source_API_and_queue_do_not_mutate_project_or_accept_H(source,monkeypatch,queue_transport):
    doc,study=source;before=doc.model_dump_json();submitted=[]
    monkeypatch.setattr(application.POOL,'submit',lambda *args:submitted.append(args))
    if queue_transport:
        # Isolate successful dispatch from static method review. The other
        # parameter exercises the real admission decision on the source.
        monkeypatch.setattr(studies,'preview',lambda *_: dict(
            ready_to_calculate=True, preview_sha256='1'*64, full_four_family_H_accepted=False))
    with TestClient(application.app,base_url='http://127.0.0.1')as client:
        schema=client.get('/api/penb/alternative-studies/calculation-schema').json()
        assert schema['run']['additionalProperties']is False and not schema['request_accepts_energy_results']
        url=f'/api/projects/{doc.id}/penb/alternative-studies'
        preview=client.post(url+'/calculation-preview',json=dict(revision=doc.revision,study_id=study['id']))
        assert preview.status_code==200,preview.text
        r=preview.json();assert not r['full_four_family_H_accepted']
        body=dict(revision=doc.revision,study_id=study['id'],preview_sha256=r['preview_sha256'])
        response=client.post(url+'/run',json=body)
        if not r['ready_to_calculate']:
            assert not queue_transport and r['source_intake_complete']
            assert response.status_code == 422 and not submitted and store.jobs(doc.id) == []
            assert store.get(doc.id).model_dump_json() == before
            return
        assert response.status_code==200,response.text
        job=response.json();assert job['status']=='queued'and job['source_request']==body
        assert len(submitted)==1 and submitted[0][0]is jobs.worker
        assert submitted[0][1]['id']==job['id']and submitted[0][2].model_dump(mode='json')==body
        state=client.get(url+'/runs').json();assert state['runs'][0]['id']==job['id']and not state['can_issue']
        response=client.post(url+'/run',json=body);assert response.status_code==422,response.text
        assert len(submitted)==1
    assert store.get(doc.id).model_dump_json()==before


@pytest.mark.parametrize('extra',[dict(approved=True),dict(candidate_cases={}),dict(result_observer='anything'),dict(annual_saving_czk=1.)])
def test_API_rejects_results_approvals_or_observer_from_client(source,extra):
    doc,study=source;body=dict(revision=doc.revision,study_id=study['id'],preview_sha256='0'*64,**extra)
    with TestClient(application.app,base_url='http://127.0.0.1')as client:
        response=client.post(f'/api/projects/{doc.id}/penb/alternative-studies/run',json=body)
        assert response.status_code==422,response.text
    assert store.jobs(doc.id)==[]


@pytest.mark.parametrize('old_route',[application.penb_pipeline_run,application.working_penb_run])
def test_new_job_kind_blocks_both_established_calculation_entry_points(source,old_route):
    doc,study=source;job=store.new_job(doc.id,jobs.KIND,doc.revision)
    with pytest.raises(ValueError,match='již běží'):
        old_route(doc.id,SimpleNamespace(revision=doc.revision))
    assert store.jobs(doc.id)==[job]


def test_failed_review_keeps_native_calculation_checkpoint_without_claiming_PASS(source,monkeypatch):
    doc,study=source;before=doc.model_dump_json();request=studies.RunRequest(revision=doc.revision,study_id=study['id'],preview_sha256='0'*64)
    from backend import penb_alternative_pv as provider
    prepared=provider.prepare(doc.id,doc.revision,study['id'],study['candidates'][0]['id'])
    # This double supplies deliberately INCOMPLETE operands and then FAILS;
    # it measures transport on rejection and never grants a fake method PASS.
    def rejected(project_id,req,*,progress,result_observer):
        progress('observer_rejection_test',0)
        current=prepared['before']
        result_observer('candidate','before',current['configuration'],current['compiled'],dict(deliberately_incomplete_test=True))
        raise ValueError('Expected downstream review rejection')
    monkeypatch.setattr(studies,'run',rejected)
    job=store.new_job(doc.id,jobs.KIND,doc.revision);jobs.worker(job,request)
    saved=store.get_job(job['id']);assert saved['status']=='failed'and saved['result']is None
    assert 'Expected downstream'in saved['error']and 'before'in saved['calculation_checkpoints']['candidate']
    path=store.DATA/'penb-alternative-studies'/doc.id/job['id']/'candidate/before'
    decoded=checkpoints.load(path,implementation=penb_pipeline.implementation())
    assert decoded['calculated']==dict(deliberately_incomplete_test=True)
    assert decoded['compiled']['actual'].model_dump_json()==prepared['before']['compiled']['actual'].model_dump_json()
    assert store.get(doc.id).model_dump_json()==before


def test_download_allowlist_owner_and_byte_integrity(source):
    doc,study=source;job=store.new_job(doc.id,jobs.KIND,doc.revision)
    base=store.DATA/'penb-alternative-studies'/doc.id/job['id'];base.mkdir(parents=True)
    path=base/'summary.json';path.write_text('{"can_issue":false}')
    job.update(status='complete',result={'files':[jobs._file(path)]});store.put_job(job)
    assert jobs.download(doc.id,job['id'],'summary.json')==path.resolve()
    with pytest.raises(KeyError):jobs.download(doc.id,job['id'],'../summary.json')
    with pytest.raises(KeyError):jobs.download(doc.id,'another-job','summary.json')
    path.write_text('{"can_issue":true}')
    with pytest.raises(ValueError,match='bytes changed'):jobs.download(doc.id,job['id'],'summary.json')
