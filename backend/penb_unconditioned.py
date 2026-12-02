"""External unconditioned-zone boundary, ISO52016-1:2017 §§6.4.5/6.5.9.

Read in current ČSN508210, pp62–63,86 and tableB.16 p157,2026-10-21.
This is the external ztue method, NOT another capacitive thermal zone.
Declared H values and direct gains must include their own source evidence;
the total transmission coefficient must not be multiplied by b a second time.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Buffer(Model):
    id: str = Field(min_length=1,max_length=100)
    method: Literal['ISO52016-1:2017-external-unconditioned-58-59']
    source_basis: Basis
    # Monthly coefficients, constant values are repeated explicitly 12 times.
    external_conductance_w_k: list[float] = Field(min_length=12,max_length=12)
    zone_conductance_w_k: dict[str,list[float]] = Field(min_length=1,max_length=20)
    temperature_limit_factor: float = Field(ge=0,le=10)
    temperature_limit_basis: Basis
    direct_gains_w: list[float] = Field(min_length=9504,max_length=9504)
    direct_gains_basis: Basis
    # Massless additional junctions to air nodes; a massive ceiling belongs
    # in surfaces and already contributes to the declared Hiu coefficient.
    junction_conductance_w_k: dict[str,float] = Field(default_factory=dict)

    @model_validator(mode='after')
    def finite_values(self):
        for a in [self.external_conductance_w_k,*self.zone_conductance_w_k.values()]:
            if len(a)!=12 or any(not math.isfinite(v) or v<0 for v in a):
                raise ValueError('Neupravovaný prostor vyžaduje12 konečných nezáporných měrných toků pro každou hranici.')
        if any(sum(a[m] for a in self.zone_conductance_w_k.values())<=0 for m in range(12)):
            raise ValueError('V každém měsíci musí existovat kladná vazba na upravovanou zónu.')
        if any(not math.isfinite(v) or v<0 or v>1e9 for v in self.direct_gains_w):
            raise ValueError('Přímé zisky musí být konečné nezáporné výkony se samostatným doložením.')
        if set(self.junction_conductance_w_k)-set(self.zone_conductance_w_k) or any(not math.isfinite(v) or v<=0 for v in self.junction_conductance_w_k.values()):
            raise ValueError('Přídavný tepelný most musí spojovat známou přilehlou zónu kladným měrným tokem.')
        return self


def step(c:Buffer,month:int,index:int,outdoor_c:float,previous_operative_c:dict[str,float]):
    """Eq58 uses previous-hour operative T, weighted by eq4, not current air T.

    Eq59 is exactly min(Te+c*(Ti_previous-Te),Tu_raw); it does not clamp Tu
    to an invented outdoor minimum or use max(0,Ti-Te) in summer.
    """
    if not 1<=month<=12 or not 0<=index<9504:raise ValueError('Chybí platný měsíční a hodinový index.')
    if set(previous_operative_c)!=set(c.zone_conductance_w_k):raise ValueError('Chybí předchozí operativní teplota některé přilehlé zóny.')
    if any(not math.isfinite(v) for v in [outdoor_c,*previous_operative_c.values()]):raise ValueError('Nekonečná vstupní teplota.')
    hi={z:a[month-1] for z,a in c.zone_conductance_w_k.items()}
    total_i=math.fsum(hi.values());he=c.external_conductance_w_k[month-1];total=total_i+he
    weights={z:h/total_i for z,h in hi.items()}
    ti=math.fsum(weights[z]*t for z,t in previous_operative_c.items())
    b=he/total;raw=ti-b*(ti-outdoor_c)+c.direct_gains_w[index]/total
    limit=outdoor_c+c.temperature_limit_factor*(ti-outdoor_c)
    actual=min(limit,raw)
    # Eq59 may discard a gain excess. Retain it as an explicit model reduction,
    # not as a fictitious heat flow into a second capacitive zone.
    return dict(temperature_c=actual,unlimited_temperature_c=raw,limit_temperature_c=limit,
        adjustment_factor=b,distribution_factors=weights,previous_weighted_operative_c=ti,
        total_conductance_w_k=total,direct_gains_w=c.direct_gains_w[index],
        limiting_reduction_w=(raw-actual)*total,
        unlimited_algebraic_balance_error_w=abs(total*raw-(total_i*ti+he*outdoor_c+c.direct_gains_w[index])))
