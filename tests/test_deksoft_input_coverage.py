"""Workflow coverage tests use explicit artificial specialist-kind sources."""
from copy import deepcopy

import pytest

from integrations.deksoft.contract import compile_plan
from integrations.deksoft.coverage import CATALOG, CoverageError, coverage_schema, evaluate_coverage


def fixture(section_ids=None, no_vzt=False, present=False):
    selected = list(CATALOG) if section_ids is None else section_ids
    if no_vzt:
        selected = [x for x in selected if x not in ['ventilation', 'moisture']]
    sources = [dict(id='review', kind='specialist', locator='Artificial specialist-kind source for this unit test only; no real credentials asserted.')]
    objects = [dict(section=sid, object_id='obj_' + sid) for sid in selected]
    fields, bindings = [], []
    for sid in selected:
        key = sid + '.test_value'
        fields.append(dict(key=key, value=1, unit='-', status='documented', source_ids=['review']))
        bindings.append(dict(key=key, section=sid, object_id='obj_' + sid, selector='#' + sid,
                             label='Synthetic ' + sid, control='number', source_unit='-', target_unit='-', required=True))
    if no_vzt:
        fields.append(dict(key='basic.vzt_present', value=present, unit='-', status='documented', source_ids=['review']))
        bindings.append(dict(key='basic.vzt_present', section='basic', object_id='obj_basic', selector='#vzt',
                             label='Synthetic VZT present', control='checkbox', source_unit='-', target_unit='-', required=True))
    prepared = dict(schema_version='deksoft-prepared/v1', case_id='synthetic-whole-test', target_case_id='test-copy',
                    assessed_state='proposed', source_refs=sources, fields=fields, objects=objects)
    registry = dict(schema_version='deksoft-bindings/v1', registry_version='test1', vendor_version='test-only',
                    form_version='test-form', form_evidence_id='synthetic-form', bindings=bindings)
    plan = compile_plan(prepared, registry)
    assert plan['status'] == 'prepared'
    capture = dict(schema_version='deksoft-readback/v1', plan_sha256=plan['plan_sha256'], target_case_id='test-copy',
                   vendor_version='test-only', form_version='test-form', registry_version='test1', current_stage='reopened',
                   observed_at='2026-10-28T12:03:00+00:00',
                   events=[dict(stage=stage, timestamp=f'2026-10-28T12:0{i}:00+00:00', evidence_id='synthetic-' + stage,
                                plan_sha256=plan['plan_sha256'], target_case_id='test-copy')
                           for i, stage in enumerate(['applied', 'saved', 'reopened'])],
                   fields=[{k: v for k, v in a.items() if k in ['key', 'section', 'object_id', 'selector', 'label', 'control', 'value', 'unit']}
                           for a in plan['expected_fields']], objects=objects, relations=[])
    sections = []
    for sid in (list(CATALOG) if section_ids is None else section_ids):
        absent = no_vzt and sid in ['ventilation', 'moisture']
        keys = ['basic.vzt_present'] if absent else [sid + '.test_value']
        if sid == 'basic' and no_vzt:
            keys.append('basic.vzt_present')
        section = dict(id=sid, applicability='not_applicable' if absent else 'applicable', source_ids=['review'],
                       reason='Explicit artificial applicability declaration for this test only.',
                       field_keys=keys, object_ids=[] if absent else ['obj_' + sid],
                       vendor_sections=['basic' if absent else sid], expected_counts=dict(fields=len(keys), objects=0 if absent else 1))
        if absent:
            section['absence'] = dict(field_key='basic.vzt_present', expected_value=False, meaning='absent')
        sections.append(section)
    manifest = dict(schema_version='deksoft-workflow-coverage/v1', requested_scope='whole_building',
                    case_id='synthetic-whole-test', target_case_id='test-copy', assessed_state='proposed',
                    plan_sha256=plan['plan_sha256'], source_sha256=plan['source_sha256'], specialist_source_ids=['review'], sections=sections,
                    receipts=[dict(section_id=s['id'], evidence_id='synthetic-section-' + s['id'],
                                   observed_at='2026-10-28T12:02:30+00:00', stage='reopened', case_id='synthetic-whole-test',
                                   target_case_id='test-copy', assessed_state='proposed', plan_sha256=plan['plan_sha256'],
                                   vendor_version='test-only', form_version='test-form', registry_version='test1',
                                   field_keys=s['field_keys'].copy(), object_ids=s['object_ids'].copy(),
                                   observed_counts=deepcopy(s['expected_counts']), inventory_complete=True) for s in sections])
    return manifest, prepared, plan, capture


def report(*args):
    return evaluate_coverage(*args)


def codes(result, sid=None):
    if sid:
        return {x['code'] for s in result['sections'] if s['id'] == sid for x in s['blockers']}
    return {x['code'] for x in result['global_blockers']}


def test_fully_consistent_declared_fixture_has_input_coverage_but_no_normative_or_issuance_claim():
    r = report(*fixture())
    assert r['input_coverage_complete'] is True
    assert r['complete_section_count'] == len(CATALOG)
    assert r['unique_claimed_fields'] == len(CATALOG)
    assert r['normative_parity_verified'] is False
    assert r['whole_penb_verified'] is False
    assert r['can_issue'] is False
    assert r['evidence_authenticity'] == 'caller_supplied_not_independently_authenticated'


def test_basic_only_pilot_never_passes_as_whole_building_even_when_seven_fields_were_read_back():
    m, p, plan, c = fixture(['basic'])
    m['requested_scope'] = 'pilot'
    r = report(m, p, plan, c)
    assert r['saved_readback_verification']['status'] == 'verified'
    assert r['input_coverage_complete'] is False
    assert r['complete_section_count'] == 1
    assert 'applicability.missing' in codes(r, 'heating_generation')
    assert 'applicability.missing' in codes(r, 'reference_building')
    assert 'scope.pilot' in codes(r)


def test_shared_absence_control_can_cover_ventilation_and_moisture_without_inflating_unique_counts():
    m, p, plan, c = fixture(no_vzt=True)
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is True
    assert r['shared_field_claims'] == {'basic.vzt_present': 3}
    assert r['unique_claimed_fields'] == len(p['fields']) == len(CATALOG) - 1
    assert r['unique_claimed_objects'] == len(CATALOG) - 2


def test_false_absence_claim_is_rejected_even_when_underlying_present_true_readback_matches_plan():
    args = fixture(no_vzt=True, present=True)
    r = report(*args)
    assert r['saved_readback_verification']['status'] == 'verified'
    assert r['input_coverage_complete'] is False
    assert 'absence.value' in codes(r, 'ventilation')
    assert 'absence.value' in codes(r, 'moisture')


@pytest.mark.parametrize('key,value', [('plan_sha256', 'f' * 64), ('source_sha256', 'f' * 64),
                                      ('assessed_state', 'existing'), ('target_case_id', 'other'), ('case_id', 'other')])
def test_manifest_freshness_is_bound_to_exact_case_state_and_plan(key, value):
    m, p, plan, c = fixture(); m[key] = value
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'binding.' + key in codes(r)


@pytest.mark.parametrize('edit,expected', [
    (lambda m: m['sections'][0]['expected_counts'].update(fields=2), 'counts.declared'),
    (lambda m: m['sections'][0]['field_keys'].append('unmapped.key'), 'mapping.missing'),
    (lambda m: m['sections'][0].update(source_ids=['not-a-source']), 'applicability.provenance'),
    (lambda m: m['receipts'][0].update(inventory_complete=False), 'receipt.partial'),
    (lambda m: m['receipts'][0]['observed_counts'].update(objects=0), 'receipt.counts'),
    (lambda m: m['receipts'][0].update(observed_at='2026-10-28T12:01:00+00:00'), 'receipt.time'),
    (lambda m: m['receipts'][0].update(assessed_state='existing'), 'receipt.binding'),
    (lambda m: m['receipts'][0].update(plan_sha256='a' * 64), 'receipt.binding'),
    (lambda m: m['receipts'][0].update(form_version='stale'), 'receipt.version'),
])
def test_wrong_counts_missing_map_and_stale_or_partial_section_receipts_block(edit, expected):
    m, p, plan, c = fixture(); edit(m)
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert expected in codes(r, 'basic')


def test_not_applicable_requires_explicit_proof_not_silence_or_zero_count():
    m, p, plan, c = fixture(no_vzt=True)
    v = next(x for x in m['sections'] if x['id'] == 'ventilation')
    v.pop('absence')
    r = report(m, p, plan, c)
    assert 'absence.proof' in codes(r, 'ventilation')


def test_plan_with_active_objects_cannot_be_declared_absent():
    m, p, plan, c = fixture()
    pv = next(x for x in m['sections'] if x['id'] == 'pv')
    pv['applicability'] = 'not_applicable'
    pv['absence'] = dict(field_key='pv.test_value', expected_value=False, meaning='absent')
    r = report(m, p, plan, c)
    assert 'absence.active_objects' in codes(r, 'pv')


def test_basic_object_cannot_be_relabelled_as_every_technical_domain():
    m, p, plan, c = fixture()
    s = next(x for x in m['sections'] if x['id'] == 'heating_generation')
    s.update(field_keys=['basic.test_value'], object_ids=['obj_basic'], vendor_sections=['basic'])
    receipt = next(x for x in m['receipts'] if x['section_id'] == 'heating_generation')
    receipt.update(field_keys=['basic.test_value'], object_ids=['obj_basic'])
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'object.domain' in codes(r, 'heating_generation')


def test_false_cached_verification_flag_does_not_override_raw_saved_values():
    m, p, plan, c = fixture()
    c['fields'][0]['value'] = '999'
    fake = dict(status='verified', plan_sha256=plan['plan_sha256'], target_case_id=p['target_case_id'], matched_fields=len(c['fields']))
    r = evaluate_coverage(m, p, plan, c, verification=fake)
    assert r['input_coverage_complete'] is False
    assert 'readback.unverified' in codes(r)
    assert 'verification.stale' in codes(r)


def test_receipt_removed_or_missing_sections_have_machine_readable_next_steps():
    m, p, plan, c = fixture()
    m['sections'] = [s for s in m['sections'] if s['id'] != 'battery']
    m['receipts'] = [s for s in m['receipts'] if s['section_id'] not in ['battery', 'lighting']]
    r = report(m, p, plan, c)
    battery = next(x for x in r['sections'] if x['id'] == 'battery')
    assert battery['blockers'][0]['next_step']['action'] == 'declare_applicability_and_sources'
    assert battery['next_steps'][0]['action'] == 'declare_applicability_and_sources'
    lighting = next(x for x in r['sections'] if x['id'] == 'lighting')
    assert lighting['blockers'][0]['next_step']['action'] == 'capture_section_after_reopen'


def test_schema_catalog_is_complete_and_unknown_manifest_fields_are_rejected():
    schema = coverage_schema()
    assert set(schema['required_section_ids']) == set(CATALOG)
    assert {'legal_scope', 'climate', 'reference_building', 'ground_boundaries', 'other_generation', 'conclusion'} <= set(CATALOG)
    m, p, plan, c = fixture()
    m['pretend_verified'] = True
    with pytest.raises(CoverageError):
        report(m, p, plan, c)


def test_absent_specialist_review_is_a_blocker_not_an_invented_source():
    m, p, plan, c = fixture()
    m['specialist_source_ids'] = []
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'reviewer.provenance' in codes(r)


def inventory_zero_fixture():
    """A system with no native absence control: only a separate DOM inventory."""
    m, p, plan, c = fixture([sid for sid in CATALOG if sid != 'pv'])
    m['sections'].append(dict(id='pv', applicability='not_applicable', source_ids=['review'],
                             reason='Artificial specialist review confirms no PV system in this unit test.',
                             field_keys=[], object_ids=[], vendor_sections=['pv'],
                             expected_counts=dict(fields=0, objects=0),
                             absence=dict(kind='inventory_zero', meaning='absent')))
    binding = {key: m[key] for key in ['case_id', 'target_case_id', 'assessed_state', 'plan_sha256']}
    versions = {key: plan[key] for key in ['vendor_version', 'form_version', 'registry_version']}
    m['receipts'].append(dict(section_id='pv', evidence_id='synthetic-pv-section-summary',
                             observed_at='2026-10-28T12:02:30+00:00', stage='reopened', **binding, **versions,
                             field_keys=[], object_ids=[], observed_counts=dict(fields=0, objects=0), inventory_complete=True,
                             inventory_evidence=dict(kind='dom_inventory', evidence_id='synthetic-dom-inventory-pv-list',
                                                     selector='[data-test="pv-system-list"]', label='Synthetic PV systems list',
                                                     observed_at='2026-10-28T12:02:15+00:00', **binding, **versions,
                                                     active_object_count=0, active_object_ids=[])))
    return m, p, plan, c


def test_explicit_inventory_zero_can_close_absent_system_without_fabricating_mapped_fields():
    m, p, plan, c = inventory_zero_fixture()
    assert not any(f['key'].startswith('pv.') for f in p['fields'])
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is True
    pv = next(x for x in r['sections'] if x['id'] == 'pv')
    assert pv['status'] == 'complete'
    assert pv['field_count'] == pv['object_count'] == 0
    assert r['unique_claimed_fields'] == len(CATALOG) - 1
    assert r['evidence_authenticity'] == 'caller_supplied_not_independently_authenticated'


def test_zero_alone_or_unreviewed_absence_is_insufficient():
    m, p, plan, c = inventory_zero_fixture()
    pv = next(x for x in m['sections'] if x['id'] == 'pv')
    pv.pop('absence')
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'absence.proof' in codes(r, 'pv')
    assert 'mapping.fields_required' in codes(r, 'pv')
    assert 'absence.inventory_unclaimed' in codes(r, 'pv')


def test_inventory_zero_still_needs_source_backed_specialist_applicability():
    m, p, plan, c = inventory_zero_fixture()
    next(x for x in m['sections'] if x['id'] == 'pv')['source_ids'] = ['nonexistent']
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'applicability.provenance' in codes(r, 'pv')


@pytest.mark.parametrize('edit,expected', [
    (lambda r: r.update(inventory_evidence=None), 'absence.inventory_missing'),
    (lambda r: r.update(inventory_complete=False), 'receipt.partial'),
    (lambda r: r['inventory_evidence'].update(active_object_count=1), 'absence.inventory_nonzero'),
    (lambda r: r['inventory_evidence'].update(active_object_ids=['leftover-PV']), 'absence.inventory_nonzero'),
    (lambda r: r['inventory_evidence'].update(plan_sha256='a' * 64), 'absence.inventory_binding'),
    (lambda r: r['inventory_evidence'].update(assessed_state='existing'), 'absence.inventory_binding'),
    (lambda r: r['inventory_evidence'].update(case_id='another-case'), 'absence.inventory_binding'),
    (lambda r: r['inventory_evidence'].update(target_case_id='another-target'), 'absence.inventory_binding'),
    (lambda r: r['inventory_evidence'].update(form_version='stale'), 'absence.inventory_version'),
    (lambda r: r['inventory_evidence'].update(vendor_version='stale'), 'absence.inventory_version'),
    (lambda r: r['inventory_evidence'].update(registry_version='stale'), 'absence.inventory_version'),
    (lambda r: r['inventory_evidence'].update(observed_at='2026-10-28T12:01:59+00:00'), 'absence.inventory_time'),
    (lambda r: r['inventory_evidence'].update(observed_at='2026-10-28T12:02:31+00:00'), 'absence.inventory_time'),
    (lambda r: r['inventory_evidence'].update(selector=' '), 'absence.inventory_locator'),
    (lambda r: r['inventory_evidence'].update(evidence_id=r['evidence_id']), 'absence.inventory_evidence'),
    (lambda r: r['inventory_evidence'].update(evidence_id='synthetic-reopened'), 'absence.inventory_evidence'),
    (lambda r: r.update(evidence_id=' '), 'receipt.evidence'),
    (lambda r: r['inventory_evidence'].update(evidence_id='  '), 'absence.inventory_evidence'),
])
def test_inventory_zero_requires_fresh_complete_distinct_observation(edit, expected):
    m, p, plan, c = inventory_zero_fixture()
    edit(next(x for x in m['receipts'] if x['section_id'] == 'pv'))
    result = report(m, p, plan, c)
    assert result['input_coverage_complete'] is False
    assert expected in codes(result, 'pv')


def test_leftover_active_captured_object_refutes_inventory_zero_even_if_plan_omits_it():
    m, p, plan, c = inventory_zero_fixture()
    c['objects'].append(dict(section='pv', object_id='actual-leftover-PV'))
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'absence.active_objects' in codes(r, 'pv')
    assert 'readback.unverified' in codes(r)


def test_core_section_cannot_be_skipped_with_an_inventory_zero_claim():
    m, p, plan, c = inventory_zero_fixture()
    core = next(x for x in m['sections'] if x['id'] == 'climate')
    core.update(applicability='not_applicable', field_keys=[], object_ids=[], expected_counts=dict(fields=0, objects=0),
                absence=dict(kind='inventory_zero', meaning='not_required'))
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'applicability.core' in codes(r, 'climate')


def test_empty_field_set_is_rejected_for_positive_coverage_and_legacy_control_absence():
    m, p, plan, c = inventory_zero_fixture()
    next(x for x in m['sections'] if x['id'] == 'basic')['field_keys'] = []
    r = report(m, p, plan, c)
    assert 'mapping.fields_required' in codes(r, 'basic')
    m, p, plan, c = fixture(no_vzt=True)
    next(x for x in m['sections'] if x['id'] == 'ventilation')['field_keys'] = []
    r = report(m, p, plan, c)
    assert 'mapping.fields_required' in codes(r, 'ventilation')


def test_inventory_zero_needs_a_substantive_reason_not_only_whitespace():
    m, p, plan, c = inventory_zero_fixture()
    next(x for x in m['sections'] if x['id'] == 'pv')['reason'] = '     '
    r = report(m, p, plan, c)
    assert r['input_coverage_complete'] is False
    assert 'applicability.reason' in codes(r, 'pv')
