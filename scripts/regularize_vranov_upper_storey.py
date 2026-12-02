"""Working v10: rectangular upper outline, top-landing door, native visual GLB.

Only fills outer scan recesses inside the previous upper bounding rectangle.
Interior wall/opening coordinates are retained. Native thermal inputs are not
replaced; the GLB is a separately identified visual reference for inspection.
"""
import copy
import hashlib
import json
import math
import re
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely import set_precision
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from backend.glb_structure import geometry as read_glb
from backend.penb_exchange import SCHEMA, identifier, node
from backend.thermal_mesh import enclosure_audit, node_rings, vertices, write_vertices
from scripts.build_vranov_gbxml_inspection import main as triangulate_xml, polygons
from scripts.build_vranov_3d_full_width_stair import glb
from scripts.export_vranov_gbxml_rooms import N, norm, points, polygon, vector_area
from scripts.export_vranov_gbxml_v7_sync import Plane, pieces, prism
from scripts.repair_vranov_upper_stair_partition import normalize_nodes

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gbxml/hasicska-zbrojnice-vranov'
SOURCE=OUT/'hasicska-zbrojnice-vranov-oddelene-schodiste-v9.gbxml'
NATIVE=ROOT/'artifacts/vranov-gbxml-materials-2026-11-17/native-exterior-r89.json'
WEB=ROOT/'web/verification/vranov-gbxml-v10'
VIEW=ROOT/'web/verification/vranov-gbxml-v10-3d'
CONTEXT=ROOT/'web/verification/vranov-full-model-v10'
STEM='hasicska-zbrojnice-vranov-obdelnik-a-horni-dvere-v10'


def main():
    original=SOURCE.read_bytes()
    root=E.fromstring(original,E.XMLParser(resolve_entities=False,no_network=True))
    campus=root.find('g:Campus',N);building=campus.find('g:Building',N)
    spaces={s.findtext('g:Name',namespaces=N).split(' · ')[0]:s for s in building.findall('g:Space',N)}
    codes={s.get('id'):c for c,s in spaces.items()};ids={c:s.get('id') for c,s in spaces.items()}
    native=json.loads(NATIVE.read_text());angle=math.radians(native['site_context']['registration']['rotation_deg'])
    rot=np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]])
    def local(vv):
        a=np.array(vv,float).copy();a[:,:2]=a[:,:2]@rot;return np.round(a,7)
    def world(vv):
        a=np.array(vv,float).copy();a[:,:2]=a[:,:2]@rot.T;return np.round(a,8)
    upper={c:s for c,s in spaces.items() if s.get('buildingStoreyIdRef')=='storey_2NP'}
    feet={}
    for code,s in upper.items():
        floors=[]
        for loop in s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop',namespaces=N):
            vv=local([[float(c.text) for c in p] for p in loop])
            if max(abs(vv[:,2]-3.35))<1e-7:floors.append(set_precision(Polygon(vv[:,:2]),1e-7))
        feet[code]=unary_union(floors)
    old_feet=copy.deepcopy(feet);old_union=unary_union(list(feet.values()))
    bounds=np.round(old_union.bounds,3);rectangle=box(*bounds)
    feet={c:set_precision(p.intersection(rectangle),1e-7) for c,p in feet.items()}
    fill_log=[]
    for missing in sorted(polygons(rectangle.difference(unary_union(list(feet.values())))),key=lambda p:-p.area):
        if missing.area<1e-9:continue
        scores={c:p.boundary.intersection(missing.boundary.buffer(2e-7)).length for c,p in feet.items()}
        owner=max(scores,key=scores.get)
        feet[owner]=set_precision(feet[owner].union(missing),1e-7)
        fill_log.append(dict(owner=owner,area_m2=missing.area,contact_length_m=scores[owner]))
    assert all(p.geom_type=='Polygon' and p.is_valid for p in feet.values())
    assert rectangle.symmetric_difference(unary_union(list(feet.values()))).area<2e-6
    for i,(a,p) in enumerate(feet.items()):
        for b,q in list(feet.items())[i+1:]:assert p.intersection(q).area<1e-7,(a,b)

    # The first existing partition on the landing, in the direction of rise.
    stair_end=np.array([-.95,1.243]);ray=LineString([stair_end,stair_end+[20,0]])
    shared=feet['Z10'].boundary.intersection(feet['Z13'].boundary)
    crossings=ray.intersection(shared)
    pts=[crossings] if crossings.geom_type=='Point' else [p for p in getattr(crossings,'geoms',[]) if p.geom_type=='Point']
    center=min((np.array(p.coords[0]) for p in pts if p.x>stair_end[0]+.2),key=lambda p:np.linalg.norm(p-stair_end))
    lines=[shared] if shared.geom_type=='LineString' else list(shared.geoms)
    host=next(l for l in lines if l.distance(Point(center))<2e-6 and l.length>.91)
    endpoints=np.array(host.coords);u=endpoints[-1]-endpoints[0];u/=np.linalg.norm(u)
    width,height=.90,2.00
    assert min(np.linalg.norm(center-endpoints[0]),np.linalg.norm(center-endpoints[-1]))>width/2
    a,b=center-u*width/2,center+u*width/2
    door_local=np.array([[*a,3.35],[*b,3.35],[*b,3.35+height],[*a,3.35+height]])

    old_surfaces=campus.findall('g:Surface',N)
    book={};raw=defaultdict(list);templates=defaultdict(list);apertures=[]
    def plane(vv):
        p=Plane(vv)
        for q in book.values():
            if np.linalg.norm(p.n-q.n)<5e-7 and max(abs((vv-q.o)@q.n))<1e-6:return q
        return book.setdefault(p.key,p)
    def face(code,vv):
        pl=plane(vv);shape=pl.project(vv)
        if shape.area>1e-9:raw[pl.key].append(dict(code=code,shape=shape,sign=1 if norm(vv)@pl.n>0 else -1))
    for s in old_surfaces:
        vv=local(points(s));pl=plane(vv);templates[pl.key].append(dict(shape=pl.project(vv),source=s))
        for o in s.findall('g:Opening',N):apertures.append(dict(vertices=local(points(o)),source=o,owners={codes[a.get('spaceIdRef')] for a in s.findall('g:AdjacentSpaceId',N)}))
    for code,s in spaces.items():
        if code in upper:continue
        for loop in s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop',namespaces=N):face(code,local([[float(c.text) for c in p] for p in loop]))
    for code,foot in feet.items():
        for vv in prism(foot,3.35,6.585):face(code,vv)
    faces=[]
    for key,items in raw.items():
        pl=book[key];lines=[r['shape'].boundary for r in items]+[t['shape'].boundary for t in templates[key]]
        for region in polygonize(unary_union(lines)):
            if region.area<1e-9:continue
            point=region.representative_point();owners=defaultdict(int)
            for r in items:
                if r['shape'].covers(point):owners[r['code']]+=r['sign']
            owners={c:v for c,v in owners.items() if v}
            if not owners:continue
            assert len(owners)<=2 and all(abs(v)==1 for v in owners.values()),(key,owners,region.area)
            assert len(owners)==1 or sum(owners.values())==0
            adj=sorted(owners);source=next((t['source'] for t in templates[key] if t['shape'].covers(point)),None)
            typ=source.get('surfaceType') if source is not None else ('ExteriorWall' if any(c in upper for c in adj) and abs(pl.n[2])<.1 else 'InteriorFloor')
            con=source.get('constructionIdRef') if source is not None else ('construction_wall' if typ=='ExteriorWall' else 'construction_interstorey_unknown')
            desc=source.findtext('g:Description','',N) if source is not None else 'Pracovní dorovnání vnějšího obrysu 2.NP do obdélníku podle uživatele; není to zaměřená hranice.'
            if len(adj)==2 and typ in ['ExteriorWall','Roof','SlabOnGrade']:
                typ='InteriorFloor' if abs(pl.n[2])>.9 else 'InteriorWall';con='construction_interstorey_unknown' if typ=='InteriorFloor' else 'construction_partition_unknown'
            if {'Z04','Z12'}<=set(adj) and typ=='Air':typ,con='InteriorFloor','construction_interstorey_unknown'
            for p in pieces(region):faces.append(dict(plane=pl,shape=p,vertices=pl.lift(p,owners[adj[0]]),adj=adj,type=typ,construction=con,description=desc,ops=[]))
    transfers=[]
    for entry in apertures:
        vv=entry['vertices'];old_pl=plane(vv);remaining=old_pl.project(vv)
        candidates=[f for f in faces if f['plane'].key==old_pl.key]
        candidates.sort(key=lambda f:-len(entry['owners']&set(f['adj'])))
        for f in candidates:
            for p in pieces(remaining.intersection(f['shape'])):f['ops'].append(dict(shape=p,source=entry['source'],new=False))
            remaining=remaining.difference(f['shape'])
        if remaining.area>2e-6:
            # Only a pre-existing exterior opening can move with its repaired
            # exterior plane. An internal window never becomes an outside one.
            old_host=entry['source'].getparent()
            if old_host.get('surfaceType')!='ExteriorWall':raise ValueError('Nezachovaný vnitřní otvor: '+entry['source'].findtext('g:CADObjectId',namespaces=N))
            candidates=[f for f in faces if f['type']=='ExteriorWall' and abs(f['plane'].n@old_pl.n)>.999 and abs(f['plane'].d-old_pl.d)<.25 and entry['owners']&set(f['adj'])]
            for f in sorted(candidates,key=lambda f:abs(f['plane'].d-old_pl.d)):
                projected=f['plane'].project(vv);part=projected.intersection(f['shape'])
                for p in pieces(part):f['ops'].append(dict(shape=p,source=entry['source'],new=False))
                if part.area>2e-6:
                    transfers.append(dict(id=entry['source'].findtext('g:CADObjectId',namespaces=N),projection_m=abs(f['plane'].d-old_pl.d)))
                    remaining=Polygon()
                    break
        assert remaining.area<2e-6,(entry['source'].findtext('g:CADObjectId',namespaces=N),remaining.area)
    dp=plane(door_local);door_shape=dp.project(door_local);remaining=door_shape
    for f in faces:
        if f['plane'].key==dp.key and set(f['adj'])=={'Z10','Z13'}:
            for p in pieces(remaining.intersection(f['shape'])):f['ops'].append(dict(shape=p,source=None,new=True))
            remaining=remaining.difference(f['shape'])
    assert remaining.area<1e-7
    for s in old_surfaces:campus.remove(s)
    for s in spaces.values():building.remove(s)
    rings={}
    for i,f in enumerate(faces):
        f['id']=identifier('surface_v10',str(i));rings[f['id']]={};write_vertices(rings[f['id']],world(f['vertices']))
    max_normalization,collapsed=normalize_nodes(rings);faces=[f for f in faces if f['id'] in rings];node_rings(rings)
    for f in list(faces):
        if np.linalg.norm(vector_area(vertices(rings[f['id']])))<1e-8:
            assert f['shape'].area<2e-6
            collapsed.append(dict(surface_id=f['id'],area_m2=f['shape'].area,reason='submicrometre noding residue'))
            faces.remove(f);del rings[f['id']]
    shells=defaultdict(list)
    for f in faces:
        vv=vertices(rings[f['id']]);s=node(campus,'Surface',id=f['id'],constructionIdRef=f['construction'],surfaceType=f['type'],exposedToSun=str(f['type'] in ['Roof','ExteriorWall']).lower())
        node(s,'Name','/'.join(f['adj'])+' · '+f['type']);node(s,'Description',f['description'])
        for i,c in enumerate(f['adj']):node(s,'AdjacentSpaceId',spaceIdRef=ids[c]);shells[c].append(vv if i==0 else vv[::-1])
        rectangular=node(s,'RectangularGeometry',unit='Meters');n=norm(vv)
        node(rectangular,'Azimuth',f'{math.degrees(math.atan2(n[0],n[1]))%360 if np.linalg.norm(n[:2])>1e-9 else 0:.9f}');node(rectangular,'Tilt',f'{math.degrees(math.acos(float(np.clip(n[2],-1,1)))):.9f}');polygon(s,vv)
        for i,o in enumerate(f['ops']):
            attrs=dict(o['source'].attrib) if not o['new'] else dict(openingType='NonSlidingDoor',constructionIdRef='construction_internal_door_unknown',coordinatesAbsolute='true')
            attrs['id']=identifier('opening_v10',f['id']+'|'+str(i));op=node(s,'Opening',**attrs)
            if o['new']:
                node(op,'Name','user-upper-stair-door');node(op,'Description','Dveře na konci horní podesty potvrzené uživatelem. Pracovní šířka 0,90 m a výška 2,00 m, střed v ose schodiště na stávající příčce Z13/Z10; poloha a rozměry nejsou zaměřené.');node(op,'CADObjectId','user-upper-stair-door')
            else:
                for el in o['source']:
                    if E.QName(el).localname!='PlanarGeometry':op.append(copy.deepcopy(el))
            polygon(op,world(f['plane'].lift(o['shape'],1 if norm(f['vertices'])@f['plane'].n>0 else -1)))
    audit_book={}
    for code,vv_list in shells.items():
        for i,vv in enumerate(vv_list):
            r=dict(zone_name=code,outside_boundary_condition='Outdoors');write_vertices(r,vv);audit_book[code+str(i)]=r
    audit=enclosure_audit({'BuildingSurface:Detailed':audit_book});volumes={z['zone_id']:z['geometric_volume_m3'] for z in audit['zones']}
    for code,old in spaces.items():
        s=copy.deepcopy(old);s.remove(s.find('g:ShellGeometry',N));s.find('g:Volume',N).text=f'{volumes[code]:.8f}'
        if code in feet:
            s.find('g:Area',N).text=f'{feet[code].area:.8f}';s.remove(s.find('g:PlanarGeometry',N));polygon(s,world([[x,y,3.35] for x,y in feet[code].exterior.coords[:-1]]))
            s.find('g:Description',N).text+=' Obrys 2.NP dorovnaný do obdélníku podle uživatele. Vnitřní příčky zachované, doplnění okrajových zářezů je pracovní předpoklad.'
        sh=node(node(s,'ShellGeometry',id=identifier('shell_v10',code),unit='Meters'),'ClosedShell')
        for vv in shells[code]:
            loop=node(sh,'PolyLoop')
            for p in vv:
                cp=node(loop,'CartesianPoint')
                for c in p:node(cp,'Coordinate',f'{c:.8f}')
        building.append(s)
    building.find('g:Name',N).text='Hasička Vranov · obdélníkové 2.NP a dveře u horní podesty · gbXML v10'
    building.find('g:Area',N).text=f"{sum(float(s.findtext('g:Area',namespaces=N)) for s in building.findall('g:Space',N)):.8f}"
    building.find('g:Description',N).text+=' Revize v10: vnější obrys 2.NP je obdélník v dosavadních krajních rozměrech; horní podesta má dveře Z13/Z10 v ose ramene. Nové rozměry dveří a vyplněné okrajové zářezy jsou pracovní odhady, bez nového zaměření.'
    WEB.mkdir(parents=True,exist_ok=True);VIEW.mkdir(parents=True,exist_ok=True);CONTEXT.mkdir(parents=True,exist_ok=True)
    path=OUT/(STEM+'.gbxml');path.write_bytes(E.tostring(root,encoding='utf-8',xml_declaration=True,pretty_print=True));read=E.parse(str(path));E.XMLSchema(E.parse(str(SCHEMA))).assertValid(read)
    read_spaces={s.findtext('g:Name',namespaces=N).split(' · ')[0]:s for s in read.xpath('//g:Space',namespaces=N)}
    readback={}
    for c,s in read_spaces.items():
        for i,l in enumerate(s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop',namespaces=N)):
            r=dict(zone_name=c,outside_boundary_condition='Outdoors');write_vertices(r,[[float(v.text) for v in p] for p in l]);readback[c+str(i)]=r
    assert enclosure_audit({'BuildingSurface:Detailed':readback})['closed']
    union=unary_union([Polygon(local(points(read_spaces[c]))[:,:2]) for c in upper]);assert union.symmetric_difference(rectangle).area<2e-6
    checks=[dict(name='XSD gbXML 7.03 a všech 15 uzavřených obálek',passed=True),dict(name='Součet horních místností je přesný obdélník bez mezer a překryvů',passed=True)]
    old_areas,new_areas=defaultdict(float),defaultdict(float)
    for ss,aa in [(old_surfaces,old_areas),(read.xpath('//g:Campus/g:Surface',namespaces=N),new_areas)]:
        for s in ss:
            for o in s.findall('g:Opening',N):aa[o.findtext('g:CADObjectId',namespaces=N)]+=float(np.linalg.norm(vector_area(points(o))))
    assert set(new_areas)==set(old_areas)|{'user-upper-stair-door'}
    for k in old_areas:
        assert abs(old_areas[k]-new_areas[k])<2e-6,(k,old_areas[k],new_areas[k]);checks.append(dict(name='Zachovaná výplň '+k,passed=True))
    assert abs(new_areas['user-upper-stair-door']-width*height)<2e-6
    checks.append(dict(name='Jedny nové dveře Z13/Z10 v ose schodiště, výška podlahy 3,35 m',passed=True))
    for c in spaces:
        if c not in upper:assert abs(volumes[c]-float(spaces[c].findtext('g:Volume',namespaces=N)))<1e-5,c
    checks.append(dict(name='Spodní místnosti, PS a půda mají zachovaný objem',passed=True))
    assert SOURCE.read_bytes()==original;sha=hashlib.sha256(path.read_bytes()).hexdigest()
    report=dict(version=10,source_sha256=hashlib.sha256(original).hexdigest(),output_sha256=sha,checks=checks,passed_checks=len(checks),failed_checks=0,
        rectangle_model_xy_bounds=bounds.tolist(),rectangle_area_m2=rectangle.area,source_upper_area_m2=old_union.area,outer_recess_fills=fill_log,
        new_door=dict(id='user-upper-stair-door',owners=['Z13','Z10'],center_model_xy=center.tolist(),width_m=width,height_m=height,sill_z_m=3.35,landing_run_after_stair_m=float(np.linalg.norm(center-stair_end)),dimensions_basis='working assumptions; presence confirmed by user'),
        opening_plane_projections=transfers,max_node_normalization_m=max_normalization,collapsed_submicrometre_faces=collapsed,
        closure=audit,complete_for_simulation=False,live_thermal_zones_changed=False)
    (OUT/'obdelnik-a-horni-dvere-kontrola-v10.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    shutil.copyfile(path,WEB/path.name);shutil.copyfile(OUT/'obdelnik-a-horni-dvere-kontrola-v10.json',WEB/'kontrola.json')
    prior=ROOT/'web/verification/vranov-gbxml-v9-3d';v9sha=hashlib.sha256(original).hexdigest()
    for name in ['index.html','viewer.js']:
        # Keep the reviewed v10 layer/space controls when replaying geometry.
        template=VIEW/name if (VIEW/name).exists() else prior/name
        text=template.read_text().replace('v9','v10').replace('hasicska-zbrojnice-vranov-oddelene-schodiste-v10.gbxml',path.name).replace(v9sha,sha)
        if name=='viewer.js':text=re.sub(r"const expectedSHA='[0-9a-f]{64}'",f"const expectedSHA='{sha}'",text)
        if name=='index.html':text=text.replace('Z12 oddělená příčkou · samostatná horní podesta Z13 · bez střech a stropů','Obdélníkové 2.NP · dveře na konci horní podesty · bez střech a stropů')
        (VIEW/name).write_text(text)
    triangulate_xml(WEB/path.name,VIEW)
    cache=json.loads((VIEW/'xml-triangulation.json').read_text())
    parts=[]
    for p in native['exterior_parts']:
        if p['kind']=='slab' and p['id'].endswith('-floor'):continue
        parts.append(dict(id=p['id'],name=p.get('name',p['id']),scope='exterior',spaces=[],storeys=[],kind=p['kind'],exterior=True,horizontal=p['kind'] in ['roof','slab'],color=p['color'],vertices=p['vertices'],faces=p['faces']))
    for s in read.xpath('//g:Campus/g:Surface',namespaces=N):
        typ=s.get('surfaceType');adj=[codes[a.get('spaceIdRef')] for a in s.findall('g:AdjacentSpaceId',N)]
        if typ in ['Air','Roof','ExteriorWall']:continue
        m=cache['parts'][s.get('id')]
        if not m['faces']:continue
        is_stair=s.get('constructionIdRef')=='construction_stair_schematic';horizontal=abs(norm(points(s))[2])>.9
        parts.append(dict(id=s.get('id'),name='/'.join(adj)+' · '+typ,scope='stair' if is_stair else 'rooms',spaces=adj,storeys=list({read_spaces[c].get('buildingStoreyIdRef') for c in adj}),kind='stair' if is_stair else 'slab' if horizontal else 'partition',exterior=False,horizontal=horizontal,color='#c4985f' if is_stair else '#b8cbbf' if not horizontal else '#c6c8b5',vertices=local(m['vertices']).tolist(),faces=m['faces']))
        for o in s.findall('g:Opening',N):
            vv=local(points(o));nn=norm(vv);origin=vv[0];u=vv[1]-origin;u/=np.linalg.norm(u);v=np.cross(nn,u);poly=Polygon(np.c_[(vv-origin)@u,(vv-origin)@v]);vs=[];fs=[]
            from shapely import constrained_delaunay_triangles
            for t in constrained_delaunay_triangles(poly).geoms:
                q=np.array(t.exterior.coords[:-1]);tv=origin+q[:,:1]*u+q[:,1:]*v;fs.append([len(vs)+i for i in range(3)]);vs.extend(tv.tolist())
            oid=o.findtext('g:CADObjectId',namespaces=N);window='Window' in o.get('openingType')
            parts.append(dict(id=oid,name=oid,scope='rooms',spaces=adj,storeys=list({read_spaces[c].get('buildingStoreyIdRef') for c in adj}),kind='window' if window else 'door',exterior=False,horizontal=False,color='#779eac' if window else '#9d799f' if oid=='user-upper-stair-door' else '#b39872',vertices=vs,faces=fs))
    context_info=native['site_context'];bundle=ROOT/'data/map-context'/context_info['bundle_id'];context_file=bundle/context_info['scene_file'];context_bytes=context_file.read_bytes()
    assert hashlib.sha256(context_bytes).hexdigest()==context_info['scene_sha256']
    ctx=json.loads(context_bytes);ctx['visual_reference_only']=True;ctx['reference_source_sha256']=context_info['scene_sha256'];ctx['project_id']=native['project_id'];ctx['registration']=context_info['registration'];ctx['source_model_revision']=native['revision'];ctx['current_energy_context']=False
    (CONTEXT/'context.json').write_text(json.dumps(ctx,ensure_ascii=False,separators=(',',':')))
    metadata=dict(version=10,project_id=native['project_id'],source='Corrected gbXML v10 plus retained native exterior r89',gbxml_sha256=sha,coordinates='Native model X/Y/Z-up; map registration applied by RE:BUILD context, not baked twice',energy_ready=False,
        reference_environment=dict(url='/verification/vranov-full-model-v10/context.json',bundle_id=context_info['bundle_id'],source_sha256=context_info['scene_sha256'],visual_only=True),
        rectangle_model_xy_bounds=bounds.tolist(),upper_landing_door=report['new_door'],warnings=['Working alignment and door dimensions; not a newly surveyed building.','Native energy zones have not been replaced by this visual reference.'])
    glb_path=OUT/'hasicka-vranov-cely-model-v10.glb';glb(parts,glb_path,metadata);g,meshes=read_glb(glb_path)
    assert any(p['name']=='user-upper-stair-door' for p in meshes)
    target=next(p for p in parts if p['id']=='user-upper-stair-door');got=next(p for p in meshes if p['name']=='user-upper-stair-door')
    assert max(min(np.linalg.norm(got['vertices']-q,axis=1)) for q in target['vertices'])<2e-6
    (OUT/'cely-model-v10-kontrola.json').write_text(json.dumps(dict(glb=glb_path.name,parts=len(meshes),native_exterior_source_revision=native['revision'],source_gbxml_sha256=sha,new_door_binary_readback=True,context_neighbors=ctx['neighbors'],context_canopy=ctx['canopy_patches'],context_source_sha256=context_info['scene_sha256'],metadata=metadata),ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(file=str(path),glb=str(glb_path),upper_bounds=bounds.tolist(),new_door=report['new_door'],passed_checks=len(checks),mesh_parts=len(meshes)),ensure_ascii=False))


if __name__=='__main__':main()
