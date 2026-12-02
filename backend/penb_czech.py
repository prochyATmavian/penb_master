"""Public Czech decree 264/2020 + 222/2024 component rules.

Normative U tables are NOT embedded: current 73 0540-2:2025 must be checked
from an authorized source. These component functions never issue a PENB.
"""
import math
import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis, DECREE_URL, reference_primary_energy

VERSION = 'cz264-reference-components-1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def zone_temperature_factor(temperature_c):
    t = float(temperature_c)
    if not math.isfinite(t):
        raise ValueError('Nekonečná nebo nečíselná návrhová teplota.')
    if 18 <= t <= 22:
        return 1.
    if t == 4:
        return 1.75  # limit of the clamped expression, no division by zero
    return min(1.75, max(.75, 16 / abs(t - 4)))


class ReferenceElement(Model):
    id: str = Field(min_length=1, max_length=100)
    area_m2: float = Field(gt=0, le=1e6)
    # External dimensions; openings removed from opaque surfaces.
    un20_w_m2k: float = Field(gt=0, le=20)
    boundary: Literal['outdoors', 'ground_floor', 'unconditioned', 'neighbour']
    reduction_b: float = Field(ge=0, le=10)
    design_indoor_c: float = Field(ge=-50, le=60)


class ReferenceEnvelope(Model):
    purpose: Literal['classification', 'requirement']
    requirement_regime: Literal['existing_or_changed', 'nzeb_2022']
    norm_basis: Basis
    norm_catalogue_number: Literal['520674']
    design_outdoor_c: float = Field(ge=-60, le=5)
    vertical_window_area_m2: float = Field(ge=0, le=1e6)
    vertical_facade_area_m2: float = Field(gt=0, le=1e6)
    window_un20_w_m2k: float = Field(gt=0, le=20)
    elements: list[ReferenceElement] = Field(min_length=1, max_length=10000)

    @model_validator(mode='after')
    def consistent(self):
        if '2025' not in self.norm_basis.edition:
            raise ValueError('Pro tento režim je nutné doložit vydání ČSN 73 0540-2:2025.')
        if self.vertical_window_area_m2 > self.vertical_facade_area_m2:
            raise ValueError('Průsvitné svislé plochy přesahují celkovou fasádu.')
        if len({e.id for e in self.elements}) != len(self.elements):
            raise ValueError('Duplicitní ID konstrukcí.')
        for e in self.elements:
            if e.boundary == 'outdoors' and e.reduction_b != 1:
                raise ValueError('Venkovní vzduch vyžaduje b = 1.')
            if e.boundary == 'ground_floor' and e.design_indoor_c > 5 and e.design_indoor_c <= self.design_outdoor_c:
                raise ValueError('Nelze stanovit minimální referenční tok podlahou na zemině.')
        return self


def reference_envelope(case: ReferenceEnvelope):
    # §9(6): classification always uses post-2022 NZEB, even for sale of an
    # existing building. Compliance requirements can use a different reference.
    fr = .7 if case.purpose == 'classification' or case.requirement_regime == 'nzeb_2022' else 1.
    ratio = case.vertical_window_area_m2 / case.vertical_facade_area_m2
    rows = []
    for e in case.elements:
        e1 = zone_temperature_factor(e.design_indoor_c)
        limit = fr * e1 * (case.window_un20_w_m2k + .4 - ratio)
        if limit <= 0:
            raise ValueError('Neplatná mez referenčního U; ověřte normové vstupy a plochy.')
        u = min(fr * e1 * e.un20_w_m2k, limit)
        h = e.area_m2 * u * e.reduction_b
        hmin = 0.
        if e.boundary == 'ground_floor' and e.design_indoor_c > 5:
            hmin = e.area_m2 * u * (e.design_indoor_c - 5) / (e.design_indoor_c - case.design_outdoor_c)
            h = max(h, hmin)
        rows.append(dict(id=e.id, area_m2=e.area_m2, e1=e1, u_reference_w_m2k=u,
            u_limit_w_m2k=limit, htr_reference_w_k=h, ground_minimum_w_k=hmin))
    # Annex 1(4): only constructions with H_T,R,j > 0 enter the denominator.
    area = math.fsum(r['area_m2'] for r in rows if r['htr_reference_w_k'] > 0)
    if not area:
        raise ValueError('Referenční obálka nemá žádnou teplosměnnou plochu s kladným tokem.')
    h = math.fsum(r['htr_reference_w_k'] for r in rows)
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        elements=rows, fr=fr, heat_exchange_area_m2=area,
        htr_constructions_w_k=h, thermal_bridge_increment_w_m2k=fr * .02,
        mean_u_reference_w_m2k=h / area + fr * .02,
        norm_basis=case.norm_basis.model_dump(), source_url=DECREE_URL,
        source_locator='§9(6); annex 1(4)–(6), equations 1–8; table 1',
        energyplus_used=False, can_issue=False,
        limitation='Only reference envelope arithmetic. b and UN20 require verified normative derivation; no ground heat-flow solver or full reference building.')


def fan_reference_sfp(flow_m3_h, rated_m3_h):
    flow, rated = float(flow_m3_h), float(rated_m3_h)
    if not all(math.isfinite(v) for v in [flow, rated]) or rated <= 0 or not 0 <= flow <= rated:
        raise ValueError('Průtok ventilátoru musí být 0 až jmenovitý průtok, který je kladný.')
    r = flow / rated
    fraction = min(1., max(0., 1.0547 - 2.5576 * r + 3.6314 * r * r - 1.1285 * r ** 3))
    sfp = 1500 * fraction
    return dict(sfp_ws_m3=sfp, electrical_power_w=sfp * flow / 3600, flow_ratio=r,
        source_url=DECREE_URL, source_locator='Annex 1(8),(9), equations 9,10; table 1; ONE fan')


class ReferenceZonePrimary(Model):
    id: str = Field(min_length=1, max_length=100)
    residential: bool
    reference_area_m2: float = Field(gt=0, le=1e6)
    reference_heating_need_kwh: float = Field(ge=0, le=1e10)


class ReferencePrimary(Model):
    purpose: Literal['classification', 'requirement']
    requirement_regime: Literal['existing_or_changed', 'nzeb_2022']
    zones: list[ReferenceZonePrimary] = Field(min_length=1, max_length=1000)
    # Already computed reference delivered + auxiliary energy, not useful
    # loads and not the actual building's energy carriers.
    reference_delivered_by_end_use_kwh: dict[str, float] = Field(min_length=1, max_length=7)

    @model_validator(mode='after')
    def values(self):
        allowed = {'heating', 'dhw', 'cooling', 'humidity', 'ventilation', 'lighting', 'auxiliary'}
        if set(self.reference_delivered_by_end_use_kwh) - allowed:
            raise ValueError('Neznámý referenční typ spotřeby.')
        if any(not math.isfinite(v) or v < 0 for v in self.reference_delivered_by_end_use_kwh.values()):
            raise ValueError('Referenční dodané energie musí být konečné a nezáporné.')
        if len({z.id for z in self.zones}) != len(self.zones):
            raise ValueError('Duplicitní ID referenčních zón.')
        if all(z.residential for z in self.zones) and self.reference_delivered_by_end_use_kwh.get('cooling', 0) > 0:
            raise ValueError('Referenční dodaná energie na chlazení obytných zón musí být podle tabulky 1 nulová.')
        return self


def reference_primary(case: ReferencePrimary):
    area = math.fsum(z.reference_area_m2 for z in case.zones)
    nzeb = case.purpose == 'classification' or case.requirement_regime == 'nzeb_2022'
    rows = []
    x = [30, 40, 50, 60, 70, 80, 90]
    y = [20, 25, 30, 35, 40, 45, 50] if area <= 120 else [20, 30, 40, 45, 50, 55, 60]
    for z in case.zones:
        demand = z.reference_heating_need_kwh / z.reference_area_m2
        if not nzeb:
            percent = 3.
        elif not z.residential:
            percent = 40.
        elif demand <= x[0]:
            percent = float(y[0])
        elif demand >= x[-1]:
            percent = float(y[-1])
        else:
            i = next(i for i in range(6) if x[i] <= demand <= x[i + 1])
            percent = y[i] + (y[i + 1] - y[i]) * (demand - x[i]) / (x[i + 1] - x[i])
        rows.append(dict(id=z.id, reference_area_m2=z.reference_area_m2,
            heating_need_kwh_m2a=demand, reduction_percent=percent))
    # Table 5/6 footnote: weighting by AREA, not by energy consumption.
    reduction = math.fsum(r['reference_area_m2'] * r['reduction_percent'] for r in rows) / area
    unreduced = reference_primary_energy(case.reference_delivered_by_end_use_kwh)
    return dict(engine=VERSION, implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        zones=rows, reference_area_m2=area, reduction_percent=reduction,
        unreduced_nonrenewable_primary_kwh=unreduced,
        nonrenewable_primary_reference_kwh=unreduced * (1 - reduction / 100),
        source_url=DECREE_URL, source_locator='§5(5), §9(6); annex 1 tables 4–6, area-weighted reduction',
        energyplus_used=False, can_issue=False,
        limitation='Reference primary-energy reduction/accounting only; reference delivered energies must come from a verified full calculation.')
