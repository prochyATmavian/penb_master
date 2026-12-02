"""Prepared geometry -> DEKSOFT's published spreadsheet gbXML 7.03 profile.

The public spreadsheet v1.2 explicitly permits copying EXPORT column A into
an XML file with macros disabled. This module emits that documented quantity
transfer, not a reconstructed physical 3D model or a complete vendor project.
It never reads/decodes a DKP file, calls the vendor, or chooses PENB methods.
"""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET

NS = 'http://www.gbxml.org/schema'
SCHEMA_VERSION = 'rebuild.deksoft.geometry.v1'
TEMPLATE_URL = 'https://deksoft.eu/cms-document/get?id=728&response=download'
TEMPLATE_SHA256 = 'fe75ed83691a7c6b80185e1032e637aa96043e86021cb38ca6df275708d6e001'
SURFACE_TYPES = frozenset(['ExteriorWall', 'Roof', 'ExposedFloor', 'UndergroundWall',
                           'SlabOnGrade', 'InteriorWall', 'InteriorFloor', 'Ceiling'])
INTERNAL_TYPES = frozenset(['InteriorWall', 'InteriorFloor', 'Ceiling'])
OPENING_TYPES = frozenset(['OperableWindow', 'OperableSkylight', 'NonSlidingDoor'])
CONDITION_TYPES = frozenset(['Heated', 'Unconditioned', 'HeatedAndCooled', 'Cooled'])
LIMITS = dict(materials=50, constructions=50, window_types=30, zones=20, surfaces=150,
              materials_per_construction=8)


class GeometryInputError(ValueError):
    """Prepared quantity data cannot be transferred without a silent assumption."""


def _hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _fields(obj, required, optional=(), path='input'):
    if not isinstance(obj, dict):
        raise GeometryInputError(path + ' must be an object.')
    if not all(isinstance(key, str) for key in obj):
        raise GeometryInputError(path + ' must contain string keys.')
    missing, extra = set(required) - obj.keys(), obj.keys() - set(required) - set(optional)
    if missing or extra:
        raise GeometryInputError(f'{path}: missing={sorted(missing)}, unsupported={sorted(extra)}')


def _text(value, path):
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        raise GeometryInputError(path + ' must be nonempty text.')
    # XML 1.0 does not permit control characters even inside escaped text.
    if any((ord(c) < 32 and c not in '\t\r\n') or 0xD800 <= ord(c) <= 0xDFFF
           or ord(c) in [0xFFFE, 0xFFFF] for c in value):
        raise GeometryInputError(path + ' contains an XML control character.')
    return value


def _number(value, path, *, positive=False, low=None, high=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise GeometryInputError(path + ' must be a finite JSON number in its declared SI unit.')
    if positive and value <= 0 or low is not None and value < low or high is not None and value > high:
        raise GeometryInputError(path + ' is outside the supported range.')
    return float(value)


def _ids(value, path, minimum=1, allow_repeated=False):
    if not isinstance(value, list) or len(value) < minimum or not all(isinstance(x, str) and x for x in value):
        raise GeometryInputError(path + ' must list explicit identifiers.')
    if not allow_repeated and len(set(value)) != len(value):
        raise GeometryInputError(path + ' contains duplicate identifiers.')


def validate_geometry(data):
    """Validate the bounded spreadsheet transfer profile without filling defaults.

    All measured quantities carry their units in the key. A source reference
    labels provenance only; this function does not independently verify it.
    Unconditioned zones use external_floor_area_m2, not energy reference area.
    """
    _fields(data, ['schema_version', 'case_id', 'model_state', 'zones', 'constructions',
                   'window_types', 'surfaces'], ['materials', 'location'])
    if data['schema_version'] != SCHEMA_VERSION:
        raise GeometryInputError('Unsupported geometry schema_version.')
    _text(data['case_id'], 'case_id')
    if data['model_state'] not in ['existing', 'proposed']:
        raise GeometryInputError('model_state must explicitly be existing or proposed.')
    result = deepcopy(data)
    result.setdefault('materials', [])  # No material values are invented in U-only mode.
    known = {'campus_export', 'building_export'}
    for group in ['materials', 'constructions', 'window_types', 'zones', 'surfaces']:
        items = result[group]
        if not isinstance(items, list) or len(items) > LIMITS[group]:
            raise GeometryInputError(f'{group} exceeds the documented spreadsheet profile limit.')
        if group in ['constructions', 'zones', 'surfaces'] and not items:
            raise GeometryInputError(group + ' must not be empty.')
        for index, obj in enumerate(items):
            if not isinstance(obj, dict):
                raise GeometryInputError(f'{group}[{index}] must be an object.')
            ident = obj.get('id')
            if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*', ident):
                raise GeometryInputError(f'{group}[{index}].id must be an unambiguous XML identifier.')
            if ident in known:
                raise GeometryInputError('Duplicate XML identifier: ' + ident)
            known.add(ident)
            _text(obj.get('name'), ident + '.name')
            _ids(obj.get('source_ids'), ident + '.source_ids')
            if 'model_state' in obj and obj['model_state'] != result['model_state']:
                raise GeometryInputError('Mixed assessment states at ' + ident)

    materials = {x['id']: x for x in result['materials']}
    for m in materials.values():
        _fields(m, ['id', 'name', 'thickness_m', 'conductivity_w_mk', 'density_kg_m3',
                    'specific_heat_j_kgk', 'source_ids'], ['mu', 'model_state'], m['id'])
        for key in ['thickness_m', 'conductivity_w_mk', 'density_kg_m3', 'specific_heat_j_kgk']:
            _number(m[key], m['id'] + '.' + key, positive=True)
        if 'mu' in m:
            _number(m['mu'], m['id'] + '.mu', positive=True)
    for c in result['constructions']:
        _fields(c, ['id', 'name', 'mode', 'u_value_w_m2k', 'source_ids'],
                ['material_ids_from_exterior', 'model_state'], c['id'])
        _number(c['u_value_w_m2k'], c['id'] + '.u_value_w_m2k', positive=True)
        if c['mode'] not in ['u_value', 'assembly']:
            raise GeometryInputError('Unsupported construction mode: ' + str(c['mode']))
        ids = c.get('material_ids_from_exterior')
        if c['mode'] == 'u_value' and ids:
            raise GeometryInputError(c['id'] + ': U-only mode cannot silently import an assembly.')
        if c['mode'] == 'assembly':
            _ids(ids, c['id'] + '.material_ids_from_exterior', allow_repeated=True)
            if len(ids) > LIMITS['materials_per_construction'] or not set(ids) <= materials.keys():
                raise GeometryInputError(c['id'] + ': missing material or too many layers.')
        layer_id = 'layer_' + c['id']
        if layer_id in known:
            raise GeometryInputError('Generated layer identifier collides with input: ' + layer_id)
        known.add(layer_id)
    for w in result['window_types']:
        _fields(w, ['id', 'name', 'u_value_w_m2k', 'source_ids'], ['model_state'], w['id'])
        _number(w['u_value_w_m2k'], w['id'] + '.u_value_w_m2k', positive=True)
    for z in result['zones']:
        _fields(z, ['id', 'name', 'condition_type', 'gross_volume_m3', 'source_ids'],
                ['energy_reference_area_m2', 'external_floor_area_m2', 'model_state'], z['id'])
        if not isinstance(z['condition_type'], str) or z['condition_type'] not in CONDITION_TYPES:
            raise GeometryInputError('Unsupported condition_type at ' + z['id'])
        area_keys = set(z) & {'energy_reference_area_m2', 'external_floor_area_m2'}
        if len(area_keys) != 1:
            raise GeometryInputError(z['id'] + ': provide exactly one explicit external area basis.')
        if z['condition_type'] == 'Unconditioned' and 'energy_reference_area_m2' in area_keys:
            raise GeometryInputError(z['id'] + ': unconditioned floor area is not energy reference area.')
        _number(z[next(iter(area_keys))], z['id'] + '.area_m2', positive=True)
        _number(z['gross_volume_m3'], z['id'] + '.gross_volume_m3', positive=True)

    zone_ids = {x['id'] for x in result['zones']}
    construction_ids = {x['id'] for x in result['constructions']}
    window_ids = {x['id'] for x in result['window_types']}
    for s in result['surfaces']:
        _fields(s, ['id', 'name', 'surface_type', 'construction_id', 'zone_ids', 'gross_area_m2',
                    'azimuth_deg_from_north', 'tilt_deg', 'source_ids', 'openings'], ['model_state'], s['id'])
        if not isinstance(s['surface_type'], str) or s['surface_type'] not in SURFACE_TYPES:
            raise GeometryInputError('Unsupported surface_type at ' + s['id'])
        if not isinstance(s['construction_id'], str) or s['construction_id'] not in construction_ids:
            raise GeometryInputError('Dangling construction reference at ' + s['id'])
        _ids(s['zone_ids'], s['id'] + '.zone_ids')
        expected = 2 if s['surface_type'] in INTERNAL_TYPES else 1
        if len(s['zone_ids']) != expected or not set(s['zone_ids']) <= zone_ids:
            raise GeometryInputError(s['id'] + ': incorrect or dangling zone adjacency.')
        _number(s['gross_area_m2'], s['id'] + '.gross_area_m2', positive=True)
        _number(s['azimuth_deg_from_north'], s['id'] + '.azimuth_deg_from_north', low=0, high=360)
        if s['azimuth_deg_from_north'] == 360:
            raise GeometryInputError(s['id'] + ': use North=0, not an ambiguous 360 endpoint.')
        _number(s['tilt_deg'], s['id'] + '.tilt_deg', low=0, high=180)
        if not isinstance(s['openings'], list):
            raise GeometryInputError(s['id'] + '.openings must be a list.')
        for o in s['openings']:
            _fields(o, ['id', 'name', 'opening_type', 'window_type_id', 'area_m2', 'source_ids'],
                    ['model_state'], s['id'] + '.opening')
            ident = o['id']
            if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*', ident) or ident in known:
                raise GeometryInputError('Duplicate or invalid opening identifier: ' + str(ident))
            known.add(ident)
            _text(o['name'], ident + '.name')
            _ids(o['source_ids'], ident + '.source_ids')
            if 'model_state' in o and o['model_state'] != result['model_state']:
                raise GeometryInputError('Mixed assessment states at ' + ident)
            if not isinstance(o['opening_type'], str) or o['opening_type'] not in OPENING_TYPES or not isinstance(o['window_type_id'], str) or o['window_type_id'] not in window_ids:
                raise GeometryInputError('Unsupported opening or dangling window type at ' + ident)
            _number(o['area_m2'], ident + '.area_m2', positive=True)
        if sum(o['area_m2'] for o in s['openings']) > s['gross_area_m2'] + 1e-9:
            raise GeometryInputError(s['id'] + ': openings exceed the GROSS host area.')
    if 'location' in result:
        loc = result['location']
        _fields(loc, ['latitude_deg', 'longitude_deg', 'source_ids'], [], 'location')
        _number(loc['latitude_deg'], 'latitude_deg', low=-90, high=90)
        _number(loc['longitude_deg'], 'longitude_deg', low=-180, high=180)
        _ids(loc['source_ids'], 'location.source_ids')
    return result


def _decimal(value):
    return format(Decimal(str(value)), 'f')  # gbXML decimals must not use E notation.


def _node(parent, name, value=None, **attributes):
    child = ET.SubElement(parent, '{' + NS + '}' + name, {k: str(v) for k, v in attributes.items()})
    if value is not None:
        child.text = str(value)
    return child


def _point(parent, xyz):
    point = _node(parent, 'CartesianPoint')
    for v in xyz:
        _node(point, 'Coordinate', _decimal(v))


def _quantity_rectangle(parent, width, height, y, z=0):
    loop = _node(_node(parent, 'PlanarGeometry'), 'PolyLoop')
    for point in [(0, y, z + height), (0, y, z), (width, y, z), (width, y, z + height)]:
        _point(loop, point)


def export_gbxml(data):
    """Return XML and a content-transfer manifest; vendor import remains unverified."""
    d = validate_geometry(data)
    ET.register_namespace('', NS)
    root = ET.Element('{' + NS + '}gbXML', dict(useSIUnitsForResults='true', temperatureUnit='C',
                      lengthUnit='Meters', areaUnit='SquareMeters', volumeUnit='CubicMeters', version='7.03'))
    for m in d['materials']:
        el = _node(root, 'Material', id=m['id'])
        _node(el, 'Thickness', _decimal(m['thickness_m']), unit='Meters')
        _node(el, 'Name', m['name'])
        for tag, key, unit in [('Conductivity', 'conductivity_w_mk', 'WPerMeterK'),
                               ('Density', 'density_kg_m3', 'KgPerCubicM'),
                               ('SpecificHeat', 'specific_heat_j_kgk', 'JPerKgK')]:
            _node(el, tag, _decimal(m[key]), unit=unit)
        if 'mu' in m:
            _node(el, 'Permeance', _decimal(Decimal('0.0000000002') / (Decimal(str(m['mu'])) * Decimal(str(m['thickness_m'])))), unit='PermSI')
    for c in d['constructions']:
        # The official workbook supports U-only input (ÚVOD!C13), but still
        # emits a Layer and LayerId (EXPORT!A406/A923). With no material rows,
        # that Layer is empty; no fictitious material is introduced.
        layer = _node(root, 'Layer', id='layer_' + c['id'])
        for mat in c.get('material_ids_from_exterior', []):
            _node(layer, 'MaterialId', materialIdRef=mat)
    for c in d['constructions']:
        el = _node(root, 'Construction', id=c['id'])
        _node(el, 'Name', c['name'])
        _node(el, 'U-value', _decimal(c['u_value_w_m2k']), unit='WPerSquareMeterK')
        _node(el, 'LayerId', layerIdRef='layer_' + c['id'])
    for w in d['window_types']:
        el = _node(root, 'WindowType', id=w['id'])
        _node(el, 'Name', w['name'])
        _node(el, 'U-value', _decimal(w['u_value_w_m2k']), unit='WPerSquareMeterK')
    campus = _node(root, 'Campus', id='campus_export')
    loc = _node(campus, 'Location')
    _node(loc, 'Name', d['case_id'])
    if 'location' in d:
        _node(loc, 'Longitude', _decimal(d['location']['longitude_deg']))
        _node(loc, 'Latitude', _decimal(d['location']['latitude_deg']))
    _node(loc, 'CADModelAzimuth', '0')  # All exported azimuths are already absolute from North.
    building = _node(campus, 'Building', id='building_export')
    _node(building, 'Name', d['case_id'])
    _node(building, 'Description', 'Assessment state: ' + d['model_state'] + '; quantity transfer only; not physical shading geometry.')
    for z in d['zones']:
        space = _node(building, 'Space', id=z['id'], conditionType=z['condition_type'])
        _node(space, 'Name', z['name'])
        _node(space, 'Area', _decimal(z.get('energy_reference_area_m2', z.get('external_floor_area_m2'))))
        _node(space, 'Volume', _decimal(z['gross_volume_m3']))
    for index, s in enumerate(d['surfaces'], 1):
        el = _node(campus, 'Surface', id=s['id'], surfaceType=s['surface_type'], constructionIdRef=s['construction_id'])
        _node(el, 'Name', s['name'])
        for zone in s['zone_ids']:
            _node(el, 'AdjacentSpaceId', spaceIdRef=zone)
        y = index / 10
        side = math.sqrt(s['gross_area_m2'])
        rect = _node(el, 'RectangularGeometry')
        _node(rect, 'Azimuth', _decimal(s['azimuth_deg_from_north']))
        _point(rect, [0, y, 0])
        _node(rect, 'Tilt', _decimal(s['tilt_deg']))
        _node(rect, 'Width', _decimal(side)); _node(rect, 'Height', _decimal(side))
        _quantity_rectangle(el, side, side, y)
        opening_offset = 0
        for o in s['openings']:
            opening = _node(el, 'Opening', id=o['id'], openingType=o['opening_type'], windowTypeIdRef=o['window_type_id'])
            _node(opening, 'Name', o['name'])
            rect = _node(opening, 'RectangularGeometry')
            # One opening follows the published square example exactly. For
            # several openings, nonoverlapping area-equivalent strips prevent
            # their being mistaken for duplicate coincident geometry on import.
            width = side if len(s['openings']) > 1 else math.sqrt(o['area_m2'])
            height = o['area_m2'] / width
            _point(rect, [0, y, opening_offset])
            _node(rect, 'Width', _decimal(width)); _node(rect, 'Height', _decimal(height))
            _quantity_rectangle(opening, width, height, y, opening_offset)
            opening_offset += height
    ET.indent(root, space='  ')
    xml = ET.tostring(root, encoding='utf-8', xml_declaration=True).decode('utf-8')
    readback = parse_gbxml(xml)
    content_check = compare_gbxml(d, xml)
    if not content_check['matches']:
        raise GeometryInputError('Generated interchange does not match prepared inputs: ' + str(content_check['mismatches']))
    # No vendor or standards result can be inferred from structural readback.
    manifest = dict(schema_version='rebuild.deksoft.geometry-transfer/v1', case_id=d['case_id'],
                    model_state=d['model_state'], prepared_sha256=_hash(data),
                    xml_sha256=hashlib.sha256(xml.encode()).hexdigest(),
                    official_template=dict(url=TEMPLATE_URL, sha256=TEMPLATE_SHA256, version='1.2'),
                    xml_profile='gbXML 7.03 as used by the official quantity spreadsheet',
                    xml_well_formed=True, xsd_validated=False, vendor_import_verified=False,
                    geometry_representation='area_equivalent_rectangles_not_physical_3d',
                    usable_for_shading=False, exposed_to_sun_policy='must_be_reviewed_in_vendor',
                    content_verification=content_check,
                    quantities=readback, provenance={x['id']: x['source_ids'] for group in ['materials', 'constructions', 'window_types', 'zones', 'surfaces'] for x in d[group]},
                    requires_ui_review=['usage_profiles_and_thermal_conditioning', 'all_technical_systems',
                                        'solar_glazing_frame_and_shading_parameters', 'thermal_bridges',
                                        'ground_and_unheated_boundaries', 'reference_methods_and_Czech_national_choices'],
                    scope='Quantity/assembly/U transfer only; no full PENB, DKP, vendor calculation, or normative acceptance.')
    for surface in d['surfaces']:
        for opening in surface['openings']:
            manifest['provenance'][opening['id']] = opening['source_ids']
    return dict(xml=xml, manifest=manifest)


def compare_gbxml(data, xml):
    """Compare the independently parsed XML quantities with prepared inputs.

    Tolerance covers square-root coordinate representation only, not uncertainty
    in measurements, missing inputs, saved vendor state or calculation parity.
    """
    d = validate_geometry(data)
    r = parse_gbxml(xml)
    errors = []
    count = 0
    def equal(path, expected, actual):
        nonlocal count
        count += 1
        if isinstance(expected, (int, float)) and not isinstance(expected, bool):
            match = isinstance(actual, (int, float)) and math.isclose(expected, actual, rel_tol=1e-12, abs_tol=1e-9)
        else:
            match = expected == actual
        if not match:
            errors.append(dict(path=path, expected=expected, actual=actual))
    for group in ['zones', 'constructions', 'window_types', 'materials', 'surfaces']:
        expected = {x['id']: x for x in d[group]}
        actual = {x['id']: x for x in r[group]}
        equal(group + '.ids', sorted(expected), sorted(actual))
        for ident, src in expected.items():
            if ident not in actual:
                continue
            saved = actual[ident]
            equal(group + '.' + ident + '.name', src['name'], saved['name'])
            if group == 'zones':
                equal(ident + '.area_m2', src.get('energy_reference_area_m2', src.get('external_floor_area_m2')), saved['area_m2'])
                equal(ident + '.gross_volume_m3', src['gross_volume_m3'], saved['gross_volume_m3'])
                equal(ident + '.condition_type', src['condition_type'], saved['condition_type'])
            elif group in ['constructions', 'window_types']:
                equal(ident + '.u_value_w_m2k', src['u_value_w_m2k'], saved['u_value_w_m2k'])
                if group == 'constructions':
                    equal(ident + '.layer_id', 'layer_' + ident, saved['layer_id'])
            elif group == 'materials':
                for key in ['thickness_m', 'conductivity_w_mk', 'density_kg_m3', 'specific_heat_j_kgk']:
                    equal(ident + '.' + key, src[key], saved[key])
            elif group == 'surfaces':
                for key in ['surface_type', 'construction_id', 'zone_ids', 'gross_area_m2', 'azimuth_deg_from_north', 'tilt_deg']:
                    equal(ident + '.' + key, src[key], saved[key])
                expected_openings = {x['id']: x for x in src['openings']}
                actual_openings = {x['id']: x for x in saved['openings']}
                equal(ident + '.opening_ids', sorted(expected_openings), sorted(actual_openings))
                for oid, o in expected_openings.items():
                    if oid in actual_openings:
                        for key in ['name', 'opening_type', 'window_type_id', 'area_m2']:
                            equal(oid + '.' + key, o[key], actual_openings[oid][key])
    expected_layers = {('layer_' + c['id']): c.get('material_ids_from_exterior', []) for c in d['constructions']}
    equal('layers', expected_layers, {x['id']: x['material_ids_from_exterior'] for x in r['layers']})
    equal('location', {k: v for k, v in d['location'].items() if k != 'source_ids'} if 'location' in d else None, r['location'])
    return dict(matches=not errors, checks=count, mismatches=errors, relative_numeric_tolerance=1e-12,
                absolute_numeric_tolerance=1e-9, scope='interchange content only; no saved vendor readback or calculation')


def parse_gbxml(xml):
    """Read quantities from exported XML independently of source dict ordering.

    This verifies the interchange file, not the DEKSOFT account or saved DKP.
    """
    if not isinstance(xml, (str, bytes)) or len(xml) > 20_000_000:
        raise GeometryInputError('Expected bounded XML bytes or text.')
    raw = xml.encode() if isinstance(xml, str) else xml
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise GeometryInputError('DTD and external entities are not supported.')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise GeometryInputError('XML is not well formed.') from exc
    if root.tag != '{' + NS + '}gbXML' or root.get('version') != '7.03':
        raise GeometryInputError('Unexpected gbXML namespace or version.')
    for key, value in dict(lengthUnit='Meters', areaUnit='SquareMeters', volumeUnit='CubicMeters').items():
        if root.get(key) != value:
            raise GeometryInputError('Unsupported or missing gbXML unit: ' + key)
    ns = {'g': NS}
    def txt(el, tag):
        node = el.find('g:' + tag, ns)
        return node.text if node is not None else None
    def num(el, tag):
        try:
            value = float(txt(el, tag))
        except (TypeError, ValueError) as exc:
            raise GeometryInputError('Missing numerical XML value: ' + tag) from exc
        if not math.isfinite(value):
            raise GeometryInputError('Nonfinite XML value: ' + tag)
        return value
    ids = [el.get('id') for el in root.iter() if el.get('id')]
    if len(ids) != len(set(ids)):
        raise GeometryInputError('Duplicate XML identifiers.')
    for el in root.iter():
        for key, ref in el.attrib.items():
            if key.endswith('IdRef') and ref not in ids:
                raise GeometryInputError('Dangling XML reference: ' + ref)
    zones = [dict(id=z.get('id'), name=txt(z, 'Name'), condition_type=z.get('conditionType'),
                  area_m2=num(z, 'Area'), gross_volume_m3=num(z, 'Volume'))
             for z in root.findall('.//g:Space', ns)]
    constructions = [dict(id=c.get('id'), name=txt(c, 'Name'), u_value_w_m2k=num(c, 'U-value'),
                          layer_id=(c.find('g:LayerId', ns).get('layerIdRef') if c.find('g:LayerId', ns) is not None else None))
                     for c in root.findall('g:Construction', ns)]
    windows = [dict(id=w.get('id'), name=txt(w, 'Name'), u_value_w_m2k=num(w, 'U-value'))
               for w in root.findall('g:WindowType', ns)]
    materials = []
    for m in root.findall('g:Material', ns):
        materials.append(dict(id=m.get('id'), name=txt(m, 'Name'), thickness_m=num(m, 'Thickness'),
                              conductivity_w_mk=num(m, 'Conductivity'), density_kg_m3=num(m, 'Density'),
                              specific_heat_j_kgk=num(m, 'SpecificHeat'),
                              permeance_perm_si=(num(m, 'Permeance') if m.find('g:Permeance', ns) is not None else None)))
    layers = [dict(id=layer.get('id'), material_ids_from_exterior=[m.get('materialIdRef')
                    for m in layer.findall('g:MaterialId', ns)]) for layer in root.findall('g:Layer', ns)]
    surfaces = []
    for s in root.findall('.//g:Surface', ns):
        rect = s.find('g:RectangularGeometry', ns)
        if rect is None:
            raise GeometryInputError('Quantity profile requires RectangularGeometry.')
        gross = num(rect, 'Width') * num(rect, 'Height')
        openings = []
        for o in s.findall('g:Opening', ns):
            r = o.find('g:RectangularGeometry', ns)
            if r is None:
                raise GeometryInputError('Opening lacks RectangularGeometry.')
            openings.append(dict(id=o.get('id'), name=txt(o, 'Name'), window_type_id=o.get('windowTypeIdRef'),
                                 opening_type=o.get('openingType'), area_m2=num(r, 'Width') * num(r, 'Height')))
        net = gross - sum(o['area_m2'] for o in openings)
        if gross <= 0 or net < -1e-9:
            raise GeometryInputError('Invalid XML host/opening area.')
        surfaces.append(dict(id=s.get('id'), name=txt(s, 'Name'), surface_type=s.get('surfaceType'),
                             construction_id=s.get('constructionIdRef'),
                             zone_ids=[a.get('spaceIdRef') for a in s.findall('g:AdjacentSpaceId', ns)],
                             gross_area_m2=gross, opaque_area_m2=net, azimuth_deg_from_north=num(rect, 'Azimuth'),
                             tilt_deg=num(rect, 'Tilt'), openings=openings))
    loc = root.find('g:Campus/g:Location', ns)
    location = dict(latitude_deg=num(loc, 'Latitude'), longitude_deg=num(loc, 'Longitude')) if loc is not None and loc.find('g:Latitude', ns) is not None else None
    return dict(zones=zones, constructions=constructions, window_types=windows,
                materials=materials, layers=layers, location=location, surfaces=surfaces)
