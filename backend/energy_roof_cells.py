"""Exact vertical-wall arrangement for cells under a piecewise planar roof.

Only the newly selected compound/nonuniform roof branch uses this compiler.
Every side contact is the actual intersection of source wall polygons in a
common station/Z plane. Opposite faces are emitted from the same polygon;
original apertures are clipped, not shifted or resized to make them fit.
"""
from collections import defaultdict
import math
import numpy as np
from shapely.geometry import Polygon,LineString,box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union,polygonize
from .models import Opening

VERSION='piecewise-roof-cells-1'
TOL=2e-6


def compile_surfaces(doc):
    from . import energy_surfaces as common,roof_geometry as roof
    from .geometry import wall_edges,convex_patches,partitioned_horizontal_faces
    cells,owners=common.spatial_cells(doc)
    physical=doc.model_copy(deep=True);physical.thermal_zones=cells
    physical.zoning={**(physical.zoning or {}),'exact_roof_contact_cells':True}
    vertices=np.array([p for room in cells for ring in [room.polygon,*room.holes] for p in ring],float)
    columns=defaultdict(list)
    audit=defaultdict(lambda:dict(source_area_m2=0.,exterior_area_m2=0.,interzone_area_m2=0.,within_zone_area_m2=0.))
    for room in cells:
        for pane in room.openings:audit[pane.id]['source_area_m2']+=pane.width*pane.height
        for wall,(a,b) in enumerate(wall_edges(room)):
            a,b=np.asarray(a,float),np.asarray(b,float);length=float(np.linalg.norm(b-a));axis=(b-a)/length
            ts=(vertices-a)@axis;dist=np.linalg.norm(vertices-(a+ts[:,None]*axis),axis=1)
            cuts=sorted({0.,length,*[float(t) for t,d in zip(ts,dist) if TOL<t<length-TOL and d<TOL]})
            for start,end in zip(cuts,cuts[1:]):
                if end-start<TOL:continue
                aa=a+start*axis;bb=a+end*axis
                lo,hi=sorted([tuple(aa),tuple(bb)]);origin=np.array(lo);direction=(np.array(hi)-origin)/(end-start)
                base=dict(room=room.id,a=aa.tolist(),b=bb.tolist(),start=float(start),end=float(end),
                    elevation=room.elevation,height=room.height,wall=wall)
                shape=roof.wall_vertices(physical,base)
                polygon=Polygon([(float((np.array(v[:2])-origin)@direction),float(v[2])) for v in shape])
                if not polygon.is_valid or polygon.area<=1e-9:
                    raise ValueError('Neplatná stěna pod skutečným střešním profilem: '+room.id)
                if roof.applies(doc.thermal_roof,room) and min(roof.height(doc.thermal_roof,v[:2],not room.roof_uncapped) for v in shape)<room.elevation-TOL:
                    raise ValueError('Střecha protíná podlahu buňky: '+room.id)
                panes=[]
                for pane in room.openings:
                    if pane.wall!=wall:continue
                    left=a+pane.offset*axis;right=left+pane.width*axis
                    p0=float((left-origin)@direction);p1=float((right-origin)@direction)
                    panes.append((pane,box(min(p0,p1),room.elevation+pane.sill,
                        max(p0,p1),room.elevation+pane.sill+pane.height)))
                line=LineString([aa,bb]);air=any(gap.get('status')=='air' and
                    (room.id in gap['zone_ids'] or owners[room.id] in gap['zone_ids']) and
                    LineString(gap['points']).buffer(TOL).covers(line)
                    for gap in (doc.zoning or {}).get('base_virtual_boundaries',(doc.zoning or {}).get('virtual_boundaries',[])))
                columns[common._tag([lo,hi])].append(dict(base=base,cell=room,polygon=polygon,panes=panes,
                    origin=origin,direction=direction,positive=bool(np.dot(axis,direction)>0),air=air))

    faces=[];internal_mass=[];removed=0

    def pane_patches(shape):
        from shapely import constrained_delaunay_triangles
        for patch in convex_patches(shape):
            # EnergyPlus accepts triangular/quadrilateral fenestration only.
            # Decompose a five-sided physical clip without changing its area
            # or inventing a new frame around the numerical subdivisions.
            if len(patch.exterior.coords)-1<=4:yield patch
            else:yield from constrained_delaunay_triangles(patch).geoms

    def face_from(part,source,key):
        coords=list(orient(part,sign=1).exterior.coords)[:-1]
        if not source['positive']:coords=list(reversed(coords))
        origin=source['origin'];direction=source['direction'];cell=source['cell']
        vv=[[*(origin+x*direction).tolist(),float(z)] for x,z in coords]
        minx,minz,maxx,maxz=part.bounds
        aa=origin+(minx if source['positive'] else maxx)*direction
        bb=origin+(maxx if source['positive'] else minx)*direction
        edge_a=np.asarray(wall_edges(cell)[source['base']['wall']][0],float)
        start=float(np.linalg.norm(aa-edge_a));end=start+maxx-minx
        return dict(key=key,id=cell.id+'_panel_'+key,room=owners[cell.id],source_cell=cell.id,
            wall=source['base']['wall'],a=aa.tolist(),b=bb.tolist(),start=start,end=end,
            elevation=float(minz),height=float(maxz-minz),vertices=vv,adjacent=None,
            openings=[],opening_sources={},opening_vertices_by_id={},air_boundary=source['air'])

    def add_pane(face,source,pane,shape,*,mirror=False):
        coords=list(orient(shape,sign=1).exterior.coords)[:-1]
        if not source['positive']:coords=list(reversed(coords))
        vv=[[*(source['origin']+x*source['direction']).tolist(),float(z)] for x,z in coords]
        ident=('paired_' if mirror else 'opening_')+common.stamp(pane.id)[:16]+'__'+common._tag(vv)
        local=[float((np.array(v[:2])-face['a'])@((np.array(face['b'])-face['a'])/(face['end']-face['start']))) for v in vv]
        low=min(v[2] for v in vv);high=max(v[2] for v in vv)
        item=Opening(id=ident,kind=pane.kind,wall=face['wall'],offset=max(0.,face['start']+min(local)),
            width=max(local)-min(local),height=high-low,sill=max(0.,low-face['elevation']))
        face['openings'].append(item);face['opening_sources'][ident]=pane.id
        face['opening_vertices_by_id'][ident]=vv

    for _,sources in sorted(columns.items()):
        arrangement=polygonize(unary_union([x['polygon'].boundary for x in sources]))
        for region in sorted(arrangement,key=lambda p:(p.bounds,p.wkb_hex)):
            active=[s for s in sources if s['polygon'].covers(region.representative_point())]
            if not active:continue
            if len(active)>2 or len(active)==2 and active[0]['positive']==active[1]['positive']:
                raise ValueError('Nejednoznačný nebo překrývající se styk střešních buněk.')
            # One common triangulation/convex decomposition is shared by all
            # owners; they never independently round/intersect the interface.
            for part in convex_patches(region):
                source=active[0]
                points=[[*(source['origin']+x*source['direction']).tolist(),z] for x,z in list(part.exterior.coords)[:-1]]
                key=common._tag(points);pair=[face_from(part,s,key) for s in active]
                within=len(active)==2 and pair[0]['room']==pair[1]['room']
                category='within_zone_area_m2' if within else 'interzone_area_m2' if len(active)==2 else 'exterior_area_m2'
                holes=[]
                for s,f in zip(active,pair):
                    for pane,rectangle in s['panes']:
                        clipped=part.intersection(rectangle)
                        if clipped.area<=1e-9:continue
                        holes.append(clipped);audit[pane.id][category]+=float(clipped.area)
                        if not within:
                            for fragment in pane_patches(clipped):add_pane(f,s,pane,fragment)
                if within:
                    removed+=1
                    opaque=part.area-(unary_union(holes).area if holes else 0.)
                    if opaque>1e-8 and not any(f['air_boundary'] for f in pair):
                        internal_mass.append(dict(zone_id=pair[0]['room'],area_one_side_m2=float(opaque),
                            member_ids=[s['cell'].id for s in active],panel_id=key))
                    continue
                if len(pair)==2:
                    a,b=pair;a['adjacent']=b['id'];b['adjacent']=a['id']
                    for index in (0,1):
                        f,peer=pair[index],pair[1-index];source=active[1-index]
                        for pane in list(f['openings']):
                            vv=f['opening_vertices_by_id'][pane.id]
                            shape=Polygon([(float((np.array(v[:2])-source['origin'])@source['direction']),v[2]) for v in vv])
                            matches=[]
                            for other in peer['openings']:
                                pp=Polygon([(float((np.array(v[:2])-source['origin'])@source['direction']),v[2])
                                    for v in peer['opening_vertices_by_id'][other.id]])
                                if shape.symmetric_difference(pp).area<1e-8 and pane.kind==other.kind:matches.append(other)
                                elif shape.intersection(pp).area>1e-8:
                                    raise ValueError('Rozporné výplně na protějších lících střešního kontaktu.')
                            if len(matches)>1:raise ValueError('Duplicitní protější výplně střešního kontaktu.')
                            if not matches:
                                original=pane.model_copy(update={'id':f['opening_sources'][pane.id]})
                                add_pane(peer,source,original,shape,mirror=True)
                faces.extend(pair)
    horizontals=partitioned_horizontal_faces(physical);h_by_id={f['id']:f for f in horizontals}
    result=[]
    for face in horizontals:
        source=face['room'];owner=owners[source]
        if face['adjacent'] and owners[h_by_id[face['adjacent']]['room']]==owner:continue
        result.append({**face,'source_cell':source,'room':owner})
    for ident,row in audit.items():
        residual=row['source_area_m2']-math.fsum(row[k] for k in ['exterior_area_m2','interzone_area_m2','within_zone_area_m2'])
        if abs(residual)>1e-6:raise ValueError('Nesouhlasí zachování původního otvoru pod střechou: '+ident)
        row['residual_m2']=float(residual)
    return dict(version=VERSION,walls=faces,horizontal=result,internal_mass=internal_mass,opening_audit=dict(audit),
        removed_internal_panels=removed,cells=[r.model_dump(mode='json') for r in cells],owners=owners)
