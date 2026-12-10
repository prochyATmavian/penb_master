"""What-if variants of the film's house, computed the way the app's "Přepočítat PENB" does it.

Run with the APP's Python from video/ after tools/app_copy.py (it needs the calculated project "result"):
  ../.venv/Scripts/python tools/variants.py
Path: saved form of the project -> manual.compile_facades -> facades.calculate (same code the server runs),
with only the technical systems changed (tools/house.py), exactly the values the film shows in the form.
Reads the data folder of the app copy and stores nothing there. Output: data/variants.json
"""
import json
import os
import sys
import time

import house as H

ids = json.loads((H.VIDEO / "data/app-copy.json").read_text(encoding="utf-8"))
os.environ.update(PENB_DATA=ids["data"], REBUILD_ROOT=str(H.REPO), PYTHONDONTWRITEBYTECODE="1")
if ids["fonts"]:
    os.environ["PENB_FONT_DIR"] = ids["fonts"]
sys.path[:0] = [str(H.REPO), str(H.REPO / "penb-master")]

from studio import comparison as cp, facades, manual, server  # noqa: E402  (after PENB_DATA is set)
from studio.engine import store  # noqa: E402

VARIANTS = {"0_actual": {}, "1_heat_pump": H.HEAT_PUMP, "2_heat_pump_pv_battery": {**H.HEAT_PUMP, **H.PV_BATTERY}}
doc = store.get(ids["result"])
ctx = server.manual_context(doc, False, from_extraction=True)
saved = ctx["saved"]["draft"]
out = {}
for name, patch in VARIANTS.items():
    draft = json.loads(json.dumps(saved))
    draft["values"].update(patch)
    t0 = time.perf_counter()
    snap, params = manual.compile_facades(doc, ctx["groups"], draft, ctx["initial"])
    r = facades.calculate(snap["resolved"], cp.ManualSchedule.model_validate(params["schedule"]), params["perimeter_m"],
                          assumptions=params["assumptions"], options=params["options"], manual=True)
    c = r["classifications"]
    per_m2 = {k: round(sum(v.values()) / r["area"], 4) for k, v in r["carrier_uses"].items() if sum(v.values()) > 0}
    out[name] = dict(
        form_changes=patch, energy_class=r["energy_class"],
        nrpe=round(c["nonrenewable_primary"]["actual"], 2), nrpe_class=c["nonrenewable_primary"]["energy_class"],
        delivered=round(c["delivered"]["actual"], 2), delivered_class=c["delivered"]["energy_class"],
        mean_u=round(c["mean_u"]["actual"], 3), mean_u_class=c["mean_u"]["energy_class"], heating_need=round(r["annual_heating_need_kwh"] / r["area"], 2),
        carriers_per_m2=per_m2, factors=r["carrier_factors"], pv_kwh=round(r["electricity_balance_kwh"]["pv_kwh"], 1), hours=r["operating_hours"],
        primary_limits=[round(x, 1) for x in r["primary_limits"]], seconds=round(time.perf_counter() - t0, 1))
    print(name, {k: v for k, v in out[name].items() if k != "form_changes"}, flush=True)

(H.VIDEO / "data/variants.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
