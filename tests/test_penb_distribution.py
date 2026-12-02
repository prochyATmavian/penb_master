"""Independent flows, original cached points and annual circuit integration."""
import copy,json
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_distribution as d,penb_systems
from backend.penb_assessment_models import Assessment
from backend.app import app
from test_penb_assessment import service_fixture

BASIS=dict(title='Synthetic declared pipe and pump test',edition='analytic energy balance',sha256='d'*64,
    locator='No building or product claim: pipe 10 m, linear U 0.2 W/(mK), pump 0.02 kW, 1 m3/h, 20 kPa, c1/c2 0.9/0.1, water capacity 1 kWh/(m3K), supply/return 50/30 C')


def circuit(zone='z',**changes):
    raw=dict(method=d.METHOD,id='heating',source_basis=BASIS,served_zone_ids=[zone],
        pipes=[dict(id='pipe',length_m=10,linear_transmittance_w_mk=.2,ambient_zone_id=zone,recoverable_fraction=1)],
        pump=dict(source_basis=BASIS,design_flow_m3_h=1,design_pressure_kpa=20,design_electric_kw=.02,
            control_c1=.9,control_c2=.1,hydraulic_correction=1,to_water_fraction=.5,to_room_fraction=.25,room_zone_id=zone),
        water_capacity_kwh_m3k=1,operation_mode='when_emitter_heat_required',operating_hours=1,
        emitter_supply_c=50,emitter_return_c=30)
    return d.Circuit.model_validate({**raw,**changes})


def hour(q=1,**changes):
    return d.Hour(circuit=circuit(**changes),emitter_input_kwh=q,zone_air_c={'z':20})


def apply_test_distribution(doc):
    from test_penb_workflow import replace
    c=circuit('living',operation_mode='load_proportional_runtime',nominal_emitter_input_kw=10)
    c.source_basis.locator+='; annual fixture: declared emitter input 10 kW, proportional runtime, pump design 1 m3/h at 20 kPa, 0.02 kW'
    c.pump.source_basis=c.source_basis.model_copy(deep=True)
    def add(row):
        h=row['value']['calculation']['heating'];h.update(distribution_efficiency=1,auxiliary_active_w=0,recoverable_distribution_fraction=0)
        row['value']['calculation']['heating_circuits']=[c.model_dump(mode='json')]
    return replace(doc,'heating',add)


def test_one_hour_physical_ledger_and_pump_heat_are_allocated_once():
    r=d.calculate(hour())
    assert r['flow_while_operating_m3_h']==pytest.approx(.05)
    assert r['pipe_loss_kwh']==pytest.approx(.04)
    # P_e = 20 W * (0.9 * 0.05 + 0.1), 50% water, 25% room.
    assert r['auxiliary_electricity_kwh']==pytest.approx(.0029)
    assert r['auxiliary_to_water_kwh']==pytest.approx(.00145)
    assert r['generator_required_kwh']==pytest.approx(1.03855)
    assert r['recoverable_to_room_kwh']==pytest.approx(.040725)
    assert r['unrecoverable_kwh']==pytest.approx(.000725)
    assert r['generator_required_kwh']+r['auxiliary_electricity_kwh']==pytest.approx(1+r['recoverable_to_room_kwh']+r['unrecoverable_kwh'])
    assert r['maximum_balance_error_kwh']<1e-12
    assert not r['can_issue'] and not r['final_en15316_3_validated']


def test_pipe_subdivision_preserves_every_energy_and_recovery():
    h=hour();r=d.calculate(h);p=h.circuit.pipes[0]
    h.circuit.pipes=[p.model_copy(update={'id':'a','length_m':3}),p.model_copy(update={'id':'b','length_m':7})]
    s=d.calculate(h)
    for key,value in r.items():
        if key.endswith('_kwh') and isinstance(value,(int,float)):assert s[key]==pytest.approx(value),key


def test_half_hour_does_not_square_time_and_flow_uses_operating_hours():
    full=d.calculate(hour());half=d.calculate(hour(.5,operating_hours=.5))
    assert half['flow_while_operating_m3_h']==pytest.approx(full['flow_while_operating_m3_h'])
    for key in ['pipe_loss_kwh','auxiliary_electricity_kwh','generator_required_kwh','recoverable_to_room_kwh']:
        assert half[key]==pytest.approx(full[key]/2),key


def test_explicit_cycling_runtime_is_continuous_towards_zero_load_and_preserves_on_flow():
    kwargs=dict(operation_mode='load_proportional_runtime',nominal_emitter_input_kw=10)
    full=d.calculate(hour(10,**kwargs));half=d.calculate(hour(5,**kwargs));tiny=d.calculate(hour(.001,**kwargs));off=d.calculate(hour(0,**kwargs))
    assert full['operating_hours']==1 and half['operating_hours']==.5
    assert full['flow_while_operating_m3_h']==half['flow_while_operating_m3_h']==pytest.approx(.5)
    for key in ['pipe_loss_kwh','auxiliary_electricity_kwh','generator_required_kwh','recoverable_to_room_kwh']:
        assert half[key]==pytest.approx(full[key]/2)
        assert tiny[key]==pytest.approx(full[key]/10000)
        assert off[key]==0
    with pytest.raises(ValueError,match='jmenovitý příkon'):d.calculate(hour(10.1,**kwargs))
    with pytest.raises(ValueError,match='jmenovitý tepelný příkon'):circuit(operation_mode='load_proportional_runtime')
    with pytest.raises(ValueError,match='jmenovitý tepelný příkon'):circuit(nominal_emitter_input_kw=10)


def test_zero_load_is_off_or_declared_hot_circulation_with_nonzero_pump_limit():
    off=d.calculate(hour(0));on=d.calculate(hour(0,operation_mode='declared_schedule'))
    assert off['generator_required_kwh']==off['auxiliary_electricity_kwh']==off['pipe_loss_kwh']==0
    assert on['flow_while_operating_m3_h']==0 and on['auxiliary_electricity_kwh']==pytest.approx(.002)
    assert on['generator_required_kwh']==pytest.approx(.039)
    assert on['maximum_balance_error_kwh']<1e-12


def test_loss_outside_building_is_not_recovered_in_a_room():
    c=circuit();raw=c.model_dump();raw['pipes'][0].update(ambient_zone_id=None,ambient_c=10,recoverable_fraction=0)
    r=d.calculate(d.Hour(circuit=d.Circuit.model_validate(raw),emitter_input_kwh=1,zone_air_c={'z':20}))
    assert r['pipe_loss_kwh']==pytest.approx(.06)
    assert r['recovery_by_zone_kwh']['z']==pytest.approx(.000725)
    assert r['unrecoverable_kwh']==pytest.approx(.060725)


def test_pump_and_pipe_parameters_cannot_create_free_heat_or_inferred_boundaries():
    base=circuit().model_dump()
    for field,value in [('to_water_fraction',.9),('room_zone_id',None),('design_electric_kw',.001),('control_c1',.7)]:
        raw=copy.deepcopy(base);raw['pump'][field]=value
        with pytest.raises(ValueError):d.Circuit.model_validate(raw)
    for change in [dict(ambient_c=10),dict(ambient_zone_id=None),dict(ambient_zone_id=None,ambient_c=10,recoverable_fraction=1)]:
        raw=copy.deepcopy(base);raw['pipes'][0].update(change)
        with pytest.raises(ValueError):d.Circuit.model_validate(raw)
    for change in [dict(operating_hours=[1,0]),dict(emitter_supply_c=30),dict(served_zone_ids=['z','z'])]:
        with pytest.raises(ValueError):circuit(**change)


def test_unsupported_flows_cold_pipe_surplus_and_missing_zone_fail_explicitly():
    for h,match in [(hour(21),'návrhový průtok'),(hour(1,operating_hours=0),'bez provozní doby')]:
        with pytest.raises(ValueError,match=match):d.calculate(h)
    h=hour();h.zone_air_c={'z':41}
    with pytest.raises(ValueError,match='chladnější'):d.calculate(h)
    h.zone_air_c={}
    with pytest.raises(ValueError,match='neznámou'):d.calculate(h)
    h=hour(0,operation_mode='declared_schedule');h.circuit.pipes[0].linear_transmittance_w_mk=0
    with pytest.raises(ValueError,match='akumulace'):d.calculate(h)


def test_original_saved_components_agree_but_bad_full_workbook_is_rejected():
    f=json.loads((Path(__file__).resolve().parents[1]/'validation/penb/distribution-2014/components.json').read_text())
    r=d.calculate(d.Hour.model_validate(f['input']))
    for key,row in f['expected'].items():assert r[key]==pytest.approx(row['value'],rel=0,abs=1e-9),key
    assert r['recovery_by_zone_kwh']['room']-r['recoverable_auxiliary_kwh']==pytest.approx(f['pipe_recovery']['value'])
    assert not f['full_case_validated']
    assert f['rejected_source_values']['output_auxiliary_kwh']!=r['auxiliary_electricity_kwh']


def test_annual_arrays_and_actual_room_temperatures_change_pipe_recovery():
    c=circuit();c.emitter_supply_c=[50]*4380+[60]*4380
    r=d.evaluate(c,np.ones(8760),{'z':np.full(8760,20)})
    assert r['series']['pipe_loss_kwh'].sum()==pytest.approx(4380*(.04+.05))
    assert r['recoverable']['z'].sum()==pytest.approx(4380*(.04+.05+.000725+.00065))
    assert r['maximum_balance_error_kwh']<1e-12
    with pytest.raises(ValueError,match='počtu'):d.calculate(d.Hour(circuit=c,emitter_input_kwh=1,zone_air_c={'z':20}))


def fixture():
    cfg,s,t=service_fixture()
    cfg.heating.kind='boiler';cfg.heating.carrier='gas';cfg.heating.performance=1
    cfg.heating_circuits=[circuit()]
    for h in t['hourly']:h['zones']['z']['air_temperature_c']=20
    return cfg,s,t


def test_annual_ledgers_preserve_pipe_losses_auxiliary_and_recovered_heat():
    cfg,s,t=fixture();r=penb_systems.calculate(t,s,cfg)
    h=d.calculate(hour())
    assert r['carriers']['gas']==pytest.approx(8760*h['generator_required_kwh'])
    assert r['carriers']['electricity']==pytest.approx(8760*h['auxiliary_electricity_kwh'])
    assert sum(r['recoverable_zone_kwh']['z'])==pytest.approx(8760*h['recoverable_to_room_kwh'])
    assert r['end_uses']['heating']==pytest.approx(r['annual_delivered_kwh'])
    assert r['heating_circuits'][0]['annual_flows_kwh']['pipe_loss_kwh']==pytest.approx(350.4)
    assert sum(m['delivered_kwh'] for m in r['monthly'])==pytest.approx(r['annual_delivered_kwh'])
    reference=penb_systems.calculate(t,s,cfg,reference=True)
    assert reference['auxiliary_by_end_use_kwh']['heating']==pytest.approx(.02*.54*8760)
    cfg.heating.auxiliary_active_w=1
    with pytest.raises(ValueError,match='dvakrát'):penb_systems.calculate(t,s,cfg)


def test_two_circuits_can_recover_heat_in_other_rooms_without_crossing_their_loads():
    cfg,s,t=fixture();s['zones']['y']=copy.deepcopy(s['zones']['z'])
    for h in t['hourly']:h['zones']['y']=dict(power_w=2000,air_temperature_c=25)
    a=circuit();a.pipes[0].ambient_zone_id='y'
    b=circuit('y');b.id='other';b.pipes[0].ambient_zone_id='z'
    cfg.heating_circuits=[a,b];r=penb_systems.calculate(t,s,cfg)
    assert r['carriers']['gas']==pytest.approx(8760*(3+.03+.04-(.0029+.0038)*.5))
    assert r['carriers']['electricity']==pytest.approx(8760*(.0029+.0038))
    assert sum(r['recoverable_zone_kwh']['z'])==pytest.approx(8760*(.04+.0029*.25))
    assert sum(r['recoverable_zone_kwh']['y'])==pytest.approx(8760*(.03+.0038*.25))
    assert [x['annual_flows_kwh']['emitter_input_kwh'] for x in r['heating_circuits']]==[8760,17520]


def test_general_intake_validates_coverage_and_duplicate_distribution():
    from test_penb_workflow import supplied
    from backend.models import demo_document
    from backend import penb_workflow,penb
    doc=demo_document('distribution-intake');doc.rooms=doc.rooms[:1]
    doc=apply_test_distribution(supplied(doc));r=penb_workflow.report(doc)
    assert r['building_inputs']['complete'] and r['calculation']['ready_for_working_preview']
    raw=r['calculation']['configuration'];assert raw['heating_circuits'][0]['served_zone_ids']==['living']
    for field,value in [('auxiliary_active_w',30),('distribution_efficiency',.9),('recoverable_distribution_fraction',.5)]:
        bad=copy.deepcopy(raw);bad['heating'][field]=value
        with pytest.raises(ValueError,match='dvakrát'):Assessment.model_validate(bad)
    for changes in [dict(served_zone_ids=['unknown']),dict(served_zone_ids=['living','unknown'])]:
        bad=copy.deepcopy(raw);bad['heating_circuits'][0].update(changes)
        with pytest.raises(ValueError,match='pokrýt'):Assessment.model_validate(bad)
    bad=copy.deepcopy(raw);bad['heating_circuits']*=2
    with pytest.raises(ValueError,match='jedinečná'):Assessment.model_validate(bad)
    bad=copy.deepcopy(raw);bad['heating_circuits'][0]['pipes'][0]['ambient_zone_id']='unknown'
    with pytest.raises(ValueError,match='neznámou'):Assessment.model_validate(bad)


def test_api_and_mcp_expose_component_with_no_project_write(monkeypatch):
    client=TestClient(app,base_url='http://127.0.0.1');h=hour()
    response=client.post('/api/penb/systems/heating-distribution',json=h.model_dump(mode='json'))
    assert response.status_code==200 and response.json()['generator_required_kwh']==pytest.approx(1.03855)
    assert 'heating_distribution_component' in client.get('/api/penb/schema').json()
    import importlib.util
    path=Path(__file__).resolve().parents[1]/'integrations/mcp_server.py'
    spec=importlib.util.spec_from_file_location('distribution_bridge',path);bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    def call(path,method,body):
        assert method=='POST';r=client.post('/api'+path,json=body);assert r.status_code==200;return r.json()
    monkeypatch.setattr(bridge,'call',call)
    assert bridge.calculate_penb_heating_distribution(h.model_dump(mode='json'))['maximum_balance_error_kwh']<1e-12
