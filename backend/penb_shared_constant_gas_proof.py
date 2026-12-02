"""Independent bounded H+TV accounting for one declared seasonal gas source.

Input evidence is physical/provenance data, never an approval receipt.  Every
call recomputes the hourly source, loss, time and auxiliary identities from the
current Assessment and its own thermal/service outputs.  Thermal-method,
lighting and whole-PENB acceptance belong to other component reviews.
"""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import Field
from .models import Model
from .penb_normative import Basis

METHOD = 'declared-seasonal-constant-single-gas-shared-H-TV-v1'
SUPPORTED_RANGE = dict(
    source='One physical gas boiler, independently documented seasonal service-average efficiencies on LHV',
    heating='Constant aggregate distribution and emission efficiencies; no recoverable losses',
    dhw='Explicit hot/cold temperatures, standing tank loss and continuous or documented draw-hour pipe loss',
    time='8760 explicit hours; one device time budget, full simultaneous service coverage',
    auxiliaries='External controlled operating-mean pump/control powers with independently declared hourly calendars',
    reference='Separately supplied classification/requirement thermal rows, current Czech replacement factors and sourced pump base',
    exclusions=['detailed_boiler', 'heat_pump', 'multiple_sources', 'source_active_or_standby_auxiliary',
        'heating_circuits', 'detailed_DHW_network', 'recoverable_system_losses', 'unmet_shared_runtime'],
)
SOURCE_REVIEW = [
    dict(source='ČSN EN 15316-1:2018', locator='6.7.1.3,6.8.2,6.9',
        primary_review_sha256='3f5f1a4cffc160c639c465718747a051e7a0ed9a14696498cebd170c5192fa01',
        scope='Service/generation energy allocation and one shared device; declared seasonal performance replaces detailed generator modelling.'),
    dict(source='ČSN73 0331-1:2020', locator='A.1.5 / A13, declared operating-mean input and sourced operating time',
        scope='Pump power and operating duration; a control-adjusted mean is not reduced twice.'),
    dict(source='Vyhláška264/2020 amended222/2024', locator='Annex1 table1, effective2024-09-01',
        scope='Reference H .92/.90/.88; TV .88, tank7/5 Wh/(L.day), pipes150 Wh/(m.day); inherited undefined operating conditions.'),
]


class SeasonalEfficiencies(Model):
    source_basis: Basis
    operating_basis: Literal['documented_seasonal_service_average']
    energy_basis: Literal['net_calorific_value']
    heating: float = Field(gt=0, le=1.2)
    dhw: float = Field(gt=0, le=1.2)


class AggregateHeating(Model):
    distribution_basis: Basis
    emission_basis: Basis
    distribution_efficiency: float = Field(gt=0, le=1)
    emission_efficiency: float = Field(gt=0, le=1)
    reference_distribution_boundary: Literal['inside_system_boundary']
    reference_boundary_basis: Basis


class AggregateHotWater(Model):
    temperatures_basis: Basis
    water_capacity_basis: Basis
    water_capacity_kj_l_k: float = Field(gt=0, le=10)
    tank_basis: Basis
    pipes_basis: Basis
    pipe_operating_time_basis: Basis
    hot_c: float
    cold_c: float
    storage_l: float = Field(ge=0, le=1e5)
    storage_loss_wh_l_day: float = Field(ge=0, le=50)
    pipe_length_m: float = Field(ge=0, le=1e4)
    pipe_loss_wh_m_day: float = Field(ge=0, le=2000)
    pipe_loss_operation: Literal['continuous', 'draw_hours']


class PumpFacts(Model):
    mean_power_basis: Basis
    control_basis: Basis
    operating_time_basis: Basis
    pump_power_basis: Literal['unregulated_rated', 'control_adjusted_average']
    pump_rated_power_w: float = Field(ge=0, le=1e6)
    pump_control_factor: float = Field(gt=0, le=1)
    regulation_power_w: float = Field(ge=0, le=1e6)
    other_power_w: float = Field(ge=0, le=1e6)
    operating_fraction: list[float] = Field(min_length=8760, max_length=8760)
    operation: Literal['when_service_demand', 'continuous']


class SharedConstantGasEvidence(Model):
    method: Literal['declared-seasonal-constant-single-gas-shared-H-TV-v1']
    input_basis: Basis
    source_time_basis: Basis
    efficiencies: SeasonalEfficiencies
    heating: AggregateHeating
    hot_water: AggregateHotWater
    heating_pump: PumpFacts
    dhw_pump: PumpFacts


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _close(found, expected, label):
    if type(found) not in (int, float) or not math.isfinite(found) or not math.isclose(
            found, expected, rel_tol=2e-11, abs_tol=2e-9):
        raise ValueError('Neuzavřená H/TV aritmetika: '+label)


def _series(value, label, *, fraction=False):
    rows = value if isinstance(value, list) else [value]*8760
    if len(rows) != 8760 or any(type(v) not in (float, int) or not math.isfinite(v) or
            v < 0 or fraction and v > 1 for v in rows):
        raise ValueError('Chybí konečná8760hodinová řada: '+label)
    return rows


def _pump(aux, facts, demand, *, reference=False):
    if aux is None:
        raise ValueError('Čerpadlo nemá výslovný příkonový a časový vstup.')
    for key in ['pump_power_basis', 'pump_rated_power_w', 'pump_control_factor',
                'regulation_power_w', 'other_power_w', 'operation']:
        if getattr(aux, key) != getattr(facts, key):
            raise ValueError('Zdrojová fakta čerpadla nesouhlasí s operandem '+key)
    fractions = _series(aux.operating_fraction, 'pump.operating_fraction', fraction=True)
    if fractions != _series(facts.operating_fraction, 'evidence.pump.fraction', fraction=True):
        raise ValueError('Zdrojový provozní kalendář čerpadla nesouhlasí.')
    base = aux.pump_rated_power_w/(aux.pump_control_factor if aux.pump_power_basis == 'control_adjusted_average' else 1.)
    power = base*(.54 if reference else aux.pump_control_factor)+aux.regulation_power_w+aux.other_power_w
    times = [f if aux.operation == 'continuous' or q > 1e-9 else 0. for f, q in zip(fractions, demand)]
    return [power*t/1000 for t in times], math.fsum(times), power


def validate_inputs(c, evidence):
    e = SharedConstantGasEvidence.model_validate(evidence.model_dump(mode='json')
        if isinstance(evidence, SharedConstantGasEvidence) else evidence)
    p = c.shared_heating_dhw_supply
    if p is None or len(p.sources) != 1:
        raise ValueError('Rozsah vyžaduje právě jeden fyzický sdílený zdroj H+TV.')
    s = p.sources[0]
    if s.kind != 'boiler' or s.carrier != 'gas' or s.performance_basis != 'net_calorific_value':
        raise ValueError('Rozsah vyžaduje plynový kotel s doloženým sezonním LHV základem.')
    if s.boiler is not None or s.seasonal_heat_pump is not None or s.auxiliary_active_w or s.auxiliary_standby_w:
        raise ValueError('Podrobný zdroj, TČ nebo nealokovaná zdrojová pomocná energie jsou mimo tento rozsah.')
    if c.heating_supply is not None or c.dedicated_dhw_supply is not None or c.heating_circuits or c.dhw_distribution is not None:
        raise ValueError('Aktivní podrobné či další zdroje/rozvody nahrazují tuto souhrnnou větev.')
    if not c.hot_water.enabled or c.heating.recoverable_distribution_fraction or c.hot_water.recoverable_loss_fraction:
        raise ValueError('Rozsah vyžaduje H+TV bez využitelných soustavových ztrát.')
    for g in [c.heating, c.hot_water.generator]:
        if g.performance != 1 or g.auxiliary_active_w != 0 or g.seasonal_heat_pump is not None:
            raise ValueError('Souhrnná výrobní účinnost nebo pomocná energie by byla počítána dvakrát.')
    for key, value in [('heating_performance', e.efficiencies.heating), ('dhw_performance', e.efficiencies.dhw)]:
        _close(getattr(s, key), value, 'documented seasonal '+key)
    for key in ['distribution_efficiency', 'emission_efficiency']:
        _close(getattr(c.heating, key), getattr(e.heating, key), 'source '+key)
    for key in ['hot_c', 'cold_c', 'storage_l', 'storage_loss_wh_l_day', 'pipe_length_m', 'pipe_loss_wh_m_day']:
        _close(getattr(c.hot_water, key), getattr(e.hot_water, key), 'source TV '+key)
    if c.hot_water.pipe_loss_operation != e.hot_water.pipe_loss_operation:
        raise ValueError('Zdrojový časový základ ztrát potrubí nesouhlasí.')
    _close(e.hot_water.water_capacity_kj_l_k, 4.18, 'source water volumetric heat capacity kJ/(L.K)')
    return e, s


def _solar_heating(configuration, systems, solar_system, gross_heating):
    import numpy as np
    from . import penb_solar_thermal_hourly, penb_solar_thermal_main

    selected = penb_solar_thermal_hourly.System.model_validate(solar_system)
    if (not selected.serve_heating or selected.serve_dhw or selected.method_a_store is not None
            or selected.collector.loop_location is not None or configuration.pv.thermal_preheater is not None):
        raise ValueError('Tato přejímka plynu pokrývá pouze samostatnou solární podporu vytápění.')
    context = penb_solar_thermal_main.context(configuration, selected)
    fresh = penb_solar_thermal_hourly.calculate(
        selected, gross_heating, [0.] * 8760, context['irradiance'], context['outdoor'])
    delivered, auxiliary = [], []
    for index, (source, result, demand) in enumerate(
            zip(fresh['hourly'], systems['hourly'], gross_heating, strict=True), 1):
        for field in ('heating_kwh', 'dhw_kwh', 'pump_kwh', 'controller_kwh'):
            observed = result['solar_thermal_'+field]
            if isinstance(observed, np.floating):
                observed = float(observed)
            _close(observed, source[field], f'hour{index} solar {field}')
        delivered.append(min(float(source['heating_kwh']), demand))
        auxiliary.append(float(source['pump_kwh'] + source['controller_kwh']))
    return delivered, auxiliary


def verify(configuration, thermal, services, systems, evidence, *, purpose=None, solar_system=None):
    """Review one actually computed role, without a native-Q or cached PASS input."""
    c = configuration
    e, s = validate_inputs(c, evidence)
    if purpose not in (None, 'classification', 'requirement'):
        raise ValueError('Neznámý účel skutečně spočtené reference.')
    reference = purpose is not None
    ids = set(c.zones)
    rows = thermal['hourly']
    if len(rows) != 8760 or set(services['zones']) != ids or set(systems['zones']) != ids:
        raise ValueError('Role nemá8760hodin a shodnou úplnou sadu zón.')
    qh = []
    for row in rows:
        if set(row['zones']) != ids:
            raise ValueError('Hodinové tepelné řady mají jinou sadu zón.')
        values = [row['zones'][z]['power_w'] for z in ids]
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
            raise ValueError('Hodinová tepelná potřeba není konečná.')
        qh.append(math.fsum(max(0., v)/1000 for v in values))
    draws = [_series(services['zones'][z]['dhw_l'], 'DHW litres '+z) for z in sorted(ids)]
    water_l = [math.fsum(v) for v in zip(*draws)]
    w = c.hot_water
    eta_h = .92 if reference else s.heating_performance
    eta_w = .88 if reference else s.dhw_performance
    distribution = .9 if reference else c.heating.distribution_efficiency
    emission = .88 if reference else c.heating.emission_efficiency
    tank_loss = (7. if w.storage_l <= 400 else 5.) if reference else w.storage_loss_wh_l_day
    pipe_loss = 150. if reference else w.pipe_loss_wh_m_day
    gh = [q/(distribution*emission) for q in qh]
    gw = [v*e.hot_water.water_capacity_kj_l_k*(w.hot_c-w.cold_c)/3600+w.storage_l*tank_loss/24000+
        (1. if w.pipe_loss_operation == 'continuous' or v > 0 else 0.)*w.pipe_length_m*pipe_loss/24000 for v in water_l]
    solar_heat = solar_auxiliary = [0.] * 8760
    if solar_system is not None:
        if reference or 'solar_thermal' not in systems:
            raise ValueError('Solární podpora musí odpovídat aktuálnímu výsledku skutečné soustavy.')
        solar_heat, solar_auxiliary = _solar_heating(c, systems, solar_system, gh)
        gh = [q - solar for q, solar in zip(gh, solar_heat, strict=True)]
    fuel_h, fuel_w = [q/eta_h for q in gh], [q/eta_w for q in gw]
    maximum_runtime = None
    if not reference:
        hp = _series(s.heating_available_kw, 'available H kW')
        wp = _series(s.dhw_available_kw, 'available TV kW')
        hours = _series(s.available_hours, 'available hours', fraction=True)
        runtimes = []
        for n, (h, d, ph, pd, t) in enumerate(zip(gh, gw, hp, wp, hours)):
            if h > 0 and ph == 0 or d > 0 and pd == 0:
                raise ValueError('Zdroj má nenulovou službu bez dostupného výkonu.')
            runtime = (h/ph if ph else 0.)+(d/pd if pd else 0.)
            if runtime > t+1e-10:
                raise ValueError('Společný časový rozpočet H+TV nepokrývá hodinu '+str(n+1))
            runtimes.append(runtime)
        maximum_runtime = max(runtimes)
    ah, th, ph = _pump(c.heating.auxiliary_input, e.heating_pump, qh)
    if reference:
        from .penb_seasonal_gas import reference_input
        aux, binding = reference_input(c, purpose)
        if aux is None or systems.get('reference_heating_input_audit') != binding:
            raise ValueError('Reference nemá vlastní účelový příkonový/časový zdrojový kontrakt.')
        # The purpose-specific reference may have its own documented schedule.
        fractions = _series(aux.operating_fraction, 'reference H schedule', fraction=True)
        power = .54*(aux.pump_rated_power_w/aux.pump_control_factor if aux.pump_power_basis == 'control_adjusted_average' else aux.pump_rated_power_w)+aux.regulation_power_w+aux.other_power_w
        times = [f if aux.operation == 'continuous' or q > 1e-9 else 0. for f, q in zip(fractions, qh)]
        ah, th, ph = [power*t/1000 for t in times], math.fsum(times), power
    aw, tw, pw = _pump(w.generator.auxiliary_input, e.dhw_pump, gw, reference=reference)
    if len(systems['hourly']) != 8760:
        raise ValueError('Soustavový výstup nemá8760hodin.')
    battery_loss = {use: [0.] * 8760 for use in ('heating', 'dhw')}
    if not reference and c.pv.battery_subsystem is not None:
        book = systems['photovoltaic_battery_subsystem']['calculation']
        terminal = book['terminal_carrier_end_uses_kwh']
        gross = {'heating': [a + b for a, b in zip(ah, solar_auxiliary, strict=True)], 'dhw': aw}
        for use in battery_loss:
            battery_loss[use] = _series(book['battery_loss_by_slot_kwh'][use], use + ' allocated battery loss')
            grid = _series(terminal['electricity'][use], use + ' terminal grid electricity')
            onsite = _series(terminal['onsite_solar'][use], use + ' terminal onsite electricity')
            for n, (a, b, expected) in enumerate(zip(grid, onsite, gross[use], strict=True), 1):
                _close(a + b, expected, use + ' terminal gross electricity hour ' + str(n))
    for n, (out, fh, fw, h, d) in enumerate(zip(systems['hourly'], fuel_h, fuel_w, ah, aw)):
        _close(out['heating_kwh'], fh+h+solar_heat[n]+solar_auxiliary[n]+battery_loss['heating'][n], 'hour'+str(n+1)+' H')
        _close(out['dhw_kwh'], fw+d+battery_loss['dhw'][n], 'hour'+str(n+1)+' TV')
    totals = dict(gas_heating=math.fsum(fuel_h), gas_dhw=math.fsum(fuel_w),
        auxiliary_heating=math.fsum(ah), auxiliary_dhw=math.fsum(aw))
    dispatch = systems.get('shared_heating_dhw_dispatch')
    if reference:
        if dispatch is not None:
            raise ValueError('Referenční zdroj byl nesprávně převzat ze skutečného společného kotle.')
    else:
        if dispatch is None or len(dispatch['sources']) != 1 or dispatch['sources'][0]['id'] != s.id:
            raise ValueError('Výstup není ze stejného jediného fyzického společného zdroje.')
        if dispatch['shared_device_time_counted_once'] is not True:
            raise ValueError('Zdroj nemá jediný sdílený provozní rozpočet.')
        item = dispatch['sources'][0]
        _close(item['maximum_hourly_runtime'], maximum_runtime, 'shared maximum runtime')
        _close(dispatch['maximum_allocation_error_kwh'], 0., 'shared allocation balance')
        for use, useful in [('heating', gh), ('dhw', gw)]:
            row = item['services'][use]
            _close(row['useful_output_kwh'], math.fsum(useful), use+' shared useful output')
            _close(row['carrier_input_kwh'], totals['gas_'+use], use+' shared source input')
            _close(row['generation_loss_kwh'], totals['gas_'+use]-math.fsum(useful), use+' generation balance')
            _close(row['auxiliary_kwh'], 0., use+' unallocated source auxiliary')
    for use in ['heating', 'dhw']:
        _close(systems['carrier_end_uses_kwh']['gas'][use], totals['gas_'+use], use+' gas')
        auxiliary_electricity=systems['carrier_end_uses_kwh']['electricity'][use]
        solar_aux = math.fsum(solar_auxiliary) if use == 'heating' else 0.
        solar_delivered = math.fsum(solar_heat) if use == 'heating' else 0.
        if solar_system is not None:
            _close(systems['carrier_end_uses_kwh']['onsite_solar_thermal'][use], solar_delivered, use+' solar heat')
        if not reference and c.pv.normative_production is not None:
            # Auxiliary electricity is a gross service demand, independent of
            # whether its input comes from the grid or the selected PV branch.
            # This verifies H/TV only, never the separate PV production method.
            if c.pv.battery_kwh or c.pv.immersion_kw or c.pv.export_credit:
                raise ValueError('Kontrola hrubé pomocné elektřiny nepřijímá nedoloženou akumulaci ani benefit přetoku.')
            auxiliary_electricity+=systems['carrier_end_uses_kwh']['onsite_solar'][use]
        allocation_loss = math.fsum(battery_loss[use])
        _close(auxiliary_electricity, totals['auxiliary_'+use]+solar_aux+allocation_loss, use+' electricity')
        _close(systems['auxiliary_by_end_use_kwh'][use], totals['auxiliary_'+use]+solar_aux, use+' auxiliary breakdown')
        _close(systems['end_uses'][use], totals['gas_'+use]+totals['auxiliary_'+use]+solar_aux+solar_delivered+allocation_loss, use+' delivered')
        audit = systems['auxiliary_input_audit'][use]
        if audit['reference'] != reference:
            raise ValueError('Pomocná energie byla převzata z jiného skutečného/referenčního volání.')
        _close(audit['annual_electricity_kwh'], totals['auxiliary_'+use], use+' auxiliary audit')
        _close(audit['operating_hours'], th if use == 'heating' else tw, use+' operating hours')
    losses = systems['dhw_aggregate_loss_audit']
    _close(losses['annual_tank_loss_kwh'], 365*w.storage_l*tank_loss/1000, 'tank standing loss')
    pipe_hours = 8760 if w.pipe_loss_operation == 'continuous' else sum(v > 0 for v in water_l)
    _close(losses['annual_pipe_loss_kwh'], pipe_hours*w.pipe_length_m*pipe_loss/24000, 'pipe loss')
    other = []
    if any(z.cooling_enabled for z in c.zones.values()): other.append('cooling needs separate proof')
    if any(z.mechanical_ventilation for z in c.zones.values()): other.append('mechanical ventilation needs separate proof')
    if c.pv.capacity_kwp or c.pv.battery_kwh or c.pv.immersion_kw: other.append('PV/storage needs separate proof')
    return dict(status='verified_component_for_declared_scope', method=METHOD,
        role=(purpose+'_reference') if reference else 'actual', supported_range=SUPPORTED_RANGE,
        unsupported_used_components=other, annual_kwh=totals,
        operating_hours=dict(heating=th, dhw=tw), operating_mean_power_w=dict(heating=ph, dhw=pw),
        maximum_shared_hourly_runtime=maximum_runtime, parameters=dict(generation_H=eta_h,
            generation_TV=eta_w, distribution=distribution, emission=emission),
        source_review=SOURCE_REVIEW, evidence=e.model_dump(mode='json'),
        configuration_sha256=_sha(c.model_dump(mode='json')), thermal_sha256=_sha(rows),
        services_sha256=_sha(services), systems_sha256=_sha(systems),
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        documentary_facts_authenticated=False, native_outputs_used_as_prediction=False,
        thermal_need_assessed=False, complete_building_methods_accepted=False, can_issue=False)


def review(configuration, cases=None, evidence=None, *, solar_system=None):
    """Fail closed per role. No configuration acceptance bit can bypass verify."""
    if evidence is None:
        evidence = getattr(configuration, 'shared_constant_gas_evidence', None)
    # Requirement applicability is a legal route decision, never a public
    # acceptance boolean. With no typed route, retain the conservative demand
    # for both roles; this component does not invent a sale/rent exemption.
    route = configuration.requirement_route
    if route is None:
        route_contract = dict(requirement_applicable=True, source_locator='No typed route: both reference roles conservatively required; legal applicability is not established.')
    else:
        from .penb_requirements import reference_contract
        route_contract = reference_contract(route, requested_regime=configuration.requirement_reference_regime)
    results = {}
    for role, key in [('actual', 'actual'), ('classification', 'reference'), ('requirement', 'reference_requirement')]:
        if role == 'requirement' and not route_contract['requirement_applicable']:
            results[role] = dict(status='not_applicable', role='requirement_reference',
                reason='The typed existing_sale_or_rent route has no requirement reference.',
                source_locator=route_contract['source_locator'])
            continue
        try:
            if evidence is None or cases is None or key not in cases:
                raise ValueError('Chybí typovaná zdrojová fakta nebo skutečné vypočtené řady role '+role)
            case = cases[key]
            results[role] = verify(configuration, case['thermal'], case['services'], case['systems'],
                evidence, purpose=None if role == 'actual' else role,
                solar_system=solar_system if role == 'actual' else None)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            results[role] = dict(status='method_evidence_missing', role=role, reason=str(error),
                supported_range=SUPPORTED_RANGE)
    required_roles = ['actual', 'classification']+(['requirement'] if route_contract['requirement_applicable'] else [])
    bounded_complete = all(results[role]['status'] == 'verified_component_for_declared_scope' for role in required_roles)
    other = sorted({reason for row in results.values() for reason in row.get('unsupported_used_components', [])})
    return dict(actual=results['actual'], references={k: results[k] for k in ['classification', 'requirement']},
        shared_H_TV_component=dict(status='verified_component_for_declared_scope' if bounded_complete else 'method_evidence_missing'),
        required_roles=required_roles, requirement_route_contract=route_contract,
        unsupported_used_components=other,
        combined=dict(status='verified_component_for_declared_scope' if bounded_complete and not other else 'method_evidence_missing',
            reason='H+TV role arithmetic and declared scope verified.' if bounded_complete and not other else
                ' '.join(other) if other else 'At least one independently computed H+TV role lacks a valid component proof.'),
        complete_building_methods_accepted=False, can_issue=False)
