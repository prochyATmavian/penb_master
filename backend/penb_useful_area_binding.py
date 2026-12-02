"""Server-observed useful-area binding, separate from source interpretation.

No input approval boolean exists. This module observes current typed compiler
operands and reuses source_data's actual file/page/target reconciliation.
Room.origin/source_ids, scan registration and EVP are not useful-area proof.
"""
import hashlib
import json
import math
from copy import deepcopy

from .models import Document
from .geometry import area, thermal_rooms

VERSION = 'useful-internal-area-binding-1'
POLYGON_PROPERTY = 'useful_internal_floor_polygon'
HOLES_PROPERTY = 'useful_internal_floor_holes'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def document_identity(doc):
    """Exactly the typed storage representation used by compile_project."""
    normalized = type(doc).model_validate_json(doc.model_dump_json())
    return dict(project_id=normalized.id, revision=normalized.revision,
        canonical_document_sha256=digest(normalized.model_dump(mode='json')))


def _positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def _one(rows, zone_id):
    values = [r for r in rows if r.get('zone_id') == zone_id]
    return values[0] if len(values) == 1 else None


def _sourced_fact(report, *, zone_id, pointer, property_, value):
    """Accept only a current specific fact at its real consumed input pointer."""
    pages = {(p['asset_id'], p['page']): p for p in report.get('pages', [])}
    for fact in report.get('facts', []):
        if not (fact.get('property') == property_ and fact.get('unit') == 'm'
                and fact.get('scope') == 'elements' and fact.get('element_ids') == [zone_id]
                and fact.get('targets') == [pointer] and fact.get('value') == value
                and fact.get('status') == 'documented' and fact.get('disposition') == 'use'
                and fact.get('transfer_status') == 'documented_used'):
            continue
        targets = fact.get('actual_targets', [])
        if (len(targets) != 1 or targets[0].get('path') != pointer or
                not targets[0].get('matches') or not targets[0].get('consumed_by_model')):
            continue
        refs = fact.get('source_refs', [])
        if not refs or set(fact.get('source_hashes', {})) != {r['asset_id'] for r in refs}:
            continue
        accepted = []
        for ref in refs:
            page = pages.get((ref['asset_id'], ref['page']))
            review = (page or {}).get('review') or {}
            if not (page and not page.get('read_error') and page.get('status') == 'extracted'
                    and review.get('status') == 'extracted'
                    and fact['id'] in review.get('fact_ids', [])
                    and review.get('sha256') == page.get('sha256')
                    and fact['source_hashes'][ref['asset_id']] == page.get('sha256')
                    and (not page.get('visual_required') or
                         ref.get('method') == review.get('method') == 'visual')):
                break
            accepted.append(dict(asset_id=ref['asset_id'], page=ref['page'],
                locator=ref['locator'], method=ref['method'], sha256=page['sha256']))
        else:
            return dict(fact_id=fact['id'], property=property_, pointer=pointer,
                value_sha256=digest(value), source_refs=accepted)
    return None


def _assemble(source_document, compiled, report=None, source_error=None):
    """Observe model Ause even without sources; source acceptance is separate.

    An optional Document is an INTERNAL worker/replay snapshot, not a new API
    approval input. Saved booleans in compiled/input_review are never consumed.
    The current route needs two explicit source facts, including empty holes.
    Existing registered GLB/IFC/RoomPlan source IDs alone do not satisfy it.
    """
    from .epb_building import Building
    actual = compiled.get('actual')
    if not isinstance(actual, Building):
        return dict(method=VERSION, model_compiler_binding_verified=False,
            useful_internal_area_source_verified=False, zones=[],
            reasons=['typed_actual_compilation_missing'], semantic_extraction_certified=False)
    doc = source_document if isinstance(source_document, Document) else None
    rooms = list(thermal_rooms(doc)) if doc is not None else []
    container = 'thermal_zones' if doc is not None and doc.thermal_zones is not None else 'rooms'
    room_map = {r.id: (i, r) for i, r in enumerate(rooms)}
    geometry = compiled.get('geometry_audit') or {}
    compiler_identity = compiled.get('source_document_identity')
    document_bound = bool(doc is not None and compiler_identity == document_identity(doc))
    quantities = compiled.get('quantities') or []
    zone_quantities = geometry.get('zone_quantities') or []
    rows = []
    for z in actual.zones:
        problems = []
        q = _one(quantities, z.id)
        g = _one(zone_quantities, z.id)
        model = bool(_positive(z.floor_area_m2) and q and g
            and q.get('area_m2') == z.floor_area_m2
            and g.get('internal_floor_area_m2') == z.floor_area_m2
            and geometry.get('schema_valid') is True
            and (geometry.get('enclosure') or {}).get('closed') is True
            and isinstance(geometry.get('xml_sha256'), str)
            and len(geometry['xml_sha256']) == 64
            and z.id in (geometry.get('space_map') or {}))
        polygon = holes = polygon_sha = None
        i_room = room_map.get(z.id)
        if doc is not None:
            if not document_bound:
                model = False
                problems.append('compiler_source_document_identity_missing_or_mismatch')
            if i_room is None or set(room_map) != {v.id for v in actual.zones}:
                model = False
                problems.append('source_zone_identity_mismatch')
            else:
                _, room = i_room
                # JSON normalization matches source_data's stored input tree.
                raw = room.model_dump(mode='json')
                polygon, holes = raw['polygon'], raw['holes']
                polygon_sha = digest(dict(polygon=polygon, holes=holes))
                model = model and area(room) == z.floor_area_m2
                if (doc.zoning or {}).get('composite_zones'):
                    model = False
                    problems.append('composite_floor_area_not_in_this_binding')
        if not model:
            problems.append('model_compiler_useful_area_mismatch')
        facts = []
        sourced = False
        if doc is None:
            problems.append('source_document_not_supplied')
        elif source_error:
            problems.append(source_error)
        elif report is not None and i_room is not None and model:
            if any(x.get('code') == 'source_model_context_stale' for x in report.get('issues', [])):
                problems.append('source_model_context_stale')
            else:
                i, _ = i_room
                for prop, field, value in [(POLYGON_PROPERTY, 'polygon', polygon),
                        (HOLES_PROPERTY, 'holes', holes)]:
                    fact = _sourced_fact(report, zone_id=z.id,
                        pointer=f'/{container}/{i}/{field}', property_=prop, value=value)
                    if fact is not None:
                        facts.append(fact)
                    else:
                        problems.append('current_documented_geometry_fact_missing:' + field)
                sourced = len(facts) == 2
        rows.append(dict(zone_id=z.id, ause_m2=z.floor_area_m2,
            polygon_sha256=polygon_sha, polygon_target_container=container if doc else None,
            model_compiler_binding_verified=model,
            useful_internal_area_source_verified=sourced,
            source_facts=facts, reasons=problems))
    result = dict(method=VERSION,
        project_id=doc.id if doc else None, revision=doc.revision if doc else None,
        source_document_identity=document_identity(doc) if doc else None,
        compiler_source_document_identity_verified=document_bound,
        actual_physical_input_sha256=digest(actual.model_dump(mode='json')),
        geometry_xml_sha256=geometry.get('xml_sha256'),
        model_compiler_binding_verified=bool(rows) and all(r['model_compiler_binding_verified'] for r in rows),
        useful_internal_area_source_verified=bool(rows) and all(r['useful_internal_area_source_verified'] for r in rows),
        zones=rows, semantic_extraction_certified=False,
        source_route='current_source_data_internal_polygon_and_holes_facts',
        unsupported_automatic_routes=['room_origin_or_source_ids_only',
            'scan_registration_or_cached_reconstruction_flag', 'EVP_as_useful_area'],
        source_inventory_observed_at_compile=report is not None,
        source_witness=deepcopy(report),
        source_inventory_error=source_error,
        global_input_completeness_accepted=False, can_issue=False)
    result['observation_sha256'] = digest(result)
    return result


def observe(source_document, compiled):
    """Generate a NEW witness by actually reading current registered sources.

    Only the server compiler/worker calls this. There is no public witness or
    approval parameter; original source content is treated solely as data.
    The small witness retains reconciliation metadata, never source text.
    """
    report = None
    error = None
    if isinstance(source_document, Document):
        from . import source_data
        try:
            full = source_data.assess(source_document, include_inventory=True)
            facts = [f for f in full['facts'] if f['property'] in
                (POLYGON_PROPERTY, HOLES_PROPERTY)]
            refs = {(r['asset_id'], r['page']) for f in facts for r in f['source_refs']}
            report = dict(facts=facts, pages=[{k: v for k, v in p.items()
                if k not in ('text', 'text_characters', 'images')}
                for p in full['pages'] if (p['asset_id'], p['page']) in refs],
                issues=[x for x in full['issues'] if x['code'] == 'source_model_context_stale'])
        except (OSError, ValueError, RuntimeError):
            error = 'current_source_inventory_unavailable'
    return _assemble(source_document, compiled, report, error)


def model_observation(compiled):
    """Legacy call: arithmetic observation only, never source verification."""
    return _assemble(None, compiled)


def compiler_observation(source_document, compiled):
    """Use only a same-context witness generated by the server compiler.

    Recomputes its identities/predicates. No source file is opened here; a new
    compile is the only route to a new source observation.
    """
    recorded = compiled.get('useful_internal_area_binding')
    try:
        reproduce_recorded(recorded, source_document, compiled)
    except (ValueError, KeyError, TypeError):
        return _assemble(source_document, compiled,
            source_error='compiler_source_witness_missing_or_mismatch')
    return deepcopy(recorded)


def reproduce_recorded(recorded, source_document, compiled):
    """Reproduce a manifest-bound historical witness without opening sources.

    This is not NEW authentication. The existing replay manifest must first
    validate the bytes of project.json, compiled input and recorded witness.
    Hashes here bind their context, not an external signature/certification.
    Booleans are rederived from the recorded reconciliation, never copied.
    """
    if not isinstance(recorded, dict) or not isinstance(source_document, Document):
        raise ValueError('Recorded useful-area witness and typed project are required.')
    expected = dict(recorded)
    if expected.pop('observation_sha256', None) != digest(expected):
        raise ValueError('Recorded useful-area observation digest differs.')
    if recorded.get('source_document_identity') != document_identity(source_document):
        raise ValueError('Recorded useful-area source document differs.')
    reproduced = _assemble(source_document, compiled, recorded.get('source_witness'),
        recorded.get('source_inventory_error'))
    if reproduced != recorded:
        raise ValueError('Recorded useful-area model/source binding cannot be reproduced.')
    return dict(status='historical_source_binding_witness_reproduced',
        observation_sha256=recorded['observation_sha256'], source_files_reread=False,
        no_new_source_authentication=True, external_certification=False)
