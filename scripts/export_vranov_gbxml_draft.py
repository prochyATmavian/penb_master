"""Export the saved public exterior as explicitly provisional geometric sectors.

Does not repair/approve a project or bypass its simulation/physical-quality gates.
Uses the native piecewise cell compiler directly for a geometry-only artifact.
The later unresolved scan assembly is intentionally excluded, with source receipt.
"""
import hashlib
import json
import math
import zipfile
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely.geometry import Polygon

from backend.document_building import Recipe, roof_plane_profile
from backend.energy_surfaces import compile_surfaces, enclosure
from backend.geometry import area
from backend.models import Document
from backend.penb_exchange import NS, SCHEMA, identifier, node, polygon
from backend.thermal_mesh import enclosure_audit, node_rings, vector_area, vertices, write_vertices


ROOT = Path(__file__).resolve().parents[1]
PID = '5b25f488-7f78-4dc9-b8f1-5f153a7015c5'
SOURCE = ROOT / 'data/exports' / (PID + '-replay-r46.zip')
OUT = ROOT / 'output/gbxml/hasicska-zbrojnice-vranov'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(SOURCE) as archive:
        source_bytes = archive.read('snapshot.json')
    doc = Document.model_validate_json(source_bytes)
    recipe = Recipe.model_validate(doc.reconstruction['document_recipe']['parameters'])
    # A separate file-only geometric representation, never saved as a project.
    geometry = Document(id=doc.id, name=doc.name, rooms=doc.rooms, settings=doc.settings)
    gable = next(b for b in recipe.blocks if b.roof_kind == 'gable')
    geometry.thermal_roof = roof_plane_profile(
        gable, Polygon(next(r for r in geometry.rooms if r.id == gable.id).polygon))
    compiled = compile_surfaces(geometry)
    closure = enclosure(geometry, compiled)
    if not closure['closed']:
        raise ValueError('Geometric sectors are not closed.')

    warnings = [
        'PRACOVNÍ GEOMETRIE OBÁLKY; nejde o schválený tepelný model ani zadání PENB.',
        'Tři Space jsou geometrické sektory veřejného modelu, nikoli tři potvrzené místnosti nebo tepelné zóny.',
        'Později přidaných 12 scanových zón není zahrnuto: jejich návaznosti a vazba na obálku nejsou vyřešené.',
        'Sedlová střecha včetně prostoru pod ní je v prostředním geometrickém sektoru; vnitřní stropy ani podlaží se tím nepotvrzují.',
        'Sedm otvorů pochází z veřejného fasádního receptu; skryté fasády a přesné rozměry výplní nejsou zaměřené.',
        'Plochy a objemy jsou geometrické, nikoli ověřené vnitřní/vnější rozměry pro PENB.',
        'Základna je v pracovní nule modelu; skutečná tepelná hranice vůči zemině není doložená.',
        'Materiály, U, g, HVAC, TV, FVE, počasí, okolí a stínění nejsou součástí souboru.',
        'Ověření XML schématu a uzavřenosti nedokládá import v konkrétním cílovém programu.',
    ]
    root = E.Element('{' + NS + '}gbXML', nsmap={None: NS}, version='7.03',
        temperatureUnit='C', lengthUnit='Meters', areaUnit='SquareMeters',
        volumeUnit='CubicMeters', useSIUnitsForResults='true')
    campus = node(root, 'Campus', id='campus_vranov')
    location = node(campus, 'Location')
    node(location, 'Name', 'Hasičská zbrojnice Vranov č.p. 279')
    node(location, 'ZipcodeOrPostalCode', '66432')
    node(location, 'Longitude', doc.settings.longitude)
    node(location, 'Latitude', doc.settings.latitude)
    north = doc.site_context['registration']['north_deg']
    node(location, 'CADModelAzimuth', f'{north:.9f}')
    building = node(campus, 'Building', id='building_vranov', buildingType='Unknown')
    node(building, 'Name', 'Hasičská zbrojnice Vranov – pracovní obálka')
    node(building, 'Description', ' '.join(warnings))
    node(building, 'Area', f'{sum(area(r) for r in geometry.rooms):.6f}')

    # Canonical conforming vertex rings, identical on both sides of contacts.
    faces = {}
    for f in compiled['walls']:
        faces[f['id']] = dict(zone_name=f['room'], surface_type='Wall',
            outside_boundary_condition='Surface' if f['adjacent'] else 'Outdoors',
            outside_boundary_condition_object=f['adjacent'])
        write_vertices(faces[f['id']], np.round(f['vertices'], 6))
    for f in compiled['horizontal']:
        faces[f['id']] = dict(zone_name=f['room'], surface_type=f['kind'],
            outside_boundary_condition=f['boundary'], outside_boundary_condition_object=f['adjacent'])
        write_vertices(faces[f['id']], np.round(f['vertices'], 6))
    node_rings(faces)
    volumes = {r['zone_id']: r['geometric_volume_m3'] for r in closure['zones']}
    space_ids = {r.id: identifier('space', r.id) for r in geometry.rooms}
    for room in geometry.rooms:
        space = node(building, 'Space', id=space_ids[room.id])
        node(space, 'Name', room.name)
        node(space, 'Description', 'Geometrický sektor obálky; dispozice a tepelný režim nejsou ověřené.')
        node(space, 'Area', f'{area(room):.6f}')
        node(space, 'Volume', f'{volumes[room.id]:.6f}')
        shell = node(node(space, 'ShellGeometry', id=identifier('shell', room.id), unit='Meters'), 'ClosedShell')
        for f in faces.values():
            if f['zone_name'] != room.id:
                continue
            loop = node(shell, 'PolyLoop')
            for point in vertices(f):
                cart = node(loop, 'CartesianPoint')
                for value in point:
                    node(cart, 'Coordinate', f'{value:.6f}')

    wall_map = {f['id']: f for f in compiled['walls']}
    used = set()
    openings = []
    surfaces = []
    construction_roles = set()
    for sid, f in faces.items():
        if sid in used:
            continue
        used.add(sid)
        peer = f.get('outside_boundary_condition_object')
        if peer:
            used.add(peer)
        kind = f['surface_type']
        stype = ('InteriorWall' if kind == 'Wall' else 'InteriorFloor') if peer else (
            'ExteriorWall' if kind == 'Wall' else 'SlabOnGrade' if kind == 'Floor' else 'Roof')
        role = 'interface' if peer else 'wall' if kind == 'Wall' else 'floor' if kind == 'Floor' else 'roof'
        construction_roles.add(role)
        el = node(campus, 'Surface', id=identifier('surface', sid), surfaceType=stype,
            constructionIdRef='construction_' + role, exposedToSun=str(not peer and kind != 'Floor').lower())
        node(el, 'Name', sid)
        node(el, 'Description', 'Pracovní geometrická hranice; skladba ani tepelný režim nejsou přiřazené.')
        node(el, 'AdjacentSpaceId', spaceIdRef=space_ids[f['zone_name']])
        if peer:
            node(el, 'AdjacentSpaceId', spaceIdRef=space_ids[faces[peer]['zone_name']])
        polygon(el, vertices(f))
        for opening in wall_map.get(sid, {}).get('openings', []):
            source_id = wall_map[sid]['opening_sources'][opening.id]
            points = wall_map[sid]['opening_vertices_by_id'][opening.id]
            op = node(el, 'Opening', id=identifier('opening', source_id), coordinatesAbsolute='true',
                openingType='FixedWindow' if opening.kind == 'window' else 'NonSlidingDoor')
            node(op, 'Name', source_id)
            node(op, 'Description', 'Rozměry a poloha podle pracovního veřejného fasádního receptu; tepelné a optické parametry neznámé.')
            polygon(op, points)
            openings.append(dict(id=source_id, kind=opening.kind, area_m2=float(np.linalg.norm(vector_area(np.array(points))))))
        surfaces.append(dict(source_id=sid, adjacent=peer, kind=stype,
            area_m2=float(np.linalg.norm(vector_area(vertices(f))))))
    for role in sorted(construction_roles):
        con = node(root, 'Construction', id='construction_' + role, constructionIsSchematic='true')
        node(con, 'Name', 'UNASSIGNED: ' + role)
        node(con, 'Description', 'Geometric placeholder only; no thermal properties or material layers are asserted.')

    xml = E.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True)
    path = OUT / 'hasicska-zbrojnice-vranov-pracovni-obalka.gbxml'
    path.write_bytes(xml)
    parser = E.XMLParser(resolve_entities=False, no_network=True)
    read = E.parse(str(path), parser)
    E.XMLSchema(E.parse(str(SCHEMA), parser)).assertValid(read)
    ns = {'g': NS}
    all_ids = read.xpath('//@id')
    assert len(all_ids) == len(set(all_ids))
    for el in read.iter():
        for key, value in el.attrib.items():
            if key.endswith('IdRef'):
                assert value in all_ids, value
    # Reconstruct the closed shells from the saved gbXML, not from source meshes.
    readback = {}
    for space in read.xpath('//g:Space', namespaces=ns):
        for i, loop in enumerate(space.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=ns)):
            points = [[float(v.text) for v in point] for point in loop]
            face = dict(zone_name=space.get('id'), outside_boundary_condition='Outdoors')
            write_vertices(face, points)
            readback[space.get('id') + '_' + str(i)] = face
    read_closure = enclosure_audit({'BuildingSurface:Detailed': readback})
    assert read_closure['closed']
    assert len(openings) == sum(len(r.openings) for r in geometry.rooms) == 7
    assert len(read.xpath('//g:Opening', namespaces=ns)) == 7
    for row in read_closure['zones']:
        original_id = next(k for k, v in space_ids.items() if v == row['zone_id'])
        assert abs(row['geometric_volume_m3'] - volumes[original_id]) < 1e-6
    receipt = dict(project_id=doc.id, source_revision=doc.revision,
        source_archive=str(SOURCE.relative_to(ROOT)), snapshot_sha256=hashlib.sha256(source_bytes).hexdigest(),
        scope='public_exterior_geometric_sectors_only', current_scan_thermal_model_exported=False,
        project_modified=False, schema_version='7.03', schema_valid=True,
        xml_sha256=hashlib.sha256(xml).hexdigest(), geometric_sectors=3,
        thermal_zones_verified=False, surface_count=len(surfaces), opening_count=len(openings),
        floor_area_m2=sum(area(r) for r in geometry.rooms),
        geometric_volume_m3=math.fsum(volumes.values()), north_deg=north,
        source_closure=closure, exported_shell_closure=read_closure,
        surfaces=surfaces, openings=openings, warnings=warnings)
    (OUT / 'kontrola-exportu.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    (OUT / 'CTETE-ME.txt').write_text('HASIČSKÁ ZBROJNICE VRANOV č.p. 279 – pracovní gbXML 7.03\n\n'
        'Zdroj: uložený snímek projektu, revize 46; veřejná obálka má tři geometrické sektory.\n'
        'Výsledek: 3 uzavřené geometrické objemy, 7 otvorů, sedlová střecha; schéma XML ověřené.\n\n'
        + '\n'.join('- ' + w for w in warnings) + '\n')
    with zipfile.ZipFile(OUT / 'hasicska-zbrojnice-vranov-gbxml.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        for file in [path, OUT / 'kontrola-exportu.json', OUT / 'CTETE-ME.txt']:
            z.write(file, file.name)
    print(json.dumps({k:receipt[k] for k in ['source_revision','schema_valid','geometric_sectors',
        'surface_count','opening_count','floor_area_m2','geometric_volume_m3']}, ensure_ascii=False))
    print(path)


if __name__ == '__main__':
    main()
