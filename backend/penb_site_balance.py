"""Annual annex-7 ledger of explicitly preallocated electricity, in MWh.

This checks accounting only. It does not infer hourly sharing, eligibility,
ownership, PV production, primary-energy credit or a complete PENB.
Expected vendor spreadsheet values are never opened by this component.
"""
import hashlib
import math
from pathlib import Path
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Allocation(Model):
    id: str = Field(min_length=1, max_length=100)
    generated_mwh: float = Field(ge=0, le=1e9)
    used_on_producer_mwh: float = Field(ge=0, le=1e9)
    previously_allocated_mwh: float = Field(ge=0, le=1e9)
    available_before_mwh: float = Field(ge=0, le=1e9)
    allocated_to_assessed_mwh: float = Field(ge=0, le=1e9)

    @model_validator(mode='after')
    def conserved(self):
        if not math.isclose(self.generated_mwh, self.used_on_producer_mwh + self.previously_allocated_mwh + self.available_before_mwh, rel_tol=1e-12, abs_tol=1e-9):
            raise ValueError('Výroba musí odpovídat vlastnímu využití, dřívějšímu započtení a dosud volné výrobě.')
        if self.allocated_to_assessed_mwh > self.available_before_mwh + 1e-9:
            raise ValueError('Nové započtení přesahuje dosud volnou výrobu; energii nelze započítat dvakrát.')
        return self


class Balance(Model):
    source_basis: Basis
    assessed_generation_mwh: float = Field(ge=0, le=1e9)
    assessed_own_use_mwh: float = Field(ge=0, le=1e9)
    assessed_free_mwh: float = Field(ge=0, le=1e9)
    buildings: list[Allocation] = Field(default_factory=list, max_length=100)
    off_building_producers: list[Allocation] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def conserved(self):
        if not math.isclose(self.assessed_generation_mwh, self.assessed_own_use_mwh + self.assessed_free_mwh, rel_tol=1e-12, abs_tol=1e-9):
            raise ValueError('Výroba hodnocené budovy musí odpovídat vlastnímu využití a její volné výrobě.')
        ids = [r.id for r in self.buildings + self.off_building_producers]
        if len(ids) != len(set(ids)):
            raise ValueError('Budovy a výrobny musí mít jedinečné identifikátory.')
        if any(r.used_on_producer_mwh for r in self.off_building_producers):
            raise ValueError('Výrobna mimo budovu nepoužívá sloupec vlastní spotřeby budovy; její dřívější započtení musí být výslovně rozlišené.')
        return self


def calculate(case: Balance):
    def rows(items):
        return [dict(id=r.id, generated_mwh=r.generated_mwh,
            available_before_mwh=r.available_before_mwh,
            allocated_to_assessed_mwh=r.allocated_to_assessed_mwh,
            available_after_mwh=r.available_before_mwh-r.allocated_to_assessed_mwh) for r in items]
    buildings, off = rows(case.buildings), rows(case.off_building_producers)
    all_rows = case.buildings + case.off_building_producers
    from_buildings = math.fsum(r.allocated_to_assessed_mwh for r in case.buildings)
    from_off = math.fsum(r.allocated_to_assessed_mwh for r in case.off_building_producers)
    generated = case.assessed_generation_mwh + math.fsum(r.generated_mwh for r in all_rows)
    used = case.assessed_own_use_mwh + from_buildings + from_off + math.fsum(r.used_on_producer_mwh+r.previously_allocated_mwh for r in all_rows)
    free = case.assessed_free_mwh + math.fsum(r['available_after_mwh'] for r in buildings+off)
    error = generated-used-free
    if abs(error)>max(1e-8,abs(generated)*1e-12):
        raise ArithmeticError('Roční bilance výroby a započtení elektřiny není uzavřená.')
    return dict(method='explicit-annex7-annual-ledger-1',unit='MWh/year',
        assessed_generation_mwh=case.assessed_generation_mwh,
        allocated_from_buildings_mwh=from_buildings,allocated_from_off_building_mwh=from_off,
        assessed_total_use_mwh=case.assessed_own_use_mwh+from_buildings+from_off,
        buildings=buildings,off_building_producers=off,
        buildings_available_after_mwh=math.fsum(r['available_after_mwh'] for r in buildings),
        off_building_available_after_mwh=math.fsum(r['available_after_mwh'] for r in off),
        total_generated_mwh=generated,total_used_mwh=used,total_available_mwh=free,balance_error_mwh=error,
        source_basis=case.source_basis.model_dump(mode='json'),implementation_sha256=IMPLEMENTATION_SHA256,
        scope='Annual accounting of explicit prior allocations only; no hourly production/sharing, legal eligibility, primary factors or automatic credit to building simulation.',
        hourly_allocation_verified=False,legal_eligibility_verified=False,can_issue=False,full_czech_penb_validated=False)
