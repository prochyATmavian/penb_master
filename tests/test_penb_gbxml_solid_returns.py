import pytest

from backend.penb_gbxml_exchange import _solid_returns


def subdivide(allocation, **overrides):
    surface=dict(source_surface='fragment', boundary='Adiabatic', opening_area_m2=0,
                 space_ids=['room1'], gross_area_m2=1, opaque_area_m2=1)
    surface.update(overrides)
    source=dict(export_sha256='a'*64,solid_interstorey=dict(analytical_source_sha256='a'*64,
                                                           included_in_room_air_volume=False))
    return _solid_returns([surface], source, dict(solid_returns=allocation), {'A':'room1','B':'room2','C':'room3'})


def test_split_has_conservative_unique_contacts():
    rows=subdivide({'fragment':{'C':.25,'B':.75}})
    assert [r['space_ids'] for r in rows] == [['room1','room2'],['room1','room3']]
    assert len({r['source_surface'] for r in rows})==2
    assert sum(r['opaque_area_m2'] for r in rows)==1
    assert all(r['boundary']=='Surface' and r['estimated'] for r in rows)


@pytest.mark.parametrize('allocation', [
    {'fragment':{'A':1}}, {'fragment':{'B':.8}}, {'unknown':{'B':1}}, {'fragment':{'Z':1}},
])
def test_invalid_allocation_is_rejected(allocation):
    with pytest.raises(ValueError):
        subdivide(allocation)


def test_external_area_cannot_be_converted_to_solid_contact():
    with pytest.raises(ValueError):
        subdivide({'fragment':{'B':1}}, boundary='Outdoors')
