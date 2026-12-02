"""Audit native one-variable experiments before comparing solver responses.

These are source-choice diagnostics, never a normative tolerance or fitting.
Original native files and published normative targets are never changed.
"""
import gzip
import hashlib
import html
import json
from pathlib import Path

import numpy as np

from compare_energie_lt_controlled_run import blocks, input_shape, values

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-thermal-cause-2026-10-21'
OLD = ROOT / 'artifacts/penb-completion-2026-10-21'
CSV = 'Demo LT 2026_HodinovaData_Zona01.csv'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def own(path):
    data = json.loads(gzip.decompress(path.read_bytes()))
    return np.array([x['zones']['RD']['power_w'] for x in data['hourly']])


def difference(a, b):
    d = a - b
    return dict(annual_kwh=float(d.sum() / 1000),
                rms_w=float(np.sqrt(np.mean(d * d))),
                maximum_w=float(abs(d).max()),
                mean_absolute_w=float(abs(d).mean()))


def profile_audit(before, after):
    if before[0] != after[0]:
        raise ValueError('Controlled input header changed; map it explicitly first.')
    if len(before[1]) != 8760 or len(after[1]) != 8760:
        raise ValueError('Incomplete controlled input profiles.')
    changed = []
    for i, name in enumerate(before[0]):
        bad = [n + 1 for n, (a, b) in enumerate(zip(before[1], after[1])) if a[i] != b[i]]
        if bad:
            changed.append(dict(index=i, name=name, differing_hours=len(bad), first_hours=bad[:10]))
    return dict(columns=len(before[0]), hours=8760, identical=not changed, changed=changed,
                profile_identity_does_not_verify_unexported_options=True)


def run():
    baseline_csv = OLD / 'native-zero-leakage/files' / CSV
    baseline_ours = own(OUT / 'ablation/unchanged-result.json.gz')
    tests = [
        dict(id='zero_bridges', label='Přirážka tepelných vazeb 0,02 → 0',
             before_csv=baseline_csv, after_csv=OUT / 'native-zero-bridges/files' / CSV,
             before_own=baseline_ours, after_own=OUT / 'bridges/no_bridges_anywhere-result.json.gz'),
        dict(id='zero_window_g', label='Propustnost osmi typů zasklení 0,55 → 0',
             before_csv=baseline_csv, after_csv=OUT / 'native-no-window-solar/files' / CSV,
             before_own=baseline_ours, after_own=OUT / 'no-window-solar/actual-result.json.gz'),
        dict(id='zero_sky_difference', label='Rozdíl vůči obloze 11 → 0 K při g = 0',
             before_csv=OUT / 'native-no-window-solar/files' / CSV,
             after_csv=OUT / 'native-no-window-solar-sky0/files' / CSV,
             before_own=own(OUT / 'no-window-solar/actual-result.json.gz'),
             after_own=OUT / 'all-sky-zero/no-window-solar-result.json.gz'),
    ]
    results = []
    for test in tests:
        if not test['after_csv'].exists():
            results.append(dict(id=test['id'], label=test['label'], status='native_run_pending'))
            continue
        before, after = blocks(test['before_csv']), blocks(test['after_csv'])
        audit = profile_audit(before[0], after[0])
        # Every currently declared experiment keeps all 70 profiles identical.
        # A later flow experiment must explicitly declare its changed column.
        if not audit['identical']:
            raise ValueError('Unexpected profile change in ' + test['id'])
        native_before = values(before[1], 'Energy need for heating [Wh]')
        native_after = values(after[1], 'Energy need for heating [Wh]')
        own_after = own(test['after_own'])
        native_response = native_after - native_before
        own_response = own_after - test['before_own']
        reference_response = (values(after[2], 'Energy need for heating [Wh]')
                              - values(before[2], 'Energy need for heating [Wh]'))
        result = dict(id=test['id'], label=test['label'], status='diagnostic_compared',
            before_csv_sha256=sha(test['before_csv']), after_csv_sha256=sha(test['after_csv']),
            own_after_sha256=sha(test['after_own']), profile_audit=audit,
            source_shapes=dict(before=input_shape(test['before_csv']), after=input_shape(test['after_csv'])),
            native_before_kwh=float(native_before.sum() / 1000),
            native_after_kwh=float(native_after.sum() / 1000),
            our_before_kwh=float(test['before_own'].sum() / 1000),
            our_after_kwh=float(own_after.sum() / 1000),
            native_response_kwh=float(native_response.sum() / 1000),
            our_response_kwh=float(own_response.sum() / 1000),
            response_difference=difference(own_response, native_response),
            remaining_difference=difference(own_after, native_after),
            native_reference_response_kwh=float(reference_response.sum() / 1000),
            reference_changed_hours=int(np.sum(reference_response != 0)),
            original_source_files_modified=False, normative_acceptance=False,
            native_thermal_outputs_used_as_full_solver_inputs=False)
        results.append(result)
    report = dict(scope='Controlled response audit of the 4.4 percent thermal discrepancy',
                  complete=False, can_issue=False, full_czech_penb_validated=False,
                  expected_targets_modified=False, coefficients_fitted=False,
                  no_annual_match_promoted_to_acceptance=True,
                  experiments=results)
    (OUT / 'controlled-experiments.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    e = lambda value: html.escape(str(value))
    rows = []
    for r in results:
        if r['status'] != 'diagnostic_compared':
            rows.append('<tr><td>' + e(r['label']) + '</td><td colspan="5">Čeká na nativní výpočet</td></tr>')
            continue
        vals = [r['label'], f"{r['native_after_kwh']:.3f}", f"{r['our_after_kwh']:.3f}",
                f"{r['remaining_difference']['annual_kwh']:.3f}",
                f"{r['remaining_difference']['rms_w']:.3f}",
                f"{r['response_difference']['annual_kwh']:.3f}"]
        rows.append('<tr>' + ''.join('<td>' + e(x) + '</td>' for x in vals) + '</tr>')
    (OUT / 'controlled-experiments.html').write_text(
        '<!doctype html><html lang="cs"><meta charset="utf-8"><title>Řízené zkoušky Energie LT</title>'
        '<style>body{font:16px/1.5 system-ui;max-width:1150px;margin:40px auto;color:#203e39}'
        'table{border-collapse:collapse}td,th{padding:10px;border:1px solid #bccac7}aside{padding:18px;background:#fff1d8}</style>'
        '<h1>Řízené zkoušky příčiny rozdílu vůči Energii</h1>'
        '<aside>Porovnává se všech 8760 hodin i změna výsledku po zásahu; dobrý roční součet není přejímka a původní normové cíle se neupravují.</aside>'
        '<p>Všechny dokončené zásahy mají shodných 70 hodinových vstupních sloupců; změna konstrukčního nebo globálního parametru je doložená odděleně nativním formulářem a protokolem.</p>'
        '<table><tr><th>Zkouška</th><th>Energie kWh</th><th>Náš výpočet kWh</th><th>Zbývající rozdíl kWh</th>'
        '<th>Hodinová RMS W</th><th>Rozdíl účinku zásahu kWh</th></tr>' + ''.join(rows) + '</table>'
        '<p><a href="controlled-experiments.json">Přesná data, kontroly vstupů a kontrolní součty</a></p></html>')
    print(json.dumps([{k: r[k] for k in ['id', 'status', 'native_response_kwh', 'our_response_kwh',
        'remaining_difference'] if k in r} for r in results], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    run()
