"""Vranov v9: user-confirmed upper partition, separate landing Z13.

Extend the existing plane through the internal window and door to the side
facade. Split the old L-shaped Z12 at that plane, preserve the opposite Z10
room and all source apertures. Z12 no longer has an Air opening to the stair.
This is a file-only working correction; no native project approval is implied.
"""
import copy
import hashlib
import json
import math
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely import set_precision
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, split, unary_union

from backend.penb_exchange import SCHEMA, identifier, node
from backend.thermal_mesh import enclosure_audit, node_rings, vertices, write_vertices
from scripts.build_vranov_gbxml_inspection import main as triangulate_xml
from scripts.export_vranov_gbxml_rooms import N, norm, points, polygon, vector_area
from scripts.export_vranov_gbxml_v7_sync import Plane, pieces

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gbxml/hasicska-zbrojnice-vranov'
SOURCE = OUT / 'hasicska-zbrojnice-vranov-aktualni-model-v8.gbxml'
STEM = 'hasicska-zbrojnice-vranov-oddelene-schodiste-v9'
WEB = ROOT / 'web/verification/vranov-gbxml-v9'
VIEW = ROOT / 'web/verification/vranov-gbxml-v9-3d'


def normalize_nodes(rings):
    pts = np.array(sorted({tuple(q) for r in rings.values() for q in vertices(r)}))
    parents = list(range(len(pts)))

    def owner(i):
        while parents[i] != i:
            i = parents[i]
        return i

    for i,p in enumerate(pts):
        for j in np.flatnonzero(np.max(abs(pts-p),axis=1)<5e-7):
            if j>i:
                a,b=owner(i),owner(int(j))
                if a!=b:
                    parents[b]=a
    targets={tuple(p):pts[owner(i)] for i,p in enumerate(pts)}
    maximum=max(np.linalg.norm(p-targets[tuple(p)]) for p in pts)
    assert maximum<1e-6
    collapsed=[]
    for key,r in list(rings.items()):
        old=vertices(r);ring=[]
        for p in old:
            q=targets[tuple(p)]
            if not ring or np.linalg.norm(q-ring[-1])>1e-8:
                ring.append(q)
        if len(ring)>1 and np.linalg.norm(ring[0]-ring[-1])<1e-8:
            ring.pop()
        if len(ring)<3 or np.linalg.norm(vector_area(np.array(ring)))<1e-8:
            original_area=float(np.linalg.norm(vector_area(old)))
            assert original_area<2e-6,(key,original_area)
            collapsed.append(dict(surface_id=key,area_m2=original_area))
            del rings[key]
        else:
            write_vertices(r,ring)
    return float(maximum),collapsed


def main():
    original = SOURCE.read_bytes()
    before_hash = hashlib.sha256(original).hexdigest()
    tree = E.fromstring(original, E.XMLParser(resolve_entities=False, no_network=True))
    root = copy.deepcopy(tree)
    campus = root.find('g:Campus', N)
    building = campus.find('g:Building', N)
    source_spaces = {s.findtext('g:Name', namespaces=N).split(' · ')[0]: s for s in building.findall('g:Space', N)}
    source_codes = {s.get('id'): code for code, s in source_spaces.items()}
    ids = {code: s.get('id') for code, s in source_spaces.items()}
    ids['Z13'] = 'space_upper_stair_landing_Z13'
    angle = math.radians(.2299683009172908)
    rot = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])

    def local(vv):
        a = np.array(vv, float).copy()
        a[:, :2] = a[:, :2] @ rot
        return np.round(a, 7)

    def world(vv):
        a = np.array(vv, float).copy()
        a[:, :2] = a[:, :2] @ rot.T
        return np.round(a, 8)

    old_surfaces = campus.findall('g:Surface', N)
    wall_parts = [s for s in old_surfaces if any(o.findtext('g:CADObjectId', namespaces=N) == 'so-d5dcb6c0-door0' for o in s.findall('g:Opening', N))]
    assert len(wall_parts) == 2
    wall_points = np.concatenate([local(points(s)) for s in wall_parts])
    xy = np.unique(wall_points[:, :2], axis=0)
    south_end, old_end = xy[np.argmin(xy[:, 1])], xy[np.argmax(xy[:, 1])]
    direction = old_end-south_end
    direction /= np.linalg.norm(direction)
    # Use the globally noded shell floor, not its older display footprint;
    # their sub-micrometre serialization residues must not make overlaps.
    z12_bottom = []
    for loop in source_spaces['Z12'].xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N):
        vv = local([[float(c.text) for c in p] for p in loop])
        if max(abs(vv[:,2]-3.35)) < 1e-7:
            z12_bottom.append(Polygon(vv[:,:2]))
    old_foot = unary_union(z12_bottom)
    cutter = LineString([south_end-direction*30, old_end+direction*30])
    cut = split(old_foot, cutter)
    assert len(cut.geoms) == 2, len(cut.geoms)
    # West of the already documented window/door wall remains Z12.
    z12, landing = sorted(cut.geoms, key=lambda p: p.representative_point().x)
    z12, landing = set_precision(z12, 1e-7), set_precision(landing, 1e-7)
    assert z12.intersection(landing).area < 1e-8
    assert old_foot.symmetric_difference(z12.union(landing)).area < 2e-6
    candidates = [np.asarray(p) for p in z12.exterior.coords if abs(direction[0]*(p[1]-south_end[1])-direction[1]*(p[0]-south_end[0])) < 1e-6]
    new_end = max(candidates, key=lambda p: p[1])
    extension_length = np.linalg.norm(new_end-old_end)
    assert 1.3 < extension_length < 1.6
    low, high = 3.35, 6.585
    partition = np.array([[*old_end, low], [*new_end, low], [*new_end, high], [*old_end, high]])

    plane_book, raw, templates, openings = {}, defaultdict(list), defaultdict(list), defaultdict(list)

    def plane(vv):
        p = Plane(vv)
        for q in plane_book.values():
            if np.linalg.norm(p.n-q.n) < 5e-7 and max(abs((vv-q.o) @ q.n)) < 1e-6:
                return q
        return plane_book.setdefault(p.key, p)

    def raw_face(code, vv):
        pl = plane(vv)
        shape = pl.project(vv)
        if shape.area > 1e-9:
            raw[pl.key].append(dict(code=code, shape=shape, sign=1 if norm(vv) @ pl.n > 0 else -1))

    for s in old_surfaces:
        vv = local(points(s))
        pl = plane(vv)
        templates[pl.key].append(dict(shape=pl.project(vv), element=s))
        for o in s.findall('g:Opening', N):
            op = local(points(o))
            openings[pl.key].append(dict(shape=pl.project(op), element=o, parent=s.get('id')))
    for code, s in source_spaces.items():
        if code == 'Z12':
            continue
        for loop in s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N):
            raw_face(code, local([[float(c.text) for c in p] for p in loop]))
    # Split the original closed shell, rather than re-extruding its plan.
    # That preserves all previously shared top/bottom vertices and scan
    # boundary details, including their sub-micrometre noding residues.
    west_normal = np.array([-direction[1], direction[0]])
    for loop in source_spaces['Z12'].xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N):
        vv = local([[float(c.text) for c in p] for p in loop])
        side = (vv[:,:2]-south_end) @ west_normal
        if max(abs(side)) < 1e-6 or min(side) >= -1e-8:
            raw_face('Z12', vv)
            continue
        if max(side) <= 1e-8:
            raw_face('Z13', vv)
            continue
        pl = plane(vv)
        region = pl.project(vv)
        ab = np.array([pl.u[:2] @ west_normal, pl.v[:2] @ west_normal])
        cc = (pl.o[:2]-south_end) @ west_normal
        origin = -cc*ab/np.dot(ab,ab)
        normal2 = ab/np.linalg.norm(ab)
        tangent = np.array([-normal2[1], normal2[0]])
        left = Polygon([origin-tangent*100,origin+tangent*100,origin+tangent*100+normal2*100,origin-tangent*100+normal2*100])
        for code, shape in [('Z12',region.intersection(left)),('Z13',region.difference(left))]:
            for piece in pieces(shape):
                raw_face(code, pl.lift(piece,1 if norm(vv) @ pl.n>0 else -1))
    raw_face('Z12', partition)
    raw_face('Z13', partition[::-1])

    new_plane = plane(partition)
    extension_shape = new_plane.project(partition)
    faces = []
    for key, items in raw.items():
        pl = plane_book[key]
        lines = [r['shape'].boundary for r in items] + [t['shape'].boundary for t in templates[key]]
        for region in polygonize(unary_union(lines)):
            if region.area < 1e-9:
                continue
            point = region.representative_point()
            owners = defaultdict(int)
            for item in items:
                if item['shape'].covers(point):
                    owners[item['code']] += item['sign']
            owners = {k:v for k,v in owners.items() if v}
            if not owners:
                continue
            assert len(owners) <= 2 and all(abs(v) == 1 for v in owners.values()), (key, owners,region.area,point.wkt)
            assert len(owners) == 1 or sum(owners.values()) == 0
            adjacent = sorted(owners)
            source = next((t['element'] for t in templates[key] if t['shape'].covers(point)), None)
            con = source.get('constructionIdRef') if source is not None else 'construction_partition_unknown'
            typ = source.get('surfaceType') if source is not None else 'InteriorWall'
            desc = source.findtext('g:Description', '', N) if source is not None else 'Nová pracovní návaznost podle uživatele.'
            new_wall = key == new_plane.key and extension_shape.covers(point)
            if new_wall:
                assert adjacent == ['Z12', 'Z13'], adjacent
                typ, con = 'InteriorWall', 'construction_partition_unknown'
                desc = 'Uživatelem potvrzené prodloužení stávající příčky přes okno a dveře ke boční fasádě. Odděluje Z12 a horní schodišťovou podestu Z13; materiál a tloušťka nejsou doložené.'
            if 'Z12' in adjacent and 'Z04' in adjacent and typ == 'Air':
                typ, con = 'InteriorFloor', 'construction_interstorey_unknown'
                desc = 'Podlaha Z12 nad nižší částí schodišťového ramene. Z12 již nemá otevřený vzduchový průchod do schodiště. Konstrukce a skutečná průchozí výška pod ní zůstávají k zaměření.'
            if len(adjacent) == 2 and typ in ['ExteriorWall', 'Roof', 'SlabOnGrade']:
                typ = 'InteriorFloor' if abs(pl.n[2]) > .9 else 'InteriorWall'
                con = 'construction_interstorey_unknown' if typ == 'InteriorFloor' else 'construction_partition_unknown'
            for piece in pieces(region):
                faces.append(dict(plane=pl, shape=piece, vertices=pl.lift(piece, owners[adjacent[0]]), adjacent=adjacent,
                    type=typ, construction=con, description=desc, extension=new_wall, openings=[]))

    # Exact source opening fragments are retained; no new opening is invented
    # in the newly added end of the partition.
    for key, ops in openings.items():
        for op in ops:
            remaining = op['shape']
            for f in [f for f in faces if f['plane'].key == key]:
                for piece in pieces(remaining.intersection(f['shape'])):
                    f['openings'].append(dict(shape=piece, source=op['element']))
                remaining = remaining.difference(f['shape'])
            assert remaining.area < 2e-6, (op['element'].get('id'), remaining.area)

    for s in old_surfaces:
        campus.remove(s)
    for s in source_spaces.values():
        building.remove(s)
    rings = {}
    for i, f in enumerate(faces):
        f['id'] = identifier('surface_v9', str(i))
        rings[f['id']] = {}
        write_vertices(rings[f['id']], world(f['vertices']))
    max_normalization, collapsed_numeric_faces = normalize_nodes(rings)
    faces = [f for f in faces if f['id'] in rings]
    node_rings(rings)
    shells = defaultdict(list)
    for f in faces:
        vv = vertices(rings[f['id']])
        s = node(campus, 'Surface', id=f['id'], constructionIdRef=f['construction'], surfaceType=f['type'], exposedToSun=str(f['type'] in ['ExteriorWall', 'Roof']).lower())
        node(s, 'Name', '/'.join(f['adjacent'])+' · '+f['type'])
        node(s, 'Description', f['description'])
        if f['extension']:
            node(s, 'CADObjectId', 'user-confirmed-Z12-stair-partition-extension')
        for i, code in enumerate(f['adjacent']):
            node(s, 'AdjacentSpaceId', spaceIdRef=ids[code])
            shells[code].append(vv if i == 0 else vv[::-1])
        rectangular = node(s, 'RectangularGeometry', unit='Meters')
        nn = norm(vv)
        az = math.degrees(math.atan2(nn[0],nn[1]))%360 if np.linalg.norm(nn[:2]) > 1e-9 else 0
        node(rectangular, 'Azimuth', f'{az:.9f}')
        node(rectangular, 'Tilt', f'{math.degrees(math.acos(float(np.clip(nn[2],-1,1)))):.9f}')
        polygon(s, vv)
        for i, op in enumerate(f['openings']):
            attrs = dict(op['source'].attrib)
            attrs['id'] = identifier('opening_v9', f['id']+'|'+str(i))
            o = node(s, 'Opening', **attrs)
            for c in op['source']:
                if E.QName(c).localname != 'PlanarGeometry':
                    o.append(copy.deepcopy(c))
            polygon(o, world(f['plane'].lift(op['shape'], 1 if norm(f['vertices']) @ f['plane'].n > 0 else -1)))

    audit_faces = {}
    for code, vv_list in shells.items():
        for i, vv in enumerate(vv_list):
            r = dict(zone_name=code, outside_boundary_condition='Outdoors')
            write_vertices(r, vv)
            audit_faces[code+'_'+str(i)] = r
    audit = enclosure_audit({'BuildingSurface:Detailed':audit_faces})
    volumes = {z['zone_id']:z['geometric_volume_m3'] for z in audit['zones']}
    for code in [*[f'Z{i:02}' for i in range(1,14)], 'PS', 'P']:
        if code == 'Z13':
            s = E.Element('{'+N['g']+'}Space', id=ids[code], buildingStoreyIdRef='storey_2NP')
            node(s, 'Name', 'Z13 · Horní schodišťový prostor a podesta')
            node(s, 'Description', 'Část původního L-shaped Z12 za prodlouženou příčkou. Oddělení schodiště od Z12 potvrzené uživatelem; přesná funkce navazující úzké chodby a průchozí výšky nejsou nově zaměřené.')
            node(s, 'Area', f'{landing.area:.8f}')
            node(s, 'Volume', f'{volumes[code]:.8f}')
            polygon(s, world([[x,y,low] for x,y in landing.exterior.coords[:-1]]))
            node(s, 'CADObjectId', 'user-confirmed-upper-stair-landing-Z13')
        else:
            s = copy.deepcopy(source_spaces[code])
            s.remove(s.find('g:ShellGeometry', N))
            if code == 'Z12':
                s.find('g:Area', N).text = f'{z12.area:.8f}'
                s.find('g:Description', N).text = 'Místnost oddělená od schodiště souvislou příčkou v prodloužení stávajícího okna a dveří. Severní podesta je samostatná Z13. Nové zaměření neproběhlo.'
                s.remove(s.find('g:PlanarGeometry', N))
                polygon(s, world([[x,y,low] for x,y in z12.exterior.coords[:-1]]))
            elif code == 'Z04':
                s.find('g:Description', N).text = 'Vzduchový objem vstupu a schodišťového prostoru. Samostatná PS a hmotný objem schodů jsou odečtené. Z12 má nad nižší částí ramene uzavřenou podlahu; otevřené horní napojení zůstává do Z13 a původního Z10. Průchozí výška a skutečný stropní otvor nejsou zaměřené.'
            s.find('g:Volume', N).text = f'{volumes[code]:.8f}'
        closed = node(node(s, 'ShellGeometry', id=identifier('shell_v9', code), unit='Meters'), 'ClosedShell')
        for vv in shells[code]:
            loop = node(closed, 'PolyLoop')
            for p in vv:
                cp = node(loop, 'CartesianPoint')
                for c in p:
                    node(cp, 'Coordinate', f'{c:.8f}')
        building.append(s)
    building.find('g:Name', N).text = 'Hasička Vranov · oddělené horní schodiště · pracovní gbXML v9'
    building.find('g:Description', N).text = 'Pracovní geometrický export v9, nikoli schválený tepelný model. 15 uzavřených Space: Z01–Z13, samostatná PS a nevytápěná půda P; 3 podlažní záznamy. Příčka Z12 je prodloužená k boční fasádě, horní podesta je Z13 a podlaha Z12 nad nižší částí ramene je uzavřená. Skutečný stropní otvor a průchozí výška nejsou zaměřené. Souřadnice jsou východ/sever/nahoru, CADModelAzimuth=0, průčelí s vraty na západ. PS a posunuté dveře ze Z02 jsou zachované. Materiály, U a nedoložené skladby nebyly doplněné odhadem. Nativní projekt r58 ani starší modely a gbXML se nemění; tato revize je souborová oprava gbXML podle uživatele.'
    # Area remains the same after subdivision; no floor area is invented.
    building.find('g:Area', N).text = f"{sum(float(s.findtext('g:Area', namespaces=N)) for s in building.findall('g:Space', N)):.8f}"
    WEB.mkdir(parents=True, exist_ok=True)
    VIEW.mkdir(parents=True, exist_ok=True)
    path = OUT / (STEM+'.gbxml')
    path.write_bytes(E.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True))
    read = E.parse(str(path))
    E.XMLSchema(E.parse(str(SCHEMA))).assertValid(read)
    codes = {v:k for k,v in ids.items()}
    read_surfaces = read.xpath('//g:Campus/g:Surface', namespaces=N)
    owners = lambda s: {codes[a.get('spaceIdRef')] for a in s.findall('g:AdjacentSpaceId', N)}
    checks = []

    def check(name, result, **data):
        checks.append(dict(name=name, passed=bool(result), **data))
        assert result, (name, data)

    check('gbXML 7.03 XSD', True)
    check('15 uzavřených prostorů včetně Z13 a půdy', audit['closed'] and len(audit['zones']) == 15)
    check('Plocha Z12 a podesty Z13 odpovídá původnímu Z12', abs(z12.area+landing.area-old_foot.area) < 2e-6)
    check('Objem Z12 a Z13 odpovídá původnímu Z12', abs(volumes['Z12']+volumes['Z13']-float(source_spaces['Z12'].findtext('g:Volume', namespaces=N))) < 1e-5)
    for code in source_spaces:
        if code != 'Z12':
            check('Zachovaný objem '+code, abs(volumes[code]-float(source_spaces[code].findtext('g:Volume', namespaces=N))) < 1e-5)
    extension = [s for s in read_surfaces if s.findtext('g:CADObjectId', namespaces=N) == 'user-confirmed-Z12-stair-partition-extension']
    extension_area = sum(np.linalg.norm(vector_area(points(s))) for s in extension)
    check('Příčka souvisle protažená od dveří až k boční fasádě', abs(extension_area-extension_length*(high-low)) < 1e-5 and all(owners(s)=={'Z12','Z13'} for s in extension), length_m=float(extension_length), area_m2=float(extension_area), old_end_model=old_end.tolist(), new_end_model=new_end.tolist())
    wall_plane = Plane(local(points(wall_parts[0])))
    check('Prodloužení ve stejné rovině jako okno a dveře', all(max(abs((local(points(s))-wall_plane.o) @ wall_plane.n)) < 2e-6 for s in extension))
    check('Z12 již nemá otevřený průchod do schodiště Z04', not any(s.get('surfaceType')=='Air' and {'Z12','Z04'} <= owners(s) for s in read_surfaces))
    check('Podesta Z13 má otevřené napojení na schodiště Z04', any(s.get('surfaceType')=='Air' and owners(s)=={'Z04','Z13'} for s in read_surfaces))
    old_areas, new_areas = defaultdict(float), defaultdict(float)
    old_centers, new_centers = defaultdict(lambda:np.zeros(3)), defaultdict(lambda:np.zeros(3))
    for surfaces, areas, centers in [(old_surfaces,old_areas,old_centers),(read_surfaces,new_areas,new_centers)]:
        for s in surfaces:
            for o in s.findall('g:Opening', N):
                key = o.findtext('g:CADObjectId', namespaces=N)
                vv = points(o)
                area = float(np.linalg.norm(vector_area(vv)))
                areas[key] += area
                # First moment of a planar polygon, independent of noded rings.
                origin = vv[0]
                for i in range(1,len(vv)-1):
                    signed = np.dot(np.cross(vv[i]-origin,vv[i+1]-origin),norm(vv))/2
                    centers[key] += signed*(origin+vv[i]+vv[i+1])/3
    check('Všechny původní kanonické otvory zachované', set(old_areas)==set(new_areas))
    for key in old_areas:
        check('Poloha a plocha výplně '+key, abs(old_areas[key]-new_areas[key]) < 2e-6 and np.linalg.norm(old_centers[key]/old_areas[key]-new_centers[key]/new_areas[key]) < 2e-6)
    moved = read.xpath('//g:Opening[g:CADObjectId="so-00b9ba04-door2"]', namespaces=N)
    check('Jediné posunuté dveře PS / Z02 zachované', len(moved)==1 and owners(moved[0].getparent())=={'PS','Z02'})
    xml_ids = read.xpath('//@id')
    check('Jedinečné identity a všechny odkazy', len(xml_ids)==len(set(xml_ids)) and all(v in xml_ids for e in read.iter() for k,v in e.attrib.items() if k.endswith('IdRef')))
    # Re-read serialized shells, not only the in-memory face book.
    back = {}
    for s in read.xpath('//g:Space', namespaces=N):
        for i, loop in enumerate(s.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N)):
            r = dict(zone_name=codes[s.get('id')], outside_boundary_condition='Outdoors')
            write_vertices(r, [[float(c.text) for c in p] for p in loop])
            back[s.get('id')+str(i)] = r
    read_audit = enclosure_audit({'BuildingSurface:Detailed':back})
    check('Zpětné načtení všech uzavřených obálek', read_audit['closed'])
    check('Původní v8 zachovaná beze změny', SOURCE.read_bytes()==original)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    warnings = [
        'Pracovní geometrie podle potvrzení uživatele, nikoli zaměření nebo schválený tepelný model.',
        'Prodloužení příčky je odvozené z roviny stávajícího vnitřního okna a dveří; nebyla přidaná žádná nová výplň.',
        'Z12 je oddělená od schodiště; původní severní úzká část tvoří Z13. Stávající vnitřní dveře a okno nadále leží na rozhraní Z12 / Z10; nová část příčky dělí Z12 / Z13.',
        'Podlaha Z12 je uzavřená nad nižší částí původního přímého ramene. Skutečná průchozí výška a tvar stropního otvoru nejsou zaměřené a vyžadují kontrolu; neprohlašovat za architektonicky nebo stavebně ověřené schodiště.',
        'Původní rozdíl mezi severním okrajem ramene a horním scanem zůstává označený; neznámé skladby a tepelné vazby nejsou doplněné odhadem.',
        'Nativní projekt r58, gbXML v8 a starší GLB zůstávají zachované; aktuální opravený geometrický zdroj je gbXML v9.',
    ]
    report = dict(version=9, source_sha256=before_hash, output_sha256=sha, checks=checks, passed_checks=len(checks), failed_checks=0,
        closure=read_audit, new_wall_surface_ids=[s.get('id') for s in extension], old_Z12_area_m2=old_foot.area,
        new_Z12_area_m2=z12.area, upper_stair_landing_Z13_area_m2=landing.area,
        extension_length_m=float(extension_length), max_node_normalization_m=max_normalization,
        collapsed_submicrometre_faces=collapsed_numeric_faces,
        complete_for_simulation=False, landing_and_headroom_verified=False, live_project_mutated=False, warnings=warnings)
    report_path = OUT/'schodiste-Z12-oddeleni-v9.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    for p in [path,report_path]:
        shutil.copyfile(p, WEB/p.name)
    # New viewer version consumes only v9 XML and a hash-bound triangle cache.
    view_source = ROOT/'web/verification/vranov-gbxml-v8-3d'
    html = (view_source/'index.html').read_text().replace('v8','v9').replace('hasicska-zbrojnice-vranov-aktualni-model-v9.gbxml',path.name)
    html = html.replace('Bez střech a stropů · barevné místnosti · schodiště a dveře z XML','Z12 oddělená příčkou · samostatná horní podesta Z13 · bez střech a stropů')
    html = html.replace('<div class="legend">','<div class="note">Nově je příčka u okna a dveří dotažená až k boční fasádě. Za ní je horní podesta Z13; Z12 už není otevřená do schodiště.</div><div class="legend">')
    js = (view_source/'viewer.js').read_text().replace('v8','v9').replace('hasicska-zbrojnice-vranov-aktualni-model-v9.gbxml',path.name).replace(before_hash,sha)
    js = js.replace('13 místností v obou patrech','14 místností v obou patrech').replace('2.NP · 4 místnosti','2.NP · 5 místností')
    # Coplanar floor fragments are a meshing detail, not steps or joints.
    # Do not draw their internal seams as apparent stairs through Z12.
    js = js.replace('row.edges=edge(geometry,group,', 'if(!floor)row.edges=edge(geometry,group,')
    js = js.replace("owners.some(s=>s.code==='PS')?'#99c6c7':'#b4c9b9'", "child(f,'CADObjectId')?.textContent==='user-confirmed-Z12-stair-partition-extension'?'#c59c6d':owners.some(s=>s.code==='PS')?'#99c6c7':'#b4c9b9'")
    # Outline the unchanged internal window as well as doors for inspection
    # of the extended wall's collinearity. Existing door bookkeeping is intact.
    js = js.replace("if(!op.getAttribute('openingType').includes('Door'))continue;", "if(!op.getAttribute('openingType').includes('Door')){if(child(op,'CADObjectId')?.textContent==='so-d5dcb6c0-window3'){const w=outline(points(op),group,'#387f9f',2);objects.push({mesh:w,storey,kind:'door'});}continue;}")
    (VIEW/'index.html').write_text(html)
    (VIEW/'viewer.js').write_text(js)
    triangulate_xml(WEB/path.name, VIEW)
    (WEB/'index.html').write_text('<!doctype html><html lang="cs"><meta charset="utf-8"><title>Hasička Vranov · oprava Z12 v9</title><style>body{font:17px/1.5 system-ui;max-width:900px;margin:40px auto;padding:15px;color:#294b3c}</style><h1>Hasička Vranov · oddělené schodiště v9</h1><p><a href="../vranov-gbxml-v9-3d/?view=upper">3D přímo z opraveného gbXML · horní patro</a></p><p><a href="'+path.name+'" download>Stáhnout gbXML v9</a> · <a href="'+report_path.name+'">Kontrolní protokol</a></p><p>'+str(len(checks))+' kontrol prošlo; 15 uzavřených prostorů včetně půdy.</p><ul>'+''.join('<li>'+w+'</li>' for w in warnings)+'</ul></html>')
    readme = OUT/'CTETE-ME-schodiste-Z12-v9.txt'
    readme.write_text('Hasička Vranov · oddělení Z12 od horního schodiště\n\n'+'\n'.join(warnings)+'\n')
    with zipfile.ZipFile(OUT/(STEM+'.zip'),'w',zipfile.ZIP_DEFLATED) as archive:
        for p in [path,report_path,readme]:
            archive.write(p,p.name)
    print(json.dumps(dict(file=str(path),passed_checks=len(checks),Z12_area_m2=z12.area,Z13_area_m2=landing.area,extension_length_m=float(extension_length)),ensure_ascii=False))


if __name__ == '__main__':
    main()
