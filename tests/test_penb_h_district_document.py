import pytest

from backend import penb_h_study_document as hdoc
from backend.penb_alternative_models import Study
from test_penb_alternative_cashflow import basis, candidate, ref


def test_selected_district_binds_main_cases_but_never_uses_replacement_as_baseline():
    before, after, replacement = (dict(thermal=i) for i in (1, 2, 3))
    owned = dict(preview={'common_candidate_id': 'district'},
        study_result={'candidate_cases': {'district': {'cases_by_side': {
            role: {'cases': {'actual': case}}
            for role, case in zip(('before', 'after', 'replacement'), (before, after, replacement))
        }}}},
        selection={'package': {'included_alternative_ids': ['district']}})
    cases = {'before_alternatives': before, 'recommended_package': after}
    common, links = hdoc._common_binding({'cases': cases}, owned)
    assert common['baseline_case_key'] == 'before_alternatives'
    assert links['recommended_package']['candidate_id'] == 'district'
    assert links['recommended_package']['side'] == 'after'
    cases['before_alternatives'] = replacement
    with pytest.raises(ValueError, match='post-K1-3 baseline'):
        hdoc._common_binding({'cases': cases}, owned)


def test_h_rows_take_all_fresh_results_and_keep_explicit_exclusions_separate():
    district, pv = (candidate(family) for family in ('district_heat', 'renewables'))
    district['id'], pv['id'] = 'district', 'pv'
    finding = 'Installation of cogeneration is physically unavailable at this site.'
    excluded = dict(id='chp', family='cogeneration', source_basis=basis(),
        technical=dict(declaration='source_excluded', finding=finding, source_refs=[ref()]))
    study = Study.model_validate(dict(id='study', source_basis=basis(),
        post_steps_1_3_package_id='baseline', candidates=[district, pv, excluded]))
    evidence = dict(kind='penb_provided_technical_impossibility_v1', study_id='study',
        candidate_id='chp', family='cogeneration', scope='whole_building_after_steps_1_3',
        baseline_package_sha256='a' * 64, conclusion='installation_or_connection_not_feasible',
        limitation_kind='physical_installation_constraint', finding=finding, provided_assessor='Tester',
        source_basis=basis(), constraint_source_refs=[ref()])
    current = dict(feasible_candidate_ids=['district', 'pv'], provided_assessments={'cogeneration': evidence})
    fresh = {ident: {'comparison': {'derived_assessment': {'id': ident, 'status': 'assessed'}}}
             for ident in ('district', 'pv')}
    selection = {'fresh_candidate_reviews': fresh}
    rows = hdoc._assessment_rows(study, current, selection)
    assert [r['id'] for r in rows] == ['district', 'pv', 'chp']
    assert all(r['inputs_origin'] == 'fresh_source_bound_H_study' for r in rows[:2])
    assert rows[2]['technical'] is False and rows[2]['provided_technical_finding'] == evidence
    assert 'inputs_origin' not in fresh['district']['comparison']['derived_assessment']
    fresh['district']['comparison']['derived_assessment']['status'] = 'incomplete'
    with pytest.raises(ValueError, match='criterion is unresolved'):
        hdoc._assessment_rows(study, current, selection)


def test_document_checkpoint_accepts_only_declared_district_case_roles(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend import penb_pipeline

    doc = SimpleNamespace(id='building')
    request = SimpleNamespace(revision=1, alternative_study_id='study')
    inspected = {'plan': {'recommendation_context_ref': ref(), 'registered_package_ref': ref()}}
    monkeypatch.setattr(hdoc, 'preview', lambda *args: inspected)
    monkeypatch.setattr(penb_pipeline, 'implementation', lambda: {'sha256': 'a' * 64})
    monkeypatch.setattr(hdoc.studies, 'preview', lambda *args: dict(
        ready_to_calculate=True, preview_sha256='a' * 64, candidates=[
            dict(id='district', ready_to_calculate=True, case_roles=['before', 'after', 'replacement']),
            dict(id='pv', ready_to_calculate=True, case_roles=['before', 'after']),
        ]))
    written = []
    monkeypatch.setattr(hdoc.checkpoints, 'write', lambda directory, *args, **kwargs:
        written.append(str(directory.relative_to(tmp_path))))
    monkeypatch.setattr(hdoc.recommendations, 'select', lambda *args, **kwargs:
        {'state': 'requires_combined_calculation'})

    def run(*args, result_observer, **kwargs):
        result_observer('district', 'replacement', {}, {}, {})
        with pytest.raises(ValueError, match='Unexpected H2 checkpoint'):
            result_observer('pv', 'replacement', {}, {}, {})
        return {}

    monkeypatch.setattr(hdoc.studies, 'run', run)
    hdoc.run_owned(doc, request, {}, tmp_path)
    assert written == ['district/replacement', 'complete']


def test_multiple_selected_alternatives_bind_separate_native_combination(monkeypatch):
    from types import SimpleNamespace
    from backend import penb_h_study_transport

    baseline = {'systems': {'annual_delivered_kwh': 10.}}
    separate = {'systems': {'annual_delivered_kwh': 8.}}
    combined = {'systems': {'annual_delivered_kwh': 7.5}}
    selected = ['district', 'pv']
    owned = dict(preview={'common_candidate_id': 'district'},
        study_result={'candidate_cases': {ident: {'cases_by_side': {
            'before': {'cases': {'actual': baseline}}, 'after': {'cases': {'actual': separate}},
        }} for ident in selected}},
        selection={'package': {'included_alternative_ids': selected}})
    result = dict(cases={'before_alternatives': baseline, 'recommended_package': combined,
                         'recommended_package_reference': {'systems': {}}},
                  case_document_operands={'recommended_package': {'source': 'whole package'}})
    captured = {}
    monkeypatch.setattr(penb_h_study_transport, 'make', lambda payload, doc: captured.update(payload))
    monkeypatch.setattr(hdoc, '_review_loaded', lambda *args: {'assessments': []})
    hdoc.attach(None, SimpleNamespace(model_dump_json=lambda: '{}'), None, result, owned)
    assert set(captured['common_case_links']) == {'before_alternatives'}
    assert captured['combined_native']['cases']['recommended_package'] == combined
    assert captured['combined_native']['cases']['recommended_package_reference'] == {'systems': {}}
    assert captured['combined_native']['case_document_operands'] == result['case_document_operands']
    assert captured['common_binding']['common_case_wire_sha256'] == hdoc._native_hash(combined)
    assert captured['common_binding']['common_case_wire_sha256'] != hdoc._native_hash(separate)

    owned['study_result']['candidate_cases']['pv']['cases_by_side']['before']['cases']['actual'] = separate
    with pytest.raises(ValueError, match='post-K1-3 baseline'):
        hdoc._common_binding(result, owned)


def test_whole_recommendation_costs_use_meter_boundary_and_separate_investment():
    from backend import penb_combined_costs, penb_systems
    from backend.penb_alternative_models import Economics
    from backend.penb_assessment_models import Generator
    from backend.penb_recommendation_factory import CombinedInvestment
    from test_penb_assessment import service_fixture
    from test_penb_alternative_cashflow import economics

    before, services, thermal = service_fixture()
    before.heating = Generator(kind='boiler', carrier='gas', performance=.5,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    after = before.model_copy(deep=True)
    after.heating = Generator(kind='district', carrier='district_other', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    services['other_electricity_kwh'] = [2.] * 8760
    raw = economics()
    raw['tariffs'][-1] = dict(direction='import', port_id='district_heat',
        energy_basis='delivered_heat', source_basis=basis(), czk_per_kwh=3.)
    investment = dict(kind='penb_whole_combination_investment_v1', package_id='combined',
        study_id='study', baseline_package_sha256='a' * 64, selected_candidate_ids=['district', 'pv'],
        total_investment_czk=100000., source_basis=basis(), operating_economics=raw)
    economics_model = CombinedInvestment.model_validate(investment).operating_economics
    cases = [(cfg, services, dict(thermal=thermal, systems=penb_systems.calculate(thermal, services, cfg)))
             for cfg in (before, after)]
    proof = penb_combined_costs.evaluate(*cases, economics_model, 'building')
    assert proof['annual_czk'] == 2. * 8760 - 75.
    assert proof['simple_payback_years'] == pytest.approx(100000. / proof['annual_czk'])
    assert not proof['independent_savings_added']
    with pytest.raises(ValueError, match='cover every nonzero physical port'):
        penb_combined_costs.evaluate(*cases, Economics.model_validate(dict(raw, tariffs=raw['tariffs'][:2])), 'building')
    with pytest.raises(ValueError, match='whole investment'):
        CombinedInvestment.model_validate(dict(investment, total_investment_czk=1.))


def test_documentary_only_study_keeps_recommendation_without_inventing_a_candidate():
    case = {'systems': {'annual_delivered_kwh': 7.}}
    owned = dict(preview={'common_candidate_id': None}, study_result={'candidate_cases': {}},
        selection={'package': {'included_alternative_ids': []}})
    binding, links = hdoc._common_binding({'cases': {'recommended_package': case}}, owned)
    assert links == {}
    assert binding['baseline_case_key'] == 'recommended_package'
    assert binding['baseline_case_wire_sha256'] == binding['common_case_wire_sha256']
