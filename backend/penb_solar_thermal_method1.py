"""Tested DHW systems, ČSN EN 15316-4-3:2019 §6.1.1, equations (1)–(13)."""
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_solar_thermal15316 import Fraction, HOURS, Nonnegative, Temperature

METHOD = 'CSN-EN15316-4-3:2019-method1-tested-dhw-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class TestPoint(Model):
    dhw_need_kwh: Nonnegative
    solar_auxiliary_kwh: Nonnegative
    solar_output_kwh: Nonnegative | None = None
    backup_output_kwh: Nonnegative | None = None


class Period(Model):
    month: Annotated[int, Field(strict=True, ge=1, le=12)] | None = None
    mean_s45_irradiance_w_m2: Annotated[Number, Field(ge=0, le=1200)]
    outdoor_temperature_c: Annotated[Number, Field(ge=-20, le=30)]
    dhw_need_kwh: Nonnegative
    heating_need_kwh: Nonnegative
    nominal_backup_auxiliary_kwh: Nonnegative
    nominal_backup_losses_kwh: Nonnegative

    @property
    def hours(self):
        return sum(HOURS) if self.month is None else HOURS[self.month - 1]


class Request(Model):
    method: Literal['CSN-EN15316-4-3:2019-method1-tested-dhw-v1']
    source_basis: Basis
    climate_basis: Basis
    test_basis: Basis = Field(description='EN 12976-2 nebo EN 12977-2, dva roční zkušební body pro použitelné klimatické podmínky.')
    system_basis: Basis = Field(description='Podklad k návrhovým údajům, včetně korekce orientace a stínění.')
    layout: Literal['SER', 'PAR']
    collector_orientation_shading_factor: Nonnegative
    recovery_fraction: Fraction
    backup_pipe_loss_factor: Nonnegative
    hot_water_temperature_c: Temperature
    storage_location: Literal['HS', 'NHS', 'OUTSIDE']
    heated_room_temperature_c: Temperature | None = None
    test_points: tuple[TestPoint, TestPoint]
    periods: list[Period] = Field(min_length=1, max_length=12)

    @model_validator(mode='after')
    def boundary(self):
        if [p.month for p in self.periods] not in ([None], list(range(1, 13))):
            raise ValueError('Zadejte jeden roční krok nebo dvanáct měsíců od ledna do prosince.')
        if not any(p.mean_s45_irradiance_w_m2 for p in self.periods):
            raise ValueError('Rovnice (2) vyžaduje kladné roční referenční ozáření S45.')
        if self.storage_location != 'OUTSIDE' and self.heated_room_temperature_c is None:
            raise ValueError('Vnitřní zásobník vyžaduje doloženou teplotu vytápěného prostoru.')
        for point in self.test_points:
            selected, other = (
                (point.solar_output_kwh, point.backup_output_kwh) if self.layout == 'SER'
                else (point.backup_output_kwh, point.solar_output_kwh)
            )
            if selected is None or selected > point.dhw_need_kwh or other is not None:
                raise ValueError('Každý zkušební bod vyžaduje pouze odpovídající tepelný výstup SER nebo PAR v rozsahu potřeby TV.')
        lower, upper = self.test_points
        demand = math.fsum(p.dhw_need_kwh for p in self.periods)
        if not lower.dhw_need_kwh < upper.dhw_need_kwh or not lower.dhw_need_kwh <= demand <= upper.dhw_need_kwh:
            raise ValueError('Dva vzestupně zadané zkušební body musí obepínat roční potřebu TV podle rovnice (3).')
        return self


def _period_output(request, period, annual_reference_wh_m2, annual_solar, annual_auxiliary):
    irradiance = period.mean_s45_irradiance_w_m2 * request.collector_orientation_shading_factor
    factor = irradiance * period.hours / annual_reference_wh_m2
    need = period.dhw_need_kwh
    solar = factor * annual_solar
    if solar > need:
        if not math.isclose(solar, need, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError(f'Rovnice (4)/(5) vrací zápornou zálohu v období {period.month or "rok"}. Doložte použitelné zkušební a provozní vstupy.')
        solar = need
    backup = need - solar
    fraction = solar / need if need else 0.0

    ambient = period.outdoor_temperature_c
    if request.storage_location == 'HS':
        ambient = request.heated_room_temperature_c
    elif request.storage_location == 'NHS':
        ambient = (ambient + request.heated_room_temperature_c) / 2
    storage_exchange = ((request.hot_water_temperature_c - ambient)
                        * (0.37 + 2.06 * (need / period.hours)**0.4) * period.hours / 1000)
    solar_storage_loss = max(0.0, storage_exchange * fraction)
    backup_storage_loss = storage_exchange if request.layout == 'PAR' else 0.0
    backup_pipe_loss = request.backup_pipe_loss_factor * backup
    recoverable = (request.recovery_fraction * (solar_storage_loss + backup_storage_loss + backup_pipe_loss)
                   if period.heating_need_kwh else 0.0)
    return dict(month=period.month, hours=period.hours, collector_irradiance_w_m2=irradiance,
        distribution_factor=factor, storage_ambient_temperature_c=ambient,
        dhw_need_kwh=need, solar_output_kwh=solar, backup_output_kwh=backup,
        distribution_output_kwh=need, solar_fraction=fraction,
        solar_auxiliary_kwh=factor * annual_auxiliary,
        solar_storage_loss_kwh=solar_storage_loss, backup_storage_loss_kwh=backup_storage_loss,
        backup_pipe_loss_kwh=backup_pipe_loss, recoverable_loss_kwh=recoverable,
        backup_auxiliary_kwh=period.nominal_backup_auxiliary_kwh * (1 - fraction),
        backup_losses_kwh=period.nominal_backup_losses_kwh * (1 - fraction if fraction >= 0.8 else 1))


def calculate(request: Request | dict):
    request = Request.model_validate(request)
    lower, upper = request.test_points
    annual_demand = math.fsum(p.dhw_need_kwh for p in request.periods)
    interpolation = (annual_demand - lower.dhw_need_kwh) / (upper.dhw_need_kwh - lower.dhw_need_kwh)
    field = 'solar_output_kwh' if request.layout == 'SER' else 'backup_output_kwh'
    lower_heat, upper_heat = getattr(lower, field), getattr(upper, field)
    tested_output = lower_heat + interpolation * (upper_heat - lower_heat)
    annual_solar = tested_output if request.layout == 'SER' else annual_demand - tested_output
    annual_auxiliary = lower.solar_auxiliary_kwh + interpolation * (upper.solar_auxiliary_kwh - lower.solar_auxiliary_kwh)
    reference_wh_m2 = math.fsum(p.mean_s45_irradiance_w_m2 * p.hours for p in request.periods)
    periods = [_period_output(request, period, reference_wh_m2, annual_solar, annual_auxiliary)
               for period in request.periods]
    annual = {key: math.fsum(period[key] for period in periods) for key in periods[0] if key.endswith('_kwh')}
    annual['solar_fraction'] = annual['solar_output_kwh'] / annual_demand if annual_demand else 0.0
    return dict(method=METHOD, layout=request.layout, resolution='annual' if len(periods) == 1 else 'monthly',
        implementation_sha256=IMPLEMENTATION_SHA256, source_input=request.model_dump(mode='json'),
        interpolation_fraction=interpolation, interpolated_annual_solar_output_kwh=annual_solar,
        interpolated_annual_solar_auxiliary_kwh=annual_auxiliary,
        annual_s45_irradiation_kwh_m2=reference_wh_m2 / 1000, periods=periods, annual=annual,
        whole_PENB_accepted=False, can_issue=False)


def contract():
    return dict(method=METHOD, request_schema=Request.model_json_schema(),
        endpoint='/api/penb/solar-thermal/method1', component_implemented=True,
        source_scope='ČSN EN 15316-4-3:2019 §6.1.1, Eq1–13, TV, SER/PAR, roční/měsíční krok',
        main_assessment_integration=False, hourly_method=False, whole_PENB_accepted=False, can_issue=False)
