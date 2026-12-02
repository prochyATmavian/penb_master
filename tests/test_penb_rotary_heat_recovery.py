"""Own AnnexD equations, conserved actual rotary water and one motor."""
import math
import pytest
from backend import penb_rotary_heat_recovery as rotor,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_heat_recovery import spec as plate_spec
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(kind='ROT_SORP',**updates):
    constants=dict(source_basis=BASIS,C3=1.0182,C4=.0352,C5=.276,e1=-2.7,C6=16.4,C7=.918,C8=None,
        C9=.1,C10=-.098,C11=1.,C12=1.0533,C13=80000.,C14=15.,e2=-4.)
    if kind=='ROT_NH':constants.update(C6=248.,C7=-.240,C10=-.200)
    if kind=='ROT_HYG':constants.update(C6=129.,C7=.357,C8=23.8,C10=-.152)
    raw=plate_spec();raw.update(method=rotor.METHOD,recovery_type=kind,nominal_temperature_effectiveness=.3,
        nominal_moisture_effectiveness=.5,moisture_effectiveness_basis=BASIS,constants=constants,
        maximum_rotor_speed_rpm=20.,maximum_rotor_motor_input_kw=.12,rotor_motor_basis=BASIS,
        rotor_operation_fraction=1.,rotor_operation_basis=BASIS,
        rotor_time_boundary='actual_motor_duration88a_mean_airflow_state_no_second_fraction_on_air_exchange',
        stopped_rotor_boundary='source_declared_zero_exchange_at_zero_speed_without_parasitic_core_transfer',
        motor_heat_boundary='outside_conditioned_air_and_not_second_fan_heat',stopped_and_motor_heat_basis=BASIS,
        air_boundary='source_documented_no_dry_air_cross_leakage_carryover_purge_or_external_condensate_drain')
    raw.update(updates);return raw


def single(raw=None,**updates):
    args=dict(k=0,outdoor_c=10.,outdoor_x=.003,before_temperature_c=10.,before_x=.003,
        return_temperature_c=20.,return_x=.008,supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,
        rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    args.update(updates);return rotor.hour(rotor.Source.model_validate(raw or spec()),**args)


def apply(raw,**updates):
    d=raw['devices'][0];d['heat_recovery']=spec(**updates)
    d['unit_air_boundary']='all_outdoor_tight_rotary_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    return raw


@pytest.mark.parametrize('kind',['ROT_NH','ROT_HYG','ROT_SORP'])
def test_D1_D5_D10_44_45_77_and88_match_independent_numbers_and_conserve_both_streams(kind):
    raw=spec(kind);r=single(raw);c=raw['constants'];fn=1.0182-.0352*(1+.276)**(-2.7)
    xsat=.622*(611.2*math.exp(17.62*10/(243.12+10)))/(101325-611.2*math.exp(17.62*10/(243.12+10)))
    fd=max(0.,(c['C8']if kind=='ROT_HYG'else c['C6'])*(.008-xsat)+c['C7'])
    fqx=.9;fvx=c['C10']*(2-1.5)+1;fnx=max(0.,1.0533-80000*(20+15)**(-4))
    etax=.5*fd*fqx*fvx*fnx;x=.003+etax*(.008-.003);t=10+.3*fn*10
    assert r['rotation_correction_D1']==pytest.approx(fn)
    assert r['actual_moisture_effectiveness45a']==pytest.approx(etax,abs=1e-14)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-14)
    assert r['extract_after_recovery_humidity_ratio_kg_kg']==pytest.approx(.008-(x-.003),abs=1e-14)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(100*1.204*(.000279*(t-10)+.680*(x-.003)),abs=1e-13)
    assert r['rotor_auxiliary_electricity88a_kwh']==.12
    assert abs(r['water_exchange_residual_kg_h'])<1e-14 and abs(r['total_enthalpy_exchange_residual_kwh'])<1e-14


@pytest.mark.parametrize('target',[9.,11.,11.5,13.,25.])
def test_printed_Czech_D3_and_D1_agree_for_the_same_rotor(target):
    raw=spec(heat_recovery_control='SPEED_from_defining_D1',speed_solution='printed_D3_diagnostic',speed_solution_basis=BASIS)
    diagnostic=single(raw,required_upstream_c=target)
    numerical=single(dict(raw,speed_solution='D1_defining_relation_real_root_source_review_required'),required_upstream_c=target)
    for key in ('actual_rotor_speed_rpm','selected_upstream_temperature_c','rotor_auxiliary_electricity88a_kwh'):
        assert diagnostic[key]==pytest.approx(numerical[key],abs=1e-12)
    assert diagnostic['csn_511613_d1_d3_equivalence_verified']
    assert not diagnostic['requirements']


def test_SPeed_real_root_satisfies_defining_D1_and_the_own_temperature_target():
    raw=spec(heat_recovery_control='SPEED_from_defining_D1',speed_solution='D1_defining_relation_real_root_source_review_required',speed_solution_basis=BASIS)
    r=single(raw,required_upstream_c=11.5)
    rpm=r['actual_rotor_speed_rpm'];fn=1.0182-.0352*(rpm/20+.276)**(-2.7)
    assert 0<rpm<20 and fn==pytest.approx(.5,abs=1e-14)
    assert r['selected_upstream_temperature_c']==pytest.approx(11.5,abs=1e-13)
    assert abs(r['defining_D1_solution_residual'])<1e-14 and r['csn_511613_d1_d3_equivalence_verified']
    assert r['supply_temperature_derivative_by_extract_before_recovery']==0.
    assert r['rotor_auxiliary_electricity88a_kwh']==pytest.approx(.12*rpm/20)


def test_stopped_rotor_is_an_explicit_zero_boundary_not_a_negative_D1_efficiency():
    assert rotor.rotation_factor(rotor.Constants.model_validate(spec()['constants']),0.,20.)<0.
    r=single(spec(rotor_operation_fraction=0.))
    assert r['actual_rotor_speed_rpm']==r['signed_recovered_total_heat77_kwh']==r['water_transfer_kg_h']==r['rotor_auxiliary_electricity88a_kwh']==0.
    assert r['selected_upstream_temperature_c']==10. and r['selected_upstream_humidity_ratio_kg_kg']==.003


def test_rotor_motor_can_run_without_airflow_without_creating_an_attained_heat_water_state():
    r=single(supply_m3_h=0.,extract_m3_h=0.,return_temperature_c=None,return_x=None)
    assert r['rotor_auxiliary_electricity88a_kwh']==.12
    assert r['signed_recovered_total_heat77_kwh']==r['water_transfer_kg_h']==0.


def test_current_unit_water_treatment_starts_at_recovered_x_and_same_exhaust_pays_the_water():
    physical,p,s=source();p=models.AnnualDetailedAHU.model_validate(apply(p.model_dump(mode='json')))
    out=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=out['units']['U1'];h=u['heat_recovery'];book=out['device_air_books']['U1']
    assert h['water_transfer_kg_h']>0. and abs(out['water']['actual_source_treatment_water_kg_h'])<1e-12
    assert book['actual_return_stream_water_after_recovery_kg_h']==pytest.approx(book['previous_return_water_kg_h']-h['water_transfer_kg_h'],abs=1e-13)
    assert abs(out['water']['global_balance_residual_kg'])<1e-12 and not u['requirements']
    assert u['auxiliary_ventilation_electricity_kwh']==.12


def test_None_keeps_the_whole_before28_source_hour():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before28-penb_detailed_ahu_core.py'
    sp=importlib.util.spec_from_file_location('backend._before28_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,s=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.mark.parametrize('fault',['missing_D_constants','wrong_type','hidden_D3','bad_air_time','actual_reference'])
def test_no_invented_coefficients_wrong_core_or_implicit_rotor_duration(fault):
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if fault=='missing_D_constants':d['heat_recovery']['constants'].pop('C3')
    elif fault=='wrong_type':d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    elif fault=='hidden_D3':d['heat_recovery']['heat_recovery_control']='SPEED_from_defining_D1'
    elif fault=='bad_air_time':d['heat_recovery']['rotor_operation_fraction']=.2
    else:raw['role']='classification'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.fixture(scope='module')
def executed():
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    for z in raw['ahu']['actual']['zones']:z['internal_water_kg_h']=[.005]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_real_9504_8760_coil_gas_fans_and_motor_once_with_actual_latent_transfer(executed):
    cfg,compiled,active,r=executed;fn=1.0182-.0352*(1+.276)**(-2.7);eta=.3*(48/47)**.4*fn
    tr=(44*20+4*10)/48;ts=10+eta*(tr-10);heat=1.204*47*.000279*(20-ts)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(heat,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+heat)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(((47+48)*800/3600000+.12)*8760,abs=1e-8)
    rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert sum(h['heat_recovery']['water_transfer_kg_h']for h in rows)>10.
    assert max(abs(h['heat_recovery']['water_exchange_residual_kg_h'])for h in rows)<1e-12
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-11
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof


def test_G_PDF_no_gain_and_formal_fans_keep_rotor_auxiliary_and_water_separate(executed):
    from backend import penb_active_reporting as reporting,penb_detailed_ahu_services as services,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;t=reporting.systems_table(dict(cases={'actual':r}),closed());row=t['active_AHU'][0]
    assert row['zones'][0]['moisture_operating_effectiveness']is None
    h=row['heat_recovery'];assert h['method']==rotor.METHOD
    assert h['annual']['rotor_auxiliary_electricity88a_kwh']==pytest.approx(.12*8760)
    assert h['annual']['signed_recovered_water_kg']>10.
    assert 'Rotační výměník'in pdf.active_ahu_heat_recovery_note(row)
    fans=services.formal_fan_rows(r['systems']);assert sum(x['annual_mwh']for x in fans)*1000==pytest.approx((47+48)*800/3600000*8760)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)


def test_a_stopped_rotor_does_not_recover_heat_from_a_direct_defrost_nameplate():
    frost=dict(method='DIRECT',source_basis=BASIS,direct_lower_outdoor_limit_c=-10.,direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.2,direct_effectiveness_at_minus7=.4,minimum_exhaust_leaving_temperature_c=0.)
    r=single(spec(rotor_operation_fraction=0.,frost_protection=frost),outdoor_c=-15.,before_temperature_c=-15.,outdoor_x=.001,before_x=.001)
    assert r['selected_upstream_temperature_c']==-15. and r['signed_recovered_total_heat77_kwh']==0.


def test_D1_numerical_domain_is_rejected_without_infinite_or_complex_results():
    raw=spec();raw['constants']['C5']=1e-300;raw['constants']['e1']=-100.
    c=rotor.Constants.model_validate(raw['constants'])
    with pytest.raises(ValueError,match='reprezentovatelná'):rotor.rotation_factor(c,0.,20.)


def test_complete_before28_plate_hour_is_unchanged_by_the_optional_rotary_producer():
    import importlib.util
    from pathlib import Path
    from test_penb_detailed_heat_recovery import apply as apply_plate
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before28-penb_detailed_ahu_core.py'
    sp=importlib.util.spec_from_file_location('backend._before28_plate_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,s=source();p=models.AnnualDetailedAHU.model_validate(apply_plate(p.model_dump(mode='json')))
    args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


def test_rotary_and_ground_condensate_have_one_independent_actual_water_book():
    from test_penb_ground_air_preheat import spec as ground_spec
    physical,p,s=source()
    for z in physical.zones:z.hours[744].temperature_c=30.
    raw=apply(p.model_dump(mode='json'));d=raw['devices'][0];d['ground_air_preheater']=ground_spec(documented_inner_area_U_w_m2k=100.)
    raw['outdoor_relative_humidity_percent'][0]=80.
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,
        temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];g=u['ground_air_preheater'];h=u['heat_recovery']
    assert g['actual_condensate_drain_kg_h']>.5
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert abs(r['water']['actual_source_treatment_water_kg_h'])<1e-12
    assert h['signed_recovered_latent_heat_kwh']==pytest.approx(.680*h['water_transfer_kg_h'])


@pytest.fixture(scope='module')
def speed_year():
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'],
        heat_recovery_control='SPEED_from_defining_D1',speed_solution='D1_defining_relation_real_root_source_review_required',speed_solution_basis=BASIS)
    raw['ahu']['actual']['devices'][0]['supply_target_temperature_c']=[11.5]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,result


def test_speed_controller_is_recomputed_for_the_actual_current_year_and_no_gain(speed_year):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=speed_year;rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert all(0<h['heat_recovery']['actual_rotor_speed_rpm']<20. for h in rows)
    assert max(abs(h['heat_recovery']['defining_D1_solution_residual'])for h in rows)<1e-13
    assert all(abs(h['heat_recovery']['selected_upstream_temperature_c']-11.5)<1e-10 for h in rows)
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']<1e-7
    p=acceptance.evaluate(cfg,compiled,r);assert p['verified'],p
    table=reporting.systems_table(dict(cases={'actual':r}),closed());row=table['active_AHU'][0]
    assert 'Shoda výpočtu otáček D.1 a D.3 je ověřena' in pdf.active_ahu_heat_recovery_note(row)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(speed_year)


def test_public_source_schema_exposes_rotary_input_and_both_speed_choices():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        response=client.get('/api/penb/pipeline/schema');assert response.status_code==200
        assert rotor.METHOD in response.text and 'printed_D3_diagnostic'in response.text and 'D1_defining_relation_real_root_source_review_required'in response.text


def test_speed_generation_loss_uses_the_derivative_of_the_actual_controlled_D1_state():
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,s=source();raw=apply(p.model_dump(mode='json'),heat_recovery_control='SPEED_from_defining_D1',
        speed_solution='D1_defining_relation_real_root_source_review_required',speed_solution_basis=BASIS)
    d=raw['devices'][0];d['supply_target_temperature_c']=[11.5]*8760
    d['normative_generation_loss']=loss_spec(recipient_thermal_zone_id='Z1',method=RECOVERY_METHOD)
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    r=core.hour(prepared,**args);u=r['units']['U1'];a=u['normative_generation_loss']
    args['temperatures']['Z1']+=.001;b=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    assert u['heat_recovery']['supply_temperature_derivative_by_extract_before_recovery']==0.
    assert -(b['recipient_convective_heat_w']-a['recipient_convective_heat_w'])/.001==pytest.approx(a['own_room_heat_feedback_coefficient_w_k'],abs=1e-8)


def test_PDF_rotor_water_and_motor_are_independently_checked_not_only_the_net_heat():
    from backend.penb_assessment_pdf import active_ahu_heat_recovery_note
    h=dict(method=rotor.METHOD,recovered_heat_already_in_air_not_second_M2_or_M3=True,extract_fan_heat_is_subset_of_same_fan_electricity=True,
        product=spec(),annual=dict(signed_recovered_sensible_heat_kwh=120.,signed_recovered_latent_heat_kwh=-13.6,signed_recovered_total_heat77_kwh=106.4,
        recovered_heating_kwh=106.4,recovered_cooling_kwh=0.,extract_upstream_fan_air_heat_kwh=0.,rotor_auxiliary_electricity88a_kwh=20.,signed_recovered_water_kg=-20.))
    row=dict(physical_device_id='U1',heat_recovery=h);assert '-20,000'in active_ahu_heat_recovery_note(row)
    h['annual']['signed_recovered_water_kg']=-10.
    with pytest.raises(ValueError,match='latentní'):active_ahu_heat_recovery_note(row)
