"""The house in the film: "Bytový dům A", the app's own anonymized example (penb-master/studio/demo_data).

Quantities are read from the app's demo_data/vstupy.json, never retyped here. The app's README says the example
holds the technical values of a reviewed real building with its identity removed, so the film shows no real address,
owner or scan. Only the row names and the wording of the illustrative documents are ours.
Importable from both Pythons (video/.venv and the app's .venv): standard library only.
"""
import json
from pathlib import Path

VIDEO = Path(__file__).resolve().parents[1]
REPO = VIDEO.parent
DEMO = json.loads((REPO / "penb-master/studio/demo_data/vstupy.json").read_text(encoding="utf-8"))

NAME = "Bytový dům A"
DATE = "2026-12-10"                                   # day of assessment used in the film's run
R, S, A = DEMO["resolved"], DEMO["schedule"], DEMO["assumptions"]
AREA, VOLUME, FLATS = R["reference_area.area"], R["geometry.volume"], R["zones.flats"]
PERIMETER = round(DEMO["perimeter_m"], 1)             # a drawing carries one decimal
NET = DEMO["options"]["net_floor_area_m2"]
USES = "Bytový dům s 36 byty, tři vytápěná nadzemní podlaží"
EQUIPMENT = "Dálkové teplo pro vytápění i teplou vodu, teplovodní soustava s radiátory"

SIDES = [("SE", "JV", "jihovýchod"), ("E", "V", "východ"), ("NE", "SV", "severovýchod"), ("N", "S", "sever"),
         ("NW", "SZ", "severozápad"), ("W", "Z", "západ"), ("SW", "JZ", "jihozápad"), ("S", "J", "jih")]
CZ = {code: short for code, short, _ in SIDES}
LONG = {code: long for code, _, long in SIDES}
U1, U2 = sorted({e["u"] for e in S["elements"] if e["kind"] == "wall"})


def area(kind, side, u=None):
    return next((e["area"] for e in S["elements"] if e["kind"] == kind and e["orientation"] == side and u in (None, e["u"])), None)


def u_value(kind, side="horizontal"):
    return next((e["u"] for e in S["elements"] if e["kind"] == kind and e["orientation"] == side), None)


WALLS = round(sum(e["area"] for e in S["elements"] if e["kind"] == "wall"), 1)
WALL_COUNT = sum(e["kind"] == "wall" for e in S["elements"])

# The one value the documents leave out: Petr picks it from the app's catalogue (it fills U and the glass g).
MISSING = dict(kind="window", orientation="NW", name="Okna schodiště")
CATALOG = dict(label="Dvojsklo · izolační", u=1.30, glazing_g=0.63)
assert u_value("window", "NW") == CATALOG["u"]


def element_name(e):
    if e["kind"] == MISSING["kind"] and e["orientation"] == MISSING["orientation"]:
        return MISSING["name"]
    return {"wall": f"Stěna {1 if e['u'] == U1 else 2} {LONG.get(e['orientation'], '')}", "window": f"Okna {LONG.get(e['orientation'], '')}",
            "door": "Vstupní dveře", "roof": "Plochá střecha", "ground": "Podlaha na zemině"}[e["kind"]]


def surfaces(locator):
    """calculation_surfaces of the drawing: every row of the envelope table, with the staircase windows' U missing."""
    out = []
    for kind in ("wall", "window", "door", "roof", "ground"):
        rows = [dict(name=element_name(e), orientation=e["orientation"], area=e["area"],
                     u=None if element_name(e) == MISSING["name"] else e["u"]) for e in S["elements"] if e["kind"] == kind]
        out.append(dict(kind=kind, state="existing", locator=locator, rows=rows))
    return out


def cs(value, digits=None):
    text = f"{value:,.{digits}f}" if digits is not None else f"{value:,}"
    return text.replace(",", " ").replace(".", ",")


# What-if changes: exactly the form values the film shows (tools/capture_ui.py types the same ones).
HEAT_PUMP = {"carrier": "heat_pump", "heating_cop": 3.4, "dhw_cop": 2.6}
PV_BATTERY = {"pv_mode": "yes", "installed_pv_kwp": 30, "installed_pv_inverter": 30, "battery_mode": "yes", "battery_kwh": 30, "battery_kw": 15}


def draft_values(keys):
    """Values for the specialist's form, limited to its fields."""
    values = {**S, **A, **DEMO["options"], **R, "carrier": S["carrier"], "perimeter_m": PERIMETER, "purpose.date": DATE,
              "pv_kwp": 0, "recovery": 0, "zones.uses": USES, "heating.equipment": EQUIPMENT}
    return {k: v for k, v in values.items() if k in keys and not isinstance(v, (dict, list))}
