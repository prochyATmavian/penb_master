import numpy as np
import pytest

from backend import penb_stratified_dhw as dhw
from test_penb_stratified_store15316 import basis, heater, layout


def configuration():
    n = dhw.YEAR
    store = layout([heater('gas',2,4,False,True),heater('rod',2,4,False,True)])
    for layer in store.store.layers_bottom_to_top:
        layer.loss_w_k = .25
    conversion = dict(source_basis=basis(),
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')
    return dhw.StoreInput(method=dhw.METHOD,layout=store,
        initialization=dict(source_basis=basis(),heater_id_by_layer={2:'gas'}),
        interval_basis=basis(),availability_basis=basis(),ambient_basis=basis(),
        ambient_temperature_c=[10.]*n,
        available_fraction={'gas':[1.]*(n//2)+[0.]*(n//2),'rod':[0.]*(n//2)+[1.]*(n//2)},
        conversions={'gas':dict(conversion,carrier='gas',efficiency_to_store_ports=.8,external_active_auxiliary_w=40),
            'rod':dict(conversion,carrier='electricity',efficiency_to_store_ports=1.,external_active_auxiliary_w=0)})


def test_standalone_DHW_keeps_stock_gas_electricity_and_auxiliary_separate():
    s = configuration()
    need = [.4,.6]*(dhw.YEAR//2)
    result = dhw.evaluate(s,need)
    book = result['physical_book']
    assert len(book['hourly']) == dhw.YEAR
    assert book['opening_storage_kwh'] == pytest.approx(5.8)
    assert book['hourly'][0]['dhw_output_kwh'] == pytest.approx(.4)
    assert book['totals']['dhw_output_kwh'] == pytest.approx(sum(need))
    origin=book['draw_origin']
    assert origin['exclusive_stock_kwh_by_source']['gas'] > 0.
    assert origin['exclusive_stock_kwh_by_source']['rod'] == 0.
    assert origin['unresolved_stock_kwh'] > 0.
    diagnostic=book['mixed_stock_origin_diagnostic']
    assert diagnostic['complete'] and not diagnostic['used_for_statutory_coverage']
    assert diagnostic['maximum_source_balance_residual_kwh']<1e-7
    assert diagnostic['withdrawn_kwh_by_source']['rod']>0.
    assert (sum(diagnostic['withdrawn_kwh_by_source'].values())+
        diagnostic['withdrawn_other_heat_kwh']+
        sum(origin['direct_correction_kwh_by_source'].values()))==pytest.approx(sum(need))
    gas_heat, rod_heat = (book['source_heat_totals_kwh'][key] for key in ('gas','rod'))
    assert gas_heat > 0 and rod_heat > 0
    assert result['carriers']['gas'].sum() == pytest.approx(gas_heat/.8)
    assert result['carriers']['electricity'].sum() == pytest.approx(rod_heat)
    assert result['auxiliary'].sum() == pytest.approx(gas_heat/4*.040)
    assert result['carriers']['gas'][0] == result['carriers']['electricity'][0] == 0.
    assert not np.any(result['carriers']['gas'][dhw.YEAR//2:])
    assert not np.any(result['carriers']['electricity'][:dhw.YEAR//2])
    assert gas_heat + rod_heat == pytest.approx(
        sum(need) + book['totals']['signed_loss_kwh'] +
        book['closing_storage_kwh'] - book['opening_storage_kwh'])


def test_standalone_DHW_refuses_unmet_service_and_unbound_recovery():
    s = configuration()
    with pytest.raises(ValueError,match='8 760'):
        dhw.evaluate(s,[1.])
    for key in s.available_fraction:
        s.available_fraction[key] = [0.]*dhw.YEAR
    with pytest.raises(ValueError, match=r'nepokryly.*Hodina [1-9][0-9]*: potřeba 0\.3 kWh, dodáno .* kWh'):
        dhw.evaluate(s,[.3]*dhw.YEAR)
    s.layout.store.recoverable_fraction = .1
    with pytest.raises(ValueError,match='port tepelné zóny'):
        dhw.StoreInput.model_validate(s.model_dump(mode='json'))


def test_project_services_dispatch_stratified_dhw_before_photovoltaics():
    from backend import penb_pipeline_services
    from backend.penb_assessment_models import Generator, HotWater, Photovoltaic
    from test_penb_assessment import service_fixture

    cfg, services, thermal = service_fixture()
    cfg.hot_water = HotWater(storage_l=200, hot_c=50, cold_c=10, pipe_length_m=0,
        generator=Generator(performance=1, distribution_efficiency=1,
            emission_efficiency=1, auxiliary_active_w=0))
    cfg.stratified_dhw_store = configuration()
    cfg.pv = Photovoltaic(capacity_kwp=3, performance_ratio=1)
    services['pv_irradiation_w_m2'] = [0.] * (dhw.YEAR // 2) + [1000.] * (dhw.YEAR // 2)
    need = [0., .6] * (dhw.YEAR // 2)
    services['zones']['z']['dhw_l'] = [v * 3600 / (4.18 * 40) for v in need]
    for hour in thermal['hourly']:
        hour['zones']['z']['power_w'] = 0.

    result = penb_pipeline_services.calculate(thermal, services, cfg)
    book = result['stratified_dhw_store']
    assert book['totals']['dhw_output_kwh'] == pytest.approx(sum(need))
    assert result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] == 0.
    assert result['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(
        book['source_carrier_accounting']['gas']['carrier_input_kwh'])
    assert result['carrier_end_uses_kwh']['electricity']['dhw'] == pytest.approx(
        book['source_carrier_accounting']['gas']['auxiliary_electricity_kwh'])
    assert result['carrier_end_uses_kwh']['onsite_solar']['dhw'] == pytest.approx(
        book['source_carrier_accounting']['rod']['carrier_input_kwh'])
    assert result['stratified_dhw_unallocated_generator_input_kwh'] == pytest.approx(sum(
        row['carrier_input_kwh'] for source in book['source_carrier_accounting'].values()
        for row, demand in zip(source['intervals'], need) if demand == 0.))
    assert result['maximum_carrier_use_balance_error_kwh'] < 1e-9

    reference = penb_pipeline_services.calculate(thermal, services, cfg, reference=True)
    assert 'stratified_dhw_store' not in reference
    assert reference['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] > 0.

    with pytest.raises(ValueError, match='vyžaduje skutečnou aktivní VZT nebo kogeneraci'):
        penb_pipeline_services.calculate(thermal, services, cfg, solar_context=object())

    cfg.hot_water.storage_l = 100
    with pytest.raises(ValueError, match='doloženému objemu'):
        penb_pipeline_services.calculate(thermal, services, cfg)


def test_section_G_reports_documented_sources_from_the_store_book():
    from backend import penb_document_contract as contract, penb_equipment_metadata as metadata
    from test_penb_equipment_metadata import configuration as report_configuration, generator, put

    cfg = report_configuration()
    cfg['stratified_dhw_store'] = configuration().model_dump(mode='json')
    put(cfg, generators=[
        generator('stratified_dhw_store', source_id='gas', nominal_output_kw=12.),
        generator('stratified_dhw_store', source_id='rod', kind='resistance',
                  carrier='electricity', nominal_output_kw=6.),
    ])
    records = metadata.reporting_records(cfg)
    equipment = metadata.source_rows(cfg, records)
    sources = [r for r in equipment if 'dhw' in r['services']]
    assert [(r['source_id'], r['nominal_output_kw'], r['generation_factors']['dhw'])
            for r in sources] == [('gas', 12., .8), ('rod', 6., 1.)]
    assert not any(r['missing_fields'] for r in sources)
    undocumented = metadata.source_rows(cfg, {})
    assert all(r['missing_fields'] == ['nominal_output_kw', 'kind']
               for r in undocumented if 'dhw' in r['services'])

    zones = {z: dict(mechanical_flow_m3_h=[0]*8760, dhw_l=[1]*8760,
                     lighting_kwh=[0]*8760) for z in cfg['zones']}
    port = dict(version='current-service-document-operands-v1',
                configuration_sha256=contract.digest(cfg), zones=zones,
                payload_sha256=contract.digest(zones),
                hot_water={k:cfg['hot_water'][k] for k in ('enabled', 'hot_c', 'cold_c')})
    book = dict(source_heat_totals_kwh={'gas':78.4, 'rod':107.}, source_carrier_accounting={
        'gas': dict(carrier='gas', carrier_input_kwh=98.),
        'rod': dict(carrier='electricity', carrier_input_kwh=107.),
    })
    result = dict(document_operands=port, cases={'actual':dict(
        thermal={}, systems=dict(end_uses={'lighting':0.}, stratified_dhw_store=book))})
    presentation = dict(systems=dict(equipment_sources=equipment, services=[
        dict(service='dhw', present=True)]), metadata=dict(template_facts={
        'dhw_distribution_storage_efficiency':dict(value=.83, source_basis=basis())}))

    formal, _ = contract.formal_data(result, cfg, presentation)
    rows = formal['G']['services']
    assert [(r['id'], r['kind'], r['generator_input_kwh']) for r in rows] == [
        ('gas', 'boiler', 98.), ('rod', 'resistance', 107.)]
    assert all(r['coverage_percent'] is None and r['distribution_storage_efficiency'] == .83 for r in rows)

    from copy import deepcopy
    one_cfg=deepcopy(cfg)
    one_cfg['stratified_dhw_store']['conversions'].pop('rod')
    one_cfg['stratified_dhw_store']['layout']['heaters_in_priority_order'].pop()
    one_cfg['document_data']['equipment_metadata']['generators'].pop()
    one_result=deepcopy(result)
    one_result['document_operands']['configuration_sha256']=contract.digest(one_cfg)
    one_systems=one_result['cases']['actual']['systems']
    one_systems['dhw_aggregate_loss_audit']=dict(annual_pipe_loss_kwh=0.)
    one_book=one_systems['stratified_dhw_store']
    one_book['source_carrier_accounting'].pop('rod')
    one_book['source_heat_totals_kwh'].pop('rod')
    one_book['totals']=dict(dhw_output_kwh=formal['G']['dhw_useful_kwh'],dhw_shortfall_kwh=0.,
                            ambient_heat_gain_kwh=0.,solar_input_kwh=0.)
    one_presentation=deepcopy(presentation)
    one_presentation['systems']['equipment_sources']=metadata.source_rows(
        one_cfg,metadata.reporting_records(one_cfg))
    one_formal,_=contract.formal_data(one_result,one_cfg,one_presentation)
    assert one_formal['G']['services'][0]['coverage_percent']==100.
    one_book['totals']['ambient_heat_gain_kwh']=1.
    one_formal,_=contract.formal_data(one_result,one_cfg,one_presentation)
    assert one_formal['G']['services'][0]['coverage_percent'] is None
    one_book['totals']['ambient_heat_gain_kwh']=0.
    one_book['totals']['dhw_output_kwh']+=1.
    one_formal,missing=contract.formal_data(one_result,one_cfg,one_presentation)
    assert not one_formal['G']['services']
    assert any('G.stratified_DHW.draw_port' in r['reason'] for r in missing)

    capped_cfg=deepcopy(cfg)
    zone=next(iter(capped_cfg['zones']))
    capped_cfg['zones'][zone]['residential']=True
    capped_result=deepcopy(result)
    capped_result['document_operands']['configuration_sha256']=contract.digest(capped_cfg)
    capped_port=capped_result['document_operands']
    for zid, values in capped_port['zones'].items():
        if zid!=zone:
            values['dhw_l']=[0]*8760
    capped_port['payload_sha256']=contract.digest(capped_port['zones'])
    capped_systems=capped_result['cases']['actual']['systems']
    capped_systems['dhw_aggregate_loss_audit']=dict(annual_pipe_loss_kwh=0.)
    capped_book=capped_systems['stratified_dhw_store']
    capped_book['opening_storage_kwh']=0.
    water=capped_cfg['hot_water']
    useful=8760*4.18*(water['hot_c']-water['cold_c'])/3600
    capped_book['totals']=dict(dhw_output_kwh=useful,dhw_shortfall_kwh=0.)
    capped_book['source_heat_totals_kwh']={'gas':useful*.3,'rod':useful}
    capped_book['source_carrier_accounting']['gas']['carrier_input_kwh']=useful*.3/.8
    capped_book['source_carrier_accounting']['rod']['carrier_input_kwh']=useful
    capped_presentation=deepcopy(presentation)
    proof=dict(source_basis=basis(),allocation_basis=basis(),zone_id=zone,
        store_result_sha256=contract.digest(capped_book),primary_source_id='rod',
        supplemental_categories={'gas':'local_manual_combustion'},
        useful_heat_kwh_by_source={'gas':useful*.2,'rod':useful*.8})
    capped_presentation['metadata']['template_facts']['stratified_dhw_coverage']=proof
    capped_formal,_=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    capped_rows={r['id']:r for r in capped_formal['G']['services']}
    assert capped_rows['gas']['coverage_percent']==pytest.approx(20.)
    assert capped_rows['gas']['supplemental_maximum_percent']==20.
    assert capped_rows['rod']['coverage_percent']==pytest.approx(80.)
    for category, maximum in [('local_automatic_combustion',30.),('other_combined_fixed_row',70.)]:
        proof['supplemental_categories']['gas']=category
        capped_formal,_=contract.formal_data(capped_result,capped_cfg,capped_presentation)
        capped_rows={r['id']:r for r in capped_formal['G']['services']}
        assert capped_rows['gas']['supplemental_maximum_percent']==maximum
    proof['supplemental_categories']['gas']='local_manual_combustion'
    proof['useful_heat_kwh_by_source']={'gas':useful*.21,'rod':useful*.79}
    capped_formal,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert not capped_formal['G']['services']
    assert any('maximum tabulky A.1' in r['reason'] for r in missing)
    proof['store_result_sha256']='f'*64
    _,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert any('jiné fyzické bilanci' in r['reason'] for r in missing)
    capped_book['draw_origin']=dict(direct_correction_kwh_by_source={'gas':useful*.18,'rod':0.},
        exclusive_stock_kwh_by_source={'gas':0.,'rod':useful*.5},
        unresolved_stock_kwh=useful*.32)
    proof['store_result_sha256']=contract.digest(capped_book)
    proof['useful_heat_kwh_by_source']={'gas':useful*.15,'rod':useful*.85}
    _,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert any('původem odebraného tepla' in r['reason'] for r in missing)

    proof['supplemental_categories']['gas']='other_combined_runtime_power'
    proof['useful_heat_kwh_by_source']={'gas':useful*.2,'rod':useful*.8}
    gas=capped_book['source_carrier_accounting']['gas']
    runtime=useful*.3/4
    gas['intervals']=[dict(interval=i,active_runtime_h=runtime/8760,
                           carrier_input_kwh=gas['carrier_input_kwh']/8760)
                      for i in range(1,8761)]
    proof['store_result_sha256']=contract.digest(capped_book)
    capped_formal,_=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    gas_row=next(r for r in capped_formal['G']['services'] if r['id']=='gas')
    assert gas_row['coverage_percent']==pytest.approx(20.)
    assert gas_row['supplemental_active_runtime_h']==pytest.approx(runtime)
    assert gas_row['supplemental_generated_heat_kwh']==pytest.approx(useful*.3)
    assert 'supplemental_maximum_percent' not in gas_row
    gas['intervals'][0]['active_runtime_h']*=2
    proof['store_result_sha256']=contract.digest(capped_book)
    _,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert any('runtime_power_hour' in r['reason'] for r in missing)
    proof['supplemental_categories']['gas']='hourly_bivalent_heat_pump'
    _,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert any('fyzicky přiřazený hodinový odběr' in r['reason'] for r in missing)

    automatic=dict(source_basis=basis(),zone_id=zone,primary_source_id='rod',
        allocation_method='closed_physical_draw',supplemental_categories={'gas':'local_manual_combustion'})
    capped_presentation['metadata']['template_facts']['stratified_dhw_coverage']=automatic
    _,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert any('celý fyzicky přiřazený odběr' in r['reason'] for r in missing)
    capped_book['draw_origin'].update(
        exclusive_stock_kwh_by_source={'gas':0.,'rod':useful*.82},unresolved_stock_kwh=0.)
    capped_formal,_=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    gas_row=next(r for r in capped_formal['G']['services'] if r['id']=='gas')
    assert gas_row['coverage_percent']==pytest.approx(18.)
    assert gas_row['coverage_origin']=='closed_physical_draw'
    assert gas_row['coverage_store_result_sha256']==contract.digest(capped_book)

    other=next(z for z in capped_cfg['zones'] if z!=zone)
    capped_cfg['zones'][other]['residential']=False
    capped_port['zones'][other]['dhw_l']=[2]*8760
    capped_port['payload_sha256']=contract.digest(capped_port['zones'])
    capped_port['configuration_sha256']=contract.digest(capped_cfg)
    capped_book.pop('draw_origin')
    capped_book['totals']['dhw_output_kwh']=3*useful
    capped_book['source_heat_totals_kwh']={'gas':2*useful,'rod':2*useful}
    capped_book['source_carrier_accounting']['gas']['carrier_input_kwh']=2*useful/.8
    capped_book['source_carrier_accounting']['rod']['carrier_input_kwh']=2*useful
    multi=dict(source_basis=basis(),allocation_basis=basis(),primary_source_id='rod',
        store_result_sha256=contract.digest(capped_book),
        supplemental_categories={'gas':'local_manual_combustion'},
        useful_heat_kwh_by_zone_and_source={
            zone:{'gas':.2*useful,'rod':.8*useful},
            other:{'gas':useful,'rod':useful},
        })
    capped_presentation['metadata']['template_facts']['stratified_dhw_coverage']=multi
    capped_formal,_=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    gas_row=next(r for r in capped_formal['G']['services'] if r['id']=='gas')
    assert gas_row['coverage_percent']==pytest.approx(40.)
    assert gas_row['coverage_percent_by_zone']==pytest.approx({zone:20.,other:50.})
    assert gas_row['supplemental_limit_zone_ids']==[zone]
    multi['useful_heat_kwh_by_zone_and_source'][zone]={'gas':.25*useful,'rod':.75*useful}
    multi['useful_heat_kwh_by_zone_and_source'][other]={'gas':0.,'rod':2*useful}
    _,missing=contract.formal_data(capped_result,capped_cfg,capped_presentation)
    assert any('maximum tabulky A.1' in r['reason'] for r in missing)

    book['source_carrier_accounting']['rod']['carrier'] = 'gas'
    formal, missing = contract.formal_data(result, cfg, presentation)
    assert not formal['G']['services']
    assert any('Energonositel zdroje' in r['reason'] for r in missing)

    book['source_carrier_accounting']['rod'].update(carrier='electricity', carrier_input_kwh=150.)
    formal, missing = contract.formal_data(result, cfg, presentation)
    assert not formal['G']['services']
    assert any('heat_at_store_ports' in r['reason'] for r in missing)

    cfg['document_data']['equipment_metadata']['generators'][1]['kind'] = 'heat_pump'
    with pytest.raises(ValueError, match='Druh nebo energonositel'):
        metadata.reporting_records(cfg)


def test_stratified_store_keeps_no_draw_circulation_separate_and_recovers_pipe_heat():
    from backend import penb_pipeline_services
    from backend.penb_assessment_models import Generator, HotWater
    from test_penb_assessment import service_fixture
    from test_penb_foreign_methods import water_distribution

    cfg, services, thermal = service_fixture()
    cfg.hot_water = HotWater(storage_l=200, hot_c=50, cold_c=10, pipe_length_m=0,
        generator=Generator(performance=1, distribution_efficiency=1,
            emission_efficiency=1, auxiliary_active_w=0))
    cfg.stratified_dhw_store = configuration()
    network = water_distribution()
    network.stubs = []
    network.hot_water_c = 50.
    network.circulation[0].mean_water_c = 50.
    network.circulation[0].off_mean_water_c = 20.
    hours = [.5, 0.] * (dhw.YEAR//2)
    network.circulation[0].operating_hours = hours
    network.pump.operating_hours = hours
    cfg.dhw_distribution = network
    services['zones']['z']['dhw_l'] = [0., 10.] * (dhw.YEAR//2)
    for hour in thermal['hourly']:
        hour['zones']['z'].update(power_w=0., air_temperature_c=20.)

    result = penb_pipeline_services.calculate(thermal, services, cfg)
    store = result['stratified_dhw_store']
    pipe_loss = .2 * 12 * 30 * .5 / 1000
    pump = .020 * .5
    assert store['hourly'][0]['circulation_output_kwh'] == pytest.approx(pipe_loss - pump*.5)
    assert store['hourly'][0]['drawn_volume_l'] == 0.
    assert store['hourly'][1]['circulation_output_kwh'] == 0.
    assert store['hourly'][1]['dhw_output_kwh'] == pytest.approx(10 * 4.18 * 40 / 3600)
    assert result['recoverable_zone_kwh']['z'][0] == pytest.approx(pipe_loss + pump*.25)
    assert result['dhw_distribution']['annual_flows_kwh']['auxiliary_electricity_kwh'] == pytest.approx(pump*4380)
    assert result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] == 0.

    stub = water_distribution().stubs[0]
    stub.taps_per_hour = [0., 1.] * (dhw.YEAR//2)
    network.stubs = [stub]
    result = penb_pipeline_services.calculate(thermal, services, cfg)
    stub_loss = .001 * 990 * .001163 * 30
    store = result['stratified_dhw_store']
    assert store['hourly'][0]['circulation_output_kwh'] == pytest.approx(pipe_loss - pump*.5)
    assert store['hourly'][1]['dhw_output_kwh'] == pytest.approx(10 * 4.18 * 40 / 3600 + stub_loss)
    assert result['recoverable_zone_kwh']['z'][1] == pytest.approx(stub_loss)

    stub.taps_per_hour = 1.
    with pytest.raises(ValueError, match='souběžný odběr TV'):
        penb_pipeline_services.calculate(thermal, services, cfg)
    stub.taps_per_hour = [0., 1.] * (dhw.YEAR//2)

    network.circulation[0].operating_hours = .5
    with pytest.raises(ValueError, match='rovnice 23 platí mimo odběr'):
        penb_pipeline_services.calculate(thermal, services, cfg)


    # One measured hour contains a draw first, then a separate return-loop run.
    network.circulation[0].operating_hours = [.5, .5, *hours[2:]]
    schedule = dhw.tank.DrawCirculationSplit(source_basis=basis(), first_duration_fraction=.5,
        draw_first=True, first_available_heat_kwh={'gas':2., 'rod':0.})
    cfg.stratified_dhw_store.draw_circulation_splits = {2:schedule}
    result = penb_pipeline_services.calculate(thermal, services, cfg)
    book = result['stratified_dhw_store']
    row = book['hourly'][1]
    first, second = row['subintervals']
    assert first['duration_h'] == second['duration_h'] == .5
    assert first['dhw_output_kwh'] == pytest.approx(10 * 4.18 * 40 / 3600 + stub_loss)
    assert first['circulation_output_kwh'] == second['drawn_volume_l'] == 0.
    assert second['circulation_output_kwh'] == pytest.approx(pipe_loss)
    assert first['layer_temperatures_end_c'] == second['layer_temperatures_start_c']
    assert row['heater_input_kwh'] == pytest.approx(first['heater_input_kwh'] + second['heater_input_kwh'])
    assert row['balance_residual_kwh'] == pytest.approx(0.,abs=1e-10)
    schedule.first_available_heat_kwh['gas'] = 2.1
    with pytest.raises(ValueError, match='rozpočet nebo výkon'):
        penb_pipeline_services.calculate(thermal, services, cfg)


    schedule.first_available_heat_kwh['gas'] = 2.
    network.circulation[0].operating_hours[1] = .75
    with pytest.raises(ValueError, match='přesahuje délku dílčího kroku'):
        penb_pipeline_services.calculate(thermal, services, cfg)


def _combined_test_configuration(gas_mode):
    s=configuration()
    for heater in s.layout.heaters_in_priority_order:
        heater.serves_heating=True
    s.layout.heating_connection_layer=2
    raw=s.model_dump(mode='json')
    raw.update(method=dhw.COMBINED_METHOD,charge_control_basis=basis(),
        charge_service_by_source={'gas':[gas_mode]*4380+['off']*4380,
                                  'rod':['off']*4380+['dhw']*4380})
    return dhw.CombinedStoreInput.model_validate(raw)


@pytest.mark.parametrize("with_chp,with_solar,combined", [(False,False,False),(True,False,False),(True,False,True),(True,True,True),(False,True,False),(False,False,True),(False,True,True)])
def test_native_annual_ahu_and_independent_dhw_store_share_electrical_accounting(with_chp,with_solar,combined):
    from backend import penb_active_coupling, penb_active_systems
    from backend.penb_assessment_models import Generator, HotWater, Photovoltaic
    from test_penb_active_combinations import attach_CHP, source

    cfg, compiled, active = source(dhw=False)
    cfg.hot_water = HotWater(storage_l=200, hot_c=50, cold_c=10, pipe_length_m=0,
        generator=Generator(performance=1, distribution_efficiency=1,
            emission_efficiency=1, auxiliary_active_w=0))
    if combined:
        cfg.heating=cfg.hot_water.generator.model_copy()
        cfg.combined_stratified_store=_combined_test_configuration('heating')
    else:
        cfg.stratified_dhw_store = configuration()
    cfg.pv = Photovoltaic(capacity_kwp=3, performance_ratio=1)
    services = compiled['services']
    services['zones']['Z1']['dhw_l'] = [10.] * dhw.YEAR
    services['pv_irradiation_w_m2'] = [0.] * (dhw.YEAR//2) + [1000.] * (dhw.YEAR//2)
    active.ahu['actual'].services_sha256 = penb_active_systems.digest(services)
    if with_chp:
        active = attach_CHP(active, compiled['actual'], services,
            capacity=.15 if combined else 4.,backup=combined)
        active.chp_backup['actual'].dhw = 'absent'
        active.chp['actual'].heat_service_priority = ['heating']
        active.chp['actual'].electrical_service_priority = ['dhw', 'lighting', 'ventilation',
            'heating', 'cooling', 'humidity']
    solar_context=None
    if with_solar:
        from test_penb_solar_thermal_hourly import spec
        solar_context=dict(system=spec(serve_dhw=False),irradiance=[650.]*dhw.YEAR,
            outdoor=[12.]*dhw.YEAR,source={'fixture':'prescribed solar plane'})
    result = penb_active_coupling.coupled_systems(compiled['actual'], services, cfg,
        active_systems=active,solar_context=solar_context)
    systems = result['systems']
    store = systems['combined_stratified_store' if combined else 'stratified_dhw_store']
    assert systems['active_systems_source_ports']['active_AHU']['all_requested_states_met']
    assert systems['end_uses']['ventilation'] > 0.
    assert systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] == 0.
    assert store['totals']['dhw_output_kwh'] == pytest.approx(10 * 4.18 * 40 / 3600 * dhw.YEAR)
    gas=systems['carrier_end_uses_kwh']['gas']
    if combined:
        assert gas['heating']>0.
        if with_chp:
            residual=systems['CHP_annual_physical']['backup_heat_by_service_kwh']['heating']
            assert store['totals']['heating_output_kwh']==pytest.approx(sum(residual))
            assert sum(residual)>0.
        else:
            assert store['totals']['heating_output_kwh']>result['thermal']['annual_heating_need_kwh']
    retained_chp = systems['CHP_national_accounting']['annual']['retained_CHP_fuel_lhv_kwh'] if combined and with_chp else 0.
    assert gas['dhw']+(gas['heating'] if combined else 0.)-retained_chp == pytest.approx(
        store['source_carrier_accounting']['gas']['carrier_input_kwh'])
    if with_chp:
        chp = systems['CHP_annual_physical']
        assert set(chp['CHP_heat_by_service_kwh']) == {'heating'}
        own = sum(chp['CHP_electricity_by_service_kwh']['dhw'])
        assert own > 0.
        gross = store['source_carrier_accounting']['rod']['carrier_input_kwh']
        if combined:
            gas_intervals=store['combined_source_service_accounting']['sources']['gas']['intervals']
            gross += sum(r['by_service']['dhw']['auxiliary_electricity_kwh'] for r in gas_intervals)
        else:
            gross += store['source_carrier_accounting']['gas']['auxiliary_electricity_kwh']
        ledger = systems['carrier_end_uses_kwh']
        assert sum(chp['residual_EPBelectric_by_service_kwh']['dhw']) == pytest.approx(gross-own)
        assert ledger['onsite_solar']['dhw'] > 0.
        assert ledger['onsite_solar']['dhw'] <= gross-own
        assert ledger['onsite_solar']['dhw'] + ledger['electricity']['dhw'] == pytest.approx(gross)
        from backend import penb_pipeline_services, penb_protocol_acceptance
        table = penb_protocol_acceptance.systems_table(dict(
            configuration=cfg.model_dump(mode='json'), cases={'actual':result}))
        assert {r['source_id'] for r in table['equipment_sources'] if 'dhw' in r['services']} == {'gas','rod'}
        if combined:
            from backend import penb_document_contract as contract
            report_cfg=cfg.model_dump(mode='json')
            zones=services['zones']
            document=dict(cases={'actual':result},document_operands=dict(
                version='current-service-document-operands-v1',zones=zones,
                configuration_sha256=contract.digest(report_cfg),payload_sha256=contract.digest(zones),
                hot_water={k:report_cfg['hot_water'][k] for k in ('enabled','hot_c','cold_c')}))
            presentation=dict(systems=table,metadata=dict(template_facts={
                'combined_store_heating_distribution_storage_efficiency':dict(value=.8,source_basis=basis()),
                'dhw_distribution_storage_efficiency':dict(value=.85,source_basis=basis())}))
            formal,_=contract.formal_data(document,report_cfg,presentation)
            rows=formal['G']['services']
            chp_row,=[r for r in rows if r['kind']=='cogeneration']
            assert chp_row['service']=='heating' and chp_row['coverage_percent'] is None
            assert chp_row['generator_input_kwh']==pytest.approx(chp['annual']['fuel_input_lhv_kwh'])
            for sid,source in store['source_carrier_accounting'].items():
                assert sum(r['generator_input_kwh'] for r in rows if r['id']==sid)==pytest.approx(source['carrier_input_kwh'])
            useful=result['thermal']['annual_heating_need_kwh']
            solar=systems.get('solar_thermal')
            solar_heat=min(useful,solar['heating_outlet_kwh_by_zone']['Z1']) if solar else 0.
            chp_heat=min(useful-solar_heat,sum(chp['CHP_heat_by_service_kwh']['heating']))
            shares={'gas':useful-solar_heat-chp_heat,'rod':0.,chp['system_id']:chp_heat}
            if solar:
                shares['solar_thermal']=solar_heat
            proof=dict(source_basis=basis(),store_result_sha256=contract.digest(store),
                chp_result_sha256=contract.digest(chp),
                solar_result_sha256=contract.digest(solar) if solar else None,
                useful_heat_kwh_by_zone_and_source={'Z1':shares})
            presentation['metadata']['template_facts']['combined_store_heating_coverage']=proof
            formal,missing=contract.formal_data(document,report_cfg,presentation)
            heating={r['id']:r for r in formal['G']['services'] if r['service']=='heating'}
            assert heating.keys()==shares.keys(), [r for r in missing if r['section']=='G']
            assert {sid:r['coverage_percent'] for sid,r in heating.items()}==pytest.approx(
                {sid:100.*q/useful for sid,q in shares.items()})
            if solar:
                assert solar_heat>0.
                assert heating['solar_thermal']['generator_input_kwh']==pytest.approx(solar['annual']['heating_kwh'])
                proof['solar_result_sha256']='0'*64
                error='jinému výpočtu solární termiky'
            else:
                proof['chp_result_sha256']='0'*64
                error='jinému výpočtu zásobníku nebo kogenerace'
            _,missing=contract.formal_data(document,report_cfg,presentation)
            assert any(error in r['reason'] for r in missing)
            no_backup=active.model_copy(deep=True)
            no_backup.chp_backup['actual'].heating='absent'
            with pytest.raises(ValueError,match='unserved heating heat|výslovně doložený záložní zdroj kogenerace'):
                penb_pipeline_services.calculate(result['thermal'],services,cfg,
                    case=result['physical_input'],active_systems=no_backup,solar_context=solar_context)
        active.chp['actual'].heat_service_priority.append('dhw')
        with pytest.raises(ValueError, match='oddělenými tepelnými zdroji'):
            penb_pipeline_services.calculate(result['thermal'], services, cfg,
                case=result['physical_input'], active_systems=active)
    else:
        assert systems['carrier_end_uses_kwh']['onsite_solar']['dhw'] == pytest.approx(
            store['source_carrier_accounting']['rod']['carrier_input_kwh'])
    assert systems['carrier_end_uses_kwh']['onsite_solar']['ventilation'] > 0.
    if with_solar:
        assert systems['carrier_end_uses_kwh']['onsite_solar_thermal']['heating']>0.
        assert systems['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw']==0.
        assert systems['solar_thermal']['original_DHW_generator_need_kwh']==systems['solar_thermal']['residual_DHW_generator_need_kwh']
        if combined:
            solar=systems['solar_thermal']
            chp_heat = (sum(systems['CHP_annual_physical']['CHP_heat_by_service_kwh']['heating'])
                        if with_chp else 0.)
            assert store['totals']['heating_output_kwh']+chp_heat==pytest.approx(
                solar['residual_H_generator_need_kwh']+
                systems['active_systems_source_ports']['heating_coil_generator_need_kwh'])
    assert systems['maximum_carrier_use_balance_error_kwh'] < 1e-9


@pytest.mark.parametrize('combined',[False,True])
def test_native_selected_cooling_and_independent_dhw_share_pv_without_mixing_demands(combined):
    from backend import epb_building, penb_pipeline_services
    from backend.penb_assessment_models import Generator, HotWater, Photovoltaic
    from test_penb_assessment import service_fixture
    from test_penb_pipeline_technologies import basis as cooling_basis, native_case, profile

    cfg, services, _ = service_fixture()
    case = native_case()
    case.zones = case.zones[:1]
    services['zones']['Z1'] = services['zones'].pop('z')
    services['zones']['Z1'].update(dhw_l=[10.] * dhw.YEAR, residential=False)
    services['pv_irradiation_w_m2'] = [1000.] * 2 + [0.] * (dhw.YEAR//2-2) + [1000.] * (dhw.YEAR//2)
    cfg.hot_water = HotWater(storage_l=200, hot_c=50, cold_c=10, pipe_length_m=0,
        generator=Generator(performance=1, distribution_efficiency=1,
            emission_efficiency=1, auxiliary_active_w=0))
    if combined:
        cfg.heating=cfg.hot_water.generator.model_copy()
        cfg.combined_stratified_store=_combined_test_configuration('dhw')
    else:
        cfg.stratified_dhw_store = configuration()
    cfg.pv = Photovoltaic(capacity_kwp=8, performance_ratio=1)
    thermal = epb_building.calculate(case, include_hourly=True)
    cooling = profile(case, services).model_dump(mode='python')
    cooling['network'] = dict(kind='direct_expansion_room', source_basis=cooling_basis('DX'),
        control_basis=cooling_basis('DX-control'), room_cooling_setpoint_c=26.)
    cooling['compressor'].update(rated_evaporator_outlet_c=26., minimum_outlet_c=20.)
    for op in cooling['operations'][:2]:
        op.update(assigned_before_operation_kwh=5., operation_fraction=1.)
    from backend.penb_pipeline_technologies import AnnualCooling
    cooling = AnnualCooling.model_validate(cooling)
    result = penb_pipeline_services.calculate(thermal, services, cfg, case=case, cooling=cooling)
    book = result['combined_stratified_store' if combined else 'stratified_dhw_store']
    assert result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] == 0.
    assert result['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(
        book['source_carrier_accounting']['gas']['carrier_input_kwh'])
    assert result['carrier_end_uses_kwh']['onsite_solar']['dhw'] > 0.
    assert result['carrier_end_uses_kwh']['onsite_solar']['cooling'] == pytest.approx(
        result['selected_annual_cooling']['annual']['electricity_kwh'])
    assert result['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx(0.)
    assert result['maximum_carrier_use_balance_error_kwh'] < 1e-9



def test_draw_origin_assigns_eq17_bypass_before_new_heat_mixes_in_stock():
    s=configuration()
    s.layout.heaters_in_priority_order[1].thermal_power_kw=8.
    state=s.initialization.temperatures(s.layout)
    warm=dhw.tank.step(s.layout,state,dt=1.,dhw=1.5,heating=0.,circulation=0.,
        solar=0.,available={'gas':0.,'rod':0.},ambient=10.)
    cold=dhw.tank.step(s.layout,warm['layer_temperatures_end_c'],dt=1.,dhw=1.,heating=0.,circulation=0.,
        solar=0.,available={'gas':0.,'rod':8.},ambient=10.)
    after=dhw.tank.step(s.layout,cold['layer_temperatures_end_c'],dt=1.,dhw=.4,
        heating=0.,circulation=0.,solar=0.,available={'gas':0.,'rod':8.},ambient=10.)
    result=dhw.draw_origin(s,[warm,cold,after])
    assert result['exclusive_stock_kwh_by_source']=={'gas':1.5,'rod':0.}
    assert result['direct_correction_kwh_by_source']=={'gas':0.,'rod':1.}
    assert result['unresolved_stock_kwh']==pytest.approx(.4)


def test_draw_origin_does_not_attribute_mixed_solar_stock_to_the_only_heater():
    s = configuration()
    idle_sources = {'gas': 0., 'rod': 0.}
    charged = dhw.tank.step(s.layout, s.initialization.temperatures(s.layout), dt=1.,
        dhw=0., heating=0., circulation=0., solar=.4, available=idle_sources, ambient=10.)
    draw = dhw.tank.step(s.layout, charged['layer_temperatures_end_c'], dt=1.,
        dhw=.5, heating=0., circulation=0., solar=0., available=idle_sources, ambient=10.)
    assert draw['dhw_output_kwh'] == pytest.approx(.5)
    origin = dhw.draw_origin(s, [charged, draw])
    assert origin['exclusive_stock_kwh_by_source'] == {'gas': 0., 'rod': 0.}
    assert origin['unresolved_stock_kwh'] == pytest.approx(.5)
    with pytest.raises(ArithmeticError, match='převyšuje fyzický odběr'):
        dhw.draw_origin(s, [charged, dict(draw, exclusive_draw_by_source={'gas': .6})])


def test_layer_origin_preserves_distinct_upper_source_until_piston_refill_mixes_it():
    owners=[{'gas'},{'rod'}]
    known={'gas':0.,'rod':0.}
    temperatures=np.array([30.,60.])
    capacities=np.array([.116,.116])
    volumes=np.array([100.,100.])
    after,served,volume=dhw.tank._draw(temperatures,capacities,volumes,10.,50.,1.,
        owners=owners,known=known)
    assert served==pytest.approx(1.)
    assert volume==pytest.approx(1./.058)
    assert after[1]==pytest.approx(60.-30.*volume/100.)
    assert known=={'gas':0.,'rod':1.}
    assert owners==[{'gas'},{'gas','rod'}]
    known={'gas':0.,'rod':0.}
    _,served,_=dhw.tank._draw(after,capacities,volumes,10.,50.,.5,
        owners=owners,known=known)
    assert served==pytest.approx(.5)
    assert known=={'gas':0.,'rod':0.}


def test_physical_zone_allocation_requires_an_unambiguous_hourly_recipient():
    from backend.penb_document_contract import _physical_dhw_zone_shares
    book={'hourly':[dict(interval=i,dhw_output_kwh=0.) for i in range(1,8761)]}
    operands={'flat':{'dhw_l':[1.,1.]+[0.]*8758},'shop':{'dhw_l':[0.,2.]+[0.]*8758}}
    book['hourly'][0].update(dhw_output_kwh=1.,exclusive_draw_by_source={'gas':.2},
        heaters=[dict(physical_source_id='rod',simultaneous_dhw_heat_kwh=.8)])
    book['hourly'][1].update(dhw_output_kwh=3.,exclusive_draw_by_source={'rod':3.},heaters=[])
    result=_physical_dhw_zone_shares(book,operands,operands,['gas','rod'],1.)
    assert result=={'flat':{'gas':.2,'rod':1.8},'shop':{'gas':0.,'rod':2.}}
    book['hourly'][1].update(dhw_output_kwh=3.5,exclusive_draw_by_source={'rod':3.5})
    book['hourly'][2].update(dhw_output_kwh=.1,exclusive_draw_by_source={'gas':.1},heaters=[])
    book['draw_origin']=dict(direct_correction_kwh_by_source={'gas':0.,'rod':.8},
        exclusive_stock_kwh_by_source={'gas':.3,'rod':3.5})
    assert _physical_dhw_zone_shares(book,operands,operands,['gas','rod'],1.)==result
    book['draw_origin']['exclusive_stock_kwh_by_source']['rod']=3.
    with pytest.raises(ValueError,match='source_zone_gross'):
        _physical_dhw_zone_shares(book,operands,operands,['gas','rod'],1.)
    book.pop('draw_origin')
    book['hourly'][1]['exclusive_draw_by_source']={'gas':1.,'rod':2.5}
    with pytest.raises(ValueError,match='Ztráty při odběru z více zdrojů'):
        _physical_dhw_zone_shares(book,operands,operands,['gas','rod'],1.)
    book['hourly'][1].update(dhw_output_kwh=3.,exclusive_draw_by_source={'gas':1.,'rod':2.})
    with pytest.raises(ValueError,match='vyžaduje doložené rozdělení'):
        _physical_dhw_zone_shares(book,operands,operands,['gas','rod'],1.)


def test_stratified_dhw_uses_hourly_heat_pump_map_for_capacity_and_electricity():
    from test_penb_heat_pump_map import condition, matrix, profile

    s=configuration()
    s.conversions.pop('rod')
    s.layout.heaters_in_priority_order.reverse()
    table=matrix()
    table['condenser_outlet_c']=[50,65]
    cold=dict(condition(source=0,sink=65),powered=False,included_auxiliary_kw=0.,
              minimum_continuous_load_ratio=.001)
    warm=dict(cold,source_inlet_c=2.5,powered=True)
    raw=profile().model_dump(mode='json')
    raw.update(scope='dedicated_dhw_store_continuous_modulation_no_cycling',points=None,
               performance_map=table,operating_conditions=[cold]*4380+[warm]*4380)
    s.heat_pump_profiles={'rod':dhw.StoreHeatPumpProfile.model_validate(raw)}
    result=dhw.evaluate(s,[.45]*dhw.YEAR)
    book=result['physical_book']
    hp=book['source_carrier_accounting']['rod']
    assert book['input']['available_source_heat_kwh']['rod'][0]==0.
    assert book['input']['available_source_heat_kwh']['rod'][-1]==3.
    assert hp['carrier_input_kwh']>0 and hp['environment_kwh']>0
    assert hp['carrier_input_kwh']+hp['environment_kwh']==pytest.approx(book['source_heat_totals_kwh']['rod'])
    from backend.penb_document_contract import _bivalent_dhw_curve_witness
    store=s.model_dump(mode='json')
    witness=_bivalent_dhw_curve_witness(store,book,'rod','gas')
    assert witness['bivalent_primary_source_id']=='rod'
    assert witness['bivalent_curve_hours']==8760
    book['input']['available_source_heat_kwh']['rod'][-1]=4.
    with pytest.raises(ValueError,match='bivalent_capacity'):
        _bivalent_dhw_curve_witness(store,book,'rod','gas')


def test_documented_dhw_cycling_uses_one_energy_input_and_rejects_mismatched_heat():
    from test_penb_heat_pump import profile

    raw=profile().model_dump(mode='json')
    raw.update(scope='dedicated_dhw_store_with_documented_cycling_intervals',
        cycling_intervals={1:dict(source_basis=basis(),heat_to_store_kwh=.6,
            electricity_input_kwh=.3,nonrecoverable_generation_loss_kwh=.05)})
    operating=dhw.StoreHeatPumpProfile.model_validate(raw)
    result=dhw._evaluate_store_heat_pump(operating,[.6,3.])
    assert result['modes']==['documented_cycling_interval','continuous_modulation']
    assert result['electricity_input_kwh'][0]==.3
    assert result['source_heat_kwh'][0]==pytest.approx(.35)
    assert result['generation_loss_kwh'][0]==.05
    with pytest.raises(ValueError,match='neodpovídá fyzické dodávce'):
        dhw._evaluate_store_heat_pump(operating,[.7,3.])
    with pytest.raises(ValueError,match='všechny hodiny pod minimem'):
        dhw._evaluate_store_heat_pump(operating,[.6,.7])


@pytest.mark.parametrize('combined',[False,True])
def test_heating_only_solar_preserves_independent_stratified_dhw_source_balance(combined):
    from backend import penb_solar_thermal_services
    from backend.penb_assessment_models import Generator, HotWater
    from test_penb_assessment import service_fixture
    from test_penb_solar_thermal_hourly import spec

    cfg, services, thermal = service_fixture()
    cfg.hot_water = HotWater(storage_l=200, hot_c=50, cold_c=10, pipe_length_m=0,
        generator=Generator(performance=1, distribution_efficiency=1,
            emission_efficiency=1, auxiliary_active_w=0))
    if combined:
        cfg.heating=cfg.hot_water.generator.model_copy()
        cfg.combined_stratified_store=_combined_test_configuration('heating')
    else:
        cfg.stratified_dhw_store=configuration()
    services['zones']['z']['dhw_l']=[10.]*dhw.YEAR
    context=dict(system=spec(serve_dhw=False),irradiance=[650.]*8760,outdoor=[12.]*8760,
        source={'fixture':'prescribed solar plane'})
    result=penb_solar_thermal_services.calculate(thermal,services,cfg,solar_context=context)
    assert result['carrier_end_uses_kwh']['onsite_solar_thermal']['heating']>0.
    assert result['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw']==0.
    book=result['combined_stratified_store' if combined else 'stratified_dhw_store']
    gas=result['carrier_end_uses_kwh']['gas']
    assert gas['dhw']+(gas['heating'] if combined else 0.)==pytest.approx(
        book['source_carrier_accounting']['gas']['carrier_input_kwh'])
    if combined:
        assert book['totals']['heating_output_kwh']==pytest.approx(
            result['solar_thermal']['residual_H_generator_need_kwh'])
    assert result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
    assert result['maximum_carrier_use_balance_error_kwh']<1e-9
    context['system']=spec()
    with pytest.raises(ValueError,match='nezávislou solární termikou'):
        penb_solar_thermal_services.calculate(thermal,services,cfg,solar_context=context)


def test_combined_store_serves_heating_and_dhw_from_one_stock_and_budget():
    s=configuration()
    for heater in s.layout.heaters_in_priority_order:
        heater.serves_heating=True
    s.layout.heating_connection_layer=2
    raw=s.model_dump(mode='json')
    raw['method']=dhw.COMBINED_METHOD
    shared=dhw.CombinedStoreInput.model_validate(raw)
    heat=[.2]*dhw.YEAR
    water=[.4]*dhw.YEAR
    result=dhw.evaluate(shared,water,heating_kwh=heat)
    book=result['physical_book']
    assert book['combined_heat_ports']['heating_output_kwh']==pytest.approx(sum(heat))
    assert book['combined_heat_ports']['dhw_output_kwh']==pytest.approx(sum(water))
    assert not book['combined_heat_ports']['carrier_input_allocated_between_services']
    assert sum(book['source_heat_totals_kwh'].values())==pytest.approx(
        sum(heat)+sum(water)+book['totals']['signed_loss_kwh']+
        book['closing_storage_kwh']-book['opening_storage_kwh'])
    assert book['maximum_balance_residual_kwh']<1e-10
    shared.charge_control_basis=dhw.Basis.model_validate(basis())
    shared.charge_service_by_source={
        'gas':['heating']*4380+['off']*4380,
        'rod':['off']*4380+['dhw']*4380,
    }
    result=dhw.evaluate(shared,water,heating_kwh=heat)
    book=result['physical_book']
    assert book['combined_heat_ports']['carrier_input_allocated_between_services']
    service_book=book['combined_source_service_accounting']
    assert not service_book['useful_draw_source_share_inferred']
    gas=service_book['sources']['gas']['intervals']
    rod=service_book['sources']['rod']['intervals']
    assert sum(r['by_service']['heating']['carrier_input_kwh'] for r in gas)>0.
    assert sum(r['by_service']['dhw']['carrier_input_kwh'] for r in rod)==pytest.approx(
        book['source_carrier_accounting']['rod']['carrier_input_kwh'])
    hour=next(i for i,row in enumerate(book['hourly']) if row['heaters'][0]['stored_input_heat_kwh']>0.)
    q=book['hourly'][hour]['heaters'][0]['stored_input_heat_kwh']
    shared.charge_service_by_source['gas'][hour]='parallel'
    shared.parallel_charge_by_source={'gas':{hour+1:dhw.ParallelCharge(heating_kwh=q*.25,dhw_kwh=q*.75)}}
    result=dhw.evaluate(shared,water,heating_kwh=heat)
    row=result['physical_book']['combined_source_service_accounting']['sources']['gas']['intervals'][hour]
    assert row['storage_charge_kwh_by_service']==pytest.approx({'heating':q*.25,'dhw':q*.75})
    assert row['by_service']['heating']['carrier_input_kwh']==pytest.approx(q*.25/.8)
    shared.parallel_charge_by_source['gas'][hour+1].dhw_kwh=q
    with pytest.raises(ValueError,match='souběžné nabíjení zdroje'):
        dhw.evaluate(shared,water,heating_kwh=heat)
    shared.parallel_charge_by_source={}
    shared.charge_service_by_source['gas'][hour]='heating'
    shared.charge_service_by_source['gas'][0]='off'
    with pytest.raises(ValueError,match='odporuje fyzickým portům nebo dostupnosti'):
        dhw.evaluate(shared,water,heating_kwh=heat)
    shared.charge_service_by_source['gas'][0]='heating'
    shared.available_fraction['rod'][-1]=0.
    with pytest.raises(ValueError,match='nepokryly celou hodinovou potřebu vytápění'):
        dhw.evaluate(shared,water,heating_kwh=[.2]*(dhw.YEAR-1)+[10.])


def test_project_combined_store_allocates_both_services_before_pv():
    from backend import penb_pipeline_services
    from backend.penb_assessment_models import Generator, HotWater, Photovoltaic
    from test_penb_assessment import service_fixture

    cfg,services,thermal=service_fixture()
    neutral=Generator(kind='boiler',carrier='gas',performance=1,distribution_efficiency=1,
        emission_efficiency=1,auxiliary_active_w=0)
    cfg.heating=neutral
    cfg.hot_water=HotWater(storage_l=200,hot_c=50,cold_c=10,pipe_length_m=0,generator=neutral)
    s=configuration()
    for heater in s.layout.heaters_in_priority_order:
        heater.serves_heating=True
    s.layout.heating_connection_layer=2
    raw=s.model_dump(mode='json')
    raw.update(method=dhw.COMBINED_METHOD,charge_control_basis=basis(),
        charge_service_by_source={'gas':['heating']*4380+['off']*4380,
                                  'rod':['off']*4380+['dhw']*4380})
    cfg.combined_stratified_store=dhw.CombinedStoreInput.model_validate(raw)
    cfg.pv=Photovoltaic(capacity_kwp=3,performance_ratio=1)
    services['zones']['z']['dhw_l']=[.4*3600/(4.18*40)]*8760
    services['pv_irradiation_w_m2']=[0.]*4380+[1000.]*4380
    for row in thermal['hourly']:
        row['zones']['z']['power_w']=200.
    result=penb_pipeline_services.calculate(thermal,services,cfg)
    book=result['combined_stratified_store']
    assert result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
    ledger=result['carrier_end_uses_kwh']
    assert ledger['gas']['heating']>0.
    assert ledger['gas']['heating']+ledger['gas']['dhw']==pytest.approx(
        book['source_carrier_accounting']['gas']['carrier_input_kwh'])
    assert ledger['onsite_solar']['dhw']==pytest.approx(
        book['source_carrier_accounting']['rod']['carrier_input_kwh'])
    assert result['maximum_carrier_use_balance_error_kwh']<1e-9

    from backend import penb_document_contract as contract, penb_equipment_metadata as equipment
    from test_penb_equipment_metadata import generator
    cfg.zones={'z':next(iter(cfg.zones.values()))}
    report_cfg=cfg.model_dump(mode='json')
    report_cfg['document_data']=dict(equipment_metadata=dict(generators=[
        generator('combined_stratified_store',source_id='gas',nominal_output_kw=12.),
        generator('combined_stratified_store',source_id='rod',kind='resistance',
                  carrier='electricity',nominal_output_kw=6.)]))
    inventory=equipment.source_rows(report_cfg,equipment.reporting_records(report_cfg))
    assert len(inventory)==2 and all(r['shared_between_services'] for r in inventory)
    zones=services['zones']
    port=dict(version='current-service-document-operands-v1',zones=zones,
        configuration_sha256=contract.digest(report_cfg),payload_sha256=contract.digest(zones),
        hot_water={k:report_cfg['hot_water'][k] for k in ('enabled','hot_c','cold_c')})
    document=dict(document_operands=port,cases={'actual':dict(
        systems=result,thermal={'annual_heating_need_kwh':1752.})})
    presentation=dict(systems=dict(equipment_sources=inventory,services=[
        dict(service='heating',present=True),dict(service='dhw',present=True)]),
        metadata=dict(template_facts={
            'combined_store_heating_distribution_storage_efficiency':dict(value=.8,source_basis=basis()),
            'dhw_distribution_storage_efficiency':dict(value=.85,source_basis=basis())}))
    formal,missing=contract.formal_data(document,report_cfg,presentation)
    rows=formal['G']['services']
    assert len(rows)==4 and len({r['system_id'] for r in rows})==1
    for sid,source in book['source_carrier_accounting'].items():
        assert sum(r['generator_input_kwh'] for r in rows if r['id']==sid)==pytest.approx(source['carrier_input_kwh'])
    assert {r['distribution_storage_efficiency'] for r in rows}=={.8,.85}
    assert all(r['coverage_percent'] is None for r in rows)
    assert any(r['path']=='combined_stratified_store.dhw_coverage' for r in missing)
    from backend.penb_document import TemplateFacts
    useful=formal['G']['dhw_useful_kwh']
    facts=presentation['metadata']['template_facts']
    origin=book['draw_origin']
    gas_heat=origin['exclusive_stock_kwh_by_source']['gas']+origin['direct_correction_kwh_by_source']['gas']
    declared={'gas':gas_heat,'rod':useful-gas_heat}
    facts['combined_store_dhw_coverage']=dict(source_basis=basis(),
        store_result_sha256=contract.digest(book),
        useful_heat_kwh_by_zone_and_source={'z':declared})
    presentation['metadata']['template_facts']=TemplateFacts.model_validate(facts).model_dump(mode='json')
    documented,missing=contract.formal_data(document,report_cfg,presentation)
    assert not any(r['path']=='combined_stratified_store.dhw_coverage' for r in missing)
    assert {r['id']:r['coverage_percent'] for r in documented['G']['services'] if r['service']=='dhw'}==pytest.approx(
        {sid:100.*value/useful for sid,value in declared.items()})
    presentation['metadata']['template_facts']['combined_store_dhw_coverage']['store_result_sha256']='0'*64
    _,missing=contract.formal_data(document,report_cfg,presentation)
    assert any('patří k jinému výpočtu' in r['reason'] for r in missing)
    presentation['metadata']['template_facts'].pop('combined_store_dhw_coverage')
    changed=book['combined_source_service_accounting']['sources']['gas']['intervals'][0]
    original_input=changed['by_service']['dhw']['carrier_input_kwh']
    changed['by_service']['dhw']['carrier_input_kwh']+=1.
    _,missing=contract.formal_data(document,report_cfg,presentation)
    assert any('hourly_carrier_input_kwh' in r['reason'] for r in missing)
    changed['by_service']['dhw']['carrier_input_kwh']=original_input
    changed=next(row for row in book['combined_source_service_accounting']['sources']['gas']['intervals']
                 if row['by_service']['heating']['carrier_input_kwh']>.05)
    changed['by_service']['heating']['carrier_input_kwh']-=.05
    changed['by_service']['dhw']['carrier_input_kwh']+=.05
    _,missing=contract.formal_data(document,report_cfg,presentation)
    assert any('neodpovídá doloženému řízení' in r['reason'] for r in missing)
    reference=penb_pipeline_services.calculate(thermal,services,cfg,reference=True)
    assert 'combined_stratified_store' not in reference
    assert reference['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']>0.
    with pytest.raises(ValueError,match='vyžaduje skutečnou aktivní VZT nebo kogeneraci'):
        penb_pipeline_services.calculate(thermal,services,cfg,solar_context=object())

    from test_penb_foreign_methods import water_distribution
    network=water_distribution()
    network.hot_water_c=50.
    network.circulation[0].mean_water_c=50.
    network.circulation[0].off_mean_water_c=20.
    network.circulation[0].operating_hours=[.5,0.]*4380
    network.pump.operating_hours=[.5,0.]*4380
    network.stubs[0].taps_per_hour=[0.,1.]*4380
    cfg.dhw_distribution=network
    services['zones']['z']['dhw_l']=[0.,.4*3600/(4.18*40)]*4380
    for row in thermal['hourly']:
        row['zones']['z']['air_temperature_c']=20.
    with_network=penb_pipeline_services.calculate(thermal,services,cfg)
    physical=with_network['combined_stratified_store']
    loop_loss=.2*12*30*.5/1000
    pump=.02*.5
    stub=.001*990*.001163*30
    assert physical['hourly'][0]['circulation_output_kwh']==pytest.approx(loop_loss-pump*.5)
    assert physical['hourly'][1]['dhw_output_kwh']==pytest.approx(.4+stub)
    assert physical['totals']['heating_output_kwh']==pytest.approx(1752.)
    assert with_network['recoverable_zone_kwh']['z'][0]==pytest.approx(loop_loss+pump*.25)
    assert with_network['recoverable_zone_kwh']['z'][1]==pytest.approx(stub)
    assert with_network['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
    assert with_network['maximum_carrier_use_balance_error_kwh']<1e-9


    # One hour has DHW first, then a separate circulation period. Heating
    # continues across both intervals with its own documented energy split.
    network.circulation[0].operating_hours[1]=.5
    network.pump.operating_hours[1]=.5
    split=dhw.tank.DrawCirculationSplit(source_basis=basis(),first_duration_fraction=.5,
        draw_first=True,first_available_heat_kwh={'gas':2.,'rod':0.})
    cfg.combined_stratified_store.draw_circulation_splits={2:split}
    with pytest.raises(ValueError,match='Rozpis vytápění'):
        penb_pipeline_services.calculate(thermal,services,cfg)
    split.first_heating_heat_kwh=.07
    with_overlap=penb_pipeline_services.calculate(thermal,services,cfg)
    book=with_overlap['combined_stratified_store']
    hour=book['hourly'][1]
    first,second=hour['subintervals']
    assert first['heating_output_kwh']==pytest.approx(.07)
    assert second['heating_output_kwh']==pytest.approx(.13)
    assert first['dhw_output_kwh']==pytest.approx(.4+stub)
    assert second['circulation_output_kwh']==pytest.approx(loop_loss-pump*.5)
    assert first['circulation_output_kwh']==second['dhw_output_kwh']==0.
    assert first['layer_temperatures_end_c']==second['layer_temperatures_start_c']
    assert max(abs(row['balance_residual_kwh']) for row in (first,second,hour))<1e-10
    carrier_book=book['source_carrier_accounting']['gas']
    assert sum(with_overlap['carrier_end_uses_kwh']['gas'].values())==pytest.approx(
        carrier_book['carrier_input_kwh'])
    assert carrier_book['intervals'][1]['active_runtime_h']<=1.
    split.first_heating_heat_kwh=.21
    with pytest.raises(ValueError,match='Rozpis vytápění'):
        penb_pipeline_services.calculate(thermal,services,cfg)

    cfg.combined_stratified_store.draw_circulation_splits={}
    schedule=dhw.tank.StoreIntervalSchedule(source_basis=basis(),steps=[
        dict(duration_fraction=.25,dhw_kwh=.4+stub,heating_kwh=.07,circulation_kwh=0.,
             available_source_heat_kwh={'gas':1.,'rod':0.}),
        dict(duration_fraction=.25,dhw_kwh=0.,heating_kwh=.03,circulation_kwh=0.,
             available_source_heat_kwh={'gas':1.,'rod':0.}),
        dict(duration_fraction=.5,dhw_kwh=0.,heating_kwh=.1,circulation_kwh=loop_loss-pump*.5,
             available_source_heat_kwh={'gas':2.,'rod':0.})])
    cfg.combined_stratified_store.interval_schedules={2:schedule}
    scheduled=penb_pipeline_services.calculate(thermal,services,cfg)['combined_stratified_store']
    hour=scheduled['hourly'][1]
    assert len(hour['subintervals'])==3
    assert [step['heating_output_kwh'] for step in hour['subintervals']]==pytest.approx([.07,.03,.1])
    assert hour['heating_output_kwh']==pytest.approx(.2)
    assert hour['dhw_output_kwh']==pytest.approx(.4+stub)
    for before,after in zip(hour['subintervals'],hour['subintervals'][1:]):
        assert before['layer_temperatures_end_c']==after['layer_temperatures_start_c']
    schedule.steps[2].heating_kwh=.11
    with pytest.raises(ValueError,match='hodinový rozpis: heating_kwh'):
        penb_pipeline_services.calculate(thermal,services,cfg)


def test_project_combined_heat_pump_alternates_service_and_conserves_energy():
    from backend import penb_document_contract, penb_equipment_metadata, penb_pipeline_services
    from backend.penb_assessment_models import Generator, HotWater
    from test_penb_assessment import service_fixture
    from test_penb_heat_pump_map import condition, matrix, profile

    cfg, services, thermal = service_fixture()
    neutral = Generator(kind='boiler', carrier='gas', performance=1, distribution_efficiency=1,
        emission_efficiency=1, auxiliary_active_w=0)
    cfg.heating = neutral
    cfg.hot_water = HotWater(storage_l=200, hot_c=50, cold_c=10, pipe_length_m=0, generator=neutral)
    raw = _combined_test_configuration('heating').model_dump(mode='json')
    half = dhw.YEAR // 2
    raw['initialization']['heater_id_by_layer']={2:'rod'}
    raw['available_fraction'] = {'gas':[0.] * dhw.YEAR, 'rod':[1.] * dhw.YEAR}
    raw['charge_service_by_source'] = {'gas':['off'] * dhw.YEAR,
        'rod':['heating'] * half + ['dhw'] * half}
    del raw['conversions']['rod']
    product = matrix()
    product['condenser_outlet_c'] = [50, 65]
    state = dict(condition(source=2.5,sink=65), powered=True, included_auxiliary_kw=0.,
        minimum_continuous_load_ratio=.001)
    heat_pump = profile().model_dump(mode='json')
    heat_pump.update(scope='combined_store_alternating_continuous_modulation_no_cycling',
        points=None, performance_map=product, operating_conditions=[state] * dhw.YEAR)
    raw['heat_pump_profiles'] = {'rod':heat_pump}
    cfg.combined_stratified_store = dhw.CombinedStoreInput.model_validate(raw)
    services['zones']['z']['dhw_l'] = [0.] * half + [10.] * half
    for hour, row in enumerate(thermal['hourly']):
        row['zones']['z']['power_w'] = 200. if hour < half else 0.
    result = penb_pipeline_services.calculate(thermal, services, cfg)
    book = result['combined_stratified_store']
    physical = book['source_carrier_accounting']['rod']
    allocation = book['combined_source_service_accounting']['sources']['rod']['intervals']
    for use, hours in [('heating',slice(0,half)), ('dhw',slice(half,None))]:
        electricity = sum(row['carrier_input_kwh'] for row in physical['intervals'][hours])
        ambient = sum(row['environment_kwh'] for row in physical['intervals'][hours])
        assert electricity > 0 and ambient > 0
        assert result['carrier_end_uses_kwh']['electricity'][use] == pytest.approx(electricity)
        assert result['carrier_end_uses_kwh']['ambient'][use] == pytest.approx(ambient)
        assert electricity + ambient == pytest.approx(
            sum(row['thermal_output_kwh'] for row in physical['intervals'][hours]))
        assert all(row['by_service'][use]['environment_kwh'] == source['environment_kwh']
            for row,source in zip(allocation[hours],physical['intervals'][hours]))
    cfg.zones={'z':next(iter(cfg.zones.values()))}
    report_cfg = cfg.model_dump(mode='json')
    equipment = {row['source_id']:row for row in penb_equipment_metadata.source_rows(
        report_cfg,{}) if row['branch']=='combined_stratified_store'}
    assert equipment['rod']['kind']=='heat_pump'
    inputs=penb_document_contract._combined_store_inputs(book,equipment,report_cfg['combined_stratified_store'])['rod']
    assert sum(row['carrier_input_kwh'] for row in inputs.values()) == pytest.approx(
        physical['carrier_input_kwh'])
    assert sum(row['thermal_output_kwh'] for row in inputs.values()) == pytest.approx(
        book['source_heat_totals_kwh']['rod'])
    zones=services['zones']
    digest=penb_document_contract.digest
    document=dict(cases={'actual':dict(systems=result,thermal=dict(thermal,annual_heating_need_kwh=200.*half/1000))},
        document_operands=dict(version='current-service-document-operands-v1',zones=zones,
            configuration_sha256=digest(report_cfg),payload_sha256=digest(zones),
            hot_water={k:report_cfg['hot_water'][k] for k in ('enabled','hot_c','cold_c')}))
    presentation=dict(systems=dict(equipment_sources=list(equipment.values()),services=[
        dict(service='heating',present=True),dict(service='dhw',present=True)]))
    formal,missing=penb_document_contract.formal_data(document,report_cfg,presentation)
    heat_pump_rows={row['service']:row for row in formal['G']['services'] if row['kind']=='heat_pump'}
    assert heat_pump_rows.keys()==inputs.keys(), [r for r in missing if r['section']=='G']
    for use, row in heat_pump_rows.items():
        assert row['generation_factor']==pytest.approx(inputs[use]['thermal_output_kwh']/inputs[use]['carrier_input_kwh'])
        assert row['coverage_percent'] == 100.
    gas_heating,=[row for row in formal['G']['services'] if row['id']=='gas' and row['service']=='heating']
    assert gas_heating['coverage_percent']==0.
    unassigned=report_cfg['combined_stratified_store']|{'initialization':{'heater_id_by_layer':{}}}
    reported_thermal=document['cases']['actual']['thermal']
    assert penb_document_contract._automatic_combined_heating_coverage(
        book,equipment,unassigned,reported_thermal,result)=={}
    wrong_hours=reported_thermal['hourly'].copy()
    wrong_hours[0],wrong_hours[-1]=wrong_hours[-1],wrong_hours[0]
    with pytest.raises(ValueError,match='hodinové dodávce'):
        penb_document_contract._automatic_combined_heating_coverage(
            book,equipment,report_cfg['combined_stratified_store'],
            reported_thermal|{'hourly':wrong_hours},result)
    gas_water,=[row for row in formal['G']['services'] if row['id']=='gas' and row['service']=='dhw']
    assert gas_water['coverage_percent']==0.
    book['draw_origin']['exclusive_stock_kwh_by_source']['gas']+=.01
    with pytest.raises(ValueError,match='Původ odběru TV'):
        penb_document_contract._combined_dhw_coverage(book,equipment,report_cfg['combined_stratified_store'],
            formal['G']['dhw_useful_kwh'],zones,4.18*40/3600)
    split_store=cfg.combined_stratified_store.model_copy(deep=True)
    split_store.draw_circulation_splits={half+1:dhw.tank.DrawCirculationSplit(
        source_basis=basis(),first_duration_fraction=.5,draw_first=True,
        first_available_heat_kwh={'gas':0.,'rod':1.5})}
    water=[0.]*half+[10.*4.18*40/3600]*half
    circulation=[0.]*dhw.YEAR
    circulation[half]=.02
    split_result=dhw.evaluate(split_store,water,circulation_kwh=circulation,
        heating_kwh=[.2]*half+[0.]*half)['physical_book']
    split_hour=split_result['hourly'][half]
    assert split_hour['circulation_output_kwh']==pytest.approx(.02)
    heat_pump_hour=split_result['source_carrier_accounting']['rod']['intervals'][half]
    assert heat_pump_hour['operation_mode']=='subinterval_continuous_or_idle'
    assert heat_pump_hour['carrier_input_kwh']+heat_pump_hour['environment_kwh']==pytest.approx(
        heat_pump_hour['thermal_output_kwh'])
    split_store.draw_circulation_splits[half+1].first_available_heat_kwh['rod']=1.6
    with pytest.raises(ValueError,match='překračuje dostupný výkon TČ'):
        dhw.evaluate(split_store,water,circulation_kwh=circulation,
            heating_kwh=[.2]*half+[0.]*half)
    split_store.draw_circulation_splits[half+1].first_available_heat_kwh['rod']=1.5
    split_store.heat_pump_profiles['rod'].subinterval_conditions={half+1:dhw.HeatPumpSubintervalConditions(
        source_basis=basis(),first=state,second=state|{'source_inlet_c':5.})}
    variable=dhw.evaluate(split_store,water,circulation_kwh=circulation,
        heating_kwh=[.2]*half+[0.]*half)['physical_book']
    assert variable['input']['available_source_heat_kwh']['rod'][half]==pytest.approx(3.5)
    hour=variable['source_carrier_accounting']['rod']['intervals'][half]
    first_point,second_point=hour['heat_pump_subintervals']
    assert first_point['operating_point']['full_load_output_kw']==pytest.approx(3.)
    assert second_point['operating_point']['full_load_output_kw']==pytest.approx(4.)
    assert first_point['operating_point']['full_load_cop']!=second_point['operating_point']['full_load_cop']
    assert hour['carrier_input_kwh']==pytest.approx(
        first_point['carrier_input_kwh']+second_point['carrier_input_kwh'])
    split_store.charge_service_by_source['rod'][half]='switching'
    split_store.heat_pump_profiles['rod'].subinterval_conditions[half+1].services=('dhw','heating')
    split_store.draw_circulation_splits[half+1].first_heating_heat_kwh=0.
    heat_needs=[.2]*half+[.8]+[0.]*(half-1)
    switched=dhw.evaluate(split_store,water,circulation_kwh=circulation,
        heating_kwh=heat_needs)['physical_book']
    source=switched['source_carrier_accounting']['rod']['intervals'][half]
    allocated=switched['combined_source_service_accounting']['sources']['rod']['intervals'][half]
    assert allocated['storage_charge_service']=='switching'
    for use,step in zip(('dhw','heating'),source['heat_pump_subintervals']):
        for field in ('carrier_input_kwh','environment_kwh','generation_loss_kwh'):
            assert allocated['by_service'][use][field]==pytest.approx(step[field])
    assert allocated['by_service']['heating']['thermal_output_kwh']>0.
    switched_inputs=penb_document_contract._combined_store_inputs(
        switched,equipment,split_store.model_dump(mode='json'))['rod']
    assert sum(row['carrier_input_kwh'] for row in switched_inputs.values())==pytest.approx(
        switched['source_carrier_accounting']['rod']['carrier_input_kwh'])
    split_store.draw_circulation_splits[half+1].purpose='service_switch'
    no_circulation=dhw.evaluate(split_store,water,heating_kwh=heat_needs)['physical_book']
    step=no_circulation['hourly'][half]
    assert step['dhw_output_kwh']==pytest.approx(water[half])
    assert step['circulation_output_kwh']==0.
    assert step['heating_output_kwh']==pytest.approx(heat_needs[half])
    source=no_circulation['combined_source_service_accounting']['sources']['rod']['intervals'][half]
    assert source['storage_charge_service']=='switching'
    assert source['by_service']['heating']['thermal_output_kwh']>0.
    profile=split_store.heat_pump_profiles['rod']
    profile.scope='combined_store_alternating_with_documented_cycling_intervals'
    conditions=profile.subinterval_conditions[half+1]
    output=source['by_service']['heating']['thermal_output_kwh']
    assert 0.<output<2.
    conditions.second.minimum_continuous_load_ratio=(1.+output/2)/2
    conditions.second_cycling=dhw.CyclingIntervalEvidence(source_basis=basis(),
        heat_to_store_kwh=output,electricity_input_kwh=output*.4,
        nonrecoverable_generation_loss_kwh=output*.05)
    cycling=dhw.evaluate(split_store,water,heating_kwh=heat_needs)['physical_book']
    assert cycling['documented_cycling_subintervals_by_source']=={'rod':{half+1:[2]}}
    interval=cycling['source_carrier_accounting']['rod']['intervals'][half]
    step=interval['heat_pump_subintervals'][1]
    assert step['operation_mode']=='documented_cycling_subinterval'
    assert step['included_auxiliary_kwh'] is None
    assert step['carrier_input_kwh']==pytest.approx(output*.4)
    assert step['environment_kwh']==pytest.approx(output*.65)
    assigned=cycling['combined_source_service_accounting']['sources']['rod']['intervals'][half]
    assert assigned['by_service']['heating']['generation_loss_kwh']==pytest.approx(output*.05)
    conditions.second_cycling.heat_to_store_kwh+=.01
    with pytest.raises(ValueError,match='neodpovídá fyzické dodávce TČ v dílčím kroku'):
        dhw.evaluate(split_store,water,heating_kwh=heat_needs)
    conditions.second_cycling=None
    profile.scope='combined_store_alternating_continuous_modulation_no_cycling'
    split_store.charge_service_by_source['rod'][half]='dhw'
    split_store.heat_pump_profiles['rod'].subinterval_conditions[half+1].services=None
    with pytest.raises(ValueError,match='musí odpovídat rozpisu'):
        dhw.CombinedStoreInput.model_validate(split_store.model_dump(mode='json'))
    split_store.charge_service_by_source['rod'][half]='switching'
    split_store.heat_pump_profiles['rod'].subinterval_conditions[half+1].services=('heating','heating')
    with pytest.raises(ValueError,match='dva doložené aktivní úseky'):
        dhw.CombinedStoreInput.model_validate(split_store.model_dump(mode='json'))
    split_store.draw_circulation_splits={}
    profile.subinterval_conditions={}
    split_store.interval_schedules={half+1:dhw.tank.StoreIntervalSchedule(source_basis=basis(),steps=[
        dict(duration_fraction=.5,dhw_kwh=water[half],heating_kwh=0.,circulation_kwh=0.,
            available_source_heat_kwh={'gas':0.,'rod':1.5}),
        dict(duration_fraction=.35,dhw_kwh=0.,heating_kwh=.8,circulation_kwh=0.,
            available_source_heat_kwh={'gas':0.,'rod':1.4}),
        dict(duration_fraction=.15,dhw_kwh=0.,heating_kwh=0.,circulation_kwh=0.,
            available_source_heat_kwh={'gas':0.,'rod':0.})])}
    profile.scheduled_steps={half+1:[dhw.ScheduledHeatPumpStep(
        source_basis=basis(),condition=condition,service=service) for condition,service in [
            (state,'dhw'),(state|{'source_inlet_c':5.},'heating'),(state|{'powered':False},'off')]]}
    scheduled=dhw.evaluate(split_store,water,heating_kwh=heat_needs)['physical_book']
    interval=scheduled['source_carrier_accounting']['rod']['intervals'][half]
    details=interval['heat_pump_subintervals']
    assert [row['duration_h'] for row in details]==pytest.approx([.5,.35,.15])
    assert details[-1]['operation_mode']=='off' and details[-1]['carrier_input_kwh']==0.
    scheduled_inputs=penb_document_contract._combined_store_inputs(
        scheduled,equipment,split_store.model_dump(mode='json'))['rod']
    assert sum(row['carrier_input_kwh'] for row in scheduled_inputs.values())==pytest.approx(
        scheduled['source_carrier_accounting']['rod']['carrier_input_kwh'])
    first = next(row for row in allocation if row['by_service']['heating']['environment_kwh']>0.)
    first['by_service']['heating']['environment_kwh'] += .1
    with pytest.raises(ValueError,match='environment_kwh'):
        penb_document_contract._combined_store_inputs(book,equipment,report_cfg['combined_stratified_store'])
    with pytest.raises(ValueError,match='oddělený hodinový provoz'):
        dhw._alternating_heat_pump_inputs(physical['intervals'][0], .1, .1, 'heating', 'rod', 1)


def test_combined_dhw_coverage_requires_source_attribution_of_distribution_losses():
    from backend.penb_document_contract import _combined_dhw_coverage

    specification=_combined_test_configuration('heating')
    equipment={sid:{'services':['heating','dhw']} for sid in ('gas','rod')}
    def interval(hour, source_heat):
        return dict(interval=hour,dhw_output_kwh=sum(source_heat.values()),exclusive_draw_by_source=source_heat,
            ambient_heat_gain_kwh=0.,heaters=[])

    steps=[interval(1,{'gas':1.}),interval(2,{'rod':3.})]
    steps.extend(interval(hour,{}) for hour in range(3,8761))
    book=dict(hourly=steps,totals=dict(dhw_output_kwh=4.,dhw_shortfall_kwh=0.),
        draw_origin=dhw.draw_origin(specification,steps))
    operands={'z':{'dhw_l':[.8,2.2]+[0.]*8758}}
    shares=_combined_dhw_coverage(book,equipment,specification,3.,operands,1.)
    assert {sid:row['coverage_percent'] for sid,row in shares.items()}==pytest.approx(
        {'gas':100*.8/3,'rod':100*2.2/3})
    assert shares['gas']['coverage_origin']=='hourly_source_attribution_with_distribution_losses'

    from backend.penb_document_contract import digest
    conflicting=dict(source_basis=basis(),store_result_sha256=digest(book),
        useful_heat_kwh_by_zone_and_source={'z':{'gas':.5,'rod':2.5}})
    with pytest.raises(ValueError,match='dhw_documented_physical'):
        _combined_dhw_coverage(book,equipment,specification,3.,operands,1.,conflicting)

    steps[:2]=[interval(1,{'gas':1.,'rod':1.}),interval(2,{'rod':2.})]
    book['draw_origin']=dhw.draw_origin(specification,steps)
    operands['z']['dhw_l'][:2]=[1.5,1.5]
    assert _combined_dhw_coverage(book,equipment,specification,3.,operands,1.)=={}
    proof=dict(source_basis=basis(),store_result_sha256=digest(book),
        useful_heat_kwh_by_zone_and_source={'z':{'gas':.75,'rod':2.25}})
    shares=_combined_dhw_coverage(book,equipment,specification,3.,operands,1.,proof)
    assert shares['gas']['coverage_percent']==25.
    proof['useful_heat_kwh_by_zone_and_source']['z']={'gas':2.,'rod':1.}
    with pytest.raises(ValueError,match='odporuje fyzickému odběru'):
        _combined_dhw_coverage(book,equipment,specification,3.,operands,1.,proof)
    operands['z']['dhw_l'][:2]=[2.,2.]
    shares=_combined_dhw_coverage(book,equipment,specification,4.,operands,1.)
    assert {sid:row['coverage_percent'] for sid,row in shares.items()}=={'gas':25.,'rod':75.}

    operands = {'z1': {'dhw_l': [2.]+[0.]*8759},
                'z2': {'dhw_l': [0., 2.]+[0.]*8758}}
    known_zones = {'z1': {'gas': 1., 'rod': 1.}, 'z2': {'gas': 0., 'rod': 2.}}
    proof['useful_heat_kwh_by_zone_and_source'] = known_zones
    assert _combined_dhw_coverage(book,equipment,specification,4.,operands,1.,proof)['gas']['coverage_percent']==25.
    proof['useful_heat_kwh_by_zone_and_source'] = {'z1': known_zones['z2'], 'z2': known_zones['z1']}
    with pytest.raises(ValueError, match='dhw_documented_physical'):
        _combined_dhw_coverage(book,equipment,specification,4.,operands,1.,proof)


def test_combined_heating_coverage_follows_exclusive_hourly_withdrawals():
    from backend.penb_document_contract import (
        _automatic_combined_heating_coverage, _combined_heating_coverage, digest)

    spec=_combined_test_configuration('heating')
    layout=spec.layout
    first=dhw.tank.step(layout,[10.,60.],dt=1.,dhw=0.,heating=.2,circulation=0.,solar=0.,
        available={'gas':4.,'rod':0.},ambient=10.,owners=[set(),{'gas'}])
    second=dhw.tank.step(layout,[10.,60.],dt=1.,dhw=0.,heating=.4,circulation=0.,solar=0.,
        available={'gas':0.,'rod':4.},ambient=10.,owners=[set(),{'rod'}])
    assert first['exclusive_heating_by_source']=={'gas':.2}
    assert second['exclusive_heating_by_source']=={'rod':.4}
    rows=[dict(first,interval=1),dict(second,interval=2)]
    rows.extend(dict(interval=i,heating_output_kwh=0.) for i in range(3,8761))
    thermal=dict(annual_heating_need_kwh=.4,hourly=[
        dict(zones={'z':dict(power_w=p)}) for p in [100.,300.]+[0.]*8758])
    book=dict(hourly=rows,totals=dict(solar_input_kwh=0.,ambient_heat_gain_kwh=0.,
        heating_shortfall_kwh=0.),initial_layer_temperatures_c=[10.,60.],
        source_heat_totals_kwh={'gas':1.,'rod':1.})
    equipment={sid:dict(services=['heating','dhw']) for sid in ('gas','rod')}
    cfg=spec.model_dump(mode='json')
    shares=_automatic_combined_heating_coverage(book,equipment,cfg,thermal,{})
    assert {sid:r['coverage_percent'] for sid,r in shares.items()}==pytest.approx({'gas':25.,'rod':75.})
    book['totals']['heating_output_kwh'] = .6
    book['opening_storage_kwh'] = 0.
    proof = dict(source_basis=basis(), store_result_sha256=digest(book),
        useful_heat_kwh_by_zone_and_source={'z': {'gas': .1, 'rod': .3}})
    documented = _combined_heating_coverage(proof, book, equipment, thermal, {}, ['z'])
    assert documented['gas']['coverage_percent'] == pytest.approx(25.)
    proof['useful_heat_kwh_by_zone_and_source']['z'] = {'gas': .4, 'rod': 0.}
    with pytest.raises(ValueError, match='odporuje fyzickému odběru'):
        _combined_heating_coverage(proof, book, equipment, thermal, {}, ['z'])
    rows[1]['exclusive_heating_by_source']={'rod':.3}
    assert _automatic_combined_heating_coverage(book,equipment,cfg,thermal,{})=={}

    # Two distinct physical subintervals can share one reporting hour.
    rows[:2] = [dict(interval=1, heating_output_kwh=.6, subintervals=[first, second]),
                dict(interval=2, heating_output_kwh=0.)]
    thermal['hourly'][0]['zones']['z']['power_w'] = 600.
    thermal['hourly'][1]['zones']['z']['power_w'] = 0.
    thermal['annual_heating_need_kwh'] = .6
    mixed_hour = _automatic_combined_heating_coverage(book,equipment,cfg,thermal,{})
    assert {sid:r['coverage_percent'] for sid,r in mixed_hour.items()} == pytest.approx(
        {'gas': 100./3, 'rod': 200./3})
    thermal['hourly'][0]['zones']['z']['power_w'] = 400.
    thermal['annual_heating_need_kwh'] = .4
    assert _automatic_combined_heating_coverage(book,equipment,cfg,thermal,{}) == {}
