"""Visual 3D revision: user-defined wall-to-wall stair width, 17 Nov 2026.

This writes a real GLB and a cutaway viewer, without changing the previous
gbXML's thermal assumptions or claiming measured landing/headroom geometry.
"""
import copy
import hashlib
import json
import math
import shutil
import struct
from pathlib import Path

import numpy as np
from shapely import constrained_delaunay_triangles
from lxml import etree as E
from shapely.geometry import Polygon, box
from shapely.ops import triangulate, unary_union

from backend import building_completion as mesh
from backend.glb_structure import geometry as read_glb
from backend.models import Document
from scripts.export_vranov_gbxml_rooms import N, components, norm, points, vector_area

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gbxml/hasicska-zbrojnice-vranov'
WEB=ROOT/'web/verification/vranov-3d-v6'
SOURCE=ROOT/'artifacts/vranov-gbxml-materials-2026-11-17/rooms-v5/user-corrected-model-r58-v5.json'


def triangulated(region):
    for p in components(region):
        if p.area<1e-10:
            continue
        for t in constrained_delaunay_triangles(p).geoms:
            if t.area>1e-10:
                yield t


def planar_mesh(vv, holes=(), stair_hole=None, contact_profiles=()):
    vv=np.asarray(vv,float);origin=vv[0];normal=norm(vv)
    u=next(p-origin for p in vv[1:] if np.linalg.norm(p-origin)>1e-9);u=u/np.linalg.norm(u);v=np.cross(normal,u)
    project=lambda p:((p-origin)@u,(p-origin)@v)
    region=Polygon([project(p) for p in vv])
    if holes:
        region=region.difference(unary_union([Polygon([project(p) for p in h]) for h in holes]))
    if stair_hole is not None:
        cut=[[x,y,origin[2]] for x,y in stair_hole.exterior.coords[:-1]]
        region=region.difference(Polygon([project(np.asarray(p)) for p in cut]))
    # A stair side and its wall occupy exactly the same contact plane. Give
    # the visible solid ownership of their overlap, rather than shifting a
    # measured/user-defined plane by an arbitrary rendering epsilon.
    for profile in contact_profiles:
        if max(abs((p-origin)@normal) for p in profile)<1e-7:
            region=region.difference(Polygon([project(p) for p in profile]))
    vertices=[];faces=[]
    for t in triangulated(region):
        xyz=np.array([origin+u*a+v*b for a,b in t.exterior.coords[:-1]])
        if float(norm(xyz)@normal)<0:
            xyz=xyz[::-1]
        faces.append([len(vertices)+i for i in range(3)]);vertices.extend(xyz.tolist())
    expected=region.area
    actual=math.fsum(np.linalg.norm(np.cross(np.array(vertices[f[1]])-vertices[f[0]],np.array(vertices[f[2]])-vertices[f[0]]))/2 for f in faces)
    assert abs(expected-actual)<1e-6,(expected,actual)
    return vertices,faces


def glb(parts,path,metadata):
    """Small GLB 2.0 writer; named parts, metres, glTF Y-up, no dependencies."""
    document=dict(asset=dict(version='2.0',generator='RE:BUILD user-reviewed visual model',extras=metadata),
        scene=0,scenes=[dict(nodes=[])],nodes=[],meshes=[],materials=[],buffers=[dict(byteLength=0)],bufferViews=[],accessors=[])
    binary=bytearray();material_ids={}
    def accessor(array,kind,target):
        nonlocal binary
        array=np.ascontiguousarray(array)
        while len(binary)%4:binary.append(0)
        view=len(document['bufferViews']);document['bufferViews'].append(dict(buffer=0,byteOffset=len(binary),byteLength=array.nbytes,target=target));binary.extend(array.tobytes())
        a=dict(bufferView=view,componentType=5126 if array.dtype.kind=='f' else 5125,count=len(array),type=kind)
        if kind=='VEC3':a.update(min=array.min(0).tolist(),max=array.max(0).tolist())
        index=len(document['accessors']);document['accessors'].append(a);return index
    for p in parts:
        # Physical outer meshes already contain the exterior boundaries and
        # ground slabs; their analytical counterparts are for cutaway only.
        if p['scope']=='rooms' and p.get('exterior'):
            continue
        original=np.asarray(p['vertices'],float);vv=original[:,[0,2,1]].copy();vv[:,2]*=-1
        faces=np.asarray(p['faces'],dtype='<u4');vv=vv.astype('<f4')
        if not len(vv) or not len(faces):continue
        normals=np.zeros_like(vv)
        face_normals=np.cross(vv[faces[:,1]]-vv[faces[:,0]],vv[faces[:,2]]-vv[faces[:,0]])
        for k in range(3):np.add.at(normals,faces[:,k],face_normals)
        length=np.linalg.norm(normals,axis=1);normals/=np.maximum(length,1e-12)[:,None]
        position=accessor(vv,'VEC3',34962);normal=accessor(normals.astype('<f4'),'VEC3',34962);indices=accessor(faces.reshape(-1),'SCALAR',34963)
        color=p.get('color','#c0cbb8')
        if color not in material_ids:
            srgb=[int(color.lstrip('#')[i:i+2],16)/255 for i in (0,2,4)]
            linear=[c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4 for c in srgb]
            material_ids[color]=len(document['materials']);document['materials'].append(dict(name=color,doubleSided=True,pbrMetallicRoughness=dict(baseColorFactor=[*linear,1],metallicFactor=0,roughnessFactor=.85)))
        mid=len(document['meshes']);document['meshes'].append(dict(name=p['name'],primitives=[dict(attributes=dict(POSITION=position,NORMAL=normal),indices=indices,material=material_ids[color],mode=4)]))
        nid=len(document['nodes']);document['nodes'].append(dict(name=p['name'],mesh=mid,extras=dict(scope=p['scope'],kind=p.get('kind'),storeys=p.get('storeys',[]),spaces=p.get('spaces',[]),source_id=p['id'])));document['scenes'][0]['nodes'].append(nid)
    if metadata.get('under_stair_room'):
        children=[i for i,n in enumerate(document['nodes']) if n.get('extras',{}).get('scope') in ['under_room','under_door']]
        room_node=len(document['nodes']);document['nodes'].append(dict(name='PS · samostatná místnost pod schody',children=children,extras=metadata['under_stair_room']))
        document['scenes'][0]['nodes']=[i for i in document['scenes'][0]['nodes'] if i not in children]+[room_node]
    document['buffers'][0]['byteLength']=len(binary)
    raw=json.dumps(document,ensure_ascii=False,separators=(',',':')).encode();raw+=b' '*((-len(raw))%4);binary.extend(b'\0'*((-len(binary))%4))
    size=12+8+len(raw)+8+len(binary)
    path.write_bytes(struct.pack('<4sII',b'glTF',2,size)+struct.pack('<I4s',len(raw),b'JSON')+raw+struct.pack('<I4s',len(binary),b'BIN\0')+binary)


def main(under_stair=False):
    version=7 if under_stair else 6
    web=ROOT/f'web/verification/vranov-3d-v{version}'
    web.mkdir(parents=True,exist_ok=True)
    doc=Document.model_validate_json(SOURCE.read_bytes())
    old=json.loads((OUT/'schodiste-v5.json').read_text())
    codes={r.id:f'Z{i+1:02}' for i,r in enumerate(doc.thermal_zones)}
    z03=next(r for r in doc.thermal_zones if codes[r.id]=='Z03')
    z06=next(r for r in doc.thermal_zones if codes[r.id]=='Z06')
    south=max(p[1] for p in z06.polygon);north=min(p[1] for p in z03.polygon)
    width=north-south;center=(north+south)/2
    assert width>old['details']['width_m'] and abs(width-1.734)<1e-8
    x0=-5.4;x1=-.95;rise=old['details']['upper_z'];n=old['details']['steps'];run=x1-x0
    profile=[(0,0),(run,0),(run,rise)]
    for k in range(n-1,-1,-1):profile.extend([(k*run/n,(k+1)*rise/n),(k*run/n,k*rise/n)])
    original_profile=Polygon(profile);stair_profile=original_profile
    xml=E.parse(str(OUT/'hasicska-zbrojnice-vranov-opravene-mistnosti-v5.gbxml'))
    theta=math.radians(doc.site_context['registration']['rotation_deg']);rot=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]])
    def rotate(v):
        a=np.array(v,dtype=float).copy();a[:,:2]=a[:,:2]@rot.T;return a
    ps_info=None;room_foot=None;ps_parts=[];east_wall_x=None
    if under_stair:
        depth=.15  # Explicit visual assumption, NOT a documented structural layer.
        below=Polygon([(depth*run/rise,0),(run,0),(run,rise-depth)])
        stair_profile=original_profile.difference(below)
        old_doors=xml.xpath('//g:Opening[g:Name="so-00b9ba04-door2"]',namespaces=N)
        assert len(old_doors)==1
        original_door=points(old_doors[0]);door_local=original_door.copy();door_local[:,:2]=door_local[:,:2]@rot
        old_y=float(door_local[:,1].mean());door_y=old_y-.20
        door_width=float(np.ptp(door_local[:,1]));door_height=float(np.ptp(door_local[:,2]))
        east_wall_x=min(p[0] for r in doc.thermal_zones if 'Garáže a spojovací chodba' in r.name and r.id=='scan-room-e02c78f6ae6c5e' for p in r.polygon)
        room_run=east_wall_x-x0;low_x=depth*run/rise;max_h=rise-depth
        room_profile=Polygon([(low_x,0),(room_run,0),(room_run,max_h),(run,max_h)])
        assert stair_profile.is_valid and stair_profile.geom_type=='Polygon'
        assert stair_profile.intersection(room_profile).area<1e-8
        room_foot_local=box(x0+low_x,south,east_wall_x,north)
        room_foot=Polygon([rot@np.array(p) for p in room_foot_local.exterior.coords[:-1]])
        rv,rf=mesh.mesh_from_polygon(room_profile,south,north,lambda x,z,y:[x0+x,y,z]);room_closure=mesh.closure(np.array(rv),rf)
        assert room_closure['boundary_edges']==room_closure['nonmanifold_edges']==0
        ps_info=dict(id='PS',name='Samostatná místnost pod schodištěm',separate_room_confirmed_by_user=True,
            entrance_from='Z02',source_door_id='so-00b9ba04-door2',door_old_center_model_y=old_y,door_new_center_model_y=door_y,
            door_shift_m=.20,door_shift_basis='Working20 cm south along the wall: left when looking west from Z02 into the room; magnitude not surveyed.',
            door_width_m=door_width,door_height_m=door_height,floor_footprint_m2=room_foot.area,
            geometric_volume_m3=room_closure['volume_m3'],max_headroom_working_m=max_h,
            soffit_vertical_depth_assumed_m=depth,soffit_basis='Schematic15 cm vertical structural depth; actual stair underside not documented.',
            closure=room_closure,thermal_zone_assigned=False)
        door=rotate([[east_wall_x,door_y-door_width/2,0],[east_wall_x,door_y+door_width/2,0],
            [east_wall_x,door_y+door_width/2,door_height],[east_wall_x,door_y-door_width/2,door_height]])
        east=rotate([[east_wall_x,south,0],[east_wall_x,north,0],[east_wall_x,north,max_h],[east_wall_x,south,max_h]])
        def ps_part(id,name,kind,v,holes=()):
            vs,fs=planar_mesh(v,holes)
            assert vs and fs
            ps_parts.append(dict(id=id,name=name,scope='under_door' if kind=='Door' else 'under_room',spaces=['PS','Z02'] if kind in ['EastWall','Door'] else ['PS'],storeys=['storey_1NP'],
                color='#adc7bd' if 'Wall' in kind else '#b69b75' if kind=='Door' else '#a8d6df' if kind=='Floor' else '#d4c5aa',vertices=vs,faces=fs,horizontal=kind in ['Floor','Ceiling'],exterior=False,kind=kind))
        assert Polygon([(p[1],p[2]) for p in np.array([[east_wall_x,south,0],[east_wall_x,north,0],[east_wall_x,north,max_h],[east_wall_x,south,max_h]])]).covers(box(door_y-door_width/2,0,door_y+door_width/2,door_height))
        ps_part('ps-east-wall','PS / Z02 · stěna s posunutými dveřmi','EastWall',east,[door])
        ps_part('ps-door','PS · dveře do Z02 posunuté20 cm','Door',door)
        ps_part('ps-south-wall','PS / Z06 · stěna pod schody','SouthWall',rotate([[x0+x,south,z] for x,z in room_profile.exterior.coords[:-1]]))
        ps_part('ps-floor','PS · podlaha','Floor',rotate([[x,y,0] for x,y in room_foot_local.exterior.coords[:-1]]))
        ps_part('ps-ceiling-end','PS · strop u vstupu','Ceiling',rotate([[x1,south,max_h],[east_wall_x,south,max_h],[east_wall_x,north,max_h],[x1,north,max_h]]))
    vertices,faces=mesh.mesh_from_polygon(stair_profile,south,north,lambda x,z,y:[x0+x,y,z])
    closure=mesh.closure(np.array(vertices),faces)
    assert closure['boundary_edges']==closure['nonmanifold_edges']==0
    raw=np.array(vertices);assert abs(raw[:,1].min()-south)<1e-8 and abs(raw[:,1].max()-north)<1e-8
    raw[:,:2]=raw[:,:2]@rot.T
    contact_profiles=[]
    for y in [south,north]:
        side=np.array([[x0+x,y,z] for x,z in list(stair_profile.exterior.coords)[:-1]])
        side[:,:2]=side[:,:2]@rot.T;contact_profiles.append(side)
    if under_stair:
        # Replace the under-room south contact with one owner, preserving the
        # north wall and the hollow interior rather than a filled stair block.
        contact_profiles.append(rotate([[x0+x,south,z] for x,z in room_profile.exterior.coords[:-1]]))
    foot=Polygon([tuple(rot@np.array(p)) for p in [(x0,south),(x1,south),(x1,north),(x0,north)]])
    stair=dict(id='stair_z04_full_width',name='Z04 · schodiště od Z03 po Z06',scope='stair',spaces=['Z04','Z12'],storeys=['storey_1NP','storey_2NP'],color='#c7955b',vertices=raw.tolist(),faces=faces,horizontal=False,exterior=False)
    rooms={}
    for s in xml.xpath('//g:Space',namespaces=N):
        code=s.findtext('g:Name',namespaces=N).split(' · ')[0];rooms[s.get('id')]=dict(code=code,name=s.findtext('g:Name',namespaces=N),storey=s.get('buildingStoreyIdRef'))
    parts=[];envelope=json.loads((OUT/'puvodni-vnejsi-plast-v5.json').read_text())
    for p in envelope['parts']:
        p=copy.deepcopy(p)
        if under_stair and p['kind']=='slab':
            src=np.array(p['vertices']);vs=[];fs=[]
            for f in p['faces']:
                tri=src[f]
                if np.ptp(tri[:,2])<1e-8 and abs(tri[0,2])<1e-8 and norm(tri)[2]>.99:
                    tv,tf=planar_mesh(tri,stair_hole=room_foot)
                else:tv=tri.tolist();tf=[[0,1,2]]
                fs.extend([[len(vs)+i for i in t] for t in tf]);vs.extend(tv)
            p['vertices']=vs;p['faces']=fs
        parts.append({**p,'name':p['id'],'scope':'exterior','spaces':[],'storeys':[],'exterior':True,'horizontal':False})
    for s in xml.xpath('//g:Campus/g:Surface',namespaces=N):
        kind=s.get('surfaceType')
        if kind=='Air':continue
        vv=points(s);horizontal=bool(abs(norm(vv)[2])>.9);adj=[rooms[a.get('spaceIdRef')] for a in s.findall('g:AdjacentSpaceId',namespaces=N)]
        if under_stair and not horizontal:
            local=vv.copy();local[:,:2]=local[:,:2]@rot
            if max(abs(local[:,0]-east_wall_x))<1e-7 and local[:,1].min()>=south-1e-7 and local[:,1].max()<=north+1e-7:
                continue  # Replaced by the single PS / Z02 wall and doorway.
        cut=foot if horizontal and (abs(vv[0,2]-2.745)<1e-6 or abs(vv[0,2]-3.35)<1e-6) else None
        if under_stair and horizontal and abs(vv[0,2])<1e-8:cut=room_foot
        vertices,faces=planar_mesh(vv,[points(o) for o in s.findall('g:Opening',namespaces=N)],cut,contact_profiles)
        if vertices:
            ext=kind in ['ExteriorWall','Roof','SlabOnGrade']
            parts.append(dict(id=s.get('id'),name='/'.join(r['code'] for r in adj)+' · '+kind,scope='rooms',spaces=[r['code'] for r in adj],storeys=[r['storey'] for r in adj],color='#b8cec1' if not horizontal else '#c8c9b3',vertices=vertices,faces=faces,exterior=ext,horizontal=horizontal,height=float(np.mean(vv[:,2])),kind=kind))
        for o in s.findall('g:Opening',namespaces=N):
            if under_stair and o.findtext('g:Name',namespaces=N)=='so-00b9ba04-door2':continue
            vertices,faces=planar_mesh(points(o),contact_profiles=contact_profiles);window='Window' in o.get('openingType')
            if vertices:parts.append(dict(id=o.get('id'),name=o.findtext('g:Name',namespaces=N),scope='rooms',spaces=[r['code'] for r in adj],storeys=[r['storey'] for r in adj],color='#789bad' if window else '#b89b76',vertices=vertices,faces=faces,horizontal=False,exterior=kind=='ExteriorWall',kind='Opening'))
    parts.append(stair)
    parts.extend(ps_parts)
    correction=dict(date='2026-11-18' if under_stair else '2026-11-17',user_instruction='Samostatná místnost pod schody, vstup ze Z02, dveře mírně doleva.' if under_stair else 'Schodiště po celé šířce od stěny Z03 po stěnu Z06.',
        width_m=width,old_width_m=old['details']['width_m'],width_basis='Full gap between reviewed working wall planes; not a surveyed dimension',
        stair_south_wall_model_y=south,stair_north_wall_model_y=north,centerline_model_y=center,
        rise_m=rise,run_m=run,risers=n,remaining_dimensions='Existing working rise, run, direction and riser count retained; not surveyed.',
        source_revision=58,visual_revision=version,scope='Visual 3D model; previous gbXML v5 remains unchanged.',
        stair_mesh_closed=True,full_width_touches_both_boundaries=True,
        floor_cutout_area_m2=foot.area,landing_and_headroom_verified=False,issued_penb=False,
        source_sha256=hashlib.sha256(SOURCE.read_bytes()).hexdigest())
    if ps_info:correction['under_stair_room']=ps_info
    scene=dict(version=version,coordinates='East/North/Up, metres',metadata=correction,parts=parts)
    path=OUT/f'hasicka-vranov-3d-v{version}.glb';glb(parts,path,correction)
    read,meshes=read_glb(path);got=next(p for p in meshes if p['name']==stair['name'])
    assert np.max(abs(got['vertices']-raw))<1e-6
    check=dict(glb_valid=True,readback_parts=len(meshes),stair_vertices_readback_match=True,
        up_axis='glTF Y-up, converted from model Z-up; metre units',closure=closure,**correction)
    if under_stair:
        got_door=next(p for p in meshes if p['name']=='PS · dveře do Z02 posunuté20 cm')
        expected=np.array(next(p['vertices'] for p in ps_parts if p['kind']=='Door'))
        assert np.max(abs(got_door['vertices']-expected))<1e-6
        check['under_room_door_readback_matches']=True
    report=OUT/f'schodiste-kontrola-v{version}.json';report.write_text(json.dumps(check,ensure_ascii=False,indent=2)+'\n')
    scene_file=OUT/f'model-3d-v{version}.json';scene_file.write_text(json.dumps(scene,ensure_ascii=False,separators=(',',':')))
    for src,dest in [(path,path.name),(scene_file,'scene.json'),(report,'kontrola.json')]:shutil.copyfile(src,web/dest)
    print(json.dumps(dict(width_m=width,old_width_m=old['details']['width_m'],stair_closed=True,glb_readback_parts=len(meshes),readback_matches=True,file=str(path)),ensure_ascii=False))


if __name__=='__main__':main(under_stair=True)
