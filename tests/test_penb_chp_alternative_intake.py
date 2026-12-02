"""Source006 CHP-H intake/variant boundary integration, without PDE or API.

The ordinary source compiler and preparer run against a temporary evidence
store. No production DB, annual solve, native result, or method PASS is made.
Source006 is an explicitly fictional product upgrade with predeclared prices.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from types import ModuleType
import zipfile

import pytest

from backend import penb, store, penb_active_intake as intake
from backend import penb_active_systems as active, penb_active_variants as variants
from backend import penb_active_composition as composition
from backend import penb_active_scope as scope, penb_chp_alternative as paired
from backend import penb_project_adapter as adapter, penb_workflow
from backend import penb_pipeline
from backend.penb_pipeline_measures import Package
from test_penb_active_intake import context as original_intake_context, _diff


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/penb-active-systems-2026-10-28/intake-e2e/joint-prepared006'
SOURCE_SHA = '7b366e404be4ba3726cf03786a9b69045cf150352847fa81f1e299f6c7910c0b'


@pytest.fixture(scope='module')
def source006():
    contract=json.loads((SOURCE/'intake-contract-draft002.json').read_bytes())
    original=(SOURCE/'joint-chp-upgrade-source006.json').read_bytes()
    assert hashlib.sha256(original).hexdigest()==SOURCE_SHA
    return contract,original


def source_design(contract, *, candidates=True):
    fields=deepcopy(contract['pipeline_systems_by_group']['heating'])
    fields.update(deepcopy(contract['pipeline_systems_by_group']['ventilation']))
    if not candidates:fields.pop('alternative_chp')
    return active.ActiveSystems.model_validate(dict(method=active.METHOD,**fields))


@pytest.fixture
def prepared_context(original_intake_context,source006):
    original_doc,original_request,_,_=original_intake_context
    # TestClient exists in the shared fixture but no API request is sent.
    doc=original_doc.model_copy(deep=True)
    contract,source_bytes=source006
    asset=dict(id='registered-source006',filename='joint-chp-upgrade-source006.json',
        kind='document',sha256=SOURCE_SHA,bytes=len(source_bytes),pages=1,preview=False)
    doc.evidence.append(asset)
    source=store.DATA/'evidence'/doc.id/asset['id']/asset['filename']
    source.parent.mkdir(parents=True);source.write_bytes(source_bytes)
    doc.source_data['pages'].append(dict(asset_id=asset['id'],page=1,status='extracted',
        method='text',note='Source006 fictional candidate and prices fixed before outputs; no method approval.',
        fact_ids=[],sha256=SOURCE_SHA))
    raw=original_request.model_dump(mode='json')
    heating=raw['inputs'][0]
    heating['source_refs']=[dict(asset_id=asset['id'],page=1)]
    heating['value']['pipeline_systems']=deepcopy(contract['pipeline_systems_by_group']['heating'])
    # This typed preparation fixture has only a CHP, no source006 AHU. Copy the
    # original source operands and set the *same* intentionally old A/B origin
    # hashes; preparation alone must derive the next revision's two hashes.
    payload=heating['value']['pipeline_systems']
    for p in payload['chp'].values():
        p.update(physical_input_sha256='a'*64,services_sha256='b'*64)
    for p in payload['alternative_chp'].values():
        p['after_chp'].update(physical_input_sha256='a'*64,services_sha256='b'*64)
    body=intake.Request.model_validate(raw)
    before=doc.model_dump_json();before_body=body.model_dump_json()
    yield doc,body,source
    assert doc.model_dump_json()==before
    assert body.model_dump_json()==before_body
    assert source.read_bytes()==source_bytes


def prepared(doc,body):
    receipt=intake.prepare(doc,body)
    inputs=penb.Configuration.model_validate(receipt['configuration'])
    draft=penb.save_inputs(doc,inputs);draft.revision=doc.revision+1
    workflow,selected=active.workflow(draft,penb_workflow.report(draft))
    cfg,bound=penb_pipeline._configuration(penb_pipeline.Request(
        revision=draft.revision,legal_scope=body.legal_scope),workflow)
    assert bound
    compiled=adapter.compile_project(draft,cfg)
    return receipt,inputs,draft,selected,cfg,compiled


def test_prepare_rebinds_candidate_and_installed_source_and_preserves_all_source006_facts(prepared_context):
    doc,body,source=prepared_context
    original=body.model_dump(mode='json')
    receipt,inputs,draft,selected,cfg,compiled=prepared(doc,body)
    before=original['inputs'][0]
    after=inputs.inputs[0].model_dump(mode='json')
    ident=next(iter(selected.alternative_chp))
    expected={f'/value/pipeline_systems/chp/actual/{field}' for field in ('physical_input_sha256','services_sha256')}
    expected|={f'/value/pipeline_systems/alternative_chp/{ident}/after_chp/{field}' for field in ('physical_input_sha256','services_sha256')}
    assert set(_diff(before,after))==expected
    assert receipt['expected_stored_revision']==doc.revision+1
    assert not receipt['project_saved'] and not receipt['annual_calculation_performed']
    candidate=selected.alternative_chp[ident]
    assert candidate.after_chp.physical_input_sha256==selected.chp['actual'].physical_input_sha256==composition.physical_sha(compiled['actual'])
    assert candidate.after_chp.services_sha256==selected.chp['actual'].services_sha256==active.digest(compiled['services'])
    assert candidate.economics.model_dump(mode='json')==before['value']['pipeline_systems']['alternative_chp'][ident]['economics']
    assert hashlib.sha256(source.read_bytes()).hexdigest()==SOURCE_SHA
    composition.validate_origin(selected,cfg,compiled,'actual',compiled['actual'])


@pytest.mark.parametrize('field', ['physical_input_sha256','services_sha256'])
def test_candidate_cannot_name_a_different_source_anchor(prepared_context,field):
    doc,body,_=prepared_context
    raw=body.model_dump(mode='json');payload=raw['inputs'][0]['value']['pipeline_systems']
    ident=next(iter(payload['alternative_chp']))
    payload['alternative_chp'][ident]['after_chp'][field]='c'*64
    with pytest.raises(ValueError,match='same compiled actual origin'):
        intake.prepare(doc,intake.Request.model_validate(raw))


@pytest.mark.parametrize('field', ['physical_input_sha256','services_sha256'])
def test_skipping_next_revision_binding_keeps_stale_design_unusable(prepared_context,field):
    doc,body,_=prepared_context
    _,_,_,selected,cfg,compiled=prepared(doc,body)
    raw=selected.model_dump(mode='json');ident=next(iter(raw['alternative_chp']))
    # Match A and B to keep a well-typed proposal: the actual source-origin
    # verifier must still reject the stale anchor against the real compiler.
    raw['chp']['actual'][field]='c'*64
    raw['alternative_chp'][ident]['after_chp'][field]='c'*64
    stale=active.ActiveSystems.model_validate(raw)
    with pytest.raises(ValueError):
        composition.validate_origin(stale,cfg,compiled,'actual',compiled['actual'])


def test_valid_but_changed_candidate_prices_cannot_override_recorded_evidence(prepared_context):
    doc,body,_=prepared_context
    _,_,draft,selected,_,_=prepared(doc,body)
    raw=selected.model_dump(mode='json');ident=next(iter(raw['alternative_chp']))
    raw['alternative_chp'][ident]['economics']['gas_lhv_czk_kwh']+=.01
    changed=active.ActiveSystems.model_validate(raw)
    with pytest.raises(ValueError,match='differs from current source-owned intake'):
        active.selection(draft,changed)


def test_registered_source006_bytes_cannot_change_during_preparation(prepared_context):
    doc,body,source=prepared_context
    original=source.read_bytes()
    try:
        source.write_bytes(original+b'\nUnregistered changed price.\n')
        with pytest.raises(ValueError,match='original file changed'):
            intake.prepare(doc,body)
    finally:
        source.write_bytes(original)


def test_H_sidecar_owner_and_assessment_identity_are_not_assessment_roles(source006):
    raw=deepcopy(source006[0]['pipeline_systems_by_group']['heating']['alternative_chp'])
    ident=next(iter(raw))
    active.validate_sidecar('heating',dict(alternative_chp=raw))
    with pytest.raises(ValueError,match='evidence owner'):
        active.validate_sidecar('ventilation',dict(alternative_chp=raw))
    with pytest.raises(ValueError,match='identity differ'):
        active.validate_sidecar('heating',dict(alternative_chp={'classification':raw[ident]}))


def test_no_H_empty_optional_field_is_byte_exact_with_actual_V5_frozen_model(source006,monkeypatch):
    archive=ROOT/'artifacts/penb-active-systems-2026-10-28/runtime005/frozen-engine001/engine.zip'
    with zipfile.ZipFile(archive) as z:
        name=next(n for n in z.namelist() if n.endswith('/backend/penb_active_systems.py') or n=='backend/penb_active_systems.py')
        frozen=z.read(name)
    module=ModuleType('backend._frozenV5_active_systems_H_intake_test');module.__package__='backend'
    monkeypatch.setitem(sys.modules,module.__name__,module)
    exec(compile(frozen,str(archive)+'!'+name,'exec'),module.__dict__)
    raw=source_design(source006[0],candidates=False).model_dump(mode='json')
    old=module.ActiveSystems.model_validate(raw)
    current=active.ActiveSystems.model_validate(dict(raw,alternative_chp={}))
    assert old.model_dump_json()==current.model_dump_json()
    assert old.model_dump(mode='json')==current.model_dump(mode='json')
    assert 'alternative_chp' not in current.model_dump(mode='json')
    assert hashlib.sha256(old.model_dump_json().encode()).hexdigest()==hashlib.sha256(current.model_dump_json().encode()).hexdigest()


def test_variant_rebind_changes_only_declared_origin_fields_and_never_prices(prepared_context):
    doc,body,_=prepared_context
    _,_,_,selected,cfg,compiled=prepared(doc,body)
    basis=next(iter(selected.alternative_chp.values())).technical_basis.model_dump(mode='json')
    package=Package.model_validate(dict(id='only-envelope-source-bound-test',source_basis=basis,
        changes=[dict(id='wall',title='Source-fixed envelope-only test',source_basis=basis,
            path='constructions.wall.u_w_m2k',value=.2)],
        measures=[dict(id='wall',description='One explicit fictional wall upgrade without any plant change.',technical_feasibility_basis=basis)],
        included_alternative_ids=[],alternative_measure_ids={},
        indoor_environment_and_cost_effectiveness_basis=basis))
    from backend.penb_pipeline_measures import apply
    next_cfg=apply(cfg,package);next_compiled=adapter.compile_project(doc,next_cfg)
    before=selected.model_dump(mode='json')
    derived=variants.derive(selected,next_compiled,next_cfg,package)
    changes=set(_diff(before,derived.model_dump(mode='json')))
    ident=next(iter(selected.alternative_chp))
    allowed={f'/{group}/actual/{field}' for group in ['chp'] for field in ['physical_input_sha256','services_sha256']}
    allowed|={f'/alternative_chp/{ident}/after_chp/{field}' for field in ['physical_input_sha256','services_sha256']}
    assert changes and changes<=allowed
    assert selected.model_dump(mode='json')==before
    assert paired.proposal_operands(derived.alternative_chp[ident])==paired.proposal_operands(selected.alternative_chp[ident])
    assert derived.chp['actual'].physical_input_sha256==composition.physical_sha(next_compiled['actual'])


def test_scope_context_anchors_original_source_and_rejects_changed_candidate_pricing(source006):
    design=source_design(source006[0]);ident=next(iter(design.alternative_chp))
    cfg=type('Configuration',(),{})()
    from backend.penb_measures import Alternative
    tech=design.alternative_chp[ident].technical_basis
    cfg.alternative_assessments=[Alternative(id=ident,system='cogeneration',technically_feasible=True,technical_basis=tech)]
    cfg.alternative_assessments.extend(Alternative(id=f'original-{kind}',system=kind,technically_feasible=False,technical_basis=tech)
        for kind in ['renewables','district_heat','heat_pump'])
    source=design.model_dump(mode='json');changed=deepcopy(source)
    changed['alternative_chp'][ident]['economics']['electric_import_czk_kwh']+=.01
    context=scope.alternative_context(dict(chp_alternative_cases={ident:dict(review_context=dict(source_active_systems=changed))}),source)
    assert context['evidence_workflow']['active_systems_intake']['active_systems_sha256']==active.digest(source)
    with pytest.raises(ValueError,match='current sourced plant and candidate operands'):
        scope._alternative_method(cfg,design,context)
    with pytest.raises(ValueError,match='no current post-steps'):
        scope._alternative_method(cfg,design,None)
