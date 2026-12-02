"""Explicit heating circuit with selected final EN15316-3 equation review.

Pipe geometry, emitter flow, declared/actual pump data and auxiliary heat
allocation are separate. No inferred lengths, pump class, national tables
or thermal inertia. Historical draft comparisons remain opt-in evidence,
never final-edition normative acceptance; DHW has a separate module.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_pipe

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()+penb_pipe.IMPLEMENTATION_SHA256.encode()).hexdigest()
METHOD='water-heating-distribution-explicit-1'


def series(value,n):
    a=np.asarray(value,dtype=float)
    if a.ndim==0:return np.full(n,float(a))
    if a.shape!=(n,):raise ValueError('Hodinová řada rozvodu neodpovídá počtu vypočtených hodin.')
    return a


def valid_series(value,low,high):
    if isinstance(value,list) and len(value)!=8760:raise ValueError('Provoz rozvodu vyžaduje právě 8760 hodin nebo výslovnou konstantu.')
    a=np.asarray(value,dtype=float)
    if not np.isfinite(a).all() or np.any((a<low)|(a>high)):raise ValueError('Neplatná hodnota provozní řady rozvodu.')


class Pipe(Model):
    id: str = Field(min_length=1,max_length=100)
    length_m: float = Field(gt=0,le=1e5)
    equivalent_length_m: float = Field(default=0,ge=0,le=1e5)
    linear_transmittance_w_mk: float | None = Field(default=None,ge=0,le=100)
    geometry: penb_pipe.Geometry | None = None
    ambient_zone_id: str | None = Field(default=None,min_length=1,max_length=100)
    ambient_c: float | list[float] | None = None
    recoverable_fraction: float = Field(ge=0,le=1)

    @model_validator(mode='after')
    def boundary(self):
        if self.geometry is not None:
            value=penb_pipe.transmittance(self.geometry)
            if self.linear_transmittance_w_mk is not None and not np.isclose(value,self.linear_transmittance_w_mk,rtol=0,atol=1e-10):
                raise ValueError('Deklarované lineární U odporuje geometrii potrubí.')
            if 'equivalent_length_m' not in self.model_fields_set:raise ValueError('Geometrická metoda vyžaduje výslovnou ekvivalentní délku armatur, i když je nula.')
            self.linear_transmittance_w_mk=value
        if self.linear_transmittance_w_mk is None:raise ValueError('Potrubí vyžaduje doložené lineární U nebo úplnou geometrii.')
        if self.linear_transmittance_w_mk>100:raise ValueError('Lineární U potrubí překročilo podporovaný rozsah.')
        if (self.ambient_zone_id is None)==(self.ambient_c is None):raise ValueError('Potrubí vyžaduje právě jednu okolní hranici: skutečnou zónu nebo doloženou teplotní řadu.')
        if self.ambient_c is not None:valid_series(self.ambient_c,-50,100)
        if self.recoverable_fraction and self.ambient_zone_id is None:raise ValueError('Využitelné ztráty potrubí vyžadují konkrétní přijímající zónu.')
        return self


class FlowPower(Model):
    flow_m3_h:float=Field(ge=0,le=1e6)
    electrical_kw:float=Field(ge=0,le=1e5)


class PumpEEI(Model):
    method:Literal['EN15316-3:2017-wet-rotor-EEI']
    source_basis:Basis
    energy_efficiency_index:float=Field(gt=0,le=5)


def wet_rotor_power(eei,hydraulic_kw):
    watts=hydraulic_kw*1000
    if not 1<watts<2500:raise ValueError('Mokroběžný odhad EEI vyžaduje 1 W < hydraulický výkon < 2500 W; mezní hodnoty ani extrapolace se nepřipouštějí.')
    reference_w=1.7*watts+17*(-math.expm1(-.3*watts))
    return dict(method=eei.method,hydraulic_power_w=watts,reference_power_w=reference_w,
        estimated_design_electric_kw=reference_w/1000*eei.energy_efficiency_index/.25,
        source_basis=eei.source_basis.model_dump(mode='json'),
        reference_power_source='https://eur-lex.europa.eu/LexUriServ/LexUriServ.do?uri=OJ:L:2012:180:0004:0008:EN:PDF',
        source_locator='EN15316-3 equations20,23–26; regulation622/2012 AnnexII reference power with Phyd AND Pref in watts',
        unit_resolution='Reference expression evaluated in W, converted once to kW; never inserts a kW operand into the watts expression',
        estimated_not_measured=True,national_choices_verified=False,
        supplied_czech_source_review=penb_pipe.source_review(),
        hydraulic_domain='1 W < P_hyd_design < 2500 W; both bounds open')


class Pump(Model):
    source_basis: Basis
    design_flow_m3_h: float = Field(gt=0,le=1e6)
    design_pressure_kpa: float = Field(gt=0,le=1e5)
    design_electric_kw: float | None = Field(default=None,gt=0,le=1e5)
    eei_estimation: PumpEEI | None = None
    control_c1: float = Field(ge=0,le=1)
    control_c2: float = Field(ge=0,le=1)
    hydraulic_correction: float = Field(gt=0,le=10)
    hydraulic_balancing: Literal['balanced','unbalanced'] | None = None
    to_water_fraction: float = Field(ge=0,le=1)
    to_room_fraction: float = Field(ge=0,le=1)
    room_zone_id: str | None = Field(default=None,min_length=1,max_length=100)
    power_curve:list[FlowPower]|None=Field(default=None,min_length=2,max_length=100)

    @model_validator(mode='after')
    def physical(self):
        if self.eei_estimation is not None:
            if self.power_curve is not None:raise ValueError('Skutečná příkonová křivka se nenahrazuje současným odhadem EEI.')
            value=wet_rotor_power(self.eei_estimation,self.design_pressure_kpa*self.design_flow_m3_h/3600)['estimated_design_electric_kw']
            if self.design_electric_kw is not None and abs(self.design_electric_kw-value)>1e-10:raise ValueError('Návrhový elektrický příkon odporuje výslovnému odhadu EEI.')
            self.design_electric_kw=value
        if self.design_electric_kw is None:raise ValueError('Čerpadlo vyžaduje skutečný návrhový příkon nebo doložený mokroběžný odhad EEI.')
        if abs(self.control_c1+self.control_c2-1)>1e-12:raise ValueError('Deklarované činitele řízení čerpadla musí při jmenovitém průtoku dát jednotku.')
        if self.to_water_fraction+self.to_room_fraction>1+1e-12:raise ValueError('Rozdělení tepla čerpadla překračuje jeho elektrický vstup.')
        if self.to_room_fraction and self.room_zone_id is None:raise ValueError('Teplo čerpadla do místnosti vyžaduje přijímající zónu.')
        if self.design_electric_kw+1e-12<self.design_pressure_kpa*self.design_flow_m3_h/3600:
            raise ValueError('Elektrický příkon čerpadla je menší než jeho jmenovitý hydraulický výkon.')
        if self.power_curve is not None:
            points=self.power_curve
            if self.control_c1!=1 or self.control_c2!=0 or self.hydraulic_correction!=1:
                raise ValueError('Skutečná křivka čerpadla nahrazuje korelace řízení; použijte neutrální c1=1, c2=0 a korekci 1.')
            if points[0].flow_m3_h!=0 or points[-1].flow_m3_h!=self.design_flow_m3_h or any(b.flow_m3_h<=a.flow_m3_h for a,b in zip(points,points[1:])):
                raise ValueError('Křivka musí vzestupně pokrýt celý rozsah 0 až návrhový průtok bez extrapolace.')
            if abs(points[-1].electrical_kw-self.design_electric_kw)>1e-10:raise ValueError('Křivka odporuje návrhovému příkonu čerpadla.')
            if any(p.electrical_kw+1e-12<self.design_pressure_kpa*p.flow_m3_h/3600 for p in points):
                raise ValueError('Skutečný elektrický příkon křivky je menší než hydraulický výkon.')
        return self


class Circuit(Model):
    method: Literal['water-heating-distribution-explicit-1']
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    served_zone_ids: list[str] = Field(min_length=1,max_length=20)
    pipes: list[Pipe] = Field(min_length=1,max_length=200)
    pump: Pump | None
    water_capacity_kwh_m3k: float = Field(gt=0,le=10)
    operation_mode: Literal['declared_schedule','when_emitter_heat_required','load_proportional_runtime']
    nominal_emitter_input_kw: float | None = Field(default=None,gt=0,le=1e6)
    operating_hours: float | list[float]
    emitter_supply_c: float | list[float]
    emitter_return_c: float | list[float]

    @model_validator(mode='after')
    def operation(self):
        if len(set(self.served_zone_ids))!=len(self.served_zone_ids) or len({p.id for p in self.pipes})!=len(self.pipes):raise ValueError('Zóny a úseky jednoho rozvodu musí mít jedinečné identifikátory.')
        for k,lo,hi in [('operating_hours',0,1),('emitter_supply_c',0,110),('emitter_return_c',0,110)]:valid_series(getattr(self,k),lo,hi)
        t,s,r=[np.asarray(getattr(self,k)) for k in ['operating_hours','emitter_supply_c','emitter_return_c']]
        if np.any((t>0)&(s<=r)):raise ValueError('Provozní vytápěcí okruh vyžaduje přívod teplejší než zpátečku.')
        if (self.operation_mode=='load_proportional_runtime')!=(self.nominal_emitter_input_kw is not None):
            raise ValueError('Poměrná doba chodu vyžaduje výslovný jmenovitý tepelný příkon sdílení; jiné provozní režimy jej nepoužívají.')
        return self


class Hour(Model):
    circuit: Circuit
    emitter_input_kwh: float = Field(ge=0,le=1e8)
    zone_air_c: dict[str,float] = Field(default_factory=dict,max_length=20)

    @model_validator(mode='after')
    def temperatures(self):
        if any(not -50<=v<=100 for v in self.zone_air_c.values()):raise ValueError('Neplatná okolní teplota rozvodu.')
        return self


def evaluate(c,q,zone_air):
    q=np.asarray(q,dtype=float);n=len(q)
    if q.ndim!=1 or not n or not np.isfinite(q).all() or np.any(q<0):raise ValueError('Neplatná potřeba tepla rozvodu.')
    t=series(c.operating_hours,n)
    if c.operation_mode=='when_emitter_heat_required':t=t*(q>0)
    if c.operation_mode=='load_proportional_runtime':
        if np.any(q>c.nominal_emitter_input_kw*t+1e-9):raise ValueError('Teplo do sdílení překračuje doložený jmenovitý příkon a dostupnou dobu okruhu.')
        t=np.minimum(t,q/c.nominal_emitter_input_kw)
    s=series(c.emitter_supply_c,n);r=series(c.emitter_return_c,n);mean=(s+r)/2
    if np.any((q>0)&(t<=0)):raise ValueError('Rozvod nemůže předat požadované teplo bez provozní doby.')
    flow=np.divide(q,c.water_capacity_kwh_m3k*(s-r)*t,out=np.zeros(n),where=t>0)
    loss=np.zeros(n);recovery={};pipe_rows=[]
    for p in c.pipes:
        if p.ambient_zone_id is not None:
            if p.ambient_zone_id not in zone_air:raise ValueError('Rozvod odkazuje na neznámou okolní tepelnou zónu.')
            a=series(zone_air[p.ambient_zone_id],n)
        else:a=series(p.ambient_c,n)
        if not np.isfinite(a).all():raise ValueError('Neplatná okolní teplota rozvodu.')
        if np.any((t>0)&(mean<a)):raise ValueError('Tato vytápěcí větev nepodporuje potrubí chladnější než okolí ani kondenzaci.')
        ls=p.linear_transmittance_w_mk*(p.length_m+p.equivalent_length_m)*(mean-a)*t/1000
        loss+=ls
        if p.recoverable_fraction:
            recovery.setdefault(p.ambient_zone_id,np.zeros(n));recovery[p.ambient_zone_id]+=ls*p.recoverable_fraction
        pipe_rows.append(dict(id=p.id,length_m=p.length_m,equivalent_length_m=p.equivalent_length_m,linear_transmittance_w_mk=p.linear_transmittance_w_mk,
            geometry_calculation=penb_pipe.calculate(p.geometry) if p.geometry is not None else None,
            ambient_zone_id=p.ambient_zone_id,thermal_loss_kwh=float(ls.sum()),recoverable_kwh=float(ls.sum()*p.recoverable_fraction)))
    aux=np.zeros(n);hydr=np.zeros(n);water=np.zeros(n);pump_room=np.zeros(n);beta=np.zeros(n)
    if c.pump is not None:
        p=c.pump;beta=flow/p.design_flow_m3_h
        if np.any(beta>1+1e-9):raise ValueError('Skutečný průtok překračuje doložený návrhový průtok čerpadla; hodnota se nesmí oříznout.')
        # Stable zero-flow limit of beta*(c1+c2/beta); positive c2 retains
        # idle electrical power if the declared schedule keeps the pump on.
        aux=(np.interp(flow,[v.flow_m3_h for v in p.power_curve],[v.electrical_kw for v in p.power_curve])*t if p.power_curve is not None
            else p.design_electric_kw*(p.control_c1*beta+p.control_c2)*t*p.hydraulic_correction)
        hydr=p.design_pressure_kpa*p.design_flow_m3_h/3600*beta*t*p.hydraulic_correction
        if np.any(aux+1e-12<hydr):raise ValueError('Čerpadlo spotřebovává méně elektrické než hydraulické energie.')
        water=aux*p.to_water_fraction;pump_room=aux*p.to_room_fraction
        if p.to_room_fraction:
            if p.room_zone_id not in zone_air:raise ValueError('Čerpadlo odkazuje na neznámou přijímající tepelnou zónu.')
            recovery.setdefault(p.room_zone_id,np.zeros(n));recovery[p.room_zone_id]+=pump_room
    generator=q+loss-water
    if np.any(generator<0):raise ValueError('Teplo čerpadla překračuje potřebu okruhu; přebytek vyžaduje model akumulace nebo řízení.')
    room=sum(recovery.values(),np.zeros(n));unrecoverable=loss+aux-water-room
    errors=generator+aux-q-room-unrecoverable
    if np.max(abs(errors))>1e-8 or np.any(unrecoverable<-1e-9):raise ArithmeticError('Neuzavřená bilance rozvodu a čerpadla.')
    hours=float(t.sum());hydraulic=float(hydr.sum());electrical=float(aux.sum())
    pump_quality=dict(
        source_locator='ČSN EN 15316-3:2018 §7; equations20,22–24',
        operating_hours=hours,
        mean_partial_load_fraction=float(np.dot(beta,t)/hours) if hours and c.pump is not None else None,
        mean_partial_load_basis='Operating-hour-weighted mass-flow ratio; maximum is reported separately.',
        hydraulic_energy_kwh=hydraulic,pump_electricity_kwh=electrical,
        pump_energy_effort_factor=electrical/hydraulic if hydraulic>0 else None,
        effort_factor_basis='Sum of electrical energy divided by sum of hydraulic energy over the same operating intervals.',
        effort_factor_undefined_reason=None if hydraulic>0 else 'no_pump' if c.pump is None else 'zero_hydraulic_energy',
        hydraulic_balancing=(c.pump.hydraulic_balancing or 'not_documented') if c.pump else 'not_applicable',
        hydraulic_correction=c.pump.hydraulic_correction if c.pump else None,
        source_basis=c.pump.source_basis.model_dump(mode='json') if c.pump else None,
        declared_heat_allocation_is_normative_default=False,
        supplied_czech_source_review=penb_pipe.source_review(),
        complete_selected_quality_report=c.pump is None or c.pump.hydraulic_balancing is not None,
        full_method_verified=False)
    return dict(series=dict(emitter_input_kwh=q,pipe_loss_kwh=loss,emitter_plus_pipe_kwh=q+loss,
        generator_required_kwh=generator,auxiliary_electricity_kwh=aux,hydraulic_kwh=hydr,
        auxiliary_to_water_kwh=water,recoverable_auxiliary_kwh=pump_room,recoverable_to_room_kwh=room,
        unrecoverable_kwh=unrecoverable,operating_hours=t,flow_while_operating_m3_h=flow,load_fraction=beta,mean_water_c=mean),
        recoverable=recovery,pipes=pipe_rows,pump_calculation=wet_rotor_power(c.pump.eei_estimation,c.pump.design_pressure_kpa*c.pump.design_flow_m3_h/3600) if c.pump is not None and c.pump.eei_estimation is not None else None,maximum_balance_error_kwh=float(np.max(abs(errors))),
        maximum_flow_m3_h=float(flow.max()),maximum_load_fraction=float(beta.max()),quality_control=pump_quality)


def calculate(h):
    result=evaluate(h.circuit,[h.emitter_input_kwh],h.zone_air_c)
    return dict(method=METHOD,operation_mode=h.circuit.operation_mode,nominal_emitter_input_kw=h.circuit.nominal_emitter_input_kw,can_issue=False,final_en15316_3_validated=False,
        **{k:float(v[0]) for k,v in result['series'].items()},pipes=result['pipes'],pump_calculation=result['pump_calculation'],
        recovery_by_zone_kwh={z:float(v[0]) for z,v in result['recoverable'].items()},
        maximum_balance_error_kwh=result['maximum_balance_error_kwh'],implementation_sha256=IMPLEMENTATION_SHA256,
        source_basis=h.circuit.source_basis.model_dump(),quality_control=result['quality_control'],
        international_equations_reviewed=True,reviewed_source=penb_pipe.SOURCE,
        reviewed_locators='EN15316-3:2017 §6.4.3 (3–7), §6.4.5 actual pump data option, §6.4.7; only explicit parameters, no national table defaults',
        scope='One explicit heating hour; geometry and equivalent lengths from final international equations, optional actual pump curve; full Czech and complete equipment acceptance remains separate.')
