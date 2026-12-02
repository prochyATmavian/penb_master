"""Exercise the actual installed plugin against a clone of a completed full E2E.

One additional MCP-originated worker job, configuration omitted, at most six
annual calls. No production database, installed-cache edit, native vendor run
or substituted case values. This is product-path evidence, not universal norm
or benchmark acceptance. --read-only truthfully omits the new worker coverage.
"""
from __future__ import annotations
import argparse
import asyncio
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
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_penb_closure_document import dump, read, server_file, source_map

THREADS = {k:'1' for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS']}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()


def numerics(result):
    return dict(indicators=result['indicators'], reference_plan=result['reference_plan'],
        reference_calculations=result['reference_calculations'],
        cases={key:dict(thermal={k:row['thermal'][k] for k in ['input_sha256','annual_heating_need_kwh','annual_cooling_need_kwh']},
            systems={k:row['systems'][k] for k in ['annual_delivered_kwh','annual_nonrenewable_primary_kwh',
                'carriers','end_uses','auxiliary_by_end_use_kwh']}) for key,row in result['cases'].items()})


def unsigned(result):
    readiness=result['case_readiness'];protocol=result['protocol']
    assert readiness['can_generate_complete_unsigned_penb'] is True, readiness
    assert result['document_status']=='complete_unsigned_penb_ready_for_specialist'
    assert readiness['can_issue'] is False and result['can_issue'] is False
    rows=protocol['sections'];assert len(rows)==11 and {r['id'] for r in rows}==set('ABCDEFGHIJK')
    assert all(r['data_available'] is True for r in rows if r['id']!='K')
    assert all(not value for value in protocol['signature_block'].values())
    # Recheck actual rendered-table operands, not a formerly hardcodedF/Gflag.
    from backend import penb_protocol_acceptance
    assert penb_protocol_acceptance.envelope_table(result)['complete_row_data'] is True
    assert penb_protocol_acceptance.systems_table(result)['complete_row_data'] is True
    return dict(status=readiness['status'],A_J_complete=True,K_blank=True,can_issue=False)


async def transport(plugin,api,project,old_job,baseline,output,read_only,timeout):
    import httpx
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    records=[]
    env={**os.environ,**THREADS,'PYTHONDONTWRITEBYTECODE':'1','REBUILD_API':api,'REBUILD_WORKSPACE':str(ROOT),
        'REBUILD_PYTHON':str(ROOT/'.venv/bin/python')}
    launcher=plugin/'scripts/launch_mcp.py'
    check=subprocess.run([str(ROOT/'.venv/bin/python'),str(launcher),'--check'],
        cwd=plugin,env=env,text=True,capture_output=True,timeout=45)
    dump(output/'launcher-check.json',dict(returncode=check.returncode,stdout=check.stdout,stderr=check.stderr,
        API_prestarted_by_harness=True,launcher_autostart_branch_not_entered=True,
        installed_runtime_auto_start_setting_unchanged=read(plugin/'runtime.json').get('auto_start_api')))
    assert check.returncode==0,check.stderr
    checked=json.loads(check.stdout);assert checked['api_available'] is True and checked['api']==api
    params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(launcher)],cwd=str(plugin),env=env)
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize();catalogue=await session.list_tools()
            tools={tool.name:tool.inputSchema for tool in catalogue.tools}
            dump(output/'MCP-catalogue.json',dict(plugin=str(plugin),version=read(plugin/'plugin.json')['version'],tools=tools))
            assert 'configuration' not in tools['run_penb_working_calculation'].get('required',[])
            assert 'configuration' in tools['run_penb_working_calculation']['properties']
            async def call(name,args):
                response=await asyncio.wait_for(session.call_tool(name,args),timeout=120)
                assert not response.isError,(name,response)
                text='\n'.join(block.text for block in response.content if block.type=='text')
                value=json.loads(text)
                records.append(dict(tool=name,arguments=args,result=value));dump(output/'MCP-tool-receipts.json',records)
                return value
            await call('get_penb_workflow_schema',{})
            workflow=await call('get_penb_workflow',dict(project_id=project['id']))
            assert workflow['building_inputs']['complete'] is True
            preview=await call('preview_penb_working_calculation',dict(project_id=project['id'],expected_revision=project['revision']))
            assert preview['configuration_origin']=='current_building_evidence'
            assert preview['configuration_sha256']==baseline['configuration_sha256']
            assert preview['configuration']==baseline['configuration']
            previous=await call('get_job',dict(job_id=old_job['id']))
            assert previous['status']=='complete'
            previous_readiness=unsigned(previous['result'])
            assert previous['result']['document_export_verification']['sha256']==baseline['document_export_verification']['sha256']
            if read_only:
                return dict(catalogue_tools=len(tools),tool_calls=len(records),old_job_readback=previous_readiness,
                    run_without_configuration_performed=False,annual_worker_calls=0)
            # Omission is intentional: no configuration:null or candidate is
            # inserted into the actual MCP tool invocation.
            arguments=dict(project_id=project['id'],expected_revision=project['revision'],
                preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft')
            assert 'configuration' not in arguments
            dump(output/'MCP-run-request.json',arguments)
            job=await call('run_penb_working_calculation',arguments)
            deadline=time.monotonic()+timeout;last=None
            while job.get('status') not in ('complete','failed','error','cancelled','interrupted'):
                if time.monotonic()>deadline:raise TimeoutError('Bounded MCP worker deadline exceeded')
                await asyncio.sleep(.5)
                job=await call('get_job',dict(job_id=job['id']))
                marker=(job.get('status'),job.get('progress'))
                if marker!=last:
                    print(json.dumps(dict(event='MCP-job',status=marker[0],progress=marker[1])),flush=True);last=marker
            dump(output/'MCP-job.json',job)
            assert job['status']=='complete',job
            result=job['result'];ready=unsigned(result)
            assert result['configuration_origin']=='current_building_evidence'
            assert result['configuration_sha256']==baseline['configuration_sha256']
            assert result['configuration']==baseline['configuration']
            assert numerics(result)==numerics(baseline),'Actual/reference numerical ledger differs from HTTP baseline'
            assert result['case_readiness']['status']==baseline['case_readiness']['status']
            dump(output/'MCP-result.json',result)
            # Download only from this known isolated API. Never follow a
            # foreign URL returned in metadata.
            url=result['files']['report.pdf'];assert url.startswith('/api/projects/'+project['id']+'/')
            async with httpx.AsyncClient(base_url=api,timeout=90,trust_env=False,follow_redirects=False) as client:
                response=await client.get(url);response.raise_for_status();pdf=output/'MCP-report.pdf';pdf.write_bytes(response.content)
            assert result['document_export_verification']['sha256']==sha(pdf)
            from backend.penb_completion import verify_rendered_pdf
            pdf_check=verify_rendered_pdf(pdf,result['case_readiness']);dump(output/'MCP-PDF-verification.json',pdf_check)
            assert pdf_check['pages']==baseline['document_export_verification']['pages']
            calls=read(output/'worker-annual-calls.json');assert len(calls)<=6 and all(r['completed'] for r in calls)
            assert len(calls)==6,'Expected actual+two references+two scenarios+no-gain worker calls'
            return dict(catalogue_tools=len(tools),tool_calls=len(records),old_job_readback=previous_readiness,
                run_without_configuration_performed=True,configuration_origin=result['configuration_origin'],
                configuration_sha256=result['configuration_sha256'],numerics_and_purposes_equal_to_HTTP=True,
                readiness=ready,PDF=pdf_check,annual_worker_calls=len(calls),new_job_id=job['id'])


def execute(args):
    import httpx
    output=args.output.resolve();existing=args.existing_full_run.resolve();plugin=args.plugin_path.resolve()
    if not output.is_relative_to(ROOT/'artifacts') or not existing.is_relative_to(ROOT/'artifacts'):
        raise ValueError('Harness and cloned source must be isolated artifacts, never production data.')
    if output.exists() or output.is_relative_to(existing) or existing.is_relative_to(output):
        raise ValueError('Use a new output folder outside the preserved full run.')
    if not (plugin/'scripts/launch_mcp.py').is_file():raise ValueError('Explicit actual installed plugin launcher is missing.')
    complete=read(existing/'completion.json');assert complete['production_database_used'] is False
    assert complete['passed']==complete['checks'] and complete['mode']=='full'
    baseline=read(existing/'result.json');unsigned(baseline)
    freeze=read(existing/'source-guard.json');assert source_map()==freeze['backend_sources_sha256'],'Current backend differs from immutable full-run engine'
    old_job=read(existing/'job.json');project=read(existing/'saved-project.json')
    assert old_job['status']=='complete' and old_job['project_id']==project['id']
    assert old_job['result']==baseline
    output.mkdir(parents=True)
    # Copy only the isolated database/files. sqlite backup incorporates any
    # completed WAL safely; no production database is opened or enumerated.
    shutil.copytree(existing/'data',output/'data',ignore=shutil.ignore_patterns('projects.sqlite3','projects.sqlite3-wal','projects.sqlite3-shm'))
    with sqlite3.connect('file:'+str(existing/'data/projects.sqlite3')+'?mode=ro',uri=True) as source:
        with sqlite3.connect(output/'data/projects.sqlite3') as destination:source.backup(destination)
    before=dict(backend=source_map(),plugin_files={str(p.relative_to(plugin)):sha(p) for p in sorted(plugin.rglob('*')) if p.is_file() and '__pycache__' not in p.parts},
        source_job_sha256=sha(existing/'job.json'),source_result_sha256=sha(existing/'result.json'))
    dump(output/'execution-start.json',dict(started_at=now(),existing_full_run=str(existing),plugin_path=str(plugin),
        plugin_version=read(plugin/'plugin.json')['version'],source_manifest_sha256=freeze.get('manifest_sha256'),
        new_worker_budget=0 if args.read_only else 6,source_guard=before,
        runtime_setting_not_modified=True,production_database_used=False))
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    api='http://127.0.0.1:'+str(port);entry=output/'isolated-server.py';server_file(entry,output,not args.read_only,6)
    result=None;error=None
    with (output/'server.log').open('w') as log:
        process=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(entry),str(port)],cwd=ROOT,
            env={**os.environ,**THREADS,'PYTHONDONTWRITEBYTECODE':'1'},stdout=log,stderr=subprocess.STDOUT)
        dump(output/'server.json',dict(pid=process.pid,api=api,data=str(output/'data'),isolated=True))
        try:
            with httpx.Client(base_url=api,timeout=20,trust_env=False) as client:
                for _ in range(150):
                    if process.poll() is not None:raise RuntimeError('Isolated server exited, see server.log')
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    time.sleep(.1)
                else:raise TimeoutError('Isolated API did not start')
            result=asyncio.run(transport(plugin,api,project,old_job,baseline,output,args.read_only,args.timeout_seconds))
            assert source_map()==before['backend'],'Backend changed during actual MCP proof'
            assert {str(p.relative_to(plugin)):sha(p) for p in sorted(plugin.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}==before['plugin_files'],'Installed package changed during proof'
            assert sha(existing/'result.json')==before['source_result_sha256'] and sha(existing/'job.json')==before['source_job_sha256']
        except BaseException as exc:
            error=str(exc)
            raise
        finally:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
            dump(output/'completion.json',dict(schema='installed-plugin-closure-MCP-E2E/v1',
                status='complete' if result is not None and error is None else 'failed',finished_at=now(),
                plugin_path=str(plugin),plugin_version=read(plugin/'plugin.json')['version'],
                MCP_transport='actual_stdio_ClientSession_actual_installed_launcher',
                annual_calls=read(output/'worker-annual-calls.json') if (output/'worker-annual-calls.json').exists() else [],
                evidence=result,error=error,production_database_used=False,
                installed_cache_or_preferences_modified=False,native_vendor_runs=0,
                visual_PDF_QA_performed=False,universal_normative_acceptance=False,can_issue=False))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plugin-path',type=Path,required=True)
    p.add_argument('--existing-full-run',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--read-only',action='store_true')
    p.add_argument('--timeout-seconds',type=int,default=600)
    args=p.parse_args();result=execute(args);print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
