"""Triangulate ONLY the current gbXML for a faithful room inspection view.

Holes touching wall edges (doors) are subtracted before triangulation;
browser earcut's isolated-hole assumption is not sufficient for those faces.
No GLB, scene JSON, stair recipe or native project data is consumed.
"""
import hashlib
import json
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely import constrained_delaunay_triangles, set_precision
from shapely.geometry import Polygon
from shapely.ops import unary_union

from backend.thermal_mesh import vector_area

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web/verification/vranov-gbxml-v8-3d'
SOURCE = ROOT / 'web/verification/vranov-gbxml-v8/hasicska-zbrojnice-vranov-aktualni-model-v8.gbxml'
N = {'g': 'http://www.gbxml.org/schema'}


def points(el):
    return np.array([[float(c.text) for c in p] for p in el.find('g:PlanarGeometry/g:PolyLoop', N)])


def polygons(shape):
    if shape.is_empty:
        return []
    if shape.geom_type == 'Polygon':
        return [shape]
    return [p for g in getattr(shape, 'geoms', []) for p in polygons(g)]


def main(source=SOURCE, web=WEB):
    source, web = Path(source), Path(web)
    web.mkdir(parents=True, exist_ok=True)
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    xml = E.fromstring(original, E.XMLParser(resolve_entities=False, no_network=True))
    parts = {}
    max_area_error = max_plane_projection = 0.
    for f in xml.findall('g:Campus/g:Surface', N):
        vv = points(f)
        n = vector_area(vv)
        n /= np.linalg.norm(n)
        origin = vv[0]
        u = max(vv-origin, key=lambda v: np.linalg.norm(v))
        u /= np.linalg.norm(u)
        v = np.cross(n, u)

        def flatten(pts):
            nonlocal max_plane_projection
            max_plane_projection = max(max_plane_projection, float(max(abs((pts-origin) @ n))))
            # Shared/touching opening edges must use a common numerical grid
            # during boolean subtraction; this is 10 nm, not a wall repair.
            return set_precision(Polygon(np.c_[(pts-origin) @ u, (pts-origin) @ v]), 1e-8)

        gross = flatten(vv)
        assert gross.is_valid, f.get('id')
        holes = [flatten(points(o)) for o in f.findall('g:Opening', N)]
        for h in holes:
            assert h.is_valid and h.difference(gross.buffer(2e-6)).area < 1e-7
        region = gross.difference(unary_union(holes))
        expected = gross.area - sum(h.area for h in holes)
        vertices = []
        faces = []
        actual = 0.
        for p in polygons(region):
            for t in constrained_delaunay_triangles(p).geoms:
                q = np.array(t.exterior.coords[:-1])
                tri = origin + q[:, :1]*u + q[:, 1:]*v
                if vector_area(tri) @ n < 0:
                    tri = tri[::-1]
                faces.append([len(vertices)+i for i in range(3)])
                vertices.extend(tri.tolist())
                actual += np.linalg.norm(vector_area(tri))
        error = abs(actual-expected)
        assert error < 2e-6, (f.get('id'), actual, expected)
        max_area_error = max(max_area_error, error)
        parts[f.get('id')] = dict(vertices=vertices, faces=faces, gross_area_m2=gross.area,
            opening_area_m2=sum(h.area for h in holes), net_area_m2=actual,
            source_opening_ids=[o.get('id') for o in f.findall('g:Opening', N)])
    assert max_plane_projection < 3e-6
    artifact = dict(source_file=source.name, source_sha256=digest, source_format='gbXML 7.03',
        source_only=True, geometry_modified=False, parts=parts,
        checks=dict(surfaces=len(parts), all_gross_and_opening_polygons_valid=True,
            net_area_checks_passed=len(parts), max_net_area_error_m2=max_area_error,
            max_source_plane_projection_m=max_plane_projection,
            original_gbxml_unchanged=source.read_bytes()==original))
    (web/'xml-triangulation.json').write_text(json.dumps(artifact, ensure_ascii=False, separators=(',', ':')))
    print(json.dumps({k:v for k,v in artifact.items() if k!='parts'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
