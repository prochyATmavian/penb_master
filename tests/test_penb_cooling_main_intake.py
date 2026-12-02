"""Public preview and scope integration of source-bound A25/A26 cooling.

Preview and scope checks must not run a thermal annual solve. Current result
fixtures are provided by a separate setup with its own source and solver.
"""
from copy import deepcopy

import pytest

from backend import epb_building,penb_assessment,penb_verification_scope,source_data
from backend.penb_assessment_models import PreviewRequest
from backend.penb_project_adapter import compile_project
from test_penb_cooling_source import make,frozen_cases


@pytest.fixture(autouse=True)
def forbid_new_annual(monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('Main cooling intake integration must not run a new thermal annual simulation.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)


def preview(data):
    doc,cfg,_,_=data
    return penb_assessment.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))


def component(report,ident):
    return next(row for row in report['components'] if row['id']==ident)


def test_main_preview_exposes_current_source_binding_without_result_acceptance(make):
    data=make(extra_input=True)
    result=preview(data)
    row=result['cooling_acceptance']
    assert row['input_binding_verified'] and row['source_basis_binding_verified']
    assert row['configuration_factor_mapping_verified']
    assert row['public_input_target']=='/penb/inputs/1/value/component_evidence'
    assert row['source_document_identity']==data[2]['source_document_identity']
    assert row['configuration_sha256']==data[2]['configuration_sha256']
    assert row['phase']=='inputs'
    assert not row['results_checked'] and not row['current_case_binding_verified']
    assert not row['normative_cooling_method_accepted']
    assert row['accepted_scope_sha256'] is None
    assert {r['category'] for r in row['requests']}=={'calculation_result'}
    assert not result['can_issue'] and not result['full_czech_penb_validated']


@pytest.mark.parametrize('change',['missing_file','changed_bytes'])
def test_main_preflight_rejects_unreadable_or_changed_original_before_input_acceptance(make,change):
    data=make(source=change!='missing_file')
    doc,_,_,path=data
    if change=='changed_bytes':
        path.write_text('Different original technical report bytes; not the registered record.')
    assessed=source_data.assess(doc,include_inventory=True)
    assert not assessed['ready']
    assert 'source_page_unreviewed' in {r['code'] for r in assessed['issues']}
    page=next(r for r in assessed['pages'] if r['asset_id']=='technical')
    assert page['read_error']
    if change=='changed_bytes':
        assert 'Obsah souboru neodpovídá uloženému SHA256.' in page['read_error']
    else:
        assert not path.exists()
    # The normal compiler preflight rejects this earlier than the cooling
    # observer; do not bypass that guard merely to obtain a component row.
    with pytest.raises(ValueError,match='Přenos podkladů není dokončen: cooling.txt, strana 1: chyba čtení zdroje'):
        preview(data)


@pytest.mark.parametrize('change',['missing_fact','stale_input_binding','stale_factor'])
def test_main_preview_distinguishes_missing_or_stale_sources_from_current_inputs(make,change):
    data=make(record=change!='missing_fact')
    doc,cfg,_,_=data
    if change=='stale_input_binding':
        doc.penb['input_bindings']['cooling']='a'*64
    elif change=='stale_factor':
        cfg.cooling_eer+=.1
    result=preview(data)
    row=result['cooling_acceptance']
    assert not row['input_binding_verified']
    assert not row['normative_cooling_method_accepted']
    assert not row['results_checked'] and row['accepted_scope_sha256'] is None
    assert any(r['category']=='building_input' for r in row['requests'])
    assert row['phase']=='inputs'
    assert not result['can_issue']


def test_main_preview_incomplete_mean_power_and_auxiliary_input_is_actionable(make):
    def missing(doc,cfg,raw):
        raw.pop('average_factor_A25')
        raw.pop('auxiliary_boundary_A26')
    result=preview(make(mutate=missing))
    row=result['cooling_acceptance']
    assert not row['input_binding_verified']
    assert {'cooling_mean_output_input_required','cooling_mean_period_required',
        'cooling_auxiliary_ownership_required'}<={r['code'] for r in row['requests']}
    assert {r['category'] for r in row['requests']}=={'building_input'}
    assert not row['results_checked'] and not row['can_issue']


def test_main_preview_does_not_bypass_existing_nonresidential_reference_H_C_scope(make):
    doc,cfg,compiled,path=make()
    cfg.zones['Z1'].residential=False
    # This fixture does not select the positive H-only recovery port.
    # Preview is allowed, but the compressor review cannot accept H/C.
    result=preview((doc,cfg,compiled,path))
    review=result['cooling_acceptance']
    assert 'cooling_nonres_separate_reference_H_C_method_required' in {r['code'] for r in review['requests']}
    assert not review['normative_cooling_method_accepted'] and not result['can_issue']


def test_inactive_cooling_adds_no_new_preview_or_scope_acceptance_field(make):
    doc,cfg,_,_=make()
    cfg.zones['Z1'].cooling_enabled=False
    compiled=compile_project(doc,cfg)
    result=preview((doc,cfg,compiled,None))
    scope=penb_verification_scope.report(cfg,compiled,source_document=doc)
    assert 'cooling_acceptance' not in result
    assert 'cooling_acceptance' not in scope
    assert 'cooling_services_composition' not in scope
    assert component(scope,'cooling')['status']=='not_applicable'


def test_main_scope_never_accepts_preview_or_compiled_caller_approval(make):
    doc,cfg,compiled,_=make()
    compiled['cooling_acceptance']=dict(normative_cooling_method_accepted=True,
        results_checked=True,current_case_binding_verified=True,phase='results',accepted_scope_sha256='f'*64)
    report=penb_verification_scope.report(cfg,compiled,source_document=doc)
    row=report['cooling_acceptance']
    assert row['input_binding_verified']
    assert row['phase']=='inputs' and not row['results_checked']
    assert not row['normative_cooling_method_accepted']
    assert component(report,'cooling')['status']=='input_context_missing'
    assert 'cooling_services_composition' not in report
    assert not report['calculation_methods_accepted'] and not report['can_issue']


def test_main_scope_accepts_only_current_compiler_and_fresh_reference_results(make,frozen_cases):
    doc,cfg,compiled,_=make()
    report=penb_verification_scope.report(cfg,compiled,system_cases=frozen_cases,source_document=doc)
    row=report['cooling_acceptance']
    assert row['phase']=='results' and row['results_checked']
    assert row['normative_cooling_method_accepted'] and row['current_case_binding_verified']
    assert all(r['matches_current_input'] for r in row['current_result_case_bindings'].values())
    assert set(row['current_result_case_bindings'])=={'actual','reference','reference_requirement'}
    assert component(report,'cooling')['status']=='verified_component_for_declared_scope'
    composition=report['cooling_services_composition']
    assert composition['cooling_scope_sha256']==row['accepted_scope_sha256']
    assert not composition['cooling_room_need_verified']
    # Electrical service conversion is a separate component from the room
    # thermal solver and the independently selected heating/TV methods.
    assert component(report,'thermal')['status']=='method_evidence_missing'
    assert component(report,'systems_actual_heating')['status']!='verified_component_for_declared_scope'
    assert component(report,'systems')['status']!='verified_component_for_declared_scope'
    assert not composition['upstream_source_components_verified']
    assert not composition['combined_verified']
    assert not report['calculation_methods_accepted'] and not report['can_issue']


def test_main_scope_requires_live_source_document_even_with_all_current_results(make,frozen_cases):
    _,cfg,compiled,_=make()
    report=penb_verification_scope.report(cfg,compiled,system_cases=frozen_cases)
    row=report['cooling_acceptance']
    assert not row['input_binding_verified'] and not row['source_basis_binding_verified']
    assert 'cooling_source_document_required' in {r['code'] for r in row['requests']}
    assert not row['normative_cooling_method_accepted']
    assert component(report,'cooling')['status']!='verified_component_for_declared_scope'
    assert 'cooling_services_composition' not in report
    assert not report['can_issue']


@pytest.mark.parametrize('role',['actual','reference','reference_requirement'])
def test_main_scope_rejects_changed_physical_role_despite_saved_pass(make,frozen_cases,role):
    doc,cfg,compiled,_=make()
    cases=deepcopy(frozen_cases)
    cases[role]['physical_input'].zones[0].surfaces[0].resistance_m2k_w+=.001
    compiled['cooling_acceptance']=dict(normative_cooling_method_accepted=True,
        results_checked=True,current_case_binding_verified=True,phase='results',accepted_scope_sha256='f'*64)
    report=penb_verification_scope.report(cfg,compiled,system_cases=cases,source_document=doc)
    row=report['cooling_acceptance']
    assert row['input_binding_verified']
    assert not row['current_case_binding_verified'] and not row['normative_cooling_method_accepted']
    assert any(r['code'].startswith('current_cooling_physical_case_required:') for r in row['requests'])
    assert component(report,'cooling')['status']!='verified_component_for_declared_scope'
    assert 'cooling_services_composition' not in report
    assert not report['calculation_methods_accepted'] and not report['can_issue']


@pytest.mark.parametrize('missing',['actual','reference','reference_requirement'])
def test_main_scope_requires_every_applicable_current_role(make,frozen_cases,missing):
    doc,cfg,compiled,_=make()
    cases={key:value for key,value in frozen_cases.items() if key!=missing}
    report=penb_verification_scope.report(cfg,compiled,system_cases=cases,source_document=doc)
    row=report['cooling_acceptance']
    assert not row['normative_cooling_method_accepted'] and not row['current_case_binding_verified']
    assert component(report,'cooling')['status']!='verified_component_for_declared_scope'
    assert 'cooling_services_composition' not in report
    assert not report['can_issue']
