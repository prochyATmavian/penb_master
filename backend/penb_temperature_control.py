"""Explicit meaning of a profile's temperature, without changing physics.

The usual ISO52016-1 §6.5.3 operative temperature remains half air plus
half area-weighted mean radiant temperature. A documented air-temperature
requirement selects the air node for control only. No empirical offset is
applied to the profile or the reported physical temperatures.
"""
import hashlib
from pathlib import Path
from typing import Literal

from .models import Model
from .penb_normative import Basis


class TemperatureControl(Model):
    kind: Literal['operative', 'air']
    source_basis: Basis


def operator(operative, selection, air_node=0):
    """Return an independent control vector; never mutate the physical one."""
    result = operative.copy()
    if selection is not None and selection.kind == 'air':
        result[:] = 0.
        result[air_node] = 1.
    return result


def audit(selection):
    return dict(kind=selection.kind if selection else 'operative',
        source_basis=selection.source_basis.model_dump(mode='json') if selection else None,
        default_used=selection is None,
        physical_operative_definition='0.5*air+0.5*area_weighted_radiant',
        setpoint_offset_applied=False)


def heating_attainment(zone, hourly):
    """Compare the actual controlled variable, preserving both temperatures.

    EN15316's equivalent target is a change of the selected M2 setpoint;
    choosing air control cannot silently turn an operative shortfall into
    failure to attain that AIR target. No equivalent-temperature correction
    is applied a second time to the reported physical temperatures.
    """
    air=zone.temperature_control is not None and zone.temperature_control.kind=='air'
    key='air_temperature_c' if air else 'operative_temperature_c'
    rows=[]
    for i,(hour,native) in enumerate(zip(zone.hours[744:],hourly)):
        state=native['zones'][zone.id];attained=state[key]
        if hour.heating_enabled and attained<hour.heating_setpoint_c-1e-8:
            row=dict(hour_of_year=i+1,requested_temperature_c=hour.heating_setpoint_c,
                attained_operative_temperature_c=state['operative_temperature_c'],
                shortfall_k=hour.heating_setpoint_c-attained)
            if air:row.update(attained_air_temperature_c=attained,controlled_variable='air')
            rows.append(row)
    result=dict(hours=len(rows),maximum_shortfall_k=max((r['shortfall_k'] for r in rows),default=0.),
        hourly_shortfalls=rows,attained_operative_temperature_used=not air)
    if air:result['attained_air_temperature_used']=True
    return result


IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
