"""Inspect the ISO 13370 §7.6 to ISO 52016 §6.5.7.3 resistance interface.

Runtime alternatives are research only: an effective resistance in the three
construction nodes may overlap the explicit virtual layer. No alternative is
installed as a production default and no native output is a calculation input.
"""
import argparse, copy, gzip, hashlib, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_building, penb_ground_basement


def run(base, output):
    output.mkdir(parents=True, exist_ok=False)
    raw = json.loads(gzip.decompress(base.read_bytes()))
    original = penb_ground_basement.element
    summary = dict(purpose=__doc__, native_outputs_used_as_operands=False,
        base_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),
        producer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        variants={}, can_issue=False)
    try:
        for name, capacity in [('effective_component', .3364511111111111),
                               ('effective_component_cp033', .33)]:
            candidate = copy.deepcopy(raw)
            candidate['zones'][0]['air_capacity_wh_m3k'] = capacity
            def alternative(case, role):
                r = original(case, role)
                rsi = (case.interior_surface_resistance_m2k_w if role == 'floor'
                    else case.wall_interior_surface_resistance_m2k_w)
                r['nodal_floor_resistance_m2k_w'] = 1/r['u_ground_w_m2k'] - rsi
                return r
            penb_ground_basement.element = alternative
            model = epb_building.Building.model_validate(candidate)
            result = epb_building.calculate(model, include_hourly=True)
            for label, value in [('input', model.model_dump(mode='json')), ('result', result)]:
                (output/f'{name}-{label}.json.gz').write_bytes(gzip.compress(
                    json.dumps(value, separators=(',', ':')).encode(), mtime=0))
            summary['variants'][name] = dict(heating_need_kwh=result['annual_heating_need_kwh'],
                maximum_energy_balance_error_w=result['maximum_whole_zone_balance_error_w'],
                runtime_element_override='node construction resistance = 1/U_ground_component - Rsi',
                production_implementation_hash_does_not_cover_runtime_override=True)
            print(name, summary['variants'][name], flush=True)
    finally:
        penb_ground_basement.element = original
    (output/'prospective.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    run(args.base, args.output)
