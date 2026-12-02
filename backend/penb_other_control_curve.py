"""Owned OTHER45b velocity/actual-air-path product grid; no bypass guess.

The source supplies the whole moisture function on its declared state domain.
The selected sensible39 branch supplies the actual air-path operand. This
helper does not infer a moisture coefficient from a thermal effectiveness.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

Fraction=Annotated[Number,Field(ge=0,le=1)]
Temperature=Annotated[Number,Field(ge=-80,le=80)]
Water=Annotated[Number,Field(ge=0,le=.5)]


class Point(Model):
    velocity43_m_s:Annotated[Number,Field(ge=0,le=100)]
    moisture_factor45b:Annotated[Number,Field(ge=0,le=10)]


class Slice(Model):
    recovery_air_path_fraction:Fraction
    points:list[Point]=Field(min_length=2,max_length=100)


class Domain(Model):
    minimum_before_supply_temperature_c:Temperature
    maximum_before_supply_temperature_c:Temperature
    minimum_actual_extract_inlet_temperature_c:Temperature
    maximum_actual_extract_inlet_temperature_c:Temperature
    minimum_before_supply_humidity_ratio_kg_kg:Water
    maximum_before_supply_humidity_ratio_kg_kg:Water
    minimum_actual_extract_inlet_humidity_ratio_kg_kg:Water
    maximum_actual_extract_inlet_humidity_ratio_kg_kg:Water
    source_basis:Basis

    @model_validator(mode='after')
    def bounds(self):
        for stem in ('before_supply_temperature_c','actual_extract_inlet_temperature_c','before_supply_humidity_ratio_kg_kg','actual_extract_inlet_humidity_ratio_kg_kg'):
            if getattr(self,'minimum_'+stem)>getattr(self,'maximum_'+stem):raise ValueError('Vlastní oblast výrobku45b má obrácené meze.')
        return self


class Source(Model):
    method:Literal['manufacturer_bilinear_OTHER45b_velocity_and_actual_recovery_air_path']
    source_basis:Basis
    argument_boundary:Literal['same_actual39_selected_air_path_and_velocity43_no_thermal_to_moisture_efficiency_guess']
    applicability:Literal['documented_nonrotating_bypass_product_on_declared_state_domain_no_frost',
        'documented_nonrotating_product_on_attained_inlet_domain_including_selected_frost_control']
    state_domain:Domain
    slices:list[Slice]=Field(min_length=2,max_length=100)

    @model_validator(mode='after')
    def source_grid(self):
        if self.slices[0].recovery_air_path_fraction!=0. or self.slices[-1].recovery_air_path_fraction!=1. or any(a.recovery_air_path_fraction>=b.recovery_air_path_fraction for a,b in zip(self.slices,self.slices[1:])):
            raise ValueError('Výrobková45b potřebuje ostře rostoucí úplný obor skutečného obtoku0–1.')
        axes=[p.velocity43_m_s for p in self.slices[0].points]
        if any(a>=b for a,b in zip(axes,axes[1:]))or any([p.velocity43_m_s for p in row.points]!=axes for row in self.slices[1:]):
            raise ValueError('Vlastní45b potřebuje společnou rostoucí rychlostní osu bez skrytého řazení nebo extrapolace.')
        if any(p.moisture_factor45b!=0. for p in self.slices[0].points):
            raise ValueError('Úplný skutečný obtok nemůže přenášet vodu přes odpojené jádro.')
        return self


def factor(source,*,velocity,air_path,before_supply_temperature_c,actual_extract_inlet_temperature_c,before_supply_humidity_ratio_kg_kg,actual_extract_inlet_humidity_ratio_kg_kg):
    values=locals().copy();values.pop('source')
    if not all(type(v)in(int,float)and math.isfinite(v)for v in values.values()):raise ValueError('Vlastní45b potřebuje konečné skutečné operandy.')
    for name in ('before_supply_temperature_c','actual_extract_inlet_temperature_c','before_supply_humidity_ratio_kg_kg','actual_extract_inlet_humidity_ratio_kg_kg'):
        if not getattr(source.state_domain,'minimum_'+name)<=values[name]<=getattr(source.state_domain,'maximum_'+name):
            raise ValueError('Skutečný stav je mimo doloženou společnou výrobkovou oblast45b; bez extrapolace.')
    rows=source.slices;axis=rows[0].points
    if not axis[0].velocity43_m_s<=velocity<=axis[-1].velocity43_m_s or not 0<=air_path<=1:
        raise ValueError('Skutečný obtok/rychlost je mimo doloženou společnou výrobkovou oblast45b; bez extrapolace.')
    def velocity_value(row):
        for a,b in zip(row.points,row.points[1:]):
            if velocity<=b.velocity43_m_s:
                f=(velocity-a.velocity43_m_s)/(b.velocity43_m_s-a.velocity43_m_s)
                return (1.-f)*a.moisture_factor45b+f*b.moisture_factor45b
        raise AssertionError('Validated source grid contains velocity.')
    for a,b in zip(rows,rows[1:]):
        if air_path<=b.recovery_air_path_fraction:
            f=(air_path-a.recovery_air_path_fraction)/(b.recovery_air_path_fraction-a.recovery_air_path_fraction)
            result=(1.-f)*velocity_value(a)+f*velocity_value(b)
            if not math.isfinite(result):raise ValueError('Výrobková45b překročila konečný číselný rozsah.')
            return result
    raise AssertionError('Validated source grid contains air path.')
