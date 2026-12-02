"""Fresh server-observed external energy-reference-area (EVP) binding.

EVP is an explicit outer-dimension input and is never inferred from Ause. A
registered PENB input becomes consumed only in this narrow, checked compiler
context. No client acceptance flag, vendor result, test or artifact is read.
"""
from copy import deepcopy
import math

from .models import Document
from .geometry import area, thermal_rooms
from .penb_useful_area_binding import digest, document_identity

VERSION = 'external-energy-reference-area-binding-1'
PROPERTY = 'external_energy_reference_area_m2'
SCOPE = 'one_conditioned_zone_explicit_source_bound_external_EVP'


def _positive(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _same(a, b):
    return _positive(a) and _positive(b) and a == b


def _source_fact(report, pointer, value, input_refs, ledger):
    pages = {(p['asset_id'], p['page']): p for p in report.get('pages', [])}
    stored_facts = {f['id']: f for f in ledger.get('facts', [])}
    stored_pages = {(p['asset_id'], p['page']): p for p in ledger.get('pages', [])}
    for fact in report.get('facts', []):
        stored = stored_facts.get(fact.get('id'))
        if not stored or any(fact.get(key) != value for key, value in stored.items()):
            continue
        if not (fact.get('property') == PROPERTY and fact.get('unit') == 'm2'
                and fact.get('scope') == 'whole_building' and fact.get('element_ids') == []
                and fact.get('targets') == [pointer] and _same(fact.get('value'), value)
                and fact.get('status') == 'documented' and fact.get('disposition') == 'use'
                and fact.get('transfer_status') == 'documented_registered'):
            continue
        target = fact.get('actual_targets', [])
        if not (len(target) == 1 and target[0].get('path') == pointer
                and target[0].get('matches') is True
                and _same(target[0].get('current_value'), value)
                and _same(target[0].get('effective_value'), value)):
            continue
        refs = fact.get('source_refs', [])
        if (not refs or set(fact.get('source_hashes', {})) != {r['asset_id'] for r in refs}
                or {(r['asset_id'], r['page']) for r in refs} != input_refs):
            continue
        accepted = []
        for ref in refs:
            page = pages.get((ref['asset_id'], ref['page']))
            review = (page or {}).get('review') or {}
            if not (page and not page.get('read_error') and page.get('status') == 'extracted'
                    and review.get('status') == 'extracted'
                    and fact['id'] in review.get('fact_ids', [])
                    and review.get('sha256') == page.get('sha256')
                    and review == stored_pages.get((ref['asset_id'], ref['page']))
                    and fact['source_hashes'][ref['asset_id']] == page.get('sha256')
                    and (not page.get('visual_required') or
                         ref.get('method') == review.get('method') == 'visual')):
                break
            accepted.append(dict(asset_id=ref['asset_id'], page=ref['page'],
                locator=ref['locator'], method=ref['method'], sha256=page['sha256']))
        else:
            return dict(fact_id=fact['id'], property=PROPERTY, pointer=pointer,
                value_m2=value, source_refs=accepted,
                original_transfer_status='documented_registered',
                compiler_consumed_by_model=True,
                consumed_operand='compiled.energy_reference_area_m2 and configuration.document_data.zone_reference_areas_m2')
    return None


def _assemble(source_document, compiled, configuration, report=None, source_error=None):
    from .epb_building import Building
    from .penb_assessment_models import Assessment
    from .penb import Input
    doc = source_document if isinstance(source_document, Document) else None
    actual = compiled.get('actual')
    cfg = configuration if isinstance(configuration, Assessment) else None
    reasons = []; binding_reasons = []
    identity = document_identity(doc) if doc is not None else None
    bound = bool(identity and compiled.get('source_document_identity') == identity)
    geometry = compiled.get('geometry_audit') or {}
    model = isinstance(actual, Building) and cfg is not None
    zone_id = None; ause = None
    if not model:
        binding_reasons.append('typed_actual_and_configuration_required')
    else:
        if len(actual.zones) != 1:
            binding_reasons.append('exactly_one_conditioned_zone_required')
        else:
            z = actual.zones[0]; zone_id = z.id; ause = z.floor_area_m2
            use = cfg.zones.get(zone_id)
            if (set(cfg.zones) != {zone_id} or use is None or z.unconditioned
                    or not (z.heating_capacity_w > 0 or z.cooling_capacity_w > 0)
                    or not (use.heating_enabled or use.cooling_enabled)):
                binding_reasons.append('conditioned_zone_configuration_mismatch')
            quantities = [q for q in compiled.get('quantities', []) if q.get('zone_id') == zone_id]
            zones = [q for q in geometry.get('zone_quantities', []) if q.get('zone_id') == zone_id]
            if not (len(quantities) == len(zones) == 1 and _positive(ause)
                    and quantities[0].get('area_m2') == ause
                    and zones[0].get('internal_floor_area_m2') == ause
                    and geometry.get('schema_valid') is True
                    and (geometry.get('enclosure') or {}).get('closed') is True
                    and isinstance(geometry.get('xml_sha256'), str)
                    and len(geometry['xml_sha256']) == 64
                    and zone_id in (geometry.get('space_map') or {})):
                binding_reasons.append('valid_closed_compiler_geometry_required')
            if doc is not None:
                rooms = list(thermal_rooms(doc))
                if (len(rooms) != 1 or rooms[0].id != zone_id
                        or rooms[0].thermal_role != 'conditioned' or area(rooms[0]) != ause
                        or (doc.zoning or {}).get('composite_zones')):
                    binding_reasons.append('source_geometry_zone_binding_mismatch')
    if not bound:
        binding_reasons.append('compiler_source_document_identity_missing_or_mismatch')
    cfg_area = cfg.energy_reference_area_m2 if cfg is not None else None
    compiled_area = compiled.get('energy_reference_area_m2')
    areas = cfg.document_data.zone_reference_areas_m2 if cfg and cfg.document_data else None
    if not (cfg is not None and cfg.document_data is not None and zone_id is not None
            and isinstance(areas, dict) and set(areas) == {zone_id}
            and _same(areas.get(zone_id), cfg_area) and _same(compiled_area, cfg_area)):
        binding_reasons.append('explicit_compiled_configuration_and_document_EVP_required')
    records = ((doc.penb or {}).get('inputs', []) if doc is not None else [])
    selected = [(i, row) for i, row in enumerate(records)
        if isinstance(row, dict) and row.get('key') == 'reference_area']
    pointer = None; meta = None; normalized = None
    if len(selected) != 1:
        reasons.append('exactly_one_source_reference_area_input_required')
    else:
        i, raw = selected[0]
        pointer = f'/penb/inputs/{i}/value/value_m2'
        try:
            normalized = Input.model_validate(raw)
            meta = normalized.value
            if (normalized.status not in ('documented', 'normative')
                    or not isinstance(meta, dict) or not _same(meta.get('value_m2'), cfg_area)
                    or not isinstance(meta.get('method'), str) or not meta['method'].strip()
                    or not normalized.source_refs):
                reasons.append('documented_or_normative_source_EVP_metadata_required')
            if isinstance(meta, dict) and 'calculation' in meta:
                calc = meta['calculation']
                if not isinstance(calc, dict) or ('energy_reference_area_m2' in calc
                        and not _same(calc['energy_reference_area_m2'], cfg_area)):
                    reasons.append('metadata_calculation_EVP_conflict')
        except (ValueError, TypeError):
            reasons.append('invalid_source_reference_area_record')
    facts = []
    if doc is None:
        reasons.append('source_document_not_supplied')
    elif source_error:
        reasons.append(source_error)
    elif report is None:
        reasons.append('fresh_source_inventory_required')
    elif any(x.get('code') == 'source_model_context_stale' for x in report.get('issues', [])):
        reasons.append('source_model_context_stale')
    elif not reasons and not binding_reasons and normalized is not None:
        fact = _source_fact(report, pointer, cfg_area,
            {(r.asset_id, r.page) for r in normalized.source_refs}, doc.source_data or {})
        if fact is None:
            reasons.append('current_documented_external_EVP_fact_missing_or_unreviewed')
        else:
            facts.append(fact)
    model = bool(model and not binding_reasons)
    verified = bool(model and not reasons and len(facts) == 1)
    result = dict(method=VERSION, scope=SCOPE,
        status='verified_component_for_declared_scope' if verified else 'input_context_missing',
        energy_reference_area_verified=verified,
        energy_reference_area_source_verified=verified,
        model_compiler_binding_verified=model,
        compiler_source_document_identity_verified=bound,
        source_document_identity=identity,
        configuration_sha256=digest(cfg.model_dump(mode='json')) if cfg is not None else None,
        actual_physical_input_sha256=digest(actual.model_dump(mode='json')) if isinstance(actual, Building) else None,
        zone_id=zone_id, useful_internal_area_m2=ause,
        energy_reference_area_m2=compiled_area,
        configured_energy_reference_area_m2=cfg_area,
        zone_external_reference_areas_m2=deepcopy(areas),
        geometry_xml_sha256=geometry.get('xml_sha256'),
        EVP_may_differ_from_Ause=True,
        reference_area_never_inferred_from_useful_area=True,
        source_facts=facts, binding_reasons=binding_reasons, reasons=reasons,
        source_inventory_observed=report is not None,
        source_witness=deepcopy(report), source_inventory_error=source_error,
        semantic_extraction_certified=False, global_input_completeness_accepted=False,
        full_czech_penb_validated=False, can_issue=False)
    result['observation_sha256'] = digest(result)
    return result


def observe(source_document, compiled, configuration):
    """Authenticate current registered file/page/target context on the server."""
    from .epb_building import Building
    if isinstance(compiled.get('actual'), Building) and len(compiled['actual'].zones) > 1:
        from . import penb_reference_area_multizone
        return penb_reference_area_multizone.observe(source_document, compiled, configuration)
    report = None; error = None
    if isinstance(source_document, Document):
        from . import source_data
        try:
            full = source_data.assess(source_document, include_inventory=True)
            facts = [f for f in full['facts'] if f['property'] == PROPERTY]
            refs = {(r['asset_id'], r['page']) for f in facts for r in f['source_refs']}
            report = dict(facts=facts, pages=[{k: v for k, v in p.items()
                if k not in ('text', 'text_characters', 'images')}
                for p in full['pages'] if (p['asset_id'], p['page']) in refs],
                issues=[x for x in full['issues'] if x['code'] == 'source_model_context_stale'])
        except (OSError, ValueError, RuntimeError):
            error = 'current_source_inventory_unavailable'
    return _assemble(source_document, compiled, configuration, report, error)


def reproduce_recorded(recorded, source_document, compiled, configuration):
    """Recheck an already manifest-bound historical witness without file reads.

    This function is not a fresh source authentication, and is not a public
    approval endpoint. Callers must first verify their replay archive hashes.
    """
    if not isinstance(recorded, dict) or not isinstance(source_document, Document):
        raise ValueError('Recorded EVP witness and typed Document required.')
    from . import penb_reference_area_multizone
    if recorded.get('method') == penb_reference_area_multizone.VERSION:
        return penb_reference_area_multizone.reproduce_recorded(recorded, source_document, compiled, configuration)
    expected = dict(recorded)
    if expected.pop('observation_sha256', None) != digest(expected):
        raise ValueError('Recorded EVP observation digest differs.')
    if recorded.get('source_document_identity') != document_identity(source_document):
        raise ValueError('Recorded EVP source document differs.')
    reproduced = _assemble(source_document, compiled, configuration,
        recorded.get('source_witness'), recorded.get('source_inventory_error'))
    if reproduced != recorded:
        raise ValueError('Recorded EVP compiler/source binding cannot be reproduced.')
    return dict(status='historical_external_reference_area_witness_reproduced',
        observation_sha256=recorded['observation_sha256'], source_files_reread=False,
        no_new_source_authentication=True, external_certification=False)
