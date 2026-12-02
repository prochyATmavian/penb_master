"""Portable, attributed map snapshot in the physical model's ENU frame.

This is a visual context export. A retained stale alignment is never promoted
to an accepted energy/shading input. No building vertices or registration move.
"""
import base64
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from . import site_context


def export(doc):
    c = doc.site_context
    if not c or not c.get('bundle_id') or not c.get('scene_file'):
        return None
    folder, manifest, _ = site_context.bundle(c['bundle_id'], verify=True)
    name = c['scene_file']
    if Path(name).name != name:
        raise ValueError('Neplatný soubor mapového okolí.')
    raw = (folder / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != c['scene_sha256']:
        raise ValueError('Mapové okolí neodpovídá uloženému otisku.')
    scene = json.loads(raw)
    reg = c['registration']
    angle = math.radians(reg['rotation_deg'])
    rotation = np.array([[math.cos(angle), -math.sin(angle)],
                         [math.sin(angle), math.cos(angle)]])
    parts = []
    for source in scene['parts']:
        vertices = np.asarray(source['vertices'], dtype=float).copy()
        # Physical gbXML parts have already received this SAME local→ENU
        # rotation. Do not apply translation/north again in the consumer.
        vertices[:, :2] = vertices[:, :2] @ rotation.T
        part = {k: source[k] for k in ('id', 'name', 'kind', 'faces', 'color')}
        part['vertices'] = vertices.tolist()
        if 'uv' in source:
            part['uv'] = source['uv']
        parts.append(part)
    image = (folder / 'ortho.png').read_bytes()
    _, inverse, frame_lat, frame_lon = site_context.frame(manifest)
    origin = inverse.transform(*reg['translation_xy'])
    return dict(schema='rebuild.site-context', version=1,
                coordinate_system='east-north-up-at-model-origin', length_unit='Meters',
                purpose='visual-only', alignment_current=site_context.state(doc)['current'],
                source_scene_sha256=c['scene_sha256'], source_manifest_sha256=c['manifest_sha256'],
                latitude=scene['latitude'], longitude=scene['longitude'],
                radius_m=scene['scope_radius_m'], attribution='© ČÚZK', license='CC BY 4.0',
                license_url=manifest['license_source'], fetched_at=manifest.get('fetched_at', ''),
                registration=dict(horizontal_crs='EPSG:5514', model_origin_sjtsk=list(origin),
                    frame_origin_latitude=frame_lat, frame_origin_longitude=frame_lon,
                    model_origin_frame_xy=reg['translation_xy'],
                    vertical_offset_bpv_m=reg['vertical_offset_bpv_m'],
                    horizontal_verified=reg['horizontal_verified'], height_verified=reg['height_verified']),
                warnings=scene['warnings'], parts=parts,
                ortho=dict(mime='image/png', encoding='base64', sha256=hashlib.sha256(image).hexdigest(),
                           data=base64.b64encode(image).decode('ascii')))
