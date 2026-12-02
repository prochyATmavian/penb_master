"""Presentation witnesses; no thermal solver or vendor-dependent targets."""
from copy import deepcopy

import pytest

from backend import penb_active_reporting as reporting
from backend.penb_active_systems import ActiveSystems, digest
from test_penb_active_ahu_annual import native, profile as ahu_profile, basis, steam_parameters, coil
from test_penb_chp_annual import profile as chp_profile
from test_penb_chp_national import policy
from test_penb_pipeline_technologies import controls


def closed():
    return dict(version='closed-G', services=[
        dict(service=u, present=True, kind='boiler' if u != 'cooling' else 'cooling',
            carrier='gas', nominal_output_kw=15., generation_factor=.95,
            missing_fields=[]) for u in ('heating', 'dhw', 'cooling')],
        equipment_sources=[dict(binding_id=u, branch=u, kind='boiler', services=[use],
            nominal_output_kw=15., source_basis=basis('base-nameplate'), missing_fields=[])
            for u, use in [('heating', 'heating'), ('hot_water.generator', 'dhw')]],
        ventilation=[dict(zone_id='Z1', present=True, nominal_flow_m3_h=100.,
            heat_recovery_active_choice='legacy_scalar', declared_heat_recovery_efficiency=.5, missing_fields=[])],
        lighting=[dict(zone_id='Z1', present=True, light_source_type='LED', missing_fields=[])],
        complete_row_data=True, complete_metadata_scope=True,
        calculation_methods_accepted=False, can_issue=False)


@pytest.fixture(scope='module')
def source():
    case, services = native()
    return case, services


def fixture(source, *, ahu=False, chp=True, steam=False, nameplates=True, backup=0., declared=False,
            cooling=False, maximum_rh=100., humidity_capability=False):
    case, services = source
    raw = dict(method='source-owned-active-systems-composition-v1')
    if chp:
        p = chp_profile(case, services)
        if humidity_capability:
            p = p.model_copy(update={'heat_service_priority': ['dhw', 'heating', 'humidity']})
        raw.update(chp={'actual':p.model_dump(mode='json')},
            chp_national={'actual':policy(gross=True).model_dump(mode='json')})
        if nameplates:
            raw['chp_nameplates'] = {'actual':dict(system_id=p.system_id,
                nominal_thermal_output_kw=12., nominal_gross_electric_output_kw=3., source_basis=basis('CHP-nameplate'))}
        if declared:
            raw['chp_backup'] = {'actual':dict(heating='base_heating_source',
                humidity='absent', dhw='base_DHW_source', source_basis=basis('installed-backup'))}
    if ahu:
        changes = steam_parameters() if steam else {}
        if cooling:
            changes.update(cooling_coil=coil().model_dump(mode='json'),
                           maximum_zone_rh_percent=[maximum_rh]*8760)
            if maximum_rh < 100.:
                changes.update(dehumidification_reheat_service='humidity',
                               dehumidification_reheat_allocation_basis=basis('explicit-humidity-control'))
        a = ahu_profile(case, services, **changes)
        raw.update(ahu={'actual':a.model_dump(mode='json')}, coil_supplies={'actual':[dict(
            zone_id='Z1', source_basis=basis('coil-source'), heating_distribution_efficiency=1.,
            heating_distribution_basis=basis('heater'), heating_source='building_heating_plant',
            cooling_method='absent_no_cooling_or_dehumidification', cooling_source=None,
            cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',
            cooling_control_basis=basis('control'), cooling_distribution_efficiency=1.,
            cooling_emission_efficiency=1., cooling_network_basis=basis('network'),
            external_cooling_controls=dict(controls(False), control_powers_kw=[0.]), reference_seasonal_eer=None)]})
        if nameplates:
            raw['ahu_nameplates'] = {'actual':dict(system_id=a.system_id, nominal_supply_flow_m3_h=125.,
                nominal_heating_output_kw=12., nominal_humidifier_input_kw=2. if steam else None,
                source_basis=basis('AHU-nameplate'))}
            if cooling:
                raw['ahu_nameplates']['actual']['nominal_cooling_output_kw']=10.
        if cooling:
            supply=raw['coil_supplies']['actual'][0]
            supply.update(cooling_method='EN16798-13-demand-following-air-compressor',
                cooling_source=dict(source_basis=basis('cooling-product'),performance_basis=basis('EN14511'),
                    validity_basis=basis('product-domain'),performance_route='EN14511_nominal_EER_Eq20c',
                    heat_rejection='AIR_C_COND',rated_eer=3.,rated_capacity_kw=10.,
                    rated_evaporator_outlet_c=7.,rated_condenser_inlet_c=35.,capacity_correction_k=0.,
                    capacity_correction_basis=basis('explicit-capacity-correction'),minimum_ambient_c=10.,
                    maximum_ambient_c=50.,minimum_outlet_c=5.,maximum_outlet_c=28.,minimum_condenser_inlet_c=20.,
                    electricity_boundary='product_input_includes_integrated_condenser_fans_and_controls'))
    design = ActiveSystems.model_validate(raw).model_dump(mode='json')
    ports = dict(role='actual', design_sha256=digest(design), physical_input_sha256='f'*64,
        services_sha256=digest(services), active_AHU=None)
    systems = dict(active_systems_design=design, active_systems_source_ports=ports,
        end_uses={u:float(i+1) for i,u in enumerate(reporting.SERVICES)})
    if chp:
        effective = deepcopy(design['chp']['actual']); effective['physical_input_sha256']='f'*64
        physical = dict(role='actual', system_id=p.system_id, source_profile_sha256=digest(effective),
            physical_input_sha256='f'*64, services_sha256=p.services_sha256,
            annual=dict(fuel_input_lhv_kwh=300.,useful_heat_output_kwh=180.,
                gross_electric_output_kwh=60., usable_NET_electricity_kwh=50.),
            annual_heat_by_service_kwh=dict(heating=100.,dhw=80.,humidity=0.),
            annual_backup_by_service_kwh=dict(heating=backup,dhw=0.,humidity=0.),
            component_method='source-bound-part-load-diagram')
        systems.update(CHP_annual_physical=physical,
            CHP_national_accounting=dict(role='actual', policy_sha256=digest(design['chp_national']['actual']),
                physical_result_sha256=digest(physical), method='source-aware-national', annual={'national_delivered_kwh':300.}),
            CHP_PV_composition=dict(source_order='CHP_NET_before_PV_then_PV_only_battery'))
    if ahu:
        ports['active_AHU'] = dict(system_id=a.system_id, source_profile_sha256=digest(design['ahu']['actual']),
            source_book_sha256='b'*64, zones={'Z1':dict(annual=dict(served_heating_kwh=10.,
                coil_useful_heat_by_service_kwh=dict(heating=10.,humidity=2. if steam else 0.),
                coil_cooling_by_service_kwh=dict(cooling=0.,humidity=0.),
                steam_electricity_kwh=2. if steam else 0.), unmet_hours=[])})
    return dict(cases={'actual':{'systems':systems}})


def test_chp_actual_documentary_nameplate_replaces_legacy_plant_without_faking_eta(source):
    result=fixture(source);out=reporting.systems_table(result,closed())
    assert out['complete_row_data']
    assert [r['kind'] for r in out['equipment_sources']] == ['cogeneration']
    chp=out['cogeneration'][0]
    assert chp['nominal_thermal_output_kw']==12. # not tested8kW or annual peak
    assert chp['nominal_gross_electric_output_kw']==3.
    assert chp['generation_factor'] is None
    assert chp['product_test_points']['chp100_sup100']['thermal_output_kw']==8.
    assert chp['annual_heat_by_service_kwh']==dict(heating=100.,dhw=80.,humidity=0.)
    for row in out['services']:
        assert row['end_use_delivered_mwh']==result['cases']['actual']['systems']['end_uses'][row['service']]/1000
    assert set(r['service'] for r in out['services'])==set(reporting.SERVICES)
    assert not out['calculation_methods_accepted'] and not out['can_issue']


def test_original_closed_fan_lighting_and_callers_are_not_mutated(source):
    result=fixture(source,ahu=True);table=closed();before=deepcopy((result,table))
    out=reporting.systems_table(result,table)
    assert (result,table)==before
    assert out['lighting']==table['lighting']
    assert out['ventilation'][0]['nominal_flow_m3_h']==100.
    assert out['active_AHU'][0]['nominal_flow_m3_h']==125.
    assert out['ventilation'][0]['declared_heat_recovery_efficiency'] is None
    assert out['active_AHU'][0]['seasonal_recovery_efficiency'] is None
    out['lighting'][0]['light_source_type']='changed'
    assert table==before[1]


def test_humidity_steam_and_ahu_heat_keep_separate_useful_and_carrier_ports(source):
    result=fixture(source,ahu=True,chp=False,steam=True)
    annual=result['cases']['actual']['systems']['active_systems_source_ports']['active_AHU']['zones']['Z1']['annual']
    annual['coil_cooling_by_service_kwh']=dict(cooling=7.,humidity=3.)
    annual['humidifier_pump_electricity_kwh']=.5
    out=reporting.systems_table(result,closed())
    assert out['complete_row_data'] and len(out['humidity'])==1
    hu=out['humidity'][0]
    assert hu['humidification_installed'] and not hu['dehumidification_installed']
    assert hu['nominal_input_kw']==2.
    assert hu['annual']['steam_electricity_kwh']==2.
    assert hu['annual']['coil_useful_heat_by_service_kwh']['humidity']==2.
    byuse={r['service']:r for r in out['services']}
    assert byuse['humidity']['present']
    assert byuse['humidity']['active_AHU_useful_ports_by_zone']['Z1']==dict(
        coil_useful_heat_kwh=2.,coil_useful_cooling_kwh=3.,steam_electricity_kwh=2.,humidifier_pump_electricity_kwh=.5)
    assert byuse['heating']['active_AHU_useful_ports_by_zone']['Z1']==dict(
        coil_useful_heat_kwh=10.,coil_useful_cooling_kwh=0.,steam_electricity_kwh=0.,humidifier_pump_electricity_kwh=0.)
    assert byuse['cooling']['active_AHU_useful_ports_by_zone']['Z1']['coil_useful_cooling_kwh']==7.


@pytest.mark.parametrize('maximum_rh,controlled', [(100.,False),(60.,True),(99.9,True)])
def test_wet_cooling_coil_is_separate_humidity_service_only_with_declared_RH_control(source,maximum_rh,controlled):
    result=fixture(source,ahu=True,chp=False,cooling=True,maximum_rh=maximum_rh)
    out=reporting.systems_table(result,closed())
    assert out['complete_row_data']
    assert out['active_AHU'][0]['zones'][0]['cooling_coil']
    assert next(r for r in out['services'] if r['service']=='cooling')['active_AHU_cooling_installed']
    assert bool(out['humidity']) is controlled
    assert next(r for r in out['services'] if r['service']=='humidity')['present'] is controlled
    if controlled:
        assert out['humidity'][0]['dehumidification_installed']
        assert not out['humidity'][0]['humidification_installed']


@pytest.mark.parametrize('ahu,chp',[(True,False),(False,True),(True,True)])
def test_missing_documentary_nameplate_blocks_without_peak_or_testpoint_substitution(source,ahu,chp):
    out=reporting.systems_table(fixture(source,ahu=ahu,chp=chp,nameplates=False),closed())
    assert not out['complete_row_data']
    assert out['active_reporting']['missing_fields']
    if chp:assert out['cogeneration'][0]['nominal_thermal_output_kw'] is None
    if ahu:assert out['active_AHU'][0]['nominal_flow_m3_h'] is None


def test_only_declared_currently_consumed_backup_is_reported_as_installed(source):
    out=reporting.systems_table(fixture(source,backup=25.,declared=True),closed())
    assert out['complete_row_data']
    assert [r['binding_id'] for r in out['equipment_sources']][0]=='heating'
    assert len(out['equipment_sources'])==2 # no inherited TV boiler, backupTV=0
    assert out['equipment_sources'][0]['annual_backup_by_service_kwh']=={'heating':25.}
    assert out['cogeneration'][0]['source_coverage_percent']['heating']==80.
    h=next(r for r in out['services'] if r['service']=='heating')
    assert h['kind']=='cogeneration_with_source_proven_backup'


def test_nonzero_backup_without_source_proof_blocks_and_does_not_resurrect_placeholder(source):
    out=reporting.systems_table(fixture(source,backup=25.),closed())
    assert not out['complete_row_data']
    assert all(r['kind']!='boiler' for r in out['equipment_sources'])
    assert any(r['path']=='cogeneration.backup.heating' for r in out['active_reporting']['missing_fields'])


@pytest.mark.parametrize('mutation',['ports-role','physical-role','national-role','CHP-id','CHP-profile','AHU-profile','AHU-zone','design-hash','national-physical'])
def test_other_roles_or_source_books_cannot_be_reported_as_actual_installation(source,mutation):
    result=fixture(source,ahu=True);s=result['cases']['actual']['systems'];p=s['active_systems_source_ports']
    if mutation=='ports-role':p['role']='classification'
    elif mutation=='physical-role':s['CHP_annual_physical']['role']='requirement'
    elif mutation=='national-role':s['CHP_national_accounting']['role']='classification'
    elif mutation=='CHP-id':s['CHP_annual_physical']['system_id']='foreign'
    elif mutation=='CHP-profile':s['CHP_annual_physical']['source_profile_sha256']='a'*64
    elif mutation=='AHU-profile':p['active_AHU']['source_profile_sha256']='a'*64
    elif mutation=='AHU-zone':p['active_AHU']['zones']['foreign']=p['active_AHU']['zones'].pop('Z1')
    elif mutation=='design-hash':p['design_sha256']='a'*64
    elif mutation=='national-physical':s['CHP_national_accounting']['physical_result_sha256']='a'*64
    with pytest.raises(ValueError):reporting.systems_table(result,closed())


def test_reference_only_design_does_not_create_actual_equipment(source):
    result=fixture(source);s=result['cases']['actual']['systems'];d=s['active_systems_design']
    p=d['chp'].pop('actual');p['role']='classification';p['profile']['role']='classification_reference'
    d['chp']['classification']=p
    n=d['chp_national'].pop('actual');n['assessment_role']='classification';d['chp_national']['classification']=n
    d['chp_nameplates']['classification']=d['chp_nameplates'].pop('actual')
    assert reporting.systems_table(result,closed())==closed()


def test_no_active_design_is_an_exact_deepcopy():
    table=closed();out=reporting.systems_table({'cases':{'actual':{'systems':{}}}},table)
    assert out==table and out is not table


def service_row(table, use):
    return next(r for r in table['services'] if r['service'] == use)


@pytest.mark.parametrize('energy', [0., 623.])
def test_lighting_presence_comes_from_actual_inventory_not_missing_service_default_or_annual_use(source, energy):
    result = fixture(source)
    result['cases']['actual']['systems']['end_uses']['lighting'] = energy
    table = closed()
    table['services'].append(dict(service='lighting', present=False,
        not_applicable_reason='Old missing-service default.', missing_fields=[]))
    before = deepcopy((result, table))
    out = reporting.systems_table(result, table)
    lighting = service_row(out, 'lighting')
    assert lighting['present'] is True
    assert lighting['kind'] == 'lighting' and lighting['carrier'] == 'electricity'
    assert lighting['presence_origin'] == 'actual_zone_lighting_inventory'
    assert lighting['installed_zone_ids'] == ['Z1']
    assert lighting['end_use_delivered_mwh'] == energy / 1000
    assert 'not_applicable_reason' not in lighting
    assert out['lighting'] == table['lighting']
    assert (result, table) == before


def test_actual_lighting_absence_is_not_changed_by_a_source_heat_priority(source):
    result = fixture(source)
    table = closed()
    table['lighting'][0]['present'] = False
    result['cases']['actual']['systems']['end_uses']['lighting'] = 0.
    out = reporting.systems_table(result, table)
    lighting = service_row(out, 'lighting')
    assert lighting['present'] is False
    assert lighting['installed_zone_ids'] == []
    assert lighting['presence_origin'] == 'actual_zone_lighting_inventory'


@pytest.mark.parametrize('ahu', [False, True])
def test_CHP_humidity_priority_is_only_capability_without_actual_RH_equipment(source, ahu):
    result = fixture(source, ahu=ahu, steam=False, humidity_capability=True)
    source_design = result['cases']['actual']['systems']['active_systems_design']['chp']['actual']
    assert 'humidity' in source_design['heat_service_priority']
    result['cases']['actual']['systems']['end_uses']['humidity'] = 0.
    out = reporting.systems_table(result, closed())
    humidity = service_row(out, 'humidity')
    assert humidity['present'] is False
    assert humidity['installed_zone_ids'] == []
    assert humidity.get('nominal_output_kw') is None
    assert out['humidity'] == []
    assert 'humidity' in out['cogeneration'][0]['heat_service_capabilities']
    assert 'humidity' not in out['cogeneration'][0]['services']
    assert 'humidity' not in out['equipment_sources'][-1]['services']
    assert 'humidity' not in out['equipment_sources'][-1]['generation_factors']


@pytest.mark.parametrize('steam,cooling,maximum_rh', [(True, False, 100.), (False, True, 60.)])
def test_installed_RH_equipment_stays_present_in_zero_consumption_year(source, steam, cooling, maximum_rh):
    result = fixture(source, ahu=True, steam=steam, cooling=cooling,
        maximum_rh=maximum_rh, humidity_capability=True)
    systems = result['cases']['actual']['systems']
    systems['end_uses']['humidity'] = 0.
    annual = systems['active_systems_source_ports']['active_AHU']['zones']['Z1']['annual']
    annual.update(coil_useful_heat_by_service_kwh=dict(heating=0., humidity=0.),
        coil_cooling_by_service_kwh=dict(cooling=0., humidity=0.), steam_electricity_kwh=0.,
        humidifier_pump_electricity_kwh=0.)
    out = reporting.systems_table(result, closed())
    humidity = service_row(out, 'humidity')
    assert humidity['present'] is True and humidity['end_use_delivered_mwh'] == 0.
    assert humidity['presence_origin'] == 'actual_AHU_humidity_installation'
    assert humidity['installed_zone_ids'] == ['Z1']
    assert len(out['humidity']) == 1
    assert out['humidity'][0]['humidification_installed'] is steam
    assert out['humidity'][0]['dehumidification_installed'] is cooling


@pytest.mark.parametrize('legacy_backup_input', [0., .0375, None])
def test_common_CHP_fuel_is_not_reported_as_zero_or_reallocated_by_G_projection(source, legacy_backup_input):
    result = fixture(source, backup=25., declared=True)
    table = closed()
    for use in ('heating', 'dhw'):
        service_row(table, use)['unit_input_allocated_to_zones_mwh'] = legacy_backup_input
    before = deepcopy(result)
    out = reporting.systems_table(result, table)
    assert result == before
    chp = out['cogeneration'][0]
    assert chp['annual_physical']['fuel_input_lhv_kwh'] == 300.
    assert chp['annual_heat_by_service_kwh'] == dict(heating=100., dhw=80., humidity=0.)
    assert chp['national_annual'] == {'national_delivered_kwh': 300.}
    assert [r['kind'] for r in out['equipment_sources']] == ['boiler', 'cogeneration']
    for use in ('heating', 'dhw'):
        row = service_row(out, use)
        assert row['unit_input_allocated_to_zones_mwh'] is None
        assert row['unit_input_allocation_scope'] == 'not_applicable_to_CHP_common_fuel_source'
        assert row['backup_unit_input_allocated_to_zones_mwh'] == legacy_backup_input
        assert row['CHP_common_fuel_book_path'] == 'cogeneration.' + chp['system_id'] + '.annual_physical.fuel_input_lhv_kwh'
        assert 'CHP_fuel_allocated_kwh' not in row


def test_positive_CHP_humidity_heat_without_installed_treatment_is_a_reporting_contradiction(source):
    result = fixture(source, ahu=True, steam=False)
    systems = result['cases']['actual']['systems']
    systems['CHP_annual_physical']['annual_heat_by_service_kwh']['humidity'] = 1.
    systems['CHP_national_accounting']['physical_result_sha256'] = digest(systems['CHP_annual_physical'])
    with pytest.raises(ValueError, match='instalovanou službu'):
        reporting.systems_table(result, closed())


def test_actual_configuration_enables_CHP_service_even_when_closed_aggregate_is_a_placeholder(source):
    result = fixture(source)
    result['configuration'] = dict(zones={'Z1':dict(heating_enabled=True)}, hot_water=dict(enabled=True))
    table = closed()
    service_row(table, 'heating').update(present=False, kind='none')
    service_row(table, 'dhw').update(present=False, kind='none')
    out = reporting.systems_table(result, table)
    assert service_row(out, 'heating')['present'] is True
    assert service_row(out, 'heating')['kind'] == 'cogeneration'
    assert service_row(out, 'dhw')['present'] is True
    assert service_row(out, 'dhw')['kind'] == 'cogeneration'
    assert [r['kind'] for r in out['equipment_sources']] == ['cogeneration']
