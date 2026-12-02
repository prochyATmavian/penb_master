"""Variant workflow guards with prescribed rows and explicit method stubs.

No thermal solve is run and no normative PASS is claimed: the test doubles
exercise fresh compilation/role selection/guard wiring, while the real
service-to-room recovery binder recomputes the8760 prescribed service book.
"""
from copy import deepcopy
import hashlib

import pytest

from backend import epb_building,penb_systems
from backend import penb_pipeline_variant_review as core
from backend import penb_pipeline_measures as measures
from backend import penb_pipeline_document_inputs as doc_ports
from backend import penb_project_adapter
from backend.models import Document,Room
from penb_examples import candidate


def basis(label):
    return dict(title='Declared synthetic variant workflow '+label,edition='workflow-test2026',
        sha256=hashlib.sha256(label.encode()).hexdigest(),locator='Authored workflow-only input '+label)


def package(*,alternatives=False,only_alternative=False):
    changes=[dict(id='wall',title='Declared proposed wall construction',source_basis=basis('proposed-wall'),
        path='constructions.wall.u_w_m2k',value=.4),
        dict(id='plant',title='Declared proposed gas efficiency',source_basis=basis('proposed-plant'),
            path='heating.performance',value=.95)]
    if only_alternative:changes=changes[1:]
    return measures.Package.model_validate(dict(id='authored-combined-package',source_basis=basis('package'),
        changes=changes,measures=[dict(id=r['id'],description=r['title'],technical_feasibility_basis=r['source_basis']) for r in changes],
        included_alternative_ids=['heat_pump'] if alternatives else [],
        alternative_measure_ids={'heat_pump':['plant']} if alternatives else {},
        alternatives_evaluation_basis=basis('K4-context') if alternatives else None,
        indoor_environment_and_cost_effectiveness_basis=basis('source-feasibility')))


@pytest.fixture(scope='module')
def source_fixture():
    doc=Document(id='variant-workflow',name='SYNTHETIC variant workflow source',rooms=[Room(id='Z1',
        name='Source-declared synthetic room',height=2.7,polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors')])
    cfg=candidate(doc);cfg.reference_selection_policy='source_checked_geometry'
    cfg.include_sensitivity=False;cfg.include_gain_attribution=False;cfg.zone_coupling='uncoupled_iso52016'
    cfg.requirement_reference_regime='nzeb_2022';cfg.hot_water.enabled=False;cfg.heating.auxiliary_active_w=0.
    compiled=penb_project_adapter.compile_project(doc,cfg)
    return cfg,compiled,doc


@pytest.fixture
def workflow(monkeypatch,source_fixture):
    cfg,base,doc=source_fixture
    calls=dict(compile=[],references=[],capacity=[],scope=[],gaps=[],solver=0)
    def forbidden(*args,**kwargs):
        calls['solver']+=1;pytest.fail('A fresh variant gate must not invoke an annual thermal solver.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(core.calculation,'coupled_systems',forbidden)
    def compile_(source,config):
        calls['compile'].append((source.id,config.constructions['wall'].u_w_m2k,config.heating.performance))
        fresh=deepcopy(base);fresh['configuration_sha256']=doc_ports.digest(config.model_dump(mode='json'))
        # Deliberate workflow marker, not a model of the proposed U value.
        fresh['actual']=fresh['actual'].model_copy(deep=True)
        fresh['actual'].name='PRESCRIBED workflow case '+fresh['configuration_sha256'][:16]
        return fresh
    def reference_plan(fresh,config):
        return dict(requirement_applicable=config.requirement_reference_regime is not None,
            requirement_regime=config.requirement_reference_regime,evaluation='prescribed_workflow_context')
    def refs_(fresh,config,**kwargs):
        calls['references'].append((fresh['configuration_sha256'],kwargs))
        result={}
        for purpose in ['classification','requirement']:
            if purpose=='requirement' and not kwargs['requirement_applicable']:result[purpose]=None;continue
            physical=fresh['actual'].model_copy(deep=True);physical.name+=' '+purpose
            result[purpose]=dict(case=physical,thermal_input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
                audit={key:dict(prescribed_workflow_only=True) for key in core.references.AUDIT_KEYS})
        return result
    def cap_(config,fresh,refs,*,source_document):
        calls['capacity'].append((fresh['configuration_sha256'],source_document.id))
        return {purpose:dict(workflow_stub_not_normative_acceptance=True) for purpose,value in refs.items() if value is not None}
    def scope_(config,fresh,**kwargs):
        calls['scope'].append((fresh['configuration_sha256'],kwargs))
        required=set(core.completion.BASE_COMPONENTS)
        if config.requirement_reference_regime is not None:required|={'reference_internal_aggregate_requirement','systems_reference_requirement_heating'}
        return dict(physical=dict(physical_input_known=True,zone_count=1,ground='absent'),
            components=[dict(id=k,applicability='absent',status='not_applicable',scope='workflow_stub',
                reason='Prescribed workflow test; not a normative component acceptance.') for k in sorted(required)])
    def gaps_(config,fresh,**kwargs):
        calls['gaps'].append((fresh['configuration_sha256'],kwargs))
        return [dict(id='enex',scope='integration',status='deferred',development_blocking=False,reason='Deferred user TODO.')]
    monkeypatch.setattr(core.adapter,'compile_project',compile_)
    monkeypatch.setattr(core.calculation,'reference_plan',reference_plan)
    monkeypatch.setattr(core.references,'build_references',refs_)
    monkeypatch.setattr(core.capacity,'reference_capacity_observations',cap_)
    monkeypatch.setattr(core.scope,'report',scope_)
    # Stub the variant orchestrator's actual public boundary, leaving closed
    # source/component proofs and their independently pinned imports intact.
    monkeypatch.setattr(core.scope,'gaps',gaps_)
    return cfg,base,doc,calls


def prescribed_case(physical,config,services,*,purpose=None):
    ids=[z.id for z in physical.zones]
    thermal=dict(engine=epb_building.VERSION,implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
        hours_calculated=8760,warmup_hours=744,
        hourly=[dict(zones={z:dict(power_w=0.,air_temperature_c=20.,operative_temperature_c=20.) for z in ids}) for _ in range(8760)])
    systems=penb_systems.calculate(thermal,services,config,reference=purpose is not None,reference_purpose=purpose)
    return dict(physical_input=physical.model_copy(deep=True),thermal=thermal,systems=systems,
        applied_recoveries_kwh={z:[0.]*8760 for z in ids},recoverable_loss_iterations=1,
        maximum_recoverable_iteration_difference_kwh=0.)


def variant_inputs(cfg,base,doc,pack,prefix):
    config=measures.apply(cfg,pack);fresh=core.adapter.compile_project(doc,config)
    port=doc_ports.build(fresh,config);plan=core.calculation.reference_plan(fresh,config)
    refs=core.references.build_references(fresh,config,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=config.reference_selection_policy,
        boundary_contexts=config.reference_boundary_contexts)
    cases={prefix:prescribed_case(fresh['actual'],config,fresh['services'])}
    for purpose,row in refs.items():
        if row is not None:cases[prefix+('_reference' if purpose=='classification' else '_reference_requirement')]=prescribed_case(row['case'],config,fresh['services'],purpose=purpose)
    return cases,port


def calculated_inputs(cfg,base,doc,pack):
    cases,port=variant_inputs(cfg,base,doc,pack,'recommended_package')
    result=dict(cases=cases,case_document_operands=dict(recommended_package=port),
        combined_measures_review=dict(PASS=True,verification=[],recovery_binding=dict(verified=True)))
    if pack.included_alternative_ids:
        excluded={k for v in pack.alternative_measure_ids.values() for k in v}
        retained=[r for r in pack.changes if r.id not in excluded]
        if retained:
            raw=pack.model_dump(mode='python');raw.update(changes=[r.model_dump(mode='python') for r in retained],
                measures=[r.model_dump(mode='python') for r in pack.measures if r.id not in excluded],
                included_alternative_ids=[],alternative_measure_ids={})
            before=measures.Package.model_validate(raw)
            more,bport=variant_inputs(cfg,base,doc,before,'before_alternatives');result['cases'].update(more)
            result['case_document_operands']['before_alternatives']=bport
        else:
            main=prescribed_case(base['actual'],cfg,base['services'])
            result['cases'].update(actual=main,before_alternatives=deepcopy(main))
            bport=doc_ports.build(deepcopy(base),cfg)
            result['case_document_operands'].update(actual=bport,before_alternatives=deepcopy(bport))
    return result


def test_fresh_variant_gates_recompile_and_check_all_distinct_roles_without_a_solver(workflow):
    cfg,base,doc,calls=workflow;pack=package(alternatives=True);result=calculated_inputs(cfg,base,doc,pack)
    before=(cfg.model_dump_json(),pack.model_dump_json(),doc.model_dump_json(),deepcopy(result['case_document_operands']))
    calls['compile'].clear();calls['references'].clear();calls['scope'].clear()
    review=core.evaluate(cfg,base,result,pack,doc)
    assert review['verified'],review['blockers']
    assert review['whole_document_verified'] is False and review['can_issue'] is False
    assert review['cached_combined_measures_review_consumed'] is False
    assert calls['solver']==0
    assert [(u,eta) for _,u,eta in calls['compile']]==[(.4,.95),(.4,cfg.heating.performance)]
    assert len(calls['references'])==2 and len(calls['scope'])==2
    for key,row in review['variants'].items():
        assert set(row['role_cases'])=={'actual','reference','reference_requirement'}
        assert set(calls['scope'][0][1]['system_cases'])=={'actual','reference','reference_requirement'}
        assert row['fresh_reviews']['document_operands']['verified']
        assert row['fresh_reviews']['recovery_binding_by_role']['actual']['source_book_recomputed']
    assert (cfg.model_dump_json(),pack.model_dump_json(),doc.model_dump_json(),result['case_document_operands'])==before


@pytest.mark.parametrize('change',['missing_reference','role_swapped','stale_native','short_clock','forged_service_book',
    'wrong_document_values','wrong_document_hash','wrong_proposal','stale_configuration'])
def test_saved_PASS_cannot_hide_missing_or_stale_variant_operands(workflow,change):
    cfg,base,doc,calls=workflow;pack=package();result=calculated_inputs(cfg,base,doc,pack)
    if change=='missing_reference':del result['cases']['recommended_package_reference_requirement']
    elif change=='role_swapped':result['cases']['recommended_package_reference']=result['cases']['recommended_package_reference_requirement']
    elif change=='stale_native':result['cases']['recommended_package']['thermal']['implementation_sha256']='a'*64
    elif change=='short_clock':result['cases']['recommended_package']['systems']['hourly'].pop()
    elif change=='forged_service_book':result['cases']['recommended_package']['systems']['annual_delivered_kwh']+=1.
    elif change=='wrong_document_values':result['case_document_operands']['recommended_package']['zones']['Z1']['dhw_l'][0]+=1.
    elif change=='wrong_document_hash':result['case_document_operands']['recommended_package']['configuration_sha256']='b'*64
    elif change=='wrong_proposal':pack=pack.model_copy(deep=True);pack.changes[0].value=.3
    else:base=deepcopy(base);base['configuration_sha256']='c'*64
    review=core.evaluate(cfg,base,result,pack,doc)
    assert not review['verified'] and review['blockers']
    assert calls['solver']==0


def test_fresh_method_failure_overrides_cached_combined_PASS(workflow,monkeypatch):
    cfg,base,doc,_=workflow;pack=package();result=calculated_inputs(cfg,base,doc,pack)
    original=core.scope.report
    def fail(*args,**kwargs):
        review=original(*args,**kwargs)
        for row in review['components']:
            if row['id']=='solar':row.update(applicability='present',status='method_evidence_missing',reason='New proposal uses an unverified solar branch.')
        return review
    monkeypatch.setattr(core.scope,'report',fail)
    review=core.evaluate(cfg,base,result,pack,doc)
    assert not review['verified']
    assert any(r['id']=='variant.recommended_package.method.solar' for r in review['blockers'])


def test_before_K4_excludes_union_of_all_alternative_measure_ids(workflow):
    cfg,base,doc,calls=workflow;pack=package(alternatives=True)
    pack.included_alternative_ids.append('district_heat');pack.alternative_measure_ids['district_heat']=['plant']
    result=calculated_inputs(cfg,base,doc,pack);calls['compile'].clear()
    review=core.evaluate(cfg,base,result,pack,doc)
    assert review['verified'],review['blockers']
    assert review['variants']['recommended_package']['measures_ids']==['wall','plant']
    assert review['variants']['before_alternatives']['measures_ids']==['wall']
    assert calls['compile'][1][2]==cfg.heating.performance


@pytest.mark.parametrize('change',['none','case','document'])
def test_only_K4_measures_reuse_the_exact_main_actual_without_a_second_review(workflow,change):
    cfg,base,doc,calls=workflow;pack=package(alternatives=True,only_alternative=True)
    result=calculated_inputs(cfg,base,doc,pack);calls['compile'].clear()
    if change=='case':result['cases']['before_alternatives']['systems']['annual_delivered_kwh']+=1.
    elif change=='document':result['case_document_operands']['before_alternatives']['hot_water']['cold_c']+=1.
    review=core.evaluate(cfg,base,result,pack,doc)
    assert review['verified']==(change=='none')
    assert len(calls['compile'])==1
    if change=='none':
        baseline=review['variants']['before_alternatives']
        assert not baseline['recompiled'] and baseline['reuses_main_actual'] and baseline['parent_fresh_actual_gate_required']


def test_no_package_is_not_applicable_not_a_document_or_method_approval():
    review=core.evaluate(None,None,None,None,None)
    assert review['verified'] and not review['applicable'] and review['variants']=={}
    assert not review['whole_document_verified'] and not review['can_issue']


def test_solar_recommendation_rebinds_current_source_before_recovery_review(workflow, monkeypatch):
    from backend import penb_solar_thermal_main
    from backend.penb_active_composition import physical_sha
    from backend.penb_alternative_pv import digest
    from test_penb_solar_thermal_hourly import spec

    cfg, base, doc, _ = workflow
    pack = package()
    raw = pack.model_dump(mode='json')
    changed = measures.apply(cfg, pack)
    compiled = core.adapter.compile_project(doc, changed)
    system = spec(serve_dhw=False)
    raw['solar_designs'] = {'solar': dict(assessment_id='solar', source_basis=basis('solar'),
        physical_input_sha256=physical_sha(compiled['actual']),
        services_sha256=digest(compiled['services']), after_solar_thermal=system.model_dump(mode='json'))}
    raw['measures'].append(dict(id='solar', description='Doložená solární termická soustava',
        technical_feasibility_basis=basis('solar')))
    raw['included_alternative_ids'] = ['solar']
    raw['alternative_measure_ids'] = {'solar':['solar']}
    selected = measures.Package.model_validate(raw)
    cases, port = variant_inputs(cfg, base, doc, selected, 'recommended_package')
    calculated = dict(cases=cases, case_document_operands={'recommended_package':port})
    seen = []

    def binding(config, fresh, row, **kwargs):
        seen.append(fresh['pipeline_solar_thermal'])
        return dict(verified=True)

    monkeypatch.setattr(core.recovery,'evaluate',binding)
    monkeypatch.setattr(penb_solar_thermal_main,'_review_selected',lambda *args:dict(verified=True))
    blockers = []
    review = core._review_variant(cfg,base,calculated,selected,doc,'recommended_package',blockers)
    assert review['verified'], blockers
    assert seen == [system.model_dump(mode='json')]*3


def test_retained_solar_must_be_present_in_the_compiled_baseline():
    from test_penb_solar_thermal_main import document_with_solar

    doc, _ = document_with_solar()
    from backend import penb_solar_thermal_main, penb_workflow

    cfg = core.Assessment.model_validate(
        penb_solar_thermal_main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    pack = package().model_copy(update={'changes':package().changes[:1],'measures':package().measures[:1]})
    blockers = []
    review = core._review_variant(cfg,{},dict(cases={}),pack,doc,'recommended_package',blockers)
    assert not review['verified']
    assert any('vynechat' in row['reason'] for row in blockers)


def test_two_variants_share_one_fresh_whole_H_proof(workflow, monkeypatch):
    from backend import penb_h_study_document

    cfg, base, doc, _ = workflow
    pack = package(alternatives=True)
    calculated = calculated_inputs(cfg, base, doc, pack)
    request = object()
    proof = object()
    fresh_calls = []
    projections = []

    def fresh(result, configuration, *, source_document, expected_request):
        assert result is calculated
        assert configuration == cfg and source_document == doc
        assert expected_request is request
        fresh_calls.append(result)
        return proof

    def project(review, gaps, fresh_proof):
        assert fresh_proof is proof
        projections.append(review)
        return review, gaps

    monkeypatch.setattr(penb_h_study_document, 'fresh', fresh)
    monkeypatch.setattr(penb_h_study_document, 'project_component_rows', project)
    review = core.evaluate(cfg, base, calculated, pack, doc, source_H_request=request)
    assert review['verified'], review['blockers']
    assert len(fresh_calls) == 1
    assert len(projections) == 2
