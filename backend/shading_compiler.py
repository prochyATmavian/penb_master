"""Exact coplanar union of a triangulated context, without scene simplification.

Only adjacent, coplanar faces of the SAME object and transmittance are merged.
Convex pieces retain the original occluder union; no mesh decimation, opaque
canopy replacement, radius cut or terrain flattening is performed.
"""
import hashlib,json,re
from collections import defaultdict
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
from shapely import constrained_delaunay_triangles

VERSION='coplanar-context-1'
TOL=1e-7


def diagnostic_audit(model,diagnostics,receiver_ids_verified=False):
    """Gate actual receiver failures; detached flux is unused in FullExterior.

    Context still casts on EVERY thermal surface. Never waive a thermal or
    unidentified receiver, reflections, collectors or PV. Retain all warnings.
    """
    cap=r'Too many (?:figures|vertices).*?(?:shadow|overlap)|(?:shadow|overlap).*?Too many (?:figures|vertices)'
    mode=next(iter(model.get('Building',{}).values()),{}).get('solar_distribution')
    unused=receiver_ids_verified and mode=='FullExterior' and not any(k.startswith(('SolarCollector:','Generator:','Daylighting','ShadingProperty:Reflectance')) for k in model)
    names={name.casefold() for k,v in model.items() if k in ('Shading:Building:Detailed','Shading:Site:Detailed') for name in v}
    critical=[];waived=[]
    for block in re.split(r'\*\*\s+Warning\s+\*\*',diagnostics,flags=re.I)[1:]:
        if not re.match(r'\s*(?:DeterminePolygonOverlap:\s*)?Too many (?:figures|vertices)',block,re.I):continue
        receivers=re.findall(r'Figure being Overlapped=(.*?), Surface Class=\[([^\]]+)\]',block)
        only_unused=unused and receivers and all(cls.startswith('Detached Shading:') and name.casefold().removeprefix('mir-') in names for name,cls in receivers)
        (waived if only_unused else critical).append(block[:300])
    if re.search(cap,diagnostics,re.I) and not critical and not waived:critical.append('Unclassified shadow overlap capacity diagnostic')
    return dict(thermal_receivers_valid=not critical,receiver_ids_verified=receiver_ids_verified,critical_groups=len(critical),unused_context_receiver_groups=len(waived),
        critical_examples=critical[:10],context_receiving_flux_used=not unused,
        interpretation='All thermal receivers must pass. Only explicitly identified detached context receiving-flux warnings may be retained without invalidating FullExterior energy; context casting on the building remains mandatory. No reflections/collectors/PV allowed for that exception.')


def _hash(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _vertices(raw):return np.array([[p['vertex_'+a+'_coordinate'] for a in 'xyz'] for p in raw['vertices']],float)


def _normal(v):
    n=np.sum(np.cross(v,np.roll(v,-1,axis=0)),axis=0)/2
    return n/np.linalg.norm(n)


def convex_parts(poly):
    if not poly.interiors and poly.convex_hull.area-poly.area<1e-9:return [poly]
    pieces={i:p for i,p in enumerate(constrained_delaunay_triangles(poly).geoms)}
    while True:
        edges=defaultdict(set)
        for i,p in pieces.items():
            ring=list(p.exterior.coords)[:-1]
            for a,b in zip(ring,ring[1:]+ring[:1]):edges[tuple(sorted((tuple(round(x,8) for x in a),tuple(round(x,8) for x in b))))].add(i)
        pairs=sorted({tuple(sorted(ids)) for ids in edges.values() if len(ids)==2})
        for a,b in pairs:
            merged=pieces[a].union(pieces[b])
            if merged.geom_type=='Polygon' and not merged.interiors and merged.convex_hull.area-merged.area<1e-9:
                pieces[a]=merged;del pieces[b];break
        else:return list(pieces.values())


def compile_context(model):
    """Return reproducible union/area/plane audit and update solver shading only."""
    reports=[];before_count=after_count=0
    for kind in ['Shading:Building:Detailed','Shading:Site:Detailed']:
        raw_surfaces=model.get(kind,{})
        if not raw_surfaces:continue
        groups=defaultdict(list)
        for name,raw in sorted(raw_surfaces.items()):
            v=_vertices(raw);n=_normal(v);part=name.rsplit('-',1)[0]
            key=(part,raw.get('transmittance_schedule_name',''),*np.round(n,8),round(float(n@v[0]),6))
            groups[key].append((name,raw,v,n))
        emitted={}
        for key,items in sorted(groups.items()):
            before_count+=len(items)
            if len(items)==1:
                name,raw,_,_=items[0];emitted[name]=raw;continue
            origin=items[0][2][0];normal=items[0][3];u=items[0][2][1]-origin;u/=np.linalg.norm(u);up=np.cross(normal,u)
            if any(np.max(np.abs((v-origin)@normal))>TOL for _,_,v,_ in items):
                for name,raw,_,_ in items:emitted[name]=raw
                continue
            project=lambda v:np.c_[(v-origin)@u,(v-origin)@up]
            polygons=[Polygon(project(v)) for _,_,v,_ in items]
            if any(not p.is_valid for p in polygons):raise ValueError('Neplatná kontextová plocha při slučování: '+items[0][0])
            union=unary_union(polygons);regions=list(union.geoms) if hasattr(union,'geoms') else [union]
            patches=[p for region in regions if region.area>1e-10 for p in convex_parts(region) if p.area>1e-10]
            residual=union.symmetric_difference(unary_union(patches)).area
            if residual>1e-7 or abs(sum(p.area for p in patches)-union.area)>1e-7:raise ValueError('Optimalizace změnila stínicí geometrii: '+items[0][0])
            # Exact coplanar triangle union is normally a rectangle. Retain all
            # boundary nodes; EnergyPlus can discard redundant collinear points.
            children=[];emitted_polygons=[]
            for patch in sorted(patches,key=lambda p:p.wkb_hex):
                coords=np.array(patch.exterior.coords[:-1]);v=origin+coords[:,:1]*u+coords[:,1:]*up
                if np.dot(_normal(v),normal)<0:v=v[::-1]
                # GEOS can retain machine-precision duplicate/collinear nodes.
                # Remove redundant nodes only; do not alter an actual corner.
                ring=list(v)
                while len(ring)>3:
                    redundant=None
                    for i,q in enumerate(ring):
                        a,b=ring[i-1],ring[(i+1)%len(ring)];delta=b-a;ll=float(delta@delta)
                        if np.linalg.norm(q-a)<1e-8:redundant=i;break
                        if ll>1e-16:
                            t=float((q-a)@delta/ll)
                            if -1e-10<=t<=1+1e-10 and np.linalg.norm(q-(a+t*delta))<1e-8:redundant=i;break
                    if redundant is None:break
                    ring.pop(redundant)
                v=np.asarray(ring)
                tag=_hash(np.round(v,9).tolist())[:16];name=key[0]+'-coplanar-'+tag
                raw={**items[0][1],'number_of_vertices':len(v),'vertices':[{'vertex_'+a+'_coordinate':float(q) for a,q in zip('xyz',point)} for point in v]}
                emitted[name]=raw;children.append(name);emitted_polygons.append(Polygon(project(v)))
            residual=union.symmetric_difference(unary_union(emitted_polygons)).area
            if residual>max(1e-7,union.length*TOL) or union.hausdorff_distance(unary_union(emitted_polygons))>TOL:
                # Keep the exact original facets if a numerical overlay cannot
                # certify the merge. Never relax geometry to obtain fewer faces.
                for name in children:del emitted[name]
                children=[]
                for name,raw,_,_ in items:emitted[name]=raw;children.append(name)
                reports.append(dict(object_id=key[0],source_faces=children,output_faces=children,fallback='Original facets retained: merge coverage not certified.',union_residual_m2=0.,source_union_area_m2=float(union.area),max_plane_residual_m=0.))
                continue
            reports.append(dict(object_id=key[0],transmittance_schedule=key[1],source_faces=[i[0] for i in items],output_faces=children,
                source_union_area_m2=float(union.area),union_residual_m2=float(residual),max_plane_residual_m=float(max(np.max(np.abs((v-origin)@normal)) for _,_,v,_ in items))))
        model[kind]=emitted;after_count+=len(emitted)
    return dict(version=VERSION,input_faces=before_count,output_faces=after_count,removed_by_union=before_count-after_count,
                groups=reports,max_union_residual_m2=max((r['union_residual_m2'] for r in reports),default=0.),
                note='Only coplanar same-object/same-transmittance triangle unions. Original scene, terrain, neighbors and seasonal canopy schedules are retained.')


def orient_for_receivers(model):
    """Remove redundant mirror sides by a half-space proof for ALL receivers.

    A shadow ray from a receiver must cross the caster plane toward the sun.
    EnergyPlus casts from back-facing polygons (SHDGSS skips positive solar
    cosine). If every thermal vertex is on one side, point the normal toward
    that side. Keep BOTH sides if this cannot be
    proved. No vertex, schedule or occluding polygon is removed. Incident
    radiation on detached context itself is unused in FullExterior (no
    reflections); this optimization is forbidden for other solar modes.
    """
    if model['Building']['building']['solar_distribution']!='FullExterior':
        return dict(applied=False,reason='Receiver proof requires FullExterior without context reflections.')
    points=[_vertices(s) for s in model['BuildingSurface:Detailed'].values()]
    for s in model.get('FenestrationSurface:Detailed',{}).values():
        points.append(np.array([[s[f'vertex_{i}_{a}_coordinate'] for a in 'xyz'] for i in range(1,s['number_of_vertices']+1)]))
    receivers=np.vstack(points)
    directed=ambiguous=0;flipped=0
    for kind in ['Shading:Building:Detailed','Shading:Site:Detailed']:
        if kind not in model:continue
        emitted={}
        for name,raw in model[kind].items():
            v=_vertices(raw);n=_normal(v);d=(receivers-v[0])@n
            if d.max()<-TOL:
                v=v[::-1];flipped+=1;directed+=1
            elif d.min()>TOL:directed+=1
            else:
                # Retain explicit opposite side; native mirroring is global.
                emitted[name+'-receiver-opposite']={**raw,'vertices':list(reversed(raw['vertices']))};ambiguous+=1
            emitted[name]={**raw,'vertices':[{'vertex_'+a+'_coordinate':float(q) for a,q in zip('xyz',point)} for point in v]}
        model[kind]=emitted
    diagnostics=model.setdefault('Output:Diagnostics',{}).setdefault('geometry',{}).setdefault('diagnostics',[])
    if not any(x['key']=='DoNotMirrorDetachedShading' for x in diagnostics):diagnostics.append({'key':'DoNotMirrorDetachedShading'})
    return dict(applied=True,version='receiver-halfspace-1',proven_single_sided=directed,explicit_two_sided=ambiguous,
                flipped=flipped,receiver_vertices=len(receivers),tolerance_m=TOL,
                context_receiving_flux_used=False,scope='FullExterior without reflections; all thermal receivers retained. Same polygon coordinates and seasonal schedules.')
