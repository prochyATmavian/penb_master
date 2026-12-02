"""Explicit operational temperatures of actual logical zones, separate from geometry."""
from pydantic import Field
from typing import Literal
from .models import Model
from .source_data import Source,pointer

class Condition(Model):
    heating_setpoint_c:float=Field(ge=5,le=26)
    basis:Literal['documented','estimated']
    source_refs:list[Source]=Field(default_factory=list,max_length=20)
    note:str=Field(min_length=20,max_length=3000)
    air_volume_components:list['AirVolumeComponent']=Field(default_factory=list,max_length=100)
    annual_ventilation:list['AnnualVentilation']=Field(default_factory=list,max_length=20)
    infiltration_ach:float|None=Field(default=None,ge=0,le=10)

class AnnualVentilation(Model):
    system_id:str=Field(min_length=1,max_length=100)
    design_flow_m3h:float=Field(gt=0,le=1000000)
    operating_flow_factor:float=Field(ge=0,le=1)
    annual_operating_fraction:float=Field(ge=0,le=1)
    recovery_percent:float=Field(ge=0,le=100)
    allocation_fraction:float=Field(gt=0,le=1)
    basis:Literal['estimated']='estimated'
    source_refs:list[Source]=Field(min_length=1,max_length=20)
    note:str=Field(min_length=30,max_length=3000)

class AirVolumeComponent(Model):
    source_room:str=Field(min_length=1,max_length=100)
    floor_area_m2:float=Field(gt=0,le=100000)
    clear_height_m:float=Field(gt=0,le=30)
    basis:Literal['documented','estimated']
    source_refs:list[Source]=Field(min_length=1,max_length=20)
    note:str=Field(min_length=20,max_length=3000)

Condition.model_rebuild()

class Request(Model):
    revision:int
    conditions:dict[str,Condition]

def issues(doc):
    ids={r.id for r in doc.thermal_zones or doc.rooms}
    return [dict(code='zone_conditions_stale',element_id=k,message='Teplotní scénář odkazuje na zaniklou zónu; před výpočtem znovu přiřaďte skutečné zóny.') for k in (doc.zoning or {}).get('thermal_conditions',{}) if k not in ids]

def temperature(doc,room):
    return (doc.zoning or {}).get('thermal_conditions',{}).get(room.id,{}).get('heating_setpoint_c',doc.settings.setpoint)

def air_volume(doc,room):
    from .geometry import room_volume
    pieces=(doc.zoning or {}).get('thermal_conditions',{}).get(room.id,{}).get('air_volume_components',[])
    return sum(p['floor_area_m2']*p['clear_height_m'] for p in pieces) if pieces else room_volume(doc,room)

def effective_air_changes(doc,room):
    c=(doc.zoning or {}).get('thermal_conditions',{}).get(room.id,{})
    fallback=room.air_changes_override if room.air_changes_override is not None else doc.settings.air_changes
    infiltration=c.get('infiltration_ach')
    rate=fallback if infiltration is None else infiltration
    return rate+sum(v['design_flow_m3h']*v['operating_flow_factor']*v['annual_operating_fraction']*(1-v['recovery_percent']/100)*v['allocation_fraction'] for v in c.get('annual_ventilation',[]))/air_volume(doc,room)

def apply(doc,request):
    if doc.revision!=request.revision:raise ValueError('Konflikt revizí teplotního scénáře.')
    from .source_data import inventory
    pages={(p['asset_id'],p['page']):p for p in inventory(doc)}
    ids={r.id for r in doc.thermal_zones or doc.rooms}
    if set(request.conditions)-ids:raise ValueError('Teplota neexistující logické zóny.')
    for c in request.conditions.values():
        if c.basis=='documented' and not c.source_refs:raise ValueError('Doložená teplota vyžaduje zdroj.')
        for s in [*c.source_refs,*[s for piece in [*c.air_volume_components,*c.annual_ventilation] for s in piece.source_refs]]:
            if (s.asset_id,s.page) not in pages:raise ValueError('Neznámý zdroj teplotního scénáře.')
            if pages[s.asset_id,s.page]['visual_required'] and s.method!='visual':raise ValueError('Tabulka teplot vyžaduje vizuální kontrolu.')
    components=[p.source_room for c in request.conditions.values() for p in c.air_volume_components]
    if len(components)!=len(set(components)):raise ValueError('Zdrojová místnost je započtená do vzduchového objemu vícekrát.')
    systems={}
    for c in request.conditions.values():
        if len({v.system_id for v in c.annual_ventilation})!=len(c.annual_ventilation):raise ValueError('Duplicitní systém větrání vjedné zóně.')
        for v in c.annual_ventilation:
            parameters=(v.design_flow_m3h,v.operating_flow_factor,v.annual_operating_fraction,v.recovery_percent)
            if v.system_id in systems and systems[v.system_id][0]!=parameters:raise ValueError('Rozporné parametry stejného systému větrání.')
            prior=systems.get(v.system_id,(parameters,0))
            systems[v.system_id]=(parameters,prior[1]+v.allocation_fraction)
    if any(abs(total-1)>1e-8 for _,total in systems.values()):raise ValueError('Rozdělení každého systému musí zachovat celý průtok (součet podílů1).')
    draft=doc.model_copy(deep=True)
    if draft.zoning is None:draft.zoning={}
    # A complete mapping makes deletions explicit when zone identities change.
    draft.zoning['thermal_conditions']={k:c.model_dump(mode='json') for k,c in request.conditions.items()}
    draft.zoning.pop('energy_export',None);draft.approved_revision=None
    return draft
