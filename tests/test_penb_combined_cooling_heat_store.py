"""Owned common H/DHW stock with source-controlled service attribution."""
from copy import deepcopy

import numpy as np
import pytest

from backend import penb_cooling_heat_store as reuse, penb_stratified_dhw as dhw
from backend import penb_cooling_generation as generation
from backend.penb_active_ahu_models import digest
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_calc import classification
from backend.penb_assessment_models import Generator, HotWater
from test_penb_cooling_heat_store import store, design
from test_penb_pipeline_technologies import basis
from test_penb_shared_cooling_heat_reuse import _context, _source_rows


def combined_store():
    raw = store().model_dump(mode='json')
    for h in raw['layout']['heaters_in_priority_order']:
        h['serves_heating'] = True
        if h['physical_source_id'] == 'recovered': h['on_c'] = 60.
        else: h['thermal_power_kw'] = 12.
    raw['layout']['heating_connection_layer'] = 2
    raw.update(method=dhw.COMBINED_METHOD, charge_control_basis=basis('explicit alternating source service controller'),
        charge_service_by_source={'gas': ['heating'] * 4380 + ['off'] * 4380,
            'rod': ['off'] * 4380 + ['dhw'] * 4380,
            'recovered': ['heating', 'dhw'] * 4380})
    return dhw.CombinedStoreInput.model_validate(raw)


def humidity_header():
    return dict(method='EN15316-1:2018-6.8.3-common-heating-humidity-header',
        source_basis=basis('documented common store outlet to room/AHU heating and U1 humidity reheat'),
        ahu_device_ids=['U1'], no_withdrawal_charge_service='heating')


@pytest.mark.parametrize('fault', ['missing', 'foreign', 'duplicate'])
def test_common_humidity_output_needs_its_own_physical_register(fault):
    spec=combined_store()
    if fault!='missing':
        raw=humidity_header();raw['ahu_device_ids']=['other'] if fault=='foreign' else ['U1','U1']
        if fault=='duplicate':
            with pytest.raises(ValueError):dhw.HeatingHumidityHeader.model_validate(raw)
            return
        spec.heating_humidity_header=dhw.HeatingHumidityHeader.model_validate(raw)
    with pytest.raises(ValueError):dhw.validate_heating_humidity_header(spec,{'U1'})


def combined_design(**updates):
    return design(method=reuse.COMBINED_METHOD, **updates)


def test_source_mode_and_zero_output_auxiliary_have_owned_services():
    spec = combined_store()
    bound, context = reuse.prepare(combined_design(), _source_rows(), spec)
    need = [0.] + [.4] * 8759
    heating = [0.] + [.2] * 8759
    book = dhw.evaluate(bound, need, heating_kwh=heating)['physical_book']
    result = reuse.finalize(context, book)
    assert result['hourly'][0]['committed_receiver_heat_kwh'] == 0.
    assert result['hourly'][0]['additional_reuse_electricity_by_service_kwh'] == dict(heating=.001, dhw=0.)
    sums = dict(heating=0., dhw=0.)
    for k, row in enumerate(result['hourly']):
        account = book['combined_source_service_accounting']['sources']['recovered']['intervals'][k]
        source_heat = {u: account['by_service'][u]['carrier_input_kwh'] for u in sums}
        total = sum(source_heat.values())
        assert total == pytest.approx(row['committed_receiver_heat_kwh'])
        expected = ({u:.001 * q / total for u,q in source_heat.items()} if total else
            dict(heating=.001 if not k % 2 else 0., dhw=.001 if k % 2 else 0.))
        assert row['additional_reuse_electricity_by_service_kwh'] == pytest.approx(expected, abs=1e-12)
        for u in sums: sums[u] += source_heat[u]
    assert all(v > 0. for v in sums.values())
    changed = deepcopy(book)
    changed['combined_source_service_accounting']['sources']['recovered']['intervals'][0]['storage_charge_service'] = 'dhw'
    with pytest.raises(ValueError, match='řídicímu rozpisu'): reuse.finalize(context, changed)


def test_common_stock_requires_its_method_and_explicit_source_control():
    spec = combined_store()
    with pytest.raises(ValueError): reuse.prepare(design(), _source_rows(), spec)
    raw = spec.model_dump(mode='json'); raw.pop('charge_control_basis'); raw.pop('charge_service_by_source')
    unspecified = dhw.CombinedStoreInput.model_validate(raw)
    with pytest.raises(ValueError, match='rozdělení nabíjení'): reuse.prepare(combined_design(), _source_rows(), unspecified)


def test_off_recovery_source_cannot_assign_auxiliary_to_no_function():
    spec = combined_store()
    spec.available_fraction['recovered'][0] = 0.
    spec.charge_service_by_source['recovered'][0] = 'off'
    bound, context = reuse.prepare(combined_design(), _source_rows(), spec)
    book = dhw.evaluate(bound, [0.] * 8760, heating_kwh=[0.] * 8760)['physical_book']
    with pytest.raises(ValueError, match='provozovanou technickou funkci'): reuse.finalize(context, book)


def test_native_common_heating_and_DHW_stock_keeps_one_source_and_service_book(tmp_path, monkeypatch, record_property):
    cfg, compiled, active, _, _, _ = _context(tmp_path, monkeypatch)
    cfg.combined_stratified_store = combined_store()
    cfg.combined_stratified_store.heating_humidity_header=dhw.HeatingHumidityHeader.model_validate(humidity_header())
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=1., distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    cfg.hot_water = HotWater(enabled=True, hot_c=50., cold_c=10., storage_l=200., pipe_length_m=0., generator=cfg.heating.model_copy(deep=True))
    need = [(0., .01, 3., .05, 1., 1., 1., 1.)[k % 8] for k in range(8760)]
    for zid, row in compiled['services']['zones'].items():
        row['dhw_l'] = [v * 3600. / (4.18 * 40.) if zid == 'Z1' else 0. for v in need]
    raw = active.model_dump(mode='json'); raw['ahu']['actual']['services_sha256'] = digest(compiled['services'])
    raw['cooling_heat_storage'] = combined_design()
    selected = ActiveSystems.model_validate(raw)
    compiled['configuration_sha256'] = digest(cfg.model_dump(mode='json'))
    inputs = cfg.model_dump_json(), selected.model_dump_json(), deepcopy(compiled['services'])
    calls = 0; original = generation.calculate

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(generation, 'calculate', counted)
    result = coupled_systems(compiled['actual'], compiled['services'], cfg, active_systems=selected, compiled=compiled)
    assert calls == 8760 * result['recoverable_loss_iterations']
    book = result['systems']; receipt = book['cooling_heat_storage']
    assert book['combined_store_heating_humidity_header']['ahu_device_ids'] == ['U1']
    expected = cfg.combined_stratified_store.model_copy(deep=True)
    expected.availability_basis = reuse.Design.model_validate(combined_design()).source_basis
    heat = []; humidity = []; electric_base = []; budgets = []
    for k, row in enumerate(receipt['hourly']):
        unit = result['current_ahu_result']['detailed_device_records']['U1'][k]
        rooms = result['thermal']['hourly'][k]['zones']
        removed = sum(unit['coil_cooling_by_service_kwh'].values()) / .85
        removed += max(0., -rooms['Z1']['power_w']) / 850. + max(0., -rooms['Z2']['power_w']) / (1000. * .85 * .85)
        outside = 10. if k % 24 < 8 else 30.
        electric = removed * (max(20., outside) - 7.) / (4. * 28.)
        rejected = removed + electric
        budgets.append(min(2., rejected * .4 * .8) / 2.)
        assert row['rejected_heat_kwh'] == pytest.approx(rejected, abs=1e-8)
        humidity.append(unit['coil_useful_heat_by_service_kwh']['humidity'] / .9)
        heat.append(sum(max(0., z['power_w']) for z in rooms.values()) / 1000. +
            sum(unit['coil_useful_heat_by_service_kwh'].values()) / .9)
        electric_base.append(electric + .006 + unit['steam_electricity_kwh'] + 95. * 800. / 3600000.)
    expected.available_fraction['recovered'] = budgets
    replay = dhw.evaluate(expected, need, heating_kwh=heat)
    target = replay['physical_book']; actual = book['combined_stratified_store']
    for left, right in zip(actual['hourly'], target['hourly'], strict=True):
        for key in ('dhw_output_kwh', 'heating_output_kwh', 'heater_input_kwh', 'signed_loss_kwh', 'stored_energy_change_kwh'):
            assert left[key] == pytest.approx(right[key], abs=1e-8)
        assert left['layer_temperatures_end_c'] == pytest.approx(right['layer_temperatures_end_c'], abs=1e-7)
    used = np.array([r['committed_receiver_heat_kwh'] for r in receipt['hourly']])
    gas = replay['carriers']['gas']
    electricity = np.asarray(electric_base) + replay['carriers']['electricity'] + replay['auxiliary'] + .001
    delivered = gas + electricity + used
    primary = gas + 2.1 * electricity
    by_service = target['combined_source_service_accounting']['sources']['recovered']['intervals']
    for k, row in enumerate(book['hourly']):
        assert row['delivered_kwh'] == pytest.approx(delivered[k], abs=1e-8)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(primary[k], abs=1e-8)
        qH = by_service[k]['by_service']['heating']['carrier_input_kwh']
        qW = by_service[k]['by_service']['dhw']['carrier_input_kwh']
        source = receipt['hourly'][k]
        assert qH + qW == pytest.approx(source['committed_receiver_heat_kwh'], abs=1e-8)
        aux = source['additional_reuse_electricity_by_service_kwh']
        assert aux['heating'] + aux['dhw'] == pytest.approx(.001, abs=1e-12)
        # Independently split the same common heating input between room/AHU
        # heating and humidity reheat, including both sets of auxiliaries.
        header_input=header_aux=water_input=water_aux=0.
        for entry in target['combined_source_service_accounting']['sources'].values():
            allocated=entry['intervals'][k]['by_service']
            header_input+=allocated['heating']['carrier_input_kwh']
            header_aux+=allocated['heating']['auxiliary_electricity_kwh']
            water_input+=allocated['dhw']['carrier_input_kwh']
            water_aux+=allocated['dhw']['auxiliary_electricity_kwh']
        q=qH+qW
        extra_H=.001*qH/q if q else (.001 if not k%2 else 0.)
        extra_W=.001-extra_H
        fraction=humidity[k]/heat[k] if heat[k] else 0.
        unit=result['current_ahu_result']['detailed_device_records']['U1'][k]
        cold_source=row['ahu_cooling_humidity_by_unit']['U1']['shared_cooling_source']
        total_cold=cold_source['source_extraction_kwh']
        latent_electricity=cold_source['source_electricity_kwh']*(unit['coil_cooling_by_service_kwh']['humidity']/.85)/total_cold if total_cold else 0.
        assert row['heating_kwh']==pytest.approx((header_input+header_aux+extra_H)*(1.-fraction),abs=1e-8)
        assert row['humidity_kwh']==pytest.approx((header_input+header_aux+extra_H)*fraction+
            unit['steam_electricity_kwh']+latent_electricity,abs=1e-8)
        assert row['dhw_kwh']==pytest.approx(water_input+water_aux+extra_W,abs=1e-8)
    water_reuse = sum(r['by_service']['dhw']['carrier_input_kwh'] for r in by_service)
    heat_reuse = sum(r['by_service']['heating']['carrier_input_kwh'] for r in by_service)
    ledger = book['carrier_end_uses_kwh']['waste_heat_onsite']
    assert ledger['dhw'] == pytest.approx(water_reuse)
    assert ledger['heating'] + ledger['humidity'] == pytest.approx(heat_reuse)
    assert sum(ledger.values()) == pytest.approx(used.sum())
    assert heat_reuse > 0. and water_reuse > 0.
    assert book['annual_delivered_kwh'] == pytest.approx(delivered.sum())
    assert sum(m['delivered_kwh'] for m in book['monthly']) == pytest.approx(delivered.sum())
    assert book['annual_nonrenewable_primary_kwh'] == pytest.approx(primary.sum())
    indicators = classification(book, dict(annual_delivered_kwh=10000., end_uses={u:1000. for u in book['end_uses']},
        zones={z:dict(cooling_kwh=1000.) for z in cfg.zones}), 120., reference_primary=14000., mean_u_actual=.4, mean_u_reference=.3)
    assert indicators['delivered']['actual'] == pytest.approx(delivered.sum() / 120.)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx(primary.sum() / 120.)
    assert (cfg.model_dump_json(), selected.model_dump_json(), compiled['services']) == inputs
    for key, value in dict(reused_heating_header_kwh=heat_reuse, reused_DHW_kwh=water_reuse,
            source_calls=calls, coupling_passes=result['recoverable_loss_iterations'],
            primary_kwh=primary.sum()).items(): record_property(key, value)
