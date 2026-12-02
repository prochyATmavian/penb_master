"""Attributed CUZK snapshots, rigid map registration and geometric solar preview.

Map heights are Bpv, not ellipsoidal GNSS heights. All derived scene coordinates
are in the unchanged scan frame; projection to true east/north uses pyproj.
"""
import hashlib
import calendar
import importlib.metadata
import json
import math
import shutil
import zipfile
from functools import lru_cache
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import UUID, uuid4
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import httpx
import numpy as np
from PIL import Image
from pyproj import CRS, Transformer
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union
from shapely.prepared import prep

from . import store, building_completion as completion
from scripts.fetch_cuzk_context import fetch as fetch_heights, LICENSE

WFS='https://services.cuzk.gov.cz/wfs/inspire-bu-wfs.asp'
ORTHO='https://ags.cuzk.gov.cz/arcgis1/rest/services/ORTOFOTO/MapServer/export'
GML='{http://www.opengis.net/gml/3.2}'

@lru_cache(maxsize=24)
def location_ortho(latitude,longitude,radius):
    """Small site selection map, independent of a project or a 3D model."""
    x,y=Transformer.from_crs(4326,3857,always_xy=True).transform(longitude,latitude)
    params=dict(f='image',bbox=f'{x-radius},{y-radius},{x+radius},{y+radius}',
        bboxSR=3857,imageSR=3857,size='640,640',format='jpg',transparent='false')
    with httpx.Client(timeout=12,follow_redirects=False) as client:
        response=client.get(ORTHO.replace('/ORTOFOTO/','/ORTOFOTO_WM/'),params=params)
        response.raise_for_status()
    if response.headers.get('content-type','').split(';',1)[0]!='image/jpeg':
        raise ValueError('ČÚZK nevrátilo ortofoto pro zvolený výřez.')
    return response.content


def root():
    return store.DATA/'map-context'


def folder(bundle_id):
    try: UUID(bundle_id)
    except (ValueError,TypeError): raise ValueError('Neplatné ID mapového výřezu.')
    return root()/bundle_id


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_buildings(raw):
    tree=ET.fromstring(raw)
    if not tree.tag.endswith('FeatureCollection'): raise ValueError('ČÚZK nevrátilo kolekci budov.')
    matched=tree.attrib.get('numberMatched','unknown');returned=int(tree.attrib.get('numberReturned',0))
    if matched.isdigit() and int(matched)>returned: raise ValueError('Výřez překračuje limit služby budov; zmenšete poloměr.')
    result=[]
    for member in tree.findall('{http://www.opengis.net/wfs/2.0}member'):
        b=list(member)[0];polys=[]
        for p in b.findall('.//'+GML+'Polygon'):
            def ring(node):
                pos=node.find('.//'+GML+'posList')
                if pos is None:return []
                dim=int(pos.attrib.get('srsDimension','2'));a=list(map(float,pos.text.split()))
                return [(a[i],a[i+1]) for i in range(0,len(a),dim)]
            exterior=p.find(GML+'exterior')
            if exterior is None:continue
            poly=Polygon(ring(exterior),[ring(n) for n in p.findall(GML+'interior')])
            if poly.is_valid and poly.area>2:polys.append(poly)
        if not polys:continue
        poly=max(polys,key=lambda p:p.area)
        names=[n.text for n in b.iter() if n.tag.endswith('}text') and n.text]
        result.append(dict(id=b.attrib[GML+'id'],name=names[0] if names else b.attrib[GML+'id'],polygon=list(poly.exterior.coords)[:-1],
                           holes=[list(r.coords)[:-1] for r in poly.interiors],area_m2=poly.area,multipart_omitted=len(polys)-1))
    if not result:raise ValueError('Ve výřezu nejsou dostupné polygony budov.')
    return result


def finish_bundle(out,meta):
    buildings=parse_buildings((out/'buildings.gml').read_bytes())
    (out/'buildings.json').write_text(json.dumps(buildings,ensure_ascii=False))
    meta.update(bundle_id=out.name,attribution='© ČÚZK',license='CC BY 4.0',license_source=LICENSE,
                wfs_source=WFS,ortho_source=ORTHO,buildings=len(buildings),fetched_at=store.now(),
                acquisition_date='Datum pořízení jednotlivých vrstev neověřeno; datum stažení není datum snímkování.')
    meta['files_sha256']={p.name:sha(p) for p in out.iterdir() if p.is_file() and p.name!='manifest.json'}
    (out/'manifest.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2))
    return meta


def seed(source):
    """CLI-only import of the already downloaded, user-selected public patch."""
    meta=json.loads((source/'context.json').read_text());out=root()/str(uuid4());out.mkdir(parents=True)
    for name in ['dmr5g.npz','dmr5g.tif','dmr5g-service.json','dmp.npz','dmp.tif','dmp-service.json','buildings.gml','ortho.png']:
        shutil.copyfile(source/name,out/name)
    return finish_bundle(out,{k:meta[k] for k in ['origin','radius_m','datasets']})


def download(latitude,longitude,radius):
    if not (48<=latitude<=52 and 12<=longitude<=19 and 30<=radius<=250):raise ValueError('Zvolte místo v ČR a poloměr 30–250 m.')
    x,y=Transformer.from_crs(4326,5514,always_xy=True).transform(longitude,latitude)
    out=root()/str(uuid4());out.mkdir(parents=True)
    try:
        with httpx.Client(timeout=90,follow_redirects=False) as c:
            terrain,_,dt=fetch_heights(c,'dmr5g',x,y,radius,2.,out)
            _,_,ds=fetch_heights(c,'dmp',x,y,radius,1.,out)
            bbox=f'{x-radius},{y-radius},{x+radius},{y+radius}'
            p=dict(service='WFS',request='GetFeature',version='2.0.0',typeNames='bu:Building',srsName='urn:ogc:def:crs:EPSG::5514',bbox=bbox+',urn:ogc:def:crs:EPSG::5514',count=500)
            r=c.get(WFS,params=p);r.raise_for_status();(out/'buildings.gml').write_bytes(r.content)
            p=dict(f='image',bbox=bbox,bboxSR=5514,imageSR=5514,size='1200,1200',format='png',transparent='false')
            r=c.get(ORTHO,params=p);r.raise_for_status();(out/'ortho.png').write_bytes(r.content)
            with Image.open(out/'ortho.png') as im:
                if im.size!=(1200,1200):raise ValueError('Neplatný výřez ortofota.')
        return finish_bundle(out,dict(origin=dict(x=x,y=y,crs='EPSG:5514',height_datum='Bpv / Baltic 1957'),radius_m=radius,datasets=dict(terrain=dt,surface=ds)))
    except Exception:
        shutil.rmtree(out)
        raise


def worker(job,latitude,longitude,radius):
    try:
        job.update(status='running',progress='ČÚZK · stahuji výšky, budovy a ortofoto');store.put_job(job)
        m=download(latitude,longitude,radius)
        job.update(status='complete',progress='Mapový výřez je připraven k zarovnání',result=dict(bundle_id=m['bundle_id'],buildings=m['buildings']),finished=store.now())
    except Exception as e:job.update(status='failed',progress='ČÚZK · načtení selhalo',error=str(e)[:1000])
    store.put_job(job)


def bundle(bundle_id,verify=False):
    out=folder(bundle_id);m=json.loads((out/'manifest.json').read_text())
    if verify:
        for name,digest in m['files_sha256'].items():
            if Path(name).name!=name or sha(out/name)!=digest:raise ValueError('Mapový podklad neodpovídá uloženému hashi.')
    return out,m,json.loads((out/'buildings.json').read_text())


def grid(out,m,name):
    a=np.load(out/('dmr5g.npz' if name=='terrain' else 'dmp.npz'))['heights_bpv_m']
    if not np.all(np.isfinite(a)&(a>-500)&(a<5000)):raise ValueError('Výřez obsahuje chybějící výšky; zmenšete jej nebo doplňte data.')
    e=m['datasets'][name]['extent'];h,w=a.shape;dx=(e['xmax']-e['xmin'])/w;dy=(e['ymax']-e['ymin'])/h
    def sample(x,y):
        j=min(w-1,max(0,int((x-e['xmin'])/dx)));i=min(h-1,max(0,int((e['ymax']-y)/dy)))
        return float(a[i,j])
    return a,e,dx,dy,sample


def signature(doc):
    return completion.stamp(dict(rooms=completion.room_snapshot(doc),parts=(doc.building or {}).get('parts',[])))


def frame(m):
    lon,lat=Transformer.from_crs(5514,4326,always_xy=True).transform(m['origin']['x'],m['origin']['y'])
    crs=CRS.from_proj4(f'+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m')
    return Transformer.from_crs(5514,crs,always_xy=True),Transformer.from_crs(crs,5514,always_xy=True),lat,lon


def rigid(source,target):
    a=np.asarray(source);b=np.asarray(target);u,_,v=np.linalg.svd((a-a.mean(0)).T@(b-b.mean(0)))
    if max(np.linalg.norm(a-a.mean(0),axis=1))<.5 or max(np.linalg.norm(b-b.mean(0),axis=1))<.5:raise ValueError('Kontrolní body musí být navzájem rozlišitelné a vzdálené alespoň 1 m.')
    r=v.T@u.T
    if np.linalg.det(r)<0:v[-1]*=-1;r=v.T@u.T
    t=b.mean(0)-r@a.mean(0);errors=np.linalg.norm(a@r.T+t-b,axis=1)
    return r,t,errors


def add_neighbor(parts,item,poly,index,sample,surface,local):
    samples=[];bases=[];xmin,ymin,xmax,ymax=poly.bounds
    for x in np.arange(xmin,xmax,1.5):
        for y in np.arange(ymin,ymax,1.5):
            if poly.contains(Point(x,y)):samples.append(surface(x,y));bases.append(sample(x,y))
    if not samples:return 0
    bottom=float(np.percentile(bases,25));top=min(bottom+40.,max(bottom+2.,float(np.percentile(samples,85))))
    v,faces=completion.mesh_from_polygon(poly,bottom,top)
    parts.append(dict(id=item['id']+('-part-'+str(index) if index else ''),kind='neighbor',name=item['name'],vertices=[local(*p) for p in v],faces=faces,color='#baa99a',height_m=top-bottom,
                      assumption='Půdorys ČÚZK po odečtení modelované budovy; plochá střecha a výška z 85. percentilu DMP, ne zaměřený tvar střechy.'))
    return 1


def footprint_geometry(doc):
    """Keep the actual irregular document outline; never its enclosing rectangle."""
    if (doc.reconstruction or {}).get('method')=='document-building':
        return unary_union([Polygon(room.polygon) for room in doc.rooms])
    return Polygon(doc.building['footprint'])


def preview(doc,bundle_id,target_id,front_edge=0,source_points=None,target_points=None,vertical_offset=None,ground_anchor=None):
    if not completion.status(doc)['building_current']:raise ValueError('Nejdříve sestavte aktuální stavební návrh.')
    out,m,buildings=bundle(bundle_id,True);target=next((b for b in buildings if b['id']==target_id),None)
    if not target:raise ValueError('Vyberte polygon cílové budovy.')
    f,inv,lat,lon=frame(m);fp=footprint_geometry(doc);map_poly=Polygon(target['polygon'])
    if source_points is None:
        if (doc.reconstruction or {}).get('method')=='document-building':
            raise ValueError('Model z výkresů vyžaduje alespoň tři skutečně odpovídající kontrolní body a výškovou kotvu; varianta uliční hrany nestačí.')
        footprint=np.asarray(fp.exterior.coords)[:-1]
        front_name=doc.building.get('terrain',{}).get('front_facade','facade-front')
        source_front=next(p['details'] for p in doc.building['parts'] if p['id']==front_name)
        index=int(np.argmin(np.linalg.norm(footprint-np.array(source_front['a']),axis=1)))
        source=np.roll(footprint,-index,axis=0)
    else:source=np.asarray(source_points)
    if target_points is None:
        if len(source)!=4:raise ValueError('Nepravidelný obrys vyžaduje odpovídající kontrolní body.')
        # Avoid an unused, numerically fragile rotated rectangle when explicit
        # public-coordinate correspondences are already supplied.
        corners=target['polygon'] if len(target['polygon'])==4 else list(map_poly.minimum_rotated_rectangle.exterior.coords)[:-1]
        targets=[corners[(front_edge+i)%4] for i in range(4)]
    else:targets=target_points
    if len(source)!=len(targets) or len(source)<3:raise ValueError('Zadejte alespoň tři odpovídající kontrolní body.')
    if not np.all(np.isfinite(source)) or not np.all(np.isfinite(targets)):raise ValueError('Kontrolní body musí být konečná čísla.')
    if np.linalg.matrix_rank(source-source.mean(0))<2:raise ValueError('Kontrolní body nesmějí ležet na jedné přímce.')
    target_xy=np.array([f.transform(*p) for p in targets]);r,t,errors=rigid(source,target_xy)
    rmse=float(np.sqrt(np.mean(errors**2)))
    if rmse>1.5:raise ValueError(f'Odchylka zarovnání {rmse:.2f} m je příliš velká; zkontrolujte rohy a směr fasády.')
    terrain=doc.building.get('terrain')
    if ground_anchor:
        point=np.asarray(ground_anchor['point'],dtype=float);sample_point=np.asarray(ground_anchor['sample_point'],dtype=float)
        if point.shape!=(3,) or sample_point.shape!=(2,) or not np.all(np.isfinite(point)) or not np.all(np.isfinite(sample_point)):
            raise ValueError('Výšková kotva vyžaduje konečné XYZ modelu a XY otevřené plochy pro odběr výšky.')
        if not ground_anchor.get('note','').strip():raise ValueError('Popište původ a nejistotu výškové kotvy.')
        if fp.buffer(.2).contains(Point(sample_point)):raise ValueError('Odběr výšky musí ležet na otevřené ploše mimo modelovaný půdorys.')
        model_ground=float(point[2])
    else:
        if not terrain or not terrain['enabled']:raise ValueError('Model bez fotografického terénu vyžaduje explicitní ground_anchor (point XYZ, sample_point XY, note).')
        front=next(p for p in doc.building['parts'] if p['id']==terrain['front_facade'])['details']
        a,b=np.asarray(front['a']),np.asarray(front['b']);normal=np.array([b[1]-a[1],a[0]-b[0]])/np.linalg.norm(b-a)
        sample_point=(a+b)/2+normal*3;model_ground=terrain['front_z']
    map_front=inv.transform(*(r@sample_point+t))
    _,_,_,_,dtm=grid(out,m,'terrain');_,_,_,_,dsm=grid(out,m,'surface')
    e=m['datasets']['terrain']['extent']
    if not(e['xmin']<=map_front[0]<=e['xmax'] and e['ymin']<=map_front[1]<=e['ymax']):raise ValueError('Výšková kotva leží mimo stažený výřez.')
    z_ground=dtm(*map_front) if ground_anchor else dsm(*map_front)
    height_source='DMR 5G · pracovní výška otevřené plochy u zvolené kotvy' if ground_anchor else 'DMP · pracovní výška otevřené plochy před vjezdem'
    if not ground_anchor and abs(z_ground-dtm(*map_front))>2.5:z_ground=dtm(*map_front);height_source='DMR · DMP před vjezdem zakrývá objekt'
    z_offset=float(vertical_offset if vertical_offset is not None else z_ground-model_ground)
    if vertical_offset is not None:height_source='Explicitní pracovní posun Bpv; původ viz výšková kotva / záznam zarovnání'
    theta=math.degrees(math.atan2(r[1,0],r[0,0]))
    registration=dict(rotation_deg=theta,translation_xy=t.tolist(),vertical_offset_bpv_m=z_offset,scale=1.,rmse_m=rmse,
                      residuals_m=errors.tolist(),source_points=source.tolist(),target_points_sjtsk=targets,front_edge=front_edge,
                      north_deg=(-theta)%360,height_source=height_source,height_verified=False,horizontal_verified=False,
                      note='Rigidní shoda obrysů; vnější líc a katastrální geometrie nejsou nezávislé kontrolní měření.')
    if ground_anchor:registration.update(ground_anchor=ground_anchor,ground_sample_sjtsk=list(map_front),ground_sample_bpv_m=dtm(*map_front),surface_sample_bpv_m=dsm(*map_front))
    scene=compile_scene(doc,out,m,buildings,target_id,registration)
    return dict(bundle_id=bundle_id,target_id=target_id,target_name=target['name'],registration=registration,
                geometry_signature=signature(doc),manifest_sha256=sha(out/'manifest.json'),scene=scene)


def compile_scene(doc,out,m,buildings,target_id,reg):
    f,inv,lat,lon=frame(m);theta=math.radians(reg['rotation_deg']);r=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]]);t=np.asarray(reg['translation_xy']);z0=reg['vertical_offset_bpv_m']
    def local(x,y,z):return [*list(r.T@(np.array(f.transform(x,y))-t)),float(z-z0)]
    dtm,e,dx,dy,sample=grid(out,m,'terrain');dsm,se,sx,sy,surface=grid(out,m,'surface')
    fp=footprint_geometry(doc);parts=[];tree_count=0;neighbor_count=0
    source_polys=list(fp.geoms) if hasattr(fp,'geoms') else [fp]
    ter=doc.building.get('terrain') or {};photo_grade=bool(ter.get('enabled') and doc.building.get('terrain_profile'))
    if photo_grade:
        front=next(p['details'] for p in doc.building['parts'] if p['id']==ter['front_facade']);a,b=np.array(front['a']),np.array(front['b']);axis=np.array([b[1]-a[1],a[0]-b[0]])/np.linalg.norm(b-a);dots=np.array(fp.exterior.coords)@axis;lo,hi=dots.min(),dots.max();knots=doc.building['terrain_profile']['knots']
    def grade(x,y):
        fraction=(hi-np.dot([x,y],axis))/(hi-lo)
        return float(np.interp(fraction,[k['fraction'] for k in knots],[k['z'] for k in knots]))
    def ground_height(x,y,z):
        if not photo_grade:return local(x,y,z)
        lx,ly,lz=local(x,y,z);distance=fp.distance(Point(lx,ly));weight=max(0.,min(1.,(distance-2.5)/6.))
        return [lx,ly,grade(lx,ly)*(1-weight)+lz*weight]
    # Carve only the selected house. Keep the attached neighbor's footprint.
    step=max(1,round(6/dx));rows=list(range(0,dtm.shape[0],step));cols=list(range(0,dtm.shape[1],step));vertices=[];uv=[];ids={};faces=[]
    for i in rows:
        for j in cols:
            x=e['xmin']+(j+.5)*dx;y=e['ymax']-(i+.5)*dy;ids[i,j]=len(vertices)
            vertices.append(ground_height(x,y,float(dtm[i,j])));uv.append([(x-e['xmin'])/(e['xmax']-e['xmin']),(y-e['ymin'])/(e['ymax']-e['ymin'])])
    exclusion=fp.buffer(ter.get('margin_m',0) if photo_grade else 0,join_style=2)
    # Clip each near-house triangle at the existing photo terrain ring; no cell-sized hole.
    from shapely import constrained_delaunay_triangles
    for ia,ib in zip(rows,rows[1:]):
        for ja,jb in zip(cols,cols[1:]):
            for keys in [((ia,ja),(ib,ja),(ib,jb)),((ia,ja),(ib,jb),(ia,jb))]:
                indices=[ids[k] for k in keys];triangle=Polygon([vertices[k][:2] for k in indices])
                if not triangle.intersects(exclusion):faces.append(indices);continue
                clipped=triangle.difference(exclusion)
                original=np.asarray([vertices[k] for k in indices]);plane=np.linalg.solve(np.c_[original[:,:2],np.ones(3)],original[:,2])
                for tr in constrained_delaunay_triangles(clipped).geoms:
                    if tr.area<1e-6:continue
                    face=[]
                    ring=list(tr.exterior.coords)[:3]
                    if np.cross(np.asarray(ring[1])-ring[0],np.asarray(ring[2])-ring[0])<0:ring=ring[::-1]
                    for lx,ly in ring:
                        mx,my=inv.transform(*(r@np.array([lx,ly])+t));face.append(len(vertices));vertices.append(ground_height(mx,my,sample(mx,my)) if photo_grade else [lx,ly,float(np.array([lx,ly,1])@plane)]);uv.append([(mx-e['xmin'])/(e['xmax']-e['xmin']),(my-e['ymin'])/(e['ymax']-e['ymin'])])
                    faces.append(face)
    parts.append(dict(id='map-terrain',kind='map-terrain',name='Terén ČÚZK'+(' + přechod k fotografickému návrhu' if photo_grade else ' · DMR 5G'),vertices=vertices,faces=faces,uv=uv,color='#98a18b',interpolation='source-triangle-plane-2: constrained XY cut, barycentric Z; no resampling of cut vertices'))
    projected_rings=[[list(inv.transform(*(r@np.array(p)+t))) for p in list(poly.exterior.coords)[:-1]] for poly in source_polys]
    own_map=unary_union([Polygon(p) for p in projected_rings]).buffer(.75)
    all_buildings=unary_union([Polygon(b['polygon'],b['holes']).buffer(2) for b in buildings]);building_mask=prep(all_buildings)
    for item in buildings:
        original=Polygon(item['polygon'],item['holes'])
        # A public feature can contain an unmodelled gatehouse or another wing.
        # Retain meaningful residual parts rather than deleting the entire feature.
        remainder=original.difference(own_map)
        pieces=[g for g in (list(remainder.geoms) if hasattr(remainder,'geoms') else [remainder]) if g.geom_type=='Polygon' and g.area>8 and not g.buffer(-.8).is_empty]
        for piece_index,poly in enumerate(pieces):
            before=len(parts)
            neighbor_count+=add_neighbor(parts,item,poly,piece_index,sample,surface,local)
            for part in parts[before:]:
                part.update(source_feature_id=item['id'],same_target_feature=item['id']==target_id)
                if item['id']==target_id:part['name']+=' · nemodelovaná část stejné budovy (ověřit)'
    # Residual high surfaces outside building buffers: vegetation candidates, not identified trees.
    cells=[];step_tree=6
    for x in np.arange(e['xmin']+3,e['xmax']-3,step_tree):
        for y in np.arange(e['ymin']+3,e['ymax']-3,step_tree):
            lx,ly,_=local(x,y,0)
            if fp.distance(Point(lx,ly))<5 or building_mask.contains(Point(x,y)):continue
            if surface(x,y)-sample(x,y)>4:cells.append(box(x-3,y-3,x+3,y+3))
    patches=unary_union(cells)
    for poly in (list(patches.geoms) if hasattr(patches,'geoms') else [patches]):
        if poly.is_empty or poly.area<35:continue
        poly=poly.simplify(2,preserve_topology=True);c=poly.representative_point();bottom=sample(c.x,c.y);top=max(bottom+4,surface(c.x,c.y))
        v,faces_t=completion.mesh_from_polygon(poly,bottom+1,top)
        tree_count+=1;parts.append(dict(id='canopy-'+str(tree_count),kind='canopy',name='Vysoký povrch · kandidát vegetace '+str(tree_count),vertices=[local(*p) for p in v],faces=faces_t,color='#5e7d60'))
    target=next(b for b in buildings if b['id']==target_id)
    target_latlon=Transformer.from_crs(5514,4326,always_xy=True).transform(*Polygon(target['polygon']).centroid.coords[0])
    return dict(parts=parts,neighbors=neighbor_count,canopy_patches=tree_count,latitude=target_latlon[1],longitude=target_latlon[0],
                source_extent=e,own_footprint_sjtsk=projected_rings[0],own_footprints_sjtsk=projected_rings,target_footprint_sjtsk=target['polygon'],
                target_removed=True,own_feature_residuals=[dict(id=p['id'],name=p['name']) for p in parts if p.get('same_target_feature')],
                removal_scope='Only the modeled footprint, with 0.75 m alignment allowance. Unmodeled wings retained and identified as the same target feature.',attribution='© ČÚZK · CC BY 4.0',scope_radius_m=m['radius_m'],
                warnings=['Zarovnání obrysů a absolutní výška jsou pracovní návrh, bez kontrolního zaměření.',
                          'DMR pochází z původního skenování 2009–2013. '+('Terén do 2,5 m od domu zachovává fotografický návrh; přechod do DMR má 6 m.' if photo_grade else 'Použit skutečný DMR bez vymyšleného fotografického terénu. Výška podlahy vůči terénu je předpoklad ve výškové kotvě.'),
                          'Sousedé mají zjednodušené ploché střechy. Vegetace jsou kandidáti z DMP, v náhledu neprůhlední.',
                          'Stínění zahrnuje jen stažený výřez. Vzdálený horizont ani přesné koruny stromů nejsou ověřené.'])


def apply(doc,proposal):
    if proposal['geometry_signature']!=signature(doc):raise ValueError('Model se od náhledu změnil; zarovnání opakujte.')
    out,_,_=bundle(proposal['bundle_id'],True)
    scene=proposal['scene'];digest=completion.stamp(scene);path=out/(digest+'.json');path.write_text(json.dumps(scene,ensure_ascii=False))
    draft=doc.model_copy(deep=True);draft.site_context={k:v for k,v in proposal.items() if k!='scene'}
    draft.site_context.update(scene_file=path.name,scene_sha256=sha(path),status='draft',shading_enabled=True,energy_approved=False)
    return draft


def scene_data(doc):
    c=doc.site_context
    if not c:raise ValueError('Projekt nemá načtené okolí.')
    if not state(doc)['current']:raise ValueError('Okolí je zastaralé; přegenerujte zarovnání pro aktuální dům.')
    out=folder(c['bundle_id']);name=c['scene_file']
    if Path(name).name!=name:raise ValueError('Neplatný soubor okolí.')
    p=out/name
    if sha(p)!=c['scene_sha256']:raise ValueError('Geometrie okolí neodpovídá hashi.')
    return json.loads(p.read_text())


def state(doc):
    c=doc.site_context
    return dict(context=c,current=bool(c and not c.get('needs_location_registration') and
        c['geometry_signature']==signature(doc) and completion.status(doc)['building_current']))


def solar(latitude,longitude,date,hour):
    dt=(datetime.strptime(date,'%Y-%m-%d').replace(tzinfo=ZoneInfo('Europe/Prague'))+timedelta(hours=hour)).astimezone(timezone.utc)
    gamma=2*math.pi/(366 if calendar.isleap(dt.year) else 365)*(dt.timetuple().tm_yday-1+(dt.hour+dt.minute/60-12)/24)
    eq=229.18*(.000075+.001868*math.cos(gamma)-.032077*math.sin(gamma)-.014615*math.cos(2*gamma)-.040849*math.sin(2*gamma))
    dec=.006918-.399912*math.cos(gamma)+.070257*math.sin(gamma)-.006758*math.cos(2*gamma)+.000907*math.sin(2*gamma)-.002697*math.cos(3*gamma)+.00148*math.sin(3*gamma)
    ha=math.radians(((dt.hour*60+dt.minute+eq+4*longitude)%1440)/4-180);lat=math.radians(latitude)
    v=np.array([-math.cos(dec)*math.sin(ha),math.cos(lat)*math.sin(dec)-math.sin(lat)*math.cos(dec)*math.cos(ha),math.sin(lat)*math.sin(dec)+math.cos(lat)*math.cos(dec)*math.cos(ha)])
    return dict(enu=v.tolist(),altitude_deg=math.degrees(math.asin(v[2])),azimuth_deg=math.degrees(math.atan2(v[0],v[1]))%360,utc=dt.isoformat(),timezone='Europe/Prague',method='NOAA fractional-year approximation · geometric preview')


def sun(doc,date,hour):
    s=scene_data(doc);result=solar(s['latitude'],s['longitude'],date,hour)
    theta=math.radians(doc.site_context['registration']['rotation_deg']);r=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]])
    result['direction_scan']=[*(r.T@np.array(result['enu'][:2])).tolist(),result['enu'][2]]
    return result


def shade(doc,date,hour,include_canopy=True,include_neighbors=True,include_terrain=True):
    s=scene_data(doc);position=sun(doc,date,hour);direction=np.array(position['direction_scan']);triangles=[]
    for p in s['parts']+doc.building['parts']:
        if p['kind'] in {'window','partition','stair'} or p.get('details',{}).get('glazed_door') or (p['kind']=='canopy' and not include_canopy):continue
        if not p['faces'] or (p['kind']=='neighbor' and not include_neighbors) or (p['kind']=='map-terrain' and not include_terrain):continue
        triangles.extend(np.asarray(p['vertices'])[np.asarray(p['faces'])])
    tr=np.asarray(triangles).reshape(-1,3,3);a=tr[:,0];e1=tr[:,1]-a;e2=tr[:,2]-a;h=np.cross(direction,e2);det=np.einsum('ij,ij->i',e1,h);valid=abs(det)>1e-8;iv=np.zeros(len(det));iv[valid]=1/det[valid]
    results=[];skipped=[]
    for p in doc.building['parts']:
        if p['kind']!='window' and not p.get('details',{}).get('glazed_door'):continue
        v=np.array(p['vertices']);details=p.get('details',{});facade=None
        if details.get('interior_glazing'):
            skipped.append(dict(id=p['id'],reason='Canonical internal glazing between thermal rooms; no outdoor solar normal.'));continue
        if details.get('part_id'):
            facade=next(f['details'] for f in doc.building['parts'] if f['id']==details['part_id'])
        else:
            for room in doc.rooms:
                opening=next((o for o in room.openings if o.id==p['id']),None)
                if opening:facade=dict(a=room.polygon[opening.wall],b=room.polygon[(opening.wall+1)%len(room.polygon)]);break
        rooflight='box approximation' in details.get('shape','')
        if rooflight:
            # The flat-document skylight represents its top pane, not its box sides.
            _,axes=np.linalg.eigh(np.cov(v[:,:2].T));tangent=axes[:,0];outward=axes[:,1]
            normal=np.array([0.,0.,1.]);along=v[:,:2]@tangent;across=v[:,:2]@outward
        elif details.get('exterior_normal'):
            normal=np.asarray(details['exterior_normal'],float);normal/=np.linalg.norm(normal);outward=normal[:2];tangent=np.array([-outward[1],outward[0]])
            along=v[:,:2]@tangent;plane=max(v[:,:2]@outward)+.04
        elif facade:
            tangent=np.array(facade['b'],dtype=float)-facade['a'];tangent/=np.linalg.norm(tangent);outward=np.array([tangent[1],-tangent[0]])
            along=v[:,:2]@tangent;plane=max(v[:,:2]@outward)+.04;normal=np.array([*outward,0.])
        else:
            skipped.append(dict(id=p['id'],reason='Interior glazing or missing exterior orientation; no invented solar normal.'));continue
        lit=0
        for u in [.2,.5,.8]:
            for w in [.2,.5,.8]:
                xy=tangent*(along.min()+u*np.ptp(along))+outward*(across.min()+w*np.ptp(across) if rooflight else plane)
                point=np.array([*xy,v[:,2].max()+.04 if rooflight else v[:,2].min()+w*np.ptp(v[:,2])])
                delta=point-a;uu=np.einsum('ij,ij->i',delta,h)*iv;q=np.cross(delta,e1);vv=np.einsum('ij,j->i',q,direction)*iv;distance=np.einsum('ij,ij->i',e2,q)*iv
                blocked=np.any(valid&(uu>=0)&(vv>=0)&(uu+vv<=1)&(distance>.03))
                if direction[2]>0 and np.dot(normal,direction)>0 and not blocked:lit+=1
        results.append(dict(id=p['id'],name=p['name'],sunlit_fraction=lit/9))
    return dict(sun=position,windows=results,skipped_glazing=skipped,sample_points_per_pane=9,scope='Přímé geometrické oslunění, bez difuzního záření a energetické bilance.',canopy_opaque=include_canopy)


def shading_fragment(doc):
    s=scene_data(doc);surfaces={}
    for p in s['parts']:
        # Keep the same geometry used in the preview; explicit bounded scope.
        for i,face in enumerate(p['faces']):
            vertices=np.asarray([p['vertices'][j] for j in face],dtype=float)
            # Polygon clipping at the house cutout creates tiny slivers. EnergyPlus
            # merges nearly coincident vertices; omit faces below its usable scale.
            lengths=np.linalg.norm(vertices-np.roll(vertices,1,axis=0),axis=1)
            area=np.linalg.norm(np.cross(vertices[1]-vertices[0],vertices[2]-vertices[0]))/2
            if min(lengths)<.02 or area<.01:continue
            surfaces[p['id']+'-'+str(i)]=dict(transmittance_schedule_name='context-leaves' if p['kind']=='canopy' else '',number_of_vertices=len(face),
                vertices=[dict(vertex_x_coordinate=p['vertices'][j][0],vertex_y_coordinate=p['vertices'][j][1],vertex_z_coordinate=p['vertices'][j][2]) for j in face])
    return {'Shading:Building:Detailed':surfaces,'Schedule:Compact':{'context-leaves':dict(schedule_type_limits_name='fraction',data=[{'field':'Through: 4/30'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.7},{'field':'Through: 10/31'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.15},{'field':'Through: 12/31'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.7}])}}


def export_bundle(doc,path):
    s=scene_data(doc);out,m,_=bundle(doc.site_context['bundle_id'],True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        from .environment import state as environment_state
        z.writestr('environment-assessment.json',json.dumps(environment_state(doc),ensure_ascii=False,indent=2))
        z.writestr('project.json',doc.model_dump_json(indent=2));z.writestr('scene.json',json.dumps(s,ensure_ascii=False));z.writestr('shading-fragment.epJSON',json.dumps(shading_fragment(doc)))
        z.writestr('registration.json',json.dumps(doc.site_context,ensure_ascii=False,indent=2))
        count=len(shading_fragment(doc)['Shading:Building:Detailed'])
        z.writestr('shading-metadata.json',json.dumps(dict(exported_triangles=count,omitted_small_triangles=sum(len(p['faces']) for p in s['parts'])-count,min_edge_m=.02,min_area_m2=.01,scope_radius_m=s['scope_radius_m'])))
        z.writestr('README.txt','ČÚZK CC BY 4.0. Pracovní zarovnání bez kontrolního zaměření. Fragment není samostatná simulace. Sever a poloha jsou v registration.json/scene.json. Vegetační propustnost .15/.7 je předpoklad; náhled používá neprůhledné kandidáty. Původní scan se nemění.')
        for name in ['manifest.json',*m['files_sha256']]:z.write(out/name,'sources/'+name)
        code=['backend/__init__.py','backend/models.py','backend/store.py','backend/source_data.py','backend/construction_inputs.py','backend/geometry.py','backend/scan_repair.py','backend/building_completion.py','backend/document_building.py','backend/reconstruction_review.py','backend/environment.py','backend/roof_geometry.py','backend/thermal_zoning.py','backend/site_context.py','scripts/fetch_cuzk_context.py','scripts/replay_context.py']
        # A real project ledger can bind facts to PENB requirements. Its model
        # validator needs this catalogue even for a geometry-only map replay.
        code.append('backend/penb_input_coverage.py')
        for name in code:z.write(store.ROOT/name,name)
        versions={name:importlib.metadata.version(name) for name in ['numpy','shapely','pydantic','pillow','pyproj','httpx']}
        z.writestr('requirements-context.txt',''.join(f'{k}=={v}\n' for k,v in versions.items()))
        z.writestr('replay-instructions.txt','V rozbaleném balíčku nainstalujte requirements-context.txt. Spusťte python scripts/replay_context.py --bundle . --output reproduced. Neprovádí síťové volání ani novou AI inferenci. Ověřuje manifest podkladů a shodu geometrie. Datum pořízení dat, přesnost výšky a přiřazení rohů zůstávají neověřené.')
    with zipfile.ZipFile(path,'a',zipfile.ZIP_DEFLATED) as z:
        manifest={name:hashlib.sha256(z.read(name)).hexdigest() for name in z.namelist()}
        z.writestr('package-manifest.json',json.dumps(manifest,indent=2))
    return path
