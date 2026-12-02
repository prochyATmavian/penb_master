"""Selected PV methods 4/5/6 from supplied ČSN EN 15316-4-3:2019.

Net electricity production only: no electrical storage, PVT, extra inverter
clipping or additional module-temperature model. Explicit irradiation is an
interval energy, not mean irradiance. ISO 52000 owns subsequent allocation.
No source PDF, photographs or national defaults are distributed here.
"""
import hashlib
import math
from numbers import Real
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import BeforeValidator, Field, model_validator
from .models import Model
from .penb_normative import Basis

SOURCE_SHA256 = 'a09ee3ea954fbb99c0cf8c73b6df1a0674d3cd1679b9e072718116a31d653f84'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _number(value):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real):
        raise ValueError('FVE vyžaduje skutečné konečné číslo, nikoli text nebo logickou hodnotu.')
    if not math.isfinite(float(value)):
        raise ValueError('FVE vyžaduje konečné číslo.')
    return float(value)


Number = Annotated[float, BeforeValidator(_number)]


class PeakPower(Model):
    source_basis: Basis
    peak_power_kw: Number | None = Field(default=None, gt=0, le=1e5)
    net_area_m2: Number | None = Field(default=None, ge=1, le=1e7)
    peak_power_coefficient_kw_m2: Number | None = Field(default=None, gt=0, le=1)

    @model_validator(mode='after')
    def one_power_basis(self):
        area = self.net_area_m2 is not None or self.peak_power_coefficient_kw_m2 is not None
        if self.peak_power_kw is not None:
            if area:
                raise ValueError('Zadejte buď doložený špičkový výkon STC, nebo čistou plochu a Kpk, nikoli obojí.')
        elif self.net_area_m2 is None or self.peak_power_coefficient_kw_m2 is None:
            raise ValueError('Pro odvození výkonu chybí čistá plocha nebo doložené Kpk; materiál panelu není přesný výkon.')
        return self

    def resolved(self):
        return self.peak_power_kw if self.peak_power_kw is not None else self.net_area_m2 * self.peak_power_coefficient_kw_m2


class Performance(Model):
    method: Literal['declared', 'annex_c4', 'hourly_free_rear']
    source_basis: Basis
    mounting: Literal['free_rear', 'non_ventilated', 'moderately_ventilated', 'strongly_ventilated']
    factor: Number | None = Field(default=None, ge=.70, le=1)

    @model_validator(mode='after')
    def explicit_selection(self):
        if self.method == 'declared':
            if self.factor is None:
                raise ValueError('Doložený činitel výkonnosti musí být zadán výslovně.')
        elif self.factor is not None:
            raise ValueError('Při normovém výběru činitele nezadávejte současně jinou hodnotu.')
        if self.method == 'hourly_free_rear' and self.mounting != 'free_rear':
            raise ValueError('Činitel1 podle6.2.4.7.2 vyžaduje neintegrované panely s volnou zadní plochou.')
        if self.method == 'annex_c4' and self.mounting == 'free_rear':
            raise ValueError('Volná zadní plocha není řádkem informativní tabulkyC.4.')
        return self

    def resolved(self):
        if self.method == 'declared':
            return self.factor
        if self.method == 'hourly_free_rear':
            return 1.
        return {'non_ventilated': .70, 'moderately_ventilated': .75, 'strongly_ventilated': .80}[self.mounting]


class PVProduction(Model):
    method: Literal['annual', 'monthly', 'hourly']
    source_basis: Basis
    peak_power: PeakPower
    performance: Performance
    azimuth_deg: Number = Field(ge=0, le=360)
    tilt_deg: Number = Field(ge=0, le=90)
    shading: Literal['already_included', 'documented_absent']
    irradiation_kwh_m2: list[Number] | None = Field(default=None, min_length=1, max_length=8760)
    horizontal_irradiation_kwh_m2: list[Number] | None = Field(default=None, min_length=1, max_length=12)
    tilt_factor: Number | list[Number] | None = None

    @model_validator(mode='after')
    def temporal_and_radiation_basis(self):
        plane = self.irradiation_kwh_m2 is not None
        horizontal = self.horizontal_irradiation_kwh_m2 is not None
        if plane == horizontal:
            raise ValueError('Zadejte právě jednu řadu dávky záření: v rovině panelů, nebo vodorovnou s činitelem sklonu.')
        if plane and self.tilt_factor is not None:
            raise ValueError('Záření v rovině panelů již nesmí dostat druhý přepočet sklonu a orientace.')
        if horizontal and (self.tilt_factor is None or self.method == 'hourly'):
            raise ValueError('Roční/měsíční vodorovné dávky vyžadují doložené ftilt; hodinová metoda vyžaduje výstup solárního modulu v rovině panelů.')
        values = self.irradiation_kwh_m2 if plane else self.horizontal_irradiation_kwh_m2
        n = len(values)
        if (self.method == 'annual' and n != 1) or (self.method == 'monthly' and n != 12):
            raise ValueError('Roční metoda má jeden rok, měsíční dvanáct po sobě jdoucích měsíců; roční energii nelze uměle rozdělit do hodin.')
        if any(v < 0 for v in values):
            raise ValueError('Dávky záření nesmějí být záporné.')
        if self.tilt_factor is not None:
            factors = self.tilt_factor if isinstance(self.tilt_factor, list) else [self.tilt_factor] * n
            if len(factors) != n or any(v < 0 for v in factors):
                raise ValueError('Činitelé sklonu vyžadují stejnou časovou osu a nezáporné hodnoty.')
        if self.performance.method == 'hourly_free_rear' and self.method != 'hourly':
            raise ValueError('Výslovný činitel volné zadní plochy1 patří metodě6; nelze jej automaticky přenést do metod4/5.')
        if self.method == 'hourly':
            if self.performance.mounting == 'free_rear' and self.performance.method != 'hourly_free_rear':
                raise ValueError('Hodinová metoda pro neintegrované panely s volnou zadní plochou používá výslovný normový činitel1.')
            k = self.peak_power.peak_power_coefficient_kw_m2
            if k is not None and not .04 <= k <= .25:
                raise ValueError('Kpk hodinové metody je mimo deklarovaný rozsah tabulky28, 0.04–0.25kW/m².')
        return self


class HourlyProductionSpec(Model):
    """Opt-in actual-building production; the calculation supplies one-hour POA irradiation."""
    method: Literal['EN15316-4-3:2019-method6']
    source_basis: Basis
    peak_power: PeakPower
    performance: Performance
    shading: Literal['documented_absent'] = Field(
        description='This building adapter supplies the unshaded PV plane; only source-backed absence of PV obstacles is supported. The standalone component also accepts already-shaded plane irradiation.')


class ArrayHourlyProductionSpec(HourlyProductionSpec):
    """Solar input in each installed plane includes its explicit retained fraction."""
    shading: Literal['already_included']


def source_review():
    return dict(standard='ČSN EN 15316-4-3:2019', catalogue_number='508725',
        adopted_document='EN 15316-4-3:2017', source_sha256=SOURCE_SHA256,
        selected_clauses_read=True, full_text_read=False,
        clauses=['1', '6.2.2 equations62–64', '6.2.3 equations65–67', '6.2.4 equations68–69', 'C.4', 'D.2'],
        scope='Net PV generation methods4/5/6 without electrical storage or PVT.',
        full_method_verified=False, whole_PENB_accepted=False, can_issue=False)


def calculate(c: PVProduction):
    values = c.irradiation_kwh_m2
    if values is None:
        values = np.asarray(c.horizontal_irradiation_kwh_m2) * np.asarray(c.tilt_factor)
    plane = np.asarray(values, dtype=float)
    power = c.peak_power.resolved()
    performance = c.performance.resolved()
    production = plane * power * performance  # Iref = 1kW/m²; input is already kWh/m².
    if not np.isfinite(production).all() or not math.isfinite(math.fsum(production)):
        raise ValueError('Výroba FVE překročila konečný číselný rozsah.')
    zero = [0.] * len(production)
    return dict(method=c.method, equation={'annual': 62, 'monthly': 65, 'hourly': 68}[c.method],
        intervals=len(production), full8760hour_year=c.method == 'hourly' and len(production) == 8760,
        resolved_peak_power_kw=power, resolved_performance_factor=performance,
        period_total_kwh=math.fsum(production),
        series=dict(production_kwh=production.tolist(), plane_irradiation_kwh_m2=plane.tolist(),
            source_input_kwh=zero, thermal_gain_kwh=zero, auxiliary_kwh=zero,
            thermal_loss_kwh=zero, recoverable_thermal_loss_kwh=zero),
        input=c.model_dump(mode='json'), source_review=source_review(),
        implementation_sha256=IMPLEMENTATION_SHA256,
        irradiation_is_interval_energy=True, extra_inverter_clip_applied=False,
        additional_temperature_correction_applied=False, electrical_storage_model_used=False,
        primary_energy_calculated=False, export_eligibility_verified=False, can_issue=False)


def contract():
    return dict(component=PVProduction.model_json_schema(), hourly_building=HourlyProductionSpec.model_json_schema(),
        source_review=source_review(), endpoint='/api/penb/photovoltaic/production',
        building_configuration_field='pv.normative_production',
        production_only=True, no_implicit_national_defaults=True,
        irradiation_unit='kWh/m² per specified interval',
        hourly_mean_irradiance_conversion='mean W/m² ×1h /1000; performed once in the building adapter',
        unsupported=['electrical storage', 'PVT', 'solar thermal methods1–3', 'legal export benefit acceptance'])
