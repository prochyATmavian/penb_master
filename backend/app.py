import hashlib
import json
import mimetypes
import shutil
import zipfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4
from typing import Literal
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import ValidationError, Field, model_validator
from . import store, energy, photogrammetry, benchmark, thermal_reconstruction, room_alignment, scan_repair, building_completion, replay, site_context, thermal_zoning, roof_geometry, roomplan as roomplan_tools, evidence as evidence_tools
from .models import Document, Model, Exterior, Room, Settings, demo_document
from .geometry import validate, import_roomplan, align_points
from . import workflow,scan_stairs,weather_selection,location_search,plan_repair
from . import ground,sensitivity,environment,zone_editing
from . import energy_export
from . import scan_assembly,scan_thermal,building_fusion
from . import penb, penb_normative, penb_validation, penb_climate, penb_hourly, penb_czech, penb_compliance
from . import epb_ground, epb_research, epb_building, epb_workbench,penb_ground_basement,penb_ground_allocation
from . import penb_pressure_airflow
from . import penb_lighting
from . import penb_daylight_project,penb_daylight_geometry,penb_daylight_jobs
from . import penb_moisture
from . import penb_monthly_balance, penb_monthly_project
from . import penb_iso52000,penb_pv15316,penb_pv_accounting,penb_pv_storage,penb_pv_export,penb_battery_book
from . import penb_thermal_store15316
from . import penb_stratified_store15316, penb_chp_store_electricity, penb_chp_store_main, penb_chp_store_port, penb_enex
from . import penb_solar_thermal15316, penb_solar_thermal_method1
from . import penb_assessment as working_penb
from . import penb_ground_numerical_domain
from . import penb_ground_unheated_basement
from . import penb_cold_store_floor
from . import penb_bridge_coupling_project
from . import penb_pipeline
from . import penb_questions
from . import penb_extended_methods
from .penb_assessment_models import PreviewRequest as WorkingPenbPreview,RunRequest as WorkingPenbRun
from . import penb_constructions,penb_measures,penb_solar_iso,penb_hydronics,penb_boiler,penb_distribution,penb_reference_values,penb_capacity,penb_document,penb_solar_weather,penb_pipe,penb_dhw_distribution,penb_site_balance,penb_glazing_inclination
from . import document_building,document_openings
from . import photo_evidence
from . import reconstruction_review
from . import drawing_links
from . import drawing_workspace
from . import building_presets
from . import model_review
from . import data_collection
from . import intake_flow
from . import intake_penb
from . import intake_agent
from . import intake_audit,intake_questions,intake_chat,actual_state,intake_annotations
from . import intake_technologies
from . import penb_working_zones
from . import source_data
from . import construction_inputs,construction_check,calculation_review
from . import model_feedback,model_diagnostics
from . import public_geodata, public_sources
from . import gbxml_zones
from . import investigation, local_sources
from .ifc import export_ifc
from .ifc_import import analyze_ifc

POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='building-job')


@asynccontextmanager
async def lifespan(app):
    store.init()
    if not store.list_projects():
        store.save(demo_document(str(uuid4())),actor='system',description='Ukázkový syntetický dům · 70 m²')
    stop=threading.Event()
    collector=threading.Thread(target=local_sources.collector,args=(stop,),daemon=True,name='local-meter-reader')
    collector.start()
    try:
        yield
    finally:
        stop.set();collector.join(timeout=2)
        model_feedback.shutdown()
        intake_agent.shutdown()
        POOL.shutdown(wait=False,cancel_futures=True)


app=FastAPI(title='RE:BUILD · local MVP',version='0.1.0',lifespan=lifespan)
app.include_router(penb_extended_methods.router)
from . import penb_monthly_document_api
app.include_router(penb_monthly_document_api.router)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])


@app.middleware('http')
async def local_only(request,call_next):
    origin=request.headers.get('origin')
    # Module scripts send Origin even for same-origin GETs. Use this local
    # deployment's port, so an isolated test instance can load its own UI;
    # other local ports and non-loopback origins remain blocked.
    port=':'+str(request.url.port) if request.url.port else ''
    allowed_origins={request.url.scheme+'://'+host+port for host in ('127.0.0.1','localhost')}
    if origin and origin not in allowed_origins:
        return JSONResponse({'detail':'Přístup je povolen pouze z lokálního MVP.'},status_code=403)
    if int(request.headers.get('content-length','0'))>500*1024*1024:
        return JSONResponse({'detail':'Požadavek překračuje limit 500 MB.'},status_code=413)
    return await call_next(request)


@app.exception_handler(KeyError)
async def missing(request,exc):
    return JSONResponse({'detail':str(exc)},status_code=404)


@app.exception_handler(penb_monthly_balance.MonthlyRequiresHourly)
async def monthly_requires_hourly(request, exc):
    body = {'detail': str(exc), 'code': exc.code, 'calculation_interval': 'hourly', **exc.fields}
    if (project_id := request.path_params.get('project_id')) is not None:
        body['hourly_preview_path'] = str(request.url_for('penb_pipeline_preview', project_id=project_id).path)
    return JSONResponse(body, status_code=422)


@app.exception_handler(ValueError)
async def invalid(request,exc):
    return JSONResponse({'detail':str(exc)},status_code=409 if 'reviz' in str(exc).lower() else 422)


@app.get('/api/status')
def status():
    return {**energy.status(),'nodeodm':photogrammetry.status(),'mode':'local-no-sunio-database'}


@app.get('/api/weather')
def weather():
    return [{k:v for k,v in w.items() if k!='path'} for w in energy.weather_catalog()]


@app.get('/api/projects')
def projects(summary:bool=False):
    docs=store.list_projects()
    if summary:
        return [dict(id=d['id'],name=d['name'],revision=d['revision'],approved_revision=d.get('approved_revision'),
                     reconstruction={'method':(d.get('reconstruction') or {}).get('method')}) for d in docs]
    return docs


@app.get('/api/benchmarks')
def benchmarks():
    return [benchmark.catalog()]


@app.post('/api/benchmarks/graham-hall')
def create_benchmark():
    return benchmark.create()


@app.post('/api/projects/{project_id}/benchmark/reconstruct')
def reconstruct_benchmark(project_id:str,body:dict):
    doc=store.get(project_id)
    if doc.revision!=body.get('revision'):
        raise ValueError('Konflikt revizí: načtěte aktuální model.')
    if not doc.reconstruction or doc.reconstruction.get('method')!='graham-hall-benchmark':
        raise ValueError('Tento projekt nemá kalibraci benchmarku Graham Hall.')
    if doc.reconstruction.get('energy_model'):
        raise ValueError('Tento test už má odvozený tepelný model. Pro novou fotogrammetrii vytvořte samostatný benchmark.')
    if not benchmark.catalog()['engine_available']:
        raise ValueError('Nainstalujte volitelný pycolmap podle README.')
    if any(j['kind']=='benchmark' and j['status'] in ('queued','running') for j in store.jobs(project_id)):
        raise ValueError('Rekonstrukce tohoto projektu už běží.')
    job=store.new_job(project_id,'benchmark',doc.revision)
    POOL.submit(benchmark.worker,job,doc)
    return job


class ThermalRequest(Model):
    revision: int
    lounge_height_m: float = 5.
    glazing_ratio: float = .25


@app.post('/api/projects/{project_id}/benchmark/thermal-model')
def thermal_model(project_id:str,body:ThermalRequest):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    if not 2<=body.lounge_height_m<=8 or not .05<=body.glazing_ratio<=.5:
        raise ValueError('Testovací výška musí být 2–8 m a prosklení 5–50 %.')
    pending(project_id,'benchmark')
    doc=thermal_reconstruction.build(doc,body.lounge_height_m,body.glazing_ratio)
    return store.save(doc,expected=body.revision,actor='reconstruction',description='Uzavřená obálka fitovaná z bodů · předpokládané měřítko · tepelné zóny')


class Create(Model):
    name: str = 'Nový koncept'
    demo: bool = False


@app.post('/api/projects')
def create(body:Create):
    doc=demo_document(str(uuid4())); doc.name=body.name
    if not body.demo:
        doc.rooms=[]
        doc.settings.weather_mode='nearest'
    return store.save(doc,description='Nový projekt · nahrajte model a podklady' if not body.demo else 'Výslovně zvolená syntetická ukázka')


@app.get('/api/projects/{project_id}')
def project(project_id:str):
    return store.get(project_id)


@app.get('/api/gbxml-zones/schema')
def gbxml_zone_schema():
    return dict(request=gbxml_zones.Request.model_json_schema(),scope='Closed source 3D geometry draft; preserves original rooms/scans and the saved exterior. Does not accept energy assumptions or approve the model.')


@app.post('/api/projects/{project_id}/gbxml-zones/preview')
def preview_gbxml_zones(project_id:str,body:gbxml_zones.Request):
    result=gbxml_zones.preview(store.get(project_id),body)
    return {k:v for k,v in result.items() if not k.startswith('_')}


@app.post('/api/projects/{project_id}/gbxml-zones/apply')
def apply_gbxml_zones(project_id:str,body:gbxml_zones.Request):
    return gbxml_zones.apply(store.get(project_id),body)


@app.get('/api/projects/{project_id}/gbxml-zones/export')
def export_gbxml_zones(project_id:str):
    doc=store.get(project_id)
    if not gbxml_zones.active(doc):raise ValueError('Projekt nemá přenesené gbXML prostory.')
    g=doc.zoning['gbxml_geometry'];name=g['export_file']
    if Path(name).name!=name:raise ValueError('Neplatný soubor exportu.')
    path=store.DATA/'projects'/project_id/'assets'/name
    if hashlib.sha256(path.read_bytes()).hexdigest()!=g['export_sha256']:raise ValueError('Export má jiný otisk.')
    return FileResponse(path,media_type='application/xml',filename='aktualni-tepelne-zony.gbxml')


@app.get('/api/projects/{project_id}/gbxml-zones/export-model')
def export_gbxml_physical_model(project_id:str):
    from . import gbxml_physical
    doc=store.get(project_id)
    xml=gbxml_physical.export(doc)
    return Response(xml,media_type='application/xml',headers={
        'Content-Disposition':f'attachment; filename="building-r{doc.revision}.gbxml"',
        'X-Content-SHA256':hashlib.sha256(xml).hexdigest(),
        'X-Source-Revision':str(doc.revision),
        'Cache-Control':'no-store',
    })


@app.post('/api/intake/roomplan-preview')
async def inspect_roomplan_intake(file:UploadFile=File(...)):
    raw=await file.read(20*1024*1024+1)
    if len(raw)>20*1024*1024:raise ValueError('RoomPlan má limit 20 MB.')
    try:rooms,report=import_roomplan(json.loads(raw),with_report=True)
    except (TypeError,KeyError,json.JSONDecodeError,UnicodeDecodeError) as e:raise ValueError('Neplatný RoomPlan: '+str(e)[:300])
    return dict(source_rooms=len(rooms),stories=sorted({r.story for r in rooms if r.story is not None}),issues=report.get('issues',[]),read_only=True)


@app.post('/api/intake/facts-preview')
def inspect_intake_facts(body:workflow.BuildingFacts):
    return body.model_dump(mode='json')


@app.get('/api/projects/{project_id}/workflow')
def reconstruction_workflow(project_id:str):
    return workflow.plan(store.get(project_id))


@app.post('/api/projects/{project_id}/description')
def record_description(project_id:str,body:workflow.DescriptionRequest):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    doc=workflow.describe(doc,body)
    return store.save(doc,expected=body.revision,actor='conversation',description='Slovní popis od uživatele · výslovné parametry a označené odhady · automatické počasí')


@app.get('/api/projects/{project_id}/weather-selection')
def project_weather(project_id:str):
    doc=store.get(project_id)
    return dict(project_id=doc.id,revision=doc.revision,**weather_selection.preview(doc))


class WeatherSelectionRequest(Model):
    revision: int
    mode: Literal['nearest','manual'] = 'nearest'
    weather: str | None = None


@app.post('/api/projects/{project_id}/weather-selection')
def select_weather(project_id:str,body:WeatherSelectionRequest):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    doc.settings.weather_mode=body.mode
    if body.weather:doc.settings.weather=body.weather
    weather_selection.resolve(doc)
    return store.save(doc,expected=body.revision,actor='weather',description='Meteorologická stanice podle lokality' if body.mode=='nearest' else 'Výslovný ruční výběr počasí')


@app.get('/api/locations/search')
def search_location(query:str):
    return location_search.search(query)

@app.get('/api/locations/ortho')
def location_ortho(latitude:float=Query(ge=48,le=52),longitude:float=Query(ge=12,le=19),
                   radius:int=Query(ge=80,le=400000)):
    return Response(site_context.location_ortho(latitude,longitude,radius),media_type='image/jpeg',
        headers={'Cache-Control':'public, max-age=3600','X-Content-Type-Options':'nosniff'})


@app.post('/api/projects/{project_id}/intake')
def record_intake(project_id:str,body:workflow.IntakeRequest):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    old=doc.intake;doc=workflow.record(doc,body)
    if old==doc.intake:return doc
    return store.save(doc,expected=body.revision,actor='intake',description='Vstupní balíček · fakta od uživatele a zdrojové hashe · bez schválení geometrie')


@app.put('/api/projects/{project_id}')
def edit(project_id:str,doc:Document):
    current=store.get(project_id)
    if doc.id!=project_id:
        raise ValueError('ID projektu neodpovídá cestě.')
    doc.evidence=current.evidence
    doc.penb=current.penb  # Regulatory records use their own validated, revision-guarded endpoints.
    if doc.exterior and doc.exterior.asset_id not in {e['id'] for e in current.evidence if e['kind']=='mesh'}:
        raise ValueError('Exteriérový podklad neexistuje.')
    return store.save(doc,expected=doc.revision,actor='api',description='Úprava geometrie, parametrů nebo opatření')


@app.get('/api/projects/{project_id}/validation')
def validation(project_id:str):
    return validate(store.get(project_id))


@app.get('/api/projects/{project_id}/room-alignment')
def diagnose_rooms(project_id:str):
    return room_alignment.diagnose(store.get(project_id))


@app.get('/api/projects/{project_id}/scan-repair')
def scan_repair_report(project_id:str):
    return scan_repair.analyse(store.get(project_id))


@app.get('/api/projects/{project_id}/scan-stairs')
def scan_stairs_report(project_id:str):
    return scan_stairs.analyse(store.get(project_id))


@app.get('/api/projects/{project_id}/scan-stairs/schema')
def get_scan_stair_schema(project_id:str):
    return scan_stairs.schema(store.get(project_id))


@app.post('/api/projects/{project_id}/scan-stairs/preview')
def preview_scan_stairs(project_id:str,body:scan_stairs.Request):
    return scan_stairs.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/scan-stairs/apply')
def apply_scan_stairs(project_id:str,body:scan_stairs.Request):
    result=scan_stairs.preview(completion_revision(project_id,body.revision),body)
    if body.preview_sha256!=result['preview_sha256']:raise ValueError('Náhled schodišť se změnil; zkontrolujte nový návrh.')
    return store.save(Document.model_validate(result['preview_document']),expected=body.revision,actor='scan-stairs',description='Schodiště ze sestavy scanů; původ, odhady a neověřené stropní otvory zachované')


class PhotoObservation(Model):
    asset_id: str
    observation: str = Field(min_length=10,max_length=2000)
    related_room_ids: list[str] = Field(default_factory=list,max_length=20)


class PhotoReview(Model):
    revision: int
    observations: list[PhotoObservation] = Field(min_length=1,max_length=50)


@app.post('/api/projects/{project_id}/scan-repair/photo-review')
def save_photo_review(project_id:str,body:PhotoReview):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    photos={e['id']:e for e in doc.evidence if e['kind']=='photo' and not e.get('generated')};rooms={r.id for r in doc.rooms}
    observations=[]
    for item in body.observations:
        if item.asset_id not in photos or not set(item.related_room_ids)<=rooms:raise ValueError('Pozorování musí odkazovat na nahranou fotografii a existující prostory.')
        observations.append(dict(**item.model_dump(),source_sha256=photos[item.asset_id]['sha256'],role='visual-check-only; no metric measurement inferred',created=store.now()))
    doc.reconstruction=doc.reconstruction or {}
    doc.reconstruction.setdefault('photo_observations',[]).extend(observations)
    return store.save(doc,expected=body.revision,actor='photo-review',description='Pozorování skutečných fotografií pro kontrolu geometrie · bez metrických odhadů')


class ScanRepairRequest(Model):
    revision: int
    reference_room_id: str
    same_outline: bool = False


def compute_scan_repair(project_id,body):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    return scan_repair.preview(doc,body.reference_room_id,body.same_outline)


@app.post('/api/projects/{project_id}/scan-repair/preview')
def preview_scan_repair(project_id:str,body:ScanRepairRequest):
    return compute_scan_repair(project_id,body)


@app.post('/api/projects/{project_id}/scan-repair/apply')
def apply_scan_repair(project_id:str,body:ScanRepairRequest):
    report=compute_scan_repair(project_id,body);doc=Document.model_validate(report['preview_document'])
    if len(doc.evidence)>=200:raise ValueError('Projekt dosáhl limitu 200 podkladů.')
    asset_id=str(uuid4());directory=store.DATA/'evidence'/project_id/asset_id;directory.mkdir(parents=True)
    path=directory/'roomplan-registered.obj';scan_repair.write_working_reference(doc,path)
    doc.evidence.append(dict(id=asset_id,filename=path.name,kind='mesh',generated=True,source='RoomPlan registered measured surfaces',source_ids=doc.reconstruction['source_ids'],
                             sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size,created=store.now()))
    doc.reconstruction['registered_asset_id']=asset_id
    doc.exterior=Exterior(asset_id=asset_id,up_axis='Z')
    return store.save(doc,expected=body.revision,actor='scan-repair',description='Pracovní zarovnání pater podle společného obrysu · pevné měřítko · vnitřní příčky zachované')


class RoomAlignmentRequest(Model):
    revision: int
    moving_room_ids: list[str]
    reference_room_ids: list[str]
    source_points: list[tuple[float,float,float]]
    target_points: list[tuple[float,float,float]]
    allow_vertical_shift: bool = False
    max_rmse_m: float = .05


def room_alignment_preview(project_id,body):
    doc=store.get(project_id)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    return room_alignment.preview(doc,**body.model_dump(exclude={'revision'}))


@app.post('/api/projects/{project_id}/room-alignment/preview')
def preview_room_alignment(project_id:str,body:RoomAlignmentRequest):
    return room_alignment_preview(project_id,body)


@app.post('/api/projects/{project_id}/room-alignment/apply')
def apply_room_alignment(project_id:str,body:RoomAlignmentRequest):
    report=room_alignment_preview(project_id,body)
    doc=Document.model_validate(report['preview_document'])
    return store.save(doc,expected=body.revision,actor='registration',description=f'Zarovnání místností podle společných bodů · RMSE {report["fit"]["rmse_m"]*1000:.1f} mm · návrh')


class Approval(Model):
    revision: int
    accept_assumptions: bool
    calculation_review_sha256: str | None = None


@app.post('/api/projects/{project_id}/approve')
def approve(project_id:str,body:Approval):
    doc=store.get(project_id); report=validate(doc)
    source_data.require_ready(doc)
    if (doc.reconstruction or {}).get('energy_model',{}).get('test_only'):
        raise ValueError('Model s odhadnutým měřítkem slouží pro technický test. Není potvrzenou budovou; použijte testovací simulaci.')
    if not report['valid']:
        raise ValueError('Model obsahuje geometrické chyby. Nejprve je opravte.')
    weather_selection.resolve(doc)
    if not body.accept_assumptions:
        raise ValueError('Potvrďte geometrii a zobrazené pracovní předpoklady.')
    return store.approve(project_id,body.revision)


@app.get('/api/projects/{project_id}/history')
def history(project_id:str):
    store.get(project_id)
    return store.history(project_id)


class Restore(Model):
    revision: int
    expected_revision: int


@app.post('/api/projects/{project_id}/restore')
def restore(project_id:str,body:Restore):
    current=store.get(project_id); doc=store.old_revision(project_id,body.revision)
    doc.evidence=current.evidence
    return store.save(doc,expected=body.expected_revision,description=f'Obnovení geometrie a parametrů revize {body.revision}')


async def save_upload(project_id,file,kind,limit=25*1024*1024):
    filename=Path(file.filename or 'input').name
    if filename in ('','.','..') or len(filename)>150:
        raise ValueError('Název souboru je neplatný nebo příliš dlouhý.')
    evidence_id=str(uuid4()); directory=store.DATA/'evidence'/project_id/evidence_id; directory.mkdir(parents=True)
    path=directory/filename; size=0; digest=hashlib.sha256()
    try:
        with path.open('wb') as output:
            while chunk:=await file.read(1024*1024):
                size+=len(chunk)
                if size>limit:
                    raise ValueError(f'Soubor {filename} překračuje povolenou velikost.')
                digest.update(chunk); output.write(chunk)
        if not size:
            raise ValueError('Prázdný soubor nelze importovat.')
    except Exception:
        shutil.rmtree(directory); raise
    return dict(id=evidence_id,filename=filename,kind=kind,sha256=digest.hexdigest(),bytes=size,created=store.now()),path


@app.post('/api/projects/{project_id}/roomplan')
async def roomplan(project_id:str,file:UploadFile=File(...)):
    current=store.get(project_id)
    if len(current.evidence)>198:raise ValueError('Pro originál a měřený náhled musí zbývat alespoň dvě místa v limitu 200 podkladů.')
    evidence,path=await save_upload(project_id,file,'roomplan',20*1024*1024)
    try:
        raw=json.loads(path.read_text()); rooms,report=import_roomplan(raw,with_report=True)
    except (KeyError,TypeError,json.JSONDecodeError,UnicodeDecodeError,ValidationError) as exc:
        raise ValueError('Neplatný RoomPlan JSON: '+str(exc)[:600])
    current.rooms=rooms;current.thermal_zones=None;current.zoning=None;current.thermal_roof=None;current.evidence.append(evidence)
    for room in rooms:
        room.source_ids=[evidence['id']]
    stories=sorted({r.story for r in rooms if r.story is not None})
    warnings=['Fotografie a dokumentace slouží k ověření a doplnění naskenovaného modelu.']
    if len(stories)>1:
        warnings.append(f'Import zachoval {len(rooms)} podlahových polygonů na {len(stories)} úrovních. Výpočet vyžaduje ověřené výšky a návaznosti; půdorysné zarovnání samo je neopravuje.')
    if report['interior_features']:
        warnings.append(f'{len(report["interior_features"])} vnitřních otvorů je zachováno u naměřených příček. Výchozí model agreguje každou podlahu do jedné zóny; v Tepelných zónách lze navrhnout rozdělení podle uzavřených příček.')
    # A real measured surface preview also retains interior partitions.
    mesh_id=str(uuid4());directory=store.DATA/'evidence'/project_id/mesh_id;directory.mkdir(parents=True)
    model_path=directory/'roomplan-measured.obj';roomplan_tools.write_reference(raw,model_path)
    current.evidence.append(dict(id=mesh_id,filename=model_path.name,kind='mesh',generated=True,source='RoomPlan measured surfaces',
                                 source_ids=[evidence['id']],sha256=hashlib.sha256(model_path.read_bytes()).hexdigest(),bytes=model_path.stat().st_size,created=store.now()))
    if current.exterior is None:current.exterior=Exterior(asset_id=mesh_id,up_axis='Z')
    current.reconstruction={'method':'roomplan','source_ids':[evidence['id']],'stories':stories,'warnings':warnings,'roomplan_report':report,'measured_asset_id':mesh_id}
    return store.save(current,expected=current.revision,description=f'Import RoomPlan · {evidence["filename"]}')


@app.post('/api/projects/{project_id}/assets')
async def assets(project_id:str,files:list[UploadFile]=File(...),role:Literal['photo','document','floorplan','actual-photo']=Form('photo')):
    current=store.get(project_id)
    if len(files)>100 or len(current.evidence)+len(files)>200:
        raise ValueError('MVP podporuje nejvýše 100 souborů na import a 200 v projektu.')
    allowed=evidence_tools.IMAGE_SUFFIXES|evidence_tools.DOCUMENT_SUFFIXES|{'.glb','.obj','.ply','.ifc'}
    if role=='actual-photo':
        if not ((current.building or {}).get('parts') or current.rooms):
            raise ValueError('Nejprve vytvořte 3D model budovy.')
        if any(Path(f.filename or '').suffix.lower() not in evidence_tools.IMAGE_SUFFIXES for f in files):
            raise ValueError('V kroku Reálný stav lze nahrát pouze fotografie skutečné budovy.')
    if any(Path(f.filename or '').suffix.lower() not in allowed for f in files):
        raise ValueError('Podporované podklady: IFC, PDF, DOCX, TXT, MD, JPG, PNG, WebP, HEIC, HEIF, GLB, OBJ a PLY. RoomPlan JSON nahrajte přes import modelu.')
    for file in files:
        suffix=Path(file.filename or '').suffix.lower()
        kind=('photo' if role=='actual-photo' else role) if suffix in evidence_tools.IMAGE_SUFFIXES else 'mesh' if suffix in ('.glb','.obj','.ply') else 'ifc' if suffix=='.ifc' else 'document'
        evidence,path=await save_upload(project_id,file,kind,150*1024*1024 if kind in ('mesh','ifc') else 40*1024*1024)
        if role=='actual-photo':evidence['actual_state_photo']=True
        if suffix in evidence_tools.IMAGE_SUFFIXES|evidence_tools.DOCUMENT_SUFFIXES:
            try:
                inspection=await run_in_threadpool(evidence_tools.describe,path)
                if kind=='photo' and suffix in evidence_tools.HEIF_SUFFIXES:
                    evidence['processing_image']=await run_in_threadpool(evidence_tools.processing_metadata,path,evidence['sha256'])
                (path.parent/'inspection.json').write_text(json.dumps(inspection,ensure_ascii=False))
                evidence.update(pages=inspection['pages'],preview=suffix in evidence_tools.IMAGE_SUFFIXES or suffix=='.pdf')
            except Exception as exc:
                shutil.rmtree(path.parent)
                raise ValueError(f'Podklad {path.name} nelze přečíst: {str(exc)[:300]}')
        if suffix=='.glb':
            import struct
            with path.open('rb') as stream:
                header=stream.read(20)
                if len(header)!=20 or header[:4]!=b'glTF':
                    raise ValueError('Neplatný GLB soubor.')
                size=struct.unpack('<I',header[12:16])[0]
                if size>10*1024*1024:
                    raise ValueError('GLB metadata jsou příliš velká.')
                meta=json.loads(stream.read(size))
                if any('uri' in entry and not str(entry['uri']).startswith('data:') for key in ('images','buffers') for entry in meta.get(key,[])):
                    raise ValueError('GLB musí být soběstačný, bez externích URL.')
        current.evidence.append(evidence)
        if kind=='mesh':
            current.exterior=Exterior(asset_id=evidence['id'],up_axis='Y' if suffix=='.glb' else 'Z')
    return store.save(current,expected=current.revision,description=f'Nahrání {len(files)} podkladů budovy')


@app.get('/api/projects/{project_id}/scan-assembly')
def get_scan_assembly(project_id:str):
    return scan_assembly.state(store.get(project_id))


@app.get('/api/projects/{project_id}/scan-thermal/schema')
def get_scan_thermal_schema(project_id:str):
    return scan_thermal.schema(store.get(project_id))


@app.get('/api/projects/{project_id}/building-fusion')
def get_building_fusion(project_id:str):
    return building_fusion.overview(store.get(project_id))


@app.get('/api/projects/{project_id}/building-fusion/schema')
def get_building_fusion_schema(project_id:str):
    return building_fusion.schema(store.get(project_id))


@app.post('/api/projects/{project_id}/building-fusion/preview')
def preview_building_fusion(project_id:str,body:building_fusion.Request):
    return building_fusion.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/building-fusion/apply')
def apply_building_fusion(project_id:str,body:building_fusion.Request):
    result=building_fusion.preview(completion_revision(project_id,body.revision),body)
    if body.preview_sha256!=result['preview_sha256']:raise ValueError('Návrh sjednocení se změnil; zkontrolujte nový náhled.')
    return store.save(Document.model_validate(result['preview_document']),expected=body.revision,actor='building-fusion',description='Sjednocená obálka podle fotografií a metrického receptu; společné výplně, interiér a registrace okolí zachované')


@app.post('/api/projects/{project_id}/scan-thermal/preview')
def preview_scan_thermal_model(project_id:str,body:scan_thermal.Request):
    return scan_thermal.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/scan-thermal/apply')
def apply_scan_thermal_model(project_id:str,body:scan_thermal.Request):
    result=scan_thermal.preview(completion_revision(project_id,body.revision),body)
    if body.preview_sha256!=result['preview_sha256']:raise ValueError('Náhled zón a společných otvorů se změnil; zkontrolujte nový náhled.')
    doc=Document.model_validate(result['preview_document'])
    return store.save(doc,expected=body.revision,actor='scan-thermal',description=f'Sjednocený model ze scanů · {len(doc.thermal_zones)} pracovních zón · společné tepelné a stavební otvory, odhady zachované')


@app.get('/api/projects/{project_id}/scan-assembly/candidates/{asset_id}')
def fit_scan_to_exterior(project_id:str,asset_id:str,reference_room_ids:list[str]|None=Query(default=None)):
    return scan_assembly.candidates(store.get(project_id),asset_id,reference_room_ids)


@app.post('/api/projects/{project_id}/scan-assembly/layout-candidates')
def fit_scan_layout(project_id:str,body:scan_assembly.LayoutRequest):
    return scan_assembly.layout_candidates(completion_revision(project_id,body.revision),body)


@app.get('/api/projects/{project_id}/scan-assembly/openings')
def get_scan_openings(project_id:str):
    return scan_assembly.opening_inventory(store.get(project_id))


@app.post('/api/projects/{project_id}/scan-assembly/opening-fit')
def fit_scan_openings(project_id:str,body:scan_assembly.OpeningFitRequest):
    return scan_assembly.fit_openings(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/scan-assembly/preview')
def preview_scan_assembly(project_id:str,body:scan_assembly.Request):
    doc=completion_revision(project_id,body.revision);result=scan_assembly.preview(doc,body)
    paths=[scan_assembly.source(doc,p.asset_id)[1] for p in body.placements]
    data=scan_assembly.combine(paths,[s['placement'] for s in result['sources']])
    root=store.DATA/'scan-assemblies'/doc.id/result['preview_sha256'];root.mkdir(parents=True,exist_ok=True)
    (root/'combined.glb').write_bytes(data);(root/'manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    result['preview_url']=f'/api/projects/{doc.id}/scan-assembly/previews/{result["preview_sha256"]}/combined.glb'
    return result


@app.get('/api/projects/{project_id}/scan-assembly/previews/{signature}/combined.glb')
def scan_assembly_preview_file(project_id:str,signature:str):
    import re
    store.get(project_id)
    if not re.fullmatch('[a-f0-9]{64}',signature):raise ValueError('Neplatný náhled.')
    return FileResponse(store.DATA/'scan-assemblies'/project_id/signature/'combined.glb',media_type='model/gltf-binary')


@app.post('/api/projects/{project_id}/scan-assembly/apply')
def apply_scan_assembly(project_id:str,body:scan_assembly.Request):
    doc=completion_revision(project_id,body.revision);result=preview_scan_assembly(project_id,body)
    if result['preview_sha256']!=body.preview_sha256:raise ValueError('Náhled se změnil. Zopakujte kontrolu sestavy.')
    if not result['all_registered']:raise ValueError('Nezařazené scany lze prohlížet, ale před uložením fyzické sestavy potřebují doloženou polohu nebo označený odhad.')
    if not result['opening_constraints_passed']:raise ValueError('Párované otvory nenavazují v uvedené toleranci. Zkontrolujte náhled a původ korespondencí.')
    if len(doc.evidence)>=200:raise ValueError('Projekt dosáhl limitu podkladů.')
    source=store.DATA/'scan-assemblies'/doc.id/result['preview_sha256'];asset_id=str(uuid4());directory=store.DATA/'evidence'/doc.id/asset_id;directory.mkdir(parents=True)
    path=directory/'combined-scans.glb';shutil.copyfile(source/'combined.glb',path)
    record=dict(id=asset_id,filename=path.name,kind='mesh',generated=True,source='RE:BUILD scan assembly',source_ids=[p.asset_id for p in body.placements],sha256=hashlib.sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size,created=store.now())
    doc.evidence.append(record);doc.scan_assembly={**result,'asset_id':asset_id,'recipe':body.model_dump(mode='json')};doc.exterior=Exterior(asset_id=asset_id,up_axis='Y');doc.approved_revision=None
    shutil.copyfile(source/'manifest.json',directory/'scan-assembly.json')
    return store.save(doc,expected=body.revision,actor='scan-assembly',description='Sestava GLB scanů · původní zdroje, měřítko a analytický model zachovány; polohy s původem a nejistotou')


@app.get('/api/projects/{project_id}/assets/{asset_id}')
def asset(project_id:str,asset_id:str):
    doc=store.get(project_id); record=next((e for e in doc.evidence if e['id']==asset_id),None)
    if not record:
        raise KeyError('Podklad neexistuje.')
    return FileResponse(store.DATA/'evidence'/project_id/asset_id/record['filename'],filename=record['filename'])


def evidence_path(project_id,asset_id):
    doc=store.get(project_id);record=next((e for e in doc.evidence if e['id']==asset_id),None)
    if not record: raise KeyError('Podklad neexistuje.')
    return record,store.DATA/'evidence'/project_id/asset_id/record['filename']


@app.get('/api/projects/{project_id}/assets/{asset_id}/inspection')
def inspect_evidence(project_id:str,asset_id:str,page:int=1):
    record,path=evidence_path(project_id,asset_id);cache=path.parent/'inspection.json'
    info=json.loads(cache.read_text()) if cache.exists() else evidence_tools.describe(path)
    if page<1: raise ValueError('Strana dokumentu neexistuje.')
    if info.get('page_texts'):
        if not 1<=page<=info['pages']: raise ValueError('Strana dokumentu neexistuje.')
        info={**info,'text':info['page_texts'][page-1]['text']};info.pop('page_texts')
    text=evidence_tools.full_text(path,page)
    if 'text' in info:info['text']=info['text'][:12000]
    return {'record':record,'page':page,**info,'text_total_characters':len(text),
            'text_truncated':len(text)>len(info.get('text','')),
            'full_text_endpoint':f'/api/projects/{project_id}/assets/{asset_id}/text-chunk?page={page}',
            'image_reading':dict(max_dimension=3000,region_coordinates='Normalized upright full page before optional clockwise rotation.',
                suggested_regions=evidence_tools.DETAIL_REGIONS,
                instruction='For small or unreadable labels use read_evidence with region and max_dimension=3000. This renders original source detail, not an enlarged overview. Rotate upside-down text with rotation=180.')}


@app.get('/api/projects/{project_id}/assets/{asset_id}/text-chunk')
def read_evidence_text(project_id:str,asset_id:str,page:int=1,offset:int=Query(default=0,ge=0),limit:int=Query(default=10000,ge=1,le=12000)):
    record,path=evidence_path(project_id,asset_id)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:raise ValueError('Originál neodpovídá uloženému otisku.')
    text=evidence_tools.full_text(path,page)
    if offset>len(text):raise ValueError('Začátek úseku přesahuje délku textu.')
    end=min(offset+limit,len(text))
    return dict(asset_id=asset_id,page=page,sha256=record['sha256'],offset=offset,end=end,total_characters=len(text),
                next_offset=end if end<len(text) else None,text=text[offset:end])


@app.get('/api/projects/{project_id}/assets/{asset_id}/preview')
def preview_evidence(project_id:str,asset_id:str,page:int=1,
                     max_dimension:int=Query(default=1800,ge=256,le=6000),
                     region:list[float]|None=Query(default=None),rotation:int=0):
    record,path=evidence_path(project_id,asset_id)
    try: image=evidence_tools.preview(path,page,max_dimension=max_dimension,region=region,rotation=rotation)
    except (OSError,RuntimeError) as exc: raise ValueError('Náhled nelze vytvořit: '+str(exc)[:200])
    return Response(image,media_type='image/jpeg',headers={'Cache-Control':'private, max-age=3600','X-Content-Type-Options':'nosniff'})


class IfcRequest(Model):
    asset_id: str
    revision: int


def ifc_worker(job,source):
    job.update(status='running',progress='Načítání modelu IFC');store.put_job(job)
    try:
        pid=job['project_id'];record,path=evidence_path(pid,source)
        generated_id=str(uuid4());directory=store.DATA/'evidence'/pid/generated_id;preview=directory/'ifc-reference.glb'
        def progress(message):
            job['progress']=message;store.put_job(job)
        report=analyze_ifc(path,preview,source,progress)
        result_record={'id':generated_id,'filename':preview.name,'kind':'mesh','source_asset_id':source,'sha256':hashlib.sha256(preview.read_bytes()).hexdigest(),
                       'bytes':preview.stat().st_size,'created':store.now(),'generated':True}
        current=store.get(pid)
        if len(current.evidence)>=200:
            raise ValueError('Projekt dosáhl limitu 200 podkladů.')
        if current.revision!=job['revision']:
            raise ValueError('Během čtení IFC se změnila revize projektu. Spusťte načtení znovu nad aktuální revizí.')
        current.evidence.append(result_record)
        current.exterior=Exterior(asset_id=generated_id,up_axis='Z',source='ifc',source_asset_id=source)
        current.reconstruction={'method':'ifc-preview','source_ids':[source],'job_id':job['id'],'warnings':report['warnings']}
        saved=store.save(current,expected=current.revision,description=f'3D náhled skutečného IFC · {record["filename"]}')
        job.update(status='complete',progress='IFC načteno · vyberte podlaží pro energetický model',result={**report,'preview_asset_id':generated_id,'revision':saved.revision})
    except Exception as exc:
        job.update(status='failed',progress='Import IFC se nezdařil',error=str(exc))
    store.put_job(job)


@app.post('/api/projects/{project_id}/ifc/analyze')
def analyze_ifc_job(project_id:str,body:IfcRequest):
    doc=store.get(project_id);record,path=evidence_path(project_id,body.asset_id)
    if record['kind']!='ifc': raise ValueError('Vyberte nahraný IFC model.')
    if doc.revision!=body.revision: raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    pending(project_id,'ifc-import');job=store.new_job(project_id,'ifc-import',doc.revision)
    job['source_asset_id']=body.asset_id;store.put_job(job);POOL.submit(ifc_worker,job,body.asset_id)
    return job


class IfcApply(Model):
    job_id: str
    storey_id: str
    revision: int


@app.post('/api/projects/{project_id}/ifc/apply')
def apply_ifc(project_id:str,body:IfcApply):
    doc=store.get(project_id);job=store.get_job(body.job_id)
    if job['project_id']!=project_id or job['kind']!='ifc-import' or job['status']!='complete':
        raise ValueError('Vyberte dokončené načtení IFC v tomto projektu.')
    result=job['result'];level=next((l for l in result['storeys'] if l['id']==body.storey_id),None)
    if not level or not 1<=len(level['rooms'])<=20: raise ValueError('Podlaží nemá 1–20 podporovaných prostorů.')
    if level['rejected']: raise ValueError('Některé prostory podlaží nelze převést. Použijte RoomPlan nebo opravte IFC; neúplné podlaží nelze automaticky převzít.')
    doc.rooms=[Room.model_validate(r) for r in level['rooms']]
    doc.thermal_zones=None;doc.zoning=None;doc.thermal_roof=None
    doc.exterior=Exterior(asset_id=result['preview_asset_id'],up_axis='Z',source='ifc',source_asset_id=result['source_asset_id'])
    doc.reconstruction={'method':'ifc','job_id':job['id'],'source_ids':[result['source_asset_id']],'storey_id':level['id'],'storey_name':level['name'],
                        'origin_offset_m':result['origin_offset_m'],'warnings':result['warnings']+level['warnings']+['Energetický model zahrnuje pouze vybrané podlaží. IFC náhled může zobrazovat celou budovu.']}
    return store.save(doc,expected=body.revision,description=f'Energetické zóny z IFC · {level["name"]}')


class EvidenceDraft(Model):
    revision: int
    rooms: list[Room]
    source_ids: list[str]
    observations: list[str]
    settings: dict = {}


@app.post('/api/projects/{project_id}/draft-from-evidence')
def evidence_draft(project_id:str,body:EvidenceDraft):
    doc=store.get(project_id)
    if not body.source_ids or not set(body.source_ids)<={e['id'] for e in doc.evidence}:
        raise ValueError('Návrh musí odkazovat na existující podklady tohoto projektu.')
    if not 1<=len(body.rooms)<=20: raise ValueError('Návrh musí mít 1–20 místností.')
    for room in body.rooms:
        if not room.source_ids or not set(room.source_ids)<=set(body.source_ids):
            raise ValueError('Každá místnost musí uvést podklady, ze kterých vychází.')
        room.origin='documents'
    doc.rooms=body.rooms;doc.thermal_zones=None;doc.zoning=None;doc.thermal_roof=None;doc.settings=Settings.model_validate({**doc.settings.model_dump(),**body.settings})
    doc.reconstruction={'method':'agent-evidence-draft','source_ids':body.source_ids,'warnings':body.observations+['Návrh z podkladů vyžaduje vizuální kontrolu a potvrzení rozměrů.']}
    return store.save(doc,expected=body.revision,actor='agent',description='Návrh modelu z doložených dokumentů a fotografií · čeká na kontrolu')


class Alignment(Model):
    revision: int
    source: list[tuple[float,float,float]]
    target: list[tuple[float,float,float]]


@app.post('/api/projects/{project_id}/align')
def align(project_id:str,body:Alignment):
    doc=store.get(project_id)
    if not doc.exterior:
        raise ValueError('Nejprve nahrajte 3D podklad exteriéru.')
    values=align_points(body.source,body.target)
    doc.exterior=doc.exterior.model_copy(update=values)
    return store.save(doc,expected=body.revision,description=f'Zarovnání exteriéru · RMSE {values["alignment_rmse"]:.3f} m')


def pending(project_id,kind):
    if any(j['kind']==kind and j['status'] in ('queued','running') for j in store.jobs(project_id)):
        raise ValueError('Stejná úloha v tomto projektu již běží.')


def enqueue_sensitivity(doc,source_job_id=None):
    sig=sensitivity.signature(doc)
    existing=next((j for j in store.jobs(doc.id) if j['kind']=='sensitivity' and j.get('input_signature')==sig and j['status'] in ('queued','running','complete')),None)
    if existing:return existing
    job=store.new_job(doc.id,'sensitivity',doc.revision)
    job.update(input_signature=sig,test_mode=True,source_job_id=source_job_id)
    store.put_job(job);POOL.submit(sensitivity.execute,job,doc,source_job_id)
    return job


def compare_with_sensitivity(job,doc):
    energy.compare(job,doc)
    completed=store.get_job(job['id'])
    if completed['status']=='complete' and doc.settings.sensitivity_auto:
        try:
            analysis=enqueue_sensitivity(doc,job['id'])
            completed['sensitivity_job_id']=analysis['id'];store.put_job(completed)
        except Exception as exc:
            completed['sensitivity_error']=str(exc);store.put_job(completed)


class SensitivityConfiguration(Model):
    revision:int
    parameters:list[sensitivity.Parameter]=Field(default_factory=list,max_length=11)
    include_variants:bool|None=None
    auto:bool|None=None


class SensitivityRun(Model):
    revision:int
    source_job_id:str|None=None
    acknowledge_test_assumptions:bool=False


@app.get('/api/projects/{project_id}/sensitivity')
def sensitivity_state(project_id:str):
    return sensitivity.state(store.get(project_id))


@app.post('/api/projects/{project_id}/sensitivity/configure')
def configure_sensitivity(project_id:str,body:SensitivityConfiguration):
    doc=store.get(project_id)
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    merged={p['key']:p for p in (doc.sensitivity or {}).get('parameters',[])}
    if len({p.key for p in body.parameters})!=len(body.parameters):raise ValueError('Duplicitní parametr citlivosti.')
    merged.update({p.key:p.model_dump() for p in body.parameters})
    draft=sensitivity.configure(doc,list(merged.values()),body.include_variants)
    if body.auto is not None:draft.settings.sensitivity_auto=body.auto
    return store.save(draft,expected=body.revision,actor='sensitivity',description='Rozmezí nejistých údajů a jejich dostupnost · fyzikální model nezměněn')


@app.post('/api/projects/{project_id}/sensitivity/run')
def run_sensitivity(project_id:str,body:SensitivityRun):
    doc=store.get(project_id)
    source_data.require_ready(doc)
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    if not body.acknowledge_test_assumptions:raise ValueError('Potvrďte spuštění testu s označenými pracovními intervaly.')
    if not validate(doc)['valid']:raise ValueError('Nejprve opravte tepelnou geometrii.')
    source=store.get_job(body.source_job_id) if body.source_job_id else next((j for j in store.jobs(project_id) if j['kind']=='simulation' and j['status']=='complete'),None)
    if not source or source['project_id']!=project_id or source['kind']!='simulation' or source['status']!='complete':raise ValueError('Nejprve dokončete referenční simulaci tohoto domu.')
    return enqueue_sensitivity(doc,source['id'])


@app.get('/api/projects/{project_id}/sensitivity/package')
def sensitivity_package(project_id:str,job_id:str):
    return FileResponse(sensitivity.package(project_id,job_id),filename='rebuild-sensitivity-'+job_id+'.zip',media_type='application/zip')


@app.post('/api/projects/{project_id}/simulate')
def simulate(project_id:str,body:Approval):
    doc=store.get(project_id)
    source_data.require_ready(doc)
    if body.revision!=doc.revision or doc.approved_revision!=doc.revision or not body.accept_assumptions:
        raise ValueError('Nejprve schvalte aktuální revizi geometrie a předpokladů.')
    if not validate(doc)['valid']:
        raise ValueError('Model neprošel geometrickou kontrolou.')
    reviewed=calculation_review.require_ready(doc,body.calculation_review_sha256)
    weather_selection.resolve(doc); pending(project_id,'ground-model'); pending(project_id,'simulation')
    job=store.new_job(project_id,'simulation',doc.revision)
    calculation_review.save_snapshot(job,reviewed)
    POOL.submit(compare_with_sensitivity,job,doc)
    return job


class TestSimulation(Model):
    revision: int
    acknowledge_test_assumptions: bool
    calculation_review_sha256: str | None = None


@app.get('/api/projects/{project_id}/calculation-review')
def get_calculation_review(project_id:str):
    return calculation_review.report(store.get(project_id))


@app.get('/api/jobs/{job_id}/calculation-review')
def get_job_calculation_review(job_id:str):
    store.get_job(job_id)
    path=store.DATA/'runs'/job_id/'calculation-review.json'
    if not path.is_file():raise HTTPException(404,'Tento historický běh nemá uložený předvýpočetní přehled.')
    return FileResponse(path,media_type='application/json',filename='calculation-review.json')


class GroundPreparation(Model):
    revision: int
    reference_job_id: str | None = None
    baseline_only: bool = False


@app.get('/api/projects/{project_id}/ground-model')
def ground_model(project_id:str):
    doc=store.get(project_id)
    climate=weather_selection.preview(doc)
    return dict(revision=doc.revision,mode=doc.settings.ground_mode,model=ground.summary(doc),
                weather=ground.weather_data(weather_selection.resolve(doc)) if climate['station'] else None,
                needs_location=climate['needs_location'],limitations=environment.runtime(doc)['ground'])


@app.get('/api/projects/{project_id}/environment')
def get_environment(project_id:str):
    return {**environment.state(store.get(project_id)), 'schema':environment.Request.model_json_schema()}


@app.post('/api/projects/{project_id}/environment')
def record_environment(project_id:str,body:environment.Request):
    doc=completion_revision(project_id,body.revision)
    return store.save(environment.record(doc,body),expected=body.revision,actor='codex',description='Povinné vnější podmínky · zdroje, pracovní rozsahy a chybějící informace')


@app.get('/api/projects/{project_id}/environment/export')
def export_environment(project_id:str):
    return JSONResponse(environment.state(store.get(project_id)),headers={'Content-Disposition':'attachment; filename="environment-assessment.json"'})


@app.post('/api/projects/{project_id}/ground-model/prepare')
def prepare_ground_model(project_id:str,body:GroundPreparation):
    doc=store.get(project_id)
    source_data.require_ready(doc)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    if not validate(doc)['valid']:raise ValueError('Nejdříve opravte tepelnou geometrii.')
    weather_selection.resolve(doc);pending(project_id,'ground-model');pending(project_id,'simulation')
    job=store.new_job(project_id,'ground-model',doc.revision)
    POOL.submit(ground.prepare,job,doc,body.reference_job_id,body.baseline_only)
    return job


@app.post('/api/projects/{project_id}/simulate-model-test')
def simulate_model_test(project_id:str,body:TestSimulation):
    doc=store.get(project_id)
    source_data.require_ready(doc)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    if not body.acknowledge_test_assumptions:raise ValueError('Technický test vyžaduje výslovně vyžádaný test a označené pracovní předpoklady.')
    if not doc.plan_repair or not plan_repair.current(doc):raise ValueError('Nejprve připravte aktuální doloženou opravu tepelných zón podle plánu.')
    if not validate(doc)['valid']:raise ValueError('Model neprošel geometrickou kontrolou.')
    reviewed=calculation_review.require_ready(doc,body.calculation_review_sha256)
    weather_selection.resolve(doc);pending(project_id,'ground-model');pending(project_id,'simulation')
    job=store.new_job(project_id,'simulation',doc.revision);job.update(test_mode=True,test_scope='User-requested end-to-end technical test of the unapproved building; not calibrated gas/DHW/PV consumption.');store.put_job(job)
    calculation_review.save_snapshot(job,reviewed)
    POOL.submit(compare_with_sensitivity,job,doc)
    return job


@app.post('/api/projects/{project_id}/simulate-test')
def simulate_test(project_id:str,body:TestSimulation):
    doc=store.get(project_id)
    source_data.require_ready(doc)
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: načtěte aktuální model.')
    if not (doc.reconstruction or {}).get('energy_model',{}).get('test_only') or not body.acknowledge_test_assumptions:
        raise ValueError('Testovací výpočet vyžaduje odvozený benchmark a výslovné přijetí jeho testovacích předpokladů.')
    if not validate(doc)['valid']:raise ValueError('Model neprošel geometrickou kontrolou.')
    reviewed=calculation_review.require_ready(doc,body.calculation_review_sha256)
    weather_selection.resolve(doc);pending(project_id,'ground-model');pending(project_id,'simulation')
    job=store.new_job(project_id,'simulation',doc.revision);job['test_mode']=True;store.put_job(job)
    calculation_review.save_snapshot(job,reviewed)
    POOL.submit(compare_with_sensitivity,job,doc)
    return job


@app.post('/api/projects/{project_id}/photogrammetry')
def photogrammetry_job(project_id:str):
    doc=store.get(project_id)
    if not photogrammetry.status()['available']:
        raise ValueError(photogrammetry.status()['message'])
    if len([e for e in doc.evidence if e['kind']=='photo'])<8:
        raise ValueError('Nahrajte alespoň 8 překrývajících se fotografií.')
    pending(project_id,'photogrammetry'); job=store.new_job(project_id,'photogrammetry',doc.revision)
    POOL.submit(photogrammetry.reconstruct,job,doc); return job


@app.get('/api/projects/{project_id}/jobs')
def jobs(project_id:str,omit_penb_results:bool=False):
    store.get(project_id)
    return [energy_export.assessed_job(j) for j in store.jobs(project_id,omit_penb_results=omit_penb_results)]


@app.get('/api/jobs/{job_id}')
def job(job_id:str):
    return energy_export.assessed_job(store.get_job(job_id))


@app.get('/api/projects/{project_id}/energy-export/plan')
def get_energy_export_plan(project_id:str):
    return energy_export.operation_plan(store.get(project_id))


@app.post('/api/projects/{project_id}/energy-export/prepare-runtime')
def prepare_energyplus_runtime(project_id:str,body:energy_export.PreviewRequest):
    from . import runtime_build
    doc=completion_revision(project_id,body.revision);pending(project_id,'energyplus-runtime-build')
    job=store.new_job(project_id,'energyplus-runtime-build',doc.revision)
    POOL.submit(runtime_build.build,job)
    return job


@app.get('/api/energyplus-runtime/bundle.zip')
def energyplus_runtime_bundle():
    from . import runtime_build
    if not runtime_build.available():raise ValueError('Výpočetní jádro ještě není sestavené a ověřené.')
    return FileResponse(runtime_build.folder()/'runtime.zip',filename='rebuild-energyplus-26.1.zip')


class EnergySolverOptions(Model):
    revision:int
    terrain_tolerance_m:float=Field(ge=0,le=.25)
    clipping_algorithm:Literal['ConvexWeilerAtherton','SutherlandHodgman','SlaterBarskyandSutherlandHodgman']='SutherlandHodgman'
    maximum_overlap_figures:int=Field(default=200000,ge=200,le=1000000)


@app.post('/api/projects/{project_id}/energy-export/solver-options')
def configure_energy_solver(project_id:str,body:EnergySolverOptions):
    doc=completion_revision(project_id,body.revision);draft=doc.model_copy(deep=True)
    draft.settings=Settings.model_validate({**draft.settings.model_dump(),'context_terrain_tolerance_m':body.terrain_tolerance_m,
        'context_clipping_algorithm':body.clipping_algorithm,'context_max_overlap_figures':body.maximum_overlap_figures})
    draft.approved_revision=None
    saved=store.save(draft,expected=body.revision,actor='configure_energy_solver',description=f'Nastavení nativního solveru; přiznaná tolerance terénu {body.terrain_tolerance_m} m, původní scéna zachována')
    job=store.new_job(saved.id,'energy-solver-preparation',saved.revision);POOL.submit(energy_export.prepare_solver,job,saved)
    return dict(project_id=saved.id,revision=saved.revision,approved=False,terrain_tolerance_m=body.terrain_tolerance_m,
        clipping_algorithm=body.clipping_algorithm,maximum_overlap_figures=body.maximum_overlap_figures,
        numerical_approximation=body.terrain_tolerance_m>0,source_scene_changed=False,requires_fresh_preview=True,preparation_job_id=job['id'])


@app.post('/api/projects/{project_id}/energy-export/preview')
def preview_energy_export(project_id:str,body:energy_export.PreviewRequest):
    return energy_export.preview(completion_revision(project_id,body.revision))


@app.post('/api/projects/{project_id}/energy-export/prepare')
def prepare_energy_export(project_id:str,body:energy_export.PrepareRequest):
    doc=completion_revision(project_id,body.revision)
    draft=energy_export.prepare(doc,body.preview_sha256)
    saved=store.save(draft,expected=body.revision,actor='prepare_energy_export',description='Příprava ověřeného energetického exportu ze skutečných částí zón')
    return dict(project_id=saved.id,revision=saved.revision,prepared=energy_export.current(saved),recipe=saved.zoning['energy_export'])


@app.post('/api/projects/{project_id}/energy-export/export')
def export_energy_model(project_id:str,body:energy_export.PreviewRequest):
    return energy_export.export(completion_revision(project_id,body.revision))


@app.post('/api/projects/{project_id}/energy-export/check')
def run_energy_export_check(project_id:str,body:energy_export.CheckRequest):
    doc=completion_revision(project_id,body.revision)
    source_data.require_ready(doc)
    if not body.acknowledge_test_assumptions:raise ValueError('Potvrďte pracovní předpoklady technické kontroly exportu.')
    energy_export.verified_model(doc);pending(project_id,'energy-export-check')
    job=store.new_job(project_id,'energy-export-check',doc.revision)
    job.update(scope=body.scope,period=body.period);store.put_job(job)
    POOL.submit(energy_export.run_check,job,doc,body.scope,body.period)
    return job


class ReuseEnergyResult(energy_export.PreviewRequest):
    source_job_id:str


@app.post('/api/projects/{project_id}/energy-export/reuse-result')
def reuse_energy_export_result(project_id:str,body:ReuseEnergyResult):
    return energy_export.reuse_result(completion_revision(project_id,body.revision),body.source_job_id)


@app.get('/api/projects/{project_id}/energy-export/files/{export_id}/{filename}')
def energy_export_file(project_id:str,export_id:str,filename:Literal['bundle.zip','building.epJSON','manifest.json','geometry.json']):
    from re import fullmatch
    store.get(project_id)
    if not fullmatch(r'r[0-9]+-[0-9a-f]{16}',export_id):raise ValueError('Neplatný identifikátor exportu.')
    path=store.DATA/'energy-exports'/project_id/export_id/filename
    if not path.is_file():raise KeyError('Export neexistuje.')
    return FileResponse(path,filename=filename)


class SolverDiagnostics(Model):
    native_profile:bool=False


@app.post('/api/jobs/{job_id}/solver-diagnostics')
def get_energy_job_diagnostics(job_id:str,body:SolverDiagnostics):
    from .solver_runner import diagnostics
    return diagnostics(job_id,body.native_profile)


@app.post('/api/jobs/{job_id}/cancel')
def cancel_energy_job(job_id:str):
    return store.request_job_cancel(job_id)


@app.get('/api/jobs/{job_id}/energy-export-check')
def energy_export_check_file(job_id:str):
    job=store.get_job(job_id)
    if job['kind']!='energy-export-check' or job['status'] not in ('complete','failed','cancelled'):raise ValueError('Kontrola ještě nemá dokončený výstup.')
    return FileResponse(store.DATA/'energy-checks'/job_id/'check.zip',filename=f'energy-export-check-{job_id}.zip')


@app.get('/api/projects/{project_id}/epjson')
def export_epjson(project_id:str):
    ep,_=energy.epjson(store.get(project_id))
    return JSONResponse(ep,headers={'Content-Disposition':'attachment; filename="building.epJSON"'})


@app.get('/api/projects/{project_id}/ifc')
def ifc(project_id:str):
    doc=store.get(project_id); root=store.DATA/'exports'; root.mkdir(exist_ok=True)
    path=root/f'{doc.id}-r{doc.revision}.ifc'; export_ifc(doc,path)
    return FileResponse(path,filename=f'building-r{doc.revision}.ifc')


@app.get('/api/projects/{project_id}/package')
def package(project_id:str,job_id:str|None=None):
    current=store.get(project_id); doc=current; job=None
    if job_id:
        job=store.get_job(job_id)
        if job['project_id']!=project_id or job['kind']!='simulation' or job['status']!='complete':
            raise ValueError('Požadovaná výpočetní úloha není dokončená nebo nepatří projektu.')
        doc=Document.model_validate_json((store.DATA/'runs'/job_id/'project.json').read_text())
    root=store.DATA/'exports'; root.mkdir(exist_ok=True); path=root/f'{project_id}-r{doc.revision}-{job_id or "model"}.zip'
    ifc_path=root/f'{doc.id}-r{doc.revision}.ifc'; export_ifc(doc,ifc_path)
    if job:
        ep_text=(store.DATA/'runs'/job_id/'baseline/input.epJSON').read_text()
    else:
        ep,weather=energy.epjson(doc);ep_text=json.dumps(ep,indent=2)
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('project.json',doc.model_dump_json(indent=2)); z.writestr('validation.json',json.dumps(validate(doc),ensure_ascii=False,indent=2))
        z.writestr('building.epJSON',ep_text); z.write(ifc_path,'building.ifc')
        z.write(store.DATA/'runs'/job_id/'weather.epw' if job else weather['path'],'weather.epw')
        for e in doc.evidence:
            source=store.DATA/'evidence'/project_id/e['id']/e['filename']
            if source.exists():
                z.write(source,f'evidence/{e["id"]}/{e["filename"]}')
                inspection=source.parent/'inspection.json'
                if inspection.exists(): z.write(inspection,f'evidence/{e["id"]}/inspection.json')
                if e.get('processing_image'):
                    processed=source.parent/'processing.jpg'
                    if processed.exists():z.write(processed,f'evidence/{e["id"]}/processing.jpg')
        if doc.reconstruction:
            z.writestr('reconstruction.json',json.dumps(doc.reconstruction,ensure_ascii=False,indent=2))
            if doc.reconstruction.get('job_id'):
                z.writestr('source-model-analysis.json',json.dumps(store.get_job(doc.reconstruction['job_id']),ensure_ascii=False,indent=2))
        if job:
            for p in (store.DATA/'runs'/job_id).rglob('*'):
                if p.is_file():
                    z.write(p,'simulation/'+str(p.relative_to(store.DATA/'runs'/job_id)))
        if doc.site_context:
            context_zip=root/f'{doc.id}-context-r{doc.revision}.zip'
            site_context.export_bundle(doc,context_zip)
            z.write(context_zip,'map-context.zip')
    return FileResponse(path,filename=f'rebuild-r{doc.revision}.zip')


class Revision(Model):
    revision: int


class PhotoBinding(Model):
    asset_id: str
    part_ids: list[str] = Field(max_length=30)
    purpose: Literal['geometry','appearance','both'] = 'both'
    note: str = Field(default='',max_length=2000)


class PhotoBindingsRequest(Model):
    revision: int
    bindings: list[PhotoBinding] = Field(max_length=100)


class PhotoMark(Model):
    asset_id: str
    label: str = Field(min_length=1,max_length=200)
    kind: Literal['roof-edge','ridge','opening','facade','occlusion','ground-line','party-wall']
    points: list[tuple[float,float]] = Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def normalized(self):
        if any(not 0<=v<=1 for p in self.points for v in p):raise ValueError('Body fotografie musí být v rozsahu 0–1.')
        return self


class CompletionDecision(Model):
    part_id: str
    source_ids: list[str] = Field(min_length=1,max_length=100)
    observation: str = Field(min_length=10,max_length=4000)
    uncertainty: str = Field(min_length=5,max_length=2000)
    marks: list[PhotoMark] = Field(default_factory=list,max_length=100)


class RoofPhotoFit(Model):
    asset_id: str
    opening_id: str
    window_corners: list[tuple[float,float]] = Field(min_length=4,max_length=4)
    roof_trace: list[tuple[float,float]] = Field(min_length=3,max_length=3)

    @model_validator(mode='after')
    def normalized(self):
        if any(not 0<=v<=1 for p in self.window_corners+self.roof_trace for v in p):raise ValueError('Body fotografie musí být v rozsahu 0–1.')
        return self


class TerrainParameters(Model):
    enabled: bool = True
    front_facade: Literal['facade-front','facade-back','facade-left','facade-right'] = 'facade-front'
    front_z: float = Field(ge=-30,le=100)
    back_z: float = Field(ge=-30,le=100)
    margin_m: float = Field(default=3,ge=.5,le=10)
    clearance_opening_ids: list[str] = Field(default_factory=list,max_length=50)
    clearance_m: float = Field(default=.12,ge=.02,le=1)


class WindowSegment(Model):
    start: float = Field(ge=0,lt=1)
    end: float = Field(gt=0,le=1)
    fill: Literal['glass','opaque'] = 'glass'

    @model_validator(mode='after')
    def interval(self):
        if self.end<=self.start:raise ValueError('Segment výplně má neplatný interval.')
        return self


class PhotoOpening(Model):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$',max_length=100)
    opening_ids: list[str] = Field(min_length=1,max_length=20)
    corners: list[tuple[float,float]] = Field(min_length=4,max_length=4)
    segments: list[WindowSegment] = Field(default_factory=list,max_length=20)

    @model_validator(mode='after')
    def normalized(self):
        if any(not 0<=v<=1 for p in self.corners for v in p):raise ValueError('Body fotografie musí být v rozsahu 0–1.')
        if self.segments:
            if abs(self.segments[0].start)>1e-8 or abs(self.segments[-1].end-1)>1e-8 or any(abs(a.end-b.start)>1e-8 for a,b in zip(self.segments,self.segments[1:])):
                raise ValueError('Segmenty musí souvisle pokrýt celou výplň.')
        return self


class FacadePhotoFit(Model):
    asset_id: str
    part_id: Literal['facade-front','facade-back','facade-left','facade-right']
    anchor_opening_id: str
    anchor_corners: list[tuple[float,float]] = Field(min_length=4,max_length=4)
    openings: list[PhotoOpening] = Field(min_length=1,max_length=50)

    @model_validator(mode='after')
    def normalized(self):
        if any(not 0<=v<=1 for p in self.anchor_corners for v in p):raise ValueError('Body fotografie musí být v rozsahu 0–1.')
        return self


class OpeningGroup(Model):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$',max_length=100)
    part_id: Literal['facade-front','facade-back','facade-left','facade-right']
    opening_ids: list[str] = Field(min_length=2,max_length=20)
    segments: list[WindowSegment] = Field(default_factory=list,max_length=20)


class CompletionParameters(Model):
    plan_stairs: list[dict] = Field(default_factory=list,max_length=20)
    clear_heights_m: dict[str,float] = Field(default_factory=dict)
    facade_thickness_m: dict[str,float] = Field(default_factory=dict)
    facade_photo_fits: list[FacadePhotoFit] = Field(default_factory=list,max_length=10)
    opening_groups: list[OpeningGroup] = Field(default_factory=list,max_length=20)
    window_frame_m: float = Field(default=.05,ge=0,le=.2)
    terrain: TerrainParameters | None = None
    facade_boundaries: dict[str,Literal['outdoor','party']] = Field(default_factory=dict)
    roof_photo_fit: RoofPhotoFit | None = None
    roof_scan_fit: bool = False
    wall_thickness_m: float = Field(default=.25,ge=.05,le=1)
    target_riser_m: float = Field(default=.18,ge=.12,le=.25)
    stair_thickness_m: float = Field(default=.16,ge=.05,le=.4)
    base_slab_m: float = Field(default=.2,ge=.05,le=1)
    roof_kind: Literal['gable','mono-pitch','flat'] = 'gable'
    roof_high_side: Literal['facade-front','facade-back','facade-left','facade-right'] = 'facade-front'
    roof_pitch_deg: float = Field(default=12,ge=0,le=60)
    roof_eave_z: float | None = Field(default=None,ge=-20,le=100)
    roof_overhang_m: float = Field(default=.15,ge=0,le=1.5)
    roof_thickness_m: float = Field(default=.18,ge=.05,le=1)
    wall_color: str = Field(default='#e4e1d4',pattern=r'^#[0-9a-fA-F]{6}$')
    glazing_color: str = Field(default='#547783',pattern=r'^#[0-9a-fA-F]{6}$')
    roof_color: str = Field(default='#4f565b',pattern=r'^#[0-9a-fA-F]{6}$')
    opening_kinds: dict[str,Literal['window','door']] = Field(default_factory=dict)

    @model_validator(mode='after')
    def slope(self):
        if self.roof_photo_fit and self.roof_kind!='gable':raise ValueError('Fotografický sedlový profil vyžaduje sedlovou střechu.')
        if (self.roof_kind=='flat')!=(self.roof_pitch_deg==0):raise ValueError('Šikmá střecha vyžaduje nenulový sklon; plochá sklon 0.')
        return self


class CompletionRecipeRequest(Model):
    revision: int
    parameters: CompletionParameters
    decisions: list[CompletionDecision] = Field(min_length=1,max_length=100)
    reviewed_by: str = Field(default='Codex',min_length=1,max_length=100)


def completion_revision(project_id,revision):
    doc=store.get(project_id)
    if doc.revision!=revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    return doc


@app.get('/api/projects/{project_id}/building')
def get_building(project_id:str):
    return {**building_completion.status(store.get(project_id)),'parameters_schema':CompletionParameters.model_json_schema()}


@app.get('/api/building-presets/schema')
def building_presets_schema():
    return building_presets.schema()


@app.get('/api/projects/{project_id}/model-review')
def get_model_review(project_id:str):
    return {**model_review.state(store.get(project_id)),'request_schema':model_review.Request.model_json_schema()}


@app.get('/api/projects/{project_id}/data-collection')
def get_data_collection(project_id:str):
    return data_collection.state(store.get(project_id))


@app.get('/api/projects/{project_id}/intake-flow')
def get_intake_flow(project_id:str):
    return intake_flow.state(store.get(project_id))


@app.post('/api/projects/{project_id}/intake-flow/working-zones')
def prepare_intake_working_zones(project_id:str,body:penb_working_zones.PrepareRequest):
    doc=store.get(project_id)
    if doc.revision!=body.revision:
        raise ValueError('Konflikt revizí: načtěte aktuální 3D model.')
    return penb_working_zones.prepare(doc)


@app.get('/api/projects/{project_id}/intake-flow/working-zones')
def download_intake_working_zones(project_id:str):
    path=penb_working_zones.download(store.get(project_id))
    return FileResponse(path,media_type='application/json',filename='pracovni-tepelne-zony.json')


@app.get('/api/projects/{project_id}/intake-flow/audit')
def get_intake_audit(project_id:str,requirement_id:str|None=None,page_offset:int=Query(default=0,ge=0),page_limit:int=Query(default=30,ge=1,le=200)):
    return intake_audit.state(store.get(project_id),requirement_id,page_offset,page_limit)


@app.get('/api/projects/{project_id}/intake-flow/questions')
def get_intake_questions(project_id:str):
    return intake_questions.state(store.get(project_id))

@app.get('/api/projects/{project_id}/intake-flow/technologies')
def get_intake_technologies(project_id:str):
    return intake_technologies.state(store.get(project_id))

@app.post('/api/projects/{project_id}/intake-flow/technologies')
def record_intake_technologies(project_id:str,body:intake_technologies.Record):
    with intake_agent._lock:
        if any(j['status'] in ('queued','running') for j in store.jobs(project_id)):raise ValueError('Přehled upravte po skončení zpracování.')
        updated=store.save(intake_technologies.record(completion_revision(project_id,body.revision),body),expected=body.revision,
            actor='human-ui',description='Vstupní přehled technologií od specialisty / správce')
    return dict(project=updated,state=intake_technologies.state(updated))

@app.get('/api/projects/{project_id}/intake-flow/technologies/questionnaire')
def download_intake_technology_questionnaire(project_id:str):
    return Response(intake_technologies.offline_html(store.get(project_id)),media_type='text/html',
        headers={'Content-Disposition':'attachment; filename="rebuild-dotaznik-technologii.html"'})


@app.post('/api/projects/{project_id}/intake-flow/questions/{question_id}/attachments')
async def upload_intake_attachment(project_id:str,question_id:str,files:list[UploadFile]=File(...),
    revision:int=Form(...),questionnaire_sha256:str=Form(...),field_id:str=Form('')):
    intake_questions.attachment_context(store.get(project_id),revision,questionnaire_sha256,question_id,field_id)
    if not 1<=len(files)<=10:raise ValueError('Vyberte nejvýše 10 souborů k jedné otázce.')
    allowed=evidence_tools.IMAGE_SUFFIXES|evidence_tools.DOCUMENT_SUFFIXES
    if any(Path(f.filename or '').suffix.lower() not in allowed for f in files):raise ValueError('Nahrajte fotografii štítku, PDF nebo textový technický podklad.')
    saved_assets=[];folders=[]
    try:
        for file in files:
            suffix=Path(file.filename or '').suffix.lower();kind='photo' if suffix in evidence_tools.IMAGE_SUFFIXES else 'document'
            asset,path=await save_upload(project_id,file,kind,40*1024*1024);folders.append(path.parent)
            inspection=await run_in_threadpool(evidence_tools.describe,path)
            (path.parent/'inspection.json').write_text(json.dumps(inspection,ensure_ascii=False))
            asset.update(pages=inspection['pages'],preview=kind=='photo' or suffix=='.pdf')
            if suffix in evidence_tools.HEIF_SUFFIXES:asset['processing_image']=await run_in_threadpool(evidence_tools.processing_metadata,path,asset['sha256'])
            saved_assets.append(asset)
        with intake_agent._lock:
            if any(j['status'] in ('queued','running') for j in store.jobs(project_id)):raise ValueError('Podklad nahrajte po skončení zpracování.')
            doc=completion_revision(project_id,revision)
            if len(doc.evidence)+len(saved_assets)>200:raise ValueError('V projektu je nejvýše 200 podkladů.')
            updated=store.save(intake_questions.attach(doc,revision,questionnaire_sha256,question_id,field_id,saved_assets),expected=revision,
                actor='human-ui',description='Štítek nebo podklad přiložený přímo k otázce PENB')
    except Exception as exc:
        for folder in folders:shutil.rmtree(folder,ignore_errors=True)
        if isinstance(exc,(ValueError,KeyError)):raise
        raise ValueError('Podklad nelze přečíst. Nahrajte platnou fotografii nebo technický dokument.') from exc
    form=intake_questions.state(updated);ids={a['id'] for a in saved_assets}
    return dict(project=updated,form=form,attachments=[d for d in form['answer_documents'] if d['asset_id'] in ids])


@app.get('/api/projects/{project_id}/intake-flow/prepared-regions')
def get_intake_prepared_regions(project_id:str):
    doc=store.get(project_id);form=intake_questions.state(doc)
    return dict(project_id=project_id,revision=doc.revision,questionnaire_sha256=form['questionnaire_sha256'],
        questions=[dict(id=q['id'],part=q['part'],requirement_id=q['requirement_id'],references=q['references'],
                        regions=q['prepared_regions']) for q in form['questions'] if any(f['dataset']=='plan_regions' for f in q['picker_fields'])],
        request_schema=intake_annotations.Prepare.model_json_schema())


@app.post('/api/projects/{project_id}/intake-flow/prepared-regions')
def record_intake_prepared_regions(project_id:str,body:intake_annotations.Prepare):
    doc=completion_revision(project_id,body.revision)
    updated=store.save(intake_annotations.prepare(doc,body),expected=body.revision,
        actor='intake-flow',description='AI připravila klikatelné plochy v půdorysech · bez volby vytápění')
    return dict(project_id=updated.id,revision=updated.revision,question_id=body.question_id,
                prepared_regions=sum(len(p.regions) for p in body.pages),pages=len(body.pages),user_answers_changed=False)

@app.post('/api/projects/{project_id}/intake-flow/location')
def save_intake_location(project_id:str,body:intake_flow.LocationRequest):
    with intake_agent._lock:
        if any(job['status'] in ('queued','running') for job in store.jobs(project_id)):
            raise ValueError('Polohu upravte po skončení zpracování.')
        doc=completion_revision(project_id,body.revision)
        return store.save(intake_flow.record_location(doc,body),expected=body.revision,
            actor='human-ui',description='Poloha budovy potvrzená v mapě ČÚZK')


@app.post('/api/projects/{project_id}/intake-flow/answers')
def record_intake_answers(project_id:str,body:intake_questions.Record):
    return store.save(intake_questions.record(completion_revision(project_id,body.revision),body),expected=body.revision,
                      actor='human-ui',description='Hromadné doplnění neznámých údajů · původní sdělení zadavatele')

@app.post('/api/projects/{project_id}/intake-flow/answers/autosave')
def autosave_intake_answers(project_id:str,body:intake_questions.Record):
    with intake_agent._lock:
        if any(job['status'] in ('queued','running') for job in store.jobs(project_id)):
            raise ValueError('Odpovědi upravte po skončení zpracování.')
        doc=completion_revision(project_id,body.revision)
        updated=store.save(intake_questions.record(doc,body,defer=True),expected=body.revision,
                           actor='human-ui',description='Automaticky uložené odpovědi pro PENB')
    return dict(project=updated,form=intake_questions.state(updated))


@app.get('/api/projects/{project_id}/intake-flow/contract')
def get_intake_contract(project_id:str,group:str|None=None,field:str|None=None,definition:str|None=None):
    store.get(project_id)
    return intake_audit.contract(group,field,definition)


@app.post('/api/projects/{project_id}/intake-flow/audit')
def record_intake_audit(project_id:str,body:intake_audit.Record):
    result=store.save(intake_audit.record(completion_revision(project_id,body.revision),body),expected=body.revision,
                      actor='intake-flow',description='Úplný rozbor podkladů · trvalé pokrytí požadavků PENB')
    return intake_audit.summary(intake_audit.state(result))


@app.get('/api/projects/{project_id}/intake-flow/audit/export')
def export_intake_audit(project_id:str):
    doc=store.get(project_id)
    return JSONResponse(dict(audit=intake_audit.state(doc,page_limit=60000),source_registry=doc.source_data),
        headers={'Content-Disposition':'attachment; filename="rebuild-penb-intake-registry.json"'})


@app.post('/api/projects/{project_id}/intake-flow/audit/finish')
def finish_intake_audit(project_id:str,body:intake_audit.Finish):
    result=store.save(intake_audit.finish(completion_revision(project_id,body.revision),body),expected=body.revision,
                      actor='intake-flow',description='Uzavřený první průchod všemi podklady · úplný seznam mezer')
    return intake_audit.summary(intake_audit.state(result))


@app.post('/api/projects/{project_id}/intake-flow/run')
def run_intake_agent(project_id:str,body:intake_agent.Run,request:Request):
    return intake_agent.start(completion_revision(project_id,body.revision),body,str(request.base_url).rstrip('/'))


@app.post('/api/projects/{project_id}/intake-flow/jobs/{job_id}/cancel')
def cancel_intake_agent(project_id:str,job_id:str):
    return intake_agent.cancel(project_id,job_id)


@app.post('/api/projects/{project_id}/intake-flow/jobs/{job_id}/chat')
def update_intake_chat(project_id:str,job_id:str,body:intake_chat.Update):
    return intake_chat.update(project_id,job_id,body)


@app.post('/api/projects/{project_id}/intake-flow/reviews')
def review_intake_phase(project_id:str,body:intake_flow.ReviewRequest):
    return store.save(intake_flow.record_review(completion_revision(project_id,body.revision),body),expected=body.revision,actor='human-ui',description='Lidská kontrola příjmu · '+body.phase)

@app.post('/api/projects/{project_id}/intake-flow/approve-actual')
def approve_actual_model(project_id:str,body:intake_flow.ActualApprovalRequest):
    with intake_agent._lock:
        doc=completion_revision(project_id,body.revision)
        if any(job['status'] in ('queued','running') for job in store.jobs(project_id)):
            raise ValueError('Počkejte na dokončení zpracování budovy.')
        draft=intake_flow.approve_actual_model(doc,body)
        return store.save(draft,expected=doc.revision,actor='human-ui',description='Schválení 3D modelu po zapracování fotografií')


@app.post('/api/projects/{project_id}/intake-flow/gaps')
def record_intake_gap(project_id:str,body:intake_flow.GapRequest):
    return store.save(intake_flow.record_gap(completion_revision(project_id,body.revision),body),expected=body.revision,actor='intake-flow',description='Konkrétní úkol pro doplnění podkladů')


@app.post('/api/projects/{project_id}/intake-flow/reference-preview')
def preview_intake_reference(project_id:str,body:intake_flow.ReferenceRequest):
    return intake_flow.reference_preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/intake-flow/references')
def record_intake_reference(project_id:str,body:intake_flow.ReferenceRequest):
    return store.save(intake_flow.record_reference(completion_revision(project_id,body.revision),body),expected=body.revision,actor='intake-flow',description='Uživatelem poskytnuté referenční měření · bez přepsání kót nebo geometrie')


@app.get('/api/projects/{project_id}/intake-flow/handoff')
def get_intake_handoff(project_id:str,handoff_id:str|None=None):
    return JSONResponse(intake_flow.read_handoff(store.get(project_id),handoff_id),headers={'Content-Disposition':'attachment; filename="rebuild-penb-building-handoff.json"'})


@app.post('/api/projects/{project_id}/intake-flow/handoff')
def prepare_intake_handoff(project_id:str,body:intake_flow.HandoffRequest):
    return store.save(intake_flow.prepare_handoff(completion_revision(project_id,body.revision),body),expected=body.revision,actor='intake-flow',description='Zdrojové podklady předané PENB masters · bez volby výpočtové metody')


@app.get('/api/projects/{project_id}/data-collection/export')
def export_data_collection(project_id:str):
    return JSONResponse(data_collection.state(store.get(project_id)),headers={'Content-Disposition':'attachment; filename="rebuild-data-collection.json"'})


@app.post('/api/projects/{project_id}/data-collection/preview')
def preview_data_collection(project_id:str,body:data_collection.Change):
    return data_collection.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/data-collection/apply')
def apply_data_collection(project_id:str,body:data_collection.Apply):
    doc=data_collection.apply(completion_revision(project_id,body.revision),body)
    return store.save(doc,expected=body.revision,actor='data-collection',description='Sběr dat · zdrojové poznatky a pracovní konstrukční typy bez změny modelu')


@app.post('/api/projects/{project_id}/data-collection/visits')
def record_site_visit(project_id:str,body:data_collection.VisitRequest):
    doc=data_collection.record_visit(completion_revision(project_id,body.revision),body)
    return store.save(doc,expected=body.revision,actor='human-ui',description='Uživatelem zaznamenaná skutečná místní prohlídka')


@app.post('/api/projects/{project_id}/data-collection/reviews')
def review_collection_type(project_id:str,body:data_collection.ReviewRequest):
    doc=data_collection.review(completion_revision(project_id,body.revision),body)
    return store.save(doc,expected=body.revision,actor='human-ui',description='Odborné posouzení konkrétního typu; původ hodnot zůstává zachovaný')


@app.post('/api/projects/{project_id}/model-review')
def record_model_review(project_id:str,body:model_review.Request):
    return store.save(model_review.record(completion_revision(project_id,body.revision),body),expected=body.revision,
        actor='human-ui',description='Uživatelská kontrola přepisu a3D modelu před energetickým zadáním')


@app.get('/api/projects/{project_id}/building-presets')
def get_building_presets(project_id:str):
    return building_presets.state(store.get(project_id))


@app.get('/api/projects/{project_id}/building-presets/export')
def export_building_presets(project_id:str):
    return JSONResponse(building_presets.state(store.get(project_id)),headers={'Content-Disposition':'attachment; filename="rebuild-building-presets.json"'})


@app.post('/api/projects/{project_id}/building-presets/preview')
def preview_building_presets(project_id:str,body:building_presets.Request):
    return building_presets.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/building-presets/apply')
def apply_building_presets(project_id:str,body:building_presets.Apply):
    doc=building_presets.apply(completion_revision(project_id,body.revision),body)
    return store.save(doc,expected=body.revision,actor='web-or-agent',description='Předvolby · přiřazení s původem hodnot')


@app.post('/api/projects/{project_id}/building-presets/types')
def save_building_preset_type(project_id:str,body:building_presets.TypeRequest):
    doc=building_presets.save_type(completion_revision(project_id,body.revision),body)
    return store.save(doc,expected=body.revision,actor='web-or-agent',description='Předvolby · vlastní sdílený typ')


@app.get('/api/reconstruction/schema')
def reconstruction_schema():
    return dict(recipe=document_building.Recipe.model_json_schema(),review=reconstruction_review.Request.model_json_schema(),
                source_data=source_data.Record.model_json_schema(),
                quality_contract=dict(version=3,required_operations=['get_project','get_document_model_audit','get_document_plan_comparison','get_document_quality_gate','get_source_data','record_source_data','preview_source_data_application','apply_source_data','get_construction_inputs','preview_construction_inputs','apply_construction_inputs','get_document_openings','preview_document_opening_repair','apply_document_opening_repair','run_construction_conversion_check','get_document_stair_connections','preview_document_stair_connections','apply_document_stair_connections','get_zone_thermal_conditions','set_zone_thermal_conditions'],
                    backend_blocks_physical_failures=True,backend_blocks_source_data_loss=True,backend_checks_spatial_sealing=True,missing_tool_policy='Do not skip; use the current installed bridge or reconnect the plugin. Never report a missing check as passed.'),
                convention='Full-page normalized image points; local metric XYZ, Z up; polygons CCW after the image Y flip. No implicit scale, roof type or height measurement.')


@app.get('/api/projects/{project_id}/source-data')
def get_source_data(project_id:str):
    from . import penb_input_coverage
    doc=store.get(project_id);report=source_data.assess(doc,include_inventory=True)
    return {**report,'input_coverage':penb_input_coverage.report(doc,report['facts'],report['pages']),'record_schema':source_data.Record.model_json_schema(),
            'selection_schema':source_data.Selection.model_json_schema(),'apply_schema':source_data.Apply.model_json_schema()}


@app.get('/api/drawing-workspace/schema')
def drawing_workspace_schema():
    return dict(workspace=drawing_workspace.Workspace.model_json_schema(),change=drawing_workspace.Change.model_json_schema(),opening=drawing_workspace.OpeningRequest.model_json_schema(),
        coordinate_system='Original source page coordinates. Every segment has value, method, formula/source and conflict state.',
        operations=dict(initialize={},set_step={'step':'1..4'},set_documents={'documents':'[{asset_id,purpose:plan|section|assemblies|other,pages:[1,...]}]'},upsert_view={'view':'View'},upsert_feature={'feature':'Feature'},upsert_features_batch={'features':'[Feature,...]'},add_opening={'kind':'window|door','host_id':'wall ID','points':'two source-page points','height_m':'optional','sill_m':'optional'},set_geometry={'feature_id':'ID','height':'Dimension','sill':'Dimension'},set_dimension={'feature_id':'ID','edge_index':'zero based','dimension':'Dimension'},set_link={'link':'WallLink'},set_properties={'feature_id':'ID','properties':'Properties'},set_properties_batch={'entries':'[{feature_id,properties}]'},remove_feature={'feature_id':'unapplied manual ID'}),
        geometry_policy='Edits persist 2D and properties. Only explicit opening preview/apply changes 3D. Unknown height/sill is never filled by a fragment or nominal default.')


@app.get('/api/projects/{project_id}/drawing-workspace')
def get_drawing_workspace(project_id:str):
    return drawing_workspace.state(store.get(project_id))


@app.get('/api/projects/{project_id}/building/material-audit')
def get_building_material_audit(project_id:str):
    from .material_audit import assess
    return assess(store.get(project_id))


@app.get('/api/projects/{project_id}/drawing-workspace/export')
def export_drawing_workspace(project_id:str):
    return JSONResponse(drawing_workspace.state(store.get(project_id)),headers={'Content-Disposition':'attachment; filename="rebuild-2d-workspace.json"'})


@app.post('/api/projects/{project_id}/drawing-workspace')
def edit_drawing_workspace(project_id:str,body:drawing_workspace.Change):
    doc=completion_revision(project_id,body.revision)
    return store.save(drawing_workspace.change(doc,body),expected=body.revision,actor='web-or-agent',description='Výkresový průvodce · '+body.operation)


@app.post('/api/projects/{project_id}/drawing-workspace/opening-preview')
def preview_workspace_opening(project_id:str,body:drawing_workspace.OpeningRequest):
    return drawing_workspace.preview_opening(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/drawing-workspace/opening-apply')
def apply_workspace_opening(project_id:str,body:drawing_workspace.OpeningRequest):
    doc=completion_revision(project_id,body.revision)
    return store.save(drawing_workspace.apply_opening(doc,body),expected=body.revision,actor='web-or-agent',description='Celý ručně doplněný otvor · nativní přenos do3D')


@app.get('/api/drawing-links/schema')
def drawing_links_schema():
    return dict(record=drawing_links.Record.model_json_schema(),review=drawing_links.Review.model_json_schema())


@app.get('/api/projects/{project_id}/drawing-links')
def get_drawing_links(project_id:str):
    return drawing_links.state(store.get(project_id))


@app.post('/api/projects/{project_id}/drawing-links')
def record_drawing_links(project_id:str,body:drawing_links.Record):
    doc=completion_revision(project_id,body.revision)
    return store.save(drawing_links.record(doc,body),expected=body.revision,actor='codex',description='Vazby půdorysů a řezů · zdrojová kontrola bez změny geometrie')


@app.post('/api/projects/{project_id}/drawing-links/reviews')
def review_drawing_link(project_id:str,body:drawing_links.Review):
    doc=completion_revision(project_id,body.revision)
    return store.save(drawing_links.review(doc,body),expected=body.revision,actor='web',description='Kontrola přiřazení půdorysu a řezu · bez převzetí rozměrů')


@app.get('/api/projects/{project_id}/building/opening-repair')
def get_document_openings(project_id:str):
    doc=store.get(project_id)
    return dict(**document_openings.audit(doc),recipe=doc.reconstruction['document_recipe']['parameters'],
        request_schema=document_openings.Request.model_json_schema(),apply_schema=document_openings.Apply.model_json_schema())


from . import document_circulation
from . import zone_conditions

@app.get('/api/projects/{project_id}/zone-conditions')
def get_zone_thermal_conditions(project_id:str):
    doc=store.get(project_id)
    return dict(project_id=doc.id,revision=doc.revision,conditions=(doc.zoning or {}).get('thermal_conditions',{}),issues=zone_conditions.issues(doc),request_schema=zone_conditions.Request.model_json_schema())

@app.post('/api/projects/{project_id}/zone-conditions')
def set_zone_thermal_conditions(project_id:str,body:zone_conditions.Request):
    doc=completion_revision(project_id,body.revision)
    return store.save(zone_conditions.apply(doc,body),expected=body.revision,actor='codex',description='Výslovný teplotní scénář skutečných zón · původ, pracovní volby a nejistoty')

@app.get('/api/projects/{project_id}/building/stair-connections')
def get_document_stair_connections(project_id:str):
    doc=store.get(project_id)
    return dict(project_id=doc.id,revision=doc.revision,report=document_circulation.audit(doc),recipe=doc.reconstruction['document_recipe']['parameters'],
        request_schema=document_circulation.Request.model_json_schema(),apply_schema=document_circulation.Apply.model_json_schema())

@app.post('/api/projects/{project_id}/building/stair-connections/preview')
def preview_document_stair_connections(project_id:str,body:document_circulation.Request):
    return document_circulation.preview(completion_revision(project_id,body.revision),body)

@app.post('/api/projects/{project_id}/building/stair-connections/apply')
def apply_document_stair_connections(project_id:str,body:document_circulation.Apply):
    doc=completion_revision(project_id,body.revision)
    return store.save(document_circulation.apply(doc,body),expected=body.revision,actor='codex',description='Doložená návaznost schodišť a analytických buněk · proudění označeno jako odhad')


@app.post('/api/projects/{project_id}/building/opening-repair/preview')
def preview_document_openings(project_id:str,body:document_openings.Request):
    return document_openings.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/building/opening-repair/apply')
def apply_document_openings(project_id:str,body:document_openings.Apply):
    doc=completion_revision(project_id,body.revision)
    return store.save(document_openings.apply(doc,body),expected=body.revision,actor='codex',description='Doložená oprava otvorů · shodná topologie zón, sloučení a mapová registrace')


@app.get('/api/projects/{project_id}/construction-inputs')
def get_construction_inputs(project_id:str):
    doc=store.get(project_id)
    inventory=construction_inputs.surface_inventory(doc)
    return dict(project_id=project_id,revision=doc.revision,construction_inputs=doc.construction_inputs,
        available_surfaces=inventory['surfaces'],analytical_geometry_available=inventory['available'],analytical_geometry_issue=inventory['issue'],
        report=construction_inputs.assess(doc),request_schema=construction_inputs.Request.model_json_schema(),apply_schema=construction_inputs.Apply.model_json_schema(),
        operational_u_conventions=[construction_inputs.DOOR_REFERENCE],conversion_check_schema=construction_check.Request.model_json_schema(),
        convention='Source layers in interior-to-exterior order. Operational solver uses declared U and total source-layer areal capacity in an explicit equivalent; geometric meshes are preserved.')


@app.post('/api/projects/{project_id}/construction-inputs/check')
def check_construction_conversion(project_id:str,body:construction_check.Request):
    doc=completion_revision(project_id,body.revision)
    construction_check.targets(doc,body.construction_id);pending(project_id,'construction-conversion-check')
    job=store.new_job(project_id,'construction-conversion-check',doc.revision)
    job['construction_id']=body.construction_id;store.put_job(job)
    POOL.submit(construction_check.worker,job,doc,body.construction_id)
    return job


@app.post('/api/projects/{project_id}/construction-inputs/preview')
def preview_construction_inputs(project_id:str,body:construction_inputs.Request):
    return construction_inputs.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/construction-inputs/apply')
def apply_construction_inputs(project_id:str,body:construction_inputs.Apply):
    doc=completion_revision(project_id,body.revision)
    return store.save(construction_inputs.apply(doc,body),expected=body.revision,actor='codex',description='Doložené skladby a U jednotlivých konstrukcí · konkrétní fyzické díly a analytické plochy')


@app.post('/api/projects/{project_id}/source-data')
def record_source_data(project_id:str,body:source_data.Record):
    doc=completion_revision(project_id,body.revision)
    result=store.save(source_data.record(doc,body),expected=body.revision,actor='codex',description='Extrakce jednotlivých údajů · zdroj/strana/stav/jednotka/cíl backendu')
    return source_data.assess(result)


@app.post('/api/projects/{project_id}/source-data/preview')
def preview_source_data(project_id:str,body:source_data.Selection):
    return source_data.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/source-data/apply')
def apply_source_data(project_id:str,body:source_data.Apply):
    doc=completion_revision(project_id,body.revision)
    result=store.save(source_data.apply(doc,body),expected=body.revision,actor='codex',description='Přenos doložených údajů do skutečných vstupů backendu · ověřený náhled')
    return source_data.assess(result)


@app.get('/api/reconstruction/public-schema')
def public_building_schema():
    return dict(selection=public_geodata.Selection.model_json_schema(),roof_fit=public_geodata.RoofRequest.model_json_schema(),
                building=public_geodata.BuildingRequest.model_json_schema(),coverage=public_sources.Request.model_json_schema())


@app.post('/api/context/public-building/inspect')
def inspect_public_building(body:public_geodata.Selection):
    return public_geodata.inspect(body)


@app.post('/api/context/public-building/fit-roof')
def fit_public_building_roof(body:public_geodata.RoofRequest):
    return public_geodata.fit_roof(body)


@app.post('/api/projects/{project_id}/public-building/preview')
def preview_public_building(project_id:str,body:public_geodata.BuildingRequest):
    _,proposal=public_geodata.preview(completion_revision(project_id,body.revision),body)
    return proposal


@app.post('/api/projects/{project_id}/public-building/apply')
def apply_public_building(project_id:str,body:public_geodata.BuildingRequest):
    draft,_=public_geodata.preview(completion_revision(project_id,body.revision),body)
    return store.save(draft,expected=body.revision,actor=body.reviewed_by,
                      description='Veřejná geodata · skutečný obrys, posouzené oblasti DMP a pracovní terénní kotva · neschválená hmota')


@app.get('/api/projects/{project_id}/source-coverage')
def public_source_coverage(project_id:str):
    return public_sources.state(store.get(project_id))


@app.post('/api/projects/{project_id}/source-coverage')
def record_public_source_coverage(project_id:str,body:public_sources.Request):
    return store.save(public_sources.save(completion_revision(project_id,body.revision),body),expected=body.revision,
                      actor=body.reviewed_by,description='Původ veřejných zdrojů a pokrytí fasád · skryté otvory zůstávají neznámé')


@app.get('/api/projects/{project_id}/reconstruction-report')
def reconstruction_report(project_id:str):
    return reconstruction_review.report(store.get(project_id))


@app.get('/api/projects/{project_id}/model-feedback')
def get_model_feedback(project_id:str):
    return model_feedback.state(store.get(project_id))


@app.post('/api/projects/{project_id}/model-feedback')
def record_model_feedback(project_id:str,body:model_feedback.Record):
    return store.save(model_feedback.record(completion_revision(project_id,body.revision),body),expected=body.revision,
                      actor='model-feedback',description='Uživatelská připomínka s označenou oblastí a pohledem · bez změny geometrie')


@app.post('/api/projects/{project_id}/model-feedback/{feedback_id}/review')
def review_model_feedback(project_id:str,feedback_id:str,body:model_feedback.Review):
    return store.save(model_feedback.review(completion_revision(project_id,body.revision),feedback_id,body),expected=body.revision,
                      actor='model-feedback-review',description='Posouzení připomínky · skutečná opravená revize nebo potřebné doplnění')


@app.post('/api/projects/{project_id}/model-feedback/{feedback_id}/run')
def run_model_feedback(project_id:str,feedback_id:str,body:model_feedback.Run):
    return model_feedback.start(completion_revision(project_id,body.revision),feedback_id)


@app.post('/api/jobs/{job_id}/model-feedback/cancel')
def cancel_model_feedback(job_id:str):
    return model_feedback.cancel(job_id)


@app.post('/api/projects/{project_id}/reconstruction-report')
def save_reconstruction_review(project_id:str,body:reconstruction_review.Request):
    doc=completion_revision(project_id,body.revision)
    draft=reconstruction_review.save(doc,body)
    return store.save(draft,expected=body.revision,actor=body.reviewed_by,
                      description='Posouzení podkladů · doložené údaje, odhady, chybějící informace a rozpory')


@app.get('/api/projects/{project_id}/model-diagnostics')
def get_model_diagnostics(project_id:str):return model_diagnostics.state(store.get(project_id))


@app.post('/api/projects/{project_id}/model-diagnostics/capture')
def capture_model_diagnostics(project_id:str,body:model_diagnostics.Capture):
    doc=completion_revision(project_id,body.revision)
    return store.save(model_diagnostics.capture(doc,body),expected=body.revision,actor='Codex',description='Zachycení skutečných hlášení validátoru pro přezkum podkladů')


@app.post('/api/projects/{project_id}/model-diagnostics/review')
def review_model_diagnostics(project_id:str,body:model_diagnostics.Review):
    doc=completion_revision(project_id,body.revision)
    return store.save(model_diagnostics.review(doc,body),expected=body.revision,actor=body.reviewed_by,description='Přezkum všech hlášení · doložené opravy, odhady, chybějící údaje a rozpory')


@app.get('/api/projects/{project_id}/reconstruction-report/export')
def reconstruction_report_export(project_id:str):
    doc=store.get(project_id);result=reconstruction_review.report(doc)
    return Response(json.dumps(result,ensure_ascii=False,indent=2),media_type='application/json',
                    headers={'Content-Disposition':f'attachment; filename="reconstruction-review-{doc.id}-r{doc.revision}.json"'})


@app.post('/api/projects/{project_id}/building/document-recipe/preview')
def preview_document_building(project_id:str,body:document_building.Request):
    doc=completion_revision(project_id,body.revision)
    draft=document_building.save(doc,body.recipe)
    return document_building.build(draft)


@app.get('/api/projects/{project_id}/building/drawing-audit')
def get_drawing_audit(project_id:str):
    doc=store.get(project_id)
    saved=(doc.reconstruction or {}).get('document_recipe')
    if not saved:raise ValueError('Projekt nemá dokumentový recept.')
    from .drawing_stairs import audit
    recipe=document_building.Recipe.model_validate(saved['parameters'])
    result=dict(project_id=doc.id,revision=doc.revision,**audit(recipe),floor_reviews=[r.model_dump() for r in recipe.floor_reviews])
    try:document_building.prepare(doc,recipe)
    except ValueError as exc:
        result['issues'].append(dict(code='source_binding_conflict',note=str(exc)));result['complete']=False
    result['own_feature_residuals']=[]
    from .physical_integrity import gate
    result['quality_gate']=gate(doc)
    result['plan_comparisons']=[dict(sheet_id=s.id,page=s.page,story=s.story,
        svg_url=f'/api/projects/{doc.id}/building/plan-comparison/{s.id}/svg') for s in recipe.sheets]
    if doc.site_context and site_context.state(doc)['current']:
        result['own_feature_residuals']=site_context.scene_data(doc).get('own_feature_residuals',[])
    return result


@app.get('/api/projects/{project_id}/building/plan-comparison/{sheet_id}')
def get_document_plan_comparison(project_id:str,sheet_id:str):
    from .drawing_comparison import comparison
    doc=store.get(project_id)
    if not (doc.reconstruction or {}).get('document_recipe'):raise ValueError('Projekt nemá dokumentový recept.')
    return dict(**comparison(doc,sheet_id),svg_url=f'/api/projects/{doc.id}/building/plan-comparison/{sheet_id}/svg')


@app.get('/api/projects/{project_id}/building/quality-gate')
def get_document_quality_gate(project_id:str):
    from .physical_integrity import gate
    return gate(store.get(project_id))


@app.get('/api/projects/{project_id}/building/plan-comparison/{sheet_id}/svg')
def get_document_plan_overlay(project_id:str,sheet_id:str):
    from .drawing_comparison import comparison,svg
    doc=store.get(project_id);info=comparison(doc,sheet_id)
    record,path=evidence_path(project_id,info['asset_id'])
    return Response(svg(doc,sheet_id,evidence_tools.preview(path,info['page'])),media_type='image/svg+xml',
        headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})


@app.post('/api/projects/{project_id}/building/document-recipe/apply')
def apply_document_building(project_id:str,body:document_building.Request):
    doc=completion_revision(project_id,body.revision)
    draft=document_building.save(doc,body.recipe)
    draft.building=document_building.build(draft)
    return store.save(draft,expected=body.revision,actor=body.recipe.reviewed_by,
                      description='Rekonstrukce z kalibrovaných půdorysů · bloky, příčky, otvory a zastřešení · neschválený návrh')


@app.post('/api/projects/{project_id}/building/photo-bindings')
def bind_building_photos(project_id:str,body:PhotoBindingsRequest):
    doc=completion_revision(project_id,body.revision)
    draft=building_completion.bind_photos(doc,[b.model_dump() for b in body.bindings])
    return store.save(draft,expected=body.revision,description='Přiřazení fotografií k částem budovy · vyžaduje nové AI posouzení')


@app.get('/api/projects/{project_id}/photo-evidence')
def get_photo_evidence(project_id:str):
    return photo_evidence.state(store.get(project_id))


@app.post('/api/projects/{project_id}/photo-evidence')
def edit_photo_evidence(project_id:str,body:photo_evidence.Change,with_state:bool=False):
    doc=completion_revision(project_id,body.revision)
    saved=store.save(photo_evidence.change(doc,body),expected=body.revision,actor='photo-evidence',description='Fotografie · přiřazení konkrétního prvku a oblasti snímku')
    return dict(document=saved,state=photo_evidence.state(saved)) if with_state else saved


@app.get('/api/projects/{project_id}/actual-state')
def get_actual_state(project_id:str):
    doc=store.get(project_id)
    return dict(project_id=project_id,revision=doc.revision,**actual_state.state(doc),record_schema=actual_state.Record.model_json_schema())


@app.post('/api/projects/{project_id}/actual-state')
def record_actual_state(project_id:str,body:actual_state.Record):
    with intake_agent._lock:
        doc=completion_revision(project_id,body.revision)
        draft=actual_state.record(doc,body,store.get_job(body.job_id))
        saved=store.save(draft,expected=doc.revision,actor='photo-evidence',description='Reálný stav · kontrola fotografií, opravy a dohledatelné odhady AI')
    return dict(project_id=saved.id,revision=saved.revision,**actual_state.state(saved))


@app.post('/api/projects/{project_id}/building/recipe')
def save_building_recipe(project_id:str,body:CompletionRecipeRequest):
    doc=completion_revision(project_id,body.revision)
    for d in body.decisions:
        if any(m.asset_id not in d.source_ids for m in d.marks):raise ValueError('Označení fotografie musí patřit ke zdrojům rozhodnutí.')
    draft=building_completion.save_recipe(doc,body.parameters.model_dump(),[d.model_dump() for d in body.decisions],body.reviewed_by)
    return store.save(draft,expected=body.revision,actor=body.reviewed_by,description='Návrh doplnění po vizuálním posouzení fotografií · neověřené rozměry označené')


@app.post('/api/projects/{project_id}/building/preview')
def preview_building(project_id:str,body:Revision):
    return building_completion.build(completion_revision(project_id,body.revision))


@app.post('/api/projects/{project_id}/building/apply')
def apply_building(project_id:str,body:Revision):
    doc=completion_revision(project_id,body.revision)
    doc.building=building_completion.build(doc)
    return store.save(doc,expected=body.revision,description='Doplněný stavební návrh · stropy, přímá schodiště, fasády a šikmá střecha')


@app.get('/api/projects/{project_id}/building/replay')
def export_building_replay(project_id:str):
    doc=store.get(project_id);root=store.DATA/'exports';root.mkdir(exist_ok=True)
    path=root/f'{doc.id}-replay-r{doc.revision}.zip';replay.export_bundle(doc,path)
    return FileResponse(path,filename=f'rebuild-replay-r{doc.revision}.zip')


@app.get('/api/projects/{project_id}/building/{format}')
def export_completed_building(project_id:str,format:Literal['obj','ifc']):
    doc=store.get(project_id)
    if not building_completion.status(doc)['building_current']:raise ValueError('Nejprve přegenerujte aktuální stavební návrh.')
    root=store.DATA/'exports';root.mkdir(exist_ok=True);path=root/f'{doc.id}-completed-r{doc.revision}.{format}'
    if format=='obj':building_completion.write_obj(doc.building,path)
    else:building_completion.write_ifc(doc,path)
    return FileResponse(path,filename=f'building-draft-r{doc.revision}.{format}')


class ZoningRequest(Model):
    revision: int
    snap_m: float = Field(default=.15,ge=.02,le=.25)
    min_area_m2: float = Field(default=.8,ge=.25,le=10)
    max_door_gap_m: float = Field(default=1.2,ge=.25,le=1.5)
    infer_doorways: bool = True
    boundary_decisions: dict[str,Literal['unverified','wall','air','omit']] = Field(default_factory=dict,max_length=100)
    plan_merges: list[dict] = Field(default_factory=list,max_length=30)
    plan_labels: list[dict] = Field(default_factory=list,max_length=60)
    plan_source_id: str | None = None
    document_storey_frames: dict[str,thermal_zoning.StoreyFrame] = Field(default_factory=dict,max_length=100)


class PlanRepairRequest(Model):
    revision: int
    parameters: dict


@app.get('/api/projects/{project_id}/plan-repair')
def get_plan_repair(project_id:str):
    doc=store.get(project_id)
    return dict(revision=doc.revision,current=plan_repair.current(doc),repair=doc.plan_repair)


@app.post('/api/projects/{project_id}/plan-repair/preview')
def preview_plan_repair(project_id:str,body:PlanRepairRequest):
    return plan_repair.preview(completion_revision(project_id,body.revision),body.parameters)


@app.post('/api/projects/{project_id}/plan-repair/apply')
def apply_plan_repair(project_id:str,body:PlanRepairRequest):
    result=plan_repair.preview(completion_revision(project_id,body.revision),body.parameters)
    return store.save(Document.model_validate(result['preview_document']),expected=body.revision,actor='plan-repair',description='Potvrzený půdorys + scan · kosé stupně · střední roviny stropů · tepelné zóny a zemina/soused')


@app.get('/api/projects/{project_id}/thermal-zoning')
def get_thermal_zoning(project_id:str):
    return thermal_zoning.state(store.get(project_id))


class RoofRequest(Model):
    revision: int
    attic_boundary: Literal['unverified','effective-roof'] = 'unverified'


@app.get('/api/projects/{project_id}/thermal-roof')
def get_thermal_roof(project_id:str):
    doc=store.get(project_id)
    return dict(profile=doc.thermal_roof,current=roof_geometry.current(doc))


@app.post('/api/projects/{project_id}/thermal-roof/preview')
def preview_thermal_roof(project_id:str,body:RoofRequest):
    return roof_geometry.proposal(completion_revision(project_id,body.revision),body.attic_boundary)


@app.post('/api/projects/{project_id}/thermal-roof/apply')
def apply_thermal_roof(project_id:str,body:RoofRequest):
    source=completion_revision(project_id,body.revision)
    doc=Document.model_validate(roof_geometry.proposal(source,body.attic_boundary)['preview_document'])
    # The roof changes the shading envelope. Recompile the cached surroundings
    # with exactly the saved control points and vertical datum, without fetching.
    if source.site_context and site_context.state(source)['current']:
        c=source.site_context;r=c['registration']
        proposal=site_context.preview(doc,c['bundle_id'],c['target_id'],r['front_edge'],r['source_points'],r['target_points_sjtsk'],r['vertical_offset_bpv_m'])
        doc=site_context.apply(doc,proposal)
    return store.save(doc,expected=body.revision,description='Symetrická sedlová střecha ze šikmých hran scanu · zachovaný rovný strop podkroví a zdrojové stěny')


@app.post('/api/projects/{project_id}/thermal-zoning/preview')
def preview_thermal_zoning(project_id:str,body:ZoningRequest):
    return thermal_zoning.preview(completion_revision(project_id,body.revision),**body.model_dump(exclude={'revision'}))


@app.post('/api/projects/{project_id}/thermal-zoning/apply')
def apply_thermal_zoning(project_id:str,body:ZoningRequest):
    result=thermal_zoning.preview(completion_revision(project_id,body.revision),**body.model_dump(exclude={'revision'}))
    if result['report']['unresolved_openings'] and intake_agent.active_penb_preparation(project_id):
        raise ValueError('Příprava PENB může uložit pouze zónování s přiřazenými otvory. Podrobnosti jsou v náhledu.')
    return store.save(Document.model_validate(result['preview_document']),expected=body.revision,description=f'Rozdělení podle příček · {len(result["zones"])} pracovních tepelných zón · zdrojové scany zachované')


@app.post('/api/projects/{project_id}/thermal-zoning/reset')
def reset_thermal_zoning(project_id:str,body:Revision):
    doc=completion_revision(project_id,body.revision)
    if (doc.zoning or {}).get('kind')==scan_thermal.VERSION:doc.building=doc.zoning['source_building']
    doc.thermal_zones=None;doc.zoning=None
    return store.save(doc,expected=body.revision,description='Návrat k agregovaným tepelným zónám zdrojových scanů')


@app.post('/api/projects/{project_id}/thermal-zoning/merge-preview')
def preview_zone_merge(project_id:str,body:zone_editing.Request):
    doc=completion_revision(project_id,body.revision);draft=zone_editing.merge(doc,body.zone_ids,body.name,body.reason,body.preserve_level_parts)
    return dict(zones=[r.model_dump() for r in draft.thermal_zones],labels=thermal_zoning.state(draft)['labels'],groups=draft.zoning['merge_groups'],composite_zones=draft.zoning.get('composite_zones',[]),validation=validate(draft))


@app.post('/api/projects/{project_id}/thermal-zoning/merge')
def merge_zones(project_id:str,body:zone_editing.Request):
    doc=completion_revision(project_id,body.revision)
    return store.save(zone_editing.merge(doc,body.zone_ids,body.name,body.reason,body.preserve_level_parts),expected=body.revision,description='Sloučení tepelných zón · '+body.reason)


@app.post('/api/projects/{project_id}/thermal-zoning/unmerge')
def unmerge_zones(project_id:str,body:zone_editing.SplitRequest):
    return store.save(zone_editing.split(completion_revision(project_id,body.revision),body.zone_id),expected=body.revision,description='Obnovení původního členění sloučené tepelné zóny')


class ContextLoad(Model):
    revision: int
    latitude: float = Field(ge=48,le=52)
    longitude: float = Field(ge=12,le=19)
    radius_m: float = Field(default=150,ge=30,le=250)


class ContextGroundAnchor(Model):
    point: tuple[float,float,float]
    sample_point: tuple[float,float]
    note: str = Field(min_length=10,max_length=2000)


class ContextAlignment(Model):
    revision: int
    bundle_id: str
    target_id: str
    front_edge: int = Field(default=0,ge=0,le=3)
    source_points: list[tuple[float,float]] | None = Field(default=None,min_length=3,max_length=20)
    target_points: list[tuple[float,float]] | None = Field(default=None,min_length=3,max_length=20)
    vertical_offset: float | None = Field(default=None,ge=0,le=1600)
    ground_anchor: ContextGroundAnchor | None = None


@app.get('/api/projects/{project_id}/context')
def get_context(project_id:str):
    return site_context.state(store.get(project_id))


@app.post('/api/projects/{project_id}/context/load')
def load_context(project_id:str,body:ContextLoad):
    doc=completion_revision(project_id,body.revision);pending(project_id,'map-context')
    job=store.new_job(project_id,'map-context',doc.revision)
    POOL.submit(site_context.worker,job,body.latitude,body.longitude,body.radius_m)
    return job


@app.get('/api/context/bundles/{bundle_id}')
def context_bundle(bundle_id:str):
    _,meta,buildings=site_context.bundle(bundle_id)
    return dict(manifest=meta,buildings=buildings)


@app.get('/api/context/bundles/{bundle_id}/ortho.png')
def context_ortho(bundle_id:str):
    out,meta,_=site_context.bundle(bundle_id)
    if site_context.sha(out/'ortho.png')!=meta['files_sha256']['ortho.png']:raise ValueError('Ortofoto neodpovídá hashi.')
    return FileResponse(out/'ortho.png',media_type='image/png')


@app.post('/api/projects/{project_id}/context/preview')
def preview_context(project_id:str,body:ContextAlignment):
    doc=completion_revision(project_id,body.revision)
    return site_context.preview(doc,**body.model_dump(exclude={'revision'}))


@app.post('/api/projects/{project_id}/context/apply')
def apply_context(project_id:str,body:ContextAlignment):
    doc=completion_revision(project_id,body.revision)
    proposal=site_context.preview(doc,**body.model_dump(exclude={'revision'}))
    return store.save(site_context.apply(doc,proposal),expected=body.revision,description='ČÚZK okolí · pracovní rigidní zarovnání, sousedé, terén a stínění')


@app.get('/api/projects/{project_id}/context/scene')
def context_scene(project_id:str):
    return site_context.scene_data(store.get(project_id))


@app.get('/api/projects/{project_id}/context/sun')
def context_sun(project_id:str,date:str='2026-10-15',hour:float=14):
    if not 0<=hour<24:raise ValueError('Čas musí být v rozsahu 0–24 h.')
    return site_context.sun(store.get(project_id),date,hour)


@app.get('/api/projects/{project_id}/context/shade')
def context_shade(project_id:str,date:str='2026-10-15',hour:float=14,canopy:bool=True,neighbors:bool=True,terrain:bool=True):
    if not 0<=hour<24:raise ValueError('Čas musí být v rozsahu 0–24 h.')
    return site_context.shade(store.get(project_id),date,hour,canopy,neighbors,terrain)


@app.get('/api/projects/{project_id}/context/package')
def context_package(project_id:str):
    doc=store.get(project_id);out=store.DATA/'exports';out.mkdir(exist_ok=True)
    path=out/f'{doc.id}-context-r{doc.revision}.zip';site_context.export_bundle(doc,path)
    return FileResponse(path,filename=f'rebuild-context-r{doc.revision}.zip')


def investigation_result(project_id):
    return investigation.analyze(store.get(project_id),investigation.read_state(project_id),local_sources.live_datasets(project_id))


@app.get('/api/projects/{project_id}/investigation')
def get_investigation(project_id:str):
    return investigation_result(project_id)


@app.get('/api/investigation/schema')
def investigation_schema():
    return dict(metrics=investigation.METRICS,import_schema=investigation.ImportRequest.model_json_schema(),
                connection_schema=local_sources.Connection.model_json_schema(),config_schema=investigation.Configuration.model_json_schema())


@app.post('/api/projects/{project_id}/investigation/uploads')
async def upload_measurements(project_id:str,file:UploadFile=File(...)):
    raw=await file.read(investigation.MAX_BYTES+1)
    return await run_in_threadpool(investigation.upload,project_id,file.filename or 'measurements.csv',raw)


@app.get('/api/projects/{project_id}/investigation/uploads/{upload_id}')
def measurement_preview(project_id:str,upload_id:str):
    return investigation.upload_meta(project_id,upload_id)


@app.get('/api/projects/{project_id}/investigation/uploads/{upload_id}/original')
def measurement_original(project_id:str,upload_id:str):
    meta=investigation.upload_meta(project_id,upload_id)
    return FileResponse(investigation.directory(project_id)/upload_id/('original'+meta['suffix']),filename=meta['filename'])


@app.get('/api/projects/{project_id}/investigation/uploads/{upload_id}/page/{page}')
def invoice_page(project_id:str,upload_id:str,page:int):
    import fitz
    meta=investigation.upload_meta(project_id,upload_id)
    if meta['kind']!='invoice' or not 1<=page<=len(meta['pages']):raise ValueError('Neplatná strana faktury.')
    with fitz.open(investigation.directory(project_id)/upload_id/'original.pdf') as pdf:
        source=pdf[page-1];scale=min(2,1800/max(source.rect.width,source.rect.height));pixels=source.get_pixmap(matrix=fitz.Matrix(scale,scale))
        return Response(pixels.tobytes('png'),media_type='image/png')


@app.post('/api/projects/{project_id}/investigation/import')
def import_measurements(project_id:str,body:investigation.ImportRequest):
    investigation.import_series(project_id,body)
    return investigation_result(project_id)


class InvoiceConfirmation(Model):
    version:int=Field(ge=0)
    upload_id:str
    start:str
    end:str
    metric:str
    value:float=Field(gt=0)
    unit:Literal['kWh','MWh','m3']
    note:str=Field(min_length=3,max_length=4000)
    page:int=Field(default=1,ge=1)


@app.post('/api/projects/{project_id}/investigation/invoice')
def confirm_invoice(project_id:str,body:InvoiceConfirmation):
    investigation.import_invoice(project_id,body.version,body.upload_id,body.start,body.end,body.metric,body.value,body.unit,body.note,body.page)
    return investigation_result(project_id)


class InvestigationConfig(Model):
    version:int=Field(ge=0)
    config:investigation.Configuration


@app.post('/api/projects/{project_id}/investigation/configure')
def configure_investigation(project_id:str,body:InvestigationConfig):
    investigation.configure(project_id,body.version,body.config)
    return investigation_result(project_id)


@app.post('/api/projects/{project_id}/investigation/decision')
def record_investigation_decision(project_id:str,body:investigation.Decision):
    investigation.decide(project_id,body)
    return investigation_result(project_id)


@app.get('/api/projects/{project_id}/investigation/package')
def investigation_package(project_id:str):
    live=local_sources.live_datasets(project_id)
    result=investigation.analyze(store.get(project_id),investigation.read_state(project_id),live)
    return FileResponse(investigation.export(project_id,result,live),filename='rebuild-mereni-a-odhalovani.zip')


@app.get('/api/investigation/template.csv')
def measurement_template():
    return Response('timestamp_end,heat_kwh,outdoor_c,room_c,heating_on,window_open\r\n',media_type='text/csv',headers={'Content-Disposition':'attachment; filename="rebuild-mereni-sablona.csv"'})


@app.get('/api/projects/{project_id}/investigation/connections')
def list_local_connections(project_id:str):
    return local_sources.listing(project_id)


@app.post('/api/projects/{project_id}/investigation/connections')
def configure_local_connection(project_id:str,body:local_sources.Connection):
    return local_sources.configure(project_id,body)


@app.post('/api/investigation/discover')
def discover_local_units():
    return local_sources.discover()


def source_request(fn,*args):
    try:return fn(*args)
    except (KeyError,ValueError):raise
    except Exception as exc:raise ValueError('Čtení lokálního API se nezdařilo. Ověřte síť, dostupnost, certifikát a přístupové údaje; sběr nic neovládá.') from None


@app.get('/api/projects/{project_id}/investigation/connections/{connection_id}/entities')
def connection_entities(project_id:str,connection_id:str):
    return source_request(local_sources.catalog,project_id,connection_id)


@app.post('/api/projects/{project_id}/investigation/connections/{connection_id}/poll')
def poll_connection(project_id:str,connection_id:str):
    return source_request(local_sources.poll,project_id,connection_id)


class HistoryPeriod(Model):
    start:str
    end:str


@app.post('/api/projects/{project_id}/investigation/connections/{connection_id}/history')
def import_connection_history(project_id:str,connection_id:str,body:HistoryPeriod):
    return source_request(local_sources.history,project_id,connection_id,body.start,body.end)


@app.get('/api/penb/requirements')
def penb_requirements():
    return penb.requirements()


@app.get('/api/penb/schema')
def penb_schema():
    return penb.schema()


@app.get('/api/penb/normative')
def penb_native_capabilities():
    return {**penb_normative.capabilities(),'normative_climate':penb_climate.catalogue(),
        'compliance':penb_compliance.register(),
        'epb_research':dict(available=True,can_run_before_norms=True,url='/api/penb/epb',
            scope='Citelná zóna, deska na zemině a samostatné výzkumné rozšíření na propojené místnosti se společnými příčkami; ne úplný PENB.')}


@app.get('/api/penb/functional-inventory')
def penb_functional_inventory():
    from .penb_functional_inventory import inspect
    return inspect()


@app.get('/api/penb/compliance')
def penb_compliance_register():
    return penb_compliance.register()


@app.get('/api/penb/construction-schema')
def penb_construction_schema():
    return penb_constructions.schema()


@app.post('/api/penb/construction')
def penb_construction(body:penb_constructions.Assembly):
    return penb_constructions.calculate(body)


@app.post('/api/penb/capacity')
def penb_construction_capacity(body:penb_capacity.Capacity):
    return penb_capacity.calculate(body)


@app.get('/api/penb/enex')
def penb_enex_status():
    return penb_document.enex_status()


@app.post('/api/penb/enex/validate-local-xsd')
def penb_enex_validate_local_xsd(body: penb_enex.LocalValidationRequest):
    try:
        return body.validate_bundle()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post('/api/penb/vendor-transfer-proxy')
def penb_vendor_transfer_proxy(body:dict):
    from . import penb_vendor_transfer
    try:return penb_vendor_transfer.calculate(body)
    except ValueError as exc:raise HTTPException(status_code=422,detail=str(exc))


@app.post('/api/penb/heat-pump-seasonal')
def penb_seasonal_heat_pump(body:dict):
    from . import penb_heat_pump_seasonal
    try:return penb_heat_pump_seasonal.calculate(body)
    except ValueError as exc:raise HTTPException(status_code=422,detail=str(exc))


@app.get('/api/penb/epb')
def epb_catalogue():
    return epb_workbench.catalogue()


@app.post('/api/penb/alternative')
def penb_alternative(body:penb_measures.Alternative):
    return penb_measures.calculate(body)


from . import penb_variant_comparison

@app.get('/api/penb/variants/schema')
def penb_variant_schema():
    return penb_variant_comparison.contract()


@app.post('/api/penb/variants/compare')
def penb_compare_variants(body:penb_variant_comparison.Request):
    return penb_variant_comparison.calculate(body)


@app.get('/api/penb/assessment-schema')
def working_penb_schema():
    return working_penb.schema()


@app.get('/api/penb/daylight/schema')
def penb_daylight_schema():
    return dict(method=penb_daylight_project.METHOD,input=penb_daylight_project.Request.model_json_schema(),
        context=penb_daylight_jobs.ContextRequest.model_json_schema(),
        context_endpoint='/api/projects/{project_id}/penb/daylight/context',
        run_endpoint='/api/projects/{project_id}/penb/daylight/prepare',
        output='Configuration with source-bound actual/reference FDS/FDC, native hourly illuminance and integrity receipt.',
        computation='Local native Radiance; bounded background source-preparation job; no project mutation.',can_issue=False)


@app.post('/api/projects/{project_id}/penb/daylight/context')
def penb_daylight_context(project_id:str,body:penb_daylight_jobs.ContextRequest):
    doc=completion_revision(project_id,body.revision);source_data.require_ready(doc)
    return penb_daylight_geometry.context(doc)


@app.post('/api/projects/{project_id}/penb/daylight/prepare')
def prepare_penb_daylight(project_id:str,body:penb_daylight_project.Request):
    with penb_alternative_jobs.launch_lock(project_id):
        doc=completion_revision(project_id,body.revision);source_data.require_ready(doc)
        if penb_alternative_jobs.active_jobs(project_id):raise ValueError('Výpočet/příprava PENB tohoto projektu již běží.')
        if penb_daylight_geometry.context(doc)['geometry_source_sha256']!=body.source_geometry_sha256:
            raise ValueError('Náhled fyzické geometrie denního osvětlení není aktuální.')
        job=store.new_job(project_id,penb_daylight_jobs.KIND,doc.revision)
        job['source_implementation']=penb_daylight_jobs.implementation();store.put_job(job)
        POOL.submit(penb_daylight_jobs.worker,job,doc,body)
        return job


@app.get('/api/projects/{project_id}/penb/daylight/files/{job_id}/{filename}')
def penb_daylight_file(project_id:str,job_id:str,filename:str):
    path=penb_daylight_jobs.download(project_id,job_id,filename)
    return FileResponse(path,filename=path.name)


@app.get('/api/penb/numerical-ground/context-schema')
def penb_numerical_ground_context_schema():
    return dict(input=penb_ground_numerical_domain.ContextRequest.model_json_schema(),
        endpoint='/api/projects/{project_id}/penb/numerical-ground/prepare',
        purpose='Prepare current physical source hashes before supplying complete numerical ground packages; read-only, no annual simulation.',
        source_claims_are_not_normative_acceptance=True,can_issue=False)


@app.post('/api/projects/{project_id}/penb/numerical-ground/prepare')
def prepare_penb_numerical_ground_context(project_id:str,body:penb_ground_numerical_domain.ContextRequest):
    from .penb_assessment_models import Assessment
    doc=completion_revision(project_id,body.revision)
    configuration=Assessment.model_validate(body.base_configuration)
    return penb_ground_numerical_domain.prepare_contexts(doc,configuration,body.domains_by_role)


@app.get('/api/penb/bridge-coupling/schema')
def penb_bridge_coupling_schema():
    return dict(context_input=penb_bridge_coupling_project.ContextRequest.model_json_schema(),
        prepare_input=penb_bridge_coupling_project.PrepareRequest.model_json_schema(),
        simulate_input=penb_bridge_coupling_project.SimulateRequest.model_json_schema(),
        context_endpoint='/api/projects/{project_id}/penb/bridge-coupling/context',
        prepare_endpoint='/api/projects/{project_id}/penb/bridge-coupling/prepare',
        simulate_endpoint='/api/projects/{project_id}/penb/bridge-coupling/simulate',
        main_assessment_integrated=False, can_issue=False)


@app.post('/api/projects/{project_id}/penb/bridge-coupling/context')
def penb_bridge_coupling_context(project_id:str,body:penb_bridge_coupling_project.ContextRequest):
    return penb_bridge_coupling_project.context(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/penb/bridge-coupling/prepare')
def prepare_penb_bridge_coupling(project_id:str,body:penb_bridge_coupling_project.PrepareRequest):
    return penb_bridge_coupling_project.prepare(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/penb/bridge-coupling/simulate')
def simulate_penb_bridge_coupling(project_id:str,body:penb_bridge_coupling_project.SimulateRequest):
    document=completion_revision(project_id,body.revision)
    try:
        return penb_bridge_coupling_project.simulate(document,body)
    except ArithmeticError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get('/api/penb/unheated-basement/schema')
def penb_unheated_basement_schema():
    return dict(input=penb_ground_unheated_basement.Request.model_json_schema(),
        endpoint='/api/projects/{project_id}/penb/unheated-basement/prepare',
        source_scope='Whole source-defined ISO13370 7.4 unheated basement, represented once below an assessed ceiling; role-specific Uub/C4/H8/F1/F2 and standardized-soil values.',
        annual_solver_calls=0,numerical_field_solver_calls=0,can_issue=False)


@app.post('/api/projects/{project_id}/penb/unheated-basement/prepare')
def prepare_penb_unheated_basement(project_id:str,body:penb_ground_unheated_basement.Request):
    from .penb_assessment_models import Assessment
    doc=completion_revision(project_id,body.revision)
    return penb_ground_unheated_basement.prepare(doc,Assessment.model_validate(body.base_configuration),body.basements)


@app.get('/api/penb/pipeline/schema')
def penb_pipeline_schema():
    return penb_pipeline.schema()


@app.get('/api/projects/{project_id}/penb/pipeline')
def penb_pipeline_state(project_id:str):
    return penb_pipeline.state(store.get(project_id))


from . import penb_measures_proposals

@app.post('/api/projects/{project_id}/penb/measures-proposals')
def record_penb_measures_proposal(project_id:str,body:penb_measures_proposals.Request):
    return penb_measures_proposals.record(project_id,body)


from . import penb_alternative_intake

@app.get('/api/penb/alternative-studies/schema')
def penb_alternative_study_schema():
    return penb_alternative_intake.schema()


@app.post('/api/projects/{project_id}/penb/alternative-studies')
def record_penb_alternative_study(project_id:str,body:penb_alternative_intake.Request):
    return penb_alternative_intake.record(project_id,body)


@app.post('/api/projects/{project_id}/penb/alternative-studies/preview')
def preview_penb_alternative_study(project_id:str,body:penb_alternative_intake.PreviewRequest):
    return penb_alternative_intake.preview(project_id,body)


from . import penb_h_study_registration,penb_recommendation_factory

@app.get('/api/penb/h-document/schema')
def get_penb_h_document_schema():
    return penb_h_study_registration.schema()


@app.post('/api/projects/{project_id}/penb/h-document/source-inputs')
def record_penb_h_document_source_input(project_id:str,body:penb_h_study_registration.Request):
    with penb_alternative_jobs.launch_lock(project_id):
        return penb_h_study_registration.record(project_id,body)


@app.post('/api/projects/{project_id}/penb/h-document/recommendation-preview')
def preview_penb_h_recommendation(project_id:str,body:penb_recommendation_factory.ProposalRequest):
    return penb_recommendation_factory.propose(project_id,body)


from . import penb_alternative_study, penb_alternative_jobs

@app.get('/api/penb/alternative-studies/calculation-schema')
def penb_alternative_calculation_schema():
    return penb_alternative_jobs.schema()


@app.post('/api/projects/{project_id}/penb/alternative-studies/calculation-preview')
def preview_penb_alternative_calculation(project_id:str,body:penb_alternative_study.PreviewRequest):
    completion_revision(project_id,body.revision)
    return penb_alternative_study.preview(project_id,body)


@app.post('/api/projects/{project_id}/penb/alternative-studies/run')
def run_penb_alternative_study(project_id:str,body:penb_alternative_study.RunRequest):
    with penb_alternative_jobs.launch_lock(project_id):
        doc=completion_revision(project_id,body.revision)
        source_data.require_ready(doc)
        if penb_alternative_jobs.active_jobs(project_id):
            raise ValueError('Výpočet PENB tohoto projektu již běží.')
        inspected=penb_alternative_study.preview(project_id,body)
        if inspected['preview_sha256']!=body.preview_sha256:
            raise ValueError('Náhled alternativ H není aktuální.')
        if not inspected['ready_to_calculate']:
            raise ValueError('Doplňte konkrétní blokace přípravy alternativ H.')
        job=store.new_job(project_id,penb_alternative_jobs.KIND,doc.revision)
        job['source_request']=body.model_dump(mode='json');store.put_job(job)
        POOL.submit(penb_alternative_jobs.worker,job,body)
        return job


@app.get('/api/projects/{project_id}/penb/alternative-studies/runs')
def penb_alternative_study_runs(project_id:str):
    return penb_alternative_jobs.state(project_id)


@app.get('/api/projects/{project_id}/penb/alternative-studies/files/{job_id}/{filename}')
def penb_alternative_study_file(project_id:str,job_id:str,filename:str):
    path=penb_alternative_jobs.download(project_id,job_id,filename)
    return FileResponse(path,filename=path.name)


@app.post('/api/projects/{project_id}/penb/pipeline/preview')
def penb_pipeline_preview(project_id:str,body:penb_pipeline.Request):
    return penb_pipeline.preview(completion_revision(project_id,body.revision),body)


from . import penb_active_intake

@app.post('/api/projects/{project_id}/penb/pipeline/prepare-active-inputs')
def prepare_penb_active_inputs(project_id:str,body:penb_active_intake.Request):
    return penb_active_intake.prepare(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/penb/pipeline/run')
def penb_pipeline_run(project_id:str,body:penb_pipeline.RunRequest):
    with penb_alternative_jobs.launch_lock(project_id),intake_agent._lock:
        doc=completion_revision(project_id,body.revision)
        if intake_agent.active_penb_preparation(project_id):
            raise ValueError('Počkejte na dokončení přípravy výpočtového zadání PENB.')
        source_data.require_ready(doc)
        if penb_alternative_jobs.active_jobs(project_id):
            raise ValueError('Výpočet PENB tohoto projektu již běží.')
        inspected=penb_pipeline.preview(doc,body)
        if inspected['preview_sha256']!=body.preview_sha256:raise ValueError('Náhled pipeline není aktuální.')
        if not inspected['ready_to_calculate']:raise ValueError('Pipeline vyžaduje doplnění konkrétních podkladů z náhledu.')
        return enqueue_penb_pipeline(doc,body,inspected)


def enqueue_penb_pipeline(doc,body,inspected,*,from_intake=False):
    job=store.new_job(doc.id,'penb-pipeline',doc.revision)
    if from_intake:
        job['intake_wizard']=True
        job['started_at']=store.now()
        store.put_job(job)
    POOL.submit(penb_pipeline.worker,job,doc,body,inspected)
    return job


@app.post('/api/projects/{project_id}/intake-flow/generate-penb')
def generate_intake_penb(project_id:str,body:intake_penb.GenerateRequest):
    with penb_alternative_jobs.launch_lock(project_id),intake_agent._lock:
        doc=completion_revision(project_id,body.revision)
        if penb_alternative_jobs.active_jobs(project_id) or any(
                job['status'] in ('queued','running') for job in store.jobs(project_id,omit_penb_results=True)):
            raise ValueError('V projektu už běží úloha.')
        state=intake_flow.state(doc)['calculation']
        if not state['ready'] or state['preview_sha256']!=body.preview_sha256:
            raise ValueError('Zadání PENB se změnilo. Pokračujte v přípravě podle aktuální kontroly.')
        request=intake_penb.pipeline_request(doc)
        run=penb_pipeline.RunRequest(**request.model_dump(),preview_sha256=body.preview_sha256)
        inspected=penb_pipeline.preview(doc,run)
        if (not inspected['ready_to_calculate'] or inspected['document_questions']
                or inspected['preview_sha256']!=body.preview_sha256):
            raise ValueError('Výpočtové zadání vyžaduje novou kontrolu v průvodci.')
        completion_revision(project_id,body.revision)
        return enqueue_penb_pipeline(doc,run,inspected,from_intake=True)


@app.get('/api/projects/{project_id}/penb/pipeline/files/{job_id}/{filename}')
def penb_pipeline_file(project_id:str,job_id:str,filename:str):
    store.get(project_id);job=store.get_job(job_id)
    if job['project_id']!=project_id or job['kind']!='penb-pipeline' or job['status']!='complete':raise KeyError('Dokončená pipeline neexistuje.')
    dest=store.DATA/'penb-pipeline'/project_id/job_id
    manifest=json.loads((dest/'manifest.json').read_text())
    if filename not in set(manifest['files'])|{'manifest.json','replay.zip'}:raise KeyError('Soubor pipeline neexistuje.')
    return FileResponse(dest/filename,filename=filename)


@app.post('/api/projects/{project_id}/penb/pipeline/{job_id}/validate-enex-xsd')
def penb_pipeline_validate_enex_xsd(project_id: str, job_id: str, body: penb_enex.LocalSchemaBundle):
    store.get(project_id)
    job = store.get_job(job_id)
    if job['project_id'] != project_id or job['kind'] != 'penb-pipeline' or job['status'] != 'complete':
        raise KeyError('Dokončená pipeline neexistuje.')
    directory = store.DATA / 'penb-pipeline' / project_id / job_id
    filename = 'enex-draft.xml'
    if not (directory / 'manifest.json').is_file() or not (directory / filename).is_file():
        raise KeyError('Dokončený výpočet neobsahuje soubor ENEX s manifestem.')
    manifest = json.loads((directory / 'manifest.json').read_text())
    expected = manifest['files'].get(filename)
    if expected is None:
        raise KeyError('Dokončený výpočet neobsahuje soubor ENEX.')
    xml = (directory / filename).read_bytes()
    if hashlib.sha256(xml).hexdigest() != expected:
        raise ValueError('Soubor ENEX se liší od otisku v manifestu výpočtu.')
    return dict(body.validate_xml(xml), project_id=project_id, job_id=job_id,
                pipeline_export_sha256=expected)


@app.get('/api/projects/{project_id}/penb/pipeline/{job_id}/enex-package')
def penb_pipeline_local_enex_package(project_id:str,job_id:str):
    from . import penb_enex_package
    store.get(project_id);job=store.get_job(job_id)
    if job['project_id']!=project_id or job['kind']!='penb-pipeline' or job['status']!='complete':
        raise KeyError('Dokončená pipeline neexistuje.')
    root=(store.DATA/'penb-pipeline').resolve()
    directory=(root/project_id/job_id).resolve()
    if not directory.is_relative_to(root):raise ValueError('Export nesmí opustit adresář výpočtu.')
    manifest=json.loads((directory/'manifest.json').read_bytes());files={}
    for name in ('enex-draft.xml','enex-export-audit.json'):
        data=(directory/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=manifest['files'].get(name):
            raise ValueError('Bajty ENEX nebo auditu se liší od manifestu výpočtu.')
        files[name]=data
    package,_=penb_enex_package.build(files['enex-draft.xml'],json.loads(files['enex-export-audit.json']))
    return Response(package,media_type='application/zip',
        headers={'Content-Disposition':'attachment; filename="enex-local-package.zip"'})


@app.get('/api/projects/{project_id}/penb/assessment')
def working_penb_state(project_id:str):
    return working_penb.state(store.get(project_id))


@app.post('/api/projects/{project_id}/penb/assessment/preview')
def working_penb_preview(project_id:str,body:WorkingPenbPreview):
    return working_penb.preview(completion_revision(project_id,body.revision),body)


@app.post('/api/projects/{project_id}/penb/cold-store-floor/hourly')
def working_penb_cold_store_floor_hourly(project_id:str,body:WorkingPenbPreview,
        role:Literal['actual','classification','requirement']='actual',include_hourly:bool=False):
    return working_penb.cold_store_floor_thermal(completion_revision(project_id,body.revision),body,
        role,include_hourly=include_hourly)


@app.post('/api/projects/{project_id}/penb/assessment/run')
def working_penb_run(project_id:str,body:WorkingPenbRun):
    with penb_alternative_jobs.launch_lock(project_id):
        doc=completion_revision(project_id,body.revision)
        source_data.require_ready(doc)
        if penb_alternative_jobs.active_jobs(project_id):
            raise ValueError('Pracovní výpočet tohoto projektu již běží.')
        inspected=working_penb.preview(doc,body)
        if body.preview_sha256!=inspected['preview_sha256']:raise ValueError('Náhled výpočtu není aktuální.')
        job=store.new_job(project_id,'penb-assessment',doc.revision)
        POOL.submit(working_penb.worker,job,doc,body,inspected)
        return job


@app.get('/api/projects/{project_id}/penb/assessment/files/{job_id}/{filename}')
def working_penb_file(project_id:str,job_id:str,filename:str):
    store.get(project_id);job=store.get_job(job_id)
    if job['project_id']!=project_id or job['kind']!='penb-assessment' or job['status']!='complete':raise KeyError('Dokončený pracovní výpočet neexistuje.')
    dest=store.DATA/'penb-assessments'/project_id/job_id
    manifest=json.loads((dest/'manifest.json').read_text())
    if filename not in set(manifest['files'])|{'manifest.json','replay.zip'}:raise KeyError('Soubor výpočtu neexistuje.')
    return FileResponse(dest/filename,filename=filename)


@app.get('/api/penb/epb/cases/{case_id}')
def epb_case_input(case_id:str):
    case,source=epb_workbench.load_case(case_id)
    return dict(case=case.model_dump(mode='json'),source=source)


@app.post('/api/penb/epb/zone')
def epb_zone_calculate(body:epb_research.Zone,include_hourly:bool=False):
    return epb_research.calculate(body,include_hourly=include_hourly)


@app.post('/api/penb/epb/slab')
def epb_slab_calculate(body:epb_ground.Slab):
    return epb_ground.calculate(body)


@app.post('/api/penb/ground/slab')
def penb_ground_slab_calculate(body:epb_ground.ISOSlab | epb_ground.SteadySlab):
    if isinstance(body,epb_ground.SteadySlab):return epb_ground.calculate_steady(body)
    return epb_ground.calculate(body)


@app.post('/api/penb/ground/cold-store-floor')
def penb_ground_cold_store_floor_calculate(body:penb_cold_store_floor.Request):
    return penb_cold_store_floor.calculate(body)


@app.post('/api/penb/ventilation/pressure')
def penb_pressure_airflow_calculate(body:penb_pressure_airflow.Request):
    return penb_pressure_airflow.calculate(body)


@app.post('/api/penb/ventilation/pressure/default-paths')
def penb_pressure_airflow_default_paths(body:penb_pressure_airflow.DefaultPaths):
    return penb_pressure_airflow.default_paths(body)


@app.post('/api/penb/moisture')
def penb_moisture_calculate(body:penb_moisture.Request):
    return penb_moisture.calculate(body)


from . import penb_heat_pump


@app.post('/api/penb/heat-pump/continuous')
def penb_heat_pump_continuous_calculate(body:penb_heat_pump.Request):
    return penb_heat_pump.calculate(body)


@app.post('/api/penb/lighting/hourly')
def penb_lighting_calculate(body:penb_lighting.Request):
    return penb_lighting.calculate(body)


@app.post('/api/penb/ground/basement')
def penb_ground_basement_calculate(body:penb_ground_basement.Basement):
    return penb_ground_basement.calculate(body)


@app.post('/api/penb/ground/slab-allocation')
def penb_ground_allocation_calculate(body:penb_ground_allocation.Allocation):
    return penb_ground_allocation.calculate(body)


@app.post('/api/penb/solar/perez')
def penb_solar_perez_calculate(body:penb_solar_iso.SolarInput):
    return penb_solar_iso.calculate(body)


@app.post('/api/penb/reference/value')
def penb_reference_value_select(body:penb_reference_values.Selection):
    return penb_reference_values.select(body)


@app.post('/api/penb/site-balance')
def penb_site_balance_calculate(body:penb_site_balance.Balance):
    return penb_site_balance.calculate(body)


@app.post('/api/penb/constructions/window-inclination')
def penb_window_inclination_calculate(body:penb_glazing_inclination.WindowU):
    return penb_glazing_inclination.calculate(body)


@app.post('/api/penb/solar/weather')
def penb_solar_weather_calculate(body:penb_solar_weather.Weather):
    return penb_solar_weather.calculate(body)


@app.post('/api/penb/accounting/electricity')
def penb_iso52000_electricity_calculate(body:penb_iso52000.ElectricityBalance):
    return penb_iso52000.calculate_electricity(body)


@app.post('/api/penb/photovoltaic/production')
def penb_photovoltaic_production_calculate(body:penb_pv15316.PVProduction):
    return penb_pv15316.calculate(body)


@app.post('/api/penb/accounting/photovoltaic')
def penb_photovoltaic_accounting_calculate(body:penb_pv_accounting.Request):
    return penb_pv_accounting.calculate(body)


@app.post('/api/penb/photovoltaic/storage-physics')
def penb_photovoltaic_storage_physics_calculate(body:penb_pv_storage.Request):
    return penb_pv_storage.calculate(body)


@app.post('/api/penb/thermal-storage')
def penb_thermal_storage_calculate(body:penb_thermal_store15316.Request):
    try:
        return penb_thermal_store15316.calculate(body)
    except ArithmeticError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post('/api/penb/solar-thermal/monthly')
def penb_solar_thermal_monthly_calculate(body:penb_solar_thermal15316.Request):
    try:
        return penb_solar_thermal15316.calculate(body)
    except (ValueError,ArithmeticError) as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get('/api/penb/solar-thermal/method1')
def penb_solar_thermal_method1_contract():
    return penb_solar_thermal_method1.contract()


@app.post('/api/penb/solar-thermal/method1')
def penb_solar_thermal_method1_calculate(body:penb_solar_thermal_method1.Request):
    try:
        return penb_solar_thermal_method1.calculate(body)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post('/api/penb/thermal-storage/stratified')
def penb_stratified_storage_calculate(body:penb_stratified_store15316.Request):
    try:
        return penb_stratified_store15316.calculate(body)
    except (ValueError,ArithmeticError) as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post('/api/penb/thermal-storage/chp-direct-charge')
def penb_chp_direct_charge_calculate(body: penb_chp_store_port.Schedule):
    try:
        return penb_chp_store_port.calculate_schedule(body)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post('/api/penb/thermal-storage/chp-solar-joint-hour')
def penb_chp_solar_joint_hour(body: penb_chp_store_port.JointRequest):
    try:
        return penb_chp_store_port.calculate_joint(body)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post('/api/penb/thermal-storage/chp-solar-joint-split-hour')
def penb_chp_solar_joint_split_hour(body: penb_chp_store_port.JointHourSplit):
    try:
        return penb_chp_store_port.calculate_joint_split(body)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post('/api/penb/thermal-storage/chp-solar-joint-schedule')
def penb_chp_solar_joint_schedule(body: penb_chp_store_port.JointSchedule):
    try:
        return penb_chp_store_port.calculate_joint_schedule(body)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post('/api/penb/thermal-storage/chp-solar-joint-electricity')
def penb_chp_solar_joint_electricity(body: penb_chp_store_electricity.Request):
    try:
        return penb_chp_store_electricity.calculate(body.schedule, body.electricity)
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class PENBJointStoreDiagnostic(Model):
    revision: int = Field(strict=True, ge=0)
    design: penb_chp_store_main.Design
    include_reference_cases: bool = Field(default=False, strict=True)


def _penb_joint_store_context(project_id, revision):
    from . import penb_active_systems, penb_project_adapter, penb_solar_thermal_main, penb_workflow

    doc = completion_revision(project_id, revision)
    source_data.require_ready(doc)
    active, _ = penb_active_systems.recorded(doc)
    if active is not None or penb_solar_thermal_main.registered_system(doc) is not None:
        raise ValueError('Diagnostika společného zásobníku vyžaduje projekt bez samostatně připojených aktivních zdrojů.')
    configuration = penb_workflow.configuration(doc)
    compiled = penb_project_adapter.compile_project(doc, configuration)
    return configuration, compiled


def _penb_joint_store_hashes(configuration, case, services):
    from . import penb_chp_annual, penb_active_composition

    return dict(physical_input_sha256=penb_active_composition.physical_sha(case),
                services_sha256=penb_chp_annual.digest(services),
                configuration_sha256=penb_chp_annual.digest(configuration.model_dump(mode='json')))


@app.get('/api/projects/{project_id}/penb/thermal-storage/chp-solar-diagnostic')
def penb_project_chp_solar_diagnostic_inputs(project_id: str, revision: int):
    configuration, compiled = _penb_joint_store_context(project_id, revision)
    return dict(revision=revision, **_penb_joint_store_hashes(configuration, compiled['actual'], compiled['services']),
                method_normative_acceptance=False, can_issue=False)


@app.post('/api/projects/{project_id}/penb/thermal-storage/chp-solar-diagnostic')
def penb_project_chp_solar_diagnostic(project_id: str, body: PENBJointStoreDiagnostic):
    configuration, compiled = _penb_joint_store_context(project_id, body.revision)
    case, services = compiled['actual'], compiled['services']
    hashes = _penb_joint_store_hashes(configuration, case, services)
    if any(getattr(body.design, field) != value for field, value in hashes.items()):
        raise ValueError('Zadání společného zásobníku neodpovídá aktuálním podkladům projektu.')
    thermal = epb_building.calculate(case, include_hourly=True)
    result = penb_chp_store_main.calculate(body.design, case=case, thermal=thermal,
        services=services, configuration=configuration)
    if body.include_reference_cases:
        references = penb_chp_store_main.calculate_reference_cases(
            body.design, compiled, configuration)
        result['working_reference_cases'] = references
        if 'CHP_working_energy_subtotals' in result:
            comparison = penb_chp_store_main.compare_working_indicators(
                result, references, compiled['energy_reference_area_m2'])
            if comparison is not None:
                result['working_reference_comparison'] = comparison
    return result


@app.post('/api/penb/accounting/photovoltaic-battery')
def penb_photovoltaic_battery_subsystem_calculate(body:penb_battery_book.Request):
    return penb_battery_book.calculate(body)


@app.post('/api/penb/accounting/photovoltaic-grid-export')
def penb_photovoltaic_grid_export_calculate(body:penb_pv_export.Request):
    return penb_pv_export.calculate(body)


from . import penb_renewable_dispatch,penb_renewable_project


@app.post('/api/penb/accounting/renewable-dispatch')
def penb_renewable_dispatch_calculate(body:penb_renewable_dispatch.Request):
    return penb_renewable_dispatch.calculate(body)


@app.get('/api/penb/accounting/renewable-dispatch/contract')
def penb_renewable_dispatch_contract():
    from .penb_renewable_project import ProjectHub
    from .penb_assessment_models import HotWater
    return dict(method=penb_renewable_dispatch.METHOD,
        component_schema=penb_renewable_dispatch.Request.model_json_schema(),
        project_field='renewable_hub',project_schema=ProjectHub.model_json_schema(),
        independent_TVsys_design_schema=HotWater.model_json_schema(),
        source_review=penb_renewable_dispatch.SOURCE_REVIEW,
        physical_control_choices_are_explicit=True,
        actual_source_production_is_not_fitted_to_vendor_totals=True,
        reference_inherits_actual_production=False,whole_PENB_accepted=False)


@app.post('/api/penb/accounting/renewable-dispatch/bind-chp')
def penb_renewable_bind_chp(body:penb_renewable_project.CHPSourceBinding):
    return penb_renewable_project.bind_chp(body)


@app.post('/api/penb/systems/pipe')
def penb_pipe_calculate(body:penb_pipe.Geometry):
    return penb_pipe.calculate(body)


@app.post('/api/penb/systems/dhw-distribution')
def penb_dhw_distribution_calculate(body:penb_dhw_distribution.Hour):
    return penb_dhw_distribution.calculate(body)


@app.post('/api/penb/systems/heating-circuit')
def penb_heating_circuit_calculate(body:penb_hydronics.Circuit):
    return penb_hydronics.circuit(body)


@app.post('/api/penb/systems/boiler')
def penb_boiler_calculate(body:penb_boiler.Interval):
    return penb_boiler.calculate(body)


@app.post('/api/penb/systems/heating-distribution')
def penb_distribution_calculate(body:penb_distribution.Hour):
    return penb_distribution.calculate(body)


@app.post('/api/penb/epb/building')
def epb_building_calculate(body:epb_building.Building,include_hourly:bool=False):
    return epb_building.calculate(body,include_hourly=include_hourly)


@app.post('/api/penb/epb/building/partition-transfer-verification')
def epb_partition_transfer_verification(body:epb_building.Building):
    from .penb_partition_transfer_check import verify
    return verify(body)


@app.get('/api/projects/{project_id}/penb/epb')
def epb_project_state(project_id:str):
    return epb_workbench.state(store.get(project_id))


@app.post('/api/projects/{project_id}/penb/epb/run')
def epb_project_run(project_id:str,body:epb_workbench.Run):
    doc=completion_revision(project_id,body.revision)
    if any(j['kind']=='epb-research' and j['status'] in ('queued','running') for j in store.jobs(project_id)):
        raise ValueError('Výzkumný výpočet EPB pro tento projekt již běží.')
    job=store.new_job(project_id,'epb-research',doc.revision)
    POOL.submit(epb_workbench.worker,job,doc,body)
    return job


@app.get('/api/projects/{project_id}/penb/epb/files/{job_id}/{filename}')
def epb_project_file(project_id:str,job_id:str,filename:str):
    store.get(project_id)
    job=store.get_job(job_id)
    if job['project_id']!=project_id or job['kind']!='epb-research' or job['status']!='complete':
        raise KeyError('Dokončený výzkumný výpočet neexistuje.')
    if filename not in {'report.html','result.json','replay.zip','input.json.gz','scenario-input.json.gz','hourly.csv','partitions.csv','manifest.json'}:
        raise KeyError('Soubor výpočtu neexistuje.')
    path=store.DATA/'epb-research'/project_id/job_id/filename
    if not path.is_file(): raise KeyError('Soubor výpočtu neexistuje.')
    if filename=='report.html':
        return Response(path.read_text(),media_type='text/html',headers={'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'"})
    return FileResponse(path,filename=filename)


@app.post('/api/penb/hourly-zone')
def penb_native_hourly_zone(body:penb_hourly.HourlyZone,include_hourly:bool=False,
                           trace_hours:list[int] | None=Query(default=None,max_length=48)):
    return penb_hourly.calculate(body,include_hourly=include_hourly,trace_hours=trace_hours or ())


@app.post('/api/penb/reference-envelope')
def penb_native_reference_envelope(body:penb_czech.ReferenceEnvelope):
    return penb_czech.reference_envelope(body)


@app.post('/api/penb/reference-primary')
def penb_native_reference_primary(body:penb_czech.ReferencePrimary):
    return penb_czech.reference_primary(body)


@app.post('/api/penb/monthly-zone')
def penb_native_monthly_zone(body:penb_normative.MonthlyZone | penb_monthly_balance.Zone):
    # Pure component calculation: deliberately does not mark any project or
    # external receipt ready. No model settings, EPW, or EnergyPlus fallback.
    if isinstance(body,penb_monthly_balance.Zone):return penb_monthly_balance.calculate(body)
    return penb_normative.monthly_heating(body)


@app.post('/api/penb/monthly-building-heating')
def penb_native_monthly_building_heating(body:penb_monthly_balance.Building):
    return penb_monthly_balance.calculate_building(body)


@app.post('/api/penb/monthly-comparison')
def penb_native_monthly_comparison(body:penb_monthly_balance.Comparison):
    return penb_monthly_balance.compare(body)


@app.post('/api/projects/{project_id}/penb/monthly-source-cases')
def penb_project_register_monthly_source(project_id: str, body: penb_monthly_project.Registration):
    return penb_monthly_project.register(completion_revision(project_id, body.revision), body)


@app.post('/api/projects/{project_id}/penb/monthly-comparison')
def penb_project_monthly_comparison(project_id:str, body:penb_monthly_project.Request):
    return penb_monthly_project.evaluate(completion_revision(project_id, body.revision), body)


@app.post('/api/projects/{project_id}/penb/monthly-comparison/verify')
def penb_project_verify_monthly_protocol(project_id: str, body: penb_monthly_project.ProtocolVerification):
    return penb_monthly_project.verify_protocol(completion_revision(project_id, body.request.revision), body)


@app.post('/api/projects/{project_id}/penb/monthly-comparison/pdf', response_class=Response)
def penb_project_monthly_comparison_pdf(project_id:str, body:penb_monthly_project.Request):
    from .penb_assessment_pdf import create_monthly_working_pdf
    doc = completion_revision(project_id, body.revision)
    result = penb_monthly_project.evaluate(doc, body)
    return Response(create_monthly_working_pdf(result['protocol_data'], doc.name),
                    media_type='application/pdf',
                    headers={'Content-Disposition': 'attachment; filename="penb-mesicni-priloha.pdf"'})


@app.post('/api/penb/reference-tests')
def penb_reference_tests():
    return penb_validation.run()


@app.get('/api/penb/vendor-evidence')
def penb_vendor_evidence():
    from .penb_vendor_validation import run
    return run()


@app.get('/api/penb/kcad-evidence')
def penb_kcad_evidence():
    from .penb_kcad_validation import run
    return run()


@app.get('/api/penb/energie-lt-live-evidence')
def penb_energie_lt_live_evidence():
    from .penb_energie_live import read
    return read()


@app.get('/api/penb/energie-lt-live-report')
def penb_energie_lt_live_report():
    from .penb_energie_live import report_html
    return Response(report_html(),media_type='text/html',headers={
        'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'",'X-Content-Type-Options':'nosniff'})


@app.get('/api/penb/reference-report')
def penb_reference_report():
    report=penb_validation.run()
    return Response(penb_validation.report_html(report),media_type='text/html',headers={
        'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'",'X-Content-Type-Options':'nosniff'})


@app.get('/api/projects/{project_id}/penb')
def penb_assessment(project_id:str):
    return penb.state(store.get(project_id))


@app.get('/api/penb/workflow-schema')
def penb_workflow_schema():
    from . import penb_workflow
    return penb_workflow.contract()


@app.get('/api/projects/{project_id}/penb/workflow')
def penb_workflow(project_id:str):
    from .penb_workflow import report
    from .penb_solar_thermal_main import workflow
    doc=store.get(project_id)
    return workflow(doc,report(doc))


@app.get('/api/penb/questions-schema')
def penb_questions_schema():
    return penb_questions.schema()


@app.get('/api/projects/{project_id}/penb/questions')
def penb_questions_state(project_id:str):
    return penb_questions.state(store.get(project_id))


@app.post('/api/projects/{project_id}/penb/questions')
def penb_questions_record(project_id:str,body:penb_questions.RecordRequest):
    doc=completion_revision(project_id,body.revision)
    draft=penb_questions.record(doc,body)
    return store.save(draft,expected=body.revision,actor='penb-questions',description='PENB · zachování dotazů a odpovědí · bez automatického přenosu hodnot')


@app.post('/api/projects/{project_id}/penb/input-review/preview')
def penb_input_review_preview(project_id:str,body:penb.PreviewRequest):
    return penb_questions.acceptance_preview(completion_revision(project_id,body.revision))


@app.post('/api/projects/{project_id}/penb/input-review/accept')
def penb_input_review_accept(project_id:str,body:penb_questions.AcceptanceRequest):
    doc=completion_revision(project_id,body.revision)
    draft=penb_questions.accept(doc,body)
    return store.save(draft,expected=body.revision,actor='penb-input-review',description='PENB · přijetí konkrétního přenosu vstupů · nenahrazuje normovou přejímku')


@app.post('/api/projects/{project_id}/penb/inputs')
def penb_inputs(project_id:str,body:penb.Configuration):
    doc=completion_revision(project_id,body.revision)
    draft=penb.save_inputs(doc,body)
    return store.save(draft,expected=body.revision,actor='penb-inputs',description='PENB · normové zadání a původ vstupů · bez schválení specialistou')


@app.post('/api/projects/{project_id}/penb/preview')
def penb_preview(project_id:str,body:penb.PreviewRequest):
    return penb.preview(completion_revision(project_id,body.revision))


@app.post('/api/projects/{project_id}/penb/prepare')
def penb_prepare(project_id:str,body:penb.PrepareRequest):
    return penb.package(completion_revision(project_id,body.revision),body.preview_sha256)


@app.post('/api/projects/{project_id}/penb/calculation')
def penb_calculation(project_id:str,body:penb.Calculation):
    doc=completion_revision(project_id,body.revision)
    draft=penb.record_calculation(doc,body)
    return store.save(draft,expected=body.revision,actor='penb-result',description='PENB · doložený výsledek externího programu · čeká na odborné převzetí')


@app.post('/api/projects/{project_id}/penb/artifacts')
async def penb_artifact(project_id:str,file:UploadFile=File(...),revision:int=Form(...),role:Literal['protocol','native_input','result']=Form(...)):
    doc=completion_revision(project_id,revision)
    if len(doc.evidence)>=200:raise ValueError('Projekt dosáhl limitu 200 podkladů.')
    suffix=Path(file.filename or '').suffix.lower()
    allowed={'protocol':{'.pdf'},'native_input':{'.dkp','.xml','.json','.gbxml','.ene','.enb','.dat','.zip','.energie'},'result':{'.xml','.json','.csv','.xlsx','.txt','.zip'}}
    if suffix not in allowed[role]:raise ValueError('Nepodporovaný formát pro tuto roli PENB; původní formát lze předat v ZIP. Soubory se nespouštějí ani nerozbalují.')
    asset,path=await save_upload(project_id,file,'penb_artifact',40*1024*1024)
    try:
        if role=='protocol':
            if not path.read_bytes().startswith(b'%PDF-'):raise ValueError('Protokol není PDF soubor.')
            from pypdf import PdfReader
            try:pages=len(PdfReader(path).pages)
            except Exception as exc:raise ValueError('Protokol PDF nelze přečíst.') from exc
            if not pages:raise ValueError('Protokol je prázdný.')
            asset.update(pages=pages,preview=True)
        asset.update(penb_role=role,format=suffix[1:])
        doc.evidence.append(asset)
        return store.save(doc,expected=revision,actor='penb-artifact',description='PENB · originální soubor '+role+' · obsah nepřevzatý jako ověřený výpočet')
    except Exception:
        shutil.rmtree(path.parent,ignore_errors=True)
        raise


@app.get('/api/projects/{project_id}/penb/files/{export_id}/{filename}')
def penb_file(project_id:str,export_id:str,filename:str):
    store.get(project_id)
    import re
    if not re.fullmatch(r'r\d+-[0-9a-f]{16}',export_id) or filename not in ['bundle.zip','review.html','assessment.json','geometry.gbxml','geometry-audit.json','manifest.json','input.json','requirements.json']:
        raise HTTPException(404,'Soubor PENB neexistuje.')
    path=store.DATA/'penb'/project_id/export_id/filename
    if not path.is_file():raise HTTPException(404,'Soubor PENB není připravený.')
    if filename=='review.html':
        return FileResponse(path,media_type='text/html',headers={'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'",'X-Content-Type-Options':'nosniff'})
    return FileResponse(path,filename=filename,headers={'X-Content-Type-Options':'nosniff'})


app.mount('/',StaticFiles(directory=store.ROOT/'web',html=True),name='web')
