"""Symmetric gable from sloping measured wall tops, with a separate attic ceiling.

The ridge is extrapolated, not measured. Flat wall tops constrain the occupied
ceiling; they are never promoted to a ridge or discarded from the thermal model.
"""
import hashlib,json,math
import numpy as np
from shapely.geometry import Polygon,LineString,Point
from shapely.geometry.polygon import orient
from shapely.ops import split
from shapely import constrained_delaunay_triangles


def stamp(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def signature(doc):
    r=max(doc.rooms,key=lambda r:r.elevation)
    return stamp(dict(room=r.model_dump(include={'id','polygon','height','elevation','holes'}),walls=[s for s in (doc.reconstruction or {}).get('roomplan_report',{}).get('source_surfaces',[]) if s['room_id']==r.id and s['kind']=='wall']))


def fit(doc):
    room=max(doc.rooms,key=lambda r:r.elevation);slopes=[];flat=[];all_top=[]
    for s in (doc.reconstruction or {}).get('roomplan_report',{}).get('source_surfaces',[]):
        if s['room_id']!=room.id or s['kind']!='wall':continue
        v=np.asarray(s.get('working_vertices',s['vertices']),float)
        for a,b in zip(v,np.roll(v,-1,axis=0)):
            length=np.linalg.norm(b[:2]-a[:2]);dz=abs(b[2]-a[2])
            if min(a[2],b[2])<=room.elevation+.4 or length<.3:continue
            all_top.extend([(s.get('source_identifier','wall'),a),(s.get('source_identifier','wall'),b)])
            if .15<dz/length<1.5:slopes.append(dict(source_id=s.get('source_identifier','wall'),a=a.tolist(),b=b.tolist(),length_m=float(length)))
            elif dz<.02:flat.append((float((a[2]+b[2])/2),length))
    if len(slopes)<4:raise ValueError('Pro sedlovou střechu potřebujeme alespoň čtyři použitelné šikmé horní hrany na obou stranách; scan je nedokládá.')
    directions=np.array([(np.array(s['b'][:2])-s['a'][:2])/s['length_m'] for s in slopes]);_,_,vt=np.linalg.svd(directions);axis=vt[0]
    if axis[1]<0:axis=-axis
    if min(abs(directions@axis))<math.cos(math.radians(15)):raise ValueError('Horní hrany nemají společný směr; jednoduchá sedlová střecha není jednoznačná.')
    dots=np.array(room.polygon)@axis;low,high=float(dots.min()),float(dots.max());center=(low+high)/2;half=(high-low)/2
    points=np.array([q for s in slopes for q in [s['a'],s['b']]]);distance=half-abs(points[:,:2]@axis-center)
    if not (any(points[:,:2]@axis<center-1) and any(points[:,:2]@axis>center+1)):raise ValueError('Chybí šikmé hrany jedné strany střechy.')
    matrix=np.c_[np.ones(len(points)),distance];coef=np.linalg.lstsq(matrix,points[:,2],rcond=None)[0];residual=points[:,2]-matrix@coef
    pitch=math.degrees(math.atan(coef[1]));rmse=float(np.sqrt(np.mean(residual**2)))
    if not 5<pitch<60 or rmse>.15:raise ValueError('Šikmé hrany nepodporují přesvědčivý symetrický sedlový profil.')
    # Flat high tops are an occupied ceiling, not the ridge. Prefer the scanned
    # median ceiling level, supported by independent horizontal wall edges.
    ceiling=room.elevation+room.height
    if sum(length for z,length in flat if abs(z-ceiling)<.06)<1:raise ValueError('Scan nedokládá rovnou výšku stropu podkroví; zkontrolujte horní geometrii.')
    clearance=max(0.,float(max(residual)));eave=float(coef[0]+clearance);ridge=eave+float(coef[1])*half
    conflicts=[]
    for sid,v in all_top:
        over=float(v[2]-(ridge-coef[1]*abs(v[:2]@axis-center)))
        if over>.08 and not any(c['source_id']==sid and np.linalg.norm(np.array(c['point'])-v)<.01 for c in conflicts):conflicts.append(dict(source_id=sid,point=v.tolist(),over_roof_m=over))
    return dict(version=1,kind='symmetric-gable',source_room_id=room.id,source_signature=signature(doc),axis=axis.tolist(),center=center,span_m=2*half,
                eave_z=eave,ridge_z=ridge,slope=float(coef[1]),pitch_deg=pitch,ceiling_z=ceiling,fit_rmse_m=rmse,max_residual_m=float(max(abs(residual))),
                clearance_adjustment_m=clearance,measured_edges=slopes,conflicting_top_vertices=conflicts,attic_boundary='unverified',
                ridge_method='Extrapolation of measured sloping tops; symmetry around the measured floor centre is a declared model constraint.',
                uncertainty='Wall-top fit, not a roof survey. Ridge extrapolated; roof thickness, insulation and unheated attic boundary require review. Flat occupied ceiling retained.')


def current(doc):return bool(doc.thermal_roof and doc.rooms and doc.thermal_roof['source_signature']==signature(doc))


def applies(profile,room):return bool(profile and (room.source_room_id or room.id)==profile['source_room_id'])


def height(profile,point,cap=True):
    z=profile['ridge_z']-profile['slope']*abs(float(np.dot(point,profile['axis']))-profile['center'])
    return min(z,profile['ceiling_z']) if cap else z


def cuts(profile,cap=True):
    if not cap:return [profile['center']]
    d=max(0.,(profile['ridge_z']-profile['ceiling_z'])/profile['slope'])
    return [profile['center']-d,profile['center']+d]


def regions(poly,profile,cap=True):
    axis=np.array(profile['axis']);along=np.array([-axis[1],axis[0]]);items=[poly]
    for cut in cuts(profile,cap):
        p=axis*cut;line=LineString([p-along*20000,p+along*20000]);parts=[]
        for item in items:parts.extend(q for q in split(item,line).geoms if q.geom_type=='Polygon' and q.area>1e-8)
        items=parts
    return items


def ceiling_triangles(room,profile,cap=True):
    poly=Polygon(room.polygon,room.holes);out=[]
    for region in regions(poly,profile,cap):
        for t in constrained_delaunay_triangles(region).geoms:
            xy=list(orient(t,sign=1).exterior.coords)[:-1]
            out.append([[float(x),float(y),height(profile,[x,y],cap)] for x,y in xy])
    return out


def wall_vertices(doc,face):
    if "vertices" in face:return face["vertices"]
    room=next(r for r in (doc.thermal_zones or doc.rooms) if r.id==face['room']);profile=doc.thermal_roof
    a,b=np.array(face['a']),np.array(face['b']);z=room.elevation
    if not applies(profile,room):return [[*a,z],[*b,z],[*b,z+room.height],[*a,z+room.height]]
    # Both sides of a shared wall must calculate each roof intersection in
    # exactly the same direction. Reversing interpolation independently can
    # produce 3.0 on one face and 3.0000000000000004 on its neighbour.
    # Preserve the original winding after constructing one canonical polygon.
    reverse=tuple(a)>tuple(b)
    if reverse:a,b=b,a
    points=[(0.,a),(1.,b)];da,db=np.dot(a,profile['axis']),np.dot(b,profile['axis'])
    if abs(db-da)>1e-9:
        for cut in cuts(profile,not room.roof_uncapped):
            t=(cut-da)/(db-da)
            if 1e-7<t<1-1e-7:points.append((t,a+t*(b-a)))
    polygon=[[*a,z],[*b,z]]+[[*p,height(profile,p,not room.roof_uncapped)] for _,p in sorted(points,key=lambda q:-q[0])]
    return polygon[::-1] if reverse else polygon


def volume(room,profile):
    if room.volume_override_m3 is not None:return room.volume_override_m3
    if not applies(profile,room):return Polygon(room.polygon,room.holes).area*room.height
    return sum(Polygon([v[:2] for v in t]).area*(sum(v[2] for v in t)/3-room.elevation) for t in ceiling_triangles(room,profile,not room.roof_uncapped))


def volume_mesh(room,profile):
    from .building_completion import mesh_from_polygon
    poly=Polygon(room.polygon,room.holes);vertices=[];faces=[];lookup={}
    for region in regions(poly,profile,not room.roof_uncapped):
        vv,ff=mesh_from_polygon(region,room.elevation,lambda x,y:height(profile,[x,y],not room.roof_uncapped));mapping=[]
        for v in vv:
            key=tuple(round(float(x),8) for x in v)
            if key not in lookup:lookup[key]=len(vertices);vertices.append(list(v))
            mapping.append(lookup[key])
        for face in ff:
            q=np.array([vv[i] for i in face]);xy=Polygon(q[:,:2])
            if np.linalg.norm(np.cross(q[1]-q[0],q[2]-q[0]))<1e-10:continue
            if xy.area<1e-10 and poly.boundary.distance(Point(q[:,:2].mean(0)))>1e-6:continue
            faces.append([mapping[i] for i in face])
    return vertices,faces


def attach(doc):
    if not doc.thermal_roof:return
    doc.thermal_roof['zone_meshes']={}
    from . import energy_surfaces
    if energy_surfaces.enabled(doc):
        compiled=energy_surfaces.compile_surfaces(doc)
        from .thermal_mesh import node_rings,write_vertices,vertices
        source_faces=[*compiled['walls'],*compiled['horizontal']]
        rings={}
        for index,face in enumerate(source_faces):
            rings[str(index)]={};write_vertices(rings[str(index)],face['vertices'])
        node_rings(rings)
        for room in doc.thermal_zones or doc.rooms:
            vv=[];ff=[];lookup={};ceiling=[]
            def vertex(point):
                key=tuple(round(float(v),8) for v in point)
                if key not in lookup:lookup[key]=len(vv);vv.append(list(point))
                return lookup[key]
            for index,face in enumerate(source_faces):
                if face['room']!=room.id:continue
                points=vertices(rings[str(index)]).tolist();indices=[vertex(point) for point in points]
                center=np.array(points).mean(axis=0).tolist();ci=vertex(center)
                for i in range(len(indices)):
                    j=(i+1)%len(indices)
                    ff.append([ci,indices[i],indices[j]])
                    if face.get('kind') in ['Roof','Ceiling']:
                        ceiling.append([center,points[i],points[j]])
            doc.thermal_roof['zone_meshes'][room.id]=dict(vertices=vv,faces=ff,ceiling=ceiling,
                compiler=compiled['version'],preserved_source_cells=True)
        return
    for room in doc.thermal_zones or doc.rooms:
        if applies(doc.thermal_roof,room):
            v,f=volume_mesh(room,doc.thermal_roof);doc.thermal_roof['zone_meshes'][room.id]=dict(vertices=v,faces=f,ceiling=ceiling_triangles(room,doc.thermal_roof,not room.roof_uncapped))


def proposal(doc,attic_boundary='unverified'):
    p=fit(doc);p['attic_boundary']=attic_boundary;draft=doc.model_copy(deep=True);draft.thermal_roof=p;attach(draft)
    # Reuse the previously reviewed photos and all facade/window/terrain decisions.
    # Only the roof profile is superseded by an auditable metric scan constraint.
    from . import building_completion as b
    recipe=(doc.reconstruction or {}).get('completion_recipe')
    if recipe:
        params=dict(recipe['parameters']);params['roof_scan_fit']=True
        draft=b.save_recipe(draft,params,recipe['decisions'],recipe['reviewed_by'])
        draft.building=b.build(draft)
    from .geometry import validate
    return dict(profile=p,validation=validate(draft),preview_document=draft.model_dump())
