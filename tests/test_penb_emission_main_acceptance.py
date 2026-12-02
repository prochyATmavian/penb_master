"""Independent source-port arithmetic review with real native M2 books.

No vendor target or copied component annual total is an expected answer.
The analytic circuit has H(Top)=100/13W/K and all source temperatures constant.
"""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from backend import epb_building as m2
from backend import penb_emission_main as main
from backend import penb_emission_main_acceptance as review
from backend import penb_assessment_calc, penb_systems
from backend.models import Document, Room, Opening
from backend.penb_assessment_models import Generator
from backend.penb_project_adapter import compile_project
from backend.penb_requirements import Route
from backend.penb_normative import Basis
from penb_examples import candidate
from test_penb_emission_m2 import request as analytic_request, BASIS


@pytest.fixture(scope='module')
def case():
    source=analytic_request();physical=source.physical
    doc=Document(id='emission-acceptance-circuit',name='SYNTHETIC port witness',
        rooms=[Room(id='Z1',name='Analytic heating circuit',polygon=[(0,0),(5,0),(5,4),(0,4)],
            floor_boundary='outdoors',openings=[Opening(id='w',wall=0,offset=0,width=4,height=2.5,sill=0)])])
    cfg=candidate(doc);cfg.hot_water.enabled=False
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.9,
        distribution_efficiency=.9,emission_efficiency=1.,auxiliary_active_w=0.)
    cfg.zones['Z1'].heating_convective_fraction=1.
    cfg.zones['Z1'].hvac_gain_fraction_basis=Basis.model_validate(BASIS)
    cfg.heating_emission=main.HeatingEmission(method=main.METHOD,source_basis=BASIS,
        zone_id='Z1',period_id=source.emission.period_id,corrections=source.emission.corrections,
        nominal_useful_output_kw=1.,convective_fraction=1.,convective_fraction_basis=BASIS,
        auxiliary_absence_basis=BASIS,reference_policy=main.REFERENCE_POLICY,reference_policy_basis=BASIS)
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=BASIS,purpose='new_building_from_2022',exemptions_claimed=False)
    service_configuration=cfg.model_copy(update={'heating_emission':None},deep=True)
    service_compilation=compile_project(doc,service_configuration)
    # Replace the general building geometry by the independently derived
    # laboratory circuit. This tests the emission port, not a real building.
    compiled={'actual':physical,'services':service_compilation['services']}
    systems={}
    systems['actual']=penb_assessment_calc.coupled_systems(physical,compiled['services'],cfg)
    for key,role in [('reference','classification'),('reference_requirement','requirement')]:
        systems[key]=penb_assessment_calc.coupled_systems(physical,compiled['services'],cfg,
            is_reference=True,reference_purpose=role)
    return cfg,compiled,systems


def evaluate(case):
    return review.evaluate(*case)


def test_independent_port_review_checks_all3_native_annual_books(case,monkeypatch):
    # The overlay itself cannot rerun a PDE, service helper or completion helper.
    def forbidden(*args,**kwargs):pytest.fail('Read-only acceptance must not call production calculation helpers.')
    monkeypatch.setattr(m2,'calculate',forbidden)
    monkeypatch.setattr(main,'service_input',forbidden)
    monkeypatch.setattr(main.emission,'complete_hourly',forbidden)
    result=evaluate(case)
    assert result['selected_hourly_emission_component_verified'],result['reasons']
    assert result['actual_emission_arithmetic_verified']
    assert result['actual_source_and_native_binding_verified']
    assert result['actual_service_port_transfer_verified']
    assert result['actual_aggregate_kernel_transfer_verified']
    assert result['actual_recoverable_fixed_point_verified']
    assert result['reference_policy_verified']
    assert result['reference_targets_attained']
    assert result['actual_original_and_adjusted_targets_attained']
    assert set(result['references'])=={'classification','requirement'}
    assert result['actual_aggregate_kernel_transfer']['annual_gas_input_kwh']==pytest.approx(
        21.7*100/13*8.760/.9/.9,abs=1e-7)
    assert not result['whole_PENB_accepted'] and not result['can_issue']
    assert not result['upstream_M2_whole_method_accepted']


def test_input_phase_never_promotes_a_prepared_operator_to_result_acceptance(case,monkeypatch):
    cfg,compiled,_=case
    monkeypatch.setattr(m2,'calculate',lambda *a,**kw:pytest.fail('No solver in preview.'))
    r=review.evaluate(cfg,compiled)
    assert r['phase']=='input' and r['input_binding_verified']
    assert not r['selected_hourly_emission_component_verified']
    assert not r['can_issue']


@pytest.mark.parametrize('mutation',[
    'origin','canonical_adjusted','same_gain','physical_nominal','source_configuration',
    'original_need_total','required_hour','embedded_hour','annual_emission_total',
    'CSV_port','audit_effective_eta','audit_duplicate_loss','gas_annual','gas_hour',
    'reference_target','reference_eta','reference_generator_book','missing_requirement'])
def test_changed_source_port_or_actual_reference_service_cannot_pass(case,mutation):
    cfg,compiled,cases=deepcopy(case);a=cases['actual'];p=a['heating_emission_pair']
    if mutation=='origin':p['project_binding']['origin_before_service_recoveries_sha256']='f'*64
    elif mutation=='canonical_adjusted':a['thermal']=deepcopy(p['thermal_results']['adjusted'])
    elif mutation=='same_gain':p['physical_inputs']['adjusted']['zones'][0]['hours'][744]['internal_gains_w']+=1.
    elif mutation=='physical_nominal':compiled['actual'].zones[0].heating_capacity_w=2000.
    elif mutation=='source_configuration':cfg.heating_emission.corrections.control_accuracy_k+=.1
    elif mutation=='original_need_total':p['thermal_results']['original']['annual_heating_need_kwh']+=1.
    elif mutation=='required_hour':p['emission']['hourly'][100]['required_emission_input_kwh']+=.001
    elif mutation=='embedded_hour':p['emission']['hourly'][100]['embedded_loss_kwh']+=.001
    elif mutation=='annual_emission_total':p['emission']['totals']['emission_loss_kwh']+=1.
    elif mutation=='CSV_port':a['systems']['hourly'][100]['heating_emission_input_kwh']+=.001
    elif mutation=='audit_effective_eta':a['systems']['heating_emission_audit']['equivalent_efficiency']=1.
    elif mutation=='audit_duplicate_loss':a['systems']['heating_emission_audit']['emission_loss_added_as_room_gain']=True
    elif mutation=='gas_annual':a['systems']['carrier_end_uses_kwh']['gas']['heating']+=1.
    elif mutation=='gas_hour':a['systems']['hourly'][100]['heating_kwh']+=.001
    elif mutation=='reference_target':cases['reference']['physical_input'].zones[0].hours[744].heating_setpoint_c+=1.3
    elif mutation=='reference_eta':cases['reference']['systems']['heating_emission_reference_policy']['prescribed_emission_efficiency']=1.
    elif mutation=='reference_generator_book':cases['reference']['systems']['hourly'][100]['heating_kwh']+=.001
    else:cases.pop('reference_requirement')
    r=review.evaluate(cfg,compiled,cases)
    assert not r['selected_hourly_emission_component_verified']
    assert r['reasons'],mutation
    assert not r['can_issue']


def test_unsupported_upstream_does_not_erase_valid_emission_arithmetic(case):
    cfg,compiled,cases=deepcopy(case)
    cfg.heating_circuits=[SimpleNamespace(id='unsupported-detailed-network')]
    r=review.evaluate(cfg,compiled,cases)
    assert r['actual_emission_arithmetic_verified']
    assert r['actual_service_port_transfer_verified']
    assert not r['actual_aggregate_kernel_transfer_verified']
    assert not r['selected_hourly_emission_component_verified']
    assert any('aggregate_kernel_scope_excludes:heating_circuits' in v for v in r['reasons'])


def test_attainment_is_independent_for_both_targets_even_with_negative_increment(case):
    cfg,compiled,cases=case
    original=cases['actual']['physical_input']
    native=deepcopy(cases['actual']['thermal'])
    native['hourly'][0]['zones']['Z1']['operative_temperature_c']=19.9
    r=review._attainment(original,native)
    assert not r['attained'] and r['first_hour']==1 and r['maximum_shortfall_k']==pytest.approx(.1)
    # A lower target may be attained while the original source target was not.
    lower=original.model_copy(deep=True)
    lower.zones[0].hours[744].heating_setpoint_c=19.5
    assert review._attainment(lower,native)['attained']


def test_reference_unattained_target_is_not_accepted_as_complete3role_result(case):
    cfg,compiled,cases=deepcopy(case)
    cases['reference']['thermal']['hourly'][0]['zones']['Z1']['operative_temperature_c']=19.9
    result=review.evaluate(cfg,compiled,cases)
    assert result['actual_emission_arithmetic_verified']
    assert result['reference_policy_verified']
    assert not result['reference_targets_attained']
    assert not result['selected_hourly_emission_component_verified']
    assert 'reference_operative_target_not_attained' in result['reasons']


def test_arithmetic_success_cannot_promote_an_unattained_original_target(case):
    cfg,compiled,cases=deepcopy(case)
    actual=cases['actual'];pair=actual['heating_emission_pair']
    pair['thermal_results']['original']['hourly'][0]['zones']['Z1']['operative_temperature_c']=19.9
    pair['project_binding']['native_results_sha256']['original']=review._digest(pair['thermal_results']['original'])
    # Resealing an output fingerprint cannot override independently inspected
    # attained temperatures. Upstream M2 physical validation remains separate.
    result=review.evaluate(cfg,compiled,cases)
    assert result['actual_emission_arithmetic_verified'],result['reasons']
    assert result['actual_service_port_transfer_verified']
    assert not result['actual_original_and_adjusted_targets_attained']
    assert not result['selected_hourly_emission_component_verified']
    assert 'original_or_adjusted_operative_target_not_attained' in result['reasons']


def test_unconverged_returned_heat_cannot_be_accepted_by_an_arithmetic_success(case):
    cfg,compiled,cases=deepcopy(case)
    actual=cases['actual']
    actual['systems']['recoverable_zone_kwh']['Z1'][0]=.001
    actual['maximum_recoverable_iteration_difference_kwh']=.001
    result=review.evaluate(cfg,compiled,cases)
    assert result['actual_emission_arithmetic_verified']
    assert not result['actual_recoverable_fixed_point_verified']
    assert not result['selected_hourly_emission_component_verified']
    assert any('fixed_point_not_converged' in reason for reason in result['reasons'])


def test_omitted_optin_has_no_new_legacy_approval_flags():
    result=review.evaluate(SimpleNamespace(heating_emission=None),{})
    assert result==dict(applicable=False,not_applicable=True,phase='not_applicable',reasons=[],can_issue=False)
