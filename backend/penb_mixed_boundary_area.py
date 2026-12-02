"""Geometric surface area for reports on mixed conditioned/unconditioned models.

The denominator of a heat-loss indicator can have a different scope. Reconcile
the actual polygon inventory against thermal elements before using this area.
"""
import math
from collections import defaultdict


def report_fields(compiled):
    zones = compiled.get('quantities', ())
    inside = {z['zone_id'] for z in zones if z.get('conditioned') is True}
    outside = {z['zone_id'] for z in zones if z.get('conditioned') is False}
    audit = compiled.get('geometry_audit') or {}
    if not inside or not outside or not audit.get('surfaces') or len(inside | outside) != len(zones):
        return {}
    surfaces = compiled['envelope']
    if any('curtain_wall' in s or 'projected_skylight' in s for s in surfaces):
        return {}
    typed = defaultdict(list)
    source = defaultdict(list)
    boundary_types = {'Outdoors', 'Ground', 'Adiabatic'}
    vertical_candidates = {}
    for s in surfaces:
        if s['zone_id'] in inside:
            if s['boundary'] not in boundary_types:
                return {}
            typed[(s['zone_id'], s['boundary'])].append(s['area_m2'])
            if s['boundary'] != 'Adiabatic':
                vertical_candidates[s['id']] = (s['construction'], s['area_m2'])
    for p in compiled['actual'].partitions:
        internal = {p.zone_a, p.zone_b} & inside
        if len(internal) == 1 and {p.zone_a, p.zone_b} & outside:
            typed[(next(iter(internal)), 'Unconditioned')].append(p.area_m2)
            vertical_candidates[p.id] = (compiled['partition_constructions'][p.id], p.area_m2)
    if not any(kind == 'Unconditioned' for _, kind in typed):
        return {}
    for s in audit['surfaces']:
        owners = set(s['space_ids'])
        if not owners or owners - (inside | outside):
            return {}
        internal = owners & inside
        if len(internal) != 1 or s['construction'] == 'open-passage':
            continue
        if len(owners) == 1 and s['boundary'] in boundary_types:
            kind = s['boundary']
        elif len(owners) == 2 and s['boundary'] == 'Surface':
            kind = 'Unconditioned'
        else:
            return {}
        source[(next(iter(internal)), kind)].append(s['gross_area_m2'])
    if source.keys() != typed.keys():
        return {'mixed_boundary_area_error': 'Rozsah vnějších nebo vnitřních hranic se liší mezi modelem a zdrojovými plochami.'}
    for key in typed:
        if not math.isclose(math.fsum(typed[key]), math.fsum(source[key]), abs_tol=1e-6, rel_tol=1e-8):
            return {'mixed_boundary_area_error': f'Zdrojová a výpočtová plocha rozhraní {key} se neshodují.'}
    def areas(groups):
        return {kind: math.fsum(a for (_, k), values in groups.items() if k == kind for a in values)
                for kind in ('Outdoors', 'Ground', 'Unconditioned', 'Adiabatic')}
    inventory = {'source_m2': areas(source), 'thermal_elements_m2': areas(typed),
                 'geometry_sha256': audit['xml_sha256']}
    vertical = defaultdict(list)
    candidates = dict(vertical_candidates)
    for element in compiled.get('reference_elements', ()):
        if element['id'] not in candidates:
            continue
        construction, area = candidates.pop(element['id'])
        tilts = element.get('exact_source_tilts_deg') or []
        vertical_flags = {60 <= t <= 120 for t in tilts}
        if len(vertical_flags) != 1 or not math.isclose(area, element['area_m2'], abs_tol=1e-7):
            break
        if True in vertical_flags:
            vertical[construction].append(area)
    else:
        if not candidates and vertical:
            inventory['vertical_construction_areas_m2'] = {key: math.fsum(values) for key, values in vertical.items()}
    return {'mixed_boundary_area': inventory}


def reporting_area(inventory, side):
    areas = inventory[side]
    return math.fsum(areas[k] for k in ('Outdoors', 'Ground', 'Unconditioned'))
