"""Source design for a tight central recirculated supply/return stream."""
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_detailed_heat_recovery import FrostProtection
from .penb_rotary_heat_recovery import Source as RotaryCore
from .penb_other_heat_recovery import Source as OtherCore
from .penb_liquid_loop_recovery import Source as LiquidCore

BRANCH='central_shared_balanced_post_recovery_recirculation_tight_ducts'
METHOD='EN16798-5-1-one-central-device-tight-balanced-return-recirculation-v1'
Flow=Annotated[Number,Field(ge=0,le=1e7)]
Vector=Annotated[list[Flow],Field(min_length=8760,max_length=8760)]
Fraction=Annotated[Number,Field(ge=0,le=1)]
FractionSchedule=Fraction | Annotated[list[Fraction],Field(min_length=8760,max_length=8760)]


class UpstreamDryCoreCurve(Model):
    method:Literal['documented_dry_40_43_curve_on_actual_core_flows']
    product_basis:Basis
    nominal_temperature_effectiveness:Fraction
    nominal_air_velocity_m_s:Annotated[Number,Field(gt=0,le=100)]
    design_maximum_air_velocity_m_s:Annotated[Number,Field(gt=0,le=100)]
    nominal_recovery_supply_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    velocity_factor_C1_s_m:Annotated[Number,Field(ge=-100,le=100)]
    velocity_factor_C2:Annotated[Number,Field(ge=0,le=100)]
    minimum_supply_flow_m3_h:Flow
    maximum_supply_flow_m3_h:Flow
    minimum_extract_to_supply_ratio:Fraction
    maximum_extract_to_supply_ratio:Fraction

    @model_validator(mode='after')
    def valid_domain(self):
        if (self.maximum_supply_flow_m3_h<=self.minimum_supply_flow_m3_h
            or self.maximum_extract_to_supply_ratio<=self.minimum_extract_to_supply_ratio):
            raise ValueError('Výrobková křivka potřebuje platný rozsah průtoku a poměru odvodu k přívodu.')
        return self


class UpstreamMoistureRecovery(Model):
    method:Literal['documented_moisture_effectiveness_on_actual_upstream_core_flows']
    source_basis:Basis
    running_supply_moisture_effectiveness:FractionSchedule
    # Mean auxiliary electricity in the source hour, separate from fans.
    auxiliary_electricity_kwh:Vector
    auxiliary_basis:Basis
    auxiliary_heat_boundary:Literal['outside_both_air_streams']


class UpstreamFrostReturn(Model):
    topology:Literal['extract_takeoff_before_recovery_to_supply_before_recovery']
    source_basis:Basis
    diverted_return_fraction:FractionSchedule
    supply_temperature_effectiveness_at_actual_flows:FractionSchedule | None=Field(default=None,exclude_if=lambda v:v is None)
    dry_core_curve:UpstreamDryCoreCurve | None=Field(default=None,exclude_if=lambda v:v is None)
    moisture_recovery:UpstreamMoistureRecovery | None=Field(default=None,exclude_if=lambda v:v is None)
    core_product:Annotated[RotaryCore | OtherCore | LiquidCore,Field(discriminator='method')] | None=Field(default=None,exclude_if=lambda v:v is None)
    core_product_upstream_application_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    liquid_loop_88b_actual_core_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    rotary_upstream_D2_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    other_upstream_A7_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    effectiveness_basis:Basis
    minimum_exhaust_leaving_temperature_c:Annotated[Number,Field(ge=-80,le=80)]
    fan_heat_boundary:Literal['supply_fan_after_treatment_extract_fan_before_takeoff_no_extract_air_heat']

    @model_validator(mode='after')
    def single_effectiveness_source(self):
        if sum(x is not None for x in (self.supply_temperature_effectiveness_at_actual_flows,self.dry_core_curve,self.core_product))!=1:
            raise ValueError('Dolož právě jednu účinnost při skutečných průtocích, křivku nebo konkrétní výrobek.')
        if self.moisture_recovery is not None and self.supply_temperature_effectiveness_at_actual_flows is None:
            raise ValueError('Samostatná účinnost vlhkosti vyžaduje doloženou teplotní účinnost stejného výrobku.')
        product=self.core_product
        liquid=isinstance(product,LiquidCore)
        speed=isinstance(product,RotaryCore) and product.heat_recovery_control=='SPEED_from_defining_D1'
        other_controlled=isinstance(product,OtherCore) and product.heat_recovery_control=='controlled_bypass'
        other_map=other_controlled and product.controlled_moisture_function is not None
        if other_map!=(self.other_upstream_A7_basis is not None):
            raise ValueError('Řízená mapa OTHER před ZZT potřebuje vlastní doklad použitelnosti A.7.')
        if speed!=(self.rotary_upstream_D2_basis is not None):
            raise ValueError('Regulace otáček před ZZT potřebuje vlastní podklad pro D.2 před protimrazovým směšováním.')
        if speed and product.speed_solution!='D1_defining_relation_real_root_source_review_required':
            raise ValueError('Skutečná regulace rotoru potřebuje řešení definujícího vztahu D.1.')
        if liquid!=(self.liquid_loop_88b_actual_core_basis is not None):
            raise ValueError('Kapalinový okruh před ZZT potřebuje vlastní podklad 88b pro skutečný průtok jádrem a jeho předané teplo.')
        if (product is None)!=(self.core_product_upstream_application_basis is None):
            raise ValueError('Použití výrobku se smíšeným vstupem vyžaduje vlastní doloženou oblast.')
        if product is not None and (
            (product.heat_recovery_control!='NO_CTRL' and not (speed or liquid or other_controlled))
            or product.frost_protection.method!='source_documented_frost_free_domain'
            or product.fan_layout!='SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery'
            or product.extract_upstream_fan_air_heat_fraction!=0.
        ):
            raise ValueError('Výrobek před ZZT vyžaduje vlastní provozní oblast, podporované řízení a shodné ventilátory.')
        return self


class Control(Model):
    source_basis:Basis
    recirculation_control:Literal['FIX','VARIABLE']
    supply_temperature_control:Literal['NO_CTRL','controlled']
    heat_recovery_control:Literal['NO_CTRL','controlled']
    controlled_temperature_interpretation:Literal['printed_Eq36b','EPB_Center_2022_comment10_proposal']
    interpretation_basis:Basis
    recovery_control_applicability:Literal['no_frost_no_ground_preheater_tight_balanced_product_domain',
        'owned_fixed_dry_core_frost_on_balanced_post_recovery_recirculation',
        'owned_controlled_dry_core_39_48_on_balanced_post_recovery_recirculation',
        'owned_upstream_frost_return_dry_balanced_central_device',
        'owned_upstream_frost_return_moisture_balanced_central_device']
    recovery_control_basis:Basis
    minimum_frost_free_outdoor_temperature_c:Annotated[Number,Field(ge=-80,le=80)] | None=Field(default=None,exclude_if=lambda v:v is None)
    frost_protection:FrostProtection | None=Field(default=None,exclude_if=lambda v:v is None)
    upstream_frost_return:UpstreamFrostReturn | None=Field(default=None,exclude_if=lambda v:v is None)
    recovery_controller:Literal['modulate_effectiveness_to_requested_temperature_with_physical_bypass_bound']
    bypass_moisture_control:Literal['joint_bypass_of_temperature_and_moisture_recovery']
    nominal_supply_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    actual_supply_flow_by_zone:dict[str,Vector]
    design_required_outdoor_flow_by_zone:dict[str,Flow]
    fan_flow_boundary:Literal['Eq25_26_tight_factors_1_both_AHU_fans_at_total_return_supply_flow']
    fan_count:Annotated[int,Field(strict=True,ge=1,le=20)]
    per_fan_specific_power_ws_m3:Annotated[Number,Field(gt=0,le=1e5)]
    fan_product_basis:Basis

    @model_validator(mode='after')
    def own_frost_source(self):
        frost=self.frost_protection
        wet_upstream=self.recovery_control_applicability=='owned_upstream_frost_return_moisture_balanced_central_device'
        upstream=wet_upstream or self.recovery_control_applicability=='owned_upstream_frost_return_dry_balanced_central_device'
        if upstream!=(self.upstream_frost_return is not None):
            raise ValueError('Recirkulace před ZZT potřebuje vlastní popis skutečné odbočky a průtoků.')
        if upstream:
            product=self.upstream_frost_return.core_product
            if wet_upstream!=(self.upstream_frost_return.moisture_recovery is not None or isinstance(product,(RotaryCore,OtherCore))):
                raise ValueError('Zvolená suchá nebo vlhkostní větev musí odpovídat skutečnému jádru.')
            if frost is not None or self.minimum_frost_free_outdoor_temperature_c is not None or self.heat_recovery_control!='NO_CTRL':
                raise ValueError('Ochrana vratným vzduchem před ZZT má vlastní zdroj a nepřebírá regulátor recirkulace za ZZT.')
            if isinstance(product,LiquidCore) and product.heat_recovery_control=='controlled_liquid_loop' and self.supply_temperature_control!='controlled':
                raise ValueError('Řízený kapalinový okruh potřebuje skutečný teplotní požadavek přívodu.')
            if isinstance(product,OtherCore) and product.heat_recovery_control=='controlled_bypass' and self.supply_temperature_control!='controlled':
                raise ValueError('Řízený obtok OTHER potřebuje skutečný teplotní požadavek přívodu.')
            return self
        if self.recovery_control_applicability=='no_frost_no_ground_preheater_tight_balanced_product_domain':
            if frost is not None or self.minimum_frost_free_outdoor_temperature_c is None:
                raise ValueError('Oblast bez námrazy vyžaduje svoji mez a nemůže převzít protimrazové zařízení.')
        elif self.minimum_frost_free_outdoor_temperature_c is not None or frost is None or self.supply_temperature_control!='controlled':
            raise ValueError('Protimrazová recirkulace potřebuje vlastní ochranu a skutečný teplotní požadavek přívodu.')
        elif self.recovery_control_applicability=='owned_controlled_dry_core_39_48_on_balanced_post_recovery_recirculation':
            if self.heat_recovery_control!='controlled' or frost.method not in ('DIRECT','INDIRECT_BYPASS','INDIRECT_PREHEAT'):
                raise ValueError('Řízené suché jádro potřebuje vlastní přímé odmrazování, nepřímý obtok nebo předehřívač.')
        elif frost.method not in ('DIRECT','INDIRECT_PREHEAT') or self.heat_recovery_control!='NO_CTRL':
            raise ValueError('Pevné suché jádro potřebuje NO_CTRL a vlastní přímé odmrazování nebo předehřívač.')
        if frost is not None and frost.preheater is not None and frost.preheater.inlet_boundary!='same_outdoor_air_without_ground_preheater_all_outdoor_fODA1':
            raise ValueError('Těleso recirkulace potřebuje vlastní čistě venkovní proud před výměníkem.')
        return self


def branch_flow(group,services,zid):
    return (group.recirculation.actual_supply_flow_by_zone[zid] if group.recirculation is not None
        else services['zones'][zid]['mechanical_flow_m3_h'])
