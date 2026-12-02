"""Source-reviewed document stairs -> reciprocal analytical air interfaces.

No automatic room selection or inferred measured airflow. Every connection is
bound to two explicit original cells and a retained source trace. A saved flag
cannot substitute for containment, floor-level and reciprocal-surface checks.
"""
from pathlib import Path
from shapely.geometry import Polygon
from shapely.ops import unary_union
from . import document_building as db,document_openings as op
from .models import Room

class Request(op.Request):
    allow_incomplete:bool=False

class Apply(Request):
    preview_sha256:str
PREFIX='stair-air-'
REFERENCE='https://bigladdersoftware.com/epx/docs/26-1/input-output-reference/group-surface-construction-elements.html#constructionairboundary'

def interfaces(doc):
    saved=(doc.reconstruction or {}).get('document_recipe')
    if not saved:return dict(applicable=False,connections=[],issues=[])
    recipe=db.Recipe.model_validate(saved['parameters']);sheets={s.id:s for s in recipe.sheets}
    cells={r['id']:Room.model_validate(r) for r in (doc.zoning or {}).get('base_zones',[])}
    cells.update({r.id:r for r in (doc.thermal_zones or []) if r.id not in cells})
    owners={r.id:r.id for r in cells.values()}
    for g in (doc.zoning or {}).get('merge_groups',[]):
        for id in g['member_ids']:owners[id]=g['id']
    out=[];issues=[];claimed=[];zone_pairs={};exchange_groups={}
    for s in recipe.stairs:
        t=s.thermal_connection
        try:
            if not t:raise ValueError('Chybí explicitní návaznost buněk a odhad proudění vzduchu.')
            if t.lower_cell_id==t.upper_cell_id:raise ValueError('Stejná buňka na obou koncích schodiště.')
            a,b=cells[t.lower_cell_id],cells[t.upper_cell_id]
            if (a.source_room_id,b.source_room_id)!=(s.lower_block_id,s.upper_block_id):raise ValueError('Buňky nepatří doloženým blokům schodiště.')
            if a.story is None or b.story!=a.story+1 or abs(a.elevation+a.height-b.elevation)>.001:raise ValueError('Nenavazující výškové rozhraní schodiště.')
            physical=Polygon(db.points(s.upper_opening,sheets))
            traces=t.air_openings or [t.air_opening or s.upper_opening]
            patches=[Polygon(db.points(trace,sheets)) for trace in traces]
            if any(not q.is_valid or q.area<.01 for q in patches):raise ValueError('Neplatná nebo nulová část vzduchového průřezu.')
            p=unary_union(patches)
            if sum(q.area for q in patches)-p.area>1e-5:raise ValueError('Části vzduchového průřezu se překrývají.')
            shared=Polygon(a.polygon,a.holes).intersection(Polygon(b.polygon,b.holes))
            if not p.is_valid or p.difference(physical).area>1e-5:raise ValueError('Vzduchový průřez není platný nebo přesahuje doložený fyzický otvor.')
            if p.area<.1 or p.difference(shared).area>1e-5:raise ValueError('Otvor přesahuje vybrané schodišťové buňky; nesmí zasáhnout sousední místnost.')
            sealed=[]
            for id in t.sealed_lower_cell_ids:
                c=cells[id]
                if id in (a.id,b.id) or c.source_room_id!=a.source_room_id or abs(c.elevation-a.elevation)>.001 or abs(c.height-a.height)>.001:
                    raise ValueError('Uzavřená část musí být samostatná dolní buňka ve stejném hrubém výškovém intervalu.')
                q=Polygon(c.polygon,c.holes)
                if p.intersection(q).area>1e-5 or physical.intersection(q).area<.01:raise ValueError('Vzduchový průřez zasahuje uzavřenou místnost nebo její projekce neleží pod schodištěm.')
                sealed.append(q)
            if physical.difference(unary_union([p,*sealed])).area>1e-5:
                raise ValueError('Zbytek fyzického otvoru není pokryt vzduchovým průřezem a výslovnými uzavřenými buňkami.')
            if any(abs(z-b.elevation)<.001 and p.intersection(q).area>1e-5 for z,q in claimed):raise ValueError('Dvojí započtení stejného otvoru schodiště.')
            pair=tuple(sorted([owners[a.id],owners[b.id]]))
            if pair[0]==pair[1]:raise ValueError('Schodišťové buňky již tvoří jednu zónu; samostatná výměna vzduchu by byla duplicitní.')
            group=t.exchange_group_id
            if group and group in {stair.id for stair in recipe.stairs}:raise ValueError('ID skupiny výměny nesmí kolidovat s ID jednotlivého schodiště.')
            if pair in zone_pairs and (not group or zone_pairs[pair]!=group):raise ValueError('Více schodišť mezi stejnými zónami vyžaduje společně definovanou výměnu vzduchu.')
            if group in exchange_groups and exchange_groups[group]!=(pair,t.mixing_ach):raise ValueError('Skupina výměny vzduchu musí mít stejnou dvojici zón a jedinou shodnou hodnotu ACH.')
            claimed.append((b.elevation,p));zone_pairs[pair]=group
            if group:exchange_groups[group]=(pair,t.mixing_ach)
            out.append(dict(id=s.id,lower_cell_id=a.id,upper_cell_id=b.id,lower_zone_id=owners[a.id],upper_zone_id=owners[b.id],
                elevation_m=b.elevation,polygon=list(patches[0].exterior.coords)[:-1],polygons=[list(q.exterior.coords)[:-1] for q in patches],area_m2=p.area,construction=PREFIX+(group or s.id),exchange_group_id=group,
                mixing_ach=t.mixing_ach,mixing_basis=t.mixing_basis,mixing_note=t.note,
                physical_opening_area_m2=physical.area,sealed_lower_cell_ids=t.sealed_lower_cell_ids,
                sealed_projection_area_m2=physical.intersection(unary_union(sealed)).area,
                air_reference=t.air_reference.model_dump(mode='json') if t.air_reference else None,
                reference=s.reference.model_dump(mode='json'),level_reference=s.level_reference.model_dump(mode='json')))
        except (ValueError,KeyError) as exc:
            issues.append(dict(code='document_stair_connection',element_id=s.id+'-flight-1',message=s.name+': '+str(exc)))
    groups={}
    for c in out:
        g=groups.setdefault(c['construction'],dict(construction=c['construction'],lower_zone_id=c['lower_zone_id'],upper_zone_id=c['upper_zone_id'],mixing_ach=c['mixing_ach'],member_ids=[],area_m2=0.))
        g['member_ids'].append(c['id']);g['area_m2']+=c['area_m2']
    return dict(applicable=True,connections=out,exchange_groups=list(groups.values()),issues=issues,airflow_measured=False,energyplus_reference=REFERENCE)

def audit(doc):
    from .geometry import horizontal_faces
    from .thermal_mesh import vector_area
    result=interfaces(doc)
    if result['issues']:return result
    faces=horizontal_faces(doc);by={f['id']:f for f in faces}
    for c in result['connections']:
        port=unary_union([Polygon(q) for q in c.get('polygons',[c['polygon']])])
        actual=[f for f in faces if f['construction']==c['construction'] and Polygon([v[:2] for v in f['vertices']]).difference(port).area<1e-7]
        floor=[f for f in actual if f['kind']=='Floor'];ceiling=[f for f in actual if f['kind']=='Ceiling']
        areas={side:sum(float(abs(vector_area(f['vertices'])[2])) for f in arr) for side,arr in [('floor',floor),('ceiling',ceiling)]}
        reciprocal=bool(actual) and all(f['boundary']=='Surface' and f['adjacent'] in by and by[f['adjacent']]['adjacent']==f['id'] and by[f['adjacent']]['construction']==c['construction'] for f in actual)
        same_area=all(abs(a-c['area_m2'])<1e-4 for a in areas.values())
        correct_owners=all(f['room']==(c['upper_zone_id'] if f['kind']=='Floor' else c['lower_zone_id']) for f in actual)
        c.update(surface_ids=[f['id'] for f in actual],areas_m2=areas,reciprocal=reciprocal,correct_owners=correct_owners)
        if not reciprocal or not same_area or not correct_owners:result['issues'].append(dict(code='document_stair_surface_pair',element_id=c['id'],message='Analytické rozhraní schodiště nesouhlasí s otvorem, párováním nebo příjemci.'))
    for group in result.get('exchange_groups',[]):
        actual=[f for f in faces if f['construction']==group['construction']]
        areas={side:sum(float(abs(vector_area(f['vertices'])[2])) for f in actual if f['kind']==kind) for side,kind in [('floor','Floor'),('ceiling','Ceiling')]}
        group['areas_m2']=areas
        group['reciprocal']=bool(actual) and all(f['boundary']=='Surface' and f['adjacent'] in by and by[f['adjacent']]['adjacent']==f['id'] and by[f['adjacent']]['construction']==group['construction'] for f in actual)
        if not group['reciprocal'] or any(abs(a-group['area_m2'])>1e-4 for a in areas.values()):
            result['issues'].append(dict(code='document_stair_exchange_group',element_id=group['member_ids'][0],message='Skupina výměny vzduchu neodpovídá součtu skutečných, právě jednou započtených průřezů.'))
    result['ready_for_assumed_operational_model']=not result['issues']
    return result

def implementation():
    return op.digest({p:op.digest((Path(__file__).parent/p).read_text()) for p in ['document_circulation.py','document_openings.py','document_building.py','drawing_stairs.py','geometry.py','energy_surfaces.py','energy.py','thermal_zoning.py','zone_editing.py']})

def _proposal(doc,request):
    draft,map_proposal=op._candidate(doc,request,stairs_only=True)
    report=audit(draft)
    if report['issues'] and not request.allow_incomplete:raise ValueError('Neplatná návaznost schodišť: '+str(report['issues']))
    geometry=op.audit(draft,map_proposal['registration']['north_deg'] if map_proposal else None)
    if not geometry['geometry_enclosure']['closed']:raise ValueError('Návaznost schodišť porušila uzavření buněk.')
    before=db.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters'])
    result=dict(project_id=doc.id,revision=doc.revision,
        preview_sha256=op.digest(dict(document=doc.model_dump(mode='json'),recipe=request.recipe.model_dump(mode='json'),allow_incomplete=request.allow_incomplete,implementation=implementation())),
        changes=[dict(id=s.id,before=next((x.model_dump(mode='json') for x in before.stairs if x.id==s.id),None),after=s.model_dump(mode='json')) for s in request.recipe.stairs],
        warning_changes=dict(before=before.warnings,after=request.recipe.warnings),
        report=report,geometry=geometry,preserved=dict(cell_topology=True,merge_groups=doc.zoning.get('merge_groups',[])==draft.zoning.get('merge_groups',[]),map_registration=map_proposal['registration'] if map_proposal else None),approved=False)
    return result,draft,map_proposal

def preview(doc,request):
    return _proposal(doc,request)[0]

def apply(doc,request):
    p,draft,map_proposal=_proposal(doc,request)
    if p['preview_sha256']!=request.preview_sha256:raise ValueError('Náhled schodišť se změnil.')
    if map_proposal:draft=op.site_context.apply(draft,map_proposal)
    draft.reconstruction.setdefault('circulation_repair_history',[]).append(dict(source_revision=doc.revision,operation='apply_document_stair_connections',preview_sha256=request.preview_sha256,implementation=implementation()))
    return draft
