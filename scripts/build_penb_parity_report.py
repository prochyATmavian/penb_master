"""Publish a small local, source-bound parity report without licensed sources.

This reports executed evidence. It never changes an engine acceptance flag,
vendor result, norm target, calculation input, or the user's project database.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'artifacts/penb-parity-2026-10-26'


def read(relative):
    return json.loads((BASE / relative).read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    comparison = read('acceptance/B0-scored-pair001/comparison-frozen018-after-PDFpatch.json')
    h = next(c for c in comparison['comparisons'] if c['quantity'] == 'heating_need')
    document = read('systems/document/run005-pdf019/completion.json')
    visual = read('systems/document/run005-pdf019/visual-review.json')
    systems = read('systems/execution-receipt.json')
    iso = read('thermal/licensed-review-2026-10-26/315-provenance-check.json')
    reference = read('thermal/reference-B0/fresh-native1007957-comparison.json')
    purpose_resolution = read('thermal/reference-B0/purpose-export-resolution.json')
    nzeb = read('thermal/reference-profile/native-nzeb1007963/comparison-receipt.json')
    energie = read('systems/energie-B0/completion-receipt.json')
    diagnosis = read('thermal/energie-B0-diagnostic/baseline-diagnosis.json')
    plugin_http = read('acceptance/plugin078-release/full-HTTP-completion-receipt.json')
    pulse = read('thermal/energie-B0-diagnostic/PULSE-002-raw-clock-comparison.json')
    export_guard = read('acceptance/vendor-export-totals/completion-receipt.json')
    release = 'plugin079-release' if (BASE/'acceptance/plugin079-release/installation-verification.json').exists() else 'plugin078-release'
    installation = read('acceptance/'+release+'/installation-verification.json')
    plugin_version = installation['version']
    files = {}
    for name in ['report.pdf', 'replay.zip']:
        src = BASE / 'systems/document/run005-pdf019' / name
        shutil.copy2(src, output / name)
        files[name] = sha(src)
    if files['report.pdf'] != visual['report_sha256']:
        raise ValueError('Visual review belongs to a different PDF')
    regression_xml = BASE / 'coordinator/regression-pdf019/regression.xml'
    regression = None
    if regression_xml.exists():
        tree = ET.parse(regression_xml)
        cases = tree.findall('.//testcase')
        regression = dict(tests=len(cases), failures=len(tree.findall('.//failure')),
                          errors=len(tree.findall('.//error')), skipped=len(tree.findall('.//skipped')),
                          current_selection=True, sha256=sha(regression_xml))
        correction = BASE / 'coordinator/regression-pdf019/adjudication.json'
        if correction.exists():
            regression['correction'] = json.loads(correction.read_text())
    summary = dict(
        schema='penb-parity-local-report-v1', generated_at=datetime.now(timezone.utc).isoformat(),
        engine_change='PDF019: alternative outcomes; thermal engine018 retained',
        actual_B0=dict(native_run=1007933, hours=h['hours'], annual_kwh=h['annual_kwh'],
                       hourly=h['hourly'], arithmetic_checks=h['checks'],
                       status=comparison['status'], conditional=True),
        reference_control=dict(native_run=1007957,
            two_native_reference_exports_identical=reference['classification_and_requirement_numeric_data_identical'],
            named_PDF_has_distinct_purposes=True, classification_hourly_export_misbound=True,
            independent_NZEB_control_run=1007963, independent_NZEB_control_receipt_sha256=sha(BASE/'thermal/reference-profile/native-nzeb1007963/comparison-receipt.json'),
            legal_default_changed=False, universal_capacity_convention_accepted=False),
        energie_control=dict(run_id=energie['run_id'], version=energie['version'],
            actual_annual_kwh=diagnosis['comparisons']['actual']['native_heating_need_kwh'],
            full_input_equivalence_accepted=False, raw_receipt_sha256=sha(BASE/'systems/energie-B0/completion-receipt.json')),
        systems=dict(new_own_annuals=sum(c['new_annual_calls'] for c in systems['cases']),
                     cases=[c['case'] for c in systems['cases']], vendor_acceptance=False),
        document=dict(checks=document['checks'], passed=document['passed'], replay=document['replay']['status'],
                      pages=visual['pages_rendered'], visually_reviewed=True, data_complete_H_I=True,
                      requirements_satisfied=False, specialist_blank=True),
        iso=dict(summary=iso['summary'], targets_changed=False,
                 printed_precision_is_not_a_normative_threshold=True, all_causes_resolved=False),
        installed_plugin=dict(version=plugin_version, installation_receipt_sha256=sha(BASE/'acceptance'/release/'installation-verification.json')),
        installed078_HTTP_E2E=dict(checks=plugin_http['checks'], passed=plugin_http['passed'],
            MCP_calls=plugin_http['actual_MCP_calls'], tools=plugin_http['actual_MCP_catalogue_tools'],
            same_as_document_P9=False, scope='Independent synthetic software path; normative acceptance remains false.'),
        export_branch_guard=dict(production_tests=export_guard['tests']['new_production_tests_passed'],
            compared_tests=export_guard['tests']['combined_passed'], native_run_audit_1007957='classification_branch_mismatch',
            native_run_audit_1007963='consistent', normative_acceptance=False),
        energie_pulse=dict(original_prefix744_exact=pulse['original_prefix744_gate_passed'],
            actual_first_step_residual_w=pulse['roles']['actual']['operator_diagnostic'][1]['candidates']['actual_D']['observed_minus_predicted_power_w'],
            reference_D_first_step_residual_w=pulse['roles']['reference']['operator_diagnostic'][1]['candidates']['reference_D']['observed_minus_predicted_power_w'],
            global_clock_shift_applied=False, native_method_acceptance=False),
        regression=regression, files=files, can_issue=False, full_czech_penb_validated=False)
    summary['evidence'] = [dict(path=str((BASE/name).relative_to(ROOT)), sha256=sha(BASE/name)) for name in [
        'acceptance/B0-scored-pair001/comparison-frozen018-after-PDFpatch.json',
        'thermal/reference-B0/purpose-export-resolution.json',
        'thermal/reference-profile/native-nzeb1007963/comparison-receipt.json',
        'thermal/energie-B0-diagnostic/baseline-diagnosis.json',
        'thermal/energie-B0-diagnostic/PULSE-002-raw-clock-comparison.json',
        'acceptance/vendor-export-totals/completion-receipt.json',
        'systems/document/run005-pdf019/completion.json',
        'systems/document/run005-pdf019/visual-review.json',
        'acceptance/plugin078-release/full-HTTP-completion-receipt.json',
        'acceptance/'+release+'/installation-verification.json',
        'coordinator/regression-pdf019/adjudication.json',
        'coordinator/deployment-pdf019/deployment.json']]
    encoded = json.dumps(summary, ensure_ascii=False, indent=2) + '\n'
    (output/'summary.json').write_text(encoded)
    e = html.escape
    n = lambda x: f'{x:,.6f}'.replace(',', ' ').replace('.', ',')
    checks = summary['document']
    regression_text = ('Ještě běží.' if regression is None else
        f"{regression['tests']} případů; selhání {regression['failures']}, chyby {regression['errors']}, přeskočeno {regression['skipped']}.")
    if regression is not None and regression.get('correction'):
        regression_text += ' Jediný zastaralý očekávaný seznam norem byl opraven; opakované dvě dotčené kontroly prošly, backend se neměnil.'
    rows = [
        ('Skutečná potřeba B0', 'Numericky shodná v daném rozsahu',
         f"RE:BUILD {n(h['annual_kwh']['left'])} / DEKSOFT {n(h['annual_kwh']['right'])} kWh; všech 8 760 hodin."),
        ('Úplnost ekvivalentního zadání B0', 'Částečná',
         'Nezveřejněný počáteční stav uzlů a jednotlivé koeficienty přestupu zůstávají výslovně neuzavřené.'),
        ('Obě referenční budovy', 'Rozlišen výpočet od chyby exportu',
         'Základní přehled 1007957 správně uvádí 7 512,5 a 5 227,6 kWh, ale hodinový export klasifikace obsahuje požadavek; samostatný běh 1007963 reprodukuje předem vypočtenou klasifikační referenci I ve všech hodinách.'),
        ('Energie LT 2026.0', 'Čerstvý nezávislý běh dokončen',
         'Základní potřeba 7 884,983289 kWh se liší o 2,025220 kWh/rok; její referenční dynamika je bližší třídě D než referenční třídě I pozorované v DEKSOFTu.'),
        ('Jednohodinový impuls Energie', 'Předchozích 744 hodin přesně shodných',
         'Únorový impuls vyloučil obecný posun řádků; v odezvě zůstává rozdíl přibližně 1,4 W / 2,1 W, který nelze připsat inicializaci.'),
        ('Kontrola záměny exportu', 'Nový funkční CLI nástroj',
         '27 nových testů; společně s porovnávačem 64/64. Na skutečných souborech automaticky rozlišil chybnou větev 1007957 od konzistentního 1007963.'),
        ('Soustavy S02–S04', 'Vlastní bilanční kontroly prošly',
         '9 nových ročních výpočtů: oddělené plynové vytápění/TV, sdílený kotel a sezonní TČ; úplné srovnání soustav s oběma programy pokračuje.'),
        ('Podklady → uložené údaje → HTTP → PDF', f"{checks['passed']}/{checks['checks']}",
         '20 skupin syntetických podkladů, skutečný přepočet a následná reprodukce všech případů po 8 760 hodinách.'),
        ('Části H / I / K', 'Datově dokončeno',
         'Alternativy jsou přepočtené včetně kombinace, požadavky jsou vyhodnocené jako nesplněné a podpis specialisty zůstává prázdný.'),
        ('Šest současných zkoušek ISO', 'Rozdíly zachovány',
         '315 z 340 porovnání je mimo interval tiskové přesnosti; tento interval není předepsané normové kritérium přijetí.'),
        ('Regrese současného rozsahu', 'Samostatné softwarové testy', regression_text),
        ('Plugin '+plugin_version, 'Oficiálně nainstalováno',
         'Postup kontroluje oba referenční exporty proti pojmenovaným součtům PDF. Nezměněný MCP ve verzi 0.8.78 prošel dalších 68/68 integračních kontrol a 4 MCP volání v samostatné izolované třízónové úloze.'),
    ]
    problems = [
        ('Referenční kapacity', 'Je potřeba doložit použitelnou normovou volbu pro odlišné rozložení hmoty D v Energii a I v DEKSOFTu; shodné roční součty nenahrazují hodinovou shodu.'),
        ('Zbytkový rozdíl Energie', 'Je potřeba uzavřít číselné součinitele přestupu, konvektivní podíl a převod přímo zadaného U, které aktuální nativní protokol netiskne.'),
        ('Zemina a suterén', 'Je potřeba uzavřít význam účinného versus fyzického odporu a virtuální hranice mezi ISO 52016 a ISO 13370 na samostatných případech.'),
        ('Publikované výsledky ISO', 'Je potřeba dokončit zdrojový audit rozdílů hodinových výsledků bez přepisování původních cílů nebo tolerance.'),
        ('Celé srovnání soustav', 'Je potřeba stejný současný úplný případ s oběma referencemi a všemi použitými soustavami přepočítat v DEKSOFTu a Energii.'),
        ('ENEX', 'Uživatelem odložené ověření XSD a skutečného importu zůstává TODO; exportní koncept je v reprodukčním balíčku.'),
    ]
    page = '''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>RE:BUILD — ověření PENB 26. 10. 2026</title><style>
    *{box-sizing:border-box}body{font:16px/1.55 system-ui,sans-serif;color:#203935;background:#f2f4ef;margin:0}
    main{max-width:1140px;margin:auto;padding:44px 24px}h1{font-size:clamp(30px,4vw,47px);line-height:1.15;margin:12px 0 24px}
    h2{font-size:24px;margin:34px 0 14px}a{color:#0c6553}p{max-width:88ch}.label{letter-spacing:.13em;font-size:12px;font-weight:700}
    .notice{background:#fff5d7;border-left:5px solid #a96800;padding:18px 22px;border-radius:8px}.links{display:flex;flex-wrap:wrap;gap:12px;margin:24px 0}
    .links a{padding:12px 18px;background:#174d40;color:white;border-radius:6px;text-decoration:none}.links a.secondary{background:white;color:#174d40;border:1px solid #174d40}
    .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px;margin:24px 0}.card{background:white;border-radius:10px;padding:20px}.value{font-size:30px;font-weight:650}
    table{width:100%;border-collapse:collapse;background:white}td,th{text-align:left;padding:16px;vertical-align:top;border-bottom:1px solid #dce4de}th{background:#dfe8e1}td:first-child{font-weight:600;width:24%}td:nth-child(2){width:24%}
    li{margin:13px 0}small{color:#53645e}.scroll{overflow-x:auto}.mono{font-family:ui-monospace,monospace;font-size:13px;overflow-wrap:anywhere}
    </style><main><div class="label">RE:BUILD · SKUTEČNĚ PROVEDENÉ OVĚŘENÍ · 26. 10. 2026</div>
    <h1>Od podkladů k pracovnímu PENB</h1>
    <div class="notice"><strong>Dokumentový průchod funguje; úplné normové ověření a srovnání programů není uzavřené.</strong><br>
    Přiložené PDF je nepodepsaný výsledek syntetické zkoušky a není vyhotoveným platným PENB konkrétní budovy.</div>
    <div class="links"><a href="report.pdf">Otevřít 30stránkový pracovní výstup</a><a class="secondary" href="replay.zip">Reprodukční balíček</a><a class="secondary" href="summary.json">Strojový přehled</a></div>
    <div class="cards"><div class="card"><div class="label">B0 · SHODA S DEK</div><div class="value">8 760 hodin</div><small>Rozdíl roční potřeby přibližně 3 × 10⁻¹² kWh, podmíněný doloženým rozsahem vstupů.</small></div>
    <div class="card"><div class="label">CELÝ DOKUMENTOVÝ PRŮCHOD</div><div class="value">19 / 19</div><small>Uložené podklady, přepočet, PDF i skutečná reprodukce.</small></div>
    <div class="card"><div class="label">SOUSTAVY</div><div class="value">9 ročních běhů</div><small>Samostatné vlastní kontroly tří soustav a obou referencí.</small></div></div>
    <h2>Co je ověřené</h2><div class="scroll"><table><thead><tr><th>Oblast</th><th>Stav</th><th>Důkaz a rozsah</th></tr></thead><tbody>'''
    page += ''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in row)+'</tr>' for row in rows)
    page += '</tbody></table></div><p>Rozložení hmoty D znamená hmotu rozloženou v konstrukci, I ji soustředí u vnitřního povrchu; tato volba ovlivňuje rychlost změn teplot a není energetickou třídou PENB.</p><h2>Co ještě brání úplnému převzetí</h2><ul>'
    page += ''.join('<li><strong>'+e(title)+':</strong> '+e(text)+'</li>' for title,text in problems)
    page += '''</ul><p>Shoda s jedním programem není automaticky důkaz souladu s ČSN; rozdílné referenční konvence zůstávají oddělené a právní parametry se nepřizpůsobují cílovému výsledku.</p>
    <h2>Ověřitelnost</h2><p>Numerické výsledky původního tepelného enginu018 zachovávají svou identitu; PDF019 obsahuje opravu označení neposuzovaných alternativ. Licencované normy, přihlášení a osobní podklady nejsou součástí této stránky.</p>
    <small>PDF SHA-256: <span class="mono">'''+files['report.pdf']+'''</span><br>Automatické testy, úplnost dokumentu, shoda výpočtů a normová přejímka jsou samostatné kontroly.</small></main></html>'''
    (output/'index.html').write_text(page)
    # Only whitelisted synthetic/public summary outputs are published here.
    for p in output.glob('*'):
        if p.suffix in {'.json', '.html'} and any(s in p.read_text() for s in ['access_key=', 'Sponzorovaná norma -', 'jakub.prochazka@']):
            raise ValueError('Private material in local verification output')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'web/verification/penb-parity-2026-10-26')
    args = parser.parse_args()
    result = build(args.output.resolve())
    print(json.dumps(dict(status='local_report_written', can_issue=result['can_issue'], files=result['files'])))
