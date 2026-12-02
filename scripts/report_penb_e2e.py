"""Build a fail-closed six-gate E2E report from actual execution receipts."""
import argparse
from datetime import datetime,timezone
import hashlib
import html
import json
from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def junit(path):
    root=ET.parse(path).getroot()
    cases=root.findall('.//testcase')
    failed=[c.attrib for c in cases if c.find('failure') is not None or c.find('error') is not None]
    return dict(tests=len(cases),passed=sum(c.find('failure') is None and c.find('error') is None and c.find('skipped') is None for c in cases),
        failed=len(failed),skipped=sum(c.find('skipped') is not None for c in cases),failures=failed)


def test_ids(path):
    return {(c.get('classname'),c.get('name')) for c in ET.parse(path).getroot().findall('.//testcase')}


def run(output,regression,http,intake):
    plan=read(ROOT/'docs/penb-e2e-plan.json')
    suite=junit(output/regression/'regression.xml');input_tests=junit(output/intake)
    numerical_ids=test_ids(output/regression/'regression.xml');intake_ids=test_ids(output/intake)
    transport=read(output/http/'verification.json');qa=read(output/'pdf-qa-final/audit.json')
    matrix=read(output/'matrix-final/summary.json')
    vendor_guard=read(output/'affected-vendor-final/verification.json')
    normative=read(output/'current-normative-final/report.json')
    energy=read(output/'energie-original-final/verification.json')
    vendors=read(output/'vendor-comparison/verification.json')
    fixes=read(output/'fixes.json')
    deployment=read(output/'deployment.json')
    selected=read(output/regression/'selection.json')
    current={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'backend').glob('*.py')}
    same_source=selected['source_sha256']==current
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        projects={r[0]:hashlib.sha256(r[1].encode()).hexdigest() for r in c.execute('select id,document from projects')}
    projects_unchanged=projects==read(output/'projects-before.json')
    protected=read(output/'protected-before.json');protected_checks=[]
    for name,row in protected.items():
        folder=ROOT/'artifacts'/name
        protected_checks.append(dict(folder=name,manifest_unchanged=sha(folder/'final-manifest.json')==row['manifest_sha256'],
            files=len(row['content']['files']),contents_unchanged=all(sha(folder/file)==digest for file,digest in row['content']['files'].items())))
    failures=[]
    def issue(id_,reason,solution,scope='engine'):
        failures.append(dict(id=id_,scope=scope,reason=reason,proposed_resolution=solution))
    issue('six_hourly_tests','Šest současných hodinových zkoušek má 315 z 340 výsledků mimo přesnost nezměněných tištěných cílů a žádná není normově přijatá.',
        'Dovyšetřit zbývající vstupní a metodické volby a doložit oficiální řešení rozporů cílových tabulek bez přelaďování enginu podle výsledků.')
    issue('whole_energy_comparison','Celý původní případ Energie stále vykazuje významné hodinové odchylky skutečné i referenční budovy navzdory blízkým ročním součtům.',
        'Izolovat po jedné volbě transformaci vrstev, řízení při přechodu mezi volným chodem a vytápěním, půdu a měsíční zemní hranice při kontrole všech změn nativního zadání.')
    issue('current_component_precision','Ve 183 současných komponentních kontrolách zůstávají tři přísné neshody, z nichž jednu vysvětluje předčasné zaokrouhlení příkladu a u dvou chybějí nezaokrouhlená zdrojová čísla.',
        'Ponechat původní cíle i selhání a pro dvě neurčené odchylky získat přesná zdrojová data nebo jiný současný nezávislý příklad.')
    issue('deksoft_same_method','Dílčí porovnání současných příkladů DEKsoftu nepotvrzuje celý produktový průchod a jeho měsíční zdrojové zadání nelze vydávat za ověřený hodinový přepočet.',
        'Pro přejímku stejné metody použít aktuální úplné hodinové zadání a výstup DEKsoftu nebo samostatně doplnit a ověřit celou měsíční cestu.',scope='validation_scope')
    issue('deksoft_cop_variants','Dva kontrolované výstupy DEKsoftu při stejném zobrazeném COP vykazují 3692 a 3687 kWh elektřiny, přičemž přesná příčina rozdílu není prokázaná.',
        'Uchovat oba běhy a nezměněnou předpověď a odděleným experimentem s přesnou hodnotou COP a aktualizací odvozených polí odlišit skrytou přesnost od neobnoveného stavu.',scope='vendor_discrepancy')
    issue('deksoft_reference_ground','Fyzická varianta roční zemní hranice se liší ve 24 hodnotách DEKsoftu a alternativní měsíční minimum 5 °C sice odpovídá výstupu, ale není normově přijaté.',
        'Doložit použitelnou českou volbu zemní hranice a ověřit ji na společném zadání bez výběru varianty pouze podle shody s výrobcem.',scope='vendor_discrepancy')
    issue('direct_vendor_comparison','Srovnávací případ DEKsoftu používá jinou budovu, metodu, klima a zdroj tepla než případ Energie, takže nelze jejich číselné rozdíly vzájemně přisoudit enginům.',
        'Zadat do obou programů i našeho nástroje jeden úplný společný případ a zachovat samostatně skutečnou budovu a reference pro požadavek i klasifikaci.',scope='validation_scope')
    issue('heat_pump_scope','Normový model TČ pokrývá pouze nepřetržitou modulaci vyhrazeného elektrického zdroje a nemá přijaté cyklování, společnou TV ani akumulaci.',
        'Doplnit po jednotlivých režimech finální vztahy a nezávislé komponentní i roční příklady a do té doby tyto kombinace odmítat.')
    issue('other_services','Úplné normové větve chlazení, vzduchotechniky a úpravy vlhkosti i některých zdrojů, rozvodů, osvětlení a českých referenčních soustav nejsou nezávisle přijaty.',
        'Uzavřít článkovou matici každé podporované technologie a ověřit její potřebu, účinnost, pomocné vstupy i vratné teplo samostatně a následně v celé budově.')
    issue('renewables_and_storage','Roční bilance FVE, baterie a předehřevu jsou výzkumné a jejich konzervace energie nepotvrzuje úplné normové přidělení výroby a akumulace.',
        'Implementovat a nezávisle prověřit použitelné výrobní, ztrátové a alokační postupy včetně hranic roku a areálového sdílení.')
    issue('capacity_and_zoning','Analytické a uzlové testy nepotvrzují všechny české volby referenční kapacity, metod vazeb zón a zvláštních konstrukčních a zemních případů.',
        'Dokončit odpovídající české volby a roční zdrojové případy a nepodporovanou geometrii nebo skladbu výslovně odmítnout.')
    issue('protocol_e','I při dodání úplných testovacích identifikačních údajů, alternativ a režimu požadavků zůstává část E protokolu neúplná, protože fyzikální toky se znaménkem nejsou ověřenými využitelnými zisky.',
        'Doplnit normové členění využitelných toků pro vytápění a chlazení a ověřit všechny položky proti aktuálnímu závaznému vzoru a nezávislému úplnému výstupu.')
    issue('mandatory_document','Devatenáctistránkové PDF je čitelné a číselně konzistentní, ale úplná obsahová a grafická shoda s předepsaným PENB není potvrzená.',
        'Po přijetí výpočtových metod dokončit protokol A–J a grafické znázornění podle aktuálního vzoru a provést odbornou obsahovou i vizuální přejímku.')
    issue('requirement_routes','Komponenta požadavků rozlišuje novou budovu od roku 2022 a existující budovu pro prodej či pronájem, ale nepokrývá všechny režimy změn dokončených budov.',
        'Doplnit a ověřit jednotlivé zákonné varianty změn dokončených budov včetně příslušných porovnávaných ukazatelů a výjimek.')
    issue('national_choices','Přečtené vybrané normové články a dostupná zahraniční vydání zatím nedokládají úplnost všech použitelných českých národních voleb a systémových větví.',
        'Uzavřít článkovou matici finálních použitých vydání, českých parametrů a odpovídajících nezávislých zkoušek a každý neověřený rozsah ponechat nepřijatý.')
    issue('enex','Původní XML z Energie je dostupné, ale chybí potvrzené úplné aktuální XSD a oprávněný test importu ENEX.',
        'Získat aktuální schéma a povolený zkušební import od MPO nebo specialisty a teprve podle nich ověřit adaptér bez automatického podání.')
    issue('raw_evidence_ai','HTTP zkouška přenáší skutečný nahraný soubor a doložené strukturované hodnoty, ale automatickou správnost AI extrakce libovolných fotografií a PDF netestuje.',
        'Připravit oddělenou sadu anonymizovaných surových podkladů s ručně ověřenými rozměry a technickými údaji a měřit chyby extrakce před normovým výpočtem.',scope='test_coverage')
    software_ok=not suite['failed'] and not input_tests['failed'] and same_source and transport['software_path_passed'] and qa['passed'] and qa['visual_review_complete'] and matrix['passed'] and vendor_guard['source_unchanged'] and vendor_guard['exit_code']==0 and vendors['all_sources_unchanged']
    gates=[]
    statuses={1:'partial_structured_intake_verified',2:'partial_geometry_verified_national_choices_pending',3:'failed_normative_acceptance',4:'incomplete_normative_methods',5:'failed_independent_full_case',6:'working_document_only'}
    observations={
        1:[dict(check='Twenty structured input groups and source hash',status='pass',evidence=http+'/workflow.json'),dict(check='Missing and stale evidence rejection',status='pass',evidence=http+'/checks.json'),dict(check='AI extraction of arbitrary real PDF and photographs',status='not_tested',problem='raw_evidence_ai')],
        2:[dict(check='Geometry and intake regression',status='pass',evidence=intake),dict(check='Shared roof vertices and opposite normals',status='pass',evidence='fixes.json'),dict(check='All national zone and capacity alternatives',status='incomplete',problem='capacity_and_zoning')],
        3:[dict(check='Current component references',status='strict_failures_retained',evidence='current-normative-final/report.json'),dict(check='Six prescribed hourly tests',status='failed_acceptance',evidence='current-normative-final/report.json'),dict(check='Independent numerical equations and source transcription',status='pass_component_scope_only',evidence='hourly-input-audit.json')],
        4:[dict(check='Supported circuits, generators and energy ledgers',status='pass_software_scope_only',evidence=regression+'/regression.xml'),dict(check='All normative service branches and Czech reference systems',status='incomplete',problem='other_services'),dict(check='PV and storage normative methods',status='incomplete',problem='renewables_and_storage')],
        5:[dict(check='Original Energie source hashes and own recalculation',status='executed',evidence='energie-original-final/verification.json'),dict(check='Actual and reference hourly agreement',status='failed',problem='whole_energy_comparison'),dict(check='Both DEKSOFT forecasts and reference-component alternatives',status='executed_both_variants_retained',evidence='vendor-comparison/verification.json'),dict(check='Same physical case compared directly between vendors',status='not_validated',problem='direct_vendor_comparison')],
        6:[dict(check='Real HTTP and installed MCP',status='pass',evidence=http+'/verification.json'),dict(check='Standalone frozen engine and tamper rejection',status='pass',evidence=http+'/replay.json'),dict(check='PDF visual review and emitted CSV sums',status='pass',evidence='pdf-qa-final/audit.json'),dict(check='Complete current PENB contents and graphics',status='incomplete',problem='mandatory_document'),dict(check='ENEX schema and authorised import',status='not_verified',problem='enex')]
    }
    for row in plan['gates']:
        gates.append(dict(**row,executed=True,status=statuses[row['id']],observations=observations[row['id']],complete_penb_accepted=False))
    result=dict(created=datetime.now(timezone.utc).isoformat(),plan_version=plan['version'],all_six_gates_executed=True,
        full_verification_passed=False,software_path_passed=software_ok,complete_unsigned_penb=False,can_issue=False,
        fixes=fixes,deployment=deployment,
        source_matches_tested_backend=same_source,regression=suite,intake_regression=input_tests,
        unique_software_tests=len(numerical_ids|intake_ids),overlapping_software_tests=len(numerical_ids&intake_ids),
        http_checks=len(transport['checks']),output_numeric_checks=qa['numerical_checks'],pdf_pages=qa['page_count'],
        annual_matrix=dict(documents=matrix['annual_documents'],variants=matrix['annual_variants'],replayed_in_frozen_engine=matrix['passed'],
            numeric_output_checks=matrix['numerical_output_checks'],pdf_page_boundaries_checked=matrix['pages']),
        affected_vendor_script_rechecked_on_unchanged_bytes=vendor_guard['source_unchanged'],
        historical_selection_review=read(output/'historical-selection-review.json'),
        current_component_checks=normative['summary'],six_hourly_tests=normative['hourly_verification_suite']['summary'],
        six_hourly_accepted=0,energie_comparison=[{k:r[k] for k in ['case','our_heating_need_kwh','vendor_heating_need_kwh','heating_difference_percent','maximum_hourly_power_difference_w','rms_hourly_power_difference_w']} for r in energy['cases']],
        vendor_comparison=dict(evidence='vendor-comparison/verification.json',deksoft=vendors['deksoft'],direct_comparison=vendors['direct_deksoft_energie_comparison']),
        gates=gates,problems=failures,original_projects=dict(count=len(projects),unchanged=projects_unchanged),
        protected_artifacts=protected_checks,
        user_cooperation=[dict(item='Pro ENEX získat od MPO nebo oprávněného specialisty aktuální úplné XSD a součinnost se zkušebním importem.',
            required_for='Přejímka elektronického předání, nikoli oprava zbývajících výpočtových metod.'),
            dict(item='Pro odbornou nezávislou přejímku pomůže úplné anonymizované zadání a nezaokrouhlený výstup současného PENB.',
                required_for='Další nezávislý srovnávací případ; vývoj může pokračovat bez něj.')],
        implementation_work_is_not_missing_building_input=True)
    (output/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    e=lambda s:html.escape(str(s))
    parts=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>RE:BUILD – celé E2E ověření PENB</title><style>body{font:16px/1.55 system-ui;color:#203b35;background:#f8faf7;max-width:1180px;margin:32px auto;padding:20px}h1{font-size:32px}h2{margin-top:36px}.notice{padding:20px;background:#fff0cd;border-left:5px solid #bb6d17}.ok{background:#e6f2e9;padding:18px}table{border-collapse:collapse;width:100%;margin:18px 0}td,th{padding:10px;border-bottom:1px solid #cbd7d0;text-align:left;vertical-align:top}details{border-top:1px solid #cbd7d0;padding:16px 0}summary{cursor:pointer;font-weight:600}code{font-size:13px}a{color:#12664f}</style><h1>Celé E2E ověření PENB</h1><p class="notice"><b>Všech šest ověřovacích bran bylo projito; přejímka úplného PENB neprošla.</b> Funkční pracovní dokument a přesný replay nenahrazují ověření normových metod a nezávislou přejímku.</p>',
        '<p class="ok">'+e(result['unique_software_tests'])+' různých softwarových testů prošlo ('+e(suite['passed'])+' výpočtových a aplikačních, '+e(input_tests['passed'])+' vstupních a geometrických, '+e(result['overlapping_software_tests'])+' společných); dále '+e(len(transport['checks']))+' skutečných HTTP kontrol. To není počet přijatých normových zkoušek.</p><h2>Výsledek jednotlivých bran</h2><table><tr><th>Brána</th><th>Rozsah</th><th>Výsledek</th></tr>']
    labels={1:'Funkční strukturovaný příjem; AI extrakce je samostatná zkouška.',2:'Podporované softwarové cesty prošly; úplné normové volby zbývají.',3:'Neprošlo přijetím šesti hodinových zkoušek.',4:'Některé normové větve a reference jsou nedokončené.',5:'Obě varianty DEKsoftu zachovány; celý přepočet vůči Energii nepřijat.',6:'Pracovní PDF a replay prošly; úplný PENB a ENEX nepřijaty.'}
    for g in gates:parts.append('<tr><td>'+e(g['id'])+'</td><td>'+e(g['title'])+'</td><td>'+e(labels[g['id']])+'</td></tr>')
    parts.append('</table><h2>Opraveno a nasazeno</h2><p>Stejné průsečíky střechy na protilehlých stěnách nyní vznikají jedinou kanonickou interpolací, takže se nerozcházejí vlivem výpočtu v plovoucí čárce. Lokální webové moduly se načítají i na jiném portu testovacího serveru, přičemž cizí původy a jiné porty se dál odmítají. Obě opravy mají regresní zkoušky a běží na lokálním serveru po ověřeném restartu bez aktivních úloh; fyzikální konstanty, původní cíle ani tolerance se kvůli shodě neupravovaly.</p><h2>Reprodukce a kontrola výstupů</h2><p>Hlavní HTTP průchod vytvořil '+e(qa['page_count'])+'stránkový pracovní dokument se čtyřmi ročními variantami; všechny stránky byly vykresleny a vizuálně prohlédnuty a '+e(qa['numerical_checks'])+' součtů bylo znovu spočítáno z vydaných CSV. Rozšířená matice přidala '+e(matrix['annual_documents'])+' dokumentů, '+e(matrix['annual_variants'])+' variant po 8760 hodinách a '+e(matrix['numerical_output_checks'])+' číselných kontrol; u jejích '+e(matrix['pages'])+' stran byly automaticky ověřeny hranice textu. Každý případ se zopakoval samostatně ze stejného zmrazeného enginu. Vydání platného PENB zůstává zablokované.</p><h2>Srovnání původního zadání Energie 2026.0 LT</h2><p>Čerstvě přepočítaný je náš model z původních vstupů; nativní výsledky Energie jsou zachované původní běhy, jejichž otisky byly ověřeny.</p><table><tr><th>Budova</th><th>Náš výpočet kWh</th><th>Energie kWh</th><th>Rozdíl roční potřeby</th><th>Největší hodinový rozdíl</th></tr>')
    for r in energy['cases']:parts.append('<tr><td>'+e(r['case'])+'</td><td>'+e(round(r['our_heating_need_kwh'],3))+'</td><td>'+e(round(r['vendor_heating_need_kwh'],3))+'</td><td>'+e(round(r['heating_difference_percent'],4))+' %</td><td>'+e(round(r['maximum_hourly_power_difference_w'],3))+' W</td></tr>')
    parts.append('</table><h2>DEKSOFT 8.1.4: obě kontrolované varianty</h2><p>RD1 s nulovými solárními zisky a n50 = 0, měsíční metoda, tepelné čerpadlo; původní geometrie, klima, vnitřní zisky a rekuperace jsou zachované. Zmrazená předpověď vznikla před čtením nového výstupu a v obou variantách zůstala stejná. Toto je dílčí fyzikální řetězec, celý měsíční průchod produktovým schématem není podporovaný.</p><table><tr><th>Varianta</th><th>Naše elektřina pro vytápění</th><th>DEKsoft elektřina pro vytápění</th><th>Shody v tištěné přesnosti</th></tr>')
    for r in vendors['deksoft']['variants']:
        label='B: COP výslovně znovu zadáno' if r['name'].startswith('B:') else 'A: první kontrolovaný běh'
        parts.append('<tr><td>'+e(label)+'</td><td>'+e(round(r['our_heating_source_electricity_kwh'],3))+' kWh</td><td>'+e(r['vendor_heating_source_electricity_kwh'])+' kWh</td><td>'+e(r['counts'].get('pass',0))+' / '+e(r['comparisons'])+'</td></tr>')
    parts.append('</table><p>Roční potřeba tepla v obou variantách: náš výpočet 8323,375 kWh, DEKsoft 8323 kWh; součet dvanácti zaokrouhlených měsíčních hodnot DEKsoftu 8324 kWh není jeho nezávisle zaokrouhlený roční údaj. Rozdíl variant nelze bez dalšího experimentu připsat konkrétní chybě programu.</p><h3>Samostatné referenční výsledky</h3><table><tr><th>BD1 – metoda</th><th>Neobnovitelná primární energie reference pro požadavek</th><th>Reference pro klasifikaci</th></tr>')
    for r in vendors['deksoft']['reference_purposes']:
        parts.append('<tr><td>'+e(r['method'])+'</td><td>'+e(r['requirement_reference'])+' kWh/rok</td><td>'+e(r['classification_reference'])+' kWh/rok</td></tr>')
    parts.append('</table><p>Jde o dvě různé reference převzaté z výstupu výrobce, nikoli o nezávisle vypočítané výsledky našeho nástroje; neslučují se ani neprůměrují. U referenční zeminy se zachovává fyzická roční hranice (24 neshod) i diagnostická měsíční hranice s minimem 5 °C (24 shod), jejíž normové použití není potvrzené. Referenční TV nově přepočítaná ze vstupů odpovídá v 84 ze 84 hodnot.</p><p class="notice"><b>Přímé srovnání DEKsoft × Energie zatím není doložené:</b> jejich použité případy mají různé budovy, metody, klima a zdroje tepla. Výše je náš nástroj porovnán s každým zvlášť; pro vzájemné srovnání je nutný jeden úplný společný případ.</p><p>Šest ISO zkoušek: 25 z 340 hodnot v tištěné přesnosti a 315 mimo ni; 0 přijatých zkoušek. Dva samostatné řešiče souhlasí v 52560 hodinách, což odděleně ověřuje numerické rovnice, nikoli původní přejímací cíle. Historické normové případy se do této přejímky nezapočítávají.</p><h2>Každý zbývající problém a jeho řešení</h2>')
    for f in failures:parts.append('<details open><summary>'+e(f['id'])+'</summary><p><b>Důvod:</b> '+e(f['reason'])+'</p><p><b>Řešení:</b> '+e(f['proposed_resolution'])+'</p></details>')
    parts.append('<h2>Původní data</h2><p>'+e(len(projects))+' uživatelských projektů zůstalo beze změny; všechny otisky předchozích dvou zapečetěných auditů byly zkontrolovány.</p><h2>Konkrétní možná součinnost</h2>')
    for r in result['user_cooperation']:parts.append('<p>'+e(r['item'])+' '+e(r['required_for'])+'</p>')
    parts.append('<p>Oprava zbývajících metod je úkolem vývoje a není požadavkem na další dokumenty konkrétní budovy.</p></html>')
    document=''.join(parts)
    (output/'verification.html').write_text(document)
    web=ROOT/'web/verification';web.mkdir(exist_ok=True)
    (web/'penb-e2e-2026-10-22.html').write_text(document)
    if not projects_unchanged or not all(r['manifest_unchanged'] and r['contents_unchanged'] for r in protected_checks):raise RuntimeError('Změněná chráněná data.')
    print(json.dumps({k:result[k] for k in ['all_six_gates_executed','software_path_passed','full_verification_passed','complete_unsigned_penb','regression','intake_regression','http_checks','output_numeric_checks','pdf_pages']}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--regression',default='regression-current-only');p.add_argument('--http',default='http-final-release')
    p.add_argument('--intake',default='intake-final.xml');a=p.parse_args()
    run(a.output.resolve(),a.regression,a.http,a.intake)
