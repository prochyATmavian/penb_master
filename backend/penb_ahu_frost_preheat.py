"""Source-owned indirect plate frost preheater47b/49 and electric90.

First bounded source: all outdoor, no ground exchanger, direct electrical
input entirely to this air. Thus literal90(outdoor reference) equals actual
useful preheat without guessing an efficiency or counting ground heat as
purchased electricity. Formal77 and actual free recovery remain distinct.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_m5_prescribed_energy as prescribed

METHOD='EN16798-5-1-source-owned-indirect-electric-frost-preheat47b-90-v1'
Fraction=Annotated[Number,Field(ge=0,le=1)]


class Source(Model):
    method:Literal['EN16798-5-1-source-owned-indirect-electric-frost-preheat47b-90-v1']
    source_basis:Basis
    maximum_electric_input_kw:Annotated[Number,Field(gt=0,le=1e6)]
    rating_basis:Basis
    operation_fraction:Fraction | Annotated[list[Fraction],Field(min_length=8760,max_length=8760)]
    runtime_basis:Basis
    generator_boundary:Literal['direct_electric_resistance_all_input_to_same_air_no_separate_loss_or_second_M3_heat']
    inlet_boundary:Literal['same_outdoor_air_without_ground_preheater_all_outdoor_fODA1',
        'same_outdoor_path_owned35_38_no_ground_actual_inlet_power_separate_literal90_quantity',
        'source_owned_ground_ODApreh_before_frost_actual_inlet_power_separate_literal90_quantity']
    formula47_boundary:Literal['printed47b_SUP_over_ETA_ratio_not_silently_inverted',
        'printed47b_owned35_SUP_fraction_over_effective_ETA_not_silently_inverted']
    control_electricity_boundary:Literal['controls91_separately_in_existing_unit_auxiliary_not_inferred_here']
    boundary_basis:Basis

    @model_validator(mode='after')
    def own_factor_boundary(self):
        old=self.inlet_boundary=='same_outdoor_air_without_ground_preheater_all_outdoor_fODA1'
        if old!=(self.formula47_boundary=='printed47b_SUP_over_ETA_ratio_not_silently_inverted'):
            raise ValueError('Předehřívač musí rozlišit původní fODA1 a vlastní35/38 ve47/90; nesmějí se potichu zaměnit.')
        return self


def uses_ground_inlet(source):
    return source.inlet_boundary=='source_owned_ground_ODApreh_before_frost_actual_inlet_power_separate_literal90_quantity'


def hour(source,*,k,before_c,required_hr_supply_c,extract_inlet_c,minimum_exhaust_c,
         supply_m3_h,extract_m3_h,rho_kg_m3,cp_kwh_kgk,
         minimum_outdoor_factor35=None,actual_outdoor_factor38=None,outdoor_temperature_c=None):
    if type(k)is not int or not 0<=k<8760:raise ValueError('Předehřívač potřebuje vlastní hodinu.')
    nums=[before_c,required_hr_supply_c,minimum_exhaust_c,supply_m3_h,extract_m3_h,rho_kg_m3,cp_kwh_kgk]
    if any(type(v)not in(int,float)or not math.isfinite(v)for v in nums)or min(supply_m3_h,extract_m3_h)<0 or min(rho_kg_m3,cp_kwh_kgk)<=0:
        raise ValueError('Předehřívač potřebuje konečné skutečné operandy vzduchu.')
    corrected=source.inlet_boundary!='same_outdoor_air_without_ground_preheater_all_outdoor_fODA1'
    if corrected:
        if any(v is None for v in (minimum_outdoor_factor35,actual_outdoor_factor38,outdoor_temperature_c)):
            raise ValueError('Vlastní47/90 potřebují skutečné35,38 a venkovní teplotu; nesmějí je doplnit jedničkou nebo vstupem po ventilátoru.')
        prescribed.finite(minimum_outdoor_factor35,actual_outdoor_factor38,outdoor_temperature_c)
        if min(minimum_outdoor_factor35,actual_outdoor_factor38)<=0:raise ValueError('Vlastní47/90 potřebují kladné doložené činitele.')
    elif any(v is not None and v!=1. for v in (minimum_outdoor_factor35,actual_outdoor_factor38)):
        raise ValueError('Původní předehřívač fODA1 nesmí převzít nejednotkový35/38 bez vlastního podkladu.')
    fraction=source.operation_fraction[k]if isinstance(source.operation_fraction,list)else source.operation_fraction
    capacity=source.maximum_electric_input_kw*fraction
    requested=None;need=0.;served=0.;temperature=before_c;derivative=0.;cs=0.
    if supply_m3_h and extract_m3_h:
        if type(extract_inlet_c)not in(int,float)or not math.isfinite(extract_inlet_c):
            raise ValueError('47b/49 potřebuje skutečný odtahový vstup včetně stejného ventilátoru.')
        ratio=prescribed.frost_ratio47_48(supply_m3_h=supply_m3_h,extract_m3_h=extract_m3_h,minimum35=minimum_outdoor_factor35)if corrected else supply_m3_h/extract_m3_h
        requested=required_hr_supply_c-max(0.,extract_inlet_c-minimum_exhaust_c)*ratio
        if not math.isfinite(requested):raise ValueError('47b nemá numericky reprezentovatelný skutečný požadavek.')
        cs=prescribed.capacity(rho_kg_m3,cp_kwh_kgk,supply_m3_h,actual_outdoor_factor38)[1]if corrected else rho_kg_m3*supply_m3_h*cp_kwh_kgk
        if not cs or not math.isfinite(cs):raise ValueError('Kladný proud nemá reprezentovatelnou tepelnou kapacitu předehřívače.')
        need=cs*max(requested-before_c,0.)
        if not math.isfinite(need):raise ValueError('90 nemá numericky reprezentovatelný skutečný požadavek.')
        served=min(need,capacity);temperature=before_c+served/cs
        if need>0 and served==need and extract_inlet_c>minimum_exhaust_c:derivative=-ratio
    unmet=max(need-served,0.)
    unmet_temperature=max(requested-temperature,0.)if requested is not None else 0.
    air_heat=cs*(temperature-before_c);error=math.fsum([served,-air_heat])
    budget=256*math.ulp(max(1.,abs(served),abs(air_heat)))
    if abs(error)>budget:raise ArithmeticError('Neuzavřená tepelná bilance skutečného předehřívače.')
    result=dict(method=METHOD,equation='47b/49/90a',requested_frost_inlet_temperature_c=requested,
        actual_before_preheater_temperature_c=before_c,
        actual_after_preheater_temperature_c=temperature if supply_m3_h else None,
        numeric_after_preheater_temperature_c=temperature,no_flow_temperature_is_not_attained=not supply_m3_h,
        actual_extract_inlet_temperature_c=extract_inlet_c,
        requested_useful_heat_kwh=need,actual_useful_heat_kwh=served,electricity90_kwh=served,
        unmet_useful_heat_kwh=unmet,unmet_frost_inlet_temperature_k=unmet_temperature,
        actual_runtime_fraction=fraction,available_useful_heat_kwh=capacity,
        derivative_by_actual_extract_inlet_k_k=derivative,
        actual_air_heat_increase_kwh=air_heat,preheater_air_electric_first_law_residual_kwh=error,
        air_electric_roundoff_budget_kwh=budget,
        useful_heat_already_in_upstream_air_not_second_M2_or_M3=True,
        controls_or_generator_efficiency_inferred=False,
        formal77_includes_preheater_but_free_extract_recovery_is_separate=True,
        requirements=['actual_frost_preheater_capacity_or_runtime_target_unmet']if unmet_temperature>1e-7 else [])
    if corrected:
        literal=prescribed.upstream76_or90(rho=rho_kg_m3,cp=cp_kwh_kgk,supply_m3_h=supply_m3_h,
            actual38=actual_outdoor_factor38,outdoor_c=outdoor_temperature_c,upstream_c=temperature,equation='90a')
        result.update(minimum35_used_in47=minimum_outdoor_factor35,actual38_used_for_same_actual_source_heat=actual_outdoor_factor38,
            prescribed_ratio47=ratio if supply_m3_h and extract_m3_h else None,
            actual_treated_outdoor_volume_m3=supply_m3_h*actual_outdoor_factor38,
            literal90_outdoor_reference_kwh=literal['signed_prescribed_energy_kwh'],
            actual90_minus_literal_outdoor_reference_kwh=served-literal['signed_prescribed_energy_kwh'],
            literal90_is_not_second_purchased_input=True,
            actual_source_inlet_and_outdoor_reference_are_separate=True)
        if uses_ground_inlet(source):
            result.update(owned_ground_inlet_not_purchased_again=True,
                ground_inlet_temperature_c=before_c,
                outdoor_temperature_reference_c=outdoor_temperature_c)
    return result
