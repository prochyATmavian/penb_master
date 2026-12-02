"""Case runner: call the installed MCP plugin and retain compact, replayable tool logs."""
import argparse,asyncio,base64,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/vranov-hasicka-other-facades'
CACHE=Path('/Users/prochy/.codex/plugins/cache/rebuild-local-dev/rebuild-assistant')
PLUGIN=max((p for p in CACHE.iterdir() if (p/'scripts/launch_mcp.py').exists()),key=lambda p:tuple(int(v) for v in p.name.split('.')))

async def main(request):
    steps=json.loads(request.read_text())
    params=StdioServerParameters(command='python3',args=[str(PLUGIN/'scripts/launch_mcp.py')],cwd=str(PLUGIN))
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            for step in steps:
                result=await client.call_tool(step['tool'],step.get('arguments',{}))
                if result.isError:raise RuntimeError(str(result))
                texts=[];images=[]
                for block in result.content:
                    if block.type=='text':
                        try:texts.append(json.loads(block.text))
                        except ValueError:texts.append(block.text)
                    elif block.type=='image':
                        dest=OUT/(step['output']+f'-image-{len(images)}.png')
                        dest.write_bytes(base64.b64decode(block.data));images.append(str(dest))
                data=texts[0] if len(texts)==1 else texts
                (OUT/(step['output']+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2))
                with (OUT/'mcp-calls.jsonl').open('a') as log:log.write(json.dumps(dict(plugin=str(PLUGIN),tool=step['tool'],arguments=step.get('arguments',{}),output=step['output'],images=images),ensure_ascii=False)+'\n')
                print(json.dumps(dict(tool=step['tool'],output=step['output'],images=images),ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('request',type=Path);args=p.parse_args();asyncio.run(main(args.request))
