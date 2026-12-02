"""Synthetic native-shaped RoomPlan fixture, explicitly not a measured scan."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.models import demo_document

rooms=[]
for room in demo_document('sample').rooms:
    xs=[p[0] for p in room.polygon];ys=[p[1] for p in room.polygon]
    cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
    floor={'identifier':room.id+'-floor','dimensions':[max(xs)-min(xs),max(ys)-min(ys),0],
           'transform':[1,0,0,0,0,0,-1,0,0,1,0,0,cx,0,-cy,1]}
    walls=[]
    import math
    for i,a in enumerate(room.polygon):
        b=room.polygon[(i+1)%len(room.polygon)];length=math.dist(a,b);dx=(b[0]-a[0])/length;dy=(b[1]-a[1])/length
        walls.append({'identifier':f'{room.id}-wall-{i}','dimensions':[length,room.height,0],
                      'transform':[dx,0,-dy,0,0,1,0,0,dy,0,dx,0,(a[0]+b[0])/2,room.height/2,-(a[1]+b[1])/2,1]})
    windows=[]
    for o in room.openings:
        a=room.polygon[o.wall];b=room.polygon[(o.wall+1)%len(room.polygon)];length=math.dist(a,b);t=(o.offset+o.width/2)/length
        transform=walls[o.wall]['transform'].copy();transform[12:15]=[a[0]+t*(b[0]-a[0]),o.sill+o.height/2,-a[1]-t*(b[1]-a[1])]
        windows.append({'identifier':o.id,'dimensions':[o.width,o.height,0],'transform':transform,'parentIdentifier':walls[o.wall]['identifier']})
    rooms.append({'name':room.name,'walls':walls,'floors':[floor],'windows':windows,'doors':[]})
path=Path(__file__).parent/'demo-roomplan.json';path.write_text(json.dumps({'_note':'SYNTHETIC DEMO — not a measured building','rooms':rooms},ensure_ascii=False,indent=2));print(path)
