"""Current MethodA physical/source port checks before full-building campaigns."""
from copy import deepcopy
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_solar_thermal_hourly as solar,penb_solar_shared_store as shared
from backend import penb_solar_thermal_main as main,penb_solar_thermal_services as services
from test_penb_stratified_store15316 import layout,heater,basis,request
from test_penb_solar_thermal_hourly import spec
from test_penb_solar_electric_composition import prepared


def system(n=48,indoor=False):
    s=spec(serve_heating=False).model_dump(mode='json')
    s['layout']='integrated_solar_resistance_DHW_MethodA'
    t=layout([heater('one physical resistance',1,4,False,True)],4).model_dump(mode='json')
    for layer in t['store']['layers_bottom_to_top']:layer['volume_l']=75;layer['loss_w_k']=.25
    t['store']['maximum_c']=90
    t['required_dhw_c']=55
    t['store']['recoverable_fraction']=.8 if indoor else 0
    s['method_a_store']=dict(method=shared.METHOD,source_basis=basis(),electricity_conversion_basis=basis(),
        availability_basis=basis(),layout=t,
        heater_conversion='grid_connected_resistance_efficiency_1_before_PV_allocation',
        available_fractions_hourly={'one physical resistance':[1.]*n},
        location='thermal_zone_air' if indoor else 'unheated_fixed_ambient',
        thermal_zone_id='z' if indoor else None)
    # An authored lossless collector isolates the known accepted heat input.
    s['collector'].update(linear_loss_w_m2k=0,quadratic_loss_w_m2k2=0,loop_loss_w_k=0)
    return solar.System.model_validate(s)


def test_same_physical_tank_solar_and_electricity_have_one_balance():
    # 6m²*.8*200W/m² over half the hours =.48kWh/hour average,
    # below the declared1kWh/hour withdrawal: this witnesses BOTH sources.
    s=system();result=shared.calculate(s,[1.]*48,[200.,0.]*24,[10.]*48,[10.]*48);a=result['annual']
    assert a['accepted_solar_kwh']>0 and a['resistance_input_kwh']>0
    assert a['accepted_solar_kwh']+a['resistance_input_kwh']==pytest.approx(
        a['dhw_kwh']+a['store_loss_kwh']+a['storage_change_kwh'],abs=1e-8)
    assert a['dhw_kwh']==pytest.approx(48)
    assert result['periodic_temperature_error_k']<1e-8
    assert result['maximum_hourly_balance_error_kwh']<1e-10
    assert not result['method_normative_acceptance']
    for r in result['hourly']:
        assert r['resistance_input_kwh']==pytest.approx(sum(r['heater_electricity_kwh_by_source'].values()))
        assert r['resistance_input_kwh']<=4


def test_collector_uses_final_backup_heated_tank_state_instead_of_pre_backup_water():
    s=system(1)
    s.method_a_store.layout.heaters_in_priority_order[0].on_c=60
    s.collector.linear_loss_w_m2k=3;s.collector.loop_loss_w_k=2
    for x in s.method_a_store.layout.store.layers_bottom_to_top:x.loss_w_k=0
    row=shared.collector_interval(s,np.full(4,60.),60.,300.,10.,dt=1,dhw=1.,heating=0.,circulation=0.,
        available={'one physical resistance':4.},ambient=10.)
    # Final bottom =60°C after the one real resistance input. With this HX
    # the return also equals60°C. Independently solve the linear Eq52–58:
    # q=[6*(.8*300-3*(60-10))-2*(60-10)]/1000 /
    #   [1+(6*3+2)/(2*.12*4186)]. No production code is used as oracle.
    expected=.44/(1+20/(2*.12*4186))
    assert row['solar_input_kwh']==pytest.approx(expected,abs=1e-10)
    assert row['collector']['return_c']==pytest.approx(60)
    assert row['heater_input_kwh']==pytest.approx(1-expected,abs=1e-10)
    assert row['layer_temperatures_end_c']==pytest.approx([60]*4)
    assert abs(row['collector']['coupled_heat_residual_kwh'])<1e-10


@pytest.mark.parametrize('duration', [1., .5])
def test_method_a_cutout_matches_hand_balance_with_collector_and_pipe_losses(duration):
    s = system(1)
    s.collector.linear_loss_w_m2k = 3.
    s.collector.loop_loss_w_k = 2.
    for layer in s.method_a_store.layout.store.layers_bottom_to_top:
        layer.loss_w_k = 0.
    row = shared.collector_interval(s, np.full(4, 87.), 87., 1000., 20.,
        dt=duration, dhw=0., heating=0., circulation=0.,
        available={'one physical resistance': 0.}, ambient=20.)

    # The mixed 300 l store can gain exactly 3 K before reaching 90 °C.
    # The exchanger return is bounded by the final bottom temperature.
    accepted = 300. * .00116 * 3.
    mean_c = (87. + 90.) / 2. + 1000. * accepted / (2. * .12 * 4186. * duration)
    collector_kw = 4.8 - .018 * (mean_c - 20.)
    pipe_kw = .002 * (mean_c - 20.)
    runtime = accepted / (collector_kw - pipe_kw)
    collector = row['collector']
    assert runtime < duration
    assert collector['thermal_cutout']
    # The tank solver admits a 10 nK rounding margin at the temperature limit.
    assert row['solar_input_kwh'] == pytest.approx(accepted, abs=4e-9)
    assert row['layer_temperatures_end_c'] == pytest.approx([90.] * 4)
    assert row['heater_input_kwh'] == 0.
    assert collector['on_fraction'] * duration == pytest.approx(runtime, abs=2e-9)
    assert collector['collector_kwh'] == pytest.approx(collector_kw * runtime, abs=5e-9)
    assert collector['loop_loss_kwh'] == pytest.approx(pipe_kw * runtime, abs=2e-10)


@pytest.mark.parametrize(('irradiance', 'running'), [(12.49, False), (12.5, True), (12.51, True)])
def test_method_a_iterative_pump_threshold_includes_the_boundary(irradiance, running):
    s = system(1)
    s.collector.loop_loss_w_k = 2.
    for layer in s.method_a_store.layout.store.layers_bottom_to_top:
        layer.loss_w_k = 0.
    threshold = .06
    end_at_threshold = 40. + threshold / (300. * .00116)
    loop_air = (40. + end_at_threshold) / 2. + 1000. * threshold / (2. * .12 * 4186.)
    row = shared.collector_interval(s, np.full(4, 40.), 40., irradiance, 10.,
        dt=1., dhw=0., heating=0., circulation=0.,
        available={'one physical resistance': 0.}, ambient=10., loop_ambient_c=loop_air)
    assert row['collector']['on_fraction'] == pytest.approx(float(running))
    if irradiance == 12.5:
        assert row['solar_input_kwh'] == pytest.approx(threshold, abs=1e-12)


@pytest.mark.parametrize(('headroom','irradiance','expected_heat'), [(.02,500.,.02),(.02,12.49,0.),(0.,500.,0.)])
def test_method_a_nearly_full_storage_uses_available_power_for_pump_threshold(headroom, irradiance, expected_heat):
    s = system(1)
    for layer in s.method_a_store.layout.store.layers_bottom_to_top:
        layer.loss_w_k = 0.
    initial = 90. - headroom/(300.*.00116)
    row = shared.collector_interval(s, np.full(4, initial), initial, irradiance, 10.,
        dt=1., dhw=0., heating=0., circulation=0., available={'one physical resistance': 0.}, ambient=10.)
    assert row['solar_input_kwh'] == pytest.approx(expected_heat, abs=4e-9)
    col = row['collector']
    assert col['collector_kwh'] - col['loop_loss_kwh'] == pytest.approx(expected_heat, abs=4e-9)
    assert col['on_fraction'] == pytest.approx(expected_heat/2.4, abs=2e-9)
    if expected_heat:
        assert col['thermal_cutout']
        assert row['layer_temperatures_end_c'] == pytest.approx([90.] * 4)


def test_main_ports_displace_pipe_withdrawals_and_keep_tank_source_inputs():
    s=system(indoor=True);cfg,meta,t=prepared()
    n=48;heat=np.ones((1,n));water=np.ones((1,n));full=water+.1
    thermal=dict(hourly=[dict(zones={'z':dict(air_temperature_c=20.)}) for _ in range(n)])
    got=main.service_ports(dict(system=s,irradiance=[0.]*n,outdoor=[10.]*n,source={}),cfg,
        thermal,meta,heat,water,full)
    a=got['audit']['annual']
    assert a['accepted_solar_kwh']==0
    assert got['ledger_solar_dhw'].sum()==0
    assert got['dhw'].sum()==pytest.approx(1.1*n)
    assert got['useful_dhw_by_zone']==pytest.approx(water)
    assert got['residual_dhw_by_zone'].sum()<1e-10
    assert got['store_electricity'].sum()==pytest.approx(a['dhw_kwh']+a['store_loss_kwh'],abs=1e-8)
    assert got['recoverable_by_zone']['z'].sum()==pytest.approx(.8*a['store_loss_kwh'])
    assert got['residual_heating_by_zone']==pytest.approx(heat)


def test_one_store_rejects_duplicate_aggregate_tank_and_source_ownership():
    cfg,meta,t=prepared();s=system(8760)
    main.validate(cfg,s)
    cfg.hot_water.storage_l=300
    with pytest.raises(ValueError,match='dvojí'):main.validate(cfg,s)


@pytest.mark.parametrize('change',[
    lambda r:r['store'].update(volume_l=301),
    lambda r:r['method_a_store']['layout']['store']['layers_bottom_to_top'][0].update(loss_w_k=1),
    lambda r:r['method_a_store']['layout'].update(required_dhw_c=60),
    lambda r:r.update(serve_heating=True),
    lambda r:r['method_a_store']['available_fractions_hourly'].update(unknown=[1.]*48),
])
def test_incompatible_source_operands_rejected_before_any_iteration(change):
    r=system().model_dump(mode='json');change(r)
    with pytest.raises(ValueError):solar.System.model_validate(r)


@pytest.mark.parametrize('battery',[False,True])
def test_actual_source_and_electric_8760_books_include_rod_before_PV(battery):
    cfg,meta,thermal=prepared(battery);s=system(8760)
    if not battery:
        s.method_a_store.interval_schedules={1:shared.SolarStoreIntervalSchedule(source_basis=basis(),
            portions=[dict(duration_fraction=.25,dhw_fraction=.2,heating_fraction=.25),
                      dict(duration_fraction=.5,dhw_fraction=.6,heating_fraction=.5),
                      dict(duration_fraction=.25,dhw_fraction=.2,heating_fraction=.25)])}
    # This is a source/port composition witness, not a new whole-building M2 run.
    ctx=dict(system=s,irradiance=[200.,0.]*4380,outdoor=[10.]*8760,
        source=dict(SYNTHETIC_PORTS=True,no_legal_or_building_acceptance=True))
    main.validate(cfg,s);before=deepcopy(meta)
    out=services.calculate(thermal,meta,cfg,solar_context=ctx);a=out['solar_thermal']['annual']
    if not battery:
        first=out['solar_thermal']['hourly'][0]
        assert first['subinterval_durations_h']==[.25,.5,.25]
        assert first['pump_kwh']==pytest.approx(s.collector.pump_w*first['pump_runtime_h']/1000)
    assert out['carriers']['onsite_solar_thermal']==pytest.approx(a['accepted_solar_kwh'],abs=1e-7)
    # All DHW including the rod and plant auxiliaries is inside the real
    # electricity load. A PV credit cannot be applied to a removed DHW load.
    book=out['photovoltaic_battery_subsystem']['calculation'] if battery else out['photovoltaic_accounting']['calculation']
    annual=book['annual']
    assert out['annual_delivered_kwh']==pytest.approx(annual['delivered_kwh'],abs=1e-6)
    assert out['annual_nonrenewable_primary_kwh']==pytest.approx(annual['nonrenewable_primary_kwh'],abs=1e-6)
    assert a['resistance_input_kwh']>0
    pre=(out['photovoltaic_battery_subsystem']['input']['physical']['epb_electricity_kwh'] if battery
         else out['photovoltaic_accounting']['input']['epb_electricity_kwh'])
    assert sum(pre['dhw'])==pytest.approx(a['resistance_input_kwh']+a['pump_kwh']+a['controller_kwh'],abs=1e-7)
    assert meta==before
    assert out['maximum_carrier_use_balance_error_kwh']<1e-9


def test_real_component_API_and_MCP_operation_share_request_and_output():
    from backend.app import app
    from backend import penb_extended_methods as extended
    body=request()
    response=TestClient(app,base_url='http://127.0.0.1').post('/api/penb/thermal-storage/stratified',json=body)
    assert response.status_code==200,response.text
    direct=extended.calculate(dict(operation='stratified_thermal_store',payload=body))
    assert response.json()==direct
    assert not direct['can_issue']
    body['available_source_heat_kwh']['forged']=[1]*24
    assert TestClient(app,base_url='http://127.0.0.1').post('/api/penb/thermal-storage/stratified',json=body).status_code==422


def test_legacy_system_serialization_has_no_unselected_store():
    assert 'method_a_store' not in spec().model_dump(mode='json')


def test_source_registration_and_pipeline_preview_retain_the_exact_shared_tank(monkeypatch):
    from backend import penb,penb_workflow,penb_pipeline,epb_building
    from test_penb_solar_thermal_main import document_with_solar
    from test_penb_workflow import replace
    from test_penb_legal_scope import request as legal_request
    doc,_=document_with_solar();s=system(8760)
    doc=replace(doc,'renewables',lambda r:r['value'].update(solar_thermal=s.model_dump(mode='json')))
    water=prepared()[0].hot_water.model_dump(mode='json')
    doc=replace(doc,'dhw',lambda r:r.update(status='documented',basis='user',
        source_note='Authored source fixture: physical MethodA tank plus separate downstream gas backup, not an actual building.',
        value=dict(installed=True,calculation=dict(hot_water=water))))
    workflow=main.workflow(doc,penb_workflow.report(doc));cfg=workflow['calculation']['configuration']
    before=doc.model_dump_json();legal=legal_request(area=90);legal['building_id']=doc.id
    def forbidden(*a,**kw):pytest.fail('Source preview must not start an annual solver')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    body=penb_pipeline.Request.model_validate(dict(revision=doc.revision,legal_scope=legal,configuration=cfg,
        solar_thermal=s.model_dump(mode='json')))
    preview=penb_pipeline.preview(doc,body)
    assert preview['ready_to_calculate'],preview['blockers']
    assert main.selection(doc,body.solar_thermal).model_dump(mode='json')==s.model_dump(mode='json')
    assert doc.model_dump_json()==before


def test_signed_recovery_uses_existing_physical_gain_mix_without_new_thermal_solver():
    from test_epb_building import analytic_case
    from backend import epb_building
    from backend.penb_assessment_calc import recoverable_case as old
    cfg,_,_=prepared();raw=analytic_case().model_dump(mode='json')
    for zone in raw['zones']:
        zone['internal_convective_fraction']=.4
        for h in zone['hours']:h.update(internal_gains_w=100,internal_convective_fraction=.5)
    original=epb_building.Building.model_validate(raw);before=original.model_dump_json()
    gains={'Z1':np.full(8760,-.02),'Z2':np.full(8760,.03)}
    current=shared.recoverable_case(original,gains,cfg)
    h=current.zones[0].hours[744]
    assert h.internal_gains_w==pytest.approx(80)
    assert h.internal_convective_fraction==pytest.approx(42/80)
    h=current.zones[1].hours[744]
    assert h.internal_gains_w==pytest.approx(130)
    assert h.internal_convective_fraction==pytest.approx(62/130)
    positive={'Z1':np.full(8760,.02),'Z2':np.full(8760,.03)}
    assert shared.recoverable_case(original,positive,cfg).model_dump_json()==old(original,positive,cfg).model_dump_json()
    assert original.model_dump_json()==before


def test_only_strictly_typed_solar_calendars_can_cross_metadata_size_limit():
    from backend import penb
    from test_penb_solar_thermal_main import document_with_solar
    doc,_=document_with_solar();row=deepcopy(penb.input_map(doc)['renewables'])
    row['value']['solar_thermal']=system(8760).model_dump(mode='json')
    row['value'].pop('calculation',None)
    got=penb.Input.model_validate(row)
    assert got.value==row['value']
    row['value']['untyped_padding']='x'*50001
    with pytest.raises(ValueError,match='metadata'):penb.Input.model_validate(row)
    row['value'].pop('untyped_padding')
    row['value']['solar_thermal']['method_a_store']['available_fractions_hourly']['one physical resistance'][0]=2
    with pytest.raises(ValueError):penb.Input.model_validate(row)


def test_annual_solar_store_gas_and_electricity_in_actual_dhw_book():
    cfg,meta,thermal=prepared()
    raw=system(8760).model_dump(mode='json')
    raw['layout']='integrated_solar_declared_sources_DHW_MethodA'
    store=raw['method_a_store']
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    gas=dict(store['layout']['heaters_in_priority_order'][0],physical_source_id='gas through coil',
             connection='heat_exchanger',heat_exchanger_w_k=500,mass_flow_kg_s=.1)
    store['layout']['heaters_in_priority_order'].insert(0,gas)
    store['available_fractions_hourly']['gas through coil']=([1.]*12+[0.]*12)*365
    boundary=dict(source_basis=basis(),input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
                  runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')
    store['source_conversions']={
        'gas through coil':dict(boundary,carrier='gas',efficiency_to_store_ports=.8,external_active_auxiliary_w=40),
        'one physical resistance':dict(boundary,carrier='electricity',efficiency_to_store_ports=1,external_active_auxiliary_w=0)}
    s=solar.System.model_validate(raw)
    main.validate(cfg,s)
    ctx=dict(system=s,irradiance=[0.,200.]*4380,outdoor=[10.]*8760,source={})
    out=services.calculate(thermal,meta,cfg,solar_context=ctx)
    audit=out['solar_thermal'];annual=audit['annual']
    rows=[r['source_carrier_accounting'] for r in audit['hourly']]
    fuel=sum(r['gas through coil']['carrier_input_kwh'] for r in rows)
    electric=sum(r['one physical resistance']['carrier_input_kwh'] for r in rows)
    aux=sum(r['gas through coil']['auxiliary_electricity_kwh'] for r in rows)
    assert fuel>0 and electric>0
    assert annual['source_heat_kwh']==pytest.approx(.8*fuel+electric)
    assert aux==pytest.approx(.8*fuel/4*.040)
    assert out['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx(fuel)
    pre=out['photovoltaic_accounting']['input']['epb_electricity_kwh']
    assert sum(pre['dhw'])==pytest.approx(electric+aux+annual['pump_kwh']+annual['controller_kwh'])
    assert out['maximum_carrier_use_balance_error_kwh']<1e-9


def test_one_solar_store_couples_actual_heating_and_dhw_with_one_physical_balance():
    n=48
    raw=system(n).model_dump(mode='json')
    raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
    store=raw['method_a_store']
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    store['layout']['heating_minimum_c']=raw['heating_minimum_c']
    store['source_conversions']={'one physical resistance':dict(source_basis=basis(),carrier='electricity',
        efficiency_to_store_ports=.8,external_active_auxiliary_w=40,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
    # The top-up rod is DHW-only. Heat delivered to H therefore passes through
    # actual stored energy at the bottom takeoff and shares the thermal state.
    heat=[0.,.2]*24
    store['layout']['heaters_in_priority_order'][0].update(on_c=55,off_c=55)
    water=[.4]*n
    result=solar.calculate(raw,heat,water,[400.,0.]*4+[0.]*40,[10.]*n)
    a=result['annual']
    assert a['heating_kwh']>0 and a['dhw_kwh']>0 and a['accepted_solar_kwh']>0
    assert a['heating_kwh']+a['heating_shortfall_kwh']==pytest.approx(sum(heat))
    assert a['dhw_kwh']+a['dhw_shortfall_kwh']==pytest.approx(sum(water))
    assert a['accepted_solar_kwh']+a['source_heat_kwh']==pytest.approx(
        a['heating_kwh']+a['dhw_kwh']+a['store_loss_kwh']+a['storage_change_kwh'])
    assert result['maximum_hourly_balance_error_kwh']<1e-10
    direct_heat=0.
    for row in result['hourly']:
        item=row['source_carrier_accounting']['one physical resistance']
        heat=item['direct_dhw_heat_kwh']
        assert 0<=heat<=row['dhw_kwh']+1e-12
        assert item['direct_dhw']['carrier_input_kwh']==pytest.approx(heat/.8)
        assert item['direct_dhw']['auxiliary_electricity_kwh']==pytest.approx(heat/4*.040)
        for key,value in item['direct_dhw'].items():
            assert value+item['unassigned_storage_charge'][key]==pytest.approx(item[key])
        direct_heat+=heat
    assert direct_heat>0
    assert not result['shared_service_carrier_allocation_resolved']
    with pytest.raises(ValueError,match='rozdělení energonositelů'):
        main.validate(prepared()[0],raw)


def test_alternate_control_disables_off_source_and_prevents_dhw_bypass_in_heating_mode():
    raw=system(4).model_dump(mode='json')
    raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
    store=raw['method_a_store']
    sid='one physical resistance'
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    store['layout']['heating_minimum_c']=raw['heating_minimum_c']
    store['layout']['heaters_in_priority_order'][0].update(serves_heating=True,on_c=55,off_c=55)
    store['source_conversions']={sid:dict(source_basis=basis(),carrier='electricity',
        efficiency_to_store_ports=1,external_active_auxiliary_w=40,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
    store['alternate_source_control']=dict(basis=basis(),service_by_source_hourly={sid:['heating','off','dhw','off']})
    result=solar.calculate(raw,[.2,0,0,0],[.4]*4,[0.]*4,[10.]*4)
    heating,off,water,_=[r['source_carrier_accounting'][sid] for r in result['hourly']]
    assert heating['controlled_service']=='heating'
    assert heating['controlled_storage_charge']['carrier_input_kwh']>0
    assert heating['direct_dhw_heat_kwh']==0
    assert off['controlled_service']=='off' and off['carrier_input_kwh']==0
    assert water['controlled_service']=='dhw'
    assert water['direct_dhw_heat_kwh']==pytest.approx(.4)
    assert water['direct_dhw']['auxiliary_electricity_kwh']==pytest.approx(.004)
    assert result['maximum_hourly_balance_error_kwh']<1e-10
    store['layout']['heaters_in_priority_order'][0]['serves_heating']=False
    with pytest.raises(ValueError,match='bez fyzického připojení'):
        solar.System.model_validate(raw)


@pytest.mark.parametrize("external_backup,map_backup", [(False,False),(True,False),(False,True)])
def test_annual_combined_store_allocates_controlled_sources_once_before_pv(external_backup,map_backup):
    cfg,meta,thermal=prepared()
    raw=system(8760).model_dump(mode='json')
    raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
    store=raw['method_a_store']
    sid='one physical resistance'
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    store['layout']['heating_minimum_c']=raw['heating_minimum_c']
    store['layout']['heaters_in_priority_order'][0]['serves_heating']=True
    store['source_conversions']={sid:dict(source_basis=basis(),carrier='electricity',
        efficiency_to_store_ports=1,external_active_auxiliary_w=40,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
    modes=(['heating']*12+['dhw']*12)*365
    store['alternate_source_control']=dict(basis=basis(),service_by_source_hourly={sid:modes},
        collector_service_hourly=modes)
    if not external_backup:
        from test_penb_foreign_methods import water_distribution
        network=water_distribution()
        network.hot_water_c=55.
        network.circulation[0].off_mean_water_c=20.
        network.circulation[0].operating_hours=[.5]+[0.]*8759
        network.pump.operating_hours=[.5]+[0.]*8759
        network.stubs=[]
        cfg.dhw_distribution=network
        for row in thermal['hourly']:
            row['zones']['z']['air_temperature_c']=20.
        store['separate_circulation_basis']=basis()
        store['interval_schedules']={1:dict(source_basis=basis(),portions=[
            dict(duration_fraction=.25,dhw_fraction=.5,heating_fraction=.25,circulation_fraction=0.),
            dict(duration_fraction=.5,dhw_fraction=0.,heating_fraction=.5,circulation_fraction=1.),
            dict(duration_fraction=.25,dhw_fraction=.5,heating_fraction=.25,circulation_fraction=0.)])}
    if external_backup:
        from test_penb_shared_supply import configuration
        store['available_fractions_hourly'][sid]=([1.]*24+[.1]*24)*182+[1.]*24
        cfg.shared_heating_dhw_supply=configuration()
        cfg.heating.performance=cfg.hot_water.generator.performance=1.
        cfg=type(cfg).model_validate(cfg.model_dump(mode="json"))
    if map_backup:
        from test_penb_heat_pump_map import matrix, profile, condition
        store['source_conversions']={}
        product=matrix()
        product['condenser_outlet_c']=[50.,65.]
        hp=profile().model_dump(mode='json')
        operating=dict(condition(source=5.,sink=65.),minimum_continuous_load_ratio=.000001,
            included_auxiliary_kw=0.)
        hp.update(scope='combined_store_alternating_continuous_modulation_no_cycling',
            points=None,performance_map=product,operating_conditions=[operating]*8760)
        store['heat_pump_profiles']={sid:hp}
    s=main.validate(cfg,raw)
    ctx=dict(system=s,irradiance=[50.]*8760,outdoor=[10.]*8760,source={})
    out=services.calculate(thermal,meta,cfg,solar_context=ctx)
    audit=out['solar_thermal']
    if not external_backup:
        assert audit['hourly'][0]['subinterval_durations_h']==[.25,.5,.25]
        loop=.2*12*(55.-20.)*.5/1000-.02*.5*.5
        assert audit['annual']['circulation_kwh']==pytest.approx(loop)
        assert audit['hourly'][0]['dhw_kwh']==pytest.approx(1.+loop)
        assert out['dhw_distribution']['annual_flows_kwh']['auxiliary_electricity_kwh']==pytest.approx(.01)
        assert 'subinterval_durations_h' not in audit['hourly'][1]
    assert audit['main_assessment_integration']
    assert audit['annual']['heating_kwh']>0
    assert audit['annual']['dhw_kwh']>0
    assert audit['original_H_generator_need_kwh']-audit['residual_H_generator_need_kwh']==pytest.approx(audit['annual']['heating_kwh'])
    assert audit['original_DHW_generator_need_kwh']-audit['residual_DHW_generator_need_kwh']==pytest.approx(audit['annual']['dhw_kwh'])
    pre=out['photovoltaic_accounting']['input']['epb_electricity_kwh']
    for use in ('heating','dhw'):
        hours=[row for mode,row in zip(modes,audit['hourly']) if mode==use]
        expected=sum(row['accepted_solar_kwh'] for row in hours)
        assert expected>0
        assert out['carrier_end_uses_kwh']['onsite_solar_thermal'][use]==pytest.approx(expected)
        electricity=sum(row['source_carrier_accounting'][sid]['carrier_input_kwh'] for row in hours)
        assert electricity>0
        auxiliary=sum(row['source_carrier_accounting'][sid]['auxiliary_electricity_kwh']
                      +row['pump_kwh']+row['controller_kwh'] for row in hours)
        if external_backup:
            dispatch=out['shared_heating_dhw_dispatch']['sources'][0]
            backup=dispatch['services'][use]
            power,cop,port=(8,4,'H') if use=='heating' else (4,2,'DHW')
            residual=audit[f'residual_{port}_generator_need_kwh']
            assert residual>0
            assert backup['useful_output_kwh']==pytest.approx(residual)
            assert backup['active_hours']==pytest.approx(residual/power)
            assert backup['carrier_input_kwh']==pytest.approx(residual/cop)
            electricity+=residual/cop
            auxiliary+=backup['auxiliary_kwh']
        if map_backup:
            inputs=[row['source_carrier_accounting'][sid] for row in hours]
            ambient=sum(item['environment_kwh'] for item in inputs)
            assert ambient>0.
            assert out['carrier_end_uses_kwh']['ambient'][use]==pytest.approx(ambient)
            assert electricity+ambient==pytest.approx(sum(item['thermal_output_kwh'] for item in inputs))
        if not external_backup and use=='dhw':
            auxiliary+=.01
        assert sum(pre[use])==pytest.approx(electricity+auxiliary)
    if map_backup:
        from backend import penb_solar_reporting
        document_cfg=cfg.model_dump(mode='json')
        document_cfg['zones']={'z':next(iter(document_cfg['zones'].values()))}
        operands=dict(zones=meta['zones'],configuration_sha256=penb_solar_reporting.digest(document_cfg),
            payload_sha256=penb_solar_reporting.digest(meta['zones']),
            hot_water={k:document_cfg['hot_water'][k] for k in ('enabled','hot_c','cold_c')})
        report=penb_solar_reporting.shared_dhw(document_cfg,dict(systems=out),operands,
            [dict(services=['dhw'],nominal_output_kw=None)],dict(value=.85,source_basis=basis()))
        assert report['generation_sources'][0]['kind']=='heat_pump'
        assert report['generation_sources'][0]['generation_efficiency']>1.
        physical_steps=audit['hourly'][0]['source_carrier_accounting'][sid]['heat_pump_subintervals']
        index=next(i for i,step in enumerate(physical_steps)
                   if 0.<step['thermal_output_kwh']<4.*step['duration_h']-1e-8)
        active_step=physical_steps[index]
        q=active_step['thermal_output_kwh']
        steps=[dict(source_basis=basis(),condition=operating,service='heating') for _ in physical_steps]
        steps[index]['condition']=operating|dict(minimum_continuous_load_ratio=(1.+q/(4.*active_step['duration_h']))/2)
        steps[index]['cycling']=dict(source_basis=basis(),heat_to_store_kwh=q,
            electricity_input_kwh=q*.4,nonrecoverable_generation_loss_kwh=q*.05)
        hp['scope']='combined_store_alternating_with_documented_cycling_intervals'
        hp['scheduled_steps']={1:steps}
        cycled=services.calculate(thermal,meta,cfg,solar_context=ctx|{'system':main.validate(cfg,raw)})
        item=cycled['solar_thermal']['hourly'][0]['source_carrier_accounting'][sid]
        evidence=item['heat_pump_subintervals'][index]
        assert evidence['operation_mode']=='documented_cycling_subinterval'
        assert evidence['carrier_input_kwh']==pytest.approx(q*.4)
        assert evidence['environment_kwh']==pytest.approx(q*.65)
        assert item['generation_loss_kwh']==pytest.approx(q*.05)
        cycled_report=penb_solar_reporting.shared_dhw(document_cfg,dict(systems=cycled),operands,
            [dict(services=['dhw'],nominal_output_kw=None)],dict(value=.85,source_basis=basis()))
        assert cycled_report['heating_generation_sources'][0]['generation_efficiency']>1.
        hp['scope']='combined_store_alternating_continuous_modulation_no_cycling'
        hp['scheduled_steps']={1:[dict(source_basis=basis(),condition=operating,service=use)
            for use in ('dhw','heating','dhw')]}
        store['alternate_source_control']['service_by_source_hourly'][sid]=['switching',*modes[1:]]
        switched=services.calculate(thermal,meta,cfg,solar_context=ctx|{'system':main.validate(cfg,raw)})
        row=switched['solar_thermal']['hourly'][0]['source_carrier_accounting'][sid]
        assert row['controlled_service']=='switching'
        assert [part['service'] for part in row['heat_pump_subintervals']]==['dhw','heating','dhw']
        assert sum(port['carrier_input_kwh'] for port in row['inputs_by_service'].values())==pytest.approx(
            row['carrier_input_kwh'])
        switched_report=penb_solar_reporting.shared_dhw(document_cfg,dict(systems=switched),operands,
            [dict(services=['dhw'],nominal_output_kw=None)],dict(value=.85,source_basis=basis()))
        assert switched_report['generation_sources'][0]['generation_efficiency']>1.
        row['inputs_by_service']['dhw']['carrier_input_kwh']+=.01
        row['inputs_by_service']['heating']['carrier_input_kwh']-=.01
        with pytest.raises(ValueError,match='rozdělení dílčích vstupů TČ'):
            penb_solar_reporting.shared_dhw(document_cfg,dict(systems=switched),operands,
                [dict(services=['dhw'],nominal_output_kw=None)],dict(value=.85,source_basis=basis()))
    if external_backup:
        assert out['shared_heating_dhw_dispatch']['shared_device_time_counted_once']
        assert dispatch['active_hours']==pytest.approx(sum(
            row['active_hours'] for row in dispatch['services'].values()))
        assert dispatch['maximum_hourly_runtime']<=1
        cfg.shared_heating_dhw_supply.sources[0].id=sid
        with pytest.raises(ValueError,match='podruhé výkonový rozpočet'):
            main.validate(cfg,raw)
    assert out['maximum_carrier_use_balance_error_kwh']<1e-9


def test_parallel_store_uses_declared_node_outputs_and_rejects_unbalanced_inputs():
    n=8
    raw=system(n).model_dump(mode='json')
    raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
    store=raw['method_a_store']
    sid='one physical resistance'
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    store['layout']['heating_minimum_c']=raw['heating_minimum_c']
    store['layout']['heaters_in_priority_order'][0]['serves_heating']=True
    store['source_conversions']={sid:dict(source_basis=basis(),carrier='gas',
        efficiency_to_store_ports=.8,external_active_auxiliary_w=40,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
    heat=np.full((1,n),.2)
    water=np.full((1,n),.4)
    ir=[0.]*n
    ambient=[10.]*n
    # Replay witnessed physical charge with independent explicit service
    # outputs in a 3:1 ratio, then exercise the normal assessment ports.
    trace=solar.calculate(raw,heat[0],water[0],ir,ambient)
    charge=[row['source_heat_kwh']-row['source_carrier_accounting'][sid]['direct_dhw_heat_kwh']
            for row in trace['hourly']]
    assert sum(charge)>0
    store['parallel_source_control']=dict(basis=basis(),heating_charge_kwh_hourly=[q*.75 for q in charge],
        dhw_charge_kwh_hourly=[q*.25 for q in charge],collector_service_hourly=['dhw']*n)
    with pytest.raises(ValueError,match='rozpis provozu'):
        solar.System.model_validate(raw)
    control=store['parallel_source_control']
    source_rows=[row['source_carrier_accounting'][sid] for row in trace['hourly']]
    # Operating-time attribution is independently witnessed and deliberately
    # differs from the common 75% heating carrier allocation.
    h_time=[q*.5/4 for q in charge]
    w_time=[row['active_runtime_h']-h for row,h in zip(source_rows,h_time)]
    control['runtime_by_source']={sid:dict(heating_h=h_time,dhw_h=w_time)}
    s=solar.System.model_validate(raw)
    ports=shared.main_ports(dict(system=s,irradiance=ir,outdoor=ambient,source={}),None,None,None,heat,water,water)
    assert ports['store_carriers']['gas']['heating']==pytest.approx(np.array(charge)*.75/.8)
    expected_dhw=[(q*.25+row['source_carrier_accounting'][sid]['direct_dhw_heat_kwh'])/.8
                  for q,row in zip(charge,trace['hourly'])]
    assert ports['store_carriers']['gas']['dhw']==pytest.approx(expected_dhw)
    assert ports['audit']['shared_service_carrier_allocation_resolved']
    assert ports['pump_heating']==pytest.approx(np.array(h_time)*.040)
    expected_pump=[w*.040+row['controller_kwh'] for w,row in zip(w_time,trace['hourly'])]
    assert ports['pump_dhw']==pytest.approx(expected_pump)
    index=next(i for i,t in enumerate(h_time) if t>0)
    h_time[index]+=.01
    with pytest.raises(ValueError,match='Doby provozu paralelního zdroje'):
        solar.calculate(raw,heat[0],water[0],ir,ambient)
    h_time[index]-=.01
    store['parallel_source_control']['heating_charge_kwh_hourly'][0]+=.01
    with pytest.raises(ValueError,match='nesouhlasí v hodině 1'):
        solar.calculate(raw,heat[0],water[0],ir,ambient)


@pytest.mark.parametrize("mode", ["base", "inside_loop", "cold_bottom", "integrated_start"])
def test_standalone_layered_store_annual_feedback_passes_general_replay(mode):
    from backend import penb_recovery_binding
    from test_penb_active_ahu_annual import native

    physical, _ = native()
    cfg, meta, _ = prepared()
    meta['zones']['Z1'] = meta['zones'].pop('z')
    cfg.zones = {'Z1': next(iter(cfg.zones.values()))}
    selected = system(8760, indoor=True)
    selected.method_a_store.thermal_zone_id = 'Z1'
    if mode == "inside_loop":
        selected.collector.loop_location = solar.CollectorLoopLocation(
            code='HS', heated_zone_id='Z1', source_basis=selected.collector.source_basis)
        selected.collector.loop_loss_w_k = 1.5
    if mode == "cold_bottom":
        losses = [8., .02, .02, .02]
        selected.method_a_store.layout.heaters_in_priority_order[0].layer = 4
        selected.store.layer_loss_w_k = losses
        for layer, loss in zip(selected.method_a_store.layout.store.layers_bottom_to_top, losses):
            layer.loss_w_k = loss
        selected.collector.incidence_modifier = 0.
    if mode == "integrated_start":
        selected.method_a_store.layout.heaters_in_priority_order[0].layer = 4
        selected.method_a_store.initialization = shared.MethodAInitialization(
            source_basis=basis(), heater_id_by_layer={4:"one physical resistance"})
    ctx = main.context(cfg, selected)
    case = main.coupled_systems(physical, meta, cfg, solar_context=ctx)
    assert case['thermal']['hours_calculated'] == 8760
    assert abs(sum(case['applied_recoveries_kwh']['Z1'])) > 0
    if mode == "inside_loop":
        solar_book = case['systems']['solar_thermal']
        loop_recovery = solar_book['collector_loop_location_audit']['recoverable_to_heated_zone_kwh']
        assert sum(loop_recovery) > 0.
        assert case['applied_recoveries_kwh']['Z1'] == pytest.approx(
            [row['recoverable_to_room_kwh'] + gain for row,gain in zip(solar_book['hourly'],loop_recovery)], abs=1e-6)
    if mode == "cold_bottom":
        native_port = case['physical_input'].zones[0].signed_room_system_heat
        assert native_port is not None
        assert sum(native_port.convective_w) + sum(native_port.radiant_w) < 0.
    if mode == "integrated_start":
        solar_book = case["systems"]["solar_thermal"]
        assert solar_book["initial_stored_heat_kwh"] == pytest.approx(4.35)
        assert solar_book["periodic_cycles"] == 0
    compiled = dict(actual=physical, services=meta,
        configuration_sha256=penb_recovery_binding.digest(cfg.model_dump(mode='json')),
        pipeline_solar_thermal=selected.model_dump(mode='json'))
    proof = penb_recovery_binding.evaluate(cfg, compiled, case)
    assert proof['verified'], proof
    case['systems']['solar_thermal']['annual']['accepted_solar_kwh'] += 1.
    assert not penb_recovery_binding.evaluate(cfg, compiled, case)['verified']


def test_solar_sink_larger_than_zone_gains_uses_native_port_once():
    from backend import epb_building, penb_active_composition
    from test_penb_active_ahu_annual import native

    original, _ = native()
    cfg, _, _ = prepared()
    selected = system(8760, indoor=True)
    selected.method_a_store.thermal_zone_id = 'Z1'
    gains = {'Z1': np.full(8760, -.02)}
    current = main.room_recovery_case(original, gains, cfg, selected)
    active_shape = penb_active_composition.physical_with_ports(
        original,None,gains,cfg,solar_context={'system': selected})
    assert active_shape.model_dump_json() == current.model_dump_json()
    zone = current.zones[0]
    assert zone.hours[744].internal_gains_w == 0.
    assert zone.signed_room_system_heat.convective_w == [-8.]*8760
    assert zone.signed_room_system_heat.radiant_w == [-12.]*8760
    baseline = epb_building.calculate(original,include_hourly=True)
    result = epb_building.calculate(current,include_hourly=True)
    assert result['boundary_flow_audit']['annual']['signed_room_system_heat_net_kwh'] == pytest.approx(-.02*8760)
    assert result['annual_heating_need_kwh'] > baseline['annual_heating_need_kwh']
    with pytest.raises(ValueError,match='dvakrát'):
        main.room_recovery_case(current,gains,cfg,selected)


def test_same_room_preserves_duct_and_solar_source_in_native_heat_balance():
    from backend import epb_building, penb_active_composition, penb_signed_room_heat
    from test_penb_active_ahu_annual import native

    original, _ = native()
    cfg, _, _ = prepared()
    selected = system(8760, indoor=True)
    selected.method_a_store.thermal_zone_id = 'Z1'
    duct_hash = 'd'*64
    duct = dict(source_profile_sha256=duct_hash, source_basis=selected.source_basis,
        role='actual', room_heat_w={'Z1': dict(convective_w=[5.]*8760,radiant_w=[0.]*8760)})
    gains = {'Z1': np.full(8760,-.02)}
    active = dict(bound_supply_by_zone={}, post_AHU_distribution=duct)
    current = penb_active_composition.physical_with_ports(
        original,active,gains,cfg,solar_context={'system':selected})
    zone = current.zones[0]
    assert len(zone.signed_room_system_heat) == 2
    assert penb_signed_room_heat.hour(zone,744) == pytest.approx((-3.,-12.))
    result = epb_building.calculate(current,include_hourly=True)
    flows = result['boundary_flow_audit']['annual']
    assert flows['signed_room_system_heat_net_kwh'] == pytest.approx(-.015*8760)
    audit = result['signed_room_system_heat_audit']['Z1']
    assert {source['source_recipe_sha256'] for source in audit['sources']} == {
        duct_hash, main.digest(selected.model_dump(mode='json'))}
    raw = current.model_dump(mode='json')
    penb_signed_room_heat.strip(raw['zones'][0],duct_hash)
    retained = epb_building.Building.model_validate(raw)
    assert penb_signed_room_heat.hour(retained.zones[0],744) == pytest.approx((-8.,-12.))
    with pytest.raises(ValueError,match='dvakrát'):
        penb_active_composition.physical_with_ports(
            current,active,gains,cfg,solar_context={'system':selected})


def test_bound_method_a_collector_commits_each_interval_once_with_source_tracking():
    s=system(2)
    s.substeps_per_hour=1
    plant=s.method_a_store
    sid='one physical resistance'
    plant.initialization=shared.MethodAInitialization(source_basis=basis(),
        heater_id_by_layer={layer:sid for layer in range(1,5)})
    t=plant.initial_temperatures()
    body=dict(method=shared.tank.METHOD,layout=plant.layout,interval_basis=basis(),
        availability_basis=basis(),boundary_basis=basis(),time_step_hours=1.,
        required_dhw_heat_kwh=[1.,1.],required_heating_heat_kwh=[0.,0.],
        circulation_no_draw_heat_kwh=[0.,0.],solar_heat_kwh=[0.,0.],
        available_source_heat_kwh={sid:[4.,4.]},ambient_c=[10.,10.],
        state_boundary='prescribed_initial_temperatures',initial_layer_temperatures_c=t)
    result=shared.calculate_bound_store(s,body,[200.,0.],[10.,10.])
    first,second=result['hourly']
    assert first['solar_input_kwh']==pytest.approx(.96)
    assert second['solar_input_kwh']==0.
    assert first['layer_temperatures_end_c']==second['layer_temperatures_start_c']
    assert result['maximum_balance_residual_kwh']<1e-10
    assert result['mixed_stock_origin_diagnostic']['complete']
    assert result['mixed_stock_origin_diagnostic']['maximum_source_balance_residual_kwh']<1e-8
    assert result['totals']['heater_input_kwh']>0.
    body['solar_heat_kwh']=[.1,0.]
    with pytest.raises(ValueError,match='bez předepsaných solárních zisků'):
        shared.calculate_bound_store(s,body,[200.,0.],[10.,10.])


def test_bound_collector_follows_unequal_store_intervals_and_keeps_one_state(monkeypatch):
    s=system(1)
    s.substeps_per_hour=1
    plant=s.method_a_store
    sid='one physical resistance'
    plant.initialization=shared.MethodAInitialization(source_basis=basis(),
        heater_id_by_layer={layer:sid for layer in range(1,5)})
    body=dict(method=shared.tank.METHOD,layout=plant.layout,interval_basis=basis(),
        availability_basis=basis(),boundary_basis=basis(),time_step_hours=1.,
        required_dhw_heat_kwh=[1.],required_heating_heat_kwh=[0.],
        circulation_no_draw_heat_kwh=[.1],solar_heat_kwh=[0.],
        available_source_heat_kwh={sid:[4.]},ambient_c=[10.],
        state_boundary='prescribed_initial_temperatures',initial_layer_temperatures_c=plant.initial_temperatures(),
        interval_schedules={1:dict(source_basis=basis(),steps=[
            dict(duration_fraction=.25,dhw_kwh=1.,heating_kwh=0.,circulation_kwh=0.,
                 available_source_heat_kwh={sid:1.}),
            dict(duration_fraction=.5,dhw_kwh=0.,heating_kwh=0.,circulation_kwh=.1,
                 available_source_heat_kwh={sid:2.}),
            dict(duration_fraction=.25,dhw_kwh=0.,heating_kwh=0.,circulation_kwh=0.,
                 available_source_heat_kwh={sid:1.})])})
    original=shared.collector_interval
    temperatures=[]
    def observe(system,previous,previous_return,*args,**kwargs):
        row=original(system,previous,previous_return,*args,**kwargs)
        temperatures.append((previous_return,row['collector']['return_c']))
        return row
    monkeypatch.setattr(shared,'collector_interval',observe)
    result=shared.calculate_bound_store(s,body,[200.],[10.])
    hour=result['hourly'][0]
    parts=hour['subintervals']
    assert [row['solar_input_kwh'] for row in parts]==pytest.approx([.24,.48,.24])
    assert hour['collector']['collector_kwh']==pytest.approx(.96)
    assert len(temperatures)==3
    assert [row[0] for row in temperatures[1:]]==[row[1] for row in temperatures[:-1]]
    assert hour['collector']['pump_runtime_h']==pytest.approx(1.)
    assert hour['dhw_output_kwh']==pytest.approx(1.)
    assert hour['circulation_output_kwh']==pytest.approx(.1)
    assert parts[0]['layer_temperatures_end_c']==parts[1]['layer_temperatures_start_c']
    assert parts[1]['layer_temperatures_end_c']==parts[2]['layer_temperatures_start_c']
    assert result['maximum_balance_residual_kwh']<1e-10


def test_single_step_solar_heat_pump_accepts_only_matching_hourly_cycling():
    from test_penb_heat_pump_map import condition, matrix, profile

    raw=system(1).model_dump(mode='json')
    raw.update(substeps_per_hour=1,layout='integrated_solar_declared_sources_DHW_MethodA')
    store=raw['method_a_store']
    sid='one physical resistance'
    store.update(heater_conversion='declared_fixed_output_carrier_conversion',source_conversions={})
    store['initialization']=dict(source_basis=basis(),heater_id_by_layer={i:sid for i in range(1,5)})
    product=matrix()
    product['condenser_outlet_c']=[50.,65.]
    state=dict(condition(source=5.,sink=65.),included_auxiliary_kw=0.,minimum_continuous_load_ratio=.001)
    heat_pump=profile().model_dump(mode='json')
    heat_pump.update(scope='dedicated_dhw_store_continuous_modulation_no_cycling',points=None,
        performance_map=product,operating_conditions=[state]*8760)
    store['heat_pump_profiles']={sid:heat_pump}
    baseline=shared.calculate(raw,[1.],[50.],[10.],[10.])
    q=baseline['hourly'][0]['source_carrier_accounting'][sid]['thermal_output_kwh']
    assert 0.<q<4.
    heat_pump.update(scope='dedicated_dhw_store_with_documented_cycling_intervals',
        operating_conditions=[state|dict(minimum_continuous_load_ratio=(1.+q/4.)/2)]+[state]*8759,
        cycling_intervals={1:dict(source_basis=basis(),heat_to_store_kwh=q,electricity_input_kwh=q*.4,
            nonrecoverable_generation_loss_kwh=q*.05)})
    result=shared.calculate(raw,[1.],[50.],[10.],[10.])
    item=result['hourly'][0]['source_carrier_accounting'][sid]
    assert item['heat_pump_subintervals'][0]['operation_mode']=='documented_cycling_subinterval'
    assert item['carrier_input_kwh']==pytest.approx(q*.4)
    assert item['environment_kwh']==pytest.approx(q*.65)
    raw['substeps_per_hour']=2
    with pytest.raises(ValueError,match='jen v nedělené hodině'):
        shared.calculate(raw,[1.],[50.],[10.],[10.])
