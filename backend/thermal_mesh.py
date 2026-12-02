"""Conforming EnergyPlus mesh, with bounded contractions of scan overlay residues.

All incident faces share one node table. Contracting a numerical sliver changes
its neighbours too; no positive-area face is simply omitted. Windows and their
parent panels are locked. The original scans and visual building are untouched.
"""
import copy
import hashlib
from collections import Counter,defaultdict
import numpy as np
from shapely import constrained_delaunay_triangles
from shapely.geometry import Polygon,Point,box
from shapely.ops import unary_union

TOLERANCE=.011
MAX_MOVE=.02
AXES=['vertex_x_coordinate','vertex_y_coordinate','vertex_z_coordinate']


def vertices(surface):return np.array([[v[a] for a in AXES] for v in surface['vertices']],dtype=float)
def vector_area(v):return np.sum(np.cross(v,np.roll(v,-1,axis=0)),axis=0)/2

def write_vertices(surface,v):surface['vertices']=[dict(zip(AXES,map(float,q))) for q in v]
def key(v):return tuple(sorted(tuple(np.round(q,6)) for q in v))
def suffix(v):return hashlib.sha256(repr(key(v)).encode()).hexdigest()[:12]


def node_rings(surfaces,tolerance=2e-6):
    points=np.array(sorted({tuple(q) for s in surfaces.values() for q in vertices(s)}))
    for raw in surfaces.values():
        v=vertices(raw);ring=[]
        for a,b in zip(v,np.roll(v,-1,axis=0)):
            u=b-a;ll=np.dot(u,u)
            if ll<1e-16:continue
            ts=(points-a)@u/ll;distance=np.linalg.norm(points-(a+ts[:,None]*u),axis=1)
            cuts=[a]+[q for q,t,d in zip(points,ts,distance) if 1e-7<t<1-1e-7 and d<tolerance]
            ring.extend(sorted(cuts,key=lambda q:np.dot(q-a,u)))
        write_vertices(raw,ring)


def protect_openings(model):
    """Reserve planar panels around internal doors before contracting boundaries.

    Build each interzone partition once, then reverse it for its other side.
    Different triangulations of two independently projected faces are unsafe.
    """
    surfaces=model['BuildingSurface:Detailed'];fen=model['FenestrationSurface:Detailed'];seen=set();children={}
    for name,raw in list(surfaces.items()):
        if name in seen:continue
        openings=[o for o in fen.values() if o['building_surface_name']==name]
        if not openings or raw['outside_boundary_condition']!='Surface':continue
        peer=raw['outside_boundary_condition_object'];seen.update([name,peer]);peer_raw=surfaces[peer]
        v=vertices(raw);a=v[0];u=v[1]-a;u/=np.linalg.norm(u);n=vector_area(v);n/=np.linalg.norm(n);up=np.cross(n,u)
        project=lambda q:np.c_[(q-a)@u,(q-a)@up]
        polygon=Polygon(project(v));groups=[]
        for opening in openings:
            q=np.array([[opening[f'vertex_{i}_{ax}_coordinate'] for ax in 'xyz'] for i in range(1,opening['number_of_vertices']+1)])
            lo,hi=project(q).min(axis=0),project(q).max(axis=0)
            rect=box(lo[0]-.02,lo[1]-.02,hi[0]+.02,hi[1]+.02).intersection(polygon)
            items=[opening]
            for i in reversed([i for i,(shape,_) in enumerate(groups) if shape.intersection(rect).area>1e-8]):
                shape,old=groups.pop(i);rect=rect.union(shape).convex_hull;items.extend(old)
            if not polygon.buffer(2e-6).covers(rect):raise ValueError('Panel výplně překračuje stěnu: '+name)
            groups.append((rect,items))
        rest=polygon.difference(unary_union([q for q,_ in groups]))
        patches=groups+[(q,[]) for q in constrained_delaunay_triangles(rest).geoms]
        for patch,items in patches:
            coords=np.array(patch.exterior.coords[:-1]);q=np.round(a+coords[:,:1]*u+coords[:,1:]*up,6)
            if np.dot(vector_area(q),n)<0:q=q[::-1]
            tag=suffix(q);own=name+'_panel_'+tag;other=peer+'_panel_'+tag
            children[own]={**raw,'outside_boundary_condition_object':other};write_vertices(children[own],q)
            children[other]={**peer_raw,'outside_boundary_condition_object':own};write_vertices(children[other],q[::-1])
            for opening in items:opening['building_surface_name']=own
            for opening in fen.values():
                if opening['building_surface_name']!=peer:continue
                center=np.array([[opening[f'vertex_{i}_{ax}_coordinate'] for ax in 'xyz'] for i in range(1,opening['number_of_vertices']+1)]).mean(axis=0)
                if patch.buffer(1e-5).contains(Point(project(np.array([center]))[0])):opening['building_surface_name']=other
        del surfaces[name];del surfaces[peer]
    surfaces.update(children)


def compile_mesh(model):
    surfaces=model['BuildingSurface:Detailed'];original_fen=copy.deepcopy(model['FenestrationSurface:Detailed'])
    protect_openings(model)
    seen=set()
    for name,raw in surfaces.items():
        if raw['outside_boundary_condition']!='Surface' or name in seen:continue
        peer=raw['outside_boundary_condition_object']
        a,b=vertices(raw),vertices(surfaces[peer])
        # Vertex counts may differ by collinear nodes. Reject real disagreements.
        if max(min(np.linalg.norm(q-b,axis=1)) for q in a)>.002:raise ValueError('Protější plochy nemají shodnou geometrii: '+name)
        surfaces[peer]['vertices']=copy.deepcopy(list(reversed(raw['vertices'])));seen.update([name,peer])
    node_rings(surfaces)
    points=np.array(sorted({tuple(q) for raw in surfaces.values() for q in vertices(raw)}));parent=list(range(len(points)))
    weights=Counter(tuple(q) for raw in surfaces.values() for q in vertices(raw))
    owner_names={f['building_surface_name'] for f in model['FenestrationSurface:Detailed'].values()}
    locked={tuple(q) for name in owner_names for q in vertices(surfaces[name])}
    for q in locked:weights[q]+=10000
    def root(i):
        while parent[i]!=i:i=parent[i]
        return i
    pairs=[(i,j) for i,q in enumerate(points) for j in np.flatnonzero(np.max(abs(points-q),axis=1)<TOLERANCE) if j>i]
    for i,j in sorted(pairs,key=lambda q:np.linalg.norm(points[q[0]]-points[q[1]])):
        a,b=root(i),root(j)
        if a==b:continue
        if tuple(points[a]) in locked and tuple(points[b]) in locked and np.linalg.norm(points[a]-points[b])>2e-6:
            raise ValueError('Dva chráněné panely výplní jsou příliš blízko; nelze je automaticky sloučit.')
        if weights[tuple(points[a])]<weights[tuple(points[b])]:a,b=b,a
        if max(np.linalg.norm(points[k]-points[a]) for k in range(len(points)) if root(k) in [a,b])>MAX_MOVE:raise ValueError('Oprava uzlů by překročila 2 cm.')
        parent[b]=a
    mapping={tuple(q):points[root(i)] for i,q in enumerate(points)};tracking={q:v.copy() for q,v in mapping.items()};removed=[];projections=[]
    def replace(updates):
        for name,raw in list(surfaces.items()):
            ring=[]
            for q in vertices(raw):
                qq=updates.get(tuple(q),q)
                if not ring or np.linalg.norm(qq-ring[-1])>1e-8:ring.append(qq)
            if len(ring)>1 and np.linalg.norm(ring[0]-ring[-1])<1e-8:ring.pop()
            v=np.array(ring)
            if len(v)<3 or np.linalg.norm(vector_area(v))<1e-8:
                if name in owner_names:raise ValueError('Oprava by odstranila panel výplně: '+name)
                removed.append(name);del surfaces[name]
            else:write_vertices(raw,v)
    replace(mapping)
    # Collapse a narrow overlay triangle by projecting one UNLOCKED node onto
    # its opposite edge. Sequential contractions avoid conflicting proposals.
    for iteration in range(1000):
        proposal=None
        for name,raw in surfaces.items():
            v=vertices(raw)
            if len(v)!=3:continue
            options=[]
            for i,q in enumerate(v):
                if tuple(q) in locked:continue
                a,b=v[(i+1)%3],v[(i+2)%3];u=b-a;ll=np.dot(u,u)
                if ll<1e-12:continue
                t=np.dot(q-a,u)/ll;target=a+t*u;distance=np.linalg.norm(target-q)
                tolerance=.02 if np.linalg.norm(vector_area(v))<.001 else .01
                if 0<t<1 and distance<tolerance:options.append((distance,tuple(q),target))
            if options:proposal=min(options,key=lambda x:x[0]);break
        if proposal is None:break
        distance,q,target=proposal
        for original,current in tracking.items():
            if np.linalg.norm(current-q)<1e-9:
                if np.linalg.norm(target-original)>MAX_MOVE:raise ValueError('Celkový posun uzlu by překročil 2 cm.')
                tracking[original]=target.copy()
        projections.append(dict(from_point=list(q),to_point=target.tolist(),distance_m=float(distance)))
        replace({q:target})
    else:raise ValueError('Oprava úzkých ploch nekonvergovala.')
    # Contractions put formerly offset points onto other edges. Re-node BEFORE
    # tessellation; otherwise a geometrically closed shell has T junctions.
    node_rings(surfaces)
    replacements={};zone_lookup={name:raw['zone_name'] for name,raw in surfaces.items()}
    for name,raw in list(surfaces.items()):
        v=vertices(raw);normal=vector_area(v);normal/=np.linalg.norm(normal);axis=np.eye(3)[np.argmin(abs(normal))];u=np.cross(normal,axis);u/=np.linalg.norm(u);up=np.cross(normal,u)
        xy=np.c_[v@u,v@up];polygon=Polygon(xy)
        if not polygon.is_valid:raise ValueError('Oprava vytvořila křížící se plochu: '+name)
        plane_error=max(abs((v-v[0])@normal))
        if name in owner_names:
            if plane_error>2e-6:raise ValueError('Oprava by zkroutila panel výplně: '+name)
            ring=list(v)
            while len(ring)>3:
                remove=None
                for i,q in enumerate(ring):
                    a,b=ring[i-1],ring[(i+1)%len(ring)];line=b-a;t=np.dot(q-a,line)/np.dot(line,line)
                    if 0<t<1 and np.linalg.norm(q-(a+t*line))<1e-6:remove=i;break
                if remove is None:break
                ring.pop(remove)
            write_vertices(raw,ring);continue
        if len(v)==3:continue
        if polygon.convex_hull.area-polygon.area<1e-8 and polygon.area/polygon.length>.025:
            origin=np.array(sorted(map(tuple,v))).mean(axis=0)
            centroid=np.array(polygon.centroid.coords[0])
            center=np.round(origin+u*(centroid[0]-origin@u)+up*(centroid[1]-origin@up),6)
            triangles=[np.array([center,a,b]) for a,b in zip(v,np.roll(v,-1,axis=0))]
        else:
            # Triangulate in a stable projection but retain every original 3D
            # boundary node. Each resulting triangle is exactly planar.
            triangles=[np.array([v[np.argmin(np.linalg.norm(xy-pt,axis=1))] for pt in list(t.exterior.coords)[:-1]]) for t in constrained_delaunay_triangles(polygon).geoms]
        for triangle in triangles:
            if np.dot(vector_area(triangle),normal)<0:triangle=triangle[::-1]
            child=name+'_facet_'+suffix(triangle);replacements[child]={**raw};write_vertices(replacements[child],triangle)
        del surfaces[name]
    surfaces.update(replacements)
    merged=merge_small_facets(surfaces,zone_lookup,owner_names)
    # A triangulation ear can remain just above EnergyPlus's 1 cm vertex
    # tolerance. Contract its shortest EDGE onto an existing node (not a new
    # projection point that could create another almost-coincident vertex).
    for iteration in range(100):
        contraction=None
        for name,raw in surfaces.items():
            v=vertices(raw)
            if len(v)!=3 or np.linalg.norm(vector_area(v))>=.001:continue
            options=[]
            for i,a in enumerate(v):
                if tuple(a) in locked:continue
                for b in v[i+1:]:
                    distance=np.linalg.norm(b-a)
                    if distance>=MAX_MOVE:continue
                    if any(np.linalg.norm(b-original)>MAX_MOVE for original,current in tracking.items() if np.linalg.norm(current-a)<1e-8):continue
                    options.append((distance,tuple(a),b))
            if options:contraction=min(options,key=lambda x:x[0]);break
        if contraction is None:break
        distance,q,target=contraction
        for original,current in tracking.items():
            if np.linalg.norm(current-q)<1e-8:tracking[original]=target.copy()
        projections.append(dict(kind='short-triangulation-edge',from_point=list(q),to_point=target.tolist(),distance_m=float(distance)))
        replace({q:target})
    else:raise ValueError('Oprava drobných výpočetních hran nekonvergovala.')
    # Pair exact facets by geometry and zone. Never accept a dangling reference.
    groups=defaultdict(list)
    for name,raw in surfaces.items():
        if raw['outside_boundary_condition']=='Surface':groups[key(vertices(raw))].append(name)
    for names in groups.values():
        if len(names)!=2:raise ValueError('Protější výpočetní plochy se neshodují: '+', '.join(names))
        a,b=names;surfaces[a]['outside_boundary_condition_object']=b;surfaces[b]['outside_boundary_condition_object']=a
        if surfaces[a]['zone_name']==surfaces[b]['zone_name']:raise ValueError('Výpočetní plocha odkazuje do vlastní zóny.')
    for name,old in original_fen.items():
        new=model['FenestrationSurface:Detailed'][name]
        if {k:v for k,v in old.items() if k!='building_surface_name'}!={k:v for k,v in new.items() if k!='building_surface_name'}:raise ValueError('Oprava změnila rozměry výplně: '+name)
    maximum=max([np.linalg.norm(target-original) for original,target in tracking.items()]+[0.])
    return dict(version=2,tolerance_m=TOLERANCE,max_node_displacement_m=float(maximum),collapsed_zero_area_faces=removed,node_projections=projections,merged_small_facets=merged,
                note='Shared node contractions and conforming facets; no positive-area surface is omitted. Source scans, roof profile and fenestration dimensions preserved. Maximum cumulative node displacement is 2 cm.')


def merge_small_facets(surfaces,zone_lookup,protected):
    """Merge only exactly coplanar convex neighbours, preserving boundary nodes.

    A shared interface is merged on BOTH sides in the same operation. Ground,
    outside, solid and air interfaces are never merged across their conditions.
    """
    merged=[]
    def family(raw):return (raw['zone_name'],raw['construction_name'],raw['surface_type'],raw['outside_boundary_condition'],zone_lookup.get(raw.get('outside_boundary_condition_object')))
    for name in list(surfaces):
        if name not in surfaces or name in protected:continue
        raw=surfaces[name];v=vertices(raw);normal=vector_area(v);size=np.linalg.norm(normal)
        if size>=.001:continue
        normal/=size;axis=np.eye(3)[np.argmin(abs(normal))];u=np.cross(normal,axis);u/=np.linalg.norm(u);up=np.cross(normal,u)
        project=lambda q:np.c_[q@u,q@up]
        polygon=Polygon(project(v));options=[]
        for other,item in surfaces.items():
            if other==name or other in protected or family(item)!=family(raw):continue
            q=vertices(item)
            if max(abs((q-v[0])@normal))>1e-6:continue
            poly=Polygon(project(q));shared=polygon.boundary.intersection(poly.boundary).length
            if shared<1e-6:continue
            union=polygon.union(poly)
            if union.geom_type!='Polygon' or union.interiors or union.convex_hull.area-union.area>1e-9:continue
            xy=list(union.exterior.coords)[:-1];allv=np.vstack([v,q]);allxy=project(allv)
            points=np.array([allv[np.argmin(np.linalg.norm(allxy-pt,axis=1))] for pt in xy])
            # Do not remove a real T node to make a larger polygon: EnergyPlus
            # would remove the collinear corner and change the incidence graph.
            if any(np.linalg.norm(np.cross(points[i]-points[i-1],points[(i+1)%len(points)]-points[i]))<1e-6 for i in range(len(points))):continue
            if np.dot(vector_area(points),normal)<0:points=points[::-1]
            options.append((shared,union.area,key(points),other,points))
        if not options:continue
        _,_,_,other,points=max(options,key=lambda x:(x[0],x[1],x[2]))
        peer_names=[]
        if raw['outside_boundary_condition']=='Surface':
            for original in [name,other]:
                matches=[n for n,s in surfaces.items() if n!=original and s['zone_name']!=raw['zone_name'] and s['outside_boundary_condition']=='Surface' and key(vertices(s))==key(vertices(surfaces[original]))]
                if len(matches)!=1:raise ValueError('Nelze sloučit obě strany malé tepelné plochy.')
                peer_names.append(matches[0])
        child=name+'_merged';surfaces[child]={**raw};write_vertices(surfaces[child],points)
        if peer_names:
            peer=peer_names[0]+'_merged';surfaces[peer]={**surfaces[peer_names[0]]};write_vertices(surfaces[peer],points[::-1])
        for n in [name,other,*peer_names]:del surfaces[n]
        merged.append(dict(faces=[name,other,*peer_names],area_m2=float(np.linalg.norm(vector_area(points)))))
    return merged


def enclosure_audit(model):
    """Independent edge incidence, orientation, reciprocal faces and volume test."""
    zones=defaultdict(list);surfaces=model['BuildingSurface:Detailed'];paired=0
    for name,surface in surfaces.items():
        v=vertices(surface);zones[surface['zone_name']].append((name,v))
        normal=vector_area(v);length=np.linalg.norm(normal)
        if length<1e-8:raise ValueError('Degenerovaná výpočetní plocha: '+name)
        if max(abs((v-v[0])@(normal/length)))>3e-6:raise ValueError('Neplanární výpočetní plocha: '+name)
        if surface['outside_boundary_condition']=='Surface':
            peer=surface['outside_boundary_condition_object'];other=surfaces.get(peer)
            if not other or other.get('outside_boundary_condition_object')!=name or key(v)!=key(vertices(other)) or np.dot(normal,vector_area(vertices(other)))>=0:raise ValueError('Nesouhlasí protější líce: '+name)
            paired+=1
    reports=[]
    for zone,faces in zones.items():
        points=np.array(sorted({tuple(q) for _,v in faces for q in v}));edges=defaultdict(list);directions=Counter();volume=0.
        # Work in a nearby origin to avoid catastrophic cancellation.
        origin=points.mean(axis=0)
        for name,v in faces:
            for a,b in zip(v,np.roll(v,-1,axis=0)):
                u=b-a;ll=np.dot(u,u)
                if ll<1e-14:raise ValueError('Nulová hrana výpočetní plochy: '+name)
                ts=(points-a)@u/ll;distance=np.linalg.norm(points-(a+ts[:,None]*u),axis=1)
                cuts=sorted({tuple(a),tuple(b),*[tuple(q) for q,t,d in zip(points,ts,distance) if 1e-7<t<1-1e-7 and d<3e-6]},key=lambda q:np.dot(q-a,u))
                for aa,bb in zip(cuts,cuts[1:]):
                    edge=tuple(sorted([aa,bb]));edges[edge].append(name);directions[edge]+=1 if aa<bb else -1
            q=v-origin
            for i in range(1,len(q)-1):volume+=np.dot(q[0],np.cross(q[i],q[i+1]))/6
        boundary=[dict(vertices=edge,faces=names) for edge,names in edges.items() if len(names)!=2]
        bad_orientation=sum(d!=0 for d in directions.values())
        if boundary or bad_orientation or volume<=0:raise ValueError(f'Neuzavřená tepelná zóna {zone}: {len(boundary)} vadných hran, {bad_orientation} chybných orientací.')
        reports.append(dict(zone_id=zone,boundary_edges=0,nonmanifold_edges=0,orientation_errors=0,geometric_volume_m3=round(float(volume),8),surfaces=len(faces)))
    return dict(closed=True,zones=reports,paired_interfaces=paired//2,boundary_edges=0,nonmanifold_edges=0)


def clip_shading_below_model(model):
    """Retain the part of map shading at/above the lowest building surface.

    For an above-horizon sun, geometry strictly below every receiving surface
    cannot intercept its upward ray. Original map/terrain previews stay intact.
    """
    level=min(v['vertex_z_coordinate'] for raw in model['BuildingSurface:Detailed'].values() for v in raw['vertices'])
    clipped=discarded=0
    for group in ['Shading:Building:Detailed','Shading:Site:Detailed']:
        for name,raw in list(model.get(group,{}).items()):
            original=vertices(raw)
            if min(original[:,2])>=level:continue
            clipped+=1;ring=[]
            for a,b in zip(original,np.roll(original,-1,axis=0)):
                inside_a=a[2]>=level;inside_b=b[2]>=level
                if inside_a:ring.append(a)
                if inside_a!=inside_b:
                    t=(level-a[2])/(b[2]-a[2]);q=a+t*(b-a);q[2]=level;ring.append(q)
            clean=[]
            for q in ring:
                if not clean or np.linalg.norm(q-clean[-1])>=.01:clean.append(q)
            if len(clean)>1 and np.linalg.norm(clean[0]-clean[-1])<.01:clean.pop()
            if len(clean)<3 or np.linalg.norm(vector_area(np.array(clean)))<.001:
                del model[group][name];discarded+=1;continue
            write_vertices(raw,clean);raw['number_of_vertices']=len(clean)
    return dict(level_z_m=float(level),clipped_faces=clipped,below_level_or_sub_resolution_faces=discarded,
                note='Only solver shading below all receiving building surfaces is clipped; map sources and visual terrain are preserved.')
