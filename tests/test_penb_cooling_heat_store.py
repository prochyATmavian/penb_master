"""Owned rejection budgets feed one existing stateful Method A port."""
from copy import deepcopy

import numpy as np
import pytest

from backend import penb_cooling_heat_store as reuse, penb_stratified_dhw as dhw
from backend import penb_cooling_generation as generation
from backend.penb_active_ahu_models import digest
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems, validate_sidecar
from backend.penb_assessment_calc import classification
from backend.penb_assessment_models import Generator, HotWater
from test_penb_pipeline_technologies import basis
from test_penb_shared_cooling_heat_reuse import _context, _source_rows
from test_penb_stratified_dhw import configuration
from test_penb_stratified_store15316 import heater


def store():
    raw = configuration().model_dump(mode='json')
    port = heater('recovered', 2, 2., False, True)
    raw['layout']['heaters_in_priority_order'].insert(0, port)
    raw['available_fraction']['recovered'] = [1.] * 8760
    raw['conversions']['recovered'] = dict(raw['conversions']['gas'], carrier='waste_heat_onsite',
        efficiency_to_store_ports=1., external_active_auxiliary_w=0.)
    return dhw.StoreInput.model_validate(raw)


def design(**updates):
    proof = basis('one declared recovery exchanger on one Method A tank')
    raw = dict(method=reuse.METHOD, source_system_id='U1', source_basis=proof, applicability_basis=proof,
        physical_store_id='one tank', heater_id='recovered', available_fraction=.4, utilization_efficiency=.8,
        available_supply_temperature_c=65., temperature_basis=proof,
        heat_availability_within_hour='source_declared_uniform_thermal_power', within_hour_basis=proof,
        boundary='one_declared_store_heater_no_compressor_point_change', transfer_losses_boundary='outside_conditioned_zones',
        auxiliary_boundary='declared_reuse_auxiliaries_outside_store_and_conditioned_zones',
        auxiliary_basis=proof, auxiliary_electricity_kwh=[.001] * 8760)
    raw.update(updates)
    return raw


def test_one_charge_is_stock_then_withdrawn_without_new_cooling():
    s = store()
    for layer in s.layout.store.layers_bottom_to_top: layer.loss_w_k = 0.
    gas = next(h for h in s.layout.heaters_in_priority_order if h.physical_source_id == 'gas')
    gas.on_c, gas.off_c = 45., 50.
    s.available_fraction['gas'] = s.available_fraction['rod'] = [0.] * 8760
    ports = _source_rows()
    for row in ports['detailed_device_source_records']['U1'][1:]:
        row.update(removed_heat_kwh=0., compressor_electricity_kwh=0., rejected_heat_kwh=0., total_electricity_kwh=0.)
    raw = design(available_fraction=1., auxiliary_electricity_kwh=[0.] * 8760)
    before = s.model_dump_json(), deepcopy(ports)
    bound, context = reuse.prepare(raw, ports, s)
    result = dhw.evaluate(bound, [0., .4] + [0.] * 8758)
    book = result['physical_book']
    receipt = reuse.finalize(context, book)
    assert bound.available_fraction['recovered'][:2] == [.5, 0.]
    assert receipt['hourly'][0]['stored_input_heat_kwh'] == pytest.approx(1.)
    assert receipt['hourly'][0]['simultaneous_DHW_heat_kwh'] == 0.
    assert book['hourly'][0]['dhw_output_kwh'] == 0.
    assert book['hourly'][1]['dhw_output_kwh'] == pytest.approx(.4)
    assert receipt['hourly'][1]['committed_receiver_heat_kwh'] == 0.
    assert book['hourly'][1]['heater_input_kwh'] == 0.
    assert book['closing_storage_kwh'] - book['opening_storage_kwh'] == pytest.approx(.6)
    assert result['carriers']['waste_heat_onsite'].sum() == pytest.approx(1.)
    assert book['mixed_stock_origin_diagnostic']['withdrawn_kwh_by_source']['recovered'] > 0.
    assert receipt['maximum_heat_balance_error_kwh'] < 1e-12
    cold = deepcopy(context)
    cold['design']['available_supply_temperature_c'] = 20.
    with pytest.raises(ValueError, match='teplota odpadního tepla'):
        reuse.finalize(cold, book)
    overdraw = deepcopy(context)
    overdraw['available_to_store_kwh'][0] = 0.
    with pytest.raises(ValueError, match='rozpočet'):
        reuse.finalize(overdraw, book)
    foreign = deepcopy(book)
    foreign['input']['layout']['store']['physical_store_id'] = 'other'
    with pytest.raises(ValueError, match='stejného fyzického zásobníku'):
        reuse.finalize(context, foreign)
    assert (s.model_dump_json(), ports) == before


@pytest.mark.parametrize('fault', ['wrong_store', 'missing_heater', 'double_conversion', 'duplicate_auxiliary', 'free_opening_stock'])
def test_foreign_or_duplicated_store_charge_is_rejected(fault):
    s = store(); raw = design()
    if fault == 'wrong_store': raw['physical_store_id'] = 'other'
    elif fault == 'missing_heater': raw['heater_id'] = 'missing'
    elif fault == 'double_conversion': s.conversions['recovered'].efficiency_to_store_ports = .8
    elif fault == 'duplicate_auxiliary': s.conversions['recovered'].external_active_auxiliary_w = 10.
    else: s.initialization.heater_id_by_layer[2] = 'recovered'
    with pytest.raises(ValueError): reuse.prepare(raw, _source_rows(), s)


def test_recovery_availability_follows_authored_subinterval_duration():
    s = store()
    s.draw_circulation_splits[1] = dhw.tank.DrawCirculationSplit(source_basis=basis('authored split'),
        first_duration_fraction=.25, draw_first=True,
        first_available_heat_kwh={'recovered':.5, 'gas':1., 'rod':0.})
    bound, _ = reuse.prepare(design(), _source_rows(), s)
    assert bound.draw_circulation_splits[1].first_available_heat_kwh == pytest.approx(
        {'recovered':.1, 'gas':1., 'rod':0.})


def test_receiver_capacity_and_installed_availability_bound_the_heat_budget():
    s = store()
    s.available_fraction['recovered'] = [.25] * 8760
    ports = _source_rows()
    for row in ports['detailed_device_source_records']['U1']:
        row.update(removed_heat_kwh=8., compressor_electricity_kwh=2., rejected_heat_kwh=10., total_electricity_kwh=2.)
    bound, context = reuse.prepare(design(available_fraction=1.), ports, s)
    assert context['available_to_store_kwh'] == [.5] * 8760
    assert bound.available_fraction['recovered'] == [.25] * 8760


def test_storage_sidecar_has_one_source_owner_and_preserves_default_source_model(tmp_path, monkeypatch):
    validate_sidecar('ventilation', {'cooling_heat_storage': design()})
    with pytest.raises(ValueError): validate_sidecar('heating', {'cooling_heat_storage': design()})
    _, _, base, _, _, _ = _context(tmp_path, monkeypatch)
    raw = base.model_dump(mode='json')
    assert 'cooling_heat_storage' not in raw
    raw['cooling_heat_storage'] = design(source_system_id='absent')
    with pytest.raises(ValueError): ActiveSystems.model_validate(raw)
    raw['cooling_heat_storage'] = design()
    from test_penb_cooling_heat_allocation import design as allocation_design
    raw['cooling_heat_allocation'] = allocation_design()
    with pytest.raises(ValueError): ActiveSystems.model_validate(raw)


def test_native_year_replays_owned_store_charge_and_single_module6_input(tmp_path, monkeypatch, record_property):
    cfg, compiled, active, _, _, _ = _context(tmp_path, monkeypatch)
    cfg.stratified_dhw_store = store()
    # The recovery controller can replenish standing loss without a tap.
    # Backup heaters retain their independently declared 55/60 °C hysteresis.
    cfg.stratified_dhw_store.layout.heaters_in_priority_order[0].on_c = 60.
    cfg.hot_water = HotWater(enabled=True, hot_c=50., cold_c=10., storage_l=200., pipe_length_m=0.,
        generator=Generator(kind='boiler', carrier='gas', performance=1., distribution_efficiency=1.,
            emission_efficiency=1., auxiliary_active_w=0.))
    need = [(0., .01, 3., .05, 1., 1., 1., 1.)[k % 8] for k in range(8760)]
    for zid, row in compiled['services']['zones'].items():
        row['dhw_l'] = [v * 3600. / (4.18 * 40.) if zid == 'Z1' else 0. for v in need]
    raw = active.model_dump(mode='json')
    raw['ahu']['actual']['services_sha256'] = digest(compiled['services'])
    raw['cooling_heat_storage'] = design()
    selected = ActiveSystems.model_validate(raw)
    compiled['configuration_sha256'] = digest(cfg.model_dump(mode='json'))
    inputs = (cfg.model_dump_json(), selected.model_dump_json(), deepcopy(compiled['services']))
    calls = 0
    original = generation.calculate

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(generation, 'calculate', counted)
    result = coupled_systems(compiled['actual'], compiled['services'], cfg, active_systems=selected, compiled=compiled)
    assert calls == 8760 * result['recoverable_loss_iterations']
    book = result['systems']; receipt = book['cooling_heat_storage']
    # Independent boundary replay: retain the closed Method A equations but
    # derive every heat budget directly from coil/terminal heat and rated EER.
    expected = cfg.stratified_dhw_store.model_copy(deep=True)
    expected.availability_basis = reuse.Design.model_validate(design()).source_basis
    compressor = []; gas_heating = []; electric_base = []; budgets = []
    for k, row in enumerate(receipt['hourly']):
        unit = result['current_ahu_result']['detailed_device_records']['U1'][k]
        rooms = result['thermal']['hourly'][k]['zones']
        removed = sum(unit['coil_cooling_by_service_kwh'].values()) / .85
        removed += max(0., -rooms['Z1']['power_w']) / 850. + max(0., -rooms['Z2']['power_w']) / (1000. * .85 * .85)
        outside = 10. if k % 24 < 8 else 30.
        electric = removed * (max(20., outside) - 7.) / (4. * 28.)
        rejected = removed + electric
        budget = min(2., rejected * .4 * .8)
        assert row['rejected_heat_kwh'] == pytest.approx(rejected, abs=1e-8)
        assert row['available_to_store_kwh'] == pytest.approx(budget, abs=1e-8)
        budgets.append(budget / 2.)
        compressor.append(electric)
        gas_heating.append((sum(max(0., z['power_w']) for z in rooms.values()) / 1000. / .8 +
            sum(unit['coil_useful_heat_by_service_kwh'].values()) / .9) / .95)
        electric_base.append(electric + .006 + unit['steam_electricity_kwh'] + 95. * 800. / 3600000.)
    expected.available_fraction['recovered'] = budgets
    replay = dhw.evaluate(expected, need)
    for actual, target in zip(book['stratified_dhw_store']['hourly'], replay['physical_book']['hourly'], strict=True):
        for key in ('dhw_output_kwh', 'heater_input_kwh', 'signed_loss_kwh', 'stored_energy_change_kwh'):
            assert actual[key] == pytest.approx(target[key], abs=1e-8)
        assert actual['layer_temperatures_end_c'] == pytest.approx(target['layer_temperatures_end_c'], abs=1e-7)
    assert book['stratified_dhw_store']['source_heat_totals_kwh'] == pytest.approx(replay['physical_book']['source_heat_totals_kwh'], abs=1e-7)
    used = np.array([r['committed_receiver_heat_kwh'] for r in receipt['hourly']])
    extra = np.asarray(electric_base) + replay['carriers']['electricity'] + replay['auxiliary'] + .001
    gas = np.asarray(gas_heating) + replay['carriers']['gas']
    delivered = gas + extra + used
    primary = gas + 2.1 * extra
    for k, row in enumerate(book['hourly']):
        assert row['delivered_kwh'] == pytest.approx(delivered[k], abs=1e-8)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(primary[k], abs=1e-8)
    assert receipt['annual']['stored_input_heat_kwh'] > 0.
    assert any(r['stored_input_heat_kwh'] > 0. and need[k] == 0. for k, r in enumerate(receipt['hourly']))
    assert any(r['rejected_heat_kwh'] == 0. and need[k] > 0. for k, r in enumerate(receipt['hourly']))
    assert book['carrier_end_uses_kwh']['waste_heat_onsite']['dhw'] == pytest.approx(used.sum())
    assert book['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(replay['carriers']['gas'].sum())
    assert book['annual_delivered_kwh'] == pytest.approx(delivered.sum())
    assert sum(m['delivered_kwh'] for m in book['monthly']) == pytest.approx(delivered.sum())
    assert book['annual_nonrenewable_primary_kwh'] == pytest.approx(primary.sum())
    indicators = classification(book, dict(annual_delivered_kwh=10000., end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}), 120., reference_primary=14000., mean_u_actual=.4, mean_u_reference=.3)
    assert indicators['delivered']['actual'] == pytest.approx(delivered.sum() / 120.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx(primary.sum() / 120.)
    assert (cfg.model_dump_json(), selected.model_dump_json(), compiled['services']) == inputs
    for key, value in dict(charged_kwh=receipt['annual']['stored_input_heat_kwh'],
            direct_correction_kwh=receipt['annual']['simultaneous_DHW_heat_kwh'], source_calls=calls,
            coupling_passes=result['recoverable_loss_iterations'], primary_kwh=primary.sum()).items(): record_property(key, value)
