"""Heat map of the normative hourly outdoor temperature (MPO ENB2023, 8 760 h) for the core animation.

Source: validation/penb/mpo-2022/ENB2023-klima_data-csv.csv (the dataset the engine uses).
Writes brand/data/climate.png (365 columns = days, 24 rows = hours) and data/climate.json (range, means).
"""
import json

from PIL import Image

from common import BRAND, REPO, ROOT

rows = (REPO / "validation/penb/mpo-2022/ENB2023-klima_data-csv.csv").read_text(encoding="cp1250").splitlines()
temps = []
for r in rows:
    c = r.split(";")
    if len(c) > 3 and c[0].isdigit() and c[1].isdigit() and c[2].isdigit():
        temps.append(float(c[3].replace(",", ".")))
assert len(temps) == 8760, len(temps)
lo, hi = min(temps), max(temps)

STOPS = [(-15, (16, 69, 181)), (0, (120, 160, 230)), (10, (226, 233, 244)), (20, (251, 196, 120)), (32, (232, 101, 55))]


def colour(t):
    if t <= STOPS[0][0]:
        return STOPS[0][1]
    for (a, ca), (b, cb) in zip(STOPS, STOPS[1:]):
        if t <= b:
            k = (t - a) / (b - a)
            return tuple(round(x + (y - x) * k) for x, y in zip(ca, cb))
    return STOPS[-1][1]


CW, CH = 4, 14  # px per day column / hour row
im = Image.new("RGB", (365 * CW, 24 * CH), "white")
px = im.load()
for i, t in enumerate(temps):
    day, hour = divmod(i, 24)
    col = colour(t)
    for x in range(day * CW, day * CW + CW):
        for y in range(hour * CH, hour * CH + CH):
            px[x, y] = col
(BRAND / "data").mkdir(parents=True, exist_ok=True)
im.save(BRAND / "data/climate.png")
months = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
means, k = [], 0
for m in months:
    seg = temps[k * 24:(k + m) * 24]
    means.append(round(sum(seg) / len(seg), 1))
    k += m
info = dict(hours=len(temps), min=lo, max=hi, mean=round(sum(temps) / len(temps), 2), monthly_mean=means,
            stops=[[t, "#%02x%02x%02x" % c] for t, c in STOPS], source="MPO ENB2023-klima_data.csv")
(ROOT / "data/climate.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
print(info)
