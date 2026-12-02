"""Source-original report view; no thermal/service calculation or gate waiver.

Only the existing-sale/no-active-system reporting route is admitted here.
The original calculated rows and their diagnostic scope remain untouched.
"""
from copy import deepcopy
import hashlib
import json

METHOD = 'existing-sale-source-original-services-report-view-v1'
APPLIED_STAGE = 'actually_applied_coupled_actual_input'


def _native(value):
    """Order, numeric types and all fields are significant at this boundary."""
    def check(item):
        if isinstance(item, dict):
            if any(type(k) is not str for k in item):
                raise ValueError('Report source mappings require string keys.')
            for v in item.values():
                check(v)
        elif isinstance(item, list):
            for v in item:
                check(v)
        elif item is not None and type(item) not in (str, int, float, bool):
            raise ValueError('Report source contains an unsupported native value.')
    check(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _canonical(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False,
        sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _source_bytes(doc):
    """Read original asset bytes directly, independently of inventory caches."""
    from pathlib import Path
    from backend import source_data, store
    hashes={}
    for aid,asset in source_data.assets(doc).items():
        base=(store.DATA/'evidence'/doc.id/aid).resolve()
        path=(base/asset['filename']).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError('An original source asset is missing or escapes its evidence folder.')
        actual=hashlib.sha256(path.read_bytes()).hexdigest()
        if actual!=asset['sha256']:
            raise ValueError('Original source asset bytes differ from their current source SHA.')
        hashes[aid]=actual
    return hashes


def prepare(doc, cfg, compiled, calculated, original_services):
    """Return a fresh source view plus applied-gain and method-report audits.

    A known annotation is accepted only as an exact reproduction of the
    unchanged source-ledger builder. Unknown changes never disappear here.
    No saved method PASS authorizes the new report: active_scope.report is
    called on the verified source view and the same existing case objects.
    """
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    from backend.epb_building import Building
    from backend import (source_data, penb_project_adapter,
        penb_useful_area_binding, penb_gain_attribution, penb_active_scope)

    if not isinstance(doc, Document) or not isinstance(cfg, Assessment):
        raise ValueError('Current typed source document and configuration are required.')
    if cfg.requirement_route is None or cfg.requirement_route.purpose != 'existing_sale_or_rent':
        raise ValueError('Report-source view is bounded to the existing-sale route.')
    if compiled.get('pipeline_active_systems') is not None:
        raise ValueError('Report-source view does not admit active-system compositions.')
    if not isinstance(compiled.get('actual'), Building):
        raise ValueError('Current typed original actual input is required.')
    if not source_data.assess(doc)['ready']:
        raise ValueError('Source Facts, page reviews or original asset bytes are not current.')

    source_native=doc.model_dump_json()
    source_hashes=_source_bytes(doc)
    cfg_sha = _canonical(cfg.model_dump(mode='json'))
    if compiled.get('configuration_sha256') != cfg_sha or calculated.get('configuration_sha256') != cfg_sha:
        raise ValueError('Current report configuration differs from the original calculation binding.')
    identity = penb_useful_area_binding.document_identity(doc)
    if _canonical(compiled.get('source_document_identity')) != _canonical(identity):
        raise ValueError('Current source document identity differs from the compiled origin.')
    doc_copy = deepcopy(doc)
    cfg_copy = deepcopy(cfg)
    fresh = penb_project_adapter.compile_project(doc_copy, cfg_copy)
    actual_native = compiled['actual'].model_dump_json()
    if actual_native != fresh['actual'].model_dump_json():
        raise ValueError('Original actual operand differs from the fresh current source compilation.')
    if _canonical(fresh.get('source_document_identity')) != _canonical(identity):
        raise ValueError('Fresh compiler source identity differs from the current document.')
    original_native = _native(original_services)
    if original_native != _native(fresh['services']):
        raise ValueError('Original services differ in value, order or type from the fresh current source.')
    if calculated.get('services_input_sha256') != _canonical(original_services):
        raise ValueError('Original service input SHA differs from the calculation origin.')
    ports = calculated.get('document_operands') or {}
    if (ports.get('configuration_sha256') != cfg_sha
            or ports.get('services_input_sha256') != _canonical(original_services)):
        raise ValueError('Document service operands belong to another configuration or service input.')

    actual_case = (calculated.get('cases') or {}).get('actual') or {}
    physical = actual_case.get('physical_input')
    if not isinstance(physical, Building):
        raise ValueError('Current coupled actual physical input is required.')
    if actual_case.get('thermal', {}).get('input_sha256') != _sha(physical.model_dump_json()):
        raise ValueError('Coupled actual thermal result differs from its native physical input.')
    # Reproduce exactly the two annotations made by the original producer.
    ledger = penb_gain_attribution.build_source_ledger(compiled['actual'], physical,
        deepcopy(original_services), deepcopy(actual_case.get('applied_recoveries_kwh') or {}))
    if ledger.get('complete') is not True:
        raise ValueError('The current applied-gain source ledger is incomplete.')
    expected = deepcopy(original_services)
    if set(ledger['zones']) != set(expected.get('zones') or {}):
        raise ValueError('Applied-gain source ledger zone inventory differs from the original services.')
    for zid, row in ledger['zones'].items():
        expected['zones'][zid]['hourly_gain_sources_w'] = deepcopy(row['sources_w'])
        expected['zones'][zid]['gain_sources_stage'] = APPLIED_STAGE
    observed_native = _native(compiled['services'])
    if observed_native != _native(expected):
        raise ValueError('Observed services differ from the exact two reproduced applied-gain annotations.')

    view = deepcopy(compiled)
    view['services'] = deepcopy(original_services)
    cases = deepcopy(calculated['cases'])
    report = penb_active_scope.report(cfg_copy, view, system_cases=cases,
        reference_capacity_acceptance=deepcopy(calculated.get('reference_capacity_acceptance_by_purpose') or {}),
        source_document=doc_copy)
    if doc.model_dump_json()!=source_native or _source_bytes(doc)!=source_hashes:
        raise ValueError('The current source document or original asset bytes changed during report preparation.')
    if _canonical(cfg.model_dump(mode='json'))!=cfg_sha or _native(original_services)!=original_native:
        raise ValueError('Original configuration or services changed during report preparation.')
    return dict(compiled=view, applied_source_ledger=ledger, report_scope=report,
        original_diagnostic_scope=deepcopy(calculated.get('verification_scope')),
        proof=dict(method=METHOD, source_document_native_sha256=_sha(doc.model_dump_json()),
            source_document_identity=identity, original_source_asset_sha256=source_hashes, configuration_sha256=cfg_sha,
            original_actual_native_sha256=_sha(actual_native),
            coupled_actual_native_sha256=_sha(physical.model_dump_json()),
            original_services_native_sha256=_sha(original_native),
            original_services_canonical_sha256=_canonical(original_services),
            observed_annotated_services_native_sha256=_sha(observed_native),
            expected_annotated_services_native_sha256=_sha(_native(expected)),
            applied_source_ledger_sha256=_canonical(ledger),
            source_bytes_and_current_compile_checked=True,
            permitted_annotation_fields=['hourly_gain_sources_w', 'gain_sources_stage'],
            original_diagnostic_scope_preserved=True,
            numeric_cases_recomputed=False, annual_solver_calls=0,
            calculation_methods_accepted=False, whole_PENB_accepted=False, can_issue=False))
