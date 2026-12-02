"""Independent arithmetic witnesses, carried through the real annual PDF worker."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
from unittest.mock import patch

import fitz
import pytest
from fastapi.testclient import TestClient

from backend import document_building, penb, penb_climate, penb_pipeline, penb_workflow, roof_openings, source_data, store, thermal_zoning
from backend.app import app
from backend.models import Document, Opening, Room
from backend.penb_assessment_models import GlazingOptics, PreviewRequest, ReferenceGlazingOptics
from backend.penb_curtain_wall import CurtainWall
from backend.penb_document import DocumentData
from backend.penb_envelope import DesignConditions
from backend.penb_exchange import geometry_exchange
from backend.penb_projected_skylight import ProjectedSkylight
from backend.penb_solar_acceptance import SolarEvidence
from penb_examples import candidate
from test_document_building import fixture as drawing_fixture
from test_penb_document_data import metadata
from test_penb import complete
from test_penb_legal_scope import request as legal_request
from test_penb_solar_acceptance import FIXTURE


def oracle(kind):
    """Source literals, scalar ISO climate transposition and a separate blind recurrence."""
    from backend.penb_solar_acceptance import _geometry, _plane_irradiance

    data = json.loads((FIXTURE/'configuration.json').read_text())['solar_perez']
    if kind.startswith('curtain-wall'):
        facets = [(180., 90., 4.8 if kind == 'curtain-wall-door-active' else 9., .60, .90)]
    else:
        facets = [(0., 0., 8., .65, .80), (0., 90., 3., .45, .95)]
    actual, reference = [], []
    for azimuth, tilt, area, g, fw in facets:
        incident = []
        for n, (dhi, dni) in enumerate(zip(data['diffuse_horizontal_w_m2'],data['direct_normal_w_m2'],strict=True)):
            day, hour = n//24+1, n%24+1
            position = _geometry(day, hour, 49.74, 15.34, 1.)
            incident.append(.5 * _plane_irradiance(day, position, dhi, dni, .2, azimuth, tilt))
        actual.append(area * g * fw * math.fsum(incident) / 1000)
        control = 1.
        retained = []
        for value in incident[-744:] + incident:
            if tilt == 0. or azimuth == 180.:
                if value > 300.:
                    control = .2
                if value < 200.:
                    control = 1.
            retained.append(value * control)
        reference.append(area * .5 * .9 * math.fsum(retained[744:]) / 1000)
    return math.fsum(actual), math.fsum(reference)


def source(doc, asset_id, description):
    content = description.encode()
    name = asset_id + '.txt'
    path = store.DATA / 'evidence' / doc.id / asset_id / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    doc.evidence.append(dict(id=asset_id, filename=name, kind='document', pages=1, sha256=digest))
    return dict(title='Syntetické zadání ' + asset_id, edition='v01', locator='Jednostránkové zadání', sha256=digest)


def setup_case(kind, prepare_reporting=None):
    project_id = 'SYNTHETIC-PENB-' + kind
    curtain = kind.startswith('curtain-wall')
    components = kind == 'curtain-wall-components'
    joints = kind == 'curtain-wall-joints'
    inclined = kind == 'curtain-wall-inclined'
    split = kind == 'skylight-split'
    ordinary = kind == 'window-c5b'
    mixed_door = kind == 'curtain-wall-door-active'
    services_case = mixed_door or kind == 'skylight-services'
    equal_temperature_bridge = kind == 'curtain-wall-bridge-one-zone'
    if inclined:
        doc, recipe = drawing_fixture()
        doc.id = project_id
        doc.evidence = []
        source(doc, 'plan', 'Půdorys 10 × 8 m, sklon střechy atan(0,32), průmět hostitelského výseku 2,1216 m².')
        block = recipe.blocks[0]
        block.trace.points = [(.1,.9),(.6,.9),(.6,.5),(.1,.5)]
        block.openings = []
        block.roof_kind, block.roof_attic_present, block.roof_rise_m = 'gable', False, 1.6
        recipe.rooflights = [document_building.Rooflight(id='inclined', block_id=block.id, rise_m=.1,
            trace=dict(sheet_id='ground', points=[(.2,.8),(.25,.8),(.25,.7),(.2,.7)]),
            reference=block.reference, installation='roof_plane')]
        doc = document_building.save(doc, recipe)
        doc.building = document_building.build(doc)
        doc = Document.model_validate(thermal_zoning.preview(doc, infer_doorways=False)['preview_document'])
        doc.thermal_zones[0].floor_boundary = 'outdoors'
        assembly = source(doc, kind, 'Syntetický šikmý plášť s Ucw 0,57, čistým sklem a rovnoběžnou deskou 0,3 m před sklem.')
    elif ordinary:
        doc = Document(id=project_id, name='Kontrolní jižní okno C.5(b)',
            rooms=[Room(id='room', name='Zóna', polygon=[(0, 0), (10, 0), (10, 8), (0, 8)],
                height=3, floor_boundary='outdoors', openings=[
                    Opening(id='glass', wall=0, offset=2, width=2, height=1.5, sill=.5)])])
        assembly = source(doc, kind, 'Půdorys 10 × 8 m. Jižní okno 2 × 1,5 m; rám 20 %, g 0,60 a Fw 0,90. '
            'Horní hrana překážky je 4 m nad spodní hranou okna, vzdálenost 5 m.')
    elif curtain:
        doc = Document(id=project_id, name='Syntetická kontrola lehkého obvodového pláště',
            rooms=[Room(id='Z1' if mixed_door else 'room', name='Zóna', polygon=[(0, 0), (10, 0), (10, 8), (0, 8)],
                height=3, floor_boundary='outdoors', openings=[
                    Opening(id='glass', kind='door' if mixed_door else 'window',
                        wall=0, offset=2, width=6, height=2, sill=0. if mixed_door else .5)])])
        transmission = ('Posouzení celku: panel 17,5 × 0,35, sklo 11,5 × 0,90, plocha spoje 1 m². '
            'Tok detailu 17,375 W při 20 K, modelová plocha skla 0,5 m², panelu 0,75 m² a spoje 0,25 m².'
            if joints else 'Panel 18 × 0,30 = 5,40 W/K. Sklo 9 × 0,80 + rám 3 × 1,20 = 10,80 W/K. '
            'Vnitřní spoj 6 × 0,15 = 0,90 W/K.')
        assembly = source(doc, kind,
            'EVP 80 m². 30 m² svislá sestava na jih. 18 m² neprůsvitný díl. '
            + ('Dveře 12 m², průsvitný díl 6 m² včetně rámu, čisté sklo 4,8 m², prostup dveří 11,70 W/K. '
               if mixed_door else '12 m² prosklený díl, 9 m² čisté sklo. ')
            + transmission + ' Ucw = 17,10/30 = 0,57 W/(m² K). Vnější vazba k budově je vedena samostatně. '
            'g = 0,60, Fw = 0,90 a souhrnný Fsh C.5(a) = 0,50.')
    else:
        doc, recipe = drawing_fixture()
        doc.id = project_id
        doc.name = 'Syntetická kontrola projekčního světlíku'
        doc.evidence = []
        source(doc, 'plan', 'Syntetický půdorys 10 × 8 m, EVP 80 m², výška 3 m. Průmět světlíku 3 × 4 m.')
        recipe.blocks[0].trace.points = [(.1,.9),(.6,.9),(.6,.5),(.1,.5)]
        recipe.blocks[0].openings = []
        trace = ([(.275,.8),(.425,.8),(.425,.6),(.275,.6)] if split
                 else [(.2,.8),(.35,.8),(.35,.6),(.2,.6)])
        if split:
            recipe.partitions = [document_building.Partition(id='partition', block_id='ground',
                trace=dict(sheet_id='ground', points=[(.35,.9),(.35,.5)]), reference=recipe.blocks[0].reference)]
        recipe.rooflights = [document_building.Rooflight(id='sky', block_id='ground', rise_m=.5,
            trace=dict(sheet_id='ground', points=trace),
            reference=recipe.blocks[0].reference)]
        doc = document_building.save(doc, recipe)
        doc.building = document_building.build(doc)
        doc = Document.model_validate(thermal_zoning.preview(doc, infer_doorways=False)['preview_document'])
        doc.rooms[0].floor_boundary = 'outdoors'
        for zone in doc.thermal_zones:
            zone.floor_boundary = 'outdoors'
        assembly = source(doc, kind,
            'Průmět 12 m², plocha celé sestavy 18 m² včetně neprůsvitné části obruby. '
            'U = 1,10 W/(m² K) na teplosměnné ploše, H = 19,80 W/K. '
            '8 m² čistého vodorovného skla g=0,65, Fw=0,80. Druhá plocha skla 3 m² má g=0,45, Fw=0,95. '
            'Svislé průsvitné a neprůsvitné plochy celé sestavy jsou 4 a 2 m². ' +
            ('Obě optické roviny jsou vodorovné a sdílejí stínící desku ve výšce 1 m. '
             'U dělené sestavy jsou H i optické plochy přiděleny podle průmětu.'
             if split else 'Menší optická rovina je svislá a severní. Fsh C.5(a) = 0,50.'))
    from backend.weather_selection import sync
    sync(doc)
    pieces = (['glass'] if ordinary or curtain and not inclined
              else [row['id'] for row in roof_openings.compile(doc)['openings']])
    opening_kind = 'door' if mixed_door else 'window'
    doc = complete(doc, openings=dict(types=[dict(id=opening_kind, kind=opening_kind,
        u_w_m2k=1.4 if mixed_door else 1.1,
        g_value=.60, method='Doložená celá sestava', opening_ids=pieces)]))
    cfg = candidate(doc)
    cfg.address = 'Syntetická 1'
    cfg.hot_water.enabled = False
    cfg.zone_coupling = 'uncoupled_iso52016'
    cfg.include_sensitivity = False
    cfg.energy_reference_area_m2 = 80
    cfg.document_data = DocumentData.model_validate(metadata(list(cfg.zones)) | dict(
        zone_reference_areas_m2={zone_id:80/len(cfg.zones) for zone_id in cfg.zones}, external_conditioned_volume_m3=240))
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.envelope_design = DesignConditions(source_basis=assembly, outdoor_temperature_c=-12,
        zone_temperatures_c={zone_id:20 for zone_id in cfg.zones})
    cfg.fixed_shading_factor = .5
    cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=assembly, solar_factor_basis='normal_incidence',
        incidence_correction_factor=.9)
    cfg.constructions['window'].glazing_optics = GlazingOptics(source_basis=assembly,
        glass_solar_transmittance=.60, glazing_fraction=.80 if ordinary else .64 if inclined else .75, glass_g_basis='normal_incidence',
        incidence_correction_factor=.9, incidence_correction_basis=assembly)
    if mixed_door:
        cfg.constructions['door'].glazing_optics = cfg.constructions['window'].glazing_optics.model_copy(
            update={'glazing_fraction': .4})
    cfg.solar_evidence = SolarEvidence(method='iso52016_detailed' if inclined or split or ordinary else 'cz264_annex5_c5_simplified',
        fixed_shading_factor=dict(value=.5, source_basis=assembly),
        opaque_absorptance_by_construction={key:dict(value=construction.absorptance, source_basis=assembly)
            for key,construction in cfg.constructions.items() if key != 'window'})
    if ordinary:
        from backend.penb_solar_weather import DistantShading
        cfg.element_shading = {'glass': DistantShading(method='iso52010_distant_method1',
            source_basis=assembly, surface_base_height_m=.5, surface_vertical_height_m=1.5,
            gbxml_to_skyline_datum_offset_m=0, skyline=[dict(upper_azimuth_deg=360,
                obstacle_height_m=4.5, horizontal_distance_m=5)])}
    elif curtain:
        with patch('backend.source_data.require_ready'):
            exchange = geometry_exchange(doc)
        audit = exchange['audit']
        assert audit['schema_valid'], audit.get('errors')
        if inclined:
            doc.settings.north = audit['model_north_deg']
        pane, = audit['openings']
        host, glass = pane['parent_surface'], pane['source_opening']
        transmittance = dict(whole_u_w_m2k=.57)
        if joints:
            transmittance = dict(u_calculation=dict(method='single_area', system='structural_sealant_glazing',
                area_terms={'panel':dict(kind='panel', area_m2=17.5, u_w_m2k=.35),
                            'glazing':dict(kind='glazing', area_m2=11.5, u_w_m2k=.9)},
                thermal_joint_flows={'joint':dict(source_basis=assembly,
                    source_method='iso10211_iso10077_2_2d', adiabatic_cutoffs=True, screws_2d='none',
                    total_heat_flow_w=17.375, temperature_difference_k=20.,
                    fillings=[dict(area_term_id='glazing', model_area_m2=.5),
                              dict(area_term_id='panel', model_area_m2=.75)],
                    dimensions=dict(model_joint_area_m2=.25, installed_joint_area_m2=1.))}))
        if components:
            transmittance = dict(u_calculation=dict(method='component', system='stick', area_terms={
                'panel':dict(kind='panel', area_m2=18., u_w_m2k=.30),
                'glazing':dict(kind='glazing', area_m2=9., u_w_m2k=.80),
                'frame':dict(kind='frame', area_m2=3., u_w_m2k=1.20),
            }, linear_terms={'glass-edge':dict(kind='frame_glazing', length_m=6., psi_w_mk=.15)}))
        total_area, opening_area, tilt = 30., 12., 90.
        part_conductances = {host:5.4, glass:11.7}
        glass_area, shadow = 9., {}
        if inclined:
            import numpy as np
            from lxml import etree
            from backend.penb_exchange import NS

            total_area = next(row['gross_area_m2'] for row in audit['surfaces'] if row['source_surface'] == host)
            opening_area = pane['area_m2']
            root = etree.fromstring(exchange['xml'].encode())
            ns = {'g':NS}
            vertices = next(el for el in root.findall('g:Campus/g:Surface/g:Opening', ns)
                            if el.findtext('g:Name', namespaces=ns) == glass)
            gross = np.asarray([[float(coordinate.text) for coordinate in point.findall('g:Coordinate', ns)]
                for point in vertices.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint', ns)])
            north = math.radians(audit['model_north_deg'])
            gross = gross @ np.array([[math.cos(north),-math.sin(north),0.],
                                      [math.sin(north),math.cos(north),0.],[0.,0.,1.]])
            clean = gross.mean(axis=0) + .8*(gross-gross.mean(axis=0))
            normal = np.cross(clean[1]-clean[0],clean[-1]-clean[0])
            normal /= np.linalg.norm(normal)
            if normal[2] < 0:
                normal = -normal
            tilt = math.degrees(math.acos(normal[2]))
            shadow = {glass:dict(source_basis=assembly, glass_vertices_m=clean.tolist(),
                opaque_obstacles_m=[(clean+.3*normal).tolist()])}
            glass_area = .64 * opening_area
            part_conductances = {host:.57*(total_area-opening_area), glass:.57*opening_area}
        door = dict(door_part_kinds={glass:'mixed'}, mixed_door_translucent_areas_m2={glass:6.}) if mixed_door else {}
        cfg.curtain_walls = {host:CurtainWall(**transmittance, **door, total_module_area_m2=total_area,
            translucent_module_area_m2=6. if mixed_door else opening_area, installed_tilt_deg=tilt, module_source_basis=assembly,
            assembly_interfaces_included=True, building_junctions_excluded=True,
            part_conductances_w_k=part_conductances, net_glass_areas_m2={glass:4.8 if mixed_door else glass_area},
            net_glass_shadow_geometry=shadow)}
    else:
        cfg.projected_skylights = {'sky':ProjectedSkylight(projected_area_m2=12, heat_transfer_area_m2=18,
            declared_u_w_m2k=1.10, declared_area_basis='heat_transfer_surface',
            complete_installed_assembly_including_any_curb=True, declared_for_actual_installed_inclination=True,
            installed_envelope_plane_tilt_deg=0, vertical_translucent_area_m2=4, vertical_opaque_area_m2=2,
            source_basis=assembly, uniform_projection_allocation_basis=assembly if split else None,
            optics=dict(method=('ISO52016-C5b-AnnexF-documented-facet-shading' if split
                else 'ISO52016-Eq69-C5-unobstructed-glazing-facets'),
                shadow_geometry=(dict(source_basis=assembly,
                    facet_vertices_m=[[(0,0,0),(4,0,0),(4,2,0),(0,2,0)],[(4,0,0),(5.5,0,0),(5.5,2,0),(4,2,0)]],
                    opaque_obstacles_m=[[(1,.5,1),(5,.5,1),(5,2,1),(1,2,1)]]) if split else None),
                source_basis=assembly, facets=[
                    dict(azimuth_deg=0, tilt_deg=0, net_glazing_area_m2=8, glass_g_at_normal_incidence=.65, incidence_correction_factor=.80),
                    dict(azimuth_deg=0, tilt_deg=0 if split else 90, net_glazing_area_m2=3, glass_g_at_normal_incidence=.45, incidence_correction_factor=.95)]))}
    # The current compiler emits orientation names from geometry. Use the same
    # archived MPO source clock/DNI as the earlier independent C.5 witness.
    planes = {key:dict(azimuth_deg=az,tilt_deg=tilt) for key,az,tilt in (
        ('HOR',0,0), ('PV',cfg.pv.azimuth_deg,cfg.pv.tilt_deg), ('a0t180',0,180), ('a0t0',0,0),
        ('a180t90',180,90), ('a90t90',90,90), ('a0t90',0,90), ('a270t90',270,90))}
    if not (curtain or ordinary):
        planes.update(projected_skylight_a0t0=dict(azimuth_deg=0,tilt_deg=0),
            projected_skylight_a0t90=dict(azimuth_deg=0,tilt_deg=90))
    if inclined or split:
        from backend.penb_project_adapter import compile_project
        with patch('backend.source_data.require_ready'):
            planes = compile_project(doc, cfg)['plane_definitions']
    solar_input = json.loads((FIXTURE/'configuration.json').read_text())['solar_perez']
    from backend.penb_solar_iso import SolarInput
    if not ordinary:
        cfg.solar_perez = SolarInput.model_validate(solar_input | dict(planes=planes))
    else:
        cfg.solar_transposition = 'perez_mpo_midpoint_research'
    if services_case:
        from backend.penb_thermal_bridge_inventory import Inventory
        zone_id, = cfg.zones
        cfg.zones[zone_id].cooling_enabled = True
        cfg.zones[zone_id].mechanical_ventilation = True
        cfg.cooling_eer = 3.
        cfg.thermal_bridge_delta_u = 0.
        bridge = source(doc, 'junctions', 'Vnější napojení na budovu: 4 m × 0,075 W/(m K) a dvě kotvy × 0,02 W/K. '
            'Vnitřní spoje sestav a obruba světlíku jsou ve vlastním U sestavy a v tomto soupisu nejsou.')
        connection = dict(zone_id=zone_id, boundary='outdoors',
            actual_geometry_applicability_basis=bridge, counted_in_element_U_or_other_detail=False)
        if curtain:
            connection['source_surface_ids'] = [host]
        else:
            with patch('backend.source_data.require_ready'):
                aperture, = geometry_exchange(doc)['audit']['openings']
            connection.update(source_surface_ids=[aperture['source_opening'], aperture['parent_surface']],
                projected_skylight_external_junction_basis=bridge)
        cfg.detailed_thermal_bridges = Inventory(method='source-bound-exterior-psi-chi-inventory',
            source_basis=bridge, dimension_system='internal', model_dimension_convention_basis=bridge,
            complete_exterior_detail_survey_basis=bridge, no_duplicate_ground_or_element_corrections_basis=bridge,
            details=[dict(connection, id='outer-junction', kind='linear', length_m=4., source=dict(
                method='documented-linear-psi', source_basis=bridge, dimension_system='internal', psi_w_mk=.075)),
                dict(connection, id='outer-anchor', kind='point', count=2, source=dict(
                method='documented-point-chi', source_basis=bridge, dimension_system='internal', chi_w_k=.02))])
        if mixed_door:
            from test_penb_reference_hvac import attach_hourly_reference
            cfg.requirement_reference_regime = 'nzeb_2022'
            attach_hourly_reference(cfg, ['classification', 'requirement'])
    if equal_temperature_bridge:
        from backend.penb_thermal_bridge_inventory import Inventory

        zone_id, = cfg.zones
        cfg.thermal_bridge_delta_u = 0.
        bridge = source(doc, 'junctions', 'Syntetická adaptace Physibel B17, tabulka 1. '
            'Obě vnitřní prostředí mají v modelu stejnou teplotu a patří do jedné zóny. '
            'Samostatné vnější spoje délky 4 m mají Ψ = 0,0308 a 0,0498 W/(m K). '
            'Oba leží mimo vnitřní spoje zahrnuté v Ucw. Ostatní vnější vazby mají nulový příspěvek.')
        cfg.detailed_thermal_bridges = Inventory(method='source-bound-exterior-psi-chi-inventory',
            source_basis=bridge, dimension_system='internal', model_dimension_convention_basis=bridge,
            complete_exterior_detail_survey_basis=bridge, no_duplicate_ground_or_element_corrections_basis=bridge,
            details=[dict(id=identifier, kind='linear', zone_id=zone_id, boundary='outdoors',
                source_surface_ids=[host], actual_geometry_applicability_basis=bridge,
                counted_in_element_U_or_other_detail=False, length_m=4., source=dict(method='documented-linear-psi',
                    source_basis=bridge, dimension_system='internal', psi_w_mk=psi))
                for identifier, psi in (('side-a', .0308), ('side-b', .0498))])
    records = penb.input_map(doc)
    records['identity']['value']['address'] = cfg.address
    records['geometry']['value']['north_deg'] = doc.settings.north
    records['zones']['value']['assignments'] = [dict(zone_id=zid,profile_id='Obyt2',residential=True,
        conditioned=True) for zid in cfg.zones]
    records['climate']['value']['sha256'] = penb_climate.EXPECTED_SHA256
    records['profiles']['value']['profile_ids'] = ['Obyt2']
    records['dhw']['value'] = dict(installed=False)
    if services_case:
        records['cooling']['value'] = dict(installed=True, details='Doložené přímé zónové chlazení s EER 3.')
        records['ventilation']['value'] = dict(mode='mechanical', details='Doložené rovnotlaké větrání.')
    for item in records['opaque']['value']['constructions']:
        item['u_w_m2k'] = cfg.constructions[item['id']].u_w_m2k
    raw = cfg.model_dump(mode='json')
    for group,fields in penb_workflow.GROUP_FIELDS.items():
        records[group]['value']['calculation'] = {key:raw[key] for key in fields if key in raw}
    for field in ['constructions','reference_un20']:
        records['opaque']['value']['calculation'][field] = {k:v for k,v in raw[field].items() if k not in ('door','window')}
        records['openings']['value']['calculation'][field] = {k:raw[field][k] for k in ('door','window')}
    area_asset = kind if ordinary or curtain and not inclined else 'plan'
    def ref(asset_id):
        return dict(asset_id=asset_id, page=1, locator='Údaje kontrolního zadání', method='text')
    records['reference_area'].update(value=records['reference_area']['value'] | dict(value_m2=80),
        source_refs=[dict(asset_id=area_asset,page=1)])
    doc = penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    index = {row['key']:i for i,row in enumerate(doc.penb['inputs'])}
    area_fact = dict(id='evp',subject='Vnější rozměry zóny',property='external_energy_reference_area_m2',
        status='documented',value=80.,unit='m2',scope='whole_building',
        targets=[f"/penb/inputs/{index['reference_area']}/value/value_m2"],source_refs=[ref(area_asset)],
        note='Syntetický půdorys 10 × 8 m, vnější vztažná plocha 80 m².')
    prefix = f"/penb/inputs/{index['openings']}/value/calculation/"
    if ordinary:
        prefix = f"/penb/inputs/{index['shading']}/value/calculation/"
        operand = 'element_shading/glass'
        value = cfg.element_shading['glass'].model_dump(mode='json')
    elif components or joints:
        operand = f'curtain_walls/{host}/u_calculation'
        value = cfg.curtain_walls[host].u_calculation.model_dump(mode='json')
    elif curtain:
        operand, value = f'curtain_walls/{host}/whole_u_w_m2k', .57
    else:
        operand, value = 'projected_skylights/sky/declared_u_w_m2k', 1.10
    assembly_fact = dict(id='assembly-u',subject='Venkovní výplň' if ordinary else 'Celá zabudovaná sestava',
        property='fixed_obstacle' if ordinary else 'assembly_u',
        status='documented',value=value,unit='JSON' if ordinary or components else 'W/(m2 K)',scope='elements',
        targets=[prefix+operand],source_refs=[ref(kind)],note='Podklady prostupu celé sestavy na určené ploše.')
    facts = [area_fact, assembly_fact]
    if services_case or equal_temperature_bridge:
        facts.append(dict(id='external-junctions', subject='Vnější tepelné vazby', property='bridge_inventory',
            status='documented', value=cfg.detailed_thermal_bridges.model_dump(mode='json'),
            unit='JSON', scope='elements', source_refs=[ref('junctions')], note='Doložené spoje k budově.',
            targets=[f"/penb/inputs/{index['bridges']}/value/calculation/detailed_thermal_bridges"]))
    pages = [dict(asset_id=asset['id'],page=1,status='extracted',method='text',
        fact_ids=[row['id'] for row in facts if row['source_refs'][0]['asset_id']==asset['id']],
        note='Kontrolní zadání přečteno a použité hodnoty přeneseny.') for asset in doc.evidence]
    doc = source_data.record(doc, source_data.Record(revision=doc.revision,facts=facts,pages=pages))
    if prepare_reporting is not None:
        doc = prepare_reporting(doc)
    if not mixed_door:
        return doc
    from backend import penb_assessment
    from test_penb_reference_hvac import active_profiles
    body = penb_pipeline.Request(revision=doc.revision,
        legal_scope=legal_request('new_building', area=80) | dict(building_id=doc.id))
    workflow = penb_workflow.report(doc)
    current, _ = penb_pipeline._configuration(body, workflow)
    _, compiled, refs = penb_assessment.prepare_preview(doc,
        PreviewRequest(revision=doc.revision, configuration=current), evidence_workflow=workflow)
    active = active_profiles(current, compiled, refs)
    # The common test factory supplies a 50% exchanger for generic active
    # VZT tests. This particular residential comparator explicitly models
    # both references without sensible recovery, with their heaters retained.
    for purpose in ('classification', 'requirement'):
        reference_zone, = active.ahu[purpose].zones
        assert reference_zone.reference_annual_heating_recovery_efficiency == 0.
        reference_zone.sensible_recovery_efficiency = 0.
    description = 'Rovnotlaká VZT: venkovní přívod, aktivní ohřívač, vlastní reference, jmenovitý průtok 500 m³/h.'
    if prepare_reporting is not None:
        description = ('Syntetická rovnotlaká VZT AHU1: venkovní přívod, aktivní ohřívač, '
                       'jmenovitý průtok 500 m³/h a jmenovitý výkon ohřívače 10 kW. '
                       'Hodnocená jednotka má 50 % citelného zpětného získávání tepla. Obě obytné '
                       'reference mají vlastní ohřívač a přívod bez citelného zpětného získávání tepla (0 %).')
    nameplate = source(doc, 'ahu', description)
    row = penb.input_map(doc)['ventilation']
    row['value']['pipeline_systems'] = {
        k:v for k,v in active.model_dump(mode='json').items() if k in ('ahu', 'coil_supplies')}
    if prepare_reporting is not None:
        row['value']['pipeline_systems']['ahu_nameplates'] = {'actual': dict(system_id='AHU1',
            nominal_supply_flow_m3_h=500., nominal_heating_output_kw=10., source_basis=nameplate)}
    row['source_refs'] = [dict(asset_id='ahu', page=1)]
    doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision, inputs=[row]))
    return source_data.record(doc, source_data.Record(revision=doc.revision,
        facts=[dict(id='active-ahu', subject='Rovnotlaká aktivní VZT', property='ahu_design',
            status='documented', value=row['value']['pipeline_systems'], unit='JSON',
            scope='whole_building', source_refs=[ref('ahu')], note='Přenos vlastních návrhů všech tří rolí.',
            targets=[f"/penb/inputs/{index['ventilation']}/value/pipeline_systems"])],
        pages=[dict(asset_id='ahu', page=1, status='extracted', method='text', fact_ids=['active-ahu'],
            note='Podklad aktivní VZT přečten a přenesen.')]))


def assert_detailed(result, kind):
    import numpy as np
    from backend import penb_solar
    from backend.penb_solar_acceptance import _manual
    from backend.penb_shading import reference_orientation

    cfg = result['configuration']
    if kind == 'skylight-split':
        facets = [(0., 0., 8., .65*.80), (0., 0., 3., .45*.95)]
        expected_area, expected_h = 18., 19.8
    else:
        declaration, = cfg['curtain_walls'].values()
        glass, = declaration['net_glass_shadow_geometry'].values()
        points = np.asarray(glass['glass_vertices_m'])
        u, v = points[1]-points[0], points[-1]-points[0]
        width, height = np.linalg.norm(u), np.linalg.norm(v)
        u, v = u/width, v/height
        normal = np.cross(u,v)
        if normal[2] < 0:
            normal = -normal
        tilt = math.degrees(math.acos(normal[2]))
        azimuth = math.degrees(math.atan2(normal[0],normal[1])) % 360
        facets = [(azimuth, tilt, width*height, .60*.90)]
        expected_area = 2.1216/math.cos(math.radians(tilt))
        expected_h = expected_area*.57
    weather = penb_solar.mpo_perez(penb_climate.hourly(),
        {str(i):dict(azimuth_deg=az, tilt_deg=tilt) for i,(az,tilt,*_) in enumerate(facets)})
    altitude = np.radians(weather['geometry']['altitude_deg'])
    azimuth = np.radians(weather['geometry']['azimuth_north_clockwise_deg'])
    actual, reference = [], []
    for i,(az,tilt,area,g) in enumerate(facets):
        if kind == 'skylight-split':
            # Analytic overlap of the projected obstacle with each glass rectangle.
            cot = np.divide(1.,np.tan(altitude),out=np.zeros_like(altitude),where=altitude>0)
            dx,dy = -cot*np.sin(azimuth),-cot*np.cos(azimuth)
            start,end = ((0.,4.),(4.,5.5))[i]
            x = np.maximum(0.,np.minimum(end,5.+dx)-np.maximum(start,1.+dx))
            y = np.maximum(0.,np.minimum(2.,2.+dy)-np.maximum(0.,.5+dy))
            fraction = np.where(altitude>0,1.-x*y/area,1.)
        else:
            # The congruent parallel plate casts a translated rectangle on the glass.
            ray = np.column_stack((np.cos(altitude)*np.sin(azimuth),
                                   np.cos(altitude)*np.cos(azimuth),np.sin(altitude)))
            dot = ray@normal
            facing = (altitude>0)&(dot>1e-8)
            distance = np.divide(.3,dot,out=np.zeros_like(dot),where=facing)
            overlap = np.maximum(0.,1.-abs(distance*(ray@u))/width)*np.maximum(0.,1.-abs(distance*(ray@v))/height)
            fraction = np.where(facing,1.-overlap,1.)
        assert np.any((fraction>.1)&(fraction<.9))
        components = weather['plane_components'][str(i)]
        incident = np.asarray(components['direct_and_circumsolar_w_m2'])*fraction+components['diffuse_w_m2']
        blind = (np.asarray(_manual(np.concatenate((incident[-744:],incident)))[744:])
                 if reference_orientation(az,tilt)['eligible'] else 1.)
        actual.append(area*g*math.fsum(incident)/1000.)
        reference.append(area*.45*math.fsum(incident*blind)/1000.)
    rows = [row for row in result['protocol']['envelope_table']['rows']
            if row['kind']=='curtain_wall' or row.get('projected_skylight')]
    assert math.fsum(row['area_m2'] for row in rows) == pytest.approx(expected_area)
    assert math.fsum(row['area_m2']*row['construction_u_w_m2k'] for row in rows) == pytest.approx(expected_h)
    for role, wanted in [('actual',actual),('reference',reference),('reference_requirement',reference)]:
        value = result['cases'][role]['thermal']['annual_balance']['transmitted_solar_kwh']
        assert value == pytest.approx(math.fsum(wanted), abs=1e-6)
    review = result['pipeline_readiness']['method_review']
    assert review['special_envelope_review']['thermal_and_part_f_verified'], review['blockers']
    assert review['special_envelope_review']['method'] == 'assembly_AnnexF_C5b'
    ids = {item['id'] for item in review['blockers']}
    assert not ids & {'curtain_wall_method_acceptance','projected_skylight_method_acceptance','solar','reference_shading'}
    assert 'solar_obstacle_operator_definition' not in ids
    assert review['special_envelope_review']['fixed_obstacle_operator']['attenuated_component'] == 'beam_and_circumsolar_once'


def test_skylight_junction_requires_separate_original_and_roof(tmp_path, monkeypatch):
    from backend.penb_project_adapter import compile_project

    monkeypatch.setattr(store, 'DATA', tmp_path/'data')
    store.init()
    doc = store.save(setup_case('skylight-services'))
    configuration = penb_workflow.configuration(doc)
    detail = configuration.detailed_thermal_bridges.details[0]
    evidence = detail.projected_skylight_external_junction_basis
    detail.projected_skylight_external_junction_basis = None
    with pytest.raises(ValueError, match='vyloučení obruby'):
        compile_project(doc, configuration)
    detail.projected_skylight_external_junction_basis = evidence
    detail.source_surface_ids = detail.source_surface_ids[:1]
    with pytest.raises(ValueError, match='průmět a jeho střechu'):
        compile_project(doc, configuration)


@pytest.mark.parametrize('kind', ['curtain-wall', 'curtain-wall-components', 'skylight',
                                 'curtain-wall-joints', 'curtain-wall-inclined', 'skylight-split', 'window-c5b',
                                 'curtain-wall-door-active', 'skylight-services', 'curtain-wall-bridge-one-zone'])
def test_independent_special_envelope_through_penb_pdf(kind,tmp_path,monkeypatch):
    curtain = kind.startswith('curtain-wall')
    monkeypatch.setattr(store,'DATA',tmp_path/'data')
    store.init()
    doc = store.save(setup_case(kind))
    if kind == 'skylight':
        no_openings = penb.input_map(doc)['openings'] | dict(status='not_applicable',value=None)
        with pytest.raises(ValueError, match='Model obsahuje výplně'):
            penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[no_openings]))
    body = dict(revision=doc.revision, legal_scope=legal_request('new_building',area=80) | dict(building_id=doc.id))
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response = client.post(f'/api/projects/{doc.id}/penb/pipeline/preview', json=body)
        assert response.status_code==200, response.text
        preview = response.json()
        assert preview['ready_to_calculate'], (preview['blockers'],preview['questions'])
        job = store.new_job(doc.id,'penb-pipeline',doc.revision)
        request = penb_pipeline.RunRequest.model_validate(body | dict(preview_sha256=preview['preview_sha256']))
        penb_pipeline.worker(job,doc,request)
        job = store.get_job(job['id'])
        assert job['status']=='complete', job.get('error')
        directory = store.DATA/'penb-pipeline'/doc.id/job['id']
        output = Path(os.environ['REBUILD_SPECIAL_ENVELOPE_REPORTS']) / kind if 'REBUILD_SPECIAL_ENVELOPE_REPORTS' in os.environ else tmp_path/'out'
        output.mkdir(parents=True,exist_ok=True)
        for name in ('penb.pdf', 'result.json', 'protocol-data.json', 'configuration.json', 'pipeline-readiness.json'):
            shutil.copyfile(directory/name, output/name)
        result = job['result']
        file_response = client.get(result['files']['penb.pdf'])
        assert file_response.status_code == 200
        with fitz.open(stream=file_response.content,filetype='pdf') as report:
            assert len(report) >= 2
            assert 'průkaz energetické náročnosti' in ''.join(page.get_text() for page in report).casefold()
            pages_f = [page.get_text() for page in report if 'F – Obálka budovy' in page.get_text()]
            label = 'Lehký obvodový plášť' if curtain else 'Projekční světlík'
            if kind != 'window-c5b':
                assert sum(page.count(label) for page in pages_f) == (2 if kind == 'skylight-split' else 1)
            expected_row = ('3,000\n1,100' if kind == 'window-c5b' else
                            '30,000\n0,570' if curtain else '18,000\n1,100')
            if kind == 'skylight-split':
                expected_row = '9,000\n1,100'
            if kind == 'curtain-wall-inclined':
                declaration, = result['configuration']['curtain_walls'].values()
                expected_row = f"{declaration['total_module_area_m2']:.3f}\n0.570".replace('.', ',')
            assert expected_row in ''.join(pages_f)
            if kind == 'skylight':
                assert 'průmět v rovině střechy' in ' '.join(''.join(pages_f).split())
            if kind in {'curtain-wall-door-active', 'skylight-services'}:
                pages_g = ' '.join(page.get_text() for page in report if 'G – Technické systémy' in page.get_text())
                assert 'chlazení' in pages_g.casefold() and 'větrání' in pages_g.casefold()
        if kind in {'curtain-wall-inclined', 'skylight-split'}:
            assert_detailed(result, kind)
            return
        if kind == 'window-c5b':
            review = result['pipeline_readiness']['method_review']
            assert review['special_envelope_review']['method'] == 'openings_AnnexF_C5b', review['blockers']
            assert review['special_envelope_review']['fixed_obstacle_operator']['attenuated_component'] == 'beam_and_circumsolar_once'
            assert not {item['id'] for item in review['blockers']} & {
                'solar', 'reference_shading', 'solar_obstacle_operator_definition'}
            # DEKSOFT HOD 1012324, same fixed shading and actual aperture/optics.
            for role, expected in [('actual', 877.324748402910),
                                   ('reference', 382.361680713476),
                                   ('reference_requirement', 382.361680713476)]:
                assert result['cases'][role]['thermal']['hours_calculated'] == 8760
                assert result['cases'][role]['thermal']['annual_balance']['transmitted_solar_kwh'] == pytest.approx(expected, abs=1e-6)
            return
        actual_solar, reference_solar = oracle(kind)
        services_case = kind in {'curtain-wall-door-active', 'skylight-services'}
        equal_temperature_bridge = kind == 'curtain-wall-bridge-one-zone'
        expected_h, ref_h, area = ((17.1, 16.38, 30.) if curtain else (19.8, 18.9, 18.))
        if kind == 'curtain-wall-door-active':
            ref_h = .7 * (24. * .30 + 6. * 1.50)
        bridge_h = .34 if services_case else .3224 if equal_temperature_bridge else 268*.05
        expected_total_h = (78*.8 + 80*.5 + 80*.3 + expected_h + bridge_h
                            if curtain else 108*.8 + 80*.5 + 68*.3 + expected_h + bridge_h)
        assert result['envelope_actual']['area_m2'] == pytest.approx(268.)
        assert result['envelope_actual']['htr_w_k'] == pytest.approx(expected_total_h)
        assert result['envelope_actual']['mean_u_w_m2k'] == pytest.approx(expected_total_h / 268.)
        f_rows = result['protocol']['envelope_table']['rows']
        if kind == 'curtain-wall-joints':
            joint, = [row['u_calculation']['thermal_joint_flows']['joint'] for row in f_rows if row['kind'] == 'curtain_wall']
            assert joint['installed_joint_conductance_w_k'] == pytest.approx(.625)
        if curtain:
            part, = [row for row in f_rows if row['kind'] == 'curtain_wall']
        else:
            part, = [row for row in f_rows if row.get('projected_skylight')]
        assert part['area_m2'] == pytest.approx(area)
        assert part['construction_u_w_m2k'] * area == pytest.approx(expected_h)
        assert part['reference_construction_u_w_m2k'] * area == pytest.approx(ref_h)
        if kind == 'curtain-wall-door-active':
            door, = [row for row in part['curtain_wall_parts'] if 'mixed_door_areas_m2' in row]
            assert door['mixed_door_areas_m2'] == {'opaque':6., 'translucent':6.}
            wall, = result['configuration']['curtain_walls'].values()
            assert list(wall['net_glass_areas_m2'].values()) == [4.8]
        if services_case:
            assert result['protocol']['envelope_table']['thermal_bridges_w_k'] == pytest.approx(.34)
            for role in ('actual', 'reference', 'reference_requirement'):
                uses = result['cases'][role]['systems']['end_uses']
                assert uses['ventilation'] > 0
                assert uses['cooling'] > 0 if role == 'actual' else uses['cooling'] >= 0
        if equal_temperature_bridge:
            assert result['protocol']['envelope_table']['thermal_bridges_w_k'] == pytest.approx(.3224)
            for envelope in result['envelope_references_by_purpose'].values():
                assert envelope['thermal_bridges_w_k'] == pytest.approx(268*.02*.7)
        for role, expected_solar in [('actual',actual_solar),('reference',reference_solar),
                                    ('reference_requirement',reference_solar)]:
            thermal = result['cases'][role]['thermal']
            assert thermal['hours_calculated'] == 8760
            assert thermal['annual_balance']['transmitted_solar_kwh'] == pytest.approx(expected_solar, abs=1e-7)
            if kind == 'curtain-wall-door-active':
                assert thermal['active_ahu_supply_audit']
        readiness = result['pipeline_readiness']['method_review']
        assert readiness.get('special_envelope_review',{}).get('thermal_and_part_f_verified') is True, readiness['blockers']
        expected_kind = 'curtain_wall' if curtain else 'projected_skylight'
        assert readiness['special_envelope_review']['kind'] == expected_kind
        unrelated = {row['id'] for row in readiness['blockers']}
        assert not unrelated & {expected_kind+'_method_acceptance','solar','reference_shading','solar_obstacle_operator_definition'}
        if services_case or equal_temperature_bridge:
            assert 'detailed_thermal_bridge_used_chain' not in unrelated
            assert readiness['special_envelope_review']['declared_external_bridge_inventory_verified']
        assert 'protocol_H' in unrelated and not result['pipeline_readiness']['can_generate_complete_unsigned_penb']
