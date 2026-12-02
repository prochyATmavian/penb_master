"""Read the installed plugin and preserve the starting state for facade refinement."""
import asyncio,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/vranov-hasicka-other-facades'
PID='5b25f488-7f78-4dc9-b8f1-5f153a7015c5'
PLUGIN=Path('/Users/prochy/.codex/plugins/cache/rebuild-local-dev/rebuild-assistant/0.4.1')

async def main():
    params=StdioServerParameters(command='python3',args=[str(PLUGIN/'scripts/launch_mcp.py')],cwd=str(PLUGIN))
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as c:
            await c.initialize()
            names=[]
            for tool,filename in [('get_project','before'),('get_reconstruction_plan','plan-before'),('get_source_coverage','coverage-before'),('get_document_building_schema','document-schema')]:
                r=await c.call_tool(tool,{} if 'schema' in tool else {'project_id':PID})
                if r.isError:raise RuntimeError(str(r))
                data=json.loads(next(x.text for x in r.content if x.type=='text'))
                (OUT/(filename+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2))
                names.append(tool)
            d=json.loads((OUT/'before.json').read_text())['document']
            print(json.dumps(dict(revision=d['revision'],name=d['name'],assets=len(d['evidence']),tools=names),ensure_ascii=False))

if __name__=='__main__':asyncio.run(main())
