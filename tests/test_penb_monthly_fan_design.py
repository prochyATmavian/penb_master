"""Independent Eq72 arithmetic and the public monthly project/PDF route."""
import copy
import math
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend import penb_monthly_balance as monthly, store
from backend.app import app
from test_penb import complete
from test_penb_reviewed_monthly import monthly_project_case, reviewed_monthly_body, zone


def fan_design(basis, months, *, pressure=False, variable=True):
    power = dict(method='per_fan_nominal_electrical_power', source_basis=basis,
                 electrical_power_w=100.)
    if pressure:
        power = dict(method='per_fan_pressure_and_efficiencies', source_basis=basis,
            pressure_difference_pa=500., motor_efficiency=.9, aerodynamic_efficiency=.8,
            transmission_efficiency=.95, control_efficiency=.98)
    design = dict(method='source_monthly_fan_operating_points', source_basis=basis,
        nominal_flow_m3_h=200., power=power,
        monthly_operating_points=months, auxiliary_electricity_kwh=[1.] * 12,
        thermal_boundary='heat_already_in_declared_thermal_inputs_or_not_recoverable')
    if variable:
        design['sfp_relative_curve'] = dict(source_basis=basis,
            function='source_declared_polynomial_ascending_powers',
            minimum_relative_flow=0., maximum_relative_flow=1., coefficients=[0., 0., 1.])
    else:
        design['constant_sfp_basis'] = basis
    return dict(source_basis=basis, count=2, control_factor=1.,
        flow_boundary='each_fan_moves_the_declared_mean_mechanical_flow', operating_design=design)


def case(*, pressure=False, variable=True):
    raw = zone().model_dump(mode='json')
    for month in raw['operation']:
        month['mechanical_flow_m3_h'] = 100.
    points = [[dict(flow_m3_h=50., hours=month['hours'] / 2),
               dict(flow_m3_h=150., hours=month['hours'] / 2)] for month in raw['climate']]
    raw['fans'] = fan_design(raw['parameter_basis'], points, pressure=pressure, variable=variable)
    raw['services'] = dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',
        heating=dict(source_basis=raw['parameter_basis'], carrier='gas', efficiency=.9,
            input_boundary='delivered_energy_net_calorific_value_for_fuels', auxiliary_electricity_kwh=[0.] * 12),
        dhw=None, lighting=None)
    return raw


def multiple_fans(fans):
    first = copy.deepcopy(fans)
    second = copy.deepcopy(fans)
    second['count'] = 1
    second['operating_design'].pop('sfp_relative_curve')
    second['operating_design']['constant_sfp_basis'] = fans['source_basis']
    for unit in (first, second):
        for points in unit['operating_design']['monthly_operating_points']:
            for point in points:
                point['flow_m3_h'] /= 2.
    return dict(method='independent_monthly_fan_systems', source_basis=fans['source_basis'], systems=dict(
        first=dict(source_basis=fans['source_basis'], monthly_flow_shares=[.5] * 12, fans=first),
        second=dict(source_basis=fans['source_basis'], monthly_flow_shares=[.5] * 12, fans=second)))


@pytest.mark.parametrize('pressure', [False, True])
@pytest.mark.parametrize('variable', [False, True])
def test_monthly_source_points_close_electricity_and_legal_reference(pressure, variable):
    raw = case(pressure=pressure, variable=variable)
    model = monthly.Zone.model_validate(raw)
    result = monthly.calculate(model)
    efficiency = .9 * .8 * .95 * .98
    power = 200. / 3600 * 500. / efficiency if pressure else 100.
    expected_annual = 0.
    for i, row in enumerate(result['fan_electricity']['monthly']):
        hours = raw['climate'][i]['hours']
        # q*dp/eta for each fan, with an independently specified relative SFP.
        energy = 2 * power * hours / 2 / 1000 * sum(
            (flow / 200.) ** (3 if variable else 1) for flow in (50., 150.))
        expected_annual += energy + 1.
        assert row['actual_kwh'] == pytest.approx(energy + 1.)
        assert row['fan_electricity_kwh'] == pytest.approx(energy)
        assert row['auxiliary_electricity_kwh'] == 1.
        assert row['transported_volume_per_fan_m3'] == 100. * hours
        assert row['reference_kwh'] == pytest.approx(2 * 1500 * .7 * 100. * hours / 3.6e6)
    assert result['fan_electricity']['actual_annual_kwh'] == pytest.approx(expected_annual)
    delivery = result['delivered_energy']['annual_carrier_kwh_by_service']['ventilation']['electricity']
    assert delivery == pytest.approx(expected_annual)
    assert result['delivered_energy']['annual_auxiliary_kwh_by_service']['ventilation'] == 12.
    assert monthly.Zone.model_validate(model.model_dump(mode='json')) == model
    legacy = copy.deepcopy(raw)
    legacy['fans'].pop('operating_design')
    legacy['fans']['specific_power_ws_m3'] = model.fans.specific_power_ws_m3
    old = monthly.calculate(monthly.Zone.model_validate(legacy))
    assert result['annual_heating_need_kwh'] == old['annual_heating_need_kwh']
    if variable:
        assert not math.isclose(expected_annual, old['fan_electricity']['actual_annual_kwh'])


def test_monthly_fan_points_validate_vacancy_and_do_not_repeat_duty_fraction():
    raw = case(variable=False)
    occupied = raw['operation'][0]
    raw['unoccupied_months'] = [dict(occupied, fraction=.5, mechanical_flow_m3_h=0.,
        heating_setpoint_c=12., source_basis=raw['profile_basis'],
        system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    raw['fans']['operating_design']['monthly_operating_points'][0] = [dict(flow_m3_h=100., hours=372.)]
    row = monthly.calculate(monthly.Zone.model_validate(raw))['fan_electricity']['monthly'][0]
    assert row['actual_kwh'] == pytest.approx(2 * 50 * .372 + 1.)
    assert row['mean_flow_m3_h'] == 50.
    assert row['reference_kwh'] == pytest.approx(2 * 1500 * .7 * 50. * 744 / 3.6e6)


@pytest.mark.parametrize(('change', 'message'), [
    ('flow', 'průměrnému mechanickému'),
    ('hours', 'délku měsíce'),
    ('rated', 'jmenovitý průtok'),
    ('double_control', 'podruhé'),
    ('sfp', 'Jmenovité SFP'),
    ('missing_basis', 'právě jednu'),
    ('extrapolation', 'mimo doloženou oblast'),
])
def test_monthly_fan_rejects_unowned_or_incompatible_operands(change, message):
    raw = case()
    design = raw['fans']['operating_design']
    if change == 'flow':
        raw['operation'][0]['mechanical_flow_m3_h'] = 80.
    elif change == 'hours':
        design['monthly_operating_points'][0][0]['hours'] = 500.
    elif change == 'rated':
        design['monthly_operating_points'][0][0]['flow_m3_h'] = 250.
    elif change == 'double_control':
        raw['fans']['control_factor'] = .7
    elif change == 'sfp':
        raw['fans']['specific_power_ws_m3'] = 900.
    elif change == 'missing_basis':
        design.pop('sfp_relative_curve')
    else:
        design['sfp_relative_curve']['minimum_relative_flow'] = .5
    with pytest.raises(ValueError, match=message):
        monthly.Zone.model_validate(raw)


@pytest.mark.parametrize('multiple', [False, True])
def test_monthly_fan_project_three_roles_and_rendered_working_penb(monkeypatch, tmp_path, multiple):
    from test_penb_declared_profiles import register_profile_source

    project, audit, raw, comparison, _ = monthly_project_case('monthly-fan-source-design')
    project = complete(project, dhw=dict(installed=False), ventilation=dict(
        mode='mechanical', details='Synthetic nominal fan and source operating points'))
    basis, source = register_profile_source(project, tmp_path, monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt', pages=1)
    selected = next(iter(comparison['actual']['zones']))
    actual = comparison['actual']['zones'][selected]
    example = case()
    actual.update(operation=example['operation'], fans=fan_design(
        basis, example['fans']['operating_design']['monthly_operating_points']))
    if multiple:
        actual['fans'] = multiple_fans(actual['fans'])
    classification = comparison['classification']['building']['zones'][selected]
    reference_fans = copy.deepcopy(actual['fans'])
    groups = [row['fans'] for row in reference_fans['systems'].values()] if multiple else [reference_fans]
    for group in groups:
        group.pop('operating_design')
        group.update(specific_power_ws_m3=1500., control_factor=.7)
    classification.update(operation=copy.deepcopy(actual['operation']), fans=reference_fans)
    comparison['requirement'] = copy.deepcopy(comparison['classification'])
    comparison['requirement_regime'] = 'existing_or_changed'
    project, body = reviewed_monthly_body(project, audit, comparison, basis)
    monkeypatch.setattr(store, 'get', lambda project_id: project)
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    url = '/api/projects/monthly-fan-source-design/penb/monthly-comparison'
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    expected = 2 * .1 * 8760 / 2 * (.25 ** 3 + .75 ** 3) + 12.
    reference_count = 2.
    if multiple:
        expected = 2 * .1 * 8760 / 2 * (.125 ** 3 + .375 ** 3) + .1 * 8760 / 2 * (.125 + .375) + 24.
        reference_count = 1.5
    assert result['actual']['delivered_energy']['annual_carrier_kwh_by_service']['ventilation']['electricity'] == pytest.approx(expected)
    assert result['actual']['delivered_energy']['annual_auxiliary_kwh_by_service']['ventilation'] == (24. if multiple else 12.)
    for role in ('classification', 'requirement'):
        book = result['references'][role]['building']['delivered_energy']
        assert book['annual_carrier_kwh_by_service']['ventilation']['electricity'] == pytest.approx(
            reference_count * 1500 * .7 * 100. * 8760 / 3.6e6)
    pdf = client.post(url + '/pdf', json=body)
    assert pdf.status_code == 200, pdf.text
    reader = PdfReader(BytesIO(pdf.content))
    assert len(reader.pages) >= 2
    pdf_text = '\n'.join(page.extract_text() for page in reader.pages).lower()
    nominal = '400,000' if multiple else '200,000'
    assert f'jmenovitý průtok {nominal} m³/h' in pdf_text
    corrupt = copy.deepcopy(body)
    corrupted_fans = corrupt['comparison']['actual']['zones'][selected]['fans']
    if multiple:
        corrupted_fans = corrupted_fans['systems']['first']['fans']
    corrupted_fans['operating_design']['power']['source_basis']['sha256'] = 'f' * 64
    assert client.post(url, json=corrupt).status_code == 422


def test_monthly_fan_units_preserve_separate_power_and_cover_zone_volume():
    raw = case()
    raw['fans'] = multiple_fans(raw['fans'])
    output = monthly.calculate(monthly.Zone.model_validate(raw))
    book = output['fan_electricity']
    assert set(book['systems']) == {'first', 'second'}
    for index, row in enumerate(book['monthly']):
        assert row['actual_kwh'] == pytest.approx(sum(
            unit['monthly'][index]['actual_kwh'] for unit in book['systems'].values()))
        assert row['reference_kwh'] == pytest.approx(
            1.5 * 1500. * .7 * 100. * raw['climate'][index]['hours'] / 3.6e6)
    raw['fans']['systems']['first']['monthly_flow_shares'][0] = .4
    with pytest.raises(ValueError, match='celý mechanický průtok'):
        monthly.Zone.model_validate(raw)


def test_monthly_fan_nameplate_must_match_calculated_design():
    from backend.penb_equipment_metadata import VentilationMetadata
    from backend.penb_monthly_project import _monthly_zone_equipment

    raw = case()
    basis = raw['parameter_basis']
    building = monthly.Building.model_validate(dict(
        method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={'z': raw}, partitions=[]))
    binding = dict(source_hashes={'fan': basis['sha256']})
    rating = {'z': VentilationMetadata(nominal_flow_m3_h=200., source_basis=basis)}
    result = _monthly_zone_equipment(building, rating, {}, binding)
    assert result['ventilation']['records']['z']['nominal_flow_m3_h'] == 200.
    derived = _monthly_zone_equipment(building, {}, {}, binding)
    assert derived['ventilation'] == result['ventilation']
    rating['z'].nominal_flow_m3_h = 250.
    with pytest.raises(ValueError, match='části G'):
        _monthly_zone_equipment(building, rating, {}, binding)
