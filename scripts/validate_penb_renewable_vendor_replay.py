"""Fresh aggregate dispatch replay on immutable DEK operands, not a new vendor run."""
import csv,hashlib,json,math
from pathlib import Path
from backend import penb_renewable_dispatch as bus
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'artifacts/penb-pv-accounting-2026-10-27/deksoft001'
OUT=ROOT/'artifacts/penb-renewable-parity-2026-11-12'

def main():
    raw=(SOURCE/'hourly-comparison.csv').read_bytes()
    original=json.loads((SOURCE/'comparison.json').read_text())
    assert hashlib.sha256((SOURCE/'data_hodnocena_budova_1008614.xlsx').read_bytes()).hexdigest()==original['original_xlsx_sha256']
    data=list(csv.DictReader(raw.decode('utf-8-sig').splitlines()))
    assert [int(r['hour'])for r in data]==list(range(1,8761))
    basis=dict(title='DEKSOFT original 1008614, frozen aggregate hourly operands',edition='2026-10-27',
        locator='hourly-comparison.csv; original FVE-1 A/C/F/G/H; one-hour W/1000 -> kWh',sha256=hashlib.sha256(raw).hexdigest())
    production=[float(r['PV_input_kWh'])for r in data]
    load=[float(r['native_gross_EPB_kWh'])for r in data]
    request=bus.Request(source_basis=basis,producers=[dict(id='PV',kind='pv',source_basis=basis,
        electricity_kwh=production,electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,
        available_heat_kwh=[0.]*8760,electricity_resource_factor=0.,heat_resource_factor=0.)],
        electricity_priority=['PV'],heat_priority=['PV'],electrical_loads_kwh={'lighting':load},non_epb_load_kwh=[0.]*8760)
    result=bus.calculate(request)
    target_self=[float(r['native_self_kWh'])for r in data]
    target_surplus=[float(r['native_assessment_export_kWh'])for r in data]
    actual_self=[h['producers']['PV']['direct_electricity_by_service_kwh']['lighting']for h in result['hourly']]
    actual_surplus=[h['physical_grid_export_kwh']for h in result['hourly']]
    checks={}
    for label,a,b in [('aggregate_EPBelectric_self_use',actual_self,target_self),
                      ('assessment_surplus_not_a_claim_about_nonEPB_physical_grid',actual_surplus,target_surplus)]:
        error=max(abs(x-y)for x,y in zip(a,b))
        checks[label]=dict(hours=8760,maximum_abs_difference_kwh=error,current_annual_kwh=math.fsum(a),native_annual_kwh=math.fsum(b),passed=error<1e-8)
    record=dict(status='passed_aggregate_component'if all(x['passed']for x in checks.values())else'failed',
        immutable_native_run_id='1008614',original_run_date='2026-10-27',fresh_vendor_run=False,
        original_export_sha256=original['original_xlsx_sha256'],checks=checks,
        limited_scope='Aggregate same-port PV matching only; no individual native service, battery/thermal stock or whole-PENB equivalence.',
        nonEPB_physical_demand_unknown=True,lighting_name_is_aggregate_placeholder_not_original_service_assignment=True,
        whole_PENB_accepted=False)
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/'vendor-replay.json').write_text(json.dumps(record,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(record,ensure_ascii=False))
    assert record['status']=='passed_aggregate_component'
if __name__=='__main__':main()
