"""Source-bound gbXML room reconciliation, with an immutable exterior reference.

This imports actual closed 3D boundaries, never substitutes a bounding prism
for a stair wedge. It is a geometry draft; no material or calculation acceptance
is inferred from a source file, closed shell or successful import.
"""
import copy
import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

import numpy as np
from lxml import etree as E
from pydantic import Field
from shapely import constrained_delaunay_triangles, set_precision
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from .models import Model, Room, Opening
from .penb_exchange import SCHEMA, NS, node
from .thermal_mesh import vector_area, write_vertices, vertices, node_rings, enclosure_audit

N={'g':NS}
VERSION='gbxml-room-reconciliation-1'

class Request(Model):
    revision:int
    source_path:str
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    reference_building_sha256:str
    source_frame:str=Field(pattern='^east-north-up$')
    solid_partition_pairs:list[tuple[str,str]]=Field(default_factory=list,max_length=20)
    roof_height_parts:dict[str,str]=Field(default_factory=dict)
    note:str=Field(min_length=20,max_length=3000)
    preview_sha256:str|None=None


def stamp(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
def active(doc):return (doc.zoning or {}).get('kind')==VERSION

def pts(element):
    return np.array([[float(c.text) for c in p] for p in element.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',N)])

def clean(vv):
    out=[]
    for q in vv:
        if not out or np.linalg.norm(q-out[-1])>3e-7:out.append(q)
    if len(out)>1 and np.linalg.norm(out[0]-out[-1])<3e-7:out.pop()
    return np.asarray(out)

def tri(vv,holes=()):
    n=vector_area(vv);n/=np.linalg.norm(n);o=vv[0]
    u=max((q-o for q in vv[1:]),key=np.linalg.norm);u/=np.linalg.norm(u);v=np.cross(n,u)
    xy=lambda q:np.c_[(q-o)@u,(q-o)@v]
    shape=set_precision(Polygon(xy(vv),[xy(h) for h in holes]),1e-8)
    if not shape.is_valid:raise ValueError('Neplatná plocha nebo výplně gbXML.')
    vs=[];fs=[]
    for t in constrained_delaunay_triangles(shape).geoms:
        q=np.asarray(t.exterior.coords[:-1]);p=o+q[:,:1]*u+q[:,1:]*v
        fs.append(list(range(len(vs),len(vs)+3)));vs.extend(p.tolist())
    area=sum(np.linalg.norm(vector_area(np.asarray(vs)[f])) for f in fs)
    if abs(area-shape.area)>2e-6:raise ValueError('Rozklad gbXML mění čistou plochu.')
    return vs,fs


def preview(doc,request):
    from . import store,thermal_zoning
    if doc.revision!=request.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    building=doc.building or {}
    if building.get('geometry_hash')!=request.reference_building_sha256:raise ValueError('Změnila se referenční obálka budovy.')
    path=Path(request.source_path).expanduser().resolve()
    if path.suffix.lower() not in ('.gbxml','.xml') or not path.is_file() or path.stat().st_size>25_000_000:raise ValueError('Vyberte skutečný lokální soubor gbXML do 25 MB.')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=request.source_sha256:raise ValueError('Zdrojové gbXML má jiný otisk.')
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('Externí entity nejsou v gbXML povolené.')
    root=E.fromstring(raw,E.XMLParser(resolve_entities=False,no_network=True))
    E.XMLSchema(E.parse(str(SCHEMA))).assertValid(root)
    if root.get('lengthUnit')!='Meters' or root.get('areaUnit')!='SquareMeters' or root.get('volumeUnit')!='CubicMeters':raise ValueError('Tato cesta vyžaduje gbXML v metrech, m² a m³.')
    if abs(float(root.findtext('.//g:CADModelAzimuth','0',N)))>1e-6:raise ValueError('ENU vstup musí mít CADModelAzimuth=0; nelze natočení započítat dvakrát.')
    registration=(doc.site_context or {}).get('registration') or {}
    if 'rotation_deg' not in registration:raise ValueError('Chybí uložená orientace pro převod ENU do lokálního modelu.')
    angle=math.radians(registration['rotation_deg']);rot=np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]])
    local=lambda vv:np.c_[np.asarray(vv)[:,:2]@rot,np.asarray(vv)[:,2]]
    world=lambda vv:np.c_[np.asarray(vv)[:,:2]@rot.T,np.asarray(vv)[:,2]]
    source_spaces=root.findall('.//g:Space',N)
    if not 1<=len(source_spaces)<=200:raise ValueError('gbXML musí mít 1–200 skutečných prostorů.')
    codes={s.get('id'):s.findtext('g:Name',namespaces=N).split(' · ')[0] for s in source_spaces}
    if len(set(codes.values()))!=len(codes) or any(not re.fullmatch(r'Z\d{2,}|PS|P',c) for c in codes.values()):raise ValueError('Prostory vyžadují jednoznačné kódy Z01… nebo PS/P.')
    old_codes=(doc.zoning or {}).get('zone_codes',{})
    # Reserved codes of inactive scan cells are not identities of NEW rooms.
    # Reuse only an active source-backed room; new spaces retain their XML ID.
    source_backed={r.id for r in doc.thermal_zones or [] if r.source_room_id}
    ids={c:next((i for i,code in old_codes.items() if code==c and i in source_backed),sid) for sid,c in codes.items()}
    inverse={sid:ids[c] for sid,c in codes.items()}
    surfaces=root.findall('g:Campus/g:Surface',N)
    heights={};height_changes=[]
    parts={p['id']:p for p in building.get('parts',[])}
    for code,pid in request.roof_height_parts.items():
        if code not in ids or pid not in parts or parts[pid]['kind']!='roof':raise ValueError('Neplatná vazba zóny na skutečnou střechu.')
        targets=[f for f in surfaces if f.get('surfaceType')=='Roof' and [codes[a.get('spaceIdRef')] for a in f.findall('g:AdjacentSpaceId',N)]==[code]]
        if not targets:raise ValueError('Zóna nemá samostatnou vnější střechu: '+code)
        v=np.concatenate([local(pts(f)) for f in targets]);old=float(np.median(v[:,2]));new=float(min(q[2] for q in parts[pid]['vertices']))
        if np.ptp(v[:,2])>1e-5:raise ValueError('Výšková vazba podporuje pouze vodorovnou střechu.')
        if new<old or new-old>2:raise ValueError('Výška reference je nejednoznačná nebo neslučitelná se zónou.')
        heights[code]=(old,new);height_changes.append(dict(code=code,part_id=pid,from_m=old,to_m=new,basis='saved physical roof underside, not a new survey'))
    source_bounds={}
    for s in source_spaces:
        vv=local([[float(c.text) for c in p] for p in s.findall('g:ShellGeometry/g:ClosedShell/g:PolyLoop/g:CartesianPoint',N)])
        source_bounds[codes[s.get('id')]]=(vv.min(axis=0),vv.max(axis=0))
    # Each numerical coordinate is transformed identically in EVERY incident
    # shell, shared surface and opening. This keeps reciprocal topology intact.
    def transformed(vv):
        a=local(vv)
        for i,p in enumerate(a):
            for code,(old,new) in heights.items():
                lo,hi=source_bounds[code]
                if abs(p[2]-old)<5e-6 and lo[0]-2e-6<=p[0]<=hi[0]+2e-6 and lo[1]-2e-6<=p[1]<=hi[1]+2e-6:p[2]=new
            a[i]=np.round(p,7)
        return clean(a)
    local_surfaces={};collapsed=[];partition_changes=[];all_openings={};display=[];adjacency=[]
    solid={frozenset(pair) for pair in request.solid_partition_pairs}
    if any(not pair<=set(ids) or len(pair)!=2 for pair in solid):raise ValueError('Neplatná dvojice příčky.')
    for f in list(surfaces):
        vv=transformed(pts(f));sid=f.get('id');owners=[codes[a.get('spaceIdRef')] for a in f.findall('g:AdjacentSpaceId',N)]
        if len(vv)<3 or np.linalg.norm(vector_area(vv))<1e-8:
            if f.findall('g:Opening',N):raise ValueError('Úprava by odstranila plochu s otvorem.')
            f.getparent().remove(f);collapsed.append(sid);continue
        typ=f.get('surfaceType')
        if frozenset(owners) in solid and typ=='Air':
            f.set('surfaceType','InteriorWall');f.set('constructionIdRef','construction_partition_unknown');typ='InteriorWall'
            desc=f.find('g:Description',N)
            if desc is None:raise ValueError('Očekávaná zdrojová plocha nemá popis.')
            desc.text=(desc.text or '')+' | Uživatel: mezi '+('/'.join(owners))+' je příčka; materiál, tloušťka a případné dveře nejsou doloženy.'
            partition_changes.append(dict(surface_id=sid,owners=owners,from_type='Air',to_type=typ,area_m2=float(np.linalg.norm(vector_area(vv)))))
        holes=[];apertures=[]
        for op in f.findall('g:Opening',N):
            ov=transformed(pts(op));oid=op.findtext('g:CADObjectId',namespaces=N) or op.get('id')
            opening=dict(id=oid,xml_id=op.get('id'),kind='door' if 'Door' in op.get('openingType') else 'window',vertices=ov.tolist(),space_ids=[ids[c] for c in owners],surface_id=sid,construction_id=op.get('constructionIdRef'))
            if oid in all_openings:
                previous=all_openings[oid]
                if previous['kind']!=opening['kind']:raise ValueError('Rozporné díly fyzického otvoru: '+oid)
                previous['space_ids']=list(dict.fromkeys([*previous['space_ids'],*opening['space_ids']]))
                previous['pieces'].append(copy.deepcopy(opening))
            else:all_openings[oid]={**copy.deepcopy(opening),'pieces':[copy.deepcopy(opening)]}
            apertures.append(opening);holes.append(ov)
            loop=op.find('g:PlanarGeometry/g:PolyLoop',N);loop.clear()
            for q in world(ov):
                point=node(loop,'CartesianPoint')
                for value in q:node(point,'Coordinate',f'{value:.9f}')
        local_surfaces[sid]=dict(id=sid,type=typ,space_ids=[ids[c] for c in owners],codes=owners,vertices=vv.tolist(),openings=apertures,construction_id=f.get('constructionIdRef'))
        loop=f.find('g:PlanarGeometry/g:PolyLoop',N);loop.clear()
        for q in world(vv):
            point=node(loop,'CartesianPoint')
            for value in q:node(point,'Coordinate',f'{value:.9f}')
        # Optional bounding rectangles copied from an older export can retain
        # obsolete heights/areas. Exact PlanarGeometry is authoritative; do not
        # publish two conflicting descriptions of the updated same surface.
        for rectangle in f.findall('g:RectangularGeometry',N):f.remove(rectangle)
        if len(owners)==2:adjacency.append(dict(surface_id=sid,space_ids=[ids[c] for c in owners],codes=owners,kind='air' if typ=='Air' else 'partition' if typ=='InteriorWall' else 'floor',opening_ids=[a['id'] for a in apertures]))
    if solid and any(not any(frozenset(p['owners'])==pair for p in partition_changes) for pair in solid):raise ValueError('Zadaná oprava příčky nemá odpovídající otevřené rozhraní.')
    shell_model={};floor_regions={};rooms=[];xml_sha=hashlib.sha256(raw).hexdigest();space_codes={}
    for s in source_spaces:
        code=codes[s.get('id')];rid=ids[code];space_codes[rid]=code;v_all=[];local_loops=[];floors=[]
        for j,loop in enumerate(list(s.findall('g:ShellGeometry/g:ClosedShell/g:PolyLoop',N))):
            v=transformed([[float(c.text) for c in p] for p in loop])
            if len(v)<3 or np.linalg.norm(vector_area(v))<1e-8:loop.getparent().remove(loop);continue
            local_loops.append(v);v_all.extend(v.tolist());surface=dict(zone_name=rid,surface_type='Wall',outside_boundary_condition='Outdoors');write_vertices(surface,v);shell_model[f'{rid}_shell_{j}']=surface
            loop.clear()
            for q in world(v):
                point=node(loop,'CartesianPoint')
                for value in q:node(point,'Coordinate',f'{value:.9f}')
        vv=np.asarray(v_all);bottom=float(vv[:,2].min());height=float(vv[:,2].max()-bottom)
        for v in local_loops:
            if np.max(abs(v[:,2]-bottom))<3e-6:
                p=Polygon(v[:,:2]);
                if p.is_valid and p.area>1e-8:floors.append(p)
        foot=unary_union(floors)
        if foot.geom_type!='Polygon':raise ValueError('Půdorys prostoru není jednoznačný: '+code)
        foot=orient(foot,sign=1);storeys=sorted(root.findall('.//g:BuildingStorey',N),key=lambda q:float(q.findtext('g:Level','0',N)))
        story=next((i for i,q in enumerate(storeys) if q.get('id')==s.get('buildingStoreyIdRef')),None)
        if story is None:raise ValueError('Neznámé podlaží prostoru '+code)
        old=next((r for r in doc.thermal_zones or [] if r.id==rid),None)
        room=Room(id=rid,name=s.findtext('g:Name',namespaces=N),polygon=list(foot.exterior.coords)[:-1],holes=[list(r.coords)[:-1] for r in foot.interiors],height=height,elevation=bottom,story=story,source_room_id=old.source_room_id if old else None,origin='documents',thermal_role='unconditioned' if code=='P' else old.thermal_role if old else 'conditioned',source_ids=list(old.source_ids) if old else [],notes=['Geometrie ze zdrojového gbXML; přesná 3D obálka je v zoning.gbxml_geometry, nikoli ohraničující hranol.',request.note])
        rooms.append(room);floor_regions[rid]=[dict(polygon=list(foot.exterior.coords)[:-1],holes=[list(r.coords)[:-1] for r in foot.interiors])]
    node_rings(shell_model,tolerance=3e-6)
    closure=enclosure_audit({'BuildingSurface:Detailed':shell_model})
    if not closure['closed']:raise ValueError('Přenesené 3D prostory nejsou uzavřené.')
    volumes={a['zone_id']:a['geometric_volume_m3'] for a in closure['zones']}
    for room,s in zip(rooms,source_spaces):
        room.volume_override_m3=volumes[room.id];s.find('g:Volume',N).text=f'{volumes[room.id]:.9f}'
        s.find('g:Area',N).text=f'{Polygon(room.polygon,room.holes).area:.9f}'
    room_lookup={r.id:r for r in rooms}
    # Keep the ordinary room inspector useful for truly rectangular openings.
    # Split/multi-host apertures remain losslessly in the 3D surface register.
    for o in all_openings.values():
        vv=np.concatenate([np.asarray(p['vertices']) for p in o['pieces']]);low=float(vv[:,2].min());high=float(vv[:,2].max())
        done=False
        for rid in o['space_ids']:
            r=room_lookup[rid];index=0
            for ring in [r.polygon,*r.holes]:
                for a,b in zip(ring,ring[1:]+ring[:1]):
                    a,b=np.asarray(a),np.asarray(b);axis=b-a;length=float(np.linalg.norm(axis));axis/=length
                    station=(vv[:,:2]-a)@axis;normal=np.array([-axis[1],axis[0]])
                    width=float(station.max()-station.min());offset=float(station.min());sill=low-r.elevation
                    area=sum(float(np.linalg.norm(vector_area(np.asarray(p['vertices'])))) for p in o['pieces'])
                    if max(abs((vv[:,:2]-a)@normal))<3e-6 and offset>=-3e-6 and station.max()<=length+3e-6 and sill>=-3e-6 and high<=r.elevation+r.height+3e-6 and width>.001 and abs(area-width*(high-low))<2e-5:
                        r.openings.append(Opening(id=o['id'],kind=o['kind'],wall=index,offset=max(0,offset),width=width,height=high-low,sill=max(0,sill)));done=True;break
                    index+=1
                if done:break
            if done:break
    # Exact interior surfaces and stair underside. Preserve the real exterior
    # meshes/photographic apertures; do not show a second offset scan facade.
    bottom_by_id={r.id:r.elevation for r in rooms}
    for f in local_surfaces.values():
        if f['type'] in ('ExteriorWall','Roof','Air'):continue
        vv=np.asarray(f['vertices']);is_stair=f['construction_id']=='construction_stair_schematic'
        kind='stair' if is_stair else 'floor' if all(abs(vv[:,2]-min(bottom_by_id[i] for i in f['space_ids']))<3e-6) else 'ceiling' if f['type'] in ('InteriorFloor','Ceiling') else 'partition'
        v,faces=tri(vv,[np.asarray(o['vertices']) for o in f['openings']])
        display.append(dict(id='gbxml_'+f['id'],name='/'.join(f['codes']),kind=kind,room_ids=f['space_ids'],vertices=v,faces=faces,color='#c4985f' if is_stair else '#c7c8b6' if kind in ('floor','ceiling') else '#b7c9bb',details=dict(gbxml_surface_id=f['id'],construction_id=f['construction_id'],user_partition=any(p['surface_id']==f['id'] for p in partition_changes))))
        if not is_stair and kind=='ceiling':
            floor_owners=[i for i in f['space_ids'] if max(abs(vv[:,2]-bottom_by_id[i]))<3e-6]
            if floor_owners:
                display.append({**copy.deepcopy(display[-1]),'id':'floor_'+f['id'],'kind':'floor','room_ids':floor_owners})
                display[-2]['room_ids']=[i for i in f['space_ids'] if i not in floor_owners]
        for o in f['openings']:
            v,faces=tri(np.asarray(o['vertices']));display.append(dict(id=o['xml_id'],name=o['id'],kind=o['kind'],room_ids=o['space_ids'],vertices=v,faces=faces,color='#9b74aa' if o['id']=='user-upper-stair-door' else '#88aab4' if o['kind']=='window' else '#b49b74',details=dict(gbxml_surface_id=f['id'],source_opening_id=o['id'])))
    exterior=[copy.deepcopy(p) for p in building['parts'] if str(p.get('details',{}).get('fusion_role','')).startswith('exterior')]
    for part in exterior:
        matches=all_openings.get(part['id'])
        linked=matches['space_ids'] if matches else [ids['Z01']] if part['id'].startswith('hz-south-') else [ids['Z03']] if part['id'].startswith('hz-north-') else [r.id for r in rooms if r.story in (0,1,2) and space_codes[r.id] not in ('Z01','Z03')]
        part['room_ids']=linked
        part.setdefault('details',{})['gbxml_reference_exterior']=True
    exported=E.tostring(root,encoding='UTF-8',xml_declaration=True,pretty_print=True)
    E.XMLSchema(E.parse(str(SCHEMA))).assertValid(root)
    payload=dict(version=VERSION,source_sha256=xml_sha,source_filename=path.name,source_frame=request.source_frame,rotation_back_deg=registration['rotation_deg'],reference_building_sha256=building['geometry_hash'],height_changes=height_changes,partition_changes=partition_changes,collapsed_surfaces=collapsed,space_codes=space_codes,surfaces=list(local_surfaces.values()),openings=list(all_openings.values()),adjacency=adjacency,display_parts=display,exterior_parts=exterior,closure=closure,simulation_ready=False,note=request.note,export_sha256=hashlib.sha256(exported).hexdigest())
    draft=doc.model_copy(deep=True);draft.thermal_zones=rooms;draft.thermal_roof=None;draft.approved_revision=None
    draft.zoning=dict(kind=VERSION,status='draft',source_signature=thermal_zoning.source_signature(doc),source_revision=doc.revision,base_zones=[r.model_dump(mode='json') for r in rooms],zone_codes={r.id:space_codes[r.id] for r in rooms},virtual_boundaries=[],unresolved_openings=[],gbxml_geometry=payload,parameters=request.model_dump(exclude={'preview_sha256'}))
    digest=stamp(dict(revision=doc.revision,request=request.model_dump(exclude={'preview_sha256'}),geometry=payload,rooms=[r.model_dump(mode='json') for r in rooms]))
    return dict(project_id=doc.id,revision=doc.revision,preview_sha256=digest,rooms=[r.model_dump(mode='json') for r in rooms],report={k:payload[k] for k in ('source_filename','source_sha256','export_sha256','reference_building_sha256','height_changes','partition_changes','closure','simulation_ready','space_codes')},_draft=draft,_xml=exported,_source=raw)


def apply(doc,request):
    from . import store
    result=preview(doc,request)
    if request.preview_sha256!=result['preview_sha256']:raise ValueError('Změnil se náhled, zdroj nebo obálka; proveďte nový preview.')
    draft=result['_draft'];directory=store.DATA/'projects'/doc.id/'assets';directory.mkdir(parents=True,exist_ok=True)
    if len(draft.evidence)>=200:raise ValueError('Projekt dosáhl limitu podkladů.')
    aid=str(uuid4());source_name=Path(request.source_path).name;source_dir=store.DATA/'evidence'/doc.id/aid;source_dir.mkdir(parents=True);dest=source_dir/source_name;dest.write_bytes(result['_source'])
    draft.evidence.append(dict(id=aid,kind='document',filename=source_name,sha256=request.source_sha256,bytes=len(result['_source']),mime='application/xml',source='User-selected existing gbXML export; original unchanged',created=store.now(),pages=0))
    geometry=draft.zoning['gbxml_geometry'];geometry['source_asset_id']=aid
    for r in draft.thermal_zones:r.source_ids=list(dict.fromkeys([*r.source_ids,aid]))
    # Export is an immutable derivative of the same source, full current shell
    # and the explicit partition/roof-height changes. Never overwrite v10.
    export_name='thermal-zones-'+geometry['export_sha256'][:16]+'.gbxml';export_path=directory/export_name;export_path.write_bytes(result['_xml'])
    geometry['export_file']=export_name
    saved=store.save(draft,expected=request.revision,actor='gbxml-zone-reconciliation',description='Tepelné zóny z gbXML · zachovaná vnější obálka · příčky a skutečná 3D návaznost')
    return dict(document=saved,report=result['report'],preview_sha256=result['preview_sha256'],export_url=f'/api/projects/{doc.id}/gbxml-zones/export')


def validation(doc):
    g=doc.zoning['gbxml_geometry'];rooms=doc.thermal_zones or []
    issue=dict(element_id=None,code='gbxml_geometry_draft',message='Geometrie zón je převzatá z uzavřeného gbXML a připravená k prostorové kontrole; přiřazení konstrukcí, provozu a výpočtové přijetí tohoto importu nejsou dokončené.')
    return dict(valid=False,ready_for_calculation=False,errors=[issue],warnings=[dict(element_id=None,message=g['note'])],assumptions=['Původní scany, fotografie, vnější obálka a okolí jsou zachované. 3D prostory nejsou nahrazené hranoly; provoz ani materiály se z úspěšného importu neodvozují.'],rooms=len(rooms),openings=len(g['openings']),area_m2=round(sum(Polygon(r.polygon,r.holes).area for r in rooms),3),volume_m3=round(sum(r.volume_override_m3 for r in rooms),3),conditioned_area_m2=round(sum(Polygon(r.polygon,r.holes).area for r in rooms if r.thermal_role=='conditioned'),3),unconditioned_area_m2=round(sum(Polygon(r.polygon,r.holes).area for r in rooms if r.thermal_role=='unconditioned'),3),physical_integrity=dict(applicable=True,passed=g['closure']['closed'],scope='Source gbXML 3D shell topology, not measured source completeness',issues=[]),gbxml_closure=g['closure'])
