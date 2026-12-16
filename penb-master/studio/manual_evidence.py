"""Transfer documented operands into the editable calculation draft."""

import re
import unicodedata

from . import branches, comparison, contract, facades, room_areas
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


def partial_address(facts):
    observations = facts.get("identity.address", [])
    if not observations or any(item["quality"] == "conflict" for item in observations):
        return None

    addresses = {}
    for item in observations:
        value = re.split(r"[.!?]\s+(?=(?:Budova je označena|Objekt je označen)\b)",
                         item["value"], maxsplit=1, flags=re.IGNORECASE)[0].strip().rstrip(".")
        key = tuple(re.findall(r"\w+", unicodedata.normalize("NFC", value).casefold()))
        if key:
            addresses.setdefault(key, value)
    if not addresses:
        return None
    longest = max(addresses, key=len)
    if all(longest[:len(key)] == key for key in addresses):
        return addresses[longest]
    return None


def source_facts(extraction):
    facts = []
    for key, entries in extraction["facts"].items():
        field = contract.INDEX.get(key)
        if not field or not entries:
            continue
        observations = {}
        for item in entries:
            value = (field["choices"] or {}).get(item["value"], item["value"])
            identity = (value, item["quality"])
            observations.setdefault(identity, dict(item, value=value))
        facts.append(dict(key=key, group=field["group"], label=field["label"],
                          observations=list(observations.values())))
    return facts


def floor_totals(pages):
    """Report the documented room sums without assuming they are heated areas."""
    by_storey = {}
    for page in pages:
        source = dict(filename=page["filename"], page=page["page"], asset_id=page["asset_id"])
        for raw in page.get("room_schedules", []):
            floor = room_areas.Floor.model_validate(raw)
            rooms = [room.area_m2 for room in floor.rooms if room.use != "shaft"]
            if rooms:
                total = round(sum(rooms), 4)
                by_storey.setdefault(floor.storey, {}).setdefault(total, []).append(source)
    return [
        dict(storey=storey, net_m2=area, sources=sources)
        for storey, amounts in sorted(by_storey.items())
        if len(amounts) == 1
        for area, sources in amounts.items()
    ]


def seed(extraction, resolved):
    pages = extraction["pages"]
    values = choice_values(resolved)
    state = "proposed" if resolved.get("purpose.state") == "proposed" else "existing"
    accepted_states = {"unspecified", state}
    if extraction.get("building"):
        # Older page schemas have no distinct code for the post-construction survey.
        accepted_states = {state} if resolved.get("purpose.state") != "as_built" else set()
    data = [item for page in pages for item in page.get("calculation_values", [])
            if item["state"] in accepted_states]
    for key in VALUE_KEYS:
        value = unanimous(float(item["value"]) for item in data if item["key"] == key)
        if value is not None:
            values[key] = value
    heated = unanimous(sorted(set(row["storeys"])) for page in pages
                       for row in page.get("heated_storeys", []) if row["state"] in accepted_states)
    from . import plan_rooms
    model = extraction.get("building", {})
    if "bridges.details" in model.get("automatic", {}):
        values["bridge_delta_u"] = model["automatic"]["bridges.details"]["delta"]
    pins = model.get("plan", {}).get("pins")
    takeoff = plan_rooms.takeoff(extraction) if pins else room_areas.from_drawings(pages, heated)
    if takeoff:
        if pins:
            values["net_floor_area_m2"] = takeoff["net_floor_area_m2"]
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
    if extraction.get("building"):
        from .building import manual_rows
        elements.update(manual_rows(extraction["building"]))
    values.update(branches.manual_values(resolved))
    return values, elements
