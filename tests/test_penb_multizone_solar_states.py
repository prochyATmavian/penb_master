"""Independent Fraction states for solar ownership across a massive partition.

Each case stops after two genuine free-floating steps. Expected eight-node
room matrices are authored here, without using the production matrix or
partition transformation. This is a numerical component test, not an annual
normative or whole-PENB acceptance claim.
"""
from fractions import Fraction as F
import sys

import numpy as np
import pytest

from backend import epb_building as kernel
from test_penb_solar_acceptance import solar_case, SOURCE_BASIS


def _fraction_solve(matrix, rhs):
    rows = [list(row) + [value] for row, value in zip(matrix, rhs)]
    size = len(rhs)
    for i in range(size):
        pivot = next(j for j in range(i, size) if rows[j][i])
        rows[i], rows[pivot] = rows[pivot], rows[i]
        divisor = rows[i][i]
        rows[i] = [value / divisor for value in rows[i]]
        for j in range(size):
            if j != i:
                factor = rows[j][i]
                rows[j] = [a - factor * b for a, b in zip(rows[j], rows[i])]
    return [row[-1] for row in rows]


def _expected(irradiance, glass):
    matrix = [[F(0) for _ in range(8)] for _ in range(8)]
    storage = [F(1), F(0), F(0), F(25, 4), F(25, 2), F(25, 2), F(25, 2), F(25, 4)]
    for i, value in enumerate(storage):
        matrix[i][i] += value

    def edge(a, b, conductance):
        matrix[a][a] += conductance
        matrix[b][b] += conductance
        matrix[a][b] -= conductance
        matrix[b][a] -= conductance

    edge(1, 2, F(4))
    edge(0, 2, F(5))
    edge(0, 7, F(15, 2))
    edge(2, 7, F(1539, 250))
    for a, b, conductance in [(3, 4, 36), (4, 5, 18), (5, 6, 18), (6, 7, 36)]:
        edge(a, b, F(conductance))
    matrix[0][0] += 15
    matrix[1][1] += 20
    previous = [F(20)] * 8
    solar = F(2) * glass * irradiance
    result = []
    for _ in range(2):
        rhs = [capacity * old for capacity, old in zip(storage, previous)]
        rhs[0] += 75 + solar / 10
        rhs[1] += 100
        rhs[2] += solar * F(9, 10) * F(2, 5)
        rhs[7] += solar * F(9, 10) * F(3, 5)
        state = _fraction_solve(matrix, rhs)
        stored = sum(capacity * (now - old) for capacity, now, old in zip(storage, state, previous))
        assert solar + 15 * (5 - state[0]) + 20 * (5 - state[1]) == stored
        result.append([float(value) for value in state])
        previous = state
    return result


def _physical(a, b, order):
    base = solar_case('window', 0, F(1, 10))
    zones = {}
    for zid in ('A', 'B'):
        zone = base.zones[0].model_copy(deep=True)
        zone.id = zid
        zone.floor_area_m2 = 1.
        zone.air_furniture_capacity_j_m2k = 3600.
        zone.air_capacity_wh_m3k = 1.
        zone.thermal_bridges_w_k = 0.
        zone.heating_capacity_w = zone.cooling_capacity_w = 0.
        zone.surfaces[0].id = zid + '-window'
        zone.surfaces[0].solar_plane = zid + 'plane'
        zone.surfaces[0].window_solar_transmittance = .324 if zid == 'A' else .27
        for hour in zone.hours:
            hour.temperature_c = 5.
            hour.airflow_m3_h = 15.
            hour.internal_gains_w = 0.
            hour.heating_enabled = hour.cooling_enabled = False
            hour.irradiation_w_m2 = {'Aplane': float(a), 'Bplane': float(b)}
        zones[zid] = zone
    raw = base.model_dump(mode='python')
    raw['zones'] = [zones[zid].model_dump(mode='python') for zid in order]
    raw['partitions'] = [dict(id='physical-shared-wall', zone_a='A', zone_b='B',
        kind='opaque', area_m2=3., resistance_m2k_w=1., capacity_j_m2k=120000.,
        mass_class='D', hci_a_w_m2k=2.5, hri_a_w_m2k=5.13,
        hci_b_w_m2k=2.5, hri_b_w_m2k=5.13, source_basis=SOURCE_BASIS)]
    return kernel.Building.model_validate(raw)


@pytest.mark.parametrize('a,b,order', [(0, 0, ('A', 'B')), (500, 0, ('A', 'B')),
    (0, 500, ('A', 'B')), (500, 0, ('B', 'A'))])
def test_two_genuine_steps_match_all_independent_room_states(monkeypatch, a, b, order):
    expected = {'A': _expected(F(a), F(81, 250)), 'B': _expected(F(b), F(27, 100))}
    physical = _physical(a, b, order)
    recorded, capture = [], {}
    original_lu, original_thermostat = kernel.splu, kernel.thermostat

    class Finished(Exception):
        pass

    def factor(matrix):
        actual = original_lu(matrix)

        class Factor:
            def solve(self, rhs):
                result = actual.solve(rhs)
                if np.asarray(rhs).ndim == 1:
                    capture['state'] = result.copy()
                return result

        return Factor()

    def thermostat(*args, **kwargs):
        power, temperatures, iterations = original_thermostat(*args, **kwargs)
        assert np.array_equal(power, np.zeros(2))
        recorded.append(capture['state'].copy())
        if len(recorded) == 2:
            raise Finished
        return power, temperatures, iterations

    monkeypatch.setattr(kernel, 'splu', factor)
    monkeypatch.setattr(kernel, 'thermostat', thermostat)
    with pytest.raises(Finished):
        kernel.calculate(physical, include_hourly=True)
    assert len(recorded) == 2
    for step, state in enumerate(recorded):
        for index, zid in enumerate(order):
            start = 2 + index * 7
            observed = state[[index, *range(start, start + 7)]]
            target = np.array(expected[zid][step])
            bound = 4096 * sys.float_info.epsilon * max(1., float(max(abs(target))))
            assert max(abs(observed - target)) <= bound
