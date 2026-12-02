"""Selected source-bound gas-H accounting, not whole PENB acceptance.

Receipts concern prescribed useful H, the reviewed typical rows and A13.
They neither authenticate documentary facts nor accept upstream heat needs,
general reference pumps, available capacity or the complete building method chain.
The opt-in reference branch uses its own sourced operating-mean base and time.
"""
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Literal

from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_auxiliary import Auxiliary, OperatingFraction, HourlyOperatingFractions

METHOD = 'CSN730331-1:2020-selected-gas-H-only-seasonal-A4-A20-A24-A13-v1'
REFERENCE_METHOD = 'CZ264:2024-table1-inside-heating-explicit-pump-mean-v1'
DEPENDENCIES = ('penb_seasonal_gas.py', 'penb_assessment_models.py',
    'penb_assessment_calc.py', 'penb_verification_scope.py', 'penb_systems.py',
    'penb_auxiliary.py', 'penb_fuel_basis.py', 'penb_normative.py', 'models.py',
    'penb_equipment_metadata.py')


class BoilerFacts(Model):
    source_basis: Basis
    fuel: Literal['natural_gas']
    kind: Literal['condensing_modulating']
    services: Literal['heating_only']
    nominal_output_kw: float = Field(strict=True, gt=0, le=35)
    efficiency_basis: Literal['net_calorific_value']


class DistributionFacts(Model):
    source_basis: Basis
    method: Literal['typical_parameter_annual_detail_unavailable']
    detailed_annual_loss_calculation_available: Literal[False]
    mean_water_temperature_c: float = Field(strict=True, ge=45, le=60)
    heated_pipe_length_fraction: float = Field(strict=True, ge=.8, le=1)
    remaining_pipe_insulation: Literal['compliant_with_applicable_legislation']
    remaining_pipe_insulation_basis: Basis


class EmissionFacts(Model):
    source_basis: Basis
    emitter: Literal['hydronic_panel_radiators_at_exterior_wall']
    controller: Literal['thermostatic_head_2K']
    additional_control_multiplier: Literal[1.0]


class AuxiliaryFacts(Model):
    mean_power_source_basis: Basis
    operating_time_source_basis: Basis
    control_source_basis: Basis
    power_basis: Literal['operating_mean_including_selected_control']
    pump_type: Literal['multistage']
    relative_type_factor: Literal[.83]
    operating_mode: Literal['continuous', 'documented_service_demand_interlock']


class SeasonalGasHeatingEvidence(Model):
    method: Literal['CSN730331-1:2020-selected-gas-H-only-seasonal-A4-A20-A24-A13-v1']
    input_basis: Basis
    boiler: BoilerFacts
    distribution: DistributionFacts
    emission: EmissionFacts
    auxiliary: AuxiliaryFacts


class ReferenceHeatingEvidence(Model):
    method: Literal['CZ264:2024-table1-inside-heating-explicit-pump-mean-v1']
    purpose: Literal['classification', 'requirement']
    source_basis: Basis
    distribution_boundary: Literal['inside_system_boundary']
    distribution_boundary_basis: Basis
    pump_base_definition: Literal['same_documented_unregulated_equivalent_operating_mean_as_actual']
    unregulated_equivalent_operating_mean_pump_w: float = Field(strict=True, ge=0, le=1e6)
    pump_base_source_basis: Basis
    same_hydraulic_base_basis: Basis
    actual_control_factor: float = Field(strict=True, gt=0, le=1)
    actual_control_source_basis: Basis
    regulation_power_w: float = Field(strict=True, ge=0, le=1e6)
    other_power_w: float = Field(strict=True, ge=0, le=1e6)
    regulation_and_other_source_basis: Basis
    operating_fraction: OperatingFraction | HourlyOperatingFractions
    operation: Literal['continuous', 'when_service_demand']
    operating_time_source_basis: Basis


def validate_generator(g):
    if g.seasonal_gas_heating is None:
        return
    SeasonalGasHeatingEvidence.model_validate(g.seasonal_gas_heating.model_dump(mode='json'))
    if (g.kind != 'boiler' or g.carrier != 'gas' or g.performance != 1.03 or
        g.distribution_efficiency != .92 or g.emission_efficiency != .88 or
        g.fuel_energy_basis != 'net_calorific_value' or g.fuel_hhv_lhv_ratio is not None or
        g.seasonal_heat_pump is not None or g.auxiliary_active_w != 0 or
        g.recoverable_distribution_fraction != 0):
        raise ValueError('Zdrojové podmínky sezonního plynového H neodpovídají vybrané souhrnné metodě.')
    from .penb_auxiliary import Auxiliary
    a = Auxiliary.model_validate(g.auxiliary_input.model_dump(mode='json')) if g.auxiliary_input is not None else None
    f = g.seasonal_gas_heating.auxiliary
    mode = 'continuous' if f.operating_mode == 'continuous' else 'when_service_demand'
    if (a is None or a.pump_power_basis != 'control_adjusted_average' or
        a.pump_control_factor != .83 or a.operation != mode):
        raise ValueError('Sezonní plynové H vyžaduje doložený průměrný příkon a shodný provoz pomocných zařízení.')


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _sha(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _proof(method=METHOD):
    # Internal small reviewed source record, never a public approval input.
    from . import penb_seasonal_gas_proof as proof
    if (method not in (METHOD, REFERENCE_METHOD) or proof.METHOD != METHOD or
        proof.REFERENCE_METHOD != REFERENCE_METHOD or set(proof.REVIEWED_DEPENDENCIES) != set(DEPENDENCIES)):
        raise ValueError('Neúplný nebo jiný zdrojový kontrakt sezonního plynového H.')
    actual = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
              for name in DEPENDENCIES}
    if actual != proof.REVIEWED_DEPENDENCIES:
        from . import penb_seasonal_gas_current_proof as current
        if (actual != current.REVIEWED_DEPENDENCIES
                or _sha(proof.REVIEWED_DEPENDENCIES) != current.ORIGINAL_DEPENDENCY_MAP_SHA256):
            raise ValueError('Implementace vybrané metody neodpovídá internímu přejímacímu kontraktu.')
        return dict(method=method, source_contract_sha256=_sha(proof.SOURCE_REVIEW),
            source_review=proof.SOURCE_REVIEW, dependency_sha256=actual,
            proof_module_sha256=hashlib.sha256(Path(current.__file__).read_bytes()).hexdigest(),
            preservation_receipt_sha256=current.PRESERVATION_RECEIPT_SHA256)
    return dict(method=method, source_contract_sha256=_sha(proof.SOURCE_REVIEW),
        source_review=proof.SOURCE_REVIEW, dependency_sha256=actual,
        proof_module_sha256=hashlib.sha256(Path(proof.__file__).read_bytes()).hexdigest())


def _close(actual, expected, label):
    if type(actual) not in (int, float) or not math.isfinite(actual):
        raise ValueError('Chybí konečný výstup soustavy: ' + label)
    # Floating-point consistency bound; no vendor or normative tolerance.
    rounding = 64 * sys.float_info.epsilon * max(1., abs(actual), abs(expected))
    if abs(actual - expected) > rounding:
        raise ValueError('Výstup soustavy nesouhlasí s nezávislou aritmetikou: ' + label)


def validate_reference_inputs(configuration):
    profiles = configuration.reference_heating_evidence
    if profiles is None:
        return
    if not profiles or set(profiles) - {'classification', 'requirement'}:
        raise ValueError('Referenční podmínky vytápění vyžadují neprázdné známé účely.')
    # Reference calculation replaces the actual shared H/TV generator with
    # the purpose-specific reference generator.  A separately declared common
    # H distribution pump survives that replacement; shared source auxiliaries
    # remain separate.  Explicit H supplies/circuits still own another pump
    # boundary and cannot claim this aggregate-pump evidence.
    if configuration.heating_supply is not None or configuration.heating_circuits:
        raise ValueError('Společný příkonový základ musí patřit právě použité souhrnné větvi vytápění.')
    shared = configuration.shared_heating_dhw_supply
    if shared is not None and any(s.auxiliary_active_w or s.auxiliary_standby_w or
                                  s.boiler is not None for s in shared.sources):
        raise ValueError('Referenční příkon sdíleného zdroje potřebuje samostatné doložení; tato větev ověřuje pouze oddělené čerpadlo vytápění bez dalších pomocných příkonů výroby.')
    actual = configuration.heating.auxiliary_input
    if actual is None:
        raise ValueError('Chybí skutečný zdrojově doložený průměrný příkonový základ čerpadla.')
    actual = Auxiliary.model_validate(actual.model_dump(mode='json'))
    if actual.pump_power_basis != 'control_adjusted_average':
        raise ValueError('Referenční provozní průměr nelze odvodit z jmenovitého příkonu.')
    for purpose, raw in profiles.items():
        profile = ReferenceHeatingEvidence.model_validate(raw.model_dump(mode='json'))
        if profile.purpose != purpose:
            raise ValueError('Zdrojové podmínky referenčního vytápění patří jinému účelu.')
        if profile.actual_control_factor not in (1., .83, .54):
            raise ValueError('Příkonový základ vyžaduje zvolený typ čerpadla podle A.31, nikoli libovolný řídicí násobek.')
        _close(profile.actual_control_factor, actual.pump_control_factor, 'actual_control_factor')
        _close(profile.unregulated_equivalent_operating_mean_pump_w,
               actual.pump_rated_power_w / actual.pump_control_factor, 'operating_mean_base')
        _close(profile.regulation_power_w, actual.regulation_power_w, 'reference_regulation_inheritance')
        _close(profile.other_power_w, actual.other_power_w, 'reference_other_inheritance')


def reference_input(configuration, purpose):
    """Own purpose/time; mean=.54*base, never rated-to-mean inference."""
    profiles = configuration.reference_heating_evidence
    if profiles is None:
        return None, None
    if purpose not in ('classification', 'requirement'):
        raise ValueError('Zdrojově doložené referenční vytápění vyžaduje výslovný účel volání.')
    validate_reference_inputs(configuration)
    profile = profiles.get(purpose)
    if profile is None:
        return None, None
    mean = .54 * profile.unregulated_equivalent_operating_mean_pump_w
    auxiliary = Auxiliary(source_basis=profile.pump_base_source_basis,
        pump_rated_power_w=mean, pump_power_basis='control_adjusted_average',
        pump_control_factor=.54, regulation_power_w=profile.regulation_power_w,
        other_power_w=profile.other_power_w, operating_fraction=profile.operating_fraction,
        operation=profile.operation)
    binding = dict(method=REFERENCE_METHOD, purpose=purpose,
        profile_sha256=_sha(profile.model_dump(mode='json')),
        distribution_boundary=profile.distribution_boundary,
        reference_pump_operating_mean_w=mean,
        unregulated_equivalent_operating_mean_pump_w=profile.unregulated_equivalent_operating_mean_pump_w,
        reference_type_factor=.54, rated_to_mean_conversion_performed=False)
    return auxiliary, binding


def verify_reference(configuration, thermal, system_result, *, purpose):
    """Own referenceQ and mean/time facts; no actual acceptance receipt needed."""
    auxiliary, binding = reference_input(configuration, purpose)
    if auxiliary is None:
        raise ValueError('Chybí vlastní referenční hranice, průměrný příkon nebo provoz pro účel ' + str(purpose))
    if system_result.get('local_cold_source_ports') is not None or system_result.get('solar_thermal') is not None:
        raise ValueError('Samostatná plynová reference nepokrývá souběh s lokálním zdrojem nebo solární termikou.')
    profile = configuration.reference_heating_evidence[purpose]
    proof = _proof(REFERENCE_METHOD)
    if system_result.get('reference_heating_input_audit') != binding:
        raise ValueError('Referenční soustavový výstup má jiný účel nebo zdrojový provozní kontrakt.')
    rows = thermal['hourly']; ids = set(configuration.zones)
    if len(rows) != 8760 or set(system_result['zones']) != ids:
        raise ValueError('Referenční výstup nemá8760hodin a shodné zóny.')
    demand = []
    for row in rows:
        if set(row['zones']) != ids:
            raise ValueError('Referenční hodinový výstup má jinou sadu zón.')
        powers = [row['zones'][z]['power_w'] for z in ids]
        if any(type(p) not in (int,float) or not math.isfinite(p) for p in powers):
            raise ValueError('Referenční potřeba není konečná hodinová řada.')
        demand.append(math.fsum(max(0., p)/1000 for p in powers))
    fractions = profile.operating_fraction
    if not isinstance(fractions, list): fractions = [fractions] * 8760
    if len(fractions) != 8760:
        raise ValueError('Vlastní referenční provoz nemá8760zlomků.')
    times = [t if profile.operation == 'continuous' or q > 1e-9 else 0.
             for t,q in zip(fractions,demand)]
    power = math.fsum([.54 * profile.unregulated_equivalent_operating_mean_pump_w,
        profile.regulation_power_w, profile.other_power_w])
    fuel = [q/.88/.9/.92 for q in demand]
    electricity = [power*t/1000 for t in times]
    output = system_result['hourly']
    if len(output) != 8760:
        raise ValueError('Referenční soustavový výstup nemá8760hodin.')
    for n,(row,f,e) in enumerate(zip(output,fuel,electricity)):
        _close(row['heating_kwh'], f+e, f'{purpose}H.hour{n+1}')
    total_fuel, total_aux = math.fsum(fuel), math.fsum(electricity)
    _close(system_result['carrier_end_uses_kwh']['gas']['heating'], total_fuel, 'referenceGasH')
    _close(system_result['carrier_end_uses_kwh']['electricity']['heating'], total_aux, 'referenceElectricityH')
    _close(system_result['auxiliary_by_end_use_kwh']['heating'], total_aux, 'referenceAuxH')
    _close(system_result['end_uses']['heating'], math.fsum(fuel+electricity), 'referenceTotalH')
    audit = system_result['auxiliary_input_audit']['heating']
    _close(audit['operating_hours'], math.fsum(times), 'referenceTop')
    _close(audit['annual_electricity_kwh'], total_aux, 'referenceA13')
    if audit['reference'] is not True:
        raise ValueError('Referenční důkaz vyžaduje skutečné referenční volání.')
    return dict(status='accepted_bounded_component', role=purpose+'_reference',
        method=REFERENCE_METHOD, scope='prescribed_reference_H_inside_system_boundary_explicit_mean_A13',
        parameters=dict(generation_LHV=.92, distribution=.9, emission=.88, pump_type=.54),
        source_proof=proof, configuration_sha256=_sha(configuration.model_dump(mode='json')),
        thermal_rows_sha256=_sha(rows), system_result_sha256=_sha(system_result),
        fuel_LHV_kwh=total_fuel, auxiliary_electricity_kwh=total_aux,
        operating_hours=math.fsum(times), provenance=profile.model_dump(mode='json'),
        documentary_facts_authenticated=False, actual_receipt_inherited=False,
        thermal_need_assessed=False, complete_PENB_accepted=False, can_issue=False)


def verify_actual(configuration, thermal, system_result):
    """Recompute from actual source inputs; ignore persisted acceptance audits."""
    g = configuration.heating
    validate_generator(g)
    if g.seasonal_gas_heating is None:
        raise ValueError('Chybí zdrojové podmínky sezonní plynové větve.')
    if (configuration.heating_supply is not None or configuration.shared_heating_dhw_supply is not None
            or configuration.heating_circuits or configuration.combined_stratified_store is not None
            or configuration.stratified_dhw_store is not None
            or configuration.heating_emission is not None or configuration.heating_emissions_by_zone is not None
            or system_result.get('local_cold_source_ports') is not None or system_result.get('solar_thermal') is not None):
        raise ValueError('Zvolenou souhrnnou plynovou větev nahrazuje jiný aktivní zdroj nebo rozvod.')
    if configuration.document_data is not None:
        from .penb_equipment_metadata import validate_against_configuration
        validate_against_configuration(configuration.document_data, configuration)
    proof = _proof()
    rows = thermal['hourly']
    ids = set(configuration.zones)
    if len(rows) != 8760 or set(system_result['zones']) != ids:
        raise ValueError('Skutečná plynová větev nemá stejných8760hodin a shodné zóny.')
    q = []
    for row in rows:
        if set(row['zones']) != ids:
            raise ValueError('Hodinový výstup má jinou sadu zón.')
        powers = [row['zones'][z]['power_w'] for z in ids]
        if any(type(p) not in (int, float) or not math.isfinite(p) for p in powers):
            raise ValueError('Potřeba H není konečná hodinová řada.')
        q.append(math.fsum(max(0., p) / 1000 for p in powers))
    a = g.auxiliary_input
    fractions = a.operating_fraction if isinstance(a.operating_fraction, list) else [a.operating_fraction] * 8760
    if len(fractions) != 8760 or any(type(t) not in (int, float) or not math.isfinite(t) or not 0 <= t <= 1 for t in fractions):
        raise ValueError('Provoz A13 nemá8760konečných zlomků0..1.')
    powers = [a.pump_rated_power_w, a.regulation_power_w, a.other_power_w]
    if any(type(p) not in (int, float) or not math.isfinite(p) or p < 0 for p in powers):
        raise ValueError('A13 vyžaduje konečné nezáporné průměrné příkony.')
    times = [t if a.operation == 'continuous' or heat > 1e-9 else 0. for t, heat in zip(fractions, q)]
    fuel = [heat / .88 / .92 / 1.03 for heat in q]
    auxiliary = [math.fsum(powers) * t / 1000 for t in times]
    delivered = [f + e for f, e in zip(fuel, auxiliary)]
    output = system_result['hourly']
    if len(output) != 8760:
        raise ValueError('Soustavový výstup nemá8760hodin.')
    for n, (row, expected) in enumerate(zip(output, delivered)):
        _close(row['heating_kwh'], expected, f'actualH.hour{n+1}')
    total_fuel, total_aux = math.fsum(fuel), math.fsum(auxiliary)
    _close(system_result['carrier_end_uses_kwh']['gas']['heating'], total_fuel, 'gasH')
    auxiliary_input=system_result['carrier_end_uses_kwh']['electricity']['heating']
    if configuration.pv.normative_production is not None:
        # A13 is gross electrical demand of the H service. Selected onsite PV
        # changes its supplying carrier, not that source-bound pump demand.
        # The separate review below still retains its unaccepted PV branch.
        if configuration.pv.battery_kwh or configuration.pv.immersion_kw or configuration.pv.export_credit:
            raise ValueError('Kontrola hrubé pomocné elektřiny H nepřijímá akumulaci ani benefit přetoku.')
        auxiliary_input+=system_result['carrier_end_uses_kwh']['onsite_solar']['heating']
    _close(auxiliary_input, total_aux, 'electricityH')
    _close(system_result['auxiliary_by_end_use_kwh']['heating'], total_aux, 'auxiliaryH')
    _close(system_result['end_uses']['heating'], math.fsum(delivered), 'totalH')
    audit = system_result['auxiliary_input_audit']['heating']
    _close(audit['operating_hours'], math.fsum(times), 'tHop')
    _close(audit['annual_electricity_kwh'], total_aux, 'A13')
    if audit['reference'] is not False:
        raise ValueError('Skutečný důkaz nelze převzít z referenčního volání.')
    return dict(status='accepted_bounded_component', role='actual', method=METHOD,
        scope='prescribed_useful_H_selected_seasonal_gas_and_A13',
        parameters=dict(generation_LHV=1.03, distribution=.92, emission=.88),
        source_proof=proof, configuration_sha256=_sha(configuration.model_dump(mode='json')),
        thermal_rows_sha256=_sha(rows), system_result_sha256=_sha(system_result),
        fuel_LHV_kwh=total_fuel, auxiliary_electricity_kwh=total_aux,
        operating_hours=math.fsum(times), provenance=g.seasonal_gas_heating.model_dump(mode='json'),
        documentary_facts_authenticated=False, rated_to_mean_conversion_performed=False,
        reference_method_assessed=False, thermal_need_assessed=False,
        capacity_coverage_assessed=False, complete_PENB_accepted=False, can_issue=False)


def review(configuration, cases=None):
    """Actual and reference states stay separate; no trusted receipt argument."""
    g = configuration.heating
    evidence = getattr(g, 'seasonal_gas_heating', None)
    actual = dict(status='input_context_missing', role='actual', reason='Použitá skutečná větev nemá zdrojové podmínky ověřitelné vybrané metody.')
    if evidence is not None:
        actual['reason'] = 'Zdrojové podmínky jsou zadány; chybí vypočtené skutečné soustavové řady.'
        if cases is not None and 'actual' in cases:
            try:
                case = cases['actual']
                receipt = verify_actual(configuration, case['thermal'], case['systems'])
                actual = dict(status='verified_component_for_declared_scope', role='actual',
                    reason='Skutečná sezonní plynová větev a A13 souhlasí se zdrojovými podmínkami a nezávislou aritmetikou.', receipt=receipt)
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
                actual = dict(status='method_evidence_missing', role='actual', reason=str(error))
    elif g.kind != 'boiler' or g.carrier != 'gas':
        actual['status'] = 'method_evidence_missing'
        actual['reason'] = 'Použitý skutečný zdroj má jinou metodu než vybrané sezonní plynové H.'
    references = {}
    for purpose, key in [('classification', 'reference'), ('requirement', 'reference_requirement')]:
        if key == 'reference' or cases is not None and key in cases:
            references[purpose] = dict(status='input_context_missing', role=purpose + '_reference',
                reason='Pro tento účel chybí vlastní referenční hranice nebo zdrojový základ průměrného příkonu a provoz; činitel.54 se použije jednou.')
            profile = (configuration.reference_heating_evidence or {}).get(purpose)
            if profile is not None:
                references[purpose]['reason'] = 'Podmínky reference jsou zadány; chybí vlastní vypočtené referenční řady.'
                if cases is not None and key in cases:
                    try:
                        case = cases[key]
                        receipt = verify_reference(configuration, case['thermal'], case['systems'], purpose=purpose)
                        references[purpose] = dict(status='verified_component_for_declared_scope',
                            role=purpose+'_reference', reason='Vlastní referenční plynové H a A13 souhlasí s právními parametry a vlastním příkonovým a časovým základem.', receipt=receipt)
                    except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
                        references[purpose] = dict(status='method_evidence_missing', role=purpose+'_reference', reason=str(error))
    other = []
    if configuration.hot_water.enabled: other.append('dhw')
    if any(z.cooling_enabled for z in configuration.zones.values()): other.append('cooling')
    if any(z.mechanical_ventilation for z in configuration.zones.values()): other.append('ventilation')
    if configuration.pv.capacity_kwp: other.append('pv')
    if configuration.pv.battery_kwh or configuration.pv.immersion_kw: other.append('storage')
    leaves = [actual, *references.values()]
    complete = all(r['status'] == 'verified_component_for_declared_scope' for r in leaves) and not other
    missing = [r['role'] + ': ' + r['reason'] for r in leaves if r['status'] != 'verified_component_for_declared_scope']
    if other: missing.append('Samostatné použité soustavové větve: ' + ', '.join(other))
    return dict(actual=actual, references=references, other_used_branches=other,
        combined=dict(status='verified_component_for_declared_scope' if complete else 'method_evidence_missing',
            reason='Použité soustavové komponenty mají odpovídající důkazy.' if complete else ' '.join(missing)),
        complete_building_methods_accepted=False, can_issue=False)
