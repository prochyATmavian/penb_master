"""H1 proposal shape/cross-field protection; no source or method approval."""
from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from backend.penb_alternative_models import (
    Candidate, Economics, FAMILIES, PreviewRequest, PROVIDER_FAMILIES,
    Request, Study, Tariff,
)


def basis():
    return dict(title='Authored H1 proposal example', edition='test-v1',
        sha256='a' * 64, locator='Fictional input only, not an accepted source')


def source_ref():
    return dict(fact_id='authored-design', target_path='/penb/example_design',
        asset_sha256='a' * 64, locator='Authored test row')


def candidate(provider='renewables_pv_v1', *, ident=None):
    return dict(id=ident or provider, family=PROVIDER_FAMILIES[provider],
        source_basis=basis(), technical=dict(declaration='proposed_feasible',
            finding='Authored installation design for an isolated contract test.',
            source_refs=[source_ref()]),
        design=dict(provider_id=provider, source_ref=source_ref()),
        economics=dict(investment_czk=100000, lifetime_years=20,
            annual_fixed_om_delta_czk=-100, source_basis=basis(),
            tariffs=[dict(direction='import', port_id='final_grid_import',
                energy_basis='electricity_AC', czk_per_kwh=5,
                source_basis=basis())]))


def study(candidates=None):
    return dict(id='authored-study', source_basis=basis(),
        post_steps_1_3_package_id='authored-envelope-package',
        candidates=candidates if candidates is not None else [candidate()])


def test_partial_study_and_multiple_designs_per_family_are_documentary_drafts():
    draft = Study.model_validate(study())
    assert {row.family for row in draft.candidates} == {'renewables'}
    assert FAMILIES - {row.family for row in draft.candidates}
    all_designs = Study.model_validate(study([candidate(p) for p in PROVIDER_FAMILIES]))
    assert {row.family for row in all_designs.candidates} == FAMILIES
    assert [row.family for row in all_designs.candidates].count('cogeneration') == 2
    assert 'approved' not in all_designs.model_dump(mode='json')
    assert 'annual_saving_czk' not in all_designs.model_dump_json()


@pytest.mark.parametrize('declaration', ['source_excluded', 'undetermined'])
def test_nonfeasible_declaration_retains_unknown_or_excluded_without_energy_values(declaration):
    raw = candidate()
    raw['technical']['declaration'] = declaration
    del raw['design']; del raw['economics']
    parsed = Candidate.model_validate(raw)
    assert parsed.technical.declaration == declaration
    assert parsed.model_dump(mode='json') == raw
    assert parsed.design is None and parsed.economics is None
    # Revalidation at an intake boundary is possible without injecting nulls.
    assert Candidate.model_validate(parsed.model_dump(mode='python')) == parsed


@pytest.mark.parametrize('field,value', [
    ('annual_saving_czk', 5000), ('before_nonrenewable_primary_kwh', 1000),
    ('after_nonrenewable_primary_kwh', 500), ('target_consumption', 500),
    ('approved', True), ('verified', True), ('PASS', True),
])
def test_automatic_candidate_forbids_client_results_and_acceptance(field, value):
    raw = candidate(); raw[field] = value
    with pytest.raises(ValidationError, match='Extra inputs are not permitted'):
        Candidate.model_validate(raw)


@pytest.mark.parametrize('field', ['design', 'economics'])
def test_proposed_feasible_requires_source_design_and_economic_inputs(field):
    raw = candidate(); del raw[field]
    with pytest.raises(ValidationError, match='requires its design'):
        Candidate.model_validate(raw)


@pytest.mark.parametrize('declaration', ['source_excluded', 'undetermined'])
@pytest.mark.parametrize('field,value', [('design', None), ('economics', None),
    ('design', candidate()['design']), ('economics', candidate()['economics'])])
def test_nonfeasible_declaration_cannot_silently_keep_unused_design(declaration, field, value):
    raw = candidate(); raw['technical']['declaration'] = declaration
    del raw['design']; del raw['economics']; raw[field] = value
    with pytest.raises(ValidationError, match='must not carry'):
        Candidate.model_validate(raw)


def test_known_provider_of_wrong_family_and_unknown_provider_are_rejected():
    raw = candidate(); raw['design']['provider_id'] = 'chp_upgrade_v1'
    with pytest.raises(ValidationError, match='does not belong'):
        Candidate.model_validate(raw)
    raw['design']['provider_id'] = 'import_user_module'
    with pytest.raises(ValidationError):
        Candidate.model_validate(raw)


def test_duplicate_candidate_identity_is_not_a_second_family():
    raw = candidate()
    with pytest.raises(ValidationError, match='unique IDs'):
        Study.model_validate(study([raw, deepcopy(raw)]))


def test_same_physical_tariff_port_cannot_own_two_prices_or_energy_bases():
    raw = candidate()['economics']
    duplicate = deepcopy(raw['tariffs'][0])
    duplicate.update(czk_per_kwh=6, energy_basis='fuel_LHV')
    raw['tariffs'].append(duplicate)
    with pytest.raises(ValidationError, match='one unambiguous price'):
        Economics.model_validate(raw)
    # Import and actual export are different directions of the named port.
    raw['tariffs'][-1]['direction'] = 'actual_export'
    assert len(Economics.model_validate(raw).tariffs) == 2


@pytest.mark.parametrize('field', ['investment_czk', 'lifetime_years', 'annual_fixed_om_delta_czk'])
@pytest.mark.parametrize('value', [True, False, '5', float('nan'), float('inf'), -float('inf')])
def test_financial_inputs_reject_coercion_flags_and_nonfinite_values(field, value):
    raw = candidate()['economics']; raw[field] = value
    with pytest.raises(ValidationError):
        Economics.model_validate(raw)


@pytest.mark.parametrize('value', [True, False, '5', float('nan'), float('inf'), -1])
def test_tariff_price_is_finite_strict_nonnegative_number(value):
    raw = candidate()['economics']['tariffs'][0]; raw['czk_per_kwh'] = value
    with pytest.raises(ValidationError):
        Tariff.model_validate(raw)


def test_zero_investment_zero_tariff_and_negative_om_are_not_energy_results():
    raw = candidate()['economics']
    raw.update(investment_czk=0, annual_fixed_om_delta_czk=-100000000000000)
    raw['tariffs'][0]['czk_per_kwh'] = 0
    parsed = Economics.model_validate(raw)
    assert parsed.investment_czk == 0 and parsed.annual_fixed_om_delta_czk < 0
    assert parsed.tariffs[0].czk_per_kwh == 0
    json.dumps(parsed.model_dump(mode='json'), allow_nan=False)


@pytest.mark.parametrize('revision', [True, False, '1', 1.0, -1])
def test_revision_is_an_actual_nonnegative_integer(revision):
    with pytest.raises(ValidationError):
        Request.model_validate(dict(revision=revision, study=study()))
    with pytest.raises(ValidationError):
        PreviewRequest.model_validate(dict(revision=revision, study_id='authored-study'))


@pytest.mark.parametrize('field,value', [('approved', True), ('annual_saving_czk', 1),
    ('before_nonrenewable_primary_kwh', 100), ('PASS', True)])
def test_nested_objects_do_not_smuggle_acceptance_or_results(field, value):
    raw = candidate(); raw['economics'][field] = value
    with pytest.raises(ValidationError, match='Extra inputs are not permitted'):
        Candidate.model_validate(raw)
    raw = study(); raw[field] = value
    with pytest.raises(ValidationError, match='Extra inputs are not permitted'):
        Study.model_validate(raw)


def test_input_collections_and_provenance_are_bounded_and_nonempty():
    raw = candidate(); raw['technical']['source_refs'] = []
    with pytest.raises(ValidationError): Candidate.model_validate(raw)
    raw = candidate(); raw['design']['source_ref']['target_path'] = 'not-a-pointer'
    with pytest.raises(ValidationError): Candidate.model_validate(raw)
    raw = candidate(); raw['source_basis']['sha256'] = 'invalid'
    with pytest.raises(ValidationError): Candidate.model_validate(raw)
    with pytest.raises(ValidationError): Study.model_validate(study([]))
    many = [candidate(ident='design-' + str(i)) for i in range(33)]
    with pytest.raises(ValidationError): Study.model_validate(study(many))


def test_request_schema_roundtrip_exposes_only_documentary_contract():
    parsed = Request.model_validate(dict(revision=7, study=study()))
    assert Request.model_validate_json(parsed.model_dump_json()) == parsed
    assert PreviewRequest(revision=7, study_id='authored-study').revision == 7
    schema = Request.model_json_schema()
    for name in ('Request', 'Study', 'Candidate', 'Economics', 'Tariff', 'Technical', 'DesignRef', 'SourceRef'):
        node = schema if name == 'Request' else schema['$defs'][name]
        assert node['additionalProperties'] is False
    candidate_fields = schema['$defs']['Candidate']['properties']
    assert set(candidate_fields) == {'id', 'family', 'source_basis', 'technical', 'design', 'economics'}
