"""Own product functions and printed EN16798-5-1 Eq11,72–75.

The actual hour-mean unit volume is already time-weighted by Eq23/24.
Do not invent national default fan curves or multiply f_op again. Product
curves are actual-source data, distinct from prescribed Czech references.
"""
import math
from bisect import bisect_right
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='EN16798-5-1-source-owned-fan-product-Eq72-75-v1'
Positive=Annotated[Number,Field(gt=0,le=1e9)]
Nonnegative=Annotated[Number,Field(ge=0,le=1e9)]


class Point(Model):
    relative_flow:Annotated[Number,Field(ge=0,le=1000)]
    relative_factor:Annotated[Number,Field(ge=0,le=1000)]


class Curve(Model):
    source_basis:Basis
    function:Literal['source_declared_piecewise_linear','source_declared_polynomial_ascending_powers']
    minimum_relative_flow:Annotated[Number,Field(ge=0,le=1000)]
    maximum_relative_flow:Annotated[Number,Field(gt=0,le=1000)]
    points:list[Point] | None=Field(default=None,min_length=2,max_length=10000,exclude_if=lambda v:v is None)
    coefficients:list[Number] | None=Field(default=None,min_length=1,max_length=10,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def own_domain(self):
        if not self.minimum_relative_flow<=1.<=self.maximum_relative_flow:raise ValueError('Vlastní výrobková funkce musí pokrývat svůj jmenovitý bod.')
        if self.function=='source_declared_piecewise_linear':
            if self.points is None or self.coefficients is not None:raise ValueError('Kusově lineární funkce potřebuje vlastní body bez domyšleného polynomu.')
            if any(a.relative_flow>=b.relative_flow for a,b in zip(self.points,self.points[1:])):raise ValueError('Výrobkové body musí mít přísně rostoucí průtok.')
            if self.points[0].relative_flow!=self.minimum_relative_flow or self.points[-1].relative_flow!=self.maximum_relative_flow:raise ValueError('Výrobkové body musí přesně vymezit vlastní platnou oblast.')
        elif self.coefficients is None or self.points is not None:raise ValueError('Polynom potřebuje vlastní koeficienty bez nepoužitých bodů.')
        if not math.isclose(value(self,1.),1.,rel_tol=1e-12,abs_tol=1e-12):raise ValueError('Relativní výrobková funkce musí reprodukovat vlastní jmenovitý bod1.')
        return self


def value(curve,x):
    if not curve.minimum_relative_flow<=x<=curve.maximum_relative_flow:raise ValueError('Pracovní bod je mimo doloženou oblast výrobkové funkce; extrapolace není přípustná.')
    if curve.function=='source_declared_polynomial_ascending_powers':
        y=0.
        for c in reversed(curve.coefficients):y=y*x+c
    else:
        i=min(max(bisect_right([p.relative_flow for p in curve.points],x)-1,0),len(curve.points)-2)
        a,b=curve.points[i:i+2];y=a.relative_factor+(b.relative_factor-a.relative_factor)*(x-a.relative_flow)/(b.relative_flow-a.relative_flow)
    if not math.isfinite(y)or y<0:raise ValueError('Výrobková funkce v tomto pracovním bodě není konečná nezáporná veličina.')
    return y


class Product(Model):
    method:Literal['EN16798-5-1-source-owned-fan-product-Eq72-75-v1']
    source_basis:Basis
    nominal_AHU_flow_m3_h:Positive
    nominal_efficiency:Annotated[Number,Field(gt=0,le=1)]
    efficiency_relative_function:Curve
    nominal_pressure_pa:Nonnegative | None=Field(default=None,exclude_if=lambda v:v is None)
    pressure_relative_function:Curve | None=Field(default=None,exclude_if=lambda v:v is None)
    design_pressure_pa:Nonnegative | None=Field(default=None,exclude_if=lambda v:v is None)
    controlled_pressure_fraction:Annotated[Number,Field(ge=0,le=1)] | None=Field(default=None,exclude_if=lambda v:v is None)
    pressure_and_control_basis:Basis


class Control(Model):
    source_basis:Basis
    system_type:Literal['SINGLE_ZONE','MULTI_ZONE']
    fan_control:Literal['NO_CTRL','DIRECT','CONST_PRES','MIN_PRES']
    operating_point:Literal['printed_hour_mean_actual_unit_volume_already_time_weighted_by_Eq23_24']
    zero_flow_boundary:Literal['source_documented_fan_off_standby_in_separate_auxiliary_book']
    zero_flow_basis:Basis
    terminal_design_maximum_supply_by_ventilation_zone_m3_h:dict[str,Positive] | None=Field(default=None,min_length=1,max_length=100,exclude_if=lambda v:v is None)
    terminal_design_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def real_system(self):
        if (self.system_type=='SINGLE_ZONE'and self.fan_control not in {'NO_CTRL','DIRECT'}or
                self.system_type=='MULTI_ZONE'and self.fan_control=='DIRECT'):raise ValueError('Zvolená regulace ventilátoru nepatří danému SYS_TYPE podle74/75.')
        design=self.terminal_design_maximum_supply_by_ventilation_zone_m3_h
        if (self.fan_control=='MIN_PRES')!=(design is not None)or(design is not None)!=(self.terminal_design_basis is not None):
            raise ValueError('MIN_PRES potřebuje vlastní návrhová maxima skutečných větracích zón podle11a; nejde o maxima pozorované řady.')
        return self


def validate_product(product,control):
    if control.fan_control=='NO_CTRL':
        if product.nominal_pressure_pa is None or product.pressure_relative_function is None or product.design_pressure_pa is not None or product.controlled_pressure_fraction is not None:
            raise ValueError('NO_CTRL potřebuje vlastní jmenovitý tlak/funkci bez jiných neaktivních regulačních vstupů.')
    else:
        if product.design_pressure_pa is None or product.nominal_pressure_pa is not None or product.pressure_relative_function is not None:
            raise ValueError('Řízený ventilátor potřebuje vlastní návrhový tlak; jmenovitá křivka NO_CTRL jej nenahrazuje.')
        if (control.fan_control in {'CONST_PRES','MIN_PRES'})!=(product.controlled_pressure_fraction is not None):
            raise ValueError('Regulovaný podíl tlaku musí patřit právě CONST_PRES/MIN_PRES.')


def maximum_terminal_part_load(network,k,design):
    """Actual Eq6 terminal volumes, aggregated once per real ventilation zone."""
    at=lambda v:v[k]if isinstance(v,list)else v
    wanted=math.fsum(t.requested_supply_flow_m3_h[k]*at(t.supply_leakage_factor)for t in network.terminals)
    q=network.actual_supply_duct_inlet_m3_h[k];rooms={z:0. for z in design}
    for t in network.terminals:
        if wanted:actual=q/wanted*t.requested_supply_flow_m3_h[k]
        elif network.zero_request_supply_branch_distribution is not None:
            actual=q*at(network.zero_request_supply_branch_distribution.shares_by_physical_terminal_id[t.physical_terminal_id])/at(t.supply_leakage_factor)
        elif not q or network.zero_request_supply_outdoor_bypass is not None:actual=0.
        else:raise ValueError('Nulové požadavky nemají doložené skutečné rozdělení.')
        rooms[t.ventilation_zone_id]+=actual
    return max(rooms[z]/design[z]for z in rooms)


def hour(product,control,*,actual_unit_flow_m3_h,maximum_terminal_part_load=None,duration_h=1.):
    validate_product(product,control)
    q=actual_unit_flow_m3_h
    if any(type(v)not in (int,float)or not math.isfinite(v)for v in [q,duration_h])or q<0 or duration_h<=0:raise ValueError('Pracovní bod ventilátoru potřebuje konečný nezáporný objem a kladný čas.')
    if control.fan_control=='MIN_PRES'and(type(maximum_terminal_part_load)not in (int,float)or not math.isfinite(maximum_terminal_part_load)or maximum_terminal_part_load<0):raise ValueError('MIN_PRES potřebuje skutečný činitel11a.')
    ratio=q/product.nominal_AHU_flow_m3_h
    if q:
        eta=product.nominal_efficiency*value(product.efficiency_relative_function,ratio)
        if not 0<eta<=1.:raise ValueError('Účinnost skutečného ventilátoru je mimo fyzickou výrobkovou oblast0–1.')
        if control.fan_control=='NO_CTRL':dp=product.nominal_pressure_pa*value(product.pressure_relative_function,ratio)
        elif control.fan_control=='DIRECT':dp=product.design_pressure_pa*ratio**2
        elif control.fan_control=='CONST_PRES':
            f=product.controlled_pressure_fraction;dp=product.design_pressure_pa*((1.-f)*ratio**2+f)
        else:
            f=product.controlled_pressure_fraction;dp=product.design_pressure_pa*((1.-f)*ratio**2+f*maximum_terminal_part_load**2)
        electricity=q*dp/eta/3.6e6*duration_h
    else:eta=dp=None;electricity=0.
    power=electricity*1000/duration_h
    if not math.isfinite(electricity)or not math.isfinite(power):raise ValueError('Výrobkový pracovní bod překročil konečný číselný rozsah energie/příkonu; náhradní účinnost se nedosazuje.')
    return dict(method=METHOD,system_type=control.system_type,fan_control=control.fan_control,actual_hour_mean_unit_flow_m3_h=q,
        nominal_AHU_flow_m3_h=product.nominal_AHU_flow_m3_h,relative_unit_flow=ratio,efficiency=eta,pressure_difference_pa=dp,
        maximum_actual_terminal_part_load=maximum_terminal_part_load,electricity_kwh=electricity,
        electrical_power_w=power,operation_fraction_multiplied_again=False,
        product_curve_extrapolated=False,zero_flow_fan_off=q==0.)
