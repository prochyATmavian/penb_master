"""Monthly fan electricity from documented operating points.

ČSN EN 16798-5-1:2020 §6.4.3.3.1, Eq72–73, and ČSN 73 0331-1:2020
A.4.2, EqA.45. SFP is per fan. A source curve describes the actual electrical
input per transported volume, including its control. No vendor default curve
is inferred. Operating hours belong to the points, not to the mean airflow.
"""
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_ahu_fan_products import Curve, value as curve_value
from .penb_normative import Basis


Positive = Annotated[float, Field(strict=True, gt=0, le=1e9)]
Fraction = Annotated[float, Field(strict=True, gt=0, le=1)]


class InstalledPower(Model):
    method: Literal['per_fan_nominal_electrical_power']
    source_basis: Basis
    electrical_power_w: Positive

    def nominal_power_w(self, flow_m3_h):
        return self.electrical_power_w


class PressurePower(Model):
    method: Literal['per_fan_pressure_and_efficiencies']
    source_basis: Basis
    pressure_difference_pa: Positive
    motor_efficiency: Fraction
    aerodynamic_efficiency: Fraction
    transmission_efficiency: Fraction
    control_efficiency: Fraction

    def nominal_power_w(self, flow_m3_h):
        efficiency = math.prod((self.motor_efficiency, self.aerodynamic_efficiency,
                                self.transmission_efficiency, self.control_efficiency))
        return flow_m3_h * self.pressure_difference_pa / (3600 * efficiency)


Power = Annotated[InstalledPower | PressurePower, Field(discriminator='method')]


class OperatingPoint(Model):
    flow_m3_h: Annotated[float, Field(strict=True, ge=0, le=1e9)]
    hours: Annotated[float, Field(strict=True, gt=0, le=744)]


class Design(Model):
    method: Literal['source_monthly_fan_operating_points']
    source_basis: Basis
    nominal_flow_m3_h: Positive
    power: Power
    sfp_relative_curve: Curve | None = Field(default=None, exclude_if=lambda value: value is None)
    constant_sfp_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    monthly_operating_points: list[list[OperatingPoint]] = Field(min_length=12, max_length=12)
    auxiliary_electricity_kwh: list[Annotated[float, Field(strict=True, ge=0, le=1e10)]] = Field(
        min_length=12, max_length=12,
        description='Separate electricity of the whole unit, including standby, excluding fan input.')
    thermal_boundary: Literal['heat_already_in_declared_thermal_inputs_or_not_recoverable']

    @model_validator(mode='after')
    def declared_performance(self):
        if (self.sfp_relative_curve is None) == (self.constant_sfp_basis is None):
            raise ValueError('Doložte právě jednu výrobkovou křivku SFP nebo konstantní SFP.')
        for points in self.monthly_operating_points:
            if len(points) > 100:
                raise ValueError('Jeden měsíc může obsahovat nejvýše 100 provozních bodů ventilátoru.')
            for point in points:
                if point.flow_m3_h > self.nominal_flow_m3_h:
                    raise ValueError('Provozní průtok překračuje jmenovitý průtok ventilátoru.')
                if point.flow_m3_h and self.sfp_relative_curve is not None:
                    curve_value(self.sfp_relative_curve, point.flow_m3_h / self.nominal_flow_m3_h)
        self.nominal_sfp_ws_m3()
        return self

    def nominal_sfp_ws_m3(self):
        sfp = self.power.nominal_power_w(self.nominal_flow_m3_h) * 3600 / self.nominal_flow_m3_h
        if not math.isfinite(sfp) or not 0 < sfp <= 1e5:
            raise ValueError('Odvozený měrný příkon ventilátoru je mimo podporovaný rozsah.')
        return sfp

    def source_hashes(self):
        sources = [self.source_basis, self.power.source_basis]
        if self.constant_sfp_basis is not None:
            sources.append(self.constant_sfp_basis)
        if self.sfp_relative_curve is not None:
            sources.append(self.sfp_relative_curve.source_basis)
        return {source.sha256 for source in sources}

    def monthly_ledger(self, mean_flows, calendar_hours, fan_count):
        sfp = self.nominal_sfp_ws_m3()
        rows = []
        for month, (points, mean_flow, hours, auxiliary) in enumerate(zip(
                self.monthly_operating_points, mean_flows, calendar_hours,
                self.auxiliary_electricity_kwh, strict=True), 1):
            operating_hours = math.fsum(point.hours for point in points)
            volume = math.fsum(point.flow_m3_h * point.hours for point in points)
            if operating_hours > hours + 1e-8:
                raise ValueError(f'Provozní doby ventilátoru překračují délku měsíce {month}.')
            if not math.isclose(volume, mean_flow * hours, rel_tol=1e-10, abs_tol=1e-7):
                raise ValueError(f'Objem ventilátoru neodpovídá průměrnému mechanickému průtoku v měsíci {month}.')
            book = []
            for point in points:
                ratio = point.flow_m3_h / self.nominal_flow_m3_h
                factor = (curve_value(self.sfp_relative_curve, ratio)
                          if point.flow_m3_h and self.sfp_relative_curve is not None else 1.)
                energy = fan_count * sfp * factor * point.flow_m3_h * point.hours / 3.6e6
                book.append(dict(flow_m3_h=point.flow_m3_h, hours=point.hours,
                    flow_ratio=ratio, relative_sfp=factor, fan_electricity_kwh=energy))
            fan_energy = math.fsum(point['fan_electricity_kwh'] for point in book)
            rows.append(dict(month=month, fan_electricity_kwh=fan_energy,
                auxiliary_electricity_kwh=auxiliary, actual_kwh=fan_energy + auxiliary,
                operating_hours=operating_hours, transported_volume_per_fan_m3=volume,
                mean_flow_m3_h=mean_flow, operating_points=book))
        return rows
