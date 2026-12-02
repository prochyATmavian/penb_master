"""Lossless display representation beside, never in place of, thermal gbXML.

gbXML's aecXML extension is intentionally used for triangulated physical solids:
an air-volume boundary is not the outside face of a wall or a solid roof.
Consumers unaware of this extension retain the original analytical model.
"""
import hashlib
import json
import math
from pathlib import Path
from lxml import etree as E
import numpy as np
from . import gbxml_zones, gbxml_properties, gbxml_site_context, store
from .penb_exchange import NS, SCHEMA

PHYSICAL_NS = 'urn:rebuild:gbxml:physical-model:1'


def export(doc):
    if not gbxml_zones.active(doc):
        raise ValueError('Projekt nemá přenesené gbXML prostory.')
    g = doc.zoning['gbxml_geometry']
    if g.get('reference_building_sha256') != doc.building['geometry_hash']:
        raise ValueError('Fyzická obálka se změnila od přiřazení prostorů gbXML.')
    if not math.isclose(g['rotation_back_deg'], doc.site_context['registration']['rotation_deg'], abs_tol=1e-9):
        raise ValueError('Orientace modelu se změnila od přiřazení prostorů gbXML.')
    name = g['export_file']
    if name != Path(name).name:
        raise ValueError('Neplatný soubor exportu.')
    raw = (store.DATA / 'projects' / doc.id / 'assets' / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != g['export_sha256']:
        raise ValueError('Export má jiný otisk.')
    root = E.fromstring(raw)
    property_sources = gbxml_properties.refresh(doc, root)
    by_id = {n.get('id'): n for n in root.iter() if n.get('id')}
    canonical_openings = {o['id']: o for o in g.get('openings', [])}
    building = root.find(f'{{{NS}}}Campus/{{{NS}}}Building')
    spaces = {s.findtext(f'{{{NS}}}Name').split(' · ')[0]: s.get('id')
              for s in building.findall(f'{{{NS}}}Space')}
    owners = {r.id: spaces[g['space_codes'][r.id]] for r in doc.thermal_zones}
    angle = math.radians(doc.site_context['registration']['rotation_deg'])
    rotation = np.array([[math.cos(angle), -math.sin(angle)],
                         [math.sin(angle), math.cos(angle)]])
    # Same whole-building, roof-closed set as web/imported-zone-view.js.
    parts = []
    opening_ids = {o.get('xml_id') for f in g['surfaces'] for o in f.get('openings', [])}
    for p in g['display_parts'] + g['exterior_parts']:
        details = p.get('details', {})
        room_ids = [owners[i] for i in p.get('room_ids', []) if i in owners]
        if not room_ids or details.get('visual_only') or p['kind'] == 'slab':
            continue
        v = np.asarray(p['vertices'], dtype=float).copy()
        v[:, :2] = v[:, :2] @ rotation.T
        kind = p['kind']
        color = ('#849a88' if kind == 'floor' else '#d3a25b' if kind == 'stair'
                 else '#91b2bb' if kind == 'window'
                 else p['color'] if kind == 'door' or details.get('gbxml_reference_exterior')
                 else '#deddd1')
        aliases = [details['gbxml_surface_id']] if details.get('gbxml_surface_id') else []
        if p['id'] in opening_ids:
            aliases.insert(0, p['id'])
        opening = canonical_openings.get(details.get('canonical_opening_id') or details.get('source_opening_id') or p['id'])
        if opening is None and kind == 'frame' and p['id'].endswith('-frame'):
            opening = canonical_openings.get(p['id'][:-6])
        construction_id = details.get('construction_id')
        if opening:
            opening_node = by_id.get(opening['xml_id'])
            if opening_node is not None:
                construction_id = opening_node.get('windowTypeIdRef') or opening_node.get('constructionIdRef')
        assignment = (doc.construction_inputs or {}).get('assignments', {}).get(p['id'])
        if assignment and not opening:
            construction_id = assignment['construction_id']
        if construction_id not in by_id:
            construction_id = None
        parts.append(dict(id=p['id'], name=p.get('name', p['id']), kind=kind,
                          spaces=room_ids, analytical_ids=aliases,
                          construction_id=construction_id,
                          property_scope='whole-opening' if kind == 'frame' and opening else 'element',
                          vertices=v.tolist(), faces=p['faces'], color=color,
                          opacity=0.5 if kind == 'window' else 1.0))
    payload = dict(schema='rebuild.physical-model', version=1,
                   coordinate_system='east-north-up', length_unit='Meters',
                   thermal_role='display-only', project_id=doc.id, revision=doc.revision,
                   analytical_sha256=g['export_sha256'],
                   exterior_geometry_sha256=doc.building['geometry_hash'],
                   construction_property_sources=property_sources, parts=parts)
    context = gbxml_site_context.export(doc)
    if context:
        payload['site_context'] = context
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    # Replace only our own prior extension, retaining other vendors' aecXML.
    for old in root.findall(f'{{{NS}}}aecXML/{{{PHYSICAL_NS}}}PhysicalModel'):
        old.getparent().remove(old)
    extension = root.find(f'{{{NS}}}aecXML')
    if extension is None:
        extension = E.SubElement(root, f'{{{NS}}}aecXML')
    element = E.SubElement(extension, f'{{{PHYSICAL_NS}}}PhysicalModel',
                           nsmap={'rebuild': PHYSICAL_NS}, version='1',
                           sha256=hashlib.sha256(body.encode()).hexdigest())
    element.text = body
    building.find(f'{{{NS}}}Name').text = doc.name
    E.XMLSchema(E.parse(str(SCHEMA))).assertValid(root)
    xml = E.tostring(root, encoding='UTF-8', xml_declaration=True, pretty_print=True)
    return xml
