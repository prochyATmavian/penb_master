"""Authored hand/source/native cases, not independent Czech acceptance."""
import math
from copy import deepcopy
import pytest
from backend import penb_detailed_heat_recovery as recovery,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(**updates):
    raw=dict(method=recovery.METHOD,source_basis=BASIS,product_test_standard='EN308_core',recovery_type='PLATE_sensible_no_moisture_transfer',
        nominal_temperature_effectiveness=.3,nominal_air_velocity_m_s=1.5,design_maximum_air_velocity_m_s=2.,nominal_recovery_supply_flow_m3_h=100.,
        velocity_factor_C1_s_m=0.,velocity_factor_C2=1.,product_correction_basis=BASIS,heat_recovery_control='NO_CTRL',control_basis=BASIS,
        frost_protection=dict(method='source_documented_frost_free_domain',source_basis=BASIS,minimum_outdoor_temperature_c=-20.,maximum_outdoor_temperature_c=40.,minimum_exhaust_leaving_temperature_c=0.),
        extract_upstream_fan_air_heat_fraction=0.,fan_layout='SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery',fan_layout_basis=BASIS,
        air_boundary='tight_core_all_outdoor_no_internal_leakage_recirculation_moisture_transfer_or_condensate',air_boundary_basis=BASIS)
    raw.update(updates)
    if raw['heat_recovery_control']=='controlled_bypass':raw['controlled39_temperature_symbols']='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required'
    return raw


def single(raw=None,**updates):
    args=dict(k=0,outdoor_c=0.,before_temperature_c=0.,before_x=.002,return_temperature_c=20.,return_x=.003,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    args.update(updates);return recovery.hour(recovery.Source.model_validate(raw or spec()),**args)


def apply(raw,**updates):
    d=raw['devices'][0];d['heat_recovery']=spec(**updates)
    d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    return raw


def test_unbalanced_40_43_and77_use_the_real_full_unit_flows_and_own_velocities():
    r=single(spec(nominal_temperature_effectiveness=.6,velocity_factor_C1_s_m=-.04),supply_m3_h=80.,extract_m3_h=100.)
    fv=-.04*(2*.8-1.5)+1;eta=.6*(100/80)**.4*fv;ts=eta*20
    assert r['actual_face_velocity43_m_s']==1.6
    assert r['actual_temperature_effectiveness']==pytest.approx(eta,abs=1e-14)
    assert r['selected_upstream_temperature_c']==pytest.approx(ts,abs=1e-13)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(1.204*80*.000279*ts,abs=1e-14)
    assert r['extract_after_recovery_temperature_c']==pytest.approx(20-.8*ts,abs=1e-13)
    assert abs(r['heat_exchange_residual_kwh'])<1e-14 and not r['requirements']


@pytest.mark.parametrize('before,ret,target,expected,eq',[(0.,20.,10.,10.,'39b'),(30.,20.,25.,25.,'39c'),(10.,20.,8.,10.,'39d'),(20.,20.,20.,20.,'39d')])
def test_controlled39_uses_own_upstream_target_in_winter_summer_and_bypass(before,ret,target,expected,eq):
    r=single(spec(nominal_temperature_effectiveness=.7,heat_recovery_control='controlled_bypass'),outdoor_c=before,before_temperature_c=before,return_temperature_c=ret,required_upstream_c=target)
    assert r['selected_upstream_temperature_c']==expected and r['equation']==eq
    assert abs(r['heat_exchange_residual_kwh'])<1e-14


@pytest.mark.parametrize('outside,eta',[(-15.,.2),(-10.,.4),(-3.,.7)])
def test_direct46_uses_strict_thresholds_and_final_product_efficiency_without_extra_scaling(outside,eta):
    frost=dict(method='DIRECT',source_basis=BASIS,direct_lower_outdoor_limit_c=-10.,direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.2,direct_effectiveness_at_minus7=.4,minimum_exhaust_leaving_temperature_c=0.)
    r=single(spec(nominal_temperature_effectiveness=.7,frost_protection=frost),outdoor_c=outside,before_temperature_c=outside,return_x=.001)
    assert r['actual_temperature_effectiveness']==eta
    assert r['selected_upstream_temperature_c']==pytest.approx(outside+eta*(20-outside))
    assert r['additional_generation_energy_kwh']==0. and not r['requirements']


def test_indirect48c_limits_recovery_to_actual_exhaust_frost_limit_and_correct_slope():
    frost=dict(method='INDIRECT_BYPASS',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=12.,indirect_limit_interpretation='source_declared_conserved_exhaust_capacity_normative_review_required')
    r=single(spec(nominal_temperature_effectiveness=.5,heat_recovery_control='controlled_bypass',frost_protection=frost),extract_m3_h=50.)
    assert r['selected_upstream_temperature_c']==4. and r['extract_after_recovery_temperature_c']==12.
    assert r['supply_temperature_derivative_by_extract_before_recovery']==.5
    assert abs(r['heat_exchange_residual_kwh'])<1e-14 and not r['requirements']
    assert r['controlled39_or_indirect48_interpretation_review_required']
    frost['indirect_limit_interpretation']='printed48c'
    printed=single(spec(nominal_temperature_effectiveness=.5,heat_recovery_control='controlled_bypass',frost_protection=frost),extract_m3_h=50.)
    assert printed['selected_upstream_temperature_c']==pytest.approx(.5*.5**.4*20)
    assert printed['extract_after_recovery_temperature_c']<12.
    assert 'recovery_exhaust_below_source_frost_limit'in printed['requirements']


@pytest.mark.parametrize('qs,qe',[(0.,100.),(100.,0.),(0.,0.)])
def test_no_two_sided_flow_is_not_an_invented_heat_or_moisture_source(qs,qe):
    r=single(supply_m3_h=qs,extract_m3_h=qe,return_temperature_c=20. if qe else None,return_x=.003 if qe else None)
    assert r['signed_recovered_total_heat77_kwh']==r['water_transfer_kg_h']==0.
    assert r['selected_upstream_temperature_c']==0. and abs(r['heat_exchange_residual_kwh'])<1e-14


def test_extract_fan_heat_uses_the_same_electricity_once_and_exhaust_closes():
    r=single(spec(extract_upstream_fan_air_heat_fraction=.5),extract_fan_electricity_kwh=.1)
    tr=20+.05/(100*1.204*.000279)
    assert r['extract_before_recovery_temperature_c']==pytest.approx(tr)
    assert r['extract_upstream_fan_air_heat_kwh']==.05
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(.3*100*1.204*.000279*tr)
    assert abs(r['heat_exchange_residual_kwh'])<1e-14


def test_invalid_40_corrections_are_rejected_not_clipped_and_phases_remain_requirements():
    with pytest.raises(ValueError,match='oříznout'):single(spec(nominal_temperature_effectiveness=.9,velocity_factor_C2=2.))
    r=single(spec(nominal_temperature_effectiveness=.9),extract_m3_h=50.,return_x=.02)
    assert 'dry_recovery_exchange_outside_passive_stream_capacity'in r['requirements']
    assert 'recovery_exhaust_condensation_or_ice_method_required'in r['requirements']
    r=single(outdoor_c=-30.,before_temperature_c=-30.)
    assert 'recovery_outdoor_state_outside_documented_frost_free_domain'in r['requirements']


def test_actual_return_includes_real_extract_leaks_and_previous_water_not_an_assumed_room():
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={'Z1':20.,'Z2':22.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];h=u['heat_recovery'];xe=r['rooms']['Z1']['outdoor_humidity_ratio_kg_kg']
    assert h['actual_return_temperature_c']==pytest.approx((20*20+24*22+4*10)/48,abs=1e-12)
    assert h['actual_return_humidity_ratio_kg_kg']==pytest.approx((20*.006+24*.008+4*xe)/48,abs=1e-12)
    eta=.3*(48/47)**.4;ts=10+eta*(h['actual_return_temperature_c']-10)
    assert u['served_heating_kwh']==pytest.approx(1.204*47*.000279*(20-ts),abs=1e-13)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12 and not u['requirements']


@pytest.mark.parametrize('fault',['missing_plate','wrong_position','extract_fan_heat'])
def test_leaky_recirculation_plate_requires_explicit_compatible_topology(fault):
    _,profile,_=source()
    raw=profile.model_dump(mode='json')
    boundary=models.RECIRCULATION_RECOVERY_BOUNDARY
    device=raw['devices'][0]
    device.update(unit_air_boundary=boundary,heat_recovery=spec(),recirculation=dict(
        source_basis=BASIS,position=boundary,
        extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
        return_reference_flow_m3_h=[12.]*8760))
    if fault=='missing_plate':
        device.pop('heat_recovery')
    elif fault=='wrong_position':
        device['recirculation']['position']=models.RECIRCULATION_BOUNDARY
    else:
        device['heat_recovery']['extract_upstream_fan_air_heat_fraction']=.5
    with pytest.raises(ValueError,match='Recirkulace'):
        models.AnnualDetailedAHU.model_validate(raw)


def test_leaky_recirculation_reports_unmet_exhaust_limit_during_direct_defrost():
    physical,profile,_=source()
    raw=profile.model_dump(mode='json')
    boundary=models.RECIRCULATION_RECOVERY_BOUNDARY
    raw['devices'][0].update(unit_air_boundary=boundary,heat_recovery=spec(frost_protection=dict(
        method='DIRECT',source_basis=BASIS,direct_lower_outdoor_limit_c=-10.,direct_upper_outdoor_limit_c=-3.,
        direct_effectiveness_at_minus15=.15,direct_effectiveness_at_minus7=.22,minimum_exhaust_leaving_temperature_c=15.)),
        recirculation=dict(source_basis=BASIS,position=boundary,
            extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',return_reference_flow_m3_h=[12.]*8760))
    raw['outdoor_relative_humidity_percent']=[20.]*8760
    prepared=core.Prepared(models.AnnualDetailedAHU.model_validate(raw),physical)
    weather=physical.zones[0].hours[744].model_copy(update={'temperature_c':-15.})
    result=core.hour(prepared,k=0,temperatures={z.id:20. for z in physical.zones},
        previous={z.id:.001 for z in physical.zones},weather=weather)
    unit=result['units']['U1']
    assert unit['heat_recovery']['actual_temperature_effectiveness']==.15
    assert unit['heat_recovery']['extract_after_recovery_temperature_c']<15.
    assert unit['heat_recovery']['additional_generation_energy_kwh']==0.
    assert {'physical_device_id':'U1','requirement':'recovery_exhaust_below_source_frost_limit'} in result['requirements']


def test_ground_source_precedes_current_recovery_and_is_not_double_counted():
    from test_penb_ground_air_preheat import spec as ground_spec
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));raw['devices'][0]['ground_air_preheater']=ground_spec()
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];g=u['ground_air_preheater'];h=u['heat_recovery']
    t=g['selected_upstream_temperature_c']+h['actual_temperature_effectiveness']*(h['actual_return_temperature_c']-g['selected_upstream_temperature_c'])
    assert h['selected_upstream_temperature_c']==pytest.approx(t)
    assert u['served_heating_kwh']==pytest.approx(1.204*47*.000279*(20-t),abs=1e-13)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_generation85_uses_recovered_state_and_own_correct_implicit_diagonal():
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));loss=loss_spec();loss['method']=RECOVERY_METHOD;raw['devices'][0]['normative_generation_loss']=loss
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    r=core.hour(prepared,**args);l=r['units']['U1']['normative_generation_loss'];z=loss['recipient_thermal_zone_id']
    assert l['supply_before_treatment_temperature_c']==r['units']['U1']['heat_recovery']['selected_upstream_temperature_c']
    args['temperatures'][z]+=.001;r2=core.hour(prepared,**args);l2=r2['units']['U1']['normative_generation_loss']
    assert -(l2['recipient_convective_heat_w']-l['recipient_convective_heat_w'])/.001==pytest.approx(l['own_room_heat_feedback_coefficient_w_k'],abs=1e-8)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_None_keeps_the_entire_before27_actual_source_hour():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before27-penb_detailed_ahu_core.py'
    sp=importlib.util.spec_from_file_location('backend._before27_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,s=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.mark.parametrize('bad',['missing_source','wrong_boundary','actual_into_reference','noHR_generation','physical_noHR_casing'])
def test_own_boundary_reference_and_generation_methods_are_required(bad):
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if bad=='missing_source':d.pop('heat_recovery')
    elif bad=='wrong_boundary':d['unit_air_boundary']='all_outdoor_no_AHU_internal_leakage_recirculation_recovery_or_ground_preheater'
    elif bad=='actual_into_reference':raw['role']='classification'
    elif bad=='noHR_generation':
        from test_penb_ahu_generation_loss import spec as loss_spec
        d['normative_generation_loss']=loss_spec()
    else:
        from test_penb_ahu_unit_casing import envelope as casing_spec
        d['external_casing_leakage']=casing_spec()
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.fixture(scope='module')
def executed():
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_9504_8760_native_carrier_and_current_source_recompute_match_hand(executed):
    cfg,compiled,active,r=executed;eta=.3*(48/47)**.4;tr=(44*20+4*10)/48;ts=10+eta*(tr-10)
    coil=1.204*47*.000279*(20-ts)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(coil,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+coil)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((47+48)*800/3600000*8760,abs=1e-8)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-11
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof


def test_G_PDF_and_no_gain_keep_real_units_and_own_recovery_source(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;t=reporting.systems_table(dict(cases={'actual':r}),closed());row=t['active_AHU'][0]
    assert row['heat_recovery']['method']==recovery.METHOD and row['seasonal_recovery_efficiency']is None
    assert row['zones'][0]['sensible_operating_effectiveness']is None
    assert row['zones'][0]['recovery_source_basis']==active.ahu['actual'].devices[0].heat_recovery.source_basis.model_dump(mode='json')
    assert row['heat_recovery']['maximum_heat_exchange_residual_kwh']<1e-12
    assert pdf.active_ahu_heat_recovery_note(row) and pdf.ventilation_recovery_cell(t['ventilation'][0])=='ZZT skutečných jednotek; hodinová bilance'
    assert 'návrhová účinnost'in pdf.ventilation_recovery_notes(t['ventilation'][0],t)[0][0]
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)


def test_API_schema_exposes_own_source_and_frost_methods():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        response=client.get('/api/penb/pipeline/schema');assert response.status_code==200
        assert recovery.METHOD in response.text and 'INDIRECT_BYPASS'in response.text and 'direct_effectiveness_at_minus15'in response.text


def test_normative_recovery_slope_uses_real_own_extract_donor_not_a_heat_only_recipient():
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['normative_generation_loss']=loss_spec(recipient_thermal_zone_id='Z1',method=RECOVERY_METHOD)
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    r=core.hour(prepared,**args);a=r['units']['U1']['normative_generation_loss'];args['temperatures']['Z1']+=.001
    b=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    assert a['own_extract_fraction_of_current_distribution_return']==pytest.approx(20/48)
    assert -(b['recipient_convective_heat_w']-a['recipient_convective_heat_w'])/.001==pytest.approx(a['own_room_heat_feedback_coefficient_w_k'],abs=1e-8)


@pytest.fixture(scope='module')
def combined():
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_composition import physical_sha
    from test_penb_ground_air_preheat import spec as ground_spec
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:
            if h.month==1:h.temperature_c=-15.
            elif h.month==2:h.temperature_c=-10.
    compiled['actual']=physical;raw=active.model_dump(mode='json');profile=raw['ahu']['actual'];profile['physical_input_sha256']=physical_sha(physical)
    frost=dict(method='DIRECT',source_basis=BASIS,direct_lower_outdoor_limit_c=-10.,direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.2,direct_effectiveness_at_minus7=.4,minimum_exhaust_leaving_temperature_c=0.)
    apply(profile,frost_protection=frost,extract_upstream_fan_air_heat_fraction=.5)
    d=profile['devices'][0];d['ground_air_preheater']=ground_spec();d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD)
    d['supply_fan_air_heat_fraction']=.5
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_complete_annual_combination_ground_direct_frost_normative_loss_and_two_real_fans(combined):
    cfg,compiled,active,r=combined;rows=r['current_ahu_result']['detailed_device_records']['U1'];expected=0.
    q=47*1.1;qe=48*1.05;rho=1.204;cp=.000279
    for k,(row,weather,h)in enumerate(zip(rows,compiled['actual'].zones[0].hours[744:],r['thermal']['hourly'])):
        tr=(20*h['zones']['Z1']['air_temperature_c']+24*h['zones']['Z2']['air_temperature_c']+4*weather.temperature_c)/48
        tr+=(qe*800/3600000)*.5/(rho*qe*cp)
        eta=.2 if weather.temperature_c<-10 else .4 if weather.temperature_c<-3 else .3*(qe/q)**.4
        t=row['ground_air_preheater']['selected_upstream_temperature_c'];t+=eta*(tr-t)
        rise=(q*800/3600000)*.5/(rho*q*cp)
        expected+=rho*q*cp*max(20-rise-t,0.)
        assert row['heat_recovery']['actual_temperature_effectiveness']==pytest.approx(eta)
        assert row['heat_recovery']['extract_before_recovery_temperature_c']==pytest.approx(tr,abs=1e-10)
        assert abs(row['heat_recovery']['heat_exchange_residual_kwh'])<1e-12
        assert not row['requirements']
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(expected,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+expected)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((q+qe)*800/3600000*8760,abs=1e-8)
    assert r['recoverable_loss_iterations']<8
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof


def test_mixed_annual_fresh_counterfactual_and_G_keep_frost_ground_losses_and_fans(combined):
    from backend import penb_active_reporting as reporting,penb_detailed_ahu_services as services
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=combined;t=reporting.systems_table(dict(cases={'actual':r}),closed());u=t['active_AHU'][0]
    assert {'heat_recovery','ground_air_preheater','normative_generation_loss'}<=u.keys()
    assert all(x['seasonal_recovery_efficiency']is None and 'bez ZZT'not in x['recovery_basis']for x in services.formal_fan_rows(r['systems']))
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(combined)


def test_PDF_refuses_tampered_recovered_energy_and_discloses_control_interpretation():
    from backend.penb_assessment_pdf import active_ahu_heat_recovery_note
    row=dict(physical_device_id='U1',heat_recovery=dict(method=recovery.METHOD,recovered_heat_already_in_air_not_second_M2_or_M3=True,
        extract_fan_heat_is_subset_of_same_fan_electricity=True,controlled39_or_indirect48_interpretation_review_required=True,
        product=spec(heat_recovery_control='controlled_bypass'),annual=dict(signed_recovered_sensible_heat_kwh=20.,signed_recovered_latent_heat_kwh=0.,
            signed_recovered_total_heat77_kwh=20.,recovered_heating_kwh=120.,recovered_cooling_kwh=100.,extract_upstream_fan_air_heat_kwh=10.)))
    text=active_ahu_heat_recovery_note(row);assert '0,120'in text and '0,100'in text and 'samostatné normové ověření'in text
    row['heat_recovery']['annual']['signed_recovered_total_heat77_kwh']=120.
    with pytest.raises(ValueError):active_ahu_heat_recovery_note(row)
