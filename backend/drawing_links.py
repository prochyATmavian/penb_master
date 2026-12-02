"""Persistent source-view correspondences and user review, without geometry apply."""
import hashlib
import json
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator
from .models import Model
from . import store


class View(Model):
    id:str=Field(min_length=1,max_length=100)
    asset_id:str
    page:int=Field(ge=1)
    name:str=Field(min_length=1,max_length=200)
    kind:Literal['plan','section']
    state:str
    page_size:tuple[float,float]
    image_extent:tuple[float,float]
    crop:tuple[float,float,float,float]

    @model_validator(mode='after')
    def bounds(self):
        w,h=self.page_size;x,y,x1,y1=self.crop
        if not (w>0 and h>0 and 0<=x<x1<=w and 0<=y<y1<=h):raise ValueError('Neplatný výřez zdrojového listu.')
        if any(v<=0 for v in self.image_extent):raise ValueError('Neplatný rozměr obrazu.')
        return self


class Dimensions(Model):
    width_m:float|None=Field(default=None,gt=0,le=100)
    height_m:float|None=Field(default=None,gt=0,le=100)
    sill_m:float|None=Field(default=None,ge=0,le=100)


class SourceDimensions(Dimensions):
    # Source profiles can start below their selected floor datum. They are
    # observations, never accepted native aperture parameters.
    sill_m:float|None=Field(default=None,ge=-100,le=100)


class Link(Model):
    view_id:str
    bbox:tuple[float,float,float,float]
    role:Literal['cut','projection','fragment']
    boundary:str
    dimensions:SourceDimensions=Field(default_factory=SourceDimensions)
    measured_profile_height_m:float|None=Field(default=None,gt=0,le=100)
    measurement_note:str=Field(default='',max_length=2000)
    source_path_ids:list[int]=Field(default_factory=list,max_length=2000)


class HeightResolution(Model):
    """Three separate decisions; a measured profile is not an accepted aperture."""
    measurement:Literal['complete_profile','partial_profile','unavailable','conflict']
    association:Literal['documented','inferred','unresolved','conflict']
    model_use:Literal['aperture','estimated_aperture','profile','source_visual','not_applied']='not_applied'
    measurement_ids:list[str]=Field(default_factory=list,max_length=100)
    model_part_ids:list[str]=Field(default_factory=list,max_length=100)
    consensus_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    note:str=Field(min_length=1,max_length=3000)


class SearchRegion(Model):
    """Projected search position, explicitly not a discovered opening boundary."""
    view_id:str
    bbox:tuple[float,float,float,float]
    note:str=Field(min_length=1,max_length=2000)


class Element(Model):
    id:str=Field(min_length=1,max_length=100)
    kind:Literal['window','door']
    plan_view_id:str
    points:list[tuple[float,float]]=Field(min_length=2,max_length=100)
    dimensions:Dimensions
    candidate_dimensions:Dimensions|None=None
    status:Literal['linked_retained_inferred','inferred_measured_candidate','inferred_fragment','estimated','missing','conflict']
    reason_code:Literal['measured_cut','no_height_view','occluded','fragment','state_uncertain','estimated','conflict']
    estimated_dimensions:list[Literal['width_m','height_m','sill_m']]=Field(default_factory=list,max_length=3)
    explanation:str=Field(min_length=1,max_length=3000)
    needed_evidence:str=Field(min_length=1,max_length=2000)
    links:list[Link]=Field(default_factory=list,max_length=100)
    height_review:HeightResolution|None=None
    search_regions:list[SearchRegion]=Field(default_factory=list,max_length=100)


class Relation(Model):
    id:str=Field(min_length=1,max_length=100)
    plan_view_id:str
    section_view_id:str
    name:str
    explanation:str
    cut_points:list[tuple[float,float]]=Field(min_length=2,max_length=2)
    office_bbox:tuple[float,float,float,float]
    office_role:Literal['cut','background']


class LevelMeasurement(Model):
    label:str
    value_m:float=Field(ge=-100,le=1000)
    kind:Literal['elevation','height']
    source_view_ids:list[str]=Field(min_length=1,max_length=20)
    basis:Literal['measured_with_inferred_association','explicit_dimension','explicit_levels','printed_scale','derived_calibration_fallback']='measured_with_inferred_association'
    note:str


class HeightMeasurement(Model):
    """Source-bound measurement, including unmatched openings and building levels."""
    id:str=Field(min_length=1,max_length=150)
    label:str=Field(min_length=1,max_length=300)
    view_id:str
    kind:Literal['window','door','building','floor','other']
    quantity:Literal['opening_height','profile_height','sill','elevation','height','clear_height','floor_to_floor']
    value_m:float=Field(ge=-100,le=1000)
    bbox:tuple[float,float,float,float]
    method:Literal['explicit_dimension','explicit_levels','printed_scale','derived_calibration_fallback']
    scale_denominator:float|None=Field(default=None,gt=0,le=100000)
    boundary:str=Field(min_length=1,max_length=2000)
    state:str=Field(min_length=1,max_length=300)
    target_ids:list[str]=Field(default_factory=list,max_length=100)
    source_path_ids:list[int]=Field(default_factory=list,max_length=2000)
    note:str=Field(min_length=1,max_length=3000)


class Registry(Model):
    version:Literal[1]=1
    title:str
    scope:str
    source_hashes:dict[str,str]
    views:list[View]=Field(min_length=2,max_length=200)
    relations:list[Relation]=Field(default_factory=list,max_length=200)
    elements:list[Element]=Field(min_length=1,max_length=2000)
    level_measurements:list[LevelMeasurement]=Field(default_factory=list,max_length=100)
    height_measurements:list[HeightMeasurement]=Field(default_factory=list,max_length=2000)
    native_model_project_id:str|None=Field(default=None,pattern=r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
    native_model_scope:str=Field(default='',max_length=2000)
    limitations:list[str]=Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def references(self):
        views={v.id:v for v in self.views}
        if len(views)!=len(self.views) or len({e.id for e in self.elements})!=len(self.elements) or len({r.id for r in self.relations})!=len(self.relations):raise ValueError('Duplicitní identifikátor vazby, prvku nebo pohledu.')
        if set(self.source_hashes)!={v.asset_id for v in self.views}:raise ValueError('Otisky musí pokrýt právě použité originály.')
        for sha in self.source_hashes.values():
            if len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):raise ValueError('Neplatný SHA-256 zdroje.')
        for e in self.elements:
            if e.plan_view_id not in views or views[e.plan_view_id].kind!='plan':raise ValueError('Chybí půdorys prvku.')
            w,h=views[e.plan_view_id].page_size
            if any(not (0<=x<=w and 0<=y<=h) for x,y in e.points):raise ValueError('Prvek leží mimo půdorys.')
            for link in e.links:
                if link.view_id not in views or views[link.view_id].kind!='section':raise ValueError('Chybí řez vazby.')
                x,y,x1,y1=link.bbox;w,h=views[link.view_id].page_size
                if not (0<=x<=x1<=w and 0<=y<=y1<=h):raise ValueError('Vazba leží mimo řez.')
            for region in e.search_regions:
                if region.view_id not in views or views[region.view_id].kind!='section':raise ValueError('Chybí řez hledané oblasti.')
                x,y,x1,y1=region.bbox;w,h=views[region.view_id].page_size
                if not (0<=x<x1<=w and 0<=y<y1<=h):raise ValueError('Hledaná oblast leží mimo řez.')
            if e.status in ('missing','inferred_fragment','inferred_measured_candidate','conflict') and (e.dimensions.height_m is not None or e.dimensions.sill_m is not None):raise ValueError('Neověřená výška/parapet musí zůstat neznámá; kandidát patří zvlášť.')
            if e.status=='estimated':
                if (not e.estimated_dimensions or len(set(e.estimated_dimensions))!=len(e.estimated_dimensions)
                        or any(getattr(e.dimensions,k) is None for k in e.estimated_dimensions)
                        or e.reason_code!='estimated'):
                    raise ValueError('Odhad musí výslovně pojmenovat odhadované rozměry a jejich hodnoty.')
            elif e.estimated_dimensions:raise ValueError('Odhadované rozměry nesmějí být označeny jako měření.')
        for r in self.relations:
            if r.plan_view_id not in views or views[r.plan_view_id].kind!='plan' or r.section_view_id not in views or views[r.section_view_id].kind!='section':raise ValueError('Neplatná vazba půdorysu a řezu.')
        if any(id_ not in views or views[id_].kind!='section' for level in self.level_measurements for id_ in level.source_view_ids):raise ValueError('Výškové měření musí odkazovat na existující řez.')
        if len({m.id for m in self.height_measurements})!=len(self.height_measurements):raise ValueError('Duplicitní výškové měření.')
        for m in self.height_measurements:
            if m.view_id not in views:raise ValueError('Výškové měření nemá zdrojový pohled.')
            x,y,x1,y1=m.bbox;w,h=views[m.view_id].page_size
            if not (0<=x<=x1<=w and 0<=y<=y1<=h):raise ValueError('Výškové měření leží mimo zdroj.')
            if m.quantity not in ('elevation','sill') and m.value_m<=0:raise ValueError('Výška musí být kladná.')
            if m.method=='printed_scale' and m.scale_denominator is None:raise ValueError('Měření podle měřítka musí uchovat jeho jmenovatel.')
            if any(id_ not in {e.id for e in self.elements} for id_ in m.target_ids):raise ValueError('Výškové měření odkazuje na neznámý půdorysný prvek.')
        measurements={m.id:m for m in self.height_measurements}
        for e in self.elements:
            r=e.height_review
            if r is None:continue
            if any(id_ not in measurements for id_ in r.measurement_ids):raise ValueError('Přezkum výšky odkazuje na neznámé měření.')
            if any(e.id not in measurements[id_].target_ids for id_ in r.measurement_ids):raise ValueError('Měření není přiřazené přezkoumávanému otvoru.')
            if r.measurement in ('complete_profile','partial_profile') and not r.measurement_ids:raise ValueError('Naměřený profil musí mít zdrojové měření.')
            if r.model_use!='not_applied':
                if r.model_use=='estimated_aperture':
                    if (e.status!='estimated' or r.association not in ('documented','inferred')
                            or not r.model_part_ids or e.dimensions.width_m is None
                            or e.dimensions.height_m is None or e.dimensions.sill_m is None
                            or e.dimensions.width_m<=0 or e.dimensions.height_m<=0 or e.dimensions.sill_m<0):
                        raise ValueError('Odhadovaný celý otvor vyžaduje výslovný stav odhadu, přiřazení, rozměry a ID dílu.')
                    continue
                permitted=('complete_profile','partial_profile') if r.model_use=='source_visual' else ('complete_profile',)
                if r.association not in ('documented','inferred') or r.measurement not in permitted or not r.model_part_ids:raise ValueError('Přenos do modelu vyžaduje zdrojový profil, přiřazení a ID dílu; otvor vyžaduje celý profil.')
                if r.model_use=='aperture' and e.dimensions.height_m is None:raise ValueError('Stavební otvor musí mít přijatou výšku.')
            elif r.model_part_ids:raise ValueError('Nepřenesený otvor nesmí uvádět díly modelu.')
        return self


class Record(Model):
    revision:int
    registry:Registry


class Review(Model):
    revision:int
    registry_sha256:str
    item_id:str
    decision:Literal['confirmed','rejected','unresolved']
    note:str=Field(default='',max_length=3000)


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def geometry_hash(doc):
    return digest(dict(building=doc.building,recipe=(doc.reconstruction or {}).get('document_recipe'),
                       rooms=[r.model_dump(mode='json') for r in doc.rooms]))


def source_issues(doc,registry):
    evidence={e['id']:e for e in doc.evidence}
    issues=[]
    for id_,sha in registry.source_hashes.items():
        if evidence.get(id_,{}).get('sha256')!=sha:issues.append('Zdroj chybí nebo se změnil: '+id_)
    for v in registry.views:
        if v.page>evidence.get(v.asset_id,{}).get('pages',1):issues.append('Strana neexistuje: '+v.id)
    return issues


def state(doc):
    saved=(doc.reconstruction or {}).get('drawing_links')
    if not saved:return dict(available=False,project_id=doc.id,revision=doc.revision)
    registry=Registry.model_validate(saved['registry'])
    issues=source_issues(doc,registry)
    if saved['geometry_sha256']!=geometry_hash(doc):issues.append('Geometrie modelu se od založení kontroly změnila; vazby znovu prověřte.')
    sha=digest(registry.model_dump(mode='json'))
    reviews={r['item_id']:r for r in saved.get('reviews',[]) if r['registry_sha256']==sha and r.get('geometry_sha256')==saved['geometry_sha256']}
    return dict(available=True,project_id=doc.id,revision=doc.revision,registry=registry.model_dump(mode='json'),
                registry_sha256=sha,current=not issues,issues=issues,reviews=reviews,
                confirmed_count=sum(r['decision']=='confirmed' for r in reviews.values()) if not issues else 0,
                source_review_does_not_apply_geometry=True)


def record(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí při registraci vazeb.')
    issues=source_issues(doc,body.registry)
    if issues:raise ValueError('; '.join(issues))
    used=[e for e in body.registry.elements if e.height_review and e.height_review.model_use!='not_applied']
    if used and not body.registry.native_model_project_id:raise ValueError('Použití ve 3D vyžaduje konkrétní modelový projekt.')
    if doc.id==body.registry.native_model_project_id:
        parts={p['id']:p for p in (doc.building or {}).get('parts',[])}
        measurements={m.id:m for m in body.registry.height_measurements}
        for e in used:
            r=e.height_review
            assembled=False
            if r.model_use in ('aperture','estimated_aperture') and len(r.model_part_ids)>1:
                pieces=[parts[k] for k in r.model_part_ids if k in parts]
                if len(pieces)!=len(set(r.model_part_ids)) or len(set(r.model_part_ids))!=len(r.model_part_ids):raise ValueError('Neúplný nebo duplicitní soubor dílů celého otvoru.')
                spans=[];xy=[]
                for p in pieces:
                    v=p.get('vertices',[]);detail=p.get('details',{})
                    if not v or p.get('kind')!=e.kind or detail.get('source_opening_id')!=e.id or abs(detail.get('width_m',0)-(e.dimensions.width_m or 0))>.005:raise ValueError('Díly nepatří stejnému celému otvoru.')
                    spans.append((min(q[2] for q in v),max(q[2] for q in v)))
                    xy.append([min(q[i] for q in v) for i in (0,1)]+[max(q[i] for q in v) for i in (0,1)])
                spans.sort()
                if (any(abs(a[1]-b[0])>.005 for a,b in zip(spans,spans[1:]))
                        or any(max(abs(a-b) for a,b in zip(xy[0],bounds))>.005 for bounds in xy[1:])
                        or abs(spans[-1][1]-spans[0][0]-(e.dimensions.height_m or 0))>.005):
                    raise ValueError('Díly nevytvářejí celý souvislý otvor stejné polohy a výšky.')
                assembled=True
            for id_ in r.model_part_ids:
                if id_ not in parts:raise ValueError('Uváděný díl není uložený v modelu: '+id_)
                p=parts[id_]
                if r.model_use=='estimated_aperture' and (p.get('provenance')!='assumed' or p.get('kind')!=e.kind or p.get('details',{}).get('representation')!='aperture'):
                    raise ValueError('Odhadovaný otvor musí být skutečný celý díl s původem assumed, nikoli měřený profil.')
                if r.model_use=='source_visual' and not (p.get('details',{}).get('visual_only') and p.get('details',{}).get('energy_applied') is False):raise ValueError('Zdrojový detail nesmí být stavební ani tepelný otvor.')
                z=[v[2] for v in p.get('vertices',[])];height=max(z)-min(z) if z else None
                expected=[e.dimensions.height_m] if r.model_use in ('aperture','estimated_aperture') else [measurements[k].value_m for k in r.measurement_ids if measurements[k].quantity in ('opening_height','profile_height','height')]
                if not assembled and (height is None or not any(v is not None and abs(height-v)<=.005 for v in expected)):raise ValueError('Uložená výška dílu neodpovídá uváděnému měření: '+id_)
    data=body.registry.model_dump(mode='json');prior=(doc.reconstruction or {}).get('drawing_links',{})
    draft=doc.model_copy(deep=True)
    draft.reconstruction=dict(draft.reconstruction or {},drawing_links=dict(registry=data,
        registry_sha256=digest(data),geometry_sha256=geometry_hash(doc),created=store.now(),
        reviews=prior.get('reviews',[])))
    return draft


def review(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí při kontrole vazby.')
    info=state(doc)
    if not info['available'] or not info['current'] or body.registry_sha256!=info['registry_sha256']:raise ValueError('Registr nebo podklady se změnily; načtěte aktuální kontrolu.')
    reg=info['registry'];elements={'element:'+e['id']+':'+v['id']:(e,v['id']) for e in reg['elements'] for v in reg['views'] if v['kind']=='section'};relations={'section:'+r['id']:r for r in reg['relations']}
    if body.item_id not in elements and body.item_id not in relations:raise ValueError('Neznámý prvek kontroly.')
    if body.decision=='confirmed' and body.item_id in elements:
        e,view_id=elements[body.item_id]
        if not any(l['view_id']==view_id for l in e['links']):raise ValueError('Bez doloženého protějšku nelze potvrdit vazbu.')
    draft=doc.model_copy(deep=True);saved=draft.reconstruction['drawing_links']
    saved['reviews'].append(dict(id=str(uuid4()),created=store.now(),registry_sha256=info['registry_sha256'],
        item_id=body.item_id,decision=body.decision,note=body.note,geometry_sha256=saved['geometry_sha256'],
        scope='link_only; no dimension acceptance, geometry apply or building approval'))
    return draft
