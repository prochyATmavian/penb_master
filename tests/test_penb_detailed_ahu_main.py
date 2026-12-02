"""Authored physical units -> native/service/G ports; not national acceptance."""
from copy import deepcopy
import pytest
from backend import penb_active_composition as composition,penb_active_coupling as coupling
from backend import penb_active_acceptance as acceptance,penb_active_reporting as reporting
from backend import penb_basic_need_view as need
from backend.penb_active_systems import ActiveSystems,METHOD
from backend.penb_assessment_models import Generator
from backend.penb_future_fitout import FutureFitout
from backend import penb_reference_hvac
from test_penb_future_fitout import scope
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_assessment import service_fixture
from test_penb_active_reporting import closed
from backend import penb_assessment_pdf as pdf,penb_detailed_ahu_services as detailed_services


def context(*,isolated_passive=False,role='actual'):
    physical,p,services=source();cfg,_,_=service_fixture()
    use=next(iter(cfg.zones.values())).model_copy(deep=True);use.residential=False;use.infiltration_air_changes=0.
    cfg.zones={z.id:use.model_copy(deep=True)for z in physical.zones}
    for zid,z in cfg.zones.items():z.mechanical_ventilation=services['zones'][zid]['mechanical_ventilation'];z.fan_count=services['zones'][zid]['fan_count']
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.95,distribution_efficiency=1.,emission_efficiency=1.,auxiliary_active_w=0.,recoverable_distribution_fraction=0.)
    for m in services['zones'].values():m.update(lighting_kwh=[0.]*8760,reference_lighting_kwh=[0.]*8760,dhw_l=[0.]*8760)
    services.update(other_electricity_kwh=[0.]*8760,pv_irradiation_w_m2=[0.]*8760)
    if role != 'actual':
        for meta in services['zones'].values():
            if meta['mechanical_ventilation']:
                typical=meta['mechanical_flow_m3_h']
                regulated=[q+15. for q in typical]
                meta.update(reference_outdoor_flow_m3_h=typical,
                            outdoor_flow_m3_h=regulated,mechanical_flow_m3_h=regulated)
    raw=p.model_dump(mode='json');raw.update(role=role,services_sha256=composition.designs.digest(services))
    raw['devices'][0]['documentary_rating']=dict(physical_device_id='U1',source_basis=BASIS,origin='documented',nominal_supply_flow_m3_h=90.,nominal_heating_output_kw=10.)
    if isolated_passive:
        loc=raw['devices'][0]['network']['terminals'][0]['supply_leak_locations'][0]
        assert loc['thermal_zone_id']=='Z3'
        loc.update(destination='outside_thermal_model',thermal_zone_id=None)
    active=ActiveSystems.model_validate(dict(method=METHOD,ahu={role:raw}))
    compiled=dict(actual=physical,services=deepcopy(services),configuration_sha256=acceptance.digest(cfg.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),pipeline_active_original_services=deepcopy(services))
    return cfg,compiled,active


def test_detailed_reference_checks_terminal_demands_against_its_own_flow():
    from backend.penb_project_adapter import reference_service_flows

    role='classification'
    cfg,compiled,active=context(role=role)
    services=compiled['services']
    changed=deepcopy(services)
    changed['zones']['Z1']['reference_outdoor_flow_m3_h'][0]+=1.
    foreign=active.ahu[role].model_copy(update={'services_sha256':acceptance.digest(changed)})
    with pytest.raises(ValueError,match='terminálových požadavků'):
        composition.validate_origin(active.model_copy(update={'ahu':{role:foreign}}),cfg,
                                    dict(compiled,services=changed),role,compiled['actual'])
    result=coupling.coupled_systems(compiled['actual'],services,cfg,active_systems=active,
        compiled=compiled,is_reference=True,reference_purpose=role)
    book=result['current_ahu_result']
    assert book['services_sha256']==acceptance.digest(reference_service_flows(services))
    assert book['source_profile_sha256']==acceptance.digest(active.ahu[role].model_dump(mode='json'))
    expected=0.
    for flow in (47.,48.):
        ratio=flow/100.
        control=1.0547-2.5576*ratio+3.6314*ratio**2-1.1285*ratio**3
        expected+=8760*flow*1500.*control/3600000
    assert result['systems']['end_uses']['ventilation']==pytest.approx(expected)
    proof=acceptance.evaluate(cfg,compiled,result,reference=True,purpose=role)
    assert proof['verified'],proof


@pytest.mark.parametrize('combined',[False,True])
def test_detailed_reference_heating_recovery_uses_own_hourly_design_in_both_roles(combined):
    from backend import penb_reference_ventilation as ventilation
    from test_penb_active_ahu_annual import basis,coil
    from test_penb_detailed_heat_recovery import apply

    cfg,compiled,original=context()
    services=compiled['services']
    if combined:
        original_case=compiled['actual']
        compiled['actual']=original_case.model_copy(update={'zones':[z.model_copy(update=dict(cooling_capacity_w=10000.,
            hours=[h.model_copy(update=dict(temperature_c=30.,heating_enabled=False,cooling_enabled=True,
                cooling_setpoint_c=24.,internal_gains_w=500.)) if h.month in (6,7,8) else h for h in z.hours]))
            for z in original_case.zones]})
    actual=original.ahu['actual'].model_copy(update={'physical_input_sha256':composition.physical_sha(compiled['actual'])})
    refs={};facts={};profiles={'actual':actual}
    for role in ('classification','requirement'):
        method=basis(role+' detailed reference method')
        product=basis(role+' independent exchanger parameters')
        case=compiled['actual'].model_copy(update={'name':role})
        refs[role]=dict(case=case,audit=dict(reference_ventilation_recovery_audit={zid:dict(
            mode='detailed_hourly_air_treatment',source_basis=method,annual_heating_recovery_efficiency=.30)
            for zid in ('Z1','Z2')}))
        facts[role]={zid:dict(purpose=role,zone_id=zid,residential=False,source_basis=method,
            **(dict(detailed_hourly_air_treatment_basis=method) if zid in ('Z1','Z2') else {})) for zid in cfg.zones}
        raw=original.ahu['actual'].model_dump(mode='json')
        raw.update(role=role,system_id=role+'-detailed-reference',physical_input_sha256=composition.physical_sha(case))
        apply(raw,source_basis=product,nominal_temperature_effectiveness=.40,
            velocity_factor_C2=.30/(.40*(48./47.)**.4))
        raw['devices'][0]['reference_recovery_design']=dict(method='CZ-reference-detailed-hourly-recovery-v1',
            role=role,source_basis=method,annual_heating_efficiency=.30)
        if combined:
            raw['outdoor_relative_humidity_percent']=[20.]*8760
            raw['devices'][0]['cooling_coil']=coil().model_dump(mode='json')
            raw['devices'][0]['source'].update(cooling_method='CZ-reference-constant-EER',reference_seasonal_eer=2.7)
        profiles[role]=raw
    cfg.reference_ventilation_convention=ventilation.CurrentHeatingReferenceConvention.model_validate(dict(
        method=ventilation.CURRENT_METHOD,references=facts))
    active=ActiveSystems.model_validate(dict(method=METHOD,ahu=profiles))
    prepared=penb_reference_hvac.prepare(compiled,refs,active_systems=active)
    for role,reference in refs.items():
        rules=prepared[role].zone_rules
        assert rules['Z1']['ventilation']=='detailed_hourly_air_treatment'
        assert rules['Z2']['detailed_reference_recovery']['annual_heating_efficiency']==.30
        assert rules['Z3']['ventilation']=='outdoor_air'
        result=coupling.coupled_systems(reference['case'],services,cfg,active_systems=active,
            compiled=compiled,is_reference=True,reference_purpose=role)
        book=result['current_ahu_result'];audit=book['detailed_reference_recovery_audit']['U1']
        assert audit['matches_declared_heating_fraction']
        assert audit['effective_positive_sensible_fraction']==pytest.approx(.30)
        assert result['physical_input'].zones[0].reference_ventilation_recovery is None
        hourly=book['detailed_device_records']['U1']
        outdoor=[h.temperature_c for h in reference['case'].zones[0].hours[744:]]
        states=result['thermal']['hourly']
        expected=[]
        for value,state in zip(outdoor,states,strict=True):
            z1=state['zones']['Z1']['air_temperature_c'];z2=state['zones']['Z2']['air_temperature_c']
            extract=(20.*z1+24.*z2+4.*value)/48.
            expected.append(.70*value+.30*extract)
        register=sum(1.204*47*.000279*max(20.-temp,0.) for temp in expected)
        cooling=sum(1.204*47*.000279*max(temp-20.,0.) for temp in expected)
        assert len(hourly)==8760
        assert [row['heat_recovery']['selected_upstream_temperature_c'] for row in hourly]==pytest.approx(expected)
        assert sum(row['served_heating_kwh'] for row in hourly)==pytest.approx(register)
        assert result['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(register)
        if combined:
            assert cooling>0.
            assert sum(row['served_cooling_kwh'] for row in hourly)==pytest.approx(cooling)
            assert result['systems']['active_systems_source_ports']['coil_cooling_electricity_kwh']==pytest.approx(cooling/2.7)
        assert hourly[0]['heat_recovery']['source_nominal_temperature_effectiveness']==.40
    wrong=active.ahu['classification'].model_copy(deep=True)
    wrong.devices[0].reference_recovery_design.annual_heating_efficiency=0.
    with pytest.raises(ValueError,match='vyhláškový roční parametr'):
        penb_reference_hvac.prepare(compiled,refs,active_systems=active.model_copy(update={
            'ahu':dict(active.ahu,classification=wrong)}))
    wrong=active.ahu['classification'].model_copy(deep=True)
    wrong.devices[0].reference_recovery_design.role='requirement'
    with pytest.raises(ValueError,match='výhradně vlastní referenční roli'):
        type(wrong).model_validate(wrong.model_dump(mode='json'))


@pytest.mark.parametrize('service', ['heating', 'cooling'])
def test_future_terminals_receive_residual_load_from_detailed_ducts(service):
    from backend import penb_reference_ventilation as reference_ventilation
    from test_penb_active_ahu_annual import basis, coil, profile
    from test_penb_cooling_generation import interval

    cfg, compiled, original = context()
    services = compiled['services']
    raw = original.ahu['actual'].model_dump(mode='json')
    device = raw['devices'][0]
    if service == 'heating':
        selection = dict(status='distribution_only', heating_design=dict(carrier='pellets',
            distribution_boundary='inside', indoor_distribution_recovery_fraction=0.,
            auxiliary=dict(source_basis=BASIS, pump_rated_power_w=0., pump_control_factor=1.,
                regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')))
        services['fitout_ahu_heating_source_zones'] = ['Z1', 'Z2']
    else:
        selection = dict(status='unspecified', cooling_distribution_boundary='outside')
        raw['outdoor_relative_humidity_percent'] = [20.] * 8760
        device.update(heating_coil=None, heating_coil_position=None, heating_coil_position_basis=None,
            cooling_coil=coil().model_dump(mode='json'), supply_target_temperature_c=[20.] * 8760)
        device['documentary_rating'].pop('nominal_heating_output_kw')
        device['source'].update(cooling_method='EN16798-13-demand-following-air-compressor',
            cooling_source=dict(interval()['compressor'], maximum_outlet_c=35., validity_basis=BASIS))
        case = compiled['actual']
        zones = [zone.model_copy(update=dict(heating_capacity_w=0., cooling_capacity_w=10000.,
            hours=[h.model_copy(update=dict(heating_enabled=False, cooling_enabled=True,
                temperature_c=30., internal_gains_w=500.)) for h in zone.hours])) for zone in case.zones]
        compiled['actual'] = case.model_copy(update={'zones': zones})
    for zid, use in cfg.zones.items():
        use.heating_enabled = service == 'heating'
        use.cooling_enabled = service == 'cooling'
        fields = dict(selection)
        if zid != 'Z3':
            fields['separate_ahu_terminal_basis'] = BASIS
        use.future_fitout = FutureFitout.model_validate(scope(BASIS, **{service: fields}))
        services['zones'][zid]['future_fitout'] = use.future_fitout.model_dump(mode='json')
    raw.update(services_sha256=acceptance.digest(services), physical_input_sha256=composition.physical_sha(compiled['actual']))
    ahu_profiles = {'actual': raw}
    refs, coil_sources = {}, {}
    reference_roles = ('classification', 'requirement')
    cfg.reference_ventilation_convention = reference_ventilation.CurrentHeatingReferenceConvention.model_validate(dict(
        method=reference_ventilation.CURRENT_METHOD,
        references={role: {zid: dict(purpose=role, zone_id=zid, residential=False,
            source_basis=basis(f'{role}-{zid} reference design'), **(dict(fan_design=dict(
                nominal_flow_m3_h=100., fan_count=2, source_basis=basis(f'{role}-{zid} reference fans')))
                if zid != 'Z3' else {})) for zid in cfg.zones} for role in reference_roles}))
    for role in reference_roles:
        ref = compiled['actual'].model_copy(update=dict(name=role, zones=[zone.model_copy(
            update=dict(pressure_infiltration=None, reference_ventilation_recovery=reference_ventilation.selected_rule(
                cfg, purpose=role, zone_id=zone.id, residential=False) if service == 'heating' and zone.id != 'Z3' else None))
            for zone in compiled['actual'].zones]))
        method_basis = basis(f'{role} separate hourly reference design')
        raw_ref = None
        ref_zones, ref_sources = [], []
        for zid in ('Z1', 'Z2'):
            template = profile(ref, services, zone_id=zid, unrecovered_flow_m3_h=[0.] * 8760,
                supply_target_temperature_c=[18. if service == 'heating' else 20.] * 8760,
                sensible_recovery_efficiency=.30 if service == 'heating' else 0.,
                auxiliary_electricity_kwh=[0.] * 8760).model_dump(mode='json')
            ref_zone = template['zones'][0]
            ref_zone.update(reference_annual_heating_recovery_efficiency=.30,
                reference_annual_moisture_recovery_efficiency=.20, reference_recovery_parameter_basis=method_basis,
                reference_hourly_recovery_method_basis=method_basis)
            source = dict(device['source'], zone_id=zid)
            if service == 'cooling':
                ref_zone.update(heating_coil=None, heating_coil_position=None, heating_coil_position_basis=None,
                    cooling_coil=coil().model_dump(mode='json'))
                source.update(cooling_method='CZ-reference-constant-EER', reference_seasonal_eer=2.7, cooling_source=None)
            ref_zones.append(ref_zone)
            ref_sources.append(source)
            raw_ref = template
        raw_ref.update(role=role, system_id=f'{role}-independent-AHU', zones=ref_zones,
            outdoor_relative_humidity_percent=raw['outdoor_relative_humidity_percent'])
        ahu_profiles[role] = raw_ref
        coil_sources[role] = ref_sources
        refs[role] = dict(case=ref, audit=dict(reference_ventilation_recovery_audit={}))
    active = ActiveSystems.model_validate(dict(method=METHOD, ahu=ahu_profiles, coil_supplies=coil_sources))
    roles = penb_reference_hvac.prepare(compiled, refs, active_systems=active)
    handoff = roles['actual']
    rule = handoff.zone_rules['Z2']['future_terminals_with_active_ahu'][service]
    assert rule['terminal_scope'] == 'residual_room_load'
    assert rule['source_boundary'] == 'independent_generator'
    assert rule['detailed_supply_connections'] == [dict(physical_device_id='U1', physical_network_id='NET-U1',
        physical_terminal_id='T2', equipment_owner_zone_id='Z1', terminal_source_basis=BASIS, ahu_control_basis=BASIS)]
    assert handoff.zone_rules['Z3']['ventilation'] == 'outdoor_air'
    assert 'future_terminals_with_active_ahu' not in handoff.zone_rules['Z3']
    if service == 'heating':
        # A role tag alone cannot make the actual detailed product substitute
        # for the national reference recovery when active ports replace it.
        detailed_ref = active.ahu['actual'].model_copy(update={'role': 'classification'})
        with pytest.raises(ValueError, match='Stávající pravidlo pro přívod'):
            penb_reference_hvac.prepare(compiled, refs, active_systems=active.model_copy(
                update={'ahu': dict(active.ahu, classification=detailed_ref)}))
    future_without_boundary = deepcopy(services['zones']['Z2'])
    future_without_boundary['future_fitout']['services'][service].pop('separate_ahu_terminal_basis')
    with pytest.raises(ValueError, match='Z2:.*doložené rozdělení'):
        penb_reference_hvac.prepare(dict(compiled, services=dict(services,
            zones=dict(services['zones'], Z2=future_without_boundary))), refs, active_systems=active)

    result = coupling.coupled_systems(handoff.case, services, cfg, active_systems=active, compiled=compiled)
    systems = result['systems']
    ports = systems['active_systems_source_ports']
    assert len(result['thermal']['hourly']) == 8760
    assert systems['end_uses']['ventilation'] == pytest.approx((47 + 48) * 800 / 3600000 * 8760)
    assert result['current_ahu_result']['zones']['Z3']['hourly'][0]['incoming_device_air_treatment']['U1']['flow_m3_h'] == pytest.approx(1.)
    unit = 1.204 * 47 * .000279 * 10 * 8760
    room = result['thermal'][f'annual_{service}_need_kwh']
    assert room > 0.
    if service == 'heating':
        assert room == pytest.approx((10 * 1.204 * .279 * 10 + 5 * .34 * 10) * 8.760, abs=2e-6)
        assert ports['heating_coil_generator_need_kwh'] == pytest.approx(unit)
        assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(unit / .95)
        assert systems['carrier_end_uses_kwh']['pellets']['heating'] == pytest.approx(room / (.88 * .90 * .92))
    else:
        assert sum(row['served_cooling_kwh'] for row in result['current_ahu_result']['detailed_device_records']['U1']) == pytest.approx(unit)
        assert ports['coil_cooling_electricity_kwh'] > 0.
        assert systems['end_uses']['cooling'] == pytest.approx(room / (2.7 * .85) + ports['coil_cooling_electricity_kwh'])
    for role, reference in refs.items():
        prepared = roles[role]
        rule = prepared.zone_rules['Z2']['future_terminals_with_active_ahu'][service]
        assert rule['ahu_scope'] == 'independently_controlled_supply_air'
        reference_result = coupling.coupled_systems(reference['case'], services, cfg, active_systems=active,
            compiled=compiled, is_reference=True, reference_purpose=role)
        ref_systems = reference_result['systems']
        ref_ports = ref_systems['active_systems_source_ports']
        ref_room = reference_result['thermal'][f'annual_{service}_need_kwh']
        assert ref_room > 0.
        if service == 'heating':
            expected_register = 1.204 * 40 * .000279 * (18. - 13.) * 8760
            assert ref_ports['heating_coil_generator_need_kwh'] == pytest.approx(expected_register)
            assert ref_systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(
                expected_register / .92 + ref_room / (.88 * .90 * .92))
        else:
            expected_register = 1.204 * 40 * .000279 * 10. * 8760
            assert ref_ports['coil_cooling_electricity_kwh'] == pytest.approx(expected_register / 2.7)
            assert ref_systems['end_uses']['cooling'] == pytest.approx(ref_room / (2.7 * .85) + expected_register / 2.7)


@pytest.fixture(scope='module',params=[False,True],ids=['passive_leak_recipient','unconnected_passive_room'])
def main(request):
    cfg,compiled,active=context(isolated_passive=request.param)
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,result


def test_real_main_counts_room_makeup_full_unit_heat_and_two_fans_once(main):
    cfg,compiled,active,r=main
    room=(10*1.204*.279*10+5*.34*10)*8.760
    unit=1.204*47*.000279*10*8760
    assert r['thermal']['annual_heating_need_kwh']==pytest.approx(room,abs=2e-6)
    assert r['systems']['end_uses']['heating']==pytest.approx((room+unit)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((47+48)*800/3600000*8760,abs=1e-7)
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(unit,abs=1e-7)
    assert len(r['current_ahu_result']['bound_supply_by_zone'])==(3 if active.ahu['actual'].devices[0].network.room_ids()=={'Z1','Z2','Z3'}else 2)
    assert r['recoverable_loss_iterations']<5


@pytest.mark.parametrize('air_path',['all_outdoor','ducted_recirculation','ducted_recirculation_with_ZZT',
    'ducted_recirculation_with_direct_defrost','ducted_recirculation_with_indirect_bypass',
    'ducted_recirculation_with_indirect_preheat','ducted_recirculation_with_rotary_recovery',
    'ducted_recirculation_with_rotary_speed_control','ducted_recirculation_with_rotary_direct_defrost',
    'ducted_recirculation_with_rotary_indirect_preheat','ducted_recirculation_with_liquid_loop',
    'ducted_recirculation_with_controlled_liquid_loop','ducted_recirculation_with_liquid_loop_indirect_preheat'])
def test_central_register_and_zonal_emitters_use_one_boiler_through_module6(air_path):
    import math
    from backend import epb_building, penb_pipeline_calculation, penb_reference_calculation
    from backend.models import Document, Room
    from backend.penb_document import DocumentData
    from backend.penb_detailed_ahu_models import (RECIRCULATION_BOUNDARY, RECIRCULATION_LIQUID_BOUNDARY,
        RECIRCULATION_RECOVERY_BOUNDARY, RECIRCULATION_ROTARY_BOUNDARY)
    from backend.penb_normative import Basis
    from backend.penb_project_adapter import compile_project
    from penb_examples import candidate
    from test_penb_emission_main import configuration as emitter_fixture

    recirculated = air_path != 'all_outdoor'
    defrost = air_path == 'ducted_recirculation_with_direct_defrost'
    bypass = air_path == 'ducted_recirculation_with_indirect_bypass'
    preheat = air_path == 'ducted_recirculation_with_indirect_preheat'
    rotary_direct = air_path == 'ducted_recirculation_with_rotary_direct_defrost'
    rotary_preheat = air_path == 'ducted_recirculation_with_rotary_indirect_preheat'
    variable_speed = rotary_preheat or air_path == 'ducted_recirculation_with_rotary_speed_control'
    rotor = variable_speed or rotary_direct or air_path == 'ducted_recirculation_with_rotary_recovery'
    liquid_preheat = air_path == 'ducted_recirculation_with_liquid_loop_indirect_preheat'
    controlled_loop = liquid_preheat or air_path == 'ducted_recirculation_with_controlled_liquid_loop'
    liquid_loop = controlled_loop or air_path == 'ducted_recirculation_with_liquid_loop'
    liquid_free_capacity = .08
    liquid_formal_capacity = .45 if liquid_preheat else liquid_free_capacity
    indirect = bypass or preheat
    with_plate = air_path == 'ducted_recirculation_with_ZZT' or defrost or indirect
    weather_day = [8.]*12 + ([14.3]*12 if variable_speed else [10.]*12)
    if defrost or indirect or rotary_direct:
        warm = [13.]*4 + [14.3]*4 if indirect else [8.]*4 + [10.]*4
        weather_day = [-15.]*4 + [-10.]*4 + [-7.]*4 + [-3.]*4 + warm
    if rotary_preheat:
        weather_day = [-15.]*4 + [-10.]*8 + [8.]*4 + [14.3]*8
    if liquid_loop:
        weather_day = [8.]*12 + [14.3 if controlled_loop else 12.]*12
    if liquid_preheat:
        weather_day = [-15.]*6 + [-7.]*6 + [8.]*6 + [14.3]*6
    native, profile, prescribed = source()
    ids = ('Z1', 'Z2', 'Z3')
    doc = Document(id='detailed-ahu-shared-boiler', name='One central heater and three emitters', rooms=[
        Room(id=zid, name=zid, height=2.5, floor_boundary='outdoors',
            polygon=[(x, 0), (x+10, 0), (x+10, 4), (x, 4)])
        for zid, x in zip(ids, (0, 12, 24), strict=True)])
    cfg = candidate(doc)
    cfg.zone_coupling = 'uncoupled_iso52016'
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=.95, distribution_efficiency=.8,
        emission_efficiency=1., auxiliary_active_w=15.)
    cfg.hot_water.enabled = False
    cfg.requirement_reference_regime = 'nzeb_2022'
    cfg.energy_reference_area_m2 = 120.
    cfg.document_data = DocumentData(source_basis=BASIS, municipality='Test', municipality_part='', street='',
        house_number='1', cadastral_territory='Test', parcel_numbers=['1'], predominant_use='Residential',
        construction_period='Test', building_heritage_protected=False, territory_heritage_protected=False,
        building_description='Three pressure-isolated rooms served by one central unit',
        external_conditioned_volume_m3=300., zone_reference_areas_m2={zid:40. for zid in ids},
        part_of_project_documentation=False)
    adjustments = dict(Z1=1., Z2=2., Z3=.5)
    emitters = {}
    for zone in native.zones:
        zid = zone.id
        use = cfg.zones[zid]
        use.cooling_enabled = False
        use.mechanical_ventilation = prescribed['zones'][zid]['mechanical_ventilation']
        use.temperature_control = zone.temperature_control
        use.heating_convective_fraction = 1.
        use.hvac_gain_fraction_basis = Basis.model_validate(BASIS)
        spec = emitter_fixture().heating_emission.model_copy(deep=True)
        spec.zone_id = zid
        spec.period_id = profile.period_id
        spec.nominal_useful_output_kw = 10.
        spec.equivalent_temperature_control = zone.temperature_control
        spec.corrections.stratification_k = adjustments[zid]
        spec.corrections.control_accuracy_k = 0.
        spec.corrections.hydraulic_imbalance_k = 0.
        spec.corrections.room_automation_k = 0.
        spec.corrections.embedded_k = 0.
        emitters[zid] = spec
    cfg.heating_emissions_by_zone = emitters
    compiled = compile_project(doc, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022')

    # Keep the main pipeline's geometry/role metadata and use a massless
    # homogeneous actual envelope for an independent per-zone resistor sum.
    raw = native.model_dump(mode='json')
    area_by_zone = {}
    for z, zone in zip(raw['zones'], compiled['actual'].zones, strict=True):
        witness = z['surfaces'][0]
        z['surfaces'] = [dict(witness, id=s.id, boundary='outdoors', area_m2=s.area_m2,
            hce_w_m2k=20.) for s in zone.surfaces]
        area_by_zone[zone.id] = math.fsum(s.area_m2 for s in zone.surfaces)
        for h in z['hours']:
            h['temperature_c'] = weather_day[h['hour_ending']-1]
    compiled['actual'] = epb_building.Building.model_validate(raw)
    services = compiled['services']
    for zid, operands in prescribed['zones'].items():
        zone = services['zones'][zid]
        zone.update({k:v for k,v in operands.items() if k != 'residential'})
        zone['lighting_kwh'] = zone['base_internal_gains_w'] = [0.] * 8760
        zone['hourly_gain_sources_w'] = {key: [0.] * 8760 for key in zone['hourly_gain_sources_w']}
    design = profile.model_dump(mode='json')
    design.update(physical_input_sha256=composition.physical_sha(compiled['actual']),
        services_sha256=composition.designs.digest(services))
    design['devices'][0]['supply_target_temperature_c'] = [17.] * 8760
    design['devices'][0]['source']['heating_distribution_efficiency'] = .9
    fan_heat_fraction = .25 if indirect or variable_speed or controlled_loop else 0.
    design['devices'][0]['supply_fan_air_heat_fraction'] = fan_heat_fraction
    if recirculated:
        # The terminal requests 10/30 m³/h describe total air, while
        # the documented outside-air requirements are lower.
        for zid,q in [('Z1',6.),('Z2',19.)]:
            services['zones'][zid].update(mechanical_flow_m3_h=[q]*8760,outdoor_flow_m3_h=[q]*8760)
        design['services_sha256']=composition.designs.digest(services)
        boundary=RECIRCULATION_RECOVERY_BOUNDARY if with_plate else RECIRCULATION_BOUNDARY
        if liquid_loop:
            boundary = RECIRCULATION_LIQUID_BOUNDARY
            loop_inputs = dict(specific_pump_energy=.32,
                maximum_recovery_output_kw=liquid_formal_capacity, minimum_pump_part_load=.35,
                pump_enabled=[i%6!=0 for i in range(8760)],
                heat_recovery_control='controlled_liquid_loop' if controlled_loop else 'NO_CTRL')
            if liquid_preheat:
                from test_penb_liquid_loop_preheat45 import product
                loop_source = product(maximum_free_recovery_output_kw=liquid_free_capacity, **loop_inputs)
                loop_source['frost_protection']['minimum_exhaust_leaving_temperature_c'] = 15.
            else:
                from test_penb_liquid_loop_recovery import spec as loop_spec
                loop_source = loop_spec(**loop_inputs)
            design['devices'][0]['heat_recovery'] = loop_source
        if rotor:
            from test_penb_rotary_heat_recovery import spec as rotor_spec
            boundary = RECIRCULATION_ROTARY_BOUNDARY
            design['devices'][0]['heat_recovery'] = rotor_spec(
                rotor_operation_fraction=[0. if i%6==0 else 1. for i in range(8760)])
            if variable_speed:
                design['devices'][0]['heat_recovery'].update(heat_recovery_control='SPEED_from_defining_D1',
                    speed_solution='D1_defining_relation_real_root_source_review_required',speed_solution_basis=BASIS)
            if rotary_preheat:
                from test_penb_rotary_indirect_preheat47 import product as rotary_frost_spec
                frost_rotor = rotary_frost_spec(nominal_temperature_effectiveness=.3,
                    air_boundary=design['devices'][0]['heat_recovery']['air_boundary'],
                    rotor_operation_fraction=design['devices'][0]['heat_recovery']['rotor_operation_fraction'])
                frost_rotor['frost_protection'].update(minimum_exhaust_leaving_temperature_c=7.5)
                design['devices'][0]['heat_recovery'] = frost_rotor
            for room in design['zones']:
                room['internal_water_kg_h'] = [.012] * 8760
        design['devices'][0].update(unit_air_boundary=boundary,
            recirculation=dict(source_basis=BASIS,position=boundary,
                extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
                return_reference_flow_m3_h=[12. if i%24<12 else 16. for i in range(8760)]))
        if with_plate:
            from test_penb_detailed_heat_recovery import spec as plate_spec
            design['devices'][0]['heat_recovery']=plate_spec()
        if defrost or rotary_direct:
            design['devices'][0]['heat_recovery']['frost_protection']=dict(
                method='DIRECT',source_basis=BASIS,direct_lower_outdoor_limit_c=-10.,
                direct_upper_outdoor_limit_c=-3.,direct_effectiveness_at_minus15=.15,
                direct_effectiveness_at_minus7=.22,minimum_exhaust_leaving_temperature_c=0.)
        if indirect:
            protection = dict(method='INDIRECT_BYPASS' if bypass else 'INDIRECT_PREHEAT',
                source_basis=BASIS,minimum_exhaust_leaving_temperature_c=15.)
            if bypass:
                protection['indirect_limit_interpretation'] = 'source_declared_conserved_exhaust_capacity_normative_review_required'
            else:
                from test_penb_ahu_frost_preheat import spec as preheater_spec
                protection['preheater'] = preheater_spec(maximum_electric_input_kw=.5)
            design['devices'][0]['heat_recovery'] = plate_spec(
                heat_recovery_control='controlled_bypass',frost_protection=protection)
        if defrost or indirect or rotary_direct or rotary_preheat or liquid_preheat:
            design['outdoor_relative_humidity_percent']=[20.]*8760
            for room in design['zones']:
                room['initial_humidity_ratio_kg_kg']=.001
    active = ActiveSystems.model_validate(dict(method=METHOD, ahu={'actual':design}))

    result = penb_pipeline_calculation.calculate(compiled, cfg, active_systems=active, prepared_references=refs)
    case = result['cases']['actual']
    book = case['systems']
    ahu = case['current_ahu_result']
    units = ahu['detailed_device_records']
    assert list(units) == ['U1']
    assert len(book['hourly']) == len(units['U1']) == 8760
    # Terminal/duct balances: 47 m³/h through the single register, 10 and
    # 30 at the two terminals, 1 into Z3 and 6 lost outside. The Z1 exhaust
    # draws 10 m³/h of outdoor makeup at the network reference density.
    supply = dict(Z1=10., Z2=30., Z3=1.)
    extract = dict(Z1=20., Z2=24., Z3=0.)
    air_capacity = 1.204 * .000279
    fan_electricity = (47. + 48.) * 800. / 3600000.
    upstream_target = 17. - (47. * 800. / 3600000.) * fan_heat_fraction / (47. * air_capacity)
    fuel_total = extra_ventilation_total = 0.
    pump_total = liquid_preheat_total = 0.
    frost_active_hours = target_limited_hours = 0
    preheat_with_pump_off_hours = formal_heat_above_free_rating_hours = 0
    rotor_modes = set()
    pump_modes = set()
    adjusted = case['heating_emission_pair']['thermal_results']['adjusted']['hourly']
    for i, row in enumerate(book['hourly']):
        outside = weather_day[i % 24]
        returned = (12. if i % 24 < 12 else 16.) if recirculated else 0.
        return_c = (44. * 20. + 4. * outside) / 48.
        fresh, exhausted=47.-returned,48.-returned
        heated_outdoor=outside
        preheat_electricity = rotor_electricity = pump_electricity = 0.
        if with_plate or rotor or liquid_loop:
            # Compute heat exchange from the non-recirculated flows.
            zzt=units['U1'][i]['heat_recovery']
            efficiency=.30*(exhausted/fresh)**.4
            if defrost:
                efficiency={-15.:.15,-10.:.22,-7.:.22}.get(outside,efficiency)
            if liquid_loop:
                pump_enabled = i % 6 != 0
                if not pump_enabled:
                    efficiency = 0.
            core_inlet = outside
            if rotor:
                rpm = 20. if i % 6 else 0.
                full_factor = 1.0182 - .0352*(1.+.276)**(-2.7)
                speed_factor = full_factor if rpm else 0.
                if variable_speed:
                    core_target = (47.*upstream_target-returned*return_c)/fresh
                    assert zzt['required_core_supply_temperature_c'] == pytest.approx(core_target,abs=1e-10)
                    required_core = core_target
                    if rotary_preheat:
                        full_core = outside + efficiency*speed_factor*(return_c-outside)
                        required_core = min(core_target,full_core)
                        assert zzt['rotary_indirect_preheat_request34']['required34']['required_HR_supply_temperature_c'] == pytest.approx(required_core,abs=1e-10)
                        core_inlet = max(outside, required_core - max(0.,return_c-7.5)*fresh/exhausted)
                        preheat_electricity = fresh*air_capacity*(core_inlet-outside)
                        frost_active_hours += int(preheat_electricity > 0.)
                        assert zzt['frost_preheater']['actual_after_preheater_temperature_c'] == pytest.approx(core_inlet,abs=1e-10)
                        assert zzt['frost_preheater_electricity90_kwh'] == pytest.approx(preheat_electricity,abs=1e-10)
                        assert zzt['rotary_indirect_preheat_control']['literal_D2_ODApreh_temperature_c'] == outside
                    required_factor = (required_core-outside)/((return_c-outside)*efficiency)
                    if rpm and required_factor < full_factor-1e-12:
                        speed_factor = max(0., required_factor)
                        # Closed-form inverse for the fixture, independent of the solver's bisection.
                        rpm = 20.*((.0352/(1.0182-speed_factor))**(1./2.7)-.276) if speed_factor else 0.
                    assert zzt['defining_D1_solution_residual'] == pytest.approx(0.,abs=1e-12)
                    assert zzt['csn_511613_d1_d3_equivalence_verified']
                    rotor_modes.add('stopped' if not rpm else 'maximum' if rpm == 20. else 'modulating')
                efficiency *= speed_factor
                if rotary_direct:
                    direct_efficiency = {-15.:.15,-10.:.22,-7.:.22}.get(outside)
                    if direct_efficiency is not None:
                        efficiency = direct_efficiency if rpm else 0.
                rotor_electricity = .12*rpm/20.
            if indirect or controlled_loop:
                core_target = (47.*upstream_target-returned*return_c)/fresh
                assert zzt['required_core_supply_temperature_c'] == pytest.approx(core_target,abs=1e-10)
            if preheat or liquid_preheat:
                frost_request = core_target - (return_c-15.)*fresh/exhausted
                core_inlet = max(outside, frost_request)
                preheat_electricity = fresh*air_capacity*(core_inlet-outside)
                frost_active_hours += int(preheat_electricity > 0.)
                heater = zzt['frost_preheater']
                assert heater['requested_frost_inlet_temperature_c'] == pytest.approx(frost_request,abs=1e-10)
                assert heater['actual_after_preheater_temperature_c'] == pytest.approx(core_inlet,abs=1e-10)
                assert heater['electricity90_kwh'] == pytest.approx(preheat_electricity,abs=1e-10)
                assert heater['unmet_useful_heat_kwh'] == 0.
            heated_outdoor = core_inlet + efficiency*(return_c-core_inlet)
            if bypass:
                frost_cap = outside+(return_c-15.)*exhausted/fresh
                frost_active_hours += int(frost_cap < min(heated_outdoor,core_target))
                heated_outdoor = min(heated_outdoor,frost_cap)
            if indirect or controlled_loop:
                target_limited_hours += int(core_target < heated_outdoor)
                heated_outdoor = min(heated_outdoor,core_target)
            free_heat = fresh*air_capacity*(heated_outdoor-core_inlet)
            assert zzt['actual_core_supply_m3_h'] == fresh
            assert zzt['actual_core_extract_m3_h'] == exhausted
            assert zzt['actual_temperature_effectiveness'] == pytest.approx(efficiency,abs=1e-12)
            assert zzt['selected_upstream_temperature_c'] == pytest.approx(heated_outdoor,abs=1e-10)
            assert zzt['signed_recovered_sensible_heat_kwh'] == pytest.approx(free_heat+preheat_electricity,abs=1e-10)
            if not rotor:
                assert zzt['signed_recovered_total_heat77_kwh'] == pytest.approx(free_heat+preheat_electricity,abs=1e-10)
            if preheat or rotary_preheat:
                assert zzt['actual_free_extract_recovery_sensible_heat_kwh'] == pytest.approx(free_heat,abs=1e-10)
            exhaust_temperature = return_c-free_heat/(exhausted*air_capacity)
            assert zzt['extract_after_recovery_temperature_c'] == pytest.approx(exhaust_temperature,abs=1e-10)
            if indirect:
                assert exhaust_temperature >= 15.-1e-10
                assert not zzt['requirements']
            if rotary_preheat:
                assert exhaust_temperature >= 7.5-1e-10
            if liquid_preheat:
                assert exhaust_temperature >= 15.-1e-10
                assert zzt['actual_free_recovery_transfer_for_capacity_kwh'] == pytest.approx(free_heat,abs=1e-10)
                assert free_heat <= liquid_free_capacity
                formal_heat_above_free_rating_hours += int(free_heat + preheat_electricity > liquid_free_capacity)
                preheat_with_pump_off_hours += int(not pump_enabled and preheat_electricity > 0.)
                liquid_preheat_total += preheat_electricity
            assert zzt['heat_exchange_residual_kwh'] == pytest.approx(0.,abs=1e-12)
            assert zzt['additional_generation_energy_kwh'] == 0.
            if liquid_loop:
                assert zzt['pump_enabled'] is pump_enabled
                ratio = (free_heat + preheat_electricity) / liquid_formal_capacity
                part_load = max(.35, ratio)
                if pump_enabled:
                    pump_electricity = fresh * .00032 * part_load**2.5
                pump_total += pump_electricity
                pump_modes.add('off' if not pump_enabled else 'minimum' if ratio < .35 else 'load')
                assert zzt['actual_pump_part_load88b'] == pytest.approx(part_load,abs=1e-12)
                assert zzt['pump_auxiliary_electricity88b_kwh'] == pytest.approx(pump_electricity,abs=1e-12)
                assert zzt['water_transfer_kg_h'] == 0.
                assert not zzt['requirements']
        mixed_c = (fresh*heated_outdoor+returned*return_c)/47.
        coil = 47. * air_capacity * max(0.,upstream_target-mixed_c)
        if recirculated:
            record=units['U1'][i]
            mix=record['ducted_recirculation']
            assert mix['outdoor_intake_m3_h'] == 47.-returned
            assert mix['recirculated_m3_h'] == returned
            assert mix['exhaust_m3_h'] == 48.-returned
            assert mix['return_temperature_c'] == pytest.approx(return_c)
            assert mix['mixed_temperature_c'] == pytest.approx(mixed_c)
            assert record['air_distribution']['outside_supply_leak_m3_h'] == pytest.approx(6.,abs=1e-12)
            assert record['air_distribution']['outside_extract_intake_m3_h'] == pytest.approx(4.,abs=1e-12)
            assert record['air_distribution']['flow_volume_balance_error_m3_h'] == pytest.approx(0.,abs=1e-12)
            assert mix['supply_volume_balance_error_m3_h'] == pytest.approx(0.,abs=1e-12)
            assert mix['extract_volume_balance_error_m3_h'] == pytest.approx(0.,abs=1e-12)
            assert ahu['moisture_network_audit']['hourly'][i]['actual_source_treatment_water_kg_h'] == pytest.approx(0.,abs=1e-12)
            if rotor:
                saturation = 611.2*math.exp(17.62*outside/(243.12+outside))
                vapour_pressure = (.2 if rotary_direct or rotary_preheat else .5)*saturation
                outdoor_x = .622*vapour_pressure/(101325.-vapour_pressure)
                saturated_x = .622*saturation/(101325.-saturation)
                previous_x = {z: (ahu['zones'][z]['hourly'][i-1]['actual_zone']['actual_humidity_ratio_kg_kg']
                    if i else ahu['zones'][z]['post_warmup_humidity_ratio']) for z in ids}
                return_x = (20.*previous_x['Z1']+24.*previous_x['Z2']+4.*outdoor_x)/48.
                moisture_efficiency = (.5*max(0.,16.4*(return_x-saturated_x)+.918)*
                    (1.-.1*exhausted/fresh)*(1.-.098*(2.*fresh/100.-1.5))*
                    (1.0533-80000.*(rpm+15.)**-4)) if rpm else 0.
                core_x = outdoor_x + moisture_efficiency*(return_x-outdoor_x)
                water = 1.204*fresh*(core_x-outdoor_x)
                exhaust_x = return_x - water/(1.204*exhausted)
                assert zzt['actual_rotor_speed_rpm'] == pytest.approx(rpm,abs=1e-10)
                assert zzt['rotor_auxiliary_electricity88a_kwh'] == pytest.approx(rotor_electricity)
                assert zzt['water_transfer_kg_h'] == pytest.approx(water,abs=1e-12)
                assert zzt['extract_after_recovery_humidity_ratio_kg_kg'] == pytest.approx(exhaust_x,abs=1e-12)
                assert zzt['signed_recovered_total_heat77_kwh'] == pytest.approx(free_heat+preheat_electricity+.680*water,abs=1e-10)
                assert mix['mixed_humidity_ratio_kg_kg'] == pytest.approx((fresh*core_x+returned*return_x)/47.,abs=1e-12)
                assert record['air_distribution']['actual_return_stream_water_after_recovery_kg_h'] == pytest.approx(1.204*exhausted*exhaust_x,abs=1e-12)
                assert not zzt['requirements']
        room_need = emitter_input = 0.
        for zid in ids:
            conductance = area_by_zone[zid] / (1. / 2.5 + 1. + 1. / 20.)
            background = dict(Z1=10. * 1.204 * .279, Z2=0., Z3=5. * .34)[zid]
            q = (conductance + background) * (20. - outside) + supply[zid] * .34 * (20. - 17.)
            q_adj = q + (conductance + background + supply[zid] * .34) * adjustments[zid]
            bound = ahu['bound_supply_by_zone'][zid]
            assert bound.eligible_flow_m3_h[i] == pytest.approx(supply[zid])
            assert bound.duct_pressure_airflow.actual_room_extract_reference_m3_h[i] == pytest.approx(extract[zid])
            assert bound.supply_temperature_c[i] == pytest.approx(17.)
            if recirculated:
                room_row=ahu['zones'][zid]['hourly'][i]
                assert room_row['actual_fresh_flow_m3_h'] == pytest.approx(supply[zid]*(47.-returned)/47.)
                assert room_row['actual_recirculated_flow_m3_h'] == pytest.approx(supply[zid]*returned/47.)
            assert case['thermal']['hourly'][i]['zones'][zid]['power_w'] == pytest.approx(q, abs=1e-6)
            assert adjusted[i]['zones'][zid]['power_w'] == pytest.approx(q_adj, abs=1e-6)
            room_need += q / 1000.
            emitter_input += q_adj / 1000.
        output = coil / .9 + emitter_input / .8
        fuel = output / .95
        fuel_total += fuel
        ventilation_extra = preheat_electricity + rotor_electricity + pump_electricity
        extra_ventilation_total += ventilation_extra
        assert units['U1'][i]['served_heating_kwh'] == pytest.approx(coil,abs=1e-10)
        assert row['heating_ahu_coil_output_kwh'] == pytest.approx(coil,abs=1e-10)
        assert row['heating_room_need_kwh'] == pytest.approx(room_need, abs=1e-9)
        assert row['heating_shared_generator_output_kwh'] == pytest.approx(output, abs=1e-9)
        assert row['heating_shared_generator_input_kwh'] == pytest.approx(fuel, abs=1e-9)
        assert row['heating_kwh'] == pytest.approx(fuel + .015, abs=1e-9)
        assert row['ventilation_kwh'] == pytest.approx(fan_electricity+ventilation_extra,abs=1e-10)
    if indirect or liquid_preheat:
        assert 0 < frost_active_hours < 8760
    if indirect or controlled_loop:
        assert target_limited_hours > 0
    if liquid_loop:
        assert pump_modes == {'off','minimum','load'}
        from backend import penb_active_reporting as reporting, penb_assessment_pdf as pdf
        from test_penb_active_reporting import closed
        report_row = reporting.systems_table(dict(cases={'actual':case}),closed())['active_AHU'][0]
        assert report_row['heat_recovery']['annual']['pump_auxiliary_electricity88b_kwh'] == pytest.approx(pump_total)
        assert 'pomocnou elektřinu88b' in pdf.active_ahu_heat_recovery_note(report_row)
        if liquid_preheat:
            assert preheat_with_pump_off_hours > 0
            assert formal_heat_above_free_rating_hours > 0
            assert report_row['heat_recovery']['frost_preheater']['annual']['electricity90_kwh'] == pytest.approx(liquid_preheat_total)
            assert extra_ventilation_total == pytest.approx(pump_total + liquid_preheat_total)
    if rotor:
        if variable_speed:
            assert rotor_modes == {'stopped','modulating','maximum'}
            assert 0. < extra_ventilation_total < 8760 * 5 / 6 * .12
        else:
            assert extra_ventilation_total == pytest.approx(8760 * 5 / 6 * .12)
        assert ahu['moisture_network_audit']['maximum_global_balance_residual_kg'] < 1e-11
        assert sum(u['heat_recovery']['water_transfer_kg_h'] for u in units['U1']) > 0.
    if rotary_preheat:
        assert 0 < frost_active_hours < 8760
        from backend import penb_active_reporting as reporting, penb_assessment_pdf as pdf
        from test_penb_active_reporting import closed
        report_row = reporting.systems_table(dict(cases={'actual':case}),closed())['active_AHU'][0]
        assert report_row['heat_recovery']['rotary_indirect_preheat']['active34_hours'] == 8760
        assert 'tištěný vstup D.2' in pdf.active_ahu_heat_recovery_note(report_row)
    assert book['carriers']['gas'] == pytest.approx(fuel_total)
    assert book['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(8760 * .015)
    assert book['end_uses']['ventilation'] == pytest.approx(8760 * fan_electricity + extra_ventilation_total)
    indicators = result['indicators']['actual']
    assert indicators['heating']['actual'] == pytest.approx((fuel_total + 8760 * .015) / 120.)
    electricity = 8760 * (.015 + fan_electricity) + extra_ventilation_total
    assert indicators['delivered']['actual'] == pytest.approx((fuel_total + electricity) / 120.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx((fuel_total + electricity * 2.1) / 120.)
    for key, indicator in (('reference', indicators), ('reference_requirement', result['requirement_indicators'])):
        ref = result['cases'][key]['systems']
        assert 'heating_emission_audit' not in ref
        assert indicator['delivered']['reference'] == pytest.approx(ref['annual_delivered_kwh'] / 120.)
    proof = acceptance.evaluate(cfg, compiled, case)
    assert proof['verified'], proof


def test_main_source_integrity_recomputes_whole_current_annual_book(main):
    cfg,compiled,active,r=main
    proof=acceptance.evaluate(cfg,compiled,r)
    assert proof['verified'],proof
    assert proof['source_book_recomputed']and proof['current_attained_AHU_states_met']
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_G_reports_one_real_unit_and_documents_independent_rating_not_fan_or_flow_peak(main):
    cfg,compiled,active,r=main
    base=closed();base['ventilation']=[dict(base['ventilation'][0],zone_id=z)for z in ('Z1','Z2','Z3')]
    table=reporting.systems_table(dict(cases={'actual':r}),base)
    assert len(table['active_AHU'])==1
    unit=table['active_AHU'][0]
    assert unit['physical_device_id']=='U1'and unit['actual_unit_count']==1
    assert unit['nominal_flow_m3_h']==90. # documented AHU rating, not actual47 or fan100
    assert unit['nominal_output_origin']=='documented'
    assert unit['annual_physical_unit']['total_fan_electricity_kwh']==pytest.approx((47+48)*800/3600000*8760,abs=1e-7)
    assert table['humidity']==[]and not table['calculation_methods_accepted']and not table['can_issue']
    allocations=next(x for x in table['services']if x['service']=='heating')['active_AHU_useful_ports_by_zone']
    assert allocations['Z2']['coil_useful_heat_kwh']==allocations['Z3']['coil_useful_heat_kwh']==0.


def test_current_M2_view_keeps_real_room_heat_separate_from_whole_unit_source_heat(main):
    cfg,compiled,active,r=main
    selection=dict(method=need.CURRENT_METHOD,source_review_sha256=need.REVIEW_SHA256,
        assessment_boundary='on_site_hygienic_AHU_M5_separate_from_conditioned_space_M2',
        project_application_basis=BASIS,typical_use_basis=BASIS,reference_area_basis=BASIS)
    v=need.system_specific_need_view(r['physical_input'],r['thermal'],compiled_origin=compiled['actual'],role='actual',
        profile=active.ahu['actual'],services=compiled['services'],selection=selection,reference_areas_m2={z.id:40. for z in compiled['actual'].zones},systems_ledger=r['systems'])
    assert v['native_result']['annual_heating_need_kwh']==r['thermal']['annual_heating_need_kwh']
    assert not v['audit']['M5_coil_energy_added']and not v['can_issue']


def test_formal_G_heat_and_distinct_unbalanced_fan_rows_consume_the_same_main_ports(main):
    cfg,compiled,active,r=main
    rows=pdf.active_coil_heat_distribution_rows(dict(cases={'actual':r}))
    assert len(rows)==1 and rows[0]['physical_device_id']=='U1'
    assert rows[0]['generator_heat_request_kwh']==pytest.approx(1.204*47*.000279*10*8760,abs=1e-7)
    assert not rows[0]['room_emission_efficiency_applicable']and not rows[0]['air_distribution_loss_applied_again']
    fans=detailed_services.formal_fan_rows(r['systems'])
    assert [x['zone_id']for x in fans]==['U1:SUP','U1:ETA']
    assert [x['operating_mean_flow_m3_h']for x in fans]==[47.,48.]
    assert [x['fan_count']for x in fans]==[1,1]
    assert sum(x['annual_mwh']for x in fans)*1000==pytest.approx(r['systems']['end_uses']['ventilation'],abs=1e-7)
    assert all(x['unbalanced_flows_not_replaced_by_average']for x in fans)


def test_new_actual_recovery_cells_do_not_reuse_the_inherited_passive_annotation(main):
    cfg,compiled,active,r=main;table=reporting.systems_table(dict(cases={'actual':r}),closed())
    row=table['ventilation'][0]
    assert pdf.ventilation_recovery_cell(row)=='ZZT není instalováno'
    notes=pdf.ventilation_recovery_notes(row,table)
    assert len(notes)==1 and 'bez zpětného získávání tepla'in notes[0][0]


def test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(main):
    cfg,compiled,active,r=main
    from backend import penb_active_variants as variants,penb_active_counterfactual as counter
    from test_penb_active_counterfactual import without_gains
    physical=without_gains(r['physical_input'])
    result=variants.thermal_counterfactual(physical,active,cfg,compiled['services'])
    witness=result['active_counterfactual_witness']
    attribution=dict(active_counterfactual_witness=witness,systems_feedback_frozen_at_actual_physical_input=False,
        counterfactual_input_sha256=result['input_sha256'],zones=[dict(zone_id=z.id,daily=[dict(
            heating_without_interior_gains_kwh=sum(max(h['zones'][z.id]['power_w'],0.)for h in result['hourly'][n*24:(n+1)*24])/1000
        )for n in range(365)])for z in physical.zones])
    verified=counter.verify(physical,attribution,cfg,compiled)
    assert composition.physical_sha(verified)==result['input_sha256']
    assert set(witness['applied_ahu_result']['zones'])=={'Z1','Z2','Z3'}
    assert len(witness['applied_ahu_result']['bound_supply_by_zone'])==len(r['current_ahu_result']['bound_supply_by_zone'])
