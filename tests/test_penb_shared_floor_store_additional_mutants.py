"""Additional independent ownership and exact source-boundary mutants."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import penb_shared_floor_store as route
from backend import penb_shared_floor_store_acceptance as acceptance
from backend import penb_shared_constant_gas_proof as shared
from test_penb_shared_floor_store_components import specimen


@pytest.mark.parametrize('mutation', ['missing_floor_facts', 'wrong_controller', 'wrong_zone'])
def test_floor_and_placement_facts_are_required_not_inferred(specimen, mutation):
    c = specimen['configuration'].model_copy(deep=True)
    if mutation == 'missing_floor_facts': c.heating_emission_factor = None
    if mutation == 'wrong_controller': c.heating_emission_factor.controller = 'unspecified'
    if mutation == 'wrong_zone': c.pv.thermal_preheater.zone_id = 'unknown_room'
    with pytest.raises(ValueError):
        route.validate_configuration(c)


def test_physical_shared_source_ID_is_bound_to_its_current_dispatch(specimen):
    c, trace = specimen['configuration'], specimen['trace']
    systems = deepcopy(trace['residual_parent_systems'])
    systems['shared_heating_dhw_dispatch']['sources'][0]['id'] = 'different-device'
    with pytest.raises(ValueError, match='stejného jediného fyzického'):
        shared.verify(trace['configuration_without_preheater'], specimen['cases']['actual']['thermal'],
            trace['residual_services'], systems, c.shared_constant_gas_evidence)


def test_retained_central_loss_cannot_be_uniformly_assigned_when_all_original_water_is_zero(specimen):
    c, services = specimen['configuration'], deepcopy(specimen['compiled']['services'])
    systems = deepcopy(specimen['cases']['actual']['systems'])
    zeros = {z: [0.] * 8760 for z in c.zones}
    for z in c.zones: services['zones'][z]['dhw_l'] = zeros[z]
    systems['photovoltaic_thermal_store']['actual_dhw_l'] = zeros
    with pytest.raises(ValueError, match='zero_draw_central_loss_owner_is_not_defined'):
        acceptance._water_ownership(c, services, systems, specimen['trace'],
            c.shared_heating_dhw_supply.sources[0].dhw_performance)


@pytest.mark.parametrize('mutation', ['PV_record', 'store_record', 'raw_bool_clock'])
def test_no_actual_PV_store_or_invalid_raw_clock_can_be_accepted(specimen, mutation):
    cases = deepcopy(specimen['cases'])
    if mutation == 'PV_record':
        cases['reference']['systems']['photovoltaic_accounting'] = deepcopy(cases['actual']['systems']['photovoltaic_accounting'])
    if mutation == 'store_record':
        cases['reference']['systems']['photovoltaic_thermal_store'] = deepcopy(cases['actual']['systems']['photovoltaic_thermal_store'])
    if mutation == 'raw_bool_clock': cases['actual']['physical_input'].zones[0].hours[744].month = True
    report = acceptance.evaluate(specimen['configuration'], specimen['compiled'], cases)
    assert report['source_bound_hourly_factor_verified'] is False
    assert report['reasons']


def test_reference_pump_control_cannot_be_applied_twice(specimen):
    c = specimen['configuration']
    case = deepcopy(specimen['cases']['reference'])
    s = case['systems']
    # A coherent wrong source service row: gas is retained, but every source H
    # auxiliary contribution is reduced a second time. Independent shared
    # verification must still use the declared original hydraulic mean base.
    for row in s['hourly']:
        original_aux = .0136
        row['heating_kwh'] -= original_aux * (1. - .54)
    with pytest.raises(ValueError, match='hour1 H'):
        shared.verify(c, case['thermal'], specimen['compiled']['services'], s,
            c.shared_constant_gas_evidence, purpose='classification')


def ownership_specimen():
    """The frozen peer's two-interval source ports, zero-padded to8760.

    This verifies source ownership only; it is expressly not a MethodB
    temperature prediction. Remaining hours retain the documented central
    standby losses with zero taps, so the annual ownership is determined.
    """
    oracle = (Path(__file__).resolve().parents[1] / 'artifacts' / 'penb-shared-floor-store-2026-10-29' / 'independent-oracle001' / 'ownership_expected002.json')
    blob = oracle.read_bytes()
    assert hashlib.sha256(blob).hexdigest() == '2abdc515370f06197c5ac16f8417a909ffdace6e82dbbc7a7e40d390a6c5084e'
    expected = json.loads(blob)
    draws = {'A': [30., 0.] + [0.] * 8758, 'B': [0., 10.] + [0.] * 8758}
    shadow = {'A': [0.] * 8760, 'B': [0., 10.] + [0.] * 8758}
    supplied = [float(F(v['fraction'])) for v in expected['preheat_port_kWh']] + [0.] * 8758
    gas_by_zone = {z: [float(F(v['fraction'])) for v in expected['gas_kWh_by_interval_zone'][z]]
        + [float(F(1, 100) * F(3 if z == 'A' else 1, 4) / F(9, 10))] * 8758 for z in draws}
    gas = [math.fsum(gas_by_zone[z][n] for z in draws) for n in range(8760)]
    annual = {z: math.fsum(v) for z, v in gas_by_zone.items()}
    weights = {'A': .75, 'B': .25}
    water = SimpleNamespace(hot_c=50., cold_c=10., storage_l=100., storage_loss_wh_l_day=1.2,
        pipe_length_m=1., pipe_loss_wh_m_day=120.)
    configuration = SimpleNamespace(zones={'A': None, 'B': None}, hot_water=water)
    services = {'zones': {z: {'dhw_l': values} for z, values in draws.items()}}
    record = dict(actual_dhw_l=draws, residual_virtual_dhw_l=shadow,
        hourly=[dict(preheat_delivered_kwh=q) for q in supplied],
        actual_dhw_zone_source_allocation=dict(retained_central_loss_weights=weights,
            actual_annual_tapping_l_by_zone={'A': 30., 'B': 10.},
            allocated_annual_gas_input_by_zone_kwh=annual,
            retained_annual_central_tank_loss_kwh=43.8, retained_annual_continuous_pipe_loss_kwh=43.8))
    systems = dict(zones={z: {'dhw_generator_input_kwh': value} for z, value in annual.items()},
        photovoltaic_thermal_store=record,
        photovoltaic_accounting={'input': {'other_carriers_kwh': {'gas': {'dhw': gas}}}})
    trace = {'residual_services': {'zones': {z: {'dhw_l': value} for z, value in shadow.items()}}}
    return configuration, services, systems, trace, annual


def test_frozen_independent_original_owners_survive_complete_preheat_of_only_zone_A():
    c, services, systems, trace, expected = ownership_specimen()
    result = acceptance._water_ownership(c, services, systems, trace, .9)
    assert result['verified'] is True
    assert result['retained_central_loss_weights_from_original_tapping'] == {'A': .75, 'B': .25}
    assert result['independent_annual_gas_by_zone'] == pytest.approx(expected, abs=2e-9)


def test_virtual_residual_owner_mutant_keeps_all_global_totals_but_fails_zone_A():
    c, services, systems, trace, _ = ownership_specimen()
    audit = systems['photovoltaic_thermal_store']['actual_dhw_zone_source_allocation']
    total = math.fsum(v['dhw_generator_input_kwh'] for v in systems['zones'].values())
    audit['retained_central_loss_weights'] = {'A': 0., 'B': 1.}
    audit['allocated_annual_gas_input_by_zone_kwh'] = {'A': 0., 'B': total}
    systems['zones']['A']['dhw_generator_input_kwh'] = 0.
    systems['zones']['B']['dhw_generator_input_kwh'] = total
    assert math.fsum(v['dhw_generator_input_kwh'] for v in systems['zones'].values()) == total
    with pytest.raises(ValueError, match='shared_TV_original_loss_weight:A'):
        acceptance._water_ownership(c, services, systems, trace, .9)
