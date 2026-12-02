"""Current printed40/45–47 dependency chain; authored, not vendor acceptance."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from backend import penb_ahu_frost_preheat as fp,penb_detailed_heat_recovery as plate
from backend import penb_detailed_ahu_core as core,penb_detailed_ahu_models as models
from test_penb_ahu_frost_preheat import spec as fp_spec,product as fp_product
from test_penb_detailed_heat_recovery import single as plate_hour,spec as plate_spec
from test_penb_detailed_ahu_core import BASIS,source as fixture
from test_penb_controlled_recovery34 import apply_controlled


def source44(**updates):
    return fp_spec(inlet_boundary='same_outdoor_path_owned35_38_no_ground_actual_inlet_power_separate_literal90_quantity',
        formula47_boundary='printed47b_owned35_SUP_fraction_over_effective_ETA_not_silently_inverted',**updates)


@pytest.mark.parametrize('capacity,expected_temperature,expected_power,derivative',[(3.,4.,1.12,-.8),(.4,-5.,.4,0.),(.0001,-9.99875,.0001,0.)])
def test_47_90_nonunit_hand_case_uses_effective_exhaust_denominator_and_real_capacity(capacity,expected_temperature,expected_power,derivative):
    s=fp.Source.model_validate(source44(maximum_electric_input_kw=capacity))
    r=fp.hour(s,k=0,before_c=-10.,required_hr_supply_c=20.,extract_inlet_c=20.,minimum_exhaust_c=0.,
        supply_m3_h=100.,extract_m3_h=120.,rho_kg_m3=1.,cp_kwh_kgk=.001,
        minimum_outdoor_factor35=.8,actual_outdoor_factor38=.8,outdoor_temperature_c=-10.)
    # 100*.8/(120-100*.2)=.8, request20-20*.8=4C;
    # actual air capacity=.08 kWh/K, need14*.08=1.12kWh.
    assert r['prescribed_ratio47']==pytest.approx(.8,abs=1e-15)
    assert r['requested_frost_inlet_temperature_c']==pytest.approx(4.,abs=1e-14)
    assert r['numeric_after_preheater_temperature_c']==pytest.approx(expected_temperature,abs=1e-12)
    assert r['electricity90_kwh']==pytest.approx(expected_power,abs=1e-15)
    assert r['derivative_by_actual_extract_inlet_k_k']==derivative
    assert abs(r['preheater_air_electric_first_law_residual_kwh'])<1e-14


def test_same_actual_inlet_power_does_not_purchase_upstream_fan_heat_again():
    s=fp.Source.model_validate(source44())
    r=fp.hour(s,k=0,before_c=-8.,required_hr_supply_c=20.,extract_inlet_c=20.,minimum_exhaust_c=0.,
        supply_m3_h=100.,extract_m3_h=120.,rho_kg_m3=1.,cp_kwh_kgk=.001,
        minimum_outdoor_factor35=.8,actual_outdoor_factor38=.8,outdoor_temperature_c=-10.)
    assert r['electricity90_kwh']==pytest.approx(.96,abs=1e-14)
    assert r['literal90_outdoor_reference_kwh']==pytest.approx(1.12,abs=1e-14)
    assert r['actual90_minus_literal_outdoor_reference_kwh']==pytest.approx(-.16,abs=1e-14)
    assert r['literal90_is_not_second_purchased_input']


@pytest.mark.parametrize('fault',['missing35','old_boundary','wrong_pair','negative_denominator'])
def test_no_implicit_factor_or_invalid_exhaust_capacity(fault):
    raw=source44();args=dict(k=0,before_c=-10.,required_hr_supply_c=20.,extract_inlet_c=20.,minimum_exhaust_c=0.,
        supply_m3_h=100.,extract_m3_h=120.,rho_kg_m3=1.,cp_kwh_kgk=.001,
        minimum_outdoor_factor35=.8,actual_outdoor_factor38=.8,outdoor_temperature_c=-10.)
    if fault=='missing35':args.pop('minimum_outdoor_factor35')
    elif fault=='old_boundary':raw=fp_spec()
    elif fault=='wrong_pair':raw['formula47_boundary']=fp_spec()['formula47_boundary']
    else:args['extract_m3_h']=10.
    with pytest.raises(ValueError):fp.hour(fp.Source.model_validate(raw),**args)


def test_literal48c_uses_the_same35_effective_exhaust_ratio():
    raw=plate_spec(nominal_temperature_effectiveness=.9,heat_recovery_control='controlled_bypass')
    raw['frost_protection']=dict(method='INDIRECT_BYPASS',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=12.,indirect_limit_interpretation='printed48c')
    r=plate_hour(raw,outdoor_c=0.,before_temperature_c=0.,return_temperature_c=20.,required_upstream_c=20.,
        supply_m3_h=100.,extract_m3_h=120.,_minimum_outdoor_factor35=.8)
    assert r['selected_upstream_temperature_c']==pytest.approx(6.4,abs=1e-12)
    assert r['supply_temperature_derivative_by_extract_before_recovery']==pytest.approx(.8,abs=1e-15)


@pytest.mark.parametrize('factor',[.8,1.,1.02])
def test_loop88b_uses_same_actual38_volume_and_norm77_partload(factor):
    from test_penb_liquid_loop_recovery import single,spec
    r=single(spec(maximum_recovery_output_kw=.15),_minimum_outdoor_factor35=factor)
    heat=1.204*.000279*100.*factor*3.
    expected=100.*factor*.03/1000.*max(.5,heat/.15)**2.5
    assert r['prescribed_recovery77_used_in_pump88b_kwh']==pytest.approx(heat,abs=1e-15)
    assert r['pump_auxiliary_electricity88b_kwh']==pytest.approx(expected,abs=1e-15)
    assert r['same_prescribed77_and_actual38_in_pump88b']


def corrected_raw(kind='PLATE',factor=.8,preheat=False):
    physical,p,_=fixture();raw=apply_controlled(p.model_dump(mode='json'));d=raw['devices'][0]
    if kind=='OTHER':
        from test_penb_OTHER_controlled45b import apply
        apply(raw)
    if preheat:
        d['heat_recovery']=fp_product();d['heat_recovery']['air_boundary']='normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed'
        d['heat_recovery']['frost_protection']['preheater']=source44()
    d['recovery_flow_correction']['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=factor,operating_domain_basis=BASIS)
    return physical,raw


@pytest.mark.parametrize('kind',['PLATE','OTHER'])
@pytest.mark.parametrize('factor',[.8,1.02])
def test_real_main77_is_factor_weighted_raw_core_before36_not_apparent_mixing(kind,factor):
    physical,raw=corrected_raw(kind,factor);p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];h=u['heat_recovery'];q=h['prescribed_energy77'];c=u['recovery_flow_correction']
    assert q['signed_recovered_sensible_heat_kwh']==pytest.approx(factor*h['signed_recovered_sensible_heat_kwh'],abs=1e-13)
    assert q['signed_recovered_latent_heat_kwh']==pytest.approx(factor*h['signed_recovered_latent_heat_kwh'],abs=1e-13)
    assert q['signed_recovered_water_kg']==pytest.approx(factor*h['water_transfer_kg_h'],abs=1e-13)
    assert c['prescribed_energy79']['signed_prescribed_energy_kwh']==0.
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_main_corrected_preheater_and_generation85_use_actual_core_and_exact_raw_derivative():
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,raw=corrected_raw(preheat=True);d=raw['devices'][0]
    d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},
        weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    a=core.hour(prepared,**args);u=a['units']['U1'];h=u['heat_recovery'];g=u['normative_generation_loss']
    assert g['supply_temperature_operand85']=='actual_raw_SUP_hr_before36'
    assert g['actual_raw_SUP_hr_temperature_c']==h['selected_upstream_temperature_c']
    assert g['actual_raw_SUP_hr_temperature_c']!=u['recovery_flow_correction']['selected_upstream_temperature_c']
    assert h['prescribed_energy77']['signed_recovered_sensible_heat_kwh']==pytest.approx(.8*h['actual_free_extract_recovery_sensible_heat_kwh']+h['frost_preheater']['actual_useful_heat_kwh'],abs=1e-12)
    step=1e-4;args['temperatures']['Z1']+=step;b=core.hour(prepared,**args)
    assert g['own_room_heat_feedback_coefficient_w_k']==pytest.approx(-(b['units']['U1']['normative_generation_loss']['recipient_convective_heat_w']-g['recipient_convective_heat_w'])/step,abs=2e-6)


@pytest.mark.parametrize('fault',['old_fp_nonunit','orphan_owned_fp'])
def test_main_source_guard_requires_owned_same35_38(fault):
    _,raw=corrected_raw(preheat=True);d=raw['devices'][0]
    if fault=='old_fp_nonunit':d['heat_recovery']['frost_protection']['preheater']=fp_spec()
    else:d.pop('recovery_flow_correction');d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_source_schema_exposes_same_owned47_90_without_granting_global_acceptance():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        response=client.get('/api/penb/pipeline/schema')
    assert response.status_code==200
    assert 'same_outdoor_path_owned35_38_no_ground_actual_inlet_power_separate_literal90_quantity'in response.text
    assert response.json()['coverage']['all_building_and_system_combinations_supported']is False
    assert 'actual38' in response.json()['coverage']['prescribed_M5_energy_35_38']


@pytest.mark.parametrize('kind',['OTHER','loop','ground'])
def test_unattainable_operating_requests_remain_unmet_instead_of_formal77_becoming_free_capacity(kind):
    physical,raw=corrected_raw('OTHER'if kind=='OTHER'else 'PLATE',factor=.8);d=raw['devices'][0]
    if kind=='loop':
        from test_penb_liquid_loop_recovery import spec
        d['heat_recovery']=spec(heat_recovery_control='controlled_liquid_loop',
            air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
        d['recovery_flow_correction']['recovery_type']='PUMP_CIRC'
    elif kind=='ground':
        from test_penb_ground_air_preheat import spec
        d['ground_air_preheater']=spec();d['supply_target_temperature_c']=[40.]*8760
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=r['units']['U1']
    assert 'actual_unit_supply_temperature_target_unmet'in u['requirements']
    assert abs(u['actual_supply_temperature_c']-d['supply_target_temperature_c'][0])>1e-7


def test_absent_factor_keeps_complete_before44_preheater_and_loop_results():
    from test_penb_liquid_loop_recovery import spec as loop_spec
    from backend import penb_liquid_loop_recovery as loop
    args=dict(k=0,outdoor_c=-10.,before_temperature_c=-10.,before_x=.002,return_temperature_c=20.,return_x=.003,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    for name,module,raw in [('penb_detailed_heat_recovery',plate,fp_product()),('penb_liquid_loop_recovery',loop,loop_spec())]:
        path=Path('artifacts/penb-functional-continuation-2026-11-01/before44-'+name+'.py')
        sp=importlib.util.spec_from_file_location('backend._before44_'+name,path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
        assert module.hour(module.Source.model_validate(raw),**args)==old.hour(old.Source.model_validate(raw),**args)


@pytest.mark.parametrize('upper',[False,True])
def test_ground76_uses_before_frost_ODApreh_including_owned32_but_retains_C1_performance(upper):
    from test_penb_ground_air_preheat import spec as ground_spec
    from test_penb_supply_fan_position import spec as position_spec
    physical,raw=corrected_raw();d=raw['devices'][0];d['ground_air_preheater']=ground_spec()
    if upper:
        d['supply_fan_position']=position_spec();d['supply_fan_air_heat_fraction']=.8
        d['heat_recovery']['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
        d['recovery_flow_correction']['SUP_FAN_LOC']='UP_HR'
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    r=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=0.)))
    u=r['units']['U1'];ground=u['ground_air_preheater'];h=u['heat_recovery']
    rho=prepared.rho;cp=.000279;q=u['actual_unit_supply_m3_h'];before=h['quantity_reference_before_recovery_temperature_c']
    assert ground['prescribed_energy76']['signed_prescribed_energy_kwh']==pytest.approx(rho*cp*q*.8*before,abs=1e-13)
    ground_before=before-(u['supply_fan_position']['upstream32_temperature_rise_k']if upper else 0.)
    assert ground['signed_sensible_ground_heat_kwh']==pytest.approx(rho*cp*q*ground_before,abs=1e-13)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.fixture(scope='module',params=['preheat','OTHER','loop','ground'])
def executed44(request):
    from backend import penb_active_coupling as coupling,penb_active_composition as composition
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');kind=request.param
    p=raw['ahu']['actual'];apply_controlled(p);d=p['devices'][0]
    c=d['recovery_flow_correction'];c['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=[.8,1.02]*4380,operating_domain_basis=BASIS)
    if kind=='preheat':
        from test_penb_ahu_generation_loss import spec as loss_spec
        from backend.penb_ahu_generation_loss import RECOVERY_METHOD
        physical=compiled['actual'].model_copy(deep=True)
        for z in physical.zones:
            for h in z.hours:h.temperature_c=-10.
        compiled['actual']=physical;p['physical_input_sha256']=composition.physical_sha(physical)
        d['heat_recovery']=fp_product(air_boundary='normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed')
        d['heat_recovery']['frost_protection']['preheater']=source44()
        d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    elif kind=='OTHER':
        from test_penb_OTHER_controlled45b import apply
        apply(p);c=d['recovery_flow_correction'];c['coefficients']['outdoor_factor_after_recovery']=[.8,1.02]*4380
        # At f=.8, complete core bypass already gives about12C after36.
        # Target11 cannot be attained without a real cooler;14 is attainable.
        d['supply_target_temperature_c']=[14.]*8760
    elif kind=='loop':
        from test_penb_liquid_loop_recovery import spec
        c['recovery_type']='PUMP_CIRC'
        d['heat_recovery']=spec(heat_recovery_control='controlled_liquid_loop',maximum_recovery_output_kw=.3,
            air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
        d['supply_target_temperature_c']=[14.]*8760
    else:
        from test_penb_ground_air_preheat import spec
        # The actual heater has .8 effectiveness and fluid limited to40C;
        # an air target40 would be physically unattainable, not a77 error.
        d['ground_air_preheater']=spec();d['supply_target_temperature_c']=[30.]*8760
        physical=compiled['actual'].model_copy(deep=True)
        for z in physical.zones:
            for h in z.hours:h.temperature_c=-10. if h.month==1 else 30. if h.month==7 else 10.
        compiled['actual']=physical;p['physical_input_sha256']=composition.physical_sha(physical)
        p['outdoor_relative_humidity_percent']=[20.]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    if __import__('os').environ.get('REBUILD_CAPTURE_OWNED44_G')=='1':
        import json
        from collections import Counter
        counts=Counter(v for h in result['current_ahu_result']['detailed_device_records']['U1']for v in h['requirements'])
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-owned44-attainment-'+kind+'.json').write_text(json.dumps(dict(
            actual_target_c=d['supply_target_temperature_c'][0],requirement_counts=counts,unmet_requirements_not_suppressed=True),indent=2)+'\n')
    return kind,cfg,compiled,active,result


def test_actual_native_8760_source_carriers_and_same77_88_90_books(executed44):
    from backend import penb_active_acceptance as acceptance
    kind,cfg,compiled,active,r=executed44;hours=r['current_ahu_result']['detailed_device_records']['U1']
    assert len(hours)==8760
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    assert r['systems']['end_uses']['ventilation']==pytest.approx(sum(h['total_fan_electricity_kwh']+h['auxiliary_ventilation_electricity_kwh']for h in hours),abs=1e-7)
    assert {h['heat_recovery']['prescribed_energy77']['actual_outdoor_factor38']for h in hours}=={.8,1.02}
    if kind=='preheat':
        assert sum(h['heat_recovery']['frost_preheater']['electricity90_kwh']for h in hours)>0.
        port=r['physical_input'].zones[0].active_ahu_supply
        assert port.convective_heat_feedback is not None
        for k,h in enumerate(hours):
            g=h['normative_generation_loss']
            assert g['actual_raw_SUP_hr_temperature_c']==h['heat_recovery']['selected_upstream_temperature_c']
            assert port.convective_heat_feedback.coefficient_w_k[k]==pytest.approx(g['own_room_heat_feedback_coefficient_w_k'],abs=1e-10)
    elif kind=='loop':
        for h in hours:
            hr=h['heat_recovery'];assert hr['prescribed_recovery77_used_in_pump88b_kwh']==pytest.approx(hr['prescribed_energy77']['signed_recovered_total_heat77_kwh'],abs=1e-13)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_current_G_PDF_moments_and_no_gain_repredict_same_source(executed44):
    import json,os
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    kind,cfg,compiled,active,r=executed44;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    h=row['heat_recovery'];hours=r['current_ahu_result']['detailed_device_records']['U1']
    assert h['annual']['signed_recovered_total_heat77_kwh']==pytest.approx(sum(x['heat_recovery']['prescribed_energy77']['signed_recovered_total_heat77_kwh']for x in hours),abs=1e-8)
    assert h['base_producer_annual']['signed_recovered_total_heat77_kwh']==pytest.approx(sum(x['heat_recovery']['signed_recovered_total_heat77_kwh']for x in hours),abs=1e-8)
    assert 'činitel38'in pdf.active_ahu_heat_recovery_note(row)
    for key,value in [('not_extra_M2_or_M3_heat',False),('actual38_range',[1.,1.]),('air_density_kg_m3',float('nan'))]:
        changed=deepcopy(row);changed['heat_recovery']['prescribed_energy77'][key]=value
        with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(changed)
    changed=deepcopy(row);changed['heat_recovery']['prescribed_energy77']['annual']['volume_temperature_difference_m3_k']+=1.
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(changed)
    if os.environ.get('REBUILD_CAPTURE_OWNED44_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-owned44-G-'+kind+'.json').write_text(json.dumps(dict(
            authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,implementation_sha256=r['current_ahu_result']['implementation_sha256'],row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory((cfg,compiled,active,r))
