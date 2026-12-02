"""Prescribed-load counterexamples for the generic shared seasonal component.

No annual thermal solver, vendor target, cached status, case-ID predicate or
synthetic test fact is treated as an authenticated building document.
"""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from backend import penb_shared_constant_gas_proof as proof, penb_systems
from test_penb_closure_systems import shared_case, BASIS


def evidence_for(c):
    """Explicit synthetic facts, not normative defaults inferred from outputs."""
    s = c.shared_heating_dhw_supply.sources[0]
    w = c.hot_water
    def pump(a):
        return dict(mean_power_basis=BASIS, control_basis=BASIS,
            operating_time_basis=BASIS, **{k: getattr(a, k) for k in (
                'pump_power_basis', 'pump_rated_power_w', 'pump_control_factor',
                'regulation_power_w', 'other_power_w', 'operation')},
            operating_fraction=a.operating_fraction if isinstance(a.operating_fraction, list)
                else [a.operating_fraction]*8760)
    return proof.SharedConstantGasEvidence.model_validate(dict(method=proof.METHOD,
        input_basis=BASIS, source_time_basis=BASIS,
        efficiencies=dict(source_basis=BASIS, operating_basis='documented_seasonal_service_average',
            energy_basis='net_calorific_value', heating=s.heating_performance, dhw=s.dhw_performance),
        heating=dict(distribution_basis=BASIS, emission_basis=BASIS,
            distribution_efficiency=c.heating.distribution_efficiency,
            emission_efficiency=c.heating.emission_efficiency,
            reference_distribution_boundary='inside_system_boundary', reference_boundary_basis=BASIS),
        hot_water=dict(temperatures_basis=BASIS, water_capacity_basis=BASIS,
            water_capacity_kj_l_k=4.18, tank_basis=BASIS, pipes_basis=BASIS,
            pipe_operating_time_basis=BASIS, **{k: getattr(w, k) for k in (
                'hot_c', 'cold_c', 'storage_l', 'storage_loss_wh_l_day', 'pipe_length_m',
                'pipe_loss_wh_m_day', 'pipe_loss_operation')}),
        heating_pump=pump(c.heating.auxiliary_input), dhw_pump=pump(w.generator.auxiliary_input)))


@pytest.fixture
def case():
    c, services, thermal = shared_case()
    # Explicit nonuniform TV operating calendar; not continuous8760 by default.
    c.hot_water.generator.auxiliary_input.operating_fraction = [1. if h % 24 < 18 else 0. for h in range(8760)]
    e = evidence_for(c)
    cases = {}
    for role, key in [('actual', 'actual'), ('classification', 'reference'), ('requirement', 'reference_requirement')]:
        systems = penb_systems.calculate(thermal[role], services, c,
            reference=role != 'actual', reference_purpose=None if role == 'actual' else role)
        cases[key] = dict(thermal=thermal[role], services=services, systems=systems)
    return c, e, cases


def test_shared_actual_and_both_independent_references_verify(case):
    c, e, cases = case
    r = proof.review(c, cases, e)
    assert r['combined']['status'] == 'verified_component_for_declared_scope'
    assert r['actual']['annual_kwh']['auxiliary_dhw'] == pytest.approx(19.71)
    assert r['actual']['maximum_shared_hourly_runtime'] < 1
    assert r['actual']['annual_kwh']['gas_heating'] != r['references']['classification']['annual_kwh']['gas_heating']
    assert r['references']['classification']['annual_kwh']['gas_heating'] != r['references']['requirement']['annual_kwh']['gas_heating']
    assert r['actual']['parameters']['generation_TV'] == .9
    assert r['references']['classification']['parameters']['generation_TV'] == .88
    assert not r['can_issue'] and not r['complete_building_methods_accepted']
    assert not r['actual']['native_outputs_used_as_prediction']
    assert not r['actual']['documentary_facts_authenticated']


def test_shared_gas_accounts_for_solar_heat_and_controller_once(case):
    from backend import penb_solar_thermal_main, penb_solar_thermal_services
    from test_penb_solar_thermal_hourly import spec

    c, e, cases = case
    actual = cases['actual']
    selected = spec(serve_dhw=False)
    solar_context = penb_solar_thermal_main.context(c, selected)
    systems = penb_solar_thermal_services.calculate(
        actual['thermal'], actual['services'], c, solar_context=solar_context)
    actual['systems'] = systems
    result = proof.review(c, cases, e, solar_system=selected)
    assert result['combined']['status'] == 'verified_component_for_declared_scope', result['actual'].get('reason')
    assert systems['carrier_end_uses_kwh']['onsite_solar_thermal']['heating'] > 0
    first = systems['hourly'][0]
    assert first['solar_thermal_heating_kwh'] == 0
    assert first['solar_thermal_controller_kwh'] == .001
    first['solar_thermal_controller_kwh'] += .0001
    systems['hourly'][1]['solar_thermal_controller_kwh'] -= .0001
    result = proof.review(c, cases, e, solar_system=selected)
    assert result['actual']['reason'].endswith('hour1 solar controller_kwh')
    assert result['references']['classification']['status'] == 'verified_component_for_declared_scope'


def test_generic_operands_are_not_SC1_values_or_identifiers(case):
    c, _, cases = case
    c.shared_heating_dhw_supply.sources[0].id = 'different-building-source'
    c.shared_heating_dhw_supply.sources[0].heating_performance = 1.01
    c.shared_heating_dhw_supply.sources[0].dhw_performance = .83
    c.heating.distribution_efficiency = .93
    c.hot_water.storage_l = 451.
    c.hot_water.storage_loss_wh_l_day = 1.1
    e = evidence_for(c)
    for key, row in cases.items():
        row['systems'] = penb_systems.calculate(row['thermal'], row['services'], c,
            reference=key != 'actual', reference_purpose={'reference': 'classification', 'reference_requirement': 'requirement'}.get(key))
    assert proof.review(c, cases, e)['combined']['status'] == 'verified_component_for_declared_scope'
    assert proof.review(c, cases, e)['references']['classification']['annual_kwh']['gas_dhw'] > 0


@pytest.mark.parametrize('key', ['heating_kwh', 'dhw_kwh'])
def test_tampered_single_hour_cannot_hide_in_annual_total(case, key):
    c, e, cases = case
    cases['actual']['systems']['hourly'][417][key] += .1
    cases['actual']['systems']['hourly'][418][key] -= .1
    r = proof.review(c, cases, e)
    assert r['actual']['status'] == 'method_evidence_missing'
    assert r['combined']['status'] == 'method_evidence_missing'
    assert r['references']['classification']['status'] == 'verified_component_for_declared_scope'


def test_missing_role_is_not_inherited_from_an_equal_reference(case):
    c, e, cases = case
    del cases['reference_requirement']
    r = proof.review(c, cases, e)
    assert r['references']['requirement']['status'] == 'method_evidence_missing'
    assert r['references']['classification']['status'] == 'verified_component_for_declared_scope'


def test_cross_purpose_receipt_is_rejected_even_when_totals_are_overwritten(case):
    c, e, cases = case
    cases['reference_requirement'] = deepcopy(cases['reference'])
    assert proof.review(c, cases, e)['references']['requirement']['status'] == 'method_evidence_missing'


@pytest.mark.parametrize('key', ['auxiliary_active_w', 'auxiliary_standby_w'])
def test_unallocated_source_auxiliary_is_outside_scope(case, key):
    c, e, cases = case
    setattr(c.shared_heating_dhw_supply.sources[0], key, 1.)
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_multiple_sources_are_not_promoted_by_a_component_PASS(case):
    c, e, cases = case
    c.shared_heating_dhw_supply.sources.append(c.shared_heating_dhw_supply.sources[0].model_copy(update={'id': 'second'}))
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_shared_time_budget_recomputed_from_inputs_not_trusted_audit(case):
    c, e, cases = case
    c.shared_heating_dhw_supply.sources[0].available_hours = 0.
    with pytest.raises(ValueError, match='časový rozpočet'):
        proof.verify(c, **cases['actual'], evidence=e)


def test_undocumented_efficiency_or_pump_time_fails_closed(case):
    c, e, cases = case
    e.efficiencies.heating = .94
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'
    e = evidence_for(c)
    e.dhw_pump.operating_fraction[23] = .5
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_rated_test_point_is_not_a_documented_seasonal_service_average(case):
    _, e, _ = case
    raw = e.model_dump(mode='json')
    raw['efficiencies']['operating_basis'] = 'rated_test_point'
    with pytest.raises(ValidationError):
        proof.SharedConstantGasEvidence.model_validate(raw)


def test_hourly_calendar_cannot_be_truncated(case):
    _, e, _ = case
    raw = e.model_dump(mode='json')
    raw['dhw_pump']['operating_fraction'] = [1.]*8759
    with pytest.raises(ValidationError):
        proof.SharedConstantGasEvidence.model_validate(raw)


def test_no_evidence_or_cached_status_promotes_nothing(case):
    c, e, cases = case
    assert proof.review(c, cases)['combined']['status'] == 'method_evidence_missing'
    cases['actual']['systems']['accepted'] = True
    cases['actual']['systems']['carrier_end_uses_kwh']['gas']['dhw'] += 1
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_other_used_services_do_not_inherit_H_TV_component_acceptance(case):
    c, e, cases = case
    c.zones['Z1'].cooling_enabled = True
    r = proof.review(c, cases, e)
    assert r['shared_H_TV_component']['status'] == 'verified_component_for_declared_scope'
    assert r['combined']['status'] == 'method_evidence_missing'
    assert 'cooling needs separate proof' in r['unsupported_used_components']


def test_existing_sale_route_does_not_require_an_unused_requirement_annual(case):
    from backend.penb_requirements import Route
    c, e, cases = case
    c.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=BASIS, purpose='existing_sale_or_rent', exemptions_claimed=False)
    c.requirement_reference_regime = None
    del cases['reference_requirement']
    r = proof.review(c, cases, e)
    assert r['required_roles'] == ['actual', 'classification']
    assert r['references']['requirement']['status'] == 'not_applicable'
    assert r['combined']['status'] == 'verified_component_for_declared_scope'


def test_new_building_route_still_requires_both_reference_purposes(case):
    from backend.penb_requirements import Route
    c, e, cases = case
    c.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=BASIS, purpose='new_building_from_2022', exemptions_claimed=False)
    c.requirement_reference_regime = 'nzeb_2022'
    del cases['reference_requirement']
    r = proof.review(c, cases, e)
    assert r['required_roles'] == ['actual', 'classification', 'requirement']
    assert r['combined']['status'] == 'method_evidence_missing'


def test_new_evidence_field_does_not_expand_the_old_H_only_source_method(case):
    from backend import penb_seasonal_gas
    c, e, cases = case
    c.shared_constant_gas_evidence = e
    old = penb_seasonal_gas.review(c, cases)
    assert old['actual']['status'] != 'verified_component_for_declared_scope'
    assert old['combined']['status'] == 'method_evidence_missing'
    assert proof.review(c, cases)['shared_H_TV_component']['status'] == 'verified_component_for_declared_scope'


@pytest.mark.parametrize('missing_reference', [{}, None, {'systems': {}}, {'thermal': {}}])
def test_real_scope_hook_reports_partial_reference_context_without_crashing(case, missing_reference):
    from backend import penb_verification_scope
    from test_penb_verification_scope import minimum
    c, e, cases = case
    _, compiled = minimum.__wrapped__()
    compiled = {**compiled, 'services': cases['actual']['services']}
    c.shared_constant_gas_evidence = e
    # The actual ledger is really evaluated. The second role is deliberately
    # unavailable, as in a preview/incomplete calculation; no monkeypatched
    # reviewer or fake cached acceptance substitutes for the integration hook.
    report = penb_verification_scope.report(c, compiled,
        system_cases={'actual': cases['actual'], 'reference': missing_reference})
    rows = {r['id']: r for r in report['components']}
    assert rows['systems_actual_heating']['status'] == 'verified_component_for_declared_scope'
    assert rows['systems_reference_classification_heating']['status'] == 'method_evidence_missing'
    assert rows['systems']['status'] == 'method_evidence_missing'
    assert not report['calculation_methods_accepted'] and not report['can_issue']
