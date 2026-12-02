"""Source-owned local heating and cold-storage ports in the annual pipeline.

Product equations and storage dispatch belong to their respective modules.
This composition owns current native load/role binding and the service boundary
before carrier, primary-energy and PV accounting.  A source design is never a
precomputed annual efficiency or an approval of another building's result.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from dataclasses import dataclass
import hashlib
import math
from numbers import Real
import sys
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_auxiliary import Auxiliary
from . import epb_building
from . import penb_cooling_generation as compressor
from . import penb_cooling_storage_state as storage
from .penb_local_generation15316 import LocalGeneratorProfile


METHOD = 'source-owned-local-generation-and-cold-storage-main-v1'
YEAR, WARMUP = 8760, 744
Role = Literal['actual', 'classification', 'requirement']
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Identifier = Annotated[str, Field(min_length=1, max_length=150)]
Clock = Literal['hourly_nonleap_local_standard_time_no_DST']


class SourceContext(Model):
    """A source design belongs to one original compiled physical role."""
    system_id: Identifier
    source_basis: Basis
    role: Role
    physical_input_sha256: Digest
    services_sha256: Digest
    period_id: Identifier
    calendar: Clock
    clock_basis: Basis


class ReferencePolicy(Model):
    """Independent prescribed Czech references, never an actual product copy."""
    method: Literal['CZ264-2024-local-heating-residential-cold-reference-v1']
    source_basis: Basis
    heating_generation_efficiency: Literal[0.92]
    heating_distribution_efficiency: Literal[0.90]
    heating_emission_efficiency: Literal[0.88]
    heating_carrier: Literal['gas']
    cooling_policy: Literal['residential_no_reference_cooling_or_cold_storage']
    actual_source_or_storage_inherited: Literal[False]
    reference_auxiliary: Auxiliary
    reference_auxiliary_topology_basis: Basis
    reference_auxiliary_topology: Literal['independently_source_declared_reference_not_actual_hydraulic_base']


class AnnualLocalGeneration(SourceContext):
    method: Literal['source-owned-annual-local-generation-main-v1']
    zone_id: Identifier
    profile: LocalGeneratorProfile
    operating_basis: Basis
    availability_basis: Basis
    available_operation_hours: list[Annotated[float, Field(strict=True, ge=0, le=1)]] = Field(min_length=YEAR, max_length=YEAR)
    exhaust_temperature_basis: Basis
    exhaust_temperature_c: list[Annotated[float, Field(strict=True, ge=-50, le=200)]] = Field(min_length=YEAR, max_length=YEAR)
    heat_delivery_boundary: Literal['native_room_need_or_existing_EN15316_2_emitter_input_no_water_circuit']
    heat_delivery_boundary_basis: Basis
    nominal_useful_output_kw: float = Field(strict=True, gt=0)
    nameplate_basis: Basis
    additional_heat_convective_fraction: Literal[0.4]
    additional_heat_mix_basis: Basis

    @model_validator(mode='after')
    def installed_actual_source(self):
        if self.role != 'actual' or self.profile.system_id != self.system_id:
            raise ValueError('An annual local device must be the explicitly installed actual source with the same system identity.')
        return self


class ColdOperatingHour(Model):
    hour_of_year: int = Field(strict=True, ge=1, le=YEAR)
    source_basis: Basis
    required_supply_temperature_c: float = Field(strict=True, ge=-60, le=100)
    distribution_supply_temperature_c: float | None = Field(
        default=None, strict=True, ge=-60, le=100, exclude_if=lambda value: value is None)
    distribution_return_temperature_c: float | None = Field(
        default=None, strict=True, ge=-60, le=100, exclude_if=lambda value: value is None)
    ambient_temperature_c: float | None = Field(strict=True, ge=-60, le=100)
    generator_supply_temperature_c: float = Field(strict=True, ge=-60, le=100)
    generator_available_hours: float = Field(strict=True, ge=0, le=1)
    charge_allowed: bool = Field(strict=True)
    charge_target_cooling_kwh: float = Field(strict=True, ge=0, le=1e12)
    time_control_allowed: bool = Field(strict=True)
    load_prediction_factor: float = Field(strict=True, ge=0, le=1)
    external_controls: compressor.ExternalControls


class StorageCircuit(Model):
    source_basis: Basis
    rho_kg_m3: float = Field(strict=True, gt=0)
    cp_kwh_kgk: float = Field(strict=True, gt=0)
    volume_flow_m3_h: float = Field(strict=True, ge=0)
    electric_power_kw: float = Field(strict=True, ge=0)
    heat_transfer_limit_kw: float = Field(strict=True, ge=0)
    positive_temperature_difference_k: float = Field(strict=True, gt=0)


class AnnualColdStorage(SourceContext):
    method: Literal['source-owned-annual-cold-storage-main-v1']
    zone_id: Identifier
    system_boundary_basis: Basis
    control_strategy_basis: Basis
    generation_model_basis: Basis
    product: storage.Product
    initial_state: storage.State
    compressor: compressor.Compressor
    control: Literal['CONT', 'TIME', 'TEMP', 'LOAD_PRED']
    dispatch_priority: Literal['storage_first', 'direct_source_first']
    temperature_limit_c: float | None = Field(default=None, strict=True, ge=-60, le=100)
    generation_circuit: StorageCircuit
    distribution_circuit: StorageCircuit
    generation_loop_heat_loss_w_k: float = Field(strict=True, ge=0)
    distribution_loop_heat_loss_w_k: float = Field(strict=True, ge=0)
    hourly: list[ColdOperatingHour] = Field(min_length=YEAR, max_length=YEAR)
    state_boundary: Literal['solve_periodic_stock']
    room_recovery_fraction: float = Field(strict=True, ge=0, le=1)
    pump_room_heat_fraction: float = Field(strict=True, ge=0, le=1)
    ambient_temperature_source: Literal['source_hourly_external_boundary', 'current_native_room_air_temperature']
    room_heat_convective_fraction: Literal[0.4]
    room_heat_mix_basis: Basis

    @model_validator(mode='after')
    def exact_source_clock(self):
        if [h.hour_of_year for h in self.hourly] != list(range(1, YEAR+1)):
            raise ValueError('Cold-storage main needs8760 distinct ordered source-control hours.')
        if self.role != 'actual':
            raise ValueError('The selected Czech residential reference does not inherit actual cold storage.')
        inside = self.product.location == 'CLG_STO_LOC_CND'
        if inside != (self.ambient_temperature_source == 'current_native_room_air_temperature'):
            raise ValueError('Conditioned store ambient must come from its current native room; external ambient needs its own source series.')
        if any((h.ambient_temperature_c is not None) == inside for h in self.hourly):
            raise ValueError('Use source external temperatures or the live native room boundary, never both.')
        return self


def plain(value):
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    if hasattr(value, 'tolist'):
        return value.tolist()
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value


def digest(value):
    import json
    return hashlib.sha256(json.dumps(plain(value), sort_keys=True,
        separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def physical_sha(case):
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def source_services(services):
    """Only the existing post-solve attribution labels are non-operands."""
    result = deepcopy(services)
    for row in result.get('zones', {}).values():
        row.pop('hourly_gain_sources_w', None)
        row.pop('gain_sources_stage', None)
    return result


def number(value, label):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(label + ' requires a finite current numeric operand.')
    return float(value)


def close(actual, expected, label):
    a, b = number(actual, label), number(expected, label)
    # An accumulation-roundoff bound, never a fitted/normative tolerance.
    if abs(a-b) > 32*YEAR*sys.float_info.epsilon*max(1., abs(a), abs(b)):
        raise ValueError(label + ' differs from the current physical port.')


def native_loads(case, thermal, services, *, allow_previous_surface=False):
    """Read complete current native useful loads, including explicit zero hours."""
    if not isinstance(case, epb_building.Building):
        raise ValueError('Local/cold main needs the current typed physical Building.')
    expected_engine=epb_building.VERSION;expected_implementation=epb_building.IMPLEMENTATION_SHA256
    if allow_previous_surface and case.partition_coupling=='annex_d_previous_surface':
        from . import penb_surface_lag
        from pathlib import Path
        expected_engine=penb_surface_lag.VERSION
        expected_implementation=hashlib.sha256(epb_building.IMPLEMENTATION_SHA256.encode()+Path(penb_surface_lag.__file__).read_bytes()).hexdigest()
    if (thermal.get('input_sha256') != physical_sha(case)
            or thermal.get('engine') != expected_engine
            or thermal.get('implementation_sha256') != expected_implementation
            or type(thermal.get('hours_calculated')) is not int
            or thermal['hours_calculated'] != YEAR
            or thermal.get('warmup_hours') != WARMUP):
        raise ValueError('Local/cold main needs the current native8760+744 thermal book.')
    ids = {z.id for z in case.zones}
    if not isinstance(services.get('zones'), dict) or set(services['zones']) != ids:
        raise ValueError('Local/cold service and physical zone inventories differ.')
    expected = [(datetime(2001, 1, 1)+timedelta(hours=i)) for i in range(YEAR)]
    for zone in case.zones:
        annual = zone.hours[WARMUP:]
        if zone.warmup_hours != WARMUP or len(zone.hours) != YEAR+WARMUP:
            raise ValueError('Each local/cold zone requires its complete9504 source clock.')
        if [(h.month, h.hour_ending) for h in annual] != [(d.month, d.hour+1) for d in expected]:
            raise ValueError('Local/cold source clock differs from the complete standard year.')
        if any(a.model_dump(mode='json') != b.model_dump(mode='json')
                for a, b in zip(zone.hours[:WARMUP], annual[-WARMUP:])):
            raise ValueError('Local/cold warmup does not repeat the same year final744 hours.')
    rows = thermal.get('hourly')
    if not isinstance(rows, list) or len(rows) != YEAR:
        raise ValueError('Local/cold main requires every native hourly room result.')
    needs = {z: dict(heating=[], cooling=[]) for z in ids}
    for row in rows:
        if not isinstance(row, dict) or set(row.get('zones', {})) != ids:
            raise ValueError('Native local/cold result changed its zone inventory.')
        for zid in ids:
            power = number(row['zones'][zid]['power_w'], 'native room power')
            needs[zid]['heating'].append(max(power, 0.)/1000.)
            needs[zid]['cooling'].append(max(-power, 0.)/1000.)
    reports = thermal.get('zones')
    if (not isinstance(reports, list) or len(reports) != len(ids)
            or {r.get('id') for r in reports} != ids):
        raise ValueError('Native local/cold annual room summaries are incomplete.')
    for use in ('heating', 'cooling'):
        for row in reports:
            close(row['annual_'+use+'_need_kwh'], math.fsum(needs[row['id']][use]),
                'native annual room '+use)
        close(thermal['annual_'+use+'_need_kwh'],
            math.fsum(v for z in needs.values() for v in z[use]), 'native annual '+use)
    return needs


def validate_origin(profile, *, case, services, role):
    """Validate the registered design against the original compiled role."""
    if profile.role != role or profile.physical_input_sha256 != physical_sha(case):
        raise ValueError('Local/cold source design belongs to another physical role.')
    if profile.services_sha256 != digest(services):
        raise ValueError('Local/cold source design belongs to different source services.')
    if profile.calendar != 'hourly_nonleap_local_standard_time_no_DST':
        raise ValueError('Unsupported local/cold source calendar.')


def bind_current(profile, *, origin, current, services, role):
    """Only the server's existing room-recovery transform may rebind a design."""
    validate_origin(profile, case=origin, services=services, role=role)
    a, b = (v.model_dump(mode='json') for v in (origin, current))
    for raw in (a, b):
        for zone in raw['zones']:
            for hour in zone['hours']:
                hour.pop('internal_gains_w', None)
                hour.pop('internal_convective_fraction', None)
    if a != b:
        raise ValueError('Local/cold rebinding changed a non-recovery physical operand.')
    raw = profile.model_dump(mode='json')
    raw['physical_input_sha256'] = physical_sha(current)
    rebound = type(profile).model_validate(raw)
    return rebound, dict(source_design_sha256=digest(profile),
        original_physical_input_sha256=physical_sha(origin),
        current_physical_input_sha256=physical_sha(current),
        services_sha256=digest(services), role=role,
        allowed_transform='server_derived_room_recovery_amount_and_mixture_only')


def compressor_operating_points(design, case):
    """Derive each available P/EER from the actual EN16798-13 product model."""
    zone = next((z for z in case.zones if z.id == design.zone_id), None)
    if zone is None:
        raise ValueError('The cold-storage generator names an absent current source zone.')
    points = []
    design_sha, native_sha = digest(design), physical_sha(case)
    for source, native in zip(design.hourly, zone.hours[WARMUP:]):
        controls = source.external_controls.model_copy(deep=True)
        control_energy = math.fsum(controls.control_powers_kw)*controls.controls_operation_fraction
        if not source.generator_available_hours:
            # No operating performance is extrapolated outside the source's
            # actual availability. EER is unused at exactly zero extraction.
            points.append(dict(available_extraction_kwh=0., eer=design.compressor.rated_eer,
                external_controls_kwh=control_energy, active_product_model_evaluated=False,
                availability_hours=0., maximum_model_power_kw=None))
            continue
        raw = dict(method=compressor.METHOD, method_selection_basis=design.generation_model_basis,
            system_id=design.system_id, role=design.role,
            physical_input_sha256=native_sha, services_sha256=design.services_sha256,
            period_id=design.period_id, calendar=design.calendar,
            hour_of_year=source.hour_of_year, interval_seconds=3600,
            network_request_sha256=digest(dict(design=design_sha, hour=source.hour_of_year)),
            compressor=design.compressor,
            operating=dict(source_basis=source.source_basis, dispatch_basis=design.control_strategy_basis,
                operation_basis=source.source_basis, ambient_dry_bulb_c=native.temperature_c,
                required_generator_outlet_c=source.generator_supply_temperature_c,
                assigned_before_operation_kwh=0.,
                assignment_boundary='generator_extraction_before_single_f_op_multiplier_not_delivered_room_energy',
                operation_fraction=1., free_cooling='absent',
                heat_reuse='absent', source_count=1),
            auxiliary=controls.model_copy(update={'control_powers_kw': [], 'controls_operation_fraction': 0.}))
        result = compressor.calculate(raw)
        if not result['requested_outlet_attained']:
            raise ValueError('Cold-storage charging temperature is outside the actual compressor outlet capability.')
        capacity = result['maximum_before_operation_kwh']
        circuit = design.generation_circuit
        hydraulic = circuit.rho_kg_m3*circuit.cp_kwh_kgk*circuit.volume_flow_m3_h*circuit.positive_temperature_difference_k
        bounded_power = min(capacity, hydraulic, circuit.heat_transfer_limit_kw)
        points.append(dict(available_extraction_kwh=bounded_power*source.generator_available_hours,
            eer=result['eer'], external_controls_kwh=control_energy,
            active_product_model_evaluated=True, availability_hours=source.generator_available_hours,
            maximum_model_power_kw=capacity, generation_hydraulic_power_kw=hydraulic,
            source_transfer_limit_kw=circuit.heat_transfer_limit_kw,
            bounded_instantaneous_generation_power_kw=bounded_power,
            partial_load_performance_method_selected=False,
            component_input_sha256=result['input_sha256']))
    return points


def storage_dispatch_request(design, *, zone, period_id, cooling_load, generation, ambient,
        room_recovery=0., pump_recovery=0.):
    rows = []
    for source, native, point, need, ambient_c in zip(design.hourly, zone.hours[WARMUP:], generation,
            cooling_load, ambient, strict=True):
        rows.append(dict(hour=source.hour_of_year, source_basis=source.source_basis,
            cooling_need_kwh=need, required_supply_temperature_c=source.required_supply_temperature_c,
            ambient_temperature_c=ambient_c,
            outdoor_temperature_c=native.temperature_c,
            generator_supply_temperature_c=source.generator_supply_temperature_c,
            charge_allowed=source.charge_allowed, charge_target_cooling_kwh=source.charge_target_cooling_kwh,
            time_control_allowed=source.time_control_allowed, load_prediction_factor=source.load_prediction_factor, **point,
            **(dict(distribution_supply_temperature_c=source.distribution_supply_temperature_c)
                if source.distribution_supply_temperature_c is not None else {}),
            **(dict(distribution_return_temperature_c=source.distribution_return_temperature_c)
                if source.distribution_return_temperature_c is not None else {})))
    raw = dict(method='selected-prescribed-cold-storage-controller-v1',
        source_basis=design.source_basis, system_boundary_basis=design.system_boundary_basis,
        control_strategy_basis=design.control_strategy_basis, generation_model_basis=design.generation_model_basis,
        zone_id=zone.id, role='actual', period_id=period_id,
        clock='sequential_one_hour_intervals_no_DST', product=design.product,
        initial_state=design.initial_state, control=design.control, dispatch_priority=design.dispatch_priority,
        temperature_limit_c=design.temperature_limit_c,
        generation_circuit=design.generation_circuit, distribution_circuit=design.distribution_circuit,
        generation_loop_heat_loss_w_k=design.generation_loop_heat_loss_w_k,
        distribution_loop_heat_loss_w_k=design.distribution_loop_heat_loss_w_k,
        hourly=rows, terminal_condition='report_prescribed_initial_state',
        room_recovery_fraction=room_recovery, pump_room_heat_fraction=pump_recovery)
    return plain(raw)


def validated_annual_storage_dispatch(raw):
    result, cyclic = solve_cyclic_storage(raw)
    if result.get('cyclic_state_closed') is not True:
        raise ValueError('The annual cold-storage boundary did not close its actual thermal/phase stock.')
    if result.get('storage_state_domain_satisfied') is not True or result.get('absolute_storage_domain_unhandled_heat_kwh') != 0.:
        raise ValueError('Cold-storage dispatch leaves unhandled heat outside the physical state domain; no clamp may enter the PENB ledger.')
    hours = result.get('hourly')
    if not isinstance(hours, list) or len(hours) != YEAR:
        raise ValueError('Cold-storage dispatch did not return its complete annual physical ports.')
    for row, inlet in zip(hours,raw['hourly'],strict=True):
        if row['hour'] != inlet['hour']:
            raise ValueError('Cold-storage dispatch returned a different hourly clock.')
        unmet = number(row['unmet_cooling_kwh'], 'cold-storage unmet cooling')
        delivered = number(row['delivered_cooling_kwh'], 'cold-storage delivered cooling')
        close(delivered+unmet, inlet['cooling_need_kwh'], 'cold-storage room load')
        if unmet > 1e-8:
            raise ValueError('The source-owned cold system has an unmet room load at hour '+str(row['hour'])+'.')
        close(math.fsum((row['storage_supplied_cooling_kwh'],row['direct_generator_supplied_cooling_kwh'])),
            delivered,'cold-storage supplied cooling')
        close(math.fsum((row['direct_generator_supplied_cooling_kwh'],row['extra_charging_heat_removed_kwh'])),
            row['required_generator_extraction_kwh'],'cold-storage generator extraction')
    return result, cyclic


def calculate_cold_storage(design, *, case, thermal, services, needs=None):
    """Build physical hourly controller operands from current M2 and product facts."""
    design = AnnualColdStorage.model_validate(plain(design))
    validate_origin(design, case=case, services=services, role='actual')
    needs = native_loads(case, thermal, services) if needs is None else needs
    if set(needs) != {design.zone_id}:
        raise ValueError('The current cold-storage main boundary serves exactly its one physical zone.')
    cooling_load = needs[design.zone_id]['cooling']
    if len(cooling_load) != YEAR:
        raise ValueError('The cold-storage room load must contain exactly 8760 hours.')
    points = compressor_operating_points(design, case)
    zone = next(zone for zone in case.zones if zone.id == design.zone_id)
    ambient = (row['zones'][design.zone_id]['air_temperature_c'] for row in thermal['hourly']) if (
        design.ambient_temperature_source == 'current_native_room_air_temperature') else (row.ambient_temperature_c for row in design.hourly)
    raw = storage_dispatch_request(design,zone=zone,period_id=design.period_id,cooling_load=cooling_load,
        generation=(dict(generator_available_kw=point['available_extraction_kwh'],generator_eer=point['eer']) for point in points),
        ambient=ambient,room_recovery=design.room_recovery_fraction,pump_recovery=design.pump_room_heat_fraction)
    result, cyclic = validated_annual_storage_dispatch(raw)
    hours = result['hourly']
    electricity = []
    actual_generation = []
    design_sha, native_sha = digest(design), physical_sha(case)
    for n, (row, point, source, outdoor) in enumerate(zip(hours,points,design.hourly,zone.hours[WARMUP:],strict=True),1):
        extraction = number(row['required_generator_extraction_kwh'], 'cold generator extraction')
        if extraction > point['available_extraction_kwh']+1e-8:
            raise ValueError('Cold generator extraction exceeds its actual EN16798-13 P times available hours.')
        if row['generation_pump_runtime_h'] > point['availability_hours']+1e-10:
            raise ValueError('Cold generator pump runtime exceeds the same source-owned generator availability.')
        close(row['generator_electricity_kwh'], extraction/point['eer'], 'cold generator electricity')
        power = point.get('bounded_instantaneous_generation_power_kw', 0.)
        if extraction and power <= 0:
            raise ValueError('A positive cold extraction has no available physical generator power.')
        duration = extraction/power if extraction else 0.
        if duration > point['availability_hours']+1e-10:
            raise ValueError('The actual cold generator duty exceeds its jointly bounded physical operating window.')
        request = dict(method=compressor.METHOD, method_selection_basis=design.generation_model_basis,
            system_id=design.system_id, role='actual', physical_input_sha256=native_sha,
            services_sha256=design.services_sha256, period_id=design.period_id, calendar=design.calendar,
            hour_of_year=n, interval_seconds=3600,
            network_request_sha256=digest(dict(design=design_sha, hour=n, extraction_kwh=extraction)),
            compressor=design.compressor,
            operating=dict(source_basis=source.source_basis, dispatch_basis=design.control_strategy_basis,
                operation_basis=source.source_basis, ambient_dry_bulb_c=outdoor.temperature_c,
                required_generator_outlet_c=source.generator_supply_temperature_c,
                assigned_before_operation_kwh=power if extraction else 0.,
                assignment_boundary='generator_extraction_before_single_f_op_multiplier_not_delivered_room_energy',
                operation_fraction=duration, free_cooling='absent', heat_reuse='absent', source_count=1),
            auxiliary=source.external_controls.model_copy(update={'control_powers_kw': [], 'controls_operation_fraction': 0.}))
        actual = compressor.calculate(request)
        close(actual['removed_heat_kwh'], extraction, 'actual dispatched EN16798-13 thermal output')
        close(actual['compressor_electricity_kwh'], row['generator_electricity_kwh'],
            'actual dispatched EN16798-13 electrical input')
        actual_generation.append(dict(hour_of_year=n, input_sha256=actual['input_sha256'],
            assigned_before_operation_kwh=actual['assigned_before_operation_kwh'],
            operation_fraction=actual['operation_fraction'], removed_heat_kwh=actual['removed_heat_kwh'],
            compressor_electricity_kwh=actual['compressor_electricity_kwh'],
            actual_generator_operation_hours=duration, energy_residual_kwh=actual['energy_residual_kwh']))
        electricity.append(math.fsum([row['generator_electricity_kwh'], row['pump_electricity_kwh'],
            point['external_controls_kwh']]))
    annual_electricity = math.fsum(electricity)
    totals = result['totals']
    annual_electricity_by_port = dict(
        compressor=totals['generator_electricity_kwh'],
        generation_pump=totals['generation_pump_electricity_kwh'],
        distribution_pump=totals['distribution_pump_electricity_kwh'],
        external_controls=math.fsum(point['external_controls_kwh'] for point in points))
    close(math.fsum(annual_electricity_by_port.values()), annual_electricity, 'cold-storage annual electricity')
    return dict(method=METHOD, role='actual', system_id=design.system_id, zone_id=design.zone_id,
        source_profile_sha256=digest(design), physical_input_sha256=physical_sha(case),
        services_sha256=digest(services), input=plain(raw), calculation=result,
        cyclic_state_solver=cyclic,
        compressor_operating_points=points, electricity_kwh=electricity,
        actual_generation_hourly=actual_generation,
        annual_total_electricity_kwh=annual_electricity,
        annual_electricity_by_port_kwh=annual_electricity_by_port,
        compressor_performance_owned_by='EN16798-13_current_product_temperature_and_capacity_equations',
        anonymous_EER_or_capacity_substitution=False, reference_storage_inherited=False,
        whole_PENB_accepted=False, can_issue=False)


def solve_cyclic_storage(request):
    """Solve physical end-stock=start-stock on the actual bounded state domain."""
    from . import penb_cooling_storage_dispatch as dispatch
    domain = dispatch.state_domain(request)
    lo = number(domain['cooling_stock_minimum_kwh'], 'minimum physical cold stock')
    hi = number(domain['cooling_stock_maximum_kwh'], 'maximum physical cold stock')
    if not lo < hi:
        raise ValueError('Cyclic cold storage needs a nonempty physical stock domain.')
    tolerance = 4096*sys.float_info.epsilon*max(1., abs(lo), abs(hi))
    trace = []

    def evaluate(stock):
        current = dispatch.with_initial_cooling_stock(request, stock)
        raw = plain(current)
        raw['terminal_condition'] = 'report_prescribed_initial_state'
        result = dispatch.calculate(raw)
        hours = result['hourly']
        first = hours[0]['stored_cooling_before_kwh']
        final = hours[-1]['stored_cooling_after_kwh']
        close(first, stock, 'cyclic selected initial physical stock')
        residual = number(final, 'terminal physical cold stock')-stock
        trace.append(dict(initial_cooling_stock_kwh=stock, terminal_cooling_stock_kwh=final,
            terminal_minus_initial_kwh=residual, dispatch_input_sha256=result['input_sha256'],
            dispatch_output_sha256=digest(result),
            maximum_first_law_residual_kwh=result['maximum_first_law_residual_kwh'],
            absolute_storage_domain_unhandled_heat_kwh=result['absolute_storage_domain_unhandled_heat_kwh']))
        return residual, current, result

    flo, lower, low_result = evaluate(lo)
    fhi, upper, high_result = evaluate(hi)
    if flo < -tolerance or fhi > tolerance:
        raise ValueError('The physical cold controller does not bracket a cyclic stock; no initial stock is fitted.')
    solution = (lo, lower, low_result) if abs(flo) <= tolerance and low_result.get('storage_state_domain_satisfied') is True else (
        (hi, upper, high_result) if abs(fhi) <= tolerance and high_result.get('storage_state_domain_satisfied') is True else None)
    for _ in range(100):
        if solution is not None:
            break
        middle = (lo+hi)/2
        residual, current, result = evaluate(middle)
        if abs(residual) <= tolerance and result.get('storage_state_domain_satisfied') is True:
            solution = middle, current, result
            break
        if residual > 0:
            lo = middle
        else:
            hi = middle
    if solution is None:
        raise ValueError('The cold-storage cyclic stock solver did not converge within physical state bounds.')
    stock, current, _ = solution
    final = plain(current)
    final['terminal_condition'] = 'require_same_state_as_initial'
    verified = dispatch.calculate(final)
    if verified.get('cyclic_state_closed') is not True:
        raise ValueError('The independently checked cold-storage terminal state is not cyclic.')
    return verified, dict(method='bounded_physical_periodic_stock_bisection',
        stock_definition='Emax_minus_current_physical_state_energy', domain=domain,
        selected_initial_cooling_stock_kwh=stock, arithmetic_tolerance_kwh=tolerance,
        evaluations=len(trace)+1, trace=trace, final_input=final,
        cyclic_state_closed=True, source_initial_template_not_fitted_to_vendor=True)


def calculate_local_generation(design, *, case, thermal, services, required_by_zone,
        allow_multizone=False,allow_unmet=False,allow_previous_surface=False):
    """Run each source-derived interval on the actual downstream heat port."""
    from . import penb_local_generation15316 as local
    validate_origin(design, case=case, services=services, role='actual')
    needs = native_loads(case, thermal, services,allow_previous_surface=allow_previous_surface)
    if design.zone_id not in needs or (not allow_multizone and set(needs) != {design.zone_id}):
        raise ValueError('The selected local generation serves exactly its current physical source zone.')
    if design.profile.system_id != design.system_id:
        raise ValueError('Local product and annual source system identities differ.')
    if design.profile.fuel_carrier not in ('gas', 'wood', 'pellets', 'other'):
        raise ValueError('The local source needs a supported explicit fuel carrier, never a guessed weighting factor.')
    rows, requests = [], []
    common_source_review = None
    native_sha, design_sha = physical_sha(case), digest(design)
    source_zone=next(z for z in case.zones if z.id==design.zone_id)
    for i, required in enumerate(required_by_zone[design.zone_id]):
        native = thermal['hourly'][i]['zones'][design.zone_id]
        outdoor = source_zone.hours[WARMUP+i].temperature_c
        raw = dict(profile=design.profile, operating_basis=design.operating_basis,
            zone_id=design.zone_id, role='actual', hour_of_year=i+1,
            demand_port_sha256=digest(dict(physical_input_sha256=native_sha,
                thermal_input_sha256=thermal['input_sha256'], hour_of_year=i+1,
                required_useful_heat_kwh=float(required), source_design_sha256=design_sha)),
            required_useful_heat_kwh=float(required), interval_hours=1.,
            available_operation_hours=design.available_operation_hours[i],
            actual_air_temperature_c=(source_zone.hours[WARMUP+i].heating_setpoint_c
                if design.profile.loss_factors.air_temperature_definition == 'air_heater_room_setpoint'
                else native['air_temperature_c']), outdoor_temperature_c=outdoor,
            exhaust_temperature_c=design.exhaust_temperature_c[i])
        component = local.calculate_interval(raw)
        source_review = dict(
            selected_primary_AnnexB_balance_derivation_verified=component.get(
                'selected_primary_AnnexB_balance_derivation_verified') is True,
            selected_primary_AnnexB_component_loss_law_used=component.get(
                'selected_primary_AnnexB_component_loss_law_used') is True,
            selected_primary_AnnexB_proof=deepcopy(component.get('selected_primary_AnnexB_proof', {})),
            source_provenance=deepcopy(component.get('source_provenance', {})),
            official_EN_corrigendum_verified=False, whole_standard_verified=False,
            national_reference_verified=False, whole_PENB_accepted=False, can_issue=False)
        if common_source_review is None:
            common_source_review = source_review
            source_provenance_sha256 = digest(source_review['source_provenance'])
            selected_primary_proof_sha256 = digest(source_review['selected_primary_AnnexB_proof'])
        elif source_review != common_source_review:
            raise ValueError('A single annual local profile cannot silently mix source-interpretation proofs across hours.')
        result = dict(component['ports'], method=component['method'],
            input_sha256=component['input_sha256'], profile_sha256=component['profile_sha256'],
            demand_port_sha256=component['demand_port_sha256'], hour_of_year=i+1,
            operating_mode=component['operating_mode'], burner_on_hours=component['burner_on_hours'],
            burner_off_hours=component['burner_off_hours'],
            load_or_modulation_fraction=component['load_or_modulation_fraction'],
            source_equation_issues_applied=component['source_equation_issues_applied'],
            physical_energy_balance_closed=component['physical_energy_balance_closed'],
            formal_standard_interpretation_verified=component['formal_standard_interpretation_verified'],
            selected_primary_AnnexB_balance_derivation_verified=source_review[
                'selected_primary_AnnexB_balance_derivation_verified'],
            source_provenance_sha256=source_provenance_sha256,
            selected_primary_AnnexB_proof_sha256=selected_primary_proof_sha256)
        if not allow_unmet and result['unmet_useful_heat_kwh'] > 1e-8:
            raise ValueError('The source-derived local generator cannot meet the current downstream heat at hour '+str(i+1)+'.')
        if allow_unmet:close(result['useful_heat_delivered_kwh']+result['unmet_useful_heat_kwh'], required, 'local source delivered plus explicitly unmet output')
        else:close(result['useful_heat_delivered_kwh'], required, 'local source useful output')
        if abs(number(result['energy_balance_residual_kwh'], 'local energy residual')) > 1e-8:
            raise ValueError('The current local source interval does not close its physical energy ports.')
        if result['recoverable_heat_kwh'] != 0:
            raise ValueError('A distinct local recoverable-loss port needs its own selected source composition.')
        if result['additional_zone_gain_kwh'] < 0:
            raise ValueError('The selected local auxiliary excess port cannot erase room heat.')
        requests.append({k:v for k,v in plain(raw).items() if k!='profile'}); rows.append(result)
    import numpy as np
    fuel = np.asarray([r['fuel_input_kwh'] for r in rows], dtype=float)
    auxiliary = np.asarray([r['auxiliary_electricity_kwh'] for r in rows], dtype=float)
    useful = np.asarray([r['useful_heat_delivered_kwh'] for r in rows], dtype=float)
    excess = np.asarray([r['additional_zone_gain_kwh'] for r in rows], dtype=float)
    carrier = design.profile.fuel_carrier
    annual = {key: math.fsum(r[key] for r in rows) for key in (
        'fuel_input_kwh', 'auxiliary_electricity_kwh', 'useful_heat_delivered_kwh',
        'useful_auxiliary_heat_kwh', 'unrecovered_auxiliary_energy_kwh', 'thermal_loss_kwh',
        'additional_zone_gain_kwh')}
    audit = dict(method=METHOD, system_id=design.system_id, zone_id=design.zone_id, role='actual',
        source_profile_sha256=digest(design), physical_input_sha256=physical_sha(case),
        services_sha256=digest(services), profile=plain(design.profile),
        requests=requests, hourly=rows, annual=annual,
        source_review=common_source_review,
        actual_air_temperature_operand=('current_physical_hour_heating_setpoint_c'
            if design.profile.loss_factors.air_temperature_definition == 'air_heater_room_setpoint'
            else 'current_native_hour_air_temperature_c'),
        requested_heat_port='actual_generator_need_after_existing_emission_and_distribution_ports',
        efficiency_imported=False, reference_source_inherited=False,
        auxiliary_useful_heat_already_in_source_output=True,
        only_additional_excess_enters_room_recovery=True,
        additional_room_heat_convective_fraction=design.additional_heat_convective_fraction,
        additional_room_heat_mix_basis=plain(design.additional_heat_mix_basis),
        maximum_unmet_kwh=max(r['unmet_useful_heat_kwh'] for r in rows),
        maximum_energy_residual_kwh=max(abs(r['energy_balance_residual_kwh']) for r in rows),
        whole_PENB_accepted=False, can_issue=False)
    supply = dict(carriers={carrier: fuel}, ambient=np.zeros(YEAR), auxiliary=auxiliary,
        recoverable={design.zone_id:excess}, generator_input=fuel, delivered=fuel,
        maximum_balance_error_kwh=float(np.max(np.abs(useful-np.asarray(required_by_zone[design.zone_id])))),
        maximum_unmet_kwh=audit['maximum_unmet_kwh'], dispatch_mode='source_derived_local_generation',
        sources=[dict(id=design.system_id, kind=design.profile.loss_factors.equipment_kind,
            carrier=carrier, performance=None, performance_basis='source_derived_EN15316_4_8_interval_balance',
            useful_output_kwh=annual['useful_heat_delivered_kwh'],
            carrier_input_kwh=annual['fuel_input_kwh'], ambient_input_kwh=0.,
            auxiliary_kwh=annual['auxiliary_electricity_kwh'], active_hours=int(np.count_nonzero(useful)),
            equipment_calculation=dict(method=rows[0]['method'], source_derived=True,
                annual=annual, source_profile_sha256=digest(design)), source_basis=plain(design.source_basis))])
    return supply, audit


@dataclass(frozen=True)
class RuntimeContext:
    """Server-only context; the public request contains source designs only."""
    designs: object
    origin: epb_building.Building
    current: epb_building.Building
    role: str


def selected(active):
    return bool(active is not None and (getattr(active, 'local_generation', None)
        or getattr(active, 'cold_storage', None) or getattr(active,'local_generation_network',None)))


def validate_configuration(active, configuration, *, role='actual'):
    if getattr(active,'local_generation_network',None):
        from . import penb_local_heating_network
        return penb_local_heating_network.validate_configuration(active,configuration,role=role)
    if not selected(active):
        raise ValueError('An explicit source-owned local generator or cold store is required.')
    if active.ahu or active.chp:
        raise ValueError('Joint local/cold operation with active AHU or CHP needs a separately selected source composition.')
    c = configuration
    if c.pv.thermal_preheater is not None or c.pv.battery_kwh or c.pv.immersion_kw:
        raise ValueError('Local/cold sources with legacy electrical storage or surplus-DHW preheating need a separate joint controller.')
    if c.pv.grid_export_evidence is not None or c.pv.export_credit:
        raise ValueError('Local/cold and credited PV export need their own downstream export-boundary proof.')
    if set(active.local_generation)-{'actual'} or set(active.cold_storage)-{'actual'}:
        raise ValueError('The selected Czech reference must not copy an actual local product or cold store.')
    ids = set(c.zones)
    if len(ids) != 1:
        raise ValueError('The selected local/cold main composition needs one physical source zone.')
    zid = next(iter(ids)); use = c.zones[zid]
    if 'actual' in active.local_generation:
        design = active.local_generation['actual']
        if design.zone_id != zid or not use.heating_enabled:
            raise ValueError('The local source must serve its installed current heating zone.')
        if (c.heating.performance != 1. or c.heating.distribution_efficiency != 1.
                or c.heating.emission_efficiency != 1. or c.heating.auxiliary_active_w != 0.
                or c.heating.auxiliary_input is not None or c.heating.recoverable_distribution_fraction != 0.
                or c.heating.seasonal_heat_pump is not None or c.heating.seasonal_gas_heating is not None):
            raise ValueError('The source-derived local port replaces aggregate generation/emission/distribution and auxiliaries; duplicate factors must be neutral.')
        if c.heating.carrier != design.profile.fuel_carrier:
            raise ValueError('The aggregate-schema placeholder carrier differs from the source-owned local fuel.')
        if c.heating_supply is not None or c.shared_heating_dhw_supply is not None or c.heating_circuits:
            raise ValueError('The selected local source cannot duplicate another heating source or water distribution circuit.')
    if 'actual' in active.cold_storage:
        design = active.cold_storage['actual']
        if design.zone_id != zid or not use.cooling_enabled:
            raise ValueError('The cold-storage source must serve its current installed cooling zone.')
        if not use.residential:
            raise ValueError('Nonresidential joint H/C reference remains a separate source-method choice; this selected reference scope is residential.')
        if design.product.location != 'CLG_STO_LOC_CND' and (design.room_recovery_fraction or design.pump_room_heat_fraction):
            raise ValueError('A room heat port requires the actual conditioned cold-storage placement.')
    if role != 'actual':
        if role not in active.local_cold_reference:
            raise ValueError('Each used local/cold reference needs its independently sourced prescribed policy.')
        ReferencePolicy.model_validate(plain(active.local_cold_reference[role]))
    return zid


def validate_role_origins(active, configuration, compiled, references):
    if getattr(active,'local_generation_network',None):
        from . import penb_local_heating_network
        return penb_local_heating_network.validate_role_origins(active,configuration,compiled,references)
    validate_configuration(active, configuration)
    for family in ('local_generation', 'cold_storage'):
        for role, design in getattr(active, family).items():
            target = compiled['actual'] if role == 'actual' else (references.get(role) or {}).get('case')
            if target is None:
                raise ValueError('A local/cold source names an unused assessment role.')
            validate_origin(design, case=target, services=compiled.get('pipeline_active_original_services', compiled['services']), role=role)
    required = {'classification'} | ({'requirement'} if references.get('requirement') is not None else set())
    if set(active.local_cold_reference) != required:
        raise ValueError('Local/cold policy must cover exactly both applicable fresh reference roles.')


def service_ports(context, *, configuration, thermal, services,
        heating_required_by_zone, useful_cooling_by_zone, reference=False, reference_purpose=None):
    """Recompute the physical ports before the original carrier/PV ledger."""
    import numpy as np
    if isinstance(context,RuntimeContext)and getattr(context.designs,'local_generation_network',None):
        from . import penb_local_heating_network
        return penb_local_heating_network.service_ports(context,configuration=configuration,thermal=thermal,
            services=services,heating_required_by_zone=heating_required_by_zone,
            useful_cooling_by_zone=useful_cooling_by_zone,reference=reference,reference_purpose=reference_purpose)
    if not isinstance(context, RuntimeContext):
        raise ValueError('Local/cold service context must be created by the server annual orchestrator.')
    if reference or reference_purpose is not None or context.role != 'actual':
        raise ValueError('An actual local/cold physical source cannot replace prescribed Czech reference equipment.')
    active = context.designs
    zid = validate_configuration(active, configuration)
    needs = native_loads(context.current, thermal, services)
    ids = list(services['zones'])
    heat = np.asarray(heating_required_by_zone, dtype=float)
    cool = np.asarray(useful_cooling_by_zone, dtype=float)
    if heat.shape != (len(ids), YEAR) or cool.shape != heat.shape or not np.all(np.isfinite(heat)) or np.any(heat < 0):
        raise ValueError('Local/cold source service ports require complete finite8760 zonal needs.')
    if not np.allclose(cool[ids.index(zid)], needs[zid]['cooling'], rtol=0., atol=1e-12):
        raise ValueError('The cooling service demand changed after its native M2 boundary.')
    audit = dict(method=METHOD, role='actual', source_design_sha256=digest(active),
        source_design=plain(active), physical_input_sha256=physical_sha(context.current),
        original_physical_input_sha256=physical_sha(context.origin),
        services_sha256=digest(services), before_carrier_PV_and_primary_accounting=True)
    supply = None; cooling_electricity = None; room_recovery = {}
    if 'actual' in active.local_generation:
        current, binding = bind_current(active.local_generation['actual'], origin=context.origin,
            current=context.current, services=services, role='actual')
        supply, book = calculate_local_generation(current, case=context.current,
            thermal=thermal, services=services, required_by_zone={z:heat[i].tolist() for i,z in enumerate(ids)})
        audit['local_generation'] = book; audit['local_generation_binding'] = binding
    if 'actual' in active.cold_storage:
        current, binding = bind_current(active.cold_storage['actual'], origin=context.origin,
            current=context.current, services=services, role='actual')
        book = calculate_cold_storage(current, case=context.current, thermal=thermal, services=services, needs=needs)
        cooling_electricity = np.zeros_like(cool)
        cooling_electricity[ids.index(zid)] = book['electricity_kwh']
        room_recovery[zid] = [row['zone_heat_gain_kwh'] for row in book['calculation']['hourly']]
        audit['cold_storage'] = book; audit['cold_storage_binding'] = binding
    return dict(heating_supply=supply, cooling_electricity_by_zone=cooling_electricity,
        room_recovery_by_zone=room_recovery, audit=audit)


def coupled_systems(case, services, configuration, *, designs, compiled,
        is_reference=False, reference_purpose=None, progress=None):
    """Run native M2 and explicit service ports using the existing feedback loop."""
    import numpy as np
    if getattr(designs,'local_generation_network',None):
        from . import penb_local_heating_network
        return penb_local_heating_network.coupled_systems(case,services,configuration,designs=designs,
            compiled=compiled,is_reference=is_reference,reference_purpose=reference_purpose,progress=progress)
    from . import penb_assessment_calc as existing
    from . import penb_systems
    role = reference_purpose if is_reference else 'actual'
    validate_configuration(designs, configuration, role=role)
    if is_reference:
        from .penb_project_adapter import reference_service_flows
        policy = designs.local_cold_reference[role]
        own = reference_configuration(configuration, policy)
        result = existing.coupled_systems(case, reference_service_flows(services), own,
            is_reference=True, reference_purpose=reference_purpose, progress=progress)
        result['local_cold_reference_policy'] = plain(designs.local_cold_reference[role])
        result['systems']['local_cold_reference_policy'] = dict(
            role=role, **plain(designs.local_cold_reference[role]),
            physical_input_sha256=physical_sha(result['physical_input']),
            actual_device_and_storage_not_inherited=True)
        return result

    def calculator(thermal, source_services_, config, **kwargs):
        pair = kwargs.get('heating_emission')
        if pair is None:
            raise ValueError('The local generator emission callback requires the actual paired native M2 port.')
        current = epb_building.Building.model_validate(pair['physical_inputs']['original'])
        return penb_systems.calculate(thermal, source_services_, config, **kwargs,
            local_cold_context=RuntimeContext(designs, case, current, 'actual'))

    if getattr(configuration, 'heating_emission', None) is not None:
        from . import penb_emission_main
        # Its existing guards reject incompatible topology and its MONTHLY
        # branch rejects a callback; no weaker paired implementation is used.
        return penb_emission_main.coupled_systems(case, services, configuration,
            legacy_calculator=existing._coupled_systems_legacy,
            recoverable_case=recoverable_case, recovery_audit=recovery_audit,
            is_reference=False, reference_purpose=None, progress=progress,
            service_calculator=calculator)
    gains = {z.id:np.zeros(YEAR) for z in case.zones}
    for iteration in range(14):
        if progress: progress(iteration)
        current = recoverable_case(case, gains, configuration)
        thermal = epb_building.calculate(current, include_hourly=True)
        systems = penb_systems.calculate(thermal, services, configuration,
            local_cold_context=RuntimeContext(designs, case, current, 'actual'))
        next_gains = {z:np.asarray(systems['recoverable_zone_kwh'][z]) for z in gains}
        error = max(float(np.max(np.abs(next_gains[z]-gains[z]))) for z in gains)
        if error < 1e-6:
            return dict(thermal=thermal, systems=systems, physical_input=current,
                internal_gain_recovery_audit=recovery_audit(case, current, gains),
                applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=iteration+1,
                maximum_recoverable_iteration_difference_kwh=error)
        gains = next_gains
    raise ArithmeticError('Local/cold source room feedback did not reach the existing thermal fixed point.')


def recovery_fraction(base_w, base_fraction, recovered_w, zone_fraction):
    """A signed sink preserves a source-identical mixture and never clips heat."""
    from .penb_internal_gains import with_recoverable
    fraction = zone_fraction if base_fraction is None else base_fraction
    if recovered_w < 0:
        if fraction != .4:
            raise ValueError('Signed cold-room heat needs the same explicitly sourced40% base and added mixture; a different mixture needs its own sink port.')
        if base_w+recovered_w < 0:
            raise ValueError('The signed cold-room port exceeds the native nonnegative total-gain domain; no room sink is clipped.')
        return base_fraction
    if recovered_w == 0:
        return base_fraction
    if base_fraction is None:
        total = base_w+recovered_w
        return (base_w*zone_fraction+.4*recovered_w)/total if total else zone_fraction
    return with_recoverable(base_w, base_fraction, recovered_w)


def recoverable_case(original, gains, configuration):
    raw = original.model_dump(mode='json')
    for zone in raw['zones']:
        for n, hour in enumerate(zone['hours']):
            recovered = float(gains[zone['id']][(n-WARMUP)%YEAR])*1000.
            hour['internal_convective_fraction'] = recovery_fraction(hour['internal_gains_w'],
                hour['internal_convective_fraction'], recovered, zone['internal_convective_fraction'])
            hour['internal_gains_w'] += recovered
    return epb_building.Building.model_validate(raw)


def recovery_audit(original, current, gains):
    from .penb_assessment_calc import recovery_audit as existing_audit
    result = existing_audit(original, current, gains)
    for row in result.values():
        row['recoverable_convective_fraction'] = .4
        row['source_mix'] = 'explicit_local_or_cold40_percent_added_port_with_weighted_positive_mix'
    return result


def reference_configuration(configuration, policy):
    own = configuration.model_copy(deep=True)
    own.reference_heating_evidence = None
    own.heating.auxiliary_active_w = 0.
    own.heating.auxiliary_input = policy.reference_auxiliary.model_copy(deep=True)
    return own


def recalculate_bound(configuration, compiled, case, *, reference=False, purpose=None):
    """Fresh service recomputation used by the existing exact recovery binder."""
    from .penb_active_systems import ActiveSystems
    from . import penb_systems
    active = ActiveSystems.model_validate(compiled['pipeline_active_systems'])
    if getattr(active,'local_generation_network',None):
        from . import penb_local_heating_network
        return penb_local_heating_network.recalculate_bound(configuration,compiled,case,reference=reference,purpose=purpose)
    role = purpose if reference else 'actual'
    validate_configuration(active, configuration, role=role)
    services = compiled.get('pipeline_active_original_services', compiled['services'])
    if reference:
        from .penb_project_adapter import reference_service_flows
        policy = active.local_cold_reference[role]
        own = reference_configuration(configuration, policy)
        result = penb_systems.calculate(case['thermal'], reference_service_flows(services), own,
            reference=True, reference_purpose=purpose)
        result['local_cold_reference_policy'] = dict(role=role, **plain(policy),
            physical_input_sha256=physical_sha(case['physical_input']),
            actual_device_and_storage_not_inherited=True)
        if 'heating_emission_reference_policy' in case.get('systems', {}):
            # The unchanged emission wrapper owns this independently declared
            # reference record; its exact policy is reconstructed here.
            from . import penb_emission_main
            spec = penb_emission_main.validate_configuration(configuration)
            result['heating_emission_reference_policy'] = dict(method=penb_emission_main.REFERENCE_POLICY,
                purpose=purpose, prescribed_emission_efficiency=.88, actual_corrections_applied=False,
                source_basis=plain(spec.reference_policy_basis), actual_component_not_inherited=True,
                can_issue=False)
        return result
    kwargs = {}
    if getattr(configuration, 'heating_emission', None) is not None:
        if not isinstance(case.get('heating_emission_pair'), dict):
            raise ValueError('Local source with hourly emission needs its own current native pair.')
        kwargs['heating_emission'] = case['heating_emission_pair']
    return penb_systems.calculate(case['thermal'], services, configuration, **kwargs,
        local_cold_context=RuntimeContext(active, compiled['actual'], case['physical_input'], role))


def evaluate(configuration, compiled, system_cases=None, *, source_document=None):
    """Fresh source/role/physical-book integrity, separate from normative choice."""
    from . import penb_active_systems, penb_reference_calculation, penb_assessment_calc
    if compiled.get('pipeline_active_systems',{}).get('local_generation_network'):
        from . import penb_local_heating_network
        return penb_local_heating_network.evaluate(configuration,compiled,system_cases,source_document=source_document)
    result = dict(method=METHOD, verified=False, source_records_verified=False,
        role_books={}, reference_auxiliary_topology_normatively_accepted=False,
        local_generation_source_review={},
        method_A13_computation_verified=False, reference_topology_selected_automatically=False,
        full_storage_normative_method_accepted=False, whole_PENB_accepted=False,
        can_issue=False, reasons=[])
    try:
        active = penb_active_systems.ActiveSystems.model_validate(compiled['pipeline_active_systems'])
        if source_document is None:
            raise ValueError('Fresh local/cold review needs the currently registered building source originals.')
        current, bindings = penb_active_systems.selection(source_document, None)
        if current is None or plain(current) != plain(active):
            raise ValueError('The current registered source designs differ from the local/cold calculation.')
        if compiled.get('configuration_sha256') != digest(configuration):
            raise ValueError('Local/cold source books do not belong to the current assessment configuration.')
        plan = penb_assessment_calc.reference_plan(compiled, configuration)
        refs = penb_reference_calculation.build_references(deepcopy(compiled), configuration,
            requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],
            selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
        validate_role_origins(active, configuration, compiled, refs)
        roles = {'actual':'actual', 'classification':'reference'}
        if refs.get('requirement') is not None:
            roles['requirement'] = 'reference_requirement'
        for role, key in roles.items():
            case = (system_cases or {}).get(key)
            if not isinstance(case, dict):
                raise ValueError('The current local/cold calculation is missing role '+role+'.')
            origin = compiled['actual'] if role == 'actual' else refs[role]['case']
            bound_compiled = dict(compiled, actual=origin)
            native_loads(case['physical_input'], case['thermal'],
                compiled.get('pipeline_active_original_services', compiled['services']))
            fresh = recalculate_bound(configuration, bound_compiled, case,
                reference=role != 'actual', purpose=role if role != 'actual' else None)
            if digest(fresh) != digest(case['systems']):
                raise ValueError('The '+role+' local/cold service ledger differs from its fresh source calculation.')
            if role == 'actual' and active.local_generation:
                local_book = fresh['local_cold_source_ports']['local_generation']
                result['local_generation_source_review'] = dict(
                    deepcopy(local_book['source_review']),
                    profile_method=local_book['profile']['method'],
                    source_profile_sha256=local_book['source_profile_sha256'],
                    actual_air_temperature_operand=local_book['actual_air_temperature_operand'])
            from . import penb_recovery_binding
            recovery = penb_recovery_binding.evaluate(configuration, bound_compiled, case,
                reference=role != 'actual', purpose=role if role != 'actual' else None)
            if not recovery['verified']:
                raise ValueError('The '+role+' local/cold physical feedback is not current: '+str(recovery['reasons']))
            if role != 'actual':
                if 'local_cold_source_ports' in fresh:
                    raise ValueError('An actual local product or cold stock leaked into the reference source ledger.')
                expected = active.local_cold_reference[role]
                for field, number_ in (('heating_generation_efficiency',.92),
                        ('heating_distribution_efficiency',.9), ('heating_emission_efficiency',.88)):
                    close(getattr(expected, field), number_, 'separate prescribed '+role+' '+field)
                if fresh['end_uses']['cooling'] != 0.:
                    raise ValueError('The selected residential reference acquired an actual cooling/storage service.')
                aux = expected.reference_auxiliary
                normalisation = aux.pump_control_factor if aux.pump_power_basis == 'control_adjusted_average' else 1.
                power = aux.pump_rated_power_w*.54/normalisation+aux.regulation_power_w+aux.other_power_w
                fractions = aux.operating_fraction if isinstance(aux.operating_fraction, list) else [aux.operating_fraction]*YEAR
                need = native_loads(case['physical_input'], case['thermal'],
                    compiled.get('pipeline_active_original_services', compiled['services']))
                q = next(iter(need.values()))['heating']
                explicit = [power/1000*f*(1. if aux.operation == 'continuous' or h > 1e-9 else 0.)
                    for f,h in zip(fractions,q)]
                close(fresh['auxiliary_by_end_use_kwh']['heating'], math.fsum(explicit),
                    'independent current-role EqA13 auxiliary mean-power times own operating clock')
                result.setdefault('case_input_review_reference_topology', {})[role] = dict(
                    topology=expected.reference_auxiliary_topology,
                    source_basis=plain(expected.reference_auxiliary_topology_basis),
                    auxiliary_source_basis=plain(aux.source_basis),
                    automatically_derived_from_actual_fan_or_hydraulic_pump=False,
                    declared_mean_power_w=power, own_operating_hours=math.fsum(
                        f*(1. if aux.operation == 'continuous' or h > 1e-9 else 0.) for f,h in zip(fractions,q)),
                    method_A13_computation_verified=True)
            result['role_books'][role] = dict(verified=True, physical_input_sha256=physical_sha(case['physical_input']),
                source_book_sha256=digest(fresh), recovery_binding=recovery,
                reference_actual_device_copy=False)
        result.update(verified=True, source_records_verified=True, source_bindings=bindings,
            method_A13_computation_verified=True,
            source_design_sha256=digest(active), source_inputs_consumed_before_PV=True,
            source_method_acceptance='Physical/current-source integration with the explicitly reported selected local source proof; national reference topology and broader local/storage method acceptance remain separate gates.')
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:
        result['reasons'].append(str(error))
    return result


def scope_overlay(base, configuration, compiled, system_cases=None, *, source_document=None):
    """Retain every closed unrelated method and expose the new source gates."""
    if compiled.get('pipeline_active_systems',{}).get('local_generation_network'):
        from . import penb_local_heating_network
        return penb_local_heating_network.scope_overlay(base,configuration,compiled,system_cases,source_document=source_document)
    result = deepcopy(base)
    proof = evaluate(configuration, compiled, system_cases, source_document=source_document)
    rows = {r['id']:r for r in result['components']}
    active_raw = compiled['pipeline_active_systems']
    changed = []
    for family in ('local_generation', 'cold_storage'):
        if active_raw.get(family):
            ident = family+'_main'
            local_review = proof.get('local_generation_source_review', {})
            if family == 'local_generation' and local_review.get(
                    'selected_primary_AnnexB_balance_derivation_verified') is True:
                source_reason = ('The explicit v3 fuel/auxiliary/useful-heat balance and current-input component loss law '
                    'are verified against the selected readable primary companion AnnexB pages, bound by the reported bundle/review hashes. '
                    'Broader whole-standard acceptance and case-specific national/reference topology remain separate gates.')
            elif family == 'local_generation':
                source_reason = ('This explicitly selected legacy profile does not claim the separately verified v3 companion-AnnexB derivation. '
                    'Its selected source interpretation and case-specific national/reference topology remain separate gates.')
            else:
                source_reason = 'Formal acceptance of the selected cold-storage/controller source interpretation remains a separate source-review gate.'
            rows[ident] = dict(id=ident, applicability='present', status='method_evidence_missing',
                scope='source_owned_current_annual_physical_ports_and_separate_reference_policy',
                reason=('The current annual source/controller, cyclic stock and all applicable role books are freshly bound. '
                    'Explicit independent reference auxiliary power/time obeys EqA13; no automatic topology selection is claimed. '
                    +source_reason
                    if proof['verified'] else 'Current source/main integration is not verified: '+'; '.join(proof['reasons'])),
                evidence=[METHOD, proof.get('source_design_sha256', 'current_source_binding_missing')],
                selected_primary_AnnexB_balance_derivation_verified=(family == 'local_generation'
                    and local_review.get('selected_primary_AnnexB_balance_derivation_verified') is True),
                source_review=deepcopy(local_review) if family == 'local_generation' else {})
            changed.append(ident)
    result['components'] = list(rows.values())
    result['local_cold_main_review'] = proof
    result['active_systems_method_extension'] = dict(method=METHOD,
        updated_component_ids=changed, fresh_source_binding_verified=proof['verified'],
        all_system_components_verified=False, whole_PENB_accepted=False, can_issue=False)
    return result


def systems_table(result, closed_table):
    """Report installed sources actually consumed, with no placeholder eta."""
    systems = result['cases']['actual']['systems']
    ports = systems.get('local_cold_source_ports')
    if ports is None:
        return closed_table
    if ports.get('local_heating_network')is not None:
        from . import penb_local_heating_network
        return penb_local_heating_network.systems_table(result,closed_table)
    from .penb_active_systems import ActiveSystems
    active = ActiveSystems.model_validate(ports['source_design'])
    if ports['role'] != 'actual' or digest(active) != ports['source_design_sha256']:
        raise ValueError('The local/cold G source record belongs to another consumed design.')
    table = deepcopy(closed_table)
    summaries = {r['service']:r for r in table['services']}
    replaced = {'heating'} if active.local_generation else set()
    if active.cold_storage:
        replaced.add('cooling')
    equipment = []
    for row in table.get('equipment_sources', []):
        kept = [u for u in row.get('services', []) if u not in replaced]
        if kept:
            equipment.append(dict(row, services=kept))
    table.update(local_generation=[], cold_storage=[])
    if 'actual' in active.local_generation:
        design = active.local_generation['actual']; book = ports['local_generation']
        if book['system_id'] != design.system_id:
            raise ValueError('The local source in G is not the generator used by the annual ledger.')
        row = dict(binding_id='local_generation:'+design.system_id, branch='local_generation',
            source_id=design.system_id, kind=design.profile.loss_factors.equipment_kind,
            carrier=design.profile.fuel_carrier, services=['heating'],
            nominal_output_kw=design.nominal_useful_output_kw, nominal_output_origin='explicit_documentary_nameplate',
            source_basis=plain(design.nameplate_basis), generation_method=design.profile.method,
            generation_factors={'heating':None}, generation_factor_origin='source_derived_hourly_physical_energy_ports',
            annual_physical=deepcopy(book['annual']), source_profile_sha256=book['source_profile_sha256'],
            missing_fields=[], constant_efficiency_used=False)
        equipment.append(row); table['local_generation'].append(deepcopy(row))
        summary = summaries['heating']
        summary.update(present=True, kind=row['kind'], carrier=row['carrier'],
            nominal_output_kw=row['nominal_output_kw'], generation_factor=None,
            generation_factor_origin='source_derived_hourly_physical_energy_ports',
            equipment_binding_ids=[row['binding_id']], source_dispatch=deepcopy(systems['heating_source_dispatch']),
            missing_fields=[], neutral_aggregate_generator_not_reported=True)
        if systems.get('heating_emission_audit') is None:
            summary.update(distribution_efficiency=None, emission_efficiency=None,
                generation_to_room_boundary=design.heat_delivery_boundary)
    if 'actual' in active.cold_storage:
        design = active.cold_storage['actual']; book = ports['cold_storage']
        physical = book['calculation']; cycle = book['cyclic_state_solver']
        if book['system_id'] != design.system_id:
            raise ValueError('The cold store in G is not the controller used by the annual ledger.')
        electricity_ports = book.get('annual_electricity_by_port_kwh')
        if electricity_ports is not None:
            hours = physical['hourly']
            generation = book['actual_generation_hourly']
            if len(hours) != YEAR or len(generation) != YEAR:
                raise ValueError('The cold-storage G electricity breakdown requires its complete hourly books.')
            expected = dict(
                compressor=math.fsum(hour['compressor_electricity_kwh'] for hour in generation),
                generation_pump=design.generation_circuit.electric_power_kw * math.fsum(
                    hour['generation_pump_runtime_h'] for hour in hours),
                distribution_pump=design.distribution_circuit.electric_power_kw * math.fsum(
                    hour['distribution_pump_runtime_h'] for hour in hours),
                external_controls=math.fsum(math.fsum(hour.external_controls.control_powers_kw)
                    * hour.external_controls.controls_operation_fraction for hour in design.hourly))
            if electricity_ports.keys() != expected.keys():
                raise ValueError('The cold-storage G electricity breakdown has different physical ports.')
            for port, energy in expected.items():
                close(electricity_ports[port], energy, 'cold-storage G electricity: '+port)
            close(math.fsum(electricity_ports.values()), book['annual_total_electricity_kwh'],
                'cold-storage electricity reported in G')
        row = dict(binding_id='cold_storage:'+design.system_id, branch='cold_storage',
            source_id=design.system_id, kind='cooling_with_cold_storage', carrier='electricity',
            services=['cooling'], nominal_output_kw=design.compressor.rated_capacity_kw,
            nominal_output_origin='source_declared_EN14511_product_rating',
            source_basis=plain(design.compressor.source_basis), generation_method=compressor.METHOD,
            generation_factors={'cooling':None}, generation_factor_origin='EN16798_13_hourly_product_temperature_model',
            source_profile_sha256=book['source_profile_sha256'],
            product_kind=design.product.kind, storage_state_method=design.initial_state.kind,
            storage_volume_l=design.product.volume_l, controller=design.control,
            dispatch_priority=design.dispatch_priority,
            initial_cooling_stock_kwh=physical['initial_cooling_stock_kwh'],
            terminal_cooling_stock_kwh=physical['terminal_cooling_stock_kwh'],
            cyclic_state_closed=physical['cyclic_state_closed'],
            cyclic_initial_stock_solved=cycle['cyclic_state_closed'],
            annual_physical=deepcopy(physical['totals']),
            annual_total_electricity_kwh=book['annual_total_electricity_kwh'],
            **(dict(distribution_temperature_audit=deepcopy(physical['distribution_temperature_audit']))
                if 'distribution_temperature_audit' in physical else {}),
            **(dict(annual_electricity_by_port_kwh=deepcopy(electricity_ports))
                if electricity_ports is not None else {}),
            source_disclosures=deepcopy(physical['source_disclosures']), missing_fields=[],
            actual_cold_storage_not_inherited_by_reference=True)
        equipment.append(row); table['cold_storage'].append(deepcopy(row))
        summaries['cooling'].update(present=True, kind=row['kind'], carrier='electricity',
            nominal_output_kw=row['nominal_output_kw'], generation_factor=None,
            generation_factor_origin=row['generation_factor_origin'],
            distribution_efficiency=None, emission_efficiency=None,
            equipment_binding_ids=[row['binding_id']], missing_fields=[],
            neutral_aggregate_cooling_factors_not_reported=True)
    table['equipment_sources'] = equipment
    table['complete_metadata_scope'] = not any(r.get('missing_fields') for r in
        equipment+table.get('ventilation', [])+table.get('lighting', []))
    table['complete_row_data'] = table['complete_metadata_scope'] and not any(
        r.get('missing_fields') for r in summaries.values())
    table['local_cold_source_ports_projected'] = True
    table['calculation_methods_accepted'] = False
    return table


def write_exports(destination, key, case):
    """Preserve actual source inputs/ports without changing legacy CSV columns."""
    import gzip
    import json
    ports = case.get('systems', {}).get('local_cold_source_ports')
    policy = case.get('systems', {}).get('local_cold_reference_policy')
    if policy is None:policy=case.get('systems',{}).get('local_network_reference_policy')
    if ports is not None or policy is not None:
        path = destination/(key+'-local-cold-source-book.json.gz')
        with gzip.open(path, 'wt', encoding='utf-8') as stream:
            json.dump(dict(source_ports=ports, reference_policy=policy), stream,
                ensure_ascii=False, allow_nan=False)
