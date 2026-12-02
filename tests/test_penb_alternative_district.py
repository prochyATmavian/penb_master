import pytest

from backend.penb_alternative_cashflow import compare
from backend.penb_alternative_district import calculate_cost_input
from backend.penb_assessment_models import Generator, Photovoltaic
from backend.penb_systems import calculate
from test_penb_alternative_cashflow import basis, economics
from test_penb_assessment import service_fixture


def test_district_cost_book_uses_meter_heat_at_the_actual_hour_and_separates_auxiliary():
    cfg, services, thermal = service_fixture()
    thermal['hourly'][1]['zones']['z']['power_w'] = 2000
    services['other_electricity_kwh'] = [3.] * 8760
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=.8,
        distribution_efficiency=.5, emission_efficiency=1., auxiliary_active_w=100.)
    base_result, base = calculate_cost_input(thermal, services, cfg, 'same-building')
    cfg.heating = Generator(kind='district', carrier='district_efficient_other', performance=1.,
        distribution_efficiency=.5, emission_efficiency=1., auxiliary_active_w=100.)
    result, candidate = calculate_cost_input(thermal, services, cfg, 'same-building')

    before = {row.port_id: row.hourly_kwh for row in base.ports}
    after = {row.port_id: row.hourly_kwh for row in candidate.ports}
    assert before['gas'][:3] == pytest.approx([2.5, 5., 2.5])
    assert sum(before['gas']) == pytest.approx(base_result['carriers']['gas'])
    assert after['district_heat'][:3] == pytest.approx([2., 4., 2.])
    assert sum(after['district_heat']) == pytest.approx(result['carriers']['district_efficient_other'])
    assert not any(before['district_heat'])
    assert not any(after['gas'])
    assert before['grid'] == after['grid'] == pytest.approx([.1] * 8760)
    assert 'hourly_carriers_kwh' not in calculate(thermal, services, cfg)

    prices = economics()
    blocks = [dict(end_hour=1, czk_per_kwh=1.), dict(end_hour=2, czk_per_kwh=3.),
              dict(end_hour=8760, czk_per_kwh=1.)]
    prices['tariffs'][-1] = dict(direction='import', port_id='district_heat',
        energy_basis='delivered_heat', source_basis=basis(),
        hourly_tariff=dict(before=blocks, after=blocks, source_basis=basis(),
            calendar='nonleap_hour_ending_1_to_8760'))
    costs = compare(base, candidate, prices)
    assert costs['before']['hourly_net_variable_cost_czk'][:3] == pytest.approx([6.85, 13.1, 6.85])
    assert costs['after']['hourly_net_variable_cost_czk'][:3] == pytest.approx([2.6, 12.6, 2.6])


def test_district_cost_book_rejects_a_source_without_a_price_port_and_onsite_production():
    cfg, services, thermal = service_fixture()
    with pytest.raises(ValueError, match='price port for ambient'):
        calculate_cost_input(thermal, services, cfg, 'same-building')
    cfg.pv = Photovoltaic(capacity_kwp=1)
    with pytest.raises(ValueError, match='onsite electricity'):
        calculate_cost_input(thermal, services, cfg, 'same-building')


def test_district_comparison_replays_same_independent_dhw_solar_without_pricing_its_heat():
    from backend import penb_alternative_district as district, penb_alternative_study as study
    from backend import penb_solar_thermal_main as solar_main, penb_solar_thermal_services
    from test_penb_solar_thermal_hourly import spec

    before, services, thermal = service_fixture()
    before.heating = Generator(kind='boiler', carrier='gas', performance=.8,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    before.hot_water.enabled = True
    before.hot_water.hot_c, before.hot_water.cold_c = 55., 10.
    before.hot_water.generator = Generator(kind='boiler', carrier='gas', performance=.9,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    services['zones']['z']['dhw_l'] = ([0.] * 17 + [100.] + [0.] * 6) * 365
    services['other_electricity_kwh'] = [2.] * 8760
    after = before.model_copy(deep=True)
    after.heating = Generator(kind='district', carrier='district_other', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    replacement = before.model_copy(deep=True)
    replacement.heating.performance = .95
    installed = spec(serve_heating=False)
    roles = {'before': before, 'after': after, 'replacement': replacement}
    solar_ledgers = {}
    for role, cfg in roles.items():
        systems = penb_solar_thermal_services.calculate(thermal, services, cfg,
            solar_context=solar_main.context(cfg, installed))
        result = {'cases': {'actual': {'thermal': thermal, 'systems': systems}}}
        provider = study._provider('district_heat_v1')
        current = dict(configuration=cfg, compiled=dict(services=services,
            pipeline_solar_thermal=installed.model_dump(mode='json')))
        book = study._book('district_heat_v1', provider, current, result, 'same-building')
        solar_ledgers[role] = systems['solar_thermal']
        assert systems['carriers']['onsite_solar_thermal'] > 0.
        ports = {row.port_id: row.hourly_kwh for row in book.ports}
        assert set(ports) == {'gas', 'district_heat', 'grid'}
        assert sum(ports['gas']) == pytest.approx(systems['carriers']['gas'])
        assert sum(ports['district_heat']) == pytest.approx(systems['carriers'].get('district_other', 0.))
        assert 0. < sum(ports['grid']) == pytest.approx(systems['carriers']['electricity'])
        if role == 'after':
            systems['solar_thermal']['hourly'][26]['dhw_kwh'] += .01
            with pytest.raises(ValueError, match='solar thermal ledger'):
                district.physical_book(cfg, current['compiled'], result, 'same-building')
            systems['solar_thermal']['hourly'][26]['dhw_kwh'] -= .01
    assert solar_ledgers['before'] == solar_ledgers['after'] == solar_ledgers['replacement']
    with pytest.raises(ValueError, match='independent DHW-only solar'):
        district.calculate_cost_input(thermal, services, after, 'same-building', solar_system=spec())


def test_district_prepare_binds_same_registered_dhw_solar_in_all_three_cases(monkeypatch):
    from types import SimpleNamespace
    from backend import penb_alternative_district as district, penb_alternative_intake
    from backend import penb_alternative_study as study, penb_solar_thermal_main as solar_main
    from backend.penb_alternative_models import Candidate
    from backend.penb_pipeline_measures import Package
    from test_penb_alternative_cashflow import candidate
    from test_penb_solar_thermal_hourly import spec
    from test_penb_solar_thermal_main import document_with_solar
    from test_penb_workflow import replace

    doc, _ = document_with_solar()
    from backend.penb_assessment_models import HotWater
    water = HotWater().model_dump(mode='json')
    doc = replace(doc, 'dhw', lambda row: row['value'].update(
        installed=True, calculation=dict(hot_water=water)))
    cfg = solar_main.source_configuration(doc)
    installed = spec(serve_heating=False, hot_water_c=cfg.hot_water.hot_c,
                     cold_water_c=cfg.hot_water.cold_c)
    doc = replace(doc, 'renewables', lambda row: row['value'].update(
        solar_thermal=installed.model_dump(mode='json')))
    raw = candidate('district_heat')
    raw['economics']['tariffs'][-1] = dict(direction='import', port_id='district_heat',
        energy_basis='delivered_heat', czk_per_kwh=2., source_basis=basis())
    raw['economics']['district_comparison_design_ref'] = dict(
        raw['economics']['district_comparison_design_ref'], fact_id='replacement')
    proposal = Candidate.model_validate(raw)
    authored = installed.source_basis.model_copy(update={'sha256':proposal.design.source_ref.asset_sha256})

    def package(ident, path, value):
        return Package(id=ident, source_basis=authored,
            changes=[dict(id=ident,title='Doložené opatření',source_basis=authored,path=path,value=value)],
            measures=[dict(id=ident,description='Doložené opatření',technical_feasibility_basis=authored)],
            indoor_environment_and_cost_effectiveness_basis=authored)

    baseline = package('wall','constructions.wall.u_w_m2k',.2)
    connected = package('district','heating',Generator(kind='district',carrier='district_other',
        performance=1.).model_dump(mode='json'))
    replacement = package('boiler','heating',Generator(kind='boiler',carrier='gas',
        performance=.99).model_dump(mode='json'))
    receipt = dict(source_intake_complete=True, preview_sha256='preview', baseline=dict(
        full_package=baseline.model_dump(mode='json'), excluded_alternative_measure_ids=[]))
    monkeypatch.setattr(study, '_source',
        lambda *_: (doc, SimpleNamespace(candidates=[proposal]), receipt))
    packages = {proposal.design.source_ref.fact_id: connected, 'replacement': replacement}
    monkeypatch.setattr(penb_alternative_intake, '_ref',
        lambda document, review, ref: (packages[ref.fact_id].model_dump(mode='json'), {}))
    prepared = district.prepare(doc.id, doc.revision, 'study', proposal.id)
    assert prepared['case_roles'] == ('before','after','replacement')
    assert prepared['binding']['installed_solar_sha256'] == solar_main.digest(installed.model_dump(mode='json'))
    for role in prepared['case_roles']:
        assert prepared[role]['solar_installed'] == installed
        assert prepared[role]['compiled']['pipeline_solar_thermal'] == installed.model_dump(mode='json')
        assert prepared[role]['configuration'].constructions['wall'].u_w_m2k == .2
        assert prepared[role]['configuration'].hot_water == cfg.hot_water


def test_dispatcher_replays_physical_district_case_and_rejects_altered_results():
    from backend import penb_alternative_study as study

    cfg, services, thermal = service_fixture()
    cfg.heating = Generator(kind='district', carrier='district_other',
        distribution_efficiency=1., emission_efficiency=1., performance=1.)
    result = {'cases': {'actual': {'thermal': thermal, 'systems': calculate(thermal, services, cfg)}}}
    provider = study._provider('district_heat_v1')
    assert 'district_heat_v1' in study.IMPLEMENTED
    prepared = dict(configuration=cfg, compiled=dict(services=services))
    book = study._book('district_heat_v1', provider, prepared, result, 'same-building')
    assert book.ports[-1].hourly_kwh == [1.] * 8760

    result['cases']['actual']['systems']['hourly'][26]['grid_regulated_kwh'] += .01
    with pytest.raises(ValueError, match='actual system field hourly'):
        study._book('district_heat_v1', provider, prepared, result, 'same-building')


def test_replacement_may_differ_but_must_be_a_gas_boiler():
    from backend.penb_alternative_district import _require_roles

    before, _, _ = service_fixture()
    before.heating = Generator(kind='boiler', carrier='gas', performance=.9)
    after = before.model_copy(deep=True)
    after.heating = Generator(kind='district', carrier='district_other', performance=1.)
    replacement = before.model_copy(deep=True)
    _require_roles(before, after, replacement)
    replacement.heating.performance = .95
    _require_roles(before, after, replacement)
    with pytest.raises(ValueError, match='non-alternative gas boiler'):
        _require_roles(before, after, after)


def test_section_7_payback_uses_replacement_savings_with_forward_tariff_sides():
    from backend.penb_alternative_cashflow import derive_assessment
    from test_penb_alternative_cashflow import candidate

    cfg, services, thermal = service_fixture()
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    _, before = calculate_cost_input(thermal, services, cfg, 'same-building')
    cfg.heating = Generator(kind='district', carrier='district_efficient_other', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    _, after = calculate_cost_input(thermal, services, cfg, 'same-building')
    proposal = candidate('district_heat', 200000.)
    prices = proposal['economics']
    prices['annual_fixed_om_delta_czk'] = 25.
    prices['tariffs'][-1] = dict(direction='import', port_id='district_heat',
        energy_basis='delivered_heat', czk_per_kwh=3.5, source_basis=basis())
    outcome = derive_assessment(proposal, before_book=before, after_book=after,
        before_nonrenewable_primary_kwh=10000., after_nonrenewable_primary_kwh=6000.,
        energy_calculation_basis=basis())
    assert outcome['cashflow']['annual_saving_czk'] == -(8760. + 25.)
    row = outcome['derived_assessment']
    assert row['inputs']['economics']['annual_saving_czk'] == 8760. + 25.
    assert row['simple_payback_years'] == pytest.approx(200000. / 8785.)
    assert row['economic'] is True and row['ecological'] is True


def test_third_case_drives_district_payback_while_baseline_drives_ecology(monkeypatch):
    from backend import penb_alternative_district as district, penb_alternative_study as study
    from backend import penb_pipeline_calculation as pipeline
    from backend.penb_alternative_models import Candidate
    from test_penb_alternative_cashflow import candidate

    cfg, services, thermal = service_fixture()
    # The ecological baseline uses ambient heat without a monetary tariff.
    cfg.heating = Generator(kind='heat_pump', carrier='electricity', performance=3.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    after = cfg.model_copy(deep=True)
    after.heating = Generator(kind='district', carrier='district_efficient_other', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    replacement = cfg.model_copy(deep=True)
    replacement.heating = Generator(kind='boiler', carrier='gas', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    proposal = candidate('district_heat', 200000.)
    proposal['economics']['annual_fixed_om_delta_czk'] = 25.
    proposal['economics']['tariffs'][-1] = dict(direction='import', port_id='district_heat',
        energy_basis='delivered_heat', czk_per_kwh=3.5, source_basis=basis())
    proposal = Candidate.model_validate(proposal)
    prepared = dict(document=object(), proposal=proposal, binding={'identity': 'test'},
        case_roles=('before', 'after', 'replacement'),
        **{role: dict(configuration=c, compiled=dict(services=services))
           for role, c in zip(('before', 'after', 'replacement'), (cfg, after, replacement))})
    monkeypatch.setattr(district, 'prepare', lambda *a: prepared)
    monkeypatch.setattr(district, '_review_energy',
        lambda *a: dict(physical_energy_pair_side_verified=True))
    monkeypatch.setattr(pipeline, 'calculate', lambda compiled, configuration, **kwargs:
        {'cases': {'actual': {'thermal': thermal, 'systems': calculate(thermal, services, configuration)}}})
    request = study.PreviewRequest(revision=1, study_id='study')
    result = district.run('same-building', request.revision, request.study_id, proposal.id)
    assert set(result['cases_by_side']) == set(prepared['case_roles'])
    comparison = result['comparison']
    assert comparison['cashflow_case_roles'] == {'before': 'replacement', 'after': 'after'}
    row = comparison['derived_assessment']
    assert row['inputs']['economics']['annual_saving_czk'] == 8785.
    expected_baseline = result['cases_by_side']['before']['cases']['actual']['systems']
    assert row['inputs']['before_nonrenewable_primary_kwh'] == expected_baseline['annual_nonrenewable_primary_kwh']
    assert study._review_pair('same-building', request, proposal, result)['numerical_pair_freshly_reviewed']
    result['cases_by_side'].pop('replacement')
    with pytest.raises(ValueError, match='source case roles'):
        study._review_pair('same-building', request, proposal, result)
