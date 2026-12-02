"""Audit the newly downloaded native result after an unchanged UI submission.

DEKSOFT returned the existing calculation ID. This is evidence of a completed
submission and a fresh export, never proof that its server reran the solver.
"""
from pathlib import Path
import argparse, datetime, gzip, hashlib, json, math, shutil, sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.validate_public_penb_native import read_export, series

OUT = ROOT/'artifacts/penb-delivery-2026-10-25/vendor-submission'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(output=OUT,own_path=None):
    source = Path('/Users/prochy/Downloads/data_hodnocena_budova_1007716 (1).xlsx')
    prior = ROOT/'artifacts/penb-basement-three-way-2026-10-23/native-1007716/data_hodnocena_budova_1007716.xlsx'
    output.mkdir(exist_ok=True, parents=True)
    target = output/'native-1007716-export.xlsx'
    shutil.copy2(source, target)
    current = read_export(target)
    original = read_export(prior)
    assert set(current) == set(original)
    columns = 0
    different = []
    for sheet in current:
        assert set(current[sheet]) == set(original[sheet])
        for field in current[sheet]:
            columns += 1
            if current[sheet][field] != original[sheet][field]:
                different.append(dict(sheet=sheet, field=field))
    native = series(current, 'Z1', 'Phi_HC_ld_un_ztc_t', 'W')
    own_path = own_path or ROOT/'artifacts/penb-delivery-2026-10-25/thermal/constant-boundary-current/own-fresh-steady-result.json.gz'
    own = json.loads(gzip.decompress(own_path.read_bytes()))
    q = [hour['zones']['Z1']['power_w'] for hour in own['hourly']]
    assert len(q) == len(native) == 8760
    delta = [a-b for a,b in zip(q,native)]
    report = dict(
        date='2026-10-25', vendor='DEKSOFT Energetika8.1.4',
        case='REBUILD_BASEMENT_STEADY_20261025.dkp', calculation_id='1007716',
        unchanged_case_submitted_via_ui=True, completion_notification_observed=True,
        native_solver_fresh_execution_confirmed=False,
        reason='Server returned the previously archived calculation ID; cache/reuse cannot be excluded.',
        export_downloaded_on=datetime.datetime.fromtimestamp(source.stat().st_mtime, datetime.timezone.utc).isoformat(),
        export=dict(path=str(target.relative_to(ROOT)), sha256=sha(target)),
        archived_export=dict(path=str(prior.relative_to(ROOT)), sha256=sha(prior)),
        compared_native_columns=columns, different_native_columns=different,
        all_native_export_values_unchanged=not different,
        comparison=dict(hours=8760, own_heating_kwh=math.fsum(q)/1000,
            native_heating_kwh=math.fsum(native)/1000,
            annual_difference_kwh=math.fsum(delta)/1000,
            maximum_hourly_difference_w=max(abs(v) for v in delta)),
        own_result=dict(path=str(own_path.relative_to(ROOT)), sha256=sha(own_path)),
        original_targets_or_tolerances_changed=False, native_results_used_as_prediction_operands=False,
        normative_acceptance=False, complete_unsigned_penb=False, can_issue=False)
    (output/'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT);parser.add_argument('--own',type=Path)
    args=parser.parse_args();run(args.output.resolve(),args.own.resolve() if args.own else None)
