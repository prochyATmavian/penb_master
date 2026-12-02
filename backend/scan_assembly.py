"""Lossless GLB assemblies with explicit rigid registrations and uncertainty.

Source-local coordinates are never assumed to share an origin or a datum.
Exterior packing is a candidate search, never proof of correspondence.
"""
import copy,hashlib,json,math,struct
import itertools
from pathlib import Path
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
from shapely import affinity
from scipy.optimize import minimize,differential_evolution
from pydantic import Field
from typing import Literal
from .models import Model
from . import store,glb_structure

VERSION='scan-assembly-1'


class OpeningReference(Model):
    asset_id:str|None=None
    part_name:str|None=None
    building_part_id:str|None=None


class OpeningMatch(Model):
    source_name:str
    target:OpeningReference
    note:str=Field(min_length=10,max_length=1000)


class Placement(Model):
    asset_id:str
    rotation_deg:float=Field(default=0,ge=-360,le=360)
    translation:tuple[float,float,float]=(0,0,0)
    basis:Literal['unregistered','estimated','control-points']='unregistered'
    note:str=Field(default='',max_length=2000)
    source_points:list[tuple[float,float,float]]=Field(default_factory=list,max_length=30)
    target_points:list[tuple[float,float,float]]=Field(default_factory=list,max_length=30)
    max_rmse_m:float=Field(default=.1,ge=.001,le=1)
    opening_matches:list[OpeningMatch]=Field(default_factory=list,max_length=20)
    opening_max_center_error_m:float=Field(default=.35,ge=.01,le=1)
    opening_max_axis_error_deg:float=Field(default=30,ge=1,le=45)
    opening_max_size_difference_m:float=Field(default=.4,ge=.01,le=1)


class Request(Model):
    revision:int
    placements:list[Placement]=Field(min_length=2,max_length=20)
    preview_sha256:str|None=None


class LayoutRequest(Model):
    revision:int
    anchor:Placement
    moving_asset_ids:list[str]=Field(min_length=1,max_length=2)
    floor_elevation_m:float
    note:str=Field(min_length=10,max_length=2000)


class OpeningFitRequest(Model):
    revision:int
    asset_id:str
    matches:list[OpeningMatch]=Field(min_length=1,max_length=20)
    floor_elevation_m:float
    context_placements:list[Placement]=Field(default_factory=list,max_length=20)
    max_center_error_m:float=Field(default=.35,ge=.01,le=1)
    max_axis_error_deg:float=Field(default=30,ge=1,le=45)
    max_size_difference_m:float=Field(default=.4,ge=.01,le=1)
    note:str=Field(min_length=10,max_length=1500)


def stamp(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def source(doc,asset_id):
    e=next((e for e in doc.evidence if e['id']==asset_id),None)
    if not e or e.get('generated') or not e['filename'].lower().endswith('.glb'):raise ValueError('Vyberte původní GLB scan tohoto projektu.')
    p=store.DATA/'evidence'/doc.id/asset_id/e['filename']
    if hashlib.sha256(p.read_bytes()).hexdigest()!=e['sha256']:raise ValueError('Zdrojový scan neodpovídá uloženému otisku.')
    return e,p


def inspect(doc,asset_id):
    e,p=source(doc,asset_id);_,parts=glb_structure.geometry(p)
    valid=[a for a in parts if not a['invalid_vertices']]
    if len(valid)!=len(parts) or not valid:raise ValueError('Scan obsahuje neplatné souřadnice nebo nemá geometrii.')
    vertices=np.concatenate([a['vertices'] for a in valid]);polys=[];floors=[]
    for a in parts:
        if not a['name'].lower().startswith('floor'):continue
        v=a['vertices'];z=float(v[:,2].max());floors.append(z)
        polys.extend(Polygon(t[:,:2]) for t in v[a['faces']] if np.max(abs(t[:,2]-z))<.005 and Polygon(t[:,:2]).area>1e-8)
    floor=unary_union(polys)
    regions=list(floor.geoms) if floor.geom_type=='MultiPolygon' else [floor] if floor.geom_type=='Polygon' else []
    return dict(asset_id=asset_id,filename=e['filename'],sha256=e['sha256'],bounds=[vertices.min(0).tolist(),vertices.max(0).tolist()],parts=len(parts),floor_area_m2=floor.area,
        floor_z_m=min(floors) if floors else None,floor_polygons=[list(a.exterior.coords)[:-1] for a in regions],floor_regions=[dict(exterior=list(a.exterior.coords)[:-1],holes=[list(h.coords)[:-1] for h in a.interiors]) for a in regions],
        coordinate_system='glTF local metres; canonical XYZ=(x,-z,y). No shared origin or georeference established.')


def state(doc):
    sources=[inspect(doc,e['id']) for e in doc.evidence if not e.get('generated') and e['filename'].lower().endswith('.glb')]
    return dict(project_id=doc.id,revision=doc.revision,sources=sources,assembly=doc.scan_assembly,registration_graph=registration_graph(doc),
        exterior=[dict(room_id=r.id,name=r.name,polygon=r.polygon,elevation=r.elevation,height=r.height) for r in doc.rooms],
        limitations=['GLB polohy jsou lokální; názvy Wall0/Floor0 nejsou společná ID.',
            'Kandidát podle exteriéru nemusí být jednoznačný. Neurčuje patro, sousednost ani skutečnou tloušťku stěn.',
            'Spojení zachovává všechny stěny a překryvy. Není to sloučení duplicit ani automatický tepelný model.'])


def registration_graph(doc):
    nodes=[];edges=[]
    for source in (doc.scan_assembly or {}).get('sources',[]):
        p=source['placement'];aid=source['asset_id'];nodes.append(dict(asset_id=aid,filename=source['filename'],basis=p['basis'],note=p['note']))
        for match in p.get('opening_matches',[]):
            target=match['target'];edges.append(dict(source_asset_id=aid,source_name=match['source_name'],target_asset_id=target.get('asset_id'),target_name=target.get('part_name') or target.get('building_part_id'),target_kind='scan' if target.get('asset_id') else 'building-reference',note=match['note'],basis=p['basis']))
    unseen={n['asset_id'] for n in nodes};components=[]
    while unseen:
        component={min(unseen)};pending=list(component)
        while pending:
            a=pending.pop()
            for e in edges:
                pair={e['source_asset_id'],e['target_asset_id']}
                if a in pair:
                    for b in (pair & unseen)-component:component.add(b);pending.append(b)
        unseen-=component;components.append(sorted(component))
    return dict(nodes=nodes,opening_links=edges,scan_match_components=components,scope='Only explicit same-opening scan correspondences form graph edges. Global control points/exterior placements remain separately recorded; nearby coordinates and overlap never establish a link.',all_placements_estimated=bool(nodes) and all(n['basis']=='estimated' for n in nodes))


def resolved(p):
    raw=p.model_dump(mode='json');rmse=None
    if p.basis=='control-points':
        a,b=np.array(p.source_points),np.array(p.target_points)
        if a.shape!=b.shape or a.ndim!=2 or a.shape[1]!=3 or len(a)<3 or np.linalg.matrix_rank(a[:,:2]-a[:,:2].mean(0))<2 or np.linalg.matrix_rank(b[:,:2]-b[:,:2].mean(0))<2:raise ValueError('Potřebujeme nejméně tři nekolineární stejné fyzické body v obou soustavách.')
        ac,bc=a[:,:2]-a[:,:2].mean(0),b[:,:2]-b[:,:2].mean(0);u,_,vt=np.linalg.svd(ac.T@bc);d=np.eye(2);d[1,1]=np.linalg.det(vt.T@u.T);rot=vt.T@d@u.T
        trans=np.r_[b[:,:2].mean(0)-rot@a[:,:2].mean(0),np.mean(b[:,2]-a[:,2])]
        predicted=np.c_[a[:,:2]@rot.T+trans[:2],a[:,2]+trans[2]];rmse=float(np.sqrt(np.mean(np.sum((predicted-b)**2,axis=1))))
        if rmse>p.max_rmse_m:raise ValueError('RMSE kontrolních bodů překračuje výslovnou toleranci; rozměry ani měřítko se kvůli shodě nemění.')
        raw.update(rotation_deg=math.degrees(math.atan2(rot[1,0],rot[0,0])),translation=trans.tolist())
    elif p.basis=='estimated' and not p.note.strip():raise ValueError('Odhad polohy potřebuje důvod a nejistotu.')
    raw.update(scale=1,rmse_m=rmse)
    return raw


def _feature(part,**metadata):
    v=np.asarray(part['vertices'],float)
    if not np.isfinite(v).all() or len(v)<3:raise ValueError('Otvor nemá platnou geometrii.')
    _,vectors=np.linalg.eigh(np.cov(v[:,:2].T));axis=vectors[:,-1]
    return dict(**metadata,center=((v.min(0)+v.max(0))/2).tolist(),axis_xy=axis.tolist(),width_m=float(np.ptp(v[:,:2]@axis)),height_m=float(np.ptp(v[:,2])),geometry_sha256=stamp(dict(vertices=v.tolist(),faces=np.asarray(part['faces']).tolist())))


def _source_openings(doc,asset_id):
    e,path=source(doc,asset_id);_,parts=glb_structure.geometry(path)
    return [_feature(p,name=p['name'],kind='door' if p['name'].lower().startswith('door') else 'window',asset_id=asset_id,source_sha256=e['sha256'],basis='scan geometry; mesh axis can describe an open door leaf') for p in parts if p['name'].lower().startswith(('door','window'))]


def _building_openings(doc):
    return [_feature(p,name=p['id'],kind=p['kind'],building_part_id=p['id'],source_ids=p.get('source_ids',[]),basis=p.get('provenance','unknown')) for p in (doc.building or {}).get('parts',[]) if p['kind'] in ['door','window']]


def _moved_feature(feature,placement):
    f=copy.deepcopy(feature);a=math.radians(placement['rotation_deg']);r=np.array([[math.cos(a),-math.sin(a)],[math.sin(a),math.cos(a)]])
    f['center']=[*(r@np.array(f['center'][:2])+placement['translation'][:2]),f['center'][2]+placement['translation'][2]];f['axis_xy']=(r@f['axis_xy']).tolist();return f


def _poses(doc,overrides=()):
    poses={s['asset_id']:s['placement'] for s in (doc.scan_assembly or {}).get('sources',[])}
    if len({p.asset_id for p in overrides})!=len(overrides):raise ValueError('Opakovaná poloha scanu.')
    for p in overrides:source(doc,p.asset_id);poses[p.asset_id]=resolved(p)
    return poses


def _one(features,name):
    found=[f for f in features if f['name']==name]
    if len(found)!=1:raise ValueError('Otvor musí mít jednoznačný existující název: '+name)
    return found[0]


def _target_opening(doc,reference,poses):
    if reference.building_part_id:
        if reference.asset_id or reference.part_name:raise ValueError('Cíl je buď stavební otvor, nebo pojmenovaný otvor scanu.')
        return _one(_building_openings(doc),reference.building_part_id)
    if not reference.asset_id or not reference.part_name:raise ValueError('Cílový scan potřebuje asset_id a part_name.')
    if reference.asset_id not in poses or poses[reference.asset_id]['basis']=='unregistered':raise ValueError('Cílový scan nemá určenou polohu.')
    return _moved_feature(_one(_source_openings(doc,reference.asset_id),reference.part_name),poses[reference.asset_id])


def _opening_checks(doc,asset_id,placement,matches,poses):
    features=_source_openings(doc,asset_id);checks=[]
    for match in matches:
        if match.target.asset_id==asset_id:raise ValueError('Otvor nelze párovat s vlastním scanem.')
        source_feature=_moved_feature(_one(features,match.source_name),placement);target_feature=_target_opening(doc,match.target,poses)
        if source_feature['kind']!=target_feature['kind']:raise ValueError('Dveře a okno nejsou shodný typ otvoru.')
        checks.append(dict(source=source_feature,target=target_feature,note=match.note,center_error_m=float(np.linalg.norm(np.array(source_feature['center'])-target_feature['center'])),axis_error_deg=math.degrees(math.acos(float(np.clip(abs(np.dot(source_feature['axis_xy'],target_feature['axis_xy'])),0,1)))),width_difference_m=abs(source_feature['width_m']-target_feature['width_m']),height_difference_m=abs(source_feature['height_m']-target_feature['height_m'])))
    return checks


def opening_inventory(doc):
    poses=_poses(doc)
    return dict(project_id=doc.id,revision=doc.revision,sources=[dict(asset_id=e['id'],filename=e['filename'],openings=_source_openings(doc,e['id']),placed_openings=[_moved_feature(f,poses[e['id']]) for f in _source_openings(doc,e['id'])] if e['id'] in poses else []) for e in doc.evidence if not e.get('generated') and e['filename'].lower().endswith('.glb')],building_openings=_building_openings(doc),limitations=['Stejná šířka a blízkost nejsou důkaz totožnosti. Párování musí mít konkrétní zdroj a popis.', 'Stavební exteriér i jeho otvory mohou být fotografické odhady. Pevné měřítko se kvůli rozdílům nemění.', 'Osa meshe otevřeného dveřního křídla nemusí být osou zárubně.'])


def fit_openings(doc,request):
    if doc.revision!=request.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    info=inspect(doc,request.asset_id);features=_source_openings(doc,request.asset_id);poses=_poses(doc,request.context_placements)
    if info['floor_z_m'] is None:raise ValueError('Scan nemá čitelnou podlahu.')
    pairs=[]
    for match in request.matches:
        if match.target.asset_id==request.asset_id:raise ValueError('Otvor nelze párovat s vlastním scanem.')
        a=_one(features,match.source_name);b=_target_opening(doc,match.target,poses)
        if a['kind']!=b['kind']:raise ValueError('Dveře a okno nejsou shodný typ otvoru.')
        pairs.append((a,b))
    target=unary_union([Polygon(r.polygon,r.holes) for r in doc.rooms]);floor=unary_union([Polygon(r['exterior'],r['holes']) for r in info['floor_regions']]);occupied=[]
    for asset_id,p in poses.items():
        if asset_id==request.asset_id:continue
        other=inspect(doc,asset_id)
        if other['floor_z_m'] is None or abs(other['floor_z_m']+p['translation'][2]-request.floor_elevation_m)>.15:continue
        poly=unary_union([Polygon(r['exterior'],r['holes']) for r in other['floor_regions']]);occupied.append(affinity.translate(affinity.rotate(poly,p['rotation_deg'],origin=(0,0)),*p['translation'][:2]))
    results=[]
    for yaw in [c['rotation_deg'] for c in candidates(doc,request.asset_id)['candidates']]:
        a=math.radians(yaw);rot=np.array([[math.cos(a),-math.sin(a)],[math.sin(a),math.cos(a)]]);centers=np.array([b['center'][:2]-rot@np.array(a['center'][:2]) for a,b in pairs]);center=centers.mean(0);rotated=affinity.rotate(floor,yaw,origin=(0,0))
        def metrics(x):
            placed=affinity.translate(rotated,*x);outside=placed.difference(target).area;overlap=sum(placed.intersection(p).area for p in occupied);error=float(np.mean(np.sum((centers-x)**2,axis=1)))
            return outside,overlap,error
        def loss(x):
            outside,overlap,error=metrics(x);return 2*outside+.5*overlap+200*error
        fitted=minimize(loss,center,method='Powell',bounds=[(c-request.max_center_error_m,c+request.max_center_error_m) for c in center],options={'xtol':.0001,'maxiter':70})
        outside,overlap,error=metrics(fitted.x)
        placement=Placement(asset_id=request.asset_id,rotation_deg=yaw,translation=(*map(float,fitted.x),request.floor_elevation_m-info['floor_z_m']),basis='estimated',note=request.note,opening_matches=request.matches,opening_max_center_error_m=request.max_center_error_m,opening_max_axis_error_deg=request.max_axis_error_deg,opening_max_size_difference_m=request.max_size_difference_m)
        checks=_opening_checks(doc,request.asset_id,resolved(placement),request.matches,poses)
        passed=all(c['center_error_m']<=request.max_center_error_m and c['axis_error_deg']<=request.max_axis_error_deg and max(c['width_difference_m'],c['height_difference_m'])<=request.max_size_difference_m for c in checks)
        score=float(fitted.fun)+sum((c['axis_error_deg']/request.max_axis_error_deg)**2 for c in checks)
        results.append(dict(placement=placement.model_dump(mode='json'),score=score,opening_constraints_passed=passed,opening_checks=checks,outside_m2=outside,same_storey_overlap_m2=overlap,outline_passed=outside/max(floor.area,1e-9)<=.1))
    return dict(project_id=doc.id,revision=doc.revision,candidates=sorted(results,key=lambda r:(not(r['opening_constraints_passed'] and r['outline_passed']),r['score'])),ambiguous=True,scale_preserved=True,method='Four outline-axis orientations, explicit named opening correspondences, fixed floor elevation; minimize 200*XY center MSE + 2*outside area + 0.5*same-floor overlap. Opening center/axis/size checks and 10% outside-floor guard are separate. No correspondence is inferred automatically.',note=request.note)


def preview(doc,request):
    if doc.revision!=request.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    if len({p.asset_id for p in request.placements})!=len(request.placements):raise ValueError('Scan je v sestavě vícekrát.')
    scans=[];placed=[]
    for p in request.placements:
        info=inspect(doc,p.asset_id);fit=resolved(p);polys=[]
        for region in info['floor_regions']:
            poly=affinity.rotate(Polygon(region['exterior'],region['holes']),fit['rotation_deg'],origin=(0,0));poly=affinity.translate(poly,*fit['translation'][:2]);polys.append(poly)
        info.update(placement=fit,placed_floor_polygons=[list(poly.exterior.coords)[:-1] for poly in polys]);scans.append(info);placed.append(unary_union(polys))
    target=unary_union([Polygon(r.polygon,r.holes) for r in doc.rooms]);overlaps=[]
    for i in range(len(scans)):
        for j in range(i):
            area=placed[i].intersection(placed[j]).area
            if area>.01:overlaps.append(dict(asset_ids=[scans[j]['asset_id'],scans[i]['asset_id']],projected_overlap_m2=area,note='XY překryv není sám chyba: může jít o patro nebo společný přeskenovaný úsek.'))
    poses=_poses(doc,request.placements);checks=[];passed=True;outline_checks=[]
    for p,info,floor in zip(request.placements,scans,placed):
        part_checks=_opening_checks(doc,p.asset_id,poses[p.asset_id],p.opening_matches,poses) if p.opening_matches else []
        passed=passed and all(c['center_error_m']<=p.opening_max_center_error_m and c['axis_error_deg']<=p.opening_max_axis_error_deg and max(c['width_difference_m'],c['height_difference_m'])<=p.opening_max_size_difference_m for c in part_checks)
        if part_checks:
            outside=floor.difference(target).area;outline_passed=not target.is_empty and outside/max(info['floor_area_m2'],1e-9)<=.1
            outline_checks.append(dict(asset_id=p.asset_id,outside_m2=outside,max_outside_fraction=.1,passed=outline_passed));passed=passed and outline_passed
        checks.extend(dict(asset_id=p.asset_id,**c) for c in part_checks)
    result=dict(version=VERSION,project_id=doc.id,revision=doc.revision,sources=scans,scale_preserved=True,opening_checks=checks,opening_outline_checks=outline_checks,opening_constraints_passed=passed,
        all_registered=all(s['placement']['basis']!='unregistered' for s in scans),position_estimates=sum(s['placement']['basis']=='estimated' for s in scans),
        overlaps=overlaps,exterior_outside_m2=[dict(asset_id=s['asset_id'],outside_m2=p.difference(target).area if not target.is_empty else None) for s,p in zip(scans,placed)],
        geometry_changed=False,analytical_rooms_changed=False,approved=False)
    result['preview_sha256']=stamp(result);return result


def candidates(doc,asset_id,reference_room_ids=None):
    if reference_room_ids and not set(reference_room_ids)<={r.id for r in doc.rooms}:raise ValueError('Neznámá referenční část exteriéru.')
    info=inspect(doc,asset_id);source_poly=unary_union([Polygon(r['exterior'],r['holes']) for r in info['floor_regions']]);target=unary_union([Polygon(r.polygon,r.holes) for r in doc.rooms if not reference_room_ids or r.id in reference_room_ids])
    if source_poly.is_empty or target.is_empty:raise ValueError('Pro návrh potřebujeme platnou podlahu scanu a obrys exteriéru.')
    def angle(p):
        xy=list(p.minimum_rotated_rectangle.exterior.coords);a,b=max(zip(xy,xy[1:]),key=lambda q:np.linalg.norm(np.array(q[1])-q[0]));return math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))
    proposals=[];bounds=target.bounds
    for quarter in range(4):
        yaw=(angle(target)-angle(source_poly)+90*quarter+180)%360-180;rotated=affinity.rotate(source_poly,yaw,origin=(0,0));center=np.array(target.centroid.coords[0])-rotated.centroid.coords[0]
        def loss(x):return affinity.translate(rotated,*x).difference(target).area
        fit=minimize(loss,center,method='Powell',bounds=[(bounds[0]-rotated.bounds[2],bounds[2]-rotated.bounds[0]),(bounds[1]-rotated.bounds[3],bounds[3]-rotated.bounds[1])],options={'maxiter':80,'xtol':.002})
        proposals.append(dict(asset_id=asset_id,rotation_deg=yaw,translation=[*map(float,fit.x),-info['floor_z_m']],basis='estimated',note='Neověřený kandidát pouze podle obrysu exteriéru; podlaha předběžně Z=0. Patro a společné prvky nejsou prokázané.',outside_m2=float(fit.fun)))
    return dict(asset_id=asset_id,candidates=sorted(proposals,key=lambda p:p['outside_m2']),ambiguous=True,does_not_establish_storey=True,method='Rigid yaw/XY search at fixed scale; containment only, not feature registration.')


def layout_candidates(doc,request):
    """Deterministic same-storey packing hypothesis, never feature registration."""
    if doc.revision!=request.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    ids=[request.anchor.asset_id,*request.moving_asset_ids]
    if len(set(ids))!=len(ids):raise ValueError('Scan je v sestavě vícekrát.')
    if request.anchor.basis=='unregistered':raise ValueError('Kotva musí mít popsaný původ polohy.')
    anchor_info=inspect(doc,request.anchor.asset_id);anchor=resolved(request.anchor)
    if anchor_info['floor_z_m'] is None or abs(anchor_info['floor_z_m']+anchor['translation'][2]-request.floor_elevation_m)>.1:raise ValueError('Kotva a předpokládané podlaží se výškově liší.')
    target=unary_union([Polygon(r.polygon,r.holes) for r in doc.rooms])
    if target.is_empty:raise ValueError('Chybí obrys exteriéru.')
    def floors(info):return unary_union([Polygon(r['exterior'],r['holes']) for r in info['floor_regions']])
    fixed=affinity.translate(affinity.rotate(floors(anchor_info),anchor['rotation_deg'],origin=(0,0)),*anchor['translation'][:2])
    infos=[inspect(doc,i) for i in request.moving_asset_ids]
    if any(i['floor_z_m'] is None or not i['floor_regions'] for i in infos):raise ValueError('Scan nemá čitelnou podlahu.')
    angles=[[c['rotation_deg'] for c in candidates(doc,i)['candidates']] for i in request.moving_asset_ids];results=[]
    for yaws in itertools.product(*angles):
        polygons=[affinity.rotate(floors(info),yaw,origin=(0,0)) for info,yaw in zip(infos,yaws)];bounds=[]
        for p in polygons:bounds.extend([(target.bounds[0]-p.bounds[0],target.bounds[2]-p.bounds[2]),(target.bounds[1]-p.bounds[1],target.bounds[3]-p.bounds[3])])
        if any(a>=b for a,b in bounds):continue
        def metrics(x):
            placed=[fixed,*[affinity.translate(p,*x[2*j:2*j+2]) for j,p in enumerate(polygons)]]
            outside=sum(p.difference(target).area for p in placed)
            overlap=sum(p.intersection(q).area for j,p in enumerate(placed) for q in placed[:j])
            return outside,overlap
        def loss(x):
            outside,overlap=metrics(x);return outside+overlap
        fit=differential_evolution(loss,bounds,seed=431,maxiter=45,popsize=6,polish=True,workers=1)
        outside,overlap=metrics(fit.x);placements=[anchor]
        for j,(info,yaw) in enumerate(zip(infos,yaws)):
            placements.append(dict(asset_id=info['asset_id'],rotation_deg=yaw,translation=[*map(float,fit.x[2*j:2*j+2]),request.floor_elevation_m-info['floor_z_m']],basis='estimated',note=request.note+' Automatický návrh podle obrysu a omezení překryvu; totožnost společných dveří/stěn není potvrzená.'))
        results.append(dict(score_m2=float(fit.fun),outside_m2=outside,same_storey_overlap_m2=overlap,placements=placements))
    return dict(project_id=doc.id,revision=doc.revision,ambiguous=True,physical_registration_established=False,method='Fixed anchor; four orthogonal poses per moving scan; seeded differential evolution (431), fixed metric scale. Outside area + pairwise same-storey floor overlap is a heuristic, not correspondence.',floor_elevation_m=request.floor_elevation_m,note=request.note,candidates=sorted(results,key=lambda x:x['score_m2'])[:3])


def combine(paths,placements):
    """Reindex self-contained standard GLBs, retaining meshes/materials verbatim."""
    out={'asset':{'version':'2.0','generator':'RE:BUILD scan assembly'},'scene':0,'scenes':[{'nodes':[]}],'buffers':[{'byteLength':0}]};binary=bytearray()
    groups=['bufferViews','accessors','images','samplers','textures','materials','meshes','nodes']
    for path,placement in zip(paths,placements):
        raw=Path(path).read_bytes();cursor=12;chunks={}
        while cursor<len(raw):
            size,kind=struct.unpack_from('<I4s',raw,cursor);cursor+=8;chunks[kind]=raw[cursor:cursor+size];cursor+=size
        d=json.loads(chunks[b'JSON'])
        if d.get('extensionsUsed') or any(d.get(k) for k in ['skins','animations','cameras']):raise ValueError('Sestava zatím nepodporuje rozšíření, animace, kostry nebo kamery GLB.')
        if any(e.get('uri') and not e['uri'].startswith('data:') for k in ['images','buffers'] for e in d.get(k,[])):raise ValueError('GLB obsahuje externí odkaz.')
        offsets={k:len(out.get(k,[])) for k in groups};byte_offset=len(binary);binary.extend(chunks.get(b'BIN\0',b''));binary.extend(b'\0'*(-len(binary)%4))
        d=copy.deepcopy(d)
        for v in d.get('bufferViews',[]):v.update(buffer=0,byteOffset=v.get('byteOffset',0)+byte_offset)
        for a in d.get('accessors',[]):
            if a.get('sparse'):raise ValueError('Řídké accessors zatím nelze spojovat.')
            if 'bufferView' in a:a['bufferView']+=offsets['bufferViews']
        for i in d.get('images',[]):
            if 'bufferView' in i:i['bufferView']+=offsets['bufferViews']
        for t in d.get('textures',[]):
            for key,kind in [('source','images'),('sampler','samplers')]:
                if key in t:t[key]+=offsets[kind]
        def material(obj):
            if not isinstance(obj,dict):return
            for k,v in obj.items():
                if k.endswith('Texture') and isinstance(v,dict) and 'index' in v:v['index']+=offsets['textures']
                else:material(v)
        for m in d.get('materials',[]):material(m)
        for m in d.get('meshes',[]):
            for p in m['primitives']:
                p['attributes']={k:v+offsets['accessors'] for k,v in p['attributes'].items()}
                for k,kind in [('indices','accessors'),('material','materials')]:
                    if k in p:p[k]+=offsets[kind]
                if p.get('targets'):raise ValueError('Morfované meshe zatím nelze spojovat.')
        for n in d.get('nodes',[]):
            for k,kind in [('mesh','meshes')]:
                if k in n:n[k]+=offsets[kind]
            if 'children' in n:n['children']=[i+offsets['nodes'] for i in n['children']]
        roots=[i+offsets['nodes'] for i in d['scenes'][d.get('scene',0)]['nodes']]
        for k in groups:out.setdefault(k,[]).extend(d.get(k,[]))
        c,s=math.cos(math.radians(placement['rotation_deg'])),math.sin(math.radians(placement['rotation_deg']));m=np.eye(4);m[:3,:3]=[[c,-s,0],[s,c,0],[0,0,1]];m[:3,3]=placement['translation'];conv=np.array([[1,0,0,0],[0,0,-1,0],[0,1,0,0],[0,0,0,1]])
        out['scenes'][0]['nodes'].append(len(out['nodes']));out['nodes'].append(dict(name=Path(path).name,children=roots,matrix=(conv.T@m@conv).flatten(order='F').tolist(),extras={'rebuild_placement':placement}))
    out['buffers'][0]['byteLength']=len(binary);meta=json.dumps(out,separators=(',',':'),allow_nan=False).encode();meta+=b' '*(-len(meta)%4)
    return struct.pack('<4sII',b'glTF',2,28+len(meta)+len(binary))+struct.pack('<I4s',len(meta),b'JSON')+meta+struct.pack('<I4s',len(binary),b'BIN\0')+binary
