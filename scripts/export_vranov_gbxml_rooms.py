"""Room-resolved, north-aligned *working* geometry exchange for Vranov.

Converts saved source cells, not bounding prisms of merged rooms.  It does
not mutate or approve the live project, infer floor U values, or promote
unresolved scan interfaces to outdoor heat-loss surfaces.  The public outer
shell is retained as Building/ShellGeometry, not as overlapping air Spaces.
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
from shapely.geometry import Polygon, box
from shapely.ops import triangulate, unary_union

from backend.energy_surfaces import compile_surfaces, enclosure, spatial_cells
from backend.geometry import area, opening_vertices
from backend.models import Document
from backend.penb_exchange import NS, SCHEMA, identifier, node
from backend.site_context import frame, rigid
from backend.thermal_mesh import enclosure_audit, node_rings, vector_area, vertices, write_vertices

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/gbxml/hasicska-zbrojnice-vranov'
EVIDENCE = ROOT / 'artifacts/vranov-gbxml-materials-2026-11-17'
WEB = ROOT / 'web/verification/vranov-gbxml-v4'
N = {'g': NS}
STEM = 'hasicska-zbrojnice-vranov-mistnosti-sever-v4'


def polygon(parent, pts):
    loop = node(node(parent, 'PlanarGeometry'), 'PolyLoop')
    for p in pts:
        cp = node(loop, 'CartesianPoint')
        for v in p:
            node(cp, 'Coordinate', f'{v:.8f}')


def points(el):
    return np.array([[float(x.text) for x in p] for p in
        el.find('g:PlanarGeometry/g:PolyLoop', namespaces=N)])


def norm(pts):
    a = vector_area(np.asarray(pts, dtype=float))
    return a / np.linalg.norm(a)


def components(shape):
    if shape.is_empty:
        return []
    if shape.geom_type == 'Polygon':
        return [shape]
    return [p for g in getattr(shape, 'geoms', []) for p in components(g)]


def planar_pieces(shape):
    """gbXML PolyLoop has no hole rings; split only polygons with holes."""
    for p in components(shape):
        if p.area < 1e-9:
            continue
        if not p.interiors:
            yield p
        else:
            for triangle in triangulate(p):
                for region in components(triangle.intersection(p)):
                    if region.area > 1e-9:
                        assert not region.interiors
                        yield region


def add_construction(root, cid, name, description):
    c = node(root, 'Construction', id=cid, constructionIsSchematic='true')
    node(c, 'Name', name)
    node(c, 'Description', description)


def main(*, source_path=None, output_stem=STEM, web_path=WEB, support_files=()):
    source = Path(source_path) if source_path else EVIDENCE / 'model-snapshot-r57.json'
    snapshot_bytes = source.read_bytes()
    doc = Document.model_validate_json(snapshot_bytes)
    correction = (doc.reconstruction or {}).get('room_corrections')
    cells, owners = spatial_cells(doc)
    compiled = compile_surfaces(doc)
    assert enclosure(doc, compiled)['closed']
    prior = E.parse(str(OUT / 'hasicska-zbrojnice-vranov-podlazi-a-skladby-v3.gbxml'))
    inventory = json.loads((EVIDENCE / 'current-exterior-windows.json').read_text())
    expected = inventory['windows'] + inventory['doors']
    canonical_ids = {w['id'] for w in expected}
    assert len(canonical_ids) == 13

    registration = doc.site_context['registration']
    theta = math.radians(registration['rotation_deg'])
    rotation = np.array([[math.cos(theta), -math.sin(theta)],
                         [math.sin(theta), math.cos(theta)]])
    # Independent control: repeat the projection + rigid fit using ČÚZK
    # control coordinates in S-JTSK, never treating grid north as true north.
    manifest = json.loads((ROOT / 'data/map-context' / doc.site_context['bundle_id'] / 'manifest.json').read_text())
    project, _, lat, lon = frame(manifest)
    target = np.array([project.transform(*p) for p in registration['target_points_sjtsk']])
    fitted, _, residuals = rigid(np.array(registration['source_points']), target)
    assert np.max(abs(fitted - rotation)) < 1e-9

    def transform(pts):
        a = np.array(pts, dtype=float).copy()
        a[:, :2] = a[:, :2] @ rotation.T
        return np.round(a, 8)

    warnings = [
        'PRACOVNÍ GEOMETRICKÝ EXPORT, nikoli schválené zadání energetické simulace nebo PENB.',
        '12 pracovních místností ze scanu (8 v 1.NP, 4 ve 2.NP) a samostatná nevytápěná půda.',
        'Souřadnice jsou otočené do lokálních os východ/sever. CADModelAzimuth=0; další rotaci nepřidávat.',
        'Orientace pochází z ČÚZK registrace; nezávislé geodetické ověření v projektu není potvrzené.',
        'Building/ShellGeometry uchovává vnější veřejný obrys. Není to další překrývající se vzduchový prostor.',
        'Building/Area je součet analytických ploch Space včetně půdy, nikoli ověřená energeticky vztažná plocha PENB.',
        'Příčky, výšky a podlahy místností pocházejí z uložených původních scanových buněk, nikoli z jejich obalových hranolů.',
        'Nespárované vnitřní hranice zůstávají označené UNRESOLVED jako vnitřní plochy s jedinou známou místností, nikoli automaticky venkovní. Nemají potvrzenou protější místnost ani okrajovou podmínku pro simulaci.',
        'Devět vnějších oken a čtvery vnější dveře mají kanonické zdrojové identity. Projekce na vnitřní analytický líc je v kontrolním JSON.',
        'Skladba podlahy na terénu a mezipodlažních stropů není doložená; U, lambda a tloušťky se nevymýšlejí.',
        'Skladba plochých střech je částečně doložená posudkem; vata ve šikminách je předpoklad uživatele bez známé tloušťky.',
        'Spodní hranice nepřístupné půdy 6,585 m je pracovní odhad z vršku stěn, ne zaměřený strop.',
    ]
    if correction:
        warnings[1] = '12 pracovních místností po opravě dispozice podle uživatele17.11.2026 a samostatná nevytápěná půda.'
        warnings[6] = 'Dispozice přízemí je pracovní ortogonální rekonstrukce podle uživatele a původních scanových / vnějších rozměrů. Není novým zaměřením.'
        warnings.append('Průčelí s vraty je na západ dle výslovného potvrzení uživatele. Schodiště je geometrie v doprovodném JSON/OBJ; gbXML má virtuální vzduchový prostup, nikoli falešné stínicí plochy stupňů.')
    root = E.Element('{' + NS + '}gbXML', nsmap={None: NS}, version='7.03',
        temperatureUnit='C', lengthUnit='Meters', areaUnit='SquareMeters',
        volumeUnit='CubicMeters', useSIUnitsForResults='true')
    campus = node(root, 'Campus', id='campus_vranov')
    location = node(campus, 'Location')
    node(location, 'Name', 'Hasičská zbrojnice Vranov č.p.279')
    node(location, 'ZipcodeOrPostalCode', '66432')
    node(location, 'Longitude', doc.settings.longitude)
    node(location, 'Latitude', doc.settings.latitude)
    node(location, 'CADModelAzimuth', '0')
    building = node(campus, 'Building', id='building_vranov', buildingType='Unknown')
    node(building, 'Name', 'Hasička Vranov · místnosti a sever · pracovní gbXML '+('v5' if correction else 'v4'))
    node(building, 'Description', ' '.join(warnings))
    node(building, 'Area', f'{sum(area(c) for c in cells):.8f}')
    for el in prior.getroot():
        if E.QName(el).localname in {'Construction', 'Layer', 'Material', 'WindowType'}:
            root.append(copy.deepcopy(el))
    missing = {
        'construction_ground_floor_unknown': ('Podlaha na terénu – skladba a U neznámé',
            'Geometrie z 1.NP scanu. Podlahová krytina, nosná vrstva, izolace, hydroizolace, tloušťky a tepelný odpor nejsou dodané. Posudek plochých střech podlahu nedokládá.'),
        'construction_interstorey_unknown': ('Mezipodlažní podlaha / strop – skladba a U neznámé',
            'Geometrická rozhraní původních místností v obou podlažích. Materiál, tloušťka konstrukce, izolace a U nejsou známé. SPIROLL200 z posudku ploché střechy sem není automaticky přiřazen.'),
        'construction_attic_ceiling_unknown': ('Strop pod nevytápěnou půdou – skladba a U neznámé',
            'Půda a poloha vaty ve šikminách podle uživatele. Materiál a tloušťka vodorovného stropu nejsou doložené; skelná vata se nepřemisťuje ze šikmin do tohoto stropu.'),
        'construction_partition_unknown': ('Vnitřní příčka – materiál a U neznámé',
            'Poloha ze scanu. Údaj o300 mm nezatepleném obvodovém cihelném zdivu se bez dokladu nepřenáší na příčky.'),
        'construction_internal_glazing_unknown': ('Vnitřní prosklení – skladba neznámá',
            'Dvě vnitřní prosklené výplně ze scanu; uživatelovo trojsklo s plastovým rámem se týká vnějších oken.'),
        'construction_internal_door_unknown': ('Vnitřní dveře – skladba neznámá',
            'Geometrie ze scanu; materiál, Ud a míra prosklení nejsou doložené.'),
    }
    for cid, (name, description) in missing.items():
        add_construction(root, cid, name, description)
    if correction:
        add_construction(root,'construction_virtual_air','Otevřený průchod – virtuální hranice vzduchu',
            'Bez hmotné příčky či dveří. Hranice uchovává označení prostorů; model výměny vzduchu a provozu není tímto geometrickým exportem ověřený.')

    # Retain the exterior extent as a *building* shell, not duplicate Spaces.
    outer_shell = node(building, 'ShellGeometry', id='shell_public_exterior', unit='Meters')
    node(outer_shell, 'Description', 'Původní veřejný vnější obrys včetně sedlové střechy; kontext místností. Analytický vzduchový objem místností je oddělený.')
    closed = node(outer_shell, 'ClosedShell')
    exterior_faces = prior.xpath('//g:Campus/g:Surface[@surfaceType="ExteriorWall" or @surfaceType="Roof" or @surfaceType="SlabOnGrade"]', namespaces=N)
    public_walls = [points(s) for s in exterior_faces if s.get('surfaceType') == 'ExteriorWall']
    canonical_normals = {}
    for surface in prior.xpath('//g:Surface', namespaces=N):
        for op in surface.findall('g:Opening', namespaces=N):
            canonical_normals[op.findtext('g:CADObjectId', namespaces=N)] = norm(points(surface))
    for face in exterior_faces:
        loop = node(closed, 'PolyLoop')
        for p in transform(points(face)):
            cp = node(loop, 'CartesianPoint')
            for v in p:
                node(cp, 'Coordinate', f'{v:.8f}')

    attic_id = 'central_attic'
    space_ids = {r.id: identifier('space', r.id) for r in doc.thermal_zones}
    space_ids[attic_id] = attic_id
    old_attic = prior.xpath('//g:Space[@id="central_attic"]', namespaces=N)[0]
    old_attic_faces = [s for s in prior.xpath('//g:Surface', namespaces=N)
        if attic_id in [a.get('spaceIdRef') for a in s.findall('g:AdjacentSpaceId', namespaces=N)]]
    attic_floor = next(s for s in old_attic_faces if s.get('surfaceType') == 'InteriorFloor')
    attic_z = float(points(attic_floor)[0, 2])
    attic_footprint = Polygon(points(attic_floor)[:, :2])
    faces = []
    wall_by_id = {w['id']: w for w in compiled['walls']}
    all_by_id = {f['id']: f for f in [*compiled['walls'], *compiled['horizontal']]}
    used = set()

    def is_exterior_wall(vv):
        # Draft classification against the independently stored outer shell.
        # Internal scan gaps must not all become heat-loss facades.
        n = norm(vv)
        center = np.mean(vv, axis=0)
        for public in public_walls:
            pn = norm(public)
            if float(n @ pn) < .99:
                continue
            origin = public[0]
            signed = float((center - origin) @ pn)
            axis = np.array([-pn[1], pn[0], 0.])
            us = [(p - origin) @ axis for p in public]
            u = (center - origin) @ axis
            if -.8 <= signed <= .1 and min(us)-.1 <= u <= max(us)+.1 and public[:, 2].min()-.05 <= center[2] <= public[:, 2].max()+.05:
                return True
        return False

    for f in [*compiled['walls'], *compiled['horizontal']]:
        if f['id'] in used:
            continue
        used.add(f['id'])
        peer = f.get('adjacent')
        if peer:
            used.add(peer)
        vv = np.array(f['vertices'])
        adjacent = [f['room']] + ([all_by_id[peer]['room']] if peer else [])
        kind = 'Wall' if f['id'] in wall_by_id else f['kind']
        if kind == 'Wall':
            is_air = peer and (f.get('air_boundary') or all_by_id[peer].get('air_boundary'))
            typ = 'Air' if is_air else 'InteriorWall' if peer else 'ExteriorWall' if is_exterior_wall(vv) else None
            con = 'construction_virtual_air' if is_air else 'construction_wall' if typ == 'ExteriorWall' else 'construction_partition_unknown'
        elif peer:
            is_air = correction and any(c in correction.get('stair_air_cell_ids',[]) for c in [f['source_cell'],all_by_id[peer]['source_cell']])
            typ, con = ('Air','construction_virtual_air') if is_air else ('InteriorFloor','construction_interstorey_unknown')
        elif kind == 'Floor':
            typ = 'SlabOnGrade' if abs(float(vv[0, 2])) < 1e-6 else None
            con = 'construction_ground_floor_unknown' if typ else 'construction_interstorey_unknown'
        elif abs(float(vv[0, 2]) - attic_z) < 1e-6 and attic_footprint.buffer(1e-6).covers(Polygon(vv[:, :2])):
            typ, con = 'Ceiling', 'construction_attic_ceiling_unknown'
            adjacent.append(attic_id)
        else:
            # Ground-floor ceiling under upper rooms is not an outdoor roof.
            footprint = Polygon(vv[:, :2])
            above = [Polygon(c.polygon, c.holes) for c in cells if c.elevation > vv[0, 2]+1e-5]
            beneath_upper = above and footprint.intersection(unary_union(above)).area > footprint.area*.5
            typ, con = ('Ceiling', 'construction_interstorey_unknown') if beneath_upper else ('Roof', 'construction_roof_flat')
        row = dict(id=identifier('surface', f['id']), source_id=f['id'], vertices=vv.tolist(),
            adjacent=adjacent, surface_type=typ, construction=con, openings=[], source_cell=f['source_cell'], unresolved=typ is None)
        if typ is None:
            row['surface_type'] = 'InteriorWall' if kind == 'Wall' else 'InteriorFloor'
        if kind == 'Wall':
            for o in f['openings']:
                source_id = f['opening_sources'][o.id]
                if source_id in canonical_ids:
                    continue
                row['openings'].append(dict(id=identifier('opening', f['id']+'|'+o.id), source_id=source_id,
                    kind=o.kind, vertices=np.array(opening_vertices(f, o)).tolist(),
                    construction='construction_internal_glazing_unknown' if o.kind == 'window' else 'construction_internal_door_unknown',
                    description='Vnitřní / dosud nerozhodnutá výplň ze scanu; nepřebírá skladbu vnějších oken.'))
        faces.append(row)

    # Keep the gable attic, pair its bottom with the actual upper room caps.
    attic_caps = [f for f in faces if attic_id in f['adjacent']]
    covered = unary_union([Polygon(np.array(f['vertices'])[:, :2]) for f in attic_caps])
    for i, p in enumerate(planar_pieces(attic_footprint.difference(covered))):
        vv = [[x, y, attic_z] for x, y in p.exterior.coords[:-1]]
        if norm(vv)[2] > 0:
            vv = vv[::-1]
        faces.append(dict(id='attic_floor_residual_'+str(i), source_id='attic_floor_residual_'+str(i), vertices=vv,
            adjacent=[attic_id], surface_type='InteriorFloor', construction='construction_attic_ceiling_unknown', openings=[], source_cell=None, unresolved=True))
    for s in old_attic_faces:
        if s is attic_floor:
            continue
        # lxml identity is stable, but compare id too for clear semantics.
        if s.get('id') == attic_floor.get('id'):
            continue
        faces.append(dict(id='attic_'+s.get('id'), source_id=s.get('id'), vertices=points(s).tolist(),
            adjacent=[attic_id], surface_type=s.get('surfaceType'), construction=s.get('constructionIdRef'), openings=[], source_cell=None))

    # Re-host known exterior apertures onto the room-side analytic surfaces.
    # Nearest outward plane wins for each actual fragment. Never duplicate a
    # pane on the parallel 80 mm scan sliver and the outdoor face behind it.
    opening_receipt = []
    for aperture in expected:
        center = np.array(aperture['shell_center_xy'])
        axis = np.array(aperture['source_geometry']['axis_xy']); axis /= np.linalg.norm(axis)
        normal = canonical_normals[aperture['id']]
        desired = box(-aperture['width']/2, aperture['z'], aperture['width']/2, aperture['z']+aperture['height'])
        candidates = []
        for f in faces:
            vv = np.array(f['vertices'])
            if len(f['adjacent']) != 1 or abs(norm(vv)[2]) > .01 or float(norm(vv) @ normal) < .99:
                continue
            wall_axis = vv[1, :2] - vv[0, :2]
            if np.linalg.norm(wall_axis) < 1e-8:
                continue
            wall_axis /= np.linalg.norm(wall_axis)
            if abs(float(wall_axis @ axis)) < .999:
                continue
            p0 = vv[0, :2]
            nn = norm(vv)[:2]
            distance = abs(float((center-p0) @ nn))
            if distance > .8:
                continue
            projected = Polygon([(float((p[:2]-center) @ axis), p[2]) for p in vv])
            region = projected.intersection(desired)
            if region.area > 1e-8:
                candidates.append((distance, f, projected, nn))
        remaining = desired
        pieces = []
        for distance, f, projected, nn in sorted(candidates, key=lambda a: (a[0], a[1]['id'])):
            region = projected.intersection(remaining)
            for p in planar_pieces(region):
                vv = np.array(f['vertices']); p0 = vv[0, :2]
                vv_open = []
                for u, z in p.exterior.coords[:-1]:
                    xy = center + axis*u
                    xy -= nn * float((xy-p0) @ nn)
                    vv_open.append([*xy, z])
                if float(norm(vv_open) @ norm(vv)) < 0:
                    vv_open.reverse()
                oid = identifier('opening', aperture['id']+'|'+f['id']+'|'+str(len(pieces)))
                description = ('Vnější výplň '+aperture['id']+' z uloženého modelu r'+str(doc.revision)+'. '
                    f'Projekce na analytický líc místnosti {distance:.4f} m; rozměry zachované, nejde o nové zaměření.')
                f['surface_type'] = 'ExteriorWall'; f['construction'] = 'construction_wall'
                f['unresolved'] = False
                f['openings'].append(dict(id=oid, source_id=aperture['id'], kind=aperture['kind'], vertices=vv_open,
                    exterior=True, construction='construction_window_triple' if aperture['kind']=='window' else aperture['construction_id'], description=description))
                pieces.append(dict(id=oid, surface_id=f['id'], space_id=f['adjacent'][0], area_m2=p.area, projection_m=distance))
            remaining = remaining.difference(projected)
        if remaining.area > .002:
            raise ValueError('Vnější otvor nepřenesen celý: '+aperture['id']+'; chybí '+str(remaining.area))
        opening_receipt.append(dict(source_id=aperture['id'], kind=aperture['kind'], source_area_m2=desired.area,
            exported_area_m2=sum(p['area_m2'] for p in pieces), untransferred_area_m2=remaining.area, pieces=pieces))

    # Serialize a single globally noded surface book, then construct every
    # room shell from that book. Peer faces are never independent copies.
    rings = {}
    for f in faces:
        rings[f['id']] = {}; write_vertices(rings[f['id']], transform(f['vertices']))
    node_rings(rings)
    shells = defaultdict(list)
    for f in faces:
        vv = vertices(rings[f['id']])
        attrs = dict(id=f['id'], constructionIdRef=f['construction'], exposedToSun=str(f['surface_type'] in {'Roof','ExteriorWall'}).lower())
        if f['surface_type']:
            attrs['surfaceType'] = f['surface_type']
        surface = node(campus, 'Surface', **attrs)
        node(surface, 'Name', f['source_id'])
        node(surface, 'Description', ('Uživatelem opravená exportní dispozice, původní zdroj r' if correction else 'Zdrojová geometrie místností r')+str(doc.revision)+'. '+
            ('UNRESOLVED: nespárovaná scanová hranice; chybí protější místnost / doložená tepelná návaznost. Geometrická vnitřní plocha, nikoli potvrzená adiabatická nebo venkovní okrajová podmínka.' if f.get('unresolved') else
             'Analytický líc; vnější rozměry a úplnost tepelných vazeb nejsou přejaté.'))
        for i, rid in enumerate(f['adjacent']):
            node(surface, 'AdjacentSpaceId', spaceIdRef=space_ids[rid])
            shells[rid].append(vv if i == 0 else vv[::-1])
        rectangular = node(surface, 'RectangularGeometry', unit='Meters')
        normal = norm(vv)
        azimuth = math.degrees(math.atan2(normal[0], normal[1]))%360 if np.linalg.norm(normal[:2]) > 1e-8 else 0.
        node(rectangular, 'Azimuth', f'{azimuth:.9f}')
        node(rectangular, 'Tilt', f'{math.degrees(math.acos(float(np.clip(normal[2],-1,1)))):.9f}')
        polygon(surface, vv)
        for opening in f['openings']:
            attrs = dict(id=opening['id'], coordinatesAbsolute='true', constructionIdRef=opening['construction'],
                openingType='FixedWindow' if opening['kind']=='window' else 'NonSlidingDoor')
            if opening.get('exterior') and opening['kind']=='window':
                attrs['windowTypeIdRef'] = 'window_triple_plastic'
            op = node(surface, 'Opening', **attrs)
            node(op, 'Name', opening['source_id']); node(op, 'Description', opening['description'])
            node(op, 'CADObjectId', opening['source_id']); polygon(op, transform(opening['vertices']))

    closure_faces = {}
    for rid, vv_list in shells.items():
        for i, vv in enumerate(vv_list):
            f = dict(zone_name=rid, outside_boundary_condition='Outdoors')
            write_vertices(f, vv); closure_faces[rid+'_'+str(i)] = f
    closure = enclosure_audit({'BuildingSurface:Detailed': closure_faces})
    assert closure['closed'], json.dumps(closure)
    volumes = {z['zone_id']:z['geometric_volume_m3'] for z in closure['zones']}
    room_receipt = []
    for i, room in enumerate(doc.thermal_zones):
        room_cells = [c for c in cells if owners[c.id] == room.id]
        record = dict(id=room.id, space_id=space_ids[room.id], code=f'Z{i+1:02}', name=room.name,
            storey='storey_1NP' if room.story==0 else 'storey_2NP', source_cells=[c.id for c in room_cells],
            area_m2=sum(area(c) for c in room_cells), volume_m3=volumes[room.id], elevation_m=room.elevation,
            top_m=max(c.elevation+c.height for c in room_cells), room_layout_status='working_scan_layout')
        room_receipt.append(record)
    room_receipt.append(dict(id=attic_id, space_id=attic_id, code='P', name='Nevytápěná nepřístupná půda',
        storey='storey_attic', area_m2=attic_footprint.area, volume_m3=volumes[attic_id], elevation_m=attic_z,
        top_m=max(float(v[2]) for f in shells[attic_id] for v in f), source_cells=[], room_layout_status='estimated_lower_boundary'))
    building.find('g:Area',namespaces=N).text=f"{sum(r['area_m2'] for r in room_receipt):.8f}"
    for r in room_receipt:
        attrs = dict(id=r['space_id'], buildingStoreyIdRef=r['storey'])
        if r['id'] == attic_id:
            attrs['conditionType'] = 'Unconditioned'
        space = node(building, 'Space', **attrs)
        node(space, 'Name', r['code']+' · '+r['name'])
        node(space, 'Description', ('Nevytápěná půda podle uživatele; spodní hranice je odhad.' if r['id']==attic_id else
            'Původní pracovní místnost ze scanu, source_id='+r['id']+'. Složená geometrie používá přesné původní výškové buňky. Provozní režim není tímto exportem potvrzený.'))
        node(space, 'Area', f"{r['area_m2']:.8f}"); node(space, 'Volume', f"{r['volume_m3']:.8f}")
        footprint = attic_footprint if r['id']==attic_id else Polygon(next(room for room in doc.thermal_zones if room.id==r['id']).polygon)
        polygon(space, transform([[x,y,r['elevation_m']] for x,y in footprint.exterior.coords[:-1]]))
        sh = node(node(space, 'ShellGeometry', id=identifier('shell', r['id']), unit='Meters'), 'ClosedShell')
        for vv in shells[r['id']]:
            loop = node(sh, 'PolyLoop')
            for p in vv:
                cp = node(loop, 'CartesianPoint')
                for v in p:
                    node(cp, 'Coordinate', f'{v:.8f}')
        node(space, 'CADObjectId', r['id'])
    for sid, name, z in [('storey_1NP','1.NP · přízemí',0), ('storey_2NP','2.NP · horní podlaží',3.35), ('storey_attic','Nevytápěná půda · odhad spodní hranice',attic_z)]:
        storey = node(building, 'BuildingStorey', id=sid)
        node(storey, 'Name', name); node(storey, 'Level', z, unit='Meters')

    path = OUT / (output_stem+'.gbxml')
    path.write_bytes(E.tostring(root, encoding='utf-8', xml_declaration=True, pretty_print=True))
    read = E.parse(str(path), E.XMLParser(resolve_entities=False, no_network=True))
    E.XMLSchema(E.parse(str(SCHEMA))).assertValid(read)
    ids = read.xpath('//@id'); assert len(ids)==len(set(ids))
    for element in read.iter():
        for key, value in element.attrib.items():
            if key.endswith('IdRef'):
                assert value in ids, value
    readback = {}
    for space in read.xpath('//g:Space', namespaces=N):
        for i, loop in enumerate(space.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop', namespaces=N)):
            f = dict(zone_name=space.get('id'), outside_boundary_condition='Outdoors')
            write_vertices(f, [[float(x.text) for x in p] for p in loop]); readback[space.get('id')+'_'+str(i)] = f
    read_closure = enclosure_audit({'BuildingSurface:Detailed':readback})
    assert read_closure['closed']
    for r in room_receipt:
        got = next(z['geometric_volume_m3'] for z in read_closure['zones'] if z['zone_id']==r['space_id'])
        assert abs(got-r['volume_m3']) < 1e-5
    actual = defaultdict(float)
    for op in read.xpath('//g:Opening', namespaces=N):
        actual[op.findtext('g:CADObjectId', namespaces=N)] += float(np.linalg.norm(vector_area(points(op))))
    for w in expected:
        assert abs(actual[w['id']]-w['width']*w['height']) < .002, w['id']
    # Aperture plane + polygon containment and no double counting on a host.
    for surface in read.xpath('//g:Campus/g:Surface[g:Opening]', namespaces=N):
        vv = points(surface); origin = vv[0]; nn = norm(vv)
        u = vv[1]-origin; u /= np.linalg.norm(u); v = np.cross(nn,u)
        flatten = lambda a: Polygon([((p-origin)@u,(p-origin)@v) for p in a])
        parent = flatten(vv); regions = []
        for op in surface.findall('g:Opening',namespaces=N):
            op_points = points(op)
            assert max(abs((p-origin)@nn) for p in op_points) < 1e-6
            region = flatten(op_points)
            assert parent.buffer(2e-7).covers(region), op.get('id')
            assert all(region.intersection(other).area < 1e-6 for other in regions), op.get('id')
            regions.append(region)
    # Shared surface / shell agreement is checked from serialized vertices,
    # including reciprocal orientation, not only independent closure.
    tag = lambda a: tuple(sorted(tuple(round(float(x),7) for x in p) for p in a))
    shell_book = defaultdict(dict)
    for space in read.xpath('//g:Space', namespaces=N):
        for loop in space.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop',namespaces=N):
            vv = np.array([[float(x.text) for x in p] for p in loop])
            shell_book[space.get('id')][tag(vv)] = norm(vv)
    shared_count = 0
    for surface in read.xpath('//g:Campus/g:Surface', namespaces=N):
        vv = points(surface); nn = norm(vv)
        adjacent = surface.findall('g:AdjacentSpaceId',namespaces=N)
        for i,adj in enumerate(adjacent):
            alignment = float(shell_book[adj.get('spaceIdRef')][tag(vv)] @ nn)
            assert alignment > .99999 if i==0 else alignment < -.99999
        shared_count += len(adjacent)==2
    angular_error = []
    for surface in read.xpath('//g:Campus/g:Surface', namespaces=N):
        n = norm(points(surface)); az = math.degrees(math.atan2(n[0],n[1]))%360 if np.linalg.norm(n[:2]) > 1e-8 else 0.
        stored = float(surface.findtext('g:RectangularGeometry/g:Azimuth',namespaces=N))
        angular_error.append(abs((az-stored+180)%360-180))
    assert max(angular_error) < .00001
    # Floor/ceiling constructions must always be present and meaningful, even
    # when source thermal properties are explicitly missing.
    floor_receipt = []
    for f in faces:
        if abs(norm(f['vertices'])[2]) < .9:
            continue
        floor_receipt.append(dict(surface_id=f['id'], space_ids=f['adjacent'], type=f['surface_type'], construction_id=f['construction'],
            status='virtual_air_boundary' if f['surface_type']=='Air' else 'partial_source_assembly' if f['construction']=='construction_roof_flat' else 'missing_assembly', u_w_m2k=None))
    receipt = dict(project_id=doc.id, source_revision=doc.revision, snapshot_sha256=hashlib.sha256(snapshot_bytes).hexdigest(),
        schema_valid=True, shell_readback=read_closure, spaces=len(room_receipt), scanned_rooms=12, source_cells=len(cells),
        building_storeys=3, rooms=room_receipt, source_exterior_windows=9, source_exterior_doors=4,
        opening_transfer=opening_receipt, floor_ceiling_assignments=floor_receipt,
        readback_checks=dict(apertures_contained=True,host_apertures_nonoverlapping=True,shared_surfaces_checked=shared_count,shared_surface_shells_identical=True),
        unresolved_scan_surfaces=sum(bool(f.get('unresolved')) for f in faces),
        orientation=dict(coordinates='local East/North/Up, rotation baked into every point', cad_model_azimuth_deg=0,
            source_rotation_ccw_deg=registration['rotation_deg'], source_model_positive_y_bearing_deg=registration['north_deg'],
            source='ČÚZK S-JTSK control points transformed to local WGS84 azimuthal-equidistant East/North frame',
            fit_rmse_m=float(np.sqrt(np.mean(residuals**2))), reference_frame_latitude=lat, reference_frame_longitude=lon,
            independently_surveyed=False, max_surface_azimuth_readback_error_deg=max(angular_error)),
        complete_for_simulation=False, imported_in_target_vendor=False, live_project_mutated=False, warnings=warnings)
    if correction:
        receipt['room_corrections']=correction
        receipt['air_interfaces']=[dict(surface_id=f['id'],zone_ids=f['adjacent'],area_m2=float(np.linalg.norm(vector_area(np.array(f['vertices']))))) for f in faces if f['surface_type']=='Air']
    version='v5' if correction else 'v4'
    receipt_path=OUT/('mistnosti-sever-kontrola-'+version+'.json')
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n')
    readme=OUT/('MISTNOSTI-SEVER-CTETE-ME-'+version+'.txt')
    readme.write_text('HASIČKA VRANOV · gbXML '+version+'\n\n'+'\n'.join(warnings)+'\n\n'
        'Podlahy/stropy mají vlastní Construction vazbu a popis rozsahu znalosti. Neznámé číselné hodnoty nejsou nulové hodnoty.\n'
        'Střechy: posudek11/2023, hasička, str.7–9; obvodové zdivo, okna, vrata a půda: uživatel17.11.2026.\n'
        'Soubor kontrola obsahuje přiřazení každé podlahy/stropu, původ místností, přesun otvorů a orientaci.\n')
    archive_path=OUT/(output_stem+'.zip')
    with zipfile.ZipFile(archive_path,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for p in [path,receipt_path,readme,*support_files]:
            archive.write(p,p.name)
    web_path=Path(web_path);web_path.mkdir(parents=True,exist_ok=True)
    for p, dest in [(path,'hasicka-vranov-'+version+'.gbxml'),(receipt_path,'kontrola.json'),(archive_path,'hasicka-vranov-'+version+'.zip')]:
        shutil.copyfile(p,web_path/dest)
    for p in support_files:
        shutil.copyfile(p,web_path/p.name)
    assert source.read_bytes()==snapshot_bytes
    print(json.dumps({k:receipt[k] for k in ['schema_valid','spaces','scanned_rooms','source_cells','source_exterior_windows','source_exterior_doors','unresolved_scan_surfaces','orientation']},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
