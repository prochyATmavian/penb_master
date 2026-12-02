"""Evidence for requested points 3–9; never relabel partial work as PENB."""
import hashlib,html,json,sqlite3,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-completion-3-9'


def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')


POINTS=[
    dict(point=3,title='Šest hodinových zkoušek',status='partial',
        implemented='Původní vstupy i očekávání zůstávají zachované a každé porovnání má nově označený známý zdrojový rozpor; finální podlahová síť a rozdělení kapacit byly znovu porovnány s články 43–47 a zkušebními tabulkami.',
        evidence=['backend/penb_iso_tests.py','reference-report.json'],
        reason='Žádná ze šesti zkoušek není normově přijata, protože 315 z 340 rozdílů překračuje přesnost tisku a komentáře autorů popisují chyby zdrojových tabulek, ale nejsou formální opravou ani vysvětlením všech zbývajících rozdílů.',
        proposed_resolution='Získat autoritativně opravené výsledky a vyjasnění použití finální kapacitní sítě a poté znovu porovnat nezměněný výpočet bez přizpůsobování tolerancí.',
        normative_acceptance=False),
    dict(point=4,title='Vazby zón a tepelná kapacita',status='partial',
        implemented='Explicitní iterace sousedních povrchů začíná stavem předchozí hodiny, zachovává jednu fyzickou příčku a využívá přesné odstranění vnitřních uzlů s blokovým Newtonovým urychlením a kontrolou celé bilance.',
        evidence=['backend/penb_surface_iteration.py','tests/test_penb_surface_iteration.py','annual-release/iterated-shaded-dhw/result.json'],
        reason='Vazby zón prošly analytickými a dynamickými kontrolami, ale český převod účinné kapacity C_R do hodinové referenční sítě a česká volba vícezónového postupu nejsou ověřené.',
        proposed_resolution='Doložit české zadání účinné kapacity a jeho převod nezávislým výpočtem a ověřit referenční lehkou i těžkou budovu bez škálování fyzické hmoty na požadovaný součet.',
        normative_acceptance=False),
    dict(point=5,title='Stínění konkrétních ploch',status='implemented_and_integration_tested',
        implemented='Doložený obzor se váže ke skutečnému source_surface nebo source_opening, nesloučí se s jiným obzorem a upraví právě jednou přímou a cirkumsolární složku v ročním výpočtu i referenci.',
        evidence=['backend/penb_project_adapter.py','tests/test_penb_element_shading.py','annual-release/iterated-shaded-dhw/result.json'],
        reason='Propojení obzorů je dokončené a otestované, ale celá česká solární metoda zatím nemá nezávislou normovou přejímku pro všechny orientace a nízké slunce.',
        proposed_resolution='Porovnat celý převod českého klimatu a stínění s nezávislými hodinovými referencemi pro více sklonů, orientací a nízké slunce.',
        normative_acceptance=False),
    dict(point=6,title='Technické soustavy',status='partial',
        implemented='Přibylo vychladnutí potrubí TV ze známé počáteční teploty a intervalu, nepřetržitý elektrický doprovodný ohřev a výslovný odhad příkonu mokroběžného čerpadla z EEI s rovnicí v jednotkách W; toky vstupují do společného zdroje a vratných zisků právě jednou.',
        evidence=['backend/penb_dhw_distribution.py','backend/penb_distribution.py','tests/test_penb_dhw_extended.py','tests/test_penb_pump_eei.py'],
        reason='Doplněné větve fungují v roční bilanci, ale další technologie, přerušovaný doprovodný ohřev, české referenční parametry a úplné normové metody výroby, akumulace a latentní bilance stále nejsou dokončené.',
        proposed_resolution='Doplnit zbývající větve podle konkrétních platných systémových částí a pro každou samostatně ověřit skutečnou i referenční bilanci při částečném výkonu, vypnutí a souběhu služeb.',
        normative_acceptance=False),
    dict(point=7,title='Zemina, obálka a reference',status='partial',
        implemented='Jedna fyzická vytápěná zóna suterénu má samostatné ustálené i periodické toky podlahy a podzemních stěn v hodinovém modelu, Uem i referenci; součet dílčích toků odpovídá celému suterénu.',
        evidence=['backend/penb_ground_basement.py','tests/test_penb_basement_integration.py'],
        reason='Nová suterénní větev prošla komponentní, hodinovou a geometrickou kontrolou skutečné i referenční obálky, ale heterogenní desky, okrajové izolace, další provozní větve a úplné české hranice ještě nejsou přijaté.',
        proposed_resolution='Doplnit chybějící případy ISO 13370 a české vymezení hranic a prověřit společný fyzický obvod i součty toků na nezávislých měsíčních a ročních příkladech.',
        normative_acceptance=False),
    dict(point=8,title='Tři veřejné neshody',status='review_complete_original_precision_unavailable',
        implemented='U dvou bilancí Trnavy je nově společným řešením osmi omezení prokázáno, že všechny publikované součty mohou současně vzniknout z nezaokrouhlených vstupů v intervalech tisku; matematický svědek není původním vstupem a nikdy se nepoužívá ve výpočtu.',
        evidence=['backend/penb_discrepancy_review.py','tests/test_penb_discrepancy_review.py','reference-report.json'],
        reason='Jedna neshoda má doložené předčasné zaokrouhlení a dvě jsou slučitelné s přesností zveřejněných vstupů, ale původní nezaokrouhlená data nebyla zveřejněna a všechny tři přísné neshody proto zůstávají zachované.',
        proposed_resolution='Přejímat aritmetiku podle přesného původního vstupu nebo jiného nezávislého příkladu s doloženou vstupní přesností a zachovat původní odchylky jako samostatnou evidenci.',
        normative_acceptance=False),
    dict(point=9,title='Výstup PENB',status='partial',
        implemented='PDF obsahuje měsíční fyzikální bilance zón, oddělené režimy vytápění, chlazení a volného provozu, stínění ploch a explicitní režimy požadavků pro prodej či pronájem existující budovy a novostavbu od roku 2022; pole specialisty jsou prázdná.',
        evidence=['backend/penb_requirements.py','backend/penb_document.py','backend/penb_assessment_pdf.py','annual-release/iterated-shaded-dhw/report.pdf'],
        reason='Roční průchod vytváří reprodukovatelný pracovní protokol, ale úplná předepsaná část E s využitelnými zisky, zbývající režimy požadavků, ověřená grafická část a přejímka podkladových metod stále chybějí.',
        proposed_resolution='Dokončit a nezávisle přijmout podkladové metody a přiřadit každé položce aktuálního závazného vzoru ověřený výsledek včetně bilance využitelných zisků a opatření.',
        normative_acceptance=False),
]


SOURCES=[
    dict(title='ISO 52016-1:2017 – čtené zahraniční znění',url='https://www.scribd.com/document/1072814033/ISO-52016-1-2017-en-1',scope='Příloha D.2, vztahy 43–47, tabulky 23–24 a 28–32, 7.3; veřejná uživatelská kopie není vydavatelsky autentizovaná.'),
    dict(title='EPB Center – komentáře autorů ISO 52016',url='https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf',scope='Komentáře 28, 29 a 31 uvádějí chybné cíle a použití předchozího rozdělení hmoty; nejde o formální vydanou opravu.'),
    dict(title='DIN EN 15316-3:2017 – čtené zahraniční převzetí',url='https://de.scribd.com/document/565734771/DIN-EN-15316-3-2017-09',scope='Rovnice 11–14, 20, 23–26 a 31; mezinárodní rovnice bez domýšlení českých národních hodnot.'),
    dict(title='Nařízení 622/2012 – původní rovnice referenčního příkonu',url='https://eur-lex.europa.eu/LexUriServ/LexUriServ.do?uri=OJ%3AL%3A2012%3A180%3A0004%3A0008%3AEN%3APDF',scope='Referenční příkon a hydraulický výkon ve W, rozsah 1–2500 W; v tomto kroku ověřen oficiální vyhledaný výňatek, plný dokument vracel ochrannou stránku.'),
    dict(title='ISO – status vydání ISO 13370:2017',url='https://www.iso.org/standard/65716.html',scope='Oficiální identita vydání; příslušné suterénní rovnice byly čteny dříve v ČAS a jejich původ je v registru.'),
    dict(title='MPO – požadavky nových staveb',url='https://mpo.gov.cz/cz/rozcestnik/pro-media/tiskove-zpravy/co-musi-splnovat-nove-stavby-ohledne-energii--odpovida-mpo--250772/',scope='Tři ukazatele nové budovy vůči referenci; nevztahuje automaticky stejný režim na prodej existující budovy.'),
    dict(title='Závazný vzor – příloha 4 vyhlášky',url='https://e-sbirka.gov.cz/sbr-cache/souborove-dokumenty/874753/ORIGINAL/ZOBRAZ/sbcr2020c098z0264p004u002',scope='Oddíly A–J a předepsaná bilance využitelných zisků části E; diagnostická fyzikální bilance není její náhradou.'),
    dict(title='VUT – veřejné podklady Trnava 2026',url='https://www.vut.cz/studenti/zav-prace/detail/174792?zp_id=174792',scope='Původní archiv obsahuje PDF podklady, nikoli přesný nativní vstup; tato práce sama není normovým etalonem.'),
]


def report():
    baseline=read(OUT/'baseline.json')
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as db:
        projects={i:hashlib.sha256(d.encode()).hexdigest() for i,d in db.execute('select id,document from projects')}
    assert projects==baseline['project_documents'],'Changed project document'
    changed=[n for n,s in baseline['protected_artifacts'].items() if not (ROOT/n).exists() or sha(ROOT/n)!=s]
    assert not changed,changed
    plugin=read(OUT/'plugin-execution.json');refs=read(OUT/'reference-report.json')
    annual=read(OUT/'annual-release/iterated-shaded-dhw/result.json')
    quality=read(OUT/'qa-release/pdf-quality.json');replay=read(OUT/'qa-release/standalone-replay.json')
    assert quality['visual_review_complete'] and quality['page_bounds_check']=='pass'
    assert replay[0]['status']=='reproduced'
    assert not annual['can_issue'] and not annual['full_czech_penb_validated']
    assert '148 passed' in (OUT/'regression-final.txt').read_text()
    assert '8 passed' in (OUT/'release-metadata-test.txt').read_text()
    assert '1 passed' in (OUT/'annual-release-test.txt').read_text()
    assert plugin['actual_calls']==13 and plugin['tools']==151 and plugin['version']=='0.8.30'
    # A frozen engine is the exact final backend, not a stale reference build.
    for name,value in annual['source_hashes'].items():
        assert sha(ROOT/'backend'/name)==value,(name,'frozen backend differs')
    installed=Path(plugin['installed_plugin']);packaged=ROOT/'integrations/plugins/rebuild-assistant'
    old_archive=ROOT/'artifacts/rebuild-assistant-0.8.29.zip'
    with zipfile.ZipFile(old_archive) as z:previous=json.loads(z.read('plugin.json'))
    now=read(installed/'plugin.json')
    old_interface=previous['extensions']['com.openai']['interface'].copy()
    new_interface=now['extensions']['com.openai']['interface'].copy()
    old_interface.pop('longDescription',None);new_interface.pop('longDescription',None)
    assert old_interface==new_interface,'Plugin presentation identity changed'
    assert sha(installed/'server/mcp_server.py')==sha(packaged/'server/mcp_server.py')==sha(ROOT/'integrations/mcp_server.py')
    cases=annual['cases']
    result=dict(version='0.8.30',requested_points=list(range(3,10)),all_requested_points_resolved=False,
        complete_unsigned_penb=False,can_issue=False,energyplus_used=False,points=POINTS,
        software_checks=dict(regression_passed=148,regression_deselected=10,final_metadata_and_geometry_passed=8,annual_end_to_end_passed=1,
            suites_are_reported_separately_not_a_unique_test_total=True,historical_drafts_executed=False),
        current_component_comparisons=refs['summary'],
        hourly_suite=dict(executed=6,accepted=0,**refs['hourly_verification_suite']['summary']),
        hourly_source_review=refs['hourly_verification_suite']['source_defect_review'],
        public_precision_review=refs['public_precision_review'],
        hand_checks=dict(checks=15,passed=15,independently_published_acceptance_cases=0),
        annual_working_path=dict(synthetic_not_a_house_result=True,evidence_bound=True,variants=len(cases),hours_each=8760,
            pages=quality['cases'][0]['pages'],visual_review_complete=True,isolated_replay='reproduced',
            implementation_sha256=annual['implementation_sha256'],frozen_backend_files=len(annual['source_hashes']),
            balances={k:dict(max_zone_error_w=v['thermal']['maximum_whole_zone_balance_error_w'],
                max_monthly_error_w=v['thermal']['monthly_zone_balance']['maximum_hourly_balance_error_w']) for k,v in cases.items()},
            can_generate_complete_unsigned_penb=annual['protocol']['can_generate_complete_unsigned_penb']),
        plugin=dict(version=plugin['version'],tools=plugin['tools'],actual_verified_calls=13,installed_path=str(installed),identity_retained=True),
        sources=SOURCES,existing_data=dict(project_documents=len(projects),protected_artifacts=len(baseline['protected_artifacts']),unchanged=True),
        missing_implementation_is_not_missing_building_input=True,
        user_cooperation=dict(required_for_current_engine_work=False,
            would_help=[dict(input='Přesný nativní vstup současného ověřeného PENB a odpovídající výstup.',purpose='Nezávislá přejímka celého průchodu, nikoli nahrazení chybějící implementace.'),
                dict(input='Oficiální aktuální XSD nebo doložený export a povolený testovací import ENEX přes specialistu.',purpose='Ověření elektronického předání, které je samostatné od dokončení výpočtu a nepodepsaného dokumentu.')]))
    write(OUT/'verification.json',result);write(OUT/'preservation.json',result['existing_data'])
    write(OUT/'plan.json',[{k:v for k,v in p.items() if k!='evidence'} for p in POINTS])
    deployed=read(OUT/'deployment.json');deployed.update(live_reference_verification_pending=False,installed_plugin_calls_verified=13,plugin_version='0.8.30');write(OUT/'deployment.json',deployed)
    e=lambda v:html.escape(str(v))
    body=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB – body 3 až 9 · 0.8.30</title><style>body{max-width:1100px;margin:30px auto;padding:20px;font:16px/1.55 system-ui;color:#183f36}section{border:1px solid #cbdad3;border-radius:10px;padding:20px;margin:20px 0}td,th{padding:12px;text-align:left;vertical-align:top;border-bottom:1px solid #cbdad3}table{width:100%;border-collapse:collapse}a{color:#176b55}.note{padding:20px;background:#fff0cf}code{overflow-wrap:anywhere}</style><h1>Body 3–9 · implementace a ověření</h1><p class="note"><b>Verze 0.8.30 obsahuje nové fungující metody a ověřený roční průchod, ale všechny body 3–9 nejsou uzavřené a úplný ověřený PENB stále nevzniká.</b></p>',
        '<p>Software neskrývá nehotové metody za nedostatek podkladů konkrétní budovy a nepřepisuje původní očekávání, aby testy prošly.</p>',
        '<section><h2>Skutečně provedené kontroly</h2><table><tr><th>Kontrola</th><th>Výsledek</th></tr><tr><td>Regrese</td><td>148 prošlo, 10 vyřazeno; navíc 8 závěrečných kontrol metadat a geometrie a 1 roční integrační test, soubory se částečně překrývají.</td></tr><tr><td>Roční průchod</td><td>3 zóny, 4 varianty po 8760 hodinách, 23 stran PDF, samostatně reprodukováno z přesné kopie 104 backendových souborů.</td></tr><tr><td>Plugin</td><td>0.8.30 nainstalován; 151 nástrojů, 13 skutečných MCP volání; identita a prezentace pluginu zachované.</td></tr><tr><td>Veřejné současné dílčí příklady</td><td>180/183 shod; 3 původní přísné neshody zachované.</td></tr><tr><td>Šest hodinových zkoušek</td><td>6 vypočtených, 0 normově přijatých; 315/340 rozdílů nad přesnost tisku, která není přejímací tolerancí.</td></tr></table><p>Vlastní analytické kontroly a reprodukce potvrzují konkrétní implementaci; nejsou nezávislou normovou přejímkou celého českého PENB.</p></section>',
        '<section><h2>Doklady</h2><p><a href="reference-report.html">Aktuální reference a původní odchylky</a> · <a href="annual-release/iterated-shaded-dhw/report.pdf">Syntetický pracovní protokol PDF</a> · <a href="annual-release/iterated-shaded-dhw/replay.zip">Reprodukční vstup</a> · <a href="annual-release/runtime/engine.zip">Zmrazený engine</a> · <a href="verification.json">Strojová evidence</a></p><p>Roční test není přepočtem hasičky ani domu ve Vranově; probíhal v oddělené syntetické databázi a všechny skutečné projekty byly zachovány.</p></section>']
    for p in POINTS:
        body.append('<section><h2>'+e(p['point'])+'. '+e(p['title'])+'</h2><p><b>Stav:</b> '+e(p['status'])+'</p><p>'+e(p['implemented'])+'</p><p><b>Co zůstává a proč:</b> '+e(p['reason'])+'</p><p><b>Řešení:</b> '+e(p['proposed_resolution'])+'</p><p><b>Doklady:</b> '+', '.join('<code>'+e(s)+'</code>' for s in p['evidence'])+'</p></section>')
    body.append('<h2>Prameny a přesný rozsah jejich použití</h2>')
    for s in SOURCES:body.append('<section><a href="'+e(s['url'])+'">'+e(s['title'])+'</a><p>'+e(s['scope'])+'</p></section>')
    body.append('<section><h2>Součinnost a zachování dat</h2><p>Pro pokračování vývoje teď není nutná další odpověď uživatele; zbylé implementační práce patří vývoji modulu.</p><p>Přesný nativní vstup nezávislého současného PENB by umožnil přejímku celé budovy a oficiální XSD s autorizovaným importem by umožnilo ověřit předání do ENEX; ani jedno nenahradí zbývající výpočtové metody.</p><p>Podle SHA-256 zůstalo zachováno '+e(len(projects))+' dokumentů skutečných projektů a '+e(len(baseline['protected_artifacts']))+' předchozích artefaktů.</p></section></html>')
    (OUT/'verification.html').write_text(''.join(body))
    print(json.dumps({k:result[k] for k in ['version','all_requested_points_resolved','software_checks','plugin','existing_data']},ensure_ascii=False))


if __name__=='__main__':report()
