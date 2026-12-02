"""The existing independent recurrence must reject new thermal operands."""
import pytest

from backend import epb_building, penb_multizone_thermal_acceptance as acceptance
from test_epb_building import analytic_case


@pytest.mark.parametrize(('location', 'port', 'code'), [
    ('building', 'surface_boundary_iteration', 'strict_none_building_port'),
    ('building', 'operative_bridge_links', 'strict_none_building_port'),
    ('zone', 'temperature_control', 'strict_none_zone_port'),
    ('zone', 'signed_room_system_heat', 'strict_none_zone_port'),
    ('zone', 'active_ground_airflow_seed', 'strict_none_zone_port'),
    ('surface', 'thermal_shutter', 'strict_none_surface_port'),
])
def test_typed_domain_rejects_new_kernel_operands_before_prediction(monkeypatch, location, port, code):
    case = analytic_case()
    # A caller can update a typed Pydantic object without revalidation.
    # This boundary must reject the non-None value even in that scenario.
    if location == 'building':
        case = case.model_copy(update={port: object()})
    elif location == 'zone':
        case.zones[0] = case.zones[0].model_copy(update={port: object()})
    else:
        case.zones[0].surfaces.append(epb_building.Surface.model_construct(**{port: object()}))
    def forbidden(_raw):
        pytest.fail('Unmodeled thermal operands must not reach the independent domain or predictor.')
    monkeypatch.setattr(acceptance.equations, 'validate_domain', forbidden)
    with pytest.raises(acceptance.equations.Rejected) as rejected:
        acceptance._typed(case)
    assert rejected.value.code == code
    assert rejected.value.detail == port


def test_current_sources_are_reviewed_and_unknown_numeric_source_fails_closed(monkeypatch):
    from pathlib import Path

    assert acceptance._sources()['source_files'] == len(acceptance.SOURCE_PINS)
    target = Path(epb_building.__file__).with_name('penb_signed_room_heat.py').resolve()
    original_read = Path.read_bytes

    def altered(path):
        data = original_read(path)
        return data + b'\n# changed source\n' if path.resolve() == target else data

    monkeypatch.setattr(Path, 'read_bytes', altered)
    with pytest.raises(acceptance.equations.Rejected) as rejected:
        acceptance._sources()
    assert rejected.value.code == 'unreviewed_numeric_source'
    assert rejected.value.detail == [target.name]
