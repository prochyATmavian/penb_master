"""Source-join/projection tests; deliberately no annual solver or vendor fit.

Native-shaped result fixtures below are synthetic scalar witnesses, not a
fresh-physics acceptance receipt. The production root owns that separate gate.
"""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path

import pytest

from backend import epb_building
from backend import penb_basic_need_view as n
from backend.penb_active_ahu_models import BoundActiveSupply, climate_signature, digest
from tests.test_penb_active_ahu_annual import basis, native, profile

OUT = Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28/ahu-H-need-boundary051'


@pytest.fixture(autouse=True)
def no_solver(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('No annual solver is authorized in this sidecar task.')
    monkeypatch.setattr(epb_building, 'calculate', forbidden)


def selection():
    return n.SystemSpecificNeedSelection(method=n.CURRENT_METHOD, source_review_sha256=n.REVIEW_SHA256,
        assessment_boundary='on_site_hygienic_AHU_M5_separate_from_conditioned_space_M2',
        project_application_basis=basis('selected-on-site-specific-M2-application'),
        typical_use_basis=basis('source-typical-clock-comfort-and-loads'),
        reference_area_basis=basis('source-EVP-not-inferred-from-energy-output'))


def convention():
    return n.BasicNeedConvention(method=n.BASIC_METHOD, source_review_sha256=n.REVIEW_SHA256,
        assessment_boundary='on_site_hygienic_AHU_M5_separate_from_conditioned_space_M2',
        activation='optional_projection_not_selected_by_main_PENB',
        project_application_basis=basis('explicit-optional-BASIC-choice'),
        typical_use_basis=basis('source-typical-clock-comfort-and-loads'),
        reference_area_basis=basis('source-EVP-not-inferred-from-energy-output'),
        technical_recovery_basis=basis('independently-declared-zero-technical-recovery'),
        technical_gain_policy='source_documented_zero_technical_room_recoveries',
        fan_gain_policy='source_documented_zero_fan_to_supply_and_direct_room_heat',
        capacity_policy='preserve_origin_zone_comfort_capacity_and_reject_unmet_heating')


def role_profile(case, services, role='actual'):
    p = profile(case, services)
    if role == 'actual':
        return p
    raw = p.model_dump(mode='json'); raw['role'] = role
    z = raw['zones'][0]
    z.update(sensible_recovery_efficiency=.3,reference_annual_heating_recovery_efficiency=.3,
        reference_annual_moisture_recovery_efficiency=.2, reference_recovery_parameter_basis=basis('legal-reference-annual-parameters'),
        reference_hourly_recovery_method_basis=basis('current-air-hourly-application-of-reference-H-parameter'))
    return type(p).model_validate(raw)


def source_and_active(role='actual'):
    origin, services = native(); p = role_profile(origin, services, role)
    raw = origin.model_dump(mode='json'); z = raw['zones'][0]
    z['active_ahu_supply'] = BoundActiveSupply(method='freshly-calculated-active-AHU-signed-supply-v1',
        source_basis=basis('synthetic-shape-only-no-fresh-physics-claim'),thermal_iteration_basis=basis('caller-owns-fresh-physics'),
        role=role,zone_id='Z1',climate_sha256=climate_signature(origin.zones[0].hours[744:]),
        source_profile_sha256=digest(p.model_dump(mode='json')),upstream_result_sha256='a'*64,
        calendar=p.calendar,warmup=p.warmup,supply_temperature_c=[15.]*8760,
        eligible_flow_m3_h=services['zones']['Z1']['mechanical_flow_m3_h'],
        unrecovered_flow_m3_h=p.zones[0].unrecovered_flow_m3_h, additional_room_convective_gain_w=[0.]*8760,
        fan_energy_accounting='existing_ventilation_ledger_once',active_treatment=True).model_dump(mode='json')
    return origin, epb_building.Building.model_validate(raw), p, services


def result(case, need=1000.):
    # Explicit native-shaped scalar fixture: not derived by invoking a solver.
    power = need/8760*1000
    return dict(input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        engine=epb_building.VERSION,implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        hours_calculated=8760,warmup_hours=744,annual_heating_need_kwh=need,
        zones=[dict(id='Z1',annual_heating_need_kwh=need,unmet_heating_hours=0,maximum_heating_shortfall_k=0.)],
        hourly=[dict(zones={'Z1':dict(power_w=power,air_temperature_c=20.)}) for _ in range(8760)])


def current_view(*, role='actual'):
    origin, case, p, services = source_and_active(role)
    thermal = result(case)
    ledger = dict(heating=dict(carrier_input_kwh=1750.),M5_useful_heating_coil_kwh=400.,M5_useful_humidity_heat_kwh=80.)
    view = n.system_specific_need_view(case, thermal, compiled_origin=origin,role=role,profile=p,services=services,
        selection=selection(),reference_areas_m2={'Z1':40.},systems_ledger=ledger)
    return origin, case, p, services, thermal, ledger, view


def prepared(**changes):
    source_internal_gains_w=changes.pop('source_internal_gains_w',0.)
    case, services = native()
    for h in case.zones[0].hours:h.internal_gains_w=source_internal_gains_w
    p = profile(case,services,**changes)
    return n.prepare_basic_need_view(case,profile=p,services=services,convention=convention(),
        technical_recoveries_w_by_zone={'Z1':[0.]*8760}), case, services, p


def companion():
    return dict(physical_input_sha256='a'*64,thermal_result_sha256='b'*64,systems_ledger_sha256='c'*64)


def test_frozen_independent_source_proof_preexists_and_has_fraction_targets():
    raw = (OUT/'selected-application-proof003.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == n.REVIEW_SHA256
    proof = json.loads(raw)
    target = proof['hand_targets_before_code']['source_split']
    assert F(target['M2_conductance_W_K']) == F('33.15')
    assert F(target['M2_air_capacity_Wh_m3K']) != F(target['M5_air_capacity_Wh_m3K'])
    assert proof['live_backend_or_annual_run_before_this_artifact'] is False


def test_current_need_is_exact_native_M2_identity_not_room_plus_allcoil_or_basic():
    _,case,_,_,thermal,ledger,view = current_view()
    assert view['method'] == n.CURRENT_METHOD
    assert view['native_result']['annual_heating_need_kwh'] == thermal['annual_heating_need_kwh'] == 1000.
    assert view['native_result']['zones']['Z1']['specific_heating_need_kwh_m2'] == float(F(25))
    assert view['native_result']['annual_heating_need_kwh'] != 1480.
    assert ledger['heating']['carrier_input_kwh'] == float((F(1000)+F(400))/F('.8'))
    assert view['system_specific_companion']['systems_ledger_sha256'] == digest(ledger)
    assert view['system_specific_companion']['physical_input_sha256'] == n._sha(case)
    assert not view['audit']['M5_coil_energy_added'] and not view['audit']['fresh_solver_reexecuted']
    assert not view['full_PENB_accepted'] and not view['can_issue']


@pytest.mark.parametrize('role',['actual','classification','requirement'])
def test_current_view_binds_role_without_calling_solver_and_leaves_inputs_byte_identical(role):
    origin,case,p,services = source_and_active(role); thermal=result(case); ledger={'gas':1750.}
    before = [origin.model_dump_json(),case.model_dump_json(),p.model_dump_json(),digest(services),digest(thermal),digest(ledger)]
    v = n.system_specific_need_view(case,thermal,compiled_origin=origin,role=role,profile=p,services=services,
        selection=selection(),reference_areas_m2={'Z1':40.},systems_ledger=ledger)
    after = [origin.model_dump_json(),case.model_dump_json(),p.model_dump_json(),digest(services),digest(thermal),digest(ledger)]
    assert before == after and v['role'] == role


@pytest.mark.parametrize('change',['role','origin','services','profile','geometry','clock','active_profile',
    'incomplete','implementation','need_plus_coils','bool_power','unmet','bool_unmet','EVP_bool','EVP_missing','EVP_zero','absent_active'])
def test_current_identity_rejects_foreign_or_unbalanced_sources(change):
    origin,case,p,services = source_and_active(); thermal=result(case); areas={'Z1':40.}; role='actual'
    if change == 'role': role='classification'
    elif change == 'origin': origin.zones[0].floor_area_m2=41.
    elif change == 'services': services['zones']['Z1']['mechanical_flow_m3_h'][0]=99.
    elif change == 'profile': p.physical_input_sha256='f'*64
    elif change == 'geometry': case.zones[0].floor_area_m2=41.;thermal=result(case)
    elif change == 'clock': case.zones[0].hours[744].hour_ending=2;thermal=result(case)
    elif change == 'active_profile': case.zones[0].active_ahu_supply.source_profile_sha256='e'*64;thermal=result(case)
    elif change == 'incomplete': thermal['hourly'].pop()
    elif change == 'implementation': thermal['implementation_sha256']='0'*64
    elif change == 'need_plus_coils': thermal['annual_heating_need_kwh']+=480.
    elif change == 'bool_power': thermal['hourly'][0]['zones']['Z1']['power_w']=True
    elif change == 'unmet': thermal['zones'][0]['unmet_heating_hours']=1
    elif change == 'bool_unmet': thermal['zones'][0]['unmet_heating_hours']=False
    elif change == 'EVP_bool': areas['Z1']=True
    elif change == 'EVP_missing': areas={}
    elif change == 'EVP_zero': areas['Z1']=0.
    else: case=origin;thermal=result(case)
    with pytest.raises(ValueError):
        n.system_specific_need_view(case,thermal,compiled_origin=origin,role=role,profile=p,services=services,
            selection=selection(),reference_areas_m2=areas,systems_ledger={'gas':1750.})


@pytest.mark.parametrize('purpose',['classification','requirement'])
def test_reference_reduction_uses_same_role_M2_need_and_explicit_EVP(purpose):
    *_,view = current_view(role=purpose)
    assert n.reference_reduction_inputs(view,purpose=purpose) == [dict(id='Z1',residential=False,reference_area_m2=40.,reference_heating_need_kwh=1000.)]
    with pytest.raises(ValueError):
        n.reference_reduction_inputs(view,purpose='requirement' if purpose=='classification' else 'classification')


def test_actual_need_is_never_a_reference_reduction_operand():
    *_,view = current_view()
    with pytest.raises(ValueError): n.reference_reduction_inputs(view,purpose='classification')


def test_nonunique_basic_election_is_not_a_hypothetical_gate_on_selected_current_method():
    d = n.application_decision()
    assert d['current_supported_application'] == n.CURRENT_METHOD
    assert d['Czech_Table6_explicitly_requires_BASIC'] is False
    assert d['selected_current_application_blocked_only_by_nonuniqueness'] is False
    assert d['universal_Czech_basic_or_system_specific_election_established'] is False
    assert not d['raw_room_plus_coil_sum_is_BASIC'] and not d['envelope_f_R_changed']


@pytest.mark.parametrize('field,value',[('source_review_sha256','f'*64),('method',n.BASIC_METHOD),
    ('assessment_boundary','externally_conditioned_air_from_another_building')])
def test_current_selection_requires_reviewed_method_and_actual_onsite_boundary(field,value):
    raw=selection().model_dump(mode='json');raw[field]=value
    with pytest.raises(ValueError): n.SystemSpecificNeedSelection.model_validate(raw)


def test_basic_projection_keeps_all_outdoor_flow_and_uses_current_source_operation():
    pr,origin,services,p = prepared(recovery_operation_fraction=[.25,.5]*4380)
    z=pr.physical.zones[0];h=z.hours[744]
    assert h.mechanical_airflow_m3_h == float(F(25))
    assert h.airflow_m3_h == float(F(85))
    assert h.airflow_m3_h+h.mechanical_airflow_m3_h == 110.
    coefficient=(h.airflow_m3_h+h.mechanical_airflow_m3_h*(1-z.ventilation_heat_recovery.sensible_efficiency))*z.air_capacity_wh_m3k
    assert coefficient == pytest.approx(float(F('663/20')),abs=1e-13)
    assert z.ventilation_heat_recovery.sensible_efficiency == .5
    assert z.ventilation_heat_recovery.extract_temperature_basis == 'current_air'
    assert z.active_ahu_supply is None and z.reference_ventilation_recovery is None
    assert pr.projection['zones']['Z1']['active_supply_targets_consumed'] is False
    assert pr.binding['compiled_role_input_sha256'] == n._sha(origin)
    assert pr.binding['services_sha256'] == digest(services)
    assert z.hours[:744] == z.hours[-744:]
    assert not pr.projection['activated_in_main_PENB']


def test_basic_never_restores_superseded_parent_HR_point8():
    origin,services=native();raw=origin.model_dump(mode='json');z=raw['zones'][0]
    z['ventilation_heat_recovery']=dict(source_basis=basis('superseded-parent-HR'),sensible_efficiency=.8,extract_temperature_basis='current_air')
    for h in z['hours']:h.update(airflow_m3_h=10.,mechanical_airflow_m3_h=100.)
    origin=epb_building.Building.model_validate(raw);p=profile(origin,services)
    pr=n.prepare_basic_need_view(origin,profile=p,services=services,convention=convention(),technical_recoveries_w_by_zone={'Z1':[0.]*8760})
    assert origin.zones[0].ventilation_heat_recovery.sensible_efficiency == .8
    assert pr.physical.zones[0].ventilation_heat_recovery.sensible_efficiency == .5
    assert pr.projection['zones']['Z1']['superseded_parent_recovery_reused'] is False


@pytest.mark.parametrize('change',['fan','direct_gain','technical_gain','source_technical_gain','source_changed',
    'zero_vector_missing','bool_zero','final_active_alias','cooling'])
def test_basic_initial_subset_fails_instead_of_silently_dropping_source_heat(change):
    origin,services=native();p=profile(origin,services);technical={'Z1':[0.]*8760}
    if change == 'fan':p.zones[0].supply_fan_temperature_rise_k[0]=1.
    elif change == 'direct_gain':p.zones[0].additional_room_convective_gain_w[0]=10.
    elif change == 'technical_gain':technical['Z1'][0]=10.
    elif change == 'source_technical_gain':
        services['zones']['Z1']['hourly_gain_sources_w']={'applied_system_recoveries':[1.]*8760};p.services_sha256=digest(services)
    elif change == 'source_changed':p.physical_input_sha256='f'*64
    elif change == 'zero_vector_missing':technical={}
    elif change == 'bool_zero':technical['Z1'][0]=False
    elif change == 'final_active_alias':origin=source_and_active()[1];p.physical_input_sha256=n._sha(origin)
    else:
        origin.zones[0].cooling_capacity_w=1000.
        for h in origin.zones[0].hours:h.cooling_enabled=True
        p.physical_input_sha256=n._sha(origin)
    with pytest.raises(ValueError):
        n.prepare_basic_need_view(origin,profile=p,services=services,convention=convention(),technical_recoveries_w_by_zone=technical)


@pytest.mark.parametrize('role',['classification','requirement'])
def test_optional_reference_projection_uses_sourced_annual_point3_not_parent_or_actual(role):
    case,services=native();p=role_profile(case,services,role)
    pr=n.prepare_basic_need_view(case,profile=p,services=services,convention=convention(),technical_recoveries_w_by_zone={'Z1':[0.]*8760})
    assert pr.binding['role']==role and pr.physical.zones[0].ventilation_heat_recovery.sensible_efficiency==.3
    p.zones[0].sensible_recovery_efficiency=.5
    with pytest.raises(ValueError):
        n.prepare_basic_need_view(case,profile=p,services=services,convention=convention(),technical_recoveries_w_by_zone={'Z1':[0.]*8760})


def test_optional_basic_requires_fresh_separate_result_and_matching_zero_gain_source():
    pr,*_=prepared(source_internal_gains_w=100.);counter=n.prepare_without_interior_gains(pr)
    before=n.bind_basic_need_result(pr,result(pr.physical,1000.),reference_areas_m2={'Z1':40.},system_specific_companion=companion())
    without=n.bind_basic_need_result(counter,result(counter.physical,1250.),reference_areas_m2={'Z1':40.},system_specific_companion=companion())
    pair=n.basic_gain_need_pair(before,without)
    assert pair['heating_need_kwh']==1000. and pair['loss_boundary_kwh']==1250.
    assert pair['useful_gain_difference_kwh']==250. and pair['balance_residual_kwh']==0.
    assert not pair['section_E_method_accepted'] and not before['activated_in_main_PENB']
    assert counter.physical.zones[0].ventilation_heat_recovery==pr.physical.zones[0].ventilation_heat_recovery
    assert before['system_specific_companion']==companion()
    bad=deepcopy(without);bad['role']='requirement'
    with pytest.raises(ValueError):n.basic_gain_need_pair(before,bad)
    *_,current=current_view()
    with pytest.raises(ValueError):n.basic_gain_need_pair(current,without)


def test_zero_gain_metadata_cannot_change_the_need_of_an_identical_deterministic_input():
    pr,*_=prepared();counter=n.prepare_without_interior_gains(pr)
    with_gain=n.bind_basic_need_result(pr,result(pr.physical,1000.),reference_areas_m2={'Z1':40.},system_specific_companion=companion())
    without=n.bind_basic_need_result(counter,result(counter.physical,1250.),reference_areas_m2={'Z1':40.},system_specific_companion=companion())
    with pytest.raises(ValueError):n.basic_gain_need_pair(with_gain,without)


def test_mutated_projection_and_active_result_alias_are_rejected():
    pr,*_=prepared()
    bad=result(pr.physical);bad['input_sha256']='a'*64
    with pytest.raises(ValueError):n.bind_basic_need_result(pr,bad,reference_areas_m2={'Z1':40.},system_specific_companion=companion())
    same=companion();same['physical_input_sha256']=n._sha(pr.physical)
    with pytest.raises(ValueError):n.bind_basic_need_result(pr,result(pr.physical),reference_areas_m2={'Z1':40.},system_specific_companion=same)
    pr.physical.zones[0].hours[744].internal_gains_w=10.
    with pytest.raises(ValueError):n.prepare_without_interior_gains(pr)
