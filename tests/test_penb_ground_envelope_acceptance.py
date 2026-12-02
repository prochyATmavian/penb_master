"""Independent scalar/minimum guards, with no annual or source approval claim."""
from pathlib import Path
import copy
import json

import pytest
from backend import penb_ground_acceptance as acceptance,penb_project_adapter,penb_reference_calculation,epb_building,epb_research,penb_hourly,thermal_zoning,building_completion
from backend.models import Document
from backend.penb_assessment_models import Assessment

ROOT=Path(__file__).resolve().parents[1]


def source_model(*,large=False):
    p=ROOT/'artifacts/penb-ground-final-2026-10-26/fixture002'
    doc=Document.model_validate_json((p/'document.json').read_text());cfg=Assessment.model_validate_json((p/'configuration.json').read_text())
    if large:
        # A separate, explicitly authored countermodel tests activation of the
        # floor minimum. It is not evidence for the actual80m2 test building.
        doc.id='SYNTHETIC-LARGE-FLOOR-MINIMUM';doc.name='Hypothetical scalar boundary countermodel, no real property'
        doc.rooms[0].polygon=[(0.,0.),(100.,0.),(100.,80.),(0.,80.)]
        # The synthetic terrain recipe uses the analytical-geometry entry.
        # Re-author its current source/recipe stamps; do not reuse the80m2
        # parent's stale derived geometry or claim an authentic reviewed scan.
        doc.plan_repair=dict(solver_geometry_version=2,source_signature=thermal_zoning.source_signature(doc),
            zone_signature=thermal_zoning.stamp([]),recipe_signature=building_completion.stamp(doc.reconstruction['completion_recipe']),
            stair_openings=[],assumptions=['Entirely authored hypothetical scalar-rule countermodel; not surveyed building evidence.'])
        g=cfg.ground_basements['Z1'];g.area_m2=8000.;g.exposed_perimeter_m=360.
        cfg.energy_reference_area_m2=8000.;cfg.document_data.zone_reference_areas_m2={'Z1':8000.};cfg.document_data.external_conditioned_volume_m3=21600.
    return cfg,penb_project_adapter.compile_project(doc,cfg)


@pytest.fixture(scope='module')
def current():return source_model()


@pytest.fixture(scope='module')
def large():return source_model(large=True)


@pytest.fixture(autouse=True)
def no_solver(monkeypatch):
    def forbidden(*a,**kw):raise AssertionError('Envelope scalar review must never run an annual solver.')
    for module in [epb_building,epb_research,penb_hourly]:monkeypatch.setattr(module,'calculate',forbidden)


def test_actual_and_both_reference_scalars_match_independently_observed_values(current):
    cfg,compiled=current;row=acceptance.envelope_observation(cfg,compiled)
    assert row['status']=='verified_component_for_declared_scope',row['reasons']
    assert set(row['cases'])=={'actual','classification','requirement'}
    # ISO13789§9.2 standardized-H characterization uses lambda2, while
    # the authored annual thermal input remains lambda1.5. Independent
    # closed-form derivation: two-norms/acceptance001 (not a vendor target).
    assert row['cases']['actual']['mean_u_w_m2k']==pytest.approx(.25815381398769593,rel=0,abs=1e-13)
    for role in ['classification','requirement']:
        assert row['cases'][role]['mean_u_w_m2k']==pytest.approx(.21911940172536687,rel=0,abs=1e-13)
        assert row['cases'][role]['htr_w_k']==pytest.approx(56.35751012376436,rel=0,abs=1e-11)


def test_five_degree_minimum_is_floor_only_not_buried_wall(current):
    cfg,compiled=current;row=acceptance.envelope_observation(cfg,compiled)
    physical={s.id:s for s in compiled['actual'].zones[0].surfaces}
    for role in ['classification','requirement']:
        floor=[r for r in row['cases'][role]['rows'] if physical[r['id']].ground_role=='floor']
        wall=[r for r in row['cases'][role]['rows'] if physical[r['id']].ground_role=='wall']
        assert len(floor)==1 and len(wall)==4
        assert floor[0]['minimum_h_w_k']==pytest.approx(80*.315*(20-5)/(20-(-15)),rel=0,abs=1e-12)
        assert all(r['minimum_h_w_k']==0 for r in wall)


def test_large_hypothetical_floor_activates_the_minimum_after_real_geometry_build():
    cfg,compiled=source_model(large=True)
    assert compiled['actual'].zones[0].floor_area_m2==8000.
    row=acceptance.envelope_observation(cfg,compiled)
    assert row['status']=='verified_component_for_declared_scope',row['reasons']
    physical={s.id:s for s in compiled['actual'].zones[0].surfaces}
    for role in ['classification','requirement']:
        floor=next(r for r in row['cases'][role]['rows'] if physical[r['id']].ground_role=='floor')
        assert floor['minimum_h_w_k']==pytest.approx(8000*.315*15/35,rel=0,abs=1e-9)
        assert floor['h_w_k']==floor['minimum_h_w_k']
        assert all(r['minimum_h_w_k']==0 for r in row['cases'][role]['rows'] if physical[r['id']].ground_role=='wall')
    assert compiled.get('energy_reference_area_verified') is False  # no invented source authentication


@pytest.mark.parametrize('damage',['missing_design','wrong_selection_source','wrong_ground_source','outside_temperature_scope'])
def test_missing_or_unbound_current_context_is_not_accepted(current,damage):
    cfg,compiled=current;cfg=cfg.model_copy(deep=True)
    if damage=='missing_design':cfg.envelope_design=None
    elif damage=='wrong_selection_source':cfg.ground_hourly_interfaces['Z1'].source_basis.sha256='0'*64
    elif damage=='wrong_ground_source':cfg.ground_basements['Z1'].source_basis.sha256='0'*64
    elif damage=='outside_temperature_scope':cfg.envelope_design.zone_temperatures_c['Z1']=25.
    row=acceptance.envelope_observation(cfg,compiled)
    assert row['status']=='method_evidence_missing' and row['reasons']


def test_incomplete_reference_selection_fails_closed_instead_of_fallback(current):
    cfg,compiled=current;cfg=cfg.model_copy(deep=True)
    cfg.reference_selections=penb_reference_calculation.geometry_selections(compiled,cfg)
    cfg.reference_selections.pop(next(iter(cfg.reference_selections)))
    row=acceptance.envelope_observation(cfg,compiled)
    assert row['status']=='method_evidence_missing' and row['reasons']
    assert not row['cases']


def test_active_large_floor_scalar_discloses_interpretation_without_verifying_an_hourly_transform(large):
    from backend import penb_verification_scope
    cfg,compiled=large
    scalar=acceptance.envelope_observation(cfg,compiled)
    assert scalar['status']=='verified_component_for_declared_scope'
    assert scalar['hourly_reference_minimum_active'] is True
    scoped=penb_verification_scope.report(cfg,compiled)
    rows={row['id']:row for row in scoped['components']}
    assert rows['uem']['status']=='verified_component_for_declared_scope'
    assert rows['reference_ground_hourly_minimum']['applicability']=='present'
    assert rows['reference_ground_hourly_minimum']['status']=='active_reference_floor_minimum_interpretation_disclosed'
    interpretation=scoped['reference_floor_minimum_interpretation']
    assert interpretation==scalar['reference_floor_minimum_interpretation']
    assert interpretation['active'] is True and interpretation['blocking'] is False
    assert interpretation['scalar_requirement_verified'] is True
    assert interpretation['hourly_minimum_transform_verified'] is False
    assert interpretation['specialist_interpretation_review_required'] is True
    assert penb_verification_scope.reference_floor_minimum_notice_is_disclosed(
        rows['reference_ground_hourly_minimum'],interpretation)
    # A disclosed interpretation remains distinct from a verified method.
    assert scoped['calculation_methods_accepted'] is False and not scoped['can_issue']
    assert rows['ground']['status']=='verified_component_for_declared_scope'


def test_bgfinal_inactive_floor_minimum_does_not_create_an_extra_hourly_branch(current):
    from backend import penb_verification_scope
    cfg,compiled=current
    scalar=acceptance.envelope_observation(cfg,compiled)
    assert scalar['hourly_reference_minimum_active'] is False
    scoped=penb_verification_scope.report(cfg,compiled)
    rows={row['id']:row for row in scoped['components']}
    assert rows['uem']['status']=='verified_component_for_declared_scope'
    assert rows['reference_ground_hourly_minimum']['applicability']=='absent'
    assert rows['reference_ground_hourly_minimum']['status']=='not_applicable'
    assert scoped['reference_floor_minimum_interpretation']['active'] is False
    assert scoped['reference_floor_minimum_interpretation']['hourly_minimum_transform_verified'] is False
    assert rows['ground']['status']=='verified_component_for_declared_scope'


@pytest.mark.parametrize('damage',['wrong_id','generic_verified','absent','wrong_scope','missing_context',
    'scalar_not_verified','blocking','inactive','hourly_transform_promoted','specialist_review_waived',
    'numerical_operands_changed','issuer_promoted','unresolved_reasons'])
def test_only_the_specific_nonverified_fresh_interpretation_can_be_a_notice(large,damage):
    from backend import penb_verification_scope as scope
    cfg,compiled=large;review=scope.report(cfg,compiled)
    row=copy.deepcopy(next(r for r in review['components'] if r['id']==scope.REFERENCE_FLOOR_MINIMUM_ID))
    interpretation=copy.deepcopy(review['reference_floor_minimum_interpretation'])
    if damage=='wrong_id':row['id']='lighting'
    elif damage=='generic_verified':row['status']='verified_component_for_declared_scope'
    elif damage=='absent':row['applicability']='absent'
    elif damage=='wrong_scope':row['scope']='a_different_hourly_method'
    elif damage=='missing_context':interpretation={}
    elif damage=='scalar_not_verified':interpretation['scalar_requirement_verified']=False
    elif damage=='blocking':interpretation['blocking']=True
    elif damage=='inactive':interpretation['active']=False
    elif damage=='hourly_transform_promoted':interpretation['hourly_minimum_transform_verified']=True
    elif damage=='specialist_review_waived':interpretation['specialist_interpretation_review_required']=False
    elif damage=='numerical_operands_changed':interpretation['numerical_ground_operands_changed']=True
    elif damage=='issuer_promoted':interpretation['can_issue']=True
    elif damage=='unresolved_reasons':interpretation['reasons']=['unbound source']
    assert not scope.reference_floor_minimum_notice_is_disclosed(row,interpretation)


def _incomplete_case_readiness(cfg,compiled):
    """No fabricated8760 rows and no annual: retain real missing-result gates."""
    from backend import penb_completion
    return penb_completion.evaluate(cfg,compiled,{},dict(sections=[],
        signature_block=dict(specialist='',authorization_number='',signature='')))


def test_completion_returns_the_notice_but_preserves_every_other_missing_result_blocker(large):
    cfg,compiled=large;result=_incomplete_case_readiness(cfg,compiled)
    assert result['can_generate_complete_unsigned_penb'] is False
    assert result['can_issue'] is False
    assert len(result['notices'])==1
    notice=result['notices'][0]
    assert notice['id']=='reference_ground_hourly_minimum'
    assert notice['status']=='active_reference_floor_minimum_interpretation_disclosed'
    assert notice['blocking'] is False and notice['scalar_requirement_verified'] is True
    assert notice['hourly_minimum_transform_verified'] is False
    ids={r['id'] for r in result['blockers']}
    assert 'reference_ground_hourly_minimum' not in ids
    assert {'actual_case','actual_result_binding','protocol_inventory','annual_calendar_actual'}<=ids


@pytest.mark.parametrize('damage',['promoted_hourly_transform','forged_verified_status','another_component','missing_scalar_component'])
def test_completion_reproduces_context_and_never_treats_notice_as_generic_approval(large,monkeypatch,damage):
    from backend import penb_verification_scope as scope
    from backend import penb_active_scope as current_scope
    cfg,compiled=large;review=scope.report(cfg,compiled)
    if damage=='promoted_hourly_transform':review['reference_floor_minimum_interpretation']['hourly_minimum_transform_verified']=True
    elif damage=='forged_verified_status':next(r for r in review['components'] if r['id']==scope.REFERENCE_FLOOR_MINIMUM_ID)['status']='verified_component_for_declared_scope'
    elif damage=='another_component':next(r for r in review['components'] if r['id']=='lighting')['status']=scope.REFERENCE_FLOOR_MINIMUM_NOTICE
    elif damage=='missing_scalar_component':review['components']=[r for r in review['components'] if r['id']!='uem']
    # This is a completion-orchestration mutation, not a replacement source
    # evaluator inside the independently pinned legacy component proof.
    monkeypatch.setattr(current_scope,'report',lambda *a,**kw:copy.deepcopy(review))
    result=_incomplete_case_readiness(cfg,compiled);ids={r['id'] for r in result['blockers']}
    assert not result['can_generate_complete_unsigned_penb'] and not result['can_issue']
    if damage=='another_component':
        assert 'lighting' in ids
        assert len(result['notices'])==1  # exact legitimate notice is independent
    else:
        assert scope.REFERENCE_FLOOR_MINIMUM_ID in ids
        assert not result['notices']


def test_cached_notice_cannot_hide_missing_current_design_or_source_context(large):
    from backend import penb_verification_scope as scope
    original,compiled=large;cfg=original.model_copy(deep=True);compiled=copy.deepcopy(compiled)
    cached=acceptance.reference_floor_minimum_interpretation(original,compiled)
    cfg.envelope_design=None
    compiled['reference_floor_minimum_interpretation']=cached
    compiled['hourly_minimum_transform_verified']=True
    review=scope.report(cfg,compiled);rows={r['id']:r for r in review['components']}
    assert review['reference_floor_minimum_interpretation']['active'] is None
    assert rows[scope.REFERENCE_FLOOR_MINIMUM_ID]['status']=='input_context_missing'
    result=_incomplete_case_readiness(cfg,compiled)
    assert not result['notices']
    assert scope.REFERENCE_FLOOR_MINIMUM_ID in {r['id'] for r in result['blockers']}
    assert not result['can_generate_complete_unsigned_penb'] and not result['can_issue']


@pytest.mark.parametrize('removed',[{'reference_ground_hourly_minimum'},{'uem','reference_ground_hourly_minimum'}])
def test_ground_method_inventory_cannot_omit_the_derived_scalar_and_interpretation(large,monkeypatch,removed):
    from backend import penb_verification_scope as scope
    from backend import penb_active_scope as current_scope
    cfg,compiled=large;review=scope.report(cfg,compiled)
    review['components']=[row for row in review['components'] if row['id'] not in removed]
    monkeypatch.setattr(current_scope,'report',lambda *a,**kw:copy.deepcopy(review))
    result=_incomplete_case_readiness(cfg,compiled)
    assert 'method_inventory' in {row['id'] for row in result['blockers']}
    assert not result['can_generate_complete_unsigned_penb'] and not result['can_issue']
    assert not result['notices']


@pytest.mark.parametrize('state',['active','inactive','missing'])
def test_renderer_discloses_active_interpretation_without_promoting_the_saved_case(large,current,tmp_path,state):
    """Synthetic renderer-only composition; NOT a new large-building PENB run.

    The saved80m2 numerical output is unchanged. A real freshly derived scope
    from the authored largecountermodel exercises only the new PDF paragraph.
    """
    import hashlib
    import fitz
    from backend import penb_verification_scope as scope,penb_assessment_pdf
    source=ROOT/'artifacts/penb-ground-final-2026-10-26/full004/result.json'
    source_sha_before=hashlib.sha256(source.read_bytes()).hexdigest()
    result=json.loads(source.read_text())
    cfg,compiled=large if state=='active' else current
    if state=='missing':cfg=cfg.model_copy(deep=True);cfg.envelope_design=None
    result['verification_scope']=scope.report(cfg,compiled)
    result['project_name']='SYNTETICKÁ RENDEROVACÍ ZKOUŠKA – bez nového výpočtu velké budovy'
    before=json.dumps(result,sort_keys=True,ensure_ascii=False)
    readiness_before=copy.deepcopy(result.get('case_readiness'))
    path=tmp_path/('SYNTHETIC-render-only-'+state+'.pdf')
    penb_assessment_pdf.create(path,result)
    doc=fitz.open(path);text=' '.join(' '.join(p.get_text().split()) for p in doc);doc.close()
    heading='Aktivní referenční minimum podlahy - použitý výklad'
    if state=='active':
        assert heading in text
        assert 'bez dodatečné náhrady teplotou 5 °C či hodinového ořezu' in text
        assert 'samostatný hodinový převod minima se nevydává za ověřený' in text
        assert 'energetický specialista' in text
        assert result['verification_scope']['reference_floor_minimum_interpretation']['hourly_minimum_transform_verified'] is False
    else:assert heading not in text
    assert json.dumps(result,sort_keys=True,ensure_ascii=False)==before
    assert result.get('case_readiness')==readiness_before
    assert hashlib.sha256(source.read_bytes()).hexdigest()==source_sha_before


def test_sale_with_explicit_ground_checks_only_actual_and_classification(current):
    from backend.penb_requirements import Route

    cfg, compiled = current
    sale = cfg.model_copy(deep=True)
    sale.requirement_reference_regime = None
    sale.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=cfg.envelope_design.source_basis,purpose='existing_sale_or_rent',exemptions_claimed=False)
    result = acceptance.envelope_observation(sale,compiled)
    assert result['status'] == 'verified_component_for_declared_scope', result['reasons']
    assert set(result['cases']) == {'actual','classification'}
