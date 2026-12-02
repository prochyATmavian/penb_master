"""Independent source/API guard review: private data, no annual solver calls."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import threading

import pytest
from backend import store,penb_alternative_study as studies,penb_alternative_jobs as jobs
from backend import penb_alternative_intake as intake,app as application
from backend.models import demo_document
from test_penb_alternative_jobs import source,ROOT


def test_old_HP023_static_source_methods_block_before_year(source,tmp_path,monkeypatch):
    data=tmp_path/'old-HP023-private'
    shutil.copytree(ROOT/'artifacts/penb-h1-implementation-2026-10-30/h2-HP-scenario023/prepared023-reviewed/data',data)
    monkeypatch.setattr(store,'DATA',data)
    doc=store.get('H2-HP-BUILDING-023');before=doc.model_dump_json()
    result=studies.preview(doc.id,studies.PreviewRequest(revision=doc.revision,study_id='HP023-STUDY'))
    assert not result['ready_to_calculate'] and not result['annual_calculation_performed']
    row=result['candidates'][0]
    assert row['technical_declaration']=='proposed_feasible'
    assert row['state']=='static_source_method_not_prepared'
    assert row['scope']=='source_method_preflight'
    assert all(not s['static_source_methods_prepared']for s in row['static_source_methods'].values())
    assert all(s['blockers']for s in row['static_source_methods'].values())
    assert row['technical_conclusion_accepted']is False
    assert store.get(doc.id).model_dump_json()==before and store.jobs(doc.id)==[]


def test_same_project_actual_launch_serializes_two_H_requests(source,monkeypatch):
    doc,study=source;before=doc.model_dump_json()
    preview=studies.preview(doc.id,studies.PreviewRequest(revision=doc.revision,study_id=study['id']))
    assert preview['ready_to_calculate']
    body=studies.RunRequest(revision=doc.revision,study_id=study['id'],preview_sha256=preview['preview_sha256'])
    submitted=[];barrier=threading.Barrier(2)
    monkeypatch.setattr(application.POOL,'submit',lambda *args:submitted.append(args))
    def attempt():
        barrier.wait(timeout=15)
        try:return ('queued',application.run_penb_alternative_study(doc.id,body)['id'])
        except ValueError as error:return ('rejected',str(error))
    with ThreadPoolExecutor(max_workers=2)as pool:
        results=list(pool.map(lambda _:attempt(),range(2)))
    assert sorted(r[0]for r in results)==['queued','rejected']
    assert len(submitted)==1 and submitted[0][0]is jobs.worker
    assert len(store.jobs(doc.id))==1 and len(jobs.active_jobs(doc.id))==1
    assert store.get(doc.id).model_dump_json()==before


@pytest.mark.parametrize('kind',sorted(jobs.ACTIVE_ENERGY_KINDS))
@pytest.mark.parametrize('status',['queued','running'])
def test_same_project_all_three_energy_kinds_are_active_but_failures_are_not(source,kind,status):
    doc,_=source;job=store.new_job(doc.id,kind,doc.revision);job['status']=status;store.put_job(job)
    assert [r['id']for r in jobs.active_jobs(doc.id)]==[job['id']]
    job['status']='failed';store.put_job(job)
    assert jobs.active_jobs(doc.id)==[]


def test_worker_stale_revision_fails_before_provider_or_checkpoint(source,monkeypatch):
    doc,study=source;before=doc.model_dump_json();job=store.new_job(doc.id,jobs.KIND,doc.revision)
    request=studies.RunRequest(revision=doc.revision-1,study_id=study['id'],preview_sha256='0'*64)
    monkeypatch.setattr(studies,'run',lambda *args,**kwargs:pytest.fail('Stale project reached a provider year.'))
    jobs.worker(job,request)
    saved=store.get_job(job['id'])
    assert saved['status']=='failed' and saved['result']is None
    assert 'changed before'in saved['error'] and 'calculation_checkpoints'not in saved
    assert not(store.DATA/'penb-alternative-studies'/doc.id/job['id']).exists()
    assert store.get(doc.id).model_dump_json()==before


def test_download_rejects_other_owner_and_symlink_escape_even_matching_hash(source,tmp_path):
    doc,_=source;job=store.new_job(doc.id,jobs.KIND,doc.revision)
    destination=store.DATA/'penb-alternative-studies'/doc.id/job['id'];destination.mkdir(parents=True)
    path=destination/'summary.json';path.write_text('{"can_issue":false}')
    job.update(status='complete',result={'files':[jobs._file(path)]});store.put_job(job)
    other=store.save(demo_document('PEER-OTHER-OWNER'))
    with pytest.raises(KeyError):jobs.download(other.id,job['id'],'summary.json')
    outside=tmp_path/'outside-summary.json';outside.write_bytes(path.read_bytes());path.unlink();path.symlink_to(outside)
    assert jobs._file(path)==job['result']['files'][0]
    with pytest.raises(KeyError,match='escapes its store'):jobs.download(doc.id,job['id'],'summary.json')
