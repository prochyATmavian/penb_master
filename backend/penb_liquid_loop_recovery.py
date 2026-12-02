"""Own run-around recovery, printed 88b and fan allocation89.

Units and signed heat are explicit. Neither pump electricity nor the
already-owned pressure allocation is a second recovered-heat input.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,StrictBool,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_detailed_heat_recovery as plate
from . import penb_m5_prescribed_energy as prescribed

METHOD='EN16798-5-1-source-owned-liquid-loop-recovery-v1'
PRESSURE_METHOD='EN16798-5-1-source-owned-recovery-fan-allocation89-v1'
Positive=Annotated[Number,Field(gt=0,le=1e8)]
Nonnegative=Annotated[Number,Field(ge=0,le=1e8)]


class Source(plate.Source):
    method:Literal['EN16798-5-1-source-owned-liquid-loop-recovery-v1']
    recovery_type:Literal['PUMP_CIRC']
    heat_recovery_control:Literal['NO_CTRL','controlled_liquid_loop']
    loop_temperature_control_interpretation:Literal['source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required'] | None=None
    specific_pump_energy:Nonnegative
    specific_pump_energy_unit:Literal['kWh/m3','Wh/m3']
    specific_pump_energy_basis:Basis
    maximum_recovery_output_kw:Positive
    maximum_recovery_output_basis:Basis
    minimum_pump_part_load:Annotated[Number,Field(ge=0,le=1)]
    part_load_basis:Basis
    pump_enabled:StrictBool | Annotated[list[StrictBool],Field(min_length=8760,max_length=8760)]
    enabled_schedule_basis:Basis
    auxiliary_boundary:Literal['printed88b_signed_Q77_actual_supply_volume_no_second_operating_fraction']
    zero_flow_and_standby_boundary:Literal['printed88b_zero_at_zero_supply_volume_standby_is_separate_source_controls']
    stopped_and_motor_heat_boundary:Literal['source_declared_no_transfer_when_pump_disabled_motor_heat_outside_treated_air']
    stopped_and_motor_heat_basis:Basis
    indirect_preheat_pump_boundary:Literal['own47_90_air_preheater_formal77_for88b_free_transfer_for_recovery_capacity'] | None=Field(default=None,exclude_if=lambda v:v is None)
    indirect_preheat_pump_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    maximum_free_recovery_output_kw:Positive | None=Field(default=None,exclude_if=lambda v:v is None)
    maximum_free_recovery_output_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    air_boundary:Literal['two_air_streams_coupled_only_by_liquid_no_dry_air_cross_leak_or_external_condensate_drain',
        'normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed']

    @model_validator(mode='after')
    def own_loop(self):
        if (self.heat_recovery_control=='controlled_liquid_loop')!=(self.loop_temperature_control_interpretation is not None):
            raise ValueError('Regulace kapalinového okruhu potřebuje výslovný zdrojový výklad teplotních symbolů39.')
        if self.frost_protection.method=='INDIRECT_BYPASS':
            raise ValueError('Tato kapalinová větev nemá druhý současný vzduchový obtokový regulátor48c.')
        preheat=self.frost_protection.method=='INDIRECT_PREHEAT'
        if preheat!=(self.indirect_preheat_pump_boundary is not None)or preheat!=(self.indirect_preheat_pump_basis is not None):
            raise ValueError('Společný kapalinový okruh/předehřívač potřebuje vlastní oddělení formální77 pro88b a skutečně získaného tepla pro výkon výrobku.')
        if preheat and self.heat_recovery_control!='controlled_liquid_loop':
            raise ValueError('Kapalinová47b potřebuje skutečný řízený okruh a vlastní39 požadavek.')
        if preheat!=(self.maximum_free_recovery_output_kw is not None)or preheat!=(self.maximum_free_recovery_output_basis is not None):
            raise ValueError('S předehřívačem potřebuje samotný výměník vlastní doloženou výkonovou mez; jmenovatel88b pro formální77 se nepřejmenuje na volný tepelný výkon.')
        return self


class FanPressureAllocation(Model):
    method:Literal['EN16798-5-1-source-owned-recovery-fan-allocation89-v1']
    source_basis:Basis
    recovery_design_pressure_drop_SUP_plus_ETA_pa:Nonnegative
    supply_design_pressure_pa:Nonnegative
    extract_design_pressure_pa:Nonnegative
    pressure_basis:Basis
    electricity_boundary:Literal['already_owned_SUP_plus_ETA_fan72_electricity_excludes_aux87_no_second_purchased_energy']

    @model_validator(mode='after')
    def subset(self):
        total=self.supply_design_pressure_pa+self.extract_design_pressure_pa
        if total<=0 or self.recovery_design_pressure_drop_SUP_plus_ETA_pa>total:
            raise ValueError('89 potřebuje vlastní kladný součet tlaků; tlak ZZT je jeho částí, nikoli další celkovou elektřinou.')
        return self


def fan_allocation(source,*,existing_fan_electricity_kwh):
    if type(existing_fan_electricity_kwh)not in(int,float)or not math.isfinite(existing_fan_electricity_kwh)or existing_fan_electricity_kwh<0:
        raise ValueError('89 potřebuje již vypočtený konečný skutečný účet obou ventilátorů72.')
    fraction=source.recovery_design_pressure_drop_SUP_plus_ETA_pa/(source.supply_design_pressure_pa+source.extract_design_pressure_pa)
    allocated=existing_fan_electricity_kwh*fraction
    return dict(method=PRESSURE_METHOD,existing_fan_electricity_kwh=existing_fan_electricity_kwh,
        recovery_pressure_fraction=fraction,allocated_recovery_fan_electricity89_kwh=allocated,
        remaining_fan_electricity_kwh=existing_fan_electricity_kwh-allocated,
        additional_purchased_electricity_kwh=0.,already_in_same_fan_book=True)


def hour(source,**args):
    k=args['k'];enabled=source.pump_enabled[k]if isinstance(source.pump_enabled,list)else source.pump_enabled
    controlled=source.heat_recovery_control=='controlled_liquid_loop'
    equivalent=source.model_copy(update=dict(nominal_temperature_effectiveness=source.nominal_temperature_effectiveness if enabled else 0.,
        heat_recovery_control='controlled_bypass'if controlled else 'NO_CTRL',
        controlled39_temperature_symbols=source.loop_temperature_control_interpretation))
    if not enabled and source.frost_protection.method=='DIRECT':
        equivalent=equivalent.model_copy(update=dict(frost_protection=source.frost_protection.model_copy(update=dict(direct_effectiveness_at_minus15=0.,direct_effectiveness_at_minus7=0.))))
    r=plate.hour(equivalent,**args);heat=r['signed_recovered_total_heat77_kwh']
    factor=args.get('_actual_outdoor_factor38',args.get('_minimum_outdoor_factor35'))
    if factor is not None:
        quantity=prescribed.recovery77(rho=args['rho_kg_m3'],cp=args['cp_kwh_kgk'],supply_m3_h=args['supply_m3_h'],actual38=factor,
            before_temperature_c=args['before_temperature_c'],after_temperature_c=r['selected_upstream_temperature_c'],
            before_x=args['before_x'],after_x=r['selected_upstream_humidity_ratio_kg_kg'])
        heat=quantity['signed_recovered_total_heat77_kwh']
    ratio=heat/source.maximum_recovery_output_kw
    part=max(source.minimum_pump_part_load,ratio)
    specific=source.specific_pump_energy/(1000. if source.specific_pump_energy_unit=='Wh/m3'else 1.)
    auxiliary=args['supply_m3_h']*(factor if factor is not None else 1.)*specific*part**2.5 if enabled else 0.
    if not math.isfinite(auxiliary):raise ValueError('88b není numericky reprezentovatelná pro vlastní operandy.')
    transfer=math.fsum([heat,-r['frost_preheater']['actual_useful_heat_kwh']])if source.frost_protection.preheater is not None else heat
    free_limit=source.maximum_free_recovery_output_kw if source.frost_protection.preheater is not None else source.maximum_recovery_output_kw
    if abs(transfer)>free_limit+1e-10:
        r['requirements'].append('liquid_loop_actual_transfer_exceeds_own_maximum_recovery_output')
    if source.frost_protection.preheater is not None and abs(heat)>source.maximum_recovery_output_kw+1e-10:
        r['requirements'].append('liquid_loop_formal77_exceeds_own88b_maximum_recovery_output')
    r.update(method=METHOD,pump_enabled=enabled,source_specific_pump_energy=source.specific_pump_energy,
        source_specific_pump_energy_unit=source.specific_pump_energy_unit,specific_pump_energy_kwh_m3=specific,
        signed_recovery_part_load=ratio,actual_pump_part_load88b=part,
        literal88b_signed_cooling_uses_minimum_part_load=heat<0,
        pump_auxiliary_electricity88b_kwh=auxiliary,no_second_airflow_operation_fraction=True)
    if factor is not None:
        r.update(actual38_used_in_pump88b=factor,prescribed_recovery77_used_in_pump88b_kwh=heat,
            same_prescribed77_and_actual38_in_pump88b=True)
    if source.frost_protection.preheater is not None:
        r.update(indirect_preheat_pump_boundary=source.indirect_preheat_pump_boundary,
            actual_free_recovery_transfer_for_capacity_kwh=transfer,
            source_maximum_free_recovery_output_kw=free_limit,
            source_maximum_formal77_output_for88b_kw=source.maximum_recovery_output_kw,
            purchased_preheat_not_misclassified_as_free_recovery_capacity=True,
            formal77_including_preheat_used_for_literal88b=True)
    return r
