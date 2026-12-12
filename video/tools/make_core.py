"""Real pictures from the calculation core for the architecture film -> architektura/data/.

Runs the app's own hourly solver on the sample house (Bytový dům A) and only listens: the matrix it factorises,
the node temperatures it solves and the heating power of every hour. Nothing here is drawn by hand.

  python tools/make_core.py <folder with the calculated project: vstupy.json, vypocet.json> <empty scratch folder> [target folder]
The target defaults to architektura/data; the third film passes stav/data for its family house.
"""
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

from common import REPO, ROOT

source, scratch = Path(sys.argv[1]), Path(sys.argv[2])
os.environ["PENB_DATA"] = str(scratch)  # never the user's real data
sys.path.insert(0, str(REPO / "penb-master"))
sys.dont_write_bytecode = True
from studio import comparison as cp, facades  # noqa: E402
core = cp.epb_research
from PIL import Image  # noqa: E402

TARGET = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "architektura" / "data"
inputs = json.loads((source / "vstupy.json").read_text(encoding="utf-8"))
result = json.loads((source / "vypocet.json").read_text(encoding="utf-8"))
_, _, (zone, *_) = facades.prepare_case(
    inputs["resolved"], cp.ManualSchedule.model_validate(inputs["schedule"]), inputs["perimeter_m"],
    assumptions=inputs["assumptions"], options=inputs["options"], manual=True)

matrices, nodes = [], {}
lu_factor, lu_solve = core.lu_factor, core.lu_solve


def factor(matrix):
    matrices.append(matrix.copy())
    return lu_factor(matrix)


def solve(lu, rhs):
    x = lu_solve(lu, rhs)
    nodes[sys._getframe(1).f_locals["n"]] = x  # the last iteration of the hour wins
    return x


core.lu_factor, core.lu_solve = factor, solve
run = core.calculate(zone, include_hourly=True)
assert math.isclose(run["annual_heating_need_kwh"], result["annual_heating_need_kwh"], rel_tol=1e-9)
assert run["input_sha256"] == result["thermal_input_sha256"], "not the run shown in the film"
power = np.array([h["power_w"] for h in run["hourly"]])
outdoor = np.array([h.temperature_c for h in zone.hours[744:]])
matrix = matrices[0]
size = len(matrix)

# matrix: one cell per coefficient, colour by log magnitude
mag = np.abs(matrix)
filled = mag > 0
lg = np.zeros_like(mag)
lg[filled] = np.log10(mag[filled])
lo, hi = np.percentile(lg[filled], [2, 98])
k = np.clip((lg - lo) / (hi - lo), 0, 1)
light, deep = np.array([168, 196, 240]), np.array([16, 63, 152])
cell, gap = 10, 1
img = np.zeros((size * cell, size * cell, 4), np.uint8)
for r, c in zip(*np.nonzero(filled)):
    img[r * cell:(r + 1) * cell - gap, c * cell:(c + 1) * cell - gap] = (*(light + (deep - light) * k[r, c]).astype(int), 255)
Image.fromarray(img).save(TARGET / "matrix.png", optimize=True)

# year: column = day, row = hour of the day, colour = heating power
days = power.reshape(365, 24).T
q = np.clip(days / power.max(), 0, 1) ** .8
stops = np.array([[232, 238, 248], [160, 190, 238], [58, 116, 214], [16, 45, 120]], float)
pos = q * 3
i = np.minimum(pos.astype(int), 2)
rgb = stops[i] + (stops[i + 1] - stops[i]) * (pos - i)[..., None]
Image.fromarray(rgb.round().astype(np.uint8)).resize((365 * 4, 24 * 12), Image.NEAREST).save(TARGET / "year.png", optimize=True)

# one surface of each kind in the coldest hour: node temperatures from outside to inside
cold = int(outdoor.argmin())
x = nodes[744 + cold]
first, at = {}, 1
for s in zone.surfaces:
    n = 2 if s.kind == "window" else 5
    first.setdefault("window" if s.kind == "window" else s.boundary, [round(float(v), 1) for v in x[at:at + n]])
    at += n
facts = dict(
    equations=size, nonzero=int(filled.sum()), surfaces=len(zone.surfaces), windows=sum(s.kind == "window" for s in zone.surfaces),
    hours=len(power), warmup=run["warmup_hours"], solves=len(nodes), balance_error_w=run["maximum_whole_zone_balance_error_w"],
    heating_need_kwh=round(float(power.clip(0).sum() / 1000), 1), peak_kw=round(float(power.max() / 1000), 1),
    heated_hours=int((power > 0).sum()),
    coldest=dict(hour=cold + 1, outdoor=round(float(outdoor[cold]), 1), air=round(float(x[0]), 1), power_kw=round(float(power[cold] / 1000), 1), nodes=first),
    area=result["area"], primary=result["primary_per_m2"], limits=result["primary_limits"],
    reference=result["classification_reference"]["primary"]["nonrenewable_primary_reference_kwh"] / result["area"],
    energy_class=result["energy_class"], delivered=result["delivered_per_m2"],
    end_uses={k: round(v) for k, v in result["end_uses_kwh"].items() if v},
    elements=[{k: e[k] for k in ("kind", "orientation", "area", "u")} for e in result["elements"]["elements"]],
    scenario=result["scenario_sha256"],
    files={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(source.iterdir())},
)
(TARGET / "core.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
print(json.dumps({k: v for k, v in facts.items() if k != "elements"}, ensure_ascii=False, indent=1))
for e in facts["elements"]:
    print(e)
