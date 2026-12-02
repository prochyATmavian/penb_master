"""Inspect named architectural GLB parts; never invent missing floor geometry."""
import json
import struct
from collections import Counter
from pathlib import Path
import numpy as np
from shapely.geometry import Polygon, LineString, Point
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from .models import Room, Opening


COMPONENTS={5120:np.dtype('i1'),5121:np.dtype('u1'),5122:np.dtype('<i2'),5123:np.dtype('<u2'),5125:np.dtype('<u4'),5126:np.dtype('<f4')}
SIZES={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}


def geometry(path):
    raw=Path(path).read_bytes()
    if len(raw)<20 or raw[:4]!=b'glTF' or struct.unpack_from('<I',raw,4)[0]!=2 or struct.unpack_from('<I',raw,8)[0]!=len(raw):
        raise ValueError('Neplatný GLB 2.0.')
    chunks={};cursor=12
    while cursor<len(raw):
        size,kind=struct.unpack_from('<I4s',raw,cursor);cursor+=8
        if cursor+size>len(raw):raise ValueError('GLB obsahuje neúplný blok.')
        chunks[kind]=raw[cursor:cursor+size];cursor+=size
    doc=json.loads(chunks[b'JSON']);data=chunks.get(b'BIN\0',b'')
    if any(e.get('uri') for e in doc.get('buffers',[])): raise ValueError('GLB musí mít interní binární buffer.')
    if len(doc.get('nodes',[]))>2000:raise ValueError('GLB přesahuje 2000 uzlů.')
    def accessor(index):
        a=doc['accessors'][index]
        if 'sparse' in a or 'bufferView' not in a:raise ValueError('Řídké GLB accessors nejsou podporované.')
        v=doc['bufferViews'][a['bufferView']]
        if v.get('buffer',0)!=0:raise ValueError('Podporovaný je jeden interní GLB buffer.')
        dtype=COMPONENTS[a['componentType']];width=SIZES[a['type']];count=a['count'];stride=v.get('byteStride',dtype.itemsize*width)
        start=v.get('byteOffset',0)+a.get('byteOffset',0)
        if count<0 or count>2_000_000 or stride<width*dtype.itemsize or start<0 or (count and start+(count-1)*stride+width*dtype.itemsize>len(data)):
            raise ValueError('GLB accessor je mimo binární buffer.')
        return np.ndarray((count,width),dtype=dtype,buffer=data,offset=start,strides=(stride,dtype.itemsize)).copy()
    result=[];visited=set();total_vertices=0
    def visit(index,parent):
        nonlocal total_vertices
        if index in visited:raise ValueError('GLB scéna obsahuje cyklus nebo sdílený uzel.')
        visited.add(index);node=doc['nodes'][index]
        if 'matrix' in node:local=np.asarray(node['matrix'],float).reshape(4,4,order='F')
        else:
            x,y,z,w=node.get('rotation',[0,0,0,1]);local=np.eye(4)
            local[:3,:3]=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])@np.diag(node.get('scale',[1,1,1]))
            local[:3,3]=node.get('translation',[0,0,0])
        transform=parent@local
        if not np.isfinite(transform).all():raise ValueError('Neplatná transformace GLB.')
        if 'mesh' in node:
            mesh=doc['meshes'][node['mesh']];vertices=[];triangles=[];offset=0
            for primitive in mesh['primitives']:
                if primitive.get('mode',4)!=4 or primitive.get('extensions'):raise ValueError('Podporované jsou nekomprimované trojúhelníkové GLB meshe.')
                v=accessor(primitive['attributes']['POSITION']).astype(float)
                total_vertices+=len(v)
                if total_vertices>2_000_000:raise ValueError('GLB přesahuje limit 2 milionů vrcholů pro analýzu.')
                if v.shape[1]!=3:raise ValueError('POSITION musí být VEC3.')
                v=(np.column_stack([v,np.ones(len(v))])@transform.T)[:,:3]
                f=accessor(primitive['indices']).ravel().astype(int) if 'indices' in primitive else np.arange(len(v))
                if len(f)%3 or (len(f) and (f.min()<0 or f.max()>=len(v))):raise ValueError('Neplatné indexy GLB.')
                vertices.append(v);triangles.append(f.reshape(-1,3)+offset);offset+=len(v)
            if vertices:
                v=np.concatenate(vertices);f=np.concatenate(triangles)
                # glTF Y-up -> canonical right-handed Z-up, in glTF metres.
                v=v[:,[0,2,1]];v[:,1]*=-1
                result.append({'name':node.get('name') or mesh.get('name') or f'Node{index}','vertices':v,'faces':f,'invalid_vertices':int((~np.isfinite(v).all(1)).sum())})
        for child in node.get('children',[]):visit(child,transform)
    roots=doc.get('scenes',[{}])[doc.get('scene',0)].get('nodes',[])
    if not roots:raise ValueError('GLB nemá výchozí scénu.')
    for index in roots:visit(index,np.eye(4))
    return doc,result


def analyze(path,source_id):
    doc,parts=geometry(path);counts=Counter();issues=[];floors=[]
    for p in parts:
        kind=next((k for k in ('Wall','Floor','Window','Door') if p['name'].lower().startswith(k.lower())),'Other');p['kind']=kind;counts[kind]+=1
        if p['invalid_vertices']:issues.append({'element':p['name'],'invalid_vertices':p['invalid_vertices']})
    for floor in [p for p in parts if p['kind']=='Floor']:
        record={'name':floor['name'],'valid':False,'reason':None,'room':None}
        try:
            if floor['invalid_vertices']:raise ValueError('Podlaha obsahuje neplatné souřadnice NaN/Infinity; její tvar nelze bezpečně rekonstruovat.')
            v=floor['vertices'];top=float(v[:,2].max());tri=v[floor['faces']]
            if len(tri)>100_000:raise ValueError('Podlaha přesahuje limit 100 000 trojúhelníků pro analýzu.')
            polygons=[Polygon(t[:,:2]) for t in tri if np.max(abs(t[:,2]-top))<.005 and Polygon(t[:,:2]).area>1e-7]
            polygon=unary_union(polygons).simplify(.002,preserve_topology=True)
            if polygon.geom_type!='Polygon' or not polygon.is_valid or polygon.area<1:raise ValueError('Horní plocha podlahy není jeden platný polygon.')
            if any(Polygon(r).area>.01 for r in polygon.interiors):raise ValueError('Podlaha má vnitřní otvory; současný energetický model je nepodporuje.')
            walls=[p for p in parts if p['kind']=='Wall' and not p['invalid_vertices'] and abs(p['vertices'][:,2].min()-top)<.04]
            heights=[float(np.ptp(w['vertices'][:,2])) for w in walls if 2<=np.ptp(w['vertices'][:,2])<=6]
            if not heights:raise ValueError('Nelze doložit výšku podlaží z jeho stěn.')
            # A wall cut below a window/door is not an independent ceiling
            # measurement. Require a clear majority of matching full heights.
            groups=[]
            for h in sorted(heights):
                if not groups or h-np.median(groups[-1])>.03:groups.append([h])
                else:groups[-1].append(h)
            dominant=max(groups,key=len)
            if len(dominant)<max(2,len(heights)*.7):raise ValueError('Výšky stěn nemají jednoznačnou převládající úroveň; může jít o schodiště nebo šikmý strop.')
            height=float(np.median(dominant))
            points=list(orient(polygon,sign=1).exterior.coords)[:-1]
            notes=[f'GLB {floor["name"]}: půdorys převzat z horních trojúhelníků podlahy; glTF souřadnice interpretovány v metrech, ověřte jednu známou délku.',
                   f'Výška {height:.4f} m je medián převládající skupiny {len(dominant)} z {len(heights)} stěn se stejnou podlahou; ostatní kratší části nejsou použity jako výška stropu.',
                   'Jedna agregovaná testovací zóna pro vybranou podlahu: vnitřní příčky a členění místností nejsou rekonstruované. Nejde o celý dům.',
                   'Strop nad testovací zónou je odvozený vodorovný povrch. Způsob napojení na sousední podlaží zatím není modelovaný.']
            room=Room(id='glb-'+floor['name'].lower(),name=f'{floor["name"]} · pracovní zóna podlaží',polygon=[(round(x,5),round(y,5)) for x,y in points],height=round(height,4),
                      elevation=round(top,4),origin='documents',source_ids=[source_id],notes=notes)
            unmapped=[]
            for opening in [p for p in parts if p['kind'] in ('Door','Window') and not p['invalid_vertices']]:
                verts=opening['vertices'];low,high=verts[:,2].min(),verts[:,2].max()
                if low<top-.03 or high>top+height+.03:continue
                center=verts.mean(0);candidates=[]
                for k,a in enumerate(room.polygon):
                    b=room.polygon[(k+1)%len(room.polygon)];line=LineString([a,b]);direction=(np.array(b)-a)/line.length
                    along=(verts[:,:2]-a)@direction;across=(verts[:,:2]-a)@np.array([-direction[1],direction[0]])
                    start,end=float(along.min()),float(along.max());distance=line.distance(Point(*center[:2]))
                    if distance<=.25 and np.ptp(across)<.4 and start>=-.015 and end<=line.length+.015:
                        candidates.append((distance,k,max(0,start),end-start))
                if not candidates:unmapped.append(opening['name']);continue
                _,wall,start,width=min(candidates)
                room.openings.append(Opening(id='glb-'+opening['name'].lower(),kind=opening['kind'].lower(),wall=wall,offset=round(start,5),width=round(width,5),height=round(float(high-low),5),sill=round(max(0,float(low-top)),5)))
            if unmapped:room.notes.append('Otvory mimo obvod pracovní zóny nebyly přiřazeny: '+', '.join(unmapped)+'. Mohou to být vnitřní dveře nebo nejasné návaznosti; ověřit.')
            record.update(valid=True,area_m2=polygon.area,elevation_m=top,height_m=height,matched_walls=len(heights),room=room.model_dump(mode='json'),unmapped_openings=unmapped)
        except ValueError as exc:record['reason']=str(exc)
        floors.append(record)
    return {'generator':doc.get('asset',{}).get('generator'),'source_asset_id':source_id,'coordinate_conversion':'glTF (x,y,z) -> canonical (x,-z,y); metres',
            'counts':dict(counts),'geometry_issues':issues,'floors':floors,
            'limitations':['Pojmenované prvky GLB slouží k návrhu; názvy nejsou plnohodnotná sémantika BIM.',
                           'Podlahy se převádějí jednotlivě do agregované zóny; automatické členění na místnosti a vícepodlažní energetika nejsou součástí tohoto testu.']}
