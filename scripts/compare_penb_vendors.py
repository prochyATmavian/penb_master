"""Preserve both vendor experiments without merging unlike methods or targets.

Re-evaluates the frozen prospective DEKSOFT forecasts against both captured
outputs and recomputes its reference-ground and DHW components from inputs.
The forecast itself was made by the separate vendor campaign: this script
does not claim to rerun a complete monthly product calculation.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import validate_penb_deksoft_e2e as dek


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def annual(text, label):
    rows = [line.split('\t')[13] for line in text.splitlines()
            if line.startswith(label+'\t') and len(line.split('\t')) == 14]
    if not rows or len(set(rows)) != 1:
        raise ValueError('Missing or inconsistent annual source row: '+label)
    return dek.legacy.number(rows[0])


def run(output, energy_report):
    output.mkdir(parents=True, exist_ok=True)
    original = dek.OUT/'verification.json'
    report = read(original)
    hashes = report['source_sha256']
    for path, digest in hashes.items():
        if sha(ROOT/path) != digest:
            raise RuntimeError('Changed DEKSOFT campaign source: '+path)
    # Also freeze every input read by the independent component extractor.
    files = {ROOT/path for path in hashes}
    for directory in [dek.legacy.DATA, dek.independent.DATA]:
        files.update(p for p in directory.iterdir() if p.is_file() and p.suffix in ['.json', '.txt'])
    files.update([original, energy_report])
    before = {str(p.relative_to(ROOT)): sha(p) for p in files}
    source_code = {str(p.relative_to(ROOT)): sha(p) for p in
        [Path(__file__), ROOT/'scripts/validate_penb_deksoft_e2e.py',
         ROOT/'scripts/validate_penb_deksoft_live.py', ROOT/'scripts/validate_penb_deksoft_independent.py']}

    # Physical reference components are computed before loading their targets.
    water = dek.legacy.form('water')
    system = dek.legacy.form('dhw-system')
    volumes = [r for r in water if r['text'].split('\t')[0] in map(str, range(1,13)) and len(r['fields']) == 1]
    if len(volumes) != 12:
        raise ValueError('Twelve original input water volumes are required.')
    physical = dict(water_monthly_m3=[dek.legacy.number(r['fields'][0]['value']) for r in volumes],
        water_hot_c=dek.legacy.field(water, 'Výstupní teplota TV'),
        water_cold_c=dek.legacy.field(water, 'Teplota vstupní vody pro přípravu TV'),
        storage_l=dek.legacy.field(system, 'Objem zásobníku'),
        pipe_m=dek.legacy.field(system, 'Celková délka distribuční větve'))
    ground_prediction = dek.reference_ground_predictions()
    dhw_prediction = dek.reference_dhw(physical)
    reference_text = (dek.DATA/'rd1-monthly-reference.txt').read_text()
    ground_checks = dek.compare_reference_ground(ground_prediction, reference_text)
    dhw_checks = dek.compare_reference_dhw(dhw_prediction, reference_text)
    if ground_checks != report['reference_ground']['checks'] or dhw_checks != report['reference_dhw']['checks']:
        raise RuntimeError('Fresh reference components differ from the frozen vendor campaign.')
    variants = []
    for exact, key in [(False, 'prospective'), (True, 'exact_cop_prospective')]:
        stem = 'no-solar-zero-leak'+('-exact-cop' if exact else '')
        forecast = read(dek.DATA/(stem+'-prospective.json'))
        check = dek.prospective_comparison(exact)
        if check != report[key]:
            raise RuntimeError('Frozen prospective comparison changed: '+key)
        text = (dek.DATA/(stem+'-actual.txt')).read_text()
        predicted_electricity = math.fsum(r['heating_electricity_kwh'] for r in forecast['prediction'])
        variants.append(dict(
            name='B: COP explicitly re-entered' if exact else 'A: first controlled run',
            method='monthly', building='RD1 with solar gains and envelope leakage explicitly zero',
            forecast_created=forecast['created'], prediction_regenerated_by_this_script=False,
            forecast_preceded_vendor_output=check['output_read_after_prediction'],
            our_heating_need_kwh=forecast['annual_heating_kwh'],
            vendor_annual_heating_need_kwh=annual(text, 'QH,nd (kWh)'),
            sum_printed_vendor_monthly_heat_kwh=math.fsum(dek.legacy.number(x) for x in dek.legacy.protocol_row(text, 'QH,nd (kWh)')),
            our_heating_source_electricity_kwh=predicted_electricity,
            vendor_heating_source_electricity_kwh=annual(text, 'QH,el (kWh)'),
            comparisons=len(check['checks']), counts=check['counts'],
            mismatches=[c for c in check['checks'] if c['strict_status'] != 'pass'],
            forecast_source=str((dek.DATA/(stem+'-prospective.json')).relative_to(ROOT)),
            vendor_source=str((dek.DATA/(stem+'-actual.txt')).relative_to(ROOT)),
            complete_product_path_accepted=False, can_issue=False))
    if variants[0]['our_heating_source_electricity_kwh'] != variants[1]['our_heating_source_electricity_kwh']:
        raise RuntimeError('Controlled comparison did not preserve the same forecast.')
    coverage = dek.vendor_sample_coverage()
    if json.loads(json.dumps(coverage)) != report['vendor_sample_coverage']:
        raise RuntimeError('Vendor coverage changed.')
    purposes = []
    for case in coverage['cases']:
        if case['building'] == 'bd1':
            indicators = case['indicators']
            purposes.append(dict(building='BD1', method=case['method'], unit='kWh/year',
                indicator='nonrenewable_primary_energy',
                requirement_reference=dek.legacy.number(indicators['requirement_reference']['celkem primární neob. energ.'][3]),
                classification_reference=dek.legacy.number(indicators['classification_reference']['celkem primární neob. energ.'][3]),
                source=case['overview_source'], both_retained=True, independent_our_result=False))
    energy = read(energy_report)
    ground_counts = {method: dict(Counter(c['strict_status'] for c in ground_checks if c['metric'].startswith(method)))
        for method in ['physical_annual_ground_htr_w_k', 'vendor_five_degree_monthly_floor_htr_w_k']}
    result = dict(created=datetime.now(timezone.utc).isoformat(),
        source_files_verified=len(hashes), source_code_sha256=source_code,
        all_sources_unchanged=all(sha(ROOT/p) == digest for p,digest in before.items()),
        source_sha256=before, deksoft=dict(version='8.1.4', variants=variants,
            all_captured_vendor_cases=coverage['vendor_cases_captured'],
            accepted_independent_full_building_cases=coverage['accepted_independent_full_building_cases'],
            full_product_path=dek.product_input_contract(),
            ground_alternatives=dict(prediction=ground_prediction, checks=ground_checks, counts=ground_counts,
                minimum_5c_interpretation_normatively_accepted=False),
            reference_dhw=dict(checks=dhw_checks, counts=dict(Counter(c['strict_status'] for c in dhw_checks))),
            reference_purposes=purposes,
            experiment_interpretation='Both captured outputs are retained; hidden COP precision or stale derived state is a hypothesis, not an established root cause.'),
        energie=dict(version='2026.0 LT', method='hourly', cases=energy['cases'],
            our_source_recalculated_this_campaign=True, native_outputs_newly_calculated_this_campaign=False),
        direct_deksoft_energie_comparison=dict(accepted=False,
            reason='DEKSOFT RD1 monthly heat-pump case and Energie hourly gas-boiler example have different buildings, methods, weather and systems.',
            resolution='Run both programs and our tool on one audited common input, preserving actual and both reference purposes separately.'),
        complete_penb_accepted=False, can_issue=False)
    if not result['all_sources_unchanged']:
        raise RuntimeError('Sources changed during vendor comparison.')
    for path in before:
        dest = output/'sources'/path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/path, dest)
        assert sha(dest) == before[path]
    (output/'verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print(json.dumps(dict(deksoft_variants=[r['counts'] for r in variants],
        reference_ground=ground_counts, source_files_verified=len(hashes),
        source_unchanged=result['all_sources_unchanged'], complete_penb_accepted=False)))


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--energie', type=Path, required=True)
    args=p.parse_args()
    run(args.output.resolve(), args.energie.resolve())
