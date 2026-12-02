"""Source-owned operating distribution flows, EN16798-5-1 Eq23/24.

This is the distribution boundary, not a fan/internal-leak operating point.
The printed strict stage inequalities are retained, including equality jumps;
there is no interpolated curve, implicit occupancy signal or nominal clamp.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

METHOD='EN16798-5-1:2020-Eq23-24-operating-distribution-flows'
FractionVector=Annotated[list[Annotated[Number,Field(ge=0,le=1)]],Field(min_length=8760,max_length=8760)]
Stages=Annotated[list[Annotated[Number,Field(gt=0,le=1e7)]],Field(min_length=1,max_length=100)]


class Control(Model):
    method:Literal['EN16798-5-1:2020-Eq23-24-operating-distribution-flows']
    source_basis:Basis
    mode:Literal['NO_CTRL','ON/OFF_CTRL','MULTI_STAGE','VARIABLE']
    nominal_supply_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    nominal_extract_flow_m3_h:Annotated[Number,Field(gt=0,le=1e7)]
    nominal_flow_basis:Basis
    operation_fraction:FractionVector | None=Field(default=None,exclude_if=lambda v:v is None)
    operation_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    supply_stage_flows_m3_h:Stages | None=Field(default=None,exclude_if=lambda v:v is None)
    extract_stage_flows_m3_h:Stages | None=Field(default=None,exclude_if=lambda v:v is None)
    stage_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    minimum_flow_fraction:Annotated[Number,Field(ge=0,le=1)] | None=Field(default=None,exclude_if=lambda v:v is None)
    minimum_flow_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def source_operands(self):
        if (self.mode!='NO_CTRL')!=(self.operation_fraction is not None)or(self.operation_fraction is not None)!=(self.operation_basis is not None):
            raise ValueError('Časový provoz potřebuje vlastní8760hodinový signál; NO_CTRL je nepřetržitý a nesmí skrytě používat obsazenost.')
        stages=[self.supply_stage_flows_m3_h,self.extract_stage_flows_m3_h,self.stage_basis]
        if self.mode=='MULTI_STAGE':
            if any(x is None for x in stages):raise ValueError('Víceúrovňová regulace potřebuje skutečné stupně obou proudů a jejich zdroj.')
            if len(stages[0])!=len(stages[1])or any(any(a>=b for a,b in zip(s,s[1:]))for s in stages[:2]):
                raise ValueError('Skutečné stupně obou proudů musí mít shodný počet a přísně rostoucí průtoky.')
        elif any(x is not None for x in stages):raise ValueError('Stupně nejsou vstupem vybrané regulace.')
        minimum=[self.minimum_flow_fraction,self.minimum_flow_basis]
        if self.mode=='VARIABLE':
            if any(x is None for x in minimum):raise ValueError('Plynulá regulace potřebuje doložený nejnižší podíl průtoku.')
        elif any(x is not None for x in minimum):raise ValueError('Nejnižší podíl průtoku se nesmí skrytě přidat do jiné regulace.')
        return self


def interval(control,*,hour,requested_supply_m3_h,requested_extract_m3_h):
    """Calculate one hour from an already validated source Control."""
    if type(hour)is not int or not 0<=hour<8760:raise ValueError('Regulace potřebuje vlastní nezaměněnou hodinu0–8759.')
    if any(type(q)not in (int,float)or not math.isfinite(q)or q<0 for q in [requested_supply_m3_h,requested_extract_m3_h]):
        raise ValueError('Provozní požadavek je konečná nezáporná velikost, nikoli záporný terminálový odvod M5.')
    f=1. if control.mode=='NO_CTRL'else control.operation_fraction[hour]
    values=[];chosen=[]
    for nominal,request,stages in [(control.nominal_supply_flow_m3_h,requested_supply_m3_h,control.supply_stage_flows_m3_h),
            (control.nominal_extract_flow_m3_h,requested_extract_m3_h,control.extract_stage_flows_m3_h)]:
        level=None
        if control.mode in ('NO_CTRL','ON/OFF_CTRL'):flow=f*nominal
        elif control.mode=='MULTI_STAGE':
            level=next((i for i,q in enumerate(stages)if request<q),len(stages)-1)
            flow=f*stages[level]
        else:flow=f*max(control.minimum_flow_fraction*nominal,request)
        values.append(flow);chosen.append(None if level is None else level+1)
    return dict(supply_m3_h=values[0],extract_m3_h=values[1],operation_fraction=f,
        supply_stage_1based=chosen[0],extract_stage_1based=chosen[1],
        distribution_boundary_only=True,nominal_is_not_implicitly_a_capacity_clamp=True)
