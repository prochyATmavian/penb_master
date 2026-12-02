"""Source-frozen SC1 own annuals; native data never supplies own thermal Q.

Direct Assessment experiment, distinct from document intake/PDF.  Only actual
and the two separately constructed reference purposes are run. No output path
may already exist; failures and all hourly differences remain reviewable.
"""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback

# Fix the numerical process contract before importing a backend/numpy module.
for variable in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                 'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[variable] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BASE = ROOT/'artifacts/penb-closure-2026-10-26/systems'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n')


def guard(case_id='SC1'):
    manifest_name = 'own-source-manifest-R3.json' if case_id == 'SC1R3' else 'own-source-manifest-before-annual.json'
    manifest = json.loads((BASE/manifest_name).read_text())
    changed = [name for name, digest in manifest.items() if sha(ROOT/name) != digest]
    if changed:
        raise ValueError('Frozen backend changed: '+str(changed))
    return manifest


def arithmetic(role, cfg, services, run):
    """Independent scalar identities, no use of vendor outputs or tolerances."""
    system = run['systems']
    actual = role == 'actual'
    q = [max(0., row['zones']['Z1']['power_w'])/1000 for row in run['thermal']['hourly']]
    draws = services['zones']['Z1']['dhw_l']
    useful = [v*4.18*45/3600 for v in draws]
    tank = 100*(2 if actual else 7)/24000
    pipe = 5*(50 if actual else 150)/24000
    required_water = [u+tank+pipe for u in useful]
    eta = (.89*.88*.95) if actual else (.9*.88*.92)
    gas_h = [v/eta for v in q]
    water_eta = cfg.shared_heating_dhw_supply.sources[0].dhw_performance if actual else .88
    gas_w = [v/water_eta for v in required_water]
    aux_h = [.0136 if v > 1e-9 else 0. for v in q]
    fractions = cfg.hot_water.generator.auxiliary_input.operating_fraction
    if not isinstance(fractions, list):
        fractions = [fractions]*8760
    aux_w = [.003*t for t in fractions]
    light = services['zones']['Z1']['lighting_kwh' if actual else 'reference_lighting_kwh']
    checks = []

    def close(label, found, expected):
        limit = 2e-8*max(1., abs(expected)/1e4)
        checks.append(dict(id=label, found=found, expected=expected,
            difference=found-expected, roundoff_bound=limit,
            normative_tolerance=False, passed=abs(found-expected) <= limit))
        if not checks[-1]['passed']:
            raise AssertionError(checks[-1])

    assert len(q) == len(system['hourly']) == 8760
    close('MPO_volume_L', math.fsum(draws), 29200.)
    close('useful_TV', math.fsum(useful), 1525.7)
    close('gas_H', system['carrier_end_uses_kwh']['gas']['heating'], math.fsum(gas_h))
    close('gas_TV', system['carrier_end_uses_kwh']['gas']['dhw'], math.fsum(gas_w))
    close('H_pump_once', system['auxiliary_by_end_use_kwh']['heating'], math.fsum(aux_h))
    close('TV_pump_once', system['auxiliary_by_end_use_kwh']['dhw'], math.fsum(aux_w))
    close('lighting', system['end_uses']['lighting'], math.fsum(light))
    close('hourly_H_identity', max(abs(row['heating_kwh']-g-a)
        for row, g, a in zip(system['hourly'], gas_h, aux_h)), 0.)
    close('hourly_TV_identity', max(abs(row['dhw_kwh']-g-a)
        for row, g, a in zip(system['hourly'], gas_w, aux_w)), 0.)
    gas = math.fsum(gas_h+gas_w)
    electricity = math.fsum(aux_h+aux_w+light)
    close('delivered_ledger', system['annual_delivered_kwh'], gas+electricity)
    close('current_CZ_primary_factors', system['annual_nonrenewable_primary_kwh'], gas+2.1*electricity)
    if actual:
        shared = system['shared_heating_dhw_dispatch']
        assert shared['shared_device_time_counted_once']
        maximum = shared['sources'][0]['maximum_hourly_runtime']
        assert maximum <= 1.
        shared_scope = dict(maximum_hourly_runtime=maximum,
            allocation_error=shared['maximum_allocation_error_kwh'])
    else:
        from backend.penb_seasonal_gas import verify_reference
        shared_scope = verify_reference(cfg, run['thermal'], system, purpose=role)
    return dict(role=role, checks=checks, H_need_kwh=math.fsum(q),
        gas_H_kwh=math.fsum(gas_h), gas_TV_kwh=math.fsum(gas_w),
        H_aux_kwh=math.fsum(aux_h), TV_aux_kwh=math.fsum(aux_w),
        lighting_kwh=math.fsum(light), shared_or_reference_proof=shared_scope,
        vendor_verified=False, can_issue=False)


def execute(output, case_id):
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    from backend.penb_project_adapter import compile_project
    from backend import penb_assessment_calc as calc, penb_reference_calculation as references
    before = guard(case_id)
    (output/'executed-runner.py').write_bytes(Path(__file__).read_bytes())
    configuration_name = {'SC1': 'SC1-frozen-configuration.json', 'SC1R2': 'SC1R2-configuration.json', 'SC1R3': 'SC1R3-configuration.json'}[case_id]
    cfg = Assessment.model_validate_json((BASE/configuration_name).read_text())
    doc = Document.model_validate_json((BASE/'SC1-prepared-document.json').read_text())
    compiled = compile_project(doc, cfg)
    plan = calc.reference_plan(compiled, cfg)
    built = references.build_references(compiled, cfg,
        requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],
        selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    assert plan['requirement_applicable'] and all(built[p] for p in ('classification', 'requirement'))
    dump(output/'configuration.json', cfg.model_dump(mode='json'))
    dump(output/'document.json', doc.model_dump(mode='json'))
    dump(output/'reference-plan.json', plan)
    dump(output/'source-manifest.json', before)
    results = {}
    for role in ('actual', 'classification', 'requirement'):
        entry = compiled['actual'] if role == 'actual' else built[role]['case']
        dump(output/(role+'-input.json'), entry.model_dump(mode='json'))
        started = time.monotonic()
        run = calc.coupled_systems(entry, compiled['services'], cfg,
            is_reference=role != 'actual', reference_purpose=None if role == 'actual' else role)
        if run['recoverable_loss_iterations'] != 1:
            raise AssertionError('Unexpected recovery iteration in zero-recovery SC1')
        payload = dict(run)
        payload['physical_input'] = run['physical_input'].model_dump(mode='json')
        with gzip.open(output/(role+'-result.json.gz'), 'wt', encoding='utf-8') as stream:
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
        results[role] = arithmetic(role, cfg, compiled['services'], run)
        results[role]['elapsed_seconds'] = time.monotonic()-started
        dump(output/(role+'-arithmetic.json'), results[role])
        if role != 'actual':
            dump(output/(role+'-reference-audit.json'), built[role]['audit'])
        print(json.dumps(dict(role=role, status='completed', H_need_kwh=results[role]['H_need_kwh']), ensure_ascii=False), flush=True)
    assert guard(case_id) == before
    receipt = dict(schema='SC1-fresh-own-annual-results-v1', case_id=case_id, annual_calls=3,
        cases=results, source_guard_unchanged=True,
        common_policy_sha256=sha(BASE/{'SC1': 'SC1-native-own-predeclared-policy.json', 'SC1R2': 'SC1R2-native-own-predeclared-policy.json', 'SC1R3': 'SC1R3-predeclared-policy.json'}[case_id]),
        runner_sha256=sha(Path(__file__)), DEK_pending=True,
        direct_Assessment_experiment=True, source_intake_E2E=False,
        complete_PENB_accepted=False, can_issue=False)
    dump(output/'completion.json', receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=['SC1', 'SC1R2', 'SC1R3'], required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError('Refusing output overwrite: '+str(args.output))
    args.output.mkdir(parents=True, exist_ok=False)
    try:
        execute(args.output, args.case)
    except Exception:
        dump(args.output/'failure.json', dict(traceback=traceback.format_exc(), can_issue=False))
        raise


if __name__ == '__main__':
    main()
