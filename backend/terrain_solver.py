"""Solver-only adaptive TIN with a common-refinement vertical error certificate.

Qhull triangulates selected samples; clipping preserves the original XY domain
and its holes. Every source/new triangle intersection is checked. The exact
source scene is never changed. Numerical cache contents are checksum-verified.
"""
import hashlib,json,uuid
import numpy as np
from scipy.spatial import Delaunay
from shapely import STRtree
from shapely.geometry import Polygon,Point
from shapely.ops import unary_union

VERSION='certified-terrain-tin-5'


def _plane(v):
    origin=v[0];slope=np.linalg.lstsq(v[:, :2]-origin[:2],v[:,2]-origin[2],rcond=None)[0]
    return np.r_[slope,origin[2]-slope@origin[:2]]


def simplify(model,tolerance_m,progress=None,cache=True):
    report=dict(version=VERSION,requested_tolerance_m=tolerance_m,applied=False,source_scene_changed=False)
    surfaces=model.get('Shading:Building:Detailed',{});raw={k:s for k,s in surfaces.items() if k.startswith('map-terrain-')}
    if not raw:return {**report,'reason':'No terrain.'}
    if not 0<=tolerance_m<=.25:raise ValueError('Terrain tolerance must be >=0 and <=0.25 m.')
    from . import store
    stamp=lambda value:hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    key=stamp(dict(version=VERSION,tolerance=tolerance_m,source=raw));path=store.DATA/'solver-cache'/('terrain-'+key+'.json')
    if cache and path.is_file():
        try:
            saved=json.loads(path.read_text());payload=saved['payload']
            if saved['input_sha256']==key and saved['output_sha256']==stamp(payload):
                model['Shading:Building:Detailed']={**{k:s for k,s in surfaces.items() if k not in raw},**payload['surfaces']}
                return payload['report']
        except (ValueError,KeyError):pass
    polygons=[];planes=[]
    for s in raw.values():
        v=np.array([[p['vertex_'+a+'_coordinate'] for a in 'xyz'] for p in s['vertices']]);poly=Polygon(v[:,:2])
        if not poly.is_valid or poly.area<1e-10:return {**report,'reason':'Non-height-field source: exact terrain retained.'}
        normal=np.sum(np.cross(v,np.roll(v,-1,axis=0)),axis=0)
        if abs(normal[2])<1e-6*np.linalg.norm(normal):raise ValueError('Neplatný téměř svislý trojúhelník terénu. Přegenerujte kontext přes preview_map_alignment a apply_map_alignment se zachovaným uloženým zarovnáním; původní rastry neměňte.')
        plane=_plane(v)
        if np.max(abs(np.c_[v[:,:2],np.ones(len(v))]@plane-v[:,2]))>1e-6:raise ValueError('Nonplanar terrain source polygon')
        polygons.append(poly);planes.append(plane)
    if tolerance_m==0:return {**report,'reason':'Exact original terrain requested; source height field checked.'}
    tree=STRtree(polygons);domain=unary_union(polygons)
    def height(q):
        p=Point(q);idxs=tree.query(p.buffer(2e-6))
        if not len(idxs):raise ValueError('Terrain sample is outside the original mesh')
        idx=min(idxs,key=lambda i:polygons[i].distance(p))
        if polygons[idx].distance(p)>2e-6:raise ValueError('Terrain sample height is not covered')
        return float(np.r_[q,1]@planes[idx])
    selected={}
    def sample(q):
        q=tuple(float(x) for x in q)
        if q in selected:return False
        selected[q]=height(q);return True
    regions=list(domain.geoms) if hasattr(domain,'geoms') else [domain]
    for region in regions:
        for ring in [region.exterior,*region.interiors]:
            for q in ring.coords[:-1]:sample(q)
    initial=len(selected);memo={};active=[];maximum=0.;refinements=0
    for iteration in range(100):
        xy=np.array(list(selected));zz=np.array(list(selected.values()));triangulation=Delaunay(xy)
        active=[];bad=[]
        for indices in triangulation.simplices:
            points=xy[indices];tag=tuple(sorted(map(tuple,points)))
            if tag not in memo:
                triangle=Polygon(points)
                if triangle.area<1e-10:memo[tag]=None;continue
                clipped=triangle if domain.covers(triangle) else triangle.intersection(domain)
                parts=list(clipped.geoms) if hasattr(clipped,'geoms') else [clipped]
                parts=[p for p in parts if p.geom_type=='Polygon' and p.area>1e-10]
                if not parts:memo[tag]=None;continue
                plane=_plane(np.c_[points,zz[indices]]);worst=0.;worst_point=None
                for part in parts:
                    for idx in tree.query(part,predicate='intersects'):
                        overlap=part.intersection(polygons[idx]);pieces=list(overlap.geoms) if hasattr(overlap,'geoms') else [overlap]
                        for piece in pieces:
                            if piece.geom_type!='Polygon' or piece.area<1e-12:continue
                            vv=np.array(piece.exterior.coords[:-1]);err=abs(np.c_[vv,np.ones(len(vv))]@(plane-planes[idx]));i=int(np.argmax(err))
                            if err[i]>worst:worst=float(err[i]);worst_point=vv[i]
                memo[tag]=(parts,plane,worst,worst_point)
            item=memo[tag]
            if item:
                active.append(item)
                if item[2]>tolerance_m+1e-8:bad.append(item)
        maximum=max((v[2] for v in active),default=0.)
        if progress:progress(dict(refinements=refinements,faces=len(active),max_error_m=maximum,target_m=tolerance_m))
        if not bad:break
        added=sum(sample(v[3]) for v in sorted(bad,key=lambda v:-v[2])[:128]);refinements+=added
        if not added or len(selected)>20000:raise ValueError('Terrain tolerance cannot be certified from the supplied height field')
    else:raise ValueError('Terrain refinement did not converge')
    from .shading_compiler import convex_parts
    emitted={};footprints=[]
    for parts,plane,_,_ in active:
        for part in parts:
            for patch in convex_parts(part):
                patch=patch.simplify(0);q=np.array(patch.exterior.coords[:-1]);v=np.c_[q,np.c_[q,np.ones(len(q))]@plane]
                if patch.area<1e-10:continue
                if np.cross(v[1]-v[0],v[2]-v[0])[2]<0:v=v[::-1]
                tag=hashlib.sha256(np.round(v,9).tobytes()).hexdigest()[:16]
                emitted['map-terrain-lod-'+tag]=dict(transmittance_schedule_name='',number_of_vertices=len(v),
                    vertices=[{'vertex_'+a+'_coordinate':float(value) for a,value in zip('xyz',point)} for point in v])
                footprints.append(patch)
    residual=domain.symmetric_difference(unary_union(footprints)).area
    if maximum>tolerance_m+1e-8 or residual>1e-6:raise ValueError('Terrain vertical accuracy or original XY coverage was not certified')
    if len(emitted)>=len(raw):
        report={**report,'reason':'No certified facet reduction: exact terrain retained.','input_faces':len(raw),'candidate_faces':len(emitted),'max_vertical_error_m':0.}
        if cache:
            payload=dict(report=report,surfaces=raw);path.parent.mkdir(parents=True,exist_ok=True)
            temporary=path.with_suffix('.'+uuid.uuid4().hex+'.tmp');temporary.write_text(json.dumps(dict(input_sha256=key,output_sha256=stamp(payload),payload=payload)));temporary.replace(path)
        return report
    model['Shading:Building:Detailed']={**{k:s for k,s in surfaces.items() if k not in raw},**emitted}
    report={**report,'applied':True,'input_faces':len(raw),'output_faces':len(emitted),'initial_samples':initial,'refinements':refinements,
            'max_vertical_error_m':maximum,'xy_domain_residual_m2':residual,'boundary_geometry_preserved':True,
            'sample_coordinate_precision_m':0.,'source_geometry_sha256':stamp(raw),
            'interpretation':'Explicit numerical approximation for solver terrain only; full source scene, XY domain, neighbors and seasonal canopy retained.'}
    if cache:
        payload=dict(report=report,surfaces=emitted);path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_suffix('.'+uuid.uuid4().hex+'.tmp');temporary.write_text(json.dumps(dict(input_sha256=key,output_sha256=stamp(payload),payload=payload)));temporary.replace(path)
    return report
