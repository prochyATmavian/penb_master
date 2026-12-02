"""Camera geometry and scale propagation with explicit degeneracy checks.

Coordinates: image normalized x-right/y-down, camera x-right/y-down/z-forward.
SIMPLE_RADIAL is COLMAP's x_distorted = x*(1+k*r²). Distances in an unscaled
SfM component are arbitrary units until an observed physical segment is supplied.
"""
from __future__ import annotations

import math

import cv2
import numpy as np
from scipy.optimize import least_squares


def _points(value, dimensions, minimum=1):
    array = np.asarray(value, dtype=float)
    if array.ndim != 2 or array.shape[1] != dimensions or len(array) < minimum or not np.all(np.isfinite(array)):
        raise ValueError(f"Expected at least {minimum} finite {dimensions}D points")
    return array


def intrinsics(camera):
    model = camera["camera_model"]
    params = camera["camera_params"]
    if model == "SIMPLE_RADIAL":
        f, cx, cy, k = params
        return f, f, cx, cy, k
    if model == "SIMPLE_PINHOLE":
        f, cx, cy = params
        return f, f, cx, cy, 0.0
    if model == "PINHOLE":
        fx, fy, cx, cy = params
        return fx, fy, cx, cy, 0.0
    raise ValueError(f"Unsupported camera model {model}; do not silently discard distortion")


def camera_rays(camera, normalized_points):
    points = _points(normalized_points, 2)
    if np.any(points < 0) or np.any(points > 1):
        raise ValueError("Image observations must be in normalized [0,1] oriented coordinates")
    fx, fy, cx, cy, k = intrinsics(camera)
    if min(fx, fy) <= 0:
        raise ValueError("Positive focal length required")
    distorted = (points * [camera["width"], camera["height"]] - [cx, cy]) / [fx, fy]
    undistorted = distorted.copy()
    for _ in range(30):
        factor = 1 + k * np.sum(undistorted**2, axis=1)
        if np.any(factor <= 0.1):
            raise ValueError("Invalid radial camera calibration")
        undistorted = distorted / factor[:, None]
    error = np.linalg.norm(undistorted * (1+k*np.sum(undistorted**2, axis=1))[:,None] - distorted, axis=1)
    if error.max() > 1e-7:
        raise ValueError("Radial inversion did not converge")
    return np.column_stack((undistorted, np.ones(len(points))))


def project(camera, world_points):
    points = _points(world_points, 3)
    rotation = np.asarray(camera.get("rotation", np.eye(3)), dtype=float)
    translation = np.asarray(camera.get("translation", np.zeros(3)), dtype=float)
    xyz = points @ rotation.T + translation
    if np.any(xyz[:, 2] <= 0):
        raise ValueError("Point behind camera")
    xy = xyz[:, :2] / xyz[:, 2:]
    fx, fy, cx, cy, k = intrinsics(camera)
    xy *= (1 + k*np.sum(xy**2, axis=1))[:,None]
    return (xy * [fx, fy] + [cx, cy]) / [camera["width"], camera["height"]]


def triangulate(cameras, observations, min_angle_deg=2.0, max_error_px=5.0):
    """Robustly estimate one explicitly corresponding point in one SfM component.

    Pixel residuals verify image consistency only. They are not survey accuracy.
    A point cannot connect different arbitrary-scale components by its name alone.
    """
    if len(observations) < 2:
        raise ValueError("Triangulation requires two different registered cameras")
    rows, centers = [], []
    for name, position in observations.items():
        if name not in cameras:
            raise ValueError(f"Unregistered image in this component: {name}")
        camera = cameras[name]
        rotation = np.asarray(camera["rotation"])
        translation = np.asarray(camera["translation"])
        matrix = np.column_stack((rotation, translation))
        x, y, _ = camera_rays(camera, [position])[0]
        rows.extend((x*matrix[2]-matrix[0], y*matrix[2]-matrix[1]))
        centers.append(-rotation.T @ translation)
    _, _, vectors = np.linalg.svd(rows)
    homogeneous = vectors[-1]
    if abs(homogeneous[3]) < 1e-10:
        raise ValueError("Triangulation at infinity; insufficient parallax")
    initial = homogeneous[:3] / homogeneous[3]
    def residual(point):
        values = []
        for name, position in observations.items():
            camera = cameras[name]
            try:
                values.extend((project(camera, [point])[0]-position) * [camera["width"], camera["height"]])
            except ValueError:
                return np.full(2*len(observations), 1e8)
        return np.asarray(values)
    fit = least_squares(residual, initial, loss="soft_l1", f_scale=1.0, max_nfev=100)
    errors = np.linalg.norm(residual(fit.x).reshape(-1, 2), axis=1)
    rays = fit.x - np.asarray(centers)
    rays /= np.linalg.norm(rays, axis=1)[:,None]
    angles = [math.degrees(math.acos(np.clip(abs(a@b), -1, 1)))
              for i,a in enumerate(rays) for b in rays[i+1:]]
    angle = max(angles)
    if angle < min_angle_deg:
        raise ValueError(f"Triangulation angle {angle:.3f}° below {min_angle_deg}°")
    if not fit.success or errors.max() > max_error_px:
        raise ValueError(f"Inconsistent point observations: max residual {errors.max():.2f}px")
    return dict(xyz=fit.x.tolist(), observations=observations,
                residuals_px=dict(zip(observations, errors.tolist())),
                max_triangulation_angle_deg=angle, independently_checked=False)


def polygon_area_3d(points, max_planarity_ratio=0.02):
    points = _points(points, 3, 3)
    center = points.mean(axis=0)
    _, singular, axes = np.linalg.svd(points-center, full_matrices=False)
    if singular[1] < 1e-9:
        raise ValueError("Collinear polygon")
    distances = (points-center) @ axes[2]
    extent = np.linalg.norm(np.ptp(points, axis=0))
    if np.max(abs(distances))/extent > max_planarity_ratio:
        raise ValueError("Polygon is not sufficiently planar")
    uv = (points-center) @ axes[:2].T
    next_uv=np.roll(uv,-1,axis=0)
    return dict(area=float(abs((uv[:,0]*next_uv[:,1]-uv[:,1]*next_uv[:,0]).sum())/2),
                max_plane_residual=float(np.max(abs(distances))))


def plane_from_lines(camera, horizontal_segments, vertical_segments):
    """Metric rectification from camera calibration and two perpendicular directions.

    Unlike stretching four corners to a chosen rectangle, this retains the aspect
    ratio implied by the actual camera. A focal prior yields an estimated plane.
    """
    def direction(segments):
        if len(segments) < 2:
            raise ValueError("At least two distinct lines per vanishing direction are required")
        lines = []
        for segment in segments:
            rays = camera_rays(camera, segment)
            if len(rays) != 2 or np.linalg.norm(rays[1]-rays[0]) < 1e-4:
                raise ValueError("Degenerate guide segment")
            line = np.cross(*rays)
            lines.append(line/np.linalg.norm(line))
        _, values, vt = np.linalg.svd(lines, full_matrices=True)
        if len(values) < 2 or values[1] < 1e-5:
            raise ValueError("Guide lines are duplicates or too close together")
        return vt[-1] / np.linalg.norm(vt[-1])
    u, v = direction(horizontal_segments), direction(vertical_segments)
    orthogonality = math.degrees(math.asin(np.clip(abs(u@v), 0, 1)))
    # Closest orthonormal pair; deviation is retained as a quality diagnostic.
    left, _, right = np.linalg.svd(np.column_stack((u,v)), full_matrices=False)
    u, v = (left@right).T
    midpoint = np.mean(horizontal_segments[0], axis=0)
    base_ray = camera_rays(camera, [midpoint])[0]
    normal = np.cross(u,v)
    if base_ray@normal < 0:
        normal = -normal
    def plane_xy(points):
        rays = camera_rays(camera, points)
        denominators = rays @ normal
        if np.any(abs(denominators) < 1e-6) or np.any(denominators * (base_ray@normal) <= 0):
            raise ValueError("Plane crosses the vanishing line; measurements are unstable")
        xyz = rays / denominators[:,None]
        return np.column_stack((xyz@u, xyz@v))
    # Standardize right/down orientation to facilitate per-image comparison.
    first = plane_xy(horizontal_segments[0])
    if first[1,0] < first[0,0]:
        u = -u
    first = plane_xy(vertical_segments[0])
    if first[1,1] < first[0,1]:
        v = -v
    if orthogonality > 12:
        raise ValueError(f"Camera/guides inconsistent: perpendicularity deviation {orthogonality:.1f}°")
    return dict(u=u.tolist(), v=v.tolist(), normal=normal.tolist(),
                orthogonality_deviation_deg=orthogonality, camera=camera)


def rectify_points(plane, points):
    rays = camera_rays(plane["camera"], points)
    normal = np.asarray(plane["normal"])
    denominators = rays @ normal
    if np.any(abs(denominators) < 1e-6) or np.any(np.sign(denominators) != np.sign(denominators[0])):
        raise ValueError("Unstable plane intersection")
    xyz = rays / denominators[:,None]
    return np.column_stack((xyz@plane["u"], xyz@plane["v"]))


def planar_polygon(points):
    from shapely.geometry import Polygon
    poly = Polygon(_points(points, 2, 3))
    if not poly.is_valid or poly.area <= 1e-12:
        raise ValueError("Invalid, self-intersecting or degenerate polygon")
    return poly


def facade_areas(boundary, openings, complete_inventory=False):
    """Deduplicated polygons in a single coordinate system; door/window distinction.

    Unseen/occluded area is not silently turned into opaque wall. Without complete
    inventory, remainder is an upper bound on opaque area, WWR a lower bound.
    """
    from shapely.ops import unary_union
    gross = planar_polygon(boundary)
    seen = set()
    groups = {"window":[], "door":[], "garage":[], "glazed_door":[]}
    all_polys = []
    for opening in openings:
        if opening["id"] in seen:
            raise ValueError("Duplicate physical opening ID")
        seen.add(opening["id"])
        kind = opening["kind"]
        if kind not in groups:
            raise ValueError(f"Unsupported opening kind {kind}")
        poly = planar_polygon(opening["polygon"])
        if gross.buffer(1e-6).intersection(poly).area < poly.area*(1-1e-5):
            raise ValueError("Opening lies outside the facade")
        if any(poly.intersection(other).area > min(poly.area,other.area)*1e-5 for other in all_polys):
            raise ValueError("Physical opening polygons overlap")
        groups[kind].append(poly)
        all_polys.append(poly)
    areas = {kind:float(unary_union(polys).area) for kind,polys in groups.items()}
    remaining = gross.area-sum(areas.values())
    return dict(gross_area=float(gross.area), opening_areas=areas, openings_area=sum(areas.values()),
                opaque_area=float(remaining) if complete_inventory else None,
                opaque_area_upper_bound=float(remaining),
                window_to_wall_ratio=areas["window"]/gross.area,
                window_and_glazed_door_ratio=(areas["window"]+areas["glazed_door"])/gross.area,
                ratios_are_lower_bounds=not complete_inventory, complete_inventory=complete_inventory)


def solve_scale_graph(node_ids, anchors, links):
    """Propagate common physical lengths without giving disconnected views metres.

    Each node has arbitrary plane coordinates. Links state that two observed
    segments are the *same physical segment*, not merely similar-looking windows.
    Solve in log space; report every residual instead of hiding accumulated drift.
    """
    nodes = list(node_ids)
    if len(set(nodes)) != len(nodes):
        raise ValueError("Duplicate plane IDs")
    adjacent = {n:set() for n in nodes}
    if any(a["node"] not in adjacent for a in anchors):
        raise ValueError("Reference anchor belongs to an unknown plane")
    for link in links:
        a,b = link["a"],link["b"]
        if a not in adjacent or b not in adjacent or min(link["length_a"],link["length_b"]) <= 0:
            raise ValueError("Invalid scale link")
        adjacent[a].add(b); adjacent[b].add(a)
    scales, residuals, unresolved = {}, [], []
    remaining = set(nodes)
    while remaining:
        component, todo = set(), [min(remaining)]
        while todo:
            n = todo.pop()
            if n in component:
                continue
            component.add(n); todo.extend(adjacent[n]-component)
        remaining -= component
        selected = [a for a in anchors if a["node"] in component]
        if not selected:
            unresolved.append(sorted(component)); continue
        ordered = sorted(component); index = {n:i for i,n in enumerate(ordered)}
        rows, values, labels = [], [], []
        for anchor in selected:
            if min(anchor["length_units"], anchor["length_m"]) <= 0:
                raise ValueError("Positive reference lengths required")
            row = np.zeros(len(ordered)); row[index[anchor["node"]]] = 1
            rows.append(row); values.append(math.log(anchor["length_m"]/anchor["length_units"]))
            labels.append(anchor["id"])
        for link in links:
            if link["a"] not in component:
                continue
            row = np.zeros(len(ordered)); row[index[link["a"]]] = 1; row[index[link["b"]]] = -1
            rows.append(row); values.append(math.log(link["length_b"]/link["length_a"]))
            labels.append(link["id"])
        a = np.asarray(rows); b = np.asarray(values)
        solution = np.linalg.lstsq(a,b,rcond=None)[0]
        scales.update({n:float(math.exp(solution[i])) for n,i in index.items()})
        residuals.extend(dict(id=label, relative_mismatch=float(math.expm1(error)))
                         for label,error in zip(labels,a@solution-b))
    return dict(scales_m_per_unit=scales, unresolved_components=unresolved, residuals=residuals,
                independently_checked=False)
