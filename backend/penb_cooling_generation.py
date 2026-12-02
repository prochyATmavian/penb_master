"""Selected compressor operands from supplied ČSN EN16798-13:2022.

Method1 / AIR_C_COND / EN14511 nominal EER. This is an interval energy
component with an explicitly prescribed assignment, not the full Eq10/11
priority controller. Internal condenser fans belong to the product EER;
only explicitly external controls are added here. No source authentication,
annual solve, Czech reference selection, heat credit or issuing acceptance.
"""
from __future__ import annotations

import hashlib
import math
from numbers import Real
from pathlib import Path
import sys
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, model_validator

from .models import Model
from .penb_normative import Basis
from . import penb_cooling_network as network


METHOD = 'CSN-EN16798-13:2022-method1-nominal-EER-air-compressor-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE = dict(standard='ČSN EN16798-13:2022', catalogue='515325',
    incorporated='EN16798-13:2017',
    supplied_pdf_sha256='36c13fe9f44f37706103bfaace1625d831ce6c47b2d096667084bb619b299072',
    source_review_sha256='ab19e0691d92d5ca19cc57c7aa2d6d5c430691271b2064f531f953feb1328a2d',
    clauses='6.4 Eq4/5/8a/9a/14a/15-19/20c/25/28, printed22-28',
    full_standard_read=False, Czech_method_selection_verified=False)
T0_K = 273.15  # Table12, not an adjustable building parameter.


def _number(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise ValueError('Cooling generation operands must be finite numbers, not strings or booleans.')
    return float(value)


Number = Annotated[float, BeforeValidator(_number)]
Energy = Annotated[Number, Field(ge=0, le=1e9)]
Fraction = Annotated[Number, Field(ge=0, le=1)]
Temperature = Annotated[Number, Field(gt=-273.15, le=150)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]


class Compressor(Model):
    source_basis: Basis
    performance_basis: Basis
    validity_basis: Basis
    performance_route: Literal['EN14511_nominal_EER_Eq20c']
    heat_rejection: Literal['AIR_C_COND']
    rated_eer: Annotated[Number, Field(gt=0, le=100)]
    rated_capacity_kw: Annotated[Number, Field(gt=0, le=1e6)]
    rated_evaporator_outlet_c: Temperature
    rated_condenser_inlet_c: Temperature
    capacity_correction_k: Annotated[Number, Field(ge=0, le=100)]
    capacity_correction_basis: Basis
    minimum_ambient_c: Temperature
    maximum_ambient_c: Temperature
    minimum_outlet_c: Temperature
    maximum_outlet_c: Temperature
    minimum_condenser_inlet_c: Temperature
    electricity_boundary: Literal['product_input_includes_integrated_condenser_fans_and_controls']

    @model_validator(mode='after')
    def physical_domain(self):
        if self.rated_condenser_inlet_c <= self.rated_evaporator_outlet_c:
            raise ValueError('Nominal condenser/evaporator temperature lift must be positive.')
        if self.minimum_ambient_c > self.maximum_ambient_c or self.minimum_outlet_c > self.maximum_outlet_c:
            raise ValueError('Product operating bounds are reversed.')
        if not self.minimum_outlet_c <= self.rated_evaporator_outlet_c <= self.maximum_outlet_c:
            raise ValueError('Rated outlet must be within the declared product range.')
        return self


class OperatingInterval(Model):
    source_basis: Basis
    dispatch_basis: Basis
    operation_basis: Basis
    ambient_dry_bulb_c: Temperature
    required_generator_outlet_c: Temperature
    assigned_before_operation_kwh: Energy
    assignment_boundary: Literal['generator_extraction_before_single_f_op_multiplier_not_delivered_room_energy']
    operation_fraction: Fraction
    free_cooling: Literal['absent']
    heat_reuse: Literal['absent']
    source_count: int = Field(strict=True, ge=1, le=1)


class ExternalControls(Model):
    source_basis: Basis
    ownership_basis: Basis
    control_powers_kw: list[Annotated[Number, Field(ge=0, le=1e4)]] = Field(max_length=50)
    controls_operation_fraction: Fraction
    boundary: Literal['only_external_controls_not_already_in_product_EER']
    external_rejection_device: Literal['absent_internal_condenser_fans_in_product_EER']
    external_heat_rejection_distribution: Literal['absent']


class GenerationInterval(Model):
    method: Literal['CSN-EN16798-13:2022-method1-nominal-EER-air-compressor-v1']
    method_selection_basis: Basis
    system_id: str = Field(min_length=1, max_length=150)
    role: Literal['actual', 'classification', 'requirement']
    physical_input_sha256: Digest
    services_sha256: Digest
    period_id: str = Field(min_length=1, max_length=150)
    calendar: Literal['hourly_nonleap_local_standard_time_no_DST']
    hour_of_year: int = Field(strict=True, ge=1, le=8760)
    interval_seconds: Literal[3600]
    network_request_sha256: Digest
    compressor: Compressor
    operating: OperatingInterval
    auxiliary: ExternalControls


def _input(value):
    return GenerationInterval.model_validate(value.model_dump(mode='python')
        if isinstance(value, GenerationInterval) else value)


def compressor_conditions(product, ambient_c, required_outlet_c, hours):
    """Method 1, equations 4/5, 8a/9a and 14a at the supplied boundary."""
    if not product.minimum_ambient_c <= ambient_c <= product.maximum_ambient_c:
        raise ValueError('Ambient condition is outside the source-declared product validity.')
    outlet = max(required_outlet_c, product.minimum_outlet_c)
    if outlet > product.maximum_outlet_c:
        raise ValueError('Required outlet exceeds the source-declared product validity.')
    condenser = max(product.minimum_condenser_inlet_c, ambient_c)
    lift = condenser - outlet
    capacity_lift = ambient_c - outlet + product.capacity_correction_k
    nominal_lift = product.rated_condenser_inlet_c - product.rated_evaporator_outlet_c
    if lift <= 0 or capacity_lift <= 0:
        raise ValueError('Selected compressor equation has a nonpositive temperature lift; no clipping or free-cooling substitution is permitted.')
    capacity_factor = ((T0_K + outlet) / capacity_lift /
        ((T0_K + product.rated_evaporator_outlet_c) / (nominal_lift + product.capacity_correction_k)))
    return outlet, condenser, nominal_lift, product.rated_capacity_kw * hours * capacity_factor


def compressor_eer(product, outlet, condenser, nominal_lift):
    # Eq20c excludes the capacity correction used in Eq9a.
    return product.rated_eer * ((T0_K + outlet) / (condenser - outlet) /
        ((T0_K + product.rated_evaporator_outlet_c) / nominal_lift))


def calculate(value: GenerationInterval | dict):
    """Compute selected equations for source-prescribed, pre-operation heat.

    Q and E are kWh per interval. The operation fraction appears ONCE in
    both Eq15 and18. No inferred cycling or capacity controller is applied.
    """
    c = _input(value)
    p, o, a = c.compressor, c.operating, c.auxiliary
    hours = c.interval_seconds / 3600
    controls = math.fsum(a.control_powers_kw) * a.controls_operation_fraction * hours  # Eq28
    common = dict(method=METHOD, implementation_sha256=IMPLEMENTATION_SHA256, source=SOURCE,
        input_sha256=network.digest(c.model_dump(mode='json')),
        network_request_sha256=c.network_request_sha256,
        context={key:getattr(c,key) for key in ('system_id','role','physical_input_sha256',
            'services_sha256','period_id','calendar','hour_of_year','interval_seconds')},
        assigned_before_operation_kwh=o.assigned_before_operation_kwh,
        operation_fraction=o.operation_fraction, external_controls_kwh=controls,
        credited_recovered_heat_kwh=0., declared_source_facts_authenticated=False,
        full_generation_controller_accepted=False, Czech_reference_selection_verified=False,
        full_hourly_thermal_service_accepted=False, whole_PENB_accepted=False, can_issue=False)
    # An explicitly inactive generator has no operating EER or capacity to
    # extrapolate. External controls still use their independent clock Eq28.
    # Both zero assignment AND zero operation are required; do not silently
    # turn an enabled but invalid operating interval into this route.
    if o.assigned_before_operation_kwh == 0 and o.operation_fraction == 0:
        return dict(common, phase='inactive_external_controls_only',
            active_performance_evaluated=False, actual_outlet_c=None,
            actual_condenser_inlet_c=None, requested_outlet_attained=None,
            maximum_before_operation_kwh=None, eer=None, removed_heat_kwh=0.,
            compressor_electricity_kwh=0., rejected_heat_kwh=0.,
            potentially_recoverable_heat_kwh=0., total_electricity_kwh=controls,
            energy_residual_kwh=0.)
    outlet, condenser, nominal_lift, maximum = compressor_conditions(
        p, o.ambient_dry_bulb_c, o.required_generator_outlet_c, hours)
    assigned = o.assigned_before_operation_kwh
    budget = 64 * sys.float_info.epsilon * max(1., maximum, assigned)
    if assigned > maximum + budget:
        raise ValueError('Prescribed pre-operation assignment exceeds Eq9a capacity; supply an explicit valid dispatch, not a clipped silent substitute.')
    eer = compressor_eer(p,outlet,condenser,nominal_lift)
    removed = o.operation_fraction * assigned  # Eq15, one COMP, no FC/ABS
    electricity = o.operation_fraction * (assigned / eer)  # Eq18
    rejected = math.fsum([removed, electricity])  # Eq16
    result = dict(common, phase='active_performance_equations', active_performance_evaluated=True,
        actual_outlet_c=outlet, actual_condenser_inlet_c=condenser,
        requested_outlet_attained=outlet <= o.required_generator_outlet_c,
        maximum_before_operation_kwh=maximum, eer=eer,
        removed_heat_kwh=removed, compressor_electricity_kwh=electricity,
        rejected_heat_kwh=rejected, potentially_recoverable_heat_kwh=rejected,  # Eq17, no credit
        total_electricity_kwh=math.fsum([electricity, controls]),
        energy_residual_kwh=rejected-removed-electricity)
    if any(not math.isfinite(result[k]) for k in ('maximum_before_operation_kwh','eer',
            'removed_heat_kwh','compressor_electricity_kwh','rejected_heat_kwh',
            'external_controls_kwh','total_electricity_kwh')):
        raise ValueError('Cooling calculation produced a nonfinite value.')
    return result


def network_response(request: network.HourRequest | dict, value: GenerationInterval | dict):
    """Compose only this exact -9/-13 interval without bypassing either guard."""
    prepared = network.prepare(request)
    c = _input(value)
    if c.network_request_sha256 != prepared['request_sha256']:
        raise ValueError('Generation input belongs to another exact cooling-network request.')
    if any(getattr(c,key) != val for key,val in prepared['context'].items()):
        raise ValueError('Generation input belongs to another physical model, service, role or hour.')
    if c.operating.required_generator_outlet_c != prepared['generator_required_outlet_c']:
        raise ValueError('Generator temperature is not the actual network request temperature.')
    required = prepared['generator_required_heat_kwh']
    budget = 64 * sys.float_info.epsilon * max(1., required)
    if c.operating.assigned_before_operation_kwh > required + budget:
        raise ValueError('Pre-operation generation assignment exceeds the exact network request; storage or another sink is not in this branch.')
    result = calculate(c)
    if result['removed_heat_kwh'] > 0 and not result['requested_outlet_attained']:
        raise ValueError('Generator outlet is warmer than the requested network temperature; energy-only allocation cannot establish attained temperatures.')
    response = network.GeneratorResponse(**prepared['context'],
        request_sha256=prepared['request_sha256'], source_basis=c.operating.dispatch_basis,
        generation_method=METHOD,
        generator_removed_heat_kwh=result['removed_heat_kwh'],
        generator_electricity_kwh=result['compressor_electricity_kwh'],
        external_generation_auxiliary_kwh=result['external_controls_kwh'],
        electricity_boundary='generation_only_excludes_emission_and_distribution_auxiliaries',
        generation_auxiliary_boundary='external_generation_auxiliary_is_not_in_generator_electricity')
    completed = network.complete(request, response)
    return dict(generation=result, response=response.model_dump(mode='json'), network=completed,
        exact_interval_composed=True, annual_PENB_integrated=False, whole_PENB_accepted=False,
        can_issue=False)


def contract():
    return dict(method=METHOD, source=SOURCE, input=GenerationInterval.model_json_schema(),
        sequence='source-prescribed interval -> selected generation equations -> exact -9 request/response bridge',
        supported=['single electric compressor AIR_C_COND nominal EN14511 EER20c',
            'Eq9a capacity check with explicit correction and manufacturer domain',
            'explicit pre-operation heat assignment with f_op once',
            'inactive zero-assignment/zero-operation hour with external controls only'],
        unsupported=['Eq10/11 full priority dispatch','EN14825 partial-load polynomial',
            'absorption/OTHER/VRF Method2','wet/dry/hybrid external rejection',
            'heat reuse credit','annual main thermal/system calculation','Czech reference choice',
            'source document authentication','whole PENB acceptance'],
        main_integrated=False, annual_solve=False, can_issue=False)
