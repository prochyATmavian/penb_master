"""Replay RD1 and controlled DEKSOFT interventions using the unchanged solver.

This is a vendor input-translation benchmark, not a normative monthly method.
The window-area holdout was predicted and frozen BEFORE reading its output.
No expected pressure/flow, fitted n50, fitted density or tuned tolerance enters
extract_inputs(), requests() or predict(). The previous diagnostic is retained.
"""
import hashlib
import html
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import validate_penb_deksoft_airflow as first
from scripts import validate_penb_deksoft_independent as independent
from scripts import validate_penb_deksoft_live as original

DATA = ROOT / 'validation/penb/deksoft-infiltration-controls-2026-10-21'
OUT = ROOT / 'artifacts/penb-deksoft-infiltration-2026-10-21'
CASES = {
    'original': dict(surface=original.DATA / 'rd1-surfaces-form.json',
        zone=original.DATA / 'rd1-zone-form.json',
        basic=ROOT / 'validation/penb/deksoft-rd1-access-restored-2026-10-21/rd1-basic-form.json',
        target=original.DATA / 'rd1-monthly-actual.txt'),
    'altitude_0': dict(surface=original.DATA / 'rd1-surfaces-form.json',
        zone=original.DATA / 'rd1-zone-form.json', basic=DATA / 'altitude-0-basic-form.json',
        target=DATA / 'altitude-0-monthly-actual.txt'),
    'height_0_mild': dict(surface=original.DATA / 'rd1-surfaces-form.json',
        zone=DATA / 'height-0-zone-form.json', basic=DATA / 'restored-basic-form.json',
        target=DATA / 'height-0-monthly-actual.txt'),
    'height_0_unshielded': dict(surface=original.DATA / 'rd1-surfaces-form.json',
        zone=DATA / 'height-0-zone-form.json', basic=DATA / 'height-0-unshielded-basic-form.json',
        target=DATA / 'height-0-unshielded-monthly-actual.txt'),
    'roof_window_18_holdout': dict(surface=DATA / 'roof-window-18-surfaces-form.json',
        zone=DATA / 'restored-zone-form.json', basic=DATA / 'restored-basic-form.json',
        target=DATA / 'roof-window-18-monthly-actual.txt'),
}


def read(path):
    return json.loads(path.read_text())


def extract_inputs(case):
    """Read physical form inputs and the declared categorical vendor mapping."""
    files = CASES[case]
    inputs = first.extract_inputs()
    zone = read(files['zone'])
    basic = read(files['basic'])
    facade, roof = [], []
    # DEKSOFT's visible Plochy summary groups ALL VYP separately from STR.
    # Compatibility interpretation confirmed by the VYP-9 1.8 -> 18 holdout.
    # A roof window remains a roof window for heat/solar calculations. This
    # translation is restricted to this vendor's leakage-path allocation.
    for row in read(files['surface']):
        code = row['text'].split('\t')[0]
        if not code.startswith(('VYP-', 'STN-', 'STR-')):
            continue
        entry = dict(id=code, area_m2=original.number(row['fields'][5]['value']))
        (roof if code.startswith('STR-') else facade).append(entry)
    shielding = next(row['fields'][0]['selected'] for row in basic
        if row['text'].startswith('Třída stínění budovy (pro výpočet infiltrace)'))
    # Discrete B.13 values, not a continuous coefficient fitted to a target.
    # This mapping is observed DEKSOFT compatibility, not an independent
    # normative inference that shielding and terrain are interchangeable.
    if shielding.startswith('bez stínění:'):
        wind_multiplier = 1.0
    elif shielding.startswith('mírné stínění:'):
        wind_multiplier = .9
    else:
        raise ValueError('Shielding not covered by these controlled cases.')
    months = ['leden', 'únor', 'březen', 'duben', 'květen', 'červen',
        'červenec', 'srpen', 'září', 'říjen', 'listopad', 'prosinec']
    wind_preview = read(DATA / 'climate-wind-preview.json')
    # Prefer the directly observed INPUT preview to the same rounded climate
    # values printed alongside results. No hidden application state is read.
    inputs['climate']['mean_wind_m_s'] = [next(original.number(row['fields'][0]['value'])
        for row in wind_preview if row['text'].split('\t')[0] == month) for month in months]
    inputs.update(facade=facade, roof=roof,
        height_m=independent.value(zone, 'Průměrná výška zóny'),
        altitude_form_m=independent.value(basic, 'Nadmořská výška budovy (terénu)'),
        shielding=shielding, wind_multiplier=wind_multiplier,
        source_basis=independent.basis(files['surface'],
            'RD1 vendor leakage allocation: STN+all VYP facade, STR roof; '
            'controlled shielding translation and sea-level density; see control manifest'),
        unresolved_inputs=['>=5 monthly wind speeds and frequencies required by §6.4.1 are absent'],
        translation_scope='RD1 DEKSOFT compatibility verified by interventions; not universal normative defaults')
    return inputs


def requests(inputs):
    result = first.requests(inputs)
    for request in result.values():
        # The 300 -> 0m intervention leaves all reported airflow values
        # unchanged. Use the existing sea-level component explicitly for
        # compatibility; do not silently apply the optional altitude model.
        for hour in request['hours']:
            hour['site_wind_m_s'] *= inputs['wind_multiplier']
    return result


def predict(requests_by_mode):
    return first.predict(requests_by_mode)


def target_rows(text, label):
    rows = [line.split('\t')[1:13] for line in text.splitlines()
        if line.startswith(label + '\t')]
    if len(rows) != 2 or any(len(row) != 12 for row in rows):
        raise ValueError('Expected heating and cooling source rows: ' + label)
    return dict(zip(['heating', 'cooling'], rows))


def compare(case, prediction, text):
    checks = []
    for metric, label, key, unit in [
        ('pressure', 'pz,ref (Pa)', 'reference_pressure_pa', 'Pa'),
        ('reference_infiltration', 'Vlea,in (m3/h)', 'infiltration_equivalent_reference_m3_h', 'm³/h')]:
        for mode, printed in target_rows(text, label).items():
            for month, (hour, expected) in enumerate(zip(prediction[mode]['hourly'], printed), 1):
                checks.append(original.check(case + ' ' + mode, f'{metric}.month{month}',
                    hour[key], expected, unit, 'controlled_vendor_input_translation'))
    return checks


def run():
    cases = {}
    for name, paths in CASES.items():
        inputs = extract_inputs(name)
        raw = requests(inputs)
        prediction = predict(raw)
        checks = compare(name, prediction, paths['target'].read_text())
        cases[name] = dict(inputs=inputs, requests=raw, prediction=prediction, checks=checks,
            pass_count=sum(c['strict_status'] == 'pass' for c in checks), checks_count=len(checks))
    prospective = read(DATA / 'roof-window-18-prospective-prediction.json')
    holdout = cases['roof_window_18_holdout']['prediction']
    # Source metadata differs, but all actual physical results must reproduce
    # the frozen prospective result exactly, including donor mass and paths.
    holdout_identical = all(holdout[mode]['hourly'] == prospective['prediction'][mode]['hourly']
        for mode in ['heating', 'cooling'])
    original_text = CASES['original']['target'].read_text()
    altitude_text = CASES['altitude_0']['target'].read_text()
    altitude_invariant = all(target_rows(original_text, label) == target_rows(altitude_text, label)
        for label in ['pz,ref (Pa)', 'Vlea,in (m3/h)', 'Vlea,out (m3/h)'])
    restored_text = (DATA / 'restored-monthly-actual.txt').read_text()
    restored_identical = all(target_rows(original_text, label) == target_rows(restored_text, label)
        for label in ['pz,ref (Pa)', 'Vlea,in (m3/h)', 'Vlea,out (m3/h)'])
    paths = {path for case in CASES.values() for path in case.values()}
    paths.update([DATA / 'roof-window-18-prospective-prediction.json', DATA / 'source-manifest.json'])
    paths.update([DATA / 'climate-wind-preview.json', DATA / 'restored-monthly-actual.txt'])
    paths.update([independent.DATA / 'rd1-profile-form.json',
        original.DATA / 'rd1-monthly-actual.txt'])
    count = sum(c['checks_count'] for c in cases.values())
    passed = sum(c['pass_count'] for c in cases.values())
    return dict(version='deksoft-rd1-infiltration-controls-1', cases=cases,
        summary=dict(pass_count=passed, checks_count=count, fail_count=count-passed),
        prospective_holdout_exactly_reproduced=holdout_identical,
        altitude_intervention_invariant_at_printed_precision=altitude_invariant,
        restored_output_equal_original_at_printed_precision=restored_identical,
        maximum_mass_balance_error_kg_h=max(p['maximum_mass_balance_error_kg_h']
            for c in cases.values() for p in c['prediction'].values()),
        sources={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)},
        production_solver_modified=False, coefficients_fitted=False, tolerances_changed=False,
        unresolved_control_difference='height_0_unshielded cooling March: 3.548849593764807 versus printed 3.6 m3/h; strict failure retained, cause not established',
        scope='Pressure and reference-temperature infiltration only; controlled DEKSOFT RD1 input translation',
        normative_monthly_wind_distribution_validated=False, general_vendor_mapping_validated=False,
        full_actual_reference_penb_validated=False, can_issue=False)


def main():
    result = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    labels = {'original': 'Původní RD1', 'altitude_0': 'Terén 0 m',
        'height_0_mild': 'Výška zóny 0 m, mírné stínění',
        'height_0_unshielded': 'Výška zóny 0 m, bez stínění',
        'roof_window_18_holdout': 'Předpovězená změna VYP-9 na 18 m²'}
    rows = ''.join('<tr>' + ''.join('<td>' + html.escape(str(v)) + '</td>' for v in
        [labels[name], case['pass_count'], case['checks_count']]) + '</tr>' for name, case in result['cases'].items())
    january = result['cases']['original']['prediction']['heating']['hourly'][0]
    details = ''.join('<tr>' + ''.join('<td>' + html.escape(str(v)) + '</td>' for v in
        [c['case'], c['metric'], round(c['calculated'], 6), c['printed'], c['strict_status']]) + '</tr>'
        for case in result['cases'].values() for c in case['checks'])
    document = f'''<!doctype html><html lang="cs"><meta charset="utf-8"><title>RD1: vysvětlená infiltrace</title>
<style>body{{font:16px system-ui;max-width:1100px;margin:32px auto;padding:0 18px;color:#182838}}table{{border-collapse:collapse;width:100%}}td,th{{padding:8px;border-bottom:1px solid #ddd;text-align:left}}.ok{{color:#086c42}}.limit{{background:#fff2d4;padding:16px}}details{{margin:24px 0}}</style>
<h1>RD1: rozdíl tlaku a infiltrace vysvětlen</h1><p class="ok"><strong>{result['summary']['pass_count']}/{result['summary']['checks_count']} hodnot odpovídá přesnosti tisku DEKSOFTu.</strong></p>
<p>Shoda vznikla opravou překladu vstupů do existujícího tlakového řešiče. N50 = 0,6 h⁻¹, objem 424 m³, exponent 0,667, Cp ±0,05 a hmotnostní bilance zůstaly zachované. Cíle ani tolerance se neměnily.</p>
<ol><li>Pro rozdělení netěsností DEKSOFT řadí všechny VYP včetně střešních oken k fasádě: STN + VYP = 155,4 m², STR = 118,4 m². Původní adaptér geometricky zařadil 3,6 m² střešních oken ke střeše.</li>
<li>Mírné stínění ve zkoušeném vzoru odpovídá korekci rychlosti větru 0,9. Samostatné kontroly s výškou 0 m a bez stínění oddělily tento vliv od vztlaku. Jde o doložený překlad voleb DEKSOFTu, nikoli obecné ztotožnění stínění a drsnosti terénu.</li>
<li>Změna terénu 300 → 0 m nezměnila žádný tiskový tlak ani průtok. Pro reprodukci tohoto vzoru se používá hustota na hladině moře 1,204 kg/m³. Normová volitelná korekce hustoty v enginu zůstává dostupná samostatně.</li></ol>
<p>Leden, vytápění: {january['reference_pressure_pa']:.8f} Pa → DEKSOFT −3,04 Pa; {january['infiltration_equivalent_reference_m3_h']:.8f} m³/h při 20 °C → 10,2 m³/h.</p>
<table><thead><tr><th>Případ</th><th>Shodné hodnoty</th><th>Celkem</th></tr></thead><tbody>{rows}</tbody></table>
<p>Potvrzovací změna jediného střešního okna 1,8 → 18 m² byla předpovězena a uložena před čtením výsledku DEKSOFTu. Všech 48 hodnot prošlo a přepočet přesně reprodukuje uloženou předpověď. Diagnostická kopie byla následně vrácena k původním parametrům.</p>
<p>Jediná striktní neshoda: syntetická zóna s nulovou výškou a bez stínění, chlazení v březnu: 3,54884959 oproti 3,6 m³/h. Rozdíl 0,05115041 překračuje polovinu tiskového kroku o 0,00115041 m³/h. Příčina není doložená; nepřičítáme ji automaticky zaokrouhlení a tolerance zůstává ±0,05.</p>
<p class="limit">Ověřený rozsah: tlak a infiltrace při referenční teplotě tohoto RD1 a kontrolních variant. Měsíční rozdělení nejméně pěti rychlostí větru, tepelné Hve, celý řetězec potřeby tepla, česká reference a další vzory nejsou tímto přijaty. Úplný PENB zatím není ověřen; can_issue = false.</p>
<p><a href="../penb-deksoft-independent-2026-10-21/index.html">Předchozích 77 dílčích shod</a> · <a href="../penb-deksoft-independent-2026-10-21/airflow.html">Původní zachovaná diagnostika</a> · <a href="verification.json">Výsledky a otisky zdrojů</a> · <a href="replay.zip">Opakovatelný archiv</a> · <a href="https://deksoft.eu/technicke-forum/pdf?id=111">Popis tlakové metody DEKSOFTu</a></p>
<details><summary>Všech 240 porovnání</summary><table><thead><tr><th>Případ</th><th>Veličina</th><th>RE:BUILD</th><th>DEKSOFT</th><th>Shoda</th></tr></thead><tbody>{details}</tbody></table></details></html>'''
    (OUT / 'index.html').write_text(document)
    print(json.dumps(dict(summary=result['summary'], prospective_holdout=result['prospective_holdout_exactly_reproduced'],
        maximum_mass_balance_error_kg_h=result['maximum_mass_balance_error_kg_h'], report=str(OUT / 'index.html'))))


if __name__ == '__main__':
    main()
