"""Source-bound monthly solar-thermal service ports, EN15316-4-3 method2.

The common one-service operator (§6.1.2.5.4, Eq29–48) receives already
prepared H/TV operands from tables12/13. It never invents the disputed TV
reference-temperature equation20 or disaggregates monthly heat into hours.
Collector/store/pump sharing is explicit and checked across both services.
This component is separate from the hourly whole-building system compiler.
"""
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD = 'CSN-EN15316-4-3:2019-method2-prepared-monthly-services-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Positive = Annotated[Number, Field(gt=0,le=1e12)]
Nonnegative = Annotated[Number, Field(ge=0,le=1e12)]
Fraction = Annotated[Number, Field(ge=0, le=1)]
Temperature = Annotated[Number, Field(ge=-80, le=200)]
HOURS = [744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744]


class Correlation(Model):
    source_basis: Basis
    coefficients: list[Number] = Field(min_length=6, max_length=6)
    application_factor: Positive


class StorageAmbient(Model):
    source_basis: Basis
    location: Literal['HS', 'NHS', 'OUTSIDE']
    heated_room_temperature_c: Temperature | None = None

    @model_validator(mode='after')
    def heated_room(self):
        if self.location != 'OUTSIDE' and self.heated_room_temperature_c is None:
            raise ValueError('Umístění zásobníku HS nebo NHS vyžaduje doloženou pevnou teplotu vytápěného prostoru.')
        return self

    def temperature(self, outdoor_c: float) -> float:
        if self.location == 'OUTSIDE':
            return outdoor_c
        if self.location == 'HS':
            return self.heated_room_temperature_c
        return (self.heated_room_temperature_c + outdoor_c) / 2


class System(Model):
    source_basis: Basis
    collector_area_m2: Positive
    collector_peak_efficiency: Fraction
    incidence_modifier: Nonnegative
    collector_linear_loss_w_m2k: Nonnegative
    collector_quadratic_loss_w_m2k2: Nonnegative
    pipe_loss_w_k: Nonnegative = Field(description='Celkový součinitel ztrát potrubí jednoho kolektorového okruhu pro rovnici 34.')
    loop_efficiency: Fraction
    tank_volume_l: Positive
    backup_volume_l: Nonnegative
    backup_control_factor: Fraction
    layout: Literal['SER', 'PAR']
    tank_loss_w_k: Nonnegative
    storage_ambient: StorageAmbient | None = None
    pump_input_w: Nonnegative
    annual_pump_hours: Annotated[Number, Field(ge=0, le=8760)]
    backup_pipe_loss_factor: Nonnegative
    recoverable_loss_fraction: Fraction
    backup_losses_included_in_generator_efficiency: bool
    correlation: Correlation

    @model_validator(mode='after')
    def storage(self):
        if self.backup_volume_l > self.tank_volume_l:
            raise ValueError('Objem záložního ohřevu nesmí přesahovat celý zásobník.')
        if self.layout == 'PAR' and self.backup_control_factor*self.backup_volume_l >= self.tank_volume_l:
            raise ValueError('Paralelní systém musí mít kladný objem solární části zásobníku.')
        return self


class Service(Model):
    source_basis: Basis
    reference_temperature_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    allocation_fraction: Fraction | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Volitelný kontrolní podíl. Bez něj se podíl odvodí z měsíčních potřeb služeb.')
    required_distribution_heat_kwh: Nonnegative
    reference_temperature_c: Temperature | None = Field(default=None, exclude_if=lambda value: value is None)
    low_temperature_c: Temperature
    high_temperature_c: Temperature
    backup_setpoint_c: Temperature
    nominal_backup_auxiliary_kwh: Nonnegative
    nominal_backup_losses_kwh: Nonnegative

    @model_validator(mode='after')
    def ordered(self):
        if (self.reference_temperature_c is None) != (self.reference_temperature_basis is None):
            raise ValueError('Připravená referenční teplota vyžaduje doloženou hodnotu i její zdroj.')
        if self.high_temperature_c < self.low_temperature_c:
            raise ValueError('Horní solární teplota musí být alespoň spodní.')
        if self.allocation_fraction is not None and (
                (self.required_distribution_heat_kwh > 0) != (self.allocation_fraction > 0)):
            raise ValueError('Aktivní solární režim potřebuje kladný a jednoznačně přidělený díl soustavy.')
        return self


class Month(Model):
    month: int = Field(ge=1, le=12, strict=True)
    mean_plane_irradiance_w_m2: Annotated[Number, Field(ge=0, le=1500)]
    outdoor_temperature_c: Temperature
    store_ambient_temperature_c: Temperature | None = None
    heating_distribution_heat_kwh: Nonnegative
    services: dict[Literal['heating', 'dhw'], Service] = Field(min_length=1, max_length=2)

    def expected_allocations(self):
        total = math.fsum(service.required_distribution_heat_kwh for service in self.services.values())
        return {use: service.required_distribution_heat_kwh/total if total else 0.
                for use, service in self.services.items()}

    @model_validator(mode='after')
    def sharing(self):
        expected = self.expected_allocations()
        total = math.fsum(expected[use] if service.allocation_fraction is None else service.allocation_fraction
                          for use, service in self.services.items())
        active = any(s.required_distribution_heat_kwh > 0 for s in self.services.values())
        if not math.isclose(total, 1. if active else 0., abs_tol=1e-12, rel_tol=0.):
            raise ValueError('Podíly režimů musí rozdělit právě jednu fyzickou soustavu; neaktivní měsíc má nulové podíly.')
        if 'heating' in self.services and not math.isclose(self.services['heating'].required_distribution_heat_kwh,
                self.heating_distribution_heat_kwh, rel_tol=1e-12, abs_tol=1e-10):
            raise ValueError('Vstup H nesouhlasí s potřebou distribuce v témže měsíci.')
        if len(self.services) == 2 and active:
            for use, service in self.services.items():
                if service.allocation_fraction is not None and not math.isclose(
                        service.allocation_fraction, expected[use], abs_tol=1e-12):
                    raise ValueError('Kombinovaný systém vyžaduje rozdělení podle potřeb H/TV v rovnicích15/22.')
        return self


class HeatingReturnTemperature(Model):
    source_basis: Basis
    temperature_c: Temperature

    def solar_reference_c(self):
        return .75*self.temperature_c+55  # Eq. 27


class Request(Model):
    method: Literal['CSN-EN15316-4-3:2019-method2-prepared-monthly-services-v1']
    source_basis: Basis
    climate_basis: Basis
    prepared_service_inputs_basis: Basis
    heating_return_temperature: HeatingReturnTemperature | None = Field(
        default=None, exclude_if=lambda value: value is None)
    system: System
    months: list[Month] = Field(min_length=12, max_length=12)

    @model_validator(mode='after')
    def calendar(self):
        if [m.month for m in self.months] != list(range(1,13)):
            raise ValueError('Solární metoda2 vyžaduje12 úplných měsíců běžného365denního roku.')
        if not any(m.mean_plane_irradiance_w_m2 for m in self.months) and self.system.annual_pump_hours:
            raise ValueError('Nulové roční ozáření nedovoluje rozdělit kladný provoz čerpadla podle rovnice45.')
        automatic_allocation = any(service.allocation_fraction is None
                                   for month in self.months for service in month.services.values())
        if automatic_allocation and any(month.services.keys() != self.months[0].services.keys()
                                        for month in self.months):
            raise ValueError('Odvozené podíly vyžadují stejný rozsah podporovaných služeb ve všech měsících.')
        storage = self.system.storage_ambient
        heating = self.heating_return_temperature
        if heating is not None and not any('heating' in month.services for month in self.months):
            raise ValueError('Teplota vratky patří pouze k režimu vytápění.')
        for month in self.months:
            declared = month.store_ambient_temperature_c
            if storage is None and declared is None:
                raise ValueError(f'Měsíc {month.month} vyžaduje teplotu okolí zásobníku nebo doložené umístění.')
            if storage is not None and declared is not None and not math.isclose(
                    declared, storage.temperature(month.outdoor_temperature_c), rel_tol=0., abs_tol=1e-9):
                raise ValueError(f'Teplota okolí zásobníku v měsíci {month.month} neodpovídá doloženému umístění.')
            for use, service in month.services.items():
                prepared = service.reference_temperature_c
                if use == 'heating' and heating is not None:
                    if prepared is not None and not math.isclose(
                            prepared, heating.solar_reference_c(), rel_tol=0., abs_tol=1e-9):
                        raise ValueError(f'Referenční teplota vytápění v měsíci {month.month} neodpovídá rovnici 27.')
                elif prepared is None:
                    raise ValueError(f'Měsíc {month.month} vyžaduje doloženou referenční teplotu služby {use}.')
        return self


def calculate(request: Request | dict):
    r = Request.model_validate(request)
    s = r.system
    heating_reference = (r.heating_return_temperature.solar_reference_c()
                         if r.heating_return_temperature is not None else None)
    annual_mean_sum = math.fsum(m.mean_plane_irradiance_w_m2 for m in r.months)
    months = []
    for month, hours in zip(r.months, HOURS):
        storage = s.storage_ambient
        ambient = (storage.temperature(month.outdoor_temperature_c)
                   if storage is not None else month.store_ambient_temperature_c)
        pump_hours = (month.mean_plane_irradiance_w_m2/annual_mean_sum*s.annual_pump_hours
                      if annual_mean_sum else 0.)
        if pump_hours > hours+1e-9:
            raise ValueError('Rozdělená doba provozu čerpadla podle rovnice45 přesahuje délku měsíce.')
        modes = {}
        expected = month.expected_allocations()
        for name, p in month.services.items():
            if not p.required_distribution_heat_kwh:
                modes[name] = dict(solar_output_kwh=0., backup_output_kwh=0., solar_auxiliary_kwh=0.,
                    recoverable_heat_kwh=0., backup_auxiliary_kwh=0., backup_losses_kwh=0.,
                    solar_store_loss_kwh=0., backup_store_loss_kwh=0., backup_pipe_loss_kwh=0.,
                    fraction=0., inactive=True)
                continue
            f = expected[name] if p.allocation_fraction is None else p.allocation_fraction
            area = f*s.collector_area_m2
            volume = f*s.tank_volume_l
            solar_volume = volume if s.layout=='SER' else volume*(1-s.backup_control_factor*s.backup_volume_l/s.tank_volume_l)
            hstore = f*s.tank_loss_w_k
            fstore = (75*area/solar_volume)**.25  #29–31
            backup_store_loss = (0. if s.backup_losses_included_in_generator_efficiency else
                hstore*(volume-solar_volume)/volume*(p.backup_setpoint_c-ambient)*hours/1000)
            demand_with_backup_store = p.required_distribution_heat_kwh+backup_store_loss  #32/32a
            if demand_with_backup_store <= 0:
                raise ValueError('Součet potřeby a znaménkové ztráty záložního zásobníku musí být kladný.')
            # Eq. 34 uses the whole loop coefficient with the service's
            # allocated area. It is an input to X, not a separate heat debit.
            hloop = s.collector_linear_loss_w_m2k+40*s.collector_quadratic_loss_w_m2k2+s.pipe_loss_w_k/area
            reference = heating_reference if name == 'heating' and heating_reference is not None else p.reference_temperature_c
            x = min(18., max(0., area*hloop*s.loop_efficiency*(reference-month.outdoor_temperature_c)*fstore*hours/(1000*demand_with_backup_store)))
            y = max(0., area*s.incidence_modifier*s.collector_peak_efficiency*s.loop_efficiency*month.mean_plane_irradiance_w_m2*hours/(1000*demand_with_backup_store))
            if not all(math.isfinite(v) for v in [hloop,fstore,x,y,demand_with_backup_store]):
                raise ArithmeticError('Nekonečný mezivýsledek solární termiky nelze přijmout.')
            a,b,c,d,e,g = s.correlation.coefficients
            preliminary = max(0., s.correlation.application_factor*(a*y+b*x+c*y*y+d*x*x+e*y**3+g*x**3)*demand_with_backup_store)
            preliminary_fraction = min(1., preliminary/demand_with_backup_store)
            solar_store_loss = (hstore*solar_volume/volume*(p.low_temperature_c+
                (p.high_temperature_c-p.low_temperature_c)*preliminary_fraction-ambient)*preliminary_fraction*hours/1000)
            solar = min(demand_with_backup_store, max(0., preliminary-solar_store_loss))
            backup = demand_with_backup_store-solar
            backup_pipe_loss = s.backup_pipe_loss_factor*backup
            recovery = (s.recoverable_loss_fraction*(solar_store_loss+backup_store_loss+backup_pipe_loss)
                        if month.heating_distribution_heat_kwh else 0.)
            fraction = solar/demand_with_backup_store
            modes[name] = dict(allocated_collector_area_m2=area,allocated_tank_volume_l=volume,
                solar_tank_volume_l=solar_volume, storage_correction=fstore,loop_loss_w_m2k=hloop,
                X=x,Y=y, preliminary_solar_kwh=preliminary,preliminary_fraction=preliminary_fraction,
                demand_including_backup_store_kwh=demand_with_backup_store,solar_output_kwh=solar,
                backup_output_kwh=backup,solar_auxiliary_kwh=f*s.pump_input_w*pump_hours/1000,
                recoverable_heat_kwh=recovery,backup_auxiliary_kwh=p.nominal_backup_auxiliary_kwh*(1-fraction),
                backup_losses_kwh=p.nominal_backup_losses_kwh*(1-fraction) if fraction>=.8 else p.nominal_backup_losses_kwh,
                solar_store_loss_kwh=solar_store_loss,backup_store_loss_kwh=backup_store_loss,
                backup_pipe_loss_kwh=backup_pipe_loss,fraction=fraction,
                heat_balance_error_kwh=math.fsum([solar,backup,-demand_with_backup_store]),inactive=False)
            if name == 'heating' and heating_reference is not None:
                modes[name]['reference_temperature_c'] = reference
                modes[name]['reference_temperature_basis'] = '6.1.2.5.3 Eq27'
            if not all(math.isfinite(v) for v in modes[name].values() if isinstance(v,(int,float))):
                raise ArithmeticError('Nekonečný výstup solární termiky nelze přijmout.')
        months.append(dict(month=month.month,hours=hours,pump_hours=pump_hours,services=modes,
            store_ambient_temperature_c=ambient,
            store_ambient_temperature_basis='6.1.2.5.1' if storage is not None else 'prepared_service_inputs',
            allocation_fractions={use: expected[use] if p.allocation_fraction is None else p.allocation_fraction
                                  for use, p in month.services.items()}))
    keys=['solar_output_kwh','backup_output_kwh','solar_auxiliary_kwh','recoverable_heat_kwh',
          'backup_auxiliary_kwh','backup_losses_kwh','solar_store_loss_kwh','backup_store_loss_kwh','backup_pipe_loss_kwh']
    totals={name:{k:math.fsum(m['services'].get(name,{}).get(k,0.) for m in months) for k in keys}
            for name in ['heating','dhw']}
    return dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(r.model_dump_json().encode()).hexdigest(),input=r.model_dump(mode='json'),
        monthly=months,annual_by_service=totals,
        source_clauses=(['6.1.2.5.1 storage ambient'] if s.storage_ambient is not None else [])
            + (['6.1.2.5.3 Eq27 heating reference temperature'] if heating_reference is not None else [])
            + ['6.1.2.5.2–3 prepared service allocations','6.1.2.5.4 Eq29–48'],
        monthly_method=True,hourly_series_invented=False,main_assessment_integration=False,
        missing_reference_temperature_formula_inferred=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request_schema=Request.model_json_schema(),
        endpoint='/api/penb/solar-thermal/monthly',component_implemented=True,
        source_scope='prepared service inputs; optional storage ambient and Eq27; monthly Eq29–48',
        main_assessment_integration=False,
        hourly_method=False,whole_PENB_accepted=False,can_issue=False)
