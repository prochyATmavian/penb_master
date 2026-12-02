"""Source-owned EN15316-2:2018 heating emission/control components.

Hourly equations16/17 change the M2 setpoint.  Equations20/22/23 then consume
TWO independently calculated M2 loads; a scalar eta on the old load is not
that method.  This module neither runs nor certifies the upstream M2 solver.
The existing accepted generation/emission-factor methods are untouched.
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

METHOD = 'CSN-EN15316-2:2018-source-owned-heating-equivalent-temperature-v1'
SOURCE_SHA256 = '6179155953d6a65a104129c36a333de0cf684ee7924fdb66c12698d141469fe3'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise ValueError('A finite numeric source operand is required.')
    return float(value)


Number = Annotated[float, BeforeValidator(_finite)]
Temperature = Annotated[Number, Field(ge=-50, le=100)]
Delta = Annotated[Number, Field(ge=-40, le=40)]
Energy = Annotated[Number, Field(ge=0)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Identifier = Annotated[str, Field(min_length=1, max_length=150)]
Role = Literal['actual', 'classification', 'requirement']


def _plain(value):
    return value.model_dump(mode='json') if hasattr(value, 'model_dump') else value


def digest(value):
    return hashlib.sha256(json.dumps(_plain(value), ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class HeatingCorrections(Model):
    source_basis: Basis
    stratification_k: Delta
    control_accuracy_k: Delta
    control_source: Literal['table_unspecified_product', 'certified_product_CA', 'source_selected_table']
    radiation_k: Delta
    hydraulic_imbalance_k: Delta
    room_automation_k: Delta
    embedded_k: Delta
    intermittent_emitter_k: Delta
    intermittent_control_k: Delta

    def hourly_increment(self):
        return math.fsum([self.stratification_k, self.control_accuracy_k,
            self.radiation_k, self.hydraulic_imbalance_k, self.room_automation_k])

    def period_increment(self):
        return math.fsum([self.hourly_increment(), self.embedded_k,
            self.intermittent_emitter_k, self.intermittent_control_k])


class Auxiliary(Model):
    id: Identifier
    source_basis: Basis
    power_w: Annotated[Number, Field(ge=0, le=1e7)]
    count: int = Field(strict=True, ge=1, le=100000)
    operation_hours: Annotated[Number, Field(ge=0, le=8760)]
    owner: Literal['emission_fan', 'inseparable_generation_and_emission_device']


def auxiliary_energy(items, *, interval_hours):
    """Eq14/15 (period), equivalent Eq28/29 for an actual one-hour run."""
    typed = [Auxiliary.model_validate(_plain(a)) for a in items]
    if len({a.id for a in typed}) != len(typed):
        raise ValueError('An auxiliary device must have exactly one owner.')
    if any(a.operation_hours > interval_hours for a in typed):
        raise ValueError('Auxiliary runtime exceeds its calculation interval.')
    return math.fsum(a.power_w*a.count*a.operation_hours/1000. for a in typed)


def stratification_high_room(height_m, gradient_k_m):
    """Eq6/18; gradient is a source/product/table input, no inferred default."""
    h, g = _finite(height_m), _finite(gradient_k_m)
    if not 4 <= h <= 50 or g < 0:
        raise ValueError('The high-room equation requires height>=4m and a nonnegative gradient.')
    return 10.*g/16.*(.5*h-1.1)


def radiant_high_room(height_m, radiant_factor, specific_output_w_m2):
    """Eq7/19 for light/dark radiant heaters, not EN14037 ceiling panels."""
    h, rf, p = map(_finite, (height_m, radiant_factor, specific_output_w_m2))
    if not 4 <= h <= 50 or not 0 < rf <= 1 or p <= 0:
        raise ValueError('Radiant Eq19 requires its declared RF, positive output and height>=4m.')
    return 10.*(.36/(rf+.2)+.354*(70./p)**.12*(10./h)**.15-.9)


def radiator_B2_values(*, room_height_m, controller, certified_product,
        mean_water_minus_reference_air_k, location, selection_basis):
    """Explicit informative B.2 choice, not an automatic Czech AnnexA choice.

    Returns only that table's contributions.  Hydraulic imbalance, radiation,
    automation and intermittent contributions retain independent source owners.
    No interpolation or product certification is inferred.
    """
    Basis.model_validate(_plain(selection_basis))
    h=_finite(room_height_m);dt=_finite(mean_water_minus_reference_air_k)
    if not 0<h<=4 or type(certified_product) is not bool:
        raise ValueError('B.2 requires height<=4m and an explicit certified/unspecified product choice.')
    controls={'no_room_control':(2.5,2.5), 'reference_room_or_one_pipe':(2.,1.8),
        'electromechanical_electronic':(1.8,1.6),'P_before_1988':(1.4,1.4),
        'P':(1.2,.7),'PI':(1.2,.7),'PI_optimized':(.9,.5)}
    stratification={60.:1.2,42.5:.7,30.:.5,20.:.4}
    locations={'inside_wall':1.3,'outside_glazing_unshielded':1.7,
        'outside_glazing_radiation_shielded':1.2,'outside_opaque_wall':.3}
    if controller not in controls or dt not in stratification or location not in locations:
        raise ValueError('This exact B.2 two-pipe/renovated-one-pipe table row is not selected.')
    return dict(table='B.2; printed38',source_norm_sha256=SOURCE_SHA256,
        selected_control_accuracy_k=controls[controller][int(certified_product)],
        selected_stratification_temperature_k=stratification[dt],
        selected_stratification_location_k=locations[location],
        stratification_k=stratification[dt]+locations[location],embedded_k=0.,
        selection_basis=_plain(selection_basis),national_table_choice_verified=False,
        other_corrections_must_be_supplied=True)


class PeriodHeating(Model):
    method: Literal['CSN-EN15316-2:2018-monthly-or-annual-heating-Eq1-15']
    source_basis: Basis
    corrections: HeatingCorrections
    initial_indoor_temperature_c: Temperature
    mean_outdoor_temperature_c: Temperature
    useful_heat_out_kwh: Energy
    interval_hours: Annotated[Number, Field(gt=0, le=8760)]
    auxiliaries: list[Auxiliary] = Field(max_length=1000)


def calculate_period(request: PeriodHeating | dict):
    r = PeriodHeating.model_validate(_plain(request))
    delta = r.corrections.period_increment()
    equivalent = r.initial_indoor_temperature_c+delta
    denominator = equivalent-r.mean_outdoor_temperature_c
    if r.useful_heat_out_kwh and denominator <= 0:
        raise ValueError('Positive heating output requires a positive Eq8 temperature difference.')
    loss = r.useful_heat_out_kwh*delta/denominator if r.useful_heat_out_kwh else 0.
    required = r.useful_heat_out_kwh+loss
    if required < 0:
        raise ValueError('Source corrections produce a negative required heating input.')
    return dict(method=r.method, source_norm_sha256=SOURCE_SHA256,
        implementation_sha256=IMPLEMENTATION_SHA256, input_sha256=digest(r),
        equivalent_indoor_temperature_c=equivalent, increment_k=delta,
        useful_heat_out_kwh=r.useful_heat_out_kwh, emission_loss_kwh=loss,
        required_emission_input_kwh=required,
        auxiliary_electricity_kwh=auxiliary_energy(r.auxiliaries, interval_hours=r.interval_hours),
        demand_factor=(required/r.useful_heat_out_kwh if r.useful_heat_out_kwh else None),
        equivalent_efficiency=(r.useful_heat_out_kwh/required if required else None),
        source_selection_and_product_accuracy_authenticated=False,
        hourly_method_used=False, whole_PENB_accepted=False, can_issue=False)


class HourlySetpointRequest(Model):
    method: Literal['CSN-EN15316-2:2018-hourly-heating-Eq16-29']
    source_basis: Basis
    zone_id: Identifier
    role: Role
    period_id: Identifier
    base_m2_input_sha256: Digest
    hours: list[Annotated[int, Field(strict=True)]] = Field(min_length=1, max_length=8760)
    original_heating_setpoint_c: list[Temperature] = Field(min_length=1, max_length=8760)
    corrections: HeatingCorrections
    nominal_useful_output_kw: Annotated[Number, Field(gt=0)]
    convective_fraction: Annotated[Number, Field(ge=0, le=1)]
    convective_fraction_basis: Basis

    @model_validator(mode='after')
    def matching_clock(self):
        if (len(self.hours) != len(self.original_heating_setpoint_c)
                or any(type(h) is not int or not 1 <= h <= 8760 for h in self.hours)
                or self.hours != list(range(self.hours[0], self.hours[0]+len(self.hours)))):
            raise ValueError('Use matching, ordered, unique standard-year hourly source slots.')
        return self


def prepare_hourly_setpoint(request: HourlySetpointRequest | dict):
    r = HourlySetpointRequest.model_validate(_plain(request))
    delta = r.corrections.hourly_increment()
    increased = [t+delta for t in r.original_heating_setpoint_c]
    if any(t < -50 or t > 100 for t in increased):
        raise ValueError('Equivalent setpoint is outside the selected temperature domain.')
    return dict(method=r.method, request_sha256=digest(r), zone_id=r.zone_id,
        role=r.role, period_id=r.period_id, base_m2_input_sha256=r.base_m2_input_sha256,
        hours=r.hours, heating_setpoint_c=increased, increment_k=delta,
        embedded_increment_is_not_added_to_hourly_setpoint=True,
        intermittent_increment_is_not_added_to_hourly_setpoint=True,
        convective_fraction=r.convective_fraction,
        nominal_useful_output_kw=r.nominal_useful_output_kw,
        requires_new_M2_calculation=True, whole_PENB_accepted=False, can_issue=False)


class ThermalLoadPort(Model):
    source_basis: Basis
    zone_id: Identifier
    role: Role
    period_id: Identifier
    hours: list[Annotated[int, Field(strict=True)]] = Field(min_length=1, max_length=8760)
    physical_input_sha256: Digest
    applied_adjustment_sha256: Digest | None
    heating_output_kwh: list[Energy] = Field(min_length=1, max_length=8760)

    @model_validator(mode='after')
    def lengths(self):
        if len(self.hours) != len(self.heating_output_kwh):
            raise ValueError('M2 output must retain its complete native hourly clock.')
        return self


def complete_hourly(request: HourlySetpointRequest | dict, original: ThermalLoadPort | dict,
        adjusted: ThermalLoadPort | dict, *, outdoor_temperature_c, auxiliaries=()):
    """Eq20/22/23; upstream must prove both current physical/M2 source books.

    ``applied_adjustment_sha256`` identifies this transformation, not an
    approval. The caller must bind it to actual M2 input bytes and result.
    Capacity shortfalls remain explicit; they cannot certify attained comfort.
    """
    r = HourlySetpointRequest.model_validate(_plain(request))
    p = prepare_hourly_setpoint(r)
    a, b = (ThermalLoadPort.model_validate(_plain(v)) for v in (original, adjusted))
    for port in (a, b):
        if any(getattr(port, k) != getattr(r, k) for k in ('zone_id', 'role', 'period_id', 'hours')):
            raise ValueError('M2 emission ports belong to different zones, roles or clocks.')
    if a.physical_input_sha256 != r.base_m2_input_sha256 or a.applied_adjustment_sha256 is not None:
        raise ValueError('Original M2 load is not the exact unadjusted source case.')
    if b.applied_adjustment_sha256 != p['request_sha256']:
        raise ValueError('Adjusted M2 response is not bound to this exact equivalent-temperature request.')
    if p['increment_k'] and b.physical_input_sha256 == a.physical_input_sha256:
        raise ValueError('A changed setpoint requires different physical M2 input bytes.')
    outdoor = [_finite(t) for t in outdoor_temperature_c]
    if len(outdoor) != len(r.hours) or any(not -50 <= t <= 50 for t in outdoor):
        raise ValueError('Every current M2 hour needs its matching exterior boundary.')
    rows=[]
    for hour, base, calculated, t, te in zip(r.hours, a.heating_output_kwh,
            b.heating_output_kwh, p['heating_setpoint_c'], outdoor):
        useful = min(calculated, r.nominal_useful_output_kw)  # exactly1h
        if useful and r.corrections.embedded_k and t <= te:
            raise ValueError('Embedded heating Eq20 requires a positive temperature denominator.')
        embedded = useful*r.corrections.embedded_k/(t-te) if useful and r.corrections.embedded_k else 0.
        required = useful+embedded
        if required < 0:raise ValueError('Embedded source correction produces negative required heat.')
        rows.append(dict(hour_of_year=hour, original_M2_output_kwh=base,
            adjusted_M2_output_kwh=calculated, useful_adjusted_output_kwh=useful,
            capacity_shortfall_kwh=calculated-useful, embedded_loss_kwh=embedded,
            emission_loss_kwh=useful-base+embedded, required_emission_input_kwh=required))
    total={key:math.fsum(row[key] for row in rows) for key in rows[0] if key.endswith('_kwh')}
    return dict(method=r.method, source_norm_sha256=SOURCE_SHA256,
        implementation_sha256=IMPLEMENTATION_SHA256, input_sha256=digest(r),
        source_port_sha256=dict(original=digest(a), adjusted=digest(b)),
        adjustment=p, hourly=rows, totals=total,
        auxiliary_electricity_kwh=auxiliary_energy(auxiliaries, interval_hours=len(rows)),
        demand_factor=(total['required_emission_input_kwh']/total['original_M2_output_kwh']
            if total['original_M2_output_kwh'] else None),
        upstream_M2_source_and_attained_temperature_acceptance_required=True,
        whole_PENB_accepted=False, can_issue=False)


def contract():
    return dict(method=METHOD, source_norm_sha256=SOURCE_SHA256,
        supported=['Heating equivalent-temperature Eq1a-8/9a/10-15',
            'Hourly heating Eq16-29 with independently bound original/adjusted M2 ports',
            'High-room Eq6/7 and18/19 with sourced product gradient/RF',
            'Explicit auxiliary device ownership and actual operating hours'],
        unsupported=['Automatic national AnnexA/B table choice or product authentication',
            'Cooling sign/national selection convention', 'Full upstream M2 solver validation',
            'Whole PENB acceptance or automatic replacement of existing eta_em'],
        hourly_temperature_request=HourlySetpointRequest.model_json_schema(),
        period_input=PeriodHeating.model_json_schema(), can_issue=False)
