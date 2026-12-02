"""Source-bound input audit for a bounded set of Czech zoning criteria.

Reads ordinary source_data facts targeting factual metadata in the existing
PENB ``zones`` input. It observes current compiler/configuration operands; no
approval boolean, inferred room name, vendor result or annual solve is used.
The metadata contract is exposed by contract(). This is a building-input
check, not authentication of physical construction or all ISO52000 merging.
"""
from collections import Counter, defaultdict
import hashlib
import math
from typing import Literal

from pydantic import Field, StrictBool, model_validator
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from .models import Model, Document
from .epb_building import Building
from .penb_assessment_models import Assessment
from .penb_useful_area_binding import digest, document_identity
from . import source_data

VERSION = 'source-bound-zone-delineation-input-1'
PROPERTY = 'penb.zone_delineation'
UNIT = 'mapping'
SCOPE = 'current_room_ownership_homogeneous_use_and_declared_technical_solution'
SOURCE = dict(
    locator='ČSN73 0331-1:2020 catalogue511032 D.1/D.2/D.2.1, printedpp82–83; vyhl.264/2020 current Annex5B',
    review='artifacts/penb-systems-step4-2026-10-28/source-review/CSN730331-zoning-selected001.json',
    meaning='Homogeneous use and technical solutions, explicit zone geometry and boundaries; residential and non-residential spaces must not be merged. A staircase is placed as a whole inside or outside the conditioned boundary, or in its own declared zone.',
    limit='Selected criteria and binding of supplied facts only; no authentication of every installed H/C/TV/L equipment ID, arbitrary ISO52000 weighted merging or physical realization.')


class ServiceSnapshot(Model):
    heating_enabled: StrictBool
    cooling_enabled: StrictBool
    mechanical_ventilation: StrictBool
    heat_recovery_efficiency: float = Field(ge=0, le=1)
    heating_convective_fraction: float = Field(ge=0, le=1)
    cooling_convective_fraction: float = Field(ge=0, le=1)
    infiltration_air_changes: float = Field(ge=0, le=10)
    ventilation_method: Literal['natural', 'scalar_recovery', 'prescribed_supply', 'passive_balanced']


class RoomAssignment(Model):
    room_id: str = Field(min_length=1, max_length=100)
    zone_id: str = Field(min_length=1, max_length=100)
    profile_id: str = Field(min_length=1, max_length=100)
    residential: StrictBool
    conditioned: StrictBool
    technical_solution_id: str = Field(min_length=1, max_length=100)
    services: ServiceSnapshot
    space_role: Literal['ordinary', 'stairwell']


class StairInventory(Model):
    presence: Literal['none', 'modeled']
    stair_part_ids: list[str] = Field(max_length=200)

    @model_validator(mode='after')
    def explicit_inventory(self):
        if len(self.stair_part_ids) != len(set(self.stair_part_ids)):
            raise ValueError('Schodiště má duplicitní ID v inventáři.')
        if (self.presence == 'none') != (not self.stair_part_ids):
            raise ValueError('Nepřítomnost schodiště vyžaduje prázdný inventář, přítomnost konkrétní ID.')
        return self


class StairAssignment(Model):
    stair_part_id: str = Field(min_length=1, max_length=100)
    room_ids: list[str] = Field(min_length=1, max_length=200)
    boundary: Literal['conditioned', 'unconditioned', 'separate_conditioned_zone']

    @model_validator(mode='after')
    def unique_rooms(self):
        if len(self.room_ids) != len(set(self.room_ids)):
            raise ValueError('Stejná část schodiště nesmí být uvedena vícekrát.')
        return self


class Delineation(Model):
    version: Literal[1]
    rooms: list[RoomAssignment] = Field(min_length=1, max_length=200)
    stair_inventory: StairInventory
    stairs: list[StairAssignment] = Field(max_length=200)


def service_snapshot(use):
    """Factual subset actually consumed by current zone compilation."""
    method = ('prescribed_supply' if use.ventilation_supply_profile is not None else
              'passive_balanced' if use.passive_balanced_heat_recovery is not None else
              'scalar_recovery' if use.mechanical_ventilation else 'natural')
    return ServiceSnapshot(**{k: getattr(use, k) for k in (
        'heating_enabled', 'cooling_enabled', 'mechanical_ventilation',
        'heat_recovery_efficiency', 'heating_convective_fraction',
        'cooling_convective_fraction', 'infiltration_air_changes')},
        ventilation_method=method)


def contract():
    return dict(method=VERSION, scope=SCOPE,
        input_key='zones', metadata_path='/penb/inputs/<zones-index>/value/delineation',
        schema=Delineation.model_json_schema(),
        facts=dict(property=PROPERTY, unit=UNIT,
            room=dict(target='.../rooms/<index>', value='exact RoomAssignment object',
                scope='elements', element_ids='[current logical zone_id]'),
            inventory=dict(target='.../stair_inventory', value='exact StairInventory object',
                scope='whole_building', element_ids=[]),
            stair=dict(target='.../stairs/<index>', value='exact StairAssignment object',
                scope='elements', element_ids='sorted logical owners of its room_ids'),
            required_status='documented/use/current state, reviewed exact source pages and hashes',
            registration='ordinary source_data.record; documented_registered becomes consumed only after this audit matches actual operands'),
        physical_rooms='Current energy_surfaces.spatial_cells ownership, including retained base cells of merged zones.',
        technical_solution='Source-documented grouping identifier; all members of one zone must have the same identifier and service snapshot. This does not authenticate arbitrary installed equipment IDs.',
        stair_scope='Explicit existing building.parts kind=stair IDs with nonempty mesh, completely within declared source stairwell cells. Outside/unmodeled stairs need an explicit supported geometric extent first; names are never classified.',
        source=SOURCE, public_approval_override=False, annual_solve=False)


def _request(code, message, **context):
    return dict(category='building_input', code=code, message=message, **context)


def _reason_request(code):
    if code.startswith('heterogeneous_residential'):
        message = 'Rozdělte obytné a neobytné místnosti, které byly přiřazeny do stejné zóny.'
    elif code.startswith(('heterogeneous_profile_id', 'heterogeneous_conditioned')):
        message = 'Rozdělte prostory s odlišným užíváním nebo tepelným režimem; bez další doložené metody je nelze zprůměrovat.'
    elif code.startswith(('heterogeneous_technical_solution', 'heterogeneous_technical_services')):
        message = 'Rozdělte místnosti s odlišným technickým řešením nebo doložte samostatnou přípustnou metodu jejich slučování.'
    elif code in ('source_rooms_must_be_covered_exactly_once', 'source_room_coverage_binding_mismatch'):
        message = 'Dodejte úplný seznam zdrojových místností s přiřazením každé místnosti právě k jedné aktuální zóně.'
    elif code.startswith(('room_zone_owner', 'room_current_compiler_zone', 'zoning_assignment_zone')):
        message = 'Opravte přiřazení konkrétní zdrojové místnosti k existující zóně a znovu sestavte model.'
    elif code.startswith(('room_use_configuration', 'zoning_assignment_configuration')):
        message = 'Doložte účel a tepelný režim této místnosti a nastavte odpovídající aktuální profil a zónu.'
    elif code.startswith('room_services_configuration'):
        message = 'Doložte technické řešení vytápění, chlazení a větrání této místnosti a sjednoťte jeho údaje s konfigurací.'
    elif 'stair' in code:
        message = ('Doložte úplný inventář a hranici celého schodišťového prostoru, přiřaďte jeho skutečná ID a geometrické části '
                   'a určete, zda celý leží uvnitř, nebo vně vytápěné hranice či v samostatné zóně.')
    elif code.startswith(('compiler_', 'current_', 'complete_unique_compiler', 'source_compiler')):
        message = 'Po úpravě vstupů znovu sestavte model, aby zdrojové místnosti, plochy, služby a konfigurace odpovídaly stejnému aktuálnímu stavu.'
    else:
        message = 'Upřesněte aktuální podklady rozdělení místností, užívání a technických systémů a znovu sestavte odpovídající model.'
    return _request(code, message, expected_property=PROPERTY)


def _fact(report, *, pointer, value, scope, element_ids, input_refs):
    pages = {(p['asset_id'], p['page']): p for p in report.get('pages', [])}
    for f in report.get('facts', []):
        if not (f.get('property') == PROPERTY and f.get('unit') == UNIT
                and f.get('scope') == scope and f.get('element_ids') == element_ids
                and f.get('targets') == [pointer] and f.get('value') == value
                and f.get('status') == 'documented' and f.get('disposition') == 'use'
                and f.get('transfer_status') == 'documented_registered'):
            continue
        actual = f.get('actual_targets', [])
        if not (len(actual) == 1 and actual[0].get('path') == pointer
                and actual[0].get('matches') is True
                and actual[0].get('current_value') == value
                and actual[0].get('effective_value') == value):
            continue
        refs = f.get('source_refs', [])
        if (not refs or set(f.get('source_hashes', {})) != {r['asset_id'] for r in refs}
                or not {(r['asset_id'], r['page']) for r in refs} <= input_refs):
            continue
        accepted = []
        for ref in refs:
            page = pages.get((ref['asset_id'], ref['page']))
            review = (page or {}).get('review') or {}
            if not (page and not page.get('read_error') and page.get('status') == 'extracted'
                    and review.get('status') == 'extracted' and f['id'] in review.get('fact_ids', [])
                    and review.get('sha256') == page.get('sha256')
                    and f['source_hashes'][ref['asset_id']] == page.get('sha256')
                    and (not page.get('visual_required') or ref.get('method') == review.get('method') == 'visual')):
                break
            accepted.append(dict(asset_id=ref['asset_id'], page=ref['page'], locator=ref['locator'],
                method=ref['method'], sha256=page['sha256']))
        else:
            return dict(fact_id=f['id'], pointer=pointer, value_sha256=digest(value),
                source_refs=accepted, original_transfer_status='documented_registered',
                consumed_by='current zone-delineation input audit')
    return None


def _stair_prism_contained(doc, vertices, rooms):
    """Sufficient whole-volume proof; no thermal network or roof model change.

    The existing gable height is concave over XY, so the minimum over a cell
    occurs at one of its outline vertices. Using that minimum as a conservative
    cell ceiling also permits ordinary lower-floor stairs in a gabled building.
    """
    from . import roof_geometry
    ceilings = {}
    for r in rooms:
        top = r.elevation+r.height
        if roof_geometry.applies(doc.thermal_roof, r):
            top = min(top, min(roof_geometry.height(doc.thermal_roof, p, not r.roof_uncapped)
                for ring in [r.polygon, *r.holes] for p in ring))
        ceilings[r.id] = top
    xs, ys, zs = zip(*vertices)
    footprint = box(min(xs), min(ys), max(xs), max(ys))
    low, high = min(zs), max(zs)
    levels = sorted({low, high, *[v for r in rooms
        for v in (r.elevation, ceilings[r.id]) if low < v < high]})
    mids = [(a+b)/2 for a, b in zip(levels, levels[1:])]
    return bool(footprint.area > 1e-12 and high-low > 1e-7 and mids and all(
        unary_union([Polygon(r.polygon, r.holes) for r in rooms
            if r.elevation-1e-7 <= h <= ceilings[r.id]+1e-7]).buffer(1e-7).covers(footprint)
        for h in mids))


def evaluate(configuration, compiled, *, source_document=None):
    requests, binding, criteria, facts, stair_rows = [], [], [], [], []
    doc = source_document if isinstance(source_document, Document) else None
    case = compiled.get('actual')
    typed = isinstance(configuration, Assessment) and isinstance(case, Building)
    if not typed:
        binding.append('typed_actual_and_configuration_required')
    if doc is None:
        requests.append(_request('zoning_source_document_missing',
            'Dodejte aktuální podklady rozdělení místností, jejich účel a přiřazení k technickým soustavám.'))
    if doc is not None and typed:
        if compiled.get('source_document_identity') != document_identity(doc):
            binding.append('compiler_source_document_identity_mismatch')
        if compiled.get('configuration_sha256') != digest(configuration.model_dump(mode='json')):
            binding.append('compiler_configuration_identity_mismatch')
    cells, owners, geometry = {}, {}, compiled.get('geometry_audit', {})
    if doc is not None:
        try:
            from .energy_surfaces import spatial_cells
            rooms, owners = spatial_cells(doc)
            cells = {r.id: r for r in rooms}
            if len(cells) != len(rooms):
                binding.append('duplicate_source_room_identity')
        except (ValueError, KeyError, TypeError):
            binding.append('current_source_room_zone_ownership_invalid')
    if typed:
        zones = {z.id: z for z in case.zones}
        if set(configuration.zones) != set(zones) or set(owners.values()) != set(zones):
            binding.append('compiler_configuration_room_zone_identity_mismatch')
        if not (geometry.get('schema_valid') is True and
                (geometry.get('enclosure') or {}).get('closed') is True and
                set(geometry.get('space_map', {})) == set(zones)):
            binding.append('current_closed_compiler_zone_geometry_required')
        xml = compiled.get('geometry_xml')
        if not (isinstance(xml, str) and geometry.get('xml_sha256') == hashlib.sha256(xml.encode()).hexdigest()):
            binding.append('current_compiler_geometry_identity_mismatch')
        from .geometry import area
        raw_quantities = compiled.get('quantities', [])
        raw_geometry_quantities = geometry.get('zone_quantities', [])
        quantities = {q['zone_id']: q for q in raw_quantities}
        geometry_quantities = {q['zone_id']: q for q in raw_geometry_quantities}
        if (len(raw_quantities) != len(quantities) or set(quantities) != set(zones)
                or len(raw_geometry_quantities) != len(geometry_quantities)
                or set(geometry_quantities) != set(zones)):
            binding.append('complete_unique_compiler_zone_quantities_required')
        for ident, z in zones.items():
            source_area = math.fsum(area(r) for r in cells.values() if owners.get(r.id) == ident)
            if not (math.isclose(source_area, z.floor_area_m2, abs_tol=1e-7, rel_tol=1e-10)
                    and quantities.get(ident, {}).get('area_m2') == z.floor_area_m2
                    and geometry_quantities.get(ident, {}).get('internal_floor_area_m2') == z.floor_area_m2):
                binding.append('source_compiler_room_area_mismatch:' + ident)
    else:
        zones = {}

    selected = [(i, r) for i, r in enumerate((doc.penb or {}).get('inputs', []))
                if isinstance(r, dict) and r.get('key') == 'zones'] if doc else []
    payload = meta = None
    pointer = None
    input_refs = set()
    if len(selected) != 1:
        requests.append(_request('zoning_input_required',
            'Doplňte jediný vstup PENB zones s konkrétními místnostmi, profily, technickým řešením a inventářem schodišť.',
            expected_property=PROPERTY, expected_metadata_key='delineation'))
    else:
        index, entry = selected[0]
        pointer = f'/penb/inputs/{index}/value/delineation'
        try:
            from .penb import Input, binding as input_binding
            parsed = Input.model_validate(entry)
            meta = parsed.value
            if (doc.penb or {}).get('input_bindings', {}).get('zones') != input_binding(doc, entry):
                binding.append('current_public_zoning_input_binding_required')
            if parsed.status != 'documented':
                criteria.append('documented_zoning_input_required')
            input_refs = {(r.asset_id, r.page) for r in parsed.source_refs}
            payload = Delineation.model_validate(meta.get('delineation'))
        except (ValueError, AttributeError, TypeError):
            requests.append(_request('zoning_payload_required',
                'Doplňte úplná strukturovaná data místností a schodišť do zones.value.delineation.',
                target=pointer, expected_property=PROPERTY))
    if payload is not None and typed:
        assignments = meta.get('assignments', [])
        am = {r.get('zone_id'): r for r in assignments}
        if len(am) != len(assignments) or set(am) != set(zones):
            binding.append('zoning_assignment_zone_identity_mismatch')
        for zid, use in configuration.zones.items():
            expected = (use.profile_id, use.residential, not zones[zid].unconditioned) if zid in zones else None
            a = am.get(zid, {})
            if (a.get('profile_id'), a.get('residential'), a.get('conditioned')) != expected:
                binding.append('zoning_assignment_configuration_mismatch:' + zid)
        counts = Counter(r.room_id for r in payload.rooms)
        if set(counts) != set(cells) or any(n != 1 for n in counts.values()):
            criteria.append('source_rooms_must_be_covered_exactly_once')
            binding.append('source_room_coverage_binding_mismatch')
        groups = defaultdict(list)
        for r in payload.rooms:
            groups[r.zone_id].append(r)
            if owners.get(r.room_id) != r.zone_id:
                binding.append('room_zone_owner_mismatch:' + r.room_id)
            use = configuration.zones.get(r.zone_id)
            if use is None or r.zone_id not in zones:
                binding.append('room_current_compiler_zone_missing:' + r.room_id)
                continue
            if (r.profile_id, r.residential, r.conditioned) != (
                    use.profile_id, use.residential, not zones[r.zone_id].unconditioned):
                binding.append('room_use_configuration_mismatch:' + r.room_id)
            if r.services != service_snapshot(use):
                binding.append('room_services_configuration_mismatch:' + r.room_id)
            service = compiled.get('services', {}).get('zones', {}).get(r.zone_id, {})
            if (service.get('profile_id'), service.get('residential'),
                    service.get('mechanical_ventilation'), service.get('heat_recovery_efficiency')) != (
                    use.profile_id, use.residential, use.mechanical_ventilation, use.heat_recovery_efficiency):
                binding.append('compiler_service_configuration_mismatch:' + r.zone_id)
        for zid, members in groups.items():
            for field in ('profile_id', 'residential', 'conditioned', 'technical_solution_id'):
                if len({getattr(r, field) for r in members}) != 1:
                    criteria.append('heterogeneous_' + field + '_in_zone:' + zid)
            if len({digest(r.services.model_dump(mode='json')) for r in members}) != 1:
                criteria.append('heterogeneous_technical_services_in_zone:' + zid)

    report = None
    if payload is not None and doc is not None:
        try:
            report = source_data.assess(doc, include_inventory=True)
            if any(i.get('code') == 'source_model_context_stale' for i in report.get('issues', [])):
                binding.append('source_model_context_stale')
        except (ValueError, OSError, TypeError):
            binding.append('current_source_data_assessment_failed')
        required = []
        for i, r in enumerate(payload.rooms):
            required.append((f'{pointer}/rooms/{i}', r.model_dump(mode='json'), 'elements', [r.zone_id]))
        required.append((pointer+'/stair_inventory', payload.stair_inventory.model_dump(mode='json'), 'whole_building', []))
        for i, s in enumerate(payload.stairs):
            required.append((f'{pointer}/stairs/{i}', s.model_dump(mode='json'), 'elements',
                sorted({owners[rid] for rid in s.room_ids if rid in owners})))
        for target, value, scope, element_ids in required:
            fact = _fact(report or {}, pointer=target, value=value, scope=scope,
                element_ids=element_ids, input_refs=input_refs)
            if fact is None:
                requests.append(_request('current_documented_zoning_fact_required',
                    'Doložte tento konkrétní záznam současným zdrojem a posouzenou stránkou přes source_data.record.',
                    target=target, expected_property=PROPERTY, expected_unit=UNIT, element_ids=element_ids))
            else:
                facts.append(fact)

        parts = [p for p in (doc.building or {}).get('parts', []) if p.get('kind') == 'stair']
        by_part = {p.get('id'): p for p in parts}
        listed = [s.stair_part_id for s in payload.stairs]
        inv = payload.stair_inventory.stair_part_ids
        if (len(by_part) != len(parts) or set(inv) != set(by_part) or
                set(listed) != set(inv) or len(listed) != len(set(listed))):
            criteria.append('complete_actual_stair_geometry_inventory_required')
            binding.append('actual_stair_inventory_binding_mismatch')
        room_records = {r.room_id: r for r in payload.rooms}
        claimed = {rid for s in payload.stairs for rid in s.room_ids}
        stairwell_rooms = {r.room_id for r in payload.rooms if r.space_role == 'stairwell'}
        if claimed != stairwell_rooms:
            criteria.append('whole_stairwell_room_inventory_required')
        for s in payload.stairs:
            issues = []
            selected_rooms = [cells[rid] for rid in s.room_ids if rid in cells]
            if len(selected_rooms) != len(s.room_ids) or any(
                    rid not in room_records or room_records[rid].space_role != 'stairwell' for rid in s.room_ids):
                issues.append('source_stairwell_cells_required')
            conditions = {r.thermal_role for r in selected_rooms}
            if s.boundary in ('conditioned', 'separate_conditioned_zone') and conditions != {'conditioned'}:
                issues.append('whole_staircase_must_be_inside_conditioned_boundary')
            if s.boundary == 'unconditioned' and conditions != {'unconditioned'}:
                issues.append('whole_staircase_must_be_outside_conditioned_boundary')
            zids = {owners[r.id] for r in selected_rooms}
            if s.boundary == 'separate_conditioned_zone' and (len(zids) != 1 or
                    {r.room_id for r in payload.rooms if r.zone_id in zids} != set(s.room_ids)):
                issues.append('dedicated_staircase_zone_required')
            part = by_part.get(s.stair_part_id, {})
            vertices, faces = part.get('vertices', []), part.get('faces', [])
            valid_mesh = (bool(vertices) and bool(faces) and all(
                isinstance(p, (list, tuple)) and len(p) == 3 and all(
                    type(v) in (float, int) and math.isfinite(v) for v in p) for p in vertices)
                and all(isinstance(f, (list, tuple)) and len(f) >= 3 and all(
                    type(i) is int and 0 <= i < len(vertices) for i in f) for f in faces))
            if not valid_mesh:
                issues.append('actual_stair_mesh_required')
            else:
                # Conservative complete-volume proof: the entire mesh bounding
                # prism must fit the union of declared stairwell cells at every
                # vertical interval. Vertex-only checks miss gaps crossed by
                # a face. A nonrectangular mesh may therefore need more exact
                # source geometry; this audit never silently enlarges a room.
                try:
                    contained = _stair_prism_contained(doc, vertices, selected_rooms)
                except (KeyError, ValueError, TypeError):
                    issues.append('current_stairwell_roof_geometry_required')
                else:
                    if not contained:
                        issues.append('actual_stair_mesh_outside_declared_whole_cells')
            criteria.extend('stair:' + s.stair_part_id + ':' + issue for issue in issues)
            binding.extend('stair_data:' + s.stair_part_id + ':' + issue for issue in issues)
            stair_rows.append(dict(stair_part_id=s.stair_part_id, room_ids=s.room_ids,
                zone_ids=sorted(zids), boundary=s.boundary, current_geometry_binding_verified=not issues,
                reasons=issues))

    for code in list(dict.fromkeys(binding + criteria)):
        requests.append(_reason_request(code))
    data = bool(typed and doc is not None and payload is not None and not binding
                and not any(r['code'] == 'current_documented_zoning_fact_required' for r in requests))
    selected_criteria = bool(data and not criteria)
    result = dict(method=VERSION, scope=SCOPE,
        status='verified_building_input_for_selected_criteria' if selected_criteria else 'building_input_required',
        data_binding_verified=data, selected_zoning_criteria_verified=selected_criteria,
        source_room_count=len(cells), room_zone_ownership=owners,
        source_facts=facts, stairs=stair_rows,
        binding_reasons=list(dict.fromkeys(binding)), criteria_reasons=list(dict.fromkeys(criteria)),
        requests=requests, source_document_identity=document_identity(doc) if doc else None,
        configuration_sha256=digest(configuration.model_dump(mode='json')) if isinstance(configuration, Assessment) else None,
        actual_input_sha256=digest(case.model_dump(mode='json')) if isinstance(case, Building) else None,
        source=SOURCE, semantic_extraction_certified=False,
        actual_physical_realization_verified=False, all_iso52000_merging_verified=False,
        full_czech_penb_validated=False, can_issue=False)
    result['observation_sha256'] = digest(result)
    return result
