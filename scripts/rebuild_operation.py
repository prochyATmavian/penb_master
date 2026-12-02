"""Run only a registered RE:BUILD MCP function; retain exact arguments/results."""
import argparse,asyncio,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from jsonschema import validate


async def execute(plugin,operation,arguments):
    plugin=Path(plugin).expanduser().resolve()
    async with stdio_client(StdioServerParameters(command='python3',args=[str(plugin/'scripts/launch_mcp.py')],cwd=str(plugin))) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize();catalog=await client.list_tools();registered={t.name:t for t in catalog.tools}
            if operation not in registered:raise ValueError('Unimplemented operation: '+operation)
            validate(arguments,registered[operation].inputSchema)
            result=await client.call_tool(operation,arguments)
            raw='\n'.join(c.text for c in result.content if c.type=='text')
            if result.isError:raise ValueError(raw)
            try:parsed=json.loads(raw)
            except json.JSONDecodeError:parsed=raw
            return dict(tool=operation,arguments=arguments,registered_schema=registered[operation].inputSchema,result=parsed)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plugin',required=True);p.add_argument('--function',required=True);p.add_argument('--arguments',default='{}');p.add_argument('--output',required=True);args=p.parse_args()
    receipt=asyncio.run(execute(args.plugin,args.function,json.loads(args.arguments)))
    out=Path(args.output);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
    result=receipt['result']
    print(json.dumps(dict(tool=args.function,receipt=str(out.resolve()),result_keys=list(result) if isinstance(result,dict) else None),ensure_ascii=False))
