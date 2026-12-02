"""Selected lighting review tests use real compilers, no annual/vendor solve."""
from copy import deepcopy
import hashlib
import json

import pytest

from backend import penb_lighting_acceptance as review
from backend import penb_reference_calculation as references
from backend.models import Document, Room
from backend.penb_lighting import Parameters, ProjectLighting, ReferenceOnlyParameters
from backend.penb_normative import Basis
from backend.penb_project_adapter import compile_project
from backend.penb_requirements import Route
from penb_examples import candidate


BASIS = Basis(title='Synthetic source-declared lighting test operands', edition='2026-10-26',
    sha256='a'*64, locator='Explicit D and luminaire parameters, no physical as-built claim')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
        ensure_ascii=False, allow_nan=False).encode()).hexdigest()


@pytest.fixture(scope='module')
def raw_case():
    doc = Document(id='lighting-review-fixture', name='SYNTHETIC optical boundary',
        rooms=[Room(id='z', name='Opaque room', polygon=[(0,0),(10,0),(10,8),(0,8)],
            height=2.7, floor_boundary='outdoors')])
    config = candidate(doc)
    config.requirement_route = Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=BASIS, purpose='new_building_from_2022', exemptions_claimed=False)
    use = config.zones['z']
    use.lighting_hourly = ProjectLighting(parameters=Parameters(source_basis=BASIS,
        specific_power_w_m2_lx=.023321637426900584, light_source_factor=1.7,
        maintenance_factor=1, constant_illuminance_factor=1, occupancy_control_factor=1,
        occupancy_dependency='standard_piecewise', daylight_method='explicit_indoor_lux_shortfall',
        controls_standby_power_w=0, emergency_charging_power_w=0),
        daylight_basis=BASIS, unshaded_daylight_factor_percent=0,
        shading_multiplier=1., absence_method='profile_occupancy')
    compiled = compile_project(doc, config)
    refs = references.build_references(compiled, config, requirement_regime='nzeb_2022')
    return doc, config, compiled, refs


@pytest.fixture
def case(raw_case):
    return deepcopy(raw_case)


def evaluate(case):
    return review.evaluate(case[1], case[2], case[3])


def rehash(row):
    row['thermal_input_sha256'] = digest(row['case'].model_dump(mode='json'))


def test_no_daylight_scoped_component_accepts_actual_and_both_references(case):
    result = evaluate(case)
    assert result['selected_lighting_component_verified'], result
    assert result['normative_no_daylight_component_verified']
    assert result['conditional_boundary_arithmetic_verified']
    assert result['complete_common8760_calendar_verified']
    assert result['actual_and_both_reference_gain_transfer_verified']
    assert result['zones'][0]['actual_kwh'] != result['zones'][0]['reference_kwh']
    assert not result['generated_daylight_geometry_verified']
    assert not result['actual_optical_boundary_physical_accuracy_verified']
    assert not result['complete_AnnexF_ISO10916_daylight_method_verified']
    assert not result['can_issue'] and not result['full_czech_penb_validated']
    expected = dict(result); expected.pop('accepted_scope_sha256')
    assert result['accepted_scope_sha256'] == digest(expected)


def test_positive_declared_DF_is_valid_boundary_but_not_normative_FDS_method(case):
    doc, config, _, _ = case
    config.zones['z'].lighting_hourly.unshaded_daylight_factor_percent = 1.
    compiled = compile_project(doc, config)
    refs = references.build_references(compiled, config, requirement_regime='nzeb_2022')
    result = review.evaluate(config, compiled, refs)
    assert result['conditional_boundary_arithmetic_verified'], result
    assert not result['selected_lighting_component_verified']
    assert not result['normative_no_daylight_component_verified']
    assert result['normative_reasons'] == ['positive_daylight_factor_requires_primary_hourly_FDS_method:z']
    # The opaque geometry does not invalidate a supplied boundary; it only
    # prevents us from certifying that boundary as a real geometry result.
    assert result['zones'][0]['daylight_factor_percent'] == 1.
    assert result['zones'][0]['actual_kwh'] == pytest.approx(340.07219086402955)
    assert result['zones'][0]['reference_kwh'] == pytest.approx(466.6186129408104)


@pytest.mark.parametrize('missing_new_building_spec',[False,True])
def test_assessed_reference_lighting_uses_same_power_gains_and_report_factors(
        case,tmp_path,monkeypatch,missing_new_building_spec):
    from backend import store,penb_document_contract,penb_protocol_acceptance,penb_systems

    doc,cfg,baseline,_=case
    monkeypatch.setattr(store,'DATA',tmp_path)
    payload=(b'{"lighting_project":null,"lighting_technical_specification":null,"zone":"z"}'
        if missing_new_building_spec else b'{"lighting_system_designed_by":"occupant","zone":"z"}')
    source=BASIS.model_copy(update={'sha256':hashlib.sha256(payload).hexdigest()})
    if missing_new_building_spec:
        spec=cfg.zones['z'].lighting_hourly
        raw=spec.parameters.model_dump(exclude={
            'specific_power_w_m2_lx','light_source_factor','constant_illuminance_factor','occupancy_control_factor'})
        spec.parameters=ReferenceOnlyParameters(mode='assessed_as_reference',**raw)
        with pytest.raises(ValueError,match='Vynechání skutečných parametrů svítidel'):
            compile_project(doc,cfg)
        cfg.zones['z'].lighting_new_building_no_spec_basis=source
        cfg.zones['z'].lighting_user_decision_basis=source
        with pytest.raises(ValueError,match='jediný doložený právní důvod'):
            compile_project(doc,cfg)
        cfg.zones['z'].lighting_user_decision_basis=None
        route=cfg.requirement_route
        cfg.requirement_route=route.model_copy(update={'purpose':'existing_sale_or_rent'})
        with pytest.raises(ValueError,match='účel výstavby nové budovy'):
            compile_project(doc,cfg)
        cfg.requirement_route=route
    else:
        cfg.zones['z'].lighting_user_decision_basis=source
    cfg.zones['z'].lighting_heat_fraction=.5
    cfg.zones['z'].reference_lighting_convective_fraction=.25
    cfg.zones['z'].reference_lighting_gain_fraction_basis=source
    with pytest.raises(ValueError,match='ověřitelný původní doklad'):
        compile_project(doc,cfg)
    doc.evidence=[dict(id='lighting-decision',filename='decision.json',kind='document',sha256=source.sha256)]
    asset=tmp_path/'evidence'/doc.id/'lighting-decision'/'decision.json'
    asset.parent.mkdir(parents=True)
    asset.write_bytes(payload)
    compiled=compile_project(doc,cfg)
    roles=references.build_references(compiled,cfg,requirement_regime='nzeb_2022')
    service=compiled['services']['zones']['z']
    assert service['lighting_kwh']==service['reference_lighting_kwh']
    assert service['lighting_kwh']!=baseline['services']['zones']['z']['lighting_kwh']
    assert service['hourly_gain_sources_w']['lighting']==pytest.approx([800*v for v in service['lighting_kwh']])
    thermal={'hourly':[{'zones':{'z':{'power_w':0.}}}]*8760}
    delivery=penb_systems.calculate(thermal,compiled['services'],cfg)
    assert delivery['end_uses']['lighting']==pytest.approx(sum(service['lighting_kwh']))
    receipt=review.evaluate(cfg,compiled,roles)
    assert receipt['actual_and_both_reference_gain_transfer_verified'],receipt
    raw=cfg.model_dump(mode='json')
    result=dict(configuration=raw,lighting_audit=compiled['lighting_audit'],
        verification_scope=dict(lighting_acceptance=receipt))
    row,=penb_protocol_acceptance.lighting_rows(result)
    assert row['lighting_w_m2_lx']==.032
    assert row['source_factor']==1.7
    assert row['light_source_type']=='Referenční osvětlovací soustava dle vyhlášky'
    if missing_new_building_spec:
        from backend.penb_equipment_metadata import validate_against_configuration
        light_metadata=dict(active_choice='explicit_hourly',average_required_illuminance_lx=100.,
            source_basis=source.model_dump(mode='json'))
        equipment=dict(equipment_metadata=dict(lighting={'z':light_metadata}))
        validate_against_configuration(equipment,raw)
        light_metadata['installed_input_kw']=2.
        with pytest.raises(ValueError,match='jmenovitý příkon'):
            validate_against_configuration(equipment,raw)
    source_key='new_building_no_spec_source_basis' if missing_new_building_spec else 'user_decision_source_basis'
    assert row[source_key]['sha256']==source.sha256
    assert source_key in compiled['lighting_audit']['z']
    assert source_key in receipt['zones'][0]
    factors=penb_document_contract.lighting_reporting_factors(result,raw,'z')
    assert factors['Fsource']==1.7 and factors['FC']==1.


def test_public_or_cached_approval_flags_are_ignored(case):
    case[2]['lighting_accepted'] = True
    case[2]['lighting_audit'] = {'z': {'full_czech_penb_validated': True}}
    case[2]['services']['zones']['z']['lighting_kwh'][10] += 1.
    assert not evaluate(case)['conditional_boundary_arithmetic_verified']


@pytest.mark.parametrize('mutation', ['missing', 'duplicate_clock', 'different_climate', 'nan'])
def test_calendar_climate_and_finite_hour_guards(case, mutation):
    zone = case[2]['actual'].zones[0]
    if mutation == 'missing':
        zone.hours.pop()
    elif mutation == 'duplicate_clock':
        zone.hours[745].hour_ending = zone.hours[744].hour_ending
    elif mutation == 'different_climate':
        zone.hours[744].temperature_c += .1
    else:
        case[2]['services']['zones']['z']['lighting_kwh'][744] = float('nan')
    result = evaluate(case)
    assert not result['conditional_boundary_arithmetic_verified']


@pytest.mark.parametrize('source', ['profile', 'climate', 'calendar'])
def test_wrong_source_hash_rejects_even_if_annual_sum_same(case, source):
    if source == 'climate':
        case[2]['solar']['climate_sha256'] = 'f'*64
    else:
        key = 'profile_sha256' if source == 'profile' else 'calendar_sha256'
        case[2]['services']['zones']['z']['source'][key] = 'f'*64
    assert not evaluate(case)['conditional_boundary_arithmetic_verified']


def test_cancelling_hourly_errors_do_not_pass_annual_identity(case):
    series = case[2]['services']['zones']['z']['lighting_kwh']
    original = sum(series)
    series[8] += .001
    series[9] -= .001
    assert sum(series) == pytest.approx(original)
    result = evaluate(case)
    assert not result['conditional_boundary_arithmetic_verified']
    assert result['zones'][0]['actual_comparison']['first_different_hour'] == 9


@pytest.mark.parametrize('mutation', ['missing', 'wrong_purpose', 'stale_hash', 'gain', 'area', 'source_clock'])
def test_each_reference_purpose_has_own_source_and_transfer_guard(case, mutation):
    row = case[3]['classification']
    if mutation == 'missing':
        del case[3]['classification']
    elif mutation == 'wrong_purpose':
        row['purpose'] = 'requirement'
    elif mutation == 'stale_hash':
        row['thermal_input_sha256'] = 'f'*64
    elif mutation == 'gain':
        row['case'].zones[0].hours[744].internal_gains_w += 1
        rehash(row)
    elif mutation == 'area':
        row['case'].zones[0].floor_area_m2 += 1
        rehash(row)
    else:
        row['case'].zones[0].hours[744].hour_ending = 2
        rehash(row)
    assert not evaluate(case)['conditional_boundary_arithmetic_verified']


def test_reviewed_core_drift_fails_closed(case, monkeypatch):
    observed = review.dependency_observation()
    observed['reviewed_core_match'] = False
    monkeypatch.setattr(review, 'dependency_observation', lambda: observed)
    result = evaluate(case)
    assert not result['conditional_boundary_arithmetic_verified']
    assert 'reviewed_lighting_core_changed' in result['reasons']


def test_legacy_lighting_is_not_promoted_by_unrelated_component_tests(case):
    case[1].zones['z'].lighting_hourly = None
    result = evaluate(case)
    assert not result['selected_lighting_component_verified']
    assert 'selected_ProjectLighting_required' in result['zones'][0]['reasons']


def test_source_gain_transfer_is_independent_of_cached_audit(case):
    case[2]['services']['zones']['z']['hourly_gain_sources_w']['lighting'][100] += 10
    assert not evaluate(case)['conditional_boundary_arithmetic_verified']


def test_nonzero_standby_after_model_copy_is_outside_scope(case):
    case[1].zones['z'].lighting_hourly.parameters.controls_standby_power_w = 1.
    assert not evaluate(case)['conditional_boundary_arithmetic_verified']


def test_internal_convection_transfer_is_checked_independently(case):
    zone = case[3]['requirement']['case'].zones[0]
    zone.hours[744].internal_convective_fraction = .9
    rehash(case[3]['requirement'])
    result = evaluate(case)
    assert not result['actual_and_both_reference_gain_transfer_verified']
    assert any('requirement:internal_convection_transfer' in r for r in result['zones'][0]['reasons'])


def test_nonfinite_physical_gain_fails_closed_with_a_serializable_review(case):
    case[2]['actual'].zones[0].hours[744].internal_gains_w = float('nan')
    result = evaluate(case)
    assert not result['selected_lighting_component_verified']
    assert result['actual_physical_input_sha256'] is None
    json.dumps(result, allow_nan=False)


def test_missing_or_wrong_unit_area_does_not_raise_or_pass(case):
    case[2]['services']['zones']['z']['area_m2'] = '80m2'
    result = evaluate(case)
    assert not result['conditional_boundary_arithmetic_verified']


def test_no_daylight_hand_arithmetic_for_first_demand_hour(case):
    result = evaluate(case)
    # Canonical MPO 06:00 uses illuminance100lx and lighting usage.1,
    # absence from density must be read from the profile, not inferred here.
    from backend import penb_profiles
    h = penb_profiles.expand('Obyt2')['hours'][5]
    demand = h['illuminance_lx']*h['lighting_usage']
    absence = 1-40/h['occupancy_m2_person'] if h['occupancy_m2_person'] else 1
    fo = 1 if absence < .2 else 1.2-absence if absence < .9 else 3*(1-absence)
    expected = 80*.023321637426900584*demand*1.7*.8*fo/1000
    assert case[2]['services']['zones']['z']['lighting_kwh'][5] == pytest.approx(expected)
    assert result['zones'][0]['reference_kwh'] > result['zones'][0]['actual_kwh']


@pytest.mark.parametrize('maintenance', [.8, .9])
def test_both_reference_purposes_inherit_actual_MF_in_review(case, maintenance):
    doc, config, _, _ = case
    config.zones['z'].lighting_hourly.parameters.maintenance_factor = maintenance
    compiled = compile_project(doc, config)
    refs = references.build_references(compiled, config, requirement_regime='nzeb_2022')
    result = review.evaluate(config, compiled, refs)
    assert result['selected_lighting_component_verified'], result
    reference = compiled['services']['zones']['z']['reference_lighting_kwh']
    actual = compiled['services']['zones']['z']['lighting_kwh']
    # Same no-daylight, occupancy and maintenance factors in both references;
    # the explicit national pL changes independently of actual pL.
    assert sum(reference)/sum(actual) == pytest.approx(.032/.023321637426900584)
    assert result['actual_and_both_reference_gain_transfer_verified']


def test_existing_sale_rent_needs_only_applicable_classification(case):
    case[1].requirement_route.purpose = 'existing_sale_or_rent'
    case[3].pop('requirement')
    result = evaluate(case)
    assert result['selected_lighting_component_verified'], result
    assert result['required_reference_purposes'] == ['classification']
    assert result['actual_and_applicable_reference_gain_transfer_verified']
    assert not result['actual_and_both_reference_gain_transfer_verified']


def test_unknown_route_is_context_gap_and_cannot_be_override_by_cached_plan(case):
    case[1].requirement_route = None
    case[2]['requirement_applicable'] = False
    result = evaluate(case)
    assert not result['selected_lighting_component_verified']
    assert result['status'] == 'input_context_missing'
    assert 'typed_current_requirement_route_required' in result['reasons']


def test_unused_reference_cannot_be_smuggled_into_sale_rent_plan(case):
    case[1].requirement_route.purpose = 'existing_sale_or_rent'
    result = evaluate(case)
    assert not result['selected_lighting_component_verified']
    assert 'applicable_separate_reference_purposes_required' in result['reasons']
