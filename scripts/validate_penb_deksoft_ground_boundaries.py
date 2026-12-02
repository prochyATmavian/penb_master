"""DEKSOFT ground-boundary compatibility, from physical inputs only.

The vendor's C.4 interpretation allocates the Annex D edge correction to
the monthly temperature difference. Keep it separate from the production
ISO13370 distributed-U route and its separate wall/floor junction psi.
This audit does not accept that interpretation as the complete Czech method.
"""
import copy
import hashlib
import html
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import validate_penb_deksoft_ventilation as prior
from scripts import validate_penb_deksoft_independent as physical
from scripts import validate_penb_deksoft_live as parse

DATA = ROOT / 'validation/penb/deksoft-ground-bridges-2026-10-22'
OUT = ROOT / 'artifacts/penb-deksoft-ground-bridges-2026-10-22'
CASES = {
    'annual_zero_bridges': ('bridge-zero-surfaces.json', 'bridge-zero-actual.txt', 'bridge-zero-prospective.json'),
    'monthly_zero_bridges': ('ground-month-confirmed-surfaces.json', 'ground-month-actual.txt', 'ground-month-prospective.json'),
    'annual_depth_1m': ('ground-depth1-surfaces.json', 'ground-depth1-actual.txt', 'ground-depth1-prospective.json'),
}


def read(name):
    return json.loads((DATA / name).read_text())


def selected(rows, label):
    matches = [r for r in rows if r['text'].split('\t')[0].strip() == label]
    if len(matches) != 1 or len(matches[0]['fields']) != 1:
        raise ValueError('Ambiguous source selection: ' + label)
    return matches[0]['fields'][0]['selected']


def extract_inputs(name):
    surfaces = read(CASES[name][0])
    p = prior.extract_inputs('explicit_area_repeat')
    zone = read('zone-confirmed.json')
    vent = read('ventilation-confirmed.json')
    if physical.radio_value(zone, 'Násobnost výměny vzduchu v prostoru při tlakovém rozdílu 50 Pa') != 0:
        raise ValueError('This experiment requires zero leakage, not a fitted infiltration flow.')
    if p['pressure']['volume_m3'] != physical.value(zone, 'Objem vzduchu v zóně'):
        raise ValueError('Zone volume changed.')
    p['net_area_m2'] = physical.value(zone, 'Čistá podlahová plocha zóny')
    p['capacity_j_m2k'] = 1000 * physical.value(zone, 'Celková vnitřní účinná tepelná kapacita zóny – vztaženo k Af,int')
    p['heating_recovery'] = physical.value(vent, 'Účinnost systému zpětného získávání tepla (rekuperace) ve VZT pro režim vytápění') / 100
    p['cooling_recovery'] = physical.value(vent, 'Účinnost systému zpětného získávání chladu (rekuperace) ve VZT pro režim chlazení') / 100
    envelope = p['envelope']
    envelope['exterior'] = [dict(area_m2=parse.number(r['fields'][5]['value']),
        u_w_m2k=parse.number(r['text'].split('\t')[3])) for r in surfaces
        if r['text'].split('\t')[0].startswith(('VYP-', 'STN-', 'STR-'))]
    bridges = physical.value(read('bridges-zero.json'), 'Přirážka na tepelné vazby')
    envelope['exterior_bridge_delta_u'] = envelope['ground_bridge_delta_u'] = bridges
    slab = envelope['slab']
    for key, label in [('exposed_perimeter_m', 'Exponovaný obvod podlahy na terénu'),
            ('area_m2', 'Plocha podlahy na terénu'),
            ('wall_thickness_m', 'Průměrná tloušťka obvodové stěny při exponovaném obvodu')]:
        slab[key] = physical.value(surfaces, label)
    slab['edge_insulation'][0]['width_or_depth_m'] = physical.value(surfaces, 'Hloubka svislé okrajové tepelné izolace')
    if selected(surfaces, 'Uvažovat měsíční kolísání měrných tepelných toků do zeminy') != 'NE':
        raise ValueError('Periodic-ground fluctuations are outside this audit.')
    mode = selected(surfaces, 'Způsob výpočtu tepelných ztrát konstrukcí přilehlých k zemině')
    if mode not in ['EN ISO 13 370 (θe,avg,year)', 'EN ISO 13 370 (θe,avg,month)']:
        raise ValueError('Unreviewed ground boundary.')
    return dict(physical=p, ground_mode=mode,
        compatibility_basis='DEKSOFT story141: uninsulated-edge U times annual delta plus P*edge_psi times monthly delta; fluctuations OFF',
        normative_ground_interpretation_accepted=False)


def predict(inputs):
    p = inputs['physical']
    result = prior.predict(p)
    envelope = p['envelope']
    e = physical.predict(envelope)
    slab = envelope['slab']
    edge_h = slab['exposed_perimeter_m'] * e['ground']['edge_insulation_psi_w_mk']
    annual = e['annual_temperature_c']
    monthly_mode = inputs['ground_mode'].endswith('month)')
    for mode, ti in [('heating', 20), ('cooling', 22)]:
        for i, row in enumerate(result['monthly'][mode]):
            te = p['pressure']['climate']['temperature_c'][i]
            if monthly_mode:
                average = calculation = e['htr_total_w_k']
            else:
                average = row['htr_average_w_k']
                calculation = average + edge_h * (annual - te) / (ti - te)
            row['htr_average_w_k'] = average
            row['htr_calculation_w_k'] = calculation
            for boundary, h in [('average', average), ('calculation', calculation)]:
                row['reported_' + boundary + '_time_constant_h'] = p['net_area_m2'] * p['capacity_j_m2k'] / (3600 * (h + row['hve_w_k']))
            row['transmission_kwh'] = calculation * (ti - te) * physical.DAYS[i] * 24 / 1000
            row['transmission_ventilation_kwh'] = row['transmission_kwh'] + row['ventilation_kwh']
    result['edge_h_w_k'] = edge_h
    result['ground_geometry'] = e['ground']
    result['boundary_interpretation'] = inputs['compatibility_basis']
    return result


def compare(name, prediction, target):
    checks = []
    for mode, letter in [('heating', 'H'), ('cooling', 'C')]:
        for metric, label, unit in [
            ('htr_average_w_k', f'Ht [W/K] : θint,{letter},avg', 'W/K'),
            ('htr_calculation_w_k', f'Ht [W/K] : θint,{letter},výp', 'W/K'),
            ('hve_w_k', f'Hv [W/K] : θint,{letter},výp', 'W/K'),
            ('reported_average_time_constant_h', f'τ{letter} (h) : θint,{letter},avg', 'h'),
            ('reported_calculation_time_constant_h', f'τ{letter} (h) : θint,{letter},výp', 'h'),
            ('transmission_kwh', f'QT,{letter} (kWh)', 'kWh'),
            ('ventilation_kwh', f'QV,{letter} (kWh)', 'kWh'),
            ('transmission_ventilation_kwh', f'QT+V,{letter} (kWh)', 'kWh')]:
            for month, (row, printed) in enumerate(zip(prediction['monthly'][mode], parse.protocol_row(target, label)), 1):
                checks.append(parse.check(name + ' ' + mode, f'{metric}.month{month}', row[metric], printed, unit,
                    'physical_input_vendor_ground_boundary_compatibility'))
    return checks


def run():
    cases = {}
    for name, (_, target, prospective) in CASES.items():
        inputs = extract_inputs(name)
        prediction = predict(inputs)
        checks = compare(name, prediction, (DATA / target).read_text())
        before = read(prospective)
        exact = all(row == old for mode in ['heating', 'cooling'] for row, old in
            zip(prediction['monthly'][mode], before['prediction']['monthly'][mode]))
        cases[name] = dict(inputs=inputs, prediction=prediction, checks=checks,
            pass_count=sum(c['strict_status'] == 'pass' for c in checks), checks_count=len(checks),
            prospective_monthly_exactly_reproduced=exact,
            initial_boundary_hypothesis_retained=name == 'annual_zero_bridges')
    passed = sum(c['pass_count'] for c in cases.values())
    total = sum(c['checks_count'] for c in cases.values())
    # The older RD1 cases become additional holdbacks; no targets enter predict.
    older = {}
    for name in ['normal', 'zero_leakage', 'zero_leakage_no_recovery', 'explicit_area_repeat']:
        prediction = predict(dict(physical=prior.extract_inputs(name),
            ground_mode='EN ISO 13 370 (θe,avg,year)', compatibility_basis='DEKSOFT story141',
            normative_ground_interpretation_accepted=False))
        target = (prior.DATA / prior.CASES[name]['target']).read_text()
        checks = [c for c in compare(name, prediction, target) if c['metric'].startswith(
            ('htr_calculation_', 'reported_calculation_', 'transmission_'))]
        older[name] = dict(checks=checks, pass_count=sum(c['strict_status'] == 'pass' for c in checks), checks_count=len(checks))
    return dict(version='deksoft-ground-boundaries-1', cases=cases,
        summary=dict(pass_count=passed, checks_count=total, fail_count=total-passed), older_new_metrics=older,
        initial_rejected_hypothesis=read('bridge-zero-initial-comparison.json'),
        vendor_c4_edge_correction_is_monthly=True, production_engine_modified=False,
        coefficients_fitted=False, normative_ground_interpretation_accepted=False,
        seasonal_tau_method_accepted=False, full_czech_penb_validated=False, can_issue=False,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(DATA.iterdir()) if p.is_file()})


def main():
    result = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    rows = ''.join('<tr>'+''.join('<td>'+html.escape(str(x))+'</td>' for x in
        [name, c['pass_count'], c['checks_count'], c['prospective_monthly_exactly_reproduced']])+'</tr>'
        for name,c in result['cases'].items())
    older_pass = sum(c['pass_count'] for c in result['older_new_metrics'].values())
    older_total = sum(c['checks_count'] for c in result['older_new_metrics'].values())
    (OUT / 'index.html').write_text(f'''<!doctype html><html lang="cs"><meta charset="utf-8">
<title>DEKSOFT: zemina a měsíční energie</title><style>body{{font:16px/1.55 system-ui;max-width:1100px;margin:30px auto;padding:20px;color:#203330}}table{{border-collapse:collapse;width:100%}}td,th{{padding:9px;border-bottom:1px solid #ddd;text-align:left}}.limit{{background:#fff2d4;padding:18px}}img{{max-width:100%}}</style>
<h1>RD1: zemní hranice a měsíční ztráty</h1>
<p><strong>Nové živé experimenty: {passed_text(result)}.</strong> Dalších {older_pass}/{older_total} dosud nekontrolovaných hodnot výpočtového Ht, tau a energie ve čtyřech uložených variantách.</p>
<p>Průměrný Ht není totožný s výpočtovým Ht. Výrobce při roční zemní hranici násobí plošný tok podlahou ročním rozdílem teplot, ale záporný příspěvek okrajové izolace měsíčním rozdílem. Zimní účinek izolace je proto silnější. Geometrie a ψ jsou vypočtené z původních vstupů stávajícím komponentem; žádný součinitel není doladěný na cíle.</p>
<p>Nulová paušální přirážka rozdíl neodstranila. Kontrola s měsíční zemní hranicí oba Ht sjednotila. Nová předpověď pro hloubku svislé izolace 1 m byla uložena před spuštěním a čtením výsledku. Původní chybná předpověď pro roční hranici zůstává zachovaná.</p>
<table><thead><tr><th>Případ</th><th>Shod</th><th>Kontrol</th><th>Původní předpověď shodná</th></tr></thead><tbody>{rows}</tbody></table>
<p>Ověřené veličiny: průměrný a výpočtový Ht, Hv, vykazované obě časové konstanty, energie prostupem, větráním a jejich součet; vytápění i chlazení, 12 měsíců.</p>
<p class="limit">Jde o kompatibilitu s doloženým postupem DEKSOFTu. Příspěvek okrajové izolace přílohy D a samostatné ψ styku stěna–podlaha v C.4 nelze bez dalšího ztotožnit. Produkční ISO13370 nebyla změněna; normové přijetí této interpretace, sezonní tau, solární převod, potřeba tepla, soustavy a celý PENB zůstávají otevřené. can_issue=false.</p>
<p>Zdroj výrobce: <a href="https://deksoft.eu/technicke-forum/technicka-knihovna/story-141">Tepelné ztráty zeminou: roční vs. měsíční teplota</a>. Oficiálně prohlédnuto: ČSN EN ISO13370:2019, kat.508211, C.3/C.4 a příloha D. Chráněné texty ani jejich snímky nejsou uložené.</p>
<p><a href="verification.json">Podrobné výsledky</a> · <a href="replay.zip">Opakovatelný archiv</a> · <a href="../penb-deksoft-ventilation-2026-10-21/index.html">Předchozí sada 600/600</a></p></html>''')
    print(json.dumps(dict(summary=result['summary'], older_new_metrics=dict(pass_count=older_pass, checks_count=older_total)), ensure_ascii=False))


def passed_text(r):
    return f"{r['summary']['pass_count']}/{r['summary']['checks_count']} hodnot při přesnosti tisku DEKSOFTu"


if __name__ == '__main__':
    main()
