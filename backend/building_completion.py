"""Evidence-linked parametric building completion, with immutable scan sources.

Codex supplies a reviewed recipe. A deterministic geometry compiler regenerates
it quickly; changing photo bindings invalidates that review instead of silently
pretending to run a vision model. The visual building is not an energy model.
"""
import hashlib
import copy
import json
import math
import time
from collections import Counter
from pathlib import Path
import numpy as np
from shapely import constrained_delaunay_triangles
from shapely.geometry import Polygon,Point,LineString,box
from shapely.geometry.polygon import orient
from shapely.ops import triangulate,unary_union,split
from . import store
from .scan_repair import rigid


def stamp(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def room_snapshot(doc):
    return [r.model_dump(include={'id','polygon','height','elevation','story','openings'}) for r in doc.rooms]


def geometry_hash(doc):return stamp(room_snapshot(doc))


def frame(doc,wall_thickness=.25):
    rooms=sorted(doc.rooms,key=lambda r:r.elevation)
    if not rooms:raise ValueError('Nejprve importujte scan budovy.')
    ref=next((r for r in rooms if r.id==(doc.reconstruction or {}).get('scan_repair_history',[{}])[-1].get('reference_room_id')),rooms[len(rooms)//2]) if (doc.reconstruction or {}).get('scan_repair_history') else rooms[len(rooms)//2]
    if isinstance(wall_thickness,dict):
        base=orient(Polygon(ref.polygon).minimum_rotated_rectangle,sign=1);vs=list(base.exterior.coords)[:-1];offset=[]
        for a,b in zip(vs,vs[1:]+vs[:1]):
            u=np.array(b)-a;u/=np.linalg.norm(u);normal=np.array([u[1],-u[0]])
            key='front' if normal[1]>.7 else 'back' if normal[1]<-.7 else 'right' if normal[0]>.7 else 'left'
            t=wall_thickness.get('facade-'+key,.25);offset.append((np.array(a)+normal*t,u))
        points=[]
        for i,(a,u) in enumerate(offset):
            b,v=offset[i-1];t=np.linalg.solve(np.column_stack([u,-v]),b-a)[0];points.append(a+u*t)
        p=orient(Polygon(points),sign=1)
    else:p=orient(Polygon(ref.polygon).minimum_rotated_rectangle.buffer(wall_thickness,join_style=2),sign=1)
    vertices=list(p.exterior.coords)[:-1]
    # Relative model directions, not geographic north. Street/yard names are
    # evidence-linked labels, never inferred from the uncalibrated north setting.
    edges=[]
    for a,b in zip(vertices,vertices[1:]+vertices[:1]):
        u=np.asarray(b)-a;u/=np.linalg.norm(u);normal=np.array([u[1],-u[0]])
        key='front' if normal[1]>.7 else 'back' if normal[1]<-.7 else 'right' if normal[0]>.7 else 'left'
        edges.append(dict(id='facade-'+key,kind='facade',name={'front':'Fasáda do ulice / +Y','back':'Zadní fasáda / −Y','left':'Boční fasáda / −X','right':'Boční fasáda / +X'}[key],a=list(map(float,a)),b=list(map(float,b)),normal=normal.tolist()))
    return p,edges


def catalog(doc):
    _,edges=frame(doc)
    items=[{k:e[k] for k in ('id','kind','name')} for e in edges]+[dict(id='roof',kind='roof',name='Střecha')]
    levels=sorted(doc.rooms,key=lambda r:r.elevation)
    for low,high in zip(levels,levels[1:]):
        items.extend([dict(id=f'slab-{low.id}-{high.id}',kind='slab',name=f'Strop · úroveň {low.story} → {high.story}'),
                      dict(id=f'stair-{low.id}-{high.id}',kind='stair',name=f'Schodiště · úroveň {low.story} → {high.story}')])
    items.append(dict(id='terrain',kind='terrain',name='Terén a zapuštění do svahu'))
    items.append(dict(id='base-slab',kind='slab',name='Podlaha nejnižšího podlaží'))
    return items


def binding_signature(doc):
    bindings=(doc.reconstruction or {}).get('photo_bindings',[])
    return stamp(sorted(bindings,key=lambda b:b['asset_id']))


def bind_photos(doc,bindings):
    photos={e['id']:e for e in doc.evidence if e['kind']=='photo' and not e.get('generated')};parts={p['id'] for p in catalog(doc)}
    if len({b['asset_id'] for b in bindings})!=len(bindings):raise ValueError('Fotografie má duplicitní přiřazení.')
    checked=[]
    for item in bindings:
        if item['asset_id'] not in photos or not set(item['part_ids'])<=parts:raise ValueError('Přiřaďte nahranou fotografii k existující části budovy.')
        checked.append(dict(**item,source_sha256=photos[item['asset_id']]['sha256']))
    draft=doc.model_copy(deep=True);draft.reconstruction=draft.reconstruction or {};draft.reconstruction['photo_bindings']=checked
    if draft.building:draft.building['status']='stale'
    draft.approved_revision=None
    return draft


def fit_roof_photo(doc, fit):
    """Planar rectification using an AI-identified scanned rectangular window.

    A weak single-photo proposal: lens distortion, corner localization and the
    scan-to-photo correspondence are not a calibrated photogrammetric survey.
    """
    opening=next((o for r in doc.rooms for o in r.openings if o.id==fit['opening_id']),None)
    if not opening:raise ValueError('Kalibrační okno neexistuje ve scanu.')
    source=np.asarray(fit['window_corners'],float)
    target=np.array([[0,opening.height],[opening.width,opening.height],[opening.width,0],[0,0]])
    a=[];b=[]
    for (x,y),(u,v) in zip(source,target):
        a.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
    try:h=np.r_[np.linalg.solve(a,b),1.].reshape(3,3)
    except np.linalg.LinAlgError:raise ValueError('Body kalibrace fotografie jsou degenerované.')
    trace=[]
    for xy in fit['roof_trace']:
        q=h@[*xy,1.]
        if abs(q[2])<1e-8:raise ValueError('Střešní bod je mimo použitelnou perspektivní projekci.')
        trace.append((q[:2]/q[2]).tolist())
    front,ridge,back=np.asarray(trace)
    span=back[0]-front[0]
    if abs(span)<.5:raise ValueError('Střešní hrany nelze z této kalibrace rozlišit.')
    position=float((ridge[0]-front[0])/span);rise=float((ridge[1]-front[1])/abs(span));back_delta=float((back[1]-front[1])/abs(span))
    if not .15<position<.85 or rise<=0 or rise<=back_delta:raise ValueError('Z fotografie nevychází použitelný sedlový profil; zkontrolujte korespondenci okna a hrany.')
    slopes=[math.degrees(math.atan2(rise,position)),math.degrees(math.atan2(rise-back_delta,1-position))]
    if any(not 2<s<60 for s in slopes):raise ValueError('Odhad sklonu z fotografie je mimo použitelný rozsah.')
    return dict(asset_id=fit['asset_id'],opening_id=opening.id,window_width_m=opening.width,window_height_m=opening.height,
                window_corners=source.tolist(),roof_trace=fit['roof_trace'],rectified_trace=trace,homography=h.tolist(),
                ridge_fraction=position,rise_per_span=rise,back_delta_per_span=back_delta,pitches_deg=slopes,
                uncertainty='Single-photo planar fit with AI-localized corners and assumed window correspondence. Perspective corrected, lens distortion and corner error uncalibrated. Shape scaled to scan footprint; metric slope remains provisional.')


def save_recipe(doc,parameters,decisions,agent):
    parameters=copy.deepcopy(parameters)
    bindings=(doc.reconstruction or {}).get('photo_bindings',[])
    assigned={b['asset_id']:set(b['part_ids']) for b in bindings};parts={p['id'] for p in catalog(doc)}
    if not bindings:raise ValueError('Nejprve přiřaďte fotografie k částem budovy.')
    if not decisions or not any(d['part_id']=='roof' for d in decisions):raise ValueError('Návrh vyžaduje posouzení střechy proti fotografiím.')
    for d in decisions:
        if d['part_id'] not in parts or not d['source_ids'] or any(d['part_id'] not in assigned.get(s,set()) for s in d['source_ids']):
            raise ValueError('Rozhodnutí musí odkazovat na fotografie přiřazené k dané části.')
    boundary_ids={e['id'] for e in frame(doc)[1]}
    if not set(parameters.get('facade_boundaries',{}))<=boundary_ids:raise ValueError('Neznámá fasáda v okrajových podmínkách.')
    reviewed={d['part_id'] for d in decisions}
    if any(v=='party' and k not in reviewed for k,v in parameters.get('facade_boundaries',{}).items()):raise ValueError('Společná stěna vyžaduje zdokumentované rozhodnutí a zdrojovou fotografii.')
    if parameters.get('terrain') and parameters['terrain']['enabled'] and 'terrain' not in reviewed:raise ValueError('Terén vyžaduje zdokumentované fotografické podklady a nejistoty.')
    for fit in parameters.get('facade_photo_fits',[]):
        if fit['part_id'] not in assigned.get(fit['asset_id'],set()):raise ValueError('Fotografie kalibrace musí být přiřazená k dané fasádě.')
    if any(g['part_id'] not in reviewed for g in parameters.get('opening_groups',[])):raise ValueError('Seskupení oken musí mít fotografické rozhodnutí pro fasádu.')
    if parameters.get('roof_photo_fit'):
        fit=parameters['roof_photo_fit']
        if 'roof' not in assigned.get(fit['asset_id'],set()):raise ValueError('Kalibrační snímek musí být přiřazen ke střeše.')
        parameters['roof_profile']=fit_roof_photo(doc,fit)
        parameters['roof_pitch_deg']=parameters['roof_profile']['pitches_deg'][0]
    if parameters.get('roof_scan_fit'):
        from . import roof_geometry
        parameters['roof_scan_profile']=roof_geometry.fit(doc)
        parameters['roof_kind']='gable';parameters['roof_pitch_deg']=parameters['roof_scan_profile']['pitch_deg']
    draft=doc.model_copy(deep=True)
    draft.reconstruction['completion_recipe']=dict(parameters=parameters,decisions=decisions,reviewed_by=agent,bindings_signature=binding_signature(doc),
                                                   geometry_hash=geometry_hash(doc),created=store.now(),role='AI-reviewed proposal; metric parameters labelled as assumptions unless scanned')
    if draft.building:draft.building['status']='stale'
    draft.approved_revision=None
    return draft


def status(doc):
    if (doc.building or {}).get('scan_thermal'):
        from .scan_thermal import current
        ready=current(doc)
        return dict(revision=doc.revision,parts=[{k:p[k] for k in ('id','kind','name')} for p in doc.building['parts']],bindings=[],recipe=(doc.zoning or {}).get('parameters'),recipe_current=ready,building_current=ready,building=doc.building,ai_provider='Registrované GLB + explicitní fotografické vazby',message='Společné fyzické a tepelné otvory; pracovní zóny a neověřené návaznosti jsou označené.')
    if (doc.reconstruction or {}).get('method')=='document-building':
        from .document_building import status as document_status
        return document_status(doc)
    recipe=(doc.reconstruction or {}).get('completion_recipe')
    ready=bool(recipe and recipe['bindings_signature']==binding_signature(doc) and recipe['geometry_hash']==geometry_hash(doc))
    current=bool(doc.building and doc.building['status']=='draft' and doc.building['geometry_hash']==geometry_hash(doc) and ready and doc.building.get('recipe_signature')==stamp(recipe))
    return dict(revision=doc.revision,parts=catalog(doc),bindings=(doc.reconstruction or {}).get('photo_bindings',[]),recipe=recipe,
                recipe_current=ready,building_current=current,building=doc.building,
                ai_provider='Codex / MCP · uložené posouzení skutečných fotografií',
                message='Připraveno k rychlému přegenerování z uloženého AI návrhu.' if ready else 'Fotografie musí posoudit Codex a uložit návrh; lokální generátor fotografie sám neinterpretuje.')


def mesh_from_polygon(polygon,low,high,mapper=None):
    """Closed extrusion, including true floor openings and wall apertures."""
    from shapely import set_precision
    polygon=set_precision(polygon,.0000001)
    vertices=[];faces=[];ids={}
    def vertex(x,y,z):
        point=mapper(x,y,z) if mapper else (x,y,z)
        key=tuple(round(float(v),8) for v in point)
        if key not in ids:ids[key]=len(vertices);vertices.append(list(key))
        return ids[key]
    polygons=list(polygon.geoms) if polygon.geom_type=='MultiPolygon' else [polygon]
    for poly in polygons:
        if poly.is_empty or poly.area<1e-8:continue
        poly=orient(poly,sign=1)
        triangles=list(constrained_delaunay_triangles(poly).geoms)
        if abs(sum(t.area for t in triangles)-poly.area)>1e-5:raise ValueError('Triangulace konstrukce nepokrývá její polygon.')
        for triangle in triangles:
            coords=list(orient(triangle,sign=1).exterior.coords)[:3]
            faces.append([vertex(x,y,low(x,y) if callable(low) else low) for x,y in reversed(coords)])
            faces.append([vertex(x,y,high(x,y) if callable(high) else high) for x,y in coords])
        for ring in [poly.exterior,*poly.interiors]:
            points=list(ring.coords)
            for (x,y),(xx,yy) in zip(points,points[1:]):
                a=vertex(x,y,low(x,y) if callable(low) else low);b=vertex(xx,yy,low(xx,yy) if callable(low) else low)
                c=vertex(xx,yy,high(xx,yy) if callable(high) else high);d=vertex(x,y,high(x,y) if callable(high) else high)
                faces.extend([[a,b,c],[a,c,d]])
    signed=sum(float(np.dot(vertices[f[0]],np.cross(vertices[f[1]],vertices[f[2]])))/6 for f in faces)
    if signed<0:faces=[list(reversed(f)) for f in faces]
    return vertices,faces


def closure(vertices,faces):
    edges=Counter(tuple(sorted((f[i],f[(i+1)%3]))) for f in faces for i in range(3))
    signed=sum(float(np.dot(vertices[f[0]],np.cross(vertices[f[1]],vertices[f[2]])))/6 for f in faces)
    return dict(boundary_edges=sum(v==1 for v in edges.values()),nonmanifold_edges=sum(v>2 for v in edges.values()),volume_m3=abs(signed))


def source_stairs(doc):
    evidence=next((e for e in doc.evidence if e['id'] in (doc.reconstruction or {}).get('source_ids',[]) and e['kind']=='roomplan'),None)
    if not evidence:return []
    raw=json.loads((store.DATA/'evidence'/doc.id/evidence['id']/evidence['filename']).read_text())
    result=[]
    for i,item in enumerate(raw.get('rooms') or [raw]):
        rid=f'room-{i+1}';surfaces=[s for s in doc.reconstruction.get('roomplan_report',{}).get('source_surfaces',[]) if s['room_id']==rid]
        pairs=[(a,b) for s in surfaces for a,b in zip(s['vertices'],s.get('working_vertices',s['vertices']))]
        r,t=rigid(np.asarray([a[:2] for a,b in pairs]),np.asarray([b[:2] for a,b in pairs])) if pairs else (np.eye(2),np.zeros(2))
        for o in item.get('objects',[]):
            if 'stairs' not in o.get('category',{}):continue
            m=np.asarray(o['transform'],float).reshape(4,4,order='F');c=np.array([m[0,3],-m[2,3]])@r.T+t
            axis=np.array([m[0,2],-m[2,2]])@r.T
            result.append(dict(room_id=rid,identifier=o.get('identifier'),dimensions=o['dimensions'],center=[float(c[0]),float(c[1]),float(m[1,3])],axis=axis.tolist(),confidence=o.get('confidence'),source_id=evidence['id']))
    return result


def homography(source,target):
    a=[];b=[]
    for (x,y),(u,v) in zip(source,target):
        a.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
    try:return np.r_[np.linalg.solve(a,b),1.].reshape(3,3)
    except np.linalg.LinAlgError:raise ValueError('Body kalibrace fotografie jsou degenerované.')


def fit_apertures(apertures,parameters,edges,decisions):
    """Rectify only explicitly identified windows; never alter raw RoomPlan."""
    original={o['id']:o for o in apertures};result=copy.deepcopy(apertures);audit=[];used=set()
    def originals(item):
        ids=item['opening_ids']
        if len(set(ids))!=len(ids) or used.intersection(ids) or any(i not in original for i in ids):raise ValueError('Fotografický návrh má duplicitní nebo neexistující zdrojové otvory.')
        source=[original[i] for i in ids]
        if len({o['room_id'] for o in source})!=1 or any(o['part_id']!=item['part_id'] or o['kind']!='window' for o in source):raise ValueError('Seskupené výplně musí být okna stejné fasády a podlaží.')
        if item['id'] in {o['id'] for o in result} and item['id'] not in ids:raise ValueError('ID nové výplně již existuje.')
        used.update(ids);return source
    def replace(item,source,bounds,provenance,asset_id=None,residual=None):
        nonlocal result
        offset,z,width,height=bounds
        length=np.linalg.norm(np.asarray(next(e for e in edges if e['id']==item['part_id'])['b'])-next(e for e in edges if e['id']==item['part_id'])['a'])
        if width<.1 or height<.1 or offset<.03 or offset+width>length-.03:raise ValueError('Fotografický návrh otvoru překračuje fasádu nebo má neplatnou velikost.')
        segments=item.get('segments') or [dict(start=0.,end=1.,fill='glass')]
        if abs(segments[0]['start'])>1e-8 or abs(segments[-1]['end']-1)>1e-8 or any(abs(a['end']-b['start'])>1e-8 for a,b in zip(segments,segments[1:])):raise ValueError('Segmenty musí souvisle pokrýt celou výplň.')
        value=dict(id=item['id'],part_id=item['part_id'],room_id=source[0]['room_id'],kind='window',offset=float(offset),z=float(z),width=float(width),height=float(height),
                   source_ids=list(dict.fromkeys(sum([o['source_ids'] for o in source],[])+([asset_id] if asset_id else decisions.get(item['part_id'],{}).get('source_ids',[])))),
                   source_opening_ids=item['opening_ids'],segments=segments,provenance=provenance,
                   glazed_area_m2=float(width*height*sum(s['end']-s['start'] for s in segments if s['fill']=='glass')),
                   uncertainty='Photo-to-scan correspondence and frame localization provisional; structural opening includes opaque panels separately from glazed area.')
        result=[o for o in result if o['id'] not in item['opening_ids']]+[value]
        audit.append(dict(id=item['id'],source_opening_ids=item['opening_ids'],before=source,after=value,asset_id=asset_id,rectangle_residual_m=residual,method=provenance))
    for fit in parameters.get('facade_photo_fits',[]):
        anchor=original.get(fit['anchor_opening_id'])
        if not anchor or anchor['part_id']!=fit['part_id']:raise ValueError('Kalibrační otvor nepatří k přiřazené fasádě.')
        x,z,w,h=anchor['offset'],anchor['z'],anchor['width'],anchor['height']
        matrix=homography(fit['anchor_corners'],[[x,z+h],[x+w,z+h],[x+w,z],[x,z]])
        for target in fit['openings']:
            item={**target,'part_id':fit['part_id']};source=originals(item)
            points=[]
            for uv in target['corners']:
                q=matrix@[*uv,1.]
                if abs(q[2])<1e-8:raise ValueError('Otvor je mimo použitelnou perspektivní projekci.')
                points.append(q[:2]/q[2])
            q=np.asarray(points);left=float((q[0,0]+q[3,0])/2);right=float((q[1,0]+q[2,0])/2);top=float((q[0,1]+q[1,1])/2);bottom=float((q[2,1]+q[3,1])/2)
            residual=float(np.max(np.linalg.norm(q-np.asarray([[left,top],[right,top],[right,bottom],[left,bottom]]),axis=1)))
            replace(item,source,[left,bottom,right-left,top-bottom],'photo-rectified-proposal',fit['asset_id'],residual)
    for item in parameters.get('opening_groups',[]):
        source=originals(item);left=min(o['offset'] for o in source);right=max(o['offset']+o['width'] for o in source);bottom=min(o['z'] for o in source);top=max(o['z']+o['height'] for o in source)
        replace(item,source,[left,bottom,right-left,top-bottom],'scan-extents-with-photo-continuity')
    return result,audit


def terrain_profile(terrain,apertures,edges,coords):
    edge=next(e for e in edges if e['id']==terrain['front_facade']);axis=np.asarray(edge['normal']);dots=coords@axis;lo=float(dots.min());hi=float(dots.max());knots={0.:terrain['front_z'],1.:terrain['back_z']};audit=[]
    def fraction(point):return float(np.clip((hi-np.dot(point,axis))/(hi-lo),0,1))
    def value(f):
        items=sorted(knots.items());return float(np.interp(f,[a for a,b in items],[b for a,b in items]))
    for oid in terrain.get('clearance_opening_ids',[]):
        o=next((o for o in apertures if o['id']==oid),None)
        if not o:raise ValueError('Okno pro kontrolu svahu není ve výsledné obálce.')
        e=next(e for e in edges if e['id']==o['part_id']);a=np.asarray(e['a']);u=np.asarray(e['b'])-a;u/=np.linalg.norm(u)
        ends=sorted([fraction(a+u*o['offset']),fraction(a+u*(o['offset']+o['width']))]);cap=o['z']-terrain.get('clearance_m',.12);before=[value(f) for f in ends]
        for f in ends:
            if f in (0.,1.) and value(f)>cap+1e-8:raise ValueError('Koncová úroveň terénu koliduje s oknem; opravte front_z/back_z.')
            knots[f]=min(value(f),cap)
        for f,z in list(knots.items()):
            if ends[0]<=f<=ends[1]:knots[f]=min(z,cap)
        audit.append(dict(opening_id=oid,fraction_range=ends,cap_z=cap,previous_grade_z=before,minimum_clearance_m=o['z']-max(value(f) for f in ends),method='continuous grade profile constrained below full opening; no invented light well'))
    items=sorted(knots.items())
    return axis,lo,hi,lambda x,y:value(fraction([x,y])),dict(knots=[dict(fraction=f,z=z) for f,z in items],clearances=audit)


def build(doc):
    if (doc.building or {}).get('scan_thermal'):
        if not status(doc)['building_current']:raise ValueError('Sjednocený model ze scanů je zastaralý; obnovte jeho náhled a vazby otvorů.')
        return doc.building
    if (doc.reconstruction or {}).get('method')=='document-building':
        from .document_building import build as document_build
        return document_build(doc)
    started=time.perf_counter();state=status(doc)
    if not state['recipe_current']:raise ValueError('AI návrh chybí nebo je zastaralý. Nechte Codex posoudit přiřazené fotografie a uložit nový recept.')
    recipe=state['recipe'];p=recipe['parameters'];footprint,edges=frame(doc,p.get('facade_thickness_m') or p['wall_thickness_m']);levels=sorted(doc.rooms,key=lambda r:r.elevation)
    if len({r.story for r in levels})!=len(levels):raise ValueError('Doplnění vyžaduje jeden scan na každé označené patro.')
    raw_sources=(doc.reconstruction or {}).get('source_ids',[]);parts=[];warnings=[];apertures=[];suppressed=[];buried=[];facade_contacts=[]
    decisions={d['part_id']:d for d in recipe['decisions']}
    def add(pid,name,kind,poly,lo,hi,mapper=None,source_ids=None,provenance='derived',room_ids=None,color=None,details=None):
        v,f=mesh_from_polygon(poly,lo,hi,mapper)
        if not f:return
        audit=closure(np.asarray(v),f)
        if audit['boundary_edges'] or audit['nonmanifold_edges']:raise ValueError(f'Konstrukce {pid} není uzavřená.')
        parts.append(dict(id=pid,name=name,kind=kind,vertices=v,faces=f,source_ids=source_ids or raw_sources,provenance=provenance,room_ids=room_ids or [],
                          color=color or {'facade':'#e4e1d4','slab':'#baac96','roof':'#596162','stair':'#aa8867','partition':'#c4c9bb','window':'#76959b','door':'#65594f'}.get(kind,'#aaa'),details=details or {},closure=audit))
    def mapped_sources(part_id):return list(dict.fromkeys(raw_sources+(decisions.get(part_id,{}).get('source_ids',[]))))
    stairs=source_stairs(doc);holes={};stair_records=[]
    for low,high in zip(levels,levels[1:]):
        override=next((s for s in p.get('plan_stairs',[]) if s['lower_room_id']==low.id and s['upper_room_id']==high.id),None)
        if override:
            from .plan_stairs import mesh
            sid=f'stair-{low.id}-{high.id}';vv,ff,details=mesh(override['treads'],low.elevation,high.elevation,p['stair_thickness_m']);audit=closure(np.asarray(vv),ff)
            if audit['boundary_edges'] or audit['nonmanifold_edges']:raise ValueError('Schodiště podle plánu není uzavřené: '+str(audit))
            sources=list(dict.fromkeys([*mapped_sources(sid),override['source_id']]))
            parts.append(dict(id=sid,name=f'Schodiště s kosými stupni {low.story} → {high.story}',kind='stair',vertices=vv,faces=ff,source_ids=sources,
                              provenance='plan-and-scan',room_ids=[low.id,high.id],color='#aa8867',details=details,closure=audit))
            holes[high.id]=unary_union([Polygon(t) for t in override['treads']]).buffer(.04,join_style=2).intersection(footprint.buffer(-p['wall_thickness_m']))
            stair_records.append(details);continue
        sid=f'stair-{low.id}-{high.id}';candidates=[s for s in stairs if s['room_id']==low.id and s['dimensions'][2]>.5 and s['dimensions'][1]>.5]
        if not candidates:
            warnings.append(f'{sid}: chybí použitelná detekce; schodiště se nevymýšlí.');continue
        source=max(candidates,key=lambda s:('high' in (s['confidence'] or {}),s['dimensions'][1]*s['dimensions'][2]))
        width,height,length=map(float,source['dimensions']);axis=np.asarray(source['axis'],dtype=float);axis/=np.linalg.norm(axis);center=np.asarray(source['center'][:2])
        other=[s for s in stairs if s['room_id']==low.id and s['identifier']!=source['identifier']]
        bottom_sign=1 if not other or np.dot(np.asarray(other[0]['center'][:2])-center,axis)>=0 else -1
        bottom_z=source['center'][2]-height/2;top_z=source['center'][2]+height/2
        start=center+axis*bottom_sign*(length/2+max(0,bottom_z-low.elevation)*length/height)
        end=center-axis*bottom_sign*(length/2+max(0,high.elevation-top_z)*length/height)
        direction=(end-start)/np.linalg.norm(end-start);run=float(np.linalg.norm(end-start));normal=np.array([-direction[1],direction[0]])
        rise=high.elevation-low.elevation;n=max(2,int(math.ceil(rise/p['target_riser_m'])));tread=run/n;step=rise/n
        profile=[(0,low.elevation-p['stair_thickness_m']),(run,high.elevation-p['stair_thickness_m']),(run,high.elevation)]
        for k in range(n-1,-1,-1):profile.extend([(k*tread,low.elevation+(k+1)*step),(k*tread,low.elevation+k*step)])
        profile=Polygon(profile)
        mapper=lambda x,z,d,start=start,direction=direction,normal=normal: [*(start+direction*x+normal*(d-width/2)),z]
        add(sid,f'Přímé schodiště {low.story} → {high.story}','stair',profile,0,width,mapper,source_ids=mapped_sources(sid),provenance='inferred',room_ids=[low.id,high.id],
            details=dict(source_object_id=source['identifier'],steps=n,riser_m=step,tread_m=tread,run_m=run,width_m=width,lower_z=low.elevation,upper_z=high.elevation,
                         assumption='Straight layout confirmed by user; direction inferred from detections; full run extrapolated from partial scanned slope; steps and floor opening inferred.'))
        stair_poly=Polygon([start-normal*(width/2+.08),end-normal*(width/2+.08),end+normal*(width/2+.08),start+normal*(width/2+.08)]).intersection(footprint.buffer(-p['wall_thickness_m']))
        if stair_poly.area<run*width*.9:warnings.append(f'{sid}: návrh schodiště se blíží obvodu domu; ověřit délku a polohu.')
        holes[high.id]=stair_poly;stair_records.append(parts[-1]['details'])
    # Construction packages span exactly from the measured simplified ceiling
    # to the next measured floor; their material/thickness are not asserted.
    add('base-slab','Podlaha nejnižšího podlaží','slab',footprint,levels[0].elevation-p['base_slab_m'],levels[0].elevation,room_ids=[levels[0].id],provenance='assumed')
    gaps=[]
    for low,high in zip(levels,levels[1:]):
        z0=low.elevation+p.get('clear_heights_m',{}).get(low.id,low.height);z1=high.elevation
        if z1<=z0:raise ValueError('Podlaží se výškově překrývají; nejprve ověřte naměřené úrovně.')
        pid=f'slab-{low.id}-{high.id}';poly=footprint.difference(holes.get(high.id,Polygon()))
        add(pid,f'Stropní a podlahový balík {low.story} → {high.story}','slab',poly,z0,z1,source_ids=mapped_sources(pid),room_ids=[low.id,high.id],provenance='inferred',
            details=dict(lower_z=z0,upper_z=z1,thickness_m=z1-z0,assumption='Full gap filled as an undivided ceiling/floor package, not a measured concrete slab.',stair_opening_area_m2=holes.get(high.id,Polygon()).area))
        gaps.append(dict(lower=low.id,upper=high.id,from_z=z0,to_z=z1,filled_height_m=z1-z0,unfilled_gap_m=0.))
    minz=levels[0].elevation-p['base_slab_m'];top=levels[-1].elevation+levels[-1].height
    scan_profile=p.get('roof_scan_profile') if p.get('roof_scan_fit') else None
    roof_edge=next(e for e in edges if e['id']==p['roof_high_side']);slope_axis=np.asarray(scan_profile['axis'] if scan_profile else roof_edge['normal']);coords=np.asarray(list(footprint.exterior.coords)[:-1]);min_dot=float(np.min(coords@slope_axis))
    max_dot=float(np.max(coords@slope_axis));span=max_dot-min_dot;photo_profile=p.get('roof_profile') if not scan_profile else None;mid=scan_profile['center'] if scan_profile else min_dot+span*((1-photo_profile['ridge_fraction']) if photo_profile else .5)
    slope=math.tan(math.radians(p['roof_pitch_deg'])) if p['roof_kind']!='flat' else 0.
    eave=p.get('roof_eave_z') if p.get('roof_eave_z') is not None else top
    if scan_profile:
        from . import roof_geometry
        if scan_profile['source_signature']!=roof_geometry.signature(doc):raise ValueError('Profil střechy ze scanu je zastaralý; obnovte recept.')
        roof_z=lambda x,y:roof_geometry.height(scan_profile,[x,y],False)
        eave=scan_profile['eave_z']
    elif p['roof_kind']=='gable':
        if photo_profile:
            def roof_z(x,y):
                f=(max_dot-np.dot([x,y],slope_axis))/span;r=photo_profile['ridge_fraction']
                return eave+span*(f*photo_profile['rise_per_span']/r if f<=r else photo_profile['rise_per_span']+(f-r)*(photo_profile['back_delta_per_span']-photo_profile['rise_per_span'])/(1-r))
        else:roof_z=lambda x,y:eave+(min(np.dot([x,y],slope_axis)-min_dot,max_dot-np.dot([x,y],slope_axis)))*slope
    else:roof_z=lambda x,y:eave+(np.dot([x,y],slope_axis)-min_dot)*slope
    top_surfaces=[s for s in (doc.reconstruction or {}).get('roomplan_report',{}).get('source_surfaces',[]) if s['room_id']==levels[-1].id and s['kind']=='wall']
    required=0. if scan_profile else max((v[2]-roof_z(v[0],v[1]) for s in top_surfaces for v in s.get('working_vertices',s['vertices'])),default=0.)
    if scan_profile and scan_profile['conflicting_top_vertices']:warnings.append(f'{len(scan_profile["conflicting_top_vertices"])} horních bodů obdélníkových příček odporuje šikmým hranám; originály zachované, analytický strop používá doložené šikminy. Ověřte rozpory ve scanu.')
    clearance_adjustment=max(0.,float(required)+.02) if required>1e-6 else 0.
    if clearance_adjustment:
        eave+=clearance_adjustment
        warnings.append(f'Střešní profil z fotografie zvednut o {clearance_adjustment:.2f} m, aby neořezal naměřené horní stěny. Okapovou výšku ověřte.')
    ridge_axis=np.array([-slope_axis[1],slope_axis[0]]);origin=slope_axis*mid
    ridge_line=LineString([origin-ridge_axis*10000,origin+ridge_axis*10000])
    def roof_regions(poly):
        return list(split(poly,ridge_line).geoms) if p['roof_kind']=='gable' else [poly]
    if p['roof_kind']=='gable' and roof_z(*(slope_axis*mid))<top-.01:
        raise ValueError('Hřeben střechy leží pod naměřenými vysokými stěnami. Ověřte sklon nebo okapovou úroveň.')
    terrain=p.get('terrain');grade=None;grade_axis=None
    for room in levels:
        for opening in room.openings:
            a=np.asarray(room.polygon[opening.wall]);b=np.asarray(room.polygon[(opening.wall+1)%len(room.polygon)]);u=(b-a)/np.linalg.norm(b-a);center=a+u*(opening.offset+opening.width/2)
            edge=min(edges,key=lambda e:LineString([e['a'],e['b']]).distance(Point(center)))
            if p.get('facade_boundaries',{}).get(edge['id'])=='party':
                suppressed.append(dict(id=opening.id,room_id=room.id,part_id=edge['id'],reason='party-wall',source_ids=room.source_ids,
                                       original=opening.model_dump(),action='Excluded from completed exterior only; original scan and analytical opening retained for review.'))
                continue
            eu=np.asarray(edge['b'])-edge['a'];length=np.linalg.norm(eu);eu/=length;offset=float(np.dot(center-edge['a'],eu))-opening.width/2
            if offset<.03 or offset+opening.width>length-.03:
                warnings.append(f'{opening.id}: otvor zasahuje nároží obálky; ponechán ve zdrojovém scanu.');continue
            apertures.append(dict(id=opening.id,part_id=edge['id'],room_id=room.id,kind=p.get('opening_kinds',{}).get(opening.id,opening.kind),offset=offset,width=opening.width,height=opening.height,z=room.elevation+opening.sill,
                                  projection_distance_m=LineString([edge['a'],edge['b']]).distance(Point(center)),source_ids=room.source_ids))
    apertures,opening_edits=fit_apertures(apertures,p,edges,decisions)
    grade_report=None
    if terrain and terrain['enabled']:grade_axis,gmin,gmax,grade,grade_report=terrain_profile(terrain,apertures,edges,coords)
    for edge in edges:
        a=np.asarray(edge['a']);b=np.asarray(edge['b']);u=(b-a)/np.linalg.norm(b-a);length=np.linalg.norm(b-a);normal=np.array([-u[1],u[0]])
        top_points=[(length,roof_z(*b))]
        da=float(np.dot(a,slope_axis)-mid);db=float(np.dot(b,slope_axis)-mid)
        if p['roof_kind']=='gable' and da*db<0:
            t=-da/(db-da);top_points.append((length*t,roof_z(*(a+(b-a)*t))))
        top_points.append((0,roof_z(*a)))
        profile=Polygon([(0,minz),(length,minz),*top_points])
        for o in [o for o in apertures if o['part_id']==edge['id']]:profile=profile.difference(box(o['offset'],o['z'],o['offset']+o['width'],o['z']+o['height']))
        boundary=p.get('facade_boundaries',{}).get(edge['id'],'outdoor')
        ground_area=0.
        if grade:
            fa=(gmax-np.dot(a,grade_axis))/(gmax-gmin);fb=(gmax-np.dot(b,grade_axis))/(gmax-gmin)
            points=[(0,grade(*a)),(length,grade(*b))]
            if abs(fb-fa)>1e-8:
                for k in grade_report['knots']:
                    t=(k['fraction']-fa)/(fb-fa)
                    if 0<t<1:points.append((length*t,grade(*(a+(b-a)*t))))
            ground_profile=Polygon([(0,minz-100),(length,minz-100),*sorted(points,reverse=True)])
            ground_area=profile.intersection(ground_profile).area
            for o in [o for o in apertures if o['part_id']==edge['id']]:
                area=box(o['offset'],o['z'],o['offset']+o['width'],o['z']+o['height']).intersection(ground_profile).area
                if area>.01:
                    buried.append(dict(id=o['id'],part_id=edge['id'],buried_area_m2=area,fraction=area/(o['width']*o['height'])))
                    warnings.append(f"{o['id']}: pracovní profil terénu překrývá část otvoru; ověřte svah nebo případnou anglickou šachtu.")
        contact=dict(part_id=edge['id'],boundary_type=boundary,modeled_wall_area_m2=profile.area,
                     ground_contact_area_m2=ground_area if boundary!='party' else 0.,party_area_m2=profile.area if boundary=='party' else 0.,
                     outdoor_area_m2=max(0.,profile.area-ground_area) if boundary!='party' else 0.,energy_applied=bool(doc.plan_repair and doc.plan_repair.get('parameters',{}).get('energy_contacts')))
        facade_contacts.append(contact)
        mapper=lambda x,z,d,a=a,u=u,normal=normal:[*(a+u*x+normal*d),z]
        add(edge['id'],edge['name'],'facade',profile,0,p.get('facade_thickness_m',{}).get(edge['id'],p['wall_thickness_m']),mapper,source_ids=mapped_sources(edge['id']),provenance='inferred',room_ids=[r.id for r in levels],color=p['wall_color'],details=dict(a=edge['a'],b=edge['b'],continuous=True,**contact))
        for o in [o for o in apertures if o['part_id']==edge['id']]:
            depth=p['wall_thickness_m']/2;source_ids=list(dict.fromkeys(mapped_sources(edge['id'])+o.get('source_ids',[])))
            segments=o.get('segments') or [dict(start=0.,end=1.,fill='glass')]
            if o['kind']=='window' and o.get('segments'):
                for j,segment in enumerate(segments):
                    x0=o['offset']+o['width']*segment['start'];x1=o['offset']+o['width']*segment['end'];kind='panel' if segment['fill']=='opaque' else 'window'
                    add(o['id']+f'-pane-{j+1}',('Neprůhledná výplň ' if kind=='panel' else 'Zasklení ')+o['id'],kind,box(x0,o['z'],x1,o['z']+o['height']),depth-.02,depth+.02,mapper,
                        source_ids=source_ids,provenance=o.get('provenance','derived'),room_ids=[o['room_id']],color='#7d858a' if kind=='panel' else p['glazing_color'],details={**o,'parent_opening_id':o['id'],'segment':segment})
            else:
                add(o['id'],('Okno ' if o['kind']=='window' else 'Dveře ')+o['id'],o['kind'],box(o['offset'],o['z'],o['offset']+o['width'],o['z']+o['height']),depth-.02,depth+.02,mapper,
                    source_ids=source_ids,room_ids=[o['room_id']],color=p['glazing_color'] if o['kind']=='window' else '#4c5255',details=o)
            frame_width=p.get('window_frame_m',0.)
            if frame_width>0:
                outer=box(o['offset']-frame_width,o['z']-frame_width,o['offset']+o['width']+frame_width,o['z']+o['height']+frame_width)
                inner=box(o['offset'],o['z'],o['offset']+o['width'],o['z']+o['height'])
                add('frame-'+o['id'],'Rám '+o['id'],'frame',outer.difference(inner),-.035,.015,mapper,source_ids=source_ids,provenance='assumed',room_ids=[o['room_id']],color='#35434c',details=dict(part_id=edge['id'],parent_opening_id=o['id'],width_m=frame_width,assumption='Visible dark frame; exact section assumed.'))
                for j,segment in enumerate(segments[:-1]):
                    x=o['offset']+o['width']*segment['end'];w=frame_width*.65
                    add(o['id']+f'-mullion-{j+1}','Sloupek '+o['id'],'frame',box(x-w/2,o['z'],x+w/2,o['z']+o['height']),-.03,depth+.025,mapper,
                        source_ids=source_ids,provenance='assumed',room_ids=[o['room_id']],color='#35434c',details=dict(part_id=edge['id'],parent_opening_id=o['id'],assumption='Pane subdivision visually interpreted; exact frame section assumed.'))
    roof_details=dict(kind=p['roof_kind'],pitch_deg=p['roof_pitch_deg'],pitches_deg=photo_profile['pitches_deg'] if photo_profile else [p['roof_pitch_deg']],photo_profile=photo_profile,scan_clearance_adjustment_m=clearance_adjustment,eave_z=eave,high_side=p['roof_high_side'],
                      assumption='Roof shape and visible edges reviewed in photographs; exact metric pitch, thickness and overhang remain uncertain.')
    if scan_profile:roof_details.update(scan_profile=scan_profile,pitches_deg=[p['roof_pitch_deg']]*2,superseded_photo_profile=p.get('roof_profile'),assumption=scan_profile['uncertainty'])
    for i,region in enumerate(roof_regions(footprint.buffer(p['roof_overhang_m'],join_style=2))):
        add('roof' if p['roof_kind']!='gable' else f'roof-slope-{i+1}','Střecha · '+('šikmá plocha '+str(i+1) if p['roof_kind']=='gable' else 'plocha'),'roof',region,roof_z,lambda x,y:roof_z(x,y)+p['roof_thickness_m'],
            source_ids=mapped_sources('roof'),provenance='inferred',room_ids=[levels[-1].id],color=p['roof_color'],details=roof_details)
    if grade:
        site=footprint.buffer(terrain['margin_m'],join_style=2).difference(footprint)
        regions=[site]
        for distance in [gmax-k['fraction']*(gmax-gmin) for k in grade_report['knots']]:
            center=grade_axis*distance;along=np.array([-grade_axis[1],grade_axis[0]])
            line=LineString([center-along*10000,center+along*10000]);next_regions=[]
            for region in regions:next_regions.extend(split(region,line).geoms)
            regions=next_regions
        terrain_bottom=min(min(k['z'] for k in grade_report['knots']),minz)-.5
        for i,region in enumerate(regions):
            add(f'terrain-{i+1}','Terén · fotografický návrh '+str(i+1),'terrain',region,terrain_bottom,grade,
                source_ids=mapped_sources('terrain'),provenance='inferred',room_ids=[],color='#a1b18b',
                details=dict(**terrain,profile=grade_report,assumption='Rear/front grade inferred from visible storeys and scan floor elevations; planar side slope and flat yards are assumptions. No terrain survey or calibrated camera poses.'))
    # Preserve measured internal partitions in the completed model. Cut their
    # parent-linked doors rather than replacing them with external apertures.
    source_report=(doc.reconstruction or {}).get('roomplan_report',{})
    for si,surface in enumerate(source_report.get('source_surfaces',[])):
        if surface['kind']!='wall':continue
        v=np.asarray(surface.get('working_vertices',surface['vertices']));center=v[:,:2].mean(0)
        if footprint.boundary.distance(Point(center))<p['wall_thickness_m']+.3:continue
        xy=np.unique(v[:,:2].round(7),axis=0)
        if len(xy)<2:continue
        a,b=max(((a,b) for a in xy for b in xy),key=lambda pair:np.linalg.norm(pair[1]-pair[0]));u=(b-a)/np.linalg.norm(b-a);normal=np.array([-u[1],u[0]]);length=np.linalg.norm(b-a)
        poly=box(0,float(v[:,2].min()),length,float(v[:,2].max()))
        for f in source_report.get('interior_features',[]):
            if f['room_id']==surface['room_id'] and f.get('parent_identifier')==surface.get('source_identifier'):
                fv=np.asarray(f.get('working_vertices',f['vertices']));xx=(fv[:,:2]-a)@u
                poly=poly.difference(box(float(xx.min()),float(fv[:,2].min()),float(xx.max()),float(fv[:,2].max())))
        mapper=lambda x,z,d,a=a,u=u,normal=normal:[*(a+u*x+normal*d),z]
        add(f'partition-{si}',f'Naměřená příčka {si+1}','partition',poly,-.05,.05,mapper,provenance='derived',room_ids=[surface['room_id']],details=dict(source_identifier=surface.get('source_identifier'),assumed_thickness_m=.1))
    # A single outer boundary with the ridge explicitly in its triangulation;
    # split half volumes share an internal wall which must be removed first.
    ev=[];ef=[];vindex={};faces_by_key={}
    for region in roof_regions(footprint):
        vv,ff=mesh_from_polygon(region,minz,lambda x,y:roof_z(x,y)+p['roof_thickness_m'])
        mapped=[]
        for v in vv:
            key=tuple(v)
            if key not in vindex:vindex[key]=len(ev);ev.append(v)
            mapped.append(vindex[key])
        for face in ff:
            if p['roof_kind']=='gable' and all(abs(np.dot(vv[j][:2],slope_axis)-mid)<1e-6 for j in face):continue
            face=[mapped[j] for j in face];key=tuple(sorted(face))
            if key in faces_by_key:faces_by_key.pop(key)
            else:faces_by_key[key]=face
    ef=list(faces_by_key.values());envelope=closure(np.asarray(ev),ef)
    if envelope['boundary_edges'] or envelope['nonmanifold_edges']:raise ValueError('Hrubá obálka není uzavřená.')
    return dict(version=1,status='draft',source_revision=doc.revision,geometry_hash=geometry_hash(doc),input_rooms=room_snapshot(doc),recipe_signature=stamp(recipe),bindings_signature=binding_signature(doc),
                parts=parts,apertures=apertures,opening_edits=opening_edits,terrain_profile=grade_report,suppressed_openings=suppressed,below_grade_openings=buried,facade_contacts=facade_contacts,terrain=terrain,footprint=list(footprint.exterior.coords)[:-1],level_connections=gaps,envelope_closure=envelope,
                source_stair_detections=stairs,compiler_seconds=time.perf_counter()-started,photo_decisions=recipe['decisions'],
                assumptions=['Společná stěna nemá venkovní výplně. Vyřazené detekce zůstávají ve zdrojích; tepelná návaznost na souseda není určená.',
                             'Terén je fotograficky podložený výškový návrh navázaný na podlaží; není to zaměření svahu ani výpočetní okrajová podmínka.',
                             'Společná vnější obálka je pravidelný obdélník kolem referenčního interiéru; tloušťka stěn je předpoklad.',
                             'Mezery jsou vyplněné konstrukčními balíky, jejich skladby a materiály nejsou z fotografií určené.',
                             'Přímá schodiště jsou generovaná z částečných detekcí a naměřených podlaží; přesný počet stupňů, délka a otvory vyžadují kontrolu.',
                             'Střešní geometrie je fotografický návrh s uvedenými předpoklady; neviditelné části nejsou měřené.',
                             'Doplněný stavební model je vizuální návrh. Energetické zóny a tepelné návaznosti zůstávají samostatnou kontrolou.'],warnings=warnings,energy_ready=False)


def write_obj(building,path):
    lines=['# REBUILD completed evidence-linked draft, XYZ metres Z-up'];offset=0
    for part in building['parts']:
        lines.append('o '+part['id']);lines.extend('v '+' '.join(map(str,v)) for v in part['vertices'])
        lines.extend('f '+' '.join(str(i+offset+1) for i in f) for f in part['faces']);offset+=len(part['vertices'])
    path.write_text('\n'.join(lines)+'\n')


def write_ifc(doc,path):
    import ifcopenshell,ifcopenshell.api
    from .drawing_workspace import property_for_part
    f=ifcopenshell.api.run('project.create_file',version='IFC4');project=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcProject',name=doc.name+' · doplněný návrh')
    unit=ifcopenshell.api.run('unit.add_si_unit',f,unit_type='LENGTHUNIT');ifcopenshell.api.run('unit.assign_unit',f,units=[unit])
    model=ifcopenshell.api.run('context.add_context',f,context_type='Model');context=ifcopenshell.api.run('context.add_context',f,context_type='Model',context_identifier='Body',target_view='MODEL_VIEW',parent=model)
    building=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcBuilding',name=doc.name);ifcopenshell.api.run('aggregate.assign_object',f,products=[building],relating_object=project)
    levels={};storeys={}
    if doc.building.get('scan_thermal'):
        from .models import Room
        cells=[Room.model_validate(r) for r in (doc.zoning or {}).get('base_zones',[])] or doc.thermal_zones
    else:cells=doc.rooms
    for r in cells:
        key=(r.story,round(r.elevation,5)) if doc.building.get('scan_thermal') else r.id
        if key not in storeys:
            level=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcBuildingStorey',name=f'Úroveň {r.story}');level.Elevation=r.elevation;storeys[key]=level
            ifcopenshell.api.run('aggregate.assign_object',f,products=[level],relating_object=building)
        levels[r.id]=storeys[key]
    types={'facade':'IfcWall','partition':'IfcWall','slab':'IfcSlab','roof':'IfcRoof','stair':'IfcStairFlight','window':'IfcWindow','door':'IfcDoor','terrain':'IfcGeographicElement','frame':'IfcPlate','panel':'IfcPlate'}
    for part in doc.building['parts']:
        landing=part['kind']=='stair' and part.get('details',{}).get('shape')=='drawing-landing-estimate'
        entity=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcSlab' if landing else types[part['kind']],name=part['name'])
        rep=ifcopenshell.api.run('geometry.add_mesh_representation',f,context=context,vertices=[part['vertices']],faces=[part['faces']])
        ifcopenshell.api.run('geometry.assign_representation',f,product=entity,representation=rep);ifcopenshell.api.run('geometry.edit_object_placement',f,product=entity)
        room_ids=part['room_ids']
        if not room_ids and part.get('details',{}).get('canonical_opening_id'):
            opening=next((o for o in (doc.zoning or {}).get('canonical_openings',[]) if o['id']==part['details']['canonical_opening_id']),{})
            room_ids=opening.get('zone_ids',[])
        ifcopenshell.api.run('spatial.assign_container',f,products=[entity],relating_structure=levels.get(next(iter(room_ids),''),next(iter(levels.values()))))
        if landing:entity.PredefinedType='LANDING'
        if part['kind']=='stair' and not landing:
            entity.NumberOfRisers=part['details']['steps'];entity.NumberOfTreads=part['details'].get('treads',part['details']['steps']);entity.RiserHeight=part['details']['riser_m'];entity.TreadLength=part['details']['tread_m']
        ps=ifcopenshell.api.run('pset.add_pset',f,product=entity,name='Pset_RebuildEvidence')
        details=part.get('details',{})
        ifcopenshell.api.run('pset.edit_pset',f,pset=ps,properties={'ElementId':part['id'],'Provenance':part['provenance'],'Sources':','.join(part['source_ids']),'Status':'UNAPPROVED VISUAL DRAFT','ProjectRevision':doc.revision,'CanonicalOpeningId':details.get('canonical_opening_id'),'HostWallId':details.get('part_id'),'ShellProjectionM':details.get('shell_projection_m'),'GlazedDoor':details.get('glazed_door')})
        props=property_for_part(doc,part['id'])
        if props:
            import json
            pset=ifcopenshell.api.run('pset.add_pset',f,product=entity,name='Pset_RebuildElementProperties')
            ifcopenshell.api.run('pset.edit_pset',f,pset=pset,properties={'FeatureId':props.get('feature_id'),'Material':props.get('material'),'Basis':props.get('basis'),'SourceNote':props.get('source_note'),'DeclaredU':props.get('u_w_m2k'),'SolarFactor':props.get('g_value'),'FrameMaterial':props.get('frame_material'),'FireRating':props.get('fire_rating'),'LayersJSON':json.dumps(props.get('layers',[]),ensure_ascii=False),'AdditionalJSON':json.dumps(props.get('additional',{}),ensure_ascii=False),'Conflict':props.get('conflict',False),'ThermalInputApplied':False,'MaterialState':props.get('state'),'AssignmentBasis':props.get('assignment_basis'),'DetailLevel':props.get('detail_level'),'SourceRefsJSON':json.dumps(props.get('source_refs',[]),ensure_ascii=False)})
            if props.get('material') and not props.get('conflict'):
                material=ifcopenshell.api.run('material.add_material',f,name=props['material'])
                ifcopenshell.api.run('material.assign_material',f,products=[entity],type='IfcMaterial',material=material)
    # Working room outlines are spatial metadata, separate from physical
    # elements and from accepted thermal zones. Do not invent a room height.
    for space in doc.building.get('room_spaces',[]):
        import json
        entity=ifcopenshell.api.run('root.create_entity',f,ifc_class='IfcSpace',name=space['name'])
        ifcopenshell.api.run('aggregate.assign_object',f,products=[entity],relating_object=levels[space['block_id']])
        ifcopenshell.api.run('geometry.edit_object_placement',f,product=entity)
        curves=[]
        for ring in [space['polygon'],*space.get('holes',[])]:
            coords=[f.create_entity('IfcCartesianPoint',Coordinates=(float(p[0]),float(p[1]),float(space['elevation']))) for p in ring]
            curves.append(f.create_entity('IfcPolyline',Points=[*coords,coords[0]]))
        rep=f.create_entity('IfcShapeRepresentation',ContextOfItems=context,RepresentationIdentifier='FootPrint',RepresentationType='Curve3D',Items=curves)
        ifcopenshell.api.run('geometry.assign_representation',f,product=entity,representation=rep)
        ps=ifcopenshell.api.run('pset.add_pset',f,product=entity,name='Pset_RebuildSpatialDraft')
        ifcopenshell.api.run('pset.edit_pset',f,pset=ps,properties={'SpatialId':space['id'],'ProjectRevision':doc.revision,'ModelAreaM2':space['area_m2'],'FloorElevationM':space['elevation'],'ReferenceJSON':json.dumps(space['reference'],ensure_ascii=False),'ThermalZone':False,'HeightVerified':False,'Status':'UNAPPROVED WORKING OUTLINE'})
    f.write(str(path))
