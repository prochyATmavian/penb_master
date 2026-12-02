"""Explicit virtual streams for unlike Czech reference zone categories.

One actual unit need not become one reference exchanger with incompatible
0/30% H prescriptions. Separate streams own their independent reference
products and energy. This partition does not create actual equipment.
"""
import math
from typing import Annotated,Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='CZ-reference-VZT-explicit-homogeneous-stream-partition-v1'
Flow=Annotated[Number,Field(ge=0,le=1e9)]
Flows=Flow | Annotated[list[Flow],Field(min_length=8760,max_length=8760)]


class Source(Model):
    method:Literal['CZ-reference-VZT-explicit-homogeneous-stream-partition-v1']
    source_basis:Basis
    actual_physical_unit_id:str=Field(min_length=1,max_length=100)
    reference_unit_ids:list[str]=Field(min_length=2,max_length=100)
    declared_total_reference_supply_m3_h:Flows
    declared_total_reference_extract_m3_h:Flows
    declared_total_reference_nominal_supply_m3_h:Annotated[Number,Field(gt=0,le=1e9)]
    declared_total_reference_nominal_extract_m3_h:Annotated[Number,Field(gt=0,le=1e9)]
    boundary:Literal['independent_virtual_reference_streams_by_zone_use_not_additional_actual_units_or_copied_actual_products']


def at(v,k):return v[k]if isinstance(v,list)else v


def verify(profile,actual_profile,zones):
    partitions=profile.reference_stream_partitions
    if not partitions:return []
    actual={d.physical_device_id:d for d in getattr(actual_profile,'devices',())}
    devices={d.physical_device_id:d for d in profile.devices};claimed=set();receipts=[]
    for source in partitions:
        ids=source.reference_unit_ids
        if source.actual_physical_unit_id not in actual or len(set(ids))!=len(ids)or claimed.intersection(ids)or set(ids)-devices.keys():
            raise ValueError('Rozdělení reference potřebuje jednu skutečnou jednotku a jedinečné vlastní virtuální větve.')
        claimed.update(ids);original=actual[source.actual_physical_unit_id]
        original_terminals={t.physical_terminal_id:t.served_thermal_zone_id for t in original.network.terminals}
        assigned={};types={}
        for ident in ids:
            d=devices[ident];kinds={zones[t.served_thermal_zone_id]['residential']for t in d.network.terminals}
            if len(kinds)!=1:raise ValueError('Každá referenční větev musí mít jednotný obytný nebo neobytný charakter.')
            kind=next(iter(kinds));types[ident]='residential'if kind else 'nonresidential'
            if zones[d.equipment_owner_room_id]['residential']!=kind:
                raise ValueError('Účetní vlastník referenční větve musí mít stejný režim dodané energie jako její terminály.')
            for t in d.network.terminals:
                if t.physical_terminal_id in assigned or original_terminals.get(t.physical_terminal_id)!=t.served_thermal_zone_id:
                    raise ValueError('Referenční rozdělení nesmí přidat nebo zdvojit skutečný terminál.')
                assigned[t.physical_terminal_id]=t.served_thermal_zone_id
        if assigned!=original_terminals:raise ValueError('Referenční rozdělení vynechalo terminál skutečné jednotky.')
        for side in ('supply','extract'):
            nominal=math.fsum(getattr(devices[i],side+'_fan').nominal_flow_m3_h for i in ids)
            expected=getattr(source,'declared_total_reference_nominal_'+side+'_m3_h')
            if not math.isclose(nominal,expected,rel_tol=1e-12,abs_tol=1e-9):
                raise ValueError('Referenční rozdělení zdvojilo nebo vynechalo část jmenovitého průtoku ventilátoru.')
        maximum=0.
        for k in range(8760):
            for side,declared in [('supply',source.declared_total_reference_supply_m3_h),('extract',source.declared_total_reference_extract_m3_h)]:
                field='actual_'+side+('_duct_inlet_m3_h'if side=='supply'else '_duct_outlet_m3_h')
                total=math.fsum(getattr(devices[i].network,field)[k]for i in ids)
                error=abs(total-at(declared,k));maximum=max(maximum,error)
                if error>1e-9:raise ValueError('Virtuální referenční větve nezachovaly vlastní deklarovaný celkový průtok.')
        receipts.append(dict(method=METHOD,source_basis=source.source_basis.model_dump(mode='json'),
            actual_physical_unit_id=source.actual_physical_unit_id,reference_unit_ids=ids,zone_use_by_reference_unit=types,
            hours_checked=8760,maximum_total_flow_residual_m3_h=maximum,
            actual_equipment_or_energy_duplicated=False,reference_products_independently_supplied=True))
    return receipts
