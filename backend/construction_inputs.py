"""Source-backed heterogeneous constructions on actual saved physical parts.

Stored layers remain verbatim. The operational adapter uses an explicitly
DERIVED single-layer equivalent preserving declared U and total areal heat
capacity. It is NOT a normative layer-resolved reconstruction.
"""
import copy,hashlib,json,threading
from collections import OrderedDict
from typing import Literal
from pydantic import Field,model_validator
from shapely.geometry import MultiPoint,LineString
from .models import Model
from .source_data import Source

class Layer(Model):
    name:str
    thickness_m:float=Field(gt=0,le=5)
    lambda_w_mk:float|None=Field(default=None,gt=0,le=1000)
    c_j_kgk:float|None=Field(default=None,gt=0,le=10000)
    rho_kg_m3:float|None=Field(default=None,gt=0,le=30000)
    mu:float|None=Field(default=None,gt=0)

DOOR_REFERENCE=dict(id='energyplus-exterior-door-nominal',energyplus_version='26.1',
    inside_film_resistance_m2k=.1197548,outside_film_resistance_m2k=.0299387,
    source_url='https://raw.githubusercontent.com/NatLabRockies/EnergyPlus/v26.1.0/src/EnergyPlus/DataHeatBalance.cc',
    source_function='ComputeNominalUwithConvCoeffs',
    meaning='Explicit operational reference matching the native Exterior Door nominal U report. Not measured films, not a verified ISO/Czech source-rating convention. Hourly surface coefficients remain native/dynamic.')

class ThicknessResolution(Model):
    method:Literal['retain-source-difference-use-layer-sum']
    basis:Literal['operational_assumption']='operational_assumption'
    note:str=Field(min_length=30,max_length=3000)

class Construction(Model):
    name:str
    kind:Literal['wall','roof','floor','window','door']
    state:Literal['existing','proposed']='existing'
    u_basis:Literal['documented','estimated']='documented'
    u_w_m2k:float|None=Field(default=None,gt=0,le=20)
    layers:list[Layer]|None=None
    nominal_thickness_m:float|None=Field(default=None,gt=0)
    source_refs:list[Source]=Field(min_length=1,max_length=20)
    note:str=Field(min_length=10,max_length=4000)
    u_conversion:Literal['legacy-fixed-films','energyplus-exterior-door-nominal']='legacy-fixed-films'
    thickness_resolution:ThicknessResolution|None=None

    @model_validator(mode='after')
    def conversion_kind(self):
        if self.u_conversion=='energyplus-exterior-door-nominal' and self.kind!='door':raise ValueError('Nominální převod vnějších dveří je určen pouze pro neprůsvitné Door.')
        if self.thickness_resolution and (not self.nominal_thickness_m or not self.layers or not self.u_w_m2k or any(x.c_j_kgk is None or x.rho_kg_m3 is None for x in self.layers)):
            raise ValueError('Rozlišení nominálního označení vyžaduje zachované označení, podrobné vrstvy s kapacitou a samostatně doložené U.')
        return self


class Assignment(Model):
    construction_id:str
    basis:Literal['documented','inferred']
    note:str=Field(min_length=10,max_length=3000)

class Request(Model):
    revision:int
    types:dict[str,Construction]
    assignments:dict[str,Assignment]
    surface_assignments:dict[str,Assignment]=Field(default_factory=dict)

class Apply(Request):
    preview_sha256:str

class Stored(Model):
    version:Literal[1]=1
    types:dict[str,Construction]
    assignments:dict[str,Assignment]
    surface_assignments:dict[str,Assignment]=Field(default_factory=dict)
    source_hashes:dict[str,str]
    geometry_signature:str

def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def geometry_signature(doc):
    return digest(dict(parts=(doc.building or {}).get('parts',[]),rooms=[r.model_dump(mode='json') for r in doc.rooms],
        zones=[r.model_dump(mode='json') for r in (doc.thermal_zones or [])],base=(doc.zoning or {}).get('base_zones'),merges=(doc.zoning or {}).get('merge_groups')))

def available_surfaces(doc):
    from .geometry import horizontal_faces,segments
    from .thermal_boundaries import classifier
    from .roof_geometry import wall_vertices
    classify=classifier(doc);out=[]
    for f in horizontal_faces(doc):
        out.append(dict(id=f['id'],kind='floor' if f['kind']=='Floor' else 'roof',boundary=f['boundary'],room=f['room'],source_cell=f.get('source_cell'),vertices=f['vertices']))
    for f in segments(doc):
        for p in classify(f,wall_vertices(doc,f)):
            out.append(dict(id=p['id'],kind='wall',boundary=p['boundary'],room=f['room'],source_cell=f.get('source_cell'),vertices=p.get('vertices',wall_vertices(doc,f))))
    return out

def surface_inventory(doc):
    """Keep source/catalog editing available while analytical geometry is blocked."""
    try:
        return dict(surfaces=available_surfaces(doc),available=True,issue=None)
    except ValueError as exc:
        return dict(surfaces=[],available=False,issue=str(exc))

def equivalent(c):
    layers=c['layers'] or []
    mass_known=bool(layers and all(v['c_j_kgk'] is not None and v['rho_kg_m3'] is not None for v in layers))
    thickness=sum(v['thickness_m'] for v in layers) if layers else None
    mass=sum(v['thickness_m']*v['rho_kg_m3'] for v in layers) if mass_known else None
    capacity=sum(v['thickness_m']*v['rho_kg_m3']*v['c_j_kgk'] for v in layers) if mass_known else None
    return dict(thickness_m=thickness,mass_kg_m2=mass,capacity_j_m2k=capacity,
        nominal_thickness_conflict=bool(thickness and c['nominal_thickness_m'] and abs(thickness-c['nominal_thickness_m'])>.005),
        thickness_resolution=c.get('thickness_resolution'),nominal_label_not_used_as_layer_total=bool(c.get('thickness_resolution')),
        representation='equivalent_declared_u_and_total_areal_capacity',layer_order_resolved_in_operational_solver=False,
        thermal_mass_basis='source_layers_total' if mass_known else 'unresolved_operational_setting_assumption')

def conversion(c,u=None):
    u=c['u_w_m2k'] if u is None else u
    method=c.get('u_conversion','legacy-fixed-films')
    if method not in ('legacy-fixed-films',DOOR_REFERENCE['id']) or (method==DOOR_REFERENCE['id'] and c['kind']!='door'):raise ValueError('Neplatná reference převodu neprůsvitných dveří.')
    film=(DOOR_REFERENCE['inside_film_resistance_m2k']+DOOR_REFERENCE['outside_film_resistance_m2k']) if method==DOOR_REFERENCE['id'] else dict(wall=.17,roof=.14,floor=.21,door=.17,window=0)[c['kind']]
    resistance=1/u-film if u else None
    massless=method==DOOR_REFERENCE['id'] and equivalent(c)['capacity_j_m2k'] is None
    supported=bool(u and resistance>0 and (not massless or resistance>=.001))
    return dict(method=method,declared_u_w_m2k=u,reference_film_resistance_m2k=film,
        layer_resistance_m2k=resistance,supported=supported,
        roundtrip_reference_u_w_m2k=1/(resistance+film) if supported else None,
        native_reference=DOOR_REFERENCE if method==DOOR_REFERENCE['id'] else None,
        heat_capacity_basis='unknown_massless_operational_equivalent' if massless else equivalent(c)['thermal_mass_basis'],
        source_rating_convention_verified=False if method==DOOR_REFERENCE['id'] else None,
        reference_u_is_not_constant_hourly_flux=True)


def opaque_material(c,settings,u=None):
    """One emitter shared by the production model and native component check."""
    conv=conversion(c,u);eq=equivalent(c);resistance=conv['layer_resistance_m2k']
    if not conv['supported']:raise ValueError('Doložené U nelze převést zvolenou referencí s kladným podporovaným odporem; hodnota se nesmí omezit.')
    optical=dict(roughness='MediumRough',thermal_absorptance=.9,solar_absorptance=.6,visible_absorptance=.6)
    if conv['heat_capacity_basis']=='unknown_massless_operational_equivalent':return 'Material:NoMass',dict(**optical,thermal_resistance=resistance)
    if eq['capacity_j_m2k'] is not None:
        d=eq['thickness_m'];mass=eq['mass_kg_m2'];density=mass/d;cp=eq['capacity_j_m2k']/mass
    else:
        fallback='wall' if c['kind']=='door' else c['kind'];d=eq['thickness_m'] or getattr(settings,fallback+'_thickness_m');density=settings.wall_density;cp=settings.wall_specific_heat
    return 'Material',dict(**optical,thickness=d,conductivity=d/resistance,density=density,specific_heat=cp)


def door_reference_issues(doc,key):
    from .geometry import segments
    from .thermal_boundaries import classifier
    from .roof_geometry import wall_vertices
    classify=classifier(doc);used=consumption(doc)['openings'];issues=[]
    for f in segments(doc):
        for part in classify(f,wall_vertices(doc,f)):
            for o in part['openings']:
                if used.get(o.id)==key and (o.kind!='door' or part['boundary']!='Outdoors'):
                    issues.append(dict(code='construction_door_reference_boundary',element_id=o.id,message=key+': zvolená nominální reference platí pouze pro skutečné vnější neprůsvitné Door.'))
    return issues


def resolver(doc):
    raw=doc.construction_inputs or {};assignments=raw.get('assignments',{});parts={p['id']:p for p in (doc.building or {}).get('parts',[])}
    base={r['id']:r for r in (doc.zoning or {}).get('base_zones',[])}
    base.update({r.id:r.model_dump(mode='json') for r in (doc.thermal_zones or doc.rooms) if r.id not in base})
    facade=[(pid,MultiPoint([v[:2] for v in p['vertices']]).convex_hull,p.get('room_ids',[])) for pid,p in parts.items() if p['kind']=='facade' and pid in assignments]
    def source_block(f):
        cell=base.get(f.get('source_cell',f['room']),{});return cell.get('source_room_id') or cell.get('id')
    def face(f,kind,boundary):
        if boundary not in ('Outdoors','Ground') or kind not in ('wall','roof','floor'):return None
        block=source_block(f)
        if kind in ('roof','floor'):
            pid=str(block)+'-'+kind
            return assignments[pid]['construction_id'] if pid in assignments else None
        if 'a' not in f:return None
        line=LineString([f['a'],f['b']]);found=set()
        for pid,polygon,blocks in facade:
            if block in blocks and line.difference(polygon.buffer(.002)).length<.002:found.add(assignments[pid]['construction_id'])
        if len(found)>1:raise ValueError('Nejednoznačné materiálové přiřazení jedné stěny; rozdělte plochu podle podkladu.')
        return next(iter(found),None)
    opening_map={a['opening_id']:a['source_opening_id'] for a in (doc.zoning or {}).get('opening_assignments',[])}
    def opening(id,source_id=None):
        original=source_id or id
        src=opening_map.get(original,original)
        return assignments[src]['construction_id'] if src in assignments else None
    return face,opening

_cache=OrderedDict()
_lock=threading.RLock()
def consumption(doc):
    if not doc.construction_inputs:return dict(surfaces={},openings={},used_types=[])
    key=digest(dict(geometry=geometry_signature(doc),inputs=doc.construction_inputs))
    with _lock:
        if key not in _cache:
            try:
                _cache[key]=_consumption(doc)
            except ValueError as exc:
                # Physical assignments may be retained before zoning, but none
                # of them can be claimed as consumed by an unavailable model.
                _cache[key]=dict(surfaces={},openings={},used_types=[],available=False,issue=str(exc))
            if len(_cache)>4:_cache.popitem(last=False)
        return copy.deepcopy(_cache[key])

def _consumption(doc):
    """Resolve REAL analytical faces before any approval/solver launch."""
    if not doc.construction_inputs:return dict(surfaces={},openings={},used_types=[])
    from .geometry import horizontal_faces,segments
    from .thermal_boundaries import classifier
    faces,opening=resolver(doc);out={};ops={};classify=classifier(doc)
    for f in horizontal_faces(doc):
        key=faces(f,'floor' if f['kind']=='Floor' else 'roof',f['boundary'])
        if key:out[f['id']]=key
    for f in segments(doc):
        from .roof_geometry import wall_vertices
        for part in classify(f,wall_vertices(doc,f)):
            key=faces(f,'wall',part['boundary'])
            if key:out[part['id']]=key
        for o in f['openings']:
            key=opening(o.id,f.get('opening_sources',{}).get(o.id))
            if key:ops[o.id]=key
    from .roof_openings import compile as compile_rooflights
    for o in compile_rooflights(doc)['openings']:
        key=opening(o['id'],o['source_opening_id'])
        if key:ops[o['id']]=key
    out.update({id:a['construction_id'] for id,a in doc.construction_inputs.get('surface_assignments',{}).items()})
    return dict(surfaces=out,openings=ops,used_types=sorted(set(out.values())|set(ops.values())))

def assess(doc):
    if not doc.construction_inputs:return dict(applicable=False,issues=[],consumption=dict(surfaces={},openings={},used_types=[]))
    raw=doc.construction_inputs;aa={e['id']:e['sha256'] for e in doc.evidence};issues=[]
    if raw['geometry_signature']!=geometry_signature(doc):issues.append(dict(code='construction_assignment_stale',element_id=None,message='Změnila se geometrie přiřazených konstrukcí; obnovte jejich náhled a přiřazení.'))
    if any(aa.get(k)!=v for k,v in raw['source_hashes'].items()):issues.append(dict(code='construction_source_stale',element_id=None,message='Změnil se zdroj skladeb.'))
    if raw.get('surface_assignments'):
        inventory=surface_inventory(doc)
        if inventory['available']:
            actual={f['id'] for f in inventory['surfaces']}
            for id in set(raw['surface_assignments'])-actual:issues.append(dict(code='construction_surface_assignment_missing',element_id=id,message='Přiřazená analytická plocha již neexistuje; před výpočtem obnovte konkrétní přiřazení, nelze ji mlčky vynechat.'))
    used=consumption(doc)
    if used.get('available') is False:
        issues.append(dict(code='construction_analytical_geometry_unavailable',element_id=None,message='Zdrojové konstrukce jsou uložené na fyzických dílech, ale analytický přenos není připraven: '+used['issue']))
    from .source_data import model_state
    for key,c in raw['types'].items():
        if key not in used['used_types']:continue
        if c['state']!=model_state(doc):issues.append(dict(code='construction_model_state_mismatch',element_id=None,message=key+': stav skladby neodpovídá explicitnímu modelovanému stavu.'))
        if c['u_w_m2k'] is None:issues.append(dict(code='construction_u_missing',element_id=None,message='Chybí doložené U přiřazené konstrukce '+key))
        if c['kind']!='window' and c['u_w_m2k'] and not conversion(c)['supported']:
            issues.append(dict(code='construction_operational_equivalent_unsupported',element_id=None,message=key+': doložené U nelze vyjádřit zvoleným operativním ekvivalentem. Vyberte doloženou/podporovanou referenci; hodnotu nelze omezit.'))
        if c['kind'] in ('wall','roof','floor') and getattr(doc.settings,c['kind']+'_insulation_mm'):
            issues.append(dict(code='construction_double_insulation',element_id=None,message=key+': U popisuje celou skladbu; globální přidaná izolace by ji započetla dvakrát.'))
        if c.get('u_conversion')==DOOR_REFERENCE['id']:issues.extend(door_reference_issues(doc,key))
        eq=equivalent(c)
        if eq['nominal_thickness_conflict'] and not c.get('thickness_resolution'):issues.append(dict(code='construction_thickness_conflict',element_id=None,message=f'{c["name"]}: označení tloušťky {c["nominal_thickness_m"]} m odporuje součtu vrstev {eq["thickness_m"]:.4f} m; geometrie se nesmí automaticky měnit.'))
    return dict(applicable=True,issues=issues,consumption=used,equivalents={k:equivalent(c) for k,c in raw['types'].items()},
        operational_conversions={k:conversion(c) for k,c in raw['types'].items() if c['kind']!='window'},
        inferred_assignments=[pid for pid,a in raw['assignments'].items() if a['basis']=='inferred'],
        retained_thickness_discrepancies=[dict(construction_id=k,nominal_thickness_m=c['nominal_thickness_m'],**equivalent(c)) for k,c in raw['types'].items() if equivalent(c)['nominal_thickness_conflict']],
        catalog_types_not_consumed=sorted(set(raw['types'])-set(used['used_types'])))

def preview(doc,request):
    from .source_data import inventory,model_state
    pp={(p['asset_id'],p['page']):p for p in inventory(doc)};hashes={}
    parts={p['id']:p for p in (doc.building or {}).get('parts',[])}
    for id,c in request.types.items():
        if not id.replace('-','').replace('_','').isalnum():raise ValueError('Neplatné ID konstrukce.')
        for r in c.source_refs:
            if (r.asset_id,r.page) not in pp:raise ValueError('Zdroj skladby neexistuje.')
            p=pp[r.asset_id,r.page]
            if p['visual_required'] and r.method!='visual':raise ValueError('Skladba v obrázku vyžaduje vizuální kontrolu.')
            hashes[r.asset_id]=p['sha256']
    for pid,a in request.assignments.items():
        if pid not in parts or a.construction_id not in request.types:raise ValueError('Přiřazení neexistující konstrukce nebo fyzického dílu.')
        c=request.types[a.construction_id]
        if c.state!=model_state(doc):raise ValueError('Stav skladby neodpovídá modelovanému stavu; návrhová skladba nesmí přepsat stávající stav ani obráceně.')
        allowed=dict(wall='facade',roof='roof',floor='slab',window='window',door='door')
        if parts[pid]['kind']!=allowed[c.kind]:raise ValueError('Druh konstrukce neodpovídá fyzickému dílu.')
    if request.surface_assignments:
        real={f['id']:(f['kind'],f['boundary']) for f in available_surfaces(doc)}
        for id,a in request.surface_assignments.items():
            if id not in real or a.construction_id not in request.types:raise ValueError('Neexistující analytická plocha nebo skladba.')
            c=request.types[a.construction_id];kind,boundary=real[id]
            if c.state!=model_state(doc) or c.kind!=kind or boundary not in ('Outdoors','Ground'):raise ValueError('Analytické přiřazení vyžaduje skladbu stejného modelovaného stavu a odpovídajícího druhu na skutečné venkovní/zemní ploše.')
    candidate=doc.model_copy(deep=True)
    candidate.construction_inputs=dict(version=1,types={k:c.model_dump(mode='json') for k,c in request.types.items()},
        assignments={k:a.model_dump(mode='json') for k,a in request.assignments.items()},surface_assignments={k:a.model_dump(mode='json') for k,a in request.surface_assignments.items()},source_hashes=hashes,geometry_signature=geometry_signature(doc))
    report=assess(candidate)
    result=dict(project_id=doc.id,revision=doc.revision,construction_inputs=candidate.construction_inputs,report=report,
        document_sha256=digest(doc.model_dump(mode='json')),geometry_unchanged=True,approved=False)
    result['preview_sha256']=digest(result);return result

def apply(doc,request):
    p=preview(doc,request)
    if p['preview_sha256']!=request.preview_sha256:raise ValueError('Náhled konstrukcí se změnil.')
    draft=doc.model_copy(deep=True);draft.construction_inputs=p['construction_inputs'];return draft

def apply_operational_model(doc,model,variant=None):
    """Use per-face values; retain source layers and disclose the equivalent."""
    raw=doc.construction_inputs
    if not raw:return
    used=consumption(doc);report=assess(doc)
    if report['issues']:raise ValueError('Neuzavřené vlastnosti konstrukcí: '+str(report['issues']))
    for key in used['used_types']:
        c=raw['types'][key];name='source-'+key;u=c['u_w_m2k'];eq=equivalent(c)
        if variant and c['kind'] in ('window','door') and getattr(variant,c['kind']+'_u') is not None:u=getattr(variant,c['kind']+'_u')
        if c['kind']=='window':
            # The optical input remains explicitly unresolved/default if absent;
            # assigning a known U never asserts a measured solar factor.
            model['WindowMaterial:SimpleGlazingSystem'][name]=dict(u_factor=u,solar_heat_gain_coefficient=variant.shgc if variant and variant.shgc is not None else doc.settings.shgc)
        else:
            group,material=opaque_material(c,doc.settings,u)
            model.setdefault(group,{})[name]=material
        model['Construction'][name]=dict(outside_layer=name)
        if variant and c['kind'] in ('wall','roof','floor'):
            mm=getattr(variant,c['kind']+'_insulation_mm')
            if mm:
                ins=name+'-measure';model['Material'][ins]=dict(roughness='MediumRough',thickness=mm/1000,conductivity=variant.insulation_lambda,density=30,specific_heat=1400,thermal_absorptance=.9,solar_absorptance=.6,visible_absorptance=.6)
                model['Construction'][name]=dict(outside_layer=ins,layer_2=name)
    for id,key in used['surfaces'].items():
        if id not in model['BuildingSurface:Detailed']:raise ValueError('Přiřazená analytická plocha chybí v exportu: '+id)
        model['BuildingSurface:Detailed'][id]['construction_name']='source-'+key
    for id,key in used['openings'].items():
        if id not in model['FenestrationSurface:Detailed']:raise ValueError('Přiřazená výplň chybí v exportu: '+id)
        model['FenestrationSurface:Detailed'][id]['construction_name']='source-'+key
