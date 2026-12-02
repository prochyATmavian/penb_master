"""Exercise real HTTP + installed MCP from evidence to annual PDF and replay.

Inputs are deliberately SYNTHETIC: this checks the product path, not independent
PENB correctness. Normative and vendor comparisons are separate failing gates.
No model or evidence in the user's database is modified.
"""
import argparse
import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import httpx


def dump(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def plugin_location():
    override=os.environ.get('REBUILD_E2E_PLUGIN_PATH')
    plugin=Path(override) if override else Path(json.loads((ROOT/'artifacts/penb-hourly-audit-2026-10-22/plugin-installation.json').read_text())['installed_path'])
    if not (plugin/'scripts/launch_mcp.py').is_file():
        raise ValueError('Testovací záznam odkazuje na již odstraněnou verzi pluginu; nastavte REBUILD_E2E_PLUGIN_PATH na aktuálně instalovaný balíček.')
    return plugin.resolve()


async def plugin_check(api,project_id,revision,output):
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    plugin=plugin_location()
    params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(plugin/'scripts/launch_mcp.py')],
        cwd=str(plugin),env=dict(os.environ,REBUILD_API=api))
    receipts=[]
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            catalogue=await session.list_tools()
            for name,args in [('get_penb_workflow_schema',{}),('get_penb_workflow',dict(project_id=project_id)),
                ('preview_penb_working_calculation',dict(project_id=project_id,expected_revision=revision)),
                ('get_penb_enex_status',{})]:
                result=await session.call_tool(name,args)
                assert not result.isError,result
                data=json.loads('\n'.join(c.text for c in result.content if c.type=='text'))
                receipts.append(dict(tool=name,result=data))
    assert receipts[1]['result']['building_inputs']['complete']
    assert receipts[2]['result']['configuration_origin']=='current_building_evidence'
    assert not receipts[2]['result']['can_issue']
    dump(output,dict(plugin=str(plugin),version=json.loads((plugin/'plugin.json').read_text())['version'],
        tools=len(catalogue.tools),actual_calls=len(receipts),api=api,receipts=receipts))


def run(output):
    plugin=plugin_location()  # fail before creating a job/database if stale
    output.mkdir(parents=True,exist_ok=False)
    dump(output/'plugin-selected.json',dict(path=str(plugin),version=json.loads((plugin/'plugin.json').read_text())['version']))
    baseline=output.parent/'projects-before.json'
    if not baseline.exists():
        with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as connection:
            dump(baseline,{r[0]:hashlib.sha256(r[1].encode()).hexdigest()
                           for r in connection.execute('select id,document from projects')})
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    api='http://127.0.0.1:'+str(port)
    log=(output/'server.log').open('w')
    process=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/serve_penb_e2e.py'),
        '--data',str(output/'data'),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
    dump(output/'server.json',dict(pid=process.pid,api=api,data=str(output/'data'),isolated=True))
    checks=[]
    def check(name,condition,**details):
        checks.append(dict(id=name,passed=bool(condition),**details))
        if not condition:raise AssertionError(name)
    try:
        with httpx.Client(base_url=api,timeout=90,trust_env=False) as client:
            for _ in range(100):
                if process.poll() is not None:raise RuntimeError('Izolovaný server neběží; viz server.log')
                try:
                    if client.get('/api/status').status_code==200:break
                except httpx.TransportError:pass
                time.sleep(.1)
            else:raise RuntimeError('Izolovaný server se neohlásil.')
            # Normal first-run startup seeds a demonstration. It must never
            # expose any of the nine user projects in this private sandbox.
            initial=client.get('/api/projects').json()
            original_ids=set(json.loads((output.parent/'projects-before.json').read_text()))
            check('isolated_database_no_user_projects',not original_ids.intersection(d['id'] for d in initial),
                  startup_seeded_projects=len(initial))
            doc=client.post('/api/projects',json=dict(name='SYNTETICKÁ E2E ZKOUŠKA - ne skutečný PENB',demo=True)).json()
            pid=doc['id'];rev=doc['revision']
            check('missing_evidence_blocks_preview',client.post(f'/api/projects/{pid}/penb/assessment/preview',json=dict(revision=rev)).status_code==422)
            from backend.models import Document
            from backend import penb,penb_workflow as workflow
            from test_penb_workflow import supplied
            from test_penb_document_data import metadata
            base=Document.model_validate(doc)
            supplied_doc=supplied(base,address='SYNTETICKÁ E2E BUDOVA',profile='Obyt1',residential=True)
            records=penb.input_map(supplied_doc)
            records['identity']['value']['calculation']['document_data']=metadata(list(workflow.configuration(supplied_doc).zones))
            records['alternatives']['value']['calculation']['include_sensitivity']=False
            basis=dict(title='Explicit synthetic document-completeness exercise',edition='2026-10-22',
                sha256=hashlib.sha256(b'Synthetic document fields, not an independent building assessment').hexdigest(),
                locator='Synthetic existing-sale route and declared technical exclusions; not a real feasibility study')
            records['purpose']['value']['calculation']['requirement_route']=dict(
                method='CZ264:2024-explicit-requirement-route',source_basis=basis,
                purpose='existing_sale_or_rent',exemptions_claimed=False)
            records['alternatives']['value']['calculation']['alternative_assessments']=[dict(
                id=system,system=system,technically_feasible=False,technical_basis=basis)
                for system in ['renewables','cogeneration','district_heat','heat_pump']]
            source=json.dumps(dict(meaning='Synthetic declared source only; no measured building or normative acceptance claim',
                geometry=doc,inputs=list(records.values())),ensure_ascii=False,sort_keys=True,indent=2).encode()
            (output/'synthetic-source.txt').write_bytes(source)
            response=client.post(f'/api/projects/{pid}/assets',data=dict(role='document'),files=[('files',('synthetic-source.txt',source,'text/plain'))])
            check('upload_original_evidence',response.status_code==200)
            doc=response.json();asset=doc['evidence'][-1];rev=doc['revision']
            check('uploaded_source_sha256',asset['sha256']==hashlib.sha256(source).hexdigest())
            for row in records.values():row['source_refs']=[dict(asset_id=asset['id'])]
            response=client.post(f'/api/projects/{pid}/penb/inputs',json=dict(revision=rev,inputs=list(records.values()),engine='custom'))
            check('http_twenty_groups_import',response.status_code==200)
            doc=response.json();rev=doc['revision']
            # The PENB declarations do not silently close the separate page
            # review gate. Register the exact known synthetic JSON fields via
            # the same public API used after a real document extraction.
            unreviewed=client.get(f'/api/projects/{pid}/penb/workflow')
            check('unreviewed_source_reports_readiness_not_keyerror',unreviewed.status_code==200 and
                  not unreviewed.json()['calculation']['ready_for_working_preview'])
            facts=[]
            for n,row in enumerate(doc['penb']['inputs']):
                facts.append(dict(id='input-'+row['key'],subject='Synthetic input group '+row['key'],
                    property='PENB.input.'+row['key'],status='documented',value=row['value'],unit='structured',
                    source_refs=[dict(asset_id=asset['id'],page=1,locator='Known synthetic JSON inputs key='+row['key'],method='text')],
                    scope='whole_building',targets=[f'/penb/inputs/{n}/value'],
                    note='Exact synthetic fixture value registered for software-path testing; no real building extraction or normative acceptance claim.'))
            transfer=client.post(f'/api/projects/{pid}/source-data',json=dict(revision=rev,facts=facts,
                pages=[dict(asset_id=asset['id'],page=1,status='extracted',method='text',
                    note='All twenty declared synthetic input groups were registered and matched to their actual PENB backend values.',
                    fact_ids=[f['id'] for f in facts])]))
            check('source_fields_registered_via_public_api',transfer.status_code==200 and transfer.json().get('ready'))
            doc=client.get('/api/projects/'+pid).json();rev=doc['revision'];dump(output/'project-before-run.json',doc)
            dump(output/'source-transfer.json',transfer.json())
            state=client.get(f'/api/projects/{pid}/penb/workflow').json()
            dump(output/'workflow.json',state)
            check('complete_evidence_twenty_groups',state['building_inputs']['complete'])
            preview=client.post(f'/api/projects/{pid}/penb/assessment/preview',json=dict(revision=rev)).json()
            dump(output/'preview.json',preview)
            check('source_bound_preview',preview['configuration_origin']=='current_building_evidence' and preview['geometry']['schema_valid'])
            body=dict(revision=rev,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
            bad=dict(body,revision=rev-1)
            check('stale_revision_rejected',client.post(f'/api/projects/{pid}/penb/assessment/run',json=bad).status_code in (409,422))
            bad=dict(body,preview_sha256='0'*64)
            check('forged_preview_rejected',client.post(f'/api/projects/{pid}/penb/assessment/run',json=bad).status_code==422)
            bad=dict(body);bad.pop('acknowledgement')
            check('missing_working_acknowledgement_rejected',client.post(f'/api/projects/{pid}/penb/assessment/run',json=bad).status_code==422)
            response=client.post(f'/api/projects/{pid}/penb/assessment/run',json=body)
            check('real_http_background_job_started',response.status_code==200)
            job=response.json();jid=job['id']
            dump(output/'job-started.json',job)
            check('duplicate_job_rejected',client.post(f'/api/projects/{pid}/penb/assessment/run',json=body).status_code==422)
            started=time.monotonic();statuses=[]
            while time.monotonic()-started<1800:
                job=client.get('/api/jobs/'+jid).json()
                mark=(job['status'],job.get('progress'))
                if not statuses or statuses[-1]['state']!=list(mark):statuses.append(dict(elapsed=time.monotonic()-started,state=list(mark)))
                if job['status'] in ('complete','failed','interrupted','cancelled'):break
                time.sleep(1)
            dump(output/'job-progress.json',statuses);dump(output/'job-finished.json',job)
            check('background_job_complete',job['status']=='complete',error=job.get('error'))
            result=job['result']
            check('no_false_issuance',result['can_issue'] is False and result['full_czech_penb_validated'] is False and not result['energyplus_used'])
            check('four_annual_variants',len(result['cases'])==4)
            check('empty_specialist_fields',all(v=='' for v in result['signature_block'].values()))
            sections={s['id']:s for s in result['protocol']['sections']}
            check('all_protocol_section_ids',set(sections)==set('ABCDEFGHIJK'))
            check('specialist_separate_from_document_metadata',sections['K']['status']=='awaiting_specialist' and not sections['K']['required_for_complete_unsigned'] and all(v=='' for v in result['protocol']['signature_block'].values()))
            check('explicit_alternative_and_requirement_inputs',sections['H']['data_available'] and sections['I']['data_available'])
            check('unfinished_heat_flow_section_stays_visible',sections['E']['status']=='incomplete' and not result['protocol']['can_generate_complete_unsigned_penb'])
            download=output/'download';download.mkdir()
            for name,url in result['files'].items():
                response=client.get(url);check('download_'+name,response.status_code==200)
                (download/name).write_bytes(response.content)
            manifest=json.loads((download/'manifest.json').read_text())
            for name,digest in manifest['files'].items():
                response=client.get(f'/api/projects/{pid}/penb/assessment/files/{jid}/{name}')
                check('manifest_'+name,response.status_code==200 and hashlib.sha256(response.content).hexdigest()==digest)
                (download/name).write_bytes(response.content)
            other=client.post('/api/projects',json=dict(name='OTHER SYNTHETIC',demo=False)).json()
            check('foreign_project_cannot_download',client.get(f'/api/projects/{other["id"]}/penb/assessment/files/{jid}/report.pdf').status_code==404)
            check('unknown_file_rejected',client.get(f'/api/projects/{pid}/penb/assessment/files/{jid}/unknown.txt').status_code==404)
            asyncio.run(plugin_check(api,pid,rev,output/'installed-plugin.json'))
            check('read_only_run_and_plugin',client.get('/api/projects/'+pid).json()==doc)
            # Real mutation of an isolated copy must stale all declarations.
            changed=copy.deepcopy(records['reference_area']);changed['value']['value_m2']=91
            response=client.post(f'/api/projects/{pid}/penb/inputs',json=dict(revision=rev,inputs=[changed],engine='custom'))
            check('changed_input_saved_as_new_revision',response.status_code==200 and response.json()['revision']>rev)
            check('previous_preview_stays_stale',client.post(f'/api/projects/{pid}/penb/assessment/run',json=body).status_code in (409,422))
            from scripts.package_penb_runtime import package
            dump(output/'engine-package.json',package(result,output/'runtime'))
            with zipfile.ZipFile(output/'runtime/engine.zip') as archive:archive.extractall(output/'frozen-engine')
            # Deliberately corrupt a private COPY; preserved outputs stay intact.
            with zipfile.ZipFile(download/'replay.zip') as original,zipfile.ZipFile(output/'corrupt-replay.zip','w') as altered:
                for info in original.infolist():altered.writestr(info.filename,b'{}' if info.filename=='configuration.json' else original.read(info.filename))
            replay_script=output/'frozen-engine/scripts/replay_penb_assessment.py'
            for name,archive in [('corruption',output/'corrupt-replay.zip'),('replay',download/'replay.zip')]:
                proc=subprocess.run([str(ROOT/'.venv/bin/python'),str(replay_script),str(archive)],cwd=output/'frozen-engine',env=env,capture_output=True,text=True,timeout=1800)
                (output/(name+'.stdout.txt')).write_text(proc.stdout);(output/(name+'.stderr.txt')).write_text(proc.stderr)
                if name=='corruption':check('tampered_replay_rejected',proc.returncode!=0 and 'SHA256' in proc.stderr)
                else:
                    check('standalone_engine_replay',proc.returncode==0,error=proc.stderr[-2000:])
                    dump(output/'replay.json',json.loads(proc.stdout))
            dump(output/'verification.json',dict(software_path_passed=True,complete_unsigned_penb=False,can_issue=False,
                project_id=pid,job_id=jid,api=api,synthetic=True,source_extraction_by_ai_tested=False,
                checks=checks,protocol_sections=result['protocol']['sections'],remaining=result['verification']))
            print(json.dumps(dict(passed=len(checks),project_id=pid,job_id=jid,complete_penb=False)))
    finally:
        dump(output/'checks.json',checks)
        process.terminate()
        try:process.wait(timeout=15)
        except subprocess.TimeoutExpired:process.kill();process.wait()
        log.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    run(p.parse_args().output.resolve())
