"""Report the current evidence without converting software passes to acceptance."""
import hashlib,html,json,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-iso-root-cause-2026-10-22'

def read(name):return json.loads((OUT/name).read_text())
def escape(v):return html.escape(str(v),quote=True)

def main():
    suite=read('six-current-tests.json');regression=read('regression-summary.json')
    mcp=read('frozen-integration/artifacts/mcp-interior-gains/summary.json')
    replay=read('standalone-integration-replay.json');gains=read('interior-control/summary.json')
    three_way=read('three-way-gains-comparison.json')
    deployment=read('deployment-integration.json')
    native=read('deksoft-gains/actual-comparison.json')
    ref=read('deksoft-gains/reference-I-hourly-comparison.json')
    energie=read('energie-gains/comparison.json') if (OUT/'energie-gains/comparison.json').exists() else None
    ledger=suite['discrepancy_ledger'];commented=sum(x['known_source_defect'] is not None for x in ledger)
    problems=[
        ('Šest normových případů',f"Přetrvává {len(ledger)} rozdílů proti vytištěným hodnotám, z toho {commented} má související autorskou připomínku a {len(ledger)-commented} nikoliv; připomínka sama příčinu nedokazuje.",
         'Nezávisle uzavřít přepis zadání a zbylé příčiny, získat doloženou interpretaci rozporů současného vydání a porovnat jednotlivé uzly a toky bez úprav původních očekávání.'),
        ('Současný příklad EPB ≠ předepsaný test','Audit prokázal rozdíly v kapacitách, odporech, podlahové síti, slunečních datech a u 940 také v 396 hodinách rozvrhu včetně zahřívacího období.',
         'Před porovnáním výsledků použít novou kontrolu fyzické shody vstupů a rozdílná zadání vykazovat odděleně.'),
        ('Česká referenční konvence','Hodinové výsledky odpovídají DEKSOFTu s rozložením I a Energii s rozložením D, ale jednotný český převod C_R na hodinový model není potvrzen.',
         'Doložit přípustnou českou konvenci včetně kapacity vnitřního prostředí a obálky, poté ji ověřit na shodných vstupech v obou programech; do té doby zachovat obě varianty.'),
        ('Pomocná elektřina reference','Po odstranění rozdílného zadání čerpadla se hodnocená budova shoduje na 93,64 kWh podle tisku DEKSOFTu, zatímco reference s přímým příkonem má v DEKSOFTu 42,54 kWh proti našim 42,499728 kWh při zákonném činiteli 0,54.',
         'Zachovat zákonný činitel 0,54 a doložit přesný nativní referenční postup; číselná slučitelnost s převodem 1/1,85 sama neopravňuje nahradit právní hodnotu.'),
        ('Konec hodinového CSV Energie','V nové skutečné i referenční řadě se poslední palivová a celková spotřeba rovná první hodině při jiné potřebě tepla, což proti deklarovaným účinnostem vytváří zbytkový rozdíl 20,081 Wh a 7,666 Wh.',
         'Oddělit tento doložený nesoulad exportu od tepelného výpočtu a ověřit jej v podrobném nativním protokolu, aniž by se poslední hodina našeho výpočtu přepisovala podle vendora.'),
        ('Úplná bilance části E','Nový dodatečný roční běh ověřuje vnitřní a okenní zisky, ale úplná bilance neprůsvitných solárních toků, oblohy a chlazení ještě není přijatá.',
         'Rozšířit oddělené přepočty a alokaci na všechny požadované složky, doložit práci s akumulací a znaménky a ověřit úplný protokol proti nezávislému případu.'),
        ('Zbývající soustavy','Cyklický provoz TČ, společná TV, všechny akumulace, úprava vlhkosti a normová výroba a alokace FVE ještě nemají úplný ověřený průchod.',
         'Doplnit jednotlivé finální metody, jejich české volby a samostatné nezávislé testy; podporovaná dílčí větev nesmí zastupovat jinou technologii konstantní účinností.'),
        ('Konečný dokument a ENEX','Současným výstupem je označený pracovní podklad a místní předávací manifest, protože úplnost grafické části a autorizovaný import ENEX nejsou ověřené.',
         'Po uzavření metod doplnit a zkontrolovat všechny závazné části a ověřit aktuální XML rozhraní v testovacím importu energetického specialisty.'),
    ]
    summary=dict(version='iso-root-cause-review-2026-10-22',implementation_sha256=mcp['implementation_sha256'],
        software=regression,mcp=mcp,replay=replay,current_normative_tests=suite['summary'],
        independent_equation_checks=suite['independent_equation_checks'],
        comparison_count_is_not_independent_bug_count=True,normative_cases_accepted=0,
        current_example_input_audit=suite['current_example_input_audit'],
        discrepancy_ledger=ledger,gain_counterfactual=gains,
        deksoft_actual=native,deksoft_reference_I=ref,energie_gain_control=energie,
        three_way_gain_control=three_way,live_deployment=deployment,
        latest_pdf_review=read('pdf-integration-comparison.json'),
        ui_observation=read('ui-smoke/observed.json'),
        regression_scope='690 current software tests on frozen-2; all numerical PENB modules unchanged in frozen-integration, whose full installed-MCP and standalone replay passed separately',
        problems=[dict(component=a,reason=b,resolution=c) for a,b,c in problems],
        expected_outputs_modified=False,arbitrary_acceptance_tolerance_introduced=False,
        complete_penb_accepted=False,full_czech_penb_validated=False,can_issue=False)
    (OUT/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    def table(head,rows):
        return '<table><thead><tr>'+''.join('<th>'+escape(x)+'</th>' for x in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>'
    cases=[]
    for c in suite['cases']:
        d=c['discrepancy_diagnosis'];cases.append([c['id'],len(c['comparisons']),sum(not v['within_printed_precision'] for v in c['comparisons']),d['failed_with_source_comment'],d['failed_without_source_comment'],'NEPŘIJATO'])
    differences=[]
    for c in suite['current_example_input_audit']['cases']:
        for row in c['scalar_and_surface_differences']:differences.append([c['case'],row['path'],row['reference'],row['candidate']])
        for row in c['hourly_input_differences']:differences.append([c['case'],row['field'],str(row['different_hours'])+' různých hodin','max. rozdíl '+str(row['maximum_absolute_difference'])])
    rows=[]
    for x in ledger:
        cause=x['known_source_defect'] or 'Příčina dosud neprokázána.'
        rows.append([x['case'],x['metric'],f"{x['calculated']:.8g}",x['published'],f"{x['absolute_deviation']:.8g}",cause,'OTEVŘENO'])
    evidence=[['Regresní softwarové testy',regression['tests'],'0 chyb, 0 přeskočených; není normová přejímka'],
        ['MCP → API → 4 roční varianty → PDF',mcp['passed'],'Skutečně nainstalovaný plugin '+mcp['plugin_version']],
        ['Opakovaný běh ze samostatného balíčku',replay['status'],'4 varianty × 8760 hodin'],
        ['Nezávisle sestavené řešení rovnic',suite['independent_equation_checks']['hours_compared'],'Společný přepis vstupu; neověřuje jeho normovou interpretaci'],
        ['Normové případy přijaté','0 / 6',str(len(ledger))+' z 340 hodnot mimo přesnost tisku; norma zde neudává číselnou přejímací toleranci']]
    comparisons=[['Hodnocená syntetická / DEKSOFT',f"{native['annual_ours_heating_kwh']:.8f}",f"{native['annual_dek_heating_kwh']:.8f}",f"{native['maximum_hourly_power_difference_w']:.3g} W"],
        ['Reference I / DEKSOFT',f"{ref['annual_own_heating_kwh']:.8f}",f"{ref['annual_dek_heating_kwh']:.8f}",f"{ref['maximum_hourly_power_difference_w']:.3g} W"]]
    if energie:
        for c in energie['cases']:comparisons.append([c['case']+' / Energie',f"{c['own_heating_kwh']:.8f}",f"{c['native_heating_kwh']:.8f}",f"{c['maximum_hourly_power_difference_w']:.6g} W"])
    systems_rows=[]
    for c in energie['cases']:
        for key,label in [('delivered_kwh','Dodaná energie'),('nonrenewable_primary_kwh','Primární energie před redukcí reference'),('dhw_kwh','Příprava TV'),('grid_regulated_kwh','Pomocná elektřina')]:
            row=c['energy_metrics'][key]
            systems_rows.append([c['case'],label,f"{row['own_annual_sum']:.6f}",f"{row['native_annual_sum']:.6f}",f"{row['annual_sum_difference']:.6f}"])
    body='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB · příčiny rozdílů a nové ověření</title><style>
body{font:16px/1.55 system-ui,sans-serif;max-width:1280px;margin:32px auto;padding:0 24px;color:#18332f;background:#f5f7f5}h1{font-size:32px}h2{margin-top:36px}table{border-collapse:collapse;width:100%;background:white;margin:16px 0;font-size:14px}td,th{border:1px solid #d7dfd9;padding:10px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e1eae3}a{color:#086c67}section{margin:22px 0}.open{background:#fff2d8;border-left:6px solid #d09529;padding:18px}details{background:white;padding:16px;margin:16px 0}summary{font-weight:650;cursor:pointer}input{font:inherit;padding:10px;width:95%;margin:12px 0}.scroll{overflow:auto}small{color:#4b605a}img{max-width:100%;height:auto;border:1px solid #d7dfd9}</style>
<h1>PENB: příčiny rozdílů a nové ověření</h1><p>Ověřované vydání 22. 10. 2026 · výhradně současné přejímací podklady.</p>
<div class="open"><b>Kompletní normové PENB dosud není ověřeno.</b> Zůstává 315 rozdílů proti vytištěným výsledkům šesti ISO případů; úspěšné softwarové testy ani shoda jednoho kontrolního domu nenahrazují jejich přijetí.</div>
'''
    body+='<h2>Co prošlo a co zůstává otevřené</h2>'+table(['Kontrola','Výsledek','Rozsah'],evidence)
    body+='<p>690 softwarových testů se vztahuje ke zmrazené předchozí kopii; číselné moduly PENB zůstaly stejné a poslední sestavení navíc prošlo celým instalovaným MCP i samostatnou reprodukcí. Čtyři další kontroly odmítají neúplný nebo odlišně zadaný nativní export; dalších 21 testů nově ověřilo společnou změnu evidence stávajícího a navrženého stavu a obsah všech 12 hodinových exportů čtyř variant zůstal beze změny.</p>'
    body+='<h2>Nové nezávislé srovnání s 200 W zisků</h2><p>Samostatná syntetická budova 80 m²/216 m³, nulové průtoky a solární zisky, 20 °C, 200 W citelných zisků se 40 % konvekce, 1 l/h TV 60/10 °C a stejný plynový zdroj; původní případy zůstaly zachované.</p>'+table(['Případ','RE:BUILD: teplo kWh/rok','Nezávislý program: teplo kWh/rok','Největší hodinový rozdíl'],comparisons)
    body+=f"<p>Další skutečný roční přepočet bez vnitřních a okenních zisků vrátil {gains['no_gain_heating_kwh']:.5f} kWh; rozdíl {gains['effective_gains_kwh']:.5f} kWh odpovídá tištěné bilanci DEKSOFT 1,57 MWh. Denní přisouzení zisků je přibližné a tato větev neuzavírá celou zákonnou část E.</p>"
    body+='<h2>Celoroční soustavy proti novému běhu Energie</h2>'+table(['Varianta','Veličina','RE:BUILD kWh','Energie kWh','RE:BUILD − Energie kWh'],systems_rows)
    body+='<p>Hodinová primární energie reference je zde vykázána před českým snížením pro klasifikaci; tyto dvě úrovně se nesmějí zaměnit. Původní neúspěšný pokus zůstává archivovaný, nový běh G26 se dokončil za 5 minut 16 sekund a vytvořil skutečné hodinové řady, nepodepsané PDF i XML ENEX.</p>'
    body+='<p>V samostatné kopii DEKSOFT1007106 bylo čerpadlo sjednoceno na přímých 13,6 W s jednootáčkovým pohonem; skutečná pomocná spotřeba poté činí 93,64 kWh podle tisku místo předchozích 93,73 kWh. Původní zadání 25,185185 W s proměnnými otáčkami zůstává zachované; nejde o opravu fyziky násobitelem podle očekávaného výsledku. Referenční činitel 0,54 je předepsaný <a href="https://www.e-sbirka.cz/sb/2020/264">vyhláškou 264/2020 Sb., příloha 1, tabulka 1</a>.</p>'
    body+='<figure><img src="deksoft-gains/direct-pump-proof.jpg" alt="Nový kontrolní výpočet DEKSOFT 1007106"><figcaption>Nově uložený a přepočtený kontrolní případ s přímým příkonem čerpadla; nejde o vystavený PENB.</figcaption></figure>'
    body+='<p><a href="frozen-integration/artifacts/mcp-interior-gains/report.pdf">Pracovní PDF RE:BUILD · 17 stran</a> · <a href="energie-gains/G26_PENB_vyhl264.PDF">Nativní srovnávací PDF Energie · neúplné, bez části H a podpisu</a>.</p>'
    body+='<h2>315 rozdílů: rozpad po případech</h2>'+table(['Případ','Porovnání','Rozdíly','S autorskou připomínkou','Bez připomínky','Stav'],cases)
    body+=f'<p>{commented} rozdílů má související neformální autorskou připomínku a {len(ledger)-commented} ji nemá; žádný se tím automaticky nemaže ani nepovažuje za opravený.</p>'
    body+='<details><summary>Proč nelze převzít současné příklady EPB jako totožné normové očekávání</summary><p>Kontrola čte jen vstupy a původní očekávání nemění; počty odlišných hodin zahrnují i rozdíly numerického zápisu, jejich skutečnou velikost ukazuje poslední sloupec.</p>'+table(['Případ','Operand','Předepsaný vstup','PříkladEPB 3.00/2026'],differences)+'</details>'
    body+='<h2>Každý otevřený bod a cesta k vyřešení</h2>'+table(['Bod','Proč není uzavřený','Jak jej vyřešit'],problems)
    body+='<details><summary>Všech 315 jednotlivých rozdílů</summary><input id="filter" aria-label="Filtr rozdílů" placeholder="Hledat případ, metriku nebo důvod"><div id="ledger" class="scroll">'+table(['Případ','Metrika','Výpočet','Publikováno','Rozdíl','Zdrojová poznámka; nejde o důkaz příčiny','Stav'],rows)+'</div></details>'
    body+='<h2>Podklady a omezení</h2><p><a href="https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf">Autorské připomínky EPB</a> · <a href="https://deksoft.eu/technicke-forum/technicka-knihovna/story-204">DEKSOFT: vykazování využitelných zisků</a> · <a href="https://www.edsl.net/compliance-with-bs-en-iso-52016-1/">Nezávislý současný report EDSL</a> · <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210">Aktuální norma: katalog ČAS</a>.</p><p>EDSL používá některé odlišné fyzikální volby, proto jeho výsledky ani rozpětí ASHRAE nepřebíráme jako toleranci pro ISO. Historické návrhy uzlových rozložení jsou pouze oddělené příčinné diagnostiky a nezapočítávají se do současné přejímky. Znovu prověřený sešit EPB pro TČ z roku 2022 se vztahuje k návrhu prEN, proto jej nepoužíváme jako etalon současné normy; české vydání 509871 již obsahuje korigendum AC:2017 opravující tabulku D.3, které spor rovnice 28 neuzavírá (<a href="https://epb.center/document/demo-en-15316-4-2/">popis sešitu EPB</a>, <a href="https://csnonlinefirmy.agentura-cas.cz/html_nahledy/06/509871/509871_nahled.htm">oficiální náhled českého vydání</a>).</p>'
    body+='<p>Všechny původní vstupy a očekávání zůstaly zachované; žádná tolerance nebyla rozšířena kvůli výsledku. Obě referenční varianty D/I zůstávají označené a úplná česká normová shoda ani oprávnění k vydání nejsou potvrzené.</p><p>Ověřená pracovní implementace je nasazená v lokálním MVP; při nasazení nebyl změněn žádný dokument projektu. K dalším opravám jádra nyní nepotřebujeme nové údaje o vašem domě; budoucí kontrola skutečného importu ENEX bude vyžadovat autorizované testovací prostředí specialisty.</p><p><a href="verification.json">Úplný strojově čitelný protokol</a></p><small>Implementace: '+escape(mcp['implementation_sha256'])+'</small><script>document.querySelector("#filter").addEventListener("input",e=>{let q=e.target.value.toLowerCase();document.querySelectorAll("#ledger tbody tr").forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(q));});</script></html>'
    (OUT/'verification.html').write_text(body)
    web=ROOT/'web/verification';assets=web/'penb-iso-root-cause-2026-10-22';assets.mkdir(exist_ok=True)
    shutil.copy2(OUT/'verification.json',assets/'verification.json');shutil.copy2(OUT/'deksoft-gains/direct-pump-proof.jpg',assets/'proof.jpg')
    shutil.copy2(OUT/'frozen-integration/artifacts/mcp-interior-gains/report.pdf',assets/'working-penb.pdf')
    shutil.copy2(OUT/'energie-gains/G26_PENB_vyhl264.PDF',assets/'energie-comparison.pdf')
    web_body=body.replace('src="deksoft-gains/direct-pump-proof.jpg"','src="penb-iso-root-cause-2026-10-22/proof.jpg"').replace('href="verification.json"','href="penb-iso-root-cause-2026-10-22/verification.json"')
    web_body=web_body.replace('href="frozen-integration/artifacts/mcp-interior-gains/report.pdf"','href="penb-iso-root-cause-2026-10-22/working-penb.pdf"').replace('href="energie-gains/G26_PENB_vyhl264.PDF"','href="penb-iso-root-cause-2026-10-22/energie-comparison.pdf"')
    (web/'penb-iso-root-cause-2026-10-22.html').write_text(web_body)
    print(json.dumps(dict(report=str(OUT/'verification.html'),normative_discrepancies=len(ledger),complete_penb_accepted=False)))

if __name__=='__main__':main()
