"""EN16798-5-1 §6.4.3.3.8–9, signed Eq85/86 module outputs.

SUP;hr is the actual upstream ground/recovery state, NOT attained
downstream coil air. The old no-HR and new HR choices are explicit.
This standardized M5 output is distinct
from a physical casing air-path model; Table4 sends recoverable heat to M2.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_ahu_envelope_leakage import Factors,at

METHOD='EN16798-5-1-Eq85-86-source-owned-no-HR-generation-loss-v1'
RECOVERY_METHOD='EN16798-5-1-Eq85-86-source-owned-recovery-generation-loss-v1'
Temperature=Annotated[Number,Field(ge=-80,le=80)]
Temperatures=Temperature | Annotated[list[Temperature],Field(min_length=8760,max_length=8760)]


class EnvelopeSide(Model):
    area_m2:Annotated[Number,Field(ge=0,le=1e7)]
    transmittance:Annotated[Number,Field(ge=0,le=1e6)]
    transmittance_unit:Literal['W/(m2.K)','kW/(m2.K)']
    source_basis:Basis

    def conductance_kw_k(self):
        return self.area_m2*self.transmittance/(1000. if self.transmittance_unit=='W/(m2.K)'else 1.)


class Loss(Model):
    method:Literal['EN16798-5-1-Eq85-86-source-owned-no-HR-generation-loss-v1','EN16798-5-1-Eq85-86-source-owned-recovery-generation-loss-v1']
    source_basis:Basis
    supply_envelope:EnvelopeSide
    extract_envelope:EnvelopeSide
    supply_casing_correction:Factors
    extract_casing_correction:Factors
    correction_basis:Basis
    location:Literal['COND','UNCOND']
    recipient_thermal_zone_id:str | None=Field(default=None,min_length=1,max_length=100)
    unconditioned_surrounding_temperature_c:Temperatures | None=None
    surrounding_temperature_basis:Basis
    M2_heat_allocation:Literal['source_declared_all_convective']
    heat_allocation_basis:Basis
    air_interface:Literal['Table4_terminal_and_duct_leak_air_ports_with_separate_standardized_unit_boundary_cut']
    return_state_at_zero_extract_temperature_c:Temperatures
    zero_extract_state_basis:Basis

    @model_validator(mode='after')
    def own_location(self):
        if self.location=='COND':
            if self.recipient_thermal_zone_id is None or self.unconditioned_surrounding_temperature_c is not None:
                raise ValueError('Rovnice85a potřebuje skutečnou přijímající vytápěnou místnost, nikoli venkovní teplotu.')
        elif self.recipient_thermal_zone_id is not None or self.unconditioned_surrounding_temperature_c is None:
            raise ValueError('Rovnice85b potřebuje doloženou teplotu neupravovaného okolí, bez domyšleného M2 příjemce.')
        return self

    def room_ids(self):return {self.recipient_thermal_zone_id}if self.recipient_thermal_zone_id is not None else set()


def hour(case,*,k,supply_distribution_m3_h,extract_distribution_m3_h,rho_kg_m3,cp_kwh_kg_k,
         supply_before_treatment_temperature_c,extract_before_HR_temperature_c,recipient_temperature_c=None,duration_h=1.):
    if type(k)is not int or not 0<=k<8760:raise ValueError('Ztráty jednotky potřebují vlastní hodinu.')
    nums=[supply_distribution_m3_h,extract_distribution_m3_h,rho_kg_m3,cp_kwh_kg_k,duration_h,supply_before_treatment_temperature_c]
    if any(type(v)not in (int,float)or not math.isfinite(v)for v in nums):raise ValueError('Ztráty jednotky potřebují konečné číselné operandy.')
    if min(supply_distribution_m3_h,extract_distribution_m3_h)<0 or min(rho_kg_m3,cp_kwh_kg_k,duration_h)<=0:raise ValueError('Neplatný průtok/hustota/kapacita/čas.')
    if extract_before_HR_temperature_c is None:
        if extract_distribution_m3_h:raise ValueError('Nenulový odtah potřebuje skutečnou odtahovou teplotu.')
        te=at(case.return_state_at_zero_extract_temperature_c,k)
    else:te=extract_before_HR_temperature_c
    ts=supply_before_treatment_temperature_c
    surrounding=recipient_temperature_c if case.location=='COND'else at(case.unconditioned_surrounding_temperature_c,k)
    if any(type(v)not in (int,float)or not math.isfinite(v)for v in [te,surrounding]):raise ValueError('Chybí skutečná přijímající teplota nebo odtahový stav.')
    fs=at(case.supply_casing_correction,k);fe=at(case.extract_casing_correction,k)
    qs=supply_distribution_m3_h*(fs-1.);qe=extract_distribution_m3_h*(fe-1.)
    parts=dict(supply_conduction_kwh=case.supply_envelope.conductance_kw_k()*(ts-surrounding)*duration_h,
        extract_conduction_kwh=case.extract_envelope.conductance_kw_k()*(te-surrounding)*duration_h,
        supply_leakage_kwh=qs*rho_kg_m3*cp_kwh_kg_k*(ts-surrounding)*duration_h,
        extract_leakage_kwh=qe*rho_kg_m3*cp_kwh_kg_k*(te-surrounding)*duration_h if case.location!='COND'else 0.)
    total=math.fsum(parts.values());recoverable=total if case.location=='COND'else 0.
    return dict(method=case.method,equation='85a/86a'if case.location=='COND'else '85b/86b',location=case.location,
        recipient_thermal_zone_id=case.recipient_thermal_zone_id,surrounding_temperature_c=surrounding,
        supply_before_treatment_temperature_c=ts,extract_before_HR_temperature_c=te,
        supply_conductance_kw_k=case.supply_envelope.conductance_kw_k(),extract_conductance_kw_k=case.extract_envelope.conductance_kw_k(),
        supply_casing_correction=fs,extract_casing_correction=fe,supply_correction_flow_m3_h=qs,extract_correction_flow_m3_h=qe,
        supply_fan_reference_m3_h=fs*supply_distribution_m3_h,extract_fan_reference_m3_h=fe*extract_distribution_m3_h,
        **parts,generation_loss_kwh=total,recoverable_M2_heat_kwh=recoverable,
        recipient_convective_heat_w=recoverable/duration_h*1000.,M3_coil_heat_added_again_kwh=0.,
        correction_air_is_standardized_module_cut_not_inferred_room_air=True,
        operating_fraction_multiplied_again=False)
