"""Versioned defaults shared by manual review and agent tools.

Bindings supply *missing* calculation operands. Source records always win;
disagreements remain conflicts. Geometry, equipment presence, intake completeness
and acceptance are never inferred from a catalogue choice.
"""
import copy, hashlib, json, math
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4
from pydantic import Field, model_validator
from .models import Model
from . import penb_profiles, penb_climate
from . import model_review

VERSION='building-presets-1'

def field(label,unit='',minimum=None,maximum=None,kind='number'):
    return dict(label=label,unit=unit,minimum=minimum,maximum=maximum,kind=kind)

F={
 'profile_id':field('Profil typického užívání',kind='profile'),
 'dataset_id':field('Klimatická sada',kind='text'),
 'material':field('Materiál / označení skladby',kind='text'),
 'layers':field('Vrstvy zevnitř ven',kind='layers'),
 'u_w_m2k':field('U / Uw / Ud','W/(m²·K)',.001,20),
 'g_value':field('Solární faktor zasklení g','—',0,1),
 'frame_material':field('Materiál rámu',kind='text'),
 'capacity_j_m2k':field('Plošná tepelná kapacita','J/(m²·K)',0,1e7),
 'internal_capacity_kj_m2k':field('Vnitřní účinná kapacita','kJ/(m²·K)',0,1000),
 'thermal_bridge_delta_u':field('Souhrnná přirážka tepelných vazeb','W/(m²·K)',0,2),
 'boundary_kind':field('Způsob styku s prostředím',kind='text'),
 'soil_conductivity_w_mk':field('Tepelná vodivost zeminy','W/(m·K)',.01,20),
 'performance':field('Účinnost zdroje / COP','—',.01,15),
 'cooling_eer':field('Chladicí faktor EER','—',.01,30),
 'distribution_efficiency':field('Účinnost rozvodů vytápění','—',.01,1),
 'emission_efficiency':field('Účinnost předávání tepla','—',.01,1),
 'cooling_distribution':field('Účinnost rozvodů chlazení','—',.01,1),
 'cooling_emission':field('Účinnost předávání chladu','—',.01,1),
 'fan_sfp_ws_m3':field('Měrný příkon jednoho ventilátoru','W·s/m³',0,10000),
 'unit_sfp_ws_m3':field('Souhrnný měrný příkon celé VZT jednotky','W·s/m³',0,20000),
 'sfp_flow_basis':dict(**field('Konvence průtoků pro převod SFP',kind='choice'),options={'balanced_common_flow':'Přívod a odvod mají shodný průtok'}),
 'heat_recovery_efficiency':field('Účinnost zpětného získávání tepla','—',0,1),
 'humidity_min_percent':field('Požadovaná minimální vlhkost','%',0,100),
 'humidity_max_percent':field('Požadovaná maximální vlhkost','%',0,100),
 'hot_c':field('Teplota teplé vody','°C',10,90),
 'cold_c':field('Teplota studené vody','°C',0,30),
 'storage_loss_wh_l_day':field('Měrná ztráta zásobníku','Wh/(l·den)',0,50),
 'lighting_w_m2_lx':field('Měrný příkon osvětlení','W/(m²·lx)',0,1),
 'lighting_source_factor':field('Činitel světelného zdroje','—',.01,5),
 'lighting_daylight_factor':field('Činitel denního světla','—',0,1),
 'lighting_heat_fraction':field('Podíl elektřiny osvětlení jako teplo','—',0,1),
 'shading_type':field('Druh stínicího zařízení',kind='text'),
 'control':field('Řízení / časový režim',kind='text'),
 'auxiliary_active_w':field('Průměrný provozní příkon pomocných zařízení','W',0,1e5),
 'panel_efficiency':field('Účinnost FV modulu','—',.01,1),
 'performance_ratio':field('Souhrnný provozní činitel FV','—',.01,1),
 'carrier_set':field('Sada energonositelů',kind='text'),
}

def category(label,scopes,fields,required=None):
    return dict(label=label,scopes=scopes,fields=fields,required=required or fields)

CATEGORIES={
 'climate':category('Klima',['project'],['dataset_id']),
 'usage':category('Užívání a obsazenost',['space','zone'],['profile_id']),
 'capacity':category('Tepelná akumulace',['zone','element'],['internal_capacity_kj_m2k','capacity_j_m2k'],[]),
 'opaque':category('Materiály a skladby',['element'],['material','u_w_m2k','layers'],['material']),
 'openings':category('Okna a dveře',['element'],['material','u_w_m2k','g_value','frame_material'],['material']),
 'bridges':category('Tepelné vazby',['project'],['thermal_bridge_delta_u']),
 'boundaries':category('Zemina a sousední prostředí',['project'],['boundary_kind','soil_conductivity_w_mk'],['boundary_kind']),
 'heating':category('Zdroj vytápění',['project'],['performance']),
 'cooling':category('Zdroj chlazení',['project'],['cooling_eer']),
 'distribution':category('Rozvody a předávání',['project'],['distribution_efficiency','emission_efficiency','cooling_distribution','cooling_emission'],[]),
 'ventilation':category('Větrání a rekuperace',['zone','space'],['unit_sfp_ws_m3','sfp_flow_basis','fan_sfp_ws_m3','heat_recovery_efficiency'],[]),
 'humidity':category('Úprava vlhkosti',['zone','space'],['humidity_min_percent','humidity_max_percent'],[]),
 'dhw':category('Teplá voda',['project'],['hot_c','cold_c','storage_loss_wh_l_day'],[]),
 'lighting':category('Osvětlení',['zone','space'],['lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor','lighting_heat_fraction'],[]),
 'shading':category('Stínění a ovládání',['element'],['shading_type','control']),
 'auxiliary':category('Pomocná zařízení',['project'],['auxiliary_active_w','control'],['auxiliary_active_w']),
 'renewables':category('Fotovoltaika a solární systémy',['project'],['panel_efficiency','performance_ratio'],[]),
 'carriers':category('Energonositele',['project'],['carrier_set']),
}
# Empty required means any one explicitly entered property, not every option.
for key in ('capacity','distribution','ventilation','humidity','dhw','lighting','renewables'):
    CATEGORIES[key]['required']=[]

class Citation(Model):
    title:str=Field(min_length=3,max_length=400)
    url:str=Field(min_length=8,max_length=2000,pattern=r'^https?://')
    edition:str=Field(min_length=1,max_length=100)
    locator:str=Field(min_length=3,max_length=1000)
    sha256:str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$')

def validate_values(cat,values):
    if cat not in CATEGORIES:raise ValueError('Neznámá oblast předvolby.')
    for key,v in values.items():
        if key not in CATEGORIES[cat]['fields']:raise ValueError('Nepovolená vlastnost předvolby: '+key)
        f=F[key]
        if f['kind']=='number':
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not f['minimum']<=v<=f['maximum']:
                raise ValueError('Hodnota mimo rozsah: '+key)
        elif f['kind']=='layers':
            from .construction_inputs import Layer
            if not isinstance(v,list) or not 1<=len(v)<=100:raise ValueError('Skladba vyžaduje 1 až100 vrstev.')
            for layer in v:Layer.model_validate(layer)
        elif f['kind']=='choice' and v not in f['options']:raise ValueError('Neplatná volba vlastnosti: '+key)
        elif not isinstance(v,str) or not v.strip() or len(v)>2000:raise ValueError('Chybí text vlastnosti: '+key)
        if key=='profile_id' and v not in penb_profiles.load():raise ValueError('Neznámý profil MPO.')
        if key=='dataset_id' and v!='MPO-ENB2023-hourly-2022':raise ValueError('Tento výpočet používá společná klimadata MPO2022.')
        if key=='carrier_set' and v!='CZ-264-2020-222-2024':raise ValueError('Výpočet používá energonositele 264/2020 ve znění222/2024; jinou sadu nelze skrytě převzít.')
    if 'humidity_min_percent' in values and 'humidity_max_percent' in values and values['humidity_min_percent']>values['humidity_max_percent']:raise ValueError('Minimum vlhkosti je vyšší než maximum.')
    if 'hot_c' in values and 'cold_c' in values and values['hot_c']<=values['cold_c']:raise ValueError('Teplá voda musí být teplejší než studená.')

class Entry(Model):
    id:str=Field(min_length=1,max_length=120,pattern=r'^[A-Za-z0-9_.:-]+$')
    category:str
    label:str=Field(min_length=3,max_length=400)
    kind:Literal['standard','product','custom','template']='custom'
    values:dict[str,Any]=Field(default_factory=dict,max_length=40)
    sources:list[Citation]=Field(default_factory=list,max_length=20)
    conditions:str=Field(default='',max_length=2000)
    compatible_generator_kind:str|None=None
    note:str=Field(default='',max_length=3000)
    @model_validator(mode='after')
    def valid(self):
        validate_values(self.category,self.values)
        if self.kind in ('standard','product') and not self.sources:raise ValueError('Standardní nebo výrobková položka vyžaduje zdroj.')
        return self

class Choice(Model):
    category:str
    target_kind:Literal['project','zone','space','element']
    target_id:str=Field(min_length=1,max_length=200)
    preset_id:str|None=None
    overrides:dict[str,Any]=Field(default_factory=dict,max_length=40)
    override_note:str=Field(default='',max_length=3000)
    note:str=Field(min_length=10,max_length=3000)
    not_applicable:bool=False
    replace:bool=False
    @model_validator(mode='after')
    def valid(self):
        validate_values(self.category,self.overrides)
        if self.overrides and len(self.override_note.strip())<10:raise ValueError('Ruční změna vyžaduje vysvětlení původu.')
        if self.not_applicable and (self.preset_id or self.overrides):raise ValueError('Netýká se nesmí obsahovat předvolbu ani hodnoty.')
        if not self.not_applicable and not self.preset_id:raise ValueError('Vyberte předvolbu.')
        return self

class Request(Model):
    revision:int
    choices:list[Choice]=Field(min_length=1,max_length=500)

class Apply(Request):
    preview_sha256:str

class TypeRequest(Model):
    revision:int
    entry:Entry

class Stored(Model):
    version:Literal[1]=1
    types:dict[str,Entry]=Field(default_factory=dict,max_length=1000)
    assignments:dict[str,dict]=Field(default_factory=dict,max_length=10000)
    events:list[dict]=Field(default_factory=list,max_length=10000)
    @model_validator(mode='after')
    def bindings(self):
        if any(k!=v.id or not k.startswith('user:') for k,v in self.types.items()):raise ValueError('Neplatná identita vlastního typu.')
        for k,b in self.assignments.items():
            c=Choice.model_validate({f:b[f] for f in Choice.model_fields if f in b})
            if k!=key(c) or not b.get('target_signature'):raise ValueError('Neplatný cíl uložené předvolby.')
            original=b.get('preset')
            if original:
                Entry.model_validate(original)
                if b.get('preset_sha256')!=digest(original):raise ValueError('Otisk uložené předvolby nesouhlasí.')
            if b.get('values')!={**(original['values'] if original else {}),**c.overrides}:raise ValueError('Hodnoty předvolby nemají doložený původ změny.')
        return self

def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

@lru_cache(maxsize=1)
def standard_entries():
    from .building_preset_catalogue import DATA
    data=DATA
    entries=[Entry.model_validate(x).model_dump(mode='json') for x in data['entries']]
    for p in penb_profiles.load().values():
        entries.append(dict(id='mpo:'+p['id'],category='usage',label=p['label'],kind='standard',values=dict(profile_id=p['id']),
            conditions='Typické užívání; výběr profilu nedokládá přítomnost chlazení ani VZT.',note='Kalendář i8760hodin přebírá existující parser MPO. '+ ' '.join(p['anomalies']),compatible_generator_kind=None,
            sources=[dict(title='MPO/STP · hodinové profily užívání',url=p['source']['url'],edition='2022',locator=p['source']['cells'],sha256=penb_profiles.PROFILE_SHA),dict(title='MPO/STP · kalendář užívání',url=p['source']['url'],edition='2022',locator='365 dní přiřazených podle názvu profilu',sha256=penb_profiles.CALENDAR_SHA)]))
    entries.append(Entry(id='mpo:climate',category='climate',label='Česká společná hodinová klimadata MPO2022',kind='standard',values={'dataset_id':'MPO-ENB2023-hourly-2022'},sources=[Citation(title='MPO/STP · hodinová klimadata',url=penb_climate.SOURCE,edition='2022',locator=penb_climate.CLIMATE,sha256=penb_climate.EXPECTED_SHA256)]).model_dump(mode='json'))
    from .penb_normative import CZ_NREN,DECREE_URL
    entries.append(Entry(id='cz:carriers',category='carriers',label='Česká sada energonositelů 264/2020 +222/2024',kind='standard',values={'carrier_set':'CZ-264-2020-222-2024'},
        sources=[Citation(title='Vyhláška264/2020 Sb. ve znění222/2024',url=DECREE_URL,edition='222/2024',locator='Příloha3 · faktory neobnovitelné primární energie')],
        conditions='Sada používaná současným výpočtem RE:BUILD. Exportní zápočet má samostatná pravidla.',note='; '.join(k+': '+str(v) for k,v in CZ_NREN.items())).model_dump(mode='json'))
    for cat,c in CATEGORIES.items():
        entries.append(Entry(id='custom-template:'+cat,category=cat,label='Vlastní '+c['label'].lower(),kind='template',note='Doplňte doložené hodnoty nebo označené předpoklady. Prázdná pole zůstanou neznámá.').model_dump(mode='json'))
    return entries

def catalogue(doc=None):
    entries=copy.deepcopy(standard_entries())
    if doc and doc.building_presets:
        entries += [Entry.model_validate(x).model_dump(mode='json') for x in doc.building_presets.get('types',{}).values()]
    return dict(version=VERSION,sha256=digest(entries),categories=CATEGORIES,fields=F,entries=entries)

def polygon_area(points):
    return abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(points,points[1:]+points[:1])))/2

def targets(doc,with_context=True):
    out=[dict(kind='project',id=doc.id,label=doc.name,area_m2=None,signature='project')]
    for r in (doc.thermal_zones or doc.rooms):
        # Source blocks are explicit spaces until actual thermal zoning exists.
        kind='zone' if doc.thermal_zones is not None else 'space'
        out.append(dict(kind=kind,id=r.id,label=r.name,area_m2=polygon_area(r.polygon)-sum(polygon_area(h) for h in r.holes),signature=digest(r.model_dump(mode='json'))))
    for i,r in enumerate((doc.reconstruction or {}).get('document_recipe',{}).get('parameters',{}).get('room_labels',[])):
        out.append(dict(kind='space',id='label-'+str(i),label=r['name'],area_m2=None,signature=digest(r)))
    for p in (doc.building or {}).get('parts',[]):
        out.append(dict(kind='element',id=p['id'],label=p.get('name',p['id']),part_kind=p['kind'],area_m2=None,
            signature=digest({k:p.get(k) for k in ('id','kind','vertices','faces','room_ids')})))
    return enrich_targets(doc,out) if with_context else out


def enrich_targets(doc,items):
    """Stable IDs with explicit spatial scope; names alone are not location."""
    from shapely.geometry import MultiPoint
    from urllib.parse import urlencode
    rooms={r.id:r for r in doc.rooms};rooms.update({r.id:r for r in (doc.thermal_zones or [])})
    parts={p['id']:p for p in (doc.building or {}).get('parts',[])}
    spaces={s['id']:s for s in (doc.building or {}).get('room_spaces',[])}
    ws=(doc.reconstruction or {}).get('drawing_workspace') or {}
    if not ws and (doc.reconstruction or {}).get('document_recipe'):
        from .drawing_workspace import seed
        ws=seed(doc).model_dump(mode='json')
    views={v['id']:v for v in ws.get('views',[])}
    labels=(doc.reconstruction or {}).get('document_recipe',{}).get('parameters',{}).get('room_labels',[])
    names=dict(facade='Obvodová stěna',partition='Příčka',slab='Podlaha / strop',roof='Střecha',window='Okno',door='Dveře',stair='Schodiště')
    def footprint(vertices):
        if not vertices:return []
        hull=MultiPoint([p[:2] for p in vertices]).convex_hull
        return [list(p) for p in (hull.exterior.coords if hull.geom_type=='Polygon' else hull.coords)]
    for t in items:
        kind,id_=t['kind'],t['id'];hosts=[];story=None;poly=[];reference=None;feature=None
        kind_name={'project':'Celá budova / globální soustava','zone':'Energetická zóna','space':'Geometrický blok','element':names.get(t.get('part_kind'),'Konstrukce')}[kind]
        if kind in ('zone','space') and id_ in rooms:
            r=rooms[id_];story=r.story;poly=[list(p) for p in r.polygon];hosts=[r.name]
            feature=next((f for f in ws.get('features',[]) if f.get('native_host_id')==id_),None)
            reference=next((b.get('reference') for b in (doc.reconstruction or {}).get('document_recipe',{}).get('parameters',{}).get('blocks',[]) if b['id']==id_),None)
        elif kind=='space' and id_.startswith('label-'):
            i=int(id_.split('-')[1]);label=labels[i];compiled=spaces.get('drawing-space-'+str(i+1),{})
            r=rooms.get(label.get('block_id'));hosts=[r.name] if r else [];story=compiled.get('story',r.story if r else None)
            poly=compiled.get('polygon',[]);reference=label.get('reference');kind_name='Místnost z přepisu · účel ověřit'
        elif kind=='element':
            p=parts[id_];rs=[rooms[r] for r in p.get('room_ids',[]) if r in rooms];hosts=[r.name for r in rs]
            stories={r.story for r in rs if r.story is not None};story=next(iter(stories)) if len(stories)==1 else None
            poly=footprint(p.get('vertices',[]));reference=p.get('details',{}).get('reference')
            feature=next((f for f in ws.get('features',[]) if id_ in f.get('native_part_ids',[])),None)
        story_label=(str(story)+'. NP') if story is not None else 'Všechna podlaží' if kind=='project' else 'Podlaží neurčeno'
        context=dict(building=doc.name,story=story,story_label=story_label,kind_label=kind_name,host_labels=hosts,
            scope_label='Celá budova' if kind=='project' else 'Konkrétní část budovy',footprint=poly,
            model_url='/?project='+doc.id+'&view=model'+('&part='+id_ if kind=='element' else '&room='+id_ if id_ in rooms else '&room='+labels[int(id_.split('-')[1])]['block_id'] if kind=='space' and id_.startswith('label-') else '')+('&story='+str(story) if story is not None else ''),
            source_url=None,source_page=None,feature_id=feature['id'] if feature else None,
            related_room_ids=parts[id_].get('room_ids',[]) if kind=='element' else [id_] if id_ in rooms else [])
        model_params=dict(project=doc.id,view='model')
        if kind=='element':model_params['part']=id_
        elif id_ in rooms:model_params['room']=id_
        elif kind=='space' and id_.startswith('label-'):
            compiled_id='drawing-space-'+str(int(id_.split('-')[1])+1)
            if compiled_id in spaces:model_params['space']=compiled_id
            else:model_params['room']=labels[int(id_.split('-')[1])]['block_id']
        if story is not None:model_params['story']=story
        context['model_url']='/?'+urlencode(model_params)
        if reference and reference.get('asset_id'):
            v=views.get(feature['view_id']) if feature else next((v for v in views.values() if v['asset_id']==reference['asset_id'] and v['page']==reference['page'] and v['kind']=='plan'),None)
            context['source_page']=reference['page']
            source_params=dict(project=doc.id,view='sources',step='extraction')
            if v:source_params['drawing']=v['id']
            if feature:source_params['feature']=feature['id']
            context['source_url']='/?'+urlencode(source_params)
        t['context']=context
        t['display_label']=' / '.join(dict.fromkeys([story_label,*hosts,kind_name,t['label']]))
    return items

def key(c):return c.target_kind+':'+c.target_id+':'+c.category

def resolved(doc,with_context=True):
    if not doc.building_presets:return []
    cats=catalogue(doc);by={e['id']:e for e in cats['entries']};ts={(t['kind'],t['id']):t for t in targets(doc,with_context=with_context)};out=[]
    for k,b in (doc.building_presets or {}).get('assignments',{}).items():
        row=copy.deepcopy(b);row['key']=k;t=ts.get((b['target_kind'],b['target_id']));p=by.get(b.get('preset_id'));issues=[]
        if not t or t['signature']!=b['target_signature']:issues.append('Cíl nebo jeho geometrie se změnily; přiřazení vyžaduje nový náhled.')
        if p and digest(p)!=b.get('preset_sha256') or b.get('preset_id') and not p:issues.append('Katalogová položka se změnila nebo chybí.')
        row['status']='stale' if issues else 'not_applicable' if b['not_applicable'] else 'assigned'
        row['issues']=issues;row['target_label']=t.get('display_label',t['label']) if t else b['target_id'];row['target_context']=t.get('context') if t else None;row['label']=(b.get('preset') or {}).get('label','Netýká se')
        row['occupancy']=None
        if not issues and b['category']=='usage' and b['values'].get('profile_id'):
            p=penb_profiles.load()[b['values']['profile_id']];den=p['design_occupancy_m2_unit'];unit=str(p.get('dhw_unit') or '')
            if t.get('area_m2') and isinstance(den,(int,float)) and den>0 and ('osob' in unit.lower()):
                row['occupancy']=dict(design_people=t['area_m2']/den,net_area_m2=t['area_m2'],m2_per_person=den,formula='plocha polygonu po odečtení půdorysných otvorů / návrhové m² na osobu',basis='derived_standard_design_occupancy',measured_headcount=False)
        row['transfer']='pending_zone_mapping' if b['target_kind']=='space' else 'element_properties' if b['target_kind']=='element' else 'calculation_defaults'
        out.append(row)
    return out

def state(doc):
    rows=resolved(doc);cats=catalogue(doc);coverage=[];ts=targets(doc)
    for cat,c in CATEGORIES.items():
        own=[r for r in rows if r['category']==cat]
        candidates=[t for t in ts if t['kind'] in c['scopes'] and (cat!='openings' or t.get('part_kind') in ('window','door')) and (cat!='opaque' or t.get('part_kind') in ('facade','partition','slab','roof')) and (cat!='shading' or t.get('part_kind') in ('window','door'))]
        covered={(r['target_kind'],r['target_id']) for r in own if r['status']!='stale'}
        missing=sum((t['kind'],t['id']) not in covered for t in candidates)
        coverage.append(dict(id=cat,label=c['label'],assigned=sum(r['status']=='assigned' for r in own),stale=sum(r['status']=='stale' for r in own),not_applicable=sum(r['status']=='not_applicable' for r in own),targets=len(candidates),unassigned=missing,status='stale' if any(r['status']=='stale' for r in own) else 'reviewed' if own and not missing else 'partial' if own else 'missing'))
    return dict(project_id=doc.id,revision=doc.revision,catalogue=cats,targets=ts,assignments=rows,coverage=coverage,model_review=model_review.state(doc),
        plan_context=[dict(id=r.id,label=r.name,story=r.story,polygon=[list(p) for p in r.polygon]) for r in doc.rooms],
        ready=all(c['status']=='reviewed' for c in coverage),complete_building_inputs=False,
        policy='Volba standardu je doložený původ typové hodnoty, nikoli zaměření budovy. Neznámý údaj ani Netýká se se nemění na nulu. Rozměry z výkresů mají přednost.')

def preview(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: načtěte projekt.')
    model_review.require_current(doc)
    cats=catalogue(doc);by={e['id']:e for e in cats['entries']};ts={(t['kind'],t['id']):t for t in targets(doc)};changes=[];seen=set()
    old=(doc.building_presets or {}).get('assignments',{})
    for c in body.choices:
        k=key(c)
        if k in seen:raise ValueError('Duplicitní cíl a oblast v jednom náhledu.')
        seen.add(k);target=ts.get((c.target_kind,c.target_id))
        if not target:raise ValueError('Cíl předvolby neexistuje.')
        if c.target_kind not in CATEGORIES[c.category]['scopes']:raise ValueError('Předvolba nepatří tomuto typu cíle.')
        if c.target_kind=='element':
            pk=target['part_kind']
            if c.category=='openings' and pk not in ('window','door') or c.category=='opaque' and pk not in ('facade','partition','slab','roof') or c.category=='shading' and pk not in ('window','door'):
                raise ValueError('Tento druh stavebního prvku není slučitelný s předvolbou.')
        p=by.get(c.preset_id) if c.preset_id else None
        if not c.not_applicable and (not p or p['category']!=c.category):raise ValueError('Neznámá nebo neslučitelná předvolba.')
        values={**(p['values'] if p else {}),**c.overrides};validate_values(c.category,values)
        if not c.not_applicable and (not values or any(f not in values for f in CATEGORIES[c.category]['required'])):raise ValueError('Doplňte povinné vlastnosti předvolby.')
        if k in old and not c.replace:raise ValueError('Přiřazení již existuje; jeho změnu výslovně potvrďte volbou replace.')
        after=dict(**c.model_dump(mode='json'),values=values,preset=p,preset_sha256=digest(p) if p else None,target_signature=target['signature'],assigned_revision=doc.revision+1,
            field_origins={f:dict(basis='manual_assumption' if f in c.overrides else 'catalogue_assumption',note=c.override_note if f in c.overrides else p.get('note',''),sources=[] if f in c.overrides else p['sources']) for f in values})
        changes.append(dict(key=k,target_label=target['display_label'],target_context=target['context'],before=old.get(k),after=after))
    result=dict(project_id=doc.id,revision=doc.revision,changes=changes,geometry_changed=False,approved=False)
    result['preview_sha256']=digest(dict(result=result,catalogue=cats['sha256'],document=doc.model_dump(mode='json')))
    return result

def apply(doc,body):
    p=preview(doc,body)
    if body.preview_sha256!=p['preview_sha256']:raise ValueError('Náhled se změnil; předvolby znovu zkontrolujte.')
    out=doc.model_copy(deep=True);raw=copy.deepcopy(out.building_presets or dict(version=1,types={},assignments={},events=[]))
    for c in p['changes']:raw['assignments'][c['key']]=c['after']
    raw['events'].append(dict(id=uuid4().hex,operation='assign',revision=doc.revision+1,keys=[c['key'] for c in p['changes']],preview_sha256=p['preview_sha256']))
    out.building_presets=Stored.model_validate(raw).model_dump(mode='json')
    return out

def save_type(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: načtěte projekt.')
    model_review.require_current(doc)
    if not body.entry.id.startswith('user:') or body.entry.kind not in ('custom','product'):raise ValueError('Vlastní typ musí mít ID user: a druh custom nebo product.')
    if not body.entry.values:raise ValueError('Vlastní typ nemá hodnoty.')
    out=doc.model_copy(deep=True);raw=copy.deepcopy(out.building_presets or dict(version=1,types={},assignments={},events=[]))
    raw['types'][body.entry.id]=body.entry.model_dump(mode='json');raw['events'].append(dict(id=uuid4().hex,operation='save_type',revision=doc.revision+1,type_id=body.entry.id))
    out.building_presets=Stored.model_validate(raw).model_dump(mode='json');return out

ZONE_FIELDS={'profile_id','fan_sfp_ws_m3','heat_recovery_efficiency','lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor','lighting_heat_fraction'}
PROJECT_PATHS={'performance':('heating','performance'),'distribution_efficiency':('heating','distribution_efficiency'),'emission_efficiency':('heating','emission_efficiency'),
    'cooling_eer':('cooling_eer',),'cooling_distribution':('cooling_distribution',),'cooling_emission':('cooling_emission',),'thermal_bridge_delta_u':('thermal_bridge_delta_u',),
    'soil_conductivity_w_mk':('soil_conductivity_w_mk',),'hot_c':('hot_water','hot_c'),'cold_c':('hot_water','cold_c'),'storage_loss_wh_l_day':('hot_water','storage_loss_wh_l_day'),
    'auxiliary_active_w':('heating','auxiliary_active_w'),'performance_ratio':('pv','performance_ratio')}

def calculation_defaults(doc):
    """Flat leaf paths, never a complete intake record or an implicit system."""
    out={};issues=[];pending=[]
    if doc.building_presets and not model_review.state(doc)['current']:
        return dict(values={},issues=[],pending=[dict(binding='model-review',field='geometry',reason='Nejprve je nutná aktuální uživatelská kontrola extrakce a3D modelu.')])
    for row in resolved(doc,with_context=False):
        if row['status']=='stale':issues.extend(dict(group='profiles',path=row['key'],reason=i,kind='conflict') for i in row['issues']);continue
        if row['not_applicable']:continue
        for f,v in row['values'].items():
            if f=='sfp_flow_basis':continue
            if f in ('dataset_id','carrier_set'):
                # These choices confirm the existing fixed national policy;
                # they never select operational weather or change factors.
                continue
            if f=='unit_sfp_ws_m3' and row['target_kind']=='zone':
                if row['values'].get('sfp_flow_basis')=='balanced_common_flow':
                    out['zones.'+row['target_id']+'.unit_sfp_ws_m3']=dict(value=v,binding=row['key'],origin=row['field_origins'][f],compatible_generator_kind=None)
                else:pending.append(dict(binding=row['key'],field=f,reason='Souhrnný SFP celé jednotky není SFP jednoho ventilátoru. Doložte konvenci průtoků a počet ventilátorů.'))
                continue
            path=('zones',row['target_id'],f) if row['target_kind']=='zone' and f in ZONE_FIELDS else PROJECT_PATHS.get(f) if row['target_kind']=='project' else None
            if path:
                name='.'.join(path)
                if name in out and out[name]['value']!=v:issues.append(dict(group='profiles',path=name,reason='Předvolby poskytují různé hodnoty téhož vstupu.',kind='conflict'))
                else:out[name]=dict(value=v,binding=row['key'],origin=row['field_origins'][f],compatible_generator_kind=(row.get('preset') or {}).get('compatible_generator_kind'))
            else:pending.append(dict(binding=row['key'],field=f,reason='Vyžaduje přiřazení k výpočtové zóně nebo podrobnému výpočtovému vstupu.'))
    return dict(values=out,issues=issues,pending=pending)

def merge_calculation(doc,raw,sources):
    """Merge after explicit extraction. Contradictions block, no overwrite."""
    defaults=calculation_defaults(doc);issues=defaults['issues'][:];used=[]
    for name,data in defaults['values'].items():
        parts=name.split('.');obj=raw;conflict=False
        for part in parts[:-1]:
            if part not in obj:obj[part]={}
            if not isinstance(obj[part],dict):conflict=True;break
            obj=obj[part]
        if conflict:issues.append(dict(group='profiles',path=name,reason='Předvolba je v rozporu se strukturou doloženého vstupu.',kind='conflict'));continue
        if parts[-1]=='unit_sfp_ws_m3':
            n=obj.get('fan_count')
            if obj.get('mechanical_ventilation') is not True or not isinstance(n,int) or isinstance(n,bool) or not 1<=n<=10:
                defaults['pending'].append(dict(binding=data['binding'],field=name,reason='Pro převod souhrnného SFP chybí doložené nucené větrání a počet ventilátorů.'));continue
            data=copy.deepcopy(data);data['value']/=n
            data['conversion']=dict(formula='SFP celé jednotky / počet ventilátorů',unit_sfp_ws_m3=defaults['values'][name]['value'],fan_count=n,flow_basis='balanced_common_flow')
            parts[-1]='fan_sfp_ws_m3';name='.'.join(parts)
        expected=data.get('compatible_generator_kind')
        if expected and raw.get('heating',{}).get('kind')!=expected:
            defaults['pending'].append(dict(binding=data['binding'],field=name,reason='Nejdříve doložte druh instalovaného zdroje: '+expected));continue
        # Do not double-count losses already represented by detailed methods.
        if name.startswith('heating.') and (raw.get('heating_supply') or raw.get('shared_heating_dhw_supply') or raw.get('heating_circuits')):
            defaults['pending'].append(dict(binding=data['binding'],field=name,reason='Podrobná soustava vyžaduje vlastní přiřazení; souhrnný činitel se nepřidává.'));continue
        if name.startswith('zones.') and parts[-1] in ('fan_sfp_ws_m3','heat_recovery_efficiency') and obj.get('mechanical_ventilation') is not True:
            defaults['pending'].append(dict(binding=data['binding'],field=name,reason='Není doložené nucené větrání této zóny.'));continue
        if parts[-1] in obj and obj[parts[-1]]!=data['value']:
            issues.append(dict(group='profiles',path=name,reason='Doložený vstup a vybraná předvolba se liší; původní hodnota zůstala zachována.',kind='conflict'));continue
        obj[parts[-1]]=copy.deepcopy(data['value']);sources[name]='preset:'+data['binding'];used.append(dict(path=name,**data))
    return dict(used=used,issues=issues,pending=defaults['pending'])

def schema():return dict(version=VERSION,request=Request.model_json_schema(),apply=Apply.model_json_schema(),type_request=TypeRequest.model_json_schema(),categories=CATEGORIES,fields=F,policy='GET → preview → inspect → apply exact hash; standard assumptions never mark intake complete or approve geometry.')


def element_property_map(doc):
    """Effective BIM properties, separate from the normative construction adapter."""
    from .source_data import model_state
    out={}
    for r in resolved(doc,with_context=False):
        if r['target_kind']!='element' or r['category'] not in ('opaque','openings') or r['status']!='assigned':continue
        values={k:v for k,v in r['values'].items() if k in ('material','u_w_m2k','g_value','frame_material','layers')}
        props=dict(values,basis='estimated',assignment_basis='inferred',state=model_state(doc),
            detail_level='partial_assembly' if values.get('layers') else 'classification',
            source_note=r['note']+' '+r.get('override_note',''),source_refs=[],
            additional={'Předvolba':r['label'],'Zdroj předvolby':' | '.join(s['url']+' · '+s['edition']+' · '+s['locator'] for s in (r.get('preset') or {}).get('sources',[]))})
        out[r['target_id']]=props
    return out


def combine_properties(explicit,default):
    """Preserve explicit values and signal disagreements to the reviewer."""
    if not default:return explicit
    if not explicit or not explicit.get('material') and not explicit.get('u_w_m2k') and not explicit.get('layers'):
        return {**(explicit or {}),**default}
    out=copy.deepcopy(explicit);conflicts=[]
    for k in ('material','u_w_m2k','g_value','frame_material','layers'):
        if k not in default:continue
        if out.get(k) not in (None,'',[]) and out[k]!=default[k]:conflicts.append(k)
        elif out.get(k) in (None,'',[]):out[k]=default[k]
    out['additional']={**out.get('additional',{}),**default['additional']}
    if conflicts:out['additional']['Rozpor s předvolbou']=', '.join(conflicts)
    return out
