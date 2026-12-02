"""Deterministic boundary representation of logical zones made of prism cells.

A logical zone can have many floor/ceiling elevations. Its bounding Room is
never used as a physical solid. Shared panels are split in XY and Z before
pairing; panels inside one logical zone disappear, their opaque area becomes
internal mass. Original cells and openings remain immutable.
"""
import copy
import hashlib
import json
import math
import threading
from collections import OrderedDict
from collections import defaultdict
import numpy as np
from shapely.geometry import Polygon,Point,LineString,box
from .models import Room,Opening

VERSION='prismatic-cells-1'
TOL=2e-6


def enabled(doc):
    if ((doc.zoning or {}).get('optical_source_cells') is True or
            (doc.zoning or {}).get('composite_zones') or
            ((doc.reconstruction or {}).get('method')=='document-building' and doc.thermal_zones is not None)):
        return True
    # Existing uniform-height projects retain their original compiler/IDs.
    # A real side contact at different elevations/heights requires the exact
    # XY/Z panel compiler, independent of whether data came from a scan, IFC
    # or a traced drawing. A visual bounding box is never a physical cell.
    rooms=doc.thermal_zones if doc.thermal_zones is not None else doc.rooms
    for i,a in enumerate(rooms):
        for b in rooms[i+1:]:
            if abs(a.elevation-b.elevation)<TOL and abs(a.height-b.height)<TOL:continue
            if min(a.elevation+a.height,b.elevation+b.height)-max(a.elevation,b.elevation)<=TOL:continue
            if Polygon(a.polygon,a.holes).boundary.intersection(Polygon(b.polygon,b.holes).boundary).length>TOL:
                return True
    return False


def spatial_cells(doc):
    """Return exact cells and their logical owners; reject stale aggregate data."""
    from .geometry import area,room_volume
    logical=doc.thermal_zones if doc.thermal_zones is not None else doc.rooms
    groups={g['id']:g for g in (doc.zoning or {}).get('merge_groups',[])}
    base={r['id']:r for r in (doc.zoning or {}).get('base_zones',[])}
    cells=[];owners={}
    for zone in logical:
        ids=groups.get(zone.id,{}).get('member_ids')
        parts=[Room.model_validate(base[i]) for i in ids] if ids else [zone.model_copy(deep=True)]
        footprint=Polygon(zone.polygon,zone.holes)
        from shapely.ops import unary_union
        actual=unary_union([Polygon(r.polygon,r.holes) for r in parts])
        if footprint.symmetric_difference(actual).area>.00001 or abs(sum(room_volume(doc,r) for r in parts)-room_volume(doc,zone))>.0001:
            raise ValueError('Agregovaná zóna neodpovídá původním částem: '+zone.id)
        for part in parts:
            if part.id in owners:raise ValueError('Část je přiřazena více tepelným zónám: '+part.id)
            if part.thermal_role!=zone.thermal_role or part.air_changes_override!=zone.air_changes_override:raise ValueError('Rozporný tepelný režim složené zóny: '+zone.id)
            owners[part.id]=zone.id;cells.append(part)
    return cells,owners


def stamp(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def _tag(points):return stamp(sorted(tuple(round(float(v),6) for v in p) for p in points))[:16]


_compiled_cache=OrderedDict()
_compiled_lock=threading.RLock()

def compile_surfaces(doc):
    # Content-addressed geometry only, never revision/readiness flags. Deep
    # copies prevent downstream emitters from corrupting the shared result.
    payload=doc.model_dump(mode='json',include={'rooms','thermal_zones','zoning','reconstruction','plan_repair','thermal_roof'})
    if payload.get('thermal_roof') is not None:
        payload['thermal_roof'].pop('zone_meshes',None)
    key=stamp(payload)
    with _compiled_lock:
        if key not in _compiled_cache:
            _compiled_cache[key]=_compile_surfaces(doc)
            if len(_compiled_cache)>4:_compiled_cache.popitem(last=False)
        _compiled_cache.move_to_end(key)
        return copy.deepcopy(_compiled_cache[key])

def _compile_surfaces(doc):
    """Compile all exposed/pairable panels without changing any input node."""
    if not enabled(doc):raise ValueError('Tento kompilátor vyžaduje skutečné buňky složeného nebo výškově rozdílného modelu.')
    if doc.thermal_roof:
        from . import energy_roof_cells
        return energy_roof_cells.compile_surfaces(doc)
    from .geometry import wall_edges,partitioned_horizontal_faces,opening_vertices
    cells,owners=spatial_cells(doc);lookup={r.id:r for r in cells}
    vertices=np.array([p for r in cells for ring in [r.polygon,*r.holes] for p in ring],dtype=float)
    zlevels=sorted({round(float(z),9) for r in cells for z in [r.elevation,r.elevation+r.height]})
    faces=[];raw_groups=defaultdict(list);opening_audit=defaultdict(lambda:dict(source_area_m2=0.,exterior_area_m2=0.,interzone_area_m2=0.,within_zone_area_m2=0.))
    for room in cells:
        for o in room.openings:opening_audit[o.id]['source_area_m2']+=o.width*o.height
        for wall,(a,b) in enumerate(wall_edges(room)):
            a,b=np.array(a,dtype=float),np.array(b,dtype=float);length=np.linalg.norm(b-a)
            if length<TOL:raise ValueError('Nulová hrana buňky: '+room.id)
            axis=(b-a)/length;ts=(vertices-a)@axis;distance=np.linalg.norm(vertices-(a+ts[:,None]*axis),axis=1)
            cuts=sorted({0.,float(length),*[float(t) for t,d in zip(ts,distance) if TOL<t<length-TOL and d<TOL]})
            heights=[room.elevation,*[z for z in zlevels if room.elevation+TOL<z<room.elevation+room.height-TOL],room.elevation+room.height]
            for start,end in zip(cuts,cuts[1:]):
                if end-start<TOL:continue
                aa=a if start==0 else a+start*axis;bb=b if end==length else a+end*axis
                for low,high in zip(heights,heights[1:]):
                    vv=[[float(aa[0]),float(aa[1]),float(low)],[float(bb[0]),float(bb[1]),float(low)],[float(bb[0]),float(bb[1]),float(high)],[float(aa[0]),float(aa[1]),float(high)]]
                    key=_tag(vv);face=dict(key=key,id=room.id+'_panel_'+key,room=owners[room.id],source_cell=room.id,wall=wall,a=aa.tolist(),b=bb.tolist(),start=float(start),end=float(end),elevation=float(low),height=float(high-low),vertices=vv,adjacent=None,openings=[],opening_sources={},air_boundary=False)
                    line=LineString([aa,bb])
                    for gap in (doc.zoning or {}).get('base_virtual_boundaries',(doc.zoning or {}).get('virtual_boundaries',[])):
                        if gap.get('status')=='air' and (room.id in gap['zone_ids'] or owners[room.id] in gap['zone_ids']) and LineString(gap['points']).buffer(TOL).covers(line):face['air_boundary']=True
                    for o in room.openings:
                        if o.wall!=wall:continue
                        left,right=max(start,o.offset),min(end,o.offset+o.width)
                        bottom,top=max(low,room.elevation+o.sill),min(high,room.elevation+o.sill+o.height)
                        if right-left<TOL or top-bottom<TOL:continue
                        shape=[[*(a+left*axis),bottom],[*(a+right*axis),top]]
                        # Every clipped pane has a geometric, deterministic ID.
                        oid='opening_'+stamp(o.id)[:16]+'__'+_tag(shape)
                        face['openings'].append(Opening(id=oid,kind=o.kind,wall=wall,offset=float(left),width=float(right-left),height=float(top-bottom),sill=float(bottom-low)))
                        face['opening_sources'][oid]=o.id
                    raw_groups[key].append(face)
    internal_mass=[];removed_panels=0
    def rectangle(face,o):return box(o.offset-face['start'],o.sill,o.offset-face['start']+o.width,o.sill+o.height)
    from shapely.ops import unary_union
    for key,pair in sorted(raw_groups.items()):
        if len(pair)>2:raise ValueError('Nejednoznačný styk více buněk: '+key)
        if len(pair)==2:
            a,b=pair
            # Equal-facing panels indicate overlapping cells, not a shared wall.
            if np.dot(np.array(a['b'])-a['a'],np.array(b['b'])-b['a'])>0:raise ValueError('Překrývající se buňky na ploše: '+key)
            if a['room']==b['room']:
                removed_panels+=1
                holes=[rectangle(a,o) for o in a['openings']]
                for o in b['openings']:
                    q=rectangle(b,o);x0,y0,x1,y1=q.bounds;ll=a['end']-a['start'];holes.append(box(ll-x1,y0,ll-x0,y1))
                gross=(a['end']-a['start'])*a['height'];opaque=gross-(unary_union(holes).area if holes else 0.)
                if opaque>1e-8 and not (a['air_boundary'] or b['air_boundary']):internal_mass.append(dict(zone_id=a['room'],area_one_side_m2=float(opaque),member_ids=[a['source_cell'],b['source_cell']],panel_id=key))
                category='within_zone_area_m2'
            else:
                a['adjacent']=b['id'];b['adjacent']=a['id'];faces.extend(pair);category='interzone_area_m2'
        else:faces.extend(pair);category='exterior_area_m2'
        for face in pair:
            for o in face['openings']:opening_audit[face['opening_sources'][o.id]][category]+=o.width*o.height
    # Mirror a measured aperture only where a true interzone panel exists.
    by_id={f['id']:f for f in faces}
    for f in faces:
        if not f['adjacent']:continue
        peer=by_id[f['adjacent']]
        for o in list(f['openings']):
            center=np.mean(opening_vertices(f,o),axis=0)
            matches=[x for x in peer['openings'] if np.linalg.norm(np.mean(opening_vertices(peer,x),axis=0)-center)<TOL and abs(x.width-o.width)<TOL and abs(x.height-o.height)<TOL and x.kind==o.kind]
            if len(matches)>1:raise ValueError('Nejednoznačné párování otvoru: '+o.id)
            if not matches:
                direction=(np.array(peer['b'])-peer['a'])/(peer['end']-peer['start']);offset=peer['start']+float((center[:2]-peer['a'])@direction)-o.width/2
                mirror=Opening(id='paired_'+stamp(o.id)[:20],kind=o.kind,wall=peer['wall'],offset=max(0.,offset),width=o.width,height=o.height,sill=max(0.,float(center[2]-peer['elevation']-o.height/2)))
                peer['openings'].append(mirror);peer['opening_sources'][mirror.id]=f['opening_sources'][o.id]
    physical=doc.model_copy(deep=True);physical.thermal_zones=cells
    horizontals=partitioned_horizontal_faces(physical);h_by_id={f['id']:f for f in horizontals};result=[]
    for f in horizontals:
        source=f['room'];owner=owners[source]
        if f['adjacent'] and owners[h_by_id[f['adjacent']]['room']]==owner:continue
        result.append({**f,'source_cell':source,'room':owner})
    for oid,audit in opening_audit.items():
        residual=audit['source_area_m2']-sum(audit[k] for k in ['exterior_area_m2','interzone_area_m2','within_zone_area_m2'])
        if abs(residual)>1e-6:raise ValueError('Nesouhlasí zachování plochy otvoru: '+oid)
        audit['residual_m2']=round(residual,10)
    return dict(version=VERSION,walls=faces,horizontal=result,internal_mass=internal_mass,opening_audit=dict(opening_audit),removed_internal_panels=removed_panels,
                cells=[r.model_dump(mode='json') for r in cells],owners=owners)


def enclosure(doc,compiled=None):
    from .thermal_mesh import enclosure_audit,write_vertices,node_rings
    compiled=compiled or compile_surfaces(doc);surfaces={}
    for f in compiled['walls']:
        surface=dict(zone_name=f['room'],surface_type='Wall',outside_boundary_condition='Surface' if f['adjacent'] else 'Outdoors',outside_boundary_condition_object=f['adjacent']);write_vertices(surface,np.round(f['vertices'],6));surfaces[f['id']]=surface
    for f in compiled['horizontal']:
        surface=dict(zone_name=f['room'],surface_type=f['kind'],outside_boundary_condition=f['boundary'],outside_boundary_condition_object=f['adjacent']);write_vertices(surface,np.round(f['vertices'],6));surfaces[f['id']]=surface
    # Exactly the same micrometre serialization and conforming rings as the
    # production emitter, not an enlarged tolerance or omitted boundary face.
    node_rings(surfaces)
    audit=enclosure_audit({'BuildingSurface:Detailed':surfaces})
    audit['coordinate_serialization']=dict(decimals=6,max_rounding_per_axis_m=.0000005,production_emitter_matches=True)
    from .geometry import room_volume
    logical={r.id:r for r in doc.thermal_zones or doc.rooms}
    for zone in audit['zones']:
        expected=room_volume(doc,logical[zone['zone_id']]);zone['expected_air_volume_m3']=expected
        if doc.thermal_roof:
            from . import roof_geometry
            source_cells={row['id']:Room.model_validate(row) for row in compiled['cells']}
            expected=sum(roof_geometry.volume(r.model_copy(update={'volume_override_m3':None}),doc.thermal_roof)
                for ident,r in source_cells.items() if compiled['owners'][ident]==zone['zone_id'])
            zone['expected_analytical_volume_m3']=expected
        zone['volume_residual_m3']=zone['geometric_volume_m3']-expected
        if abs(zone['volume_residual_m3'])>max(.002,expected*1e-6):raise ValueError('Nesouhlasí objem uzavřené zóny: '+zone['zone_id'])
    return audit


def audit_apertures(model):
    """Independent metric containment/overlap audit, including edge-touching panes.

    EnergyPlus CHKSBS may warn for panes exactly touching a parent panel edge.
    Keep those diagnostics; distinguish zero-area edge contact from a real leak.
    No glazing, walls or coordinates are shrunk to suppress a warning.
    """
    from .thermal_mesh import vertices,vector_area
    surfaces=model['BuildingSurface:Detailed'];fen=model.get('FenestrationSurface:Detailed',{});by_parent=defaultdict(list);reports=[]
    for name,raw in fen.items():
        parent=surfaces[raw['building_surface_name']];base=vertices(parent)
        pane=np.array([[raw[f'vertex_{i}_{a}_coordinate'] for a in 'xyz'] for i in range(1,raw['number_of_vertices']+1)])
        normal=vector_area(base);normal/=np.linalg.norm(normal)
        axis=(base[1]-base[0]);axis/=np.linalg.norm(axis);up=np.cross(normal,axis)
        project=lambda vv:np.c_[(vv-base[0])@axis,(vv-base[0])@up]
        boundary=Polygon(project(base));shape=Polygon(project(pane))
        if not shape.is_valid or shape.area<1e-10 or max(abs((pane-base[0])@normal))>TOL:raise ValueError('Neplatná rovina nebo obrys otvoru: '+name)
        outside=shape.difference(boundary).area
        if outside>max(1e-7,shape.length*TOL) or np.dot(vector_area(pane),normal)<=0:raise ValueError('Otvor přesahuje rodičovskou stěnu nebo má chybnou orientaci: '+name)
        for other_name,other in by_parent[raw['building_surface_name']]:
            if shape.intersection(other).area>1e-6:raise ValueError('Překrývající se výplně: '+name+' / '+other_name)
        by_parent[raw['building_surface_name']].append((name,shape))
        peer=raw.get('outside_boundary_condition_object')
        if peer:
            opposite=fen.get(peer)
            if not opposite or opposite.get('outside_boundary_condition_object')!=name:raise ValueError('Nespárované protější výplně: '+name)
        reports.append(dict(opening_id=name,parent_id=raw['building_surface_name'],area_m2=float(shape.area),outside_parent_area_m2=float(outside),
                            touches_parent_edge=bool(shape.boundary.distance(boundary.boundary)<TOL)))
    return dict(openings=len(reports),touching_parent_edges=sum(r['touches_parent_edge'] for r in reports),
        max_outside_parent_area_m2=max((r['outside_parent_area_m2'] for r in reports),default=0),reports=reports,
        note='Exact geometric containment/overlap/orientation audit. Edge contact is retained without shrinking glazing; native EnergyPlus warnings remain in diagnostics.')
