"""Summarize actual 0.8.26 evidence without upgrading working output to PENB."""
import hashlib
import html
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-current-validation'


def read(path):
    return json.loads(path.read_text())


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render(r):
    e = lambda x: html.escape(str(x), quote=True)
    def issue(row):
        return ('<section><h3>' + e(row.get('title', row.get('id', 'Neshoda'))) + '</h3>'
                + ('<p><b>Doplněno:</b> ' + e(row['progress']) + '</p>' if row.get('progress') else '')
                + '<p><b>Důvod:</b> ' + e(row['reason']) + '</p><p><b>Řešení:</b> '
                + e(row['proposed_resolution']) + '</p>'
                + ('<p><b>Přejímka:</b> ' + e(row['acceptance_criteria']) + '</p>' if row.get('acceptance_criteria') else '')
                + '</section>')
    standards = ''.join('<tr><td>' + e(x['fields']['Označení zákl. dokumentu'])
                        + '</td><td>' + e(x['fields']['Datum vydání'])
                        + '</td><td><a href="' + e(x['url']) + '">' + e(k)
                        + '</a></td></tr>' for k, x in r['standards'].items())
    old = ''.join('<tr><td>' + e(x['case']) + '</td><td>' + e(x['metric'])
                  + '</td><td>' + e(x['current_review_status'])
                  + '</td><td>fail zachován</td></tr>' for x in r['previous_fourteen_discrepancies'])
    result = '<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
    result += '<title>RE:BUILD 0.8.26 – aktuální reference a stav PENB</title><style>'
    result += 'body{max-width:1100px;margin:36px auto;padding:0 24px;font:16px/1.6 system-ui;color:#173b3a}h1{line-height:1.2}section{border:1px solid #ccd9d8;padding:16px;margin:20px 0;border-radius:8px}table{border-collapse:collapse;width:100%}td,th{padding:8px;border-bottom:1px solid #ccd9d8;text-align:left;overflow-wrap:anywhere}.status{background:#fff2d8;padding:20px;border-left:5px solid #a46c18}a{color:#1b6464}.scroll{overflow-x:auto}small{color:#526965}</style>'
    result += '<h1>RE:BUILD 0.8.26 – ověření podle platných vydání</h1><p class="status"><b>Ověřené dílčí změny jsou nasazené; úplný modul pro platný PENB hotový není.</b><br>Pracovní PDF nelze vydat jako PENB ani považovat za dokončený průkaz čekající pouze na podpis.</p>'
    result += '<p>Kontrola katalogů k 19. 10. 2026; platnost vydání sama nepotvrzuje správnost implementace jeho metod.</p>'
    result += '<h2>Co je doplněné</h2><ul><li>Výchozí validace spouští pouze příklady přiřazené k platným konkrétním vydáním a současným českým pravidlům.</li><li>Spádová izolace podle ISO 6946, přílohy E: obdélníky a všechny tři trojúhelníkové případy, skutečná geometrie, kontrola sklonu do 5 %, integrace prostupu tepla bez náhrady průměrnou tloušťkou.</li><li>Zapuštěné a šikmé mechanické kotvy podle F.5: skutečná délka průniku a kontrola geometrie; nepodporované kombinace zůstávají odmítnuté.</li><li>Obě větve jsou v API, nainstalovaném pluginu, ročním pracovním výpočtu, PDF i přesně reprodukovatelném balíčku.</li></ul>'
    result += '<h2>Skutečně provedené kontroly</h2><ul><li>107 testů implementace prošlo: 106 cílených testů a jeden celý roční průchod.</li><li>183 aktuálních dílčích zdrojových kontrol: 180 shod a 3 zachované striktní neshody; jde o komponenty, nikoli přejímku celého PENB.</li><li>Jeden výslovně syntetický případ, 3 zóny, 4 × 8760 hodin, 14 vizuálně zkontrolovaných stran PDF a přesná reprodukce z izolovaného enginu.</li><li>Plugin 0.8.26: 148 nástrojů, 6 skutečně ověřených volání; web zobrazuje 180/183 a dvě nevysvětlené neshody správně nerozpoznává jako vysvětlené.</li><li>9 uložených projektových dokumentů a 749 souborů předchozích vydání zůstalo beze změny.</li></ul>'
    result += '<p><a href="annual/tapered-and-recessed/report.pdf">Syntetický pracovní podklad v PDF</a> · <a href="annual/tapered-and-recessed/replay.zip">Reprodukční vstupy</a> · <a href="annual/runtime/engine.zip">Přesný engine</a></p>'
    result += '<h2>Platná vydání zařazená do registru</h2><div class="scroll"><table><tr><th>Označení</th><th>Vydání</th><th>Katalog ČAS</th></tr>' + standards + '</table></div>'
    result += '<h2>Tři zachované číselné neshody</h2><p>Původní cíle a tolerance se neposouvají; slučitelnost intervalů zaokrouhlení není důkazem jeho příčiny.</p>'
    result += ''.join(issue(x) for x in r['strict_reference_failures'])
    result += '<h2>Povinné hodinové zkoušky ISO 52016-1</h2><p>600, 640, 900, 940, 600FF a 900FF nadále nejsou přijaté a všechny blokují dokončení PENB; novější demonstrace EPB je nenahrazuje.</p>'
    result += issue(dict(title='Šest hodinových zkoušek', **{k: r['required_hourly_acceptance_tests'][0][k] for k in ['reason', 'proposed_resolution']}))
    result += '<h2>Přezkum původních 14 neshod</h2><p>Deset čerpá z historického právního zadání a čtyři nemají potvrzenou metodu a rozlišené korekce; žádná není nově označena za úspěšný test.</p><div class="scroll"><table><tr><th>Případ</th><th>Veličina</th><th>Důvod vyřazení z přejímky</th><th>Původní stav</th></tr>' + old + '</table></div>'
    seen = set()
    for x in r['previous_fourteen_discrepancies']:
        if x['current_review_status'] in seen:
            continue
        seen.add(x['current_review_status'])
        result += issue(dict(x, title=x['current_review_status']))
    result += '<h2>Novější veřejné podklady</h2><p>Projektové přílohy VUT z roku 2026 poskytly dvě veřejné sady; nativní výpočetní soubory zveřejněné nejsou, proto nenahrazují nezávislé úplné zadání.</p><ul><li><a href="https://www.vut.cz/studenti/zav-prace/detail/174792?zp_id=174792">Rodinný dům v Trnavě</a>: osm dílčích kontrol součtu převzaté roční bilance a současných faktorů, šest shod a dvě neshody; tepelné potřeby se tímto netestují.</li><li><a href="https://www.vut.cz/studenti/zav-prace/detail/169328?zp_id=169328">Mateřská škola Radvanice</a>: vyřazena ze současné přejímky primární energie pro rozpor použitého faktoru; samotné datum publikace není důkazem aktuálnosti zadání.</li></ul>'
    result += '<h2>Zbývající implementace a její ověření</h2>' + ''.join(issue(x) for x in r['remaining_engine_issues'])
    result += '<h2>Omezení zdrojů a způsob řešení</h2>' + ''.join(issue(x) for x in r['source_access_issues'])
    result += '<h2>Konkrétní možná součinnost</h2><ul>' + ''.join('<li>' + e(x['request']) + '</li>' for x in r['user_cooperation']) + '</ul><p>Samotné další přihlášení do sponzorovaného portálu neodstraní chybějící titul ani nedokončenou implementaci.</p>'
    result += '<h2>Doklady a opakování</h2><p><a href="verification.json">Souhrn JSON</a> · <a href="report.html">Dílčí zdrojové kontroly</a> · <a href="report.json">Jejich přesná data</a> · <a href="current-tests.txt">106 testů</a> · <a href="annual-tests.txt">Roční test</a> · <a href="pdf-qa-final/pdf-quality.json">Vizuální kontrola PDF</a> · <a href="pdf-qa-final/standalone-replay.json">Izolovaná reprodukce</a> · <a href="plugin-execution.json">6 skutečných volání pluginu</a> · <a href="deployment.json">Nasazení</a></p><p><small>EnergyPlus nebyl použit; podpis a údaje specialisty jsou prázdné; plné chráněné texty norem ani přihlašovací údaje nejsou součástí balíčku.</small></p></html>'
    return result


def finalize():
    baseline = read(OUT / 'baseline.json')
    assert all(sha(ROOT / p) == h for p, h in baseline['protected_artifacts'].items())
    with sqlite3.connect('file:' + str(ROOT / 'data/projects.sqlite3') + '?mode=ro', uri=True) as con:
        documents = {i: hashlib.sha256(d.encode()).hexdigest() for i, d in con.execute('select id,document from projects')}
    assert documents == baseline['project_documents'] and len(documents) == 9
    result = read(OUT / 'annual/tapered-and-recessed/result.json')
    source_hashes = {p.name: sha(p) for p in (ROOT / 'backend').glob('*.py')}
    assert source_hashes == result['source_hashes']
    assert not result['can_issue'] and not result['full_czech_penb_validated']
    assert all(v == '' for v in result['signature_block'].values())
    assert len(result['zones']) == 3 and len(result['cases']) == 4
    quality = read(OUT / 'pdf-qa-final/pdf-quality.json')
    replays = read(OUT / 'pdf-qa-final/standalone-replay.json')
    assert quality['visual_review_complete'] and quality['page_bounds_check'] == 'pass'
    assert sum(x['pages'] for x in quality['cases']) == 14
    assert len(replays) == 1 and replays[0]['status'] == 'reproduced'
    logs = [(OUT / f).read_text() for f in ['current-tests.txt', 'annual-tests.txt']]
    assert all(not re.search(r'\d+ failed', log) for log in logs)
    assert re.search(r'106 passed in', logs[0]) and re.search(r'1 passed, 5 warnings', logs[1])
    references = read(OUT / 'report.json')
    assert references['summary'] == dict(cases=9, passed_cases=7, failed_cases=2, checks=183, passed_checks=180, failed_checks=3, explained_source_conflicts=1, unexplained_failed_checks=2)
    assert references['validation_policy'] == 'current_editions_only'
    assert len(references['required_hourly_acceptance_tests']) == 6
    assert all(x['blocks_complete_penb'] and x['status'] == 'not_accepted' for x in references['required_hourly_acceptance_tests'])
    archive = references['previous_fourteen_discrepancies']
    assert len(archive) == 14 and all(x['strict_status'] == 'fail' and not x['acceptance_eligible'] for x in archive)
    package = read(OUT / 'plugin-package.json')
    plugin = read(OUT / 'plugin-execution.json')
    assert package['package_valid'] and not package['house_data_included']
    assert plugin['version'] == '0.8.26' and plugin['tools'] == 148 and plugin['actual_calls'] == 6
    assert plugin['transport_and_component_execution_verified'] and not plugin['project_mutated']
    old = read(ROOT / 'artifacts/penb-coupling/verification.json')
    failures = []
    for case in references['cases']:
        for check in case['checks']:
            if check['status'] != 'fail':
                continue
            explained = check.get('resolution', {}).get('status') == 'explained_premature_source_rounding'
            failures.append(dict(title=case['id'] + ' / ' + check['metric'],
                reason=check['resolution']['reason'], strict_status='fail', calculated=check['calculated'], expected=check['expected'],
                proposed_resolution=('Zachovat výpočet bez předčasného zaokrouhlení a získat nezávislý kontrolní příklad nebo opravu veřejného zdroje.' if explained else 'Získat původní nezaokrouhlenou bilanci a mezivýsledky nebo nový současný veřejný případ s dostatečně přesným zadáním a přepočítat součet bez posunu tolerancí.'),
                rounding_cause_proven=explained))
    assert len(failures) == 3
    issues = old['remaining_engine_issues']
    for item in issues:
        if item['id'] == 'norms':
            item['progress'] = 'Doplněn registr 10 platných konkrétních vydání a autorizovaná vizuální kontrola vybraných rovnic E.1–E.8 a F.5 ISO 6946; nejde o kontrolu všech národních voleb.'
        elif item['id'] == 'thermal':
            item['reason'] = 'Normová tepelná bilance zůstává neuzavřená, protože nepropojená větev neověřuje příčky a promíchávání podle přílohy D ani šest povinných hodinových zkoušek ISO 52016-1.'
    report = dict(version='0.8.26', complete=False, can_issue=False, can_generate_unsigned_penb=False,
        release_verification_complete=True, scope='Bounded current-edition components and a synthetic working document, not a completed Czech PENB.',
        assessed_on='2026-10-19', validation_policy='current_editions_only', software_tests=dict(passed=107, current_targeted=106, annual_integration=1, warnings=5),
        references=references['summary'], complete_penb_acceptance_cases=0, standards=references['standards'], strict_reference_failures=failures,
        previous_fourteen_discrepancies=archive, required_hourly_acceptance_tests=references['required_hourly_acceptance_tests'],
        newly_reviewed_public_sources=references['newly_reviewed_public_sources'], remaining_engine_issues=issues,
        source_access_issues=old['source_access_issues'], enex=old['enex'],
        annual_working_cases=[dict(case='tapered-and-recessed', synthetic=True, zones=3, variants=4, hours_per_variant=8760, pages=14, pdf_sha256=sha(OUT/'annual/tapered-and-recessed/report.pdf'))],
        annual_standalone_replays=replays, pdf_quality=quality,
        source_hashes=source_hashes, isolated_engine_sha256=sha(OUT/'annual/runtime/engine.zip'),
        historical_release_unchanged=dict(files=len(baseline['protected_artifacts']), all_equal=True), project_documents_unchanged=True, preserved_projects=9,
        plugin=dict(version=plugin['version'], tools=plugin['tools'], actual_calls=plugin['actual_calls'], package_valid=True, project_mutated=False),
        deployment=read(OUT/'deployment.json'), ui_quality=dict(current_reference_run_observed=True, summary='180 / 183', unexplained_trnava_label_observed=True, project_mutated=False, source_sha256=sha(ROOT/'web/penb.js')),
        authenticated_clause_review=dict(date='2026-10-19', standards=['510854','508210'], full_text_retained=False, credentials_retained=False,
            scope='Selected E.1–E.8, F.5 and Annex D clauses; not all methods or Czech national choices.', session_confirmed_logged_in_at_handoff=True),
        user_cooperation=[dict(request='Pokud získáte oprávněný přístup k úplným ČSN EN ISO 52010-1:2022 (515061) a ČSN EN 15316-3:2018 (505871), zpřístupnit je pro kontrolu rovnic a českých voleb; sponzorovaný přístup tyto tituly nenabízí.'),
                          dict(request='Od energetického specialisty získat aktuální specifikaci či XSD ENEX a povolený zkušební import, aby bylo možné dokončit a ověřit elektronické předání.'),
                          dict(request='Pokud budou dostupné, získat anonymizované úplné vstupy a nezaokrouhlené výstupy současné ENERGETIKY nebo Energie pro nezávislé porovnání celého případu.')],
        energyplus_used=False, signature_fields_empty=True)
    save(OUT / 'verification.json', report)
    (OUT / 'verification.html').write_text(render(report))
    plan_path = ROOT / 'docs/penb-completion-plan.json'
    plan = read(plan_path)
    progress = 'Vydání 0.8.26: 107 testů implementace, 180/183 dílčích současných kontrol se 3 zachovanými neshodami, 6 nepřijatých povinných hodinových zkoušek, jeden izolovaně reprodukovaný syntetický roční případ a 14 vizuálně zkontrolovaných stran PDF.'
    if progress not in plan['steps'][4]['implemented_or_checked']:
        plan['steps'][4]['implemented_or_checked'].append(progress)
    plan.update(complete=False, can_issue=False, latest_verification='artifacts/penb-current-validation/verification.json')
    plan['remaining_issues_plan'].update(source='artifacts/penb-current-validation/verification.json', note='Pouze současné reference; dvanáct otevřených implementačních oblastí a šest povinných hodinových zkoušek nadále blokují dokončení.')
    save(plan_path, plan)
    return dict(report=str(OUT/'verification.html'), software_tests=107, references=report['references'], complete_penb=False, protected_artifacts=len(baseline['protected_artifacts']))


if __name__ == '__main__':
    print(json.dumps(finalize(), ensure_ascii=False))
