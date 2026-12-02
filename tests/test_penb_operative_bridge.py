"""Independent two-room circuit and restrictions on signed corrections."""
import csv
import gzip
import json
import math

import numpy as np
import pytest

from backend import epb_building, penb_bridge_coupling, penb_operative_bridge
from test_epb_building import BASIS, analytic_case
from test_penb_bridge_coupling import physibel_b17_request


def link(identifier, a, b, conductance):
    return penb_operative_bridge.Link(id=identifier, zone_a=a, zone_b=b,
        incremental_conductance_w_k=conductance, source_basis=BASIS)


def test_hourly_operative_couplings_satisfy_independent_circuit_and_conserve_heat():
    case = analytic_case(outside=5.).model_copy(update={'operative_bridge_links': [
        link('interior', 'Z1', 'Z2', 2.), link('exterior', 'Z1', None, 1.)]})
    result = epb_building.calculate(case, include_hourly=True)
    # T_op is fixed at 20/16, so the node shares of the bridge losses are
    # 11.5 W in Z1 and -4 W in Z2. Substituting T_air=2*T_op-T_surface gives
    # 55*T_surface1-5*T_surface2=988.5 and 55*T_surface2-5*T_surface1=804.
    assert len(result['hourly']) == 8760
    for row in result['hourly']:
        assert row['operative_bridge_w'] == pytest.approx({'interior': 8., 'exterior': 15.}, abs=1e-8)
        a, b = row['zones']['Z1'], row['zones']['Z2']
        assert a['air_temperature_c'] == pytest.approx(20.5375, abs=1e-8)
        assert b['radiant_temperature_c'] == pytest.approx(16.3875, abs=1e-8)
        assert (a['power_w'], b['power_w']) == pytest.approx((193.75, 82.75), abs=1e-8)
    audit = result['operative_bridge_audit']
    assert [row['annual_heat_from_zone_a_kwh'] for row in audit['links']] == pytest.approx([8*8.76,15*8.76])
    boundary = result['boundary_flow_audit']['annual']
    assert boundary['thermal_bridges_net_kwh'] == pytest.approx(-15*8.76)
    assert sum(boundary.values()) == pytest.approx(-276.5*8.76)
    assert result['annual_heating_need_kwh'] == pytest.approx(276.5*8.76)
    assert result['maximum_whole_zone_balance_error_w'] < 1e-7
    assert result['maximum_partition_balance_error_w'] < 1e-7
    assert result['monthly_zone_balance']['maximum_hourly_balance_error_w'] < 1e-7


def test_annual_varying_unequal_zones_with_independent_annex_e_bridge(tmp_path):
    source = physibel_b17_request()
    # Annex E unit excitations at a, b and outdoors give diagonal sums L_i.
    # Recover each pair from the three sums, independently of the production
    # fit. Subtract the surface paths in the same dimension system.
    diagonal = {run['id']: run['heat_flow_into_detail'][run['id']] for run in source['runs']}
    pairs = [('a', 'b'), ('a', 'out'), ('b', 'out')]
    plain = {tuple(sorted(p['boundaries'])): p['conductance_w_k'] for p in source['accounted_paths']}
    expected_g = []
    for first, second in pairs:
        other, = set(diagonal) - {first, second}
        gross = source['section_length_m'] * (diagonal[first] + diagonal[second] - diagonal[other]) / 2
        expected_g.append(gross - plain[first, second])

    case = analytic_case(heat_b=0, cool_b=0)
    case.zones[0].heating_capacity_w = 235.
    case.zones[0].cooling_capacity_w = 0.
    case.zones[1].air_furniture_capacity_j_m2k = 22000.
    case.zones[1].initial_temperature_c = 15.
    forcing = []
    for index, (ha, hb) in enumerate(zip(*(zone.hours for zone in case.zones), strict=True)):
        # 744 hours of December warm-up followed by the reporting year.
        k = (index - 744) % 8760
        hour = k % 24
        outside = 11. - 9.*math.cos(2*math.pi*k/8760) + 4.*math.sin(2*math.pi*(hour-9)/24)
        gain_a = 125. if 8 <= hour < 17 else 12.
        gain_b = 210. if 13 <= hour < 22 else 10.
        target = 20. if 6 <= hour < 22 else 17.
        ha.temperature_c = hb.temperature_c = outside
        ha.internal_gains_w, hb.internal_gains_w = gain_a, gain_b
        ha.heating_setpoint_c = target
        forcing.append((outside, gain_a, gain_b, target))
    zone_id = {'a': 'Z1', 'b': 'Z2', 'out': None}
    fitted = penb_bridge_coupling.calculate(source)
    case.operative_bridge_links = [link('-'.join(row['boundaries']),
        *(zone_id[key] for key in row['boundaries']), row['incremental_conductance_w_k'])
        for row in fitted['pair_conductances']]
    case = epb_building.Building.model_validate_json(case.model_dump_json())
    native = epb_building.calculate(case, include_hourly=True)

    # Oracle: the massless wall reduces to its two faces with 5 W/K between
    # them. Solve the four scalar heat balances for air A, air B and the two
    # faces. The one-face radiant temperatures equal those face temperatures.
    # The solver receives neither production temperatures nor its fitted Lij.
    g_ab, g_ao, g_bo = expected_g
    storage = np.array([200000., 440000.]) / 3600
    operative_a = np.array([.5, 0., .5, 0.])

    def losses(temperature, outside):
        air_a, air_b, face_a, face_b = temperature
        ta, tb = (air_a + face_a)/2, (air_b + face_b)/2
        ab, ao, bo = g_ab*(ta-tb), g_ao*(ta-outside), g_bo*(tb-outside)
        wall = 5.*(face_a-face_b)
        conv_a, conv_b = 25.*(air_a-face_a), 25.*(air_b-face_b)
        return np.array([10.*(air_a-outside)+conv_a+(ab+ao)/2,
                         10.*(air_b-outside)+conv_b+(bo-ab)/2,
                         wall-conv_a+(ab+ao)/2, -wall-conv_b+(bo-ab)/2])

    matrix = np.column_stack([losses(unit, 0.) for unit in np.eye(4)])
    matrix[:2, :2] += np.diag(storage)
    controlled = matrix.copy()
    controlled[0] = operative_a
    outdoor_forcing = losses(np.zeros(4), 1.)
    previous = np.array([20., 15.])
    modes = dict(free=0, target=0, limited=0)
    errors = dict(air_k=0., operative_k=0., power_w=0., bridge_w=0., balance_w=0.)
    rows = []
    for index, (outside, gain_a, gain_b, target) in enumerate(forcing):
        rhs = np.array([gain_a, gain_b, 0., 0.]) - outside*outdoor_forcing
        rhs[:2] += storage*previous
        temperature = np.linalg.solve(matrix, rhs)
        power, mode = 0., 'free'
        if operative_a @ temperature < target:
            target_rhs = rhs.copy()
            target_rhs[0] = target
            temperature = np.linalg.solve(controlled, target_rhs)
            power, mode = float(matrix[0] @ temperature - rhs[0]), 'target'
            if power > 235.:
                power, mode = 235., 'limited'
                temperature = np.linalg.solve(matrix, rhs + [power, 0., 0., 0.])
        previous = temperature[:2].copy()
        if index < 744:
            continue
        modes[mode] += 1
        ta, tb = (temperature[:2] + temperature[2:])/2
        expected_flow = np.array([g_ab*(ta-tb), g_ao*(ta-outside), g_bo*(tb-outside)])
        actual = native['hourly'][index-744]
        za, zb = (actual['zones'][key] for key in ('Z1', 'Z2'))
        actual_flow = np.array([actual['operative_bridge_w']['-'.join(pair)] for pair in pairs])
        errors['bridge_w'] = max(errors['bridge_w'], float(np.max(abs(expected_flow-actual_flow))))
        errors['air_k'] = max(errors['air_k'], abs(za['air_temperature_c']-temperature[0]),
            abs(zb['air_temperature_c']-temperature[1]))
        errors['operative_k'] = max(errors['operative_k'], abs(za['operative_temperature_c']-ta),
            abs(zb['operative_temperature_c']-tb))
        errors['power_w'] = max(errors['power_w'], abs(za['power_w']-power), abs(zb['power_w']))
        errors['balance_w'] = max(errors['balance_w'], float(np.max(abs(matrix@temperature-rhs-[power,0,0,0]))))
        rows.append([index-743, outside, ta, tb, za['operative_temperature_c'], zb['operative_temperature_c'],
            power, za['power_w'], *expected_flow.tolist(), *actual_flow.tolist()])

    assert len(rows) == len(native['hourly']) == 8760
    assert all(count > 0 for count in modes.values())
    assert min(row[8] for row in rows) < 0 < max(row[8] for row in rows)
    assert max(errors.values()) < 1e-7
    annual = [math.fsum(row[column] for row in rows)/1000 for column in (8, 9, 10)]
    booked = native['operative_bridge_audit']['links']
    assert {row['id']: row['annual_heat_from_zone_a_kwh'] for row in booked} == pytest.approx(
        dict(zip(('-'.join(pair) for pair in pairs), annual)), abs=1e-8)
    assert native['boundary_flow_audit']['annual']['thermal_bridges_net_kwh'] == pytest.approx(-sum(annual[1:]), abs=1e-8)
    assert native['maximum_whole_zone_balance_error_w'] < 1e-7

    with gzip.open(tmp_path/'bridge-hourly.csv.gz', 'wt', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['hour', 'outdoor_c', 'expected_operative_a_c', 'expected_operative_b_c',
            'native_operative_a_c', 'native_operative_b_c', 'expected_heat_a_w', 'native_heat_a_w',
            'expected_a_to_b_w', 'expected_a_to_out_w', 'expected_b_to_out_w',
            'native_a_to_b_w', 'native_a_to_out_w', 'native_b_to_out_w'])
        writer.writerows(rows)
    summary = dict(hours=len(rows), maximum_absolute_errors=errors, modes=modes,
        incremental_conductance_w_k=expected_g, annual_signed_flow_kwh=annual,
        indoor_flow_w_range=[min(row[8] for row in rows), max(row[8] for row in rows)],
        scope='ISO 10211 Annex E reciprocal stationary increments in a simultaneous hourly thermal balance',
        input_sha256=native['input_sha256'], implementation_sha256=native['implementation_sha256'])
    (tmp_path/'bridge-summary.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf-8')


def test_signed_increment_is_kept_only_when_complete_conduction_is_passive():
    case = analytic_case()
    actual = case.model_copy(update={'operative_bridge_links': [link('offset', 'Z1', 'Z2', -1.)]})
    audit = epb_building.calculate(actual)['operative_bridge_audit']
    assert audit['links'][0]['annual_heat_from_zone_a_kwh'] == pytest.approx(-4*8.76)
    broken = case.model_copy(update={'operative_bridge_links': [link('offset', 'Z1', 'Z2', -10.)]})
    with pytest.raises(ValueError, match='ruší pasivitu'):
        epb_building.calculate(broken)


@pytest.mark.parametrize('method', ['uncoupled_iso52016','annex_d_iterated','annex_d_previous_surface'])
def test_non_simultaneous_methods_reject_the_extension(method):
    case = analytic_case().model_copy(update={'partition_coupling': method,
        'operative_bridge_links': [link('contact', 'Z1', 'Z2', 2.)]})
    with pytest.raises(ValueError, match='pouze v současném fyzikálním řešiči'):
        epb_building.calculate(case)
