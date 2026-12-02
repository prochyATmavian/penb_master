"""Non-circular fresh source leaf, including cancellation and stale books."""
from copy import deepcopy
import pytest

from backend import penb_shared_floor_store as leaf
from test_penb_shared_floor_store_components import specimen


def call(specimen, configuration=None, systems=None):
    return leaf.upstream_source_review(configuration or specimen['configuration'],
        specimen['cases']['actual']['thermal'], specimen['compiled']['services'],
        systems if systems is not None else specimen['cases']['actual']['systems'])


def test_leaf_fresh_source_book_has_no_other_room_returns_without_calling_scope_C5_store_or_PDE(specimen, monkeypatch):
    from backend import penb_solar_acceptance, penb_thermal_store_acceptance, penb_active_scope, epb_building
    def forbidden(*args, **kwargs):
        raise AssertionError('Non-circular source leaf must not call acceptance/scope/PDE')
    for module, function in ((penb_solar_acceptance, 'evaluate'), (penb_thermal_store_acceptance, 'evaluate'),
            (penb_active_scope, 'report'), (epb_building, 'calculate')):
        monkeypatch.setattr(module, function, forbidden)
    report = call(specimen)
    assert report['verified'], report['reasons']
    assert report['fresh_source_recalculated'] is True
    assert report['source_H_TV_book_verified'] is True
    assert report['other_recoverable_room_ports_verified_zero'] is True
    assert report['other_return_zone_hours_checked'] == 17520
    assert report['structural_zero_other_return_causes'] == dict(heating_distribution_fraction=0., central_DHW_fraction=0.)
    assert report['per_source_recoverable_channels_absent'] is True
    assert report['physical_source_id'] == 'AUTHORED_SHARED_GAS_30KW'
    for field in ('floor_method_accepted', 'PV_method_accepted', 'store_method_accepted',
            'upstream_thermal_method_accepted', 'whole_PENB_accepted', 'can_issue'):
        assert report[field] is False


@pytest.mark.parametrize('mutation', ['one_nonzero_return', 'opposite_zone_cancellation', 'hidden_source_channel'])
def test_leaf_rejects_other_returns_even_if_global_room_sum_is_zero(specimen, monkeypatch, mutation):
    trace = deepcopy(specimen['trace'])
    residual = trace['residual_parent_systems']
    if mutation in ('one_nonzero_return', 'opposite_zone_cancellation'):
        residual['recoverable_zone_kwh']['z'][0] = .01
    if mutation == 'opposite_zone_cancellation':
        residual['recoverable_zone_kwh']['z2'][0] = -.01
        assert sum(v[0] for v in residual['recoverable_zone_kwh'].values()) == 0.
    if mutation == 'hidden_source_channel':
        residual['shared_heating_dhw_dispatch']['sources'][0]['services']['heating']['equipment_calculation'] = {
            'recoverable_to_room_kwh': .01, 'other_return_kwh': -.01}
        assert sum(v[0] for v in residual['recoverable_zone_kwh'].values()) == 0.
    # Adversarial fresh-production trace, not a fake accepted receipt: this
    # isolates the zero-return guard after full current-book equality, so a
    # mere stale-book rejection cannot mask a missing cancellation check.
    monkeypatch.setattr(leaf, 'calculate_main', lambda *args, **kwargs:
        (specimen['cases']['actual']['systems'], trace))
    report = call(specimen)
    assert report['verified'] is False
    assert report['fresh_source_recalculated'] is True
    assert report['other_recoverable_room_ports_verified_zero'] is False
    wanted = ('nonempty_source_recovery_channel' if mutation == 'hidden_source_channel'
        else 'nonzero_other_room_return')
    assert wanted in report['reasons'][0]


def test_leaf_old_PASS_or_source_flag_cannot_accept_a_stale_current_book(specimen):
    systems = deepcopy(specimen['cases']['actual']['systems'])
    systems['end_uses']['dhw'] += .1
    systems['accepted'] = True
    systems['other_recoverable_room_ports_verified_zero'] = True
    report = call(specimen, systems=systems)
    assert report['verified'] is False
    assert report['reasons'] == ['shared_floor_source_leaf_stale_current_full_book']


def test_leaf_documented_physical_eta_H_mismatch_is_rejected_before_recalculation(specimen):
    configuration = specimen['configuration'].model_copy(deep=True)
    configuration.shared_heating_dhw_supply.sources[0].heating_performance = .91
    report = call(specimen, configuration=configuration)
    assert report['verified'] is False
    assert report['fresh_source_recalculated'] is False
    assert 'documented seasonal heating_performance' in report['reasons'][0]
