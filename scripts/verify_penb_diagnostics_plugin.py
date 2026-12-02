"""Exercise the installed diagnostics plugin through its real stdio transport."""
import asyncio
import hashlib
import json
import sys
from pathlib import Path

from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.penb_analytical_checks import case_data
from backend.penb_current_validation import report_html


async def verify(plugin,out):
    manifest=json.loads((plugin/'plugin.json').read_text())
    assert manifest['version']=='0.8.31'
    assert (plugin/'server/mcp_server.py').read_bytes()==(ROOT/'integrations/mcp_server.py').read_bytes()
    receipts=[]
    params=StdioServerParameters(command='python3',args=[str(plugin/'scripts/launch_mcp.py')],cwd=str(plugin))
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as client:
            await client.initialize()
            tools=await client.list_tools()
            hourly=next(t for t in tools.tools if t.name=='calculate_penb_hourly_zone')
            assert 'trace_hours' in hourly.inputSchema['properties']
            calls=[('calculate_penb_hourly_zone',dict(case=case_data('window','limited',radiant=True),trace_hours=[0,72,8759])),
                   ('run_penb_reference_tests',{}),('get_penb_compliance_register',{}),('get_penb_working_schema',{})]
            for name,args in calls:
                answer=await client.call_tool(name,args)
                assert not answer.isError,answer
                result=json.loads('\n'.join(c.text for c in answer.content if c.type=='text'))
                # Record the exact argument digest without copying 9504 rows.
                receipts.append(dict(tool=name,arguments_sha256=hashlib.sha256(json.dumps(args,sort_keys=True).encode()).hexdigest(),result=result))
    by_tool={r['tool']:r['result'] for r in receipts}
    calculation=by_tool['calculate_penb_hourly_zone']
    assert len(calculation['nodal_trace'])==3
    assert not calculation['can_issue']
    assert max(t['maximum_node_balance_error_w'] for t in calculation['nodal_trace'])<1e-7
    report=by_tool['run_penb_reference_tests']
    assert report['analytical_hourly_checks']['passed_cases']==12
    suite=report['hourly_verification_suite']
    assert suite['executed_cases']==6 and not suite['all_cases_accepted']
    assert all(c['nodal_audit']['hours_audited']==48 for c in suite['cases'])
    assert report['validation_policy']=='current_editions_only'
    assert not report['historical_drafts_executed']
    assert not by_tool['get_penb_compliance_register']['can_generate_unsigned_penb']
    assert len(tools.tools)==151
    output=dict(version=manifest['version'],installed_plugin=str(plugin),tools=len(tools.tools),actual_calls=len(receipts),
        project_mutated=False,transport_verified=True,full_czech_penb_validated=False,receipts=receipts)
    out.mkdir(parents=True,exist_ok=True)
    (out/'plugin-execution.json').write_text(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    (out/'reference-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    (out/'reference-report.html').write_text(report_html(report))
    print(json.dumps({k:v for k,v in output.items() if k!='receipts'},ensure_ascii=False))


if __name__=='__main__':asyncio.run(verify(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve()))
