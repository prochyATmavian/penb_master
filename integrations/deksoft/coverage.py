"""Whole-workflow input coverage, separate from field-transfer verification.

The gate checks supplied declarations against the prepared plan and saved,
reopened readback. It cannot authenticate a specialist, inspect a browser or
establish that a chosen value or calculation method complies with ČSN.
"""
from collections import Counter
from datetime import datetime
import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError

from .contract import PreparedCase, Capture, ContractError, compare_readback


# Precise aliases can prove absence. Broad family names are permitted only for
# positive coverage, since a boiler object does not prove a DHW tank exists.
_CATALOG = [
    ('basic', 'Základní identifikace a hodnocený stav', ['basic', 'building'], [], True),
    ('legal_scope', 'Účel, legislativa a výpočtový režim', ['legal_scope', 'legal'], ['basic', 'building'], True),
    ('climate', 'Volba normových klimadat', ['climate'], ['basic', 'building'], True),
    ('zones', 'Zóny a jejich geometrické veličiny', ['zones', 'zone'], [], True),
    ('usage_profiles', 'Profily užívání, teploty, zisky a přirozené větrání', ['usage_profiles', 'profiles'], ['zones', 'zone'], True),
    ('reference_building', 'Konvence a požadavky referenční budovy', ['reference_building', 'reference'], ['basic', 'building'], True),
    ('opaque_constructions', 'Neprůsvitné konstrukce a skladby', ['opaque_constructions', 'constructions', 'opaque'], [], True),
    ('windows_doors', 'Okna, světlíky a dveře', ['windows_doors', 'windows', 'openings', 'window_types'], ['constructions'], False),
    ('surfaces', 'Plochy, orientace a mezizónové vazby', ['surfaces', 'geometry'], [], True),
    ('shading', 'Stínění otvorů a překážky', ['shading'], ['surfaces', 'windows', 'openings'], False),
    ('thermal_bridges', 'Tepelné vazby', ['thermal_bridges', 'bridges'], ['surfaces', 'constructions'], True),
    ('ground_boundaries', 'Zemina, suterén a nevytápěné prostory', ['ground_boundaries', 'ground', 'unheated_spaces'], ['surfaces', 'zones'], False),
    ('energy_carriers', 'Energonositelé a jejich přiřazení', ['energy_carriers', 'carriers'], [], True),
    ('heating_generation', 'Zdroje vytápění', ['heating_generation', 'heating_sources'], ['heating'], False),
    ('heating_distribution', 'Rozvody a akumulace vytápění', ['heating_distribution'], ['heating'], False),
    ('heating_emission', 'Sdílení a regulace vytápění', ['heating_emission'], ['heating'], False),
    ('cooling', 'Chlazení a jeho soustavy', ['cooling'], [], False),
    ('ventilation', 'Mechanické větrání a VZT', ['ventilation', 'vzt'], [], False),
    ('moisture', 'Vlhkostní úprava vzduchu', ['moisture', 'humidification'], ['ventilation', 'vzt'], False),
    ('dhw_demand', 'Potřeba teplé vody', ['dhw_demand'], ['dhw', 'hot_water'], False),
    ('dhw_generation', 'Zdroje teplé vody', ['dhw_generation', 'dhw_sources'], ['dhw', 'hot_water', 'heating_sources'], False),
    ('dhw_distribution', 'Rozvody a cirkulace teplé vody', ['dhw_distribution'], ['dhw', 'hot_water'], False),
    ('dhw_storage', 'Zásobníky teplé vody', ['dhw_storage', 'thermal_storage'], ['dhw', 'hot_water'], False),
    ('lighting', 'Umělé osvětlení', ['lighting'], [], False),
    ('pv', 'Fotovoltaika', ['pv', 'photovoltaics'], ['renewables'], False),
    ('solar_thermal', 'Solární tepelná soustava', ['solar_thermal'], ['renewables'], False),
    ('battery', 'Bateriová akumulace', ['battery', 'batteries'], ['pv', 'renewables'], False),
    ('other_generation', 'Ostatní OZE, KVET a využití odpadního tepla', ['other_generation', 'chp', 'waste_heat'], ['renewables'], False),
    ('energy_export', 'Export energie', ['energy_export', 'export'], ['renewables'], False),
    ('energy_priorities', 'Přednost využití energie', ['energy_priorities', 'priorities'], ['renewables'], False),
    ('measures', 'Doporučená opatření a jejich scénáře', ['measures'], [], False),
    ('alternative_systems', 'Posouzení alternativních systémů', ['alternative_systems', 'alternatives'], [], False),
    ('conclusion', 'Závěr a vyhodnocení požadavků', ['conclusion'], ['basic', 'building'], True),
]
CATALOG = {x[0]: dict(id=x[0], label=x[1], object_sections=x[2], family_sections=x[3],
                     always_applicable=x[4]) for x in _CATALOG}


class CoverageError(ValueError):
    pass


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Counts(Model):
    fields: StrictInt = Field(ge=0)
    objects: StrictInt = Field(ge=0)


class Absence(Model):
    kind: Literal['control'] = 'control'
    field_key: StrictStr = Field(min_length=1)
    expected_value: StrictStr | StrictBool | None
    meaning: Literal['absent', 'not_required']


class InventoryZeroAbsence(Model):
    kind: Literal['inventory_zero']
    meaning: Literal['absent', 'not_required']


class Section(Model):
    id: StrictStr = Field(min_length=1)
    applicability: Literal['applicable', 'not_applicable']
    source_ids: list[StrictStr] = Field(min_length=1, max_length=100)
    reason: StrictStr = Field(min_length=5, max_length=4000)
    field_keys: list[StrictStr] = Field(max_length=20000)
    object_ids: list[StrictStr] = Field(default_factory=list, max_length=10000)
    vendor_sections: list[StrictStr] = Field(min_length=1, max_length=100)
    expected_counts: Counts
    absence: Absence | InventoryZeroAbsence | None = None


class InventoryEvidence(Model):
    """Caller-supplied observation of a complete, visible vendor object list."""
    kind: Literal['dom_inventory']
    evidence_id: StrictStr = Field(min_length=1, max_length=1000)
    selector: StrictStr = Field(min_length=1, max_length=2000)
    label: StrictStr = Field(min_length=1, max_length=2000)
    observed_at: StrictStr
    case_id: StrictStr
    target_case_id: StrictStr
    assessed_state: Literal['existing', 'proposed']
    plan_sha256: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    vendor_version: StrictStr
    form_version: StrictStr
    registry_version: StrictStr
    active_object_count: StrictInt = Field(ge=0)
    active_object_ids: list[StrictStr] = Field(max_length=10000)


class Receipt(Model):
    section_id: StrictStr
    evidence_id: StrictStr = Field(min_length=1, max_length=1000)
    observed_at: StrictStr
    stage: Literal['reopened']
    case_id: StrictStr
    target_case_id: StrictStr
    assessed_state: Literal['existing', 'proposed']
    plan_sha256: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    vendor_version: StrictStr
    form_version: StrictStr
    registry_version: StrictStr
    field_keys: list[StrictStr] = Field(max_length=20000)
    object_ids: list[StrictStr] = Field(max_length=10000)
    observed_counts: Counts
    inventory_complete: StrictBool
    inventory_evidence: InventoryEvidence | None = None


class Manifest(Model):
    schema_version: Literal['deksoft-workflow-coverage/v1']
    requested_scope: Literal['whole_building', 'pilot']
    case_id: StrictStr
    target_case_id: StrictStr
    assessed_state: Literal['existing', 'proposed']
    plan_sha256: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    source_sha256: StrictStr = Field(pattern=r'^[0-9a-f]{64}$')
    specialist_source_ids: list[StrictStr] = Field(max_length=100)
    sections: list[Section] = Field(max_length=100)
    receipts: list[Receipt] = Field(default_factory=list, max_length=100)


def coverage_schema():
    return dict(schema_version='deksoft-workflow-coverage-schema/v1',
                manifest_schema=Manifest.model_json_schema(), required_section_ids=list(CATALOG),
                catalog=list(CATALOG.values()),
                scope='Declared input coverage only; does not authenticate receipts or establish ČSN/PENB correctness.')


def _hash(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode()).hexdigest()


def _time(value):
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if d.tzinfo is None or d.utcoffset() is None:
            raise ValueError('timezone required')
        return d
    except (ValueError, TypeError, AttributeError) as exc:
        raise CoverageError('Evidence time must use timezone-aware ISO8601.') from exc


def _section_name(value):
    return re.sub(r'[\s./-]+', '_', value.strip().lower())


def _same(a, b):
    return type(a) is type(b) and a == b


def evaluate_coverage(manifest, prepared, plan, capture, verification=None):
    """Check all catalog sections against the exact prepared and reopened case.

    Recomputes compare_readback from raw evidence; a supplied verification flag
    cannot substitute for it. Shared controls are allowed and counted once.
    """
    try:
        m = Manifest.model_validate(manifest)
        p = PreparedCase.model_validate(prepared)
        c = Capture.model_validate(capture)
    except ValidationError as exc:
        raise CoverageError(str(exc)) from exc
    if not isinstance(plan, dict):
        raise CoverageError('plan must be a JSON object.')
    global_issues = []
    def issue(items, code, message, action, **detail):
        items.append(dict(code=code, message=message, next_step=dict(action=action, **detail)))
    expected_binding = dict(case_id=p.case_id, target_case_id=p.target_case_id,
                            assessed_state=p.assessed_state, plan_sha256=plan.get('plan_sha256'),
                            source_sha256=plan.get('source_sha256'))
    for key, expected in expected_binding.items():
        if getattr(m, key) != expected or key in ['case_id', 'target_case_id', 'assessed_state'] and plan.get(key) != expected:
            issue(global_issues, 'binding.' + key, 'Coverage belongs to a different prepared plan, case or state.',
                  'recompile_plan_and_repeat_saved_reopen_capture', key=key)
    if _hash(p.model_dump(mode='json')) != m.source_sha256:
        issue(global_issues, 'source.stale', 'Prepared inputs changed after the plan was compiled.', 'recompile_plan')
    sources = {x.id: x for x in p.source_refs}
    reviewers = set(m.specialist_source_ids)
    if not reviewers or len(reviewers) != len(m.specialist_source_ids) or any(x not in sources or sources[x].kind != 'specialist' for x in reviewers):
        issue(global_issues, 'reviewer.provenance', 'Applicability needs explicit specialist-kind source references.',
              'record_specialist_applicability_review')
    try:
        derived_verification = compare_readback(plan, capture)
    except (ContractError, TypeError, KeyError, ValueError) as exc:
        derived_verification = dict(status='blocked', blockers=[dict(code='readback.invalid', message=str(exc))])
    if derived_verification.get('status') != 'verified':
        issue(global_issues, 'readback.unverified', 'The full saved/reopened field readback has not passed.',
              'fix_saved_readback', blockers=derived_verification.get('blockers', []))
    if verification is not None:
        # An optional cached result must agree, but the recomputed result owns
        # the decision even when the caller supplies status=verified.
        if not isinstance(verification, dict) or any(verification.get(k) != derived_verification.get(k)
                for k in ['status', 'plan_sha256', 'target_case_id', 'matched_fields']):
            issue(global_issues, 'verification.stale', 'Supplied verification disagrees with recomputed raw readback.',
                  'recompute_saved_readback_verification')
    for label, values in [('section', [x.id for x in m.sections]), ('receipt', [x.section_id for x in m.receipts])]:
        duplicates = [x for x, n in Counter(values).items() if n > 1]
        if duplicates:
            issue(global_issues, label + '.duplicate', 'Duplicate declarations or receipts are ambiguous.',
                  'remove_duplicate_claims', ids=duplicates)
    declared = {x.id: x for x in m.sections}
    receipts = {x.section_id: x for x in m.receipts}
    extra = (declared.keys() | receipts.keys()) - CATALOG.keys()
    if extra:
        issue(global_issues, 'section.unknown', 'Unknown section cannot substitute for a required domain.',
              'use_catalog_sections', ids=sorted(extra))
    fields = {x.key: x for x in p.fields}
    actions = {x['key']: x for x in plan.get('expected_fields', [])}
    planned_objects = {x['object_id']: x for x in plan.get('expected_objects', [])}
    observed_fields = {x.key for x in c.fields}
    observed_objects = {x.object_id for x in c.objects}
    observed_object_sections = {x.object_id: x.section for x in c.objects}
    try:
        reopen = next(_time(x.timestamp) for x in c.events if x.stage == 'reopened')
        final_capture = _time(c.observed_at)
    except (CoverageError, StopIteration):
        reopen = final_capture = None
    reports = []
    all_claimed_fields, all_claimed_objects = set(), set()
    field_claims = Counter()
    for sid, catalog in CATALOG.items():
        errors = []
        section = declared.get(sid)
        if section is None:
            issue(errors, 'applicability.missing', 'Section applicability has not been reviewed.',
                  'declare_applicability_and_sources', section_id=sid)
            reports.append(dict(id=sid, label=catalog['label'], applicability='unreviewed', status='blocked',
                                field_count=0, object_count=0, blockers=errors))
            continue
        keys, objects = set(section.field_keys), set(section.object_ids)
        inventory_zero = isinstance(section.absence, InventoryZeroAbsence)
        if not keys and not (section.applicability == 'not_applicable' and inventory_zero):
            issue(errors, 'mapping.fields_required', 'Only reviewed not-applicable inventory-zero sections may omit mapped fields.',
                  'prepare_section_fields_or_explicit_inventory_zero', section_id=sid)
        all_claimed_fields.update(keys); all_claimed_objects.update(objects)
        field_claims.update(keys)
        if len(keys) != len(section.field_keys) or len(objects) != len(section.object_ids):
            issue(errors, 'claim.duplicate', 'A section repeats a field or object identifier.', 'deduplicate_section_inventory')
        if not set(section.source_ids) <= sources.keys() or not set(section.source_ids) & reviewers:
            issue(errors, 'applicability.provenance', 'The section must cite known sources including its specialist review.',
                  'record_specialist_applicability_review', section_id=sid)
        if len(section.reason.strip()) < 5:
            issue(errors, 'applicability.reason', 'An applicability reason cannot be blank or only whitespace.',
                  'record_explicit_applicability_reason', section_id=sid)
        if catalog['always_applicable'] and section.applicability != 'applicable':
            issue(errors, 'applicability.core', 'This core building section cannot be skipped.', 'prepare_core_section', section_id=sid)
        if section.expected_counts.fields != len(keys) or section.expected_counts.objects != len(objects):
            issue(errors, 'counts.declared', 'Declared counts do not match unique field/object identifiers.', 'correct_section_counts')
        missing_prepared = keys - fields.keys()
        missing_mapped = keys - actions.keys()
        if missing_prepared:
            issue(errors, 'input.missing', 'Claimed fields are absent from prepared inputs.', 'prepare_fields', field_keys=sorted(missing_prepared))
        if missing_mapped:
            issue(errors, 'mapping.missing', 'Claimed fields lack a mapped plan action.', 'review_vendor_mapping', field_keys=sorted(missing_mapped))
        allowed_forms = {_section_name(x) for x in section.vendor_sections}
        for key in keys & actions.keys():
            if _section_name(actions[key]['section']) not in allowed_forms:
                issue(errors, 'mapping.section', 'The field does not belong to a declared vendor form.', 'review_vendor_mapping', field_key=key)
        if not objects <= planned_objects.keys():
            issue(errors, 'object.missing', 'Claimed active objects are absent from the prepared plan.',
                  'prepare_section_objects', object_ids=sorted(objects - planned_objects.keys()))
        precise = {_section_name(x) for x in catalog['object_sections']}
        positive_aliases = precise | {_section_name(x) for x in catalog['family_sections']}
        if section.applicability == 'applicable':
            if section.absence is not None:
                issue(errors, 'applicability.contradiction', 'An applicable section cannot carry an absence claim.', 'resolve_section_applicability')
            if not objects:
                issue(errors, 'object.required', 'Positive coverage needs active domain objects, not only a basic pilot field.',
                      'prepare_section_objects', section_id=sid)
            for oid in objects & planned_objects.keys():
                if _section_name(planned_objects[oid]['section']) not in positive_aliases:
                    issue(errors, 'object.domain', 'A basic or unrelated object cannot prove this domain is covered.',
                          'review_object_domain', object_id=oid, section_id=sid)
                if not any(actions[key]['object_id'] == oid for key in keys & actions.keys()):
                    issue(errors, 'object.fields', 'Active objects need mapped fields of their own, not only another form control.',
                          'prepare_object_fields', object_id=oid, section_id=sid)
        else:
            absence = section.absence
            if objects:
                issue(errors, 'absence.objects', 'A not-applicable system cannot claim active objects.', 'resolve_section_applicability')
            active = [oid for oid, obj in planned_objects.items() if _section_name(obj['section']) in precise]
            active_captured = [oid for oid, sec in observed_object_sections.items() if _section_name(sec) in precise]
            if active or active_captured:
                issue(errors, 'absence.active_objects', 'The plan or reopened capture contains active objects in the supposedly absent domain.',
                      'resolve_section_applicability', planned_object_ids=active, captured_object_ids=active_captured)
            if inventory_zero:
                # This path deliberately has no fabricated "no PV" checkbox.
                # The separate post-reopen DOM inventory must establish zero.
                pass
            elif absence is None or absence.field_key not in keys:
                issue(errors, 'absence.proof', 'Zero objects or a missing section is not proof of absence.',
                      'record_explicit_mapped_absence_choice', section_id=sid)
            else:
                value = absence.expected_value
                absent_value = value is None or value is False or isinstance(value, str) and value.strip().lower() in {
                    'none', 'absent', 'not_applicable', 'disabled', 'no', 'not_installed', 'ne', 'není', 'bez'}
                f = fields.get(absence.field_key)
                if not absent_value or f is None or not _same(f.value, value) or f.status not in ['documented', 'assumed', 'not_applicable']:
                    issue(errors, 'absence.value', 'The explicit absence choice conflicts with the prepared source value.',
                          'resolve_absence_choice', field_key=absence.field_key)
                if f is not None and value is None and f.status != 'not_applicable':
                    issue(errors, 'absence.null', 'A null value alone does not declare a system absent.', 'record_explicit_mapped_absence_choice')
        receipt = receipts.get(sid)
        if receipt is None:
            issue(errors, 'receipt.missing', 'No section receipt was captured after save and reopen.',
                  'capture_section_after_reopen', section_id=sid)
        else:
            if not receipt.evidence_id.strip():
                issue(errors, 'receipt.evidence', 'A section evidence identifier cannot be blank or only whitespace.',
                      'record_section_evidence_identifier', section_id=sid)
            for key in ['case_id', 'target_case_id', 'assessed_state', 'plan_sha256']:
                if getattr(receipt, key) != getattr(m, key):
                    issue(errors, 'receipt.binding', 'Receipt belongs to a different plan/case/state.',
                          'repeat_section_capture_after_reopen', key=key)
            for key in ['vendor_version', 'form_version', 'registry_version']:
                if getattr(receipt, key) != plan.get(key):
                    issue(errors, 'receipt.version', 'Receipt was captured against a different vendor form version.',
                          'repeat_section_capture_after_reopen', key=key)
            if set(receipt.field_keys) != keys or set(receipt.object_ids) != objects or len(receipt.field_keys) != len(keys) or len(receipt.object_ids) != len(objects):
                issue(errors, 'receipt.inventory', 'Section receipt does not contain exactly the declared inventory.', 'repeat_section_inventory')
            if receipt.observed_counts.fields != len(keys) or receipt.observed_counts.objects != len(objects):
                issue(errors, 'receipt.counts', 'Observed counts disagree with unique section inventory.', 'repeat_section_inventory')
            if not keys <= observed_fields or not objects <= observed_objects:
                issue(errors, 'receipt.unobserved', 'Section claims fields or objects absent from raw reopened readback.', 'repeat_section_capture_after_reopen')
            if not receipt.inventory_complete:
                issue(errors, 'receipt.partial', 'A partial inventory cannot close an entire section.', 'complete_section_inventory')
            try:
                observed = _time(receipt.observed_at)
                if reopen is None or observed < reopen or observed > final_capture:
                    raise CoverageError('Section receipt is not within the post-reopen capture interval.')
            except CoverageError as exc:
                issue(errors, 'receipt.time', str(exc), 'repeat_section_capture_after_reopen')
            if inventory_zero:
                inv = receipt.inventory_evidence
                if inv is None:
                    issue(errors, 'absence.inventory_missing', 'Zero counts need a distinct complete DOM inventory observation after reopening.',
                          'capture_complete_dom_inventory_after_reopen', section_id=sid)
                else:
                    if not inv.evidence_id.strip() or inv.evidence_id == receipt.evidence_id or inv.evidence_id in {x.evidence_id for x in c.events}:
                        issue(errors, 'absence.inventory_evidence', 'Inventory evidence must be distinct from summary and lifecycle receipts.',
                              'capture_distinct_dom_inventory_evidence', section_id=sid)
                    if not inv.selector.strip() or not inv.label.strip():
                        issue(errors, 'absence.inventory_locator', 'Inventory proof must identify the observed DOM list and its visible label.',
                              'record_observed_inventory_locator', section_id=sid)
                    for key in ['case_id', 'target_case_id', 'assessed_state', 'plan_sha256']:
                        if getattr(inv, key) != getattr(m, key):
                            issue(errors, 'absence.inventory_binding', 'Inventory belongs to a different plan, case or state.',
                                  'repeat_dom_inventory_after_reopen', key=key)
                    for key in ['vendor_version', 'form_version', 'registry_version']:
                        if getattr(inv, key) != plan.get(key):
                            issue(errors, 'absence.inventory_version', 'Inventory belongs to a different vendor form or mapping version.',
                                  'repeat_dom_inventory_after_reopen', key=key)
                    if inv.active_object_count != 0 or inv.active_object_ids or receipt.observed_counts.objects != 0:
                        issue(errors, 'absence.inventory_nonzero', 'The observed inventory does not contain exactly zero active objects.',
                              'resolve_section_applicability', section_id=sid)
                    try:
                        inventory_time = _time(inv.observed_at)
                        if reopen is None or inventory_time < reopen or inventory_time > _time(receipt.observed_at) or inventory_time > final_capture:
                            raise CoverageError('Inventory was not observed after reopen and before the completed section capture.')
                    except CoverageError as exc:
                        issue(errors, 'absence.inventory_time', str(exc), 'repeat_dom_inventory_after_reopen')
            elif receipt.inventory_evidence is not None:
                issue(errors, 'absence.inventory_unclaimed', 'A DOM inventory proof needs an explicit inventory-zero applicability declaration.',
                      'review_inventory_zero_applicability', section_id=sid)
        reports.append(dict(id=sid, label=catalog['label'], applicability=section.applicability,
                            status='complete' if not errors and not global_issues else 'blocked',
                            field_count=len(keys), object_count=len(objects), blockers=errors))
    if all_claimed_fields != actions.keys():
        issue(global_issues, 'coverage.field_inventory', 'Workflow declarations must account for exactly every mapped field.',
              'reconcile_workflow_field_inventory', unclaimed=sorted(actions.keys() - all_claimed_fields),
              unplanned=sorted(all_claimed_fields - actions.keys()))
    if all_claimed_objects != planned_objects.keys():
        issue(global_issues, 'coverage.object_inventory', 'Workflow declarations must account for exactly every active planned object.',
              'reconcile_workflow_object_inventory', unclaimed=sorted(planned_objects.keys() - all_claimed_objects),
              unplanned=sorted(all_claimed_objects - planned_objects.keys()))
    if m.requested_scope != 'whole_building':
        issue(global_issues, 'scope.pilot', 'A pilot receipt does not establish whole-building input coverage.',
              'complete_whole_building_sections_before_scope_escalation')
    for section in reports:
        section['next_steps'] = [x['next_step'] for x in section['blockers']]
        if section['status'] == 'blocked' and not section['next_steps']:
            section['next_steps'] = [x['next_step'] for x in global_issues]
    complete = not global_issues and all(x['status'] == 'complete' for x in reports)
    return dict(schema_version='deksoft-workflow-coverage-result/v1',
                status='verified_declared_coverage' if complete else 'blocked',
                input_coverage_complete=complete, requested_scope=m.requested_scope,
                case_id=m.case_id, target_case_id=m.target_case_id, assessed_state=m.assessed_state,
                plan_sha256=m.plan_sha256, source_sha256=m.source_sha256,
                sections=reports, global_blockers=global_issues,
                required_section_count=len(CATALOG), complete_section_count=sum(x['status'] == 'complete' for x in reports),
                unique_claimed_fields=len(all_claimed_fields), unique_claimed_objects=len(all_claimed_objects),
                shared_field_claims={key: n for key, n in field_claims.items() if n > 1},
                saved_readback_verification=derived_verification,
                evidence_authenticity='caller_supplied_not_independently_authenticated',
                normative_parity_verified=False, whole_penb_verified=False, can_issue=False,
                scope='Declared workflow inventory plus saved/reopened input consistency only; no ČSN calculation or PENB issuance.')
