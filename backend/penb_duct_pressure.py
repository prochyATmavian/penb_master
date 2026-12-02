"""Compose actual M5 duct leakage with existing EN16798-7 room pressures.

This component has explicitly pressure-isolated rooms and supplied operating
AHU flows. It neither inserts guessed makeup air nor changes an envelope's
leakage, fan operating point, thermal state or the main annual calculation.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_humidity_path import _density
from . import penb_duct_leakage_flow as ducts
from . import penb_pressure_airflow as pressure

METHOD='EN16798-M5-detailed-duct-and-isolated-room-pressure-v1'


class Room(Model):
    zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    current_air_temperature_c:Annotated[Number,Field(ge=-80,le=80)]
    envelope:pressure.Envelope


class Request(Model):
    method:Literal['EN16798-M5-detailed-duct-and-isolated-room-pressure-v1']
    source_basis:Basis
    flow:ducts.Request
    current_outdoor_temperature_c:Annotated[Number,Field(ge=-80,le=80)]
    current_site_wind_m_s:Annotated[Number,Field(ge=0,le=100)]
    weather_basis:Basis
    pressure_isolated_rooms_without_other_known_flows_confirmed:Literal[True]
    isolation_basis:Basis
    rooms:list[Room]=Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def physical_inventory(self):
        ids=[r.zone_id for r in self.rooms]
        if len(set(ids))!=len(ids)or set(ids)!=set(self.flow.physical_thermal_zone_ids):
            raise ValueError('Tlakové okraje musí právě jednou pokrýt skutečné tepelné zóny potrubí.')
        rho=_density(self.flow.site_altitude_m,293.)
        for room in self.rooms:
            altitude=room.envelope.altitude_density
            if (altitude is None and self.flow.site_altitude_m!=0.)or(altitude is not None and altitude.altitude_m!=self.flow.site_altitude_m):
                raise ValueError('Potrubí a tlakový okraj musí používat shodnou výšku a referenční hustotu, nikoli smíchat místní objemy.')
            if not math.isclose(pressure.reference_density(room.envelope),rho,rel_tol=0.,abs_tol=1e-12):
                raise ValueError('Neshodná referenční hustota známých potrubních a tlakových průtoků.')
        return self


def calculate(value):
    r=Request.model_validate_json(value.model_dump_json())if isinstance(value,Request)else Request.model_validate(value)
    flow=ducts.calculate(r.flow);rho=flow['reference_density_kg_m3'];rows=[]
    for room in r.rooms:
        source=flow['rooms'][room.zone_id]
        supply=math.fsum([source['terminal_supply_m3_h'],source['supply_leak_into_room_m3_h']])
        extract=math.fsum([source['terminal_extract_m3_h'],source['extract_leak_from_room_m3_h']])
        actual=pressure.solver(room.envelope)(pressure.Hour(outdoor_c=r.current_outdoor_temperature_c,
            indoor_c=room.current_air_temperature_c,site_wind_m_s=r.current_site_wind_m_s,
            other_supply_reference_m3_h=supply,other_extract_reference_m3_h=extract))
        signed_error=math.fsum([rho*supply,-rho*extract,actual['infiltration_mass_kg_h'],-actual['exfiltration_mass_kg_h']])
        if abs(signed_error)>1e-7:raise ArithmeticError('Neuzavřená hmotnostní bilance skutečné místnosti a jejích netěsností.')
        rows.append(dict(zone_id=room.zone_id,known_supply_reference_m3_h=supply,known_extract_reference_m3_h=extract,
            **actual,complete_room_mass_balance_error_kg_h=signed_error))
    total_error=math.fsum(row['complete_room_mass_balance_error_kg_h']for row in rows)
    return dict(method=METHOD,input=r.model_dump(mode='json'),duct_flow=flow,rooms=rows,
        reference_density_kg_m3=rho,total_room_mass_balance_error_kg_h=total_error,
        actual_mass_is_not_outdoor_or_room_volume=True,makeup_air_guessed=False,
        existing_EN16798_7_pressure_solver_used=True,main_native_thermal_feedback_integrated=False,
        thermal_water_or_fan_energy_added=False,full_normative_network_accepted=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),
        sources=['CSN EN16798-5-1:2020 (511613) Eq4a–9','CSN EN16798-7:2021 (513771) pressure.solver'],
        scope='Supplied actual duct operating flow and explicit independently pressure-isolated thermal rooms, current achieved room temperatures and source wind; not an interzone pressure network or annual main integration.',
        main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
