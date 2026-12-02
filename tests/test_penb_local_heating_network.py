"""Independent local-device priority/fuel budgets on one retained RC network.

Authored complete thermal-port witnesses isolate generator equations. The
separate actual M2 recurrence check is still a component test, not a whole
building/project/document or commercial comparison acceptance.
"""
from copy import deepcopy
import math
import numpy as np
import pytest
from backend import epb_building,penb_systems,penb_local_cold_main as old,penb_local_heating_network as net
from backend.penb_active_systems import ActiveSystems,METHOD as ACTIVE
from test_penb_local_cold_main import context,local_design,basis


def two_zone_case():
    case,services,thermal,cfg=context()
    raw=case.model_dump(mode='json');second=deepcopy(raw['zones'][0]);second['id']='Z2';raw['zones'].append(second)
    case=epb_building.Building.model_validate(raw)
    services['zones']['Z2']=deepcopy(services['zones']['Z1'])
    cfg.zones['Z2']=cfg.zones['Z1'].model_copy(deep=True)
    for row in thermal['hourly']:
        row['zones']['Z2']=dict(power_w=2000.,air_temperature_c=20.,radiant_temperature_c=20.,operative_temperature_c=20.)
        row['zones']['Z1'].update(air_temperature_c=20.,radiant_temperature_c=20.,operative_temperature_c=20.)
    thermal.update(input_sha256=old.physical_sha(case),annual_heating_need_kwh=26280.)
    thermal['zones'].append(dict(id='Z2',annual_heating_need_kwh=17520.,annual_cooling_need_kwh=0.))
    return case,services,thermal,cfg


def policy():
    return dict(method='CZ264-2024-independent-local-network-heating-reference-v1',source_basis=basis('CZ-reference'),
        heating_generation_efficiency=.92,heating_distribution_efficiency=.9,heating_emission_efficiency=.88,
        heating_carrier='gas',actual_source_inherited=False,
        reference_auxiliary=dict(source_basis=basis('independent-reference-pump'),pump_rated_power_w=20.,
            pump_power_basis='control_adjusted_average',pump_control_factor=.54,regulation_power_w=0.,other_power_w=0.,
            operating_fraction=1.,operation='when_service_demand'),
        reference_auxiliary_topology_basis=basis('own-reference-topology'),
        reference_auxiliary_topology='independently_source_declared_reference_not_actual_local_devices')


def device(case,services,ident,zid,*,fuel='gas',loss=20.,input_kw=10.,available=1.):
    raw=local_design(case,services);raw.update(system_id=ident,zone_id=zid)
    from backend import penb_local_generation15316
    raw['profile']['method']=penb_local_generation15316.PROFILE_METHOD_TR
    raw['profile']['formula_policy']['modulation_losses']='component_losses_at_current_input_TR_B3'
    raw['profile'].update(system_id=ident,fuel_carrier=fuel,burner_auxiliary_kw=0.,blower_auxiliary_kw=0.,standby_auxiliary_kw=0.)
    raw['profile']['loss_factors'].update(nominal_fuel_input_kw=input_kw,chimney_loss_on_percent=loss,
        chimney_load_exponent=0.,envelope_loss_percent=0.,envelope_location_factor=0.,pilot_loss_percent=0.,
        combustion_efficiency_lhv=.9,temperature_correction_percent_points_per_k=0.,test_air_temperature_c=20.)
    raw['profile']['loss_factors']['ventilation'].update(mode='flue_connected_none',specific_flow_m3_h_per_kw=0.)
    raw['available_operation_hours']=[available]*8760
    return old.AnnualLocalGeneration.model_validate(raw)


def active(case,services):
    devices=[device(case,services,'wood_primary','Z1',fuel='wood',available=.05),
        device(case,services,'gas_backup','Z1'),device(case,services,'gas_room2','Z2',loss=50.,input_kw=5.)]
    return ActiveSystems(method=ACTIVE,local_generation_network={'actual':devices},
        local_network_dispatch_basis=basis('source-ordered-priority'),local_network_reference={'classification':policy()})


@pytest.fixture(scope='module')
def calculated():
    case,services,thermal,cfg=two_zone_case();a=active(case,services)
    before=case.model_dump_json();req=np.array([[1.]*8760,[2.]*8760])
    ports=old.service_ports(old.RuntimeContext(a,case,case,'actual'),configuration=cfg,thermal=thermal,
        services=services,heating_required_by_zone=req,useful_cooling_by_zone=np.zeros_like(req))
    assert case.model_dump_json()==before
    return case,services,thermal,cfg,a,ports


def test_independent_decimal_source_priority_preserves_own_room_fuel_and_one_device_budget(calculated):
    case,services,thermal,cfg,a,ports=calculated;supply=ports['heating_supply'];books=ports['audit']['local_heating_network']['devices']
    # Z1:10kWfuel*.8*.05h=.4kWh; remaining .6/.8=.75kWhgas.
    # Z2:2kWh/.5=4kWhgas. Aggregate heat-share fuel(1.75/3.5)
    # would incorrectly assign these actual local fuels to the rooms.
    assert supply['generator_input_by_zone']['Z1']==pytest.approx([1.25]*8760,abs=1e-10)
    assert supply['generator_input_by_zone']['Z2']==pytest.approx([4.]*8760,abs=1e-10)
    assert supply['carriers']['wood']==pytest.approx([.5]*8760,abs=1e-10)
    assert supply['carriers']['gas']==pytest.approx([4.75]*8760,abs=1e-10)
    assert books[0]['hourly'][0]['unmet_useful_heat_kwh']==pytest.approx(.6)
    assert books[1]['hourly'][0]['useful_heat_delivered_kwh']==pytest.approx(.6)
    assert supply['maximum_unmet_kwh']==0.
    assert len(case.zones)==2 and ports['audit']['local_heating_network']['original_whole_physical_network_retained']
    for book in books:
        assert book['maximum_energy_residual_kwh']<1e-9
        assert max(row['burner_on_hours']+row['burner_off_hours']for row in book['hourly'])<=1.


def test_actual_root_source_book_preserves_per_zone_fuel_instead_of_heat_share(calculated):
    case,services,thermal,cfg,a,_=calculated
    out=penb_systems.calculate(thermal,services,cfg,local_cold_context=old.RuntimeContext(a,case,case,'actual'))
    assert out['annual_delivered_kwh']==pytest.approx(8760*5.25,rel=1e-10)
    for zid,own_fuel in [('Z1',1.25),('Z2',4.)]:
        assert out['zones'][zid]['heating_generator_input_kwh']==pytest.approx(8760*own_fuel,rel=1e-10)
        assert out['zones'][zid]['heating_kwh']==pytest.approx(8760*own_fuel,rel=1e-10)
    assert out['heating_source_dispatch']['mode']=='source_owned_priority_per_room_no_shared_device_budget_duplication'
    assert out['local_cold_source_ports']['local_heating_network']['all_required_rooms_served']
    assert not out['local_cold_source_ports']['local_heating_network']['can_issue']


def test_local_network_battery_preserves_multiple_fuels_and_sums_burner_loads_once():
    from backend import penb_battery_project, penb_pv_accounting
    from test_penb_battery_book import spec
    from test_penb_pv15316_integration import BASIS, selected_pv

    case, services, thermal, cfg = two_zone_case()
    services['pv_irradiation_w_m2'] = [182., 0.] * 4380
    selected = active(case, services)
    _, backup, room2 = selected.local_generation_network['actual']
    backup.profile.burner_auxiliary_kw = .8
    room2.profile.burner_auxiliary_kw = .25
    cfg.pv = selected_pv()
    cfg.pv.accounting_evidence = penb_pv_accounting.AccountingEvidence(
        method=penb_pv_accounting.METHOD, source_basis=BASIS,
        production_location='on_assessed_building', producer_allocation='only_assessed_building')
    cfg.pv.battery_subsystem = spec()
    result = penb_systems.calculate(thermal, services, cfg,
        local_cold_context=old.RuntimeContext(selected, case, case, 'actual'))

    # Backup runs .75/10 h and room 2 runs 4/5 h, for .06 + .20 kWh
    # electric. Daytime PV is .91 kWh: .26 direct and .65 into storage.
    assert result['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(8760 * 4.75)
    assert result['carrier_end_uses_kwh']['wood']['heating'] == pytest.approx(8760 * .5)
    assert result['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(0., abs=1e-8)
    assert result['carrier_end_uses_kwh']['onsite_solar']['heating'] == pytest.approx(4380 * .91)
    assert result['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(8760 * .26)
    assert result['hourly'][0]['battery_charge_kwh'] == pytest.approx(.65)
    assert result['hourly'][1]['battery_discharge_kwh'] == pytest.approx(.26)
    assert result['export_credit_kwh'] == 0.

    compiled = dict(actual=case, services=services, pipeline_active_original_services=services,
        pipeline_active_systems=selected.model_dump(mode='json'))
    cases = {'actual': dict(physical_input=case, thermal=thermal, systems=result)}
    _, _, projected = penb_battery_project.upstream_view(cfg, compiled, cases)
    replay = projected['actual']['systems']
    inputs = replay['photovoltaic_accounting']['input']
    assert inputs['epb_electricity_kwh']['heating'] == pytest.approx([.26] * 8760)
    assert inputs['other_carriers_kwh']['gas']['heating'] == pytest.approx([4.75] * 8760)
    assert inputs['other_carriers_kwh']['wood']['heating'] == pytest.approx([.5] * 8760)
    assert replay['local_cold_source_ports'] is result['local_cold_source_ports']


@pytest.mark.parametrize('field',['generator_input_by_zone','delivered_by_zone'])
def test_source_owned_zonal_books_must_conserve_the_physical_total(calculated,monkeypatch,field):
    case,services,thermal,cfg,a,ports=calculated;bad=deepcopy(ports)
    bad['heating_supply'][field]['Z1'][3]+=.01
    monkeypatch.setattr(old,'service_ports',lambda *args,**kwargs:bad)
    with pytest.raises(ValueError,match='conserve'):
        penb_systems.calculate(thermal,services,cfg,local_cold_context=old.RuntimeContext(a,case,case,'actual'))


@pytest.mark.parametrize('bad',['duplicate_device','reference_copy','missing_priority','missing_zone','extra_zone','source_hash','shared_source','second_generation_factor'])
def test_source_inventory_and_operating_budget_errors_cannot_enter_the_root(bad):
    case,services,thermal,cfg=two_zone_case();raw=active(case,services).model_dump(mode='json')
    if bad=='duplicate_device':raw['local_generation_network']['actual'][1]['system_id']='wood_primary';raw['local_generation_network']['actual'][1]['profile']['system_id']='wood_primary'
    elif bad=='reference_copy':raw['local_generation_network']['classification']=raw['local_generation_network']['actual']
    elif bad=='missing_priority':raw.pop('local_network_dispatch_basis')
    elif bad=='missing_zone':raw['local_generation_network']['actual'].pop()
    elif bad=='extra_zone':raw['local_generation_network']['actual'][2]['zone_id']='not_current'
    elif bad=='source_hash':raw['local_generation_network']['actual'][0]['physical_input_sha256']='f'*64
    elif bad=='second_generation_factor':cfg.heating.performance=.9
    else:
        from backend.penb_assessment_models import HeatingSupply
        cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=basis('competing-central-source'),
            common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[dict(id='central',
                source_basis=basis('central'),dedicated_to_heating=True,kind='boiler',carrier='gas',performance=.9,
                performance_basis='net_calorific_value',available_power_kw=10.,auxiliary_active_w=0.,
                auxiliary_operation='continuous_modulation_when_supplying')])
    with pytest.raises(ValueError):
        a=ActiveSystems.model_validate(raw)
        net.validate_configuration(a,cfg)
        net.validate_role_origins(a,cfg,dict(actual=case,services=services),dict(classification={'case':case},requirement=None))


def test_uncovered_native_heat_is_not_assigned_a_fictitious_backup():
    case,services,thermal,cfg=two_zone_case();a=active(case,services)
    a.local_generation_network['actual'][2].available_operation_hours=[.1]*8760
    with pytest.raises(ValueError,match='cannot cover zone Z2'):
        old.service_ports(old.RuntimeContext(a,case,case,'actual'),configuration=cfg,thermal=thermal,services=services,
            heating_required_by_zone=np.array([[1.]*8760,[2.]*8760]),useful_cooling_by_zone=np.zeros((2,8760)))


def test_new_source_group_is_typed_at_the_existing_evidence_owner():
    from backend import penb_active_systems
    case,services,_,_=two_zone_case();full=active(case,services).model_dump(mode='json')
    raw={key:full[key]for key in ('local_generation_network','local_network_dispatch_basis','local_network_reference')}
    penb_active_systems.validate_sidecar('heating',raw)
    with pytest.raises(ValueError):penb_active_systems.validate_sidecar('cooling',raw)


def test_independent_reference_never_inherits_actual_devices_or_neutral_boiler_factor(calculated):
    case,services,thermal,cfg,a,_=calculated
    own=net.reference_configuration(cfg,a.local_network_reference['classification'])
    out=penb_systems.calculate(thermal,services,own,reference=True,reference_purpose='classification')
    expected=26280./(.92*.9*.88)
    assert out['annual_delivered_kwh']>=expected
    assert 'local_cold_source_ports'not in out
    assert own.heating.auxiliary_input is not cfg.heating.auxiliary_input


def test_local_network_reference_dispatch_and_replay_keep_separate_fan_flow(calculated):
    case,services,_,cfg,_,_=calculated
    services=deepcopy(services)
    services['zones']['Z1'].update(mechanical_flow_m3_h=[60.]*8760,
                                 outdoor_flow_m3_h=[60.]*8760,reference_outdoor_flow_m3_h=[30.]*8760)
    selected=active(case,services)
    compiled=dict(actual=case,services=services,pipeline_active_original_services=services,
                  pipeline_active_systems=selected.model_dump(mode='json'))
    result=old.coupled_systems(case,services,cfg,designs=selected,compiled=compiled,
                               is_reference=True,reference_purpose='classification')
    replay=old.recalculate_bound(cfg,compiled,result,reference=True,purpose='classification')
    assert replay==result['systems']
    assert replay['reference_ventilation_fan_audit']['Z1']['profile_peak_flow_m3_h']==30.
    assert 'local_cold_source_ports' not in replay


def test_actual_two_pass_M2_emission_callback_preserves_original_whole_network():
    from test_penb_emission_network import source_configuration,physical
    from backend.penb_project_adapter import compile_project
    doc,c=source_configuration();case=physical()
    c.heating.performance=c.heating.distribution_efficiency=c.heating.emission_efficiency=1.
    services=compile_project(doc,c)['services']
    for z in services['zones'].values():z['lighting_kwh']=[0.]*8760;z['reference_lighting_kwh']=[0.]*8760
    devices=[device(case,services,'rc_local_A','Z1',fuel='wood'),device(case,services,'rc_local_B','Z2',loss=50.,input_kw=5.)]
    a=ActiveSystems(method=ACTIVE,local_generation_network={'actual':devices},
        local_network_dispatch_basis=basis('RC-direct-source-priority'),local_network_reference={'classification':policy()})
    before=case.model_dump_json()
    result=old.coupled_systems(case,services,c,designs=a,compiled=dict(actual=case,services=services))
    # Independent reduced RC network already has TA/TB original20/16,
    # adjusted21/18, q_original220/140W, q_adjusted225/165W.
    # Embedded source losses multiply the adjusted useful output once.
    qa=.225*(1+.4/21);qb=.165*(1+.2/18)
    assert result['thermal']['annual_heating_need_kwh']==pytest.approx(.360*8760,abs=1e-7)
    assert result['systems']['carriers']['wood']==pytest.approx(qa/.8*8760,abs=1e-7)
    assert result['systems']['carriers']['gas']==pytest.approx(qb/.5*8760,abs=1e-7)
    assert result['systems']['heating_emission_audit']['full_network_retained']
    assert result['recoverable_loss_iterations']==1 and case.model_dump_json()==before
    compiled=dict(actual=case,services=services,pipeline_active_original_services=services,pipeline_active_systems=a.model_dump(mode='json'))
    replay=old.recalculate_bound(c,compiled,result)
    assert old.digest(replay)==old.digest(result['systems'])


def test_only_permitted_native_room_gain_transform_can_rebind_source_device(calculated):
    case,services,thermal,cfg,a,_=calculated;current=case.model_copy(deep=True)
    for z in current.zones:
        for h in z.hours:h.internal_gains_w+=1.;h.internal_convective_fraction=.4
    own=deepcopy(thermal);own['input_sha256']=old.physical_sha(current)
    ports=old.service_ports(old.RuntimeContext(a,case,current,'actual'),configuration=cfg,thermal=own,services=services,
        heating_required_by_zone=np.array([[1.]*8760,[2.]*8760]),useful_cooling_by_zone=np.zeros((2,8760)))
    for book in ports['audit']['local_heating_network']['devices']:
        assert book['source_binding']['original_physical_input_sha256']==old.physical_sha(case)
        assert book['source_binding']['current_physical_input_sha256']==old.physical_sha(current)
    current.zones[1].hours[744].airflow_m3_h+=1.
    own['input_sha256']=old.physical_sha(current)
    with pytest.raises(ValueError,match='non-recovery physical operand'):
        old.service_ports(old.RuntimeContext(a,case,current,'actual'),configuration=cfg,thermal=own,services=services,
            heating_required_by_zone=np.array([[1.]*8760,[2.]*8760]),useful_cooling_by_zone=np.zeros((2,8760)))


def test_source_owned_next_revision_API_binds_every_device_without_running_a_year(tmp_path,monkeypatch):
    import hashlib,json
    from backend import penb,store,penb_workflow,penb_project_adapter,penb_active_systems
    from backend.models import Document
    from test_penb_emission_main_pipeline import prepared_api_case
    def forbidden(*a,**k):pytest.fail('Source preparation and preview must not execute an annual thermal/system solver.')
    monkeypatch.setattr(epb_building,'calculate',forbidden);monkeypatch.setattr(penb_systems,'calculate',forbidden)
    client,doc,body=prepared_api_case(tmp_path,monkeypatch,enabled=False)
    records=deepcopy(list(penb.input_map(doc).values()));groups={row['key']:row for row in records}
    groups['heating']['value']['calculation']['heating'].update(performance=1.,distribution_efficiency=1.,
        emission_efficiency=1.,auxiliary_active_w=0.,auxiliary_input=None,recoverable_distribution_fraction=0.)
    draft=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=records))
    cfg=penb_workflow.configuration(draft);compiled=penb_project_adapter.compile_project(draft,cfg)
    devices=[device(compiled['actual'],compiled['services'],'source_unit1','z',available=.05),
        device(compiled['actual'],compiled['services'],'source_unit2','z')]
    for d in devices:d.physical_input_sha256='a'*64;d.services_sha256='b'*64
    source=dict(local_generation_network={'actual':[d.model_dump(mode='json')for d in devices]},
        local_network_dispatch_basis=basis('source-control-order'),
        local_network_reference={'classification':policy(),'requirement':policy()})
    raw=json.dumps(dict(SYNTHETIC_SOURCE=True,real_building_or_product_attestation=False,operands=source),sort_keys=True).encode()
    sha=hashlib.sha256(raw).hexdigest();asset=dict(id='network-original',filename='local-network.json',kind='document',sha256=sha,bytes=len(raw),pages=1,preview=False)
    doc.evidence.append(asset);path=store.DATA/'evidence'/doc.id/asset['id']/asset['filename'];path.parent.mkdir(parents=True);path.write_bytes(raw)
    doc.source_data=dict(version=1,facts=[],pages=[dict(asset_id=asset['id'],page=1,status='extracted',method='text',
        note='Authored integration source, no manufacturer or specialist attestation.',fact_ids=[],sha256=sha)])
    doc=store.save(doc,expected=doc.revision)
    groups['heating'].update(source_refs=[dict(asset_id=asset['id'],page=1)],source_note='Original controlled source specification; hashes alone are the derived next-save context.')
    groups['heating']['value']['pipeline_systems']=source
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/prepare-active-inputs',json=dict(revision=doc.revision,inputs=records,legal_scope=body['legal_scope']))
    assert response.status_code==200,response.text[:2000]
    prepared=response.json();assert not prepared['annual_calculation_performed'] and not prepared['project_saved']
    assert {r['subsystem']for r in prepared['source_design_changes']}=={'local_generation_network.source_unit1','local_generation_network.source_unit2'}
    response=client.post(f'/api/projects/{doc.id}/penb/inputs',json=prepared['configuration']);assert response.status_code==200,response.text[:2000]
    saved=Document.model_validate(response.json());configuration=penb_workflow.configuration(saved)
    actual=penb_project_adapter.compile_project(saved,configuration);active,_=penb_active_systems.selection(saved,None)
    assert len(active.local_generation_network['actual'])==2
    for d in active.local_generation_network['actual']:
        assert d.physical_input_sha256==old.physical_sha(actual['actual']) and d.services_sha256==old.digest(actual['services'])
    response=client.post(f'/api/projects/{doc.id}/penb/pipeline/preview',json=dict(body,revision=saved.revision))
    assert response.status_code==200,response.text[:2000]
    assert response.json()['ready_to_calculate'] and not response.json()['can_issue']


def test_G_table_reports_every_consumed_local_device_without_placeholder_efficiency(calculated):
    case,services,thermal,cfg,a,ports=calculated
    result=dict(cases={'actual':{'systems':{'local_cold_source_ports':ports['audit']}}})
    closed=dict(services=[dict(service='heating')],equipment_sources=[dict(source_id='placeholder',services=['heating'],generation_factor=1.)])
    table=old.systems_table(result,closed)
    assert {r['source_id']for r in table['equipment_sources']}=={'wood_primary','gas_backup','gas_room2'}
    assert table['services'][0]['generation_factor']is None and table['services'][0]['carrier']=='mixed'
    assert table['services'][0]['neutral_aggregate_generation_placeholder_not_reported']
    assert all(r['served_zone_ids']for r in table['local_generation_network'])
    altered=deepcopy(result);altered['cases']['actual']['systems']['local_cold_source_ports']['local_heating_network']['devices'].pop()
    with pytest.raises(ValueError,match='device inventory'):old.systems_table(altered,closed)
