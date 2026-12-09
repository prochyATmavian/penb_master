"""Isolate the water service and compare every hour against a preserved DEKSOFT run."""
import hashlib
import json
from pathlib import Path

from openpyxl import load_workbook
from studio import comparison as cp
from studio.engine import ENGINE

case = Path(__file__).parent
sample = json.loads((case / "05-vstupy.json").read_text())
fixture = ENGINE / "artifacts/penb-normative-closure-2026-10-22/dhw-native"
control = json.loads((fixture / "input-contract.json").read_text())
values = dict(sample["resolved"], **{"heating.kind": "gas", "dhw.details":
    "Kontrolní zadání: 8,76 m³/rok, výroba 95 %, distribuce 100 %, zásobník i potrubí bez ztrát."})
schedule = cp.Schedule.model_validate(dict(sample["schedule"], water_m3_year=control["annual_m3"],
    carrier="gas", dhw_generation_pct=100*control["generation_efficiency_requested"], dhw_distribution_pct=100))
settings = dict(sample["assumptions"], hot_water_c=control["hot_c"], cold_water_c=control["cold_c"])
zone, services, config, _, _ = cp.build_case(values, schedule, sample["perimeter_m"],
                                              assumptions=settings, group_facades=True)
services["zones"]["Z1"]["dhw_l"] = [control["litres_per_hour"]] * control["hours"]
_, ledger = cp.solve(zone, services, config)
our = [r["dhw_kwh"] for r in ledger["hourly"]]
# Only open the vendor output after finishing the independent energy calculation.
native = fixture / "direct-profile-actual.xlsx"
book = load_workbook(native, read_only=True, data_only=True)
def column(sheet, name):
    rows = iter(book[sheet].values)
    next(rows)
    fields = next(rows)
    assert fields.count(name) == 1
    i = fields.index(name)
    next(rows)
    data = [(r[0],r[i]) for r in rows]
    assert [h for h,_ in data] == list(range(1,8761))
    return [v for _,v in data]
try:
    draws = column("TV1","Vw")
    native_kwh = [wh/1000 for wh in column("TVsys1","Qw_TVsys")]
finally:
    book.close()
assert all(abs(v*1000 - control["litres_per_hour"]) < 1e-10 for v in draws)
err = max(abs(a-b) for a,b in zip(our,native_kwh,strict=True))
assert err < 1e-9
audit = dict(hours=len(our), annual_volume_m3=sum(draws), own_kwh=sum(our),
             deksoft_kwh=sum(native_kwh), max_hour_difference_kwh=err,
             input_sha256=hashlib.sha256((fixture/"input-contract.json").read_bytes()).hexdigest(),
             native_sha256=hashlib.sha256(native.read_bytes()).hexdigest(),
             scope="Ohřev ze známé teploty, konstantní účinnost zdroje, nulové ztráty zásobníku a rozvodů.")
(case/"08-kontrola-tv.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n")
print(audit)
