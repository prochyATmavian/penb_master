"""Refresh exported properties from selected project inputs; never infer materials.

The saved source XML remains immutable. Geometry is not touched. Working PENB
parameters are explicitly labelled as estimates, and must refer to this exact
analytical source hash. A declared U never manufactures layer properties.
"""
import math
import hashlib
from lxml import etree as E
from .penb_exchange import NS
from . import construction_inputs


def catalog_layers(root, target, identifier, construction):
    """Project the explicitly selected catalog, without inventing layer values.

    The immutable source XML and its old material records remain intact. Only
    this export's current construction links point to the selected source rows.
    In particular a changed wall type must not keep a previous wall's layers.
    """
    layers = construction.get('layers')
    if not layers:
        return
    for link in target.findall(f'{{{NS}}}LayerId'):
        target.remove(link)
    for index, row in enumerate(layers):
        suffix = hashlib.sha256(f'{identifier}:{index}'.encode()).hexdigest()[:20]
        layer_id, material_id = 'rebuild_layer_' + suffix, 'rebuild_material_' + suffix
        # Refresh is deterministic even if called on a previous working export.
        for tag, id_ in (('Layer', layer_id), ('Material', material_id)):
            for old in root.findall(f'{{{NS}}}{tag}[@id="{id_}"]'):
                root.remove(old)
        layer = E.SubElement(root, f'{{{NS}}}Layer', id=layer_id)
        E.SubElement(layer, f'{{{NS}}}Name').text = row['name']
        E.SubElement(layer, f'{{{NS}}}MaterialId', materialIdRef=material_id)
        material = E.SubElement(root, f'{{{NS}}}Material', id=material_id)
        E.SubElement(material, f'{{{NS}}}Name').text = row['name']
        E.SubElement(material, f'{{{NS}}}Description').text = construction['note']
        for field, key, unit in (
            ('Thickness', 'thickness_m', 'Meters'),
            ('Conductivity', 'lambda_w_mk', 'WPerMeterK'),
            ('Density', 'rho_kg_m3', 'KgPerCubicM'),
            ('SpecificHeat', 'c_j_kgk', 'JPerKgK'),
        ):
            value = row.get(key)
            if value is not None:
                if not math.isfinite(value) or value <= 0:
                    raise ValueError('Neplatná zdrojová vlastnost vrstvy.')
                E.SubElement(material, f'{{{NS}}}{field}', unit=unit).text = format(value, '.12g')
        E.SubElement(target, f'{{{NS}}}LayerId', layerIdRef=layer_id)


def refresh(doc, root):
    by = {n.get('id'): n for n in root.iter() if n.get('id')}
    result = {}
    source_hash = doc.zoning['gbxml_geometry']['export_sha256']
    zero_capacity = set()

    def write(identifier, field, value, basis, source):
        target = by.get(identifier)
        if target is None or target.tag not in (f'{{{NS}}}Construction', f'{{{NS}}}WindowType'):
            return
        if field == 'SolarHeatGainCoeff' and target.tag != f'{{{NS}}}WindowType':
            return
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError('Neplatná zdrojová tepelná vlastnost.')
        if not (0 < value <= 100 if field == 'U-value' else 0 <= value <= 1):
            raise ValueError('Tepelná vlastnost je mimo rozsah.')
        node = target.find(f'{{{NS}}}{field}')
        if node is None:
            node = E.SubElement(target, f'{{{NS}}}{field}')
        node.set('unit', 'WPerSquareMeterK' if field == 'U-value' else 'Fraction')
        node.text = format(value, '.12g')
        desc = target.find(f'{{{NS}}}Description')
        if desc is None:
            desc = E.SubElement(target, f'{{{NS}}}Description')
        marker = '[REBUILD:estimated]' if basis == 'estimated' else '[REBUILD:documented]'
        desc.text = (desc.text or '') + f'\n{marker} {field}={value}; {source}'
        result.setdefault(identifier, {})[field] = dict(value=value, basis=basis, source=source)

    # Only explicitly selected, current-source PENB rows. Never use global
    # Settings, reference-building results or default material guesses.
    for item in (doc.penb or {}).get('inputs', []):
        if item.get('status') not in ('derived', 'documented') or source_hash not in item.get('source_note', ''):
            continue
        value = item.get('value') or {}
        rows = value.get('constructions', []) if item.get('key') == 'opaque' else value.get('types', []) if item.get('key') == 'openings' else []
        for row in rows:
            identifier = row.get('id', '')
            calculated = value.get('calculation', {}).get('constructions', {}).get(identifier, {})
            if calculated.get('capacity_j_m2k') == 0:
                zero_capacity.add('construction_' + identifier)
            candidates = [identifier, 'construction_' + identifier]
            for candidate in candidates:
                if row.get('u_w_m2k') is not None:
                    write(candidate, 'U-value', row['u_w_m2k'], 'estimated', f"Pracovní zadání PENB {item['key']}/{identifier}. {row.get('method', '')} {item.get('uncertainty', '')}")
                if row.get('g_value') is not None:
                    write(candidate, 'SolarHeatGainCoeff', row['g_value'], 'estimated', f"Pracovní zadání PENB {item['key']}/{identifier}; nejde o změřenou optickou vlastnost.")

    # The typed physical-part catalog takes precedence over a working PENB row.
    if doc.construction_inputs:
        stale = [i for i in construction_inputs.assess(doc)['issues'] if i['code'] in ('construction_assignment_stale', 'construction_source_stale', 'construction_model_state_mismatch')]
        if stale:
            raise ValueError('Před exportem obnovte zastaralá přiřazení konstrukcí.')
        for identifier, value in doc.construction_inputs['types'].items():
            target = by.get(identifier)
            if target is not None and target.tag == f'{{{NS}}}Construction':
                name = target.find(f'{{{NS}}}Name')
                if name is not None:
                    name.text = value['name']
                catalog_layers(root, target, identifier, value)
                if not value.get('layers') and value['kind'] == 'door' and identifier in zero_capacity and target.findall(f'{{{NS}}}LayerId'):
                    # Explicitly selected zero-capacity opening: retain its
                    # source inventory, but use an honest massless thermal
                    # equivalent instead of inventing steel/core thicknesses.
                    conv = construction_inputs.conversion(value)
                    if not conv['supported']:
                        raise ValueError('Nelze vytvořit tepelný ekvivalent výplně.')
                    for link in target.findall(f'{{{NS}}}LayerId'):
                        target.remove(link)
                    suffix = hashlib.sha256(identifier.encode()).hexdigest()[:20]
                    layer_id, material_id = 'rebuild_nomass_layer_' + suffix, 'rebuild_nomass_material_' + suffix
                    for tag, id_ in (('Layer', layer_id), ('Material', material_id)):
                        for old in root.findall(f'{{{NS}}}{tag}[@id="{id_}"]'):
                            root.remove(old)
                    layer = E.SubElement(root, f'{{{NS}}}Layer', id=layer_id)
                    E.SubElement(layer, f'{{{NS}}}Name').text = 'Bezhmotový výpočtový ekvivalent výplně'
                    E.SubElement(layer, f'{{{NS}}}MaterialId', materialIdRef=material_id)
                    mat = E.SubElement(root, f'{{{NS}}}Material', id=material_id)
                    E.SubElement(mat, f'{{{NS}}}Name').text = 'Bezhmotový výpočtový ekvivalent výplně'
                    E.SubElement(mat, f'{{{NS}}}Description').text = '[REBUILD:estimated] Výslovná nulová kapacita pracovního zadání PENB; R=1/U−Rsi−Rse. Jde o tepelný ekvivalent, nikoli změřenou skladbu plechu a izolace. ' + value['note']
                    E.SubElement(mat, f'{{{NS}}}R-value', unit='SquareMeterKPerW').text = format(conv['layer_resistance_m2k'], '.12g')
                    E.SubElement(target, f'{{{NS}}}LayerId', layerIdRef=layer_id)
            if value.get('u_w_m2k') is not None:
                write(identifier, 'U-value', value['u_w_m2k'], value['u_basis'], value['note'])
                if value['kind'] == 'window' and identifier.startswith('construction_'):
                    write(identifier.removeprefix('construction_'), 'U-value', value['u_w_m2k'], value['u_basis'], value['note'])

    # A material annotation requires an explicit construction binding. Do not
    # transfer one room's brick assumption to floors, stairs or other walls.
    workspace = (doc.reconstruction or {}).get('drawing_workspace') or {}
    for feature in workspace.get('features', []):
        props = feature.get('properties', {})
        identifier = props.get('additional', {}).get('gbxml_construction_id')
        target = by.get(identifier)
        if target is None or target.tag not in (f'{{{NS}}}Construction', f'{{{NS}}}WindowType') or not props.get('material'):
            continue
        name = target.find(f'{{{NS}}}Name')
        if name is not None:
            name.text = props['material']
        desc = target.find(f'{{{NS}}}Description')
        if desc is None:
            desc = E.SubElement(target, f'{{{NS}}}Description')
        desc.text = (desc.text or '') + '\nMateriál (' + props['basis'] + '): ' + props['source_note']
    return result
