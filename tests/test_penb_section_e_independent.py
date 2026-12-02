"""Independent reduced-circuit and preserved native observations for bounded E.

The closed-form checks are mathematical bookkeeping checks, not new normative
tolerances. The native ±0.005 MWh interval represents two-decimal printing only;
it is never a prescribed acceptance tolerance or proof of a unique vendor
algorithm. No production helper creates these expected values.
"""
import copy
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import re

import pytest

from backend import epb_building as thermal
from backend import penb_gain_attribution as gains


ROOT = Path(__file__).resolve().parents[1]
SOURCE_NAMES = ('people', 'equipment', 'lighting', 'applied_system_recoveries')
BASIS = dict(title='Independent one-capacitance heating circuit', edition='analytic backward Euler',
    locator='C=360000 J/K; outdoor conductance10 W/K; one massless adiabatic surface; operative equals air')
BASIS['sha256'] = hashlib.sha256(BASIS['locator'].encode()).hexdigest()
MONTH_HOURS = (744, 672, 744, 720, 744, 720, 744, 744, 720, 744, 720, 744)


def reduced_case(annual_gains_w):
    """The surface carries no flux/storage, hence this is exactly one RC ODE."""
    assert len(annual_gains_w) == 8760
    months = [12] * 744 + [month for month, length in enumerate(MONTH_HOURS, 1) for _ in range(length)]
    hours = [dict(month=month, hour_ending=n % 24 + 1, temperature_c=0.,
        irradiation_w_m2={'dummy': 0.}, heating_setpoint_c=20., cooling_setpoint_c=60.,
        heating_enabled=True, cooling_enabled=False, airflow_m3_h=10 / .34,
        internal_gains_w=annual_gains_w[(n - 744) % 8760]) for n, month in enumerate(months)]
    surface = dict(id='zero-flux-face', kind='opaque', boundary='adiabatic', area_m2=1.,
        resistance_m2k_w=1., capacity_j_m2k=0., mass_class='I', solar_absorptance=0.,
        window_solar_transmittance=0., solar_plane='dummy', hci_w_m2k=2.5,
        hri_w_m2k=5.13, hce_w_m2k=0., hre_w_m2k=0., sky_view=0.)
    zone = dict(id='Z1', name='Independent analytic storage circuit', method='EPB-Center-3.00-research',
        scope='single_zone_sensible_with_slab_and_internal_mass', source_basis=BASIS,
        solar_data_policy='nonnegative', floor_area_m2=10., air_furniture_capacity_j_m2k=36000.,
        air_capacity_wh_m3k=.34, internal_convective_fraction=1., solar_convective_fraction=1.,
        heating_convective_fraction=1., cooling_convective_fraction=1., heating_capacity_w=1e6,
        cooling_capacity_w=0., thermal_bridges_w_k=0., sky_temperature_difference_k=0.,
        initial_temperature_c=20., warmup_hours=744, surfaces=[surface], hours=hours)
    return thermal.Building.model_validate(dict(name='Independent section E circuit',
        method='EPB-Center-3.00-coupled-research', scope='coupled_zones_shared_partitions',
        source_basis=BASIS, zones=[zone]))


def source_services(people, equipment=None, lighting=None, infiltration_m3_h=0.):
    equipment = [0.] * 8760 if equipment is None else equipment
    lighting = [0.] * 8760 if lighting is None else lighting
    return dict(zones={'Z1': dict(hourly_gain_sources_w=dict(people=list(people), equipment=list(equipment),
        lighting=list(lighting), applied_system_recoveries=[0.] * 8760),
        base_internal_gains_w=[a + b + c for a, b, c in zip(people, equipment, lighting)],
        infiltration_flow_m3_h=infiltration_m3_h)})


def analytic_rc(annual_gains_w):
    """Independent scalar recurrence, no nodal matrix/production functions."""
    temperature = 20.
    answer = []
    for n in range(9504):
        gain = annual_gains_w[(n - 744) % 8760]
        previous = temperature
        free = (100. * previous + gain) / 110.
        power = max(0., 110. * 20. - 100. * previous - gain)
        temperature = (100. * previous + gain + power) / 110.
        assert temperature >= 20. - 1e-12
        if n >= 744:
            answer.append(dict(air_c=temperature, power_w=power,
                air_storage_kwh=100. * (temperature - previous) / 1000.,
                ventilation_loss_kwh=10. * temperature / 1000., free_air_c=free))
    return answer


@pytest.fixture(scope='module')
def pulse_result():
    pulse = [0.] * 8760
    pulse[23] = 1100.  # January1, hour ending24: explicitly crosses midnight.
    case = reduced_case(pulse)
    services = source_services(pulse)
    ledger = gains.build_source_ledger(case, case, services, {'Z1': [0.] * 8760})
    before_case, before_services = case.model_dump_json(), copy.deepcopy(services)
    actual = thermal.calculate(case, include_hourly=True)
    report = gains.calculate(case, actual, source_ledger=ledger, services=services)
    assert case.model_dump_json() == before_case
    assert services == before_services
    return pulse, actual, report


def test_rc_pulse_carries_storage_and_useful_heat_across_midnight(pulse_result):
    pulse, actual, report = pulse_result
    oracle = analytic_rc(pulse)
    for expected, row in zip(oracle, actual['hourly']):
        calculated = row['zones']['Z1']
        assert calculated['air_temperature_c'] == pytest.approx(expected['air_c'], rel=0, abs=1e-9)
        assert calculated['operative_temperature_c'] == pytest.approx(expected['air_c'], rel=0, abs=1e-9)
        assert calculated['power_w'] == pytest.approx(expected['power_w'], rel=0, abs=1e-7)
    assert oracle[23]['air_c'] == pytest.approx(310. / 11., rel=0, abs=1e-12)
    assert oracle[23]['air_storage_kwh'] > .8
    exact_actual = sum(row['power_w'] for row in oracle) / 1000.
    exact_without = 200. * 8760. / 1000.
    assert report['actual_heating_kwh'] == pytest.approx(exact_actual, rel=0, abs=1e-7)
    assert report['heating_without_interior_gains_kwh'] == pytest.approx(exact_without, rel=0, abs=1e-7)
    assert report['effective_interior_gains_kwh'] == pytest.approx(exact_without - exact_actual, rel=0, abs=1e-7)
    assert 0. < report['effective_interior_gains_kwh'] < 1.1
    day1, day2 = report['zones'][0]['daily'][:2]
    assert day1['gross_internal_and_system_kwh'] == pytest.approx(1.1, rel=0, abs=1e-12)
    assert day2['gross_internal_and_system_kwh'] == 0.
    next_day_useful = sum(.2 - row['power_w'] / 1000. for row in oracle[24:48])
    assert next_day_useful > .7
    assert day2['effective_interior_gains_kwh'] == pytest.approx(next_day_useful, rel=0, abs=1e-9)
    assert day2['unattributed_storage_or_signed_input_kwh'] == pytest.approx(next_day_useful, rel=0, abs=1e-9)
    assert not report['values_clipped']
    section = report['section_E']
    assert not section['data_available']
    assert not gains.complete_reporting_data(section)
    assert section['audit']['unallocated_daily_absolute_kwh'] >= next_day_useful - 1e-9
    assert not section['calculation_methods_accepted'] and not section['can_issue']


@pytest.fixture(scope='module')
def constant_result():
    base_case, physical_case = reduced_case([90.] * 8760), reduced_case([100.] * 8760)
    actual = thermal.calculate(physical_case, include_hourly=True)
    return base_case, physical_case, actual


@pytest.mark.parametrize('infiltration_m3_h', [0., 5.])
def test_annual_gain_and_loss_identities_use_each_real_source_once(constant_result, infiltration_m3_h):
    base_case, physical_case, actual = constant_result
    services = source_services([20.] * 8760, [30.] * 8760, [40.] * 8760, infiltration_m3_h)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': [.01] * 8760})
    assert ledger['complete']
    assert ledger['actual_input_sha256'] == hashlib.sha256(physical_case.model_dump_json().encode()).hexdigest()
    assert ledger['zones']['Z1']['sources_w']['applied_system_recoveries'] == [10.] * 8760
    assert ledger['zones']['Z1']['maximum_hourly_reconciliation_error_w'] < 1e-9
    report = gains.calculate(physical_case, actual, source_ledger=ledger, services=services)
    assert report['effective_interior_gains_kwh'] == pytest.approx(100. * 8.760, rel=0, abs=1e-7)
    section = report['section_E']
    assert section['scope_supported'] and section['data_available'], section.get('blocking_reasons')
    left, right = section['heating']['losses_kwh'], section['heating']['useful_gains_kwh']
    assert left['envelope'] == pytest.approx(0., rel=0, abs=1e-7)
    assert left['infiltration'] == pytest.approx(infiltration_m3_h * .34 * 20. * 8.760, rel=0, abs=1e-7)
    assert left['ventilation'] == pytest.approx(200. * 8.760 - left['infiltration'], rel=0, abs=1e-7)
    assert left['total'] == pytest.approx(200. * 8.760, rel=0, abs=1e-7)
    assert right['solar'] == 0.
    assert right['people'] == pytest.approx(20. * 8.760, rel=0, abs=1e-7)
    assert right['lighting_technology'] == pytest.approx((30. + 40. + 10.) * 8.760, rel=0, abs=1e-7)
    assert right['total'] == pytest.approx(100. * 8.760, rel=0, abs=1e-7)
    assert left['total'] == pytest.approx(sum(left[k] for k in ('envelope', 'ventilation', 'infiltration')), rel=0, abs=1e-9)
    assert right['total'] == pytest.approx(sum(right[k] for k in ('solar', 'people', 'lighting_technology')), rel=0, abs=1e-9)
    assert left['total'] - right['total'] == pytest.approx(section['heating']['heating_need_kwh'], rel=0, abs=1e-7)
    assert section['heating']['heating_need_kwh'] == pytest.approx(100. * 8.760, rel=0, abs=1e-7)
    assert section['audit']['unallocated_daily_absolute_kwh'] < 1e-9
    assert gains.complete_reporting_data(section)
    assert not section['source_convention_is_unique_vendor_algorithm_proof']
    assert not section['calculation_methods_accepted'] and not section['can_issue']
    damaged = copy.deepcopy(section)
    damaged['heating']['losses_kwh']['total'] += 1.
    assert not gains.complete_reporting_data(damaged)
    damaged = copy.deepcopy(section)
    damaged['calculation_methods_accepted'] = True
    assert not gains.complete_reporting_data(damaged)


def test_source_ledger_maps_december_prefix_and_applied_recoveries_causally():
    people = [float(n % 17) for n in range(8760)]
    equipment, lighting = [1.] * 8760, [2.] * 8760
    recovered_kwh = [(n % 24) / 1000. for n in range(8760)]
    base = [p + e + l for p, e, l in zip(people, equipment, lighting)]
    physical = [g + r * 1000. for g, r in zip(base, recovered_kwh)]
    base_case, physical_case = reduced_case(base), reduced_case(physical)
    services = source_services(people, equipment, lighting)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': recovered_kwh})
    assert ledger['complete']
    sources = ledger['zones']['Z1']['sources_w']
    assert set(sources) == set(SOURCE_NAMES)
    assert sources['people'] == people
    assert sources['applied_system_recoveries'] == pytest.approx([r * 1000. for r in recovered_kwh], rel=0, abs=1e-12)
    # Incomplete input or a broken warm-up wrap cannot be silently accepted.
    invalid = physical_case.model_copy(deep=True)
    invalid.zones[0].hours[0].internal_gains_w += 1.
    try:
        invalid_ledger = gains.build_source_ledger(base_case, invalid, services, {'Z1': recovered_kwh})
    except ValueError:
        pass
    else:
        assert not invalid_ledger['complete']


def test_configured_cooling_is_not_reported_as_a_validated_heating_only_scope(constant_result):
    base_case, physical_case, _ = constant_result
    base_case, physical_case = base_case.model_copy(deep=True), physical_case.model_copy(deep=True)
    for case in (base_case, physical_case):
        case.zones[0].cooling_capacity_w = 10000.
        for hour in case.zones[0].hours:
            hour.cooling_enabled = True
    actual = thermal.calculate(physical_case, include_hourly=True)
    assert actual['annual_cooling_need_kwh'] == 0.  # Still a configured C model.
    services = source_services([20.] * 8760, [30.] * 8760, [40.] * 8760)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': [.01] * 8760})
    report = gains.calculate(physical_case, actual, source_ledger=ledger, services=services)
    section = report['section_E']
    assert not section['scope_supported'] and not section['data_available']
    assert section['blocking_reasons']
    assert not gains.complete_reporting_data(section)
    assert not section['calculation_methods_accepted'] and not section['can_issue']


def test_cold_night_outdoor_air_reduces_the_following_hour_cooling_need():
    from backend import penb_section_e_outdoor_air as outdoor_air

    gains_w = [0., 2000.] * 4380
    case = reduced_case(gains_w)
    zone = case.zones[0]
    zone.cooling_capacity_w = 10000.
    for i, hour in enumerate(zone.hours):
        hour.temperature_c = 35. if i % 2 else 15.
        hour.cooling_enabled = bool(i % 2)
        hour.cooling_setpoint_c = 26.
        hour.heating_enabled = False
    thermal_result = thermal.calculate(case, include_hourly=True)
    actual = dict(physical_input=case, thermal=thermal_result)
    ventilation, infiltration = 6/.34, 4/.34
    services = dict(zones={'Z1': dict(outdoor_flow_m3_h=[ventilation] * 8760,
        infiltration_flow_m3_h=infiltration)})
    before = case.model_dump_json()
    report = outdoor_air.calculate(actual, services, include_envelope=True, cooling_reference_area_m2=14.)

    def cooling_need(night_conductance):
        night_temp = (100 * 26 + night_conductance * 15) / (100 + night_conductance)
        day_load_w = 100 * (night_temp - 26) + 10 * (35 - 26) + 2000
        return day_load_w * 4380 / 1000

    actual_need, no_vent, no_inf, no_both = [cooling_need(h) for h in (10, 4, 6, 0)]
    assert report['actual_cooling_need_kwh'] == pytest.approx(actual_need)
    assert report['scenarios']['without_ventilation']['cooling_need_kwh'] == pytest.approx(no_vent)
    assert report['scenarios']['without_infiltration']['cooling_need_kwh'] == pytest.approx(no_inf)
    assert report['effects_kwh'] == pytest.approx(dict(
        ventilation=((no_vent-actual_need)+(no_both-no_inf))/2,
        infiltration=((no_inf-actual_need)+(no_both-no_vent))/2, combined=no_both-actual_need))
    assert report['counts_as_complete_cooling_balance'] is False
    assert 'envelope' not in report
    assert report['gains']['gains_kwh'] == pytest.approx(dict(internal=2000*4.38, transmitted_solar=0., other=90*4.38))
    assert report['gains']['precooling_kwh'] == pytest.approx(no_both-actual_need)
    assert report['gains']['scenarios']['without_internal'] == report['gains']['scenarios']['without_both']
    assert case.model_dump_json() == before
    assert not thermal_result['hourly'][0]['zones']['Z1']['power_w']
    services['zones']['Z1']['infiltration_flow_m3_h'] += 1.
    assert outdoor_air.calculate(actual, services) is None


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_previous_surface'])
def test_removing_outward_conduction_preserves_window_solar_gains(coupling):
    from backend import penb_section_e_outdoor_air as outdoor_air

    raw = reduced_case([500.] * 8760).model_dump(mode='json')
    raw['partition_coupling'] = coupling
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=10000., temperature_control=dict(kind='air', source_basis=BASIS))
    zone['surfaces'][0].update(kind='window', boundary='outdoors', area_m2=2.,
        resistance_m2k_w=.5, hci_w_m2k=5., hce_w_m2k=10., hre_w_m2k=2.,
        solar_absorptance=.2, window_solar_transmittance=.4)
    for hour in zone['hours']:
        hour.update(airflow_m3_h=0., temperature_c=15., cooling_setpoint_c=26.,
            heating_enabled=False, cooling_enabled=True, irradiation_w_m2={'dummy':100.})
    case = thermal.Building.model_validate(raw)
    observed = thermal.calculate(case, include_hourly=True)
    result = outdoor_air.calculate(dict(physical_input=case, thermal=observed), {}, include_envelope=True)

    # Independent steady two-face circuit. The air remains at the setpoint
    # and the full inward solar heat still arrives after the exterior cut.
    inside_g = 1 / (.5 + 1/5)
    face_c = (12*15 + inside_g*26 + 20)/(12+inside_g)
    outward_w = 2*12*(face_c-15)
    assert result['envelope']['effect_kwh'] == pytest.approx(outward_w * 8.76)
    assert result['envelope']['observed_outgoing_kwh'] == pytest.approx(outward_w * 8.76)
    assert result['envelope']['changed_need_kwh'] == pytest.approx((500 + 2*40 + 2*20) * 8.76)
    assert result['envelope']['selected_hours_by_surface'] == {'zero-flux-face': 8760}
    cut = thermal.calculate(case, exterior_conduction_cuts={'zero-flux-face': [True]*8760},
        boundary_conduction_surface_ids=('zero-flux-face',))
    assert cut['boundary_conduction_hourly_w']['zero-flux-face'] == [0.] * 8760
    assert cut['boundary_flow_audit']['annual']['absorbed_solar_kwh'] == pytest.approx(40 * 8.76)
    assert cut['maximum_whole_zone_balance_error_w'] < 1e-6
    assert cut['exterior_conduction_cut_sha256'] == result['envelope']['cut_sha256']
    assert cut['input_sha256'] == result['envelope']['changed_input_sha256'] != observed['input_sha256']
    alternating = thermal.calculate(case, exterior_conduction_cuts={'zero-flux-face': [True,False]*4380},
        boundary_conduction_surface_ids=('zero-flux-face',))
    trace = alternating['boundary_conduction_hourly_w']['zero-flux-face']
    assert trace[::2] == [0.] * 4380
    assert trace[1::2] == pytest.approx([-outward_w] * 4380)
    assert alternating['annual_cooling_need_kwh'] - observed['annual_cooling_need_kwh'] == pytest.approx(outward_w * 4.38)
    with pytest.raises(ValueError, match='8 760'):
        thermal.calculate(case, exterior_conduction_cuts={'zero-flux-face': [True]})

    if coupling == 'simultaneous_research':
        for hour in zone['hours']:
            hour['airflow_m3_h'] = 10/.34
        ventilated = thermal.Building.model_validate(raw)
        ventilated_result = thermal.calculate(ventilated, include_hourly=True)
        services = {'zones': {'Z1': {'outdoor_flow_m3_h': [6/.34]*8760, 'infiltration_flow_m3_h': 4/.34}}}
        combined = outdoor_air.calculate(dict(physical_input=ventilated, thermal=ventilated_result), services,
            include_envelope=True, cooling_reference_area_m2=17.)
        assert combined['envelope']['baseline_need_kwh'] == pytest.approx(observed['annual_cooling_need_kwh'])
        assert combined['envelope']['effect_kwh'] == pytest.approx(outward_w * 8.76)
        assert combined['effects_kwh'] == pytest.approx(dict(ventilation=6*11*8.76,
            infiltration=4*11*8.76, combined=10*11*8.76))
        assert combined['envelope']['changed_need_kwh'] - combined['actual_cooling_need_kwh'] == pytest.approx(
            combined['envelope']['effect_kwh'] + combined['effects_kwh']['combined'])
        gains = combined['gains']
        # The 40 W absorbed at the outer face is not transmitted window solar.
        # With the outside conductance disconnected, all 40 W reaches the room.
        assert gains['gains_kwh'] == pytest.approx(dict(internal=500*8.76, transmitted_solar=80*8.76, other=40*8.76))
        assert gains['precooling_kwh'] == pytest.approx((outward_w+10*11)*8.76)
        assert gains['total_gains_kwh'] - gains['precooling_kwh'] == pytest.approx(ventilated_result['annual_cooling_need_kwh'])
        assert gains['actual_cooling_need_kwh_m2'] == pytest.approx(ventilated_result['annual_cooling_need_kwh']/17.)
        assert gains['scenarios']['with_all_gains']['input_sha256'] == combined['envelope']['changed_input_sha256']


def test_cooling_gain_interaction_is_shared_between_the_two_removal_orders():
    from backend import penb_section_e_outdoor_air as outdoor_air
    from test_penb_signed_room_heat import port

    raw = reduced_case([60.] * 8760).model_dump(mode='json')
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=10000., temperature_control=dict(kind='air', source_basis=BASIS),
        signed_room_system_heat=dict(port(),convective_w=[-90.]*8760,radiant_w=[0.]*8760))
    zone['surfaces'][0].update(kind='window', boundary='outdoors', area_m2=1.,
        resistance_m2k_w=.5, hci_w_m2k=5., hce_w_m2k=10., window_solar_transmittance=.5)
    for hour in zone['hours']:
        hour.update(airflow_m3_h=0., temperature_c=26., cooling_setpoint_c=26.,
            heating_enabled=False, cooling_enabled=True, irradiation_w_m2={'dummy':200.})
    case = thermal.Building.model_validate(raw)
    actual = dict(physical_input=case, thermal=thermal.calculate(case, include_hourly=True))
    services = {'zones':{'Z1':{'outdoor_flow_m3_h':[0.]*8760,'infiltration_flow_m3_h':0.}}}
    result = outdoor_air.calculate(actual, services, include_envelope=True, cooling_reference_area_m2=17.)['gains']
    # The fixed -90 W thermal port creates a cooling threshold. The two
    # positive gains of 60 W and 100 W only partly require cooling.
    assert result['actual_cooling_need_kwh'] == pytest.approx(70*8.76)
    assert result['precooling_kwh'] == pytest.approx(0.)
    assert result['scenarios']['without_internal']['cooling_need_kwh'] == pytest.approx(10*8.76)
    assert result['scenarios']['without_solar']['cooling_need_kwh'] == pytest.approx(0.)
    assert result['gains_kwh'] == pytest.approx(dict(internal=30*8.76, transmitted_solar=40*8.76, other=0.))
    assert abs(result['balance_error_kwh']) < 1e-8
    assert 'gains' not in outdoor_air.calculate(actual, {}, include_envelope=True, cooling_reference_area_m2=17.)


def test_dry_heating_and_cooling_share_one_current_annual_report_acceptance(monkeypatch):
    from copy import deepcopy
    from backend import penb_section_e_acceptance as acceptance, penb_section_e_outdoor_air as air
    from backend import penb_section_e_heating_gains as heat
    from test_penb_assessment import service_fixture

    raw = reduced_case([80.]*8760).model_dump(mode='json')
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=1e4,temperature_control=dict(kind='air',source_basis=BASIS))
    for k,hour in enumerate(zone['hours']):
        hour.update(temperature_c=0. if k%24<12 else 35.,cooling_enabled=True,cooling_setpoint_c=26.)
    case = thermal.Building.model_validate(raw)
    actual = dict(physical_input=case,thermal=thermal.calculate(case,include_hourly=True),
        applied_recoveries_kwh={'Z1':[0.]*8760})
    cfg = service_fixture()[0]
    use = next(iter(cfg.zones.values())).model_copy(deep=True)
    use.cooling_enabled = True
    cfg.zones = {'Z1':use}
    cfg.include_gain_attribution = True
    services = source_services([80.]*8760,infiltration_m3_h=4.)
    services['zones']['Z1']['outdoor_flow_m3_h'] = [10./.34-4.]*8760
    compiled = dict(actual=case,services=services,energy_reference_area_m2=17.)
    cooling = air.calculate(actual,services,include_envelope=True,cooling_reference_area_m2=17.)
    heating = heat.calculate(actual,services,light_fractions=heat.lighting_fractions(cfg))
    assert heating['actual_heating_need_kwh']>0. and cooling['actual_cooling_need_kwh']>0.
    attribution = dict(section_E=dict(heating_annual_gains=heating,cooling_outdoor_air=cooling))
    calls = []
    calculate = air.calculate
    def counted(*args,**kwargs):
        calls.append('cooling')
        return calculate(*args,**kwargs)
    monkeypatch.setattr(air,'calculate',counted)
    review = acceptance.annual_reviewer(dict(cases={'actual':actual},interior_gain_attribution=attribution),cfg,compiled)
    result = acceptance.evaluate(actual,attribution,configuration=cfg,compiled=compiled,_annual_E_review=review)
    assert result['reporting_convention_verified'],result
    assert review('cooling')==cooling and calls==['cooling']
    assert review()==heating

    altered = deepcopy(attribution)
    effects = altered['section_E']['cooling_outdoor_air']['effects_kwh']
    effects['infiltration'] -= 5.
    effects['ventilation'] += 5.
    assert not acceptance.evaluate(actual,altered,configuration=cfg,compiled=compiled)['reporting_convention_verified']
    assert len(calls)==2
    wet = dict(actual,systems={'end_uses':{'humidity':100.}})
    result = acceptance.evaluate(wet,attribution,configuration=cfg,compiled=compiled)
    assert not result['reporting_convention_verified'] and 'vlhkosti' in result['reasons'][0]
    assert len(calls)==2


@pytest.mark.parametrize('representation,coupling',[
    ('predictive_passive','simultaneous_research'),
    ('predictive_passive','annex_d_previous_surface'),
    ('prescribed_passive','simultaneous_research'),
    ('scalar_recovery','simultaneous_research'),
])
def test_passive_supply_and_infiltration_are_separate_cooling_paths(representation,coupling):
    from backend import penb_passive_heat_recovery as passive, penb_section_e_outdoor_air as outdoor_air
    from test_penb_passive_heat_recovery import component
    from test_penb_supply_air import profile, synthetic_case

    case = synthetic_case(coupling,external=False)
    zone = case.zones[0]
    outdoor = [15.,25.8,35.,16.]
    prescribed = [20.,27.,30.,60.]
    flow = [60.,60.,60.,0.]*2190
    for i,hour in enumerate(zone.hours):
        hour.temperature_c = outdoor[i%4]
        hour.internal_gains_w = 500.
        if representation == 'scalar_recovery':
            hour.airflow_m3_h = flow[i%4]*.25+15.
    service = dict(outdoor_flow_m3_h=flow,infiltration_flow_m3_h=15.,fan_sfp_ws_m3=600.,fan_count=2,
        mechanical_ventilation=True,heat_recovery_efficiency=.75 if representation=='scalar_recovery' else 0.)
    if representation == 'predictive_passive':
        zone.passive_balanced_heat_recovery = passive.bind(component(),zone_id=zone.id,role='actual',
            eligible_flow=flow,unrecovered_flow=15.,hours=zone.hours[744:],service=service)
    elif representation == 'prescribed_passive':
        zone.ventilation_supply_profile = profile(zone.hours[744:],flow,supply_temperature_c=prescribed*2190)
    case = thermal.Building.model_validate(case.model_dump(mode='json'))
    observed = thermal.calculate(case,include_hourly=True)
    original = case.model_dump_json()
    report = outdoor_air.calculate(dict(physical_input=case,thermal=observed),{'zones':{'Z1':service}},
        include_envelope=True,cooling_reference_area_m2=4.)

    # Independent recurrence. The adiabatic face is massless, C/h=1 W/K,
    # bridge is 10 W/K, infiltration 5 W/K, mechanical supply 20 W/K.
    # In predictive mode the mechanical net flow is 5*(Tout-Tair)+9.5 W.
    vent_cut = (True,representation=='scalar_recovery',False,False)
    outside_cold = (True,True,False,True)
    def oracle(remove_vent=False,remove_inf=False,remove_bridge=False,internal=500.):
        old = 20.
        cooling = []
        for n in range(9504):
            i = n%4
            t = outdoor[i]
            g_inf = 0. if remove_inf and outside_cold[i] else 5.
            g_wall = 0. if remove_bridge and outside_cold[i] else 10.
            g_vent = 0.
            vent_forcing = 0.
            if i!=3 and not (remove_vent and vent_cut[i]):
                if representation == 'prescribed_passive':
                    g_vent,vent_forcing = 20.,20*prescribed[i]
                else:
                    g_vent,vent_forcing = 5.,5*t+(9.5 if representation=='predictive_passive' else 0.)
            a = 1.+g_inf+g_wall+g_vent
            rhs = old+(g_inf+g_wall)*t+vent_forcing+internal
            old = max(20.,min(26.,rhs/a))
            if n>=744:
                cooling.append(max(0.,rhs-a*26.)/1000)
        return sum(cooling)

    assert report['supply_air_representations'] == {'Z1':representation}
    assert observed['annual_cooling_need_kwh'] == pytest.approx(oracle())
    assert report['scenarios']['without_ventilation']['cooling_need_kwh'] == pytest.approx(oracle(remove_vent=True))
    assert report['scenarios']['without_infiltration']['cooling_need_kwh'] == pytest.approx(oracle(remove_inf=True))
    assert report['scenarios']['without_both']['cooling_need_kwh'] == pytest.approx(oracle(True,True))
    assert report['envelope']['changed_need_kwh'] == pytest.approx(oracle(True,True,True))
    other = oracle(True,True,True,internal=0.)
    assert report['gains']['gains_kwh'] == pytest.approx(dict(internal=oracle(True,True,True)-other,
        transmitted_solar=0.,other=other))
    assert report['gains']['total_gains_kwh']-report['gains']['precooling_kwh'] == pytest.approx(oracle())
    assert case.model_dump_json() == original


def test_passive_precooling_reports_when_replay_exits_the_documented_return_air_range():
    from backend import penb_section_e_outdoor_air as outdoor_air
    from test_penb_passive_heat_recovery import bound_case

    case = bound_case()
    zone = case.zones[0]
    for i,hour in enumerate(zone.hours):
        hour.internal_gains_w = 70.
        hour.cooling_enabled = i%4==2
    zone.passive_balanced_heat_recovery.component.frost_free_domain.maximum_return_air_c = 34.
    observed = thermal.calculate(case,include_hourly=True)
    service = dict(outdoor_flow_m3_h=[60.,60.,60.,0.]*2190,infiltration_flow_m3_h=15.)
    report = outdoor_air.calculate(dict(physical_input=case,thermal=observed),{'zones':{'Z1':service}},
        include_envelope=True,cooling_reference_area_m2=4.)
    assert observed['annual_cooling_need_kwh']>0.
    assert 'doložený rozsah pasivní VZT v hodině 2' in report['air_unavailable_reason']
    assert 'effects_kwh' not in report and 'gains' not in report


def test_passive_gain_report_keeps_the_air_result_when_an_uncut_unit_exits_its_range():
    from backend import penb_passive_heat_recovery as passive, penb_section_e_outdoor_air as outdoor_air
    from test_penb_passive_heat_recovery import bound_case
    from test_penb_signed_room_heat import port

    case = bound_case()
    zone = case.zones[0]
    for hour in zone.hours:
        hour.temperature_c = 35.
        hour.internal_gains_w = 500.
    unit = zone.passive_balanced_heat_recovery
    unit.climate_sha256 = passive.climate_signature(zone.hours[744:])
    unit.component.frost_free_domain.minimum_return_air_c = 25.
    raw = case.model_dump(mode='json')
    raw['zones'][0]['signed_room_system_heat'] = dict(port(),convective_w=[-350.]*8760,radiant_w=[0.]*8760)
    case = thermal.Building.model_validate(raw)
    observed = thermal.calculate(case,include_hourly=True)
    service = dict(outdoor_flow_m3_h=[60.,60.,60.,0.]*2190,infiltration_flow_m3_h=15.)
    report = outdoor_air.calculate(dict(physical_input=case,thermal=observed),{'zones':{'Z1':service}},
        include_envelope=True,cooling_reference_area_m2=4.)
    assert observed['annual_cooling_need_kwh']>0.
    assert report['effects_kwh']==dict(ventilation=0.,infiltration=0.,combined=0.)
    assert 'oblast bez námrazy' in report['gains_unavailable_reason']
    assert 'gains' not in report


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_previous_surface'])
def test_pressure_precooling_removes_only_sensible_heat_and_keeps_mass(coupling):
    from backend import penb_section_e_outdoor_air as outdoor_air,penb_section_e_acceptance as acceptance
    from test_penb_pressure_density import case as pressure_case

    raw = reduced_case([500.]*8760).model_dump(mode='json')
    raw['partition_coupling'] = coupling
    zone = raw['zones'][0]
    envelope = pressure_case()['envelope']
    envelope['exponent'] = 1.
    bridge = 2. if coupling == 'simultaneous_research' else 0.
    zone.update(cooling_capacity_w=10000.,temperature_control=dict(kind='air',source_basis=BASIS),
        thermal_bridges_w_k=bridge,pressure_infiltration=dict(envelope=envelope,wind_speed_multiplier=1.,
            wind_basis=BASIS,balanced_background_flows_only_confirmed=True))
    temperatures = [15.,35.,15.,35.]
    wind = [4.,5.,0.,5.]
    for n,hour in enumerate(zone['hours']):
        hour.update(temperature_c=temperatures[n%4],wind_speed_m_s=wind[n%4],airflow_m3_h=20.,
            cooling_setpoint_c=26.,heating_enabled=False,cooling_enabled=True)
    case = thermal.Building.model_validate(raw)
    actual = thermal.calculate(case,include_hourly=True)
    services = {'zones':{'Z1':{'outdoor_flow_m3_h':[20.]*8760,'infiltration_flow_m3_h':0.}}}
    report = outdoor_air.calculate(dict(physical_input=case,thermal=actual),services,include_envelope=True,
        cooling_reference_area_m2=13.)
    acceptance.verify_cooling_balance(dict(physical_input=case,thermal=actual),report,13.)

    # Two paths at one height and exponent 1 give a closed-form mass balance.
    # External pressures are ±P; equality of incoming and outgoing mass
    # fixes the interior pressure without calling the production pressure solver.
    def mass(outside,speed):
        rho_out = 1.204*293.15/(273.15+outside)
        rho_in = 1.204*293.15/(273.15+26.)
        wind_pressure = .5*rho_out*speed**2
        indoor_pressure = wind_pressure*(rho_out-rho_in)/(rho_out+rho_in)
        return 1.2*rho_out*(wind_pressure-indoor_pressure)
    cold_mass = mass(15.,4.)
    cold_infiltration = cold_mass*.279*11.
    mechanical = .34*20.*11.
    hot = 500.+(mass(35.,5.)*.279+.34*20.+bridge)*9.
    actual_year = (500.-cold_infiltration-mechanical-11*bridge+500.-mechanical-11*bridge+2*hot)*2.19
    assert report['actual_cooling_need_kwh'] == pytest.approx(actual_year)
    assert report['pressure_infiltration']['Z1'] == pytest.approx(dict(selected_hours=2190,
        observed_outgoing_kwh=cold_infiltration*2.19))
    assert report['effects_kwh'] == pytest.approx(dict(ventilation=2*mechanical*2.19,
        infiltration=cold_infiltration*2.19,combined=(2*mechanical+cold_infiltration)*2.19))
    if bridge:
        assert report['envelope']['effect_kwh'] == pytest.approx(22*bridge*2.19)
        assert report['envelope']['cut_sha256'] != report['scenarios']['without_both']['pressure_infiltration_heat_cuts_sha256']
    else:
        assert 'envelope' not in report
        assert report['gains']['scenarios']['with_all_gains']['input_sha256'] == report['scenarios']['without_both']['input_sha256']
    assert report['gains']['total_gains_kwh']-report['gains']['precooling_kwh'] == pytest.approx(actual_year)
    scenario = report['scenarios']['without_infiltration']
    replay = thermal.calculate(case,pressure_infiltration_heat_cuts={'Z1':[True,False,False,False]*2190})
    assert replay['input_sha256'] == scenario['input_sha256']
    assert replay['exterior_conduction_cut_sha256'] == scenario['pressure_infiltration_heat_cuts_sha256']
    assert replay['pressure_airflow_audit']['thermal_intervention']['Z1'] == pytest.approx(dict(
        hours=2190,incoming_mass_kg=cold_mass*2190,outgoing_mass_kg=cold_mass*2190))
    assert replay['pressure_airflow_audit']['maximum_mass_balance_error_kg_h'] < 1e-7
    assert replay['maximum_whole_zone_balance_error_w'] < 1e-6
    with pytest.raises(ValueError,match='jedinečnou venkovní vazbu'):
        thermal.calculate(case,pressure_infiltration_heat_cuts={'unknown':[True]*8760})


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_previous_surface'])
def test_precooling_includes_bridge_flows_once_and_keeps_signed_corrections(coupling):
    from backend import penb_boundary_intervention, penb_section_e_outdoor_air

    raw = reduced_case([500.] * 8760).model_dump(mode='json')
    raw['partition_coupling'] = coupling
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=10000., temperature_control=dict(kind='air', source_basis=BASIS),
        thermal_bridges_w_k=2.)
    zone['surfaces'][0].update(kind='window', boundary='outdoors', area_m2=2.,
        resistance_m2k_w=.5, hci_w_m2k=5., hce_w_m2k=10., hre_w_m2k=2.,
        solar_absorptance=.2, window_solar_transmittance=.4)
    for hour in zone['hours']:
        hour.update(airflow_m3_h=0., temperature_c=15., cooling_setpoint_c=26.,
            heating_enabled=False, cooling_enabled=True, irradiation_w_m2={'dummy':100.})
    detailed = coupling == 'simultaneous_research'
    if detailed:
        raw['operative_bridge_links'] = [dict(id=key, zone_a='Z1', zone_b=None,
            incremental_conductance_w_k=value, source_basis=BASIS) for key,value in [('point',3.),('offset',-1.)]]
    case = thermal.Building.model_validate(raw)
    observed = thermal.calculate(case, include_hourly=True)
    result = penb_section_e_outdoor_air.calculate(dict(physical_input=case, thermal=observed), {}, include_envelope=True)
    # Nodal solution with fixed 26 °C air. The optional detailed bridge has
    # 2 W/K net conductance and half its operative load acts at the inner face.
    conductance = 2. if detailed else 0.
    inner = (10*26 - conductance*.5*(.5*26-15) + 4*(24*15+40)/28)/(14+conductance/4-16/28)
    outer = (24*15+40+4*inner)/28
    outward = {'surface':24*(outer-15), 'zone':22., 'operative':conductance*((26+inner)/2-15)}
    envelope = result['envelope']
    assert envelope['observed_outgoing_by_path_kwh'] == pytest.approx({key:value*8.76 for key,value in outward.items()})
    assert envelope['effect_kwh'] == pytest.approx(sum(outward.values())*8.76)
    assert envelope['selected_hours_by_bridge'] == {'zone':{'Z1':8760},
        'operative':{'point':8760,'offset':8760} if detailed else {}}
    assert envelope['changed_need_kwh'] == pytest.approx(620*8.76)
    if detailed:
        # Leaving the negative correction behind when its baseline paths are
        # removed can make a physically impossible diagnostic network.
        raw.pop('operative_bridge_links')
        zone.update(thermal_bridges_w_k=-1.,thermal_bridges_basis=BASIS)
        signed = thermal.Building.model_validate(raw)
        with pytest.raises(penb_boundary_intervention.NonPassiveIntervention, match='pasivitu'):
            thermal.calculate(signed, exterior_conduction_cuts={'zero-flux-face':[True]*8760})


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_previous_surface'])
def test_precooling_uses_prescribed_boundary_temperature_in_hot_weather(coupling):
    from backend import penb_section_e_outdoor_air as outdoor_air

    raw = reduced_case([500.] * 8760).model_dump(mode='json')
    raw['partition_coupling'] = coupling
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=10000., temperature_control=dict(kind='air', source_basis=BASIS))
    zone['surfaces'][0].update(boundary='prescribed', monthly_boundary_c=[12.]*12,
        boundary_basis=BASIS, hce_w_m2k=10.)
    for hour in zone['hours']:
        hour.update(airflow_m3_h=0., temperature_c=35., cooling_setpoint_c=26.,
            heating_enabled=False, cooling_enabled=True)
    case = thermal.Building.model_validate(raw)
    observed = thermal.calculate(case, include_hourly=True)
    envelope = outdoor_air.calculate(dict(physical_input=case, thermal=observed), {}, include_envelope=True)['envelope']

    outward = (26-12)/(1+1/2.5+1/10)*8.76
    assert envelope['observed_outgoing_by_environment_kwh'] == pytest.approx({'prescribed':outward})
    assert envelope['effect_kwh'] == pytest.approx(outward)
    assert envelope['changed_need_kwh'] == pytest.approx(500*8.76)
    assert envelope['selected_hours_by_surface'] == {'zero-flux-face':8760}


def test_precooling_uses_native_ground_temperature_and_cuts_the_exterior_face():
    from backend import penb_section_e_outdoor_air as outdoor_air
    from test_penb_surface_lag import basement_case

    raw = basement_case().model_dump(mode='json')
    zone = raw['zones'][0]
    zone.update(cooling_capacity_w=100000., temperature_control=dict(kind='air', source_basis=BASIS))
    for hour in zone['hours']:
        hour.update(airflow_m3_h=0., temperature_c=40., cooling_setpoint_c=26.,
            heating_enabled=False, cooling_enabled=True, internal_gains_w=10000.)
    case = thermal.Building.model_validate(raw)
    ids = ('floor', 'wall')
    observed = thermal.calculate(case, include_hourly=True, boundary_conduction_surface_ids=ids,
        trace_boundary_temperatures=True)
    envelope = outdoor_air.calculate(dict(physical_input=case, thermal=observed), {}, include_envelope=True)['envelope']
    assert all(max(series) < 26. for series in observed['boundary_temperature_hourly_c'].values())
    assert all(max(series) < 0. for series in observed['boundary_conduction_hourly_w'].values())
    assert envelope['selected_hours_by_surface'] == dict(floor=8760, wall=8760)
    ground_kwh = -sum(sum(series) for series in observed['boundary_conduction_hourly_w'].values())/1000
    assert envelope['observed_outgoing_by_environment_kwh'] == pytest.approx({'ground':ground_kwh})

    replay = thermal.calculate(case, exterior_conduction_cuts={key:[True]*8760 for key in ids},
        boundary_conduction_surface_ids=ids)
    assert replay['boundary_conduction_hourly_w'] == {key:[0.]*8760 for key in ids}
    assert replay['annual_cooling_need_kwh'] == pytest.approx(envelope['changed_need_kwh'])
    assert replay['maximum_whole_zone_balance_error_w'] < 1e-6


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_previous_surface'])
def test_precooling_recomputes_shared_buffer_without_the_cooled_zone(coupling):
    from backend import penb_section_e_outdoor_air as outdoor_air
    from test_penb_unconditioned import buffer

    raw = reduced_case([500.] * 8760).model_dump(mode='json')
    raw['partition_coupling'] = coupling
    cooled = raw['zones'][0]
    heated = copy.deepcopy(cooled)
    heated.update(id='Z2')
    heated['surfaces'][0]['id'] = 'adiabatic-face-Z2'
    raw['zones'].append(heated)
    cooled['cooling_capacity_w'] = 10000.
    for zone, cooling, setpoint in ((cooled, True, 26.), (heated, False, 20.)):
        zone.update(temperature_control=dict(kind='air', source_basis=BASIS))
        for hour in zone['hours']:
            hour.update(temperature_c=10., airflow_m3_h=0., internal_gains_w=500. if cooling else 0.,
                cooling_setpoint_c=26., heating_setpoint_c=setpoint, cooling_enabled=cooling, heating_enabled=not cooling)
    conductance = {'Z1':20., 'Z2':30.}
    raw['external_unconditioned'] = [buffer(junction_conductance_w_k=conductance,
        zone_conductance_w_k={key:[value]*12 for key,value in conductance.items()}).model_dump(mode='json')]
    case = thermal.Building.model_validate(raw)
    observed = thermal.calculate(case, include_hourly=True)
    envelope = outdoor_air.calculate(dict(physical_input=case, thermal=observed), {}, include_envelope=True)['envelope']
    before_temperature = (20*26+30*20+100*10)/150
    after_temperature = (30*20+100*10)/130
    before_heat = 30*(20-before_temperature)*8.76
    after_heat = 30*(20-after_temperature)*8.76
    outward = 20*(26-before_temperature)*8.76
    assert envelope['selected_hours_by_buffer'] == {'attic':{'Z1':8760}}
    assert envelope['observed_outgoing_by_environment_kwh'] == pytest.approx({'external_unconditioned':outward})
    assert envelope['effect_kwh'] == pytest.approx(outward)
    assert observed['annual_heating_need_kwh'] == pytest.approx(before_heat)
    replay = thermal.calculate(case, include_hourly=True, buffer_connection_cuts={'attic':{'Z1':[True]*8760}})
    assert replay['hourly'][0]['external_unconditioned']['attic']['temperature_c'] == pytest.approx(after_temperature)
    assert replay['annual_heating_need_kwh'] == pytest.approx(after_heat)
    assert replay['annual_cooling_need_kwh'] == pytest.approx(500*8.76)
    assert replay['maximum_whole_zone_balance_error_w'] < 1e-6


def test_buffer_intervention_disconnects_face_and_junction_together():
    from test_penb_unconditioned import building

    case, _ = building(junction=1.2)
    replay = thermal.calculate(case, include_hourly=True, boundary_conduction_surface_ids=('ceiling',),
        buffer_connection_cuts={'attic':{'Z1':[True]*8760}})
    assert replay['hourly'][0]['external_unconditioned']['attic']['detached_for_reporting']
    assert replay['boundary_conduction_hourly_w']['ceiling'] == [0.]*8760
    assert replay['annual_heating_need_kwh'] == pytest.approx(0., abs=1e-8)
    assert replay['maximum_whole_zone_balance_error_w'] < 1e-6


def test_infiltration_cannot_exceed_physical_outdoor_flow_or_be_double_counted(constant_result):
    base_case, physical_case, actual = constant_result
    services = source_services([20.] * 8760, [30.] * 8760, [40.] * 8760, infiltration_m3_h=100.)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': [.01] * 8760})
    report = gains.calculate(physical_case, actual, source_ledger=ledger, services=services)
    section = report['section_E']
    assert not section['data_available'] and not gains.complete_reporting_data(section)
    assert 'infiltration_exceeds_physical_unrecovered_airflow:Z1' in section['blocking_reasons']
    assert not section['calculation_methods_accepted'] and not section['can_issue']


def test_source_ledger_is_reconciled_again_and_not_trusted_only_by_its_complete_flag(constant_result):
    base_case, physical_case, actual = constant_result
    services = source_services([20.] * 8760, [30.] * 8760, [40.] * 8760)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': [.01] * 8760})
    assert ledger['complete']
    ledger['zones']['Z1']['sources_w']['people'][0] += 1.
    with pytest.raises(ValueError, match='nesouhlasí s hodinovým vstupem'):
        gains.calculate(physical_case, actual, source_ledger=ledger, services=services)


@pytest.fixture(scope='module')
def complete_analytic_payload(constant_result):
    base_case, physical_case, actual = constant_result
    services = source_services([20.] * 8760, [30.] * 8760, [40.] * 8760)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': [.01] * 8760})
    report = gains.calculate(physical_case, actual, source_ledger=ledger, services=services)
    assert gains.complete_reporting_data(report['section_E'])
    return report['section_E']


@pytest.mark.parametrize('group,key', [
    ('losses_kwh', 'envelope'), ('losses_kwh', 'ventilation'), ('losses_kwh', 'infiltration'),
    ('useful_gains_kwh', 'solar'), ('useful_gains_kwh', 'people'), ('useful_gains_kwh', 'lighting_technology'),
])
def test_completion_checker_rejects_negative_annual_rows_despite_closed_arithmetic(complete_analytic_payload, group, key):
    value = copy.deepcopy(complete_analytic_payload)
    rows = value['heating'][group]
    other = ('ventilation' if key != 'ventilation' else 'envelope') if group == 'losses_kwh' else ('people' if key != 'people' else 'lighting_technology')
    change = -1. - rows[key]
    rows[key] = -1.
    rows[other] -= change  # Preserve row sum, total and L-G=H exactly.
    assert sum(rows[k] for k in rows if k != 'total') == pytest.approx(rows['total'], rel=0, abs=1e-9)
    assert not gains.complete_reporting_data(value)


@pytest.mark.parametrize('damage', [
    'cooling_applicable', 'source_digest', 'source_vector_length', 'source_error_nan',
    'left_zone_face_sum', 'right_daily_source_sum', 'daily_row_missing', 'daily_zone_missing',
    'invalid_heating_hour_count',
])
def test_completion_checker_checks_scope_and_audit_graph_not_just_ready_flags(complete_analytic_payload, damage):
    value = copy.deepcopy(complete_analytic_payload)
    audit = value['audit']
    if damage == 'cooling_applicable':
        value['cooling']['applicable'] = True
    elif damage == 'source_digest':
        audit['source_ledger']['actual_input_sha256'] = '0' * 64
    elif damage == 'source_vector_length':
        audit['source_ledger']['zones']['Z1']['sources_w']['people'].pop()
    elif damage == 'source_error_nan':
        audit['source_reconciliation']['maximum_hourly_reconciliation_error_w'] = float('nan')
    elif damage == 'left_zone_face_sum':
        audit['zones']['Z1']['transmission_kwh'] += 1.
    elif damage == 'right_daily_source_sum':
        allocation = audit['daily_source_allocation']['Z1'][0]['attributed_kwh']
        allocation['people'] += 1.
        allocation['lighting'] -= 1.  # Daily sum stays closed, source labels lie.
    elif damage == 'daily_row_missing':
        audit['daily_source_allocation']['Z1'].pop()
    elif damage == 'daily_zone_missing':
        del audit['daily_source_allocation']['Z1']
    elif damage == 'invalid_heating_hour_count':
        audit['zones']['Z1']['counterfactual_heating_hours'] = 8761
    assert value['data_available'] and value['scope_supported']
    assert not gains.complete_reporting_data(value)


def test_large_exact_circuit_retains_the_same_absolute_independent_oracles():
    factor = 10000.
    scaled = []
    for original in (reduced_case([90.] * 8760), reduced_case([100.] * 8760)):
        raw = original.model_dump(mode='json')
        zone = raw['zones'][0]
        zone['floor_area_m2'] *= factor
        zone['surfaces'][0]['area_m2'] *= factor
        zone['heating_capacity_w'] = 1e9  # Both actual and counterfactual unbounded here.
        for hour in zone['hours']:
            hour['internal_gains_w'] *= factor
            hour['airflow_m3_h'] = (10. * factor) / .34
        scaled.append(thermal.Building.model_validate(raw))
    base_case, physical_case = scaled
    services = source_services([20. * factor] * 8760, [30. * factor] * 8760, [40. * factor] * 8760)
    ledger = gains.build_source_ledger(base_case, physical_case, services, {'Z1': [.01 * factor] * 8760})
    actual = thermal.calculate(physical_case, include_hourly=True)
    report = gains.calculate(physical_case, actual, source_ledger=ledger, services=services)
    assert max(abs(r['zones']['Z1']['air_temperature_c'] - 20.) for r in actual['hourly']) < 1e-9
    assert max(abs(r['zones']['Z1']['power_w'] - 100. * factor) for r in actual['hourly']) < 1e-7
    assert report['actual_heating_kwh'] == pytest.approx(100. * factor * 8.760, rel=0, abs=1e-7)
    assert report['heating_without_interior_gains_kwh'] == pytest.approx(200. * factor * 8.760, rel=0, abs=1e-7)
    section = report['section_E']
    assert section['data_available'] and gains.complete_reporting_data(section), section.get('blocking_reasons')
    assert section['heating']['useful_gains_kwh']['people'] == pytest.approx(20. * factor * 8.760, rel=0, abs=1e-7)
    assert section['heating']['useful_gains_kwh']['lighting_technology'] == pytest.approx(80. * factor * 8.760, rel=0, abs=1e-7)
    assert section['heating']['useful_gains_kwh']['total'] == pytest.approx(100. * factor * 8.760, rel=0, abs=1e-7)
    assert section['audit']['bookkeeping_roundoff_kwh'] > 1e-8
    assert not section['audit']['accounting_epsilon_is_normative_tolerance']
    assert not section['calculation_methods_accepted'] and not section['can_issue']


def test_native_printed_rows_use_observation_intervals_and_independent_face_sums():
    """Preserved .33 proxy, not a normatively adopted air-capacity convention."""
    import fitz
    base = ROOT / 'artifacts/penb-seasonal-completion-2026-10-25'
    pdf = base / 'deksoft/protokol-penb-1007806.pdf'
    counter = base / 'pipeline/section-E-left-comparison-1007806/diagnostic_native_operator_point33-counterfactual.json.gz'
    actual_path = base / 'deksoft/actual-native-proxy-lighting-1007794/proxy-result.json.gz'
    if not all(p.exists() for p in (pdf, counter, actual_path)):
        pytest.skip('Local source-evidence files unavailable; this is not a passed native comparison')
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == '5701265982df31897b212d88fda13d74103785f75536980af9863817d0b92397'
    assert hashlib.sha256(counter.read_bytes()).hexdigest() == 'c891ad1487b3ce2d6b08ec5bc9a503658f209f47cbb4ce068f7aa188be468a6d'
    assert hashlib.sha256(actual_path.read_bytes()).hexdigest() == '39bebcefbe331e6a095e4237ffbd34f01203af3df660f91a54bc6aaf1eb323f4'
    with fitz.open(pdf) as document:
        page = document[4].get_text()
    for text in ('8.32', '0.83', '0.00', '9.14', '0.57', '2.38', '2.96'):
        assert text in page
    assert re.search(r'Prostup tepla obálkou budovy\s+MWh/rok\s+8\.32', page)
    assert re.search(r'Vnitřní zisky - osvětlení a\s+technologie\s+2\.38', page)
    without = json.loads(gzip.decompress(counter.read_bytes()))
    actual = json.loads(gzip.decompress(actual_path.read_bytes()))
    rows = [m['modes']['heating'] for m in without['monthly_zone_balance']['zones']['Z1']]
    heating_hours = sum(r['hours'] for r in rows)
    assert heating_hours == sum(r['zones']['Z1']['power_w'] > 1e-7 for r in without['hourly']) == 6450
    transmission = sum(r['transmission_loss_kwh'] for r in rows)
    bridges = sum(r['thermal_bridges_loss_kwh'] for r in rows)
    storage = sum(r['air_furniture_storage_kwh'] for r in rows)
    ventilation = sum(r['ventilation_loss_kwh'] for r in rows)
    envelope = transmission + bridges + storage
    total = envelope + ventilation
    assert storage > 80.  # H-mask storage does not vanish with annual storage.
    assert total == pytest.approx(without['annual_heating_need_kwh'], rel=0, abs=1e-7)
    assert abs(without['annual_balance']['storage_change_kwh']) < 1e-7
    useful = without['annual_heating_need_kwh'] - actual['annual_heating_need_kwh']
    observed = dict(envelope=Decimal('8.32'), ventilation=Decimal('0.83'), infiltration=Decimal('0.00'),
        total=Decimal('9.14'), useful_total=Decimal('2.96'))
    predicted_kwh = dict(envelope=envelope, ventilation=ventilation, infiltration=0., total=total, useful_total=useful)
    half_printed_step_mwh = Decimal('0.005')
    for key, value in predicted_kwh.items():
        assert abs(Decimal(str(value)) / 1000 - observed[key]) < half_printed_step_mwh
    # Separately rounded row totals need not add arithmetically after printing.
    assert Decimal('0.57') + Decimal('2.38') != observed['useful_total']
