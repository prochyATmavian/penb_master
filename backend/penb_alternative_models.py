"""Source-owned designs for H alternatives, never supplied annual results.

These types describe documentary proposals only. A valid model neither
accepts the proposed technical finding nor grants a provider, physical
method, annual result or complete-PENB approval. Draft studies may omit
families; the current legal/source preview decides what is still required.
"""
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis


Family = Literal['renewables', 'cogeneration', 'district_heat', 'heat_pump']
Provider = Literal['renewables_pv_v1', 'renewables_solar_thermal_v1', 'heat_pump_seasonal_v1',
    'district_heat_v1', 'chp_upgrade_v1', 'chp_installation_v1']

FAMILIES = {'renewables', 'cogeneration', 'district_heat', 'heat_pump'}
PROVIDER_FAMILIES = {
    'renewables_pv_v1': 'renewables',
    'renewables_solar_thermal_v1': 'renewables',
    'heat_pump_seasonal_v1': 'heat_pump',
    'district_heat_v1': 'district_heat',
    'chp_upgrade_v1': 'cogeneration',
    'chp_installation_v1': 'cogeneration',
}

_FINITE = dict(strict=True, allow_inf_nan=False)
_ID = dict(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')


class SourceRef(Model):
    fact_id: str = Field(**_ID)
    target_path: str = Field(min_length=1, max_length=2000, pattern=r'^/')
    asset_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    locator: str = Field(min_length=3, max_length=2000)


class Technical(Model):
    declaration: Literal['proposed_feasible', 'source_excluded', 'undetermined']
    finding: str = Field(min_length=10, max_length=3000)
    source_refs: list[SourceRef] = Field(min_length=1, max_length=30)


class DesignRef(Model):
    provider_id: Provider
    source_ref: SourceRef


class FixedSupplyCharges(Model):
    source_basis: Basis
    before_czk_per_year: float = Field(ge=0,le=1e14,**_FINITE)
    after_czk_per_year: float = Field(ge=0,le=1e14,**_FINITE)


class TariffBlock(Model):
    end_hour: int = Field(strict=True,ge=1,le=8760)
    czk_per_kwh: float = Field(ge=0,le=1e6,**_FINITE)


class HourlyTariff(Model):
    source_basis: Basis
    calendar: Literal['nonleap_hour_ending_1_to_8760']
    before: list[TariffBlock] = Field(min_length=1,max_length=8760)
    after: list[TariffBlock] = Field(min_length=1,max_length=8760)

    @model_validator(mode='after')
    def complete_calendar(self):
        for blocks in (self.before,self.after):
            boundaries=[row.end_hour for row in blocks]
            if boundaries[-1]!=8760 or any(b<=a for a,b in zip(boundaries,boundaries[1:])):
                raise ValueError('Časový tarif musí bez překryvu pokrývat všech 8 760 hodin.')
        return self


class Tariff(Model):
    direction: Literal['import', 'actual_export']
    port_id: str = Field(min_length=1, max_length=200)
    energy_basis: Literal['electricity_AC', 'fuel_LHV', 'fuel_HHV', 'delivered_heat']
    czk_per_kwh: float | None = Field(default=None,ge=0,le=1e6,exclude_if=lambda v:v is None,**_FINITE)
    hourly_tariff: HourlyTariff | None = Field(default=None,exclude_if=lambda v:v is None)
    source_basis: Basis

    fixed_supply_charges: FixedSupplyCharges | None = Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def tariff_boundaries(self):
        if (self.czk_per_kwh is None)==(self.hourly_tariff is None):
            raise ValueError('Tarif vyžaduje právě jednu pevnou cenu nebo úplný hodinový ceník.')
        if self.direction!='import' and self.fixed_supply_charges is not None:
            raise ValueError('Stálé platby za dodávku patří pouze k odběrnému místu.')
        return self


class Economics(Model):
    investment_czk: float = Field(ge=0, le=1e14, **_FINITE)
    lifetime_years: float = Field(gt=0, le=500, **_FINITE)
    annual_fixed_om_delta_czk: float = Field(ge=-1e14, le=1e14, **_FINITE)
    tariffs: list[Tariff] = Field(min_length=1, max_length=100,
        description='U SZTE patří sazby a stálé platby before náhradnímu zdroji, after variantě se SZTE.')
    source_basis: Basis
    district_comparison_design_ref: SourceRef | None = Field(default=None,
        exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def unique_ports(self):
        ports = [(row.direction, row.port_id) for row in self.tariffs]
        if len(ports) != len(set(ports)):
            raise ValueError('Each physical import/export tariff port needs one unambiguous price.')
        return self


class Candidate(Model):
    id: str = Field(**_ID)
    family: Family
    source_basis: Basis
    technical: Technical
    design: DesignRef | None = Field(default=None,
        exclude_if=lambda value: value is None)
    economics: Economics | None = Field(default=None,
        exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def coherent_design(self):
        if self.technical.declaration == 'proposed_feasible':
            if self.design is None or self.economics is None:
                raise ValueError('A proposed feasible candidate requires its design and sourced economic inputs.')
            if PROVIDER_FAMILIES[self.design.provider_id] != self.family:
                raise ValueError('The selected provider does not belong to this alternative family.')
        elif self.design is not None or self.economics is not None or (
                {'design', 'economics'} & self.model_fields_set):
            raise ValueError('Excluded or undetermined declarations must not carry a design or economics.')
        return self


class Study(Model):
    id: str = Field(**_ID)
    source_basis: Basis
    post_steps_1_3_package_id: str = Field(min_length=1, max_length=100)
    candidates: list[Candidate] = Field(min_length=1, max_length=32)

    @model_validator(mode='after')
    def unique_candidates(self):
        ids = [row.id for row in self.candidates]
        if len(ids) != len(set(ids)):
            raise ValueError('Alternative candidates need unique IDs within the complete study.')
        return self


class Request(Model):
    revision: int = Field(strict=True, ge=0)
    study: Study


class PreviewRequest(Model):
    revision: int = Field(strict=True, ge=0)
    study_id: str = Field(**_ID)
