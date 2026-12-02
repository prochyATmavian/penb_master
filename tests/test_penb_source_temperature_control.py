"""Source29 controllers, actual climate/fan, and no invented target for NO_CTRL."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from pydantic import TypeAdapter
from backend import penb_ahu_temperature_control as control,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def spec(mode='CONST',**updates):
    raw=dict(method=control.METHOD,source_basis=BASIS,mode=mode)
    raw.update({'CONST':dict(setpoint_temperature_c=20.),'ODA_COMP':dict(minimum_setpoint_temperature_c=16.,maximum_setpoint_temperature_c=24.,outdoor_temperature_slope=.5,temperature_offset_k=16.),'LOAD_COMP':dict(distribution_required_supply_temperature_c=[20.]*8760,distribution_requirement_boundary='source_owned_M5_5_SUP_dis_in_req_before_AHU_fan_compensation',distribution_requirement_basis=BASIS),'NO_CTRL':dict(uncontrolled_boundary='no_heating_cooling_humidifier_or_steam_actuators_pass_through_upstream_NO_CTRL')}[mode])
    raw.update(updates);return raw


def apply(raw,mode='CONST'):
    d=raw['devices'][0];d.pop('supply_target_temperature_c');d.pop('temperature_control_basis')
    d['supply_temperature_control']=spec(mode)
    if mode=='NO_CTRL':
        d.update(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None)
        if d.get('documentary_rating'):d['documentary_rating']['nominal_heating_output_kw']=None
    return raw


def single(raw,k=0):
    physical,p,_=source();p=models.AnnualDetailedAHU.model_validate(raw)
    return core.hour(core.Prepared(p,physical),k=k,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in p.zones},weather=physical.zones[0].hours[744+k])['units']['U1']


@pytest.mark.parametrize('outdoor,expected',[(-20.,16.),(10.,21.),(20.,24.)])
def test_29b_clips_the_current_outdoor_law_then_subtracts_actual_fan_heat(outdoor,expected):
    c=TypeAdapter(control.Control).validate_python(spec('ODA_COMP'))
    r=control.requirement(c,k=0,outdoor_c=outdoor,fan_rise_k=1.25)
    assert r['required_final_supply_temperature_c']==expected
    assert r['required_upstream_temperature_c']==expected-1.25
    assert not r['distribution_load_request_derived_from_building']and not r['method_acceptance_inferred']


@pytest.mark.parametrize('mode,target',[('CONST',20.),('ODA_COMP',21.),('LOAD_COMP',20.)])
def test_actual_same_fan_rise_and_current_weather_feed_one_source_heater(mode,target):
    physical,p,_=source();raw=apply(p.model_dump(mode='json'),mode);raw['devices'][0]['supply_fan_air_heat_fraction']=.6
    r=single(raw);fan=47*800/3600000*.6;rise=fan/(1.204*47*.000279)
    assert r['actual_supply_temperature_c']==pytest.approx(target,abs=1e-12)
    assert r['served_heating_kwh']==pytest.approx(1.204*47*.000279*(target-10)-fan,abs=1e-12)
    assert r['supply_temperature_control']['required_upstream_temperature_c']==pytest.approx(target-rise)
    assert abs(r['air_side_first_law_residual_kwh'])<1e-12 and not r['requirements']


def test_29c_uses_owned_distribution_request_hours_not_an_attained_temperature_profile():
    _,p,_=source();raw=apply(p.model_dump(mode='json'),'LOAD_COMP')
    raw['devices'][0]['supply_temperature_control']['distribution_required_supply_temperature_c'][1]=22.
    a=single(raw,0);b=single(raw,1)
    assert a['actual_supply_temperature_c']==20. and b['actual_supply_temperature_c']==22.
    assert b['served_heating_kwh']-a['served_heating_kwh']==pytest.approx(1.204*47*.000279*2.)


def test_NO_CTRL_without_actuators_has_real_supply_but_no_temperature_requirement():
    _,p,_=source();raw=apply(p.model_dump(mode='json'),'NO_CTRL');raw['devices'][0]['supply_fan_air_heat_fraction']=.6
    r=single(raw);rise=(47*800/3600000*.6)/(1.204*47*.000279)
    assert r['actual_supply_temperature_c']==pytest.approx(10.+rise)
    assert r['served_heating_kwh']==r['served_cooling_kwh']==0.
    assert r['supply_temperature_control']['required_final_supply_temperature_c']is None
    assert r['supply_temperature_control']['required_upstream_temperature_c']is None
    assert not r['supply_temperature_control']['temperature_requirement_present']and not r['requirements']


def test_29b_reads_this_actual_weather_hour_not_a_detached_control_profile():
    physical,p,_=source();raw=apply(p.model_dump(mode='json'),'ODA_COMP');p=models.AnnualDetailedAHU.model_validate(raw)
    weather=physical.zones[0].hours[744].model_copy(update=dict(temperature_c=3.))
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in p.zones},weather=weather)['units']['U1']
    assert r['supply_temperature_control']['required_final_supply_temperature_c']==17.5
    assert r['actual_supply_temperature_c']==pytest.approx(17.5)
    assert r['served_heating_kwh']==pytest.approx(1.204*47*.000279*(17.5-3.))


def test_NO_CTRL_at_zero_flow_has_no_fake_attained_temperature_or_coil_energy():
    physical,p,_=source();raw=apply(p.model_dump(mode='json'),'NO_CTRL');d=raw['devices'][0]
    d['network']['actual_supply_duct_inlet_m3_h']=[0.]*8760
    d['network']['actual_extract_duct_outlet_m3_h']=[0.]*8760
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in p.zones},weather=physical.zones[0].hours[744])['units']['U1']
    assert r['actual_supply_temperature_c']is None
    assert r['supply_temperature_control']['actual_attained_supply_temperature_c']is None
    assert r['served_heating_kwh']==r['served_cooling_kwh']==r['total_fan_electricity_kwh']==0.
    # Real unserved terminal requests remain requirements, not invented flow.
    assert r['requirements']


@pytest.mark.parametrize('fault',['short_load_profile','bool_setpoint','nonfinite_slope','unrepresentable_law'])
def test_no_invalid_numeric_or_distribution_shape_is_hidden(fault):
    if fault=='short_load_profile':raw=spec('LOAD_COMP',distribution_required_supply_temperature_c=[20.]*8759)
    elif fault=='bool_setpoint':raw=spec('CONST',setpoint_temperature_c=True)
    elif fault=='nonfinite_slope':raw=spec('ODA_COMP',outdoor_temperature_slope=float('nan'))
    else:raw=spec('ODA_COMP',outdoor_temperature_slope=1e308)
    with pytest.raises(ValueError):
        c=TypeAdapter(control.Control).validate_python(raw)
        control.requirement(c,k=0,outdoor_c=20.,fan_rise_k=1.)


@pytest.mark.parametrize('fault',['both_targets','neither_target','missing_basis','coil_in_NO_CTRL','nameplate_in_NO_CTRL','controlled_recovery_in_NO_CTRL','bad_bounds','bool_slope','bad_distribution_boundary'])
def test_missing_conflicting_or_unsupported_source_declarations_reject(fault):
    _,p,_=source();raw=apply(p.model_dump(mode='json'),'NO_CTRL'if 'NO_CTRL'in fault else 'ODA_COMP');d=raw['devices'][0]
    if fault=='both_targets':d['supply_target_temperature_c']=[20.]*8760
    elif fault=='neither_target':d.pop('supply_temperature_control')
    elif fault=='missing_basis':d['supply_temperature_control'].pop('source_basis')
    elif fault=='coil_in_NO_CTRL':d['heating_coil']=p.devices[0].heating_coil.model_dump(mode='json');d['heating_coil_position']='after_humidifier';d['heating_coil_position_basis']=BASIS
    elif fault=='nameplate_in_NO_CTRL':d['documentary_rating']=dict(physical_device_id='U1',source_basis=BASIS,origin='documented',nominal_supply_flow_m3_h=90.,nominal_heating_output_kw=10.)
    elif fault=='controlled_recovery_in_NO_CTRL':
        from test_penb_detailed_heat_recovery import apply as applyHR
        applyHR(raw,heat_recovery_control='controlled_bypass')
    elif fault=='bad_bounds':d['supply_temperature_control']['minimum_setpoint_temperature_c']=25.
    elif fault=='bool_slope':d['supply_temperature_control']['outdoor_temperature_slope']=True
    elif fault=='bad_distribution_boundary':d['supply_temperature_control']=spec('LOAD_COMP',distribution_requirement_boundary='attained_result')
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.mark.parametrize('with_recovery',[False,True])
def test_legacy_complete_source_hour_remains_identical(with_recovery):
    _,p,_=source()
    if with_recovery:
        from test_penb_detailed_heat_recovery import apply as applyHR
        raw=p.model_dump(mode='json');applyHR(raw);p=models.AnnualDetailedAHU.model_validate(raw)
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before31-penb_detailed_ahu_core.py')
    sp=importlib.util.spec_from_file_location('backend._before31_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,_,_=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)
    assert 'supply_temperature_control'not in p.model_dump(mode='json')['devices'][0]


def test_legacy_typed_source_serialization_remains_identical_to_before31():
    _,p,_=source();path=Path('artifacts/penb-functional-continuation-2026-11-01/before31-penb_detailed_ahu_models.py')
    sp=importlib.util.spec_from_file_location('backend._before31_models',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    assert p.model_dump(mode='json')==old.AnnualDetailedAHU.model_validate(p.model_dump(mode='json')).model_dump(mode='json')


@pytest.fixture(scope='module',params=['ODA_COMP','NO_CTRL'])
def executed(request):
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'],request.param)
    raw['ahu']['actual']['devices'][0]['supply_fan_air_heat_fraction']=.6
    if request.param=='NO_CTRL':
        from test_penb_detailed_heat_recovery import apply as applyHR
        applyHR(raw['ahu']['actual'])
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_year_native_source_carrier_and_control_have_one_matching_boundary(executed):
    cfg,compiled,active,r=executed;d=active.ahu['actual'].devices[0]
    book=r['current_ahu_result']['detailed_device_records']['U1'];gas=r['systems']['end_uses']['heating'];coil=r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']
    if d.supply_temperature_control.mode=='ODA_COMP':
        expected=(1.204*47*.000279*11-47*800/3600000*.6)*8760
        assert coil==pytest.approx(expected,abs=1e-7)
        assert all(h['supply_temperature_control']['required_final_supply_temperature_c']==21. for h in book)
    else:
        assert coil==0.
        assert all(h['supply_temperature_control']['required_final_supply_temperature_c']is None for h in book)
        eta=.3*(48/47)**.4;ts=10+eta*((44*20+4*10)/48-10)+(47*800/3600000*.6)/(1.204*47*.000279)
        assert all(h['actual_supply_temperature_c']==pytest.approx(ts,abs=1e-7)for h in book)
    assert gas==pytest.approx((r['thermal']['annual_heating_need_kwh']+coil)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(95*800/3600000*8760,abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_keep_requested_and_attained_states_separate(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0];c=row['supply_temperature_control']
    note=pdf.active_ahu_temperature_control_note(row)
    if c['source']['mode']=='NO_CTRL':
        assert c['minimum_requested_final_temperature_c']is c['maximum_requested_final_temperature_c']is None
        assert c['minimum_attained_final_temperature_c']is not None and 'požadovaná teplota není stanovena'in note
        assert row['nominal_heating_output_kw']is None
        bad=deepcopy(row);bad['supply_temperature_control']['minimum_requested_final_temperature_c']=0.
        with pytest.raises(ValueError):pdf.active_ahu_temperature_control_note(bad)
    else:assert c['minimum_requested_final_temperature_c']==c['maximum_requested_final_temperature_c']==21.
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
