"""Independent printed25/26,35c,36/37/38 and50 operands. Not main proof."""
from copy import deepcopy
import pytest
from backend import penb_recovery_flow_correction as correction
from test_penb_detailed_ahu_core import BASIS


def spec(kind='PLATE',sup='DOWN_HR',eta='UP_HR',**updates):
    r=dict(method=correction.METHOD,source_basis=BASIS,recovery_type=kind,SUP_FAN_LOC=sup,ETA_FAN_LOC=eta,
        coefficients=dict(selection='printed_current_B5_default',source_basis=BASIS),
        recirculation_boundary='no_intentional_recirculation_printed35c',
        module_boundary='standardized_Table4_M5_cut_not_measured_crossleak_carryover_purge_paths',boundary_basis=BASIS)
    r.update(updates);return r


@pytest.mark.parametrize('kind',['PLATE','ROT_NH','ROT_HYG','ROT_SORP','PUMP_CIRC'])
@pytest.mark.parametrize('sup,eta,rotor',[('UP_HR','UP_HR',(1.04,1.,1.)),('UP_HR','DOWN_HR',(1.10,1.10,1.)),
    ('DOWN_HR','UP_HR',(1.10,1.10,.909)),('DOWN_HR','DOWN_HR',(1.02,1.,.98))])
def test_current_B5_exact_primary_rows_and25_26_casing_composition(kind,sup,eta,rotor):
    source=correction.Source.model_validate(spec(kind,sup,eta));fs,fe,fo=(1.02,1.02,1.02)if kind=='PLATE'else (1.,1.,1.)if kind=='PUMP_CIRC'else rotor
    r=correction.flows(source,k=0,supply_distribution_m3_h=47.,extract_distribution_m3_h=48.,supply_AHU_casing_correction=1.1,extract_AHU_casing_correction=1.2)
    assert r['supply_fan25_m3_h']==pytest.approx(47*1.1*((1-fo)+fo*fs),abs=1e-12)
    assert r['extract_fan26_m3_h']==pytest.approx(48*1.2*((1-fo)+fo*fe),abs=1e-12)
    assert r['outdoor_factor_after_recovery']==fo
    assert r['supply_HR_standardized_surplus_m3_h']==pytest.approx(r['supply_fan25_m3_h']-47*1.1,abs=1e-12)
    assert not r['whole_physical_internal_paths_claimed']


def test_OTHER_has_only_own_product_and_hourly_factors_are_not_replaced_by_B5():
    with pytest.raises(ValueError):correction.Source.model_validate(spec('OTHER'))
    raw=spec('OTHER',coefficients=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=[1.03,1.04]*4380,extract_recovery_leakage_factor=1.02,
        outdoor_factor_after_recovery=[.97,.96]*4380,operating_domain_basis=BASIS))
    s=correction.Source.model_validate(raw)
    assert correction.factors(s,0)['supply_recovery_leakage_factor']==1.03
    assert correction.factors(s,1)['outdoor_factor_after_recovery']==.96


def test_uncontrolled36a_37_38_keep_printed_factor_above_one_and_actual_local_derivative():
    s=correction.Source.model_validate(spec());f=1.02;pre=0.;returned=20.;eta=.3;t=pre+eta*(returned-pre)
    args=dict(k=0,core_supply_c=t,core_supply_x=.002,extract_HR_inlet_c=returned,extract_distribution_x=.006,core_temperature_derivative_by_return=eta)
    r=correction.state(s,**args)
    assert r['selected_upstream_temperature_c']==pytest.approx((1-f)*returned+f*t,abs=1e-13)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx((1-f)*.006+f*.002,abs=1e-15)
    assert r['actual_normative_outdoor_factor38']==1.02
    delta=1e-4;a=dict(args,extract_HR_inlet_c=returned+delta,core_supply_c=pre+eta*(returned+delta-pre));b=dict(args,extract_HR_inlet_c=returned-delta,core_supply_c=pre+eta*(returned-delta-pre))
    finite=(correction.state(s,**a)['selected_upstream_temperature_c']-correction.state(s,**b)['selected_upstream_temperature_c'])/(2*delta)
    assert r['supply_temperature_derivative_by_distribution_return']==pytest.approx(finite,abs=1e-9)
    assert not r['whole_physical_internal_paths_claimed']


def test_equal_core_return_uses38a_without_division_and_negative_water_is_not_clipped():
    s=correction.Source.model_validate(spec());args=dict(k=0,core_supply_c=20.,core_supply_x=.002,extract_HR_inlet_c=20.,extract_distribution_x=.006,core_temperature_derivative_by_return=.3)
    r=correction.state(s,**args);assert r['outdoor_equation']=='38a'and r['actual_normative_outdoor_factor38']==1.02
    r=correction.state(s,**dict(args,core_supply_x=0.));assert r['selected_upstream_humidity_ratio_kg_kg']<0
    assert r['requirements']==['normative_recovery_correction_negative_humidity_domain']


def test_controlled36b_needs_independent34_and_derivative_and50_has_own_limit():
    s=correction.Source.model_validate(spec());args=dict(k=0,core_supply_c=20.,core_supply_x=.002,extract_HR_inlet_c=26.,extract_distribution_x=.006,core_temperature_derivative_by_return=.7)
    with pytest.raises(ValueError):correction.state(s,**args,HR_controlled=True)
    r=correction.state(s,**args,HR_controlled=True,required_HR_supply_c=19.,required_HR_derivative_by_return=.2)
    assert r['temperature_equation']=='36b'and r['selected_upstream_temperature_c']==19.
    r=correction.state(s,**args,adiabatic_cooling_active=True,required_AHU_supply_c=18.)
    assert r['temperature_equation']=='50'and r['selected_upstream_temperature_c']==18. and r['supply_temperature_derivative_by_distribution_return']==0.
    r=correction.state(s,**args,adiabatic_cooling_active=True)
    assert r['selected_upstream_temperature_c']==20. and r['no_external_NOCTRL_bound50_is_invented']


def test_zero_flow_and_invalid_time_do_not_invent_internal_path():
    s=correction.Source.model_validate(spec());r=correction.flows(s,k=0,supply_distribution_m3_h=0.,extract_distribution_m3_h=0.)
    assert r['supply_fan25_m3_h']==r['extract_fan26_m3_h']==0.
    with pytest.raises(ValueError):correction.factors(s,8760)


def apply(raw):
    from test_penb_detailed_heat_recovery import spec as hr_spec
    d=raw['devices'][0];d['recovery_flow_correction']=spec()
    d['heat_recovery']=hr_spec(air_boundary='normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed')
    d['unit_air_boundary']='standardized_M5_recovery_corrections_on_owned_core_no_microscopic_internal_path_claim'
    return raw


@pytest.mark.parametrize('loss',[False,True])
def test_actual_main_hour_uses_corrected_fan_and_raw_distribution_return_with_closed_standardized_water(loss):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if loss:d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,
        temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];c=u['recovery_flow_correction'];f=c['flows'];hr=u['heat_recovery']
    assert u['actual_unit_supply_m3_h']==pytest.approx(f['supply_fan25_m3_h'])
    assert u['actual_unit_extract_m3_h']==pytest.approx(f['extract_fan26_m3_h'])
    assert hr['actual_return_temperature_c']==pytest.approx((44*20+4*10)/48)
    assert u['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-12)
    assert c['selected_upstream_temperature_c']==pytest.approx((1-1.02)*hr['extract_before_recovery_temperature_c']+1.02*hr['selected_upstream_temperature_c'])
    assert u['total_fan_electricity_kwh']==pytest.approx((f['supply_fan25_m3_h']+f['extract_fan26_m3_h'])*800/3600000)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert 'standardized_unit_module_cut_water_kg_h'in r['water']
    assert not r['water']['exterior_exhaust_physics_claimed']


@pytest.mark.parametrize('fault',['physical_boundary','wrong_family','wrong_fan_layout','reference','fan_rating'])
def test_main_cannot_relabel_physical_product_or_reference_and_includes_true_fan_ratings(fault):
    from backend import penb_detailed_ahu_models as models
    from test_penb_detailed_ahu_core import source
    _,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if fault=='physical_boundary':d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    elif fault=='wrong_family':d['recovery_flow_correction']['recovery_type']='ROT_HYG'
    elif fault=='wrong_fan_layout':d['recovery_flow_correction']['SUP_FAN_LOC']='UP_HR'
    elif fault=='reference':raw['role']='classification'
    else:d['supply_fan']['nominal_flow_m3_h']=47.5
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('kind',['ROT_SORP','PUMP_CIRC','OTHER'])
def test_other_source_core_types_use_same_standardized_water_and_owned_coefficients(kind):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source
    from test_penb_rotary_heat_recovery import spec as rotor_spec
    from test_penb_liquid_loop_recovery import spec as loop_spec
    from test_penb_other_heat_recovery import spec as other_spec
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if kind=='ROT_SORP':
        hr=rotor_spec(air_boundary='normative_M5_ports_no_dry_air_cross_leakage_carryover_or_purge_exterior_exhaust_phase_not_claimed')
    elif kind=='PUMP_CIRC':hr=loop_spec(air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
    else:hr=other_spec()
    d['heat_recovery']=hr;d['recovery_flow_correction']=spec(kind)
    if kind=='OTHER':d['recovery_flow_correction']['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=.97,operating_domain_basis=BASIS)
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,
        temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    assert r['units']['U1']['recovery_flow_correction']['actual_normative_outdoor_factor38']<=1.
    assert not r['water']['exterior_exhaust_physics_claimed']


def test_own_temperature_generation_feedback_is_derivative_of_raw_SUP_hr_before36():
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));raw['devices'][0]['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical);args=dict(k=0,
        temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    a=core.hour(prepared,**args)['units']['U1']['normative_generation_loss'];args['temperatures']['Z1']+=.0001
    b=core.hour(prepared,**args)['units']['U1']['normative_generation_loss']
    assert a['own_room_heat_feedback_coefficient_w_k']==pytest.approx(-(b['recipient_convective_heat_w']-a['recipient_convective_heat_w'])/.0001,abs=1e-8)


def test_absent_option_keeps_previous_whole_source_hour():
    import importlib.util
    from pathlib import Path
    from backend import penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before41-penb_detailed_ahu_core.py')
    sp=importlib.util.spec_from_file_location('backend._before41_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,_=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert 'recovery_flow_correction'not in p.devices[0].model_dump(mode='json')
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


def test_API_exposes_owned_coefficients_without_changing_projects():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        r=client.get('/api/penb/pipeline/schema');assert r.status_code==200 and correction.METHOD in r.text
        assert r.json()['coverage']['prescribed_recovery_controls34_50']
        assert r.json()['coverage']['all_building_and_system_combinations_supported']is False


@pytest.mark.parametrize('supply,extract',[(0.,0.),(0.,48.),(47.,0.)])
def test_no_two_sided_actual_flow_does_not_invent_return_mixing_or_water(supply,extract):
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));n=raw['devices'][0]['network']
    n['actual_supply_duct_inlet_m3_h']=[supply]*8760;n['actual_extract_duct_outlet_m3_h']=[extract]*8760
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,
        temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];c=u['recovery_flow_correction']
    assert c['no_two_sided_recovery_mixing_state_not_attained']and c['standardized_internal_water_cut_per_kg_dry_air']==0.
    assert abs(r['water']['global_balance_residual_kg'])<1e-12
    if not supply:assert u['actual_supply_temperature_c']is None


@pytest.fixture(scope='module')
def executed():
    from backend import penb_active_coupling as coupling
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_native_year_source_fan_carrier_and_both_normative_water_cuts(executed):
    from backend import penb_active_acceptance as acceptance
    cfg,compiled,active,r=executed;qs=47*1.0204;qe=48*1.0204;tr=(44*20+4*10)/48;eta=.3*(1.+(qe-qs)/(qs*1.02))**.4
    core_t=10+eta*(tr-10);post=(1-1.02)*tr+1.02*core_t;heat=1.204*qs*.000279*(20-post)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(heat,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+heat)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((qs+qe)*800/3600000*8760,abs=1e-7)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_keep_normative_factor_and_no_measured_internal_path_claim(executed):
    import json,os
    from pathlib import Path
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    assert 'Normové korekce'in pdf.active_ahu_recovery_correction_note(row)
    c=row['recovery_flow_correction'];assert c['normative_outdoor_factor38_range']==[1.02,1.02]
    assert not c['whole_physical_internal_paths_claimed']
    if os.environ.get('REBUILD_CAPTURE_HR_CORRECTION_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-HR-flow-correction-G-source.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
