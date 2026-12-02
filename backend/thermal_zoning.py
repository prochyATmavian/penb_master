"""Topology from measured partition planes; source storeys stay immutable.

Closed loops define candidate rooms. Small endpoint corrections are reported;
larger doorway completions remain explicit unverified virtual boundaries.
"""
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from shapely import set_precision,union_all
from shapely.geometry import Polygon,LineString,Point
from shapely.geometry.polygon import orient
from shapely.ops import unary_union,polygonize,nearest_points
from .models import Model,Room,Opening
from pydantic import Field
from .reconstruction_review import Source
from . import store


class StoreyFrame(Model):
    clear_height_m:float=Field(gt=0,le=20)
    source_refs:list[Source]=Field(min_length=1,max_length=30)
    note:str=Field(min_length=15,max_length=3000)


def stamp(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def source_signature(doc):
    inputs=dict(rooms=[r.model_dump(include={'id','polygon','holes','height','elevation','story','openings'}) for r in doc.rooms],report=(doc.reconstruction or {}).get('roomplan_report',{}))
    if (doc.reconstruction or {}).get('document_recipe'):inputs['document_recipe']=doc.reconstruction['document_recipe']
    return stamp(inputs)


def current(doc):
    if (doc.zoning or {}).get('kind')=='registered-scan-thermal-1':
        from .scan_thermal import current as scan_current
        return scan_current(doc)
    return bool(doc.zoning and doc.thermal_zones is not None and doc.zoning['source_signature']==source_signature(doc))


def segment(vertices):
    v=np.asarray(vertices,float);center=v[:,:2].mean(0);_,_,vt=np.linalg.svd(v[:,:2]-center);axis=vt[0];t=(v[:,:2]-center)@axis
    return LineString([center+axis*t.min(),center+axis*t.max()])


def source_lines(doc,room,min_height_ratio,storey_frames=None):
    if (doc.reconstruction or {}).get('document_recipe'):
        from .document_building import Recipe,points,partition_height
        recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets={s.id:s for s in recipe.sheets}
        block=next(b for b in recipe.blocks if b.id==room.id);lines=[];ignored=[]
        for p in recipe.partitions:
            if p.block_id!=room.id:continue
            frame=(storey_frames or {}).get(room.id)
            if not p.material_present and (not frame or not any(o.representation=='aperture' for o in p.openings)):continue
            height=partition_height(p,block)
            gross=bool(frame and p.bottom_m==0 and abs(height-frame['clear_height_m'])<1e-6)
            if (p.bottom_m != 0 or height != block.height) and not gross:
                ignored.append(dict(id=p.id,bottom_m=p.bottom_m,height_m=height,
                                    reason='Částečný svislý rozsah příčky není celopodlažní analytická bariéra; tepelné zónování tohoto rozsahu není podporováno.'))
                continue
            xy=np.asarray(points(p.trace,sheets),float)
            axis=(xy[1]-xy[0])/np.linalg.norm(xy[1]-xy[0]);normal=np.array([-axis[1],axis[0]])
            xy=xy+normal*p.thickness_m/2
            lines.append(dict(id=p.id,line=LineString(xy),kind='document-wall',source_ids=[p.reference.asset_id],
                              source_trace=points(p.trace,sheets),thickness_m=p.thickness_m,
                              **(dict(boundary_convention='gross-storey-plane',physical_height_m=height) if frame else {})))
        return lines,ignored
    lines=[];ignored=[];report=doc.reconstruction['roomplan_report'];floor=Polygon(room.polygon,room.holes)
    for i,s in enumerate(report['source_surfaces']):
        if s['room_id']!=room.id or s['kind']!='wall':continue
        v=np.asarray(s.get('working_vertices',s['vertices']));line=segment(v);sid=s.get('source_identifier') or f'wall-{i}'
        if line.length<.08:ignored.append(dict(id=sid,reason='Úsek kratší než 8 cm.'));continue
        if all(floor.boundary.distance(Point(q))<.03 for q in [line.coords[0],line.interpolate(.5,normalized=True).coords[0],line.coords[-1]]):continue
        if np.ptp(v[:,2])<room.height*min_height_ratio:
            ignored.append(dict(id=sid,reason='Nízká příčka nemusí uzavírat tepelný objem ke stropu.'));continue
        lines.append(dict(id=sid,line=line,kind='measured-wall',source_ids=[sid]))
    for s in report['interior_features']:
        if s['room_id']!=room.id:continue
        if s['kind']!='door' or s['height_m']<.5:
            ignored.append(dict(id=s['id'],reason='Neověřený nebo velmi nízký průchod; nepoužitý jako stěna.'));continue
        lines.append(dict(id=s['id'],line=segment(s.get('working_vertices',s['vertices'])),kind='measured-door',source_ids=[s['id'],s.get('parent_identifier')]))
    return lines,ignored


def document_material_junctions(doc,room,items,floor):
    """Join derived measurement planes ONLY inside source wall/door bodies.

    A traced Partition is its oriented material face, not a centreline. Moving
    each analytical plane by half its own thickness and joining junctions in
    actual source material avoids treating wall thickness as an air gap.
    Door hosts are explicit source boundaries; no free corridor is bridged.
    """
    from .document_building import Recipe,points
    recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets={s.id:s for s in recipe.sheets}
    block=next(b for b in recipe.blocks if b.id==room.id);bodies=[];eligible={x['id'] for x in items}
    for p in recipe.partitions:
        if p.block_id!=room.id or p.id not in eligible:continue
        a,b=np.asarray(points(p.trace,sheets));axis=(b-a)/np.linalg.norm(b-a);n=np.array([-axis[1],axis[0]])*p.thickness_m
        bodies.append(Polygon([a,b,b+n,a+n]))
    # Actual inward facade material, from its declared native source thickness.
    bodies.append(floor.difference(floor.buffer(-block.wall_thickness_m,join_style=2)))
    material=unary_union(bodies);corrections=[];result=[dict(x) for x in items]
    limit=block.wall_thickness_m+max([x.get('thickness_m',0) for x in items] or [0])
    def extension(item,q):
        a,b=np.asarray(item['line'].coords);axis=(b-a)/np.linalg.norm(b-a);t=float((q-a)@axis);length=np.linalg.norm(b-a)
        if -1e-8<=t<=length+1e-8:return None
        end=a if t<0 else b;distance=float(np.linalg.norm(q-end))
        if distance>limit or LineString([end,q]).difference(material).length>1e-8:return False
        return end,distance
    def add(item,q,ext):
        if ext is None:return
        end,distance=ext;key=item['id']+'__junction_'+stamp(q.tolist())[:12]
        if any(x['id']==key for x in result):return
        corrections.append(dict(source_id=item['id'],before=end.tolist(),after=q.tolist(),distance_m=distance,basis='collinear_extension_inside_source_wall_or_explicit_door_host'))
        result.append(dict(id=key,line=LineString([end,q]),kind='document-junction',source_ids=item['source_ids']))
    # Facade returns and source wall-thickness steps need not meet the axis
    # collinearly. Keep the original centreline and add each short connector
    # only when its entire path is in actual declared material/door hosting.
    for item in items:
        targets=[floor.boundary]+[x['line'] for x in items if x['id']!=item['id']]
        for end in np.asarray(item['line'].coords):
            for target in targets:
                q=np.asarray(nearest_points(Point(end),target)[1].coords[0]);distance=float(np.linalg.norm(q-end))
                if not 1e-9<distance<=limit or LineString([end,q]).difference(material).length>1e-8:continue
                key=item['id']+'__material_join_'+stamp([end.tolist(),q.tolist()])[:12]
                result.append(dict(id=key,line=LineString([end,q]),kind='document-junction',source_ids=item['source_ids']))
                corrections.append(dict(source_id=item['id'],before=end.tolist(),after=q.tolist(),distance_m=distance,basis='connector_entirely_inside_source_wall_or_explicit_door_host'))
    edges=[(np.asarray(a),np.asarray(b)) for ring in [floor.exterior,*floor.interiors] for a,b in zip(list(ring.coords),list(ring.coords)[1:])]
    for i,item in enumerate(items):
        a,b=np.asarray(item['line'].coords);u=b-a
        targets=[(np.asarray(x['line'].coords[0]),np.asarray(x['line'].coords[1]),x) for x in items[i+1:]]+[(c,d,None) for c,d in edges]
        for c,d,peer in targets:
            v=d-c;matrix=np.column_stack([u,-v]);det=np.linalg.det(matrix)
            if abs(det)<1e-8*np.linalg.norm(u)*np.linalg.norm(v):continue
            t,s=np.linalg.solve(matrix,c-a);q=a+t*u
            if peer is None and not -1e-9<=s<=1+1e-9:continue
            one=extension(item,q);two=extension(peer,q) if peer else None
            if one is False or two is False:continue
            add(item,q,one)
            if peer:add(peer,q,two)
    return result,corrections


def snap_lines(items,floor,tolerance):
    corrections=[]
    for _ in range(2):
        result=[]
        for i,item in enumerate(items):
            pts=[];targets=[floor.boundary]+[x['line'] for j,x in enumerate(items) if i!=j]
            for p in [Point(item['line'].coords[0]),Point(item['line'].coords[-1])]:
                target=min(targets,key=lambda t:t.distance(p));distance=target.distance(p)
                q=nearest_points(p,target)[1] if distance<=tolerance else p
                pts.append(q.coords[0])
                if .001<distance<=tolerance:corrections.append(dict(source_id=item['id'],before=list(p.coords[0]),after=list(q.coords[0]),distance_m=distance))
            if Point(pts[0]).distance(Point(pts[1]))>.02:result.append({**item,'line':set_precision(LineString(pts),.001)})
        items=result
    return items,corrections


def doorway_bridges(items,floor,tolerance,max_gap):
    """Extend a measured wall along its own direction to another measured edge.

    This is a proposed topological closure, never silently a physical wall/door.
    """
    additions=[];existing=unary_union([x['line'] for x in items]+[floor.boundary])
    for item in items:
        if item['kind']!='measured-wall':continue
        ends=np.array(item['line'].coords)
        for end,other in [(ends[0],ends[-1]),(ends[-1],ends[0])]:
            direction=(end-other)/np.linalg.norm(end-other)
            # Only extrapolate a dangling end; a T/corner already closes a wall.
            point=Point(end);targets=[x['line'] for x in items if x['id']!=item['id']]+[floor.boundary]
            if min(t.distance(point) for t in targets)<.02:continue
            ray=LineString([end+direction*.02,end+direction*max_gap]);candidates=[]
            for target in targets:
                hit=ray.intersection(target.buffer(.001))
                if hit.is_empty:continue
                q=nearest_points(point,hit)[1];q=nearest_points(q,target)[1];distance=point.distance(q)
                if tolerance<distance<=max_gap:candidates.append((distance,q))
            if not candidates:continue
            distance,q=min(candidates,key=lambda x:x[0]);line=set_precision(LineString([end,q.coords[0]]),.001)
            if not floor.buffer(.002).covers(line):continue
            if any(line.hausdorff_distance(x['line'])<.03 for x in additions):continue
            bid='gap-'+stamp([item['id'],list(line.coords)])[:12]
            additions.append(dict(id=bid,line=line,kind='unverified-gap',source_ids=item['source_ids'],length_m=distance))
    return additions


def cells_from_lines(floor,items,min_area):
    network=union_all([floor.boundary]+[x['line'].intersection(floor) for x in items],grid_size=.001)
    cells=[q.intersection(floor) for q in polygonize(network) if q.area>1e-7 and floor.covers(q.representative_point())]
    cells=[q for q in cells if isinstance(q,Polygon) and q.area>1e-7]
    merged=[]
    while len(cells)>1 and min(q.area for q in cells)<min_area:
        index=min(range(len(cells)),key=lambda i:cells[i].area);small=cells[index]
        candidates=[(small.boundary.intersection(q.boundary).length,j) for j,q in enumerate(cells) if j!=index]
        length,peer=max(candidates)
        if length<.001:break
        joined=unary_union([small,cells[peer]])
        if not isinstance(joined,Polygon):break
        merged.append(small.area);cells=[q for j,q in enumerate(cells) if j not in {index,peer}]+[joined]
    if not cells:cells=[floor]
    return sorted(cells,key=lambda p:(round(p.centroid.y,2),round(p.centroid.x,2))),merged


def section_labels(doc,room):
    if (doc.reconstruction or {}).get('document_recipe'):
        from .document_building import Recipe,Trace,points
        recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets={s.id:s for s in recipe.sheets}
        return [(label.name,Point(points(Trace(sheet_id=label.sheet_id,points=[label.point,label.point]),sheets)[0])) for label in recipe.room_labels if label.block_id==room.id]
    evidence=next((e for e in doc.evidence if e['kind']=='roomplan' and e['id'] in (doc.reconstruction or {}).get('source_ids',[])),None)
    if not evidence:return []
    path=store.DATA/'evidence'/doc.id/evidence['id']/evidence['filename']
    if not path.exists():return []
    raw=json.loads(path.read_text());index=int(room.id.split('-')[-1])-1
    items=raw.get('rooms') or [raw]
    if index>=len(items):return []
    labels={'livingRoom':'Obývací prostor','diningRoom':'Jídelna','kitchen':'Kuchyň','bedroom':'Ložnice','bathroom':'Koupelna','office':'Pracovna'}
    result=[]
    for section in items[index].get('sections',[]):
        if section.get('label') not in labels or len(section.get('center',[]))!=3:continue
        v=np.array([section['center'][0],-section['center'][2]])
        for event in (doc.reconstruction or {}).get('scan_repair_history',[]):
            for change in event['changes']:
                if change['room_id']!=room.id:continue
                a=math.radians(change['rotation_deg']);r=np.array([[math.cos(a),-math.sin(a)],[math.sin(a),math.cos(a)]])
                v=r@v+change['translation'][:2]
        result.append((labels[section['label']],Point(v)))
    return result


def interior_doors(doc,source):
    if not (doc.reconstruction or {}).get('document_recipe'):
        return [f for f in doc.reconstruction['roomplan_report']['interior_features'] if f['room_id']==source.id]
    from .document_building import Recipe,points
    recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets={s.id:s for s in recipe.sheets};features=[]
    for part in recipe.partitions:
        if part.block_id!=source.id:continue
        a,b=np.asarray(points(part.trace,sheets));axis=(b-a)/np.linalg.norm(b-a)
        for opening in part.openings:
            if opening.representation!='aperture':continue
            p=a+axis*opening.offset;q=p+axis*opening.width;lo=source.elevation+part.bottom_m+opening.sill;hi=lo+opening.height
            features.append(dict(id=opening.id,room_id=source.id,kind=opening.kind,height_m=opening.height,width_m=opening.width,parent_identifier=part.id,vertices=[[*p,lo],[*q,lo],[*q,hi],[*p,hi]]))
    return features


def zone_walls(room):
    output=[]
    for ring in [room.polygon,*room.holes]:
        for i,a in enumerate(ring):output.append(LineString([a,ring[(i+1)%len(ring)]]))
    return output


def assign_opening(opening,line,z,rooms,max_distance,shared=False):
    # A continuous measured aperture can cross a junction between thermal zones.
    # Split its analytical faces while preserving its total width and height.
    center=np.array(line.interpolate(.5,normalized=True).coords[0]);axis=np.array(line.coords[-1])-line.coords[0];axis/=np.linalg.norm(axis)
    origin=center-axis*opening.width/2;spans=[];cuts=[0.,opening.width]
    for room in rooms:
        for i,wall in enumerate(zone_walls(room)):
            a,b=np.array(wall.coords);direction=(b-a)/wall.length
            if abs(np.dot(direction,axis))<.98:continue
            interval=sorted([float((a-origin)@axis),float((b-origin)@axis)]);lo=max(0.,interval[0]);hi=min(opening.width,interval[1])
            if hi-lo<.002:continue
            point=Point(origin+axis*(lo+hi)/2);distance=wall.distance(point)
            if distance>max_distance:continue
            lo=0. if lo<.02 else lo;hi=opening.width if opening.width-hi<.02 else hi
            spans.append((lo,hi,room,i,wall,distance));cuts.extend([lo,hi])
    cuts=sorted(set(round(c,6) for c in cuts));pending=[];inside=[]
    for lo,hi in zip(cuts,cuts[1:]):
        if hi-lo<.002:continue
        mid=(lo+hi)/2;choices=[p for p in spans if p[0]<=mid+.001 and p[1]>=mid-.001]
        if not choices or (shared and len({p[2].id for p in choices})<2):
            normal=np.array([-axis[1],axis[0]]);point=origin+axis*mid
            owners=[r.id for r in rooms if Polygon(r.polygon,r.holes).buffer(.001).covers(Point(point+normal*.04)) and Polygon(r.polygon,r.holes).buffer(.001).covers(Point(point-normal*.04))]
            if shared and len(owners)==1:
                inside.append(dict(opening_id=opening.id,source_opening_id=opening.id,zone_id=owners[0],action='internal-within-zone',width_m=hi-lo));continue
            return None
        _,_,room,i,wall,distance=min(choices,key=lambda p:(p[5],p[2].id))
        peers=tuple(sorted(p[2].id for p in choices))
        if pending and pending[-1]['room'].id==room.id and pending[-1]['wall']==i and pending[-1]['peers']==peers:pending[-1]['hi']=hi
        else:pending.append(dict(lo=lo,hi=hi,room=room,wall=i,line=wall,projection_m=distance,peers=peers))
    if abs(sum(p['hi']-p['lo'] for p in pending)+sum(p['width_m'] for p in inside)-opening.width)>.002:return None
    result=inside;prepared=[]
    for index,p in enumerate(pending):
        width=p['hi']-p['lo'];point=Point(origin+axis*(p['hi']+p['lo'])/2);offset=p['line'].project(point)-width/2
        if offset<-.003 or offset+width>p['line'].length+.003:return None
        oid=opening.id if len(pending)==1 and not inside else opening.id+f'_part-{index+1}'
        prepared.append((p['room'],Opening(id=oid,kind=opening.kind,wall=p['wall'],offset=max(0.,offset),width=width,height=opening.height,sill=max(0,z-p['room'].elevation))))
        result.append(dict(opening_id=oid,source_opening_id=opening.id,zone_id=p['room'].id,wall=p['wall'],projection_m=p['projection_m'],shared=shared,width_m=width,adjacent_zone_ids=sorted(set(p['peers']))))
    for room,value in prepared:room.openings.append(value)
    return result


def preview(doc,snap_m=.15,min_area_m2=.8,max_door_gap_m=1.2,infer_doorways=True,boundary_decisions=None,plan_merges=None,plan_labels=None,plan_source_id=None,document_storey_frames=None):
    documents=bool((doc.reconstruction or {}).get('document_recipe'))
    if not (doc.reconstruction or {}).get('roomplan_report') and not documents:raise ValueError('Rozdělení podle příček vyžaduje RoomPlan nebo dokumentový recept s příčkami.')
    frames={id:StoreyFrame.model_validate(frame).model_dump(mode='json') for id,frame in (document_storey_frames or {}).items()}
    if frames and not documents:raise ValueError('Konstrukční výškový rámec vyžaduje dokumentový model.')
    if documents:
        from .document_building import Recipe,partition_height
        recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);blocks={b.id:b for b in recipe.blocks}
        assets={e['id']:e for e in doc.evidence}
        for id,frame in frames.items():
            if id not in blocks:raise ValueError('Výškový rámec odkazuje na neexistující blok: '+id)
            h=frame.get('clear_height_m');refs=frame.get('source_refs',[])
            if not isinstance(h,(int,float)) or not math.isfinite(h) or not 0<blocks[id].height-h<=.35:
                raise ValueError('Konstrukční rámec musí oddělit světlou výšku a omezenou tloušťku stropního souvrství: '+id)
            if len(frame.get('note',''))<15 or not refs:raise ValueError('Konstrukční rámec vyžaduje konkrétní zdroj světlé výšky a poznámku.')
            if any(ref.get('asset_id') not in assets or not 1<=ref.get('page',0)<=max(1,assets[ref['asset_id']].get('pages') or 1) for ref in refs):
                raise ValueError('Výškový rámec odkazuje na neexistující podklad nebo stranu.')
        partial=[p.id for p in recipe.partitions if p.material_present and
                 (p.bottom_m != 0 or partition_height(p,blocks[p.block_id]) != blocks[p.block_id].height) and not
                 (p.block_id in frames and p.bottom_m==0 and abs(partition_height(p,blocks[p.block_id])-frames[p.block_id]['clear_height_m'])<1e-6)]
        if partial:
            raise ValueError('Tepelné zónování nepodporuje částečný svislý rozsah příček; 3D geometrie zůstává zachována bez celopodlažní analytické bariéry: '+', '.join(partial))
    decisions=boundary_decisions or {};zones=[];floors=[];virtuals=[];opening_audit=[];unresolved=[];proposed_ids=set();proposed_boundaries=[]
    document_features=[]
    for source in doc.rooms:
        floor=set_precision(Polygon(source.polygon,source.holes),.001)
        items,ignored=source_lines(doc,source,.75,frames)
        if documents:items,corrections=document_material_junctions(doc,source,items,floor)
        else:items,corrections=snap_lines(items,floor,snap_m)
        proposed=doorway_bridges(items,floor,snap_m,max_door_gap_m) if infer_doorways else []
        bridges=[]
        for gap in proposed:
            proposed_ids.add(gap['id'])
            proposed_boundaries.append(dict(id=gap['id'],source_room_id=source.id,points=list(gap['line'].coords),length_m=gap['line'].length,status=decisions.get(gap['id'],'unverified')))
            decision=decisions.get(gap['id'],'unverified')
            if decision=='omit':continue
            gap['kind']='verified-wall' if decision=='wall' else 'verified-air' if decision=='air' else 'unverified-gap';bridges.append(gap)
        items+=bridges;cells,merged=cells_from_lines(floor,items,min_area_m2);labels=section_labels(doc,source);level=[];zone_audit=[]
        plan_merge_audit=[]
        if plan_merges or plan_labels:
            if plan_source_id not in {e['id'] for e in doc.evidence if e['kind']=='document'}:raise ValueError('Opravy příček podle plánu vyžadují nahraný dokument.')
        for merge in plan_merges or []:
            if merge['source_room_id']!=source.id:continue
            selected=set()
            for q in merge['points']:
                matches=[i for i,c in enumerate(cells) if c.covers(Point(q))]
                if len(matches)!=1:raise ValueError('Bod slučování neleží jednoznačně uvnitř kandidátní místnosti.')
                selected.add(matches[0])
            joined=unary_union([c for i,c in enumerate(cells) if i in selected])
            if not isinstance(joined,Polygon):raise ValueError('Slučované místnosti musí přímo navazovat.')
            cells=[c for i,c in enumerate(cells) if i not in selected]+[joined]
            plan_merge_audit.append(dict(**merge,merged_cells=len(selected)))
        cells=sorted(cells,key=lambda c:(round(c.centroid.y,2),round(c.centroid.x,2)))
        for i,cell in enumerate(cells):
            cell=orient(cell,sign=1);matched=list(dict.fromkeys(label for label,point in labels if cell.buffer(.02).covers(point)))
            name=' / '.join(matched) if matched else f'{source.name} · místnost {i+1}' if documents else f'Místnost {i+1}'
            manual=[x for x in plan_labels or [] if x['source_room_id']==source.id and cell.covers(Point(x['point']))]
            if len(manual)>1:raise ValueError('Více názvů plánu připadá stejné zóně; otevřené prostory pojmenujte společně.')
            if manual:name=manual[0]['name']
            notes=[f'Uzavřený analytický obrys z příček scanu {source.id}; výška {source.height:g} m je převzatá z pracovního modelu patra.']
            if i==0:notes+=[n for n in source.notes if not n.startswith('Jedna pracovní tepelná zóna') and 'vnitřních otvorů zachováno' not in n]
            room=Room(id=f'{source.id}_zone-{i+1:02}',source_room_id=source.id,name=(name+f' · úroveň {source.story}')[:100],polygon=list(cell.exterior.coords)[:-1],holes=[list(r.coords)[:-1] for r in cell.interiors],
                      height=source.height,elevation=source.elevation,story=source.story,source_ids=source.source_ids,origin='documents' if documents else 'roomplan',notes=notes,
                      thermal_role=manual[0].get('thermal_role',source.thermal_role) if manual else source.thermal_role,
                      air_changes_override=source.air_changes_override)
            if documents:room.notes=['Odhadovaná tepelná zóna z příček dokumentového receptu; geometrie, funkce a tepelný režim vyžadují ověření.']
            level.append(room);supported=[x['id'] for x in items if cell.boundary.intersection(x['line'].buffer(.01)).length>.1]
            if manual:
                refs=manual[0].get('source_refs',[]);assets={e['id']:e for e in doc.evidence}
                if any(ref.get('asset_id') not in assets or not 1<=ref.get('page',0)<=max(1,assets[ref['asset_id']].get('pages') or 1) for ref in refs):
                    raise ValueError('Použití zóny odkazuje na neexistující podklad nebo stranu.')
                room.source_ids=list(dict.fromkeys([*room.source_ids,plan_source_id,*[ref['asset_id'] for ref in refs]]))
                room.notes.append('Popis a modelové použití podle označeného půdorysu; fyzická shoda a tepelná hranice nejsou automaticky ověřeny.')
                if manual[0].get('note'):room.notes.append(manual[0]['note'])
            zone_audit.append(dict(id=room.id,area_m2=cell.area,source_wall_ids=supported,label_point=list(cell.representative_point().coords[0]),holes=len(cell.interiors)))
        for gap in bridges:
            shared=[r.id for r in level if Polygon(r.polygon,r.holes).boundary.intersection(gap['line'].buffer(.01)).length>.1]
            if len(shared)<2:continue
            virtuals.append(dict(id=gap['id'],source_room_id=source.id,points=list(gap['line'].coords),length_m=gap['line'].length,zone_ids=shared,status='wall' if gap['kind']=='verified-wall' else 'air' if gap['kind']=='verified-air' else 'unverified'))
        suppressed={o['id'] for o in (doc.building or {}).get('suppressed_openings',[]) if o['reason']=='party-wall'}
        for opening in source.openings:
            if opening.id in suppressed:
                opening_audit.append(dict(opening_id=opening.id,source_opening_id=opening.id,action='excluded-party-wall',source_room_id=source.id));continue
            line=zone_walls(source)[opening.wall];direction=(np.array(line.coords[-1])-line.coords[0])/line.length
            start=np.array(line.coords[0])+direction*opening.offset;measured=LineString([start,start+direction*opening.width])
            result=assign_opening(opening,measured,source.elevation+opening.sill,level,snap_m+.02)
            if result:opening_audit.extend(result)
            else:unresolved.append(dict(id=opening.id,source_room_id=source.id,message='Vnější otvor nelze beze změny rozměrů přiřadit jedné hraně nové místnosti.'))
        for feature in interior_doors(doc,source):
            if documents:
                document_features.append((source,feature));continue
            if feature['room_id']!=source.id or feature['kind']!='door' or feature['height_m']<.5:continue
            v=np.array(feature.get('working_vertices',feature['vertices']));opening=Opening(id=feature['id'],kind='door',wall=0,offset=0,width=feature['width_m'],height=feature['height_m'],sill=max(0,float(v[:,2].min())-source.elevation))
            result=assign_opening(opening,segment(v),float(v[:,2].min()),level,snap_m+.02,True)
            if result:opening_audit.extend(result)
            else:unresolved.append(dict(id=opening.id,source_room_id=source.id,message='Vnitřní dveře nemají jednoznačnou uzavřenou analytickou hranici; zdroj zachován.'))
        union=unary_union(cells);missing=floor.symmetric_difference(union).area
        if missing>.005:raise ValueError(f'{source.id}: rozdělení nepokrývá původní podlahu ({missing:.3f} m²).')
        floors.append(dict(source_room_id=source.id,story=source.story,zones=zone_audit,source_area_m2=Polygon(source.polygon,source.holes).area,zoned_area_m2=sum(c.area for c in cells),
                           coverage_error_m2=missing,corrections=corrections,merged_small_cells_m2=merged,ignored_features=ignored,
                           plan_merges=plan_merge_audit,lines=[dict(id=x['id'],kind=x['kind'],points=list(x['line'].coords),
                               **{k:x[k] for k in ('source_trace','thickness_m','boundary_convention','physical_height_m') if k in x}) for x in items]))
        zones+=level
    # A documented partition can lie on a shared boundary of two mass blocks.
    # Assign its two faces after BOTH blocks have been zoned; a block-local
    # search silently loses the opposite room (and the real doorway).
    for source,feature in document_features:
        if feature['kind'] not in ('door','window'):continue
        v=np.array(feature['vertices']);low=float(v[:,2].min());high=float(v[:,2].max())
        opening=Opening(id=feature['id'],kind=feature['kind'],wall=0,offset=0,width=feature['width_m'],height=feature['height_m'],sill=max(0,low-source.elevation))
        candidates=[r for r in zones if r.story==source.story and r.elevation<=low+.01 and r.elevation+r.height>=high-.01]
        result=assign_opening(opening,segment(v),low,candidates,snap_m+.02,True)
        if result:opening_audit.extend(result)
        else:unresolved.append(dict(id=opening.id,source_room_id=source.id,message='Vnitřní otvor nemá jednoznačnou dvojici analytických hranic; zdroj zachován.'))
    for part in (doc.building or {}).get('parts',[]):
        if part.get('details',{}).get('requires_thermal_zone'):
            unresolved.append(dict(id=part['id'],source_room_id=part['room_ids'][0],
                message='Otvor ve štítu vyžaduje analytický prostor pod šikmou střechou.'))
    if len(zones)>200:raise ValueError('Návrh překročil limit 200 tepelných zón; upravte příčky nebo minimální plochu.')
    unknown=set(decisions)-proposed_ids
    if unknown:raise ValueError('Rozhodnutí odkazuje na neexistující nebo neaktivní hranici průchodu.')
    draft=doc.model_copy(deep=True);draft.thermal_zones=zones;draft.approved_revision=None
    parameters=dict(snap_m=snap_m,min_area_m2=min_area_m2,max_door_gap_m=max_door_gap_m,infer_doorways=infer_doorways,boundary_decisions=decisions)
    if plan_merges or plan_labels:parameters.update(plan_merges=plan_merges or [],plan_labels=plan_labels or [],plan_source_id=plan_source_id)
    if frames:parameters['document_storey_frames']=frames
    draft.zoning=dict(version=1,status='draft',source_signature=source_signature(doc),parameters=parameters,
                      floors=floors,virtual_boundaries=virtuals,proposed_boundaries=proposed_boundaries,opening_assignments=opening_audit,unresolved_openings=unresolved,
                      method=('Document partition traces with assumed zone function; original drawings and building stay unchanged.' if documents else 'Measured wall/door planar graph; bounded endpoint snapping, polygonization and explicit proposed doorway closures. Original scan stays unchanged.'))
    if frames:
        draft.zoning['document_storey_frames']=frames
        draft.zoning['boundary_convention_note']='Gross analytical storey planes, with separately source-bound clear heights. Physical partitions are NOT extended. This convention does not prove the actual slab/shaft closure or the conditioned boundary; those require separate physical/source review.'
    if documents:
        from .drawing_stairs import attach_display
        attach_display(draft)
    from .roof_geometry import attach
    attach(draft)
    from .geometry import validate
    return dict(revision=doc.revision,zones=[r.model_dump() for r in zones],report=draft.zoning,validation=validate(draft),preview_document=draft.model_dump())


def state(doc):
    from .zone_labels import labels
    return dict(project_id=doc.id,revision=doc.revision,current=current(doc),zoning=doc.zoning,document_storey_frame_schema=StoreyFrame.model_json_schema(),
                zones=[r.model_dump() for r in doc.thermal_zones or []],labels=labels(doc),source_scans=len(doc.rooms))
