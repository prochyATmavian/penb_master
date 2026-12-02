"""EN16798-15 selected cyclic monthly/annual cold-storage energy ports.

The period starts and ends in the SAME sourced thermal/phase state. Thus the
Eq31 storage-change term is exactly zero, not a guessed stateful dispatch.
Constant temperatures/heat-loss coefficients and actual pump runtimes are
explicit source inputs. Ice/PCM phase evolution, hourly charging control,
cyclic-state convergence and recovered-room heat are deliberately separate.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

METHOD = 'EN16798-15:2022-cyclic-monthly-annual-energy-ports-v1'
SOURCE_SHA256 = '1540746be29024d7edcef282cb6498590c6635cfef7439d4e7f447c3c2ca5688'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Nonnegative = Annotated[float, Field(strict=True, ge=0, le=1e12)]
Temperature = Annotated[float, Field(strict=True, ge=-60, le=100)]


class ConstantLossPort(Model):
    id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    conductance_w_k: Nonnegative
    cold_side_temperature_c: Temperature


class Pump(Model):
    id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    electricity_boundary: Literal['separate_storage_pump_not_already_in_generation_or_distribution']
    electric_power_kw: Nonnegative
    operating_hours: Nonnegative


class Case(Model):
    method: Literal['EN16798-15:2022-cyclic-monthly-annual-energy-ports-v1']
    id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    periodic_state_basis: Basis
    constant_phase_and_temperature_basis: Basis
    period: Literal['month', 'year']
    days: int = Field(strict=True, ge=1, le=366)
    terminal_condition: Literal['same_temperature_phase_and_stored_energy_as_initial']
    thermal_delivery_boundary: Literal['positive_heat_removed_from_distribution_by_storage']
    delivered_cooling_kwh: Nonnegative
    stored_cooling_capacity_kwh: Annotated[float, Field(strict=True, gt=0, le=1e12)]
    initial_stored_cooling_kwh: Annotated[float, Field(strict=True, gt=0, le=1e12)]
    ambient_temperature_c: Temperature
    tank: ConstantLossPort
    generation_loop: ConstantLossPort
    distribution_loop: ConstantLossPort
    generation_pump: Pump
    distribution_pump: Pump
    location: Literal['outside_assessed_thermal_zones_no_recoverable_room_heat']

    @model_validator(mode='after')
    def topology(self):
        if self.period == 'month' and self.days not in (28, 29, 30, 31):
            raise ValueError('A selected monthly period needs28,29,30 or31 days.')
        if self.period == 'year' and self.days not in (365, 366):
            raise ValueError('A selected annual period needs365 or366 days.')
        if not self.initial_stored_cooling_kwh < self.stored_cooling_capacity_kwh:
            raise ValueError('The selected interior cyclic state requires0<E_initial<E_capacity; no empty/full-state clamp is inferred.')
        if any(p.operating_hours > self.days * 24 for p in (self.generation_pump, self.distribution_pump)):
            raise ValueError('Pump runtime cannot exceed the selected period.')
        ids = [p.id for p in (self.tank, self.generation_loop, self.distribution_loop, self.generation_pump, self.distribution_pump)]
        if len(ids) != len(set(ids)):
            raise ValueError('One physical loss or auxiliary port may be counted only once.')
        return self


def calculate(case: Case | dict):
    c = Case.model_validate(case)
    duration = c.days * 24
    losses = {}
    for name, port, equation in [('tank', c.tank, 35), ('generation_loop', c.generation_loop, 33),
                                  ('distribution_loop', c.distribution_loop, 34)]:
        # Positive heat gain burdens cooling; negative ambient heat exchange
        # is preserved. W/K*Kelvin*hours is Wh, hence explicit /1000.
        value = port.conductance_w_k * (c.ambient_temperature_c - port.cold_side_temperature_c) * duration / 1000
        losses[name] = dict(id=port.id, equation=equation, heat_gain_to_cold_side_kwh=value,
                            conductance_w_k=port.conductance_w_k, temperature_difference_k=c.ambient_temperature_c-port.cold_side_temperature_c,
                            source_basis=port.source_basis.model_dump(mode='json'))
    heat_gain = math.fsum(v['heat_gain_to_cold_side_kwh'] for v in losses.values())
    generation = math.fsum([c.delivered_cooling_kwh, heat_gain])
    if generation < 0:
        raise ValueError('Negative required generator extraction needs a separately selected free-cooling/heat-rejection controller; it is not clipped.')
    auxiliary = {}
    for name, pump in [('generation_pump', c.generation_pump), ('distribution_pump', c.distribution_pump)]:
        # Both literal monthly electricity expressions are W=t*P. Their
        # inconsistent in/out subscripts do not establish pump ownership;
        # physical owner and independently sourced runtime are typed above.
        auxiliary[name] = dict(id=pump.id, equations=[37, 39], physical_pump_owner=name,
            electricity_kwh=pump.electric_power_kw*pump.operating_hours,
            electric_power_kw=pump.electric_power_kw, operating_hours=pump.operating_hours,
            source_basis=pump.source_basis.model_dump(mode='json'))
    electricity = math.fsum(v['electricity_kwh'] for v in auxiliary.values())
    return dict(method=METHOD, implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        duration_hours=duration, delivered_cooling_kwh=c.delivered_cooling_kwh,
        required_generator_extraction_kwh=generation,
        signed_environmental_heat_gain_kwh=heat_gain,
        stored_cooling_energy_change_kwh=0.,
        initial_stored_cooling_kwh=c.initial_stored_cooling_kwh,
        terminal_stored_cooling_kwh=c.initial_stored_cooling_kwh,
        generation_electricity_calculated=False,
        separate_pump_electricity_kwh=electricity, loss_ports=losses, pump_ports=auxiliary,
        energy_balance_error_kwh=math.fsum([generation, -c.delivered_cooling_kwh, -heat_gain]),
        terminal_condition=c.terminal_condition,
        room_heat_transfer_kwh=0., no_room_recovery_selected=True,
        source_basis=c.source_basis.model_dump(mode='json'),
        assumptions=['Same thermal and phase state at both boundaries is a supplied constraint, not a solved cyclic state.',
                     'Constant phase/temperature and heat-loss coefficients are source-prescribed; no hourly availability, capacity or control is established.',
                     'Pump runtime is source-prescribed; uncertain Eq36/38 flow/energy naming is not silently reinterpreted.',
                     'Positive generator extraction is a thermal port for EN16798-13; it is not compressor electricity or an EER.'],
        whole_storage_method_accepted=False, whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)


def contract():
    return dict(method=METHOD, source_standard='ČSN EN16798-15:2022', source_sha256=SOURCE_SHA256,
        scope='Selected constant-condition cyclic month/year Eq31(delta0), Eq33–35 loss ports and Eq37/39/40 actual pump runtime accounting.',
        source_locators=['6.6.1–6.6.4.1 p23', '6.6.4.2 Eq31–35 p24', '6.6.4.3 Eq37/39/40 p24'],
        unit_conversion='Conductance enteredW/K; all thermal energieskWh; W*K*h convertedby/1000. PumpkW*h alreadykWh.',
        source_issues=['Hourly Eq10 p20 contains two different expressions; CzechNP2 identifies the second expression as probably redundant.',
                       'The nonzero Eq31/32 storage-change and ice/PCM phase signs are not inferred by this delta0 component.',
                       'No assertion that monthly Eq36/38 flow and energy labels supply an unambiguous runtime predictor.',
                       'No negative room-recovery sign is guessed from ambiguous source losses; external placement is the selected scope.'],
        unsupported=['Ice/PCM phase mass or temperature evolution', 'Hourly charging/discharging or load-prediction controller',
                     'Generation capacity/charging-availability and terminal-state convergence', 'Stratification, freezing/hysteresis and charge/discharge priority',
                     'Heat recovery into assessed rooms', 'Automatic main ENB end-use/reference method acceptance',
                     'Direct nativeDEK/Energie storage input mapping'],
        input_schema=Case.model_json_schema(), whole_storage_method_accepted=False,
        whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)


# Separate extension entry points: do not retarget the original Case/calculate
# or label the original cyclic monthly/yearly method a full hourly controller.
from .penb_cooling_storage_state import (Product, Trajectory, LossRequest, PumpRequest,
    product_parameters, calculate_state_trajectory, calculate_interval_losses,
    calculate_pump, state_contract)
