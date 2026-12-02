"""Versioned, revision-guarded export workflow. No implicit approval or guesses."""
import copy
import math
from typing import Literal
import hashlib
import json
import re
import shutil
import signal
import os
import sqlite3
import subprocess
import zipfile
from pathlib import Path
from . import energy,store,energy_surfaces
from .models import Model,Room

VERSION='energy-export-2'
ROOT=Path(__file__).resolve().parents[1]


class PreviewRequest(Model):
    revision:int


class PrepareRequest(PreviewRequest):
    preview_sha256:str


class CheckRequest(PreviewRequest):
    acknowledge_test_assumptions:bool=False
    scope:Literal["full","geometry"]="full"
    period:Literal["annual","two-days"]="annual"


def digest(value):return energy_surfaces.stamp(value)


def candidate(doc):
    draft=doc.model_copy(deep=True)
    if draft.zoning and draft.zoning.get('merge_groups'):
        from .zone_editing import compose
        groups=copy.deepcopy(draft.zoning['merge_groups'])
        for group in groups:group['surface_export_version']=energy_surfaces.VERSION
        draft=compose(draft,[Room.model_validate(r) for r in draft.zoning['base_zones']],groups)
    return draft


def input_signature(doc):
    raw=candidate(doc).model_dump(mode='json');raw.pop('revision');raw.pop('approved_revision',None)
    raw.pop('penb',None)  # Independent regulatory declarations do not change operational physics.
    if raw.get('zoning'):raw['zoning'].pop('energy_export',None)
    return digest(raw)


def code_files():
    return sorted([*ROOT.glob('backend/*.py'),ROOT/'requirements.txt',ROOT/'requirements-build.txt',ROOT/'scripts/replay_energy_export.py'])


def code_signature():
    return digest({str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in code_files()})


def preview(doc):
    from .geometry import validate,room_volume,thermal_rooms
    draft=candidate(doc);report=validate(draft)
    result=dict(project_id=doc.id,revision=doc.revision,workflow_version=VERSION,compiler=energy_surfaces.VERSION if energy_surfaces.enabled(draft) else 'legacy',
                input_sha256=input_signature(doc),code_sha256=code_signature(),valid=report.get('ready_for_calculation',report['valid']),validation=report,approved=False)
    if result['valid']:
        model,weather=energy.epjson(draft);audit=energy.geometry_audit(draft,model)
        result.update(epjson_sha256=digest(model),weather_sha256=hashlib.sha256(Path(weather['path']).read_bytes()).hexdigest(),
            weather={k:v for k,v in weather.items() if k!='path'},audit=audit,
            zones=[dict(zone_id=r.id,code=(draft.zoning or {}).get('zone_codes',{}).get(r.id),volume_m3=room_volume(draft,r),
                        floor_area_m2=energy.area(r),parts=[p for p in (draft.zoning or {}).get('base_zones',[]) if p['id'] in next((g['member_ids'] for g in (draft.zoning or {}).get('merge_groups',[]) if g['id']==r.id),[])]) for r in thermal_rooms(draft)])
    result['preview_sha256']=digest(result)
    return result


def prepare(doc,preview_sha256):
    inspected=preview(doc)
    if inspected['preview_sha256']!=preview_sha256:raise ValueError('Náhled exportu se změnil; zopakujte preview_energy_export s aktuální revizí.')
    if not inspected['valid']:raise ValueError('Export blokují chyby geometrie nebo neuzavřený přenos podkladů: '+str(inspected['validation']['errors'])+'; '+str(inspected['validation'].get('source_data',{}).get('page_counts',{})))
    draft=candidate(doc)
    if draft.zoning is None:draft.zoning={}
    draft.zoning['energy_export']=dict(workflow_version=VERSION,compiler=inspected['compiler'],input_sha256=inspected['input_sha256'],
        code_sha256=inspected['code_sha256'],weather_sha256=inspected['weather_sha256'],epjson_sha256=inspected['epjson_sha256'],
        preview_sha256=preview_sha256,source_revision=doc.revision,
        operation=dict(tool='prepare_energy_export',arguments=dict(project_id=doc.id,expected_revision=doc.revision,preview_sha256=preview_sha256)),
        audit=inspected['audit'])
    draft.approved_revision=None
    return draft


def current(doc):
    state=(doc.zoning or {}).get('energy_export') or {}
    return bool(state and state['input_sha256']==input_signature(doc) and state['code_sha256']==code_signature())


def verified_model(doc):
    if not current(doc):raise ValueError('Chybí aktuální příprava exportu; proveďte preview_energy_export a prepare_energy_export.')
    model,weather=energy.epjson(doc);state=doc.zoning['energy_export']
    if digest(model)!=state['epjson_sha256'] or hashlib.sha256(Path(weather['path']).read_bytes()).hexdigest()!=state['weather_sha256']:
        raise ValueError('Vstup nebo EPW se změnil; znovu připravte export.')
    return model,weather


def assessed_job(job):
    """Read compatibility: reject old native successes with truncated shadows.

    Preserve stored native history and artifacts; API completion also requires
    scientific acceptance. New workers already reject these warnings directly.
    """
    result=job.get('result') or {}
    if job['kind']=='energy-export-check' and job['status']=='complete' and not (result.get('shading_diagnostics',{}).get('thermal_receivers_valid') and result.get('shading_diagnostics',{}).get('receiver_ids_verified')) and re.search(r'Too many (?:figures|vertices).*?(?:shadow|overlap)|(?:shadow|overlap).*?Too many (?:figures|vertices)',result.get('diagnostics',''),re.I):
        return {**job,'native_execution_status':'complete','status':'failed','progress':'Nativní běh dokončen; výsledek stínění odmítnut',
                'error':'Nativní stínění překročilo kapacitu překryvů. Tento historický výsledek nelze použít jako úplné stínění; původní soubory zůstávají zachované.'}
    return job


def prepare_solver(job,doc):
    """Async, audited numerical preparation; never a substitute for simulation."""
    try:
        from .solver_runner import SolverCancelled
        def cancelled():
            if store.get_job(job['id']).get('cancel_requested'):raise SolverCancelled('Příprava solveru zrušena; původní model a cache zůstávají zachované.')
        cancelled()
        job.update(status='running',progress='Příprava certifikované solverové sítě terénu');store.put_job(job)
        def progress(state):
            cancelled()
            job.update(progress=f"TIN terénu: {state['faces']} ploch, odchylka {state['max_error_m']:.4f} m, cíl {state['target_m']} m",terrain_progress=state);store.put_job(job)
        model,weather=energy.epjson(doc,solver_progress=progress)
        cancelled()
        job.update(status='complete',progress='Solverová síť připravena; následuje náhled a energetický export',result=dict(epjson_sha256=digest(model),context_shading=model.context_shading,not_a_simulation=True))
    except Exception as exc:
        from .solver_runner import SolverCancelled
        job.update(status='cancelled' if isinstance(exc,SolverCancelled) else 'failed',progress='Příprava zrušena' if isinstance(exc,SolverCancelled) else 'Příprava solverové sítě selhala',error=str(exc))
    store.put_job(job)


def operation_plan(doc):
    args=dict(project_id=doc.id,expected_revision=doc.revision)
    return dict(project_id=doc.id,revision=doc.revision,workflow_version=VERSION,prepared=current(doc),
        comparison_review=dict(tool='get_calculation_review',arguments=dict(project_id=doc.id),
            required_before=['run_comparison','run_model_test','run_test_comparison'],
            token_argument='calculation_review_sha256',token_value='<get_calculation_review.review_sha256>',
            ground_derivation=dict(tool='prepare_ground_model',arguments={**args,'baseline_only':False},when='review.ready_for_preparation',automatic_reference=True,user_supplies_temperatures=False,then='Await get_job complete; re-read revision and calculation review. Final seasonal comparison remains a separate authorized action.'),
            policy='Inspect actual native inputs, estimates/defaults and domain-only declarations. Every requested variant needs an exact current ground profile; baseline-only preparation cannot start a comparison. Retain the review snapshot with the job.'),
        execution_policy=dict(supervisor='supervised-energyplus-1',active_safety_limit_seconds=7200,idle_limit_seconds=600,progress='Live stdout/error log plus CPU and file activity; no fixed 180/300/600 second productive-run cutoff.'),
        numerical_solver=dict(terrain_tolerance_m=doc.settings.context_terrain_tolerance_m,clipping_algorithm=doc.settings.context_clipping_algorithm,
            maximum_overlap_figures=doc.settings.context_max_overlap_figures,
            optional_preparation=dict(when='Optional approximation only after exact terrain and verified native runtime; never a measured source fact.',
                tool='configure_energy_solver',arguments={**args,'terrain_tolerance_m':.05,'clipping_algorithm':'SutherlandHodgman','maximum_overlap_figures':200000},
                await_tool='get_job',job_id='<configure_energy_solver.preparation_job_id>',then='Require complete, inspect certified error, then re-read get_energy_export_plan for the returned revision before preview. Raw scene is retained.')),
        runtime=dict(required_for_dense_full_context=True,recipe_tool='prepare_energyplus_runtime',shared_archive='/api/energyplus-runtime/bundle.zip'),
        steps=[dict(tool='get_rebuild_operations',arguments=dict(names=['prepare_energyplus_runtime','configure_energy_solver','get_energy_export_plan','preview_energy_export','prepare_energy_export','export_energy_model','run_energy_export_check','get_job','get_energy_job_diagnostics','cancel_energy_job','reuse_energy_export_result']),purpose='Read registered implementations and their actual argument schemas.'),
               dict(tool='prepare_energyplus_runtime',arguments=args,read_only=False,purpose='Build or verify pinned native runtime. Await get_job complete before preparing model; all thermal casters retained.'),
               dict(tool='preview_energy_export',arguments=args,read_only=True,purpose='Compile exact cell boundaries; audit closure, volume, openings, weather and source code hashes.'),
               dict(tool='prepare_energy_export',arguments={**args,'preview_sha256':'<preview_energy_export.preview_sha256>'},read_only=False,purpose='Save the inspected compilation recipe as an unapproved revision; use its returned revision next.'),
               dict(tool='export_energy_model',arguments={**args,'expected_revision':'<prepare_energy_export.revision>'},read_only=True,purpose='Export annual epJSON, EPW, geometry audit, snapshot, source code and hashed manifest.'),
               dict(tool='reuse_energy_export_result',arguments={**args,'expected_revision':'<prepare_energy_export.revision>','source_job_id':'<completed original full annual job>'},read_only=False,when='Optional: an original complete full annual result exists; different physical inputs are rejected',purpose='Certify equivalent physical input/weather/solver and retain original simulated revision and native input hash; never claim a new native execution.'),
               dict(tool='run_energy_export_check',arguments={**args,'expected_revision':'<prepare_energy_export.revision>','acknowledge_test_assumptions':True,'scope':'full','period':'two-days'},read_only=False,purpose='Preflight the SAME prepared revision with all context. Await get_job complete, 48 temperatures per zone, zero severe and valid thermal shadow receivers. This is diagnostic, never the annual result.'),
               dict(tool='run_energy_export_check',arguments={**args,'expected_revision':'<prepare_energy_export.revision>','acknowledge_test_assumptions':True,'scope':'full','period':'annual'},read_only=False,when='Requested full calculation with no reusable equivalent full annual result',purpose='Run the complete annual model with context shading and seasonal canopy transmittance. Require 8760 valid hourly temperatures for every zone; retain technical assumptions. Geometry-only/two-days are explicit diagnostics, never successful substitutes.'),
               dict(tool='get_job',arguments=dict(job_id='<run_energy_export_check.id>'),read_only=True,purpose='Require complete, zero severe/fatal errors, 8760 valid hourly values per zone, context present and geometry audit. Use get_energy_job_diagnostics for long phases; cancel_energy_job only for an explicit cancellation.')],
        scope='Vertical prism cells with multiple floor/ceiling elevations. A logical zone has one common air temperature. Sloping composite roofs remain blocked.',
        limitations='Geometry readiness is separate from evidence completeness, environment review, calibration and human approval. An annual technical result remains unapproved and uncalibrated; short/geometry-only diagnostics do not satisfy the full annual workflow.')


def export(doc):
    model,weather=verified_model(doc);audit=energy.geometry_audit(doc,model)
    export_id=f'r{doc.revision}-{digest(model)[:16]}';root=store.DATA/'energy-exports'/doc.id/export_id;root.mkdir(parents=True,exist_ok=True)
    files={'building.epJSON':json.dumps(model,ensure_ascii=False,indent=2,allow_nan=False).encode(),
           'project.json':doc.model_dump_json(indent=2).encode(),'geometry.json':json.dumps(audit,ensure_ascii=False,indent=2).encode(),
           'operations.json':json.dumps(operation_plan(doc),ensure_ascii=False,indent=2).encode(),
           'weather.epw':Path(weather['path']).read_bytes(),
           'README.txt':b'EnergyPlus 26.1: energyplus -w weather.epw -d output building.epJSON\nReplay exact saved input: python scripts/replay_energy_export.py .\nOne air node per logical zone. Material, soil and operation assumptions are in project.json.\nThis package does not grant approval or establish building calibration.\n'}
    for p in code_files():files[str(p.relative_to(ROOT))]=p.read_bytes()
    from .runtime_build import provenance,folder
    runtime=provenance(energy.binary(),model)
    files['runtime.json']=json.dumps(runtime,ensure_ascii=False,indent=2).encode()
    if runtime['manifest']:
        files['native.patch']=(folder()/'native.patch').read_bytes()
    manifest=dict(workflow_version=VERSION,project_id=doc.id,revision=doc.revision,approved_revision=doc.approved_revision,
        input_sha256=input_signature(doc),epjson_sha256=digest(model),code_sha256=code_signature(),weather_sha256=hashlib.sha256(files['weather.epw']).hexdigest(),
        runtime=runtime,operation=dict(tool='export_energy_model',arguments=dict(project_id=doc.id,expected_revision=doc.revision)),
        files={name:hashlib.sha256(data).hexdigest() for name,data in files.items()},assumptions=energy.assumptions(doc))
    files['manifest.json']=json.dumps(manifest,ensure_ascii=False,indent=2).encode()
    with zipfile.ZipFile(root/'bundle.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,data in sorted(files.items()):z.writestr(name,data)
    for name in ['building.epJSON','manifest.json','geometry.json']:(root/name).write_bytes(files[name])
    return dict(project_id=doc.id,revision=doc.revision,export_id=export_id,manifest=manifest,
                files={name:f'/api/projects/{doc.id}/energy-export/files/{export_id}/{name}' for name in ['bundle.zip','building.epJSON','manifest.json','geometry.json']})


def run_check(job,doc,scope="full",period="annual"):
    """Named backend operation used by HTTP/MCP, with bounded solver lifetime."""
    if period not in ('annual','two-days'):raise ValueError('Neplatná délka kontroly exportu.')
    if scope not in ('full','geometry'):raise ValueError('Neplatný rozsah kontroly exportu.')
    with energy.SOLVER_LOCK:
        root=store.DATA/'energy-checks'/job['id'];root.mkdir(parents=True,exist_ok=True)
        try:
            job.update(status='running',progress='EnergyPlus: '+('roční výpočet s okolím' if period=='annual' else 'dvoudenní kontrola exportu'));store.put_job(job)
            model,weather=verified_model(doc);audit=energy.geometry_audit(doc,model);annual_hash=digest(model)
            shading_counts={k:len(model.get(k,{})) for k in ['Shading:Building:Detailed','Shading:Site:Detailed']}
            if scope=='geometry':
                for key in shading_counts:model.pop(key,None)
                model.pop('ShadowCalculation',None)
            scope_note=('Technical zone-geometry check: context shading is omitted ONLY from this two-day test. Annual export and source context retain it. Solar/context performance is not verified.' if scope=='geometry' else 'Full saved context shading; simulated Ideal Loads demand under the current assumptions, not calibrated consumption or measured savings.')
            if period=='two-days':model['RunPeriod']={'technical-check':dict(begin_month=1,begin_day_of_month=1,begin_year=2025,end_month=1,end_day_of_month=2,end_year=2025,use_weather_file_holidays_and_special_days='No',use_weather_file_daylight_saving_period='No')}
            hours=8760 if period=='annual' else 48
            scope_note=scope_note.replace('two-day','annual' if period=='annual' else 'two-day').replace('Two-day','Annual' if period=='annual' else 'Two-day')
            diagnostics=model.setdefault('Output:Diagnostics',{}).setdefault('geometry',{}).setdefault('diagnostics',[])
            if not any(x['key']=='DisplayExtraWarnings' for x in diagnostics):diagnostics.append({'key':'DisplayExtraWarnings'})
            input_text=json.dumps(model,indent=2,allow_nan=False);(root/'input.epJSON').write_text(input_text)
            (root/'project.json').write_text(doc.model_dump_json(indent=2));shutil.copyfile(weather['path'],root/'weather.epw')
            version=subprocess.check_output([str(energy.binary()),'--version'],text=True,timeout=10).strip()
            if '26.1.' not in version:raise ValueError('Export vyžaduje EnergyPlus 26.1.')
            from .solver_runner import run
            from .runtime_build import provenance
            runtime=provenance(energy.binary(),model,root)
            native=run([str(energy.binary()),'-w',str(root/'weather.epw'),'-d',str(root),str(root/'input.epJSON')],root,job,stage='EnergyPlus · kontrola exportu',extra_env=runtime['environment'])
            stdout=native['stdout']
            from .runtime_build import verify_execution
            runtime['execution']=verify_execution(runtime,model,stdout)
            diagnostics=(root/'eplusout.err').read_text(errors='replace') if (root/'eplusout.err').exists() else stdout
            severe=len(re.findall(r'\*\*\s+(?:Severe|Fatal)\s+\*\*',diagnostics,re.I))
            (root/'diagnostics.txt').write_text(diagnostics)
            if native["returncode"] or severe or 'not fully enclosed' in diagnostics.lower() or not (root/'eplusout.sql').exists():raise ValueError('EnergyPlus odmítl export: '+diagnostics[-12000:])
            from .shading_compiler import diagnostic_audit
            shading_diagnostics=diagnostic_audit(model,diagnostics,runtime['receiver_ids_verified'])
            if not shading_diagnostics['thermal_receivers_valid']:raise ValueError('Nativní stínění překročilo kapacitu překryvů na tepelných nebo neidentifikovaných přijímačích; tento výsledek nelze přijmout. '+str(shading_diagnostics))
            with sqlite3.connect(root/'eplusout.sql') as c:
                rows=c.execute("SELECT d.KeyValue,count(*),min(r.Value),max(r.Value) FROM ReportData r JOIN ReportDataDictionary d ON d.ReportDataDictionaryIndex=r.ReportDataDictionaryIndex WHERE d.Name='Zone Mean Air Temperature' GROUP BY d.KeyValue").fetchall()
            from .geometry import thermal_rooms
            expected={r.id.casefold() for r in thermal_rooms(doc)}
            if {r[0].casefold() for r in rows}!=expected or any(r[1]!=hours or not all(math.isfinite(v) for v in r[2:]) for r in rows):raise ValueError(f'Kontrola nevrátila {hours} platných hodinových teplot pro každou tepelnou zónu.')
            hourly=sum(r[1] for r in rows)
            if hourly==0:raise ValueError('EnergyPlus nevrátil skutečné hodinové teploty.')
            result=dict(project_id=doc.id,revision=doc.revision,solver=version,technical_check_only=True,test_mode=True,annual_result=period=="annual",period=period,days=hours//24,
                runtime=runtime,supervision=native["supervision"],shading_diagnostics=shading_diagnostics,scope=scope,scope_note=scope_note,context_shading_in_test=scope=='full',annual_context_shading_faces=shading_counts,zone_hourly_temperatures=[dict(zone_id=r[0],rows=r[1],min_c=r[2],max_c=r[3]) for r in rows],
                annual_epjson_sha256=annual_hash,input_sha256=hashlib.sha256(input_text.encode()).hexdigest(),weather_sha256=hashlib.sha256((root/'weather.epw').read_bytes()).hexdigest(),
                severe_errors=severe,warning_count=len(re.findall(r'\*\*\s+Warning\s+\*\*',diagnostics)),hourly_temperature_rows=hourly,geometry_audit=audit,
                operation=dict(tool='run_energy_export_check',arguments=dict(project_id=doc.id,expected_revision=doc.revision,acknowledge_test_assumptions=True,scope=scope,period=period)),
                diagnostics=diagnostics,assumptions=energy.assumptions(doc))
            if period=='annual':
                result['energy_results']=energy.read_results(root/'eplusout.sql')
                if len(result['energy_results']['monthly'])!=12:raise ValueError('Roční výstup neobsahuje všech 12 měsíců.')
            from .environment import state
            result['environment']=state(doc)
            (root/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));job.update(status='complete',progress='EnergyPlus: kontrola dokončena',result=result)
        except Exception as exc:
            from .solver_runner import SolverCancelled
            job.update(status='cancelled' if isinstance(exc,SolverCancelled) else 'failed',progress='Výpočet zrušen' if isinstance(exc,SolverCancelled) else 'Kontrola selhala',error=str(exc))
        with zipfile.ZipFile(root/'check.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
            for p in sorted(root.iterdir()):
                if p.is_file() and p.name!='check.zip':z.write(p,p.name)
        job['artifact_url']=f'/api/jobs/{job["id"]}/energy-export-check';store.put_job(job)


def reuse_result(doc,source_job_id):
    """Reuse only a completed full annual native run with equivalent solver input.

    Preserve original simulated revision and actual input hash; certify current
    snapshot separately. This is not a new native execution or human approval.
    """
    from .energy_signature import signature
    source=store.get_job(source_job_id);result=source.get('result') or {}
    if source['project_id']!=doc.id or source['kind']!='energy-export-check' or source['status']!='complete' or result.get('scope')!='full' or not result.get('annual_result') or result.get('reused_source_job'):
        raise ValueError('Vyžaduje se původní dokončený plný roční výpočet stejného projektu.')
    model,weather=verified_model(doc);root=store.DATA/'energy-checks'/source_job_id
    original=(root/'input.epJSON').read_bytes();epw=(root/'weather.epw').read_bytes()
    if hashlib.sha256(original).hexdigest()!=result['input_sha256'] or hashlib.sha256(epw).hexdigest()!=result['weather_sha256']:
        raise ValueError('Původní nativní vstup nebo EPW neodpovídá zaznamenaným otiskům.')
    actual_version=subprocess.check_output([str(energy.binary()),'--version'],text=True,timeout=10).strip()
    identity=signature(model)
    if identity!=signature(json.loads(original)) or hashlib.sha256(Path(weather['path']).read_bytes()).hexdigest()!=result['weather_sha256'] or actual_version!=result['solver']:
        raise ValueError('Fyzikální vstup, počasí nebo solver se liší; je nutný nový úplný výpočet.')
    from .geometry import thermal_rooms
    from .shading_compiler import diagnostic_audit
    from .runtime_build import provenance
    if result['severe_errors'] or not diagnostic_audit(model,result.get('diagnostics',''),provenance(energy.binary(),model)['receiver_ids_verified'])['thermal_receivers_valid'] or result['hourly_temperature_rows']!=8760*len(thermal_rooms(doc)):
        raise ValueError('Původní roční výstup není úplný nebo obsahuje závažné chyby.')
    job=store.new_job(doc.id,'energy-export-check',doc.revision);out=store.DATA/'energy-checks'/job['id'];out.mkdir(parents=True)
    reused=copy.deepcopy(result);reused.update(revision=doc.revision,simulated_revision=source['revision'],reused_source_job=source_job_id,
        equivalent_input_sha256=identity,current_export_epjson_sha256=digest(model),
        operation=dict(tool='reuse_energy_export_result',arguments=dict(project_id=doc.id,expected_revision=doc.revision,source_job_id=source_job_id)))
    receipt=dict(tool='reuse_energy_export_result',source_job_id=source_job_id,simulated_revision=source['revision'],requested_revision=doc.revision,
        actual_native_input_sha256=result['input_sha256'],current_export_epjson_sha256=digest(model),equivalent_input_sha256=identity,
        normalization='Strict solver input except diagnostic verbosity, independent context surface IDs, 9-decimal context coordinates and redundant collinear nodes within 1e-8 m. No material, weather, schedule, thermal geometry or shadow method differences accepted.')
    (out/'result.json').write_text(json.dumps(reused,ensure_ascii=False,indent=2));(out/'reuse-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2))
    (out/'requested-project.json').write_text(doc.model_dump_json(indent=2))
    with zipfile.ZipFile(out/'check.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
        z.write(root/'check.zip','original-native-run.zip')
        for name in ['result.json','reuse-receipt.json','requested-project.json']:z.write(out/name,name)
    job.update(status='complete',scope='full',period='annual',progress='Ověřený shodný roční výpočet znovu použit',result=reused,
        artifact_url=f'/api/jobs/{job["id"]}/energy-export-check');store.put_job(job)
    return job
