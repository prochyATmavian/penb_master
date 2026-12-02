"""Independent monthly emission oracle and source/result mutation witnesses."""
from copy import deepcopy
import math
from types import SimpleNamespace

import pytest

from backend import epb_building as m2
from backend import penb_emission15316 as emission
from backend import penb_emission_main as main
from backend import penb_emission_period_main as period
from backend import penb_emission_period_acceptance as review
from backend import penb_assessment_calc
from backend.models import Document, Room, Opening
from backend.penb_assessment_models import Generator
from backend.penb_normative import Basis
from backend.penb_project_adapter import compile_project
from backend.penb_requirements import Route
from penb_examples import candidate
from test_penb_emission_m2 import request as analytic_request, BASIS


def input_case():
    source=analytic_request();physical=source.physical
    doc=Document(id='monthly-emission-analytic-circuit',name='SYNTHETIC monthly port witness',
        rooms=[Room(id='Z1',name='Analytic heating circuit',polygon=[(0,0),(5,0),(5,4),(0,4)],
            floor_boundary='outdoors',openings=[Opening(id='w',wall=0,offset=0,width=4,height=2.5,sill=0)])])
    cfg=candidate(doc);cfg.hot_water.enabled=False
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.9,
        distribution_efficiency=.9,emission_efficiency=1.,auxiliary_active_w=0.)
    cfg.zones['Z1'].heating_convective_fraction=1.
    cfg.zones['Z1'].hvac_gain_fraction_basis=Basis.model_validate(BASIS)
    cfg.heating_emission=main.HeatingEmission(method=main.PERIOD_METHOD,source_basis=BASIS,
        zone_id='Z1',period_id=source.emission.period_id,corrections=source.emission.corrections,
        nominal_useful_output_kw=1.,convective_fraction=1.,convective_fraction_basis=BASIS,
        auxiliary_absence_basis=BASIS,reference_policy=main.REFERENCE_POLICY,reference_policy_basis=BASIS)
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='new_building_from_2022',exemptions_claimed=False)
    service_cfg=cfg.model_copy(update={'heating_emission':None},deep=True)
    compiled={'actual':physical,'services':compile_project(doc,service_cfg)['services']}
    return cfg,compiled


@pytest.fixture(scope='module')
def case():
    cfg,compiled=input_case();physical=compiled['actual'];services=compiled['services']
    cases={'actual':penb_assessment_calc.coupled_systems(physical,services,cfg)}
    for key,role in [('reference','classification'),('reference_requirement','requirement')]:
        cases[key]=penb_assessment_calc.coupled_systems(physical,services,cfg,
            is_reference=True,reference_purpose=role)
    return cfg,compiled,cases


def test_independent_review_uses_one_original_M2_and_all8_period_terms(case,monkeypatch):
    def forbidden(*a,**k):pytest.fail('Read-only acceptance cannot call a production calculation helper.')
    for module,name in [(m2,'calculate'),(main,'service_input'),(period,'service_input'),
            (period,'prepare_request'),(period,'build_book'),(emission,'calculate_period')]:
        monkeypatch.setattr(module,name,forbidden)
    result=review.evaluate(*case)
    assert result['selected_monthly_emission_component_verified'],result['reasons']
    assert result['selected_emission_component_verified']
    assert not result['selected_hourly_emission_component_verified']
    assert not result['literal_hourly_Eq20_verified']
    assert result['hourly_allocation_is_accounting_only']
    assert result['monthly_intervals_verified']==12 and result['original_M2_calls_verified']==1
    assert set(result['references'])=={'classification','requirement'}
    base=20.*100/13*8.760
    required=base*(1.+1.7/21.7)
    assert result['actual_aggregate_kernel_transfer']['annual_gas_input_kwh']==pytest.approx(required/.81,abs=1e-7)
    assert not result['whole_PENB_accepted'] and not result['can_issue']


def test_input_phase_is_not_result_acceptance(case,monkeypatch):
    monkeypatch.setattr(m2,'calculate',lambda *a,**k:pytest.fail('No PDE in preview.'))
    result=review.evaluate(*case[:2])
    assert result['input_binding_verified'] and result['phase']=='input'
    assert not result['selected_emission_component_verified'] and not result['can_issue']


@pytest.mark.parametrize('mutation',[
    'month_mean','month_delta','month_input','hour_input','hour_embedded','hour_clock',
    'all_months','total_need','total_loss','request','origin','source','physical',
    'calls','native_binding','physics_label','audit_eta','audit_double','audit_source',
    'CSV_port','gas_hour','gas_annual','recovery','reference_eta','reference_heat','missing_requirement'])
def test_mutated_native_month_book_allocation_or_reference_never_passes(case,mutation):
    cfg,compiled,cases=deepcopy(case);actual=cases['actual'];book=actual['heating_emission_pair']
    if mutation=='month_mean':book['emission']['periods'][0]['mean_outdoor_temperature_c']+=.01
    elif mutation=='month_delta':book['emission']['periods'][0]['increment_k']+=.01
    elif mutation=='month_input':book['emission']['periods'][0]['required_emission_input_kwh']+=.01
    elif mutation=='hour_input':book['emission']['hourly'][0]['required_emission_input_kwh']+=.01
    elif mutation=='hour_embedded':book['emission']['hourly'][0]['embedded_loss_kwh']+=.01
    elif mutation=='hour_clock':book['emission']['hourly'][0]['hour_of_year']=2
    elif mutation=='all_months':book['emission']['periods'].pop()
    elif mutation=='total_need':book['emission']['totals']['original_M2_output_kwh']+=.01
    elif mutation=='total_loss':book['emission']['totals']['emission_loss_kwh']+=.01
    elif mutation=='request':book['input_sha256']='f'*64
    elif mutation=='origin':book['project_binding']['origin_before_service_recoveries_sha256']='f'*64
    elif mutation=='source':cfg.heating_emission.corrections.embedded_k+=.01
    elif mutation=='physical':book['physical_inputs']['original']['zones'][0]['hours'][744]['internal_gains_w']+=1.
    elif mutation=='calls':book['source_receipt']['native_M2_calls']=2
    elif mutation=='native_binding':book['thermal_results']['original']['annual_heating_need_kwh']+=1.
    elif mutation=='physics_label':book['emission']['hourly_embedded_loss_prediction']=True
    elif mutation=='audit_eta':actual['systems']['heating_emission_audit']['equivalent_efficiency']=1.
    elif mutation=='audit_double':actual['systems']['heating_emission_audit']['emission_loss_added_as_room_gain']=True
    elif mutation=='audit_source':actual['systems']['heating_emission_audit']['configuration_emission_sha256']='f'*64
    elif mutation=='CSV_port':actual['systems']['hourly'][0]['heating_emission_input_kwh']+=.01
    elif mutation=='gas_hour':actual['systems']['hourly'][0]['heating_kwh']+=.01
    elif mutation=='gas_annual':actual['systems']['carrier_end_uses_kwh']['gas']['heating']+=1.
    elif mutation=='recovery':actual['systems']['recoverable_zone_kwh']['Z1'][0]=.001
    elif mutation=='reference_eta':cases['reference']['systems']['heating_emission_reference_policy']['prescribed_emission_efficiency']=1.
    elif mutation=='reference_heat':cases['reference']['systems']['hourly'][0]['heating_kwh']+=1.
    else:cases.pop('reference_requirement')
    result=review.evaluate(cfg,compiled,cases)
    assert not result['selected_emission_component_verified'],mutation
    assert result['reasons'] and not result['can_issue']


@pytest.mark.parametrize('mutation',['PV','battery','immersion','recovery','auxiliary','setpoint'])
def test_independent_input_eligibility_rejects_nonmonthly_or_unowned_operators(case,mutation):
    cfg,compiled,_=deepcopy(case)
    if mutation=='PV':cfg.pv.capacity_kwp=1.
    elif mutation=='battery':cfg.pv.battery_kwh=1.
    elif mutation=='immersion':cfg.pv.immersion_kw=1.
    elif mutation=='recovery':cfg.heating.recoverable_distribution_fraction=.1
    elif mutation=='auxiliary':cfg.heating.auxiliary_active_w=10.
    else:compiled['actual'].zones[0].hours[745].heating_setpoint_c=19.
    result=review.evaluate(cfg,compiled)
    assert not result.get('input_binding_verified',False)
    assert not result['selected_emission_component_verified'] and result['reasons']


def test_monthly_original_target_shortfall_cannot_be_resealed_as_success(case):
    cfg,compiled,cases=deepcopy(case);actual=cases['actual'];book=actual['heating_emission_pair']
    book['thermal_results']['original']['hourly'][0]['zones']['Z1']['operative_temperature_c']=19.9
    book['project_binding']['native_results_sha256']['original']=review.common._digest(book['thermal_results']['original'])
    result=review.evaluate(cfg,compiled,cases)
    assert result['actual_emission_arithmetic_verified'],result['reasons']
    assert not result['actual_original_target_attained']
    assert not result['selected_emission_component_verified']


def test_hourly_singular_warm_load_is_retained_in_monthly_book_without_clamp():
    cfg,compiled=input_case();zone=compiled['actual'].zones[0]
    zone.hours[744].temperature_c=21.3
    heat=[.2]*8760
    periods,rows=review._expected(zone,heat,cfg.heating_emission)
    mean=21.3/744
    assert periods[0]['mean_outdoor_temperature_c']==pytest.approx(mean)
    assert rows[0]['original_M2_output_kwh']==.2
    assert rows[0]['embedded_loss_kwh']==pytest.approx(.2*.4/(21.7-mean))
    assert math.isfinite(rows[0]['required_emission_input_kwh'])
    assert math.fsum(r['required_emission_input_kwh'] for r in rows[:744])==pytest.approx(periods[0]['required_emission_input_kwh'])


def test_monthly_numerator_owns_both_intermittent_components_and_embedded_once():
    cfg,compiled=input_case();corrections=cfg.heating_emission.corrections
    corrections.intermittent_emitter_k=-.2
    corrections.intermittent_control_k=-.1
    periods,rows=review._expected(compiled['actual'].zones[0],[.2]*8760,cfg.heating_emission)
    assert periods[0]['increment_k']==pytest.approx(1.4)
    assert periods[0]['equivalent_indoor_temperature_c']==pytest.approx(21.4)
    assert periods[0]['emission_loss_kwh']==pytest.approx(.2*744*1.4/21.4)
    assert rows[0]['embedded_loss_kwh']==pytest.approx(.2*.4/21.4)


def test_zero_month_does_not_divide_zero_or_invent_a_heating_load():
    cfg,compiled=input_case();zone=compiled['actual'].zones[0]
    for hour in zone.hours:hour.temperature_c=21.7
    periods,rows=review._expected(zone,[0.]*8760,cfg.heating_emission)
    assert all(row['required_emission_input_kwh']==0. for row in rows)
    assert all(row['emission_loss_kwh']==0. for row in periods)
    with pytest.raises(ValueError,match='monthly_positive_output_denominator'):
        review._expected(zone,[.2]*8760,cfg.heating_emission)


def test_no_optin_preserves_old_not_applicable_shape():
    assert review.evaluate(SimpleNamespace(heating_emission=None),{})==dict(
        applicable=False,not_applicable=True,phase='not_applicable',reasons=[],can_issue=False)
