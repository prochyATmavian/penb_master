"""Fresh opt-in and source binding; no client flag/cached audit or annual run."""
import copy
import hashlib
import json
from pathlib import Path

import pytest
from backend import epb_building,penb_ground_acceptance as acceptance,penb_project_adapter,penb_reference_calculation,penb_assessment_calc,penb_verification_scope
from backend.models import Document
from backend.penb_assessment_models import Assessment

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def current():
    # This newly authored source fixture is preserved by the ground release;
    # it contains no vendor output, numerical result or approval switch.
    p=ROOT/'artifacts/penb-ground-final-2026-10-26/fixture001'
    doc=Document.model_validate_json((p/'document.json').read_text())
    cfg=Assessment.model_validate_json((p/'configuration.json').read_text())
    compiled=penb_project_adapter.compile_project(doc,cfg)
    plan=penb_assessment_calc.reference_plan(compiled,cfg)
    refs=penb_reference_calculation.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    return cfg,compiled,refs


def test_current_explicit_method_has_fresh_model_source_binding(current,monkeypatch):
    def forbidden(*a,**k):raise AssertionError('A ground scope review must not run an annual solver.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    cfg,compiled,_=current;before=compiled['actual'].model_dump_json()
    row=acceptance.evaluate(cfg,compiled)
    assert row['status']=='verified_component_for_declared_scope',row['reasons']
    assert row['method_is_explicit_alternative'] and not row['mandatory_czech_default_claimed']
    assert not row['full_universal_ground_coverage'] and not row['can_issue']
    assert compiled['actual'].model_dump_json()==before


@pytest.mark.parametrize('damage',['selection_source','ground_source','ground_temperature','missing_selection_key','forged_cached_audit'])
def test_cfg_values_and_sources_must_match_actual_not_only_zonekeys(current,damage):
    original,compiled,_=current;cfg=original.model_copy(deep=True);compiled=copy.deepcopy(compiled)
    if damage=='selection_source':cfg.ground_hourly_interfaces['Z1'].source_basis.sha256='0'*64
    elif damage=='ground_source':cfg.ground_basements['Z1'].source_basis.sha256='0'*64
    elif damage=='ground_temperature':cfg.ground_basements['Z1'].internal_mean_c+=1.
    elif damage=='missing_selection_key':cfg.ground_hourly_interfaces={}
    elif damage=='forged_cached_audit':
        compiled['actual'].zones[0].ground_hourly_interface=None
        compiled['ground_model']={'approved':True,'hourly_interface_audit':{'status':'verified_component_for_declared_scope'}}
    row=acceptance.evaluate(cfg,compiled)
    assert row['status']!='verified_component_for_declared_scope'
    assert row['reasons']


@pytest.mark.parametrize('damage',['pressure','unconditioned','unheated','no_selection','wrong_physical_R','missing_ground_face'])
def test_other_or_changed_ground_routes_stay_unaccepted(current,damage):
    _,compiled,_=current;c=compiled['actual'].model_copy(deep=True);z=c.zones[0]
    if damage=='pressure':z.pressure_infiltration={}  # only presence matters: this entire path is outside this scope
    elif damage=='unconditioned':z.unconditioned=True
    elif damage=='unheated':z.heating_capacity_w=0.
    elif damage=='no_selection':z.ground_hourly_interface=None
    elif damage=='wrong_physical_R':next(s for s in z.surfaces if s.boundary=='ground').resistance_m2k_w+=.1
    elif damage=='missing_ground_face':z.surfaces.remove(next(s for s in z.surfaces if s.boundary=='ground'))
    row=acceptance.case_observation(c)
    assert row['status']=='method_evidence_missing' and row['reasons']


def test_both_references_rebuild_their_audit_not_inherit_actual_virtual_layers(current):
    cfg,compiled,refs=current
    actual=acceptance.case_observation(compiled['actual'])['zones']['Z1']
    assert set(refs)=={'classification','requirement'}
    for purpose,ref in refs.items():
        r=acceptance.case_observation(ref['case']);assert r['status']=='verified_component_for_declared_scope'
        audit=r['zones']['Z1']
        assert audit['source_ground_input_sha256']!=actual['source_ground_input_sha256']
        assert audit['observation_sha256']!=actual['observation_sha256']
        assert audit['component_static_H_sum_w_k']==pytest.approx(audit['normative_static_H_w_k'],rel=0,abs=1e-10)
        assert max(abs(v) for v in audit['monthly_C4_component_errors_w'])<1e-7
        assert not audit['extra_aggregate_ground_path_created']


def test_scope_does_not_keep_a_green_cached_ground_row_after_selection_removed(current):
    cfg,source,_=current;cfg=cfg.model_copy(deep=True);compiled=copy.deepcopy(source)
    positive=penb_verification_scope.report(cfg,compiled)
    assert next(r for r in positive['components'] if r['id']=='ground')['status']=='verified_component_for_declared_scope'
    compiled['verification_scope']=positive
    compiled['actual'].zones[0].ground_hourly_interface=None
    negative=penb_verification_scope.report(cfg,compiled)
    rows={r['id']:r for r in negative['components']}
    assert rows['ground']['status']!='verified_component_for_declared_scope'
    assert rows['thermal']['status']=='method_evidence_missing'
    assert rows['capacity']['status']=='method_evidence_missing'


@pytest.fixture(scope='module')
def floor_minimum_contexts():
    # Reuse the independent scalar fixture builder; no annual, no vendor Q.
    from test_penb_ground_envelope_acceptance import source_model
    return dict(inactive=source_model(),active=source_model(large=True))


def test_active_floor_minimum_is_verified_scalar_and_nonblocking_explicit_interpretation(floor_minimum_contexts,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('The scalar/interpretation review must not execute an annual')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    cfg,compiled=floor_minimum_contexts['active']
    row=acceptance.reference_floor_minimum_interpretation(cfg,compiled)
    assert row['status']=='active_reference_floor_minimum_interpretation_disclosed'
    assert row['active'] is True and row['blocking'] is False
    assert row['scalar_requirement_verified'] is True
    assert row['hourly_minimum_transform_verified'] is False
    assert row['specialist_interpretation_review_required'] is True
    assert row['selected_hourly_interpretation']=='declared_ISO_ground_model_without_extra_5C_substitution_or_hourly_clamp'
    assert not row['numerical_ground_operands_changed'] and not row['can_issue']
    assert set(row['references'])=={'classification','requirement'}
    for role,reference in row['references'].items():
        assert reference['active'] is True
        assert len(reference['floors'])==1
        floor=reference['floors'][0]
        assert floor['minimum_h_w_k']==pytest.approx(8000*.315*15/35,abs=1e-9,rel=0)
        assert floor['selected_scalar_h_w_k']==floor['minimum_h_w_k']
        assert floor['raw_ground_h_w_k']<floor['minimum_h_w_k']
    assert 'odbornému přezkumu' in row['disclosure']
    assert 'nikoli ověřený samostatný hodinový převod' in row['disclosure']


def test_inactive_floor_minimum_retains_no_extra_hourly_branch(floor_minimum_contexts):
    cfg,compiled=floor_minimum_contexts['inactive']
    scalar=acceptance.envelope_observation(cfg,compiled)
    row=scalar['reference_floor_minimum_interpretation']
    assert scalar['status']=='verified_component_for_declared_scope'
    assert scalar['hourly_reference_minimum_active'] is False
    assert row['status']=='not_applicable' and row['blocking'] is False
    assert row['active'] is False and row['scalar_requirement_verified']
    assert not row['hourly_minimum_transform_verified'] and not row['specialist_interpretation_review_required']


@pytest.mark.parametrize('damage',['missing_design','missing_zone_design','wrong_source','no_method_selection','missing_floor_inventory'])
def test_missing_current_scalar_context_does_not_turn_into_nonblocking_disclosure(floor_minimum_contexts,damage):
    cfg,compiled=floor_minimum_contexts['active'];cfg=cfg.model_copy(deep=True);compiled=copy.deepcopy(compiled)
    if damage=='missing_design':cfg.envelope_design=None
    elif damage=='missing_zone_design':cfg.envelope_design.zone_temperatures_c.pop('Z1')
    elif damage=='wrong_source':cfg.ground_basements['Z1'].source_basis.sha256='0'*64
    elif damage=='no_method_selection':cfg.ground_hourly_interfaces={}
    elif damage=='missing_floor_inventory':
        physical={s.id:s for s in compiled['actual'].zones[0].surfaces}
        compiled['envelope']=[row for row in compiled['envelope'] if physical[row['id']].ground_role!='floor']
    row=acceptance.reference_floor_minimum_interpretation(cfg,compiled)
    assert row['status']=='input_context_missing' and row['blocking'] is True
    assert row['active'] is None and row['reasons']
    assert not row['scalar_requirement_verified'] and not row['hourly_minimum_transform_verified']
    assert not row['can_issue']


def test_cached_interpretation_or_scalar_approval_never_overrides_current_active_inputs(floor_minimum_contexts):
    cfg,compiled=floor_minimum_contexts['active'];compiled=copy.deepcopy(compiled)
    compiled['reference_floor_minimum_interpretation']=dict(status='verified_component_for_declared_scope',active=False,blocking=False,approved=True)
    compiled['envelope_scalar']=dict(status='verified_component_for_declared_scope',hourly_reference_minimum_active=False)
    row=acceptance.reference_floor_minimum_interpretation(cfg,compiled)
    assert row['status']=='active_reference_floor_minimum_interpretation_disclosed'
    assert row['active'] is True and row['hourly_minimum_transform_verified'] is False


def test_nonblocking_interpretation_cannot_unlock_a_changed_unreviewed_ground_method(floor_minimum_contexts,monkeypatch):
    cfg,compiled=floor_minimum_contexts['active']
    changed=dict(acceptance.REVIEWED_CORE_SHA256);changed['penb_ground_hourly.py']='0'*64
    monkeypatch.setattr(acceptance,'REVIEWED_CORE_SHA256',changed)
    row=acceptance.reference_floor_minimum_interpretation(cfg,compiled)
    assert row['status']=='input_context_missing' and row['blocking']
    assert row['active'] is None and not row['scalar_requirement_verified']
    assert acceptance.evaluate(cfg,compiled)['status']=='method_evidence_missing'


def test_interpretation_disclosure_does_not_mutate_any_physical_or_configuration_operand(floor_minimum_contexts):
    cfg,compiled=floor_minimum_contexts['active']
    cfg_before=cfg.model_dump_json();physical_before=compiled['actual'].model_dump_json()
    acceptance.reference_floor_minimum_interpretation(cfg,compiled)
    assert cfg.model_dump_json()==cfg_before
    assert compiled['actual'].model_dump_json()==physical_before
