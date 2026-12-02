"""Summarise actual current vendor comparisons without claiming full PENB."""
import hashlib
import html
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-vendor-validation-2026-10-21'
BASE=ROOT/'validation/penb/vendor-current-2026-10-21'


def read(path):return json.loads(path.read_text())


def report():
    current=read(OUT/'final-reference/report.json')
    vendor=current['vendor_evidence'];review=read(BASE/'review.json')
    assert vendor==read(OUT/'live-vendor-evidence.json')
    regression=(OUT/'regression-final.txt').read_text()
    assert '77 passed' in regression
    preserved=read(OUT/'preservation-after.json')
    assert not preserved['changed_files']
    demo=read(OUT/'energie-demo-reproducibility.json')
    assert len(demo['files'])==32
    # The baseline extraction and the independently rerun script must agree.
    original=read(BASE/'energie-demo/manifest.json')
    assert {r['member']:r['sha256'] for r in demo['files']}=={r['member']:r['sha256'] for r in original['files']}
    result=dict(materials_review_complete=True,assessed_on='2026-10-21',
        complete_czech_penb_validated=False,can_issue=False,
        sources_reviewed=len(review['sources']),historical_suites_executed=False,
        regression_passed=77,regression_is_normative_acceptance=False,
        published_vendor_comparison=vendor['summary'],complete_vendor_building_comparisons=0,
        current_component_checks=current['summary'],hourly_checks=current['hourly_verification_suite']['summary'],
        current_hourly_cases_accepted=0,source_anomalies=vendor['source_anomalies'],
        fixed_issues=[dict(id='inclined-reference-window',description='Unsupported inclined glazing is rejected both at selection and for every original source plane, even when selection omits tilt.'),
            dict(id='validation-cli-success',description='Green component cases cannot make complete validation exit0 while required hourly cases or whole-scope acceptance remain unresolved.')],
        new_component='Explicit annual annex7 ledger; no inferred hourly credit or legal eligibility',
        deployed=read(OUT/'deployment.json'),existing_mcp_schema_verified=dict(tool='mcp__rebuild_assistant__get_penb_schema',site_balance_present=True),
        preservation=preserved,demo_archive_extracted_without_execution=True,demo_files=32,
        limitations=vendor['limitations'],user_cooperation_required_now=False,
        next_external_material='After licence activation: same current native project plus full input/result protocol, actual hourly results, weather/profile files, engine version and all calculation options.')
    (OUT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    (OUT/'vendor-report.json').write_text(json.dumps(vendor,ensure_ascii=False,indent=2)+'\n')
    e=lambda v:html.escape(str(v))
    body=['<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB – ověření podkladů DEKSOFT a Energie</title><style>body{max-width:1120px;margin:32px auto;padding:0 24px 60px;font:16px/1.55 system-ui;color:#203c37;background:#f6f5f0}h1{font-size:32px;line-height:1.2}h2{margin-top:36px}a{color:#16674f}table{border-collapse:collapse;width:100%;background:#fff;overflow-wrap:anywhere}td,th{padding:10px;text-align:left;border-bottom:1px solid #d1dcd5;vertical-align:top}th{background:#e6ede7}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}.card,section{background:#fff;border:1px solid #d1dcd5;padding:20px;border-radius:8px;margin:16px 0}.card b{display:block;font-size:30px}.note{background:#fff0d1;border-left:5px solid #bd822b;padding:18px}code{overflow-wrap:anywhere;font-size:13px}.small{font-size:14px;color:#52695e}@media(max-width:700px){.cards{grid-template-columns:1fr}table{font-size:13px}td,th{padding:6px}}</style></head><body>',
        '<p class="small">RE:BUILD · kontrola k 21. 10. 2026</p><h1>Podklady DEKSOFT a Energie použité pro ověření PENB</h1>',
        '<p class="note"><b>Úplný PENB stále není ověřený.</b> Nová shoda dílčí bilance nemění původní neshody hodinového řešiče ani zbývající normový rozsah.</p>',
        '<div class="cards"><div class="card"><b>15 / 15</b>buněk veřejného sešitu DEK se shoduje; 13 různých veličin</div><div class="card"><b>77</b>regresních testů prošlo; nejde o 77 normových etalonů</div><div class="card"><b>0</b>celých domů nezávisle porovnaných s těmito výrobci</div></div>',
        '<p>Prověřil jsem devět podkladů nebo skupin podkladů a odlišil jejich konkrétní použitelný rozsah; samotný rok souboru ani prohlášení výrobce o validaci nezaručují použitelnost příkladu pro současný český PENB.</p>',
        '<h2>Co se skutečně přepočítalo</h2><p>Nový komponent sestavuje roční bilanci již přidělené výroby elektřiny podle přehledu přílohy 7 vyhlášky 264/2020 ve znění 222/2024. Nemodeluje hodinové sdílení, vlastnické podmínky areálu, akumulaci ani kredit primární energie budovy.</p>',
        '<p>Vstupy jsou oddělené od nezměněných uložených výsledků veřejného sešitu; produkční výpočet očekávané hodnoty nečte a makra ani soukromý software se nespouštějí.</p>',
        '<table><tr><th>Buňka</th><th>Veličina (MWh/rok)</th><th>Náš výpočet</th><th>Veřejný výsledek DEK</th></tr>']
    for c in vendor['published_case']['checks']:
        body.append('<tr><td>'+e(c['cell'])+'</td><td>'+e(c['metric'])+'</td><td>'+e(format(c['calculated'],'.10g'))+'</td><td>'+e(format(c['expected'],'.10g'))+'</td></tr>')
    body.extend(['</table><p class="small">Přípustná numerická chyba porovnání je 10⁻⁹ MWh; jde o technickou kontrolu reprodukce, nikoli o toleranci stanovenou vyhláškou. Buňky I15/J26 a J15/J34 odkazují na stejné veličiny, proto 15 buněk znamená 13 různých metrik.</p>',
        '<p>Odděleně prošly tři odvozené kontroly pomocné energie čerpadla (15 W × 25 % doby provozu = 0,00375 kWh na jednu příslušnou hodinu) a čtyři kontroly rozsahu výběru svislých oken; odvozený výsledek není publikovaným číselným etalonem výrobce.</p>',
        '<h2>Chyba nalezená i v podkladu výrobce</h2>'])
    for item in vendor['source_anomalies']:
        body.append('<section><p>'+e(item['reason'])+'</p><p>Kontrolní změna H15 na 10 MWh při odpovídající výrobě 35 MWh vytvoří ve vzorci sešitu rozdíl '+e(item['source_formula_balance_gap_mwh'])+' MWh; náš součet zahrnuje tuto volnou výrobu a zůstává uzavřený.</p><p><b>Řešení:</b> '+e(item['proposed_resolution'])+'</p><p class="small">Jde o vlastní kontrolní změnu, nikoli o publikovaný etalon nebo zásah do originálního sešitu.</p></section>')
    body.extend(['<h2>Opravy v našem nástroji</h2><ul><li>Šikmá a střešní okna se už nemohou tiše přiřadit k omezenému výběru pro svislá okna; kontroluje se každý původní zdrojový sklon i při vynechaném úhlu ve výběru.</li><li>Validační skript nemůže vrátit úspěch pouze podle zelených dílčích případů, když povinné hodinové zkoušky nebo úplná přejímka zůstávají otevřené.</li><li>Roční bilance odmítá zápornou energii, nedostatečnou volnou výrobu, neuzavřený součet a dvojí identifikaci stejné výrobny.</li></ul>',
        '<h2>Které zdroje jsou použitelné</h2><table><tr><th>Podklad</th><th>Použití v této kontrole</th><th>Omezení</th></tr>'])
    descriptions={
        'DEK-current-overview':('Aktuální přehled programu a vzorů','Ověření názvů současných hodinových/měsíčních vzorů a verzí pomůcek.','Vzory jsou uvnitř aplikace; samotná stránka neposkytuje úplné vstupy a výsledky.'),
        'DEK-testing':('Veřejná stránka testování','Kontrola metodiky a rozdílných vstupů ASHRAE a ISO.','Historické ASHRAE2017, ISO13790 a Validace2014 se nespouštějí.'),
        'DEK-manual8.0.5':('Manuál ENERGETIKA 8.0.5','Omezená kontrola nezměněné aritmetiky deklarovaného příkonu a doby chodu.','Manuál z března2025 není potvrzením nových českých tabulek ani úplného PENB.'),
        'DEK-annex7':('Veřejný sešit přílohy7, verze1.0','15 porovnání původních uložených výstupů pro novelu222/2024.','Pouze roční bilance; nalezena mezera vzorce při nenulové H15.'),
        'DEK-areas-import':('Pomůcka importu ploch, verze1.2','Zachování aktuálního podkladu pro přenos geometrie.','Není výsledkovým etalonem; makra se nespouštěla.'),
        'KCAD-current-program':('Oficiální stránka Energie2026','Potvrzení deklarované metodiky a aktualizace na ČSN730540-2:2025.','Prohlášení výrobce nenahrazuje naše numerické ověření.'),
        'Energie2026-manual':('Manuál Energie2026, do verze2026.3','Přezkum současných pravidel zadání sklonu, výkonových limitů a provozu pomocných zařízení.','Úplný shodný číselný etalon domu není v manuálu doložen.'),
        'EnergieBasic2-manual':('Manuál Energie BASIC2','Rozlišení současné měsíční větve a použitelného typu úlohy.','Měsíční větev se nesmí zaměnit za hodinovou, zejména u FVE a chlazení.'),
        'Energie2026.11-public-demo':('Veřejný balíček Energie2026.11','Bez spuštění instalátoru vyčteno32 souborů dvou demo domů; opakovaná extrakce má stejné otisky.','Hodinové CSV jsou vstupní profily, binární výsledkové mezipaměti zatím nemají doložené mapování a aktuální přepočet.'),
    }
    for source in review['sources']:
        label,use,limit=descriptions[source['id']]
        body.append('<tr><td><a href="'+e(source['url'])+'">'+e(label)+'</a></td><td>'+e(use)+'</td><td>'+e(limit)+'</td></tr>')
    body.extend(['</table><h2>Historické nebo nevhodné příklady vyřazené z této kontroly</h2><ul>'])
    for item in review['excluded']:body.append('<li>'+e(item['reason'])+'</li>')
    body.extend(['</ul><p class="small">ČSN EN ISO52016-1:2019 přebírá ISO52016-1:2017; starší rok dosud platné normy není důvodem k vyřazení. Opr.1 z2023 je evidovaná, její přesný obsah nebyl v této iteraci nově ověřen.</p>',
        '<h2>Co zatím není ověřeno a jak to doplnit</h2>'])
    for item in vendor['limitations']:
        body.append('<section><p><b>Důvod:</b> '+e(item['reason'])+'</p><p><b>Řešení:</b> '+e(item['proposed_resolution'])+'</p></section>')
    body.extend(['<h2>Stav původní validace po změnách</h2><p>180 ze183 současných dílčích kontrol se shoduje, tři neshody zůstávají; všech šest hodinových případů se vypočítalo, ale žádný není normově přijatý a315 ze340 porovnání zůstává mimo přesnost tisku, která sama není přejímací tolerancí.</p>',
        '<p>Původní vstupy, cíle i číselné výsledky šesti hodinových případů zůstaly stejné;9 projektových dokumentů a3657 dřívějších podkladů bylo zachováno beze změny.</p>',
        '<p><a href="final-reference/report.html">Úplný přepočtený protokol</a> · <a href="vendor-report.json">Číselná kontrola a zdroje</a> · <a href="verification.json">Strojově čitelný souhrn</a> · <a href="regression-final.txt">77 regresních testů</a></p>',
        '<p><b>Nyní není potřeba další součinnost.</b> Po aktivaci licence má největší hodnotu export stejného aktuálního vzorového projektu s detailními vstupy a výsledky, skutečnými hodinovými výsledky, klimatem a přesnými volbami programu.</p></body></html>'])
    (OUT/'verification.html').write_text(''.join(body))
    print(json.dumps({k:v for k,v in result.items() if k in ['sources_reviewed','regression_passed','published_vendor_comparison','can_issue','complete_vendor_building_comparisons']},ensure_ascii=False))


if __name__=='__main__':report()
