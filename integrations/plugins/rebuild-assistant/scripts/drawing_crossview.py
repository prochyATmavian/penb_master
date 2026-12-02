"""Source measurements and conservative cross-view diagnostics; no AI or model writes.

PDF path IDs are zero-based indices from the same PyMuPDF get_drawings() call.
An association still requires human/agent review of source marks and semantics.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Expected finite number')
    return float(value)


def positive(value):
    value = finite(value)
    if value <= 0:
        raise ValueError('Expected positive number')
    return value


def point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError('Expected 2D point')
    return [finite(v) for v in value]


def scale_from_dimension(points, length_m):
    a, b = [point(p) for p in points]
    distance = positive(math.dist(a, b))
    return positive(length_m) / distance


def calibrate_from_known_span(points, length_m, *, source_ref, span_kind,
                              same_physical_span=False, orthographic=True,
                              isotropic=True, check_points=None,
                              check_length_m=None, tolerance_m=.005):
    """Record a fallback ruler from an identified span in the TARGET view.

    A plan width can calibrate an elevation only when the selected target
    segment represents that same physical width. A cut wall depth, clipped
    frame, perspective or stretched image is not such a ruler. The caller
    reviews these semantics; this function never infers an opening match.
    Units may be original PDF points or unmodified isotropic raster pixels.
    Own printed scale and explicit dimensions retain priority in
    resolve_measurement; this result alone does not select the fallback.
    """
    if not source_ref or not span_kind:
        raise ValueError('Calibration needs a source reference and physical span kind')
    if not orthographic or not isotropic:
        raise ValueError('Known-span calibration requires an orthographic isotropic view')
    if not same_physical_span:
        raise ValueError('The target ruler must represent the same physical span')
    scale = scale_from_dimension(points, length_m)
    if (check_points is None) != (check_length_m is None):
        raise ValueError('Independent check needs both points and length')
    check = None
    if check_points is not None:
        a, b = [point(p) for p in check_points]
        if {tuple(p) for p in map(point, points)} == {tuple(a), tuple(b)}:
            raise ValueError('Calibration ruler is not an independent check')
        measured = math.dist(a, b)*scale
        error = abs(measured-positive(check_length_m))
        check = dict(value_m=measured, expected_m=check_length_m,
                     error_m=error, passed=error <= positive(tolerance_m))
    return dict(scale_m_per_unit=scale, ruler_points=[point(p) for p in points],
                known_length_m=positive(length_m), source_ref=source_ref,
                span_kind=span_kind, independent_check=check,
                status=('conflict' if check and not check['passed'] else
                        'checked_calibration' if check else 'unchecked_calibration'),
                semantic_association_verified=False,
                use='fallback_only_when_no_applicable_dimension_or_own_scale')


def resolve_measurement(points, *, dimension_m=None, level_pair_m=None,
                        printed_scale=None, fallback_scale_m_per_pt=None,
                        orthographic=True, tolerance_m=.005):
    """Choose evidence priority for ONE already identified physical boundary.

    PDF points are physical 1/72 inch units. A printed scale applies only to
    its own orthographic view, never to a perspective or a resized raster.
    Selection does not establish element identity, state or boundary semantics.
    Equal-priority explicit contradictions remain unresolved; lower-priority
    alternatives are retained for inspection, never averaged into the result.
    """
    a, b = [point(p) for p in points]
    distance = positive(math.dist(a, b))
    tolerance_m = positive(tolerance_m)
    candidates = []
    if dimension_m is not None:
        candidates.append(dict(method='explicit_dimension', value_m=positive(dimension_m), priority=0))
    if level_pair_m is not None:
        if len(level_pair_m) != 2:
            raise ValueError('Two explicit levels required')
        value = positive(abs(finite(level_pair_m[1])-finite(level_pair_m[0])))
        candidates.append(dict(method='explicit_levels', value_m=value, priority=0))
    if printed_scale is not None:
        denominator = positive(printed_scale)
        if not orthographic:
            raise ValueError('Printed scale requires an orthographic view')
        candidates.append(dict(method='printed_scale', value_m=distance*denominator*.0254/72,
                               scale_m_per_pt=denominator*.0254/72, priority=1))
    if fallback_scale_m_per_pt is not None:
        scale = positive(fallback_scale_m_per_pt)
        if not orthographic:
            raise ValueError('Derived calibration requires an orthographic view')
        candidates.append(dict(method='derived_calibration_fallback', value_m=distance*scale,
                               scale_m_per_pt=scale, priority=2))
    if not candidates:
        return dict(status='missing', value_m=None, method=None, candidates=[], conflicts=[],
                    semantic_association_verified=False)
    tier = min(c['priority'] for c in candidates)
    preferred = [c for c in candidates if c['priority'] == tier]
    conflicts = [dict(first=x['method'], second=y['method'], difference_m=abs(x['value_m']-y['value_m']))
                 for i,x in enumerate(candidates) for y in candidates[i+1:]
                 if abs(x['value_m']-y['value_m']) > tolerance_m]
    if any(abs(x['value_m']-y['value_m']) > tolerance_m for x in preferred for y in preferred):
        return dict(status='conflict', value_m=None, method=None, candidates=candidates,
                    conflicts=conflicts, semantic_association_verified=False)
    chosen = preferred[0]
    return dict(status='selected_requires_source_review', value_m=chosen['value_m'],
                method=chosen['method'], candidates=candidates, conflicts=conflicts,
                semantic_association_verified=False)


def station(points, origin, direction):
    """Signed orthographic station; no perspective registration."""
    o, d = point(origin), point(direction)
    norm = positive(math.hypot(*d))
    return [sum((q[i]-o[i])*d[i]/norm for i in range(2)) for q in map(point, points)]


def register_axis(anchors, tolerance):
    """Fit target=a*source+b, allowing mirrored view; do not infer correspondence.

    Anchors are selected corresponding source stations and target stations.
    At least three allow a residual check; two produce an unchecked transform.
    A consistent fit is still not proof of a correct building/state association.
    """
    tolerance = positive(tolerance)
    if len(anchors) < 2:
        raise ValueError('At least two independent anchors required')
    pairs = [point(p) for p in anchors]
    x, y = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = sum(x)/len(x), sum(y)/len(y)
    denominator = positive(sum((v-mx)**2 for v in x))
    a = sum((u-mx)*(v-my) for u, v in pairs)/denominator
    if abs(a) < 1e-12:
        raise ValueError('Degenerate registration')
    b = my-a*mx
    residuals = [abs(a*u+b-v) for u, v in pairs]
    return dict(slope=a, offset=b, mirrored=a < 0, residuals=residuals,
                max_residual=max(residuals), anchor_count=len(pairs),
                status=('inconsistent' if max(residuals) > tolerance else
                        'checked_geometry' if len(pairs) >= 3 else 'two_anchor_unchecked'),
                semantic_association_verified=False)


def check_view_axis(view_direction_pdf, source_axis_pdf, registration):
    """Check axis sign against the documented viewing arrow, with Z upward.

    Original floor-plan coordinates use x right/y down. For view (dx,dy),
    screen-right is (-dy,dx). Symmetric/repeated anchors can fit both mirror
    hypotheses perfectly; residual alone does not resolve viewing direction.
    """
    v, a = point(view_direction_pdf), point(source_axis_pdf)
    nv, na = positive(math.hypot(*v)), positive(math.hypot(*a))
    right = [-v[1]/nv, v[0]/nv]
    component = sum(right[i]*a[i]/na for i in range(2))
    if abs(component) < 1e-8:
        raise ValueError('Source axis points into view depth, not view width')
    slope = finite(registration['slope'])
    if abs(slope) < 1e-12:
        raise ValueError('Degenerate registration')
    expected_sign = 1 if component > 0 else -1
    consistent = (1 if slope > 0 else -1) == expected_sign
    return dict(view_right_pdf=right, expected_slope_sign=expected_sign,
                observed_slope=slope, orientation_consistent=consistent,
                status='orientation_consistent' if consistent else 'contradicts_view_arrow',
                semantic_association_verified=False)


def pdf_measure(pdf_path, page, path_ids, scale_m_per_pt=None):
    """Measure selected ORIGINAL paths; union bbox is not automatically aperture size."""
    import fitz
    path = Path(pdf_path)
    if type(page) is not int or page < 1:
        raise ValueError('Page must be 1-based')
    if not path_ids or len(set(path_ids)) != len(path_ids):
        raise ValueError('Distinct source path IDs required')
    with fitz.open(path) as doc:
        p = doc[page-1]
        drawings = p.get_drawings()
        if any(type(i) is not int or not 0 <= i < len(drawings) for i in path_ids):
            raise ValueError('Invalid source path ID')
        rows = [dict(path_id=i, seqno=drawings[i].get('seqno'),
                     layer=drawings[i].get('layer'), bbox=list(drawings[i]['rect'])) for i in path_ids]
        bbox = [min(r['bbox'][0] for r in rows), min(r['bbox'][1] for r in rows),
                max(r['bbox'][2] for r in rows), max(r['bbox'][3] for r in rows)]
        result = dict(source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      page=page, page_rect=list(p.rect), rotation=p.rotation,
                      coordinate_system='original_pdf_points_top_left', paths=rows, bbox=bbox,
                      width_pt=bbox[2]-bbox[0], height_pt=bbox[3]-bbox[1],
                      meaning='selected_path_union_bbox; semantic boundary must be reviewed')
        if scale_m_per_pt is not None:
            scale = positive(scale_m_per_pt)
            result.update(scale_m_per_pt=scale, width_m=result['width_pt']*scale,
                          height_m=result['height_pt']*scale)
        return result


def pdf_check_vertical_edges(pdf_path, page, bbox, path_ids, tolerance_pt=.025):
    """Require actual selected vector edges at both ends of a claimed PDF span.

    A bbox assembled from global coordinates can match a height elsewhere but
    have no source edges at this X. This check does not classify an opening or
    prove visibility: occluding geometry and frame semantics still need review.
    """
    import fitz
    provenance=pdf_measure(pdf_path,page,path_ids)
    x0,y0,x1,y1=map(finite,bbox);tol=positive(tolerance_pt)
    if x1<x0 or y1<=y0:raise ValueError('Positive vertical source span required')
    with fitz.open(pdf_path) as doc:
        paths=doc[page-1].get_drawings();hits=[]
        for y in [y0,y1]:
            found=[]
            for pid in path_ids:
                segments=[]
                for item in paths[pid]['items']:
                    if item[0]=='l':segments.append((item[1],item[2]))
                    elif item[0] in ('re','qu'):
                        shape=item[1]
                        corners=([shape.tl,shape.tr,shape.br,shape.bl] if item[0]=='re'
                                 else [shape.ul,shape.ur,shape.lr,shape.ll])
                        segments.extend(zip(corners,corners[1:]+corners[:1]))
                    elif item[0]=='c':segments.append((item[1],item[-1]))
                for a,b in segments:
                    endpoint=any(abs(p[1]-y)<=tol and x0-tol<=p[0]<=x1+tol for p in [a,b])
                    horizontal=(abs(a[1]-y)<=tol and abs(b[1]-y)<=tol
                                and max(a[0],b[0])>=x0-tol and min(a[0],b[0])<=x1+tol)
                    if endpoint or horizontal:found.append(pid)
            hits.append(sorted(set(found)))
    return dict(source_sha256=provenance['source_sha256'],page=page,bbox=[x0,y0,x1,y1],
                top_path_ids=hits[0],bottom_path_ids=hits[1],
                source_edges_present=bool(hits[0] and hits[1]),semantic_association_verified=False)


def opening_candidates(observation, plan_openings, tolerance):
    """Return ALL compatible interval candidates, never force closest or set identity.

    Intervals must already be in the same registered station frame. Unknown
    floors/states/hosts, perspective images and unregistered views cannot supply
    model dimensions. Variant None means existing-state, not a wildcard.
    """
    tolerance = positive(tolerance)
    required = ('state', 'floor', 'host', 'kind')
    if any(not observation.get(k) or observation[k] == 'unknown' for k in required):
        return dict(status='missing_context', candidates=[], accepted_plan_id=None)
    if observation.get('projection') != 'orthographic' or not observation.get('registered'):
        return dict(status='unregistered_or_perspective', candidates=[], accepted_plan_id=None)
    interval = sorted(map(finite, observation['interval']))
    if len(interval) != 2 or interval[0] == interval[1]:
        raise ValueError('Nonzero interval required')
    candidates = []
    for p in plan_openings:
        if any(p.get(k) != observation[k] for k in required) or p.get('variant') != observation.get('variant'):
            continue
        q = sorted(map(finite, p['interval']))
        if len(q) != 2 or q[0] == q[1]:
            raise ValueError('Nonzero interval required')
        error = max(abs(q[i]-interval[i]) for i in range(2))
        if error <= tolerance:
            candidates.append(dict(plan_id=p['id'], max_endpoint_error=error))
    return dict(status=('no_candidate' if not candidates else 'ambiguous' if len(candidates) > 1
                        else 'single_candidate_requires_source_review'),
                candidates=candidates, accepted_plan_id=None)


def compare_claims(proposals, tolerance, required_claim_ids):
    """Union comparison with externally enumerated coverage; no majority/averaging.

    Claims have canonical ID, decision (linked/inferred/missing/conflict),
    target_ids, source_refs, optional numeric dimensions, and transfer_allowed.
    This checks declarations, not whether their evidence is true or complete.
    """
    tolerance = positive(tolerance)
    if len(proposals) != 3:
        raise ValueError('Exactly three proposals required')
    for key in ('agent_id', 'run_id'):
        if len({p[key] for p in proposals}) != 3:
            raise ValueError('Three distinct '+key+' required')
    for key in ('scope_id', 'source_sha256'):
        if len({p[key] for p in proposals}) != 1:
            raise ValueError('Different '+key)
    maps = []
    problems = []
    for p in proposals:
        m = {c['id']: c for c in p['claims']}
        if len(m) != len(p['claims']):
            raise ValueError('Duplicate canonical claim ID')
        for c in m.values():
            if c['decision'] not in ('linked', 'inferred', 'missing', 'conflict'):
                raise ValueError('Invalid claim decision')
            if c.get('transfer_allowed') and (c['decision'] != 'linked' or not c.get('source_refs')):
                problems.append(f"{p['agent_id']}: unsupported transfer {c['id']}")
            for v in c.get('dimensions', {}).values():
                if v is not None:
                    finite(v)
        maps.append(m)
    ids = sorted(set(required_claim_ids).union(*(set(m) for m in maps)))
    groups = []
    for id_ in ids:
        claims = [m.get(id_) for m in maps]
        reasons = []
        if any(c is None for c in claims):
            reasons.append('missing_in_agent_or_common_inventory')
        else:
            for key in ('decision', 'state', 'variant', 'floor', 'host', 'transfer_allowed'):
                if len({json.dumps(c.get(key), sort_keys=True) for c in claims}) != 1:
                    reasons.append('different_'+key)
            if len({tuple(sorted(c.get('target_ids', []))) for c in claims}) != 1:
                reasons.append('different_target_ids')
            dims = set().union(*(set(c.get('dimensions', {})) for c in claims))
            for k in dims:
                values = [c.get('dimensions', {}).get(k) for c in claims]
                if any(v is None for v in values):
                    if not all(v is None for v in values):
                        reasons.append('different_known_unknown_'+k)
                elif max(values)-min(values) > tolerance:
                    reasons.append('different_dimension_'+k)
        groups.append(dict(id=id_, declarations_agree=not reasons, reasons=reasons))
    return dict(status='declarations_agree_requires_source_review' if not problems and
                all(g['declarations_agree'] for g in groups) else 'needs_review', groups=groups,
                problems=problems, consensus_verified=False, independence_verified=False,
                source_truth_verified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    measure = sub.add_parser('measure')
    measure.add_argument('--pdf', required=True)
    measure.add_argument('--page', type=int, required=True)
    measure.add_argument('--paths', type=int, nargs='+', required=True)
    measure.add_argument('--scale', type=float)
    compare = sub.add_parser('compare')
    compare.add_argument('--inputs', nargs=3, required=True)
    compare.add_argument('--inventory', required=True, help='JSON array of canonical claim IDs')
    compare.add_argument('--tolerance', type=float, required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    out = Path(args.output)
    if out.exists():
        raise ValueError('Output is write-once')
    if args.command == 'measure':
        result = pdf_measure(args.pdf, args.page, args.paths, args.scale)
    else:
        result = compare_claims([json.loads(Path(p).read_text()) for p in args.inputs], args.tolerance,
                                json.loads(Path(args.inventory).read_text()))
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
