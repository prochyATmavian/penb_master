"""National simplified route is separate from the unclosed detailed interface."""
from copy import deepcopy
import pytest
from backend import penb_solar_acceptance as accept
from backend import penb_verification_scope as scope
from backend.penb_assessment_models import Assessment
from backend.penb_solar_weather import DistantShading
from test_penb_solar_acceptance import _context, _config_hash, _authored_reports, SOURCE_BASIS

METHODS=('cz264_annex5_c5_simplified','iso52016_eq69_constant_direct_obstacle')


def test_C5a_choice_is_accepted_without_claiming_detailed_coefficient_identity():
    _,cfg,compiled,_=_context(METHODS[0])
    reviewed=scope.report(cfg,compiled)
    proof=reviewed['solar_acceptance']
    assert proof['status']=='verified_component_for_declared_scope'
    assert proof['legal_operator_choice_fully_verified'] is True
    assert proof['method_route']=='CZ264_Annex5_C5a_simplified_aggregate'
    assert proof['detailed_interface_required'] is False
    assert proof['national_operator_identity_independently_established'] is None
    assert proof['Annex_F_weighted_factor_identity_established'] is False
    assert proof['full_ISO_detailed_obstacle_choice_verified'] is False
    choice=proof['source_choice_review']
    assert choice['status']=='verified_for_bounded_C5a_aggregate_route'
    assert choice['coefficient_identity_claimed'] is False
    assert choice['accepts_full_detailed_Annex_F'] is False
    assert choice['accepts_heat_result'] is False
    rows=[r for r in reviewed['components'] if r['id']=='solar_obstacle_operator_definition']
    assert all(r['status']=='verified_component_for_declared_scope' for r in rows)


def test_literal_Eq69_operator_keeps_unclosed_detailed_interface_visible():
    _,cfg,compiled,_=_context(METHODS[1])
    reviewed=scope.report(cfg,compiled)
    proof=reviewed['solar_acceptance']
    assert proof['status']=='verified_component_for_declared_scope'
    assert proof['legal_operator_choice_fully_verified'] is False
    assert proof['method_route']=='ISO52016_literal_Eq69_constant_direct'
    assert proof['detailed_interface_required'] is True
    assert proof['source_choice_review']['status']=='not_accepted_for_detailed_interface'
    rows=[r for r in reviewed['components'] if r['id']=='solar_obstacle_operator_definition']
    assert len(rows)==1 and rows[0]['applicability']=='present'
    assert rows[0]['status']=='method_evidence_missing'


def test_C5_preview_never_claims_a_computed_or_complete_solar_result():
    _,cfg,compiled,_=_context(METHODS[0])
    proof=accept.evaluate(cfg,compiled)
    assert proof['legal_operator_choice_fully_verified'] is True
    assert proof['phase']=='inputs_and_operator_only'
    assert proof['heat_results_checked'] is False
    assert proof['whole_solar_method_accepted'] is False
    assert proof['whole_room_solver_verified'] is False
    assert proof['can_issue'] is False
    assert all('results' not in row for row in proof['observations_by_role'].values())


def test_C5_result_phase_requires_separate_heat_report_binding():
    cfg,compiled,cases=deepcopy(_authored_reports(METHODS[0]))
    proof=accept.evaluate(cfg,compiled,cases)
    assert proof['legal_operator_choice_fully_verified'] is True
    assert proof['phase']=='results' and proof['heat_results_checked'] is True
    assert proof['whole_solar_method_accepted'] is False
    assert proof['can_issue'] is False
    cases['actual']['thermal']['annual_balance']['transmitted_solar_kwh']+=1.
    rejected=accept.evaluate(cfg,compiled,cases)
    assert rejected['status']!='verified_component_for_declared_scope'
    assert rejected['legal_operator_choice_fully_verified'] is False
    assert rejected['heat_results_checked'] is False
    assert rejected['source_choice_review']['status']=='pending_current_operand_checks'


@pytest.mark.parametrize('mutation',['detailed_method','duplicate_geometry','source_scalar_mismatch','above075'])
def test_C5_source_choice_cannot_promote_rejected_operands_or_cached_approval(mutation):
    _,cfg,compiled,_=_context(METHODS[0])
    if mutation=='detailed_method':cfg.solar_evidence.method='iso52016_detailed'
    if mutation=='duplicate_geometry':
        cfg.element_shading={'window':DistantShading(method='iso52010_distant_method1',
            source_basis=SOURCE_BASIS,surface_base_height_m=0.,surface_vertical_height_m=2.,
            skyline=[dict(upper_azimuth_deg=360.,obstacle_height_m=1.,horizontal_distance_m=10.)])}
    if mutation=='source_scalar_mismatch':cfg.solar_evidence.fixed_shading_factor.value=.7
    if mutation=='above075':
        cfg.solar_evidence.fixed_shading_factor.value=.8
        cfg.fixed_shading_factor=.8
    compiled['configuration_sha256']=_config_hash(cfg)
    compiled['solar_accepted']=True
    compiled['legal_operator_choice_fully_verified']=True
    compiled['whole_solar_method_accepted']=True
    proof=accept.evaluate(cfg,compiled)
    assert proof['status']!='verified_component_for_declared_scope'
    assert proof['legal_operator_choice_fully_verified'] is False
    assert proof['heat_results_checked'] is False
    assert proof['whole_solar_method_accepted'] is False
    assert proof['can_issue'] is False


@pytest.mark.parametrize('method',[None,*METHODS])
def test_full_range_coefficient_only_for_explicit_ISO_definition(method):
    _,cfg,_,_=_context()
    raw=cfg.model_dump(mode='python');raw['fixed_shading_factor']=1.
    if method is None:raw['solar_evidence']=None
    else:
        raw['solar_evidence']['method']=method
        raw['solar_evidence']['fixed_shading_factor']['value']=1.
    if method=='iso52016_eq69_constant_direct_obstacle':
        parsed=Assessment.model_validate(raw)
        assert parsed.fixed_shading_factor==1.
    else:
        with pytest.raises(ValueError):Assessment.model_validate(raw)
