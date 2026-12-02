"""Reproducible, staged one-at-a-time EnergyPlus input screening.

No geometry or project approval is changed. Exact native annual solves are
reused by physical-input, weather and binary hashes. Foundation profiles are frozen
in stage 1: these are conditional effects, not a globally coupled uncertainty
interval. Missing/unavailable evidence remains an explicit parameter range.
"""
import copy,csv,json,os,re,shutil,signal,subprocess,time,threading
from concurrent.futures import ThreadPoolExecutor,as_completed
from functools import lru_cache
from pathlib import Path
from . import energy,ground,store
from .models import Model,Document
from pydantic import Field,model_validator
from typing import Literal

METHOD='native-energyplus-oat-direct-15min-v3'
TIMESTEPS=4
DEFINITIONS={
 'wall_u':('Zdivo', 'W/m²K',.4,1.8,'Základní zdivo a jeho odpor nejsou doložené; 1 cm tepelné omítky neznamená silnou izolaci.','Typ a tloušťka zdiva, fotografie z rekonstrukce nebo dostupná dokumentace.'),
 'floor_u':('Podlaha k zemině','W/m²K',.2,1.2,'Izolace pod podlahovkou a skladba základové desky jsou neznámé.','Izolace pod podlahovkou: materiál a přibližná tloušťka; fotografie nebo faktura.'),
 'air_changes':('Větrání a netěsnosti','h⁻¹',.2,1.,'Souhrnná stálá výměna vzduchu je pracovní náhrada větrání okny a netěsností, nikoli měření.','Režim větrání; případně měření vzduchotěsnosti s převodem na provozní infiltraci.'),
 'setpoint':('Teplota vytápění','°C',19.,23.,'Skutečné požadované teploty nejsou známé.','Několik zimních záznamů teplot v obytných místnostech a nastavení regulace.'),
 'roof_insulation_mm':('Tloušťka vaty ve střeše','mm',150.,250.,'Uživatel odhaduje 200 mm vaty ve šikminách; ±50 mm je pracovní interval, ne interval spolehlivosti.','Přibližné ověření tloušťky v dostupném místě nebo fotografie instalace.'),
 'window_u':('Tepelná prostupnost oken','W/m²K',.8,1.4,'Dřevěná trojskla jsou popsaná, konkrétní Uw celého okna není doložené.','Výrobce/model oken, objednávka nebo technický list s Uw.'),
 'shgc':('Solární faktor skel','–',.35,.65,'Solární faktor není rozpoznatelný ze vzhledu trojskla.','Technický list s hodnotou g; posoudit i vliv na chlazení.'),
 'door_u':('Dveře a garážová vrata','W/m²K',1.,3.,'Dřevěné dveře a pravděpodobně izolovaná kovová vrata mají společný ekvivalentní parametr MVP.','Štítek nebo typ dveří/vrat; při větším vlivu rozdělit tyto výplně.'),
 'gains_w_m2':('Vnitřní tepelné zisky','W/m²',1.,6.,'Souhrnná konstanta nahrazuje osoby, spotřebiče a jejich časový režim.','Počet osob, přítomnost doma a průběh spotřeby elektřiny po odečtení FVE a TUV.'),
 'ground_offset_c':('Teploty styku se zeminou','°C',-2.,2.,'Posun celého sezónního profilu ±2 °C je samostatný scénář chyby hranice, ne místní půdní měření.','Nejprve zpřesnit skladbu podlahy, kontakt se svahem a spřažení půdy; měření půdy je volitelné.'),
 'garage_heating':('Vytápění garáže','zap/vyp',0.,1.,'Uživatel uvádí, že garáž může být vytápěná; skutečný režim neznáme.','Stačí slovní potvrzení běžného vytápění garáže nebo teplotní záznam.'),
}
LIMITS={'wall_u':(.1,3.),'floor_u':(.1,3.),'air_changes':(.05,3.),'setpoint':(12.,26.),'roof_insulation_mm':(0.,600.),'window_u':(.4,6.),'shgc':(.05,.9),'door_u':(.2,5.),'gains_w_m2':(0.,30.),'ground_offset_c':(-5.,5.),'garage_heating':(0.,1.)}

class Parameter(Model):
    key:str
    low:float
    high:float
    availability:Literal['unknown','estimated','unavailable','provided']='unknown'
    note:str=Field(default='',max_length=2000)
    @model_validator(mode='after')
    def bounds(self):
        if self.key not in DEFINITIONS:raise ValueError('Nepodporovaný parametr citlivosti: '+self.key)
        lo,hi=LIMITS[self.key]
        if not lo<=self.low<=self.high<=hi:raise ValueError('Neplatné rozmezí parametru '+self.key)
        if self.key=='garage_heating' and any(v not in (0,1) for v in (self.low,self.high)):raise ValueError('Vytápění garáže je zap/vyp, 0 nebo 1.')
        return self

class Configuration(Model):
    parameters:list[Parameter]=Field(max_length=11)
    include_variants:bool=False
    @model_validator(mode='after')
    def unique(self):
        if len({p.key for p in self.parameters})!=len(self.parameters):raise ValueError('Duplicitní parametr citlivosti.')
        return self


def dump(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
def digest(data):return ground.digest(data)

def garage_ids(doc):
    from .geometry import thermal_rooms
    return [r.id for r in thermal_rooms(doc) if r.thermal_role=='conditioned' and ('garáž' in r.name.casefold() or 'garage' in r.name.casefold())]

def nominal(doc,key):
    return 0. if key=='ground_offset_c' else 1. if key=='garage_heating' else getattr(doc.settings,key)

def configuration(doc,strict=False):
    saved={p['key']:p for p in (doc.sensitivity or {}).get('parameters',[])}
    params=[]
    for key,(name,unit,lo,hi,basis,action) in DEFINITIONS.items():
        if key=='garage_heating' and not garage_ids(doc):continue
        value=nominal(doc,key)
        if key in saved:item=Parameter.model_validate(saved[key])
        else:item=Parameter(key=key,low=min(lo,value),high=max(hi,value),availability='estimated' if key=='roof_insulation_mm' else 'unknown',note=basis)
        if not item.low<=value<=item.high:
            if strict:raise ValueError(f'Rozmezí {name} musí zahrnovat aktuální hodnotu {value:g}.')
            item=item.model_copy(update=dict(low=min(item.low,value),high=max(item.high,value),note=item.note+f' Nový nominální údaj {value:g} rozšířil starší interval; rozsah znovu posoudit.'))
        params.append({**item.model_dump(), 'name':name,'unit':unit,'nominal':value,'basis':basis,'next_action':action})
    return params

def configure(doc,parameters,include_variants=None):
    config=Configuration(parameters=[Parameter.model_validate(p) for p in parameters],include_variants=bool((doc.sensitivity or {}).get('include_variants',False) if include_variants is None else include_variants))
    draft=doc.model_copy(deep=True);draft.sensitivity=config.model_dump()
    configuration(draft,strict=True)
    return draft

def signature(doc):
    fields=['rooms','thermal_zones','thermal_roof','settings','plan_repair','building','site_context','ground_model']
    if (doc.sensitivity or {}).get('include_variants',False):fields.append('variants')
    data=doc.model_dump(mode='json',include=set(fields));data['settings'].pop('sensitivity_auto',None)
    from .weather_selection import resolve
    try:weather=fingerprint(Path(resolve(doc)['path']))
    except ValueError:weather=None
    return digest(dict(method=METHOD,model=data,parameters=configuration(doc),include_variants=(doc.sensitivity or {}).get('include_variants',False),weather_sha256=weather,binary_sha256=fingerprint(energy.binary()) if energy.binary().exists() else None))


@lru_cache(maxsize=32)
def cached_hash(path,size,mtime):return ground.file_hash(Path(path))
def fingerprint(path):
    info=path.stat();return cached_hash(str(path),info.st_size,info.st_mtime_ns)

def state(doc):
    sig=signature(doc);jobs=[j for j in store.jobs(doc.id) if j['kind']=='sensitivity']
    latest=next((j for j in jobs if j.get('input_signature')==sig and j['status']=='complete'),None)
    active=next((j for j in jobs if j.get('input_signature')==sig and j['status'] in ('queued','running')),None)
    historical=next((j for j in jobs if j['status']=='complete'),None)
    attempt=next((j for j in jobs if j.get('input_signature')==sig),None)
    return dict(project_id=doc.id,revision=doc.revision,auto=doc.settings.sensitivity_auto,parameters=configuration(doc),include_variants=(doc.sensitivity or {}).get('include_variants',False),
        current=bool(latest),job=active or latest or attempt or historical,result=(latest or historical or {}).get('result'),stale=bool(historical and not latest),
        policy='Nedostupné údaje ponechat v rozmezí, opakovaně je nevyžadovat. Po doplnění modelu analýzu aktualizovat. OAT není společný interval nejistoty.',
        untested=['Geometrie, tepelné mosty a časově proměnné větrání nejsou tímto screeningem měněny.','Kotel, skutečná podlahovka, TUV a FVE/baterie nejsou modelované; nelze je označit za málo významné jen proto, že zde nemají řádek.','Půdní profily zůstávají při změnách konstrukcí a provozu fixované; posun půdní teploty je oddělený test.'])


def patch(model,doc,changes):
    """Patch physical inputs only; preserve every vertex and counterpart face."""
    p=copy.deepcopy(model);s=doc.settings
    for key,value in changes.items():
        if key in ('wall_u','floor_u','door_u'):
            name=key[:-2];film={'wall':.17,'floor':.21,'door':.17}[name]
            p['Material'][name]['conductivity']=p['Material'][name]['thickness']/(1/value-film)
        elif key=='roof_insulation_mm':
            layers=p['Construction']['roof'];material='roof_existing_insulation'
            if value>0:
                if material not in p['Material']:
                    # Match the exporter's explicit insulation layer, not the
                    # core material or an extra variant layer.
                    p['Material'][material]=dict(roughness='MediumRough',thickness=value/1000,conductivity=s.insulation_lambda,density=30,specific_heat=1400,thermal_absorptance=.9,solar_absorptance=.6,visible_absorptance=.6)
                    seq=[v for k,v in sorted(layers.items(),key=lambda kv:0 if kv[0]=='outside_layer' else int(kv[0][6:]))]
                    seq.insert(max(0,len(seq)-1),material)
                    p['Construction']['roof']={('outside_layer' if i==0 else f'layer_{i+1}'):v for i,v in enumerate(seq)}
                else:p['Material'][material]['thickness']=value/1000
            elif material in p['Material']:
                seq=[v for k,v in sorted(layers.items(),key=lambda kv:0 if kv[0]=='outside_layer' else int(kv[0][6:])) if v!=material]
                p['Construction']['roof']={('outside_layer' if i==0 else f'layer_{i+1}'):v for i,v in enumerate(seq)};p['Material'].pop(material)
        elif key=='window_u':p['WindowMaterial:SimpleGlazingSystem']['glass']['u_factor']=value
        elif key=='shgc':p['WindowMaterial:SimpleGlazingSystem']['glass']['solar_heat_gain_coefficient']=value
        elif key=='setpoint':p['Schedule:Constant']['heating']['hourly_value']+=value-s.setpoint
        elif key=='air_changes':
            from .geometry import thermal_rooms
            rooms={r.id:r for r in thermal_rooms(doc)}
            for name,item in p['ZoneInfiltration:DesignFlowRate'].items():
                room=rooms[name]
                if room.thermal_role!='conditioned' or room.air_changes_override is not None:continue
                if item['design_flow_rate_calculation_method']=='Flow/Zone':item['design_flow_rate']*=value/s.air_changes
                else:item['air_changes_per_hour']=value
        elif key=='gains_w_m2':
            for item in p['OtherEquipment'].values():
                if item['design_level_calculation_method']=='EquipmentLevel':
                    if s.gains_w_m2: item['design_level']*=value/s.gains_w_m2
                    else:
                        zone=item['zone_or_zonelist_or_space_or_spacelist_name']
                        from .thermal_mesh import vector_area,vertices
                        floor=sum(abs(vector_area(vertices(v))[2]) for v in p['BuildingSurface:Detailed'].values() if v['zone_name']==zone and v['surface_type']=='Floor' and v['construction_name']!='open-passage')
                        item['design_level']=floor*value
                else:item['power_per_floor_area']=value
        elif key=='ground_offset_c':
            if 'Site:GroundTemperature:BuildingSurface' in p:
                for item in p['Site:GroundTemperature:BuildingSurface'].values():
                    for month in item:item[month]+=value
            else:
                for name in ['foundation-floor','foundation-wall']:
                    for d in p['Schedule:Compact'][name]['data']:
                        if isinstance(d['field'],(int,float)):d['field']+=value
        elif key=='garage_heating':
            for name in garage_ids(doc):
                if not value:p['ZoneHVAC:IdealLoadsAirSystem'][name].update(heating_limit='LimitCapacity',maximum_sensible_heating_capacity=0)
        else:raise ValueError('Nepodporovaná změna citlivosti: '+key)
    return p


def native(model,directory,weather,timeout=1800):
    directory.mkdir(parents=True,exist_ok=True);dump(directory/'input.epJSON',model)
    started=time.monotonic()
    with (directory/'process.log').open('w') as log:
        command=[str(energy.binary()),'-w',str(weather),'-d',str(directory),str(directory/'input.epJSON')]
        if shutil.which('nice'):command=['nice','-n','5',*command]
        proc=subprocess.Popen(command,cwd=directory,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        try:proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL);proc.wait();raise ValueError('Běh citlivosti překročil časový limit.')
    diag=(directory/'eplusout.err').read_text(errors='replace') if (directory/'eplusout.err').exists() else (directory/'process.log').read_text()
    if proc.returncode or re.search(r'\*\* (Severe|Fatal)',diag) or 'not fully enclosed' in diag or 'sunlit fraction schedule not found' in diag or 'Completed Successfully' not in diag:raise ValueError('EnergyPlus odmítl případ citlivosti: '+diag[-3000:])
    result=energy.read_results(directory/'eplusout.sql')
    return dict(**result,diagnostics=diag,seconds=round(time.monotonic()-started,2),input_sha256=ground.file_hash(directory/'input.epJSON'))


def quality(actual,reference):
    return {k:dict(reference_kwh=reference[k],screening_kwh=actual[k],difference_kwh=round(actual[k]-reference[k],3),relative_percent=round(100*(actual[k]-reference[k])/reference[k],4) if reference[k] else None) for k in ['heating_kwh','cooling_kwh']}


def rank(parameters,cases,reference):
    rows=[]
    for param in parameters:
        key=param['key'];values=[]
        for end in ['low','high']:
            run=cases.get(key+'-'+end)
            if run:values.append(dict(end=end,value=param[end],**run))
        if not values:continue
        bases=[reference['baseline']['heating_kwh'],*[x['baseline']['heating_kwh'] for x in values]]
        cools=[reference['baseline']['cooling_kwh'],*[x['baseline']['cooling_kwh'] for x in values]]
        variant_savings=[]
        for variant in reference:
            if variant=='baseline':continue
            differences=[reference['baseline']['heating_kwh']-reference[variant]['heating_kwh'],*[x['baseline']['heating_kwh']-x[variant]['heating_kwh'] for x in values]]
            variant_savings.append(dict(variant_id=variant,min_kwh=round(min(differences),2),max_kwh=round(max(differences),2),positive_in_tested_cases=min(differences)>0))
        base_saving=reference['baseline']['heating_kwh']-reference[next(k for k in reference if k!='baseline')]['heating_kwh'] if variant_savings else None
        savings=[v['min_kwh'] for v in variant_savings[:1]]+[v['max_kwh'] for v in variant_savings[:1]]
        hspan=max(bases)-min(bases);cspan=max(cools)-min(cools);percent=100*hspan/reference['baseline']['heating_kwh'] if reference['baseline']['heating_kwh'] else 0
        rows.append(dict(**param,heating_min_kwh=min(bases),heating_max_kwh=max(bases),heating_span_kwh=round(hspan,2),heating_span_percent=round(percent,2),cooling_min_kwh=min(cools),cooling_max_kwh=max(cools),cooling_span_kwh=round(cspan,2),
            saving_min_kwh=round(min([base_saving,*savings]),2) if savings else None,saving_max_kwh=round(max([base_saving,*savings]),2) if savings else None,
            priority='high' if percent>=10 else 'medium' if percent>=2 else 'low',variant_savings=variant_savings,endpoints_completed=len(values),
            action=('Podklad nedostupný: ponechat interval a testovat rozhodnutí napříč scénáři.' if param['availability']=='unavailable' else param['next_action']),cases=values))
    return sorted(rows,key=lambda r:r['heating_span_kwh'],reverse=True)


def solve_case(model,weather,weather_sha,root,key,changes,doc):
    compiled=patch(model,doc,changes)
    cache_id=digest(dict(method=METHOD,model=compiled,weather=weather_sha,binary=fingerprint(energy.binary())))
    directory=store.DATA/'sensitivity-cache/cases'/cache_id
    cache_file=directory/'result.json';cached=cache_file.exists()
    if cached:
        result=json.loads(cache_file.read_text())
        if ground.file_hash(directory/'input.epJSON')!=result['input_sha256']:raise ValueError('Změnil se archivovaný vstup citlivosti.')
    else:
        result=native(compiled,directory,weather);dump(cache_file,result)
    descriptor=dict(case_key=key,changes=changes,cache_id=cache_id,cached=cached,**result)
    dump(root/(key+'.json'),descriptor)
    return {k:v for k,v in descriptor.items() if k not in ('diagnostics','monthly')}


def monitor_progress(job_id,stop=None):
    """Publish real native run dates, atomically preserving worker-owned results."""
    stop=stop or threading.Event()
    try:
        job=store.get_job(job_id);root=store.DATA/'sensitivity'/job_id
        doc=Document.model_validate_json((root/'project.json').read_text())
        src=store.DATA/'runs'/job['source_job_id'];weather_sha=fingerprint(root/'weather.epw');tasks=[]
        models={key:json.loads((src/key/'input.epJSON').read_text()) for key in ['baseline',*([v.id for v in doc.variants] if (doc.sensitivity or {}).get('include_variants',False) else [])]}
        for param in configuration(doc):
            if param['low']==param['high']:continue
            for end in ['low','high']:
                for key,model in models.items():
                    cid=digest(dict(method=METHOD,model=patch(model,doc,{param['key']:param[end]}),weather=weather_sha,binary=fingerprint(energy.binary())))
                    tasks.append((param['name'],end,key,store.DATA/'sensitivity-cache/cases'/cid))
        while not stop.is_set():
            current=store.get_job(job_id)
            if current['status'] not in ('queued','running'):return
            active=[]
            for name,end,key,path in tasks:
                if (path/'result.json').exists() or not (path/'process.log').exists():continue
                with (path/'process.log').open('rb') as f:
                    f.seek(0,2);size=f.tell();f.seek(max(0,size-4096));tail=f.read().decode(errors='replace')
                dates=re.findall(r'(?:Starting|Continuing) Simulation at (\d{2}/\d{2}/\d{4})',tail)
                active.append(dict(parameter=name,end=end,variant=key,date=dates[-1] if dates else None,phase='annual' if dates else 'initializing'))
            count=(current.get('result') or {}).get('completed_cases',0);total=(current.get('result') or {}).get('total_cases',len(tasks))
            message=f'Citlivost {count}/{total} · {len(active)} ročních běhů ve výpočtu' if active else current['progress']
            # Only these fields are changed. A completion concurrent with this
            # update cannot be overwritten by a stale copy of the whole job.
            with store.connect() as c:
                c.execute("UPDATE jobs SET document=json_set(document,'$.native_progress',json(?),'$.progress',?) WHERE id=? AND json_extract(document,'$.status')='running'",(json.dumps(active,ensure_ascii=False),message,job_id))
            stop.wait(10)
    except Exception:
        # Display metadata must never stop a valid annual solver job.
        return


def execute(job,doc,source_job_id=None):
    """Immutable project snapshot; all scenarios are separate native annual runs."""
    with energy.SOLVER_LOCK:
        try:
            sig=signature(doc)
            job.update(status='running',input_signature=sig,worker_pid=os.getpid(),progress='Příprava citlivostní analýzy');store.put_job(job)
            root=store.DATA/'sensitivity'/job['id'];root.mkdir(parents=True,exist_ok=True)
            for path in ['backend/sensitivity.py','backend/energy.py','backend/ground.py','backend/models.py','scripts/replay_sensitivity.py']:
                target=root/'source'/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(store.ROOT/path,target)
            dump(root/'project.json',doc.model_dump(mode='json'))
            params=configuration(doc);dump(root/'parameters.json',params)
            source=store.get_job(source_job_id) if source_job_id else next((j for j in store.jobs(doc.id) if j['kind']=='simulation' and j['status']=='complete'),None)
            if not source or source['project_id']!=doc.id or source['kind']!='simulation' or source['status']!='complete':raise ValueError('Citlivost vyžaduje dokončenou referenční simulaci stejného modelu.')
            job['source_job_id']=source['id']
            src=store.DATA/'runs'/source['id']
            version=subprocess.check_output([str(energy.binary()),'--version'],text=True,timeout=10).strip()
            if source['result'].get('solver') and source['result']['solver']!=version:raise ValueError('Verze solveru neodpovídá referenci; přepočítejte referenční simulaci.')
            from .weather_selection import resolve
            weather=resolve(doc);weather_sha=ground.file_hash(weather['path'])
            if ground.file_hash(src/'weather.epw')!=weather_sha:raise ValueError('Referenční počasí se změnilo.')
            shutil.copyfile(src/'weather.epw',root/'weather.epw')
            models={};authoritative={v['id']:v for v in source['result']['variants']}
            # All configured measures are considered, not just the first one.
            for variant in [None,*(doc.variants if (doc.sensitivity or {}).get('include_variants',False) else [])]:
                key=variant.id if variant else 'baseline'
                current,_=energy.epjson(doc,variant,weather)
                original=json.loads((src/key/'input.epJSON').read_text())
                if current!=original:raise ValueError('Referenční simulace neodpovídá aktuálnímu fyzikálnímu modelu. Nejdříve přepočítejte referenci.')
                if authoritative[key].get('input_sha256') and ground.file_hash(src/key/'input.epJSON')!=authoritative[key]['input_sha256']:raise ValueError('Vstup referenční simulace se změnil.')
                models[key]=original
            def progress(message):job['progress']=message;store.put_job(job)
            references={};validation={}
            # The immutable original native run is already the exact reference.
            # Do not introduce another solar model or temporal discretization.
            for key,model in models.items():
                original=src/key
                diagnostic=(original/'eplusout.err').read_text()
                if re.search(r'\*\* (Severe|Fatal)',diagnostic) or 'not fully enclosed' in diagnostic or 'Completed Successfully' not in diagnostic:
                    raise ValueError('Referenční simulace nemá platnou diagnostiku.')
                result=dict(**energy.read_results(original/'eplusout.sql'),diagnostics=diagnostic,input_sha256=ground.file_hash(original/'input.epJSON'))
                validation[key]=quality(result,authoritative[key])
                if any(abs(v['difference_kwh'])>.02 for v in validation[key].values()):raise ValueError('Uložené výsledky reference neodpovídají jejímu SQL.')
                cache_id=digest(dict(method=METHOD,model=model,weather=weather_sha,binary=fingerprint(energy.binary())))
                directory=store.DATA/'sensitivity-cache/cases'/cache_id;directory.mkdir(parents=True,exist_ok=True)
                for name in ['input.epJSON','eplusout.err','eplusout.sql','process.log']:shutil.copyfile(original/name,directory/name)
                dump(directory/'result.json',result)
                references[key]=dict(cache_id=cache_id,case_key='reference-'+key,changes={},cached=True,**{k:v for k,v in result.items() if k not in ('diagnostics','monthly')})
                dump(root/('reference-'+key+'.json'),references[key])
            cases={};completed=0;total=sum(2 for p in params if p['low']!=p['high']) * len(models)
            base_result=dict(method=METHOD,stage='conditional-screening',revision=doc.revision,input_signature=sig,source_job_id=source['id'],source_revision=source['revision'],test_mode=True,
                weather_sha256=weather_sha,native_binary_sha256=fingerprint(energy.binary()),solver=version,reference=references,authoritative_reference={k:{x:v[x] for x in ('heating_kwh','cooling_kwh')} for k,v in authoritative.items()},validation=validation,parameters=params,completed_cases=0,total_cases=total,rankings=[],
                assumptions=['Pracovní rozmezí nejsou intervaly pravděpodobnosti ani požadavky na dodání dokumentace. Pořadí závisí na šířce zvolených intervalů; po nových informacích se může změnit.',
                    'Jednofaktorový OAT screening: každý řádek mění jeden údaj, ostatní včetně základů zůstávají stejné. Šířky se nesčítají do celkové nejistoty a nejsou procenty vysvětlené variability.',
                    'Plný nativní EnergyPlus v původním 15minutovém kroku. Každý případ zachovává všechny stínicí objekty, geometrii a stejné počasí. Původní běh ani projekt nemění.',
                    'Sezónní teploty zeminy zůstávají při změně U/provozu fixované. Posun zeminy ±2 °C je samostatný scénář chyby hranice. Vysoce významné vazby konstrukce–zemina vyžadují následné spřažené ověření.',
                    'Kotel, skutečná podlahovka, TUV, FVE, tepelné mosty, geometrické chyby a časové rozvrhy nejsou tímto pořadím posouzeny. Chybějící položka není důkaz malého vlivu.',
                    'Nedostupný významný údaj zůstává v rozpětí. Opatření je vhodné ověřit napříč scénáři; nelze vynucovat nedostupné podklady.'])
            job['result']=base_result;progress(f'Citlivost 0/{total} · příprava souběžných ročních scénářů')
            monitor_stop=threading.Event()
            threading.Thread(target=monitor_progress,args=(job['id'],monitor_stop),daemon=True).start()
            tasks={}
            # Independent annual solves; leave CPU capacity for the local UI.
            # The reference and all parameters are immutable during this job.
            with ThreadPoolExecutor(max_workers=max(1,min(8,(os.cpu_count() or 2)-2)),thread_name_prefix='sensitivity') as workers:
                for param in params:
                    if param['low']==param['high']:continue
                    for end in ('low','high'):
                        case_key=param['key']+'-'+end;cases[case_key]={}
                        for key,model in models.items():
                            f=workers.submit(solve_case,model,root/'weather.epw',weather_sha,root,case_key+'-'+key,{param['key']:param[end]},doc)
                            tasks[f]=(param,case_key,key)
                for f in as_completed(tasks):
                    param,case_key,key=tasks[f];cases[case_key][key]=f.result();completed+=1
                    ready={k:v for k,v in cases.items() if all(x in v for x in models)}
                    base_result.update(completed_cases=completed,rankings=rank(params,ready,references))
                    progress(f"Citlivost {completed}/{total} · dokončeno {param['name']} · {key}")
                    job['result']=base_result;store.put_job(job);dump(root/'results-partial.json',base_result)
            base_result.update(completed_cases=completed,stage='complete-conditional-screening',cases=cases,
                next_steps=[dict(key=r['key'],priority=r['priority'],availability=r['availability'],action=r['action']) for r in base_result['rankings']],
                not_combined_interval=True,unavailable_policy='Ponechat odůvodněné rozpětí; porovnat rozhodnutí napříč scénáři; nedotazovat opakovaně nedostupné údaje.')
            dump(root/'results.json',base_result)
            with (root/'ranking.csv').open('w') as f:
                w=csv.writer(f);w.writerow(['parameter','name','low','nominal','high','unit','availability','heating_min_kWh','heating_max_kWh','heating_span_kWh','heating_span_percent','cooling_span_kWh','saving_min_kWh','saving_max_kWh'])
                for r in base_result['rankings']:w.writerow([r[k] for k in ['key','name','low','nominal','high','unit','availability','heating_min_kwh','heating_max_kwh','heating_span_kwh','heating_span_percent','cooling_span_kwh','saving_min_kwh','saving_max_kwh']])
            job.update(status='complete',progress='Citlivostní analýza dokončena',result=base_result,finished=store.now());store.put_job(job)
            monitor_stop.set()
        except Exception as exc:
            job.update(status='failed',progress='Citlivostní analýza se nezdařila',error=str(exc)[:14000]);store.put_job(job)


PACKAGE_LOCK=threading.Lock()


def package(project_id,job_id):
    with PACKAGE_LOCK:return _package(project_id,job_id)


def _package(project_id,job_id):
    """Bundle exact solver inputs and provenance; never recompute on export."""
    import zipfile
    job=store.get_job(job_id)
    if job['project_id']!=project_id or job['kind']!='sensitivity' or job['status']!='complete':raise ValueError('Balíček vyžaduje dokončenou citlivost tohoto projektu.')
    root=store.DATA/'sensitivity'/job_id
    result=json.loads((root/'results.json').read_text())
    folder=store.DATA/'packages';folder.mkdir(exist_ok=True)
    target=folder/('sensitivity-'+job_id+'.zip')
    if target.exists():return target
    entries={p.name:p for p in root.iterdir() if p.is_file() and p.suffix in ('.json','.csv','.epw')}
    for name in ['report.html','sensitivity.png','sensitivity.svg']:
        if (root/name).exists():entries[name]=root/name
    descriptors=[*result['reference'].values(),*[v for case in result['cases'].values() for v in case.values()]]
    for case in descriptors:
        cid=case['cache_id']
        if not re.fullmatch('[a-f0-9]{64}',cid) or ground.file_hash(store.DATA/'sensitivity-cache/cases'/cid/'input.epJSON')!=case['input_sha256']:raise ValueError('Změnil se nativní vstup některého případu.')
    for cid in {d['cache_id'] for d in descriptors}:
        if not re.fullmatch('[a-f0-9]{64}',cid):raise ValueError('Neplatný identifikátor případu.')
        case=store.DATA/'sensitivity-cache/cases'/cid
        for name in ['input.epJSON','result.json','eplusout.err','eplusout.sql','process.log']:entries['cases/'+cid+'/'+name]=case/name
    source=store.DATA/'runs'/result['source_job_id']
    for key in result['reference']:
        for name in ['input.epJSON','eplusout.err','eplusout.sql']:entries['reference/'+key+'/'+name]=source/key/name
    for path in ['backend/sensitivity.py','backend/energy.py','backend/ground.py','backend/models.py','scripts/replay_sensitivity.py']:
        entries['source/'+path]=root/'source'/path
    readme='''RE:BUILD · opakovatelná citlivostní analýza\n\nJednofaktorové pracovní scénáře v 15min kroku. Nejde o pravděpodobnostní ani společný interval nejistoty. Sezónní profily základů jsou zmrazené; půdní teplotní posun je samostatný scénář. Model počítá Ideal Loads, nikoli spotřebu plynu/TUV/FVE.\n\nresults.json: skutečné výsledky, pořadí, původ a kontrola numerické shody. parameters.json: intervaly a dostupnost. project.json: přesný neschválený snapshot. cases/: jednoznačné nativní vstupy, SQL a diagnostiky. weather.epw: stejné počasí; každý input.epJSON zachovává celý původní model stínění. reference/: původní výpočet se všemi stínicími objekty.\n\nOpakování bez aplikace: python3 source/scripts/replay_sensitivity.py --bundle . --energyplus /cesta/k/energyplus --case <cache_id> --output /cesta/k/nove/slozce\nVyžaduje shodnou verzi EnergyPlus uvedenou v manifestu. Nejprve ověřuje hashe balíčku. Žádné soubory SUNIO nemění.\n'''
    manifest=dict(method=METHOD,job_id=job_id,project_id=project_id,revision=result['revision'],native_binary_sha256=ground.file_hash(energy.binary()),files={n:ground.file_hash(p) for n,p in entries.items()})
    temporary=target.with_suffix('.tmp')
    with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for name,path in entries.items():z.write(path,name)
        z.writestr('README.txt',readme);z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    temporary.replace(target)
    return target
