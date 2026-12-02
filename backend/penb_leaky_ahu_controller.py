"""Common supply-humidity request from actual unbalanced room/pressure flows.

This inverts the same implicit water balance as leaky_duct_water. It neither
uses a balanced-flow shortcut nor predicts additional source capacity or
selects a critical room without a source. Room request feasibility is not
the attained phase/product feasibility of the downstream actual unit.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator,field_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_humidity_path as moisture
from . import penb_duct_leakage_flow as ducts
from . import penb_duct_pressure as pressure
from . import penb_leaky_duct_states as states
from . import penb_leaky_duct_water as water

METHOD='M5-leaky-duct-common-actual-room-humidity-request-v1'


class Room(Model):
    state:states.Room
    storage:water.StorageRoom

    @model_validator(mode='after')
    def one_room(self):
        if self.state.zone_id!=self.storage.zone_id:
            raise ValueError('Aktuální teplota, předchozí voda a akumulace musí patřit stejné skutečné místnosti.')
        return self


class Request(Model):
    method:Literal['M5-leaky-duct-common-actual-room-humidity-request-v1']
    source_basis:Basis
    flow:ducts.Request
    actual_outdoor_air:moisture.AirState
    weather_basis:Basis
    current_site_wind_m_s:Annotated[Number,Field(ge=0,le=100)]
    pressure_isolated_rooms_without_other_known_flows_confirmed:Literal[True]
    isolation_basis:Basis
    rooms:list[Room]=Field(min_length=1,max_length=100)
    control:Literal['intersection_of_served_room_supply_limits','source_selected_critical_room','no_room_humidity_control']
    critical_room_id:str | None=Field(default=None,min_length=1,max_length=100)
    control_basis:Basis

    @field_validator('actual_outdoor_air',mode='before')
    @classmethod
    def real_weather_numbers(cls,value):
        raw=value.model_dump()if isinstance(value,moisture.AirState)else value
        if isinstance(raw,dict)and any(isinstance(v,bool)for v in raw.values()):
            raise ValueError('Skutečný venkovní stav potřebuje číselné operandy, nikoli booleovský příznak.')
        return value

    @model_validator(mode='after')
    def source_inventory(self):
        ids=[z.state.zone_id for z in self.rooms]
        if len(set(ids))!=len(ids)or set(ids)!=set(self.flow.physical_thermal_zone_ids):
            raise ValueError('Společný regulátor musí pokrýt právě skutečné pokojové a potrubní identity.')
        if self.control=='source_selected_critical_room':
            if self.critical_room_id not in ids:raise ValueError('Kritická místnost musí mít skutečnou doloženou identitu.')
        elif self.critical_room_id is not None:
            raise ValueError('Tato regulace nesmí mít skrytě zvolenou kritickou místnost.')
        return self


def calculate(value):
    r=Request.model_validate_json(value.model_dump_json())if isinstance(value,Request)else Request.model_validate(value)
    p=pressure.calculate(pressure.Request(method=pressure.METHOD,source_basis=r.source_basis,flow=r.flow,
        current_outdoor_temperature_c=r.actual_outdoor_air.temperature_c,current_site_wind_m_s=r.current_site_wind_m_s,
        weather_basis=r.weather_basis,pressure_isolated_rooms_without_other_known_flows_confirmed=r.pressure_isolated_rooms_without_other_known_flows_confirmed,
        isolation_basis=r.isolation_basis,rooms=[pressure.Room(zone_id=z.state.zone_id,source_basis=z.state.current_temperature_basis,
            current_air_temperature_c=z.state.current_native_air_temperature_c,envelope=z.storage.envelope)for z in r.rooms]))
    rho=p['reference_density_kg_m3'];rs=moisture._density(r.flow.site_altitude_m,288.);xe=r.actual_outdoor_air.humidity_ratio_kg_kg
    if (r.flow.actual_supply_duct_inlet_m3_h or p['duct_flow']['outside_extract_duct_intake_m3_h']or any(z['infiltration_mass_kg_h']for z in p['rooms']))and xe>moisture.humidity_ratio(r.actual_outdoor_air.temperature_c,100.,101325.)+1e-12:
        raise ValueError('Přesycený skutečný venkovní vstup potřebuje vlastní fázový okraj.')
    pressures={z['zone_id']:z for z in p['rooms']};rows=[];intervals={}
    for room in r.rooms:
        s=room.state;z=room.storage;pr=pressures[s.zone_id]
        cap=rs*z.air_volume_m3;sup=rho*pr['known_supply_reference_m3_h']
        out=math.fsum([rho*pr['known_extract_reference_m3_h'],pr['exfiltration_mass_kg_h']])
        nonmechanical=math.fsum([cap*s.preceding_return_humidity_ratio_kg_kg,pr['infiltration_mass_kg_h']*xe,
            z.internal_water_kg_h,-z.material_absorption.water_kg_h])
        if cap==0. or not math.isfinite(cap):raise ValueError('Skutečný pokojový objem potřebuje konečnou nenulovou vodní kapacitu.')
        denominator=cap+out
        xmin=moisture.humidity_ratio(s.current_native_air_temperature_c,z.minimum_relative_humidity_percent,101325.)
        xmax=moisture.humidity_ratio(s.current_native_air_temperature_c,z.maximum_relative_humidity_percent,101325.)
        if nonmechanical+sup*xe<0.:raise ValueError('Předepsaná adsorpce vytváří záporný neupravovaný stav vody.')
        low=(denominator*xmin-nonmechanical)/sup if sup else None
        high=(denominator*xmax-nonmechanical)/sup if sup else None
        if low is not None and not all(math.isfinite(v)for v in [low,high]):raise ValueError('Požadavek přívodní vlhkosti je mimo konečný numerický rozsah.')
        if sup:intervals[s.zone_id]=(max(0.,low),min(.5,high))
        no_supply_actual=nonmechanical/denominator if not sup else None
        if no_supply_actual is not None and not math.isfinite(no_supply_actual):
            raise ValueError('Skutečná vlhkost bez přívodu je mimo konečný numerický rozsah.')
        rows.append(dict(zone_id=s.zone_id,actual_supply_dry_air_mass_kg_h=sup,actual_outgoing_dry_air_mass_kg_h=out,
            air_water_storage_coefficient_kg=cap,non_supply_water_rhs_kg=nonmechanical,
            minimum_room_humidity_ratio_kg_kg=xmin,maximum_room_humidity_ratio_kg_kg=xmax,
            raw_minimum_supply_humidity_ratio_kg_kg=low,raw_maximum_supply_humidity_ratio_kg_kg=high,
            no_supply_actual_humidity_ratio_kg_kg=no_supply_actual,
            target_needs_another_actuator_without_supply=(not sup and (no_supply_actual<xmin-1e-12 or no_supply_actual>xmax+1e-12))))
    reasons=[]
    if r.control=='no_room_humidity_control':
        chosen={};low=0.;high=.5
    elif r.control=='source_selected_critical_room':
        if r.critical_room_id in intervals:
            chosen={r.critical_room_id:intervals[r.critical_room_id]};low,high=chosen[r.critical_room_id]
        else:
            chosen={};low=None;high=None;reasons.append('source_critical_room_has_no_actual_supply_actuator')
    elif intervals:
        chosen=intervals;low=max(v[0]for v in chosen.values());high=min(v[1]for v in chosen.values())
    else:
        chosen={};low=None;high=None;reasons.append('no_actual_room_supply_actuator_for_common_humidity_control')
    if low is not None and low>high:reasons.append('source_room_supply_humidity_intervals_conflict')
    if low is not None and (low>.5 or high<0.):reasons.append('source_room_supply_humidity_request_outside_physical_ratio_domain')
    # A missing control is not silently substituted with another real room.
    # Zero-supply rooms retain their individual unserved targets separately.
    return dict(method=METHOD,input=r.model_dump(mode='json'),pressure=p,rooms=rows,
        selected_room_ids=list(chosen),required_minimum_supply_humidity_ratio_kg_kg=low,
        required_maximum_supply_humidity_ratio_kg_kg=high,requirements=reasons,
        room_supply_request_interval_usable=not reasons,
        target_not_addressable_room_ids=[z['zone_id']for z in rows if z['target_needs_another_actuator_without_supply']],
        actual_achieved_unit_capacity_or_phase_inferred=False,critical_room_inferred=False,
        no_control_is_an_explicit_source_selection=r.control=='no_room_humidity_control',
        annual_main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
