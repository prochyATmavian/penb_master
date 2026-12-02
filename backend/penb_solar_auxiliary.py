"""Explicit hourly auxiliary boundaries; no unannounced Eq60 erratum."""
import math
import hashlib
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number

Hours = Annotated[Number, Field(ge=0, le=1)]
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Accounting(Model):
    method: Literal['printed_EN15316-4-3_Eq59_60', 'documented_operating_calendar']
    source_basis: Basis
    pump_runtime_h: list[Hours] | None = Field(default=None,min_length=1,max_length=8760,exclude_if=lambda v:v is None)
    controller_runtime_h: list[Hours] | None = Field(default=None,min_length=1,max_length=8760,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def own_calendar(self):
        calendar=self.method=='documented_operating_calendar'
        if calendar != (self.pump_runtime_h is not None and self.controller_runtime_h is not None):
            raise ValueError('Doložený provoz vyžaduje oba kalendáře; tištěné rovnice je nepřebírají.')
        if not calendar and (self.pump_runtime_h is not None or self.controller_runtime_h is not None):
            raise ValueError('Tištěný postup a doložený provoz se nesmějí překrývat.')
        if calendar and len(self.pump_runtime_h)!=len(self.controller_runtime_h):
            raise ValueError('Kalendáře solární pomocné energie musí mít shodnou časovou osu.')
        return self


def expected(collector,rows):
    choice=collector.auxiliary_accounting
    if choice.method=='documented_operating_calendar' and len(rows)!=len(choice.pump_runtime_h):
        raise ValueError('Doložený kalendář solární pomocné energie neodpovídá počtu kroků.')
    for i,row in enumerate(rows):
        duration=row.get('duration_h',1.)
        if choice.method=='printed_EN15316-4-3_Eq59_60':
            pump=duration if row['collector_kwh']-row['loop_loss_kwh']==0. else 0.
            controller=duration
        else:
            pump=choice.pump_runtime_h[i];controller=choice.controller_runtime_h[i]
            if max(pump,controller)>duration+1e-12:
                raise ValueError('Doložený provoz solární pomocné energie přesahuje délku kroku.')
        yield pump,controller


def apply(collector,rows):
    """Replace the electric ledger once, retaining physical operating time."""
    choice=collector.auxiliary_accounting
    if choice is None:return
    for row,(pump,controller) in zip(rows,expected(collector,rows),strict=True):
        if 'auxiliary_input' in row:
            raise ValueError('Solární pomocná energie již má vlastníka; nelze ji aplikovat podruhé.')
        row['auxiliary_input']=dict(method=choice.method,physical_pump_kwh=row['pump_kwh'],
            accounted_pump_runtime_h=pump,accounted_controller_runtime_h=controller)
        row['pump_kwh']=collector.pump_w*pump/1000
        row['controller_kwh']=collector.controller_w*controller/1000


def validate(collector,rows):
    if collector.auxiliary_accounting is None:return
    for row,(pump,controller) in zip(rows,expected(collector,rows),strict=True):
        if (not math.isclose(row['pump_kwh'],collector.pump_w*pump/1000,rel_tol=1e-12,abs_tol=1e-12)
                or not math.isclose(row['controller_kwh'],collector.controller_w*controller/1000,rel_tol=1e-12,abs_tol=1e-12)):
            raise ArithmeticError('Solární pomocná energie neodpovídá zvolenému zdrojovému postupu.')
