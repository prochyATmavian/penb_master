"""The house of the third film: "Rodinný dům B", a made-up family house, calculated twice by the CURRENT app.

Run with the APP's Python from video/:
  ../.venv/Scripts/python tools/family_house.py <empty folder for the app's data>
- The app runs on port 8791 with PENB_DATA in the given folder; the user's app and database are never opened.
- Two separate projects get the same manual form and each is calculated by the app's own "Vypracovat PENB" endpoint.
- Writes stav/data/house.json (inputs, results, both runs and their file hashes) and stav/data/pdf-p1.png
  (first page of the certificate draft).
The house is invented for the film: a typical two-storey brick family house. Nothing comes from a real building.
"""
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

VIDEO = Path(__file__).resolve().parents[1]
REPO = VIDEO.parent
PORT = 8791
URL = f"http://127.0.0.1:{PORT}/"
OUT = VIDEO / "stav" / "data"

copy = Path(sys.argv[1])
data = copy / "data"
shutil.rmtree(data, ignore_errors=True)
data.mkdir(parents=True)
os.environ.update(PENB_DATA=str(data), REBUILD_ROOT=str(REPO), PYTHONDONTWRITEBYTECODE="1")
arial = Path("C:/Windows/Fonts/arial.ttf")
if "PENB_FONT_DIR" not in os.environ and arial.is_file():   # studio/pdf_fonts.py knows only macOS and Linux paths
    fonts = copy / "fonts"
    fonts.mkdir(exist_ok=True)
    shutil.copy(arial, fonts / "Regular.ttf")
    shutil.copy(arial.with_name("arialbd.ttf"), fonts / "Bold.ttf")
    os.environ["PENB_FONT_DIR"] = str(fonts)
sys.path[:0] = [str(REPO), str(REPO / "penb-master")]

import pymupdf  # noqa: E402
import uvicorn  # noqa: E402
from studio import server  # noqa: E402
from studio.engine import DATA, native, store  # noqa: E402

assert Path(DATA).resolve() == data.resolve(), DATA

NAME = "Rodinný dům B"
# Plan 10,5 × 9,0 m outside, two heated storeys of 3,0 m, unheated attic above a insulated ceiling, no cellar.
LONG, SHORT, HEIGHT, STOREYS = 10.5, 9.0, 3.0, 2
FOOT = LONG * SHORT
WINDOWS = dict(S=12.6, N=3.6, E=5.4, W=5.4)
DOOR = ("N", 2.2)
U = dict(wall=0.32, window=1.2, door=1.7, roof=0.22, ground=0.45)


def elements():
    out = []
    for side, length in (("S", LONG), ("N", LONG), ("E", SHORT), ("W", SHORT)):
        net = length * HEIGHT * STOREYS - WINDOWS[side] - (DOOR[1] if side == DOOR[0] else 0)
        out.append(dict(kind="wall", orientation=side, area=round(net, 1), u=U["wall"]))
    out += [dict(kind="window", orientation=s, area=a, u=U["window"]) for s, a in WINDOWS.items()]
    out.append(dict(kind="door", orientation=DOOR[0], area=DOOR[1], u=U["door"]))
    out.append(dict(kind="roof", orientation="horizontal", area=FOOT, u=U["roof"]))
    out.append(dict(kind="ground", orientation="horizontal", area=FOOT, u=U["ground"]))
    return out


AREA = round(FOOT * STOREYS, 1)
NET = round(AREA * 0.8, 1)
VALUES = {
    "identity.address": "Rodinný dům B · smyšlený dům pro video",
    "identity.parcel": "Ukázkový dům, parcela neexistuje.",
    "identity.period": "Dům dokončený v roce 1998, v roce 2016 vyměněná okna a zateplený strop pod půdou.",
    "identity.heritage": "none",
    "purpose.reason": "voluntary",
    "purpose.date": "2026-12-12",
    "purpose.project": "no",
    "purpose.designers": "Ukázkový dům bez projektanta.",
    "zones.uses": "Rodinný dům",
    "zones.flats": 1,
    "reference_area.area": AREA,
    "geometry.volume": round(FOOT * HEIGHT * STOREYS, 1),
    "net_floor_area_m2": NET,
    "clear_height_m": 2.6,
    "air_volume_m3": round(NET * 2.6, 1),
    "perimeter_m": 2 * (LONG + SHORT),
    "envelope_area": round(2 * (LONG + SHORT) * HEIGHT * STOREYS + 2 * FOOT, 1),
    "bridge_delta_u": 0.05,
    "carrier": "gas",
    "heating_generation_pct": 95.0,
    "heating_distribution_pct": 95.0,
    "heating_emission_pct": 90.0,
    "heating_auxiliary_w": 30.0,
    "heating.equipment": "Plynový kondenzační kotel, radiátory s termostatickými ventily.",
    "dhw_carrier": "same",
    "water_m3_year": 60.0,
    "dhw_generation_pct": 90.0,
    "dhw_distribution_pct": 85.0,
    "dhw.details": "Ohřev vody plynovým kotlem v zásobníku.",
    "lit_area": NET,
    "illuminance_lx": 41.0,
    "illuminance_basis": "zone_average",
    "light_type_factor": 1.7,
    "light_control_factor": 1.0,
    "light_maintenance_factor": 1.0,
    "light_daylight_factor": 1.0,
    "windowed_floor_fraction": 0.6,
    "alternatives.options": "Posouzení alternativních systémů se u ukázkového domu neprovádí.",
    "alternatives.measures": "Zateplení obvodových stěn.",
}


def call(path, body=None):
    req = urllib.request.Request(URL + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Origin": URL.rstrip("/")})
    try:
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{e.code} {path}: {e.read().decode()[:2000]}")


def calculate():
    doc = native.create(native.Create(name=NAME))
    path = f"studio/projects/{doc.id}/manual"
    view = call(path)
    values = dict(view["draft"]["values"], **VALUES)
    view = call(path + "?calculate=true", dict(revision=view["revision"], token=view["token"], own=False, values=values,
                                              elements=elements(), bridges=[], lights=[]))
    while view["job"]["status"] not in ("complete", "failed"):
        time.sleep(0.5)
        view = call(path)
    if view["job"]["status"] == "failed":
        raise SystemExit(view["job"]["error"])
    job = store.get_job(view["job"]["id"])
    took = (datetime.fromisoformat(job["finished"]) - datetime.fromisoformat(job["started"])).total_seconds()
    folder = data / "studio" / doc.id / "facades" / job["id"]
    files = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(folder.iterdir()) if f.is_file()}
    return dict(project=doc.id, run=job["id"], input_hash=job["input_hash"], seconds=round(took, 1), folder=folder.relative_to(data).as_posix(), files=files)  # relative: no local paths in the film files


def prepare():
    try:
        work()
    except BaseException as e:  # a failure in this thread must stop the server, not hang it
        print("FAILED:", e, flush=True)
    app.should_exit = True


def work():
    while not app.started:
        time.sleep(0.2)
    runs = [calculate(), calculate()]
    first = data / runs[0]["folder"]
    result = json.loads((first / "vypocet.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    pymupdf.open(first / "penb.pdf")[0].get_pixmap(dpi=220).save(OUT / "pdf-p1.png")
    keep = ("energy_class", "area", "primary_per_m2", "delivered_per_m2", "annual_heating_need_kwh", "scenario_sha256",
            "thermal_input_sha256", "primary_limits")
    info = dict(name=NAME, values=VALUES, elements=elements(), runs=runs,
                result={k: result.get(k) for k in keep},
                same_files=[n for n in runs[0]["files"] if runs[0]["files"][n] == runs[1]["files"].get(n)],
                different_files=[n for n in runs[0]["files"] if runs[0]["files"][n] != runs[1]["files"].get(n)])
    (OUT / "house.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(json.dumps({k: info[k] for k in ("result", "same_files", "different_files")}, ensure_ascii=False, indent=1))
    print([(r["input_hash"][:12], r["seconds"]) for r in runs], flush=True)


app = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, access_log=False, log_level="warning"))
threading.Thread(target=prepare, daemon=True).start()
app.run()
