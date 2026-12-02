"""Three source-declared D0 causal probes, never a production/default change.

Prepare freezes only source inputs. Run never opens vendor output. Compare can
open vendor files only after the complete three-call own execution receipt.
"""
from pathlib import Path
from datetime import datetime,timezone
from time import perf_counter
import argparse,copy,csv,gzip,hashlib,json,math,os,sys,zipfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']:os.environ[key]='1'
from scripts import run_penb_closure_document as common
BASE=ROOT/'artifacts/penb-closure-2026-10-26'
def stamp():return datetime.now(timezone.utc).isoformat()
def digest(v):return hashlib.sha256(common.canonical(v)).hexdigest()
def diff(a,b,path=''):
    if type(a)!=type(b):return [path]
    if isinstance(a,dict):return [p for k in sorted(set(a)|set(b)) for p in ([path+'/'+k] if k not in a or k not in b else diff(a[k],b[k],path+'/'+k))]
    if isinstance(a,list):return [path] if len(a)!=len(b) else [p for i,(x,y) in enumerate(zip(a,b)) for p in diff(x,y,path+'/'+str(i))]
    return [path] if a!=b else []
def stripped_name(v):
    v=copy.deepcopy(v);v.pop('name');return v

def prepare(folder):
    from backend import epb_building,penb_project_adapter,penb_assessment_calc,store
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    def forbidden(*a,**kw):raise AssertionError('Source preparation must not invoke annual solvers or DB writes.')
    epb_building.calculate=forbidden;penb_assessment_calc.calculate=forbidden
    for k in ['connect','save','init','put_job']:setattr(store,k,forbidden)
    folder.mkdir(parents=True,exist_ok=False)
    source=BASE/'document/SC1D0-full002';archive=source/'replay.zip'
    with zipfile.ZipFile(archive) as z:
        raw={name:json.loads(gzip.decompress(z.read(key+'-physical-input.json.gz'))) for name,key in [('actual','actual'),('classification','reference'),('requirement','reference_requirement')]}
        cfg=Assessment.model_validate_json(z.read('configuration.json'));doc=Document.model_validate_json(z.read('project.json'))
        original_services=json.loads(gzip.decompress(z.read('services.json.gz')))
    assert diff(raw['classification'],raw['requirement'])==['/name']
    assert digest(stripped_name(raw['classification']))==digest(stripped_name(raw['requirement']))
    air_source=ROOT/'artifacts/penb-seasonal-completion-2026-10-25/thermal/air-density-normalization-audit.json'
    assert common.read(air_source)['conditional_algebra']['identified_native_Cvol_wh_m3k']==.33
    p_source=BASE/'systems/E-R3-set-lighting-save-001/208f797d6a5efca84981.stdout.txt'
    UI=json.loads(p_source.read_text(encoding='utf-8-sig'));p_controls=[]
    def walk(v):
        if isinstance(v,dict):
            if v.get('Class')=='ThunderRT6TextBox' and v.get('Id')==152 and v.get('Text')=='0,023':p_controls.append(v)
            for x in v.values():walk(x)
        elif isinstance(v,list):
            for x in v:walk(x)
    walk(UI);assert len(p_controls)==1 and p_controls[0]['Enabled'] is False
    p_contract_path=BASE/'systems/SC1D0-native-common-contract.json';p_contract=common.read(p_contract_path)
    assert 'nativep.023 quantization retained' in p_contract['preserved']['lighting']
    baseline_sources=common.source_map();store.DATA=source/'data'
    compiled0=penb_project_adapter.compile_project(doc,cfg)
    assert compiled0['actual'].model_dump(mode='json')==raw['actual']
    baseline_service_metadata_delta=diff(original_services,compiled0['services'])
    assert baseline_service_metadata_delta==['/zones/Z1/gain_sources_stage']
    # The saved orchestrator relabels the same zero-recovery source vectors
    # from base to actually-applied. It does not change any numeric service.
    normalized_services=copy.deepcopy(compiled0['services'])
    normalized_services['zones']['Z1']['gain_sources_stage']=original_services['zones']['Z1']['gain_sources_stage']
    assert common.canonical(normalized_services)==common.canonical(original_services)
    modified=cfg.model_copy(deep=True);before_p=modified.zones['Z1'].lighting_hourly.parameters.specific_power_w_m2_lx
    modified.zones['Z1'].lighting_hourly.parameters.specific_power_w_m2_lx=.023
    assert diff(cfg.model_dump(mode='json'),modified.model_dump(mode='json'))==['/zones/Z1/lighting_hourly/parameters/specific_power_w_m2_lx']
    compiled_p=penb_project_adapter.compile_project(doc,modified);p_actual=compiled_p['actual'].model_dump(mode='json')
    p_delta=diff(raw['actual'],p_actual)
    assert p_delta and all('/hours/' in q and (q.endswith('/internal_gains_w') or q.endswith('/internal_convective_fraction')) for q in p_delta)
    service_delta=diff(compiled0['services'],compiled_p['services'])
    allowed_service=['/zones/Z1/lighting_kwh/','/zones/Z1/base_internal_gains_w/','/zones/Z1/hourly_gain_sources_w/lighting/']
    assert service_delta and all(any(q.startswith(prefix) for prefix in allowed_service) for q in service_delta)
    inputs={}
    for role in ['actual','classification']:
        v=copy.deepcopy(raw[role]);assert v['zones'][0]['air_capacity_wh_m3k']==.3364511111111111
        assert v['zones'][0]['ground'] is None and not v['partitions'] and not v['air_links']
        v['zones'][0]['air_capacity_wh_m3k']=.33
        assert diff(v,raw[role])==['/zones/0/air_capacity_wh_m3k'];inputs['air33-'+role]=v
    inputs['p023-actual']=p_actual
    common.dump(folder/'p023-configuration.json',modified.model_dump(mode='json'))
    common.dump(folder/'p023-services.json',compiled_p['services']);common.dump(folder/'p023-changed-input-paths.json',p_delta)
    common.dump(folder/'p023-changed-service-paths.json',service_delta)
    common.dump(folder/'baseline-services.json',original_services)
    specs=[]
    for name,v in inputs.items():
        path=folder/(name+'-input.json');common.dump(path,v)
        specs.append(dict(name=name,path=path.name,sha256=common.sha(path),typed_input_sha256=hashlib.sha256(epb_building.Building.model_validate(v).model_dump_json().encode()).hexdigest()))
    for name,v in raw.items():common.dump(folder/('baseline-'+name+'-input.json'),v)
    assert common.source_map()==baseline_sources
    pre=dict(schema='SC1D0-source-declared-causal-probes/v1',prepared_at=stamp(),source_case='Fresh full002 fixture006; no numerical inputs from vendor output',source_archive=dict(path=str(archive.relative_to(ROOT)),sha256=common.sha(archive)),
        source_input_conventions=[dict(quantity='air_capacity_wh_m3k',before=.3364511111111111,after=.33,source=str(air_source.relative_to(ROOT)),sha256=common.sha(air_source),independently_identified_before_D0=True),dict(quantity='specific_power_w_m2_lx',before=before_p,after=.023,source=str(p_source.relative_to(ROOT)),sha256=common.sha(p_source),UI_control=p_controls[0],preservation_contract_sha256=common.sha(p_contract_path))],
        hypotheses=['Changing only the independently identified air scalar isolates the DEK ventilation operator convention.','Changing only the source-readback actual lighting p, then recompiling ProjectLighting/gains/mix, isolates the Energie input quantization effect.'],
        prepared_inputs=specs,backend_sources_sha256=baseline_sources,reference_requirement_deduplicated=dict(only_difference=['/name'],physical_hash_ignoring_display_name=digest(stripped_name(raw['classification']))),
        original_compiler_equals_frozen_actual_and_all_numeric_services=True,baseline_saved_services_metadata_only_delta=baseline_service_metadata_delta,p023_delta=dict(physical_paths=len(p_delta),physical_paths_sha256=common.sha(folder/'p023-changed-input-paths.json'),service_paths=len(service_delta),service_paths_sha256=common.sha(folder/'p023-changed-service-paths.json'),source_light_and_convective_mix_recompiled=True),
        exactly_three_annual_calls=3,native_outputs_loaded_before_own_execution=False,native_Q_or_temperatures_used_as_solver_inputs=False,numerical_annual_targets_not_used=True,climate_geometry_source_mass_flows_and_HVAC_unchanged=True,production_default_modified=False,normative_acceptance=False,can_issue=False)
    common.dump(folder/'predeclared.json',pre)
    print(json.dumps(dict(stage='prepared',predeclared_sha256=common.sha(folder/'predeclared.json'),planned_annual_calls=3,inputs=specs),indent=2))

def run(folder):
    from backend import epb_building
    pre=common.read(folder/'predeclared.json')
    if (folder/'execution-start.json').exists():raise FileExistsError('Do not repeat these three annual probes.')
    def guard():
        assert common.source_map()==pre['backend_sources_sha256']
        for row in pre['prepared_inputs']:assert common.sha(folder/row['path'])==row['sha256']
    guard();start=dict(started_at=stamp(),predeclared_sha256=common.sha(folder/'predeclared.json'),script_sha256=common.sha(Path(__file__)),native_outputs_loaded=False)
    common.dump(folder/'execution-start.json',start);results=[]
    for row in pre['prepared_inputs']:
        guard();case=epb_building.Building.model_validate_json((folder/row['path']).read_text());t=perf_counter();started=stamp()
        result=epb_building.calculate(case,include_hourly=True);guard()
        path=folder/(row['name']+'-result.json.gz');path.write_bytes(gzip.compress(common.canonical(result),mtime=0))
        hp=folder/(row['name']+'-hourly.csv')
        with hp.open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['hour_of_year','power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c']);w.writeheader()
            for n,h in enumerate(result['hourly'],1):w.writerow(dict(hour_of_year=n,**h['zones']['Z1']))
        results.append(dict(name=row['name'],started_at=started,finished_at=stamp(),elapsed_seconds=perf_counter()-t,result_path=path.name,result_sha256=common.sha(path),input_sha256=result['input_sha256'],own_heating_kwh=result['annual_heating_need_kwh'],matrix_residual_w=result['maximum_matrix_residual_w'],whole_zone_balance_error_w=result['maximum_whole_zone_balance_error_w']))
        print(json.dumps(dict(stage='own-annual-finished',name=row['name']),ensure_ascii=False),flush=True)
    guard();common.dump(folder/'execution-completed.json',{**start,'finished_at':stamp(),'predeclared_sha256':common.sha(folder/'predeclared.json'),'annual_calls':3,'cases':results,'backend_sources_sha256':pre['backend_sources_sha256'],'native_outputs_loaded':False,'production_default_modified':False,'normative_acceptance':False,'can_issue':False})

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--phase',choices=['prepare','run'],required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();(prepare if a.phase=='prepare' else run)(a.output.resolve())
