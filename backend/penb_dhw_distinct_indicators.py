"""Distinct thermal G-table indicators and EN15316-1 §7 system indicator.

Private candidate, not a document-admission switch. Only the already bounded
declared single-gas H/TV chain is supported. No yearly calculation, tariff,
PV allocation, fuel conversion, or source auxiliary allocation is changed.
"""
from math import fsum, isfinite
import hashlib
import json


METHOD = 'declared-single-gas-DHW-distinct-reporting-indicators-v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def need(value, message):
    if not value:
        raise ValueError(message)


def close(found, expected, message):
    need(type(found) in (int, float) and isfinite(found) and
        abs(found-expected) <= 2e-9 + 2e-11*abs(expected), message)


def readout(configuration, actual_case, original_services, document_operands,
        *, equation33_evaluator, solar_system=None):
    """Replay current original H/TV ports, then report separate boundaries.

    G generation = thermal output / LHV fuel input; distribution and storage
    = tap heat / generator heat output. The §7 indicator is for the WHOLE TV
    chain and therefore includes all external TV auxiliary electricity once.
    The whole-chain indicator does not identify individual pump ownership
    inside the chain, and is never substituted into both G-table columns.
    Normative interpretation is subject to independent source review.
    """
    from backend import penb_shared_constant_gas_proof as shared
    c = configuration
    evidence = c.shared_constant_gas_evidence
    need(evidence is not None and c.hot_water.enabled,
        'Current explicit shared seasonal gas evidence and enabled TV required.')
    need(c.dhw_distribution is None and c.pv.thermal_preheater is None,
        'Detailed networks and preheater composition need their own reporting boundary.')
    systems = actual_case['systems']
    if solar_system is not None or 'solar_thermal' in systems:
        from .penb_solar_thermal_hourly import System

        need(solar_system is not None and 'solar_thermal' in systems,
            'Výkaz TV vyžaduje shodný solární vstup a výsledek skutečné soustavy.')
        solar_system = System.model_validate(solar_system)
        need(solar_system.model_dump(mode='json') == systems['solar_thermal']['input'],
            'Vypočtená solární soustava se liší od zadání PENB.')
    proof = shared.verify(c, actual_case['thermal'], original_services,
        systems, evidence, purpose=None, solar_system=solar_system)
    need(proof['status'] == 'verified_component_for_declared_scope',
        'Current native source/loss/time/auxiliary chain did not verify.')
    raw = c.model_dump(mode='json')
    need(document_operands['configuration_sha256'] == digest(raw),
        'Original document operands use another configuration.')
    need(document_operands['payload_sha256'] == digest(document_operands['zones']),
        'Original document operand payload changed.')
    need(document_operands['hot_water'] == {
        'enabled': True, 'hot_c': c.hot_water.hot_c, 'cold_c': c.hot_water.cold_c},
        'Original TV temperatures changed.')
    ids = sorted(c.zones)
    need(sorted(document_operands['zones']) == ids,
        'Document and source TV zones differ.')
    draws = []
    for zid in ids:
        row = document_operands['zones'][zid]['dhw_l']
        need(type(row) is list and len(row) == 8760 and
            all(type(v) in (int, float) and isfinite(v) and v >= 0 for v in row),
            'Complete finite nonnegative original TV draws required.')
        need(row == original_services['zones'][zid]['dhw_l'],
            'Document draw differs from original source service.')
        draws.append(row)
    litres = fsum(fsum(v) for v in draws)
    tap = litres*evidence.hot_water.water_capacity_kj_l_k*(c.hot_water.hot_c-c.hot_water.cold_c)/3600
    losses = systems['dhw_aggregate_loss_audit']
    tank = losses['annual_tank_loss_kwh']
    pipe = losses['annual_pipe_loss_kwh']
    device = systems['shared_heating_dhw_dispatch']['sources'][0]
    source = device['services']['dhw']
    heat = source['useful_output_kwh']
    fuel = source['carrier_input_kwh']
    aux = proof['annual_kwh']['auxiliary_dhw']
    close(heat, tap+tank+pipe, 'Generator outlet does not close original tap/loss boundary.')
    close(fuel, proof['annual_kwh']['gas_dhw'], 'Actual LHV fuel differs from current source replay.')
    close(heat, fuel*evidence.efficiencies.dhw, 'Declared thermal conversion does not close.')
    need(source['auxiliary_kwh'] == 0, 'Nonzero source auxiliary needs separate boundary review.')
    indicator = equation33_evaluator(thermal_output_kwh=[tap], electric_output_kwh=[0.],
        energy_input_kwh=[fuel], auxiliary_input_kwh=[aux], electric_conversion_factor=2.5)
    return dict(method=METHOD, status='candidate_distinct_boundaries_source_peer_pending',
        period_hours=8760, source_id=device['id'],
        thermal_G=dict(generation_factor=heat/fuel if fuel else evidence.efficiencies.dhw,
            generation_basis='thermal_generator_outlet_over_LHV_fuel; declared seasonal value if no fuel flow',
            distribution_storage_efficiency=tap/heat if heat else None,
            distribution_basis='tap_heat_over_generator_heat_outlet; no fuel or external AC in this denominator',
            volume_m3=litres/1000, useful_tap_heat_kwh=tap,
            generator_heat_outlet_kwh=heat, generator_fuel_LHV_kwh=fuel,
            tank_loss_kwh=tank, pipe_loss_kwh=pipe),
        auxiliary_electricity_kwh=aux, auxiliary_added_to_energy_balance=False,
        equation33_whole_DHW_system_indicator=indicator,
        equation33_scope='whole TV chain from LHV fuel and external service auxiliary to actual tap heat',
        equation33_not_substituted_for_G_thermal_columns=True,
        intra_chain_pump_ownership_inferred=False,
        bindings=dict(configuration_sha256=digest(raw),
            physical_input_sha256=actual_case['thermal']['input_sha256'],
            original_service_sha256=digest(original_services),
            original_document_operand_sha256=digest(document_operands),
            current_component_proof_sha256=digest(proof)),
        normative_G_interpretation_accepted=False, document_gate_override=False,
        whole_DHW_or_PENB_admitted=False, annual_calculation_calls=0, can_issue=False)
