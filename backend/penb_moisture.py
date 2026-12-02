"""ISO52016-1:2017 §6.5.14, bounded one-zone hourly moisture balance.

Reviewed in current ČSN508210 pp56,90–92 on2026-10-21. Incoming dry-air
mass and moisture content are explicit boundary inputs. This component does
not determine central AHU treatment, condensation on surfaces, equipment
electricity, cooling-coil sensible effects or multi-zone moisture coupling.
Latent NEED is never labelled delivered system energy.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def saturation_pressure_pa(temperature_c):
    """The water-vapour expression prescribed by equation77."""
    return 611.2*math.exp(17.62*temperature_c/(243.12+temperature_c))


def humidity_ratio(temperature_c,relative_humidity_percent,pressure_pa):
    partial=saturation_pressure_pa(temperature_c)*relative_humidity_percent/100
    if partial<0 or partial>=pressure_pa:raise ValueError('Parciální tlak vody musí být nižší než celkový tlak.')
    return .622*partial/(pressure_pa-partial)


def relative_humidity(temperature_c,humidity_ratio_kg_kg,pressure_pa):
    partial=pressure_pa*humidity_ratio_kg_kg/(.622+humidity_ratio_kg_kg)
    return 100*partial/saturation_pressure_pa(temperature_c)


class Supply(Model):
    id: str = Field(min_length=1,max_length=100)
    # These are kg of dry air per hour, not actual or reference m³/h.
    dry_air_mass_flow_kg_h: float = Field(ge=0,le=1e8)
    humidity_ratio_kg_kg: float = Field(ge=0,le=.5)


class Hour(Model):
    air_temperature_c: float = Field(ge=-80,le=80)
    minimum_relative_humidity_percent: float | None = Field(ge=0,le=100)
    maximum_relative_humidity_percent: float | None = Field(ge=0,le=100)
    internal_moisture_kg_h: float = Field(ge=0,le=1e6)
    # Positive is adsorption, negative is desorption, supplied explicitly.
    material_absorption_kg_h: float = Field(ge=-1e6,le=1e6)
    supplies: list[Supply] = Field(max_length=100)

    @model_validator(mode='after')
    def physical(self):
        if (self.minimum_relative_humidity_percent is not None and self.maximum_relative_humidity_percent is not None
                and self.minimum_relative_humidity_percent>self.maximum_relative_humidity_percent):
            raise ValueError('Dolní mez vlhkosti nesmí převyšovat horní mez.')
        if len({r.id for r in self.supplies})!=len(self.supplies):raise ValueError('Přívod se nesmí započítat dvakrát.')
        return self


class Request(Model):
    method: Literal['ISO52016-1:2017-6.5.14-one-zone-moisture']
    scope: Literal['untreated_air_balanced_dry_mass_no_surface_condensation']
    source_basis: Basis
    air_volume_m3: float = Field(gt=0,le=1e7)
    reference_dry_air_density_kg_m3: float = Field(default=1.204,gt=0,le=2)
    atmospheric_pressure_pa: float = Field(default=101325,ge=40000,le=120000)
    evaporation_heat_j_kg: float = Field(default=2466000,gt=0,le=4e6)
    physical_constants_basis: Basis | None = None
    initial_humidity_ratio_kg_kg: float = Field(ge=0,le=.5)
    control: Literal['free_floating','ideal_room_humidity']
    warmup_hours: Literal[0,744] = 0
    hours: list[Hour] = Field(min_length=1,max_length=9504)

    @model_validator(mode='after')
    def declared(self):
        if self.warmup_hours==744 and len(self.hours)!=9504:
            raise ValueError('Roční vlhkostní výpočet vyžaduje744inicializačních a8760hodnocených hodin.')
        if self.warmup_hours==0 and len(self.hours)>8760:raise ValueError('Nadměrný počet hodin bez inicializace.')
        if self.physical_constants_basis is None and (self.reference_dry_air_density_kg_m3!=1.204 or self.atmospheric_pressure_pa!=101325 or self.evaporation_heat_j_kg!=2466000):
            raise ValueError('Odlišné fyzikální konstanty vyžadují doložený podklad; výchozí jsou z tabulky20.')
        return self


def water_totals():
    return dict.fromkeys(['humidification_need_kwh','dehumidification_need_kwh',
        'ideal_humidification_kwh','ideal_dehumidification_kwh','storage_change_kg','net_supply_moisture_kg',
        'internal_moisture_kg','material_absorption_kg','ideal_added_moisture_kg','ideal_removed_moisture_kg'],0.)


def advance(hour,previous,mass,pressure,evaporation_heat,*,controlled,adjacent_mass=0.,adjacent_water=0.):
    incoming_mass=math.fsum(s.dry_air_mass_flow_kg_h for s in hour.supplies)+adjacent_mass
    incoming_vapour=math.fsum(s.dry_air_mass_flow_kg_h*s.humidity_ratio_kg_kg for s in hour.supplies)+adjacent_water
    denominator=mass+incoming_mass
    rhs=mass*previous+incoming_vapour+hour.internal_moisture_kg_h-hour.material_absorption_kg_h
    free=rhs/denominator
    if free<0:
        raise ValueError('Předepsaná absorpce by vedla k zápornému obsahu vody; žádné automatické ořezání se neprovádí.')
    need_add=need_remove=0.
    if hour.minimum_relative_humidity_percent is not None:
        low=humidity_ratio(hour.air_temperature_c,hour.minimum_relative_humidity_percent,pressure)
        need_add=max(0.,denominator*low-rhs)
    if hour.maximum_relative_humidity_percent is not None:
        high=humidity_ratio(hour.air_temperature_c,hour.maximum_relative_humidity_percent,pressure)
        need_remove=max(0.,rhs-denominator*high)
    add=need_add if controlled else 0.
    remove=need_remove if controlled else 0.
    actual=(rhs+add-remove)/denominator
    storage=mass*(actual-previous);net_supply=incoming_vapour-incoming_mass*actual
    error=abs(storage-net_supply-hour.internal_moisture_kg_h+hour.material_absorption_kg_h-add+remove)
    if not math.isfinite(actual) or error>1e-8:
        raise ArithmeticError('Hodinová vlhkostní bilance není uzavřená.')
    rh=relative_humidity(hour.air_temperature_c,actual,pressure)
    scale=evaporation_heat/3.6e6
    values=dict(humidification_need_kwh=need_add*scale,dehumidification_need_kwh=need_remove*scale,
        ideal_humidification_kwh=add*scale,ideal_dehumidification_kwh=remove*scale,
        storage_change_kg=storage,net_supply_moisture_kg=net_supply,
        internal_moisture_kg=hour.internal_moisture_kg_h,material_absorption_kg=hour.material_absorption_kg_h,
        ideal_added_moisture_kg=add,ideal_removed_moisture_kg=remove)
    return dict(humidity_ratio_kg_kg=actual,relative_humidity_percent=rh,free_floating_humidity_ratio_kg_kg=free,
        moisture_balance_error_kg=error,**values)


def calculate(case:Request,*,include_hourly=True):
    mass=case.air_volume_m3*case.reference_dry_air_density_kg_m3
    previous=case.initial_humidity_ratio_kg_kg
    rows=[];maximum_error=0.;totals=water_totals()
    supersaturated=0
    for i,hour in enumerate(case.hours):
        row=advance(hour,previous,mass,case.atmospheric_pressure_pa,case.evaporation_heat_j_kg,
                    controlled=case.control=='ideal_room_humidity')
        maximum_error=max(maximum_error,row['moisture_balance_error_kg'])
        if i>=case.warmup_hours:
            for key in totals:totals[key]+=row[key]
            supersaturated+=int(row['relative_humidity_percent']>100+1e-9)
            if include_hourly:rows.append(dict(hour=i-case.warmup_hours+1,**row))
        previous=row['humidity_ratio_kg_kg']
    return dict(method=case.method,scope=case.scope,implementation_sha256=IMPLEMENTATION_SHA256,
        source_basis=case.source_basis.model_dump(mode='json'),physical_constants_source='ISO52016-1:2017-table20' if case.physical_constants_basis is None else case.physical_constants_basis.model_dump(mode='json'),
        air_dry_mass_kg=mass,hours_calculated=len(case.hours)-case.warmup_hours,warmup_hours=case.warmup_hours,
        final_humidity_ratio_kg_kg=previous,maximum_moisture_balance_error_kg=maximum_error,
        supersaturated_hours_without_condensation_model=supersaturated,annual_or_period_totals=totals,
        hourly=rows if include_hourly else None,delivered_system_energy_calculated=False,
        central_air_treatment_calculated=False,full_czech_penb_validated=False,can_issue=False)
