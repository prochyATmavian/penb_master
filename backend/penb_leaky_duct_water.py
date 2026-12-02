"""One achieved moisture step on actual leaky-duct/pressure air streams.

ISO room storage density and common M5 transported dry-air density remain
separate. The extract-AHU donor uses preceding room moisture while actual
room outflow uses this step's attained value; their explicit boundary term
closes the global water book without inventing water storage in the ducts.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_humidity_path as moisture
from . import penb_duct_pressure as pressure
from .penb_pressure_airflow import Envelope
from . import penb_leaky_duct_states as streams

METHOD='ISO52016-M5-leaky-duct-isolated-room-actual-water-v1'


class StorageRoom(Model):
    zone_id:str=Field(min_length=1,max_length=100)
    air_volume_m3:Annotated[Number,Field(gt=0,le=1e7)]
    volume_basis:Basis
    internal_water_kg_h:Annotated[Number,Field(ge=0,le=1e6)]
    internal_water_basis:Basis
    material_absorption:moisture.MaterialAbsorption
    minimum_relative_humidity_percent:Annotated[Number,Field(ge=0,le=100)]
    maximum_relative_humidity_percent:Annotated[Number,Field(ge=0,le=100)]
    humidity_control_basis:Basis
    envelope:Envelope

    @model_validator(mode='after')
    def source_volume(self):
        if self.minimum_relative_humidity_percent>self.maximum_relative_humidity_percent:
            raise ValueError('Minimální vlhkost nesmí překročit maximální.')
        if not math.isclose(self.air_volume_m3,self.envelope.air_volume_m3,rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('Vodní akumulace a tlakový okraj musí patřit stejnému skutečnému objemu místnosti.')
        return self


class Request(Model):
    method:Literal['ISO52016-M5-leaky-duct-isolated-room-actual-water-v1']
    source_basis:Basis
    air:streams.Request
    current_site_wind_m_s:Annotated[Number,Field(ge=0,le=100)]
    wind_basis:Basis
    pressure_isolated_rooms_without_other_known_flows_confirmed:Literal[True]
    isolation_basis:Basis
    moisture_storage_boundary:Literal['ISO52016_Table20_air_only_at_288_reference_density']
    rooms:list[StorageRoom]=Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def real_inventory(self):
        ids=[z.zone_id for z in self.rooms]
        if len(set(ids))!=len(ids)or set(ids)!=set(self.air.flow.physical_thermal_zone_ids):
            raise ValueError('Vodní a tlakový okraj musí právě jednou pokrýt místnosti skutečného potrubí.')
        return self


def calculate(value):
    r=Request.model_validate_json(value.model_dump_json())if isinstance(value,Request)else Request.model_validate(value)
    air=streams.calculate(r.air)
    if not air['physical_state_usable']:
        raise ValueError('Neuzavřený nebo fázově nepřípustný skutečný potrubní stav nesmí napájet vodní bilanci místností.')
    source_rooms={z.zone_id:z for z in r.air.rooms}
    p=pressure.calculate(pressure.Request(method=pressure.METHOD,source_basis=r.source_basis,flow=r.air.flow,
        current_outdoor_temperature_c=r.air.actual_outside_air.temperature_c,current_site_wind_m_s=r.current_site_wind_m_s,
        weather_basis=r.wind_basis,pressure_isolated_rooms_without_other_known_flows_confirmed=r.pressure_isolated_rooms_without_other_known_flows_confirmed,
        isolation_basis=r.isolation_basis,rooms=[pressure.Room(zone_id=z.zone_id,source_basis=z.volume_basis,
            current_air_temperature_c=source_rooms[z.zone_id].current_native_air_temperature_c,envelope=z.envelope)for z in r.rooms]))
    prows={z['zone_id']:z for z in p['rooms']};rho=p['reference_density_kg_m3']
    storage_rho=moisture._density(r.air.flow.site_altitude_m,288.)
    xs=r.air.actual_supply_duct_inlet.humidity_ratio_kg_kg;xe=r.air.actual_outside_air.humidity_ratio_kg_kg
    if (r.air.flow.actual_supply_duct_inlet_m3_h or air['duct_flow'].get('outside_extract_total_intake_m3_h',air['duct_flow']['outside_extract_duct_intake_m3_h'])
            or any(a['infiltration_mass_kg_h']for a in prows.values()))and xe>moisture.humidity_ratio(r.air.actual_outside_air.temperature_c,100.,101325.)+1e-12:
        raise ValueError('Skutečný venkovní zdroj je přesycený; vyžaduje vlastní fázový okraj místo neexistující vodní páry.')
    rows=[];requirements=[]
    for z in r.rooms:
        prior=source_rooms[z.zone_id];a=prows[z.zone_id]
        incoming=rho*a['known_supply_reference_m3_h']*xs+a['infiltration_mass_kg_h']*xe
        out_mass=math.fsum([rho*a['known_extract_reference_m3_h'],a['exfiltration_mass_kg_h']])
        capacity=storage_rho*z.air_volume_m3
        if not math.isfinite(capacity)or not capacity:
            raise ValueError('Nenulový skutečný objem potřebuje konečnou nenulovou vodní kapacitu vzduchu.')
        generated=z.internal_water_kg_h-z.material_absorption.water_kg_h
        rhs=math.fsum([capacity*prior.preceding_return_humidity_ratio_kg_kg,incoming,generated])
        if rhs<0.:raise ValueError('Předepsaná adsorpce by vytvořila záporné množství vody; nelze ji oříznout.')
        actual=rhs/(capacity+out_mass)
        if not math.isfinite(actual):raise ValueError('Skutečná vlhkost překročila konečný numerický rozsah; nelze vytvořit fiktivní kondenzát.')
        storage=capacity*(actual-prior.preceding_return_humidity_ratio_kg_kg)
        net=incoming-out_mass*actual
        error=math.fsum([storage,-net,-generated]);budget=256*math.ulp(max(1.,abs(storage),abs(net),abs(generated),abs(rhs)))
        if abs(error)>budget:raise ArithmeticError('Neuzavřená vodní akumulace skutečné místnosti s netěsným potrubím.')
        xmin=moisture.humidity_ratio(prior.current_native_air_temperature_c,z.minimum_relative_humidity_percent,101325.)
        xmax=moisture.humidity_ratio(prior.current_native_air_temperature_c,z.maximum_relative_humidity_percent,101325.)
        # Untreated need keeps precisely these physical flows but removes the
        # actual source's humidity treatment. It does not request fake airflow.
        untreated_incoming=(rho*a['known_supply_reference_m3_h']+a['infiltration_mass_kg_h'])*xe
        untreated_rhs=math.fsum([capacity*prior.preceding_return_humidity_ratio_kg_kg,untreated_incoming,generated])
        if untreated_rhs<0.:raise ValueError('Předepsaná adsorpce by v neupravovaném stavu vytvořila zápornou vodu; požadavek nelze oříznout.')
        need_add=max((capacity+out_mass)*xmin-untreated_rhs,0.)
        need_remove=max(untreated_rhs-(capacity+out_mass)*xmax,0.)
        partial=101325.*actual/(.622+actual);rh=100.*partial/moisture.saturation_pressure_pa(prior.current_native_air_temperature_c)
        if rh>100.+1e-9:requirements.append('actual_zone_condensation_method:'+z.zone_id)
        rows.append(dict(zone_id=z.zone_id,actual_humidity_ratio_kg_kg=actual,actual_relative_humidity_percent=rh,
            air_water_storage_coefficient_kg=capacity,storage_change_water_kg=storage,net_airborne_water_kg=net,
            internal_water_kg_h=z.internal_water_kg_h,material_absorption_water_kg_h=z.material_absorption.water_kg_h,
            incoming_air_water_kg_h=incoming,actual_outgoing_dry_air_mass_kg_h=out_mass,
            humidification_need_water_kg_h=need_add,dehumidification_need_water_kg_h=need_remove,
            below_minimum=actual<xmin-1e-12,above_maximum=actual>xmax+1e-12,
            water_balance_residual_kg=error,roundoff_budget_kg=budget,
            previous_return_boundary_water_kg_h=rho*a['known_extract_reference_m3_h']*(prior.preceding_return_humidity_ratio_kg_kg-actual)))
    actual_by_zone={z['zone_id']:z for z in rows}
    f=air['duct_flow'];q_sup=r.air.flow.actual_supply_duct_inlet_m3_h;q_eta=r.air.flow.actual_extract_duct_outlet_m3_h
    x_eta=air['selected_extract_outlet_humidity_ratio_kg_kg']
    # The physical all-outdoor AHU boundary includes actual outside leakage
    # intake and supply leakage back outside. It is not a second room gain.
    external=rho*math.fsum([q_sup*xe,-q_eta*x_eta if q_eta else 0.,
        f.get('outside_extract_total_intake_m3_h',f['outside_extract_duct_intake_m3_h'])*xe,-f.get('outside_supply_total_discharge_m3_h',f['outside_supply_duct_leak_m3_h'])*xs])
    external+=math.fsum(a['infiltration_mass_kg_h']*xe-a['exfiltration_mass_kg_h']*actual_by_zone[zid]['actual_humidity_ratio_kg_kg']for zid,a in prows.items())
    source_water=rho*q_sup*(xs-xe)
    generated=math.fsum(z.internal_water_kg_h-z.material_absorption.water_kg_h for z in r.rooms)
    lag=math.fsum(z['previous_return_boundary_water_kg_h']for z in rows)
    storage=math.fsum(z['storage_change_water_kg']for z in rows)
    error=math.fsum([storage,-external,-source_water,-generated,-lag])
    budget=256*len(rows)*math.ulp(max(1.,abs(storage),abs(external),abs(source_water),abs(generated),abs(lag)))
    if abs(error)>budget:raise ArithmeticError('Neuzavřená globální vodní bilance skutečného potrubí, místností a předchozího odvodu.')
    return dict(method=METHOD,input=r.model_dump(mode='json'),air_state=air,pressure=p,rooms=rows,
        room_storage_density_kg_m3=storage_rho,transport_reference_density_kg_m3=rho,
        total_storage_change_water_kg=storage,external_air_water_kg_h=external,
        actual_source_treatment_water_kg_h=source_water,internal_minus_adsorbed_water_kg_h=generated,
        previous_return_boundary_water_kg_h=lag,global_water_balance_residual_kg=error,global_roundoff_budget_kg=budget,
        requirements=requirements,duct_water_storage_invented=False,source_water_is_delivered_energy=False,
        actual_source_water_is_not_room_ideal_need=True,main_annual_integration_complete=False,
        full_normative_network_accepted=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),
        sources=['ISO52016-1 6.5.14 actual room moisture balance and Table20 air storage',
            'CSN EN16798-5-1:2020 Eq4a–9,18–20 explicit adiabatic dry-air mixing',
            'CSN EN16798-7:2021 isolated explicit envelope pressure solver'],
        scope='One attained all-outdoor hourly boundary, explicit no-wall-exchange ducts and source-owned isolated room pressure; returns actual room water, untreated need and explicit previous-return boundary. No claimed annual thermal/AHU source integration.',
        main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
