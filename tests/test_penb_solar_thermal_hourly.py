import hashlib
import json
import math
from pathlib import Path
import numpy as np
import pytest
from backend import penb_solar_thermal_hourly as solar


def spec(**updates):
    basis=dict(title='Authored synthetic product and layout',edition='2026-10-31',
        locator='Independent solar integration checks, not a real installed product',sha256='a'*64)
    raw=dict(method=solar.METHOD,source_basis=basis,interpretation_basis=basis,
        layout='solar_only_buffer_external_backup_DHW_first_H_bottom',
        collector=dict(source_basis=basis,area_m2=6,peak_efficiency=.8,incidence_modifier=1.,
            linear_loss_w_m2k=3,quadratic_loss_w_m2k2=.01,loop_loss_w_k=2,
            mass_flow_kg_s=.12,pump_w=20,controller_w=1,azimuth_deg=180,tilt_deg=40),
        store=dict(source_basis=basis,volume_l=300,layer_volume_fractions=[.25]*4,
            layer_loss_w_k=[.25]*4,ambient_c=10,maximum_c=90,solar_heat_exchanger_w_k=800),
        serve_heating=True,serve_dhw=True,heating_minimum_c=30,cold_water_c=10,
        hot_water_c=55,substeps_per_hour=1)
    raw.update(updates)
    return solar.System.model_validate(raw)


def test_mixing_preserves_enthalpy_and_stable_order():
    t=[80.,20.,65.,35.];c=[.3,.6,.1,.2]
    got=solar.mix_inversions(t,c)
    assert np.dot(got,c)==pytest.approx(np.dot(t,c),abs=1e-12)
    assert np.all(np.diff(got)>=0)
    assert np.array_equal(solar.mix_inversions(got,c),got)


def test_piston_draw_matches_independent_two_layer_example():
    # 50l at60C withdrawn through a mixer at50C requires40l hot from60C.
    t,q,litres=solar.withdraw_dhw([30.,60.],[100.,100.],10.,50.,50*.00116*40)
    assert litres==pytest.approx(40)
    assert t==pytest.approx([22,48])
    assert q==pytest.approx(50*.00116*40)
    assert np.dot([100.,100.],np.array([30.,60.])-t)*.00116==pytest.approx(q)


def test_below_minimum_is_not_full_temperature_dhw():
    t,q,litres=solar.withdraw_dhw([30.,40.],[100.,100.],10.,50.,1)
    assert q==litres==0
    assert t==pytest.approx([30.,40.])


def test_analytic_lossless_collector_and_capacity_cutout():
    s=spec();s.collector.linear_loss_w_m2k=0;s.collector.quadratic_loss_w_m2k2=0
    s.collector.loop_loss_w_k=0
    c=np.array([.1,.1,.1,.1]);t=np.array([40.,40.,40.,40.])
    after,q,col,loss,ret,on=solar.collector_step(s,t,c,500,10,40,1)
    assert q==pytest.approx(6*.8*500/1000,abs=1e-10)
    assert np.dot(c,after-t)==pytest.approx(q)
    assert col-loss==pytest.approx(q,abs=1e-10)
    assert on==pytest.approx(1)
    t=np.full(4,90.)
    assert solar.collector_step(s,t,c,1000,20,90,1)[1]==0


def test_collector_with_epb_sfh_parameters_matches_quadratic_balance():
    # EPB Center SFH case study, figures 14–16. Weather and starting
    # temperatures are prescribed here to isolate a single charging hour.
    s = spec()
    s.collector = s.collector.model_copy(update=dict(
        area_m2=5.02, peak_efficiency=.741, incidence_modifier=.94,
        linear_loss_w_m2k=3.491, quadratic_loss_w_m2k2=.015,
        loop_loss_w_k=7.51, mass_flow_kg_s=.1004, pump_w=33., controller_w=4.))
    s.store.solar_heat_exchanger_w_k = 750.
    s.store.volume_l = 150.
    s.store.layer_volume_fractions = [.01, .01, .48, .50]
    capacity = .00116 * s.store.volume_l * np.array(s.store.layer_volume_fractions)
    initial = np.full(4, 40.)
    irradiance, outdoor = 700., 10.
    total_capacity = math.fsum(capacity)
    slope = .5/total_capacity + 500./(.1004*4186.)
    delta = 40. - outdoor
    linear = 5.02*3.491 + 7.51
    quadratic = 5.02*.015
    a = quadratic*slope**2
    b = 1000. + slope*(linear + 2*quadratic*delta)
    available = 5.02*.741*.94*irradiance - linear*delta - quadratic*delta**2
    heat = 2*available/(b + math.sqrt(b*b + 4*a*available))
    loss = 7.51*(delta+slope*heat)/1000.
    charged, accepted, collector, loop, returned, runtime = solar.collector_step(
        s, initial, capacity, irradiance, outdoor, 40., 1.)
    assert accepted == pytest.approx(heat, abs=1e-10)
    assert loop == pytest.approx(loss, abs=1e-10)
    assert collector == pytest.approx(heat+loss, abs=1e-10)
    assert returned == pytest.approx(40.+heat/total_capacity, abs=1e-10)
    assert np.dot(capacity, charged-initial) == pytest.approx(heat, abs=1e-10)
    assert runtime == pytest.approx(1.)


def test_pump_threshold_and_darkness():
    s=spec();t=np.full(4,60.);c=np.full(4,.1)
    assert solar.collector_step(s,t,c,0,10,60,1)[1:4]==(0.,0.,0.)
    assert solar.collector_step(s,t,c,3,10,60,1)[1:4]==(0.,0.,0.)


@pytest.mark.parametrize(('irradiance', 'running'), [(12.49, False), (12.5, True), (12.51, True)])
def test_pump_threshold_straddles_three_times_the_electric_input(irradiance, running):
    s = spec()
    s.collector.linear_loss_w_m2k = 0.
    s.collector.quadratic_loss_w_m2k2 = 0.
    s.collector.loop_loss_w_k = 0.
    # 6 m² × 0.8 × 12.5 W/m² = 60 W thermal, against a 20 W pump.
    _, heat, _, _, _, runtime = solar.collector_step(
        s, np.full(4, 40.), np.full(4, .1), irradiance, 10., 40., 1.)
    assert runtime == pytest.approx(1. if running else 0.)
    assert heat == pytest.approx(6. * .8 * irradiance / 1000. if running else 0.)


@pytest.mark.parametrize('duration', [1., .5])
def test_pump_uses_available_loop_heat_when_nearly_full_storage_limits_charge(duration):
    s = spec()
    s.collector.linear_loss_w_m2k = s.collector.quadratic_loss_w_m2k2 = s.collector.loop_loss_w_k = 0.
    headroom = .02  # Below 3 × 20 W × duration, but 2.4 kW is available.
    start = np.full(4, s.store.maximum_c-headroom/.4)
    temperatures, heat, collected, losses, _, fraction = solar.collector_step(
        s, start, np.full(4, .1), 500., 10., start[0], duration)
    assert heat == pytest.approx(headroom, abs=1e-10)
    assert collected == pytest.approx(headroom) and losses == 0.
    assert temperatures == pytest.approx([s.store.maximum_c]*4)
    assert fraction*duration == pytest.approx(headroom/2.4)
    assert s.collector.pump_w*fraction*duration/1000 == pytest.approx(.020*headroom/2.4)
    # Irradiance below the operating threshold cannot charge even a little.
    assert solar.collector_step(s, start, np.full(4, .1), 12.49, 10., start[0], duration)[1] == 0.


def test_pump_free_loop_with_linear_losses_matches_closed_form():
    s = spec()
    s.collector.pump_w = 0.
    s.collector.quadratic_loss_w_m2k2 = 0.
    t = np.full(4, 40.)
    capacity = np.full(4, .1)

    # Uniform layers mix after the bottom charge. At 800 W/K the return
    # stays on the lower temperature bound for this mass flow. The one-hour
    # collector/loop balance then reduces to a single linear equation in q.
    slope_k_per_kwh = 1. / (2 * .4) + 1000. / (2 * .12 * 4186.)
    expected_q = (2400. - 20. * 30.) / (1000. + 20. * slope_k_per_kwh)
    expected_mean_c = 40. + slope_k_per_kwh * expected_q
    expected_loop_loss = 2. * (expected_mean_c - 10.) / 1000.
    after, q, collector, loss, returned, fraction = solar.collector_step(
        s, t, capacity, 500., 10., 40., 1.)

    assert q == pytest.approx(expected_q, abs=1e-10)
    assert loss == pytest.approx(expected_loop_loss, abs=1e-10)
    assert collector == pytest.approx(expected_q + expected_loop_loss, abs=1e-10)
    assert fraction == pytest.approx(1.)
    assert returned == pytest.approx(40. + expected_q / .4)
    assert after == pytest.approx([returned] * 4)

    audit = solar.auxiliary_equation_comparison(s.collector, [
        dict(accepted_solar_kwh=q, collector_kwh=collector, loop_loss_kwh=loss, pump_runtime_h=fraction, pump_kwh=0.),
        dict(accepted_solar_kwh=0., collector_kwh=0., loop_loss_kwh=0., pump_runtime_h=0., pump_kwh=0.),
    ])
    assert audit['applied_auxiliary_kwh'] == audit['printed_auxiliary_kwh'] == .002
    assert audit['printed_minus_applied_kwh'] == 0.


def test_periodic_48h_physical_balance_and_auxiliary_units():
    s=spec();n=48
    result=solar.calculate(s,[.1]*n,[.2]*n,[0.]*6+[800.]*12+[0.]*12+[800.]*12+[0.]*6,[10.]*n)
    a=result['annual']
    assert result['periodic_temperature_error_k']<1e-8
    assert result['maximum_hourly_balance_error_kwh']<1e-8
    assert a['accepted_solar_kwh']==pytest.approx(a['heating_kwh']+a['dhw_kwh']+a['store_loss_kwh'],abs=1e-8)
    assert a['collector_kwh']-a['loop_loss_kwh']==pytest.approx(a['accepted_solar_kwh'],abs=1e-8)
    assert a['controller_kwh']==pytest.approx(.048)
    assert a['pump_kwh']<=.02*n
    assert a['heating_kwh']+a['dhw_kwh']>0
    assert not result['method_normative_acceptance']


@pytest.mark.parametrize('field,value', [('serve_heating',False),('serve_dhw',False)])
def test_unserved_port_cannot_be_dropped(field,value):
    s=spec(**{field:value})
    with pytest.raises(ValueError,match='Neobsluhovaná'):
        solar.calculate(s,[1]*24,[1]*24,[300]*24,[10]*24)


def test_unknown_warm_ambient_is_rejected_instead_of_claiming_free_solar():
    raw=spec().model_dump(mode='json');raw['store']['ambient_c']=20
    with pytest.raises(ValueError,match='okolní teplo'):
        solar.System.model_validate(raw)


def test_selected_service_fork_is_exact_reversible_projection_of_unchanged_core():
    root=Path(__file__).resolve().parents[1]/'backend'
    source=(root/'penb_systems.py').read_text()
    projection=json.loads((root/'solar-thermal-services-projection.json').read_text())
    assert hashlib.sha256(source.encode()).hexdigest()==projection['source_sha256']
    fork=(root/'penb_solar_thermal_services.py').read_text()
    fork=fork[fork.index('def calculate(thermal,'):]
    for original,replacement in reversed(projection['patches']):
        assert fork.count(replacement)==1
        fork=fork.replace(replacement,original)
    assert fork==source[source.index('def calculate(thermal,'):]


def test_h_solar_candidate_binds_original_and_post_measure_operands():
    from types import SimpleNamespace
    from backend import penb_alternative_registry as registry
    from backend.penb_active_composition import physical_sha
    from backend.penb_alternative_models import Candidate
    from backend.penb_alternative_pv import digest
    from backend.penb_alternative_solar_thermal import SolarThermalAlternative, bind_system, validate_recommendation
    from test_epb_building import analytic_case
    from test_penb_alternative_cashflow import candidate

    proposal = candidate('renewables')
    proposal['design']['provider_id'] = 'renewables_solar_thermal_v1'
    proposal = Candidate.model_validate(proposal)
    solar_design = spec()
    physical = analytic_case()
    compiled = {'actual': physical, 'services': {'dhw_l': [1.]}}
    basis = solar_design.source_basis.model_copy(update={'sha256': proposal.design.source_ref.asset_sha256})
    design = SolarThermalAlternative(assessment_id=proposal.id, source_basis=basis,
        physical_input_sha256=physical_sha(physical), services_sha256=digest(compiled['services']),
        after_solar_thermal=solar_design)
    inspected = registry.inspect_design(proposal, design.model_dump(mode='json'))
    assert inspected['typed_payload_validated'] and inspected['state'] == 'provider_not_implemented'
    cfg = SimpleNamespace(pv=SimpleNamespace(immersion_kw=0., thermal_preheater=None, battery_kwh=0.),
        hot_water=SimpleNamespace(enabled=True, hot_c=55., cold_c=10.), solar_transposition='perez')
    assert bind_system(design, compiled, cfg) == solar_design
    package = SimpleNamespace(solar_designs={proposal.id: design})
    assert validate_recommendation(package, compiled, cfg) == design
    with pytest.raises(ValueError, match='vlastní zdrojový návrh'):
        validate_recommendation(package, compiled, cfg, installed=solar_design)
    with pytest.raises(ValueError, match='Společné řízení'):
        validate_recommendation(package, compiled, cfg, active_systems=object())
    with pytest.raises(ValueError, match='tepelnému modelu nebo službám'):
        validate_recommendation(package, dict(compiled, services={}), cfg)
    with pytest.raises(ValueError, match='tepelnému modelu nebo službám'):
        bind_system(design, dict(compiled, services={}), cfg)
    with pytest.raises(ValueError, match='odkazovaného originálu'):
        registry.inspect_design(proposal, design.model_copy(update={
            'source_basis': basis.model_copy(update={'sha256':'b'*64})}).model_dump(mode='json'))


def test_h_solar_pair_only_enables_candidate_in_after_case(monkeypatch):
    from backend import penb_alternative_solar_thermal as provider, penb_pipeline_calculation as pipeline

    calls = []
    design, doc, cfg = object(), object(), object()
    def calculate(compiled, configuration, *, source_document, solar_alternative_design, progress):
        assert compiled == {'services': {}}
        assert configuration is cfg and source_document is doc
        compiled['services']['mutation'] = True
        calls.append(solar_alternative_design)
        return len(calls)

    monkeypatch.setattr(pipeline, 'calculate', calculate)
    prepared = dict(compiled={'services': {}}, configuration=cfg, document=doc, design=design)
    observed = []
    def observe(role, configuration, compiled, result):
        observed.append((role, compiled['services']['mutation'], result))

    assert provider.calculate_pair(prepared, result_observer=observe) == {'before': 1, 'after': 2}
    assert observed == [('before', True, 1), ('after', True, 2)]
    assert calls == [None, design]
    assert prepared['compiled'] == {'services': {}}


def test_h_solar_physical_book_replays_hourly_import_and_rejects_tampering(monkeypatch):
    from copy import deepcopy
    from backend import penb_alternative_solar_thermal as provider
    from backend import penb_solar_thermal_main as main, penb_solar_thermal_services as services

    rows = [dict(hour_of_year=i+1, grid_all_kwh=.3, export_kwh=.1) for i in range(8760)]
    saved = dict(fuel_energy_output_basis='net_calorific_value', hourly=rows, annual_nonrenewable_primary_kwh=900.)
    result = {'cases': {'actual': {'systems': deepcopy(saved), 'thermal': {}}}}
    compiled = {'services': {'other_electricity_kwh': [.2]*8760}}
    system = spec()
    monkeypatch.setattr(main, 'context', lambda *args: {'system': system})

    def recalculate(*args, solar_context, include_hourly_carriers):
        assert include_hourly_carriers and solar_context['system'] == system
        return dict(saved, hourly_carriers_kwh={'gas': [.7]*8760, 'onsite_solar_thermal': [1.2]*8760})

    monkeypatch.setattr(services, 'calculate', recalculate)
    book = provider.physical_book(None, compiled, result, 'building', system=system)
    assert [(port.direction, port.port_id, port.hourly_kwh[0]) for port in book.ports] == [
        ('import', 'gas', .7), ('import', 'grid', .3), ('actual_export', 'grid', .1)]
    from backend import penb_systems
    from backend.penb_alternative_models import Candidate
    from test_penb_alternative_cashflow import candidate

    raw = candidate('renewables')
    raw['design']['provider_id'] = 'renewables_solar_thermal_v1'
    raw['economics']['tariffs'][-1]['port_id'] = 'grid'
    proposal = Candidate.model_validate(raw)
    before = deepcopy(result)
    before['cases']['actual']['systems']['annual_nonrenewable_primary_kwh'] = 1000.
    monkeypatch.setattr(penb_systems, 'calculate', lambda *args, **kwargs: dict(
        saved, annual_nonrenewable_primary_kwh=1000., hourly_carriers_kwh={'gas': [.9]*8760}))
    assessed = provider.compare_costs(dict(configuration=None, compiled=compiled, system=system,
        binding={'project_id':'building'}, proposal=proposal), {'before':before, 'after':result})
    assert assessed['cashflow']['annual_saving_czk'] == pytest.approx(.2*8760*2.5-75.)
    assert assessed['derived_assessment']['ecological']
    result['cases']['actual']['systems']['hourly'][0]['grid_all_kwh'] = .2
    with pytest.raises(ValueError, match='nového výpočtu'):
        provider.physical_book(None, compiled, result, 'building', system=system)


def test_h_solar_dispatch_requires_fresh_review_of_both_sides(monkeypatch):
    from backend import penb_alternative_solar_thermal as provider, penb_alternative_study as dispatcher

    assert dispatcher._provider('renewables_solar_thermal_v1') is provider
    assert 'renewables_solar_thermal_v1' in dispatcher.IMPLEMENTED
    prepared = dict(document=object(), before={'role':'before'}, after={'role':'after'},
                    binding={'project_id':'building'})
    results = {'before': {'energy': 2}, 'after': {'energy': 1}}
    monkeypatch.setattr(provider, 'prepare', lambda *args: prepared)
    monkeypatch.setattr(provider, 'calculate_pair', lambda *args, **kwargs: results)
    monkeypatch.setattr(provider, 'compare_costs', lambda *args: {'saving': 1})
    monkeypatch.setattr(provider, '_review_energy', lambda doc,current,result: dict(
        physical_energy_pair_side_verified=current['role']=='before', blockers=['changed solar heat']))
    with pytest.raises(ValueError, match='changed solar heat'):
        provider.run('building', 1, 'study', 'solar')
    monkeypatch.setattr(provider, '_review_energy', lambda *args: dict(
        physical_energy_pair_side_verified=True, blockers=[]))
    result = provider.run('building', 1, 'study', 'solar')
    assert set(result['reviews']) == {'before', 'after'}
    assert result['comparison'] == {'saving': 1}


def test_solar_alternative_keeps_its_own_measure_in_combined_package():
    from backend.penb_alternative_solar_thermal import SolarThermalAlternative
    from backend.penb_pipeline_measures import Package
    from backend.penb_recommendation_factory import CombinationContext, compose
    from backend.penb_alternative_intake import digest

    system = spec()
    basis = system.source_basis.model_dump(mode='json')
    baseline = Package.model_validate(dict(id='baseline', source_basis=basis,
        changes=[dict(id='wall', title='Insulate facade', source_basis=basis,
            path='constructions.wall.u_w_m2k', value=.2)],
        measures=[dict(id='wall', description='Insulate the exterior facade.', technical_feasibility_basis=basis)],
        indoor_environment_and_cost_effectiveness_basis=basis))
    design = SolarThermalAlternative(assessment_id='solar', source_basis=basis,
        physical_input_sha256='a'*64, services_sha256='b'*64, after_solar_thermal=system)
    context = CombinationContext(kind='penb_source_combination_context_v1',
        package_id='recommendation', study_id='study', baseline_package_sha256=digest(baseline.model_dump(mode='json')),
        selected_candidate_ids=['solar'], source_basis=basis, indoor_environment_and_cost_effectiveness_basis=basis)
    package = Package.model_validate_json(compose(baseline, {'solar':design}, context).model_dump_json())
    assert package.solar_designs == {'solar':design}
    assert package.alternative_measure_ids == {'solar':['solar']}
    assert package.measures[-1].reporting_step == 'systems'
    wrong = package.model_dump(mode='json')
    wrong['alternative_measure_ids']['solar'] = ['wall']
    with pytest.raises(ValueError, match='své vybrané alternativě'):
        Package.model_validate(wrong)


def test_warm_air_does_not_clip_eq57_root_to_the_optical_gain():
    s = spec()
    s.collector.quadratic_loss_w_m2k2 = 0.
    temperatures = np.full(4, 10.)
    capacity = np.full(4, .087)
    _, delivered, collector, loss, _, runtime = solar.collector_step(
        s, temperatures, capacity, 100., 40., 10., 1.)
    # With equal starting layer temperatures, bottom charging mixes all four
    # layers. The declared exchanger yields a return at the bottom limit.
    slope = 1/(2*sum(capacity)) + 1000/(2*.12*4186)
    expected = (.48 + .020*30)/(1 + .020*slope)
    assert delivered == pytest.approx(expected, abs=1e-11)
    assert delivered > .48
    assert loss < 0.
    assert collector - loss == pytest.approx(delivered)
    assert runtime == pytest.approx(1.)


def test_printed_pump_equations_are_compared_to_physical_runtime():
    collector = spec().collector
    rows = [
        dict(accepted_solar_kwh=0., collector_kwh=0., loop_loss_kwh=0., pump_kwh=0., pump_runtime_h=0.),
        dict(accepted_solar_kwh=0., collector_kwh=0., loop_loss_kwh=0., pump_kwh=0., pump_runtime_h=0.),
        dict(accepted_solar_kwh=.4, collector_kwh=.5, loop_loss_kwh=.1, pump_kwh=.01, pump_runtime_h=.5),
    ]
    audit = solar.auxiliary_equation_comparison(collector, rows)
    assert audit['zero_output_hours'] == 2
    assert audit['applied_pump_runtime_h'] == pytest.approx(.5)
    assert audit['applied_auxiliary_kwh'] == pytest.approx(.013)
    assert audit['printed_auxiliary_kwh'] == pytest.approx(.043)
    assert audit['printed_minus_applied_kwh'] == pytest.approx(.03)
    assert not audit['printed_comparison_used_for_delivered_energy']
    rows[0]['collector_kwh'] = .1
    with pytest.raises(ArithmeticError, match='výstup|Výstup'):
        solar.auxiliary_equation_comparison(collector, rows)
    rows[0]['collector_kwh'] = 0.
    rows[-1]['pump_runtime_h'] = .25
    with pytest.raises(ArithmeticError, match='době chodu'):
        solar.auxiliary_equation_comparison(collector, rows)


def test_auxiliary_equation_comparison_uses_elapsed_subhour_time():
    collector = spec().collector
    rows = [dict(duration_h=.25, accepted_solar_kwh=0., collector_kwh=0., loop_loss_kwh=0.,
                 pump_runtime_h=0., pump_kwh=0.),
            dict(duration_h=.75, accepted_solar_kwh=.3, collector_kwh=.4, loop_loss_kwh=.1,
                 pump_runtime_h=.5, pump_kwh=.01)]
    audit = solar.auxiliary_equation_comparison(collector, rows)
    assert audit['zero_output_hours'] == .25
    assert audit['controller_kwh'] == .001
    assert audit['printed_pump_kwh'] == .005
    assert audit['applied_pump_kwh'] == .01
    rows[1]['duration_h'] = .25
    with pytest.raises(ArithmeticError, match='Neplatný krok'):
        solar.auxiliary_equation_comparison(collector, rows)


@pytest.mark.parametrize('substeps', [1, 4])
def test_cold_start_cutout_and_two_service_draws_close_the_same_physical_ledger(substeps):
    raw = spec().model_dump(mode='json')
    raw['cold_start_boundary_basis'] = raw['source_basis']
    raw['substeps_per_hour'] = substeps
    raw['store'].update(volume_l=100., maximum_c=60., layer_loss_w_k=[0.] * 4)
    raw['collector'].update(linear_loss_w_m2k=0., quadratic_loss_w_m2k2=0., loop_loss_w_k=0.)

    result = solar.calculate(raw, [0., 0., .2], [0., 0., .5], [1000., 1000., 0.], [10.] * 3)
    first, cutout, dark = result['hourly']

    # Full optical output is 4.8 kW. The tank stores at most
    # 100 l × 1.16 Wh/(l K) × 50 K = 5.8 kWh above the inlet.
    assert first['stored_energy_kwh'] == pytest.approx(4.8)
    assert first['pump_runtime_h'] == pytest.approx(1.)
    assert cutout['accepted_solar_kwh'] == pytest.approx(1.)
    assert cutout['layer_temperatures_c'] == pytest.approx([60.] * 4)
    assert cutout['pump_runtime_h'] == pytest.approx(1. / 4.8)
    assert cutout['pump_kwh'] == pytest.approx(.020 / 4.8)
    assert dark['pump_runtime_h'] == dark['pump_kwh'] == 0.
    assert dark['controller_kwh'] == .001
    assert dark['dhw_kwh'] == pytest.approx(.5)
    assert dark['heating_kwh'] == pytest.approx(.2)
    assert dark['stored_energy_kwh'] == pytest.approx(5.1)
    assert result['maximum_hourly_balance_error_kwh'] < 1e-10
    audit = result['auxiliary_equation_comparison']
    assert audit['applied_auxiliary_kwh'] == pytest.approx(.020 * (1. + 1. / 4.8) + .003)
    assert audit['printed_auxiliary_kwh'] == pytest.approx(.023)
    assert result['method_normative_acceptance'] is False


def test_downstream_preheat_uses_lukewarm_water_and_preserves_storage_energy():
    temperatures = [20., 40.]
    volumes = [50., 50.]
    after, extracted, litres = solar.withdraw_dhw(
        temperatures, volumes, 10., 55., 20*.00116*45, preheat=True)
    assert litres == pytest.approx(20.)
    assert extracted == pytest.approx(20*.00116*30)
    assert after.tolist() == pytest.approx([16., 32.])
    assert np.dot(volumes, np.array(temperatures)-after)*.00116 == pytest.approx(extracted)


def test_thermostatic_full_temperature_cycle_and_sourced_preheat_resolution():
    raw = spec(serve_heating=False).model_dump(mode='json')
    raw['store'].update(volume_l=30., layer_loss_w_k=[0.]*4)
    raw['collector'].update(linear_loss_w_m2k=0., quadratic_loss_w_m2k2=0., loop_loss_w_k=0.)
    inputs = ([0.], [1.6], [.8/.0048], [10.])
    with pytest.raises(ArithmeticError, match='cyklus délky 2'):
        solar.calculate(raw, *inputs)
    raw['dhw_preheat_before_backup_basis'] = raw['source_basis']
    result = solar.calculate(raw, *inputs)
    assert result['dhw_draw_boundary'] == 'preheat_before_external_backup'
    assert result['annual']['dhw_kwh'] == pytest.approx(.8)
    assert result['annual']['accepted_solar_kwh'] == pytest.approx(.8)
    assert result['annual']['storage_change_kwh'] == pytest.approx(0.)
    assert result['periodic_temperature_error_k'] < 1e-8


def test_preheat_bypasses_layers_at_or_below_the_cold_supply():
    after, extracted, litres = solar.withdraw_dhw([5., 10.], [50., 50.],
        10., 55., 1., preheat=True)
    assert after.tolist() == [5., 10.]
    assert extracted == litres == 0.


def test_declared_cold_start_keeps_thermostatic_threshold_and_accounts_final_stock():
    raw = spec(serve_heating=False).model_dump(mode='json')
    raw['store'].update(volume_l=30., layer_loss_w_k=[0.]*4)
    raw['collector'].update(linear_loss_w_m2k=0., quadratic_loss_w_m2k2=0., loop_loss_w_k=0.)
    raw['cold_start_boundary_basis'] = raw['source_basis']
    result = solar.calculate(raw, [0.]*3, [1.6]*3, [.8/.0048]*3, [10.]*3)
    assert result['storage_state_boundary'] == 'cold_start_no_integrated_heater'
    assert result['periodic_temperature_error_k'] is None
    assert result['initial_layer_temperatures_c'] == [10.]*4
    assert [row['dhw_kwh'] for row in result['hourly']] == pytest.approx([0., 0., 1.6])
    assert result['annual']['storage_change_kwh'] == pytest.approx(.8)
    assert result['annual']['accepted_solar_kwh'] == pytest.approx(1.6 + .8)


def test_h_solar_replacement_keeps_source_in_both_case_requests(monkeypatch):
    from backend import penb_alternative_solar_thermal as provider, penb_pipeline_calculation as pipeline
    from backend.penb_solar_thermal_main import digest

    installed = spec()
    upgraded = spec()
    upgraded.collector.area_m2 *= 2
    design = provider.SolarThermalAlternative(assessment_id='replacement',
        source_basis=upgraded.source_basis, physical_input_sha256='a'*64, services_sha256='b'*64,
        after_solar_thermal=upgraded, installed_system_sha256=digest(installed.model_dump(mode='json')))
    provider.validate_replacement(design,installed)
    with pytest.raises(ValueError,match='chybějící'):
        provider.validate_replacement(design,None)
    with pytest.raises(ValueError,match='shodným otiskem'):
        provider.validate_replacement(design,upgraded)
    with pytest.raises(ValueError,match='odlišnou'):
        provider.validate_replacement(design.model_copy(update={'after_solar_thermal':installed}),installed)

    def calculate(compiled, cfg, *, solar_thermal, solar_alternative_design, **kwargs):
        assert solar_thermal == installed
        if solar_alternative_design:
            provider.validate_replacement(solar_alternative_design,solar_thermal)
            return solar_alternative_design.after_solar_thermal
        return solar_thermal

    monkeypatch.setattr(pipeline,'calculate',calculate)
    prepared = dict(compiled={}, configuration=None, document=None, design=design,
        before=dict(solar_installed=installed))
    assert provider.calculate_pair(prepared) == {'before':installed,'after':upgraded}
