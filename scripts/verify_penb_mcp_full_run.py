"""Actual installed MCP run through PDF in a private, frozen API copy."""
import argparse,asyncio,gzip,hashlib,json,os,shutil,socket,subprocess,time
from pathlib import Path
import httpx
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

async def run(frozen,case,plugin,out,configuration=None,expected_result=None):
    out.mkdir(exist_ok=False,parents=True);shutil.copytree(case/'data',out/'data')
    doc=json.loads((case/'project.json').read_text());cfg=json.loads((case/'reference-D/input-configuration.json').read_text())
    expected=json.loads((case/'reference-D/result.json').read_text())
    if configuration:cfg=json.loads(configuration.read_text())
    if expected_result:expected.update(json.loads(expected_result.read_text()))
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    api='http://127.0.0.1:'+str(port)
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1',
        MPLCONFIGDIR='/private/tmp/rebuild-penb-mpl',REBUILD_API=api,REBUILD_WORKSPACE=str(frozen))
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (frozen/'backend').glob('*.py')}
    receipts=[];checks=[]
    def dump(name,value):(out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    def check(name,ok,**info):
        checks.append(dict(id=name,passed=bool(ok),**info));dump('checks.json',checks)
        if not ok:raise AssertionError(name)
    with (out/'server.log').open('w') as log:
        server=subprocess.Popen([str(frozen/'.venv/bin/python'),str(frozen/'scripts/serve_penb_e2e.py'),'--data',str(out/'data'),'--port',str(port)],cwd=frozen,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url=api,timeout=90,trust_env=False) as http:
                for _ in range(150):
                    try:
                        if http.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    await asyncio.sleep(.1)
                else:raise RuntimeError('Isolated API unavailable')
                before=http.get('/api/projects/'+doc['id']).json()
            params=StdioServerParameters(command=str(frozen/'.venv/bin/python'),args=[str(plugin/'scripts/launch_mcp.py')],cwd=plugin,env=env)
            async with stdio_client(params) as (reader,writer):
              async with ClientSession(reader,writer) as session:
                await session.initialize();tools={t.name for t in (await session.list_tools()).tools}
                async def call(name,args):
                    if name not in tools:raise ValueError('Installed tool missing: '+name)
                    r=await session.call_tool(name,args)
                    if r.isError:raise RuntimeError(str(r.content))
                    data=json.loads('\n'.join(x.text for x in r.content if x.type=='text'))
                    namefile=f'{len(receipts):03d}-{name}.json.gz';blob=gzip.compress(json.dumps(data,ensure_ascii=False).encode(),mtime=0)
                    (out/namefile).write_bytes(blob);receipts.append(dict(tool=name,file=namefile,sha256=hashlib.sha256(blob).hexdigest()))
                    dump('receipts.json',receipts);return data
                schema=await call('get_penb_working_schema',{})
                check('schema_unverified',schema['can_issue'] is False)
                preview=await call('preview_penb_working_calculation',dict(project_id=doc['id'],expected_revision=doc['revision'],configuration=cfg))
                check('closed_geometry',preview['geometry']['schema_valid'])
                check('same_source_model',preview['model_sha256']==expected['model_sha256'])
                job=await call('run_penb_working_calculation',dict(project_id=doc['id'],expected_revision=doc['revision'],configuration=cfg,preview_sha256=preview['preview_sha256'],acknowledgement='unsigned_working_draft'))
                jid=job['id'];start=time.monotonic()
                while time.monotonic()-start<1200:
                    await asyncio.sleep(2)
                    job=await call('get_job',dict(job_id=jid))
                    if job['status'] in ['complete','failed','interrupted','cancelled']:break
                check('mcp_job_completed',job['status']=='complete',error=job.get('error'))
                result=job['result'];dump('result.json',result)
                check('exact_preview_used',result['preview_sha256']==preview['preview_sha256'])
                check('not_statutory',not result['can_issue'] and not result['full_czech_penb_validated'])
                for case_id in ['actual','reference','retrofit','heat_pump']:
                    for metric in ['annual_delivered_kwh','annual_nonrenewable_primary_kwh']:
                        delta=result['cases'][case_id]['systems'][metric]-expected['cases'][case_id]['systems'][metric]
                        check(case_id+'.'+metric,abs(delta)<1e-6,delta_kwh=delta,scope='Implementation equivalence, not normative tolerance')
                    delta=result['cases'][case_id]['thermal']['annual_heating_need_kwh']-expected['cases'][case_id]['thermal']['annual_heating_need_kwh']
                    check(case_id+'.heating',abs(delta)<1e-6,delta_kwh=delta)
                if cfg.get('include_gain_attribution'):
                    gains=result['interior_gain_attribution'];target=expected['interior_gain_attribution']
                    check('gain_counterfactual.additional_annual_run',gains['additional_annual_hours_calculated']==8760 and not gains['baseline_result_used_as_counterfactual'])
                    check('gain_counterfactual.bounded_scope',not gains['can_issue'] and not gains['full_czech_section_E_validated'] and gains['systems_feedback_frozen_at_actual_physical_input'])
                    for metric in ['heating_without_interior_gains_kwh','actual_heating_kwh','effective_interior_gains_kwh']:
                        delta=gains[metric]-target[metric]
                        check('gain_counterfactual.'+metric,abs(delta)<1e-6,delta_kwh=delta)
                    check('gain_counterfactual.protocol',result['protocol']['interior_gain_attribution']==gains)
                    check('gain_counterfactual.daily_balance',all(len(z['daily'])==365 and z['maximum_attribution_balance_error_kwh']<1e-8 for z in gains['zones']))
                state=await call('get_penb_working_calculations',dict(project_id=doc['id']))
                runtime=await call('export_penb_replay_runtime',dict(project_id=doc['id'],job_id=jid))
                check('runtime_exact_job',runtime['implementation_sha256']==result['implementation_sha256'])
            with httpx.Client(base_url=api,timeout=90,trust_env=False) as http:
                for name,url in result['files'].items():
                    response=http.get(url);check('download.'+name,response.status_code==200);(out/name).write_bytes(response.content)
                check('project_unchanged',http.get('/api/projects/'+doc['id']).json()==before)
            check('backend_unchanged',hashes=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (frozen/'backend').glob('*.py')})
            summary=dict(plugin_version=json.loads((plugin/'plugin.json').read_text())['version'],actual_mcp_calls=len(receipts),tool_types=sorted({x['tool'] for x in receipts}),
                passed=sum(x['passed'] for x in checks),checks=len(checks),four_cases_recalculated=True,model_unchanged=True,live_database_opened=False,
                implementation_sha256=result['implementation_sha256'],complete_penb_accepted=False,can_issue=False)
            dump('summary.json',summary);print(json.dumps(summary))
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ['frozen','case','plugin','output']:p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--configuration',type=Path);p.add_argument('--expected-result',type=Path)
    a=p.parse_args();asyncio.run(run(a.frozen.resolve(),a.case.resolve(),a.plugin.resolve(),a.output.resolve(),a.configuration,a.expected_result))
