"""Compose a fresh actual ventilation proof with the existing physical base."""
from copy import deepcopy
from pathlib import Path
from backend import epb_building,penb_verification_scope as scope
from backend.models import Document
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from test_penb_actual_ventilation_acceptance import _compiled_actual_fixture

def _rows(report):return {row['id']:row for row in report['components']}

def test_selected_actual_component_closes_only_the_supported_composed_rows():
    # The component-only fixture intentionally has an unreviewed prescribed
    # floor. Use the source-bound already-accepted ground/base case here;
    # the port itself must never promote that other prescribed boundary.
    folder=Path(__file__).resolve().parents[1]/'artifacts/penb-vzt-reference-2026-10-27/fixture-residential'
    cfg=Assessment.model_validate_json((folder/'configuration.json').read_text())
    doc=Document.model_validate_json((folder/'document.json').read_text())
    compiled=compile_project(doc,cfg)
    before=compiled['actual'].model_dump_json()
    report=scope.report(cfg,compiled)
    proof=report['actual_ventilation_acceptance']
    assert proof['status']=='verified_component_for_declared_scope'
    assert proof['phase']=='inputs_and_operator_only' and not proof['room_boundary_results_checked']
    rows=_rows(report)
    for key in ['mechanical_ventilation','actual_ventilation_port','thermal','passive_balanced_heat_recovery']:
        assert rows[key]['status']=='verified_component_for_declared_scope'
    composition=report['actual_ventilation_thermal_composition']
    assert composition['accepted'] and composition['existing_physical_base_verified']
    assert not composition['full_hourly_surface_state_reconstruction_claimed']
    assert not proof['whole_room_solver_verified'] and not proof['whole_AHU_method_accepted']
    assert not report['can_issue'] and not report['calculation_methods_accepted']
    assert compiled['actual'].model_dump_json()==before

def test_actual_port_does_not_accept_a_different_unreviewed_physical_base():
    _,cfg,compiled=_compiled_actual_fixture()
    changed=deepcopy(compiled);raw=changed['actual'].model_dump(mode='json')
    surface=raw['zones'][0]['surfaces'][0]
    surface.update(boundary='prescribed',sky_view=0.,solar_absorptance=0.,window_solar_transmittance=0.,
        monthly_boundary_c=[5.]*12,boundary_basis=deepcopy(raw['source_basis']))
    changed['actual']=epb_building.Building.model_validate(raw)
    report=scope.report(cfg,changed);rows=_rows(report)
    assert rows['actual_ventilation_port']['status']=='verified_component_for_declared_scope'
    assert rows['thermal']['status']=='method_evidence_missing'
    assert not report['actual_ventilation_thermal_composition']['accepted']

def test_stale_configuration_cannot_inherit_an_actual_or_thermal_PASS():
    _,cfg,compiled=_compiled_actual_fixture()
    cfg.zones[next(iter(cfg.zones))].fan_sfp_ws_m3+=1.
    compiled['actual_ventilation_acceptance']=dict(status='verified_component_for_declared_scope',accepted=True)
    report=scope.report(cfg,compiled);rows=_rows(report)
    assert report['actual_ventilation_acceptance']['status']=='input_context_missing'
    for key in ['mechanical_ventilation','thermal','passive_balanced_heat_recovery']:
        assert rows[key]['status']!='verified_component_for_declared_scope'
    assert not report['actual_ventilation_thermal_composition']['accepted']

def test_supplied_result_context_is_required_when_results_phase_is_requested():
    _,cfg,compiled=_compiled_actual_fixture()
    report=scope.report(cfg,compiled,system_cases={})
    assert report['actual_ventilation_acceptance']['phase']=='results'
    assert report['actual_ventilation_acceptance']['status']=='input_context_missing'
    assert not report['actual_ventilation_thermal_composition']['accepted']
