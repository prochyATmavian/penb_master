"""Reviewed ISO 52016 monthly heating with explicit, varying boundaries.

ČAS 508210, pp98,100,108–110,115–116, read online 2026-10-21.
The older EPB spreadsheet reproduction remains a separate method. A ground
coupling in the energy balance is NOT the seasonal adjusted coupling in tau.
No inferred seasons, vendor output operands, or whole-PENB acceptance here.
"""
import hashlib
import math
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, model_validator
from .models import Model
from .penb_normative import Basis, Plane, ClimateMonth, CZ_NREN, gain_utilization, ventilation
from .penb_energy_carriers import InputCarrier
from .penb_lighting_basis import ReferenceLightingBasis, require_new_building_route
from .penb_requirements import Route as RequirementRoute
from . import penb_monthly_services, penb_shared_supply, penb_solar_thermal15316, penb_solar_thermal_method1
from .penb_monthly_fans import Design as MonthlyFanDesign
from . import penb_monthly_boundaries

VERSION = 'iso52016-reviewed-monthly-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
REFERENCE_FAN_MONTHLY = (1500., .7)


class InternalGainSources(Model):
    source_basis: Basis
    people_w: float = Field(ge=0, le=1e8)
    lighting_and_equipment_w: float = Field(ge=0, le=1e8)


class NaturalVentilation(Model):
    source_basis: Basis
    incremental_outdoor_flow_m3_h: float = Field(gt=0, le=1e7)


class OperatingMonth(Model):
    month: int = Field(ge=1, le=12)
    internal_gains_w: float = Field(ge=0, le=1e8)
    internal_gain_sources: InternalGainSources | None = Field(default=None, exclude_if=lambda value: value is None)
    mechanical_flow_m3_h: float = Field(ge=0, le=1e7)
    infiltration_flow_m3_h: float = Field(ge=0, le=1e7)
    natural_ventilation: NaturalVentilation | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description='Doložený efektivní přírůstek venkovního průtoku nad mechanické větrání a infiltraci.')
    heat_recovery_efficiency: float = Field(ge=0, le=1)


    @model_validator(mode='after')
    def reconcile_internal_sources(self):
        sources = self.internal_gain_sources
        if sources is not None and not math.isclose(
            math.fsum((sources.people_w, sources.lighting_and_equipment_w)),
            self.internal_gains_w, rel_tol=1e-12, abs_tol=1e-8):
            raise ValueError('Zisky osob a osvětlení s vybavením musí odpovídat souhrnným vnitřním ziskům.')
        return self


class Ground(Model):
    source_basis: Basis
    method: Literal['steady_coupling_annual_outdoor_temperature']
    # Coupling must already include a declared, once-only allocation of any
    # ground junctions. Exterior bridges belong in outdoor_bridges_w_k.
    coupling_w_k: float = Field(gt=0, le=1e8)
    annual_outdoor_temperature_c: float = Field(ge=-80, le=60)
    seasonal_adjusted_coupling_w_k: float = Field(gt=0, le=1e8)
    seasonal_adjustment_basis: Basis


class MonthlyFans(Model):
    source_basis: Basis
    flow_boundary: Literal['each_fan_moves_the_declared_mean_mechanical_flow']
    count: int = Field(strict=True, ge=1, le=20)
    specific_power_ws_m3: float = Field(strict=True, gt=0, le=1e5)
    control_factor: float = Field(strict=True, gt=0, le=1)
    operating_design: MonthlyFanDesign | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='before')
    @classmethod
    def derived_sfp(cls, raw):
        if isinstance(raw, dict) and raw.get('operating_design') is not None and 'specific_power_ws_m3' not in raw:
            design = MonthlyFanDesign.model_validate(raw['operating_design'])
            return dict(raw, specific_power_ws_m3=design.nominal_sfp_ws_m3())
        return raw

    @model_validator(mode='after')
    def source_design(self):
        if self.operating_design is not None:
            if self.control_factor != 1.:
                raise ValueError('Výrobkový návrh již obsahuje regulaci v SFP a nesmí ji započítat podruhé.')
            if not math.isclose(self.specific_power_ws_m3, self.operating_design.nominal_sfp_ws_m3(),
                                rel_tol=1e-12, abs_tol=1e-8):
                raise ValueError('Jmenovité SFP neodpovídá doloženému příkonu a návrhovému průtoku.')
        return self


class MonthlyFanSystem(Model):
    source_basis: Basis
    monthly_flow_shares: list[Annotated[float, Field(strict=True, ge=0, le=1)]] = Field(
        min_length=12, max_length=12,
        description='Documented fraction of the zone mean mechanical airflow served by this unit.')
    fans: MonthlyFans


class MonthlyFanSystems(Model):
    method: Literal['independent_monthly_fan_systems']
    source_basis: Basis
    systems: dict[str, MonthlyFanSystem] = Field(min_length=2, max_length=100)

    @model_validator(mode='after')
    def full_airflow(self):
        for shares in zip(*(system.monthly_flow_shares for system in self.systems.values()), strict=True):
            if not math.isclose(math.fsum(shares), 1., rel_tol=0., abs_tol=1e-10):
                raise ValueError('Podíly VZT jednotek musejí pokrýt právě celý mechanický průtok každého měsíce.')
        return self


def _fan_systems(fans):
    if isinstance(fans, MonthlyFanSystems):
        return [system.fans for system in fans.systems.values()]
    return [fans]


def _fan_totals(book):
    for side in ('actual', 'reference'):
        book[side + '_annual_kwh'] = math.fsum(row[side + '_kwh'] for row in book['monthly'])
    return book


def _monthly_fan_electricity(fans, climate, flows):
    reference_sfp, reference_control = REFERENCE_FAN_MONTHLY
    rows = [dict(month=month.month,
        actual_kwh=fans.count * fans.specific_power_ws_m3 * fans.control_factor * flow * month.hours / 3600000,
        reference_kwh=fans.count * reference_sfp * reference_control * flow * month.hours / 3600000)
        for month, flow in zip(climate, flows, strict=True)]
    book = dict(fan_inputs=fans.model_dump(mode='json'), source_basis=fans.source_basis.model_dump(mode='json'),
        reference_legal_basis='264/2020 Sb., příloha 1 tabulka 1, nucené větrání, měsíční krok',
        reference_specific_power_ws_m3=reference_sfp, reference_control_factor=reference_control,
        reference_scope='same_declared_flow_and_fan_count_ventilation_service_only', monthly=rows)
    design = fans.operating_design
    if design is not None:
        ledger = design.monthly_ledger(flows, [month.hours for month in climate], fans.count)
        for row, design_row in zip(rows, ledger, strict=True):
            row.update(design_row)
        book['operating_design'] = dict(method=design.method,
            nominal_power_per_fan_w=design.power.nominal_power_w(design.nominal_flow_m3_h),
            nominal_flow_m3_h=design.nominal_flow_m3_h, source_hashes=sorted(design.source_hashes()),
            operation_fraction_multiplied_again=False, auxiliary_electricity_counted_once=True)
    return _fan_totals(book)


MonthSeries = Annotated[list[Annotated[float, Field(strict=True, ge=0, le=1e10)]],
                        Field(min_length=12, max_length=12)]
MonthlyEfficiencies = Annotated[list[Annotated[float, Field(strict=True, gt=0, le=1)]],
                                Field(min_length=12, max_length=12)]
MonthlyBoilerEfficiencies = Annotated[list[Annotated[float, Field(strict=True, gt=0, le=1.2)]],
                                      Field(min_length=12, max_length=12)]


class MonthlySupply(Model):
    source_basis: Basis
    carrier: InputCarrier
    input_boundary: Literal['delivered_energy_net_calorific_value_for_fuels']
    efficiency: (
        Annotated[float, Field(strict=True, gt=0, le=1)]
        | MonthlyEfficiencies
    ) = Field(description='Doložená konstantní účinnost nebo 12 účinností pro leden až prosinec. '
                          'Každá hodnota patří ke skutečným provozním podmínkám svého měsíce.')
    auxiliary_electricity_kwh: MonthSeries

    def efficiency_for_month(self, month_index):
        return self.efficiency[month_index] if isinstance(self.efficiency, list) else self.efficiency


DhwLossKwh = Annotated[float, Field(strict=True, ge=0, le=1e10)]


class DhwModeLoss(Model):
    gross_loss_kwh: DhwLossKwh
    electric_trace_kwh: DhwLossKwh

    @model_validator(mode='after')
    def check_trace(self):
        if self.electric_trace_kwh > self.gross_loss_kwh:
            raise ValueError('Doprovodný ohřev TV nesmí překročit hrubou ztrátu v režimu.')
        return self


class MonthlyDhwLossModes(Model):
    source_basis: Basis
    occupied: DhwModeLoss
    unoccupied: DhwModeLoss
    monthly_electric_trace_kwh: DhwLossKwh


class MonthlyWater(Model):
    supply: MonthlySupply
    drawn_l: MonthSeries
    unoccupied_full_month_drawn_l: dict[
        Annotated[int, Field(ge=1, le=12)], Annotated[float, Field(strict=True, ge=0, le=1e10)]
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value)
    temperature_lift_k: float = Field(strict=True, gt=0, le=90)
    unrecovered_storage_and_distribution_kwh: MonthSeries
    documented_full_month_loss_modes: dict[
        Annotated[int, Field(ge=1, le=12)], MonthlyDhwLossModes
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value,
              description='Samostatně doložené souhrnné hrubé ztráty a doprovodný ohřev v obou režimech, '
                          'přepočtené na celý měsíc, bez vratného tepla do zón.')


MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


class AnnualWaterDraw(Model):
    method: Literal['annual_volume']
    source_basis: Basis
    annual_volume_l: float = Field(strict=True, ge=0, le=1e10)
    monthly_shares: list[Annotated[float, Field(strict=True, ge=0, le=1)]] = Field(min_length=12, max_length=12)

    @model_validator(mode='after')
    def check_shares(self):
        if not math.isclose(math.fsum(self.monthly_shares), 1., abs_tol=1e-10, rel_tol=0.):
            raise ValueError('Měsíční podíly ročního odběru TV musí mít součet 1.')
        return self

    def monthly_draws(self):
        return [self.annual_volume_l*share for share in self.monthly_shares]


class DailyWaterDraw(Model):
    method: Literal['specific_daily_volume']
    source_basis: Basis
    unit: str = Field(min_length=1, max_length=100, pattern=r'\S')
    units: float = Field(strict=True, gt=0, le=1e7)
    litres_per_unit_per_day: float = Field(strict=True, ge=0, le=1e6)
    operating_days: list[Annotated[int, Field(strict=True, ge=0, le=31)]] = Field(min_length=12, max_length=12)

    @model_validator(mode='after')
    def check_calendar(self):
        if any(d > limit for d, limit in zip(self.operating_days, MONTH_DAYS, strict=True)):
            raise ValueError('Provozní dny odběru TV přesahují počet dní v měsíci.')
        return self

    def monthly_draws(self):
        return [self.litres_per_unit_per_day*self.units*d for d in self.operating_days]


WaterDraw = Annotated[AnnualWaterDraw | DailyWaterDraw, Field(discriminator='method')]
WATER_DRAW_ADAPTER = TypeAdapter(WaterDraw)


class MonthlyWaterFromDemand(MonthlyWater):
    demands: dict[str, WaterDraw] = Field(min_length=1, max_length=100)
    drawn_l: MonthSeries = Field(default_factory=list, validate_default=True,
        description='Odvozuje se z potřeb TV. Při opakovaném načtení musí odpovídat jejich součtu.')

    @model_validator(mode='before')
    @classmethod
    def expand_draws(cls, raw):
        if (not isinstance(raw, dict) or 'drawn_l' in raw
                or not isinstance(raw.get('demands'), dict) or not raw['demands']):
            return raw
        draws = [WATER_DRAW_ADAPTER.validate_python(value).monthly_draws() for value in raw['demands'].values()]
        return dict(raw, drawn_l=[math.fsum(values) for values in zip(*draws, strict=True)])

    @model_validator(mode='after')
    def check_derived_draws(self):
        expected = [math.fsum(values) for values in zip(
            *(demand.monthly_draws() for demand in self.demands.values()), strict=True)]
        if self.drawn_l != expected or self.unoccupied_full_month_drawn_l:
            raise ValueError('Odvozený odběr TV musí odpovídat potřebám a již obsahuje jejich provozní kalendář.')
        return self


class MonthlyLighting(Model):
    source_basis: Basis
    electricity_kwh: MonthSeries
    usable_heat_fraction: float = Field(strict=True, ge=0, le=1)
    unoccupied_full_month_electricity_kwh: dict[
        Annotated[int, Field(ge=1, le=12)], Annotated[float, Field(strict=True, ge=0, le=1e10)]
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value,
              description='Full-month equivalent at the unoccupied lighting regime. Missing month uses the same rate as occupied.')


LightingFraction = Annotated[float, Field(strict=True, ge=0, le=1)]
LightingRedistribution = Annotated[
    list[Annotated[float, Field(strict=True, ge=0, le=12)]], Field(min_length=12, max_length=12)]


class AnnualLightingOperatingDesign(Model):
    power_w: float = Field(strict=True, ge=0, le=1e8)
    constant_illuminance_factor: LightingFraction
    occupancy_factor: LightingFraction
    daylight_factor: LightingFraction
    daylight_hours: float = Field(strict=True, ge=0, le=8760)
    night_hours: float = Field(strict=True, ge=0, le=8760)
    auxiliary_electricity_kwh: float = Field(strict=True, ge=0, le=1e10)

    @model_validator(mode='after')
    def check_operating_hours(self):
        if self.daylight_hours + self.night_hours > 8760:
            raise ValueError('Denní a noční provoz osvětlení nesmí překročit 8 760 h/rok.')
        return self


class MonthlyLightingFromAnnual(Model):
    method: Literal['typical_use_annual_lighting_redistributed']
    source_basis: Basis
    usable_heat_fraction: LightingFraction
    annual_electricity_kwh: float | None = Field(
        default=None, strict=True, ge=0, le=1e10, exclude_if=lambda value: value is None,
        description='Doložený roční návrhový výpočet včetně pomocné elektřiny při typickém užívání.')
    operating_design: AnnualLightingOperatingDesign | None = Field(
        default=None, exclude_if=lambda value: value is None)
    monthly_redistribution: LightingRedistribution
    redistribution_source_basis: Basis

    @model_validator(mode='after')
    def check_operands(self):
        if (self.annual_electricity_kwh is None) == (self.operating_design is None):
            raise ValueError('Zadejte právě jeden roční návrhový součet nebo výpočet z příkonu a provozu.')
        if not math.isclose(math.fsum(self.monthly_redistribution), 12., abs_tol=1e-8, rel_tol=0.):
            raise ValueError('Průměr dvanácti redistribučních činitelů musí být 1.')
        return self

    def monthly_ledger(self):
        annual = self.annual_electricity_kwh
        if self.operating_design is not None:
            design = self.operating_design
            annual = design.auxiliary_electricity_kwh + penb_monthly_services.annual_lighting(
                **design.model_dump(exclude={'auxiliary_electricity_kwh'}))
        monthly = penb_monthly_services.redistribute_lighting(annual, self.monthly_redistribution)
        return dict(input=self.model_dump(mode='json'), annual_electricity_kwh=annual,
                    monthly_electricity_kwh=monthly,
                    monthly_heat_gains_kwh=[v*self.usable_heat_fraction for v in monthly])


LightingSystemId = Annotated[str, Field(min_length=1, max_length=100, pattern=r'\S')]


class MonthlyLightingSystem(MonthlyLightingFromAnnual):
    lit_area_m2: float = Field(strict=True, gt=0, le=1e6)


class MonthlyLightingSystemFromSeries(MonthlyLighting):
    method: Literal['monthly_lighting_system_from_declared_series']
    lit_area_m2: float = Field(strict=True, gt=0, le=1e6)

    def monthly_ledger(self):
        electricity = self.electricity_kwh
        return dict(input=self.model_dump(mode='json'), annual_electricity_kwh=math.fsum(electricity),
            monthly_electricity_kwh=electricity,
            monthly_heat_gains_kwh=[value*self.usable_heat_fraction for value in electricity])


def _weighted_lighting_months(occupied, vacant, vacancy):
    result = list(occupied)
    for month, value in vacant.items():
        fraction = vacancy[month]
        result[month-1] = (1.-fraction)*occupied[month-1]+fraction*value
    return result


class MonthlyLightingSystems(Model):
    method: Literal['independent_monthly_lighting_systems']
    systems: dict[LightingSystemId, MonthlyLightingSystem | MonthlyLightingSystemFromSeries] = Field(
        min_length=2, max_length=100)

    def vacant_months(self):
        return set().union(*(spec.unoccupied_full_month_electricity_kwh.keys() for spec in self.systems.values()
                             if isinstance(spec, MonthlyLightingSystemFromSeries)))

    def monthly_ledger(self, vacancy=None):
        vacancy = {} if vacancy is None else vacancy
        ledgers = {key: spec.monthly_ledger() for key, spec in self.systems.items()}
        for key, spec in self.systems.items():
            if not isinstance(spec, MonthlyLightingSystemFromSeries) or not spec.unoccupied_full_month_electricity_kwh:
                continue
            row = ledgers[key]
            alternate = spec.unoccupied_full_month_electricity_kwh
            occupied = row['monthly_electricity_kwh']
            weighted = _weighted_lighting_months(occupied, alternate, vacancy)
            row.update(occupied_full_month_electricity_kwh=occupied,
                unoccupied_full_month_electricity_kwh=alternate, monthly_electricity_kwh=weighted,
                annual_electricity_kwh=math.fsum(weighted),
                monthly_heat_gains_kwh=[v*spec.usable_heat_fraction for v in weighted])

        def total(field):
            return [math.fsum(values) for values in zip(*(row[field] for row in ledgers.values()), strict=True)]

        result = dict(method=self.method, systems=ledgers,
            annual_electricity_kwh=math.fsum(row['annual_electricity_kwh'] for row in ledgers.values()),
            monthly_electricity_kwh=total('monthly_electricity_kwh'), monthly_heat_gains_kwh=total('monthly_heat_gains_kwh'))
        if months := self.vacant_months():
            occupied = [row.get('occupied_full_month_electricity_kwh', row['monthly_electricity_kwh'])
                        for row in ledgers.values()]
            def modes(month):
                values = [(series[month-1], row.get('unoccupied_full_month_electricity_kwh', {}).get(month, series[month-1]),
                           spec.usable_heat_fraction)
                          for series, row, spec in zip(occupied, ledgers.values(), self.systems.values(), strict=True)]
                return {mode: dict(electricity_kwh=math.fsum(value[i] for value in values),
                                   heat_gains_kwh=math.fsum(value[i]*value[2] for value in values))
                        for i, mode in enumerate(('occupied', 'unoccupied'))}
            result['full_month_operating_modes'] = {month: modes(month) for month in sorted(months)}
        return result


class MonthlyServices(Model):
    scope: Literal['fixed_efficiency_independent_sources_no_cooling_humidity_or_generation']
    gain_boundary: Literal['declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses']
    heating: MonthlySupply
    dhw: MonthlyWaterFromDemand | MonthlyWater | None
    lighting: MonthlyLighting | MonthlyLightingFromAnnual | MonthlyLightingSystems | None


class MonthlyRequiresHourly(ValueError):
    def __init__(self, detail, code, **fields):
        super().__init__(detail)
        self.code = code
        self.fields = fields


class CoupledSetbackRequiresHourly(MonthlyRequiresHourly):
    def __init__(self, zone_ids=()):
        super().__init__(
            'Měsíční útlum v propojených zónách vyžaduje společný model teplot. Použijte hodinový výpočet.',
            'penb_coupled_setback_requires_hourly', setback_zone_ids=sorted(zone_ids))


class HeatingSetback(Model):
    period: Literal['day', 'night', 'weekend']
    duration_h: float = Field(gt=0, le=168)
    repetitions_per_week: int = Field(strict=True, ge=1, le=7)
    reduced_setpoint_c: float | None = Field(ge=0, le=35)


class HeatingIntermittency(Model):
    method: Literal['ISO-52016-1-6.6.11.3-A']
    source_basis: Basis
    boundary: Literal['nonoverlapping_weekly_periods_with_time_averaged_gains_and_airflow']
    periods: list[HeatingSetback] = Field(min_length=1, max_length=3)

    @model_validator(mode='after')
    def nonoverlapping_period_budget(self):
        if len({p.period for p in self.periods}) != len(self.periods) or math.fsum(
                p.duration_h*p.repetitions_per_week for p in self.periods) > 168:
            raise ValueError('Útlumy musí mít jedinečné typy a nepřekrývající se týdenní časový rozpočet.')
        return self


def _setback_temperature(profile, comfort, outdoor, gains, coupling, hours, tau):
    delta = comfort-outdoor
    if delta <= 0:
        return comfort, 1.
    # Eq. (146) uses the monthly outdoor temperature for the full coupling.
    # The EPB v3.00 example substitutes its continuous-loss ratio, which
    # includes annual outdoor temperature in the separate ground term.
    free = min(1., max(0., gains/(coupling*delta*hours/1000)))
    if free == 1.:
        return comfort, 1.
    reductions = []
    for period in profile.periods:
        ratio = period.duration_h/tau
        low = 0. if period.reduced_setpoint_c is None else max(0., (period.reduced_setpoint_c-outdoor)/delta)
        # Use the analytic average of free cooling until the lower thermostat
        # is reached, then hold the lower set-point for the remaining time.
        if low <= free:
            mean = free+(1.-free)*(-math.expm1(-ratio)/ratio)
        else:
            to_low = -math.log((low-free)/(1.-free))
            mean = (free+(1.-free)*(-math.expm1(-ratio)/ratio) if to_low >= ratio else
                    (1.-low)/ratio+to_low/ratio*free+(1.-to_low/ratio)*low)
        reductions.append(period.duration_h*period.repetitions_per_week/168*(1.-mean))
    factor = 1.-math.fsum(reductions)
    return outdoor+factor*delta, factor


class UnoccupiedMonth(OperatingMonth):
    fraction: float = Field(strict=True, gt=0, le=1)
    heating_setpoint_c: float = Field(ge=0, le=35)
    source_basis: Basis
    system_gain_boundary: Literal['same_monthly_average_lighting_and_recovered_system_heat_in_both_modes',
        'separate_lighting_same_monthly_average_recovered_system_heat']


class MonthlyWindowShade(Model):
    source_basis: Basis
    aperture_boundary: Literal['open_device_aperture_with_other_shading_retained']
    closed_to_open_solar_transmittance: float = Field(strict=True, ge=0, le=1)
    closed_irradiation_fraction: list[Annotated[float, Field(strict=True, ge=0, le=1)]] = Field(
        min_length=12, max_length=12)

    def factor(self, month_index):
        return 1. - self.closed_irradiation_fraction[month_index]*(1. - self.closed_to_open_solar_transmittance)


class Zone(Model):
    name: str = Field(min_length=1, max_length=200)
    method: Literal['ISO-52016-1:2017-6.6-reviewed-monthly-heating']
    scope: Literal['single_zone_continuous_heating_explicit_monthly_boundaries']
    climate_basis: Basis
    profile_basis: Basis
    parameter_basis: Basis
    floor_area_m2: float = Field(gt=0, le=1e6)
    capacity_j_m2k: float = Field(gt=0, le=1e7)
    air_capacity_wh_m3k: float = Field(gt=0, le=1)
    heating_setpoint_c: float = Field(ge=5, le=35)
    outdoor_bridges_w_k: float = Field(ge=0, le=1e7)
    utilization_a0: float = Field(gt=0, le=10)
    utilization_tau0_h: float = Field(gt=0, le=100)
    heating_intermittency: HeatingIntermittency | None = Field(default=None, exclude_if=lambda value: value is None)
    ground: Ground | None = None
    fans: MonthlyFans | MonthlyFanSystems | None = Field(default=None, exclude_if=lambda value: value is None)
    services: MonthlyServices | None = Field(default=None, exclude_if=lambda value: value is None)
    surfaces: list[Plane] = Field(min_length=1, max_length=1000)
    window_shades: dict[str, MonthlyWindowShade] = Field(default_factory=dict, max_length=1000,
        exclude_if=lambda value: not value)
    climate: list[ClimateMonth] = Field(min_length=12, max_length=12)
    operation: list[OperatingMonth] = Field(min_length=12, max_length=12)
    unoccupied_months: list[UnoccupiedMonth] = Field(default_factory=list, max_length=12,
        exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def complete_year(self):
        if [m.month for m in self.climate] != list(range(1, 13)) or [m.month for m in self.operation] != list(range(1, 13)):
            raise ValueError('Klima i provoz musí obsahovat leden až prosinec právě jednou a ve stejném pořadí.')
        if [m.hours for m in self.climate] != [24*d for d in MONTH_DAYS]:
            raise ValueError('Podporován je úplný nepřestupný rok.')
        if len({s.id for s in self.surfaces}) != len(self.surfaces):
            raise ValueError('Duplicitní konstrukce.')
        if self.window_shades.keys() - {surface.id for surface in self.surfaces if surface.kind == 'window'}:
            raise ValueError('Měsíční okenní clona musí patřit k existujícímu venkovnímu oknu.')
        if any({s.solar_plane for s in self.surfaces} - set(m.irradiation_kwh_m2) for m in self.climate):
            raise ValueError('Chybí měsíční ozáření některé roviny.')
        if len({m.month for m in self.unoccupied_months}) != len(self.unoccupied_months):
            raise ValueError('Duplicitní měsíc neobsazenosti.')
        lighting = self.services.lighting if self.services else None
        if isinstance(lighting, MonthlyLightingSystems) and math.fsum(
                row.lit_area_m2 for row in lighting.systems.values()) > self.floor_area_m2 + 1e-8:
            raise ValueError('Plochy samostatných osvětlovacích soustav přesahují plochu zóny.')
        declared_lighting_months = {m.month for m in self.unoccupied_months
            if m.system_gain_boundary == 'separate_lighting_same_monthly_average_recovered_system_heat'}
        provided_lighting_months = (set(lighting.unoccupied_full_month_electricity_kwh)
            if isinstance(lighting, MonthlyLighting) else
            lighting.vacant_months() if isinstance(lighting, MonthlyLightingSystems) else set())
        if provided_lighting_months != declared_lighting_months:
            raise ValueError('Samostatná spotřeba osvětlení musí pokrýt právě deklarované měsíce neobsazenosti.')
        water = self.services.dhw if self.services else None
        if water and not water.unoccupied_full_month_drawn_l.keys() <= {m.month for m in self.unoccupied_months}:
            raise ValueError('Samostatný odběr TV vyžaduje doložený měsíc neobsazenosti.')
        if water and water.documented_full_month_loss_modes:
            vacancy = {mode.month: mode.fraction for mode in self.unoccupied_months}
            if not water.documented_full_month_loss_modes.keys() <= vacancy.keys():
                raise ValueError('Samostatné ztráty TV vyžadují doložený měsíc neobsazenosti.')
            for month, losses in water.documented_full_month_loss_modes.items():
                f = vacancy[month]
                for key, monthly in (
                        ('gross_loss_kwh', water.unrecovered_storage_and_distribution_kwh[month-1]),
                        ('electric_trace_kwh', losses.monthly_electric_trace_kwh)):
                    weighted = math.fsum(((1.-f)*getattr(losses.occupied, key), f*getattr(losses.unoccupied, key)))
                    if not math.isclose(weighted, monthly, rel_tol=1e-10, abs_tol=1e-8):
                        raise ValueError(f'Rozpis ztrát nebo doprovodného ohřevu TV v měsíci {month} neodpovídá měsíčnímu součtu.')
                if losses.monthly_electric_trace_kwh and water.supply.auxiliary_electricity_kwh[month-1]:
                    raise ValueError('Doložený doprovodný ohřev TV nelze kombinovat s nerozlišenou pomocnou elektřinou TV.')
        has_mechanical_flow = any(m.mechanical_flow_m3_h for m in (*self.operation, *self.unoccupied_months))
        if self.fans is not None and not has_mechanical_flow:
            raise ValueError('Zadané ventilátory vyžadují nenulový měsíční mechanický průtok.')
        if (isinstance(self.fans, MonthlyFanSystems)
                or self.fans is not None and self.fans.operating_design is not None):
            self.fan_operating_ledger()
        if self.services is not None and self.fans is None and has_mechanical_flow:
            raise ValueError('Měsíční bilance dodané energie vyžaduje doložené údaje o mechanických ventilátorech.')
        if self.heating_intermittency and any(p.reduced_setpoint_c is not None
                and p.reduced_setpoint_c > self.heating_setpoint_c for p in self.heating_intermittency.periods):
            raise ValueError('Útlumová teplota nesmí převýšit běžnou teplotu vytápění.')
        return self

    def fan_operating_ledger(self):
        vacancy = {month.month: month for month in self.unoccupied_months}
        flows = []
        for month in self.operation:
            flow = month.mechanical_flow_m3_h
            if month.month in vacancy:
                reduced = vacancy[month.month]
                flow = (1. - reduced.fraction) * flow + reduced.fraction * reduced.mechanical_flow_m3_h
            flows.append(flow)
        if isinstance(self.fans, MonthlyFanSystems):
            systems = {}
            for key, system in self.fans.systems.items():
                unit_flows = [flow * share for flow, share in zip(flows, system.monthly_flow_shares, strict=True)]
                systems[key] = _monthly_fan_electricity(system.fans, self.climate, unit_flows)
            rows = [dict(month=index + 1,
                actual_kwh=math.fsum(book['monthly'][index]['actual_kwh'] for book in systems.values()),
                reference_kwh=math.fsum(book['monthly'][index]['reference_kwh'] for book in systems.values()),
                fan_electricity_kwh=math.fsum(book['monthly'][index].get(
                    'fan_electricity_kwh', book['monthly'][index]['actual_kwh']) for book in systems.values()),
                auxiliary_electricity_kwh=math.fsum(book['monthly'][index].get(
                    'auxiliary_electricity_kwh', 0.) for book in systems.values()))
                for index in range(12)]
            return _fan_totals(dict(fan_inputs=self.fans.model_dump(mode='json'),
                source_basis=self.fans.source_basis.model_dump(mode='json'),
                systems=systems, monthly=rows,
                reference_legal_basis='264/2020 Sb., příloha 1 tabulka 1, nucené větrání, měsíční krok',
                reference_scope='separate_unit_airflow_and_fan_count_ventilation_service_only'))
        return _monthly_fan_electricity(self.fans, self.climate, flows)


def _monthly_water_draw(zone):
    water = zone.services.dhw
    drawn = list(water.drawn_l)
    for mode in zone.unoccupied_months:
        if mode.month in water.unoccupied_full_month_drawn_l:
            index = mode.month-1
            drawn[index] = math.fsum(((1.-mode.fraction)*drawn[index],
                mode.fraction*water.unoccupied_full_month_drawn_l[mode.month]))
    return drawn


def _dhw_pump_mode_requirements(zone, pump_book, physical_losses, gross, trace, demand, derived_loss_modes=None):
    """Verify simultaneous need in each supported full-month equivalent state."""
    audit = {}
    water = zone.services.dhw
    devices = pump_book['devices']
    for mode in zone.unoccupied_months:
        month = mode.month
        index = month-1
        derived_modes = (derived_loss_modes or {}).get(month)
        occupied_draw_l = water.drawn_l[index]
        vacant_draw_l = water.unoccupied_full_month_drawn_l.get(month, occupied_draw_l)
        varying_pump = any(device['input']['to_water_fraction']
                           and month in device.get('occupancy_mode_electricity', {}) for device in devices)
        if not varying_pump:
            if not pump_book['heat_to_water_kwh'][index] or mode.fraction == 1.:
                continue
            if (occupied_draw_l == vacant_draw_l
                    and (derived_modes is None or all(
                        derived_modes['occupied'][key] == derived_modes['unoccupied'][key]
                        for key in ('gross_loss_kwh', 'electric_trace_kwh')))
                    and not any(
                        split['occupied_kwh'] != split['unoccupied_kwh']
                        for component in physical_losses or ()
                        if (split := component.get('occupancy_mode_loss', {}).get(month)) is not None)):
                continue
        if derived_modes is None and physical_losses is None and (gross[index] != 0. or trace[index] != 0.):
            raise ValueError(f'Režimový zápočet tepla čerpadla TV v měsíci {month} vyžaduje doložené fyzické nebo nulové ztráty.')
        if any(component['input']['kind'] == 'stub' and component['gross_loss_kwh'][index] > 0.
               and month not in component.get('occupancy_mode_loss', {})
               for component in physical_losses or ()):
            raise ValueError(f'Režimový zápočet tepla čerpadla TV v měsíci {month} vyžaduje samostatný rozpis odběrů slepé větve v obou režimech.')
        fraction = mode.fraction
        modes = {}
        for name, weight, litres in (
                ('occupied', 1.-fraction, occupied_draw_l),
                ('unoccupied', fraction, vacant_draw_l)):
            if weight == 0.:
                continue
            useful = litres*4.18*water.temperature_lift_k/3600
            losses, trace_losses = [], []
            for component in physical_losses or ():
                component_modes = component.get('occupancy_mode_loss', {}).get(month)
                loss = component_modes[name+'_kwh'] if component_modes else component['gross_loss_kwh'][index]
                losses.append(loss)
                if 'electric_trace_kwh' in component:
                    trace_losses.append(loss)
            if derived_modes is None:
                gross_mode = math.fsum(losses)
                trace_mode = math.fsum(trace_losses)
            else:
                gross_mode = derived_modes[name]['gross_loss_kwh']
                trace_mode = derived_modes[name]['electric_trace_kwh']
            water_heat = math.fsum(
                device['input']['to_water_fraction'] * device.get('occupancy_mode_electricity', {})
                .get(month, {}).get(name+'_kwh', device['electricity_kwh'][index])
                for device in devices)
            residual = math.fsum((useful, gross_mode, -trace_mode, -water_heat))
            if residual < -1e-10:
                label = 'při obsazenosti' if name == 'occupied' else 'při neobsazenosti'
                raise ValueError(f'Teplo čerpadla TV převyšuje potřebu {label} v měsíci {month}; přebytek vyžaduje vlastní model.')
            modes[name] = dict(weight=weight, useful_draw_kwh=useful, gross_loss_kwh=gross_mode,
                               electric_trace_kwh=trace_mode, pump_heat_to_water_kwh=water_heat,
                               generator_need_kwh=max(0., residual))
        weighted = math.fsum(item['weight']*item['generator_need_kwh'] for item in modes.values())
        if not math.isclose(weighted, demand[index], rel_tol=1e-10, abs_tol=1e-8):
            raise ArithmeticError('Rozpis potřeby TV podle režimů neodpovídá měsíční bilanci.')
        demand[index] = weighted
        audit[month] = modes
    return audit


class Partition(Model):
    zone_a: str
    zone_b: str
    conductance_w_k: float = Field(gt=0, le=1e8, strict=True, allow_inf_nan=False)
    source_basis: Basis


class SharedHeatingTransfer(Model):
    source_basis: Basis
    distribution_efficiency: float = Field(strict=True, gt=0, le=1)
    emission_efficiency: float = Field(strict=True, gt=0, le=1)
    loss_boundary: Literal['distribution_and_emission_losses_unrecovered']


class IndependentHeatingTransfer(SharedHeatingTransfer):
    loss_boundary: Literal['distribution_and_emission_losses_unrecovered',
        'distribution_loss_recovery_in_served_zone']
    indoor_distribution_recovery_fraction: float = Field(default=0., ge=0., le=1.,
        exclude_if=lambda value: value == 0.)

    @model_validator(mode='after')
    def consistent_loss_boundary(self):
        if bool(self.indoor_distribution_recovery_fraction) != (self.loss_boundary == 'distribution_loss_recovery_in_served_zone'):
            raise ValueError('Vratný podíl vytápění vyžaduje odpovídající hranici rozvodů.')
        return self


RecoveryFraction = Annotated[float, Field(strict=True,ge=0,le=1)]
MonthlyRecoveryFraction = Annotated[list[RecoveryFraction], Field(min_length=12,max_length=12)]


class WaterLossRecovery(Model):
    source_basis: Basis
    gross_storage_and_distribution_loss_kwh: MonthSeries
    recoverable_fraction_by_receiving_zone: dict[str, RecoveryFraction | MonthlyRecoveryFraction]

    @model_validator(mode='after')
    def conserve_heat(self):
        for i in range(12):
            if math.fsum(v[i] if isinstance(v,list) else v
                         for v in self.recoverable_fraction_by_receiving_zone.values()) > 1.+1e-14:
                raise ValueError('Vratné ztráty TV nesmějí převýšit hrubé ztráty.')
        return self


MonthlyTemperature = Annotated[list[Annotated[float,Field(strict=True,ge=-80,le=110)]],
                               Field(min_length=12,max_length=12)]


class MonthlyWaterLossLocation(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    mean_surroundings_c: MonthlyTemperature
    receiving_zone: str | None = None
    recoverable_fraction: RecoveryFraction = 0.

    @model_validator(mode='after')
    def check_location(self):
        if self.recoverable_fraction and self.receiving_zone is None:
            raise ValueError('Vratné ztráty vyžadují doloženou přijímající zónu.')
        return self

    def record_recoverable_mode_delta(self, mode_deltas, owner, month, occupied, vacant, weighted):
        if self.recoverable_fraction:
            by_owner = mode_deltas.setdefault(self.receiving_zone, {}).setdefault(month, {})
            before = by_owner.get(owner, (0., 0.))
            by_owner[owner] = (before[0]+self.recoverable_fraction*(occupied-weighted),
                               before[1]+self.recoverable_fraction*(vacant-weighted))


class UnoccupiedWaterLossOperation(Model):
    operating_hours: float = Field(strict=True, ge=0, le=744)
    mean_water_c: float = Field(ge=-50, le=150)
    mean_surroundings_c: float = Field(ge=-50, le=100)

    @model_validator(mode='after')
    def nonnegative_loss(self):
        if self.operating_hours and self.mean_water_c < self.mean_surroundings_c:
            raise ValueError('Provoz při neobsazenosti vyžaduje nezáporné tepelné ztráty.')
        return self


class MonthlyWaterLossComponent(MonthlyWaterLossLocation):
    mean_water_c: MonthlyTemperature
    operating_hours: MonthSeries

    unoccupied_full_month_operation: dict[
        Annotated[int, Field(ge=1, le=12)], UnoccupiedWaterLossOperation
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def check_boundary(self):
        if any(h and water<ambient for h,water,ambient in
               zip(self.operating_hours,self.mean_water_c,self.mean_surroundings_c)):
            raise ValueError('Tato větev vyžaduje nezáporné ztráty během provozu.')
        return self

    def monthly_loss(self):
        return [self.conductance_w_k*(water-ambient)*hours/1000
                for water,ambient,hours in zip(self.mean_water_c,self.mean_surroundings_c,self.operating_hours)]


    def losses_with_occupancy(self, vacancy, owner, mode_deltas):
        active = self.monthly_loss()
        pipe = self if isinstance(self, MonthlyWaterPipe) else None
        off = pipe.monthly_off_loss() if pipe is not None and pipe.cooldown is not None else [0.]*12
        audit = {}
        for month, operation in self.unoccupied_full_month_operation.items():
            index = month-1
            fraction = vacancy[month].fraction
            vacant_active = self.conductance_w_k*(operation.mean_water_c-operation.mean_surroundings_c)*operation.operating_hours/1000
            profile = pipe.unoccupied_full_month_cooldown.get(month) if pipe is not None else None
            vacant_off = pipe.off_loss(profile.intervals, operation.mean_surroundings_c, profile.initial_water_c) if profile else 0.
            occupied, vacant = active[index]+off[index], vacant_active+vacant_off
            active[index] = (1.-fraction)*active[index]+fraction*vacant_active
            off[index] = (1.-fraction)*off[index]+fraction*vacant_off
            weighted = active[index]+off[index]
            audit[month] = dict(occupied_kwh=occupied, unoccupied_kwh=vacant, weighted_kwh=weighted)
            self.record_recoverable_mode_delta(mode_deltas, owner, month, occupied, vacant, weighted)
        return active, off, audit


class MonthlyWaterTank(MonthlyWaterLossComponent):
    kind: Literal['tank']
    operating_boundary: Literal['maintained_water_temperature_no_separate_cooldown']
    conductance_w_k: float = Field(strict=True,gt=0,le=1e6)


class CooldownIntervalGroup(Model):
    count: int = Field(strict=True,gt=0,le=100000)
    duration_h: float = Field(strict=True,gt=0,le=744)


class MonthlyPipeCooldown(Model):
    source_basis: Basis
    water_volume_m3: float = Field(strict=True,gt=0,le=100)
    pipe_heat_capacity_j_k: float = Field(strict=True,ge=0,le=1e9)
    water_density_kg_m3: float = Field(strict=True,gt=0,le=1200)
    specific_heat_kwh_kgk: float = Field(strict=True,gt=0,le=.01)
    initial_water_c: MonthlyTemperature
    intervals_by_month: list[list[CooldownIntervalGroup]] = Field(min_length=12,max_length=12)


class UnoccupiedPipeCooldown(Model):
    initial_water_c: float = Field(ge=-50, le=150)
    intervals: list[CooldownIntervalGroup]


class MonthlyWaterPipe(MonthlyWaterLossComponent):
    kind: Literal['pipe']
    operating_boundary: Literal['maintained_water_temperature_no_separate_cooldown',
                                'maintained_temperature_and_documented_off_intervals']
    heat_source: Literal['generator','electric_trace'] = Field(default='generator',exclude_if=lambda v:v=='generator')
    cooldown: MonthlyPipeCooldown | None = Field(default=None,exclude_if=lambda v:v is None)
    unoccupied_full_month_cooldown: dict[Annotated[int, Field(ge=1, le=12)], UnoccupiedPipeCooldown] = Field(
        default_factory=dict, max_length=12, exclude_if=lambda value: not value)
    length_m: float = Field(strict=True,gt=0,le=1e5)
    linear_transmittance_w_mk: float = Field(strict=True,gt=0,le=1e3)

    @property
    def conductance_w_k(self):
        return self.length_m*self.linear_transmittance_w_mk


    @model_validator(mode='after')
    def check_cooldown(self):
        if (self.operating_boundary=='maintained_temperature_and_documented_off_intervals')!=(self.cooldown is not None):
            raise ValueError('Dochladnutí potrubí vyžaduje doložené intervaly mimo provoz.')
        if self.heat_source=='electric_trace' and self.cooldown is not None:
            raise ValueError('Elektrický doprovodný ohřev se v této větvi používá bez dochlazování.')
        expected = self.unoccupied_full_month_operation.keys() if self.cooldown is not None else set()
        if self.unoccupied_full_month_cooldown.keys() != expected:
            raise ValueError('Dochladnutí při neobsazenosti vyžaduje vlastní rozpis odstávek pro každý změněný měsíc.')
        return self

    def off_loss(self, groups, ambient, start):
        import numpy as np
        from . import penb_dhw_distribution as distribution

        if not groups:
            return 0.
        c = self.cooldown
        durations = np.array([group.duration_h for group in groups])
        capacity = c.water_volume_m3*c.water_density_kg_m3*c.specific_heat_kwh_kgk*3.6e6+c.pipe_heat_capacity_j_k
        end, _ = distribution.cooldown_temperatures(start, ambient, durations,
            conductance_w_k=self.conductance_w_k, capacity_j_k=capacity)
        return math.fsum(float((start+t)/2-ambient)*group.duration_h*group.count*self.conductance_w_k/1000
                         for t,group in zip(end,groups))

    def monthly_off_loss(self):
        return [self.off_loss(groups, ambient, start) for groups,ambient,start in zip(
            self.cooldown.intervals_by_month, self.mean_surroundings_c, self.cooldown.initial_water_c)]



class MonthlyHeatingPipe(MonthlyWaterPipe):
    heat_source: Literal['generator'] = Field(default='generator', exclude_if=lambda v: True)


TapCount = Annotated[int, Field(strict=True, ge=0, le=10000000)]


class UnoccupiedStubTaps(Model):
    source_basis: Basis
    tap_count: TapCount


class MonthlyWaterStub(MonthlyWaterLossLocation):
    kind: Literal['stub']
    operating_boundary: Literal['full_stagnant_water_cooldown_per_tap']
    water_volume_m3: float = Field(strict=True,gt=0,le=100)
    water_density_kg_m3: float = Field(strict=True,gt=0,le=1200)
    specific_heat_kwh_kgk: float = Field(strict=True,gt=0,le=.01)
    hot_water_c: float = Field(strict=True,gt=0,le=110)
    monthly_tap_count: Annotated[list[TapCount], Field(min_length=12, max_length=12)]
    unoccupied_full_month_tap_count: dict[
        Annotated[int, Field(ge=1, le=12)], UnoccupiedStubTaps
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value,
              description='Doložený počet odběrů přepočtený na celý měsíc v režimu neobsazenosti. '
                          'V těchto měsících udává základní řada počet pro režim obsazenosti.')

    @model_validator(mode='after')
    def check_temperatures(self):
        if (any(taps and ambient>self.hot_water_c for taps,ambient in zip(self.monthly_tap_count,self.mean_surroundings_c))
                or any(entry.tap_count and self.mean_surroundings_c[month-1]>self.hot_water_c
                       for month,entry in self.unoccupied_full_month_tap_count.items())):
            raise ValueError('Voda v koncové větvi je chladnější než okolí.')
        return self

    def loss_per_tap(self, ambient):
        capacity = self.water_volume_m3*self.water_density_kg_m3*self.specific_heat_kwh_kgk
        return capacity*(self.hot_water_c-ambient)

    def losses_with_occupancy(self, vacancy, owner, mode_deltas):
        off = [self.loss_per_tap(ambient)*taps
               for ambient,taps in zip(self.mean_surroundings_c,self.monthly_tap_count)]
        audit = {}
        for month, entry in self.unoccupied_full_month_tap_count.items():
            index = month-1
            fraction = vacancy[month].fraction
            occupied = off[index]
            vacant = self.loss_per_tap(self.mean_surroundings_c[index])*entry.tap_count
            weighted = off[index] = math.fsum(((1.-fraction)*occupied, fraction*vacant))
            audit[month] = dict(occupied_kwh=occupied, unoccupied_kwh=vacant, weighted_kwh=weighted)
            self.record_recoverable_mode_delta(mode_deltas, owner, month, occupied, vacant, weighted)
        return [0.]*12, off, audit


MonthlyWaterComponent = Annotated[MonthlyWaterTank | MonthlyWaterPipe | MonthlyWaterStub,Field(discriminator='kind')]


class UnoccupiedPumpOperation(Model):
    source_basis: Basis
    electrical_power_w: float = Field(strict=True, ge=0, le=1e10)
    operating_hours: float = Field(strict=True, ge=0, le=744)


class MonthlyWaterPump(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    electrical_power_w: MonthSeries
    operating_hours: MonthSeries
    to_water_fraction: RecoveryFraction
    to_room_fraction: RecoveryFraction
    room_zone_id: str | None = None
    unoccupied_full_month_operation: dict[
        Annotated[int, Field(ge=1, le=12)], UnoccupiedPumpOperation
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value,
              description='Provoz přepočtený na celý měsíc ve stavu neobsazenosti; použije se doložený podíl tohoto stavu.')
    occupancy_water_heat_boundary: Literal['documented_concurrent_dhw_demand_without_inter_mode_storage'] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description='Zdroj dokládá souběh vratného tepla s potřebou TV v každém režimu, bez převodu tepla mezi režimy.')

    @model_validator(mode='after')
    def check_heat(self):
        if self.to_water_fraction+self.to_room_fraction>1. or (self.to_room_fraction and self.room_zone_id is None):
            raise ValueError('Podíly tepla čerpadla musejí zachovat bilanci a mít doloženou přijímající zónu.')
        if bool(self.to_water_fraction and self.unoccupied_full_month_operation) != (
                self.occupancy_water_heat_boundary is not None):
            raise ValueError('Proměnný provoz čerpadla s vratným teplem do vody vyžaduje doložený souběh s tepelnou potřebou v obou režimech.')
        return self

    def validate_occupancy(self, owner, zone, temperature_boundary):
        modes = {mode.month for mode in zone.unoccupied_months}
        if any(month not in modes or profile.operating_hours > zone.climate[month-1].hours
               for month, profile in self.unoccupied_full_month_operation.items()):
            raise ValueError('Provoz čerpadla při neobsazenosti vyžaduje doložený měsíc a platnou dobu.')
        if (self.unoccupied_full_month_operation and self.to_room_fraction and self.room_zone_id != owner
                and temperature_boundary != 'documented_joint_occupancy_calendar'):
            raise ValueError('Proměnné vratné teplo čerpadla do jiné zóny vyžaduje společný kalendář.')


class MonthlyHeatingPump(MonthlyWaterPump):
    occupancy_water_heat_boundary: Literal['documented_concurrent_heating_demand_without_inter_mode_storage'] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description='Dokládá samostatný souběh tepla čerpadla s potřebou otopného rozvodu v každém režimu.')
    water_heat_boundary: Literal['documented_concurrent_with_distribution_heat_demand'] | None = None

    @model_validator(mode='after')
    def check_water_boundary(self):
        if self.to_water_fraction and self.water_heat_boundary is None:
            raise ValueError('Pro využití tepla ve vodě je nutný doložený souběh s odběrem otopného rozvodu.')
        return self


class OccupancyState(Model):
    fraction: float = Field(strict=True, gt=0, le=1)
    unoccupied_zones: list[str] = Field(max_length=100)


class OccupancyCalendarMonth(Model):
    month: int = Field(ge=1, le=12)
    source_basis: Basis
    states: list[OccupancyState] = Field(min_length=1, max_length=256)


class MonthlySourceAvailability(Model):
    source_basis: Basis
    available_hours: MonthSeries | None = Field(default=None, exclude_if=lambda value: value is None)
    heating_available_kw: MonthSeries | None = Field(default=None, exclude_if=lambda value: value is None)
    dhw_available_kw: MonthSeries | None = Field(default=None, exclude_if=lambda value: value is None)
    heating_efficiency: MonthlyBoilerEfficiencies | None = Field(default=None, exclude_if=lambda value: value is None)
    dhw_efficiency: MonthlyBoilerEfficiencies | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def require_schedule(self):
        if (self.available_hours is self.heating_available_kw is self.dhw_available_kw
                is self.heating_efficiency is self.dhw_efficiency is None):
            raise ValueError('Kalendář zdroje vyžaduje dostupné hodiny, výkon nebo účinnost alespoň jedné služby.')
        return self


class MonthlyGenerationAuxiliaryAllocation(Model):
    source_basis: Basis
    active_services_by_month: list[Literal['heating', 'dhw', 'heating_and_dhw', 'none']] = Field(
        min_length=12, max_length=12,
        description='Doložené služby v provozu od ledna do prosince pro měsíce s nulovým výstupem výroby.')


class MonthlySolarDhw(Model):
    zone_id: str = Field(min_length=1, max_length=100)
    method2: penb_solar_thermal15316.Request
    served_zone_ids: list[str] | None = Field(default=None, min_length=2, max_length=100,
        exclude_if=lambda value: value is None)
    zonal_distribution_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doklad společné solární distribuce podle měsíčních tepelných potřeb služeb v odběrných zónách.')
    future_heating_zone_ids: list[str] = Field(default_factory=list,max_length=100,exclude_if=lambda value:not value,
        description='Odběry stávající solární soustavy s budoucím rozvodem nebo koncovým vytápěním.')
    backup_pipe_loss_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Podklad samostatného potrubí mezi záložním zdrojem a solárním uzlem mimo účinnost zdroje, '
                    'ztrátu záložní části zásobníku podle rovnice 32 a ztráty navazujícího rozvodu.')
    backup_auxiliary_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doklad nominální pomocné elektřiny záložního zdroje před úpravou podle rovnice 46, '
                    'mimo pomocnou elektřinu kolektoru, zásobníku a rozvodů.')
    backup_auxiliary_source_id: str | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='ID zdroje výhradně vlastnícího pomocnou elektřinu podle rovnice 46 ve společné soustavě.')
    backup_thermal_loss_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doklad nominální tepelné ztráty záložního zdroje před úpravou podle rovnice 48, '
                    'mimo účinnost výroby a ztráty zásobníku, záložního potrubí a navazujícího rozvodu.')
    backup_thermal_loss_source_id: str | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='ID zdroje, který výhradně pokrývá tepelné ztráty podle rovnice 48.')
    recoverable_heat_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doklad vratného podílu solárního zásobníku a záložního potrubí do téže zóny mimo ostatní vnitřní zisky.')
    recovery_heating_zone_ids: list[str] | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None)
    recovery_heating_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doklad otopných okruhů rozhodujících o vratnosti podle rovnice 43 při solární dodávce pouze pro TV.')

    @property
    def serves_heating(self):
        return 'heating' in self.method2.months[0].services

    @property
    def serves_dhw(self):
        return 'dhw' in self.method2.months[0].services

    @property
    def served_zones(self):
        return self.served_zone_ids if self.served_zone_ids is not None else [self.zone_id]

    @property
    def recovery_heating_zones(self):
        return self.recovery_heating_zone_ids if self.recovery_heating_zone_ids is not None else self.served_zones

    @property
    def has_backup_auxiliary(self):
        return any(port.nominal_backup_auxiliary_kwh for month in self.method2.months for port in month.services.values())

    @property
    def has_backup_thermal_loss(self):
        return any(port.nominal_backup_losses_kwh for month in self.method2.months for port in month.services.values())

    @model_validator(mode='after')
    def separate_backup_boundary(self):
        system = self.method2.system
        future_heating = self.future_heating_zone_ids
        if future_heating and (not self.serves_heating or len(future_heating) != len(set(future_heating))
                or not set(future_heating) <= set(self.served_zones)):
            raise ValueError('Budoucí vytápění musí patřit doloženým jedinečným odběrům solární soustavy.')
        if self.served_zone_ids is not None and (
                self.zone_id not in self.served_zone_ids or len(set(self.served_zone_ids)) != len(self.served_zone_ids)
                or self.zonal_distribution_basis is None):
            raise ValueError('Společná solární distribuce vyžaduje jedinečné zóny včetně vlastníka a doložený rozpis.')
        if self.served_zone_ids is None and self.zonal_distribution_basis is not None:
            raise ValueError('Doklad společné solární distribuce vyžaduje více odběrných zón.')
        if system.backup_pipe_loss_factor and self.backup_pipe_loss_basis is None:
            raise ValueError('Nenulová ztráta záložního potrubí vyžaduje doloženou samostatnou hranici podle rovnice 42.')
        if system.recoverable_loss_fraction:
            if self.recoverable_heat_basis is None:
                raise ValueError('Nenulový podíl vratného tepla vyžaduje doložený zdroj podle rovnice 43.')
            if system.storage_ambient is None or system.storage_ambient.location != 'HS':
                raise ValueError('Vratné teplo vyžaduje zásobník v téže vytápěné zóně.')
        explicit_recovery = bool(system.recoverable_loss_fraction and self.served_zone_ids is not None
                                 and not self.serves_heating)
        if explicit_recovery:
            if (self.recovery_heating_zone_ids is None or self.recovery_heating_basis is None
                    or len(set(self.recovery_heating_zone_ids)) != len(self.recovery_heating_zone_ids)):
                raise ValueError('Vratné teplo pro více odběrných zón vyžaduje doložené připojené otopné okruhy.')
        elif self.recovery_heating_zone_ids is not None or self.recovery_heating_basis is not None:
            raise ValueError('Samostatný doklad otopných okruhů patří vícezónové solární soustavě pouze pro TV s vratným teplem.')
        if system.layout == 'SER' and system.backup_volume_l:
            raise ValueError('Sériová solární soustava nepoužívá záložní část solárního zásobníku.')
        if system.layout == 'PAR' and (not system.backup_volume_l or not system.backup_control_factor):
            raise ValueError('Paralelní solární TV vyžaduje účinný záložní objem.')
        expected_services = self.method2.months[0].services.keys()
        for month in self.method2.months:
            if month.services.keys() != expected_services:
                raise ValueError('Solární soustava vyžaduje stejný výčet služeb pro všech 12 měsíců.')
        if self.has_backup_auxiliary and self.backup_auxiliary_basis is None:
            raise ValueError('Nominální pomocná elektřina zálohy vyžaduje vlastní doloženou hranici podle rovnice 46.')
        if self.has_backup_thermal_loss and self.backup_thermal_loss_basis is None:
            raise ValueError('Nominální tepelné ztráty zálohy vyžadují vlastní doloženou hranici podle rovnice 48.')
        return self


class MonthlySolarDhwMethod1(Model):
    zone_id: str = Field(min_length=1, max_length=100)
    method1: penb_solar_thermal_method1.Request
    served_zone_ids: list[str] | None = Field(default=None, min_length=2, max_length=100,
        exclude_if=lambda value: value is None)
    zonal_distribution_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Doklad společné solární distribuce podle měsíčních tepelných potřeb TV a přiřazení '
                    'zbývajících toků fyzickému vlastníkovi při nulovém odběru.')
    backup_storage_loss_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Pro PAR doložený Qaux,net ze zkoušky na vstupu do zásobníku, který již zahrnuje ztrátu '
                    'jeho záložní části Eq9, před účinností zdroje a mimo samostatný záložní okruh.')
    backup_pipe_loss_basis: Basis | None = Field(default=None,
        description='Samostatný okruh Eq10 mimo účinnost zálohy a rozvod TV.')
    backup_auxiliary_basis: Basis | None = Field(default=None,
        description='Samostatná pomocná elektřina zálohy Eq12 mimo ostatní spotřebu pomocných zařízení.')
    backup_auxiliary_source_id: str | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='Vlastník celého pomocného portu TV Eq12 včetně pohotovosti TV, odděleného od H a čerpadla soláru.')
    backup_thermal_loss_basis: Basis | None = Field(default=None,
        description='Samostatné tepelné ztráty záložního zdroje Eq13 mimo účinnost a ostatní ztráty.')
    backup_thermal_loss_source_id: str | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='Výslovný vlastník samostatné ztráty Eq13 mezi společnými zdroji; '
                    'jeho výkon i čas se rezervují před rozdělením zbývající potřeby.')
    recoverable_heat_basis: Basis | None = Field(default=None,
        description='Vratná část Eq11 do zóny umístění soustavy mimo ostatní vnitřní zisky.')

    @property
    def served_zones(self):
        return self.served_zone_ids if self.served_zone_ids is not None else [self.zone_id]

    @property
    def active_boundaries(self):
        return {
            key: (operand, row_key, equation)
            for active, key, operand, row_key, equation in (
                (self.method1.layout == 'PAR', 'backup_storage_loss_basis',
                 'solar_backup_store_exchange_kwh', 'backup_storage_loss_kwh', 9),
                (self.method1.backup_pipe_loss_factor, 'backup_pipe_loss_basis',
                 'solar_backup_pipe_loss_kwh', 'backup_pipe_loss_kwh', 10),
                (any(row.nominal_backup_auxiliary_kwh for row in self.method1.periods), 'backup_auxiliary_basis',
                 'solar_backup_auxiliary_electricity_kwh', 'backup_auxiliary_kwh', 12),
                (any(row.nominal_backup_losses_kwh for row in self.method1.periods), 'backup_thermal_loss_basis',
                 'solar_backup_thermal_loss_kwh', 'backup_losses_kwh', 13),
                (self.method1.recovery_fraction, 'recoverable_heat_basis',
                 'solar_recoverable_heat_kwh', 'recoverable_loss_kwh', 11),
            )
            if active
        }

    @model_validator(mode='after')
    def separate_boundaries(self):
        if self.served_zone_ids is not None and (
                self.zone_id not in self.served_zone_ids or len(set(self.served_zone_ids)) != len(self.served_zone_ids)
                or self.zonal_distribution_basis is None):
            raise ValueError('Metoda 1 vyžaduje jedinečné zóny včetně vlastníka a doložený rozpis společné distribuce TV.')
        if self.served_zone_ids is None and self.zonal_distribution_basis is not None:
            raise ValueError('Doklad společné distribuce metody 1 vyžaduje více odběrných zón TV.')
        if len(self.method1.periods) != 12:
            raise ValueError('Zapojení metody 1 do měsíční bilance vyžaduje dvanáct měsíců přípravy TV.')
        if (self.method1.layout == 'PAR') != (self.backup_storage_loss_basis is not None):
            raise ValueError('Pouze PAR vyžaduje doloženou zkušební hranici Qaux,net zahrnující ztrátu zásobníku Eq9.')
        for key, (_, _, equation) in self.active_boundaries.items():
            if getattr(self, key) is None:
                raise ValueError(f'Nenulový tok metody 1 podle rovnice {equation} vyžaduje samostatný doložený podklad.')
        return self


class SharedServiceZones(Model):
    source_basis: Basis
    heating: list[str] = Field(max_length=100)
    dhw: list[str] = Field(max_length=100)
    standby_owner_by_service: dict[Literal['heating','dhw'], str] = Field(
        default_factory=dict, exclude_if=lambda value:not value)

    @model_validator(mode='after')
    def unique_ports(self):
        if not (self.heating or self.dhw) or any(len(ids) != len(set(ids)) for ids in (self.heating,self.dhw)):
            raise ValueError('Společný zdroj vyžaduje alespoň jeden jedinečný odběr podle služby.')
        if any(zid not in getattr(self,use) for use,zid in self.standby_owner_by_service.items()):
            raise ValueError('Vlastník pohotovostní energie musí být připojen ke stejné službě.')
        return self


class Building(Model):
    method: Literal['reviewed-monthly-continuous-heating-fixed-interzone-v1']
    applicability_basis: Basis
    temperature_boundary: Literal['both_zones_continuously_maintained_at_their_declared_setpoints',
        'connected_zones_share_occupied_and_unoccupied_intervals', 'documented_joint_occupancy_calendar']
    occupancy_calendar: list[OccupancyCalendarMonth] = Field(default_factory=list, max_length=12,
        exclude_if=lambda value: not value)
    zones: dict[str, Zone] = Field(min_length=1, max_length=100)
    partitions: list[Partition] = Field(max_length=4950)
    monthly_coupling: penb_monthly_boundaries.Coupling | None = Field(
        default=None, exclude_if=lambda value: value is None)
    external_unconditioned: dict[str, penb_monthly_boundaries.Neighbour] = Field(
        default_factory=dict, max_length=100, exclude_if=lambda value: not value)
    dhw_loss_recovery_by_owner: dict[str,WaterLossRecovery] | None = Field(default=None,exclude_if=lambda v:v is None)
    dhw_physical_losses_by_owner: dict[str,list[MonthlyWaterComponent]] | None = Field(default=None,exclude_if=lambda v:v is None)
    heating_pipes_by_owner: dict[str,list[MonthlyHeatingPipe]] | None = Field(default=None,exclude_if=lambda v:v is None)
    heating_pumps_by_owner: dict[str,list[MonthlyHeatingPump]] | None = Field(default=None,exclude_if=lambda v:v is None)
    dhw_pumps_by_owner: dict[str,list[MonthlyWaterPump]] | None = Field(default=None,exclude_if=lambda v:v is None)
    shared_supply: penb_shared_supply.Supply | None = None
    shared_service_zones: SharedServiceZones | None = Field(default=None, exclude_if=lambda value:value is None,
        description='Doložené napojení vytápění a TV na společnou výrobu. Ostatní služby mají vlastní účet.')
    shared_source_availability: dict[str, MonthlySourceAvailability] = Field(
        default_factory=dict, exclude_if=lambda value: not value)
    shared_generation_auxiliary_allocation: MonthlyGenerationAuxiliaryAllocation | None = Field(
        default=None, exclude_if=lambda value: value is None)
    solar_thermal: MonthlySolarDhw | None = Field(default=None, exclude_if=lambda value: value is None)
    solar_thermal_method1: MonthlySolarDhwMethod1 | None = Field(default=None, exclude_if=lambda value: value is None)
    shared_standby_owner_zone: str | None = None
    shared_heating_transfer: dict[str, IndependentHeatingTransfer] | None = None
    independent_heating_transfer: dict[str, IndependentHeatingTransfer] | None = Field(
        default=None, exclude_if=lambda v:v is None,
        description='Explicit emission/distribution operands. Heating efficiency is generator-only for these owners.')

    def shared_owners(self):
        if self.shared_supply is None:
            return {'heating': set(), 'dhw': set()}
        boundary = self.shared_service_zones
        return ({'heating': set(boundary.heating), 'dhw': set(boundary.dhw)} if boundary is not None
                else {'heating': set(self.zones), 'dhw': set(self.zones)})

    def validate_solar_method1_boundary(self):
        solar = self.solar_thermal_method1
        if self.solar_thermal is not None:
            raise ValueError('Metoda 1 vyžaduje jediný způsob účtování solární termiky.')
        if solar.served_zone_ids is not None and self.shared_supply is None:
            raise ValueError('Více odběrných zón TV metody 1 vyžaduje společnou zálohu.')
        active_auxiliary = 'backup_auxiliary_basis' in solar.active_boundaries
        if solar.backup_auxiliary_source_id is not None and (self.shared_supply is None or not active_auxiliary):
            raise ValueError('Vlastník rovnice 12 vyžaduje společnou zálohu s nenulovým doloženým účtem TV.')
        active_thermal_loss = 'backup_thermal_loss_basis' in solar.active_boundaries
        if solar.backup_thermal_loss_source_id is not None and (self.shared_supply is None or not active_thermal_loss):
            raise ValueError('Vlastník rovnice 13 vyžaduje společnou zálohu s nenulovou doloženou tepelnou ztrátou.')
        if self.shared_supply is not None:
            if active_auxiliary:
                source = next((entry for entry in self.shared_supply.sources if entry.id == solar.backup_auxiliary_source_id), None)
                dhw_owners = {zid for zid, zone in self.zones.items() if zone.services and zone.services.dhw}
                if (source is None or source.kind not in ('boiler', 'resistance') or source.boiler is not None
                        or dhw_owners != set(solar.served_zones) or self.shared_generation_auxiliary_allocation is None):
                    raise ValueError('Rovnice 12 společné zálohy vyžaduje výslovné ID kotle nebo odporového zdroje, '
                                     'všechny odběrné zóny TV v téže solární soustavě a rozdělení pomocné elektřiny podle rovnice 30.')
            if active_thermal_loss:
                source = next((entry for entry in self.shared_supply.sources
                    if entry.id == solar.backup_thermal_loss_source_id), None) if solar.backup_thermal_loss_source_id else (
                        self.shared_supply.sources[0] if len(self.shared_supply.sources) == 1 else None)
                if source is None or source.kind not in ('boiler', 'resistance') or source.boiler is not None:
                    raise ValueError('Rovnice 13 společné zálohy vyžaduje určený kotel nebo odporový zdroj '
                                     'bez souběžného podrobného modelu jeho ztrát; při více zdrojích doložte ID vlastníka.')
        if not set(solar.served_zones) <= self.zones.keys() or any(zone.services is None for zone in self.zones.values()):
            raise ValueError('Metoda 1 vyžaduje doložené odběrné zóny a úplné vstupy služeb všech zón.')
        for zone_id in solar.served_zones:
            water = self.zones[zone_id].services.dhw
            if (water is None or any(water.supply.auxiliary_electricity_kwh)
                    or any(water.unrecovered_storage_and_distribution_kwh)
                    or water.documented_full_month_loss_modes
                    or zone_id in (self.dhw_loss_recovery_by_owner or {})
                    or zone_id in (self.dhw_physical_losses_by_owner or {})
                    or zone_id in (self.dhw_pumps_by_owner or {})):
                raise ValueError('Metoda 1 vyžaduje službu TV bez souběžně započtených ztrát a pomocné elektřiny TV.')
        zone = self.zones[solar.zone_id]
        if solar.method1.climate_basis != zone.climate_basis or any(
                period.hours != climate.hours or not math.isclose(period.outdoor_temperature_c, climate.temperature_c,
                rel_tol=0., abs_tol=1e-8)
                for period, climate in zip(solar.method1.periods, zone.climate, strict=True)):
            raise ValueError('Metoda 1 vyžaduje shodný klimatický podklad, kalendář a venkovní teploty.')
        if solar.method1.recovery_fraction and (
                solar.method1.storage_location != 'HS' or zone.unoccupied_months or zone.heating_intermittency
                or solar.zone_id in (self.heating_pipes_by_owner or {})
                or solar.zone_id in (self.heating_pumps_by_owner or {})
                or not math.isclose(solar.method1.heated_room_temperature_c, zone.heating_setpoint_c,
                                    rel_tol=0., abs_tol=1e-8)):
            raise ValueError('Rovnice 11 vyžaduje spojitě vytápěnou zónu s odpovídající teplotou a bez souběžného podrobného rozvodu H.')

    @model_validator(mode='after')
    def shared_boundaries(self):
        penb_monthly_boundaries.validate(self)
        pairs = set()
        first = next(iter(self.zones.values()))
        for zone in self.zones.values():
            if zone.climate_basis != first.climate_basis or any(
                a.temperature_c != b.temperature_c for a, b in zip(zone.climate, first.climate)
            ):
                raise ValueError('Zóny jedné budovy musí používat společný zdroj a měsíční venkovní teploty.')
        if self.solar_thermal_method1 is not None:
            self.validate_solar_method1_boundary()
        solar = self.solar_thermal
        if solar is not None:
            owner = solar.zone_id
            if not set(solar.served_zones) <= self.zones.keys():
                raise ValueError('Měsíční solární předehřev vyžaduje doložené zóny odběru včetně vlastníka.')
            if solar.served_zone_ids is not None and self.shared_supply is None:
                raise ValueError('Více odběrných zón solární soustavy vyžaduje společnou zálohu.')
            if any(zone.services is None for zone in self.zones.values()):
                raise ValueError('Měsíční solární bilance vyžaduje úplné vstupy služeb všech zón.')
            if solar.backup_auxiliary_source_id is not None and (self.shared_supply is None or not solar.has_backup_auxiliary):
                raise ValueError('Vlastník rovnice 46 vyžaduje společnou zálohu s doloženou nenulovou pomocnou elektřinou.')
            if solar.backup_thermal_loss_source_id is not None and (self.shared_supply is None or not solar.has_backup_thermal_loss):
                raise ValueError('Vlastník rovnice 48 vyžaduje společnou zálohu s doloženou nenulovou tepelnou ztrátou.')
            if self.shared_supply is not None:
                sources = {source.id: source for source in self.shared_supply.sources}
                if solar.has_backup_thermal_loss and (
                        (solar.backup_thermal_loss_source_id is not None
                         and solar.backup_thermal_loss_source_id not in sources)
                        or (solar.backup_thermal_loss_source_id is None and len(sources) != 1)):
                    raise ValueError('Rovnice 48 vyžaduje platné ID doloženého vlastníka tepelných ztrát. '
                                     'U více zdrojů musí být ID výslovně zadané.')
                if solar.has_backup_auxiliary:
                    source = sources.get(solar.backup_auxiliary_source_id) if solar.backup_auxiliary_source_id else (
                        self.shared_supply.sources[0] if len(sources) == 1 else None)
                    if source is None:
                        raise ValueError('Rovnice 46 vyžaduje platné ID doloženého vlastníka pomocné elektřiny. '
                                         'U více zdrojů musí být ID výslovně zadané.')
                    if (self.shared_generation_auxiliary_allocation is None
                            or source.auxiliary_active_w or source.auxiliary_standby_w
                            or source.kind not in ('boiler', 'resistance')
                            or set(solar.served_zones) != self.zones.keys()
                            or not solar.serves_heating
                            or solar.serves_dhw != any(zone.services.dhw is not None for zone in self.zones.values())):
                        raise ValueError('Rovnice 46 vyžaduje výhradní pomocnou elektřinu společného kotle nebo odporového zdroje, '
                                         'všechny služby a zóny v solární soustavě a rozdělení podle rovnice 30.')
            transfer = self.shared_heating_transfer if self.shared_supply is not None else self.independent_heating_transfer
            if solar.recovery_heating_zone_ids is not None and (
                    not set(solar.recovery_heating_zone_ids) <= self.zones.keys()
                    or not set(solar.recovery_heating_zone_ids) <= (transfer or {}).keys()):
                raise ValueError('Otopné okruhy pro rovnici 43 vyžadují existující zóny a doložený společný rozvod vytápění.')
            detailed_heating = (self.heating_pipes_by_owner or {}).keys() | (self.heating_pumps_by_owner or {}).keys()
            for zone_id in solar.served_zones:
                services = self.zones[zone_id].services
                water = services.dhw
                if solar.serves_dhw and (water is None or any(water.supply.auxiliary_electricity_kwh)
                        or any(water.unrecovered_storage_and_distribution_kwh)
                        or water.documented_full_month_loss_modes
                        or zone_id in (self.dhw_loss_recovery_by_owner or {})
                        or zone_id in (self.dhw_physical_losses_by_owner or {})
                        or zone_id in (self.dhw_pumps_by_owner or {})):
                    raise ValueError('Měsíční solární předehřev vyžaduje službu TV bez souběžně započtených ztrát a pomocné elektřiny TV.')
                if solar.serves_heating and ((zone_id not in (transfer or {}) and zone_id not in solar.future_heating_zone_ids)
                        or any(services.heating.auxiliary_electricity_kwh) or zone_id in detailed_heating):
                    raise ValueError('Kombinovaná solární soustava vyžaduje samostatně doložený rozvod a sdílení vytápění bez dalších ztrát a pomocné elektřiny zdroje.')
            zone = self.zones[owner]
            if solar.method2.system.recoverable_loss_fraction and (
                    zone.unoccupied_months or zone.heating_intermittency or owner in detailed_heating
                    or not math.isclose(solar.method2.system.storage_ambient.heated_room_temperature_c,
                                        zone.heating_setpoint_c, abs_tol=1e-8, rel_tol=0.)):
                raise ValueError('Vratné teplo solární přípravy TV vyžaduje spojitě vytápěnou zónu se shodnou teplotou zásobníku a bez souběžného podrobného rozvodu H.')
            for solar_month, climate, hours in zip(solar.method2.months, zone.climate, penb_solar_thermal15316.HOURS, strict=True):
                if climate.hours != hours or not math.isclose(
                        solar_month.outdoor_temperature_c, climate.temperature_c, rel_tol=0., abs_tol=1e-8):
                    raise ValueError('Měsíční solární předehřev vyžaduje shodný kalendář a venkovní teploty.')
        for partition in self.partitions:
            pair = frozenset((partition.zone_a, partition.zone_b))
            if len(pair) != 2 or not pair <= self.zones.keys() or pair in pairs:
                raise ValueError('Každá příčka vyžaduje jedinečnou dvojici existujících různých zón.')
            pairs.add(pair)
        for owner,recovery in (self.dhw_loss_recovery_by_owner or {}).items():
            zone=self.zones.get(owner)
            if zone is None or zone.services is None or zone.services.dhw is None:
                raise ValueError('Hrubá ztráta musí mít skutečného vlastníka služby TV.')
            if (any(zone.services.dhw.unrecovered_storage_and_distribution_kwh)
                    or zone.services.dhw.documented_full_month_loss_modes):
                raise ValueError('Hrubou ztrátu TV nelze přičíst k dříve zadané ztrátě stejné soustavy.')
            if not recovery.recoverable_fraction_by_receiving_zone.keys()<=self.zones.keys():
                raise ValueError('Vratné teplo TV odkazuje na neexistující zónu.')
        seen_components=set()
        for owner,components in (self.dhw_physical_losses_by_owner or {}).items():
            zone=self.zones.get(owner)
            if zone is None or zone.services is None or zone.services.dhw is None or not components:
                raise ValueError('Fyzický soupis ztrát vyžaduje vlastníka služby TV a alespoň jednu součást.')
            if (owner in (self.dhw_loss_recovery_by_owner or {})
                    or any(zone.services.dhw.unrecovered_storage_and_distribution_kwh)
                    or zone.services.dhw.documented_full_month_loss_modes):
                raise ValueError('Fyzický soupis ztrát TV nahrazuje ručně zadané ztráty stejného vlastníka.')
            for component in components:
                if component.id in seen_components:
                    raise ValueError('Součást TV nesmí být v měsíční bilanci započtena dvakrát.')
                seen_components.add(component.id)
                if component.receiving_zone is not None and component.receiving_zone not in self.zones:
                    raise ValueError('Příjemce vratných ztrát fyzické součásti TV neexistuje.')
                if isinstance(component, MonthlyWaterStub) and component.unoccupied_full_month_tap_count:
                    modes = {m.month for m in zone.unoccupied_months}
                    if not component.unoccupied_full_month_tap_count.keys() <= modes:
                        raise ValueError('Odběry slepé větve při neobsazenosti vyžadují doložený měsíc neobsazenosti.')
                    water = zone.services.dhw
                    for month, entry in component.unoccupied_full_month_tap_count.items():
                        occupied_draw = water.drawn_l[month-1]
                        vacant_draw = water.unoccupied_full_month_drawn_l.get(month, occupied_draw)
                        if ((component.monthly_tap_count[month-1] and not occupied_draw)
                                or (entry.tap_count and not vacant_draw)):
                            raise ValueError('Kladný počet odběrů slepé větve vyžaduje odběr TV v daném režimu.')
                    if (component.recoverable_fraction and component.receiving_zone != owner
                            and self.temperature_boundary != 'documented_joint_occupancy_calendar'):
                        raise ValueError('Vratné ztráty do jiné zóny vyžadují společný kalendář neobsazenosti.')
                if isinstance(component,MonthlyWaterLossComponent) and any(
                    h>m.hours for h,m in zip(component.operating_hours,zone.climate)
                ):
                    raise ValueError('Provozní hodiny součásti TV přesahují dobu měsíce.')
                if isinstance(component, MonthlyWaterLossComponent) and component.unoccupied_full_month_operation:
                    modes = {m.month for m in zone.unoccupied_months}
                    if any(month not in modes or entry.operating_hours > zone.climate[month-1].hours
                           for month,entry in component.unoccupied_full_month_operation.items()):
                        raise ValueError('Provoz součásti TV při neobsazenosti vyžaduje doložený měsíc a platnou dobu.')
                    if isinstance(component, MonthlyWaterPipe):
                        for month, profile in component.unoccupied_full_month_cooldown.items():
                            operation = component.unoccupied_full_month_operation[month]
                            duration = operation.operating_hours+math.fsum(
                                group.duration_h*group.count for group in profile.intervals)
                            if (not math.isclose(duration, zone.climate[month-1].hours, abs_tol=1e-8, rel_tol=0.)
                                    or (profile.intervals and profile.initial_water_c < operation.mean_surroundings_c)):
                                raise ValueError('Provoz a odstávky při neobsazenosti musí pokrýt měsíc a zachovat nezáporné ztráty.')
                        if component.heat_source == 'electric_trace' and any(
                                entry.operating_hours != zone.climate[month-1].hours
                                for month,entry in component.unoccupied_full_month_operation.items()):
                            raise ValueError('Doprovodný ohřev vyžaduje nepřetržité udržování i při neobsazenosti.')
                    if (component.recoverable_fraction and component.receiving_zone != owner
                            and self.temperature_boundary != 'documented_joint_occupancy_calendar'):
                        raise ValueError('Vratné ztráty do jiné zóny vyžadují společný kalendář neobsazenosti.')
                if isinstance(component,MonthlyWaterPipe) and component.heat_source=='electric_trace' and any(
                    h!=m.hours for h,m in zip(component.operating_hours,zone.climate)
                ):
                    raise ValueError('Elektrický doprovodný ohřev vyžaduje udržování teploty po celý měsíc.')
                if isinstance(component,MonthlyWaterPipe) and component.cooldown is not None:
                    for month,active,groups in zip(zone.climate,component.operating_hours,component.cooldown.intervals_by_month):
                        duration=active+math.fsum(group.duration_h*group.count for group in groups)
                        if not math.isclose(duration,month.hours,abs_tol=1e-8,rel_tol=0.):
                            raise ValueError('Provoz a odstávky potrubí musí pokrýt měsíc bez překryvu.')
        for owner,pumps in (self.dhw_pumps_by_owner or {}).items():
            zone=self.zones.get(owner)
            if zone is None or zone.services is None or zone.services.dhw is None or not pumps:
                raise ValueError('Čerpadlo musí mít vlastníka služby TV.')
            if any(zone.services.dhw.supply.auxiliary_electricity_kwh):
                raise ValueError('Čerpadlo TV nelze kombinovat s nerozlišenou pomocnou elektřinou TV.')
            for pump in pumps:
                if pump.id in seen_components:
                    raise ValueError('Součást TV nesmí být v měsíční bilanci započtena dvakrát.')
                seen_components.add(pump.id)
                if pump.room_zone_id is not None and pump.room_zone_id not in self.zones:
                    raise ValueError('Příjemce vratného tepla čerpadla TV neexistuje.')
                if any(h>m.hours for h,m in zip(pump.operating_hours,zone.climate)):
                    raise ValueError('Provoz čerpadla TV přesahuje dobu měsíce.')
                pump.validate_occupancy(owner, zone, self.temperature_boundary)
        independent = self.independent_heating_transfer or {}
        shared_owners = self.shared_owners()
        if independent.keys() & shared_owners['heating'] or any(
                owner not in self.zones or self.zones[owner].services is None for owner in independent):
            raise ValueError('Samostatný rozvod vyžaduje doložené vlastníky samostatných zdrojů vytápění.')
        transfers = {**(self.shared_heating_transfer or {}), **independent}
        for owner, pipes in (self.heating_pipes_by_owner or {}).items():
            transfer = transfers.get(owner)
            if owner not in self.zones or transfer is None or transfer.distribution_efficiency != 1. or not pipes:
                raise ValueError('Podrobný otopný rozvod vyžaduje oddělenou výrobu a nahrazuje souhrnnou účinnost rozvodu.')
            for pipe in pipes:
                if pipe.id in seen_components:
                    raise ValueError('Součást rozvodu nesmí být započtena ve více službách.')
                seen_components.add(pipe.id)
                if pipe.receiving_zone is not None and pipe.receiving_zone not in self.zones:
                    raise ValueError('Příjemce vratných ztrát otopného rozvodu neexistuje.')
                zone = self.zones[owner]
                if pipe.unoccupied_full_month_operation:
                    modes = {mode.month for mode in zone.unoccupied_months}
                    if any(month not in modes or operation.operating_hours > zone.climate[month-1].hours
                           for month, operation in pipe.unoccupied_full_month_operation.items()):
                        raise ValueError('Otopné potrubí při neobsazenosti vyžaduje doložený měsíc a platnou dobu.')
                    if (pipe.recoverable_fraction and pipe.receiving_zone != owner
                            and self.temperature_boundary != 'documented_joint_occupancy_calendar'):
                        raise ValueError('Vratné ztráty otopného potrubí do jiné zóny vyžadují společný kalendář.')
                    for month, profile in pipe.unoccupied_full_month_cooldown.items():
                        operation = pipe.unoccupied_full_month_operation[month]
                        total = operation.operating_hours+math.fsum(g.duration_h*g.count for g in profile.intervals)
                        if (not math.isclose(total, zone.climate[month-1].hours, abs_tol=1e-8, rel_tol=0.)
                                or (profile.intervals and profile.initial_water_c < operation.mean_surroundings_c)):
                            raise ValueError('Odstávky otopného potrubí při neobsazenosti musí pokrýt měsíc a zachovat nezáporné ztráty.')
                for index, month in enumerate(self.zones[owner].climate):
                    hours = pipe.operating_hours[index]
                    if hours > month.hours:
                        raise ValueError('Provoz otopného rozvodu přesahuje dobu měsíce.')
                    if pipe.cooldown is not None:
                        groups = pipe.cooldown.intervals_by_month[index]
                        total = hours + math.fsum(group.duration_h*group.count for group in groups)
                        if not math.isclose(total, month.hours, abs_tol=1e-8, rel_tol=0.):
                            raise ValueError('Provoz a odstávky otopného rozvodu musí pokrýt měsíc bez překryvu.')
        for owner, pumps in (self.heating_pumps_by_owner or {}).items():
            zone = self.zones.get(owner)
            if zone is None or zone.services is None or not pumps:
                raise ValueError('Čerpadlo vytápění musí mít vlastníka služby vytápění.')
            if any(zone.services.heating.auxiliary_electricity_kwh):
                raise ValueError('Čerpadlo vytápění nahrazuje nerozlišenou pomocnou elektřinu vytápění.')
            for pump in pumps:
                if pump.id in seen_components:
                    raise ValueError('Čerpadlo nesmí být započteno ve více službách.')
                seen_components.add(pump.id)
                if pump.room_zone_id is not None and pump.room_zone_id not in self.zones:
                    raise ValueError('Příjemce vratného tepla čerpadla vytápění neexistuje.')
                if any(h > m.hours for h, m in zip(pump.operating_hours, zone.climate)):
                    raise ValueError('Provoz čerpadla vytápění přesahuje dobu měsíce.')
                pump.validate_occupancy(owner, zone, self.temperature_boundary)
                if pump.to_water_fraction and owner not in transfers:
                    raise ValueError('Teplo čerpadla do otopné vody vyžaduje oddělený rozvod a výrobu.')
        if self.shared_supply is not None:
            if self.shared_service_zones is not None:
                served = shared_owners['heating'] | shared_owners['dhw']
                if (not served <= self.zones.keys() or self.shared_standby_owner_zone not in served
                        or any(not self.zones[zid].services or self.zones[zid].services.dhw is None
                               for zid in shared_owners['dhw'])):
                    raise ValueError('Společná výroba musí mít platné zóny odběru a vlastníka pohotovostní spotřeby.')
                for solar_plant in (self.solar_thermal,self.solar_thermal_method1):
                    if solar_plant is not None and any(
                            getattr(solar_plant,'serves_'+use,use=='dhw')
                            and not set(solar_plant.served_zones) <= shared_owners[use]
                            for use in shared_owners):
                        raise ValueError('Solární soustava se společným dohřevem musí napájet příslušné odběry téže výroby.')
            allocation = self.shared_generation_auxiliary_allocation
            if (allocation is not None and any(mode in ('dhw', 'heating_and_dhw') for mode in allocation.active_services_by_month)
                    and not any(self.zones[zid].services and self.zones[zid].services.dhw for zid in shared_owners['dhw'])):
                raise ValueError('Kalendář pomocné energie uvádí přípravu TV bez doložené služby.')
            if (allocation is not None and not shared_owners['heating']
                    and any(mode in ('heating','heating_and_dhw') for mode in allocation.active_services_by_month)):
                raise ValueError('Kalendář pomocné energie uvádí vytápění bez doloženého odběru společného zdroje.')
            sources = {source.id: source for source in self.shared_supply.sources}
            for source_id, calendar in self.shared_source_availability.items():
                source = sources.get(source_id)
                if source is None:
                    raise ValueError('Kalendář zdroje vyžaduje existující společný zdroj.')
                if (calendar.heating_efficiency is not None or calendar.dhw_efficiency is not None) and (
                        source.kind != 'boiler' or source.boiler is not None):
                    raise ValueError('Měsíční účinnosti lze doložit pouze pro společný kotel bez podrobné kotlové metody.')
                if calendar.available_hours is not None and source.available_hours != 1.:
                    raise ValueError('Kalendář dostupných hodin vyžaduje jednotkový podíl dostupnosti zdroje.')
                if calendar.available_hours is not None and any(
                    hours > month.hours for hours, month in zip(calendar.available_hours, first.climate)
                ):
                    raise ValueError('Dostupnost společného zdroje přesahuje dobu měsíce.')
            if self.shared_standby_owner_zone not in self.zones:
                raise ValueError('Sdílený zdroj vyžaduje vlastníka pohotovostní spotřeby.')
            if any(zone.services is None for zone in self.zones.values()):
                raise ValueError('Sdílený zdroj vyžaduje měsíční služby všech zón.')
            if self.shared_heating_transfer is not None and (
                    not self.shared_heating_transfer.keys() <= shared_owners['heating'] or (
                    self.shared_service_zones is None and self.shared_heating_transfer.keys() != shared_owners['heating'])):
                raise ValueError('Rozvod a sdílení společného vytápění musí odpovídat připojeným zónám.')
            ports = [self.zones[zid].services.heating for zid in shared_owners['heating']]
            ports.extend(self.zones[zid].services.dhw.supply for zid in shared_owners['dhw']
                         if self.zones[zid].services.dhw is not None)
            if any(port.efficiency != 1. or any(port.auxiliary_electricity_kwh) for port in ports):
                raise ValueError('Výrobu a pomocnou elektřinu musí u připojených odběrů vlastnit společná soustava.')
            for source in self.shared_supply.sources:
                if source.boiler is not None or any(
                    isinstance(getattr(source, key), list) for key in
                    ('heating_available_kw', 'dhw_available_kw', 'available_hours', 'standby_heating_fraction')
                ):
                    raise ValueError('Měsíční sdílení používá zdroje s konstantními výkony a doloženou dostupností.')
                if source.kind == 'heat_pump' and source.seasonal_heat_pump is None:
                    raise ValueError('Měsíční sdílené TČ vyžaduje doložené provozní faktory služeb.')
        elif (self.shared_standby_owner_zone is not None or self.shared_heating_transfer is not None or self.shared_service_zones is not None
                or self.shared_source_availability or self.shared_generation_auxiliary_allocation is not None):
            raise ValueError('Společný rozvod a pohotovostní spotřeba vyžadují sdílený zdroj.')
        return self


class MonthlyHygienicAirflow(Model):
    source_basis: Basis
    occupied_m3_h: MonthSeries
    unoccupied_m3_h: dict[Annotated[int, Field(ge=1, le=12)],
                           Annotated[float, Field(strict=True, ge=0, le=1e7)]] = Field(
                               default_factory=dict, max_length=12)

    def check(self, zone_id, zone, *, allow_higher_mechanical_flow=False):
        vacant = {month.month: month for month in zone.unoccupied_months}
        if vacant.keys() != self.unoccupied_m3_h.keys():
            raise ValueError('Hygienický průtok musí pokrýt všechny měsíce neobsazenosti zóny '+zone_id+'.')
        modes = [*zip(zone.operation, self.occupied_m3_h),
                 *((row, self.unoccupied_m3_h[month]) for month, row in vacant.items())]
        for row, required in modes:
            natural = row.natural_ventilation
            natural_flow = natural.incremental_outdoor_flow_m3_h if natural else 0.
            supplied = row.mechanical_flow_m3_h + natural_flow
            if allow_higher_mechanical_flow and supplied > required and natural_flow <= required:
                continue
            if not math.isclose(supplied, required, rel_tol=1e-10, abs_tol=1e-8):
                raise ValueError(f'Hygienický průtok zóny {zone_id} v měsíci {row.month} neodpovídá typickému užívání.')


class MonthlyFutureLighting(Model):
    intended_profile_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis


class MonthlySolarReferenceStorage(Model):
    physical_storage_id: str = Field(min_length=1,max_length=100)
    volume_l: float = Field(gt=0.,le=1e7,strict=True)
    ambient_zone_id: str | None = Field(min_length=1,max_length=100)
    standby_loss_share: float = Field(gt=0.,le=1.,strict=True)
    recovery_fraction: float = Field(ge=0.,le=1.,strict=True)

    @model_validator(mode='after')
    def recovery_location(self):
        if self.recovery_fraction and self.ambient_zone_id is None:
            raise ValueError('Vratná ztráta solárního zásobníku vyžaduje příjemce tepla.')
        return self


class MonthlyFutureThermalOperation(Model):
    source_basis: Basis
    existing_shared_generator: bool = Field(default=False, strict=True, exclude_if=lambda value: not value,
        description='Společný instalovaný zdroj je doložen včetně napojení služby v hodnocené budově.')
    existing_solar_heating: bool = Field(default=False,strict=True,exclude_if=lambda value:not value,
        description='Existující solární výroba a záloha napájejí budoucí koncové vytápění.')
    existing_solar_dhw_storage: Literal['part_of_solar_plant', 'separate_downstream', 'non_dhw_solar_buffer'] | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description='Doložené napojení budoucího odběru TV na solární výrobu. Hranice určí vlastníka stálé ztráty zásobníku.')
    solar_reference_storage: MonthlySolarReferenceStorage | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Stávající solární zásobník TV, který je odlišný od navrhovaného zásobníku rozvodu.')
    auxiliary_operating_hours: dict[Literal['actual', 'classification', 'requirement'], MonthSeries] = Field(
        default_factory=dict, exclude_if=lambda value: not value)
    pipe_operating_hours: MonthSeries | None = Field(default=None, exclude_if=lambda value: value is None)
    unoccupied_pipe_operating_hours: dict[Annotated[int, Field(ge=1, le=12)], Annotated[float, Field(ge=0, le=744)]] = Field(
        default_factory=dict, exclude_if=lambda value: not value)


class ComparisonZone(ReferenceLightingBasis):
    residential: bool = Field(strict=True)
    energy_reference_area_m2: float = Field(strict=True, gt=0, le=1e6)
    source_basis: Basis
    hygienic_airflow: MonthlyHygienicAirflow | None = Field(
        default=None, exclude_if=lambda value: value is None)
    higher_mechanical_airflow_basis: Basis | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Podklad regulace vyššího mechanického průtoku obytné zóny podle D.1 bodu 4.')
    future_fitout_lighting: MonthlyFutureLighting | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Podklad budoucího osvětlení podle § 4 odst. 9 písm. f) a přiřazený profil ČSN.')
    future_fitout_thermal_operations: dict[Literal['heating', 'dhw'], MonthlyFutureThermalOperation] = Field(
        default_factory=dict, exclude_if=lambda value: not value,
        description='Doložené provozní hodiny pomocných pohonů a rozvodů podle účelu, pokud je nelze odvodit z kalendáře.')

    @model_validator(mode='after')
    def one_future_lighting_reason(self):
        if self.future_fitout_lighting is not None and super().reference_lighting_source() is not None:
            raise ValueError('Pro budoucí osvětlení nelze současně zadat jiný právní důvod převzetí reference.')
        return self

    def reference_lighting_source(self):
        future = self.future_fitout_lighting
        return future.source_basis if future is not None else super().reference_lighting_source()

    def reference_lighting_audit(self):
        future = self.future_fitout_lighting
        if future is None:
            return super().reference_lighting_audit()
        from .penb_future_fitout import LAW

        return dict(future_fitout_source_basis=future.source_basis.model_dump(mode='json'),
            intended_profile_id=future.intended_profile_id, source_locator=LAW)


class ReferenceCase(Model):
    source_basis: Basis
    building: Building


class ReferenceWaterStorageShare(Model):
    physical_storage_id: str = Field(min_length=1,max_length=100)
    total_storage_l: float = Field(strict=True,gt=0.,le=1e6)
    standby_loss_share: float = Field(strict=True,gt=0.,le=1.)
    ambient_zone_id: str | None
    actual_monthly_standby_loss_kwh: MonthSeries | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doložená skutečná ztráta celého fyzického zásobníku po měsících.')


class ReferenceWaterLossInventory(Model):
    source_basis: Basis
    operating_boundary: Literal['continuously_hot_storage_and_inside_distribution_no_recovery',
                                'continuously_hot_storage_and_draw_only_distribution_no_recovery',
                                'continuously_hot_storage_and_inside_distribution_with_recovery',
                                'continuously_hot_storage_and_draw_only_distribution_with_recovery']
    recovery_basis: Basis | None = Field(default=None,exclude_if=lambda v:v is None)
    storage_recovery_by_zone: dict[str,RecoveryFraction] = Field(default_factory=dict,exclude_if=lambda v:not v)
    inside_distribution_recovery_by_zone: dict[str,RecoveryFraction] = Field(default_factory=dict,exclude_if=lambda v:not v)
    storage_volume_l: float = Field(strict=True, ge=0, le=1e6)
    physical_storage_shares: list[ReferenceWaterStorageShare] = Field(default_factory=list,max_length=100,
        exclude_if=lambda value:not value,
        description='Fyzické zásobníky a podíly ztrát zahrnuté do objemu přiřazeného této službě.')
    inside_pipe_length_m: float = Field(strict=True, ge=0, le=1e6)
    outside_pipe_length_m: float = Field(default=0., strict=True, ge=0, le=1e6, exclude_if=lambda v:v==0.)
    monthly_draw_hours: MonthSeries | None = Field(default=None, exclude_if=lambda v:v is None)
    unoccupied_full_month_draw_hours: dict[
        Annotated[int, Field(ge=1, le=12)], Annotated[float, Field(strict=True, ge=0, le=744)]
    ] = Field(default_factory=dict, max_length=12, exclude_if=lambda value: not value)

    @model_validator(mode='after')
    def operating_hours(self):
        shares = self.physical_storage_shares
        if shares and (len({item.physical_storage_id for item in shares})!=len(shares)
                or not math.isclose(math.fsum(item.total_storage_l*item.standby_loss_share for item in shares),
                                    self.storage_volume_l,rel_tol=1e-10,abs_tol=1e-8)):
            raise ValueError('Přiřazený objem TV musí odpovídat jedinečným zásobníkům a doloženým podílům jejich ztrát.')
        draw_only = '_draw_only_' in self.operating_boundary
        if draw_only != (self.monthly_draw_hours is not None) or (self.unoccupied_full_month_draw_hours and not draw_only):
            raise ValueError('Provoz rozvodu pouze při odběru vyžaduje doložené měsíční hodiny odběru.')
        recovery = self.operating_boundary.endswith('_with_recovery')
        fractions=(self.storage_recovery_by_zone,self.inside_distribution_recovery_by_zone)
        if recovery != (self.recovery_basis is not None) or recovery != any(fractions):
            raise ValueError('Referenční návrat ztrát vyžaduje doložené umístění a podíly pro zásobník nebo rozvod.')
        if any(math.fsum(v.values())>1. for v in fractions):
            raise ValueError('Referenční vratné podíly jedné součásti nesmějí přesáhnout 100 %.')
        return self


class ReferenceEfficiencies(Model):
    source_basis: Basis
    method: Literal['annex_1_table_1_heating_inside_system_boundary_and_dhw_generation']
    dhw_loss_inventory: dict[str, ReferenceWaterLossInventory] | None = None


class LightingOperatingHours(Model):
    daylight_h: float = Field(strict=True, ge=0, le=744)
    night_h: float = Field(strict=True, ge=0, le=744)


class ReferenceLighting(Model):
    source_basis: Basis
    method: Literal['monthly_reference_lighting_from_typical_use_day_and_night']
    lit_area_m2: float = Field(strict=True, gt=0, le=1e6)
    illuminance_lx: float = Field(strict=True, gt=0, le=1e5)
    daylight_operating_hours: MonthSeries
    night_operating_hours: MonthSeries
    unoccupied_full_month_hours: dict[Annotated[int, Field(ge=1, le=12)], LightingOperatingHours] = Field(
        default_factory=dict, max_length=12, exclude_if=lambda value: not value)
    monthly_redistribution: LightingRedistribution | None = Field(
        default=None, exclude_if=lambda value: value is None)
    redistribution_source_basis: Basis | None = Field(
        default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def check_annual_redistribution(self):
        if (self.monthly_redistribution is None) != (self.redistribution_source_basis is None):
            raise ValueError('Referenční redistribuce vyžaduje činitele a jejich zdroj.')
        if self.monthly_redistribution is not None:
            penb_monthly_services.redistribute_lighting(0., self.monthly_redistribution)
            if self.unoccupied_full_month_hours:
                raise ValueError('Roční redistribuci referenčního osvětlení nelze spojit se samostatnými režimy neobsazenosti.')
        return self


class ReferenceLightingSystems(Model):
    method: Literal['independent_monthly_reference_lighting_systems']
    source_basis: Basis
    systems: dict[LightingSystemId, ReferenceLighting] = Field(min_length=2, max_length=100)

class ReferenceHeatingAuxiliaryOperation(Model):
    pump_base_w: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
    pump_full_month_operating_hours: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]
    other_full_month_auxiliary_electricity_kwh: Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class ReferenceHeatingAuxiliary(Model):
    source_basis: Basis
    pump_base_definition: Literal['documented_unregulated_equivalent_operating_mean']
    pump_base_w: MonthSeries
    pump_operating_hours: MonthSeries
    other_auxiliary_electricity_kwh: MonthSeries
    unoccupied_full_month_operation: dict[Annotated[int, Field(ge=1, le=12)], ReferenceHeatingAuxiliaryOperation] = Field(
        default_factory=dict, max_length=12, exclude_if=lambda value: not value)


class Comparison(Model):
    method: Literal['monthly-declared-czech-reference-comparison-v1']
    actual: Building
    classification: ReferenceCase
    requirement: ReferenceCase | None = None
    requirement_regime: Literal['existing_or_changed', 'nzeb_2022'] | None = None
    reference_efficiencies: ReferenceEfficiencies | None = None
    reference_lighting: dict[str, ReferenceLighting | ReferenceLightingSystems] | None = None
    lighting_new_building_route: RequirementRoute | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Účel novostavby pro samostatný měsíční výpočet s chybějící specifikací osvětlení.')
    reference_heating_auxiliary: dict[Literal['classification','requirement'],dict[str,ReferenceHeatingAuxiliary]] | None = Field(
        default=None, exclude_if=lambda v:v is None)
    zones: dict[str, ComparisonZone]

    @model_validator(mode='after')
    def matched_cases(self):
        if (self.requirement is None) != (self.requirement_regime is None):
            raise ValueError('Požadavková reference vyžaduje samostatné zadání a právní režim.')
        if self.zones.keys() != self.actual.zones.keys():
            raise ValueError('Podklady EVP a typu užívání musí pokrýt přesně zóny hodnocené budovy.')
        if any(zone.services is None for zone in self.actual.zones.values()):
            raise ValueError('Všechny hodnocené zóny vyžadují úplný vstup měsíčních služeb.')
        for zone_id, facts in self.zones.items():
            higher_flow = facts.higher_mechanical_airflow_basis is not None
            if higher_flow and not facts.residential:
                raise ValueError('Doložení vyššího mechanického průtoku dle D.1 je určeno pro obytné zóny.')
            if facts.hygienic_airflow is not None:
                facts.hygienic_airflow.check(zone_id, self.actual.zones[zone_id],
                                           allow_higher_mechanical_flow=higher_flow)
        inventory = self.reference_efficiencies.dhw_loss_inventory if self.reference_efficiencies is not None else None
        if inventory is not None:
            water_owners = {zid for zid,zone in self.actual.zones.items() if zone.services.dhw is not None}
            declared_future = {zid for zid,facts in self.zones.items() if 'dhw' in facts.future_fitout_thermal_operations}
            if inventory.keys()-water_owners or (water_owners-inventory.keys())-declared_future:
                raise ValueError('Soupis referenčních ztrát musí pokrýt právě zóny se službou TV nebo doložit jejich budoucí soustavu.')
        for zid, row in (inventory or {}).items():
            recipients=row.storage_recovery_by_zone.keys()|row.inside_distribution_recovery_by_zone.keys()
            recipients |= {item.ambient_zone_id for item in row.physical_storage_shares if item.ambient_zone_id is not None}
            if not recipients<=self.actual.zones.keys():
                raise ValueError('Referenční vratné teplo odkazuje na neexistující zónu.')
            if row.monthly_draw_hours is None:
                continue
            zone = self.actual.zones[zid]
            vacant = {mode.month: mode for mode in zone.unoccupied_months}
            alternate = row.unoccupied_full_month_draw_hours
            if not alternate.keys() <= vacant.keys():
                raise ValueError('Hodiny odběru TV při neobsazenosti vyžadují doložený měsíc neobsazenosti.')
            if alternate and any(z != zid and share > 0 for z,share in row.inside_distribution_recovery_by_zone.items()):
                if self.actual.temperature_boundary != 'documented_joint_occupancy_calendar':
                    raise ValueError('Proměnné vratné ztráty do jiné zóny vyžadují společný kalendář neobsazenosti.')
            water = zone.services.dhw
            for hours, month, draw in zip(row.monthly_draw_hours, zone.climate, _monthly_water_draw(zone)):
                if month.month in alternate:
                    vacant_hours = alternate[month.month]
                    vacant_draw = water.unoccupied_full_month_drawn_l.get(month.month, water.drawn_l[month.month-1])
                    if vacant_hours > month.hours or (vacant_hours > 0) != (vacant_draw > 0):
                        raise ValueError('Hodiny odběru TV při neobsazenosti neodpovídají odběru nebo délce měsíce.')
                    draw = water.drawn_l[month.month-1]
                if hours > month.hours or (hours > 0) != (draw > 0):
                    raise ValueError('Hodiny odběru TV musí odpovídat trvání měsíce a skutečnému měsíčnímu odběru.')
        assessed_reference_lighting={zid for zid,facts in self.zones.items() if facts.reference_lighting_source() is not None}
        actual_lighting={zid for zid,zone in self.actual.zones.items() if zone.services.lighting is not None}
        annual_lighting = {zid for zid in actual_lighting
                           if isinstance(self.actual.zones[zid].services.lighting,
                                         (MonthlyLightingFromAnnual, MonthlyLightingSystems))}
        if not annual_lighting <= (self.reference_lighting or {}).keys():
            raise ValueError('Roční vstup hodnoceného osvětlení vyžaduje samostatný provozní výpočet referencí.')
        if assessed_reference_lighting & actual_lighting or not assessed_reference_lighting <= (self.reference_lighting or {}).keys():
            raise ValueError('Referenční osvětlení hodnocené zóny vyžaduje provozní vstupy bez souběžně zadané skutečné spotřeby.')
        if any(facts.lighting_new_building_no_spec_basis is not None for facts in self.zones.values()):
            if self.requirement_regime!='nzeb_2022':
                raise ValueError('Referenční osvětlení bez specifikace nové budovy vyžaduje požadavkovou referenci novostavby.')
            if self.lighting_new_building_route is not None:
                require_new_building_route(self.lighting_new_building_route)
        elif self.lighting_new_building_route is not None:
            raise ValueError('Samostatný účel osvětlení je použitelný jen při chybějící specifikaci nové budovy.')
        if self.reference_lighting is not None:
            if self.reference_lighting.keys() != actual_lighting|assessed_reference_lighting:
                raise ValueError('Vstupy referenčního osvětlení musí pokrýt právě zóny s osvětlením.')
            for zid, reference in self.reference_lighting.items():
                zone = self.actual.zones[zid]
                installed = zone.services.lighting
                if isinstance(reference, ReferenceLightingSystems):
                    if (not isinstance(installed, MonthlyLightingSystems)
                            or reference.systems.keys() != installed.systems.keys()
                            or any(not math.isclose(spec.lit_area_m2, installed.systems[sid].lit_area_m2,
                                                   abs_tol=1e-8, rel_tol=0.)
                                   for sid, spec in reference.systems.items())):
                        raise ValueError('Referenční osvětlení musí zachovat soupis a plochy osvětlovacích soustav.')
                    lighting_specs = reference.systems.values()
                else:
                    if isinstance(installed, MonthlyLightingSystems):
                        raise ValueError('Samostatné osvětlovací soustavy vyžadují samostatné referenční zadání.')
                    lighting_specs = (reference,)
                vacancy = {item.month for item in zone.unoccupied_months}
                for lighting in lighting_specs:
                    if lighting.lit_area_m2 > zone.floor_area_m2 or any(
                        d+n > m.hours for d, n, m in zip(
                            lighting.daylight_operating_hours, lighting.night_operating_hours, zone.climate)
                    ):
                        raise ValueError('Osvětlená plocha nebo doba osvětlení přesahuje plochu či dobu zóny.')
                    if not lighting.unoccupied_full_month_hours.keys() <= vacancy or any(
                        hours.daylight_h+hours.night_h > zone.climate[month-1].hours
                        for month,hours in lighting.unoccupied_full_month_hours.items()
                    ):
                        raise ValueError('Referenční hodiny osvětlení při neobsazenosti vyžadují příslušný měsíc a platný časový rozpočet.')
        if self.reference_heating_auxiliary is not None:
            expected = {'classification': self.classification}
            if self.requirement is not None:
                expected['requirement'] = self.requirement
            if self.reference_heating_auxiliary.keys() != expected.keys():
                raise ValueError('Pomocná energie vytápění vyžaduje vlastní vstupy pro každý účel reference.')
            for purpose, inventory in self.reference_heating_auxiliary.items():
                reference = expected[purpose].building
                if inventory.keys() != reference.zones.keys() or reference.heating_pumps_by_owner:
                    raise ValueError('Referenční pomocná energie musí pokrýt všechny zóny bez duplicitních čerpadel.')
                for zid, spec in inventory.items():
                    zone = reference.zones[zid]
                    if zone.services is None or any(zone.services.heating.auxiliary_electricity_kwh):
                        raise ValueError('Odvozená referenční pomocná elektřina nahrazuje souhrnný vstup.')
                    if any(h > m.hours for h,m in zip(spec.pump_operating_hours,zone.climate)):
                        raise ValueError('Provoz referenčního čerpadla přesahuje dobu měsíce.')
                    vacancy = {mode.month for mode in zone.unoccupied_months}
                    if not spec.unoccupied_full_month_operation.keys() <= vacancy or any(
                        operation.pump_full_month_operating_hours > zone.climate[month-1].hours
                        for month, operation in spec.unoccupied_full_month_operation.items()
                    ):
                        raise ValueError('Referenční pomocná energie při neobsazenosti vyžaduje příslušný měsíc a platný časový rozpočet.')
        actual_pairs = {frozenset((p.zone_a, p.zone_b)) for p in self.actual.partitions}
        for reference in (self.classification, self.requirement):
            if reference is None:
                continue
            if self.reference_efficiencies is not None and reference.building.independent_heating_transfer:
                raise ValueError('Paušální referenční účinnosti již zahrnují rozvod a sdílení vytápění.')
            if reference.building.shared_supply is not None:
                raise ValueError('Sdílená skutečná soustava vyžaduje nezávislou referenci.')
            if reference.building.solar_thermal is not None or reference.building.solar_thermal_method1 is not None:
                raise ValueError('Měsíční solární předehřev hodnocené budovy se do reference nepřenáší.')
            if (reference.building.occupancy_calendar != self.actual.occupancy_calendar
                    or (self.actual.occupancy_calendar and
                        reference.building.temperature_boundary != self.actual.temperature_boundary)):
                raise ValueError('Reference vyžaduje shodný společný kalendář neobsazenosti.')
            if reference.building.zones.keys() != self.zones.keys():
                raise ValueError('Referenční a hodnocené zóny musejí mít shodné identifikátory.')
            if {frozenset((p.zone_a, p.zone_b)) for p in reference.building.partitions} != actual_pairs:
                raise ValueError('Referenční budova vyžaduje shodné dvojice propojených zón.')
            penb_monthly_boundaries.match_reference(self.actual, reference.building)
            for zone_id, zone in reference.building.zones.items():
                actual = self.actual.zones[zone_id]
                hygiene = self.zones[zone_id].hygienic_airflow
                vacancy_excluded = {'system_gain_boundary'}
                if hygiene is not None:
                    hygiene.check(zone_id, zone)
                    vacancy_excluded.update(('mechanical_flow_m3_h', 'natural_ventilation', 'heat_recovery_efficiency'))
                geometry = lambda z: {s.id: (s.kind, s.area_m2, s.solar_plane) for s in z.surfaces}
                if (zone.floor_area_m2 != actual.floor_area_m2 or geometry(zone) != geometry(actual)
                        or zone.heating_setpoint_c != actual.heating_setpoint_c
                        or zone.heating_intermittency != actual.heating_intermittency
                        or [m.model_dump(exclude=vacancy_excluded) for m in zone.unoccupied_months]
                           != [m.model_dump(exclude=vacancy_excluded) for m in actual.unoccupied_months]
                        or zone.climate_basis != actual.climate_basis or zone.climate != actual.climate
                        or zone.profile_basis != actual.profile_basis):
                    raise ValueError('Reference vyžaduje shodnou geometrii, měsíční klima a zdroj typického užívání.')
                if zone.services is None:
                    raise ValueError('Všechny referenční zóny vyžadují doložené měsíční služby.')
                if isinstance(zone.services.lighting, (MonthlyLightingFromAnnual, MonthlyLightingSystems)):
                    raise ValueError('Roční vstup osvětlení patří pouze hodnocené budově.')
                if self.reference_lighting is not None and zone.services.lighting is not None:
                    raise ValueError('Odvozené a ručně zadané referenční osvětlení nelze kombinovat.')
                if zone.services.dhw is not None and zone.services.dhw.documented_full_month_loss_modes:
                    raise ValueError('Doložený režimový soupis skutečných souhrnných ztrát TV patří pouze hodnocené budově.')
                water, actual_water = zone.services.dhw, actual.services.dhw
                if self.reference_efficiencies is not None or isinstance(actual_water, MonthlyWaterFromDemand):
                    if (water is None) != (actual_water is None) or (
                        water is not None and (water.drawn_l != actual_water.drawn_l
                                               or water.unoccupied_full_month_drawn_l != actual_water.unoccupied_full_month_drawn_l
                                               or water.temperature_lift_k != actual_water.temperature_lift_k)
                    ):
                        raise ValueError('Odvozená reference TV musí zachovat shodný měsíční odběr a ohřev vody.')
                    if (self.reference_efficiencies is not None and inventory is not None
                            and water is not None and any(water.unrecovered_storage_and_distribution_kwh)):
                        raise ValueError('Odvozené a ručně zadané referenční ztráty TV nelze kombinovat.')
                if zone.fans is not None:
                    for fans in _fan_systems(zone.fans):
                        if (fans.specific_power_ws_m3, fans.control_factor) != REFERENCE_FAN_MONTHLY:
                            raise ValueError('Referenční měsíční ventilátor vyžaduje SFP 1500 a regulační činitel 0,7.')
                        if fans.operating_design is not None:
                            raise ValueError('Výrobkový návrh skutečného ventilátoru nesmí nahradit předepsanou měsíční referenci.')
        return self


def heating_need(losses, gains, exponent):
    """6.6.4.2 (96)–(98), including gamma>2; no seasonal interpolation."""
    eta = gain_utilization(gains, losses, exponent)
    gamma = gains/losses if losses else None
    reason = ('nonpositive_loss_with_positive_gain' if losses <= 0 and gains > 0
              else 'gain_ratio_above_2' if gamma is not None and gamma > 2 else None)
    utilized_gains = eta*gains
    continuous_balance = losses-utilized_gains
    raw = max(0., continuous_balance)
    return dict(gain_ratio=gamma, gain_utilization=eta,
                utilized_net_gains_kwh=utilized_gains,
                zero_floor_adjustment_kwh=raw-continuous_balance,
                heating_cutoff_adjustment_kwh=raw if reason else 0.,
                raw_continuous_need_kwh=raw,
                heating_cutoff_reason=reason, heating_need_kwh=0. if reason else raw)


def _heating_transfer(rows, transfer, pipes, pump, pipe_audit=None):
    useful = [row['heating_need_kwh'] for row in rows]
    at_distribution = [q/transfer.emission_efficiency for q in useful]
    required = ([q+p for q,p in zip(at_distribution,pipes)] if pipes is not None
                else [q/transfer.distribution_efficiency for q in at_distribution])
    pump_heat = pump['heat_to_water_kwh'] if pump is not None else [0.]*12
    applied = [min(q,h) for q,h in zip(required,pump_heat)]
    mode_audit = {}
    if pump is not None:
        for index, row in enumerate(rows):
            if not pump_heat[index]:
                continue
            month = row['month']
            states = row.get('occupancy_states')
            modes = row.get('occupancy_modes')
            if states is None and modes is not None:
                fraction = modes['unoccupied_fraction']
                states = [dict(fraction=1.-fraction, unoccupied=False, balance=modes['occupied']),
                          dict(fraction=fraction, unoccupied=True, balance=modes['unoccupied'])]
            if states is None:
                continue
            checked = []
            for state in states:
                if not state['fraction']:
                    continue
                name = 'unoccupied' if state['unoccupied'] else 'occupied'
                need = state['balance']['heating_need_kwh']
                at_pipe = need/transfer.emission_efficiency
                pipe_loss = (math.fsum(
                    pipe['occupancy_mode_loss'][month][name+'_kwh']
                    if month in pipe.get('occupancy_mode_loss', {}) else pipe['gross_loss_kwh'][index]
                    for pipe in pipe_audit or ()) if pipes is not None else
                    at_pipe/transfer.distribution_efficiency-at_pipe)
                state_heat = math.fsum(
                    device['input']['to_water_fraction'] * device.get('occupancy_mode_electricity', {})
                    .get(month, {}).get(name+'_kwh', device['electricity_kwh'][index])
                    for device in pump['devices'])
                used = min(at_pipe+pipe_loss, state_heat)
                checked.append(dict(weight=state['fraction'], unoccupied=state['unoccupied'],
                    useful_heat_kwh=need, emission_loss_kwh=at_pipe-need, distribution_loss_kwh=pipe_loss,
                    pump_heat_to_water_kwh=state_heat, pump_heat_used_kwh=used,
                    pump_heat_unused_kwh=state_heat-used, generator_need_kwh=at_pipe+pipe_loss-used))
            applied[index] = math.fsum(state['weight']*state['pump_heat_used_kwh'] for state in checked)
            for key, expected in (('pump_heat_to_water_kwh', pump_heat[index]),
                                  ('generator_need_kwh', required[index]-applied[index])):
                weighted = math.fsum(state['weight']*state[key] for state in checked)
                if not math.isclose(weighted, expected, rel_tol=1e-10, abs_tol=1e-8):
                    raise ArithmeticError('Rozpis otopné bilance podle režimů neodpovídá měsíčním operandům.')
            mode_audit[month] = checked
    return dict(source_basis=transfer.source_basis.model_dump(mode='json'),
        emission_efficiency=transfer.emission_efficiency,
        distribution_efficiency=transfer.distribution_efficiency if pipes is None else None,
        distribution_method='component_pipe_losses' if pipes is not None else 'declared_efficiency',
        generator_output_required_kwh=[q-h for q,h in zip(required,applied)],
        emission_loss_kwh=[a-q for a,q in zip(at_distribution,useful)],
        distribution_loss_kwh=[r-a for r,a in zip(required,at_distribution)],
        **(dict(pump_occupancy_mode_thermal_balance=mode_audit) if mode_audit else {}),
        **(dict(pump_heat_used_kwh=applied,pump_heat_unused_kwh=[h-v for h,v in zip(pump_heat,applied)])
           if pump is not None else {}))


def calculate(case: Zone, *, partition_conductance_w_k=0., partition_loss_w=0., unoccupied_partition_loss_w=None, occupancy_scenarios=None, occupancy_zone_id=None, dhw_recovered=None, dhw_recovered_mode_delta=None, dhw_gross_loss=None, dhw_trace=None, dhw_pump=None, dhw_physical_losses=None, dhw_derived_loss_modes=None, heating_recovered=None, heating_pump=None, heating_pump_mode_delta=None, heating_pipe_gains=None, heating_pipe_mode_delta=None, independent_transfer=None, heating_pipe_losses=None, heating_pipe_audit=None, solar_recovered=None, monthly_boundary=None):
    if monthly_boundary is None and partition_conductance_w_k and case.heating_intermittency:
        raise CoupledSetbackRequiresHourly()
    if partition_conductance_w_k and case.unoccupied_months and unoccupied_partition_loss_w is None and occupancy_scenarios is None:
        raise ValueError('Měsíční neobsazenost v propojených zónách vyžaduje společný model teplot.')
    outside = math.fsum(s.area_m2*s.u_w_m2k for s in case.surfaces)+case.outdoor_bridges_w_k
    rows = []
    lighting = case.services.lighting if case.services is not None else None
    unoccupied = {month.month: month for month in case.unoccupied_months}
    if isinstance(lighting, MonthlyLightingSystems):
        annual_lighting = lighting.monthly_ledger({month: mode.fraction for month, mode in unoccupied.items()})
    else:
        annual_lighting = lighting.monthly_ledger() if isinstance(lighting, MonthlyLightingFromAnnual) else None
    lighting_series = (annual_lighting['monthly_electricity_kwh'] if annual_lighting is not None else
                       lighting.electricity_kwh if lighting is not None else None)
    transfer_recovery = getattr(independent_transfer, 'indoor_distribution_recovery_fraction', 0.)
    recovery_per_kwh = 0.
    if transfer_recovery:
        if heating_pipe_losses is not None or heating_pump is not None:
            raise ValueError('Poměrové vratné ztráty vytápění vyžadují samostatný rozvod bez souběžného podrobného výpočtu.')
        recovery_per_kwh = (1./independent_transfer.distribution_efficiency-1.) * (
            transfer_recovery/independent_transfer.emission_efficiency)

    def thermal_month(index, climate, operating, setpoint, intermittency, partition_flow_w, vacant_zones=None):
        mechanical_hve = ventilation(operating.mechanical_flow_m3_h,
                                     operating.heat_recovery_efficiency, case.air_capacity_wh_m3k)
        natural_hve = ventilation(operating.natural_ventilation.incremental_outdoor_flow_m3_h, 0.,
                                  case.air_capacity_wh_m3k) if operating.natural_ventilation else 0.
        hve = mechanical_hve + ventilation(operating.infiltration_flow_m3_h, 0., case.air_capacity_wh_m3k) + natural_hve
        boundary = monthly_boundary(index, vacant_zones, isinstance(operating, UnoccupiedMonth)) if monthly_boundary else None
        month_outside = outside if boundary is None else outside-boundary['replaced_outdoor_w_k']
        boundary_h = 0. if boundary is None else math.fsum(h for h, _ in boundary['contacts'])
        annex_d_heating = boundary is not None and boundary.get('annex_d_heating', False)
        ground = case.ground
        denominator = (outside if boundary is None else month_outside+boundary_h)+hve+(ground.seasonal_adjusted_coupling_w_k if ground else 0.)+(partition_conductance_w_k if boundary is None else 0.)
        if annex_d_heating:
            # Eq139 refers to the exterior Htr of 6.6.5 (Eq108–111).
            # D.1 adds signed interzone energy terms to Q, not to this H.
            denominator = month_outside+boundary['exterior_buffer_conductance_w_k']+hve+(ground.seasonal_adjusted_coupling_w_k if ground else 0.)
        if boundary is not None and denominator <= 0.:
            raise ValueError('Měsíční teplotní síť nemá kladnou vazbu pro výpočet časové konstanty.')
        tau = case.floor_area_m2*case.capacity_j_m2k/(3600*denominator)
        window_shade_reductions = []
        solar_terms = []
        window_solar_terms = []
        for surface in case.surfaces:
            gain = surface.solar_aperture_m2*climate.irradiation_kwh_m2[surface.solar_plane]
            shade = case.window_shades.get(surface.id)
            if shade is not None:
                shaded_gain = gain*shade.factor(index)
                window_shade_reductions.append(gain-shaded_gain)
                gain = shaded_gain
            solar_terms.append(gain)
            if surface.kind == 'window':
                window_solar_terms.append(gain)
        solar = math.fsum(solar_terms)
        window_solar = math.fsum(window_solar_terms)
        sky = math.fsum(s.sky_loss_w for s in case.surfaces)*climate.hours/1000
        declared_internal = operating.internal_gains_w*climate.hours/1000
        internal = declared_internal
        lighting_electricity = lighting_heat = 0.
        if lighting is not None:
            lighting_electricity = lighting_series[index]
            if isinstance(operating, UnoccupiedMonth) and isinstance(lighting, MonthlyLighting):
                lighting_electricity = lighting.unoccupied_full_month_electricity_kwh.get(
                    climate.month, lighting_electricity)
            lighting_heat = (annual_lighting['monthly_heat_gains_kwh'][index] if annual_lighting is not None
                             else lighting_electricity*lighting.usable_heat_fraction)
            if annual_lighting is not None:
                modes = annual_lighting.get('full_month_operating_modes', {}).get(climate.month)
                if modes is not None:
                    mode = modes['unoccupied' if isinstance(operating, UnoccupiedMonth) else 'occupied']
                    lighting_electricity, lighting_heat = mode['electricity_kwh'], mode['heat_gains_kwh']
            internal += lighting_heat
        def gain_for_mode(monthly, mode_delta):
            baseline = monthly[index] if monthly is not None else 0.
            deltas = (mode_delta or {}).get(climate.month, {})
            return baseline + math.fsum(
                delta[int(owner in vacant_zones)] if vacant_zones is not None
                else delta[int(isinstance(operating, UnoccupiedMonth))]
                for owner,delta in deltas.items())
        recovered = gain_for_mode(dhw_recovered, dhw_recovered_mode_delta)
        heating_pump_gain = gain_for_mode(heating_recovered, heating_pump_mode_delta)
        pipe_gain = gain_for_mode(heating_pipe_gains, heating_pipe_mode_delta)
        internal += recovered
        if heating_recovered is not None:
            internal += heating_pump_gain
        internal += pipe_gain
        if solar_recovered is not None:
            internal += solar_recovered[index]
        if boundary is not None:
            declared_internal += boundary['internal_gain_kwh']
            internal += boundary['internal_gain_kwh']
            solar += boundary['solar_gain_kwh']
        gains = solar-sky+internal
        partition_loss = partition_flow_w*climate.hours/1000
        exponent = case.utilization_a0+tau/case.utilization_tau0_h
        coupling = outside+hve+(ground.coupling_w_k if ground else 0.)
        if annex_d_heating:
            coupling = month_outside+boundary['exterior_buffer_conductance_w_k']+hve+(ground.coupling_w_k if ground else 0.)

        def balance(with_gains, setback=intermittency):
            temperature, factor = (_setback_temperature(setback, setpoint, climate.temperature_c,
                with_gains, coupling, climate.hours, tau) if setback else (setpoint, 1.))
            if boundary is not None and setback and not annex_d_heating:
                # Rewrite the linear transmission boundary as its conductance-
                # weighted environmental temperature, then use the unchanged
                # method-A decay integral. Neighbour gains are not added twice.
                total_h = month_outside+hve+(ground.coupling_w_k if ground else 0.)+boundary_h
                effective_outdoor = ((month_outside+hve)*climate.temperature_c
                    + (ground.coupling_w_k*ground.annual_outdoor_temperature_c if ground else 0.)
                    + math.fsum(h*t for h,t in boundary['contacts']))/total_h
                temperature, factor = _setback_temperature(setback, setpoint, effective_outdoor,
                    with_gains, total_h, climate.hours, tau)
            dt = temperature-climate.temperature_c
            outdoor = (outside if boundary is None else month_outside)*dt*climate.hours/1000
            if boundary is not None:
                outdoor += math.fsum(h*(temperature*t_weight-t) for h,t,t_weight in boundary['external_terms'])*climate.hours/1000
            ground_loss = ground.coupling_w_k*(temperature-ground.annual_outdoor_temperature_c)*climate.hours/1000 if ground else 0.
            vent = hve*dt*climate.hours/1000
            current_partition_loss = partition_loss if boundary is None else math.fsum(
                h*(temperature-t) for h,t in boundary['conditioned_contacts'])*climate.hours/1000
            losses = outdoor+ground_loss+vent+current_partition_loss
            return temperature, factor, outdoor, ground_loss, vent, losses, heating_need(losses,with_gains,exponent)

        distribution_gain = 0.
        thermal = balance(gains)
        if recovery_per_kwh and thermal[-1]['heating_need_kwh'] > 0.:
            # The full setpoint loss bounds demand even when gains reduce setback.
            lo, hi = 0., max(0., balance(gains, None)[5])+max(0.,-gains)
            for _ in range(56):
                mid = (lo+hi)/2.
                if balance(gains+recovery_per_kwh*mid)[-1]['heating_need_kwh'] > mid:
                    lo = mid
                else:
                    hi = mid
            distribution_gain = recovery_per_kwh*(lo+hi)/2.
            thermal = balance(gains+distribution_gain)
            if not math.isclose(distribution_gain, recovery_per_kwh*thermal[-1]['heating_need_kwh'],
                    rel_tol=1e-10, abs_tol=1e-8):
                raise MonthlyRequiresHourly('Měsíční hranice potřeby vytápění neuzavírá vazbu vratného tepla rozvodu.',
                    'penb_monthly_heating_recovery_not_closed')
        temperature, factor, outdoor_loss, ground_loss, vent_loss, losses, need = thermal
        if boundary is not None:
            partition_loss = math.fsum(h*(temperature-t) for h,t in boundary['conditioned_contacts'])*climate.hours/1000
        dt = temperature-climate.temperature_c
        mechanical_loss = mechanical_hve*dt*climate.hours/1000
        natural_loss = natural_hve*dt*climate.hours/1000
        row = dict(month=climate.month, outdoor_transmission_kwh=outdoor_loss,
            ground_transmission_kwh=ground_loss, ventilation_kwh=vent_loss,
            mechanical_ventilation_kwh=mechanical_loss, infiltration_kwh=vent_loss-mechanical_loss-natural_loss,
            transmission_kwh=outdoor_loss+ground_loss, hve_w_k=hve,
            solar_kwh=solar, window_solar_kwh=window_solar, sky_loss_kwh=sky, internal_kwh=internal+distribution_gain,
            declared_internal_kwh=declared_internal, lighting_internal_kwh=lighting_heat,
            lighting_electricity_kwh=lighting_electricity,
            gains_kwh=gains+distribution_gain, losses_kwh=losses, time_constant_h=tau, **need)
        if operating.natural_ventilation is not None:
            row['natural_ventilation_kwh'] = natural_loss
        if window_shade_reductions:
            row['window_shade_reduction_kwh'] = math.fsum(window_shade_reductions)
        if boundary is not None:
            diagonal = month_outside+hve+(ground.coupling_w_k if ground else 0.)+boundary_h
            surplus = need['heating_need_kwh']+row['gains_kwh']-losses
            mean_temperature = temperature+surplus*1000/(diagonal*climate.hours)
            if annex_d_heating:
                # 6.6.11.6 explicitly sets the HEATING mean to its calculation
                # temperature. Eq155 is a cooling-mode output, not an extra
                # free-floating heating correction. Keep D.1 reciprocal.
                mean_temperature = temperature
            row.update(heating_calculation_temperature_c=temperature,
                actual_mean_temperature_c=mean_temperature,
                unconditioned_internal_gain_kwh=boundary['internal_gain_kwh'],
                unconditioned_solar_gain_kwh=boundary['solar_gain_kwh'],
                unconditioned_transmission_kwh=math.fsum(h*(temperature*w-t) for h,t,w in boundary['external_terms'])*climate.hours/1000,
                annex_d_calculation_to_mean_correction_kwh=0. if annex_d_heating else surplus,
                interzone_calculation_to_mean_correction_kwh=math.fsum(h for h,_ in boundary['conditioned_contacts'])*
                    (temperature-mean_temperature)*climate.hours/1000)
        if intermittency:
            row.update(heating_calculation_temperature_c=temperature, heating_intermittency_factor=factor)
        sources = operating.internal_gain_sources
        if sources is not None:
            row['declared_people_kwh'] = sources.people_w*climate.hours/1000
            row['declared_lighting_and_equipment_kwh'] = sources.lighting_and_equipment_w*climate.hours/1000
        if dhw_recovered is not None:
            row['recoverable_dhw_internal_gain_kwh']=recovered
        if heating_recovered is not None:
            row['recoverable_heating_pump_gain_kwh'] = heating_pump_gain
        if heating_pipe_gains is not None or transfer_recovery:
            row['recoverable_heating_pipe_gain_kwh'] = pipe_gain+distribution_gain
        if solar_recovered is not None:
            row['recoverable_solar_system_gain_kwh'] = solar_recovered[index]
        if partition_conductance_w_k:
            row['interzone_transmission_kwh'] = partition_loss
            row['transmission_kwh'] += partition_loss
        return row

    for index, (climate, operating) in enumerate(zip(case.climate, case.operation)):
        reduced = unoccupied.get(climate.month)
        if occupancy_scenarios and climate.month in occupancy_scenarios:
            states = []
            for fraction, vacant_zones, flow in occupancy_scenarios[climate.month]:
                is_unoccupied = occupancy_zone_id in vacant_zones
                mode = thermal_month(index, climate, reduced if is_unoccupied else operating,
                    reduced.heating_setpoint_c if is_unoccupied else case.heating_setpoint_c,
                    None if is_unoccupied else case.heating_intermittency, flow, vacant_zones)
                states.append(dict(fraction=fraction, unoccupied=is_unoccupied, balance=mode))
                if monthly_boundary is not None:
                    states[-1]['unoccupied_zone_ids'] = sorted(vacant_zones)
            row = dict(month=climate.month, occupancy_states=states)
            for key in sorted(set().union(*(state['balance'] for state in states))):
                if key.endswith('_kwh') or key == 'hve_w_k':
                    row[key] = math.fsum(state['fraction']*state['balance'].get(key, 0.) for state in states)
            rows.append(row)
            continue
        occupied = thermal_month(index, climate, operating, case.heating_setpoint_c,
                                 case.heating_intermittency, partition_loss_w)
        if reduced is None:
            rows.append(occupied)
            continue
        empty = thermal_month(index, climate, reduced, reduced.heating_setpoint_c, None,
                              (unoccupied_partition_loss_w or {}).get(climate.month, partition_loss_w))
        fraction = reduced.fraction
        row = dict(month=climate.month, occupancy_modes=dict(
            occupied=occupied, unoccupied=empty, unoccupied_fraction=fraction,
            source_basis=reduced.source_basis.model_dump(mode='json')))
        for key in occupied.keys() | empty.keys():
            if key.endswith('_kwh') or key == 'hve_w_k':
                row[key] = math.fsum(((1.-fraction)*occupied.get(key, 0.), fraction*empty.get(key, 0.)))
        rows.append(row)
    result = dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        method=case.method, scope=case.scope, htr_outdoors_w_k=outside, monthly=rows,
        annual_heating_need_kwh=math.fsum(r['heating_need_kwh'] for r in rows),
        seasonal_equipment_duration_computed=False, energyplus_used=False, can_issue=False,
        full_czech_penb_validated=False,
        **(dict(heating_intermittency=case.heating_intermittency.model_dump(mode='json'))
           if case.heating_intermittency else {}),
        limitation='Explicit monthly inputs; infiltration, irradiation, seasonal ground adjustment and Czech reference derivation need their own evidence. Limited fan service; no complete PENB.')
    if (isinstance(case.fans, MonthlyFanSystems)
            or case.fans is not None and case.fans.operating_design is not None):
        result['fan_electricity'] = case.fan_operating_ledger()
    elif case.fans is not None:
        # The flow is an interval mean, so running hours are not applied again.
        fans = case.fans
        def electricity(sfp, factor, climate, operating):
            flow = operating.mechanical_flow_m3_h
            if (reduced := unoccupied.get(climate.month)) is not None:
                flow = (1.-reduced.fraction)*flow+reduced.fraction*reduced.mechanical_flow_m3_h
            return fans.count*sfp*factor*flow*climate.hours/3600000

        reference_sfp, reference_control = REFERENCE_FAN_MONTHLY
        result['fan_electricity'] = dict(
            fan_inputs=fans.model_dump(mode='json'),
            source_basis=fans.source_basis.model_dump(mode='json'),
            reference_legal_basis='264/2020 Sb., příloha 1 tabulka 1, nucené větrání, měsíční krok',
            reference_specific_power_ws_m3=reference_sfp,
            reference_control_factor=reference_control,
            reference_scope='same_declared_flow_and_fan_count_ventilation_service_only',
            monthly=[dict(month=c.month,
                          actual_kwh=electricity(fans.specific_power_ws_m3, fans.control_factor, c, o),
                          reference_kwh=electricity(reference_sfp, reference_control, c, o))
                     for c, o in zip(case.climate, case.operation)])
        for side in ('actual', 'reference'):
            result['fan_electricity'][side+'_annual_kwh'] = math.fsum(
                row[side+'_kwh'] for row in result['fan_electricity']['monthly'])
    if case.services is not None:
        result['service_inputs'] = case.services.model_dump(mode='json')
        water=case.services.dhw
        operands=None
        if water is not None:
            gross=water.unrecovered_storage_and_distribution_kwh if dhw_gross_loss is None else dhw_gross_loss
            drawn_l = _monthly_water_draw(case)
            useful=[litres*4.18*water.temperature_lift_k/3600 for litres in drawn_l]
            documented = water.documented_full_month_loss_modes
            resolved_modes = dhw_derived_loss_modes
            if documented:
                dhw_trace = [documented[month].monthly_electric_trace_kwh if month in documented else 0.
                             for month in range(1, 13)]
                resolved_modes = {month: {name: getattr(entry, name).model_dump()
                    for name in ('occupied', 'unoccupied')} for month, entry in documented.items()}
            trace=dhw_trace if dhw_trace is not None else [0.]*12
            pump_heat=dhw_pump['heat_to_water_kwh'] if dhw_pump is not None else [0.]*12
            demand=[draw+(loss-electric)-heat for draw,loss,electric,heat in zip(useful,gross,trace,pump_heat)]
            mode_audit = _dhw_pump_mode_requirements(case, dhw_pump, dhw_physical_losses,
                gross, trace, demand, resolved_modes) if dhw_pump is not None else {}
            if any(value < -1e-10 for value in demand):
                raise ValueError('Teplo čerpadla TV převyšuje měsíční potřebu; přebytek vyžaduje vlastní model.')
            operands=dict(useful_draw_kwh=useful,gross_loss_kwh=list(gross),generator_need_kwh=[max(0.,q) for q in demand])
            if dhw_trace is not None:
                operands['electric_trace_kwh']=trace
            if dhw_pump is not None:
                operands.update(pump_electricity_kwh=dhw_pump['electricity_kwh'],pump_heat_to_water_kwh=pump_heat)
            if mode_audit:
                operands['pump_occupancy_mode_thermal_balance'] = mode_audit
            if documented:
                operands['documented_full_month_loss_modes'] = {
                    month: entry.model_dump(mode='json') for month, entry in documented.items()}
            if dhw_derived_loss_modes:
                operands['reference_full_month_loss_modes'] = dhw_derived_loss_modes
            if water.unoccupied_full_month_drawn_l:
                operands.update(drawn_l=drawn_l, occupied_full_month_drawn_l=water.drawn_l,
                                unoccupied_full_month_drawn_l=water.unoccupied_full_month_drawn_l)
            if isinstance(water, MonthlyWaterFromDemand):
                operands['module_4_water_demand'] = dict(drawn_l=drawn_l, temperature_lift_k=water.temperature_lift_k,
                    demands={name: demand.model_dump(mode='json') for name, demand in water.demands.items()})
            result['dhw_thermal_operands']=operands
        heating_operands = None
        if independent_transfer is not None:
            heating_operands = _heating_transfer(rows, independent_transfer, heating_pipe_losses, heating_pump,
                                                 heating_pipe_audit)
            result['heating_thermal_operands'] = heating_operands
        result['delivered_energy'] = monthly_delivered(
            case.services,rows,result.get('fan_electricity'),operands,heating_pump,heating_operands)
    result['envelope_inputs'] = dict(
        exterior=[dict(id=p.id, kind=p.kind, area_m2=p.area_m2, u_w_m2k=p.u_w_m2k) for p in case.surfaces],
        outdoor_bridges_w_k=case.outdoor_bridges_w_k,
        ground=case.ground.model_dump(mode='json') if case.ground is not None else None)
    if annual_lighting is not None:
        result['annual_lighting_handoff'] = annual_lighting
    if case.window_shades:
        result['envelope_inputs']['window_shades'] = {
            key: shade.model_dump(mode='json') for key, shade in case.window_shades.items()}
    return result


def monthly_delivered(services, thermal_rows, fans, dhw_operands, heating_pump=None, heating_operands=None):
    rows = []
    for index, thermal in enumerate(thermal_rows):
        heat = services.heating
        need = (heating_operands['generator_output_required_kwh'][index]
                if heating_operands is not None else thermal['heating_need_kwh'])
        pump_electricity = heating_pump['electricity_kwh'][index] if heating_pump is not None else 0.
        auxiliary = dict(heating=heat.auxiliary_electricity_kwh[index]+pump_electricity)
        solar_heating = heating_operands is not None and 'solar_output_kwh' in heating_operands
        if solar_heating:
            need = heating_operands['backup_generator_need_kwh'][index]
            auxiliary['heating'] += heating_operands['solar_auxiliary_electricity_kwh'][index]
            if 'solar_backup_auxiliary_electricity_kwh' in heating_operands:
                auxiliary['heating'] += heating_operands['solar_backup_auxiliary_electricity_kwh'][index]
        heating = {heat.carrier: need/heat.efficiency_for_month(index)}
        if solar_heating:
            heating['onsite_solar_thermal'] = heating_operands['solar_output_kwh'][index]
        heating['electricity'] = heating.get('electricity', 0.)+auxiliary['heating']
        by_service = dict(heating=heating, dhw={}, lighting={}, ventilation={})
        if (water := services.dhw) is not None:
            supply = water.supply
            dhw = by_service['dhw']
            generator_need = dhw_operands.get('backup_generator_need_kwh', dhw_operands['generator_need_kwh'])
            dhw[supply.carrier] = generator_need[index]/supply.efficiency_for_month(index)
            if 'solar_output_kwh' in dhw_operands:
                dhw['onsite_solar_thermal'] = dhw_operands['solar_output_kwh'][index]
            auxiliary['dhw'] = supply.auxiliary_electricity_kwh[index]+math.fsum(
                dhw_operands[key][index] for key in (
                    'electric_trace_kwh', 'pump_electricity_kwh', 'solar_auxiliary_electricity_kwh',
                    'solar_backup_auxiliary_electricity_kwh')
                if key in dhw_operands)
            dhw['electricity'] = dhw.get('electricity', 0.)+auxiliary['dhw']
        if services.lighting is not None:
            by_service['lighting']['electricity'] = thermal['lighting_electricity_kwh']
        if fans is not None:
            by_service['ventilation']['electricity'] = fans['monthly'][index]['actual_kwh']
            if 'auxiliary_electricity_kwh' in fans['monthly'][index]:
                auxiliary['ventilation'] = fans['monthly'][index]['auxiliary_electricity_kwh']
        rows.append(dict(month=thermal['month'], carrier_kwh_by_service=by_service, auxiliary_kwh_by_service=auxiliary))
    return summarize_delivery(rows)


def summarize_delivery(rows):
    months = {}
    totals = {}
    auxiliaries = {}
    for row in rows:
        month, month_aux = months.setdefault(row['month'], ({}, {}))
        for service, energy in row['auxiliary_kwh_by_service'].items():
            month_aux.setdefault(service, []).append(energy)
            auxiliaries.setdefault(service, []).append(energy)
        for service, carriers in row['carrier_kwh_by_service'].items():
            month_service = month.setdefault(service, {})
            for carrier, energy in carriers.items():
                month_service.setdefault(carrier, []).append(energy)
                totals.setdefault(service, {}).setdefault(carrier, []).append(energy)
    monthly = []
    for month, (services, month_aux) in sorted(months.items()):
        book = {service: {carrier: math.fsum(values) for carrier, values in carriers.items()}
                for service, carriers in services.items()}
        monthly.append(dict(month=month, carrier_kwh_by_service=book,
                            auxiliary_kwh_by_service={service: math.fsum(values) for service, values in month_aux.items()},
                            delivered_kwh=math.fsum(value for carriers in book.values() for value in carriers.values())))
    annual = {service: {carrier: math.fsum(values) for carrier, values in carriers.items()}
              for service, carriers in totals.items()}
    return dict(monthly=monthly, annual_carrier_kwh_by_service=annual,
                annual_auxiliary_kwh_by_service={service: math.fsum(values) for service, values in auxiliaries.items()},
                annual_delivered_kwh=math.fsum(row['delivered_kwh'] for row in monthly),
                annual_nonrenewable_primary_kwh=math.fsum(
                    energy*CZ_NREN[carrier] for carriers in annual.values() for carrier, energy in carriers.items()))


def _pump_balances(inventory, gains_by_zone, vacancy, mode_deltas):
    pumps_by_owner={}
    for owner,pumps in (inventory or {}).items():
        electricity=[0.]*12
        water_heat=[0.]*12
        devices=[]
        for pump in pumps:
            energy=[power*h/1000 for power,h in zip(pump.electrical_power_w,pump.operating_hours)]
            mode_audit = {}
            for month, profile in pump.unoccupied_full_month_operation.items():
                index = month-1
                occupied = energy[index]
                unoccupied = profile.electrical_power_w*profile.operating_hours/1000
                fraction = vacancy[owner][month].fraction
                weighted = (1.-fraction)*occupied+fraction*unoccupied
                energy[index] = weighted
                mode_audit[month] = dict(occupied_kwh=occupied, unoccupied_kwh=unoccupied, weighted_kwh=weighted)
                if pump.to_room_fraction:
                    by_owner = mode_deltas.setdefault(pump.room_zone_id, {}).setdefault(month, {})
                    first, second = by_owner.get(owner, (0., 0.))
                    by_owner[owner] = (first+pump.to_room_fraction*(occupied-weighted),
                                       second+pump.to_room_fraction*(unoccupied-weighted))
            heat=[v*pump.to_water_fraction for v in energy]
            room=[v*pump.to_room_fraction for v in energy]
            electricity=[old+v for old,v in zip(electricity,energy)]
            water_heat=[old+v for old,v in zip(water_heat,heat)]
            if pump.to_room_fraction:
                gains=gains_by_zone.setdefault(pump.room_zone_id,[0.]*12)
                gains[:]=[old+v for old,v in zip(gains,room)]
            devices.append(dict(input=pump.model_dump(mode='json'),electricity_kwh=energy,
                heat_to_water_kwh=heat,heat_to_room_kwh=room,
                **(dict(occupancy_mode_electricity=mode_audit) if mode_audit else {})))
        pumps_by_owner[owner]=dict(electricity_kwh=electricity,heat_to_water_kwh=water_heat,devices=devices)
    return pumps_by_owner


def _joint_occupancy_scenarios(case, vacancy):
    calendars = {entry.month: entry for entry in case.occupancy_calendar}
    months = set().union(*(set(values) for values in vacancy.values()))
    if len(calendars) != len(case.occupancy_calendar) or calendars.keys() != months:
        raise ValueError('Společný kalendář musí jednoznačně pokrýt všechny měsíce neobsazenosti.')
    scenarios = {zid: {} for zid in case.zones}
    for month, entry in calendars.items():
        if not math.isclose(math.fsum(state.fraction for state in entry.states), 1., abs_tol=1e-12, rel_tol=0.):
            raise ValueError('Časové podíly stavů společného kalendáře musí dát součet jedna.')
        active = {zid for zid, values in vacancy.items() if month in values}
        for state in entry.states:
            if not set(state.unoccupied_zones) <= active or len(set(state.unoccupied_zones)) != len(state.unoccupied_zones):
                raise ValueError('Stav kalendáře odkazuje na zónu bez doložené neobsazenosti.')
        for zid in active:
            fraction = math.fsum(state.fraction for state in entry.states if zid in state.unoccupied_zones)
            if not math.isclose(fraction, vacancy[zid][month].fraction, abs_tol=1e-12, rel_tol=0.):
                raise ValueError('Společný kalendář nesouhlasí s podílem neobsazenosti zóny.')
        for state in entry.states:
            setpoints = {zid: vacancy[zid][month].heating_setpoint_c if zid in state.unoccupied_zones
                         else zone.heating_setpoint_c for zid,zone in case.zones.items()}
            flows = {zid: [] for zid in case.zones}
            for partition in case.partitions:
                a, b = partition.zone_a, partition.zone_b
                flow = partition.conductance_w_k*(setpoints[a]-setpoints[b])
                flows[a].append(flow)
                flows[b].append(-flow)
            for zid in case.zones:
                scenarios[zid].setdefault(month, []).append(
                    (state.fraction, frozenset(state.unoccupied_zones), math.fsum(flows[zid])))
    return scenarios


def calculate_building(case: Building, *, dhw_recovered_mode_delta=None, dhw_derived_loss_modes=None,
                       shared_downstream_auxiliary=None, solar_fitout_ports=None, _monthly_boundary_context=None):
    if _monthly_boundary_context is None and (case.monthly_coupling is not None or case.external_unconditioned):
        return penb_monthly_boundaries.calculate_building(case,
            dhw_recovered_mode_delta=dhw_recovered_mode_delta, dhw_derived_loss_modes=dhw_derived_loss_modes,
            shared_downstream_auxiliary=shared_downstream_auxiliary, solar_fitout_ports=solar_fitout_ports)
    coupled = {zid for partition in case.partitions for zid in (partition.zone_a, partition.zone_b)}
    affected = {zid for zid in coupled if case.zones[zid].heating_intermittency is not None}
    if affected and _monthly_boundary_context is None:
        raise CoupledSetbackRequiresHourly(affected)
    conductances = {zone_id: [] for zone_id in case.zones}
    losses = {zone_id: [] for zone_id in case.zones}
    vacancy = {zid: {month.month: month for month in zone.unoccupied_months}
               for zid, zone in case.zones.items()}
    joint = case.temperature_boundary == 'documented_joint_occupancy_calendar'
    if case.occupancy_calendar and not joint:
        raise ValueError('Společný kalendář vyžaduje odpovídající volbu teplotní hranice.')
    scenarios = _joint_occupancy_scenarios(case, vacancy) if joint else {}
    vacant_deltas = {zid: {} for zid in case.zones}
    for partition in case.partitions:
        a, b = partition.zone_a, partition.zone_b
        conductance = partition.conductance_w_k
        flow = conductance * (case.zones[a].heating_setpoint_c-case.zones[b].heating_setpoint_c)
        conductances[a].append(conductance)
        conductances[b].append(conductance)
        losses[a].append(flow)
        losses[b].append(-flow)
        vacancy_months = set() if joint else vacancy[a].keys() | vacancy[b].keys()
        if vacancy_months and case.temperature_boundary != 'connected_zones_share_occupied_and_unoccupied_intervals':
            raise ValueError('Propojené zóny vyžadují doložený souběh období neobsazenosti.')
        for month in sorted(vacancy_months):
            left, right = vacancy[a].get(month), vacancy[b].get(month)
            if left is not None and right is not None and left.fraction != right.fraction:
                raise ValueError('Propojené zóny vyžadují shodný časový podíl společné neobsazenosti.')
            left_shift = left.heating_setpoint_c-case.zones[a].heating_setpoint_c if left else 0.
            right_shift = right.heating_setpoint_c-case.zones[b].heating_setpoint_c if right else 0.
            delta = conductance*(left_shift-right_shift)
            if left is not None and right is not None:
                vacant_deltas[a].setdefault(month, []).append(delta)
                vacant_deltas[b].setdefault(month, []).append(-delta)
            elif delta:
                raise ValueError('Změna teploty v propojené zóně vyžaduje společný časový režim neobsazenosti.')
    from copy import deepcopy
    mode_deltas = deepcopy(dhw_recovered_mode_delta or {})
    recovery=case.dhw_loss_recovery_by_owner or {}
    gains_by_zone={}
    for losses_owner in recovery.values():
        for zid,fraction in losses_owner.recoverable_fraction_by_receiving_zone.items():
            gains=gains_by_zone.setdefault(zid,[0.]*12)
            for i,loss in enumerate(losses_owner.gross_storage_and_distribution_loss_kwh):
                gains[i]+=loss*(fraction[i] if isinstance(fraction,list) else fraction)
    gross_by_owner={zid:row.gross_storage_and_distribution_loss_kwh for zid,row in recovery.items()}
    physical_audit={}
    trace_by_owner={}
    for owner,components in (case.dhw_physical_losses_by_owner or {}).items():
        gross=gross_by_owner[owner]=[0.]*12
        physical_audit[owner]=[]
        for component in components:
            active, off, mode_audit = component.losses_with_occupancy(vacancy[owner], owner, mode_deltas)
            values=[a+b for a,b in zip(active,off)]
            gains=[loss*component.recoverable_fraction for loss in values]
            physical_audit[owner].append(dict(input=component.model_dump(mode='json'),
                gross_loss_kwh=values,active_loss_kwh=active,off_loss_kwh=off,potential_internal_gain_kwh=gains,
                **(dict(occupancy_mode_loss=mode_audit) if mode_audit else {})))
            gross[:]=[old+loss for old,loss in zip(gross,values)]
            if isinstance(component,MonthlyWaterPipe) and component.heat_source=='electric_trace':
                trace=trace_by_owner.setdefault(owner,[0.]*12)
                trace[:]=[old+loss for old,loss in zip(trace,values)]
                physical_audit[owner][-1]['electric_trace_kwh']=values
            if component.receiving_zone is not None:
                destination=gains_by_zone.setdefault(component.receiving_zone,[0.]*12)
                destination[:]=[old+gain for old,gain in zip(destination,gains)]
    pumps_by_owner = _pump_balances(case.dhw_pumps_by_owner, gains_by_zone, vacancy, mode_deltas)
    pipe_gains = {}
    pipe_mode_deltas = {}
    heating_pipe_losses = {}
    heating_pipe_audit = {}
    for owner, pipes in (case.heating_pipes_by_owner or {}).items():
        total = heating_pipe_losses[owner] = [0.]*12
        heating_pipe_audit[owner] = []
        for pipe in pipes:
            active, off, mode_audit = pipe.losses_with_occupancy(vacancy[owner], owner, pipe_mode_deltas)
            gross = [a+b for a,b in zip(active,off)]
            potential = [q*pipe.recoverable_fraction for q in gross]
            total[:] = [a+b for a,b in zip(total,gross)]
            if pipe.receiving_zone is not None:
                zone_gains = pipe_gains.setdefault(pipe.receiving_zone, [0.]*12)
                zone_gains[:] = [a+b for a,b in zip(zone_gains,potential)]
            heating_pipe_audit[owner].append(dict(input=pipe.model_dump(mode='json'), active_loss_kwh=active,
                off_loss_kwh=off, gross_loss_kwh=gross, potential_internal_gain_kwh=potential,
                **(dict(occupancy_mode_loss=mode_audit) if mode_audit else {})))
    heating_gains = {}
    heating_pump_mode_deltas = {}
    heating_pumps = _pump_balances(case.heating_pumps_by_owner, heating_gains, vacancy, heating_pump_mode_deltas)
    solar = case.solar_thermal
    if solar is not None and set(solar.future_heating_zone_ids) != (solar_fitout_ports or {}).get('heating',set()):
        raise ValueError('Přepočet solární soustavy vyžaduje doložené předání všech budoucích odběrů vytápění.')
    shared_solar_heating_zones = (set(solar.served_zones) if case.shared_supply is not None and solar is not None
                                  and solar.serves_heating else set())
    if solar is not None and solar.recovery_heating_zone_ids is not None:
        shared_solar_heating_zones.update(solar.recovery_heating_zone_ids)

    def calculate_zone(zone_id, zone, *, solar_recovered=None):
        shared_transfer = (case.shared_heating_transfer or {}).get(zone_id)
        transfer = shared_transfer if (zone_id in shared_solar_heating_zones or (
            shared_transfer is not None and shared_transfer.indoor_distribution_recovery_fraction)) else (
            case.independent_heating_transfer or {}).get(zone_id)
        return calculate(zone, partition_conductance_w_k=math.fsum(conductances[zone_id]),
                                partition_loss_w=math.fsum(losses[zone_id]),
                                unoccupied_partition_loss_w={
                                    month: math.fsum((*losses[zone_id], *deltas))
                                    for month,deltas in vacant_deltas[zone_id].items()},
                                occupancy_scenarios=scenarios.get(zone_id), occupancy_zone_id=zone_id,
                                dhw_recovered=gains_by_zone.get(zone_id),
                                dhw_recovered_mode_delta=mode_deltas.get(zone_id),
                                dhw_gross_loss=gross_by_owner.get(zone_id),dhw_trace=trace_by_owner.get(zone_id),
                                dhw_physical_losses=physical_audit.get(zone_id),
                                dhw_derived_loss_modes=(dhw_derived_loss_modes or {}).get(zone_id),
                                dhw_pump=pumps_by_owner.get(zone_id), heating_recovered=heating_gains.get(zone_id),
                                heating_pump=heating_pumps.get(zone_id), heating_pipe_gains=pipe_gains.get(zone_id),
                                heating_pump_mode_delta=heating_pump_mode_deltas.get(zone_id),
                                heating_pipe_mode_delta=pipe_mode_deltas.get(zone_id),
                                independent_transfer=transfer,
                                heating_pipe_losses=heating_pipe_losses.get(zone_id),
                                heating_pipe_audit=heating_pipe_audit.get(zone_id),
                                solar_recovered=solar_recovered,
                                monthly_boundary=(lambda index, vacant, empty: _monthly_boundary_context.for_zone(
                                    zone_id, index, vacant, empty)) if _monthly_boundary_context is not None else None)

    zones = {zone_id: calculate_zone(zone_id, zone) for zone_id, zone in case.zones.items()}
    solar_fitout_audit = None
    method1 = case.solar_thermal_method1
    if solar_fitout_ports:
        plant = solar or method1
        original = (solar.method2 if solar is not None else method1.method1).model_dump(mode='json')
        updated = solar_service_input(original, zones, plant.served_zones, solar_fitout_ports)
        solar_fitout_audit = dict(zones_by_service={use:sorted(ids) for use,ids in solar_fitout_ports.items()},source_input=original)
        if solar is not None:
            solar = solar.model_copy(update={'method2': penb_solar_thermal15316.Request.model_validate(updated)})
        else:
            method1 = method1.model_copy(update={'method1': penb_solar_thermal_method1.Request.model_validate(updated)})
    solar_calculation = None
    solar_recovery_audit = {}
    if solar is not None and solar.method2.system.recoverable_loss_fraction:
        zone_id = solar.zone_id
        initial_by_zone = {zid: [row['heating_need_kwh'] for row in zones[zid]['monthly']]
                           for zid in solar.recovery_heating_zones}
        initial = [math.fsum(values) for values in zip(*initial_by_zone.values(), strict=True)]
        verify_solar_recovery_heating_months(solar, initial)
        def recalculate(recoverable):
            return calculate_zone(zone_id, case.zones[zone_id], solar_recovered=recoverable)

        if solar.serves_heating:
            zones[zone_id], solar_calculation, solar_recovery_audit = calculate_combined_solar_recovery(
                solar, zones, recalculate)
        else:
            if solar.recovery_heating_zone_ids is not None:
                verify_solar_recovery_distribution(solar, zones)
            solar_calculation = penb_solar_thermal15316.calculate(solar.method2)
            zones[zone_id] = recalculate(solar_recovery_gains(solar_calculation))
            if solar.recovery_heating_zone_ids is not None:
                source_input = solar.method2.model_dump(mode='json')
                effective_input = solar.method2.model_dump(mode='json')
                for month, need in zip(effective_input['months'], solar_recovery_distribution(solar, zones), strict=True):
                    month['heating_distribution_heat_kwh'] = need
                solar_calculation = penb_solar_thermal15316.calculate(effective_input)
                solar_recovery_audit.update(method2_source_input=source_input,
                    recovery_heating_zone_ids=solar.recovery_heating_zone_ids,
                    recovery_heating_basis=solar.recovery_heating_basis.model_dump(mode='json'))
        recalculated_by_zone = dict(initial_by_zone)
        if zone_id in recalculated_by_zone:
            recalculated_by_zone[zone_id] = [row['heating_need_kwh'] for row in zones[zone_id]['monthly']]
        recalculated = [math.fsum(values) for values in zip(*recalculated_by_zone.values(), strict=True)]
        verify_solar_recovery_heating_months(solar, recalculated)
        solar_recovery_audit.update(recoverable_heat_basis=solar.recoverable_heat_basis.model_dump(mode='json'),
            initial_heating_need_kwh=initial, recalculated_heating_need_kwh=recalculated)
        if solar.served_zone_ids is not None:
            solar_recovery_audit.update(initial_heating_need_kwh_by_zone=initial_by_zone,
                recalculated_heating_need_kwh_by_zone=recalculated_by_zone)
    method1_audit = None
    if method1 is not None:
        zone_id = method1.zone_id
        zone = case.zones[zone_id]
        zones[zone_id], method1_audit = apply_solar_thermal_method1(
            method1, zones, zone.services, heating_pumps.get(zone_id),
            lambda gains: calculate_zone(zone_id, zone, solar_recovered=gains),
            shared_backup=case.shared_supply is not None)
        if solar_fitout_audit is not None:
            method1_audit['future_service_handoff'] = solar_fitout_audit
    monthly = [
        dict(month=index+1,
             heating_need_kwh=math.fsum(zone['monthly'][index]['heating_need_kwh'] for zone in zones.values()),
             interzone_residual_kwh=math.fsum(
                 zone['monthly'][index].get('interzone_transmission_kwh', 0.) for zone in zones.values()))
        for index in range(12)
    ]
    result = dict(method=case.method, temperature_boundary=case.temperature_boundary,
                input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
                partition_inputs=[p.model_dump(mode='json') for p in case.partitions],
                **(dict(occupancy_calendar=case.model_dump(mode='json')['occupancy_calendar'])
                   if case.occupancy_calendar else {}),
                zones=zones, monthly=monthly, annual_heating_need_kwh=math.fsum(
                    row['heating_need_kwh'] for row in monthly),
                full_czech_penb_validated=False, can_issue=False)
    if method1_audit is not None:
        result['solar_thermal_method1_audit'] = method1_audit
    if recovery or physical_audit or pumps_by_owner:
        result['dhw_loss_recovery_audit']=dict(
            owners={zid:spec.model_dump(mode='json') for zid,spec in recovery.items()},
            physical_components_by_owner=physical_audit,pumps_by_owner=pumps_by_owner,
            potential_internal_gain_kwh_by_zone=gains_by_zone,
            gross_loss_stays_in_dhw_generator_need=True)
    if heating_pipe_audit:
        result['heating_distribution_audit'] = dict(pipes_by_owner=heating_pipe_audit, gross_loss_kwh_by_owner=heating_pipe_losses,
            potential_internal_gain_kwh_by_zone=pipe_gains)
    if heating_pumps:
        result['heating_pump_audit'] = dict(owners=heating_pumps, room_gains_kwh_by_zone=heating_gains)
    missing = [zone_id for zone_id, zone in case.zones.items()
               if zone.fans is None and any(m.mechanical_flow_m3_h for m in (*zone.operation, *zone.unoccupied_months))]
    fan_books = [zone['fan_electricity'] for zone in zones.values() if 'fan_electricity' in zone]
    if missing or fan_books:
        result['fan_electricity'] = dict(missing_mechanical_zone_ids=missing)
    if fan_books and not missing:
        for side in ('actual', 'reference'):
            key = side+'_kwh'
            series = [math.fsum(book['monthly'][i][key] for book in fan_books) for i in range(12)]
            result['fan_electricity'][side+'_monthly_kwh'] = series
            result['fan_electricity'][side+'_annual_kwh'] = math.fsum(series)
    if all('delivered_energy' in zone for zone in zones.values()):
        shared = case.shared_supply is not None
        transfer_audit = {}
        for zid, transfer in (case.shared_heating_transfer or {}).items():
            if 'heating_thermal_operands' in zones[zid]:
                transfer_audit[zid] = dict(zones[zid]['heating_thermal_operands'])
            else:
                transfer_audit[zid] = _heating_transfer(zones[zid]['monthly'], transfer,
                    heating_pipe_losses.get(zid), heating_pumps.get(zid), heating_pipe_audit.get(zid))
        if solar is not None:
            zone_id = solar.zone_id
            result['solar_thermal_audit'] = apply_solar_thermal(
                solar, case.zones[zone_id].services, zones, heating_pumps.get(zone_id),
                calculation=solar_calculation, shared_backup=shared)
            result['solar_thermal_audit'].update(solar_recovery_audit)
            if solar_fitout_audit is not None:
                result['solar_thermal_audit']['future_service_handoff'] = solar_fitout_audit
        if shared:
            result['shared_supply_audit'] = apply_shared_supply(
                case, zones, heating_pumps, transfer_audit, shared_downstream_auxiliary)
        books = [zone['delivered_energy'] for zone in zones.values()]
        result['delivered_energy'] = summarize_delivery(
            row for book in books for row in book['monthly'])
    return result



def apply_solar_thermal_method1(solar, zones, services, heating_pump, recalculate, *, shared_backup):
    calculation = penb_solar_thermal_method1.calculate(solar.method1)
    rows = calculation['periods']
    zone = zones[solar.zone_id]
    audit = dict(zone_id=solar.zone_id, method1=calculation, monthly_building_integration=True)
    if solar.served_zone_ids is not None:
        audit.update(served_zone_ids=solar.served_zone_ids,
                     zonal_distribution_basis=solar.zonal_distribution_basis.model_dump(mode='json'))
        if solar.method1.recovery_fraction:
            audit['recoverable_heat_receiving_zone_id'] = solar.zone_id
    if solar.method1.layout == 'PAR':
        if solar.method1.storage_location != 'OUTSIDE' and any(row['backup_storage_loss_kwh'] < 0 for row in rows):
            raise ValueError('Záporná výměna tepla záložní části zásobníku Eq9 vyžaduje umístění mimo tepelnou obálku.')
    if solar.method1.recovery_fraction:
        initial = [row['heating_need_kwh'] for row in zone['monthly']]
        gains = [row['recoverable_loss_kwh'] for row in rows]
        zone = recalculate(gains)
        recalculated = [row['heating_need_kwh'] for row in zone['monthly']]
        for source, before, after in zip(solar.method1.periods, initial, recalculated, strict=True):
            if (source.heating_need_kwh > 0) != (before > 1e-8) or (before > 1e-8) != (after > 1e-8):
                raise ValueError(f'Podmínka vratného tepla metody 1 v měsíci {source.month} neodpovídá vytápění před i po přepočtu.')
        audit.update(initial_heating_need_kwh=initial, recalculated_heating_need_kwh=recalculated)
    waters = {zid: (zone if zid == solar.zone_id else zones[zid])['dhw_thermal_operands']
              for zid in solar.served_zones}
    total_needs = [math.fsum(values) for values in zip(
        *(water['generator_need_kwh'] for water in waters.values()), strict=True)]
    # In PAR, Qaux,net includes the Eq9 exchange. Eq9 remains visible for recovery and audit.
    common_flows = dict(
        solar_output_kwh=[row['solar_output_kwh'] for row in rows],
        solar_auxiliary_electricity_kwh=[row['solar_auxiliary_kwh'] for row in rows],
        backup_generator_need_kwh=[math.fsum((row['backup_output_kwh'], row['backup_pipe_loss_kwh'],
                                             row['backup_losses_kwh'])) for row in rows],
    )
    for basis_key, (operand_key, row_key, equation) in solar.active_boundaries.items():
        audit[basis_key] = getattr(solar, basis_key).model_dump(mode='json')
        series = [row[row_key] for row in rows]
        if equation == 11:
            waters[solar.zone_id][operand_key] = series
        else:
            common_flows[operand_key] = series
    zero_demand_flow_months = []
    for index, (row, need) in enumerate(zip(rows, total_needs, strict=True)):
        if not math.isclose(row['dhw_need_kwh'], need, rel_tol=1e-12, abs_tol=1e-8):
            raise ValueError(f'Potřeba TV metody 1 v měsíci {row["month"]} neodpovídá tepelné bilanci.')
        if solar.served_zone_ids is not None and not need and any(series[index] for series in common_flows.values()):
            zero_demand_flow_months.append(row['month'])
    if zero_demand_flow_months:
        audit.update(zero_demand_flow_owner_zone_id=solar.zone_id, zero_demand_flow_months=zero_demand_flow_months)
    for zid, water in waters.items():
        shares = [1.]*12 if solar.served_zone_ids is None else [
            need/total if total else float(zid == solar.zone_id)
            for need, total in zip(water['generator_need_kwh'], total_needs, strict=True)]
        water.update({key: [flow*share for flow, share in zip(series, shares, strict=True)]
                      for key, series in common_flows.items()})
    if shared_backup:
        audit['shared_backup'] = True
    else:
        zone['delivered_energy'] = monthly_delivered(services, zone['monthly'], zone.get('fan_electricity'),
                                                   waters[solar.zone_id], heating_pump, zone.get('heating_thermal_operands'))
    return zone, audit


def verify_solar_recovery_heating_months(solar, heating_needs):
    for month, need in zip(solar.method2.months, heating_needs, strict=True):
        if (month.heating_distribution_heat_kwh > 0.) != (need > 1e-8):
            raise ValueError(f'Podmínka vratného tepla podle rovnice 43 v měsíci {month.month} neodpovídá měsíční potřebě vytápění.')


def solar_recovery_distribution(solar, zones):
    monthly = [zones[zid]['heating_thermal_operands']['generator_output_required_kwh']
               for zid in solar.recovery_heating_zone_ids]
    return [math.fsum(values) for values in zip(*monthly, strict=True)]


def verify_solar_recovery_distribution(solar, zones):
    for month, need in zip(solar.method2.months, solar_recovery_distribution(solar, zones), strict=True):
        if not math.isclose(month.heating_distribution_heat_kwh, need, rel_tol=1e-12, abs_tol=1e-8):
            raise ValueError(f'Vstup otopných okruhů pro rovnici 43 v měsíci {month.month} neodpovídá společnému rozvodu.')


def solar_recovery_gains(calculation):
    gains = [math.fsum(port['recoverable_heat_kwh'] for port in month['services'].values())
             for month in calculation['monthly']]
    if any(gain < 0. for gain in gains):
        raise ValueError('Záporný vratný tok solárního systému vyžaduje vlastní model tepelné ztráty zóny.')
    return gains


def verify_solar_service_needs(months, use, needs):
    for index, (month, need) in enumerate(zip(months, needs, strict=True), 1):
        if not math.isclose(month['services'][use]['required_distribution_heat_kwh'], need,
                            rel_tol=1e-12, abs_tol=1e-8):
            label = 'TV' if use == 'dhw' else 'vytápění'
            raise ValueError(f'Solární potřeba na vstupu rozvodu {label} v měsíci {index} neodpovídá měsíční bilanci.')


def solar_service_input(original, zones, served, selected):
    """Bind distribution demand without changing plant and product data."""
    updated = deepcopy(original)
    need_keys = {'dhw':'generator_need_kwh','heating':'generator_output_required_kwh'}
    needs = {}
    for use in selected:
        series = [zones[zid][use+'_thermal_operands'][need_keys[use]] for zid in served]
        needs[use] = [math.fsum(parts) for parts in zip(*series, strict=True)]
    if 'periods' in updated:
        for period, need in zip(updated['periods'], needs['dhw'], strict=True):
            period['dhw_need_kwh'] = need
    else:
        for index, month in enumerate(updated['months']):
            services = month['services']
            for use, demand in needs.items():
                services[use]['required_distribution_heat_kwh'] = demand[index]
                if use == 'heating':
                    month['heating_distribution_heat_kwh'] = demand[index]
            total = math.fsum(port['required_distribution_heat_kwh'] for port in services.values())
            for port in services.values():
                if 'allocation_fraction' in port:
                    port['allocation_fraction'] = port['required_distribution_heat_kwh']/total if total else 0.
    return updated


def calculate_combined_solar_recovery(solar, zones, recalculate):
    """Solve the zone gain and the Method 2 service shares on the same monthly state."""
    source_input = solar.method2.model_dump(mode='json')
    effective_input = solar.method2.model_dump(mode='json')
    heating_key = 'generator_output_required_kwh'
    owner_needs = zones[solar.zone_id]['heating_thermal_operands'][heating_key]
    other_needs = [zones[zid]['heating_thermal_operands'][heating_key]
                   for zid in solar.served_zones if zid != solar.zone_id]
    verify_solar_service_needs(source_input['months'], 'heating',
                              [math.fsum(values) for values in zip(owner_needs, *other_needs, strict=True)])
    gains = [0.]*12
    tolerance = 1e-9
    for iteration in range(1, 129):
        zone = recalculate(gains)
        needs = zone['heating_thermal_operands'][heating_key]
        for month, values in zip(effective_input['months'], zip(needs, *other_needs, strict=True), strict=True):
            need = math.fsum(values)
            month['heating_distribution_heat_kwh'] = need
            month['services']['heating']['required_distribution_heat_kwh'] = need
            total = math.fsum(port['required_distribution_heat_kwh'] for port in month['services'].values())
            for port in month['services'].values():
                if 'allocation_fraction' in port:
                    port['allocation_fraction'] = port['required_distribution_heat_kwh']/total if total else 0.
        calculation = penb_solar_thermal15316.calculate(effective_input)
        target = solar_recovery_gains(calculation)
        residuals = [abs(applied-calculated) for applied, calculated in zip(gains, target, strict=True)]
        residual = max(residuals)
        if residual <= tolerance:
            return zone, calculation, dict(method2_source_input=source_input,
                recovery_iteration=dict(iterations=iteration, tolerance_kwh=tolerance,
                                        maximum_residual_kwh=residual))
        # Damping limits overshoot when heat recovery changes the service shares.
        gains = [.5*(applied+calculated) for applied, calculated in zip(gains, target, strict=True)]
    month = residuals.index(residual)+1
    raise ValueError(f'Iterace vratného tepla podle rovnice 43 neuzavřela bilanci v měsíci {month}.')


def apply_solar_thermal(solar, services, zones, heating_pump, *, calculation=None, shared_backup=False):
    ports = {}
    if solar.serves_dhw:
        ports['dhw'] = 'dhw_thermal_operands', 'generator_need_kwh'
    if solar.serves_heating:
        ports['heating'] = 'heating_thermal_operands', 'generator_output_required_kwh'
    zonal_operands = {use: {zid: zones[zid][key] for zid in solar.served_zones}
                      for use, (key, _) in ports.items()}
    totals = {use: [math.fsum(values) for values in zip(
        *(row[need_key] for row in zonal_operands[use].values()), strict=True)]
        for use, (_, need_key) in ports.items()}
    selected = solar.method2.model_dump(mode='json') if calculation is None else calculation['input']
    for use, needs in totals.items():
        verify_solar_service_needs(selected['months'], use, needs)
    if calculation is None:
        calculation = penb_solar_thermal15316.calculate(solar.method2)
    parallel = solar.method2.system.layout == 'PAR'
    storage = solar.method2.system.storage_ambient
    has_backup_pipe_loss = bool(solar.method2.system.backup_pipe_loss_factor)
    has_backup_auxiliary = solar.has_backup_auxiliary
    has_backup_thermal_loss = solar.has_backup_thermal_loss
    for use, (_, need_key) in ports.items():
        rows = [month['services'][use] for month in calculation['monthly']]
        if (parallel or solar.serves_heating) and (storage is None or storage.location != 'OUTSIDE') and any(
                row['backup_store_loss_kwh'] < 0. or row['solar_store_loss_kwh'] < 0. for row in rows):
            raise ValueError('Záporná výměna tepla solárního zásobníku vyžaduje doložené umístění mimo tepelnou obálku.')
        for zone_id, operands in zonal_operands[use].items():
            shares = [need/total if total else 0. for need, total in zip(
                operands[need_key], totals[use], strict=True)] if solar.served_zone_ids is not None else [1.]*12
            if parallel:
                operands['solar_backup_store_exchange_kwh'] = [
                    row['backup_store_loss_kwh']*share for row, share in zip(rows, shares, strict=True)]
            if has_backup_pipe_loss:
                operands['solar_backup_pipe_loss_kwh'] = [
                    row['backup_pipe_loss_kwh']*share for row, share in zip(rows, shares, strict=True)]
            if has_backup_auxiliary:
                operands['solar_backup_auxiliary_electricity_kwh'] = [
                    row['backup_auxiliary_kwh']*share for row, share in zip(rows, shares, strict=True)]
            if has_backup_thermal_loss:
                operands['solar_backup_thermal_loss_kwh'] = [
                    row['backup_losses_kwh']*share for row, share in zip(rows, shares, strict=True)]
            if solar.method2.system.recoverable_loss_fraction and zone_id == solar.zone_id:
                operands['solar_recoverable_heat_kwh'] = [row['recoverable_heat_kwh'] for row in rows]
            operands.update(solar_output_kwh=[
                                row['solar_output_kwh']*share for row, share in zip(rows, shares, strict=True)],
                            backup_generator_need_kwh=[math.fsum((row['backup_output_kwh'],
                                row['backup_pipe_loss_kwh'], row['backup_losses_kwh']))*share
                                for row, share in zip(rows, shares, strict=True)],
                            solar_auxiliary_electricity_kwh=[
                                row['solar_auxiliary_kwh']*share for row, share in zip(rows, shares, strict=True)])
    result = dict(zone_id=solar.zone_id, method2=calculation, monthly_building_integration=True)
    if shared_backup:
        result['shared_backup'] = True
    else:
        zone = zones[solar.zone_id]
        zone['delivered_energy'] = monthly_delivered(services, zone['monthly'], zone.get('fan_electricity'),
            zone.get('dhw_thermal_operands'), heating_pump, zone.get('heating_thermal_operands'))
    if solar.served_zone_ids is not None:
        result['served_zone_ids'] = solar.served_zone_ids
        result['zonal_distribution_basis'] = solar.zonal_distribution_basis.model_dump(mode='json')
    if has_backup_pipe_loss:
        result['backup_pipe_loss_basis'] = solar.backup_pipe_loss_basis.model_dump(mode='json')
    if has_backup_auxiliary:
        result['backup_auxiliary_basis'] = solar.backup_auxiliary_basis.model_dump(mode='json')
    if has_backup_thermal_loss:
        result['backup_thermal_loss_basis'] = solar.backup_thermal_loss_basis.model_dump(mode='json')
    return result


def apply_shared_supply(case, zones, heating_pumps, transfer_audit, downstream_auxiliary=None):
    books = {zid: zone['delivered_energy']['monthly'] for zid, zone in zones.items()}
    owners = case.shared_owners()
    downstream_auxiliary = downstream_auxiliary or {}
    needs = {use: {zid: [math.fsum(row['carrier_kwh_by_service'][use].values()) for row in rows]
                   for zid, rows in books.items() if zid in served} for use,served in owners.items()}
    for zid,zone in zones.items():
        if zid in owners['dhw'] and 'dhw_thermal_operands' in zone:
            water = zone['dhw_thermal_operands']
            needs['dhw'][zid] = water.get('backup_generator_need_kwh', water['generator_need_kwh'])
        if zid in owners['heating']:
            needs['heating'][zid] = [row['heating_need_kwh'] for row in zone['monthly']]
    for zid, audit in transfer_audit.items():
        heating = zones[zid].get('heating_thermal_operands', {})
        needs['heating'][zid] = heating.get('backup_generator_need_kwh', audit['generator_output_required_kwh'])
    totals = {use: [math.fsum(values[index] for values in zonal.values()) for index in range(12)]
              for use, zonal in needs.items()}
    duration = [month.hours for month in next(iter(case.zones.values())).climate]
    calendars = case.shared_source_availability
    solar_backup_auxiliary = None
    solar_backup_auxiliary_source_id = None
    solar_backup_thermal_loss = None
    solar_backup_thermal_loss_source_id = None
    def solar_service_book(key):
        book = {}
        for use, operand in (('heating', 'heating_thermal_operands'), ('dhw', 'dhw_thermal_operands')):
            series = [zone.get(operand, {}).get(key, [0.]*12) for zid,zone in zones.items() if zid in owners[use]]
            book[use] = [math.fsum(values) for values in zip(*series, strict=True)] if series else [0.]*12
        return book

    if case.solar_thermal is not None and case.solar_thermal.has_backup_auxiliary:
        solar_backup_auxiliary_source_id = (case.solar_thermal.backup_auxiliary_source_id
                                           or case.shared_supply.sources[0].id)
        solar_backup_auxiliary = solar_service_book('solar_backup_auxiliary_electricity_kwh')
    if case.solar_thermal is not None and case.solar_thermal.has_backup_thermal_loss:
        solar_backup_thermal_loss_source_id = (case.solar_thermal.backup_thermal_loss_source_id
                                              or case.shared_supply.sources[0].id)
        solar_backup_thermal_loss = solar_service_book('solar_backup_thermal_loss_kwh')
    method1 = case.solar_thermal_method1
    method1_auxiliary = method1 is not None and 'backup_auxiliary_basis' in method1.active_boundaries
    if method1_auxiliary:
        solar_backup_auxiliary_source_id = method1.backup_auxiliary_source_id
        solar_backup_auxiliary = solar_service_book('solar_backup_auxiliary_electricity_kwh')
    if method1 is not None and 'backup_thermal_loss_basis' in method1.active_boundaries:
        solar_backup_thermal_loss_source_id = method1.backup_thermal_loss_source_id or case.shared_supply.sources[0].id
        solar_backup_thermal_loss = solar_service_book('solar_backup_thermal_loss_kwh')
    generation = penb_shared_supply.evaluate(totals['heating'], totals['dhw'], case.shared_supply,
        period_hours=duration,
        source_available_hours={key: value.available_hours for key, value in calendars.items()
                                if value.available_hours is not None},
        source_available_power_kw={key: {'heating': value.heating_available_kw, 'dhw': value.dhw_available_kw}
                                   for key, value in calendars.items()},
        source_monthly_efficiency={key: {service: getattr(value, service+'_efficiency')
                                        for service in ('heating', 'dhw')
                                        if getattr(value, service+'_efficiency') is not None}
                                   for key, value in calendars.items()
                                   if value.heating_efficiency is not None or value.dhw_efficiency is not None},
        solar_backup_auxiliary_by_service={'dhw': solar_backup_auxiliary['dhw']} if method1_auxiliary else solar_backup_auxiliary,
        solar_backup_auxiliary_source_id=solar_backup_auxiliary_source_id,
        solar_backup_auxiliary_equation=12 if method1_auxiliary else 46,
        solar_backup_thermal_loss_by_service=solar_backup_thermal_loss,
        solar_backup_thermal_loss_source_id=solar_backup_thermal_loss_source_id,
        solar_backup_thermal_loss_equation=13 if method1 is not None else 48)
    for source in generation['audit']['sources']:
        if source['id'] in calendars:
            source['monthly_availability'] = calendars[source['id']].model_dump(mode='json')
        for service, total in totals.items():
            flows = source['services'][service]['period_flows']
            flows['generator_output_coverage_fraction'] = [
                supplied / required if required else None
                for supplied, required in zip(flows['generator_output_kwh'], total)]
    generator_auxiliary = {use: generation[use]['auxiliary'] for use in totals}
    allocation_audit = None
    allocation = case.shared_generation_auxiliary_allocation
    if allocation is not None:
        allocation_audit = generation_auxiliary_allocation(generation['audit']['sources'], allocation)
        generator_auxiliary = allocation_audit['allocated_kwh_by_service']
    explicit_standby = case.shared_service_zones.standby_owner_by_service if case.shared_service_zones is not None else {}
    standby_owner = {use: explicit_standby.get(use,
        case.shared_standby_owner_zone if case.shared_standby_owner_zone in served
        else next(iter(served)) if len(served)==1 else None) for use,served in owners.items()}
    if any(standby_owner[use] is None and any(value>1e-9 and demand==0.
            for value,demand in zip(series,totals[use],strict=True)) for use,series in generator_auxiliary.items()):
        raise ValueError('Pohotovostní elektřina společného zdroje vyžaduje připojeného vlastníka dané služby.')
    for zid, rows in books.items():
        for index, row in enumerate(rows):
            for use in totals:
                if zid not in owners[use]:
                    continue
                total = totals[use][index]
                share = needs[use][zid][index]/total if total else float(zid==standby_owner[use])
                generated = generation[use]
                carrier = {key: float(series[index])*share for key, series in generated['carriers'].items()}
                ambient = float(generated['ambient'][index])*share
                if ambient:
                    carrier['ambient'] = ambient
                auxiliary = float(generator_auxiliary[use][index])*share
                downstream = downstream_auxiliary.get(use, {}).get(zid)
                if downstream is not None:
                    auxiliary += downstream[index]
                if use=='heating' and zid in heating_pumps:
                    auxiliary += heating_pumps[zid]['electricity_kwh'][index]
                if use=='dhw':
                    operands=zones[zid].get('dhw_thermal_operands',{})
                    auxiliary+=math.fsum(operands[key][index] for key in ('electric_trace_kwh','pump_electricity_kwh') if key in operands)
                else:
                    operands = zones[zid].get('heating_thermal_operands', {})
                if 'solar_output_kwh' in operands:
                    carrier['onsite_solar_thermal'] = operands['solar_output_kwh'][index]
                    auxiliary += operands['solar_auxiliary_electricity_kwh'][index]
                carrier['electricity'] = carrier.get('electricity', 0.)+auxiliary
                row['carrier_kwh_by_service'][use] = carrier
                row['auxiliary_kwh_by_service'][use] = auxiliary
        zones[zid]['delivered_energy'] = summarize_delivery(rows)
    solar = case.solar_thermal or method1
    return dict(generation['audit'], period='monthly', standby_owner_zone=case.shared_standby_owner_zone,
                heating_transfer_by_zone=transfer_audit, generator_output_required_kwh_by_service=totals,
                **(dict(downstream_auxiliary_kwh_by_service=downstream_auxiliary) if downstream_auxiliary else {}),
                **(dict(solar_backup_owner_zone=solar.zone_id) if solar is not None else {}),
                **(dict(generator_output_required_kwh_by_zone_and_service=needs)
                   if solar is not None or case.shared_service_zones is not None else {}),
                **(dict(service_zones={use:sorted(zids) for use,zids in owners.items()},
                    service_zones_source_basis=case.shared_service_zones.source_basis.model_dump(mode='json'),
                    standby_owner_by_service=standby_owner) if case.shared_service_zones is not None else {}),
                **(dict(solar_backup_eq46_source_id=solar_backup_auxiliary_source_id,
                        solar_backup_auxiliary_eq46_kwh_by_service=solar_backup_auxiliary)
                   if solar_backup_auxiliary is not None and not method1_auxiliary else {}),
                **(dict(solar_backup_eq12_source_id=solar_backup_auxiliary_source_id,
                        solar_backup_auxiliary_eq12_kwh_by_service=solar_backup_auxiliary)
                   if method1_auxiliary else {}),
                **(dict(solar_backup_eq48_source_id=solar_backup_thermal_loss_source_id,
                        solar_backup_thermal_loss_eq48_kwh_by_service=solar_backup_thermal_loss)
                   if solar_backup_thermal_loss is not None and method1 is None else {}),
                **(dict(solar_backup_eq13_source_id=solar_backup_thermal_loss_source_id,
                        solar_backup_thermal_loss_eq13_kwh_by_service=solar_backup_thermal_loss)
                   if solar_backup_thermal_loss is not None and method1 is not None else {}),
                **(dict(generation_auxiliary_allocation=allocation_audit) if allocation_audit is not None else {}))


def generation_auxiliary_allocation(sources, allocation):
    """Allocate summed generation auxiliaries by EN 15316-1, §6.9.2, Eq. 30."""
    outputs = {'heating': [], 'dhw': []}
    allocated = {'heating': [], 'dhw': []}
    totals = []
    by_service = {use: [source['services'][use]['period_flows'] for source in sources]
                  for use in outputs}
    for index, operating_services in enumerate(allocation.active_services_by_month):
        heat = {use: math.fsum(row['generator_output_kwh'][index] for row in rows)
                for use, rows in by_service.items()}
        total_heat = math.fsum(heat.values())
        total_auxiliary = math.fsum(row['auxiliary_kwh'][index] for rows in by_service.values() for row in rows)
        totals.append(total_auxiliary)
        if total_heat:
            fractions = {use: value/total_heat for use, value in heat.items()}
        else:
            if operating_services == 'none' and total_auxiliary:
                raise ValueError(f'Při nulové výrobě a pomocné spotřebě v měsíci {index+1} doložte služby v provozu.')
            fractions = {use: .5 if operating_services == 'heating_and_dhw' else float(operating_services == use)
                         for use in outputs}
        for use in outputs:
            outputs[use].append(heat[use])
            allocated[use].append(total_auxiliary*fractions[use])
    return dict(method='CSN_EN_15316-1_2018_6.9.2_equation_30', input=allocation.model_dump(mode='json'),
                generator_output_kwh_by_service=outputs, total_generation_auxiliary_kwh=totals,
                allocated_kwh_by_service=allocated)


def _reference_lighting_design(spec, residential):
    source_factor = 1.7 if residential else 1.1
    daylight_factor = .8 if residential else 1.
    power = spec.lit_area_m2*.032*spec.illuminance_lx*source_factor
    series = [power*(daylight_factor*d+n)/1000 for d, n in zip(
        spec.daylight_operating_hours, spec.night_operating_hours)]
    audit = dict(power_w=power, daylight_factor=daylight_factor, source_factor=source_factor,
                 source_basis=spec.source_basis.model_dump(mode='json'))
    if spec.monthly_redistribution is not None:
        series = penb_monthly_services.redistribute_lighting(math.fsum(series), spec.monthly_redistribution)
        audit.update(monthly_redistribution=spec.monthly_redistribution,
            redistribution_source_basis=spec.redistribution_source_basis.model_dump(mode='json'))
    unoccupied_series = {month: power*(daylight_factor*hours.daylight_h+hours.night_h)/1000
                         for month, hours in spec.unoccupied_full_month_hours.items()}
    return series, unoccupied_series, audit


def _apply_reference_lighting(building, lighting, facts):
    lighting_audit = {}
    for zone_id, spec in lighting.items():
        residential = facts[zone_id].residential
        zone = building.zones[zone_id]
        if isinstance(spec, ReferenceLightingSystems):
            designs = {sid: _reference_lighting_design(item, residential)
                       for sid, item in spec.systems.items()}
            series = [math.fsum(values) for values in zip(
                *(months for months, _, _ in designs.values()), strict=True)]
            override_months = set().union(*(alternate.keys() for _, alternate, _ in designs.values()))
            unoccupied_series = {month: math.fsum(alternate.get(month, occupied[month-1])
                for occupied, alternate, _ in designs.values()) for month in sorted(override_months)}
            vacancy = {month.month: month.fraction for month in zone.unoccupied_months}
            audit = dict(source_basis=spec.source_basis.model_dump(mode='json'),
                systems={sid: dict(details, electricity_kwh=_weighted_lighting_months(months, alternate, vacancy),
                    **(dict(occupied_full_month_electricity_kwh=months, unoccupied_full_month_electricity_kwh=alternate)
                       if alternate else {})) for sid, (months, alternate, details) in designs.items()})
        else:
            series, unoccupied_series, audit = _reference_lighting_design(spec, residential)
        zone.services.lighting = MonthlyLighting(source_basis=spec.source_basis, electricity_kwh=series,
            usable_heat_fraction=.8, unoccupied_full_month_electricity_kwh=unoccupied_series)
        for month in zone.unoccupied_months:
            if month.month in unoccupied_series:
                month.system_gain_boundary = 'separate_lighting_same_monthly_average_recovered_system_heat'
        weighted = _weighted_lighting_months(series, unoccupied_series,
            {month.month: month.fraction for month in zone.unoccupied_months})
        lighting_audit[zone_id] = dict(audit, electricity_kwh=weighted,
            **(dict(occupied_full_month_electricity_kwh=series,
                    unoccupied_full_month_electricity_kwh=unoccupied_series)
               if unoccupied_series else {}))
    return lighting_audit


def with_assessed_reference_lighting(building, case):
    selected = {zid: case.reference_lighting[zid] for zid, facts in case.zones.items()
                if facts.reference_lighting_source() is not None}
    if not selected:
        return building, {}
    if any(building.zones[zid].services.lighting is not None for zid in selected):
        raise ValueError('Zóna s referenčním osvětlením nesmí současně zadávat vlastní spotřebu osvětlení.')
    building = building.model_copy(deep=True)
    audit = _apply_reference_lighting(building, selected, case.zones)
    for zid, row in audit.items():
        row.update(case.zones[zid].reference_lighting_audit())
    return building, audit


def compare(case: Comparison, *, project_requirement_route=None, fitout_thermal=None):
    if not fitout_thermal and any(facts.future_fitout_thermal_operations for facts in case.zones.values()):
        raise ValueError('Provoz budoucího vytápění nebo TV vyžaduje ověřené zadání soustav projektu.')
    if any(zone.higher_mechanical_airflow_basis is not None and zone.hygienic_airflow is None
           for zone in case.zones.values()):
        raise ValueError('Vyšší mechanický průtok vyžaduje srovnávací hygienický průtok typického užívání.')
    from .penb_czech import ReferencePrimary, ReferenceZonePrimary, reference_primary
    from .penb_normative import classify

    if any(facts.lighting_new_building_no_spec_basis is not None for facts in case.zones.values()):
        require_new_building_route(project_requirement_route or case.lighting_new_building_route)
    actual_building, actual_lighting_audit = with_assessed_reference_lighting(case.actual, case)
    thermal_fitout_audit = {}
    combined_storage_volume_l = None
    shared_actual_losses = {}
    water_inventory = case.reference_efficiencies.dhw_loss_inventory if case.reference_efficiencies else None
    if fitout_thermal or any(row.physical_storage_shares for row in (water_inventory or {}).values()):
        from . import penb_monthly_fitout_thermal

        combined_storage_volume_l, shared_actual_losses = penb_monthly_fitout_thermal.storage_inventory(case,fitout_thermal or {})

    def calculate_role(building, role, mode_deltas=None, loss_modes=None):
        if not fitout_thermal:
            return calculate_building(building, dhw_recovered_mode_delta=mode_deltas, dhw_derived_loss_modes=loss_modes)
        mode_deltas = {} if mode_deltas is None else mode_deltas
        loss_modes = {} if loss_modes is None else loss_modes
        building, audit = penb_monthly_fitout_thermal.apply(
            building,case,fitout_thermal,role,mode_deltas,loss_modes,combined_storage_volume_l,shared_actual_losses)
        downstream = {}
        solar_ports = {}
        for zid, services in audit.items():
            for use, row in services.items():
                if 'existing_shared_generator_ids' in row:
                    downstream.setdefault(use, {})[zid] = row['auxiliary_electricity_kwh']
                if row.get('existing_solar_heating') or 'existing_solar_dhw_storage' in row:
                    solar_ports.setdefault(use,set()).add(zid)
        result = calculate_building(building, dhw_recovered_mode_delta=mode_deltas, dhw_derived_loss_modes=loss_modes,
                                    shared_downstream_auxiliary=downstream, solar_fitout_ports=solar_ports)
        penb_monthly_fitout_thermal.verify_usage(result, audit)
        if role == 'actual' and shared_actual_losses:
            penb_monthly_fitout_thermal.verify_existing_storage_loss(result,water_inventory,shared_actual_losses)
        thermal_fitout_audit[role] = audit
        return result

    actual = calculate_role(actual_building, 'actual')
    area = math.fsum(zone.energy_reference_area_m2 for zone in case.zones.values())
    references = {}
    for purpose, source in [('classification', case.classification), ('requirement', case.requirement)]:
        if source is None:
            continue
        building = source.building
        water_loss_audit = None
        lighting_audit = None
        heating_auxiliary_audit = {}
        if (case.reference_efficiencies is not None or case.reference_lighting is not None
                or case.reference_heating_auxiliary is not None):
            building = building.model_copy(deep=True)
        for zid, spec in (case.reference_heating_auxiliary or {}).get(purpose, {}).items():
            pump = [.54*w*h/1000 for w,h in zip(spec.pump_base_w,spec.pump_operating_hours)]
            other = list(spec.other_auxiliary_electricity_kwh)
            vacancy = {mode.month: mode.fraction for mode in building.zones[zid].unoccupied_months}
            mode_audit = {}
            for month, operation in spec.unoccupied_full_month_operation.items():
                i = month - 1
                vacant = vacancy[month]
                unoccupied_pump = .54*operation.pump_base_w*operation.pump_full_month_operating_hours/1000
                unoccupied_other = operation.other_full_month_auxiliary_electricity_kwh
                mode_audit[month] = dict(unoccupied_fraction=vacant,
                    occupied_full_month_pump_kwh=pump[i], unoccupied_full_month_pump_kwh=unoccupied_pump,
                    occupied_full_month_other_auxiliary_kwh=other[i], unoccupied_full_month_other_auxiliary_kwh=unoccupied_other)
                pump[i] = (1.-vacant)*pump[i] + vacant*unoccupied_pump
                other[i] = (1.-vacant)*other[i] + vacant*unoccupied_other
            total = [a+b for a,b in zip(pump,other)]
            building.zones[zid].services.heating.auxiliary_electricity_kwh = total
            heating_auxiliary_audit[zid] = dict(input=spec.model_dump(mode='json'), pump_type_factor=.54,
                pump_electricity_kwh=pump, total_auxiliary_electricity_kwh=total)
            if mode_audit:
                heating_auxiliary_audit[zid]['occupancy_operands_by_month'] = mode_audit
        if case.reference_lighting is not None:
            lighting_audit = _apply_reference_lighting(building, case.reference_lighting, case.zones)
        recovered_mode_delta = {}
        derived_loss_modes = {}
        if case.reference_efficiencies is not None:
            inventory = case.reference_efficiencies.dhw_loss_inventory
            if inventory and (building.dhw_loss_recovery_by_owner or building.dhw_physical_losses_by_owner):
                raise ValueError('Odvozené referenční ztráty TV nelze kombinovat s vlastním zadáním jejich návratu.')
            if inventory is not None:
                total_volume = (combined_storage_volume_l if combined_storage_volume_l is not None
                                else math.fsum(row.storage_volume_l for row in inventory.values()))
                storage_factor = 7. if total_volume <= 400. else 5.
                derived_recovery = {}
                water_loss_audit = dict(total_storage_volume_l=total_volume,
                    storage_wh_l_day=storage_factor, inside_distribution_wh_m_day=150., zones={})
            for zone_id, zone in building.zones.items():
                services = zone.services
                services.heating.efficiency = .92*.90*.88
                services.heating.carrier = 'gas'
                if services.dhw is not None:
                    services.dhw.supply.efficiency = .88
                    services.dhw.supply.carrier = 'gas'
                    if inventory is not None and zone_id in inventory:
                        row = inventory[zone_id]
                        storage = [row.storage_volume_l*storage_factor*m.hours/24000 for m in zone.climate]
                        pipe_hours = (list(row.monthly_draw_hours) if row.monthly_draw_hours is not None
                                      else [m.hours for m in zone.climate])
                        mode_losses = {}
                        for mode in zone.unoccupied_months:
                            index = mode.month-1
                            occupied_hours = pipe_hours[index]
                            vacant_hours = row.unoccupied_full_month_draw_hours.get(mode.month, occupied_hours)
                            weighted_hours = (1.-mode.fraction)*occupied_hours+mode.fraction*vacant_hours
                            pipe_hours[index] = weighted_hours
                            mode_losses[mode.month] = {}
                            for name, hours in (('occupied', occupied_hours), ('unoccupied', vacant_hours)):
                                pipe_loss = row.inside_pipe_length_m*150.*hours/24000
                                mode_losses[mode.month][name] = dict(storage_kwh=storage[index],
                                    inside_distribution_kwh=pipe_loss, gross_loss_kwh=storage[index]+pipe_loss,
                                    electric_trace_kwh=0.)
                            if occupied_hours != vacant_hours:
                                for recipient, share in row.inside_distribution_recovery_by_zone.items():
                                    scale = row.inside_pipe_length_m*150./24000*share
                                    if scale:
                                        recovered_mode_delta.setdefault(recipient, {}).setdefault(mode.month, {})[zone_id] = (
                                            scale*(occupied_hours-weighted_hours), scale*(vacant_hours-weighted_hours))
                        derived_loss_modes[zone_id] = mode_losses
                        pipes = [row.inside_pipe_length_m*150.*hours/24000 for hours in pipe_hours]
                        gross=[s+p for s,p in zip(storage,pipes)]
                        water_loss_audit['zones'][zone_id] = dict(storage_kwh=storage, inside_distribution_kwh=pipes,
                            operating_boundary=row.operating_boundary, inside_distribution_operating_hours=pipe_hours,
                            outside_pipe_length_m=row.outside_pipe_length_m, outside_distribution_kwh=[0.]*12,
                            source_basis=row.source_basis.model_dump(mode='json'),
                            **(dict(physical_storage_shares=[item.model_dump(mode='json') for item in row.physical_storage_shares])
                               if row.physical_storage_shares else {}),
                            **(dict(occupancy_mode_losses=mode_losses) if mode_losses else {}))
                        if row.recovery_basis is None:
                            services.dhw.unrecovered_storage_and_distribution_kwh = gross
                        else:
                            gains={}
                            for recipient in row.storage_recovery_by_zone.keys()|row.inside_distribution_recovery_by_zone.keys():
                                tank_fraction=row.storage_recovery_by_zone.get(recipient,0.)
                                pipe_fraction=row.inside_distribution_recovery_by_zone.get(recipient,0.)
                                gains[recipient]=[s*tank_fraction+p*pipe_fraction for s,p in zip(storage,pipes)]
                            derived_recovery[zone_id]=WaterLossRecovery(source_basis=row.recovery_basis,
                                gross_storage_and_distribution_loss_kwh=gross,
                                recoverable_fraction_by_receiving_zone={
                                    zid:[min(1.,gain/q) if q else 0. for gain,q in zip(series,gross)] for zid,series in gains.items()})
                            water_loss_audit['zones'][zone_id]['potential_internal_gain_kwh_by_zone']=gains
            if inventory is not None and derived_recovery:
                building.dhw_loss_recovery_by_owner=derived_recovery
        result = calculate_role(building, purpose, recovered_mode_delta, derived_loss_modes)
        delivered = result['delivered_energy']
        reference_accounting = {
            service: math.fsum(carriers.values())-delivered['annual_auxiliary_kwh_by_service'].get(service, 0.)
            for service, carriers in delivered['annual_carrier_kwh_by_service'].items()}
        reference_accounting['auxiliary'] = math.fsum(delivered['annual_auxiliary_kwh_by_service'].values())
        primary = reference_primary(ReferencePrimary(
            purpose=purpose, requirement_regime=case.requirement_regime if purpose == 'requirement' else 'nzeb_2022',
            zones=[ReferenceZonePrimary(id=zone_id, residential=zone.residential,
                reference_area_m2=zone.energy_reference_area_m2,
                reference_heating_need_kwh=result['zones'][zone_id]['annual_heating_need_kwh'])
                for zone_id, zone in case.zones.items()],
            reference_delivered_by_end_use_kwh=reference_accounting))
        delivered.pop('annual_nonrenewable_primary_kwh')
        references[purpose] = dict(building=result, primary=primary, source_basis=source.source_basis.model_dump(mode='json'),
            reference_primary_accounting_kwh=reference_accounting,
            water_loss_audit=water_loss_audit,
            lighting_audit=lighting_audit,
            **(dict(heating_auxiliary_audit=heating_auxiliary_audit) if heating_auxiliary_audit else {}),
            efficiency_basis=case.reference_efficiencies.model_dump(mode='json') if case.reference_efficiencies is not None else None)
    ref = references['classification']
    actual_delivery = actual['delivered_energy']
    reference_delivery = ref['building']['delivered_energy']
    indicator_inputs = [
        ('delivered', 'delivered', actual_delivery['annual_delivered_kwh'], reference_delivery['annual_delivered_kwh']),
        ('nonrenewable_primary', 'nonrenewable_primary', actual_delivery['annual_nonrenewable_primary_kwh'],
         ref['primary']['nonrenewable_primary_reference_kwh']),
    ]
    actual_services = actual_delivery['annual_carrier_kwh_by_service']
    reference_services = reference_delivery['annual_carrier_kwh_by_service']
    for service, scale in [('heating', 'heating_cooling'), ('dhw', 'dhw_humidity'),
                           ('ventilation', 'lighting_ventilation'), ('lighting', 'lighting_ventilation')]:
        if service in actual_services or service in reference_services:
            indicator_inputs.append((service, scale, math.fsum(actual_services.get(service, {}).values()),
                                     math.fsum(reference_services.get(service, {}).values())))
    indicators = {
        name: dict(actual_kwh_m2a=value/area, reference_kwh_m2a=target/area, **classify(scale, value, target))
        for name, scale, value, target in indicator_inputs}
    higher_mechanical = {
        zid: facts.higher_mechanical_airflow_basis.model_dump(mode='json')
        for zid, facts in case.zones.items() if facts.higher_mechanical_airflow_basis is not None}
    return dict(method=case.method, input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
                energy_reference_area_m2=area, actual=actual, references=references, indicators=indicators,
                **({'higher_mechanical_airflow_basis_by_zone': higher_mechanical} if higher_mechanical else {}),
                **({'actual_reference_lighting_audit': actual_lighting_audit} if actual_lighting_audit else {}),
                **({'monthly_future_thermal_audit': thermal_fitout_audit} if thermal_fitout_audit else {}),
                reference_inputs_independently_verified=False, full_czech_penb_validated=False, can_issue=False)
