"""Independent authored controls for the PV carrier/service accounting boundary.

The fixtures originate in explicit hypothetical hourly flows, not results
from the implementation or a vendor. Arithmetic acceptance does not prove
that selecting no export benefit is legally admissible for every Czech PENB.
National source/policy acceptance is reviewed separately and must stay bound.
No annual thermal solver may be invoked by these accounting tests.
"""
import copy
import importlib
import math

import numpy as np
import pytest

BASIS = dict(title='Independent hypothetical PV flow control', edition='2026-10-27',
             sha256='2' * 64, locator='acceptance001/authored four-hour flow oracle')


@pytest.fixture
def engine():
    return importlib.import_module('backend.penb_pv_accounting')


@pytest.fixture(autouse=True)
def no_annual_thermal_solves(monkeypatch):
    from backend import epb_building, epb_research, penb_hourly
    def forbidden(*args, **kwargs):
        raise AssertionError('PV accounting acceptance must not invoke annual thermal solvers')
    for module in [epb_building, epb_research, penb_hourly]:
        monkeypatch.setattr(module, 'calculate', forbidden)


def payload():
    return dict(method='CZ264-2024-hourly-PV-no-export-benefit', source_basis=copy.deepcopy(BASIS),
        epb_electricity_kwh=dict(heating=[2., 0., 1., 0.], dhw=[0., 1., 1., 0.], lighting=[1., 1., 0., 0.]),
        non_epb_electricity_kwh=[1., 2., 1., 1.], pv_net_production_kwh=[1., 3., 5., 2.],
        other_carriers_kwh=dict(gas=dict(heating=[3., 2., 0., 0.], dhw=[0., 0., 2., 0.]),
                                ambient=dict(heating=[1., 1., 0., 0.])))


def result(engine, data):
    return engine.calculate(engine.Request.model_validate(data))


def assert_series(r, key, target):
    np.testing.assert_allclose(r['series'][key], target, rtol=0, atol=1e-12)


def test_authored_hourly_pv_partition_obeys_epb_priority_then_other_then_export(engine):
    r = result(engine, payload())
    assert_series(r, 'pv_epb_kwh', [1., 2., 2., 0.])
    assert_series(r, 'pv_non_epb_kwh', [0., 1., 1., 1.])
    assert_series(r, 'grid_export_kwh', [0., 0., 2., 1.])
    assert_series(r, 'grid_epb_kwh', [2., 0., 0., 0.])
    assert_series(r, 'grid_non_epb_kwh', [1., 1., 0., 0.])
    assert r['period_totals']['pv_epb_kwh'] == pytest.approx(5.)
    assert r['period_totals']['pv_non_epb_kwh'] == pytest.approx(3.)
    assert r['period_totals']['grid_export_kwh'] == pytest.approx(3.)
    assert r['period_totals']['grid_epb_kwh'] == pytest.approx(2.)


def test_authored_carrier_versus_service_allocation_uses_same_hour_service_shares(engine):
    r = result(engine, payload())
    for use, target in dict(heating=[2./3., 0., 1., 0.], dhw=[0., 1., 1., 0.], lighting=[1./3., 1., 0., 0.]).items():
        np.testing.assert_allclose(r['service_pv_kwh'][use], target, rtol=0, atol=1e-12)
    for use, target in dict(heating=[4./3., 0., 0., 0.], dhw=[0., 0., 0., 0.], lighting=[2./3., 0., 0., 0.]).items():
        np.testing.assert_allclose(r['service_grid_kwh'][use], target, rtol=0, atol=1e-12)
    assert math.fsum(r['service_pv_kwh']['dhw']) == pytest.approx(2.)
    assert math.fsum(r['service_pv_kwh']['heating']) == pytest.approx(5./3.)
    assert math.fsum(r['service_grid_kwh']['heating']) == pytest.approx(4./3.)


def test_physical_pv_energy_replaces_grid_in_delivered_index_instead_of_subtracting_total_load(engine):
    data = payload(); r = result(engine, data)
    # EPB electric7 + gas7 + ambient2 =16; PV cannot make this index11.
    assert_series(r, 'delivered_kwh', [7., 5., 4., 0.])
    assert r['period_totals']['delivered_kwh'] == pytest.approx(16.)
    assert_series(r, 'nonrenewable_primary_kwh', [7.2, 2., 2., 0.])
    assert r['period_totals']['nonrenewable_primary_kwh'] == pytest.approx(11.2)
    # Changing only PV availability changes carrier mix/primary, never the gross EPB index.
    data['pv_net_production_kwh'] = [0.] * 4
    without = result(engine, data)
    assert without['period_totals']['delivered_kwh'] == pytest.approx(16.)
    assert without['period_totals']['nonrenewable_primary_kwh'] == pytest.approx(21.7)


def test_non_epb_consumption_is_not_a_penb_service_and_never_steals_same_hour_epb_pv(engine):
    data = payload(); data['non_epb_electricity_kwh'] = [100., 100., 100., 100.]
    r = result(engine, data)
    assert_series(r, 'pv_epb_kwh', [1., 2., 2., 0.])
    assert_series(r, 'grid_epb_kwh', [2., 0., 0., 0.])
    assert r['period_totals']['delivered_kwh'] == pytest.approx(16.)
    assert r['period_totals']['nonrenewable_primary_kwh'] == pytest.approx(11.2)
    assert set(r['service_pv_kwh']) == set(data['epb_electricity_kwh'])


def test_annual_netting_cannot_match_import_in_dark_hour_to_later_export(engine):
    data = payload(); data.update(epb_electricity_kwh=dict(lighting=[1., 0.]),
        non_epb_electricity_kwh=[0., 0.], pv_net_production_kwh=[0., 1.], other_carriers_kwh={})
    r = result(engine, data)
    assert_series(r, 'pv_epb_kwh', [0., 0.])
    assert_series(r, 'grid_export_kwh', [0., 1.])
    assert r['period_totals']['grid_epb_kwh'] == pytest.approx(1.)
    assert r['period_totals']['delivered_kwh'] == pytest.approx(1.)
    assert r['period_totals']['nonrenewable_primary_kwh'] == pytest.approx(2.1)


def test_same_hour_full_pv_cover_does_not_invent_negative_grid_remainder(engine):
    data = payload(); data.update(epb_electricity_kwh=dict(heating=[.1], lighting=[.2]),
        non_epb_electricity_kwh=[0.], pv_net_production_kwh=[.4], other_carriers_kwh={})
    r = result(engine, data)
    assert_series(r, 'grid_epb_kwh', [0.])
    assert r['service_grid_kwh']['heating'] == [0.]
    assert r['service_grid_kwh']['lighting'] == [0.]
    assert r['period_totals']['nonrenewable_primary_kwh'] == 0.
    assert r['period_totals']['delivered_kwh'] == pytest.approx(.3)


def test_zero_epb_demand_allows_other_use_and_export_without_dividing_by_zero(engine):
    data = payload(); data.update(epb_electricity_kwh=dict(heating=[0., 0.]),
        non_epb_electricity_kwh=[2., 0.], pv_net_production_kwh=[3., 1.], other_carriers_kwh={})
    r = result(engine, data)
    assert_series(r, 'pv_non_epb_kwh', [2., 0.])
    assert_series(r, 'grid_export_kwh', [1., 1.])
    assert_series(r, 'delivered_kwh', [0., 0.])
    assert_series(r, 'nonrenewable_primary_kwh', [0., 0.])
    assert r['service_pv_kwh']['heating'] == [0., 0.]


def test_no_export_benefit_cannot_make_primary_negative_with_large_surplus(engine):
    data = payload(); data.update(epb_electricity_kwh=dict(lighting=[1.]),
        non_epb_electricity_kwh=[0.], pv_net_production_kwh=[1000.], other_carriers_kwh={})
    r = result(engine, data)
    assert r['period_totals']['grid_export_kwh'] == 999.
    assert r['period_totals']['nonrenewable_primary_kwh'] == 0.
    assert r['period_totals']['delivered_kwh'] == 1.


def test_gas_and_environmental_heat_are_not_displaced_by_unrelated_pv_production(engine):
    r = result(engine, payload())
    assert r['period_totals']['delivered_kwh'] == pytest.approx(16.)
    # At interval3 gas TV2 persists despite PV5 exceeding electric EPB2.
    assert_series(r, 'nonrenewable_primary_kwh', [7.2, 2., 2., 0.])


def test_service_order_does_not_change_physical_carrier_or_primary_totals(engine):
    data = payload(); a = result(engine, data)
    data['epb_electricity_kwh'] = dict(reversed(list(data['epb_electricity_kwh'].items())))
    data['other_carriers_kwh'] = dict(reversed(list(data['other_carriers_kwh'].items())))
    b = result(engine, data)
    for key in a['series']:
        np.testing.assert_allclose(a['series'][key], b['series'][key], rtol=0, atol=1e-12)


def test_splitting_a_service_preserves_physical_generation_and_annual_primary(engine):
    data = payload(); a = result(engine, data)
    data['epb_electricity_kwh']['cooling'] = [v * .25 for v in data['epb_electricity_kwh']['lighting']]
    data['epb_electricity_kwh']['lighting'] = [v * .75 for v in data['epb_electricity_kwh']['lighting']]
    b = result(engine, data)
    for key in a['period_totals']:
        assert b['period_totals'][key] == pytest.approx(a['period_totals'][key], abs=1e-12)


def test_full_year_sparse_oracle_preserves_monthly_nonleap_clock_and_energy(engine):
    data = payload()
    def year(a):
        values = [0.] * 8760
        for idx, v in zip([0, 1, 744, 745], a): values[idx] = v
        return values
    data['epb_electricity_kwh'] = {k: year(v) for k, v in data['epb_electricity_kwh'].items()}
    data['pv_net_production_kwh'] = year(data['pv_net_production_kwh'])
    data['non_epb_electricity_kwh'] = year(data['non_epb_electricity_kwh'])
    data['other_carriers_kwh'] = {k: {u: year(v) for u, v in uses.items()} for k, uses in data['other_carriers_kwh'].items()}
    r = result(engine, data)
    assert r['period_totals']['delivered_kwh'] == pytest.approx(16.)
    assert r['period_totals']['nonrenewable_primary_kwh'] == pytest.approx(11.2)
    assert r['annual'] == r['period_totals']
    assert len(r['monthly']) == 12
    for key, target in [('delivered_kwh', [12., 4.]), ('nonrenewable_primary_kwh', [9.2, 2.]),
                        ('pv_epb_kwh', [3., 2.]), ('pv_non_epb_kwh', [1., 2.]), ('grid_export_kwh', [0., 3.])]:
        values = r['series'][key]
        assert math.fsum(values[:744]) == pytest.approx(target[0], abs=1e-12)
        assert math.fsum(values[744:1416]) == pytest.approx(target[1], abs=1e-12)
        assert math.fsum(values[1416:]) == 0.
        assert r['monthly'][0]['month'] == 1
        assert r['monthly'][1]['month'] == 2
        assert r['monthly'][0][key] == pytest.approx(target[0], abs=1e-12)
        assert r['monthly'][1][key] == pytest.approx(target[1], abs=1e-12)
        assert all(month[key] == 0. for month in r['monthly'][2:])


@pytest.mark.parametrize('field', ['pv_net_production_kwh', 'non_epb_electricity_kwh'])
@pytest.mark.parametrize('bad', [-1e-16, -1., math.nan, math.inf, -math.inf, True, '1'])
def test_bad_hourly_energy_is_rejected_without_clamping_or_coercion(engine, field, bad):
    data = payload(); data[field][0] = bad
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('bad', [-1e-16, math.nan, math.inf, True, '2'])
def test_bad_epb_service_energy_is_rejected(engine, bad):
    data = payload(); data['epb_electricity_kwh']['heating'][0] = bad
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('bad', [-1e-16, math.nan, math.inf, True, '3'])
def test_bad_other_carrier_service_energy_is_rejected(engine, bad):
    data = payload(); data['other_carriers_kwh']['gas']['heating'][0] = bad
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('field', ['pv_net_production_kwh', 'non_epb_electricity_kwh'])
@pytest.mark.parametrize('series', [[], [1.], [1.] * 5, [1.] * 8761])
def test_mismatched_or_empty_energy_clocks_are_rejected(engine, field, series):
    data = payload(); data[field] = series
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('carrier', ['electricity', 'onsite_solar', 'unknown', 'pv'])
def test_other_carriers_cannot_duplicate_electricity_solar_or_invent_factors(engine, carrier):
    data = payload(); data['other_carriers_kwh'][carrier] = dict(heating=[1.] * 4)
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('service', ['non_epb', 'gas', 'unknown', 'total'])
def test_non_epb_or_carrier_names_cannot_masquerade_as_an_epb_service(engine, service):
    data = payload(); data['epb_electricity_kwh'][service] = [1.] * 4
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('service', ['non_epb', 'total'])
def test_other_carrier_rows_still_require_named_epb_services(engine, service):
    data = payload(); data['other_carriers_kwh']['gas'][service] = [1.] * 4
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('choice', [dict(k_exp=1.), dict(export_credit=True), dict(grid_factor=1.),
                                    dict(production_factor=2.), dict(battery_kwh=1.)])
def test_unbound_weighting_export_or_storage_choices_are_not_silently_accepted(engine, choice):
    data = payload(); data.update(choice)
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('field', ['source_basis', 'method'])
def test_no_unsourced_or_implicit_method_selection(engine, field):
    data = payload(); data.pop(field)
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


def test_source_and_input_payloads_are_preserved_not_modified_for_a_target_result(engine):
    data = payload(); original = copy.deepcopy(data)
    request = engine.Request.model_validate(data); before = request.model_dump(mode='json')
    result(engine, data)
    assert data == original
    assert request.model_dump(mode='json') == before
    assert request.source_basis.model_dump(mode='json') == BASIS


def test_short_hourly_window_is_not_mislabeled_as_annual_or_monthly(engine):
    r = result(engine, payload())
    assert r['annual'] is None
    assert r['monthly'] is None
    assert r['period_totals']['delivered_kwh'] == pytest.approx(16.)


@pytest.mark.parametrize('target,bad', [('pv_net_production_kwh', True),
    ('pv_net_production_kwh', -1e-16), ('non_epb_electricity_kwh', math.nan),
    ('non_epb_electricity_kwh', '1')])
def test_internal_typed_model_mutation_is_revalidated_without_json_laundering(engine, target, bad):
    req = engine.Request.model_validate(payload())
    getattr(req, target)[0] = bad
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        engine.calculate(req)


def test_internal_typed_service_mutation_cannot_introduce_negative_energy(engine):
    req = engine.Request.model_validate(payload())
    req.epb_electricity_kwh['heating'][0] = -1e-16
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        engine.calculate(req)


def test_calculation_report_does_not_self_certify_national_export_policy(engine):
    r = result(engine, payload())
    assert r['calculation_is_not_legal_policy_acceptance'] is True
    assert r['whole_PENB_accepted'] is False
    assert r['can_issue'] is False
    assert r['primary_export_benefit_applied'] is False
    assert r['source_basis'] == BASIS
    assert r['assessment_export_is_not_automatically_grid_export'] is True
    assert r['non_EPB_grid_flows_are_modelled_not_metered'] is True


def test_changed_source_basis_is_visible_and_cannot_reuse_a_previous_source_identity(engine):
    data = payload(); old = result(engine, data)
    data['source_basis']['sha256'] = '3' * 64
    new = result(engine, data)
    assert old['source_basis']['sha256'] == '2' * 64
    assert new['source_basis']['sha256'] == '3' * 64
    # Same hypothetical numeric operands retain the same physics; source change is separate.
    assert old['period_totals'] == new['period_totals']


@pytest.mark.parametrize('carrier', ['epb', 'gas', 'ambient'])
def test_auxiliary_diagnostic_cannot_duplicate_energy_already_in_served_purpose(engine, carrier):
    data = payload()
    if carrier == 'epb': data['epb_electricity_kwh']['auxiliary'] = [1.] * 4
    else: data['other_carriers_kwh'][carrier]['auxiliary'] = [1.] * 4
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


def test_other_carrier_name_without_service_rows_is_not_a_documented_zero(engine):
    data = payload(); data['other_carriers_kwh']['gas'] = {}
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.mark.parametrize('field', ['source_basis', 'method', 'production_location', 'producer_allocation'])
def test_perimeter_evidence_requires_explicit_source_bound_property_facts(engine, field):
    evidence = dict(method='CZ264-2024-hourly-PV-no-export-benefit', source_basis=BASIS,
                    production_location='on_assessed_building', producer_allocation='only_assessed_building')
    evidence.pop(field)
    with pytest.raises((ValueError, TypeError)):
        engine.AccountingEvidence.model_validate(evidence)


@pytest.mark.parametrize('change', [dict(production_location='offsite_campus'),
    dict(producer_allocation='shared_with_other_buildings'), dict(approved=True),
    dict(can_issue=True), dict(legal_policy_accepted=True), dict(k_exp=0.)])
def test_source_perimeter_facts_cannot_be_replaced_by_approval_flags_or_unsupported_sharing(engine, change):
    evidence = dict(method='CZ264-2024-hourly-PV-no-export-benefit', source_basis=BASIS,
                    production_location='on_assessed_building', producer_allocation='only_assessed_building')
    evidence.update(change)
    with pytest.raises((ValueError, TypeError)):
        engine.AccountingEvidence.model_validate(evidence)


@pytest.mark.parametrize('kind', ['production_sum', 'electrical_service_sum', 'primary_product'])
def test_overflow_cannot_pass_as_finite_physical_or_primary_balance(engine, kind):
    data = payload()
    if kind == 'production_sum': data['pv_net_production_kwh'] = [1e308] * 4
    elif kind == 'electrical_service_sum':
        data['epb_electricity_kwh'] = dict(heating=[1e308] * 4, lighting=[1e308] * 4)
    else:
        data['epb_electricity_kwh'] = dict(heating=[1e308] * 4)
        data['pv_net_production_kwh'] = [0.] * 4
    with pytest.raises((ValueError, TypeError, ArithmeticError)):
        result(engine, data)


@pytest.fixture
def current_bound_accounting_context():
    # Independently scored mutations below use a real compiled source fixture
    # and actual systems arithmetic over explicitly prescribed thermal demand.
    # No PDE is run and this does not validate those hypothetical heat needs.
    from test_penb_pv_accounting_disclosure import bound_operator_context
    return copy.deepcopy(bound_operator_context())


def test_fresh_actual_and_reference_roles_keep_upstream_and_product_acceptance_separate(engine, current_bound_accounting_context):
    cfg, compiled, cases = current_bound_accounting_context
    r = engine.evaluate(cfg, compiled, cases)
    assert r['operator_verified'] and r['results_checked'], r['reasons']
    assert r['PV_plane_verified'] and r['production_verified'] and r['non_EPB_profile_verified']
    assert r['required_reference_purposes'] == ['classification', 'requirement']
    assert set(r['observations_by_role']) == {'actual', 'reference', 'reference_requirement'}
    assert r['observations_by_role']['actual']['upstream_service_methods_accepted'] is False
    for role in ['reference', 'reference_requirement']:
        ref = r['observations_by_role'][role]
        assert ref['actual_PV_evidence_inherited'] is False
        assert ref['PV_generation_kwh'] == ref['PV_self_consumption_kwh'] == ref['export_kwh'] == 0.
        assert ref['full_reference_hourly_carrier_matrix_verified_by_this_component'] is False
    assert r['whole_PENB_accepted'] is False and r['can_issue'] is False
    if r['national_policy_review']['verified']:
        assert r['status'] == 'verified_component_for_declared_scope'
        assert r['accepted_scope_sha256'] and not r['reasons']
    else:
        assert r['status'] == 'method_evidence_missing'
        assert r['accepted_scope_sha256'] is None


@pytest.mark.parametrize('role', ['actual', 'reference', 'reference_requirement'])
@pytest.mark.parametrize('attack', ['changed_factor', 'missing_factor'])
def test_pdf_weight_factor_metadata_cannot_disagree_with_current_carrier_matrix(engine, current_bound_accounting_context, role, attack):
    cfg, compiled, cases = current_bound_accounting_context
    factors = cases[role]['systems']['carrier_factors']
    if attack == 'changed_factor': factors['electricity'] = 1.9
    else: factors.pop('electricity')
    r = engine.evaluate(cfg, compiled, cases)
    assert not r['results_checked'] and r['accepted_scope_sha256'] is None
    assert any(reason['code'] != 'unverified_national_PV_policy' for reason in r['reasons'])
    assert r['can_issue'] is False


@pytest.mark.parametrize('attack', [
    'extra_factor', 'physical_month_float', 'thermal_identity', 'thermal_count_bool',
    'hour_identity_float', 'month_identity_float', 'perimeter_source_hash',
    'production_plane_hash', 'PV_plane_sum_preserving_change', 'non_EPB_sum_preserving_change',
    'recorded_profile_source', 'hidden_initial_battery', 'reference_total_generation',
    'reference_solar_carrier', 'service_allocation_same_electricity_total',
])
def test_fresh_source_result_checks_reject_coherent_or_cached_tampering(engine, current_bound_accounting_context, attack):
    cfg, compiled, cases = current_bound_accounting_context
    systems = cases['actual']['systems']
    # A claimed prior approval must never short-circuit fresh checks.
    systems['accepted'] = True
    systems['accepted_scope_sha256'] = 'f' * 64
    systems['can_issue'] = True
    if attack == 'extra_factor': systems['carrier_factors']['unknown'] = 1.
    elif attack == 'physical_month_float': cases['actual']['physical_input'].zones[0].hours[0].month = 12.
    elif attack == 'thermal_identity': cases['actual']['thermal']['input_sha256'] = 'f' * 64
    elif attack == 'thermal_count_bool': cases['actual']['thermal']['hours_calculated'] = True
    elif attack == 'hour_identity_float': systems['hourly'][0]['hour_of_year'] = 1.
    elif attack == 'month_identity_float': systems['monthly'][0]['month'] = 1.
    elif attack == 'perimeter_source_hash': systems['photovoltaic_accounting']['source_evidence']['source_basis']['sha256'] = 'f' * 64
    elif attack == 'production_plane_hash': systems['storage']['photovoltaic_production_audit']['solar_input_sha256'] = 'f' * 64
    elif attack == 'PV_plane_sum_preserving_change':
        v = compiled['services']['pv_irradiation_w_m2']
        lo, hi = min(range(len(v)), key=v.__getitem__), max(range(len(v)), key=v.__getitem__)
        assert v[hi] > v[lo]
        v[lo], v[hi] = v[hi], v[lo]
    elif attack == 'non_EPB_sum_preserving_change':
        v = compiled['services']['other_electricity_kwh']
        donor = max(range(len(v)), key=v.__getitem__); receiver = (donor + 1) % len(v)
        delta = v[donor] / 2.
        assert delta > 0.
        v[donor] -= delta; v[receiver] += delta
    elif attack == 'recorded_profile_source':
        zone = next(iter(compiled['services']['zones'].values()))
        zone['source'] = dict(title='forged profile source')
    elif attack == 'hidden_initial_battery': systems['storage']['initial_battery_kwh'] = .1
    elif attack == 'reference_total_generation': cases['reference']['systems']['storage']['totals']['pv_kwh'] = 1.
    elif attack == 'reference_solar_carrier': cases['reference']['systems']['carrier_end_uses_kwh']['onsite_solar']['heating'] = 1.
    elif attack == 'service_allocation_same_electricity_total':
        uses = systems['photovoltaic_accounting']['input']['epb_electricity_kwh']
        donor = next((u, i) for u, v in uses.items() for i, q in enumerate(v) if q > 0.)
        use, i = donor; other = 'humidity' if use != 'humidity' else 'lighting'; delta = uses[use][i] / 2.
        uses[use][i] -= delta; uses[other][i] += delta
    r = engine.evaluate(cfg, compiled, cases)
    assert r['accepted_scope_sha256'] is None and r['results_checked'] is False
    assert any(reason['code'] != 'unverified_national_PV_policy' for reason in r['reasons']), (attack, r)
    assert r['can_issue'] is False and r['whole_PENB_accepted'] is False


def test_http_pv_accounting_primitive_and_schema_keep_period_and_scope_truthful(engine):
    from fastapi.testclient import TestClient
    from backend.app import app
    client = TestClient(app, base_url='http://127.0.0.1')
    response = client.post('/api/penb/accounting/photovoltaic', json=payload())
    assert response.status_code == 200
    r = response.json()
    assert r['period_totals']['delivered_kwh'] == pytest.approx(16.)
    assert r['period_totals']['nonrenewable_primary_kwh'] == pytest.approx(11.2)
    assert r['annual'] is None and r['monthly'] is None
    assert r['calculation_is_not_legal_policy_acceptance'] and not r['can_issue']
    bad = payload(); bad['pv_net_production_kwh'][0] = True
    assert client.post('/api/penb/accounting/photovoltaic', json=bad).status_code == 422
    bad = payload(); bad['approved'] = True
    assert client.post('/api/penb/accounting/photovoltaic', json=bad).status_code == 422
    for url in ['/api/penb/schema', '/api/penb/assessment-schema']:
        response = client.get(url); assert response.status_code == 200
        contract = response.json()['photovoltaic_accounting']
        assert contract['api_path'] == '/api/penb/accounting/photovoltaic'
        assert contract['building_configuration_field'] == 'pv.accounting_evidence'
        assert contract['result_path'] == 'verification_scope.photovoltaic_accounting_acceptance'
        assert contract['actual_operands_path'] == 'cases.actual.systems.photovoltaic_accounting'
        assert contract['national_k_exp_default_claimed'] is False
        assert contract['fresh_source_and_result_checks_required'] is True
        assert contract['can_issue'] is False
