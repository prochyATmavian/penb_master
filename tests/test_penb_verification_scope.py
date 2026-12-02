"""Applicability and document readiness cannot fabricate method acceptance."""
from copy import deepcopy
import pytest
from pydantic import ValidationError
from backend import penb_verification_scope as scope, penb_assessment_calc as calc
from backend import penb_reference_calculation as references, penb_document
from backend.models import Document, Room
from backend.penb_project_adapter import compile_project
from backend.penb_assessment_models import Construction
from penb_examples import candidate
from test_epb_building import BASIS


@pytest.fixture(scope='module')
def minimum():
    doc = Document(id='scope-minimum', name='SYNTHETIC raised one-zone control', rooms=[
        Room(id='Z1', name='Source-declared zone', height=2.7,
             polygon=[(0, 0), (10, 0), (10, 8), (0, 8)], floor_boundary='outdoors')])
    cfg = candidate(doc)
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.include_sensitivity = False
    cfg.zone_coupling = 'uncoupled_iso52016'
    compiled = compile_project(doc, cfg)
    compiled['input_review'] = dict(features=dict(humidity=False), building_inputs=dict(
        complete=True, blockers=[], missing_parameters=[], conflicts=[]))
    return cfg, compiled


def test_real_minimum_compiler_has_no_irrelevant_ground_multizone_cooling_or_fan_gate(minimum):
    cfg, compiled = minimum
    before = compiled['actual'].model_dump_json()
    data = scope.report(cfg, compiled)
    rows = {r['id']: r for r in data['components']}
    assert data['physical']['single_zone_outdoor']
    for key in ['ground', 'interzone', 'cooling', 'mechanical_ventilation', 'humidity']:
        assert rows[key]['status'] == 'not_applicable'
    assert rows['thermal']['status'] == 'verified_component_for_declared_scope'
    assert rows['capacity']['status'] == 'verified_component_for_declared_scope'
    gaps = calc.verification_gaps(cfg, compiled)
    assert not {'ground', 'uem', 'humidity', 'pv', 'storage', 'thermal', 'capacity'} & {g['id'] for g in gaps}
    assert all('přílohy D' not in g['reason'] and 'všech zařízení' not in g['reason'] for g in gaps)
    assert all('dokončit ostatní podporované technologie' not in str(g).lower() for g in gaps)
    assert not data['calculation_methods_accepted'] and not data['can_issue']
    assert compiled['actual'].model_dump_json() == before


def test_generated_source_checked_reference_selection_does_not_need_redundant_cfg_map(minimum):
    cfg, compiled = minimum
    assert not cfg.reference_selections
    assert references.geometry_selections(compiled, cfg)
    assert next(r for r in scope.report(cfg, compiled)['components'] if r['id'] == 'reference_u')['status'] == 'verified_component_for_declared_scope'
    assert 'reference_u' not in {r['id'] for r in calc.verification_gaps(cfg, compiled)}


def test_forged_reference_audit_does_not_override_an_unsupported_physical_selection(minimum):
    cfg, original = minimum
    compiled = dict(original)
    compiled['reference_elements'] = deepcopy(original['reference_elements'])
    compiled['reference_elements'][0]['element_kind'] = 'unknown-wall'
    compiled['reference_value_audit'] = {'forged': dict(accepted=True, full_czech_penb_validated=True)}
    row = next(r for r in scope.report(cfg, compiled)['components'] if r['id'] == 'reference_u')
    assert row['status'] == 'method_evidence_missing'
    assert 'reference_u' in {r['id'] for r in calc.verification_gaps(cfg, compiled)}


def test_nonresidential_reference_recovery_stays_an_explicit_used_method_gap(minimum):
    cfg, compiled = minimum
    nonres = cfg.model_copy(deep=True)
    nonres.zones['Z1'].residential = False
    assert compiled['actual'].zones[0].reference_ventilation_recovery is None
    data = scope.report(nonres, compiled)
    row = next(r for r in data['components'] if r['id'] == 'reference_ventilation')
    assert row['status'] == 'method_evidence_missing' and row['applicability'] == 'present'
    gaps = {r['id']: r for r in calc.verification_gaps(nonres, compiled)}
    assert 'reference_ventilation' in gaps and '30 %' in gaps['reference_ventilation']['reason']
    assert next(r for r in scope.report(cfg, compiled)['components'] if r['id'] == 'reference_ventilation')['status'] == 'not_applicable'


@pytest.mark.parametrize('selected_feature', ['mechanical_ventilation', 'cooling_enabled'])
def test_standard_capacity_mapping_is_independent_of_the_selected_ventilation_or_control_branch(minimum, selected_feature):
    cfg, baseline = minimum
    doc = Document(id='capacity-scope-independent', name='SYNTHETIC capacity mapping control', rooms=[
        Room(id='Z1', name='One zone', height=2.7,
             polygon=[(0, 0), (10, 0), (10, 8), (0, 8)], floor_boundary='outdoors')])
    changed = cfg.model_copy(deep=True)
    setattr(changed.zones['Z1'], selected_feature, True)
    compiled = compile_project(doc, changed)
    before = [(s.capacity_j_m2k, s.mass_class) for s in baseline['actual'].zones[0].surfaces]
    after = [(s.capacity_j_m2k, s.mass_class) for s in compiled['actual'].zones[0].surfaces]
    assert after == before
    data = scope.report(changed, compiled)
    rows = {r['id']: r for r in data['components']}
    assert rows['capacity']['status'] == 'verified_component_for_declared_scope'
    assert rows['thermal']['status'] == 'method_evidence_missing'
    assert 'capacity' not in {r['id'] for r in calc.verification_gaps(changed, compiled)}
    assert not data['calculation_methods_accepted'] and not data['can_issue']


def test_reference_only_supply_profiles_are_reported_as_conditional_used_boundaries(minimum):
    from test_penb_supply_air import profile
    from backend.penb_assessment_models import Assessment
    cfg, _ = minimum
    doc = Document(id='reference-only-supply-scope', name='SYNTHETIC reference boundary control', rooms=[
        Room(id='Z1', name='One zone', height=2.7,
             polygon=[(0, 0), (10, 0), (10, 8), (0, 8)], floor_boundary='outdoors')])
    changed = cfg.model_copy(deep=True)
    changed.zones['Z1'].mechanical_ventilation = True
    baseline = compile_project(doc, changed)
    zone = baseline['actual'].zones[0]
    services = baseline['services']['zones']['Z1']
    changed.reference_ventilation_supply_profiles = {
        purpose: {'Z1': profile(zone.hours[744:], services['outdoor_flow_m3_h'], zid='Z1',
            role=purpose + '_reference', eta=0., unrecovered=services['infiltration_flow_m3_h'],
            supply_temperature_c=[h.temperature_c + 1 for h in zone.hours[744:]])}
        for purpose in ['classification', 'requirement']}
    changed = Assessment.model_validate(changed.model_dump(mode='json'))
    compiled = compile_project(doc, changed)
    assert compiled['actual'].zones[0].ventilation_supply_profile is None
    for purpose in ['classification', 'requirement']:
        reference = references.build_reference(compiled, changed, purpose=purpose, requirement_regime='existing_or_changed')
        assert reference['case'].zones[0].ventilation_supply_profile is not None
    data = scope.report(changed, compiled)
    assert data['physical']['actual_supply_air'] == 'absent'
    assert data['physical']['reference_supply_air'] == 'present'
    assert data['physical']['supply_air'] == 'present'
    supply = next(r for r in data['components'] if r['id'] == 'supply_air')
    assert supply['status'] == 'method_evidence_missing' and supply['applicability'] == 'present'
    assert 'podmíněná hranice' in supply['reason']
    assert 'supply_air' in {r['id'] for r in calc.verification_gaps(changed, compiled)}
    assert not data['calculation_methods_accepted'] and not data['can_issue']


@pytest.mark.parametrize('role', ['actual', 'reference_only'])
def test_parametric_passive_recovery_is_visible_for_its_own_role_without_claiming_a_prescribed_profile(minimum, role):
    from test_penb_passive_heat_recovery import bound_case, reference_settings
    from backend.penb_assessment_models import Assessment
    cfg, compiled = minimum
    changed = cfg.model_copy(deep=True)
    changed.zones['Z1'].mechanical_ventilation = True
    local = dict(compiled)
    if role == 'actual':
        # A validated bound physical case; the source component's numerical
        # oracles live in its own tests, not in this reporting selector.
        local['actual'] = bound_case()
    else:
        changed.reference_passive_balanced_heat_recovery = {
            purpose: {'Z1': reference_settings(residential=True, eta=0.)}
            for purpose in ['classification', 'requirement']}
        changed = Assessment.model_validate(changed.model_dump(mode='json'))
    data = scope.report(changed, local)
    assert data['physical']['actual_passive_heat_recovery'] == ('present' if role == 'actual' else 'absent')
    assert data['physical']['reference_passive_heat_recovery'] == ('present' if role == 'reference_only' else 'absent')
    assert data['physical']['passive_heat_recovery'] == 'present'
    assert data['physical']['supply_air'] == 'absent'  # distinct prescribed-series interface
    row = next(r for r in data['components'] if r['id'] == 'passive_balanced_heat_recovery')
    assert row['applicability'] == 'present'
    if role == 'actual':
        # This reporting-only fixture injects a different bound case while
        # leaving the old compiled configuration identity in place. The new
        # actual proof identifies that exact stale context before its method.
        assert row['status']=='input_context_missing'
        assert data['actual_ventilation_acceptance']['reasons'][0]['code']=='stale_compiled_configuration'
    else:
        assert row['status']=='method_evidence_missing'
    assert 'passive_balanced_heat_recovery' in {r['id'] for r in calc.verification_gaps(changed, local)}
    assert not data['calculation_methods_accepted'] and not data['can_issue']


def test_physical_layer_alternative_remains_distinct_from_verified_standard_mapping(minimum):
    cfg, compiled = minimum
    changed = cfg.model_copy(deep=True)
    changed.constructions['wall'] = Construction(u_w_m2k=.8, capacity_input=dict(
        method='physical_layers_alternative', source_basis=BASIS, mass_class='D',
        layers=[dict(id='declared-layer', thickness_m=.18, density_kg_m3=1000,
                     specific_heat_j_kgk=1000, basis=BASIS)]))
    row = next(r for r in scope.report(changed, compiled)['components'] if r['id'] == 'capacity')
    assert row['status'] == 'method_evidence_missing'
    assert 'capacity' in {r['id'] for r in calc.verification_gaps(changed, compiled)}


def test_multiple_independent_zones_do_not_use_an_interzonal_operator(minimum):
    cfg, compiled = minimum
    other = compiled['actual'].zones[0].model_copy(deep=True)
    other.id = 'Z2'
    actual = compiled['actual'].model_copy(update=dict(zones=[compiled['actual'].zones[0], other]))
    changed = cfg.model_copy(deep=True)
    changed.zones['Z2'] = changed.zones['Z1'].model_copy(deep=True)
    local = dict(compiled, actual=actual)
    data = scope.report(changed, local)
    assert data['physical']['interzone'] == 'absent'
    assert not data['physical']['single_zone_outdoor']
    row = next(r for r in calc.verification_gaps(changed, local) if r['id'] == 'thermal')
    assert 'nejsou použity' in row['reason'] and 'přílohy D' not in row['reason']
    assert 'Vícezónové případy' not in row['acceptance_criteria']


def test_reference_shading_distinguishes_a_solid_computational_door_from_real_glazing():
    from backend.models import Opening
    doc = Document(id='scope-door', name='SYNTHETIC door scope', rooms=[
        Room(id='Z1', name='Source-declared zone', height=2.7,
             polygon=[(0, 0), (10, 0), (10, 8), (0, 8)], floor_boundary='outdoors',
             openings=[Opening(id='door', kind='door', wall=0, offset=1, width=.9, height=2.1, sill=0)])])
    cfg = candidate(doc)
    cfg.reference_blind_control = 'legacy_uncontrolled'
    plain = compile_project(doc, cfg)
    assert scope.report(cfg, plain)['physical']['glazing'] == 'absent'
    assert 'reference_shading' not in {r['id'] for r in calc.verification_gaps(cfg, plain)}
    cfg.constructions['door'] = Construction(kind='door', u_w_m2k=1.4, capacity_j_m2k=0,
        glazing_optics=dict(source_basis=BASIS, glass_solar_transmittance=.5, glazing_fraction=.8))
    glass = compile_project(doc, cfg)
    assert scope.report(cfg, glass)['physical']['glazing'] == 'present'
    assert 'reference_shading' in {r['id'] for r in calc.verification_gaps(cfg, glass)}


def test_untyped_or_missing_physical_context_does_not_create_verified_component(minimum):
    cfg, compiled = minimum
    for raw in [{}, dict(actual=compiled['actual'].model_dump(mode='json')),
                dict(actual={'zones': [], 'can_issue': True})]:
        data = scope.report(cfg, raw)
        assert not data['physical']['physical_input_known']
        assert all(r['status'] != 'verified_component_for_declared_scope' for r in data['components'])
        assert not data['calculation_methods_accepted']


@pytest.mark.parametrize('values', [dict(ground=False), dict(physical_input_known='yes'),
                                     dict(single_zone_outdoor=1), dict(zone_count=True),
                                     dict(ground='not_needed')])
def test_low_level_scope_rejects_coerced_or_unknown_declarations(values):
    with pytest.raises(ValidationError):
        scope.Scope(**values)


def test_working_document_readiness_is_not_method_acceptance_or_specialist_availability():
    rows = [dict(id=k, data_available=k != 'K', calculation_validated=False) for k in 'ABCDEFGHIJK']
    data = scope.document_readiness(rows)
    assert data['can_render_complete_working_document']
    assert data['calculation_acceptance_status'] == 'not_established_for_complete_used_method_chain'
    assert not data['data_completeness_is_method_acceptance'] and not data['specialist_required_for_working_document']
    for id_ in 'ABCDEFGHIJ':
        partial = deepcopy(rows)
        next(r for r in partial if r['id'] == id_)['data_available'] = False
        assert not scope.document_readiness(partial)['can_render_complete_working_document']
    invalid = deepcopy(rows)
    invalid[0]['data_available'] = 'true'
    assert not scope.document_readiness(invalid)['can_render_complete_working_document']
    assert not scope.document_readiness(rows + [rows[0]])['can_render_complete_working_document']


def test_actual_document_mapper_exposes_descriptive_status_and_refuses_forged_method_flags():
    from test_penb_equipment_metadata import configuration, complete, report, validate
    from backend.penb_requirements import Route
    raw = complete(configuration())
    cfg = validate(raw)
    cfg.requirement_route = Route(method='CZ264:2024-explicit-requirement-route', source_basis=BASIS,
                                 purpose='existing_sale_or_rent', exemptions_claimed=False)
    result = report(raw)
    result.update(envelope_actual=dict(area_m2=231.8), can_generate_complete_unsigned_penb=True,
                  calculation_methods_accepted=True)
    doc = penb_document.prepare(result, cfg)
    assert all(row['calculation_status'] == 'not_applicable' for row in doc['sections'] if row['id'] in ['A', 'J', 'K'])
    assert not doc['can_generate_complete_unsigned_penb'] and not doc['can_issue']
    assert not doc['can_render_complete_working_document']  # no fake sectionE/H data
    assert doc['complete_unsigned_penb_requires_proven_applicable_methods']


def test_prepare_uses_explicit_configuration_argument_only_when_saved_configuration_is_absent():
    from test_penb_equipment_metadata import configuration, complete, report, validate
    raw = complete(configuration())
    result = report(raw)
    result['envelope_actual'] = dict(area_m2=231.8)
    del result['configuration']
    before = deepcopy(result)
    doc = penb_document.prepare(result, validate(raw))
    assert next(r for r in doc['sections'] if r['id'] == 'G')['data_available']
    assert result == before and 'configuration' not in result


def test_prepare_does_not_replace_present_configuration_or_mutate_saved_result(monkeypatch):
    from test_penb_equipment_metadata import configuration, complete, report, validate
    from backend import penb_protocol_acceptance
    raw = complete(configuration())
    result = report(raw)
    result['envelope_actual'] = dict(area_m2=231.8)
    different = deepcopy(raw)
    different['document_data']['equipment_metadata']['generators'][0]['nominal_output_kw'] = 9.
    before = deepcopy(result)
    real_mapper = penb_protocol_acceptance.systems_table
    mapped = []
    def observing_mapper(data):
        assert data['configuration'] is result['configuration']
        table = real_mapper(data)
        mapped.append(table['services'][0]['nominal_output_kw'])
        return table
    monkeypatch.setattr(penb_protocol_acceptance, 'systems_table', observing_mapper)
    penb_document.prepare(result, validate(different))
    assert mapped == [8.] and result == before
