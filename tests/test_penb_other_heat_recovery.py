"""Current OTHER45b own curve, same air/water/native/G; no AnnexD proxy."""
import importlib.util
from pathlib import Path
from copy import deepcopy
import pytest
from backend import penb_other_heat_recovery as other,penb_detailed_heat_recovery as plate
from backend import penb_detailed_ahu_models as models,penb_active_coupling as coupling,penb_active_acceptance as acceptance
from backend.penb_active_systems import ActiveSystems
from test_penb_detailed_heat_recovery import spec as plate_spec
from test_penb_detailed_ahu_core import BASIS,source
from test_penb_detailed_ahu_main import context


def spec(**updates):
    r=plate_spec();r.update(method=other.METHOD,product_test_standard='source_documented_OTHER_temperature_and_moisture_product_functions',
        product_test_basis=BASIS,recovery_type='OTHER_non_rotating_manufacturer_temperature_and_moisture_functions',
        nominal_moisture_effectiveness=.5,moisture_effectiveness_basis=BASIS,
        moisture_function=dict(method='manufacturer_piecewise_linear_fx_other_at_actual_velocity43',source_basis=BASIS,
            argument_boundary='actual_EN16798_velocity43_same_whole_unit_mean_airflow_no_extrapolation',operating_domain_basis=BASIS,
            applicability='documented_velocity_only_dependence_for_selected_temperature_humidity_NO_CTRL_frost_free_domain',
            points=[dict(effective_velocity43_m_s=0.,moisture_factor45b=1.),dict(effective_velocity43_m_s=2.,moisture_factor45b=.8)]),
        rotor_factor_boundary='non_rotating_product_rotary_speed_factor_not_applicable_identity_in40_no_rotor_motor',
        air_boundary='normative_M5_ports_OTHER_all_outdoor_no_dry_air_cross_leakage_exterior_exhaust_phase_not_claimed')
    r.update(updates);return r


def operands(**updates):
    r=dict(k=0,outdoor_c=0.,before_temperature_c=0.,before_x=.002,return_temperature_c=20.,return_x=.004,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    r.update(updates);return r


def single(raw=None,**updates):return other.hour(other.Source.model_validate(raw or spec()),**operands(**updates))


def b7_direct():
    raw=spec(moisture_method=other.B7_DEFAULT,nominal_moisture_effectiveness=0.,moisture_function=None)
    raw['frost_protection']=dict(method='DIRECT',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=-10.,
        direct_lower_outdoor_limit_c=-10.,direct_upper_outdoor_limit_c=-3.,
        direct_effectiveness_at_minus15=.2,direct_effectiveness_at_minus7=.4)
    return raw


def owned_frost(method, *, dry=False):
    from test_penb_ahu_frost_preheat import spec as heater
    from test_penb_other_control_curve import source as grid

    raw=spec(frost_control_boundary=other.FROST_BOUNDARY,moisture_function=None,
        heat_recovery_control='controlled_bypass',
        controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')
    frost=dict(method=method,source_basis=BASIS,minimum_exhaust_leaving_temperature_c=0.)
    if method=='INDIRECT_PREHEAT':
        frost['preheater']=heater()
    else:
        frost['indirect_limit_interpretation']='printed48c'
    raw['frost_protection']=frost
    if dry:
        raw.update(moisture_method=other.B7_DEFAULT,nominal_moisture_effectiveness=0.)
    else:
        curve=grid()
        curve['applicability']='documented_nonrotating_product_on_attained_inlet_domain_including_selected_frost_control'
        raw.update(frost_moisture_function=curve,national_A7_selection_basis=BASIS)
    return raw


def test_OTHER45b_map_uses_attained_preheated_temperature_but_original_water():
    raw=owned_frost('INDIRECT_PREHEAT')
    raw['frost_moisture_function']['state_domain']['minimum_before_supply_temperature_c']=-1.
    kwargs=dict(outdoor_c=-10.,before_temperature_c=-10.,before_x=.0005,
        extract_m3_h=200.,required_upstream_c=10.)
    r=single(raw,**kwargs)
    assert r['frost_preheater']['actual_after_preheater_temperature_c']==pytest.approx(0.)
    assert r['frost_preheater_electricity90_kwh']==pytest.approx(1.204*100.*.000279*10.)
    assert r['manufacturer_moisture_factor45b']==.8
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(.0005+.5*.8*(.004-.0005))
    assert not r['requirements']
    raw['frost_moisture_function']['state_domain']['minimum_before_supply_temperature_c']=1.
    with pytest.raises(ValueError,match='mimo doloženou'):
        single(raw,**kwargs)


def test_OTHER45b_indirect_bypass_uses_same_actual_48c_path():
    raw=owned_frost('INDIRECT_BYPASS')
    r=single(raw,outdoor_c=-10.,before_temperature_c=-10.,before_x=.0005,
        extract_m3_h=200.,required_upstream_c=15.)
    path=10./(.3*2.**.4*30.)
    assert r['equation']=='39b/48c' and r['selected_upstream_temperature_c']==pytest.approx(0.)
    assert r['actual_recovery_air_path_fraction']==pytest.approx(path)
    assert r['manufacturer_moisture_factor45b']==pytest.approx(.2+(path-.5)*1.2)
    assert r['signed_recovered_latent_heat_kwh']>0.
    assert 'frost_preheater_electricity90_kwh' not in r


@pytest.mark.parametrize('missing',['national_A7_selection_basis','frost_control_boundary'])
def test_OTHER_nonzero_frost_requires_documented_map_selection(missing):
    raw=owned_frost('INDIRECT_PREHEAT')
    del raw[missing]
    with pytest.raises(ValueError):
        other.Source.model_validate(raw)


def test_OTHER_preheater_shortfall_is_retained_with_its_map():
    raw=owned_frost('INDIRECT_PREHEAT')
    raw['frost_protection']['preheater']['maximum_electric_input_kw']=.05
    r=single(raw,outdoor_c=-10.,before_temperature_c=-10.,before_x=.0005,
        extract_m3_h=200.,required_upstream_c=10.)
    assert r['frost_preheater_electricity90_kwh']==.05
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet' in r['requirements']


def test_OTHER_preheat_34_and_raw85_temperature_derivative_use_attained_core():
    from backend import penb_detailed_ahu_core as core
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    from test_penb_ahu_generation_loss import spec as loss

    physical, profile, _ = source()
    raw=apply(profile.model_dump(mode='json'))
    device=raw['devices'][0]
    device['heat_recovery']=owned_frost('INDIRECT_PREHEAT')
    device['heat_recovery']['frost_protection']['minimum_exhaust_leaving_temperature_c']=18.
    device['normative_generation_loss']=loss(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    profile=models.AnnualDetailedAHU.model_validate(raw)
    prepared=core.Prepared(profile,physical)
    arguments=dict(k=0,temperatures={z.zone_id:20. for z in profile.zones},
        previous={z.zone_id:.002 for z in profile.zones},
        weather=physical.zones[0].hours[744].model_copy(update={'temperature_c':-10.}))
    first=core.hour(prepared,**arguments)['units']['U1']
    heat=first['heat_recovery']
    loss_book=first['normative_generation_loss']
    assert heat['OTHER_frost_request34']['required34']['equation']=='34c'
    assert heat['frost_preheater_electricity90_kwh']>0.
    assert loss_book['actual_raw_SUP_hr_temperature_c']==heat['selected_upstream_temperature_c']
    arguments['temperatures']['Z1']+=.0001
    second=core.hour(prepared,**arguments)['units']['U1']['normative_generation_loss']
    assert loss_book['own_room_heat_feedback_coefficient_w_k']==pytest.approx(
        (loss_book['recipient_convective_heat_w']-second['recipient_convective_heat_w'])/.0001,abs=2e-6)


@pytest.mark.parametrize('outdoor,eta',[(-15.,.2),(-10.,.4),(0.,.3)])
def test_B7_direct_uses_46_temperature_without_invented_moisture_curve(outdoor,eta):
    r=single(b7_direct(),outdoor_c=outdoor,before_temperature_c=outdoor,before_x=.0005)
    assert r['actual_temperature_effectiveness']==eta
    assert r['selected_upstream_temperature_c']==pytest.approx(outdoor+eta*(20.-outdoor))
    assert r['selected_upstream_humidity_ratio_kg_kg']==.0005
    assert r['water_transfer_kg_h']==r['signed_recovered_latent_heat_kwh']==0.
    assert r['signed_recovered_total_heat77_kwh']==r['signed_recovered_sensible_heat_kwh']
    assert r['informative_B7_default_used'] and r['manufacturer_moisture_factor45b'] is None
    assert not r['requirements']


@pytest.mark.parametrize('conflict',['nominal','curve'])
def test_B7_cannot_be_combined_with_manufacturer_45b(conflict):
    raw=b7_direct()
    if conflict=='nominal':raw['nominal_moisture_effectiveness']=.3
    else:raw['moisture_function']=spec()['moisture_function']
    with pytest.raises(ValueError,match='B.7'):
        other.Source.model_validate(raw)


@pytest.mark.parametrize('qs,qe',[(100.,100.),(80.,100.)])
def test_own_manufacturer45b_and_actual43_hand_equations_water44_and_latent77(qs,qe):
    r=single(supply_m3_h=qs,extract_m3_h=qe);v=2.*qs/100.;fx=1.-.1*v;etax=.5*fx;eta=.3*(qe/qs)**.4
    x=.002+etax*(.004-.002);water=1.204*qs*(x-.002);heat=1.204*qs*.000279*eta*20.
    assert r['actual_face_velocity43_m_s']==v and r['manufacturer_moisture_factor45b']==pytest.approx(fx)
    assert r['effective_moisture_efficiency45b']==pytest.approx(etax)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-15)
    assert r['water_transfer_kg_h']==pytest.approx(water,abs=1e-14)
    assert r['signed_recovered_sensible_heat_kwh']==pytest.approx(heat,abs=1e-14)
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(heat+.680*water,abs=1e-14)
    assert r['normative_total_exhaust_water_ratio_kg_kg_dry']==pytest.approx(.004-water/(1.204*qe),abs=1e-15)
    assert abs(r['total_M5_water_balance_residual_kg_h'])<=r['total_M5_water_roundoff_budget_kg_h']
    assert r['extract_after_recovery_temperature_c']is None and not r['exterior_exhaust_physics_claimed']
    assert not r['rotor_motor_or_pump_inferred']and not r['requirements']


def test_signed_summer_water_and_real_SUP_phase_are_checked_after_own_transfer():
    r=single(spec(nominal_temperature_effectiveness=.8,nominal_moisture_effectiveness=.9),outdoor_c=30.,before_temperature_c=30.,before_x=.02,return_temperature_c=10.,return_x=.002)
    assert r['selected_upstream_temperature_c']==pytest.approx(14.)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(.02+.9*.8*(.002-.02))
    assert r['signed_recovered_latent_heat_kwh']<0
    assert 'recovery_supply_condensation_or_ice_method_required'not in r['requirements']
    assert 'OTHER_actual_supply_condensation_or_ice_method_required'not in r['requirements']
    bad=single(spec(nominal_temperature_effectiveness=.8,nominal_moisture_effectiveness=0.),outdoor_c=30.,before_temperature_c=30.,before_x=.02,return_temperature_c=10.,return_x=.002)
    assert 'OTHER_actual_supply_condensation_or_ice_method_required'in bad['requirements']


@pytest.mark.parametrize('qs,qe',[(0.,0.),(0.,100.),(100.,0.)])
def test_no_two_sided_airflow_has_no_inferred_transfer_or_manufacturer_extrapolation(qs,qe):
    r=single(supply_m3_h=qs,extract_m3_h=qe,return_temperature_c=20. if qe else None,return_x=.004 if qe else None)
    assert r['water_transfer_kg_h']==r['signed_recovered_total_heat77_kwh']==0.
    assert r['manufacturer_moisture_factor45b']is None


def test_actual_extract_water_shortfall_is_not_hidden_by_a_passive_efficiency_flag():
    r=single(extract_m3_h=1.,before_x=0.,return_x=.0001)
    assert 'OTHER_recovery_transfer_exceeds_actual_extract_water'in r['requirements']
    assert r['normative_total_exhaust_water_ratio_kg_kg_dry']<0


@pytest.mark.parametrize('fault',['sorted','extra_dimension','missing_basis','rotary_type','proposed_plate_HYG','controlled','frost','efficiency','curve_domain'])
def test_incomplete_wrong_type_or_out_of_domain_product_is_not_replaced_by_a_default(fault):
    raw=spec()
    if fault=='sorted':raw['moisture_function']['points'].reverse()
    elif fault=='extra_dimension':raw['moisture_function']['extra_factor']=1.
    elif fault=='missing_basis':raw['moisture_function'].pop('operating_domain_basis')
    elif fault=='rotary_type':raw['recovery_type']='ROT_HYG'
    elif fault=='proposed_plate_HYG':raw['recovery_type']='PLATE_HYG'
    elif fault=='controlled':raw.update(heat_recovery_control='controlled_bypass',controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')
    elif fault=='frost':raw['frost_protection'].update(method='DIRECT',minimum_outdoor_temperature_c=None,maximum_outdoor_temperature_c=None,direct_lower_outdoor_limit_c=-10.,direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.2,direct_effectiveness_at_minus7=.4)
    elif fault=='efficiency':raw['nominal_moisture_effectiveness']=1.;raw['moisture_function']['points'][-1]['moisture_factor45b']=2.
    with pytest.raises(ValueError):single(raw,supply_m3_h=101. if fault=='curve_domain'else 100.)


def apply(raw):
    d=raw['devices'][0];d['heat_recovery']=spec();d['unit_air_boundary']='all_outdoor_tight_OTHER_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    for z in raw['zones']:
        if z['zone_id']in('Z1','Z2'):z['internal_water_kg_h']=[.02]*8760
    return raw


@pytest.mark.parametrize('method',['DIRECT','INDIRECT_BYPASS','INDIRECT_PREHEAT'])
def test_actual_year_OTHER_frost_keeps_own_recovery_in_G_and_PDF(method):
    from backend import penb_active_composition as composition
    from backend import penb_active_reporting as reporting
    from backend import penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed

    cfg, compiled, active = context(isolated_passive=True)
    physical = compiled['actual'].model_copy(deep=True)
    for zone in physical.zones:
        for hour in zone.hours:
            hour.temperature_c = -10. if hour.month == 1 else 0.
    compiled['actual'] = physical
    raw = active.model_dump(mode='json')
    profile = apply(raw['ahu']['actual'])
    profile['physical_input_sha256'] = composition.physical_sha(physical)
    dry=method!='INDIRECT_PREHEAT'
    source=b7_direct() if method=='DIRECT' else owned_frost(method,dry=dry)
    if method!='DIRECT':
        source['frost_protection']['minimum_exhaust_leaving_temperature_c']=18.
        if method=='INDIRECT_BYPASS':
            source['nominal_temperature_effectiveness']=.7
    profile['devices'][0]['heat_recovery'] = source
    active = ActiveSystems.model_validate(raw)
    compiled['pipeline_active_systems'] = active.model_dump(mode='json')
    result = coupling.coupled_systems(physical, compiled['services'], cfg, active_systems=active, compiled=compiled)
    hours = result['current_ahu_result']['detailed_device_records']['U1']
    assert len(hours) == 8760
    assert all(not h['requirements'] for h in hours)
    if method=='DIRECT':
        assert hours[0]['heat_recovery']['actual_temperature_effectiveness'] == .4
    if dry:
        assert all(h['heat_recovery']['water_transfer_kg_h'] == 0. for h in hours)
    if method=='INDIRECT_BYPASS':
        assert any(h['heat_recovery']['actual_recovery_air_path_fraction']<1. for h in hours)
    if method=='INDIRECT_PREHEAT':
        assert sum(h['heat_recovery']['water_transfer_kg_h'] for h in hours)>0.
        assert sum(h['heat_recovery']['frost_preheater_electricity90_kwh'] for h in hours)>0.
        assert all(h['auxiliary_ventilation_electricity_kwh']==h['heat_recovery']['frost_preheater_electricity90_kwh'] for h in hours)
    proof = acceptance.evaluate(cfg, compiled, result)
    assert proof['verified'] and not proof['source_methods_accepted']
    row = reporting.systems_table(dict(cases={'actual': result}), closed())['active_AHU'][0]
    if dry:
        assert 'informativní výchozí hodnota podle B.7' in pdf.active_ahu_heat_recovery_note(row)
        row['heat_recovery']['annual']['signed_recovered_water_kg'] = .001
        with pytest.raises(ValueError, match='B.7'):
            pdf.active_ahu_heat_recovery_note(row)
    else:
        assert 'dosaženou vstupní teplotu' in pdf.active_ahu_heat_recovery_note(row)
        row['heat_recovery']['OTHER_frost_control']['same_attained_inlet_and_original_44_water']=False
        with pytest.raises(ValueError,match='Protimrazový účet OTHER'):
            pdf.active_ahu_heat_recovery_note(row)
        from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
        test_no_gain_witness_repredicts_source_with_real_passive_room_inventory((cfg,compiled,active,result))


def test_real_type_role_and_public_input_schema_are_owned():
    from fastapi.testclient import TestClient
    from backend.app import app
    _,p,_=source();raw=apply(p.model_dump(mode='json'));models.AnnualDetailedAHU.model_validate(raw)
    for fault in ['role','boundary']:
        bad=deepcopy(raw)
        if fault=='role':bad['role']='classification'
        else:bad['devices'][0]['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
        with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(bad)
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        r=client.get('/api/penb/pipeline/schema');assert r.status_code==200 and other.METHOD in r.text


def test_existing_plate_source_and_complete_hour_result_remain_exact():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before37-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before37_plate',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=plate_spec();a=plate.Source.model_validate(raw);b=old.Source.model_validate(raw)
    assert a.model_dump(mode='json')==b.model_dump(mode='json')
    assert plate.hour(a,**operands())==old.hour(b,**operands())


@pytest.fixture(scope='module')
def executed():
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    import os,json
    if os.environ.get('REBUILD_CAPTURE_OTHER_G')=='1':
        from backend import penb_active_reporting as reporting
        from test_penb_active_reporting import closed
        row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-OTHER-G-source.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    return cfg,compiled,active,r


def test_actual_year_native_water_and_carrier_use_same_OTHER_without_new_electricity(executed):
    cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1'];water=sum(h['heat_recovery']['water_transfer_kg_h']for h in rows)
    assert water>0
    assert all(h['heat_recovery']['method']==other.METHOD for h in rows)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    heat=r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+heat)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(95*800/3600000*8760,abs=1e-7)
    assert r['systems']['end_uses']['humidity']==0.
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_keep_manufacturer_function_water_and_no_rotor(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    assert row['heat_recovery']['method']==other.METHOD
    note=pdf.active_ahu_heat_recovery_note(row);assert 'Nerotační výrobek OTHER'in note
    assert 'rotor_auxiliary_electricity88a_kwh'not in row['heat_recovery']['annual']
    bad=deepcopy(row);bad['heat_recovery']['annual']['signed_recovered_water_kg']+=1.
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
