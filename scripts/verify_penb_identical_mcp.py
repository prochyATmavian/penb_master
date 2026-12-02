"""Installed plugin against the frozen identical-input project; no live edits."""
import argparse,asyncio,gzip,hashlib,json,os,socket,subprocess,time
from pathlib import Path
import httpx
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(frozen,case,plugin,output):
    output.mkdir(parents=True,exist_ok=False)
    doc=json.loads((case/'project.json').read_text());cfg=json.loads((case/'reference-D/input-configuration.json').read_text())
    job=json.loads((case/'reference-D/job.json').read_text())
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    api='http://127.0.0.1:'+str(port)
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1',
        REBUILD_API=api,REBUILD_WORKSPACE=str(frozen))
    with (output/'server.log').open('w') as log:
        server=subprocess.Popen([str(frozen/'.venv/bin/python'),str(frozen/'scripts/serve_penb_e2e.py'),
            '--data',str(case/'data'),'--port',str(port)],cwd=frozen,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            with httpx.Client(base_url=api,timeout=90,trust_env=False) as client:
                for _ in range(150):
                    try:
                        if client.get('/api/status').status_code==200:break
                    except httpx.TransportError:pass
                    await asyncio.sleep(.1)
                before=client.get('/api/projects/'+doc['id']).json()
            params=StdioServerParameters(command=str(frozen/'.venv/bin/python'),args=[str(plugin/'scripts/launch_mcp.py')],cwd=plugin,env=env)
            receipts=[]
            async with stdio_client(params) as (reader,writer):
                async with ClientSession(reader,writer) as session:
                    await session.initialize();available={x.name for x in (await session.list_tools()).tools}
                    calls=[('get_penb_working_schema',{}),('preview_penb_working_calculation',dict(project_id=doc['id'],expected_revision=doc['revision'],configuration=cfg)),
                        ('get_penb_working_calculations',dict(project_id=doc['id'])),('export_penb_replay_runtime',dict(project_id=doc['id'],job_id=job['id']))]
                    for name,args in calls:
                        if name not in available:raise ValueError('Installed plugin lacks '+name)
                        r=await session.call_tool(name,args)
                        if r.isError:raise RuntimeError(str(r.content))
                        value=json.loads('\n'.join(x.text for x in r.content if x.type=='text'))
                        (output/(name+'.json.gz')).write_bytes(gzip.compress(json.dumps(value,ensure_ascii=False).encode(),mtime=0))
                        receipts.append(dict(tool=name,passed=True,output_sha256=hashlib.sha256((output/(name+'.json.gz')).read_bytes()).hexdigest()))
                        if name=='get_penb_working_schema':
                            assert 'DeclaredProfile' in str(value) or 'DECLARED:' in str(value)
                            assert 'FullLoadMap' in str(value)
                        elif name=='preview_penb_working_calculation':
                            assert value['preview_sha256']==job['result']['preview_sha256']
                            assert not value['can_issue'] and value['geometry']['schema_valid']
                        elif name=='export_penb_replay_runtime':
                            assert value['implementation_sha256']==job['result']['implementation_sha256']
                            assert Path(value['path']).is_file()
            with httpx.Client(base_url=api,timeout=90,trust_env=False) as client:
                assert client.get('/api/projects/'+doc['id']).json()==before
            summary=dict(plugin=str(plugin),version=json.loads((plugin/'plugin.json').read_text())['version'],receipts=receipts,
                project_unchanged=True,live_database_opened=False,complete_penb_accepted=False)
            (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
            print(json.dumps(dict(actual_plugin_calls=len(receipts),passed=True,project_unchanged=True)))
        finally:
            server.terminate()
            try:server.wait(timeout=15)
            except subprocess.TimeoutExpired:server.kill();server.wait()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['frozen','case','plugin','output']:p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();asyncio.run(check(a.frozen.resolve(),a.case.resolve(),a.plugin.resolve(),a.output.resolve()))
