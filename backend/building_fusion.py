"""One exterior envelope, shared openings, source-derived interior and context.

Uses an existing reviewed metric document recipe. Photos supply declared
observations, never automatic metric reconstruction. Projection is explicit.
"""
import copy,math
import numpy as np
from pydantic import Field
from shapely.geometry import Polygon,LineString,Point,MultiPoint,box
from shapely.ops import unary_union
from .models import Model,Document
from . import document_building as drawings,building_completion as mesh,scan_assembly as sa


class PhotoReview(Model):
    asset_id:str
    observation:str=Field(min_length=10,max_length=2000)
    uncertainty:str=Field(min_length=10,max_length=2000)


class CurvedBalcony(Model):
    slab_id:str
    handrail_id:str
    post_ids:list[str]=Field(min_length=2,max_length=100)
    side_rail_ids:list[str]=Field(default_factory=list,max_length=20)
    photo_asset_id:str
    segments:int=Field(default=32,ge=16,le=96)
    shape_note:str=Field(min_length=10,max_length=2000)
    uncertainty:str=Field(min_length=10,max_length=2000)


class Envelope(Model):
    photo_reviews:list[PhotoReview]=Field(min_length=1,max_length=20)
    max_projection_m:float=Field(default=.8,ge=.05,le=1.5)
    collinear_tolerance_m:float=Field(default=.005,ge=0,le=.02)
    internal_opening_ids:list[str]=Field(default_factory=list,max_length=100)
    glazed_door_ids:list[str]=Field(default_factory=list,max_length=30)
    sectional_door_ids:list[str]=Field(default_factory=list,max_length=30)
    retain_detail_ids:list[str]=Field(default_factory=list,max_length=100)
    curved_balconies:list[CurvedBalcony]=Field(default_factory=list,max_length=10)
    frame_width_m:float=Field(default=.055,ge=.02,le=.12)
    frame_color:str=Field(default='#eceee9',pattern=r'^#[0-9a-fA-F]{6}$')
    note:str=Field(min_length=10,max_length=3000)


class Request(Model):
    revision:int
    envelope:Envelope
    preview_sha256:str|None=None


def schema(doc):
    reference=(doc.zoning or {}).get('source_building') or doc.building or {}
    return dict(project_id=doc.id,revision=doc.revision,schema=Request.model_json_schema(),available=bool((doc.reconstruction or {}).get('document_recipe') and doc.scan_assembly),photo_sources=[{k:e[k] for k in ['id','filename','sha256']} for e in doc.evidence if e['kind']=='photo'],source_details=[{k:p[k] for k in ['id','kind','source_ids']} for p in reference.get('parts',[]) if p['kind'] in ['frame','panel','slab']],canonical_openings=[{k:o[k] for k in ['id','kind','asset_id','part_name','photo_links']} for o in (doc.zoning or {}).get('canonical_openings',[])],saved=(doc.zoning or {}).get('parameters',{}).get('envelope'),method='Recompile the existing metric exterior recipe with scan dimensions; one physical pane per canonical opening. Original scans and thermal zones are preserved. Surface offsets, unseen facade completeness and thermal boundaries remain estimates.')


def curved_details(recipe,source_parts,config):
    """Inscribed semi-ellipse from an existing visual slab's SAME metric box.

    Shape comes from an explicitly inspected photo; no new metric calibration.
    Interior/thermal construction cannot be selected by this visual operation.
    """
    originals={p.id:p for p in recipe.visual_details};replacements={};omitted=set();audit=[];used=set()
    for repair in config.curved_balconies:
        ids=[repair.slab_id,repair.handrail_id,*repair.post_ids,*repair.side_rail_ids]
        if len(set(ids))!=len(ids) or used.intersection(ids):raise ValueError('Detail nesmí být v obloukovém balkonu použit dvakrát.')
        used.update(ids)
        if any(i not in originals or i not in source_parts or i not in config.retain_detail_ids for i in ids):raise ValueError('Obloukový balkon musí používat zachované původní vizuální detaily.')
        if any(not source_parts[i].get('details',{}).get('visual_only') for i in ids):raise ValueError('Obloukem nelze měnit skutečnou tepelnou/stavební konstrukci.')
        if repair.photo_asset_id not in {p.asset_id for p in config.photo_reviews}:raise ValueError('Tvar balkonu potřebuje prohlédnutou fotografii v photo_reviews.')
        slab=originals[repair.slab_id];rail=originals[repair.handrail_id]
        if slab.kind!='slab' or any(originals[i].kind!='frame' for i in ids[1:]):raise ValueError('Neplatné druhy desky nebo zábradlí.')
        if abs(slab.rotation_deg[0])+abs(slab.rotation_deg[1])>1e-6:raise ValueError('Obloukový balkon zatím vyžaduje vodorovnou původní desku.')
        theta=math.radians(slab.rotation_deg[2]);axes=[np.array([math.cos(theta),math.sin(theta)]),np.array([-math.sin(theta),math.cos(theta)])]
        depth_axis=int(slab.size[1]<slab.size[0]);normal=axes[depth_axis];delta=np.array(rail.center[:2])-slab.center[:2]
        if abs(float(delta@normal))<.01:raise ValueError('Z původního madla nelze určit vnější stranu balkonu.')
        normal=normal*np.sign(delta@normal);tangent=np.array([-normal[1],normal[0]])
        depth=slab.size[depth_axis];width=slab.size[1-depth_axis];base=np.array(slab.center[:2])-normal*depth/2
        arc=[(base+normal*depth*math.cos(t)+tangent*width/2*math.sin(t)).tolist() for t in np.linspace(-math.pi/2,math.pi/2,repair.segments+1)]
        profile=Polygon(arc)
        def replace(pid,poly,lo,hi,name):
            q=copy.deepcopy(source_parts[pid]);v,f=mesh.mesh_from_polygon(poly,lo,hi);q.update(vertices=v,faces=f,name=name,closure=mesh.closure(np.array(v),f),provenance='photo-curve-assumption')
            if q['closure']['boundary_edges'] or q['closure']['nonmanifold_edges']:raise ValueError('Neuzavřený obloukový detail.')
            q['source_ids']=list(dict.fromkeys([*q['source_ids'],repair.photo_asset_id]));q['details'].update(curve=dict(shape='inscribed-semi-ellipse',source_slab_id=slab.id,width_m=width,depth_m=depth,segments=repair.segments,metric_basis='unchanged existing estimated source cuboid'),reference=dict(asset_id=repair.photo_asset_id,page=1,basis='inferred',observation=repair.shape_note,uncertainty=repair.uncertainty))
            replacements[pid]=q
        replace(slab.id,profile,slab.center[2]-slab.size[2]/2,slab.center[2]+slab.size[2]/2,'Balkonová deska · obloukový pracovní tvar')
        rail_width=min(rail.size[:2]);replace(rail.id,LineString(arc).buffer(rail_width/2,cap_style=2,join_style=2),rail.center[2]-rail.size[2]/2,rail.center[2]+rail.size[2]/2,'Madlo · obloukový pracovní tvar')
        for pid,t in zip(repair.post_ids,np.linspace(-math.pi/2,math.pi/2,len(repair.post_ids))):
            old=originals[pid];position=base+normal*depth*math.cos(t)+tangent*width/2*math.sin(t);sx,sy,sz=old.size
            replace(pid,box(position[0]-sx/2,position[1]-sy/2,position[0]+sx/2,position[1]+sy/2),old.center[2]-sz/2,old.center[2]+sz/2,'Tyč zábradlí · pracovní oblouková poloha')
        omitted.update(repair.side_rail_ids)
        audit.append(dict(**repair.model_dump(mode='json'),width_m=width,depth_m=depth,metric_dimensions_changed=False,post_count_measured=False,thermal_geometry_changed=False,removed_straight_returns=repair.side_rail_ids))
    return replacements,omitted,audit


def compile(doc,building,report,config):
    recipe_data=(doc.reconstruction or {}).get('document_recipe')
    if not recipe_data:raise ValueError('Sjednocení vyžaduje existující metricky ukotvený recept obálky; fotografie sama neurčuje rozměry.')
    evidence={e['id']:e for e in doc.evidence};reviews=[]
    for p in config.photo_reviews:
        if p.asset_id not in evidence or evidence[p.asset_id]['kind']!='photo':raise ValueError('Fotografické posouzení musí odkazovat na původní fotografii této budovy.')
        reviews.append(dict(**p.model_dump(mode='json'),sha256=evidence[p.asset_id]['sha256']))
    original=report['source_building'];source_parts={p['id']:p for p in original['parts']}
    if any(i not in source_parts or source_parts[i]['kind'] not in ['slab','panel','frame'] for i in config.retain_detail_ids):raise ValueError('Neplatný detail z původního fotografického návrhu.')
    recipe=drawings.Recipe.model_validate(recipe_data['parameters'])
    original_sheets,original_polys=drawings.prepare(doc,recipe);simplifications=[]
    for b in recipe.blocks:
        pts=drawings.points(b.trace,original_sheets)
        while len(pts)>3:
            i=next((i for i,p in enumerate(pts) if LineString([pts[i-1],pts[(i+1)%len(pts)]]).distance(Point(p))<=config.collinear_tolerance_m),None)
            if i is None:break
            simplifications.append(dict(block_id=b.id,point=list(pts[i]),max_error_m=config.collinear_tolerance_m,reason='Nearly collinear facade vertex would split one physical opening; derived shell only, original footprint and scans retained.'))
            del pts[i];del b.trace.points[i]
    for b in recipe.blocks:b.openings=[]
    recipe.partitions=[];recipe.visual_details=[]
    # Local compiler drafts only. Never save this temporary exterior-only doc.
    proxy=drawings.save(doc,recipe);unpierced=drawings.build(proxy);sheets,polys=drawings.prepare(proxy,recipe)
    hosts=[]
    for b in recipe.blocks:
        ring=list(polys[b.id].exterior.coords)[:-1]
        for i,(a,c) in enumerate(zip(ring,ring[1:]+ring[:1])):
            pid=f'{b.id}-wall-{i}';part=next((p for p in unpierced['parts'] if p['id']==pid),None)
            if not part:continue
            a=np.array(a);axis=np.array(c)-a;length=float(np.linalg.norm(axis));axis/=length;normal=np.array([-axis[1],axis[0]]);v=np.array(part['vertices']);profile=MultiPoint(np.column_stack([(v[:,:2]-a)@axis,v[:,2]])).convex_hull
            hosts.append(dict(id=pid,block=b,wall=i,a=a,b=np.array(c),axis=axis,normal=normal,length=length,profile=profile,line=LineString([a,c]),source_part=part))
    registry=copy.deepcopy(report['canonical_openings']);known={o['id'] for o in registry}
    if set(config.internal_opening_ids)-known:raise ValueError('Neznámé ID vnitřní výplně.')
    if set(config.glazed_door_ids)&set(config.sectional_door_ids):raise ValueError('Dveře nemohou být současně prosklené a sekční.')
    if any(i not in known or next(o for o in registry if o['id']==i)['kind']!='door' for i in config.glazed_door_ids+config.sectional_door_ids):raise ValueError('Vzhled dveří musí odkazovat na skutečné dveře.')
    assignments=[];internal=[];unresolved=[]
    from .document_building import Reference,Aperture
    for o in registry:
        if o['id'] in config.internal_opening_ids:
            o['envelope_role']='internal-hypothesis';internal.append(o['id']);continue
        center=np.array(o['source_geometry']['center'][:2]);axis=np.array(o['source_geometry']['axis_xy']);choices=[]
        for h in hosts:
            alignment=abs(float(h['axis']@axis))
            if alignment<.86:continue
            distance=abs(float((center-h['a'])@h['normal']));offset=float((center-h['a'])@h['axis'])-o['width']/2
            if distance>config.max_projection_m or offset<-.002 or offset+o['width']>h['length']+.002:continue
            cut=box(max(0,offset),o['z'],min(h['length'],offset+o['width']),o['z']+o['height'])
            if cut.difference(h['profile']).area>.001:continue
            choices.append((distance,1-alignment,h['id'],h,offset))
        if not choices:
            if o.get('photo_links') or o['asset_id'] is None:raise ValueError('Fotograficky přiřazený otvor nemá odpovídající vnější stěnu: '+o['id'])
            o['envelope_role']='unresolved-interior-or-exterior';unresolved.append(o['id']);continue
        distance,_,_,host,offset=min(choices,key=lambda c:c[:3]);block=host['block'];source_id=o['source_ids'][0]
        ref=Reference(asset_id=source_id,page=1,basis='inferred',observation='Rozměry výplně z původního registrovaného scanu / výslovného fotografického odhadu. '+config.note,uncertainty=f'Poloha promítnuta o {distance:.3f} m na uloženou vnější fasádu; rovina vnitřního scanu není vnější líc. Tepelná návaznost není schválená.')
        block.openings.append(Aperture(id=o['id'],kind=o['kind'],wall=host['wall'],offset=max(0,offset),width=o['width'],height=o['height'],sill=max(0,o['z']-block.elevation),reference=ref,color='#86aeb4' if o['kind']=='window' else '#eceee9'))
        projected=host['a']+host['axis']*(offset+o['width']/2)
        o.update(envelope_role='exterior',host_wall_id=host['id'],shell_projection_m=distance,scan_center_xy=center.tolist(),shell_center_xy=projected.tolist())
        assignments.append(dict(id=o['id'],host_wall_id=host['id'],projection_m=distance,normal=[*map(float,-host['normal']),0],offset=max(0,offset),host=host))
    proxy=drawings.save(doc,recipe);outer=drawings.build(proxy);mapped={a['id']:a for a in assignments};parts=[]
    lowest=min(r.elevation for r in doc.thermal_zones)
    for p in outer['parts']:
        if p['kind']=='slab' and max(v[2] for v in p['vertices'])>lowest+.01:continue
        q=copy.deepcopy(p);q['room_ids']=[];q['details']['fusion_role']='exterior';q['details']['exterior_source_part_id']=p['id']
        if p['id'] in mapped:
            a=mapped[p['id']];o=next(o for o in registry if o['id']==p['id']);q['source_ids']=list(dict.fromkeys([*o['source_ids'],*p['source_ids']]))
            q['details'].update(canonical_opening_id=o['id'],part_id=a['host_wall_id'],interior_glazing=False,exterior_normal=a['normal'],photo_links=o['photo_links'],shell_projection_m=a['projection_m'])
            if o['id'] in config.glazed_door_ids:q['color']='#86aeb4';q['details']['glazed_door']=True;q['details']['glazing_basis']='Photographed glazed door; full-leaf preview is an approximation, not measured glazed area.'
            o['physical_part_ids']=[q['id']]
        parts.append(q)
    # Keep true interior construction once; near-envelope scan wall strips are
    # diagnostic inner-face observations, not another physical external shell.
    cutaway=[copy.deepcopy(p) for p in building['parts'] if p['room_ids']]
    exterior_ids=set(mapped);removed=[]
    for p in building['parts']:
        if not p['room_ids'] or p['kind']=='roof':continue
        if p['kind']=='slab' and max(v[2] for v in p['vertices'])<=lowest+.01:continue
        oid=p['details'].get('canonical_opening_id')
        if oid in exterior_ids:continue
        if p['kind']=='facade':
            a,b=p['details']['a'],p['details']['b'];line=LineString([a,b]);axis=(np.array(b)-a)/line.length
            near=any(abs(float(axis@h['axis']))>.96 and h['line'].distance(line.interpolate(.5,normalized=True))<=config.max_projection_m for h in hosts)
            if near:removed.append(p['id']);continue
        q=copy.deepcopy(p);q['details']['fusion_role']='interior'
        if q['kind']=='facade':q['kind']='partition';q['details']['boundary_basis']='source room boundary; internal topology remains unverified'
        parts.append(q)
    # Retain only explicitly inspected balcony/ornament details. Old opening
    # frames and old glass are never layered over newly positioned apertures.
    replacements,omitted,detail_repairs=curved_details(drawings.Recipe.model_validate(recipe_data['parameters']),source_parts,config)
    for pid in config.retain_detail_ids:
        if pid in omitted:continue
        q=copy.deepcopy(replacements.get(pid,source_parts[pid]));q['room_ids']=[];q['details']['fusion_role']='exterior-detail';parts.append(q)
    for a in assignments:
        o=next(o for o in registry if o['id']==a['id']);h=a['host'];x=a['offset'];z=o['z'];w=o['width'];height=o['height'];f=config.frame_width_m;mapper=lambda u,v,d,h=h:[*(h['a']+h['axis']*u+h['normal']*d),v]
        frame=box(x-f,z-f,x+w+f,z+height+f).difference(box(x,z,x+w,z+height));v,faces=mesh.mesh_from_polygon(frame,-.025,.025,mapper)
        parts.append(dict(id=o['id']+'-frame',name='Rám · '+o['part_name'],kind='frame',vertices=v,faces=faces,source_ids=list(dict.fromkeys([*o['source_ids'],*[p.asset_id for p in config.photo_reviews]])),provenance='photo-inspired-assumption',room_ids=[],color=config.frame_color,closure=mesh.closure(np.array(v),faces),details=dict(fusion_role='exterior-detail',canonical_opening_id=o['id'],frame_width_m=f,assumption='Generic visual frame from inspected appearance; section and thickness are unmeasured.')))
        decorations=[]
        if o['id'] in config.glazed_door_ids:decorations=[box(x+w/2-f/3,z,x+w/2+f/3,z+height)]
        if o['id'] in config.sectional_door_ids:decorations=[box(x,z+height*k/8-.006,x+w,z+height*k/8+.006) for k in range(1,8)]
        for j,strip in enumerate(decorations):
            v,faces=mesh.mesh_from_polygon(strip,-.033,-.025,mapper)
            parts.append(dict(id=o['id']+f'-detail-{j}',name='Členění výplně · fotografický odhad',kind='frame',vertices=v,faces=faces,source_ids=o['source_ids'],provenance='photo-inspired-assumption',room_ids=[],color=config.frame_color if o['id'] in config.glazed_door_ids else '#c6c9c4',closure=mesh.closure(np.array(v),faces),details=dict(fusion_role='exterior-detail',canonical_opening_id=o['id'],assumption='Illustrative pane/section division from photographs; exact profiles and section count unmeasured.')))
        pane=next(p for p in parts if p['id']==o['id']);area=pane['closure']['volume_m3']/.036
        if abs(area-o['width']*o['height'])>.003:raise ValueError('Plocha výplně po sjednocení neodpovídá zdroji: '+o['id'])
    audit=dict(version='photo-envelope-1',photo_reviews=reviews,parameters=config.model_dump(mode='json'),boundary_simplifications=simplifications,assignments=[{k:v for k,v in a.items() if k!='host'} for a in assignments],internal_hypotheses=internal,unresolved_openings=unresolved,replaced_scan_wall_ids=removed,interior_view_parts=cutaway,retained_detail_ids=config.retain_detail_ids,scope='One physical exterior shell from the reviewed metric recipe, scan dimensions and shared IDs; registered interior diagnostics and unchanged thermal zones. Hidden faces, wall assemblies, inner/outer offsets and thermal junctions remain unverified.',thermal_ready=False)
    report['canonical_openings']=registry;report['envelope_fusion']=audit
    audit['detail_repairs']=detail_repairs
    building.update(parts=parts,apertures=registry,scene_sha256=sa.stamp(parts),fusion=dict(version=audit['version'],exterior_openings=len(assignments),photo_sources=len(reviews)),warnings=[*building['warnings'],audit['scope']])
    return building


def preview(doc,request):
    from . import scan_thermal,zone_editing
    from .models import Room
    from .geometry import validate
    if (doc.zoning or {}).get('kind')!=scan_thermal.VERSION:raise ValueError('Nejdříve vytvořte společné zóny a výplně z uložené sestavy GLB.')
    parameters={**doc.zoning['parameters'],'envelope':request.envelope.model_dump(mode='json')};result=scan_thermal.preview(doc,scan_thermal.Request(revision=request.revision,**parameters));draft=Document.model_validate(result['preview_document'])
    if doc.zoning.get('merge_groups')!=draft.zoning.get('merge_groups'):
        draft=zone_editing.compose(draft,[Room.model_validate(r) for r in draft.zoning.get('base_zones',result['zones'])],doc.zoning.get('merge_groups',[]))
    result.update(preview_document=draft.model_dump(mode='json'),zones=[r.model_dump(mode='json') for r in draft.thermal_zones],report=draft.zoning,validation=validate(draft));result['preview_sha256']=sa.stamp(dict(compiled=result['preview_sha256'],zones=result['zones'],groups=draft.zoning.get('merge_groups',[])))
    return result


def overview(doc):
    from .geometry import validate
    from .environment import state as environment
    from .public_sources import state as coverage
    from .scan_thermal import current
    fusion=(doc.zoning or {}).get('envelope_fusion');env=environment(doc);facades=coverage(doc)
    scene={}
    if doc.site_context:
        from .site_context import scene_data
        scene=scene_data(doc)
    return dict(project_id=doc.id,revision=doc.revision,current=bool(fusion and current(doc)),interior=dict(scans=len((doc.scan_assembly or {}).get('sources',[])),zones=len(doc.thermal_zones or []),stairs=(doc.zoning or {}).get('vertical_circulation',{}),source_ids=[s['asset_id'] for s in (doc.scan_assembly or {}).get('sources',[])]),exterior=dict(physical_envelope=bool(fusion),parts=len((doc.building or {}).get('parts',[])),roofs=sum(p['kind']=='roof' for p in (doc.building or {}).get('parts',[])),photo_reviews=(fusion or {}).get('photo_reviews',[]),opening_assignments=(fusion or {}).get('assignments',[]),unresolved_openings=(fusion or {}).get('unresolved_openings',[]),scope=(fusion or {}).get('scope')),context=dict(bundle_id=(doc.site_context or {}).get('bundle_id'),registration=(doc.site_context or {}).get('registration'),neighbors=scene.get('neighbors'),canopy_patches=scene.get('canopy_patches'),environment=env,facade_coverage=facades),validation=validate(doc),limitations=['Fotografie vzhledu a vnějšího obrysu nedokládají skladby, tepelné vlastnosti ani skryté otvory.','Rozdíl roviny vnitřního scanu a vnější fasády je evidovaný odhad; nevytváří nové měření.','Vnitřní půdorys se kontroluje v řezu; pohled okolí používá kompletní obálku ve všech podlažích.'])
