"""Repeatable recipe -> rectified views -> metric scenarios -> evidence report."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from .evidence import implementation_signature, object_hash, read_json, sha256, verify_manifest, write_json
from .geometry import (facade_areas, plane_from_lines, rectify_points,
                       solve_scale_graph, triangulate)
from .contract import validate_recipe


def _camera(photo, focal_multiplier=1.0):
    width, height = photo["oriented_size"]
    f35 = photo["metadata"]["focal_length_35mm"]
    if not f35:
        raise ValueError("Missing focal prior: provide a calibrated camera instead")
    f = f35/np.hypot(36,24)*np.hypot(width,height)*focal_multiplier
    return dict(camera_model="SIMPLE_RADIAL", width=width, height=height,
                camera_params=[float(f),width/2,height/2,0.0],
                calibration_basis="35mm-equivalent EXIF diagonal focal prior; distortion not independently calibrated")


def _build_views(recipe, manifest, focal_multiplier=1.0):
    photos = {p["id"]:p for p in manifest["photos"]}
    views = {}
    for item in recipe["views"]:
        if item["id"] in views:
            raise ValueError("Duplicate view IDs")
        photo = photos[item["photo_id"]]
        if item["source_sha256"] != photo["original_sha256"]:
            raise ValueError(f"Annotations belong to a different original: {item['id']}")
        camera = item["camera"] if item.get("camera") else _camera(photo, focal_multiplier)
        plane = plane_from_lines(camera, item["horizontal_guides"], item["vertical_guides"])
        segments = {}
        for name, ends in item.get("segments",{}).items():
            xy = rectify_points(plane, ends)
            if len(xy) != 2:
                raise ValueError("A measurement segment requires two endpoints")
            segments[name] = dict(length_units=float(np.linalg.norm(xy[1]-xy[0])), points=xy.tolist(), observations=ends)
        openings = []
        for opening in item.get("openings",[]):
            openings.append(dict(**{k:v for k,v in opening.items() if k!="polygon"},
                                 polygon=rectify_points(plane, opening["polygon"]).tolist()))
        boundary = rectify_points(plane, item["boundary"]).tolist() if item.get("boundary") else None
        areas = facade_areas(boundary, openings, item.get("complete_inventory",False)) if boundary else None
        views[item["id"]] = dict(id=item["id"], surface_id=item["surface_id"], photo_id=item["photo_id"],
                                plane=plane, segments=segments, boundary=boundary, openings=openings,
                                areas_units=areas, extent_note=item.get("extent_note",""))
    return views


def _scenario(scenario, recipe, views):
    def length(view, segment):
        return views[view]["segments"][segment]["length_units"]
    anchors = []
    for anchor in scenario["anchors"]:
        anchors.append(dict(anchor, node=anchor["view"], length_units=length(anchor["view"],anchor["segment"])))
    links = []
    for link in recipe.get("scale_links",[]):
        if not link.get("identity_basis","").strip():
            raise ValueError("A shared segment needs an explicit physical identity explanation")
        links.append(dict(link, length_a=length(link["a"],link["segment_a"]),
                          length_b=length(link["b"],link["segment_b"])))
    solved = solve_scale_graph(views, anchors, links)
    scales = solved["scales_m_per_unit"]
    metric = {}
    for view_id, view in views.items():
        scale = scales.get(view_id)
        if scale is None:
            metric[view_id] = dict(status="unscaled", segments_m=None, areas=None)
            continue
        areas = view["areas_units"]
        if areas:
            areas = dict(areas)
            for key in ("gross_area", "openings_area", "opaque_area", "opaque_area_upper_bound"):
                if areas[key] is not None:
                    areas[key] *= scale**2
            areas["opening_areas"] = {k:v*scale**2 for k,v in areas["opening_areas"].items()}
        openings = []
        for opening in view["openings"]:
            from .geometry import planar_polygon
            poly = np.asarray(opening["polygon"])*scale
            openings.append(dict(id=opening["id"], kind=opening["kind"],
                area_m2=float(planar_polygon(poly).area),
                width_m=float((np.linalg.norm(poly[1]-poly[0])+np.linalg.norm(poly[2]-poly[3]))/2),
                height_m=float((np.linalg.norm(poly[2]-poly[1])+np.linalg.norm(poly[3]-poly[0]))/2),
                boundary_basis=opening.get("boundary_basis","visible")))
        metric[view_id] = dict(status="estimated", scale_m_per_unit=scale,
                              segments_m={k:v["length_units"]*scale for k,v in view["segments"].items()},
                              areas=areas, openings=openings)
    checks = []
    for check in scenario.get("checks",[]):
        scale = scales.get(check["view"])
        predicted = length(check["view"],check["segment"])*scale if scale else None
        relative = predicted/check["length_m"]-1 if predicted else None
        checks.append(dict(check, predicted_m=predicted, relative_difference=relative,
                           status="unscaled" if predicted is None else
                             ("conflict" if abs(relative)>check.get("tolerance_fraction",.1) else "consistent")))
    return dict(id=scenario["id"], label=scenario["label"], anchors=anchors,
                scale_solution=solved, views=metric, checks=checks,
                independently_checked=False, status="conflict" if any(c["status"]=="conflict" for c in checks) else "estimated")


def evaluate(case_dir, recipe_path=None, sensitivity=True):
    case = Path(case_dir)
    path = Path(recipe_path) if recipe_path else case/"recipe.json"
    recipe = validate_recipe(read_json(path))
    manifest = verify_manifest(case)
    views = _build_views(recipe, manifest)
    scenarios = [_scenario(s,recipe,views) for s in recipe["scale_scenarios"]]
    import importlib.metadata
    import sys
    implementation=implementation_signature()
    runtime=dict(python=sys.version.split()[0],packages={n:importlib.metadata.version(n) for n in
        ("numpy","scipy","Pillow","opencv-python","shapely","jsonschema")})
    signature = object_hash(dict(recipe=recipe,manifest_signature=manifest["input_signature"],
        engine="photo-survey/0.1.0",implementation=implementation,runtime=runtime))
    result = dict(schema_version=1, signature=signature, recipe_sha256=sha256(path),
        input_signature=manifest["input_signature"], implementation_sha256=implementation,
        runtime=runtime,address=recipe.get("address"),
        views=views, scenarios=scenarios, coverage=recipe.get("coverage",[]),
        known_gaps=recipe.get("known_gaps",[]), map_selection=recipe.get("map_selection"),
        integrated_with_rebuild=False, measurement_accuracy_verified=False,
        limitations=["Pixel guides and polygons were interpreted by an analyst and remain reviewable.",
            "EXIF focal prior is not independently calibrated; facade rectification is an estimate.",
            "Occluded boundaries are explicit extrapolations. No interior dimensions or hidden openings are inferred.",
            "A matching replay proves repeatability, not physical accuracy."])
    if recipe.get("map_selection"):
        from .map_analysis import analyze_map
        result["map_analysis"] = analyze_map(case,recipe["map_selection"])
    # Recompute the full geometry under alternate focal priors; an explicitly
    # labelled sensitivity range, not a statistical confidence interval.
    if sensitivity:
        alternatives = {}
        for multiplier in (.95,1.05):
            changed = _build_views(recipe,manifest,multiplier)
            alternatives[str(multiplier)] = [_scenario(s,recipe,changed) for s in recipe["scale_scenarios"]]
        result["focal_prior_sensitivity"] = dict(factors=[.95,1.05], results=alternatives,
            interpretation="±5% focal-prior scenario only; excludes annotation/reference/map error, not a confidence interval")
    sfm_path = case/"sfm-result.json"
    if sfm_path.exists():
        sfm = read_json(sfm_path)
        if sfm["input_signature"] != manifest["input_signature"]:
            raise ValueError("Stale SfM result")
        result["sfm"] = {k:v for k,v in sfm.items() if k != "components"}
        result["sfm"]["components"] = [{k:v for k,v in c.items() if k!="cameras"} for c in sfm["components"]]
        result["triangulated_points"] = {}
        for point in recipe.get("points_3d",[]):
            component = next(c for c in sfm["components"] if c["id"]==point["component_id"])
            try:
                result["triangulated_points"][point["id"]] = dict(status="unscaled",
                    component_id=component["id"], **triangulate(component["cameras"],point["observations"]))
            except ValueError as error:
                result["triangulated_points"][point["id"]] = dict(status="rejected",reason=str(error))
    write_json(case/"results.json",result)
    return result
