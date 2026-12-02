"""Synthetic input-transfer contracts; no native DEKSOFT run or ČSN claim."""
import copy
import math

import pytest

from integrations.deksoft.contract import ContractError, compare_readback, compile_plan


def fixture():
    rows = [
        ('identity.name', 'SYNTHETIC TRANSFER TEST', '1', 'text', 'building', 'b1'),
        ('zones.z1.area', 80.0, 'm2', 'number', 'zones', 'z1'),
        ('heating.g1.efficiency', 0.95, '1', 'number', 'heating', 'g1'),
        ('calculation.method', 'synthetic_hourly', '1', 'select', 'building', 'b1'),
        ('zones.z1.cooling_installed', False, '1', 'checkbox', 'zones', 'z1'),
    ]
    prepared = dict(schema_version='deksoft-prepared/v1', case_id='synthetic-source',
        target_case_id='SYNTHETIC_NEW_COPY', assessed_state='proposed',
        source_refs=[dict(id='test', kind='document', locator='Synthetic fixture; not a real building.', sha256='a'*64)],
        fields=[dict(key=k, value=v, unit=u, status='documented', source_ids=['test']) for k,v,u,*_ in rows],
        objects=[dict(section='building', object_id='b1'), dict(section='zones', object_id='z1'), dict(section='heating', object_id='g1')],
        relations=[dict(kind='heats', from_object_id='g1', to_object_id='z1')],
        required_methods=['calculation.method'])
    bindings = dict(schema_version='deksoft-bindings/v1', registry_version='TEST-REGISTRY-1',
        vendor_version='SYNTHETIC-NOT-NATIVE', form_version='SYNTHETIC-FORM-1',
        form_evidence_id='Synthetic markup for unit tests only.', bindings=[])
    for index, (key, _, unit, control, section, object_id) in enumerate(rows):
        b = dict(key=key, section=section, object_id=object_id, selector=f'#synthetic-{index}',
                 label=f'Testovací pole{index}', control=control, source_unit=unit, target_unit=unit, required=True)
        if key.endswith('efficiency'):
            b.update(target_unit='%', scale=100)
        if key.endswith('method'):
            b.update(critical_method=True, options=[dict(source_value='synthetic_hourly', vendor_value='TEST-HOURLY-OBSERVED', label='TESTOVACÍ hodinová metoda')])
        bindings['bindings'].append(b)
    return prepared, bindings


def capture(plan):
    events = [dict(stage=s, timestamp=t, evidence_id='synthetic-'+s, plan_sha256=plan['plan_sha256'], target_case_id=plan['target_case_id']) for s,t in [
        ('applied', '2026-10-28T11:00:00+01:00'), ('saved', '2026-10-28T11:01:00+01:00'), ('reopened', '2026-10-28T11:02:00+01:00')]]
    fields = [{k: x[k] for k in ['key', 'section', 'object_id', 'selector', 'label', 'control', 'value', 'unit', 'choice_label']} for x in plan['expected_fields']]
    for x in fields:
        x.update(observed_at='2026-10-28T11:02:30+01:00', unit_check='binding_contract')
    return dict(schema_version='deksoft-readback/v1', plan_sha256=plan['plan_sha256'], target_case_id=plan['target_case_id'],
        vendor_version=plan['vendor_version'], form_version=plan['form_version'], registry_version=plan['registry_version'],
        current_stage='reopened', observed_at='2026-10-28T11:03:00+01:00', events=events, fields=fields,
        objects=copy.deepcopy(plan['expected_objects']), relations=copy.deepcopy(plan['expected_relations']))


def codes(result):
    return {x['code'] for x in result['blockers']}


def test_prepared_data_only_compiles_actions_and_verifies_saved_readback():
    p, b = fixture()
    originals = copy.deepcopy((p,b))
    plan = compile_plan(p,b)
    assert plan['status'] == 'prepared' and plan['stage'] == 'prepared'
    assert float(plan['actions'][2]['value']) == 95
    assert plan['actions'][3]['value'] == 'TEST-HOURLY-OBSERVED'
    assert plan['actions'][4]['value'] is False
    assert plan['expected_counts'] == dict(fields=5, objects=3, relations=1)
    assert (p,b) == originals
    result = compare_readback(plan, capture(plan))
    assert result['status'] == 'verified' and result['stage'] == 'verified'
    assert result['matched_fields'] == 5
    assert not result['normative_parity_verified'] and not result['can_issue']
    assert not result['independently_observed_units']
    assert result['evidence_authenticity'] == 'caller_supplied_not_independently_authenticated'


def test_localized_decimal_is_not_thousands_separator_guessing():
    p,b = fixture(); plan = compile_plan(p,b); c = capture(plan)
    c['fields'][1]['value'] = '80,000'
    assert compare_readback(plan,c)['status'] == 'verified'
    c['fields'][1]['value'] = '8 0,000'
    assert 'field.value' in codes(compare_readback(plan,c))


@pytest.mark.parametrize('status', ['missing', 'conflict'])
def test_missing_and_conflicting_data_block_instead_of_becoming_zero(status):
    p,b = fixture(); p['fields'][1].update(status=status,value=None)
    plan = compile_plan(p,b)
    assert plan['status'] == 'blocked' and 'field.'+status in codes(plan)
    assert 'zones.z1.area' not in [x['key'] for x in plan['actions']]


@pytest.mark.parametrize('value', [float('nan'), float('inf'), -float('inf')])
def test_non_finite_source_values_rejected_before_hashing(value):
    p,b = fixture(); p['fields'][1]['value'] = value
    with pytest.raises(ContractError): compile_plan(p,b)


@pytest.mark.parametrize('mutation,code', [
    ('unmapped', 'field.unmapped'), ('duplicate', 'duplicate.field'), ('missing_required', 'required.missing'),
    ('missing_method', 'method.missing'), ('wrong_unit', 'field.unit'), ('unknown_source', 'field.provenance'),
    ('missing_provenance', 'field.provenance'), ('unknown_option', 'field.value'), ('checkbox_number', 'field.value'),
    ('missing_object', 'field.object'), ('duplicate_object', 'duplicate.object'), ('dangling_relation', 'relation.dangling'),
    ('assumption_without_reason', 'field.justification'), ('documented_null', 'field.value'),
])
def test_source_and_mapping_failures_are_actionable(mutation,code):
    p,b = fixture()
    if mutation=='unmapped': p['fields'].append(dict(key='unknown',value=1,unit='1',status='documented',source_ids=['test']))
    elif mutation=='duplicate': p['fields'].append(copy.deepcopy(p['fields'][0]))
    elif mutation=='missing_required': p['fields'].pop(1)
    elif mutation=='missing_method': p['fields'].pop(3)
    elif mutation=='wrong_unit': p['fields'][1]['unit']='m3'
    elif mutation=='unknown_source': p['fields'][1]['source_ids']=['unknown']
    elif mutation=='missing_provenance': p['fields'][1]['source_ids']=[]
    elif mutation=='unknown_option': p['fields'][3]['value']='not_reviewed'
    elif mutation=='checkbox_number': p['fields'][4]['value']=0
    elif mutation=='missing_object': p['objects'].pop(1)
    elif mutation=='duplicate_object': p['objects'].append(copy.deepcopy(p['objects'][1]))
    elif mutation=='dangling_relation': p['relations'][0]['to_object_id']='does-not-exist'
    elif mutation=='assumption_without_reason': p['fields'][1]['status']='assumed'
    elif mutation=='documented_null': p['fields'][3]['value']=None
    result=compile_plan(p,b)
    assert result['status']=='blocked' and code in codes(result)


def test_absence_requires_reviewed_neutral_vendor_value_not_silent_omission():
    p,b = fixture()
    p['fields'][4].update(value=None,status='not_applicable',note='Synthetic cooling system is absent.')
    assert 'field.absence' in codes(compile_plan(p,b))
    b['bindings'][4]['not_applicable_value'] = False
    plan=compile_plan(p,b)
    assert plan['status']=='prepared' and plan['actions'][4]['value'] is False
    assert compare_readback(plan,capture(plan))['status']=='verified'


@pytest.mark.parametrize('mutation,code', [
    ('duplicate_key','duplicate.binding'), ('duplicate_target','duplicate.target'), ('missing_options','binding.options'),
    ('ambiguous_options','binding.options'), ('unreviewed_conversion','binding.conversion'), ('zero_scale','binding.conversion'),
    ('text_conversion','binding.conversion'), ('method_without_binding','method.unmapped'),
])
def test_registry_cannot_invent_or_ambiguously_map_vendor_controls(mutation,code):
    p,b=fixture()
    if mutation=='duplicate_key': b['bindings'].append(copy.deepcopy(b['bindings'][0]))
    elif mutation=='duplicate_target': b['bindings'][3]['selector']=b['bindings'][0]['selector']
    elif mutation=='missing_options': b['bindings'][3]['options']=[]
    elif mutation=='ambiguous_options': b['bindings'][3]['options'] *= 2
    elif mutation=='unreviewed_conversion': b['bindings'][2].pop('scale')
    elif mutation=='zero_scale': b['bindings'][2]['scale']=0
    elif mutation=='text_conversion': b['bindings'][0]['offset']=1
    elif mutation=='method_without_binding': b['bindings'][3]['critical_method']=False
    result=compile_plan(p,b)
    assert result['status']=='blocked' and code in codes(result)


def test_source_assumptions_are_visible_and_not_normative_approval():
    p,b=fixture(); p['fields'][2].update(status='assumed',note='Specialist selected this explicit scenario.')
    plan=compile_plan(p,b)
    assert plan['status']=='prepared'
    assert plan['actions'][2]['status']=='assumed' and plan['source_refs'][0]['id']=='test'
    assert plan['actions'][2]['source_note']=='Specialist selected this explicit scenario.'
    assert not plan['can_issue'] and not plan['normative_parity_verified']


@pytest.mark.parametrize('mutation,code', [
    ('wrong_case','capture.binding'), ('wrong_plan','capture.binding'), ('wrong_version','capture.binding'),
    ('missing_field','capture.coverage'), ('extra_field','capture.coverage'), ('duplicate_field','capture.duplicate'),
    ('wrong_value','field.value'), ('wrong_enum_label','field.option_label'), ('wrong_unit','field.binding'),
    ('wrong_selector','field.binding'), ('lost_object','capture.objects'), ('lost_relation','capture.relations'),
    ('wrong_relation','capture.relations'), ('duplicated_object','capture.objects'), ('unsaved','lifecycle.sequence'),
    ('not_reopened','lifecycle.stage'), ('reordered_events','lifecycle.sequence'), ('same_receipt','lifecycle.evidence'),
    ('stale_time','lifecycle.time'), ('stale_field_time','capture.time'), ('wrong_event_case','lifecycle.binding'),
])
def test_readback_catches_realistic_silent_transfer_and_persistence_failures(mutation,code):
    p,b=fixture(); plan=compile_plan(p,b); c=capture(plan)
    if mutation=='wrong_case': c['target_case_id']='another-native-project'
    elif mutation=='wrong_plan': c['plan_sha256']='0'*64
    elif mutation=='wrong_version': c['form_version']='changed-native-form'
    elif mutation=='missing_field': c['fields'].pop(1)
    elif mutation=='extra_field': c['fields'].append({**c['fields'][0],'key':'old_inherited_setting'})
    elif mutation=='duplicate_field': c['fields'].append(copy.deepcopy(c['fields'][0]))
    elif mutation=='wrong_value': c['fields'][2]['value']='0.95'
    elif mutation=='wrong_enum_label': c['fields'][3]['choice_label']='Jiná skutečná volba'
    elif mutation=='wrong_unit': c['fields'][2]['unit']='1'
    elif mutation=='wrong_selector': c['fields'][0]['selector']='#different'
    elif mutation=='lost_object': c['objects'].pop()
    elif mutation=='lost_relation': c['relations']=[]
    elif mutation=='wrong_relation': c['relations'][0]['to_object_id']='b1'
    elif mutation=='duplicated_object': c['objects'].append(copy.deepcopy(c['objects'][0]))
    elif mutation=='unsaved': c['events'].pop(1)
    elif mutation=='not_reopened': c['current_stage']='saved'
    elif mutation=='reordered_events': c['events'][0],c['events'][1]=c['events'][1],c['events'][0]
    elif mutation=='same_receipt': c['events'][2]['evidence_id']=c['events'][1]['evidence_id']
    elif mutation=='stale_time': c['observed_at']='2026-10-28T11:01:30+01:00'
    elif mutation=='stale_field_time': c['fields'][0]['observed_at']='2026-10-28T11:00:30+01:00'
    elif mutation=='wrong_event_case': c['events'][1]['target_case_id']='other'
    result=compare_readback(plan,c)
    assert result['status']=='blocked' and code in codes(result)
    assert result['stage']!='verified' and not result['normative_parity_verified']


def test_plan_changed_after_preview_cannot_be_relabelled_as_same_input():
    p,b=fixture(); plan=compile_plan(p,b); c=capture(plan)
    plan['expected_fields'][1]['value']='79'
    assert 'plan.integrity' in codes(compare_readback(plan,c))


def test_visible_unit_confirmation_is_separate_from_binding_declared_unit():
    p,b=fixture()
    for binding in b['bindings']:
        binding['unit_label']=binding['target_unit']
    plan=compile_plan(p,b); c=capture(plan)
    for row in c['fields']:
        row.update(unit_check='visible_label',unit_label=row['unit'])
    assert compare_readback(plan,c)['independently_observed_units']
    c['fields'][1]['unit_label']='m3'
    assert 'field.unit_label' in codes(compare_readback(plan,c))


def test_unreviewed_visible_unit_claim_cannot_become_independent_unit_acceptance():
    p,b=fixture(); plan=compile_plan(p,b); c=capture(plan)
    c['fields'][1].update(unit_check='visible_label',unit_label='m2')
    assert 'field.unit_label' in codes(compare_readback(plan,c))


def test_numeric_readback_tolerance_is_explicit_input_precision_only():
    p,b=fixture(); plan=compile_plan(p,b); c=capture(plan)
    c['fields'][1]['value']='80.0001'
    assert 'field.value' in codes(compare_readback(plan,c))
    b['bindings'][1]['absolute_tolerance']=0.0001
    plan=compile_plan(p,b); c=capture(plan); c['fields'][1]['value']='80.0001'
    result=compare_readback(plan,c)
    assert result['status']=='verified' and not result['normative_parity_verified']


def test_naive_timestamps_and_nan_readback_do_not_verify():
    p,b=fixture(); plan=compile_plan(p,b); c=capture(plan)
    c['observed_at']='2026-10-28T11:03:00'
    assert 'lifecycle.time' in codes(compare_readback(plan,c))
    c=capture(plan); c['fields'][1]['value']=math.nan
    with pytest.raises(ContractError): compare_readback(plan,c)
