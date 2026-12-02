"""An isolated, source-linked geometric preview for a stepped attic fit-out."""
import json
from collections import defaultdict
from math import cos, dist, radians, sin
from pathlib import Path
from tempfile import NamedTemporaryFile

from shapely import set_precision
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from . import document_building, document_openings, geometry, roof_geometry, store, thermal_zoning
from .models import Model, Opening, Room


class PrepareRequest(Model):
    revision: int


def _span(room, wall, offset, width):
    start, end = geometry.wall_edges(room)[wall]
    length = dist(start, end)
    return [tuple(a + station * (b - a) / length for a, b in zip(start, end))
            for station in (offset, offset + width)]


def unresolved_openings(doc):
    pending = [part for part in (doc.building or {}).get('parts', [])
               if part.get('details', {}).get('requires_thermal_zone')]
    if (not pending or not thermal_zoning.current(doc) or not roof_geometry.current(doc)
            or (doc.zoning or {}).get('kind') == 'working-stepped-attic'):
        return pending
    # A genuine current zoning can clear the gate only when it actually
    # contains the same exterior apertures with their full source dimensions.
    assigned = {item['source_opening_id'] for item in (doc.zoning or {}).get('opening_assignments', [])
                if item.get('action') != 'excluded-party-wall' and item.get('source_opening_id')}
    flagged = {item['id'] for item in (doc.zoning or {}).get('unresolved_openings', [])}
    modeled = {opening.id for zone in doc.thermal_zones for opening in zone.openings}
    candidates = (assigned & modeled) - flagged
    if not any(part['id'] in candidates for part in pending):
        return pending
    try:
        checked = document_openings.audit(doc)
    except ValueError:
        return pending
    if not checked['geometry_enclosure']['closed'] or checked['apertures']['max_outside_parent_area_m2'] > .0001:
        return pending
    source = {item['id']: item for item in checked['facade_openings']}
    blocks = {room.id: room for room in doc.rooms}
    recipe = document_building.Recipe.model_validate(doc.reconstruction['document_recipe']['parameters'])
    offsets = {opening.id: opening.offset for block in recipe.blocks for opening in block.openings}
    matching = set()
    for zone in doc.thermal_zones:
        for opening in zone.openings:
            original = source.get(opening.id)
            if not original or opening.id not in candidates:
                continue
            block = blocks[original['block_id']]
            expected = _span(block, original['wall'], offsets[opening.id], original['width_m'])
            actual = _span(zone, opening.wall, opening.offset, opening.width)
            if (LineString(expected).hausdorff_distance(LineString(actual)) < .001
                    and abs(opening.height - original['height_m']) < .0001
                    and abs(zone.elevation + opening.sill - block.elevation - original['sill_m']) < .0001):
                matching.add(opening.id)
    return [part for part in pending if part['id'] not in matching]


def _layout(doc):
    if not unresolved_openings(doc) or not roof_geometry.current(doc) or len(doc.rooms) != 1:
        return None
    raw = (doc.reconstruction or {}).get('document_recipe')
    if not raw:
        return None
    recipe = document_building.Recipe.model_validate(raw['parameters'])
    source = doc.rooms[0]
    block = next((block for block in recipe.blocks if block.id == source.id), None)
    if not block:
        return None
    shell = set_precision(Polygon(source.polygon, source.holes), .001)
    if shell.geom_type != 'Polygon' or not shell.equals(box(*shell.bounds)):
        return None
    needed = {part['id'] for part in unresolved_openings(doc)}
    gable = [opening for opening in block.openings if opening.id in needed]
    if {opening.id for opening in gable} != needed or len({opening.wall for opening in gable}) != 1:
        return None
    wall = geometry.wall_edges(source)[gable[0].wall]
    axis = next((i for i in range(2) if abs(wall[0][i] - wall[1][i]) < .001), None)
    if axis is None:
        return None
    wall_coordinate = round(wall[0][axis], 3)
    side = axis if wall_coordinate == shell.bounds[axis] else axis + 2
    if shell.bounds[side] != wall_coordinate:
        return None
    groups = defaultdict(list)
    for slab in recipe.visual_details:
        if slab.block_id == source.id and slab.kind == 'slab' and not any(slab.rotation_deg):
            groups[(slab.reference.asset_id, slab.reference.page)].append(slab)
    plans = {(sheet.asset_id, sheet.page): sheet for sheet in recipe.sheets}
    assets = {asset['id']: asset for asset in doc.evidence if not asset.get('generated')}
    floors = []
    for key in {(o.reference.asset_id, o.reference.page) for o in gable}:
        plan, slabs, asset = plans.get(key), groups.get(key), assets.get(key[0])
        if not plan or plan.story is None or plan.story <= (source.story or 0) or not slabs or not asset:
            return None
        levels = {round(s.center[2] + s.size[2] / 2, 3) for s in slabs}
        if len(levels) != 1:
            return None
        patch = unary_union([box(s.center[0] - s.size[0] / 2, s.center[1] - s.size[1] / 2,
                                s.center[0] + s.size[0] / 2, s.center[1] + s.size[1] / 2) for s in slabs])
        bounds = [round(value, 3) for value in patch.bounds]
        bounds[side] = wall_coordinate
        floors.append(dict(story=plan.story, elevation=levels.pop(), outline=box(*bounds).intersection(shell),
                           slab_area_m2=patch.area, plan=plan, asset=asset, slab_ids=[s.id for s in slabs]))
    if len(floors) != 2:
        return None
    floors.sort(key=lambda floor: floor['elevation'])
    low, high = floors
    high['outline'] = high['outline'].intersection(low['outline'])
    if not (source.elevation < low['elevation'] < high['elevation'] < doc.thermal_roof['ridge_z']
            and 0 < high['outline'].area < low['outline'].area < shell.area):
        return None
    return source, block, shell, floors


def _signature(doc):
    return thermal_zoning.stamp(dict(version=1, model=thermal_zoning.source_signature(doc),
        roof={k: v for k, v in (doc.thermal_roof or {}).items() if k != 'zone_meshes'},
        physical=(doc.building or {}).get('geometry_hash'),
        assets={a['id']: a.get('sha256') for a in doc.evidence if not a.get('generated')}))


def _path(doc):
    return store.DATA / 'penb-working-zones' / doc.id / (_signature(doc) + '.json')


def status(doc):
    if not unresolved_openings(doc):
        return None
    candidate = _layout(doc)
    if not candidate:
        return None
    path = _path(doc)
    if path.is_file():
        with path.open() as stream:
            saved = json.load(stream)
        return {**saved['report'], 'download_url': f'/api/projects/{doc.id}/intake-flow/working-zones'}
    return dict(status='available', openings=[part['name'] for part in unresolved_openings(doc)])


def _plan_point(plan, xy):
    width, height = plan.image_size
    ax, ay = plan.anchor[0]
    bx, by = plan.anchor[1]
    scale = plan.length_m / dist((ax * width, ay * height), (bx * width, by * height))
    x, y = xy
    angle = radians(plan.rotation_deg)
    return (plan.origin[0] + (x * cos(angle) + y * sin(angle)) / (width * scale),
            plan.origin[1] - (-x * sin(angle) + y * cos(angle)) / (height * scale))


def prepare(doc):
    layout = _layout(doc)
    if not layout:
        raise ValueError('V aktuálním 3D modelu chybí podklad pro bezpečné sestavení pracovních zón.')
    source, block, shell, floors = layout
    low, high = floors
    low_floor, high_floor = low['outline'], high['outline']
    low_z, high_z = low['elevation'], high['elevation']
    ridge = doc.thermal_roof['ridge_z']
    rooms = []

    def add_rooms(key, label, footprint, story, floor, ceiling, under_roof, refs):
        footprints = [footprint] if isinstance(footprint, Polygon) else list(footprint.geoms)
        for index, piece in enumerate(footprints):
            if piece.area <= .001:
                continue
            piece = orient(piece, 1)
            rooms.append(Room(id=f'{key}-{index + 1}', name=label, story=story, elevation=floor,
                height=ceiling - floor, source_room_id=source.id if under_roof else None,
                polygon=list(piece.exterior.coords)[:-1], holes=[list(r.coords)[:-1] for r in piece.interiors],
                origin='documents', source_ids=list(dict.fromkeys([*source.source_ids, *refs])),
                notes=['Pracovní geometrický odhad. Tepelný režim a vnitřní hranice čekají na ověření.']))

    low_ref, high_ref = low['plan'].asset_id, high['plan'].asset_id
    add_rooms('core', f'{source.story}. NP · pod vestavbou', low_floor, source.story, source.elevation, low_z, False, [low_ref])
    add_rooms('hall', f'{source.story}. NP · prostor mimo vestavbu', shell.difference(low_floor),
              source.story, source.elevation, ridge, True, [low_ref])
    add_rooms('lower', f'{low["story"]}. NP · pod horním podlažím', high_floor, low['story'], low_z, high_z, False, [low_ref, high_ref])
    add_rooms('lower-roof', f'{low["story"]}. NP · pod šikmou střechou', low_floor.difference(high_floor),
              low['story'], low_z, ridge, True, [low_ref, high_ref])
    add_rooms('upper-roof', f'{high["story"]}. NP · pod šikmou střechou', high_floor, high['story'], high_z, ridge, True, [high_ref])

    floor_reports = {}
    for floor in floors:
        plan, asset = floor['plan'], floor['asset']
        floor_reports[plan.asset_id, plan.page] = dict(story=floor['story'], asset_id=plan.asset_id,
            page=plan.page, filename=asset['filename'], source_sha256=asset['sha256'],
            elevation_m=floor['elevation'], gross_outline_area_m2=round(floor['outline'].area, 2),
            visible_slab_area_m2=round(floor['slab_area_m2'], 2), slab_ids=floor['slab_ids'], marks=[])
    needs_zone = {part['id'] for part in unresolved_openings(doc)}
    suppressed = {item['id'] for item in (doc.building or {}).get('suppressed_openings', []) if item['reason'] == 'party-wall'}
    assignments = []
    for opening in block.openings:
        if opening.representation != 'aperture' or opening.id in suppressed:
            continue
        if opening.shape != 'rectangular':
            raise ValueError(f'Otvor {opening.id} má tvar, který tento náhled nepodporuje.')
        points = _span(source, opening.wall, opening.offset, opening.width)
        line = LineString(points)
        bottom = source.elevation + opening.sill
        top = bottom + opening.height
        matches = [(room, index, min(dist(start, point) for point in points))
                   for room in rooms if room.elevation - .0001 <= bottom and top <= room.elevation + room.height + .0001
                   if not room.source_room_id or all(roof_geometry.height(doc.thermal_roof, point) >= top - .0001 for point in points)
                   for index, (start, end) in enumerate(geometry.wall_edges(room))
                   if LineString([start, end]).buffer(.0008).covers(line)]
        if len(matches) != 1:
            raise ValueError(f'Otvor {opening.id} nemá v pracovním návrhu jedinou obvodovou stěnu v celé své šířce a výšce.')
        room, wall, offset = matches[0]
        room.openings.append(Opening(id=opening.id, kind=opening.kind, wall=wall, offset=offset, width=opening.width,
                                     height=opening.height, sill=max(0., bottom - room.elevation)))
        if opening.id in needs_zone:
            ref = opening.reference
            plan = next(floor['plan'] for floor in floors if (floor['plan'].asset_id, floor['plan'].page) == (ref.asset_id, ref.page))
            if room.story != plan.story:
                raise ValueError(f'Otvor {opening.id} vychází na jiné podlaží než v půdorysu.')
            x, y = _plan_point(plan, line.interpolate(.5, normalized=True).coords[0])
            if not 0 <= x <= 1 or not 0 <= y <= 1:
                raise ValueError(f'Otvor {opening.id} je mimo kalibrovaný půdorys.')
            item = dict(id=opening.id, label=opening.label or opening.id, zone_id=room.id, zone=room.name,
                        story=room.story, source_opening_id=opening.id, asset_id=ref.asset_id, page=ref.page,
                        opening_area_m2=round(opening.width * opening.height, 3), x=x, y=y)
            assignments.append(item)
            floor_reports[ref.asset_id, ref.page]['marks'].append(dict(code=opening.id, x=x, y=y))
    draft = doc.model_copy(deep=True)
    draft.thermal_zones = rooms
    draft.approved_revision = None
    draft.zoning = dict(kind='working-stepped-attic', status='draft', source_signature=thermal_zoning.source_signature(doc),
        virtual_boundaries=[], parameters={}, unresolved_openings=[], opening_assignments=assignments)
    roof_geometry.attach(draft)
    checked = document_openings.audit(draft)
    if not checked['geometry_enclosure']['closed'] or checked['apertures']['max_outside_parent_area_m2'] > .0001:
        raise ValueError('Geometrická kontrola pracovních zón nenašla uzavřené prostory se správně osazenými otvory.')
    report = dict(status='prepared', source_revision=doc.revision, geometry_closed=True, zone_count=len(rooms),
        openings=assignments, floors=list(floor_reports.values()), aperture_count=checked['apertures']['openings'],
        uncertainties=[
            'Obrysy vestavby jsou odhadnuté z uložených podlahových desek a dovedené k obvodové stěně.',
            'Přesný otvor schodiště a oddělení místností v podkroví nejsou v pracovních zónách vyřešené.',
            'Vytápění, normové profily a stavební stav se musí přiřadit z uložených podkladů a odpovědí před výpočtem.'])
    path = _path(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as stream:
        temp = stream.name
        json.dump(dict(report=report, thermal_zones=[room.model_dump(mode='json', exclude={'thermal_role'}) for room in rooms],
                       zoning=draft.zoning, enclosure=checked['geometry_enclosure'], apertures=checked['apertures']),
                  stream, ensure_ascii=False, allow_nan=False)
    Path(temp).replace(path)
    return status(doc)


def download(doc):
    path = _path(doc)
    if not path.is_file() or not unresolved_openings(doc):
        raise ValueError('Pro aktuální model ještě nejsou připravené pracovní tepelné zóny.')
    return path
