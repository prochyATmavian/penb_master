"""Own M5 supply setpoint controller, printed29; no invented attained input.

A LOAD_COMP vector is an actual source-owned M5-5 request, not the result of
an automatic building-load solution. NO_CTRL has an explicit actuator-free
or independently humidified/no-temperature-coil boundary; neither creates a
temperature need by copying back its attained state.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='EN16798-5-1-source-owned-supply-temperature-control29-v1'
Temperature=Annotated[Number,Field(ge=-80,le=80)]
TemperatureVector=Annotated[list[Temperature],Field(min_length=8760,max_length=8760)]


class Source(Model):
    method:Literal['EN16798-5-1-source-owned-supply-temperature-control29-v1']
    source_basis:Basis


class Constant(Source):
    mode:Literal['CONST']
    setpoint_temperature_c:Temperature


class OutdoorCompensated(Source):
    mode:Literal['ODA_COMP']
    minimum_setpoint_temperature_c:Temperature
    maximum_setpoint_temperature_c:Temperature
    outdoor_temperature_slope:Number
    temperature_offset_k:Number
    outdoor_temperature_law:Literal['legacy_multiplicative_review_required','printed29b_additive',
        'source_declared_multiplicative_review_required']=Field(default='legacy_multiplicative_review_required',
            exclude_if=lambda v:v=='legacy_multiplicative_review_required')
    law_interpretation_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def ordered(self):
        if self.minimum_setpoint_temperature_c>self.maximum_setpoint_temperature_c:
            raise ValueError('Regulátor29b má minimum vyšší než maximum.')
        if (self.outdoor_temperature_law=='source_declared_multiplicative_review_required')!=(self.law_interpretation_basis is not None):
            raise ValueError('Výslovný násobný výklad29b potřebuje vlastní podklad; nelze jej připsat tištěné normě nebo zděděnému algoritmu.')
        return self


class DistributionLoadCompensated(Source):
    mode:Literal['LOAD_COMP']
    distribution_required_supply_temperature_c:TemperatureVector
    distribution_requirement_boundary:Literal['source_owned_M5_5_SUP_dis_in_req_before_AHU_fan_compensation']
    distribution_requirement_basis:Basis


class NoControl(Source):
    mode:Literal['NO_CTRL']
    uncontrolled_boundary:Literal['no_heating_cooling_humidifier_or_steam_actuators_pass_through_upstream_NO_CTRL',
        'no_temperature_coils_independent_humidifier_no_thermal_setpoint',
        'internal_53a_54_67a_control_without_external_temperature_setpoint']


Control=Annotated[Constant | OutdoorCompensated | DistributionLoadCompensated | NoControl,Field(discriminator='mode')]


def oda_law_interpretation(control):
    printed=control.outdoor_temperature_law=='printed29b_additive'
    return dict(selected_source_law=control.outdoor_temperature_law,
        selected_expression='fe_plus_outdoor_plus_offset'if printed else 'fe_times_outdoor_plus_offset',
        primary_printed29b_operator='addition',
        interpretation_basis_sha256=control.law_interpretation_basis.sha256 if control.law_interpretation_basis is not None else None,
        legacy_unlabelled_source_requires_review=control.outdoor_temperature_law=='legacy_multiplicative_review_required',
        independent_normative_choice_accepted=False,authoritative_corrigendum_inferred=False,
        normative_interpretation_review_required=True)


def requirement(control,*,k,outdoor_c,fan_rise_k):
    """Internal, already validated source and actual same-hour fan inputs."""
    mode=control.mode
    if mode=='CONST':target=control.setpoint_temperature_c
    elif mode=='ODA_COMP':
        if control.outdoor_temperature_law=='printed29b_additive':
            raw=control.outdoor_temperature_slope+outdoor_c+control.temperature_offset_k
        else:raw=control.outdoor_temperature_slope*outdoor_c+control.temperature_offset_k
        if not math.isfinite(raw):raise ValueError('Číselně nereprezentovatelný požadavek regulátoru29b.')
        target=min(control.maximum_setpoint_temperature_c,max(control.minimum_setpoint_temperature_c,raw))
    elif mode=='LOAD_COMP':target=control.distribution_required_supply_temperature_c[k]
    else:target=None
    upstream=target-fan_rise_k if target is not None else None
    result=dict(method=METHOD,mode=mode,source_basis=control.source_basis.model_dump(mode='json'),
        required_final_supply_temperature_c=target,required_upstream_temperature_c=upstream,
        actual_same_supply_fan_temperature_rise_k=fan_rise_k,
        temperature_requirement_present=target is not None,
        distribution_load_request_derived_from_building=False,
        method_acceptance_inferred=False)
    if mode=='ODA_COMP':result['oda_temperature_law_interpretation']=oda_law_interpretation(control)
    return result


def summary(control,records):
    requests=[r['supply_temperature_control']['required_final_supply_temperature_c']for r in records]
    requests=[x for x in requests if x is not None]
    achieved=[r['actual_supply_temperature_c']for r in records if r['actual_supply_temperature_c']is not None]
    result=dict(method=METHOD,source=control.model_dump(mode='json'),
        minimum_requested_final_temperature_c=min(requests)if requests else None,
        maximum_requested_final_temperature_c=max(requests)if requests else None,
        minimum_attained_final_temperature_c=min(achieved)if achieved else None,
        maximum_attained_final_temperature_c=max(achieved)if achieved else None,
        actual_same_supply_fan_heat_accounted_once=True,
        uncontrolled_pass_through_is_not_a_temperature_requirement=control.mode=='NO_CTRL',
        distribution_load_request_derived_from_building=False,method_acceptance_inferred=False)
    if control.mode=='ODA_COMP':result['oda_temperature_law_interpretation']=oda_law_interpretation(control)
    if control.mode=='NO_CTRL'and control.uncontrolled_boundary!='no_heating_cooling_humidifier_or_steam_actuators_pass_through_upstream_NO_CTRL':
        result.update(internal_reheat_requirement67_kwh=math.fsum(r.get('internal_reheat_requirement67_kwh',0.)for r in records),
            unmet_internal_reheat67_kwh=math.fsum(r.get('unmet_internal_reheat67_kwh',0.)for r in records),
            actual_internal_reheat67_kwh=math.fsum(r['served_heating_kwh']for r in records),
            internal_reheat67_actual_source_capacity_not_ideal=True)
    return result
