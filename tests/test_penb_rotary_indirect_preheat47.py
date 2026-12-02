"""Owned rotor47/D2/39/45a/88a/90 and actual main34/85."""
from copy import deepcopy
from pathlib import Path
import importlib.util
import pytest
from backend import penb_rotary_heat_recovery as rotor,penb_detailed_ahu_core as core,penb_detailed_ahu_models as models
from test_penb_rotary_heat_recovery import spec as original,single
from test_penb_ahu_frost_preheat import spec as heater_spec
from test_penb_owned_m5_energy44 import source44
from test_penb_detailed_ahu_core import BASIS,source as fixture


def product(kind='ROT_SORP',speed=True,corrected=False,**changes):
    raw=original(kind,nominal_temperature_effectiveness=.7,
        air_boundary='normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed',
        heat_recovery_control='SPEED_from_defining_D1'if speed else 'NO_CTRL',
        speed_solution='D1_defining_relation_real_root_source_review_required'if speed else None,
        speed_solution_basis=BASIS if speed else None,
        indirect_preheat_control_boundary='printed_D2_ODApreh_speed_and_actual47_39_states_no_ideal_outlet',
        indirect_preheat_control_basis=BASIS,indirect_preheat_request_boundary='main_owned34_before_modulation_no_external_NOCTRL_setpoint')
    raw['frost_protection']=dict(method='INDIRECT_PREHEAT',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=0.,preheater=source44()if corrected else heater_spec())
    raw.update(changes);return raw


@pytest.mark.parametrize('kind',['ROT_NH','ROT_HYG','ROT_SORP'])
def test_literal_D2_controls_real_speed_and_D5_still_uses_outdoor_temperature(kind):
    import math
    r=single(product(kind),outdoor_c=-10.,before_temperature_c=-10.,outdoor_x=.001,before_x=.001,
        required_upstream_c=10.5,_include_temperature_partials=True)
    d=r['rotary_indirect_preheat_control'];fp=r['frost_preheater']
    assert d['branch']=='modulating_literal_D2'and d['literal_D2_ODApreh_temperature_c']==-10.
    assert d['literal_D2_requested_temperature_effectiveness']==pytest.approx(20.5/30.,abs=1e-14)
    assert fp['numeric_after_preheater_temperature_c']==pytest.approx(-9.5,abs=1e-13)
    assert r['selected_upstream_temperature_c']==pytest.approx(10.658333333333333,abs=1e-12)
    assert 0<r['actual_rotor_speed_rpm']<20. and abs(r['defining_D1_solution_residual'])<1e-13
    assert r['rotor_auxiliary_electricity88a_kwh']==pytest.approx(.12*r['actual_rotor_speed_rpm']/20.)
    c=product(kind)['constants'];ps=611.2*math.exp(17.62*(-10.)/(243.12-10.));xsat=.622*ps/(101325-ps)
    expected=max(0.,(c['C8']if kind=='ROT_HYG'else c['C6'])*(.008-xsat)+c['C7'])
    assert r['condensation_potential_correction_D5']==pytest.approx(expected,abs=1e-14)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(r['actual_free_extract_recovery_sensible_heat_kwh']+fp['electricity90_kwh']+r['signed_recovered_latent_heat_kwh'],abs=1e-13)


@pytest.mark.parametrize('branch,target,operation,capacity,speed',[
    ('modulating_literal_D2',10.5,1.,3.,True),('maximum',20.,1.,3.,True),('maximum',20.,1.,.01,True),
    ('stopped',20.,0.,3.,True),('fixed_NO_CTRL',20.,1.,3.,False)])
def test_rotary_actual_branch_partials_include_capacity_and_D2_request(branch,target,operation,capacity,speed):
    raw=product(speed=speed,rotor_operation_fraction=operation);raw['frost_protection']['preheater']['maximum_electric_input_kw']=capacity
    args=dict(outdoor_c=-10.,before_temperature_c=-10.,outdoor_x=.001,before_x=.001,required_upstream_c=target)
    r=single(raw,**args,_include_temperature_partials=True);step=1e-4
    assert r['rotary_indirect_preheat_control']['branch']==branch
    for arg,center,key in [('return_temperature_c',20.,'return_at_fixed_core_request'),('required_upstream_c',target,'core_request_at_fixed_return')]:
        high=single(raw,**dict(args,**{arg:center+step}))['selected_upstream_temperature_c']
        low=single(raw,**dict(args,**{arg:center-step}))['selected_upstream_temperature_c']
        assert r['temperature_partials'][key]==pytest.approx((high-low)/(2*step),abs=1e-8)


def apply(raw,kind='ROT_SORP',speed=True,corrected=False,ground=False):
    d=raw['devices'][0]
    if corrected:
        from test_penb_controlled_recovery34 import apply_controlled
        apply_controlled(raw);c=d['recovery_flow_correction'];c['recovery_type']=kind
        if not speed:c.pop('controlled_temperature_interpretation');c.pop('controlled_temperature_basis')
        c['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
            supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=.8,operating_domain_basis=BASIS)
    else:d['unit_air_boundary']='all_outdoor_tight_rotary_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    d['heat_recovery']=product(kind,speed,corrected);d['supply_target_temperature_c']=[20.]*8760
    if ground:
        from test_penb_ground_air_preheat import spec
        from test_penb_ground_frost_preheat46 import GROUND
        d['ground_air_preheater']=spec();d['heat_recovery']['frost_protection']['preheater']=source44()
        d['heat_recovery']['frost_protection']['preheater']['inlet_boundary']=GROUND
    return raw


@pytest.mark.parametrize('speed',[False,True])
@pytest.mark.parametrize('corrected',[False,True])
def test_actual_main_rotor_owns34_frost_motor_and_raw85_feedback(speed,corrected):
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'),speed=speed,corrected=corrected,ground=True)
    raw['devices'][0]['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.003 for z in p.zones},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    a=core.hour(prepared,**args);u=a['units']['U1'];h=u['heat_recovery'];g=u['normative_generation_loss']
    request=h['rotary_indirect_preheat_request34'];assert request['required34']['equation']=='34c'
    assert request['full_capability_probe_is_not_second_water_or_energy']
    assert h['rotary_indirect_preheat_control']['literal_D2_ODApreh_temperature_c']==u['ground_air_preheater']['selected_upstream_temperature_c']
    assert u['auxiliary_ventilation_electricity_kwh']==h['rotor_auxiliary_electricity88a_kwh']+h['frost_preheater_electricity90_kwh']
    assert g['actual_raw_SUP_hr_temperature_c']==h['selected_upstream_temperature_c']
    args['temperatures']['Z1']+=.0001;b=core.hour(prepared,**args)
    assert g['own_room_heat_feedback_coefficient_w_k']==pytest.approx(-(b['units']['U1']['normative_generation_loss']['recipient_convective_heat_w']-g['recipient_convective_heat_w'])/.0001,abs=2e-6)
    assert abs(a['water']['global_balance_residual_kg'])<1e-12


@pytest.mark.parametrize('speed',[False,True])
def test_actual_NOCTRL_supply_uses34b_without_fabricated_external_setpoint(speed):
    from backend.penb_ahu_temperature_control import METHOD
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'),speed=speed,corrected=True);d=raw['devices'][0]
    d.pop('supply_target_temperature_c');d['supply_temperature_control']=dict(method=METHOD,mode='NO_CTRL',source_basis=BASIS,
        uncontrolled_boundary='no_heating_cooling_humidifier_or_steam_actuators_pass_through_upstream_NO_CTRL')
    d['heating_coil']=d['heating_coil_position']=d['heating_coil_position_basis']=None
    p=models.AnnualDetailedAHU.model_validate(raw)
    u=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.003 for z in p.zones},weather=physical.zones[0].hours[744])['units']['U1']
    request=u['heat_recovery']['rotary_indirect_preheat_request34']['required34']
    assert request['equation']=='34b'and not request['external_AHU_temperature_request_present']
    correction = u['recovery_flow_correction']
    assert correction['temperature_equation'] == '36a'
    recovered = u['heat_recovery']
    f = correction['actual_normative_outdoor_factor38']
    assert correction['selected_upstream_temperature_c'] == (
        (1. - f) * recovered['extract_before_recovery_temperature_c']
        + f * recovered['selected_upstream_temperature_c']
    )
    assert not u['supply_temperature_control']['temperature_requirement_present']
    assert u['actual_supply_temperature_c']>10. and u['served_heating_kwh']==0.


@pytest.mark.parametrize('fault',['missing_basis','missing_request','printed_D3','orphan_fields'])
def test_rotary_combined_source_requires_actual_D1_and_own_boundaries(fault):
    p=product()
    if fault=='missing_basis':p.pop('indirect_preheat_control_basis')
    elif fault=='missing_request':p.pop('indirect_preheat_request_boundary')
    elif fault=='printed_D3':p['speed_solution']='printed_D3_diagnostic'
    else:p['frost_protection']=original()['frost_protection']
    with pytest.raises(ValueError):rotor.Source.model_validate(p)


def test_full_34_endpoint_stays_at_maximum_across_inverse_36b_roundoff():
    from test_penb_supply_fan_position import spec

    physical, profile, _ = fixture()
    raw = apply(profile.model_dump(mode='json'), kind='ROT_HYG', speed=True, corrected=True, ground=True)
    device = raw['devices'][0]
    device['supply_fan_position'] = spec()
    device['supply_fan_air_heat_fraction'] = .8
    device['heat_recovery']['fan_layout'] = 'SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
    device['recovery_flow_correction']['SUP_FAN_LOC'] = 'UP_HR'
    profile = models.AnnualDetailedAHU.model_validate(raw)
    prepared = core.Prepared(profile, physical)
    weather = physical.zones[0].hours[744].model_copy(update={'temperature_c': -10.})
    derivatives = []
    for temperature in (19.99999, 20., 20.000000001):
        unit = core.hour(
            prepared, k=0, weather=weather,
            temperatures={z.zone_id: temperature for z in profile.zones},
            previous={z.zone_id: .003 for z in profile.zones},
        )['units']['U1']
        heat = unit['heat_recovery']
        request = heat['rotary_indirect_preheat_request34']['required34']
        assert request['required_HR_supply_temperature_c'] == request['full_post_correction_capability_temperature_c']
        assert heat['rotary_indirect_preheat_control']['branch'] == 'maximum'
        derivatives.append(heat['total_core_temperature_derivative_by_distribution_return'])
    assert len(set(derivatives)) == 1


def test_absent_new_choice_preserves_entire_before47_rotor_source_and_result():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before47-penb_rotary_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before47_rotor',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=original();a=rotor.Source.model_validate(raw);b=old.Source.model_validate(raw)
    args=dict(k=0,outdoor_c=10.,outdoor_x=.003,before_temperature_c=10.,before_x=.003,return_temperature_c=20.,return_x=.008,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    assert a.model_dump(mode='json')==b.model_dump(mode='json')
    assert rotor.hour(a,**args)==old.hour(b,**args)


@pytest.fixture(scope='module',params=['ROT_NH','ROT_HYG','ROT_SORP'])
def executed47(request):
    import os
    from backend import penb_active_coupling as coupling,penb_active_composition as composition
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:h.temperature_c=-10. if h.month==1 else 0.
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual'];p['physical_input_sha256']=composition.physical_sha(physical)
    kind=request.param;corrected=kind!='ROT_NH';apply(p,kind=kind,speed=corrected,corrected=corrected,ground=kind=='ROT_HYG');d=p['devices'][0]
    d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    if corrected:
        d['recovery_flow_correction']['coefficients']['outdoor_factor_after_recovery']=[.8,1.02]*4380
        for z in p['zones']:
            if z['zone_id']in('Z1','Z2'):z['internal_water_kg_h']=[.02]*8760
    if kind=='ROT_HYG':
        from test_penb_supply_fan_position import spec as position
        d['supply_fan_position']=position();d['supply_fan_air_heat_fraction']=.8
        d['heat_recovery']['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
        d['recovery_flow_correction']['SUP_FAN_LOC']='UP_HR'
    if kind=='ROT_SORP':
        from backend.penb_ahu_temperature_control import METHOD
        d.pop('supply_target_temperature_c');d['supply_temperature_control']=dict(method=METHOD,mode='NO_CTRL',source_basis=BASIS,
            uncontrolled_boundary='no_heating_cooling_humidifier_or_steam_actuators_pass_through_upstream_NO_CTRL')
        d['heating_coil']=d['heating_coil_position']=d['heating_coil_position_basis']=None
        d['documentary_rating']['nominal_heating_output_kw']=None
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    if os.environ.get('REBUILD_CAPTURE_ROTOR47_G')=='1':
        import json
        from collections import Counter
        counts=Counter(v for h in result['current_ahu_result']['detailed_device_records']['U1']for v in h['requirements'])
        path = Path(os.environ.get('REBUILD_ROTOR47_OUTPUT', 'artifacts/penb-functional-continuation-2026-11-01'))
        (path / f'ahu-rotor47-attainment-{kind}.json').write_text(json.dumps(dict(requirement_counts=counts,requirements_not_suppressed=True),indent=2)+'\n')
    return kind,cfg,compiled,active,result


def test_actual_native8760_rotary_frost_actual_energy_water_and_34(executed47):
    from backend import penb_active_acceptance as acceptance
    kind,cfg,compiled,active,r=executed47;hours=r['current_ahu_result']['detailed_device_records']['U1']
    assert len(hours)==8760
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    assert sum(h['heat_recovery']['frost_preheater_electricity90_kwh']for h in hours)>0.
    assert sum(h['heat_recovery']['rotor_auxiliary_electricity88a_kwh']for h in hours)>0.
    for h in hours:
        assert not h['requirements'];hr=h['heat_recovery']
        assert h['auxiliary_ventilation_electricity_kwh']==hr['rotor_auxiliary_electricity88a_kwh']+hr['frost_preheater_electricity90_kwh']
        assert hr['rotary_indirect_preheat_control']['literal_D2_ODApreh_temperature_c']==hr['frost_preheater']['actual_before_preheater_temperature_c']
        assert h['normative_generation_loss']['actual_raw_SUP_hr_temperature_c']==hr['selected_upstream_temperature_c']
        if kind=='ROT_SORP':
            assert hr['rotary_indirect_preheat_request34']['required34']['equation']=='34b'
            assert h['recovery_flow_correction']['temperature_equation']=='36a'
            assert not h['supply_temperature_control']['temperature_requirement_present']
            assert h['served_heating_kwh']==h['served_cooling_kwh']==0.
    if kind!='ROT_NH':assert sum(h['heat_recovery']['water_transfer_kg_h']for h in hours)>0.
    assert r['systems']['end_uses']['ventilation']==pytest.approx(sum(h['total_fan_electricity_kwh']+h['auxiliary_ventilation_electricity_kwh']for h in hours),abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_current_G_PDF_and_no_gain_have_literal_D2_and_no_ideal_state(executed47):
    import os,json
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    kind,cfg,compiled,active,r=executed47;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    assert 'tištěný vstup D.2'in pdf.active_ahu_heat_recovery_note(row)
    book=row['heat_recovery']['rotary_indirect_preheat'];assert book['active34_hours']==8760
    for key,value in [('literal_D2_ODApreh_and_actual_frost_state_separate',False),('D5_saturation_uses_outdoor_temperature_as_printed',False),
        ('maximum_abs_requested_minus_attained_raw_core_k',float('nan')),('branch_hours',{'maximum':8761}),('independent_normative_acceptance',True)]:
        bad=deepcopy(row);bad['heat_recovery']['rotary_indirect_preheat'][key]=value
        with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    bad=deepcopy(row);del bad['heat_recovery']['rotary_indirect_preheat']
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    if os.environ.get('REBUILD_CAPTURE_ROTOR47_G')=='1':
        path = Path(os.environ.get('REBUILD_ROTOR47_OUTPUT', 'artifacts/penb-functional-continuation-2026-11-01'))
        (path / f'ahu-rotor47-G-{kind}.json').write_text(json.dumps(dict(
            authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,implementation_sha256=r['current_ahu_result']['implementation_sha256'],row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory((cfg,compiled,active,r))
