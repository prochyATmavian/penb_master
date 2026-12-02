"""Quantity-transfer acceptance, independent of backend PENB calculation."""
from copy import deepcopy
from pathlib import Path
import math
import xml.etree.ElementTree as E

import pytest

from integrations.deksoft.gbxml import export_gbxml, parse_gbxml, compare_gbxml, GeometryInputError, NS


def prepared():
    return dict(
        schema_version='rebuild.deksoft.geometry.v1', case_id='Případ Žďár & Brno', model_state='proposed',
        zones=[dict(id='Z1', name='Obytná zóna', condition_type='Heated', energy_reference_area_m2=80,
                    gross_volume_m3=216, source_ids=['PD-101'])],
        constructions=[dict(id='C1', name='Stěna <A>', mode='u_value', u_value_w_m2k=.25, source_ids=['SKL-01'])],
        window_types=[dict(id='W1', name='Trojsklo Ž', u_value_w_m2k=1.1, source_ids=['OK-01'])],
        surfaces=[dict(id='S1', name='Jižní fasáda', surface_type='ExteriorWall', construction_id='C1',
                       zone_ids=['Z1'], gross_area_m2=30, azimuth_deg_from_north=180, tilt_deg=90,
                       source_ids=['PD-POHLED'], openings=[dict(id='O1', name='Okno v jižní fasádě',
                       opening_type='OperableWindow', window_type_id='W1', area_m2=5, source_ids=['OK-01'])])],
    )


def test_quantity_profile_preserves_units_names_orientation_and_net_area():
    source = prepared()
    snapshot = deepcopy(source)
    result = export_gbxml(source)
    assert source == snapshot  # Transfer never mutates specialist inputs.
    xml, audit = result['xml'], result['manifest']
    root = E.fromstring(xml)
    assert root.get('version') == '7.03'
    assert root.get('lengthUnit') == 'Meters'
    assert 'Stěna &lt;A&gt;' in xml
    assert 'Případ Žďár &amp; Brno' in xml
    read = parse_gbxml(xml)
    assert read['zones'][0]['area_m2'] == 80
    assert read['zones'][0]['gross_volume_m3'] == 216
    assert read['constructions'][0]['u_value_w_m2k'] == .25
    surface = read['surfaces'][0]
    assert surface['azimuth_deg_from_north'] == 180  # gbXML North=0, South=180.
    assert surface['tilt_deg'] == 90
    assert surface['gross_area_m2'] == pytest.approx(30)
    assert surface['opaque_area_m2'] == pytest.approx(25)
    assert surface['openings'][0]['area_m2'] == pytest.approx(5)
    assert audit['provenance']['O1'] == ['OK-01']
    assert audit['usable_for_shading'] is False
    assert audit['vendor_import_verified'] is False
    assert audit['xsd_validated'] is False
    assert audit['content_verification']['matches'] is True


def test_u_only_profile_has_documented_empty_layer_and_reference_without_fake_material():
    # ÚVOD!C13 permits U-only; EXPORT!A406/A923 keep Layer/LayerId while
    # A407:A414 omit MaterialId rows when the material cells are empty.
    result = export_gbxml(prepared())
    root = E.fromstring(result['xml'])
    ns = {'g': NS}
    assert root.findall('g:Material', ns) == []
    layers = root.findall('g:Layer', ns)
    assert len(layers) == 1
    assert layers[0].get('id') == 'layer_C1'
    assert list(layers[0]) == []
    assert root.find('g:Construction/g:LayerId', ns).get('layerIdRef') == 'layer_C1'
    assert result['manifest']['quantities']['layers'] == [dict(id='layer_C1', material_ids_from_exterior=[])]


def test_material_layer_order_u_and_permeance_follow_published_template():
    p = prepared()
    p['materials'] = [
        dict(id='EPS', name='EPS', thickness_m=.16, conductivity_w_mk=.032, density_kg_m3=15,
             specific_heat_j_kgk=1450, mu=30, source_ids=['SKL-01']),
        dict(id='BRICK', name='Cihla', thickness_m=.3, conductivity_w_mk=.6, density_kg_m3=1500,
             specific_heat_j_kgk=1000, mu=7, source_ids=['SKL-01']),
    ]
    p['constructions'][0].update(mode='assembly', material_ids_from_exterior=['EPS', 'BRICK'])
    result = export_gbxml(p)
    read = result['manifest']['quantities']
    assert read['constructions'][0]['u_value_w_m2k'] == .25
    assert read['layers'][0]['material_ids_from_exterior'] == ['EPS', 'BRICK']
    eps = read['materials'][0]
    assert eps['thickness_m'] == .16
    assert eps['density_kg_m3'] == 15
    assert eps['specific_heat_j_kgk'] == 1450
    assert eps['permeance_perm_si'] == pytest.approx(2e-10/(30*.16))
    assert 'E-' not in result['xml']  # XSD xs:decimal lexical form.


def test_shared_partition_is_emitted_once_and_references_both_zones():
    p = prepared()
    p['zones'].append(dict(id='Z2', name='Chodba', condition_type='Heated', external_floor_area_m2=20,
                           gross_volume_m3=54, source_ids=['PD-101']))
    p['surfaces'][0].update(surface_type='InteriorWall', zone_ids=['Z1', 'Z2'])
    read = export_gbxml(p)['manifest']['quantities']
    assert len(read['zones']) == 2
    assert len(read['surfaces']) == 1
    assert read['surfaces'][0]['zone_ids'] == ['Z1', 'Z2']
    assert read['surfaces'][0]['opaque_area_m2'] == pytest.approx(25)


def test_unconditioned_area_is_not_misrepresented_as_energy_reference_area():
    p = prepared()
    z = p['zones'][0]
    z['condition_type'] = 'Unconditioned'
    with pytest.raises(GeometryInputError, match='not energy reference area'):
        export_gbxml(p)
    z['external_floor_area_m2'] = z.pop('energy_reference_area_m2')
    read = export_gbxml(p)['manifest']['quantities']
    assert read['zones'][0]['condition_type'] == 'Unconditioned'


def test_location_does_not_copy_reversed_template_placeholder_coordinates():
    p = prepared()
    assert export_gbxml(p)['manifest']['quantities']['location'] is None
    p['location'] = dict(latitude_deg=49.3, longitude_deg=16.6, source_ids=['RUIAN-01'])
    assert export_gbxml(p)['manifest']['quantities']['location'] == dict(latitude_deg=49.3, longitude_deg=16.6)


def test_multiple_openings_preserve_all_areas_without_coincident_duplicate_polygons():
    p = prepared()
    p['surfaces'][0]['openings'].append(dict(id='O2', name='Druhé okno', opening_type='OperableWindow',
                                            window_type_id='W1', area_m2=7, source_ids=['OK-02']))
    result = export_gbxml(p)
    s = result['manifest']['quantities']['surfaces'][0]
    assert [o['area_m2'] for o in s['openings']] == pytest.approx([5, 7])
    assert s['opaque_area_m2'] == pytest.approx(18)
    ns = {'g': NS}
    xml = E.fromstring(result['xml'])
    openings = xml.findall('.//g:Opening', ns)
    polygons = [E.tostring(o.find('g:PlanarGeometry', ns)) for o in openings]
    assert polygons[0] != polygons[1]
    host_side = math.sqrt(30)
    for o in openings:
        for point in o.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint', ns):
            xyz = [float(c.text) for c in point]
            assert 0 <= xyz[0] <= host_side + 1e-9
            assert 0 <= xyz[2] <= host_side + 1e-9


@pytest.mark.parametrize('edit', [
    lambda p: p['zones'][0].pop('condition_type'),
    lambda p: p['surfaces'][0].update(gross_area_m2=4),
    lambda p: p['surfaces'][0].update(zone_ids=['MISSING']),
    lambda p: p['surfaces'][0].update(surface_type='InteriorWall'),
    lambda p: p['surfaces'][0].update(azimuth_deg_from_north=-180),
    lambda p: p['surfaces'][0].update(azimuth_deg_from_north=360),
    lambda p: p['surfaces'][0].update(tilt_deg=181),
    lambda p: p['surfaces'][0].update(gross_area_m2=True),
    lambda p: p['surfaces'][0].update(gross_area_m2='30'),
    lambda p: p['surfaces'][0].update(gross_area_m2=float('nan')),
    lambda p: p['constructions'][0].update(u_value_w_m2k=0),
    lambda p: p['constructions'][0].update(u_value_w_m2k=float('inf')),
    lambda p: p['window_types'][0].update(solar_transmittance=.5),
    lambda p: p['surfaces'][0]['openings'].append(deepcopy(p['surfaces'][0]['openings'][0])),
    lambda p: p['surfaces'][0]['openings'][0].update(window_type_id='missing'),
    lambda p: p['surfaces'][0]['openings'][0].update(model_state='existing'),
    lambda p: p['zones'][0].update(model_state='existing'),
    lambda p: p['constructions'][0].update(mode='assembly', material_ids_from_exterior=['unknown']),
    lambda p: p['zones'][0].update(source_ids=[]),
    lambda p: p['zones'][0].update(id='id with spaces'),
    lambda p: p['zones'][0].update(name='text\x00invalid'),
    lambda p: p['zones'][0].update(condition_type={}),
    lambda p: p['surfaces'][0].update(surface_type=[]),
    lambda p: p['surfaces'][0].update(construction_id=[]),
    lambda p: p['surfaces'][0]['openings'][0].update(opening_type={}),
    lambda p: p['zones'][0].update(id='campus_export'),
    lambda p: p.update(unknown_vendor_field=1),
])
def test_invalid_or_unsupported_inputs_block_before_transfer(edit):
    p = prepared(); edit(p)
    with pytest.raises(GeometryInputError):
        export_gbxml(p)


def test_readback_rejects_dangling_references_unsupported_units_and_entities():
    xml = export_gbxml(prepared())['xml']
    for tampered in [xml.replace('spaceIdRef="Z1"', 'spaceIdRef="no-zone"'),
                     xml.replace('lengthUnit="Meters"', 'lengthUnit="Feet"'),
                     xml.replace('<gbXML', '<!DOCTYPE gbXML [<!ENTITY leak SYSTEM "file:///etc/passwd">]><gbXML')]:
        with pytest.raises(GeometryInputError):
            parse_gbxml(tampered)


def test_numeric_content_comparison_catches_valid_xml_with_wrong_saved_values():
    p = prepared(); xml = export_gbxml(p)['xml']
    # This remains well formed with valid IDs, but has the wrong volume and U.
    wrong = xml.replace('<Volume>216</Volume>', '<Volume>612</Volume>').replace('>0.25</', '>0.75</')
    assert parse_gbxml(wrong)['zones'][0]['gross_volume_m3'] == 612
    check = compare_gbxml(p, wrong)
    assert check['matches'] is False
    assert {e['path'] for e in check['mismatches']} == {'Z1.gross_volume_m3', 'C1.u_value_w_m2k'}


def test_readback_accepts_the_unchanged_official_cached_export_as_independent_fixture():
    source = Path(__file__).resolve().parent / 'fixtures/deksoft/official-cached-gbxml-v1.2.xml'
    assert source.is_file()
    r = parse_gbxml(source.read_bytes())
    assert r['zones'][0]['area_m2'] == 100
    assert r['zones'][0]['gross_volume_m3'] == 300
    assert r['surfaces'][0]['gross_area_m2'] == pytest.approx(30)
    assert r['surfaces'][0]['opaque_area_m2'] == pytest.approx(20)
    assert r['surfaces'][0]['azimuth_deg_from_north'] == 225
    assert r['window_types'][0]['u_value_w_m2k'] == 1.2
    assert r['layers'][0]['material_ids_from_exterior'] == ['mat3', 'mat1', 'mat2']
