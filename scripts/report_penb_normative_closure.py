"""Publish an honest verification snapshot; software checks do not certify PENB."""
from pathlib import Path
import json,html,shutil,datetime
ROOT=Path(__file__).resolve().parents[1]
P=ROOT/'artifacts/penb-normative-closure-2026-10-22'
W=ROOT/'web/verification'
def read(name):return json.loads((P/name).read_text())
def esc(v):return html.escape(str(v))
def num(v,n=3):return f'{v:,.{n}f}'.replace(',',' ').replace('.',',')
def main():
    W.mkdir(exist_ok=True,parents=True)
    iso=read('frozen-release/artifacts/iso-six-current-final.json');reg=read('regression-final-summary.json');cmp=read('final-native-comparison.json');dhw=read('dhw-native/comparison.json');mcp=read('frozen-release-final/artifacts/mcp-full-run/summary.json')
    # The first native run and its rejected inputs remain immutable evidence;
    # publish the subsequently completed, harmonized control in this snapshot.
    if (P/'dhw-native/energie-comparison.json').exists():
      ed=read('dhw-native/energie-comparison.json')
      dhw={**dhw,'energie_native_comparison':ed['scope'],
           'comparisons':ed['deksoft_comparisons'],
           'native_directory':'dhw-native/deksoft-nonresidential',
           'own_input_contract':ed['own_input_basis'],
           'own_result_directory':'own-nonresidential-policy'}
    mcp_calls=mcp['actual_mcp_calls'];mcp_checks=mcp['checks'];passed=reg['passed_current_cases'];total=reg['current_eligible_software_cases']
    mcp_dhw=read('frozen-release-final/artifacts/mcp-dhw-full-run/summary.json')
    mcp_calls+=mcp_dhw['actual_mcp_calls'];mcp_checks+=mcp_dhw['checks']
    mcp_nonres=read('frozen-release-final/artifacts/mcp-nonresidential-full-run/summary.json')
    mcp_calls+=mcp_nonres['actual_mcp_calls'];mcp_checks+=mcp_nonres['checks']
    issues=[
      dict(id='iso-six',title='Šest předepsaných hodinových zkoušek',reason='Ve 315 z 340 porovnání zbývá odchylka od tištěných hodnot a autorské připomínky k části tabulek nejsou formální opravou normy.',solution='Zachovat původní cíle a zbývající rozdíly uzavřít opraveným referenčním zadáním nebo nezávislým kontrolním výpočtem současných rovnic.',user_action='Není potřeba další dokumentace konkrétního domu; jde o ověření metody.'),
      dict(id='reference',title='Česká referenční kapacita',reason='Hodnota 165 kJ/(m²·K) sama neurčuje rozložení hmoty obálky a stejné roční potřeby skrývají odlišné hodinové chování DEKSOFTu a Energie.',solution='Ověřit přípustnou českou konvenci samostatně a do té doby zachovat varianty D a I se zdrojově doloženými vstupy.',user_action='Pomůže doložený výklad české národní volby; volba programu sama není normovým dokladem.'),
      dict(id='coupling',title='Více zón a kapacita',reason='Simultánní i iterovaná vazba příček a výslovná vnitřní kapacita jsou implementované, ale jejich úplná česká roční přejímka není uzavřená.',solution='Přepočítat stejné doložené vícezónové zadání s výměnou vzduchu, příčkami a interní hmotou v nezávislém referenčním nástroji.',user_action='Energie LT je jednozónová, proto pro tuto přejímku pomůže vícezónový DEKSOFT nebo jiný nezávislý ověřený případ.'),
      dict(id='systems',title='Zbývající technologie',reason='Úplně ověřené dosud nejsou cyklování a sdílená TV tepelného čerpadla, všechny režimy chlazení a vlhkosti, normová FVE a akumulace.',solution='Doplnit jednotlivé větve podle platných finálních metod a každou převzít na nenulovém nezávislém systémovém případu.',user_action='Pro konkrétní budovu stačí následně doložit data skutečně použitých zařízení; chybějící implementaci nenahrazují další fotografie domu.'),
      dict(id='protocol',title='Úplný výstup průkazu',reason='Pracovní PDF vzniká se sekcemi A–K a prázdným podpisem, ale především využitelné zisky části E, úplnost dalších povinných částí a grafický výstup ještě nejsou přijaté.',solution='Pro část E ověřit doplňkový roční výpočet bez kladných zisků a denní přidělení jejich využití popsané v aktuální dokumentaci DEKSOFTu a povinné tabulky i grafy převzít podle současné vyhlášky.',user_action='Podpis specialisty sám neověřené výpočty ani chybějící obsah neopraví.'),
      dict(id='enex',title='Převzetí do ENEX',reason='Současný výstup obsahuje předávací data, ale jeho přijetí aktuálním ENEX bez zveřejněného ověřeného rozhraní nebylo provedeno.',solution='Ověřit aktuální strukturu a provést autorizovaný testovací import samostatného kontrolního případu.',user_action='Pro tento krok bude potřeba součinnost energetického specialisty s oprávněným přístupem do ENEX.')]
    plan=[
      dict(id=1,task='Zkontrolovat platné zdroje a přepis zadání',status='provedeno',evidence='ČSN 508210, oficiální Opr.1 516447, současné EN15316-4-2 509871 a české typické hodnoty 511032 byly čteny; návrhy a historické reference nejsou současnou přejímkou.'),
      dict(id=2,task='Uzavřít šest hodinových normových zkoušek',status='neuzavřeno',evidence='6 běhů a všechna předepsaná vykazování hotová, dva numerické zápisy souhlasí v 52 560 hodinách, 315/340 porovnání zůstává mimo tištěnou přesnost.'),
      dict(id=3,task='Ověřit správnou referenční konvenci',status='částečně',evidence='Varianta I reprodukuje hodinový tepelný výpočet DEKSOFTu, varianta D je bližší Energii; obecná česká závaznost jedné varianty nebyla doložena.'),
      dict(id=4,task='Prověřit nenulové soustavy ve stejném modelu',status='částečně',evidence='Vytápění a nenulová TV kontrolní budovy jsou porovnány s oběma programy; nenulová TV navíc prošla MCP až do pracovního PDF, ostatní technologie zůstávají neuzavřené.'),
      dict(id=5,task='Projít reálnou geometrii, API/MCP a pracovní PDF',status='provedeno v pracovním rozsahu',evidence=f'46/46 HTTP kontrol a {mcp_checks}/{mcp_checks} kontrol přes {mcp_calls} skutečných MCP volání pluginu {mcp["plugin_version"]}; nový výpočet čtyř případů, samostatná reprodukce a vizuální kontrola všech 16 stran nového PDF; 80/80 testů geometrie a podkladů.'),
      dict(id=6,task='Převzít celý PENB podle platných metod',status='neuzavřeno',evidence='Celková metodická přejímka a vydání průkazu zůstávají blokované; jednotlivé úspěšné testy nejsou osvědčením normové shody.')]
    payload=dict(generated_at=datetime.datetime.now().astimezone().isoformat(),complete_penb_accepted=False,can_issue=False,plan=plan,
      software_tests=reg,http_checks=46,mcp=mcp,mcp_dhw=mcp_dhw,mcp_nonresidential=mcp_nonres,mcp_checks=mcp_checks,mcp_calls=mcp_calls,source_geometry_tests=80,dhw=dhw,
      iso_summary=iso['summary'],issues=issues,native_control_uses_statutory_profile=False,
      engineering_three_kwh_target_is_normative_tolerance=False)
    (P/'plan.json').write_text(json.dumps(dict(steps=plan,complete_penb=False),ensure_ascii=False,indent=2)+'\n')
    (P/'verification.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    shutil.copy2(P/'verification.json',W/'penb-normative-closure-2026-10-22.json')
    shutil.copy2(P/'dhw-native/deksoft-nonresidential/proof.jpg',W/'penb-normative-closure-deksoft-dhw.jpg')
    tables=[]
    for mass in ['D','I']:
      for row in cmp['thermal_comparisons']:
        if row['reference_distribution']==mass:
          tables.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [mass,row['case'],row['vendor'],num(row['own_need_kwh']),num(row['native_need_kwh']),num(row['annual_difference_kwh'],6),num(row['maximum_hourly_difference_wh'],6),row['on_off_disagreements']])+'</tr>')
    water_rows=[]
    for r in dhw['comparisons']:
      water_rows.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [r['case'],'DEKSOFT',num(r['own_dhw_delivered_kwh'],6),num(r['native_dhw_delivered_kwh'],6),f"{r['max_hourly_difference_wh']:.2g}",r['hours']])+'</tr>')
    if (P/'dhw-native/energie-comparison.json').exists():
      ed=read('dhw-native/energie-comparison.json');payload['energie_dhw']=ed
      for r in ed.get('comparisons',[]):
        water_rows.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [r['case'],'Energie LT',num(r['own_dhw_delivered_kwh'],6),num(r['native_dhw_delivered_kwh'],6),num(r['max_hourly_difference_wh'],6),r['hours']])+'</tr>')
      energie_text=esc(ed.get('scope','Samostatný přepočet Energie je uložen.'))
    else:energie_text='Kopie Energie byla automaticky uložena jako DHW26.ehx; první nenulový běh byl odmítnut pro nesprávný exportovaný objem vody a nový běh s přímým zadáním čeká na kontrolu exportu.'
    classblock=''
    if (P/'dhw-native/classification-policy-cause.json').exists():
      cp=read('dhw-native/classification-policy-cause.json');payload['classification_policy_diagnostic']=cp
      rows=''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [label,num(cp[key]['actual'],6),num(cp[key]['reference'],6),cp[key]['energy_class']])+'</tr>' for label,key in [('Obytná','own_residential'),('Jiná než obytná','own_nonresidential')])
      if cp.get('native_residential_control_supported') is False:
        outcome='Energie LT u obytné zóny vynucuje smluvní profil a vlastní profil nepovoluje; porovnání stejných kontrolních vstupů proto bylo dokončeno pro neobytný typ v samostatných kopiích a všechny tři nástroje vracejí třídu E.'
      else:outcome=('Nový přepočet Energie s obytným typem zóny ještě čeká na dokončení.' if cp.get('new_native_residential_recalculation_pending') else 'Po sjednocení obytného typu zóny vrací i Energie třídu '+esc(cp['native_residential_primary_class'])+'.')
      classblock=f'<h2>Příčina rozdílné třídy</h2><p>V původní kopii Energie byla podzóna označená jako jiná než obytná; náš původní kontrolní model a DEKSOFT ji vedly jako obytnou, což mění snížení referenční primární energie.</p><div class="scroll"><table><tr><th>Typ zóny v našem kontrolním přepočtu</th><th>Skutečná primární kWh/(m²·rok)</th><th>Snížená reference kWh/(m²·rok)</th><th>Třída</th></tr>{rows}</table></div><p>Samostatný přepočet se změnou pouze tohoto vstupu ponechal fyzickou spotřebu stejnou a změnil třídu D na E, což odpovídá původní Energii; rozdíl tedy nelze připisovat jen výpočetnímu jádru.</p><p>{outcome} Tato kontrola stále není přejímkou celé metody PENB.</p>'
    if (P/'dhw-native/threeway-table.json').exists():
      threeway=read('dhw-native/threeway-table.json');payload['threeway_nonresidential']=threeway
      rows=''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [r['program'],num(r['actual_delivered_kwh'],0 if r['program']=='DEKSOFT' else 3),num(r['actual_primary_kwh'],0 if r['program']=='DEKSOFT' else 3),num(r['reference_delivered_kwh'],1 if r['program']=='DEKSOFT' else 3),r['primary_class']])+'</tr>' for r in threeway['rows'])
      classblock+=f'<h2>Celý kontrolní výpočet po sjednocení typu zóny</h2><p>Neobytná zóna má v tomto testu výslovně konstantní 20 °C, nulové zisky a větrání, odběr TV 1 litr za hodinu a shodné účinnosti soustav; jde o diagnostické zadání, nikoli normový profil konkrétní budovy.</p><div class="scroll"><table><tr><th>Program / reference</th><th>Dodaná energie kWh/rok</th><th>Primární energie kWh/rok</th><th>Dodaná reference kWh/rok</th><th>Třída primární</th></tr>{rows}</table></div><p>DEKSOFT uvádí v přehledu skutečnou energii na celé kWh a referenci na desetiny; desetinná místa tabulky u těchto hodnot nepřidávají přesnost původnímu výstupu.</p><p>Obě naše varianty skutečné budovy mají stejnou spotřebu; odlišné rozložení hmoty reference D/I mění průběh topných hodin a pomocnou energii, a proto jsou oba výsledky zachované.</p>'
    steps=''.join(f'<li><b>{esc(x["task"])}</b> — {esc(x["status"])}<p>{esc(x["evidence"])}</p></li>' for x in plan)
    cards=''.join(f'<article><h3>{esc(x["title"])}</h3><p><b>Proč:</b> {esc(x["reason"])}</p><p><b>Řešení:</b> {esc(x["solution"])}</p><p><b>Součinnost:</b> {esc(x["user_action"])}</p></article>' for x in issues)
    case_rows=''.join('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in [c['id'],num(c['annual']['heating_need_kwh']),num(c['annual']['cooling_need_kwh']),num(c['annual']['mean_operative_c']),'nepřijato'])+'</tr>' for c in iso['cases'])
    body=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB — ověření aktuálních metod 22. 10. 2026</title>
<style>body{{font:16px/1.55 system-ui,sans-serif;background:#f3f5f4;color:#172c2c;margin:0}}main{{max-width:1120px;margin:auto;padding:32px 24px}}h1{{font-size:32px;line-height:1.2}}h2{{margin-top:36px}}.notice{{border-left:5px solid #ad4a14;padding:18px;background:#fff3e8}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}}article{{padding:20px;background:white;border:1px solid #dce3e0;border-radius:8px}}article h3{{margin-top:0}}p{{margin:10px 0}}li{{margin:16px 0}}table{{border-collapse:collapse;width:100%;font-size:14px;background:white}}td,th{{padding:9px 11px;border:1px solid #dce3e0;text-align:left;white-space:nowrap}}th{{background:#e5efea}}.scroll{{overflow:auto}}a{{color:#005b51}}small{{color:#486363}}img{{max-width:100%;max-height:720px;object-fit:contain;border:1px solid #ddd}}code{{overflow-wrap:anywhere}}</style>
<main><h1>Ověření modulu PENB</h1><p>Aktuální metody · 22. října 2026 · kontrolní budova 80 m² / 216 m³</p>
<div class="notice"><b>Kompletní normově ověřený PENB není hotový a nelze jej vydat.</b><p>Je ověřena část výpočtů a funkční průchod do pracovního PDF; níže je přesně odděleno, co prošlo a co zůstává otevřené.</p></div>
<h2>Výsledek ověřování</h2><div class="cards"><article><h3>{passed} / {total}</h3><p>Současné programové regresní případy prošly i nad novou oddělenou kopií zdrojů; historické testy byly vyřazeny před spuštěním.</p></article><article><h3>46 HTTP + {mcp_checks} MCP kontrol</h3><p>Plugin {esc(mcp['plugin_version'])} provedl {mcp_calls} skutečných volání šesti nástrojů včetně nového výpočtu čtyř ročních případů až po pracovní PDF; 80 testů geometrie a podkladů prošlo a všech 16 stran nového PDF bylo prohlédnuto.</p></article><article><h3>6 zkoušek / nepřijato</h3><p>Vykazování je úplné, ale 315 z 340 porovnání nesouhlasí s tištěnou přesností; formální tolerance nebyla v článku předepsána.</p></article></div>
<h2>Stejný tepelný model proti oběma programům</h2><p>Podlaha je výslovně k venkovnímu vzduchu a tepelný most je v tomto syntetickém kontrolním zadání nulový; vlastní profil má konstantních 20 °C, nulové zisky a nulové průtoky, takže nejde o typické normové užívání skutečné budovy.</p>
<div class="scroll"><table><thead><tr><th>Reference</th><th>Případ</th><th>Program</th><th>Náš výpočet kWh</th><th>Program kWh</th><th>Rozdíl kWh</th><th>Max. hodina Wh</th><th>Rozdílné topné hodiny</th></tr></thead><tbody>{''.join(tables)}</tbody></table></div>
<p>Varianta D zachovává rozložení hmoty a varianta I výslovně mění jen rozložení hmoty referenční obálky; hodinové rozdíly nepřekrýváme téměř stejným ročním součtem.</p><p>Roční dodaná energie našeho základního modelu činí <b>10 702,652 kWh</b> a Energie <b>10 705,394 kWh</b>, tedy rozdíl <b>−2,742 kWh</b>; uživatelův cíl 3 kWh není normová tolerance.</p>
<h2>Nenulový test přípravy teplé vody</h2><p>Odběr je přesně 1 litr za hodinu po celý rok, voda 60/10 °C, nulové ztráty rozvodů a zásobníku, skutečná účinnost zdroje 95 % a referenční 88 %; nezávislý energetický výpočet dává potřebu 508,566667 kWh za rok.</p>
<div class="scroll"><table><thead><tr><th>Případ</th><th>Program</th><th>Náš výpočet kWh</th><th>Program kWh</th><th>Max. hodina Wh</th><th>Hodin</th></tr></thead><tbody>{''.join(water_rows)}</tbody></table></div><p>{energie_text}</p><p>Osm našich úplných ročních případů D/I prošlo 18 kontrolami nenulového odběru a nezávislé energetické aritmetiky; zamítnutý původní CSV běh s nulovými hodinami je uchován odděleně a není úspěšným testem.</p>
<details><summary>Nativní výsledek DEKSOFT po přepočtu TV</summary><img src="penb-normative-closure-deksoft-dhw.jpg" alt="DEKSOFT: TV 535,33 kWh a referenční 577,92 kWh"></details>
{classblock}
<h2>Šest zkoušek podle současné ISO 52016-1</h2><div class="scroll"><table><tr><th>Případ</th><th>Naše vytápění kWh</th><th>Naše chlazení kWh</th><th>Průměrná operativní °C</th><th>Přejímka</th></tr>{case_rows}</table></div><p>Dva samostatně sestavené numerické zápisy souhlasí ve všech 52 560 hodinách, ale sdílejí přepis vstupů, a proto nejsou důkazem správnosti jejich výkladu.</p><p>Oficiální oprava Opr.1 z roku 2023 upravuje značení teplot v tabulce 4, nikoli výsledky zkoušek; autorské návrhy oprav případu 900 a starší distribuce kapacit jsou vedeny jako diagnostika, nikoli náhradní závazné výsledky.</p>
<h2>Plán a skutečný stav</h2><ol>{steps}</ol>
<h2>Co brání úplnému ověření a jak to uzavřít</h2><div class="cards">{cards}</div>
<h2>Opakovatelnost a zdroje</h2><p>Ověření běželo v oddělené kopii se soukromou testovací databází; 2 451 souborů předchozího zapečetěného ověření i ověřovaný backend zůstaly podle kontrolních otisků beze změny.</p><p><a href="penb-normative-closure-2026-10-22.json">Strojově čitelný stav a důvody</a> · <a href="https://www.iso.org/standard/65696.html">ISO 52016-1:2017 — aktuální vydání</a> · <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210">ČSN 508210</a> · <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=516447">Oficiální Opr.1</a> · <a href="https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf">Autorské připomínky EPB</a> · <a href="https://www.e-sbirka.cz/sb/2020/264">Vyhláška 264/2020 Sb.</a></p><small>Úspěšná technická reprodukce, shoda s jedním programem ani prázdné místo pro podpis samy nezakládají právně použitelný průkaz.</small></main></html>'''
    (P/'verification.html').write_text(body)
    (W/'penb-normative-closure-2026-10-22.html').write_text(body)
    (P/'verification.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n');shutil.copy2(P/'verification.json',W/'penb-normative-closure-2026-10-22.json')
    print(W/'penb-normative-closure-2026-10-22.html')
if __name__=='__main__':main()
