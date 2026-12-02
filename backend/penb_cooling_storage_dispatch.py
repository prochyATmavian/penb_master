"""Source-bounded storage control and explicit M4-8 generator boundary.

EN16798-15 Eq6 control factors are distinguished from the supplied system
dispatch strategy, manufacturer transfer limits and generator performance.
Printed PCM inconsistencies are not silently promoted to a normative method.
This component never runs an annual building model or fits initial energy.
"""
from __future__ import annotations

import hashlib
import math
import sys
from copy import deepcopy
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from . import penb_cooling_storage_state as state

METHOD = 'selected-prescribed-cold-storage-controller-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Circuit(Model):
    source_basis: Basis
    rho_kg_m3: state.Positive
    cp_kwh_kgk: state.Positive
    volume_flow_m3_h: state.Nonnegative
    electric_power_kw: state.Nonnegative
    heat_transfer_limit_kw: state.Nonnegative
    positive_temperature_difference_k: state.Positive


class GeneratorPoint(Model):
    id: state.Identifier
    available_kwh: state.Nonnegative
    eer: state.Positive


class Hour(Model):
    hour: int = Field(strict=True, ge=1, le=8760)
    source_basis: Basis
    cooling_need_kwh: state.Nonnegative
    required_supply_temperature_c: state.Temperature
    distribution_supply_temperature_c: state.Temperature | None = Field(
        default=None, exclude_if=lambda value: value is None)
    distribution_return_temperature_c: state.Temperature | None = Field(
        default=None, exclude_if=lambda value: value is None)
    ambient_temperature_c: state.Temperature
    outdoor_temperature_c: state.Temperature
    generator_supply_temperature_c: state.Temperature
    generator_available_kw: state.Nonnegative
    generator_eer: state.Positive | None = Field(default=None, exclude_if=lambda value:value is None)
    generators_by_priority: list[GeneratorPoint] | None = Field(default=None,min_length=2,max_length=20,
        exclude_if=lambda value:value is None)
    charge_allowed: bool = Field(strict=True)
    charge_target_cooling_kwh: state.Nonnegative
    time_control_allowed: bool = Field(strict=True)
    load_prediction_factor: state.Fraction

    @model_validator(mode='after')
    def generation_boundary(self):
        if (self.distribution_supply_temperature_c is not None
                and self.distribution_supply_temperature_c > self.required_supply_temperature_c):
            raise ValueError('Actual storage-to-distribution supply cannot exceed the required cooling supply temperature.')
        generators = self.generators_by_priority
        if (generators is None) == (self.generator_eer is None):
            raise ValueError('Cold storage requires either one EER or identified sources in generation priority order.')
        if generators is not None and (len({unit.id for unit in generators}) != len(generators)
                or self.generator_available_kw > math.fsum(unit.available_kwh for unit in generators)+1e-9):
            raise ValueError('Cold-storage common capacity exceeds the distinct available source budgets.')
        return self


class Request(Model):
    method: Literal['selected-prescribed-cold-storage-controller-v1']
    source_basis: Basis
    system_boundary_basis: Basis
    control_strategy_basis: Basis
    generation_model_basis: Basis
    zone_id: state.Identifier
    role: Literal['actual', 'classification', 'requirement']
    period_id: state.Identifier
    clock: Literal['sequential_one_hour_intervals_no_DST']
    product: state.Product
    initial_state: state.State
    control: Literal['CONT', 'TIME', 'TEMP', 'LOAD_PRED']
    dispatch_priority: Literal['storage_first', 'direct_source_first']
    temperature_limit_c: state.Temperature | None = None
    generation_circuit: Circuit
    distribution_circuit: Circuit
    generation_loop_heat_loss_w_k: state.Nonnegative
    distribution_loop_heat_loss_w_k: state.Nonnegative
    room_recovery_fraction: state.Fraction
    pump_room_heat_fraction: state.Fraction
    hourly: list[Hour] = Field(min_length=1, max_length=8760)
    terminal_condition: Literal['report_prescribed_initial_state', 'require_same_state_as_initial']

    @model_validator(mode='after')
    def physical_clock_and_boundary(self):
        hours=[h.hour for h in self.hourly]
        if hours!=list(range(hours[0],hours[0]+len(hours))):
            raise ValueError('Cold storage dispatch needs a unique continuous one-hour clock.')
        if self.control=='TEMP' and self.temperature_limit_c is None:
            raise ValueError('TEMP control needs a sourced outdoor temperature limit.')
        if self.product.location!='CLG_STO_LOC_CND' and (self.room_recovery_fraction or self.pump_room_heat_fraction):
            raise ValueError('Room heat transfer requires the declared conditioned storage location; no adjacent-zone recovery is inferred.')
        return self


def _configuration(r):
    return state._configuration(r)


def state_domain(request: Request | dict):
    r=Request.model_validate(request)
    energy,minimum,maximum,decode,method=_configuration(r)
    return dict(method=METHOD,zone_id=r.zone_id,role=r.role,period_id=r.period_id,
        state_energy_minimum_kwh=minimum,state_energy_maximum_kwh=maximum,
        initial_state_energy_kwh=energy,cooling_stock_minimum_kwh=0.,
        cooling_stock_maximum_kwh=maximum-minimum,initial_cooling_stock_kwh=maximum-energy,
        initial_state=decode(energy),state_method=method,
        stock_coordinates='Positive cold stock = maximum admissible state enthalpy minus actual state enthalpy.',
        cyclic_initial_state_solver_included=False,whole_storage_normative_method_accepted=False)


def with_initial_cooling_stock(request: Request | dict, stock_kwh: float):
    r=Request.model_validate(request)
    # Validate physical numeric shape without accepting bool/text coercion.
    class Stock(Model):
        value: state.Nonnegative
    stock=Stock(value=stock_kwh).value
    energy,minimum,maximum,decode,method=_configuration(r)
    if stock>maximum-minimum:
        raise ValueError('Initial cold stock exceeds the declared physical enthalpy domain.')
    initial=decode(maximum-stock)
    result=r.model_dump(mode='json')
    s=result['initial_state']
    if s['kind']=='cold_water_sensible':
        s['temperature_c']=min(max(initial['temperature_c'],s['minimum_temperature_c']),s['maximum_temperature_c'])
    elif s['kind'] in ['ice_phase_constant_gradient','pcm_isothermal_zero_transition']:
        s['initial_solid_mass_kg']=min(max(initial['solid_mass_kg'],0.),method['maximum_phase_mass_kg'])
    else:
        s['temperature_c']=min(max(initial['temperature_c'],s['minimum_temperature_c']),s['maximum_temperature_c'])
        s['liquid_fraction']=min(max(initial['liquid_fraction'],0.),1.)
    return Request.model_validate(result).model_dump(mode='json')


def _control(r,h):
    if r.control=='CONT':return 1.
    if r.control=='TIME':return float(h.time_control_allowed)
    if r.control=='TEMP':return float(h.outdoor_temperature_c>=r.temperature_limit_c)
    return h.load_prediction_factor


def _hydraulic_kw(circuit):
    return circuit.rho_kg_m3*circuit.cp_kwh_kgk*circuit.volume_flow_m3_h*circuit.positive_temperature_difference_k


def _temperature_energy(r,temperature,minimum,maximum,*,warming):
    """Source declared isothermal enthalpy boundary; no Kv predictor is inferred."""
    p,s=r.product,r.initial_state
    if isinstance(s,state.ColdWaterState):
        value=s.active_mass_kg*p.liquid_specific_heat_kwh_kgk*(temperature-s.minimum_temperature_c)
    elif isinstance(s,(state.IceState,state.PCMZeroState)):
        # A zero-degree latent plateau spans its whole stock domain. Charging
        # still needs a strictly colder source; warming must be deliverable at
        # or above the phase temperature.
        if temperature<0:return minimum
        if temperature>0:return maximum
        return maximum if warming else minimum
    else:
        tr=p.phase_change_temperature_c
        if temperature<tr:value=s.active_phase_mass_kg*p.solid_specific_heat_kwh_kgk*(temperature-tr)
        elif temperature>tr:value=s.active_phase_mass_kg*(p.latent_heat_kwh_kg+p.liquid_specific_heat_kwh_kgk*(temperature-tr))
        else:value=s.active_phase_mass_kg*p.latent_heat_kwh_kg if warming else 0.
        if s.equilibrated_transfer_fluid is not None:
            fluid=s.equilibrated_transfer_fluid
            value+=fluid.volume_l/1000*p.storage_liquid_density_kg_m3*fluid.specific_heat_kwh_kgk*(temperature-tr)
    return min(max(value,minimum),maximum)


def _pump(circuit,thermal_kwh):
    power=_hydraulic_kw(circuit)
    if thermal_kwh and power<=0:
        raise ValueError('Positive pump-served heat needs a sourced positive flow.')
    runtime=thermal_kwh/power if power else 0.
    budget=64*sys.float_info.epsilon*max(1.,runtime)
    if runtime>1+budget:raise ValueError('Requested circulation exceeds the one-hour interval.')
    return runtime,runtime*circuit.electric_power_kw


def calculate(request: Request | dict):
    r=Request.model_validate(request)
    energy,minimum,maximum,decode,state_method=_configuration(r)
    initial_energy=energy
    capacity=maximum-minimum
    for h in r.hourly:
        if h.charge_target_cooling_kwh>capacity:
            raise ValueError('A source control target exceeds the physical cold-stock domain.')
    gen_hydraulic=_hydraulic_kw(r.generation_circuit)
    dist_hydraulic=_hydraulic_kw(r.distribution_circuit)
    dist_limit=min(dist_hydraulic,r.distribution_circuit.heat_transfer_limit_kw)
    rows=[]
    for h in r.hourly:
        before=energy;before_state=decode(before)
        control=_control(r,h)
        supply_temperature = (h.required_supply_temperature_c if h.distribution_supply_temperature_c is None
                              else h.distribution_supply_temperature_c)
        losses=state.calculate_interval_losses(dict(source_basis=h.source_basis,product=r.product,
            interval_hours=1.,ambient_temperature_c=h.ambient_temperature_c,
            tank_temperature_c=before_state['temperature_c'],
            generation_supply_temperature_c=h.generator_supply_temperature_c,
            distribution_supply_temperature_c=supply_temperature,
            generation_loop_heat_loss_w_k=r.generation_loop_heat_loss_w_k,
            distribution_loop_heat_loss_w_k=r.distribution_loop_heat_loss_w_k))
        gains=losses['total_heat_gain_kwh']
        # Fixed boundary temperatures are evaluated once in the declared
        # hourly step. This is an explicit coupling convention, not a claim
        # that EN16798-15 prescribes a dynamic UA/time-constant predictor.
        after_environment=math.fsum([before,gains])
        service_ceiling=_temperature_energy(r,supply_temperature,minimum,maximum,warming=True)
        environment_state=decode(min(max(after_environment,minimum),maximum))
        if supply_temperature<environment_state['temperature_c']:
            stored_available=0.
        else:
            stored_available=max(0.,service_ceiling-after_environment)
        # Eq5 limits the authorized delivery to factor times requested demand,
        # not to factor times the whole currently stored energy.
        authorized_stock_delivery=min(stored_available,control*h.cooling_need_kwh)
        gen_limit=min(h.generator_available_kw,gen_hydraulic,r.generation_circuit.heat_transfer_limit_kw)
        direct_limit=gen_limit if h.generator_supply_temperature_c<=supply_temperature else 0.
        need=min(h.cooling_need_kwh,dist_limit)
        if r.dispatch_priority=='storage_first':
            stock_delivery=min(need,authorized_stock_delivery)
            direct=min(need-stock_delivery,direct_limit)
        else:
            direct=min(need,direct_limit)
            stock_delivery=min(need-direct,authorized_stock_delivery)
        delivered=stock_delivery+direct
        after_service=math.fsum([after_environment,stock_delivery])
        # CONT/TIME/TEMP authorize stock delivery as inEq5/6. A distinct,
        # explicit source-control permission/target governs extra charging;
        # no schedule or cheap-tariff optimization is invented here.
        target_energy=maximum-h.charge_target_cooling_kwh
        charge_floor=_temperature_energy(r,h.generator_supply_temperature_c,minimum,maximum,warming=False)
        charging_temperature=decode(min(max(after_service,minimum),maximum))['temperature_c']
        charge_temperature_attainable=h.generator_supply_temperature_c<charging_temperature
        if isinstance(r.initial_state,state.IceState) and h.charge_allowed:
            if h.generator_supply_temperature_c!=r.initial_state.gradient_fluid_boundary_temperature_c:
                raise ValueError('ICE charging must retain the same sourced gradient used for initial/final ice energy valuation.')
        charge_need=max(0.,after_service-target_energy)
        charge_state_limit=max(0.,after_service-charge_floor)
        charge=min(charge_need,charge_state_limit,max(0.,gen_limit-direct)) if h.charge_allowed and charge_temperature_attainable else 0.
        generator=direct+charge
        requested_after=math.fsum([before,gains,delivered,-generator])
        after=min(max(requested_after,minimum),maximum)
        budget=128*sys.float_info.epsilon*max(1.,abs(before),abs(after),abs(gains),abs(delivered),abs(generator))
        boundary_difference=requested_after-after
        # A one-ulp endpoint snap is numeric roundoff, not an unavailable heat
        # path; a material excess stays in the explicit unresolved heat port.
        domain_limited=(abs(boundary_difference)>budget)
        domain_unhandled=boundary_difference if domain_limited else 0.
        change=after-before
        residual=math.fsum([gains,delivered,-generator,-change,-domain_unhandled])
        if abs(residual)>budget:raise ValueError('Controller first-law residual exceeds its explicit floating-point budget.')
        generation_runtime,generation_pump=_pump(r.generation_circuit,generator)
        distribution_runtime,distribution_pump=_pump(r.distribution_circuit,delivered)
        pump=math.fsum([generation_pump,distribution_pump])
        source_rows = None
        if h.generators_by_priority is None:
            electricity = generator/h.generator_eer
        else:
            remaining_direct, remaining_charge = direct, charge
            source_rows = {}
            for unit in h.generators_by_priority:
                from_direct = min(remaining_direct,unit.available_kwh)
                to_storage = min(remaining_charge,unit.available_kwh-from_direct)
                source_rows[unit.id] = dict(direct_kwh=from_direct,charge_kwh=to_storage,
                    compressor_electricity_kwh=(from_direct+to_storage)/unit.eer)
                remaining_direct -= from_direct
                remaining_charge -= to_storage
            if remaining_direct+remaining_charge > 1e-8:
                raise ArithmeticError('Priority sources did not close the shared direct and charging demand.')
            electricity = math.fsum(row['compressor_electricity_kwh'] for row in source_rows.values())
        zone_heat=-r.room_recovery_fraction*gains+r.pump_room_heat_fraction*pump
        unmet=max(0.,h.cooling_need_kwh-delivered)
        rows.append(dict(hour=h.hour,cooling_need_kwh=h.cooling_need_kwh,
            delivered_cooling_kwh=delivered,unmet_cooling_kwh=unmet,
            required_generator_extraction_kwh=generator,generator_electricity_kwh=electricity,
            distribution_pump_electricity_kwh=distribution_pump,generation_pump_electricity_kwh=generation_pump,
            pump_electricity_kwh=pump,zone_heat_gain_kwh=zone_heat,
            stored_cooling_before_kwh=maximum-before,stored_cooling_after_kwh=maximum-after,
            net_storage_heat_kwh=change,first_law_residual_kwh=residual,
            first_law_roundoff_budget_kwh=budget,storage_domain_unhandled_heat_kwh=domain_unhandled,
            state_domain_boundary_roundoff_kwh=boundary_difference-domain_unhandled,
            state_before=before_state,state=decode(after),control_factor=control,
            storage_supplied_cooling_kwh=stock_delivery,direct_generator_supplied_cooling_kwh=direct,
            extra_charging_heat_removed_kwh=charge,
            environmental_heat_gain_kwh=gains,
            tank_environment_heat_gain_kwh=losses['heat_gain_to_tank_kwh'],
            generation_loop_environment_heat_gain_kwh=losses['heat_gain_to_generation_loop_kwh'],
            distribution_loop_environment_heat_gain_kwh=losses['heat_gain_to_distribution_loop_kwh'],
            distribution_supply_temperature_c=supply_temperature,
            distribution_supply_boundary=('documented_actual_supply' if h.distribution_supply_temperature_c is not None
                else 'required_supply_as_prescribed_boundary'),
            **(dict(distribution_return_temperature_c=h.distribution_return_temperature_c)
                if h.distribution_return_temperature_c is not None else {}),
            raw_source_Eq7_generation_loop_kwh=losses['source_signed_Eq7_generation_loop_kwh'],
            generation_pump_runtime_h=generation_runtime,distribution_pump_runtime_h=distribution_runtime,
            generator_available_thermal_kw=h.generator_available_kw,effective_generation_thermal_limit_kw=gen_limit,
            distribution_thermal_limit_kw=dist_limit,generator_eer=h.generator_eer,
            **(dict(generation_by_source=source_rows) if source_rows is not None else {}),
            limit_flags=dict(distribution_power=(h.cooling_need_kwh>dist_limit),
                stock_delivery_control=(control<1.),source_thermal_power=(h.generator_available_kw>gen_limit),
                generator_temperature_for_direct=(h.generator_supply_temperature_c>supply_temperature),
                generator_temperature_for_charge=not charge_temperature_attainable,
                state_domain=domain_limited,unserved_load=(unmet>0.))))
        energy=after
    cycle_budget=128*len(rows)*sys.float_info.epsilon*max(1.,abs(initial_energy),abs(energy))
    cyclic=abs(energy-initial_energy)<=cycle_budget
    if r.terminal_condition=='require_same_state_as_initial' and not cyclic:
        raise ValueError('Controller terminal stock is not periodic; initial stock was supplied, not fitted by this calculator.')
    total_keys=['cooling_need_kwh','delivered_cooling_kwh','unmet_cooling_kwh',
        'required_generator_extraction_kwh','generator_electricity_kwh',
        'distribution_pump_electricity_kwh','generation_pump_electricity_kwh','pump_electricity_kwh',
        'zone_heat_gain_kwh','environmental_heat_gain_kwh','net_storage_heat_kwh','storage_domain_unhandled_heat_kwh']
    totals={k:math.fsum(row[k] for row in rows) for k in total_keys}
    distribution_temperature_audit = {}
    if r.distribution_loop_heat_loss_w_k:
        explicit = [row for row in rows if row['distribution_supply_boundary']=='documented_actual_supply']
        prescribed = [row for row in rows if row['distribution_supply_boundary']=='required_supply_as_prescribed_boundary']
        distribution_temperature_audit = dict(
            equation=8, cold_side_port='storage_to_distribution_supply',
            documented_return_is_used_for_Eq8=False,
            hours_with_documented_actual_supply=len(explicit),
            hours_with_required_supply_boundary=len(prescribed),
            documented_supply_heat_gain_kwh=math.fsum(
                row['distribution_loop_environment_heat_gain_kwh'] for row in explicit),
            required_supply_boundary_heat_gain_kwh=math.fsum(
                row['distribution_loop_environment_heat_gain_kwh'] for row in prescribed))
    return dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,
        state_implementation_sha256=state.IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(r.model_dump_json().encode()).hexdigest(),
        physical_sha256=hashlib.sha256(r.model_dump_json().encode()).hexdigest(),
        zone_id=r.zone_id,role=r.role,period_id=r.period_id,clock=r.clock,hours=len(rows),
        source_review=state.state_contract()['source_review'],
        hourly=rows,totals=totals,initial_cooling_stock_kwh=maximum-initial_energy,
        terminal_cooling_stock_kwh=maximum-energy,initial_state=decode(initial_energy),terminal_state=decode(energy),
        cold_stock_bounds_kwh=[0.,capacity],state_method=state_method,
        cyclic_state_closed=cyclic,cyclic_roundoff_budget_kwh=cycle_budget,
        terminal_condition=r.terminal_condition,cyclic_initial_state_solver_included=False,
        maximum_first_law_residual_kwh=max(abs(x['first_law_residual_kwh']) for x in rows),
        energy_balance_within_roundoff_budget=True,
        storage_state_domain_satisfied=all(x['storage_domain_unhandled_heat_kwh']==0 for x in rows),
        absolute_storage_domain_unhandled_heat_kwh=math.fsum(abs(x['storage_domain_unhandled_heat_kwh']) for x in rows),
        source_disclosures=contract()['source_disclosures'],
        **(dict(distribution_temperature_audit=distribution_temperature_audit)
            if distribution_temperature_audit else {}),
        generator_model_computed_here=False,prescribed_M4_8_eer_interface_used=True,
        full_storage_normative_method_accepted=False,whole_storage_normative_method_accepted=False,
        native_vendor_parity=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,input_schema=Request.model_json_schema(),
        source_review=state.state_contract()['source_review'],
        initial_stock_solver_owner='Caller: evaluate and retain every bounded candidate; this calculator never fits an initial stock.',
        generator_boundary='Source-supplied available thermal power and hourlyEER are M4-8 operands; thermal extraction divided by thatEER is an explicit interface conversion, not acceptance of an independent generation method.',
        room_heat_sign='Physical heat gain into the assessed room is positive; heat entering a cold store is removed from that room, while the explicitly assigned pump dissipation enters it.',
        source_disclosures=[
            'CONT/TIME/TEMP control factors follow Eq6; LOAD_PRED factor is an explicit externalM10-12 operand.',
            'Storage/direct-source priority, charge permissions/targets and transfer limits are declared system-control/product operands; no universal priority is inferred from the norm.',
            'Hourly fixed boundary losses use the initial tank state temperature and supplied circuit temperatures; no dynamic Kv heat-transfer equation is inferred from a product-data symbol.',
            'Eq8 uses the storage-to-distribution supply, explicitly supplied or prescribed as the required supply. Optional return temperature is retained as a separate operand and never replaces Eq8 supply.',
            'Circuit pump powers are additional electricity only; enter0 when already included in generation/distribution, as the Table7 note requires.',
            'The M4-8 generator supplies available thermal power and EER; this component does not validate a new seasonal generation model.',
            'PCM state directions/general enthalpy remain explicit interpretations of contradictory printed source equations; calculation does not turn them into literal normative acceptance.',
            'Physical room gains use an explicit signed boundary mapping, preserving raw Eq7 separately; printed recovery signs are not silently treated as a complete normative interpretation.',
            'Any storage-domain unhandled heat prevents a closed thermal-path claim; the caller must revise the design or use a source-accepted continuation, never discard it.'
        ],
        whole_storage_normative_method_accepted=False,native_vendor_parity=False,
        whole_PENB_accepted=False,can_issue=False)
