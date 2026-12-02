from copy import deepcopy
import numpy as np
import pytest
from backend.models import demo_document
from backend import penb,penb_workflow,penb_pipeline,penb_solar_thermal_main as main
from test_penb_solar_thermal_hourly import spec
from test_penb_workflow import supplied,replace
from test_penb_legal_scope import request


def document_with_solar():
    doc=supplied(demo_document('SYNTHETIC source-bound solar'),profile='Obyt1',residential=True)
    s=spec(serve_dhw=False)
    doc=replace(doc,'renewables',lambda r:r['value'].update(installed=True,
        produces_electricity=False,solar_thermal=s.model_dump(mode='json'),
        calculation=dict(pv=dict(capacity_kwp=0,battery_kwh=0,immersion_kw=0))))
    return doc,s


def test_registered_system_cannot_be_omitted_or_changed():
    doc,s=document_with_solar()
    assert main.selection(doc,s)==s
    with pytest.raises(ValueError,match='vynechat'):
        main.selection(doc,None)
    changed=s.model_copy(deep=True);changed.collector.area_m2+=1
    with pytest.raises(ValueError,match='změnit'):
        main.selection(doc,changed)
    empty=supplied(demo_document('without solar'))
    with pytest.raises(ValueError,match='Nejprve'):
        main.selection(empty,s)


def solar_fitout_building(tmp_path,monkeypatch):
    from backend.models import Document, Opening, Room
    from backend.penb_document import DocumentData
    from backend.penb_future_fitout import FutureFitout
    from penb_examples import candidate
    from test_penb_declared_profiles import register_profile_source
    from test_penb_future_fitout import scope
    from test_penb_reference_hvac import attach_hourly_reference

    doc = supplied(Document(id='solar-fitout-external', name='SYNTHETIC solar fitout',
        rooms=[Room(id=zid, name=zid, height=2.7, floor_boundary='outdoors',
            openings=[Opening(id=zid+'-W', wall=0, offset=2., width=2., height=1.)],
            polygon=[(x,0),(x+10,0),(x+10,8),(x,8)]) for zid,x in [('Z1',0),('Z2',10)]]))
    basis, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    for zone in cfg.zones.values():
        zone.profile_id = 'Adm1'
        zone.residential = False
    cfg.hot_water.storage_l = 150.
    cfg.hot_water.pipe_length_m = 0.
    auxiliary = dict(source_basis=basis, pump_rated_power_w=13., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    cfg.zones['Z2'].future_fitout = FutureFitout.model_validate(scope(basis,
        heating=dict(status='distribution_only', heating_design=dict(carrier='pellets',
            auxiliary=auxiliary, distribution_boundary='inside', indoor_distribution_recovery_fraction=0.)),
        dhw=dict(status='unspecified', dhw_design=dict(carrier='electricity', auxiliary=auxiliary,
            hot_c=55., cold_c=10., storage_l=300., pipe_inside_m=6., pipe_outside_m=0.,
            pipe_operation='draw_hours', storage_recovery_fraction=0., indoor_pipe_recovery_fraction=0.))))
    cfg.requirement_reference_regime = 'nzeb_2022'
    cfg.energy_reference_area_m2 = 160.
    cfg.document_data = DocumentData(source_basis=basis, municipality='Test', municipality_part='', street='',
        house_number='1', cadastral_territory='Test', parcel_numbers=['1'], predominant_use='Office',
        construction_period='Test', building_heritage_protected=False, territory_heritage_protected=False,
        building_description='Two office zones', external_conditioned_volume_m3=432.,
        zone_reference_areas_m2={'Z1':80.,'Z2':80.}, part_of_project_documentation=False)
    attach_hourly_reference(cfg, ['classification','requirement'])
    for facts in cfg.reference_ventilation_convention.references.values():
        facts['Z1'].fan_design = None
        facts['Z1'].combined_hourly_air_treatment_basis = None
        facts['Z2'] = facts['Z1'].model_copy(update=dict(zone_id='Z2'))
    return doc,cfg,basis


def test_hourly_solar_fitout_handoff_keeps_external_backup_and_storage_separate(tmp_path, monkeypatch):
    from backend import penb_document_contract, penb_pipeline_calculation, penb_protocol_acceptance
    from backend.penb_project_adapter import compile_project
    from test_penb_solar_reporting import reporting

    doc,cfg,basis = solar_fitout_building(tmp_path,monkeypatch)
    solar = spec(reporting=reporting(), project_connections=dict(source_basis=basis,
        heating=['Z2'], dhw=['Z2'], dhw_tank_is_fitout_storage=True))
    doc = replace(doc,'renewables',lambda row: row['value'].update(installed=True,
        produces_electricity=False, solar_thermal=solar.model_dump(mode='json')))
    compiled = compile_project(doc,cfg)
    assert main.selection(doc, solar) == solar
    with pytest.raises(ValueError, match='zóny odběru'):
        main.validate(cfg, solar.model_copy(update=dict(project_connections=None)))
    with pytest.raises(ValueError, match='neznámou zónu'):
        wrong = solar.project_connections.model_copy(update=dict(heating=['Z3']))
        main.validate(cfg, solar.model_copy(update=dict(project_connections=wrong)))
    with pytest.raises(ValueError, match='bez druhého účtu'):
        duplicate = solar.project_connections.model_copy(update=dict(dhw_tank_is_fitout_storage=False))
        main.validate(cfg, solar.model_copy(update=dict(project_connections=duplicate)))

    result = penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,solar_thermal=solar)
    actual = result['cases']['actual']['systems']
    by_use = actual['fitout_heat_water_by_zone']['Z2']
    links = actual['solar_thermal']['future_service_ports']
    assert set(links) == {'Z2'}
    handoff = result['module_3_solar_handoff']
    assert handoff['role'] == 'actual'
    assert handoff['connections'] == actual['solar_thermal']['project_connections']
    assert handoff['service_origin_by_zone'] == {'heating':{'Z2':'future_fitout'},'dhw':{'Z2':'future_fitout'}}
    for service, efficiency in [('heating',.92),('dhw',.88)]:
        row = by_use[service]
        port = links['Z2'][service]
        assert 0 < port['solar_kwh'] < port['required_kwh']
        assert port['solar_kwh'] == pytest.approx(sum(h[service+'_kwh'] for h in actual['solar_thermal']['hourly']))
        assert port['backup_output_kwh'] == pytest.approx(port['required_kwh']-port['solar_kwh'])
        assert row['generator_input_kwh'] == pytest.approx(port['backup_output_kwh']/efficiency)
        assert row['auxiliary_electricity_kwh'] > 0.
        assert actual['zones']['Z1'][service+'_generator_input_kwh'] > 0.
    assert by_use['dhw']['tank_loss_kwh'] == 0.
    assert links['Z2']['dhw']['required_kwh'] == pytest.approx(
        by_use['dhw']['useful_need_kwh']+by_use['dhw']['indoor_pipe_loss_kwh'])
    for key in ('reference','reference_requirement'):
        book = result['cases'][key]['systems']
        assert 'solar_thermal' not in book
        water = book['fitout_heat_water_by_zone']['Z2']['dhw']
        assert water['carrier'] == 'gas'
        assert water['tank_loss_kwh'] == pytest.approx(300.*5.*365./1000.)
        assert book['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'] == pytest.approx(150.*5.*365./1000.)
    assert main._review_selected(cfg,compiled,result,solar)['verified']
    result['configuration'] = cfg.model_dump(mode='json')
    table = penb_protocol_acceptance.systems_table(result)
    rows = {row['service']:row for row in table['services']}
    assert rows['dhw']['fitout_thermal_by_zone']['Z2']['solar_covered_kwh'] == by_use['dhw']['solar_covered_kwh']
    formal, _ = penb_document_contract.formal_data(result,result['configuration'],dict(systems=table))
    for service in ('heating','dhw'):
        report = {row['id']:row for row in formal['G']['services'] if row['service']==service}
        solar_row = report['solar_thermal:Z2']
        backup_row = report['fitout:Z2']
        assert sum(row['coverage_percent'] for row in report.values()) == pytest.approx(100.)
        assert solar_row['useful_need_kwh']+backup_row['useful_need_kwh'] == pytest.approx(by_use[service]['useful_need_kwh'])
        assert solar_row['generator_input_kwh'] == pytest.approx(links['Z2'][service]['solar_kwh'])
        assert backup_row['generator_input_kwh'] == pytest.approx(by_use[service]['generator_input_kwh'])
        assert (backup_row['generator_input_kwh']*backup_row['generation_factor']*
            backup_row['distribution_storage_efficiency']*(backup_row['emission_efficiency'] or 1.)) == pytest.approx(
            backup_row['useful_need_kwh'])
    by_use['dhw']['solar_covered_kwh'] += 1.
    with pytest.raises(ValueError, match='část G nemá uzavřený solární odběr'):
        penb_protocol_acceptance.systems_table(result)


@pytest.mark.parametrize('combined',[False,True],ids=['mixed-dhw','combined-future-heating-dhw'])
def test_integrated_solar_store_takes_existing_and_future_dhw_once(tmp_path,monkeypatch,combined):
    from backend import penb_document_contract, penb_pipeline_calculation, penb_protocol_acceptance
    from backend.penb_document import SourcedReportingValue
    from backend.penb_project_adapter import compile_project
    from backend.penb_solar_thermal_hourly import System
    from test_penb_solar_reporting import reporting
    from test_penb_solar_shared_store import system

    doc,cfg,basis = solar_fitout_building(tmp_path,monkeypatch)
    cfg.hot_water.storage_l = 0.
    cfg.hot_water.hot_c = 55.
    cfg.hot_water.pipe_length_m = 5.
    cfg.zones['Z2'].future_fitout.services['dhw'].dhw_design.pipe_inside_m = 80.
    raw=system(8760).model_dump(mode='json')
    raw['collector']['area_m2']=.5
    raw.update(reporting=dict(reporting(),collector_count=1,total_aperture_area_m2=.45),
        project_connections=dict(source_basis=basis,dhw=['Z1','Z2'],
        dhw_tank_is_fitout_storage=True))
    # Force both the built-in heater and a downstream fallback to serve heat.
    sid='one physical resistance'
    store=raw['method_a_store']
    store['available_fractions_hourly'][sid]=[.004]*8760
    if combined:
        cfg.hot_water.enabled=False
        raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
        raw['project_connections'].update(heating=['Z2'],dhw=['Z2'])
        store['heater_conversion']='declared_fixed_output_carrier_conversion'
        store['layout']['heating_minimum_c']=raw['heating_minimum_c']
        store['layout']['heaters_in_priority_order'][0]['serves_heating']=True
        store['source_conversions']={sid:dict(source_basis=basis,carrier='electricity',
            efficiency_to_store_ports=1.,external_active_auxiliary_w=0.,
            input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
            runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
        modes=(['heating']*12+['dhw']*12)*365
        store['alternate_source_control']=dict(basis=basis,service_by_source_hourly={sid:modes},collector_service_hourly=modes)
    solar=System.model_validate(raw)
    doc=replace(doc,'renewables',lambda row:row['value'].update(installed=True,
        produces_electricity=False,solar_thermal=solar.model_dump(mode='json')))
    compiled=compile_project(doc,cfg)
    partial=solar.project_connections.model_copy(update=dict(dhw=['Z1'] if combined else ['Z1','Z3']))
    with pytest.raises(ValueError,match='stávající přípravy TV' if combined else 'neznámou zónu'):
        main.validate(cfg,solar.model_copy(update=dict(project_connections=partial)))
    result=penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,solar_thermal=solar)
    actual=result['cases']['actual']['systems']
    audit=actual['solar_thermal']
    a=audit['annual']
    port=audit['future_service_ports']['Z2']['dhw']
    water=actual['fitout_heat_water_by_zone']['Z2']['dhw']
    store_heater_input=a['source_heat_kwh' if combined else 'resistance_input_kwh']
    assert min(a['accepted_solar_kwh'],store_heater_input,port['backup_output_kwh'])>0.
    assert a['accepted_solar_kwh']+store_heater_input==pytest.approx(
        a['dhw_kwh']+a['heating_kwh']+a['store_loss_kwh']+a['storage_change_kwh'])
    assert 0.<port['integrated_store_output_kwh']<=a['dhw_kwh']+1e-8
    if combined:
        assert port['integrated_store_output_kwh']==pytest.approx(a['dhw_kwh'])
        heat=audit['future_service_ports']['Z2']['heating']
        assert 0.<heat['integrated_store_output_kwh']<heat['required_kwh']
        assert heat['integrated_store_output_kwh']==pytest.approx(a['heating_kwh'])
    else:
        assert port['integrated_store_output_kwh']<a['dhw_kwh']
    assert 'solar_covered_kwh' not in water
    assert water['tank_loss_kwh']==0.
    assert water['generator_input_kwh']*.88==pytest.approx(port['backup_output_kwh'])
    assert actual['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
    for key in ('reference','reference_requirement'):
        ref=result['cases'][key]['systems']
        assert ref['fitout_heat_water_by_zone']['Z2']['dhw']['tank_loss_kwh']==pytest.approx(300.*7.*365./1000.)
        assert ref['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
        assert ref['reference_physical_storage_audit']['reference_tank_loss_owner']=='future_fitout'
        assert 'solar_thermal' not in ref
    assert main._review_selected(cfg,compiled,result,solar)['verified']
    result['configuration']=cfg.model_dump(mode='json')
    table=penb_protocol_acceptance.systems_table(result)
    fact=SourcedReportingValue(value=.75,source_basis=basis).model_dump(mode='json')
    metadata=dict(template_facts=dict(dhw_distribution_storage_efficiency=fact)) if combined else {}
    formal,missing=penb_document_contract.formal_data(result,result['configuration'],dict(systems=table,metadata=metadata))
    assert not any(item['path']=='used_service_operands/generator_inputs' for item in missing),missing
    dhw,=formal['G']['dhw_systems'].values()
    assert dhw['common_need_summary']['zone_ids']==(['Z2'] if combined else ['Z1','Z2'])
    assert dhw['future_service_ports']['Z2']['dhw']==port
    sources={row['source_id']:row for row in dhw['generation_sources']}
    assert sources['fitout:Z2']['annual_carrier_input_kwh']==pytest.approx(water['generator_input_kwh'])
    if combined:
        assert 'downstream_DHW_backup' not in sources
        heating_source,=dhw['heating_generation_sources']
        assert sources[sid]['annual_carrier_input_kwh']+heating_source['annual_carrier_input_kwh']==pytest.approx(store_heater_input)
    else:
        assert sources[sid]['annual_carrier_input_kwh']==pytest.approx(store_heater_input)
        assert sources['downstream_DHW_backup']['thermal_outlet_kwh']==pytest.approx(
            audit['residual_DHW_generator_need_kwh']-port['backup_output_kwh'])


@pytest.mark.parametrize('solar_owner', ['future','existing','future_detailed','future_layered'])
def test_integrated_solar_and_independent_dhw_have_distinct_accounts(tmp_path,monkeypatch,solar_owner):
    from backend import (penb_assessment_pdf, penb_document_contract, penb_pipeline_calculation,
        penb_protocol_acceptance, penb_solar_reporting)
    from backend.penb_project_adapter import compile_project
    from backend.penb_solar_thermal_hourly import System
    from test_penb_solar_reporting import reporting
    from test_penb_solar_shared_store import system

    doc,cfg,basis=solar_fitout_building(tmp_path,monkeypatch)
    water=cfg.zones['Z2'].future_fitout.services['dhw'].dhw_design
    solar_for_future=solar_owner.startswith('future')
    detailed=solar_owner=='future_detailed'
    layered=solar_owner=='future_layered'
    cfg.hot_water.storage_l=150. if solar_for_future else 0.
    cfg.hot_water.hot_c=62. if solar_for_future else 55.
    cfg.hot_water.pipe_length_m=5.
    cfg.hot_water.storage_loss_wh_l_day=2.5
    if detailed or layered:
        from backend.penb_assessment_models import IndependentDhwScope

        cfg.hot_water.independent_scope=IndependentDhwScope(source_basis=basis,zone_ids=['Z1'])
    if detailed:
        from backend.penb_dhw_distribution import Distribution

        cfg.hot_water.pipe_length_m=12.
        cfg.dhw_distribution=Distribution(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=basis,
            hot_water_c=62.,specific_heat_kwh_kgk=.001163,water_density_kg_m3=990.,
            circulation=[dict(id='loop',length_m=10.,equivalent_length_m=2.,linear_transmittance_w_mk=.2,
                ambient_c=20.,recoverable_fraction=0.,operating_hours=.5,mean_water_c=55.,off_mean_water_c=30.)],
            stubs=[dict(id='tap',source_basis=basis,length_m=2.,water_volume_m3=.001,taps_per_hour=2.,
                ambient_c=20.,recoverable_fraction=0.)],
            pump=dict(source_basis=basis,electrical_power_w=20.,operating_hours=.5,
                to_water_fraction=.5,to_room_fraction=0.))
    if layered:
        from test_penb_stratified_dhw import configuration

        cfg.stratified_dhw_store=configuration()
        cfg.stratified_dhw_store.layout.store.physical_store_id='independent existing Method A tank'
        cfg.hot_water.hot_c=50.
        cfg.hot_water.storage_l=200.
        cfg.hot_water.generator.performance=1.
        cfg.hot_water.generator.auxiliary_active_w=0.
    water.storage_l=300. if solar_for_future else 150.
    water.hot_c=55. if solar_for_future else 63.
    raw=system(8760).model_dump(mode='json')
    raw['collector']['area_m2']=.5
    solar_zone='Z2' if solar_for_future else 'Z1'
    other_zone='Z1' if solar_for_future else 'Z2'
    raw.update(reporting=dict(reporting(),collector_count=1,total_aperture_area_m2=.45),
        project_connections=dict(source_basis=basis,dhw=[solar_zone],dhw_tank_is_fitout_storage=solar_for_future))
    solar=System.model_validate(raw)
    if layered:
        duplicate=cfg.model_copy(deep=True)
        duplicate.stratified_dhw_store.layout.store.physical_store_id=solar.method_a_store.layout.store.physical_store_id
        with pytest.raises(ValueError,match='identifikátor fyzického zásobníku'):
            main.validate(duplicate,solar)
    doc=replace(doc,'renewables',lambda row:row['value'].update(installed=True,
        produces_electricity=False,solar_thermal=solar.model_dump(mode='json')))
    if detailed or layered:
        bad=cfg.model_copy(deep=True)
        bad.hot_water.independent_scope.zone_ids=['Z2']
        with pytest.raises(ValueError,match='žádnou budoucí zónu'):
            compile_project(doc,bad)
    compiled=compile_project(doc,cfg)
    if detailed or layered:
        assert compiled['services']['independent_dhw_scope']==cfg.hot_water.independent_scope.model_dump(mode='json')
    result=penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,solar_thermal=solar)
    actual=result['cases']['actual']['systems']
    audit=actual['solar_thermal']
    integrated_id=solar.method_a_store.layout.store.physical_store_id
    ordinary_loss=actual['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']
    future_loss=actual['fitout_heat_water_by_zone']['Z2']['dhw']['tank_loss_kwh']
    assert ordinary_loss==pytest.approx(150.*2.5*365./1000. if solar_for_future and not layered else 0.)
    assert future_loss==pytest.approx(0. if solar_for_future else 150.*5.*365./1000.)
    litres={zid:sum(compiled['services']['zones'][zid]['dhw_l']) for zid in ('Z1','Z2')}
    assert audit['original_useful_DHW_kwh']==pytest.approx(litres[solar_zone]*4.18*45/3600)
    assert audit['annual']['accepted_solar_kwh']>0.
    for key in ('reference','reference_requirement'):
        book=result['cases'][key]['systems']
        assert 'solar_thermal' not in book
        assert book['reference_physical_storage_audit']['physical_store_id']==integrated_id
        assert book['reference_physical_storage_audit']['annual_reference_tank_loss_kwh']==pytest.approx(300.*5.*365./1000.)
        ordinary_ref_l=cfg.hot_water.storage_l if solar_for_future else 300.
        assert book['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==pytest.approx(ordinary_ref_l*5.*365./1000.)
        assert book['fitout_heat_water_by_zone']['Z2']['dhw']['tank_loss_kwh']==pytest.approx((300. if solar_for_future else 150.)*5.*365./1000.)
        if detailed or layered:
            assert book['dhw_distribution'] is None and 'stratified_dhw_store' not in book
            assert book['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh']==pytest.approx(
                cfg.hot_water.pipe_length_m*150.*365./1000.)
    assert main._review_selected(cfg,compiled,result,solar)['verified']
    result['configuration']=cfg.model_dump(mode='json')
    table=penb_protocol_acceptance.systems_table(result)
    selected=penb_solar_reporting.shared_dhw(result['configuration'],result['cases']['actual'],
        result['document_operands'],table['equipment_sources'])
    independent=penb_solar_reporting.independent_dhw_sections(result['configuration'],result['cases']['actual'],
        result['document_operands'],table['equipment_sources'],set(selected['common_need_summary']['zone_ids']))
    formal,missing=penb_document_contract.formal_data(result,result['configuration'],dict(systems=table))
    problems=[row['reason'] for row in missing if row['path']=='used_service_operands/generator_inputs']
    assert not problems,problems
    report=formal['G'];systems=report['dhw_systems']
    assert len(systems)==2
    assert systems[integrated_id]['common_need_summary']['zone_ids']==[solar_zone]
    other,=(item for key,item in systems.items() if key!=integrated_id)
    assert independent==[other]
    assert other['common_need_summary']['zone_ids']==[other_zone]
    assert other['physical_store_volume_l']==(200. if layered else 150.)
    if detailed:
        flows=other['heat_ports']['detailed_distribution']
        pipe_loss_per_hour=.2*12/1000*((55.-20.)*.5+(30.-20.)*.5)+.001*990*.001163*(62.-20.)*2
        assert flows['pipe_loss_kwh']==pytest.approx(8760*pipe_loss_per_hour)
        assert flows['auxiliary_electricity_kwh']==pytest.approx(87.6)
        assert other['heat_ports']['distribution_pipe_loss_kwh']==pytest.approx(8760*(pipe_loss_per_hour-.005))
        assert other['heat_port_denominator_kwh']==pytest.approx(
            litres['Z1']*4.18*52/3600+ordinary_loss+8760*(pipe_loss_per_hour-.005))
    if layered:
        book=actual['stratified_dhw_store']
        assert other['system_id']==cfg.stratified_dhw_store.layout.store.physical_store_id
        assert other['heat_ports']['store_signed_loss_kwh']==pytest.approx(book['totals']['signed_loss_kwh'])
        assert other['periodic_enthalpy_change_kwh']==pytest.approx(book['closing_storage_kwh']-book['opening_storage_kwh'])
        assert other['heat_port_denominator_kwh']==pytest.approx(sum(book['source_heat_totals_kwh'].values()))
        assert other['common_need_summary']['useful_need_heat_kwh']==pytest.approx(litres['Z1']*4.18*40/3600)
    else:
        assert other['heat_ports']['store_signed_loss_kwh']==pytest.approx(max(ordinary_loss,future_loss))
    assert report['dhw_volume_m3']==pytest.approx(sum(litres.values())/1000)
    assert penb_assessment_pdf._technical_service_efficiencies(dict(service='dhw'),report)==('X','X')
    assert all(penb_assessment_pdf._dhw_heat_port_tables(item) for item in systems.values())


def test_independent_dhw_network_reports_separate_future_service_without_solar(tmp_path,monkeypatch):
    from backend import penb_document_contract,penb_pipeline_calculation,penb_protocol_acceptance
    from backend.penb_assessment_models import IndependentDhwScope
    from backend.penb_dhw_distribution import Distribution
    from backend.penb_project_adapter import compile_project

    doc,cfg,basis=solar_fitout_building(tmp_path,monkeypatch)
    cfg.hot_water.independent_scope=IndependentDhwScope(source_basis=basis,zone_ids=['Z1'])
    cfg.hot_water.pipe_length_m=10.
    cfg.dhw_distribution=Distribution(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=basis,
        hot_water_c=60.,specific_heat_kwh_kgk=.001163,water_density_kg_m3=990.,
        circulation=[dict(id='loop',length_m=10.,linear_transmittance_w_mk=.2,ambient_c=20.,
            recoverable_fraction=0.,operating_hours=1.,mean_water_c=55.)])
    compiled=compile_project(doc,cfg)
    result=penb_pipeline_calculation.calculate(compiled,cfg)
    result['configuration']=cfg.model_dump(mode='json')
    data,errors=penb_document_contract.formal_data(result,result['configuration'],
        dict(systems=penb_protocol_acceptance.systems_table(result)))
    assert data['G'].get('dhw_systems'),errors
    actual,future=(data['G']['dhw_systems'][key] for key in ('ordinary_DHW','fitout_DHW_zone:Z2'))
    assert actual['common_need_summary']['zone_ids']==['Z1'] and future['common_need_summary']['zone_ids']==['Z2']
    assert actual['heat_ports']['distribution_pipe_loss_kwh']==pytest.approx(.2*10.*35.*8760/1000)
    assert actual['heat_ports']['store_signed_loss_kwh']==pytest.approx(150.*7.*365/1000)
    assert future['heat_ports']['store_signed_loss_kwh']==pytest.approx(300.*5.*365/1000)


@pytest.mark.parametrize('technology',['network','tank','tank_with_network'])
def test_specified_future_dhw_uses_one_detailed_plant_in_all_roles(tmp_path,monkeypatch,technology):
    from backend import penb_document_contract,penb_pipeline_calculation,penb_protocol_acceptance
    from backend.penb_assessment_models import AggregateDhwRecovery,SharedDetailedDhwScope
    from backend.penb_dhw_distribution import Distribution
    from backend.penb_future_fitout import ServiceStatus
    from backend.penb_project_adapter import compile_project
    from backend.penb_stratified_dhw import StoreInput
    from test_penb_stratified_dhw import configuration

    doc,cfg,basis=solar_fitout_building(tmp_path,monkeypatch)
    future=cfg.zones['Z2'].future_fitout.services
    unspecified=future['dhw']
    future['dhw']=ServiceStatus(status='specified',source_basis=basis)
    hot=cfg.hot_water
    hot.generator.auxiliary_active_w=0.
    hot.storage_loss_wh_l_day=2.5
    hot.pipe_length_m=12. if technology!='tank' else 0.
    hot.shared_detailed_scope=SharedDetailedDhwScope(source_basis=basis,existing_zone_ids=['Z1'],
        future_zone_ids=['Z2'],aggregate_recovery=AggregateDhwRecovery(source_basis=basis,
            storage_zone_id='Z2',storage_recoverable_fraction=.25,
            pipe_recoverable_fractions_by_zone={'Z1':.40,'Z2':.10} if technology!='tank' else {}))
    if technology!='network':
        raw=configuration().model_dump_json().replace('a'*64,basis['sha256'])
        cfg.stratified_dhw_store=StoreInput.model_validate_json(raw)
        hot.hot_c=50.
        hot.storage_l=200.
        hot.generator.performance=1.
    if technology=='network':
        cfg.dhw_distribution=Distribution(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=basis,
            hot_water_c=hot.hot_c,specific_heat_kwh_kgk=.001163,water_density_kg_m3=990.,
            circulation=[dict(id='loop',length_m=12.,linear_transmittance_w_mk=.2,ambient_c=20.,
                recoverable_fraction=0.,operating_hours=.5,mean_water_c=55.,off_mean_water_c=30.)],
            pump=dict(source_basis=basis,electrical_power_w=20.,operating_hours=.5,
                to_water_fraction=.5,to_room_fraction=0.))
        hot.shared_detailed_scope.reference_circulation_auxiliary=unspecified.dhw_design.auxiliary.model_copy(
            update=dict(pump_rated_power_w=20.,operation='continuous',operating_fraction=.5))
        invalid_recovery=cfg.model_copy(deep=True)
        invalid_recovery.hot_water.recoverable_loss_fraction=.2
        with pytest.raises(ValueError,match='místo souhrnného podílu'):
            compile_project(doc,invalid_recovery)
        invalid_recovery.hot_water.recoverable_loss_fraction=0.
        invalid_recovery.hot_water.shared_detailed_scope.aggregate_recovery.storage_zone_id='missing'
        with pytest.raises(ValueError,match='zásobníku v modelované zóně'):
            compile_project(doc,invalid_recovery)
    elif technology=='tank_with_network':
        baseline=compile_project(doc,cfg)
        taps=(np.asarray(baseline['services']['zones']['Z1']['dhw_l'])+
              np.asarray(baseline['services']['zones']['Z2']['dhw_l'])>0).astype(float)
        cfg.dhw_distribution=Distribution(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=basis,
            hot_water_c=hot.hot_c,specific_heat_kwh_kgk=.001163,water_density_kg_m3=990.,
            stubs=[dict(id='stub',length_m=12.,source_basis=basis,water_volume_m3=.001,
                taps_per_hour=taps.tolist(),ambient_c=20.,recoverable_fraction=0.)])
    invalid=cfg.model_copy(deep=True)
    invalid.zones['Z2'].future_fitout.services['dhw']=unspecified
    with pytest.raises(ValueError,match='technicky určenou službu'):
        compile_project(doc,invalid)
    compiled=compile_project(doc,cfg)
    result=penb_pipeline_calculation.calculate(compiled,cfg)
    handoff=result['module_3_dhw_handoff']
    assert handoff==compiled['services']['shared_detailed_dhw_scope']
    assert handoff['scope']['existing_zone_ids']==['Z1'] and handoff['scope']['future_zone_ids']==['Z2']
    litres={zid:np.asarray(row['dhw_l']) for zid,row in compiled['services']['zones'].items()}
    useful=(litres['Z1']+litres['Z2'])*4.18*(hot.hot_c-hot.cold_c)/3600
    assert all(draw.sum()>0. for draw in litres.values())
    actual=result['cases']['actual']['systems']
    if technology=='network':
        pipe_per_hour=.2*12.*(.5*(55.-20.)+.5*(30.-20.))/1000.
        pipe_aux_per_hour=.5*20./1000.
        pipe=(pipe_per_hour-.5*pipe_aux_per_hour)*8760
        store=hot.storage_l*2.5/24000
        assert np.allclose([row['dhw_kwh'] for row in actual['hourly']],
            (useful+store+pipe/8760)/hot.generator.performance+pipe_aux_per_hour,rtol=1e-10,atol=1e-8)
        assert actual['auxiliary_by_end_use_kwh']['dhw']==pytest.approx(pipe_aux_per_hour*8760)
    else:
        pipe=float(taps.sum())*.001*990*.001163*(50.-20.) if technology=='tank_with_network' else 0.
        book=actual['stratified_dhw_store']
        assert np.allclose([row['dhw_output_kwh'] for row in book['hourly']],
            useful+(taps*.001*990*.001163*30. if technology=='tank_with_network' else 0.),rtol=1e-10,atol=1e-8)
        assert book['totals']['dhw_shortfall_kwh']==pytest.approx(0.)
        assert sum(book['source_heat_totals_kwh'].values())==pytest.approx(
            useful.sum()+pipe+book['totals']['signed_loss_kwh']+book['closing_storage_kwh']-book['opening_storage_kwh'])
    for role in ('actual','reference','reference_requirement'):
        systems=result['cases'][role]['systems']
        shared=systems['shared_detailed_dhw']
        assert shared['handoff']==handoff and 'dhw' not in systems['fitout_heat_water_by_zone']['Z2']
        assert shared['by_zone']['Z2']['draw_l']==pytest.approx(litres['Z2'].sum())
        expected_storage=(hot.storage_l*2.5/24000 if technology=='network' else 0.) if role=='actual' else hot.storage_l*7/24000
        expected_pipe=0. if role=='actual' else hot.pipe_length_m*150/24000
        recovery=shared['aggregate_recovery_kwh_by_zone']
        assert recovery['storage']==pytest.approx({'Z2':expected_storage*.25*8760})
        assert recovery['pipe']==pytest.approx({'Z1':expected_pipe*.4*8760,'Z2':expected_pipe*.1*8760}
            if role!='actual' and technology!='tank' else {})
        room=result['cases'][role]['applied_recoveries_kwh']
        assert np.allclose(room['Z1'],expected_pipe*.4,rtol=1e-10,atol=1e-8)
        assert np.allclose(room['Z2'],expected_storage*.25+expected_pipe*.1,rtol=1e-10,atol=1e-8)
        if role!='actual':
            assert systems['dhw_distribution'] is None and 'stratified_dhw_store' not in systems
            assert systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==pytest.approx(hot.storage_l*7*365/1000)
            reference_aux=.5*20*.54/1000 if technology=='network' else 0.
            assert systems['auxiliary_by_end_use_kwh']['dhw']==pytest.approx(reference_aux*8760)
            assert np.allclose([row['dhw_kwh'] for row in systems['hourly']],
                (useful+(hot.storage_l*7+hot.pipe_length_m*150)/24000)/.88+reference_aux,rtol=1e-10,atol=1e-8)
    result['configuration']=cfg.model_dump(mode='json')
    presentation=dict(systems=penb_protocol_acceptance.systems_table(result))
    report,errors=penb_document_contract.formal_data(result,result['configuration'],presentation)
    systems=report['G'].get('dhw_systems')
    assert systems and len(systems)==1,errors
    group=next(iter(systems.values()))
    assert group['common_need_summary']['zone_ids']==['Z1','Z2']
    assert group['physical_store_volume_l']==hot.storage_l
    assert group['common_need_summary']['useful_need_heat_kwh']==pytest.approx(useful.sum())
    assert group['heat_ports']['distribution_pipe_loss_kwh']==pytest.approx(pipe)
    assert group['signed_room_heat_transfer_kwh']==pytest.approx(hot.storage_l*2.5/24000*.25*8760 if technology=='network' else 0.)
    actual['shared_detailed_dhw']['aggregate_recovery_kwh_by_zone']['storage']['Z1']=1.
    rejected,errors=penb_document_contract.formal_data(result,result['configuration'],presentation)
    assert not rejected['G'].get('dhw_systems')
    assert any('jiné fyzické příjemce' in row['reason'] for row in errors)
    del actual['shared_detailed_dhw']['aggregate_recovery_kwh_by_zone']['storage']['Z1']
    assert group['demand_by_zone']['Z2']['draw_l']==pytest.approx(litres['Z2'].sum())
    actual['shared_detailed_dhw']['by_zone']['Z2']['draw_l']+=1.
    rejected,errors=penb_document_contract.formal_data(result,result['configuration'],presentation)
    assert not rejected['G'].get('dhw_systems')
    assert any('Objem společné TV' in row['reason'] for row in errors)


def test_specified_future_dhw_shares_solar_tank_and_circulation_in_all_roles(tmp_path,monkeypatch):
    from backend import penb_document_contract,penb_pipeline_calculation,penb_protocol_acceptance
    from backend.penb_assessment_models import SharedDetailedDhwScope
    from backend.penb_dhw_distribution import Distribution
    from backend.penb_future_fitout import ServiceStatus
    from backend.penb_project_adapter import compile_project
    from backend.penb_solar_thermal_hourly import System
    from test_penb_solar_reporting import reporting
    from test_penb_solar_shared_store import system

    doc,cfg,basis=solar_fitout_building(tmp_path,monkeypatch)
    original=compile_project(doc,cfg)['services']['zones']
    litres={zid:np.asarray(row['dhw_l']) for zid,row in original.items()}
    demand=(litres['Z1']+litres['Z2'])*4.18*45/3600
    selected_hours=np.flatnonzero(demand>0)[::120]
    operation=np.zeros(8760)
    operation[selected_hours]=.5
    future=cfg.zones['Z2'].future_fitout.services
    auxiliary=future['dhw'].dhw_design.auxiliary.model_copy(update=dict(
        pump_rated_power_w=20.,operation='continuous',operating_fraction=operation.tolist()))
    future['dhw']=ServiceStatus(status='specified',source_basis=basis)
    hot=cfg.hot_water
    hot.hot_c=55.
    hot.storage_l=0.
    hot.pipe_length_m=14.
    hot.generator.auxiliary_active_w=0.
    raw=system(8760,indoor=True).model_dump(mode='json')
    raw['collector']['area_m2']=.5
    raw.update(reporting=dict(reporting(),collector_count=1,total_aperture_area_m2=.45),
        project_connections=dict(source_basis=basis,dhw=['Z1','Z2']))
    store=raw['method_a_store']
    store['thermal_zone_id']='Z2'
    store['separate_circulation_basis']=basis
    store['interval_schedules']={int(i+1):dict(source_basis=basis,portions=[
        dict(duration_fraction=.5,dhw_fraction=1.,heating_fraction=.5,circulation_fraction=0.),
        dict(duration_fraction=.5,dhw_fraction=0.,heating_fraction=.5,circulation_fraction=1.)])
        for i in selected_hours}
    solar=System.model_validate(raw)
    hot.shared_detailed_scope=SharedDetailedDhwScope(source_basis=basis,
        existing_zone_ids=['Z1'],future_zone_ids=['Z2'],reference_circulation_auxiliary=auxiliary,
        solar_store=dict(physical_store_id=solar.method_a_store.layout.store.physical_store_id,volume_l=300.),
        aggregate_recovery=dict(source_basis=basis,storage_zone_id='Z2',storage_recoverable_fraction=.8,
            pipe_recoverable_fractions_by_zone={'Z1':.4}))
    cfg.dhw_distribution=Distribution(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=basis,
        hot_water_c=55.,specific_heat_kwh_kgk=.001163,water_density_kg_m3=990.,
        circulation=[dict(id='shared-loop',length_m=12.,linear_transmittance_w_mk=.2,ambient_c=20.,
            recoverable_fraction=0.,operating_hours=operation.tolist(),mean_water_c=50.,off_mean_water_c=20.)],
        stubs=[dict(id='shared-stub',length_m=2.,source_basis=basis,water_volume_m3=.001,
            taps_per_hour=(demand>0).astype(float).tolist(),ambient_c=20.,recoverable_fraction=0.)],
        pump=dict(source_basis=basis,electrical_power_w=20.,operating_hours=operation.tolist(),
            to_water_fraction=.5,to_room_fraction=0.))
    doc=replace(doc,'renewables',lambda row:row['value'].update(installed=True,
        produces_electricity=False,solar_thermal=solar.model_dump(mode='json')))
    invalid=cfg.model_copy(deep=True)
    invalid.hot_water.shared_detailed_scope.solar_store.volume_l=301.
    with pytest.raises(ValueError,match='jediného fyzického zásobníku metody A'):
        compile_project(doc,invalid)
    invalid=cfg.model_copy(deep=True)
    invalid.hot_water.hot_c=60.
    invalid.dhw_distribution.hot_water_c=60.
    with pytest.raises(ValueError,match='shodné teploty teplé a studené vody'):
        compile_project(doc,invalid)
    compiled=compile_project(doc,cfg)
    with pytest.raises(ValueError,match='musí převzít doložený společný solární zásobník'):
        penb_pipeline_calculation.calculate(compiled,cfg)
    result=penb_pipeline_calculation.calculate(compiled,cfg,source_document=doc,solar_thermal=solar)
    handoff=result['module_3_dhw_handoff']
    assert handoff['storage_volume_l']==300. and handoff['physical_store_id']==solar.method_a_store.layout.store.physical_store_id
    assert result['module_3_solar_handoff']['service_origin_by_zone']['dhw']=={
        'Z1':'existing','Z2':'future_on_documented_plant'}
    actual=result['cases']['actual']
    systems=actual['systems']
    book=systems['solar_thermal']
    net_loop=(.2*12.*30./1000.-.5*20./1000.)*operation
    stub=(demand>0)*.001*990.*.001163*(55.-20.)
    assert np.allclose([row['circulation_kwh'] for row in book['hourly']],net_loop,rtol=1e-10,atol=1e-8)
    assert np.allclose([row['dhw_kwh'] for row in book['hourly']],demand+stub+net_loop,rtol=1e-10,atol=1e-8)
    annual=book['annual']
    assert annual['accepted_solar_kwh']>0.
    assert annual['source_heat_kwh']>0.
    assert annual['accepted_solar_kwh']+annual['source_heat_kwh']==pytest.approx(
        float((demand+stub+net_loop).sum())+annual['store_loss_kwh']+annual['storage_change_kwh'])
    assert book['maximum_hourly_balance_error_kwh']<1e-8
    assert systems['auxiliary_by_end_use_kwh']['dhw']==pytest.approx(
        .020*operation.sum()+annual['pump_kwh']+annual['controller_kwh'])
    assert np.allclose(actual['applied_recoveries_kwh']['Z2'],
        [row['recoverable_to_room_kwh'] for row in book['hourly']],rtol=0.,atol=1e-6)
    assert systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']==0.
    for role in ('reference','reference_requirement'):
        case=result['cases'][role]
        ref=case['systems']
        assert ref['shared_detailed_dhw']['handoff']==handoff
        assert ref['reference_physical_storage_audit']['annual_reference_tank_loss_kwh']==pytest.approx(300.*7*365/1000)
        assert np.allclose(case['applied_recoveries_kwh']['Z2'],.8*300.*7/24000)
        assert np.allclose(case['applied_recoveries_kwh']['Z1'],.4*14.*150/24000)
        assert np.allclose([row['dhw_kwh'] for row in ref['hourly']],
            (demand+(300.*7+14.*150)/24000)/.88+.54*.020*operation,rtol=1e-10,atol=1e-8)
    result['configuration']=cfg.model_dump(mode='json')
    presentation=dict(systems=penb_protocol_acceptance.systems_table(result))
    report,errors=penb_document_contract.formal_data(result,result['configuration'],presentation)
    rows=report['G'].get('dhw_systems')
    assert rows and list(rows)==[handoff['physical_store_id']],errors
    group=next(iter(rows.values()))
    assert group['heat_ports']['distribution_pipe_loss_kwh']==pytest.approx((stub+net_loop).sum())
    assert group['heat_ports']['useful_actual_tap_heat_kwh']==pytest.approx(demand.sum())
    assert group['demand_by_zone']['Z2']['draw_l']==pytest.approx(litres['Z2'].sum())


def test_hourly_workflow_requires_hourly_evidence_for_monthly_solar(monkeypatch):
    from backend import penb_assessment
    from test_penb_solar_thermal_method1 import monthly_building

    doc, _ = document_with_solar()
    solar = monthly_building()['solar_thermal_method1']
    def monthly_evidence(record):
        record['value'].pop('solar_thermal')
        record['value']['solar_thermal_method1'] = solar
    doc = replace(doc, 'renewables', monthly_evidence)
    report = main.workflow(doc, penb_workflow.report(doc))
    issues = report['engine']['unsupported_inputs']
    assert not report['calculation']['ready_for_working_preview']
    assert any(row['path'] == 'renewables.solar_thermal' and 'hodinový model' in row['reason']
               for row in issues)
    monkeypatch.setattr(penb_assessment.store, 'put_job', lambda job: None)
    job = {}
    penb_assessment.worker(job, doc, None)
    assert job['status'] == 'failed'
    assert 'odpovídající měsíční nebo hodinovou větev' in job['error']


@pytest.mark.parametrize('declares_generation',[False,True])
def test_pv_capacity_with_solar_thermal_requires_consistent_declaration(declares_generation):
    from types import SimpleNamespace
    from backend import penb_monthly_balance,penb_monthly_project

    doc,_=document_with_solar()
    def declare_pv(record):
        record['value']['produces_electricity']=declares_generation
        record['value']['calculation']['pv'].update(capacity_kwp=3.8,inverter_kw=3.8,
            azimuth_deg=0,tilt_deg=30,performance_ratio=.8,export_credit=False)
    doc=replace(doc,'renewables',declare_pv)
    report=main.workflow(doc,penb_workflow.report(doc))
    assert report['calculation']['ready_for_working_preview'] is declares_generation
    assert any(row['path']=='renewables.produces_electricity'
               for row in report['building_inputs']['conflicts']) is not declares_generation
    with pytest.raises(penb_monthly_balance.MonthlyRequiresHourly):
        penb_monthly_project._require_monthly_project(doc,SimpleNamespace(revision=doc.revision))
    expected='present' if declares_generation else 'conflicting_pv_capacity'
    assert penb.hourly_timestep_reasons(doc)=={'renewables':expected}


def test_collector_own_skyline_reduces_direct_exposure_only():
    from backend import penb_climate, penb_solar
    from backend.penb_assessment_models import Assessment
    from backend.penb_solar_weather import DistantShading

    doc, system = document_with_solar()
    configuration = Assessment.model_validate(
        main.workflow(doc, penb_workflow.report(doc))['calculation']['configuration'])
    system.cold_start_boundary_basis = system.source_basis
    base = main.context(configuration, system)
    assert 'distant_shading' not in base['source']
    assert 'distant_shading' not in system.collector.model_dump(mode='json')

    # Synthetic ring that blocks the whole collector from direct sun at every
    # solar altitude in this climate. The Perez residual stays on its own port.
    shaded = system.model_copy(deep=True)
    shaded.collector.distant_shading = DistantShading(
        method='iso52010_distant_method1', source_basis=system.source_basis,
        surface_base_height_m=0., surface_vertical_height_m=2.,
        skyline=[dict(upper_azimuth_deg=360., obstacle_height_m=100.,
                      horizontal_distance_m=5.)])
    result = main.context(configuration, shaded)
    transposed = penb_solar.mpo_perez(
        penb_climate.hourly(), {'collector': base['source']['plane']})
    diffuse = transposed['plane_components']['collector']['diffuse_w_m2']
    assert result['irradiance'] == pytest.approx(diffuse)
    assert result['outdoor'] == base['outdoor']
    assert sum(result['irradiance']) < sum(base['irradiance'])
    audit = result['source']['distant_shading']
    assert audit['unshaded_irradiance_sha256'] == base['source']['irradiance_sha256']
    assert audit['geometry_sha256'] == main.digest(shaded.collector.distant_shading.model_dump(mode='json'))
    assert audit['czech_method_choice_verified'] is False

    # Follow the two exposure series through the production service port for
    # the full calendar, with the same requested heat and initial storage.
    heating = np.full((1, 8760), .35)
    water = np.zeros_like(heating)
    before_ports = main.service_ports(base, configuration, {}, {}, heating, water, water)
    after_ports = main.service_ports(result, configuration, {}, {}, heating, water, water)
    assert 0 < after_ports['heating'].sum() < before_ports['heating'].sum()
    assert after_ports['residual_heating_by_zone'] + after_ports['heating'] == pytest.approx(heating)
    assert after_ports['audit']['source_binding'] == result['source']
    assert after_ports['audit']['input_sha256'] != before_ports['audit']['input_sha256']


def test_real_source_intake_preview_and_omission_rejection_without_annual_solver(tmp_path,monkeypatch):
    from backend import epb_building
    from backend.penb_solar_thermal_hourly import ProjectServiceConnections
    from test_penb_declared_profiles import register_profile_source

    def forbidden(*a,**kw):pytest.fail('Preview executed annual solver')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    doc,s=document_with_solar()
    basis,original=register_profile_source(doc,tmp_path,monkeypatch)
    zone_id=doc.rooms[0].id
    s.project_connections=ProjectServiceConnections(source_basis=basis,heating=[zone_id])
    doc=replace(doc,'renewables',lambda row: row['value'].update(solar_thermal=s.model_dump(mode='json')))
    legal=request(area=90);legal['building_id']=doc.id
    body=dict(revision=doc.revision,legal_scope=legal,solar_thermal=s.model_dump(mode='json'))
    before=doc.model_dump_json()
    assert main.workflow(doc,penb_workflow.report(doc))['calculation']['ready_for_working_preview']
    result=penb_pipeline.preview(doc,penb_pipeline.Request.model_validate(body))
    assert result['ready_to_calculate'],result['blockers']
    assert result['module_3_solar_handoff']['service_origin_by_zone'] == {'heating':{zone_id:'existing'},'dhw':{}}
    basis = s.source_basis.model_dump(mode='json')
    body['measures_package'] = dict(id='envelope',source_basis=basis,
        changes=[dict(id='wall',title='Doložené zateplení stěny',source_basis=basis,
            path='constructions.wall.u_w_m2k',value=.2)],
        measures=[dict(id='wall',description='Doložené zateplení stěny',technical_feasibility_basis=basis)],
        indoor_environment_and_cost_effectiveness_basis=basis)
    retained = penb_pipeline.preview(doc,penb_pipeline.Request.model_validate(body))
    assert retained['ready_to_calculate'],retained['blockers']
    body['measures_package']['changes'][0].update(path='heating.performance',value=.9)
    rejected_plant = penb_pipeline.preview(doc,penb_pipeline.Request.model_validate(body))
    assert not rejected_plant['ready_to_calculate']
    assert any('hranici instalované solární' in b['reason'] for b in rejected_plant['blockers'])
    del body['solar_thermal']
    rejected=penb_pipeline.preview(doc,penb_pipeline.Request.model_validate(body))
    assert not rejected['ready_to_calculate']
    assert any('vynechat' in b['reason'] for b in rejected['blockers'])
    assert doc.model_dump_json()==before
    original.write_bytes(b'The registered connection document changed')
    with pytest.raises(ValueError,match='původní podklad zapojení'):
        main.selection(doc,s)


def test_solar_object_cannot_be_registered_in_another_source_group():
    doc,s=document_with_solar()
    raw=deepcopy(penb.input_map(doc)['renewables']);raw['key']='heating'
    with pytest.raises(ValueError,match='výhradně'):
        penb.Input.model_validate(raw)


def test_residual_ports_keep_original_loss_ownership_and_auxiliary_once():
    from backend.penb_assessment_models import Assessment
    doc,s=document_with_solar();cfg=Assessment.model_validate(main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    s=spec();cfg.hot_water.enabled=True;cfg.hot_water.hot_c=55;cfg.hot_water.cold_c=10
    n=48;heat=np.array([[.3]*n,[.1]*n]);useful=np.array([[.15]*n,[.05]*n])
    downstream=useful+np.array([[.03]*n,[.01]*n])
    result=main.service_ports(dict(system=s,irradiance=[800.]*n,outdoor=[10.]*n,source={}),
        cfg,{}, {},heat,useful,downstream)
    assert np.sum(heat-result['residual_heating_by_zone'])==pytest.approx(result['heating'].sum())
    assert np.sum(downstream-result['residual_dhw_by_zone'])==pytest.approx(result['dhw'].sum())
    for i in range(n):
        assert result['residual_dhw_by_zone'][0,i]/3==pytest.approx(result['residual_dhw_by_zone'][1,i])
    assert np.all(result['residual_dhw_by_zone']>=downstream-useful-1e-12)
    expected=sum(r['pump_kwh']+r['controller_kwh'] for r in result['audit']['hourly'])
    assert (result['pump_heating']+result['pump_dhw']).sum()==pytest.approx(expected)


def test_reference_and_unsupported_compositions_are_rejected_before_calculation():
    from backend.penb_assessment_models import Assessment
    doc,s=document_with_solar();cfg=Assessment.model_validate(main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    with pytest.raises(ValueError,match='referenční'):
        main.coupled_systems(None,None,cfg,solar_context={},is_reference=True)
    cfg.pv.immersion_kw=2
    with pytest.raises(ValueError,match='sdílený zásobník'):
        main.validate(cfg,s)
    cfg.pv.immersion_kw=0
    cfg.pv.battery_kwh=1
    with pytest.raises(ValueError,match='battery_subsystem'):
        main.validate(cfg,s)
    cfg.pv.battery_kwh=0
    with pytest.raises(ValueError,match='Společné řízení'):
        main.validate(cfg,s,active_systems=object())
    with pytest.raises(ValueError,match='opatření'):
        main.validate(cfg,s,measures_package=object())


def test_old_request_serialization_omits_unused_solar_port():
    legal=request(area=90)
    body=penb_pipeline.Request(revision=1,legal_scope=legal)
    assert 'solar_thermal' not in body.model_dump(mode='json')


@pytest.mark.parametrize("replacement", [False, True])
def test_h_solar_actual_service_year_replays_physical_purchase_ports(replacement):
    from backend import penb_alternative_solar_thermal as alternative
    from backend.penb_alternative_pv import _compile
    from backend.penb_assessment_calc import coupled_systems

    document = supplied(demo_document('SYNTHETIC solar alternative baseline'), profile='Obyt1', residential=True)
    configuration = penb_workflow.configuration(document)
    compiled = _compile(document, configuration)
    system = spec(serve_dhw=False)
    installed = None
    if replacement:
        installed = system.model_copy(deep=True)
        installed.collector.area_m2 *= .5
        before = main.coupled_systems(compiled['actual'], compiled['services'], configuration,
            solar_context=main.context(configuration, installed))
    else:
        before = coupled_systems(compiled['actual'], compiled['services'], configuration)
    after = main.coupled_systems(compiled['actual'], compiled['services'], configuration,
        solar_context=main.context(configuration, system))
    results = {role: {'cases': {'actual': result}} for role,result in (('before', before), ('after', after))}
    before_book = alternative.physical_book(configuration, compiled, results['before'], document.id, system=installed)
    after_book = alternative.physical_book(configuration, compiled, results['after'], document.id, system=system)
    assert len(after_book.hour_of_year) == 8760
    assert before_book.other_load_profile_kwh == after_book.other_load_profile_kwh
    assert sum(after_book.ports[0].hourly_kwh) < sum(before_book.ports[0].hourly_kwh)
    assert after['systems']['carriers']['onsite_solar_thermal'] > 0
    assert sum(after_book.ports[0].hourly_kwh) == pytest.approx(after['systems']['carriers']['gas'])
    if replacement:
        from backend import penb_combined_costs
        from backend.penb_alternative_models import Economics
        from test_penb_alternative_cashflow import economics

        rates = economics()
        rates['tariffs'][-1]['port_id'] = 'grid'
        rates = Economics.model_validate(rates)
        combined = penb_combined_costs.evaluate(
            (configuration,compiled['services'],before),(configuration,compiled['services'],after),
            rates,document.id,solar_systems=(installed,system))
        assert combined['before_book_sha256'] != combined['after_book_sha256']
        with pytest.raises(ValueError,match='native solar source book'):
            penb_combined_costs.evaluate(
                (configuration,compiled['services'],before),(configuration,compiled['services'],after),
                rates,document.id,solar_systems=(installed,installed))



def test_solar_residual_heating_and_dhw_share_one_backup_runtime_budget():
    from backend import penb_solar_thermal_services
    from test_penb_assessment import service_fixture
    from test_penb_shared_supply import configuration

    cfg, services, thermal = service_fixture()
    cfg.hot_water.enabled = True
    cfg.hot_water.storage_l = cfg.hot_water.pipe_length_m = 0.
    cfg.hot_water.hot_c, cfg.hot_water.cold_c = 55., 10.
    cfg.hot_water.generator.auxiliary_active_w = 0.
    cfg.shared_heating_dhw_supply = configuration()
    services['zones']['z']['dhw_l'] = [3600/(4.18*45)]*8760
    result = penb_solar_thermal_services.calculate(thermal, services, cfg,
        solar_context=dict(system=spec(), irradiance=[650.]*8760, outdoor=[12.]*8760,
                           source={'fixture':'prescribed solar plane'}))
    solar = result['solar_thermal']
    shared = result['shared_heating_dhw_dispatch']
    source = shared['sources'][0]['services']
    heating = solar['residual_H_generator_need_kwh']
    water = solar['residual_DHW_generator_need_kwh']
    assert shared['shared_device_time_counted_once']
    assert heating < 8760 and water < 8760
    assert source['heating']['useful_output_kwh'] == pytest.approx(heating)
    assert source['dhw']['useful_output_kwh'] == pytest.approx(water)
    assert source['heating']['active_hours'] == pytest.approx(heating/8)
    assert source['dhw']['active_hours'] == pytest.approx(water/4)
    assert shared['sources'][0]['active_hours'] == pytest.approx(heating/8+water/4)
    assert result['maximum_carrier_use_balance_error_kwh'] < 1e-8


def test_solar_dhw_displaces_only_tapping_heat_before_backup_efficiency():
    from backend import penb_solar_thermal_services
    from test_penb_assessment import service_fixture

    cfg, services, thermal = service_fixture()
    water = cfg.hot_water
    water.enabled = True
    water.hot_c, water.cold_c = 55., 10.
    water.storage_l, water.storage_loss_wh_l_day = 100., 4.8
    water.pipe_length_m, water.pipe_loss_wh_m_day = 20., 120.
    water.pipe_loss_operation = 'draw_hours'
    water.generator.kind, water.generator.carrier = 'boiler', 'gas'
    water.generator.performance, water.generator.auxiliary_active_w = .8, 0.
    water.generator.fuel_energy_basis = 'net_calorific_value'
    draws = np.tile([0.]*17+[150.]+[0.]*6, 365)
    services['zones']['z']['dhw_l'] = draws.tolist()
    irradiation = ([0.]*8+[650.]*8+[0.]*8)*180+[0.]*(185*24)
    result = penb_solar_thermal_services.calculate(thermal, services, cfg,
        solar_context=dict(system=spec(serve_heating=False),
                           irradiance=irradiation,
                           outdoor=[12.]*8760, source={'fixture':'prescribed solar plane'}),
        include_hourly_carriers=True)

    book = result['solar_thermal']
    solar = np.array([hour['dhw_kwh'] for hour in book['hourly']])
    useful = draws*4.18*45/3600
    # The backup tank loses heat every hour; its pipe only loses heat on draw.
    downstream = .02 + .10*(draws > 0)
    assert 0. < solar.sum() < useful.sum()
    assert np.all(solar <= useful+1e-10)
    assert np.allclose(result['hourly_carriers_kwh']['gas'], (useful+downstream-solar)/.8,
                       rtol=0., atol=1e-10)
    assert book['residual_DHW_generator_need_kwh'] == pytest.approx(
        useful.sum()+downstream.sum()-solar.sum())
    assert result['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw'] == pytest.approx(solar.sum())


def test_district_heating_package_requires_independent_dhw_solar():
    from backend.penb_assessment_models import Assessment
    from backend.penb_pipeline_measures import Package

    doc, heating_solar = document_with_solar()
    cfg = Assessment.model_validate(main.workflow(doc, penb_workflow.report(doc))['calculation']['configuration'])
    cfg.hot_water.enabled = True
    cfg.hot_water.hot_c, cfg.hot_water.cold_c = 55., 10.
    solar = spec(serve_heating=False)
    basis = solar.source_basis
    district = cfg.heating.model_dump(mode='json')
    district.update(kind='district', carrier='district_efficient_other')
    package = Package(id='district', source_basis=basis,
        changes=[dict(id='district', title='Připojení na dodávku tepla', source_basis=basis,
                      path='heating', value=district)],
        measures=[dict(id='district', description='Připojení vytápění na dodávku tepla',
                       technical_feasibility_basis=basis)],
        indoor_environment_and_cost_effectiveness_basis=basis)
    assert main.validate(cfg, solar, measures_package=package) == solar
    with pytest.raises(ValueError, match='mění hranici'):
        main.validate(cfg, heating_solar, measures_package=package)


def test_heating_pump_package_preserves_dhw_source_and_solar_boundary():
    from backend.penb_pipeline_measures import Package
    from test_penb_seasonal_heat_pump_acceptance import configured_case

    cfg, evidence, _ = configured_case()
    cfg.seasonal_heat_pump_evidence = evidence
    solar = spec(serve_heating=False)
    basis = solar.source_basis
    package = Package(id='pump', source_basis=basis,
        changes=[dict(id='pump', title='Modernizace sdílení tepla', source_basis=basis,
                      path='heating.emission_efficiency', value=.92),
                 dict(id='pump', title='Doložená účinnost sdílení', source_basis=basis,
                      path='seasonal_heat_pump_evidence.heating.emission_efficiency', value=.92)],
        measures=[dict(id='pump', description='Modernizace zdroje vytápění',
                       technical_feasibility_basis=basis)],
        indoor_environment_and_cost_effectiveness_basis=basis)
    assert main.validate(cfg, solar, measures_package=package) == solar
    raw = package.model_dump(mode='json')
    raw['changes'][0].update(path='seasonal_heat_pump_evidence.dhw_allocation.generator_id', value='other')
    with pytest.raises(ValueError, match='samostatný zdroj'):
        main.validate(cfg, solar, measures_package=Package.model_validate(raw))


def test_solar_buffer_displaces_room_heat_without_reducing_active_ahu_coil(monkeypatch):
    from types import SimpleNamespace
    from backend import penb_pipeline_services, penb_active_composition
    from test_penb_assessment import service_fixture
    from test_epb_building import analytic_case

    cfg, services, thermal = service_fixture()
    terminals = [SimpleNamespace(zone_id=zid) for zid in services['zones']]
    active = SimpleNamespace(ahu={'actual': SimpleNamespace(central_groups=None,zones=terminals)}, chp={},
        local_generation={}, local_generation_network={}, cold_storage={},
        cooling_heat_reuse=None, cooling_heat_allocation=None, cooling_heat_storage=None,
        model_dump=lambda **kw: {})
    zeros = np.zeros((1,8760))
    coil = dict(heating_need=np.full((1,8760),.2), humidity_heat_need=zeros, ventilation_electricity=zeros,
        cooling_electricity=zeros, humidity_electricity=zeros, source_records={})
    monkeypatch.setattr(penb_active_composition, 'coil_energy_ports', lambda *args: coil)
    physical = analytic_case()
    baseline = penb_pipeline_services.calculate(thermal,services,cfg,case=physical,active_systems=active)
    selected = penb_pipeline_services.calculate(thermal,services,cfg,case=physical,active_systems=active,
        solar_context=dict(system=spec(serve_dhw=False),irradiance=[650.]*8760,outdoor=[12.]*8760,
                           source={'fixture':'prescribed solar plane'}))
    assert selected['active_systems_source_ports']['heating_coil_generator_need_kwh'] == pytest.approx(.2*8760)
    assert selected['solar_thermal']['original_H_generator_need_kwh'] == pytest.approx(8760.)
    assert selected['carriers']['onsite_solar_thermal'] > 0
    assert selected['carriers']['electricity'] < baseline['carriers']['electricity']
    assert selected['maximum_carrier_use_balance_error_kwh'] < 1e-8


@pytest.mark.parametrize(('battery', 'layered'), [(False, False), (True, False), (False, True), (True, True)],
    ids=['CHP-solar', 'CHP-solar-PV-battery', 'CHP-layered-DHW', 'CHP-layered-DHW-PV-battery'])
def test_native_solar_chp_dispatch_uses_residual_heat_and_excludes_solar_from_imports(battery, layered):
    from backend import penb_active_coupling, penb_active_acceptance
    from backend.penb_active_systems import ActiveSystems
    from test_penb_active_ahu_annual import native
    from test_penb_assessment import service_fixture
    from test_penb_chp_annual import profile, BASIS
    from test_penb_chp_national import policy

    physical, services = native()
    cfg, _, _ = service_fixture()
    services['zones']['Z1'].update(lighting_kwh=[.15]*8760, reference_lighting_kwh=[.15]*8760, dhw_l=[0.]*8760)
    services.update(other_electricity_kwh=[0.]*8760, pv_irradiation_w_m2=[0.]*8760)
    if battery:
        from backend import penb_pv_accounting
        from test_penb_pv15316_integration import selected_pv
        from test_penb_battery_book import spec as battery_spec

        services['pv_irradiation_w_m2'] = [400. if i%2 == 0 else 0. for i in range(8760)]
        cfg.pv = selected_pv()
        cfg.pv.accounting_evidence = penb_pv_accounting.AccountingEvidence(method=penb_pv_accounting.METHOD,
            source_basis=spec().source_basis, production_location='on_assessed_building',
            producer_allocation='only_assessed_building')
        cfg.pv.battery_subsystem = battery_spec()
        cfg = type(cfg).model_validate(cfg.model_dump(mode='json'))
    system = spec(serve_dhw=False)
    if layered:
        from test_penb_solar_shared_store import system as layered_system
        from test_penb_solar_electric_composition import prepared

        system = layered_system(8760)
        store = system.method_a_store
        sid = next(iter(store.available_fractions_hourly))
        store.available_fractions_hourly[sid] = ([1.]*24 + [0.]*24)*182 + [1.]*24
        water_cfg, water_services, _ = prepared()
        cfg.hot_water = water_cfg.hot_water
        services['zones']['Z1']['dhw_l'] = water_services['zones']['z']['dhw_l']
    raw = profile(physical, services, net=True).model_dump(mode='json')
    raw['availability'] = [True]*8760
    raw['profile']['minimum_continuous_thermal_output_kw'] = .05
    raw['profile']['standby'].update(standing_heat_loss_kw=0., pilot_thermal_input_kw=0., auxiliary_power_kw=0.)
    active = ActiveSystems(method='source-owned-active-systems-composition-v1', chp={'actual':raw},
        chp_national={'actual':policy(aw=.3)}, chp_backup={'actual':dict(
            heating='base_heating_source', humidity='absent',
            dhw='base_DHW_source' if layered else 'absent', source_basis=BASIS)})
    if layered:
        conflict = active.model_copy(deep=True)
        conflict.chp['actual'].system_id = sid
        with pytest.raises(ValueError, match='podruhé výkonový rozpočet'):
            main.validate(cfg, system, active_systems=conflict)
    compiled = dict(actual=physical, services=services,
        configuration_sha256=penb_active_acceptance.digest(cfg.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),
        pipeline_active_original_services=services, pipeline_solar_thermal=system.model_dump(mode='json'))
    if not battery and not layered:
        from backend import penb_active_variants, penb_alternative_solar_thermal
        from backend.penb_active_composition import physical_sha
        from backend.penb_chp_alternative import CHPInstallationDesign
        from backend.penb_pipeline_measures import Package
        from backend.penb_recommendation_factory import CombinationContext, compose

        basis = system.source_basis
        baseline = Package(id='baseline', source_basis=basis,
            changes=[dict(id='wall', title='Doložené zateplení stěny', source_basis=basis,
                path='constructions.wall.u_w_m2k', value=.2)],
            measures=[dict(id='wall', description='Doložené zateplení stěny', technical_feasibility_basis=basis)],
            indoor_environment_and_cost_effectiveness_basis=basis)
        solar_design = penb_alternative_solar_thermal.SolarThermalAlternative(
            assessment_id='solar', source_basis=basis, physical_input_sha256=physical_sha(physical),
            services_sha256=penb_active_acceptance.digest(services), after_solar_thermal=system)
        chp_design = CHPInstallationDesign(assessment_id='chp', source_basis=basis, technical_basis=basis,
            after_chp=active.chp['actual'], after_national=active.chp_national['actual'],
            after_backup=active.chp_backup['actual'].model_dump(mode='json'), after_nameplate=dict(
                system_id=active.chp['actual'].system_id, nominal_thermal_output_kw=12.,
                nominal_gross_electric_output_kw=3., source_basis=basis))
        from backend.penb_alternative_intake import digest as intake_digest
        ctx = CombinationContext(kind='penb_source_combination_context_v1', package_id='combination',
            study_id='study', baseline_package_sha256=intake_digest(baseline.model_dump(mode='json')),
            selected_candidate_ids=['solar','chp'], source_basis=basis,
            indoor_environment_and_cost_effectiveness_basis=basis)
        package = Package.model_validate_json(compose(
            baseline, {'solar':solar_design,'chp':chp_design}, ctx).model_dump_json())
        assert package.alternative_measure_ids == {'solar':['solar'],'chp':['chp']}
        active = penb_active_variants.derive(None,compiled,cfg,package)
        assert penb_alternative_solar_thermal.validate_recommendation(
            package,compiled,cfg,active_systems=active) == solar_design
        compiled['pipeline_active_systems'] = active.model_dump(mode='json')
    result = penb_active_coupling.coupled_systems(physical, services, cfg, active_systems=active,
        compiled=compiled, solar_context=main.context(cfg, system))
    calculated = result['systems']
    solar = calculated['solar_thermal']
    chp = calculated['CHP_annual_physical']
    if layered:
        assert 0 < solar['residual_DHW_generator_need_kwh'] < solar['original_DHW_generator_need_kwh']
        assert solar['annual_store_carriers_kwh']['electricity'] > 0
        assert chp['annual_heat_by_service_kwh']['dhw'] > 0
        for use, port in [('dhw', 'DHW'), ('heating', 'H')]:
            assert chp['annual_heat_by_service_kwh'][use] + sum(chp['backup_heat_by_service_kwh'][use]) == pytest.approx(
                solar[f'residual_{port}_generator_need_kwh'])
    else:
        assert 0 < solar['residual_H_generator_need_kwh'] < solar['original_H_generator_need_kwh']
        assert chp['annual_heat_by_service_kwh']['heating'] + chp['annual']['backup_heat_required_kwh'] == pytest.approx(
            solar['residual_H_generator_need_kwh'])
    assert chp['annual']['useful_heat_output_kwh'] > 0.
    assert calculated['carriers']['onsite_solar_thermal'] > 0.
    assert 'onsite_solar_thermal' not in calculated['CHP_national_accounting']['annual_physical_carrier_import_kwh']
    if battery:
        store = calculated['photovoltaic_battery_subsystem']['calculation']
        assert store['annual_charge_input_kwh'] > 0. and store['annual_terminal_battery_output_kwh'] > 0.
        assert all(hour['battery_charge_ac_kwh'] == 0.
                   for hour in store['physical']['hourly'][1::2])
        assert calculated['CHP_PV_composition']['source_order'] == 'CHP_NET_before_PV_then_PV_only_battery'
        assert sum(hour['total_physical_grid_export_kwh'] for hour in calculated['hourly']) == pytest.approx(
            chp['annual']['physical_grid_export_kwh']+sum(hour['export_kwh'] for hour in calculated['hourly']))
    proof = penb_active_acceptance.evaluate(cfg, compiled, result)
    assert proof['verified'], proof


@pytest.mark.parametrize('code, expected_ambient', [('OUT', 5.), ('HS', 21.), ('NHS', 13.)])
@pytest.mark.parametrize('layered', [False, True])
def test_collector_loop_location_and_room_loss_ownership(code, expected_ambient, layered):
    from test_penb_solar_shared_store import system as layered_system
    from test_penb_solar_electric_composition import prepared

    n = 48
    cfg, meta, _ = prepared()
    cfg.zones = {'z': next(iter(cfg.zones.values()))}
    system = layered_system(n) if layered else spec(serve_dhw=False, heating_minimum_c=15.)
    raw = system.model_dump(mode='json')
    raw['collector']['loop_location'] = dict(code=code, source_basis=raw['source_basis'],
        heated_zone_id=None if code == 'OUT' else 'z')
    raw['collector']['loop_loss_w_k'] = 3.
    system = main.hourly.System.model_validate(raw)
    thermal = dict(hourly=[dict(zones={'z': dict(air_temperature_c=21.)}) for _ in range(n)])
    heating = np.array([[2., 0.]*24])
    water = np.ones((1,n))
    context = dict(system=system, irradiance=[450.]*24 + [0.]*24, outdoor=[5.]*n, source={})
    ports = main.service_ports(context,cfg,thermal,meta,heating,water,water)
    audit = ports['audit']
    location = audit['collector_loop_location_audit']
    assert location['ambient_c'] == [expected_ambient]*n
    losses = [row['loop_loss_kwh'] for row in audit['hourly']]
    assert any(loss > 0. for loss in losses)
    for row in audit['hourly']:
        assert row['collector_kwh'] - row['loop_loss_kwh'] == pytest.approx(row['accepted_solar_kwh'])
    expected = [loss if code == 'HS' and i%2 == 0 else 0. for i,loss in enumerate(losses)]
    assert location['recoverable_to_heated_zone_kwh'] == pytest.approx(expected)
    if code == 'HS':
        assert ports['recoverable_by_zone']['z'] == pytest.approx(expected)
    else:
        assert not ports.get('recoverable_by_zone')


def test_nhs_loss_enters_only_the_documented_unheated_zone():
    from test_penb_solar_electric_composition import prepared

    cfg, meta, _ = prepared()
    heated = next(iter(cfg.zones.values()))
    cfg.zones = {'z': heated, 'attic': heated.model_copy(update=dict(heating_enabled=False, cooling_enabled=False))}
    meta['zones']['attic'] = deepcopy(meta['zones']['z'])
    selected = spec(serve_dhw=False, heating_minimum_c=15.)
    selected.collector.loop_location = main.hourly.CollectorLoopLocation(
        code='NHS', heated_zone_id='z', unheated_zone_id='attic', source_basis=selected.source_basis)
    n = 48
    thermal = dict(hourly=[dict(zones={'z': dict(air_temperature_c=21.), 'attic': dict(air_temperature_c=14.)})
                           for _ in range(n)])
    loads = np.array([[2., 0.]*24, [0.]*n])
    ctx = dict(system=selected, irradiance=[450.]*24 + [0.]*24, outdoor=[5.]*n, source={})
    zeros = np.zeros_like(loads)
    result = main.service_ports(ctx,cfg,thermal,meta,loads,zeros,zeros)
    audit = result['audit']
    assert audit['collector_loop_location_audit']['ambient_c'] == [13.]*n
    assert not any(audit['collector_loop_location_audit']['recoverable_to_heated_zone_kwh'])
    assert set(result['recoverable_by_zone']) == {'attic'}
    losses = [row['loop_loss_kwh'] for row in audit['hourly']]
    assert sum(losses) > 0.
    assert result['recoverable_by_zone']['attic'] == pytest.approx(losses)
    cfg.zones['attic'].heating_enabled = True
    with pytest.raises(ValueError, match='nevytápěná a nechlazená'):
        main.service_ports(ctx,cfg,thermal,meta,loads,zeros,zeros)


@pytest.mark.parametrize("mode", ["heating", "preheat", "cold_start"])
def test_nhs_heat_reaches_heated_room_through_partition_only(mode):
    from backend import epb_building
    from test_epb_building import analytic_case
    from test_penb_solar_electric_composition import prepared

    raw = analytic_case(heat_b=0., cool_b=0.).model_dump(mode='json')
    attic = raw['zones'][1]
    attic['unconditioned'] = True
    for hour in attic['hours']:
        hour.update(heating_enabled=False, cooling_enabled=False)
    physical = epb_building.Building.model_validate(raw)
    cfg, meta, _ = prepared()
    use = next(iter(cfg.zones.values()))
    cfg.zones = {'Z1': use, 'Z2': use.model_copy(update=dict(heating_enabled=False, cooling_enabled=False))}
    template = meta['zones']['z']
    meta['zones'] = {z:deepcopy(template) for z in cfg.zones}
    meta['zones']['Z2']['dhw_l'] = [0.]*8760
    selected = spec(serve_heating=False) if mode != "heating" else spec(serve_dhw=False, heating_minimum_c=15.)
    if mode == "preheat":
        selected.dhw_preheat_before_backup_basis = selected.source_basis
    elif mode == "cold_start":
        selected.cold_start_boundary_basis = selected.source_basis
    selected.collector.loop_location = main.hourly.CollectorLoopLocation(
        code='NHS', heated_zone_id='Z1', unheated_zone_id='Z2', source_basis=selected.source_basis)
    ctx = dict(system=selected, irradiance=([0.]*8+[650.]*8+[0.]*8)*365, outdoor=[0.]*8760,
               source={'fixture':'analytic partition and declared collector plane'})
    baseline = epb_building.calculate(physical,include_hourly=True)
    result = main.coupled_systems(physical,meta,cfg,solar_context=ctx)
    assert sum(result['applied_recoveries_kwh']['Z2']) > 0.
    assert not any(result['applied_recoveries_kwh']['Z1'])
    assert result['thermal']['annual_heating_need_kwh'] < baseline['annual_heating_need_kwh']
    assert result['thermal']['maximum_partition_balance_error_w'] < 1e-7
    if mode != 'heating':
        book = result['systems']['solar_thermal']
        assert book['dhw_draw_boundary'] == ('preheat_before_external_backup' if mode == 'preheat' else 'full_temperature_tapping')
        useful = book['original_useful_DHW_kwh']
        assert 0. < book['annual']['dhw_kwh'] < useful
        assert book['annual']['dhw_kwh'] + book['residual_DHW_generator_need_kwh'] == pytest.approx(useful)
        if mode == 'preheat':
            assert book['periodic_temperature_error_k'] < 1e-8
        else:
            assert book['periodic_temperature_error_k'] is None
            assert book['initial_layer_temperatures_c'] == [selected.cold_water_c]*4


@pytest.mark.parametrize("replacement", [False, True])
def test_envelope_package_keeps_registered_solar_and_recalculates_its_contribution(replacement):
    from backend import penb_pipeline_calculation, penb_pipeline_variant_review, penb_project_adapter
    from backend.penb_pipeline_measures import Package

    doc, system = document_with_solar()
    from backend.penb_assessment_models import Assessment

    cfg = Assessment.model_validate(main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    cfg.include_gain_attribution = False
    basis = system.source_basis
    original_u = cfg.constructions['wall'].u_w_m2k
    package = Package(id='envelope', source_basis=basis,
        changes=[dict(id='wall', title='Zateplení vnější stěny', source_basis=basis,
            path='constructions.wall.u_w_m2k', value=original_u*.75)],
        measures=[dict(id='wall', description='Zateplení vnější stěny', technical_feasibility_basis=basis)],
        indoor_environment_and_cost_effectiveness_basis=basis)
    expected_system = system
    if replacement:
        from backend.penb_active_composition import physical_sha
        from backend.penb_alternative_pv import digest
        from backend.penb_pipeline_measures import apply

        changed = penb_project_adapter.compile_project(doc,apply(cfg,package))
        expected_system = system.model_copy(deep=True)
        expected_system.collector.area_m2 *= .8
        raw = package.model_dump(mode='json')
        raw.update(solar_designs={'replace_solar':dict(assessment_id='replace_solar',source_basis=basis,
            physical_input_sha256=physical_sha(changed['actual']),services_sha256=digest(changed['services']),
            after_solar_thermal=expected_system,installed_system_sha256=main.digest(system.model_dump(mode='json')))},
            included_alternative_ids=['replace_solar'],alternative_measure_ids={'replace_solar':['replace_solar']})
        raw['measures'].append(dict(id='replace_solar',description='Výměna solární termiky',
            technical_feasibility_basis=basis,reporting_step='systems'))
        package = Package.model_validate(raw)
    original = doc.model_dump_json()
    compiled = penb_project_adapter.compile_project(doc,cfg)
    result = penb_pipeline_calculation.calculate(compiled,cfg,
        source_document=doc,solar_thermal=system,measures_package=package)
    cases = result['cases']
    actual, combined = (cases[key]['systems']['solar_thermal'] for key in ('actual','recommended_package'))
    assert actual['input'] == system.model_dump(mode='json')
    assert combined['input'] == expected_system.model_dump(mode='json')
    if replacement:
        before = cases['before_alternatives']['systems']['solar_thermal']
        assert before['input'] == actual['input']
        assert before['original_H_generator_need_kwh'] == pytest.approx(combined['original_H_generator_need_kwh'])
        assert before['annual']['heating_kwh'] > combined['annual']['heating_kwh']
    assert 0 < combined['original_H_generator_need_kwh'] < actual['original_H_generator_need_kwh']
    assert 0 < combined['annual']['heating_kwh'] < actual['annual']['heating_kwh']
    assert result['combined_measures_review']['recovery_binding']['verified']
    assert 'solar_thermal' not in cases['recommended_package_reference']['systems']
    review = penb_pipeline_variant_review.evaluate(cfg,compiled,result,package,doc)
    assert review['variants']['recommended_package']['solar_thermal_source_review']['verified'], review['blockers']
    assert doc.model_dump_json() == original


def test_h_replacement_prepare_binds_registered_solar_and_post_envelope_operands(monkeypatch):
    from types import SimpleNamespace
    from backend import penb_alternative_intake, penb_alternative_study, penb_project_adapter
    from backend import penb_alternative_solar_thermal as provider
    from backend.penb_active_composition import physical_sha
    from backend.penb_alternative_models import Candidate
    from backend.penb_alternative_pv import digest
    from backend.penb_assessment_models import Assessment
    from backend.penb_pipeline_measures import Package, apply
    from test_penb_alternative_cashflow import candidate

    doc, installed = document_with_solar()
    cfg = Assessment.model_validate(main.workflow(doc,penb_workflow.report(doc))['calculation']['configuration'])
    raw = candidate('renewables')
    raw['design']['provider_id'] = 'renewables_solar_thermal_v1'
    raw['economics']['tariffs'][-1]['port_id'] = 'grid'
    proposal = Candidate.model_validate(raw)
    source_basis = installed.source_basis.model_copy(update={'sha256':proposal.design.source_ref.asset_sha256})
    package = Package(id='envelope', source_basis=source_basis,
        changes=[dict(id='wall',title='Doložené zateplení stěny',source_basis=source_basis,
            path='constructions.wall.u_w_m2k',value=.2)],
        measures=[dict(id='wall',description='Doložené zateplení stěny',technical_feasibility_basis=source_basis)],
        indoor_environment_and_cost_effectiveness_basis=source_basis)
    compiled = penb_project_adapter.compile_project(doc,apply(cfg,package))
    candidate_system = installed.model_copy(deep=True)
    candidate_system.collector.area_m2 *= 2
    design = provider.SolarThermalAlternative(assessment_id=proposal.id,source_basis=source_basis,
        physical_input_sha256=physical_sha(compiled['actual']),services_sha256=digest(compiled['services']),
        installed_system_sha256=main.digest(installed.model_dump(mode='json')),after_solar_thermal=candidate_system)
    receipt = dict(source_intake_complete=True,preview_sha256='preview',baseline=dict(
        full_package=package.model_dump(mode='json'),excluded_alternative_measure_ids=[]))
    monkeypatch.setattr(penb_alternative_study,'_source',lambda *_:(doc,SimpleNamespace(candidates=[proposal]),receipt))
    monkeypatch.setattr(penb_alternative_intake,'_ref',lambda *_:(design.model_dump(mode='json'),{}))
    prepared = provider.prepare(doc.id,doc.revision,'study',proposal.id)
    assert prepared['before']['solar_installed'] == installed
    assert prepared['after']['solar_design'] == design
    assert prepared['configuration'].constructions['wall'].u_w_m2k == .2
