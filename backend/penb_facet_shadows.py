"""Geometric beam shadow union on a planar receiver, for the Annex F interface."""

from types import SimpleNamespace
from typing import Annotated

import numpy as np
from pydantic import Field
from shapely import constrained_delaunay_triangles, get_parts, union_all
from shapely.geometry import Polygon

from .models import Model
from .penb_normative import Basis


Coordinate = Annotated[float, Field(strict=True, ge=-1e7, le=1e7)]
Point = tuple[Coordinate, Coordinate, Coordinate]
Face = Annotated[list[Point], Field(min_length=3, max_length=32)]
LENGTH_TOL = 1e-7
AREA_TOL = 1e-10


class ShadowGeometry(Model):
    source_basis: Basis
    facet_vertices_m: list[Face] = Field(min_length=1, max_length=24,
        description='Čisté plochy skla ve stejném pořadí jako optické roviny. Osy jsou východ, sever, nahoru.')
    opaque_obstacles_m: list[Face] = Field(max_length=128,
        description='Neprůsvitné plochy světlíku a okolních překážek ve stejné soustavě souřadnic.')


class ApertureShadowGeometry(Model):
    source_basis: Basis
    glass_vertices_m: Face
    opaque_obstacles_m: list[Face] = Field(max_length=128)


def _face(vertices):
    points = np.asarray(vertices, dtype=float)
    origin = points[0]
    relative = points - origin
    normal = np.cross(relative, np.roll(relative, -1, axis=0)).sum(axis=0)
    norm = np.linalg.norm(normal)
    if norm < 2 * AREA_TOL:
        raise ValueError('Plocha stínění musí mít nenulovou plochu.')
    normal /= norm
    if np.max(np.abs(relative @ normal)) > LENGTH_TOL:
        raise ValueError('Vrcholy plochy stínění musí ležet v jedné rovině.')
    edge = relative[np.argmax(np.linalg.norm(relative, axis=1))]
    u = edge / np.linalg.norm(edge)
    basis = np.column_stack((u, np.cross(normal, u)))
    polygon = Polygon(relative @ basis)
    if not polygon.is_valid or polygon.area < AREA_TOL:
        raise ValueError('Obrys plochy stínění musí být jednoduchý.')
    return origin, normal, basis, polygon


def check_glass_aperture(geometry, gross_vertices):
    origin, normal, basis, gross = _face(gross_vertices)
    local = np.asarray(geometry.glass_vertices_m) - origin
    glass = Polygon(local @ basis)
    if (np.max(np.abs(local @ normal)) > LENGTH_TOL or not glass.is_valid
            or not gross.buffer(LENGTH_TOL).covers(glass)):
        raise ValueError('Čisté sklo musí ležet uvnitř doloženého otvoru LOP ve stejné rovině.')


def _above_receiver(vertices, distance):
    if np.max(distance) <= LENGTH_TOL:
        return None
    if np.min(distance) >= 0:
        return vertices, distance
    clipped = []
    for i, end in enumerate(vertices):
        start, a, b = vertices[i - 1], distance[i - 1], distance[i]
        if (a < 0) != (b < 0):
            clipped.append((start + (end - start) * (a / (a - b)), 0.))
        if b >= 0:
            clipped.append((end, b))
    points, distances = zip(*clipped)
    return np.asarray(points), np.asarray(distances)


def _sun_vectors(altitude_deg, azimuth_deg):
    altitude, azimuth = np.radians(altitude_deg), np.radians(azimuth_deg)
    return np.column_stack((np.cos(altitude) * np.sin(azimuth),
                            np.cos(altitude) * np.cos(azimuth), np.sin(altitude)))


def _receiver_normal(tilt_deg, azimuth_deg):
    return _sun_vectors([90. - tilt_deg], [azimuth_deg])[0]


def _obstacle_polygons(faces):
    for vertices in faces:
        origin, _, basis, polygon = _face(vertices)
        # A convex caster can be clipped by the receiver plane directly.
        # Triangulate a concave caster so a clip can leave disjoint pieces.
        if polygon.equals(polygon.convex_hull):
            yield np.asarray(vertices)
        else:
            for triangle in get_parts(constrained_delaunay_triangles(polygon)):
                yield np.asarray(triangle.exterior.coords[:-1]) @ basis.T + origin


def sunlit_fractions(geometry, facets, altitude_deg, azimuth_deg):
    """Project opaque faces onto each aperture along the hourly beam direction."""
    if len(geometry.facet_vertices_m) != len(facets):
        raise ValueError('Geometrie stínění musí pokrýt každou optickou rovinu právě jednou.')
    sun = _sun_vectors(altitude_deg, azimuth_deg)
    casters = list(_obstacle_polygons(geometry.opaque_obstacles_m))
    for vertices, facet in zip(geometry.facet_vertices_m, facets, strict=True):
        origin, normal, basis, receiver = _face(vertices)
        outward = _receiver_normal(facet.tilt_deg, facet.azimuth_deg)
        if abs(normal @ outward) < 1 - 1e-10:
            raise ValueError('Geometrie skla neodpovídá doloženému sklonu a azimutu.')
        if not np.isclose(receiver.area, facet.net_glazing_area_m2, rtol=1e-6, atol=1e-7):
            raise ValueError('Plocha geometrie skla neodpovídá doložené čisté ploše.')
        pieces = []
        for caster in casters:
            local = caster - origin
            clipped = _above_receiver(local, local @ outward)
            if clipped is not None:
                points, depth = clipped
                pieces.append((points @ basis, depth))
        x0, y0, x1, y1 = receiver.bounds
        factors = np.ones(len(sun))
        incidence = sun @ outward
        for hour in np.flatnonzero((sun[:, 2] > 0.) & (incidence > 1e-8)):
            direction = (sun[hour] @ basis) / incidence[hour]
            shadows = []
            for points, depth in pieces:
                projected = points - depth[:, None] * direction
                low, high = projected.min(axis=0), projected.max(axis=0)
                if high[0] <= x0 or high[1] <= y0 or low[0] >= x1 or low[1] >= y1:
                    continue
                polygon = Polygon(projected)
                if polygon.area > AREA_TOL:
                    shadow = receiver.intersection(polygon)
                    if shadow.area > AREA_TOL:
                        shadows.append(shadow)
            if shadows:
                factors[hour] = max(0., 1. - union_all(shadows).area / receiver.area)
        yield factors.tolist()


def aperture_sunlit_fraction(geometry, *, tilt_deg, azimuth_deg, area_m2, sun_altitude, sun_azimuth):
    receivers = ShadowGeometry(source_basis=geometry.source_basis,
        facet_vertices_m=[geometry.glass_vertices_m], opaque_obstacles_m=geometry.opaque_obstacles_m)
    facet = SimpleNamespace(tilt_deg=tilt_deg, azimuth_deg=azimuth_deg, net_glazing_area_m2=area_m2)
    return next(sunlit_fractions(receivers, [facet], sun_altitude, sun_azimuth))
