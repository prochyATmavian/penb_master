"""Read real IFC geometry in metres; preserve the original and report omissions."""
import hashlib
import json
import re
import struct
import time
import numpy as np
import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element
from shapely.geometry import Polygon, LineString, Point
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from .models import Room, Opening


COLORS = {
    'IfcWall': [.76, .74, .67, 1], 'IfcSlab': [.63, .66, .62, 1],
    'IfcRoof': [.37, .43, .40, 1], 'IfcWindow': [.30, .57, .64, .55],
    'IfcDoor': [.52, .39, .26, 1], 'other': [.66, .72, .69, 1],
    'IfcSpace': [.53, .66, .57, .35],
}


def write_glb(groups, path, offset):
    """Small self-contained Z-up GLB, with local coordinates to retain precision."""
    binary = bytearray(); views=[]; accessors=[]; primitives=[]; materials=[]
    def accessor(values, kind):
        values=np.ascontiguousarray(values,dtype='<f4')
        while len(binary)%4: binary.append(0)
        start=len(binary); binary.extend(values.tobytes())
        views.append({'buffer':0,'byteOffset':start,'byteLength':values.nbytes,'target':34962})
        accessors.append({'bufferView':len(views)-1,'componentType':5126,'count':len(values),'type':kind,
                          'min':values.min(axis=0).tolist(),'max':values.max(axis=0).tolist()})
        return len(accessors)-1
    for kind, chunks in groups.items():
        if not chunks: continue
        triangles=np.concatenate(chunks).astype(float)-offset
        vertices=triangles.reshape(-1,3)
        normal=np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0])
        normal/=np.maximum(np.linalg.norm(normal,axis=1)[:,None],1e-12)
        normals=np.repeat(normal,3,axis=0)
        color=COLORS[kind]
        materials.append({'name':kind,'doubleSided':True,'pbrMetallicRoughness':{'baseColorFactor':color,'metallicFactor':0,'roughnessFactor':.85},'alphaMode':'BLEND' if color[3]<1 else 'OPAQUE'})
        primitives.append({'attributes':{'POSITION':accessor(vertices,'VEC3'),'NORMAL':accessor(normals,'VEC3')},'material':len(materials)-1,'mode':4})
    if not primitives: raise ValueError('IFC neobsahuje zobrazitelnou 3D geometrii.')
    metadata={'asset':{'version':'2.0','generator':'RE:BUILD IFC / IfcOpenShell; coordinates Z-up metres'},'scene':0,'scenes':[{'nodes':[0]}],
              'nodes':[{'mesh':0}],'meshes':[{'primitives':primitives}],'materials':materials,'buffers':[{'byteLength':len(binary)}],'bufferViews':views,'accessors':accessors}
    raw=json.dumps(metadata,separators=(',',':')).encode();raw+=b' '*((-len(raw))%4);binary+=b'\0'*((-len(binary))%4)
    path.write_bytes(struct.pack('<4sII',b'glTF',2,12+8+len(raw)+8+len(binary))+struct.pack('<I4s',len(raw),b'JSON')+raw+struct.pack('<I4s',len(binary),b'BIN\0')+binary)


def space_room(element, vertices, faces, offset, source_id):
    low,high=vertices[:,2].min(),vertices[:,2].max();height=float(high-low)
    if not 2<=height<=6: raise ValueError(f'výška {height:.2f} m je mimo rozsah 2–6 m')
    if np.any(np.minimum(abs(vertices[:,2]-low),abs(vertices[:,2]-high))>.03):
        raise ValueError('prostor nemá rovnou podlahu a strop stejné výšky')
    triangles=vertices[faces];bottom=triangles[np.max(abs(triangles[:,:,2]-low),axis=1)<.025]
    polys=[Polygon(t[:,:2]) for t in bottom if Polygon(t[:,:2]).area>1e-7]
    if not polys: raise ValueError('chybí vodorovná podlahová plocha')
    poly=unary_union(polys).simplify(.002,preserve_topology=True)
    if poly.geom_type!='Polygon' or not poly.is_valid or poly.area<1:
        raise ValueError('podlaha není jeden platný souvislý polygon nad 1 m²')
    if any(Polygon(r).area>.01 for r in poly.interiors):
        raise ValueError('podlaha obsahuje vnitřní otvor; MVP nepodporuje atria')
    points=[(round(x-offset[0],5),round(y-offset[1],5)) for x,y in list(orient(poly,sign=1).exterior.coords)[:-1]]
    if len(points)>100: raise ValueError('půdorys má více než 100 vrcholů')
    return Room(id='ifc-'+re.sub(r'[^a-zA-Z0-9_-]','_',element.GlobalId),name=(element.LongName or element.Name or 'Prostor IFC')[:100],
                polygon=points,height=round(height,4),elevation=round(float(low-offset[2]),4),origin='ifc',source_ids=[source_id],
                notes=[f'IFC {element.GlobalId}: podlaha a výška převzaty z IfcSpace. Stěny a plochá střecha analytického modelu jsou odvozené; ověřte návaznosti a skutečnou střechu.'])


def analyze_ifc(path, preview_path, source_id, progress=lambda text:None):
    started=time.monotonic()
    try: model=ifcopenshell.open(str(path))
    except Exception as exc: raise ValueError('Soubor nelze přečíst jako IFC: '+str(exc)[:300])
    settings=ifcopenshell.geom.settings();settings.set('use-world-coords',True)
    products=[e for e in model.by_type('IfcBuildingElement') if e.Representation]
    spaces=model.by_type('IfcSpace')
    if len(products)+len(spaces)>2000:
        raise ValueError('Lokální MVP podporuje nejvýše 2000 stavebních prvků a prostorů; exportujte menší výřez IFC.')
    meshes={};groups={};failed=[];triangles=0
    for i,element in enumerate(products+spaces):
        if time.monotonic()-started>120: raise ValueError('Čtení IFC překročilo 120 s. Exportujte menší výřez modelu.')
        if i%20==0: progress(f'Čtení IFC geometrie · {i+1}/{len(products)+len(spaces)} prvků')
        try:
            shape=ifcopenshell.geom.create_shape(settings,element)
            v=np.asarray(shape.geometry.verts,dtype=float).reshape(-1,3);f=np.asarray(shape.geometry.faces,dtype=int).reshape(-1,3)
            if not len(v) or not len(f) or not np.isfinite(v).all(): raise ValueError('prázdná nebo neplatná geometrie')
            triangles+=len(f)
            if triangles>500000: raise ValueError('IFC má více než 500 000 trojúhelníků; exportujte zjednodušený model.')
            meshes[element.id()]=(v,f)
            if not element.is_a('IfcSpace'):
                kind=next((k for k in COLORS if k not in ('other','IfcSpace') and element.is_a(k)),'other')
                groups.setdefault(kind,[]).append(v[f])
        except Exception as exc:
            if triangles>500000: raise
            failed.append({'guid':element.GlobalId,'name':element.Name,'reason':str(exc)[:200]})
    if not meshes: raise ValueError('Z IFC se nepodařilo načíst žádnou 3D geometrii.')
    space_meshes=[meshes[s.id()][0] for s in spaces if s.id() in meshes]
    anchor=np.concatenate(space_meshes or [v for v,f in meshes.values()]).min(axis=0)
    if not groups:
        groups={'IfcSpace':[meshes[s.id()][0][meshes[s.id()][1]] for s in spaces if s.id() in meshes]}
    preview_path.parent.mkdir(parents=True,exist_ok=True);write_glb(groups,preview_path,anchor)
    levels={}; rejected=[]
    for space in spaces:
        parent=space;seen=set()
        while parent and not parent.is_a('IfcBuildingStorey') and parent.id() not in seen:
            seen.add(parent.id());parent=ifcopenshell.util.element.get_aggregate(parent)
        key=parent.GlobalId if parent else 'unassigned'
        level=levels.setdefault(key,{'id':key,'name':parent.Name if parent else 'Prostory bez podlaží','rooms':[],'rejected':[],'warnings':[]})
        try:
            if space.id() not in meshes: raise ValueError('nepodařilo se načíst 3D geometrii')
            v,f=meshes[space.id()];room=space_room(space,v,f,anchor,source_id)
            level['rooms'].append(room)
        except Exception as exc:
            item={'guid':space.GlobalId,'name':space.Name,'reason':str(exc)};level['rejected'].append(item);rejected.append(item)
    openings=[e for e in products if e.is_a('IfcWindow') or e.is_a('IfcDoor')];mapped=set()
    for level in levels.values():
        rooms=level['rooms']
        for element in openings:
            if element.id() not in meshes: continue
            verts=meshes[element.id()][0]-anchor;center=verts.mean(axis=0);candidates=[]
            for room in rooms:
                if verts[:,2].min()<room.elevation-.05 or verts[:,2].max()>room.elevation+room.height+.05: continue
                for k,a in enumerate(room.polygon):
                    b=room.polygon[(k+1)%len(room.polygon)];direction=(np.array(b)-a)/np.linalg.norm(np.array(b)-a)
                    ts=(verts[:,:2]-a)@direction;start,end=float(ts.min()),float(ts.max());width=end-start
                    line=LineString([a,b]);distance=line.distance(Point(*center[:2]))
                    across=np.ptp((verts[:,:2]-a)@np.array([-direction[1],direction[0]]))
                    if distance<=.6 and across<min(.65,width*.75) and start>=-.02 and end<=line.length+.02 and width>.1:
                        candidates.append((distance,room,k,max(0,start),width))
            if not candidates: continue
            _,room,k,start,width=min(candidates,key=lambda t:t[0])
            height=float(np.ptp(verts[:,2]));sill=max(0,float(verts[:,2].min())-room.elevation)
            try:
                opening=Opening(id='ifc-opening-'+re.sub(r'[^a-zA-Z0-9_-]','_',element.GlobalId),kind='window' if element.is_a('IfcWindow') else 'door',wall=k,
                                offset=round(start,5),width=round(width,5),height=round(min(height,room.height-sill),5),sill=round(sill,5))
                if not any(o.wall==k and abs(o.offset-opening.offset)<.03 and abs(o.width-opening.width)<.03 for o in room.openings):
                    room.openings.append(opening);mapped.add(element.GlobalId)
            except ValueError: pass
        level['space_count']=len(rooms)+len(level['rejected'])
        if not rooms: level['warnings'].append('Žádný prostor tohoto podlaží nelze převést do podporovaných zón.')
        if len(rooms)>20: level['warnings'].append('Podlaží překračuje limit 20 místností.')
        if level['rejected']: level['warnings'].append('Některé prostory nebyly převedeny; tento výřez nesmí být vydáván za úplný model podlaží.')
        if rooms and (max(r.height for r in rooms)-min(r.height for r in rooms)>.001 or max(r.elevation for r in rooms)-min(r.elevation for r in rooms)>.001):
            level['warnings'].append('Výšky nebo úrovně podlah se liší; energetický model vyžaduje ruční úpravu.')
        level['rooms']=[r.model_dump(mode='json') for r in rooms]
    unassigned=[{'guid':e.GlobalId,'name':e.Name,'kind':e.is_a()} for e in openings if e.GlobalId not in mapped]
    warnings=['IFC náhled zachovává skutečné stavební prvky. Analytické zóny jsou odvozené pouze z IfcSpace; materiály ani U se automaticky nepřebírají.']
    if not spaces: warnings.append('IFC nemá IfcSpace: 3D model lze prohlížet, ale energetické zóny je nutné doplnit z RoomPlan nebo dokumentace.')
    if failed: warnings.append(f'{len(failed)} prvků nemá čitelnou geometrii; náhled je neúplný.')
    if unassigned: warnings.append(f'{len(unassigned)} oken/dveří nebylo spolehlivě přiřazeno k analytickým zónám; zkontrolujte úplnost otvorů.')
    return {'schema':model.schema,'source_asset_id':source_id,'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'origin_offset_m':anchor.tolist(),'products':len(products),'spaces':len(spaces),'triangles':triangles,
            'storeys':list(levels.values()),'failed_elements':failed,'unmapped_openings':unassigned,'warnings':warnings}
