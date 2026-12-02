"""Focused legal/reference/document operands; never an annual building run."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from backend import penb_legal_scope as legal,penb_requirement_context as context,penb_requirements
from backend import penb_assessment_calc,penb_pipeline,penb_workflow
from backend.penb_assessment_models import Assessment
from backend.models import demo_document
from test_penb_legal_scope import request,claim,basis
from test_penb_workflow import supplied


def scope():
    return claim(request('major_change',90),'major_change_energy_audit_unfit',
        energy_audit_basis=basis('independent-source-audit'),
        audit_proves_technically_or_economically_unsuitable=True)


def configuration(raw=None):
    s=scope() if raw is None else raw
    return SimpleNamespace(requirement_exemption_scope=legal.Request.model_validate(s),
        requirement_route=penb_requirements.Route.model_validate(legal.evaluate(s)['requirement_route']),
        energy_reference_area_m2=s['energy_reference_area_m2'])


def test_exemption_is_not_a_pass_and_does_not_consume_any_energy_target():
    c=configuration();r=context.calculate(c,{'nonrenewable_primary':'not read'})
    assert not r['applicable'] and r['all_applicable_requirements_satisfied'] is None
    assert r['checks']==[] and r['purpose']=='major_change'
    assert r['statutory_exemption']['classification_required']
    assert r['reference_contract']==penb_requirements.reference_contract(c.requirement_route)
    assert not r['can_issue'] and not r['statutory_exemption']['source_facts_authenticated']


@pytest.mark.parametrize('mutation',['different_area','different_route','not_exempt','outdated_version','incomplete_source'])
def test_exemption_needs_current_exact_binding(mutation):
    c=configuration()
    if mutation=='different_area':c.energy_reference_area_m2=91
    if mutation=='different_route':c.requirement_route=penb_requirements.Route.model_validate(legal.evaluate(request('new_building',90))['requirement_route'])
    if mutation=='not_exempt':c.requirement_exemption_scope.exemptions=[]
    if mutation=='outdated_version':c.requirement_exemption_scope.assessment_date='2030-01-01'
    if mutation=='incomplete_source':c.requirement_exemption_scope.geometry_basis=None
    with pytest.raises(ValueError):context.calculate(c,{})


def test_ordinary_requirements_keep_identical_return_and_input():
    s=request('new_building',90);route=legal.evaluate(s)['requirement_route']
    c=SimpleNamespace(requirement_exemption_scope=None,requirement_route=route)
    indicators={k:dict(actual=1.,reference=2.) for k in penb_requirements.INDICATORS};before=deepcopy(indicators)
    assert context.calculate(c,indicators)==penb_requirements.calculate(route,indicators)
    assert indicators==before


def test_today_uses_reviewed_amendment_without_claiming_future_legal_coverage():
    s=request();s['assessment_date']='2026-11-01'
    r=legal.evaluate(s);assert r['ready_for_assessment']
    assert r['legal_version']['amendment_review']['identifier']=='197/2026 Sb.'
    s['assessment_date']='2026-11-05'
    assert not legal.evaluate(s)['ready_for_assessment']


def test_pipeline_derived_context_is_exact_and_does_not_rewrite_saved_inputs(monkeypatch):
    from backend import epb_building,penb_systems
    def forbidden(*a,**kw):pytest.fail('Component preflight must not execute a building calculation.')
    monkeypatch.setattr(epb_building,'calculate',forbidden);monkeypatch.setattr(penb_systems,'calculate',forbidden)
    doc=supplied(demo_document('SYNTHETIC legal context component'))
    w=penb_workflow.report(doc);before=deepcopy(w)
    s=scope();s['building_id']=doc.id
    body=penb_pipeline.Request(revision=doc.revision,legal_scope=s)
    cfg,bound=penb_pipeline._configuration(body,w)
    assert bound and w==before
    assert cfg.requirement_route.purpose=='major_change'
    assert cfg.requirement_exemption_scope.model_dump(mode='json')==legal.Request.model_validate(s).model_dump(mode='json')
    binding=legal.bind(s,cfg.requirement_route,compiled_energy_reference_area_m2=90,
        requirement_exemption_scope=cfg.requirement_exemption_scope)
    assert binding['assessment_binding_verified']
    # It is a typed opt-in source operand; old saved input serialization is
    # unchanged when absent and no client's approval boolean is accepted.
    original=Assessment.model_validate(w['calculation']['configuration'])
    assert 'requirement_exemption_scope' not in original.model_dump(mode='json')
    assert 'requirement_exemption_scope' in penb_workflow.GROUP_FIELDS['purpose']
    from test_penb_document_data import metadata
    from backend.penb_assessment_models import DocumentData
    cfg.document_data=DocumentData.model_validate(metadata(list(cfg.zones)))
    plan=penb_assessment_calc.reference_plan({'energy_reference_area_m2':90},cfg)
    assert plan['requirement_computation_is_diagnostic']
    assert not plan['statutory_requirements_applicable']
    assert plan['classification_regime']=='nzeb_2022'
