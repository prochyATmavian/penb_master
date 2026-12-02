"""A disabled heating schedule is not the source room's thermal boundary."""
import pytest

from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


@pytest.mark.parametrize('role,heating_enabled,expected_unconditioned', [
    ('conditioned', True, False),
    ('conditioned', False, False),
    ('unconditioned', False, True),
])
def test_compiler_preserves_source_thermal_role_separately_from_heating_control(
        role, heating_enabled, expected_unconditioned):
    doc = demo_document('SYNTHETIC explicit thermal-role transfer')
    room = doc.rooms[1]
    room.thermal_role = role
    cfg = candidate(doc)
    cfg.zones[room.id].heating_enabled = heating_enabled

    compiled = compile_project(doc, cfg)
    actual = next(z for z in compiled['actual'].zones if z.id == room.id)
    quantity = next(z for z in compiled['quantities'] if z['zone_id'] == room.id)

    assert actual.unconditioned is expected_unconditioned
    assert quantity['conditioned'] is (not expected_unconditioned)
    assert bool(actual.heating_capacity_w) is heating_enabled
    assert all(h.heating_enabled is heating_enabled for h in actual.hours)
    assert actual.floor_area_m2 == quantity['area_m2']
    assert len(actual.hours) == 8760 + 744
    assert doc.rooms[1].thermal_role == role
