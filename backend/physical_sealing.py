"""Geometric air-path diagnostics on saved triangle meshes at stated precision.

Axis-plane floods are a necessary sampled assembly check, not a blower-door
result, a source-completeness review, or a proof of every possible 3-D path.
Interior joints can remain open while the exterior passes; explicit joint
patches therefore have an independent optional coverage check. Nothing here
changes meshes or invents closures for a source-supported passage.
"""
from collections import Counter, OrderedDict
import copy
import hashlib
import json
import math
import threading

import numpy as np
from shapely import set_precision
from shapely.geometry import LineString, Polygon, box
from shapely.ops import polygonize, unary_union

VERSION = 'saved-triangle-sealing-1'
SNAP_PRECISION_M = 1e-6
MAX_SNAP_PRECISION_M = 1e-5
MATERIAL_KINDS = frozenset({'facade', 'partition', 'slab', 'roof', 'stair', 'window', 'door'})
OPAQUE_KINDS = MATERIAL_KINDS - {'window', 'door'}
_AXIS = {'x': 0, 'y': 1, 'z': 2}
_cache = OrderedDict()
_cache_lock = threading.RLock()


def _snap_coordinates(values, precision):
    # Canonicalise half-grid ties before rounding: two triangles sharing an
    # edge can compute 2238640.5 vs2238640.5000000005 grid units. Banker's
    # rounding would manufacture a 1um crack in the same exact edge.
    scaled = np.round(np.asarray(values) / precision, 8)
    return np.floor(scaled + .5) * precision


def _closed_section_chains(raw, precision):
    """Even endpoint incidence after finer snapping, allowing doubled zero-area faces."""
    ends = _snap_coordinates(raw, precision)
    incidence = Counter()
    for a, b in ends:
        aa, bb = tuple(a), tuple(b)
        if aa != bb:
            incidence[aa] += 1
            incidence[bb] += 1
    return all(n % 2 == 0 for n in incidence.values())


def _section_polygons(raw, precision):
    """Node canonical endpoints and retain material by per-solid ray parity."""
    segments = _snap_coordinates(raw, precision) if precision else raw
    network = unary_union([LineString(s) for s in segments if np.linalg.norm(s[0] - s[1]) > 1e-14])
    # The face and ray parity must use the SAME canonical geometry. A raw
    # shared triangle junction can differ by1ulp from a snapped face's
    # representative point and incorrectly remove an entire disconnected pier.
    a, b = segments[:, 0], segments[:, 1]
    keep = []
    for face in polygonize(network):
        q = face.representative_point()
        crossing = (a[:, 1] > q.y) != (b[:, 1] > q.y)
        aa, bb = a[crossing], b[crossing]
        xx = aa[:, 0] + (q.y - aa[:, 1]) * (bb[:, 0] - aa[:, 0]) / (bb[:, 1] - aa[:, 1])
        if np.count_nonzero(xx > q.x) % 2:
            keep.append(face)
    return unary_union(keep)


def _triangle_plane_segments(triangles, axis, position, uv):
    segments = []
    for tri in triangles:
        hits = []
        for i in range(3):
            a, b = tri[i], tri[(i + 1) % 3]
            da, db = a[axis] - position, b[axis] - position
            if da * db < 0:
                hits.append((a + (b - a) * (-da / (db - da)))[uv])
            if da == 0:
                hits.append(a[uv])
        unique = []
        for hit in hits:
            if not any(np.linalg.norm(hit - q) < 1e-12 for q in unique):
                unique.append(hit)
        if len(unique) == 2 and np.linalg.norm(unique[0] - unique[1]) > 1e-12:
            segments.append(unique)
    return np.asarray(segments)


def _event_plane_section(triangles, axis, position, precision):
    """Closed-solid section at a vertex plane, with no offset or dilation.

    Strictly crossing triangles alone omit edges of a step/slab notch. Use
    each exact half-open side independently and union actual coplanar faces.
    The sides are limits of the SAME saved solid; no neighbouring solid or
    bounding box is substituted and positive gaps remain positive gaps.
    """
    uv = [i for i in range(3) if i != axis]
    low, high = triangles[:, :, axis].min(axis=1), triangles[:, :, axis].max(axis=1)
    shapes = []
    for mask in ((low < position) & (high >= position),
                 (low <= position) & (high > position)):
        raw = _triangle_plane_segments(triangles[mask], axis, position, uv)
        if len(raw):
            shapes.append(_section_polygons(raw, precision))
    for triangle in triangles[(low == position) & (high == position)]:
        projected = triangle[:, uv]
        if precision:
            projected = _snap_coordinates(projected, precision)
        face = Polygon(projected)
        if face.is_valid and face.area > 0:
            shapes.append(face)
    return unary_union(shapes)


def _polygons(shape):
    if shape.geom_type == 'Polygon':
        return [shape] if not shape.is_empty else []
    return [p for item in getattr(shape, 'geoms', ()) for p in _polygons(item)]


def _dict(value):
    return value.model_dump(mode='json') if hasattr(value, 'model_dump') else value


def _axis(value):
    if isinstance(value, str) and value.lower() in _AXIS:
        return _AXIS[value.lower()]
    if isinstance(value, int) and value in (0, 1, 2):
        return value
    raise ValueError('Section axis must be x, y, z, 0, 1 or 2.')


def _box_proven(vertices, faces):
    """Prove an eight-corner rectangular solid from actual triangles only.

    Bounds, closure metadata, kind/name and reported volume do not establish a
    box. Every bbox face must be covered once and triangle edges twice.
    """
    unique, inverse = np.unique(vertices, axis=0, return_inverse=True)
    if len(unique) != 8 or any(len(np.unique(unique[:, a])) != 2 for a in range(3)):
        return False
    lo, hi = unique.min(axis=0), unique.max(axis=0)
    if np.any(hi <= lo):
        return False
    f = inverse[faces]
    counts = Counter(tuple(sorted((int(t[i]), int(t[(i + 1) % 3])))) for t in f for i in range(3))
    if not counts or any(n != 2 for n in counts.values()):
        return False
    areas = np.zeros((3, 2), dtype=float)
    for tri in unique[f]:
        sides = [(a, k) for a in range(3) for k, v in enumerate((lo[a], hi[a])) if np.all(tri[:, a] == v)]
        if len(sides) != 1:
            return False
        a, k = sides[0]
        areas[a, k] += np.linalg.norm(np.cross(tri[1] - tri[0], tri[2] - tri[0])) / 2
    for a in range(3):
        uv = [i for i in range(3) if i != a]
        expected = float(np.prod((hi - lo)[uv]))
        if not np.allclose(areas[a], expected, rtol=1e-12, atol=1e-14):
            return False
    return True


class _Solid:
    def __init__(self, part, precision):
        self.id = part.get('id')
        self.kind = part.get('kind')
        self.vertices = np.asarray(part.get('vertices', []), dtype=float)
        self.faces = np.asarray(part.get('faces', []), dtype=int)
        if (self.vertices.ndim != 2 or self.vertices.shape[1:] != (3,) or not len(self.vertices)
                or self.faces.ndim != 2 or self.faces.shape[1:] != (3,) or not len(self.faces)
                or not np.isfinite(self.vertices).all() or self.faces.min() < 0
                or self.faces.max() >= len(self.vertices)):
            raise ValueError('Invalid saved triangle mesh: ' + str(self.id))
        self.triangles = self.vertices[self.faces]
        self.lo, self.hi = self.vertices.min(axis=0), self.vertices.max(axis=0)
        self.events = [np.unique(self.vertices[:, a]) for a in range(3)]
        self.precision = precision
        self.is_box = _box_proven(self.vertices, self.faces)
        normals = np.cross(self.triangles[:, 1] - self.triangles[:, 0], self.triangles[:, 2] - self.triangles[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        n = normals / np.maximum(lengths[:, None], 1e-30)
        self.static = [bool(np.all((np.abs(n[:, a]) < 1e-12) | (np.abs(n[:, a]) > 1 - 1e-12))) for a in range(3)]
        self.cache = {}
        self.failed_sections = []
        self.collapsed_sections = []
        inverse = np.unique(self.vertices, axis=0, return_inverse=True)[1]
        counts = Counter(tuple(sorted((int(t[i]), int(t[(i + 1) % 3])))) for t in inverse[self.faces] for i in range(3))
        self.open_edges = sum(n == 1 for n in counts.values())
        self.nonmanifold_edges = sum(n > 2 for n in counts.values())

    def section(self, axis, position, *, snapped=True):
        if not self.lo[axis] < position < self.hi[axis]:
            return Polygon()
        # Only static extrusion sections can be cached by vertex interval.
        interval = int(np.searchsorted(self.events[axis], position))
        at_event = bool(np.any(self.events[axis] == position))
        key = (axis, ('event', float(position)) if at_event else interval if self.static[axis] else float(position), snapped)
        if key in self.cache:
            return self.cache[key]
        uv = [i for i in range(3) if i != axis]
        if self.is_box:
            result = box(self.lo[uv[0]], self.lo[uv[1]], self.hi[uv[0]], self.hi[uv[1]])
            if snapped:
                result = set_precision(result, self.precision)
            self.cache[key] = result
            return result
        if at_event and not self.open_edges and not self.nonmanifold_edges:
            result = _event_plane_section(self.triangles, axis, position,
                                          self.precision if snapped else None)
            if snapped and result.is_empty:
                fine = _event_plane_section(self.triangles, axis, position,
                                            max(self.precision * .001, 1e-10))
                if fine.area > 2 * self.precision * np.ptp(self.vertices[:, uv], axis=0).sum():
                    self.failed_sections.append((axis, float(position)))
            if snapped and not result.is_empty:
                result = set_precision(result, self.precision)
            self.cache[key] = result
            return result
        t = self.triangles
        # Midpoint event samples avoid coplanar faces; exact endpoint planes
        # have no volume and are deliberately not treated as a solid section.
        t = t[(t[:, :, axis].min(axis=1) < position) & (t[:, :, axis].max(axis=1) > position)]
        segments = []
        for tri in t:
            hits = []
            for i in range(3):
                a, b = tri[i], tri[(i + 1) % 3]
                da, db = a[axis] - position, b[axis] - position
                if da * db < 0:
                    hits.append((a + (b - a) * (-da / (db - da)))[uv])
                elif da == 0:
                    hits.append(a[uv])
            unique = []
            for h in hits:
                if not any(np.linalg.norm(h - q) < 1e-12 for q in unique):
                    unique.append(h)
            if len(unique) == 2 and np.linalg.norm(unique[0] - unique[1]) > 1e-12:
                segments.append(unique)
        if not segments:
            self.cache[key] = Polygon()
            return self.cache[key]
        raw = np.asarray(segments)
        # Snap endpoints, never dilate material with a positive buffer.
        result = _section_polygons(raw, self.precision if snapped else None)
        if snapped and result.is_empty:
            # Door-sized cuts may leave only <grid jamb slivers in the saved
            # host. Establish their finer cross-section rather than calling
            # every legitimately empty aperture slice an unresolved chain.
            fine_precision = max(self.precision * .001, 1e-10)
            fine = _section_polygons(raw, fine_precision)
            chains_closed = _closed_section_chains(raw, fine_precision)
            spans = np.ptp(raw.reshape((-1, 2)), axis=0)
            collapse_area_bound = float(2 * self.precision * spans.sum())
            if fine.area > collapse_area_bound or not chains_closed:
                self.failed_sections.append((axis, float(position)))
            else:
                self.collapsed_sections.append(dict(axis='xyz'[axis], position_m=float(position),
                                                    finer_material_area_m2=float(fine.area), finer_chains_closed=chains_closed,
                                                    snap_collapse_area_bound_m2=collapse_area_bound))
        if snapped and not result.is_empty:
            result = set_precision(result, self.precision)
        self.cache[key] = result
        return result


def _cell_values(data):
    # Physical source mass cells stay authoritative after thermal zoning.
    # Derived solver polygons are snapped in a different precision/plane and
    # must never create a phantom external air leak outside the source block.
    return data.get('rooms') or []


def _cells(data):
    raw = _cell_values(data)
    result = []
    for item in raw:
        c = _dict(item)
        p = Polygon(c['polygon'], c.get('holes', []))
        if not p.is_valid or p.is_empty or c.get('height', 0) <= 0:
            raise ValueError('Invalid analytical cell for section probing: ' + str(c.get('id')))
        result.append(dict(id=c['id'], polygon=p, base=float(c.get('elevation', 0)), top=float(c.get('elevation', 0) + c['height'])))
    return result


def _cell_section(cell, axis, position):
    p, base, top = cell['polygon'], cell['base'], cell['top']
    if axis == 2:
        return p if base < position < top else Polygon()
    xmin, ymin, xmax, ymax = p.bounds
    cut = LineString([(position, ymin - 1), (position, ymax + 1)]) if axis == 0 else LineString([(xmin - 1, position), (xmax + 1, position)])
    lines = p.intersection(cut)
    def rectangles(g):
        if g.geom_type == 'LineString' and not g.is_empty:
            values = [q[1 - axis] for q in g.coords]
            return [box(min(values), base, max(values), top)] if max(values) > min(values) else []
        return [r for q in getattr(g, 'geoms', ()) for r in rectangles(q)]
    return unary_union(rectangles(lines))


def _material(solids, axis, position, *, opaque=False, snapped=True):
    return unary_union([s.section(axis, position, snapped=snapped) for s in solids
                        if (not opaque or s.kind in OPAQUE_KINDS) and s.lo[axis] < position < s.hi[axis]])


def _joint_checks(solids, joints, precision, area_limit):
    """Explicit source-reviewed required patches, independent of exterior flood.

    Each joint: id, axis, positions_m, required_profile={points,holes}; optional
    allowed_openings=[{points,holes}], part_ids. Profiles use the other two XYZ
    axes in increasing index order. A known open passage is subtracted, never
    manufactured into a required opaque wall.
    """
    checks, issues = [], []
    for joint in joints:
        axis = _axis(joint['axis'])
        profile = joint['required_profile']
        required = Polygon(profile['points'], profile.get('holes', []))
        opened = unary_union([Polygon(o['points'], o.get('holes', [])) for o in joint.get('allowed_openings', [])])
        if not required.is_valid or not opened.is_valid:
            raise ValueError('Invalid required joint profile: ' + str(joint.get('id')))
        required = set_precision(required.difference(opened), precision)
        selected = [s for s in solids if not joint.get('part_ids') or s.id in joint['part_ids']]
        for position in joint['positions_m']:
            position = float(position)
            cover = _material(selected, axis, position, opaque=True)
            missing = required.difference(cover)
            regions = [dict(area_m2=float(p.area), bounds=list(p.bounds)) for p in _polygons(missing) if p.area > area_limit]
            check = dict(joint_id=joint['id'], axis='xyz'[axis], position_m=position,
                         required_area_m2=float(required.area), missing_area_m2=float(missing.area), regions=regions,
                         passed=not regions)
            checks.append(check)
            if regions:
                issues.append(dict(code='physical_required_joint_gap', element_id=joint['id'], axis='xyz'[axis],
                                   position_m=position, missing_area_m2=float(missing.area),
                                   message='Saved opaque triangles do not cover the explicit required joint patch.'))
    return checks, issues


def _micro_face_gaps(solids, precision):
    """Report exact-box face separations below 10 micrometres separately from snapped floods.

    These are local opposing-face gaps, not a claim that they form an external
    air path. Non-box/oblique seams are explicitly outside this diagnostic.
    """
    boxes = [s for s in solids if s.is_box]
    gaps = []
    limit = max(1e-5, precision)
    for i, a in enumerate(boxes):
        if not i:
            continue
        previous = boxes[:i]
        lo = np.array([b.lo for b in previous]); hi = np.array([b.hi for b in previous])
        sep = np.maximum(a.lo - hi, lo - a.hi)
        candidates = np.where((sep > 0).sum(axis=1) == 1)[0]
        for j in candidates:
            b = previous[j]
            axis = int(np.argmax(sep[j]))
            width = float(sep[j, axis])
            uv = [k for k in range(3) if k != axis]
            overlap_lo = np.maximum(a.lo, b.lo); overlap_hi = np.minimum(a.hi, b.hi)
            if width > limit or np.any(overlap_hi[uv] <= overlap_lo[uv]):
                continue
            gap_plane = float((max(a.lo[axis], b.lo[axis]) + min(a.hi[axis], b.hi[axis])) / 2)
            patch = box(overlap_lo[uv[0]], overlap_lo[uv[1]], overlap_hi[uv[0]], overlap_hi[uv[1]])
            void = patch.difference(_material(solids, axis, gap_plane, snapped=False))
            if void.area > 1e-12:
                gaps.append(dict(part_ids=[a.id, b.id], axis='xyz'[axis], position_m=gap_plane,
                                 separation_m=width, positive_void_area_m2=float(void.area),
                                 may_be_collapsed_by_snap=width <= precision,
                                 meaning='Local geometric face separation; not an exterior leak verdict.'))
    return gaps


def assess(doc, *, axes=('x', 'y', 'z'), snap_precision_m=SNAP_PRECISION_M,
           expected_joints=None, report_micro_gaps=True):
    """Return cached diagnostics keyed by actual vertices/faces AND cell geometry.

    Default flood samples every noncollapsed vertex-event interval on XYZ.
    Custom axes explicitly reduce coverage. Optional expected_joints are
    source-reviewed requirements, not inferred from part IDs or metadata.
    """
    if not math.isfinite(snap_precision_m) or not 0 < snap_precision_m <= MAX_SNAP_PRECISION_M:
        raise ValueError('Snap precision must be positive and at most 10 micrometres; no centimetre gap buffering is allowed.')
    axes = tuple(dict.fromkeys(_axis(a) for a in axes))
    if not axes:
        raise ValueError('At least one section axis is required.')
    if hasattr(doc, 'model_dump'):
        data = doc.model_dump(mode='json', include={'building', 'reconstruction', 'rooms', 'thermal_zones', 'zoning'})
    else:
        data = doc
    if (data.get('reconstruction') or {}).get('method') != 'document-building':
        return dict(applicable=False, passed=None, version=VERSION, scope='Only saved document-building meshes are assessed.',
                    tolerances=dict(snap_precision_m=snap_precision_m), issues=[], checks=[], summary={})
    parts = [{k: p.get(k) for k in ('id', 'kind', 'vertices', 'faces')} for p in (data.get('building') or {}).get('parts', [])
             if p.get('kind') in MATERIAL_KINDS and not (p.get('details') or {}).get('visual_only')]
    cell_values = _cell_values(data)
    payload = dict(parts=parts, cells=[_dict(c) for c in cell_values], axes=axes, precision=snap_precision_m,
                   joints=expected_joints or [], micro=report_micro_gaps)
    key = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return copy.deepcopy(_cache[key])
    result = _assess(data, parts, axes, snap_precision_m, expected_joints or [], report_micro_gaps)
    result['geometry_cache_key'] = key
    with _cache_lock:
        _cache[key] = result
        _cache.move_to_end(key)
        while len(_cache) > 8:
            _cache.popitem(last=False)
    return copy.deepcopy(result)


def _assess(data, parts, axes, precision, joints, report_micro_gaps):
    area_limit = max(1e-10, precision * precision * 10)
    issues, checks = [], []
    result = dict(applicable=True, passed=False, version=VERSION,
                  scope='Exterior-air connectivity in stated axis-plane samples of saved triangles at stated snap precision. '
                        'Not a full 3D path proof, source 1:1 certification or physical airtightness measurement. '
                        'Optional required interior joints are checked separately; source open passages are never filled.',
                  tolerances=dict(snap_precision_m=precision, maximum_coordinate_snap_displacement_m=precision / 2,
                                  positive_area_reporting_m2=area_limit, positive_material_buffer_m=0.0),
                  issues=issues, checks=checks, joint_checks=[], micro_face_gaps=[], summary={})
    try:
        solids = [_Solid(p, precision) for p in parts]
        cells = _cells(data)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        issues.append(dict(code='physical_sealing_input_invalid', element_id=None, message=str(exc)))
        return result
    if not solids or not cells:
        issues.append(dict(code='physical_sealing_input_missing', element_id=None, message='Saved triangles and analytical probe cells are both required.'))
        return result
    coverage = []
    cell_lo = np.array([[c['polygon'].bounds[0], c['polygon'].bounds[1], c['base']] for c in cells]).min(axis=0)
    cell_hi = np.array([[c['polygon'].bounds[2], c['polygon'].bounds[3], c['top']] for c in cells]).max(axis=0)
    for axis in axes:
        raw_events = [float(v) for s in solids for v in s.events[axis]]
        if axis == 2:
            raw_events += [v for c in cells for v in (c['base'], c['top'])]
        else:
            raw_events += [float(v[axis]) for c in cells for ring in [c['polygon'].exterior, *c['polygon'].interiors] for v in ring.coords]
        events = sorted(set(float(v) for v in _snap_coordinates(raw_events, precision)))
        uv = [a for a in range(3) if a != axis]
        bounds_lo = np.minimum(np.array([s.lo for s in solids]).min(axis=0), cell_lo)
        bounds_hi = np.maximum(np.array([s.hi for s in solids]).max(axis=0), cell_hi)
        margin = max(1.0, float((bounds_hi - bounds_lo).max()) * .1)
        frame = box(bounds_lo[uv[0]] - margin, bounds_lo[uv[1]] - margin,
                    bounds_hi[uv[0]] + margin, bounds_hi[uv[1]] + margin)
        sampled = 0
        for low, high in zip(events, events[1:]):
            if high - low < precision * .999:
                continue
            position = (low + high) / 2
            # A midpoint between rounded events can coincide exactly with a
            # raw unsnapped mesh vertex. Use an interior irrational fraction
            # instead, preserving the same declared sampled event interval.
            if any(abs(position - v) < precision * 1e-5 for v in raw_events):
                position = low + (high - low) * .3819660112501051
            targets = []
            for cell in cells:
                target = _cell_section(cell, axis, position)
                if target.is_empty:
                    continue
                width = min(target.bounds[2] - target.bounds[0], target.bounds[3] - target.bounds[1])
                # A probe core only avoids counting gross wall footprints as
                # cell air; this erodes targets, never expands material.
                inset = min(.05, width * .1)
                core = target.buffer(-inset)
                if not core.is_empty:
                    targets.append((cell['id'], core))
            if not targets:
                continue
            material = _material(solids, axis, position)
            air = frame.difference(material)
            external = unary_union([p for p in _polygons(air) if p.boundary.intersects(frame.boundary)])
            leaking = []
            for cell_id, core in targets:
                area = float(core.intersection(external).area)
                if area > area_limit:
                    leaking.append(dict(cell_id=cell_id, connected_core_area_m2=area))
                    issues.append(dict(code='physical_geometric_leak', element_id=cell_id, axis='xyz'[axis],
                                       position_m=float(position), connected_core_area_m2=area,
                                       message='Exterior air reaches the analytical cell probe core in this saved-mesh section.'))
            checks.append(dict(axis='xyz'[axis], position_m=float(position), event_interval_m=[low, high],
                               active_cells=[id for id, core in targets], material_area_m2=float(material.area), leaking_cells=leaking))
            sampled += 1
        coverage.append(dict(axis='xyz'[axis], event_count=len(events), sampled_intervals=sampled,
                             raw_unique_event_count=len(set(raw_events)), collapsed_event_count=len(set(raw_events)) - len(events)))
    joint_checks, joint_issues = _joint_checks(solids, joints, precision, area_limit)
    result['joint_checks'] = joint_checks
    issues.extend(joint_issues)
    for solid in solids:
        if solid.open_edges or solid.nonmanifold_edges:
            issues.append(dict(code='physical_sealing_mesh_open', element_id=solid.id,
                               boundary_edges=solid.open_edges, nonmanifold_edges=solid.nonmanifold_edges,
                               message='Actual saved triangle edges do not form a closed manifold solid.'))
    failures = [dict(part_id=s.id, axis='xyz'[a], position_m=p) for s in solids for a, p in s.failed_sections]
    if failures:
        issues.append(dict(code='physical_sealing_section_unresolved', element_id=None, sections=failures,
                           message='Some triangle section chains could not form material polygons; this check cannot certify them.'))
    if report_micro_gaps:
        result['micro_face_gaps'] = _micro_face_gaps(solids, precision)
    flood_passed = not any(i['code'] in {'physical_geometric_leak', 'physical_sealing_section_unresolved', 'physical_sealing_mesh_open'} for i in issues)
    result['subgrid_section_diagnostics'] = [dict(part_id=s.id, **item) for s in solids for item in s.collapsed_sections]
    result['summary'] = dict(parts=len(solids), proved_rectangular_prisms=sum(s.is_box for s in solids), cells=len(cells),
                             axes=['xyz'[a] for a in axes], cell_scope='original document rooms; derived thermal zones are not physical probe cells', coverage=coverage, section_count=len(checks),
                             exterior_flood_passed=flood_passed, required_joints_passed=not joint_issues,
                             required_joints_supplied=len(joints), subgrid_empty_sections=len(result['subgrid_section_diagnostics']), micro_face_gap_count=len(result['micro_face_gaps']),
                             micro_gap_scope='Proved orthogonal eight-corner solids only; local separations below 10 micrometres are reported independently.',
                             omitted_subgrid_events_are_not_proved_sealed=True,
                             all_possible_3d_air_paths_proved=False, can_claim_physical_airtightness=False)
    result['passed'] = not issues and bool(checks)
    return result
