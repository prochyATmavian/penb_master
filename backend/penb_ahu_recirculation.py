"""Tight post-recovery return-air mixing, current EN16798-5-1 Eq34–38.

Printed controlled Eq36b and the EPB Center comment10 proposal are distinct
source interpretations. A requested temperature is never an unrecorded heat
source. The caller must use an attained physically compatible mixing state.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_humidity_path import AirState,_density,humidity_ratio

METHOD='CSN-EN16798-5-1:2020-tight-post-recovery-recirculation-v1'
Flow=Annotated[Number,Field(ge=0,le=1e7)]
Temperature=Annotated[Number,Field(ge=-80,le=80)]
SOURCE=dict(standard='ČSN EN16798-5-1:2020',catalogue='511613',
    clauses=['6.4.3.2.5 Eq34–38','Table27'],
    comment_url='https://epb.center/media/filer_public/15/84/1584772a-4ccd-4fc3-b259-f79bf74345da/epb_center_commentsheet_en_16798-5-1-2017_2022-10-03.pdf',
    comment_id=10,comment_is_official_corrigendum=False)


class Branch(Model):
    zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    actual_supply_flow_m3_h:Flow
    required_outdoor_flow_m3_h:Flow
    design_required_outdoor_flow_m3_h:Flow


class Request(Model):
    method:Literal['CSN-EN16798-5-1:2020-tight-post-recovery-recirculation-v1']
    source_basis:Basis
    physical_device_id:str=Field(min_length=1,max_length=100)
    role:Literal['actual','classification','requirement']
    hour_of_year:Annotated[int,Field(strict=True,ge=1,le=8760)]
    interval_hours:Literal[1]=1
    position:Literal['downstream_of_heat_recovery_or_no_recovery']
    flow_boundary:Literal['tight_balanced_common_return_no_internal_leakage']
    recirculation_control:Literal['FIX','VARIABLE','absent']
    control_basis:Basis
    supply_temperature_control:Literal['NO_CTRL','controlled']
    heat_recovery_control:Literal['NO_CTRL','controlled']
    controlled_temperature_interpretation:Literal['printed_Eq36b','EPB_Center_2022_comment10_proposal']
    interpretation_basis:Basis
    nominal_supply_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    branches:list[Branch]=Field(min_length=1,max_length=100)
    site_altitude_m:Annotated[Number,Field(ge=-500,le=9000)]
    preheated_outdoor_temperature_c:Temperature
    required_AHU_temperature_c:Temperature
    operating_sensible_recovery_effectiveness:Annotated[Number,Field(ge=0,le=1)]
    actual_after_recovery:AirState
    actual_after_recovery_basis:Basis
    actual_return:AirState
    actual_return_basis:Basis

    @model_validator(mode='before')
    @classmethod
    def no_boolean_operands(cls,value):
        def visit(v):
            if isinstance(v,bool):raise ValueError('Recirkulační číselné operandy nesmějí být booleovské příznaky.')
            if isinstance(v,dict):
                for item in v.values():visit(item)
            elif isinstance(v,(list,tuple)):
                for item in v:visit(item)
        if isinstance(value,dict):visit(value)
        return value

    @model_validator(mode='after')
    def source_inventory(self):
        if len({b.zone_id for b in self.branches})!=len(self.branches):
            raise ValueError('Recirkulace potřebuje jediné skutečné přívodní větve bez duplicitních místností.')
        if math.fsum(b.actual_supply_flow_m3_h for b in self.branches)>self.nominal_supply_flow_m3_h+1e-10:
            raise ValueError('Skutečný přívod překročil doložený jmenovitý průtok; recirkulace není další ventilátor.')
        return self


def minimum_outdoor_fraction(r):
    if r.recirculation_control=='VARIABLE':
        ratios=[b.required_outdoor_flow_m3_h/b.actual_supply_flow_m3_h if b.actual_supply_flow_m3_h else
            (math.inf if b.required_outdoor_flow_m3_h else 0.) for b in r.branches]
        minimum=min(1.,max(ratios))
    elif r.recirculation_control=='FIX':
        minimum=min(1.,math.fsum(b.design_required_outdoor_flow_m3_h for b in r.branches)/r.nominal_supply_flow_m3_h)
    else:minimum=1.
    return minimum


def calculate(value, *, physical_frost_boundary=False):
    r=Request.model_validate(value.model_dump(mode='json') if isinstance(value,Request) else value)
    q=math.fsum(b.actual_supply_flow_m3_h for b in r.branches);reasons=[]
    uncontrolled=(r.heat_recovery_control=='NO_CTRL' or r.supply_temperature_control=='NO_CTRL')
    minimum=minimum_outdoor_fraction(r)
    ret=r.actual_return.temperature_c;hr=r.actual_after_recovery.temperature_c
    oda=r.preheated_outdoor_temperature_c;target=r.required_AHU_temperature_c
    eta=r.operating_sensible_recovery_effectiveness
    minimum_recovery_mixture=(1-(1-eta)*minimum)*ret+minimum*(1-eta)*oda
    if r.recirculation_control=='FIX':
        required_hr=(target-(1-minimum)*ret)/minimum if minimum else None
        if minimum==0. and target!=ret and not uncontrolled and q:reasons.append('all_recirculated_stream_cannot_define_finite_required_recovery_temperature')
    elif r.supply_temperature_control=='NO_CTRL':required_hr=minimum_recovery_mixture
    elif oda<ret and oda<target:required_hr=min(target,minimum_recovery_mixture)
    elif oda>ret and oda>target:required_hr=max(target,minimum_recovery_mixture)
    else:required_hr=oda
    if required_hr is not None and not math.isfinite(required_hr):
        required_hr=None;reasons.append('required_recovery_temperature_outside_finite_numerical_domain')
    physical_at_min=(1-minimum)*ret+minimum*hr
    if r.recirculation_control=='absent':
        requested=hr;fraction=1.
    else:
        if uncontrolled:requested=physical_at_min
        elif required_hr is None:requested=ret
        elif r.controlled_temperature_interpretation=='printed_Eq36b':requested=required_hr
        else:requested=min(max(required_hr,target),physical_at_min)
        if physical_frost_boundary:
            # Printed38a retains f_ODA,min at equal dry-bulb temperatures.
            # Equality of temperatures does not erase return-air humidity.
            if hr==ret:fraction=minimum
            elif uncontrolled or requested==physical_at_min:fraction=minimum
            else:fraction=max(minimum,min(1.,(requested-ret)/(hr-ret)))
        else:
            fraction=minimum if hr==ret else max(minimum,min(1.,(requested-ret)/(hr-ret)))
    # Eq37 uses the actual interval share, not blindly its design minimum.
    physical=(1-fraction)*ret+fraction*hr
    x=(1-fraction)*r.actual_return.humidity_ratio_kg_kg+fraction*r.actual_after_recovery.humidity_ratio_kg_kg
    temperature_error=requested-physical
    if q and abs(temperature_error)>1e-10:
        reasons.append('requested_Eq36_temperature_is_not_attainable_by_the_Eq38_mixing_fraction')
    if q and x>humidity_ratio(physical,100.,101325.)+1e-12:
        reasons.append('mixed_air_needs_explicit_condensation_or_fog_treatment')
    if q*fraction and r.actual_after_recovery.humidity_ratio_kg_kg>humidity_ratio(hr,100.,101325.)+1e-12:
        reasons.append('upstream_recovery_air_needs_explicit_condensation_or_fog_treatment')
    if q*(1-fraction) and r.actual_return.humidity_ratio_kg_kg>humidity_ratio(ret,100.,101325.)+1e-12:
        reasons.append('return_air_needs_explicit_condensation_or_fog_treatment')
    rows=[]
    for b in r.branches:
        fresh=b.actual_supply_flow_m3_h*fraction
        unmet=max(b.required_outdoor_flow_m3_h-fresh,0.)
        rows.append(dict(zone_id=b.zone_id,supply_flow_m3_h=float(b.actual_supply_flow_m3_h),
            outdoor_flow_m3_h=fresh,recirculated_flow_m3_h=b.actual_supply_flow_m3_h-fresh,
            required_outdoor_flow_m3_h=float(b.required_outdoor_flow_m3_h),unmet_outdoor_flow_m3_h=unmet))
        if unmet>1e-10:reasons.append('outdoor_ventilation_requirement_not_met:'+b.zone_id)
    fresh=math.fsum(b['outdoor_flow_m3_h'] for b in rows);recirc=math.fsum(b['recirculated_flow_m3_h'] for b in rows)
    rho=_density(r.site_altitude_m,293.);cp=.000279
    mass_error=rho*math.fsum([fresh,recirc,-q])
    water_error=rho*math.fsum([fresh*r.actual_after_recovery.humidity_ratio_kg_kg,
        recirc*r.actual_return.humidity_ratio_kg_kg,-q*x])
    sensible_error=rho*cp*math.fsum([fresh*hr,recirc*ret,-q*physical])
    if max(abs(mass_error),abs(water_error),abs(sensible_error))>1e-8:
        raise ArithmeticError('Neuzavřený hmotnostní/vodní/tepelný směšovací uzel recirkulace.')
    return dict(method=METHOD,input=r.model_dump(mode='json'),source_review=SOURCE,
        minimum_outdoor_fraction=minimum,actual_outdoor_fraction=fraction,
        required_after_recovery_temperature_c=required_hr,
        requested_after_recirculation_temperature_c=requested,
        attained_mixture_temperature_c=physical,attained_mixture_humidity_ratio_kg_kg=x,
        requested_minus_attained_temperature_c=temperature_error,
        supply_flow_m3_h=q,outdoor_flow_m3_h=fresh,recirculated_flow_m3_h=recirc,branches=rows,
        density_kg_m3=rho,mass_balance_residual_kg_h=mass_error,
        water_balance_residual_kg_h=water_error,sensible_balance_residual_kwh=sensible_error,
        requested_temperature_residual_is_not_an_extra_heat_source=True,
        fan_electricity_or_generator_heat_added=False,
        same_return_is_not_a_second_outdoor_air_stream=True,
        zero_flow_has_no_attained_thermal_transport=q==0.,requirements=reasons,
        physically_usable_mixing_result=not reasons,
        interpretation_is_not_Czech_national_acceptance=True,
        full_normative_network_accepted=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),source_review=SOURCE,
        main_integration_complete=True,
        main_route='AnnualAHU.central_groups[].recirculation with explicit central_shared_balanced_post_recovery_recirculation_tight_ducts room scope',
        main_scope='Source-owned tight balanced central return, frost-free product domain without ground preheater; distinct fresh/return native heat and actual water, one total-flow coil/fan source book, fresh counterfactual and actual G summary. Other leakage/frost/ground methods and national method acceptance remain separate.',
        full_normative_network_accepted=False,can_issue=False)
