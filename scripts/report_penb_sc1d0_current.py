"""Publish a compact local evidence report without changing any calculation."""
import argparse
import gzip
import hashlib
import html
import json
from pathlib import Path
import shutil


def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def fmt(x):return f'{x:,.3f}'.replace(',',' ').replace('.',',')


def run(base,out,own_pdf=None,own_result=None):
    out.mkdir(parents=True,exist_ok=True)
    cmp=read(base/'root-comparison/three-way005/comparison.json')
    iso=json.loads(gzip.decompress((base/'root-current/six-current-native.json.gz').read_bytes()))
    diag=read(base/'root-comparison/air-substitution002/receipt.json')
    air=read(base/'root-comparison/native-air-equation004.json')
    a=cmp['actual_and_two_reference_roles']['actual']
    ref=cmp['actual_and_two_reference_roles']['reference']
    tab=''
    for label,key in [('Potřeba tepla na vytápění','need'),('Plyn – vytápění','H_fuel'),
                      ('Plyn – TV','TV_fuel'),('Elektřina – osvětlení','lighting')]:
        tab+='<tr><td>'+label+'</td>'+''.join('<td>'+fmt(a[p][key])+'</td>' for p in ['rebuild','deksoft','energie_LT'])+'</tr>'
    iso_rows=''
    for c in iso['cases']:
        failed=sum(not x['within_printed_precision'] for x in c['comparisons'])
        iso_rows+=f'<tr><td>{c["id"]}</td><td>{c["hours_calculated"]}</td><td>{failed} / {len(c["comparisons"])}</td><td>neuzavřeno</td></tr>'
    max_q=max(d['metrics']['power_w']['max_abs'] for d in diag['roles'].values())
    max_t=max(d['metrics'][k]['max_abs'] for d in diag['roles'].values() for k in ['air_temperature_c','radiant_temperature_c','operative_temperature_c'])
    if own_result:
        current=read(own_result)
    else:
        current=read(Path(next(k for k in cmp['sources'] if k.endswith('/result.json'))))
    document_status=current.get('document_status','unknown')
    pdf_link='<p>Nový vlastní dokument: čeká na dokončení dokumentové kontroly.</p>'
    if own_pdf:
        shutil.copyfile(own_pdf,out/'penb.pdf')
        annex=own_pdf.parent/'calculation-annex.pdf'
        if annex.is_file():shutil.copyfile(annex,out/'calculation-annex.pdf')
        pdf_link='<p><a href="penb.pdf">Vlastní nový PENB – pracovní nepodepsaný výstup</a>; stav: <strong>'+html.escape(document_status)+'</strong>.</p>'
    page=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB – nové porovnání a šest ISO zkoušek</title>
<style>body{{font:16px/1.55 system-ui;max-width:1120px;margin:36px auto;padding:0 24px;color:#182b35;background:#f8fafb}}h1{{font-size:30px;line-height:1.2}}h2{{font-size:21px;margin-top:32px}}table{{border-collapse:collapse;width:100%;background:white}}td,th{{padding:10px 14px;border:1px solid #dae1e5;text-align:right}}td:first-child,th:first-child{{text-align:left}}.status{{background:#fff0d6;border-left:5px solid #c78b16;padding:16px}}.ok{{background:#e4f1e9;padding:16px}}a{{color:#005f89}}code{{overflow-wrap:anywhere}}li{{margin:8px 0}}small{{color:#4d626b}}</style>
<h1>Nové E2E porovnání PENB · 30. 10. 2026</h1>
<p class="status"><strong>Úloha není celkově uzavřená.</strong> Nové srovnání objasnilo rozdíl proti DEKSOFTu; 315 odchylek od tištěných ISO tabulek stále není vysvětleno jednotlivě a nevykazuji je jako opravené chyby.</p>
<p>Samostatná syntetická budova 80 m² / 216 m³, jeden plynový zdroj H+TV, osvětlení bez denního světla, přirozené větrání; žádná skutečná nemovitost, FVE ani práce druhého chatu zde nebyly změněny.</p>
<h2>Skutečné nové roční výstupy · kWh/rok</h2><table><tr><th>Veličina</th><th>RE:BUILD – ČSN, 300 m</th><th>DEKSOFT HOD 8.1.4</th><th>Energie 2026 LT</th></tr>{tab}</table>
<p>Reference pro klasifikaci: RE:BUILD {fmt(ref['rebuild']['need'])}, DEKSOFT {fmt(ref['deksoft']['need'])}, Energie LT {fmt(ref['energie_LT']['need'])} kWh potřeby tepla; v tomto zadání jsou vlastní i DEKSOFT klasifikační a požadavková reference číselně stejné, LT poskytuje jedinou referenční řadu.</p>
<p>Původní normový RE:BUILD se liší proti DEKSOFTu o {fmt(a['deksoft']['need']-a['rebuild']['need'])} kWh potřeby tepla ({100*(a['deksoft']['need']-a['rebuild']['need'])/a['deksoft']['need']:.3f} %); stejné jsou třídy dodané energie D, primární energie D, vytápění E, TV B, osvětlení C a obálky D.</p>
<h2>Prokázaná příčina rozdílu proti DEKSOFTu</h2>
<p>Eliminace bezkapacitních uzlů a rekonstrukce vzduchové rovnice z exportovaných teplot a výkonů dává u DEKSOFTu přesně 0,33 Wh/(m³·K); vlastní tabulka 20 ISO 52016 s přepočtem hustoty na 300 m dává 0,32684967474775983.</p>
<p class="ok">Samostatný diagnostický přepočet s jedinou změnou tohoto parametru na 0,33 se ve všech 8 760 hodinách skutečné budovy i obou referencí shoduje s DEKSOFTem: maximální rozdíl výkonu {max_q:.3g} W a teploty {max_t:.3g} K.</p>
<p>Tento kontrolní přepočet není normovým PENB a jeho koeficient nenahrazuje zdrojový údaj hlavního výpočtu; pro rozhodnutí o použitelné národní konvenci má přednost ČSN, samotná shoda s komerčním výsledkem ji nedokazuje.</p>
<h2>Energie LT: export poslední hodiny</h2>
<p>Všech 613 200 vstupních buněk původního a nativního 8 760hodinového profilu souhlasí; sloupce spotřeb 26–41 poslední výstupní hodiny ale opakují hodinu 1, zatímco její tepelné veličiny zůstávají aktuální.</p>
<p>Porovnání zachovává chybný původní konec roku a jeho součty; nadmořská výška pro hustotu a vnitřní inicializace LT nebyly potvrzeny, takže netvrdím úplnou shodu účinných vstupů.</p>
<h2>Šest ISO zkoušek</h2><table><tr><th>Zkouška</th><th>Hodin</th><th>Mimo přesnost tisku</th><th>Individuální příčina</th></tr>{iso_rows}</table>
<p>Nově proběhlo všech 52 560 hodin a samostatné numerické řešení rovnic; přímý přezkum přepisu zkoušky 940 splnil 94/94 kontrol a vyloučení posunu hodin nenalezlo opravu vstupů či algoritmu.</p>
<p>Autor výpočtových podkladů uvádí staré rozdělení kapacit u lehkých případů, chyby sloupců případu 900 a změnu vnitřních zisků v současných tabulkách; tyto informace nejsou formálním corrigendem ani důkazem příčiny každé odchylky 940.</p>
<p>Zkoušky vykazují předepsané výstupy; §7.2 neposkytuje číselnou toleranci PASS/FAIL, proto 315 odchylek neměníme na úspěch zvolením nové tolerance a shodu dvou řešičů neoznačujeme za přijetí celého PENB.</p>
<h2>Nový vlastní dokument</h2>{pdf_link}
<p>Část F má opravený přenos skutečně použitého zdrojově ověřeného návrhového operandu; do izolované testovací kopie byl přibalen ověřovací doklad G, který v hlavním projektu již existoval, a výpočet TV se neměnil.</p>
<p>Pevně navržených 100 mm izolace stěn má vlastní společný přepočet, dosahuje ale třídy primární energie D; návrh nesplňuje deklarovaný cíl A a jeho parametry ani náklady nebyly dodatečně upravovány podle výsledku.</p>
<details><summary>Regresní kontrola opravy reportu</summary><p>Cílený přezkum skutečného uloženého výsledku: 21/21 kontrol včetně odmítnutí cizích a chybějících zdrojů; ve čtyřech širších starších sadách zůstává před i po změně shodně 59 úspěchů a 24 selhání starších dokumentových fixture, takže tato oprava nezpůsobila novou regresi, ale celá sada není zelená.</p><p><a href="report-regressions.json">Přesné srovnání baseline a nového stavu</a>.</p></details>
<h2>Doklady k opakování</h2><ul>
<li><a href="comparison.json">Všechny tři strany: roční a měsíční součty, RMS, maxima, koncová hodina a ukazatele</a>.</li>
<li><a href="iso-six.json.gz">Nový nezměněný výstup šesti ISO případů</a> a <a href="iso940-input-review.json">94 kontrol přepisu 940 z aktuálního znění</a>.</li>
<li><a href="air-equation.json">Vzduchová rovnice, pozitivní kontrola a nepřijatý odhad pro LT</a> a <a href="air-substitution.json">Oddělený třírolový diagnostický přepočet</a>.</li>
<li><a href="deksoft-protocol.pdf">Nový nativní protokol DEKSOFT, výpočet 1009603</a> a <a href="deksoft-card.pdf">grafická část</a>.</li>
<li><a href="energie-lt-penb.pdf">Nový nativní PENB Energie LT</a>; unsigned, nevyplněná doporučení H zůstávají přiznaná.</li>
<li><a href="calculation-annex.pdf">Vlastní výpočtová příloha</a>; výstup nemá podpis specialisty a nevydává se za registrovaný průkaz.</li>
<li><a href="receipt.json">Hashe výsledků a původů</a>; původní pracovní data a neúspěšné kroky zůstaly zachovány.</li></ul>
<p><small>Zdroje výkladu ISO: <a href="https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf">komentáře EPB Center</a>, <a href="https://epb.center/wp-content/uploads/2025/06/Application-Guide-XLS-52016-1_v.3.00_2026-02-16.pdf">příručka tabulek verze 3.00</a>; primární normové odečty vycházejí z uživatelem dodaného fotografického znění ČSN508210.</small></p></html>'''
    (out/'index.html').write_text(page)
    items={'comparison.json':base/'root-comparison/three-way005/comparison.json',
        'iso-six.json.gz':base/'root-current/six-current-native.json.gz',
        'iso940-input-review.json':base/'peer-reference/input940-review007.json',
        'air-equation.json':base/'root-comparison/native-air-equation004.json',
        'air-substitution.json':base/'root-comparison/air-substitution002/receipt.json',
        'deksoft-protocol.pdf':base/'root-dek/penb-protocol.pdf',
        'deksoft-card.pdf':base/'root-dek/penb-card.pdf'}
    items['energie-lt-penb.pdf']=base/'peer-energie/native-report037/Demo LT 2026_PENB_vyhl264.pdf'
    items['report-regressions.json']=base/'root-report-fix006/regression-comparison.json'
    for name,p in items.items():shutil.copyfile(p,out/name)
    receipt=dict(fully_completed=False,ISO_target_discrepancies_remaining=315,
                 latest_own_document_status=document_status,
                 files={p.name:sha(p) for p in out.iterdir() if p.is_file() and p.name!='receipt.json'},
                 thermal_kernel_sources_modified=False,reporting_sources_modified=True)
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--own-pdf',type=Path);p.add_argument('--own-result',type=Path)
    a=p.parse_args();run(a.base,a.output,a.own_pdf,a.own_result)
