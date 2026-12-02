"""Source-backed full-load interpolation, EN15316-4-2:2017 eq5,6,8.

Rows are condenser outlet temperatures, columns evaporator inlet temperatures.
Use joint EN14511 test data, not seasonal SCOP or fabricated cross-products.
No extrapolation, implicit product corrections or unmeasured auxiliary values.
"""
from bisect import bisect_right
from typing import Literal
import math
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis


class FullLoadMap(Model):
    source_basis: Basis
    test_basis: Literal['EN14511_full_load']
    source_inlet_c: list[float] = Field(min_length=2,max_length=30)
    condenser_outlet_c: list[float] = Field(min_length=2,max_length=30)
    full_load_output_kw: list[list[float]]
    full_load_cop: list[list[float]]

    @model_validator(mode='after')
    def complete_rectangle(self):
        for axis in [self.source_inlet_c,self.condenser_outlet_c]:
            if any(not math.isfinite(x) for x in axis) or any(b<=a for a,b in zip(axis,axis[1:])):
                raise ValueError('Teplotní osy TČ musí být konečné, vzestupné a bez duplicit.')
        if not -80<=self.source_inlet_c[0]<self.source_inlet_c[-1]<=100 or not 0<=self.condenser_outlet_c[0]<self.condenser_outlet_c[-1]<=100:
            raise ValueError('Teplotní mapa TČ je mimo podporovaný rozsah.')
        for key,low,high in [('full_load_output_kw',0,1e6),('full_load_cop',1,20)]:
            rows=getattr(self,key)
            if len(rows)!=len(self.condenser_outlet_c) or any(len(r)!=len(self.source_inlet_c) for r in rows):
                raise ValueError('Mapa TČ musí obsahovat úplný obdélník všech společných zkušebních bodů.')
            if any(not math.isfinite(v) or not low<v<=high for row in rows for v in row):
                raise ValueError('Mapa TČ obsahuje neplatný výkon nebo COP.')
        return self


class Condition(Model):
    source_inlet_c: float = Field(ge=-80,le=100)
    condenser_outlet_c: float = Field(ge=0,le=100)
    minimum_continuous_load_ratio: float = Field(gt=0,lt=1)
    included_auxiliary_kw: float = Field(ge=0,le=1e4)
    powered: bool


def interpolate(table:FullLoadMap,condition:Condition):
    def interval(axis,value):
        if value<axis[0] or value>axis[-1]:
            raise ValueError('Provozní teplota TČ leží mimo doloženou mapu; extrapolace ani oříznutí nejsou dovoleny.')
        i=min(len(axis)-2,bisect_right(axis,value)-1)
        return i,(value-axis[i])/(axis[i+1]-axis[i])
    x,fx=interval(table.source_inlet_c,condition.source_inlet_c)
    y,fy=interval(table.condenser_outlet_c,condition.condenser_outlet_c)
    weights=[(1-fx)*(1-fy),fx*(1-fy),(1-fx)*fy,fx*fy]
    if abs(math.fsum(weights)-1)>1e-12:raise ArithmeticError('Váhy interpolace TČ se neuzavírají.')
    values=condition.model_dump()
    for key in ['full_load_output_kw','full_load_cop']:
        m=getattr(table,key)
        values[key]=math.fsum(w*v for w,v in zip(weights,[m[y][x],m[y][x+1],m[y+1][x],m[y+1][x+1]]))
    return values,dict(method='EN15316-4-2:2017 equations5,6,8',
        source_interval_indices=[x,x+1],sink_interval_indices=[y,y+1],weights=weights,
        full_load_input_kw=values['full_load_output_kw']/values['full_load_cop'],
        extrapolation=False,seasonal_scop_used=False,source_basis=table.source_basis.model_dump(mode='json'),
        complete_czech_penb_accepted=False)
