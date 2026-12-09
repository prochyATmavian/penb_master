"""What-if variants of the hero house, computed the way the app's "Přepočítat PENB" does it.

Path: saved manual draft -> manual.compile_facades -> facades.calculate (same code the server runs),
with only TZB form fields changed, exactly the values the film shows in the form.
Runs against a COPY of the app's database and project folder (temp dir), so the app is never touched.
Output: data/variants.json
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]            # penb_master/
RUNTIME = ROOT / "penb-master" / "runtime"
HERO = "4a2499ff-82c9-4cf6-8660-264e3f64e8b4"
OUT = Path(__file__).resolve().parents[1] / "data" / "variants.json"

# The form values the film shows (tools/capture_ui.py fills the same ones).
HEAT_PUMP = {"carrier": "heat_pump", "heating_cop": 3.4, "dhw_cop": 2.6}
PV_BATTERY = {"pv_mode": "yes", "installed_pv_kwp": 5.4, "installed_pv_inverter": 5,
              "battery_mode": "yes", "battery_kwh": 10, "battery_kw": 5}
RECOVERY = {"vent_mode": "mechanical", "vent_recovery": 80}
VARIANTS = {
    "0_actual": {},
    "1_hp_pv_battery": {**HEAT_PUMP, **PV_BATTERY},
    "2_hp_pv_battery_recovery": {**HEAT_PUMP, **PV_BATTERY, **RECOVERY},
}

tmp = Path(tempfile.mkdtemp(prefix="penb-video-"))
with sqlite3.connect(RUNTIME / "projects.sqlite3") as src, sqlite3.connect(tmp / "projects.sqlite3") as dst:
    src.backup(dst)
shutil.copytree(RUNTIME / "studio" / HERO, tmp / "studio" / HERO)
os.environ["PENB_DATA"] = str(tmp)
os.environ.setdefault("REBUILD_ROOT", str(ROOT))
sys.path[:0] = [str(ROOT), str(ROOT / "penb-master")]

from studio import facades, manual, server  # noqa: E402  (after PENB_DATA is set)
from studio import comparison as cp  # noqa: E402
from studio.engine import store  # noqa: E402

assert Path(store.DATA).resolve() == tmp.resolve(), store.DATA
doc = store.get(HERO)
ctx = server.manual_context(doc, True)
saved = ctx["saved"]["draft"]
out = {}
for name, patch in VARIANTS.items():
    draft = json.loads(json.dumps(saved))
    draft["values"].update(patch)
    snap, params = manual.compile_facades(doc, ctx["groups"], draft, ctx["initial"])
    t0 = time.perf_counter()
    r = facades.calculate(snap["resolved"], cp.ManualSchedule.model_validate(params["schedule"]), params["perimeter_m"],
                          assumptions=params["assumptions"], options=params["options"], manual=True)
    c = r["classifications"]
    out[name] = dict(
        form_changes=patch, energy_class=r["energy_class"],
        nrpe=round(c["nonrenewable_primary"]["actual"], 2), nrpe_class=c["nonrenewable_primary"]["energy_class"],
        delivered=round(c["delivered"]["actual"], 2), delivered_class=c["delivered"]["energy_class"],
        mean_u=round(c["mean_u"]["actual"], 3), heating_need=round(r["annual_heating_need_kwh"] / r["area"], 2),
        pv_kwh=round(r["electricity_balance_kwh"]["pv_kwh"], 1), hours=r["operating_hours"],
        primary_limits=[round(x, 1) for x in r["primary_limits"]], seconds=round(time.perf_counter() - t0, 1))
    print(name, {k: v for k, v in out[name].items() if k != "form_changes"}, flush=True)

OUT.parent.mkdir(exist_ok=True)
OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
shutil.rmtree(tmp, ignore_errors=True)
