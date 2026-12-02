"""Signed active supply port for the native sensible solver, independent of it.

This port is not a passive-boundary model. It describes the attained result
of a freshly calculated active AHU. Its flow retains the native ventilation
conductance and replaces only the supply-temperature RHS; no room gain or
second recovered stream is introduced here.
"""
import hashlib,json,math
from datetime import datetime,timedelta
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_duct_native

YEAR,WARMUP=8760,744
Role=Literal['actual','classification','requirement']
Digest=Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
Temperature=Annotated[float,Field(strict=True,ge=-80,le=80)]
Flow=Annotated[float,Field(strict=True,ge=0,le=1e7)]


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def climate_signature(hours):
    return digest([[int(h.month),int(h.hour_ending),float(h.temperature_c)] for h in hours])


class ConvectiveHeatFeedback(Model):
    method:Literal['source-derived-signed-unit-M2-own-temperature-affine-feedback-v1']
    source_basis:Basis
    coefficient_w_k:list[Annotated[float,Field(strict=True,ge=0,le=1e12)]]=Field(min_length=YEAR,max_length=YEAR)
    reference_room_temperature_c:list[Temperature]=Field(min_length=YEAR,max_length=YEAR)


class DeviceSupply(Model):
    flow_m3_h: list[Flow] = Field(min_length=YEAR,max_length=YEAR)
    temperature_c: list[Temperature] = Field(min_length=YEAR,max_length=YEAR)


class BoundActiveSupply(Model):
    method: Literal['freshly-calculated-active-AHU-signed-supply-v1']
    source_basis: Basis
    thermal_iteration_basis: Basis
    role: Role
    zone_id: str=Field(min_length=1,max_length=100)
    climate_sha256: Digest
    source_profile_sha256: Digest
    upstream_result_sha256: Digest
    calendar: Literal['hourly_nonleap_local_standard_time_no_DST']
    warmup: Literal['repeat_final_744_hours_of_same_year']
    supply_temperature_c: list[Temperature]=Field(min_length=YEAR,max_length=YEAR)
    eligible_flow_m3_h: list[Flow]=Field(min_length=YEAR,max_length=YEAR)
    unrecovered_flow_m3_h: list[Flow]=Field(min_length=YEAR,max_length=YEAR)
    additional_room_convective_gain_w: list[Annotated[float,Field(strict=True,ge=-1e7,le=1e7)]]=Field(min_length=YEAR,max_length=YEAR)
    fan_energy_accounting: Literal['existing_ventilation_ledger_once']
    active_treatment: Literal[True]
    moisture_network_sha256:Digest | None=Field(default=None,exclude_if=lambda value:value is None)
    recirculated_flow_m3_h:list[Flow] | None=Field(default=None,min_length=YEAR,max_length=YEAR,exclude_if=lambda v:v is None)
    recirculation_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    recirculation_device_id:str | None=Field(default=None,min_length=1,max_length=100,exclude_if=lambda v:v is None)

    duct_pressure_airflow:penb_duct_native.Bound | None=Field(default=None,exclude_if=lambda v:v is None)
    convective_heat_feedback:ConvectiveHeatFeedback | None=Field(default=None,exclude_if=lambda v:v is None)
    device_supply:dict[str,DeviceSupply] | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def recirculation_source(self):
        if ((self.recirculated_flow_m3_h is not None)!=(self.recirculation_basis is not None)
                or (self.recirculated_flow_m3_h is not None)!=(self.recirculation_device_id is not None)):
            raise ValueError('Oběhový přívod potřebuje vlastní doložený průtok, zdroj a skutečné zařízení.')
        if self.recirculated_flow_m3_h is not None and any(a+b>1e7 for a,b in zip(self.eligible_flow_m3_h,self.recirculated_flow_m3_h)):
            raise ValueError('Skutečný celkový přívod překročil průtokový rozsah jednoho fyzického vzduchového portu.')
        if self.device_supply is not None:
            if self.duct_pressure_airflow is None or self.recirculated_flow_m3_h is not None:
                raise ValueError('Jednotlivé přívody náleží podrobnému tlakovému portu bez recirkulace.')
            for k,flow in enumerate(self.eligible_flow_m3_h):
                measured = math.fsum(d.flow_m3_h[k] for d in self.device_supply.values())
                sensible = math.fsum(d.flow_m3_h[k]*d.temperature_c[k] for d in self.device_supply.values())
                if (not math.isclose(measured,flow,rel_tol=1e-12,abs_tol=1e-9)
                        or not math.isclose(sensible,flow*self.supply_temperature_c[k],rel_tol=1e-12,abs_tol=1e-8)):
                    raise ValueError('Jednotlivé přívody neuzavírají průtok nebo citelný tepelný tok zóny.')
        return self


class GroundAirflowSeed(Model):
    role: Role
    source_profile_sha256: Digest
    total_flow_m3_h: list[Flow] = Field(min_length=YEAR,max_length=YEAR)


def ground_airflow_seed(profile, flow):
    return GroundAirflowSeed(role=profile.role,
        source_profile_sha256=digest(profile.model_dump(mode='json')),
        total_flow_m3_h=flow).model_dump(mode='json')


def background_airflow(zone, hour, n):
    seed = getattr(zone,'active_ground_airflow_seed',None)
    if seed is None:
        return hour.airflow_m3_h
    k=(n-WARMUP)%YEAR
    supply=zone.active_ahu_supply
    if supply is None:
        return seed.total_flow_m3_h[k]
    return supply.eligible_flow_m3_h[k]+supply.unrecovered_flow_m3_h[k]


def validate_zone(zone):
    profile=getattr(zone,'active_ahu_supply',None)
    seed = getattr(zone,'active_ground_airflow_seed',None)
    if seed is not None:
        packages = zone.ground_source_packages
        if (not packages or any(p.calculation_role!=seed.role for p in packages)
                or len(zone.hours)!=YEAR+WARMUP or zone.warmup_hours!=WARMUP):
            raise ValueError('Oddělený průtok VZT vyžaduje zemní podklady stejné role a celý roční kalendář.')
    if profile is None:return
    p=BoundActiveSupply.model_validate(profile.model_dump(mode='python'))
    if seed is not None and seed.role != p.role:
        raise ValueError('Zdrojový průtok a dosažený přívod VZT musí mít stejnou roli.')
    if p.zone_id!=zone.id:raise ValueError('Active AHU supply belongs to another thermal zone.')
    if len(zone.hours)!=YEAR+WARMUP or zone.warmup_hours!=WARMUP:
        raise ValueError('Active supply needs native9504 hours with744 repeated-year warmup.')
    if ((seed is None and (zone.ventilation_heat_recovery is not None or zone.reference_ventilation_recovery is not None
            or zone.ventilation_supply_profile is not None or zone.passive_balanced_heat_recovery is not None))
            or zone.pressure_infiltration is not None and p.moisture_network_sha256 is None):
        raise ValueError('An active supply replaces the mechanical/passive recovery port; it cannot be counted twice.')
    if p.duct_pressure_airflow is not None:
        penb_duct_native.validate(zone,p)
    annual=zone.hours[WARMUP:]
    if climate_signature(annual)!=p.climate_sha256:
        raise ValueError('Active supply must bind the exact current outdoor temperature and ordered hourly clock.')
    for n,h in enumerate(zone.hours):
        k=(n-WARMUP)%YEAR;a=annual[k]
        date=datetime(2001,1,1)+timedelta(hours=k)
        if (a.month,a.hour_ending)!=(date.month,date.hour+1):
            raise ValueError('Active supply requires an exact nonleap standard-time annual clock.')
        if (h.month,h.hour_ending,h.temperature_c)!=(a.month,a.hour_ending,a.temperature_c):
            raise ValueError('Active supply warmup must repeat the final744 hours of its own annual climate.')
        if seed is None and (h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h):
            raise ValueError('Active supply cannot coexist with another mechanical/recovered hourly flow.')
        if seed is None and not math.isclose(h.airflow_m3_h,p.eligible_flow_m3_h[k]+p.unrecovered_flow_m3_h[k],rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('Active supply must preserve total native airflow and separately unrecovered infiltration.')


def validate_case(case):
    if not any(getattr(z,'active_ahu_supply',None) is not None for z in case.zones):return
    if case.directed_airflow is not None or any(z.pressure_infiltration is not None for z in case.zones)or any(link.flow_m3_h for link in getattr(case,'air_links',[])):
        from .penb_active_moisture_network import topology_sha
        expected=topology_sha(case)
        if any(z.active_ahu_supply.moisture_network_sha256!=expected for z in case.zones if z.active_ahu_supply is not None):
            raise ValueError('Interzone air transfer needs an explicit moisture network bound to the same actual sensible topology.')
    for z in case.zones:validate_zone(z)


def forcing(zone,hour,n):
    p=getattr(zone,'active_ahu_supply',None)
    if p is None:return 0.
    k=(n-WARMUP)%YEAR
    feedback=0. if p.convective_heat_feedback is None else p.convective_heat_feedback.coefficient_w_k[k]*p.convective_heat_feedback.reference_room_temperature_c[k]
    if p.recirculated_flow_m3_h is not None:
        return (total_supply_flow(p,k)*zone.air_capacity_wh_m3k*(p.supply_temperature_c[k]-hour.temperature_c)
            +p.additional_room_convective_gain_w[k]+feedback)
    return (p.eligible_flow_m3_h[k]*zone.air_capacity_wh_m3k*(p.supply_temperature_c[k]-hour.temperature_c)
        +p.additional_room_convective_gain_w[k]+feedback)


def total_supply_flow(p,k):
    return p.eligible_flow_m3_h[k] if p.recirculated_flow_m3_h is None else p.eligible_flow_m3_h[k]+p.recirculated_flow_m3_h[k]


def convective_feedback_conductance(zone,n):
    p=getattr(zone,'active_ahu_supply',None)
    return 0. if p is None or p.convective_heat_feedback is None else p.convective_heat_feedback.coefficient_w_k[(n-WARMUP)%YEAR]


def recirculation_conductance(zone,n):
    p=zone.active_ahu_supply
    return p.recirculated_flow_m3_h[(n-WARMUP)%YEAR]*zone.air_capacity_wh_m3k


def audit_rows(zones):
    return {z.id:dict(method=z.active_ahu_supply.method,role=z.active_ahu_supply.role,
        source_profile_sha256=z.active_ahu_supply.source_profile_sha256,
        upstream_result_sha256=z.active_ahu_supply.upstream_result_sha256,
        **(dict(moisture_network_sha256=z.active_ahu_supply.moisture_network_sha256)
            if z.active_ahu_supply.moisture_network_sha256 is not None else {}),
        climate_sha256=z.active_ahu_supply.climate_sha256,
        **(dict(recirculation=dict(physical_device_id=z.active_ahu_supply.recirculation_device_id,
            source_basis=z.active_ahu_supply.recirculation_basis.model_dump(mode='json'),
            signed_supply_forcing_kwh=0.,net_room_heat_kwh=0.,outdoor_airflow_increased=False))
            if z.active_ahu_supply.recirculated_flow_m3_h is not None else {}),
        signed_convective_ventilation_forcing=True,forcing_is_internal_gain=False,
        physical_airflow_preserved=True,fan_energy_owner='existing_ventilation_ledger_once',
        hours=0,signed_supply_forcing_kwh=0.,eligible_ventilation_net_heat_kwh=0.,
        direct_room_convective_heat_kwh=0.,total_active_forcing_kwh=0.,unrecovered_ventilation_net_heat_kwh=0.,can_issue=False)
        for z in zones if getattr(z,'active_ahu_supply',None) is not None}


def accumulate(audit,zone,hour,n,current_air_c):
    p=zone.active_ahu_supply;k=(n-WARMUP)%YEAR
    audit['hours']+=1
    audit['signed_supply_forcing_kwh']+=p.eligible_flow_m3_h[k]*zone.air_capacity_wh_m3k*(p.supply_temperature_c[k]-hour.temperature_c)/1000
    feedback=convective_feedback_conductance(zone,n)
    audit['total_active_forcing_kwh']+=(forcing(zone,hour,n)-feedback*current_air_c)/1000
    audit['eligible_ventilation_net_heat_kwh']+=p.eligible_flow_m3_h[k]*zone.air_capacity_wh_m3k*(p.supply_temperature_c[k]-current_air_c)/1000
    direct=p.additional_room_convective_gain_w[k]
    if p.convective_heat_feedback is not None:direct-=feedback*(current_air_c-p.convective_heat_feedback.reference_room_temperature_c[k])
    audit['direct_room_convective_heat_kwh']+=direct/1000
    audit['unrecovered_ventilation_net_heat_kwh']+=p.unrecovered_flow_m3_h[k]*zone.air_capacity_wh_m3k*(hour.temperature_c-current_air_c)/1000
    if p.recirculated_flow_m3_h is not None:
        audit['recirculation']['signed_supply_forcing_kwh']+=p.recirculated_flow_m3_h[k]*zone.air_capacity_wh_m3k*(p.supply_temperature_c[k]-hour.temperature_c)/1000
        audit['recirculation']['net_room_heat_kwh']+=p.recirculated_flow_m3_h[k]*zone.air_capacity_wh_m3k*(p.supply_temperature_c[k]-current_air_c)/1000
