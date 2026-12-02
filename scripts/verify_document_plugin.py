"""Exercise the packaged stdio plugin against an isolated local API and database.

Uses a labelled synthetic raster PDF and an explicitly authored recipe. Checks
real tools/files/export/replay; it does not claim autonomous AI interpretation.
Never modifies a saved user building or its database.
"""
import asyncio,base64,json,os,socket,subprocess,sys,tempfile,threading,time,zipfile
from pathlib import Path
from PIL import Image,ImageDraw
import httpx,uvicorn
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import store
from backend.app import app
from scripts.check_local_plugin import validate_package
PLUGIN=ROOT/'integrations/plugins/rebuild-assistant'
OUTPUT=ROOT/'artifacts/plugin-document-verification'


def create_source(path):
    image=Image.new('RGB',(1000,1000),'white');d=ImageDraw.Draw(image)
    d.text((70,70),'SYNTHETIC PLUGIN TEST / 2026 / NO ACTUAL SITE',fill='black')
    d.rectangle((100,400,600,800),outline='black',width=5)
    d.line([(100,835),(100,875),(100,855),(600,855),(600,835),(600,875)],fill='black',width=2)
    d.text((320,865),'10 m',fill='black');d.text((650,500),'Height / roof: UNKNOWN',fill='black')
    image.save(path,'PDF',resolution=144)


def replace_asset(value,asset):
    if isinstance(value,dict):return {k:(asset if k=='asset_id' else replace_asset(v,asset)) for k,v in value.items()}
    if isinstance(value,list):return [replace_asset(v,asset) for v in value]
    return value


async def exercise(api,source):
    params=StdioServerParameters(command='python3',args=[str(PLUGIN/'scripts/launch_mcp.py')],cwd=str(PLUGIN),env={**os.environ,'REBUILD_API':api})
    with httpx.Client(base_url=api,timeout=60) as http:
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as client:
                await client.initialize();catalog=await client.list_tools();tools={t.name:t for t in catalog.tools}
                assert 'model_path' not in tools['prepare_building_intake'].inputSchema.get('required',[])
                async def call(name,args):
                    result=await client.call_tool(name,args);assert not result.isError,(name,result)
                    return json.loads(next(c.text for c in result.content if c.type=='text'))
                intake=await call('prepare_building_intake',dict(name='Plugin 0.2.0 · synthetic drawing verification',document_paths=[str(source)]))
                pid=intake['project_id'];revision=intake['revision'];asset=intake['assets'][0]['asset_ids'][0]
                assert intake['plan']['route']=='documents' and not intake['plan']['visual_draft_ready']
                same=await call('prepare_building_intake',dict(name='Plugin 0.2.0 · synthetic drawing verification',document_paths=[str(source)]))
                assert (same['project_id'],same['revision'])==(pid,revision)
                inspected=await client.call_tool('read_evidence',dict(project_id=pid,asset_id=asset,page=1));assert not inspected.isError
                pixels=next(c for c in inspected.content if c.type=='image')
                (OUTPUT/'inspected-source.jpg').write_bytes(base64.b64decode(pixels.data))
                schema=await call('get_document_building_schema',{});assert 'blocks' in schema['recipe']['properties']
                raw=json.loads((PLUGIN/'skills/reconstruct-building/references/drawing-example.json').read_text())
                recipe=replace_asset(raw,asset)
                before=http.get(f'/api/projects/{pid}').json()
                preview=await call('preview_document_building',dict(project_id=pid,expected_revision=revision,recipe=recipe))
                assert http.get(f'/api/projects/{pid}').json()==before and abs(preview['footprint_area_m2']-80)<.001
                doc=await call('apply_document_building',dict(project_id=pid,expected_revision=revision,recipe=recipe));revision=doc['revision']
                assert not doc['approved_revision'] and doc['building']['parts']
                stale=await client.call_tool('apply_document_building',dict(project_id=pid,expected_revision=revision-1,recipe=recipe))
                assert stale.isError
                refs=[dict(asset_id=asset,page=1)]
                def item(topic,status,value,basis,description):
                    return dict(id=topic,topic=topic,status=status,value=value,basis=basis,description=description,
                        uncertainty='Synthetic fixture; no physical building survey.',next_action='Obtain field data before a real building model.',source_refs=refs)
                items=[item('identity','documented','Synthetic fixture','document','Page title identifies this as a synthetic test, not a real building.'),
                    item('state','documented','2026 synthetic source','document','The source page is explicitly labelled 2026 and synthetic.'),
                    item('scale','documented','10 m anchor','document','The drawing shows a 10 m control dimension.'),
                    item('levels','estimated','3 m height','assumption','Height absent from drawing; 3 m used only as a disclosed test assumption.'),
                    item('roof','estimated','flat visual roof','assumption','Roof not measured; flat test roof chosen explicitly.'),
                    item('openings','missing',None,'unknown','Window and door positions are not shown.'),
                    item('interior','missing',None,'unknown','Partitions and stairs are not shown.'),
                    item('materials','missing',None,'unknown','No construction assemblies or U-values are available.'),
                    item('operation','missing',None,'unknown','Operation, occupancy and HVAC are unknown.')]
                doc=await call('record_reconstruction_review',dict(project_id=pid,expected_revision=revision,
                    scope='Synthetic 10 by 8 m rectangle, authored interpretation, 3 m assumed height and flat assumed roof.',items=items,inspected_pages=refs))
                report=await call('get_reconstruction_report',dict(project_id=pid))
                assert report['report_current'] and report['counts']['estimated']==2 and report['counts']['missing']==4
                plan=await call('get_reconstruction_plan',dict(project_id=pid));assert plan['visual_draft_ready'] and not plan['energy_ready']
                exports=await call('export_completed_building',dict(project_id=pid))
                # Tool URLs must come from the current isolated API, not the live project runtime.
                urls={k:v for k,v in exports.items() if isinstance(v,str) and v.startswith(api)}
                assert urls,exports
                for fmt,route in [('obj','obj'),('ifc','ifc'),('zip','replay')]:
                    r=http.get(f'/api/projects/{pid}/building/{route}');r.raise_for_status();(OUTPUT/f'building.{fmt}').write_bytes(r.content)
                exported=await call('export_reconstruction_report',dict(project_id=pid))
                r=http.get(exported['report_url']);r.raise_for_status();assert r.json()==report
                (OUTPUT/'reconstruction-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
                bundle=OUTPUT/'replay';bundle.mkdir(exist_ok=True)
                with zipfile.ZipFile(OUTPUT/'building.zip') as z:
                    assert 'reconstruction-report.json' in z.namelist();z.extractall(bundle)
                subprocess.run([sys.executable,str(ROOT/'scripts/replay_building.py'),'--bundle',str(bundle),'--output',str(OUTPUT/'reproduced')],check=True,capture_output=True,text=True)
                reproduced=json.loads((OUTPUT/'reproduced/report.json').read_text());assert reproduced['geometry_matches']
                import ifcopenshell,ifcopenshell.validate
                f=ifcopenshell.open(OUTPUT/'building.ifc');logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(f,logger);assert not logger.statements
                # A changed model cannot retain a current interpretation.
                doc=http.get(f'/api/projects/{pid}').json();doc['rooms'][0]['height']=3.1
                r=http.put(f'/api/projects/{pid}',json=doc);r.raise_for_status()
                assert not (await call('get_reconstruction_report',dict(project_id=pid)))['report_current']
                return dict(mcp_initialized=True,tools=len(tools),pdf_only_intake=True,retry_without_duplicates=True,
                    actual_source_pixels_read=True,preview_read_only=True,revision_conflict_rejected=True,model_parts=len(preview['parts']),
                    reported_estimates=2,reported_missing=4,review_staleness_verified=True,ifc_schema_issues=0,
                    replay_geometry_matches=True,replay_contains_review=True,user_projects_mutated=False,
                    ai_inference_evaluated=False,note='Synthetic authored fixture tests tool workflow, not autonomous interpretation of unseen buildings.')


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True);package=validate_package()
    with tempfile.TemporaryDirectory(prefix='rebuild-plugin-e2e-') as tmp:
        store.DATA=Path(tmp)/'data';source=Path(tmp)/'synthetic-plan.pdf';create_source(source)
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                if not thread.is_alive():raise RuntimeError('Isolated test API did not start.')
                time.sleep(.05)
            if not server.started:raise RuntimeError('Isolated test API timed out.')
            result={**package,**asyncio.run(exercise(f'http://127.0.0.1:{port}',source))}
        finally:server.should_exit=True;thread.join(timeout=10)
    (OUTPUT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
