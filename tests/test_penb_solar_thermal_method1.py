"""Independent scalar checks for EN 15316-4-3 §6.1.1."""
import hashlib

import hashlib

import pytest

from backend import penb_solar_thermal_method1 as solar


BASIS = dict(title='Kontrolní podklad', edition='2019', sha256='1' * 64, locator='s. 20–24')


def case(layout='SER'):
    tested = 'solar_output_kwh' if layout == 'SER' else 'backup_output_kwh'
    return dict(method=solar.METHOD, source_basis=BASIS, climate_basis=BASIS,
        test_basis=BASIS, system_basis=BASIS, layout=layout, collector_orientation_shading_factor=0.75,
        recovery_fraction=0.5, backup_pipe_loss_factor=0.04, hot_water_temperature_c=60,
        storage_location='NHS', heated_room_temperature_c=20,
        test_points=[
            dict(dhw_need_kwh=2000, solar_auxiliary_kwh=20, **{tested: 900 if layout == 'SER' else 1100}),
            dict(dhw_need_kwh=3000, solar_auxiliary_kwh=40, **{tested: 1300 if layout == 'SER' else 1700}),
        ],
        periods=[dict(mean_s45_irradiance_w_m2=150, outdoor_temperature_c=10, dhw_need_kwh=2500,
            heating_need_kwh=4000, nominal_backup_auxiliary_kwh=100, nominal_backup_losses_kwh=120)])


def test_method1_api_with_published_solar_keymark_system_results():
    from fastapi.testclient import TestClient
    from backend.app import app

    url = 'https://www.estif.org/solarkeymark/Links/Internal_links/certif/PSK-108-2012.pdf'
    row = b'Wuerzburg;140:2082,1083,0;170:2528,1228,0;S45:1230;Ta:9;Th:45'
    payload = case()
    payload.update(collector_orientation_shading_factor=1., storage_location='OUTSIDE',
                   heated_room_temperature_c=None, recovery_fraction=0., hot_water_temperature_c=45,
                   backup_pipe_loss_factor=0.)
    payload['test_basis'] = dict(title='Solar Keymark PSK-108/2012, přepis výsledků soustavy',
        edition='2012', sha256=hashlib.sha256(row).hexdigest(), locator=url+' / Würzburg 140 a 170 l/den')
    payload['test_points'] = [
        dict(dhw_need_kwh=2082., solar_output_kwh=1083., solar_auxiliary_kwh=0.),
        dict(dhw_need_kwh=2528., solar_output_kwh=1228., solar_auxiliary_kwh=0.)]
    payload['periods'] = [dict(mean_s45_irradiance_w_m2=1230_000/8760, outdoor_temperature_c=9.,
        dhw_need_kwh=2305., heating_need_kwh=0., nominal_backup_auxiliary_kwh=0., nominal_backup_losses_kwh=0.)]
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    endpoint = '/api/penb/solar-thermal/method1'
    assert client.get(endpoint).json()['method'] == solar.METHOD
    response = client.post(endpoint, json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['interpolation_fraction'] == .5
    assert result['annual']['solar_output_kwh'] == pytest.approx(1155.5)
    assert result['annual']['backup_output_kwh'] == pytest.approx(1149.5)
    assert result['annual']['solar_auxiliary_kwh'] == 0.
    assert result['source_input']['test_basis'] == payload['test_basis']
    payload['periods'][0]['dhw_need_kwh'] = 2700.
    assert client.post(endpoint, json=payload).status_code == 422


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_annual_balance_and_storage(layout):
    result = solar.calculate(case(layout))
    assert result['resolution'] == 'annual'
    assert result['interpolation_fraction'] == 0.5
    assert result['annual_s45_irradiation_kwh_m2'] == 1314
    period, = result['periods']
    assert period['collector_irradiance_w_m2'] == 112.5
    assert period['distribution_factor'] == 0.75
    assert period['storage_ambient_temperature_c'] == 15
    annual = result['annual']
    storage_exchange = 45 * (0.37 + 2.06 * (2500 / 8760)**0.4) * 8.76
    backup_storage = storage_exchange if layout == 'PAR' else 0
    assert annual == pytest.approx(dict(
        dhw_need_kwh=2500, solar_output_kwh=825, backup_output_kwh=1675, distribution_output_kwh=2500,
        solar_fraction=0.33, solar_auxiliary_kwh=22.5, solar_storage_loss_kwh=storage_exchange * 0.33,
        backup_storage_loss_kwh=backup_storage, backup_pipe_loss_kwh=67,
        recoverable_loss_kwh=(storage_exchange * 0.33 + backup_storage + 67) / 2,
        backup_auxiliary_kwh=67, backup_losses_kwh=120))


def test_monthly_irradiation_is_weighted_by_hours_and_uses_annual_interpolation():
    payload = case()
    base = payload['periods'][0]
    payload['periods'] = [
        dict(base, month=month, dhw_need_kwh=250, mean_s45_irradiance_w_m2=(200 if month == 2 else 100),
             heating_need_kwh=0 if month == 2 else 100)
        for month in range(1, 13)
    ]
    result = solar.calculate(payload)
    assert result['resolution'] == 'monthly'
    assert result['interpolation_fraction'] == 1
    jan, feb = result['periods'][:2]
    assert jan['solar_output_kwh'] == pytest.approx(1300 * 0.75 * 100 * 744 / 943200)
    assert feb['solar_output_kwh'] == pytest.approx(1300 * 0.75 * 200 * 672 / 943200)
    assert feb['recoverable_loss_kwh'] == 0
    assert result['annual']['solar_output_kwh'] == pytest.approx(975)
    assert result['annual']['backup_output_kwh'] == pytest.approx(2025)
    assert result['annual']['solar_auxiliary_kwh'] == pytest.approx(30)


@pytest.mark.parametrize(('output', 'expected'), [(1999, 120), (2000, 24), (2500, 0)])
def test_backup_standing_loss_threshold(output, expected):
    payload = case()
    payload['collector_orientation_shading_factor'] = 1
    payload['test_points'] = [
        dict(dhw_need_kwh=2500, solar_auxiliary_kwh=0, solar_output_kwh=output),
        dict(dhw_need_kwh=3000, solar_auxiliary_kwh=0, solar_output_kwh=output),
    ]
    assert solar.calculate(payload)['annual']['backup_losses_kwh'] == pytest.approx(expected)


def test_par_signed_backup_exchange_and_zero_demand():
    payload = case('PAR')
    payload['storage_location'] = 'OUTSIDE'
    payload['hot_water_temperature_c'] = 20
    payload['periods'][0].update(outdoor_temperature_c=30, dhw_need_kwh=0)
    payload['test_points'][0].update(dhw_need_kwh=0, backup_output_kwh=0)
    annual = solar.calculate(payload)['annual']
    assert annual['solar_fraction'] == annual['solar_storage_loss_kwh'] == 0
    assert annual['backup_storage_loss_kwh'] == pytest.approx(-10 * 0.37 * 8.76)
    assert annual['recoverable_loss_kwh'] == pytest.approx(annual['backup_storage_loss_kwh'] / 2)


@pytest.mark.parametrize('change, error', [
    ('calendar', 'dvanáct'),
    ('ambiguous', 'SER nebo PAR'),
    ('outside_test_range', 'obepínat'),
    ('zero_irradiance', 'referenční ozáření'),
    ('negative_backup', 'zápornou zálohu'),
])
def test_invalid_source_or_operation_is_explicit(change, error):
    payload = case()
    if change == 'calendar':
        payload['periods'][0]['month'] = 1
    elif change == 'ambiguous':
        payload['test_points'][0]['backup_output_kwh'] = 1
    elif change == 'outside_test_range':
        payload['periods'][0]['dhw_need_kwh'] = 4000
    elif change == 'zero_irradiance':
        payload['periods'][0]['mean_s45_irradiance_w_m2'] = 0
    else:
        payload['collector_orientation_shading_factor'] = 3
    with pytest.raises(ValueError, match=error):
        solar.calculate(payload)


def monthly_building(*, recovery=False):
    from test_penb_solar_thermal15316 import monthly_solar_building

    building = monthly_solar_building()
    building.pop('solar_thermal')
    zone = building['zones']['z']
    source = case()
    source.update(climate_basis=zone['climate_basis'], storage_location='HS',
                  heated_room_temperature_c=zone['heating_setpoint_c'], recovery_fraction=0.5 if recovery else 0)
    source['test_points'] = [
        dict(dhw_need_kwh=10000, solar_auxiliary_kwh=20, solar_output_kwh=2600),
        dict(dhw_need_kwh=14000, solar_auxiliary_kwh=40, solar_output_kwh=3400),
    ]
    source['periods'] = [
        dict(source['periods'][0], month=month, dhw_need_kwh=1000, heating_need_kwh=4000)
        for month in range(1, 13)
    ]
    building['solar_thermal_method1'] = dict(zone_id='z', method1=source,
        backup_pipe_loss_basis=BASIS, backup_auxiliary_basis=BASIS, backup_thermal_loss_basis=BASIS,
        **({'recoverable_heat_basis': BASIS} if recovery else {}))
    return building


def test_monthly_method1_counts_each_distinct_flow_once():
    from backend import penb_monthly_balance as monthly

    result = monthly.calculate_building(monthly.Building.model_validate(monthly_building()))
    audit = result['solar_thermal_method1_audit']
    assert audit['method1']['annual']['solar_output_kwh'] == pytest.approx(2250)
    row = audit['method1']['periods'][0]
    zone = result['zones']['z']
    dhw = zone['dhw_thermal_operands']
    solar_output = 3000 * 0.75 * 744 / 8760
    backup = 1000 - solar_output
    assert dhw['generator_need_kwh'][0] == pytest.approx(1000)
    assert dhw['solar_output_kwh'][0] == pytest.approx(solar_output)
    assert dhw['solar_backup_pipe_loss_kwh'][0] == pytest.approx(0.04 * backup)
    assert dhw['solar_backup_thermal_loss_kwh'][0] == 120
    assert dhw['backup_generator_need_kwh'][0] == pytest.approx(backup * 1.04 + 120)
    assert row['solar_storage_loss_kwh'] > 0
    assert dhw['solar_auxiliary_electricity_kwh'][0] == pytest.approx(30 * 0.75 * 744 / 8760)
    assert dhw['solar_backup_auxiliary_electricity_kwh'][0] == pytest.approx(100 * (1 - solar_output / 1000))
    delivery = result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']
    assert delivery == pytest.approx(dict(gas=(backup * 1.04 + 120) / 0.8,
        electricity=30 * 0.75 * 744 / 8760 + 100 * (1 - solar_output / 1000),
        onsite_solar_thermal=solar_output))


def test_monthly_method1_recovery_stays_in_its_zone():
    from backend import penb_monthly_balance as monthly

    building = monthly_building(recovery=True)
    baseline = monthly.calculate_building(monthly.Building.model_validate(
        {key: value for key, value in building.items() if key != 'solar_thermal_method1'}))
    initial = baseline['zones']['z']['monthly']
    source = building['solar_thermal_method1']['method1']
    for period, row in zip(source['periods'], initial, strict=True):
        period['heating_need_kwh'] = row['heating_need_kwh']
    result = monthly.calculate_building(monthly.Building.model_validate(building))
    zone = result['zones']['z']
    audit = result['solar_thermal_method1_audit']
    jan, *_ = zone['monthly']
    first = audit['method1']['periods'][0]
    assert jan['recoverable_solar_system_gain_kwh'] == pytest.approx(
        (first['solar_storage_loss_kwh'] + first['backup_pipe_loss_kwh']) / 2)
    assert jan['heating_need_kwh'] < initial[0]['heating_need_kwh']
    assert audit['recalculated_heating_need_kwh'][0] == jan['heating_need_kwh']
    source['periods'][0]['heating_need_kwh'] = 0
    with pytest.raises(ValueError, match='před i po'):
        monthly.calculate_building(monthly.Building.model_validate(building))


@pytest.mark.parametrize(('change', 'error'), [
    ('loss_basis', 'rovnice 13'),
    ('duplicate_aux', 'souběžně'),
    ('different_climate', 'klimatický podklad'),
    ('wrong_dhw_need', 'neodpovídá tepelné bilanci'),
])
def test_monthly_method1_rejects_unbound_operands(change, error):
    from backend import penb_monthly_balance as monthly

    building = monthly_building()
    solar_input = building['solar_thermal_method1']
    if change == 'loss_basis':
        solar_input.pop('backup_thermal_loss_basis')
    elif change == 'duplicate_aux':
        building['zones']['z']['services']['dhw']['supply']['auxiliary_electricity_kwh'][0] = 1
    elif change == 'different_climate':
        solar_input['method1']['climate_basis'] = BASIS
    else:
        solar_input['method1']['periods'][0]['dhw_need_kwh'] = 1010
    with pytest.raises(ValueError, match=error):
        monthly.calculate_building(monthly.Building.model_validate(building))


def monthly_parallel_building():
    building = monthly_building(recovery=True)
    solar_input = building['solar_thermal_method1']
    # DIN CERTCO Solar Keymark 011-7S444 A, Würzburg, 140 and 170 l/d, data sheet p.2.
    # Qaux,net in MJ is delivered to the tank through its upper heat exchanger.
    certificate = dict(title='DIN CERTCO Solar Keymark 011-7S444 A',
                       edition='2008-07-03',
                       sha256=hashlib.sha256(b'140:7506,4100,488;170:9114,5393,488').hexdigest(),
                       locator='https://dincertco.de/media/dincertco/logos_dc/011-7S444_A.pdf, s. 2; otisk přepisu vstupů v MJ')
    solar_input['backup_storage_loss_basis'] = certificate
    source = solar_input['method1']
    source.update(layout='PAR', collector_orientation_shading_factor=1, test_basis=certificate,
        test_points=[dict(dhw_need_kwh=demand / 3.6, backup_output_kwh=backup / 3.6, solar_auxiliary_kwh=488 / 3.6)
                     for demand, backup in [(7506, 4100), (9114, 5393)]])
    demand = 8310 / 3.6 / 12
    building['zones']['z']['services']['dhw']['drawn_l'] = [demand * 3600 / (4.18 * 40)] * 12
    for period in source['periods']:
        period['dhw_need_kwh'] = demand
    return building


def test_monthly_parallel_method1_uses_tested_storage_boundary_without_duplicate_eq9():
    from backend import penb_monthly_balance as monthly

    building = monthly_parallel_building()
    source = building['solar_thermal_method1']['method1']
    baseline = monthly.calculate_building(monthly.Building.model_validate(
        {key: value for key, value in building.items() if key != 'solar_thermal_method1'}))
    for period, thermal in zip(source['periods'], baseline['zones']['z']['monthly'], strict=True):
        period['heating_need_kwh'] = thermal['heating_need_kwh']
    result = monthly.calculate_building(monthly.Building.model_validate(building))
    zone = result['zones']['z']
    audit = result['solar_thermal_method1_audit']
    assert audit['backup_storage_loss_basis'] == building['solar_thermal_method1']['backup_storage_loss_basis']
    assert audit['method1']['annual']['backup_output_kwh'] == pytest.approx(4746.5 / 3.6)
    jan = audit['method1']['periods'][0]
    operands = zone['dhw_thermal_operands']
    assert jan['backup_storage_loss_kwh'] > 0
    assert operands['solar_backup_store_exchange_kwh'][0] == jan['backup_storage_loss_kwh']
    expected = jan['backup_output_kwh'] * 1.04 + 120
    assert operands['backup_generator_need_kwh'][0] == pytest.approx(expected)
    assert zone['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']['gas'] == pytest.approx(expected / 0.8)
    assert zone['monthly'][0]['recoverable_solar_system_gain_kwh'] == pytest.approx(0.5 * (
        jan['solar_storage_loss_kwh'] + jan['backup_storage_loss_kwh'] + jan['backup_pipe_loss_kwh']))


def test_monthly_parallel_method1_requires_explicit_tested_storage_boundary():
    from backend import penb_monthly_balance as monthly

    building = monthly_parallel_building()
    building['solar_thermal_method1'].pop('backup_storage_loss_basis')
    with pytest.raises(ValueError, match='Qaux,net'):
        monthly.Building.model_validate(building)


def shared_monthly_building(layout):
    from copy import deepcopy

    from test_penb_solar_thermal15316 import monthly_shared_solar_building

    building = monthly_building() if layout == 'SER' else monthly_parallel_building()
    shared = monthly_shared_solar_building(layout)
    for key in ('shared_supply', 'shared_standby_owner_zone', 'shared_heating_transfer',
                'shared_generation_auxiliary_allocation'):
        building[key] = deepcopy(shared[key])
    building['shared_supply']['sources'][0].update(heating_available_kw=30, dhw_available_kw=20)
    services = building['zones']['z']['services']
    services['heating']['efficiency'] = services['dhw']['supply']['efficiency'] = 1
    installation = building['solar_thermal_method1']
    installation.pop('backup_auxiliary_basis')
    for period in installation['method1']['periods']:
        period['nominal_backup_auxiliary_kwh'] = 0
    return building


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_shared_monthly_method1_dispatches_residual_and_uses_eq30_for_generator_only(layout):
    from backend import penb_monthly_balance as monthly

    building = shared_monthly_building(layout)
    specification = building['solar_thermal_method1']['method1']
    baseline = monthly.calculate_building(monthly.Building.model_validate(
        {key: value for key, value in building.items() if key != 'solar_thermal_method1'}))
    for period, thermal in zip(specification['periods'], baseline['zones']['z']['monthly'], strict=True):
        period['heating_need_kwh'] = thermal['heating_need_kwh']
    result = monthly.calculate_building(monthly.Building.model_validate(building))
    integration = result['solar_thermal_method1_audit']
    assert integration['shared_backup']
    solar_jan = integration['method1']['periods'][0]
    dispatch = result['shared_supply_audit']
    assert dispatch['solar_backup_owner_zone'] == 'z'
    assert dispatch['solar_backup_eq13_source_id'] == 'backup'
    assert dispatch['solar_backup_thermal_loss_eq13_kwh_by_service']['dhw'][0] == 120
    dhw_need = solar_jan['backup_output_kwh'] * 1.04 + 120
    assert dispatch['generator_output_required_kwh_by_zone_and_service']['dhw']['z'][0] == pytest.approx(dhw_need)
    source = dispatch['sources'][0]['services']
    dhw = source['dhw']['period_flows']
    assert dhw['generator_output_kwh'][0] == pytest.approx(dhw_need)
    assert dhw['reserved_solar_backup_loss_kwh'][0] == 120
    assert dhw['reserved_solar_backup_loss_hours'][0] == 6
    equation30 = dispatch['generation_auxiliary_allocation']
    assert equation30['total_generation_auxiliary_kwh'][0] == pytest.approx(
        dhw['auxiliary_kwh'][0] + source['heating']['period_flows']['auxiliary_kwh'][0])
    delivery = result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']
    assert delivery == pytest.approx(dict(gas=dhw_need / 0.8,
        onsite_solar_thermal=solar_jan['solar_output_kwh'],
        electricity=solar_jan['solar_auxiliary_kwh'] + equation30['allocated_kwh_by_service']['dhw'][0]))


def test_shared_monthly_method1_guards_auxiliary_and_ambiguous_eq13():
    from backend import penb_monthly_balance as monthly

    building = shared_monthly_building('SER')
    installation = building['solar_thermal_method1']
    installation['backup_auxiliary_basis'] = BASIS
    installation['method1']['periods'][0]['nominal_backup_auxiliary_kwh'] = 10
    with pytest.raises(ValueError, match='Rovnice 12'):
        monthly.Building.model_validate(building)
    installation['method1']['periods'][0]['nominal_backup_auxiliary_kwh'] = 0
    sources = building['shared_supply']['sources']
    sources.append(dict(sources[0], id='secondary'))
    with pytest.raises(ValueError, match='Rovnice 13'):
        monthly.Building.model_validate(building)
    for period in installation['method1']['periods']:
        period['nominal_backup_losses_kwh'] = 0
    result = monthly.calculate_building(monthly.Building.model_validate(building))
    assert len(result['shared_supply_audit']['sources']) == 2
    assert 'solar_backup_eq13_source_id' not in result['shared_supply_audit']


def shared_monthly_eq12_building(layout='SER', *, multiple_sources=False):
    building = shared_monthly_building(layout)
    installation = building['solar_thermal_method1']
    installation.update(backup_auxiliary_source_id='backup', backup_auxiliary_basis=BASIS)
    for period in installation['method1']['periods']:
        period['nominal_backup_auxiliary_kwh'] = 18
        if multiple_sources:
            period['nominal_backup_losses_kwh'] = 0
    if multiple_sources:
        source = building['shared_supply']['sources'][0]
        building['shared_supply']['sources'].append(dict(source, id='secondary',
            auxiliary_active_w=60, auxiliary_standby_w=7, standby_heating_fraction=0.3))
    return building


@pytest.mark.parametrize('multiple_sources', [False, True])
def test_shared_method1_eq12_preserves_native_heating_and_other_sources(multiple_sources):
    from backend import penb_monthly_balance as monthly

    result = monthly.calculate_building(monthly.Building.model_validate(
        shared_monthly_eq12_building(multiple_sources=multiple_sources)))
    audit = result['shared_supply_audit']
    assert audit['solar_backup_eq12_source_id'] == 'backup'
    assert audit['solar_backup_auxiliary_eq12_kwh_by_service']['heating'] == [0] * 12
    january = result['solar_thermal_method1_audit']['method1']['periods'][0]
    expected_dhw = 18 * (1 - january['solar_fraction'])
    assert audit['solar_backup_auxiliary_eq12_kwh_by_service']['dhw'][0] == pytest.approx(expected_dhw)
    total_aux = 0
    for source in audit['sources']:
        heating, dhw = (source['services'][use]['period_flows'] for use in ('heating', 'dhw'))
        standby_hours = source['period_available_hours'][0] - heating['active_hours'][0] - dhw['active_hours'][0]
        standby_aux = standby_hours * source['auxiliary_standby_w'] / 1000
        assert standby_aux > 0
        heating_fraction = source['standby_heating_fraction'][0]
        expected_heating = heating['active_hours'][0] * source['auxiliary_active_w'] / 1000 + standby_aux * heating_fraction
        native_dhw = dhw['active_hours'][0] * source['auxiliary_active_w'] / 1000 + standby_aux * (1 - heating_fraction)
        assert heating['auxiliary_kwh'][0] == pytest.approx(expected_heating)
        if source['id'] == 'backup':
            assert dhw['native_auxiliary_before_solar_override_kwh'][0] == pytest.approx(native_dhw)
            assert dhw['auxiliary_kwh'][0] == pytest.approx(expected_dhw)
        else:
            assert 'native_auxiliary_before_solar_override_kwh' not in dhw
            assert dhw['auxiliary_kwh'][0] == pytest.approx(native_dhw)
        total_aux += heating['auxiliary_kwh'][0] + dhw['auxiliary_kwh'][0]
    eq30 = audit['generation_auxiliary_allocation']
    assert eq30['total_generation_auxiliary_kwh'][0] == pytest.approx(total_aux)
    delivery = result['delivered_energy']['monthly'][0]['carrier_kwh_by_service']['dhw']
    assert delivery['electricity'] == pytest.approx(
        eq30['allocated_kwh_by_service']['dhw'][0] + january['solar_auxiliary_kwh'])


def test_shared_method1_eq12_rejects_aux_for_undispatched_owner():
    from backend import penb_monthly_balance as monthly

    building = shared_monthly_eq12_building(multiple_sources=True)
    building['solar_thermal_method1']['backup_auxiliary_source_id'] = 'secondary'
    with pytest.raises(ValueError, match='rovnice 12.*současný tepelný výstup'):
        monthly.calculate_building(monthly.Building.model_validate(building))


def distributed_monthly_method1_building(layout='SER'):
    from copy import deepcopy

    from backend import penb_monthly_balance as monthly

    building = shared_monthly_eq12_building(layout)
    installation = building['solar_thermal_method1']
    installation.update(served_zone_ids=['z', 'other'], zonal_distribution_basis=BASIS)
    zones = building['zones']
    zones['other'] = deepcopy(zones['z'])
    building['shared_heating_transfer']['other'] = deepcopy(building['shared_heating_transfer']['z'])
    for zid, share in (('z', 0.3), ('other', 0.7)):
        water = zones[zid]['services']['dhw']
        water['drawn_l'] = [litres * share for litres in water['drawn_l']]
    baseline = monthly.calculate_building(monthly.Building.model_validate(
        {key: value for key, value in building.items() if key != 'solar_thermal_method1'}))
    for period, thermal in zip(installation['method1']['periods'], baseline['zones']['z']['monthly'], strict=True):
        period['heating_need_kwh'] = thermal['heating_need_kwh']
    return building


@pytest.mark.parametrize('layout', ['SER', 'PAR'])
def test_distributed_method1_keeps_one_system_and_one_receiver(layout):
    from backend import penb_monthly_balance as monthly

    result = monthly.calculate_building(monthly.Building.model_validate(distributed_monthly_method1_building(layout)))
    audit = result['solar_thermal_method1_audit']
    assert audit['served_zone_ids'] == ['z', 'other']
    jan = audit['method1']['periods'][0]
    source = result['shared_supply_audit']
    for zid, share in (('z', 0.3), ('other', 0.7)):
        zone = result['zones'][zid]
        operands = zone['dhw_thermal_operands']
        assert operands['solar_output_kwh'][0] == pytest.approx(share * jan['solar_output_kwh'])
        assert operands['solar_backup_auxiliary_electricity_kwh'][0] == pytest.approx(share * jan['backup_auxiliary_kwh'])
        assert operands['solar_backup_thermal_loss_kwh'][0] == pytest.approx(share * jan['backup_losses_kwh'])
        assert source['generator_output_required_kwh_by_zone_and_service']['dhw'][zid][0] == pytest.approx(
            share * (jan['backup_output_kwh'] + jan['backup_pipe_loss_kwh'] + jan['backup_losses_kwh']))
        row = zone['delivered_energy']['monthly'][0]
        assert row['carrier_kwh_by_service']['dhw']['onsite_solar_thermal'] == pytest.approx(share * jan['solar_output_kwh'])
        if layout == 'PAR':
            assert operands['solar_backup_store_exchange_kwh'][0] == pytest.approx(share * jan['backup_storage_loss_kwh'])
    assert source['solar_backup_eq12_source_id'] == 'backup'
    assert source['solar_backup_auxiliary_eq12_kwh_by_service']['dhw'][0] == pytest.approx(jan['backup_auxiliary_kwh'])
    assert 'solar_recoverable_heat_kwh' not in result['zones']['other']['dhw_thermal_operands']
    assert 'recoverable_solar_system_gain_kwh' not in result['zones']['other']['monthly'][0]
    if layout == 'PAR':
        assert audit['recoverable_heat_receiving_zone_id'] == 'z'
        assert result['zones']['z']['monthly'][0]['recoverable_solar_system_gain_kwh'] == jan['recoverable_loss_kwh'] > 0


def test_distributed_method1_zero_draw_keeps_solar_pump_with_owner():
    from backend import penb_monthly_balance as monthly

    building = distributed_monthly_method1_building()
    source = building['solar_thermal_method1']['method1']
    for point in source['test_points']:
        point['solar_output_kwh'] = 0
    source['periods'][0].update(dhw_need_kwh=0, nominal_backup_auxiliary_kwh=0, nominal_backup_losses_kwh=0)
    for zone in building['zones'].values():
        zone['services']['dhw']['drawn_l'][0] = 0
    result = monthly.calculate_building(monthly.Building.model_validate(building))
    audit = result['solar_thermal_method1_audit']
    assert audit['zero_demand_flow_owner_zone_id'] == 'z'
    assert audit['zero_demand_flow_months'] == [1]
    jan = audit['method1']['periods'][0]
    assert result['zones']['z']['dhw_thermal_operands']['solar_auxiliary_electricity_kwh'][0] == jan['solar_auxiliary_kwh'] > 0
    assert result['zones']['other']['dhw_thermal_operands']['solar_auxiliary_electricity_kwh'][0] == 0


def test_distributed_method1_rejects_partial_eq12_coverage_and_undocumented_distribution():
    from copy import deepcopy

    from backend import penb_monthly_balance as monthly

    building = distributed_monthly_method1_building()
    installation = building['solar_thermal_method1']
    basis = installation.pop('zonal_distribution_basis')
    with pytest.raises(ValueError, match='doložený rozpis'):
        monthly.Building.model_validate(building)
    installation['zonal_distribution_basis'] = basis
    building['zones']['unserved'] = deepcopy(building['zones']['other'])
    building['shared_heating_transfer']['unserved'] = deepcopy(building['shared_heating_transfer']['other'])
    with pytest.raises(ValueError, match='všechny odběrné zóny TV'):
        monthly.Building.model_validate(building)
