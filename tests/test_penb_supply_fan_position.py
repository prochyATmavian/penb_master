"""Own source layout, one32/70 heat budget and same72 electricity."""
import importlib.util
from pathlib import Path
from copy import deepcopy
import pytest
from backend import penb_supply_fan_position as position,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_heat_recovery import spec as hr_spec


def spec(loc='UP_HR',**updates):
    r=dict(method=position.METHOD,source_basis=BASIS,SUP_FAN_LOC=loc,
        heat_boundary='source_declared_one_physical_fan_heat32_or70_not_twice_normative_review_required',interpretation_basis=BASIS)
    r.update(updates);return r


def apply(raw,loc='UP_HR',recovery=True):
    d=raw['devices'][0];d['supply_fan_position']=spec(loc);d['supply_fan_air_heat_fraction']=.8
    if recovery:
        d['heat_recovery']=hr_spec();d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
        if loc=='UP_HR':d['heat_recovery']['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
    return raw


@pytest.mark.parametrize('loc',['UP_HR','DOWN_HR'])
def test_allocation_has_one_real_heat_port_and_no_second_electricity(loc):
    r=position.allocation(position.Source.model_validate(spec(loc)),electricity_kwh=.1,air_heat_fraction=.8,flow_m3_h=100.,rho_kg_m3=1.204,cp_kwh_kgk=.000279)
    assert r['upstream32_heat_kwh']+r['downstream70_heat_kwh']==pytest.approx(.08)
    assert r['upstream32_temperature_rise_k']+r['downstream70_temperature_rise_k']==pytest.approx(.08/(1.204*100*.000279))
    assert r['additional_purchased_electricity_kwh']==0. and r['one_physical_position_interpretation_review_required']


@pytest.mark.parametrize('loc',['UP_HR','DOWN_HR'])
def test_actual_recovery_and_coil_use_heat_only_at_actual_position(loc):
    physical,p,_=source();raw=apply(p.model_dump(mode='json'),loc);p=models.AnnualDetailedAHU.model_validate(raw)
    args=dict(k=0,temperatures={'Z1':20.,'Z2':20.,'Z3':20.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    r=core.hour(core.Prepared(p,physical),**args);u=r['units']['U1'];fan=47*800/3600000;heat=.8*fan;cs=1.204*47*.000279
    tr=(44*20+4*10)/48;eta=.3*(48/47)**.4;rise=heat/cs;up=loc=='UP_HR'
    before=10+rise if up else 10.;recovered=before+eta*(tr-before)
    expected=cs*(20-recovered)-(0. if up else heat)
    assert u['served_heating_kwh']==pytest.approx(expected,abs=1e-13)
    assert u['actual_supply_temperature_c']==pytest.approx(20.,abs=1e-12)
    assert u['supply_fan_position']['actual_same_fan_electricity_kwh']==u['supply_fan_electricity_kwh']
    assert u['supply_fan_electricity_kwh']==pytest.approx(fan,abs=1e-16)
    assert u['actual_supply_fan_air_heat_kwh']==.8*u['supply_fan_electricity_kwh'] and abs(r['water']['global_balance_residual_kg'])<1e-12


def test_NOCTRL_has_real_upstream_fan_state_but_no_external_temperature_requirement():
    from backend.penb_ahu_temperature_control import METHOD
    physical,p,_=source();raw=apply(p.model_dump(mode='json'),recovery=False);d=raw['devices'][0]
    d.pop('supply_target_temperature_c');d['supply_temperature_control']=dict(method=METHOD,mode='NO_CTRL',source_basis=BASIS,
        uncontrolled_boundary='no_heating_cooling_humidifier_or_steam_actuators_pass_through_upstream_NO_CTRL')
    d['heating_coil']=d['heating_coil_position']=d['heating_coil_position_basis']=None
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])['units']['U1']
    assert r['actual_supply_temperature_c']==pytest.approx(10+.8*800/3600000/(1.204*.000279))
    assert r['served_heating_kwh']==r['served_cooling_kwh']==0.
    assert not r['supply_temperature_control']['temperature_requirement_present']
    assert r['supply_temperature_control']['required_final_supply_temperature_c']is None


@pytest.mark.parametrize('fault',['old_HR_layout','orphan_ground','reference','unowned_ground_bypass'])
def test_source_layout_ground_combination_and_role_are_not_inferred(fault):
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if fault=='old_HR_layout':d['heat_recovery']['fan_layout']='SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery'
    elif fault=='orphan_ground':d['supply_fan_position'].update(ground_bypass_boundary='source_declared_full_ground_performance_then_actual_mixing_before_same_upstream_fan',ground_bypass_basis=BASIS)
    elif fault=='reference':raw['role']='classification'
    else:
        from test_penb_ground_air_preheat import spec as ground_spec
        d['ground_air_preheater']=ground_spec(ground_preheat_control='BYPASS')
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('target,expected,unmet',[(18.,18.,False),(12.,15.,True),(30.,25.,False)])
def test_ground_bypass_respects_formal32_and_actual_bounded_mixing_without_reducing_fan_heat(target,expected,unmet):
    from backend import penb_ground_air_preheat as ground
    from test_penb_ground_air_preheat import spec as ground_spec
    s=position.Source.model_validate(spec(ground_bypass_boundary='source_declared_full_ground_performance_then_actual_mixing_before_same_upstream_fan',ground_bypass_basis=BASIS))
    c=1.204*100*.000279;r=position.allocation(s,electricity_kwh=5*c,air_heat_fraction=1.,flow_m3_h=100.,rho_kg_m3=1.204,cp_kwh_kgk=.000279)
    g=dict(selected_upstream_temperature_c=20.,selected_upstream_humidity_ratio_kg_kg=.004,
        full_exchanger_temperature_c=20.,full_exchanger_humidity_ratio_kg_kg=.004)
    t,x,result=position.after_ground(s,r,ground=g,ground_source=ground.Source.model_validate(ground_spec(ground_preheat_control='BYPASS')),
        outdoor_c=10.,outdoor_x=.006,required_upstream_c=target,rho_kg_m3=1.204,flow_m3_h=100.,cp_kwh_kgk=.000279)
    assert t==pytest.approx(expected)and bool(r['requirements'])==unmet
    assert 0<=result['selected_exchanger_air_fraction']<=1
    assert result['signed_sensible_ground_heat_kwh']+r['upstream32_heat_kwh']==pytest.approx(c*(t-10))
    assert result['actual_condensate_drain_kg_h']==pytest.approx(1.204*100*(.006-x))


def test_actual_UP_HR_fan_feeds_same_frost_preheater_without_rebuying_heat():
    from backend import penb_detailed_heat_recovery as recovery
    from test_penb_ahu_frost_preheat import product
    raw=product();raw['fan_layout']='SUP_fan_upstream_of_recovery_ETA_fan_upstream_of_recovery'
    q=100.;cs=1.204*q*.000279;heat=.04
    args=dict(k=0,outdoor_c=0.,before_temperature_c=heat/cs,before_x=.002,return_temperature_c=20.,return_x=.003,
        supply_m3_h=q,extract_m3_h=q,extract_fan_electricity_kwh=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    with pytest.raises(ValueError):recovery.hour(recovery.Source.model_validate(raw),**args)
    r=recovery.hour(recovery.Source.model_validate(raw),**args,upstream_supply_fan_air_heat_kwh=heat)
    fp=r['frost_preheater'];assert fp['actual_useful_heat_kwh']==fp['electricity90_kwh']
    assert r['signed_recovered_total_heat77_kwh']==pytest.approx(r['actual_free_extract_recovery_sensible_heat_kwh']+fp['actual_useful_heat_kwh'])


@pytest.mark.parametrize('mode',['NO_CTRL','BYPASS'])
def test_main_unit_ground_stage_is_before_one_upstream_fan_and_same_HR(mode):
    from test_penb_ground_air_preheat import spec as ground_spec
    physical,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['ground_air_preheater']=ground_spec(ground_preheat_control=mode)
    if mode=='BYPASS':d['supply_fan_position'].update(ground_bypass_boundary='source_declared_full_ground_performance_then_actual_mixing_before_same_upstream_fan',ground_bypass_basis=BASIS)
    p=models.AnnualDetailedAHU.model_validate(raw);r=core.hour(core.Prepared(p,physical),k=0,
        temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];g=u['ground_air_preheater'];f=u['supply_fan_position'];c=1.204*47*.000279
    assert f['actual_upstream32_temperature_c']==pytest.approx(g['selected_upstream_temperature_c']+f['upstream32_heat_kwh']/c)
    assert u['heat_recovery']['selected_upstream_temperature_c']==pytest.approx(f['actual_upstream32_temperature_c']+u['heat_recovery']['actual_temperature_effectiveness']*(u['heat_recovery']['extract_before_recovery_temperature_c']-f['actual_upstream32_temperature_c']))
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_public_schema_exposes_source_owned_layout():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        r=client.get('/api/penb/pipeline/schema');assert r.status_code==200 and position.METHOD in r.text


def test_no_air_has_no_fan_temperature_and_no_invented_heat():
    s=position.Source.model_validate(spec());r=position.allocation(s,electricity_kwh=0.,air_heat_fraction=.8,flow_m3_h=0.,rho_kg_m3=1.204,cp_kwh_kgk=.000279)
    t,x,g=position.after_ground(s,r,ground=None,ground_source=None,outdoor_c=10.,outdoor_x=.004,required_upstream_c=20.,rho_kg_m3=1.204,flow_m3_h=0.,cp_kwh_kgk=.000279)
    assert r['actual_after_fan_temperature_c']is None and r['no_airflow_fan_state_not_attained']
    assert r['actual_same_fan_air_heat_kwh']==0. and (t,x,g)==(10.,.004,None)


def test_absent_option_preserves_old_whole_hour_and_source_serialization():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before40-penb_detailed_ahu_core.py')
    sp=importlib.util.spec_from_file_location('backend._before40_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,_=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert 'supply_fan_position'not in p.devices[0].model_dump(mode='json')
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.fixture(scope='module')
def executed():
    from backend import penb_active_coupling as coupling
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_native_year_same_source_carrier_and_one_fan(executed):
    from backend import penb_active_acceptance as acceptance
    cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1'];cs=1.204*47*.000279
    fan=47*800/3600000;rise=fan*.8/cs;eta=.3*(48/47)**.4;tr=(44*20+4*10)/48;ts=10+rise+eta*(tr-10-rise)
    coil=cs*(20-ts)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(coil,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+coil)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((47+48)*800/3600000*8760,abs=1e-7)
    assert all(h['supply_fan_position']['downstream70_heat_kwh']==0. for h in rows)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_keep_same_upstream32_heat_not_second70(executed):
    import json,os
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    assert 'Přívodní ventilátor'in pdf.active_ahu_supply_fan_position_note(row)
    assert row['supply_fan_position']['annual']['upstream32_heat_kwh']>0.
    bad=deepcopy(row);bad['supply_fan_position']['annual']['downstream70_heat_kwh']+=1.
    with pytest.raises(ValueError):pdf.active_ahu_supply_fan_position_note(bad)
    if os.environ.get('REBUILD_CAPTURE_SUP_FAN_G')=='1':Path('artifacts/penb-functional-continuation-2026-11-01/ahu-SUP-fan-position-G-source.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
