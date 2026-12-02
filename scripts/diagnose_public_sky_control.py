"""Prospective, isolated native-sky experiment; never a normative acceptance.

The native diagnostic changes VYP-8 only from fixed hre=4.14 to emissivity
0.05. Its help describes this setting as the coefficient of *negative sky
radiation*. We therefore retain the ordinary exterior film and vary only
the sky forcing. No native calculated temperature/load is used as an input.
"""
import argparse
import copy
import gzip
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_building


def run(base, output):
    output.mkdir(parents=True, exist_ok=False)
    raw = json.loads(gzip.decompress(base.read_bytes()))
    # DEK's public explanation of its custom-emissivity setting, story165,
    # equation51: 4 epsilon sigma (delta_theta_sky+273)^3.
    custom_hr = 4 * .05 * 5.67e-8 * (11 + 273) ** 3
    result = dict(purpose=__doc__, base_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
        implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        custom_sky_coefficient_w_m2k=custom_hr,
        source_url='https://deksoft.eu/technicke-forum/pdf?id=165',
        native_outputs_used_as_solver_inputs=False, can_issue=False, variants={})
    for name in ('window_emissivity005', 'all_sky_zero_diagnostic'):
        candidate = copy.deepcopy(raw)
        for s in candidate['zones'][0]['surfaces']:
            if name == 'all_sky_zero_diagnostic':
                s['sky_view'] = 0.
            elif s['id'] == 'VYP-1':
                s['sky_view'] *= custom_hr / 4.14
        model = epb_building.Building.model_validate(candidate)
        (output / (name+'-input.json.gz')).write_bytes(gzip.compress(model.model_dump_json().encode(), mtime=0))
        calculated = epb_building.calculate(model, include_hourly=True)
        (output / (name+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(calculated, separators=(',', ':')).encode(), mtime=0))
        result['variants'][name] = dict(heating_need_kwh=calculated['annual_heating_need_kwh'],
            maximum_energy_balance_error_w=calculated['maximum_whole_zone_balance_error_w'])
        print(name, result['variants'][name], flush=True)
    (output/'prospective.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    run(a.base, a.output)
