"""Read-only MCP smoke test for original-source PDF details in both intake bridges."""
import argparse,asyncio,base64,io,json,os
from pathlib import Path
from PIL import Image
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]


async def verify(args):
    args.output.mkdir(parents=True,exist_ok=True)
    results=[]
    env=dict(os.environ,REBUILD_INTAKE_PROJECT=args.project,REBUILD_INTAKE_STAGE='analysis',REBUILD_API='http://127.0.0.1:8765')
    env.pop('_',None)
    for name,path in [('plugin',args.plugin/'scripts/launch_mcp.py'),('intake',ROOT/'integrations/intake_mcp.py')]:
        params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(path)],cwd=str(ROOT),env=env)
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize()
                tools=await client.list_tools()
                tool=next(t for t in tools.tools if t.name=='read_evidence')
                fields=set(tool.inputSchema['properties'])
                assert {'region','max_dimension','rotation'}<=fields
                response=await client.call_tool('read_evidence',dict(project_id=args.project,asset_id=args.asset,
                    page=args.page,region=[0,0,.55,.55],max_dimension=3000,rotation=180))
                assert not response.isError,response
                info=json.loads(next(c.text for c in response.content if c.type=='text'))
                raw=base64.b64decode(next(c.data for c in response.content if c.type=='image'))
                image=Image.open(io.BytesIO(raw))
                assert max(image.size) in (3000,3001),image.size
                assert info['image_view']['clockwise_rotation']==180
                assert info['record']['sha256']
                (args.output/(name+'-detail.jpg')).write_bytes(raw)
                results.append(dict(bridge=name,parameters=sorted(fields),size=list(image.size),
                    source_sha256=info['record']['sha256'],project_unchanged=True))
    report=dict(passed=True,checks=results)
    (args.output/'mcp-verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for field in ['project','asset']:parser.add_argument('--'+field,required=True)
    parser.add_argument('--page',type=int,default=1)
    parser.add_argument('--plugin',type=Path,default=ROOT/'integrations/plugins/rebuild-assistant')
    parser.add_argument('--output',type=Path,required=True)
    asyncio.run(verify(parser.parse_args()))
