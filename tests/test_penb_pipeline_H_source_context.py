"""Registered-source → temporary H document projection, with no solver.

Real source006 evidence and the ordinary preparer/compiler own input identity.
The document stub observes that identity only; completion/variant stubs always
remain unaccepted. None of these wiring tests claims a norm/annual PASS.
"""
import ast
from copy import deepcopy
from pathlib import Path
import zipfile

import pytest

from backend import penb_pipeline as pipeline, penb_active_systems as active
from backend import penb_chp_alternative as paired
from test_penb_chp_alternative_intake import (
    source006, prepared_context, original_intake_context, prepared)


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def source_wiring(prepared_context, monkeypatch):
    doc, body, source = prepared_context
    _, _, draft, selected, cfg, compiled = prepared(doc, body)
    compiled['pipeline_active_systems'] = selected.model_dump(mode='json')
    ident = next(iter(selected.alternative_chp))
    # No fabricated annual data: this is only the routing key that makes the
    # actual document call require freshly reselected registered source data.
    calculated = dict(chp_alternative_cases={ident: dict(wiring_only=True)},
        cases={}, document_operands=None)
    request = pipeline.Request(revision=draft.revision, legal_scope=body.legal_scope)
    protocol = dict(wiring_only='no document or numerical validity asserted')
    from backend import penb_completion, penb_pipeline_variant_review, penb_pipeline_document_inputs
    monkeypatch.setattr(penb_completion, 'evaluate', lambda *args, **kwargs:
        dict(blockers=[dict(id='isolated_completion_stub', scope='test', reason='No method approval in wiring unit.')],
             can_generate_complete_unsigned_penb=False))
    monkeypatch.setattr(penb_pipeline_variant_review, 'evaluate', lambda *args, **kwargs:
        dict(blockers=[dict(id='isolated_variant_stub', scope='test', reason='No package approval in wiring unit.')], verified=False))
    monkeypatch.setattr(penb_pipeline_document_inputs, 'verify', lambda *args, **kwargs:
        dict(verified=False, reasons=['No document operand approval in wiring unit.']))
    monkeypatch.setattr(pipeline, 'implementation', lambda: dict(sha256='f'*64))
    return dict(configuration=cfg, compiled=compiled, calculated=calculated,
        protocol=protocol, request=request, source_document=draft,
        selected=selected, source_path=source)


def call_evaluate(context, *, function=None):
    function = pipeline.evaluate if function is None else function
    return function(context['configuration'], context['compiled'], context['calculated'], context['protocol'],
        request=context['request'], source_document=context['source_document'])


def incomplete_content():
    return dict(fields_complete=False,
        missing_fields=[dict(field='isolated_wiring', reason='No complete document asserted.')],
        current_template_verified=False,
        template_blockers=[dict(path='isolated_wiring', reason='No template approval asserted.')])


def test_source_H_replay_is_shared_only_inside_one_pipeline_evaluation(source_wiring, monkeypatch):
    from backend import penb_completion, penb_document_contract, penb_h_study_document, penb_pipeline_variant_review

    context = source_wiring
    context['request'] = context['request'].model_copy(update={'alternative_study_id': 'wiring-only'})
    calls, consumed = [], []

    def fresh(calculated, configuration, *, source_document, expected_request):
        assert calculated is context['calculated'] and configuration is context['configuration']
        assert source_document is context['source_document'] and expected_request is context['request']
        receipt = object()
        calls.append(receipt)
        return receipt

    def consume(*args, _source_H_review, **kwargs):
        consumed.append(_source_H_review())
        return dict(blockers=[], can_generate_complete_unsigned_penb=False, verified=False)

    monkeypatch.setattr(penb_h_study_document, 'fresh', fresh)
    monkeypatch.setattr(penb_completion, 'evaluate', consume)
    monkeypatch.setattr(penb_pipeline_variant_review, 'evaluate', consume)
    def document(*args, _source_H_review):
        consumed.append(_source_H_review())
        return incomplete_content()

    monkeypatch.setattr(penb_document_contract, 'evaluate', document)
    for _ in range(2):
        assert not call_evaluate(context)['can_generate_complete_unsigned_penb']
    assert len(calls) == 2
    assert consumed == [calls[0]]*3 + [calls[1]]*3


def test_preview_renderer_reuses_only_the_current_pipeline_H_review(source_wiring, monkeypatch, tmp_path):
    from backend import penb_assessment_pdf, penb_document_contract, penb_h_study_document

    ctx = source_wiring
    request = ctx['request'].model_copy(update={'alternative_study_id': 'wiring-only'})
    proofs, rendered = [], []

    def fresh(*args, **kwargs):
        proof = object()
        proofs.append(proof)
        return proof

    def contract(*args, _source_H_review):
        rendered.append(_source_H_review())
        raise RuntimeError('Stop before rendering this wiring fixture.')

    monkeypatch.setattr(penb_h_study_document, 'fresh', fresh)
    monkeypatch.setattr(penb_document_contract, 'evaluate', contract)
    review = pipeline._source_H_review(ctx['calculated'], ctx['configuration'], request, ctx['source_document'])
    current = review()
    for shared in (review, None):
        with pytest.raises(RuntimeError, match='Stop before rendering'):
            penb_assessment_pdf.create_client_pdf(tmp_path/'penb.pdf', ctx['calculated'],
                configuration=ctx['configuration'], source_document=ctx['source_document'],
                pipeline_request=request, preview=True, _review_H=shared)
    assert len(proofs) == 2
    assert rendered == [current, proofs[1]]


def test_H_projection_uses_actual_registered_source_sha_and_does_not_mutate_calculated(source_wiring, monkeypatch):
    from backend import penb_document_contract
    c = source_wiring
    original = deepcopy(c['calculated'])
    expected_sha = active.digest(c['selected'].model_dump(mode='json'))
    seen = []
    def observe(result, configuration):
        actual = result['evidence_workflow']['active_systems_intake']['active_systems_sha256']
        assert actual == expected_sha
        assert c['request'].active_systems is None  # Genuine recorded-intake route.
        assert result['chp_alternative_cases'] == original['chp_alternative_cases']
        seen.append(actual)
        return incomplete_content()
    monkeypatch.setattr(penb_document_contract, 'evaluate', observe)
    result = call_evaluate(c)
    assert seen == [expected_sha]
    assert c['calculated'] == original and 'evidence_workflow' not in c['calculated']
    assert not result['can_generate_complete_unsigned_penb']


def test_H_projection_rejects_changed_registered_source_bytes_before_document_call(source_wiring, monkeypatch):
    from backend import penb_document_contract
    c = source_wiring; path = c['source_path']; original = path.read_bytes()
    snapshot = deepcopy(c['calculated'])
    monkeypatch.setattr(penb_document_contract, 'evaluate', lambda *args:
        pytest.fail('Mutated registered evidence reached the document projection.'))
    try:
        path.write_bytes(original+b'\nChanged source006 bytes are not registered.\n')
        with pytest.raises(ValueError, match='original file changed'):
            call_evaluate(c)
    finally:
        path.write_bytes(original)
    assert c['calculated'] == snapshot


def test_H_projection_rejects_changed_compiled_candidate_price_before_document_call(source_wiring, monkeypatch):
    from backend import penb_document_contract
    c = source_wiring; before = deepcopy(c['calculated'])
    changed = deepcopy(c['compiled']['pipeline_active_systems'])
    ident = next(iter(changed['alternative_chp']))
    changed['alternative_chp'][ident]['economics']['gas_lhv_czk_kwh'] += .01
    # Still fully typed: source/compiled equality, not schema validation,
    # must reject this change before the document can see an anchor.
    changed = active.ActiveSystems.model_validate(changed).model_dump(mode='json')
    c['compiled'] = dict(c['compiled'], pipeline_active_systems=changed)
    monkeypatch.setattr(penb_document_contract, 'evaluate', lambda *args:
        pytest.fail('A changed compiled candidate price reached the document projection.'))
    with pytest.raises(ValueError):
        call_evaluate(c)
    assert c['calculated'] == before


def test_H_projection_rejects_request_design_different_from_registered_source(source_wiring, monkeypatch):
    from backend import penb_document_contract
    c = source_wiring; original = deepcopy(c['calculated'])
    raw = c['selected'].model_dump(mode='json');ident = next(iter(raw['alternative_chp']))
    raw['alternative_chp'][ident]['economics']['electric_import_czk_kwh'] += .01
    c['request'] = c['request'].model_copy(update=dict(active_systems=active.ActiveSystems.model_validate(raw)))
    monkeypatch.setattr(penb_document_contract, 'evaluate', lambda *args:
        pytest.fail('A request-supplied design override reached the document projection.'))
    with pytest.raises(ValueError, match='differs from current source-owned intake'):
        call_evaluate(c)
    assert c['calculated'] == original


def test_no_H_projection_is_exactly_the_actual_frozen_V6_evaluate_projection(source_wiring, monkeypatch):
    """Old function observation only, never execution of old thermal math."""
    from backend import penb_document_contract
    archive = ROOT/'artifacts/penb-active-systems-2026-10-28/runtime006/frozen-engine001/engine.zip'
    with zipfile.ZipFile(archive) as stream:
        names = [n for n in stream.namelist() if n == 'backend/penb_pipeline.py' or n.endswith('/backend/penb_pipeline.py')]
        assert len(names) == 1
        source = stream.read(names[0]).decode()
    function = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'evaluate')
    namespace = dict(pipeline.__dict__)
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(archive)+'!'+names[0]+'#evaluate', 'exec'), namespace)
    frozen = namespace['evaluate']
    c = source_wiring
    c['calculated'] = dict(cases={}, document_operands=None,
        evidence_workflow=dict(existing_legacy_marker='preserve without new H source injection'))
    before = deepcopy(c['calculated']);seen=[]
    def observe(result, configuration):
        seen.append(deepcopy(result));return incomplete_content()
    monkeypatch.setattr(penb_document_contract, 'evaluate', observe)
    monkeypatch.setattr(active, 'selection', lambda *args:
        pytest.fail('No-H evaluation unexpectedly selected a new H source anchor.'))
    old = call_evaluate(c, function=frozen)
    new = call_evaluate(c)
    assert paired.digest(seen[0]) == paired.digest(seen[1])
    # The frozen V6 combined local XML validation and remote submission
    # into one TODO. The current contract intentionally separates them.
    assert old.pop('ENEX_schema_and_import') == 'TODO_deferred_by_user'
    assert new.pop('ENEX_schema_verification') == 'active_required'
    assert new.pop('ENEX_submission') == 'TODO_deferred_by_user'
    assert old == new
    assert c['calculated'] == before
    assert seen[1]['evidence_workflow'] == before['evidence_workflow']
    assert not new['can_generate_complete_unsigned_penb']


@pytest.mark.parametrize('solar_scope', ['recommended_case', 'studied_alternative', 'none'])
def test_H_solar_scope_preserves_normative_blocker_without_existing_solar(source_wiring, monkeypatch, solar_scope):
    from backend import penb_alternative_intake, penb_document_contract

    c = source_wiring
    c['calculated'] = dict(cases={}, document_operands=None)
    if solar_scope == 'recommended_case':
        c['calculated']['cases']['recommended_package'] = {'systems': {'solar_thermal': {}}}
    if solar_scope == 'studied_alternative':
        doc = c['source_document'].model_copy(deep=True)
        doc.penb[penb_alternative_intake.REGISTRY] = {'study': {'candidates': [
            {'design': {'provider_id': 'renewables_solar_thermal_v1'}}]}}
        c['source_document'] = doc
        c['request'] = c['request'].model_copy(update={'alternative_study_id': 'study'})
    assert c['request'].solar_thermal is None
    monkeypatch.setattr(penb_document_contract, 'evaluate', lambda *_, **__: incomplete_content())

    result = call_evaluate(c)
    assert any(row['id'] == 'solar_thermal_current_method_acceptance'
               for row in result['blockers']) is (solar_scope != 'none')
