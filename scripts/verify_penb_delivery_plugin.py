"""Installed local plugin -> evidence -> two annual references -> PDF/replay.

A controlled synthetic operand/transport test, not raw-AI extraction or an
independent normative/vendor acceptance. Never opens the real project DB.
"""
import argparse,asyncio,copy,gzip,hashlib,json,os,socket,subprocess,sys,time
from pathlib import Path
import httpx
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]


def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()


async def run(plugin,out,zone_coupling=None):
    from backend import store,penb,penb_workflow as w
    from backend.models import demo_document
    from backend.penb_document import DocumentData
    from backend.penb_requirements import Route
    from test_penb_workflow import supplied,replace
    from test_penb_document_data import metadata
    from test_epb_building import BASIS
    out.mkdir(parents=True,exist_ok=False)
    store.DATA=out/'data';store.init()
    base=store.save(demo_document('delivery-plugin-synthetic'))
    ready=supplied(base);cfg=w.configuration(ready)
    cfg.include_sensitivity=False;cfg.include_gain_attribution=False
    if zone_coupling is not None:cfg.zone_coupling=zone_coupling
    cfg.document_data=DocumentData.model_validate(metadata(list(cfg.zones)))
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='major_change',exemptions_claimed=False,change=dict(source_basis=BASIS,
        original_energy_reference_area_m2=90,resulting_energy_reference_area_m2=90))
    raw=cfg.model_dump(mode='json');records=penb.input_map(ready)
    for group,fields in w.GROUP_FIELDS.items():
        for field in fields:
            if field in raw and field not in ['constructions','reference_un20']:
                records[group]['value'].setdefault('calculation',{})[field]=copy.deepcopy(raw[field])
    complete_inputs=list(records.values())
    prepared=penb.save_inputs(base,penb.Configuration(revision=base.revision,inputs=complete_inputs))
    incomplete=replace(prepared,'opaque',lambda row:row['value']['calculation']['constructions']['wall'].pop('capacity_j_m2k'))
    doc=store.save(incomplete,expected=base.revision)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    api='http://127.0.0.1:'+str(port)
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1',
        REBUILD_API=api,REBUILD_WORKSPACE=str(ROOT))
    receipts=[];sources={p.name:digest(p) for p in (ROOT/'backend').glob('*.py')}
    with (out/'server.log').open('w') as log:
        server=subprocess.Popen([str(ROOT/'.venv/bin/python'),str(ROOT/'scripts/serve_penb_e2e.py'),
            '--data',str(store.DATA),'--port',str(port)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url=api,timeout=120,trust_env=False) as client:
                for _ in range(150):
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    await asyncio.sleep(.1)
                else:raise RuntimeError('Isolated server did not start')
                params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(plugin/'scripts/launch_mcp.py')],cwd=plugin,env=env)
                async with stdio_client(params) as (reader,writer):
                    async with ClientSession(reader,writer) as session:
                        await session.initialize();catalogue={x.name for x in (await session.list_tools()).tools}
                        async def call(name,**args):
                            assert name in catalogue,name
                            response=await session.call_tool(name,args)
                            if response.isError:raise RuntimeError(str(response.content))
                            result=json.loads('\n'.join(x.text for x in response.content if x.type=='text'))
                            target=out/(str(len(receipts)+1).zfill(2)+'-'+name+'.json.gz')
                            target.write_bytes(gzip.compress(json.dumps(result,ensure_ascii=False).encode(),mtime=0))
                            receipts.append(dict(tool=name,passed=True,output=target.name,sha256=digest(target)))
                            return result
                        schema=await call('get_penb_questions_schema');assert not schema['can_issue']
                        questions=await call('get_penb_questions',project_id=doc.id)
                        item=next(q for q in questions['questions'] if q['path']=='constructions.wall.capacity_j_m2k')
                        event={k:item[k] for k in ['question_id','context_sha256']}
                        event.update(status='unknown',note='Synthetic unavailable capacity before controlled transfer.')
                        await call('record_penb_question_events',project_id=doc.id,expected_revision=doc.revision,events=[event])
                        revision=client.get('/api/projects/'+doc.id).json()['revision']
                        unresolved=await call('get_penb_workflow',project_id=doc.id)
                        assert not unresolved['questions'] and not unresolved['calculation']['ready_for_working_preview']
                        # Restore known test data through the same declared-input
                        # API used by an agent; never treat unknown as a value.
                        await call('record_penb_inputs',project_id=doc.id,expected_revision=revision,inputs=complete_inputs)
                        revision=client.get('/api/projects/'+doc.id).json()['revision']
                        acceptance=await call('preview_penb_input_review',project_id=doc.id,expected_revision=revision)
                        assert acceptance['ready']
                        await call('accept_penb_input_review',project_id=doc.id,expected_revision=revision,
                            preview_sha256=acceptance['preview_sha256'],critical_operand_paths=acceptance['critical_operand_paths'],
                            reviewer_role='agent',note='Synthetic input transport review; not human approval or normative certification.')
                        revision=client.get('/api/projects/'+doc.id).json()['revision']
                        preview=await call('preview_penb_working_calculation',project_id=doc.id,expected_revision=revision)
                        assert preview['reference_plan']['requirement_regime']=='existing_or_changed'
                        assert set(preview['reference_inputs'])=={'classification','requirement'}
                        job=await call('run_penb_working_calculation',project_id=doc.id,expected_revision=revision,
                            preview_sha256=preview['preview_sha256'],configuration=preview['configuration'],acknowledgement='unsigned_working_draft')
                        deadline=time.monotonic()+300
                        while time.monotonic()<deadline:
                            job=client.get('/api/jobs/'+job['id']).json()
                            if job['status'] in ['complete','failed','interrupted']:break
                            await asyncio.sleep(1)
                        assert job['status']=='complete',job.get('error')
                        result=job['result'];assert len(result['cases'])==5
                        if zone_coupling=='annex_d_previous_surface':
                            for row in result['cases'].values():
                                thermal=row['thermal']
                                assert thermal['coupling_audit']['method']==zone_coupling
                                assert thermal['coupling_audit']['annex_d_previous_hour_boundary_implemented']
                                assert thermal['boundary_flow_audit']['accounting_scope']=='zone_local_algorithm_with_delayed_boundary_reservoirs'
                                assert 'lagged_partition_boundary_net_kwh' in thermal['boundary_flow_audit']['annual']
                        assert not result['can_issue'] and not result['full_czech_penb_validated']
                        for purpose in ['classification','requirement']:
                            assert result['reference_calculations'][purpose]['thermal_input_sha256']==preview['reference_inputs'][purpose]['thermal_input_sha256']
                        assert not result['protocol']['can_generate_complete_unsigned_penb']
                        for name in ['report.pdf','result.json','protocol-data.json','replay.zip']:
                            response=client.get(result['files'][name]);response.raise_for_status();(out/name).write_bytes(response.content)
                        if zone_coupling=='annex_d_previous_surface':
                            import fitz
                            with fitz.open(out/'report.pdf') as pdf:
                                text=' '.join(' '.join(page.get_text().split()) for page in pdf)
                            assert 'audit zónového algoritmu' in text
                            assert 'není fyzická celková akumulace' in text
                            assert all(v=='' for v in result['protocol']['signature_block'].values())
                        engine=await call('export_penb_replay_runtime',project_id=doc.id,job_id=job['id'])
                        assert not engine['house_data_included']
                        final=client.get('/api/projects/'+doc.id).json()
                        (out/'project.json').write_text(json.dumps(final,ensure_ascii=False,indent=2))
                        (out/'job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2))
                from scripts.replay_penb_assessment import replay
                reproduced=replay(out/'replay.zip');assert reproduced['cases']==5
                assert sources=={p.name:digest(p) for p in (ROOT/'backend').glob('*.py')},'Backend changed during E2E'
                result=dict(passed=True,plugin=str(plugin),version=json.loads((plugin/'plugin.json').read_text())['version'],
                    zone_coupling=cfg.zone_coupling,
                    tools=len(catalogue),receipts=receipts,annual_cases=5,hours_per_case=8760,replay=reproduced,
                    source_sha256=sources,real_database_opened=False,source_extraction_by_ai_tested=False,
                    normative_acceptance=False,complete_unsigned_penb=False,can_issue=False)
                (out/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
                print(json.dumps({k:v for k,v in result.items() if k not in ['source_sha256','receipts']},ensure_ascii=False))
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plugin',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--zone-coupling',choices=['simultaneous_research','uncoupled_iso52016','annex_d_iterated','annex_d_previous_surface'])
    a=p.parse_args();asyncio.run(run(a.plugin.resolve(),a.output.resolve(),a.zone_coupling))
