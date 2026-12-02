"""A whole curtain-wall assessment with separate statutory reference parts."""
import hashlib
import math

import pytest

from backend import epb_building, penb_changed_requirement_binding, penb_protocol_acceptance, penb_reference_calculation
from backend import penb_climate, penb_requirements, penb_solar, source_data, store
from backend.models import Document, Opening, Room
from backend.penb_assessment_calc import envelope_indicator
from backend.penb_assessment_models import Construction, GlazingOptics, ReferenceGlazingOptics
from backend.penb_curtain_wall import CurtainWall, CurtainWallUCalculation, NetGlassRectangle, technical_limits
from backend.penb_envelope import DesignConditions
from backend.penb_exchange import geometry_exchange
from backend.penb_project_adapter import compile_project
from backend.penb_solar_acceptance import SolarEvidence
from backend.penb_solar_weather import DistantShading, RectangularWindowShading
from backend.penb_thermal_bridge_inventory import Inventory
from penb_examples import candidate


@pytest.mark.parametrize('fraction,tilt,temperature,expected', [
    (.50, 90., 20., (.50, .85, .70, .60)),
    (.5001, 90., 20., (.5001, 1.00006, .7001, .60008)),
    (.40, 60., 20., (.40, .73, .60, .52)),
    (.40, 59.999, 20., (.60, 1.06, .80, .68)),
    (.90, 45., 20., (1.10, 1.36, 1.30, 1.08)),
    (.40, 45., 15., (.60, 1.50, 1.20, .99)),
    (.40, 45., 24., (.60, .85, .80, .68)),
])
def test_curtain_wall_table_1a_thresholds(fraction, tilt, temperature, expected):
    limits = technical_limits(.55, fraction, tilt, temperature)
    assert tuple(limits[key] for key in ('normative_f_w', 'required_u_w_m2k',
        'recommended_u_w_m2k', 'target_u_w_m2k')) == pytest.approx(expected)


@pytest.fixture
def mixed_curtain_wall(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(source_data, 'inventory', lambda _: [])
    # 120 m² exterior facade and 60 m² of openings force the statutory glazing cap.
    doc = Document(id='curtain-wall-fixture', name='Synthetic mixed curtain wall', rooms=[
        Room(id='room', name='Office', polygon=[(0., 0.), (10., 0.), (10., 10.), (0., 10.)],
            height=3., floor_boundary='outdoors', openings=[
                Opening(id='module-pane', wall=0, offset=2., width=6., height=2., sill=.5),
                *[Opening(id=f'plain-window-{wall}', wall=wall, offset=1., width=8., height=2., sill=.5)
                  for wall in (1, 2, 3)],
            ])])
    source = tmp_path / 'evidence' / doc.id / 'module' / 'assembly.txt'
    source.parent.mkdir(parents=True)
    raw = b'Synthetic installed assembly: area 30 m2; translucent 12 m2; component H 5.4 and 11.7 W/K.'
    source.write_bytes(raw)
    sha256 = hashlib.sha256(raw).hexdigest()
    doc.evidence = [dict(id='module', filename=source.name, kind='document', pages=1, sha256=sha256)]
    basis = dict(title='Synthetic documented mixed module', edition='Test fixture v1', sha256=sha256,
        locator='Actual installed module, allocation of internal interfaces and design temperature')
    pane = next(row for row in geometry_exchange(doc)['audit']['openings'] if row['area_m2'] == pytest.approx(12.))
    host_id = pane['parent_surface']
    cfg = candidate(doc)
    cfg.envelope_design = DesignConditions(source_basis=basis, outdoor_temperature_c=-12.,
        zone_temperatures_c={'room': 20.})
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.curtain_walls = {host_id: CurtainWall(whole_u_w_m2k=.57, total_module_area_m2=30.,
        translucent_module_area_m2=12., installed_tilt_deg=90., module_source_basis=basis,
        assembly_interfaces_included=True, building_junctions_excluded=True,
        part_conductances_w_k={host_id: 5.4, pane['source_opening']: 11.7})}
    return doc, cfg, basis, source


def solver_module_conductance(case, part_ids):
    surfaces = [surface for zone in case.zones for surface in zone.surfaces if surface.id in part_ids]
    assert len(surfaces) == 2
    conductances = []
    for surface in surfaces:
        films = .13 + .04 if surface.kind == 'window' else 1. / (2.5 + 5.13) + 1. / (20. + 4.14)
        conductances.append(surface.area_m2 / (surface.resistance_m2k_w + films))
    return sum(conductances)


def test_mixed_curtain_wall_conserves_physical_and_reference_conductance_and_f(mixed_curtain_wall):
    doc, cfg, _, _ = mixed_curtain_wall
    original = (doc.model_dump_json(), cfg.model_dump_json())
    compiled = compile_project(doc, cfg)
    parts = {row['curtain_wall']['part_kind']: row for row in compiled['envelope'] if 'curtain_wall' in row}
    assert parts.keys() == {'opaque', 'translucent'}
    group_ids = {row['curtain_wall']['id'] for row in parts.values()}
    group_id, = group_ids
    assert group_id.startswith('cw_')
    assert sum(row['area_m2'] for row in parts.values()) == pytest.approx(30.)
    assert sum(row['curtain_wall']['part_conductance_w_k'] for row in parts.values()) == pytest.approx(17.1)
    assert parts['opaque']['curtain_wall']['part_u_w_m2k'] == pytest.approx(.30)
    assert parts['translucent']['curtain_wall']['part_u_w_m2k'] == pytest.approx(.975)

    actual = envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    part_ids = {row['id'] for row in parts.values()}
    assert solver_module_conductance(compiled['actual'], part_ids) == pytest.approx(17.1)
    assert sum(row['htr_w_k'] for row in actual['elements'] if row['id'] in part_ids) == pytest.approx(17.1)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    for role, opaque, translucent, expected_h in [('classification', .21, .98, 15.54),
            ('requirement', .30, 1.40, 22.20)]:
        ref = refs[role]
        ratio = ref['audit']['facade_area_ratio']
        assert ratio['vertical_facade_area_m2'] == pytest.approx(120.)
        assert ratio['vertical_glazing_area_m2'] == pytest.approx(60.)
        assert ratio['glazing_to_facade_ratio'] == pytest.approx(.50)
        values = ref['audit']['reference_value_audit']
        assert values[parts['opaque']['id']]['required_un20_w_m2k'] == pytest.approx(.30)
        assert values[parts['translucent']['id']]['required_un20_w_m2k'] == pytest.approx(1.50)
        assert ref['limits'][parts['opaque']['id']] == pytest.approx(opaque)
        assert ref['limits'][parts['translucent']['id']] == pytest.approx(translucent)
        assert solver_module_conductance(ref['case'], part_ids) == pytest.approx(expected_h)
        env_ref = envelope_indicator(compiled, ref['case'], configuration=cfg, reference_u=ref['limits'],
            reference_bridge_delta_u=ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k'], reference_purpose=role)
        assert sum(row['htr_w_k'] for row in env_ref['elements'] if row['id'] in part_ids) == pytest.approx(expected_h)
        protocol = penb_protocol_acceptance.envelope_table(dict(configuration=cfg.model_dump(mode='json'),
            envelope_actual=actual, envelope_reference=env_ref, reference_value_audit=values))
        summary, = [row for row in protocol['rows'] if row['id'] == group_id]
        assert not part_ids.intersection(row['id'] for row in protocol['rows'])
        assert {row['id'] for row in summary['curtain_wall_parts']} == part_ids
        assert summary['area_m2'] == pytest.approx(30.)
        assert summary['area_m2'] * summary['construction_u_w_m2k'] == pytest.approx(17.1)
        assert summary['area_m2'] * summary['reference_construction_u_w_m2k'] == pytest.approx(expected_h)
        assert summary['required_un20_w_m2k'] == pytest.approx(.73)
        assert not summary['missing_fields']
    assert (doc.model_dump_json(), cfg.model_dump_json()) == original


def test_changed_element_compares_the_complete_curtain_wall_with_its_recommended_limit(mixed_curtain_wall):
    doc, cfg, basis, _ = mixed_curtain_wall
    compiled = compile_project(doc, cfg)
    part = next(row for row in compiled['envelope'] if 'curtain_wall' in row)
    group_id = part['curtain_wall']['id']
    cfg.requirement_route = penb_requirements.Route(method='CZ264:2024-explicit-requirement-route',
        purpose='major_change', exemptions_claimed=False, source_basis=basis,
        change=dict(source_basis=basis, original_energy_reference_area_m2=100., resulting_energy_reference_area_m2=100.),
        changed_requirements=dict(source_basis=basis, all_changed_items_included=True,
            changed_element_ids=[group_id], changed_system_ids=[], systems=[],
            elements=[dict(id=group_id, actual_u_w_m2k=.57, reference_u_w_m2k=.60,
                actual_basis=basis, reference_basis=basis)]))
    ref = penb_reference_calculation.build_reference(compiled, cfg, purpose='requirement',
        requirement_regime='existing_or_changed', selection_policy=cfg.reference_selection_policy)
    assert not penb_changed_requirement_binding.reasons(cfg, compiled, ref, doc)
    statutory = penb_requirements.calculate(cfg.requirement_route, {})['branches'][2]
    check, = statutory['checks']
    assert statutory['satisfied'] is True
    assert check['actual'] == pytest.approx(.57) and check['maximum'] == pytest.approx(.60)

    changed = cfg.requirement_route.changed_requirements
    changed.elements[0].reference_u_w_m2k = .73
    assert any('doporučenou hodnotou pro celý LOP' in problem
        for problem in penb_changed_requirement_binding.reasons(cfg, compiled, ref, doc))
    changed.elements[0].id = part['id']
    changed.changed_element_ids = [part['id']]
    assert any('ID celé sestavy' in problem for problem in penb_changed_requirement_binding.reasons(cfg, compiled, ref, doc))


def test_curtain_wall_rejects_altered_original_assembly_source(mixed_curtain_wall):
    doc, cfg, _, source = mixed_curtain_wall
    source.write_bytes(b'Changed source bytes.')
    with pytest.raises(ValueError, match='chybí původní podklad prostupu'):
        compile_project(doc, cfg)


def calculation(method, system, area_terms, linear_terms=()):
    return CurtainWallUCalculation(method=method, system=system,
        area_terms={f'area-{i}': dict(kind=kind, area_m2=area, u_w_m2k=u)
            for i, (kind, area, u) in enumerate(area_terms)},
        linear_terms={f'linear-{i}': dict(kind=kind, length_m=length, psi_w_mk=psi)
            for i, (kind, length, psi) in enumerate(linear_terms)})


def test_iso_tr_52022_2_annex_c_component_example():
    case = calculation('component', 'stick', [
        ('mullion', .165, 2.2), ('transom', .1725, 1.9), ('frame', .3264, 2.4),
        ('glazing', .8811, 1.2), ('glazing', 1.2075, 1.2), ('panel', 1.2075, .46),
    ], [
        ('mullion_frame', 2.10, .07), ('transom_frame', 2.30, .07),
        ('frame_glazing', 3.76, .11), ('mullion_glazing', 2.10, .17), ('transom_glazing', 2.30, .17),
        ('mullion_panel', 2.10, .18), ('transom_panel', 2.30, .18),
    ])
    result = case.result(3.96)
    assert result['area_conductance_w_k'] == pytest.approx(4.53588)
    assert result['linear_conductance_w_k'] == pytest.approx(2.26160)
    assert result['whole_conductance_w_k'] == pytest.approx(6.79748)
    assert round(result['whole_u_w_m2k'], 2) == 1.72


def test_iso_tr_52022_2_annex_d_single_area_example():
    case = calculation('single_area', 'structural_sealant_glazing', [
        ('thermal_joint', .13, 9.97), ('thermal_joint', .13, 9.97),
        ('thermal_joint', .21, 9.71), ('thermal_joint', .11, 9.66),
        ('panel', 1.56, .37), ('glazing', 3.11, 1.40),
    ])
    result = case.result(5.25)
    assert result['whole_conductance_w_k'] == pytest.approx(10.6251)
    assert round(result['whole_conductance_w_k'], 2) == 10.63
    assert round(result['whole_u_w_m2k'], 1) == 2.0


def test_equivalent_single_area_and_linear_conventions_preserve_negative_residual():
    # Joint zone: 0.5 m² glass + 0.5 m² panel, H = 0.8 W/K.
    # Their reference H is 0.9 W/K, so the 2 m length has ψ = −0.05 W/(m·K).
    area = calculation('single_area', 'stick', [
        ('glazing', 2., 1.5), ('panel', 1., .3), ('thermal_joint', 1., .8)])
    linear = calculation('single_linear', 'stick', [('glazing', 2.5, 1.5), ('panel', 1.5, .3)],
        [('thermal_joint', 2., -.05)])
    assert area.result(4.)['whole_conductance_w_k'] == pytest.approx(4.1)
    assert linear.result(4.)['whole_conductance_w_k'] == pytest.approx(4.1)
    with pytest.raises(ValueError, match='neodpovídá celkové ploše'):
        linear.result(5.)
    area.linear_terms = linear.linear_terms
    with pytest.raises(ValueError, match='zahrnuje okraje'):
        area.result(4.)


@pytest.mark.parametrize('method', ['single_area', 'single_linear'])
def test_documented_joint_flow_is_used_once_in_the_envelope_and_part_f(mixed_curtain_wall, method):
    doc, cfg, basis, module_source = mixed_curtain_wall
    host_id, = cfg.curtain_walls
    report = module_source.parent.parent / 'joint-detail' / 'joint.txt'
    report.parent.mkdir()
    content = b'Synthetic adiabatic detail: 17.375 W at a 20 K temperature difference.'
    report.write_bytes(content)
    report_sha = hashlib.sha256(content).hexdigest()
    doc.evidence.append(dict(id='joint-detail', filename=report.name, kind='document', pages=1, sha256=report_sha))
    report_basis = dict(basis, sha256=report_sha, locator='Numerical detail and projected areas')
    # The same 4 m installed joint has a 1 m² projected footprint. In the
    # linear method this footprint is allocated 0.75 m² to glass and 0.25 m² to the panel.
    area_method = method == 'single_area'
    glass, panel = (11.5, 17.5) if area_method else (12.25, 17.75)
    detail_glass, detail_panel = (.5, .75) if area_method else (.6875, .8125)
    dimensions = (dict(model_joint_area_m2=.25, installed_joint_area_m2=1.) if area_method
                  else dict(model_length_m=1., installed_length_m=4.))
    flow = dict(source_basis=report_basis, source_method='iso10211_iso10077_2_2d',
        adiabatic_cutoffs=True, screws_2d='none', total_heat_flow_w=17.375, temperature_difference_k=20.,
        fillings=[dict(area_term_id='glass', model_area_m2=detail_glass),
                  dict(area_term_id='panel', model_area_m2=detail_panel)], dimensions=dimensions)
    terms = CurtainWallUCalculation(method=method, system='structural_sealant_glazing',
        area_terms={'glass': dict(kind='glazing', area_m2=glass, u_w_m2k=.9),
                    'panel': dict(kind='panel', area_m2=panel, u_w_m2k=.35)},
        thermal_joint_flows={'joint': flow})
    raw = cfg.curtain_walls[host_id].model_dump(mode='json')
    raw.pop('whole_u_w_m2k')
    previous_bridges = compile_project(doc, cfg)['actual'].zones[0].thermal_bridges_w_k
    cfg.curtain_walls[host_id] = CurtainWall.model_validate(dict(raw, u_calculation=terms))
    compiled = compile_project(doc, cfg)
    parts = {row['id'] for row in compiled['envelope'] if 'curtain_wall' in row}
    assert solver_module_conductance(compiled['actual'], parts) == pytest.approx(17.1)
    assert compiled['actual'].zones[0].thermal_bridges_w_k == previous_bridges
    actual = envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    references = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    classification = references['classification']
    assert solver_module_conductance(classification['case'], parts) == pytest.approx(15.54)
    assert solver_module_conductance(references['requirement']['case'], parts) == pytest.approx(22.20)
    reference = envelope_indicator(compiled, classification['case'], configuration=cfg,
        reference_u=classification['limits'], reference_purpose='classification')
    protocol = penb_protocol_acceptance.envelope_table(dict(configuration=cfg.model_dump(mode='json'),
        envelope_actual=actual, envelope_reference=reference,
        reference_value_audit=classification['audit']['reference_value_audit']))
    row, = [row for row in protocol['rows'] if row['kind'] == 'curtain_wall']
    assert row['construction_u_w_m2k'] == pytest.approx(.57)
    joint = row['u_calculation']['thermal_joint_flows']['joint']
    assert joint['model_total_conductance_w_k'] == pytest.approx(.86875)
    assert joint['inputs']['source_basis']['sha256'] == report_sha
    if area_method:
        assert joint['u_w_m2k'] == pytest.approx(.625)
        assert joint['installed_joint_conductance_w_k'] == pytest.approx(.625)
    else:
        assert joint['psi_w_mk'] == pytest.approx(-.034375)
        assert joint['installed_joint_conductance_w_k'] == pytest.approx(-.1375)
    report.write_bytes(b'Edited evidence')
    with pytest.raises(ValueError, match='chybí původní podklad tepelného toku'):
        compile_project(doc, cfg)


@pytest.mark.parametrize('assembly_method', [None, 'component', 'single_linear'])
def test_derived_curtain_wall_flows_into_model_and_f(mixed_curtain_wall, assembly_method):
    doc, cfg, basis, _ = mixed_curtain_wall
    host_id, = cfg.curtain_walls
    terms = calculation('component', 'stick', [
        ('glazing', 10.5, .90), ('frame', 1.5, 1.40), ('panel', 16., .25),
        ('mullion', 1., .50), ('transom', 1., .60),
    ], [('frame_glazing', 5., .03), ('mullion_panel', 6., .05)])
    input_calculation = terms
    if assembly_method:
        joint_kinds = ('mullion_glazing', 'mullion_panel') if assembly_method == 'component' else ('thermal_joint',)*2
        input_calculation = dict(method='assembly', elements={
            'end': dict(count=1, area_m2=10., calculation=calculation(assembly_method, 'stick',
                [('glazing', 6., .9), ('panel', 4., .5)], [(joint_kinds[0], 3., .05)])),
            'repeat': dict(count=2, area_m2=10., calculation=calculation(assembly_method, 'stick',
                [('glazing', 2.5, .95), ('panel', 7.5, .3)], [(joint_kinds[1], 5., .03)])),
        })
    raw = cfg.curtain_walls[host_id].model_dump(mode='json')
    with pytest.raises(ValueError, match='buď doložené Ucw'):
        CurtainWall.model_validate(dict(raw, u_calculation=input_calculation))
    raw.pop('whole_u_w_m2k')
    cfg.curtain_walls[host_id] = CurtainWall.model_validate(dict(raw, u_calculation=input_calculation))
    connection = dict(zone_id='room', source_surface_ids=[host_id], boundary='outdoors',
        actual_geometry_applicability_basis=basis, counted_in_element_U_or_other_detail=False)
    cfg.thermal_bridge_delta_u = 0.
    cfg.detailed_thermal_bridges = Inventory(method='source-bound-exterior-psi-chi-inventory',
        source_basis=basis, dimension_system='internal', model_dimension_convention_basis=basis,
        complete_exterior_detail_survey_basis=basis, no_duplicate_ground_or_element_corrections_basis=basis,
        details=[dict(connection, id='external-edge', kind='linear', length_m=4., source=dict(
            method='documented-linear-psi', source_basis=basis, dimension_system='internal', psi_w_mk=.075)),
            dict(connection, id='building-anchor', kind='point', count=2, source=dict(
                method='documented-point-chi', source_basis=basis, dimension_system='internal', chi_w_k=.02))])
    compiled = compile_project(doc, cfg)
    ids = {row['id'] for row in compiled['envelope'] if 'curtain_wall' in row}
    actual = envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    assert solver_module_conductance(compiled['actual'], ids) == pytest.approx(17.1)
    assert compiled['actual'].zones[0].thermal_bridges_w_k == pytest.approx(.34)
    assert actual['htr_w_k'] - actual['htr_constructions_w_k'] == pytest.approx(.34)
    ref = penb_reference_calculation.build_reference(compiled, cfg, purpose='classification',
        selection_policy=cfg.reference_selection_policy)
    env_ref = envelope_indicator(compiled, ref['case'], configuration=cfg, reference_u=ref['limits'],
        reference_bridge_delta_u=ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k'],
        reference_purpose='classification')
    protocol = penb_protocol_acceptance.envelope_table(dict(
        configuration=cfg.model_dump(mode='json'), envelope_actual=actual, envelope_reference=env_ref,
        reference_value_audit=ref['audit']['reference_value_audit']))
    summary, = [row for row in protocol['rows'] if row['kind'] == 'curtain_wall']
    assert protocol['thermal_bridges_w_k'] == pytest.approx(.34)
    assert summary['construction_u_w_m2k'] == pytest.approx(.57)
    assert summary['reference_construction_u_w_m2k'] == pytest.approx(.518)
    assert summary['u_calculation']['area_conductance_w_k'] == pytest.approx(16.65)
    assert summary['u_calculation']['linear_conductance_w_k'] == pytest.approx(.45)
    if assembly_method:
        assert summary['u_calculation']['source_locator'].endswith('(14)' if assembly_method == 'component' else '(7)')
        assert summary['u_calculation']['elements']['repeat']['count'] == 2
        assert summary['u_calculation']['elements']['repeat']['whole_conductance_w_k'] == pytest.approx(4.775)
        with pytest.raises(ValueError, match='počtu neodpovídá'):
            cfg.curtain_walls[host_id].u_calculation.result(20.)

    cfg.curtain_walls[host_id].part_conductances_w_k[host_id] += .01
    with pytest.raises(ValueError, match='rozdělit celý prostup'):
        compile_project(doc, cfg)
    terms.system = 'structural_glazing'
    with pytest.raises(ValueError, match='vyžaduje metodu posouzení celku'):
        terms.result(30.)


def test_curtain_wall_solar_aperture_in_actual_and_reference_hourly_balance(mixed_curtain_wall):
    doc, cfg, basis, _ = mixed_curtain_wall
    pane = next(row['source_opening'] for row in geometry_exchange(doc)['audit']['openings'] if row['area_m2'] == 12.)
    wall, = cfg.curtain_walls.values()
    wall.net_glass_areas_m2 = {pane: 10.5}
    cfg.constructions['window'] = Construction(kind='window', u_w_m2k=1.1, capacity_j_m2k=0,
        glazing_optics=dict(source_basis=basis, glass_solar_transmittance=.60, glazing_fraction=10.5/12,
            glass_g_basis='normal_incidence', incidence_correction_factor=.90, incidence_correction_basis=basis))
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=basis,
        solar_factor_basis='normal_incidence', incidence_correction_factor=.95)
    cfg.fixed_shading_factor = .5
    cfg.solar_evidence = SolarEvidence(method='cz264_annex5_c5_simplified',
        fixed_shading_factor=dict(value=.5, source_basis=basis), opaque_absorptance_by_construction={})
    cfg.reference_blind_control = 'iso52016_manual'
    compiled = compile_project(doc, cfg)
    pane_meta = next(row for row in compiled['envelope'] if row['source_ids'] == [pane])
    sid = pane_meta['id']
    aperture = pane_meta['curtain_wall']['optics']
    assert aperture['net_glass_area_m2'] == 10.5
    assert aperture['effective_g_before_shading'] == pytest.approx(.60*.90*10.5/12)
    zone, = compiled['actual'].zones
    surface = next(s for s in zone.surfaces if s.id == sid)
    assert surface.area_m2 == 12.
    assert surface.window_solar_transmittance == pytest.approx(.60*.90*10.5/12*.5)

    # Controlled irradiance at the kernel input isolates the aperture and active blind.
    # Other geometry/planes stay present. The seven hours lie after warm-up.
    sequence = [0., 398., 600., 602., 500., 400., 398.]
    for index, hour in enumerate(zone.hours):
        for plane in hour.irradiation_w_m2:
            hour.irradiation_w_m2[plane] = 0.
        if 744 <= index < 744 + len(sequence):
            hour.irradiation_w_m2[surface.solar_plane] = sequence[index-744]
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    assert refs['classification']['audit']['facade_area_ratio']['vertical_glazing_area_m2'] == pytest.approx(60.)
    for role, case in [('actual', compiled['actual']), *[(role, ref['case']) for role, ref in refs.items()]]:
        zone, = case.zones
        surface = next(s for s in zone.surfaces if s.id == sid)
        if role == 'actual':
            expected_gains = [10.5*.60*.90*.5*value/1000 for value in sequence]
        else:
            audit = next(row for row in refs[role]['audit']['reference_glazing_optics_audit'] if row['surface_id'] == sid)
            assert audit['net_glass_area_m2'] == 10.5
            assert surface.window_solar_transmittance == pytest.approx(.50*.95*10.5/12*.5)
            expected_gains = [10.5*.50*.95*.5*value*factor/1000 for value, factor in zip(
                sequence, [1., 1., 1., .2, .2, .2, 1.], strict=True)]
        observed = [surface.area_m2*surface.window_solar_transmittance*
            hour.irradiation_w_m2[surface.solar_plane]/1000 for hour in zone.hours[744:751]]
        assert observed == pytest.approx(expected_gains)
        computed = epb_building.calculate(case)
        assert computed['annual_balance']['transmitted_solar_kwh'] == pytest.approx(sum(expected_gains))

    wall.net_glass_areas_m2[pane] = 12.
    with pytest.raises(ValueError, match='čistá plocha skla LOP neodpovídá'):
        compile_project(doc, cfg)
    wall.net_glass_areas_m2[pane] = 10.5
    cfg.solar_evidence = None
    cfg.element_near_shading = {pane: RectangularWindowShading(
        source_basis=basis, width_m=6., height_m=2., overhang_depth_m=.8)}
    with pytest.raises(ValueError, match='vyžaduje geometrii čistého skla'):
        compile_project(doc, cfg)


@pytest.mark.parametrize('opening_kind', ['window', 'door'])
def test_curtain_wall_detailed_shading_uses_the_net_glass_rectangle(mixed_curtain_wall, opening_kind):
    doc, cfg, basis, _ = mixed_curtain_wall
    doc.rooms[0].openings[0].kind = opening_kind
    openings = geometry_exchange(doc)['audit']['openings']
    pane = next(row['source_opening'] for row in openings if row['area_m2'] == 12.)
    wall, = cfg.curtain_walls.values()
    if opening_kind == 'door':
        wall.door_part_kinds = {pane: 'translucent'}
    wall.net_glass_areas_m2 = {pane: 7.5}
    cfg.constructions['window'] = Construction(kind='window', u_w_m2k=1.1, capacity_j_m2k=0.,
        glazing_optics=dict(source_basis=basis, glass_solar_transmittance=.60, glazing_fraction=1.))
    cfg.constructions[opening_kind] = Construction(kind=opening_kind, u_w_m2k=1.1, capacity_j_m2k=0.,
        glazing_optics=dict(source_basis=basis, glass_solar_transmittance=.60, glazing_fraction=7.5/12))
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=basis,
        solar_factor_basis='already_angle_corrected', incidence_correction_factor=1.)
    cfg.reference_blind_control = 'legacy_uncontrolled'
    cfg.solar_evidence = SolarEvidence(method='iso52016_detailed',
        fixed_shading_factor=dict(value=cfg.fixed_shading_factor, source_basis=basis), opaque_absorptance_by_construction={})
    # The documented glass is 5 m by 1.5 m, with its base 0.3 m above the module sill.
    rectangle = NetGlassRectangle(source_basis=basis, left_inset_m=.4, right_inset_m=.6,
        bottom_inset_m=.3, top_inset_m=.2)
    wall.net_glass_rectangles = {pane: rectangle}
    cfg.element_near_shading = {pane: RectangularWindowShading(source_basis=basis, width_m=5., height_m=1.5,
        overhang_depth_m=1., overhang_gap_above_m=.25, overhang_extension_left_m=3., overhang_extension_right_m=3.)}
    cfg.element_shading = {row['source_opening']: DistantShading(method='iso52010_distant_method1',
        source_basis=basis, gbxml_to_skyline_datum_offset_m=100.,
        surface_base_height_m=100.8 if row['source_opening']==pane else 100.5,
        surface_vertical_height_m=1.5 if row['source_opening']==pane else 2.,
        skyline=[dict(upper_azimuth_deg=360., obstacle_height_m=100., horizontal_distance_m=5.)])
        for row in openings}

    wrong_datum = cfg.element_shading[pane].model_copy(update={'surface_base_height_m': 100.5})
    cfg.element_shading[pane], correct = wrong_datum, cfg.element_shading[pane]
    with pytest.raises(ValueError, match='Spodní hrana'):
        compile_project(doc, cfg)
    cfg.element_shading[pane] = correct
    near = cfg.element_near_shading[pane]
    cfg.element_near_shading[pane] = near.model_copy(update={
        'source_basis': near.source_basis.model_copy(update={'sha256': '0'*64})})
    with pytest.raises(ValueError, match='original registered source asset'):
        compile_project(doc, cfg)
    cfg.element_near_shading[pane] = near
    wall.net_glass_rectangles[pane] = rectangle.model_copy(update={'top_inset_m': .1})
    with pytest.raises(ValueError, match='Rozměry čistého skla'):
        compile_project(doc, cfg)
    wall.net_glass_rectangles[pane] = rectangle
    compiled = compile_project(doc, cfg)
    part = next(row for row in compiled['envelope'] if row['source_ids'] == [pane])
    audit = compiled['solar']['element_shading_audit']
    binding = next(row for row in audit['bindings'] if row['source_id'] == pane)
    glass = binding['net_glass_aperture']
    assert [glass[key] for key in ('width_m','height_m','bottom_m','top_m','area_m2')] == pytest.approx(
        [5.,1.5,.8,2.3,7.5])
    assert part['curtain_wall']['optics']['net_glass_apertures'][pane] == glass
    zone, = compiled['actual'].zones
    surface = next(row for row in zone.surfaces if row.id == part['id'])
    plane_audit = next(row for row in audit['planes'] if row['plane'] == surface.solar_plane)
    assert plane_audit['net_glass_apertures'][pane] == glass
    series = [hour.irradiation_w_m2[surface.solar_plane] for hour in zone.hours[744:]]
    orientation = compiled['plane_definitions'][surface.solar_plane]
    unshaded = penb_solar.mpo_perez(penb_climate.hourly(), {'pane': orientation})
    shaded_hours = 0
    for i, (alt, az, beam, diffuse) in enumerate(zip(unshaded['geometry']['altitude_deg'],
            unshaded['geometry']['azimuth_north_clockwise_deg'],
            unshaded['plane_components']['pane']['direct_and_circumsolar_w_m2'],
            unshaded['plane_components']['pane']['diffuse_w_m2'], strict=True)):
        difference = math.radians(math.remainder(az-orientation['azimuth_deg'], 360.))
        if alt <= 0. or abs(difference) >= math.pi/2 or abs(math.tan(difference)) > 3.:
            continue  # The full-width strip equation applies only within the extensions.
        shadow_height = min(1.5, max(0., math.tan(math.radians(alt))/math.cos(difference)-.25))
        assert series[i] == pytest.approx(beam*(1-shadow_height/1.5)+diffuse, abs=1e-9)
        shaded_hours += 0 < shadow_height < 1.5 and beam > 0.
    assert shaded_hours > 10
    assert surface.area_m2*surface.window_solar_transmittance == pytest.approx(7.5*.60)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    for ref in refs.values():
        ref_zone, = ref['case'].zones
        ref_surface = next(row for row in ref_zone.surfaces if row.id == part['id'])
        assert ref_surface.area_m2*ref_surface.window_solar_transmittance == pytest.approx(7.5*.50)
        assert [h.irradiation_w_m2[ref_surface.solar_plane] for h in ref_zone.hours[744:]] == series
    from backend.penb_detailed_shading_binding import validate
    validate(cfg, compiled, [('actual', compiled['actual']), ('reference', refs['classification']['case']),
        ('reference_requirement', refs['requirement']['case'])])


@pytest.mark.parametrize('door_kind, glazed_area, facade_glazing, reference_h', [
    ('opaque', 0., 48., 6.30), ('translucent', 12., 60., 15.54),
])
def test_curtain_wall_door_translucency_controls_reference_area_and_u(mixed_curtain_wall,
        door_kind, glazed_area, facade_glazing, reference_h):
    doc, cfg, basis, _ = mixed_curtain_wall
    doc.rooms[0].openings[0].kind = 'door'
    door = next(row for row in geometry_exchange(doc)['audit']['openings'] if row['kind'] != 'Window')
    door_id, host_id = door['source_opening'], door['parent_surface']
    wall, = cfg.curtain_walls.values()
    wall.translucent_module_area_m2 = glazed_area
    wall.part_conductances_w_k = {host_id: 5.4, door_id: 11.7}
    with pytest.raises(ValueError, match='doložené zařazení každé celé výplně'):
        compile_project(doc, cfg)
    wall.door_part_kinds = {door_id: door_kind}
    if door_kind == 'translucent':
        wall.net_glass_areas_m2 = {door_id: 10.5}
        for kind in ('window', 'door'):
            cfg.constructions[kind] = Construction(kind=kind, u_w_m2k=1.4, capacity_j_m2k=0.,
                glazing_optics=dict(source_basis=basis, glass_solar_transmittance=.6, glazing_fraction=.875))
        cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=basis,
            solar_factor_basis='already_angle_corrected', incidence_correction_factor=1.)
    compiled = compile_project(doc, cfg)
    part = next(row for row in compiled['envelope'] if row['source_ids'] == [door_id])
    assert part['construction_kind'] == 'door'
    assert part['curtain_wall']['part_kind'] == door_kind
    assert part['curtain_wall']['technical_limits']['raw_translucent_fraction'] == pytest.approx(glazed_area/30.)
    ref = penb_reference_calculation.build_reference(compiled, cfg, purpose='classification',
        selection_policy=cfg.reference_selection_policy)
    assert ref['audit']['facade_area_ratio']['vertical_glazing_area_m2'] == pytest.approx(facade_glazing)
    assert ref['audit']['facade_area_ratio']['vertical_facade_area_m2'] == pytest.approx(120.)
    ids = {row['id'] for row in compiled['envelope'] if 'curtain_wall' in row}
    assert solver_module_conductance(compiled['actual'], ids) == pytest.approx(17.1)
    assert solver_module_conductance(ref['case'], ids) == pytest.approx(reference_h)
    surface = next(s for s in ref['case'].zones[0].surfaces if s.id == part['id'])
    assert surface.window_solar_transmittance == pytest.approx(
        .5 * .875 * cfg.fixed_shading_factor if door_kind == 'translucent' else 0.)


def test_mixed_door_uses_separate_areas_for_reference_heat_and_optics(mixed_curtain_wall):
    doc, cfg, basis, source = mixed_curtain_wall
    doc.rooms[0].openings[0].kind = 'door'
    door = next(row for row in geometry_exchange(doc)['audit']['openings'] if row['kind'] != 'Window')
    door_id, host_id = door['source_opening'], door['parent_surface']
    source.write_bytes(b'Installed mixed door: 12 m2, translucent module 6 m2, net glass 4.8 m2; '
        b'whole assembly 30 m2; component H 5.4 and 11.7 W/K; indoor design 20 C.')
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    doc.evidence[0]['sha256'] = sha
    basis = {**basis, 'sha256': sha}
    wall, = cfg.curtain_walls.values()
    wall.module_source_basis = type(wall.module_source_basis).model_validate(basis)
    cfg.envelope_design.source_basis = wall.module_source_basis
    wall.translucent_module_area_m2 = 6.
    wall.part_conductances_w_k = {host_id: 5.4, door_id: 11.7}
    wall.door_part_kinds = {door_id: 'mixed'}
    wall.net_glass_areas_m2 = {door_id: 4.8}
    for kind, fraction in (('window', .875), ('door', .4)):
        cfg.constructions[kind] = Construction(kind=kind, u_w_m2k=1.4, capacity_j_m2k=0.,
            glazing_optics=dict(source_basis=basis, glass_solar_transmittance=.6, glazing_fraction=fraction))
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=basis,
        solar_factor_basis='already_angle_corrected', incidence_correction_factor=1.)
    with pytest.raises(ValueError, match='plošný rozklad musí pokrýt'):
        compile_project(doc, cfg)
    wall.mixed_door_translucent_areas_m2 = {door_id: 12.}
    with pytest.raises(ValueError, match='kladnou průsvitnou i neprůsvitnou část'):
        compile_project(doc, cfg)
    wall.mixed_door_translucent_areas_m2 = {door_id: 4.}
    wall.translucent_module_area_m2 = 4.
    with pytest.raises(ValueError, match='čistá plocha skla přesahuje'):
        compile_project(doc, cfg)
    wall.mixed_door_translucent_areas_m2 = {door_id: 6.}
    wall.translucent_module_area_m2 = 6.

    compiled = compile_project(doc, cfg)
    module = [row for row in compiled['envelope'] if 'curtain_wall' in row]
    part = next(row for row in module if row['source_ids'] == [door_id])
    group_id = part['curtain_wall']['id']
    ids = {row['id'] for row in module}
    actual = envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    assert solver_module_conductance(compiled['actual'], ids) == pytest.approx(17.1)
    actual_door = next(s for s in compiled['actual'].zones[0].surfaces if s.id == part['id'])
    assert actual_door.window_solar_transmittance == pytest.approx(.6*.4*cfg.fixed_shading_factor)
    assert part['curtain_wall']['technical_limits']['raw_translucent_fraction'] == pytest.approx(.20)
    references = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    for role, f_r in (('classification', .7), ('requirement', 1.)):
        ref = references[role]
        facade = ref['audit']['facade_area_ratio']
        assert facade['vertical_facade_area_m2'] == pytest.approx(120.)
        assert facade['vertical_glazing_area_m2'] == pytest.approx(54.)
        audit = ref['audit']['curtain_wall_mixed_doors'][part['id']]
        assert audit['components']['opaque']['reference_u_w_m2k'] == pytest.approx(.30*f_r)
        assert audit['components']['translucent']['reference_u_w_m2k'] == pytest.approx(1.45*f_r)
        expected_h = (24.*.30 + 6.*1.45)*f_r
        assert solver_module_conductance(ref['case'], ids) == pytest.approx(expected_h)
        ref_door = next(s for s in ref['case'].zones[0].surfaces if s.id == part['id'])
        assert ref_door.window_solar_transmittance == pytest.approx(.5*.4*cfg.fixed_shading_factor)
        env_ref = envelope_indicator(compiled, ref['case'], configuration=cfg, reference_u=ref['limits'],
            reference_bridge_delta_u=ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k'], reference_purpose=role)
        protocol = penb_protocol_acceptance.envelope_table(dict(configuration=cfg.model_dump(mode='json'),
            envelope_actual=actual, envelope_reference=env_ref, reference_value_audit=ref['audit']['reference_value_audit']))
        summary, = [row for row in protocol['rows'] if row['id'] == group_id]
        assert summary['area_m2'] == pytest.approx(30.)
        assert summary['reference_construction_u_w_m2k']*30. == pytest.approx(expected_h)
        assert summary['required_un20_w_m2k'] == pytest.approx(.49)
        door_detail = next(row for row in summary['curtain_wall_parts'] if row['id'] == part['id'])
        assert door_detail['mixed_door_areas_m2'] == pytest.approx(dict(opaque=6., translucent=6.))


@pytest.fixture
def two_section_curtain_wall(mixed_curtain_wall):
    doc, _, basis, asset = mixed_curtain_wall
    raw = (b'Synthetic two-section assembly: A 15 m2, translucent 4.5 m2, 3.15 and 4.05 W/K, '
        b'net glass 2.88 m2 at 0.65 m and obstacle 4 m above datum at distance 5 m. '
        b'B 15 m2, translucent 7.5 m2, 2.70 and 7.20 W/K, net glass 4.80 m2 at 0.70 m '
        b'and obstacle 7 m above datum at distance 5 m. No above-aperture obstacles at other windows.')
    asset.write_bytes(raw)
    basis = {**basis, 'sha256': hashlib.sha256(raw).hexdigest()}
    doc.evidence = [dict(id='module', filename=asset.name, kind='document', pages=1, sha256=basis['sha256'])]
    doc.rooms = [
        Room(id='a', name='A', polygon=[(0, 0), (5, 0), (5, 5), (0, 5)], height=3.,
            floor_boundary='outdoors', openings=[Opening(id='pane-a', wall=0, offset=1., width=3., height=1.5),
                Opening(id='other-a2', wall=2, offset=.3, width=4.4, height=2.5, sill=.2),
                Opening(id='other-a3', wall=3, offset=.3, width=4.4, height=2.5, sill=.2)]),
        Room(id='b', name='B', polygon=[(5, 0), (10, 0), (10, 5), (5, 5)], height=3.,
            floor_boundary='outdoors', openings=[Opening(id='pane-b', wall=0, offset=.5, width=3.75, height=2.),
                Opening(id='other-b1', wall=1, offset=.3, width=4.4, height=2.5, sill=.2)]),
    ]
    source = geometry_exchange(doc)['audit']['openings']
    pane_a, pane_b = (next(row for row in source if row['area_m2']==area) for area in (4.5, 7.5))
    a, b = pane_a['parent_surface'], pane_b['parent_surface']
    cfg = candidate(doc)
    cfg.envelope_design = DesignConditions(source_basis=basis, outdoor_temperature_c=-12.,
        zone_temperatures_c={'a': 20., 'b': 15.})
    cfg.reference_selection_policy = 'source_checked_geometry'
    wall = CurtainWall(whole_u_w_m2k=.57, total_module_area_m2=30., translucent_module_area_m2=12.,
        module_source_basis=basis, assembly_interfaces_included=True, building_junctions_excluded=True,
        sections={zone: dict(host_surface_ids=[host], installed_tilt_deg=90., cut_plane_basis=basis)
            for zone, host in [('a', a), ('b', b)]},
        part_conductances_w_k={a: 3.15, pane_a['source_opening']: 4.05, b: 2.70, pane_b['source_opening']: 7.20})
    cfg.curtain_walls = {a: wall}
    return doc, cfg, basis, (pane_a['source_opening'], pane_b['source_opening'])


def test_curtain_wall_assembly_keeps_distinct_zone_sections_in_solver_and_f(two_section_curtain_wall):
    doc, cfg, basis, _ = two_section_curtain_wall
    a, wall = next(iter(cfg.curtain_walls.items()))
    b, = wall.sections['b'].host_surface_ids
    compiled = compile_project(doc, cfg)
    ids = {zone: {row['id'] for row in compiled['envelope'] if 'curtain_wall' in row and row['zone_id']==zone}
        for zone in ('a', 'b')}
    assert [solver_module_conductance(compiled['actual'], ids[z]) for z in ids] == pytest.approx([7.20, 9.90])
    actual = envelope_indicator(compiled, compiled['actual'], configuration=cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    for role, expected in [('classification', [6.615, 8.925*16/11]), ('requirement', [9.45, 12.75*16/11])]:
        ref = refs[role]
        assert ref['audit']['facade_area_ratio']['glazing_to_facade_ratio'] == pytest.approx(.50)
        assert [solver_module_conductance(ref['case'], ids[z]) for z in ids] == pytest.approx(expected)
        env_ref = envelope_indicator(compiled, ref['case'], configuration=cfg, reference_u=ref['limits'],
            reference_bridge_delta_u=ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k'], reference_purpose=role)
        protocol = penb_protocol_acceptance.envelope_table(dict(configuration=cfg.model_dump(mode='json'),
            envelope_actual=actual, envelope_reference=env_ref, reference_value_audit=ref['audit']['reference_value_audit']))
        rows = {row['zone_id']: row for row in protocol['rows'] if row['kind']=='curtain_wall'}
        assert set(rows)=={'a', 'b'}
        assert [rows[z]['design_indoor_temperature_c'] for z in ids] == [20., 15.]
        assert [rows[z]['construction_u_w_m2k'] for z in ids] == pytest.approx([.48, .66])
        assert [rows[z]['technical_limits']['recommended_u_w_m2k'] for z in ids] == pytest.approx([.50, 1.0])
        assert sum(rows[z]['area_m2']*rows[z]['reference_construction_u_w_m2k'] for z in ids) == pytest.approx(sum(expected))
        sections = [rows[z]['curtain_wall_section'] for z in ids]
        assert len({item['assembly_id'] for item in sections}) == 1
        assert sum(item['conductance_w_k'] for item in sections) == pytest.approx(17.1)
        assert all(item['assembly_u_w_m2k']==.57 for item in sections)

    section_ids = [rows[z]['id'] for z in ids]
    cfg.requirement_route = penb_requirements.Route(method='CZ264:2024-explicit-requirement-route',
        purpose='major_change', exemptions_claimed=False, source_basis=basis,
        change=dict(source_basis=basis, original_energy_reference_area_m2=50., resulting_energy_reference_area_m2=50.),
        changed_requirements=dict(source_basis=basis, all_changed_items_included=True,
            changed_element_ids=section_ids, changed_system_ids=[], systems=[],
            elements=[dict(id=identifier, actual_u_w_m2k=actual_u, reference_u_w_m2k=limit,
                actual_basis=basis, reference_basis=basis) for identifier, actual_u, limit in
                zip(section_ids, [.48, .66], [.50, 1.0], strict=True)]))
    assert not penb_changed_requirement_binding.reasons(cfg, compiled, refs['requirement'], doc)
    cfg.requirement_route.changed_requirements.elements[0].actual_u_w_m2k = .57
    assert any('skutečné U doloženého výseku' in reason for reason in
        penb_changed_requirement_binding.reasons(cfg, compiled, refs['requirement'], doc))
    cfg.requirement_route = None

    wall.sections = dict(reversed(list(wall.sections.items())))
    again = compile_project(doc, cfg)
    assert {row['curtain_wall']['id'] for row in again['envelope'] if 'curtain_wall' in row} == {row['id'] for row in rows.values()}
    section_b = wall.sections.pop('b')
    wall.sections['a'].host_surface_ids.append(b)
    with pytest.raises(ValueError, match='každý tepelný výsek LOP musí náležet jedné zóně'):
        compile_project(doc, cfg)
    wall.sections['b'] = section_b
    with pytest.raises(ValueError, match='každého hostitele právě jednou'):
        compile_project(doc, cfg)


def test_two_curtain_wall_fields_keep_separate_annual_obstacle_and_glass_ports(two_section_curtain_wall):
    from backend.penb_detailed_shading_binding import validate
    from backend.penb_special_envelope_acceptance import solar_review

    doc, cfg, basis, (pane_a, pane_b) = two_section_curtain_wall
    wall, = cfg.curtain_walls.values()
    cfg.constructions['window'].glazing_optics = GlazingOptics(source_basis=basis,
        glass_solar_transmittance=.6, glazing_fraction=.64)
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=basis,
        solar_factor_basis='normal_incidence', incidence_correction_factor=.9)
    cfg.reference_blind_control = 'iso52016_manual'
    cfg.solar_evidence = SolarEvidence(method='iso52016_detailed',
        fixed_shading_factor=dict(value=cfg.fixed_shading_factor, source_basis=basis),
        opaque_absorptance_by_construction={})

    # Set one common sill datum and two different documented net apertures.
    for room in doc.rooms:
        room.openings[0].sill = .5
    wall.net_glass_areas_m2 = {pane_a: 2.88, pane_b: 4.8}
    wall.net_glass_rectangles = {
        pane_a: NetGlassRectangle(source_basis=basis, left_inset_m=.3, right_inset_m=.3,
            bottom_inset_m=.15, top_inset_m=.15),
        pane_b: NetGlassRectangle(source_basis=basis, left_inset_m=.375, right_inset_m=.375,
            bottom_inset_m=.2, top_inset_m=.2),
    }
    fields = {'a': (pane_a, .65, 1.2, 4., 2.88), 'b': (pane_b, .7, 1.6, 7., 4.8)}
    cfg.element_shading = {pane: DistantShading(method='iso52010_distant_method1', source_basis=basis,
        surface_base_height_m=base, surface_vertical_height_m=height, gbxml_to_skyline_datum_offset_m=0.,
        skyline=[dict(upper_azimuth_deg=360., obstacle_height_m=obstacle, horizontal_distance_m=5.)])
        for pane, base, height, obstacle, _ in fields.values()}
    # The detailed aperture compiler requires a declared obstacle for every opening.
    for room in doc.rooms:
        for opening in room.openings[1:]:
            cfg.element_shading[opening.id] = DistantShading(method='iso52010_distant_method1', source_basis=basis,
                surface_base_height_m=opening.sill, surface_vertical_height_m=opening.height,
                gbxml_to_skyline_datum_offset_m=0.,
                skyline=[dict(upper_azimuth_deg=360., obstacle_height_m=0., horizontal_distance_m=5.)])

    compiled = compile_project(doc, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
    roles = [('actual', compiled['actual']), ('reference', refs['classification']['case']),
             ('reference_requirement', refs['requirement']['case'])]
    validate(cfg, compiled, roles)
    field_ids = {row['zone_id']: row['id'] for row in compiled['envelope']
                 if row.get('curtain_wall', {}).get('part_kind') == 'translucent'}
    first_zone = compiled['actual'].zones[0]
    first_surface = next(s for s in first_zone.surfaces if s.id == field_ids[first_zone.id])
    orientation = compiled['plane_definitions'][first_surface.solar_plane]
    assert orientation == dict(azimuth_deg=180., tilt_deg=90.)
    unshaded = penb_solar.mpo_perez(penb_climate.hourly(), {'pane': orientation})
    components = unshaded['plane_components']['pane']
    expected = {}
    for zone_id, (_, base, height, obstacle, _) in fields.items():
        # Independent projection of the obstacle edge onto each glass rectangle.
        expected[zone_id] = [diffuse + beam * min(1., max(0., 1. - (obstacle - base
            - 5. * math.tan(math.radians(alt))) / height))
            for alt, beam, diffuse in zip(unshaded['geometry']['altitude_deg'],
                components['direct_and_circumsolar_w_m2'], components['diffuse_w_m2'], strict=True)]
    assert sum(abs(left - right) > 1. for left, right in zip(expected['a'], expected['b'], strict=True)) > 100
    solved = {}
    for role, case in roles:
        planes = set()
        zone_gains = {}
        for zone in case.zones:
            surface = next(s for s in zone.surfaces if s.id == field_ids[zone.id])
            planes.add(surface.solar_plane)
            observed = [hour.irradiation_w_m2[surface.solar_plane] for hour in zone.hours[-8760:]]
            incident = expected[zone.id]
            g = .6
            if role != 'actual':
                g = .5 * .9
                retained, closed = [], False
                for value in incident[-744:] + incident:
                    if value > 300.:
                        closed = True
                    elif value < 200.:
                        closed = False
                    retained.append(value * (.2 if closed else 1.))
                incident = retained[-8760:]
            assert observed == pytest.approx(incident, abs=1e-8)
            aperture = fields[zone.id][-1] * g
            assert surface.area_m2 * surface.window_solar_transmittance == pytest.approx(aperture)
            other_windows = [s for s in zone.surfaces if s.kind == 'window' and s.id != surface.id]
            zone_gains[zone.id] = (aperture * math.fsum(incident) + math.fsum(
                s.area_m2 * s.window_solar_transmittance * math.fsum(
                    hour.irradiation_w_m2[s.solar_plane] for hour in zone.hours[-8760:])
                for s in other_windows)) / 1000.
        assert len(planes) == 2
        annual = epb_building.calculate(case)
        solved[role] = dict(physical_input=case, thermal=annual)
        for zone_id, months in annual['monthly_zone_balance']['zones'].items():
            assert math.fsum(month['solar_gains_kwh'] for month in months) == pytest.approx(zone_gains[zone_id])
    assert set(solar_review(cfg, compiled, dict(cases=solved), refs, doc)) == set(solved)
