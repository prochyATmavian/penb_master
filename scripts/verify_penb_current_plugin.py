"""Actual installed MCP execution; no writes to real project documents."""
import asyncio,json,sys
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tests'))
from test_penb_tapered import assembly as tapered
from test_penb_fastener_geometry import assembly as anchor


async def verify(plugin):
    expected=json.loads((plugin/'plugin.json').read_text());assert expected['version']=='0.8.26'
    calls=[('get_penb_construction_schema',{}),('calculate_penb_construction',dict(case=tapered())),
        ('calculate_penb_construction',dict(case=anchor('fasteners_recessed_f3_2',penetrated_length_m=.1))),
        ('run_penb_reference_tests',{}),('get_penb_compliance_register',{}),('get_penb_working_schema',{})]
    receipts=[]
    params=StdioServerParameters(command='python3',args=[str(plugin/'scripts/launch_mcp.py')],cwd=str(plugin))
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as client:
            await client.initialize();catalogue=await client.list_tools()
            for name,args in calls:
                answer=await client.call_tool(name,args)
                assert not answer.isError,answer
                result=json.loads('\n'.join(c.text for c in answer.content if c.type=='text'))
                receipts.append(dict(tool=name,arguments=args,result=result))
    assert 'tapered_layer' in receipts[0]['result']['assembly']['properties']
    assert receipts[1]['result']['tapered_layer_calculation']['films_counted_once']
    assert receipts[2]['result']['correction_calculations'][1]['coefficient']<.8
    assert receipts[3]['result']['validation_policy']=='current_editions_only'
    assert receipts[3]['result']['summary']['checks']==183
    assert receipts[3]['result']['summary']['failed_checks']==3
    assert not receipts[3]['result']['full_czech_penb_validated']
    assert receipts[4]['result']['validation_policy']['default']=='current_editions_only'
    out=ROOT/'artifacts/penb-current-validation/plugin-execution.json'
    payload=dict(installed_plugin=str(plugin),version=expected['version'],tools=len(catalogue.tools),actual_calls=len(receipts),
        transport_and_component_execution_verified=True,project_mutated=False,full_czech_penb_validated=False,receipts=receipts)
    out.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in payload.items() if k!='receipts'},ensure_ascii=False))


if __name__=='__main__':asyncio.run(verify(Path(sys.argv[1]).resolve()))
