"""Disjoint common detailed DHW network and independent future receiver."""
from copy import deepcopy

import numpy as np
import pytest

from backend import penb_cooling_generation as generation
from backend import penb_fitout_heat_water as water
from backend.penb_active_ahu_models import digest
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_calc import classification
from backend.penb_assessment_models import SharedDetailedDhwScope
from backend.penb_dhw_distribution import Distribution
from backend.penb_future_fitout import FutureFitout
from test_penb_cooling_heat_allocation import design, recipient
from test_penb_cooling_heat_multi_dhw import install_future_headers
from test_penb_pipeline_technologies import basis
from test_penb_shared_cooling_heat_reuse import _context


def shared_context(tmp_path, monkeypatch):
    cfg, compiled, base, _, _, _ = _context(tmp_path, monkeypatch)
    proof = basis('one detailed Z1/Z2 DHW network beside independent future Z3')
    services = compiled['services']
    install_future_headers(cfg, services)
    raw = cfg.zones['Z2'].future_fitout.model_dump(mode='json')
    raw['services']['dhw'] = dict(status='specified', source_basis=proof)
    cfg.zones['Z2'].future_fitout = FutureFitout.model_validate(raw)
    services['zones']['Z2']['future_fitout'] = cfg.zones['Z2'].future_fitout.model_dump(mode='json')
    cfg.hot_water.storage_l = 100.
    cfg.hot_water.storage_loss_wh_l_day = 2.5
    cfg.hot_water.pipe_length_m = 12.
    aux = cfg.zones['Z3'].future_fitout.services['dhw'].dhw_design.auxiliary.model_copy(
        update=dict(pump_rated_power_w=20., regulation_power_w=0., operation='continuous', operating_fraction=.5))
    cfg.hot_water.shared_detailed_scope = SharedDetailedDhwScope(source_basis=proof,
        existing_zone_ids=['Z1'], future_zone_ids=['Z2'], reference_circulation_auxiliary=aux)
    cfg.dhw_distribution = Distribution(method='EN-15316-3:2017-explicit-dhw-distribution', source_basis=proof,
        hot_water_c=55., specific_heat_kwh_kgk=.001163, water_density_kg_m3=990.,
        circulation=[dict(id='loop12', length_m=12., linear_transmittance_w_mk=.2, ambient_c=20.,
            recoverable_fraction=0., operating_hours=.5, mean_water_c=55., off_mean_water_c=30.)],
        stubs=[dict(id='tap12', length_m=1., source_basis=proof, water_volume_m3=.001,
            taps_per_hour=[1. if k % 4 else 0. for k in range(8760)], ambient_c=20., recoverable_fraction=0.)],
        pump=dict(source_basis=proof, electrical_power_w=20., operating_hours=.5,
            to_water_fraction=.5, to_room_fraction=0.))
    services['shared_detailed_dhw_scope'] = water.shared_dhw_handoff(cfg)
    raw = base.model_dump(mode='json')
    raw['ahu']['actual']['services_sha256'] = digest(services)
    base = ActiveSystems.model_validate(raw)
    compiled['configuration_sha256'] = digest(cfg.model_dump(mode='json'))
    return cfg, compiled, base


def test_detailed_common_and_independent_future_DHW_receive_one_rejection_book(tmp_path, monkeypatch, record_property):
    cfg, compiled, base = shared_context(tmp_path, monkeypatch)
    services = compiled['services']
    baseline = coupled_systems(compiled['actual'], services, cfg, active_systems=base, compiled=compiled)
    raw = base.model_dump(mode='json')
    raw['cooling_heat_allocation'] = design('DHW_first_need_proportional', recipients=[
        recipient('dhw', 'building_DHW_header', .8), recipient('dhw', 'future_DHW:Z3', .8)])
    selected = ActiveSystems.model_validate(raw)
    inputs = (cfg.model_dump_json(), selected.model_dump_json(), deepcopy(services))
    calls = 0
    original = generation.calculate

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(generation, 'calculate', counted)
    case = coupled_systems(compiled['actual'], services, cfg, active_systems=selected, compiled=compiled)
    assert calls == 8760 * case['recoverable_loss_iterations']
    assert case['thermal'] == baseline['thermal']
    assert case['current_ahu_result'] == baseline['current_ahu_result']
    book, old = case['systems'], baseline['systems']
    ownership = book['cooling_heat_allocation']['DHW_recipient_ownership']
    assert ownership['building_DHW_header'] == dict(zone_ids=['Z1', 'Z2'],
        demand_boundary='common_generator_header_after_distribution_and_pump_heat', detailed_distribution=True)
    assert ownership['future_DHW:Z3'] == dict(zone_ids=['Z3'],
        demand_boundary='future_generator_header_after_owned_losses', detailed_distribution=False)
    assert 'dhw' not in book['fitout_heat_water_by_zone'].get('Z2', {})
    assert set(book['shared_detailed_dhw']['by_zone']) == {'Z1', 'Z2'}
    for zid in ('Z1', 'Z2'):
        assert book['shared_detailed_dhw']['by_zone'][zid]['draw_l'] == pytest.approx(sum(services['zones'][zid]['dhw_l']))
    total_used = np.zeros(2)
    total_gas_saved = total_delivered = total_primary = 0.
    future_auxiliary = (.54 * 10. + 2.) * .5 / 1000.
    for k, row in enumerate(book['hourly']):
        # Same gross network losses and pump heat, whichever source supplies
        # the generator header. The unspecified Z3 has its own tank/pipe book.
        draw = sum(services['zones'][zid]['dhw_l'][k] for zid in ('Z1', 'Z2')) * 4.18 * 45. / 3600.
        circulation = .2 * 12. * (.5 * 35. + .5 * 10.) / 1000.
        stub = .001 * 990. * .001163 * 35. if k % 4 else 0.
        common = draw + 100. * 2.5 / 24000. + circulation + stub - .5 * .010
        litres = services['zones']['Z3']['dhw_l'][k]
        future = litres * 4.18 * 45. / 3600. + 40. * 7. / 24000. + (2. * 150. / 24000. if litres else 0.)
        physical = case['current_ahu_result']['detailed_device_records']['U1'][k]
        zones = case['thermal']['hourly'][k]['zones']
        extraction = sum(physical['coil_cooling_by_service_kwh'].values()) / .85
        extraction += max(0., -zones['Z1']['power_w']) / 850. + max(0., -zones['Z2']['power_w']) / (1000. * .85 * .85)
        outside = 10. if k % 24 < 8 else 30.
        rejected = extraction * (1. + (max(20., outside) - 7.) / (4. * 28.))
        used = min(common + future, .8 * rejected)
        split = np.array([common, future]) * used / (common + future)
        receipt = row['cooling_heat_allocation']
        for target, need, heat in zip(('building_DHW_header', 'future_DHW:Z3'), (common, future), split, strict=True):
            actual = receipt['recipients']['dhw:' + target]
            assert actual['original_need_kwh'] == pytest.approx(need, abs=1e-10)
            assert actual['useful_heat_kwh'] == pytest.approx(heat, abs=1e-8)
        assert abs(receipt['physical_heat_balance_residual_kwh']) < 1e-9
        saved = split[0] / .8 + split[1] / .88
        expected_water = (common - split[0]) / .8 + (future - split[1]) / .88 + used + .010 + future_auxiliary
        assert row['dhw_kwh'] == pytest.approx(expected_water, abs=1e-8)
        expected_delivery = old['hourly'][k]['delivered_kwh'] - saved + used
        expected_primary = old['hourly'][k]['nonrenewable_primary_kwh'] - saved
        assert row['delivered_kwh'] == pytest.approx(expected_delivery, abs=1e-8)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(expected_primary, abs=1e-8)
        total_used += split
        total_gas_saved += saved
        total_delivered += expected_delivery
        total_primary += expected_primary
    assert np.all(total_used > 0.)
    assert book['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(old['carrier_end_uses_kwh']['gas']['dhw'] - total_gas_saved)
    assert book['carrier_end_uses_kwh']['electricity']['dhw'] == pytest.approx((.010 + future_auxiliary) * 8760.)
    assert book['carrier_end_uses_kwh']['waste_heat_onsite']['dhw'] == pytest.approx(total_used.sum())
    assert book['auxiliary_by_end_use_kwh']['dhw'] == old['auxiliary_by_end_use_kwh']['dhw']
    assert book['annual_delivered_kwh'] == pytest.approx(total_delivered)
    assert sum(m['delivered_kwh'] for m in book['monthly']) == pytest.approx(total_delivered)
    assert book['annual_nonrenewable_primary_kwh'] == pytest.approx(total_primary)
    indicators = classification(book, dict(annual_delivered_kwh=10000., end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}), 120., reference_primary=14000., mean_u_actual=.4, mean_u_reference=.3)
    assert indicators['dhw']['actual'] == pytest.approx(book['end_uses']['dhw'] / 120.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx(total_primary / 120.)
    assert (cfg.model_dump_json(), selected.model_dump_json(), services) == inputs
    for key, value in dict(common_reused_kwh=total_used[0], independent_reused_kwh=total_used[1],
            gas_saved_kwh=total_gas_saved, source_calls=calls, coupling_passes=case['recoverable_loss_iterations']).items():
        record_property(key, value)


def test_specified_shared_tap_has_no_independent_future_header(tmp_path, monkeypatch):
    cfg, compiled, _ = shared_context(tmp_path, monkeypatch)
    assert set(water.future_dhw_header_ports(cfg, compiled['services'])) == {'future_DHW:Z3'}
