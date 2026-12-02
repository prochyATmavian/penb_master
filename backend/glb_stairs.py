"""Source geometry candidates and explicit, unapproved vertical circulation.

Repeated horizontal triangles can suggest treads, never prove a complete stair.
Tall walls are a space hint, not steps. No stair is inferred from storey count.
"""
import math
from collections import defaultdict
from typing import Literal
import numpy as np
from pydantic import Field
from shapely.geometry import Polygon,LineString,MultiPoint,Point
from shapely.ops import unary_union
from .models import Model
from . import scan_assembly as sa,glb_structure,building_completion as mesh


class Stair(Model):
    id:str=Field(pattern=r'^[a-zA-Z0-9_-]+$',max_length=60)
    name:str=Field(min_length=2,max_length=100)
    asset_id:str
    candidate_id:str
    method:Literal['source-mesh','straight-estimate']
    lower_story:int
    upper_story:int
    start:tuple[float,float]|None=None
    end:tuple[float,float]|None=None
    width_m:float|None=Field(default=None,ge=.4,le=5)
    risers:int|None=Field(default=None,ge=3,le=80)
    shape_basis:Literal['user','document','scan']
    shape_note:str=Field(min_length=10,max_length=1500)
    placement_note:str=Field(min_length=10,max_length=1500)
    create_upper_opening:bool=False
    opening_note:str=Field(default='',max_length=1500)


def tread_pattern(part):
    v=part['vertices'];t=v[part['faces']];n=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);area=np.linalg.norm(n,axis=1)/2
    horizontal=(n[:,2]>area*2*.985)&(area>.004)
    clusters=defaultdict(list)
    for tri in t[horizontal]:clusters[round(float(tri[:,2].mean())/.015)].append(tri)
    surfaces=[]
    for tris in clusters.values():
        poly=unary_union([Polygon(q[:,:2]) for q in tris]);z=float(np.median([q[:,2].mean() for q in tris]))
        if poly.area>=.05:surfaces.append((z,poly))
    surfaces.sort(key=lambda p:p[0])
    # Boxes, horizontal shelves and chairs must not become inferred stairs.
    if not 4<=len(surfaces)<=80:return None
    rise=np.diff([z for z,p in surfaces]);centers=np.array([[p.centroid.x,p.centroid.y] for z,p in surfaces]);travel=np.linalg.norm(np.diff(centers,axis=0),axis=1)
    if not ((rise>=.08).all() and (rise<=.3).all() and np.ptp(rise)<.065 and (travel>=.07).all() and (travel<=.8).all()):return None
    return dict(tread_surfaces=len(surfaces),riser_m=float(np.median(rise)),tread_m=float(np.median(travel)),width_m=float(np.median([p.area/max(float(d),.07) for (_,p),d in zip(surfaces, np.r_[travel,travel[-1]])])),polygons=[dict(z=z,polygon=list(p.convex_hull.exterior.coords)[:-1]) for z,p in surfaces],note='Repeated upward horizontal mesh faces with plausible rise and travel; semantic identity and completeness still require review.')


def detect(doc):
    output=[];sources=[]
    saved={s['asset_id']:s for s in (doc.scan_assembly or {}).get('sources',[])}
    for evidence in doc.evidence:
        if evidence.get('generated') or not evidence['filename'].lower().endswith('.glb'):continue
        aid=evidence['id'];_,path=sa.source(doc,aid);_,raw=glb_structure.geometry(path)
        pose=saved.get(aid,{}).get('placement');registered=bool(pose and pose['basis']!='unregistered')
        pose=pose or dict(rotation_deg=0,translation=[0,0,0]);a=math.radians(pose['rotation_deg']);rot=np.array([[math.cos(a),-math.sin(a),0],[math.sin(a),math.cos(a),0],[0,0,1]])
        parts=[{**p,'vertices':p['vertices']@rot.T+pose['translation']} for p in raw]
        sources.append(dict(asset_id=aid,filename=evidence['filename'],registered=registered,mesh_parts=len(parts),readable_stair_meshes=0))
        for index,p in enumerate(parts):
            name=p['name'].lower();semantic=name.startswith(('stair','stairs','step','schod'))
            excluded=name.startswith(('wall','floor','window','door','storage','shelf','chair','swivel','dining','desk','sink','toilet','refrigerator','washer','television','other_wback'))
            if excluded:continue
            pattern=tread_pattern(p)
            if not semantic and pattern is None:continue
            v=p['vertices'];foot=MultiPoint(v[:,:2]).convex_hull
            if foot.geom_type!='Polygon':continue
            candidate=dict(id=f'glb-{aid[:8]}-{index}',asset_id=aid,part_name=p['name'],part_index=index,kind='tread-mesh' if pattern else 'named-stair-box',registered=registered,source_sha256=evidence['sha256'],geometry_sha256=sa.stamp(dict(vertices=v.tolist(),faces=p['faces'].tolist())),polygon=list(foot.exterior.coords)[:-1],z_min=float(v[:,2].min()),z_max=float(v[:,2].max()),pattern=pattern,confidence='geometry-candidate',note='Actual source mesh retained; names alone do not establish individual steps.' )
            output.append(candidate)
            if pattern:sources[-1]['readable_stair_meshes']+=1
        heights=[float(np.ptp(p['vertices'][:,2])) for p in parts if p['name'].lower().startswith('wall') and np.ptp(p['vertices'][:,2])>=1.8]
        if not heights:continue
        typical=min(heights);high=[p for p in parts if p['name'].lower().startswith('wall') and np.ptp(p['vertices'][:,2])>max(typical*1.65,4.5)]
        if len(high)<2:continue
        floor=unary_union([MultiPoint(p['vertices'][:,:2]).convex_hull for p in parts if p['name'].lower().startswith('floor')]);hint=MultiPoint(np.concatenate([p['vertices'][:,:2] for p in high])).convex_hull.intersection(floor)
        if hint.geom_type!='Polygon' or hint.area<1:continue
        output.append(dict(id='well-'+aid[:8],asset_id=aid,kind='high-wall-space',registered=registered,source_sha256=evidence['sha256'],wall_names=[p['name'] for p in high],polygon=list(hint.exterior.coords)[:-1],z_min=min(float(p['vertices'][:,2].min()) for p in high),z_max=max(float(p['vertices'][:,2].max()) for p in high),pattern=None,confidence='space-hypothesis',note='Tall walls surrounding a floor region; possible stairwell, atrium or scanning error. Not measured steps, direction or a floor opening.'))
    return dict(candidates=output,sources=sources)


def levels(rooms):
    grouped=defaultdict(list)
    for r in rooms:grouped[r.story].append(r)
    return [dict(story=story,elevation_m=min(r.elevation for r in rs),max_elevation_m=max(r.elevation for r in rs),zone_ids=[r.id for r in rs]) for story,rs in sorted(grouped.items(),key=lambda p:min(r.elevation for r in p[1]))]


def compile(doc,stairs,rooms):
    audit=detect(doc) if stairs else dict(candidates=[],sources=[]);candidates={c['id']:c for c in audit['candidates']};ls=levels(rooms);by_story={l['story']:l for l in ls};parts=[];connections=[];openings=[]
    if len({s.id for s in stairs})!=len(stairs):raise ValueError('Duplicitní ID schodiště.')
    for s in stairs:
        c=candidates.get(s.candidate_id)
        if not c or c['asset_id']!=s.asset_id or not c['registered']:raise ValueError('Schodiště vyžaduje aktuálního registrovaného kandidáta ze zvoleného scanu.')
        if s.lower_story not in by_story or s.upper_story not in by_story:raise ValueError('Neznámé podlaží schodiště.')
        low,high=by_story[s.lower_story],by_story[s.upper_story];z0,z1=low['elevation_m'],high['elevation_m'];rise=z1-z0
        if rise<.5 or ls.index(high)!=ls.index(low)+1:raise ValueError('Schodiště musí spojovat dvě sousední výškové úrovně.')
        if high['max_elevation_m']-z1>.05 or low['max_elevation_m']-z0>.05:raise ValueError('Podlaží má více podlahových výšek; konce schodiště nelze jednoznačně určit.')
        if s.method=='source-mesh':
            if c['kind']!='tread-mesh':raise ValueError('Zdroj neobsahuje rozpoznané stupně; obalový kvádr není schodišťový mesh.')
            _,path=sa.source(doc,s.asset_id);_,original=glb_structure.geometry(path);p=original[c['part_index']];pose=sa._poses(doc)[s.asset_id];a=math.radians(pose['rotation_deg']);rot=np.array([[math.cos(a),-math.sin(a),0],[math.sin(a),math.cos(a),0],[0,0,1]])
            v=(p['vertices']@rot.T+pose['translation']).tolist();f=p['faces'].tolist();foot=Polygon(c['polygon']);pattern=c['pattern'];details=dict(steps=pattern['tread_surfaces'],treads=pattern['tread_surfaces'],riser_m=pattern['riser_m'],tread_m=pattern['tread_m'],width_m=pattern['width_m'],shape='source-mesh',individual_steps_measured=True)
            endpoint_residual_m=max(abs(c['z_min']-z0),abs(c['z_max']-z1));status='mesh-partial' if endpoint_residual_m>.3 else 'mesh-unverified'
        else:
            if s.shape_basis=='scan' or s.start is None or s.end is None or s.width_m is None or s.risers is None:raise ValueError('Přímý odhad vyžaduje doložený tvar, explicitní nástup/výstup, šířku a počet výšek; nejsou měřené ze scanu.')
            start,end=np.array(s.start),np.array(s.end);run=float(np.linalg.norm(end-start))
            if run<1:raise ValueError('Rameno je příliš krátké.')
            axis=(end-start)/run;normal=np.array([-axis[1],axis[0]]);foot=Polygon([start-normal*s.width_m/2,end-normal*s.width_m/2,end+normal*s.width_m/2,start+normal*s.width_m/2])
            if not Polygon(c['polygon']).buffer(.08).covers(foot):raise ValueError('Odhad ramene přesahuje doložený kandidátní prostor.')
            # Closed stepped section; final top patch meets the upper landing.
            # All riser/tread dimensions remain explicit display assumptions.
            n=s.risers;step=rise/n;tread=run/n;profile=[(0,z0),(run,z0),(run,z1)]
            for k in range(n-1,-1,-1):profile.extend([(k*tread,z0+(k+1)*step),(k*tread,z0+k*step)])
            mapper=lambda x,z,d:[*(start+axis*x+normal*d),z]
            v,f=mesh.mesh_from_polygon(Polygon(profile),-s.width_m/2,s.width_m/2,mapper);endpoint_residual_m=0.;status='estimated'
            details=dict(steps=n,treads=n,riser_m=step,tread_m=tread,width_m=s.width_m,run_m=run,shape='straight',individual_steps_measured=False,solid_basis='Full stepped display solid; underside and actual structural thickness are unknown, not a measured concrete volume.')
        supporting=[r for r in rooms if r.story in [s.lower_story,s.upper_story] and Polygon(r.polygon,r.holes).intersection(foot).area>.01]
        for level in [low,high]:
            coverage=unary_union([Polygon(r.polygon,r.holes) for r in supporting if r.story==level['story']])
            if foot.intersection(coverage).area<foot.area*.8:raise ValueError('Půdorys schodiště nemá alespoň 80 % pokrytí na obou připojených podlažích.')
        pid='scan-stair-'+s.id;details.update(candidate_id=c['id'],source_geometry_sha256=c.get('geometry_sha256'),lower_story=s.lower_story,upper_story=s.upper_story,lower_z=z0,upper_z=z1,shape_basis=s.shape_basis,shape_note=s.shape_note,placement_note=s.placement_note,thermal_connection='unverified; display geometry does not establish air mixing or an actual ceiling opening')
        closure=mesh.closure(np.asarray(v),f)
        if s.method=='straight-estimate' and (closure['boundary_edges'] or closure['nonmanifold_edges']):raise ValueError('Neuzavřený návrh schodiště.')
        parts.append(dict(id=pid,name=s.name,kind='stair',vertices=v,faces=f,source_ids=[s.asset_id],provenance='source-mesh-unverified' if s.method=='source-mesh' else 'assumed-user-shape',room_ids=[r.id for r in supporting],color='#d3a25b',details=details,closure=closure))
        connection=dict(id=s.id,part_id=pid,lower_story=s.lower_story,upper_story=s.upper_story,status=status,candidate_id=c['id'],rise_m=rise,endpoint_residual_m=endpoint_residual_m,shape_basis=s.shape_basis,shape_note=s.shape_note,placement_note=s.placement_note,thermal_status='unverified',individual_steps_measured=details['individual_steps_measured']);connections.append(connection)
        if s.create_upper_opening:
            if len(s.opening_note)<10:raise ValueError('Odhad otvoru do horní podlahy potřebuje konkrétní podklad a nejistotu.')
            openings.append(dict(id=s.id+'-opening',polygon=list(foot.exterior.coords)[:-1],lower_story=s.lower_story,upper_story=s.upper_story,z=z1,basis='assumed stair footprint, not a measured slab opening',note=s.opening_note,status='unverified'))
    missing=[dict(lower_story=a['story'],upper_story=b['story'],status='missing',rise_m=b['elevation_m']-a['elevation_m'],note='Chybí doložené svislé propojení podlaží; může být schodiště, rampa, vnější přístup nebo jiné řešení. Počet pater neurčuje tvar.') for a,b in zip(ls,ls[1:]) if not any(c['lower_story']==a['story'] and c['upper_story']==b['story'] for c in connections)]
    return parts,dict(levels=ls,connections=connections,missing_connections=missing,stair_openings=openings,thermal_ready=not missing and not connections,method='Source mesh candidates or explicit straight-flight estimate; no automatic approval or thermal air connection.')


def floor_region(room,report):
    holes=[Polygon(o['polygon']) for o in report['stair_openings'] if o['upper_story']==room.story]
    return Polygon(room.polygon,room.holes).difference(unary_union(holes)) if holes else Polygon(room.polygon,room.holes)
