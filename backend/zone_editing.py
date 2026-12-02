"""Reversible thermal aggregation; physical rooms/partitions stay unchanged."""
import numpy as np
from pydantic import Field
from shapely.geometry import Polygon,LineString
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from .models import Model,Room
from . import thermal_zoning as z
from . import zone_labels


class Request(Model):
    revision: int
    zone_ids: list[str] = Field(min_length=2,max_length=60)
    name: str = Field(min_length=1,max_length=100)
    reason: str = Field(min_length=5,max_length=2000)
    preserve_level_parts: bool = False


class SplitRequest(Model):
    revision: int
    zone_id: str


def drawing_air_stack(doc,members):
    """Permit vertical stacking ONLY for an explicit no-floor drawing volume.

    Storey count or a plan overlap alone must never erase a real floor.
    """
    saved=(doc.reconstruction or {}).get('document_recipe')
    if not saved or len({r.story for r in members})<2:return False
    absent={b['id'] for b in saved['parameters']['blocks'] if b.get('floor_present') is False}
    low=min(r.elevation for r in members)
    if not absent or any(r.elevation>low+.001 and (r.source_room_id or r.id) not in absent for r in members):return False
    for i,a in enumerate(members):
        for b in members[i+1:]:
            height=min(a.elevation+a.height,b.elevation+b.height)-max(a.elevation,b.elevation)
            if height>.001 and Polygon(a.polygon,a.holes).intersection(Polygon(b.polygon,b.holes)).area>.001:return False
    return True


def compose(doc,base,groups):
    draft=doc.model_copy(deep=True);lookup={r.id:r for r in base};owners={};merged={};mass=[];removed=[];composites=[]
    for group in groups:
        ids=group['member_ids']
        if len(set(ids))!=len(ids) or any(i not in lookup or i in owners for i in ids):raise ValueError('Slučování odkazuje na chybějící nebo opakovanou místnost.')
        members=[lookup[i] for i in ids];first=members[0]
        air_stack=bool(group.get('preserve_level_parts') and drawing_air_stack(doc,members))
        for r in members[1:]:
            if any(getattr(r,k)!=getattr(first,k) for k in (['thermal_role','roof_uncapped','air_changes_override'] if air_stack else ['story','thermal_role','roof_uncapped','air_changes_override'])):
                raise ValueError('Spojit lze sousední zóny stejného podlaží a tepelného režimu. Společný okruh sám nestačí ke zrušení rozdílů.')
        from . import roof_geometry
        different_levels=len({(r.elevation,r.height) for r in members})>1
        roof_cells=bool(doc.thermal_roof and any(roof_geometry.applies(doc.thermal_roof,r) for r in members))
        composite=different_levels or roof_cells
        if different_levels and not group.get('preserve_level_parts'):
            raise ValueError('Zóny mají různé výšky nebo úrovně podlah. Použijte preserve_level_parts=true pro pracovní složenou zónu se zachováním všech částí; export zachová jednotlivé výškové části.')
        polys=[Polygon(r.polygon,r.holes) for r in members];poly=unary_union(polys)
        if poly.geom_type!='Polygon' or not poly.is_valid:raise ValueError('Zóny musí přímo sousedit společnou hranou; oddělené místnosti ani dotyk v bodě nelze sloučit.')
        if not air_stack and abs(poly.area-sum(p.area for p in polys))>.002:raise ValueError('Původní zóny se překrývají; nejprve opravte geometrii.')
        # A connected footprint alone is insufficient when adjacent volumes do
        # not touch vertically. Preserve genuine contacts rather than a box.
        connected={0}
        while True:
            found={j for i in connected for j in range(len(members)) if
                (polys[i].boundary.intersection(polys[j].boundary).length>.001 and min(members[i].elevation+members[i].height,members[j].elevation+members[j].height)-max(members[i].elevation,members[j].elevation)>.001)
                or (air_stack and polys[i].intersection(polys[j]).area>.001 and
                    min(abs(members[i].elevation+members[i].height-members[j].elevation),abs(members[j].elevation+members[j].height-members[i].elevation))<.001)}
            if found<=connected:break
            connected|=found
        if len(connected)!=len(members):raise ValueError('Části zóny musí sousedit společnou svislou plochou; samotný dotyk půdorysů nestačí.')
        poly=orient(poly,sign=1);source_ids=list(dict.fromkeys(s for r in members for s in r.source_ids));parents=list(dict.fromkeys(r.source_room_id or r.id for r in members))
        room=first.model_copy(deep=True);room.id=group['id'];room.name=group['name'];room.polygon=list(poly.exterior.coords)[:-1];room.holes=[list(r.coords)[:-1] for r in poly.interiors];room.openings=[];room.source_ids=source_ids;room.source_room_id=parents[0] if len(parents)==1 else None
        if composite:
            room.elevation=min(r.elevation for r in members);room.height=max(r.elevation+r.height for r in members)-room.elevation
            composites.append(dict(zone_id=room.id,member_ids=ids,geometry='preserved-roof-cells' if roof_cells else 'preserved-prismatic-cells',energy_export_supported=bool(group.get('surface_export_version')),
                parts=[dict(zone_id=r.id,elevation=r.elevation,height=r.height,story=r.story) for r in members]))
        if composite or any(r.volume_override_m3 is not None for r in members):
            from .geometry import room_volume
            room.volume_override_m3=sum(room_volume(doc,r) for r in members)
        room.notes=[f'Sloučená pracovní tepelná zóna ({len(members)} místností): '+group['reason'],'Jeden společný teplotní stav je modelové zjednodušení. Příčky a původní místnosti zůstávají ve stavebním modelu.']
        if composite:room.notes.append('Složená zóna zachovává původní podlahy a výšky všech částí. elevation/height vyjadřují pouze celkový výškový obal, nikoli společnou podlahu nebo světlou výšku. '+('Energetický export používá skutečné povrchy původních částí, jeden společný teplotní stav a ekvivalentní kapacitu vnitřních příček.' if group.get('surface_export_version') else 'Energetický export těchto částí zatím není implementovaný.'))
        for member,shape in zip(members,polys):
            for opening in member.openings:
                if composite:
                    composites[-1].setdefault('source_openings',[]).append(dict(source_zone_id=member.id,opening=opening.model_dump(mode='json'),elevation=member.elevation,
                        meaning='Authoritative opening in the original 3D cell; a flat union outline is display metadata only.'))
                line=z.zone_walls(member)[opening.wall];axis=(np.array(line.coords[-1])-line.coords[0])/line.length;a=np.array(line.coords[0])+axis*opening.offset;edge=LineString([a,a+axis*opening.width])
                on_boundary=poly.boundary.intersection(edge).length
                if on_boundary<.001:
                    if composite:continue
                    removed.append(dict(id=opening.id,group_id=room.id,reason='Vnitřní otvor uvnitř jedné tepelné zóny; stavební model zachován.'));continue
                if on_boundary<edge.length-.003 or not z.assign_opening(opening,edge,member.elevation+opening.sill,[room],.003):
                    if composite:continue  # exact source cells remain authoritative for export
                    raise ValueError('Otvor '+opening.id+' nelze bezpečně převést na obrys společné zóny.')
        for i,a in enumerate(polys):
            for j,b in enumerate(polys[i+1:],i+1):
                shared=a.boundary.intersection(b.boundary);low=max(members[i].elevation,members[j].elevation);high=min(members[i].elevation+members[i].height,members[j].elevation+members[j].height);area=shared.length*max(0,high-low)
                for opening in members[i].openings:
                    line=z.zone_walls(members[i])[opening.wall]
                    if shared.buffer(.002).covers(line.interpolate(opening.offset+opening.width/2)):area-=opening.width*max(0,min(high,members[i].elevation+opening.sill+opening.height)-max(low,members[i].elevation+opening.sill))
                if area>.001:mass.append(dict(zone_id=room.id,area_one_side_m2=max(0.,area),member_ids=[ids[i],ids[j]],assumption='Ekvivalent původní vnitřní konstrukce; skutečná skladba vyžaduje ověření.'))
        Room.model_validate(room.model_dump())
        merged[group['id']]=room
        for i in ids:owners[i]=group['id']
    result=[];seen=set()
    for r in base:
        owner=owners.get(r.id)
        if owner:
            if owner not in seen:result.append(merged[owner]);seen.add(owner)
        else:result.append(r.model_copy(deep=True))
    draft.thermal_zones=result;draft.zoning={**draft.zoning,'base_zones':[r.model_dump(mode='json') for r in base],
        'merge_groups':groups,'composite_zones':composites,'internal_mass':mass,'removed_internal_openings':removed}
    draft.zoning['zone_codes']=zone_labels.codes(doc)
    draft.zoning['zone_codes']=zone_labels.codes(draft)
    # Keep unresolved decisions until explicitly reviewed, even if their line is
    # now internal to one group. Remap links for solver diagnostics.
    original_boundaries=doc.zoning.get('base_virtual_boundaries',doc.zoning.get('virtual_boundaries',[]))
    draft.zoning['base_virtual_boundaries']=original_boundaries
    draft.zoning['virtual_boundaries']=[{**g,'zone_ids':list(dict.fromkeys(owners.get(i,i) for i in g['zone_ids']))} for g in original_boundaries]
    if draft.plan_repair:
        draft.plan_repair['zone_signature']=z.stamp([r.model_dump(mode='json') for r in result]);draft.plan_repair.pop('solver_geometry_audit',None)
    if draft.thermal_roof and composites:
        from . import energy_surfaces
        draft.zoning['internal_mass']=energy_surfaces.compile_surfaces(draft)['internal_mass']
    from .roof_geometry import attach
    attach(draft);draft.approved_revision=None
    return draft


def merge(doc,zone_ids,name,reason,preserve_level_parts=False):
    if not z.current(doc):raise ValueError('Nejprve vytvořte aktuální rozdělení tepelných zón.')
    zone_ids=[zone_labels.resolve(doc,i) for i in zone_ids]
    if len(set(zone_ids))<2 or len(set(zone_ids))!=len(zone_ids):raise ValueError('Vyberte alespoň dvě různé zóny.')
    if not set(zone_ids)<={r.id for r in doc.thermal_zones}:raise ValueError('Vybraná tepelná zóna již neexistuje.')
    groups=doc.zoning.get('merge_groups',[]);by_id={g['id']:g for g in groups}
    members=sorted({m for i in zone_ids for m in by_id.get(i,{'member_ids':[i]})['member_ids']})
    group=dict(id='merged-'+z.stamp(members)[:16],name=name,reason=reason,member_ids=members,surface_export_version='prismatic-cells-1')
    if preserve_level_parts or any(by_id.get(i,{}).get('preserve_level_parts') for i in zone_ids):group['preserve_level_parts']=True
    kept=[g for g in groups if g['id'] not in zone_ids]
    base=[Room.model_validate(r) for r in doc.zoning['base_zones']] if doc.zoning.get('base_zones') else doc.thermal_zones
    return compose(doc,base,[*kept,group])


def split(doc,zone_id):
    if not z.current(doc):raise ValueError('Rozdělení tepelných zón je zastaralé.')
    zone_id=zone_labels.resolve(doc,zone_id)
    groups=doc.zoning.get('merge_groups',[])
    if zone_id not in {g['id'] for g in groups}:raise ValueError('Vybraná zóna není sloučená skupina.')
    return compose(doc,[Room.model_validate(r) for r in doc.zoning['base_zones']],[g for g in groups if g['id']!=zone_id])
