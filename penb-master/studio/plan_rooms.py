"""Source-bound room selections. A point is never a measured polygon."""
from pathlib import Path
import re
from pydantic import BaseModel, ConfigDict, Field
from . import room_areas

KEY = "_plan_rooms"
USE = "zones.uses"


class Pin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    asset_id: str = Field(min_length=1, max_length=180)
    page: int = Field(ge=1)
    x: int = Field(ge=0, le=10000)
    y: int = Field(ge=0, le=10000)
    heated: bool
    label: str = Field(max_length=100)
    room: int | None = Field(default=None, ge=0)


def drawings(ex):
    candidates = set()
    for key in ("geometry.plans", USE, "zones.areas"):
        for o in ex.get("raw_facts", ex["facts"]).get(key, []):
            if key == "geometry.plans" or re.search("půdorys|pudorys|tabulka místností", str(o), re.I):
                candidates.add((o["asset_id"], o["page"]))
    plans, rooms = [], []
    for p in ex["pages"]:
        file = p.get("filename", "")
        if Path(file).suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}:
            continue
        ref = dict(asset_id=p["asset_id"], page=p["page"])
        priority = 1 if (p["asset_id"], p["page"]) in candidates else 0
        if re.search("půdorys|pudorys", file+" "+str(p.get("notes","")), re.I) or p.get("room_schedules"):
            priority = 2
        if p.get("room_schedules"):
            priority = 3
        plans.append(dict(**ref, priority=priority))
        for floor in p.get("room_schedules", []):
            for r in floor["rooms"]:
                if r["use"] != "shaft":
                    rooms.append(dict(**ref, storey=floor["storey"], **r))
    return dict(pages=sorted(plans, key=lambda p:-p["priority"]), rooms=rooms, pins=[])


def selection(plan, pins):
    pages = {(p["asset_id"], p["page"]): i for i,p in enumerate(plan["pages"])}
    seen, bound, lines, refs = set(), set(), [], []
    if not any(p["heated"] for p in pins):
        raise ValueError("Označte alespoň jednu vytápěnou místnost. Pro dům bez vytápění použijte slovní popis.")
    for p in pins:
        pos = (p["asset_id"], p["page"])
        point = (*pos, p["x"], p["y"])
        if pos not in pages or point in seen:
            raise ValueError("Zvolte platnou stránku tohoto projektu a každý bod označte pouze jednou.")
        seen.add(point)
        name = " ".join(p["label"].split())
        if p["room"] is not None:
            if p["room"] >= len(plan["rooms"]):
                raise ValueError("Místnost není v tabulce tohoto projektu.")
            r = plan["rooms"][p["room"]]
            identity = (r["storey"], r["label"].casefold().strip())
            if identity in bound:
                raise ValueError("Stejnou místnost z tabulky nelze započítat dvakrát.")
            bound.add(identity)
            name = f"podlaží {r['storey']}, {r['label']} ({r['area_m2']:g} m²)"
        if not name:
            name=f"Místnost {len(lines)+1}"
        ref = dict(asset_id=pos[0], page=pos[1])
        if ref not in refs:
            refs.append(ref)
        status = "vytápěná" if p["heated"] else "nevytápěná"
        lines.append(f"Výkres {refs.index(ref)+1}, str. {pos[1]}, bod {p['x']/100:g} % × {p['y']/100:g} % — {name}, {status}")
    return "Označené místnosti (poloha od levého horního rohu):\n"+"\n".join(lines), refs


def takeoff(snapshot):
    """Sum only explicitly linked, complete storeys. Never inflate net area to external area."""
    plan = snapshot.get("building", {}).get("plan", {})
    pins = plan.get("pins", [])
    if not pins or any(p["room"] is None for p in pins):
        return None
    selected, sources = {}, {}
    for p in pins:
        r = plan["rooms"][p["room"]]
        key = (r["asset_id"], r["page"])
        if sources.setdefault(r["storey"], key) != key:
            return None
        selected[r["storey"], r["label"]] = p["heated"]
    pages, wanted = [], set()
    for page in snapshot["pages"]:
        floors = []
        for f in page.get("room_schedules", []):
            level = f["storey"]
            if sources.get(level) != (page["asset_id"], page["page"]):
                continue
            rows = [r for r in f["rooms"] if r["use"] != "shaft"]
            if any((level, r["label"]) not in selected for r in rows):
                return None
            kept = [r for r in rows if selected[level, r["label"]]]
            if kept:
                wanted.add(level)
                floors.append(dict(f, rooms=kept))
        if floors:
            pages.append(dict(page, room_schedules=floors))
    return room_areas.from_drawings(pages, wanted)


def bind(plan, rooms):
    """Enforce the specialist's selection even when the mapper changes a thermal role."""
    for i, pin in enumerate(plan.get("pins", []), 1):
        found = [r for r in rooms if r.get("source_room_id") == f"pin-{i}"]
        if len(found) != 1 or pin["asset_id"] not in found[0]["source_ids"]:
            raise ValueError(f"Bod {i} z půdorysu nemá jednoznačnou vazbu na prostor ve výpočtu.")
        found[0]["thermal_role"] = "conditioned" if pin["heated"] else "unconditioned"
