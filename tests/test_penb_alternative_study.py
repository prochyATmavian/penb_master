"""Real source/provider preparation and dispatcher control tests, no norm claim."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import pytest
from backend import store, penb_alternative_study as studies, penb_alternative_intake as intake

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def source(tmp_path,monkeypatch,refresh_archived_penb_inputs):
    from backend import epb_building,epb_research,penb_hourly,penb_systems,penb_pipeline_calculation
    data=tmp_path/'source';shutil.copytree(ROOT/'artifacts/penb-h1-implementation-2026-10-30/h2-pv-scenario015/prepared015/data',data)
    monkeypatch.setattr(store,'DATA',data)
    def forbidden(*a,**kw):pytest.fail('Source/dispatcher preview may never execute an annual solver')
    for module in (epb_building,epb_research,penb_hourly,penb_systems,penb_pipeline_calculation):
        if hasattr(module,'calculate'):monkeypatch.setattr(module,'calculate',forbidden)
    archived=store.get(store.list_projects()[0]['id'])
    doc=store.save(refresh_archived_penb_inputs(archived),expected=archived.revision)
    study=next(iter(doc.penb[intake.REGISTRY].values()))
    return doc,study


def request(doc,study):return studies.PreviewRequest(revision=doc.revision,study_id=study['id'])


def change_source(doc,study,mutator):
    draft=doc.model_copy(deep=True);value=draft.penb[intake.REGISTRY][study['id']];mutator(value)
    next(f for f in draft.source_data['facts'] if f['targets']==[intake.target(study['id'])])['value']=deepcopy(value)
    return store.save(draft,expected=doc.revision)


def test_real_PV_preflight_is_readonly_partial_study_not_complete_H(source):
    doc,study=source;before=doc.model_dump_json();result=studies.preview(doc.id,request(doc,study))
    from backend import penb_capacity_acceptance

    assert result['source_intake_complete'] and len(result['missing_families']) == 3
    candidate = result['candidates'][0]
    assert candidate['binding']['before_configuration_sha256'] != candidate['binding']['after_configuration_sha256']
    if penb_capacity_acceptance.dependency_observation()['reviewed_core_match']:
        assert result['ready_to_calculate'] and result['candidate_count_to_calculate'] == 1
        assert candidate['state'] == 'source_and_operator_prepared'
    else:
        assert not result['ready_to_calculate'] and result['candidate_count_to_calculate'] == 0
        assert candidate['state'] == 'static_source_method_not_prepared'
        for side in ('before','after'):
            review = candidate['static_source_methods'][side]
            assert {row['id'] for row in review['blockers']} == {
                'reference_internal_aggregate_classification', 'reference_internal_aggregate_requirement'}
            assert all('reviewed_numerical_core_changed' in observation['standard_mapping_reasons']
                       for observation in review['reference_capacity_source_review'].values())
    assert not result['annual_calculation_performed'] and not result['full_four_family_H_accepted']
    assert not result['main_pipeline_integrated'] and not result['can_generate_complete_unsigned_penb']
    assert store.get(doc.id).model_dump_json()==before and store.jobs(doc.id)==[]


@pytest.mark.parametrize('declaration,expected',[('source_excluded','source_exclusion_recorded'),('undetermined','source_intake_incomplete')])
def test_source_finding_not_replaced_by_missing_engine_or_technical_acceptance(source,declaration,expected):
    doc,study=source
    def mutate(value):
        c=value['candidates'][0];c.pop('design');c.pop('economics');c['technical']['declaration']=declaration
    doc=change_source(doc,study,mutate);r=studies.preview(doc.id,request(doc,study));row=r['candidates'][0]
    assert row['state']==expected and not row['technical_conclusion_accepted']
    assert not row['source_semantics_certified'] and not row['annual_calculation_performed']
    assert not r['ready_to_calculate'] and not r['full_four_family_H_accepted']
    assert bool(r['source_questions'])==(declaration=='undetermined')


def test_invalid_installation_source_never_becomes_technical_NE(source):
    doc,study=source
    def mutate(value):
        c=value['candidates'][0];c['family']='cogeneration';c['design']['provider_id']='chp_installation_v1'
    doc=change_source(doc,study,mutate);r=studies.preview(doc.id,request(doc,study));row=r['candidates'][0]
    assert row['state']=='source_intake_incomplete' and row['scope']=='building_input'
    assert row['technical_declaration']=='proposed_feasible' and row['annual_case_required']
    assert not r['ready_to_calculate'] and not row['technical_conclusion_accepted']


def test_provider_composition_rejection_is_diagnostic_not_request_to_change_facts(source):
    doc,study=source
    def mutate(value):value['candidates'][0]['economics']['tariffs']=value['candidates'][0]['economics']['tariffs'][:1]
    doc=change_source(doc,study,mutate);r=studies.preview(doc.id,request(doc,study));row=r['candidates'][0]
    assert r['source_intake_complete'] and not r['source_questions']
    assert row['state']=='provider_preflight_rejected' and row['requires_diagnosis']
    assert row['scope']=='preflight' and row['annual_case_required'] and not r['ready_to_calculate']


def test_stale_preview_rejected_before_any_year(source):
    doc,study=source;r=studies.preview(doc.id,request(doc,study))
    bad=studies.RunRequest(revision=doc.revision,study_id=study['id'],preview_sha256='0'*64)
    with pytest.raises(ValueError,match='preview is stale'):studies.run(doc.id,bad)
    assert store.jobs(doc.id)==[]


def test_run_preview_request_transport_does_not_reject_own_hash_as_extra_field(source):
    doc,study=source;r=studies.preview(doc.id,request(doc,study))
    run=studies.RunRequest(revision=doc.revision,study_id=study['id'],preview_sha256=r['preview_sha256'])
    repeated=studies.preview(doc.id,run)
    assert repeated['preview_sha256']==r['preview_sha256']


@pytest.mark.parametrize('key,value',[('annual_saving_czk',1.),('approved',True),('candidate_cases',{}),('can_issue',True)])
def test_public_dispatch_input_never_accepts_result_or_approval(key,value):
    raw=dict(revision=1,study_id='study',preview_sha256='0'*64);raw[key]=value
    with pytest.raises(ValueError):studies.RunRequest.model_validate(raw)


def test_documentary_only_complete_study_does_not_call_a_provider(monkeypatch):
    from types import SimpleNamespace
    from backend.penb_alternative_models import Study, FAMILIES
    from test_penb_alternative_cashflow import basis, ref

    study = Study.model_validate(dict(id='study', source_basis=basis(), post_steps_1_3_package_id='base',
        candidates=[dict(id=family, family=family, source_basis=basis(), technical=dict(
            declaration='source_excluded', finding='Explicit documented technical exclusion.', source_refs=[ref()]))
            for family in sorted(FAMILIES)]))
    doc = SimpleNamespace(model_dump=lambda **kw: {'id': 'building'})
    source = dict(source_intake_complete=True, four_family_inventory_present=True, missing_families=[],
        preview_sha256='a'*64, source_document_sha256='b'*64, study_sha256='c'*64,
        questions=[], implementation_sources={}, candidates=[dict(id=c.id, source_binding_verified=True)
        for c in study.candidates])
    monkeypatch.setattr(studies, '_source', lambda *a: (doc, study, source))
    monkeypatch.setattr(studies, '_provider', lambda *a: pytest.fail('Excluded candidate reached the solver.'))
    inspected = studies.preview('building', studies.PreviewRequest(revision=1, study_id='study'))
    assert inspected['documentary_only_ready'] and not inspected['ready_to_calculate']
    result = studies.run('building', studies.RunRequest(revision=1, study_id='study',
        preview_sha256=inspected['preview_sha256']))
    assert len(result['documentary_exclusions']) == 4
    assert not result['annual_calculation_performed'] and result['candidate_cases'] == {}
