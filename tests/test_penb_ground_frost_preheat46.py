"""Actual GND -> same fan -> actual frost heater -> HR; no repurchase."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from backend import penb_ahu_frost_preheat as fp,penb_detailed_heat_recovery as plate
from backend import penb_detailed_ahu_core as core,penb_detailed_ahu_models as models
from test_penb_ahu_frost_preheat import product as old_product
from test_penb_owned_m5_energy44 import source44
from test_penb_detailed_heat_recovery import single as plate_hour
from test_penb_detailed_ahu_core import BASIS,source as fixture

GROUND='source_owned_ground_ODApreh_before_frost_actual_inlet_power_separate_literal90_quantity'


def product(kind='PLATE'):
    if kind=='PLATE':raw=old_product()
    else:
        from test_penb_liquid_loop_preheat45 import product as loop
        raw=loop(True,nominal_temperature_effectiveness=.7,maximum_recovery_output_kw=5.,maximum_free_recovery_output_kw=3.)
    raw['frost_protection']['preheater']=source44()
    raw['frost_protection']['preheater']['inlet_boundary']=GROUND
    return raw


@pytest.mark.parametrize('fan_rise,purchased',[(0.,.32),(2.,.16),(5.,0.)])
def test_ground_and_same_fan_heat_are_not_rebought_by_literal90(fan_rise,purchased):
    raw=product();args=dict(outdoor_c=-10.,before_temperature_c=fan_rise,required_upstream_c=20.,
        supply_m3_h=100.,extract_m3_h=120.,rho_kg_m3=1.,cp_kwh_kgk=.001,
        _minimum_outdoor_factor35=.8,_ground_preheater_before_fan_temperature_c=0.)
    if fan_rise:
        raw['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
        args['upstream_supply_fan_air_heat_kwh']=.1*fan_rise
    h=plate_hour(raw,**args);p=h['frost_preheater']
    assert p['requested_frost_inlet_temperature_c']==pytest.approx(4.,abs=1e-13)
    assert p['electricity90_kwh']==pytest.approx(purchased,abs=1e-14)
    assert p['literal90_outdoor_reference_kwh']==pytest.approx(.08*(max(4.,fan_rise)+10.),abs=1e-14)
    assert p['actual90_minus_literal_outdoor_reference_kwh']==pytest.approx(-.08*(10.+fan_rise),abs=1e-14)
    assert p['owned_ground_inlet_not_purchased_again']


@pytest.mark.parametrize('fault',['missing_ground_state','wrong_before_state','old_inlet','orphan_state'])
def test_ground_origin_must_match_actual_state_and_source_boundary(fault):
    raw=product();args=dict(outdoor_c=-10.,before_temperature_c=0.,_minimum_outdoor_factor35=.8,_ground_preheater_before_fan_temperature_c=0.)
    if fault=='missing_ground_state':args.pop('_ground_preheater_before_fan_temperature_c')
    elif fault=='wrong_before_state':args['before_temperature_c']=3.
    elif fault=='old_inlet':raw['frost_protection']['preheater']=source44()
    else:raw['frost_protection']=dict(method='source_documented_frost_free_domain',source_basis=BASIS,minimum_outdoor_temperature_c=-20.,maximum_outdoor_temperature_c=40.,minimum_exhaust_leaving_temperature_c=0.)
    with pytest.raises(ValueError):plate_hour(raw,**args)


@pytest.mark.parametrize('capacity',[3.,.01])
def test_actual_ground_frost_return_and_request_partials_keep_source_capacity(capacity):
    raw=product();raw['frost_protection']['preheater']['maximum_electric_input_kw']=capacity
    args=dict(outdoor_c=-10.,before_temperature_c=0.,required_upstream_c=20.,supply_m3_h=100.,extract_m3_h=120.,
        rho_kg_m3=1.,cp_kwh_kgk=.001,_minimum_outdoor_factor35=.8,_ground_preheater_before_fan_temperature_c=0.)
    r=plate_hour(raw,**args,_include_temperature_partials=True);step=1e-4
    for arg,key in [('return_temperature_c','return_at_fixed_core_request'),('required_upstream_c','core_request_at_fixed_return')]:
        high=plate_hour(raw,**dict(args,**{arg:20.+step}))['selected_upstream_temperature_c']
        low=plate_hour(raw,**dict(args,**{arg:20.-step}))['selected_upstream_temperature_c']
        assert r['temperature_partials'][key]==pytest.approx((high-low)/(2*step),abs=1e-8)


def apply(raw,kind='PLATE',corrected=False,upper=False):
    from test_penb_ground_air_preheat import spec as ground
    from test_penb_supply_fan_position import spec as position
    d=raw['devices'][0]
    if corrected:
        from test_penb_controlled_recovery34 import apply_controlled
        apply_controlled(raw);d['recovery_flow_correction']['recovery_type']='PLATE'if kind=='PLATE'else 'PUMP_CIRC'
        d['recovery_flow_correction']['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
            supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=.8,operating_domain_basis=BASIS)
        if upper:d['recovery_flow_correction']['SUP_FAN_LOC']='UP_HR'
    else:d['unit_air_boundary']='all_outdoor_tight_'+('plate'if kind=='PLATE'else 'liquid_loop')+'_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    d['ground_air_preheater']=ground();d['heat_recovery']=product(kind)
    if corrected:d['heat_recovery']['air_boundary']='normative_M5_ports_'+('tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed'if kind=='PLATE'else 'two_air_streams_only_liquid_coupled_no_dry_air_cross_leak_exterior_exhaust_phase_not_claimed')
    if upper:
        d['supply_fan_position']=position();d['supply_fan_air_heat_fraction']=.8
        d['heat_recovery']['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
    return raw


@pytest.mark.parametrize('kind',['PLATE','PUMP_CIRC'])
@pytest.mark.parametrize('corrected',[False,True])
@pytest.mark.parametrize('upper',[False,True])
def test_real_main_uses_actual_ground_then_same_fan_and_one_frost_source(kind,corrected,upper):
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'),kind,corrected,upper);p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    r=core.hour(prepared,k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.003 for z in p.zones},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=-10.)))
    u=r['units']['U1'];h=u['heat_recovery'];g=u['ground_air_preheater'];f=h['frost_preheater']
    before=g['selected_upstream_temperature_c']+(u['supply_fan_position']['upstream32_temperature_rise_k']if upper else 0.)
    assert f['actual_before_preheater_temperature_c']==before
    assert f['actual_useful_heat_kwh']==f['electricity90_kwh']
    q=u['actual_unit_supply_m3_h'];factor=.8 if corrected else 1.;cap=prepared.rho*q*.000279*factor
    assert f['actual_useful_heat_kwh']==pytest.approx(cap*(f['numeric_after_preheater_temperature_c']-before),abs=1e-13)
    assert g['prescribed_energy76']['signed_prescribed_energy_kwh']==pytest.approx(cap*(before+10.),abs=1e-13)
    assert u['auxiliary_ventilation_electricity_kwh']==f['electricity90_kwh']+h.get('pump_auxiliary_electricity88b_kwh',0.)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.mark.parametrize('fault',['orphan_ground_boundary','legacy_fp_with_ground'])
def test_main_cannot_manufacture_or_relabel_ground_source(fault):
    _,p,_=fixture();raw=apply(p.model_dump(mode='json'))
    if fault=='orphan_ground_boundary':raw['devices'][0].pop('ground_air_preheater')
    else:raw['devices'][0]['heat_recovery']['frost_protection']['preheater']=source44()
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('kind',['PLATE','PUMP_CIRC'])
@pytest.mark.parametrize('corrected',[False,True])
def test_actual_wet_ground_bypass_keeps_condensate_before_same_fan_and_frost(kind,corrected):
    physical,p,_=fixture();raw=apply(p.model_dump(mode='json'),kind,corrected,upper=True);d=raw['devices'][0]
    d['supply_target_temperature_c']=[20.]*8760
    d['ground_air_preheater'].update(ground_preheat_control='BYPASS',documented_inner_area_U_w_m2k=100.)
    d['supply_fan_position'].update(ground_bypass_boundary='source_declared_full_ground_performance_then_actual_mixing_before_same_upstream_fan',ground_bypass_basis=BASIS)
    raw['outdoor_relative_humidity_percent']=[80.]*8760;p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.003 for z in p.zones},weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=30.)))
    u=r['units']['U1'];g=u['ground_air_preheater'];fp=u['heat_recovery']['frost_preheater'];fan=u['supply_fan_position']
    assert 0<g['bypass_fraction']<1. and g['actual_condensate_drain_kg_h']>0.
    assert r['water']['actual_ground_condensate_drain_kg_h']==g['actual_condensate_drain_kg_h']
    assert fp['actual_before_preheater_temperature_c']==g['selected_upstream_temperature_c']+fan['upstream32_temperature_rise_k']
    assert fp['electricity90_kwh']==0.
    if corrected:
        # Ground+fan can only reach20 here. At f=.8, the prescribed36
        # floor is .2*((44*20+4*30)/48)+.8*20, so a real cooler would
        # be needed for a final20 target. Never invent that missing cold.
        expected=.2*((44.*20.+4.*30.)/48.)+.8*20.
        assert u['actual_supply_temperature_c']==pytest.approx(expected,abs=1e-10)
        assert 'actual_unit_supply_temperature_target_unmet'in u['requirements']
    else:assert u['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-10)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_complete_before46_default_preheater_product_and_result_are_preserved():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before46-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before46_plate',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=old_product();a=plate.Source.model_validate(raw);b=old.Source.model_validate(raw)
    args=dict(k=0,outdoor_c=-10.,before_temperature_c=-10.,before_x=.002,return_temperature_c=20.,return_x=.003,
        supply_m3_h=100.,extract_m3_h=120.,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    assert a.model_dump(mode='json')==b.model_dump(mode='json')
    assert plate.hour(a,**args)==old.hour(b,**args)


def test_current_API_exposes_owned_ground_not_arbitrary_entering_temperature():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:r=client.get('/api/penb/pipeline/schema')
    assert r.status_code==200 and GROUND in r.text
    assert '_ground_preheater_before_fan_temperature_c'not in str(r.json()['request'])
    assert 'actual electricity'in r.json()['coverage']['ground_indirect_frost_preheat']
    assert r.json()['coverage']['all_building_and_system_combinations_supported']is False


@pytest.fixture(scope='module',params=[('PLATE',False),('PLATE',True),('PUMP_CIRC',False),('PUMP_CIRC',True)])
def executed46(request):
    from backend import penb_active_coupling as coupling,penb_active_composition as composition
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    from test_penb_ahu_generation_loss import spec as loss_spec
    from backend.penb_ahu_generation_loss import RECOVERY_METHOD
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:h.temperature_c=-10. if h.month==1 else 0.
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual'];p['physical_input_sha256']=composition.physical_sha(physical)
    kind,corrected=request.param;apply(p,kind,corrected,upper=True);d=p['devices'][0]
    d['supply_target_temperature_c']=[20.]*8760
    d['normative_generation_loss']=loss_spec(method=RECOVERY_METHOD,recipient_thermal_zone_id='Z1')
    if corrected:d['recovery_flow_correction']['coefficients']['outdoor_factor_after_recovery']=[.8,1.02]*4380
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    if __import__('os').environ.get('REBUILD_CAPTURE_GROUND46_G')=='1':
        import json
        from collections import Counter
        counts=Counter(v for h in r['current_ahu_result']['detailed_device_records']['U1']for v in h['requirements'])
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-ground46-attainment-'+kind+'-'+str(corrected)+'.json').write_text(json.dumps(dict(requirement_counts=counts,requirements_not_suppressed=True),indent=2)+'\n')
    return kind,corrected,cfg,compiled,active,r


def test_actual_native8760_ground_and_fan_heat_are_not_purchased_again(executed46):
    from backend import penb_active_acceptance as acceptance
    kind,corrected,cfg,compiled,active,r=executed46;hours=r['current_ahu_result']['detailed_device_records']['U1']
    assert len(hours)==8760
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    assert sum(abs(h['ground_air_preheater']['signed_sensible_ground_heat_kwh'])for h in hours)>0.
    assert sum(h['heat_recovery']['frost_preheater_electricity90_kwh']for h in hours)>0.
    for h in hours:
        assert not h['requirements']
        f=h['heat_recovery']['frost_preheater'];g=h['ground_air_preheater'];fan=h['supply_fan_position']
        assert f['actual_before_preheater_temperature_c']==g['selected_upstream_temperature_c']+fan['upstream32_temperature_rise_k']
        assert f['owned_ground_inlet_not_purchased_again']
        assert h['auxiliary_ventilation_electricity_kwh']==f['electricity90_kwh']+h['heat_recovery'].get('pump_auxiliary_electricity88b_kwh',0.)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(sum(h['total_fan_electricity_kwh']+h['auxiliary_ventilation_electricity_kwh']for h in hours),abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_current_G_PDF_and_fresh_no_gain_keep_actual_ground_inlet_and_formal76_90(executed46):
    import os,json
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    kind,corrected,cfg,compiled,active,r=executed46;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    assert 'zemním výměníku'in pdf.active_ahu_heat_recovery_note(row)
    assert row['heat_recovery']['frost_preheater']['prescribed90']['same_ground_inlet_not_purchased_again']
    assert row['ground_air_preheater']['prescribed_energy76']['C1_base_performance_not_silently_rescaled']
    for key in ['prescribed_energy76']:
        bad=deepcopy(row);del bad['ground_air_preheater'][key]
        with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    bad=deepcopy(row);bad['heat_recovery']['frost_preheater']['prescribed90']['same_ground_inlet_not_purchased_again']=False
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    if os.environ.get('REBUILD_CAPTURE_GROUND46_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-ground46-G-'+kind+'-'+str(corrected)+'.json').write_text(json.dumps(dict(
            authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,implementation_sha256=r['current_ahu_result']['implementation_sha256'],row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory((cfg,compiled,active,r))
