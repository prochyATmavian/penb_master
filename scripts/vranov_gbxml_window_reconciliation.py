"""Project already saved exterior apertures onto the unchanged draft shell.

No scan registration or new window inference is performed here. A window
crossing the draft's almost-collinear cadastral edge is split across hosts;
each piece retains the same canonical source ID and material specification.
"""
import hashlib
import json
import math

import numpy as np
from shapely.geometry import Polygon, box

from backend.penb_exchange import NS, node, polygon

N = {'g': NS}


def points(element):
    return np.array([[float(v.text) for v in p] for p in
        element.find('g:PlanarGeometry/g:PolyLoop', namespaces=N)], dtype=float)


def reconcile(tree, inventory_path):
    source = json.loads(inventory_path.read_text())
    expected = source['windows'] + source.get('doors', [])
    if len({w['id'] for w in expected}) != len(expected):
        raise ValueError('Duplicate canonical source window.')
    for op in tree.xpath('//g:Opening', namespaces=N):
        op.getparent().remove(op)
    surfaces = tree.xpath('//g:Surface[@surfaceType="ExteriorWall"]', namespaces=N)
    rows = []
    for window in expected:
        block = window['host_wall_id'].split('-wall-')[0]
        center = np.array(window['shell_center_xy'], dtype=float)
        source_axis = np.array(window['source_geometry']['axis_xy'], dtype=float)
        source_axis /= np.linalg.norm(source_axis)
        endpoints = [center - source_axis*window['width']/2, center + source_axis*window['width']/2]
        pieces = []
        for surface in surfaces:
            name = surface.findtext('g:Name', namespaces=N)
            if not name.startswith(block + '_'):
                continue
            verts = points(surface)
            origin = verts[0, :2]
            edges = np.roll(verts[:, :2], -1, axis=0) - verts[:, :2]
            axis = max(edges, key=np.linalg.norm)
            length = np.linalg.norm(axis)
            if length < 1e-9:
                continue
            axis = axis/length
            if abs(float(axis @ source_axis)) < .9999:
                continue
            normal = np.array([-axis[1], axis[0]])
            # Current fused facade and original cadastral sector have small
            # different edge kinks. Preserve the shell, disclose projections.
            distance = max(abs(float((p-origin) @ normal)) for p in endpoints)
            if distance > .03:
                continue
            wall = Polygon([(float((p[:2]-origin) @ axis), p[2]) for p in verts])
            us = [float((p-origin) @ axis) for p in endpoints]
            aperture = box(min(us), window['z'], max(us), window['z']+window['height'])
            clipped = wall.intersection(aperture)
            if clipped.is_empty or clipped.area < 1e-8:
                continue
            regions = [clipped] if clipped.geom_type == 'Polygon' else list(clipped.geoms)
            for region in regions:
                if region.geom_type != 'Polygon' or region.area < 1e-8:
                    continue
                coords = np.array([[*(origin+axis*u), z] for u, z in region.exterior.coords[:-1]])
                own_normal = np.sum(np.cross(coords, np.roll(coords, -1, axis=0)), axis=0)
                parent_normal = np.sum(np.cross(verts, np.roll(verts, -1, axis=0)), axis=0)
                if own_normal @ parent_normal < 0:
                    coords = coords[::-1]
                ident = 'opening_' + hashlib.sha256((window['id']+'|'+surface.get('id')).encode()).hexdigest()[:24]
                attrs = dict(windowTypeIdRef='window_triple_plastic', constructionIdRef='construction_window_triple') if window['kind']=='window' else dict(constructionIdRef=window['construction_id'])
                opening = node(surface, 'Opening', id=ident,
                    openingType='FixedWindow' if window['kind']=='window' else 'NonSlidingDoor',
                    coordinatesAbsolute='true', **attrs)
                node(opening, 'Name', window['id'])
                node(opening, 'Description',
                    'Canonical exterior aperture from saved fused model, source revision '+str(source['source_revision'])+
                    '; source ID '+window['id']+'. Geometric projection to the unchanged draft shell; not a new measurement. '
                    'Opening mechanism is not verified by this geometry exchange.')
                node(opening, 'CADObjectId', window['id'])
                polygon(opening, coords.tolist())
                assert wall.buffer(1e-7).covers(region)
                pieces.append(dict(id=ident, parent=surface.get('id'), area_m2=region.area,
                    max_projection_m=distance))
        total = math.fsum(p['area_m2'] for p in pieces)
        measured = window['width']*window['height']
        # Numerical projected area, not a permissible change of measurements.
        # Keep and report even sub-mm² differences instead of renormalizing.
        if not pieces or abs(total-measured) > .002:
            raise ValueError('Window not fully transferred: '+window['id']+'; '+str(total)+' vs '+str(measured))
        rows.append(dict(source_id=window['id'], kind=window['kind'], source_area_m2=measured,
            exported_area_m2=total, area_residual_m2=total-measured, pieces=pieces))
    return dict(source_revision=source['source_revision'], source_window_count=len(source['windows']),
        source_door_count=len(source.get('doors', [])), source_opening_count=len(expected),
        opening_piece_count=sum(len(r['pieces']) for r in rows if r['kind']=='window'),
        total_opening_piece_count=sum(len(r['pieces']) for r in rows),
        windows=[r for r in rows if r['kind']=='window'], doors=[r for r in rows if r['kind']=='door'],
        all_current_exterior_windows_transferred=True, all_real_building_windows_verified=False,
        geometry_basis='unchanged three-sector draft shell; canonical current exterior aperture inventory',
        interior_glazing_not_exported=True)
