"""Source-bound EN 15316-4-1:2017 boiler efficiency-point method.

Equations 34, 37–46 and 50–57: explicit LHV test efficiencies, HHV/LHV
conversion, water-temperature corrections, three load points, auxiliary
heat recovery and room losses. No product/type defaults are inferred.
The measured-flue-gas route, trace heating, direct DHW appliances and
multi-service operating-time allocation are outside this component.
"""
import hashlib
import numpy as np
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Equipment(Model):
    source_basis: Basis
    method: Literal['EN-15316-4-1:2017-efficiency-points']
    boiler_type: Literal['non_condensing','condensing']
    nominal_output_kw: float = Field(gt=0,le=1e6)
    intermediate_load_fraction: float = Field(gt=0,lt=1)
    fuel_hhv_lhv_ratio: float = Field(ge=1,le=1.5)
    full_efficiency_lhv: float = Field(gt=0,le=1.5)
    intermediate_efficiency_lhv: float = Field(gt=0,le=1.5)
    full_test_water_c: float = Field(gt=20,le=100)
    intermediate_test_water_c: float = Field(gt=0,le=100)
    full_correction_fraction_per_k: float | None = Field(default=None,ge=0,le=.05)
    full_efficiency_lhv_at_return30_c: float | None = Field(default=None,gt=0,le=1.5)
    intermediate_correction_fraction_per_k: float = Field(ge=0,le=.05)
    standby_fuel_input_fraction: float = Field(ge=0,le=.5)
    standby_test_water_c: float = Field(gt=20,le=100)
    auxiliary_full_kw: float = Field(ge=0,le=1e5)
    auxiliary_intermediate_kw: float = Field(ge=0,le=1e5)
    auxiliary_standby_kw: float = Field(ge=0,le=1e5)
    ambient_unrecoverable_fraction: float = Field(ge=0,le=1)
    standby_envelope_fraction: float = Field(ge=0,le=1)
    auxiliary_to_water_fraction: float = Field(ge=0,le=1)

    @model_validator(mode='after')
    def declared_test_scope(self):
        efficiencies=[self.full_efficiency_lhv,self.intermediate_efficiency_lhv]
        if self.full_efficiency_lhv_at_return30_c is not None:efficiencies.append(self.full_efficiency_lhv_at_return30_c)
        if any(v>self.fuel_hhv_lhv_ratio for v in efficiencies):
            raise ValueError('Účinnost přepočtená na spalné teplo nesmí překročit 1.')
        if self.boiler_type=='non_condensing':
            if self.full_correction_fraction_per_k is None or self.full_efficiency_lhv_at_return30_c is not None:
                raise ValueError('Nekondenzační větev vyžaduje teplotní opravný činitel, nikoli druhou kondenzační zkoušku.')
        elif self.full_correction_fraction_per_k is not None or self.full_test_water_c!=60 or self.full_efficiency_lhv_at_return30_c is None:
            raise ValueError('Kondenzační větev vyžaduje účinnosti při vratné vodě 60 a 30 °C.')
        return self


class Interval(Model):
    equipment: Equipment
    source_basis: Basis
    output_kwh: float = Field(ge=0,le=1e10)
    operating_hours: float = Field(ge=0,le=8760)
    mean_water_c: float = Field(ge=0,le=110)
    return_water_c: float = Field(ge=0,le=110)
    ambient_c: float = Field(ge=-50,le=80)

    @model_validator(mode='after')
    def operation(self):
        if self.output_kwh>self.equipment.nominal_output_kw*self.operating_hours+1e-9:
            raise ValueError('Požadované teplo překračuje jmenovitý výkon a dostupnou dobu kotle.')
        if self.return_water_c>self.mean_water_c:
            raise ValueError('Vratná voda nemůže být teplejší než průměr přívodní a vratné vody.')
        if self.operating_hours and self.mean_water_c<self.ambient_c:
            raise ValueError('Tato vytápěcí větev nepočítá kotel chladnější než okolní prostor.')
        return self


class Profile(Model):
    """Explicit one-hour service allocation; zero hours switches the boiler off."""
    source_basis: Basis
    equipment: Equipment
    operating_hours: float | list[float]
    mean_water_c: float | list[float]
    return_water_c: float | list[float]
    ambient_c: float | list[float]
    recoverable_zone_id: str | None = Field(default=None,min_length=1,max_length=100)

    @model_validator(mode='after')
    def declared_operation(self):
        limits={'operating_hours':(0,1),'mean_water_c':(0,110),'return_water_c':(0,110),'ambient_c':(-50,80)}
        for key,(low,high) in limits.items():
            raw=getattr(self,key); values=raw if isinstance(raw,list) else [raw]
            if isinstance(raw,list) and len(raw)!=8760:raise ValueError('Provoz kotle vyžaduje právě 8760 hodin.')
            if any(not np.isfinite(v) or not low<=v<=high for v in values):raise ValueError('Neplatný provozní parametr kotle: '+key)
        t,m,r,a=[np.asarray(getattr(self,k)) for k in limits]
        if np.any(r>m) or np.any((t>0)&(m<a)):raise ValueError('Neslučitelné teploty vody a okolí kotle.')
        e=self.equipment
        if self.recoverable_zone_id is None and e.ambient_unrecoverable_fraction<1 and (e.standby_envelope_fraction>0 or e.auxiliary_to_water_fraction<1):
            raise ValueError('Využitelné ztráty kotle vyžadují výslovné ID přijímající tepelné zóny.')
        return self

    def array(self,key,n=8760):
        raw=getattr(self,key)
        if isinstance(raw,list):
            if len(raw)!=n:raise ValueError('Provoz kotle neodpovídá délce výpočtu.')
            return np.asarray(raw,dtype=float)
        return np.full(n,raw,dtype=float)


def _interpolate(load,intermediate,zero,part,full):
    return np.where(load<=intermediate,zero+(part-zero)*load/intermediate,
        part+(full-part)*(load-intermediate)/(1-intermediate))


def evaluate(e,output,t,mean,return_c,ambient):
    """Shared scalar/hourly arithmetic; no annual test-case data is read."""
    output,t,mean,return_c,ambient=np.broadcast_arrays(*[np.asarray(v,dtype=float) for v in [output,t,mean,return_c,ambient]])
    p=e.nominal_output_kw
    if any(not np.isfinite(v).all() for v in [output,t,mean,return_c,ambient]) or np.any(output<0) or np.any(t<0):raise ValueError('Neplatný interval kotle.')
    if np.any(output>p*t+1e-9):raise ValueError('Požadované teplo překračuje jmenovitý výkon a dostupnou dobu kotle.')
    if np.any(return_c>mean) or np.any((t>0)&(mean<ambient)):raise ValueError('Neslučitelné teploty vody a okolí kotle.')
    beta=np.divide(output,p*t,out=np.zeros_like(output),where=t>0)
    if e.boiler_type=='condensing':
        eta_full=e.full_efficiency_lhv-(e.full_efficiency_lhv-e.full_efficiency_lhv_at_return30_c)/30*(60-return_c)
    else:
        eta_full=e.full_efficiency_lhv+e.full_correction_fraction_per_k*(e.full_test_water_c-mean)
    eta_part=e.intermediate_efficiency_lhv+e.intermediate_correction_fraction_per_k*(e.intermediate_test_water_c-mean)
    if any(np.any((t>0)&((v<=0)|(v>e.fuel_hhv_lhv_ratio+1e-12))) for v in [eta_full,eta_part]):
        raise ValueError('Teplotně korigované účinnosti jsou mimo fyzikální rozsah; nevydávají se za platný provozní bod.')
    eta_full=np.where(t>0,eta_full,e.full_efficiency_lhv)
    eta_part=np.where(t>0,eta_part,e.intermediate_efficiency_lhv)
    lfull=p*(e.fuel_hhv_lhv_ratio-eta_full)/eta_full
    lpart=p*e.intermediate_load_fraction*(e.fuel_hhv_lhv_ratio-eta_part)/eta_part
    lzero=p/e.full_efficiency_lhv*e.standby_fuel_input_fraction*e.fuel_hhv_lhv_ratio*(np.maximum(0,mean-ambient)/(e.standby_test_water_c-20))**1.25
    loss=_interpolate(beta,e.intermediate_load_fraction,lzero,lpart,lfull)*t
    aux=_interpolate(beta,e.intermediate_load_fraction,e.auxiliary_standby_kw,e.auxiliary_intermediate_kw,e.auxiliary_full_kw)*t
    to_water=aux*e.auxiliary_to_water_fraction
    recoverable_env=lzero*(1-e.ambient_unrecoverable_fraction)*e.standby_envelope_fraction*t
    recoverable_aux=aux*(1-e.ambient_unrecoverable_fraction)*(1-e.auxiliary_to_water_fraction)
    fuel=output+loss-to_water
    if np.any(fuel<-1e-10) or np.any(recoverable_env>loss+1e-10):
        raise ValueError('Deklarované vratné teplo překračuje disponibilní energii kotle; je nutné opravit provozní bod nebo rozdělení ztrát.')
    unrecoverable=loss-recoverable_env+aux-to_water-recoverable_aux
    error=np.abs(fuel+aux-output-recoverable_env-recoverable_aux-unrecoverable)
    if np.any(error>1e-8*np.maximum(1,fuel+aux)):raise ArithmeticError('Neuzavřená energetická bilance kotle.')
    return dict(load_fraction=beta,
        full_corrected_efficiency_lhv=eta_full,intermediate_corrected_efficiency_lhv=eta_part,
        full_loss_kw=lfull,intermediate_loss_kw=lpart,standby_loss_kw=lzero,
        output_kwh=output,fuel_input_hhv_kwh=fuel,auxiliary_electricity_kwh=aux,
        thermal_loss_kwh=loss,auxiliary_to_water_kwh=to_water,recoverable_envelope_kwh=recoverable_env,
        recoverable_auxiliary_kwh=recoverable_aux,recoverable_to_room_kwh=recoverable_env+recoverable_aux,
        unrecoverable_kwh=unrecoverable,balance_error_kwh=error)


def calculate(c:Interval):
    e=c.equipment
    r={k:float(v) for k,v in evaluate(e,c.output_kwh,c.operating_hours,c.mean_water_c,c.return_water_c,c.ambient_c).items()}
    return dict(**r,method=e.method,boiler_type=e.boiler_type,maximum_balance_error_kwh=r['balance_error_kwh'],
        system_output_input_ratio=c.output_kwh/(r['fuel_input_hhv_kwh']+r['auxiliary_electricity_kwh']) if r['fuel_input_hhv_kwh']+r['auxiliary_electricity_kwh'] else None,
        source_basis=c.source_basis.model_dump(),equipment_source_basis=e.source_basis.model_dump(),
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),implementation_sha256=IMPLEMENTATION_SHA256,
        reviewed_clause_scope='EN15316-4-1:2017 §6.3–6.8, explicit efficiency-point route; operating time and output supplied after service allocation',
        unsupported=['Measured-flue-gas route','Trace heating','Direct DHW appliances','Shared-service time allocation','Complete national-choice validation'],
        full_czech_penb_validated=False,can_issue=False,energyplus_used=False)
