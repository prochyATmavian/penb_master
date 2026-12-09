"""Transfer documented operands into the editable calculation draft."""

from . import comparison, facades, room_areas
from .engine import penb


VALUE_KEYS = sorted(
    (comparison.FACT_FIELDS.keys() | facades.EXTRA_FIELDS.keys())
    - {"proposed_pv_kwp"}
)
SURFACE_KINDS = list(comparison.ELEMENT_FIELDS)
ORIENTATIONS = list(comparison.ORIENTATIONS)
HEAT_SOURCES = {"gas": "gas", "electric": "electricity", "pump": "heat_pump"}
SUMMARY_SCOPE = {
    "purpose.reason": {"sale", "rent", "voluntary"},
    "purpose.state": {"existing_actual", "as_built"},
    "purpose.scope": {"whole_building"},
    "dhw.kind": {"central"},
    "heating.kind": {"district", "gas", "electric", "pump", "solid"},
    "ventilation.kind": {"natural", "extract", "mechanical"},
    "humidity.present": {"no"},
    "renewables.other": {"no"},
}


def needs_detail(resolved):
    return any(key in resolved and resolved[key] not in allowed
               for key, allowed in SUMMARY_SCOPE.items())


def choice_values(resolved):
    values = {}
    source = HEAT_SOURCES.get(resolved.get("heating.kind"))
    if source:
        values["carrier"] = source
    for key, target, allowed in [
        ("ventilation.kind", "vent_mode", SUMMARY_SCOPE["ventilation.kind"]),
        ("cooling.present", "cooling_mode", {"yes", "no"}),
        ("renewables.pv", "pv_mode", {"yes", "no"}),
    ]:
        if resolved.get(key) in allowed:
            values[target] = resolved[key]
    if resolved.get("renewables.pv") == "yes" and "renewables.pv_kwp" in resolved:
        values["installed_pv_kwp"] = resolved["renewables.pv_kwp"]
    return values


def unanimous(items):
    distinct = {penb.digest(item): item for item in items}
    return next(iter(distinct.values())) if len(distinct) == 1 else None


def seed(extraction, resolved):
    pages = extraction["pages"]
    values = choice_values(resolved)
    state = "proposed" if resolved.get("purpose.state") == "proposed" else "existing"
    accepted_states = {"unspecified", state}
    data = [item for page in pages for item in page.get("calculation_values", [])
            if item["state"] in accepted_states]
    for key in VALUE_KEYS:
        value = unanimous(float(item["value"]) for item in data if item["key"] == key)
        if value is not None:
            values[key] = value
    heated = unanimous(sorted(set(row["storeys"])) for page in pages
                       for row in page.get("heated_storeys", []) if row["state"] in accepted_states)
    takeoff = room_areas.from_drawings(pages, heated)
    if takeoff:
        values.setdefault("net_floor_area_m2", takeoff["net_floor_area_m2"])
        if abs(values["net_floor_area_m2"] - takeoff["net_floor_area_m2"]) <= 0.1:
            values["windowed_floor_fraction"] = takeoff["windowed_floor_fraction"]
    heights = {float(page["uniform_clear_height_m"]) for page in pages
               if page.get("uniform_clear_height_m") is not None}
    if "clear_height_m" in values:
        heights.add(values["clear_height_m"])
    if len(heights) == 1:
        values["clear_height_m"] = heights.pop()
    elif heights:
        values.pop("clear_height_m", None)

    elements = {}
    for kind in SURFACE_KINDS:
        schedules = [
            sorted(schedule["rows"], key=penb.digest)
            for page in pages
            for schedule in page.get("calculation_surfaces", [])
            if schedule["kind"] == kind and schedule["state"] in accepted_states
        ]
        rows = unanimous(schedules)
        if rows:
            elements[kind] = [dict(kind=kind, **row) for row in rows]
    return values, elements
