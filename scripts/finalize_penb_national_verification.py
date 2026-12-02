"""Assemble a release audit from actual retained evidence, never grant PENB approval."""
import hashlib
import html
import json
import re
import sqlite3
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-national'
ANNUAL=ROOT/'artifacts/penb-national-final'


def read(p):return json.loads(p.read_text())
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def finalize():
    quality=read(OUT/'pdf-quality.json')
    assert quality['visual_review_complete'], 'Contact sheets must be actually reviewed before finalization.'
    replays=read(OUT/'standalone-replay.json')
    assert len(replays)==9 and all(r['status']=='reproduced' for r in replays)
    log=(OUT/'test-run.txt').read_text()
    match=re.search(r'\b(\d+) passed, (\d+) warnings in ([\d.]+)s',log)
    assert match and int(match[1])==361 and not re.search(r'\b\d+ failed\b',log)
    frozen=read(OUT/'backend-before-tests.json')
    assert len(frozen)==88 and all(sha(ROOT/p)==h for p,h in frozen.items())
    historical=read(OUT/'historical-release-before-tests.json')
    assert all(sha(ROOT/p)==h for p,h in historical.items())
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as db:
        projects={k:hashlib.sha256(v.encode()).hexdigest() for k,v in db.execute('select id,document from projects')}
    assert projects==read(OUT/'documents-before.json') and len(projects)==9
    plugin=read(ROOT/'artifacts/plugin-verification.json')
    assert plugin['tools']==146 and plugin['package_valid'] and not plugin['mutated_project']
    assert Path(plugin['verified_runtime_path']).name=='0.8.24'
    save(OUT/'plugin-package-verification.json',plugin)
    operations=read(OUT/'plugin-0.8.24-execution.json')
    assert operations['transport_and_component_execution_verified'] and len(operations['receipts'])==15
    assert not operations['mutated_project']
    references=next(r['result'] for r in operations['receipts'] if r['tool']=='run_penb_reference_tests')
    assert references['summary']['passed_checks']==441 and references['summary']['checks']==444
    assert references['summary']['unexplained_failed_checks']==0
    save(OUT/'reference-report.json',references)
    from backend.penb_validation import report_html
    (OUT/'reference-report.html').write_text(report_html(references))
    online=read(OUT/'online-standard-audit.json')
    assert online['passed']==11 and online['failed']==0
    deployment=read(OUT/'deployment.json')
    assert not deployment['health_pending'] and deployment['new_reference_endpoint_verified']
    previous=read(ROOT/'artifacts/penb-distribution/verification.json')
    selected=read(ANNUAL/'Adm1-selected-reference/result.json')
    titles={r['id']:r['title'] for r in previous['remaining_engine_issues']}
    improvements={
        'reference_u':'Implementován zdrojově kontrolovaný výběr běžných konstrukcí, náhled stabilních ID ploch a úplnost jejich přiřazení.',
        'uem':'Přidán výslovný návrhový teplotní faktor, správná hranice vůči nevytápěné zóně, její jediné započtení a minimální referenční zemní tok.',
        'reference_shading':'Zapojena hysteréze ručního řízení nad 300 / pod 200 W/m² a činitel 0,2 samostatně pro referenční okna.',
        'solar':'Perez je nově použit v hlavní cestě MPO včetně převodu přímé vodorovné složky, vlastních rovin a výslovného auditu nízkého slunce.',
        'alternatives':'Doplněn obecný strukturovaný vstup čtyř alternativ, zdroje jejich proveditelnosti a ekonomický komponent ve výsledku i PDF.',
        'document':'Pracovní PDF nově uvádí audity výběru U, ozáření, stínění, doložené alternativy a řešení všech zbývajících bodů.'}
    issues=[dict(r,title=titles.get(r['id'],r['id']),progress=improvements.get(r['id'],'Přetrvává implementační a validační práce uvedená v návrhu řešení.'))
        for r in selected['verification'] if r['scope']=='engine']
    assert len(issues)==12
    source_issues=[]
    for s in online['sources']:
        source_issues.append(dict(id='source-'+s['designation'].replace(' ','-'),title=s['designation'],reason=s['limitation'],
            proposed_resolution=s['remedy'],acceptance_criteria='Články a příslušné české volby jsou porovnané s autorizovaným vydáním a podporované větve projdou nezávislými příklady.',
            catalogue=s['catalogue'],candidate=s['candidate'],status='partial_public_text_read'))
    source_issues.append(previous['source_access_issues'][1])
    cooperation=[dict(id='authorized-clauses',request='Pokud lze získat institucionální nebo jednorázový oprávněný přístup, zpřístupnit česká vydání 505871 a 515061 včetně příloh; sponzorovaný přístup je již prověřený.',
        why='Veřejné kopie pomohly s jedenácti dílčími kontrolami, ale jejich původ a úplné české volby nejsou potvrzené.'),
        dict(id='enex-interface',request='Zajistit od MPO nebo spolupracujícího specialisty aktuální rozhraní či XSD ENEX a povolený zkušební import bez vystavení skutečného průkazu.',
        why='Bez oficiálního rozhraní a kontroly importu nelze potvrdit správnost elektronického předání.'),
        dict(id='independent-cases',request='Od specialisty získat anonymizované kompletní vstupy a výsledky několika kontrolních budov z aktuální ENERGETIKY nebo Energie, ideálně včetně nativního zadání, protokolu a exportu.',
        why='Vlastní přepočet ověřuje reprodukovatelnost, ale nenahrazuje nezávislé převzetí celého českého výpočtu.')]
    cases=[]
    for folder in sorted(ANNUAL.iterdir()):
        if not (folder/'result.json').exists():continue
        result=read(folder/'result.json');summary=read(folder/'summary.json')
        assert not result['can_issue'] and not result['full_czech_penb_validated'] and not result['energyplus_used']
        assert all(v=='' for v in result['signature_block'].values())
        row=dict(case=folder.name,synthetic=True,thermal_zones=len(result['zones']),annual_variants=len(result['cases']),
            hours=8760,pages=summary['pages'],replay='reproduced',building_inputs_complete=summary['building_inputs_complete'],
            actual_heating_need_kwh=result['cases']['actual']['thermal']['annual_heating_need_kwh'],
            pdf=str((folder/'report.pdf').relative_to(ROOT)),pdf_sha256=sha(folder/'report.pdf'),
            replay_sha256=sha(folder/'replay.zip'))
        old=ROOT/'artifacts/penb-distribution-reviewed-final'/folder.name/'result.json'
        if old.exists():
            old_result=read(old);before=old_result['cases']['actual']['thermal']['annual_heating_need_kwh']
            row['previous_actual_heating_kwh']=before
            row['actual_heating_difference_kwh']=row['actual_heating_need_kwh']-before
            row['actual_heating_difference_percent']=100*(row['actual_heating_need_kwh']/before-1)
        cases.append(row)
    assert len(cases)==9 and all(c['building_inputs_complete'] for c in cases)
    report=dict(version='0.8.24',complete=False,can_issue=False,can_generate_unsigned_penb=False,
        release_verification_complete=True,verification_pending=False,
        software_tests=dict(passed=int(match[1]),warnings=int(match[2]),seconds=float(match[3]),log='test-run.txt'),
        additional_online_source_checks=dict(passed=11,failed=0,report='online-standard-audit.json',scope='Selected equations, no full normative acceptance.'),
        source_hashes=frozen,historical_release_unchanged=dict(files=len(historical),all_equal=True),
        annual_working_cases=cases,annual_root=str(ANNUAL.relative_to(ROOT)),annual_standalone_replays=len(replays),
        standalone_replay_status='All nine synthetic cases reproduced exactly using the frozen archive.',
        pdf_quality=quality,isolated_engine_archive=str((ANNUAL/'runtime/engine.zip').relative_to(ROOT)),
        isolated_engine_sha256=sha(ANNUAL/'runtime/engine.zip'),plugin=dict(**plugin,actual_operations=15,version='0.8.24'),
        references=references['summary'],project_documents_unchanged=True,preserved_projects=len(projects),
        first_attempt_evidence='artifacts/penb-national-attempt-1/historical-evidence-restoration.json',
        remaining_engine_issues=issues,remaining_engine_reasons=[r['reason'] for r in issues],source_access_issues=source_issues,
        standards_access=selected['standards_access_review'],additional_online_source_review=online,
        solar_mpo_audit=selected['solar_audit'],user_cooperation=cooperation,
        normative_scope='General research and working assessment module; national methods, complete document and electronic handoff remain incomplete; not a ready-to-sign PENB.',
        deployment=deployment,signature_fields_empty=True,energyplus_used=False)
    save(OUT/'verification.json',report)
    (OUT/'verification.html').write_text(render(report))
    plan_path=ROOT/'docs/penb-completion-plan.json';plan=read(plan_path)
    additions={1:'Dohledány veřejně čitelné kopie dvou chybějících norem a ověřeno 11 vybraných rovnic; autorita kopií, přílohy a úplné české volby zůstávají odděleně otevřené.',
        2:'Perez je zapojen do hlavního převodu českých klimatických dat s kontrolou vstupních složek a nízkého slunce; úplná normová bilance a kapacita zůstávají k dokončení.',
        3:'Přidán zdrojově kontrolovaný výběr běžných referenčních U, úplné přiřazení k fyzickým plochám, výslovné návrhové teploty a hranice nevytápěných prostorů.',
        4:'Zapojeno ruční referenční stínění s hysterézí, doporučené vnitřní U a strukturované doložené posouzení čtyř alternativ včetně výstupu.',
        5:'Prošlo 361 regresních testů a dalších 11 dílčích zdrojových kontrol; všech devět ročních průchodů se přesně reprodukovalo z odděleného enginu a původní sada zůstává 441/444 se třemi vysvětlenými neshodami.',
        6:f'Plugin 0.8.24 je nasazený se 146 nástroji a 15 skutečnými voláními; vizuálně pokryto {sum(c["pages"] for c in cases)} stran pracovních PDF a všech devět projektů zůstalo beze změny.'}
    for step in plan['steps']:
        if additions[step['id']] not in step['implemented_or_checked']:step['implemented_or_checked'].append(additions[step['id']])
        step['status']='in_progress'
    plan.update(complete=False,can_issue=False,latest_verification='artifacts/penb-national/verification.json')
    plan['remaining_issues_plan'].update(source='artifacts/penb-national/verification.json',status='partially_implemented_and_verified',
        note='Dílčí dokončené práce jsou doložené pro vydání 0.8.24; všech šest celkových přejímacích kroků zůstává otevřených.')
    save(plan_path,plan)
    return dict(report=str(OUT/'verification.html'),cases=len(cases),pages=sum(c['pages'] for c in cases),tests=int(match[1]),full_penb=False)


def render(r):
    e=lambda v:html.escape(str(v),quote=True)
    def issues(rows):
        return ''.join('<section id="issue-'+e(i['id'])+'"><h3>'+e(i['title'])+'</h3>'
            +('<p><strong>Hotová část:</strong> '+e(i['progress'])+'</p>' if i.get('progress') else '')
            +'<p><strong>Problém:</strong> '+e(i['reason'])+'</p><p><strong>Řešení:</strong> '+e(i['proposed_resolution'])
            +'</p><p><strong>Ověření dokončení:</strong> '+e(i['acceptance_criteria'])+'</p>'
            +('<p><a href="'+e(i['catalogue'])+'">Oficiální katalog</a> · <a href="'+e(i['candidate'])+'">Veřejně čitelná kopie</a></p>' if i.get('catalogue') else '')+'</section>' for i in rows)
    pages=sum(x['pages'] for x in r['annual_working_cases']);q=r['pdf_quality']
    cases=''.join('<tr><td>'+e(c['case'])+'</td><td>'+e(c['thermal_zones'])+'</td><td>'+e(c['annual_variants'])+' × 8760</td><td>'+e(c['pages'])+'</td><td><a href="../../'+e(c['pdf'])+'">Pracovní PDF</a></td></tr>' for c in r['annual_working_cases'])
    return '''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD PENB 0.8.24 – ověření</title><style>body{font:16px/1.6 system-ui;max-width:1100px;margin:36px auto;padding:0 24px;color:#173b3a}h1{font-size:30px;line-height:1.25}h2{font-size:22px;margin-top:34px}h3{font-size:18px}.status{background:#fff2d8;border-left:5px solid #a46c18;padding:18px 22px}section{border:1px solid #ccd9d8;border-radius:8px;padding:15px 20px;margin:18px 0}table{border-collapse:collapse;width:100%}td,th{padding:8px;border-bottom:1px solid #ccd9d8;text-align:left}a{color:#1b6464}code{word-break:break-word}li{margin:8px 0}</style><h1>RE:BUILD PENB 0.8.24</h1><p class="status"><strong>Vydání je nasazené a jeho uvedené kontroly prošly; modul pro úplný český PENB hotový není.</strong><br>Výstup je pracovní syntetický protokol, který ještě nelze předat specialistovi jen k podpisu.</p><h2>Implementované změny</h2><ul><li>Zdrojově kontrolovaný výběr běžných referenčních U, stabilní ID ploch a kontrola úplného přiřazení.</li><li>Návrhové hranice vytápěných a nevytápěných prostorů pro Uem a minimum referenčního zemního toku.</li><li>Ruční referenční žaluzie s hysterézí 300/200 W/m² a odděleným činitelem 0,2.</li><li>Perez v hlavní cestě českých klimatických dat MPO a výslovný audit převodu přímé složky a nízkého slunce.</li><li>Doložené alternativy, jejich aritmetika a původ ve výsledku a PDF; u každého otevřeného bodu důvod, řešení a přejímací podmínka.</li></ul><h2>Skutečné ověření</h2><ul><li>361 regresních testů prošlo; pět stávajících upozornění SWIG zůstává samostatnou údržbou.</li><li>11 dalších kontrol vybraných vztahů podle veřejně čitelných kandidátů norem souhlasí; nejde o přijetí celých metod.</li><li>Devět syntetických ročních případů a čtyři varianty každého se přesně reprodukovaly z odděleného archivu; nejde o devět nezávisle ověřených reálných budov.</li><li>'''+e(pages)+''' stran pracovních PDF je vizuálně pokryto; pole specialisty a podpisu jsou prázdná.</li><li>Nainstalovaný plugin má 146 nástrojů a prošlo 15 skutečných kontrolních volání; všech devět uložených projektů zůstalo beze změny.</li><li>Původní reference mají 441 shod ze 444 kontrol a tři vysvětlené striktní neshody, původní cíle a tolerance jsou nezměněné.</li><li>Historických 143 důkazních souborů bylo před závěrečným reportem ověřeno jako byteově shodných; nový report je oddělený.</li></ul><table><tr><th>Případ</th><th>Zóny</th><th>Varianty / hodiny</th><th>Strany</th><th>Výstup</th></tr>'''+cases+'''</table><h2 id="resolutions">Zbývající implementace a ověření</h2><p>Následující body jsou odpovědností vývoje a validace obecného modulu; dodání údajů konkrétního domu je samo nevyřeší.</p>'''+issues(r['remaining_engine_issues'])+'''<h2>Výsledek hledání norem</h2><p>Obě česká vydání jsou podle oficiálního katalogu identická s evropskými originály 2017; to ověřuje vztah vydání, nikoli věrohodnost neoficiálních kopií nebo české národní volby.</p>'''+issues(r['source_access_issues'])+'''<h2>Konkrétní součinnost</h2><ul>'''+''.join('<li>'+e(c['request'])+'<br>'+e(c['why'])+'</li>' for c in r['user_cooperation'])+'''</ul><h2>Doklady a opakování</h2><p><a href="verification.json">Strojový protokol a hashe</a> · <a href="test-run.txt">Regresní testy</a> · <a href="online-standard-audit.json">Dílčí audit nalezených textů</a> · <a href="reference-report.html">Původní reference a neshody</a> · <a href="standalone-replay.json">Samostatné reprodukce</a> · <a href="pdf-quality.json">Kontrola PDF</a> · <a href="plugin-0.8.24-execution.json">Skutečná volání pluginu</a> · <a href="../penb-national-final/runtime/engine.zip">Zmrazený engine</a></p><p>Výpočty nepoužívají EnergyPlus, Excel ani makra; chráněná plná znění norem, přihlašovací údaje a data uživatelských domů nejsou součástí pluginu.</p></html>'''


if __name__=='__main__':print(json.dumps(finalize(),ensure_ascii=False))
