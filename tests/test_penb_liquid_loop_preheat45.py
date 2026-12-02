"""Own loop+air preheat:47/77/88b/90, source limits and main feedback."""
from copy import deepcopy
from pathlib import Path
import importlib.util
import math
import pytest
from backend import penb_liquid_loop_recovery as loop,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from test_penb_liquid_loop_recovery import spec as original,single
from test_penb_ahu_frost_preheat import spec as heater_spec
from test_penb_owned_m5_energy44 import source44
from test_penb_detailed_ahu_core import BASIS,source as fixture


def product(owned=False,**updates):
    raw=original(heat_recovery_control='controlled_liquid_loop',
        indirect_preheat_pump_boundary='own47_90_air_preheater_formal77_for88b_free_transfer_for_recovery_capacity',
        indirect_preheat_pump_basis=BASIS,maximum_free_recovery_output_kw=.6,maximum_free_recovery_output_basis=BASIS,
        maximum_recovery_output_kw=2.,minimum_pump_part_load=.1)
    raw['frost_protection']=dict(method='INDIRECT_PREHEAT',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=0.,preheater=source44()if owned else heater_spec())
    raw.update(updates);return raw


@pytest.mark.parametrize('factor',[None,.8,1.02])
def test_independent_47_77_88_90_hand_chain_has_one_preheater_and_real_free_transfer(factor):
    raw=product(factor is not None);s=loop.Source.model_validate(raw)
    args=dict(outdoor_c=-10.,before_temperature_c=-10.,required_upstream_c=20.,supply_m3_h=100.,extract_m3_h=120.,rho_kg_m3=1.,cp_kwh_kgk=.001)
    if factor is not None:args['_minimum_outdoor_factor35']=factor
    r=single(raw,**args);f=factor if factor is not None else 1.
    ratio=100*f/(120-100*(1-f));requested=20.-20.*ratio;eta=.3*(1.+20./(100.*f))**.4
    free=.1*f*eta*(20.-requested);bought=.1*f*(requested+10.);formal=free+bought
    assert r['frost_preheater']['electricity90_kwh']==pytest.approx(bought,abs=1e-13)
    assert r['actual_free_recovery_transfer_for_capacity_kwh']==pytest.approx(free,abs=1e-13)
    assert r['signed_recovery_part_load']==pytest.approx(formal/2.,abs=1e-13)
    assert r['pump_auxiliary_electricity88b_kwh']==pytest.approx(100*f*.03/1000.*max(.1,formal/2.)**2.5,abs=1e-14)
    assert r['purchased_preheat_not_misclassified_as_free_recovery_capacity']
    assert not r['requirements']


@pytest.mark.parametrize('stopped',[False,True])
def test_pump_disabled_or_preheater_capacity_limited_never_creates_missing_free_heat(stopped):
    raw=product(True,pump_enabled=not stopped);raw['frost_protection']['preheater']['maximum_electric_input_kw']=.1
    r=single(raw,outdoor_c=-10.,before_temperature_c=-10.,supply_m3_h=100.,extract_m3_h=120.,_minimum_outdoor_factor35=.8)
    assert r['frost_preheater']['electricity90_kwh']==.1
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet'in r['requirements']
    if stopped:
        assert r['pump_auxiliary_electricity88b_kwh']==0.
        assert abs(r['actual_free_recovery_transfer_for_capacity_kwh'])<1e-13
        assert r['selected_upstream_temperature_c']==r['frost_preheater']['numeric_after_preheater_temperature_c']


@pytest.mark.parametrize('which',['free','formal'])
def test_two_distinct_rating_violations_are_not_hidden_or_cured_by_bought_heat(which):
    raw=product(True)
    if which=='free':raw['maximum_free_recovery_output_kw']=.01
    else:raw['maximum_recovery_output_kw']=.01
    r=single(raw,outdoor_c=-10.,before_temperature_c=-10.,_minimum_outdoor_factor35=.8)
    expected='liquid_loop_actual_transfer_exceeds_own_maximum_recovery_output'if which=='free'else 'liquid_loop_formal77_exceeds_own88b_maximum_recovery_output'
    assert expected in r['requirements']


@pytest.mark.parametrize('factor',[None,.8,1.02])
def test_actual_selected39_preheat_partials_are_finite_differences(factor):
    raw=product(factor is not None);args=dict(outdoor_c=-10.,before_temperature_c=-10.,required_upstream_c=20.,
        **(dict(_minimum_outdoor_factor35=factor)if factor is not None else {}))
    r=single(raw,**args,_include_temperature_partials=True);step=1e-4
    ret=(single(raw,**dict(args,return_temperature_c=20.+step))['selected_upstream_temperature_c']-single(raw,**dict(args,return_temperature_c=20.-step))['selected_upstream_temperature_c'])/(2*step)
    req=(single(raw,**dict(args,required_upstream_c=20.+step))['selected_upstream_temperature_c']-single(raw,**dict(args,required_upstream_c=20.-step))['selected_upstream_temperature_c'])/(2*step)
    assert r['temperature_partials']['return_at_fixed_core_request']==pytest.approx(ret,abs=1e-8)
    assert r['temperature_partials']['core_request_at_fixed_return']==pytest.approx(req,abs=1e-8)


@pytest.mark.parametrize('fault',['missing_boundary','missing_basis','missing_free_rating','missing_free_basis','unused_boundary','uncontrolled','air_bypass'])
def test_combined_product_and_separate_ratings_must_be_owned(fault):
    raw=product(True)
    if fault=='missing_boundary':raw.pop('indirect_preheat_pump_boundary')
    elif fault=='missing_basis':raw.pop('indirect_preheat_pump_basis')
    elif fault=='missing_free_rating':raw.pop('maximum_free_recovery_output_kw')
    elif fault=='missing_free_basis':raw.pop('maximum_free_recovery_output_basis')
    elif fault=='unused_boundary':raw['frost_protection']=original()['frost_protection']
    elif fault=='uncontrolled':raw['heat_recovery_control']='NO_CTRL';raw['loop_temperature_control_interpretation']=None
    else:raw['frost_protection']=dict(method='INDIRECT_BYPASS',source_basis=BASIS,minimum_exhaust_leaving_temperature_c=0.,indirect_limit_interpretation='printed48c')
    with pytest.raises(ValueError):loop.Source.model_validate(raw)


def test_no_two_sided_flow_has_no_fictitious47_or90():
    for qs,qe in [(0.,0.),(0.,100.),(100.,0.)]:
        r=single(product(True),supply_m3_h=qs,extract_m3_h=qe,return_temperature_c=20. if qe else None,return_x=.003 if qe else None,_minimum_outdoor_factor35=.8)
        assert r['frost_preheater']['electricity90_kwh']==0.
        assert r['actual_free_recovery_transfer_for_capacity_kwh']==0.


def test_undersized_preheater_reports_frost_limit_in_leaky_recirculation():
    physical, profile, _ = fixture()
    raw = profile.model_dump(mode='json')
    boundary = models.RECIRCULATION_LIQUID_BOUNDARY
    recovery = product(maximum_recovery_output_kw=.45)
    recovery['frost_protection']['minimum_exhaust_leaving_temperature_c'] = 15.
    recovery['frost_protection']['preheater']['maximum_electric_input_kw'] = .01
    raw['outdoor_relative_humidity_percent'] = [20.] * 8760
    raw['devices'][0].update(unit_air_boundary=boundary, heat_recovery=recovery,
        supply_target_temperature_c=[17.] * 8760,
        recirculation=dict(position=boundary, source_basis=BASIS,
            extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
            return_reference_flow_m3_h=[12.] * 8760))
    prepared = core.Prepared(models.AnnualDetailedAHU.model_validate(raw), physical)
    weather = physical.zones[0].hours[744].model_copy(update={'temperature_c': -15.})
    unit = core.hour(prepared, k=0, weather=weather, temperatures=dict.fromkeys(prepared.rooms, 20.),
        previous=dict.fromkeys(prepared.rooms, .001))['units']['U1']
    book = unit['heat_recovery']
    assert (book['actual_core_supply_m3_h'], book['actual_core_extract_m3_h']) == (35., 36.)
    assert book['frost_preheater_electricity90_kwh'] == .01
    assert book['extract_after_recovery_temperature_c'] < 15.
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet' in unit['requirements']
    assert 'recovery_exhaust_below_source_frost_limit' in unit['requirements']


def test_current_API_owns_combined_product_and_does_not_claim_wider_reference():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        r=client.get('/api/penb/pipeline/schema')
    assert r.status_code==200 and 'maximum_free_recovery_output_kw'in r.text
    assert 'formal77'in r.json()['coverage']['liquid_loop_indirect_preheat']
    assert r.json()['coverage']['all_building_and_system_combinations_supported']is False


def apply(raw,owned=True):
    from test_penb_controlled_recovery34 import apply_controlled
    apply_controlled(raw);d=raw['devices'][0];d['heat_recovery']=product(owned,maximum_recovery_output_kw=2.,maximum_free_recovery_output_kw=1.,
        air_boundary='normative_M5_ports_two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
    d['recovery_flow_correction']['recovery_type']='PUMP_CIRC'
    d['recovery_flow_correction']['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=[.8,1.02]*4380,operating_domain_basis=BASIS)
    return raw


def test_actual_main_air_heater_and_pump_are_each_counted_once_and_same85_derivative():
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'));raw['devices'][0]['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    args=dict(k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    a=core.hour(prepared,**args);u=a['units']['U1'];h=u['heat_recovery']
    assert u['auxiliary_ventilation_electricity_kwh']==h['pump_auxiliary_electricity88b_kwh']+h['frost_preheater_electricity90_kwh']
    assert h['prescribed_recovery77_used_in_pump88b_kwh']==pytest.approx(h['prescribed_energy77']['signed_recovered_total_heat77_kwh'],abs=1e-13)
    g=u['normative_generation_loss'];args['temperatures']['Z1']+=.0001;b=core.hour(prepared,**args)
    assert g['own_room_heat_feedback_coefficient_w_k']==pytest.approx(-(b['units']['U1']['normative_generation_loss']['recipient_convective_heat_w']-g['recipient_convective_heat_w'])/.0001,abs=2e-6)
    assert abs(a['water']['global_balance_residual_kg'])<1e-12


def test_absent_new_product_keeps_complete_before45_loop_source_and_result():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before45-penb_liquid_loop_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before45_loop',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=original();a=loop.Source.model_validate(raw);b=old.Source.model_validate(raw)
    assert a.model_dump(mode='json')==b.model_dump(mode='json')
    args=dict(k=0,outdoor_c=10.,before_temperature_c=10.,before_x=.003,return_temperature_c=20.,return_x=.006,
        supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    assert loop.hour(a,**args)==old.hour(b,**args)


@pytest.fixture(scope='module',params=['tight_f1','corrected_with_upstream_fan'])
def executed45(request):
    from backend import penb_active_coupling as coupling,penb_active_composition as composition
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:h.temperature_c=-10.
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual'];p['physical_input_sha256']=composition.physical_sha(physical)
    kind=request.param;d=p['devices'][0]
    if kind=='tight_f1':
        d['heat_recovery']=product(maximum_free_recovery_output_kw=1.)
        d['unit_air_boundary']='all_outdoor_tight_liquid_loop_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    else:
        from test_penb_supply_fan_position import spec as position
        apply(p);d['supply_fan_position']=position();d['supply_fan_air_heat_fraction']=.8
        # This simultaneous-operation fixture needs enough real recovery
        # for47 to request frost preheat; the .3 product legitimately needs
        # none after34 limits the recovery request (covered separately).
        d['heat_recovery']['nominal_temperature_effectiveness']=.7
        d['heat_recovery']['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
        d['recovery_flow_correction']['SUP_FAN_LOC']='UP_HR'
    d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return kind,cfg,compiled,active,result


def test_low_recovery_capability_can_legitimately_need_no_frost_electricity_after34():
    from test_penb_supply_fan_position import spec as position
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['supply_fan_position']=position();d['supply_fan_air_heat_fraction']=.8
    d['heat_recovery']['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
    d['recovery_flow_correction']['SUP_FAN_LOC']='UP_HR';d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    h=r['units']['U1']['heat_recovery']
    assert h['frost_preheater']['requested_frost_inlet_temperature_c']<h['frost_preheater']['actual_before_preheater_temperature_c']
    assert h['frost_preheater_electricity90_kwh']==0.
    assert h['actual_free_recovery_transfer_for_capacity_kwh']>0.


def test_actual_native_year_source_electricity_and_raw85_are_same_owned_chain(executed45):
    from backend import penb_active_acceptance as acceptance
    kind,cfg,compiled,active,r=executed45;hours=r['current_ahu_result']['detailed_device_records']['U1']
    assert len(hours)==8760
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    assert sum(h['heat_recovery']['frost_preheater_electricity90_kwh']for h in hours)>0.
    assert sum(h['heat_recovery']['pump_auxiliary_electricity88b_kwh']for h in hours)>0.
    for h in hours:
        hr=h['heat_recovery'];assert not h['requirements']
        assert h['auxiliary_ventilation_electricity_kwh']==hr['pump_auxiliary_electricity88b_kwh']+hr['frost_preheater_electricity90_kwh']
        assert hr['actual_free_recovery_transfer_for_capacity_kwh']<=hr['source_maximum_free_recovery_output_kw']+1e-12
        assert hr.get('prescribed_recovery77_used_in_pump88b_kwh',hr['signed_recovered_total_heat77_kwh'])==pytest.approx(hr['actual_free_recovery_transfer_for_capacity_kwh']+hr['frost_preheater_electricity90_kwh'],abs=1e-12)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(sum(h['total_fan_electricity_kwh']+h['auxiliary_ventilation_electricity_kwh']for h in hours),abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_current_G_PDF_and_fresh_no_gain_use_same_preheat_pump_and_independent_ratings(executed45):
    import os,json
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    kind,cfg,compiled,active,r=executed45;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    text=pdf.active_ahu_heat_recovery_note(row);assert 'doloženou mez volného přenosu'in text
    for key,value in [('formal77_including_preheat_used_for_literal88b',False),('annual_actual_free_recovery_transfer_for_capacity_kwh',float('nan')),('source_maximum_free_recovery_output_kw',2.)]:
        bad=deepcopy(row);bad['heat_recovery']['indirect_preheat_pump'][key]=value
        with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    bad=deepcopy(row);del bad['heat_recovery']['indirect_preheat_pump']
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    if os.environ.get('REBUILD_CAPTURE_LOOP45_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-loop45-G-'+kind+'.json').write_text(json.dumps(dict(
            authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,implementation_sha256=r['current_ahu_result']['implementation_sha256'],row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory((cfg,compiled,active,r))
