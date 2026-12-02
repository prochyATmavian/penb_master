"""Explicit natural0 and natural30 variants, without annual thermal solving.

Receiving air temperatures are authored component-test observations. Their
heat-transfer ledgers are assembled independently with Fraction arithmetic;
no physical-room or whole-reference result is approved by these fixtures.
"""
from copy import deepcopy
from fractions import Fraction
from functools import lru_cache
import hashlib

import pytest
from pydantic import ValidationError

from backend import penb_natural_reference_ventilation_acceptance as natural
from backend import penb_reference_ventilation as rv, penb_reference_calculation as reference, penb_systems
from backend.epb_building import Building
from backend.models import Document, Room
from backend.penb_project_adapter import compile_project
from test_penb_verification_scope import minimum


def basis(label):
    return dict(title='Synthetic natural reference source: '+label,edition='2026-10-28',
        locator=label,sha256=hashlib.sha256(label.encode()).hexdigest())


def choices(residential,operator):
    return natural.Selection.model_validate(dict(method=natural.METHOD,
        source_basis=basis('explicit_operator_variant'),choices={purpose:{'Z1':dict(
            purpose=purpose,zone_id='Z1',residential=residential,operator=operator,
            source_basis=basis(purpose+'_natural_typology_source'))}
            for purpose in ('classification','requirement')}))


def _observations(case,services,selection=None,purpose=None):
    """Exact receiving-temperature port oracle, not a thermal annual target."""
    hourly=[];net=[];monthly=[Fraction(0)]*12;audits={}
    for n in range(8760):
        hourly.append(dict(zones={z.id:dict(air_temperature_c=20.+(n%5)*.2,power_w=0.) for z in case.zones}))
    for zone in case.zones:
        service=services['zones'][zone.id]
        eta=(Fraction(3,10) if selection is not None and
            selection.choices[purpose][zone.id].operator==natural.CANDIDATE else Fraction(0))
        c=Fraction(str(zone.air_capacity_wh_m3k));recover=[];hygiene=[];outdoor=[]
        for n,h in enumerate(zone.hours[744:]):
            q=Fraction(str(service['outdoor_flow_m3_h'][n]));leak=Fraction(str(service['infiltration_flow_m3_h']))
            difference=Fraction(str(h.temperature_c))-Fraction(str(hourly[n]['zones'][zone.id]['air_temperature_c']))
            qh=c*q*(1-eta)*difference/1000;qi=c*leak*difference/1000;qr=-c*q*eta*difference/1000
            recover.append(qr);hygiene.append(qh);outdoor.append(qh+qi)
            monthly[h.month-1]+=qh+qi
        net.append(sum(outdoor,Fraction(0)))
        if zone.reference_ventilation_recovery is not None:
            audits[zone.id]=dict(eligible_annual_volume_m3=sum(service['outdoor_flow_m3_h']),
                physical_outdoor_annual_volume_m3=sum(service['outdoor_flow_m3_h'])+8760*service['infiltration_flow_m3_h'],
                recovered_heat_kwh=float(sum(recover,Fraction(0))),
                eligible_ventilation_net_heat_kwh=float(sum(hygiene,Fraction(0))),
                infiltration_recovered=False,hourly_heating_power_gate=False)
    return dict(input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        hours_calculated=8760,warmup_hours=744,hourly=hourly,
        source='Synthetic prescribed receiving air temperatures; not a thermal simulation or native vendor result.',
        boundary_flow_audit=dict(annual=dict(ventilation_net_kwh=float(sum(net,Fraction(0)))),
            monthly=[dict(month=m,ventilation_net_kwh=float(v)) for m,v in enumerate(monthly,1)]),
        reference_ventilation_recovery_audit=audits,can_issue=False)


@lru_cache(maxsize=3)
def fixture(residential=False,operator=natural.CANDIDATE):
    cfg,_=minimum.__wrapped__();cfg=cfg.model_copy(deep=True)
    cfg.requirement_reference_regime='existing_or_changed'
    cfg.hot_water.enabled=False;cfg.heating.auxiliary_active_w=0.
    cfg.zones['Z1'].residential=residential
    cfg.zones['Z1'].profile_id='Obyt1' if residential else 'Adm1'
    cfg.zones['Z1'].cooling_enabled=False
    cfg.zones['Z1'].mechanical_ventilation=False
    cfg.zones['Z1'].infiltration_air_changes=.1
    cfg.reference_ventilation_convention=rv.CurrentHeatingReferenceConvention(
        method=rv.CURRENT_METHOD,references={p:{'Z1':rv.ReferenceVentilationZoneFacts(
            purpose=p,zone_id='Z1',residential=residential,source_basis=basis(p+'_current_H_source'))}
            for p in ('classification','requirement')})
    doc=Document(id='natural_reference_component_fixture',name='SYNTHETIC natural reference',rooms=[
        Room(id='Z1',name='One natural zone',height=2.7,
            polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors')])
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='existing_or_changed',
        selection_policy=cfg.reference_selection_policy)
    selected=choices(residential,operator)
    if operator==natural.CANDIDATE:
        # Diagnostic H30 is built separately from the production BASIC0 path.
        for purpose,item in refs.items():
            raw=item['case'].model_dump(mode='json')
            for zone in raw['zones']:
                facts=cfg.reference_ventilation_convention.references[purpose][zone['id']]
                zone['reference_ventilation_recovery']=rv.current_heating_rule(facts).model_dump(mode='json')
                flows=compiled['services']['zones'][zone['id']]['outdoor_flow_m3_h']
                for n,h in enumerate(zone['hours']):h['reference_ventilation_airflow_m3_h']=flows[(n-744)%8760]
            item['case']=Building.model_validate(raw)
    cases={}
    for role,case,purpose in [('actual',compiled['actual'],None),
            ('reference',refs['classification']['case'],'classification'),
            ('reference_requirement',refs['requirement']['case'],'requirement')]:
        observations=_observations(case,compiled['services'],selected if purpose else None,purpose)
        system=penb_systems.calculate(observations,compiled['services'],cfg,
            **(dict(reference=True,reference_purpose=purpose) if purpose else {}))
        cases[role]=dict(physical_input=case,thermal=observations,systems=system)
    return cfg,compiled,refs,selected,cases


def evaluate(args,results=True):
    cfg,compiled,refs,selected,cases=args
    return natural.evaluate(cfg,compiled,refs,selected,system_cases=cases if results else None)


@pytest.mark.parametrize('operator',[natural.BASIC,natural.CANDIDATE])
def test_nonres_natural0_passes_and_h30_is_diagnostic_only(operator):
    result=evaluate(fixture(False,operator))
    assert result['operator_verified'] and result['results_checked']
    basic=operator==natural.BASIC
    assert result['normative_physical_BASIC_operator_verified']==basic
    assert result['legal_reference_application_verified']==basic
    assert len(result['operator_proof_sha256'])==64
    if basic:
        assert result['status']=='verified_component_for_declared_scope'
        assert result['accepted_scope_sha256']==result['operator_proof_sha256']
        assert not result['reasons']
    else:
        assert result['status']=='method_evidence_missing' and result['accepted_scope_sha256'] is None
        assert result['reasons'][0]['code']=='natural_reference_H30_outside_mechanical_scope'
    assert not result['candidate_H30_is_nominal_product_efficiency']
    assert not result['AHU_or_fan_installation_created'] and not result['main_reference_builder_modified']
    assert not result['whole_reference_accepted'] and not result['actual_thermal_method_accepted'] and not result['can_issue']


def test_residential_natural0_is_accepted_without_asking_unused_nonres30_question():
    result=evaluate(fixture(True,natural.BASIC))
    assert result['operator_verified'] and result['results_checked']
    assert result['normative_physical_BASIC_operator_verified']
    assert result['legal_reference_application_verified']
    assert result['status']=='verified_component_for_declared_scope'
    assert result['reasons']==[] and len(result['accepted_scope_sha256'])==64
    assert not result['whole_reference_accepted'] and not result['can_issue']


def test_input_operator_phase_is_not_a_results_receipt():
    result=evaluate(fixture(True,natural.BASIC),results=False)
    assert result['phase']=='inputs_and_operator_only'
    assert result['operator_verified'] and not result['results_checked']


def test_zero_and30_preserve_infiltration_and_have_no_fans_even_with_unused_fan_count_field():
    zero=evaluate(fixture(False,natural.BASIC));thirty=evaluate(fixture(False,natural.CANDIDATE))
    for role in ['reference','reference_requirement']:
        a=zero['observations_by_role'][role]['results'];b=thirty['observations_by_role'][role]['results']
        za,zb=a['zones']['Z1'],b['zones']['Z1']
        assert a['fan_electricity_kwh']==b['fan_electricity_kwh']==0.
        assert zb['eligible_net_heat_kwh']==pytest.approx(.7*za['eligible_net_heat_kwh'],rel=1e-12)
        assert zb['unrecovered_infiltration_net_heat_kwh']==za['unrecovered_infiltration_net_heat_kwh']
        assert b['ventilation_net_kwh']==pytest.approx(za['eligible_net_heat_kwh']*.7+za['unrecovered_infiltration_net_heat_kwh'],rel=1e-12)
    cfg,compiled,_,_,_=fixture(False,natural.BASIC)
    assert cfg.zones['Z1'].fan_count>0  # unused schema field is not equipment
    assert compiled['services']['zones']['Z1']['mechanical_flow_m3_h']==[0.]*8760


@pytest.mark.parametrize('change',['actual_q','infiltration','reference_q','eligible_infiltration','Cvol','current_lag','missing_role',
    'typology','clock_bool','clock_sequence','fake_fan_source','actual_mechanical','source_fact','changed_control',
    'changed_profile','changed_infiltration_setting'])
def test_stale_wrong_or_fictitious_source_and_hourly_operators_are_rejected(change):
    args=deepcopy(fixture(False,natural.CANDIDATE));cfg,compiled,refs,selected,cases=args
    if change=='actual_q':compiled['actual'].zones[0].hours[744].airflow_m3_h+=1.
    elif change=='infiltration':compiled['services']['zones']['Z1']['infiltration_flow_m3_h']+=1.
    elif change=='reference_q':refs['classification']['case'].zones[0].hours[744].airflow_m3_h+=1.
    elif change=='eligible_infiltration':refs['classification']['case'].zones[0].hours[744].reference_ventilation_airflow_m3_h+=1.
    elif change=='Cvol':refs['classification']['case'].zones[0].air_capacity_wh_m3k=.34
    elif change=='current_lag':refs['classification']['case'].zones[0].reference_ventilation_recovery.extract_temperature_basis='previous_hour_air'
    elif change=='missing_role':refs.pop('requirement')
    elif change=='typology':selected.choices['classification']['Z1'].residential=True
    elif change=='clock_bool':refs['classification']['case'].zones[0].hours[744].month=True
    elif change=='clock_sequence':refs['classification']['case'].zones[0].hours[745].hour_ending=1
    elif change=='fake_fan_source':cfg.reference_ventilation_convention.references['classification']['Z1'].fan_design=rv.ReferenceFanDesign(
        nominal_flow_m3_h=100.,fan_count=2,source_basis=basis('invented_fan'))
    elif change=='actual_mechanical':cfg.zones['Z1'].mechanical_ventilation=True
    elif change=='changed_control':cfg.zones['Z1'].cooling_enabled=True
    elif change=='changed_profile':cfg.zones['Z1'].profile_id='Obyt1'
    elif change=='changed_infiltration_setting':cfg.zones['Z1'].infiltration_air_changes=.2
    elif change=='source_fact':refs['classification']['case'].zones[0].reference_ventilation_recovery.source_basis.sha256='0'*64
    result=evaluate(args)
    assert not result['operator_verified'] and not result['results_checked']
    assert not result['legal_reference_application_verified'] and result['accepted_scope_sha256'] is None


@pytest.mark.parametrize('change',['thermal_sha','missing_hours','air_nan','recovery_total','eligible_total','boundary_month',
    'fan_hour','fan_carrier','fan_month','fan_nominal','system_clock','missing_result_role','missing_carriers','monthly_carriers'])
def test_result_receipt_checks_signed_heat_zero_fan_and_exact_current_role_binding(change):
    args=deepcopy(fixture(False,natural.CANDIDATE));cfg,compiled,refs,selected,cases=args
    row=cases['reference']
    if change=='thermal_sha':row['thermal']['input_sha256']='0'*64
    elif change=='missing_hours':row['thermal']['hourly'].pop()
    elif change=='air_nan':row['thermal']['hourly'][0]['zones']['Z1']['air_temperature_c']=float('nan')
    elif change=='recovery_total':row['thermal']['reference_ventilation_recovery_audit']['Z1']['recovered_heat_kwh']+=1.
    elif change=='eligible_total':row['thermal']['reference_ventilation_recovery_audit']['Z1']['eligible_annual_volume_m3']+=1.
    elif change=='boundary_month':row['thermal']['boundary_flow_audit']['monthly'][0]['ventilation_net_kwh']+=1.
    elif change=='fan_hour':row['systems']['hourly'][0]['ventilation_kwh']=.1
    elif change=='fan_carrier':row['systems']['carrier_end_uses_kwh']['electricity']['ventilation']=.1
    elif change=='fan_month':row['systems']['monthly'][0]['end_uses']['ventilation']=.1
    elif change=='fan_nominal':row['systems']['reference_ventilation_fan_audit']['Z1']['nominal_flow_m3_h']=100.
    elif change=='system_clock':row['systems']['hourly'][0]['hour_of_year']=True
    elif change=='missing_result_role':cases.pop('reference_requirement')
    elif change=='missing_carriers':row['systems']['carrier_end_uses_kwh']={}
    elif change=='monthly_carriers':row['systems']['monthly'][0]['carrier_end_uses_kwh']={}
    result=evaluate(args)
    assert not result['operator_verified'] and not result['results_checked']
    assert result['status']=='input_context_missing' and result['accepted_scope_sha256'] is None


def test_unused_requirement_reference_is_not_a_condition_of_residential0():
    args=deepcopy(fixture(True,natural.BASIC));cfg,compiled,refs,selected,cases=args
    cfg.requirement_reference_regime=None
    refs.pop('requirement');selected.choices.pop('requirement');cases.pop('reference_requirement')
    result=evaluate(args)
    assert result['required_purposes']==['classification']
    assert result['results_checked'] and result['legal_reference_application_verified']


def test_typology_source_choice_is_not_an_approval_boolean():
    raw=choices(False,natural.BASIC).model_dump(mode='json')
    raw['legal_reference_application_verified']=True
    with pytest.raises(ValidationError):natural.Selection.model_validate(raw)
    raw=choices(False,natural.BASIC).model_dump(mode='json')
    raw['choices']['classification']['Z1'].pop('source_basis')
    with pytest.raises(ValidationError):natural.Selection.model_validate(raw)
    raw=choices(False,natural.CANDIDATE).model_dump(mode='json')
    raw['choices']['classification']['Z1']['residential']=True
    with pytest.raises(ValidationError):natural.Selection.model_validate(raw)


def test_cached_pass_fields_cannot_promote_candidate_into_legal_natural_reference():
    args=deepcopy(fixture(False,natural.CANDIDATE))
    args[1]['accepted_scope_sha256']='f'*64
    args[4]['reference']['thermal']['natural_reference_acceptance']=dict(can_issue=True,legal_reference_application_verified=True)
    result=evaluate(args)
    assert result['operator_verified'] and result['results_checked']
    assert not result['legal_reference_application_verified'] and not result['can_issue']
