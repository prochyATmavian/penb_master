"""Current cooling conversion, source contracts and independent role ledgers.

Synthetic current typed thermal cases supply the room loads. These tests do
not accept a national actual seasonal-EER choice, a cooling room solver, an
active AHU, a vendor calculation or a complete PENB.
"""
from copy import deepcopy
from fractions import Fraction
import hashlib

import pytest
from pydantic import ValidationError

from backend import epb_building, penb_cooling_acceptance as acceptance, penb_systems
from backend.models import Document, Room
from backend.penb_project_adapter import compile_project
from test_penb_verification_scope import minimum


def basis(label):
    return dict(title='Synthetic cooling source facts: '+label,edition='2026-10-28',
        locator=label,sha256=hashlib.sha256(label.encode()).hexdigest())


def evidence():
    return acceptance.CoolingEvidence.model_validate(dict(method=acceptance.METHOD,
        input_basis=basis('annual_sensible_cooling_contract'),
        actual=dict(equipment_id='one-electric-compressor',equipment_basis=basis('equipment'),
            generator_kind='electric_vapour_compression',carrier='electricity',
            factor_kind='declared_seasonal_operating_EER',seasonal_eer=3.908,
            factor_basis=basis('supplied_seasonal_EER_not_a_normative_lookup'),
            operating_conditions_basis=basis('seasonal_operating_conditions'),
            assigned_service_fraction=1.,allocation_basis=basis('single_source_full_service_allocation'),
            electricity_boundary='compressor_and_all_internal_cooling_auxiliaries_in_seasonal_EER',
            auxiliary_boundary='no_external_cooling_auxiliaries',auxiliary_basis=basis('zero_external_auxiliaries'),
            room_service='sensible_only',humidity_control='none',active_supply_air_cooling_coils='none',
            free_cooling='none',other_cooling_sources='none',equipment_scope_basis=basis('supported_equipment_scope')),
        losses=dict(distribution_efficiency=.90,distribution_boundary='inside_system_boundary',
            distribution_basis=basis('distribution_aggregate'),emission_efficiency=.86,
            emission_basis=basis('emission_aggregate'),
            loss_model='seasonal_constant_additional_cooling_load_no_room_feedback'),
        contexts={role:dict(role=role,zone_id='Z1',source_basis=basis(role+'_separate_case_source'),
            calendar='hourly_nonleap_2001_no_DST',calendar_basis=basis(role+'_calendar'),
            warmup='repeat_final_744_hours',room_humidity_service='absent') for role in acceptance.ROLES}))


def average_evidence():
    """Synthetic documented mean powers, not powers normalized from a label."""
    raw=evidence().model_dump(mode='json')
    raw['average_factor_A25']=dict(
        method_choice='CSN730331-1:2020-A2-simplified-A25-constant-mean-ratio',
        equipment_id='one-electric-compressor',
        power_source_kind='documented_mean_output_and_mean_input_for_typical_operation',
        averaging_period_id='synthetic_same_typical_operating_period',averaging_hours=1500.,
        averaging_definition='same_operating_period_conditions_and_time_weighting_for_both_mean_powers',
        period_basis=basis('mean_power_period_1500h'),operating_conditions_basis=basis('mean_power_common_typical_conditions'),
        average_cooling_output_kw=9.77,
        output_boundary='useful_cooling_at_generator_outlet_before_distribution_and_emission',
        average_cooling_output_basis=basis('documented_mean_output_9.77kW'),
        average_electric_input_kw=2.5,
        input_boundary='generator_electricity_including_declared_internal_auxiliaries_excluding_external_A26',
        average_electric_input_basis=basis('documented_mean_generator_input_2.5kW'))
    raw['auxiliary_boundary_A26']=dict(
        method='CSN730331-1:2020-A2-4-A26-mean-power-times-operating-time',
        source_basis=basis('four_A26_ownership_categories'),
        categories=[dict(category=category,
            ownership='included_in_A25_generator_input' if category=='condenser_cooling' else 'external_A26',
            averaging_period_id='synthetic_same_typical_operating_period',
            power_definition='average_electrical_power_over_device_operating_time',
            average_power_w=200. if category=='condenser_cooling' else 0.,
            power_basis=basis(category+'_source_average_power'),
            operating_hours=1000. if category=='condenser_cooling' else 0.,
            operating_time_basis=basis(category+'_source_operating_time'),
            ownership_basis=basis(category+'_source_inside_or_external_boundary'))
            for category in acceptance.AUXILIARY_CATEGORIES])
    return acceptance.CoolingEvidence.model_validate(raw)


@pytest.fixture(scope='module')
def chain():
    cfg,_=minimum.__wrapped__()
    cfg=cfg.model_copy(deep=True)
    cfg.hot_water.enabled=False
    cfg.heating.auxiliary_active_w=0.
    cfg.cooling_eer=3.908;cfg.cooling_distribution=.90;cfg.cooling_emission=.86
    cfg.zones['Z1'].cooling_enabled=True
    cfg.zones['Z1'].residential=False
    doc=Document(id='synthetic-cooling-audit',name='SYNTHETIC cooling seasonal account',rooms=[
        Room(id='Z1',name='Synthetic single room',height=2.7,
            polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors')])
    compiled=compile_project(doc,cfg)
    services=deepcopy(compiled['services'])
    services['zones']['Z1']['residential']=False
    for key in ['lighting_kwh','reference_lighting_kwh','mechanical_flow_m3_h','dhw_l']:
        services['zones']['Z1'][key]=[0.]*8760
    cases={}
    for role,key,outdoor in [('actual','actual',36.),('classification','reference',33.),
            ('requirement','reference_requirement',30.)]:
        case=compiled['actual'].model_copy(deep=True)
        case.name='Synthetic independently supplied room cooling: '+role
        for h in case.zones[0].hours:
            h.temperature_c=outdoor;h.internal_gains_w=500.
            h.heating_setpoint_c=20.;h.cooling_setpoint_c=26.
            h.heating_enabled=True;h.cooling_enabled=True
        # Explicitly repeat December after changing source-independent annual
        # conditions; no hidden nonexistent dates or warmup omission.
        case.zones[0].hours[:744]=[h.model_copy(deep=True) for h in case.zones[0].hours[-744:]]
        case=epb_building.Building.model_validate(case.model_dump(mode='python'))
        thermal=epb_building.calculate(case,include_hourly=True)
        systems=penb_systems.calculate(thermal,services,cfg,
            **({} if role=='actual' else dict(reference=True,reference_purpose=role)))
        cases[key]=dict(case=case,thermal=thermal,systems=systems,services=deepcopy(services))
    return cfg,cases,evidence()


def result(chain,role='actual'):
    cfg,cases,facts=chain
    key={'actual':'actual','classification':'reference','requirement':'reference_requirement'}[role]
    row=cases[key]
    return acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts,
        purpose=None if role=='actual' else role)


@pytest.mark.parametrize('role',['actual','classification','requirement'])
def test_each_live_role_is_independently_recomputed_by_rational_algebra(chain,role):
    cfg,cases,facts=chain
    report=result(chain,role)
    key={'actual':'actual','classification':'reference','requirement':'reference_requirement'}[role]
    q=sum((max(Fraction(0),-Fraction(str(row['zones']['Z1']['power_w']))/1000)
           for row in cases[key]['thermal']['hourly']),Fraction(0))
    eta_e,eta_d,eer=(Fraction(86,100),Fraction(90,100),Fraction(3908,1000)) if role=='actual' else (Fraction(85,100),Fraction(85,100),Fraction(27,10))
    assert report['room_need_kwh']==pytest.approx(float(q),abs=1e-9)
    assert report['generator_electricity_kwh']==pytest.approx(float(q/eta_e/eta_d/eer),abs=1e-9)
    assert report['emission_additional_cooling_kwh']==pytest.approx(float(q/eta_e-q),abs=1e-9)
    assert report['distribution_additional_cooling_kwh']==pytest.approx(float(q/eta_e/eta_d-q/eta_e),abs=1e-9)
    assert report['generator_cooling_output_kwh']==pytest.approx(float(q/eta_e/eta_d),abs=1e-9)
    assert report['external_cooling_auxiliary_kwh']==0.
    assert report['arithmetic_verified'] and report['hours_checked']==8760
    assert report['status']=='method_evidence_missing'
    assert not report['actual_seasonal_factor_national_selection_verified']
    assert not report['detailed_EN16798_9_13_compressor_model_performed']
    assert not report['heat_balance_of_room_verified'] and not report['whole_reference_verified']
    assert not report['calculation_methods_accepted'] and not report['can_issue']


def test_all_required_roles_have_distinct_context_and_receipts_without_global_acceptance(chain):
    cfg,cases,facts=chain
    report=acceptance.review(cfg,cases,facts)
    assert report['all_required_role_arithmetic_verified']
    assert report['required_roles']==['actual','classification','requirement']
    assert len({report['actual']['input_result_binding_sha256'],
        report['references']['classification']['input_result_binding_sha256'],
        report['references']['requirement']['input_result_binding_sha256']})==3
    assert not report['normative_cooling_method_accepted']
    assert not report['whole_building_methods_accepted'] and not report['can_issue']
    assert report['reasons'][0]['proposed_resolution']


def test_missing_required_reference_is_not_replaced_by_actual_results(chain):
    cfg,cases,facts=chain
    report=acceptance.review(cfg,{k:v for k,v in cases.items() if k!='reference_requirement'},facts)
    assert not report['all_required_role_arithmetic_verified']
    assert report['references']['requirement']['status']=='method_evidence_missing'


@pytest.mark.parametrize('field,value',[('cooling_eer',4.5),('cooling_distribution',.95),('cooling_emission',.92)])
def test_actual_source_factors_do_not_become_reference_factors(chain,field,value):
    cfg,cases,facts=chain
    cfg=cfg.model_copy(deep=True);facts=facts.model_copy(deep=True)
    setattr(cfg,field,value)
    if field=='cooling_eer':facts.actual.seasonal_eer=value
    else:setattr(facts.losses,field.removeprefix('cooling_')+'_efficiency',value)
    for role,key in [('classification','reference'),('requirement','reference_requirement')]:
        row=cases[key]
        report=acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts,purpose=role)
        assert report['arithmetic_verified'] and report['reference_constants_verified']
    row=cases['actual']
    with pytest.raises(ValueError,match='bilance'):
        acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)


@pytest.mark.parametrize('change',['hour_delivery','annual_carrier','monthly_carrier','annual_need','zone_delivery','system_clock','missing_rows'])
def test_every_hour_clock_own_losses_and_carrier_account_are_checked(chain,change):
    cfg,cases,facts=chain
    row=deepcopy(cases['actual'])
    if change=='hour_delivery':
        # Preserve annual and monthly delivery: a totals-only checker fails.
        row['systems']['hourly'][0]['cooling_kwh']+=.1
        row['systems']['hourly'][1]['cooling_kwh']-=.1
    elif change=='annual_carrier':row['systems']['carrier_end_uses_kwh']['gas']['cooling']=.1
    elif change=='monthly_carrier':row['systems']['monthly'][0]['carrier_end_uses_kwh']['electricity']['cooling']+=.1
    elif change=='annual_need':row['thermal']['annual_cooling_need_kwh']+=.1
    elif change=='zone_delivery':row['systems']['zones']['Z1']['cooling_kwh']+=.1
    elif change=='system_clock':row['systems']['hourly'][1]['hour_of_year']=1
    elif change=='missing_rows':row['thermal']['hourly'].pop()
    with pytest.raises(ValueError):
        acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)


@pytest.mark.parametrize('change',['physical_clock','warmup','thermal_input_sha','implementation','metadata','equipment_factor','typed_case','typed_cfg','cooling_disabled'])
def test_stale_sources_metadata_or_mutated_typed_inputs_cannot_obtain_arithmetic_receipt(chain,change):
    cfg,cases,facts=chain
    cfg=cfg.model_copy(deep=True);facts=facts.model_copy(deep=True);row=deepcopy(cases['actual'])
    if change=='physical_clock':row['case'].zones[0].hours[744].month=2
    elif change=='warmup':row['case'].zones[0].hours[0].temperature_c-=.1
    elif change=='thermal_input_sha':row['thermal']['input_sha256']='0'*64
    elif change=='implementation':row['thermal']['implementation_sha256']='0'*64
    elif change=='metadata':facts.contexts.pop('actual')
    elif change=='equipment_factor':facts.actual.seasonal_eer+=.1
    elif change=='typed_case':row['case']=row['case'].model_dump(mode='json')
    elif change=='typed_cfg':cfg=cfg.model_dump(mode='json')
    elif change=='cooling_disabled':cfg.zones['Z1'].cooling_enabled=False
    with pytest.raises(ValueError):
        acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)


@pytest.mark.parametrize('field,value',[('carrier','gas'),('generator_kind','absorption'),
    ('factor_kind','nominal_label_EER'),('room_service','sensible_and_latent'),
    ('humidity_control','active'),('active_supply_air_cooling_coils','present'),
    ('free_cooling','present'),('other_cooling_sources','backup'),
    ('auxiliary_boundary','external_pump'),('assigned_service_fraction',.5),
    ('seasonal_eer',float('nan')),('seasonal_eer',0.)])
def test_unsupported_equipment_is_explicitly_rejected(field,value):
    raw=evidence().model_dump(mode='json');raw['actual'][field]=value
    with pytest.raises(ValidationError):acceptance.CoolingEvidence.model_validate(raw)


def test_missing_source_or_approval_metadata_is_not_an_override():
    raw=evidence().model_dump(mode='json');raw['actual'].pop('factor_basis')
    with pytest.raises(ValidationError):acceptance.CoolingEvidence.model_validate(raw)
    raw=evidence().model_dump(mode='json');raw['normative_method_accepted']=True
    with pytest.raises(ValidationError):acceptance.CoolingEvidence.model_validate(raw)


def test_reference_and_actual_metadata_cannot_share_one_unqualified_source():
    raw=evidence().model_dump(mode='json')
    raw['contexts']['classification']['source_basis']=raw['contexts']['actual']['source_basis']
    with pytest.raises(ValidationError,match='samostatné'):
        acceptance.CoolingEvidence.model_validate(raw)


def test_residential_actual_cooling_is_counted_but_reference_delivery_is_zero(chain):
    cfg,cases,facts=chain
    cfg=cfg.model_copy(deep=True);cfg.zones['Z1'].residential=True
    modified={}
    for key,row in cases.items():
        clone={**row,'services':deepcopy(row['services'])}
        clone['services']['zones']['Z1']['residential']=True
        clone['systems']=penb_systems.calculate(clone['thermal'],clone['services'],cfg,
            **({} if key=='actual' else dict(reference=True,
                reference_purpose='classification' if key=='reference' else 'requirement')))
        modified[key]=clone
    report=acceptance.review(cfg,modified,facts)
    assert report['all_required_role_arithmetic_verified']
    assert report['actual']['generator_electricity_kwh']>0
    assert not report['actual']['residential_reference_delivered_cooling_excluded']
    for role in ['classification','requirement']:
        row=report['references'][role]
        assert row['room_need_kwh']>0 and row['generator_electricity_kwh']==0
        assert row['residential_reference_delivered_cooling_excluded']


def test_pv_result_allocation_requires_its_own_composition_and_is_not_fitted(chain):
    cfg,cases,facts=chain
    cfg=cfg.model_copy(deep=True);cfg.pv.capacity_kwp=1.
    row=cases['actual']
    with pytest.raises(ValueError,match='FVE'):
        acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)


def test_saved_pass_fields_are_ignored_and_live_operands_are_always_recomputed(chain):
    cfg,cases,facts=chain
    row=deepcopy(cases['actual'])
    row['systems']['cooling_acceptance']=dict(arithmetic_verified=True,can_issue=True)
    row['thermal']['full_czech_penb_validated']=True
    report=acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)
    assert report['arithmetic_verified'] and not report['can_issue']
    row['systems']['hourly'][0]['cooling_kwh']+=.1
    with pytest.raises(ValueError,match='bilance'):
        acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)


def test_selected_A25_A26_accepts_only_the_bounded_current_three_role_service(chain):
    cfg,cases,_=chain
    report=acceptance.review(cfg,cases,average_evidence())
    assert report['all_required_role_arithmetic_verified']
    assert report['normative_cooling_method_accepted']
    assert report['actual_seasonal_factor_national_selection_verified']
    assert report['status']=='verified_component_for_declared_scope'
    assert len(report['accepted_scope_sha256'])==64 and report['reasons']==[]
    assert not report['whole_building_methods_accepted'] and not report['can_issue']
    for row in [report['actual'],*report['references'].values()]:
        assert row['normative_cooling_component_method_accepted']
        assert row['actual_seasonal_factor_national_selection_verified']
        assert not row['heat_balance_of_room_verified'] and not row['whole_reference_verified']
        assert not row['detailed_EN16798_9_13_compressor_model_performed']
        assert not row['calculation_methods_accepted'] and not row['can_issue']


def test_positive_internal_A26_is_in_the_same_mean_input_and_never_added_twice(chain):
    cfg,cases,_=chain
    facts=average_evidence();row=cases['actual']
    report=acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)
    average=report['selected_A25_A26_source_review']
    assert average['ratio_of_mean_powers']==3.908
    assert average['source_period_internal_auxiliary_electricity_kwh']==200.
    assert average['source_period_generator_electricity_kwh']==3750.
    assert average['external_A26_energy_kwh']==0.
    assert not average['internal_auxiliary_counted_again']
    assert report['generator_electricity_kwh']==result(chain)['generator_electricity_kwh']
    # Operating-factor source period is not a target imposed on building load.
    assert report['generator_electricity_kwh']!=average['source_period_generator_electricity_kwh']
    assert all(not r['added_separately_to_project_cooling'] for r in average['devices'])


@pytest.mark.parametrize('change',['ratio','equipment','period','operating_time','internal_budget','external_energy'])
def test_A25_ratio_and_all_A26_ownership_time_and_power_boundaries_are_live(chain,change):
    cfg,cases,_=chain
    facts=average_evidence();row=cases['actual']
    if change=='ratio':facts.average_factor_A25.average_cooling_output_kw+=1.
    elif change=='equipment':facts.average_factor_A25.equipment_id='another_machine'
    elif change=='period':facts.auxiliary_boundary_A26.categories[0].averaging_period_id='different_period'
    elif change=='operating_time':facts.auxiliary_boundary_A26.categories[0].operating_hours=1501.
    elif change=='internal_budget':
        device=next(d for d in facts.auxiliary_boundary_A26.categories if d.ownership=='included_in_A25_generator_input')
        device.average_power_w=4000.
    elif change=='external_energy':
        device=next(d for d in facts.auxiliary_boundary_A26.categories if d.ownership=='external_A26')
        device.average_power_w=10.;device.operating_hours=1000.
    with pytest.raises(ValueError):
        acceptance.verify(cfg,row['case'],row['thermal'],row['services'],row['systems'],facts)


@pytest.mark.parametrize('change',['A26_absent','one_category_absent','duplicate_category','zero_category_source_absent',
    'point_power','nominal_SEER','power_definition','average_period_absent','approval_flag'])
def test_A25_A26_cannot_be_selected_by_a_point_label_or_missing_category_source(change):
    raw=average_evidence().model_dump(mode='json')
    if change=='A26_absent':raw.pop('auxiliary_boundary_A26')
    elif change=='one_category_absent':raw['auxiliary_boundary_A26']['categories'].pop()
    elif change=='duplicate_category':raw['auxiliary_boundary_A26']['categories'][1]=deepcopy(raw['auxiliary_boundary_A26']['categories'][0])
    elif change=='zero_category_source_absent':raw['auxiliary_boundary_A26']['categories'][0].pop('power_basis')
    elif change=='point_power':raw['average_factor_A25']['power_source_kind']='nominal_catalogue_point'
    elif change=='nominal_SEER':raw['average_factor_A25']['method_choice']='catalogue_SEER_or_SCOP'
    elif change=='power_definition':raw['auxiliary_boundary_A26']['categories'][0]['power_definition']='rated_power_times8760'
    elif change=='average_period_absent':raw['average_factor_A25'].pop('period_basis')
    elif change=='approval_flag':raw['average_factor_A25']['normative_component_source_verified']=True
    with pytest.raises(ValidationError):acceptance.CoolingEvidence.model_validate(raw)


def test_A25_normative_status_still_requires_all_used_reference_results_and_clocks(chain):
    cfg,cases,_=chain
    changed=dict(cases)
    row=deepcopy(cases['reference'])
    row['systems']['hourly'][0]['hour_of_year']=2
    changed['reference']=row
    report=acceptance.review(cfg,changed,average_evidence())
    assert report['actual']['normative_cooling_component_method_accepted']
    assert not report['all_required_role_arithmetic_verified']
    assert not report['normative_cooling_method_accepted'] and report['accepted_scope_sha256'] is None
    assert report['references']['classification']['status']=='method_evidence_missing'
    assert all(r['code']!='actual_seasonal_EER_national_selection_pending' for r in report['reasons'])
