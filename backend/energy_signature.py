"""Conservative physical-input identity for reuse after harmless mesh reindexing.

All solver fields remain strict except diagnostic verbosity and independent
context surface names/redundant collinear nodes. Coordinate canonicalization is
9 decimal places (nanometre), far below the 1e-7 m mesh certification bound.
No materials, schedules, thermal vertices, weather or shadow settings ignored.
"""
import copy,hashlib,json
import numpy as np


def canonical(model):
    p=copy.deepcopy(dict(model))
    diagnostics=[]
    for item in p.pop('Output:Diagnostics',{}).values():
        diagnostics.extend(d for d in item.get('diagnostics',[]) if d['key'] not in ('DisplayExtraWarnings','DisplayAdvancedReportVariables'))
    if diagnostics:p['Output:Diagnostics']={'physical':{'diagnostics':sorted(diagnostics,key=lambda d:d['key'])}}
    # Context names could be referenced by these objects; require strict IDs then.
    if any(k.startswith('ShadingProperty:') for k in p):return p
    for kind in ['Shading:Building:Detailed','Shading:Site:Detailed']:
        if kind not in p:continue
        result=[]
        for raw in p[kind].values():
            vv=np.array([[v['vertex_'+a+'_coordinate'] for a in 'xyz'] for v in raw['vertices']]);ring=list(vv)
            while len(ring)>3:
                removed=False
                for i,q in enumerate(ring):
                    a,b=ring[i-1],ring[(i+1)%len(ring)];u=b-a;ll=float(u@u)
                    if ll<1e-20:continue
                    t=float((q-a)@u/ll)
                    if 0<=t<=1 and np.linalg.norm(q-(a+t*u))<1e-8:
                        ring.pop(i);removed=True;break
                if not removed:break
            coords=[tuple(round(float(v),9) for v in q) for q in ring]
            start=min(range(len(coords)),key=lambda i:coords[i]);coords=coords[start:]+coords[:start]
            result.append({**raw,'number_of_vertices':len(coords),'vertices':coords})
        p[kind]=sorted(result,key=lambda v:json.dumps(v,sort_keys=True))
    return p


def signature(model):return hashlib.sha256(json.dumps(canonical(model),sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
