from types import SimpleNamespace

from backend.penb_mixed_boundary_area import report_fields, reporting_area


def test_indirectly_heated_hall_and_partition_counted_once():
    zones = [{'zone_id': 'hall', 'conditioned': True}, {'zone_id': 'stairs', 'conditioned': False}]
    def face(ids, boundary, area, construction):
        return dict(space_ids=ids, boundary=boundary, gross_area_m2=area, construction=construction)
    surfaces = [face(['hall'], 'Ground', 4, 'floor'), face(['stairs'], 'Outdoors', 8, 'wall'),
                face(['hall', 'stairs'], 'Surface', 6, 'internal'), face(['hall', 'stairs'], 'Surface', 2, 'open-passage')]
    compiled = dict(quantities=zones, geometry_audit=dict(surfaces=surfaces, xml_sha256='a' * 64),
        envelope=[dict(id='floor', construction='floor', zone_id='hall', boundary='Ground', area_m2=4)],
        actual=SimpleNamespace(partitions=[SimpleNamespace(id='p', zone_a='stairs', zone_b='hall', area_m2=6)]),
        partition_constructions={'p':'wall'})
    inventory = report_fields(compiled)['mixed_boundary_area']
    assert reporting_area(inventory,'source_m2') == reporting_area(inventory,'thermal_elements_m2') == 10
    surfaces[2]['gross_area_m2'] = 8
    assert 'mixed_boundary_area_error' in report_fields(compiled)
