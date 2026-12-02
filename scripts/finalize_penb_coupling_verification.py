"""Finalize 0.8.25 only from completed, actually reviewed evidence."""
import hashlib,html,json,re,sqlite3,sys
from pathlib import Path
import fitz

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-coupling'
ANNUAL=ROOT/'artifacts/penb-coupling-paginated'
def read(p):return json.loads(p.read_text())
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def finalize():
    quality=read(OUT/'pdf-quality.json');assert quality['visual_review_complete']
    replays=read(OUT/'standalone-replay.json');assert len(replays)==11 and all(x['status']=='reproduced' for x in replays)
    log=(OUT/'test-run.txt').read_text();m=re.search(r'(\d+) passed, (\d+) warnings in ([\d.]+)s',log)
    assert m and int(m[1])==380 and not re.search(r'\d+ failed',log)
    launcher_log=(OUT/'plugin-launcher-tests.txt').read_text()
    launcher=re.search(r'(\d+) passed in ([\d.]+)s',launcher_log)
    assert launcher and int(launcher[1])==2 and not re.search(r'\d+ failed',launcher_log)
    tests_passed=int(m[1])+int(launcher[1])
    frozen=read(OUT/'source-final.json');assert len(frozen)==92 and all(sha(ROOT/p)==h for p,h in frozen.items())
    protected=read(OUT/'protected-release-before.json');assert all(sha(ROOT/p)==h for p,h in protected.items())
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        documents={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
    assert documents==read(OUT/'documents-before.json') and len(documents)==9
    package=read(OUT/'plugin-package-verification.json');assert package['tools']==148 and package['package_valid'] and not package['mutated_project']
    assert Path(package['verified_runtime_path']).name=='0.8.25'
    operations=read(OUT/'plugin-execution-paginated.json');assert len(operations['receipts'])==17 and operations['transport_and_component_execution_verified']
    references=next(r['result'] for r in operations['receipts'] if r['tool']=='run_penb_reference_tests')
    assert references['summary']['checks']==444 and references['summary']['passed_checks']==441 and references['summary']['unexplained_failed_checks']==0
    strict_failures=[]
    for case in references['cases']:
        for check in case['checks']:
            if check['status']!='fail':continue
            rounding=check['resolution']['status']=='explained_premature_source_rounding'
            strict_failures.append(dict(case=case['id'],metric=check['metric'],calculated=check['calculated'],expected=check['expected'],
                reason=check['resolution']['reason'],strict_status='fail',
                proposed_resolution=('Zachovat výpočet bez předčasného zaokrouhlení a získat nezávislý kontrolní příklad nebo opravu původního příkladu.' if rounding else 'Získat původní nezaokrouhlené vstupy a mezivýsledky MPO nebo nezávislý případ se zveřejněnou přesností a zopakovat celý součet.'),
                acceptance_criteria='Přijatý zdrojový výsledek má doložené vstupy a pravidla zaokrouhlení; původní striktní neshoda zůstává v historii bez posunu tolerancí.'))
    assert len(strict_failures)==3
    save(OUT/'reference-report.json',references)
    from backend.penb_validation import report_html
    (OUT/'reference-report.html').write_text(report_html(references))
    old=read(ROOT/'artifacts/penb-national/verification.json');titles={x['id']:x['title'] for x in old['remaining_engine_issues']}
    selected=read(ANNUAL/'Adm1-selected-reference/result.json')
    improvements={
        'thermal':'Nepropojená větev má adiabatické řezy příček bez zdvojení kapacity a odmítá nevyřešené proudění mezi zónami.',
        'capacity':'Doložené kapacitní třídy B.13/B.14 a explicitní alternativní vrstvy nahradily automatické škálování fyzických hmot.',
        'systems':'Společná výroba vytápění a TV sdílí jeden rozpočet provozní doby a oddělené účinnosti, dostupné výkony a pomocnou energii.',
        'document':'Pracovní protokol A–J, strukturované identifikační údaje, vnější objem a doložené referenční plochy zón jsou propojené s PDF a replay.',
        'enex':'Dohledán oficiální portál a primární popis importu XML; aktuální veřejné XSD a autorizovaný zkušební import nejsou dostupné.'}
    issues=[dict(x,title=titles.get(x['id'],x['id']),progress=improvements.get(x['id'],'Přetrvává navazující implementace a nezávislé normové ověření.')) for x in selected['verification'] if x['scope']=='engine']
    cases=[]
    for folder in sorted(ANNUAL.iterdir()):
        if not (folder/'result.json').exists():continue
        result=read(folder/'result.json');assert not result['can_issue'] and not result['full_czech_penb_validated']
        assert len(result['cases'])==4 and all(v=='' for v in result['signature_block'].values())
        with fitz.open(folder/'report.pdf') as pdf:pages=len(pdf)
        cases.append(dict(case=folder.name,pages=pages,zones=len(result['zones']),variants=4,hours=8760,
            actual_heating_kwh=result['cases']['actual']['thermal']['annual_heating_need_kwh'],
            pdf=str((folder/'report.pdf').relative_to(ROOT)),pdf_sha256=sha(folder/'report.pdf'),replay_sha256=sha(folder/'replay.zip'),
            protocol_sections=len(result['protocol']['sections']),can_issue=False))
    assert len(cases)==11 and sum(x['pages'] for x in cases)==sum(x['pages'] for x in quality['cases'])
    deployment=read(OUT/'deployment.json');assert not deployment['endpoint_verification_pending']
    from backend.penb_document import enex_status
    report=dict(version='0.8.25',complete=False,can_issue=False,can_generate_unsigned_penb=False,release_verification_complete=True,
        software_tests=dict(passed=tests_passed,warnings=int(m[2]),seconds=float(m[3])+float(launcher[2]),
            phases=[dict(name='PENB and EPB regression',passed=int(m[1]),log='test-run.txt'),dict(name='Installed plugin launcher',passed=int(launcher[1]),log='plugin-launcher-tests.txt')]),
        annual_working_cases=cases,annual_standalone_replays=len(replays),pdf_quality=quality,
        additional_source_checks=read(OUT/'online-standard-audit.json'),ui_quality=read(OUT/'ui-quality.json'),
        presentation_regression=read(OUT/'presentation-regression.json'),
        isolated_engine=str((ANNUAL/'runtime/engine.zip').relative_to(ROOT)),isolated_engine_sha256=sha(ANNUAL/'runtime/engine.zip'),
        source_hashes=frozen,historical_release_unchanged=dict(files=len(protected),all_equal=True),
        plugin=dict(version='0.8.25',tools=148,actual_operations=17,package_verified=True),references=references['summary'],strict_reference_failures=strict_failures,
        project_documents_unchanged=True,preserved_projects=len(documents),remaining_engine_issues=issues,
        source_access_issues=old['source_access_issues'],enex=enex_status(),deployment=deployment,
        authenticated_clause_review=dict(date='2026-10-19',standards=['508210','505869'],full_text_retained=False,session_credentials_retained=False,
            scope='ISO52016 6.5.7/B.13/B.14/B.17/D and EN15316-1 6.7–6.9 selected clauses; not complete normative acceptance.'),
        user_cooperation=[
            dict(request='Od spolupracujícího energetického specialisty získat aktuální XSD nebo dokumentovaný export z Nápovědy účtu ENEX a možnost povoleného zkušebního importu.',reason=enex_status()['reason']),
            dict(request='Získat anonymizované kompletní vstupy a výsledky kontrolních budov z aktuální ENERGETIKY nebo Energie pro nezávislé porovnání celého PENB.',reason='Jedenáct reprodukovaných vlastních syntetických příkladů neověřuje shodu celého českého výpočtu s nezávislým nástrojem.')],
        energyplus_used=False,signature_fields_empty=True,normative_scope='Working general module, not a completed unsigned or valid PENB.')
    save(OUT/'verification.json',report);(OUT/'verification.html').write_text(render(report))
    p=ROOT/'docs/penb-completion-plan.json';plan=read(p)
    plan['steps'][4]['implemented_or_checked'].append(f'Ve vydání 0.8.25 prošlo {tests_passed} testů (380 výpočtových a 2 spouštění pluginu) a všech 11 ročních případů bylo zopakováno z přesného izolovaného enginu; nezávislé reference zůstávají 441/444 se třemi vysvětlenými neshodami.')
    plan['steps'][5]['implemented_or_checked'].append(f'Plugin 0.8.25 je nasazený se 148 nástroji a 17 ověřenými voláními; vizuálně pokryto {sum(x["pages"] for x in cases)} stran PDF a 9 projektů je beze změny.')
    plan.update(complete=False,can_issue=False,latest_verification='artifacts/penb-coupling/verification.json')
    plan['remaining_issues_plan'].update(source='artifacts/penb-coupling/verification.json',note='Vydání 0.8.25 má ověřené uvedené dílčí změny; šest celkových přejímacích kroků zůstává otevřených.')
    save(p,plan)
    return dict(report=str(OUT/'verification.html'),tests=tests_passed,cases=len(cases),pages=sum(x['pages'] for x in cases),complete_penb=False)


def render(r):
    e=lambda x:html.escape(str(x),quote=True)
    issues=''.join('<section><h3>'+e(x['title'])+'</h3><p><b>Doplněno:</b> '+e(x['progress'])+'</p><p><b>Problém:</b> '+e(x['reason'])+'</p><p><b>Řešení:</b> '+e(x['proposed_resolution'])+'</p><p><b>Ověření dokončení:</b> '+e(x['acceptance_criteria'])+'</p></section>' for x in r['remaining_engine_issues'])
    source_issues=''.join('<section><h3>'+e(x['title'])+'</h3><p><b>Problém:</b> '+e(x['reason'])+'</p><p><b>Řešení:</b> '+e(x['proposed_resolution'])+'</p><p><b>Ověření dokončení:</b> '+e(x['acceptance_criteria'])+'</p></section>' for x in r['source_access_issues'])
    strict_issues=''.join('<section><h3>'+e(x['case'])+' / '+e(x['metric'])+'</h3><p>Vypočteno '+e(x['calculated'])+'; zdroj '+e(x['expected'])+'; striktní výsledek zůstává fail.</p><p><b>Důvod:</b> '+e(x['reason'])+'</p><p><b>Řešení:</b> '+e(x['proposed_resolution'])+'</p><p><b>Ověření dokončení:</b> '+e(x['acceptance_criteria'])+'</p></section>' for x in r['strict_reference_failures'])
    cases=''.join('<tr><td>'+e(x['case'])+'</td><td>'+str(x['zones'])+'</td><td>4 × 8760</td><td>'+str(x['pages'])+'</td><td><a href="../../'+e(x['pdf'])+'">Pracovní PDF</a></td></tr>' for x in r['annual_working_cases'])
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><title>RE:BUILD PENB 0.8.25 – ověření</title><style>body{max-width:1100px;margin:36px auto;padding:0 24px;font:16px/1.6 system-ui;color:#173b3a}section{border:1px solid #ccd9d8;padding:16px;margin:20px 0;border-radius:8px}.status{background:#fff2d8;padding:20px;border-left:5px solid #a46c18}td,th{padding:8px;border-bottom:1px solid #ccd9d8;text-align:left}table{width:100%;border-collapse:collapse}a{color:#1b6464}</style><h1>RE:BUILD PENB 0.8.25</h1><p class="status"><b>Dílčí změny jsou nasazené a ověřené; úplný modul pro platný PENB hotový není.</b><br>Pracovní protokol ještě není úplným nepodepsaným průkazem k pouhému podpisu.</p><h2>Ověřené změny</h2><ul><li>Nepropojené zóny a adiabatické řezy příček bez duplikace fyzické kapacity.</li><li>Doložené kapacitní třídy; odstraněno automatické škálování na účinnou referenční kapacitu.</li><li>Společná výroba pro vytápění a TV s jedním rozpočtem provozní doby a oddělenou energií služeb.</li><li>Pracovní protokol A–J, identifikační údaje, vnější objem, referenční plochy zón a výslovný přehled překážek ENEX.</li></ul><h2>Provedené kontroly</h2><p>'+str(r['software_tests']['passed'])+' regresních testů; 11 syntetických ročních případů, 4 varianty každého, přesná izolovaná reprodukce; '+str(sum(x['pages'] for x in r['annual_working_cases']))+' vizuálně pokrytých stran PDF (včetně přesných shod s dřívější kontrolou); 148 nástrojů a 17 skutečných volání pluginu; 9 uložených projektů beze změn.</p><p>Původní zdrojové reference zůstávají 441/444 se třemi vysvětlenými striktními neshodami, bez změny cílů a tolerancí; vlastní replay není nezávislá normová validace.</p><table><tr><th>Případ</th><th>Zóny</th><th>Varianty / hodiny</th><th>Strany</th><th>Výstup</th></tr>'+cases+'</table><h2>Zbývající práce, důvod a způsob řešení</h2>'+issues+'<h2>Omezení dostupných zdrojů</h2>'+source_issues+'<h2>Tři zachované striktní neshody</h2>'+strict_issues+'<h2>Konkrétní součinnost</h2><ul>'+''.join('<li>'+e(x['request'])+'<br>'+e(x['reason'])+'</li>' for x in r['user_cooperation'])+'</ul><h2>Doklady</h2><p>Oficiální <a href="https://mpo.gov.cz/cz/energetika/uspory-energie/energeticti-specialiste/casto-kladene-dotazy/casto-kladene-dotazy--277131/">FAQ MPO</a> odkazuje technickou nápovědu do přihlášeného účtu ENEX; aktuální veřejné XSD nebylo při rešerši dohledáno.</p><p><a href="verification.json">Strojový protokol a hashe</a> · <a href="test-run.txt">Výpočtové testy</a> · <a href="plugin-launcher-tests.txt">Testy spuštění pluginu</a> · <a href="reference-report.html">Zdrojové reference</a> · <a href="standalone-replay.json">Izolovaná reprodukce</a> · <a href="pdf-quality.json">Kontrola PDF</a> · <a href="plugin-execution-paginated.json">Volání pluginu</a> · <a href="../penb-coupling-paginated/runtime/engine.zip">Přesný engine</a></p></html>'


if __name__=='__main__':print(json.dumps(finalize(),ensure_ascii=False))
