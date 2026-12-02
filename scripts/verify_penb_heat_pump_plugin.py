"""Exercise the owned local plugin through real stdio MCP, no house writes."""
import asyncio
import hashlib
import json
import math
from pathlib import Path
import sys
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'integrations/plugins/rebuild-assistant'


async def run(output):
    basis=dict(title='Synthetic rational continuous-modulation anchors',edition='2026-10-22',
        sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        locator='Current EN15316-4-2 equations18–24,31–32, mathematical checks not a published normative case')
    body=dict(profile=dict(method='EN15316-4-2:2017-A-continuous-electric-18-24-31-32',
        scope='dedicated_heating_continuous_modulation_no_cycling_no_storage',source_basis=basis,
        performance_at_actual_conditions_basis=basis,no_additional_generation_losses_confirmed=True,
        no_external_auxiliary_inside_this_profile_confirmed=True,idle_losses_outside_conditioned_zones_confirmed=True,
        points=dict(source_inlet_c=7,condenser_outlet_c=35,full_load_output_kw=6,full_load_cop=3,
            minimum_continuous_load_ratio=.25,included_auxiliary_kw=.1,powered=True)),
        required_output_kwh=[6,1.5,3,0])
    params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),
        args=[str(PLUGIN/'scripts/launch_mcp.py')],cwd=str(PLUGIN))
    receipts=[]
    async with stdio_client(params) as (reader,writer):
        async with ClientSession(reader,writer) as client:
            await client.initialize();catalogue=await client.list_tools()
            names={t.name for t in catalogue.tools}
            assert 'calculate_penb_heat_pump_continuous' in names
            for name,args in [('get_penb_schema',{}),('get_penb_working_schema',{}),
                    ('calculate_penb_heat_pump_continuous',dict(case=body))]:
                answer=await client.call_tool(name,args);assert not answer.isError,answer
                value=json.loads('\n'.join(c.text for c in answer.content if c.type=='text'))
                receipts.append(dict(tool=name,result=value))
            bad=dict(body,required_output_kwh=[.5])
            answer=await client.call_tool('calculate_penb_heat_pump_continuous',dict(case=bad))
            assert answer.isError,'Unsupported cycling must fail, not silently use a COP'
    schema,working,heat=[r['result'] for r in receipts]
    assert 'heat_pump_continuous_component' in schema
    assert 'reference_glazing_optics' in working['configuration']['properties']
    assert 'heat_pump_profile' in working['configuration']['$defs']['HeatingSource']['properties']
    assert all(math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12) for a,b in
        zip(heat['electricity_input_kwh'],[2,.5,17/18,.1]))
    assert not heat['can_issue'] and not heat['part_load_cycling_implemented']
    assert output.exists() is False
    report=dict(version=json.loads((PLUGIN/'plugin.json').read_text())['version'],
        verified_source_plugin=str(PLUGIN),host_installed_metadata_refreshed=False,
        tools_discovered=len(names),actual_successful_calls=3,unsupported_cycling_rejected=True,
        request=body,heat_pump_result=heat,
        schema_sha256=hashlib.sha256(json.dumps(schema,sort_keys=True).encode()).hexdigest(),
        project_mutated=False,complete_penb_accepted=False,can_issue=False)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('request','heat_pump_result')}))


if __name__=='__main__':asyncio.run(run(Path(sys.argv[1]).resolve()))
