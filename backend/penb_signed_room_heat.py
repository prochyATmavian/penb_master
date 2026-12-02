"""Explicit signed system heat at room air and interior radiant faces.

Used for physical transfer such as a cold supply duct absorbing room heat.
It is neither negative occupancy nor an inferred HVAC load. The producer
owns the opposite energy port; this object only transports that same heat.
"""
import math
from datetime import datetime,timedelta
from typing import Annotated,Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

Power=Annotated[Number,Field(ge=-1e7,le=1e7)]
Vector=Annotated[list[Power],Field(min_length=8760,max_length=8760)]


class Port(Model):
    method:Literal['source-owned-signed-room-system-heat-v1']
    source_basis:Basis
    physical_recipient_zone_id:str=Field(min_length=1,max_length=100)
    role:Literal['actual','classification','requirement']
    source_recipe_sha256:Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
    source_result_sha256:Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
    calendar:Literal['hourly_nonleap_local_standard_time_no_DST']
    warmup:Literal['repeat_final_744_hours_of_same_year']
    convective_w:Vector
    radiant_w:Vector


Ports = Port | Annotated[list[Port], Field(min_length=2)]


def sources(value):
    if value is None:
        return ()
    return value if isinstance(value, list) else (value,)


def bind(zone, port):
    entries = [Port.model_validate(item) for item in sources(zone.get('signed_room_system_heat'))]
    if any(item.source_recipe_sha256 == port.source_recipe_sha256 for item in entries):
        raise ValueError('Tentýž fyzický tepelný zdroj by byl přidán do místnosti dvakrát.')
    entries.append(port)
    entries.sort(key=lambda item: item.source_recipe_sha256)
    rows = [item.model_dump(mode='json') for item in entries]
    zone['signed_room_system_heat'] = rows[0] if len(rows) == 1 else rows


def strip(zone, recipe):
    entries = [item for item in sources(zone.get('signed_room_system_heat'))
               if item['source_recipe_sha256'] != recipe]
    if entries:
        zone['signed_room_system_heat'] = entries[0] if len(entries) == 1 else entries
    else:
        zone.pop('signed_room_system_heat', None)


def validate_zone(zone):
    ports = sources(zone.signed_room_system_heat)
    if not ports:
        return
    if len({p.source_recipe_sha256 for p in ports}) != len(ports) or len({p.role for p in ports}) != 1:
        raise ValueError('Tepelné porty zóny vyžadují jedinečné zdroje a společnou roli výpočtu.')
    if any(p.physical_recipient_zone_id!=zone.id for p in ports) or len(zone.hours)!=9504 or zone.warmup_hours!=744:
        raise ValueError('Podepsaný tepelný port vyžaduje svou skutečnou zónu a její úplný normový kalendář.')
    for k,h in enumerate(zone.hours[744:]):
        date=datetime(2001,1,1)+timedelta(hours=k)
        if (h.month,h.hour_ending)!=(date.month,date.hour+1):
            raise ValueError('Podepsaný tepelný port nemá stejný úplný normový roční kalendář jako zóna.')
    if any(a.model_dump(mode='python')!=b.model_dump(mode='python') for a,b in zip(zone.hours[:744],zone.hours[-744:])):
        raise ValueError('Počátečních744hodin podepsaného tepla musí patřit opakování téhož prosince.')


def hour(zone,n):
    value = zone.signed_room_system_heat
    if value is None:
        return 0.,0.
    k=(n-744)%8760
    if isinstance(value,Port):
        return float(value.convective_w[k]),float(value.radiant_w[k])
    ports = value
    return (math.fsum(p.convective_w[k] for p in ports),
            math.fsum(p.radiant_w[k] for p in ports))


def _source_audit(port):
    return dict(method=port.method,source_recipe_sha256=port.source_recipe_sha256,
        source_result_sha256=port.source_result_sha256,
        convective_kwh=math.fsum(port.convective_w)/1000,
        radiant_kwh=math.fsum(port.radiant_w)/1000)


def audit(zones):
    result = {}
    for zone in zones:
        entries = [_source_audit(port) for port in sources(zone.signed_room_system_heat)]
        if not entries:
            continue
        row = entries[0] if len(entries)==1 else dict(
            method='source-owned-signed-room-system-heat-multiple-v1', sources=entries,
            convective_kwh=math.fsum(item['convective_kwh'] for item in entries),
            radiant_kwh=math.fsum(item['radiant_kwh'] for item in entries))
        result[zone.id] = dict(row,source_heat_is_not_HVAC_or_occupancy=True,
            opposite_producer_port_required=True,full_normative_method_accepted=False,can_issue=False)
    return result
