"""Reproducible reviewed plan corrections, without changing original scans."""
import copy
import numpy as np
from shapely.geometry import Polygon,Point,LineString
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from . import thermal_zoning as zoning,roof_geometry as roof,building_completion as b
from .models import Document,Room,Opening


def current(doc):
    p=doc.plan_repair
    return bool(p and p.get('solver_geometry_version')==2 and p['source_signature']==zoning.source_signature(doc) and p.get('zone_signature')==zoning.stamp([r.model_dump(mode='json') for r in doc.thermal_zones or []]) and p.get('recipe_signature')==b.stamp((doc.reconstruction or {}).get('completion_recipe')))


def rebuild_zones(doc,p):
    result=zoning.preview(doc,**p['zoning']);draft=Document.model_validate(result['preview_document']);levels=sorted(doc.rooms,key=lambda r:r.elevation)
    heights=p.get('clear_heights_m',{});planes={}
    for lower,upper in zip(levels,levels[1:]):
        ceiling=lower.elevation+heights.get(lower.id,lower.height);gap=upper.elevation-ceiling
        if not .02<=gap<=1:raise ValueError('Výškový rozdíl nevypadá jako stropní/podlahový balík; neprovádí se automatický posun scanů.')
        planes[lower.id]=(ceiling+upper.elevation)/2
    midplanes=[]
    for i,source in enumerate(levels):
        bottom=levels[0].elevation if i==0 else planes[levels[i-1].id]
        top=planes[source.id] if i<len(levels)-1 else source.elevation+source.height
        midplanes.append(dict(source_room_id=source.id,measured_floor_z=source.elevation,clear_height_m=heights.get(source.id,source.height),analytical_floor_z=bottom,analytical_ceiling_z=top))
        for room in draft.thermal_zones:
            if room.source_room_id!=source.id:continue
            air=room.model_copy(deep=True);air.height=heights.get(source.id,source.height)
            room.volume_override_m3=roof.volume(air,draft.thermal_roof)
            dz=room.elevation-bottom;room.elevation=bottom;room.height=top-bottom
            for o in room.openings:o.sill+=dz
            room.notes=[*room.notes,'Analytické tepelné hranice jsou ve středních rovinách stropního/podlahového balíku; skutečné podlahy a původní scan zůstávají zachované. Objem vzduchu používá světlou výšku, nezahrnuje konstrukční balík.']
    # Restore two doors absent from the scan using plan widths, with an assumed height.
    for item in p.get('plan_doors',[]):
        gap=next(g for g in draft.zoning['virtual_boundaries'] if g['id']==item['gap_id']);a,c=np.array(gap['points']);u=(c-a)/np.linalg.norm(c-a);center=(a+c)/2
        source=next(r for r in levels if r.id==gap['source_room_id']);line=LineString([center-u*item['width_m']/2,center+u*item['width_m']/2])
        opening=Opening(id=item['id'],kind='door',wall=0,offset=0,width=item['width_m'],height=item['height_m'],sill=0)
        assigned=zoning.assign_opening(opening,line,source.elevation,[r for r in draft.thermal_zones if r.source_room_id==source.id],.05,True)
        if not assigned:raise ValueError('Dveře z plánu nejsou na společné analytické hranici: '+item['id'])
        draft.zoning['opening_assignments'].extend(dict(**x,source='confirmed-floorplan',source_id=p['plan_source_id'],height_assumed=True) for x in assigned)
    if p.get('photo_openings',True):
        original={o.id for r in doc.rooms for o in r.openings}
        for r in draft.thermal_zones:r.openings=[o for o in r.openings if not any(o.id==oid or o.id.startswith(oid+'_part-') for oid in original)]
        _,edges=b.frame(doc,doc.reconstruction['completion_recipe']['parameters'].get('facade_thickness_m') or .25)
        audit=[]
        for aperture in doc.building['apertures']:
            edge=next(e for e in edges if e['id']==aperture['part_id']);a=np.array(edge['a']);u=np.array(edge['b'])-a;u/=np.linalg.norm(u)
            segments=aperture.get('segments') or [dict(start=0,end=1,fill='glass' if aperture['kind']=='window' else 'door')]
            for j,s in enumerate(segments):
                if s['fill']=='opaque':continue
                width=aperture['width']*(s['end']-s['start']);start=a+u*(aperture['offset']+aperture['width']*s['start']);line=LineString([start,start+u*width])
                o=Opening(id=aperture['id']+f'_thermal-{j}',kind=aperture['kind'],wall=0,offset=0,width=width,height=aperture['height'],sill=0)
                owners=[r for r in draft.thermal_zones if r.source_room_id==aperture['room_id']]
                assigned=zoning.assign_opening(o,line,aperture['z'],owners,.9);adjustment=0.
                if not assigned:
                    candidates=sorted({float((np.array(q)-start)@u)-end for r in owners for q in r.polygon for end in [0,width] if 1e-6<abs(float((np.array(q)-start)@u)-end)<=.03},key=abs)
                    for delta in candidates:
                        shifted=LineString([start+u*delta,start+u*(width+delta)])
                        assigned=zoning.assign_opening(o,shifted,aperture['z'],owners,.9)
                        if assigned:adjustment=delta;break
                if not assigned:raise ValueError('Fotograficky upravenou výplň nelze zachovat v analytických zónách: '+o.id)
                audit.extend(dict(**x,source='reviewed-building-aperture',source_aperture_id=aperture['id'],endpoint_adjustment_m=adjustment,adjustment_rule='Bounded 3cm shift to the nearest analytic corner; width and height preserved.') for x in assigned)
        draft.zoning['photo_opening_assignments']=audit
    numerical=[]
    for room in draft.thermal_zones:
        for opening in room.openings:
            line=zoning.zone_walls(room)[opening.wall];over=opening.offset+opening.width-line.length
            if 0<over<=.001:
                numerical.append(dict(id=opening.id,trim_m=over,reason='Sub-millimetre projection residue at the analytic corner; original scan/photo opening dimensions preserved in source audit.'))
                opening.width-=over
            if opening.kind=='window':
                left=max(0,.005-opening.offset);right=max(0,.005-(line.length-opening.offset-opening.width))
                if left or right:
                    numerical.append(dict(id=opening.id,left_inset_m=left,right_inset_m=right,reason='5mm minimum analytical jamb prevents coincident window/parent-wall corners in EnergyPlus. Visual and raw source aperture dimensions preserved.'))
                    opening.offset+=left;opening.width-=left+right
    draft.zoning['numerical_opening_projections']=numerical
    mode=p.get('attic_mode','unverified')
    if mode=='unconditioned':
        top=levels[-1];profile=draft.thermal_roof;cap=profile['ceiling_z'];d=(profile['ridge_z']-cap)/profile['slope'];axis=np.array(profile['axis']);across=np.array([-axis[1],axis[0]])
        strip=Polygon([axis*(profile['center']+a*d)+across*t for a,t in [(-1,-1000),(1,-1000),(1,1000),(-1,1000)]])
        poly=orient(unary_union([Polygon(r.polygon,r.holes) for r in draft.thermal_zones if r.source_room_id==top.id]).intersection(strip),sign=1)
        attic=Room(id='attic',name='Prostor pod hřebenem · bez vytápění',polygon=list(poly.exterior.coords)[:-1],source_room_id=top.id,story=(top.story or 0)+1,elevation=cap,height=profile['ridge_z']-cap,
                   thermal_role='unconditioned',roof_uncapped=True,air_changes_override=p.get('attic_air_changes',.1),origin='documents',source_ids=[*top.source_ids,p['plan_source_id']],notes=['Samostatný prostor nad rovným SDK stropem, izolace pouze v šikminách. Hřeben je extrapolovaný; intenzita větrání je pracovní předpoklad.'])
        draft.thermal_zones.append(attic);draft.thermal_roof['attic_boundary']='explicit-unconditioned'
    elif mode=='effective-roof':draft.thermal_roof['attic_boundary']='effective-roof'
    else:draft.thermal_roof['attic_boundary']='unverified'
    roof.attach(draft)
    return draft,midplanes


def preview(doc,parameters):
    p=copy.deepcopy(parameters);source=next((e for e in doc.evidence if e['id']==p['plan_source_id'] and e['kind']=='document'),None)
    if not source:raise ValueError('Oprava vyžaduje nahraný půdorys a konkrétní doložené anotace.')
    if p.get('attic_mode','unverified') not in ['unverified','unconditioned','effective-roof']:raise ValueError('Neznámý režim prostoru pod hřebenem.')
    if not p.get('stairs') or not p.get('zoning'):raise ValueError('Chybí doložené anotace stupňů a rozdělení půdorysu.')
    if not roof.current(doc):raise ValueError('Nejprve doložte aktuální profil šikmé střechy.')
    draft=doc.model_copy(deep=True)
    draft.plan_repair=dict(version=2,solver_geometry_version=2,source_signature=zoning.source_signature(doc),plan_sha256=source['sha256'],parameters=p,
                          assumptions=['Střední roviny stropních balíků jsou analytická náhrada neznámé skladby, nikoli posun měřených podlah.','Vytápěný soused je pro test nahrazen adiabatickou stěnou.','Zemina používá konstantní zadanou teplotu; nejde o 3D model zeminy.','Otevřené schodiště používá virtuální AirBoundary s předpokládaným promícháním 0,5 h⁻¹.'])
    recipe=doc.reconstruction['completion_recipe'];bp=copy.deepcopy(recipe['parameters']);bp.update(plan_stairs=p['stairs'],clear_heights_m=p.get('clear_heights_m',{}),facade_thickness_m=p.get('facade_thickness_m',{}))
    draft=b.save_recipe(draft,bp,recipe['decisions'],recipe['reviewed_by']);draft.building=b.build(draft)
    draft,midplanes=rebuild_zones(draft,p)
    draft.plan_repair['midplanes']=midplanes
    draft.plan_repair['stair_openings']=[dict(lower_room_id=s['lower_room_id'],upper_room_id=s['upper_room_id'],polygon=list(unary_union([Polygon(t) for t in s['treads']]).buffer(.04,join_style=2).exterior.coords)[:-1]) for s in p['stairs']]
    draft.plan_repair['zone_signature']=zoning.stamp([r.model_dump(mode='json') for r in draft.thermal_zones])
    draft.plan_repair['recipe_signature']=b.stamp(draft.reconstruction['completion_recipe'])
    if draft.site_context:
        from . import site_context
        old=copy.deepcopy(draft.site_context);reg=old['registration'];_,edges=b.frame(draft,bp.get('facade_thickness_m') or bp['wall_thickness_m']);front=next(e for e in edges if e['id']=='facade-front');back=next(e for e in edges if e['id']=='facade-back')
        proposal=site_context.preview(draft,old['bundle_id'],old['target_id'],reg['front_edge'],[front['a'],front['b'],back['a'],back['b']],reg['target_points_sjtsk'],reg['vertical_offset_bpv_m'])
        draft=site_context.apply(draft,proposal);draft.plan_repair['context_previous_registration']=reg
    from .geometry import validate
    draft.approved_revision=None
    validation=validate(draft)
    if validation['valid']:
        # Geometry preview is independent of EPW availability. These temporary
        # site values are never saved or used to run/export a simulation.
        from . import energy
        model,_=energy.epjson(draft,resolved_weather=dict(latitude=doc.settings.latitude or 0,longitude=doc.settings.longitude or 0,elevation=0),apply_ground=False)
        draft.plan_repair['solver_geometry_audit']=energy.geometry_audit(draft,model)
    return dict(project_id=doc.id,revision=doc.revision,validation=validation,audit=draft.plan_repair,preview_document=draft.model_dump(mode='json'))
