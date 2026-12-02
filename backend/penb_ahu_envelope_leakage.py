"""Actual external unit-casing leakage, selected no-HR Eq25–28 boundary.

Supply casing leakage leaves the complete attained unit supply state;
extract casing leakage joins the return before discharge. Real recipients
or donors are mandatory. A tightness CLASS is not a numeric correction.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='EN16798-5-1-source-owned-external-AHU-casing-leakage-no-HR-v1'
Factor=Annotated[Number,Field(ge=1,le=1000)]
Share=Annotated[Number,Field(ge=0,le=1)]
Factors=Factor | Annotated[list[Factor],Field(min_length=8760,max_length=8760)]
Shares=Share | Annotated[list[Share],Field(min_length=8760,max_length=8760)]


def at(v,k):return v[k]if isinstance(v,list)else v


class Path(Model):
    physical_path_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    destination:Literal['thermal_zone','outside_thermal_model']
    thermal_zone_id:str | None=Field(default=None,min_length=1,max_length=100)
    fraction_of_actual_casing_leak:Shares

    @model_validator(mode='after')
    def real_endpoint(self):
        if (self.destination=='thermal_zone')!=(self.thermal_zone_id is not None):raise ValueError('Skříň jednotky má skutečného příjemce/dárce vzduchu nebo výslovné venkovní okolí.')
        return self


RECOVERY_METHOD='EN16798-source-owned-external-casing-after-SUP-before-ETA-recovery-v1'
RECOVERY_STAGE='source_declared_extract_casing_intakes_before_recovery_or_return_split'


class Casing(Model):
    method:Literal['EN16798-5-1-source-owned-external-AHU-casing-leakage-no-HR-v1',
        'EN16798-source-owned-external-casing-after-SUP-before-ETA-recovery-v1']
    source_basis:Basis
    reference_flow_boundary:Literal['M5_Table27_common_reference_volume_and_density']
    supply_casing_correction:Factors
    extract_casing_correction:Factors
    correction_basis:Basis
    supply_paths:list[Path]=Field(max_length=100)
    extract_paths:list[Path]=Field(max_length=100)
    supply_state_boundary:Literal['after_complete_unit_supply_treatment_including_declared_supply_fan_heat']
    extract_state_boundary:Literal['before_complete_unit_extract_discharge_without_heat_recovery_or_recirculation',
        'external_casing_intakes_join_return_before_recirculation_split_without_heat_recovery',
        'source_declared_extract_casing_intakes_before_recovery_or_return_split']
    physical_location_and_stage_basis:Basis
    casing_wall_boundary:Literal['source_documented_no_conductive_casing_wall_heat_or_water_exchange']
    wall_boundary_basis:Basis

    def room_ids(self):return {p.thermal_zone_id for p in [*self.supply_paths,*self.extract_paths]if p.thermal_zone_id is not None}

    @model_validator(mode='after')
    def complete_source_paths(self):
        if (self.method==RECOVERY_METHOD)!=(self.extract_state_boundary==RECOVERY_STAGE):
            raise ValueError('Skříň se ZZT vyžaduje vlastní metodu a doložený odvodní řez před výměníkem nebo vratnou odbočkou.')
        ids=[p.physical_path_id for p in [*self.supply_paths,*self.extract_paths]]
        if len(ids)!=len(set(ids)):raise ValueError('Každá skutečná cesta netěsnosti skříně má jedinou fyzickou identitu.')
        for factor,paths in [(self.supply_casing_correction,self.supply_paths),(self.extract_casing_correction,self.extract_paths)]:
            times=range(8760)if isinstance(factor,list)or any(isinstance(p.fraction_of_actual_casing_leak,list)for p in paths)else [0]
            for k in times:
                total=math.fsum(at(p.fraction_of_actual_casing_leak,k)for p in paths)
                if (at(factor,k)>1. or paths)and not math.isclose(total,1.,rel_tol=1e-12,abs_tol=1e-12):
                    raise ValueError('Zdrojové cesty musí pokrýt celý skutečný únik skříně; třídaL2/L3 bez číselného činitele nestačí.')
        return self


def hour(case,*,k,distribution_supply_m3_h,distribution_extract_m3_h):
    if type(k)is not int or not 0<=k<8760:raise ValueError('Skříň jednotky potřebuje vlastní zdrojovou hodinu.')
    if any(type(v)not in (int,float)or not math.isfinite(v)or v<0 for v in [distribution_supply_m3_h,distribution_extract_m3_h]):raise ValueError('Průtok skříně potřebuje nezáporné konečné referenční objemy.')
    sup=distribution_supply_m3_h*(at(case.supply_casing_correction,k)-1)
    eta=distribution_extract_m3_h*(at(case.extract_casing_correction,k)-1)
    fans=[distribution_supply_m3_h*at(case.supply_casing_correction,k),distribution_extract_m3_h*at(case.extract_casing_correction,k)]
    paths=lambda source,q:[dict(physical_path_id=p.physical_path_id,thermal_zone_id=p.thermal_zone_id,
        actual_reference_flow_m3_h=q*at(p.fraction_of_actual_casing_leak,k))for p in source]
    supply=paths(case.supply_paths,sup);extract=paths(case.extract_paths,eta)
    errors=[math.fsum([fans[0],-distribution_supply_m3_h,-math.fsum(p['actual_reference_flow_m3_h']for p in supply)]),
        math.fsum([fans[1],-distribution_extract_m3_h,-math.fsum(p['actual_reference_flow_m3_h']for p in extract)])]
    if max(abs(e)for e in errors)>256*math.ulp(max(1.,*fans)):raise ArithmeticError('Neuzavřený skutečný průtok skříně versus potrubí.')
    return dict(supply_fan_reference_m3_h=fans[0],extract_fan_reference_m3_h=fans[1],supply_casing_leak_reference_m3_h=sup,
        extract_casing_leak_reference_m3_h=eta,supply_paths=supply,extract_paths=extract,
        supply_volume_balance_error_m3_h=errors[0],extract_volume_balance_error_m3_h=errors[1],
        absent_HR_corrections_are_exactly_one=True,conductive_wall_exchange_or_internal_HR_cross_leakage_inferred=False)
