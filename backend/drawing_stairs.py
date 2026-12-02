"""Reviewed drawing stairs. XY comes from source traces; Z/risers retain uncertainty.

No PDF vision, automatic stair inference, energy approval or database writes.
"""
import math
import numpy as np
from shapely.geometry import Polygon,LineString,Point,box
from shapely.ops import unary_union
from . import building_completion as mesh


def target_z(stair, block):
    return block.elevation+block.height+block.roof_thickness_m if stair.destination=='roof' else block.elevation


def validate(recipe,sheets,polys):
    from .document_building import points,check_trace_reference
    blocks={b.id:b for b in recipe.blocks}
    for s in recipe.stairs:
        if s.lower_block_id not in blocks or s.upper_block_id not in blocks:raise ValueError('Neznámý blok schodiště.')
        low,high=blocks[s.lower_block_id],blocks[s.upper_block_id]
        if s.external:
            if s.destination!='roof' or high.roof_kind!='flat' or s.thermal_connection:
                raise ValueError('Vnější schodiště vyžaduje doloženou plochou střešní terasu bez tepelného napojení.')
        elif s.destination!='floor' or high.story!=low.story+1 or abs(low.elevation+low.height-high.elevation)>.01:raise ValueError('Schodiště musí spojovat sousední navazující podlaží.')
        start=low.elevation+s.lower_start_m
        end=target_z(s,high)
        if start>=end:raise ValueError('Nástup schodiště musí ležet pod horní podlahou.')
        if s.lower_start_m and s.thermal_connection and not (s.thermal_connection.air_reference and (s.thermal_connection.air_opening or s.thermal_connection.air_openings)):
            raise ValueError('Zvýšený nástup vyžaduje samostatný zdrojový průřez na hrubém rozhraní buněk; nástupní podesta jej sama nedokládá.')
        check_trace_reference(s.flights[0].trace,s.reference,sheets,low.story)
        if s.thermal_connection:
            t=s.thermal_connection
            for trace in (t.air_openings or ([t.air_opening] if t.air_opening else [])):
                check_trace_reference(trace,t.air_reference,sheets,high.story)
        cursor=0.;previous=None
        landing_polys=[]
        for landing in s.landings:
            p=Polygon(points(landing.trace,sheets))
            if not p.is_valid or p.area<.1:raise ValueError('Neplatná podesta.')
            if not s.external and (not polys[low.id].buffer(.05).covers(p) or not polys[high.id].buffer(.05).covers(p)):raise ValueError('Podesta přesahuje připojené podlaží.')
            landing_polys.append((landing.fraction,p))
        for f in s.flights:
            xy=points(f.trace,sheets)
            if len(xy)!=2 or f.end_fraction<=f.start_fraction or abs(f.start_fraction-cursor)>1e-6:raise ValueError('Výškové pořadí ramen nenavazuje.')
            line=LineString(xy);rise=(end-start)*(f.end_fraction-f.start_fraction)
            if line.length<.5 or not .08<=rise/f.risers<=.3:raise ValueError('Neplatná výška stupně nebo délka ramene.')
            foot=line.buffer(f.width_m/2,cap_style=2)
            if not s.external and (not polys[low.id].buffer(.05).covers(foot) or not polys[high.id].buffer(.05).covers(foot)):raise ValueError('Rameno přesahuje připojené podlaží.')
            if previous is not None:
                joins=[p for fraction,p in landing_polys if abs(fraction-cursor)<1e-6 and p.buffer(.02).covers(Point(previous)) and p.buffer(.02).covers(Point(xy[0]))]
                if math.dist(previous,xy[0])>.02 and not joins:raise ValueError('Mezi rameny chybí navazující podesta.')
            previous=xy[1];cursor=f.end_fraction
        if abs(cursor-1)>1e-6:raise ValueError('Schodiště nedosahuje horního patra.')
        opening=Polygon(points(s.upper_opening,sheets))
        if not opening.is_valid or opening.area<.1 or (not s.external and not polys[high.id].buffer(.05).covers(opening)):raise ValueError('Neplatný stropní otvor schodiště.')
        for f in s.flights:
            if not opening.buffer(.02).covers(LineString(points(f.trace,sheets)).buffer(f.width_m/2,cap_style=2)):raise ValueError('Stropní otvor nepokrývá ramena.')
        if s.external and not polys[high.id].buffer(.05).covers(Point(previous)):
            raise ValueError('Vnější schodiště nedosahuje cílové střešní terasy.')


def compile(recipe,sheets,polys):
    from .document_building import points
    blocks={b.id:b for b in recipe.blocks};parts=[];holes={};connections=[]
    for s in recipe.stairs:
        low,high=blocks[s.lower_block_id],blocks[s.upper_block_id];start=low.elevation+s.lower_start_m;end=target_z(s,high);rise=end-start
        def add(pid,name,v,f,detail):
            closure=mesh.closure(np.asarray(v),f)
            if closure['boundary_edges'] or closure['nonmanifold_edges']:raise ValueError('Neuzavřené rameno/podesta: '+pid)
            parts.append(dict(id=pid,name=name,kind='stair',vertices=v,faces=f,room_ids=[low.id,high.id],
                source_ids=[s.reference.asset_id],provenance=s.reference.basis,color='#bd9a69',closure=closure,
                details=dict(reference=s.reference.model_dump(),stair_id=s.id,lower_story=low.story,upper_story=high.story,
                    lower_z=start,upper_z=end,external=s.external,destination=s.destination,lower_start_m=s.lower_start_m,thermal_status='operational_estimate' if s.thermal_connection else 'unverified',individual_steps_measured=False,
                    dimension_note=s.dimension_note,**detail)))
        for i,f in enumerate(s.flights):
            a,b=np.asarray(points(f.trace,sheets));axis=(b-a)/np.linalg.norm(b-a);normal=np.array([-axis[1],axis[0]])
            run=float(np.linalg.norm(b-a));z0=start+rise*f.start_fraction;z1=start+rise*f.end_fraction
            # A stepped, closed thin soffit follows each horizontal tread.
            n=f.risers;profile=[(0,z0-.16),(run,z1-.16),(run,z1)]
            for k in range(n-1,-1,-1):profile.extend([(k*run/n,z0+(k+1)*(z1-z0)/n),(k*run/n,z0+k*(z1-z0)/n)])
            mapper=lambda x,z,d:[*(a+axis*x+normal*d),z]
            v,faces=mesh.mesh_from_polygon(Polygon(profile),-f.width_m/2,f.width_m/2,mapper)
            add(s.id+f'-flight-{i+1}',s.name+f' · rameno {i+1}',v,faces,dict(shape='drawing-flight-estimate',risers=n,steps=n,treads=n,tread_m=run/n,riser_m=(z1-z0)/n,width_m=f.width_m,run_m=run))
        for i,landing in enumerate(s.landings):
            z=start+rise*landing.fraction;v,f=mesh.mesh_from_polygon(Polygon(points(landing.trace,sheets)),z-.16,z)
            add(s.id+f'-landing-{i+1}',s.name+' · podesta',v,f,dict(shape='drawing-landing-estimate'))
        holes.setdefault(('roof:'+high.id) if s.external else high.id,[]).append(Polygon(points(s.upper_opening,sheets)))
        connections.append(dict(id=s.id,part_id=s.id+'-flight-1',lower_story=low.story,upper_story=high.story,status='estimated',lower_z=start,upper_z=end,external=s.external,destination=s.destination,lower_start_m=s.lower_start_m,
            shape_note=s.reference.observation,placement_note=s.dimension_note,individual_steps_measured=False,thermal_status='operational_estimate' if s.thermal_connection else 'unverified',
            thermal_connection=s.thermal_connection.model_dump(mode='json') if s.thermal_connection else None,
            opening_polygon=points(s.upper_opening,sheets),upper_block_id=high.id,source_reference=s.reference.model_dump(),level_reference=s.level_reference.model_dump()))
    return parts,{k:unary_union(v) for k,v in holes.items()},connections


def audit(recipe):
    from .document_building import points,exposed_block_tops
    issues=[];stories=sorted({b.story for b in recipe.blocks});sheets={s.id:s for s in recipe.sheets}
    tops=exposed_block_tops(recipe,{b.id:Polygon(points(b.trace,sheets)) for b in recipe.blocks})
    from .drawing_comparison import contacts
    shared_contacts=contacts(recipe,{b.id:Polygon(points(b.trace,sheets)) for b in recipe.blocks})
    for contact in shared_contacts:
        if contact['uncovered_length_m']>.01:
            issues.append(dict(code='unreviewed_shared_boundary',block_ids=contact['block_ids'],
                length_m=contact['uncovered_length_m'],note=f'Společná hranice bloků má {contact["uncovered_length_m"]:.2f} m bez fyzické stěny. Porovnejte s půdorysem: geometrický obrys zóny není stavební konstrukce. Otevřený prostor se nesmí automaticky zazdít.'))
    roof_coverage=[]
    for b in recipe.blocks:
        area=tops[b.id].area
        missing=area if b.roof_kind=='none' else 0.
        roof_coverage.append(dict(block_id=b.id,story=b.story,roof_kind=b.roof_kind,
            exposed_top_area_m2=round(area,6),uncovered_area_m2=round(missing,6)))
        if missing>1e-7:
            issues.append(dict(code='uncovered_block_top',block_id=b.id,story=b.story,area_m2=round(missing,6),
                note=f'{b.name}: {missing:.2f} m² horního povrchu nemá střechu ani navazující horní blok. Ověřte kryt podle zdrojů; uzavřená síť jednotlivého dílu neznamená uzavřenou obálku.'))
    for story in stories:
        if not any(r.story==story for r in recipe.floor_reviews):issues.append(dict(code='floor_not_reviewed',story=story,note='Chybí samostatný přezkum půdorysu podlaží.'))
        if story!=stories[0] and any(b.story==story and b.vertical_access=='ordinary' for b in recipe.blocks) and not any(next(b.story for b in recipe.blocks if b.id==s.upper_block_id)==story for s in recipe.stairs):issues.append(dict(code='missing_stair',story=story,note='Svislé propojení musí být doloženo nebo výslovně označeno jako chybějící.'))
    if not any(o.kind=='door' for b in recipe.blocks for o in b.openings):issues.append(dict(code='missing_entrance',note='Žádné vnější dveře. To není důkaz, že budova vstup nemá.'))
    for r in recipe.floor_reviews:
        if r.coverage=='partial' and not r.missing:issues.append(dict(code='partial_floor_review',story=r.story,note=r.note))
        for note in r.missing:issues.append(dict(code='source_gap',story=r.story,note=note))
    return dict(version='drawing-completeness-2',issues=issues,complete=not issues,
        roof_coverage=roof_coverage,uncovered_top_area_m2=round(sum(r['uncovered_area_m2'] for r in roof_coverage),6),
        shared_contacts=shared_contacts,
        stairs=len(recipe.stairs),exterior_doors=sum(o.kind=='door' for b in recipe.blocks for o in b.openings),
        opening_inventory=dict(recipe.opening_inventory),
        reviewed_stories=[r.story for r in recipe.floor_reviews],note='Agent-reviewed source coverage; mathematical enclosure is a separate check, never proof of full source interpretation.')


def attach_display(doc):
    if (doc.reconstruction or {}).get('method')!='document-building' or not doc.zoning:return
    from .document_building import Recipe,points,prepare
    recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets,polys=prepare(doc,recipe)
    _,holes,connections=compile(recipe,sheets,polys)
    display={}
    absent={b.id for b in recipe.blocks if not b.floor_present}
    for room in doc.thermal_zones or []:
        if room.source_room_id in absent:
            display[room.id]=[]
            continue
        if room.source_room_id not in holes:continue
        region=Polygon(room.polygon,room.holes).difference(holes[room.source_room_id])
        items=[region] if region.geom_type=='Polygon' else list(region.geoms)
        display[room.id]=[dict(polygon=list(p.exterior.coords)[:-1],holes=[list(r.coords)[:-1] for r in p.interiors]) for p in items if p.geom_type=='Polygon' and p.area>1e-7]
    doc.zoning['display_floor_regions']=display
    # A split-level floor can have several elevations with the SAME story.
    # Do not invent a stair requirement between two cells of that floor.
    by_story={}
    for b in recipe.blocks:
        if b.vertical_access=='ordinary':by_story[b.story]=min(by_story.get(b.story,b.elevation),b.elevation)
    levels=sorted(by_story.items(),key=lambda x:x[1])
    missing=[dict(lower_story=a[0],upper_story=b[0],status='missing') for a,b in zip(levels,levels[1:]) if not any(c['lower_story']==a[0] and c['upper_story']==b[0] for c in connections)]
    from .document_circulation import interfaces
    thermal=interfaces(doc)
    maintenance=[dict(block_id=b.id,story=b.story,reference=b.access_reference.model_dump(mode='json'),
        meaning='Source-bound maintenance access; no ordinary stair or open air interface inferred. Exact route/penetrations require separate source review.') for b in recipe.blocks if b.vertical_access=='maintenance_only']
    doc.zoning['vertical_circulation']=dict(connections=connections,missing_connections=missing,maintenance_access=maintenance,thermal_ready=not missing and not thermal['issues'],thermal_audit=thermal)
