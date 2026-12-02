"""Bound native DEK source ports -> repaired-source heater fuel ledger.

The vendor UI receives aggregate eta80 rather than loss coefficients. This is
downstream transfer/energy-accounting parity, not a normative derivation oracle
or a rerun of the building/reference thermal calculation. No network or GUI.
"""
from pathlib import Path
import hashlib
import json
import math

from backend import penb_local_generation15316 as local

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT/'artifacts/penb-photo-corrections-2026-10-29'
VENDOR = ART/'vendor001'
FIXTURE = ART/'local-source001/vendor-flat-predeclared001.json'
FIXTURE_SHA256 = '2ea4b4113962ee5680536f8f9911ecb412309d16169d273c4963c7136e4aaa9f'
NATIVE_XLSX_SHA256 = 'a55ca76d8f6571067278aef9cd859752e8ed575983548ae383e684f5ead6c6c0'
NATIVE_PDF_SHA256 = '1fdf4acd1abc4957b358dafb3c0702eeac064fe7efdc0f2f87067f5edbd6176f'
NATIVE_PORTS_SHA256 = '0e1b375de0cdb79c0df4587015241bf6383a4b70e99341c30742e341616eac80'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bound_native_ports(path):
    # Frozen after read-only extraction of K1 in the retained native XLSX.
    # Merely writing a current hash to a receipt would not bind its identity.
    assert sha(path) == NATIVE_PORTS_SHA256
    return json.loads(path.read_text())


def run():
    assert sha(FIXTURE) == FIXTURE_SHA256
    assert sha(VENDOR/'data_hodnocena_budova_1009194.xlsx') == NATIVE_XLSX_SHA256
    assert sha(VENDOR/'protokol-penb-1009194.pdf') == NATIVE_PDF_SHA256
    ports_path = VENDOR/'native-heating-ports001.json'
    native = bound_native_ports(ports_path)
    assert native['native_run_id'] == 1009194 and native['sheet'] == 'K1'
    rows = native['rows']
    assert len(rows) == 8760 and [r[0] for r in rows] == list(range(1, 8761))
    fixture = json.loads(FIXTURE.read_text())
    control = local.calculate_derived_onoff(fixture)
    assert control['fuel_input_kwh'] == 7.5
    assert control['whole_interval_fuel_efficiency'] == .8
    assert control['maximum_useful_heat_kwh'] == 12.
    books = []
    for hour, _, source_heat_w, native_fuel_w, *_ in rows:
        request = {**fixture, 'required_useful_heat_kwh': source_heat_w/1000.}
        result = local.calculate_derived_onoff(request)
        expected_fuel = request['required_useful_heat_kwh']/.8
        assert result['unmet_useful_heat_kwh'] == 0.
        assert abs(result['energy_balance_residual_kwh']) <= 1e-12
        assert math.isclose(result['fuel_input_kwh'], expected_fuel, abs_tol=1e-12, rel_tol=0.)
        delta = result['fuel_input_kwh']-native_fuel_w/1000.
        assert abs(delta) <= 1e-9
        books.append(dict(hour=hour, common_source_output_kwh=source_heat_w/1000.,
            native_fuel_kwh=native_fuel_w/1000., own_fuel_kwh=result['fuel_input_kwh'],
            delta_kwh=delta, own_on_hours=result['burner_on_hours'],
            own_input_sha256=result['input_sha256'],
            physical_energy_residual_kwh=result['energy_balance_residual_kwh']))
    book = VENDOR/'hourly-source-comparison001.json'
    book.write_text(json.dumps(books, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
    receipt = dict(schema='rebuild.corrected-heater-downstream-vendor-parity/v1',
        native_run_id=1009194, vendor='DEKSOFT ENERGETIKA8.1.4 HOD',
        native_copy='REBUILD_LOCALGEN_CORRECTIONS_20261029.dkp',
        vendor_received_manual_aggregate_efficiency=.8,
        detailed_loss_coefficients_not_exposed_by_observed_vendor_source_form=True,
        fuel_input_rating_kw=15., useful_output_rating_kw=12.,
        predeclared_request_sha256=FIXTURE_SHA256,
        original_predeclared_component_result=control,
        native_xlsx_sha256=NATIVE_XLSX_SHA256, native_pdf_sha256=NATIVE_PDF_SHA256,
        native_ports_json_sha256=sha(ports_path),
        bound_common_heat_output_kwh=math.fsum(r['common_source_output_kwh'] for r in books),
        native_fuel_kwh=math.fsum(r['native_fuel_kwh'] for r in books),
        own_fuel_kwh=math.fsum(r['own_fuel_kwh'] for r in books),
        annual_fuel_delta_kwh=math.fsum(r['delta_kwh'] for r in books),
        maximum_hourly_fuel_difference_kwh=max(abs(r['delta_kwh']) for r in books),
        maximum_common_useful_power_kw=max(r['common_source_output_kwh'] for r in books),
        hours_compared=len(books), tolerance_per_hour_kwh=1e-9,
        retained_hourly_book=dict(path=str(book.relative_to(ROOT)), sha256=sha(book)),
        scope='Same native source heat port; aggregate-efficiency transfer and hourly fuel accounting only.',
        excludes=['Building/reference thermal parity', 'DHW of the inherited synthetic shared source',
            'Independent vendor validation of detailed loss derivation', 'General modulating heater acceptance'],
        implementation_sha256=sha(ROOT/'backend/penb_local_generation15316.py'),
        script_sha256=sha(Path(__file__).resolve()),
        passed=True, whole_PENB_accepted=False, can_issue=False)
    out = VENDOR/'receipt001.json'
    out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: receipt[k] for k in ('passed','hours_compared','native_fuel_kwh',
        'own_fuel_kwh','annual_fuel_delta_kwh','maximum_hourly_fuel_difference_kwh')}))


if __name__ == '__main__':
    run()
