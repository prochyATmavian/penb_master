"""Explicit ENEX reporting facts; never substitutes for energy calculations.

Names/types follow the locally retained native Energie2026/DEKSOFT8.1.4 XML
examples. These are an observed-format adapter, not an official XSD/codebook.
TV nameplate INPUT and heating useful OUTPUT have distinct field meanings.
"""
from typing import Annotated, Literal
from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

Nonnegative = Annotated[Number, Field(ge=0,le=1e9)]
Percent = Annotated[Number, Field(ge=0,le=100)]


class GeneratorDescription(Model):
    source_basis: Basis
    id: str = Field(min_length=1,max_length=200)
    type_code: str = Field(min_length=1,max_length=300)
    carrier_code: str = Field(min_length=1,max_length=300)
    nominal_power_kw: Annotated[Number,Field(gt=0,le=1e6)]
    nominal_quantity: Literal['useful_thermal_output','energy_input']


class Generator(GeneratorDescription):
    efficiency_percent: Annotated[Number,Field(gt=0,le=100)]
    coverage_percent: Percent


class SeasonalHeatPumpGenerator(GeneratorDescription):
    seasonal_heat_pump_factor: Annotated[Number,Field(ge=1)]
    calculation_binding_id: str = Field(min_length=1,max_length=200,
        description='ID téže aktivní výpočtové větve zdroje jako v části G, např. heating nebo shared_heating_dhw_supply:tc.')
    coverage_percent: Percent


class Zone(Model):
    source_basis: Basis
    heating_sources: list[Generator | SeasonalHeatPumpGenerator] | None = Field(default=None,max_length=60)
    dhw_sources: list[Generator | SeasonalHeatPumpGenerator] | None = Field(default=None,max_length=60)
    heating_absence_basis: Basis | None = None
    dhw_absence_basis: Basis | None = None
    humidity_control_present: bool | None = None
    installed_lighting_input_kw: Nonnegative | None = None
    ventilation_type_code: str | None = Field(default=None,min_length=1,max_length=300)
    envelope_n50_h_1: Annotated[Number,Field(ge=0,le=100)] | None = None

    @model_validator(mode='after')
    def owners(self):
        for name, quantity in [('heating','useful_thermal_output'),('dhw','energy_input')]:
            records=getattr(self,name+'_sources')
            absence=getattr(self,name+'_absence_basis')
            if records is None:
                if absence is not None:raise ValueError('Doklad nepřítomnosti zdroje vyžaduje výslovný prázdný seznam.')
                continue
            if bool(records) == (absence is not None):
                raise ValueError('Přítomné zdroje a jejich doložená nepřítomnost se vylučují.')
            if len({r.id for r in records})!=len(records):
                raise ValueError('Zdroje jednoho účelu musí mít jedinečná ID.')
            seasonal_ids = [r.calculation_binding_id for r in records if isinstance(r, SeasonalHeatPumpGenerator)]
            if len(set(seasonal_ids))!=len(seasonal_ids):
                raise ValueError('Jedna výpočtová větev TČ se pro tutéž službu vykazuje právě jednou.')
            if records and abs(sum(r.coverage_percent for r in records)-100)>1e-8:
                raise ValueError('Pokrytí potřeby jednoho účelu musí být100%; přenormalizování se neprovádí.')
            if any(r.nominal_quantity!=quantity for r in records):
                raise ValueError('ENEX rozlišuje jmenovitý tepelný výkon H a jmenovitý příkon TV; veličiny nejsou zaměnitelné.')
        return self
