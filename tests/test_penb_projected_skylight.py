"""Projected whole-skylight inputs in native geometry, references and F rows."""
import hashlib

import pytest

from backend import penb_protocol_acceptance, penb_reference_calculation, source_data, store
from backend.penb_assessment_calc import envelope_indicator
from backend.penb_envelope import DesignConditions
from backend.penb_project_adapter import compile_project
from backend.penb_projected_skylight import ProjectedSkylight
from penb_examples import candidate
from test_roof_openings import model


@pytest.fixture
def skylight_project(tmp_path, monkeypatch):
    monkeypatch.setattr(source_data, 'inventory', lambda _: [])
    monkeypatch.setattr(store, 'DATA', tmp_path)
    doc = model()
    for zone in doc.thermal_zones:
        zone.floor_boundary = 'outdoors'

    def register(asset_id, raw, locator):
        filename = f'{asset_id}.txt'
        path = tmp_path / 'evidence' / doc.id / asset_id / filename
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        sha256 = hashlib.sha256(raw).hexdigest()
        doc.evidence.append(dict(id=asset_id, filename=filename, kind='document', pages=1, sha256=sha256))
        return dict(title=asset_id, edition='Synthetic test fixture v1', locator=locator, sha256=sha256), path

    product, _ = register('rooflight-product', b'Synthetic actual assembly: 12 m2 projected, 18 m2 exposed, 19.8 W/K.',
        'Whole installed assembly and area convention')
    allocation, allocation_file = register('rooflight-allocation', b'Synthetic uniform projected allocation for the two exact roof apertures.',
        'Documented uniform heat transfer per unit projected area')
    cfg = candidate(doc)
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.envelope_design = DesignConditions(source_basis=product, outdoor_temperature_c=-12,
        zone_temperatures_c={zone.id: 20 for zone in doc.thermal_zones})
    declaration = dict(projected_area_m2=12., heat_transfer_area_m2=18.,
        declared_for_actual_installed_inclination=True, installed_envelope_plane_tilt_deg=0.,
        complete_installed_assembly_including_any_curb=True,
        vertical_translucent_area_m2=0., vertical_opaque_area_m2=0.,
        source_basis=product, uniform_projection_allocation_basis=allocation)
    return doc, cfg, declaration, allocation_file


def solver_conductance(case, surface_ids):
    surfaces = [surface for zone in case.zones for surface in zone.surfaces if surface.id in surface_ids]
    assert len(surfaces) == 2
    assert all(surface.kind == 'window' for surface in surfaces)
    area = sum(surface.area_m2 for surface in surfaces)
    # ISO 52016-1 Eq. 53 reconstructs declared U with the vertical film pair.
    return area, sum(surface.area_m2 / (surface.resistance_m2k_w + .13 + .04) for surface in surfaces)


def test_two_area_bases_preserve_the_same_actual_and_reference_conductance(skylight_project):
    doc, cfg, declaration, _ = skylight_project
    original_doc = doc.model_dump_json()
    role_values = []
    for basis, value in [('projection_in_envelope_plane', 1.65), ('heat_transfer_surface', 1.10)]:
        cfg.projected_skylights = {'sky': ProjectedSkylight(**declaration,
            declared_area_basis=basis, declared_u_w_m2k=value)}
        original_config = cfg.model_dump_json()
        compiled = compile_project(doc, cfg)
        physical = {row['id']: row['projected_skylight'] for row in compiled['envelope']
            if 'projected_skylight' in row}
        assert len(physical) == 2
        assert {row['skylight_id'] for row in physical.values()} == {'sky'}
        assert {row['declared_area_basis'] for row in physical.values()} == {basis}
        assert {row['source_basis']['sha256'] for row in physical.values()} == {declaration['source_basis']['sha256']}
        assert sum(row['projected_area_m2'] for row in physical.values()) == pytest.approx(12.)
        assert sum(row['heat_transfer_area_m2'] for row in physical.values()) == pytest.approx(18.)
        assert sum(row['conductance_w_k'] for row in physical.values()) == pytest.approx(19.8)
        assert sum(row['area_m2'] for row in compiled['envelope']
            if row['construction_kind'] == 'roof') == pytest.approx(88.)
        for row in physical.values():
            assert row['technical_requirement']['requirement_on_projection_w_m2k'] == pytest.approx(2.25)
            assert row['technical_requirement']['satisfies_basic_thermal_limit']

        actual = envelope_indicator(compiled, compiled['actual'], configuration=cfg)
        actual_rows = [row for row in actual['elements'] if row['id'] in physical]
        assert sum(row['area_m2'] for row in actual_rows) == pytest.approx(18.)
        assert sum(row['system_boundary_area_m2'] for row in actual_rows) == pytest.approx(12.)
        assert sum(row['htr_w_k'] for row in actual_rows) == pytest.approx(19.8)
        system_area = sum(row['area_m2'] for row in compiled['envelope'] if row['boundary'] == 'Outdoors')
        assert actual['area_m2'] == pytest.approx(system_area)
        assert actual['mean_u_w_m2k'] == pytest.approx((sum(row['htr_w_k'] for row in actual['elements']
            if row['id'] not in physical)+19.8)/system_area+cfg.thermal_bridge_delta_u)
        assert sum(zone.thermal_bridges_w_k for zone in compiled['actual'].zones) == pytest.approx(system_area*cfg.thermal_bridge_delta_u)
        assert solver_conductance(compiled['actual'], physical) == pytest.approx((12., 19.8))

        refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
            requirement_applicable=True, selection_policy=cfg.reference_selection_policy)
        observed = {}
        for role, expected_u in [('classification', 1.05), ('requirement', 1.50)]:
            ref = refs[role]
            expected_h = 18. * expected_u
            for row in ref['audit']['projected_skylights'].values():
                assert row['u_on_projection_w_m2k'] == pytest.approx(1.5 * expected_u)
            assert solver_conductance(ref['case'], physical) == pytest.approx((12., expected_h))
            envelope_ref = envelope_indicator(compiled, ref['case'], configuration=cfg, reference_u=ref['limits'],
                reference_bridge_delta_u=ref['audit']['parameters']['thermal_bridge_delta_u_w_m2k'], reference_purpose=role)
            ref_rows = [row for row in envelope_ref['elements'] if row['id'] in physical]
            assert sum(row['area_m2'] for row in ref_rows) == pytest.approx(18.)
            assert sum(row['htr_w_k'] for row in ref_rows) == pytest.approx(expected_h)
            assert envelope_ref['area_m2'] == pytest.approx(system_area)
            delta = .014 if role == 'classification' else .02
            assert envelope_ref['mean_u_w_m2k'] == pytest.approx((sum(row['htr_w_k'] for row in envelope_ref['elements']
                if row['id'] not in physical)+expected_h)/system_area+delta)
            assert sum(zone.thermal_bridges_w_k for zone in ref['case'].zones) == pytest.approx(system_area*delta)

            protocol = penb_protocol_acceptance.envelope_table(dict(configuration=cfg.model_dump(mode='json'),
                envelope_actual=actual, envelope_reference=envelope_ref,
                reference_value_audit=ref['audit']['reference_value_audit']))
            f_rows = [row for row in protocol['rows'] if row['id'] in physical]
            assert len(f_rows) == 2
            for row in f_rows:
                assert row['construction_u_w_m2k'] == pytest.approx(1.10)
                assert row['reference_construction_u_w_m2k'] == pytest.approx(expected_u)
                assert row['required_un20_w_m2k'] == pytest.approx(1.50)
                assert not row['missing_fields']
            observed[role] = sum(row['area_m2'] * row['reference_construction_u_w_m2k'] for row in f_rows)
            assert observed[role] == pytest.approx(expected_h)
            assert sum(row['area_m2'] * row['construction_u_w_m2k'] for row in f_rows) == pytest.approx(19.8)
        role_values.append(observed)
        assert cfg.model_dump_json() == original_config
        assert doc.model_dump_json() == original_doc
    assert role_values[0] == pytest.approx(role_values[1])


@pytest.mark.parametrize('obstacle_method', ['cz264_annex5_c5_simplified', 'iso52016_eq69_constant_direct_obstacle'])
def test_projected_facets_deliver_orientation_specific_gains_to_each_hourly_role(skylight_project, obstacle_method):
    import math
    import numpy as np
    from backend import epb_building
    from backend.penb_assessment_models import GlazingOptics, ReferenceGlazingOptics
    from backend.penb_hourly import MONTH_HOURS
    from backend.penb_solar_acceptance import SolarEvidence
    from backend.penb_solar_iso import SolarInput
    from test_penb_solar_acceptance import FIXTURE
    import json

    doc, cfg, declaration, _ = skylight_project
    source = declaration['source_basis']
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=source,
        solar_factor_basis='normal_incidence', incidence_correction_factor=.90)
    cfg.constructions['window'].glazing_optics = GlazingOptics(source_basis=source,
        glass_solar_transmittance=.6, glazing_fraction=.8)
    cfg.fixed_shading_factor = .70
    cfg.solar_evidence = SolarEvidence(method=obstacle_method, fixed_shading_factor=dict(value=.70, source_basis=source),
        opaque_absorptance_by_construction={})
    if obstacle_method == 'iso52016_eq69_constant_direct_obstacle':
        cfg.solar_perez = SolarInput.model_validate(json.loads((FIXTURE/'configuration.json').read_text())['solar_perez'])
        cfg.solar_transposition = 'perez_mpo_midpoint_research'
    cfg.projected_skylights = {'sky': ProjectedSkylight(**(declaration | dict(vertical_translucent_area_m2=4.)),
        declared_area_basis='projection_in_envelope_plane', declared_u_w_m2k=1.65,
        optics=dict(method='ISO52016-Eq69-C5-unobstructed-glazing-facets', source_basis=source, facets=[
            dict(azimuth_deg=0., tilt_deg=0., net_glazing_area_m2=8.,
                 glass_g_at_normal_incidence=.65, incidence_correction_factor=.80),
            dict(azimuth_deg=0., tilt_deg=90., net_glazing_area_m2=3.,
                 glass_g_at_normal_incidence=.45, incidence_correction_factor=.95)]))}
    compiled = compile_project(doc, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        selection_policy=cfg.reference_selection_policy)
    physical = {row['id']: row['projected_skylight'] for row in compiled['envelope'] if 'projected_skylight' in row}
    assert sum(len(row['optical_facets']) for row in physical.values()) == 4
    solar = compiled['solar']
    source_series = []
    for plane, tilt in [('projected_skylight_a0t0', 0.), ('projected_skylight_a0t90', 90.)]:
        total = np.asarray(compiled['projected_skylight_incident_planes'][plane])
        if cfg.solar_perez is None:
            incident = .70*total
        else:
            altitude = np.radians(solar['geometry']['altitude_deg'])
            azimuth = np.radians(solar['geometry']['azimuth_north_clockwise_deg'])
            angle = math.radians(tilt)
            cosine = np.maximum(0., np.sin(altitude)*math.cos(angle)+np.cos(altitude)*math.sin(angle)*np.cos(azimuth))
            incident = total-.30*np.asarray(cfg.solar_perez.direct_normal_w_m2)*cosine
        source_series.append(incident)
    horizontal, north = source_series
    manual_factors = []
    closed = False
    for irradiance in np.concatenate((horizontal[-744:], horizontal)):
        if irradiance > 300.:
            closed = True
        if irradiance < 200.:
            closed = False
        manual_factors.append(.2 if closed else 1.)
    assert set(manual_factors) == {.2, 1.}
    cases = [('actual', compiled['actual']), *((role, row['case']) for role, row in refs.items())]
    for role, case in cases:
        expected = (8*.65*.80*horizontal + 3*.45*.95*north if role == 'actual' else
                    .5*.90*(8*horizontal*np.asarray(manual_factors[744:]) + 3*north))
        result = epb_building.calculate(case)
        for zone in case.zones:
            skylights = [s for s in zone.surfaces if s.id in physical]
            share = sum(s.area_m2 for s in skylights)/12.
            assert all(s.window_solar_transmittance == 1. for s in skylights)
            actual = np.asarray([sum(s.area_m2*h.irradiation_w_m2[s.solar_plane] for s in skylights)
                for h in zone.hours[744:]])
            assert actual == pytest.approx(share*expected, abs=1e-8)
            other = np.asarray([sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane]
                for s in zone.surfaces if s.boundary == 'outdoors' and s.id not in physical) for h in zone.hours[744:]])
            months = result['monthly_zone_balance']['zones'][zone.id]
            assert [m['solar_gains_kwh'] for m in months] == pytest.approx(
                np.add.reduceat(share*expected+other, np.cumsum([0, *MONTH_HOURS[:-1]]))/1000.)
        if role != 'actual':
            audit = refs[role]['audit']['projected_skylights']
            assert sum(row['conductance_w_k'] for row in audit.values()) == pytest.approx(18.*(1.05 if role == 'classification' else 1.50))


def test_split_projected_skylight_rechecks_allocation_source_bytes(skylight_project):
    doc, cfg, declaration, allocation_file = skylight_project
    cfg.projected_skylights = {'sky': ProjectedSkylight(**declaration,
        declared_area_basis='heat_transfer_surface', declared_u_w_m2k=1.10)}
    allocation_file.write_bytes(b'This altered source no longer matches the registered evidence.')
    with pytest.raises(ValueError, match='chybí původní podklad'):
        compile_project(doc, cfg)


@pytest.mark.parametrize('geometry_route', [False, True])
def test_detailed_skylight_uses_each_facets_annex_f_shading_once(skylight_project, geometry_route):
    import numpy as np
    from lxml import etree
    from backend import epb_building, penb_climate, penb_detailed_shading_binding, penb_exchange, penb_solar, roof_openings
    from backend.penb_assessment_models import GlazingOptics, ReferenceGlazingOptics
    from backend.penb_project_adapter import digest
    from backend.penb_solar_acceptance import SolarEvidence
    from backend.penb_solar_weather import DistantShading
    from backend.penb_projected_skylight import DETAILED_OBSTACLES

    doc, cfg, declaration, _ = skylight_project
    source = declaration['source_basis']
    cfg.solar_transposition = 'perez_mpo_midpoint_research'
    cfg.fixed_shading_factor = .35  # It must play no part in the detailed route.
    cfg.solar_evidence = SolarEvidence(method='iso52016_detailed',
        fixed_shading_factor=dict(value=.35, source_basis=source), opaque_absorptance_by_construction={})
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=source,
        solar_factor_basis='normal_incidence', incidence_correction_factor=.90)
    cfg.constructions['window'].glazing_optics = GlazingOptics(source_basis=source,
        glass_solar_transmittance=.6, glazing_fraction=.8)
    xml = etree.fromstring(penb_exchange.geometry_exchange(doc)['xml'].encode())
    ns = {'g': penb_exchange.NS}
    rooflight_pieces = set(roof_openings.compile(doc)['lights'][0]['opening_ids'])
    for opening in xml.findall('g:Campus/g:Surface/g:Opening', ns):
        ident = opening.findtext('g:Name', namespaces=ns)
        if ident in rooflight_pieces:
            continue
        heights = [float(point.findall('g:Coordinate', ns)[2].text)
            for point in opening.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint', ns)]
        cfg.element_shading[ident] = DistantShading(method='iso52010_distant_method1', source_basis=source,
            gbxml_to_skyline_datum_offset_m=0., surface_base_height_m=min(heights),
            surface_vertical_height_m=max(heights)-min(heights),
            skyline=[dict(upper_azimuth_deg=360., obstacle_height_m=0., horizontal_distance_m=10.)])
    props = dict(south=(180., 30., 8., .65, .80), north=(0., 60., 3., .45, .95))
    if geometry_route:
        props = dict(south=(180., 0., 8., .65, .80), north=(0., 0., 3., .45, .95))
    weather = penb_solar.mpo_perez(penb_climate.hourly(),
        {side: dict(azimuth_deg=v[0], tilt_deg=v[1]) for side, v in props.items()})
    sun = weather['geometry']
    geometry_sha = digest({key: sun[key] for key in ('altitude_deg', 'azimuth_north_clockwise_deg')})
    shading = {'south': [0., .25, 1.] * 2920, 'north': [.4, 1., .75] * 2920}
    facets = [dict(azimuth_deg=az, tilt_deg=tilt, net_glazing_area_m2=area,
        glass_g_at_normal_incidence=g, incidence_correction_factor=fw)
        for az, tilt, area, g, fw in props.values()]
    optics = dict(method=DETAILED_OBSTACLES, source_basis=source, facets=facets)
    if geometry_route:
        def rectangle(x0, x1, y0, y1, z):
            return [(x0,y0,z), (x1,y0,z), (x1,y1,z), (x0,y1,z)]
        optics['shadow_geometry'] = dict(source_basis=source,
            facet_vertices_m=[rectangle(0,4,0,2,0), rectangle(4,5.5,0,2,0)],
            opaque_obstacles_m=[rectangle(1,5,.5,2,1)])
        # The shadow of a horizontal rectangle on horizontal glass is another
        # rectangle translated by one metre times the cotangent of altitude.
        angle = np.radians(sun['azimuth_north_clockwise_deg'])
        altitude = np.radians(sun['altitude_deg'])
        cot = np.divide(1., np.tan(altitude), out=np.zeros_like(altitude), where=altitude>1e-8)
        dx, dy = -cot*np.sin(angle), -cot*np.cos(angle)
        y = np.maximum(0., np.minimum(2., 2.+dy)-np.maximum(0., .5+dy))
        for side, (x0, x1) in zip(props, ((0.,4.), (4.,5.5)), strict=True):
            x = np.maximum(0., np.minimum(x1, 5.+dx)-np.maximum(x0, 1.+dx))
            shading[side] = np.where(altitude>1e-8, 1.-x*y/props[side][2], 1.)
            assert np.min(shading[side]) < .9
    else:
        for side, facet in zip(props, facets, strict=True):
            facet['fixed_obstacles'] = dict(source_basis=source, sun_geometry_sha256=geometry_sha,
                sunlit_fraction=shading[side])
    cfg.projected_skylights = {'sky': ProjectedSkylight(**(declaration | dict(vertical_translucent_area_m2=4.)),
        declared_area_basis='projection_in_envelope_plane', declared_u_w_m2k=1.65,
        optics=optics)}
    compiled = compile_project(doc, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='existing_or_changed',
        selection_policy=cfg.reference_selection_policy)
    cases = [('actual', compiled['actual']), ('reference', refs['classification']['case']),
        ('reference_requirement', refs['requirement']['case'])]
    penb_detailed_shading_binding.validate(cfg, compiled, cases)
    physical = {row['id']: row['projected_skylight'] for row in compiled['envelope'] if 'projected_skylight' in row}
    if geometry_route:
        assert all(facet['fixed_obstacle_audit']['geometry_sha256'] for assembly in physical.values()
                   for facet in assembly['optical_facets'])
    actual_gain = np.zeros(8760)
    ref_gain = np.zeros(8760)
    for side, (_, _, area, g, fw) in props.items():
        component = weather['plane_components'][side]
        irradiance = (np.asarray(component['direct_and_circumsolar_w_m2']) * shading[side]
                      + np.asarray(component['diffuse_w_m2']))
        actual_gain += area * g * fw * irradiance
        blind = []
        closed = False
        for value in np.concatenate((irradiance[-744:], irradiance)):
            if side == 'south' or geometry_route:
                if value > 300.:
                    closed = True
                elif value < 200.:
                    closed = False
            blind.append(.2 if closed else 1.)
        ref_gain += area * .5 * .9 * irradiance * np.asarray(blind[744:])
    for role, case in cases:
        expected = actual_gain if role == 'actual' else ref_gain
        other_gains = 0.
        for zone in case.zones:
            surfaces = [item for item in zone.surfaces if item.id in physical]
            allocated = sum(item.area_m2 for item in surfaces) / 12.
            observed = [sum(item.area_m2 * hour.irradiation_w_m2[item.solar_plane]
                for item in surfaces) for hour in zone.hours[744:]]
            assert observed == pytest.approx(allocated * expected, abs=1e-8)
            other_gains += sum(item.area_m2 * item.window_solar_transmittance
                * hour.irradiation_w_m2[item.solar_plane] for hour in zone.hours[744:] for item in zone.surfaces
                if item.window_solar_transmittance and item.id not in physical)
        result = epb_building.calculate(case)
        assert result['annual_balance']['transmitted_solar_kwh'] == pytest.approx((sum(expected)+other_gains) / 1000.)

    if geometry_route:
        cfg.projected_skylights['sky'].optics.facets[0].net_glazing_area_m2 = 7.9
        with pytest.raises(ValueError, match='neodpovídá doložené čisté ploše'):
            compile_project(doc, cfg)
    else:
        cfg.projected_skylights['sky'].optics.facets[0].fixed_obstacles.sun_geometry_sha256 = '0'*64
        with pytest.raises(ValueError, match='neodpovídá hodinové geometrii Slunce'):
            compile_project(doc, cfg)


def test_geometric_shadow_union_from_attached_curb_and_crossing_obstacle():
    from types import SimpleNamespace
    from backend.penb_facet_shadows import sunlit_fractions

    horizontal = [(0,0,0), (2,0,0), (2,1,0), (0,1,0)]
    vertical = [(1,0,0), (1,1,0), (1,1,1), (1,0,1)]
    crossing = [(1,0,-1), (1,1,-1), (1,1,1), (1,0,1)]
    geometry = SimpleNamespace(facet_vertices_m=[horizontal, vertical],
        opaque_obstacles_m=[crossing, crossing])
    facets = [SimpleNamespace(tilt_deg=0., azimuth_deg=90., net_glazing_area_m2=2.),
              SimpleNamespace(tilt_deg=90., azimuth_deg=90., net_glazing_area_m2=1.)]
    actual = list(sunlit_fractions(geometry, facets, [45.,45.,-5.,90.], [90.,270.,90.,90.]))
    # The front half projects a 1 m strip at 45°; the back half and
    # overlapping duplicate cast no additional shadow. The curb is coplanar
    # with the east-facing glass, so that glass receives no projected shade.
    assert actual[0] == pytest.approx([.5,.5,1.,1.])
    assert actual[1] == pytest.approx([1.,1.,1.,1.])


def test_polygon_and_sector_shadow_agree_for_a_full_width_vertical_obstacle():
    from types import SimpleNamespace
    from backend.penb_facet_shadows import sunlit_fractions
    from backend.penb_solar_weather import direct_shading

    glass = [(0,0,0), (2,0,0), (2,0,2), (0,0,2)]
    wall = [(-10,-2,0), (10,-2,0), (10,-2,3), (-10,-2,3)]
    geometry = SimpleNamespace(facet_vertices_m=[glass], opaque_obstacles_m=[wall])
    facet = SimpleNamespace(tilt_deg=90., azimuth_deg=180., net_glazing_area_m2=4.)
    skyline = SimpleNamespace(surface_base_height_m=0., surface_vertical_height_m=2.,
        skyline=[SimpleNamespace(upper_azimuth_deg=360., obstacle_height_m=3., horizontal_distance_m=2.)])
    altitude = [10., 25., 40., 55., 70.]
    azimuth = [180.]*len(altitude)
    assert next(sunlit_fractions(geometry, [facet], altitude, azimuth)) == pytest.approx(
        direct_shading(skyline, altitude, azimuth))


def test_changed_element_checks_u_on_the_heat_transfer_surface(skylight_project):
    from backend import penb_changed_requirement_binding, penb_requirements

    doc, cfg, declaration, _ = skylight_project
    cfg.projected_skylights = {'sky': ProjectedSkylight(**declaration,
        declared_area_basis='projection_in_envelope_plane', declared_u_w_m2k=1.95)}
    compiled = compile_project(doc, cfg)
    elements = [row for row in compiled['envelope'] if 'projected_skylight' in row]
    assert all(row['projected_skylight']['technical_requirement']['satisfies_basic_thermal_limit'] for row in elements)
    basis = declaration['source_basis']
    cfg.requirement_route = penb_requirements.Route(method='CZ264:2024-explicit-requirement-route',
        purpose='major_change', exemptions_claimed=False, source_basis=basis,
        change=dict(source_basis=basis, original_energy_reference_area_m2=100, resulting_energy_reference_area_m2=100),
        changed_requirements=dict(source_basis=basis, all_changed_items_included=True,
            changed_element_ids=[row['id'] for row in elements], changed_system_ids=[], systems=[],
            elements=[dict(id=row['id'], actual_u_w_m2k=1.30, reference_u_w_m2k=1.20,
                actual_basis=basis, reference_basis=basis) for row in elements]))
    ref = penb_reference_calculation.build_reference(compiled, cfg, purpose='requirement',
        requirement_regime='existing_or_changed', selection_policy=cfg.reference_selection_policy)
    assert not penb_changed_requirement_binding.reasons(cfg, compiled, ref, doc)
    statutory = penb_requirements.calculate(cfg.requirement_route, {})['branches'][2]
    assert statutory['satisfied'] is False
    assert all(row['actual']==1.30 and row['maximum']==1.20 for row in statutory['checks'])
    cfg.requirement_route.changed_requirements.elements[0].actual_u_w_m2k = 1.95
    assert any('skutečné U nesouhlasí' in reason
               for reason in penb_changed_requirement_binding.reasons(cfg, compiled, ref, doc))


@pytest.mark.parametrize('changed,reason', [
    (dict(installed_envelope_plane_tilt_deg=1.), 'sklon osazení'),
    (dict(projected_area_m2=11.), 'průmět neodpovídá ploše'),
    (dict(uniform_projection_allocation_basis=None), 'rozdělený světlík vyžaduje'),
])
def test_projected_skylight_rejects_unbound_geometry_or_allocation(skylight_project, changed, reason):
    doc, cfg, declaration, _ = skylight_project
    cfg.projected_skylights = {'sky': ProjectedSkylight(**(declaration | changed),
        declared_area_basis='heat_transfer_surface', declared_u_w_m2k=1.10)}
    with pytest.raises(ValueError, match=reason):
        compile_project(doc, cfg)
