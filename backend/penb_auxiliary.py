"""Declared pump/control powers, distinct from source-generation efficiency.

Pump control applies to its rated power once; it does not reduce regulation,
other auxiliaries, operating time, or an already averaged input a second time.
Current Czech reference: decree264/2020 amended222/2024, Annex1 table1.
"""
from typing import Annotated, Literal
import numpy as np
from pydantic import Field
from .models import Model
from .penb_normative import Basis

OperatingFraction = Annotated[float, Field(strict=True,ge=0,le=1,allow_inf_nan=False)]
HourlyOperatingFractions = Annotated[list[OperatingFraction], Field(strict=True,min_length=1,max_length=8760)]


class Auxiliary(Model):
    source_basis: Basis
    pump_rated_power_w: float = Field(ge=0, le=1e6)
    # Legacy field name retained for stored projects: the basis states whether
    # this number is unregulated rated power or an already controlled average.
    pump_power_basis: Literal['unregulated_rated','control_adjusted_average'] = 'unregulated_rated'
    pump_control_factor: float = Field(gt=0, le=1)
    regulation_power_w: float = Field(ge=0, le=1e6)
    other_power_w: float = Field(ge=0, le=1e6)
    operating_fraction: OperatingFraction | HourlyOperatingFractions
    operation: Literal['when_service_demand', 'continuous']


def controlled_power(c: Auxiliary, *, reference):
    # Czech reference replaces the control factor, not the measured average.
    # Recover the unregulated basis before applying the reference factor.
    # E.g. a variable-speed 13.6 W average already containing .54 stays 13.6 W
    # for the same reference control; multiplying it by .54 again is wrong.
    normalisation=c.pump_control_factor if c.pump_power_basis=='control_adjusted_average' else 1.
    factor=(.54 if reference else c.pump_control_factor)/normalisation
    power=c.pump_rated_power_w*factor+c.regulation_power_w+c.other_power_w
    return power, factor, normalisation


def evaluate(c: Auxiliary, demand_kwh, *, reference=False):
    demand=np.asarray(demand_kwh,dtype=float)
    if demand.ndim!=1 or not len(demand) or not np.isfinite(demand).all() or np.any(demand<0):
        raise ValueError('Pomocná energie vyžaduje konečnou nezápornou řadu požadované služby.')
    power,factor,normalisation=controlled_power(c,reference=reference)
    operation=np.ones(len(demand)) if c.operation=='continuous' else (demand>1e-9).astype(float)
    fraction=c.operating_fraction
    if isinstance(fraction,list):
        if len(fraction)!=len(demand):
            raise ValueError('Hodinové provozní zlomky pomocné energie musí odpovídat délce aktuální požadované služby.')
        if any(type(v) not in (int,float) or not np.isfinite(v) or not 0<=v<=1 for v in fraction):
            raise ValueError('Hodinové provozní zlomky musí být konečná čísla od0 do1.')
        energy=operation*np.asarray(fraction,dtype=float)*power/1000
        operating_hours=float(np.sum(operation*fraction))
    else:
        if type(fraction) not in (int,float) or not np.isfinite(fraction) or not 0<=fraction<=1:
            raise ValueError('Provozní zlomek musí být konečné číslo od0 do1 nebo výslovný hodinový seznam.')
        # Preserve the original scalar arithmetic and audit exactly.
        energy=operation*fraction*power/1000
        operating_hours=float(operation.sum()*fraction)
    audit=dict(source_basis=c.source_basis.model_dump(mode='json'),reference=reference,
        pump_rated_power_w=c.pump_rated_power_w,pump_control_factor=factor,
        pump_power_basis=c.pump_power_basis,declared_control_factor=c.pump_control_factor,
        unregulated_equivalent_power_w=c.pump_rated_power_w/normalisation,
        regulation_power_w=c.regulation_power_w,other_power_w=c.other_power_w,
        operating_hours=operating_hours,annual_electricity_kwh=float(energy.sum()),
        source_locator='Vyhl.264/2020 ve znění222/2024, příloha1 tabulka1; deklarované příkony a provoz',
        full_system_validated=False)
    if isinstance(fraction,list):
        audit['declared_temporal_input_kind']='hourly_operating_fractions'
    return energy,audit
