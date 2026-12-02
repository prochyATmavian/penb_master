"""Weather-driven monthly foundation temperatures from the native E+ Basement solver.

The auxiliary equivalent foundation retains A/exposed-P and mean burial depth.
Its minimum exterior resistance is allocated from the existing construction,
then the interface temperature is corrected across it. The main layers stay intact.
Undisturbed EPW soil temperatures are evidence, never a floor boundary shortcut.
"""
import calendar
import csv
import hashlib
import json
import math
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

from . import store
from .thermal_mesh import vertices, vector_area

DOC_URL='https://bigladdersoftware.com/epx/docs/26-1/auxiliary-programs/auxiliary-programs.html#using-ground-temperatures-with-basements'
WEATHER_URL='https://climate.onebuilding.org/'
METHOD='energyplus-basement-monthly-v1'
SLAB_METHOD='energyplus-slab-monthly-v1'
AUXILIARY_EXTERIOR_R=.001  # Native Basement rejects zero, although its guide allows it.


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def model_hash(model):
    # A persisted Pydantic roundtrip may turn 21 into 21.0. They are the
    # SAME physical input; never discard a native profile for JSON formatting.
    def numbers(v):
        if isinstance(v,bool):return v
        if isinstance(v,(int,float)):return float(v)
        if isinstance(v,dict):return {k:numbers(x) for k,x in v.items()}
        if isinstance(v,list):return [numbers(x) for x in v]
        return v
    return digest(numbers({k:v for k,v in model.items() if k!='Site:GroundTemperature:BuildingSurface'}))


def legacy_model_hash(model):
    return digest({k:v for k,v in model.items() if k!='Site:GroundTemperature:BuildingSurface'})


def soil(doc):
    return {k:getattr(doc.settings,k) for k in ('soil_conductivity','soil_density','soil_specific_heat')}


def weather_data(weather):
    with Path(weather['path']).open(encoding='utf-8-sig') as f:
        header=[next(f).strip().split(',') for _ in range(8)]
    ground=header[3]
    if ground[0]!='GROUND TEMPERATURES':raise ValueError('EPW neobsahuje hlavičku teplot zeminy.')
    profiles=[]
    for i in range(int(ground[1] or 0)):
        row=ground[2+16*i:18+16*i]
        vals=list(map(float,row[4:16]))
        if len(vals)!=12 or not all(math.isfinite(t) for t in vals):raise ValueError('Neplatný měsíční profil zeminy v EPW.')
        profiles.append(dict(depth_m=float(row[0]),monthly_c=vals))
    return dict(station={k:v for k,v in weather.items() if k!='path'},sha256=file_hash(weather['path']),
        undisturbed_profiles=profiles,comments=[','.join(h[1:]) for h in header[5:7]],source_url=WEATHER_URL,
        interpretation='Teploty nenarušené zeminy jsou vypočtené z počasí, nikoli měřené pod tímto domem; do hranice podlah se přímo nepřebírají.')


def foundation_geometry(model):
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    fs=model['BuildingSurface:Detailed']
    contact={name:s for name,s in fs.items() if s['outside_boundary_condition']=='Ground'}
    floors={k:s for k,s in contact.items() if s['surface_type']=='Floor'}
    walls={k:s for k,s in contact.items() if s['surface_type']=='Wall'}
    if not floors:raise ValueError('Sezónní výpočet vyžaduje kontaktní základovou desku.')
    zmin=min(v[2] for s in floors.values() for v in vertices(s))
    if any(abs(v[2]-zmin)>1e-5 for s in floors.values() for v in vertices(s)):
        raise ValueError('Sezónní ekvivalent zatím podporuje jednu společnou úroveň základové desky.')
    lines=[]
    for s in fs.values():
        if s['surface_type']!='Wall' or s['outside_boundary_condition'] not in ('Ground','Outdoors'):continue
        vv=vertices(s)
        for i,a in enumerate(vv):
            b=vv[(i+1)%len(vv)]
            if abs(a[2]-zmin)<1e-5 and abs(b[2]-zmin)<1e-5 and math.dist(a,b)>1e-6:
                lines.append(LineString([a[:2],b[:2]]))
    perimeter=unary_union(lines).length
    floor_area=sum(float(math.dist((0,0,0),vector_area(vertices(s)))) for s in floors.values())
    wall_area=sum(float(math.dist((0,0,0),vector_area(vertices(s)))) for s in walls.values())
    if perimeter<=0:raise ValueError('Nelze určit vnější obvod základů bez společné stěny.')
    weights={}
    for s in contact.values():weights[s['zone_name']]=weights.get(s['zone_name'],0)+float(math.dist((0,0,0),vector_area(vertices(s))))
    return dict(foundation_kind='basement' if walls else 'slab',floor_area_m2=floor_area,ground_wall_area_m2=wall_area,exposed_perimeter_m=perimeter,
        area_perimeter_ratio_m=floor_area/perimeter,equivalent_burial_depth_m=wall_area/perimeter,
        contact_zone_weights_m2=weights,floor_constructions=sorted({s['construction_name'] for s in floors.values()}),
        wall_constructions=sorted({s['construction_name'] for s in walls.values()}),
        approximation='Plocha / vnější obvod bez vytápěného souseda; svah nahrazen průměrnou hloubkou zapuštěných stěn. Nejde o přesný 3D půdní profil.')


def indoor_profile(sql,weights):
    with sqlite3.connect(sql) as c:
        rows=c.execute("""SELECT d.KeyValue,t.Month,AVG(r.Value) FROM ReportData r
          JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex=d.ReportDataDictionaryIndex
          JOIN Time t ON t.TimeIndex=r.TimeIndex WHERE COALESCE(t.WarmupFlag,0)=0
          AND d.Name='Zone Mean Air Temperature' AND d.ReportingFrequency='Hourly'
          GROUP BY d.KeyValue,t.Month""").fetchall()
    weights={k.lower():v for k,v in weights.items()}; result=[]
    for month in range(1,13):
        values={zone.lower():value for zone,m,value in rows if m==month and zone.lower() in weights}
        if set(values)!=set(weights):raise ValueError('Referenční běh nemá úplné měsíční teploty kontaktních zón.')
        result.append(sum(values[k]*v for k,v in weights.items())/sum(weights.values()))
    return result


def equivalent_material(model,name,thickness):
    construction=model['Construction'][name]
    layers=[model['Material'][v] for k,v in sorted(construction.items(),key=lambda x:0 if x[0]=='outside_layer' else int(x[0][6:]))]
    resistance=sum(x['thickness']/x['conductivity'] for x in layers)
    mass=sum(x['density']*x['thickness'] for x in layers)
    capacity=sum(x['density']*x['specific_heat']*x['thickness'] for x in layers)
    return dict(thickness=thickness,conductivity=thickness/resistance,density=mass/thickness,specific_heat=capacity/mass,
        resistance_m2k_w=resistance,areal_heat_capacity_j_m2k=capacity)


def make_input(doc,model,geometry,indoor):
    if geometry['floor_constructions']!=['floor'] or geometry['wall_constructions']!=['wall']:
        raise ValueError('Ekvivalent zeminy vyžaduje shodnou skladbu základové desky a zapuštěných stěn.')
    wall=equivalent_material(model,'wall',doc.settings.wall_thickness_m)
    floor=equivalent_material(model,'floor',doc.settings.floor_thickness_m)
    wall['auxiliary_wall_conductivity']=wall['thickness']/(wall['resistance_m2k_w']-AUXILIARY_EXTERIOR_R)
    wall['allocated_exterior_resistance_m2k_w']=AUXILIARY_EXTERIOR_R
    if wall['thickness']<.2 or not 0<floor['thickness']<=.25:
        raise ValueError('Basement podporuje ekvivalentní stěnu nejméně 0,2 m a desku nejvýše 0,25 m.')
    props=soil(doc)
    text=f'''! RE:BUILD equivalent foundation; all assembly resistance included in MatlProps.
SimParameters,0.1,30;
MatlProps,6,
{wall['density']},{floor['density']},311,{props['soil_density']},2000,449,
{wall['specific_heat']},{floor['specific_heat']},1530,{props['soil_specific_heat']},720,1530,
{wall['auxiliary_wall_conductivity']},{floor['conductivity']},0.09,{props['soil_conductivity']},1.9,0.12;
! Allocate native minimum REXT from the full wall R, never add insulation.
! Output is at wall/insulation interface; subtract heat flux * REXT to obtain outer face.
Insulation,{AUXILIARY_EXTERIOR_R},TRUE;
SurfaceProps,.16,.40,.94,.86,6,.25,TRUE;
BldgData,{wall['thickness']},{floor['thickness']},.3,.2,.1;
Interior,TRUE,.92,4.04,3.08,6.13,9.26,8.29;
ComBldg,{','.join(str(t) for t in indoor)},0;
EquivSlab,{geometry['area_perimeter_ratio_m']},TRUE;
EquivAutoGrid,15,{floor['thickness']},{geometry['equivalent_burial_depth_m']};
'''
    return text,dict(wall=wall,floor=floor)


def read_profile(directory,stdout):
    diagnostics=(directory/'eplusout.err').read_text(errors='replace')
    # The preprocessor can exit zero on fatal input or unconverged iterations.
    severe_summary=re.search(r'(\d+) Severe Errors',diagnostics)
    if re.search(r'\*\* (Severe|Fatal)',diagnostics) or (severe_summary and int(severe_summary[1])) or not re.search(r'3-D Solution Has Converged',stdout,re.I):
        raise ValueError('Výpočet zeminy selhal nebo nedosáhl konvergence: '+(diagnostics+'\n'+stdout[-2000:]))
    rows=list(csv.reader((directory/'MonthlyResults.csv').open()))
    values=[]
    for row in rows:
        try:
            if len(row)>=14 and 1<=int(row[0])<=12:values.append([float(v) for v in row[:14]])
        except ValueError:continue
    if len(values)!=12 or [int(v[0]) for v in values]!=list(range(1,13)):
        raise ValueError('Basement nevrátil 12 kompletních měsíců.')
    return dict(floor_monthly_c=[v[4] for v in values],wall_monthly_c=[v[2]-v[11]*AUXILIARY_EXTERIOR_R for v in values],
        wall_upper_monthly_c=[v[6]-v[12]*AUXILIARY_EXTERIOR_R for v in values],wall_lower_monthly_c=[v[8]-v[13]*AUXILIARY_EXTERIOR_R for v in values],
        auxiliary_exterior_resistance_m2k_w=AUXILIARY_EXTERIOR_R,
        converged=True,iterations=max(map(int,re.findall(r'Year:\s+(\d+)',stdout))),diagnostics=diagnostics)


def native_program(kind):
    from . import energy
    name='Slab' if kind=='slab' else 'Basement'
    candidates=[energy.binary().parent/'PreProcess/GrndTempCalc',energy.SUNIO_RUNTIME/'energyplus/PreProcess/GrndTempCalc']
    for folder in candidates:
        native=folder/name;idd=folder/(name+'GHT.idd')
        if native.is_file() and idd.is_file():
            pinned=energy.binary().parent/(name+'GHT.idd')
            if pinned.is_file() and file_hash(pinned)!=file_hash(idd):raise ValueError('Pomocný půdní solver má jiné než připnuté IDD26.1.')
            return native,idd
    raise ValueError('Nativní preprocesor EnergyPlus '+name+' není dostupný.')


def reference_root(reference,project_id,baseline_only=False):
    if not reference or reference['status']!='complete' or reference['project_id']!=project_id:
        raise ValueError('Vyžaduje se dokončená reference stejného projektu.')
    if reference['kind'] in ('simulation','ground-reference'):return store.DATA/'runs'/reference['id'],False
    r=reference.get('result') or {}
    if (reference['kind']=='energy-export-check' and baseline_only and r.get('annual_result')
        and r.get('scope')=='full' and r.get('severe_errors')==0 and not r.get('reused_source_job')
        and r.get('shading_diagnostics',{}).get('thermal_receivers_valid') and r.get('shading_diagnostics',{}).get('receiver_ids_verified')):
        return store.DATA/'energy-checks'/reference['id'],True
    raise ValueError('Reference musí být úplná simulace, nebo původní úspěšný plný roční export-check s baseline_only=true; krátký běh či převzatý výsledek nestačí.')


def automatic_reference(parent,doc,baseline_only=False):
    """Generate missing indoor reference temperatures, never request soil data.

    The constant boundary exists only in this isolated auxiliary snapshot.
    It is not saved into the user's project or presented as a final result.
    """
    from . import energy,calculation_review,source_data
    source_data.require_ready(doc)
    draft=doc.model_copy(deep=True)
    draft.settings.ground_mode='constant'
    draft.ground_model=None
    if baseline_only:draft.variants=[]
    # Validate methods and native availability for every actual scenario first.
    for variant in [None,*draft.variants]:
        model,_=energy.epjson(draft,variant,apply_ground=False)
        geometry=foundation_geometry(model)
        native_program(geometry['foundation_kind'])
    reviewed=calculation_review.report(draft)
    if not reviewed['ready']:raise ValueError('Referenci zeminy blokují vstupy budovy: '+str(reviewed['blockers']))
    reference=store.new_job(doc.id,'ground-reference',doc.revision)
    reference.update(test_mode=True,parent_job_id=parent['id'],
        test_scope='Auxiliary constant-ground annual reference for deriving monthly indoor temperatures; NOT the final building calculation.',
        reference_ground_temperature_c=draft.settings.ground_temperature)
    calculation_review.save_snapshot(reference,reviewed)
    parent.update(reference_job_id=reference['id'],progress='Odvození zeminy · referenční roční výpočet všech požadovaných variant')
    store.put_job(parent)
    energy.compare(reference,draft)
    if reference['status']!='complete':raise ValueError('Pomocný referenční výpočet zeminy selhal: '+str(reference.get('error')))
    return reference


def prepare(job,doc,reference_job_id=None,baseline_only=False):
    from . import energy
    from .weather_selection import resolve
    from .models import Document
    try:
        job.update(status='running',progress='Příprava klimatického výpočtu zeminy');store.put_job(job)
        weather=resolve(doc); data=weather_data(weather)
        # A reference is a computational prerequisite, not a missing document.
        # Explicit references retain strict equality checks below. With no ID,
        # produce all required reference scenarios through the normal solver.
        reference=store.get_job(reference_job_id) if reference_job_id else automatic_reference(job,doc,baseline_only)
        refroot,single=reference_root(reference,doc.id,baseline_only)
        if file_hash(refroot/'weather.epw')!=data['sha256']:raise ValueError('Referenční simulace používá jiné počasí.')
        root=store.DATA/'ground'/job['id'];root.mkdir(parents=True)
        (root/'project.json').write_text(doc.model_dump_json(indent=2))
        profiles={}
        for variant in ([None] if baseline_only else [None,*doc.variants]):
            key=variant.id if variant else 'baseline'
            model,_=energy.epjson(doc,variant,weather,apply_ground=False)
            folder=refroot if single else refroot/key
            old=json.loads((folder/'input.epJSON').read_text())
            from .energy_signature import signature
            if (signature(model)!=signature(old) if single else model_hash(model)!=model_hash(old)):raise ValueError('Referenční simulace má jinou geometrii, materiály nebo provoz. Nejdříve spusťte novou referenci s konstantní zeminou.')
            geometry=foundation_geometry(model)
            slab=geometry['foundation_kind']=='slab';native,idd=native_program(geometry['foundation_kind'])
            indoor=indoor_profile(folder/'eplusout.sql',geometry['contact_zone_weights_m2'])
            if slab:
                from . import ground_slab
                text,materials=ground_slab.make_input(doc,model,geometry,indoor)
            else:text,materials=make_input(doc,model,geometry,indoor)
            directory=root/key;directory.mkdir()
            shutil.copyfile(idd,directory/idd.name);shutil.copyfile(weather['path'],directory/'in.epw')
            (directory/('GHTIn.idf' if slab else 'BasementGHTIn.idf')).write_text(text)
            job['progress']=f'Zemina · {variant.name if variant else "výchozí dům"} · ustálení ročního cyklu';store.put_job(job)
            with (directory/'process.log').open('w') as log:
                proc=subprocess.run([str(native)],cwd=directory,stdout=log,stderr=subprocess.STDOUT,timeout=1800)
            stdout=(directory/'process.log').read_text(errors='replace')
            if proc.returncode:raise ValueError('Nativní výpočet zeminy selhal: '+stdout[-2000:])
            profile=ground_slab.read_profile(directory,stdout) if slab else read_profile(directory,stdout)
            profile.update(input_model_sha256=model_hash(model),input_sha256=hashlib.sha256(text.encode()).hexdigest(),
                geometry=geometry,indoor_monthly_c=indoor,materials=materials)
            profile['files']={p.name:file_hash(p) for p in directory.iterdir() if p.is_file() and p.name not in ('GrTemp.TXT','RunSolar.TXT','RunTGMAVG.TXT')}
            profiles[key]=profile
        ground=dict(method=SLAB_METHOD if slab else METHOD,preparation_id=job['id'],weather=data,soil=soil(doc),profiles=profiles,
            baseline_only=baseline_only,
            reference_job_id=reference['id'],reference_revision=reference['revision'],source_revision=doc.revision,
            native_program=native.name,native_sha256=file_hash(native),idd_sha256=file_hash(idd),documentation_url=ground_slab.DOC_URL if slab else DOC_URL,
            provenance=dict(temperature_basis='derived',requires_user_temperature_data=False,
                method='EPW + actual foundation geometry/constructions + monthly indoor reference + native Slab/Basement',
                soil_properties_basis='source_if_available_otherwise_explicit_working_assumptions',
                reference_job_id=reference['id'],reference_generated=reference['kind']=='ground-reference'),
            notes=['Vlastnosti zeminy (λ, hustota, tepelná kapacita), štěrkový zásyp a povrch jsou označené obecné předpoklady, nikoli zjištěný místní geologický profil.',
                'Sezónní teploty jsou výsledkem výpočtu počasí a ekvivalentních základů; nejsou měřením pod domem.',
                'Vnitřní teploty přebírají měsíční průměry kontaktních zón referenční simulace. Jednorázové měsíční propojení, nikoli plně spřažený hodinový půdní model.',
                'Ekvivalentní materiály zachovají odpor a plošnou tepelnou kapacitu; hlavní model zachovává původní skladby. Celou zapuštěnou stěnu řídí její průměrný profil.'])
        (root/'ground-model.json').write_text(json.dumps(ground,ensure_ascii=False,indent=2))
        doc.ground_model=ground;doc.settings.ground_mode='seasonal-foundation'
        saved=store.save(Document.model_validate(doc.model_dump()),expected=doc.revision,actor='ground-model',description='Sezónní zemina z místního EPW a nativního výpočtu základů EnergyPlus')
        job.update(status='complete',progress='Sezónní teploty základů připraveny',result=dict(revision=saved.revision,ground_model=ground),finished=store.now());store.put_job(job)
    except Exception as exc:
        job.update(status='failed',progress='Výpočet zeminy se nezdařil',error=str(exc)[:14000]);store.put_job(job)


def apply_boundary(doc,model,weather,variant=None):
    gm=doc.ground_model or {}; key=variant.id if variant else 'baseline';profile=gm.get('profiles',{}).get(key)
    if gm.get('method') not in (METHOD,SLAB_METHOD) or not profile or not profile.get('converged'):
        raise ValueError('Sezónní teploty styku se zeminou je potřeba dopočítat z počasí a modelu budovy; uživatel je nedodává jako podklad.')
    if gm.get('soil')!=soil(doc) or gm.get('weather',{}).get('sha256')!=file_hash(weather['path']) or profile['input_model_sha256'] not in (model_hash(model),legacy_model_hash(model)):
        raise ValueError('Sezónní zemina je zastaralá: změnila se budova, provoz, počasí nebo půdní parametry. Přepočítejte referenci a teploty základů.')
    model.pop('Site:GroundTemperature:BuildingSurface',None)
    for kind in ('floor','wall'):
        if not any(s['outside_boundary_condition']=='Ground' and s['surface_type'].lower()==kind for s in model['BuildingSurface:Detailed'].values()):continue
        name='foundation-'+kind;monthly=profile[kind+'_monthly_c']
        if len(monthly)!=12 or not all(math.isfinite(t) and -30<t<50 for t in monthly):raise ValueError('Neplatný sezónní profil zeminy.')
        fields=[]
        for m,temp in enumerate(monthly,1):
            fields.extend([f'Through: {m}/{calendar.monthrange(2025,m)[1]}','For: AllDays','Until: 24:00',temp])
        model.setdefault('Schedule:Compact',{})[name]={'schedule_type_limits_name':'temperature','data':[{'field':v} for v in fields]}
        model.setdefault('SurfaceProperty:OtherSideCoefficients',{})[name]=dict(combined_convective_radiative_film_coefficient=0,
            constant_temperature_coefficient=1,constant_temperature_schedule_name=name)
    for s in model['BuildingSurface:Detailed'].values():
        if s['outside_boundary_condition']=='Ground':
            if s['surface_type'] not in ('Floor','Wall'):raise ValueError('Nepodporovaná plocha v kontaktu se zeminou.')
            s.update(outside_boundary_condition='OtherSideCoefficients',outside_boundary_condition_object='foundation-'+s['surface_type'].lower())


def summary(doc):
    gm=doc.ground_model
    if doc.settings.ground_mode=='constant':return dict(mode='constant',temperature_c=doc.settings.ground_temperature)
    if not gm:return dict(mode=doc.settings.ground_mode,ready=False)
    return {k:gm[k] for k in ('method','weather','soil','profiles','reference_job_id','reference_revision','notes','documentation_url','provenance','baseline_only') if k in gm}


def copy_inputs(doc,key,destination):
    gm=doc.ground_model;profile=gm['profiles'][key]
    source=store.DATA/'ground'/gm['preparation_id']/key; destination.mkdir(parents=True,exist_ok=True)
    for name,sha in profile['files'].items():
        p=source/name
        if file_hash(p)!=sha:raise ValueError('Změnil se archivovaný podklad výpočtu zeminy: '+name)
        shutil.copyfile(p,destination/name)
