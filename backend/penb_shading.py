"""Explicit manual blind control from ISO52016-1 Annex G / table B.24.

The rule is source-checked, with Czech reference factor from decree264 Annex1.
Fixed external shading is a different input and is preserved for both buildings.
Eight-direction assignment and whole-window solar optics remain separately
disclosed; this component never promotes the complete PENB validation state.
"""
import hashlib
import math
from pathlib import Path

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def manual_factors(irradiation_w_m2, *, initial_closed=False, closed_factor=.2):
    if type(initial_closed) is not bool or not math.isfinite(closed_factor) or not 0 <= closed_factor <= 1:
        raise ValueError('Neplatný počáteční stav nebo účinek sluneční clony.')
    closed = initial_closed
    factors = []
    for raw in irradiation_w_m2:
        value = float(raw)
        if not math.isfinite(value) or value < 0:
            raise ValueError('Ruční řízení clony vyžaduje nezáporné konečné ozáření roviny.')
        if value > 300:
            closed = True
        elif value < 200:
            closed = False
        factors.append(closed_factor if closed else 1.)
    if not factors:
        raise ValueError('Řízení clony vyžaduje neprázdnou časovou řadu.')
    return dict(factors=factors, final_closed=closed,
        thresholds_w_m2=dict(close_strictly_above=300, open_strictly_below=200),
        threshold_equality='retain_previous_state',
        closed_factor=closed_factor, initial_closed=initial_closed,
        source_locator='ČSN EN ISO 52016-1:2019, Annex G.2.2.1.2 p.196 and table B.24 p.160; decree264/2020 Annex1 table1',
        source_url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210',
        reviewed_on='2026-10-19', implementation_sha256=IMPLEMENTATION_SHA256,
        can_issue=False, full_czech_penb_validated=False)


def reference_orientation(azimuth_deg, tilt_deg):
    if not all(math.isfinite(v) for v in [azimuth_deg, tilt_deg]) or not 0 <= azimuth_deg < 360 or not 0 <= tilt_deg <= 180:
        raise ValueError('Neplatná orientace referenční výplně.')
    if tilt_deg == 0:
        direction = 'horizontal'
    else:
        direction = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][int((azimuth_deg + 22.5) // 45) % 8]
    return dict(direction=direction, eligible=direction in ['E', 'SE', 'S', 'SW', 'W', 'horizontal'],
        assignment='Nearest 45-degree sector, clockwise from north; exact horizontal plane separately.',
        national_sector_boundary_validated=False)
