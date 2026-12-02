"""Source-checked Czech construction selection, not a full reference building.

Authored selection logic from the licensed read-only review of ČSN 73 0540-2
2025, tables 1a/1b, on 2026-10-19. No standard pages or protected text are
included. Required U_N,20 and recommended internal U are separate quantities;
ground values here describe the construction alone, never equivalent ground U.
Unsupported contexts require a separately justified method, never a nearest row.
"""
import hashlib
import math
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_constructions import significant

STANDARD = 'ČSN 73 0540-2:2025'
CATALOGUE = '520674'
SOURCE_URL = 'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=520674'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
GEOMETRY_ANGLE_EPS_DEG = 1e-8


class ChangedWallMass(Model):
    """Documented classification of an individual wall under ČSN 73 0540-2."""
    mass_class: Literal['light', 'heavy'] | None = Field(default=None, exclude_if=lambda value: value is None)
    surface_mass_kg_m2: float | None = Field(default=None, gt=0, exclude_if=lambda value: value is None,
        description='Plošná hmotnost vrstev od vnitřního líce po rozhodující tepelnou izolaci včetně podle čl. 3.7.')
    source_basis: Basis

    @model_validator(mode='after')
    def check_mass_class(self):
        if self.surface_mass_kg_m2 is None and self.mass_class is None:
            raise ValueError('Zadejte doloženou hmotnost vrstev nebo třídu stěny.')
        if self.mass_class is not None and self.mass_class != self.resolved_mass_class:
            raise ValueError('Doložená plošná hmotnost neodpovídá zadané třídě stěny podle čl. 3.7.')
        return self

    @property
    def resolved_mass_class(self):
        if self.surface_mass_kg_m2 is None:
            return self.mass_class
        return 'light' if self.surface_mass_kg_m2 < 100 else 'heavy'


def changed_wall_recommendation(selection, mass_class):
    """Recommended wall U for Annex 1 Table 2, separate from reference U_N,20."""
    if selection.get('element') != 'wall' or selection.get('adjacent') not in (
        'outdoors', 'unheated_attic_uninsulated_roof',
    ):
        raise ValueError('Doložená třída lehké nebo těžké stěny patří jen k vnější stěně nebo stěně k nevytápěné půdě bez izolace střechy.')
    return {'light': .20, 'heavy': .25}[mass_class]


def round_changed_element_u(value):
    """Two significant digits for a construction U assessed under §5.2."""
    result = float(significant(value))
    if not math.isfinite(result):
        raise ValueError('Zaokrouhlené U konstrukce musí být konečné.')
    return result


def changed_element_recommendation(recommended_u20_w_m2k, design_indoor_c):
    """ČSN 73 0540-2 §5.2.2, using Eqs. (5) and (6) below 18 °C."""
    if recommended_u20_w_m2k is None or design_indoor_c is None or not math.isfinite(design_indoor_c):
        raise ValueError('Chybí ověřená doporučená mez podle tabulky 2 pro danou konstrukci a návrhovou teplotu.')
    if design_indoor_c >= 18:
        return recommended_u20_w_m2k
    return round_changed_element_u(Decimal(str(recommended_u20_w_m2k)) * construction_temperature_factor(design_indoor_c))


def construction_temperature_factor(design_indoor_c):
    """ČSN 73 0540-2:2025 equation (6), before rounding a U limit."""
    delta = abs(Decimal(str(design_indoor_c)) - 4)
    upper = Decimal('1.75')
    return min(upper, max(Decimal('.75'), 16 / delta)) if delta else upper


class Selection(Model):
    element: Literal['wall', 'roof', 'floor', 'ceiling', 'window', 'door']
    adjacent: Literal['outdoors', 'ground', 'ventilated_crawlspace',
        'unheated_attic_uninsulated_roof', 'unheated_internal',
        'unheated_external', 'other_building', 'heated_space']
    tilt_deg: float | None = Field(default=None, ge=0, le=180)
    design_temperature_difference_k: float | None = Field(default=None, ge=0, le=100)
    source_basis: Basis

    @model_validator(mode='after')
    def context(self):
        if self.element == 'roof' and self.adjacent == 'outdoors' and self.tilt_deg is None:
            raise ValueError('Výběr referenční střechy vyžaduje doložený sklon.')
        if (self.element == 'window' and self.adjacent == 'outdoors' and self.tilt_deg is not None
                and self.tilt_deg > 120 + GEOMETRY_ANGLE_EPS_DEG):
            raise ValueError('Venkovní výplň odkloněná od svislice směrem dolů o více než 30° vyžaduje samostatně doložený postup.')
        if self.adjacent == 'heated_space' and self.design_temperature_difference_k is None:
            raise ValueError('Vnitřní konstrukce vyžaduje doložený návrhový rozdíl teplot.')
        if self.adjacent != 'heated_space' and self.design_temperature_difference_k is not None:
            raise ValueError('Teplotní rozdíl vnitřních prostorů nepatří k této hranici.')
        return self


def select(case: Selection):
    """Return source-checked selection facts; do not apply f_R/e_1 here."""
    e, a = case.element, case.adjacent
    un = rec = None
    locator = 'table 1a, p.13'
    if a == 'outdoors':
        if e == 'wall':
            # Table 2 additionally uses the documented wall mass class.
            un = .30
        elif e == 'roof':
            tilt = min(case.tilt_deg, 180 - case.tilt_deg)
            un, rec = (.30, .20) if tilt > 60 else (.24, .16)
        elif e in ['floor', 'ceiling']:
            un, rec = .24, .16
        elif e == 'window':
            un, rec = 1.50, 1.20
        elif e == 'door':
            un, rec = 1.70, 1.20
    elif a == 'ground' and e in ['floor', 'wall']:
        un, rec = .45, .30
    elif a == 'ventilated_crawlspace' and e == 'floor':
        un, rec = .30, .20
    else:
        locator = 'table 1b, p.14'
        if a == 'unheated_attic_uninsulated_roof' and e in ['ceiling', 'wall']:
            un = .30
            if e == 'ceiling': rec = .20
        elif a in ['unheated_internal', 'unheated_external']:
            if e in ['wall', 'ceiling', 'floor']:
                un, rec = (.95, .60) if a == 'unheated_internal' else (.30, .20)
            elif e in ['window', 'door']:
                un, rec = (3.00, 2.30) if a == 'unheated_internal' else (1.70, 1.20)
        elif a == 'other_building' and e == 'wall':
            un, rec = 1.10, .70
        elif a == 'heated_space' and e in ['wall', 'ceiling', 'floor']:
            dt = case.design_temperature_difference_k
            if dt <= 5:
                un, rec = (2.70, 1.80) if e == 'wall' else (2.20, 1.50)
            elif dt <= 10:
                un, rec = (1.30, .90) if e == 'wall' else (1.10, .70)
    if un is None:
        raise ValueError('Tato kombinace prvku a sousedního prostředí nemá v ověřeném výběru pravidlo; je nutný doložený postup, nikoli náhradní univerzální U.')
    return dict(standard=STANDARD, catalogue_number=CATALOGUE,
        source_url=SOURCE_URL, source_locator=locator,
        required_un20_w_m2k=un, recommended_u_w_m2k=rec,
        construction_only=True, equivalent_ground_u=False,
        reviewed_on='2026-10-19', selection=case.model_dump(mode='json'),
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        implementation_sha256=IMPLEMENTATION_SHA256,
        scope='Selected ordinary constructions including planar inclined windows; curtain walls, rooflights with projection-area conversion and high-humidity requirements need separate methods.',
        can_issue=False, full_czech_penb_validated=False)


def schema():
    return dict(selection=Selection.model_json_schema(), standard=STANDARD,
        catalogue_number=CATALOGUE, source_url=SOURCE_URL,
        source_locator='tables 1a/1b and 5.2.4–5.2.6, pp.13–14',
        meaning='Selection of construction U_N,20 or recommended internal U, not a ground solver, complete national methodology or PENB approval.')
