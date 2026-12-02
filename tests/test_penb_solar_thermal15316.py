"""Independent scalar method2 examples and transport, no fitted vendor total."""
from copy import deepcopy
from decimal import Decimal as D
import math

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app import app
from backend import penb_solar_thermal15316 as solar
from test_epb_building import BASIS


def request():
    service = dict(source_basis=BASIS,reference_temperature_basis=BASIS,
        allocation_fraction=1.,required_distribution_heat_kwh=1000.,reference_temperature_c=80.,
        low_temperature_c=10.,high_temperature_c=60.,backup_setpoint_c=70.,
        nominal_backup_auxiliary_kwh=20.,nominal_backup_losses_kwh=30.)
    system = dict(source_basis=BASIS,collector_area_m2=4.,collector_peak_efficiency=.8,
        incidence_modifier=.9,collector_linear_loss_w_m2k=3.,collector_quadratic_loss_w_m2k2=.01,
        pipe_loss_w_k=2.,loop_efficiency=.9,tank_volume_l=300.,backup_volume_l=100.,
        backup_control_factor=1.,layout='SER',tank_loss_w_k=0.,pump_input_w=50.,annual_pump_hours=1200.,
        backup_pipe_loss_factor=.02,recoverable_loss_fraction=1.,backup_losses_included_in_generator_efficiency=False,
        correlation=dict(source_basis=BASIS,coefficients=[1.029,-.065,-.245,.0018,.0215,0.],application_factor=1.08))
    return dict(method=solar.METHOD,source_basis=BASIS,climate_basis=BASIS,prepared_service_inputs_basis=BASIS,
        system=system,months=[dict(month=m,mean_plane_irradiance_w_m2=100.,outdoor_temperature_c=10.,
            store_ambient_temperature_c=20.,heating_distribution_heat_kwh=0.,services=dict(dhw=deepcopy(service))) for m in range(1,13)])


def test_independent_decimal_Fchart_and_auxiliary_units():
    raw=request();result=solar.calculate(raw)
    # Independently reduce the January equations, exact decimal operands.
    X=D(4)*D('3.9')*D('.9')*D(70)*D(744)/D(1000000)
    Y=D(4)*D('.9')*D('.8')*D('.9')*D(100)*D(744)/D(1000000)
    gain=D('1.08')*(D('1.029')*Y-D('.065')*X-D('.245')*Y**2+D('.0018')*X**2+D('.0215')*Y**3)*D(1000)
    january=result['monthly'][0]['services']['dhw']
    assert january['storage_correction']==1.
    assert january['X']==pytest.approx(float(X),abs=1e-13)
    assert january['Y']==pytest.approx(float(Y),abs=1e-13)
    assert january['solar_output_kwh']==pytest.approx(float(gain),abs=1e-10)
    assert january['backup_output_kwh']==pytest.approx(1000-float(gain),abs=1e-10)
    assert january['solar_auxiliary_kwh']==5. #50W×100h/1000
    assert january['recoverable_heat_kwh']==0. #No heating demand: Eq43 restriction.
    assert january['heat_balance_error_kwh']==pytest.approx(0.,abs=1e-12)
    assert result['annual_by_service']['dhw']['solar_auxiliary_kwh']==60.
    assert not result['hourly_series_invented']
    assert not result['main_assessment_integration']


def test_backup_thermal_loss_is_reduced_at_exactly_eighty_percent_solar_coverage():
    raw = request()
    raw['system'].update(collector_area_m2=1., collector_peak_efficiency=1.,
        incidence_modifier=1., loop_efficiency=1.)
    raw['system']['correlation'].update(application_factor=1., coefficients=[1.6, 0., 0., 0., 0., 0.])
    january = raw['months'][0]
    january['mean_plane_irradiance_w_m2'] = 500.
    january['services']['dhw']['required_distribution_heat_kwh'] = 744.
    result = solar.calculate(raw)['monthly'][0]['services']['dhw']
    assert result['fraction'] == .8
    assert result['backup_auxiliary_kwh'] == pytest.approx(4.)
    assert result['backup_losses_kwh'] == pytest.approx(6.)


def monthly_solar_building():
    from test_penb_reviewed_monthly import zone

    raw_zone = zone().model_dump(mode='json')
    basis = raw_zone['parameter_basis']
    for month in raw_zone['climate']:
        month['temperature_c'] = 10.
    supply = dict(source_basis=basis, carrier='gas', efficiency=.8,
        input_boundary='delivered_energy_net_calorific_value_for_fuels',
        auxiliary_electricity_kwh=[0.]*12)
    raw_zone['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=supply, dhw=dict(supply=deepcopy(supply), drawn_l=[1000.*3600/(4.18*40.)]*12,
            temperature_lift_k=40., unrecovered_storage_and_distribution_kwh=[0.]*12), lighting=None)
    spec = request()
    spec['system'].update(backup_volume_l=0., backup_pipe_loss_factor=0., recoverable_loss_fraction=0.)
    for month in spec['months']:
        month['services']['dhw'].update(nominal_backup_auxiliary_kwh=0., nominal_backup_losses_kwh=0.)
    return dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis, temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw_zone}, partitions=[], solar_thermal=dict(zone_id='z', method2=spec))


@pytest.mark.parametrize('backup_carrier', ['gas', 'electricity'])
def test_monthly_series_solar_dhw_closes_delivered_and_primary_energy_with_two_references(backup_carrier):
    from backend.penb_document import _monthly_system_schedule
    from backend.penb_normative import CZ_NREN

    actual = monthly_solar_building()
    actual['zones']['z']['services']['dhw']['supply']['carrier'] = backup_carrier
    baseline = {key: value for key, value in actual.items() if key != 'solar_thermal'}
    basis = actual['applicability_basis']
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-comparison', json=dict(
        method='monthly-declared-czech-reference-comparison-v1', actual=actual,
        classification=dict(source_basis=basis, building=baseline),
        requirement=dict(source_basis=basis, building=baseline), requirement_regime='existing_or_changed',
        zones={'z': dict(source_basis=basis, residential=False, energy_reference_area_m2=100.)}))
    assert response.status_code == 200, response.text
    result = response.json()
    calculated = result['actual']
    method = calculated['solar_thermal_audit']
    assert method['monthly_building_integration'] and method['zone_id'] == 'z'
    assert _monthly_system_schedule(calculated)['monthly_solar_thermal_balance_checked']
    altered = deepcopy(calculated)
    altered['zones']['z']['delivered_energy']['monthly'][0]['auxiliary_kwh_by_service']['dhw'] += .01
    assert not _monthly_system_schedule(altered)['monthly_solar_thermal_balance_checked']
    if backup_carrier == 'gas':
        from io import BytesIO
        from pypdf import PdfReader
        from backend.penb_assessment_pdf import create_monthly_working_pdf
        from backend.penb_document import prepare_monthly

        result.update(project_id='monthly-solar', revision=1, geometry_sha256='b'*64,
            envelope_schedule=dict(exterior=[], ground=[]), project_source_binding={'fixture': True},
            generator_ratings={'records': [], 'missing': []},
            zone_equipment={key: {'records': {}, 'missing': []} for key in ('ventilation', 'lighting')})
        protocol = prepare_monthly(result, project_name='Solární předehřev', identity=None)
        pdf = PdfReader(BytesIO(create_monthly_working_pdf(protocol, 'Solární předehřev')))
        printed = ' '.join(' '.join(page.extract_text().split()) for page in pdf.pages)
        assert 'Sériový solární předehřev teplé vody' in printed
        assert 'Teplo záložního zdroje' in printed
    operands = calculated['zones']['z']['dhw_thermal_operands']
    assert operands['generator_need_kwh'] == pytest.approx([1000.]*12)
    for index, row in enumerate(calculated['delivered_energy']['monthly']):
        solar_heat = operands['solar_output_kwh'][index]
        backup = operands['backup_generator_need_kwh'][index]
        assert solar_heat > 0.
        assert solar_heat+backup == pytest.approx(1000.)
        expected = {'electricity': 5., 'onsite_solar_thermal': solar_heat}
        expected[backup_carrier] = expected.get(backup_carrier, 0.) + backup/.8
        assert row['carrier_kwh_by_service']['dhw'] == pytest.approx(expected)
        assert row['auxiliary_kwh_by_service']['dhw'] == pytest.approx(5.)
    for ref in result['references'].values():
        assert 'solar_thermal_audit' not in ref['building']
        reference_book = ref['building']['delivered_energy']
        assert reference_book['monthly'][0]['carrier_kwh_by_service']['dhw'] == {
            'electricity': 0., backup_carrier: 1250.}
        assert calculated['annual_heating_need_kwh'] == ref['building']['annual_heating_need_kwh']
        heat = math.fsum(operands['solar_output_kwh'])
        energy = calculated['delivered_energy']
        reference_primary = math.fsum(amount*CZ_NREN[carrier]
            for service in reference_book['annual_carrier_kwh_by_service'].values()
            for carrier, amount in service.items())
        assert energy['annual_nonrenewable_primary_kwh']-reference_primary == pytest.approx(
            -heat/.8*CZ_NREN[backup_carrier]+60.*CZ_NREN['electricity'])
        assert energy['annual_delivered_kwh']-reference_book['annual_delivered_kwh'] == pytest.approx(
            heat*(1.-1./.8)+60.)


@pytest.mark.parametrize('conflict', ['demand', 'climate', 'backup_auxiliary', 'missing_backup_volume', 'duplicate_dhw_loss'])
def test_monthly_series_solar_dhw_rejects_incompatible_boundaries(conflict):
    building = monthly_solar_building()
    spec = building['solar_thermal']['method2']
    if conflict == 'demand':
        spec['months'][0]['services']['dhw']['required_distribution_heat_kwh'] += 1.
    if conflict == 'climate':
        spec['months'][0]['outdoor_temperature_c'] += 1.
    if conflict == 'backup_auxiliary':
        spec['months'][0]['services']['dhw']['nominal_backup_auxiliary_kwh'] = 1.
    if conflict == 'missing_backup_volume':
        spec['system']['layout'] = 'PAR'
    if conflict == 'duplicate_dhw_loss':
        building['zones']['z']['services']['dhw']['unrecovered_storage_and_distribution_kwh'][0] = 1.
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    assert client.post('/api/penb/monthly-building-heating', json=building).status_code == 422


def monthly_parallel_solar_building():
    building = monthly_solar_building()
    spec = building['solar_thermal']['method2']
    spec['system'].update(layout='PAR', backup_volume_l=100., backup_control_factor=.75, tank_loss_w_k=2.,
        storage_ambient=dict(location='OUTSIDE', source_basis=BASIS))
    building['zones']['z']['climate'][6]['temperature_c'] = 55.
    spec['months'][6]['outdoor_temperature_c'] = 55.
    for month in spec['months']:
        month.pop('store_ambient_temperature_c')
        month['services']['dhw']['backup_setpoint_c'] = 50.
    return building


def monthly_solar_with_backup_losses_building(combined=False):
    building = monthly_combined_solar_building() if combined else monthly_solar_building()
    installation = building['solar_thermal']
    installation['backup_auxiliary_basis'] = dict(BASIS, locator='Jmenovitá pomocná elektřina záložních zdrojů')
    installation['backup_thermal_loss_basis'] = dict(BASIS, locator='Jmenovité ztráty mimo účinnost záložních zdrojů')
    for index, month in enumerate(installation['method2']['months']):
        if index == 0:
            month['mean_plane_irradiance_w_m2'] = 0.
        if index == 1:
            month['mean_plane_irradiance_w_m2'] = 650.
        for port in month['services'].values():
            port['nominal_backup_auxiliary_kwh'] = 20.
            port['nominal_backup_losses_kwh'] = 30.
    return building


@pytest.mark.parametrize('combined', [False, True])
def test_monthly_solar_separates_equation_46_electricity_and_equation_48_thermal_losses(combined):
    building = monthly_solar_with_backup_losses_building(combined)
    installation = building['solar_thermal']
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['solar_thermal_audit']
    assert audit['backup_auxiliary_basis'] == installation['backup_auxiliary_basis']
    assert audit['backup_thermal_loss_basis'] == installation['backup_thermal_loss_basis']
    assert audit['method2']['monthly'][0]['services']['dhw']['fraction'] < .8
    if not combined:
        assert audit['method2']['monthly'][1]['services']['dhw']['fraction'] >= .8
    for index, month in enumerate(audit['method2']['monthly']):
        delivery = result['delivered_energy']['monthly'][index]
        for use, port in month['services'].items():
            key = 'dhw_thermal_operands' if use == 'dhw' else 'heating_thermal_operands'
            operands = result['zones']['z'][key]
            fraction = port['fraction']
            loss = 0. if port['inactive'] else (30.*(1.-fraction) if fraction >= .8 else 30.)
            auxiliary = 0. if port['inactive'] else 20.*(1.-fraction)
            assert operands['solar_backup_thermal_loss_kwh'][index] == pytest.approx(loss)
            assert operands['solar_backup_auxiliary_electricity_kwh'][index] == pytest.approx(auxiliary)
            efficiency = .8 if use == 'dhw' else .9
            assert delivery['carrier_kwh_by_service'][use] == pytest.approx(dict(
                gas=(port['backup_output_kwh']+loss)/efficiency,
                electricity=port['solar_auxiliary_kwh']+auxiliary,
                onsite_solar_thermal=port['solar_output_kwh']))
            assert delivery['auxiliary_kwh_by_service'][use] == pytest.approx(
                port['solar_auxiliary_kwh']+auxiliary)


def test_monthly_solar_requires_equation_46_and_48_sources_and_rejects_shared_ownership():
    building = monthly_solar_with_backup_losses_building(combined=True)
    endpoint = '/api/penb/monthly-building-heating'
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    for key, equation in (('backup_auxiliary_basis', 46), ('backup_thermal_loss_basis', 48)):
        missing = deepcopy(building)
        del missing['solar_thermal'][key]
        response = client.post(endpoint, json=missing)
        assert response.status_code == 422
        assert f'podle rovnice {equation}' in response.text
    shared = monthly_shared_solar_building()
    shared['solar_thermal'] = building['solar_thermal']
    response = client.post(endpoint, json=shared)
    assert response.status_code == 422
    assert 'výhradní pomocnou elektřinu společného' in response.text


def monthly_shared_solar_with_backup_losses_building(layout='SER', distributed=False):
    building = monthly_distributed_solar_building(layout) if distributed else monthly_shared_solar_building(layout)
    if distributed:
        del building['zones']['unserved']
        del building['shared_heating_transfer']['unserved']
    source = building['shared_supply']['sources'][0]
    source.update(auxiliary_active_w=0., auxiliary_standby_w=0., available_hours=1.)
    installation = building['solar_thermal']
    installation['backup_auxiliary_basis'] = dict(BASIS, locator='Jedna společná záloha bez další pomocné elektřiny')
    installation['backup_thermal_loss_basis'] = dict(BASIS, locator='Ztráty jediného zdroje mimo jeho účinnost')
    for month in installation['method2']['months']:
        for use, port in month['services'].items():
            port['nominal_backup_auxiliary_kwh'] = 30. if use == 'dhw' else 15.
            port['nominal_backup_losses_kwh'] = 40. if use == 'dhw' else 20.
    return building


@pytest.mark.parametrize('layout, distributed', [('SER', False), ('PAR', True)])
def test_monthly_shared_solar_allocates_eq46_through_eq30_and_counts_eq48_in_output(layout, distributed):
    building = monthly_shared_solar_with_backup_losses_building(layout, distributed)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    shared = result['shared_supply_audit']
    source = shared['sources'][0]
    assert shared['solar_backup_eq46_source_id'] == 'backup'
    assert source['auxiliary_active_w'] == source['auxiliary_standby_w'] == 0.
    assert source['standby_auxiliary_kwh'] == 0.
    eq30 = shared['generation_auxiliary_allocation']
    for index, solar_month in enumerate(result['solar_thermal_audit']['method2']['monthly']):
        method = solar_month['services']
        generated = {use: sum(port[key] for key in ('backup_output_kwh', 'backup_pipe_loss_kwh', 'backup_losses_kwh'))
                     for use, port in method.items()}
        auxiliary = math.fsum(port['backup_auxiliary_kwh'] for port in method.values())
        assert eq30['total_generation_auxiliary_kwh'][index] == pytest.approx(auxiliary)
        for use, key, efficiency in (('heating', 'heating_thermal_operands', .9), ('dhw', 'dhw_thermal_operands', .8)):
            port = method[use]
            assert shared['solar_backup_auxiliary_eq46_kwh_by_service'][use][index] == pytest.approx(port['backup_auxiliary_kwh'])
            assert source['services'][use]['period_flows']['auxiliary_kwh'][index] == pytest.approx(port['backup_auxiliary_kwh'])
            assert source['services'][use]['period_flows']['generator_output_kwh'][index] == pytest.approx(generated[use])
            assert source['services'][use]['period_flows']['carrier_input_kwh'][index] == pytest.approx(generated[use]/efficiency)
            delivered = result['delivered_energy']['monthly'][index]
            expected_auxiliary = auxiliary*generated[use]/math.fsum(generated.values())
            assert delivered['auxiliary_kwh_by_service'][use] == pytest.approx(expected_auxiliary+port['solar_auxiliary_kwh'])
            assert math.fsum(zone[key]['solar_backup_thermal_loss_kwh'][index]
                             for zone in result['zones'].values()) == pytest.approx(port['backup_losses_kwh'])
            assert math.fsum(zone[key]['solar_backup_auxiliary_electricity_kwh'][index]
                             for zone in result['zones'].values()) == pytest.approx(port['backup_auxiliary_kwh'])


def test_monthly_shared_solar_eq46_requires_eq30_and_single_source():
    building = monthly_shared_solar_with_backup_losses_building()
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    missing_allocation = deepcopy(building)
    del missing_allocation['shared_generation_auxiliary_allocation']
    response = client.post(endpoint, json=missing_allocation)
    assert response.status_code == 422
    assert 'rozdělení podle rovnice 30' in response.text
    sources = building['shared_supply']['sources']
    sources.append(dict(sources[0], id='second'))
    response = client.post(endpoint, json=building)
    assert response.status_code == 422
    assert 'platné ID doloženého vlastníka tepelných ztrát' in response.text


def test_monthly_shared_solar_eq48_allows_separately_computed_source_auxiliary():
    building = monthly_shared_solar_with_backup_losses_building()
    installation = building['solar_thermal']
    del installation['backup_auxiliary_basis']
    for month in installation['method2']['months']:
        for port in month['services'].values():
            port['nominal_backup_auxiliary_kwh'] = 0.
    building['shared_supply']['sources'][0].update(auxiliary_active_w=100., auxiliary_standby_w=10.)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    shared = result['shared_supply_audit']
    assert 'solar_backup_eq46_source_id' not in shared
    january = result['solar_thermal_audit']['method2']['monthly'][0]['services']
    runtime = (january['heating']['backup_output_kwh']+january['heating']['backup_losses_kwh'])/3.
    runtime += (january['dhw']['backup_output_kwh']+january['dhw']['backup_losses_kwh'])/4.
    assert shared['generation_auxiliary_allocation']['total_generation_auxiliary_kwh'][0] == pytest.approx(
        runtime*.1+(744.-runtime)*.01)


def monthly_multi_source_solar_eq46_building():
    building = monthly_shared_solar_with_backup_losses_building()
    installation = building['solar_thermal']
    installation['backup_auxiliary_source_id'] = 'backup'
    del installation['backup_thermal_loss_basis']
    for month in installation['method2']['months']:
        for port in month['services'].values():
            port['nominal_backup_losses_kwh'] = 0.
    sources = building['shared_supply']['sources']
    sources.insert(0, dict(sources[0], id='first', available_hours=.15,
        heating_available_kw=.5, dhw_available_kw=.5, auxiliary_active_w=50., auxiliary_standby_w=5.))
    return building


def monthly_multi_source_solar_eq48_building(owner_first=False):
    building = monthly_shared_solar_with_backup_losses_building()
    installation = building['solar_thermal']
    del installation['backup_auxiliary_basis']
    installation['backup_thermal_loss_source_id'] = 'loss-owner'
    for month in installation['method2']['months']:
        for port in month['services'].values():
            port['nominal_backup_auxiliary_kwh'] = 0.
    primary = building['shared_supply']['sources'][0]
    primary.update(heating_available_kw=20., dhw_available_kw=20.)
    owner = dict(primary, id='loss-owner', heating_performance=.7, dhw_performance=.75,
        heating_available_kw=3., dhw_available_kw=4., auxiliary_active_w=50.)
    building['shared_supply']['sources'].insert(0 if owner_first else 1, owner)
    building['shared_source_availability'] = {'loss-owner': dict(source_basis=BASIS,
        available_hours=[30.]*12, heating_available_kw=[2.]*12, dhw_available_kw=[3.]*12)}
    return building


@pytest.mark.parametrize('owner_first', [False, True])
def test_monthly_multi_source_solar_reserves_eq48_for_explicit_owner_before_dispatch(owner_first):
    building = monthly_multi_source_solar_eq48_building(owner_first)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['shared_supply_audit']
    assert audit['solar_backup_eq48_source_id'] == 'loss-owner'
    by_id = {source['id']: source for source in audit['sources']}
    owner, other = by_id['loss-owner'], by_id['backup']
    for index, month in enumerate(result['solar_thermal_audit']['method2']['monthly']):
        reserved_h = math.fsum(month['services'][use]['backup_losses_kwh']/power
                              for use, power in (('heating', 2.), ('dhw', 3.)))
        expected_extra_hours = 30.-reserved_h if owner_first else 0.
        for use, power, efficiency in (('heating', 2., .7), ('dhw', 3., .75)):
            loss = month['services'][use]['backup_losses_kwh']
            flows = owner['services'][use]['period_flows']
            other_flows = other['services'][use]['period_flows']
            assert 'reserved_solar_backup_loss_kwh' not in other_flows
            assert flows['period_available_power_kw'][index] == power
            assert flows['reserved_solar_backup_loss_kwh'][index] == pytest.approx(loss)
            assert flows['reserved_solar_backup_loss_hours'][index] == pytest.approx(loss/power)
            assert audit['solar_backup_thermal_loss_eq48_kwh_by_service'][use][index] == pytest.approx(loss)
            output = loss + (expected_extra_hours*power if use == 'dhw' else 0.)
            assert flows['generator_output_kwh'][index] == pytest.approx(output)
            assert flows['carrier_input_kwh'][index] == pytest.approx(output/efficiency)
            assert flows['generator_output_kwh'][index]+other_flows['generator_output_kwh'][index] == pytest.approx(
                audit['generator_output_required_kwh_by_service'][use][index])
        assert math.fsum(row['period_flows']['active_hours'][index] for row in owner['services'].values()) == pytest.approx(
            reserved_h+expected_extra_hours)


@pytest.mark.parametrize('issue', ['missing_owner', 'unknown_owner', 'zero_power', 'insufficient_time'])
def test_monthly_multi_source_solar_rejects_unproven_eq48_reservation(issue):
    building = monthly_multi_source_solar_eq48_building()
    installation = building['solar_thermal']
    schedule = building['shared_source_availability']['loss-owner']
    if issue == 'missing_owner':
        del installation['backup_thermal_loss_source_id']
    if issue == 'unknown_owner':
        installation['backup_thermal_loss_source_id'] = 'absent'
    if issue == 'zero_power':
        schedule['heating_available_kw'][0] = 0.
    if issue == 'insufficient_time':
        schedule['available_hours'][0] = 10.
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    assert 'rovnice 48' in response.text.lower()


def test_monthly_multi_source_solar_keeps_eq46_and_eq48_with_their_distinct_owners():
    building = monthly_multi_source_solar_eq48_building()
    installation = building['solar_thermal']
    installation.update(backup_auxiliary_source_id='backup', backup_auxiliary_basis=BASIS)
    for month in installation['method2']['months']:
        for port in month['services'].values():
            port['nominal_backup_auxiliary_kwh'] = 20.
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    audit = response.json()['shared_supply_audit']
    assert audit['solar_backup_eq46_source_id'] == 'backup'
    assert audit['solar_backup_eq48_source_id'] == 'loss-owner'
    electrical, thermal = audit['sources']
    for use, electrical_flows in electrical['services'].items():
        electrical_flows = electrical_flows['period_flows']
        thermal_flows = thermal['services'][use]['period_flows']
        assert 'reserved_solar_backup_loss_kwh' not in electrical_flows
        assert electrical_flows['auxiliary_kwh'] == pytest.approx(
            audit['solar_backup_auxiliary_eq46_kwh_by_service'][use])
        assert thermal_flows['reserved_solar_backup_loss_kwh'] == pytest.approx(
            audit['solar_backup_thermal_loss_eq48_kwh_by_service'][use])
        assert thermal_flows['auxiliary_kwh'] == pytest.approx(
            [hours*.05 for hours in thermal_flows['active_hours']])


def test_monthly_shared_solar_eq46_belongs_only_to_explicit_source_among_multiple_sources():
    building = monthly_multi_source_solar_eq46_building()
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['shared_supply_audit']
    assert audit['solar_backup_eq46_source_id'] == 'backup'
    first, owner = audit['sources']
    assert first['id'] == 'first' and owner['id'] == 'backup'
    assert owner['auxiliary_active_w'] == owner['auxiliary_standby_w'] == 0.
    allocation = audit['generation_auxiliary_allocation']
    for index, month in enumerate(result['solar_thermal_audit']['method2']['monthly']):
        flows = [service['period_flows'] for service in first['services'].values()]
        runtime = math.fsum(flow['active_hours'][index] for flow in flows)
        expected_native = runtime*.05+(.15*solar.HOURS[index]-runtime)*.005
        assert math.fsum(flow['auxiliary_kwh'][index] for flow in flows) == pytest.approx(expected_native)
        expected_eq46 = math.fsum(port['backup_auxiliary_kwh'] for port in month['services'].values())
        for use, port in month['services'].items():
            assert owner['services'][use]['period_flows']['auxiliary_kwh'][index] == pytest.approx(
                port['backup_auxiliary_kwh'])
        assert allocation['total_generation_auxiliary_kwh'][index] == pytest.approx(expected_native+expected_eq46)
        delivery = result['delivered_energy']['monthly'][index]
        assert math.fsum(delivery['auxiliary_kwh_by_service'].values()) == pytest.approx(
            expected_native+expected_eq46+math.fsum(port['solar_auxiliary_kwh'] for port in month['services'].values()))


@pytest.mark.parametrize('issue', ['missing_owner', 'unknown_owner', 'duplicate_auxiliary', 'no_output'])
def test_monthly_multi_source_solar_rejects_unproven_eq46_ownership(issue):
    building = monthly_multi_source_solar_eq46_building()
    installation = building['solar_thermal']
    sources = building['shared_supply']['sources']
    if issue == 'missing_owner':
        del installation['backup_auxiliary_source_id']
    if issue == 'unknown_owner':
        installation['backup_auxiliary_source_id'] = 'absent'
    if issue == 'duplicate_auxiliary':
        sources[1]['auxiliary_active_w'] = 1.
    if issue == 'no_output':
        sources[1]['available_hours'] = 0.
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    if issue == 'no_output':
        assert 'současný tepelný výstup zálohy' in response.text


def monthly_recovered_solar_building(layout='SER'):
    building = monthly_parallel_solar_building() if layout == 'PAR' else monthly_solar_building()
    installation = building['solar_thermal']
    spec = installation['method2']
    spec['system'].update(tank_loss_w_k=2., backup_pipe_loss_factor=.1, recoverable_loss_fraction=.5,
        storage_ambient=dict(location='HS', heated_room_temperature_c=20., source_basis=BASIS))
    installation['backup_pipe_loss_basis'] = dict(BASIS, locator='Potrubí od zálohy k solárnímu uzlu')
    installation['recoverable_heat_basis'] = dict(BASIS, locator='Zásobník a potrubí v doložené zóně z')
    building['zones']['z']['climate'][6]['temperature_c'] = 25.
    spec['months'][6]['outdoor_temperature_c'] = 25.
    for index, month in enumerate(spec['months']):
        month.pop('store_ambient_temperature_c', None)
        month['heating_distribution_heat_kwh'] = 0. if index == 6 else 1000.
        month['services']['dhw']['low_temperature_c'] = 30.
    return building


def monthly_combined_recovered_solar_building(layout='SER'):
    building = monthly_combined_solar_building(layout)
    installation = building['solar_thermal']
    spec = installation['method2']
    spec['system'].update(tank_loss_w_k=2., backup_pipe_loss_factor=.1, recoverable_loss_fraction=.5,
        storage_ambient=dict(location='HS', heated_room_temperature_c=20., source_basis=BASIS))
    installation['backup_pipe_loss_basis'] = dict(BASIS, locator='Potrubí od zálohy k solárnímu uzlu')
    installation['recoverable_heat_basis'] = dict(BASIS, locator='Společné ztráty v doložené zóně z')
    for month in spec['months']:
        month.pop('store_ambient_temperature_c', None)
        total = month['heating_distribution_heat_kwh']+1000.
        for service in month['services'].values():
            service['allocation_fraction'] = service['required_distribution_heat_kwh']/total
            service['low_temperature_c'] = 30.
    return building


def monthly_multizone_solar_building(adjacent_vacancy=False):
    building = monthly_combined_recovered_solar_building()
    owner = building['zones']['z']
    adjacent = deepcopy(owner)
    adjacent.update(name='Druhá zóna s vlastní TV', heating_setpoint_c=24.)
    adjacent['services']['heating']['auxiliary_electricity_kwh'] = [2.]*12
    building['zones']['adjacent'] = adjacent
    building['partitions'] = [dict(zone_a='z', zone_b='adjacent', conductance_w_k=50., source_basis=BASIS)]
    building['dhw_loss_recovery_by_owner'] = {'adjacent': dict(source_basis=BASIS,
        gross_storage_and_distribution_loss_kwh=[10.]*12, recoverable_fraction_by_receiving_zone={'adjacent': .25})}
    if adjacent_vacancy:
        adjacent['unoccupied_months'] = [dict(adjacent['operation'][0], fraction=.5, heating_setpoint_c=18.,
            source_basis=BASIS, system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
        building['temperature_boundary'] = 'documented_joint_occupancy_calendar'
        building['occupancy_calendar'] = [dict(month=1, source_basis=BASIS, states=[
            dict(fraction=.5, unoccupied_zones=[]), dict(fraction=.5, unoccupied_zones=['adjacent'])])]
    for index, month in enumerate(building['solar_thermal']['method2']['months']):
        adjacent_temperature = 21. if adjacent_vacancy and index == 0 else 24.
        losses_w = 100.*(20.-month['outdoor_temperature_c'])+100.+50.*(20.-adjacent_temperature)
        heat = max(0., losses_w*solar.HOURS[index]/1000.)/.8/.9
        month['heating_distribution_heat_kwh'] = heat
        month['services']['heating']['required_distribution_heat_kwh'] = heat
        for port in month['services'].values():
            port['allocation_fraction'] = port['required_distribution_heat_kwh']/(heat+1000.)
    return building


def monthly_shared_solar_building(layout='SER'):
    building = monthly_combined_solar_building(layout)
    heating = building['zones']['z']['services']['heating']
    water = building['zones']['z']['services']['dhw']['supply']
    heating['efficiency'] = water['efficiency'] = 1.
    building['shared_heating_transfer'] = building.pop('independent_heating_transfer')
    building['shared_standby_owner_zone'] = 'z'
    building['shared_supply'] = dict(method='declared_performance_shared_time_budget', source_basis=BASIS,
        service_priority='dhw_first', sources=[dict(id='backup', kind='boiler', carrier='gas',
            source_basis=BASIS, performance_basis='net_calorific_value',
            heating_performance=.9, dhw_performance=.8, heating_available_kw=3., dhw_available_kw=4.,
            available_hours=.85, auxiliary_active_w=100., auxiliary_standby_w=10., standby_heating_fraction=.5)])
    building['shared_generation_auxiliary_allocation'] = dict(source_basis=BASIS,
        active_services_by_month=['heating_and_dhw']*12)
    return building


def monthly_distributed_solar_building(layout='SER'):
    building = monthly_shared_solar_building(layout)
    zone = building['zones']['z']
    adjacent = deepcopy(zone)
    adjacent['services']['dhw']['drawn_l'] = [value/2. for value in adjacent['services']['dhw']['drawn_l']]
    building['zones'].update(adjacent=adjacent, unserved=deepcopy(zone))
    transfers = building['shared_heating_transfer']
    transfers.update(adjacent=deepcopy(transfers['z']), unserved=deepcopy(transfers['z']))
    backup = building['shared_supply']['sources'][0]
    backup.update(heating_available_kw=20., dhw_available_kw=15.)
    installation = building['solar_thermal']
    installation.update(served_zone_ids=['z', 'adjacent'], zonal_distribution_basis=BASIS,
                        backup_pipe_loss_basis=BASIS)
    installation['method2']['system']['backup_pipe_loss_factor'] = .1
    for month in installation['method2']['months']:
        heat = 2.*month['heating_distribution_heat_kwh']
        month['heating_distribution_heat_kwh'] = heat
        month['services']['heating']['required_distribution_heat_kwh'] = heat
        month['services']['dhw']['required_distribution_heat_kwh'] = 1500.
    return building


def monthly_distributed_recovered_solar_building(layout='SER'):
    building = monthly_distributed_solar_building(layout)
    building['zones']['adjacent']['heating_setpoint_c'] = 24.
    installation = building['solar_thermal']
    installation['recoverable_heat_basis'] = dict(BASIS, locator='Fyzický zásobník a vratný tok v zóně z')
    spec = installation['method2']
    spec['system'].update(tank_loss_w_k=2., recoverable_loss_fraction=.5,
        storage_ambient=dict(location='HS', heated_room_temperature_c=20., source_basis=BASIS))
    for zone in building['zones'].values():
        zone['climate'][6]['temperature_c'] = 25.
    spec['months'][6]['outdoor_temperature_c'] = 25.
    for index, month in enumerate(spec['months']):
        month.pop('store_ambient_temperature_c', None)
        outdoor = month['outdoor_temperature_c']
        useful = math.fsum(max(0., (100.*(setpoint-outdoor)+10.*(setpoint-10.))*solar.HOURS[index]/1000.)
                           for setpoint in (20., 24.))
        heat = useful/.8/.9
        month['heating_distribution_heat_kwh'] = heat
        month['services']['heating']['required_distribution_heat_kwh'] = heat
        for service in month['services'].values():
            service['low_temperature_c'] = 30.
    return building


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_monthly_distributed_solar_recovery_uses_connected_heating_and_only_one_receiving_zone(layout):
    building = monthly_distributed_recovered_solar_building(layout)
    baseline = deepcopy(building)
    baseline['solar_thermal']['method2']['system']['recoverable_loss_fraction'] = 0.
    endpoint = '/api/penb/monthly-building-heating'
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    before = client.post(endpoint, json=baseline)
    assert before.status_code == 200, before.text
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['solar_thermal_audit']
    zones = result['zones']
    previous_zones = before.json()['zones']
    assert audit['recovery_iteration']['maximum_residual_kwh'] <= 1e-9
    assert audit['initial_heating_need_kwh_by_zone'].keys() == {'z', 'adjacent'}
    assert audit['recalculated_heating_need_kwh_by_zone'].keys() == {'z', 'adjacent'}
    for zid in ('adjacent', 'unserved'):
        assert zones[zid]['monthly'] == previous_zones[zid]['monthly']
        assert 'solar_recoverable_heat_kwh' not in zones[zid].get('heating_thermal_operands', {})
        assert 'solar_recoverable_heat_kwh' not in zones[zid]['dhw_thermal_operands']
    for index, method_month in enumerate(audit['method2']['monthly']):
        assert audit['recalculated_heating_need_kwh'][index] == pytest.approx(
            math.fsum(zones[zid]['monthly'][index]['heating_need_kwh'] for zid in ('z', 'adjacent')))
        assert audit['method2']['input']['months'][index]['heating_distribution_heat_kwh'] == pytest.approx(
            math.fsum(zones[zid]['heating_thermal_operands']['generator_output_required_kwh'][index]
                      for zid in ('z', 'adjacent')))
        for use, key in (('heating', 'heating_thermal_operands'), ('dhw', 'dhw_thermal_operands')):
            recoverable = method_month['services'][use]['recoverable_heat_kwh']
            assert zones['z'][key]['solar_recoverable_heat_kwh'][index] == pytest.approx(recoverable)
        assert zones['z']['monthly'][index]['recoverable_solar_system_gain_kwh'] == pytest.approx(
            math.fsum(port['recoverable_heat_kwh'] for port in method_month['services'].values()), abs=1e-9)
    # The connected distribution still calls for heat in July although the
    # tank's room has no own heating need, and only that room receives the heat.
    assert zones['z']['monthly'][6]['heating_need_kwh'] == 0.
    assert zones['adjacent']['monthly'][6]['heating_need_kwh'] > 0.
    assert zones['z']['monthly'][6]['recoverable_solar_system_gain_kwh'] > 0.


def test_monthly_distributed_recovery_requires_connected_heating_and_matching_aggregate_need():
    building = monthly_distributed_recovered_solar_building()
    endpoint = '/api/penb/monthly-building-heating'
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    mismatched = deepcopy(building)
    january = mismatched['solar_thermal']['method2']['months'][0]
    january['heating_distribution_heat_kwh'] += 1.
    january['services']['heating']['required_distribution_heat_kwh'] += 1.
    response = client.post(endpoint, json=mismatched)
    assert response.status_code == 422
    assert 'Solární potřeba na vstupu rozvodu vytápění v měsíci 1' in response.text
    for month in building['solar_thermal']['method2']['months']:
        del month['services']['heating']
    response = client.post(endpoint, json=building)
    assert response.status_code == 422
    assert 'doložené připojené otopné okruhy' in response.text


def monthly_distributed_dhw_recovered_solar_building(layout='SER', include_owner=False):
    building = monthly_distributed_recovered_solar_building(layout)
    installation = building['solar_thermal']
    installation['recovery_heating_zone_ids'] = ['z', 'adjacent'] if include_owner else ['adjacent']
    installation['recovery_heating_basis'] = dict(BASIS, locator='Otopné okruhy doložené pro podmínku rovnice 43')
    for index, month in enumerate(installation['method2']['months']):
        del month['services']['heating']
        if not include_owner:
            outdoor = month['outdoor_temperature_c']
            heat = max(0., (100.*(24.-outdoor)+140.)*solar.HOURS[index]/1000.)
            month['heating_distribution_heat_kwh'] = heat/.8/.9
    return building


@pytest.mark.parametrize('layout, include_owner', [('SER', False), ('PAR', True)])
def test_monthly_distributed_dhw_uses_documented_recovery_circuits(layout, include_owner):
    body = monthly_distributed_dhw_recovered_solar_building(layout, include_owner)
    installation = body['solar_thermal']
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    response = client.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['solar_thermal_audit']
    trigger_zones = installation['recovery_heating_zone_ids']
    assert audit['recovery_heating_zone_ids'] == trigger_zones
    assert audit['recovery_heating_basis'] == installation['recovery_heating_basis']
    assert audit['method2_source_input'] == solar.Request.model_validate(installation['method2']).model_dump(mode='json')
    assert set(audit['recalculated_heating_need_kwh_by_zone']) == set(trigger_zones)
    transfer = result['shared_supply_audit']['heating_transfer_by_zone']
    owner = result['zones']['z']
    for index, month in enumerate(audit['method2']['monthly']):
        thermal = owner['monthly'][index]
        recovery = month['services']['dhw']['recoverable_heat_kwh']
        assert thermal['recoverable_solar_system_gain_kwh'] == pytest.approx(recovery)
        assert audit['method2']['input']['months'][index]['heating_distribution_heat_kwh'] == pytest.approx(
            math.fsum(transfer[zid]['generator_output_required_kwh'][index] for zid in trigger_zones))
        assert 'recoverable_solar_system_gain_kwh' not in result['zones']['adjacent']['monthly'][index]
        assert 'onsite_solar_thermal' not in result['delivered_energy']['monthly'][index]['carrier_kwh_by_service']['heating']
    assert owner['monthly'][6]['heating_need_kwh'] == 0.
    assert owner['monthly'][6]['recoverable_solar_system_gain_kwh'] > 0.
    installation['method2']['months'][0]['heating_distribution_heat_kwh'] += 1.
    rejected = client.post(endpoint, json=body)
    assert rejected.status_code == 422
    assert 'Vstup otopných okruhů pro rovnici 43 v měsíci 1' in rejected.text


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_monthly_distributed_solar_uses_one_system_and_preserves_unserved_zone(layout):
    body = monthly_distributed_solar_building(layout)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['solar_thermal_audit']
    assert audit['served_zone_ids'] == ['z', 'adjacent']
    assert audit['zonal_distribution_basis'] == BASIS
    generation = result['shared_supply_audit']
    demands = generation['generator_output_required_kwh_by_zone_and_service']
    for index, method_month in enumerate(audit['method2']['monthly']):
        zone_books = {zid: zone['delivered_energy']['monthly'][index] for zid, zone in result['zones'].items()}
        for use, operands_key, demand_key, owner_fraction in (
                ('dhw', 'dhw_thermal_operands', 'generator_need_kwh', 2./3.),
                ('heating', 'heating_thermal_operands', 'generator_output_required_kwh', .5)):
            port = method_month['services'][use]
            shares = (('z', owner_fraction), ('adjacent', 1.-owner_fraction))
            for zid, fraction in shares:
                operands = result['zones'][zid][operands_key]
                assert operands['solar_output_kwh'][index] == pytest.approx(port['solar_output_kwh']*fraction)
                assert operands['solar_auxiliary_electricity_kwh'][index] == pytest.approx(
                    port['solar_auxiliary_kwh']*fraction)
                assert demands[use][zid][index] == pytest.approx(
                    (port['backup_output_kwh']+port['backup_pipe_loss_kwh'])*fraction)
                assert operands[demand_key][index] + operands.get(
                    'solar_backup_store_exchange_kwh', [0.]*12)[index] == pytest.approx(
                        operands['solar_output_kwh'][index]+demands[use][zid][index]
                        -operands['solar_backup_pipe_loss_kwh'][index])
            assert 'onsite_solar_thermal' not in zone_books['unserved']['carrier_kwh_by_service'][use]
            assert result['delivered_energy']['monthly'][index]['carrier_kwh_by_service'][use][
                'onsite_solar_thermal'] == pytest.approx(port['solar_output_kwh'])
            assert generation['generator_output_required_kwh_by_service'][use][index] == pytest.approx(
                math.fsum(series[index] for series in demands[use].values()))
        assert sum(result['delivered_energy']['monthly'][index]['auxiliary_kwh_by_service'].values()) == pytest.approx(
            generation['generation_auxiliary_allocation']['total_generation_auxiliary_kwh'][index]+5.)


@pytest.mark.parametrize('issue', ['missing_basis', 'duplicate_zone', 'mismatched_demand', 'missing_recovery_basis'])
def test_monthly_distributed_solar_rejects_ambiguous_distribution(issue):
    body = monthly_distributed_solar_building()
    installation = body['solar_thermal']
    if issue == 'missing_basis':
        del installation['zonal_distribution_basis']
    if issue == 'duplicate_zone':
        installation['served_zone_ids'].append('z')
    if issue == 'mismatched_demand':
        installation['method2']['months'][0]['services']['dhw']['required_distribution_heat_kwh'] += 1.
    if issue == 'missing_recovery_basis':
        installation['method2']['system']['recoverable_loss_fraction'] = .1
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    assert client.post('/api/penb/monthly-building-heating', json=body).status_code == 422


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_monthly_shared_solar_dispatches_residual_heat_and_excludes_solar_pump_from_equation_30(layout):
    building = monthly_shared_solar_building(layout)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    baseline = {key: value for key, value in building.items() if key != 'solar_thermal'}
    rejected = client.post(endpoint, json=baseline)
    assert rejected.status_code == 422, rejected.text
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    zone = result['zones']['z']
    shared = result['shared_supply_audit']
    assert shared['solar_backup_owner_zone'] == 'z'
    assert result['solar_thermal_audit']['shared_backup']
    source = shared['sources'][0]
    assert source['id'] == 'backup'
    eq30 = shared['generation_auxiliary_allocation']
    for index, month in enumerate(result['delivered_energy']['monthly']):
        heating = zone['heating_thermal_operands']['backup_generator_need_kwh'][index]
        water = zone['dhw_thermal_operands']['backup_generator_need_kwh'][index]
        runtime = heating/3.+water/4.
        budget = .85*solar.HOURS[index]
        assert runtime <= budget
        auxiliary = .1*runtime+.01*(budget-runtime)
        assert eq30['total_generation_auxiliary_kwh'][index] == pytest.approx(auxiliary)
        assert sum(month['auxiliary_kwh_by_service'].values()) == pytest.approx(auxiliary+5.)
        for use, key, demand, efficiency, power in (
                ('heating', 'heating_thermal_operands', heating, .9, 3.),
                ('dhw', 'dhw_thermal_operands', water, .8, 4.)):
            assert shared['generator_output_required_kwh_by_service'][use][index] == pytest.approx(demand)
            assert shared['generator_output_required_kwh_by_zone_and_service'][use]['z'][index] == pytest.approx(demand)
            flows = source['services'][use]['period_flows']
            assert flows['generator_output_kwh'][index] == pytest.approx(demand)
            assert flows['active_hours'][index] == pytest.approx(demand/power)
            expected_auxiliary = auxiliary*demand/(heating+water)
            assert eq30['allocated_kwh_by_service'][use][index] == pytest.approx(expected_auxiliary)
            operands = zone[key]
            assert month['carrier_kwh_by_service'][use] == pytest.approx(dict(
                gas=demand/efficiency, onsite_solar_thermal=operands['solar_output_kwh'][index],
                electricity=expected_auxiliary+operands['solar_auxiliary_electricity_kwh'][index]))
    shared_time = source['services']['heating']['period_flows']['active_hours'][0]+source['services']['dhw']['period_flows']['active_hours'][0]
    assert shared_time < source['period_available_hours'][0]


def monthly_shared_recovered_solar_building(layout='SER'):
    building = monthly_shared_solar_building(layout)
    building['solar_thermal'] = monthly_combined_recovered_solar_building(layout)['solar_thermal']
    building['shared_supply']['sources'][0]['available_hours'] = .98
    return building


def monthly_heating_only_solar_building(layout='SER', shared=False, recovery=True, dhw_enabled=True):
    if shared:
        building = (monthly_shared_recovered_solar_building(layout) if recovery else monthly_shared_solar_building(layout))
    else:
        building = (monthly_combined_recovered_solar_building(layout) if recovery else monthly_combined_solar_building(layout))
    if not dhw_enabled:
        building['zones']['z']['services']['dhw'] = None
        if shared:
            building['shared_generation_auxiliary_allocation']['active_services_by_month'] = ['heating']*12
    for month in building['solar_thermal']['method2']['months']:
        del month['services']['dhw']
        port = month['services']['heating']
        if 'allocation_fraction' in port:
            port['allocation_fraction'] = float(port['required_distribution_heat_kwh'] > 0.)
    return building


@pytest.mark.parametrize('layout, shared, recovery, dhw_enabled', [
    ('SER', False, False, False), ('PAR', False, True, True),
    ('SER', True, True, False), ('PAR', True, True, True),
])
def test_monthly_heating_only_solar_keeps_hot_water_outside_solar_ports(layout, shared, recovery, dhw_enabled):
    body = monthly_heating_only_solar_building(layout, shared, recovery, dhw_enabled)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['solar_thermal_audit']
    zone = result['zones']['z']
    assert bool(audit.get('shared_backup')) is shared
    assert ('recovery_iteration' in audit) is recovery
    if recovery:
        assert audit['recovery_iteration']['maximum_residual_kwh'] <= 1e-9
    for index, method_month in enumerate(audit['method2']['monthly']):
        assert set(method_month['services']) == {'heating'}
        port = method_month['services']['heating']
        delivery = result['delivered_energy']['monthly'][index]
        ledger = delivery['carrier_kwh_by_service']
        assert ledger['heating']['onsite_solar_thermal'] == pytest.approx(port['solar_output_kwh'])
        assert ledger['heating']['gas'] == pytest.approx((port['backup_output_kwh']+port['backup_pipe_loss_kwh'])/.9)
        assert 'onsite_solar_thermal' not in ledger['dhw']
        assert ledger['dhw'].get('gas', 0.) == pytest.approx(1250. if dhw_enabled else 0.)
        if dhw_enabled:
            assert 'solar_output_kwh' not in zone['dhw_thermal_operands']
        if recovery:
            assert zone['monthly'][index]['recoverable_solar_system_gain_kwh'] == pytest.approx(
                port['recoverable_heat_kwh'], abs=1e-9)


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_monthly_shared_solar_recovery_iterates_on_the_same_distribution_used_for_dispatch(layout):
    building = monthly_shared_recovered_solar_building(layout)
    baseline = deepcopy(building)
    baseline['solar_thermal']['method2']['system']['recoverable_loss_fraction'] = 0.
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    original = client.post(endpoint, json=baseline)
    assert original.status_code == 200, original.text
    original_zone = original.json()['zones']['z']
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    solar_audit = result['solar_thermal_audit']
    shared = result['shared_supply_audit']
    zone = result['zones']['z']
    transfer = shared['heating_transfer_by_zone']['z']
    assert solar_audit['shared_backup']
    assert solar_audit['recovery_iteration']['maximum_residual_kwh'] <= 1e-9
    assert 'solar_output_kwh' not in transfer
    for index, month in enumerate(result['delivered_energy']['monthly']):
        thermal = zone['monthly'][index]
        heat = thermal['heating_need_kwh']
        assert transfer['generator_output_required_kwh'][index] == pytest.approx(heat/.8/.9)
        effective = solar_audit['method2']['input']['months'][index]
        assert effective['heating_distribution_heat_kwh'] == transfer['generator_output_required_kwh'][index]
        old_heating = original_zone['monthly'][index]['heating_need_kwh']
        if index != 6:
            assert thermal['recoverable_solar_system_gain_kwh'] > 0.
            assert heat < old_heating
        else:
            assert thermal['recoverable_solar_system_gain_kwh'] == heat == 0.
        demands = {use: shared['generator_output_required_kwh_by_service'][use][index]
                   for use in ('heating', 'dhw')}
        runtime = demands['heating']/3.+demands['dhw']/4.
        budget = .98*solar.HOURS[index]
        auxiliary = .1*runtime+.01*(budget-runtime)
        assert runtime < budget
        assert shared['generation_auxiliary_allocation']['total_generation_auxiliary_kwh'][index] == pytest.approx(auxiliary)
        assert math.fsum(month['auxiliary_kwh_by_service'].values()) == pytest.approx(auxiliary+5.)
        for use, operands, efficiency in (('heating', 'heating_thermal_operands', .9), ('dhw', 'dhw_thermal_operands', .8)):
            ports = zone[operands]
            assert demands[use] == ports['backup_generator_need_kwh'][index]
            expected_auxiliary = auxiliary*demands[use]/math.fsum(demands.values())
            assert month['carrier_kwh_by_service'][use] == pytest.approx(dict(
                gas=demands[use]/efficiency, onsite_solar_thermal=ports['solar_output_kwh'][index],
                electricity=expected_auxiliary+ports['solar_auxiliary_electricity_kwh'][index]))


def test_monthly_shared_solar_recovery_rejects_source_heating_need_from_a_different_distribution():
    building = monthly_shared_recovered_solar_building()
    building['shared_heating_transfer']['z']['distribution_efficiency'] = .95
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    assert 'Solární potřeba na vstupu rozvodu vytápění v měsíci 1' in response.text


@pytest.mark.parametrize('adjacent_vacancy', [False, True])
def test_monthly_solar_recovery_and_carriers_belong_to_the_owner_in_a_multizone_building(adjacent_vacancy):
    building = monthly_multizone_solar_building(adjacent_vacancy)
    endpoint = '/api/penb/monthly-building-heating'
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    baseline = {key: value for key, value in building.items() if key != 'solar_thermal'}
    original = client.post(endpoint, json=baseline)
    assert original.status_code == 200, original.text
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    previous = original.json()
    assert result['solar_thermal_audit']['zone_id'] == 'z'
    adjacent = result['zones']['adjacent']
    assert adjacent == previous['zones']['adjacent']
    assert adjacent['dhw_thermal_operands']['gross_loss_kwh'] == [10.]*12
    owner = result['zones']['z']
    assert owner['monthly'][0]['recoverable_solar_system_gain_kwh'] > 0.
    assert owner['monthly'][6]['recoverable_solar_system_gain_kwh'] == 0.
    assert owner['monthly'][6]['heating_need_kwh'] == 0.
    assert adjacent['monthly'][6]['heating_need_kwh'] > 0.
    if adjacent_vacancy:
        owner_states = owner['monthly'][0]['occupancy_states']
        adjacent_states = adjacent['monthly'][0]['occupancy_states']
        assert [state['unoccupied'] for state in owner_states] == [False, False]
        assert [state['unoccupied'] for state in adjacent_states] == [False, True]
        assert [state['balance']['interzone_transmission_kwh'] for state in owner_states] == pytest.approx(
            [-state['balance']['interzone_transmission_kwh'] for state in adjacent_states])
    for index, month in enumerate(result['delivered_energy']['monthly']):
        owner_delivery = owner['delivered_energy']['monthly'][index]['carrier_kwh_by_service']
        adjacent_delivery = adjacent['delivered_energy']['monthly'][index]['carrier_kwh_by_service']
        for use in ('heating', 'dhw'):
            assert month['carrier_kwh_by_service'][use]['onsite_solar_thermal'] == (
                owner_delivery[use]['onsite_solar_thermal'])
            assert 'onsite_solar_thermal' not in adjacent_delivery[use]
        assert owner['monthly'][index]['interzone_transmission_kwh'] == pytest.approx(
            -adjacent['monthly'][index]['interzone_transmission_kwh'])

    duplicate = deepcopy(building)
    duplicate['dhw_loss_recovery_by_owner']['z'] = duplicate['dhw_loss_recovery_by_owner']['adjacent']
    assert client.post(endpoint, json=duplicate).status_code == 422
    missing = deepcopy(building)
    missing['zones']['adjacent']['services'] = None
    assert client.post(endpoint, json=missing).status_code == 422


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_monthly_combined_solar_recovery_converges_without_changing_source_inputs(layout):
    building = monthly_combined_recovered_solar_building(layout)
    original = solar.Request.model_validate(building['solar_thermal']['method2']).model_dump(mode='json')
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    audit = result['solar_thermal_audit']
    assert audit['method2_source_input'] == original
    iteration = audit['recovery_iteration']
    assert iteration['iterations'] > 1
    zone = result['zones']['z']
    residuals = []
    for index, (thermal, method_month, effective) in enumerate(zip(
            zone['monthly'], audit['method2']['monthly'], audit['method2']['input']['months'], strict=True)):
        targets = []
        heating_need = zone['heating_thermal_operands']['generator_output_required_kwh'][index]
        assert effective['heating_distribution_heat_kwh'] == heating_need
        assert effective['services']['heating']['required_distribution_heat_kwh'] == heating_need
        for use, key, efficiency in (('heating', 'heating_thermal_operands', .9),
                                     ('dhw', 'dhw_thermal_operands', .8)):
            operand = zone[key]
            selected = effective['services'][use]
            port = method_month['services'][use]
            assert selected['allocation_fraction'] == pytest.approx(
                selected['required_distribution_heat_kwh']/(heating_need+1000.))
            recovery = .5*math.fsum(port[field] for field in (
                'solar_store_loss_kwh', 'backup_store_loss_kwh', 'backup_pipe_loss_kwh')) if index != 6 else 0.
            assert operand['solar_recoverable_heat_kwh'][index] == pytest.approx(recovery)
            targets.append(recovery)
            delivered = result['delivered_energy']['monthly'][index]['carrier_kwh_by_service'][use]
            assert delivered['gas'] == pytest.approx((port['backup_output_kwh']+port['backup_pipe_loss_kwh'])/efficiency)
        gains = thermal['recoverable_solar_system_gain_kwh']
        residuals.append(abs(gains-math.fsum(targets)))
        assert thermal['internal_kwh'] == pytest.approx(gains)
        if index != 6:
            assert 0. < thermal['heating_need_kwh'] < audit['initial_heating_need_kwh'][index]
            assert effective['heating_distribution_heat_kwh'] < original['months'][index]['heating_distribution_heat_kwh']
        else:
            assert gains == heating_need == 0.
    assert max(residuals) == pytest.approx(iteration['maximum_residual_kwh'], abs=1e-12)
    assert max(residuals) <= iteration['tolerance_kwh'] == 1e-9


@pytest.mark.parametrize('boundary', ['stale_source_heating_need', 'inconsistent_heating_switch'])
def test_monthly_combined_solar_recovery_rejects_unclosed_inputs(boundary):
    building = monthly_combined_recovered_solar_building()
    january = building['solar_thermal']['method2']['months'][0]
    if boundary == 'stale_source_heating_need':
        heat = january['heating_distribution_heat_kwh']+1.
        expected = 'Solární potřeba na vstupu rozvodu vytápění v měsíci 1'
    else:
        january['outdoor_temperature_c'] = 20.99
        building['zones']['z']['climate'][0]['temperature_c'] = 20.99
        heat = .744/.8/.9
        expected = 'podle rovnice 43 neuzavřela bilanci v měsíci 1'
    january['heating_distribution_heat_kwh'] = heat
    january['services']['heating']['required_distribution_heat_kwh'] = heat
    for port in january['services'].values():
        port['allocation_fraction'] = port['required_distribution_heat_kwh']/(heat+1000.)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    assert expected in response.text


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_monthly_solar_dhw_recovers_losses_in_zonal_heating_and_keeps_gross_backup_delivery(layout):
    building = monthly_recovered_solar_building(layout)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    without_recovery = deepcopy(building)
    without_recovery['solar_thermal']['method2']['system']['recoverable_loss_fraction'] = 0.
    baseline = client.post(endpoint, json=without_recovery)
    assert baseline.status_code == 200, baseline.text
    baseline = baseline.json()
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    zone = result['zones']['z']
    audit = result['solar_thermal_audit']
    assert audit['recoverable_heat_basis'] == building['solar_thermal']['recoverable_heat_basis']
    assert audit['initial_heating_need_kwh'] == [row['heating_need_kwh'] for row in baseline['zones']['z']['monthly']]
    assert audit['recalculated_heating_need_kwh'] == [row['heating_need_kwh'] for row in zone['monthly']]
    for index, month in enumerate(audit['method2']['monthly']):
        water = month['services']['dhw']
        expected = 0. if index == 6 else .5*math.fsum(
            water[key] for key in ('solar_store_loss_kwh', 'backup_store_loss_kwh', 'backup_pipe_loss_kwh'))
        assert zone['dhw_thermal_operands']['solar_recoverable_heat_kwh'][index] == pytest.approx(expected)
        thermal = zone['monthly'][index]
        assert thermal['recoverable_solar_system_gain_kwh'] == pytest.approx(expected)
        assert thermal['internal_kwh'] == pytest.approx(expected)
        old = baseline['delivered_energy']['monthly'][index]['carrier_kwh_by_service']
        new = result['delivered_energy']['monthly'][index]['carrier_kwh_by_service']
        assert new['dhw'] == old['dhw']
        if index == 6:
            assert thermal['heating_need_kwh'] == 0.
        else:
            assert expected > 0.
            assert 0. < new['heating']['gas'] < old['heating']['gas']


@pytest.mark.parametrize('conflict', ['missing_basis', 'wrong_month', 'recovery_switches_off_heating'])
def test_monthly_solar_dhw_recovery_rejects_unsupported_heating_conditions(conflict):
    building = monthly_recovered_solar_building()
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    installation = building['solar_thermal']
    january = installation['method2']['months'][0]
    if conflict == 'missing_basis':
        del installation['recoverable_heat_basis']
    if conflict == 'wrong_month':
        january['heating_distribution_heat_kwh'] = 0.
    if conflict == 'recovery_switches_off_heating':
        january['outdoor_temperature_c'] = 20.99
        building['zones']['z']['climate'][0]['temperature_c'] = 20.99
        probe = deepcopy(building)
        probe['solar_thermal']['method2']['system']['recoverable_loss_fraction'] = 0.
        baseline = client.post('/api/penb/monthly-building-heating', json=probe)
        assert baseline.status_code == 200, baseline.text
        assert baseline.json()['zones']['z']['monthly'][0]['heating_need_kwh'] == pytest.approx(.744)
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    assert ('podle rovnice 43' if conflict == 'missing_basis'
            else 'podle rovnice 43 v měsíci 1') in response.text


def test_monthly_combined_solar_counts_upstream_backup_pipe_loss_once_for_both_services():
    building = monthly_combined_solar_building('PAR')
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/monthly-building-heating'
    baseline = client.post(endpoint, json=building)
    assert baseline.status_code == 200, baseline.text
    baseline = baseline.json()

    installation = building['solar_thermal']
    installation['method2']['system']['backup_pipe_loss_factor'] = .10
    rejected = client.post(endpoint, json=building)
    assert rejected.status_code == 422
    assert 'podle rovnice 42' in rejected.text
    basis = dict(BASIS, locator='Samostatné potrubí od záložního zdroje k solárnímu uzlu')
    installation['backup_pipe_loss_basis'] = basis
    response = client.post(endpoint, json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['solar_thermal_audit']['backup_pipe_loss_basis'] == basis
    for service, operand, efficiency in (
            ('heating', 'heating_thermal_operands', .9), ('dhw', 'dhw_thermal_operands', .8)):
        old_zone = baseline['zones']['z'][operand]
        new_zone = result['zones']['z'][operand]
        assert new_zone['solar_output_kwh'] == old_zone['solar_output_kwh']
        assert new_zone['solar_backup_store_exchange_kwh'] == old_zone['solar_backup_store_exchange_kwh']
        assert new_zone['solar_auxiliary_electricity_kwh'] == old_zone['solar_auxiliary_electricity_kwh']
        for index, original in enumerate(old_zone['backup_generator_need_kwh']):
            pipe = .10*original
            assert new_zone['solar_backup_pipe_loss_kwh'][index] == pytest.approx(pipe)
            assert new_zone['backup_generator_need_kwh'][index] == pytest.approx(original+pipe)
            old_carrier = baseline['delivered_energy']['monthly'][index]['carrier_kwh_by_service'][service]
            new_carrier = result['delivered_energy']['monthly'][index]['carrier_kwh_by_service'][service]
            assert new_carrier['gas']-old_carrier['gas'] == pytest.approx(pipe/efficiency)
            assert new_carrier['electricity'] == old_carrier['electricity']


def monthly_combined_solar_building(layout='SER'):
    building = monthly_parallel_solar_building() if layout == 'PAR' else monthly_solar_building()
    spec = building['solar_thermal']['method2']
    spec['system']['pipe_loss_w_k'] = 0.
    zone = building['zones']['z']
    zone['services']['heating']['efficiency'] = .9
    building['independent_heating_transfer'] = {'z': dict(source_basis=BASIS,
        distribution_efficiency=.9, emission_efficiency=.8,
        loss_boundary='distribution_and_emission_losses_unrecovered')}
    if layout == 'SER':
        zone['climate'][6]['temperature_c'] = 25.
        spec['months'][6]['outdoor_temperature_c'] = 25.
    for index, month in enumerate(spec['months']):
        # Zone losses are 100 W/K outdoors and 10 W/K to ground at 10 °C.
        demand = max(0., (100.*(20.-month['outdoor_temperature_c'])+100.)*solar.HOURS[index]/1000.)
        demand = demand/.8/.9
        month['heating_distribution_heat_kwh'] = demand
        water = month['services']['dhw']
        water.pop('allocation_fraction')
        month['services']['heating'] = dict(water, required_distribution_heat_kwh=demand,
            backup_setpoint_c=45., high_temperature_c=45.)
    return building


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
@pytest.mark.parametrize('loop_loss', [0., 2.])
def test_monthly_combined_solar_closes_both_services_and_uses_one_collector_and_pump(layout, loop_loss):
    building = monthly_combined_solar_building(layout)
    building['solar_thermal']['method2']['system']['pipe_loss_w_k'] = loop_loss
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    zone = result['zones']['z']
    method = result['solar_thermal_audit']['method2']
    inputs = building['solar_thermal']['method2']['months']
    for index, (month, delivered) in enumerate(zip(method['monthly'], result['delivered_energy']['monthly'], strict=True)):
        heating_need = inputs[index]['heating_distribution_heat_kwh']
        source_ports = month['services']
        assert math.fsum(port.get('allocated_collector_area_m2', 0.) for port in source_ports.values()) == pytest.approx(4.)
        assert math.fsum(port.get('allocated_tank_volume_l', 0.) for port in source_ports.values()) == pytest.approx(300.)
        for service, operand, need_key, need, efficiency in (
                ('heating', zone['heating_thermal_operands'], 'generator_output_required_kwh', heating_need, .9),
                ('dhw', zone['dhw_thermal_operands'], 'generator_need_kwh', 1000., .8)):
            share = need/(heating_need+1000.)
            solar_heat = operand['solar_output_kwh'][index]
            backup = operand['backup_generator_need_kwh'][index]
            electricity = share*5.
            exchange = 0.
            if layout == 'PAR':
                setpoint = inputs[index]['services'][service]['backup_setpoint_c']
                outdoor = inputs[index]['outdoor_temperature_c']
                exchange = share*2.*(100.*.75/300.)*(setpoint-outdoor)*solar.HOURS[index]/1000.
                assert operand['solar_backup_store_exchange_kwh'][index] == pytest.approx(exchange)
            if need:
                area = 4.*share
                solar_volume = share*(225. if layout == 'PAR' else 300.)
                expected_loop_coefficient = 3.4+loop_loss/area
                reference = inputs[index]['services'][service]['reference_temperature_c']
                outdoor = inputs[index]['outdoor_temperature_c']
                expected_x = min(18., max(0., area*expected_loop_coefficient*.9*(reference-outdoor)
                    *(75.*area/solar_volume)**.25*solar.HOURS[index]/(1000.*(need+exchange))))
                assert source_ports[service]['loop_loss_w_m2k'] == pytest.approx(expected_loop_coefficient)
                assert source_ports[service]['X'] == pytest.approx(expected_x)
            assert operand[need_key][index] == pytest.approx(need)
            assert solar_heat+backup == pytest.approx(need+exchange)
            assert operand['solar_auxiliary_electricity_kwh'][index] == pytest.approx(electricity)
            assert delivered['auxiliary_kwh_by_service'][service] == pytest.approx(electricity)
            assert delivered['carrier_kwh_by_service'][service] == pytest.approx(
                dict(gas=backup/efficiency, electricity=electricity, onsite_solar_thermal=solar_heat))
        assert math.fsum(delivered['auxiliary_kwh_by_service'].values()) == pytest.approx(5.)
    assert method['monthly'][6]['services']['heating']['inactive']
    assert result['delivered_energy']['annual_auxiliary_kwh_by_service']['heating'] > 0.


@pytest.mark.parametrize('conflict', ['wrong_heating_need', 'missing_transfer', 'pump_already_counted',
    'inconsistent_services', 'conditioned_gain'])
def test_monthly_combined_solar_rejects_mismatched_service_and_loss_boundaries(conflict):
    building = monthly_combined_solar_building()
    spec = building['solar_thermal']['method2']
    if conflict == 'wrong_heating_need':
        spec['months'][0]['heating_distribution_heat_kwh'] += 1.
        spec['months'][0]['services']['heating']['required_distribution_heat_kwh'] += 1.
    if conflict == 'missing_transfer':
        del building['independent_heating_transfer']
    if conflict == 'pump_already_counted':
        building['zones']['z']['services']['heating']['auxiliary_electricity_kwh'][0] = 1.
    if conflict == 'inconsistent_services':
        del spec['months'][6]['services']['heating']
    if conflict == 'conditioned_gain':
        spec['system'].update(tank_loss_w_k=2.,
            storage_ambient=dict(location='HS', heated_room_temperature_c=70., source_basis=BASIS))
        for month in spec['months']:
            month.pop('store_ambient_temperature_c')
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    if conflict == 'conditioned_gain':
        assert 'mimo tepelnou obálku' in response.text


@pytest.mark.parametrize('included_in_efficiency', [False, True])
def test_monthly_parallel_solar_dhw_accounts_for_signed_backup_store_exchange_once(included_in_efficiency):
    from backend.penb_document import _monthly_system_schedule

    building = monthly_parallel_solar_building()
    building['solar_thermal']['method2']['system']['backup_losses_included_in_generator_efficiency'] = included_in_efficiency
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 200, response.text
    result = response.json()
    water = result['zones']['z']['dhw_thermal_operands']
    source = result['solar_thermal_audit']['method2']
    assert water['generator_need_kwh'] == pytest.approx([1000.]*12)
    for index, month in enumerate(source['monthly']):
        outdoor_c = 55. if index == 6 else 10.
        expected_exchange = (0. if included_in_efficiency
                             else 2.*(100.*.75/300.)*(50.-outdoor_c)*solar.HOURS[index]/1000.)
        assert water['solar_backup_store_exchange_kwh'][index] == pytest.approx(expected_exchange)
        heat = water['solar_output_kwh'][index]
        backup = water['backup_generator_need_kwh'][index]
        assert heat+backup == pytest.approx(1000.+expected_exchange)
        assert month['services']['dhw']['backup_store_loss_kwh'] == pytest.approx(expected_exchange)
        delivered = result['delivered_energy']['monthly'][index]['carrier_kwh_by_service']['dhw']
        assert delivered == pytest.approx(dict(gas=backup/.8, electricity=5., onsite_solar_thermal=heat))
    if not included_in_efficiency:
        assert water['solar_backup_store_exchange_kwh'][0] > 0.
        assert water['solar_backup_store_exchange_kwh'][6] < 0.
    assert _monthly_system_schedule(result)['monthly_solar_thermal_balance_checked']
    water['solar_backup_store_exchange_kwh'][0] += .01
    water['solar_backup_store_exchange_kwh'][6] -= .01
    assert not _monthly_system_schedule(result)['monthly_solar_thermal_balance_checked']


@pytest.mark.parametrize('conflict, message', [
    ('second_store_owner', 'souběžně započtených ztrát'),
    ('conditioned_gain', 'mimo tepelnou obálku'),
    ('nonpositive_boundary', 'musí být kladný'),
    ('recoverable_loss', 'vratného tepla'),
    ('nominal_backup_loss', 'tepelné ztráty zálohy'),
])
def test_monthly_parallel_solar_dhw_rejects_unclosed_or_duplicate_boundaries(conflict, message):
    building = monthly_parallel_solar_building()
    spec = building['solar_thermal']['method2']
    if conflict == 'second_store_owner':
        spec['system']['backup_losses_included_in_generator_efficiency'] = True
        building['zones']['z']['services']['dhw']['unrecovered_storage_and_distribution_kwh'][0] = 1.
    if conflict == 'conditioned_gain':
        spec['system']['storage_ambient'].update(location='HS', heated_room_temperature_c=55.)
    if conflict == 'nonpositive_boundary':
        spec['system']['tank_loss_w_k'] = 1e5
    if conflict == 'recoverable_loss':
        spec['system']['recoverable_loss_fraction'] = .1
    if conflict == 'nominal_backup_loss':
        spec['months'][0]['services']['dhw']['nominal_backup_losses_kwh'] = 1.
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    response = client.post('/api/penb/monthly-building-heating', json=building)
    assert response.status_code == 422
    assert message in response.text


def test_shared_physical_area_volume_and_pump_are_allocated_once():
    raw=request()
    for month in raw['months']:
        dhw=month['services']['dhw'];dhw['required_distribution_heat_kwh']=250.;dhw['allocation_fraction']=.25
        heat=deepcopy(dhw);heat.update(required_distribution_heat_kwh=750.,allocation_fraction=.75,
            low_temperature_c=20.,high_temperature_c=35.,reference_temperature_c=81.25)
        month['heating_distribution_heat_kwh']=750.;month['services']['heating']=heat
    result=solar.calculate(raw)
    derived = deepcopy(raw)
    derived['heating_return_temperature'] = dict(source_basis=BASIS, temperature_c=35.)
    for month in derived['months']:
        heat = month['services']['heating']
        del heat['reference_temperature_c'], heat['reference_temperature_basis']
    calculated = solar.calculate(derived)
    january = calculated['monthly'][0]['services']['heating']
    assert january['reference_temperature_c'] == 81.25
    assert january['X'] == result['monthly'][0]['services']['heating']['X']
    assert calculated['annual_by_service'] == result['annual_by_service']
    derived['months'][0]['services']['heating'].update(
        reference_temperature_c=81., reference_temperature_basis=BASIS)
    with pytest.raises(ValidationError, match='rovnici 27'):
        solar.calculate(derived)
    for month in result['monthly']:
        modes=month['services'].values()
        assert sum(v['allocated_collector_area_m2'] for v in modes)==4.
        assert sum(v['allocated_tank_volume_l'] for v in modes)==300.
        assert sum(v['solar_auxiliary_kwh'] for v in modes)==5.
        assert all(abs(v['heat_balance_error_kwh'])<1e-10 for v in modes)
    raw['months'][0]['services']['heating']['allocation_fraction']=1.
    with pytest.raises(ValidationError):solar.calculate(raw)


def test_monthly_service_shares_derive_from_distribution_needs():
    raw = request()
    for month in raw['months']:
        dhw = month['services']['dhw']
        del dhw['allocation_fraction']
        dhw['required_distribution_heat_kwh'] = 250.
        month['services']['heating'] = dict(dhw, required_distribution_heat_kwh=750.)
        month['heating_distribution_heat_kwh'] = 750.
    raw['months'][1]['services']['heating']['required_distribution_heat_kwh'] = 0.
    raw['months'][1]['heating_distribution_heat_kwh'] = 0.
    raw['months'][2]['services']['heating']['required_distribution_heat_kwh'] = 0.
    raw['months'][2]['services']['dhw']['required_distribution_heat_kwh'] = 0.
    raw['months'][2]['heating_distribution_heat_kwh'] = 0.
    result = solar.calculate(raw)['monthly']
    assert [row['allocation_fractions'] for row in result[:3]] == [
        {'heating': .75, 'dhw': .25}, {'heating': 0., 'dhw': 1.}, {'heating': 0., 'dhw': 0.}]
    assert result[0]['services']['heating']['allocated_collector_area_m2'] == 3.
    assert result[1]['services']['dhw']['solar_auxiliary_kwh'] == 5.
    assert all(mode['solar_auxiliary_kwh'] == 0. for mode in result[2]['services'].values())
    raw['months'][0]['services']['heating']['allocation_fraction'] = .7
    with pytest.raises(ValidationError):
        solar.calculate(raw)


def test_parallel_storage_signed_losses_and_no_double_backup_store_loss():
    raw=request();raw['system'].update(layout='PAR',tank_loss_w_k=2.)
    result=solar.calculate(raw);m=result['monthly'][0]['services']['dhw']
    assert m['solar_tank_volume_l']==pytest.approx(200.,abs=1e-10)
    assert m['backup_store_loss_kwh']==pytest.approx(2/3*50*744/1000)
    assert m['solar_output_kwh']+m['backup_output_kwh']==pytest.approx(1000+m['backup_store_loss_kwh'])
    raw['system']['backup_losses_included_in_generator_efficiency']=True
    no_double=solar.calculate(raw)['monthly'][0]['services']['dhw']
    assert no_double['backup_store_loss_kwh']==0.


@pytest.mark.parametrize('location,heated_c,expected_c', [
    ('HS', 20., 20.), ('NHS', 20., 8.), ('OUTSIDE', None, -4.),
])
def test_monthly_storage_location_sets_ambient_and_backup_storage_loss(location, heated_c, expected_c):
    raw=request()
    raw['system'].update(layout='PAR',tank_loss_w_k=2.,
        storage_ambient=dict(source_basis=BASIS,location=location,heated_room_temperature_c=heated_c))
    for month in raw['months']:
        month['outdoor_temperature_c']=-4.
        del month['store_ambient_temperature_c']
    result=solar.calculate(raw)
    january=result['monthly'][0]
    assert january['store_ambient_temperature_c']==expected_c
    assert january['store_ambient_temperature_basis']=='6.1.2.5.1'
    assert result['input']['system']['storage_ambient']['source_basis']==BASIS
    assert january['services']['dhw']['backup_store_loss_kwh']==pytest.approx(
        2/3*(70-expected_c)*744/1000)
    declared=deepcopy(raw)
    del declared['system']['storage_ambient']
    for month in declared['months']:
        month['store_ambient_temperature_c']=expected_c
    legacy=solar.calculate(declared)['monthly'][0]
    assert january['services']==legacy['services']
    assert legacy['store_ambient_temperature_basis']=='prepared_service_inputs'


def test_monthly_storage_ambient_rejects_conflicting_or_missing_input():
    raw=request()
    raw['system']['storage_ambient']=dict(source_basis=BASIS,location='NHS',heated_room_temperature_c=20.)
    with pytest.raises(ValidationError, match='neodpovídá doloženému umístění'):
        solar.calculate(raw)
    del raw['system']['storage_ambient']['heated_room_temperature_c']
    with pytest.raises(ValidationError, match='pevnou teplotu vytápěného prostoru'):
        solar.calculate(raw)
    del raw['system']['storage_ambient']
    del raw['months'][0]['store_ambient_temperature_c']
    with pytest.raises(ValidationError, match='vyžaduje teplotu okolí zásobníku'):
        solar.calculate(raw)


def test_zero_radiation_no_division_by_zero_or_invented_heat():
    raw=request();raw['system']['annual_pump_hours']=0.
    for month in raw['months']:month['mean_plane_irradiance_w_m2']=0.
    result=solar.calculate(raw)
    assert result['annual_by_service']['dhw']['solar_output_kwh']==0.
    assert result['annual_by_service']['dhw']['backup_output_kwh']==12000.
    raw['system']['annual_pump_hours']=1.
    with pytest.raises(ValidationError):solar.calculate(raw)


def test_whole_component_transport_and_schema_reject_missing_evidence():
    client=TestClient(app,base_url='http://127.0.0.1');raw=request();before=deepcopy(raw)
    response=client.post('/api/penb/solar-thermal/monthly',json=raw)
    assert response.status_code==200,response.text
    assert response.json()==solar.calculate(raw)
    assert raw==before
    raw['months'][0]['services']['dhw'].pop('reference_temperature_basis')
    assert client.post('/api/penb/solar-thermal/monthly',json=raw).status_code==422


def test_registered_component_and_extended_API_keep_the_same_operands():
    from backend import penb_extended_methods as methods
    raw=request();expected=solar.calculate(raw)
    assert 'solar_thermal_monthly' in methods.contract()['operations']
    client=TestClient(app,base_url='http://127.0.0.1')
    r=client.post('/api/penb/extended-methods/calculate',json=dict(operation='solar_thermal_monthly',payload=raw))
    assert r.status_code==200,r.text
    assert r.json()==expected
    raw['system']['annual_pump_hours']=8760.
    assert client.post('/api/penb/extended-methods/calculate',json=dict(operation='solar_thermal_monthly',payload=raw)).status_code==422


@pytest.mark.parametrize('error',['reordered_calendar','duplicate_service','no_solar_volume','pump_runtime'])
def test_no_fallback_for_invalid_calendar_or_physical_owners(error):
    raw=request()
    if error=='reordered_calendar':raw['months'][0],raw['months'][1]=raw['months'][1],raw['months'][0]
    elif error=='duplicate_service':raw['months'][0]['services']['dhw']['allocation_fraction']=.5
    elif error=='no_solar_volume':raw['system'].update(layout='PAR',backup_volume_l=300.)
    else:raw['system']['annual_pump_hours']=8760.
    with pytest.raises((ValueError,ValidationError)):solar.calculate(raw)
