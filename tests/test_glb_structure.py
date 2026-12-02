import json
import struct
import numpy as np
import pytest
from backend.glb_structure import analyze
from backend.models import Document
from backend.geometry import validate


def fixture(path,invalid_floor=False,stair=False,door=False,window=False):
    binary=bytearray();views=[];accessors=[];nodes=[];meshes=[]
    faces=np.array([[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]],dtype='<u4')
    def box(name,x0,y0,z0,x1,y1,z1):
        v=np.array([[x0,y0,z0],[x1,y0,z0],[x1,y1,z0],[x0,y1,z0],[x0,y0,z1],[x1,y0,z1],[x1,y1,z1],[x0,y1,z1]],dtype='<f4')
        if name=='Floor0' and invalid_floor:v[0,0]=float('nan')
        v=v[:,[0,2,1]].copy();v[:,2]*=-1
        attrs=[]
        for arr,component,typ,count in [(v,5126,'VEC3',len(v)),(faces,5125,'SCALAR',faces.size)]:
            views.append({'buffer':0,'byteOffset':len(binary),'byteLength':arr.nbytes});binary.extend(arr.tobytes())
            accessors.append({'bufferView':len(views)-1,'componentType':component,'type':typ,'count':count});attrs.append(len(accessors)-1)
        nodes.append({'name':name,'mesh':len(meshes),'translation':[10,0,0]})
        meshes.append({'primitives':[{'attributes':{'POSITION':attrs[0]},'indices':attrs[1]}]})
    box('Floor0',0,0,-.16,4,5,0)
    box('Wall0',0,0,0,4,.1,2 if stair else 3)
    box('Wall1',3.9,0,0,4,5,2 if stair else 3)
    box('Wall2',0,4.9,0,4,5,5 if stair else 3)
    box('Wall3',0,0,0,.1,5,5 if stair else 3)
    if door:box('Door0',0,2,0,.1,3,2.1)
    if window:box('Window0',1,0,1,2,.1,2)
    g={'asset':{'version':'2.0','generator':'test'},'scene':0,'scenes':[{'nodes':list(range(len(nodes)))}],'nodes':nodes,'meshes':meshes,'buffers':[{'byteLength':len(binary)}],'bufferViews':views,'accessors':accessors}
    raw=json.dumps(g).encode();raw+=b' '*((-len(raw))%4)
    path.write_bytes(struct.pack('<4sII',b'glTF',2,12+8+len(raw)+8+len(binary))+struct.pack('<I4s',len(raw),b'JSON')+raw+struct.pack('<I4s',len(binary),b'BIN\0')+binary)


def test_named_glb_floor_uses_actual_triangles_and_world_transform(tmp_path):
    path=tmp_path/'floor.glb';fixture(path);r=analyze(path,'source')
    floor=r['floors'][0];assert floor['valid'] and floor['area_m2']==pytest.approx(20)
    assert floor['height_m']==pytest.approx(3)
    room=floor['room'];assert min(p[0] for p in room['polygon'])==10
    assert room['source_ids']==['source'] and room['elevation']==0
    assert validate(Document(id='test',name='Draft',rooms=[room]))['valid']


def test_corrupt_glb_floor_is_reported_without_inventing_footprint(tmp_path):
    path=tmp_path/'nan.glb';fixture(path,invalid_floor=True);r=analyze(path,'source')
    assert r['geometry_issues']==[{'element':'Floor0','invalid_vertices':1}]
    assert not r['floors'][0]['valid'] and r['floors'][0]['room'] is None


def test_glb_ambiguous_stair_heights_are_not_flattened(tmp_path):
    path=tmp_path/'stairs.glb';fixture(path,stair=True);r=analyze(path,'source')
    assert not r['floors'][0]['valid'] and 'schodiště' in r['floors'][0]['reason']
