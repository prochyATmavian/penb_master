"""Independent arithmetic and source binding for ČSN 73 0540-2 §5.2.12."""
import hashlib

import pytest

from backend import penb_ground_floor_requirement as floor_check


SOURCE_BYTES = b'{"source":"synthetic floor project, soil and insulation section"}'
BASIS = dict(title='Synthetic floor design', edition='Test fixture', locator='All ground-floor inputs',
    sha256=hashlib.sha256(SOURCE_BYTES).hexdigest())


def check(*, extent=1., edge_u=.28, arrangement='a_vertical_connected', humidity=None):
    return floor_check.FloorCheck(element_ids=['floor'], source_basis=BASIS,
        design_relative_humidity_percent=50 if humidity is None else 95,
        design_dew_point_c=9 if humidity is None else 23, humidity_design=humidity,
        edge_zone=None if extent is None else dict(maximum_construction_u_w_m2k=edge_u,
            source_basis=BASIS, sections=[dict(arrangement=arrangement,
                perimeter_length_m=80, minimum_extent_m=extent)]))


def condensation_proof(context, *, kind='drainage', source_basis=BASIS):
    protection = dict(kind=kind, description='Posouzený detail odděluje kondenzát od citlivých vrstev.',
        source_basis=source_basis)
    if kind == 'drainage':
        protection['drainage_destination'] = 'Odvod do schválené jímky dle výkresu.'
    else:
        protection['adjacent_structures_or_documented_absence'] = 'Hydroizolačně oddělený sousední sokl.'
    return dict(context_sha256=context,
        equation_10_unattainable=dict(description='Projektový detail dokládá nepřekročitelnou výšku vrstvy.',
            source_basis=source_basis),
        function_under_surface_condensation=dict(description='Posouzené vrstvy zachovávají funkci při povrchovém ovlhčení.',
            source_basis=source_basis), protection=protection)


@pytest.mark.parametrize('arrangement,extent,u_ground,edge_u,passes', [
    ('a_vertical_connected', 1., .14, .28, True),
    ('a_vertical_connected', .99, .14, .28, False),
    ('b_external_horizontal_connected', 1., .14, .28, True),
    ('c_internal_horizontal_connected', 1., .14, .28, True),
    ('d_without_continuity', 1.99, .14, .28, False),
    ('d_without_continuity', 2., .14, .28, True),
    ('a_vertical_connected', 1., .15, .28, False),
    ('a_vertical_connected', 1., .14, .31, False),
])
def test_recommended_limit_needs_both_local_insulation_and_whole_ground_flux(arrangement, extent, u_ground, edge_u, passes):
    result = floor_check.evaluate(check(extent=extent, edge_u=edge_u, arrangement=arrangement),
        full_u=.32, indoor_c=20, outdoor_c=-12, steady_u=u_ground, exposed_perimeter_m=80)
    assert result['eq9_adjusted_u_w_m2k'] == pytest.approx(u_ground * 32 / 15)
    assert result['comparisons']['recommended'] == dict(limit_u_w_m2k=.30,
        full_floor_passes=False, perimeter_option_passes=passes, passes=passes)
    assert result['comparisons']['required']['passes'] is True


@pytest.mark.parametrize('indoor,used', [(11., 13.1), (18., 18.), (29., 25.3)])
def test_eq9_clamps_only_its_design_temperature(indoor, used):
    result = floor_check.evaluate(check(), full_u=.32, indoor_c=indoor, outdoor_c=-12,
        steady_u=.14, exposed_perimeter_m=80)
    assert result['design_indoor_used_in_eq9_c'] == used
    assert result['eq9_adjusted_u_w_m2k'] == pytest.approx(.14*(used+12)/(used-5))
    expected_required = {11.: .79, 18.: .45, 29.: .34}[indoor]
    assert result['comparisons']['required']['limit_u_w_m2k'] == expected_required


def test_full_floor_needs_no_ground_flux_and_edge_cannot_omit_part_of_perimeter():
    full = floor_check.evaluate(check(extent=None), full_u=.299, indoor_c=20, outdoor_c=-12)
    assert full['comparisons']['recommended']['passes'] is True
    assert full['eq9_adjusted_u_w_m2k'] is None
    with pytest.raises(ValueError, match='celého exponovaného obvodu'):
        floor_check.evaluate(check(), full_u=.32, indoor_c=20, outdoor_c=-12,
            steady_u=.14, exposed_perimeter_m=81)


def test_humidity_check_uses_adjacent_soil_and_its_own_design_air_temperature():
    result = floor_check.evaluate(check(extent=None, humidity=dict(indoor_air_temperature_c=24,
        adjacent_ground_temperature_c=5, source_basis=BASIS)), full_u=.20, indoor_c=25, outdoor_c=-12)
    assert result['humidity_check']['eq10_limit_u_w_m2k'] == pytest.approx(.8/(.25*19))
    assert result['comparisons']['required']['limit_u_w_m2k'] == .34
    assert result['comparisons']['required']['passes_without_humidity_check'] is True
    assert result['comparisons']['required']['full_floor_passes'] is False
    assert result['comparisons']['required']['passes'] is False
    assert result['comparisons']['recommended']['limit_u_w_m2k'] == .30


@pytest.mark.parametrize('kind', ['drainage', 'no_adverse_effect'])
@pytest.mark.parametrize('actual_u,accepted,route', [
    (.16, True, 'equation_10'),
    (.30, True, 'documented_condensation_alternative'),
    (.37, False, 'not_satisfied'),
])
def test_condensation_alternative_requires_basic_u_and_retains_the_equation_10_result(kind, actual_u, accepted, route):
    context = '1' * 64
    assessment = check(extent=None, humidity=dict(indoor_air_temperature_c=24, adjacent_ground_temperature_c=5,
        source_basis=BASIS, condensation_alternative=condensation_proof(context, kind=kind)))
    result = floor_check.evaluate(assessment, full_u=actual_u, indoor_c=24, outdoor_c=-12,
        condensation_context_sha256=context)
    assert result['comparisons']['required']['passes'] is accepted
    assert result['humidity_check']['acceptance_route'] == route
    assert result['humidity_check']['eq10_passes'] is (actual_u == .16)
    assert result['full_floor_maximum_construction_u_w_m2k'] == actual_u


def test_condensation_alternative_needs_all_findings_and_matching_design():
    proof = condensation_proof('1' * 64)
    missing = {key: value for key, value in proof.items() if key != 'function_under_surface_condensation'}
    with pytest.raises(ValueError, match='function_under_surface_condensation'):
        floor_check.CondensationAlternative.model_validate(missing)
    with pytest.raises(ValueError, match='drainage_destination'):
        floor_check.CondensationAlternative.model_validate({**proof,
            'protection': {**proof['protection'], 'drainage_destination': '     '}})
    assessment = check(extent=None, humidity=dict(indoor_air_temperature_c=24, adjacent_ground_temperature_c=5,
        source_basis=BASIS, condensation_alternative=proof))
    with pytest.raises(ValueError, match='nesouhlasí s aktuální skladbou'):
        floor_check.evaluate(assessment, full_u=.30, indoor_c=24, outdoor_c=-12,
            condensation_context_sha256='2' * 64)


def test_condensation_alternative_and_statutory_component_limit_are_separate():
    from backend import penb_requirements

    context = '1' * 64
    assessment = check(humidity=dict(indoor_air_temperature_c=24, adjacent_ground_temperature_c=5,
        source_basis=BASIS, condensation_alternative=condensation_proof(context)))
    result = floor_check.evaluate(assessment, full_u=.32, indoor_c=24, outdoor_c=-12,
        steady_u=.14, exposed_perimeter_m=80, condensation_context_sha256=context)
    assert result['humidity_check']['condensation_exception_applied']
    assert result['comparisons']['recommended']['perimeter_option_passes']
    route = penb_requirements.Route(method='CZ264:2024-explicit-requirement-route', purpose='major_change',
        exemptions_claimed=False, source_basis=BASIS,
        change=dict(source_basis=BASIS, original_energy_reference_area_m2=100, resulting_energy_reference_area_m2=100),
        changed_requirements=dict(source_basis=BASIS, all_changed_items_included=True,
            changed_element_ids=['floor'], changed_system_ids=[], systems=[], elements=[dict(id='floor',
                actual_u_w_m2k=.32, reference_u_w_m2k=.30, actual_basis=BASIS, reference_basis=BASIS)]))
    statutory = penb_requirements.calculate(route, {})['branches'][2]['checks'][0]
    assert statutory['actual'] == .32 and statutory['maximum'] == .30
    assert statutory['satisfied'] is False


def test_project_ground_check_uses_native_soil_and_binds_the_original_source(tmp_path, monkeypatch):
    from backend import penb_assessment, penb_assessment_calc, penb_project_adapter, store
    from backend.models import Document, Room
    from backend.penb_assessment_models import PreviewRequest
    from backend.penb_envelope import DesignConditions
    from penb_examples import candidate
    from test_penb_ground import slab

    monkeypatch.setattr(store, 'DATA', tmp_path)
    doc = Document(id='ordinary-floor-on-ground', name='Synthetic 20 × 20 m slab', rooms=[Room(
        id='zone', name='Heated room', height=3, floor_boundary='ground',
        polygon=[(0, 0), (20, 0), (20, 20), (0, 20)])], evidence=[
        dict(id='design', filename='design.json', kind='document', sha256=BASIS['sha256'])])
    path = tmp_path/'evidence'/doc.id/'design'/'design.json'
    path.parent.mkdir(parents=True)
    path.write_bytes(SOURCE_BYTES)
    cfg = candidate(doc)
    cfg.constructions['floor'].u_w_m2k = .32
    cfg.ground_slabs = {'zone': slab(method='ISO-13370:2017-slab-annex-D-edge-insulation',
        source_basis=BASIS, area_m2=400, exposed_perimeter_m=80, ground_conductivity_w_mk=1,
        interior_surface_resistance_m2k_w=.17, hourly_interior_surface_resistance_m2k_w=1/5.83,
        exterior_surface_resistance_m2k_w=.04,
        floor_resistance_m2k_w=1/.32-.17-.04, perimeter_bridge_w_mk=0,
        edge_insulation=[dict(source_basis=BASIS, orientation='vertical', thickness_m=.05,
            conductivity_w_mk=.035, width_or_depth_m=1., small_compared_to_building_width_confirmed=True,
            junction_psi_already_includes_this_insulation=False)])}
    unbound = penb_project_adapter.compile_project(doc, cfg)
    floor_id = next(row['id'] for row in unbound['envelope'] if row['boundary']=='Ground')
    assessment = check().model_copy(update={'element_ids': [floor_id]})
    cfg.envelope_design = DesignConditions(source_basis=BASIS, outdoor_temperature_c=-12,
        zone_temperatures_c={'zone': 20}, ground_floor_checks={'floor': assessment})
    compiled = penb_project_adapter.compile_project(doc, cfg)
    result = compiled['ground_floor_construction_checks']['floor']
    assert result['steady_ground_u_w_m2k'] == pytest.approx(.12446195549)
    assert result['actual_soil_conductivity_w_mk'] == 1
    assert result['comparisons']['recommended']['perimeter_option_passes'] is True
    assert result['statutory_requirement_comparison_changed'] is False
    envelope = penb_assessment_calc.envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    standardized = next(row['u_assessed_w_m2k'] for row in envelope['elements'] if row['id']==floor_id)
    assert standardized == pytest.approx(.17428218907)
    preview = penb_assessment.preview(doc, PreviewRequest(revision=doc.revision, configuration=cfg))
    assert preview['ground_floor_construction_checks']['floor'] == result
    section = assessment.edge_zone.sections[0]
    section.arrangement = 'c_internal_horizontal_connected'
    with pytest.raises(ValueError, match='neodpovídá fyzickému detailu'):
        penb_project_adapter.compile_project(doc, cfg)
    section.arrangement = 'a_vertical_connected'
    path.write_bytes(b'changed source bytes')
    with pytest.raises(ValueError, match='chybí původní podklad kontroly podlahy'):
        penb_project_adapter.compile_project(doc, cfg)
    path.write_bytes(SOURCE_BYTES)
    humidity_check = check(extent=None, humidity=dict(indoor_air_temperature_c=24,
        adjacent_ground_temperature_c=5, source_basis=BASIS)).model_copy(update={'element_ids': [floor_id]})
    cfg.envelope_design.zone_temperatures_c['zone'] = 24
    cfg.envelope_design.ground_floor_checks['floor'] = humidity_check
    context = penb_project_adapter.compile_project(doc, cfg)['ground_floor_construction_checks']['floor'][
        'humidity_check']['condensation_context_sha256']
    humidity_check.humidity_design.condensation_alternative = floor_check.CondensationAlternative.model_validate(
        condensation_proof(context, source_basis={**BASIS, 'sha256': 'e' * 64}))
    with pytest.raises(ValueError, match='chybí původní podklad kontroly podlahy'):
        penb_project_adapter.compile_project(doc, cfg)
    humidity_check.humidity_design.condensation_alternative = floor_check.CondensationAlternative.model_validate(
        condensation_proof(context))
    accepted = penb_project_adapter.compile_project(doc, cfg)['ground_floor_construction_checks']['floor']
    assert accepted['humidity_check']['acceptance_route'] == 'documented_condensation_alternative'
    cfg.envelope_design.zone_temperatures_c['zone'] = 25
    with pytest.raises(ValueError, match='nesouhlasí s aktuální skladbou'):
        penb_project_adapter.compile_project(doc, cfg)


def test_nonuniform_check_uses_actual_ground_packages_for_the_complete_domain(monkeypatch):
    from backend import penb_ground_numerical_domain, penb_measures_proposals, penb_project_adapter
    from backend.penb_assessment_models import Assessment
    from backend.penb_envelope import DesignConditions
    from test_penb_ground_numerical_domain import packages, setup

    # Original-byte validation is exercised separately. The existing numerical
    # fixture declares synthetic source hashes as part of the physical input.
    monkeypatch.setattr(penb_measures_proposals, '_original_sources', lambda *_: [])
    doc, cfg, plain, domains = setup(True)
    prepared = penb_ground_numerical_domain.prepare_contexts(doc, cfg, domains,
        include_complete_physical_input=True)
    raw = cfg.model_dump(mode='json')
    raw.update(numerical_ground_domains_by_role=prepared['numerical_ground_domains_by_role'],
        ground_property_packages_by_role=packages(prepared))
    cfg = Assessment.model_validate(raw)
    ids = [row['id'] for row in plain['envelope'] if row['boundary']=='Ground']
    assessment = check().model_copy(update={'element_ids': ids})
    assessment.edge_zone.sections[0].perimeter_length_m = 40.
    cfg.envelope_design = DesignConditions(source_basis=BASIS, outdoor_temperature_c=-12,
        zone_temperatures_c={zone.id: 20 for zone in plain['actual'].zones},
        ground_floor_checks={'domain-floor': assessment})
    result = penb_project_adapter.compile_project(doc, cfg)['ground_floor_construction_checks']['domain-floor']
    assert result['steady_ground_u_w_m2k'] == pytest.approx(.20)
    assert result['actual_soil_conductivity_w_mk'] == 1.5
    assert result['area_m2'] == pytest.approx(sum(row['area_m2'] for row in plain['envelope'] if row['id'] in ids))
    assert result['comparisons']['recommended']['passes'] is False
    assessment.element_ids = ids[:-1]
    with pytest.raises(ValueError, match='všechny prvky jedné fyzické podlahy'):
        penb_project_adapter.compile_project(doc, cfg)
