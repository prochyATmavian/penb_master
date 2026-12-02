"""Explicit final EN15316-3 DHW circulation, off periods and dead legs.

Equations 7–10, 16, 18 and declared actual pump electricity. Off-period
mean water temperature is a required sourced input, not an invented decay
model. No automatic pipe lengths, tapping counts, EEI or national defaults.
"""
import hashlib
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_distribution as d

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()+d.IMPLEMENTATION_SHA256.encode()).hexdigest()


class Cooldown(Model):
    method:Literal['EN15316-3:2017-11-14']
    source_basis:Basis
    initial_water_c:float|list[float]
    hours_since_tap:float|list[float]
    water_volume_m3:float=Field(gt=0,le=100)
    pipe_heat_capacity_j_k:float=Field(ge=0,le=1e9)

    @model_validator(mode='after')
    def valid(self):
        d.valid_series(self.initial_water_c,0,110);d.valid_series(self.hours_since_tap,0,8760)
        return self


def cooldown_temperatures(start, ambient, hours, *, conductance_w_k, capacity_j_k):
    if np.any(start<ambient):
        raise ValueError('Vychladnutí TV vyžaduje počáteční vodu nejméně o teplotě okolí.')
    exponent=conductance_w_k*hours*3600/capacity_j_k
    end=ambient+(start-ambient)*np.exp(-exponent)
    return end,exponent


def cooldown(c,ambient,*,linear_w_mk,length_m,density_kg_m3,cp_kwh_kgk,n):
    start=d.series(c.initial_water_c,n);hours=d.series(c.hours_since_tap,n)
    capacity=c.water_volume_m3*density_kg_m3*cp_kwh_kgk*3.6e6+c.pipe_heat_capacity_j_k
    end,exponent=cooldown_temperatures(start,ambient,hours,conductance_w_k=linear_w_mk*length_m,capacity_j_k=capacity)
    return (start+end)/2,dict(method=c.method,source_basis=c.source_basis.model_dump(mode='json'),
        thermal_capacity_j_k=capacity,maximum_exponent=float(exponent.max()),
        mean_method='Arithmetic endpoint mean, equation14, not an exact exponential integral',
        end_temperature_c=end.tolist(),mean_temperature_c=((start+end)/2).tolist(),
        time_basis='Explicit known elapsed time since tap, not an inferred tapping schedule')


class Circulation(d.Pipe):
    operating_hours:float|list[float]
    mean_water_c:float|list[float]
    off_mean_water_c:float|list[float]|None=None
    cooldown:Cooldown|None=None
    heat_source:Literal['generator','electric_trace']='generator'

    @model_validator(mode='after')
    def schedule(self):
        d.valid_series(self.operating_hours,0,1);d.valid_series(self.mean_water_c,0,110)
        if self.off_mean_water_c is not None:d.valid_series(self.off_mean_water_c,0,110)
        if self.cooldown is not None and self.off_mean_water_c is not None:raise ValueError('Střední teplota mimo provoz je buď doložená, nebo vypočtená, nikoli obě současně.')
        if self.heat_source=='electric_trace' and (np.any(np.asarray(self.operating_hours)!=1) or self.cooldown is not None or self.off_mean_water_c is not None):raise ValueError('Podporovaný doprovodný ohřev udržuje deklarovanou teplotu celou hodinu; odstávky vyžadují jiné řízení.')
        if np.any(np.asarray(self.operating_hours)<1) and self.off_mean_water_c is None and self.cooldown is None:
            raise ValueError('Při přerušované cirkulaci je nutná doložená střední teplota vody mimo provoz; vychladnutí se nesmí vynechat.')
        return self


class Stub(Model):
    id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    length_m:float=Field(gt=0,le=1e5)
    water_volume_m3:float=Field(gt=0,le=100)
    taps_per_hour:float|list[float]
    ambient_zone_id:str|None=None
    ambient_c:float|list[float]|None=None
    recoverable_fraction:float=Field(ge=0,le=1)

    @model_validator(mode='after')
    def inputs(self):
        d.valid_series(self.taps_per_hour,0,1e5)
        if (self.ambient_zone_id is None)==(self.ambient_c is None):raise ValueError('Slepá větev vyžaduje právě jednu okolní hranici.')
        if self.ambient_c is not None:d.valid_series(self.ambient_c,-50,100)
        if self.recoverable_fraction and self.ambient_zone_id is None:raise ValueError('Vratné teplo slepé větve vyžaduje konkrétní přijímající zónu.')
        return self


class ActualPump(Model):
    source_basis:Basis
    electrical_power_w:float|list[float]
    operating_hours:float|list[float]
    hydraulic_power_w:float|list[float]|None=None
    hydraulic_balancing:Literal['balanced','unbalanced']|None=None
    to_water_fraction:float=Field(ge=0,le=1)
    to_room_fraction:float=Field(ge=0,le=1)
    room_zone_id:str|None=None

    @model_validator(mode='after')
    def inputs(self):
        d.valid_series(self.electrical_power_w,0,1e7);d.valid_series(self.operating_hours,0,1)
        if self.hydraulic_power_w is not None:
            d.valid_series(self.hydraulic_power_w,0,1e7)
            if np.any(np.asarray(self.hydraulic_power_w)>np.asarray(self.electrical_power_w)+1e-9):
                raise ValueError('Hydraulický výkon čerpadla TV nesmí převyšovat jeho elektrický příkon.')
        if self.to_water_fraction+self.to_room_fraction>1+1e-12:raise ValueError('Teplo čerpadla převyšuje jeho elektrický vstup.')
        if self.to_room_fraction and self.room_zone_id is None:raise ValueError('Vratné teplo čerpadla vyžaduje konkrétní zónu.')
        return self


class Distribution(Model):
    method:Literal['EN-15316-3:2017-explicit-dhw-distribution']
    source_basis:Basis
    hot_water_c:float=Field(ge=10,le=90)
    specific_heat_kwh_kgk:float=Field(gt=0,le=.01)
    water_density_kg_m3:float=Field(gt=0,le=2000)
    circulation:list[Circulation]=Field(default_factory=list,max_length=200)
    stubs:list[Stub]=Field(default_factory=list,max_length=200)
    pump:ActualPump|None=None

    @model_validator(mode='after')
    def complete(self):
        if not self.circulation and not self.stubs:raise ValueError('Chybí skutečné úseky rozvodu TV.')
        ids=[p.id for p in [*self.circulation,*self.stubs]]
        if len(set(ids))!=len(ids):raise ValueError('Úseky TV musí mít jedinečná ID a nesmějí být započtené jako cirkulace i slepá větev.')
        for p in self.circulation:
            for values in [p.mean_water_c,p.off_mean_water_c]:
                if values is not None and np.any(np.asarray(values)>self.hot_water_c):raise ValueError('Teplota cirkulace překračuje zadanou teplotu teplé vody.')
        if self.pump and not self.circulation:raise ValueError('Čerpadlo cirkulace vyžaduje cirkulační úsek.')
        return self


class Hour(Model):
    distribution:Distribution
    downstream_heat_kwh:float=Field(ge=0,le=1e8)
    zone_air_c:dict[str,float]=Field(default_factory=dict,max_length=20)


def evaluate(c,downstream,zone_air):
    downstream=np.asarray(downstream,dtype=float);n=len(downstream)
    if downstream.ndim!=1 or not n or not np.isfinite(downstream).all() or np.any(downstream<0):raise ValueError('Neplatný požadavek za rozvodem TV.')
    recover={};rows=[];active=np.zeros(n);off=np.zeros(n);stubs=np.zeros(n);trace=np.zeros(n)
    def ambient(p):
        if p.ambient_zone_id is not None:
            if p.ambient_zone_id not in zone_air:raise ValueError('Rozvod TV odkazuje na neznámou okolní tepelnou zónu.')
            values=d.series(zone_air[p.ambient_zone_id],n)
        else:values=d.series(p.ambient_c,n)
        if not np.isfinite(values).all() or np.any((values<-50)|(values>100)):raise ValueError('Neplatná okolní teplota TV.')
        return values
    def record(p,values):
        if p.recoverable_fraction:
            recover.setdefault(p.ambient_zone_id,np.zeros(n));recover[p.ambient_zone_id]+=values*p.recoverable_fraction
    for p in c.circulation:
        a=ambient(p);t=d.series(p.operating_hours,n);mean=d.series(p.mean_water_c,n)
        idle=d.series(p.off_mean_water_c,n) if p.off_mean_water_c is not None else mean
        decay=None
        if p.cooldown is not None:
            idle,decay=cooldown(p.cooldown,a,linear_w_mk=p.linear_transmittance_w_mk,length_m=p.length_m+p.equivalent_length_m,
                density_kg_m3=c.water_density_kg_m3,cp_kwh_kgk=c.specific_heat_kwh_kgk,n=n)
            if np.any(d.series(p.cooldown.initial_water_c,n)>c.hot_water_c):raise ValueError('Počáteční teplota vychladnutí překračuje teplotu TV.')
        if np.any((t>0)&(mean<a)) or np.any((t<1)&(idle<a)):raise ValueError('TV větev nepodporuje vodu chladnější než okolí.')
        coefficient=p.linear_transmittance_w_mk*(p.length_m+p.equivalent_length_m)/1000
        on=coefficient*(mean-a)*t;rest=coefficient*(idle-a)*(1-t)
        active+=on;off+=rest;record(p,on+rest)
        if p.heat_source=='electric_trace':trace+=on+rest
        rows.append(dict(id=p.id,kind='circulation',length_m=p.length_m,equivalent_length_m=p.equivalent_length_m,
            linear_transmittance_w_mk=p.linear_transmittance_w_mk,active_loss_kwh=float(on.sum()),off_loss_kwh=float(rest.sum()),
            geometry_calculation=d.penb_pipe.calculate(p.geometry) if p.geometry else None,ambient_zone_id=p.ambient_zone_id,
            heat_source=p.heat_source,cooldown=decay))
    for p in c.stubs:
        a=ambient(p)
        if np.any(a>c.hot_water_c):raise ValueError('TV ve slepé větvi je chladnější než její okolí.')
        value=p.water_volume_m3*c.water_density_kg_m3*c.specific_heat_kwh_kgk*(c.hot_water_c-a)*d.series(p.taps_per_hour,n)
        stubs+=value;record(p,value)
        rows.append(dict(id=p.id,kind='stub',length_m=p.length_m,water_volume_m3=p.water_volume_m3,
            stub_loss_kwh=float(value.sum()),ambient_zone_id=p.ambient_zone_id))
    aux=np.zeros(n);water=np.zeros(n);pump_room=np.zeros(n)
    if c.pump:
        p=c.pump;aux=d.series(p.electrical_power_w,n)*d.series(p.operating_hours,n)/1000
        water=aux*p.to_water_fraction;pump_room=aux*p.to_room_fraction
        if p.to_room_fraction:
            if p.room_zone_id not in zone_air:raise ValueError('Čerpadlo TV odkazuje na neznámou přijímající zónu.')
            recover.setdefault(p.room_zone_id,np.zeros(n));recover[p.room_zone_id]+=pump_room
    pump_electricity=float(aux.sum())
    hydraulic=(float((d.series(c.pump.hydraulic_power_w,n)*d.series(c.pump.operating_hours,n)/1000).sum())
        if c.pump is not None and c.pump.hydraulic_power_w is not None else None)
    quality=dict(source_locator='ČSN EN 15316-3:2018 §7; actual pump input option §6.4.5',
        pump_electricity_kwh=pump_electricity,hydraulic_energy_kwh=hydraulic,
        pump_energy_effort_factor=pump_electricity/hydraulic if hydraulic else None,
        effort_factor_undefined_reason=None if hydraulic else 'no_pump' if c.pump is None else 'hydraulic_power_not_documented' if hydraulic is None else 'zero_hydraulic_energy',
        hydraulic_balancing=(c.pump.hydraulic_balancing or 'not_documented') if c.pump else 'not_applicable',
        mean_partial_load_fraction=None,mean_partial_load_basis='Not a heating/cooling mass-flow method; DHW uses declared actual pump power and operation.',
        electric_trace_excluded_from_pump_effort=True,
        declared_heat_allocation_is_normative_default=False,
        supplied_czech_source_review=d.penb_pipe.source_review(),full_method_verified=False)
    aux+=trace;water+=trace
    loss=active+off+stubs;generator=downstream+loss-water
    if np.any(generator<-1e-12):raise ValueError('Teplo čerpadla TV převyšuje potřebu; přebytek vyžaduje samostatnou akumulaci nebo řízení.')
    room=sum(recover.values(),np.zeros(n));unrecoverable=loss+aux-water-room
    error=generator+aux-downstream-room-unrecoverable
    maximum=float(np.max(abs(error)))
    if maximum>1e-8 or np.any(unrecoverable<-1e-10):raise ArithmeticError('Neuzavřená bilance rozvodu TV.')
    return dict(method=c.method,series=dict(downstream_heat_kwh=downstream,circulation_active_loss_kwh=active,
        circulation_off_loss_kwh=off,stub_loss_kwh=stubs,pipe_loss_kwh=loss,auxiliary_electricity_kwh=aux,electric_trace_kwh=trace,
        auxiliary_to_water_kwh=water,recoverable_auxiliary_kwh=pump_room,recoverable_to_room_kwh=room,
        unrecoverable_kwh=unrecoverable,generator_required_kwh=generator),recoverable=recover,pipes=rows,
        maximum_balance_error_kwh=maximum,aggregate_pipe_parameters_used=False,international_equations_reviewed=True,
        source_basis=c.source_basis.model_dump(mode='json'),reviewed_source=d.penb_pipe.SOURCE,
        reviewed_locators='EN15316-3:2017 §6.4.3 (7–16), §6.4.6 (31), §6.4.4 (18), actual pump option §6.4.5, §6.4.7',
        unimplemented_methods=['inferred tapping schedule','EEI pump estimation','Czech national table choices','intermittent electric-trace control'],
        final_en15316_3_validated=False,can_issue=False,implementation_sha256=IMPLEMENTATION_SHA256,
        quality_control=quality)


def calculate(h:Hour):
    r=evaluate(h.distribution,[h.downstream_heat_kwh],h.zone_air_c)
    return dict(**{k:v for k,v in r.items() if k not in ['series','recoverable']},
        **{k:float(v[0]) for k,v in r['series'].items()},recovery_by_zone_kwh={z:float(v[0]) for z,v in r['recoverable'].items()})
