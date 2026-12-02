"""Derived rooms and ONE opening registry from registered original GLBs.

Scan overlap ownership, heights, doorway closures and photo correspondences are
explicit hypotheses. Originals and the pre-conversion building stay recoverable.
"""
import copy,math,hashlib,json,time
from pathlib import Path
from collections import defaultdict
import numpy as np
from pydantic import Field
from shapely import set_precision,union_all
from shapely.geometry import Polygon,LineString,Point,box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from .models import Model,Room,Opening
from . import store,scan_assembly as sa,glb_structure,thermal_zoning as tz,building_completion as mesh
from . import glb_stairs,building_fusion

VERSION='registered-scan-thermal-1'


class Scan(Model):
    asset_id:str
    name:str=Field(min_length=2,max_length=60)
    story:int
    height_m:float=Field(ge=2,le=12)
    note:str=Field(min_length=10,max_length=1500)


class PhotoLink(Model):
    asset_id:str
    part_name:str
    building_part_id:str
    note:str=Field(min_length=10,max_length=1500)


class Request(Model):
    revision:int
    scans:list[Scan]=Field(min_length=1,max_length=20)
    photo_links:list[PhotoLink]=Field(default_factory=list,max_length=100)
    photo_only_ids:list[str]=Field(default_factory=list,max_length=100)
    stairs:list[glb_stairs.Stair]=Field(default_factory=list,max_length=20)
    envelope:building_fusion.Envelope|None=None
    snap_m:float=Field(default=.14,ge=.01,le=.25)
    opening_projection_m:float=Field(default=.3,ge=.01,le=.5)
    max_door_gap_m:float=Field(default=1.2,ge=0,le=1.5)
    wall_thickness_m:float=Field(default=.16,ge=.05,le=.5)
    note:str=Field(min_length=10,max_length=2000)
    preview_sha256:str|None=None


def source_signature(doc):
    return sa.stamp(dict(assembly=doc.scan_assembly,rooms=[r.model_dump(mode='json') for r in doc.rooms],recipe=(doc.reconstruction or {}).get('document_recipe'),sources={e['id']:e['sha256'] for e in doc.evidence if not e.get('generated')}))


def implementation_signature():return sa.stamp({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__),Path(glb_stairs.__file__),Path(building_fusion.__file__)]})


def current(doc):return bool((doc.zoning or {}).get('kind')==VERSION and doc.zoning['scan_signature']==source_signature(doc) and doc.zoning.get('implementation_sha256')==implementation_signature())


def polygons(g):
    if g.geom_type=='Polygon':return [g] if g.area>1e-7 else []
    return [p for q in getattr(g,'geoms',[]) for p in polygons(q)]


def lines(g):
    if g.geom_type=='LineString':return [g] if g.length>.005 else []
    return [p for q in getattr(g,'geoms',[]) for p in lines(q)]


def floor_poly(info):return unary_union([Polygon(r['exterior'],r['holes']) for r in info['floor_regions']])


def narrow_cells(cells):
    audit=[]
    while len(cells)>1:
        small=next((i for i,p in enumerate(cells) if 2*p.area/max(p.length,.001)<.14),None)
        if small is None:break
        p=cells[small];candidates=[(p.boundary.intersection(q.boundary).length,j) for j,q in enumerate(cells) if j!=small];length,j=max(candidates)
        if length<.01:break
        merged=unary_union([p,cells[j]])
        if merged.geom_type!='Polygon':break
        audit.append(dict(area_m2=p.area,reason='Úzký pás mezi osou skenované stěny a obvodem podlahy; připojen k sousední analytické buňce.'))
        cells=[q for k,q in enumerate(cells) if k not in {small,j}]+[merged]
    return cells,audit


def inspect_sources(doc,request):
    if doc.revision!=request.revision:raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    poses=sa._poses(doc);ids=[s.asset_id for s in request.scans]
    if len(ids)!=len(set(ids)):raise ValueError('Scan je ve vstupu vícekrát.')
    if set(ids)!={s['asset_id'] for s in (doc.scan_assembly or {}).get('sources',[])}:raise ValueError('Zadejte právě všechny scany uložené sestavy; podlaží nesmí potichu zmizet.')
    output=[]
    for config in request.scans:
        pose=poses[config.asset_id]
        if pose['basis']=='unregistered':raise ValueError('Scan nemá určenou polohu.')
        info=sa.inspect(doc,config.asset_id);_,path=sa.source(doc,config.asset_id);_,parts=glb_structure.geometry(path)
        a=math.radians(pose['rotation_deg']);rot=np.array([[math.cos(a),-math.sin(a),0],[math.sin(a),math.cos(a),0],[0,0,1]])
        moved=[{**p,'vertices':p['vertices']@rot.T+pose['translation']} for p in parts]
        poly=floor_poly(info);from shapely import affinity
        poly=set_precision(affinity.translate(affinity.rotate(poly,pose['rotation_deg'],origin=(0,0)),*pose['translation'][:2]),.001)
        if poly.is_empty:raise ValueError('Scan nemá použitelnou podlahu.')
        items=[];ignored=[]
        for p in moved:
            kind='measured-wall' if p['name'].lower().startswith('wall') else 'measured-door' if p['name'].lower().startswith('door') else None
            if not kind:continue
            line=tz.segment(p['vertices']);h=float(np.ptp(p['vertices'][:,2]))
            if line.length<.08 or kind=='measured-wall' and h<config.height_m*.6:
                ignored.append(dict(part=p['name'],height_m=h));continue
            items.append(dict(id=config.asset_id+':'+p['name'],line=line,kind=kind,source_ids=[config.asset_id]))
        items,corrections=tz.snap_lines(items,poly,request.snap_m)
        bridges=tz.doorway_bridges(items,poly,request.snap_m,request.max_door_gap_m) if request.max_door_gap_m else []
        cells,small=tz.cells_from_lines(poly,items+bridges,.8);cells,slivers=narrow_cells(cells)
        output.append(dict(config=config,pose=pose,info=info,parts=moved,floor=poly,elevation=info['floor_z_m']+pose['translation'][2],items=items,bridges=bridges,cells=cells,corrections=corrections,slivers=slivers,small=small,ignored=ignored))
    return output


def schema(doc):
    choices=[]
    for s in (doc.scan_assembly or {}).get('sources',[]):
        _,path=sa.source(doc,s['asset_id']);_,parts=glb_structure.geometry(path)
        heights=sorted(float(np.ptp(p['vertices'][:,2])) for p in parts if p['name'].lower().startswith('wall') and np.ptp(p['vertices'][:,2])>=2)
        groups=[]
        for h in heights:
            if not groups or h-np.median(groups[-1])>.04:groups.append([h])
            else:groups[-1].append(h)
        choices.append(dict(asset_id=s['asset_id'],filename=s['filename'],floor_elevation_m=s['floor_z_m']+s['placement']['translation'][2],wall_height_groups=[dict(height_m=float(np.median(g)),count=len(g)) for g in groups]))
    reference=(doc.zoning or {}).get('source_building') or doc.building or {}
    return dict(project_id=doc.id,revision=doc.revision,schema=Request.model_json_schema(),sources=choices,photo_openings=[{k:p.get(k) for k in ['id','kind','source_ids','details']} for p in reference.get('parts',[]) if p['kind'] in ['window','door']],method='Explicit source priority per floor removes duplicate footprint coverage. Wall/door graph defines rooms; photo links enrich one canonical opening rather than add duplicate geometry.',limitations=['Pořadí scanů je explicitní pracovní rozhodnutí o vlastnictví překryvů, nikoli důkaz shody.', 'Výšky a tepelný režim jsou předpoklady, pokud chybí potvrzený strop a vytápění.', 'Neověřené uzávěry průchodů a nespárované otvory zůstávají překážkou výpočtu.'])


def preview(doc,request):
    started=time.perf_counter()
    sources=inspect_sources(doc,request);source_building=copy.deepcopy((doc.zoning or {}).get('source_building') or doc.building)
    if not source_building:source_building=dict(status='draft',parts=[],apertures=[],input_rooms=[r.model_dump(mode='json') for r in doc.rooms],footprint=[],envelope_closure=dict(volume_m3=0),warnings=['Chybí doložený exteriérový/střešní podklad; doplnit okolí a fotografické pokrytí.'])
    photo_parts={p['id']:p for p in source_building['parts'] if p['kind'] in ['window','door']}
    links=defaultdict(list)
    for link in request.photo_links:
        p=photo_parts.get(link.building_part_id)
        if not p:raise ValueError('Fotografický otvor neexistuje: '+link.building_part_id)
        if not p.get('source_ids') or not set(p['source_ids'])<={e['id'] for e in doc.evidence if not e.get('generated')}:raise ValueError('Fotografický otvor nemá platný původní podklad.')
        source=next((s for s in sources if s['config'].asset_id==link.asset_id),None)
        found=[p for p in source['parts'] if p['name']==link.part_name] if source else []
        if len(found)!=1 or not found[0]['name'].lower().startswith(p['kind']):raise ValueError('Neplatné přiřazení fotografie k pojmenovanému otvoru scanu.')
        links[(link.asset_id,link.part_name)].append(link)
    if len({l.building_part_id for l in request.photo_links})!=len(request.photo_links):raise ValueError('Fotografický otvor lze přiřadit jen jednou.')
    if set(request.photo_only_ids)-set(photo_parts):raise ValueError('Neznámý samostatný fotografický otvor.')
    if set(request.photo_only_ids)&{l.building_part_id for l in request.photo_links}:raise ValueError('Spárovaný otvor nelze přidat znovu z fotografie.')
    zones=[];floor_audit=[];ownership=defaultdict(list);virtuals=[];issues=[];all_measured=[];cell_origins={};cell_names={}
    for source in sources:
        config=source['config'];level=source['elevation'];key=(config.story,round(level,2));occupied=unary_union(ownership[key]);mask=source['floor'].difference(occupied);ownership[key].append(source['floor'])
        clipped=[]
        for cell_index,cell in enumerate(source['cells']):
            for q in polygons(set_precision(cell.intersection(mask),.001)):clipped.append((q,cell_index))
        fragments=[]
        for cell,cell_index in clipped:
            # Actual upper floor planes prevent overlapping thermal volumes;
            # splitting/capping is a labelled ceiling hypothesis, never a survey.
            pending=[(cell,config.height_m,False)]
            for upper in sources:
                z=upper['elevation']
                if z<=level+.1 or z>=level+config.height_m-.01:continue
                next_parts=[]
                for part,h,assumed in pending:
                    for q in polygons(part.difference(upper['floor'])):next_parts.append((q,h,assumed))
                    for q in polygons(part.intersection(upper['floor'])):next_parts.append((q,min(h,z-level),True))
                pending=next_parts
            fragments.extend((*p,cell_index) for p in pending)
        count=0;dropped=0.
        for cell,height,capped,cell_index in sorted(fragments,key=lambda c:(c[0].centroid.y,c[0].centroid.x)):
            if cell.area<.25 or cell.area<.8 and 2*cell.area/max(cell.length,.001)<.22:dropped+=cell.area;continue
            cell=orient(cell.simplify(.001,preserve_topology=True),sign=1);count+=1;rid='st-'+config.asset_id[:8]+f'-{count:02}'
            notes=[config.note,request.note,'Pracovní místnost ze sítě skenovaných stěn a dveří. Tepelný režim, topný okruh a skutečné skladby vyžadují ověření.','Překryvná plocha je přidělena prvnímu scanu na tomto podlaží; nejde o zaměřenou opravu registrace.']
            if capped:notes.append('Stropní rovina odvozena z podlahy horního scanu. Tloušťka a skladba stropu nejsou potvrzené.')
            zones.append(Room(id=rid,source_room_id='scan-'+config.asset_id[:8],name=(config.name+f' · prostor {count}')[:100],polygon=list(cell.exterior.coords)[:-1],holes=[list(h.coords)[:-1] for h in cell.interiors],height=height,elevation=level,story=config.story,origin='documents',source_ids=[config.asset_id],notes=notes))
            cell_origins[rid]=(config.asset_id,cell_index);cell_names[(config.asset_id,cell_index)]=config.name+f' · místnost {cell_index+1}'
        floor_audit.append(dict(asset_id=config.asset_id,name=config.name,story=config.story,source_area_m2=source['floor'].area,owned_area_m2=mask.area,overlap_removed_m2=source['floor'].intersection(occupied).area,dropped_slivers_m2=dropped,zones=count,corrections=source['corrections'],merged_wall_strips=source['slivers'],ignored_parts=source['ignored']))
        if dropped>.01:issues.append(dict(id='slivers-'+config.asset_id[:8],kind='coverage',message=f'Po odečtu překryvů zůstalo {dropped:.3f} m² malých nebo úzkých fragmentů; nejsou vydávané za místnosti a vyžadují ověření.'))
        all_measured.extend(dict(**x,story=config.story,elevation=level) for x in source['items'])
        for gap in source['bridges']:
            affected=[r.id for r in zones if config.asset_id in r.source_ids and Polygon(r.polygon,r.holes).boundary.intersection(gap['line'].buffer(.02)).length>.1]
            if len(affected)>1:virtuals.append(dict(id=gap['id'],source_room_id='scan-'+config.asset_id[:8],zone_ids=affected,points=list(gap['line'].coords),length_m=gap['line'].length,status='unverified'))
    if not zones or len(zones)>200:raise ValueError('Návrh musí obsahovat 1–200 platných zón.')
    candidates=[]
    for source in sources:
        for p in source['parts']:
            if not p['name'].lower().startswith(('window','door')):continue
            kind='window' if p['name'].lower().startswith('window') else 'door';f=sa._feature(p,name=p['name'],kind=kind);sid=source['config'].asset_id;photo_links=links.get((sid,p['name']),[]);refs=[photo_parts[l.building_part_id] for l in photo_links]
            oid='so-'+sid[:8]+'-'+p['name'].lower();candidates.append(dict(id=oid,kind=kind,line=tz.segment(p['vertices']),z=float(p['vertices'][:,2].min()),width=f['width_m'],height=f['height_m'],story=source['config'].story,asset_id=sid,part_name=p['name'],source_ids=list(dict.fromkeys([sid,*[i for q in refs for i in q['source_ids']]])),photo_links=[l.model_dump(mode='json') for l in photo_links],basis='scan geometry + explicit photo correspondence' if refs else 'scan geometry; appearance not photographed',source_geometry=f))
    for pid in request.photo_only_ids:
        p=photo_parts[pid];v=np.array(p['vertices']);f=sa._feature(p,name=pid,kind=p['kind']);z=float(v[:,2].min());possible=[s for s in sources if s['elevation']<=z+.1 and s['elevation']+s['config'].height_m>=z+f['height_m']-.1]
        if not possible:raise ValueError('Fotografický otvor nemá odpovídající úroveň.')
        selected=min(possible,key=lambda s:s['floor'].boundary.distance(Point(f['center'][:2])))
        candidates.append(dict(id='photo-'+pid,kind=p['kind'],line=tz.segment(v),z=z,width=f['width_m'],height=f['height_m'],story=selected['config'].story,asset_id=None,part_name=pid,source_ids=p['source_ids'],photo_links=[],basis='photo-only estimated dimensions; no scan counterpart assigned',source_geometry=f))
    # Reuse the explicit same-opening links already reviewed during registration.
    # This combines provenance, never fuses features merely because they are near.
    by_feature={(c['asset_id'],c['part_name']):c for c in candidates};aliased=set()
    for source in sources:
        for match in source['pose'].get('opening_matches',[]):
            ref=match['target'];a=by_feature.get((source['config'].asset_id,match['source_name']));b=by_feature.get((ref.get('asset_id'),ref.get('part_name')))
            if not a or not b or a is b:continue
            b['source_ids']=list(dict.fromkeys([*b['source_ids'],*a['source_ids']]))
            b.setdefault('scan_aliases',[]).append(dict(asset_id=a['asset_id'],part_name=a['part_name'],note=match['note'],source_geometry=a['source_geometry']))
            aliased.add(a['id'])
    candidates=[c for c in candidates if c['id'] not in aliased]
    openings=[];assignments=[]
    for c in candidates:
        # Do not turn tall stair passages or duplicate detections into windows
        # or resize them to make an assignment succeed.
        eligible=[r for r in zones if r.story==c['story'] and r.elevation<=c['z']+.04 and r.elevation+r.height>=c['z']+c['height']-.04]
        opening=Opening(id=c['id'],kind=c['kind'],wall=0,offset=0,width=c['width'],height=c['height'],sill=0)
        assigned=tz.assign_opening(opening,c['line'],c['z'],eligible,request.opening_projection_m) if eligible else None
        if not assigned:
            issues.append(dict(id=c['id'],message='Otvor '+c['part_name']+' nemá jednoznačnou hranici vhodné výšky; originál zachován.',asset_id=c['asset_id'],kind=c['kind']));continue
        owners=list(dict.fromkeys(a['zone_id'] for a in assigned));assignments+=assigned
        openings.append({**c,'zone_ids':owners,'assignments':assigned})
    stair_parts,circulation=glb_stairs.compile(doc,request.stairs,zones)
    parts=list(stair_parts);physical=defaultdict(list);wall_audit=[];display_floors={}
    def add(pid,name,kind,poly,lo,hi,mapper,owner_ids,source_ids,details,color):
        if poly.is_empty:return
        v,f=mesh.mesh_from_polygon(poly,lo,hi,mapper)
        if not f:return
        audit=mesh.closure(np.asarray(v),f)
        if audit['boundary_edges'] or audit['nonmanifold_edges']:raise ValueError('Neuzavřená odvozená konstrukce '+pid)
        parts.append(dict(id=pid,name=name,kind=kind,vertices=v,faces=f,source_ids=source_ids,provenance='registered-scan-derived',room_ids=owner_ids,color=color,details=details,closure=audit))
    groups=defaultdict(list)
    for r in zones:groups[(r.story,round(r.elevation,3))].append(r)
    for (story,elevation),rooms in groups.items():
        network=union_all([Polygon(r.polygon,r.holes).boundary for r in rooms],grid_size=.001)
        for j,line in enumerate(lines(network)):
            # Split polyline corners so each wall profile has one rigid axis.
            coords=list(line.coords)
            for k,(a,b) in enumerate(zip(coords,coords[1:])):
                edge=LineString([a,b]);length=edge.length
                if length<.005:continue
                mid=edge.interpolate(.5,normalized=True);owners=[r for r in rooms if Polygon(r.polygon,r.holes).boundary.buffer(.002).covers(mid)];owner_ids=[r.id for r in owners]
                if not owners:continue
                if len(owners)>1 and len({cell_origins[r.id] for r in owners})==1:continue
                wall_sources=[x['id'] for x in all_measured if x['story']==story and x['line'].distance(mid)<request.snap_m+.04 and abs(np.dot((np.array(b)-a)/length,(np.array(x['line'].coords[-1])-x['line'].coords[0])/x['line'].length))>.96]
                if not wall_sources:
                    if len(owners)>1:virtuals.append(dict(id=f'seam-{story}-{j}-{k}',zone_ids=[r.id for r in owners],points=[a,b],length_m=length,status='unverified'))
                    else:issues.append(dict(id=f'edge-{story}-{j}-{k}',message='Část obvodu nemá skenovanou stěnu; vznikla ořezem překryvu.',kind='boundary'))
                    continue
                high=max(r.elevation+r.height for r in owners);profile=box(0,elevation,length,high);axis=(np.array(b)-a)/length;normal=np.array([-axis[1],axis[0]]);mapper=lambda x,z,d,a=np.array(a),axis=axis,normal=normal:[*(a+axis*x+normal*d),z]
                pid=f'stw-{story}-{j}-{k}';cuts=[]
                outward=-normal if Polygon(owners[0].polygon,owners[0].holes).covers(Point(np.array(mid.coords[0])+normal*.04)) else normal
                for o in openings:
                    if o['story']!=story:continue
                    cuts_for_opening=[]
                    for assigned in o['assignments']:
                        if assigned['zone_id'] not in owner_ids:continue
                        room=next(r for r in owners if r.id==assigned['zone_id'])
                        aperture=next((p for p in room.openings if p.id==assigned['opening_id']),None)
                        if aperture is None:continue
                        host=tz.zone_walls(room)[aperture.wall];start,end=np.array(host.coords);direction=(end-start)/host.length
                        # Use the exact analytical host, not every nearby scan
                        # line. Parallel outlines can lie inside the projection
                        # tolerance but must never receive duplicate glazing.
                        if edge.difference(host.buffer(.002)).length>.003:continue
                        center=start+direction*(aperture.offset+aperture.width/2)
                        t=float((center-np.array(a))@axis);lo=max(0,t-aperture.width/2);hi=min(length,t+aperture.width/2)
                        if hi-lo>.003:cuts_for_opening.append(box(lo,o['z'],hi,o['z']+o['height']))
                    if not cuts_for_opening:continue
                    cut=unary_union(cuts_for_opening).intersection(profile)
                    if cut.is_empty:continue
                    profile=profile.difference(cut);cuts.append(o['id']);aperture_id=o['id']+'-'+pid;physical[o['id']].append(aperture_id)
                    add(aperture_id,('Okno · ' if o['kind']=='window' else 'Dveře · ')+o['part_name'],o['kind'],cut,-.018,.018,mapper,owner_ids,o['source_ids'],dict(canonical_opening_id=o['id'],part_id=pid,interior_glazing=len(owners)>1,exterior_normal=[*map(float,outward),0],basis=o['basis'],photo_links=o['photo_links']), '#7ca6b1' if o['kind']=='window' else '#9a927e')
                add(pid,'Stěna ze scanu','partition' if len(owners)>1 else 'facade',profile,-request.wall_thickness_m/2,request.wall_thickness_m/2,mapper,owner_ids,list(dict.fromkeys(i for r in owners for i in r.source_ids)),dict(a=list(a),b=list(b),source_wall_ids=wall_sources,opening_ids=cuts,profile_area_before_m2=length*(high-elevation),profile_area_after_m2=profile.area,thickness_basis='display assumption; scan mesh thickness is not a verified construction assembly'),'#d5dbcd')
                wall_audit.append(dict(id=pid,zone_ids=[r.id for r in owners],opening_ids=cuts,source_wall_ids=wall_sources))
        for r in rooms:
            region=glb_stairs.floor_region(r,circulation)
            display_floors[r.id]=[dict(polygon=list(p.exterior.coords)[:-1],holes=[list(h.coords)[:-1] for h in p.interiors]) for p in polygons(region)]
            add(r.id+'-floor',r.name+' · podlaha','slab',region,r.elevation-.1,r.elevation,None,[r.id],r.source_ids,dict(thickness_basis='display assumption',stair_openings=[o['id'] for o in circulation['stair_openings'] if o['upper_story']==r.story]),'#adafa5')
    # Keep only the photographed roof, balcony and ornaments, never old facade
    # walls/glazing on top of the new canonical wall/opening system.
    retained=[]
    for p in source_building['parts']:
        if p['kind'] not in ['roof','frame','panel','slab']:continue
        if p['kind']=='slab' and 'balcon' not in p['id']:continue
        if p['kind']=='frame' and 'balcon' not in p['id'] and 'gable' not in p['id']:continue
        if p['id'].startswith('balcony-door-frame'):continue
        q=copy.deepcopy(p);q['room_ids']=[];retained.append(q)
    parts+=retained
    registry=[]
    for o in openings:
        record={k:v for k,v in o.items() if k not in ['line','assignments']};record['physical_part_ids']=physical[o['id']];record['thermal_opening_ids']=[a['opening_id'] for a in o['assignments']]
        if not record['physical_part_ids']:issues.append(dict(id=o['id'],kind=o['kind'],message='Analytický otvor nemá fyzickou stěnu; vazba vyžaduje opravu.'))
        area=sum(p['closure']['volume_m3']/.036 for p in parts if p['id'] in record['physical_part_ids'])
        record['physical_area_m2']=area
        record['measured_area_m2']=o['width']*o['height']
        if abs(area-record['measured_area_m2'])>.02:raise ValueError('Plocha stavební výplně neodpovídá jedinému analytickému otvoru: '+o['id'])
        registry.append(record)
    draft=doc.model_copy(deep=True);draft.thermal_zones=zones;draft.approved_revision=None;draft.thermal_roof=None
    report=dict(kind=VERSION,status='draft',scan_signature=source_signature(doc),source_signature=tz.source_signature(doc),parameters=request.model_dump(mode='json',exclude={'preview_sha256','revision'}),source_building=source_building,floors=floor_audit,virtual_boundaries=virtuals,proposed_boundaries=[],opening_assignments=assignments,unresolved_openings=issues,canonical_openings=registry,wall_connections=wall_audit,unlinked_photo_openings=[dict(id=p['id'],source_ids=p['source_ids'],reason='Starší fotografický otvor není jednoznačně přiřazený; nevytváří se další sklo vedle otvorů scanu.') for p in photo_parts.values() if p['id'] not in set(request.photo_only_ids)|{l.building_part_id for l in request.photo_links}],retained_photo_part_ids=[p['id'] for p in retained],method='Registered GLB wall/door graph; explicit overlap priority and photo links; one canonical opening registry shared by thermal and physical walls.',assumptions=['Každá geometrická místnost je zatím jedna pracovní vytápěná zóna; otopné okruhy ani režim nejsou potvrzené.','Výšky pocházejí ze skupin stěn nebo odvozených horních podlah; neověřené stropní skladby se nevymýšlejí.','Při odstranění opakované plochy má přednost výslovné pořadí scanů; vlastnická hranice není automaticky fyzická příčka.'])
    draft.zoning=report
    report['implementation_sha256']=implementation_signature()
    report['vertical_circulation']=circulation
    report['display_floor_regions']=display_floors
    draft.building={**source_building,'parts':parts,'apertures':registry,'scan_thermal':dict(version=VERSION,scan_signature=report['scan_signature'],assembly_asset_id=doc.scan_assembly['asset_id']),'input_rooms':[r.model_dump(mode='json') for r in draft.rooms],'status':'draft','scene_sha256':sa.stamp(parts),'warnings':report['assumptions']}
    from .zone_labels import codes
    from . import zone_editing
    groups=[];origins=defaultdict(list)
    for r in zones:origins[cell_origins[r.id]].append(r)
    for origin,rooms in origins.items():
        joined=unary_union([Polygon(r.polygon,r.holes) for r in rooms])
        if len(rooms)>1 and joined.geom_type=='Polygon':groups.append(dict(id='scan-room-'+sa.stamp(origin)[:14],name=cell_names[origin],member_ids=[r.id for r in rooms],reason='Jedna půdorysná místnost ze scanu; původní výškové části zachované, nikoli nová příčka u hrany horní podlahy.',preserve_level_parts=True,surface_export_version='prismatic-cells-1'))
    if groups:draft=zone_editing.compose(draft,zones,groups)
    zones=draft.thermal_zones
    report=draft.zoning
    for floor in report['floors']:
        floor['spatial_parts']=floor['zones'];floor['zones']=sum(floor['asset_id'] in r.source_ids for r in zones)
    draft.zoning['zone_codes']={r.id:f'Z{i+1:02}' for i,r in enumerate(zones)}
    draft.zoning['zone_codes']=codes(draft)
    if request.envelope:
        draft.building=building_fusion.compile(doc,draft.building,report,request.envelope)
    if doc.site_context:
        from . import site_context
        context=doc.site_context;registration=context['registration']
        proposal=site_context.preview(draft,context['bundle_id'],context['target_id'],registration['front_edge'],registration['source_points'],registration['target_points_sjtsk'],registration['vertical_offset_bpv_m'],registration.get('ground_anchor'))
        draft=site_context.apply(draft,proposal)
        report=draft.zoning
        report['context_refresh']=dict(bundle_id=context['bundle_id'],registration_preserved=True,scene_sha256=draft.site_context['scene_sha256'])
    from .geometry import validate
    from .geometry import room_volume
    draft.building['energy_ready']=False
    draft.building['source_revision']=doc.revision
    draft.building['compiler_seconds']=time.perf_counter()-started
    draft.building['envelope_closure']=dict(volume_m3=sum(room_volume(draft,r) for r in zones),scope='Working thermal cell volume sum; global physical shell enclosure is unverified.')
    validation=validate(draft);signature=sa.stamp(dict(implementation_sha256=report['implementation_sha256'],scan_signature=report['scan_signature'],request=request.model_dump(mode='json',exclude={'preview_sha256','revision'}),zones=[r.model_dump(mode='json') for r in zones],registry=registry,parts=draft.building['scene_sha256'],context=report.get('context_refresh')))
    return dict(project_id=doc.id,revision=doc.revision,preview_sha256=signature,zones=[r.model_dump(mode='json') for r in zones],report=report,validation=validation,preview_document=draft.model_dump(mode='json'))
