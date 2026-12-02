"""Read-only proof of the installed stdio plugin and actual local API."""
import argparse,asyncio,hashlib,json,os,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


async def verify(plugin,project,output):
    from mcp import ClientSession,StdioServerParameters
    from mcp.client.stdio import stdio_client
    info=json.loads((plugin/'plugin.json').read_text())
    launcher=plugin/'scripts/launch_mcp.py'
    env={**os.environ,'REBUILD_WORKSPACE':str(ROOT),'REBUILD_PYTHON':str(ROOT/'.venv/bin/python'),
        'REBUILD_API':'http://127.0.0.1:8765','PYTHONDONTWRITEBYTECODE':'1'}
    params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(launcher)],cwd=str(plugin),env=env)
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as session:
            await session.initialize()
            catalogue=await session.list_tools()
            names={t.name for t in catalogue.tools}
            expected={'get_penb_pipeline','get_penb_pipeline_schema','preview_penb_pipeline','run_penb_pipeline',
                'record_penb_measures_proposal'}
            assert expected<=names,expected-names
            async def call(name,arguments):
                response=await session.call_tool(name,arguments)
                assert not response.isError,response
                return json.loads('\n'.join(b.text for b in response.content if b.type=='text'))
            schema=await call('get_penb_pipeline_schema',{})
            state=await call('get_penb_pipeline',{'project_id':project})
            assert state['project_id']==project and len(schema['steps'])==9
            proposals=schema['measures_proposal_registration']
            assert proposals['creates_source_fact'] is False and proposals['accepts_method'] is False
            assert {'revision','package'} <= proposals['request']['properties'].keys()
            assert not state.get('server_restart_required'),state.get('error')
    canonical=(ROOT/'integrations/mcp_server.py').read_bytes()
    assert (plugin/'server/mcp_server.py').read_bytes()==canonical
    proof=dict(installed_version=info['version'],installed_path=str(plugin),new_tools=sorted(expected),
        live_pipeline_version=schema['version'],live_project_id=project,live_project_revision=state['revision'],
        server_matches_canonical=True,server_restart_required=False,
        schema_and_state_read_via_actual_stdio=True,annual_calculation_started=False,
        registration_schema_verified_without_writing_project=True,
        installed_server_sha256=hashlib.sha256(canonical).hexdigest())
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(proof,ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plugin',type=Path,required=True)
    p.add_argument('--project',required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();asyncio.run(verify(a.plugin.resolve(),a.project,a.output.resolve()))
