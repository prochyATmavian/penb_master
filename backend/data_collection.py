"""Site survey and construction workbook, separate from energy-input acceptance.

Quantities come from analytical boundary polygons, never closed mesh shell area.
An accepted expert estimate stays an estimate. This ledger changes neither the
geometry nor the solver inputs, and agents cannot sign a visit or expert review.
"""
import copy
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date as Date
from typing import Literal
from uuid import uuid4
import numpy as np
from pydantic import Field, model_validator
from .models import Model
from .source_data import Source, model_state

ORIGINS={'unknown':'Neurčeno','document':'Z dokumentace','site_measurement':'Měření na místě',
         'site_observation':'Pozorování na místě','catalogue':'Katalogová hodnota',
         'expert_estimate':'Odborný odhad','ai_suggestion':'Návrh AI'}
KINDS={'wall':'Obvodové stěny','floor':'Podlahy / stropy','roof':'Střechy','window':'Okna','door':'Dveře',
       'partition':'Příčky','stair':'Schodiště'}
BOUNDARIES={'Outdoors':'Venek','Ground':'Zemina','Surface':'Sousední prostor','Adiabatic':'Adiabatická hranice'}

def digest(value):
    def normalize(v):
        if isinstance(v,(float,int)) and not isinstance(v,bool):return float(v)
        if isinstance(v,dict):return {k:normalize(x) for k,x in v.items()}
        if isinstance(v,(tuple,list)):return [normalize(x) for x in v]
        return v
    return hashlib.sha256(json.dumps(normalize(value),sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

class Provenance(Model):
    origin:Literal['unknown','document','site_measurement','site_observation','catalogue','expert_estimate','ai_suggestion']='unknown'
    note:str=Field(default='',max_length=4000)
    source_refs:list[Source]=Field(default_factory=list,max_length=20)
    visit_id:str|None=None

class TextValue(Provenance):
    value:str|None=Field(default=None,max_length=2000)

class NumberValue(Provenance):
    value:float|None=Field(default=None,gt=0,le=1000)

class Visit(Model):
    id:str=Field(min_length=1,max_length=100)
    label:str=Field(min_length=3,max_length=200)
    status:Literal['planned','completed']='planned'
    date:Date|None=None
    specialist:str=Field(default='',max_length=200)
    note:str=Field(default='',max_length=4000)
    photo_ids:list[str]=Field(default_factory=list,max_length=200)
    target_ids:list[str]=Field(default_factory=list,max_length=2000)

class Observation(Provenance):
    id:str=Field(min_length=1,max_length=100)
    target_kind:Literal['project','space','zone','element']
    target_id:str
    subject:Literal['geometry','material','u_value','construction_year','renovation','technology','other']='material'
    value:str=Field(min_length=1,max_length=4000)
    author:str=Field(min_length=2,max_length=200)
    state:Literal['existing','proposed']

class ConstructionType(Model):
    id:str=Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9_-]+$')
    name:str=Field(min_length=3,max_length=200)
    kind:Literal['wall','floor','roof','window','door','partition','stair']
    state:Literal['existing','proposed']
    existing_retained:bool=False
    row_ids:list[str]=Field(default_factory=list,max_length=5000)
    target_ids:list[str]=Field(default_factory=list,max_length=2000)
    material:TextValue=Field(default_factory=TextValue)
    u:NumberValue=Field(default_factory=NumberValue)
    thickness:NumberValue=Field(default_factory=NumberValue)
    assembly_level:Literal['unknown','classification','partial','complete']='unknown'
    layers:list[dict]=Field(default_factory=list,max_length=40)
    note:str=Field(min_length=10,max_length=4000)

    @model_validator(mode='after')
    def values(self):
        if self.u.value is not None and self.u.value>20:raise ValueError('U celé konstrukce musí být nejvýše20 W/(m²K).')
        if self.thickness.value is not None and self.thickness.value>5:raise ValueError('Tloušťka se zadává v metrech, nejvýše5 m.')
        if len(set(self.row_ids))!=len(self.row_ids):raise ValueError('Plochu nelze přiřadit dvakrát témuž typu.')
        if self.assembly_level=='complete' and (not self.layers or any(not str(x.get('name','')).strip() or not isinstance(x.get('thickness_m'),(float,int)) or x['thickness_m']<=0 for x in self.layers)):
            raise ValueError('Úplná skladba vyžaduje skutečné názvy a kladné tloušťky všech vrstev.')
        return self

class Task(Model):
    id:str
    title:str
    target_kind:Literal['project','space','zone','element']='project'
    target_id:str
    type_id:str|None=None
    route:Literal['site','documents','specialist']='specialist'
    reason:str
    status:Literal['todo','needs_more','resolved']='todo'
    resolution:str=Field(default='',max_length=4000)

class Review(Model):
    id:str
    type_id:str
    snapshot_sha256:str
    decision:Literal['accepted','needs_more']
    specialist:str
    note:str
    created:str
    actor:Literal['human_ui']='human_ui'

class Stored(Model):
    version:Literal[1]=1
    prepared_geometry_sha256:str|None=None
    visits:dict[str,Visit]=Field(default_factory=dict)
    observations:dict[str,Observation]=Field(default_factory=dict)
    types:dict[str,ConstructionType]=Field(default_factory=dict)
    tasks:dict[str,Task]=Field(default_factory=dict)
    reviews:list[Review]=Field(default_factory=list,max_length=5000)
    events:list[dict]=Field(default_factory=list,max_length=10000)

class Change(Model):
    revision:int
    collection_sha256:str
    operation:Literal['prepare','upsert_type','split_type','merge_types','upsert_observation','plan_visit','resolve_task']
    payload:dict=Field(default_factory=dict)

class Apply(Change):
    preview_sha256:str

class VisitRequest(Model):
    revision:int
    collection_sha256:str
    visit:Visit
    confirm_site_visit:Literal[True]

class ReviewRequest(Model):
    revision:int
    type_id:str
    snapshot_sha256:str
    decision:Literal['accepted','needs_more']
    specialist:str=Field(min_length=3,max_length=200)
    note:str=Field(min_length=10,max_length=4000)
    confirm_review:Literal[True]

def ledger(doc):return Stored.model_validate(doc.data_collection or {})

def sources(doc):return {e['id']:e for e in doc.evidence if not e.get('generated')}

def geometry_signature(doc,*,include_actual_photos=False):
    return digest(dict(rooms=[r.model_dump(mode='json') for r in doc.rooms],zones=[r.model_dump(mode='json') for r in (doc.thermal_zones or [])],
                       zoning=doc.zoning,roof=doc.thermal_roof,parts=(doc.building or {}).get('parts'),state=model_state(doc),
                       source_hashes={i:e['sha256'] for i,e in sources(doc).items() if include_actual_photos or not e.get('actual_state_photo')}))

def area3(vertices):
    p=np.asarray(vertices,dtype=float)
    if len(p)<3:return 0.
    return float(np.linalg.norm(np.cross(p,np.roll(p,-1,axis=0)).sum(axis=0))/2)

def takeoff(doc):
    """Exact solver boundary polygons; opposite shared faces counted only once."""
    from .geometry import segments,horizontal_faces,opening_vertices
    from .roof_geometry import wall_vertices
    from .thermal_boundaries import classifier
    from .building_presets import targets
    ts=targets(doc)
    if not doc.rooms:return [],ts
    by={(t['kind'],t['id']):t for t in ts};parts={p['id']:p for p in (doc.building or {}).get('parts',[])}
    rooms={r.id:r for r in [*doc.rooms,*(doc.thermal_zones or [])]};cl=classifier(doc);rows=[];paired=set();seen_openings=set()
    def context(room_id,part_id,vertices):
        t=by.get(('element',part_id)) or by.get(('zone',room_id)) or by.get(('space',room_id)) or by['project',doc.id]
        ctx=copy.deepcopy(t['context'])
        from shapely.geometry import MultiPoint
        hull=MultiPoint([v[:2] for v in vertices]).convex_hull
        ctx['footprint']=[list(p) for p in (hull.exterior.coords if hull.geom_type=='Polygon' else hull.coords)]
        return ctx
    def add(id_,kind,boundary,room_id,vertices,openings,part_id=None,source_id=None,adjacent=None):
        gross=area3(vertices);holes=sum(area3(v) for _,_,v in openings)
        if gross<1e-8:return
        if holes>gross+1e-5:raise ValueError('Otvory přesahují plochu konstrukce: '+id_)
        r=rooms.get(room_id);ctx=context(room_id,part_id,vertices)
        row=dict(id=id_,kind=kind,boundary=boundary,room_id=room_id,story=r.story if r else ctx.get('story'),
                 label=KINDS[kind]+' · '+(r.name if r else room_id)+' · '+BOUNDARIES.get(boundary,boundary),
                 gross_area_m2=gross,openings_area_m2=holes,net_area_m2=max(0.,gross-holes),
                 opening_ids=[o for o,_,_ in openings],part_id=part_id,source_id=source_id or id_,context=ctx,
                 vertices=[[float(x) for x in p] for p in vertices],adjacent=adjacent,
                 measure_basis='derived_model_geometry',dimension_review='requires_model_and_source_review',
                 formula='plocha hraničního polygonu − součet ploch jeho otvorů')
        row['signature']=digest(row);rows.append(row)
    for f in segments(doc):
        for p in cl(f,wall_vertices(doc,f)):
            if p.get('construction')=='open-passage' or f.get('air_boundary'):continue
            pair=tuple(sorted([p['id'],str(p.get('adjacent'))])) if p.get('adjacent') else None
            if pair and pair in paired:continue
            if pair:paired.add(pair)
            block=f.get('source_cell',f['room']);pid=block+'-wall-'+str(f['wall']);pid=pid if pid in parts else None
            opening_data=[]
            for o in p.get('openings',[]):
                source=f.get('opening_sources',{}).get(o.id,o.id);vv=opening_vertices(f,o)
                opening_data.append((o.id,source,vv))
                # A paired internal opening has a single inventory quantity.
                opkey=tuple(sorted(tuple(round(float(x),6) for x in v) for v in vv))
                if opkey in seen_openings:continue
                seen_openings.add(opkey)
                add('opening:'+o.id,o.kind,p['boundary'],f['room'],vv,[],source if source in parts else None,source,p.get('adjacent'))
            add('surface:'+p['id'],'wall',p['boundary'],f['room'],p['vertices'],opening_data,pid,adjacent=p.get('adjacent'))
    for f in horizontal_faces(doc):
        if f.get('air_boundary') or f.get('construction')=='open-passage':continue
        pair=tuple(sorted([f['id'],str(f.get('adjacent'))])) if f.get('adjacent') else None
        if pair and pair in paired:continue
        if pair:paired.add(pair)
        kind='roof' if f['kind']=='Roof' else 'floor';block=f.get('source_cell',f['room']);pid=block+('-roof' if kind=='roof' else '-floor')
        add('surface:'+f['id'],kind,f['boundary'],f['room'],f['vertices'],[],pid if pid in parts else None,adjacent=f.get('adjacent'))
    return rows,ts

def type_snapshot(doc,c,rows,l,geometry_sha256=None):
    refs=[r for v in (c.material,c.u,c.thickness) for r in v.source_refs]
    evidence=sources(doc)
    return digest(dict(project_id=doc.id,type=c.model_dump(mode='json'),rows={i:rows.get(i,{}).get('signature') for i in c.row_ids},
        observations={i:o.model_dump(mode='json') for i,o in l.observations.items() if o.target_id in c.target_ids or o.target_id in {rows[i]['room_id'] for i in c.row_ids if i in rows}},
        sources={r.asset_id:evidence.get(r.asset_id,{}).get('sha256') for r in refs},model_state=model_state(doc),geometry_sha256=geometry_sha256 or geometry_signature(doc)))

def validate_provenance(doc,value,l):
    val=getattr(value,'value',None)
    if val in (None,''):
        if value.origin!='unknown':raise ValueError('Prázdná hodnota musí zůstat neurčená.')
        return
    if value.origin=='unknown':raise ValueError('U vyplněného údaje určete jeho původ.')
    if len(value.note.strip())<10:raise ValueError('Vyplněný údaj potřebuje konkrétní zdůvodnění původu.')
    evidence=sources(doc)
    for ref in value.source_refs:
        if ref.asset_id not in evidence or not 1<=ref.page<=(evidence[ref.asset_id].get('pages') or 1):raise ValueError('Odkaz na podklad neexistuje nebo má neplatnou stranu.')
    if value.origin in ('document','catalogue') and not value.source_refs:raise ValueError('Dokumentový nebo katalogový údaj vyžaduje uložený zdroj a konkrétní místo.')
    if value.origin in ('site_measurement','site_observation'):
        visit=l.visits.get(value.visit_id or '')
        if not visit or visit.status!='completed':raise ValueError('Zjištění na místě vyžaduje skutečně zaznamenanou dokončenou prohlídku.')

def state(doc):
    l=ledger(doc);quantity_issue=None
    try:rows,ts=takeoff(doc)
    except ValueError as exc:
        # Source collection must remain readable before analytical topology exists.
        # Mutations that use quantities still call strict takeoff(), never this fallback.
        from .building_presets import targets as model_targets
        rows=[];ts=model_targets(doc);quantity_issue=str(exc)
    by={r['id']:r for r in rows};targets={(t['kind'],t['id']):t for t in ts};types=[];assigned=Counter();geometry_sha=geometry_signature(doc)
    for c in l.types.values():
        sha=type_snapshot(doc,c,by,l,geometry_sha);receipt=next((r for r in reversed(l.reviews) if r.type_id==c.id),None)
        status='pending' if not receipt else receipt.decision if receipt.snapshot_sha256==sha else 'stale'
        own=[by[i] for i in c.row_ids if i in by];issues=[]
        if len(own)!=len(c.row_ids):issues.append('Některá přiřazená plocha se změnila nebo chybí.')
        if c.state!=model_state(doc):issues.append('Typ se vztahuje k jinému modelovanému stavu.')
        for r in own:
            assigned[r['id']]+=1
            if r['kind']!=c.kind:issues.append('Typ neodpovídá druhu přiřazené plochy.')
        if issues:status='stale'
        target=next((targets.get(('element',i)) for i in c.target_ids if targets.get(('element',i))),None)
        ctx=copy.deepcopy(own[0]['context'] if own else target['context'] if target else targets['project',doc.id]['context'])
        contexts=[r['context'] for r in own] or [targets['element',i]['context'] for i in c.target_ids if ('element',i) in targets]
        ctx['footprints']=[x['footprint'] for x in contexts if x.get('footprint')]
        ctx['target_count']=len(own) or len(c.target_ids)
        ctx['host_labels']=list(dict.fromkeys(x for context in contexts for x in context['host_labels']))
        stories={x['story'] for x in contexts if x['story'] is not None}
        if len(stories)>1:ctx['story']=None;ctx['story_label']=', '.join(str(x)+'. NP' for x in sorted(stories))
        if ctx['target_count']>1:ctx['scope_label']='Skupina konkrétních částí'
        types.append(dict(**c.model_dump(mode='json'),review_status=status,snapshot_sha256=sha,
            receipt=receipt.model_dump(mode='json') if receipt else None,issues=issues,context=ctx,
            gross_area_m2=sum(r['gross_area_m2'] for r in own),openings_area_m2=sum(r['openings_area_m2'] for r in own),
            net_area_m2=sum(r['net_area_m2'] for r in own),rows=own,
            quantity_status='model_boundary_takeoff' if own else 'not_in_energy_takeoff',
            energy_inputs_applied=False,assembly_known=c.assembly_level=='complete'))
    duplicates=[i for i,n in assigned.items() if n>1]
    for t in types:
        if set(t['row_ids'])&set(duplicates):t['issues'].append('Plocha je přiřazena více typům.');t['review_status']='conflict'
    accepted={i for t in types if t['review_status']=='accepted' and t['u']['value'] is not None for i in t['row_ids']}
    energy=[r for r in rows if r['boundary'] in ('Outdoors','Ground')]
    assigned_parts={i for t in l.types.values() for i in t.target_ids}
    native_parts=[p for p in (doc.building or {}).get('parts',[]) if p['kind'] in ('facade','partition','slab','roof','window','door','stair')]
    represented={r['part_id'] for r in rows if r['part_id']}
    observations=[]
    for o in l.observations.values():
        t=targets.get((o.target_kind,o.target_id));observations.append(dict(**o.model_dump(mode='json'),context=t.get('context') if t else None,target_label=t.get('display_label') if t else o.target_id,stale=t is None))
    tasks=[]
    type_status={t['id']:t['review_status'] for t in types}
    for task in l.tasks.values():
        t=targets.get((task.target_kind,task.target_id))
        effective='needs_more' if task.status=='resolved' and task.type_id and type_status.get(task.type_id)!='accepted' else task.status
        tasks.append(dict(**task.model_dump(mode='json'),effective_status=effective,context=t.get('context') if t else None,target_label=t.get('display_label') if t else task.target_id))
    return dict(project_id=doc.id,revision=doc.revision,collection_sha256=digest(l.model_dump(mode='json')),persisted=doc.data_collection is not None,
        quantity_available=quantity_issue is None,quantity_issue=quantity_issue,
        model_state=model_state(doc),geometry_sha256=geometry_sha,prepared_current=l.prepared_geometry_sha256==geometry_sha,
        visits=[v.model_dump(mode='json') for v in l.visits.values()],observations=observations,types=types,tasks=tasks,rows=rows,targets=ts,
        origins=ORIGINS,kinds=KINDS,plan_context=[dict(id=r.id,story=r.story,polygon=r.polygon) for r in doc.rooms],
        source_documents=[dict(id=e['id'],filename=e['filename'],pages=e.get('pages') or 1,kind=e['kind']) for e in sources(doc).values()],
        physical_parts_not_in_takeoff=[dict(id=p['id'],kind=p['kind'],name=p['name'],reason='Fyzický díl není samostatně přiřazený výpočtové ploše v tomto přehledu. Může jít o vnitřní konstrukci, část jednoho celku nebo rozdíl geometrie; nulová výměra se nedosazuje.') for p in native_parts if p['id'] not in represented],
        summary=dict(rows=len(rows),energy_rows=len(energy),energy_area_m2=sum(r['net_area_m2'] for r in energy) if quantity_issue is None else None,
            accepted_energy_area_m2=sum(r['net_area_m2'] for r in energy if r['id'] in accepted) if quantity_issue is None else None,unassigned_rows=sum(r['id'] not in assigned for r in rows),
            duplicate_rows=duplicates,open_tasks=sum(t['effective_status']!='resolved' for t in tasks),accepted_types=sum(t['review_status']=='accepted' for t in types),types=len(types),
            physical_parts=len(native_parts),unassigned_physical_parts=sum(p['id'] not in assigned_parts for p in native_parts),
            completed_visits=sum(v.status=='completed' for v in l.visits.values())),
        collection_ready_for_transfer=bool(energy) and all(r['id'] in accepted for r in energy) and not duplicates,
        energy_inputs_applied=False,request_schema=Change.model_json_schema(),type_schema=ConstructionType.model_json_schema(),observation_schema=Observation.model_json_schema(),
        visit_schema=Visit.model_json_schema(),policy='Původ údaje a přijetí specialistou jsou nezávislé. Přijatý odborný odhad zůstává odhadem; chybějící skryté vrstvy se nevymýšlejí. Výměry jsou z aktuálního modelu, jeho správnost se kontroluje zvlášť. Sběr dat nemění výpočetní vstupy ani schválení PENB.')

def prepare(doc,l,rows,ts):
    groups=defaultdict(list)
    for r in rows:groups[r['kind'],r['room_id'],r['boundary']].append(r)
    # Do not reassign an existing expert grouping or silently replace its values.
    assigned={i for c in l.types.values() for i in c.row_ids}
    for key,items in groups.items():
        items=[r for r in items if r['id'] not in assigned]
        if not items:continue
        id_='type-'+digest(key)[:12];id_=id_ if id_ not in l.types else id_+'-'+digest([r['id'] for r in items])[:6]
        c=ConstructionType(id=id_,name=items[0]['label'],kind=key[0],state=model_state(doc),row_ids=[r['id'] for r in items],
            target_ids=list(dict.fromkeys(r['part_id'] for r in items if r['part_id'])),
            note='Pracovní seskupení podle druhu, bloku a sousedního prostředí; shodnost skladeb musí posoudit specialista.')
        l.types[id_]=c
        t=next((t for t in ts if t['kind']=='element' and t['id'] in c.target_ids),None) or next((t for t in ts if t['kind'] in ('zone','space') and t['id']==key[1]),None)
        l.tasks['verify-'+id_]=Task(id='verify-'+id_,title='Upřesnit '+c.name,target_kind=t['kind'] if t else 'project',target_id=t['id'] if t else doc.id,type_id=id_,
            route='specialist',reason='Rozměry poskytuje model; skladba a U této pracovní skupiny zatím nejsou odborně přijaté. Rozdílné konstrukce rozdělte do samostatných typů.')
    # Interior elements and native details must not disappear merely because
    # there is no standalone analytical face. Keep material scope, area unknown.
    claimed={i for c in l.types.values() for i in c.target_ids};physical_groups=defaultdict(list)
    kindmap=dict(facade='wall',partition='partition',slab='floor',roof='roof',window='window',door='door',stair='stair')
    for t in ts:
        if t['kind']=='element' and t['id'] not in claimed and t.get('part_kind') in kindmap:
            physical_groups[kindmap[t['part_kind']],tuple(t['context']['related_room_ids'])].append(t)
    for key,items in physical_groups.items():
        id_='physical-'+digest(key)[:12]
        if id_ in l.types:continue
        ctx=items[0]['context'];name=KINDS[key[0]]+' · '+(' / '.join(ctx['host_labels']) or ctx['story_label'])+' · fyzické díly'
        l.types[id_]=ConstructionType(id=id_,name=name,kind=key[0],state=model_state(doc),target_ids=[t['id'] for t in items],
            note='Fyzické díly bez samostatné vazby do výpočtových výměr. Materiál se posoudí zvlášť; plocha se nepovažuje za nulovou.')
        l.tasks['verify-'+id_]=Task(id='verify-'+id_,title='Posoudit '+name,target_kind='element',target_id=items[0]['id'],type_id=id_,route='specialist',
            reason='Tyto díly včetně vnitřních konstrukcí zůstávají v materiálovém soupisu. Ověřte jejich skladbu a zda mají patřit do výpočtových hranic; chybějící vazba není nulová plocha.')
    if not any(v.status=='completed' for v in l.visits.values()):
        l.tasks.setdefault('site-visit',Task(id='site-visit',title='Prohlídka a fotografie stávajícího objektu',target_id=doc.id,route='site',reason='Chybí záznam návštěvy specialisty. U návrhového modelu návštěva ověřuje stávající či zachované části; nové konstrukce doloží projekt.'))
    l.prepared_geometry_sha256=geometry_signature(doc)

def candidate(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    l=ledger(doc)
    if body.collection_sha256!=digest(l.model_dump(mode='json')):raise ValueError('Sběr dat se změnil; obnovte náhled.')
    rows,ts=takeoff(doc);by={r['id']:r for r in rows};targets={(t['kind'],t['id']) for t in ts}
    op=body.operation
    if op=='prepare':prepare(doc,l,rows,ts)
    elif op=='upsert_type':
        c=ConstructionType.model_validate(body.payload)
        if c.state!=model_state(doc):raise ValueError('Typ konstrukce musí odpovídat modelovanému stavu.')
        if any(i not in by or by[i]['kind']!=c.kind for i in c.row_ids):raise ValueError('Neexistující nebo druhově odlišná plocha.')
        if not c.row_ids and not c.target_ids:raise ValueError('Typ potřebuje konkrétní přiřazení.')
        if any(('element',i) not in targets for i in c.target_ids):raise ValueError('Neexistující cílový díl.')
        for v in (c.material,c.u,c.thickness):validate_provenance(doc,v,l)
        if c.state=='proposed' and not c.existing_retained and any(v.origin.startswith('site_') for v in (c.material,c.u,c.thickness)):
            raise ValueError('Prohlídka nedokládá nové navrhované konstrukce; vymezte zachovanou stávající konstrukci nebo použijte projektový podklad.')
        conflicts=set(c.row_ids)&{i for x in l.types.values() if x.id!=c.id for i in x.row_ids}
        if conflicts:raise ValueError('Plochy jsou již v jiném typu; nejprve je z něj odeberte: '+', '.join(sorted(conflicts)[:5]))
        l.types[c.id]=c
    elif op=='split_type':
        c=l.types.get(body.payload.get('type_id'));ids=body.payload.get('row_ids',[]);new_id=body.payload.get('new_id')
        if not c or not ids or not set(ids)<set(c.row_ids) or new_id in l.types:raise ValueError('Rozdělení vyžaduje vlastní podmnožinu ploch a nové ID typu.')
        new=c.model_copy(deep=True);new.id=new_id;new.name=body.payload.get('name',c.name+' · oddělená část');new.row_ids=list(ids)
        c.row_ids=[i for i in c.row_ids if i not in ids]
        for x in (c,new):x.target_ids=list(dict.fromkeys(by[i]['part_id'] for i in x.row_ids if by[i]['part_id']))
        l.types[new_id]=ConstructionType.model_validate(new.model_dump())
        l.tasks['verify-'+new_id]=Task(id='verify-'+new_id,title='Posoudit oddělený typ '+new.name,target_id=doc.id,type_id=new_id,reason='Samostatná skupina konstrukcí vyžaduje vlastní posouzení.')
    elif op=='merge_types':
        ids=body.payload.get('type_ids',[])
        if len(set(ids))<2 or any(i not in l.types for i in ids):raise ValueError('Vyberte nejméně dva skutečné typy.')
        cs=[l.types[i] for i in ids];first=cs[0]
        if len({(x.kind,x.state) for x in cs})!=1:raise ValueError('Sloučit lze jen stejný druh a modelovaný stav.')
        if len({digest(dict(material=x.material.model_dump(mode='json'),u=x.u.model_dump(mode='json'),thickness=x.thickness.model_dump(mode='json'),layers=x.layers)) for x in cs})!=1:
            raise ValueError('Typy mají rozdílné hodnoty nebo původ; nelze je sloučením přepsat.')
        first.row_ids=list(dict.fromkeys(i for x in cs for i in x.row_ids));first.target_ids=list(dict.fromkeys(i for x in cs for i in x.target_ids))
        first.name=body.payload.get('name',first.name+' · společný typ');first.note+=' Seskupeno uživatelem; shodnost skladby je samostatné odborné rozhodnutí.'
        for id_ in ids[1:]:del l.types[id_]
        for t in l.tasks.values():
            if t.type_id in ids:t.type_id=first.id;t.status='todo'
    elif op=='upsert_observation':
        o=Observation.model_validate(body.payload)
        if (o.target_kind,o.target_id) not in targets:raise ValueError('Zvolte skutečnou část budovy.')
        validate_provenance(doc,o,l);l.observations[o.id]=o
    elif op=='plan_visit':
        v=Visit.model_validate(body.payload)
        if v.status!='planned':raise ValueError('Dokončenou prohlídku zaznamená člověk v UI; plán návštěvy není návštěva.')
        if v.id in l.visits and l.visits[v.id].status=='completed':raise ValueError('Dokončenou prohlídku nelze přepsat plánem.')
        l.visits[v.id]=v
    elif op=='resolve_task':
        id_=body.payload.get('id');t=l.tasks.get(id_)
        if not t:raise ValueError('Úkol neexistuje.')
        t.status=body.payload.get('status','needs_more');t.resolution=body.payload.get('resolution','')
        t.route=body.payload.get('route',t.route)
        Task.model_validate(t.model_dump())
        if len(t.resolution.strip())<10:raise ValueError('Změna úkolu vyžaduje konkrétní zdůvodnění.')
        if id_=='site-visit' and t.status=='resolved' and not any(v.status=='completed' for v in l.visits.values()):raise ValueError('Plánovaná návštěva neuzavírá skutečnou prohlídku.')
    from .store import now
    l.events.append(dict(id=uuid4().hex,operation=op,created=now(),payload=copy.deepcopy(body.payload)))
    out=doc.model_copy(deep=True);out.data_collection=l.model_dump(mode='json');return out

def preview(doc,body):
    out=candidate(doc,body)
    before=ledger(doc).model_dump(mode='json');after=out.data_collection
    added=[dict(id=i,name=t['name'],kind=t['kind'],row_ids=t['row_ids'],target_ids=t['target_ids'],u=t['u'],material=t['material']) for i,t in after['types'].items() if i not in before['types']]
    result=dict(project_id=doc.id,revision=doc.revision,operation=body.operation,payload=body.payload,
                before_sha256=digest(ledger(doc).model_dump(mode='json')),geometry_sha256=geometry_signature(doc),
                # Event IDs/timestamps are generated only at apply; exclude them from the proposal digest.
                after_sha256=digest({k:v for k,v in out.data_collection.items() if k!='events'}),
                changes=dict(added_types=added,changed_type_ids=[i for i,t in after['types'].items() if i in before['types'] and t!=before['types'][i]],
                             removed_type_ids=sorted(set(before['types'])-set(after['types'])),added_tasks=sorted(set(after['tasks'])-set(before['tasks']))),
                geometry_unchanged=True,energy_inputs_unchanged=True)
    result['preview_sha256']=digest(result);return result

def apply(doc,body):
    p=preview(doc,body)
    if p['preview_sha256']!=body.preview_sha256:raise ValueError('Náhled sběru dat se změnil.')
    return candidate(doc,body)

def record_visit(doc,body):
    if body.revision!=doc.revision or body.collection_sha256!=digest(ledger(doc).model_dump(mode='json')):raise ValueError('Sběr dat se změnil; obnovte stránku.')
    l=ledger(doc);v=body.visit
    if v.id in l.visits and l.visits[v.id].status=='completed':raise ValueError('Dokončený záznam zachovejte; opravu zapište jako další návštěvu.')
    if v.status!='completed' or not v.date or v.date>Date.today() or len(v.specialist.strip())<3 or len(v.note.strip())<10:raise ValueError('U skutečné návštěvy vyplňte datum, jméno specialisty a konkrétní zjištění.')
    evidence=sources(doc)
    if any(evidence.get(i,{}).get('kind')!='photo' for i in v.photo_ids):raise ValueError('Fotografie prohlídky musí být skutečně nahrané snímky.')
    real={t['id'] for t in takeoff(doc)[1]}
    if any(i not in real for i in v.target_ids):raise ValueError('Rozsah návštěvy obsahuje neexistující část budovy.')
    l.visits[v.id]=v
    from .store import now
    l.events.append(dict(id=uuid4().hex,operation='complete_visit',created=now(),payload=v.model_dump(mode='json'),actor='human_ui'))
    if 'site-visit' in l.tasks:
        l.tasks['site-visit'].status='resolved' if v.photo_ids else 'needs_more'
        l.tasks['site-visit'].resolution='Návštěva zaznamenána; '+('fotografie přiložené.' if v.photo_ids else 'chybí přiřazené fotografie objektu.')
    out=doc.model_copy(deep=True);out.data_collection=l.model_dump(mode='json');return out

def review(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: obnovte stránku.')
    l=ledger(doc);c=l.types.get(body.type_id)
    if not c:raise ValueError('Typ konstrukce neexistuje.')
    rows,_=takeoff(doc);by={r['id']:r for r in rows};sha=type_snapshot(doc,c,by,l)
    if sha!=body.snapshot_sha256:raise ValueError('Změnily se hodnoty, zdroje nebo přiřazení; znovu je posuďte.')
    if any(i not in by for i in c.row_ids) or c.state!=model_state(doc):raise ValueError('Přiřazení konstrukce je zastaralé.')
    if body.decision=='accepted' and c.row_ids and c.u.value is None:raise ValueError('Před přijetím výpočtového typu doplňte jeho U; neznámé vrstvy mohou zůstat neznámé.')
    if body.decision=='accepted' and not c.row_ids and not c.material.value and c.u.value is None:raise ValueError('Nejprve doplňte alespoň skutečně posuzovanou vlastnost; prázdný typ nelze přijmout.')
    for v in (c.material,c.u,c.thickness):validate_provenance(doc,v,l)
    if c.state=='proposed' and not c.existing_retained and any(v.origin.startswith('site_') for v in (c.material,c.u,c.thickness)):
        raise ValueError('Zjištění na místě lze v návrhu použít pro výslovně zachované stávající konstrukce.')
    from .store import now
    l.reviews.append(Review(id=uuid4().hex,type_id=c.id,snapshot_sha256=sha,decision=body.decision,specialist=body.specialist,note=body.note,created=now()))
    for t in l.tasks.values():
        if t.type_id==c.id:t.status='resolved' if body.decision=='accepted' else 'needs_more';t.resolution=body.note
    out=doc.model_copy(deep=True);out.data_collection=l.model_dump(mode='json');return out

def preserve(current,doc,actor):
    """Old clients preserve the ledger; generic PUT cannot forge specialist acts."""
    old=current.data_collection
    if doc.data_collection is None:doc.data_collection=copy.deepcopy(old);return
    if doc.data_collection==old:return
    if actor not in ('data-collection','human-ui'):raise ValueError('Sběr dat ukládejte přes jeho vyhrazené funkce.')
    before=Stored.model_validate(old or {});after=Stored.model_validate(doc.data_collection)
    for category in ('events','reviews'):
        previous={r['id']:r for r in before.model_dump(mode='json')[category]};new={r['id']:r for r in after.model_dump(mode='json')[category]}
        if any(new.get(i)!=r for i,r in previous.items()):raise ValueError('Historii sběru dat ani odborného přijetí nelze smazat nebo přepsat.')
    new_reviews=[r for r in after.reviews if r.id not in {x.id for x in before.reviews}]
    new_visits=[v for v in after.visits.values() if v.status=='completed' and (v.id not in before.visits or before.visits[v.id].status!='completed')]
    if (new_reviews or new_visits) and actor!='human-ui':raise ValueError('Prohlídku a přijetí specialisty potvrzuje člověk v UI.')
    for i,v in before.visits.items():
        if v.status=='completed' and (i not in after.visits or after.visits[i]!=v):raise ValueError('Dokončenou návštěvu nelze přepsat.')
