"""Practice/code comparison; an audit backlog, not changed calculation acceptance."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,html,json,shutil

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-practice-audit-2026-10-28'
WEB=ROOT/'web/verification/penb-practice-audit-2026-10-28'


def run():
    OUT.mkdir(exist_ok=True)
    target=OUT/'audit001.json';assert not target.exists()
    sources=[
        dict(id='practice-inputs',title='ArchEnergy: podklady pro novostavbu a stávající budovu',kind='first_hand_provider_practice',url='https://budovyprukaz.cz/energeticky-stitek/pokdlady/'),
        dict(id='practice-survey',title='Ing. Tomáš Karlík: čtyři kroky zpracování PENB',kind='first_hand_provider_practice',url='https://www.energeticky-auditor.cz/zpracovani-penb/'),
        dict(id='standardized',title='MPO: vysvětlení PENB a typického užívání',kind='official_explanation_2023_not_current_legal_consolidation',url='https://mpo.gov.cz/cz/energetika/uspory-energie/uspory-v-praxi/prukaz-energeticke-narocnosti-budov/prukaz-energeticke-narocnosti-budovy--277417/'),
        dict(id='official-output',title='SEI: protokol a grafické znázornění PENB',kind='official_explanation',url='https://sei.gov.cz/?page_id=9504'),
        dict(id='decree',title='Vyhláška 264/2020, aktuální konsolidace od 1.9.2024, §7–9 a příloha4',kind='readable_legal_consolidation',url='https://www.zakonyprolidi.cz/cs/2020-264',official_publication='https://e-sbirka.gov.cz/sb/2020/264'),
        dict(id='methodology',title='MPO: metodika výkonu činnosti specialisty, listopad2025, §5 str10–11',kind='official_nonbinding_methodological_guidance',url='https://mpo.gov.cz/assets/cz/energetika/uspory-energie/energeticti-specialiste/informace-pro-energeticke-specialisty/2025/10/Metodika-vykon-cinnosti-ES-listopad-2025.pdf'),
        dict(id='vendor-workflow',title='DEKSOFT ENERGETIKA: manuál8.0.5, energetický model a zónování str60',kind='first_party_software_process_not_arithmetic_etalon',url='https://deksoft.eu/cms-document/get?id=47'),
        dict(id='inspection',title='SEI: zveřejněné závěry konkrétní kontroly PENB, odpověď2026',kind='official_case_findings_not_validation_etalon',url='https://sei.gov.cz/?page_id=3476'),
    ]
    steps=[
        ('Účel a rozsah','Určit hodnocenou budovu, aktuální/navrhovaný stav a účel prodej, pronájem, novostavba nebo změna. Zvolený účel určuje posuzované požadavky.','decree'),
        ('Převzetí podkladů','Půdorysy a rozměry, dostupné řezy/pohledy, konstrukce a výplně, popis vytápění/TV/VZT/chlazení/osvětlení/OZE; u existujícího domu také starší podklady a změny.','practice-inputs'),
        ('Ověření stavu','Doplnit chybějící rozměry, fotografie a údaje zařízení, porovnat dokumentaci se skutečným stavem; prohlídku či zaměření provést podle potřeb případu.','practice-survey'),
        ('Analytický model','Stanovit vhodné energetické zóny, nevytápěné prostory, obálku, orientaci, stínění a geometrické veličiny; místnost nemusí být samostatnou energetickou zónou.','vendor-workflow'),
        ('Výpočet a kontrola','Použít typické užívání a odpovídající klima, skutečné soustavy i příslušnou referenci; skutečné faktury jsou samostatný provozní podklad.','standardized'),
        ('Opatření a alternativy','Posoudit vhodnost a proveditelnost alternativ a společný účinek doporučených opatření. Obecná pracovní varianta nenahrazuje návrh pro konkrétní budovu.','decree'),
        ('Dokument a odborné převzetí','Připravit úplný protokol a grafické znázornění, ověřit soulad hodnot a vstupů; odborné vystavení náleží oprávněnému specialistovi.','official-output'),
        ('Evidence a předání','Metodika MPO k hlášence ENEX uvádí nativní vstupní data programu, XML nebo příslušné tabulky a PDF průkazu; připravit také dohledatelný archiv zakázky.','methodology'),
    ]
    findings=[
        dict(id='P01',priority='P1',title='Přejímka celého dokumentu neumí složit hotovou tepelnou vazbu soustav',state='observed_in_code_not_fixed',proof=[('backend/penb_completion.py',150),('backend/penb_thermal_store_acceptance.py',62)],
            detail='Completion porovnává celý původní compiled.actual s fyzickým vstupem výsledku a při odlišnosti blokuje actual_compiler_binding; konvergovaná vratná tepelná výměna je přitom oprávněnou změnou hodinových zisků.',
            remedy='Přijmout pouze přesně vymezenou změnu doloženou čerstvým důkazem tepelné vazby; zachovat kontrolu všech ostatních parametrů.',
            acceptance='Celý worker s podporovaným zásobníkem projde až k nepodepsanému dokumentu; po změně room-flow, zóny nebo nesouvisející geometrie přejímka selže.'),
        dict(id='P02',priority='P1',title='Odpověď v chatu není zaručeně spotřebovaný vstup',state='demonstrated_pending_transfer',proof=[('backend/penb_questions.py',219),('artifacts/penb-thermal-store-2026-10-28/user-preheater-facts004.json',1)],
            detail='Ledger a přenosové nástroje existují, ale konkrétní fakta zásobníku zůstala v přípravném artefaktu s placement_consumed_into_live_solver=False; room21 ještě nemá doloženou vazbu na aktuální solver zone_id.',
            remedy='Provázat odpověď se zdrojovým ledgerem, náhledem přenosu a aktuální typovanou konfigurací; rozlišit zapsáno, přeneseno a vypočteno.',
            acceptance='Kontrola ukáže přesnou hodnotu a zdroj na solverovém operand path; při nepřenesené odpovědi další krok nesmí tvrdit hotové zadání.'),
        dict(id='P03',priority='P1',title='Chybí ucelený záznam ověření skutečného provedení',state='missing_dedicated_workflow',proof=[('backend/penb.py',74),('backend/penb_workflow.py',65)],
            detail='Obecné odkazy survey a source_note nejsou protokol kdo, kdy a které části ověřil, co se liší od dokumentace a kam nebyl přístup.',
            remedy='Přidat přehled rozhodujících konstrukcí/soustav, datum a způsob ověření, odpovědnou osobu, fotografie či měření, rozpory a neověřené části.',
            acceptance='U každé rozhodující kategorie lze dohledat skutečný podklad či odůvodněnou náhradu; nedostupná místa se nezmění v potvrzený stav.'),
        dict(id='P04',priority='P1',title='Vestavěné scénáře nejsou kompletní doporučení pro konkrétní budovu',state='partial_implementation',proof=[('backend/penb_assessment_calc.py',369),('backend/penb_assessment_calc.py',393),('backend/penb_measures.py',8)],
            detail='Automatika stále vytváří pracovní zateplení s plynovým zdrojem a TČ s COP3,2. Funkce pro alternativy hodnotí předané náklady a proveditelnost, ale sama je nezjišťuje.',
            remedy='Přidat inventář vhodných opatření, místní omezení, zdrojové parametry a náklady, vysvětlení neproveditelnosti a přepočet kombinací.',
            acceptance='Návrh vychází ze skutečné budovy, vykazuje společné úspory a příslušné požadavky; nedoložený pevný COP se nevydává za doporučenou soustavu.'),
        dict(id='P05',priority='P1',title='Úplnost závazného formuláře a konkrétního PDF není převzatá',state='unverified_not_absent',proof=[('backend/penb_document.py',185),('backend/penb_completion.py',259)],
            detail='A–K data a vlastní grafické stránky existují, ale source_artwork_current_version_verified=False; běžná kontrola PDF potvrzuje textové stránky, ne celý předepsaný obsah a jeho vazbu na výsledek.',
            remedy='Mapovat každou položku aktuálního vzoru na datové pole, výpočet a místo PDF; ověřit jednotky, zaokrouhlení a skutečně vykreslený celý dokument.',
            acceptance='Vyplněný úplný příklad i příklad více zón/soustav projdou obsahovým a vizuálním porovnáním; grafika a tabulky čerpají totožná data.'),
        dict(id='P06',priority='P2',title='Vývojový audit a klientský PENB jsou smíchané',state='presentation_workflow_gap',proof=[('backend/penb_assessment_pdf.py',383),('backend/penb_assessment_pdf.py',1208)],
            detail='Výsledný dokument míchá klientské stránky, pracovní scénáře, podrobnosti solveru a vývojové normové kontroly.',
            remedy='Oddělit průkaz/protokol, vysvětlení doporučení pro klienta a technický validační annex/replay; zachovat společný identifikátor výpočtu.',
            acceptance='Klientský výstup obsahuje potřebné informace bez vývojového balastu; každý související výstup má stejnou verzi vstupů a výsledků.'),
        dict(id='P07',priority='P2',title='Replay není úplný archiv zakázky',state='partial_implementation',proof=[('backend/penb_assessment.py',249)],
            detail='Máme výpočtové operandy a zdrojové otisky, ale úplný spis musí spojit originály podkladů, ověření stavu, změny, vlastní zadání, finální dokument a předání.',
            remedy='Vytvořit samostatný archiv s manifestem skutečných souborů, přístupovými právy a vazbou na odborně převzaté vydání.',
            acceptance='Předaný balíček jde otevřít nezávisle na původních projektových ID a obsahuje skutečné podklady; chráněná plná znění norem se do něj nepřibalují.'),
        dict(id='P08',priority='P2',title='Neúplný úvodní výběr rozsahu zakázky',state='bounded_current_scope',proof=[('backend/penb_requirements.py',80)],
            detail='Podporované účely jsou typované, ale není úplný průvodce výjimkami, částí budovy, areálem a hranicemi více objektů.',
            remedy='Rozšířit vstupní rozhodnutí o hodnoceném celku a odůvodněné předání neobvyklého případu specialistovi.',
            acceptance='Smíšené využití, garáž, nevytápěná půda a více objektů nespadnou bez upozornění do výchozího rodinného domu.'),
        dict(id='P09',priority='P2 – odložené zadáním',title='ENEX zůstává pracovním exportem',state='explicitly_deferred',proof=[('backend/penb_enex.py',30),('backend/penb_document.py',53)],
            detail='Současná implementace nemá ověřené aktuální XSD, číselníky ani autorizovaný import.',
            remedy='V posledním integračním kroku ověřit oficiální formát a předání přes oprávněného specialistu; průběžně připravovat datový balíček.',
            acceptance='Doložený import konkrétního exportu a kontrola vrácených evidenčních údajů; XML validní syntakticky není automaticky přijatý ENEX.'),
        dict(id='P10',priority='P2 – externí krok',title='Chybí evidence odborného převzetí, vydání a oprav',state='deliberately_unsigned_output_plus_lifecycle_gap',proof=[('backend/penb_document.py',204)],
            detail='Prázdné místo pro podpis je správný cílový stav softwarového výstupu, ale nezastupuje následné odborné převzetí, evidenci a archivaci skutečně vydaného souboru.',
            remedy='Umožnit připojit doložené převzetí specialistou, finální podepsaný soubor a evidenci; opravy verzovat vůči původnímu vydání.',
            acceptance='Software nevytváří cizí podpis ani automatické právní vydání; lze dohledat kdo převzal který přesný dokument a co jej případně nahradilo.'),
    ]
    observed=[
        dict(kind='RD',date='2025-06-09',pdf_pages=13,protocol_pages=11,url='https://d18-a.sdn.cz/d_18/c_attachment_p7_A/nDJ4VEZEqCs9CyUMDFfzY2Z/9f51.pdf'),
        dict(kind='RD',date='2025-10-24',pdf_pages=13,url='https://d18-a.sdn.cz/d_18/c_attachment_oe_A/kOzmiQlmfoDiQhqGUyExO4xJ/06b6.pdf'),
        dict(kind='BD',date='2025-08',pdf_pages=20,includes='Author technical report and authorization copy in addition to graphic/protocol',url='https://1251bce557.clvaw-cdnwnd.com/79a460bf48ae6609827ff7a109cb9eb3/200006412-990fb990fc/903%20-%20%20PENB%20-%202025.pdf'),
    ]
    files=sorted({path for finding in findings for path,_ in finding['proof']}|{'backend/penb_thermal_store15316.py','backend/penb_thermal_store_project.py'})
    snapshot=OUT/'reviewed-source001';manifest={}
    for rel in files:
        p=ROOT/rel;dest=snapshot/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(p,dest);manifest[rel]=hashlib.sha256(dest.read_bytes()).hexdigest()
    audit=dict(schema='PENB-professional-practice-vs-local-process/v1',observed_at_utc=datetime.now(timezone.utc).isoformat(),
        scope='Research and static current-code audit; no new normative calculation acceptance or implementation fix.',
        sources=sources,professional_workflow=[dict(step=n+1,title=t,description=d,source_id=s) for n,(t,d,s) in enumerate(steps)],
        available_strengths=['Source/uncertainty ledger and conflict detection','Typed intake and questions lifecycle','Explicit purpose and separate reference roles','Current hourly calculations and bounded component proofs','A–K document data, PDF and replay'],
        findings=findings,observed_document_examples=observed,
        page_count_is_not_a_legal_or_statistical_requirement=True,public_examples_used_as_calculation_etalon=False,
        assumptions=['Do not require cuts or construction schedules as always-present user inputs; accept measured/sourced replacements where the method permits.','No universal claim that personal on-site inspection is mandatory in every case.','Photorealistic3D is optional for PENB; analytic geometry and sourced physical/system properties are the practical priority.','Operational calibration/invoices remain separate from standardized PENB.'],
        read_source_manifest=manifest,concurrent_master1_work='New norms/remaining methods in progress; this audit changes no backend or plugin source.',
        backend_modified=False,new_annual_simulations=0,new_tests=0,whole_PENB_accepted=False)
    target.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n')
    WEB.mkdir(parents=True,exist_ok=True);shutil.copy2(target,WEB/'audit.json')
    e=lambda s:html.escape(str(s))
    source_map={s['id']:s for s in sources}
    flow=''.join('<li><strong>'+e(t)+'</strong> — '+e(d)+' <a href="'+e(source_map[s]['url'])+'">Zdroj</a></li>' for t,d,s in steps)
    rows=''.join('<tr><td>'+e(f['id'])+'<br><strong>'+e(f['priority'])+'</strong></td><td><strong>'+e(f['title'])+'</strong><p>'+e(f['detail'])+'</p></td><td>'+e(f['remedy'])+'<p><strong>Přejímka:</strong> '+e(f['acceptance'])+'</p><small>'+e('; '.join(p+':'+str(n) for p,n in f['proof']))+'</small></td></tr>' for f in findings)
    examples=''.join('<li><a href="'+e(v['url'])+'">'+e(v['kind'])+', '+e(v['date'])+'</a>: '+str(v['pdf_pages'])+' stran PDF'+('; protokol11stran' if v.get('protocol_pages') else '')+'.</li>' for v in observed)
    links=''.join('<li><a href="'+e(v['url'])+'">'+e(v['title'])+'</a> — '+e(v['kind'])+'</li>' for v in sources)
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB – běžná praxe a mezery RE:BUILD</title><style>body{font:16px/1.6 system-ui,sans-serif;background:#f5f7f4;color:#18343a;margin:0}main{max-width:1140px;margin:40px auto;padding:0 24px 60px}h1{font-size:34px;line-height:1.2}h2{font-size:24px;margin-top:32px}table{border-collapse:collapse;width:100%;background:white}td,th{padding:13px;text-align:left;vertical-align:top;border-bottom:1px solid #d6dfda}th{background:#e5eeea}td:first-child{min-width:85px}td:nth-child(2){width:36%}p{margin:10px 0}a{color:#086ba1}small{font-size:12px;overflow-wrap:anywhere}li{margin:9px 0}.small{font-size:14px;color:#4b6468}@media(max-width:700px){table,tbody,tr,td{display:block}th{display:none}td:nth-child(2){width:auto}}</style><main>
<p class="small">RE:BUILD · procesní audit · 28. 10. 2026</p><h1>Od podkladů k předanému PENB: běžná praxe a mezery našeho systému</h1>
<p><strong>Hlavní zjištění:</strong> máme řadu potřebných funkcí a dílčích přejímek, ale chybí dokončené propojení celé zakázky: ověření vstupů, skutečný přenos odpovědí, vhodná opatření, přijatý konečný formulář a evidované předání.</p>
<p class="small">Jde o rešerši a statickou kontrolu aktuálních zdrojů. Nebyl změněn výpočetní kód, spuštěn nový roční výpočet ani prohlášen hotový PENB. PENB master1 dál řeší nové normy; hotový zásobník se znovu neotevírá.</p>
<h2>Jak probíhá běžná zakázka</h2><ol>'''+flow+'''</ol>
<h2>Co specialista obvykle přebírá</h2><p>Identitu a účel budovy; dostupné výkresy a rozměry; informace o materiálech, oknech a dveřích; technické údaje zdrojů, zásobníků, rozvodů, větrání a OZE. Když dokumentace chybí, doplňuje se zaměření, šetření, technické listy či odůvodněné náhradní vstupy. Řez ani rozpis skladeb nemají být u nás automatickou podmínkou zahájení.</p>
<p>Scan, fotografie a mapy mohou pomoci doplnit analytický model. Fotorealistická kopie sama neprokazuje materiálové vlastnosti, průtoky nebo účinnosti zařízení. Energetické zóny se volí podle charakteru užívání a podmínek; každá místnost nemusí být samostatnou zónou.</p>
<h2>Finální výstup a jeho rozsah</h2><p>Klientský průkaz má grafické znázornění a protokol: identifikaci, energie a měsíční průběh, tepelné toky, obálku, soustavy, doporučená opatření a posouzení požadavků. Navazuje odborné převzetí, podpis a evidence specialistou. U nás zůstává místo pro podpis správně prázdné, dokud k převzetí nedojde.</p>
<p>Příklady skutečných zveřejněných dokumentů z roku2025:</p><ul>'''+examples+'''</ul><p class="small">Tři pozorování ilustrují rozsah, neurčují statistický průměr ani povinný počet stran; dokumenty nebyly použity jako etalon správnosti energetických výpočtů.</p>
<h2>Konkrétní nedostatky a způsob ověření opravy</h2><table><tr><th>Priorita</th><th>Nález</th><th>Řešení a důkaz dokončení</th></tr>'''+rows+'''</table>
<h2>Co už je dobrý základ</h2><p>Strukturované zdroje a nejistoty, kontrola rozporů, doptávání s ledgerem, oddělení účelu a referenčních rolí, normový versus provozní výpočet, hodinové energetické knihy a reprodukovatelné výstupy. Chybějící části nemají vést k opakování již přijatých komponent.</p>
<h2>Kontroly podle skutečných nálezů SEI</h2><p>Ve zveřejněné odpovědi2026 SEI popsala mimo jiné vynechané suterénní schodiště z EVP, chybějící pomocnou energii TV, neuvedené konstrukce k zemině a nevytápěným prostorům a chybné sezonní účinnosti či osvětlení. Tyto kategorie mají být explicitními kontrolami našeho průchodu; kontrolované starší průkazy nejsou výpočtovým etalonem.</p>
<h2>Doporučená změna postupu</h2><p>Další přejímku vést nad jedním úplným doloženým spisem: skutečné podklady → ověřený stav a rozpory → zdrojový přenos → skutečnost a reference → konkrétní opatření → úplný formulář → předání a archiv. Každý z uvedených nálezů má vlastní podmínku dokončení; nový počet komponentních testů ji nenahrazuje.</p>
<h2>Zdroje a stav auditu</h2><p><a href="audit.json">Strojový audit, odkazy na kód, opatření a otisky prohlédnutých zdrojů</a></p><ul>'''+links+'''</ul></main></html>'''
    (WEB/'index.html').write_text(page)
    print(json.dumps(dict(report=str(WEB/'index.html'),audit=str(target),findings=len(findings)),ensure_ascii=False))


if __name__=='__main__':run()
