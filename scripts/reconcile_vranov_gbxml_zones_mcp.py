"""Use real registered MCP preview/apply; never patch a project/DB directly."""
import argparse,asyncio,hashlib,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/vranov-native-zones-2026-11-18'
PID='5b25f488-7f78-4dc9-b8f1-5f153a7015c5'

async def call(session,name,args):
    r=await session.call_tool(name,args)
    if r.isError:raise RuntimeError(str(r.content))
    d=r.structuredContent or json.loads(next(c.text for c in r.content if c.type=='text'))
    return d.get('result',d)

async def main(apply):
    OUT.mkdir(parents=True,exist_ok=True)
    params=StdioServerParameters(command=str(ROOT/'.venv/bin/python'),args=[str(ROOT/'integrations/mcp_server.py')])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            await session.initialize();available={t.name for t in (await session.list_tools()).tools}
            assert {'get_gbxml_thermal_schema','preview_gbxml_thermal_zones','apply_gbxml_thermal_zones'}<=available
            schema=await call(session,'get_gbxml_thermal_schema',{});(OUT/'schema.json').write_text(json.dumps(schema,ensure_ascii=False,indent=2))
            data=await call(session,'get_project',{'project_id':PID});doc=data['document'];source=ROOT/'output/gbxml/hasicska-zbrojnice-vranov/hasicska-zbrojnice-vranov-obdelnik-a-horni-dvere-v10.gbxml'
            if apply:
                request=json.loads((OUT/'request.json').read_text());preview=json.loads((OUT/'preview.json').read_text())
                assert request['revision']==doc['revision'],'Project changed; inspect new preview first'
                request['preview_sha256']=preview['preview_sha256']
                saved=await call(session,'apply_gbxml_thermal_zones',{'project_id':PID,'parameters':request});(OUT/'apply.json').write_text(json.dumps(saved,ensure_ascii=False,indent=2));print(json.dumps({'applied_revision':saved['document']['revision'],'rooms':len(saved['document']['thermal_zones']),'export_url':saved['export_url']}));return
            if (OUT/'before.json').exists():raise RuntimeError('Retain original preview; select existing apply or inspect saved results')
            (OUT/'before.json').write_text(json.dumps(doc,ensure_ascii=False))
            request=dict(revision=doc['revision'],source_path=str(source),source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),reference_building_sha256=doc['building']['geometry_hash'],source_frame='east-north-up',solid_partition_pairs=[['Z04','Z06']],roof_height_parts={'Z01':'hz-south-roof','Z03':'hz-north-roof'},note='Zadání uživatele: zachovat obálku z Okolí a stíny, převzít dispozici a návaznosti z exportního gbXML a doplnit příčku Z04/Z06. Rozměry neověřených dveří, schodiště a skryté skladby zůstávají pracovními podklady.')
            preview=await call(session,'preview_gbxml_thermal_zones',{'project_id':PID,'parameters':request})
            (OUT/'request.json').write_text(json.dumps(request,ensure_ascii=False,indent=2));(OUT/'preview.json').write_text(json.dumps(preview,ensure_ascii=False,indent=2))
            print(json.dumps({'revision':doc['revision'],'preview_sha256':preview['preview_sha256'],'rooms':len(preview['rooms']),'closed':preview['report']['closure']['closed'],'height_changes':preview['report']['height_changes'],'partitions':preview['report']['partition_changes']},ensure_ascii=False))

p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');p.add_argument('--output-dir',type=Path);a=p.parse_args()
if a.output_dir:OUT=a.output_dir.resolve()
asyncio.run(main(a.apply))
