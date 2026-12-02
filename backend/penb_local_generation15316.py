"""Bounded EN15316-4-8:2019 local/air/radiant heating source components.

The original corrected-coefficient port remains stable. Additional typed
methods use the supplied replacement photographs of printed23 and31 to
derive losses and selected ON/OFF/modulating energy balances. Source issues
and interpretation choices are explicit, never fitted to vendor results.
No existing boiler/HP/CHP/default source is changed by this opt-in module.
"""
from __future__ import annotations
import hashlib
import json
import math
from numbers import Real
from pathlib import Path
from typing import Annotated, Literal
from pydantic import BeforeValidator, Field, model_validator
from .models import Model
from .penb_normative import Basis

SOURCE_SHA256='e0d5f70ad8668f14d0d49b836f5393b74ffb55cb797b806556895d07ec585ac2'
METHOD='CSN-EN15316-4-8:2019-corrected-ONOFF-zero-useful-auxiliary-v1'
STOVE_METHOD='CSN-EN15316-4-8:2019-room-led-noncondensing-stove-v1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
REPAIRED_SOURCE_SHA256='d70ef178be4a57ecf301129e83c2e7f44946dccc5acc5a33227c792310b5e6fe'
REPLACEMENT_PHOTO_SHA256={
    'printed23':'5bcd2b7750639aeb724da13699b4a9abf4257a25ae520442ba271e599bb4b4e9',
    'printed31':'47ed132b4e21575eddced1b795812ac26c2d1e1aba62b6246c6c4428f780d5c2'}
LOSS_METHOD='CSN-EN15316-4-8:2019-source-derived-losses-Eq13-26-v1'
DERIVED_ONOFF_METHOD='CSN-EN15316-4-8:2019-source-derived-ONOFF-Eq11-40-zero-useful-aux-v1'
MOD_CORRECTION_METHOD='CSN-EN15316-4-8:2019-source-derived-modulation-Eq49-57-v1'
MOD_GENERATOR_METHOD='CSN-EN15316-4-8:2019-source-derived-modulating-generator-zero-useful-aux-v1'
PROFILE_METHOD='CSN-EN15316-4-8:2019-local-generator-physical-profile-auxiliary-v2'
INTERVAL_METHOD='CSN-EN15316-4-8:2019-local-generator-conservative-hourly-auxiliary-v2'
PROFILE_METHOD_TR='CSN-EN15316-4-8:2019-local-generator-TR15316-6-9-AnnexB-profile-v3'
INTERVAL_METHOD_TR='CSN-EN15316-4-8:2019-local-generator-TR15316-6-9-AnnexB-hourly-v3'
TR_ANNEX_B_BUNDLE_SHA256='d5755937d81f80b0f0a133883fa5ad2820feb2bbba0a70e83dd5e465930b21fc'
TR_ANNEX_B_REVIEW_SHA256='23b255117f652cfb2a2b8b72e79112da7f7deff620fec45dc5d2dc9f09f629ef'
INTERPRETATION_RESEARCH_SHA256='2c70d144b1955f2a7c8a5da4396a9fa4a6c529e39957bbfbceabe2f9efd8a668'


def _finite(value):
    if isinstance(value,bool) or not isinstance(value,Real) or not math.isfinite(float(value)):
        raise ValueError('A finite numeric source operand is required.')
    return float(value)


Number=Annotated[float,BeforeValidator(_finite)]
Nonnegative=Annotated[Number,Field(ge=0)]
Power=Annotated[Number,Field(gt=0,le=1e6)]
Fraction=Annotated[Number,Field(ge=0,le=1)]
Identifier=Annotated[str,Field(min_length=1,max_length=150)]
Zero=Annotated[Literal[0.0],BeforeValidator(_finite)]


def _plain(value):
    return value.model_dump(mode='json') if hasattr(value,'model_dump') else value


def digest(value):
    return hashlib.sha256(json.dumps(_plain(value),ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


class CorrectedOnOff(Model):
    method:Literal['CSN-EN15316-4-8:2019-corrected-ONOFF-zero-useful-auxiliary-v1']
    system_id:Identifier
    source_basis:Basis
    corrected_coefficients_basis:Basis
    operating_budget_basis:Basis
    equipment_kind:Literal['air_heater','luminous_radiant','radiant_tube','local_stove']
    fuel_carrier:Identifier
    fuel_energy_basis:Literal['net_calorific_value']
    nominal_fuel_input_kw:Power
    corrected_on_loss_percent:Annotated[Number,Field(ge=-20,lt=100)]
    corrected_off_loss_percent:Annotated[Number,Field(ge=0,le=100)]
    required_useful_heat_kwh:Nonnegative
    interval_hours:Annotated[Number,Field(gt=0,le=8760)]
    available_operation_hours:Annotated[Number,Field(ge=0,le=8760)]
    burner_auxiliary_kw:Nonnegative
    blower_auxiliary_kw:Nonnegative
    standby_auxiliary_kw:Nonnegative
    # Eq37 contains Qbr/Qout. Only this explicitly bounded zero-useful-aux
    # route is accepted here; no guessed rearrangement of the source term.
    useful_auxiliary_heat_fraction:Zero
    useful_auxiliary_boundary_basis:Basis

    @model_validator(mode='after')
    def runtime(self):
        if self.available_operation_hours>self.interval_hours:
            raise ValueError('Heater operating availability exceeds its actual source interval.')
        return self


def calculate_onoff(request:CorrectedOnOff|dict):
    r=CorrectedOnOff.model_validate(_plain(request));t=r.available_operation_hours
    full=r.nominal_fuel_input_kw*t
    aon=r.corrected_on_loss_percent/100.;aoff=r.corrected_off_loss_percent/100.
    maximum=full*(1-aon)  # Eq33; useful auxiliaries explicitly zero
    delivered=min(r.required_useful_heat_kwh,maximum)  # Eq34/35, never hides shortfall
    # Exact algebraic Eq37 with all useful auxiliary terms zero. It avoids
    # an unnecessary 0/0 at Qout=0; there is no changed numerical method.
    beta=(1. if delivered==maximum else (delivered/full+aoff)/(1-aon+aoff)) if full else 0.
    if beta < 0 or beta > 1+32*math.ulp(1.):
        raise ValueError('Source coefficients produce an invalid ON/OFF operating fraction.')
    on=beta*t;off=t-on;fuel=on*r.nominal_fuel_input_kw
    on_loss=fuel*aon;off_loss=r.nominal_fuel_input_kw*off*aoff
    aux=r.burner_auxiliary_kw*on+r.blower_auxiliary_kw*t+r.standby_auxiliary_kw*off
    balance=fuel-on_loss-off_loss-delivered
    return dict(method=METHOD,source_norm_sha256=SOURCE_SHA256,
        implementation_sha256=IMPLEMENTATION_SHA256,input_sha256=digest(r),
        system_id=r.system_id,fuel_carrier=r.fuel_carrier,fuel_energy_basis=r.fuel_energy_basis,
        maximum_useful_heat_kwh=maximum,useful_heat_delivered_kwh=delivered,
        unmet_useful_heat_kwh=r.required_useful_heat_kwh-delivered,
        load_fraction=beta,burner_on_hours=on,burner_off_hours=off,
        fuel_input_kwh=fuel,auxiliary_electricity_kwh=aux,
        corrected_on_loss_kwh=on_loss,corrected_off_loss_kwh=off_loss,
        recoverable_heat_kwh=0.,energy_balance_residual_kwh=balance,
        whole_interval_fuel_efficiency=(delivered/fuel if fuel else None),
        corrected_loss_derivation_in_this_module=False,
        purpose_allocation_and_Czech_reference_acceptance_required=True,
        whole_PENB_accepted=False,can_issue=False)


def forced_ventilation(spec_flow_m3_h_per_kw,nominal_input_kw,exhaust_c,outdoor_c,mode):
    """Eq16-24 in explicit W/kW/% units; cp=.34Wh/(m3K), Table8.

    These are additional heater-induced flows, not the base building hygienic
    flow. The caller must prevent duplicate ventilation posting in M2.
    """
    q,p,tex,te=map(_finite,(spec_flow_m3_h_per_kw,nominal_input_kw,exhaust_c,outdoor_c))
    if q<0 or p<=0 or tex<te:raise ValueError('Selected heating ventilation loss requires q>=0,P>0,Tex>=Te.')
    if mode not in {'flue_connected_none','interlocked','not_interlocked'}:
        raise ValueError('Declare the actual additional ventilation-to-burner interlock.')
    watts=q*p*.34*(tex-te) if mode!='flue_connected_none' else 0.
    percent=100.*(watts/1000.)/p
    return dict(induced_airflow_m3_h=q*p if mode!='flue_connected_none' else 0.,
        heat_loss_w=watts,on_loss_percent=percent,
        off_loss_percent=percent if mode=='not_interlocked' else 0.,
        air_capacity_wh_m3k=.34,not_a_building_air_capacity_default=True)


def exhaust_temperature(indoor_c,radiant_air_reduction_k,room_height_m,vertical_gradient_k_m):
    """Eq18; independent source/measurement definitions remain required."""
    t,d,h,g=map(_finite,(indoor_c,radiant_air_reduction_k,room_height_m,vertical_gradient_k_m))
    if h<=0:raise ValueError('Room height must be positive.')
    return t-d+h*g


def corrected_envelope_loss_percent(raw_loss_percent,location_correction):
    """Eq25; the factor/source is not selected automatically from AnnexB."""
    loss,factor=map(_finite,(raw_loss_percent,location_correction))
    if loss<0 or not 0<=factor<=1:raise ValueError('Use a declared nonnegative envelope loss and location factor0..1.')
    return loss*factor


def condensation_recovery_percent(lhv_combustion_efficiency):
    """Eq26: percent-scale gain; do not also subtract negative chimney loss."""
    eta=_finite(lhv_combustion_efficiency)
    if not 0<eta<=1.2:raise ValueError('Declare a positive LHV efficiency ratio, not percent.')
    return max(100.*eta-100.,0.)


class LocalStove(Model):
    method:Literal['CSN-EN15316-4-8:2019-room-led-noncondensing-stove-v1']
    system_id:Identifier
    source_basis:Basis
    product_rating_basis:Basis
    operating_budget_basis:Basis
    fuel_carrier:Identifier
    fuel_energy_basis:Literal['net_calorific_value']
    nominal_room_output_kw:Power
    nominal_water_output_kw:Nonnegative
    combustion_efficiency:Annotated[Number,Field(gt=0,le=1)]
    room_heat_required_kwh:Nonnegative
    interval_hours:Annotated[Number,Field(gt=0,le=8760)]
    available_operation_hours:Annotated[Number,Field(ge=0,le=8760)]
    burner_auxiliary_kw:Nonnegative
    blower_auxiliary_kw:Nonnegative
    standby_auxiliary_kw:Nonnegative
    useful_auxiliary_heat_fraction:Zero
    useful_auxiliary_boundary_basis:Basis
    additional_forced_ventilation:Literal['absent_flue_connected_appliance']
    water_output_control:Literal['room_led_proportional_no_independent_water_dispatch_no_auto_feed_limit']


def stove_output_parameters(room_output_kw, water_output_kw, combustion_efficiency):
    """Equations 77, 78 and 80, with the rated fuel input on LHV."""
    fuel_power = (room_output_kw + water_output_kw) / combustion_efficiency
    return fuel_power, room_output_kw / fuel_power, water_output_kw / room_output_kw


def calculate_stove(request:LocalStove|dict):
    r=LocalStove.model_validate(_plain(request))
    fuel_power,air_eta,water_ratio=stove_output_parameters(
        r.nominal_room_output_kw,r.nominal_water_output_kw,r.combustion_efficiency)
    interval=CorrectedOnOff(method=METHOD,system_id=r.system_id,source_basis=r.source_basis,
        corrected_coefficients_basis=r.product_rating_basis,operating_budget_basis=r.operating_budget_basis,
        equipment_kind='local_stove',fuel_carrier=r.fuel_carrier,fuel_energy_basis=r.fuel_energy_basis,
        nominal_fuel_input_kw=fuel_power,corrected_on_loss_percent=100.*(1-air_eta),
        corrected_off_loss_percent=0.,required_useful_heat_kwh=r.room_heat_required_kwh,
        interval_hours=r.interval_hours,available_operation_hours=r.available_operation_hours,
        burner_auxiliary_kw=r.burner_auxiliary_kw,blower_auxiliary_kw=r.blower_auxiliary_kw,
        standby_auxiliary_kw=r.standby_auxiliary_kw,useful_auxiliary_heat_fraction=0.,
        useful_auxiliary_boundary_basis=r.useful_auxiliary_boundary_basis)
    result=calculate_onoff(interval)
    air=result['useful_heat_delivered_kwh']
    water=air*water_ratio  # Eq80, not a second fuel demand
    combustion_loss=result['fuel_input_kwh']-air-water
    return dict(method=STOVE_METHOD,source_norm_sha256=SOURCE_SHA256,
        implementation_sha256=IMPLEMENTATION_SHA256,input_sha256=digest(r),
        nominal_fuel_input_kw=fuel_power,room_only_efficiency=air_eta,
        room_heat_delivered_kwh=air,room_heat_unmet_kwh=result['unmet_useful_heat_kwh'],
        available_water_heat_kwh=water,water_heat_is_not_independently_dispatched=True,
        fuel_input_kwh=result['fuel_input_kwh'],fuel_energy_basis=r.fuel_energy_basis,
        auxiliary_electricity_kwh=result['auxiliary_electricity_kwh'],
        combustion_loss_kwh=combustion_loss,
        energy_balance_residual_kwh=result['fuel_input_kwh']-air-water-combustion_loss,
        onoff_source_book=result,
        water_recipient_and_surplus_treatment_require_separate_system_balance=bool(water),
        whole_PENB_accepted=False,can_issue=False)


def _derived_provenance():
    return dict(original_norm_sha256=SOURCE_SHA256,repaired_norm_sha256=REPAIRED_SOURCE_SHA256,
        replacement_photo_sha256=dict(REPLACEMENT_PHOTO_SHA256),
        implementation_sha256=IMPLEMENTATION_SHA256,
        current_Czech_national_parameter_selection_accepted=False)


class FuelInputRating(Model):
    source_basis:Basis
    quantity_unit:Literal['kg','m3']
    measured_quantity_per_hour:Nonnegative
    net_calorific_value_kwh_per_quantity:Power
    fuel_energy_basis:Literal['net_calorific_value']


def fuel_input_rating(request:FuelInputRating|dict):
    """Eq3/41, matched quantity basis only: quantity/h * kWh/quantity = kW."""
    r=FuelInputRating.model_validate(_plain(request))
    return dict(nominal_fuel_input_kw=r.measured_quantity_per_hour*r.net_calorific_value_kwh_per_quantity,
        quantity_unit=r.quantity_unit,fuel_energy_basis=r.fuel_energy_basis,
        source_basis=r.source_basis.model_dump(mode='json'),input_sha256=digest(r),
        source_provenance=_derived_provenance(),can_issue=False)


class HeaterVentilation(Model):
    source_basis:Basis
    mode:Literal['flue_connected_none','interlocked','not_interlocked']
    specific_flow_m3_h_per_kw:Nonnegative
    exhaust_temperature_c:Annotated[Number,Field(ge=-50,le=200)]
    outdoor_temperature_c:Annotated[Number,Field(ge=-50,le=50)]
    allocation:Literal['generator_only_not_duplicated_in_M2']


class LossFactorRequest(Model):
    method:Literal['CSN-EN15316-4-8:2019-source-derived-losses-Eq13-26-v1']
    source_basis:Basis
    product_basis:Basis
    operating_basis:Basis
    equipment_kind:Literal['air_heater','luminous_radiant','radiant_tube']
    fuel_energy_basis:Literal['net_calorific_value']
    nominal_fuel_input_kw:Power
    chimney_loss_on_percent:Annotated[Number,Field(ge=0,le=100)]
    chimney_loss_basis:Literal['sensible_only_excluding_condensation']
    actual_air_temperature_c:Annotated[Number,Field(ge=-50,le=100)]
    test_air_temperature_c:Annotated[Number,Field(ge=-50,le=100)]
    air_temperature_definition:Literal['radiant_room_air','air_heater_inlet_air','air_heater_room_setpoint']
    temperature_correction_percent_points_per_k:Number
    chimney_load_exponent:Annotated[Number,Field(ge=0,le=1)]
    load_fraction:Annotated[Number,Field(gt=0,le=1)]
    envelope_loss_percent:Annotated[Number,Field(ge=0,le=100)]
    envelope_location_factor:Fraction
    pilot_loss_percent:Annotated[Number,Field(ge=0,le=100)]
    combustion_efficiency_lhv:Annotated[Number,Field(gt=0,le=1.2)]
    ventilation:HeaterVentilation

    @model_validator(mode='after')
    def physical_definitions(self):
        radiant=self.equipment_kind in {'luminous_radiant','radiant_tube'}
        if radiant!=(self.air_temperature_definition=='radiant_room_air'):
            raise ValueError('Use room air for radiant heaters and the sourced inlet/setpoint definition for air heaters.')
        return self


def _chimney(raw,actual,test,coefficient,beta,exponent):
    value=(raw+(actual-test)*coefficient)*beta**exponent  # Eq15/52
    if not math.isfinite(value) or value<0:
        raise ValueError('Sensible chimney loss is negative/nonfinite; check actual/test temperature and percentage-point coefficient.')
    return value


def derive_loss_factors(request:LossFactorRequest|dict):
    r=LossFactorRequest.model_validate(_plain(request));v=r.ventilation
    chimney=_chimney(r.chimney_loss_on_percent,r.actual_air_temperature_c,
        r.test_air_temperature_c,r.temperature_correction_percent_points_per_k,
        r.load_fraction,r.chimney_load_exponent)
    # A flue-connected appliance has no additional ventilation term Eq23/24;
    # irrelevant outdoor/exhaust ordering must not invent a summer blocker.
    ventilation=(dict(induced_airflow_m3_h=0.,heat_loss_w=0.,on_loss_percent=0.,off_loss_percent=0.,
        air_capacity_wh_m3k=.34,not_a_building_air_capacity_default=True)
        if v.mode=='flue_connected_none' else forced_ventilation(v.specific_flow_m3_h_per_kw,
            r.nominal_fuel_input_kw,v.exhaust_temperature_c,v.outdoor_temperature_c,v.mode))
    envelope=corrected_envelope_loss_percent(r.envelope_loss_percent,r.envelope_location_factor)
    condensation=condensation_recovery_percent(r.combustion_efficiency_lhv)
    on=chimney+ventilation['on_loss_percent']+envelope-condensation  # Eq13
    off=r.pilot_loss_percent+ventilation['off_loss_percent']  # Eq14
    if not -20<=on<100 or not 0<=off<=100:
        raise ValueError('Derived losses are outside the supported physical ON/OFF coefficient domain.')
    return dict(method=LOSS_METHOD,input_sha256=digest(r),source_provenance=_derived_provenance(),
        load_fraction=r.load_fraction,nominal_fuel_input_kw=r.nominal_fuel_input_kw,
        corrected_chimney_on_loss_percent=chimney,corrected_envelope_loss_percent=envelope,
        recovered_condensation_percent=condensation,ventilation=ventilation,
        corrected_on_loss_percent=on,corrected_off_loss_percent=off,
        coefficients_are_percent_not_ratio=True,chimney_excludes_condensation=True,
        whole_PENB_accepted=False,can_issue=False)


class GeneratorBudget(Model):
    system_id:Identifier
    fuel_carrier:Identifier
    source_basis:Basis
    operating_budget_basis:Basis
    required_useful_heat_kwh:Nonnegative
    interval_hours:Annotated[Number,Field(gt=0,le=8760)]
    available_operation_hours:Annotated[Number,Field(ge=0,le=8760)]
    burner_auxiliary_kw:Nonnegative
    blower_auxiliary_kw:Nonnegative
    standby_auxiliary_kw:Nonnegative
    useful_auxiliary_heat_fraction:Zero
    useful_auxiliary_boundary_basis:Basis

    @model_validator(mode='after')
    def runtime(self):
        if self.available_operation_hours>self.interval_hours:
            raise ValueError('Generator availability exceeds the actual calculation interval.')
        return self


class DerivedOnOff(GeneratorBudget):
    method:Literal['CSN-EN15316-4-8:2019-source-derived-ONOFF-Eq11-40-zero-useful-aux-v1']
    loss_factors:LossFactorRequest

    @model_validator(mode='after')
    def nominal_boundary(self):
        if self.loss_factors.load_fraction!=1.:
            raise ValueError('Pass full-load product conditions; the generator computes its own actual cycling load.')
        return self


def _cycle(power,t,delivered,coefficients,*,denominator_offset=0.):
    """Eq36/37 or60/61 at explicit zero useful-auxiliary heat.

    The fixed point is continued beyond the standard's beta<0.001 stopping
    condition until the separately reported energy residual is also small.
    Invalid/nonconvergent operands fail; no clipping/fitted efficiency is used.
    """
    if not t:return dict(beta=0.,iterations=0,coefficients=coefficients(1.),balance_residual_kwh=0.,energy_balance_closed=True)
    full=power*t;beta=max(delivered/full,1e-15)
    history=[]
    for iteration in range(1,10001):
        factors=coefficients(beta)
        on=factors['corrected_on_loss_percent']/100.;off=factors['corrected_off_loss_percent']/100.
        new=(delivered/full+off)/(1+denominator_offset-on+off)
        if not math.isfinite(new) or not 0<=new<=1+1e-12:
            raise ValueError('The sourced ON/OFF fixed point leaves its physical load interval.')
        new=min(new,1.) if new>1. else new
        final=coefficients(max(new,1e-15))
        reconstructed=full*(new*(1-final['corrected_on_loss_percent']/100.)-(1-new)*final['corrected_off_loss_percent']/100.)
        residual=reconstructed-delivered
        history.append(dict(iteration=iteration,beta=new,beta_change=abs(new-beta),energy_residual_kwh=residual))
        energy_closed=abs(residual)<max(1e-10,full*1e-12)
        if abs(new-beta)<1e-12 and (energy_closed or denominator_offset):
            return dict(beta=new,iterations=iteration,coefficients=final,balance_residual_kwh=residual,
                energy_balance_closed=energy_closed,standard_beta_tolerance_met=True,iteration_trace=history,
                explicit_source_denominator_offset=denominator_offset)
        beta=max(new,1e-15)
    raise ValueError('Source ON/OFF load iteration failed to converge; no efficiency may be substituted.')


def _budget_result(r,power,maximum,cycle):
    beta=cycle['beta'];t=r.available_operation_hours;on=beta*t;off=t-on
    fuel=power*on;f=cycle['coefficients'];delivered=min(r.required_useful_heat_kwh,maximum)
    loss_on=fuel*f['corrected_on_loss_percent']/100.
    loss_off=power*off*f['corrected_off_loss_percent']/100.
    return dict(system_id=r.system_id,fuel_carrier=r.fuel_carrier,fuel_energy_basis='net_calorific_value',
        maximum_useful_heat_kwh=maximum,useful_heat_delivered_kwh=delivered,
        unmet_useful_heat_kwh=r.required_useful_heat_kwh-delivered,nominal_fuel_input_kw=power,
        fuel_input_kwh=fuel,auxiliary_electricity_kwh=r.burner_auxiliary_kw*on+r.blower_auxiliary_kw*t+r.standby_auxiliary_kw*off,
        burner_on_hours=on,burner_off_hours=off,load_fraction=beta,
        corrected_on_loss_kwh=loss_on,corrected_off_loss_kwh=loss_off,
        energy_balance_residual_kwh=fuel-loss_on-loss_off-delivered,
        source_output_target_kwh=delivered,
        energy_balance_reconstructed_useful_heat_kwh=fuel-loss_on-loss_off,
        whole_interval_fuel_efficiency=(delivered/fuel if fuel else None),
        recoverable_heat_kwh=0.,cycle_source_book=cycle)


def calculate_derived_onoff(request:DerivedOnOff|dict):
    r=DerivedOnOff.model_validate(_plain(request));p=r.loss_factors.nominal_fuel_input_kw
    def factors(beta):
        return derive_loss_factors(r.loss_factors.model_copy(update={'load_fraction':beta}))
    full=factors(1.);maximum=p*r.available_operation_hours*(1-full['corrected_on_loss_percent']/100.)
    cycle=_cycle(p,r.available_operation_hours,min(r.required_useful_heat_kwh,maximum),factors)
    return dict(method=DERIVED_ONOFF_METHOD,input_sha256=digest(r),source_provenance=_derived_provenance(),
        **_budget_result(r,p,maximum,cycle),corrected_loss_derivation_in_this_module=True,
        purpose_allocation_and_Czech_reference_acceptance_required=True,whole_PENB_accepted=False,can_issue=False)


class ModulationCorrections(Model):
    method:Literal['CSN-EN15316-4-8:2019-source-derived-modulation-Eq49-57-v1']
    source_basis:Basis
    minimum_product_basis:Basis
    maximum:LossFactorRequest
    minimum_fuel_input_kw:Power
    minimum_chimney_loss_on_percent:Annotated[Number,Field(ge=0,le=100)]
    minimum_combustion_efficiency_lhv:Annotated[Number,Field(gt=0,le=1.2)]
    minimum_cycling_load_fraction:Annotated[Number,Field(gt=0,le=1)]
    minimum_burner_auxiliary_kw:Nonnegative
    minimum_blower_auxiliary_kw:Nonnegative
    useful_auxiliary_heat_fraction:Fraction
    auxiliary_utilization_basis:Basis
    available_operation_hours:Annotated[Number,Field(ge=0,le=8760)]

    @model_validator(mode='after')
    def minimum_rating(self):
        if self.minimum_fuel_input_kw>=self.maximum.nominal_fuel_input_kw:
            raise ValueError('Minimum modulating fuel input must be positive and strictly below maximum fuel input.')
        if self.maximum.load_fraction!=1.:
            raise ValueError('Maximum operating loss must use full load beta=1; minimum cycling beta is separate.')
        return self


def derive_modulation_corrections(request:ModulationCorrections|dict):
    r=ModulationCorrections.model_validate(_plain(request));m=r.maximum
    full=derive_loss_factors(m);k=r.minimum_fuel_input_kw/m.nominal_fuel_input_kw  # Eq42
    chimney=_chimney(r.minimum_chimney_loss_on_percent,m.actual_air_temperature_c,
        m.test_air_temperature_c,m.temperature_correction_percent_points_per_k,
        r.minimum_cycling_load_fraction,m.chimney_load_exponent)  # Eq52
    cond=condensation_recovery_percent(r.minimum_combustion_efficiency_lhv)  # Eq53
    minimum_on=chimney+(full['ventilation']['on_loss_percent']+full['corrected_envelope_loss_percent'])/k-cond  # Eq50
    minimum_off=(m.pilot_loss_percent+full['ventilation']['off_loss_percent'])/k  # Eq51
    if not -20<=minimum_on<100 or not 0<=minimum_off<=100:
        raise ValueError('Derived minimum-load coefficients exceed the supported physical coefficient domain.')
    ton=r.minimum_cycling_load_fraction*r.available_operation_hours  # Eq45
    burner=r.minimum_burner_auxiliary_kw*ton  # Eq54
    blower=r.minimum_blower_auxiliary_kw*r.available_operation_hours  # Eq56
    return dict(method=MOD_CORRECTION_METHOD,input_sha256=digest(r),source_provenance=_derived_provenance(),
        maximum_source_book=full,modulation_ratio=k,minimum_nominal_fuel_input_kw=r.minimum_fuel_input_kw,
        minimum_corrected_chimney_on_loss_percent=chimney,minimum_recovered_condensation_percent=cond,
        minimum_corrected_on_loss_percent=minimum_on,minimum_corrected_off_loss_percent=minimum_off,
        minimum_burner_on_hours=ton,minimum_burner_auxiliary_electricity_kwh=burner,
        minimum_useful_burner_auxiliary_heat_kwh=burner*r.useful_auxiliary_heat_fraction,  # Eq55
        minimum_blower_auxiliary_electricity_kwh=blower,
        minimum_useful_blower_auxiliary_heat_kwh=blower*r.useful_auxiliary_heat_fraction,  # Eq57
        fixed_ventilation_flow_normalized_to_minimum_input=True,
        whole_PENB_accepted=False,can_issue=False)


class ModulatingGenerator(GeneratorBudget):
    method:Literal['CSN-EN15316-4-8:2019-source-derived-modulating-generator-zero-useful-aux-v1']
    corrections:ModulationCorrections
    eq69_interpolation:Literal['total_ON_losses_contextual_interpretation','chimney_only_literal_symbols']
    eq69_interpretation_basis:Basis
    eq61_iteration:Literal['Eq37_contextual_interpretation','literal_100_plus_1']
    eq61_interpretation_basis:Basis

    @model_validator(mode='after')
    def auxiliary_boundary(self):
        if self.corrections.useful_auxiliary_heat_fraction!=0:
            raise ValueError('This generator dispatcher supports zero useful auxiliary heat only; the Eq54–57 component separately accepts sourced nonzero utilization.')
        if self.corrections.available_operation_hours!=self.available_operation_hours:
            raise ValueError('Modulation coefficient and generator budgets belong to different operating intervals.')
        if self.corrections.minimum_cycling_load_fraction!=1.:
            raise ValueError('Pass continuous minimum product conditions; the dispatcher derives its own actual cycling beta.')
        return self


def calculate_modulating(request:ModulatingGenerator|dict):
    r=ModulatingGenerator.model_validate(_plain(request));c=r.corrections
    pmax=c.maximum.nominal_fuel_input_kw;pmin=c.minimum_fuel_input_kw;t=r.available_operation_hours
    endpoints=derive_modulation_corrections(c.model_copy(update={'minimum_cycling_load_fraction':1.}))
    maximum=pmax*t*(1-endpoints['maximum_source_book']['corrected_on_loss_percent']/100.)
    q=min(r.required_useful_heat_kwh,maximum)
    mincap=pmin*t*(1-endpoints['minimum_corrected_on_loss_percent']/100.)
    interpretation=dict(equation=69,choice=r.eq69_interpolation,
        basis=r.eq69_interpretation_basis.model_dump(mode='json'),
        printed_issue='Left side is total alpha_ON,avg; right-side symbols use chimney alpha_ch,ON endpoints.',
        formal_erratum_or_Czech_national_resolution_verified=False)
    iteration_interpretation=dict(equation=61,choice=r.eq61_iteration,
        basis=r.eq61_interpretation_basis.model_dump(mode='json'),
        printed_issue='Eq61 has100+(1+Qbr/Qout); analogous Eq37 has100*(1+Qbr/Qout). Literal zero-aux Eq61 adds1 percentage point to the denominator.',
        formal_erratum_or_Czech_national_resolution_verified=False)
    if q<=mincap:
        def factors(beta):
            book=derive_modulation_corrections(c.model_copy(update={'minimum_cycling_load_fraction':beta}))
            return dict(corrected_on_loss_percent=book['minimum_corrected_on_loss_percent'],
                corrected_off_loss_percent=book['minimum_corrected_off_loss_percent'],modulation_correction_book=book)
        cycle=_cycle(pmin,t,q,factors,denominator_offset=.01 if r.eq61_iteration=='literal_100_plus_1' else 0.)
        # ON/OFF at minimum uses the minimum product auxiliary ratings.
        runtime=r.model_copy(update={'burner_auxiliary_kw':c.minimum_burner_auxiliary_kw,
            'blower_auxiliary_kw':c.minimum_blower_auxiliary_kw})
        out=_budget_result(runtime,pmin,maximum,cycle)
        mode='ONOFF_at_minimum_input';mod=0.;iterations=cycle['iterations']
    else:
        if not t:raise ValueError('A positive modulating heat requirement needs available operating time.')
        if r.eq69_interpolation=='total_ON_losses_contextual_interpretation':
            amin=endpoints['minimum_corrected_on_loss_percent'];amax=endpoints['maximum_source_book']['corrected_on_loss_percent']
        else:
            amin=endpoints['minimum_corrected_chimney_on_loss_percent'];amax=endpoints['maximum_source_book']['corrected_chimney_on_loss_percent']
        power=q/t;trace=[]
        for iterations in range(1,10001):
            mod=(power-pmin)/(pmax-pmin)  # Eq66; intermediate iteration can lie below0 before convergence
            alpha=amin+(amax-amin)*mod  # Eq69, explicit selected interpretation
            if not -20<=alpha<100:raise ValueError('Eq69 interpolation gives an unsupported loss coefficient.')
            new=q/(t*(1-alpha/100.))  # Eq70, explicitly zero useful auxiliary heat
            trace.append(dict(iteration=iterations,average_fuel_input_kw=new,modulation_factor=mod))
            if abs(new-power)/(pmax-pmin)<1e-12:
                power=new;break
            power=new
        else:raise ValueError('Modulating load iteration failed to converge; no scalar efficiency may replace it.')
        mod=(power-pmin)/(pmax-pmin)
        if not -1e-10<=mod<=1+1e-10:
            raise ValueError('Chosen Eq69 interpretation contradicts the physical min/max operating regime; select a supported source interpretation, not a clipped result.')
        mod=max(0.,min(1.,mod));alpha=amin+(amax-amin)*mod
        burner=c.minimum_burner_auxiliary_kw+(r.burner_auxiliary_kw-c.minimum_burner_auxiliary_kw)*mod
        blower=c.minimum_blower_auxiliary_kw+(r.blower_auxiliary_kw-c.minimum_blower_auxiliary_kw)*mod
        fuel=power*t;loss=fuel*alpha/100.
        physical_alpha=endpoints['minimum_corrected_on_loss_percent']+(
            endpoints['maximum_source_book']['corrected_on_loss_percent']-endpoints['minimum_corrected_on_loss_percent'])*mod
        physical_loss=fuel*physical_alpha/100.
        out=dict(system_id=r.system_id,fuel_carrier=r.fuel_carrier,fuel_energy_basis='net_calorific_value',
            maximum_useful_heat_kwh=maximum,useful_heat_delivered_kwh=q,unmet_useful_heat_kwh=r.required_useful_heat_kwh-q,
            fuel_input_kwh=fuel,average_fuel_input_kw=power,auxiliary_electricity_kwh=(burner+blower)*t,  # Eq71/72
            burner_on_hours=t,burner_off_hours=0.,corrected_on_loss_kwh=loss,corrected_off_loss_kwh=0.,
            corrected_average_on_loss_percent=alpha,selected_Eq69_balance_residual_kwh=fuel-loss-q,
            physical_component_on_loss_percent=physical_alpha,physical_component_on_loss_kwh=physical_loss,
            energy_balance_residual_kwh=fuel-physical_loss-q,
            source_output_target_kwh=q,energy_balance_reconstructed_useful_heat_kwh=fuel-physical_loss,
            whole_interval_fuel_efficiency=q/fuel,recoverable_heat_kwh=0.,iteration_trace=trace)
        mode='continuous_modulation'
    return dict(method=MOD_GENERATOR_METHOD,input_sha256=digest(r),source_provenance=_derived_provenance(),
        **out,operating_mode=mode,modulation_factor=mod,iterations=iterations,
        endpoint_source_book=endpoints,eq69_source_interpretation=interpretation,
        eq61_source_interpretation=iteration_interpretation,
        energy_balance_closed=abs(out['energy_balance_residual_kwh'])<max(1e-10,pmax*t*1e-12),
        corrected_loss_derivation_in_this_module=True,
        purpose_allocation_and_Czech_reference_acceptance_required=True,
        whole_PENB_accepted=False,can_issue=False)


class SourceFormulaPolicy(Model):
    source_basis:Basis
    energy_balance:Literal['fuel_plus_utilized_auxiliary']
    modulation_losses:Literal['total_corrected_ON_endpoints','component_losses_at_current_input_TR_B3']
    include_literal_diagnostics:bool=Field(strict=True)


class MinimumProduct(Model):
    source_basis:Basis
    fuel_input_kw:Power
    chimney_loss_on_percent:Annotated[Number,Field(ge=0,le=100)]
    combustion_efficiency_lhv:Annotated[Number,Field(gt=0,le=1.2)]
    burner_auxiliary_kw:Nonnegative
    blower_auxiliary_kw:Nonnegative


class MinimumProductTR(MinimumProduct):
    minimum_ventilation_flow_fraction:Fraction=Field(description='Sourced minimum/full induced-airflow ratio at the selected minimum setting; applies while its fan operates, with the declared burner interlock governing OFF flow.')


class LocalGeneratorProfile(Model):
    method:Literal['CSN-EN15316-4-8:2019-local-generator-physical-profile-auxiliary-v2',
        'CSN-EN15316-4-8:2019-local-generator-TR15316-6-9-AnnexB-profile-v3']
    system_id:Identifier
    source_basis:Basis
    fuel_carrier:Identifier
    control:Literal['on_off','modulating']
    loss_factors:LossFactorRequest
    burner_auxiliary_kw:Nonnegative
    blower_auxiliary_kw:Nonnegative
    standby_auxiliary_kw:Nonnegative
    useful_auxiliary_heat_fraction:Fraction
    useful_auxiliary_boundary_basis:Basis
    minimum:MinimumProduct|MinimumProductTR|None=None
    formula_policy:SourceFormulaPolicy

    @model_validator(mode='after')
    def product_boundary(self):
        companion=self.method==PROFILE_METHOD_TR
        expected='component_losses_at_current_input_TR_B3' if companion else 'total_corrected_ON_endpoints'
        if self.formula_policy.modulation_losses!=expected:
            raise ValueError('The explicit method ID and loss-composition policy must match; v2 profiles cannot be silently retagged as companion-AnnexB calculations.')
        if self.loss_factors.load_fraction!=1.:
            raise ValueError('A reusable product profile requires full-load source conditions; the interval derives the actual operating load.')
        if self.control=='on_off' and self.minimum is not None:
            raise ValueError('An ON/OFF profile must not silently ignore a supplied minimum modulating product.')
        if self.control=='modulating' and (self.minimum is None or self.minimum.fuel_input_kw>=self.loss_factors.nominal_fuel_input_kw):
            raise ValueError('A modulating profile needs a sourced positive minimum fuel input strictly below full input.')
        if self.control=='modulating' and companion and not isinstance(self.minimum,MinimumProductTR):
            raise ValueError('The companion-AnnexB minimum product requires a sourced minimum/full ventilation-flow ratio, including1 for a constant-flow setting.')
        if not companion and isinstance(self.minimum,MinimumProductTR):
            raise ValueError('A v2 endpoint profile cannot silently ignore a supplied current-input ventilation-flow law.')
        return self


class LocalGeneratorInterval(Model):
    profile:LocalGeneratorProfile
    operating_basis:Basis
    zone_id:Identifier
    role:Literal['actual','classification','requirement']
    hour_of_year:int=Field(strict=True,ge=1,le=8760)
    demand_port_sha256:Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
    required_useful_heat_kwh:Nonnegative
    interval_hours:Annotated[Literal[1.0],BeforeValidator(_finite)]
    available_operation_hours:Annotated[Number,Field(ge=0,le=1)]
    actual_air_temperature_c:Annotated[Number,Field(ge=-50,le=100)]
    outdoor_temperature_c:Annotated[Number,Field(ge=-50,le=50)]
    exhaust_temperature_c:Annotated[Number,Field(ge=-50,le=200)]


def _closed_root(function,low,high,target):
    """Find the unique monotone heat-balance root, never an efficiency fit."""
    scale=max(1.,abs(target),abs(function(low)),abs(function(high)));tol=scale*1e-12
    samples=[function(low+(high-low)*i/32.) for i in range(33)]
    if any(not math.isfinite(x) for x in samples) or any(b<a-tol for a,b in zip(samples,samples[1:])):
        raise ValueError('The sourced operating curve is nonmonotone/nonfinite; no arbitrary root or vendor efficiency may be selected.')
    if target<samples[0]-tol or target>samples[-1]+tol:
        raise ValueError('The requested heat is outside the selected physical operating bracket.')
    if abs(target-samples[0])<=tol:return low,0
    if abs(target-samples[-1])<=tol:return high,0
    for i in range(1,100):
        middle=(low+high)/2.;value=function(middle)
        if abs(value-target)<=tol:return middle,i
        if value<target:low=middle
        else:high=middle
    raise ValueError('The physical heat balance did not close to its arithmetic tolerance.')


def _auxiliary_book(burner,blower,standby,on,off,fraction):
    parts=dict(burner=burner*on,blower=blower*(on+off),standby=standby*off)
    electricity=math.fsum(parts.values())
    return dict(electricity_by_device_kwh=parts,auxiliary_electricity_kwh=electricity,
        useful_auxiliary_heat_kwh=electricity*fraction,
        unrecovered_auxiliary_energy_kwh=electricity*(1-fraction))


def _literal_cycle_diagnostic(equation,power,t,q,on_factor,off_factor,burner,blower,standby,k,physical):
    if q==0 or not t:
        return dict(equation=equation,status='not_evaluated_zero_output_or_availability',
            reason='The printed Qbr/Qout term is undefined at zero output; no artificial denominator is inserted.')
    beta=q/(power*t);last=None
    for count in range(1,2001):
        if not math.isfinite(beta) or beta<0:
            return dict(equation=equation,status='nonphysical_iteration',iterations=count)
        aux=_auxiliary_book(burner,blower,standby,beta*t,(1-beta)*t,k)
        qbr=aux['electricity_by_device_kwh']['burner']*k
        qblw=aux['electricity_by_device_kwh']['blower']*k
        qsby=aux['electricity_by_device_kwh']['standby']*k
        alpha=on_factor(beta)
        denominator=(100.*(1.+qbr/q) if equation==37 else 100.+(1.+qbr/q))-alpha+off_factor
        if denominator<=0 or not math.isfinite(denominator):
            return dict(equation=equation,status='invalid_denominator',iterations=count)
        new=(100.*(q-qblw-qsby)/(power*t)+off_factor)/denominator
        if not math.isfinite(new):return dict(equation=equation,status='nonfinite_iteration',iterations=count)
        if abs(new-beta)<1e-12:
            if not 0<=new<=1:
                return dict(equation=equation,status='converged_outside_operating_range',load_fraction=new,iterations=count)
            heat=physical(new)
            return dict(equation=equation,status='converged',load_fraction=new,iterations=count,
                fuel_input_kwh=power*t*new,source_output_target_kwh=q,
                reconstructed_physical_heat_kwh=heat,physical_balance_residual_kwh=heat-q,
                fixed_point_residual=new-beta,normative_resolution_verified=False)
        last=beta;beta=new
    return dict(equation=equation,status='nonconvergent',iterations=2000,last_load_fraction=beta,
        preceding_load_fraction=last,normative_resolution_verified=False)


def _literal_modulation_diagnostic(pmin,pmax,t,q,chim_min,chim_max,bmin,bmax,lmin,lmax,k,physical):
    if not t:return dict(equation=69,status='not_evaluated_zero_availability')
    power=q/t
    for count in range(1,2001):
        beta=(power-pmin)/(pmax-pmin)
        alpha=chim_min+(chim_max-chim_min)*beta
        aux=k*t*(bmin+(bmax-bmin)*beta+lmin+(lmax-lmin)*beta)
        if alpha>=100:return dict(equation=69,status='invalid_denominator',iterations=count)
        new=(q-aux)/(t*(1-alpha/100.))
        if not math.isfinite(new):return dict(equation=69,status='nonfinite_iteration',iterations=count)
        if abs(new-power)<max(1.,pmax)*1e-12:
            if not pmin<=new<=pmax:
                return dict(equation=69,status='converged_outside_operating_range',average_fuel_input_kw=new,iterations=count)
            heat=physical(new)
            return dict(equation=69,status='converged',average_fuel_input_kw=new,fuel_input_kwh=new*t,
                source_output_target_kwh=q,reconstructed_physical_heat_kwh=heat,
                physical_balance_residual_kwh=heat-q,iterations=count,
                normative_resolution_verified=False)
        power=new
    return dict(equation=69,status='nonconvergent',iterations=2000,normative_resolution_verified=False)


def _interval_nominal_loss_book(current):
    """Same sourced equations with signed ambient ventilation for warm hours.

    Legacy bounded component APIs retain their original positive-loss domain;
    a real yearly hourly caller must also represent outdoor heat entering an
    available appliance's constant ventilation flow, rather than clipping it.
    """
    v=current.ventilation
    if v.mode=='flue_connected_none' or v.exhaust_temperature_c>=v.outdoor_temperature_c:
        return derive_loss_factors(current)
    chimney=_chimney(current.chimney_loss_on_percent,current.actual_air_temperature_c,
        current.test_air_temperature_c,current.temperature_correction_percent_points_per_k,1.,current.chimney_load_exponent)
    watts=v.specific_flow_m3_h_per_kw*current.nominal_fuel_input_kw*.34*(v.exhaust_temperature_c-v.outdoor_temperature_c)
    vent=100.*watts/1000./current.nominal_fuel_input_kw
    ventilation=dict(induced_airflow_m3_h=v.specific_flow_m3_h_per_kw*current.nominal_fuel_input_kw,
        heat_loss_w=watts,on_loss_percent=vent,off_loss_percent=vent if v.mode=='not_interlocked' else 0.,
        air_capacity_wh_m3k=.34,not_a_building_air_capacity_default=True,signed_ambient_heat_included=True)
    envelope=corrected_envelope_loss_percent(current.envelope_loss_percent,current.envelope_location_factor)
    cond=condensation_recovery_percent(current.combustion_efficiency_lhv)
    on=chimney+vent+envelope-cond;off=current.pilot_loss_percent+ventilation['off_loss_percent']
    if not math.isfinite(on+off) or on>=100:
        raise ValueError('Sourced signed ventilation leaves no positive nominal heating output.')
    return dict(method=LOSS_METHOD,input_sha256=digest(current),source_provenance=_derived_provenance(),
        load_fraction=1.,nominal_fuel_input_kw=current.nominal_fuel_input_kw,
        corrected_chimney_on_loss_percent=chimney,corrected_envelope_loss_percent=envelope,
        recovered_condensation_percent=cond,ventilation=ventilation,
        corrected_on_loss_percent=on,corrected_off_loss_percent=off,
        coefficients_are_percent_not_ratio=True,chimney_excludes_condensation=True,
        signed_hourly_ambient_ventilation=True,whole_PENB_accepted=False,can_issue=False)


def _interval_minimum_loss_book(current,nominal,minimum,k,t,ventilation_fraction=1.):
    ratio=minimum.fuel_input_kw/current.nominal_fuel_input_kw
    chimney=_chimney(minimum.chimney_loss_on_percent,current.actual_air_temperature_c,
        current.test_air_temperature_c,current.temperature_correction_percent_points_per_k,1.,current.chimney_load_exponent)
    cond=condensation_recovery_percent(minimum.combustion_efficiency_lhv)
    on=chimney+(nominal['ventilation']['on_loss_percent']*ventilation_fraction+nominal['corrected_envelope_loss_percent'])/ratio-cond
    off=(current.pilot_loss_percent+nominal['ventilation']['off_loss_percent']*ventilation_fraction)/ratio
    return dict(method=MOD_CORRECTION_METHOD,source_provenance=_derived_provenance(),
        maximum_source_book=nominal,modulation_ratio=ratio,minimum_nominal_fuel_input_kw=minimum.fuel_input_kw,
        minimum_corrected_chimney_on_loss_percent=chimney,minimum_recovered_condensation_percent=cond,
        minimum_corrected_on_loss_percent=on,minimum_corrected_off_loss_percent=off,
        minimum_burner_on_hours=t,minimum_burner_auxiliary_electricity_kwh=minimum.burner_auxiliary_kw*t,
        minimum_useful_burner_auxiliary_heat_kwh=minimum.burner_auxiliary_kw*t*k,
        minimum_blower_auxiliary_electricity_kwh=minimum.blower_auxiliary_kw*t,
        minimum_useful_blower_auxiliary_heat_kwh=minimum.blower_auxiliary_kw*t*k,
        minimum_ventilation_flow_fraction=ventilation_fraction,
        fixed_ventilation_flow_normalized_to_minimum_input=ventilation_fraction==1.,signed_hourly_ambient_ventilation=True)


def calculate_interval(request:LocalGeneratorInterval|dict):
    """A source-bound one-hour fuel+auxiliary budget, opt-in and conservative.

    Useful auxiliary heat is included in thermal output exactly once. Only
    unavoidable output above the requested load becomes an additional room
    gain. Printed-formula diagnostics cannot replace the closed main ports.
    The v3 policy additionally follows the selected primary companion AnnexB
    derivation. It does not certify an official correction to the EN text.
    """
    r=LocalGeneratorInterval.model_validate(_plain(request));p=r.profile;t=r.available_operation_hours
    companion=p.method==PROFILE_METHOD_TR
    k=p.useful_auxiliary_heat_fraction;requested=r.required_useful_heat_kwh
    current=p.loss_factors.model_copy(update=dict(actual_air_temperature_c=r.actual_air_temperature_c,
        operating_basis=r.operating_basis,ventilation=p.loss_factors.ventilation.model_copy(update=dict(
            outdoor_temperature_c=r.outdoor_temperature_c,exhaust_temperature_c=r.exhaust_temperature_c,
            source_basis=r.operating_basis))))
    diagnostics={};issues=[];source_book={};iterations=0;maxheat=0.;heat=0.;fuel=0.;thermal_loss=0.;on=0.;off=0.
    aux=_auxiliary_book(0.,0.,0.,0.,0.,k);phase='unavailable';beta=None;average=None
    if t:
        full=_interval_nominal_loss_book(current);source_book['nominal']=full
        pmax=current.nominal_fuel_input_kw;n=current.chimney_load_exponent
        chi_max=full['corrected_chimney_on_loss_percent']
        nominal_constant=full['corrected_on_loss_percent']-chi_max
        nominal_off=full['corrected_off_loss_percent']
        nominal_on=lambda b:chi_max*b**n+nominal_constant
        def physical_cycle(power,b,of,offloss,br,bl):
            a=_auxiliary_book(br,bl,p.standby_auxiliary_kw,b*t,(1-b)*t,k)
            return power*t*(b*(1-of(b)/100.)-(1-b)*offloss/100.)+a['useful_auxiliary_heat_kwh']
        maxheat=pmax*t*(1-full['corrected_on_loss_percent']/100.)+k*t*(p.burner_auxiliary_kw+p.blower_auxiliary_kw)
        target=min(requested,maxheat)
        if p.control=='on_off':
            power=pmax;of=nominal_on;offloss=nominal_off;br=p.burner_auxiliary_kw;bl=p.blower_auxiliary_kw
            phase='ONOFF_at_nominal_input';equation=37
            fn=lambda b:physical_cycle(power,b,of,offloss,br,bl)
        else:
            m=p.minimum
            mc=ModulationCorrections(method=MOD_CORRECTION_METHOD,source_basis=p.source_basis,
                minimum_product_basis=m.source_basis,maximum=current,minimum_fuel_input_kw=m.fuel_input_kw,
                minimum_chimney_loss_on_percent=m.chimney_loss_on_percent,
                minimum_combustion_efficiency_lhv=m.combustion_efficiency_lhv,
                minimum_cycling_load_fraction=1.,minimum_burner_auxiliary_kw=m.burner_auxiliary_kw,
                minimum_blower_auxiliary_kw=m.blower_auxiliary_kw,useful_auxiliary_heat_fraction=k,
                auxiliary_utilization_basis=p.useful_auxiliary_boundary_basis,available_operation_hours=t)
            if companion or full.get('signed_hourly_ambient_ventilation'):
                minimum=_interval_minimum_loss_book(current,full,m,k,t,
                    ventilation_fraction=m.minimum_ventilation_flow_fraction if companion else 1.)
            else:minimum=derive_modulation_corrections(mc)
            source_book['minimum']=minimum
            pmin=m.fuel_input_kw;amin=minimum['minimum_corrected_on_loss_percent'];amax=full['corrected_on_loss_percent']
            chi_min=minimum['minimum_corrected_chimney_on_loss_percent'];minimum_constant=amin-chi_min
            minimum_on=lambda b:chi_min*b**n+minimum_constant
            min_fn=lambda b:physical_cycle(pmin,b,minimum_on,minimum['minimum_corrected_off_loss_percent'],m.burner_auxiliary_kw,m.blower_auxiliary_kw)
            minheat=min_fn(1.)
            if minheat>maxheat+max(1.,maxheat)*1e-12:
                raise ValueError('Sourced minimum useful output exceeds nominal useful output; the modulating operating regime is ambiguous.')
            if target<=minheat:
                power=pmin;of=minimum_on;offloss=minimum['minimum_corrected_off_loss_percent']
                br=m.burner_auxiliary_kw;bl=m.blower_auxiliary_kw;fn=min_fn
                phase='ONOFF_at_minimum_input';equation=61
            else:
                phase='continuous_modulation'
                def current_components(power):
                    fraction=(power-pmin)/(pmax-pmin)
                    chimney=chi_min+(chi_max-chi_min)*fraction
                    condmin=minimum['minimum_recovered_condensation_percent'];condmax=full['recovered_condensation_percent']
                    condensation=condmin+(condmax-condmin)*fraction
                    flow=m.minimum_ventilation_flow_fraction+(1-m.minimum_ventilation_flow_fraction)*fraction
                    envelope_kw=pmax*full['corrected_envelope_loss_percent']/100.
                    ventilation_kw=pmax*full['ventilation']['on_loss_percent']/100.*flow
                    total_kw=power*(chimney-condensation)/100.+envelope_kw+ventilation_kw
                    return dict(current_fuel_input_kw=power,current_chimney_loss_percent=chimney,
                        current_condensation_recovery_percent=condensation,
                        constant_corrected_envelope_loss_kw=envelope_kw,
                        current_ventilation_flow_fraction=flow,current_induced_ventilation_loss_kw=ventilation_kw,
                        current_total_loss_kw=total_kw,current_total_loss_percent=100.*total_kw/power)
                def physical_modulation(power):
                    b=(power-pmin)/(pmax-pmin)
                    alpha=current_components(power)['current_total_loss_percent'] if companion else amin+(amax-amin)*b
                    auxpower=m.burner_auxiliary_kw+(p.burner_auxiliary_kw-m.burner_auxiliary_kw)*b+m.blower_auxiliary_kw+(p.blower_auxiliary_kw-m.blower_auxiliary_kw)*b
                    return power*t*(1-alpha/100.)+k*t*auxpower
                average,iterations=_closed_root(physical_modulation,pmin,pmax,target)
                beta=(average-pmin)/(pmax-pmin);on=t;off=0.
                br=m.burner_auxiliary_kw+(p.burner_auxiliary_kw-m.burner_auxiliary_kw)*beta
                bl=m.blower_auxiliary_kw+(p.blower_auxiliary_kw-m.blower_auxiliary_kw)*beta
                aux=_auxiliary_book(br,bl,p.standby_auxiliary_kw,on,off,k)
                fuel=average*t
                if companion:
                    composition=current_components(average)
                    source_book['current_input_component_losses']=composition
                    source_book['auxiliary_interpolation_source']='EN15316-4-8 Eq67/68/72 absolute auxiliary energy at the average operating input'
                    thermal_loss=composition['current_total_loss_kw']*t
                else:thermal_loss=fuel*(amin+(amax-amin)*beta)/100.
                heat=fuel-thermal_loss+aux['useful_auxiliary_heat_kwh']
                if abs(amin-chi_min)>1e-12 or abs(amax-chi_max)>1e-12:issues.append(69)
                if p.formula_policy.include_literal_diagnostics:
                    diagnostics['Eq69_70']=_literal_modulation_diagnostic(pmin,pmax,t,target,chi_min,chi_max,
                        m.burner_auxiliary_kw,p.burner_auxiliary_kw,m.blower_auxiliary_kw,p.blower_auxiliary_kw,k,physical_modulation)
                source_book['selected_average_total_ON_loss_percent']=(current_components(average)['current_total_loss_percent']
                    if companion else amin+(amax-amin)*beta)
        if phase!='continuous_modulation':
            if target<=fn(0.):beta=0.
            else:beta,iterations=_closed_root(fn,0.,1.,target)
            on=beta*t;off=t-on;fuel=power*on
            aux=_auxiliary_book(br,bl,p.standby_auxiliary_kw,on,off,k)
            thermal_loss=fuel*of(beta)/100.+power*off*offloss/100.
            heat=fuel-thermal_loss+aux['useful_auxiliary_heat_kwh']
            if equation==61 and beta>0:issues.append(61)
            if equation==37 and k*br*on>0:issues.append(37)
            if p.formula_policy.include_literal_diagnostics:
                diagnostics['Eq'+str(equation)]=_literal_cycle_diagnostic(equation,power,t,target,of,offloss,br,bl,p.standby_auxiliary_kw,k,fn)
            source_book['selected_ON_loss_percent']=of(beta)
            source_book['selected_OFF_loss_percent']=offloss
        if heat < -max(1.,maxheat)*1e-11:
            raise ValueError('The sourced physical operating state produces negative heat output.')
    # The constrained target is attained to the root's explicit arithmetic
    # tolerance; its last floating-point bit must not become fictitious
    # unmet demand. Preserve the independent physical residual below.
    delivered=min(requested,maxheat)
    if heat<delivered-max(1.,maxheat)*1e-10:
        raise ValueError('The calculated operating state did not attain its declared constrained heat output.')
    excess=heat-delivered if heat-delivered>max(1.,maxheat)*1e-11 else 0.
    residual=fuel+aux['auxiliary_electricity_kwh']-delivered-excess-thermal_loss-aux['unrecovered_auxiliary_energy_kwh']
    heat_residual=fuel+aux['useful_auxiliary_heat_kwh']-delivered-excess-thermal_loss
    if abs(residual)>max(1.,fuel+aux['auxiliary_electricity_kwh'])*1e-10:
        raise ValueError('Local generation did not conserve fuel, electricity and heat; no output port can be emitted.')
    ports=dict(fuel_input_kwh=fuel,fuel_energy_basis='net_calorific_value',
        auxiliary_electricity_kwh=aux['auxiliary_electricity_kwh'],useful_auxiliary_heat_kwh=aux['useful_auxiliary_heat_kwh'],
        unrecovered_auxiliary_energy_kwh=aux['unrecovered_auxiliary_energy_kwh'],useful_heat_delivered_kwh=delivered,
        unmet_useful_heat_kwh=max(requested-delivered,0.),maximum_useful_heat_kwh=maxheat,
        excess_heat_kwh=excess,additional_zone_gain_kwh=excess,recoverable_heat_kwh=0.,thermal_loss_kwh=thermal_loss,
        energy_balance_residual_kwh=residual,thermal_balance_residual_kwh=heat_residual)
    companion_proof=({
        'source':'CEN/TR15316-6-9:2017 informative AnnexB',
        'selected_photo_bundle_sha256':TR_ANNEX_B_BUNDLE_SHA256,
        'selected_source_review_sha256':TR_ANNEX_B_REVIEW_SHA256,
        'locators':['B.2 printed31–32 basic ON/OFF identity and final load-fraction equation',
            'B.3.1 printed32–34 current-input chimney/condensation fractions, constant absolute envelope loss and linearly varying induced flow',
            'B.3.2 printed34–35 minimum-input cycling identity, excluding standby from its displayed derivation',
            'B.3.3 printed35 continuous useful-heat balance',
            'EN15316-4-8 Eq31/32 standby auxiliary; Eq67/68/72 absolute auxiliary interpolation'],
        'proof_boundary':'Reviewed primary companion derivation of the selected fuel/auxiliary/useful-heat identities and component loss law; not a published EN corrigendum or whole-standard acceptance.',
        'minimum_ventilation_flow_boundary':'Explicit minimum/full flow ratio applies at the selected minimum fan setting while its fan operates; the source-declared burner interlock governs OFF flow.',
        'auxiliary_interpolation_boundary':'Specific normative EN67/68/72 absolute-energy/power interpolation is retained; the informative general coefficient sentence is not used to infer a different auxiliary law.',
        'source_quality_notes':['All five selected primary pages are readable.',
            'Some intermediate printed expansions contain stray terms or missing grouping; the basic identities, final load/current-power equations and dimensionally checked component endpoints define this selected derivation.'],
    } if companion else {})
    return dict(method=INTERVAL_METHOD_TR if companion else INTERVAL_METHOD,input_sha256=digest(r),profile_sha256=digest(p),
        demand_port_sha256=r.demand_port_sha256,system_id=p.system_id,zone_id=r.zone_id,role=r.role,hour_of_year=r.hour_of_year,
        interval_hours=r.interval_hours,available_operation_hours=t,requested_useful_heat_kwh=requested,
        ports=ports,operating_mode=phase,burner_on_hours=on,burner_off_hours=off,
        load_or_modulation_fraction=beta,average_fuel_input_kw=average,iterations=iterations,
        auxiliary_source_book=aux,loss_source_book=source_book,printed_formula_diagnostics=diagnostics,
        source_provenance={**_derived_provenance(), 'interpretation_research_sha256':INTERPRETATION_RESEARCH_SHA256,
            'public_TR_preview_sha256':'920a26e6cf51cc9f74c6371b0ffa022d14a560e1abe233be245e1d8bb8c93ee3',
            **({'selected_primary_companion':companion_proof} if companion else {})},
        source_equation_issues_applied=[] if companion else sorted(set(issues)),
        literal_print_discrepancies_reconciled_by_selected_companion=sorted(set(issues)) if companion else [],
        all_applied_formulas_unambiguous_in_supplied_source=not issues,
        selected_primary_AnnexB_balance_derivation_verified=companion,
        selected_primary_AnnexB_component_loss_law_used=companion,
        selected_primary_AnnexB_proof=companion_proof,
        official_EN_corrigendum_verified=False,whole_standard_verified=False,national_reference_verified=False,
        physical_energy_balance_closed=True,formal_standard_interpretation_verified=False,
        useful_auxiliary_heat_already_in_delivered_output=True,
        only_excess_heat_is_an_additional_zone_gain=True,
        default_assessment_changed=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,source_norm_sha256=SOURCE_SHA256,
        supported=['Corrected-coefficient ON/OFF heat budget with explicit zero useful auxiliary heat',
            'Noncondensing flue-connected room-led stove8.2 with declared product eta',
            'Noncondensing room-led water split8.3 Eq77-80, without automatic-feed limiter',
            'Explicit additional ventilation/interlock Eq16-24, envelope factorEq25, condensation scalarEq26'],
        missing_primary_pages=[],source_provenance=_derived_provenance(),
        additional_supported=['Source-derived chimney/ON/OFF Eq13–26 with physical loss and fuel bases',
            'Derived ON/OFF Eq11–40 with sourced load-dependent chimney correction and explicit zero useful auxiliary heat',
            'Minimum modulation losses Eq49–53 and auxiliary energy/useful heat Eq54–57',
            'Selected continuous modulation and minimum-input ON/OFF Eq45–73 with an explicit Eq69 interpretation',
            'Conservative source-bound1h ON/OFF and continuous-modulation physics with nonzero burner/blower/standby useful auxiliary heat, surplus and finite capacity'],
        unsupported=['Automatic national AnnexB parameter selection or source/product authentication',
            'Official EN corrigendum/translation attribution for literal Eq37/61/69; v3 separately verifies the selected primary companion AnnexB balance derivation',
            'Independent discrete multistage dispatch',
            'Condensing stove or automatic fuel-feed water limiterEq81',
            'Implicit room/water allocation or full annual/national reference/PENB acceptance'],
        input=CorrectedOnOff.model_json_schema(),stove_input=LocalStove.model_json_schema(),
        loss_factor_input=LossFactorRequest.model_json_schema(),derived_onoff_input=DerivedOnOff.model_json_schema(),
        modulation_correction_input=ModulationCorrections.model_json_schema(),
        modulating_generator_input=ModulatingGenerator.model_json_schema(),fuel_rating_input=FuelInputRating.model_json_schema(),
        local_generator_profile=LocalGeneratorProfile.model_json_schema(),
        local_generator_interval=LocalGeneratorInterval.model_json_schema(),
        conservative_auxiliary_interval_method=INTERVAL_METHOD,
        physical_nonzero_auxiliary_coupling_implemented=True,
        companion_AnnexB_interval_method=INTERVAL_METHOD_TR,
        companion_AnnexB_profile_method=PROFILE_METHOD_TR,
        selected_primary_AnnexB_balance_derivation_verified=True,
        selected_primary_AnnexB_source_bundle_sha256=TR_ANNEX_B_BUNDLE_SHA256,
        selected_primary_AnnexB_review_sha256=TR_ANNEX_B_REVIEW_SHA256,
        selected_primary_AnnexB_scope='Explicit v3 only: B.2/B.3 fuel and useful auxiliary heat identities, current-input chimney/condensation factors, constant absolute envelope loss, explicitly sourced min/full induced flow and EN67/68/72 absolute auxiliary interpolation; no official corrigendum or whole-standard/national/PENB acceptance.',
        formal_normative_interpretation_verified=False,
        unresolved_source_formula_interpretations=[37,61,69],
        unresolved_source_formula_interpretations_scope='Literal-print/v1/v2 policies only; the explicit v3 selected AnnexB derivation has a separately verified source-bound interpretation.',
        official_EN_corrigendum_verified=False,whole_standard_verified=False,national_reference_verified=False,
        interpretation_research_sha256=INTERPRETATION_RESEARCH_SHA256,
        conservative_auxiliary_interval_scope='This interval API calculates an explicit1h fuel+auxiliary balance with sourced temperatures and availability. A separate source-owned annual composition can call it; this API neither mutates a project nor accepts a full annual method. Literal-print diagnostics never drive main ports.',
        Eq69_formal_symbol_resolution_verified=False,
        Eq61_formal_denominator_resolution_verified=False,
        main_integrated=False,
        legacy_main_integrated_false_scope='This standalone interval operation does not replace or mutate the generic/default project assessment; separate source-owned annual composition is available.',
        interval_api_mutates_project=False,separate_source_owned_annual_composition_available=True,
        full_annual_method_accepted=False,can_issue=False)
