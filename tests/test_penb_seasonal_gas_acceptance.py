"""Proposed reducer tests; prescribed system rows, no thermal annual solve."""
from fractions import Fraction
import pytest
from pydantic import ValidationError
from backend import penb_seasonal_gas as gas, penb_systems, penb_verification_scope
from backend.penb_assessment_models import Generator
from backend.penb_auxiliary import Auxiliary
from test_penb_verification_scope import minimum

BASIS = dict(title='Authored physical fact/operating evidence for a component test',
    edition='2026-10-26', sha256='a'*64, locator='PrescribedQH; no normative MPO acceptance claimed')


def bound_case():
    original, compiled = minimum.__wrapped__()
    cfg = original.model_copy(deep=True)
    cfg.hot_water.enabled = False
    facts = gas.SeasonalGasHeatingEvidence(method=gas.METHOD, input_basis=BASIS,
        boiler=dict(source_basis=BASIS, fuel='natural_gas', kind='condensing_modulating',
            services='heating_only', nominal_output_kw=30., efficiency_basis='net_calorific_value'),
        distribution=dict(source_basis=BASIS, method='typical_parameter_annual_detail_unavailable',
            detailed_annual_loss_calculation_available=False, mean_water_temperature_c=50.,
            heated_pipe_length_fraction=.8, remaining_pipe_insulation='compliant_with_applicable_legislation',
            remaining_pipe_insulation_basis=BASIS),
        emission=dict(source_basis=BASIS, emitter='hydronic_panel_radiators_at_exterior_wall',
            controller='thermostatic_head_2K', additional_control_multiplier=1.),
        auxiliary=dict(mean_power_source_basis=BASIS, operating_time_source_basis=BASIS,
            control_source_basis=BASIS, power_basis='operating_mean_including_selected_control',
            pump_type='multistage', relative_type_factor=.83, operating_mode='continuous'))
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=1.03,
        distribution_efficiency=.92, emission_efficiency=.88, auxiliary_active_w=0,
        seasonal_gas_heating=facts,
        auxiliary_input=Auxiliary(source_basis=BASIS, pump_rated_power_w=10.,
            pump_power_basis='control_adjusted_average', pump_control_factor=.83,
            regulation_power_w=2., other_power_w=3., operating_fraction=[1.,.5,1.]+[0.]*8757,
            operation='continuous'))
    zid = next(iter(cfg.zones))
    thermal = dict(hourly=[dict(zones={zid:dict(power_w=q*1000)})
        for q in [.0,.833888,1.667776]+[0.]*8757])
    result = penb_systems.calculate(thermal, compiled['services'], cfg)
    return cfg, compiled, thermal, result


def test_runtime_actual_positive_comes_from_source_predicates_and_independent_rows():
    cfg, compiled, thermal, result = bound_case()
    proof = gas.verify_actual(cfg, thermal, result)
    assert proof['status'] == 'accepted_bounded_component'
    assert proof['fuel_LHV_kwh'] == pytest.approx(float(Fraction(3)))
    assert proof['auxiliary_electricity_kwh'] == pytest.approx(float(Fraction(15)*Fraction(5,2)/1000))
    assert proof['role'] == 'actual' and not proof['reference_method_assessed']
    assert not proof['thermal_need_assessed'] and not proof['can_issue']


def test_scope_has_real_systems_component_and_reference_stays_separate_pending():
    cfg, compiled, thermal, result = bound_case()
    cases = dict(actual=dict(thermal=thermal, systems=result), reference={})
    report = penb_verification_scope.report(cfg, compiled, system_cases=cases)
    rows = {row['id']:row for row in report['components']}
    assert rows['systems_actual_heating']['status'] == 'verified_component_for_declared_scope'
    assert rows['systems_reference_classification_heating']['status'] == 'input_context_missing'
    assert 'systems_reference_requirement_heating' not in rows  # No unused requirement call.
    assert '.54' in rows['systems']['reason']
    assert not report['calculation_methods_accepted'] and not report['can_issue']


def test_forged_acceptance_and_corrupted_actual_energy_do_not_promote_a_receipt():
    cfg, compiled, thermal, result = bound_case()
    result['accepted_bounded_component'] = True
    result['hourly'][1]['heating_kwh'] += .1
    with pytest.raises(ValueError, match='aritmetikou'):
        gas.verify_actual(cfg, thermal, result)


def test_stale_operating_source_and_reference_audit_are_rejected():
    cfg, compiled, thermal, result = bound_case()
    changed = cfg.model_copy(deep=True)
    changed.heating.auxiliary_input.operating_fraction[1] = 0.
    with pytest.raises(ValueError, match='aritmetikou'):
        gas.verify_actual(changed, thermal, result)
    result['auxiliary_input_audit']['heating']['reference'] = True
    with pytest.raises(ValueError, match='referenčního'):
        gas.verify_actual(cfg, thermal, result)


def test_missing_facts_do_not_change_physics_or_masquerade_as_absence():
    cfg, compiled, thermal, result = bound_case()
    cfg.heating.seasonal_gas_heating = None
    assert penb_systems.calculate(thermal, compiled['services'], cfg) == result
    review = gas.review(cfg, dict(actual=dict(thermal=thermal, systems=result),reference={}))
    assert review['actual']['status'] == 'input_context_missing'
    assert not {'dhw','cooling','ventilation','pv','storage'} & set(review['other_used_branches'])


def test_wrong_equipment_and_active_replacement_never_use_aggregate_proof():
    cfg, compiled, thermal, result = bound_case()
    raw = cfg.heating.model_dump(mode='json')
    raw['seasonal_gas_heating']['boiler']['nominal_output_kw'] = 35.1
    with pytest.raises(ValidationError): Generator.model_validate(raw)
    replaced = cfg.model_copy(update=dict(heating_supply=object()))
    with pytest.raises(ValueError, match='nahrazuje'):
        gas.verify_actual(replaced, thermal, result)


def test_internal_review_contract_cannot_silently_follow_changed_dependencies(monkeypatch):
    from backend import penb_seasonal_gas_proof
    cfg, compiled, thermal, result = bound_case()
    changed = dict(penb_seasonal_gas_proof.REVIEWED_DEPENDENCIES)
    changed['penb_auxiliary.py'] = '0'*64
    monkeypatch.setattr(penb_seasonal_gas_proof, 'REVIEWED_DEPENDENCIES', changed)
    with pytest.raises(ValueError, match='kontraktu'):
        gas.verify_actual(cfg, thermal, result)


@pytest.mark.parametrize('book', ['local_cold_source_ports', 'solar_thermal'])
def test_new_source_books_cannot_inherit_seasonal_gas_proof_even_with_zero_output(book):
    from test_penb_reference_heating_acceptance import evidence, reference_case

    cfg, compiled, thermal, actual = bound_case()
    cfg.reference_heating_evidence = {'classification': evidence('classification')}
    reference = reference_case(cfg, compiled, thermal, 'classification')
    with pytest.raises(ValueError, match='nahrazuje'):
        gas.verify_actual(cfg, thermal, dict(actual, **{book: {}}))
    with pytest.raises(ValueError, match='souběh'):
        gas.verify_reference(cfg, reference['thermal'], dict(reference['systems'], **{book: {}}),
            purpose='classification')


def test_documentary_nameplate_cannot_conflict_with_selected_boiler_facts():
    from backend.penb_equipment_metadata import validate_against_configuration, source_rows, reporting_records
    from test_penb_document_data import metadata
    cfg, compiled, thermal, result = bound_case()
    document = metadata(list(cfg.zones))
    document['equipment_metadata'] = dict(generators=[dict(branch='heating', kind='boiler',
        carrier='gas', nominal_output_kw=29., source_basis=BASIS)])
    with pytest.raises(ValueError, match='Jmenovitý výkon'):
        validate_against_configuration(document, cfg)
    document['equipment_metadata']['generators'][0]['nominal_output_kw'] = 30.
    validate_against_configuration(document, cfg)
    raw = cfg.model_dump(mode='json')
    rows = source_rows(raw, reporting_records(raw))
    assert rows[0]['nominal_output_kw'] == 30.
    assert rows[0]['nominal_output_source_path'].endswith('.seasonal_gas_heating.boiler.nominal_output_kw')
