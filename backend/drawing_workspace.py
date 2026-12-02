"""Persistent, source-coordinate 2D review shared by AI, manual tools and BIM.

Review edits do not change meshes. Complete openings use the existing guarded
opening compiler; source profiles never become whole windows automatically.
"""
import copy, hashlib, json, math, re
from typing import Literal
from uuid import uuid4
from pathlib import Path
from pydantic import Field, model_validator
from .models import Model
from . import document_building as db, document_openings as openings, store
from .source_data import Source

METHODS=('explicit_dimension','explicit_levels','printed_scale','derived','estimated','manual','unknown')
class Dimension(Model):
    value_m:float|None=Field(default=None,ge=-1000,le=1000)
    method:Literal['explicit_dimension','explicit_levels','printed_scale','derived','estimated','manual','unknown']='unknown'
    expression:str=Field(default='',max_length=2000)
    source_note:str=Field(default='',max_length=3000)

class Properties(Model):
    material:str=Field(default='',max_length=300)
    basis:Literal['documented','estimated','manual','unknown']='unknown'
    source_note:str=Field(default='',max_length=3000)
    u_w_m2k:float|None=Field(default=None,gt=0,le=100)
    g_value:float|None=Field(default=None,ge=0,le=1)
    frame_material:str=Field(default='',max_length=300)
    fire_rating:str=Field(default='',max_length=100)
    layers:list[dict[str,str|float|None]]=Field(default_factory=list,max_length=100)
    additional:dict[str,str]=Field(default_factory=dict,max_length=100)
    source_refs:list[Source]=Field(default_factory=list,max_length=30)
    state:Literal['existing','proposed','unknown']='unknown'
    assignment_basis:Literal['documented','inferred','manual','unknown']='unknown'
    detail_level:Literal['classification','partial_assembly','assembly']='classification'

class View(Model):
    id:str=Field(min_length=1,max_length=150)
    asset_id:str
    page:int=Field(ge=1)
    name:str
    kind:Literal['plan','section']
    state:str='Neurčeno'
    page_size:tuple[float,float]
    image_extent:tuple[float,float]
    crop:tuple[float,float,float,float]
    m_per_unit:float|None=Field(default=None,gt=0,le=100)
    scale_denominator:float|None=Field(default=None,gt=0)
    calibration_note:str=''
    sheet_id:str|None=None
    part_bbox:tuple[float,float,float,float]|None=None

class Feature(Model):
    id:str=Field(min_length=1,max_length=150,pattern=r'^[A-Za-z0-9_-]+$')
    name:str
    code:str=Field(default='',max_length=100)
    kind:Literal['wall','window','door','profile','measurement','stair','outline','other']
    view_id:str
    points:list[tuple[float,float]]=Field(min_length=2,max_length=500)
    closed:bool=False
    method:Literal['explicit_dimension','explicit_levels','printed_scale','derived','estimated','manual','unknown']='derived'
    origin:Literal['ai','manual','model_import']='model_import'
    note:str=Field(default='',max_length=4000)
    source_path_ids:list[int]=Field(default_factory=list,max_length=2500)
    host_id:str|None=None
    native_host_kind:Literal['block','partition']|None=None
    native_host_id:str|None=None
    wall_index:int|None=None
    native_part_ids:list[str]=Field(default_factory=list,max_length=100)
    model_use:Literal['applied','source_only','not_applied','pending']='not_applied'
    height:Dimension=Field(default_factory=Dimension)
    sill:Dimension=Field(default_factory=Dimension)
    edge_dimensions:dict[int,Dimension]=Field(default_factory=dict,max_length=500)
    properties:Properties=Field(default_factory=Properties)
    measurement_quantity:str='length'

class SectionShape(Model):
    points:list[tuple[float,float]]=Field(min_length=2,max_length=500)
    closed:bool=True
    holes:list[list[tuple[float,float]]]=Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def enough_points(self):
        if self.closed and len(self.points)<3:raise ValueError('Uzavřená oblast stěny vyžaduje alespoň tři body.')
        if self.closed:
            from shapely.geometry import Polygon
            if any(len(ring)<3 for ring in self.holes):raise ValueError('Otvor oblasti musí mít alespoň tři body.')
            polygon=Polygon(self.points,self.holes)
            if not polygon.is_valid or polygon.area<=1e-8:raise ValueError('Oblast stěny musí být platný nenulový polygon.')
        elif self.holes:raise ValueError('Čára nemůže mít polygonové otvory.')
        return self

class SectionHighlight(Model):
    plan_wall_id:str
    section_view_id:str
    shapes:list[SectionShape]=Field(min_length=1,max_length=100)
    source_path_ids:list[int]=Field(default_factory=list,max_length=5000)
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    basis:Literal['source_geometry','inferred','manual']='source_geometry'
    note:str=Field(min_length=10,max_length=4000)

class WallLink(Model):
    id:str=Field(default_factory=lambda:'link-'+uuid4().hex[:12])
    plan_wall_id:str
    section_view_id:str
    section_feature_id:str|None=None
    section_highlight:SectionHighlight|None=None
    plan_segments:list[tuple[tuple[float,float],tuple[float,float]]]=Field(default_factory=list,max_length=100)
    section_side:Literal['left','right','facade','cut','background']='facade'
    orientation:Literal['same','reversed','unknown']='unknown'
    status:Literal['inferred','confirmed','unresolved','rejected']='inferred'
    note:str=Field(min_length=1,max_length=3000)

class DocumentRole(Model):
    asset_id:str
    purpose:Literal['plan','section','assemblies','other']
    pages:list[int]=Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def positive_pages(self):
        if any(n<1 for n in self.pages):raise ValueError('Čísla stran začínají od jedné.')
        return self

class Workspace(Model):
    version:Literal[1]=1
    geometry_sha256:str
    source_hashes:dict[str,str]
    views:list[View]=Field(default_factory=list,max_length=300)
    features:list[Feature]=Field(default_factory=list,max_length=5000)
    links:list[WallLink]=Field(default_factory=list,max_length=1000)
    documents:list[DocumentRole]=Field(default_factory=list,max_length=1000)
    step:int=Field(default=1,ge=1,le=5)
    events:list[dict]=Field(default_factory=list,max_length=10000)

    @model_validator(mode='after')
    def references(self):
        views={v.id:v for v in self.views};features={f.id:f for f in self.features}
        if len(views)!=len(self.views) or len(features)!=len(self.features):raise ValueError('Duplicitní ID pohledu nebo prvku.')
        for v in self.views:
            w,h=v.page_size;x0,y0,x1,y1=v.crop
            if not (0<=x0<x1<=w and 0<=y0<y1<=h):raise ValueError('Neplatný výřez podkladu.')
        for f in self.features:
            if f.view_id not in views:raise ValueError('Prvek odkazuje na neznámý pohled.')
            w,h=views[f.view_id].page_size
            if any(not(0<=x<=w and 0<=y<=h) for x,y in f.points):raise ValueError('Prvek leží mimo originální podklad.')
            if f.host_id and (f.host_id not in features or features[f.host_id].kind!='wall'):raise ValueError('Otvor nemá platnou hostitelskou stěnu.')
            if f.host_id and features[f.host_id].view_id!=f.view_id:raise ValueError('Otvor a hostitel jsou na jiných listech.')
            n=len(f.points) if f.closed else len(f.points)-1
            if any(k<0 or k>=n for k in f.edge_dimensions):raise ValueError('Kóta odkazuje na neexistující úsek.')
        for link in self.links:
            if link.plan_wall_id not in features or features[link.plan_wall_id].kind!='wall':raise ValueError('Vazba nemá půdorysnou stěnu.')
            if link.section_view_id not in views or views[link.section_view_id].kind!='section':raise ValueError('Vazba nemá řez.')
            if link.section_feature_id and (link.section_feature_id not in features or features[link.section_feature_id].view_id!=link.section_view_id):raise ValueError('Vybraný úsek nepatří danému řezu.')
            plan_view=views[features[link.plan_wall_id].view_id]
            if any(not(0<=x<=plan_view.page_size[0] and 0<=y<=plan_view.page_size[1]) for segment in link.plan_segments for x,y in segment):raise ValueError('Přiřazený úsek stěny leží mimo půdorys.')
            if link.section_highlight:
                if link.section_highlight.plan_wall_id!=link.plan_wall_id or link.section_highlight.section_view_id!=link.section_view_id:raise ValueError('Obrys patří jiné stěně nebo jinému řezu.')
                view=views[link.section_view_id];width,height=view.page_size
                if link.section_highlight.source_sha256!=self.source_hashes.get(view.asset_id):raise ValueError('Oblast stěny odkazuje na jiný zdrojový soubor.')
                if any(not(0<=x<=width and 0<=y<=height) for shape in link.section_highlight.shapes for ring in [shape.points,*shape.holes] for x,y in ring):raise ValueError('Oblast stěny leží mimo zdrojový list řezu.')

        return self

class Change(Model):
    revision:int
    workspace_sha256:str
    operation:Literal['initialize','set_step','set_documents','upsert_view','upsert_feature','upsert_features_batch','add_opening','set_geometry','set_dimension','set_link','set_properties','set_properties_batch','remove_feature']
    payload:dict=Field(default_factory=dict)

class OpeningRequest(Model):
    revision:int
    workspace_sha256:str
    feature_id:str
    preview_sha256:str|None=None

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def geometry_hash(doc):return digest(dict(recipe=(doc.reconstruction or {}).get('document_recipe'),building=doc.building,rooms=[r.model_dump(mode='json') for r in doc.rooms]))
def props_for(doc,ids):
    catalog=doc.construction_inputs or {}
    types=catalog.get('types',{});assign=catalog.get('assignments',{})
    found=[types[assign[id_]['construction_id']] for id_ in ids if id_ in assign and assign[id_]['construction_id'] in types]
    if not found:return Properties()
    c=found[0]
    return Properties(material=c['name'],basis=c.get('u_basis','unknown'),source_note=c['note'],u_w_m2k=c.get('u_w_m2k'),layers=c.get('layers') or [],source_refs=c.get('source_refs') or [],state=c.get('state','unknown'),assignment_basis='inferred' if any(assign[i]['basis']=='inferred' for i in ids if i in assign) else 'documented',detail_level='partial_assembly' if c.get('layers') else 'classification')

def pdf_view(doc,asset_id,page,kind):
    e=next(e for e in doc.evidence if e['id']==asset_id)
    path=store.DATA/'evidence'/doc.id/asset_id/e['filename'];size=[1000.,1000.];extent=size[:];scale=None
    if path.suffix.lower()=='.pdf' and path.exists():
        import fitz
        with fitz.open(path) as pdf:
            p=pdf[page-1];size=[p.rect.width,p.rect.height];z=min(1800/max(size),2)
            extent=[math.ceil(v*z)/z for v in size]
            scales={int(x) for x in re.findall(r'1\s*:\s*(\d+)\b',p.get_text())}
            if len(scales)==1:scale=scales.pop()
    elif path.exists() and path.suffix.lower() in ('.png','.jpg','.jpeg','.webp','.heic','.heif'):
        from PIL import Image
        with Image.open(path) as picture:size=list(picture.size);extent=size[:]
    return View(id=f'{asset_id}-p{page}-{kind}',asset_id=asset_id,page=page,name=f'{e["filename"]} · {page}',kind=kind,page_size=size,image_extent=extent,crop=[0,0,*size],scale_denominator=scale,m_per_unit=scale*.0254/72 if scale else None,calibration_note='Měřítko přečtené z původního PDF; při samostatných obrazech je nutná kontrola jeho příslušnosti.' if scale else 'Měřítko zatím není doložené.')

def project_sheet_points(points,source_view,source_frame,target_view,target_frame):
    source=db.Sheet.model_validate(source_frame);target=db.Sheet.model_validate(target_frame)
    trace=db.Trace(sheet_id=source.id,points=[(x/source_view.image_extent[0],y/source_view.image_extent[1]) for x,y in points])
    xy=db.points(trace,{source.id:source})
    span=math.hypot(*((end-start)*pixels for start,end,pixels in zip(*target.anchor,target.image_size)))
    scale=target.length_m/span
    angle=math.radians(target.rotation_deg);cos,sin=math.cos(angle),math.sin(angle)
    return [((target.origin[0]+(x*cos+y*sin)/(scale*target.image_size[0]))*target_view.image_extent[0],
             (target.origin[1]+(x*sin-y*cos)/(scale*target.image_size[1]))*target_view.image_extent[1]) for x,y in xy]


def seed(doc):
    reg=(doc.reconstruction or {}).get('drawing_links',{}).get('registry',{})
    recipe=(doc.reconstruction or {}).get('document_recipe',{}).get('parameters',{})
    views=[];features=[]
    for v in reg.get('views',[]):
        raw={k:v[k] for k in ['id','asset_id','page','name','kind','state','page_size','image_extent','crop']}
        view=View(**raw)
        relation=next((r for r in reg.get('relations',[]) if r['section_view_id']==v['id']),None)
        if relation:view.part_bbox=relation['office_bbox']
        scales={m['scale_denominator'] for m in reg.get('height_measurements',[]) if m['view_id']==v['id'] and m.get('scale_denominator')}
        if len(scales)==1:
            n=scales.pop();view.scale_denominator=n;view.m_per_unit=n*.0254/72;view.calibration_note=f'Vlastní měřítko obrazu 1:{n:g}, převzaté z uložených zdrojových měření.'
        views.append(view)
    for sheet in recipe.get('sheets',[]):
        view=next((v for v in views if v.kind=='plan' and v.asset_id==sheet['asset_id'] and v.page==sheet['page'] and v.sheet_id in (None,sheet['id'])),None)
        if view is None:
            view=pdf_view(doc,sheet['asset_id'],sheet['page'],'plan')
            if any(v.id==view.id for v in views):view.id+='-'+sheet['id']
            views.append(view)
            # A native raster sheet without PDF uses original raster coordinates.
            if view.page_size==[1000.,1000.] or tuple(view.page_size)==(1000.,1000.):view.page_size=tuple(sheet['image_size']);view.image_extent=tuple(sheet['image_size']);view.crop=(0,0,*sheet['image_size'])
        view.sheet_id=sheet['id'];anchor=[[u*view.image_extent[0],v*view.image_extent[1]] for u,v in sheet['anchor']]
        view.m_per_unit=sheet['length_m']/math.dist(*anchor);view.calibration_note=sheet['observation']
        if '1:125' in sheet['observation'] or '1:125' in view.calibration_note:view.scale_denominator=125
    by_sheet={v.sheet_id:v for v in views if v.sheet_id}
    def source(trace):
        v=by_sheet[trace['sheet_id']];return v,[[p[0]*v.image_extent[0],p[1]*v.image_extent[1]] for p in trace['points']]
    for block in recipe.get('blocks',[]):
        view,pts=source(block['trace'])
        for i,a in enumerate(pts):
            native=block['id']+f'-wall-{i}';features.append(Feature(id=native,name=f'Obvodová stěna {i+1}',kind='wall',view_id=view.id,points=[a,pts[(i+1)%len(pts)]],method='printed_scale' if view.scale_denominator else 'derived',note=block['reference']['observation'],native_host_kind='block',native_host_id=block['id'],wall_index=i,native_part_ids=[native],model_use='applied',properties=props_for(doc,[native])))
        for suffix,label in [('floor','Podlaha'),('roof','Střecha')]:
            ids=[p['id'] for p in (doc.building or {}).get('parts',[]) if p['id']==block['id']+'-'+suffix or p['id'].startswith(block['id']+'-'+suffix+'-')]
            if ids:features.append(Feature(id=block['id']+'-'+suffix+'-plan',name=label+' · '+block['name'],kind='other',view_id=view.id,points=pts,closed=True,method='derived',native_part_ids=ids,model_use='applied',properties=props_for(doc,ids)))
    for part in recipe.get('partitions',[]):
        if not part.get('material_present',True):continue
        view,pts=source(part['trace']);features.append(Feature(id=part['id'],name='Příčka '+part['id'],kind='wall',view_id=view.id,points=pts,method='printed_scale' if view.scale_denominator else 'derived',native_host_kind='partition',native_host_id=part['id'],wall_index=0,native_part_ids=[part['id']],model_use='applied',note=part['reference']['observation'],properties=props_for(doc,[part['id']])))
    walls=[f for f in features if f.kind=='wall']
    recipe_hosts={o.get('source_opening_id') or o['id']:(h,o) for h in [*recipe.get('blocks',[]),*recipe.get('partitions',[])] for o in h.get('openings',[])}
    sheet_frames={s['id']:s for s in recipe.get('sheets',[])}
    for e in reg.get('elements',[]):
        v=next(v for v in views if v.id==e['plan_view_id']);pts=e['points'];center=[sum(p[i] for p in pts)/len(pts) for i in (0,1)]
        possible=[]
        for wall in walls:
            if wall.view_id!=v.id:continue
            _,d=project(center,*wall.points[:2]);possible.append((d,wall))
        host=min(possible,key=lambda q:q[0])[1] if possible and min(x[0] for x in possible)*(v.m_per_unit or 1)<.30 else None
        # Saved native ownership takes precedence over the nearest wall. In
        # particular, upper hall windows are drawn on another storey's plan.
        native_owner=recipe_hosts.get(e['id'])
        if native_owner:
            h,o=native_owner
            actual=next((w for w in walls if w.native_host_id==h['id'] and w.wall_index==o['wall']),None)
            if actual and actual.view_id==v.id:host=actual
            elif actual and v.sheet_id:
                oldview=next(x for x in views if x.id==actual.view_id)
                oldframe=sheet_frames.get(oldview.sheet_id);newframe=sheet_frames.get(v.sheet_id)
                keys=('image_size','anchor','length_m','origin','rotation_deg')
                if oldframe and newframe and all(oldframe.get(k)==newframe.get(k) for k in keys):
                    id_='source-host-'+v.id+'-'+actual.id
                    clone=next((w for w in walls if w.id==id_),None)
                    if clone is None:
                        clone=actual.model_copy(deep=True);clone.id=id_;clone.view_id=v.id
                        clone.points=[(x/oldview.image_extent[0]*v.image_extent[0],y/oldview.image_extent[1]*v.image_extent[1]) for x,y in actual.points]
                        clone.note='Tentýž nativní hostitel promítnutý do jiného půdorysu se shodně ověřeným souřadným rámcem. '+actual.note
                        walls.append(clone);features.append(clone)
                    host=clone
        # Windows are represented by their span ALONG their facade, not wall depth.
        if e['kind']=='window' and host:
            a,b=host.points[:2];axis=0 if abs(b[0]-a[0])>abs(b[1]-a[1]) else 1
            lo=min(pts,key=lambda p:p[axis]);hi=max(pts,key=lambda p:p[axis]);pts=[project(lo,a,b)[0],project(hi,a,b)[0]]
        ids={p['id'] for p in (doc.building or {}).get('parts',[])}
        recipe_ids=[o['id'] for host in [*recipe.get('blocks',[]),*recipe.get('partitions',[])] for o in host.get('openings',[]) if (o.get('source_opening_id') or o['id'])==e['id'] and o['id'] in ids]
        dims=e['dimensions'];review=e.get('height_review') or {};native=review.get('model_part_ids',[]) or recipe_ids or ([e['id']] if e['id'] in ids else [])
        only_profiles=any(p['id'] in native and p['kind']=='frame' for p in (doc.building or {}).get('parts',[]))
        use='source_only' if review.get('model_use')=='source_visual' or only_profiles else 'applied' if dims.get('height_m') and native else 'not_applied'
        features.append(Feature(id=e['id'],name=e['id']+(' · okno' if e['kind']=='window' else ' · dveře')+(' · ODHAD výšky' if e.get('status')=='estimated' else ''),kind=e['kind'],view_id=v.id,points=pts,host_id=host.id if host else None,method='estimated' if 'width_m' in e.get('estimated_dimensions',[]) else 'printed_scale' if v.scale_denominator or v.m_per_unit else 'unknown',note=e['explanation'],native_part_ids=native,model_use=use,height=Dimension(value_m=dims.get('height_m'),method=('estimated' if 'height_m' in e.get('estimated_dimensions',[]) else 'printed_scale') if dims.get('height_m') else 'unknown',source_note=e['explanation']),sill=Dimension(value_m=dims.get('sill_m'),method=('estimated' if 'sill_m' in e.get('estimated_dimensions',[]) else 'derived') if dims.get('sill_m') is not None else 'unknown',source_note=e['explanation'] if 'sill_m' in e.get('estimated_dimensions',[]) else ''),properties=props_for(doc,native)))
    for m in reg.get('height_measurements',[]):
        b=m['bbox'];is_profile=m['quantity'] in ('profile_height','opening_height')
        pts=[[b[0],b[1]],[b[2],b[1]],[b[2],b[3]],[b[0],b[3]]] if is_profile and b[2]>b[0] else [[b[0],b[1]],[b[2],b[3]]]
        if math.dist(pts[0],pts[1])<1e-10 and len(pts)==2:continue
        method=m['method'] if m['method'] in METHODS else 'derived'
        edges={i:Dimension(value_m=m['value_m'],method=method,source_note=m['boundary'],expression=m['note']) for i in ([1,3] if len(pts)==4 else [0])}
        features.append(Feature(id='measure-'+m['id'],name=m['label'],kind='profile' if is_profile else 'measurement',view_id=m['view_id'],points=pts,closed=len(pts)==4,method=method,note=m['boundary'],source_path_ids=m['source_path_ids'],edge_dimensions=edges,measurement_quantity=m['quantity']))
    # Recipes without an earlier drawing-links register still expose real openings.
    known={f.id for f in features}
    alternate_hosts={}
    for host in [*recipe.get('blocks',[]),*recipe.get('partitions',[])]:
        for opening in host.get('openings',[]):
            if opening['id'] in known:continue
            wall=next((w for w in walls if w.native_host_id==host['id'] and (w.wall_index or 0)==opening['wall']),None)
            if wall is None:continue
            view=next(v for v in views if v.id==wall.view_id);a,b=wall.points[:2];span=math.dist(a,b);scale=view.m_per_unit
            pts=[[a[i]+(b[i]-a[i])*t/span for i in (0,1)] for t in [opening['offset']/scale,(opening['offset']+opening['width'])/scale]]
            ref=opening['reference']
            # A continuous shell can have an opening documented on an upper storey's calibrated plan.
            candidates=[v for v in by_sheet.values() if (v.asset_id,v.page)==(ref['asset_id'],ref['page'])]
            if len(candidates)==1 and candidates[0].id!=view.id:
                target=candidates[0]
                projected=project_sheet_points([a,b,*pts],view,sheet_frames[view.sheet_id],target,sheet_frames[target.sheet_id])
                if all(0<=x<=target.page_size[0] and 0<=y<=target.page_size[1] for x,y in projected):
                    key=(wall.id,target.id)
                    if key not in alternate_hosts:
                        clone=wall.model_copy(update=dict(id='source-host-'+digest(key)[:24],view_id=target.id,points=projected[:2],
                            method='derived',note='Hostitel promítnutý do kalibrovaného listu otvoru. '+wall.note))
                        alternate_hosts[key]=clone;features.append(clone)
                    wall,view,pts=alternate_hosts[key],target,projected[2:]
            features.append(Feature(id=opening['id'],name=opening['id'],kind=opening['kind'],view_id=view.id,points=pts,host_id=wall.id,method='derived',note=ref['uncertainty'],height=Dimension(value_m=opening['height'],method='derived',source_note=ref['observation']),sill=Dimension(value_m=opening['sill'],method='derived'),native_part_ids=[opening['id']],model_use='source_only' if opening.get('representation')=='frame_envelope' else 'applied',properties=props_for(doc,[opening['id']])))
    roles={}
    counts={}
    for f in features:
        prefix=dict(wall='S',profile='P',measurement='K',other='O',stair='SCH',outline='OB').get(f.kind)
        if prefix:counts[prefix]=counts.get(prefix,0)+1;f.code=prefix+str(counts[prefix]).zfill(2)
        else:f.code=f.id
    for view in views:roles.setdefault((view.asset_id,view.kind),set()).add(view.page)
    return Workspace(geometry_sha256=geometry_hash(doc),source_hashes={e['id']:e.get('sha256','') for e in doc.evidence if not e.get('generated')},views=views,features=features,documents=[DocumentRole(asset_id=a,purpose=k,pages=sorted(p)) for (a,k),p in roles.items()])

def project(p,a,b):
    length=math.dist(a,b)
    if length<1e-9:raise ValueError('Hostitelská stěna má nulovou délku.')
    t=sum((p[i]-a[i])*(b[i]-a[i]) for i in (0,1))/length**2
    q=[a[i]+min(1,max(0,t))*(b[i]-a[i]) for i in (0,1)]
    return q,math.dist(p,q)

def segments(f,view):
    pairs=list(zip(f.points,f.points[1:]+f.points[:1])) if f.closed else list(zip(f.points,f.points[1:]))
    out=[]
    for i,(a,b) in enumerate(pairs):
        geometric=math.dist(a,b)*view.m_per_unit if view.m_per_unit else None
        value=f.edge_dimensions.get(i)
        if value is None:value=Dimension(value_m=geometric,method='manual' if f.origin=='manual' else 'printed_scale' if view.scale_denominator else 'derived' if geometric is not None else 'unknown',expression=f'{math.dist(a,b):.6f} jednotek × {view.m_per_unit or 0:.9f} m/jednotku',source_note=view.calibration_note)
        conflict=bool(f.kind!='measurement' and value.value_m is not None and geometric is not None and abs(value.value_m-geometric)>.005)
        out.append(dict(index=i,a=a,b=b,dimension=value.model_dump(),geometric_length_m=geometric,conflict=conflict))
    return out

def plan_perimeters(ws):
    """Union of traced block outlines in each plan; shared internal lines vanish.

    This is display geometry in original source coordinates, not a new wall,
    building measurement or change of the saved native model.
    """
    from shapely import set_precision
    from shapely.geometry import Polygon,LineString
    from shapely.ops import unary_union
    out={}
    for view in ws.views:
        if view.kind!='plan':continue
        walls=[f for f in ws.features if f.view_id==view.id and f.kind=='wall' and len(f.points)==2 and f.native_host_kind!='partition']
        hosts={}
        for f in walls:
            if f.native_host_kind=='block':hosts.setdefault(f.native_host_id,[]).append(f)
        polygons=[]
        for members in hosts.values():
            members=sorted(members,key=lambda f:f.wall_index if f.wall_index is not None else 999)
            if len(members)<3 or any(math.dist(f.points[-1],members[(i+1)%len(members)].points[0])>.03 for i,f in enumerate(members)):continue
            poly=Polygon([f.points[0] for f in members])
            if poly.is_valid and poly.area>0:polygons.append(set_precision(poly,.01))
        if not polygons:
            polygons=[set_precision(Polygon(f.points),.01) for f in ws.features if f.view_id==view.id and f.kind=='outline' and f.closed and len(f.points)>2 and Polygon(f.points).is_valid]
        if not polygons:out[view.id]=[];continue
        boundary=unary_union(polygons).boundary;items=[]
        for f in walls:
            hit=set_precision(LineString(f.points),.01).intersection(boundary)
            pieces=list(hit.geoms) if hit.geom_type in ('MultiLineString','GeometryCollection') else [hit]
            parts=[[[float(x),float(y)] for x,y in piece.coords] for piece in pieces if piece.geom_type=='LineString' and piece.length>.05]
            if parts:items.append(dict(feature_id=f.id,parts=parts,basis='derived_union_of_source_block_outlines'))
        out[view.id]=items
    return out

def state(doc):
    saved=(doc.reconstruction or {}).get('drawing_workspace');ws=Workspace.model_validate(saved) if saved else seed(doc)
    issues=[]
    if ws.geometry_sha256!=geometry_hash(doc):issues.append('Geometrie modelu se změnila. Obnovte extrakci a znovu zkontrolujte vazby.')
    sources={e['id']:e.get('sha256','') for e in doc.evidence}
    if any(sources.get(a)!=s for a,s in ws.source_hashes.items()):issues.append('Zdrojový podklad chybí nebo se změnil.')
    by_view={v.id:v for v in ws.views};raw=ws.model_dump(mode='json')
    from .building_presets import element_property_map,combine_properties
    defaults=element_property_map(doc) if doc.building_presets else {}
    for f,row in zip(ws.features,raw['features']):
        row['segments']=segments(f,by_view[f.view_id])
        matches=[defaults[i] for i in f.native_part_ids if i in defaults]
        if matches and len(matches)==len(f.native_part_ids) and len({digest(p) for p in matches})==1:
            row['properties']=combine_properties(row['properties'],matches[0])
    return dict(project_id=doc.id,revision=doc.revision,persisted=bool(saved),current=not issues,issues=issues,workspace=raw,plan_perimeters=plan_perimeters(ws),workspace_sha256=digest(ws.model_dump(mode='json')),schema_version=1,model_changed=False,approved=False)

def checked(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí pracovního přepisu.')
    info=state(doc)
    if body.workspace_sha256!=info['workspace_sha256']:raise ValueError('Pracovní přepis se změnil; načtěte nový stav.')
    if not info['current'] and getattr(body,'operation',None)!='initialize':raise ValueError('Přepis nebo podklady jsou zastaralé; nejdříve obnovte extrakci.')
    # Effective catalogue properties shown in GET are not new source evidence.
    saved=(doc.reconstruction or {}).get('drawing_workspace')
    return Workspace.model_validate(saved) if saved else seed(doc)

def change(doc,body):
    ws=checked(doc,body);p=body.payload;op=body.operation
    def feature(id_):
        f=next((f for f in ws.features if f.id==id_),None)
        if f is None:raise ValueError('Vybraný prvek neexistuje v aktuálním přepisu.')
        return f
    if op=='initialize':
        previous=ws;ws=seed(doc)
        new_views={v.id for v in ws.views}
        ws.views += [v for v in previous.views if v.id not in new_views]
        by={f.id:f for f in ws.features}
        for f in previous.features:
            if f.id in by:
                by[f.id].properties=f.properties
                by[f.id].edge_dimensions=f.edge_dimensions
                for field in ('height','sill'):
                    if getattr(f,field).method=='manual':
                        if getattr(f,field).value_m!=getattr(by[f.id],field).value_m:by[f.id].model_use='pending'
                        setattr(by[f.id],field,getattr(f,field))
                if f.origin=='manual':
                    fresh=by[f.id]
                    if len(f.points)!=len(fresh.points) or any(math.dist(a,b)>1e-5 for a,b in zip(f.points,fresh.points)):fresh.model_use='pending'
                    fresh.origin='manual';fresh.name=f.name;fresh.note=f.note;fresh.code=f.code;fresh.points=f.points
            elif f.origin=='manual':ws.features.append(f)
        ws.events=previous.events;ws.step=previous.step
        assigned={(r.asset_id,r.purpose):r for r in ws.documents}
        assigned.update({(r.asset_id,r.purpose):r for r in previous.documents})
        ws.documents=list(assigned.values())
        ws.links=[l.model_copy(update={'status':'unresolved'}) for l in previous.links if l.plan_wall_id in {f.id for f in ws.features}]
    elif op=='set_step':
        if not 1<=int(p['step'])<=4:raise ValueError('Přepis má čtyři kroky. Předvolby jsou po kontrole modelu v části PENB.')
        ws.step=int(p['step'])
    elif op=='set_documents':
        ws.documents=[DocumentRole.model_validate(x) for x in p['documents']]
        evidence={e['id']:e for e in doc.evidence}
        for item in ws.documents:
            if item.asset_id not in evidence or any(n>evidence[item.asset_id].get('pages',1) for n in item.pages):raise ValueError('Přiřazený list dokumentu neexistuje.')
            if item.purpose in ('plan','section'):
                for page in item.pages:
                    if not any(v.asset_id==item.asset_id and v.page==page and v.kind==item.purpose for v in ws.views):ws.views.append(pdf_view(doc,item.asset_id,page,item.purpose))
    elif op=='upsert_view':
        v=View.model_validate(p['view']);ws.views=[x for x in ws.views if x.id!=v.id]+[v]
    elif op in ('upsert_feature','upsert_features_batch'):
        batch=[Feature.model_validate(x) for x in (p['features'] if op=='upsert_features_batch' else [p['feature']])]
        if not 1<=len(batch)<=5000 or len({f.id for f in batch})!=len(batch):raise ValueError('Dávka musí mít 1–5000 různých prvků.')
        for f in batch:
            old=next((x for x in ws.features if x.id==f.id),None)
            if old and old.origin=='manual' and f.origin!='manual':raise ValueError('AI nesmí přepsat ručně doplněný prvek.')
            if old and old.properties.material and not f.properties.material:f.properties=old.properties
            if old and old.properties.basis=='manual' and old.properties!=f.properties:raise ValueError('AI nesmí přepsat ručně doplněné vlastnosti.')
            if old and old.code and not f.code:f.code=old.code
            if old and old.native_part_ids and (old.points!=f.points or old.host_id!=f.host_id or old.height.value_m!=f.height.value_m or old.sill.value_m!=f.sill.value_m):f.model_use='pending'
            ws.features=[x for x in ws.features if x.id!=f.id]+[f]
    elif op=='add_opening':
        if p['kind'] not in ('window','door'):raise ValueError('Vyberte okno nebo dveře.')
        wall=feature(p['host_id'])
        if wall.kind!='wall':raise ValueError('Otvor vyžaduje stěnu.')
        view=next(v for v in ws.views if v.id==wall.view_id)
        if not view.m_per_unit:raise ValueError('Nejdříve doložte měřítko půdorysu.')
        pts=[]
        for point_ in p['points']:
            point_,distance=project(point_,*wall.points[:2])
            if distance*view.m_per_unit>.40:raise ValueError('Otvor neleží na zvolené stěně.')
            pts.append(point_)
        if len(pts)!=2 or math.dist(*pts)*view.m_per_unit<.05:raise ValueError('Vyberte dva různé konce otvoru na stěně.')
        a,b=wall.points[:2];length=math.dist(a,b);axis=[(b[i]-a[i])/length for i in (0,1)]
        interval=sorted(sum((point_[i]-a[i])*axis[i] for i in (0,1)) for point_ in pts)
        for other in ws.features:
            if other.kind in ('window','door') and other.host_id==wall.id:
                existing=sorted(sum((point_[i]-a[i])*axis[i] for i in (0,1)) for point_ in other.points)
                if (min(interval[1],existing[-1])-max(interval[0],existing[0]))*view.m_per_unit>.01:raise ValueError('Nový otvor se překrývá s '+other.id+'. Upravte existující prvek.')
        id_=p.get('id') or ('W' if p['kind']=='window' else 'D')+'-M-'+uuid4().hex[:8]
        if any(f.id==id_ for f in ws.features):raise ValueError('ID otvoru již existuje.')
        ws.features.append(Feature(id=id_,name=p.get('name') or id_,kind=p['kind'],view_id=wall.view_id,points=pts,host_id=wall.id,method='manual',origin='manual',note='Ručně doplněno nástrojem nad původním podkladem.',model_use='pending',height=Dimension(value_m=p.get('height_m'),method='manual' if p.get('height_m') else 'unknown',source_note='Ruční zadání výšky.'),sill=Dimension(value_m=p.get('sill_m'),method='manual' if p.get('sill_m') is not None else 'unknown',source_note='Ruční zadání parapetu.')))
    elif op=='set_geometry':
        f=feature(p['feature_id'])
        for field in ('height','sill'):
            if field in p:
                value=Dimension.model_validate(p[field])
                if value!=getattr(f,field) and f.model_use=='applied':f.model_use='pending'
                setattr(f,field,value)
    elif op=='set_dimension':
        f=feature(p['feature_id']);f.edge_dimensions[int(p['edge_index'])]=Dimension.model_validate(p['dimension'])
        if f.model_use=='applied':f.model_use='pending'
    elif op=='set_link':
        link=WallLink.model_validate(p['link']);ws.links=[x for x in ws.links if x.id!=link.id]+[link]
    elif op=='set_properties':feature(p['feature_id']).properties=Properties.model_validate(p['properties'])
    elif op=='set_properties_batch':
        entries=p['entries']
        if not 1<=len(entries)<=5000 or len({e['feature_id'] for e in entries})!=len(entries):raise ValueError('Hromadné přiřazení vyžaduje 1–5000 různých prvků.')
        for entry in entries:
            f=feature(entry['feature_id']);properties=Properties.model_validate(entry['properties'])
            if f.properties.basis=='manual' and f.properties!=properties:raise ValueError('Hromadný AI přenos nesmí přepsat ručně zadané vlastnosti.')
            f.properties=properties
    elif op=='remove_feature':
        f=feature(p['feature_id'])
        if f.origin!='manual' or f.model_use=='applied':raise ValueError('Lze odstranit jen ruční prvek, který ještě nebyl přenesen do3D.')
        ws.features=[x for x in ws.features if x.id!=f.id]
    ws.events.append(dict(id=str(uuid4()),created=store.now(),operation=op,payload=p,source_revision=doc.revision))
    evidence={e['id']:e for e in doc.evidence if not e.get('generated')}
    for view in ws.views:
        if view.asset_id not in evidence or view.page>evidence[view.asset_id].get('pages',1):raise ValueError('Pohled odkazuje na neexistující podklad či stranu.')
    for f in ws.features:
        for ref in f.properties.source_refs:
            if ref.asset_id not in evidence or ref.page>(evidence[ref.asset_id].get('pages') or 1):raise ValueError('Vlastnosti prvku odkazují na neexistující podklad či stranu.')
    ws.source_hashes={id_:e.get('sha256','') for id_,e in evidence.items()}
    ws=Workspace.model_validate(ws.model_dump());out=doc.model_copy(deep=True);out.reconstruction=dict(out.reconstruction or {},drawing_workspace=ws.model_dump(mode='json'))
    return out

def opening_recipe(doc,body):
    ws=checked(doc,body);f=next((f for f in ws.features if f.id==body.feature_id),None)
    if f is None:raise ValueError('Vybraný otvor neexistuje v aktuálním přepisu.')
    if f.kind not in ('window','door'):raise ValueError('Zdrojový profil není celý stavební otvor.')
    if f.height.value_m is None or f.sill.value_m is None:raise ValueError('Pro celý otvor doplňte výšku a parapet; fragment ani technická výška je nenahrazují.')
    if f.height.value_m<=0 or f.sill.value_m<0:raise ValueError('Výška musí být kladná a parapet nezáporný.')
    if not f.host_id:raise ValueError('Nejdříve přiřaďte hostitelskou stěnu.')
    wall=next(x for x in ws.features if x.id==f.host_id);view=next(v for v in ws.views if v.id==f.view_id)
    if any(s['conflict'] for s in segments(f,view)):raise ValueError('Převzatá kóta odporuje zakreslené geometrii. Nejdříve vyřešte rozpor.')
    if not wall.native_host_id or not view.sheet_id:raise ValueError('Hostitel zatím není propojený s nativním3D receptem.')
    recipe=db.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets={s.id:s for s in recipe.sheets}
    trace=db.Trace(sheet_id=view.sheet_id,points=[(x/view.image_extent[0],y/view.image_extent[1]) for x,y in f.points])
    pts=db.points(trace,sheets);wt=db.Trace(sheet_id=view.sheet_id,points=[(x/view.image_extent[0],y/view.image_extent[1]) for x,y in wall.points[:2]])
    a,b=db.points(wt,sheets);direction=[(b[i]-a[i])/math.dist(a,b) for i in (0,1)]
    stations=[sum((p[i]-a[i])*direction[i] for i in (0,1)) for p in pts]
    width=max(stations)-min(stations)
    if width<=.05:raise ValueError('Otvor má nulovou nebo příliš malou šířku.')
    host=next(h for h in (recipe.blocks if wall.native_host_kind=='block' else recipe.partitions) if h.id==wall.native_host_id)
    if isinstance(host,db.Partition):
        block=next(b for b in recipe.blocks if b.id==host.block_id)
        if host.bottom_m or db.partition_height(host,block)!=block.height:
            raise ValueError('Vybraná čára je jen svislá část konstrukce. Pro celý otvor vyberte celopodlažního hostitele; parapet v tomto průvodci se zadává nad podlahou bloku.')
    ref=db.Reference(asset_id=view.asset_id,page=view.page,basis='assumed' if f.height.method=='manual' else 'traced',observation='Pracovní celý otvor '+f.id+'; poloha z podkladu, výška/parapet: '+f.height.source_note+' / '+f.sill.source_note,uncertainty='Ručně zadané hodnoty nejsou certifikovaným zaměřením. Původ každého rozměru zůstává v pracovním přepisu.')
    old=next((o for o in host.openings if o.id==f.id),None)
    source_id=(old.source_opening_id or old.id) if old else f.id
    new=db.Aperture(id=f.id,kind=f.kind,wall=wall.wall_index or 0,offset=min(stations),width=width,height=f.height.value_m,sill=f.sill.value_m,reference=ref,source_opening_id=source_id,shape=old.shape if old else 'rectangular',display_anchor=old.display_anchor if old else 'centered')
    if old:
        if new.model_dump()==old.model_dump():raise ValueError('Otvor se nezměnil.')
        host.openings=[o for o in host.openings if o.id!=f.id]
    host.openings.append(new)
    if source_id in recipe.opening_inventory:
        recipe.opening_inventory[source_id]=sum(db.aperture_profile(o).area for h in [*recipe.blocks,*recipe.partitions] for o in h.openings if (o.source_opening_id or o.id)==source_id)
    # Do not change the inventory object on an aperture-only repair. The native
    # compiler validates a new source ID directly; prior inventory is retained.
    return recipe,ws,f

def preview_opening(doc,body):
    recipe,ws,f=opening_recipe(doc,body);result=openings.preview(doc,openings.Request(revision=doc.revision,recipe=recipe))
    result['feature_id']=f.id;result['workspace_sha256']=digest(ws.model_dump(mode='json'));return result

def apply_opening(doc,body):
    if not body.preview_sha256:raise ValueError('Nejdříve zkontrolujte náhled celého otvoru.')
    recipe,ws,f=opening_recipe(doc,body)
    out=openings.apply(doc,openings.Apply(revision=doc.revision,recipe=recipe,preview_sha256=body.preview_sha256))
    f.native_part_ids=[f.id];f.model_use='applied';ws.geometry_sha256=geometry_hash(out)
    ws.events.append(dict(id=str(uuid4()),created=store.now(),operation='apply_opening',feature_id=f.id,preview_sha256=body.preview_sha256,source_revision=doc.revision))
    out.reconstruction=dict(out.reconstruction or {},drawing_workspace=ws.model_dump(mode='json'));return out

def property_for_part(doc,part_id):
    raw=(doc.reconstruction or {}).get('drawing_workspace') or {}
    candidates=[f for f in raw.get('features',[]) if part_id in f.get('native_part_ids',[]) and Properties.model_validate(f.get('properties') or {})!=Properties()]
    from .building_presets import element_property_map,combine_properties
    default=element_property_map(doc).get(part_id) if doc.building_presets else None
    if not candidates:return dict(default,thermal_input_applied=False) if default else None
    materials={digest(f['properties']) for f in candidates}
    if len(materials)>1:return dict(conflict=True,feature_ids=[f['id'] for f in candidates])
    return dict(feature_id=candidates[0]['id'],**combine_properties(candidates[0]['properties'],default),thermal_input_applied=False)
