"""EN15316-1 ordered residual handoff to an existing heat-led CHP source."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from backend import penb_chp_annual as chp, penb_cooling_heat_allocation as allocation
from backend import penb_cooling_generation as generation
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_calc import classification
from test_penb_chp_annual import profile
from test_penb_chp_national import policy
from test_penb_cooling_heat_allocation import design, recipient
from test_penb_pipeline_technologies import basis
from test_penb_shared_cooling_heat_reuse import _context


def order():
    return dict(system_id='authored-annual-CHP', source_basis=basis('authored heat-reuse then CHP then boiler controller'),
        sequence='cooling_heat_before_CHP_before_installed_backup')


@pytest.mark.parametrize('fault', ['missing_order', 'wrong_source', 'absent_source', 'wrong_sequence', 'missing_evidence'])
def test_no_implicit_or_foreign_CHP_priority(fault):
    raw = design(following_chp=order())
    plant = SimpleNamespace(system_id='authored-annual-CHP')
    if fault == 'missing_order': raw.pop('following_chp')
    elif fault == 'wrong_source': plant.system_id = 'other'
    elif fault == 'absent_source': plant = None
    elif fault == 'wrong_sequence': raw['following_chp']['sequence'] = 'CHP_first'
    else: raw['following_chp'].pop('source_basis')
    with pytest.raises(ValueError): allocation.following_chp_evidence(raw, plant)


def test_no_CHP_keeps_existing_design_bytes_and_allocation_unchanged():
    raw = design()
    parsed = allocation.Design.model_validate(raw)
    assert 'following_chp' not in parsed.model_dump(mode='json')
    assert allocation.following_chp_evidence(parsed, None) is None


def test_reused_heat_then_CHP_then_backup_has_one_hourly_resource_book(tmp_path, monkeypatch, record_property):
    cfg, compiled, base, _, needs, _ = _context(tmp_path, monkeypatch)
    baseline = coupled_systems(compiled['actual'], compiled['services'], cfg, active_systems=base, compiled=compiled)
    source = profile(compiled['actual'], compiled['services'], net=True)
    raw_source = source.model_dump(mode='json')
    raw_source.update(availability=[k % 5 != 0 for k in range(8760)], heat_service_priority=['dhw', 'humidity', 'heating'])
    product = raw_source['profile']
    product.update(minimum_continuous_thermal_output_kw=.0001, location='EXT', recoverable_zone_id=None)
    product['standby'].update(standing_heat_loss_kw=0., pilot_thermal_input_kw=0., auxiliary_power_kw=0.)
    for key, power in [('chp100_sup0', .3), ('chp100_sup100', .6)]:
        product[key].update(thermal_output_kw=power, electric_output_kw=.5 * power,
            thermal_efficiency=.6, electric_efficiency=.3, auxiliary_power_kw=None, overall_net_efficiency=None)
    source = chp.AnnualCHP.model_validate(raw_source)
    raw_policy = policy().model_dump(mode='json')
    raw_policy.update(zero_output_reference_heat_weights=dict(heating=1., dhw=1., humidity=1.),
        zero_output_reference_heat_basis=basis('explicit zero-output service weights'))
    national = type(policy()).model_validate(raw_policy)
    raw = base.model_dump(mode='json')
    raw.update(chp={'actual': source.model_dump(mode='json')}, chp_national={'actual': national.model_dump(mode='json')},
        chp_backup={'actual': dict(heating='base_heating_source', humidity='base_heating_source', dhw='base_DHW_source',
            source_basis=basis('explicit installed boiler backup for all three thermal services'))},
        cooling_heat_allocation=design('DHW_first_need_proportional', recipients=[recipient('dhw', 'building_DHW_header', .8)],
            following_chp=order(), auxiliary_electricity_kwh={'dhw': [.001] * 8760}))
    selected = ActiveSystems.model_validate(raw)
    inputs = (selected.model_dump_json(), cfg.model_dump_json(), deepcopy(compiled['services']))
    cooling_calls = 0
    heat_requests = []
    old_cooling, old_chp = generation.calculate, chp.calculate_annual_chp

    def count_cooling(*args, **kwargs):
        nonlocal cooling_calls
        cooling_calls += 1
        return old_cooling(*args, **kwargs)

    def count_chp(*args, **kwargs):
        heat_requests.append(deepcopy(kwargs['generator_heat_by_service']))
        return old_chp(*args, **kwargs)

    monkeypatch.setattr(generation, 'calculate', count_cooling)
    monkeypatch.setattr(chp, 'calculate_annual_chp', count_chp)
    result = coupled_systems(compiled['actual'], compiled['services'], cfg, active_systems=selected, compiled=compiled)
    assert result['thermal'] == baseline['thermal']
    assert result['current_ahu_result'] == baseline['current_ahu_result']
    passes = result['recoverable_loss_iterations']
    assert cooling_calls == 8760 * passes
    assert len(heat_requests) == 2 * passes  # existing thermal probe and committed electric-bus pass
    # A loss-coupling pass has its own thermal state. Its thermal probe and
    # committed electricity pass must consume exactly the same heat request;
    # different coupling passes need not have identical intermediate states.
    assert all(probe == committed for probe, committed in zip(heat_requests[::2], heat_requests[1::2], strict=True))
    final_request = heat_requests[-1]
    book = result['systems']
    physical = book['CHP_annual_physical']
    total_fuel = total_reused = total_backup = total_delivered = total_primary = 0.
    modes = set()
    for k, row in enumerate(book['hourly']):
        unit = result['current_ahu_result']['detailed_device_records']['U1'][k]
        room = result['thermal']['hourly'][k]['zones']
        extraction = sum(unit['coil_cooling_by_service_kwh'].values()) / .85
        extraction += max(0., -room['Z1']['power_w']) / 850. + max(0., -room['Z2']['power_w']) / (1000. * .85 * .85)
        outside = 10. if k % 24 < 8 else 30.
        compressor = extraction * (max(20., outside) - 7.) / (4. * 28.)
        reused = min(needs[k], .8 * (extraction + compressor))
        heating = sum(max(0., r['power_w']) for r in room.values()) / 1000. / .8
        heating += unit['coil_useful_heat_by_service_kwh']['heating'] / .9
        humidity = unit['coil_useful_heat_by_service_kwh']['humidity'] / .9
        demands = dict(dhw=needs[k] - reused, humidity=humidity, heating=heating)
        for use in demands: assert final_request[use][k] == pytest.approx(demands[use], abs=1e-8)
        generated = min(sum(demands.values()), .6) if k % 5 and sum(demands.values()) >= .0001 else 0.
        remaining = generated
        supplied = {}
        for use, need in demands.items():
            supplied[use] = min(need, remaining)
            remaining -= supplied[use]
        backup = {use: need - supplied[use] for use, need in demands.items()}
        fuel = generated / .6
        boiler = (backup['heating'] + backup['humidity']) / .95 + backup['dhw'] / .8
        gross_electricity = compressor + .006 + unit['steam_electricity_kwh'] + 95. * 800. / 3600000. + .001
        electricity = generated * .5
        expected_delivered = fuel + boiler + gross_electricity + reused
        expected_primary = fuel + boiler + 2.1 * max(0., gross_electricity - electricity)
        current = physical['hourly'][k]
        assert current['useful_heat_output_kwh'] == pytest.approx(generated, abs=1e-8)
        assert current['fuel_input_lhv_kwh'] == pytest.approx(fuel, abs=1e-8)
        assert current['gross_or_NET_product_electricity_kwh'] == pytest.approx(electricity, abs=1e-8)
        assert current['backup_heat_required_kwh'] == pytest.approx(sum(backup.values()), abs=1e-8)
        for use in demands:
            assert physical['CHP_heat_by_service_kwh'][use][k] == pytest.approx(supplied[use], abs=1e-8)
        assert row['delivered_kwh'] == pytest.approx(expected_delivered, abs=1e-8)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(expected_primary, abs=1e-8)
        total_fuel += fuel
        total_reused += reused
        total_backup += boiler
        total_delivered += expected_delivered
        total_primary += expected_primary
        if reused > 0.: modes.add('reuse')
        if generated > 0.: modes.add('CHP')
        if boiler > 0.: modes.add('backup')
        if not k % 5: modes.add('CHP_unavailable')
    assert modes == {'reuse', 'CHP', 'backup', 'CHP_unavailable'}
    assert physical['annual']['fuel_input_lhv_kwh'] == pytest.approx(total_fuel)
    assert book['carrier_end_uses_kwh']['gas'] == pytest.approx({use: sum(
        (physical['CHP_heat_by_service_kwh'][use][k] / .6 +
         (final_request[use][k] - physical['CHP_heat_by_service_kwh'][use][k]) / (.8 if use == 'dhw' else .95))
        for k in range(8760)) if use in final_request else 0. for use in book['carrier_end_uses_kwh']['gas']})
    assert sum(book['carrier_end_uses_kwh']['gas'].values()) == pytest.approx(total_fuel + total_backup)
    assert book['carrier_end_uses_kwh']['waste_heat_onsite']['dhw'] == pytest.approx(total_reused)
    assert book['annual_delivered_kwh'] == pytest.approx(total_delivered)
    assert sum(m['delivered_kwh'] for m in book['monthly']) == pytest.approx(total_delivered)
    assert book['annual_nonrenewable_primary_kwh'] == pytest.approx(total_primary)
    indicators = classification(book, dict(annual_delivered_kwh=10000., end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}), 120., reference_primary=14000., mean_u_actual=.4, mean_u_reference=.3)
    assert indicators['delivered']['actual'] == pytest.approx(total_delivered / 120.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx(total_primary / 120.)
    assert (selected.model_dump_json(), cfg.model_dump_json(), compiled['services']) == inputs
    for key, value in dict(reused_kwh=total_reused, CHP_fuel_kwh=total_fuel, backup_fuel_kwh=total_backup,
            delivered_kwh=total_delivered, primary_kwh=total_primary, cooling_calls=cooling_calls,
            CHP_calls=len(heat_requests), coupling_passes=passes).items(): record_property(key, value)
