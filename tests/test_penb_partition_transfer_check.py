from types import SimpleNamespace
import numpy as np
import pytest

from backend import penb_partition_transfer_check as check
from test_epb_building import analytic_case


def test_opening_steady_and_step_uses_previous_neighbour_and_zone_orientation():
    p = SimpleNamespace(id='door', zone_a='A', zone_b='B', kind='window', area_m2=5.,
                        resistance_m2k_w=.5, capacity_j_m2k=0., hci_a_w_m2k=3., hri_a_w_m2k=1.,
                        hci_b_w_m2k=6., hri_b_w_m2k=2.)
    case = SimpleNamespace(partitions=[p], zones=[SimpleNamespace(id=key, initial_temperature_c=10.) for key in 'AB'])
    replay = check.PartitionReplay(case)
    first = replay.step([20., 10.], [20., 10.], [0., 0.])
    assert np.allclose(first[:, 0], [100./6, 10.])
    assert np.allclose(first[:, 1], [10., 10.])
    for _ in range(80):
        result = replay.step([20., 10.], [20., 10.], [0., 0.])
    watts = 5 * 10 / (1/4 + .5 + 1/8)
    assert result[:, 2] == pytest.approx([-watts, watts])
    assert result[:, 3] == pytest.approx([-watts, watts])
    assert result[:, 4].tolist() == [0., 0.]


def test_annual_acceptance_rejects_a_wrong_single_hour_even_if_annual_heat_identical(monkeypatch):
    case = analytic_case(heat_b=0, cool_b=0, wall_capacity=105000)
    case.partition_coupling = 'annex_d_previous_surface'
    case.zones[1].unconditioned = True
    native = check.epb_building.calculate(case, include_hourly=True)
    monkeypatch.setattr(check.epb_building, 'calculate', lambda *args, **kwargs: native)
    report = check.verify(case)
    assert report['transfer_verified'] and report['heated_unheated'] == 1
    contact = native['partition_hourly'][-1][0]
    contact['copies'][0]['incoming_boundary_w'] += .1
    failed = check.verify(case)
    assert failed['status'] == 'failed' and not failed['transfer_verified']
    assert failed['maximum_errors']['boundary_w'] == pytest.approx(.1)
    contact['copies'].pop()
    with pytest.raises(ValueError, match='incomplete'):
        check.verify(case)


def test_other_method_cannot_receive_a_pass():
    report = check.verify(analytic_case())
    assert report['status'] == 'outside_scope' and not report['transfer_verified']
