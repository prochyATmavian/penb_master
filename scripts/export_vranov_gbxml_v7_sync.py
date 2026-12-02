"""Synchronise the reviewed Vranov v7 visual geometry to working gbXML v8.

File-only derivative. The native project and v7 GLB are never modified.
Spaces are air volumes: the under-stair wedge is not a bounding box, and
the stair solid is excluded from both PS and Z04. Shared faces are emitted
once, from a planar arrangement, before building each closed Space shell.
"""
import copy
import hashlib
import html
import json
import math
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely import constrained_delaunay_triangles, set_precision
from shapely.geometry import Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import polygonize, unary_union

from backend.glb_structure import geometry as read_glb
from backend.penb_exchange import SCHEMA, identifier, node
from backend.thermal_mesh import enclosure_audit, node_rings, vertices, write_vertices
from scripts.export_vranov_gbxml_rooms import N, components, norm, points, polygon, vector_area

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gbxml/hasicska-zbrojnice-vranov'
WEB = ROOT / 'web/verification/vranov-gbxml-v8'
STEM = 'hasicska-zbrojnice-vranov-aktualni-model-v8'
BASE = OUT / 'hasicska-zbrojnice-vranov-opravene-mistnosti-v5.gbxml'
SCENE = OUT / 'model-3d-v7.json'
GLB = OUT / 'hasicka-vranov-3d-v7.glb'
SOURCE = ROOT / 'artifacts/vranov-gbxml-materials-2026-11-17/rooms-v5/user-corrected-model-r58-v5.json'
GRID = 1e-7


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pieces(region):
    for p in components(region):
        if p.area < 1e-9:
            continue
        if p.interiors:
            yield from constrained_delaunay_triangles(p).geoms
        else:
            yield p


class Plane:
    def __init__(self, vv):
        normal = norm(vv)
        axis = int(np.argmax(abs(normal)))
        if abs(normal[axis]) > 1 - 1e-10:
            normal = np.eye(3)[axis] * np.sign(normal[axis])
        if normal[axis] < 0:
            normal = -normal
        self.n = np.round(normal, 10)
        self.n /= np.linalg.norm(self.n)
        self.d = round(float(np.mean(np.asarray(vv) @ self.n)), 7)
        self.key = (*np.round(self.n, 8), self.d)
        self.o = self.n * self.d
        basis = np.eye(3)[int(np.argmin(abs(self.n)))]
        self.u = np.cross(basis, self.n)
        self.u /= np.linalg.norm(self.u)
        self.v = np.cross(self.n, self.u)

    def project(self, vv):
        a = np.asarray(vv) - self.o
        return set_precision(Polygon(np.c_[a @ self.u, a @ self.v]), GRID)

    def lift(self, shape, sign=1):
        p = orient(shape, sign=sign)
        return self.o + np.asarray(p.exterior.coords[:-1]) @ np.stack([self.u, self.v])


def prism(shape, bottom, top):
    assert top > bottom
    for p in pieces(shape):
        xy = np.asarray(orient(p).exterior.coords[:-1])
        low = np.c_[xy, np.full(len(xy), bottom)]
        high = np.c_[xy, np.full(len(xy), top)]
        yield low[::-1]
        yield high
        for i in range(len(xy)):
            j = (i + 1) % len(xy)
            yield np.array([low[i], low[j], high[j], high[i]])


def profile_extrusion(profile, south, north):
    xz = np.asarray(orient(profile).exterior.coords[:-1])
    low = np.c_[xz[:, 0], np.full(len(xz), south), xz[:, 1]]
    high = np.c_[xz[:, 0], np.full(len(xz), north), xz[:, 1]]
    yield low
    yield high[::-1]
    for i in range(len(xz)):
        j = (i + 1) % len(xz)
        yield np.array([low[i], high[i], high[j], low[j]])


def canonical_nodes(rings):
    """Unify sub-micrometre serialization residues, never scan wall gaps."""
    pts = np.array(sorted({tuple(q) for r in rings.values() for q in vertices(r)}))
    parent = list(range(len(pts)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for i, p in enumerate(pts):
        for j in np.flatnonzero(np.max(abs(pts-p), axis=1) < 5e-7):
            if j <= i:
                continue
            a, b = root(i), root(int(j))
            if a != b:
                parent[b] = a
    targets = {tuple(p): pts[root(i)] for i, p in enumerate(pts)}
    maximum = max(np.linalg.norm(p-targets[tuple(p)]) for p in pts)
    assert maximum < 1e-6, maximum
    for r in rings.values():
        ring = []
        for p in vertices(r):
            q = targets[tuple(p)]
            if not ring or np.linalg.norm(q-ring[-1]) > 1e-8:
                ring.append(q)
        if len(ring) > 1 and np.linalg.norm(ring[0]-ring[-1]) < 1e-8:
            ring.pop()
        assert len(ring) >= 3
        write_vertices(r, ring)
    return float(maximum)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    WEB.mkdir(parents=True, exist_ok=True)
    frozen = {str(p.relative_to(ROOT)): sha(p) for p in [BASE, SCENE, GLB, SOURCE]}
    scene = json.loads(SCENE.read_bytes())
    meta = scene['metadata']
    ps = meta['under_stair_room']
    document = json.loads(SOURCE.read_bytes())
    theta = math.radians(document['site_context']['registration']['rotation_deg'])
    rot = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])

    def local(vv):
        a = np.asarray(vv, float).copy()
        a[:, :2] = a[:, :2] @ rot
        return np.round(a, 7)

    def world(vv):
        a = np.asarray(vv, float).copy()
        a[:, :2] = a[:, :2] @ rot.T
        return np.round(a, 8)

    base = E.parse(str(BASE), E.XMLParser(resolve_entities=False, no_network=True))
    root = copy.deepcopy(base.getroot())
    campus = root.find('g:Campus', N)
    building = campus.find('g:Building', N)
    old_spaces = {s.findtext('g:Name', namespaces=N).split(' · ')[0]: s for s in building.findall('g:Space', N)}
    codes = {s.get('id'): code for code, s in old_spaces.items()}
    space_ids = {code: s.get('id') for code, s in old_spaces.items()}
    space_ids['PS'] = 'space_under_stair_PS'
    old_surfaces = campus.findall('g:Surface', N)
    old_openings = {o.findtext('g:Name', namespaces=N): o for s in old_surfaces for o in s.findall('g:Opening', N)}
    plane_book = {}
    raw = defaultdict(list)
    templates = defaultdict(list)

    def plane(vv):
        candidate = Plane(vv)
        for existing in plane_book.values():
            if np.linalg.norm(existing.n-candidate.n) < 5e-7 and max(abs((np.asarray(vv)-existing.o) @ existing.n)) < 1e-6:
                return existing
        return plane_book.setdefault(candidate.key, candidate)

    def face(code, vv):
        pl = plane(vv)
        shape = pl.project(vv)
        if shape.area > 1e-9:
            raw[pl.key].append(dict(code=code, shape=shape, sign=1 if norm(vv) @ pl.n > 0 else -1))

    for s in old_surfaces:
        vv = local(points(s))
        pl = plane(vv)
        templates[pl.key].append(dict(shape=pl.project(vv), element=s,
            codes=[codes[a.get('spaceIdRef')] for a in s.findall('g:AdjacentSpaceId', N)]))
    for code, s in old_spaces.items():
        if code == 'Z04':
            continue
        for loop in s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N):
            face(code, local([[float(c.text) for c in p] for p in loop]))

    # Dimensions come from the frozen v7 staircase mesh / PS face vertices.
    stair_part = next(p for p in scene['parts'] if p['scope'] == 'stair')
    stair_vertices = local(stair_part['vertices'])
    stair_triangles = stair_vertices[np.asarray(stair_part['faces'])]
    south, north = stair_vertices[:, 1].min(), stair_vertices[:, 1].max()
    floor_part = next(p for p in scene['parts'] if p['id'] == 'ps-floor')
    ps_foot = unary_union([Polygon(t[:, :2]) for t in local(floor_part['vertices'])[floor_part['faces']]])
    east = max(p[0] for p in ps_foot.exterior.coords)
    x0, x1 = stair_vertices[:, 0].min(), stair_vertices[:, 0].max()
    upper = float(meta['rise_m'])
    max_h = float(ps['max_headroom_working_m'])
    room_profile = Polygon([(ps_foot.bounds[0], 0), (east, 0), (east, max_h), (x1, max_h)])
    for vv in profile_extrusion(room_profile, south, north):
        face('PS', vv)

    z04_foot = Polygon(local(points(old_spaces['Z04']))[:, :2])
    well_foot = box(x0, south, east, north)
    hall_foot = set_precision(z04_foot.difference(well_foot), GRID)
    hall_top = 2.745
    for vv in prism(hall_foot, 0, hall_top):
        face('Z04', vv)
    expected_z04_volume = hall_foot.area * hall_top
    treads = defaultdict(list)
    for tri in stair_triangles:
        if np.ptp(tri[:, 2]) < 1e-7 and norm(tri)[2] > .99 and tri[0, 2] < upper - 1e-7:
            treads[round(float(tri[0, 2]), 7)].append(Polygon(tri[:, :2]))
    for z, polys in sorted(treads.items()):
        tread = unary_union(polys)
        expected_z04_volume += tread.area * (upper - z)
        for vv in prism(tread, z, upper):
            face('Z04', vv)

    # Build a conforming surface book. Opposite faces within the same Space
    # are cell internals, not walls. Two different owners share ONE surface.
    faces = []
    for key, items in raw.items():
        pl = plane_book[key]
        boundaries = unary_union([p['shape'].boundary for p in items])
        regions = list(polygonize(boundaries))
        for region in regions:
            if region.area < 1e-9:
                continue
            center = region.representative_point()
            owners = defaultdict(int)
            for item in items:
                if item['shape'].covers(center):
                    owners[item['code']] += item['sign']
            owners = {code: sign for code, sign in owners.items() if sign}
            if not owners:
                continue
            assert len(owners) <= 2 and all(abs(sign) == 1 for sign in owners.values()), (key, owners)
            assert len(owners) == 1 or sum(owners.values()) == 0, (key, owners)
            adjacent = sorted(owners)
            sign = owners[adjacent[0]]
            matches = [t for t in templates[key] if t['shape'].covers(center)]
            # Prefer a source boundary belonging to an unchanged owner.
            matches.sort(key=lambda t: len(set(t['codes']) & set(adjacent)), reverse=True)
            template = matches[0]['element'] if matches else None
            con = template.get('constructionIdRef') if template is not None else 'construction_partition_unknown'
            typ = template.get('surfaceType') if template is not None else 'InteriorWall'
            unresolved = len(adjacent) == 1 and (template is None or 'UNRESOLVED' in template.findtext('g:Description', '', N))
            if len(adjacent) == 2 and not (template is not None and typ == 'Air'):
                typ = 'InteriorFloor' if abs(pl.n[2]) > .9 else 'InteriorWall'
                con = 'construction_interstorey_unknown' if typ == 'InteriorFloor' else 'construction_partition_unknown'
            if abs(pl.n[2]) > .99 and abs(pl.d) < 1e-6:
                typ, con, unresolved = 'SlabOnGrade', 'construction_ground_floor_unknown', False
            if 'Z04' in adjacent and abs(pl.n[2]) > .99 and abs(pl.d-upper) < 1e-6 and len(adjacent) == 2:
                typ, con, unresolved = 'Air', 'construction_virtual_air', False
            if 'PS' in adjacent and len(adjacent) == 1 and pl.n[2] != 0 and pl.d > .1:
                typ, con = 'Ceiling', 'construction_stair_schematic'
                unresolved = True  # Physical opposing face is offset by the stair thickness.
            if 'Z04' in adjacent and len(adjacent) == 1 and matches == []:
                # Stair treads/risers are identified against the frozen mesh.
                if any(Plane(t).key == key and pl.project(t).intersection(region).area > 1e-9 for t in stair_triangles):
                    typ, con, unresolved = ('InteriorFloor' if abs(pl.n[2]) > .9 else 'InteriorWall'), 'construction_stair_schematic', True
            for piece in pieces(region):
                faces.append(dict(plane=pl, shape=piece, vertices=pl.lift(piece, sign),
                    adjacent=adjacent, construction=con, type=typ, unresolved=unresolved, openings=[]))

    # Openings use the visible v7 panes, including actual trimming around the
    # stair. An opening may have planar fragments but keeps ONE CAD identity.
    aperture_groups = {}
    for p in scene['parts']:
        if p.get('kind') != 'Opening' and p['scope'] != 'under_door':
            continue
        canonical = ps['source_door_id'] if p['scope'] == 'under_door' else p['name']
        vv = local(p['vertices'])
        for indices in p['faces']:
            tri = vv[indices]
            pl = plane(tri)
            group = aperture_groups.setdefault((canonical, pl.key), dict(canonical=canonical, plane=pl, polygons=[], source=old_openings[canonical]))
            group['polygons'].append(pl.project(tri))
    aperture_receipts = []
    for (canonical, key), group in aperture_groups.items():
        shape = unary_union(group['polygons'])
        remaining = shape
        got = []
        candidates = [f for f in faces if f['plane'].key == key]
        if canonical == ps['source_door_id']:
            candidates = [f for f in candidates if set(f['adjacent']) == {'PS', 'Z02'}]
        for f in candidates:
            for region in pieces(remaining.intersection(f['shape'])):
                f['openings'].append(dict(canonical=canonical, shape=region, source=group['source']))
                got.append(dict(spaces=f['adjacent'], area_m2=region.area))
            remaining = remaining.difference(f['shape'])
        if remaining.area > 2e-6:
            raise ValueError(f'Otvor {canonical} nemá odpovídající hranici místnosti: {remaining.area} m²')
        aperture_receipts.append(dict(source_id=canonical, v7_pane_area_m2=shape.area,
            exported_area_m2=sum(p['area_m2'] for p in got), missing_area_m2=remaining.area, fragments=got))

    for s in old_surfaces:
        campus.remove(s)
    for s in old_spaces.values():
        building.remove(s)
    construction = node(root, 'Construction', id='construction_stair_schematic', constructionIsSchematic='true')
    node(construction, 'Name', 'Schodiště a strop PS – pouze pracovní geometrie')
    node(construction, 'Description', 'Spodní plocha schodiště má pracovní svislou konstrukční hloubku 0,15 m jako v GLB v7. Není to doložená tloušťka homogenní tepelné vrstvy. Materiál, skladba, U i tepelná vazba protějších líců nejsou doložené.')
    rings = {}
    for i, f in enumerate(faces):
        f['id'] = identifier('surface_v8', str(i))
        rings[f['id']] = {}
        write_vertices(rings[f['id']], world(f['vertices']))
    node_normalization_m = canonical_nodes(rings)
    node_rings(rings)
    shells = defaultdict(list)
    for f in faces:
        vv = vertices(rings[f['id']])
        s = node(campus, 'Surface', id=f['id'], surfaceType=f['type'], constructionIdRef=f['construction'],
            exposedToSun=str(f['type'] in ['ExteriorWall', 'Roof']).lower())
        node(s, 'Name', '/'.join(f['adjacent'])+' · '+f['type'])
        node(s, 'Description', 'Synchronizováno s pracovním 3D modelem v7. '+('UNRESOLVED: protější analytický líc nebo tepelná návaznost není potvrzená; nepovažovat automaticky za venkovní ani adiabatickou plochu.' if f['unresolved'] else 'Jedna společná geometrie obou místností; virtuální průchody nemají příčku.'))
        for i, code in enumerate(f['adjacent']):
            node(s, 'AdjacentSpaceId', spaceIdRef=space_ids[code])
            shells[code].append(vv if i == 0 else vv[::-1])
        rect = node(s, 'RectangularGeometry', unit='Meters')
        nn = norm(vv)
        az = math.degrees(math.atan2(nn[0], nn[1])) % 360 if np.linalg.norm(nn[:2]) > 1e-9 else 0
        node(rect, 'Azimuth', f'{az:.9f}')
        node(rect, 'Tilt', f'{math.degrees(math.acos(float(np.clip(nn[2], -1, 1)))):.9f}')
        polygon(s, vv)
        for i, op in enumerate(f['openings']):
            attrs = dict(op['source'].attrib)
            attrs['id'] = identifier('opening_v8', f['id']+'|'+op['canonical']+'|'+str(i))
            o = node(s, 'Opening', **attrs)
            node(o, 'Name', op['canonical'])
            node(o, 'Description', 'Výplň z 3D v7; kanonická identita zachovaná i u případných fragmentů. '+('Jediné dveře PS / Z02, posunuté o pracovních 0,20 m k Z06.' if op['canonical'] == ps['source_door_id'] else op['source'].findtext('g:Description', '', N)))
            node(o, 'CADObjectId', op['canonical'])
            polygon(o, world(f['plane'].lift(op['shape'], 1 if norm(f['vertices']) @ f['plane'].n > 0 else -1)))

    audit_model = {}
    for code, vv_list in shells.items():
        for i, vv in enumerate(vv_list):
            raw_face = dict(zone_name=code, outside_boundary_condition='Outdoors')
            write_vertices(raw_face, vv)
            audit_model[code+'_'+str(i)] = raw_face
    audit = enclosure_audit({'BuildingSurface:Detailed': audit_model})
    volumes = {z['zone_id']: z['geometric_volume_m3'] for z in audit['zones']}
    assert abs(volumes['Z04']-expected_z04_volume) < 1e-5
    assert abs(volumes['PS']-ps['geometric_volume_m3']) < 1e-5
    room_receipt = []
    for code in [*[f'Z{i:02}' for i in range(1, 13)], 'PS', 'P']:
        if code in old_spaces:
            s = copy.deepcopy(old_spaces[code])
            s.remove(s.find('g:ShellGeometry', N))
            if code == 'Z04':
                s.find('g:Description', N).text = 'Vzduchový objem vstupu a schodišťového prostoru podle GLB v7. Samostatná místnost PS a hmotný objem stupňů jsou odečtené; rozšířený otvor do patra je Air.'
                plan = hall_foot.union(box(x0, south, x1, north))
                s.find('g:Area', N).text = f'{plan.area:.8f}'
                s.remove(s.find('g:PlanarGeometry', N))
                polygon(s, world([[x, y, 0] for x, y in plan.exterior.coords[:-1]]))
        else:
            s = E.Element('{'+N['g']+'}Space', id=space_ids[code], buildingStoreyIdRef='storey_1NP')
            node(s, 'Name', 'PS · Samostatná místnost pod schodištěm')
            node(s, 'Description', 'Samostatná místnost potvrzená uživatelem. Skutečný pracovní klínový objem pod schodištěm v7, nikoli obalový kvádr. Dveře ze Z02 posunuté 0,20 m k Z06. Provozní režim ani tepelná zóna nejsou potvrzené.')
            node(s, 'Area', f'{ps_foot.area:.8f}')
            node(s, 'Volume', f'{volumes[code]:.8f}')
            polygon(s, world([[x, y, 0] for x, y in ps_foot.exterior.coords[:-1]]))
            node(s, 'CADObjectId', 'PS_user_confirmed_under_stair_room')
        s.find('g:Volume', N).text = f'{volumes[code]:.8f}'
        sh = node(node(s, 'ShellGeometry', id=identifier('shell_v8', code), unit='Meters'), 'ClosedShell')
        for vv in shells[code]:
            loop = node(sh, 'PolyLoop')
            for p in vv:
                cp = node(loop, 'CartesianPoint')
                for c in p:
                    node(cp, 'Coordinate', f'{c:.8f}')
        building.append(s)
        room_receipt.append(dict(code=code, space_id=space_ids[code], area_m2=float(s.findtext('g:Area', namespaces=N)), volume_m3=volumes[code], storey=s.get('buildingStoreyIdRef')))
    building.find('g:Name', N).text = 'Hasička Vranov · aktuální místnosti a PS · pracovní gbXML v8'
    building.find('g:Area', N).text = f"{sum(r['area_m2'] for r in room_receipt):.8f}"
    warnings = [
        'Pracovní geometrický export, nikoli schválené zadání PENB nebo hotový tepelný model.',
        '14 uzavřených Space: Z01–Z12, samostatná PS a nevytápěná půda P; 3 podlažní záznamy.',
        'PS má šikmý strop a jediný vstup ze Z02. Pracovní posun 20 cm k Z06 znamená doleva při pohledu ze Z02 na západ.',
        'Šířka schodiště 1,734 m odpovídá v7. Hloubka konstrukce 15 cm, 19 výšek stupňů a podesty jsou pracovní předpoklady.',
        'Souřadnice jsou východ/sever/nahoru; CADModelAzimuth=0. Průčelí s vraty směřuje na západ. Neotáčet znovu.',
        'Horní scanové místnosti končí 85 mm před severním okrajem pracovního schodiště; tento zdrojový nesoulad v7 není skrytý posunem hran.',
        'U, tloušťky a skladby podlah, příček a schodiště nejsou doložené; protější odsazené konstrukční líce nemají uzavřený tepelný přenos.',
        'Vnější veřejný obrys zůstává jako Building/ShellGeometry; Space popisují oddělené pracovní vnitřní vzduchové objemy.',
        'Nativní projekt r58 se nemění; gbXML je souborová odvozenina aktuálního 3D modelu v7.',
    ]
    building.find('g:Description', N).text = ' '.join(warnings)
    path = OUT / (STEM+'.gbxml')
    path.write_bytes(E.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True))
    read = E.parse(str(path), E.XMLParser(resolve_entities=False, no_network=True))
    E.XMLSchema(E.parse(str(SCHEMA))).assertValid(read)

    # Verify serialized gbXML against the actual float32 GLB, not merely the
    # scene metadata or the formulas that generated the export.
    _, meshes = read_glb(GLB)
    glb_by_name = defaultdict(list)
    for m in meshes:
        glb_by_name[m['name']].append(m)
    checks = []

    def check(name, passed, **evidence):
        checks.append(dict(name=name, passed=bool(passed), **evidence))
        assert passed, (name, evidence)

    check('XSD gbXML 7.03', True)
    ids = read.xpath('//@id')
    check('Jedinečné XML identity a platné odkazy', len(ids) == len(set(ids)) and all(value in ids for el in read.iter() for key, value in el.attrib.items() if key.endswith('IdRef')))
    read_spaces = {s.findtext('g:Name', namespaces=N).split(' · ')[0]: s for s in read.xpath('//g:Space', namespaces=N)}
    check('14 místností / prostorů a tři podlaží', len(read_spaces) == 14 and len(read.xpath('//g:BuildingStorey', namespaces=N)) == 3)
    readback = {}
    for code, s in read_spaces.items():
        for i, loop in enumerate(s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N)):
            f = dict(zone_name=code, outside_boundary_condition='Outdoors')
            write_vertices(f, [[float(x.text) for x in p] for p in loop])
            readback[code+'_'+str(i)] = f
    read_audit = enclosure_audit({'BuildingSurface:Detailed': readback})
    check('Všech 14 obálek uzavřených, kladné objemy a orientace', read_audit['closed'], audit=read_audit)
    read_surfaces = read.xpath('//g:Campus/g:Surface', namespaces=N)

    def owners(s):
        return {codes.get(a.get('spaceIdRef'), 'PS') for a in s.findall('g:AdjacentSpaceId', N)}

    def compare_part(part_id, selector, subtract_openings=False):
        source_part = next(p for p in scene['parts'] if p['id'] == part_id)
        candidates = glb_by_name[source_part['name']]
        # All PS part names are unique in this GLB.
        assert len(candidates) == 1
        source_mesh = candidates[0]
        vv = source_mesh['vertices']
        triangles = vv[source_mesh['faces']]
        pl = Plane(triangles[0])
        expected = unary_union([pl.project(t) for t in triangles])
        actual_parts = []
        max_dist = 0.
        for s in read_surfaces:
            if not selector(s):
                continue
            q = points(s)
            if max(abs((q-pl.o) @ pl.n)) > 3e-6:
                continue
            max_dist = max(max_dist, float(max(abs((q-pl.o) @ pl.n))))
            region = pl.project(q)
            if subtract_openings:
                region = region.difference(unary_union([pl.project(points(o)) for o in s.findall('g:Opening', N)]))
            actual_parts.append(region)
        actual = unary_union(actual_parts)
        delta = actual.symmetric_difference(expected).area
        check(source_part['name']+' · skutečný GLB vs gbXML', delta < 2e-5 and max_dist < 3e-6,
            glb_area_m2=expected.area, gbxml_area_m2=actual.area, symmetric_difference_m2=delta, max_plane_error_m=max_dist)

    compare_part('ps-floor', lambda s: owners(s) == {'PS'} and s.get('surfaceType') == 'SlabOnGrade')
    compare_part('ps-east-wall', lambda s: owners(s) == {'PS', 'Z02'}, True)
    compare_part('ps-south-wall', lambda s: 'PS' in owners(s) and max(abs(local(points(s))[:, 1]-south)) < 2e-6, True)
    compare_part('ps-ceiling-end', lambda s: owners(s) == {'PS'} and s.get('constructionIdRef') == 'construction_stair_schematic')

    moved = read.xpath('//g:Opening[g:CADObjectId="so-00b9ba04-door2"]', namespaces=N)
    check('Jediný přesunutý vstup PS ze Z02', len(moved) == 1 and owners(moved[0].getparent()) == {'PS', 'Z02'})
    door_points = local(points(moved[0]))
    new_center = float(door_points[:, 1].mean())
    old_center = float(local(points(old_openings[ps['source_door_id']]))[:, 1].mean())
    check('Posun dveří o 20 cm k Z06, zachovaná šířka a výška', abs((new_center-old_center)+.2) < 1e-6 and abs(np.ptp(door_points[:, 1])-ps['door_width_m']) < 1e-6 and abs(np.ptp(door_points[:, 2])-ps['door_height_m']) < 1e-6,
        signed_model_y_shift_m=new_center-old_center, width_m=float(np.ptp(door_points[:, 1])), height_m=float(np.ptp(door_points[:, 2])))
    pane = glb_by_name['PS · dveře do Z02 posunuté20 cm'][0]['vertices']
    max_door_error = max(min(np.linalg.norm(pane-q, axis=1)) for q in points(moved[0]))
    check('Dveře odpovídají binárnímu GLB', max_door_error < 2e-6, max_vertex_distance_m=float(max_door_error))
    stair_mesh = glb_by_name[stair_part['name']][0]
    actual_stair = local(stair_mesh['vertices'])
    check('Šířka schodiště od Z03 po Z06', abs(np.ptp(actual_stair[:, 1])-(north-south)) < 2e-6, width_m=float(np.ptp(actual_stair[:, 1])))
    check('Klínový objem PS bez započtení schodišťové konstrukce', abs(volumes['PS']-ps['geometric_volume_m3']) < 1e-5, volume_m3=volumes['PS'], footprint_m2=ps_foot.area)
    # Independent X/Z sections of the binary solid check that no part of
    # PS is also exported as stair material or as stairwell air.
    side = [t for t in actual_stair[stair_mesh['faces']] if max(abs(t[:, 1]-north)) < 2e-6]
    solid_section = unary_union([Polygon(t[:, [0, 2]]) for t in side])
    air_section = unary_union([box(p.bounds[0], z, p.bounds[2], upper) for z, polys in treads.items() for p in components(unary_union(polys))])
    solid_overlap = room_profile.intersection(solid_section.buffer(-2e-6)).area
    air_overlap = room_profile.intersection(air_section.buffer(-2e-6)).area
    check('PS se nepřekrývá se schodišťovým tělesem ani vzduchem Z04', solid_overlap < 1e-7 and air_overlap < 1e-7,
        profile_overlap_with_stair_m2=solid_overlap, profile_overlap_with_Z04_m2=air_overlap)

    # Compare inclined soffit directly against the stair underside mesh.
    soffits = [s for s in read_surfaces if owners(s) == {'PS'} and .1 < abs(norm(points(s))[2]) < .99]
    check('PS má skutečný šikmý strop', len(soffits) > 0)
    for s in soffits:
        q = points(s)
        pl = Plane(q)
        triangles = stair_mesh['vertices'][stair_mesh['faces']]
        coplanar = [t for t in triangles if max(abs((t-pl.o) @ pl.n)) < 2e-6]
        expected = unary_union([pl.project(t) for t in coplanar])
        delta = pl.project(q).difference(expected.buffer(2e-6)).area
        check('Šikmý strop PS leží na podhledu schodiště z GLB', delta < 2e-5, unmatched_area_m2=delta)

    aperture_areas = defaultdict(float)
    for s in read_surfaces:
        q = points(s)
        pl = Plane(q)
        host = pl.project(q)
        prior = []
        for op in s.findall('g:Opening', N):
            v = points(op)
            assert max(abs((v-pl.o) @ pl.n)) < 2e-6
            region = pl.project(v)
            assert host.buffer(2e-6).covers(region)
            assert all(region.intersection(other).area < 1e-6 for other in prior)
            prior.append(region)
            aperture_areas[op.findtext('g:CADObjectId', namespaces=N)] += float(np.linalg.norm(vector_area(v)))
    for receipt in aperture_receipts:
        check('Úplný přenos výplně '+receipt['source_id'], abs(aperture_areas[receipt['source_id']]-receipt['v7_pane_area_m2']) < 2e-6)
    exterior_ids = {o.findtext('g:CADObjectId', namespaces=N): o.get('openingType') for s in read_surfaces if s.get('surfaceType') == 'ExteriorWall' for o in s.findall('g:Opening', N)}
    check('Všech 9 vnějších oken a 4 vnější dveře', sum('Window' in t for t in exterior_ids.values()) == 9 and sum('Door' in t for t in exterior_ids.values()) == 4)
    check('Duplicitní scan dveří Z03 / Z04 se nevrátil', 'so-76eb5a24-door3' not in aperture_areas and 'so-00b9ba04-door4' in aperture_areas)
    check('Trojskla s plastovým rámem a skladby konstrukcí zachované', all(o.get('windowTypeIdRef') == 'window_triple_plastic' for s in read_surfaces if s.get('surfaceType') == 'ExteriorWall' for o in s.findall('g:Opening', N) if 'Window' in o.get('openingType')))
    for pair in [{'Z01', 'Z02'}, {'Z02', 'Z03'}, {'Z04', 'Z06'}]:
        interfaces = [s for s in read_surfaces if owners(s) == pair]
        if pair == {'Z04', 'Z06'}:
            # User removed the WEST wall of Z06, not its north wall beside
            # the stair. The latter now also meets the independent PS room.
            interfaces = [s for s in interfaces if max(abs(local(points(s))[:, 0]+4.794)) < 2e-6]
        check('Otevřený průchod '+' / '.join(sorted(pair)), bool(interfaces) and all(s.get('surfaceType') == 'Air' and not s.findall('g:Opening', N) for s in interfaces))
    actual_stair_triangles = stair_mesh['vertices'][stair_mesh['faces']]
    tread_error = riser_error = 0.
    for tri in actual_stair_triangles:
        nn = norm(local(tri))
        is_tread = nn[2] > .99 and tri[0, 2] < upper-1e-6
        is_riser = nn[0] < -.99 and abs(nn[2]) < .01
        if not (is_tread or is_riser):
            continue
        pl = Plane(tri)
        expected = pl.project(tri)
        candidates = [s for s in read_surfaces if 'Z04' in owners(s) and max(abs((points(s)-pl.o) @ pl.n)) < 2e-6]
        actual = unary_union([pl.project(points(s)) for s in candidates])
        delta = expected.difference(actual.buffer(2e-6)).area
        if is_tread:
            tread_error += delta
        else:
            riser_error += delta
    check('Nášlapy a podstupnice hraničí se schodišťovým vzduchem Z04 jako v GLB', tread_error+riser_error < 2e-5,
        unmatched_tread_area_m2=tread_error, unmatched_riser_area_m2=riser_error)
    stair_air = [s for s in read_surfaces if s.get('surfaceType') == 'Air' and 'Z04' in owners(s) and abs(points(s)[0, 2]-upper) < 1e-6 and abs(norm(points(s))[2]) > .99]
    check('Rozšířený schodišťový otvor do obou dotčených horních místností', {'Z10', 'Z12'} <= set().union(*(owners(s)-{'Z04'} for s in stair_air)),
        adjacent_upper_spaces=sorted(set().union(*(owners(s)-{'Z04'} for s in stair_air))))
    shell_book = defaultdict(dict)
    tag = lambda vv: tuple(sorted(tuple(np.round(p, 7)) for p in vv))
    for code, s in read_spaces.items():
        for loop in s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N):
            vv = np.array([[float(c.text) for c in p] for p in loop])
            shell_book[code][tag(vv)] = norm(vv)
    shared_count = 0
    for s in read_surfaces:
        vv = points(s)
        adj = [codes.get(a.get('spaceIdRef'), 'PS') for a in s.findall('g:AdjacentSpaceId', N)]
        for i, code in enumerate(adj):
            alignment = float(shell_book[code][tag(vv)] @ norm(vv))
            assert alignment > .99999 if i == 0 else alignment < -.99999
        shared_count += len(adj) == 2
    check('Společné plochy mají v obou obálkách totožné vrcholy a opačnou orientaci', True, shared_surfaces=shared_count)
    check('Sever a západní průčelí bez dvojí rotace', read.findtext('g:Campus/g:Location/g:CADModelAzimuth', namespaces=N) == '0')
    check('Zdrojový GLB, JSON, v5 a snapshot zachované', all(sha(ROOT/p) == h for p, h in frozen.items()))

    report = dict(date='2026-11-18', export_version=8, source_visual_version=7,
        file=path.name, source_hashes_sha256=frozen, schema_valid=True,
        passed_checks=len(checks), failed_checks=0, checks=checks, rooms=room_receipt,
        aperture_transfer=aperture_receipts, unresolved_boundary_faces=sum(f['unresolved'] for f in faces),
        complete_for_simulation=False, live_project_mutated=False, warnings=warnings,
        maximum_serialization_node_normalization_m=node_normalization_m,
        comparison_scope='File geometry parity with frozen v7 GLB: PS boundaries, stair soffit and width, moved door, source panes, closed shells and open passages. Not a thermal model or vendor import validation.')
    report_path = OUT / 'gbxml-3d-shoda-v8.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    readme = OUT / 'CTETE-ME-aktualni-model-v8.txt'
    readme.write_text('HASIČKA VRANOV · gbXML v8 · 18.11.2026\n\n'+'\n'.join(warnings)+'\n\nKontroly: '+str(len(checks))+' prošlo, 0 selhalo.\nGeometrii porovnáváme s binárním GLB v7, nikoli s náhledem obrázku.\n')
    rows = ''.join('<tr><td>✓</td><td>'+html.escape(c['name'])+'</td></tr>' for c in checks)
    room_rows = ''.join(f"<tr><td>{r['code']}</td><td>{r['area_m2']:.3f}</td><td>{r['volume_m3']:.3f}</td></tr>" for r in room_receipt)
    page = '<!doctype html><html lang="cs"><meta charset="utf-8"><title>Hasička Vranov · shoda gbXML v8 a 3D v7</title><style>body{font:16px/1.5 system-ui;max-width:1050px;margin:35px auto;padding:0 20px;color:#203b32}a{color:#146959}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{text-align:left;padding:7px 12px;border-bottom:1px solid #d5dfd4}.ok{background:#e4efe1;padding:15px;border-radius:8px}.note{background:#fff0d7;padding:15px;border-radius:8px}</style><h1>Hasička Vranov · gbXML v8</h1><p class="ok">'+str(len(checks))+' kontrol prošlo · 14 uzavřených prostorů · PS pod schodištěm · jediný posunutý vstup ze Z02</p><p><a href="'+path.name+'" download>Stáhnout gbXML v8</a> · <a href="'+STEM+'.zip" download>Kompletní balíček</a> · <a href="/verification/vranov-3d-v7/">Prohlédnout 3D model</a> · <a href="gbxml-3d-shoda-v8.json">Podrobný kontrolní JSON</a></p><p class="note">Geometrie odpovídá pracovnímu 3D modelu v7; neznámé tepelné vlastnosti a existující nesrovnalosti zdrojového scanu zůstávají označené.</p><h2>Místnosti</h2><table><tr><th>Prostor</th><th>Plocha m²</th><th>Objem m³</th></tr>'+room_rows+'</table><h2>Kontrola skutečného souboru</h2><table>'+rows+'</table><h2>Rozsah a omezení</h2><ul>'+''.join('<li>'+html.escape(w)+'</li>' for w in warnings)+'</ul></html>'
    (WEB/'index.html').write_text(page)
    for p in [path, report_path, readme]:
        shutil.copyfile(p, WEB/p.name)
    archive_path = OUT / (STEM+'.zip')
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for p in [path, report_path, readme, GLB, SCENE, WEB/'index.html']:
            archive.write(p, p.name)
    shutil.copyfile(archive_path, WEB/archive_path.name)
    print(json.dumps(dict(file=str(path), checks_passed=len(checks), spaces=len(read_spaces), PS_volume_m3=volumes['PS'], Z04_volume_m3=volumes['Z04']), ensure_ascii=False))


if __name__ == '__main__':
    main()
