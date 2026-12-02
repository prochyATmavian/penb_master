"""Read-only geometric diagnosis of exactly three source-linked 2D proposals.

No model/API calls, coordinate averaging, majority voting, or project writes.
Boundary distances are sampled diagnostics, not a certified CAD equivalence test.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate(proposal):
    for key in ('agent_id', 'run_id', 'scope_id', 'coordinate_system'):
        if not isinstance(proposal.get(key), str) or not proposal[key].strip():
            raise ValueError('Missing ' + key)
    sha = proposal.get('source_sha256', '')
    if not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha):
        raise ValueError('Invalid source_sha256')
    if type(proposal.get('page')) is not int or proposal['page'] < 1:
        raise ValueError('Invalid page')
    if not isinstance(proposal.get('elements'), list) or not isinstance(proposal.get('gaps'), list):
        raise ValueError('elements and gaps must be lists')
    ids = set()
    for e in proposal['elements']:
        if not isinstance(e.get('id'), str) or not e['id'] or e['id'] in ids:
            raise ValueError('Missing or duplicate element id')
        ids.add(e['id'])
        if not isinstance(e.get('kind'), str) or not e['kind']:
            raise ValueError('Missing kind')
        pts = e.get('points')
        if not isinstance(pts, list) or not 2 <= len(pts) <= 2000:
            raise ValueError('Invalid points')
        for p in pts:
            if not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in p):
                raise ValueError('Non-finite or invalid coordinate')
        if len({tuple(p) for p in pts}) < 2:
            raise ValueError('Degenerate geometry')
        if not isinstance(e.get('source_path_ids', []), list):
            raise ValueError('Invalid source_path_ids')
        holes=e.get('holes',[])
        if not isinstance(holes,list):
            raise ValueError('Invalid polygon holes')
        for ring in holes:
            if not isinstance(ring,list) or len(ring)<3 or any(not isinstance(p,list) or len(p)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in p) for p in ring):
                raise ValueError('Invalid polygon hole coordinates')


def segments(points):
    pairs = list(zip(points, points[1:]))
    if len(points) > 2 and points[-1] != points[0]:
        pairs.append((points[-1], points[0]))
    return pairs


def point_segment_distance(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = dx*dx + dy*dy
    t = max(0, min(1, ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/length)) if length else 0
    return math.hypot(p[0]-a[0]-t*dx, p[1]-a[1]-t*dy)


def boundary_distance(left, right):
    def directed(a, b):
        target = segments(b)
        samples = [(p[0]+(q[0]-p[0])*t/8, p[1]+(q[1]-p[1])*t/8)
                   for p, q in segments(a) for t in range(9)]
        return max(min(point_segment_distance(p, s, e) for s, e in target) for p in samples)
    return max(directed(left, right), directed(right, left))


def bbox(points):
    return [min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points)]


def coverage_audit(proposals, tolerance, source_inventory):
    """Compare declared coverage to an independently generated source inventory."""
    problems = []
    if not isinstance(source_inventory, dict):
        return {'complete': False, 'problems': ['Missing source inventory for entire-perimeter review']}
    for key in ('source_sha256', 'page', 'coordinate_system'):
        if source_inventory.get(key) != proposals[0][key]:
            raise ValueError('Different source inventory frame: ' + key)
    boundaries = source_inventory.get('boundaries', [])
    candidates = source_inventory.get('candidates', [])
    if not boundaries or not candidates:
        return {'complete': False, 'problems': ['Source inventory has no boundaries or candidates; absence is not established']}
    boundary_map = {b['side']: b for b in boundaries}
    if len(boundary_map) != len(boundaries):
        raise ValueError('Duplicate source inventory boundary')
    for proposal in proposals:
        agent = proposal['agent_id']
        coverage = proposal.get('coverage_by_side', [])
        if not isinstance(coverage, list):
            problems.append(f'{agent}: invalid coverage_by_side'); continue
        by_side = {c.get('side'): c for c in coverage if isinstance(c, dict)}
        if len(by_side) != len(coverage):
            problems.append(f'{agent}: duplicate/invalid coverage entries')
        windows = {e['id']: e for e in proposal['elements'] if e['kind'] == 'window'}
        for side, boundary in boundary_map.items():
            c = by_side.get(side)
            if not c or c.get('status') != 'complete':
                problems.append(f'{agent}: boundary {side} not completely reviewed'); continue
            pts = c.get('boundary')
            if not isinstance(pts, list) or len(pts) != 2 or any(not isinstance(p, list) or len(p) != 2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in p) for p in pts):
                problems.append(f'{agent}: boundary {side} has invalid endpoints'); continue
            if boundary_distance(pts, boundary['points']) > tolerance:
                problems.append(f'{agent}: boundary {side} was cropped or changed')
            expected = {eid for eid,e in windows.items() if e.get('side') == side}
            listed = c.get('element_ids', [])
            if not isinstance(listed, list) or len(set(listed)) != len(listed) or set(listed) != expected:
                problems.append(f'{agent}: boundary {side} window inventory differs')
            if not c.get('source_path_ids') or c.get('unresolved_candidates'):
                problems.append(f'{agent}: boundary {side} has missing source evidence or unresolved candidates')
        for e in windows.values():
            if e.get('side') not in boundary_map:
                problems.append(f'{agent}: window {e["id"]} has no valid perimeter side')
        for candidate in candidates:
            supporting = [e for e in proposal['elements'] if e.get('side') == candidate['side'] and
                          set(e.get('source_path_ids', [])) & set(candidate['source_path_ids']) and
                          boundary_distance(e['points'], candidate['points']) <= tolerance]
            if not supporting:
                problems.append(f'{agent}: source candidate {candidate["id"]} omitted or geometrically changed')
    return {'complete': not problems, 'problems': problems, 'boundaries': list(boundary_map),
            'source_candidate_count': len(candidates), 'inventory_content_sha256': digest(source_inventory),
            'limitation': 'Checks completeness against supplied candidates, not that the candidate generator found every real element.'}


def compare(proposals, tolerance, require_perimeter=False, source_inventory=None):
    if len(proposals) != 3:
        raise ValueError('Exactly three proposals required')
    if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('Positive finite tolerance required in declared source units')
    for p in proposals:
        validate(p)
    for key in ('source_sha256', 'page', 'scope_id', 'coordinate_system'):
        if len({p[key] for p in proposals}) != 1:
            raise ValueError('Different source/frame/scope: ' + key)
    for key in ('agent_id', 'run_id'):
        if len({p[key] for p in proposals}) != 3:
            raise ValueError('Three distinct ' + key + ' values required')
    entries = [(p['agent_id'], e) for p in proposals for e in p['elements']]
    graph = [set() for _ in entries]
    distances = {}
    for i, (ai, left) in enumerate(entries):
        for j in range(i+1, len(entries)):
            aj, right = entries[j]
            if ai == aj or left['kind'] != right['kind']:
                continue
            # Per-element boundary comparison cannot certify polygon interiors.
            # Holed wall material must be checked by the material-union mode.
            if left.get('holes') or right.get('holes'):
                continue
            if max(abs(a-b) for a, b in zip(bbox(left['points']), bbox(right['points']))) > tolerance:
                continue
            distance = boundary_distance(left['points'], right['points'])
            if distance <= tolerance:
                graph[i].add(j); graph[j].add(i); distances[i, j] = distance
    components = []
    remaining = set(range(len(entries)))
    while remaining:
        todo = [min(remaining)]; component = set()
        while todo:
            i = todo.pop()
            if i in component:
                continue
            component.add(i); todo.extend(graph[i]-component)
        remaining -= component
        members = sorted(component)
        agents = [entries[i][0] for i in members]
        clique = len(members) == 3 and len(set(agents)) == 3 and all(len(graph[i] & component) == 2 for i in members)
        traced = all(entries[i][1].get('basis') == 'source_geometry' and entries[i][1].get('source_path_ids') for i in members)
        components.append({
            'kind': entries[members[0]][1]['kind'],
            'geometric_agreement': bool(clique), 'source_paths_declared': bool(traced),
            'status': 'agreed_geometry_needs_source_review' if clique and traced else 'disputed_or_untraced',
            'members': [{'agent_id': entries[i][0], 'element': entries[i][1]} for i in members],
            'pair_distances': [{'agents': [entries[i][0], entries[j][0]], 'distance': distances[i, j]}
                               for i in members for j in members if (i, j) in distances],
        })
    agreed = sum(c['status'] == 'agreed_geometry_needs_source_review' for c in components)
    coverage = coverage_audit(proposals, tolerance, source_inventory) if require_perimeter else {'required': False, 'complete': None}
    return {
        'schema': 'rebuild-three-drawing-proposals/v1',
        'status': 'ready_for_source_review' if components and agreed == len(components) and not any(p['gaps'] for p in proposals) and (not require_perimeter or coverage['complete']) else 'needs_review',
        'scope_id': proposals[0]['scope_id'], 'source_sha256': proposals[0]['source_sha256'],
        'page': proposals[0]['page'], 'coordinate_system': proposals[0]['coordinate_system'],
        'tolerance_source_units': tolerance, 'agreed_groups': agreed, 'groups': components,
        'gaps_by_agent': {p['agent_id']: p['gaps'] for p in proposals},
        'coverage_audit': coverage,
        'proposals': [{'agent_id': p['agent_id'], 'run_id': p['run_id'], 'content_sha256': digest(p), 'element_count': len(p['elements'])} for p in proposals],
        'independence_verified': False, 'consensus_verified': False,
        'limitations': ['Source path IDs and independent execution are declarations requiring actual source/tool-trace review.',
                       'Boundary distance samples eight subdivisions per straight segment; no proof of exact CAD equivalence.',
                       'Host walls, topology, heights, all omitted source elements and ground truth need separate checks.',
                       'No geometry is averaged, no majority winner is selected, and nothing is applied.'],
    }


def compare_material_unions(proposals,tolerance):
    """Compare physical wall area/holes, independent of segment subdivision."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    if len(proposals)!=3 or type(tolerance) not in (int,float) or not math.isfinite(tolerance) or tolerance<=0:
        raise ValueError('Three proposals and a positive finite source-unit tolerance required')
    for p in proposals:validate(p)
    for key in ('source_sha256','page','scope_id','coordinate_system'):
        if len({p[key] for p in proposals})!=1:raise ValueError('Different source/frame/scope: '+key)
    for key in ('agent_id','run_id'):
        if len({p[key] for p in proposals})!=3:raise ValueError('Three distinct '+key+' values required')
    geometries=[];summaries=[]
    for p in proposals:
        entries=[e for e in p['elements'] if e['kind']=='partition']
        if not entries:raise ValueError('No partition material polygons in proposal')
        polygons=[Polygon(e['points'],e.get('holes',[])) for e in entries]
        if any(not g.is_valid or g.area<=0 for g in polygons):raise ValueError('Invalid source material polygon; do not silently repair geometry')
        union=unary_union(polygons);geometries.append(union)
        components=list(union.geoms) if hasattr(union,'geoms') else [union]
        summaries.append(dict(agent_id=p['agent_id'],run_id=p['run_id'],content_sha256=digest(p),
                              elements=len(entries),material_area_source_units2=union.area,
                              components=len(components),holes=sum(len(g.interiors) for g in components),
                              source_paths_declared=all(e.get('basis')=='source_geometry' and e.get('source_path_ids') for e in entries)))
    pairs=[]
    for i in range(3):
        for j in range(i+1,3):
            area=geometries[i].symmetric_difference(geometries[j]).area
            distance=geometries[i].boundary.hausdorff_distance(geometries[j].boundary)
            pairs.append(dict(agents=[proposals[i]['agent_id'],proposals[j]['agent_id']],symmetric_difference_source_units2=area,
                              boundary_hausdorff_source_units=distance,agreed=area<=tolerance*tolerance and distance<=tolerance))
    agreement=all(p['agreed'] for p in pairs) and all(s['source_paths_declared'] for s in summaries)
    return dict(schema='rebuild-three-wall-material-unions/v1',scope_id=proposals[0]['scope_id'],
                source_sha256=proposals[0]['source_sha256'],page=proposals[0]['page'],coordinate_system=proposals[0]['coordinate_system'],
                status='ready_for_source_review' if agreement else 'needs_review',geometric_agreement=agreement,
                tolerance_source_units=tolerance,area_tolerance_source_units2=tolerance*tolerance,
                proposals=summaries,pairs=pairs,gaps_by_agent={p['agent_id']:p['gaps'] for p in proposals},
                independence_verified=False,consensus_verified=False,
                limitations=['Union comparison preserves interior holes and ignores arbitrary segment counts.',
                             'Equal material polygons do not verify semantic classification or completeness against the original drawing.',
                             'Opening types, native face directions, thickness transfer and vertical dimensions require separate checks.'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', nargs=3, type=Path, required=True)
    parser.add_argument('--tolerance', type=float, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--require-perimeter', action='store_true', help='Require all source-inventory boundaries and candidates; matching counts alone cannot pass.')
    parser.add_argument('--source-inventory', type=Path)
    parser.add_argument('--material-union',action='store_true',help='Compare partition material area and holes using Shapely in the RE:BUILD workspace runtime.')
    args = parser.parse_args()
    raw = [p.read_bytes() for p in args.inputs]
    inventory_raw = args.source_inventory.read_bytes() if args.source_inventory else None
    if args.material_union and (args.require_perimeter or inventory_raw is not None):
        raise ValueError('Material-union and window-perimeter modes must be separate source reviews')
    result = compare_material_unions([json.loads(data) for data in raw],args.tolerance) if args.material_union else compare(
        [json.loads(data) for data in raw], args.tolerance, args.require_perimeter,
        json.loads(inventory_raw) if inventory_raw is not None else None)
    if inventory_raw is not None:
        result['source_inventory_file'] = {'path': str(args.source_inventory.resolve()), 'sha256': hashlib.sha256(inventory_raw).hexdigest()}
        if args.source_inventory.read_bytes() != inventory_raw:
            raise ValueError('Source inventory changed during comparison')
    result['input_files'] = [{'path': str(p.resolve()), 'sha256': hashlib.sha256(data).hexdigest()} for p, data in zip(args.inputs, raw)]
    result['tool_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if any(p.read_bytes() != data for p, data in zip(args.inputs, raw)):
        raise ValueError('Input changed during comparison')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print(json.dumps({'status': result['status'], 'agreed_groups': result.get('agreed_groups'),
                      'geometric_agreement':result.get('geometric_agreement'), 'output': str(args.output.resolve())}))


if __name__ == '__main__':
    main()
