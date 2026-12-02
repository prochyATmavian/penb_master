"""Real compiler/scope integration without annual thermal solver calls."""
import json
from pathlib import Path
import pytest
from backend.models import Document
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from backend import penb_verification_scope as scope, penb_assessment_calc as calc
from backend import penb_reference_ventilation as rv

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture(scope='module',params=['residential','nonresidential'])
def case(request):
    folder=ROOT/'artifacts/penb-vzt-reference-2026-10-27'/('fixture-'+request.param)
    cfg=Assessment.model_validate_json((folder/'configuration.json').read_text())
    doc=Document.model_validate_json((folder/'document.json').read_text())
    return cfg,compile_project(doc,cfg)

def test_live_scope_reconstructs_reference_without_substituting_for_actual_component_proof(case):
    cfg,compiled=case
    before=compiled['actual'].model_dump_json()
    report=scope.report(cfg,compiled)
    review=report['reference_ventilation_acceptance']
    assert review['status']=='verified_component_for_declared_scope'
    assert review['phase']=='inputs_and_operator_only' and not review['fan_results_checked']
    assert review['required_purposes']==['classification','requirement']
    rows={r['id']:r for r in report['components']}
    for key in ['reference_H_coefficient','reference_ventilation','reference_ventilation_fans']:
        assert rows[key]['status']=='verified_component_for_declared_scope'
    if cfg.zones['Z1'].passive_balanced_heat_recovery is not None:
        # The later actual-native proof is separately source-recomputed;
        # its acceptance must never be attributed to this reference proof.
        assert report['actual_ventilation_acceptance']['status']=='verified_component_for_declared_scope'
        for key in ['mechanical_ventilation','thermal']:
            assert rows[key]['status']=='verified_component_for_declared_scope'
    else:
        for key in ['mechanical_ventilation','thermal']:
            assert rows[key]['status']!='verified_component_for_declared_scope'
    assert rows['systems']['status']!='verified_component_for_declared_scope'
    gaps={r['id'] for r in calc.verification_gaps(cfg,compiled)}
    assert not {'reference_ventilation','reference_ventilation_fans'} & gaps
    assert ('thermal' in gaps)==(cfg.zones['Z1'].passive_balanced_heat_recovery is None)
    assert 'systems' in gaps
    assert not report['calculation_methods_accepted'] and not report['can_issue']
    assert compiled['actual'].model_dump_json()==before

def test_missing_nominal_source_cannot_be_replaced_by_report_G_or_a_cached_PASS(case):
    cfg,compiled=case
    changed=cfg.model_copy(deep=True)
    changed.reference_ventilation_convention.references['classification']['Z1'].fan_design=None
    forged=dict(compiled,reference_ventilation_acceptance=dict(status='verified_component_for_declared_scope'))
    review=scope.report(changed,forged)['reference_ventilation_acceptance']
    assert review['status']=='input_context_missing'
    assert any(r['code']=='missing_nominal_fan_source' for r in review['reasons'])

def test_operator_and_nameplate_are_discoverable_without_an_approval_switch():
    contract=rv.contract()
    assert contract['profile_peak_is_not_nominal'] and contract['equipment_G_is_reporting_only']
    assert contract['annual_H_coefficient']['is_nominal_product_efficiency'] is False
    assert contract['annual_H_coefficient']['nonresidential']==.3
    assert set(contract['schema']['properties'])=={'method','references'}
    assert not contract['can_issue']
