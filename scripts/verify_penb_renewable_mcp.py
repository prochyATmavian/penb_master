"""Exercise the packaged stdio tool surface against the current local API."""
import asyncio,json,os
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).resolve().parents[1]

async def main():
    server=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(ROOT/'integrations/plugins/rebuild-assistant/server/mcp_server.py')],
        cwd=str(ROOT),env={**os.environ,'REBUILD_API':'http://127.0.0.1:8765'})
    async with stdio_client(server)as (read,write):
        async with ClientSession(read,write)as session:
            await session.initialize();listed=await session.list_tools()
            names={tool.name for tool in listed.tools}
            required={'get_penb_renewable_dispatch_contract','bind_penb_chp_renewable_producer','calculate_penb_renewable_dispatch'}
            assert required<=names
            contract=await session.call_tool('get_penb_renewable_dispatch_contract',{})
            assert not contract.isError
            source=dict(title='MCP one-hour balance witness',edition='2026-11-12',locator='198 = 70 + 30 + 98 kWh',sha256='a'*64)
            case=dict(source_basis=source,producers=[dict(id='PV',kind='pv',source_basis=source,electricity_kwh=[198.],
                electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,available_heat_kwh=[0.],
                electricity_resource_factor=0.,heat_resource_factor=0.)],electricity_priority=['PV'],heat_priority=['PV'],
                electrical_loads_kwh={'lighting':[70.]},non_epb_load_kwh=[30.])
            result=await session.call_tool('calculate_penb_renewable_dispatch',dict(case=case))
            assert not result.isError
            text=''.join(c.text for c in result.content if c.type=='text')
            value=json.loads(text)
            assert value['grid_export_kwh']==98.
            assert 'hourly'not in value
            record=dict(status='passed',packaged_stdio_startup_verified=True,new_tools=sorted(required),
                total_discovered_tools=len(names),current_local_API_called=True,one_hour_grid_export_kwh=value['grid_export_kwh'],
                installed_host_process_reloaded=False,project_mutated=False,whole_PENB_accepted=False)
            (ROOT/'artifacts/penb-renewable-parity-2026-11-12/mcp-live.json').write_text(json.dumps(record,indent=2)+'\n')
            print(json.dumps(record))
if __name__=='__main__':asyncio.run(main())
