"""Record current Energie documentation checks separately from full acceptance."""
import hashlib
import html
import json
import re
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_kcad_validation,penb_current_validation
OUT=ROOT/'artifacts/penb-kcad-validation-2026-10-21'
BASE=ROOT/'validation/penb/kcad-current-2026-10-21'


def read(path):return json.loads(path.read_text())


def report():
    e=lambda x:html.escape(str(x))
    kcad=penb_kcad_validation.run()
    reference_path=OUT/'current-reference/report.json'
    reference=read(reference_path)
    previous=read(ROOT/'artifacts/penb-vendor-validation-2026-10-21/final-reference/report.json')
    for key in ['summary','hourly_verification_suite','analytical_hourly_checks']:
        assert reference[key]==previous[key],key
    reference['kcad_evidence']=kcad
    reference_path.write_text(json.dumps(reference,ensure_ascii=False,indent=2)+'\n')
    (reference_path.parent/'report.html').write_text(penb_current_validation.report_html(reference))
    log=(OUT/'regression-verified.txt').read_text()
    matched=re.search(r'(\d+) passed.*?in ([\d.]+)s',log)
    assert matched and not re.search(r'\d+ failed',log),'Final regression must pass'
    before=read(OUT/'preservation-before.json')
    for name,digest in before['files'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
    import sqlite3
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as conn:
        docs={i:hashlib.sha256(d.encode()).hexdigest() for i,d in conn.execute('select id,document from projects')}
    assert docs==before['project_documents']
    preservation=dict(protected_files_unchanged=len(before['files']),project_documents_unchanged=len(docs))
    (OUT/'preservation-after.json').write_text(json.dumps(preservation,indent=2)+'\n')
    impact=read(OUT/'thermal-impact/comparison.json')
    summary=dict(assessed_on='2026-10-21',sources_reviewed=len(kcad['sources']),
        documented_parameters=kcad['summary'],regression_passed=int(matched[1]),regression_seconds=float(matched[2]),
        independent_vendor_annual_output_cases=0,proprietary_engine_executed=False,
        normative_summary_unchanged=True,hourly_six_original_cases_unchanged=True,
        original_normative_summary=reference['summary'],hourly_summary=reference['hourly_verification_suite']['summary'],
        synthetic_hvac_fraction_impact=impact,limitations=kcad['limitations'],preservation=preservation,
        complete_czech_penb_validated=False,can_issue=False,lt_actual_version_not_yet_checked=True)
    (OUT/'kcad-report.json').write_text(json.dumps(kcad,ensure_ascii=False,indent=2)+'\n')
    (OUT/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    body=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD – Energie 2026: opravy a ověření</title><style>body{max-width:1050px;margin:32px auto;padding:0 24px 60px;font:16px/1.55 system-ui;color:#203e39}h1{line-height:1.2}h2{margin-top:36px}table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;vertical-align:top;border:1px solid #cbd9d1;padding:9px;overflow-wrap:anywhere}section,.note{border:1px solid #cbd9d1;padding:16px;margin:18px 0}.note{background:#fff3da}a{color:#206252}.small{font-size:13px}</style><h1>Energie 2026: opravy podle aktuálních podkladů</h1>',
        '<p>Kontrola k 21. 10. 2026; devět aktuálních zdrojů výrobce, vybrané současné metody z 1018 položek nápovědy a 71stránkové příručky, pozdější změny ověřené v oznámeních výrobce.</p>',
        '<p class="note"><b>Úplný český PENB zůstává neověřený.</b> Soukromý výpočetní program nebyl spuštěný a nezávislé roční výsledky Energie dosud nemáme; shoda metodických parametrů není porovnáním celého domu.</p>',
        '<h2>Co bylo opravené</h2><ul><li>Výchozí konvektivní podíl vytápění a chlazení byl v sestavovací cestě 0,5 a 0,7; nyní je 0,4 a 0,4 podle doloženého B.11 a výslovná odchylka vyžaduje vlastní podklad.</li>',
        '<li>Skutečné U celého okna lze zadat pro skutečný sklon nebo odvodit z výslovně označené svislé deklarace dvojskla/trojskla; korekce se neaplikuje dvakrát a kontroluje se sklon každé zdrojové plochy.</li>',
        '<li>Předehřev z FVE může nabíjet trvale nebo pouze při užitečném odběru vody do 24 hodin; tepelné ztráty zásobníku se nezaměňují za odběr vody.</li>',
        '<li>Náhled, pracovní PDF a reprodukční balíček evidují použité podíly a původ korekce okna; nové vstupy jsou dostupné i přes stávající schéma pluginu.</li></ul>',
        '<h2>Skutečně ověřené parametry</h2><table><tr><th>Parametr</th><th>Náš výsledek</th><th>Podklad výrobce</th><th>Zdroj</th></tr>']
    for c in kcad['checks']:
        body.append('<tr><td>'+e(c['metric'])+'</td><td>'+e(c['calculated'])+'</td><td>'+e(c['expected'])+'</td><td>'+e(c['source_locator'])+'</td></tr>')
    body.extend(['</table><p>Osm shod: šest zveřejněných korekčních bodů U a dva výchozí podíly; nejsou to roční číselné výsledky programu ani přejímací normové etalony.</p>',
        '<p>Samostatná kontrola provozu dává nulový předehřev při 96 hodinách bez odběru; testy kontrolují také hranici 24 hodin, přechod roku, bilanci akumulace a odlišení skutečného odběru od ztrát zásobníku.</p>',
        '<h2>Vliv opravy podílů na vlastní kontrolní model</h2><p>Ve stejném syntetickém třízónovém modelu činila potřeba vytápění před opravou '+e(f"{impact['cases']['legacy-coefficients']['heating_need_kwh']:.2f}")+' kWh/rok a po opravě '+e(f"{impact['cases']['documented-defaults']['heating_need_kwh']:.2f}")+' kWh/rok: rozdíl '+e(f"{impact['heating_change_kwh']:.2f}")+' kWh, tedy '+e(f"{impact['heating_change_percent']:.3f}")+' %.</p>',
        '<p>Jde o izolovanou citlivost našeho enginu, nikoli o dům ve Vranově nebo shodu s ročním výsledkem Energie; ostatní fyzické vstupy byly shodné a rozdílné otisky původu příček jsou zaznamenané.</p>',
        '<h2>Testy a původní normová validace</h2><p>Prošlo '+e(summary['regression_passed'])+' regresních testů včetně průchodu přes API, roční výpočet, PDF a nezávislé zopakování ve zmrazeném enginu.</p>',
        '<p>Původní souhrn zůstává 180/183 dílčích kontrol se třemi neshodami; šest hodinových zkoušek je vypočtených, žádná není přijatá a 315/340 porovnání je mimo přesnost tisku, která není normovou tolerancí.</p>',
        '<p>Vstupy, očekávané cíle, číselné výsledky šesti hodinových případů i analytické kontroly zůstaly stejné; '+e(preservation['project_documents_unchanged'])+' projektových dokumentů a '+e(preservation['protected_files_unchanged'])+' původních podkladů se nezměnilo.</p>',
        '<h2>Aktuální zdroje a použitelnost</h2><table><tr><th>Zdroj</th><th>Použitý rozsah</th></tr>'])
    for s in kcad['sources']:
        body.append('<tr><td><a href="'+e(s['url'])+'">'+e(s['id'])+'</a></td><td>'+e(s['scope'])+'</td></tr>')
    body.extend(['</table><p>Rok instalačního balíčku sám nezaručuje aktuálnost každé položky: 33 položek odkazujících na ISO 13790 bylo vyřazeno; historické výsledkové sady se nespouštějí.</p>',
        '<p>Oprava Energie 2026.11 se týká tisku tabulky E; není důvod podle ní přizpůsobovat náš tepelný řešič.</p>',
        '<h2>Co ještě nelze potvrdit a jak to vyřešit</h2>'])
    for item in kcad['limitations']:
        body.append('<section><p><b>Důvod:</b> '+e(item['reason'])+'</p><p><b>Řešení:</b> '+e(item['proposed_resolution'])+'</p></section>')
    body.extend(['<h2>Co potřebujeme od uživatele</h2><p>Pro kontrolní běh dokončit oficiální registraci aktuální Energie 2026 LT; pokud stažená aplikace skutečně bude 2023 LT, nepoužijeme ji jako etalon současného celého PENB.</p>',
        '<p>Web nabízí 2026 LT, ale formulář stále nese nadpis 2023 LT, proto je rozhodující skutečná verze aplikace; LT má limit jedné zóny, 500 m² a 1500 m³ a neověří vícezónové vazby.</p>',
        '<p><a href="current-reference/report.html">Úplný aktuální protokol</a> · <a href="kcad-report.json">Kontroly a zdroje Energie</a> · <a href="verification.json">Strojový souhrn</a> · <a href="regression-verified.txt">Regresní testy</a> · <a href="thermal-impact/comparison.json">Izolovaný vliv opravy</a></p></html>'])
    (OUT/'verification.html').write_text(''.join(body))
    print(json.dumps({k:summary[k] for k in ['sources_reviewed','regression_passed','independent_vendor_annual_output_cases','can_issue','preservation']},ensure_ascii=False))


if __name__=='__main__':report()
