"""Current EN16798-5-1 tight supply duct, Eq12–17 and Eq22.

Ordered physical sections; the destination room heat is the same signed
energy removed from the air. This component does not invent the live room
ambient, accept a main calculation, or infer condensation/leakage behaviour.
"""
import math
import sys
from typing import Annotated,Literal
from pydantic import Field,model_validator,field_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_humidity_path import _density,humidity_ratio

METHOD='CSN-EN16798-5-1:2020-tight-ordered-supply-duct-v1'
Temperature=Annotated[Number,Field(ge=-60,le=120)]
SOURCE=dict(standard='ČSN EN16798-5-1:2020',catalogue='511613',
    clauses=['Table27','6.4.2.1.2 Eq12–17','6.4.2.2 Eq21–22'],
    heat_conductance_input='W/K converted to source kW/K by /1000',
    humidity='Eq16–17 unchanged humidity; supersaturated outlet needs a separate condensation model',
    inverse='Exact algebraic solution of the same ordered Eq13/14/15 forward sections, not an extra heat source')
CP=0.000279


class Section(Model):
    id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    conductance_w_k:Annotated[Number,Field(ge=0,le=1e7)]
    surroundings:Literal['unconditioned_source_temperature','conditioned_room_air']
    ambient_temperature_c:Temperature
    ambient_basis:Basis
    destination_zone_id:str | None=Field(default=None,min_length=1,max_length=100)
    room_convective_fraction:Annotated[Number,Field(ge=0,le=1)] | None=None
    room_heat_split_basis:Basis | None=None

    @model_validator(mode='after')
    def recipient(self):
        inside=self.surroundings=='conditioned_room_air'
        fields=[self.destination_zone_id,self.room_convective_fraction,self.room_heat_split_basis]
        if inside and any(v is None for v in fields):
            raise ValueError('Vnitřní potrubí vyžaduje skutečnou přijímající zónu a doložené rozdělení jejího tepelného zisku.')
        if not inside and any(v is not None for v in fields):
            raise ValueError('Neuvažované okolí potrubí nesmí vytvářet fiktivní vratné teplo do budovy.')
        return self


class Request(Model):
    method:Literal['CSN-EN16798-5-1:2020-tight-ordered-supply-duct-v1']
    source_basis:Basis
    physical_path_id:str=Field(min_length=1,max_length=100)
    role:Literal['actual','classification','requirement']
    hour_of_year:Annotated[int,Field(strict=True,ge=1,le=8760)]
    interval_hours:Literal[1]
    flow_basis:Basis
    supply_flow_m3_h:Annotated[Number,Field(ge=0,le=1e7)]
    site_altitude_m:Annotated[Number,Field(ge=-500,le=9000)]
    inlet_temperature_c:Temperature
    inlet_humidity_ratio_kg_kg:Annotated[Number,Field(ge=0,le=.5)]
    sections_in_flow_order:list[Section]=Field(min_length=1,max_length=100)
    required_outlet_temperature_c:Temperature | None=None
    target_basis:Basis | None=None

    @field_validator('interval_hours',mode='before')
    @classmethod
    def actual_hour(cls,value):
        if isinstance(value,bool):raise ValueError('Hodinový interval není booleovský příznak.')
        return value

    @model_validator(mode='after')
    def physical_inventory(self):
        ids=[s.id for s in self.sections_in_flow_order]
        if len(set(ids))!=len(ids):raise ValueError('Jeden fyzický úsek potrubí nesmí být započten dvakrát.')
        if (self.required_outlet_temperature_c is None)!=(self.target_basis is None):
            raise ValueError('Požadovaná výstupní teplota vyžaduje vlastní podklad; není automatickou energií.')
        return self


def _path(r,inlet):
    rho=_density(r.site_altitude_m,293.)
    capacity=rho*r.supply_flow_m3_h*CP
    if r.supply_flow_m3_h and (not math.isfinite(capacity) or capacity==0):
        raise ValueError('Nenulový průtok musí mít konečnou nenulovou tepelnou kapacitu v použitém numerickém rozsahu.')
    t=float(inlet);rows=[];rooms={};external=0.
    for s in r.sections_in_flow_order:
        before=t
        if capacity:
            ratio=(s.conductance_w_k/1000)/capacity
            if not math.isfinite(ratio):
                raise ValueError('Poměr ztráty potrubí a skutečného průtoku překročil konečný numerický rozsah.')
            drop=(before-s.ambient_temperature_c)*(-math.expm1(-ratio))
            t=s.ambient_temperature_c+(before-s.ambient_temperature_c)*math.exp(-ratio)
            q=capacity*drop
            # Eq16 is a no-condensation model. It is not a licence to pass
            # excess water through a cold duct or silently clip humidity.
            if r.inlet_humidity_ratio_kg_kg>humidity_ratio(t,100.,101325.)+1e-12:
                raise ValueError('Potrubí by způsobilo kondenzaci; vyberte doloženou kondenzační metodu místo zachování neplatné vlhkosti.')
        else:
            # No moving air carries neither heat nor a controllable target.
            drop=0.;q=0.;ratio=None
        residual=q-capacity*(before-t)
        budget=64*sys.float_info.epsilon*max(1.,abs(q),abs(capacity*before),abs(capacity*t))
        if abs(residual)>budget:raise ArithmeticError('Tepelná bilance jednoho úseku potrubí není uzavřená.')
        if s.destination_zone_id is not None:
            room=rooms.setdefault(s.destination_zone_id,dict(total_kwh=0.,convective_kwh=0.,radiant_kwh=0.))
            room['total_kwh']+=q;room['convective_kwh']+=q*s.room_convective_fraction
            room['radiant_kwh']+=q*(1-s.room_convective_fraction)
        else:external+=q
        rows.append(dict(section_id=s.id,inlet_temperature_c=before,outlet_temperature_c=t,
            temperature_drop_k=drop,signed_air_heat_to_surroundings_kwh=q,
            inlet_humidity_ratio_kg_kg=r.inlet_humidity_ratio_kg_kg,
            outlet_humidity_ratio_kg_kg=r.inlet_humidity_ratio_kg_kg,
            destination_zone_id=s.destination_zone_id,conductance_to_flow_capacity_ratio=ratio,
            first_law_residual_kwh=residual,roundoff_budget_kwh=budget))
    total=math.fsum(x['signed_air_heat_to_surroundings_kwh'] for x in rows)
    residual=math.fsum([capacity*(inlet-t),-total])
    budget=64*len(rows)*sys.float_info.epsilon*max(1.,abs(capacity*inlet),abs(capacity*t),math.fsum(abs(x['signed_air_heat_to_surroundings_kwh']) for x in rows))
    if abs(residual)>budget:raise ArithmeticError('Pořadí úseků potrubí nemá uzavřenou tepelnou bilanci.')
    return dict(inlet_temperature_c=inlet,outlet_temperature_c=t,
        outlet_humidity_ratio_kg_kg=r.inlet_humidity_ratio_kg_kg,
        density_kg_m3=rho,flow_heat_capacity_kw_k=capacity,sections=rows,
        signed_heat_to_surroundings_kwh=total,signed_heat_to_external_kwh=external,
        room_heat_kwh=rooms,first_law_residual_kwh=residual,roundoff_budget_kwh=budget)


def calculate(request):
    r=Request.model_validate(request)
    if r.supply_flow_m3_h and r.inlet_humidity_ratio_kg_kg>humidity_ratio(r.inlet_temperature_c,100.,101325.)+1e-12:
        raise ValueError('Vstupující vzduch potrubí je přesycený; není podkladem této suché větve.')
    result=_path(r,r.inlet_temperature_c)
    required=None
    if r.required_outlet_temperature_c is not None:
        if not r.supply_flow_m3_h:
            required=dict(target_attainable_by_air_path=False,reason='Zero moving-air flow has no controllable outlet heat port.')
        else:
            t=r.required_outlet_temperature_c;c=result['flow_heat_capacity_kw_k']
            for s in reversed(r.sections_in_flow_order):
                delta=t-s.ambient_temperature_c
                if not delta:t=s.ambient_temperature_c;continue
                ratio=(s.conductance_w_k/1000)/c
                try:t=s.ambient_temperature_c+delta*math.exp(ratio)
                except OverflowError:raise ValueError('Požadavek potrubí vyžaduje neomezenou vstupní teplotu; opravte průtok, ztrátu nebo cíl.')
                if not math.isfinite(t) or not -60<=t<=120:
                    raise ValueError('Požadovaná vstupní teplota potrubí je mimo doložený rozsah této větve; nelze doplnit neexistující výkon jednotky.')
            achieved=_path(r,t)
            required=dict(target_attainable_by_air_path=True,required_inlet_temperature_c=t,
                forward_check_outlet_temperature_c=achieved['outlet_temperature_c'],
                target_residual_k=achieved['outlet_temperature_c']-r.required_outlet_temperature_c,
                generator_capacity_or_control_not_inferred=True)
    return dict(method=METHOD,input=r.model_dump(mode='json'),source_review=SOURCE,
        **result,required_outlet=required,same_airflow_and_humidity_through_all_sections=True,
        ambient_room_state_must_be_bound_by_main_caller=True,
        leakage_recirculation_or_condensation_inferred=False,
        full_normative_network_accepted=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),source_review=SOURCE,
        main_integration_complete=True,
        main_integration_scope='Explicit post-AHU tight ordered supply paths and source-owned acyclic common-trunk trees of one real central device, live ambient native rooms, signed convective/radiant opposite ports and counterfactual re-prediction; no leakage or recirculation.',
        full_normative_network_accepted=False,can_issue=False)
