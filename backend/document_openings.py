"""Revision/hash guarded opening-only repair using the standard compilers.

Regenerate physical apertures, reassign real zone openings, preserve original
cell topology and all user merge groups, and recompile the same saved map fit.
No SQL, mesh patching, material assumption, approval or solver bypass.
"""
import copy,hashlib,json,math
import numpy as np
from pathlib import Path
from pydantic import Field
from .models import Model,Room,Document
from . import document_building as db,thermal_zoning as tz,zone_editing,roof_openings,site_context,photo_evidence,source_data

class Request(Model):
    revision:int
    recipe:db.Recipe
    photo_absence_ids:list[str]=Field(default_factory=list,max_length=100)

class Apply(Request):
    preview_sha256:str

def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def implementation():
    return digest({p:hashlib.sha256((Path(__file__).parent/p).read_bytes()).hexdigest() for p in ['document_openings.py','document_building.py','thermal_zoning.py','zone_editing.py','roof_openings.py','site_context.py']})

def _stable_recipe(recipe):
    raw=recipe.model_dump(mode='json');raw.pop('rooflights');raw.pop('opening_inventory')
    for b in raw['blocks']:b.pop('openings')
    for p in raw['partitions']:p.pop('openings')
    return raw


def host_vertical_span(recipe,host):
    """Native sills stay relative to the host base, independently of source floor."""
    if isinstance(host,db.Partition):
        block=next(b for b in recipe.blocks if b.id==host.block_id)
        bottom=host.bottom_m;height=db.partition_height(host,block)
        reference='partition_base'
    else:
        block=host;bottom=0.;height=block.height;reference='block_floor'
    return dict(actual_host_wall_height_m=height,source_floor_elevation_m=block.elevation,
                aperture_base_elevation_m=block.elevation+bottom,
                base_relative_to_source_floor_m=bottom,aperture_sill_reference=reference,
                partial_height_host=bottom!=0 or height!=block.height)


def opening_records(recipe):
    rows={}
    for kind,hosts in [('block',recipe.blocks),('partition',recipe.partitions)]:
        for host in hosts:
            span=host_vertical_span(recipe,host)
            for o in host.openings:
                low=span['aperture_base_elevation_m']+o.sill
                rows[o.id]=dict(**o.model_dump(mode='json'),host_kind=kind,host_id=host.id,**span,
                    sill_above_source_floor_m=low-span['source_floor_elevation_m'],
                    opening_bottom_elevation_m=low,opening_top_elevation_m=low+o.height)
    rows.update({o.id:dict(**o.model_dump(mode='json'),host_kind='rooflight',host_id=o.block_id) for o in recipe.rooflights})
    return rows


def photo_absences(doc,original,ids):
    if not ids:return []
    if len(ids)!=len(set(ids)):raise ValueError('Označení na fotografii použijte právě jednou.')
    if source_data.model_state(doc)!='existing':
        raise ValueError('Fotografie skutečného stavu nemůže odstranit výplň z návrhového stavu.')
    evidence=photo_evidence.state(doc)
    marks={a['id']:a for a in evidence['annotations'] if a['current'] and not a['archived'] and
        a.get('absent_in_reality') and not a.get('resolved_by_repair')}
    records=opening_records(original)
    result=[]
    for id_ in ids:
        mark=marks.get(id_)
        if not mark:raise ValueError('Vyberte aktuální označení prvku chybějícího ve skutečnosti.')
        matched=set(mark['part_ids'])&records.keys()
        groups={records[key].get('source_opening_id') or key for key in matched}
        if len(groups)!=1:raise ValueError('Označení musí odpovídat jedné výplni v receptu budovy.')
        group=next(iter(groups))
        opening_ids=sorted(o for o,r in records.items() if (r.get('source_opening_id') or o)==group)
        result.append(dict(annotation_id=id_,asset_id=mark['asset_id'],source_sha256=mark['source_sha256'],
            part_ids=mark['part_ids'],target_label=mark['target_label'],opening_ids=opening_ids,
            source_opening_id=group,previous_inventory_area_m2=original.opening_inventory.get(group)))
    return result


def without_absent_openings(recipe,absences):
    if not absences:return recipe
    recipe=recipe.model_copy(deep=True)
    removed={o for item in absences for o in item['opening_ids']}
    groups={a['source_opening_id'] for a in absences}
    for host in [*recipe.blocks,*recipe.partitions]:
        host.openings=[o for o in host.openings if o.id not in removed and (o.source_opening_id or o.id) not in groups]
    recipe.rooflights=[o for o in recipe.rooflights if o.id not in removed]
    recipe.visual_details=[v for v in recipe.visual_details if v.host_opening_id not in removed]
    recipe.opening_inventory={key:value for key,value in recipe.opening_inventory.items() if key not in groups}
    return recipe


def _candidate(doc,request,*,stairs_only=False,absences=()):
    if request.revision!=doc.revision:raise ValueError('Konflikt revizí při opravě otvorů.')
    if not db.status(doc)['building_current']:raise ValueError('Nejdříve obnovte fyzický dokumentový model.')
    original=without_absent_openings(db.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']),absences)
    if not set(original.opening_inventory).issubset(request.recipe.opening_inventory):raise ValueError('Oprava otvorů nesmí odstranit původní zdrojový inventář.')
    if stairs_only:
        a=original.model_dump(mode='json');b=request.recipe.model_dump(mode='json')
        for key in ['stairs','warnings']:a.pop(key);b.pop(key)
        for raw in (a,b):
            for block in raw['blocks']:
                block.pop('vertical_access',None);block.pop('access_reference',None)
        if a!=b:raise ValueError('Oprava schodišť nesmí měnit jiné části receptu.')
    elif _stable_recipe(original)!=_stable_recipe(request.recipe):raise ValueError('Oprava otvorů nesmí měnit obrysy, patra, příčky, schody, měřítko ani jiné části receptu.')
    draft=db.save(doc,request.recipe)
    for key,value in doc.reconstruction.items():
        if key not in draft.reconstruction:draft.reconstruction[key]=copy.deepcopy(value)
    draft.building=db.build(draft)
    if doc.thermal_zones is not None:
        if not tz.current(doc):raise ValueError('Výchozí zónování je zastaralé; nelze bezpečně přenést ruční sloučení.')
        # Compilers rebuild aperture assignment. Original cell identity and
        # topology are proved, never guessed from nearest centres.
        result=tz.preview(draft,**doc.zoning['parameters']);rebuilt=Document.model_validate(result['preview_document'])
        before={r['id']:Room.model_validate(r) for r in doc.zoning.get('base_zones',[r.model_dump(mode='json') for r in doc.thermal_zones])}
        after={r.id:r for r in rebuilt.thermal_zones}
        if set(before)!=set(after):raise ValueError('Oprava změnila identitu tepelných buněk.')
        for id,a in before.items():
            b=after[id]
            if any(getattr(a,k)!=getattr(b,k) for k in ['polygon','holes','height','elevation','story','source_room_id']):raise ValueError('Oprava otvorů změnila původní topologii buněk: '+id)
        rebuilt.thermal_zones=[before[r.id].model_copy(update={'openings':r.openings},deep=True) for r in rebuilt.thermal_zones]
        if rebuilt.zoning['unresolved_openings']:raise ValueError('Některé výplně nemají analytického příjemce: '+str(rebuilt.zoning['unresolved_openings']))
        if doc.zoning.get('merge_groups'):
            rebuilt=zone_editing.compose(rebuilt,rebuilt.thermal_zones,copy.deepcopy(doc.zoning['merge_groups']))
        else:
            from .zone_labels import codes
            rebuilt.zoning['zone_codes']=codes(doc)
        draft=rebuilt
        if doc.zoning.get('thermal_conditions'):
            draft.zoning['thermal_conditions']=copy.deepcopy(doc.zoning['thermal_conditions'])
            from .zone_conditions import issues
            if issues(draft):raise ValueError('Oprava zneplatnila teplotní scénář zón.')
    map_proposal=None
    if doc.site_context:
        c=doc.site_context;r=c['registration']
        map_proposal=site_context.preview(draft,c['bundle_id'],c['target_id'],r['front_edge'],r['source_points'],r['target_points_sjtsk'],r['vertical_offset_bpv_m'],r.get('ground_anchor'))
        for key in ['rotation_deg','translation_xy','vertical_offset_bpv_m','source_points','target_points_sjtsk']:
            if map_proposal['registration'][key]!=r[key]:raise ValueError('Oprava otvorů nesmí změnit registraci okolí.')
    return draft,map_proposal

def audit(doc,north_deg=None):
    if not (doc.reconstruction or {}).get('document_recipe'):raise ValueError('Projekt nemá dokumentový recept otvorů.')
    from .geometry import segments
    from .construction_inputs import consumption,geometry_signature
    from .roof_geometry import wall_vertices
    from .thermal_mesh import node_rings,enclosure_audit
    from .energy_surfaces import audit_apertures
    from .geometry import horizontal_faces,opening_vertices
    # Independent geometry-only model assembled by the SAME real emitters;
    # never changes readiness flags or claims a successful annual simulation.
    surfaces={};windows={}
    from .thermal_boundaries import classifier
    classify=classifier(doc)
    for f in horizontal_faces(doc):surfaces[f['id']]=dict(surface_type=f['kind'],outside_boundary_condition=f['boundary'],outside_boundary_condition_object=f['adjacent'],zone_name=f['room'],vertices=[dict(zip(['vertex_x_coordinate','vertex_y_coordinate','vertex_z_coordinate'],(round(float(x),6) for x in p))) for p in f['vertices']])
    faces=segments(doc);by_id={f['id']:f for f in faces}
    for f in faces:
        parts=classify(f,wall_vertices(doc,f))
        for p in parts:surfaces[p['id']]=dict(surface_type='Wall',outside_boundary_condition=p['boundary'],outside_boundary_condition_object=p['adjacent'],zone_name=f['room'],vertices=[dict(zip(['vertex_x_coordinate','vertex_y_coordinate','vertex_z_coordinate'],(round(float(x),6) for x in v))) for v in p['vertices']])
        for o in f['openings']:
            parents=[p for p in parts if o in p['openings']]
            if len(parents)!=1:raise ValueError('Nejednoznačný hostitel analytické výplně: '+o.id)
            vv=opening_vertices(f,o);adjacent={}
            if f['adjacent']:
                peer=by_id[f['adjacent']];center=np.mean(vv,axis=0)
                matches=[x for x in peer['openings'] if np.linalg.norm(np.mean(opening_vertices(peer,x),axis=0)-center)<.02 and abs(x.width-o.width)<.02 and abs(x.height-o.height)<.02 and x.kind==o.kind]
                if len(matches)!=1:raise ValueError('Nespárovaná analytická výplň: '+o.id)
                adjacent={'outside_boundary_condition_object':matches[0].id}
            windows[o.id]=dict(surface_type='Window' if o.kind=='window' else 'Door',building_surface_name=parents[0]['id'],number_of_vertices=len(vv),**adjacent,**{f'vertex_{i}_{ax}_coordinate':float(v) for i,p in enumerate(vv,1) for ax,v in zip('xyz',p)})
    model={'BuildingSurface:Detailed':surfaces,'FenestrationSurface:Detailed':windows}
    roof=roof_openings.add_to_model(doc,model);node_rings(surfaces)
    enclosure=enclosure_audit(model);apertures=audit_apertures(model)
    recipe=db.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets={s.id:s for s in recipe.sheets};facades=[]
    physical={p['id']:p for p in (doc.building or {}).get('parts',[])}
    for b in recipe.blocks:
        ring=db.points(b.trace,sheets)
        for o in b.openings:
            a,c=ring[o.wall],ring[(o.wall+1)%len(ring)];dx,dy=c[0]-a[0],c[1]-a[1]
            # CCW outward normal = (dy,-dx). Building north rotates local axes.
            north=north_deg if north_deg is not None else (doc.site_context or {}).get('registration',{}).get('north_deg',doc.settings.north)
            az=(math.degrees(math.atan2(dy,-dx))+north)%360
            facades.append(dict(id=o.id,label=o.label,block_id=b.id,kind=o.kind,wall=o.wall,width_m=o.width,height_m=o.height,sill_m=o.sill,azimuth_deg=az,reference=o.reference.model_dump(mode='json'),
                requires_thermal_zone=bool(physical.get(o.id,{}).get('details',{}).get('requires_thermal_zone'))))
    records=opening_records(recipe)
    partition_openings=[]
    for row in records.values():
        if row['host_kind']!='partition':continue
        part=physical.get(row['id']);vertices=np.asarray(part['vertices'],float) if part and part['vertices'] else None
        partition_openings.append(dict(**row,
            physical_opening_min_z_m=float(vertices[:,2].min()) if vertices is not None else None,
            physical_opening_max_z_m=float(vertices[:,2].max()) if vertices is not None else None,
            sill_note='Native sill is relative to partition base; source block floor and saved physical opening Z are reported separately.'))
    return dict(project_id=doc.id,revision=doc.revision,facade_openings=facades,partition_openings=partition_openings,rooflights=roof,geometry_enclosure=enclosure,apertures=apertures,
        construction_consumption=consumption(doc),geometry_signature=geometry_signature(doc),not_a_simulation=True,approved=False)

def preview(doc,request):
    if request.revision!=doc.revision:raise ValueError('Konflikt revizí při opravě otvorů.')
    if not db.status(doc)['building_current']:raise ValueError('Nejdříve obnovte fyzický dokumentový model.')
    original=db.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters'])
    absences=photo_absences(doc,original,request.photo_absence_ids)
    resolved=request.model_copy(update={'recipe':without_absent_openings(request.recipe,absences)})
    draft,map_proposal=_candidate(doc,resolved,absences=absences)
    before=opening_records(original);after=opening_records(resolved.recipe)
    result=dict(project_id=doc.id,revision=doc.revision,preview_sha256=digest(dict(before=doc.model_dump(mode='json'),recipe=request.recipe.model_dump(mode='json'),implementation=implementation(),photo_absence_ids=request.photo_absence_ids)),
        changes=[dict(id=id,before=before.get(id),after=after.get(id)) for id in sorted(before.keys()|after.keys()) if before.get(id)!=after.get(id)],
        photo_absences=absences,report=audit(draft,map_proposal['registration']['north_deg'] if map_proposal else None),preserved=dict(cell_topology=True,merge_groups=(draft.zoning or {}).get('merge_groups',[])==(doc.zoning or {}).get('merge_groups',[]),map_registration=map_proposal['registration'] if map_proposal else None),approved=False)
    return result

def apply(doc,request):
    p=preview(doc,request)
    if p['preview_sha256']!=request.preview_sha256:raise ValueError('Náhled opravy otvorů se změnil.')
    absences=p['photo_absences']
    resolved=request.model_copy(update={'recipe':without_absent_openings(request.recipe,absences)})
    draft,map_proposal=_candidate(doc,resolved,absences=absences)
    if map_proposal:draft=site_context.apply(draft,map_proposal)
    draft.reconstruction.setdefault('opening_repair_history',[]).append(dict(source_revision=doc.revision,operation='apply_document_opening_repair',preview_sha256=request.preview_sha256,changed_ids=[c['id'] for c in p['changes']],implementation=implementation(),photo_absences=absences))
    return draft
