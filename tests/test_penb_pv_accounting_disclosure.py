"""Selected PV accounting must disclose scope and ignore unused legacy physics."""
import copy
import hashlib
from functools import lru_cache

import pytest
from pydantic import ValidationError

from backend import epb_building,epb_research,penb_hourly,penb_systems
from backend import penb_pv_accounting as accounting
from test_penb_pv15316_integration import selected_pv


@pytest.fixture(autouse=True)
def disclosure_does_not_start_an_annual_thermal_solver(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('PV disclosure checks must not run thermal annual solvers')
    for module in [epb_building,epb_research,penb_hourly]:
        monkeypatch.setattr(module,'calculate',forbidden)


@pytest.mark.parametrize('field,value',[
    ('inverter_kw',.01),('performance_ratio',.1),
    ('battery_power_kw',17.),('charge_efficiency',.7),('discharge_efficiency',.6),
    ('preheat_capacity_kwh',99.),('preheat_standing_loss_kw',7.),
])
def test_inactive_legacy_parameters_do_not_create_used_storage_or_change_selected_generation(field,value):
    selected=selected_pv()
    before=selected.model_dump(mode='json')
    changed=copy.deepcopy(selected)
    setattr(changed,field,value)
    args=([1.,3.,0.],[2.,0.,1.],[0.,0.,0.],[400.,0.,1200.])
    baseline=penb_systems.photovoltaic_dispatch(*args,selected)
    result=penb_systems.photovoltaic_dispatch(*args,changed)
    assert result['hourly']==baseline['hourly']
    assert result['totals']==baseline['totals']
    assert changed.battery_kwh==changed.immersion_kw==0
    assert result['initial_battery_kwh']==result['final_battery_kwh']==0
    assert result['initial_preheat_kwh']==result['final_preheat_kwh']==0
    for key in ['battery_charge_kwh','battery_discharge_kwh','battery_loss_kwh',
                'immersion_kwh','preheat_delivered_kwh','preheat_loss_kwh']:
        assert result['totals'][key]==0
    audit=result['photovoltaic_production_audit']
    assert not audit['legacy_performance_ratio_used']
    assert not audit['legacy_inverter_clipping_used']
    assert not audit['can_issue']
    assert selected.model_dump(mode='json')==before


def primitive():
    return accounting.Request(method=accounting.METHOD,
        source_basis=selected_pv().normative_production.source_basis,
        epb_electricity_kwh={'heating':[1.,0.]},
        non_epb_electricity_kwh=[2.,1.],pv_net_production_kwh=[4.,1.])


def test_accounting_contract_does_not_claim_production_or_national_approval():
    schema=accounting.contract()
    assert schema['production_is_separate']
    assert schema['source_property_facts_not_approval_flags']
    assert schema['missing_national_policy_cannot_be_bypassed_by_conservative_result']
    assert schema['standalone_short_series_are_not_annual_results']
    assert not schema['can_issue']


@pytest.mark.parametrize('forged_field',[
    'accepted','can_issue','vendor_matched','prior_accepted_scope_sha256','cached_PV_receipt',
])
def test_accounting_input_and_property_evidence_reject_user_approval_fields(forged_field):
    raw=primitive().model_dump(mode='json')
    raw[forged_field]=True
    with pytest.raises(ValidationError):accounting.Request.model_validate(raw)
    evidence=dict(method=accounting.METHOD,
        source_basis=selected_pv().normative_production.source_basis.model_dump(mode='json'),
        production_location='on_assessed_building',producer_allocation='only_assessed_building')
    evidence[forged_field]=True
    with pytest.raises(ValidationError):accounting.AccountingEvidence.model_validate(evidence)


def test_short_primitive_discloses_period_totals_without_fabricating_annual_acceptance():
    result=accounting.calculate(primitive())
    assert result['intervals']==2 and not result['full8760hour_year']
    assert result['annual'] is None and result['monthly'] is None
    assert result['period_totals']
    assert result['calculation_is_not_legal_policy_acceptance']
    assert not result['whole_PENB_accepted'] and not result['can_issue']


def test_non_epb_and_grid_export_are_disclosed_as_modelled_distinct_boundary_flows():
    result=accounting.calculate(primitive())
    assert result['assessment_export_is_not_automatically_grid_export']
    assert result['non_EPB_grid_flows_are_modelled_not_metered']
    assert 'assessment_export_kwh' in result['series'] and 'grid_export_kwh' in result['series']
    assert not result['primary_export_benefit_applied']
    assert all(value==0 for value in result['series']['export_benefit_kwh'])
    assert not result['can_issue']


@lru_cache(maxsize=1)
def bound_operator_context():
    """Prescribed thermal demands test accounting only, never prediction."""
    from test_penb_solar_acceptance import _context
    from test_penb_pv15316_integration import BASIS
    from backend import penb_project_adapter as adapter
    from backend.penb_reference_calculation import build_references
    from backend.penb_assessment_calc import reference_plan
    doc,cfg,_,_=_context()
    pv=selected_pv();pv.azimuth_deg=cfg.pv.azimuth_deg;pv.tilt_deg=cfg.pv.tilt_deg
    pv.accounting_evidence=accounting.AccountingEvidence(method=accounting.METHOD,
        source_basis=BASIS,production_location='on_assessed_building',producer_allocation='only_assessed_building')
    cfg.pv=pv;compiled=adapter.compile_project(doc,cfg)
    plan=reference_plan(compiled,cfg)
    refs=build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    cases={}
    for role,physical,purpose in [('actual',compiled['actual'],None),
            ('reference',refs['classification']['case'],'classification'),
            ('reference_requirement',refs['requirement']['case'],'requirement')]:
        thermal=dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
            hours_calculated=8760,warmup_hours=744,
            hourly=[dict(zones={z.id:dict(power_w=1000.) for z in physical.zones}) for _ in range(8760)])
        systems=penb_systems.calculate(thermal,compiled['services'],cfg,
            reference=purpose is not None,reference_purpose=purpose)
        cases[role]=dict(physical_input=physical,thermal=thermal,systems=systems)
    return cfg,compiled,cases


@pytest.fixture
def bound_context(monkeypatch):
    # A unit test may make the policy unavailable regardless of whether its
    # primary source receipt has since been integrated by another agent.
    monkeypatch.setattr(accounting,'_national_review',lambda:dict(method=accounting.METHOD,
        verified=False,status='pending',reason='Primary national source review deliberately unavailable in this test.',can_issue=False))
    return copy.deepcopy(bound_operator_context())


def test_fresh_operator_and_all_roles_are_checked_without_promoting_a_pending_national_policy(bound_context):
    cfg,compiled,cases=bound_context
    preview=accounting.evaluate(cfg,compiled)
    assert preview['operator_verified'] and not preview['results_checked']
    assert preview['phase']=='inputs_and_operator_only'
    result=accounting.evaluate(cfg,compiled,cases)
    assert result['operator_verified'] and result['results_checked']
    assert result['PV_plane_verified'] and result['production_verified'] and result['non_EPB_profile_verified']
    assert result['phase']=='results'
    assert result['status']=='method_evidence_missing' and result['accepted_scope_sha256'] is None
    assert result['operator_scope_sha256']
    assert result['reasons'][0]['code']=='unverified_national_PV_policy'
    assert result['required_reference_purposes']==['classification','requirement']
    assert set(result['observations_by_role'])=={'actual','reference','reference_requirement'}
    actual=result['observations_by_role']['actual']
    assert actual['hours_checked']==8760 and actual['months_checked']==12
    assert actual['full_hourly_carrier_matrix_verified_by_this_component']
    assert actual['upstream_service_methods_accepted'] is False
    for role in ['reference','reference_requirement']:
        ref=result['observations_by_role'][role]
        assert ref['PV_generation_kwh']==ref['PV_self_consumption_kwh']==ref['export_kwh']==0
        assert ref['full_reference_hourly_carrier_matrix_verified_by_this_component'] is False
        assert ref['actual_PV_evidence_inherited'] is False
    assert not result['whole_PENB_accepted'] and not result['can_issue']


@pytest.mark.parametrize('changed',[
    'PV_plane','non_EPB_profile','production','component_cache','hourly_grid',
    'monthly_delivered','annual_primary','reference_PV','reference_inherited_evidence',
    'missing_reference_purpose','wrong_physical_role','production_method',
])
def test_cached_flags_cannot_hide_changed_PV_context_or_result_rows(bound_context,changed):
    cfg,compiled,cases=bound_context
    actual=cases['actual']['systems']
    # These forged flags must never substitute the current source/result checks.
    actual['accepted_scope_sha256']='f'*64;actual['accepted']=True
    if changed=='PV_plane':compiled['services']['pv_irradiation_w_m2'][0]+=1
    elif changed=='non_EPB_profile':compiled['services']['other_electricity_kwh'][0]+=1
    elif changed=='production':actual['photovoltaic_accounting']['input']['pv_net_production_kwh'][0]+=1
    elif changed=='component_cache':actual['photovoltaic_accounting']['calculation']['period_totals']['delivered_kwh']+=1
    elif changed=='hourly_grid':actual['hourly'][0]['grid_regulated_kwh']+=1
    elif changed=='monthly_delivered':actual['monthly'][0]['delivered_kwh']+=1
    elif changed=='annual_primary':actual['annual_nonrenewable_primary_kwh']+=1
    elif changed=='reference_PV':cases['reference']['systems']['hourly'][0]['pv_kwh']=1.
    elif changed=='reference_inherited_evidence':cases['reference']['systems']['photovoltaic_accounting']=actual['photovoltaic_accounting']
    elif changed=='missing_reference_purpose':del cases['reference_requirement']
    elif changed=='wrong_physical_role':cases['actual']['physical_input']=cases['reference']['physical_input']
    elif changed=='production_method':actual['storage']['photovoltaic_production_audit']['equation']=62
    result=accounting.evaluate(cfg,compiled,cases)
    assert result['status'] in ['input_context_missing','method_evidence_missing']
    assert result['results_checked'] is False and result['accepted_scope_sha256'] is None
    assert any(reason['code']!='unverified_national_PV_policy' for reason in result['reasons'])
    assert not result['can_issue']


def test_fresh_PV_composes_real_shared_H_TV_without_accepting_unrelated_methods():
    from backend import penb_verification_scope as scope
    cfg,compiled,cases=copy.deepcopy(bound_operator_context())
    before=cfg.model_dump(mode='json')
    report=scope.report(cfg,compiled,system_cases=cases)
    items={r['id']:r for r in report['components']}
    assert items['pv']['status']=='verified_component_for_declared_scope'
    assert items['storage']['status']=='not_applicable'
    assert items['systems']['status']=='verified_component_for_declared_scope'
    assert report['photovoltaic_services_composition']['combined_verified']
    assert report['photovoltaic_services_composition']['remaining_used_components']==[]
    # Prescribed powers are not a thermal/solar result oracle; their other
    # method debts stay independent even when the PV/H/TV composition closes.
    assert any(row['status'] not in ['not_applicable','verified_component_for_declared_scope']
        for row in report['components'] if row['id'] not in ['pv','storage','systems'])
    assert not report['calculation_methods_accepted'] and not report['can_issue']
    assert cfg.model_dump(mode='json')==before


def test_preview_operator_receipt_does_not_remove_the_PV_result_gap():
    from backend import penb_verification_scope as scope
    cfg,compiled,_=copy.deepcopy(bound_operator_context())
    report=scope.report(cfg,compiled)
    receipt=report['photovoltaic_accounting_acceptance']
    assert receipt['operator_verified'] and receipt['phase']=='inputs_and_operator_only'
    assert receipt['results_checked'] is False
    assert next(r for r in report['components'] if r['id']=='pv')['status']=='input_context_missing'
    assert 'photovoltaic_services_composition' not in report


def test_PV_math_success_cannot_hide_a_broken_upstream_H_auxiliary_proof():
    from backend import penb_verification_scope as scope
    cfg,compiled,cases=copy.deepcopy(bound_operator_context())
    cases['actual']['systems']['auxiliary_input_audit']['heating']['annual_electricity_kwh']+=1.
    report=scope.report(cfg,compiled,system_cases=cases)
    items={r['id']:r for r in report['components']}
    assert items['pv']['status']=='verified_component_for_declared_scope'
    assert items['systems_actual_heating']['status']!='verified_component_for_declared_scope'
    assert items['systems']['status']=='method_evidence_missing'
    assert report['photovoltaic_services_composition']['upstream_source_components_verified'] is False
    assert report['photovoltaic_services_composition']['combined_verified'] is False


def test_changed_PV_result_keeps_its_own_debt_when_shared_H_TV_is_valid():
    from backend import penb_verification_scope as scope
    cfg,compiled,cases=copy.deepcopy(bound_operator_context())
    cases['actual']['systems']['hourly'][0]['pv_kwh']+=1.
    report=scope.report(cfg,compiled,system_cases=cases)
    items={r['id']:r for r in report['components']}
    assert items['systems_actual_heating']['status']=='verified_component_for_declared_scope'
    assert items['pv']['status']!='verified_component_for_declared_scope'
    assert items['systems']['status']=='method_evidence_missing'
    assert 'photovoltaic_services_composition' not in report


def test_active_electrical_storage_does_not_disappear_behind_a_cached_PV_receipt():
    from backend import penb_verification_scope as scope
    cfg,compiled,cases=copy.deepcopy(bound_operator_context())
    cfg.pv.battery_kwh=1.  # An internal mutation must still fail closed.
    compiled['photovoltaic_accounting_acceptance']={'status':'verified_component_for_declared_scope',
        'results_checked':True,'accepted_scope_sha256':'f'*64}
    report=scope.report(cfg,compiled,system_cases=cases)
    items={r['id']:r for r in report['components']}
    assert report['physical']['storage']=='present'
    assert items['storage']['status']=='method_evidence_missing'
    assert items['pv']['status']!='verified_component_for_declared_scope'
    assert items['systems']['status']=='method_evidence_missing'
    assert 'photovoltaic_services_composition' not in report
