"""Measurements of an explicitly reviewed map polygon and roof region."""
from pathlib import Path

import numpy as np

from .evidence import read_json, sha256, write_json
from .geodata import inspect_snapshot


def fit_height_plane(xy, heights, threshold_m=.18, seed=19):
    """RANSAC plus robust refinement; raster agreement is not survey accuracy."""
    xy = np.asarray(xy, dtype=float)
    heights = np.asarray(heights, dtype=float)
    if xy.ndim != 2 or xy.shape[1] != 2 or len(xy) != len(heights) or len(xy) < 12:
        raise ValueError("At least 12 spatially distributed height cells required")
    if not np.all(np.isfinite(xy)) or not np.all(np.isfinite(heights)):
        raise ValueError("Nonfinite height samples")
    center = xy.mean(axis=0)
    a = np.column_stack((xy-center,np.ones(len(xy))))
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(300):
        subset = rng.choice(len(xy),3,replace=False)
        if np.linalg.matrix_rank(a[subset]) < 3:
            continue
        coeff = np.linalg.solve(a[subset],heights[subset])
        error = heights-a@coeff
        keep = abs(error) <= threshold_m
        score = (int(keep.sum()), -float(np.median(abs(error))))
        if best is None or score > best[0]:
            best = score, keep
    if best is None or best[1].sum() < 12:
        raise ValueError("No stable roof plane")
    keep = best[1]
    for _ in range(5):
        coeff = np.linalg.lstsq(a[keep],heights[keep],rcond=None)[0]
        error = heights-a@coeff
        new = abs(error) <= threshold_m
        if np.array_equal(new,keep):
            break
        keep = new
        if keep.sum() < 12:
            raise ValueError("Insufficient stable roof cells")
    span = np.linalg.svd(xy[keep]-xy[keep].mean(axis=0),compute_uv=False)
    if span[-1] < .5:
        raise ValueError("Roof samples are spatially degenerate")
    coeff = np.linalg.lstsq(a[keep],heights[keep],rcond=None)[0]
    error = heights-a@coeff
    return dict(origin_sjtsk=center.tolist(), plane_coefficients=coeff.tolist(),
        slope_deg=float(np.degrees(np.arctan(np.linalg.norm(coeff[:2])))),
        inlier_fraction=float(keep.mean()), inlier_samples=int(keep.sum()), samples=len(xy),
        inlier_rmse_m=float(np.sqrt(np.mean(error[keep]**2))),
        all_samples_rmse_m=float(np.sqrt(np.mean(error**2))),
        height_p10_p50_p90_bpv_m=np.percentile(heights,[10,50,90]).tolist(),
        cell_fit_only=True, physical_accuracy_verified=False)


def analyze_map(case_dir, selection):
    from shapely import contains_xy
    from shapely.geometry import Polygon
    case = Path(case_dir)
    out = case/"map"
    if selection["source_manifest_sha256"] != sha256(out/"manifest.json"):
        raise ValueError("Map selection belongs to a different snapshot")
    features = inspect_snapshot(case)
    selected = next(p for p in features if p["id"]==selection["target_id"] and
                    p["polygon_index"]==selection["polygon_index"])
    poly = Polygon(selected["shell"],selected["holes"])
    shell = np.asarray(selected["shell"])
    edges = np.linalg.norm(np.diff(shell,axis=0),axis=1)
    result = dict(target_id=selected["id"], polygon=selected, footprint_area_m2=poly.area,
        edge_lengths_m=edges.tolist(), roof_projected_area_proxy_m2=poly.area,
        roof_projected_area_basis="Public building footprint; roof overhangs are not measured",
        identity_basis=selection["identity_basis"], physical_accuracy_verified=False)
    manifest = read_json(out/"manifest.json")
    if "dmp" in manifest["datasets"]:
        meta = manifest["datasets"]["dmp"]
        grid = np.load(out/"dmp.npz")["heights_bpv_m"]
        h,w = grid.shape; e=meta["extent"]
        rows,cols = np.indices(grid.shape)
        x = e["xmin"]+(cols.ravel()+.5)*(e["xmax"]-e["xmin"])/w
        y = e["ymax"]-(rows.ravel()+.5)*(e["ymax"]-e["ymin"])/h
        inside = poly.buffer(-.75)
        mask = contains_xy(inside,x,y)
        xy = np.column_stack((x[mask],y[mask])); z = grid.ravel()[mask]
        try:
            fit = fit_height_plane(xy,z)
            result["roof_plane_candidate"] = dict(**fit, export_cell_m=meta["export_cell_m"],
                native_cell_m=meta["native_cell_m"], roof_kind_status="analyst review required",
                actual_roof_area_m2=None,
                planar_area_if_entire_roof_were_this_plane_m2=poly.area/np.cos(np.radians(fit["slope_deg"])),
                limitation="A dominant plane cannot prove the shape of the whole roof, parapets or equipment.")
        except ValueError as error:
            result["roof_plane_candidate"] = dict(status="unstable",reason=str(error),actual_roof_area_m2=None)
        result["roof_samples"] = dict(xy_sjtsk=xy.tolist(),height_bpv_m=z.astype(float).tolist())
    write_json(case/"map-results.json",result)
    return result
