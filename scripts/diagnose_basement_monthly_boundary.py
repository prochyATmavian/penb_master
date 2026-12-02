"""Prospective ground-interface probes, never a change to the PENB engine.

Temperature means come from the frozen calculation's *weather inputs*, not
from a vendor's calculated temperatures or loads. The literal effective-R
probe is deliberately not labelled accepted: it retains the other layers
and therefore tests the ambiguity rather than resolving it.
"""
import calendar
import copy
import gzip
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_building, penb_ground_basement

B = ROOT / 'artifacts/penb-basement-three-way-2026-10-23'


def main():
    out = B / 'monthly-boundary-probes'
    out.mkdir(exist_ok=False)
    source = B / 'two-surface-control/input.json.gz'
    raw = json.loads(gzip.decompress(source.read_bytes()))
    weather = raw['zones'][0]['hours'][744:]
    assert len(weather) == 8760
    monthly, start = [], 0
    for m in range(1, 13):
        count = calendar.monthrange(2025, m)[1] * 24
        monthly.append(math.fsum(h['temperature_c'] for h in weather[start:start+count]) / count)
        start += count
    annual = math.fsum(h['temperature_c'] for h in weather) / 8760
    parameters = copy.deepcopy(raw['zones'][0]['ground'])
    parameters.update(external_mean_c=annual,
        monthly_external_temperatures_c=monthly,
        monthly_internal_temperatures_c=[20.] * 12,
        monthly_temperature_basis=dict(
            title='Frozen hourly climate input, arithmetic monthly means',
            edition='Controlled basement diagnostic 2026-10-25',
            sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            locator='zones[0].hours[744:] temperature_c; 2025 month lengths'))
    original = penb_ground_basement.element
    report = dict(native_loads_used_as_operands=False, can_issue=False,
        production_method_changed=False, monthly_external_c=monthly,
        annual_external_c=annual, original_input_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        alternatives={})
    try:
        for label, effective in [('actual_monthly_means_physical_R', False),
                                 ('actual_monthly_means_literal_effective_R', True)]:
            data = copy.deepcopy(raw)
            data['zones'][0]['ground'] = parameters
            def probe(case, role):
                result = original(case, role)
                if effective:
                    result['nodal_floor_resistance_m2k_w'] = (
                        1 / result['u_ground_w_m2k'] -
                        penb_ground_basement.interior_resistance(case, role, hourly=True))
                return result
            penb_ground_basement.element = probe
            model = epb_building.Building.model_validate(data)
            (out / (label + '-input.json.gz')).write_bytes(gzip.compress(
                json.dumps(model.model_dump(mode='json'), separators=(',', ':')).encode(), mtime=0))
            result = epb_building.calculate(model, include_hourly=True)
            path = out / (label + '-result.json.gz')
            path.write_bytes(gzip.compress(json.dumps(result, separators=(',', ':')).encode(), mtime=0))
            report['alternatives'][label] = dict(
                heating_kwh=result['annual_heating_need_kwh'],
                maximum_balance_error_w=result['maximum_whole_zone_balance_error_w'],
                result_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                accepted_normative_method=False,
                runtime_override=effective)
            print(label, report['alternatives'][label], flush=True)
    finally:
        penb_ground_basement.element = original
    (out / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    main()
