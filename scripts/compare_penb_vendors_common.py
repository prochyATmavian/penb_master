"""Compare new native vendor exports without fitting inputs to their outputs.

Run with the bundled workspace Python (openpyxl/numpy); vendor files stay intact.
This is a controlled heat-need experiment, never a whole-PENB acceptance test.
"""
import argparse
import csv
import hashlib
import html
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-vendor-common-case-2026-10-22'


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def native_csv(path):
    records = list(csv.reader(path.read_text(encoding='cp1250').splitlines(), delimiter=';'))
    starts = [i for i, r in enumerate(records) if r and r[0] == 'Hour']
    if len(starts) != 3:
        raise ValueError('New Energie export must contain input, actual and reference blocks')
    result = []
    for first, last in zip(starts, starts[1:] + [len(records)]):
        rows = [r for r in records[first + 1:last] if r and r[0].isdigit()]
        if [r[0] for r in rows] != [str(i) for i in range(1, 8761)]:
            raise ValueError('Native hours are incomplete or unordered')
        result.append((records[first], rows))
    return result


def column(block, label):
    names, rows = block
    if names.count(label) != 1:
        raise ValueError('Ambiguous/missing native column: ' + label)
    i = names.index(label)
    return np.array([float(r[i].replace(',', '.')) for r in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', default='energie-run-002', choices=['energie-run-001', 'energie-run-002'])
    parser.add_argument('--stem', default='comparison')
    args = parser.parse_args()
    if not args.stem.replace('-', '').isalnum():
        raise ValueError('Invalid report stem')
    dp = OUT / 'deksoft/data_hodnocena_budova_1006890.xlsx'
    ep = OUT / args.run / 'Demo LT 2026_HodinovaData_Zona01.csv'
    book = load_workbook(dp, read_only=True, data_only=True)
    data = list(book['Z1'].iter_rows(min_row=4, values_only=True))
    book.close()
    if len(data) != 8760 or [r[0] for r in data] != list(range(1, 8761)):
        raise ValueError('DEKSOFT hours are incomplete or unordered')
    dek = np.array([float(r[6]) for r in data])  # W over an explicit one-hour step.
    blocks = native_csv(ep)
    energy = column(blocks[1], 'Energy need for heating [Wh]')
    if not np.all(np.isfinite(dek)) or not np.all(np.isfinite(energy)):
        raise ValueError('Non-finite heat need')
    audits = [dict(input='DEK: solar, people, appliances, lights and system gains',
                   expected='zero', passed=all(all(v == 0 for v in r[1:6]) for r in data)),
              dict(input='DEK: ventilation and leakage flows', expected='zero',
                   passed=all(all(v == 0 for v in r[14:17]) for r in data))]
    for label, target in [
        ('Temperature: heating [°C]', 20),
        ('Natural ventilation: air change rate in naturally ventilated part of zone [1/h]', 0),
        ('Forced ventilation: supply air flow [m3/h]', 0),
        ('Forced ventilation: exhaust air flow [m3/h]', 0),
        ('Lighting: required illuminance multiplied by factor for reduced power of area FCA [lx]', 0),
        ('Internal gains: people [W/m2]', 0),
        ('Internal gains: appliances [W/m2]', 0),
        ('Internal gains: additional sources [W]', 0),
        ('Natural ventilation: total air flow in [m3/h]', 0),
    ]:
        a = column(blocks[0], label)
        audits.append(dict(input='Energie: ' + label, expected=target,
                           minimum=float(a.min()), maximum=float(a.max()),
                           passed=bool(np.all(a == target))))
    diff = dek - energy
    months = np.array([(datetime(2001, 1, 1) + timedelta(hours=i)).month for i in range(8760)])
    monthly = [dict(month=m, deksoft_kwh=float(dek[months == m].sum() / 1000),
                    energie_kwh=float(energy[months == m].sum() / 1000),
                    difference_kwh=float(diff[months == m].sum() / 1000)) for m in range(1, 13)]
    report = dict(
        created_at=datetime.now().astimezone().isoformat(), case_id='VENDOR-COMMON-BOX-004', native_run=args.run,
        scope='Actual sensible space heating need, hourly, one synthetic zone; not a complete PENB',
        vendor_versions={'deksoft': 'ENERGETIKA 8.1.4 HOD', 'energie': 'Energie 2026.0 LT'},
        source_files={str(p.relative_to(ROOT)): sha(p) for p in (dp, ep, OUT / 'intended-case-004.json')},
        hours=8760, input_profile_checks=audits, input_profiles_match_intent=all(a['passed'] for a in audits),
        annual=dict(deksoft_kwh=float(dek.sum() / 1000), energie_kwh=float(energy.sum() / 1000),
                    dek_minus_energie_kwh=float(diff.sum() / 1000),
                    dek_minus_energie_percent=float(diff.sum() / energy.sum() * 100)),
        hourly=dict(max_abs_difference_wh=float(abs(diff).max()),
                    rms_difference_wh=float(np.sqrt(np.mean(diff ** 2))),
                    sum_abs_differences_kwh=float(abs(diff).sum() / 1000),
                    equal_within_energie_print_resolution_hours=int(np.sum(abs(diff) <= .0005)),
                    heating_on_off_disagreement_hours=int(np.sum((dek > .0005) != (energy > .0005)))),
        monthly=monthly, exact_whole_input_equivalence_verified=False,
        limitation='Native hidden/default choices and full reference/system calculation are not all independently verified.',
        output_fitting_performed=False, rounding_resolution_is_normative_tolerance=False,
        full_penb_verified=False, can_issue=False)
    if args.run == 'energie-run-002':
        prior = native_csv(OUT / 'energie-run-001/Demo LT 2026_HodinovaData_Zona01.csv')
        if prior[0] != blocks[0]:
            raise ValueError('Hourly profiles changed in the single-variable sky experiment')
        old = column(prior[1], 'Energy need for heating [Wh]')
        report['sky_experiment'] = dict(first_sky_delta_k=0, second_sky_delta_k=11,
            first_energie_kwh=float(old.sum() / 1000), second_energie_kwh=float(energy.sum() / 1000),
            change_kwh=float((energy - old).sum() / 1000), hourly_profiles_identical=True,
            remaining_difference_kwh=float(diff.sum() / 1000))
    (OUT / (args.stem + '.json')).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    with (OUT / (args.stem + '-hourly.csv')).open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['hour', 'month', 'deksoft_heat_need_Wh', 'energie_heat_need_Wh', 'dek_minus_energie_Wh'])
        writer.writerows((i + 1, months[i], dek[i], energy[i], diff[i]) for i in range(8760))
    with (OUT / (args.stem + '-monthly.csv')).open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(monthly[0]))
        writer.writeheader()
        writer.writerows(monthly)
    if args.run == 'energie-run-002':
        a, h, sky = report['annual'], report['hourly'], report['sky_experiment']
        fmt = lambda x, n=2: f'{x:,.{n}f}'.replace(',', ' ').replace('.', ',')
        table = ''.join(f"<tr><td>{m['month']}</td><td>{fmt(m['deksoft_kwh'])}</td>"
                        f"<td>{fmt(m['energie_kwh'])}</td><td>{fmt(m['difference_kwh'], 4)}</td></tr>" for m in monthly)
        checks = ''.join(f"<tr><td>{html.escape(x['input'])}</td><td>{'potvrzeno' if x['passed'] else 'NESHODA'}</td></tr>" for x in audits)
        page = f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>DEKSOFT × Energie — společný kontrolní případ</title><style>
body{{font:16px/1.55 system-ui,sans-serif;color:#17312b;background:#f3f5ef;margin:0}}main{{max-width:1020px;margin:auto;padding:32px 24px}}
h1{{font-size:34px;line-height:1.2}}h2{{font-size:22px;margin-top:36px}}.tag{{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:#507167}}
.box{{background:white;border:1px solid #ccd7cd;border-radius:12px;padding:20px;margin:22px 0}}.note{{border-left:4px solid #b88327;padding:12px 18px;background:#fff8e9}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}th,td{{padding:9px 12px;border-bottom:1px solid #dfe5dd;text-align:right}}th:first-child,td:first-child{{text-align:left}}small{{color:#50625d}}a{{color:#15664e}}summary{{cursor:pointer;font-weight:600}}
</style><main><div class="tag">RE:BUILD · skutečné běhy výrobců · 22. 10. 2026</div>
<h1>Vrátí dva programy stejné výsledky?</h1>
<p>Společný kontrolní případ: jedna zóna 80 m² / 216 m³, stěna 97,2 m² (U 0,30),
střecha 80 m² (U 0,20), podlaha nad exteriérem 80 m² (U 0,40); stálých 20 °C,
bez oken, větrání a tepelných zisků; hodinová klimadata MPO.</p>
<div class="box"><table><tr><th>Potřeba tepla na vytápění</th><th>kWh/rok</th></tr>
<tr><td>DEKSOFT ENERGETIKA 8.1.4 HOD</td><td>{fmt(a['deksoft_kwh'], 6)}</td></tr>
<tr><td>Energie 2026.0 LT</td><td>{fmt(a['energie_kwh'], 6)}</td></tr>
<tr><td>DEKSOFT − Energie</td><td><strong>{fmt(a['dek_minus_energie_kwh'], 6)} ({fmt(a['dek_minus_energie_percent'], 6)} %)</strong></td></tr></table></div>
<p>Maximum hodinové odchylky: <b>{fmt(h['max_abs_difference_wh'], 6)} Wh</b>;
RMS: {fmt(h['rms_difference_wh'], 6)} Wh;
shoda v rámci tiskového rozlišení Energie: {h['equal_within_energie_print_resolution_hours']} z 8 760 hodin.
Tiskové rozlišení není normová tolerance.</p>
<p>Součet absolutních hodinových odchylek je {fmt(h['sum_abs_differences_kwh'])} kWh;
roční odchylky se částečně vzájemně ruší. Příčina zbývající odchylky zatím není prokázaná,
proto ji nepřipisujeme konkrétní normové metodě ani chybě některého výrobce.</p>
<div class="note"><b>Rozsah závěru:</b> porovnává se skutečná potřeba tepla tohoto kontrolního případu.
Shoda celého PENB, referenční budovy, soustav, tříd a všech přípustných metod tím není prokázaná;
úplná ekvivalence skrytých výchozích voleb obou programů zatím není nezávisle potvrzena.</div>
<h2>Co způsobilo první velký rozdíl</h2>
<p>První běh Energie měl v převzaté testovací kopii rozdíl teploty oblohy a vzduchu 0 K.
Po sjednocení na 11 K se potřeba změnila z {fmt(sky['first_energie_kwh'])} na {fmt(sky['second_energie_kwh'])} kWh/rok,
tedy o {fmt(sky['change_kwh'])} kWh. Exportované hodinové provozní profily obou běhů Energie jsou totožné.
Původní rozdíl 6,42 % proto nelze vydávat za rozdíl výpočetních jader.</p>
<h2>Porovnání po měsících</h2><table><tr><th>Měsíc</th><th>DEKSOFT · kWh</th><th>Energie · kWh</th><th>Rozdíl · kWh</th></tr>{table}</table>
<h2>Kontrola vstupů a opakovatelnost</h2>
<p>Kapacita konstrukcí je sjednocena na 110 kJ/(m²K), rozložení D, vnitřní kapacita 10 kJ/(m²K).
Tři aktivní plochy, vypnutá půda, zemina, okna a vedlejší zisky jsou doložené zpětným čtením UI a protokoly.
Rozdílná zeměpisná šířka a albedo jsou v původních zadáních zachované; při nulové pohltivosti,
bez oken a větrání a při konstantním sálání se tyto parametry do porovnávané potřeby tepla neuplatňují.</p>
<details><summary>Kontroly všech 8 760 hodin</summary><table>{checks}</table></details>
<p>Uloženy jsou původní DKP/ZIP a XLSX DEKSOFTu, nativní úloha Energie, dva samostatné běhy,
hodinové CSV a přesné akce s jejich kontrolními součty; žádný výsledek nebyl dopočten laděním vstupů na cílový výstup.</p>
<p><a href="penb-vendor-common-case-2026-10-22.json">Strojový přehled</a> ·
<a href="penb-vendor-common-case-2026-10-22-hourly.csv">8 760 hodin v CSV</a> ·
<a href="penb-vendor-common-case-2026-10-22-monthly.csv">Měsíční srovnání v CSV</a></p>
<h2>Nezávislé srovnání na internetu</h2>
<p><a href="https://www.vut.cz/studenti/zav-prace/detail/143576?zp_id=143576">Magda Hlaváčová, VUT 2023: Energeticky úsporný penzion v Havlíčkově Brodě</a>
obsahuje porovnání DEKSOFTu a Energie 2020 (kap. C.2): hodnotí výsledky jako blízké, nikoli totožné;
uvádí například U stěny 0,160 proti 0,157 W/(m²K) při výběru materiálů z knihoven jednotlivých programů.
Jde o historický kontext, který nepoužíváme jako validační etalon dnešních verzí.</p>
<p><a href="https://forum.tzb-info.cz/27267-aktualni-informace-k-vypoctovym-nastrojum-pro-vyhodnoceni-penb-od-1-9-2024-diskuze-ke-clanku">Diskuze TZB-info k nástrojům od 1. 9. 2024</a>
má při kontrole 0 odpovědí a neobsahuje měření shody obou programů.
Aktuální nezávislý číselný benchmark se zveřejněnými totožnými vstupy se v provedeném hledání nepodařilo najít.</p>
<small>Výstup je výzkumné ověření softwaru; není vystaveným PENB. Poslední přepočet: {html.escape(report['created_at'])}.</small></main></html>'''
        (OUT / 'comparison.html').write_text(page)
        published = ROOT / 'web/verification/penb-vendor-common-case-2026-10-22.html'
        published.parent.mkdir(exist_ok=True, parents=True)
        published.write_text(page)
        for suffix in ('.json', '-hourly.csv', '-monthly.csv'):
            (published.parent / ('penb-vendor-common-case-2026-10-22' + suffix)).write_bytes(
                (OUT / (args.stem + suffix)).read_bytes())
    print(json.dumps({k: report[k] for k in ('annual', 'hourly', 'input_profiles_match_intent')}, indent=2))


if __name__ == '__main__':
    main()
