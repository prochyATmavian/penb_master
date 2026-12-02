"""No temperature setpoint or coils: independent65/66 water changes real air."""
from copy import deepcopy
from pathlib import Path
import importlib.util
import pytest
from backend import penb_unit_treatment as unit,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from backend.penb_active_systems import ActiveSystems
from test_penb_unit_treatment import request as old_request,steam_source,heater
from test_penb_steam_carrier import spec
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context
from test_penb_source_temperature_control import apply as old_apply

BOUNDARY='no_temperature_coils_independent_humidifier_no_thermal_setpoint'
INTERNAL='internal_53a_54_67a_control_without_external_temperature_setpoint'


def humidifier(kind):
    if kind.startswith('steam'):return dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=1.,energy_carrier='gas'if kind=='steam_gas'else 'electricity')
    return dict(kind='adiabatic',source_basis=BASIS,maximum_water_kg_h=1.,design_water_kg_h=1.,design_airflow_m3_h=100.,specific_pump_energy_wh_m3=.1,pump_control=kind)


def request(kind):
    return old_request(required_final_supply_temperature_c=None,actual_before_coils=dict(temperature_c=20.,humidity_ratio_kg_kg=.002),
        heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None,
        required_minimum_supply_humidity_ratio_kg_kg=.003,actual_supply_fan_temperature_rise_k=.4,
        humidifier=humidifier(kind),steam_generation=spec()if kind=='steam_gas'else steam_source()if kind=='steam_electric'else None)


@pytest.mark.parametrize('kind',['steam_gas','steam_electric','NO_CTRL','ON_OFF','SPEED'])
def test_actual66_changes_air_without_fake_temperature_request_or_reheat(kind):
    r=unit.calculate(request(kind));water=1.204*47*.001;drop=0. if kind.startswith('steam')else .680/.000279*.001
    assert r['generated_humidifier_water_kg']==pytest.approx(water)
    assert r['actual_supply_temperature_c']==pytest.approx(20.-drop+.4,abs=1e-11)
    assert r['actual_supply_humidity_ratio_kg_kg']==pytest.approx(.003)
    assert r['actual_humidifier_temperature_drop66_k']==pytest.approx(drop)
    assert not r['temperature_requirement_present']
    internal=0. if kind.startswith('steam')else water*.680
    assert r['internal_reheat_requirement67_kwh']==pytest.approx(internal)
    assert r['unmet_internal_reheat67_kwh']==pytest.approx(internal)
    assert r['requested_heating_kwh']==pytest.approx(internal)
    assert r['requirements']==([]if kind.startswith('steam')else ['uncontrolled_humidity_reheat67_unmet_without_installed_coil'])
    assert r['served_heating_kwh']==r['requested_cooling_kwh']==0.
    assert r['coil_useful_heat_by_service_kwh']==dict(heating=0.,humidity=0.)
    assert abs(r['air_side_first_law_residual_kwh'])<1e-12
    if kind.startswith('steam'):
        value=r['steam_non_electric_carrier_inputs_kwh']['gas']if kind=='steam_gas'else r['steam_electricity_kwh']
        assert value==pytest.approx(water*.680)
    else:
        f=1. if kind=='NO_CTRL'else water if kind=='ON_OFF'else water**2.5
        assert r['humidifier_pump_electricity_kwh']==pytest.approx(100*.1/1000*f)


def test_capacity_shortfall_is_only_water_not_nonexistent_temperature_target():
    raw=request('ON_OFF');raw['humidifier']['maximum_water_kg_h']=.001;r=unit.calculate(raw)
    assert r['generated_humidifier_water_kg']==.001
    assert set(r['requirements'])=={'actual_unit_humidification_target_unmet','uncontrolled_humidity_reheat67_unmet_without_installed_coil'}
    assert r['actual_supply_temperature_c']==pytest.approx(20.-.001*.680/(1.204*47*.000279)+.4)
    raw['actual_unit_supply_flow_m3_h']=0.;off=unit.calculate(raw)
    assert off['actual_supply_temperature_c']is None and off['generated_humidifier_water_kg']==0.


def apply(raw,kind):
    old_apply(raw,'NO_CTRL');d=raw['devices'][0];d['supply_temperature_control']['uncontrolled_boundary']=BOUNDARY
    d.update(humidifier=humidifier(kind),steam_generation=spec()if kind=='steam_gas'else steam_source()if kind=='steam_electric'else None,
        humidity_control='intersection_of_served_room_supply_limits',auxiliary_ventilation_electricity_kwh=[.01]*8760)
    # Deliberately underpowered actual evaporator: water remains unmet. Its
    # capacity/domain is real input, not a saturation-clipped ideal target.
    if not kind.startswith('steam'):d['humidifier']['maximum_water_kg_h']=.02
    raw['humidity_dispatch_order']=['U1'];raw['outdoor_relative_humidity_percent']=[10.]*8760
    for z in raw['zones']:
        z['minimum_zone_rh_percent']=[20. if z['zone_id']in('Z1','Z2')else 0.]*8760
        z['maximum_zone_rh_percent']=[70. if z['zone_id']in('Z1','Z2')else 100.]*8760
    return raw


@pytest.mark.parametrize('fault',['coil','orphan_reheat','missing_humidifier','inherited_heater_rating','reference','public_orphan_reheat','phase'])
def test_source_boundaries_remain_real_and_no_unsupported_phase_is_invented(fault):
    _,p,_=source();raw=apply(p.model_dump(mode='json'),'ON_OFF');d=raw['devices'][0]
    if fault=='coil':d.update(heating_coil=p.devices[0].heating_coil.model_dump(mode='json'),heating_coil_position='after_humidifier',heating_coil_position_basis=BASIS)
    elif fault=='orphan_reheat':d.update(adiabatic_reheat_service='humidity',adiabatic_reheat_allocation_basis=BASIS)
    elif fault=='missing_humidifier':d['humidifier']=None
    elif fault=='inherited_heater_rating':d['documentary_rating']=dict(physical_device_id='U1',source_basis=BASIS,origin='documented',nominal_supply_flow_m3_h=90.,nominal_heating_output_kw=10.)
    elif fault=='reference':raw['role']='classification'
    elif fault=='public_orphan_reheat':
        r=request('ON_OFF');r['dehumidification_reheat_service']='humidity';r['dehumidification_reheat_allocation_basis']=BASIS
        with pytest.raises(ValueError):unit.calculate(r)
        return
    else:
        r=request('ON_OFF');r['required_minimum_supply_humidity_ratio_kg_kg']=.012
        with pytest.raises(ValueError,match='phase'):unit.calculate(r)
        return
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_retained_controlled_and_actuatorless_NOCTRL_hours_remain_exact():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before36-penb_detailed_ahu_core.py')
    sp=importlib.util.spec_from_file_location('backend._before36_core',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    physical,p,_=source()
    for raw in [p.model_dump(mode='json'),old_apply(p.model_dump(mode='json'),'NO_CTRL')]:
        p=models.AnnualDetailedAHU.model_validate(raw);kwargs=dict(k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in p.zones},weather=physical.zones[0].hours[744])
        assert core.hour(core.Prepared(p,physical),**kwargs)==old.hour(old.Prepared(p,physical),**kwargs)


def test_public_component_preserves_null_external_requirement_and_real_water():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        schema=client.get('/api/penb/pipeline/schema');assert schema.status_code==200 and BOUNDARY in schema.text
        r=client.post('/api/penb/extended-methods/calculate',json=dict(operation='central_unit_treatment',payload=request('ON_OFF')))
        assert r.status_code==200,r.text
    r=r.json();assert r['input']['required_final_supply_temperature_c']is None
    assert r['internal_reheat_requirement67_kwh']>0 and r['served_heating_kwh']==0.
    assert r['actual_supply_temperature_c']<20. and not r['can_issue']


@pytest.mark.parametrize('position',['before_humidifier','after_humidifier'])
def test_internal67_installed_heater_serves_actual_humidity_reheat_not_an_external_setpoint(position):
    raw=request('ON_OFF');raw.update(heating_coil=heater(),heating_coil_position=position,heating_coil_position_basis=BASIS,
        adiabatic_reheat_service='humidity',adiabatic_reheat_allocation_basis=BASIS)
    r=unit.calculate(raw);expected=1.204*47*.001*.680
    assert r['actual_supply_temperature_c']==pytest.approx(20.4,abs=1e-11)
    assert r['served_heating_kwh']==pytest.approx(expected,abs=1e-12)
    assert r['internal_reheat_requirement67_kwh']==pytest.approx(expected,abs=1e-12)
    assert r['coil_useful_heat_by_service_kwh']['humidity']==pytest.approx(expected,abs=1e-12)
    assert not r['requirements']and not r['temperature_requirement_present']
    raw['heating_coil']['available_useful_capacity_kw']=[.001]*8760;r=unit.calculate(raw)
    assert r['served_heating_kwh']==.001 and r['unmet_internal_reheat67_kwh']>0
    assert r['requirements']==['uncontrolled_internal_reheat67_capacity_unmet']


def test_NOCTRL_cooling_cannot_silently_borrow_controlled53b_as_literal53a():
    from test_penb_active_ahu_annual import coil
    raw=old_request(required_final_supply_temperature_c=None,actual_before_coils=dict(temperature_c=30.,humidity_ratio_kg_kg=.02),
        required_maximum_supply_humidity_ratio_kg_kg=.01,cooling_coil=coil().model_dump(mode='json'),
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=BASIS)
    with pytest.raises(ValueError,match='53a/54/61'):unit.calculate(raw)


@pytest.fixture(scope='module',params=['steam_gas','ON_OFF','with_reheat'])
def executed(request):
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'],'ON_OFF'if request.param=='with_reheat'else request.param)
    if request.param=='with_reheat':
        d=raw['ahu']['actual']['devices'][0];d['supply_temperature_control']['uncontrolled_boundary']=INTERNAL
        d.update(heating_coil=heater(),heating_coil_position='before_humidifier',heating_coil_position_basis=BASIS,
            adiabatic_reheat_service='humidity',adiabatic_reheat_allocation_basis=BASIS)
        d['humidifier']['maximum_water_kg_h']=1.;d['documentary_rating']['nominal_heating_output_kw']=10.
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    import os,json
    if os.environ.get('REBUILD_CAPTURE_NOCTRL_G')=='1':
        from backend import penb_active_reporting as reporting
        from test_penb_active_reporting import closed
        row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
        path=Path('artifacts/penb-functional-continuation-2026-11-01')/('ahu-NOCTRL-G-'+request.param+'.json')
        path.write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    return cfg,compiled,active,r


def test_actual_year_and_M2_source_use_attained_humidity_and_temperature_without_reheat(executed):
    cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1'];water=sum(h['generated_humidifier_water_kg']for h in rows)
    d=active.ahu['actual'].devices[0];reheat=d.heating_coil is not None
    assert water>0
    for h in rows:
        assert h['served_cooling_kwh']==0.
        expected=0. if active.ahu['actual'].devices[0].humidifier.kind=='steam'else h['generated_humidifier_water_kg']*.680
        assert h['requested_heating_kwh']==pytest.approx(expected,abs=1e-12)
        assert h['served_heating_kwh']==pytest.approx(expected if reheat else 0.,abs=1e-12)
        assert h['supply_temperature_control']['required_final_supply_temperature_c']is None
        assert not any('temperature_target'in s for s in h['requirements'])
        assert abs(h['air_side_first_law_residual_kwh'])<1e-11
    assert r['thermal']['annual_heating_need_kwh']>0
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==0.
    assert r['systems']['active_systems_source_ports']['humidity_coil_generator_need_kwh']==pytest.approx(water*.680 if reheat else 0.,abs=1e-7)
    if active.ahu['actual'].devices[0].humidifier.kind=='steam':
        assert r['systems']['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(water*.680,abs=1e-7)
    else:
        assert all(h['actual_supply_temperature_c']<=10.+1e-10 for h in rows)
        assert r['systems']['carrier_end_uses_kwh']['electricity']['humidity']==pytest.approx(sum(h['humidifier_pump_electricity_kwh']for h in rows))
        assert r['systems']['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(water*.680/.95 if reheat else 0.,abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r)
    if d.humidifier.kind=='adiabatic'and not reheat:
        assert not proof['verified']and proof['reasons']==['The actual attained AHU states leave an explicit capacity/moisture requirement.']
    else:assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_PDF_and_fresh_no_gain_keep_missing_requirement_separate_from_actual_air(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    note=pdf.active_ahu_temperature_control_note(row)
    assert ('Vlastní instalované výměníky'if active.ahu['actual'].devices[0].heating_coil is not None else 'Samostatný zvlhčovač')in note
    assert 'požadovaná teplota není stanovena'in note
    bad=deepcopy(row);bad['annual_physical_unit']['served_heating_kwh']=1.
    with pytest.raises(ValueError):pdf.active_ahu_temperature_control_note(bad)
    bad=deepcopy(row);bad['supply_temperature_control']['unmet_internal_reheat67_kwh']+=1.
    with pytest.raises(ValueError):pdf.active_ahu_temperature_control_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
