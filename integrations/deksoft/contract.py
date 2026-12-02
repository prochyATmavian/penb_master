"""Prepared data -> explicit DEKSOFT UI plan -> caller-supplied saved readback.

This module performs no browser access, vendor-file decoding or EPB calculation.
The registry must be observed independently from the prepared building data.
An exact readback match is input-transfer evidence, never ČSN/vendor parity.
"""
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, ValidationError

Primitive = StrictStr | StrictBool | StrictInt | StrictFloat | None
STATUS = Literal['documented', 'assumed', 'not_applicable', 'missing', 'conflict']


class ContractError(ValueError):
    pass


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class SourceRef(Model):
    id: str = Field(min_length=1, max_length=200)
    locator: str = Field(min_length=3, max_length=4000)
    kind: Literal['document', 'specialist', 'extractor', 'norm', 'other']
    sha256: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


class ObjectRef(Model):
    section: str = Field(min_length=1, max_length=200)
    object_id: str = Field(min_length=1, max_length=200)


class Relation(Model):
    kind: str = Field(min_length=1, max_length=200)
    from_object_id: str = Field(min_length=1, max_length=200)
    to_object_id: str = Field(min_length=1, max_length=200)


class PreparedField(Model):
    key: str = Field(min_length=1, max_length=500)
    value: Primitive = None
    unit: str = Field(min_length=1, max_length=100)
    status: STATUS
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    note: str = Field(default='', max_length=4000)


class PreparedCase(Model):
    schema_version: Literal['deksoft-prepared/v1']
    case_id: str = Field(min_length=1, max_length=200)
    target_case_id: str = Field(min_length=1, max_length=300)
    assessed_state: Literal['existing', 'proposed']
    source_refs: list[SourceRef] = Field(min_length=1, max_length=1000)
    fields: list[PreparedField] = Field(min_length=1, max_length=20000)
    objects: list[ObjectRef] = Field(default_factory=list, max_length=10000)
    relations: list[Relation] = Field(default_factory=list, max_length=20000)
    required_methods: list[str] = Field(default_factory=list, max_length=1000)


class EnumOption(Model):
    source_value: Primitive
    vendor_value: str = Field(max_length=500)
    label: str = Field(min_length=1, max_length=1000)


class Binding(Model):
    key: str = Field(min_length=1, max_length=500)
    section: str = Field(min_length=1, max_length=200)
    object_id: str = Field(min_length=1, max_length=200)
    selector: str = Field(min_length=1, max_length=2000)
    label: str = Field(min_length=1, max_length=2000)
    control: Literal['text', 'number', 'select', 'checkbox']
    source_unit: str = Field(min_length=1, max_length=100)
    target_unit: str = Field(min_length=1, max_length=100)
    unit_label: str | None = Field(default=None, min_length=1, max_length=100)
    scale: float = 1.0
    offset: float = 0.0
    required: bool = False
    critical_method: bool = False
    options: list[EnumOption] = Field(default_factory=list, max_length=1000)
    absolute_tolerance: float = Field(default=0, ge=0)
    # Explicitly supplying this key authorizes a mapped neutral value, not an
    # inferred zero. An omitted key rejects not_applicable fields.
    not_applicable_value: Primitive = None


class BindingRegistry(Model):
    schema_version: Literal['deksoft-bindings/v1']
    registry_version: str = Field(min_length=1, max_length=100)
    vendor_version: str = Field(min_length=1, max_length=100)
    form_version: str = Field(min_length=1, max_length=100)
    form_evidence_id: str = Field(min_length=1, max_length=1000)
    bindings: list[Binding] = Field(min_length=1, max_length=20000)


class ReadField(Model):
    key: str
    section: str
    object_id: str
    selector: str
    label: str
    control: Literal['text', 'number', 'select', 'checkbox']
    value: Primitive
    unit: str
    choice_label: str | None = None
    observed_at: str | None = None
    raw_value: Primitive = None
    unit_check: Literal['binding_contract', 'visible_label'] = 'binding_contract'
    unit_label: str | None = None


class LifecycleEvent(Model):
    stage: Literal['applied', 'saved', 'reopened']
    timestamp: str
    evidence_id: str = Field(min_length=1, max_length=1000)
    plan_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    target_case_id: str


class Capture(Model):
    schema_version: Literal['deksoft-readback/v1']
    plan_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    target_case_id: str
    vendor_version: str
    form_version: str
    registry_version: str
    current_stage: Literal['prepared', 'applied', 'saved', 'reopened']
    observed_at: str
    events: list[LifecycleEvent] = Field(default_factory=list, max_length=100)
    fields: list[ReadField] = Field(default_factory=list, max_length=20000)
    objects: list[ObjectRef] = Field(default_factory=list, max_length=10000)
    relations: list[Relation] = Field(default_factory=list, max_length=20000)


def _validated(cls, value):
    try:
        return cls.model_validate(value)
    except ValidationError as exc:
        raise ContractError(str(exc)) from exc


def _hash(value):
    try:
        raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise ContractError('Contract must contain finite JSON data.') from exc
    return hashlib.sha256(raw.encode()).hexdigest()


def _duplicates(values):
    return sorted(k for k, count in Counter(values).items() if count > 1)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ContractError('A number cannot be a checkbox, null or object.')
    text = str(value).strip().replace(',', '.')
    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', text):
        raise ContractError('Ambiguous or non-finite numeric value; do not infer thousands separators.')
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ContractError('Invalid decimal value.') from exc
    if not number.is_finite():
        raise ContractError('Numeric value must be finite.')
    return number


def _same(a, b):
    # bool and 0/1 are not interchangeable enum values.
    return type(a) is type(b) and a == b


def compile_plan(prepared, bindings):
    """Return prepared/blocked plan; malformed/extra/non-finite JSON raises.

    Registry source values -> observed vendor options are explicit. Every
    provided input must be mapped; required bindings/methods must be supplied.
    The compiler never accesses the account or creates/changes the target case.
    """
    p = _validated(PreparedCase, prepared)
    r = _validated(BindingRegistry, bindings)
    issues = []
    def fail(code, key, message):
        issues.append(dict(code=code, key=key, message=message))
    for label, values in [('field', [x.key for x in p.fields]), ('binding', [x.key for x in r.bindings]),
                          ('source', [x.id for x in p.source_refs]), ('object', [x.object_id for x in p.objects])]:
        for key in _duplicates(values): fail('duplicate.' + label, key, 'Duplicate identifier is ambiguous.')
    targets = [(x.section, x.object_id, x.selector) for x in r.bindings]
    for target in _duplicates(targets): fail('duplicate.target', str(target), 'Two domain keys point to the same UI control.')
    source_ids = {x.id for x in p.source_refs}
    objects = {(x.section, x.object_id) for x in p.objects}
    object_ids = {x.object_id for x in p.objects}
    graph = [(x.kind, x.from_object_id, x.to_object_id) for x in p.relations]
    for rel in _duplicates(graph): fail('duplicate.relation', str(rel), 'Duplicate object relation.')
    for rel in p.relations:
        if not {rel.from_object_id, rel.to_object_id} <= object_ids:
            fail('relation.dangling', rel.kind, 'Relation references an undeclared object.')
    by_key = {x.key: x for x in r.bindings}
    supplied = {x.key: x for x in p.fields}
    for b in r.bindings:
        if (b.required or b.critical_method) and b.key not in supplied:
            fail('required.missing', b.key, 'Required vendor field or method choice has not been provided.')
        if b.control != 'number' and (b.scale != 1 or b.offset != 0):
            fail('binding.conversion', b.key, 'Only numerical controls may declare a unit conversion.')
        if b.control != 'number' and b.source_unit != b.target_unit:
            fail('binding.unit', b.key, 'Non-numeric controls cannot convert units.')
        if b.control == 'number' and b.scale == 0:
            fail('binding.conversion', b.key, 'Zero conversion factor discards the supplied value.')
        if b.control == 'number' and b.source_unit != b.target_unit and not {'scale', 'offset'} & b.model_fields_set:
            fail('binding.conversion', b.key, 'Different units require an explicitly reviewed conversion, not an implicit identity.')
        if b.control != 'number' and b.absolute_tolerance:
            fail('binding.tolerance', b.key, 'Only numerical controls can have a readback tolerance.')
        if b.control == 'select':
            if not b.options: fail('binding.options', b.key, 'Observed vendor select options must be declared.')
            if _duplicates([x.vendor_value for x in b.options]): fail('binding.options', b.key, 'Vendor option values are not unique.')
            raw = [(type(x.source_value).__name__, str(x.source_value)) for x in b.options]
            if _duplicates(raw): fail('binding.options', b.key, 'Canonical option values are not unique.')
        elif b.options:
            fail('binding.options', b.key, 'Enum options belong only to select controls.')
    for key in p.required_methods:
        b, f = by_key.get(key), supplied.get(key)
        if not b or not b.critical_method:
            fail('method.unmapped', key, 'A required method must have an explicit critical_method binding.')
        if not f or f.status not in ['documented', 'assumed'] or f.value is None or f.value == '':
            fail('method.missing', key, 'Important method choice has not been explicitly selected.')
    actions = []
    for f in p.fields:
        b = by_key.get(f.key)
        if b is None:
            fail('field.unmapped', f.key, 'Supplied domain field has no reviewed vendor mapping.')
            continue
        if f.status in ['missing', 'conflict']:
            fail('field.' + f.status, f.key, 'Missing or conflicting source data cannot be written.')
            continue
        if f.status in ['documented', 'assumed'] and f.value is None:
            fail('field.value', f.key, 'Documented or assumed value cannot be null; use an explicit absence choice or missing.')
            continue
        if not f.source_ids or not set(f.source_ids) <= source_ids:
            fail('field.provenance', f.key, 'Usable input must reference existing provenance.')
        if f.status in ['assumed', 'not_applicable'] and len(f.note.strip()) < 5:
            fail('field.justification', f.key, 'Assumption or absence requires an explicit reason.')
        if f.unit != b.source_unit:
            fail('field.unit', f.key, 'Source unit differs from the declared mapping unit.')
        if (b.section, b.object_id) not in objects:
            fail('field.object', f.key, 'Field target is not an explicitly declared section/object.')
        value, choice_label = f.value, None
        if f.status == 'not_applicable':
            if f.value is not None:
                fail('field.absence', f.key, 'Not-applicable source value must be null.')
            if b.critical_method or 'not_applicable_value' not in b.model_fields_set:
                fail('field.absence', f.key, 'Absent field needs a reviewed neutral vendor value; method choices cannot be skipped.')
                continue
            value = b.not_applicable_value
        try:
            if b.control == 'number':
                value = format(_number(value) * _number(b.scale) + _number(b.offset), 'f')
            elif b.control == 'text':
                if not isinstance(value, str): raise ContractError('Text controls require a string.')
            elif b.control == 'checkbox':
                if not isinstance(value, bool): raise ContractError('Checkbox controls require a boolean, not0/1.')
            else:
                options = [x for x in b.options if _same(x.source_value, value)]
                if len(options) != 1: raise ContractError('Value is not an explicitly mapped observed vendor option.')
                value, choice_label = options[0].vendor_value, options[0].label
            if b.critical_method and (f.status not in ['documented', 'assumed'] or value is None or str(value).strip() == ''):
                raise ContractError('Important method choice must be explicit.')
        except ContractError as exc:
            fail('field.value', f.key, str(exc))
            continue
        actions.append(dict(key=f.key, section=b.section, object_id=b.object_id, selector=b.selector,
            label=b.label, control=b.control, value=value, unit=b.target_unit,
            unit_label=b.unit_label,
            source_unit=f.unit, source_value=f.value, status=f.status,
            source_ids=list(f.source_ids), source_note=f.note, choice_label=choice_label,
            enum_options=[dict(value=x.vendor_value, label=x.label) for x in b.options],
            absolute_tolerance=b.absolute_tolerance))
    plan = dict(schema_version='deksoft-input-plan/v1', status='blocked' if issues else 'prepared', stage='prepared',
        case_id=p.case_id, target_case_id=p.target_case_id, assessed_state=p.assessed_state,
        vendor_version=r.vendor_version, form_version=r.form_version, registry_version=r.registry_version,
        source_sha256=_hash(p.model_dump(mode='json')), registry_sha256=_hash(r.model_dump(mode='json', exclude_unset=True)),
        form_evidence_id=r.form_evidence_id, source_refs=[x.model_dump(mode='json') for x in p.source_refs],
        actions=actions, expected_fields=actions.copy(),
        expected_objects=[x.model_dump(mode='json') for x in p.objects],
        expected_relations=[x.model_dump(mode='json') for x in p.relations],
        expected_counts=dict(objects=len(p.objects), relations=len(p.relations), fields=len(actions)),
        blockers=issues, can_issue=False, normative_parity_verified=False,
        scope='Prepared input transfer only; no browser action or calculation performed.')
    plan['plan_sha256'] = _hash(plan)
    return plan


def _timestamp(value):
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if d.tzinfo is None or d.utcoffset() is None: raise ValueError('Timezone required.')
        return d
    except (ValueError, TypeError) as exc:
        raise ContractError('Evidence timestamps must be timezone-aware ISO8601.') from exc


def compare_readback(plan, capture):
    """Compare full caller-supplied readback after recorded save and reopen.

    Passing proves consistency of the supplied evidence, not its authenticity;
    a caller must actually obtain receipts and captures from the vendor UI.
    """
    c = _validated(Capture, capture)
    issues = []
    def fail(code, key, message): issues.append(dict(code=code, key=key, message=message))
    plan_copy = dict(plan)
    digest = plan_copy.pop('plan_sha256', None)
    if digest != _hash(plan_copy): fail('plan.integrity', '', 'Plan changed after compilation.')
    if plan.get('schema_version') != 'deksoft-input-plan/v1' or plan.get('status') != 'prepared' or plan.get('blockers'):
        fail('plan.blocked', '', 'Only an unblocked prepared plan may be verified.')
    for key in ['plan_sha256', 'target_case_id', 'vendor_version', 'form_version', 'registry_version']:
        if getattr(c, key) != plan.get(key): fail('capture.binding', key, 'Capture belongs to a different plan, case or vendor form version.')
    stages = [x.stage for x in c.events]
    if stages != ['applied', 'saved', 'reopened']:
        fail('lifecycle.sequence', '', 'Expected distinct applied -> saved -> reopened evidence in that order.')
    if c.current_stage != 'reopened': fail('lifecycle.stage', c.current_stage, 'Current values were not captured after reopening.')
    if _duplicates([x.evidence_id for x in c.events]): fail('lifecycle.evidence', '', 'Stages must have distinct evidence receipts.')
    times = []
    try:
        observed = _timestamp(c.observed_at)
        for event in c.events:
            if event.plan_sha256 != digest or event.target_case_id != plan.get('target_case_id'):
                fail('lifecycle.binding', event.stage, 'Lifecycle evidence references a different plan or case.')
            times.append(_timestamp(event.timestamp))
        if times != sorted(times) or (times and observed < times[-1]):
            fail('lifecycle.time', '', 'Readback or lifecycle evidence predates save/reopen.')
        for field in c.fields:
            if field.observed_at is not None and (not times or _timestamp(field.observed_at) < times[-1] or _timestamp(field.observed_at) > observed):
                fail('capture.time', field.key, 'Field was not observed between reopen and the completed capture.')
    except ContractError as exc:
        fail('lifecycle.time', '', str(exc))
    expected = {x['key']: x for x in plan.get('expected_fields', [])}
    observed_fields = {x.key: x for x in c.fields}
    for key in _duplicates([x.key for x in c.fields]): fail('capture.duplicate', key, 'Duplicate readback is ambiguous.')
    if set(observed_fields) != set(expected):
        fail('capture.coverage', '', 'Readback must contain exactly all planned fields, without extras or omissions.')
    matched = 0
    for key in expected.keys() & observed_fields.keys():
        a, b = expected[key], observed_fields[key]
        before = len(issues)
        for field in ['section', 'object_id', 'selector', 'label', 'control', 'unit']:
            if a[field] != getattr(b, field): fail('field.binding', key, 'Saved field identity/control/unit differs: ' + field)
        if a['control'] == 'number':
            try:
                if abs(_number(a['value']) - _number(b.value)) > _number(a['absolute_tolerance']):
                    fail('field.value', key, 'Saved numeric value differs from the exact planned operand.')
            except ContractError as exc: fail('field.value', key, str(exc))
        elif not _same(a['value'], b.value): fail('field.value', key, 'Saved value differs from the planned value.')
        if a['control'] == 'select' and a['choice_label'] != b.choice_label:
            fail('field.option_label', key, 'Saved selected option label does not match the reviewed option.')
        if b.unit_check == 'visible_label' and (not a.get('unit_label') or b.unit_label != a['unit_label']):
            fail('field.unit_label', key, 'Observed unit label differs from or lacks an independently reviewed registry label.')
        if len(issues) == before: matched += 1
    for key, observed_items, fields in [
        ('objects', c.objects, ['section', 'object_id']),
        ('relations', c.relations, ['kind', 'from_object_id', 'to_object_id']),
    ]:
        want = Counter(tuple(x[k] for k in fields) for x in plan.get('expected_' + key, []))
        got = Counter(tuple(getattr(x, k) for k in fields) for x in observed_items)
        if want != got: fail('capture.' + key, '', 'Saved object counts or relationships differ from the plan.')
    stage = 'verified' if not issues else c.current_stage
    return dict(schema_version='deksoft-input-verification/v1', status='verified' if not issues else 'blocked', stage=stage,
        plan_sha256=digest, target_case_id=plan.get('target_case_id'),
        planned_fields=len(expected), matched_fields=matched, blockers=issues,
        expected_counts=plan.get('expected_counts'),
        captured_counts=dict(fields=len(c.fields), objects=len(c.objects), relations=len(c.relations)),
        independently_observed_units=bool(c.fields) and all(x.unit_check == 'visible_label' for x in c.fields),
        evidence_authenticity='caller_supplied_not_independently_authenticated',
        normative_parity_verified=False, can_issue=False,
        scope='Saved and reopened input readback comparison only; no EnergyPlus, ČSN calculation or PENB issuance.')
