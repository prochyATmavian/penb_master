"""Source units and genuine room states for detailed annual AHU transport.

No bound result/profile hashes live inside the source design. Actual unit
operating flows are distinct from normative terminal requests and from
delivered room flows including leakage. Passive leak recipients own water
and pressure state without acquiring a fictitious room AHU or fan.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_active_ahu_models import Digest,Role,YEAR
from . import penb_active_ahu_annual as legacy
from .penb_coil_source_models import CoilSupply
from . import penb_humidity_path as moisture
from . import penb_duct_leakage_flow as flow
from . import penb_ahu_flow_control as operating_flow
from . import penb_ahu_envelope_leakage as casing
from . import penb_ahu_generation_loss as generation_loss
from . import penb_ahu_fan_products as fan_products
from . import penb_ground_air_preheat as ground_preheat
from . import penb_detailed_heat_recovery as recovery
from . import penb_rotary_heat_recovery as rotary
from . import penb_liquid_loop_recovery as liquid_loop
from . import penb_other_heat_recovery as other_recovery
from . import penb_m5_coil_boundary as m5_coil
from . import penb_ahu_temperature_control as temperature_control
from . import penb_steam_carrier as steam_carrier
from . import penb_extract_adiabatic as extract_adiabatic
from . import penb_supply_fan_position as sup_fan_position
from . import penb_recovery_flow_correction as recovery_correction
from .penb_vzt_reference_partition import Source as ReferenceStreamPartition

METHOD='source-bound-detailed-leaky-AHU-annual-v1'
Vector=Annotated[list[Annotated[Number,Field(ge=0,le=1e7)]],Field(min_length=YEAR,max_length=YEAR)]
SignedExtract=Annotated[list[Annotated[Number,Field(ge=-1e7,le=0)]],Field(min_length=YEAR,max_length=YEAR)]
TemperatureVector=Annotated[list[Annotated[Number,Field(ge=-80,le=80)]],Field(min_length=YEAR,max_length=YEAR)]
PercentVector=Annotated[list[Annotated[Number,Field(ge=0,le=100)]],Field(min_length=YEAR,max_length=YEAR)]
Factor=Annotated[Number,Field(ge=1,le=1000)]
FactorSeries=Factor | Annotated[list[Factor],Field(min_length=YEAR,max_length=YEAR)]


def at(value,k):return value[k]if isinstance(value,list)else value


class Location(Model):
    leakage_path_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    destination:Literal['conditioned_thermal_zone','outside_thermal_model']
    thermal_zone_id:str | None=Field(default=None,min_length=1,max_length=100)
    leakage_factor_part:FactorSeries

    @model_validator(mode='after')
    def real_recipient(self):
        if (self.destination=='conditioned_thermal_zone')!=(self.thermal_zone_id is not None):
            raise ValueError('Netěsnost má vlastní skutečnou místnost nebo výslovný vnější okraj.')
        return self


class Terminal(Model):
    physical_terminal_id:str=Field(min_length=1,max_length=100)
    ventilation_zone_id:str=Field(min_length=1,max_length=100)
    served_thermal_zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    requested_supply_flow_m3_h:Vector
    requested_extract_M5_signed_m3_h:SignedExtract
    supply_leakage_factor:FactorSeries
    extract_leakage_factor:FactorSeries
    supply_leak_locations:list[Location]=Field(default_factory=list,max_length=100)
    extract_leak_locations:list[Location]=Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def complete_leak_partition(self):
        for whole,parts in [(self.supply_leakage_factor,self.supply_leak_locations),(self.extract_leakage_factor,self.extract_leak_locations)]:
            times=range(YEAR)if isinstance(whole,list)or any(isinstance(p.leakage_factor_part,list)for p in parts)else [0]
            if any(not math.isclose(at(whole,k)-1,math.fsum(at(p.leakage_factor_part,k)-1 for p in parts),rel_tol=1e-12,abs_tol=1e-12)for k in times):
                raise ValueError('Hodinové díly úniků musí přesně pokrývat vlastní celý činitel potrubí.')
        return self


class ZeroRequestDistribution(Model):
    method:Literal['source_declared_fixed_branch_inlet_flow_shares_at_zero_total_terminal_request']
    source_basis:Basis
    shares_by_physical_terminal_id:dict[str,Annotated[Number,Field(ge=0,le=1)] | Annotated[list[Annotated[Number,Field(ge=0,le=1)]],Field(min_length=YEAR,max_length=YEAR)]]=Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def closed_year(self):
        values=self.shares_by_physical_terminal_id.values()
        times=range(YEAR)if any(isinstance(v,list)for v in values)else [0]
        if any(not math.isclose(math.fsum(at(v,k)for v in values),1.,rel_tol=1e-12,abs_tol=1e-12)for k in times):
            raise ValueError('Každá hodina doloženého rozdělení větví musí obsahovat celý proud právě jednou.')
        return self


class Network(Model):
    physical_network_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    actual_supply_duct_inlet_m3_h:Vector | None=Field(default=None)
    actual_extract_duct_outlet_m3_h:Vector | None=Field(default=None)
    actual_operating_flow_basis:Basis
    operating_flow_control:operating_flow.Control | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_supply_outdoor_bypass:flow.OutdoorBypass | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_extract_outdoor_bypass:flow.OutdoorBypass | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_supply_branch_distribution:ZeroRequestDistribution | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_extract_branch_distribution:ZeroRequestDistribution | None=Field(default=None,exclude_if=lambda v:v is None)
    terminals:list[Terminal]=Field(min_length=1,max_length=100)
    extract_water_interpretation:Literal['printed_Eq20','source_declared_normalized_mass_mixing']
    interpretation_basis:Basis
    wall_heat_boundary:Literal['source_documented_adiabatic_no_conductive_heat_or_water_exchange']
    wall_boundary_basis:Basis

    @model_validator(mode='after')
    def actual_operating_source(self):
        terminals={t.physical_terminal_id for t in self.terminals}
        for distribution,route in [(self.zero_request_supply_branch_distribution,self.zero_request_supply_outdoor_bypass),
                (self.zero_request_extract_branch_distribution,self.zero_request_extract_outdoor_bypass)]:
            if distribution is not None and (set(distribution.shares_by_physical_terminal_id)!=terminals or route is not None):
                raise ValueError('Nulové rozdělení potřebuje přesné fyzické větve bez druhého celého proudu do venkovního obtoku.')
        control=self.operating_flow_control
        if control is None:
            if self.actual_supply_duct_inlet_m3_h is None or self.actual_extract_duct_outlet_m3_h is None:
                raise ValueError('Skutečné provozní průtoky potřebují vlastní8760hodinový zdroj nebo úplnou normovou regulaci.')
            return self
        supply=[];extract=[]
        for k in range(YEAR):
            sup=math.fsum(at(t.supply_leakage_factor,k)*t.requested_supply_flow_m3_h[k]for t in self.terminals)
            eta=-math.fsum(at(t.extract_leakage_factor,k)*t.requested_extract_M5_signed_m3_h[k]for t in self.terminals)
            result=operating_flow.interval(control,hour=k,requested_supply_m3_h=sup,requested_extract_m3_h=eta)
            supply.append(result['supply_m3_h']);extract.append(result['extract_m3_h'])
        for original,derived in [(self.actual_supply_duct_inlet_m3_h,supply),(self.actual_extract_duct_outlet_m3_h,extract)]:
            if original is not None and original!=derived:
                raise ValueError('Doložené skutečné průtoky odporují zvolené normové regulaci; nesmí se potichu přepsat ani přizpůsobit výsledku.')
        self.actual_supply_duct_inlet_m3_h=supply;self.actual_extract_duct_outlet_m3_h=extract
        return self

    def room_ids(self):
        return {t.served_thermal_zone_id for t in self.terminals}|{p.thermal_zone_id for t in self.terminals for p in [*t.supply_leak_locations,*t.extract_leak_locations]if p.thermal_zone_id is not None}


class Fan(Model):
    nominal_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    per_fan_specific_power_ws_m3:Annotated[Number,Field(ge=0,le=1e6)] | None=Field(default=None,exclude_if=lambda v:v is None)
    product_basis:Basis
    product_performance:fan_products.Product | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def single_power_method(self):
        if (self.product_performance is None)==(self.per_fan_specific_power_ws_m3 is None):
            raise ValueError('Ventilátor potřebuje právě jednu vlastní metodu elektřiny: doložené SFP nebo výrobkové funkce72–75.')
        return self


class UnitRating(Model):
    physical_device_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    origin:Literal['documented','estimated']
    estimate_note:str | None=Field(default=None,min_length=10,max_length=2000)
    nominal_supply_flow_m3_h:Annotated[Number,Field(gt=0,le=1e9)]
    nominal_heating_output_kw:Annotated[Number,Field(gt=0,le=1e6)] | None=None
    nominal_cooling_output_kw:Annotated[Number,Field(gt=0,le=1e6)] | None=None
    nominal_humidifier_input_kw:Annotated[Number,Field(gt=0,le=1e6)] | None=None

    @model_validator(mode='after')
    def provenance(self):
        if (self.origin=='estimated')!=(self.estimate_note is not None):raise ValueError('Odhad štítkového údaje potřebuje vlastní důvod, nikoli domnělý doklad.')
        return self


class ReferenceRecoveryDesign(Model):
    method: Literal['CZ-reference-detailed-hourly-recovery-v1']
    role: Literal['classification','requirement']
    source_basis: Basis
    annual_heating_efficiency: Literal[0.,.30] | None


RECIRCULATION_BOUNDARY = 'extract_after_fan_to_supply_before_treatment_without_heat_recovery'
RECIRCULATION_RECOVERY_BOUNDARY = 'extract_after_fan_split_before_plate_recovery_mix_after_plate'
RECIRCULATION_ROTARY_BOUNDARY = 'extract_after_fan_split_before_rotary_recovery_mix_after_rotor'
RECIRCULATION_LIQUID_BOUNDARY = 'extract_after_fan_split_before_liquid_recovery_mix_after_supply_coil'
RECIRCULATION_OTHER_BOUNDARY = 'extract_after_fan_split_before_OTHER_recovery_mix_after_core'
RECIRCULATING_RECOVERY_TYPES = {
    RECIRCULATION_RECOVERY_BOUNDARY: recovery.Source,
    RECIRCULATION_ROTARY_BOUNDARY: rotary.Source,
    RECIRCULATION_LIQUID_BOUNDARY: liquid_loop.Source,
    RECIRCULATION_OTHER_BOUNDARY: other_recovery.Source,
}


class DuctedRecirculation(Model):
    source_basis: Basis
    position: Literal['extract_after_fan_to_supply_before_treatment_without_heat_recovery',
        'extract_after_fan_split_before_plate_recovery_mix_after_plate',
        'extract_after_fan_split_before_rotary_recovery_mix_after_rotor',
        'extract_after_fan_split_before_liquid_recovery_mix_after_supply_coil',
        'extract_after_fan_split_before_OTHER_recovery_mix_after_core']
    extract_fan_heat_boundary: Literal['source_declared_no_extract_fan_heat_to_air',
        'same_actual_extract_fan_before_return_split_heat_distributed_once']
    branch_components_basis: Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    upstream_supply_fan_flow: Literal['fresh_outdoor_branch_only_before_recovery_and_return_mix'] | None=Field(default=None,exclude_if=lambda v:v is None)
    return_reference_flow_m3_h: Vector


class Device(Model):
    physical_device_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    equipment_owner_room_id:str=Field(min_length=1,max_length=100)
    source:CoilSupply
    source_network_boundary:Literal['generation_to_coil_water_or_refrigerant_excludes_air_distribution']
    source_network_boundary_basis:Basis
    network:Network
    supply_fan:Fan
    extract_fan:Fan
    supply_fan_air_heat_fraction:Annotated[Number,Field(ge=0,le=1)]
    fan_heat_basis:Basis
    unit_air_boundary:Literal['all_outdoor_no_AHU_internal_leakage_recirculation_recovery_or_ground_preheater',
        'extract_after_fan_to_supply_before_treatment_without_heat_recovery',
        'extract_after_fan_split_before_plate_recovery_mix_after_plate',
        'extract_after_fan_split_before_rotary_recovery_mix_after_rotor',
        'extract_after_fan_split_before_liquid_recovery_mix_after_supply_coil',
        'extract_after_fan_split_before_OTHER_recovery_mix_after_core',
        'all_outdoor_no_AHU_internal_leakage_recirculation_or_recovery_with_source_owned_ground_preheater',
        'all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
        'all_outdoor_tight_rotary_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
        'all_outdoor_tight_liquid_loop_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
        'all_outdoor_tight_OTHER_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
        'standardized_M5_recovery_corrections_on_owned_core_no_microscopic_internal_path_claim']
    unit_air_boundary_basis:Basis
    supply_target_temperature_c:TemperatureVector | None=Field(default=None,exclude_if=lambda v:v is None)
    temperature_control_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    supply_temperature_control:temperature_control.Control | None=Field(default=None,exclude_if=lambda v:v is None)
    humidity_control:Literal['intersection_of_served_room_supply_limits','source_selected_critical_room','no_room_humidity_control']
    critical_room_id:str | None=Field(default=None,min_length=1,max_length=100)
    humidity_control_basis:Basis
    cooling_coil:legacy.CoolingCoil | None
    heating_coil:legacy.HeatingCoil | None
    heating_coil_position:Literal['before_humidifier','after_humidifier'] | None
    heating_coil_position_basis:Basis | None
    humidifier:moisture.Humidifier | None
    steam_generation:legacy.SteamGeneration | steam_carrier.Source | None
    adiabatic_reheat_service:Literal['heating','humidity'] | None
    adiabatic_reheat_allocation_basis:Basis | None
    dehumidification_reheat_service:Literal['heating','humidity'] | None
    dehumidification_reheat_allocation_basis:Basis | None
    auxiliary_ventilation_electricity_kwh:Vector
    auxiliary_basis:Basis
    documentary_rating:UnitRating | None=Field(default=None,exclude_if=lambda v:v is None)
    external_casing_leakage:casing.Casing | None=Field(default=None,exclude_if=lambda v:v is None)

    normative_generation_loss:generation_loss.Loss | None=Field(default=None,exclude_if=lambda v:v is None)
    fan_operating_control:fan_products.Control | None=Field(default=None,exclude_if=lambda v:v is None)
    ground_air_preheater:ground_preheat.Source | None=Field(default=None,exclude_if=lambda v:v is None)
    heat_recovery:Annotated[recovery.Source | rotary.Source | liquid_loop.Source | other_recovery.Source,Field(discriminator='method')] | None=Field(default=None,exclude_if=lambda v:v is None)
    reference_recovery_design:ReferenceRecoveryDesign | None=Field(default=None,exclude_if=lambda v:v is None)
    heat_recovery_fan_pressure_allocation:liquid_loop.FanPressureAllocation | None=Field(default=None,exclude_if=lambda v:v is None)
    extract_adiabatic_cooling:extract_adiabatic.Source | None=Field(default=None,exclude_if=lambda v:v is None)
    supply_fan_position:sup_fan_position.Source | None=Field(default=None,exclude_if=lambda v:v is None)
    recovery_flow_correction:recovery_correction.Source | None=Field(default=None,exclude_if=lambda v:v is None)
    recirculation:DuctedRecirculation | None=Field(default=None,exclude_if=lambda v:v is None)

    def air_room_ids(self):
        return self.network.room_ids()|(self.external_casing_leakage.room_ids()if self.external_casing_leakage is not None else set())

    def room_ids(self):
        steam=self.steam_generation
        return (self.air_room_ids()|(self.normative_generation_loss.room_ids()if self.normative_generation_loss is not None else set())
            |({steam.room_loss.recipient_thermal_zone_id}if steam is not None and steam.room_loss is not None else set()))

    def humidity_without_temperature_control(self):
        c=self.supply_temperature_control
        return c is not None and c.mode=='NO_CTRL'and c.uncontrolled_boundary=='no_temperature_coils_independent_humidifier_no_thermal_setpoint'

    def internal_humidity_temperature_control(self):
        c=self.supply_temperature_control
        return c is not None and c.mode=='NO_CTRL'and c.uncontrolled_boundary=='internal_53a_54_67a_control_without_external_temperature_setpoint'

    def casing_flow_source(self):return self.external_casing_leakage or self.normative_generation_loss

    def has_recirculating_recovery(self):
        return self.unit_air_boundary in RECIRCULATING_RECOVERY_TYPES

    def has_recirculating_rotor_speed_control(self):
        return (self.unit_air_boundary == RECIRCULATION_ROTARY_BOUNDARY
            and self.heat_recovery.heat_recovery_control == 'SPEED_from_defining_D1')

    @model_validator(mode='after')
    def actual_source(self):
        recirculating = self.unit_air_boundary == RECIRCULATION_BOUNDARY or self.has_recirculating_recovery()
        if (recirculating != (self.recirculation is not None)
                or (self.recirculation is not None and self.recirculation.position != self.unit_air_boundary)):
            raise ValueError('Recirkulace v netěsném potrubí vyžaduje vlastní umístění odbočky a hodinový průtok.')
        if self.recirculation is not None:
            composed=self.recirculation.branch_components_basis is not None
            dry = (self.humidity_control == 'no_room_humidity_control'
                and self.cooling_coil is None and self.humidifier is None)
            temperature_only_cooling = (self.humidity_control == 'no_room_humidity_control'
                and self.cooling_coil is not None and self.cooling_coil.m5_intermediate_boundary is None
                and self.humidifier is None and self.heating_coil_position == 'after_humidifier')
            wet = (self.unit_air_boundary in (RECIRCULATION_BOUNDARY, RECIRCULATION_RECOVERY_BOUNDARY,
                    RECIRCULATION_ROTARY_BOUNDARY, RECIRCULATION_LIQUID_BOUNDARY,RECIRCULATION_OTHER_BOUNDARY)
                and (self.cooling_coil is not None or composed)
                and (self.cooling_coil is None or self.cooling_coil.m5_intermediate_boundary is None or composed)
                and self.humidity_control == 'source_selected_critical_room'
                and (self.heating_coil_position == 'after_humidifier' or composed)
                and self.dehumidification_reheat_service is not None
                and (self.humidifier is None or isinstance(self.humidifier, moisture.SteamHumidifier)
                    and self.humidifier.energy_carrier == 'electricity' or composed))
            if (not composed and (self.heating_coil is None or self.supply_target_temperature_c is None
                    or not (dry or temperature_only_cooling or wet)
                    or (not composed and any(x is not None for x in (self.ground_air_preheater, self.casing_flow_source(), self.extract_adiabatic_cooling,
                        self.supply_fan_position, self.network.operating_flow_control,
                        self.network.zero_request_supply_outdoor_bypass, self.network.zero_request_extract_outdoor_bypass))))):
                raise ValueError('Tato recirkulace vyžaduje suchý ohřev, teplotně řízené chlazení bez zvlhčovače nebo vlhkostní řízení s kritickou zónou a doloženým dohřevem, případně se ZZT. Zvlhčovač může používat elektrickou páru.')
            if self.has_recirculating_recovery():
                exchanger = self.heat_recovery
                expected_type = RECIRCULATING_RECOVERY_TYPES[self.unit_air_boundary]
                if (type(exchanger) is not expected_type
                        or (not composed and (recovery.normative_exhaust_boundary(exchanger)
                        or exchanger.extract_upstream_fan_air_heat_fraction
                        or exchanger.fan_layout != 'SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery'
                        or self.heat_recovery_fan_pressure_allocation is not None))):
                    raise ValueError('Recirkulace se ZZT vyžaduje odpovídající doložený výměník a polohy ventilátorů bez přenosu vzduchu mezi proudy.')
                if (self.has_recirculating_rotor_speed_control()
                        and exchanger.speed_solution != 'D1_defining_relation_real_root_source_review_required'):
                    raise ValueError('Řízení otáček s recirkulací vyžaduje numerické řešení D.1. Tištěná D.3 slouží ke kontrolnímu přepočtu.')
                if expected_type is liquid_loop.Source and exchanger.frost_protection.method not in (
                        'source_documented_frost_free_domain', 'INDIRECT_PREHEAT'):
                    raise ValueError('Kapalinové ZZT s touto recirkulací vyžaduje doložený rozsah bez námrazy nebo nepřímý předehřev.')
                indirect = exchanger.frost_protection.method in ('INDIRECT_BYPASS', 'INDIRECT_PREHEAT')
                if expected_type is recovery.Source and exchanger.heat_recovery_control != ('controlled_bypass' if indirect else 'NO_CTRL'):
                    raise ValueError('Nepřímá protimrazová ochrana deskového ZZT s recirkulací vyžaduje řízený obtok. Provoz bez námrazy a přímé odmrazování používají NO_CTRL.')
            if composed:
                if self.external_casing_leakage is not None and self.external_casing_leakage.extract_state_boundary not in (
                        'external_casing_intakes_join_return_before_recirculation_split_without_heat_recovery',casing.RECOVERY_STAGE):
                    raise ValueError('Netěsnost skříně před vratnou odbočkou potřebuje vlastní výslovně doložené umístění.')
                if self.normative_generation_loss is not None or self.recovery_flow_correction is not None:
                    raise ValueError('Fyzická vratná odbočka nepřebírá virtuální M5 korekční proudy bez vlastního mapování.')
                upper=self.supply_fan_position is not None and self.supply_fan_position.SUP_FAN_LOC=='UP_HR'
                if upper!=(self.recirculation.upstream_supply_fan_flow is not None):
                    raise ValueError('Horní ventilátor recirkulační jednotky potřebuje vlastní čerstvý průtok před směšováním.')
                eta_heat=self.heat_recovery is not None and self.heat_recovery.extract_upstream_fan_air_heat_fraction>0.
                if eta_heat!=(self.recirculation.extract_fan_heat_boundary=='same_actual_extract_fan_before_return_split_heat_distributed_once'):
                    raise ValueError('Teplo stejného odvodního ventilátoru musí mít výslovné jediné rozdělení před vratnou odbočkou.')
            for k, (ret, supply, extract) in enumerate(zip(self.recirculation.return_reference_flow_m3_h,
                    self.network.actual_supply_duct_inlet_m3_h, self.network.actual_extract_duct_outlet_m3_h, strict=True), 1):
                if ret > extract or (ret > 0. and ret >= supply):
                    raise ValueError(f'Hodina {k}: vratný průtok překročil dostupný odvod nebo nezachoval kladný venkovní přívod.')
        if (self.supply_target_temperature_c is not None)==(self.supply_temperature_control is not None):
            raise ValueError('Jednotka potřebuje právě jeden vlastní teplotní plán nebo regulátor29, ne oba ani žádný.')
        if self.supply_temperature_control is None and self.temperature_control_basis is None:
            raise ValueError('Původní přívodní teplotní plán potřebuje vlastní zdroj.')
        if self.supply_temperature_control is not None:
            c=self.supply_temperature_control
            if self.temperature_control_basis is not None and self.temperature_control_basis!=c.source_basis:
                raise ValueError('Dvojí zdroj téhož teplotního regulátoru si nesmí odporovat.')
            if c.mode=='NO_CTRL':
                humidity_only=self.humidity_without_temperature_control()
                internal_control=self.internal_humidity_temperature_control()
                if internal_control and self.cooling_coil is not None and self.cooling_coil.controller!=m5_coil.NOCTRL:
                    raise ValueError('NO_CTRL chladič potřebuje vlastní návaznost53a/54/61; nelze potichu použít řízenou53b.')
                forbidden=()if internal_control else (self.heating_coil,self.cooling_coil,self.adiabatic_reheat_service,self.dehumidification_reheat_service)
                if not humidity_only and not internal_control:forbidden=(*forbidden,self.humidifier,self.steam_generation)
                if any(x is not None for x in forbidden)or(humidity_only and self.humidifier is None):
                    raise ValueError('Vybraná NO_CTRL hranice potřebuje vlastní skutečnou nepřítomnost teplotních akčních členů a odpovídající přítomnost/nepřítomnost samostatného zvlhčovače.')
                owned_rotary34b=isinstance(self.heat_recovery,rotary.Source)and self.heat_recovery.frost_protection.preheater is not None and self.heat_recovery.indirect_preheat_request_boundary=='main_owned34_before_modulation_no_external_NOCTRL_setpoint'
                owned_other34b=isinstance(self.heat_recovery,other_recovery.Source) and self.heat_recovery.frost_control_boundary is not None
                if self.heat_recovery is not None and self.heat_recovery.heat_recovery_control!='NO_CTRL'and not (owned_rotary34b or owned_other34b):
                    raise ValueError('Vybraná NO_CTRL jednotka potřebuje vlastní NO_CTRL režim ZZT.')
                if self.ground_air_preheater is not None and self.ground_air_preheater.ground_preheat_control!='NO_CTRL':
                    raise ValueError('Vybraná NO_CTRL jednotka potřebuje vlastní NO_CTRL zemní výměník.')
                prohibited_ratings=('nominal_heating_output_kw','nominal_cooling_output_kw')if humidity_only else ('nominal_heating_output_kw','nominal_cooling_output_kw','nominal_humidifier_input_kw')
                if internal_control:
                    prohibited_ratings=tuple(key for key,actuator in [('nominal_heating_output_kw',self.heating_coil),('nominal_cooling_output_kw',self.cooling_coil),('nominal_humidifier_input_kw',self.humidifier)]if actuator is None)
                if self.documentary_rating is not None and any(getattr(self.documentary_rating,key)is not None for key in prohibited_ratings):
                    raise ValueError('NO_CTRL bez akčních členů nesmí zdědit jejich štítkové výkony.')
        if self.cooling_coil is not None:
            if self.cooling_coil.controller==m5_coil.NOCTRL and not self.internal_humidity_temperature_control():
                raise ValueError('Zdrojový M4 NO_CTRL chladič patří právě vlastnímu vnitřnímu53a/67a řízení bez vnějšího setpointu.')
            b=self.cooling_coil.m5_intermediate_boundary
            if (b is not None and b.scope!=m5_coil.ORDERED_CHAIN
                    and (self.humidifier is not None or self.heating_coil_position=='before_humidifier')):
                raise ValueError('První zdrojová B8 mezivrstva nemá souběžný zvlhčovač ani upstream ohřívač.')
        corrected=self.recovery_flow_correction is not None
        if corrected!=(self.unit_air_boundary=='standardized_M5_recovery_corrections_on_owned_core_no_microscopic_internal_path_claim'):
            raise ValueError('Normové25/26 potřebují vlastní výslovnou M5 hranici; nesmějí přeznačit fyzicky těsné jádro.')
        has_recovery=self.has_recirculating_recovery() or self.unit_air_boundary in (
            'all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
            'all_outdoor_tight_rotary_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
            'all_outdoor_tight_liquid_loop_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
            'all_outdoor_tight_OTHER_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater',
            'standardized_M5_recovery_corrections_on_owned_core_no_microscopic_internal_path_claim')
        if has_recovery!=(self.heat_recovery is not None):
            raise ValueError('Skutečné ZZT potřebuje vlastní výrobek a totožnou deklarovanou hranici jednotky.')
        if has_recovery and self.external_casing_leakage is not None and (
                self.external_casing_leakage.method!=casing.RECOVERY_METHOD or corrected):
            raise ValueError('Stávající fyzická skříň má výslovnou noHR hranici; pro ZZT nelze přepsat její umístění netěsností.')
        upper=self.supply_fan_position is not None and self.supply_fan_position.SUP_FAN_LOC=='UP_HR'
        if corrected:
            c=self.recovery_flow_correction;hr=self.heat_recovery
            if c.recirculation is not None:
                recovery_correction.rca.verify_distribution(c.recirculation,self.network,self.supply_fan.nominal_flow_m3_h)
            if hr is None or not recovery.normative_exhaust_boundary(hr):
                raise ValueError('25–38 potřebují vlastní jádro a výslovnou M5 hranici, nikoli přeznačení fyzických proudů.')
            controlled=hr.heat_recovery_control!='NO_CTRL'
            if controlled!=(c.controlled_temperature_interpretation is not None):
                raise ValueError('Řízená34/36b potřebuje vlastní plnou kapacitu a převod post-stavu36b na skutečný39 regulátor; NO_CTRL tento zdrojový výklad nepřebírá.')
            if controlled and isinstance(hr,rotary.Source)and hr.speed_solution!='D1_defining_relation_real_root_source_review_required':
                raise ValueError('Řízená větev 34 vyžaduje numerické řešení D.1 pro výpočet skutečných otáček.')
            if (self.extract_adiabatic_cooling is not None)!=(c.adiabatic50_interpretation is not None):
                raise ValueError('Skutečná50 potřebuje vlastní rozlišení předepsaného limitu a dosažené51/52; bez odpařovače se tento výklad nevymýšlí.')
            kind='OTHER'if isinstance(hr,other_recovery.Source)else hr.recovery_type if isinstance(hr,(rotary.Source,liquid_loop.Source))else 'PLATE'
            eta_layout='DOWN_HR'if hr.fan_layout.endswith('_ETA_fan_downstream_of_recovery')else 'UP_HR'
            if c.recovery_type!=kind or c.SUP_FAN_LOC!=('UP_HR'if upper else 'DOWN_HR')or c.ETA_FAN_LOC!=eta_layout:
                raise ValueError('25/26 potřebují stejné jádro a skutečné obě polohy ventilátorů jako vlastní25/26/B.5 koeficienty.')
            control=self.network.operating_flow_control;case=self.normative_generation_loss
            for k,(qs,qe)in enumerate(zip(self.network.actual_supply_duct_inlet_m3_h,self.network.actual_extract_duct_outlet_m3_h)):
                flow=recovery_correction.flows(c,k=k,supply_distribution_m3_h=qs,extract_distribution_m3_h=qe,
                    supply_AHU_casing_correction=at(case.supply_casing_correction,k)if case is not None else 1.,
                    extract_AHU_casing_correction=at(case.extract_casing_correction,k)if case is not None else 1.)
                if c.recirculation is None or flow['minimum_outdoor_factor35c']:
                    recovery.operating_corrections(hr,supply_m3_h=flow['supply_fan25_m3_h'],extract_m3_h=flow['extract_fan26_m3_h'],
                        minimum_outdoor_factor35=flow['minimum_outdoor_factor35c'])
                elif flow['supply_fan25_m3_h']>flow['extract_fan26_m3_h']+1e-10:
                    raise ValueError('Úplná recirkulace nemá dostatečný doložený odvod pro celý vracený přívod.')
                f=control.operation_fraction[k]if control is not None and control.mode!='NO_CTRL'else 1.
                if flow['supply_fan25_m3_h']>self.supply_fan.nominal_flow_m3_h or flow['extract_fan26_m3_h']>self.extract_fan.nominal_flow_m3_h or(f and(flow['supply_fan25_m3_h']/f>self.supply_fan.nominal_flow_m3_h or flow['extract_fan26_m3_h']/f>self.extract_fan.nominal_flow_m3_h)):
                    raise ValueError('25/26 překročily skutečný jmenovitý nebo provozní průtok stejného ventilátoru.')
        if has_recovery and upper!=self.heat_recovery.fan_layout.startswith('SUP_fan_upstream_of_recovery_'):
            raise ValueError('Vlastní poloha přívodního ventilátoru odporuje skutečnému schématu téže rekuperace.')
        ground_bypass=upper and self.ground_air_preheater is not None and self.ground_air_preheater.ground_preheat_control=='BYPASS'
        if self.supply_fan_position is not None and ground_bypass!=(self.supply_fan_position.ground_bypass_boundary is not None):
            raise ValueError('Horní ventilátor a zemní bypass potřebují právě svůj společný zdroj; v nepoužité větvi se nepřidává.')
        if self.extract_adiabatic_cooling is not None:
            ac=self.extract_adiabatic_cooling;hr=self.heat_recovery;control=self.network.operating_flow_control
            if hr is None or hr.heat_recovery_control!='NO_CTRL'or hr.frost_protection.method!='source_documented_frost_free_domain'or not (recovery.normative_exhaust_boundary(hr) or self.recirculation is not None and self.recirculation.branch_components_basis is not None):
                raise ValueError('Odvodní51/52 potřebují plný vlastní NO_CTRL výměník bez námrazy a výslovnou M5 hranici.')
            if hr.extract_upstream_fan_air_heat_fraction and ac.temperature_symbols_interpretation=='printed51_distribution_state_no_upstream_extract_fan_heat':
                raise ValueError('51 vychází z distribuce; vlastní ohřátý vstup po horním ventilátoru musí mít výslovný oddělený zdrojový výklad.')
            for k,(q,qe)in enumerate(zip(self.network.actual_supply_duct_inlet_m3_h,self.network.actual_extract_duct_outlet_m3_h)):
                f=extract_adiabatic.at(ac.operation_fraction,k)
                air=control.operation_fraction[k]if control is not None and control.mode!='NO_CTRL'else 1.
                if q and qe and f and f!=air:
                    raise ValueError('Odvodní odpar potřebuje stejnou skutečnou dobu průchodu vzduchu, nikoli druhý násobitel.')
                if extract_adiabatic.at(ac.existing_auxiliary_allocation_kwh,k)>self.auxiliary_ventilation_electricity_kwh[k]:
                    raise ValueError('Pomocná elektřina odvodního odparu musí být doloženou částí téhož existujícího87 účtu.')
        if self.heat_recovery is not None:
            frost=self.heat_recovery.frost_protection
            if frost.preheater is not None:
                ground_inlet=recovery.frost_preheat.uses_ground_inlet(frost.preheater)
                if ground_inlet!=(self.ground_air_preheater is not None):
                    raise ValueError('Zemní a protimrazový předehřev potřebují stejný vlastní zdroj a výslovnou společnou hranici; původní90 zemní teplo nepřebírá.')
                owned=frost.preheater.inlet_boundary!='same_outdoor_air_without_ground_preheater_all_outdoor_fODA1'
                if owned and not corrected and not ground_inlet:
                    raise ValueError('Vlastní35/38 předehřívače potřebují stejný zdroj normových korekcí hlavní jednotky.')
                if corrected and not owned and any(recovery_correction.factors(self.recovery_flow_correction,k)['minimum_outdoor_factor35c']!=1. for k in range(8760)):
                    raise ValueError('Nejednotkový35/38 nelze předat původnímu předehřívači fODA1; použijte vlastní47/90 zdrojovou hranici.')
                flow_control=self.network.operating_flow_control
                for k,(q,qe)in enumerate(zip(self.network.actual_supply_duct_inlet_m3_h,self.network.actual_extract_duct_outlet_m3_h)):
                    fraction=at(frost.preheater.operation_fraction,k)
                    air_fraction=flow_control.operation_fraction[k]if flow_control is not None and flow_control.mode!='NO_CTRL'else 1.
                    if q and qe and fraction and fraction!=air_fraction:
                        raise ValueError('Předehřívač potřebuje stejnou skutečnou dobu průchodu vzduchu, nikoli druhý provozní podíl.')
            is_rotor=isinstance(self.heat_recovery,rotary.Source)
            if not corrected and isinstance(self.heat_recovery,other_recovery.Source)!=(self.unit_air_boundary in (RECIRCULATION_OTHER_BOUNDARY,'all_outdoor_tight_OTHER_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater')):
                raise ValueError('Výrobek OTHER musí odpovídat vlastní hranici jednotky; není deskovou ani rotační výchozí kopií.')
            if not corrected and is_rotor!=(self.unit_air_boundary in (RECIRCULATION_ROTARY_BOUNDARY,
                    'all_outdoor_tight_rotary_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater')):
                raise ValueError('Fyzický typ rotačního/deskového výrobku neodpovídá vlastní hranici jednotky.')
            if not corrected and isinstance(self.heat_recovery,liquid_loop.Source)!=(self.unit_air_boundary in (RECIRCULATION_LIQUID_BOUNDARY,
                    'all_outdoor_tight_liquid_loop_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater')):
                raise ValueError('Fyzický typ kapalinového okruhu neodpovídá vlastní hranici jednotky.')
            if is_rotor:
                source=self.heat_recovery;control=self.network.operating_flow_control
                for k,(q,qe)in enumerate(zip(self.network.actual_supply_duct_inlet_m3_h,self.network.actual_extract_duct_outlet_m3_h)):
                    fraction=at(source.rotor_operation_fraction,k)
                    air_fraction=(control.operation_fraction[k]if control is not None and control.mode!='NO_CTRL'else 1.)
                    if q and qe and fraction and fraction!=air_fraction:
                        raise ValueError('Průměrná vzduchová metoda rotoru potřebuje stejnou skutečnou dobu chodu vzduchu; motor88a má vlastní čas bez druhého násobení výměny.')
        if self.heat_recovery_fan_pressure_allocation is not None:
            allocation=self.heat_recovery_fan_pressure_allocation
            if not has_recovery:raise ValueError('89 nesmí vytvořit ZZT, které není součástí skutečného zdroje.')
            for fan,pressure in [(self.supply_fan,allocation.supply_design_pressure_pa),(self.extract_fan,allocation.extract_design_pressure_pa)]:
                product=fan.product_performance
                if product is not None and product.design_pressure_pa is not None and product.design_pressure_pa!=pressure:
                    raise ValueError('89 a vlastní výrobková funkce stejného ventilátoru mají odlišný návrhový tlak.')
        if not has_recovery and self.recirculation is None and (self.ground_air_preheater is not None)!=(self.unit_air_boundary=='all_outdoor_no_AHU_internal_leakage_recirculation_or_recovery_with_source_owned_ground_preheater'):
            raise ValueError('Zemní předehřev musí mít vlastní skutečný zdroj a stejný deklarovaný vzduchový okraj jednotky.')
        if self.normative_generation_loss is not None and has_recovery!=(self.normative_generation_loss.method==generation_loss.RECOVERY_METHOD):
            raise ValueError('Normové85/86 potřebují vlastní volbu sHR nebo bezHR odpovídající skutečné jednotce.')
        products=[f.product_performance for f in [self.supply_fan,self.extract_fan]]
        if self.fan_operating_control is None:
            if any(p is not None for p in products):raise ValueError('Výrobkové funkce potřebují vlastní úplný FAN_CTRL/SYS_TYPE.')
        else:
            if any(p is None for p in products):raise ValueError('Společné FAN_CTRL potřebuje vlastní výrobkové funkce obou skutečných ventilátorů.')
            for f in (self.supply_fan,self.extract_fan):
                fan_products.validate_product(f.product_performance,self.fan_operating_control)
                if f.product_performance.nominal_AHU_flow_m3_h>f.nominal_flow_m3_h:
                    raise ValueError('Výrobkový jmenovitý bod je mimo vlastní doložený průtokový rozsah ventilátoru.')
            if self.documentary_rating is not None and products[0].nominal_AHU_flow_m3_h!=self.documentary_rating.nominal_supply_flow_m3_h:
                raise ValueError('Jmenovitý bod výrobkové funkce odporuje štítku téže jednotky.')
            operating=self.network.operating_flow_control
            if operating is not None and (products[0].nominal_AHU_flow_m3_h!=operating.nominal_supply_flow_m3_h or products[1].nominal_AHU_flow_m3_h!=operating.nominal_extract_flow_m3_h):
                raise ValueError('Jmenovité body výrobku a provozní regulace téže jednotky nesouhlasí.')
            ventilation_zones={t.ventilation_zone_id for t in self.network.terminals}
            if (self.fan_operating_control.system_type=='SINGLE_ZONE')!=(len(ventilation_zones)==1):
                raise ValueError('SYS_TYPE musí odpovídat skutečnému počtu větracích zón jednotky.')
            design=self.fan_operating_control.terminal_design_maximum_supply_by_ventilation_zone_m3_h
            if design is not None and set(design)!={t.ventilation_zone_id for t in self.network.terminals}:
                raise ValueError('Návrhová maxima11a musí přesně pokrýt skutečné větrací zóny, nikoli názvy místností nebo úniků.')
        if self.documentary_rating is not None and self.documentary_rating.physical_device_id!=self.physical_device_id:
            raise ValueError('Štítkový údaj patří jiné fyzické jednotce.')
        if self.documentary_rating is not None and self.network.operating_flow_control is not None and self.documentary_rating.nominal_supply_flow_m3_h!=self.network.operating_flow_control.nominal_supply_flow_m3_h:
            raise ValueError('Jmenovitý průtok řízení stejné jednotky odporuje jejímu doloženému štítkovému údaji.')
        if self.source.zone_id!=self.equipment_owner_room_id:raise ValueError('Zdroj energie jednotky potřebuje svého jediného skutečného účetního vlastníka.')
        if max(self.network.actual_supply_duct_inlet_m3_h)>self.supply_fan.nominal_flow_m3_h or max(self.network.actual_extract_duct_outlet_m3_h)>self.extract_fan.nominal_flow_m3_h:
            raise ValueError('Skutečný přívod/odvod překročil vlastní doložený jmenovitý průtok ventilátoru.')
        if self.external_casing_leakage is not None and self.normative_generation_loss is not None:
            raise ValueError('Skutečná skříň a normové85/86 nesmějí současně započítat stejné teplo/průtok.')
        casing_source=self.casing_flow_source()
        if casing_source is not None:
            for flows,factor,rated in [(self.network.actual_supply_duct_inlet_m3_h,casing_source.supply_casing_correction,self.supply_fan.nominal_flow_m3_h),
                    (self.network.actual_extract_duct_outlet_m3_h,casing_source.extract_casing_correction,self.extract_fan.nominal_flow_m3_h)]:
                if any(q*casing.at(factor,k)>rated for k,q in enumerate(flows)):raise ValueError('Skutečný průtok ventilátoru včetně netěsnosti skříně překročil vlastní výrobkový jmenovitý průtok.')
        control=self.network.operating_flow_control
        if control is not None and control.mode!='NO_CTRL':
            for side,flows,rated in [('supply',self.network.actual_supply_duct_inlet_m3_h,self.supply_fan.nominal_flow_m3_h),
                    ('extract',self.network.actual_extract_duct_outlet_m3_h,self.extract_fan.nominal_flow_m3_h)]:
                factor=(getattr(casing_source,side+'_casing_correction')if casing_source is not None else 1.)
                if any(q*casing.at(factor,k)/control.operation_fraction[k]>rated for k,q in enumerate(flows)if control.operation_fraction[k]>0):
                    raise ValueError('Skutečný průtok ventilátoru za chodu překročil vlastní jmenovitý údaj; hodinový provozní podíl nesmí zakrýt překročení.')
        if self.source.cooling_emission_efficiency!=1.:
            raise ValueError('Přenos na skutečném výměníku nesmí dostat druhou pokojovou emisní ztrátu.')
        if self.humidity_control=='source_selected_critical_room':
            if self.critical_room_id not in self.air_room_ids():raise ValueError('Kritická místnost musí být skutečným příjemcem jednotky.')
        elif self.critical_room_id is not None:raise ValueError('Zvolený regulátor nemá skrytý kritický pokoj.')
        if (self.heating_coil is not None)!=(self.heating_coil_position is not None)or(self.heating_coil_position is not None)!=(self.heating_coil_position_basis is not None):
            raise ValueError('Poloha skutečného ohřívače potřebuje vlastní zdroj.')
        if isinstance(self.humidifier,moisture.SteamHumidifier)!=(self.steam_generation is not None):raise ValueError('Parní zvlhčovač potřebuje právě svůj jeden zdroj.')
        carrier_source=isinstance(self.steam_generation,steam_carrier.Source)
        if carrier_source:
            sg=self.steam_generation
            if self.humidifier.energy_carrier!=sg.energy_carrier:raise ValueError('Zvlhčovač a vlastní generátor páry musí mít stejný skutečný energonositel.')
            control=self.network.operating_flow_control
            for k,q in enumerate(self.network.actual_supply_duct_inlet_m3_h):
                f=at(sg.operation_fraction,k);air=control.operation_fraction[k]if control is not None and control.mode!='NO_CTRL'else 1.
                if q and f and f!=air:raise ValueError('Parní zdroj potřebuje stejnou skutečnou dobu průchodu vzduchu, nikoli druhý provozní podíl.')
            if self.documentary_rating is not None and self.documentary_rating.nominal_humidifier_input_kw is not None and self.documentary_rating.nominal_humidifier_input_kw!=sg.maximum_generator_input_kw:
                raise ValueError('Jmenovitý vstup generátoru páry je v rozporu s vlastním štítkovým vstupem zvlhčovače.')
        if isinstance(self.humidifier,moisture.SteamHumidifier)and self.humidifier.energy_carrier!='electricity'and not carrier_source:raise ValueError('Vybraná parní výrobní metoda potřebuje vlastní podporovaný energonositel.')
        no_reheat=self.humidity_without_temperature_control()or(self.internal_humidity_temperature_control()and self.heating_coil is None)
        if (isinstance(self.humidifier,moisture.AdiabaticHumidifier)and not no_reheat)!=(self.adiabatic_reheat_service is not None)or(self.adiabatic_reheat_service is not None)!=(self.adiabatic_reheat_allocation_basis is not None):
            raise ValueError('Adiabatické dohřívání potřebuje doložené přiřazení účelu.')
        if (self.dehumidification_reheat_service is None)!=(self.dehumidification_reheat_allocation_basis is None):raise ValueError('Dohřívání při odvlhčení potřebuje vlastní přiřazení účelu.')
        return self


class BalancedNaturalVentilation(Model):
    source_basis: Basis
    flow_m3_h: Vector


class Room(Model):
    zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    air_volume_m3:Annotated[Number,Field(gt=0,le=1e7)]
    site_altitude_m:Annotated[Number,Field(ge=-500,le=9000)]
    initial_humidity_ratio_kg_kg:Annotated[Number,Field(ge=0,le=.5)]
    initialization_basis:Basis
    minimum_zone_rh_percent:PercentVector
    maximum_zone_rh_percent:PercentVector
    internal_water_kg_h:Vector
    internal_water_basis:Basis
    balanced_outdoor_background_m3_h:Vector
    background_flow_basis:Basis
    background_water_volume_boundary:Literal['ISO52016_Table20_equivalent_volume_at_288_reference_density']
    additional_balanced_natural_ventilation: BalancedNaturalVentilation | None = Field(
        default=None,exclude_if=lambda v:v is None)
    additional_room_convective_gain_w:Annotated[list[Annotated[Number,Field(ge=-1e7,le=1e7)]],Field(min_length=YEAR,max_length=YEAR)]
    room_heat_basis:Basis

    @model_validator(mode='after')
    def humidity_bounds(self):
        if any(a>b for a,b in zip(self.minimum_zone_rh_percent,self.maximum_zone_rh_percent)):raise ValueError('Požadované minimum pokojové vlhkosti překročilo maximum.')
        return self


class AnnualDetailedAHU(Model):
    reference_stream_partitions:list[ReferenceStreamPartition]=Field(default_factory=list,exclude_if=lambda v:not v)
    method:Literal['source-bound-detailed-leaky-AHU-annual-v1']
    system_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    role:Role
    physical_input_sha256:Digest
    services_sha256:Digest
    period_id:str=Field(min_length=1,max_length=100)
    calendar:Literal['hourly_nonleap_local_standard_time_no_DST']
    clock_basis:Basis
    warmup:Literal['repeat_final_744_hours_of_same_year']
    outdoor_relative_humidity_percent:PercentVector
    humidity_climate_basis:Basis
    pressure_boundary:Literal['independent_explicit_native_room_envelopes_no_interzone_pressure_links']
    pressure_boundary_basis:Basis
    zones:list[Room]=Field(min_length=1,max_length=20)
    devices:list[Device]=Field(min_length=1,max_length=100)
    humidity_dispatch_order:list[str]=Field(max_length=100)
    humidity_dispatch_method:Literal['source_declared_sequential_remaining_actual_room_need_after_all_unit_temperature_baselines']
    humidity_dispatch_basis:Basis
    hygienic_flow_boundary:Literal['same_M5_reference_volume_as_source_terminal_requests']
    hygienic_flow_basis:Basis

    @model_validator(mode='before')
    @classmethod
    def real_numbers(cls,value):
        def visit(v):
            if isinstance(v,bool):raise ValueError('Číselné operandy podrobné VZT nesmějí být booleovské příznaky.')
            if isinstance(v,dict):
                for key,x in v.items():
                    # A semantic on/off schedule is not a numeric operand.
                    # Only this new method/field owns StrictBool validation;
                    # bool-as-number remains rejected everywhere else.
                    if key=='pump_enabled'and v.get('method')==liquid_loop.METHOD:continue
                    visit(x)
            elif isinstance(v,(list,tuple)):
                for x in v:visit(x)
        if isinstance(value,dict):visit(value)
        return value

    @model_validator(mode='after')
    def real_physical_inventory(self):
        if self.role=='actual'and self.reference_stream_partitions:
            raise ValueError('Virtuální referenční rozdělení nesmí vytvořit skutečnou instalaci.')
        if any(d.recirculation is not None for d in self.devices) and self.role != 'actual':
            raise ValueError('Skutečná vratná odbočka potřebuje vlastní referenční volbu; nelze ji přeznačit na referenční instalaci.')
        ids={z.zone_id for z in self.zones};devices={d.physical_device_id for d in self.devices}
        if len(ids)!=len(self.zones)or len(devices)!=len(self.devices)or len({d.network.physical_network_id for d in self.devices})!=len(self.devices):
            raise ValueError('Skutečné místnosti, jednotky a jejich rozvody musí mít jediné fyzické identity.')
        if len({z.site_altitude_m for z in self.zones})!=1:raise ValueError('Jedna společná objemová vzduchová síť potřebuje jednu zdrojovou referenční hustotu.')
        if self.role!='actual' and any(z.additional_balanced_natural_ventilation for z in self.zones):
            raise ValueError('Doplňkový přirozený průtok hodnocené budovy vyžaduje vlastní referenční volbu.')
        controlled={d.physical_device_id for d in self.devices if d.humidity_control!='no_room_humidity_control'}
        if len(set(self.humidity_dispatch_order))!=len(self.humidity_dispatch_order)or set(self.humidity_dispatch_order)!=controlled:
            raise ValueError('Pořadí vlhkostní regulace musí právě jednou pokrýt skutečně regulované jednotky; žádná priorita se nevymýšlí.')
        terminals=[];leaks=[];bypass=[];steam_generators=[];extract_evaporators=[]
        for d in self.devices:
            if d.steam_generation is not None and d.steam_generation.room_loss is not None and self.role!='actual':
                raise ValueError('Skutečnou ztrátu výrobku páry nelze zkopírovat do referenční budovy.')
            if self.role!='actual'and d.recovery_flow_correction is not None and d.recovery_flow_correction.recirculation is None:
                raise ValueError('Skutečné M5 korekce jádra potřebují vlastní českou referenční volbu; nepřenášejí se přeznačením.')
            if d.recovery_flow_correction is not None and d.recovery_flow_correction.recirculation is not None:
                control=d.recovery_flow_correction.recirculation
                if control.role!=self.role or(self.role!='actual'and d.reference_recovery_design is None):
                    raise ValueError('Předpisová recirkulace potřebuje vlastní roli a samostatný návrh referenčního ZZT.')
            if self.role!='actual'and d.supply_fan_position is not None:
                raise ValueError('Skutečné umístění přívodního ventilátoru potřebuje vlastní českou referenční volbu; nepřenáší se přeznačením.')
            if d.extract_adiabatic_cooling is not None:
                if self.role!='actual':raise ValueError('Skutečný odvodní odpar potřebuje vlastní českou referenční volbu, nelze jej kopírovat.')
                extract_evaporators.append(d.extract_adiabatic_cooling.physical_evaporator_id)
            if d.cooling_coil is not None:
                b=d.cooling_coil.m5_intermediate_boundary
                if (b is not None and b.role!=self.role)or(self.role!='actual'and d.cooling_coil.controller==m5_coil.NOCTRL):
                    raise ValueError('Nová mezivrstva chladiče potřebuje vlastní roli a českou referenční volbu; skutečný M4 regulátor nelze kopírovat.')
            if self.role!='actual'and (d.humidity_without_temperature_control()or d.internal_humidity_temperature_control()):
                raise ValueError('Samostatný skutečný NO_CTRL zvlhčovač nelze přenést jako předepsanou referenci.')
            if d.equipment_owner_room_id not in ids or d.room_ids()-ids:raise ValueError('Jednotka nebo únik odkazuje na neexistující skutečnou místnost.')
            if isinstance(d.steam_generation,steam_carrier.Source):
                if self.role!='actual':raise ValueError('Skutečný samostatný parní zdroj nelze zkopírovat jako předepsanou referenci.')
                steam_generators.append(d.steam_generation.physical_generator_id)
            elif d.steam_generation is not None and d.steam_generation.performance.role!=('actual'if self.role=='actual'else self.role+'_reference'):
                raise ValueError('Zdroj páry patří jiné skutečné/referenční roli.')
            if self.role!='actual'and d.ground_air_preheater is not None:
                raise ValueError('Skutečný zemní předehřev potřebuje vlastní českou referenční volbu, nelze jej kopírovat do reference.')
            reference=d.reference_recovery_design
            if reference is not None and reference.role!=self.role:
                raise ValueError('Podrobný návrh referenčního ZZT patří výhradně vlastní referenční roli.')
            if self.role!='actual' and reference is None and d.heat_recovery is not None:
                raise ValueError('Skutečný výrobek ZZT nelze přenést do české reference bez samostatné referenční metody.')
            if reference is not None and reference.annual_heating_efficiency and d.heat_recovery is None:
                raise ValueError('Kladná účinnost podrobného referenčního ZZT vyžaduje výměník ve vlastním hodinovém návrhu.')
            if self.role!='actual'and d.fan_operating_control is not None:
                raise ValueError('Skutečné výrobkové křivky se nesmějí potichu vydávat za předepsanou českou referenci ventilátorů.')
            if self.role!='actual'and d.source.cooling_method not in {'CZ-reference-constant-EER','absent_no_cooling_or_dehumidification'}:
                raise ValueError('Skutečný kompresor se nesmí bez vlastní reference kopírovat do referenční budovy.')
            terminals.extend(t.physical_terminal_id for t in d.network.terminals)
            leaks.extend(p.leakage_path_id for t in d.network.terminals for p in [*t.supply_leak_locations,*t.extract_leak_locations])
            bypass.extend(p.physical_path_id for p in [d.network.zero_request_supply_outdoor_bypass,d.network.zero_request_extract_outdoor_bypass]if p is not None)
            if d.external_casing_leakage is not None:bypass.extend(p.physical_path_id for p in [*d.external_casing_leakage.supply_paths,*d.external_casing_leakage.extract_paths])
        if len(set(steam_generators))!=len(steam_generators):raise ValueError('Jeden samostatný parní generátor nelze zdvojit do více jednotek bez skutečného společného rozdělení.')
        if len(set(extract_evaporators))!=len(extract_evaporators):raise ValueError('Jeden skutečný odvodní odpařovač nelze zdvojit do více jednotek.')
        if len(set(terminals))!=len(terminals)or len(set(leaks))!=len(leaks):raise ValueError('Tentýž fyzický terminál nebo únik byl přiřazen dvěma jednotkám.')
        if len(set(bypass))!=len(bypass)or set(bypass)&set(terminals+leaks):raise ValueError('Venkovní obtoky potřebují jediné skutečné identity oddělené od terminálů a netěsností.')
        return self

    @property
    def central_groups(self):return None


def selected(profile):
    return isinstance(profile,AnnualDetailedAHU)or isinstance(profile,dict)and profile.get('method')==METHOD


def port_room_ids(profile):
    return {z for d in profile.devices for z in d.room_ids()}|{z.zone_id for z in profile.zones if any(z.additional_room_convective_gain_w)}


def humidity_installed(profile,zone_id=None):
    return any((zone_id is None or zone_id in d.air_room_ids())and
        (d.humidifier is not None or d.cooling_coil is not None and d.humidity_control!='no_room_humidity_control')for d in profile.devices)


def parse(profile):
    return (AnnualDetailedAHU if selected(profile)else legacy.AnnualAHU).model_validate(profile)


def flow_request(device,*,role,k,altitude):
    network=device.network
    def distribution(value):
        return None if value is None else flow.ZeroRequestDistribution(method=value.method,source_basis=value.source_basis,
            shares_by_physical_terminal_id={key:at(v,k)for key,v in value.shares_by_physical_terminal_id.items()})
    def locations(parts):return [flow.Location(**{key:value for key,value in p.model_dump(mode='python').items()if key!='leakage_factor_part'},leakage_factor_part=at(p.leakage_factor_part,k))for p in parts]
    return flow.Request(method=flow.METHOD,source_basis=network.source_basis,physical_network_id=network.physical_network_id,
        role=role,hour_of_year=k+1,source_flow_boundary='M5_Table27_common_reference_volume_and_density',flow_basis=network.source_basis,
        site_altitude_m=altitude,actual_supply_duct_inlet_m3_h=network.actual_supply_duct_inlet_m3_h[k],
        actual_extract_duct_outlet_m3_h=network.actual_extract_duct_outlet_m3_h[k],actual_AHU_operating_flow_basis=network.actual_operating_flow_basis,
        zero_request_supply_outdoor_bypass=network.zero_request_supply_outdoor_bypass,zero_request_extract_outdoor_bypass=network.zero_request_extract_outdoor_bypass,
        zero_request_supply_branch_distribution=distribution(network.zero_request_supply_branch_distribution),
        zero_request_extract_branch_distribution=distribution(network.zero_request_extract_branch_distribution),
        physical_thermal_zone_ids=sorted(network.room_ids()),terminals=[flow.Terminal(
            physical_terminal_id=t.physical_terminal_id,ventilation_zone_id=t.ventilation_zone_id,served_thermal_zone_id=t.served_thermal_zone_id,
            source_basis=t.source_basis,requested_supply_flow_m3_h=t.requested_supply_flow_m3_h[k],requested_extract_M5_signed_m3_h=t.requested_extract_M5_signed_m3_h[k],
            supply_leakage_factor=at(t.supply_leakage_factor,k),extract_leakage_factor=at(t.extract_leakage_factor,k),
            supply_leak_locations=locations(t.supply_leak_locations),extract_leak_locations=locations(t.extract_leak_locations))for t in network.terminals])
