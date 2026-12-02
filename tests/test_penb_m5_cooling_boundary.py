"""Primary B8 intermediate approximation, physical final SUP and actual53a."""
from copy import deepcopy
from pathlib import Path
import importlib.util
import pytest
from backend import penb_m5_coil_boundary as boundary,penb_unit_treatment as unit,penb_humidity_path as water
from backend import penb_active_ahu_annual as annual,penb_detailed_ahu_models as models,penb_active_coupling as coupling,penb_active_acceptance as acceptance
from backend.penb_active_systems import ActiveSystems
from test_penb_unit_treatment import request as base,heater
from test_penb_active_ahu_annual import coil
from test_penb_detailed_ahu_core import BASIS
from test_penb_detailed_ahu_main import context


def spec():return dict(method=boundary.METHOD,source_basis=BASIS,scope='only_cooling_intermediate_no_humidifier_no_exact_intermediate_phase_claim',saturation_c1=11.9083,saturation_c2=4110.34,saturation_c3=235.)


def unit_request(noctrl=False):
    c=coil().model_dump(mode='json');c['m5_intermediate_boundary']=spec()
    if noctrl:c.update(controller=boundary.NOCTRL,noctrl_m4_controller_basis=BASIS)
    return base(actual_before_coils=dict(temperature_c=30.,humidity_ratio_kg_kg=.016 if noctrl else .02),
        required_final_supply_temperature_c=None if noctrl else 20.,cooling_coil=c,required_maximum_supply_humidity_ratio_kg_kg=.01,
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=BASIS)


def test_observed_B8_intermediate_is_not_rejected_by_a_different_correlation_or_tolerance_fit():
    raw=unit_request();strict=deepcopy(raw);strict['cooling_coil'].pop('m5_intermediate_boundary')
    with pytest.raises(ValueError,match='supersaturated'):unit.calculate(strict)
    r=unit.calculate(raw);cold=r['cooling_request_details'];t=cold['temperature_c'];x=cold['humidity_ratio_kg_kg']
    assert t==pytest.approx(13.93098284292843,abs=1e-12)and x==pytest.approx(.01,abs=1e-15)
    assert water.humidity_ratio(t,100.,101325.)<x<boundary.saturation(boundary.Boundary.model_validate(spec()),t)
    assert r['actual_supply_temperature_c']==pytest.approx(20.)and not r['requirements']
    assert r['actual_supply_humidity_ratio_kg_kg']<water.humidity_ratio(20.,100.,101325.)
    assert not cold['intermediate_exact_phase_claimed']and r['final_SUP_existing_physical_saturation_checked']
    assert abs(r['air_side_first_law_residual_kwh'])<1e-12


@pytest.mark.parametrize('fault',['final_SUP','wrong_constants','wrong_boundary','upstream_heater','humidifier','supersaturated_input'])
def test_explicit_boundary_cannot_erase_real_final_phase_or_wrong_source_scope(fault):
    raw=unit_request()
    if fault=='final_SUP':raw.update(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None)
    elif fault=='wrong_constants':raw['cooling_coil']['saturation_c1']=11.9084
    elif fault=='wrong_boundary':raw['cooling_coil']['m5_intermediate_boundary']['scope']='anything'
    elif fault=='upstream_heater':raw['heating_coil_position']='before_humidifier'
    elif fault=='humidifier':raw['humidifier']=dict(kind='adiabatic',source_basis=BASIS,maximum_water_kg_h=1.,design_water_kg_h=1.,design_airflow_m3_h=100.,specific_pump_energy_wh_m3=.1,pump_control='NO_CTRL')
    else:raw['actual_before_coils']['humidity_ratio_kg_kg']=.03
    with pytest.raises(ValueError):unit.calculate(raw)


def test_NOCTRL53a_has_no_external_setpoint_and_actual_M4_does_not_borrow53b():
    raw=unit_request(True);r=unit.calculate(raw);c=r['cooling_request_details']
    expected=1.204*47*.680*(.016-.01)
    assert c['request_c']==c['required_fluid_inlet61_c']==30. and c['supply_temperature_request_equation']=='53a'
    assert c['actual_fluid_inlet_c']<30. and c['temperature_c']<30.
    assert c['requested_total_kwh']==pytest.approx(expected,abs=1e-13)
    assert c['total_coil_kwh']==pytest.approx(expected,abs=1e-12)
    assert c['cooling_kwh']==0. and c['dehumidification_kwh']==pytest.approx(expected,abs=1e-12)
    assert c['humidity_ratio_kg_kg']>.01 and r['requirements']==['uncontrolled_dehumidification54_target_unmet']
    assert r['actual_supply_temperature_c']==pytest.approx(30.,abs=1e-12)
    assert not r['temperature_requirement_present']and r['served_heating_kwh']>0
    assert r['coil_useful_heat_by_service_kwh']['humidity']==pytest.approx(r['served_heating_kwh'])
    assert abs(r['air_side_first_law_residual_kwh'])<1e-12


@pytest.mark.parametrize('fault',['missing_M4_basis','NOCTRL_with_setpoint','53b_without_setpoint'])
def test_source_control_is_typed_and_not_inferred_from_absent_temperature(fault):
    raw=unit_request(True)
    if fault=='missing_M4_basis':raw['cooling_coil'].pop('noctrl_m4_controller_basis')
    elif fault=='NOCTRL_with_setpoint':raw['required_final_supply_temperature_c']=20.
    else:raw['cooling_coil'].update(controller='modulate_fluid_temperature_to_required_exchange_with_documented_cold_limit');raw['cooling_coil'].pop('noctrl_m4_controller_basis')
    with pytest.raises(ValueError):unit.calculate(raw)


def test_reference_B8_boundary_needs_own_exact_role_and_independent_selection_basis():
    raw=unit_request();raw['role']='classification'
    with pytest.raises(ValueError):unit.calculate(raw)
    b=raw['cooling_coil']['m5_intermediate_boundary'];b['role']='classification'
    with pytest.raises(ValueError):unit.calculate(raw)
    b['reference_selection_basis']=BASIS;r=unit.calculate(raw)
    assert r['actual_supply_temperature_c']==pytest.approx(20.)and not r['can_issue']
    raw['role']='requirement'
    with pytest.raises(ValueError):unit.calculate(raw)


def test_source_capacity_leaves_cooling_and_moisture_unmet_without_ideal_heat():
    raw=unit_request(True);raw['cooling_coil']['available_useful_capacity_kw']=[.01]*8760;r=unit.calculate(raw)
    assert r['served_cooling_kwh']==pytest.approx(.01,abs=1e-12)
    assert 'actual_unit_cooling_target_unmet'in r['requirements']and 'uncontrolled_dehumidification54_target_unmet'in r['requirements']
    assert r['actual_supply_temperature_c']==pytest.approx(30.,abs=1e-12)


@pytest.mark.parametrize('fault',['no_capacity','warm_fluid'])
def test_NOCTRL_without_actual_cold_input_has_no_invented_fluid_state(fault):
    raw=unit_request(True)
    if fault=='no_capacity':raw['cooling_coil']['available_useful_capacity_kw']=[0.]*8760
    else:raw['cooling_coil']['minimum_fluid_inlet_c']=[31.]*8760
    r=unit.calculate(raw);cold=r['cooling_request_details']
    assert cold['actual_fluid_inlet_c']is None and cold['required_fluid_inlet61_c']==30.
    assert cold['total_coil_kwh']==0. and cold['unmet_cooling_kwh']>0
    assert r['actual_supply_temperature_c']==30. and r['actual_supply_humidity_ratio_kg_kg']==.016


def test_original_full_unit_output_and_cooling_helper_result_are_exact():
    root=Path('artifacts/penb-functional-continuation-2026-11-01')
    def old(name):
        import sys
        path=root/('before38-'+name+'.py');sp=importlib.util.spec_from_file_location('backend._before38_'+name,path);m=importlib.util.module_from_spec(sp);sys.modules[sp.name]=m;sp.loader.exec_module(m);return m
    raw=base(actual_before_coils=dict(temperature_c=28.,humidity_ratio_kg_kg=.009),cooling_coil=coil().model_dump(mode='json'),required_maximum_supply_humidity_ratio_kg_kg=.02)
    assert unit.calculate(raw)==old('penb_unit_treatment').calculate(raw)
    args=dict(index=0,flow_m3_h=47.,density_kg_m3=1.204,before_c=28.,before_x=.009,ahu_target_c=20.,maximum_supply_x=.02)
    before=old('penb_active_ahu_annual');assert annual.cooling_hour(coil(),**args)==before.cooling_hour(before.CoolingCoil.model_validate(coil().model_dump(mode='json')),**args)


def test_API_keeps_explicit_B8_source_and_actual_physical_final_SUP():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as c:
        schema=c.get('/api/penb/pipeline/schema');assert schema.status_code==200 and boundary.METHOD in schema.text
        r=c.post('/api/penb/extended-methods/calculate',json=dict(operation='central_unit_treatment',payload=unit_request()))
        assert r.status_code==200,r.text
    assert r.json()['final_SUP_existing_physical_saturation_checked']and not r.json()['can_issue']


def test_off_calendar_summary_does_not_invent_attained_fluid_or_require_cooling_details():
    from backend import penb_detailed_ahu_core as core,penb_detailed_ahu_services as services
    cfg,compiled,active=context(isolated_passive=True);raw=active.ahu['actual'].model_dump(mode='json');d=raw['devices'][0]
    d['cooling_coil']=unit_request()['cooling_coil']
    d['network']['actual_supply_duct_inlet_m3_h']=[0.]*8760;d['network']['actual_extract_duct_outlet_m3_h']=[0.]*8760
    for t in d['network']['terminals']:
        t['requested_supply_flow_m3_h']=[0.]*8760;t['requested_extract_M5_signed_m3_h']=[0.]*8760
    p=models.AnnualDetailedAHU.model_validate(raw)
    point=core.hour(core.Prepared(p,compiled['actual']),k=0,temperatures={z.zone_id:20. for z in p.zones},
        previous={z.zone_id:z.initial_humidity_ratio_kg_kg for z in p.zones},weather=compiled['actual'].zones[0].hours[744])
    h=point['units']['U1'];h['air_distribution']=point['device_air_books']['U1']
    assert h['actual_supply_temperature_c']is None and 'cooling_request_details'not in h
    # Constant all-off authored calendar: aggregation test, not a native year.
    from backend.penb_active_ahu_models import digest
    from backend.penb_detailed_ahu_annual import IMPLEMENTATION_SHA256
    summary=dict(detailed_device_records={'U1':[h]*8760},source_profile_sha256=digest(p.model_dump(mode='json')),implementation_sha256=IMPLEMENTATION_SHA256,
        moisture_network_audit=dict(maximum_global_balance_residual_kg=abs(point['water']['global_balance_residual_kg'])))
    row=services.reporting_summary(p,summary)['devices'][0]['cooling_control_boundary']
    assert row['positive_cooling_hours']==row['intermediate_B8_approximation_hours']==0
    assert row['required_fluid61_range_c']is None and row['attained_fluid_range_c']is None


@pytest.fixture(scope='module',params=['CONST','NOCTRL'])
def executed(request):
    from backend import epb_building,penb_active_composition as composition
    from test_penb_cooling_generation import interval
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');phys=compiled['actual'].model_dump(mode='json')
    for z in phys['zones']:
        for h in z['hours']:h['temperature_c']=30.
    physical=epb_building.Building.model_validate(phys);compiled['actual']=physical;p=raw['ahu']['actual']
    p['physical_input_sha256']=composition.physical_sha(physical)
    p['outdoor_relative_humidity_percent']=[75.]*8760
    d=p['devices'][0];d.update(cooling_coil=unit_request()['cooling_coil'],humidity_control='intersection_of_served_room_supply_limits',
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=BASIS)
    d['documentary_rating']['nominal_cooling_output_kw']=10.;p['humidity_dispatch_order']=['U1']
    for z in p['zones']:z['maximum_zone_rh_percent']=[85.]*8760
    cp=interval()['compressor'];cp['maximum_outlet_c']=30.;cp['validity_basis']=BASIS
    d['source'].update(cooling_method='EN16798-13-demand-following-air-compressor',cooling_source=cp)
    if request.param=='NOCTRL':
        from backend.penb_ahu_temperature_control import METHOD
        d['cooling_coil'].update(controller=boundary.NOCTRL,noctrl_m4_controller_basis=BASIS)
        d.pop('supply_target_temperature_c');d['supply_temperature_control']=dict(method=METHOD,mode='NO_CTRL',source_basis=BASIS,
            uncontrolled_boundary='internal_53a_54_67a_control_without_external_temperature_setpoint')
        for z in p['zones']:z['maximum_zone_rh_percent']=[60.]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    import os,json
    if os.environ.get('REBUILD_CAPTURE_M5_COOLING_G')=='1':
        from backend import penb_active_reporting as reporting
        from test_penb_active_reporting import closed
        row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-M5-B8-G-'+request.param+'.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,row=row),ensure_ascii=False,indent=2)+'\n')
    return cfg,compiled,active,r


def test_actual_native_year_carriers_and_fresh_G_keep_same_B8_boundary(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1']
    assert sum(h['served_cooling_kwh']for h in rows)>0
    assert all(h['final_SUP_existing_physical_saturation_checked']for h in rows)
    assert all(abs(h['air_side_first_law_residual_kwh'])<1e-11 for h in rows)
    row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    assert row['cooling_control_boundary']['intermediate_B8_approximation_hours']>0
    assert 'aproximaci B.8'in pdf.active_ahu_cooling_boundary_note(row)
    bad=deepcopy(row);bad['cooling_control_boundary']['intermediate_exact_phase_claimed']=True
    with pytest.raises(ValueError):pdf.active_ahu_cooling_boundary_note(bad)
    proof=acceptance.evaluate(cfg,compiled,r)
    if active.ahu['actual'].devices[0].cooling_coil.controller==boundary.NOCTRL:
        assert not proof['verified']and proof['reasons']==['The actual attained AHU states leave an explicit capacity/moisture requirement.']
        assert all(h['cooling_request_details']['supply_temperature_request_equation']=='53a'for h in rows)
    else:assert proof['verified'],proof
    assert not proof['can_issue']and not proof['source_methods_accepted']
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
