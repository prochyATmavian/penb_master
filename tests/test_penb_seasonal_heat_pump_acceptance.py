"""Prescribed-load H/TV/reference checks, not a thermal or native annual oracle."""
from copy import deepcopy
from fractions import Fraction

import pytest
from pydantic import ValidationError

from backend import penb_seasonal_heat_pump_acceptance as proof, penb_systems
from backend.penb_assessment_models import Assessment
from backend.penb_heat_pump_seasonal import METHOD as FACTOR_METHOD, SeasonalHeatPump
from test_penb_closure_systems import shared_case, BASIS
from test_penb_heat_pump_seasonal import factor, product


def evidence_for(c):
    w = c.hot_water
    def pump(a):
        return dict(mean_power_basis=BASIS, control_basis=BASIS, operating_time_basis=BASIS,
            **{k: getattr(a, k) for k in ['pump_power_basis', 'pump_rated_power_w',
                'pump_control_factor', 'regulation_power_w', 'other_power_w', 'operation']},
            operating_fraction=a.operating_fraction if isinstance(a.operating_fraction, list) else [a.operating_fraction]*8760)
    def allocation(service):
        return dict(source_basis=BASIS, service=service, generator_id='declared-device-'+service,
            allocation_method='documented_single_source_annual_service_allocation',
            assigned_service_fraction=1., annual_coverage_basis=BASIS, operating_conditions_basis=BASIS)
    return proof.SeasonalHeatPumpEvidence.model_validate(dict(method=proof.METHOD, input_basis=BASIS,
        heating_allocation=allocation('heating'), dhw_allocation=allocation('dhw'),
        heating_profile=c.heating.seasonal_heat_pump.model_dump(mode='json'),
        dhw_profile=w.generator.seasonal_heat_pump.model_dump(mode='json'),
        heating=dict(distribution_basis=BASIS, emission_basis=BASIS,
            distribution_efficiency=c.heating.distribution_efficiency,
            emission_efficiency=c.heating.emission_efficiency,
            reference_distribution_boundary='inside_system_boundary', reference_boundary_basis=BASIS),
        hot_water=dict(temperatures_basis=BASIS, water_capacity_basis=BASIS,
            water_capacity_kj_l_k=4.18, tank_basis=BASIS, pipes_basis=BASIS,
            pipe_operating_time_basis=BASIS, **{k: getattr(w, k) for k in ['hot_c', 'cold_c',
                'storage_l', 'storage_loss_wh_l_day', 'pipe_length_m', 'pipe_loss_wh_m_day', 'pipe_loss_operation']}),
        heating_pump=pump(c.heating.auxiliary_input), dhw_pump=pump(w.generator.auxiliary_input)))


def configured_case():
    c, services, thermal = shared_case()
    # Full-year nonuniform service loads, deliberately different by role;
    # terminal heat is prescribed, never read from a native result.
    for role, pattern in [('actual', [0., .7832, 1.5664, 0.]),
                          ('classification', [.72864, 0., 1.45728, 0.]),
                          ('requirement', [0., .72864, 0., 0.])]:
        thermal[role] = dict(hourly=[dict(zones={'Z1': dict(power_w=q*1000)}) for q in pattern*2190])
    c.shared_heating_dhw_supply = None
    c.heating.kind = c.hot_water.generator.kind = 'heat_pump'
    c.heating.carrier = c.hot_water.generator.carrier = 'electricity'
    c.heating.seasonal_heat_pump = SeasonalHeatPump(method=FACTOR_METHOD, heating=product())
    c.hot_water.generator.seasonal_heat_pump = SeasonalHeatPump(method=FACTOR_METHOD, dhw=product(.685))
    c.hot_water.generator.auxiliary_input.operating_fraction = [.5 if h % 24 < 12 else 0. for h in range(8760)]
    c = Assessment.model_validate(c.model_dump(mode='json'))
    e = evidence_for(c)
    cases = {}
    for role, key in [('actual', 'actual'), ('classification', 'reference'), ('requirement', 'reference_requirement')]:
        systems = penb_systems.calculate(thermal[role], services, c,
            reference=role != 'actual', reference_purpose=None if role == 'actual' else role)
        cases[key] = dict(thermal=thermal[role], services=services, systems=systems)
    return c, e, cases


@pytest.fixture(scope='module')
def immutable_case():
    return configured_case()


@pytest.fixture
def case(immutable_case):
    return deepcopy(immutable_case)


def test_seasonal_actual_and_two_independent_reference_roles_are_accepted(case):
    c, e, cases = case
    r = proof.review(c, cases, e)
    assert r['combined']['status'] == 'verified_component_for_declared_scope'
    assert r['actual']['annual_kwh']['unit_heating'] == pytest.approx(float(Fraction(6570)/Fraction(3818, 1000)))
    assert r['actual']['parameters']['generation_H'] == pytest.approx(3.818)
    assert r['actual']['parameters']['generation_TV'] == pytest.approx(3.151)
    assert r['actual']['annual_kwh']['auxiliary_dhw'] == pytest.approx(6.57)
    assert r['references']['classification']['annual_kwh']['unit_heating'] == pytest.approx(6570.)
    assert r['references']['requirement']['annual_kwh']['unit_heating'] == pytest.approx(2190.)
    assert r['references']['classification']['annual_kwh']['ambient_heating'] == 0.
    assert not r['actual']['source_sizing_or_share_derived']
    assert not r['actual']['thermal_need_assessed']
    assert not r['can_issue'] and not r['complete_building_methods_accepted']


def test_direct_sourced_factors_are_generic_not_SEI_numeric_case_predicates(case):
    c, _, cases = case
    c.heating.seasonal_heat_pump = SeasonalHeatPump(method=FACTOR_METHOD, heating=factor(5.23))
    c.hot_water.generator.seasonal_heat_pump = SeasonalHeatPump(method=FACTOR_METHOD, dhw=factor(2.731))
    c.heating.distribution_efficiency = .94
    c.hot_water.storage_l = 451.
    c.hot_water.storage_loss_wh_l_day = 1.31
    e = evidence_for(c)
    for key, row in cases.items():
        row['systems'] = penb_systems.calculate(row['thermal'], row['services'], c,
            reference=key != 'actual', reference_purpose={'reference': 'classification', 'reference_requirement': 'requirement'}.get(key))
    assert proof.review(c, cases, e)['combined']['status'] == 'verified_component_for_declared_scope'


@pytest.mark.parametrize('key', ['heating_kwh', 'dhw_kwh', 'nonrenewable_primary_kwh'])
def test_single_hour_mutation_cannot_hide_behind_unchanged_annual_sum(case, key):
    c, e, cases = case
    cases['actual']['systems']['hourly'][19][key] += .1
    cases['actual']['systems']['hourly'][20][key] -= .1
    r = proof.review(c, cases, e)
    assert r['actual']['status'] == 'method_evidence_missing'
    assert r['references']['classification']['status'] == 'verified_component_for_declared_scope'


@pytest.mark.parametrize('carrier,use', [('electricity', 'heating'), ('ambient', 'heating'),
                                        ('electricity', 'dhw'), ('ambient', 'dhw')])
def test_annual_carrier_purpose_mutation_is_rejected(case, carrier, use):
    c, e, cases = case
    cases['actual']['systems']['carrier_end_uses_kwh'][carrier][use] += .2
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_missing_reference_is_not_inherited_from_other_role(case):
    c, e, cases = case
    del cases['reference_requirement']
    r = proof.review(c, cases, e)
    assert r['references']['requirement']['status'] == 'method_evidence_missing'
    assert r['references']['classification']['status'] == 'verified_component_for_declared_scope'


def test_cross_purpose_reference_copy_fails_even_with_unchanged_totals(case):
    c, e, cases = case
    cases['reference_requirement'] = deepcopy(cases['reference'])
    assert proof.review(c, cases, e)['references']['requirement']['status'] == 'method_evidence_missing'


def test_changing_source_factor_requires_fresh_results_and_same_source_evidence(case):
    c, e, cases = case
    c.heating.seasonal_heat_pump = SeasonalHeatPump(method=FACTOR_METHOD, heating=factor(6.))
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'
    e = evidence_for(c)
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_changed_source_auxiliary_time_cannot_reuse_old_output(case):
    c, _, cases = case
    c.hot_water.generator.auxiliary_input.operating_fraction = [1.]*8760
    e = evidence_for(c)
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_internal_factor_auxiliary_is_not_added_as_external_twice(case):
    c, e, cases = case
    c.heating.auxiliary_active_w = 10.
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_declared_coverage_has_no_client_approval_shortcut(case):
    _, e, _ = case
    raw = e.model_dump(mode='json')
    raw['approved'] = True
    with pytest.raises(ValidationError):
        proof.SeasonalHeatPumpEvidence.model_validate(raw)
    raw.pop('approved')
    raw['heating_allocation']['assigned_service_fraction'] = .9
    with pytest.raises(ValidationError):
        proof.SeasonalHeatPumpEvidence.model_validate(raw)


def test_no_cached_proof_changes_a_failed_output_review(case):
    c, e, cases = case
    cases['actual']['systems']['hourly'][0]['dhw_kwh'] += 2.
    cases['actual']['systems']['accepted'] = True
    cases['actual']['systems']['verification_scope'] = {'status': 'verified_component_for_declared_scope'}
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_reference_cannot_inherit_actual_profile_or_environment(case):
    c, e, cases = case
    cases['reference']['systems']['seasonal_heat_pump_audit'] = deepcopy(cases['actual']['systems']['seasonal_heat_pump_audit'])
    assert proof.review(c, cases, e)['references']['classification']['status'] == 'method_evidence_missing'


def test_missing_external_auxiliary_is_unknown_even_if_effectively_zero(case):
    c, e, cases = case
    c.hot_water.generator.auxiliary_input = None
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_partial_roles_without_current_results_are_not_accepted(case):
    c, e, _ = case
    r = proof.review(c, None, e)
    assert all(v['status'] == 'method_evidence_missing' for v in [r['actual'], *r['references'].values()])


@pytest.mark.parametrize('key', ['heating', 'dhw'])
def test_changed_monthly_service_total_is_rejected(case, key):
    c, e, cases = case
    cases['actual']['systems']['monthly'][6]['end_uses'][key] += .1
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_actual_pv_conversion_is_not_silently_accepted_by_heat_pump_component(case):
    c, e, cases = case
    c.pv.capacity_kwp = 1.
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_independent_dhw_solar_displaces_only_backup_heat_and_uses_physical_pump_electricity(case):
    import math
    from backend import penb_alternative_heat_pump as provider, penb_solar_thermal_main as solar_main
    from backend import penb_solar_thermal_services
    from backend.penb_requirements import Route
    from backend.penb_solar_thermal_hourly import CollectorLoopLocation
    from test_penb_solar_thermal_hourly import spec

    c, e, cases = case
    c.seasonal_heat_pump_evidence = e
    c.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        purpose='existing_sale_or_rent', source_basis=BASIS, exemptions_claimed=False)
    system = spec(serve_heating=False, hot_water_c=c.hot_water.hot_c, cold_water_c=c.hot_water.cold_c)
    system.collector.loop_location = CollectorLoopLocation(code='OUT', source_basis=BASIS)
    actual = cases['actual']
    baseline = actual['systems']
    actual['systems'] = systems = penb_solar_thermal_services.calculate(
        actual['thermal'], actual['services'], c, solar_context=solar_main.context(c, system))
    reviewed = proof.review(c, cases, e, solar_system=system)
    assert reviewed['combined']['status'] == 'verified_component_for_declared_scope', reviewed['actual']
    assert reviewed['references']['classification']['status'] == 'verified_component_for_declared_scope'
    assert 'solar_thermal' not in cases['reference']['systems']
    assert not reviewed['can_issue']
    actual_solar = systems['solar_thermal']['hourly']
    heat = math.fsum(row['dhw_kwh'] for row in actual_solar)
    auxiliary = math.fsum(row['pump_kwh'] + row['controller_kwh'] for row in actual_solar)
    assert heat > 0. and auxiliary > 0.
    assert systems['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw'] == pytest.approx(heat)
    assert systems['dhw_aggregate_loss_audit'] == baseline['dhw_aggregate_loss_audit']
    assert baseline['carriers']['electricity'] - systems['carriers']['electricity'] == pytest.approx(
        heat / 3.151 - auxiliary)
    compiled = dict(services=actual['services'], pipeline_input_features={'humidity': False},
                    pipeline_solar_thermal=system.model_dump(mode='json'))
    book = provider.physical_book(c, compiled, dict(cases=cases), 'same-building')
    assert len(book.ports) == 1 and book.ports[0].port_id == 'grid'
    assert math.fsum(book.ports[0].hourly_kwh) == pytest.approx(
        math.fsum(row['grid_all_kwh'] for row in systems['hourly']))

    changed = c.model_copy(deep=True)
    changed.heating.seasonal_heat_pump = SeasonalHeatPump(method=FACTOR_METHOD, heating=factor(4.5))
    changed.seasonal_heat_pump_evidence = evidence_for(changed)
    upgraded = dict(actual, systems=penb_solar_thermal_services.calculate(
        actual['thermal'], actual['services'], changed, solar_context=solar_main.context(changed, system)))
    upgraded_book = provider.physical_book(changed, compiled, dict(cases={'actual': upgraded}), 'same-building')
    assert upgraded['systems']['solar_thermal'] == systems['solar_thermal']
    assert upgraded['systems']['carrier_end_uses_kwh']['electricity']['dhw'] == systems['carrier_end_uses_kwh']['electricity']['dhw']
    heating_need = 6570.
    assert math.fsum(book.ports[0].hourly_kwh) - math.fsum(upgraded_book.ports[0].hourly_kwh) == pytest.approx(
        heating_need * (1 / 3.818 - 1 / 4.5))

    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'
    actual_solar[26]['pump_kwh'] += .01
    with pytest.raises(ValueError, match='solar ledger pump'):
        provider.physical_book(c, compiled, dict(cases=cases), 'same-building')


def test_hp_candidate_carries_same_solar_and_rejects_changes_to_dhw_source(case, monkeypatch):
    from backend import penb_alternative_heat_pump as provider, penb_solar_thermal_main as solar_main
    from backend import penb_alternative_intake as intake, store, penb_workflow
    from backend.penb_pipeline_measures import Package
    from backend.penb_requirements import Route
    from test_penb_alternative_cashflow import candidate
    from test_penb_solar_thermal_hourly import spec
    from test_penb_solar_thermal_main import document_with_solar
    from test_penb_workflow import replace

    c, e, _ = case
    c.seasonal_heat_pump_evidence = e
    c.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        purpose='existing_sale_or_rent', source_basis=BASIS, exemptions_claimed=False)
    new_profile = SeasonalHeatPump(method=FACTOR_METHOD, heating=factor(4.5))
    system = spec(serve_heating=False, hot_water_c=c.hot_water.hot_c, cold_water_c=c.hot_water.cold_c)
    document, _ = document_with_solar()
    document = replace(document, 'renewables', lambda row: row['value'].update(
        solar_thermal=system.model_dump(mode='json')))
    proposal = candidate('heat_pump')
    proposal['economics']['tariffs'] = [
        tariff for tariff in proposal['economics']['tariffs'] if tariff['port_id'] == 'grid']
    document.penb[intake.REGISTRY] = {'study': dict(id='study', source_basis=BASIS,
        post_steps_1_3_package_id='envelope', candidates=[proposal])}

    def package(ident, changes):
        return Package(id=ident, source_basis=BASIS,
            changes=[dict(id=ident, title='Doložené opatření', source_basis=BASIS,
                path=path, value=value) for path, value in changes],
            measures=[dict(id=ident, description='Doložené opatření', technical_feasibility_basis=BASIS)],
            indoor_environment_and_cost_effectiveness_basis=BASIS)

    baseline = package('envelope', [('constructions.wall.u_w_m2k', .2)])
    changed_profile = new_profile.model_dump(mode='json')
    updated = package('hp', [('heating.seasonal_heat_pump', changed_profile),
        ('seasonal_heat_pump_evidence.heating_profile', changed_profile)])
    preview = dict(source_intake_complete=True, source_document_sha256=provider.digest(document),
        preview_sha256='current-test-preview', baseline=dict(full_package=baseline.model_dump(mode='json'),
            excluded_alternative_measure_ids=[]))
    monkeypatch.setattr(store, 'get', lambda _: document)
    monkeypatch.setattr(intake, 'preview', lambda *_: preview)
    monkeypatch.setattr(intake, '_ref', lambda *_: (updated.model_dump(mode='json'), {}))
    workflow = penb_workflow.report(document)
    monkeypatch.setattr(penb_workflow, 'report', lambda _: workflow)
    original_workflow = solar_main.workflow
    def source_workflow(doc, report):
        current = original_workflow(doc, report)
        current['calculation'].update(ready_for_working_preview=True, configuration=c.model_dump(mode='json'))
        return current
    monkeypatch.setattr(solar_main, 'workflow', source_workflow)
    monkeypatch.setattr(provider, '_compile', lambda *_: {})
    monkeypatch.setattr(provider, '_reference_inputs', lambda *_: {})
    prepared = provider.prepare(document.id, document.revision, 'study', proposal['id'])
    assert prepared['binding']['installed_solar_sha256'] == provider.digest(system)
    for side in ('before', 'after'):
        assert prepared[side]['solar_installed'] == system
        assert prepared[side]['compiled']['pipeline_solar_thermal'] == system.model_dump(mode='json')
        assert prepared[side]['configuration'].hot_water == c.hot_water
    assert prepared['after']['configuration'].heating.seasonal_heat_pump == new_profile
    updated = package('hp', [('hot_water.storage_l', 200.)])
    with pytest.raises(ValueError, match='keep the DHW equipment unchanged'):
        provider.prepare(document.id, document.revision, 'study', proposal['id'])


@pytest.mark.parametrize('role,carrier', [('actual', 'electricity'), ('actual', 'ambient'), ('reference', 'gas')])
def test_monthly_carrier_data_cannot_differ_from_current_hourly_method(case, role, carrier):
    c, e, cases = case
    cases[role]['systems']['monthly'][3]['carrier_end_uses_kwh'][carrier]['heating'] += .2
    r = proof.review(c, cases, e)
    row = r['actual'] if role == 'actual' else r['references']['classification']
    assert row['status'] == 'method_evidence_missing'


def test_annual_primary_export_cannot_differ_from_verified_hourly_rows(case):
    c, e, cases = case
    cases['actual']['systems']['annual_nonrenewable_primary_kwh'] += .3
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


def test_reference_oracle_does_not_call_production_reference_input(case, monkeypatch):
    from backend import penb_seasonal_gas
    c, e, cases = case
    def broken(*args, **kwargs):
        raise AssertionError('Independent oracle must not read production reference constructor')
    monkeypatch.setattr(penb_seasonal_gas, 'reference_input', broken)
    assert proof.review(c, cases, e)['combined']['status'] == 'verified_component_for_declared_scope'


def test_wrong_reference_pump_constructor_is_detected_even_if_its_audit_agrees(case, monkeypatch):
    from backend import penb_seasonal_gas
    c, e, cases = case
    original = penb_seasonal_gas.reference_input
    def wrong(cfg, purpose):
        a, binding = original(cfg, purpose)
        a.pump_rated_power_w *= .54
        binding['reference_pump_operating_mean_w'] = a.pump_rated_power_w
        return a, binding
    monkeypatch.setattr(penb_seasonal_gas, 'reference_input', wrong)
    row = cases['reference']
    row['systems'] = penb_systems.calculate(row['thermal'], row['services'], c,
        reference=True, reference_purpose='classification')
    r = proof.review(c, cases, e)
    assert r['references']['classification']['status'] == 'method_evidence_missing'
    assert r['actual']['status'] == 'verified_component_for_declared_scope'


def test_wrong_production_factor_multiplication_is_detected(case, monkeypatch):
    from backend.penb_heat_pump_seasonal import SeasonalFactor
    c, e, cases = case
    original = SeasonalFactor.factor
    def wrong(self):
        return original(self)*1.1
    monkeypatch.setattr(SeasonalFactor, 'factor', wrong)
    row = cases['actual']
    row['systems'] = penb_systems.calculate(row['thermal'], row['services'], c)
    assert proof.review(c, cases, e)['actual']['status'] == 'method_evidence_missing'


@pytest.mark.parametrize('pv_mode', ['self_use', 'public_grid_export', 'battery'])
def test_fresh_pv_review_composes_seasonal_heat_pump_and_independent_solar_dhw(case, pv_mode):
    import hashlib
    import math

    from backend import penb_project_adapter as adapter, penb_pv_accounting, penb_pv_export_project
    from backend import penb_solar_thermal_main as solar_main, penb_solar_thermal_services
    from backend.penb_assessment_calc import reference_plan
    from backend.penb_reference_calculation import build_references
    from test_penb_pv15316_integration import selected_pv
    from test_penb_solar_acceptance import _context
    from test_penb_solar_thermal_hourly import spec

    source, _, _ = case
    doc, configuration, _, _ = _context()
    configuration.heating = source.heating
    configuration.hot_water = source.hot_water
    configuration.shared_heating_dhw_supply = None
    configuration.shared_constant_gas_evidence = None
    configuration.document_data = None
    configuration.reference_heating_evidence = source.reference_heating_evidence
    pv = selected_pv()
    pv.azimuth_deg = configuration.pv.azimuth_deg
    pv.tilt_deg = configuration.pv.tilt_deg
    public_grid_export = pv_mode == 'public_grid_export'
    if public_grid_export:
        from test_penb_pv_export_project import evidence as export_evidence
        pv.grid_export_evidence = export_evidence()
    else:
        pv.accounting_evidence = penb_pv_accounting.AccountingEvidence(method=penb_pv_accounting.METHOD,
            source_basis=BASIS, production_location='on_assessed_building', producer_allocation='only_assessed_building')
    if pv_mode == 'battery':
        from test_penb_battery_book import spec as battery_spec
        pv.battery_subsystem = battery_spec()
    configuration.pv = pv
    configuration = Assessment.model_validate(configuration.model_dump(mode='json'))
    evidence = evidence_for(configuration)
    compiled = adapter.compile_project(doc, configuration)
    plan = reference_plan(compiled, configuration)
    references = build_references(compiled, configuration, requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'], selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)
    solar = spec(serve_heating=False, hot_water_c=configuration.hot_water.hot_c, cold_water_c=configuration.hot_water.cold_c)
    cases = {}
    for role, physical, purpose in [('actual', compiled['actual'], None),
            ('reference', references['classification']['case'], 'classification'),
            ('reference_requirement', references['requirement']['case'], 'requirement')]:
        thermal = dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(), hours_calculated=8760,
            warmup_hours=744, hourly=[dict(zones={z.id: dict(power_w=1000.) for z in physical.zones}) for _ in range(8760)])
        services = compiled['services']
        if purpose is None:
            systems = penb_solar_thermal_services.calculate(thermal, services, configuration,
                solar_context=solar_main.context(configuration, solar))
        else:
            systems = penb_systems.calculate(thermal, services, configuration, reference=True, reference_purpose=purpose)
        cases[role] = dict(physical_input=physical, thermal=thermal, services=services, systems=systems)
    if pv_mode == 'battery':
        from backend import penb_battery_project
        compiled['pipeline_solar_thermal'] = solar.model_dump(mode='json')
        receipt = penb_battery_project.evaluate(configuration, compiled, system_cases=cases)
    elif public_grid_export:
        receipt = penb_pv_export_project.evaluate(configuration, compiled, system_cases=cases)
    else:
        receipt = penb_pv_accounting.evaluate(configuration, compiled, cases)
    assert receipt['status'] == 'verified_component_for_declared_scope', receipt['reasons']
    assert proof.review(configuration, cases, evidence, solar_system=solar)['actual']['status'] == 'method_evidence_missing'
    result = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
    assert result['combined']['status'] == 'verified_component_for_declared_scope', result['actual']
    assert result['actual']['independent_pv_scope_sha256'] == receipt['accepted_scope_sha256']
    assert result['actual']['independent_dhw_solar']['delivered_kwh'] > 0
    assert cases['actual']['systems']['carrier_end_uses_kwh']['onsite_solar']['heating'] > 0
    assert not result['can_issue']
    actual = cases['actual']['systems']
    if public_grid_export:
        expected_credit = 2.1 * math.fsum(hour['export_kwh'] for hour in actual['hourly'])
        assert expected_credit > 0
        assert result['actual']['independent_pv_public_grid_export_credit_kwh'] == pytest.approx(expected_credit)
        assert actual['annual_nonrenewable_primary_kwh'] == pytest.approx(
            actual['annual_primary_before_export_kwh'] - expected_credit)
        assert cases['reference']['systems'].get('export_credit_kwh', 0) == 0
        exported = actual['photovoltaic_grid_export']['calculation']['series']['grid_export_benefit_kwh']
        original_credit = exported[20]
        exported[20] += 0.05
        changed_credit = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
        assert changed_credit['actual']['status'] == 'method_evidence_missing'
        assert 'Zápočet přetoku' in changed_credit['actual']['reason']
        exported[20] = original_credit
        actual['hourly'][20]['export_kwh'] += 0.05
        changed_flow = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
        assert changed_flow['actual']['status'] == 'method_evidence_missing'
        assert 'physical public PV export' in changed_flow['actual']['reason']
        actual['hourly'][20]['export_kwh'] -= 0.05
    if pv_mode == 'battery':
        losses = result['actual']['independent_pv_battery_losses_kwh_by_service']
        battery = actual['photovoltaic_battery_subsystem']['calculation']
        assert losses['heating'] > 0 and losses['dhw'] > 0
        for use in ('heating', 'dhw'):
            assert losses[use] == pytest.approx(battery['annual_battery_loss_by_slot_kwh'][use])
            assert actual['end_uses'][use] == pytest.approx(battery['terminal_annual']['end_uses_kwh'][use] + losses[use])
        assert 'photovoltaic_battery_subsystem' not in cases['reference']['systems']
        original = actual['carrier_end_uses_kwh']['onsite_solar']['dhw']
        actual['carrier_end_uses_kwh']['onsite_solar']['dhw'] -= losses['dhw']
        tampered = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
        assert tampered['actual']['status'] == 'method_evidence_missing'
        assert 'dhw PV electricity' in tampered['actual']['reason']
        actual['carrier_end_uses_kwh']['onsite_solar']['dhw'] = original
        thermal_zone = next(iter(cases['actual']['thermal']['hourly'][20]['zones'].values()))
        thermal_zone['power_w'] += 50
        tampered = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
        assert tampered['actual']['status'] == 'method_evidence_missing'
        assert 'pre-battery heating' in tampered['actual']['reason']
        thermal_zone['power_w'] -= 50
        battery['battery_loss_by_slot_kwh']['dhw'][20] += 0.05
        tampered = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
        assert tampered['actual']['status'] == 'method_evidence_missing'
        assert 'Bateriový výsledek' in tampered['actual']['reason']
        return
    actual['photovoltaic_accounting']['input']['epb_electricity_kwh']['dhw'][20] += 0.05
    altered = proof.review(configuration, cases, evidence, solar_system=solar, pv_review=receipt)
    assert altered['actual']['status'] == 'method_evidence_missing'
    assert 'odlišné skutečné hodinové vstupy' in altered['actual']['reason']
