"""Selected solar thermal: real HTTP intake -> main H/TV ports -> PDF -> full-hour replay.

Authored source-first fixture only; no production DB, vendor run or positive
normative outcome is stubbed. A working draft remains a working draft.
"""
import argparse,hashlib,json,os,socket,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.environ.update({k:'1' for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']})
sys.path.insert(0,str(ROOT))
from scripts.run_penb_closure_document import (fixture,template_records,source_record,server_file,
    source_map,dump,read,sha,THREAD_ENV)


def execute(args):
    import httpx
    folder=args.fixture.resolve();out=args.output.resolve()
    if not out.is_relative_to(ROOT/'artifacts'):raise ValueError('E2E output must remain in artifacts.')
    out.mkdir(parents=True,exist_ok=False)
    m,doc,cfg,facts=fixture(folder)
    frozen=source_map();dump(out/'backend-freeze.json',frozen)
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    entry=out/'server.py';server_file(entry,out,True,30)
    checks=[]
    def check(id_,condition,**details):
        checks.append(dict(id=id_,passed=bool(condition),**details));dump(out/'checks.json',checks)
        if not condition:raise AssertionError(id_+' '+str(details))
    with (out/'server.log').open('w') as log:
        process=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(entry),str(port)],cwd=ROOT,
            env={**os.environ,**THREAD_ENV},stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=180,trust_env=False) as client:
                def call(method,url,**kw):
                    # An idle pooled socket may close between two poll reads.
                    # Retry reads only; never replay a project mutation/run.
                    for attempt in range(3):
                        try:
                            response=client.request(method,url,**kw)
                            break
                        except (httpx.ReadError,httpx.RemoteProtocolError):
                            if method!='GET' or attempt==2:raise
                            with (out/'read-retries.log').open('a') as retry_log:
                                retry_log.write(url+' attempt '+str(attempt+1)+'\n')
                            time.sleep(.2)
                    if response.is_error:
                        (out/'http-error.txt').write_text(str(response.status_code)+' '+response.text[:8000])
                    response.raise_for_status();return response.json()
                for _ in range(300):
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise RuntimeError('Isolated server startup failed.')
                created=call('POST','/api/projects',json=dict(name=doc.name+' / pipeline',demo=False))
                doc.id=created['id'];doc.revision=created['revision'];url='/api/projects/'+doc.id
                call('PUT',url,json=doc.model_dump(mode='json'))
                with (folder/'source-specification.txt').open('rb') as f:
                    saved=call('POST',url+'/assets',files=[('files',('source-specification.txt',f,'text/plain'))],data={'role':'document'})
                original=next(a for a in saved['evidence'] if a['filename']=='source-specification.txt')
                with (folder/'report-and-measures-source.json').open('rb') as f:
                    saved=call('POST',url+'/assets',files=[('files',('report-and-measures-source.txt',f,'text/plain'))],data={'role':'document'})
                supplement=next(a for a in saved['evidence'] if a['filename']=='report-and-measures-source.txt')
                rows=template_records(folder,cfg,original['id'])
                identity=next(r for r in rows if r['key']=='identity');identity['source_refs'].append(dict(asset_id=supplement['id'],page=1))
                call('POST',url+'/penb/inputs',json=dict(revision=saved['revision'],engine='custom',inputs=rows));saved=call('GET',url)
                source=source_record(saved,original['id'],m['case_id'],read(folder/'source-fact-templates.json'))
                idx=next(i for i,r in enumerate(saved['penb']['inputs']) if r['key']=='identity')
                extra=dict(id='pipeline-postal-code',subject='Authored fictional postal code',property='postal_code',status='documented',
                    value='10000',unit='text',state='proposed',scope='whole_building',element_ids=[],
                    targets=[f'/penb/inputs/{idx}/value/calculation/document_data/postal_code'],disposition='use',
                    source_refs=[dict(asset_id=supplement['id'],page=1,locator='postal_code',method='text')],
                    note='Authored fictional report input, never an actual property address.')
                source['facts'].append(extra)
                source['pages'].append(dict(asset_id=supplement['id'],page=1,status='extracted',method='text',
                    fact_ids=[extra['id']],note='Source-first fictional reporting metadata and exact combined design operands; no real property is asserted.'))
                reviewed=call('POST',url+'/source-data',json=source);saved=call('GET',url)
                check('source_pages_and_targets_ready',reviewed['ready'],issues=reviewed.get('issues'))
                workflow=call('GET',url+'/penb/workflow');dump(out/'workflow.json',workflow)
                check('source_configuration_exact',workflow['calculation']['configuration']==cfg.model_dump(mode='json'))
                legal=dict(method='CZ-PENB-legal-scope-2026-10-28-v1',source_basis=cfg.requirement_route.source_basis.model_dump(mode='json'),
                    purpose='new_building',assessment_date='2026-10-28',decision_date='2026-10-28',decision_event='permit_application_not_yet_decided',
                    decision_date_basis=cfg.document_data.source_basis.model_dump(mode='json'),building_id=doc.id,variant_id='authored-proposed',building_state='proposed',
                    state_basis=cfg.document_data.source_basis.model_dump(mode='json'),boundary_kind='whole_building',
                    geometry_basis=cfg.document_data.source_basis.model_dump(mode='json'),energy_reference_area_m2=cfg.energy_reference_area_m2,
                    public_authority_use=False,intended_for_public_use=False,use_basis=cfg.document_data.source_basis.model_dump(mode='json'),
                    exemption_review_basis=cfg.document_data.source_basis.model_dump(mode='json'),exemptions=[])
                body=dict(revision=saved['revision'],legal_scope=legal,solar_thermal=read(folder/'solar-system.json'))
                inspected=call('POST',url+'/penb/pipeline/preview',json=body);dump(out/'preview.json',inspected)
                check('pipeline_preview_ready',inspected['ready_to_calculate'],blockers=inspected['blockers'],questions=inspected['questions'])
                check('preview_has_no_annual_solver',not (out/'worker-annual-calls.json').exists())
                stale=client.post(url+'/penb/pipeline/run',json={**body,'preview_sha256':'0'*64})
                check('stale_preview_rejected',stale.status_code==422)
                body['preview_sha256']=inspected['preview_sha256'];dump(out/'run-request.json',body)
                job=call('POST',url+'/penb/pipeline/run',json=body);start=time.monotonic();previous=None
                while time.monotonic()-start<args.timeout:
                    job=call('GET','/api/jobs/'+job['id']);status=(job['status'],job.get('progress'))
                    if status!=previous:print(json.dumps(dict(status=status),ensure_ascii=False),flush=True);previous=status
                    if job['status'] in {'complete','failed','cancelled','interrupted'}:break
                    time.sleep(.5)
                dump(out/'job.json',job);check('pipeline_worker_complete',job['status']=='complete',error=job.get('error'))
                result=job['result'];dump(out/'result.json',result)
                check('only_explicit_cases',set(result['cases'])=={'actual','reference','reference_requirement'})
                check('no_default_COP_or_automatic_scenarios','heat_pump' not in result['cases'] and 'retrofit' not in result['cases'])
                check('specialist_signature_blank',not any(result['protocol']['signature_block'].values()))
                check('protocol_case_method_status_consistent',
                    result['protocol']['calculation_acceptance_status']==(
                        'verified_for_this_declared_used_method_chain'
                        if result['pipeline_readiness']['can_generate_complete_unsigned_penb'] else
                        'not_established_for_complete_used_method_chain'))
                check('no_issuance_claim',result['can_issue'] is False and result['full_czech_penb_validated'] is False)
                solar=result['cases']['actual']['systems']['solar_thermal']
                check('solar_actual_main_integrated',solar['main_assessment_integration'] and solar['annual']['heating_kwh']+solar['annual']['dhw_kwh']>0)
                check('solar_reference_absent',all('solar_thermal' not in result['cases'][key]['systems'] for key in ['reference','reference_requirement']))
                check('solar_periodic_energy_balance',solar['maximum_hourly_balance_error_kwh']<1e-8 and solar['periodic_temperature_error_k']<1e-8)
                check('unaccepted_equation_interpretation_not_hidden',any(r['id']=='solar_thermal_current_method_acceptance' for r in result['pipeline_readiness']['blockers']))

                for name,path in result['files'].items():
                    response=client.get(path);response.raise_for_status();(out/name).write_bytes(response.content)
                check('source_project_unchanged',call('GET',url)==saved)
                check('sources_stable_during_worker',source_map()==frozen)
        finally:
            process.terminate()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    import fitz
    renders=out/'rendered';renders.mkdir()
    pages=fitz.open(out/'penb.pdf')
    for i,page in enumerate(pages):page.get_pixmap(matrix=fitz.Matrix(1,1)).save(renders/f'page-{i+1:02}.png')
    (out/'penb-text.txt').write_text('\n'.join(p.get_text() for p in pages));count=len(pages);pages.close()
    replay=subprocess.run([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/replay_penb_pipeline.py'),str(out/'replay.zip')],
        cwd=ROOT,env={**os.environ,**THREAD_ENV},text=True,capture_output=True,timeout=args.timeout)
    (out/'replay.stdout.json').write_text(replay.stdout);(out/'replay.stderr.txt').write_text(replay.stderr)
    check('all_hour_replay_reproduced',replay.returncode==0,error=replay.stderr[-4000:])
    check('sources_stable_after_replay',source_map()==frozen)
    complete=result['pipeline_readiness']['can_generate_complete_unsigned_penb']
    summary=dict(source_to_PDF_and_hourly_replay_passed=True,synthetic=True,real_property=False,
        checks=len(checks),passed=sum(r['passed'] for r in checks),native_calls=read(out/'worker-annual-calls.json'),
        PDF_pages=count,PDF_sha256=sha(out/'penb.pdf'),can_generate_complete_unsigned_penb=complete,
        blockers=result['pipeline_readiness']['blockers'],can_issue=False)
    dump(out/'completion.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in {'native_calls','blockers'}},ensure_ascii=False),flush=True)
    if args.require_complete and not complete:raise AssertionError('Source/PDF/replay passed, but the declared used-method/document chain still has blockers; inspect completion.json.')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--fixture',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--timeout',type=int,default=1800);p.add_argument('--require-complete',action='store_true')
    a=p.parse_args()
    try:execute(a)
    except Exception:
        import traceback
        if a.output.exists():(a.output/'failure.txt').write_text(traceback.format_exc())
        raise
