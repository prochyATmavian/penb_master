"""Fresh acceptance of the declared seasonal electric heat-pump H/TV path.

The operating factor is a sourced input, not catalogue SCOP and not a
computed hourly performance curve.  This component verifies the current
service allocation and energy conversion, external auxiliary ownership and
the independently calculated Czech reference roles.  It does not perform
equipment sizing, infer a residential coverage share or accept mixed plants.
"""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_heat_pump_seasonal import SeasonalHeatPump
from .penb_normative import Basis
from .penb_shared_constant_gas_proof import AggregateHeating, AggregateHotWater, PumpFacts


METHOD = 'CSN730331-1:2020-source-declared-seasonal-electric-H-TV-v1'
SOURCE_REVIEW = [
    dict(source='ČSN73 0331-1:2020 A.1.1.5/A.11/A.12/A.13',
        public_primary='https://sei.gov.cz/?page_id=3476',
        locator='Response on checked PENB483694.1, seasonal-factor explanation; checked2026-10-28',
        scope='COP_H=f_H,COP*COP_n; separate COP_TV=f_TV,COP*COP_n, with operating temperatures and applicability supplied. Public example4.6*.83=3.818 and4.6*.685=3.151 is not a generic lookup table.'),
    dict(source='ČSN73 0331-1:2020 A.2',
        public_primary='https://deksoft.eu/technicke-forum/pdf?id=152',
        locator='Publisher explanation quoting A.2 and author clarification,2020-12-03; checked2026-10-28',
        scope='Do not reapply regulation already represented in a seasonal factor, distribution or emission.'),
    dict(source='Vyhláška264/2020 amended222/2024',
        public_primary='https://e-sbirka.gov.cz/sb/2020/264/2024-09-01',
        locator='§4, Annex1 table1; current source review2026-10-27',
        scope='Environment input is assigned output minus electrical input; independent reference gas H.92/.90/.88, TV.88 and declared auxiliary normalization.'),
]
SUPPORTED_RANGE = dict(
    actual='Sourced seasonal operating factors, one aggregate generator per H/TV service; explicitly documented annual service allocation.',
    losses='Sourced constant H distribution/emission and aggregate tank/pipe TV losses, without recoverable feedback.',
    auxiliaries='Unit internal electricity included in the operating factor; sourced external pump/control calendars counted once.',
    reference='Separately computed classification and applicable requirement thermal roles; independent sourced reference H auxiliary contract.',
    not_assessed=['equipment_sizing', 'hourly_available_capacity', 'source_share_derivation',
        'mixed_sources_or_backup', 'detailed_networks', 'recoverable_system_losses',
        'PV_thermal_storage', 'whole_building_thermal_method'],
)


class SeasonalSourceAllocation(Model):
    """Documented source allocation is a physical input, not a PASS switch.

    A full share is not derived from the factor or peak annual result. Mixed
    source allocation requires a different implementation. Device IDs state
    whether H and TV are served by the same device; sizing remains separate.
    """
    source_basis: Basis
    service: Literal['heating', 'dhw']
    generator_id: str = Field(min_length=1, max_length=100)
    allocation_method: Literal['documented_single_source_annual_service_allocation']
    assigned_service_fraction: float = Field(strict=True, ge=1, le=1, allow_inf_nan=False)
    annual_coverage_basis: Basis
    operating_conditions_basis: Basis


class SeasonalHeatPumpEvidence(Model):
    method: Literal['CSN730331-1:2020-source-declared-seasonal-electric-H-TV-v1']
    input_basis: Basis
    heating_allocation: SeasonalSourceAllocation
    dhw_allocation: SeasonalSourceAllocation
    heating_profile: SeasonalHeatPump
    dhw_profile: SeasonalHeatPump
    heating: AggregateHeating
    hot_water: AggregateHotWater
    heating_pump: PumpFacts
    dhw_pump: PumpFacts

    @model_validator(mode='after')
    def services_match(self):
        if self.heating_allocation.service != 'heating' or self.dhw_allocation.service != 'dhw':
            raise ValueError('Zdrojová alokace TČ patří jinému účelu H/TV.')
        if self.heating_profile.heating is None or self.dhw_profile.dhw is None:
            raise ValueError('TČ potřebuje samostatný zdrojově doložený faktor pro každou službu.')
        return self


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _reference_source_sha(value):
    # The existing reference-input audit hashes ASCII-escaped canonical JSON.
    # Reproduce its wire format, never call its numerical constructor.
    return hashlib.sha256(json.dumps(value, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _close(found, expected, label):
    # Numerical consistency only, not a normative or vendor tolerance.
    if type(found) not in (int, float) or not math.isfinite(found) or not math.isclose(
            found, expected, rel_tol=2e-11, abs_tol=2e-9):
        raise ValueError('Neuzavřená sezonní bilance TČ: '+label)


def _series(value, label, *, fraction=False):
    values = value if isinstance(value, list) else [value]*8760
    if len(values) != 8760 or any(type(v) not in (int, float) or not math.isfinite(v)
            or v < 0 or fraction and v > 1 for v in values):
        raise ValueError('Neplatná konečná8760řada: '+label)
    return values


def _factor(source):
    # Deliberately do not call SeasonalFactor.factor(), also used by the
    # production calculator. Reconstruct the selected equation from facts.
    if source.method == 'declared_operating_factor':
        value = source.seasonal_factor
    elif source.method == 'nominal_cop_times_seasonal_coefficient':
        value = source.nominal_cop*source.seasonal_coefficient
    else:
        raise ValueError('Neznámá metoda zdrojově doloženého sezonního faktoru.')
    if type(value) not in (int, float) or not math.isfinite(value) or value < 1:
        raise ValueError('Neplatný samostatně přepočtený sezonní faktor.')
    return value


def _pump(aux, facts, demand, *, reference=False):
    if aux is None:
        raise ValueError('Chybí explicitní externí pomocná zařízení TČ; nulový příkon musí být také doložen.')
    for key in ['pump_power_basis', 'pump_rated_power_w', 'pump_control_factor',
                'regulation_power_w', 'other_power_w', 'operation']:
        if getattr(aux, key) != getattr(facts, key):
            raise ValueError('Zdrojová fakta pomocných zařízení nesouhlasí: '+key)
    fractions = _series(aux.operating_fraction, 'auxiliary calendar', fraction=True)
    if fractions != _series(facts.operating_fraction, 'source auxiliary calendar', fraction=True):
        raise ValueError('Provozní kalendář pomocných zařízení nemá shodný zdrojový základ.')
    base = aux.pump_rated_power_w/(aux.pump_control_factor if aux.pump_power_basis == 'control_adjusted_average' else 1.)
    power = base*(.54 if reference else aux.pump_control_factor)+aux.regulation_power_w+aux.other_power_w
    times = [f if aux.operation == 'continuous' or q > 1e-9 else 0. for f, q in zip(fractions, demand)]
    return [power*t/1000 for t in times], math.fsum(times)


def _uncredited_pv_review(c, pv_review):
    from . import penb_pv_accounting, penb_pv_export_project

    if (not isinstance(pv_review, dict) or pv_review.get('status') != 'verified_component_for_declared_scope'
            or pv_review.get('phase') != 'results' or pv_review.get('results_checked') is not True
            or not pv_review.get('accepted_scope_sha256')):
        raise ValueError('Souběh sezonního TČ vyžaduje aktuální výsledkovou přejímku FVE.')
    expected = c.model_dump(mode='json')
    if c.pv.grid_export_evidence is not None:
        expected['pv'].pop('grid_export_evidence')
        expected['pv']['accounting_evidence'] = penb_pv_export_project.waiver_evidence(
            c.pv.grid_export_evidence).model_dump(mode='json')
        base = pv_review.get('uncredited_physical_method_review') or {}
    elif c.pv.battery_subsystem is not None:
        expected['pv'].pop('battery_subsystem')
        base = pv_review.get('uncredited_physical_method_review') or {}
    else:
        base = pv_review
    if (base.get('method') != penb_pv_accounting.METHOD or base.get('phase') != 'results'
            or base.get('status') != 'verified_component_for_declared_scope'
            or base.get('results_checked') is not True or not base.get('accepted_scope_sha256')
            or base.get('configuration_sha256') != _sha(expected)):
        raise ValueError('Souběh sezonního TČ vyžaduje aktuální ověřenou fyzickou knihu FVE.')
    return base


def validate_inputs(c, evidence, *, pv_review=None):
    e = SeasonalHeatPumpEvidence.model_validate(evidence.model_dump(mode='json')
        if isinstance(evidence, SeasonalHeatPumpEvidence) else evidence)
    if any(v is not None for v in [c.heating_supply, c.shared_heating_dhw_supply,
                                   c.dedicated_dhw_supply, c.dhw_distribution]) or c.heating_circuits:
        raise ValueError('Smíšené zdroje, záložní zdroj nebo podrobné rozvody jsou mimo sezonní souhrnný rozsah.')
    if not c.hot_water.enabled:
        raise ValueError('Tato přejímka vyžaduje samostatně doložené služby H+TV.')
    if c.heating.recoverable_distribution_fraction or c.hot_water.recoverable_loss_fraction:
        raise ValueError('Využitelné soustavové ztráty vyžadují vlastní tepelnou vazbu.')
    for name, generator, source_profile in [('heating', c.heating, e.heating_profile),
                                           ('dhw', c.hot_water.generator, e.dhw_profile)]:
        if generator.kind != 'heat_pump' or generator.carrier != 'electricity' or generator.performance != 1:
            raise ValueError('Zdroj '+name+' není výslovný elektrický sezonní profil bez druhého COP.')
        if generator.seasonal_gas_heating is not None or generator.auxiliary_active_w:
            raise ValueError('Sezonní TČ má aktivní jiné nebo duplicitní souhrnné pomocné zařízení.')
        if generator.seasonal_heat_pump is None or generator.seasonal_heat_pump.model_dump(mode='json') != source_profile.model_dump(mode='json'):
            raise ValueError('Použitý sezonní profil '+name+' nesouhlasí s jeho vlastními zdrojovými fakty.')
    for key in ['distribution_efficiency', 'emission_efficiency']:
        _close(getattr(c.heating, key), getattr(e.heating, key), 'source '+key)
    for key in ['hot_c', 'cold_c', 'storage_l', 'storage_loss_wh_l_day', 'pipe_length_m', 'pipe_loss_wh_m_day']:
        _close(getattr(c.hot_water, key), getattr(e.hot_water, key), 'source TV '+key)
    if c.hot_water.pipe_loss_operation != e.hot_water.pipe_loss_operation:
        raise ValueError('Zdrojový časový základ ztrát rozvodů TV nesouhlasí.')
    _close(e.hot_water.water_capacity_kj_l_k, 4.18, 'source volumetric water capacity')
    pv = c.pv
    if pv.capacity_kwp or pv.normative_production is not None or pv.battery_kwh or pv.immersion_kw or pv.export_credit:
        if (pv.normative_production is None or (pv.accounting_evidence is None and pv.grid_export_evidence is None)
                or any((pv.battery_kwh, pv.immersion_kw, pv.export_credit, pv.thermal_preheater))):
            raise ValueError('Souběh sezonního TČ vyžaduje aktuální ověřenou FVE v podporované konfiguraci.')
        _uncredited_pv_review(c, pv_review)
    if c.document_data is not None:
        from .penb_equipment_metadata import validate_against_configuration
        validate_against_configuration(c.document_data, c)
    return e


def independent_dhw_solar(configuration, system):
    from . import penb_solar_thermal_main

    selected = penb_solar_thermal_main.validate(configuration, system)
    loop = selected.collector.loop_location
    if (selected.serve_heating or not selected.serve_dhw or selected.method_a_store is not None
            or (loop is not None and loop.code != 'OUT')):
        raise ValueError('Sezonní TČ vyžaduje samostatnou solární přípravu TV bez sdíleného zásobníku a vazby smyčky na zónu.')
    return selected


def _solar_dhw(configuration, systems, system, useful_water):
    import numpy as np
    from . import penb_solar_thermal_hourly, penb_solar_thermal_main

    selected = independent_dhw_solar(configuration, system)
    context = penb_solar_thermal_main.context(configuration, selected)
    saved = systems['solar_thermal']
    if saved.get('input') != selected.model_dump(mode='json') or saved.get('source_binding') != context['source']:
        raise ValueError('Solární zdroj, klima nebo rovina se liší od skutečného zadání.')
    fresh = penb_solar_thermal_hourly.calculate(selected, [0.] * 8760, useful_water,
        context['irradiance'], context['outdoor'])
    delivered, auxiliary = [], []
    for hour, (source, result, saved_hour, demand) in enumerate(
            zip(fresh['hourly'], systems['hourly'], saved['hourly'], useful_water, strict=True), 1):
        for field in ('heating_kwh', 'dhw_kwh', 'pump_kwh', 'controller_kwh'):
            observed, ledger = result['solar_thermal_'+field], saved_hour[field]
            _close(float(observed) if isinstance(observed, np.floating) else observed,
                source[field], f'hour{hour} solar {field}')
            _close(float(ledger) if isinstance(ledger, np.floating) else ledger,
                source[field], f'hour{hour} solar ledger {field}')
        delivered.append(min(source['dhw_kwh'], demand))
        auxiliary.append(source['pump_kwh']+source['controller_kwh'])
    return delivered, auxiliary


def _pv_split(c, systems, pv_review, gross_by_use):
    from . import penb_pv_accounting

    record = systems['photovoltaic_accounting']
    request = penb_pv_accounting.Request.model_validate(record['input'])
    base = (pv_review['uncredited_physical_method_review']
            if c.pv.grid_export_evidence is not None else pv_review)
    role = base['observations_by_role']['actual']
    if role.get('pre_PV_input_sha256') != _sha(request.model_dump(mode='json')):
        raise ValueError('Přejímka FVE má odlišné skutečné hodinové vstupy před rozdělením elektřiny.')
    grid = {use: [] for use in gross_by_use}
    onsite = {use: [] for use in gross_by_use}
    total_grid = []
    public_export = []
    for index, production in enumerate(request.pv_net_production_kwh):
        gross = math.fsum(values[index] for values in request.epb_electricity_kwh.values())
        used = min(gross, production)
        fraction = used/gross if gross else 0.
        total_grid.append(gross-used)
        hour = systems['hourly'][index]
        _close(hour['grid_regulated_kwh'], gross-used, f'hour{index+1} PV grid')
        _close(hour['onsite_regulated_kwh'], used, f'hour{index+1} PV onsite')
        surplus = production-used
        exported = surplus-min(surplus, request.non_epb_electricity_kwh[index])
        _close(hour['export_kwh'], exported, f'hour{index+1} physical public PV export')
        public_export.append(exported)
        for use, expected in gross_by_use.items():
            _close(request.epb_electricity_kwh[use][index], expected[index], f'hour{index+1} pre-PV {use}')
            allocated = expected[index]*fraction
            onsite[use].append(allocated)
            grid[use].append(expected[index]-allocated)
    credits = [0.]*8760
    if c.pv.grid_export_evidence is not None:
        from . import penb_pv_export, penb_pv_export_project

        exported = systems['photovoltaic_grid_export']
        export_request = penb_pv_export.Request.model_validate(exported['input'])
        accepted_hash = _sha(dict(configuration=c.model_dump(mode='json'),
            base_scope=base['accepted_scope_sha256'], record=exported,
            export_core=penb_pv_export_project.REVIEWED_EXPORT_SHA256))
        if (accepted_hash != pv_review['accepted_scope_sha256']
                or export_request.physical.model_dump(mode='json') != request.model_dump(mode='json')
                or export_request.evidence != c.pv.grid_export_evidence
                or export_request.assessment_role != 'actual'
                or export_request.benefit_selection != 'claim_actual_grid_export_only'):
            raise ValueError('Zápočet přetoku neodpovídá ověřenému výsledku a fyzické knize FVE.')
        credits = [2.1*value for value in public_export]
        for index, (credit, reported) in enumerate(zip(credits,
                exported['calculation']['series']['grid_export_benefit_kwh'], strict=True)):
            _close(reported, credit, f'hour{index+1} separate PV export credit')
        _close(systems['export_credit_kwh'], math.fsum(credits), 'annual separate PV export credit')
        _close(systems['annual_primary_before_export_kwh'], math.fsum(total_grid)*2.1, 'annual gross primary before PV export')
    elif 'photovoltaic_grid_export' in systems:
        raise ValueError('Přejímka FVE bez zápočtu nesmí převzít výsledek přetoku.')
    return grid, onsite, total_grid, credits


def _battery_split(c, systems, pv_review, gross_by_use):
    from . import penb_battery_book, penb_pv_accounting

    record = systems['photovoltaic_battery_subsystem']
    request = penb_battery_book.Request.model_validate(record['input'])
    base = pv_review['uncredited_physical_method_review']
    actual = base['observations_by_role']['actual']
    expected_hash = _sha(dict(configuration=c.model_dump(mode='json'),
        upstream_PV=base['accepted_scope_sha256'], record=record))
    physical = request.physical
    uncredited = penb_pv_accounting.Request(method=penb_pv_accounting.METHOD,
        source_basis=c.pv.accounting_evidence.source_basis,
        epb_electricity_kwh=physical.epb_electricity_kwh,
        non_epb_electricity_kwh=physical.non_epb_electricity_kwh,
        pv_net_production_kwh=physical.pv_net_production_kwh,
        other_carriers_kwh=physical.other_carriers_kwh)
    if (expected_hash != pv_review['accepted_scope_sha256'] or request.spec != c.pv.battery_subsystem
            or actual.get('pre_PV_input_sha256') != _sha(uncredited.model_dump(mode='json'))):
        raise ValueError('Bateriový výsledek nebo jeho vstupy neodpovídají aktuální přejímce FVE.')
    calculation = record['calculation']
    terminal = calculation['terminal_carrier_end_uses_kwh']
    allocated = calculation['allocated_carrier_end_uses_kwh']
    losses = calculation['battery_loss_by_slot_kwh']
    grid = {use: allocated['electricity'][use] for use in gross_by_use}
    onsite = {use: allocated['onsite_solar'][use] for use in gross_by_use}
    total_grid = []
    for index, hour in enumerate(systems['hourly']):
        grid_input = math.fsum(values[index] for values in allocated['electricity'].values())
        total_grid.append(grid_input)
        _close(hour['grid_regulated_kwh'], grid_input, f'hour{index+1} battery grid')
        for use, gross in gross_by_use.items():
            _close(physical.epb_electricity_kwh[use][index], gross[index], f'hour{index+1} pre-battery {use}')
            terminal_pv = terminal['onsite_solar'][use][index]
            _close(terminal['electricity'][use][index], grid[use][index], f'hour{index+1} battery grid {use}')
            _close(grid[use][index] + terminal_pv, gross[index], f'hour{index+1} battery terminal {use}')
            _close(onsite[use][index], terminal_pv + losses[use][index], f'hour{index+1} battery loss {use}')
    _close(systems['export_credit_kwh'], 0., 'battery export credit waived')
    return grid, onsite, total_grid, {use: losses[use] for use in gross_by_use}


def verify(configuration, thermal, services, systems, evidence, *, purpose=None, solar_system=None, pv_review=None):
    c = configuration
    e = validate_inputs(c, evidence, pv_review=pv_review)
    if purpose not in (None, 'classification', 'requirement'):
        raise ValueError('Neznámý účel referenční role.')
    reference = purpose is not None
    ids = set(c.zones)
    rows = thermal['hourly']
    if len(rows) != 8760 or set(services['zones']) != ids or set(systems['zones']) != ids:
        raise ValueError('Role nemá8760hodin a shodnou úplnou sadu zón.')
    qh = []
    for row in rows:
        if set(row['zones']) != ids:
            raise ValueError('Hodinová tepelná řada má jinou sadu zón.')
        powers = [row['zones'][z]['power_w'] for z in ids]
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in powers):
            raise ValueError('Nekonečná nebo nečíselná potřeba vytápění.')
        qh.append(math.fsum(max(0., v)/1000 for v in powers))
    water_l = [math.fsum(v) for v in zip(*[_series(services['zones'][z]['dhw_l'], 'DHW '+z) for z in sorted(ids)])]
    w = c.hot_water
    distribution = .9 if reference else c.heating.distribution_efficiency
    emission = .88 if reference else c.heating.emission_efficiency
    tank_loss = (7. if w.storage_l <= 400 else 5.) if reference else w.storage_loss_wh_l_day
    pipe_loss = 150. if reference else w.pipe_loss_wh_m_day
    gh = [q/distribution/emission for q in qh]
    useful_water = [v*e.hot_water.water_capacity_kj_l_k*(w.hot_c-w.cold_c)/3600 for v in water_l]
    solar_heat, solar_aux = [0.] * 8760, [0.] * 8760
    if solar_system is not None:
        if reference or 'solar_thermal' not in systems:
            raise ValueError('Solární termika patří pouze do doložené skutečné bilance sezonního TČ.')
        solar_heat, solar_aux = _solar_dhw(c, systems, solar_system, useful_water)
    elif 'solar_thermal' in systems:
        raise ValueError('V sezonní bilanci TČ chybí výslovná zdrojová konfigurace solární termiky.')
    gw = [q+w.storage_l*tank_loss/24000+
          (1. if w.pipe_loss_operation == 'continuous' or v > 0 else 0.)*w.pipe_length_m*pipe_loss/24000-solar
          for q, v, solar in zip(useful_water, water_l, solar_heat, strict=True)]
    fh = .92 if reference else _factor(c.heating.seasonal_heat_pump.heating)
    fw = .88 if reference else _factor(w.generator.seasonal_heat_pump.dhw)
    unit_h, unit_w = [q/fh for q in gh], [q/fw for q in gw]
    environment_h = [0.]*8760 if reference else [q-v for q, v in zip(gh, unit_h)]
    environment_w = [0.]*8760 if reference else [q-v for q, v in zip(gw, unit_w)]
    ah, th = _pump(c.heating.auxiliary_input, e.heating_pump, qh)
    if reference:
        from .penb_seasonal_gas import REFERENCE_METHOD, ReferenceHeatingEvidence
        supplied = (c.reference_heating_evidence or {}).get(purpose)
        if supplied is None:
            raise ValueError('Reference nemá vlastní účelové zdrojové podmínky čerpadla.')
        profile = ReferenceHeatingEvidence.model_validate(supplied.model_dump(mode='json'))
        actual_aux = c.heating.auxiliary_input
        if profile.purpose != purpose or actual_aux.pump_power_basis != 'control_adjusted_average':
            raise ValueError('Reference má jiný účel nebo nedoložený příkonový základ.')
        _close(profile.actual_control_factor, actual_aux.pump_control_factor, 'reference own actual control basis')
        _close(profile.unregulated_equivalent_operating_mean_pump_w,
            actual_aux.pump_rated_power_w/actual_aux.pump_control_factor, 'reference sourced unregulated mean')
        _close(profile.regulation_power_w, actual_aux.regulation_power_w, 'reference inherited regulation power')
        _close(profile.other_power_w, actual_aux.other_power_w, 'reference inherited other external power')
        mean = .54*profile.unregulated_equivalent_operating_mean_pump_w
        binding = dict(method=REFERENCE_METHOD, purpose=purpose,
            profile_sha256=_reference_source_sha(profile.model_dump(mode='json')),
            distribution_boundary=profile.distribution_boundary,
            reference_pump_operating_mean_w=mean,
            unregulated_equivalent_operating_mean_pump_w=profile.unregulated_equivalent_operating_mean_pump_w,
            reference_type_factor=.54, rated_to_mean_conversion_performed=False)
        if systems.get('reference_heating_input_audit') != binding:
            raise ValueError('Reference nemá vlastní účelový příkonový a časový zdrojový kontrakt.')
        fractions = _series(profile.operating_fraction, 'reference H calendar', fraction=True)
        power = mean+profile.regulation_power_w+profile.other_power_w
        times = [f if profile.operation == 'continuous' or q > 1e-9 else 0. for f, q in zip(fractions, qh)]
        ah, th = [power*t/1000 for t in times], math.fsum(times)
    external_aw, tw = _pump(w.generator.auxiliary_input, e.dhw_pump, gw, reference=reference)
    aw = [a+s for a, s in zip(external_aw, solar_aux, strict=True)]
    if len(systems['hourly']) != 8760:
        raise ValueError('Soustavový výstup nemá8760hodin.')
    if systems.get('shared_heating_dhw_dispatch') is not None or systems.get('heating_source_dispatch') is not None:
        raise ValueError('Do souhrnného sezonního výstupu se dostal jiný zdrojový dispečink.')
    expected_audits = {} if reference else {'heating': c.heating.seasonal_heat_pump.heating,
                                           'dhw': w.generator.seasonal_heat_pump.dhw}
    if set(systems.get('seasonal_heat_pump_audit', {})) != set(expected_audits):
        raise ValueError('Audit sezonních faktorů byl převzat z jiné skutečné/referenční role.')
    for service, factor in expected_audits.items():
        audit = systems['seasonal_heat_pump_audit'][service]
        if audit['factor_audit'] != dict(**factor.model_dump(mode='json'), effective_factor=_factor(factor),
                no_default_coefficients_used=True, intermediate_rounding=False):
            raise ValueError('Výsledkový audit faktoru nesouhlasí s vlastním zdrojovým profilem '+service)
        if audit['service'] != service or audit['profile_sha256'] != _sha_profile(getattr(c.heating if service == 'heating' else w.generator, 'seasonal_heat_pump')):
            raise ValueError('Audit faktoru patří jiné službě nebo profilu.')
    pv_applied = not reference and c.pv.normative_production is not None
    battery_applied = pv_applied and c.pv.battery_subsystem is not None
    battery_losses = {use: [0.]*8760 for use in ('heating', 'dhw')}
    if reference and c.pv.battery_subsystem is not None and 'photovoltaic_battery_subsystem' in systems:
        raise ValueError('Referenční role nesmí převzít baterii skutečné FVE.')
    if reference and c.pv.grid_export_evidence is not None:
        if 'photovoltaic_grid_export' in systems or systems.get('export_credit_kwh', 0.) != 0.:
            raise ValueError('Referenční role nesmí převzít zápočet přetoku skutečné FVE.')
    if pv_applied:
        gross_by_use = {'heating': [a+q for a, q in zip(ah, unit_h, strict=True)],
                        'dhw': [a+q for a, q in zip(aw, unit_w, strict=True)]}
        if battery_applied:
            grid, onsite, total_grid, battery_losses = _battery_split(c, systems, pv_review, gross_by_use)
            credits = [0.]*8760
        else:
            grid, onsite, total_grid, credits = _pv_split(c, systems, pv_review, gross_by_use)
    for n, out in enumerate(systems['hourly']):
        expected_h = unit_h[n]+environment_h[n]+ah[n]+battery_losses['heating'][n]
        expected_w = unit_w[n]+environment_w[n]+aw[n]+solar_heat[n]+battery_losses['dhw'][n]
        _close(out['heating_kwh'], expected_h, 'hour'+str(n+1)+' H delivered')
        _close(out['dhw_kwh'], expected_w, 'hour'+str(n+1)+' TV delivered')
        other_electricity = math.fsum(out[use+'_kwh'] for use in ['cooling', 'ventilation', 'lighting'])
        expected_primary = ((unit_h[n]+unit_w[n])*(1. if reference else 2.1)+
                            (ah[n]+aw[n]+other_electricity)*2.1)
        if pv_applied:
            expected_primary = total_grid[n]*2.1-credits[n]
        _close(out['nonrenewable_primary_kwh'], expected_primary, 'hour'+str(n+1)+' primary H+TV and separate electrical services')
    totals = dict(unit_heating=math.fsum(unit_h), unit_dhw=math.fsum(unit_w),
        ambient_heating=math.fsum(environment_h), ambient_dhw=math.fsum(environment_w),
        auxiliary_heating=math.fsum(ah), auxiliary_dhw=math.fsum(aw))
    for use in ['heating', 'dhw']:
        electric = totals['auxiliary_'+use]+(0. if reference else totals['unit_'+use])
        supplied_solar = math.fsum(solar_heat) if use == 'dhw' else 0.
        if solar_system is not None:
            _close(systems['carrier_end_uses_kwh']['onsite_solar_thermal'][use], supplied_solar, use+' solar heat')
            _close(systems['primary_carrier_end_uses_kwh']['onsite_solar_thermal'][use], 0., use+' solar primary')
        if pv_applied:
            electric = math.fsum(grid[use])
            _close(systems['carrier_end_uses_kwh']['onsite_solar'][use], math.fsum(onsite[use]), use+' PV electricity')
            _close(systems['primary_carrier_end_uses_kwh']['onsite_solar'][use], 0., use+' PV primary')
        _close(systems['carrier_end_uses_kwh']['electricity'][use], electric, use+' electricity')
        _close(systems['carrier_end_uses_kwh']['ambient'][use], totals['ambient_'+use], use+' ambient')
        if reference:
            _close(systems['carrier_end_uses_kwh']['gas'][use], totals['unit_'+use], use+' reference gas')
        elif 'gas' in systems['carrier_end_uses_kwh']:
            _close(systems['carrier_end_uses_kwh']['gas'][use], 0., use+' no actual gas')
        for carrier, row in systems['carrier_end_uses_kwh'].items():
            if (carrier == 'onsite_solar_thermal' and solar_system is not None) or (carrier == 'onsite_solar' and pv_applied):
                continue
            if carrier not in (['electricity', 'ambient', 'gas'] if reference else ['electricity', 'ambient']):
                _close(row[use], 0., use+' no undeclared carrier '+carrier)
        _close(systems['primary_carrier_end_uses_kwh']['electricity'][use], electric*2.1, use+' electric primary')
        _close(systems['primary_carrier_end_uses_kwh']['ambient'][use], 0., use+' ambient primary')
        if reference:
            _close(systems['primary_carrier_end_uses_kwh']['gas'][use], totals['unit_'+use], use+' reference gas primary')
        _close(systems['auxiliary_by_end_use_kwh'][use], totals['auxiliary_'+use], use+' nonadditive auxiliary')
        _close(systems['end_uses'][use], totals['unit_'+use]+totals['ambient_'+use]+totals['auxiliary_'+use]+supplied_solar
            + math.fsum(battery_losses[use]),
            use+' delivered sum')
        audit = systems['auxiliary_input_audit'][use]
        if audit['reference'] != reference:
            raise ValueError('Pomocná energie patří jiné skutečné/referenční roli.')
        _close(audit['annual_electricity_kwh'], totals['auxiliary_heating'] if use == 'heating' else math.fsum(external_aw),
            use+' external auxiliary audit')
        _close(audit['operating_hours'], th if use == 'heating' else tw, use+' operating hours')
    losses = systems['dhw_aggregate_loss_audit']
    _close(losses['annual_tank_loss_kwh'], 365*w.storage_l*tank_loss/1000, 'TV standing tank loss')
    pipe_hours = 8760 if w.pipe_loss_operation == 'continuous' else sum(v > 0 for v in water_l)
    _close(losses['annual_pipe_loss_kwh'], pipe_hours*w.pipe_length_m*pipe_loss/24000, 'TV pipe loss')
    from .penb_hourly import MONTH_HOURS
    start = 0
    for monthly, hours in zip(systems['monthly'], MONTH_HOURS):
        for use in ['heating', 'dhw']:
            expected = math.fsum(systems['hourly'][h][use+'_kwh'] for h in range(start, start+hours))
            _close(monthly['end_uses'][use], expected, 'monthly '+use)
            unit = unit_h if use == 'heating' else unit_w
            environment = environment_h if use == 'heating' else environment_w
            auxiliary = ah if use == 'heating' else aw
            electricity = math.fsum(auxiliary[start:start+hours])+(0. if reference else math.fsum(unit[start:start+hours]))
            expected_carriers = dict(electricity=electricity,
                ambient=math.fsum(environment[start:start+hours]),
                gas=math.fsum(unit[start:start+hours]) if reference else 0.)
            if pv_applied:
                expected_carriers.update(electricity=math.fsum(grid[use][start:start+hours]),
                                         onsite_solar=math.fsum(onsite[use][start:start+hours]))
            if solar_system is not None:
                expected_carriers['onsite_solar_thermal'] = (
                    math.fsum(solar_heat[start:start+hours]) if use == 'dhw' else 0.)
            for carrier, value in expected_carriers.items():
                if carrier == 'gas' and carrier not in monthly['carrier_end_uses_kwh'] and not reference:
                    continue
                _close(monthly['carrier_end_uses_kwh'][carrier][use], value, 'monthly '+carrier+' '+use)
        _close(monthly['nonrenewable_primary_kwh'],
            math.fsum(systems['hourly'][h]['nonrenewable_primary_kwh'] for h in range(start, start+hours)),
            'monthly/hourly primary linkage')
        start += hours
    if len(systems['monthly']) != 12:
        raise ValueError('Chybí dvanáct měsíčních soustavových bilancí.')
    _close(systems['carrier_factors']['electricity'], 2.1, 'electricity factor')
    _close(systems['carrier_factors']['ambient'], 0., 'environment factor')
    if reference:
        _close(systems['carrier_factors']['gas'], 1., 'reference gas factor')
    _close(systems['annual_nonrenewable_primary_kwh'],
        math.fsum(row['nonrenewable_primary_kwh'] for row in systems['hourly']), 'annual/hourly primary linkage')
    other = []
    if any(z.cooling_enabled for z in c.zones.values()): other.append('cooling needs separate proof')
    if any(z.mechanical_ventilation for z in c.zones.values()): other.append('mechanical ventilation needs separate proof')
    return dict(status='verified_component_for_declared_scope', method=METHOD,
        role=(purpose+'_reference') if reference else 'actual', supported_range=SUPPORTED_RANGE,
        unsupported_used_components=other, annual_kwh=totals,
        parameters=dict(generation_H=fh, generation_TV=fw, distribution=distribution, emission=emission),
        source_review=SOURCE_REVIEW, evidence=e.model_dump(mode='json'),
        configuration_sha256=_sha(c.model_dump(mode='json')), thermal_sha256=_sha(rows),
        services_sha256=_sha(services), systems_sha256=_sha(systems),
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        documentary_facts_authenticated=False, native_outputs_used_as_prediction=False,
        **(dict(independent_dhw_solar=dict(delivered_kwh=math.fsum(solar_heat),
            pump_and_controller_kwh=math.fsum(solar_aux), solar_method_normatively_accepted=False))
            if solar_system is not None else {}),
        **(dict(independent_pv_scope_sha256=pv_review['accepted_scope_sha256'],
                gross_electricity_checked_before_pv=True) if pv_applied else {}),
        **(dict(independent_pv_battery_losses_kwh_by_service={use: math.fsum(values) for use, values in battery_losses.items()})
            if battery_applied else {}),
        **(dict(independent_pv_public_grid_export_credit_kwh=math.fsum(credits))
            if pv_applied and c.pv.grid_export_evidence is not None else {}),
        thermal_need_assessed=False, source_sizing_or_share_derived=False,
        complete_building_methods_accepted=False, can_issue=False)


def _sha_profile(profile):
    # Existing generator audit preserves the model's canonical field order.
    return hashlib.sha256(profile.model_dump_json().encode()).hexdigest()


def review(configuration, cases=None, evidence=None, *, solar_system=None, pv_review=None):
    if evidence is None:
        evidence = getattr(configuration, 'seasonal_heat_pump_evidence', None)
    route = configuration.requirement_route
    if route is None:
        route_contract = dict(requirement_applicable=True,
            source_locator='No typed route: both reference roles conservatively required.')
    else:
        from .penb_requirements import reference_contract
        route_contract = reference_contract(route, requested_regime=configuration.requirement_reference_regime)
    results = {}
    for role, key in [('actual', 'actual'), ('classification', 'reference'), ('requirement', 'reference_requirement')]:
        if role == 'requirement' and not route_contract['requirement_applicable']:
            results[role] = dict(status='not_applicable', role='requirement_reference',
                reason='Typed route has no requirement reference.', source_locator=route_contract['source_locator'])
            continue
        try:
            if evidence is None or cases is None or key not in cases:
                raise ValueError('Chybí zdrojová fakta nebo skutečně spočtené řady role '+role)
            case = cases[key]
            results[role] = verify(configuration, case['thermal'], case['services'], case['systems'],
                evidence, purpose=None if role == 'actual' else role,
                solar_system=solar_system if role == 'actual' else None, pv_review=pv_review)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            results[role] = dict(status='method_evidence_missing', role=role, reason=str(error),
                supported_range=SUPPORTED_RANGE)
    required_roles = ['actual', 'classification']+(['requirement'] if route_contract['requirement_applicable'] else [])
    complete = all(results[role]['status'] == 'verified_component_for_declared_scope' for role in required_roles)
    other = sorted({reason for row in results.values() for reason in row.get('unsupported_used_components', [])})
    return dict(actual=results['actual'], references={role: results[role] for role in ['classification', 'requirement']},
        seasonal_H_TV_component=dict(status='verified_component_for_declared_scope' if complete else 'method_evidence_missing'),
        shared_H_TV_component=dict(status='verified_component_for_declared_scope' if complete else 'method_evidence_missing'),
        required_roles=required_roles, requirement_route_contract=route_contract, unsupported_used_components=other,
        combined=dict(status='verified_component_for_declared_scope' if complete and not other else 'method_evidence_missing',
            reason='Seasonal H/TV and every required reference role independently recomputed.' if complete and not other else
                ' '.join(other) if other else 'A used seasonal H/TV role has no fresh complete component proof.'),
        complete_building_methods_accepted=False, can_issue=False)
