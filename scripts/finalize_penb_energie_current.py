"""Seal bounded current-edition evidence without claiming a finished PENB."""
import hashlib
import html
import json
from pathlib import Path
import sqlite3
import zipfile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/penb-completion-2026-10-21'


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def suite(name):
    rows = ET.parse(OUT / name).getroot().findall('.//testcase')
    failed = [r for r in rows if r.find('failure') is not None or r.find('error') is not None]
    return dict(cases=len(rows), passed=len(rows) - len(failed), failed=len(failed),
                case_ids=[r.attrib['classname'].split('.')[-1] + '.' + r.attrib['name'] for r in rows],
                failed_ids=[r.attrib['classname'].split('.')[-1] + '.' + r.attrib['name'] for r in failed])


ISSUES = [
    dict(id='six-tests', title='Šest hodinových zkoušek',
         reason='Všech šest zkoušek běží, ale 315 z 340 porovnání překračuje přesnost tištěných výsledků a formální oprava z roku 2023 jejich cíle neopravuje.',
         solution='Odděleně dořešit přepis a síť podlahy, kapacitní distribuce a doložené chyby cílových tabulek a přijmout nezávislé výsledky současných rovnic bez posunu původních cílů nebo tolerancí.'),
    dict(id='thermal', title='Celá tepelná úloha vůči Energii',
         reason='Roční shoda jedné varianty do 0,04 kWh zakrývala hodinové chyby a nový nativní test bez netěsnosti ukazuje rozdíl přibližně 4,4 %.',
         solution='Rozložit rozdíl po hodinách na obálku, kapacity, zeminu, optiku a půdu a ověřovat každou část při shodných vstupních a počátečních podmínkách bez přizpůsobení výsledkům.'),
    dict(id='pressure', title='Tlaková infiltrace',
         reason='Šablona netěsností podle B.7, B.8, B.12 a B.13 platné EN 16798-7 je implementovaná, ale přesný převod nativní geometrie a větru ještě není ověřen pro celý rok.',
         solution='Vyčíst výšky, exponované plochy, stínění a větrné podmínky původního zadání a porovnat tlakovou a tepelnou bilanci všech hodin v obou budovách.'),
    dict(id='attic-capacity', title='Vazby zón a kapacity',
         reason='Explicitní příčky, agregovaná vnitřní kapacita a externí nevytápěná zóna jsou implementované, ale nativní volba půdy a český převod referenční kapacity nejsou nezávisle přijaty.',
         solution='Ověřit oddělené fyzické a vnitřní kapacity a referenční C_R na lehkém i těžkém zadání a izolovaně porovnat teploty sousedních nevytápěných prostorů.'),
    dict(id='ground-reference', title='Zemina a česká reference',
         reason='Okrajová izolace, H.5 a virtuální hranice F.2 jsou zapojené, ale stejné měsíční nativní podmínky, zvláštní zemní případy a úplné české hranice nejsou přijaty.',
         solution='Porovnat mezivýpočty ISO 13370 na shodných teplotních konvencích a doplnit nepokryté geometrie a národní volby bez dosazování výstupních teplot jako vstupů.'),
    dict(id='services', title='Technické soustavy',
         reason='TV a pomocná elektřina souhlasí ve všech 8760 hodinách dílčího vzoru, ale tento úspěch neověřuje všechny kotle, tepelná čerpadla, chlazení, vzduchotechniku, akumulaci, FVE a latentní bilanci.',
         solution='Pro každou podporovanou technologii dokončit příslušnou aktuální normovou větev a ověřit skutečný i referenční provoz při částečném zatížení, vypnutí a souběhu služeb.'),
    dict(id='lighting', title='Osvětlení a optika',
         reason='Vlastní osvětlení reprodukuje 8756 hodin vzoru a korekce kolmého dopadu se uplatňuje právě jednou, ale úplná geometrie denního světla, absence a hranice roku zůstávají neověřené.',
         solution='Ověřit celý řetězec od geometrie a profilů po lx a elektřinu a prověřit tři drobné tiskové rozdíly i poslední nativní hodinu bez ručního nulování správného výpočtu.'),
    dict(id='regenerated-profile', title='Regenerace nativních profilů',
         reason='Energie při uložení původního formuláře změnila odběr TV na nulu v 6570 hodinách, přestože se ručně měnilo pouze n50.',
         solution='Před přijetím dalšího společného testu obnovit původní profil TV a automaticky porovnat všechny exportované vstupní sloupce a volby využití tepelných zisků.'),
    dict(id='source-precision', title='Tři striktní veřejné neshody',
         reason='Jedna neshoda má doložené předčasné zaokrouhlení a dvě mají nedostatečně přesné publikované vstupy, takže 180 ze 183 shod komponent není přejímkou celého PENB.',
         solution='Zachovat původní neshody a přejímat dotčené vztahy podle přesných nezávislých vstupů nebo opraveného veřejného příkladu.'),
    dict(id='document', title='Úplný předepsaný PENB',
         reason='Osmnáctistránkové PDF je reprodukovatelný pracovní podklad s prázdným podpisem, ale úplnost závazného vzoru včetně části E a podkladových metod není přijata.',
         solution='Po přijetí výpočtů navázat každou povinnou položku aktuálního protokolu a grafické části na ověřený výsledek a zkontrolovat požadavkové režimy i doporučená opatření.'),
    dict(id='enex', title='Elektronické předání ENEX',
         reason='Nativní export Energie je zachovaný, ale náš předávací přehled není ověřeným importem do ENEX a aktuální závazné XSD ani testovací import nejsou dostupné.',
         solution='Přes energetického specialistu získat aktuální importní specifikaci nebo XSD a povolený zkušební import a ověřit náš export proti schématu i skutečnému rozhraní.'),
]


def finalize():
    refs = read(OUT / 'current-normative/report.json')
    path = OUT / 'verified-current-path'
    annual = read(path / 'verification.json')
    result = read(path / 'result.json')
    quality = read(path / 'qa/pdf-layout.json')
    native = read(OUT / 'native-thermal-current/verification.json')
    controlled = read(OUT / 'native-zero-leakage/comparison.json')
    with zipfile.ZipFile(path / 'replay.zip') as archive:
        for name, digest in read(path / 'manifest.json')['files'].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest, name
            if (path / name).is_file():
                assert sha(path / name) == digest, name
    current = {p.name: sha(p) for p in (ROOT / 'backend').glob('*.py')}
    frozen = {p.name: sha(p) for p in (OUT / 'frozen-engine/backend').glob('*.py')}
    assert current == frozen, 'Working backend differs from the tested frozen backend'
    assert current == result['source_hashes']
    assert quality['visual_review_complete'] and quality['pdf_sha256'] == sha(path / 'report.pdf')
    assert annual['standalone_replay']['status'] == 'reproduced' and not annual['can_issue']
    broad = suite('regression-current.xml')
    rerun = suite('regression-rerun-frozen.xml')
    final = suite('regression-final-components.xml')
    assert (broad['passed'], broad['failed'], rerun['passed'], rerun['failed'], final['passed'], final['failed']) == (233, 3, 3, 0, 15, 0)
    assert set(broad['failed_ids']) == set(rerun['case_ids'])
    assert refs['validation_policy'] == 'current_editions_only'
    assert refs['hourly_verification_suite']['executed_cases'] == 6
    assert not controlled['can_issue'] and controlled['whole_buildings_accepted'] == 0
    assert [r['index'] for r in controlled['input_profile_changes']] == [9]
    assert controlled['input_profile_changes'][0]['differing_hours'] == 6570
    archive = read(OUT / 'windows/noleak-archive-files.json')
    for row in archive:
        assert sha(OUT / 'native-zero-leakage/files' / row['Name']) == row['SHA256']
    deployment = read(OUT / 'deployment/deployment.json')
    live = read(OUT / 'deployment/live-evidence-current.json')
    assert live['source_thermal_recalculation']['status'] == 'diagnostic_not_accepted'
    with sqlite3.connect('file:' + str(ROOT / 'data/projects.sqlite3') + '?mode=ro', uri=True) as db:
        documents = {key: hashlib.sha256(value.encode()).hexdigest()
                     for key, value in db.execute('select id,document from projects')}
    # Restart receipt contains the before/after check; record current hashes too.
    assert deployment['project_documents_unchanged'] == len(documents) == 9
    report = dict(date='2026-10-21', complete=False, can_issue=False,
        complete_unsigned_penb=False, full_czech_penb_validated=False,
        scope='Generic current-method implementation and bounded validation; not legal issuance or a whole-building acceptance',
        validation_policy='current_editions_only', energyplus_used=False,
        changes=['External unconditioned zones: ISO52016 equations58–60, previous-hour operative temperature and audited limit',
                 'Explicit EN16798-7 default leakage paths, exposure, wind corrections and actual path heights',
                 'Normal-incidence solar correction applied exactly once, separately from frame fraction',
                 'Four independent source-only thermal recalculations followed by our service calculations',
                 'Controlled native n50=0 experiment with full hourly input-drift audit'],
        software_tests=dict(broad=broad, failed_broad_cases_rerun_frozen=rerun, final_targeted=final,
            suites_overlap=True, distinct_current_total_not_claimed=True,
            initial_failure_reason='Three export-integrity checks rejected backend mutation while the suite was running; all three reran successfully on the immutable engine.'),
        current_component_checks=refs['summary'],
        six_hourly_tests=dict(executed=6, accepted=0, summary=refs['hourly_verification_suite']['summary'],
            normative_tolerance_not_invented=True, targets_unchanged=True),
        formal_corrigendum=read(OUT / 'corrigendum-review.json'),
        thermal_recalculation=native, controlled_native_run=controlled,
        native_completion=read(OUT / 'windows/noleak-completed-dialog.json'),
        native_outputs_preserved_files=len(archive),
        native_vm_pause_idle_restored=True,
        working_document=dict(synthetic=True, annual_variants=annual['annual_cases'], hours_each=8760,
            pdf='verified-current-path/report.pdf', pages=18, signature_empty=annual['signature_empty'],
            standalone_replay='reproduced', implementation_sha256=annual['source_implementation_sha256'],
            quality=quality),
        unresolved=ISSUES,
        user_cooperation=dict(required_for_current_engine_work=[],
            helpful_for_final_electronic_handover=['Aktuální specifikace či XSD ENEX a povolený zkušební import zajištěný energetickým specialistou.'],
            note='Neúplnost výpočtového enginu není chybějící podklad od uživatele a samotné přihlášení ani podpis ji neřeší.'),
        backend_files_equal_to_frozen=len(current), project_document_hashes=documents,
        deployment=deployment, plugin_changed_this_run=False)
    (OUT / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    e = lambda value: html.escape(str(value))
    rows = ''.join('<tr>' + ''.join('<td>' + e(row[k]) + '</td>' for k in
        ['case', 'attic_method', 'our_heating_need_kwh', 'vendor_heating_need_kwh',
         'heating_difference_percent', 'maximum_hourly_power_difference_w']) + '</tr>' for row in native['cases'])
    issues = ''.join('<article><h3>' + e(r['title']) + '</h3><p><b>Důvod:</b> ' + e(r['reason']) +
        '</p><p><b>Řešení:</b> ' + e(r['solution']) + '</p></article>' for r in ISSUES)
    page = '''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PENB – ověření vůči Energii 2026 LT</title><style>
body{font:16px/1.55 system-ui;max-width:1200px;margin:40px auto;padding:0 24px;color:#193d38;background:#f7f8f5}
h1{line-height:1.15}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #bacbc4;padding:9px;text-align:left}
.notice{background:#fff0d5;border-left:5px solid #be7c19;padding:20px}article{background:white;padding:14px 22px;margin:16px 0;border:1px solid #d6dfd9}
.scroll{overflow-x:auto}a{color:#075e62}small{color:#47635e}</style>
<h1>PENB: aktuální implementace a ověření proti Energii 2026 LT</h1>
<p>21. 10. 2026 · pouze současné metody · obecný modul bez vazby na konkrétní lokalitu</p>
<p class="notice"><b>Úplný PENB není dokončený ani nezávisle přijatý.</b> Výstup níže je pracovní syntetický dokument; běžící výpočet, numerická reprodukce a jednotlivé shody neznamenají shodu celého PENB.</p>
<h2>Co přibylo</h2><ul><li>Nevytápěné přilehlé prostory podle vztahů 58–60 ISO 52016, jedna fyzická příčka a oddělená agregovaná vnitřní kapacita.</li>
<li>Šablona tlakových netěsností podle aktuální EN 16798-7 s výslovným potvrzením geometrie a expozice.</li><li>Oddělená korekce kolmého solárního dopadu a podílu skla bez dvojího násobení.</li>
<li>Čtyři úplné tepelné přepočty původních vstupů a navazující vlastní přepočet soustav.</li></ul>
<h2>Provedené kontroly</h2><ul><li>Hlavní sada: 233 úspěšných a tři odmítnuté exporty při souběžné změně zdroje; všechny tři znovu úspěšně proběhly nad neměnným enginem.</li>
<li>Po poslední změně prošlo dalších 15 cílených testů; sady se překrývají a jejich počty se nesčítají.</li>
<li>Aktuální dílčí reference: 180 ze 183 shod, tři zachované striktní neshody.</li><li>Všech šest hodinových zkoušek ISO běží, ale žádná není přijatá: 25 z 340 porovnání v přesnosti tisku a 315 mimo ni; přesnost tisku není normová tolerance.</li>
<li>Čtyři roční varianty po 8760 hodinách a osm citlivostních přepočtů; reprodukční balíček samostatně zopakoval všechny čtyři varianty.</li>
<li>Všech 18 stran pracovního PDF je vykresleno a vizuálně ověřeno, podpisová pole jsou prázdná.</li></ul>
<h2>Celá tepelná úloha: vlastní výpočet, nikoli převzatá potřeba tepla</h2>
<p>Výstupy Energie vstupují až do porovnání; přesná infiltrace a některé nativní volby se zatím liší, a proto žádná z těchto variant není přijatým PENB.</p>
<div class="scroll"><table><tr><th>Budova</th><th>Metoda půdy</th><th>Naše teplo kWh</th><th>Energie kWh</th><th>Rozdíl %</th><th>Největší hodinový rozdíl W</th></tr>''' + rows + '''</table></div>
<h2>Nový kontrolovaný běh Energie bez netěsností</h2>
<p>Nativní výpočet skončil za 8 minut 53 sekund: po změně n50 z 0,6 na 0,0 klesla potřeba tepla hodnocené budovy z 4651,968 na 4456,357 kWh a reference z 6793,787 na 6586,378 kWh.</p>
<p>Ručně se změnilo jediné pole n50, ale nativní uložení zároveň regenerovalo odběr TV na nulu v 6570 hodinách; ostatní exportované vstupní hodnoty zůstaly shodné a celý běh se kvůli tomu nepřejímá jako totožný úplný PENB.</p>
<p>Naše varianta bez infiltrace a s explicitní kapacitní půdou dává proti tomuto běhu rozdíl +4,389 % u hodnocené a +5,283 % u referenční budovy, což vyvrací použití předchozí téměř nulové roční odchylky jako důkazu správnosti.</p>
<p><a href="native-zero-leakage/comparison.json">Všechny vstupní rozdíly a hodinová porovnání</a> · <a href="native-thermal-current/verification.html">Čtyři úplné přepočty</a></p>
<h2>Co není uzavřené a jak se to vyřeší</h2>''' + issues + '''
<h2>Konkrétní součinnost uživatele</h2><p>Pro další implementaci nyní nepotřebuji nový podklad ani další přihlášení; pro finální elektronické předání pomůže aktuální specifikace či XSD ENEX a povolený zkušební import zajištěný energetickým specialistou.</p>
<p>Chybějící implementaci, normovou přejímku ani nesouhlas s Energií nelze nahradit podpisem specialisty.</p>
<h2>Výstupy a doklady</h2><p><a href="verified-current-path/report.pdf">Pracovní syntetický podklad PDF</a> · <a href="verified-current-path/replay.zip">Reprodukční balíček</a> · <a href="verified-current-path/runtime/engine.zip">Přesný engine</a> · <a href="verification.json">Úplná evidence JSON</a> · <a href="current-normative/report.html">Dílčí současné reference</a></p>
<p><a href="http://127.0.0.1:8765/api/penb/energie-lt-live-report">Živé komponentní a tepelné porovnání v MVP</a></p>
<p><small>Backend byl nasazen bez změny devíti uložených projektů; EnergyPlus nebyl použit, chráněné plné texty norem nejsou distribuované a původní zdrojové cíle zůstaly beze změny.</small></p></html>'''
    (OUT / 'verification.html').write_text(page)
    plan_path = ROOT / 'docs/penb-completion-plan.json'
    plan = read(plan_path)
    progress = {
        1: '2026-10-21: Oprávněně přečteny vybrané aktuální články ISO52016 a EN16798-7 a skutečné korigendum516447; korigendum nemění šest číselných cílů.',
        2: '2026-10-21: Externí nevytápěná zóna58–60, explicitní agregovaná kapacita, normal-incidence optika a tlakové šablony; čtyři samostatné zdrojové roční přepočty jsou zatím diagnostické.',
        4: '2026-10-21: TV a pomocná elektřina mají8760hodin dílčí shody, osvětlení8756; soustavy byly zároveň přepočteny nad vlastní tepelnou potřebou, úplná přejímka chybí.',
        5: '2026-10-21:180/183současných komponentních shod,6provedených nepřijatých ISOzkoušek a nový nativní n50=0 běh prokazují přetrvávající chybu celého modelu; roční téměř shodný součet není akceptace.',
        6: '2026-10-21:18stran pracovní syntetické dokumentace je vizuálně ověřeno a4varianty se přesně zopakovaly ze samostatného enginu; podpis prázdný,9projektů zachovaných, úplný PENB neuzavřen.'}
    for step in plan['steps']:
        if step['id'] in progress and progress[step['id']] not in step['implemented_or_checked']:
            step['implemented_or_checked'].append(progress[step['id']])
    plan.update(last_updated='2026-10-21', complete=False, can_issue=False,
                latest_verification='artifacts/penb-completion-2026-10-21/verification.json')
    plan['remaining_issues_plan'].update(source=plan['latest_verification'],
        engine_issues_pointer='/unresolved', source_access_issues_pointer='/user_cooperation',
        note='Přesné důvody a jedno-větá řešení jsou v aktuální evidenci; implementace a úplná přejímka nejsou dokončené.')
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(dict(report=str(OUT / 'verification.html'), complete=False, can_issue=False,
        frozen_backend_files=len(current), unresolved=len(ISSUES)), ensure_ascii=False))


if __name__ == '__main__':
    finalize()
