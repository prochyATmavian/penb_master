"""EN16798-5-1 51/52, own extract evaporator before the same recovery.

The selected psychrometric algorithm is a liquid moist-air energy root
(ASHRAE SI relation, official PsychroLib GetHumRatioFromTWetBulb), with
the existing ISO52016 saturation curve. It is an explicit source choice,
not a claim that the erroneous bibliography[5] prescribes that curve.
No ice/wet-bulb below zero, hidden room water, extra fan or ideal capacity.
"""
import math
from typing import Annotated, Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_humidity_path as moisture

METHOD='EN16798-5-1-source-owned-extract-adiabatic51-52-v1'
Nonnegative=Annotated[Number,Field(ge=0,le=1e7)]
Fraction=Annotated[Number,Field(ge=0,le=1)]
Temperature=Annotated[Number,Field(ge=-80,le=80)]
YearFraction=Fraction | Annotated[list[Fraction],Field(min_length=8760,max_length=8760)]
YearEnergy=Nonnegative | Annotated[list[Nonnegative],Field(min_length=8760,max_length=8760)]
YearTemperature=Temperature | Annotated[list[Temperature],Field(min_length=8760,max_length=8760)]


class Source(Model):
    method:Literal['EN16798-5-1-source-owned-extract-adiabatic51-52-v1']
    source_basis:Basis
    physical_evaporator_id:str=Field(min_length=1,max_length=100)
    efficiency:Fraction
    efficiency_basis:Basis
    maximum_evaporation_kg_h:Nonnegative
    rating_basis:Basis
    operation_fraction:YearFraction
    operation_basis:Basis
    required_supply_distribution_inlet_temperature_c:YearTemperature
    distribution_temperature_requirement_basis:Basis
    wet_bulb_method:Literal['ASHRAE_SI_liquid_energy_equation_with_ISO52016_saturation_iterated']
    psychrometric_basis:Basis
    position:Literal['after_distribution_and_any_upstream_ETA_fan_before_same_HR']
    position_basis:Basis
    temperature_symbols_interpretation:Literal['printed51_distribution_state_no_upstream_extract_fan_heat',
        'source_declared51_52_on_actual_after_fan_state_normative_review_required']
    auxiliary_energy_boundary:Literal['extract_adiabatic_auxiliary_already_in_same_unit87_not_added_again']
    existing_auxiliary_allocation_kwh:YearEnergy
    auxiliary_basis:Basis
    water_boundary:Literal['actual_external_evaporated_water_at_ETA_not_extra_room_source_no_liquid_carryover']
    water_basis:Basis


def at(value,k):return value[k]if isinstance(value,list)else value


def saturation_derivative(t,pressure):
    p=moisture.saturation_pressure_pa(t)
    dp=p*17.62*243.12/(243.12+t)**2
    return .622*pressure*dp/(pressure-p)**2


def wet_bulb(t,x,pressure=101325.):
    """Independent bisection, no humidity clipping; returns exact local dTw/dT.

    f=(2501-2.326Tw)Ws(Tw)-1.006(T-Tw)
      -x(2501+1.86T-4.186Tw)=0, using one declared vapour curve.
    """
    if not all(type(v)in(int,float)and math.isfinite(v)for v in (t,x,pressure))or not 0<=t<=80 or x<0:
        raise ValueError('Kapalný mokrý teploměr potřebuje konečný nezáporný skutečný stav v oblasti0–80°C.')
    xs=moisture.humidity_ratio(t,100.,pressure)
    if x>xs:raise ValueError('Vstup mokrého teploměru je přesycený; nelze oříznout jeho vodu.')
    def f(w):
        return (2501.-2.326*w)*moisture.humidity_ratio(w,100.,pressure)-1.006*(t-w)-x*(2501.+1.86*t-4.186*w)
    if f(0.)>0:raise ValueError('Mokrý teploměr leží pod0°C; kapalná větev nepředstírá ledový výpočet.')
    lo,hi=0.,t
    for _ in range(80):
        mid=(lo+hi)/2
        if mid==lo or mid==hi:break
        if f(mid)>0:hi=mid
        else:lo=mid
    w=(lo+hi)/2;ws=moisture.humidity_ratio(w,100.,pressure)
    fw=-2.326*ws+(2501.-2.326*w)*saturation_derivative(w,pressure)+1.006+4.186*x
    return dict(temperature_c=w,saturation_x=ws,derivative_by_dry_temperature=(1.006+1.86*x)/fw,
        energy_equation_residual_kj_kg=f(w),pressure_pa=pressure)


def hour(source,*,k,before_extract_c,before_extract_x,before_supply_c,
         recovery_efficiency,supply_m3_h,extract_m3_h,rho_kg_m3,cp_kwh_kgk):
    if type(k)is not int or not 0<=k<8760:raise ValueError('Odvodní51/52 potřebují skutečnou hodinu.')
    nums=(before_supply_c,recovery_efficiency,supply_m3_h,extract_m3_h,rho_kg_m3,cp_kwh_kgk)
    if not all(type(v)in(int,float)and math.isfinite(v)for v in nums)or not 0<=recovery_efficiency<=1 or min(supply_m3_h,extract_m3_h)<0 or min(rho_kg_m3,cp_kwh_kgk)<=0:
        raise ValueError('Odvodní51/52 potřebují konečné skutečné průtoky a vlastní účinnost.')
    if extract_m3_h and (before_extract_c is None or before_extract_x is None or not all(math.isfinite(v)for v in (before_extract_c,before_extract_x))or before_extract_x<0):
        raise ValueError('Skutečný odtah potřebuje vlastní vstupní teplotu a vodu.')
    target=at(source.required_supply_distribution_inlet_temperature_c,k)
    fraction=at(source.operation_fraction,k);mass=rho_kg_m3*extract_m3_h
    r=dict(method=METHOD,equation='51b/52b',required_supply_distribution_inlet_temperature_c=target,
        actual_extract_before_temperature_c=before_extract_c,actual_extract_before_humidity_ratio_kg_kg=before_extract_x,
        actual_extract_after_temperature_c=before_extract_c,actual_extract_after_humidity_ratio_kg_kg=before_extract_x,
        desired_extract_temperature51_c=None,requested_evaporation_kg_h=0.,actual_evaporated_water_kg_h=0.,
        unmet_evaporation_kg_h=0.,signed_extract_sensible_change_kwh=0.,
        derivative_by_before_extract_temperature=1. if extract_m3_h else 0.,
        existing_auxiliary_allocation_kwh=at(source.existing_auxiliary_allocation_kwh,k),
        additional_electricity_kwh=0.,wet_bulb=None,requirements=[])
    r['after_fan_51_interpretation_review_required']=source.temperature_symbols_interpretation=='source_declared51_52_on_actual_after_fan_state_normative_review_required'
    if not supply_m3_h or not extract_m3_h or not fraction or not recovery_efficiency or not source.efficiency:return r
    demand=before_supply_c+(target-before_supply_c)/recovery_efficiency
    if demand>=before_extract_c:return r
    if before_extract_x>moisture.humidity_ratio(before_extract_c,100.,101325.)+1e-12:
        r['requirements'].append('extract_adiabatic_inlet_phase_method_required');return r
    try:wb=wet_bulb(before_extract_c,before_extract_x)
    except ValueError:
        r['requirements'].append('extract_adiabatic_liquid_wet_bulb_domain_required');return r
    r['wet_bulb']=wb;delta=before_extract_c-wb['temperature_c']
    # A saturated inlet has no evaporative cooling potential (52's limit).
    if delta<=1e-12:return r
    minimum=before_extract_c-source.efficiency*delta
    desired=max(demand,minimum)
    ddesired=(1.-source.efficiency+source.efficiency*wb['derivative_by_dry_temperature'])if minimum>=demand else 0.
    slope=(wb['saturation_x']-before_extract_x)/delta
    dslope=(saturation_derivative(wb['temperature_c'],101325.)*wb['derivative_by_dry_temperature']*delta-
        (wb['saturation_x']-before_extract_x)*(1.-wb['derivative_by_dry_temperature']))/delta**2
    requested=mass*slope*(before_extract_c-desired)
    capacity=source.maximum_evaporation_kg_h*fraction
    actual=min(requested,capacity)
    if actual<requested:
        after=before_extract_c-actual/(mass*slope)
        derivative=1.+actual*dslope/(mass*slope**2)
        r['requirements'].append('extract_adiabatic_evaporation_capacity_unmet')
    else:after=desired;derivative=ddesired
    x=before_extract_x+actual/mass
    if x>moisture.humidity_ratio(after,100.,101325.)+1e-12:
        r['requirements'].append('extract_adiabatic_attained_phase_method_required')
    r.update(equation='51a/52a',desired_extract_temperature51_c=desired,
        actual_extract_after_temperature_c=after,actual_extract_after_humidity_ratio_kg_kg=x,
        requested_evaporation_kg_h=requested,actual_evaporated_water_kg_h=actual,unmet_evaporation_kg_h=requested-actual,
        signed_extract_sensible_change_kwh=mass*cp_kwh_kgk*(after-before_extract_c),
        derivative_by_before_extract_temperature=derivative)
    if not all(math.isfinite(r[key])for key in ('requested_evaporation_kg_h','actual_evaporated_water_kg_h','signed_extract_sensible_change_kwh','derivative_by_before_extract_temperature')):
        raise ValueError('Odvodní51/52 překročily konečný číselný rozsah.')
    return r
