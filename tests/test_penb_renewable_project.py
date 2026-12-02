from copy import deepcopy
import math
import pytest
from backend import penb_systems,penb_renewable_project as project
from test_penb_battery_project import selected_context
from test_penb_renewable_dispatch import producer,battery,BASIS


def configured():
    cfg,compiled,cases=selected_context()
    cfg=cfg.model_copy(deep=True)
    cfg.shared_heating_dhw_supply=None;cfg.shared_constant_gas_evidence=None;cfg.document_data=None
    cfg.heating.performance=.9;cfg.heating.fuel_energy_basis='net_calorific_value'
    cfg.hot_water.generator.performance=.9;cfg.hot_water.generator.fuel_energy_basis='net_calorific_value'
    cfg.pv.battery_subsystem=None
    ids=list(compiled['services']['zones'])
    p=producer(values=[5.,0.]*4380,direct_electric_heat=True,direct_heat_power_kw=3.,
        direct_heat_sinks=['H','W'],heat_position='before_electricity',
        battery=battery(boundary='periodic',initial_kwh=None,initial_resource_factor=None))
    cfg.renewable_hub=project.ProjectHub(source_basis=BASIS,producers=[p],electricity_priority=['pv'],heat_priority=['pv'],
        heat_bindings=[dict(id='H',service='heating',zone_ids=ids,source_basis=BASIS),
                       dict(id='W',service='dhw',zone_ids=ids,source_basis=BASIS)],
        grid_export_benefit=True,grid_connection_basis=BASIS)
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    return cfg,compiled,cases


def test_current_main_offsets_precede_real_generators_and_final_book_reaches_M6():
    cfg,compiled,cases=configured();services=compiled['services'];t=cases['actual']['thermal']
    before=deepcopy(services)
    result=penb_systems.calculate(t,services,cfg)
    r=result['renewable_dispatch'];p=r['physical']['producers']['pv']
    assert p['heat_by_sink_kwh']['W']>0 and p['heat_by_sink_kwh']['H']>0
    assert r['maximum_current_source_electricity_residual_kwh']<1e-9
    assert result['annual_nonrenewable_primary_kwh']==pytest.approx(result['annual_primary_before_export_kwh']-result['export_credit_kwh'])
    assert result['annual_delivered_kwh']==pytest.approx(sum(result['carriers'].values()))
    assert result['annual_delivered_kwh']==pytest.approx(sum(result['end_uses'].values()))
    assert result['annual_delivered_kwh']==pytest.approx(sum(m['delivered_kwh']for m in result['monthly']))
    assert result['annual_nonrenewable_primary_kwh']==pytest.approx(sum(h['nonrenewable_primary_kwh']for h in result['hourly']))
    assert services==before
    from test_penb_protocol_acceptance import result as document_result
    from backend.penb_protocol_acceptance import energy_tables
    document=document_result();document['cases']['actual']['systems']=result
    tables=energy_tables(document)
    assert tables['B']['total_mwh']*1000==pytest.approx(result['annual_delivered_kwh'])
    assert tables['C']['total_mwh']*1000==pytest.approx(result['annual_nonrenewable_primary_kwh'])
    for role in ['classification','requirement']:
        ref=penb_systems.calculate(t,services,cfg,reference=True,reference_purpose=role)
        assert 'renewable_dispatch'not in ref and ref['export_credit_kwh']==0


def test_duplicate_thermal_ownership_is_rejected_at_intake():
    raw=dict(source_basis=BASIS,producers=[producer(values=[0.]*8760)],electricity_priority=['pv'],heat_priority=['pv'],
        heat_bindings=[dict(id=i,service='dhw',zone_ids=['Z'],source_basis=BASIS)for i in ['one','two']])
    with pytest.raises(ValueError,match='dvěma'):project.ProjectHub.model_validate(raw)


def test_chp_resource_book_reproduces_independent_Czech_index_and_primary_example():
    from backend import penb_renewable_dispatch as bus
    vec=lambda x:[float(x)]+[0.]*8759
    p=dict(id='CHP',kind='chp',source_basis=BASIS,electricity_kwh=vec(1.1),
        electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,
        available_heat_kwh=vec(5.),direct_heat_sinks=['H'],
        electricity_resource_factor=0.,heat_resource_factor=1.45,
        fuel_carrier='gas',fuel_input_lhv_kwh=vec(7.25),thermal_resource_fraction=1.)
    req=bus.Request(source_basis=BASIS,producers=[p],electricity_priority=['CHP'],heat_priority=['CHP'],
        electrical_loads_kwh={u:vec(1.3 if u=='lighting'else 0.)for u in bus.USES},non_epb_load_kwh=vec(0.),
        heat_sinks=[dict(id='H',service='heating',required_kwh=vec(5.),source_basis=BASIS)])
    result=dict(renewable_source_ports=dict(before_PV_carrier_end_uses_kwh={
        'gas':{u:vec(0.)for u in bus.USES},'electricity':req.electrical_loads_kwh}),
        hourly=[dict(hour_of_year=i+1)for i in range(8760)])
    out=project._post(result,req,bus.calculate(req))
    # 7.25 LHV fuel +1.3 gross electrical service demand; the physical
    # electricity import is only0.2. PE=7.25+0.2*2.1=7.67 (not8.55).
    assert out['annual_delivered_kwh']==pytest.approx(8.55)
    assert out['annual_nonrenewable_primary_kwh']==pytest.approx(7.67)
    assert out['hourly'][0]['grid_regulated_kwh']==pytest.approx(.2)
    assert out['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(7.25)
    assert project.validate_output(out)
    out['hourly'][0]['nonrenewable_primary_kwh']+=1.
    with pytest.raises(ValueError,match='hodinový'):project.validate_output(out)


def test_independent_TVsys_keep_own_temperatures_generators_and_real_water():
    cfg,compiled,cases=configured();services=deepcopy(compiled['services']);thermal=deepcopy(cases['actual']['thermal'])
    first=next(iter(services['zones']));second='independent_TV_zone'
    services['zones'][second]=deepcopy(services['zones'][first]);cfg.zones[second]=cfg.zones[first].model_copy(deep=True)
    for h in thermal['hourly']:h['zones'][second]=deepcopy(h['zones'][first])
    design1=cfg.hot_water.model_copy(deep=True);design1.hot_c=55.;design1.storage_l=100.;design1.pipe_length_m=2.
    design2=design1.model_copy(deep=True);design2.hot_c=65.;design2.generator.carrier='electricity';design2.generator.kind='resistance';design2.generator.performance=1.
    pv=cfg.renewable_hub.producers[0].model_copy(deep=True)
    pv.electricity_kwh=[0.]*8760;pv.direct_electric_heat=False;pv.battery=None;pv.direct_heat_sinks=[]
    cfg.renewable_hub=project.ProjectHub(source_basis=BASIS,producers=[pv],electricity_priority=['pv'],heat_priority=['pv'],
        heat_bindings=[dict(id='W1',service='dhw',zone_ids=[first],source_basis=BASIS,dhw_system=design1.model_dump(mode='json')),
            dict(id='W2',service='dhw',zone_ids=[second],source_basis=BASIS,dhw_system=design2.model_dump(mode='json'))])
    initial_water={z:list(s['dhw_l'])for z,s in services['zones'].items()}
    out=penb_systems.calculate(thermal,services,cfg)
    records=out['independent_renewable_TVsys']
    assert records['W1']['hot_water']['hot_c']==55
    assert records['W2']['hot_water']['hot_c']==65
    assert records['W2']['demand_port_before_renewables_kwh']>records['W1']['demand_port_before_renewables_kwh']
    assert out['carrier_end_uses_kwh']['gas']['dhw']>0
    assert out['carrier_end_uses_kwh']['electricity']['dhw']>0
    assert initial_water=={z:s['dhw_l']for z,s in services['zones'].items()}
    for purpose in ['classification','requirement']:
        ref=penb_systems.calculate(thermal,services,cfg,reference=True,reference_purpose=purpose)
        assert 'renewable_dispatch'not in ref
        assert set(ref['independent_reference_TVsys'])=={'W1','W2'}
        assert ref['annual_delivered_kwh']==pytest.approx(sum(h['delivered_kwh']for h in ref['hourly']))
        assert ref['annual_nonrenewable_primary_kwh']==pytest.approx(sum(h['nonrenewable_primary_kwh']for h in ref['hourly']))
        assert ref['annual_delivered_kwh']==pytest.approx(sum(ref['carriers'].values()))
        assert ref['carrier_end_uses_kwh']['gas']['dhw']>0


def test_annual_common_water_stock_battery_and_export_reach_current_carrier_book():
    from test_penb_stratified_store15316 import layout,heater
    cfg,compiled,cases=configured();services=compiled['services'];t=deepcopy(cases['actual']['thermal'])
    first=next(iter(services['zones']))
    for h in t['hourly']:
        for z in h['zones'].values():z['air_temperature_c']=20.
    heat=heater('pv',kw=3);heat['on_c']=heat['off_c']=60.
    store=layout([heat]);store.required_dhw_c=cfg.hot_water.hot_c
    store.store.recoverable_fraction=1.
    for layer in store.store.layers_bottom_to_top:layer.loss_w_k=.5
    p=cfg.renewable_hub.producers[0].model_copy(deep=True)
    p.direct_heat_sinks=[];p.thermal_store_id='one tank'
    cfg.renewable_hub.producers=[p]
    cfg.renewable_hub.thermal_stores=[project.bus.ThermalStore.model_validate(dict(id='one tank',layout=store.model_dump(mode='json'),source_basis=BASIS,
        sink_ids=['W','H'],ambient_c=[20.]*8760,room_zone_id=first,
        stage='before_electricity',boundary='periodic_temperatures'))]
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    out=penb_systems.calculate(t,services,cfg)
    physical=out['renewable_dispatch']['physical'];stock=physical['thermal_stores']['one tank']
    assert stock['initial_temperatures_c']==pytest.approx(stock['final_temperatures_c'],abs=1e-8)
    assert stock['signed_loss_kwh']>0
    assert stock['output_by_sink_kwh']['W']>0 and stock['output_by_sink_kwh']['H']>0
    assert out['annual_delivered_kwh']==pytest.approx(sum(out['end_uses'].values()))
    assert out['export_credit_kwh']==pytest.approx(2.1*physical['grid_export_kwh'])
    assert project.validate_output(out)


def test_active_multizone_cooling_humidity_electricity_is_supplied_once(tmp_path,monkeypatch):
    from test_penb_multizone_ahu_cooling_humidity import _case
    from backend.penb_active_coupling import coupled_systems
    cfg,compiled,active,_=_case(tmp_path,monkeypatch)
    p=producer(values=[.3]*8760)
    cfg.renewable_hub=project.ProjectHub(source_basis=BASIS,producers=[p],electricity_priority=['pv'],heat_priority=['pv'])
    before=active.model_dump_json()
    case=coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    out=case['systems'];physical=out['renewable_dispatch']['physical']
    assert any(h['producers']['pv']['direct_electricity_by_service_kwh'].get('cooling',0)>0 for h in physical['hourly'])
    assert any(h['producers']['pv']['direct_electricity_by_service_kwh'].get('humidity',0)>0 for h in physical['hourly'])
    assert project.validate_output(out)
    assert before==active.model_dump_json()
    assert out['annual_delivered_kwh']==pytest.approx(sum(out['end_uses'].values()))


def test_chp_binding_preserves_current_normative_source_resources():
    from test_penb_chp_national import source,policy
    from test_penb_chp_annual import native as make_native
    native=make_native.__wrapped__()
    physical,_=source(native)
    raw=project.bind_chp(dict(physical_result=physical,national_policy=policy().model_dump(mode='json'),
        source_id='chp',source_basis=BASIS,sink_ids=['H'],battery=battery()))
    assert raw['electricity_kwh'][0]==pytest.approx(1.1)
    assert raw['available_heat_kwh'][0]==pytest.approx(5.)
    assert raw['fuel_input_lhv_kwh'][0]==pytest.approx(7.25)
    assert raw['heat_resource_factor'][0]==pytest.approx(1.45)
    assert raw['electricity_resource_factor'][0]==0.


def test_native_CHP_with_own_battery_and_PV_use_current_heat_led_source():
    import gzip,json
    from pathlib import Path
    from zipfile import ZipFile
    from backend import epb_building,penb_active_systems,penb_pipeline_services
    from backend.penb_assessment_models import Assessment
    root=Path(__file__).resolve().parents[1]
    run=root/'artifacts/penb-active-systems-2026-10-28/chp/main-smoke003'
    calculated=json.loads(gzip.decompress((run/'main-calculated.json.gz').read_bytes()))
    compiled=json.loads(gzip.decompress((run/'compiled.json.gz').read_bytes()))
    a=calculated['cases']['actual'];case=epb_building.Building.model_validate(a['physical_input'])
    services=compiled['pipeline_active_original_services']
    cfg=Assessment.model_validate_json(ZipFile(root/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip').read('configuration.json'))
    active=penb_active_systems.ActiveSystems.model_validate_json((run/'active-systems.json').read_text())
    # The new fictional configuration explicitly retains the declared backup;
    # displacement can put CHP below its minimum continuous output.
    active.chp_backup['actual'].heating='base_heating_source'
    active.chp_backup['actual'].dhw='base_DHW_source'
    pv=producer(values=[.5,0.]*4380,direct_electric_heat=True,direct_heat_power_kw=.1,
        direct_heat_sinks=['H','W'],heat_position='before_electricity')
    chp=producer('chp','chp',values=[0.]*8760,battery=battery(boundary='periodic',initial_kwh=None,initial_resource_factor=None))
    ids=list(services['zones'])
    cfg.renewable_hub=project.ProjectHub(source_basis=BASIS,producers=[chp,pv],native_CHP_producer_id='chp',
        electricity_priority=['chp','pv'],heat_priority=['pv','chp'],
        heat_bindings=[dict(id='H',service='heating',zone_ids=ids,source_basis=BASIS),
            dict(id='W',service='dhw',zone_ids=ids,source_basis=BASIS)])
    cfg.renewable_hub.producers[0].direct_heat_sinks=['H','W']
    thermal=epb_building.calculate(case,include_hourly=True)
    out=penb_pipeline_services.calculate(thermal,services,cfg,case=case,active_systems=active)
    record=out['renewable_dispatch'];p=record['physical']['producers']['chp']
    assert p['totals']['production_native_kwh']>0
    assert p['heat_by_sink_kwh']['H']>0 and p['heat_by_sink_kwh']['W']>0
    assert p['totals']['battery_charge_input_kwh']>0
    assert record['physical']['producers']['pv']['totals']['electricity_to_heat_output_kwh']>0
    assert record['coupling_iterations']>=2
    assert 'CHP_PV_composition'not in out
    assert out['carrier_end_uses_kwh']['gas']['heating']>0
    assert project.validate_output(out)


def test_current_equipment_G_does_not_infer_nameplate_from_dispatch():
    cfg,compiled,cases=configured()
    cfg.renewable_hub.producers[0].nominal_heat_output_kw=3.
    out=penb_systems.calculate(cases['actual']['thermal'],compiled['services'],cfg)
    from test_penb_protocol_acceptance import result as document_result
    from backend.penb_protocol_acceptance import systems_table
    doc=document_result();doc['configuration']=cfg.model_dump(mode='json')
    th=deepcopy(cases['actual']['thermal'])
    th['annual_heating_need_kwh']=math.fsum(max(0.,z['power_w'])/1000 for h in th['hourly']for z in h['zones'].values())
    th['annual_cooling_need_kwh']=0.
    doc['cases']['actual']=dict(systems=out,thermal=th)
    table=systems_table(doc)
    source=next(p for p in table['equipment_sources']if p['branch']=='renewable_hub')
    assert source['nominal_output_kw']==3.
    assert source['nominal_output_origin']=='explicit_source_operand'
    assert table['renewable_dispatch']['electrical_priority']==['pv']
    assert table['pv']['annual_generation_kwh']==pytest.approx(21900.)
    assert not table['calculation_methods_accepted']
    from backend.penb_assessment_pdf import renewable_source_tables
    physical,coverage=renewable_source_tables(table)
    assert physical[1][0][0]=='pv'
    assert any(row[0]=='dhw'and row[1]=='pv'for row in coverage[1])
    for u,row in table['renewable_dispatch']['thermal_service_coverage'].items():
        if row['source_output_need_kwh']:
            assert sum(row['coverage_by_source'].values())+row['residual_backup_share']==pytest.approx(1.)


def test_public_API_validates_schema_and_one_hour_conservation():
    from fastapi.testclient import TestClient
    from backend.app import app
    from test_penb_renewable_dispatch import request
    client=TestClient(app,base_url="http://127.0.0.1")
    contract=client.get('/api/penb/accounting/renewable-dispatch/contract').json()
    assert contract['project_field']=='renewable_hub'
    body=request([producer(values=[198.])],electrical_loads_kwh={'lighting':[70.]},non_epb_load_kwh=[30.])
    r=client.post('/api/penb/accounting/renewable-dispatch',json=body)
    assert r.status_code==200
    assert r.json()['grid_export_kwh']==98.
    body['electricity_priority']=[]
    assert client.post('/api/penb/accounting/renewable-dispatch',json=body).status_code==422


def test_native_CHP_covers_actual_AHU_humidity_heat_without_relabelling_it_as_heating(tmp_path,monkeypatch):
    from test_penb_multizone_ahu_cooling_humidity import _case
    from test_penb_chp_annual import profile
    from test_penb_chp_national import policy
    from backend import penb_active_systems
    from backend.penb_active_coupling import coupled_systems
    cfg,compiled,active,_=_case(tmp_path,monkeypatch)
    case,services=compiled['actual'],compiled['services']
    p=profile(case,services,net=True)
    p.availability=[True]*8760;p.heat_service_priority=['humidity','heating','dhw']
    p.profile.location='EXT';p.profile.recoverable_zone_id=None
    p.profile.minimum_continuous_thermal_output_kw=.000001
    active.chp['actual']=p;active.chp_national['actual']=policy()
    active.chp_national['actual'].zero_output_reference_heat_weights={'heating':1.,'humidity':1.}
    active.chp_national['actual'].zero_output_reference_heat_basis=type(p.source_basis).model_validate(BASIS)
    active.chp_backup['actual']=penb_active_systems.CHPBackup(heating='base_heating_source',
        humidity='base_heating_source',dhw='absent',source_basis=BASIS)
    producer_input=producer('chp','chp',[0.]*8760,direct_heat_sinks=['H','M'])
    cfg.renewable_hub=project.ProjectHub(source_basis=BASIS,producers=[producer_input],native_CHP_producer_id='chp',
        electricity_priority=['chp'],heat_priority=['chp'],heat_bindings=[dict(id=k,service=u,
            zone_ids=list(services['zones']),source_basis=BASIS)for k,u in [('H','heating'),('M','humidity')]])
    out=coupled_systems(case,services,cfg,active_systems=active,compiled=compiled)['systems']
    r=out['renewable_dispatch']
    assert r['physical']['producers']['chp']['heat_by_sink_kwh']['M']>0
    assert r['thermal_service_coverage']['humidity']['renewable_output_by_source_kwh']['chp']>0
    assert out['carrier_end_uses_kwh']['gas']['humidity']>0
    assert project.validate_output(out)
