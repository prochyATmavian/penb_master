from copy import deepcopy
import math
import pytest
from backend import penb_active_coupling as coupled,penb_active_composition as composition
from backend import penb_vzt_reference_partition as partition,penb_reference_ventilation as reference
from backend.penb_active_systems import ActiveSystems
from backend.penb_active_ahu_models import digest
from test_penb_detailed_ahu_core import BASIS
from test_penb_detailed_ahu_main import context
from test_penb_other_heat_recovery import spec as recovery
from test_penb_unit_treatment import steam_source
from test_penb_active_ahu_annual import basis


def fixture(role):
    cfg,compiled,active=context(isolated_passive=True)
    cfg.zones['Z1'].residential=True;compiled['services']['zones']['Z1']['residential']=True
    source=basis(role+' independent mixed-use reference design')
    facts={zid:dict(purpose=role,zone_id=zid,residential=zid=='Z1',source_basis=source,
        **(dict(detailed_hourly_air_treatment_basis=source)if zid!='Z3'else {}))for zid in cfg.zones}
    cfg.reference_ventilation_convention=reference.CurrentHeatingReferenceConvention.model_validate(dict(method=reference.CURRENT_METHOD,references={role:facts}))
    raw=active.model_dump(mode='json');actual=raw['ahu']['actual'];actual['services_sha256']=digest(compiled['services'])
    ref=deepcopy(actual);ref.update(role=role,system_id=role+'-partition')
    original=ref['devices'][0];devices=[]
    for zid in ('Z1','Z2'):
        d=deepcopy(original);ident=role+'-'+zid;res=zid=='Z1'
        d.update(physical_device_id=ident,equipment_owner_room_id=zid,
            humidity_control='source_selected_critical_room',critical_room_id=zid,
            humidifier=dict(kind='steam',source_basis=source,maximum_water_kg_h=1.,energy_carrier='electricity'),
            steam_generation=steam_source(),reference_recovery_design=dict(method='CZ-reference-detailed-hourly-recovery-v1',
                role=role,source_basis=source,annual_heating_efficiency=0. if res else .30),
            unit_air_boundary='all_outdoor_tight_OTHER_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater')
        network=d['network'];network['physical_network_id']='NET-'+ident
        d['documentary_rating'].update(physical_device_id=ident,source_basis=source,origin='estimated',
            estimate_note='Authored independently specified virtual reference stream, not an actual installed device.')
        network['terminals']=[t for t in network['terminals']if t['served_thermal_zone_id']==zid]
        qs=sum(t['requested_supply_flow_m3_h'][0]*t['supply_leakage_factor']for t in network['terminals'])
        qe=-sum(t['requested_extract_M5_signed_m3_h'][0]*t['extract_leakage_factor']for t in network['terminals'])
        network.update(actual_supply_duct_inlet_m3_h=[qs]*8760,actual_extract_duct_outlet_m3_h=[qe]*8760)
        d['source'].update(zone_id=zid,cooling_method='CZ-reference-constant-EER',reference_seasonal_eer=2.7)
        d['heat_recovery']=recovery(source_basis=source,nominal_temperature_effectiveness=0. if res else .30,
            velocity_factor_C2=(qs/qe)**.4,nominal_moisture_effectiveness=.20)
        for point in d['heat_recovery']['moisture_function']['points']:point['moisture_factor45b']=1.
        d['steam_generation'].update(performance=dict(method='264-2020-Annex1-Table1-electric-steam-reference',
            role=role+'_reference',technology='electric_electrode_or_resistance_steam',carrier_selection_basis=source),
            energy_method=dict(method='source-declared-useful-output-to-electricity-input-ratio',
                useful_output_definition='ISO52016-produced-steam-latent-effect',
                input_definition='generator_electricity_including_declared_integrated_auxiliaries',definition_basis=source))
        for key in ('supply_fan','extract_fan'):d[key]['per_fan_specific_power_ws_m3']=1500.
        d['supply_fan']['nominal_flow_m3_h']=100.*qs/47.
        d['extract_fan']['nominal_flow_m3_h']=100.*qe/48.
        devices.append(d)
    ref['devices']=devices;ref['humidity_dispatch_order']=[d['physical_device_id']for d in devices]
    for z in ref['zones']:z['minimum_zone_rh_percent']=[35. if z['zone_id']in('Z1','Z2')else 0.]*8760
    ref['reference_stream_partitions']=[dict(method=partition.METHOD,source_basis=source,actual_physical_unit_id='U1',
        reference_unit_ids=ref['humidity_dispatch_order'],declared_total_reference_supply_m3_h=47.,
        declared_total_reference_extract_m3_h=48.,
        declared_total_reference_nominal_supply_m3_h=100.,declared_total_reference_nominal_extract_m3_h=100.,
        boundary='independent_virtual_reference_streams_by_zone_use_not_additional_actual_units_or_copied_actual_products')]
    raw['ahu'][role]=ref
    return cfg,compiled,ActiveSystems.model_validate(raw)


@pytest.mark.parametrize('role',['classification','requirement'])
def test_native_mixed_use_reference_retains_0_and_30_percent_and_one_flow_budget(role,record_property):
    cfg,compiled,active=fixture(role);physical=compiled['actual'];services=compiled['services']
    receipt=partition.verify(active.ahu[role],active.ahu['actual'],services['zones'])[0]
    assert not receipt['actual_equipment_or_energy_duplicated']
    out=coupled.coupled_systems(physical,services,cfg,active_systems=active,compiled=compiled,is_reference=True,reference_purpose=role)
    ahu=out['current_ahu_result'];book=out['systems'];expected_steam=0.
    assert ahu['all_requested_states_met'],ahu['requirements']
    for zid,expected in [('Z1',0.),('Z2',.30)]:
        ident=role+'-'+zid;review=ahu['detailed_reference_recovery_audit'][ident]
        assert review['matches_declared_heating_fraction']
        assert review['effective_positive_sensible_fraction']==pytest.approx(expected,abs=1e-9)
        for row in ahu['detailed_device_records'][ident]:
            water=row['generated_humidifier_water_kg']
            # At sea level both source-defined density curves equal1.204.
            # ISO uses2466kJ/kg; EN82 must not be divided a second time.
            expected_input=water*(2466000./3600000.)/.70
            assert row['steam_electricity_kwh']==pytest.approx(expected_input,abs=1e-12)
            expected_steam+=expected_input
    fans=0.
    for flow in (47.,48.):
        ratio=flow/100.
        factor=1.0547-2.5576*ratio+3.6314*ratio**2-1.1285*ratio**3
        fans+=flow*1500.*factor/3600000*8760
    assert book['carriers']['electricity']==pytest.approx(fans+expected_steam,abs=1e-6)
    assert book['annual_delivered_kwh']==pytest.approx(math.fsum(book['carriers'].values()),abs=1e-6)
    assert book['end_uses']['cooling']==0.
    record_property('hours_checked',8760);record_property('reference_fans_kwh',fans)


def test_reference_partition_rejects_double_terminal_or_flow_without_touching_actual():
    cfg,compiled,active=fixture('classification');p=active.ahu['classification']
    p.reference_stream_partitions[0].declared_total_reference_supply_m3_h=94.
    with pytest.raises(ValueError,match='průtok'):partition.verify(p,active.ahu['actual'],compiled['services']['zones'])


def test_standalone_reference_dehumidification_is_not_divided_by_cooling_EER():
    from backend.penb_detailed_ahu_services import coil_energy_ports
    cfg,compiled,active=fixture('classification');p=active.ahu['classification']
    row=dict(coil_useful_heat_by_service_kwh=dict(heating=0.,humidity=0.),
        coil_cooling_by_service_kwh=dict(cooling=.27,humidity=.65),steam_electricity_kwh=0.,
        humidifier_pump_electricity_kwh=0.,auxiliary_ventilation_electricity_kwh=0.)
    result=dict(detailed_device_records={d.physical_device_id:[row]*8760 for d in p.devices})
    ports=coil_energy_ports(active,result,compiled['actual'],compiled['services'],'classification')
    assert float(ports['cooling_electricity'].sum())==pytest.approx(2*.27/2.7*8760,abs=1e-7)
    assert float(ports['humidity_electricity'].sum())==pytest.approx(2*.65/.65*8760,abs=1e-7)
    for records in ports['detailed_device_source_records'].values():
        assert all(r['reference_dehumidification_efficiency']==.65 for r in records)
