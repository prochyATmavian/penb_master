"""Local candidate-study jobs: exact private checkpoints, no final H/PENB waiver."""
from copy import deepcopy
import hashlib,json,time,threading
from contextlib import contextmanager
from pathlib import Path

from . import store,penb_pipeline,penb_pipeline_checkpoint as checkpoints
from . import penb_alternative_study as studies

KIND='penb-alternative-study'
ACTIVE_ENERGY_KINDS={'penb-assessment','penb-pipeline',KIND,'penb-daylight-preparation'}
_LOCKS={}
_LOCKS_GUARD=threading.Lock()


@contextmanager
def launch_lock(project_id):
    # One application process shares this lock for all three energy entry
    # points. Do not allow two expensive previews to race their job insertion.
    with _LOCKS_GUARD:
        lock=_LOCKS.setdefault(project_id,threading.RLock())
    with lock:
        yield


def schema():
    return dict(method=studies.METHOD,preview=studies.PreviewRequest.model_json_schema(),
        run=studies.RunRequest.model_json_schema(),
        request_accepts_energy_results=False,source_intake_required=True,
        previews_never_run_annual_solver=True,final_H_document_integration=False,
        can_generate_complete_unsigned_penb=False,can_issue=False)


def active_jobs(project_id):
    return [j for j in store.jobs(project_id)if j['kind']in ACTIVE_ENERGY_KINDS and j['status']in {'queued','running'}]


def _file(path):
    return dict(filename=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size)


def _summary(result):
    rows=[]
    for ident,review in result['fresh_candidate_reviews'].items():
        comparison=review['comparison'];cash=comparison['cashflow'];sides={}
        for side in ('before','after'):
            calculated=result['candidate_cases'][ident]['cases_by_side'][side]
            actual=calculated['cases']['actual']
            sides[side]=dict(heating_need_kwh=actual['thermal']['annual_heating_need_kwh'],
                cooling_need_kwh=actual['thermal']['annual_cooling_need_kwh'],
                delivered_kwh=actual['systems']['annual_delivered_kwh'],
                nonrenewable_primary_kwh=actual['systems']['annual_nonrenewable_primary_kwh'],
                physical_input_sha256=actual['thermal']['input_sha256'],
                annual_physical_import_cost_czk=cash[side]['annual_import_cost_czk'],
                annual_actual_export_credit_czk=cash[side]['annual_actual_export_credit_czk'],
                physical_port_totals=cash[side]['port_totals'],
                cost_months=cash[side]['months'])
        rows.append(dict(id=ident,source_candidate=comparison['source_candidate'],
            binding=review['binding'],sides=sides,derived_assessment=comparison['derived_assessment'],
            annual_saving_czk=cash['annual_saving_czk'],
            costing_boundary=cash['costing_boundary'],numerical_pair_freshly_reviewed=True,
            technical_semantics_certified=False))
    return dict(method=studies.METHOD,study_id=result['preview']['study_id'],
        project_id=result['preview']['project_id'],revision=result['preview']['revision'],
        candidates=rows,documentary_exclusions=deepcopy(result['documentary_exclusions']),
        missing_families=result['preview']['missing_families'],
        common_before_configuration_sha256=result['common_before_configuration_sha256'],
        annual_calculation_performed=result['annual_calculation_performed'],
        full_four_family_H_accepted=False,main_pipeline_integrated=False,
        can_generate_complete_unsigned_penb=False,can_issue=False)


def worker(job,request):
    started=time.monotonic()
    try:
        document=store.get(job['project_id'])
        if document.revision!=job['revision'] or document.revision!=request.revision:
            raise ValueError('The project changed before the H study job began.')
        implementation=penb_pipeline.implementation()
        destination=store.DATA/'penb-alternative-studies'/document.id/job['id']
        destination.mkdir(parents=True,exist_ok=False)
        def progress(stage,n=0):
            job.update(status='running',progress='PENB H · '+stage+(f' · iteration {n+1}'if n else''));store.put_job(job)
        def persist(candidate,side,configuration,compiled,calculated):
            if penb_pipeline.implementation()!=implementation:
                raise ValueError('The calculation implementation changed during H.')
            receipt=checkpoints.write(destination/candidate/side,
                dict(document=document,configuration=configuration,compiled=compiled,calculated=calculated),
                implementation=implementation)
            job.setdefault('calculation_checkpoints',{}).setdefault(candidate,{})[side]=receipt
            store.put_job(job)
        result=studies.run(document.id,request,progress=progress,result_observer=persist)
        if penb_pipeline.implementation()!=implementation:
            raise ValueError('The H implementation changed before publication.')
        if store.get(document.id).model_dump_json()!=document.model_dump_json():
            raise ValueError('The source document changed before H publication.')
        checkpoint=checkpoints.write(destination/'complete',dict(result=result),implementation=implementation)
        summary=_summary(result)
        summary['implementation_sha256']=implementation['sha256']
        summary['calculation_checkpoint']=checkpoint
        path=destination/'summary.json'
        path.write_text(json.dumps(summary,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
        job.update(status='complete',progress='Candidate years and current physical cash review complete; full H/PENB not accepted',
            result=dict(summary=summary,files=[_file(path)],calculation_checkpoint=checkpoint,
                elapsed_seconds=time.monotonic()-started,can_generate_complete_unsigned_penb=False,can_issue=False))
        store.put_job(job)
    except Exception as exc:
        job.update(status='failed',error=str(exc),progress='H candidate study not accepted; completed numerical checkpoints retained',
            elapsed_seconds=time.monotonic()-started)
        store.put_job(job)


def state(project_id):
    store.get(project_id)
    rows=[]
    for job in store.jobs(project_id):
        if job['kind']==KIND:
            rows.append({key:job.get(key)for key in('id','project_id','kind','revision','status','progress','created','error','result','calculation_checkpoints')})
    return dict(method=studies.METHOD,project_id=project_id,runs=rows[:20],
        full_four_family_H_accepted=False,can_generate_complete_unsigned_penb=False,can_issue=False)


def download(project_id,job_id,filename):
    store.get(project_id);job=store.get_job(job_id)
    if job['kind']!=KIND or job['project_id']!=project_id or job['status']!='complete':
        raise KeyError('Completed H candidate study not found.')
    entries=[f for f in(job.get('result')or{}).get('files',[])if f['filename']==filename]
    if len(entries)!=1:raise KeyError('Public H study file not found.')
    root=(store.DATA/'penb-alternative-studies').resolve()
    path=(root/project_id/job_id/filename).resolve()
    if not path.is_relative_to(root)or not path.is_file():raise KeyError('H output path escapes its store or is missing.')
    if _file(path)!=entries[0]:raise ValueError('H output file bytes changed.')
    return path
