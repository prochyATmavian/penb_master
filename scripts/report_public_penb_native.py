"""Publish current evidence and an explicitly unverified working PENB report.

Only a fixed allowlist is copied: no native account files, licensed standards,
access keys or databases. Printed/reference discrepancies stay visible.
"""
import csv,gzip,hashlib,html,json,math,shutil
from pathlib import Path
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,TableStyle,Spacer,PageBreak
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.validate_public_penb_native import read_export,series,dump

D=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23'
C=ROOT/'artifacts/penb-940-hourly-2026-10-22'

def load(p):return json.loads(p.read_text())
def loadz(p):return json.loads(gzip.decompress(p.read_bytes()))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def fmt(x,n=2):return f'{x:,.{n}f}'.replace(',',' ').replace('.',',')

def issues():return [
 dict(id='thermal',label='Tepelný přepočet veřejného domu',reason='Při nejlépe doloženém pracovním zadání zbývá mezi naším výpočtem a DEKSOFTem 365,08 kWh ročně a dosud není doložena shoda všech okrajových podmínek.',resolution='Izolovat přestup, dlouhovlnné sálání, měrnou kapacitu vzduchu a půdní hranice řízenými nativními případy a porovnat všechny hodiny bez přizpůsobení roční spotřebě.'),
 dict(id='iso',label='Šest současných zkoušek ISO 52016',reason='Zůstává 315 z 340 porovnání mimo rozlišení původních tištěných tabulek, přestože nezávislé řešení stejných přepsaných vstupů souhlasí.',resolution='Nezávisle uzavřít přepis původního zadání a doložit rozpor zdrojových tabulek, aniž by se přepsaly cíle nebo vymyslela normová tolerance.'),
 dict(id='reference_capacity',label='Česká referenční kapacita a vazby zón',reason='Fyzická kapacita obálkových uzlů a vnitřní účinná referenční kapacita nejsou zaměnitelné a úplná česká vícezónová konvence není uzavřená.',resolution='Doložit samostatně referenční vnitřní hmotu, její vyloučení z duplicit a předepsanou vazbu povrchů přílohy D a ověřit shodné vícepokojové zadání.'),
 dict(id='reference_lighting',label='Referenční řízení osvětlení',reason='Export DEKSOFTu přesně odpovídá ponechání skutečného činitele řízení 0,95 a proti variantě s referenční hodnotou 1 se liší o 56,44 kWh ročně.',resolution='Ověřit přenos přímého hodinového činitele obsazení v referenci a uchovat zákonnou i pozorovanou variantu bez automatického převzetí chování programu.'),
 dict(id='solar',label='Koeficient převodu slunečního záření',reason='Explicitní nativní K=1,041 reprodukuje hodinové zisky, ale shoda programu sama nepotvrzuje výběr českého normového koeficientu.',resolution='Uzavřít parametr podle platného českého vydání ISO 52010 a jeho národních voleb a ponechat pozorovanou variantu oddělenou.'),
 dict(id='dhw',label='Fyzické rozvody a zásobník TV',reason='Dvoumetrový rozvod je pouze přiznaný ekvivalent celkové účinnosti 76,6 % a neurčuje skutečnou geometrii referenčního systému.',resolution='Pro konkrétní PENB dodat skutečnou délku a izolaci tras a parametry zásobníku nebo doložit přípustný normový náhradní postup.'),
 dict(id='equipment',label='Úplné metody soustav',reason='Hodinová shoda deklarovaných účinností a podílů nepřijímá chybějící cyklování TČ, celou výkonovou mapu, časové sdílení a všechny pomocné příkony.',resolution='Dokončit a ověřit každou podporovanou větev na doložených provozních bodech a potřebné údaje vyžádat místo tichého použití konstantního COP nebo nulového příkonu.'),
 dict(id='public_inputs',label='Úplnost veřejných podkladů',reason='Veřejný PENB a karta domu neobsahují úplné původní zadání a pozdější standardy navíc popisují jiný stav s klimatizací.',resolution='Pro konečný průkaz doplnit chybějící skladby, čisté rozměry, stínění a technické parametry a zachovat samostatné modelované stavy.'),
 dict(id='energie',label='Celý veřejný dům v Energii LT',reason='Energie LT nepřipouští dva zdroje tohoto domu a její dřívější výsledek syntetických 80 m² není srovnáním Hlušičkovy.',resolution='Pro celý dům použít plnou Energii nebo zvolený DEKSOFT a Energii LT ponechat pro oddělený jednosystémový kontrolní případ.'),
 dict(id='document',label='Konečný průkaz a ENEX',reason='Pracovní PDF má místo pro podpis, ale neuzavřené metody a údaje nedovolují jeho označení za vyhotovený platný PENB.',resolution='Po uzavření výpočtu doplnit klasifikaci, doporučení a odborné převzetí a elektronické předání ENEX ověřit samostatně.')]

def pdf(report,path,monthly,systems):
 for k,f in [('P','Arial.ttf'),('PB','Arial Bold.ttf')]:
  if k not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(k,'/System/Library/Fonts/Supplemental/'+f))
 pdfmetrics.registerFontFamily('P',normal='P',bold='PB',italic='P',boldItalic='PB')
 styles=getSampleStyleSheet()
 for s in styles.byName.values():s.fontName='P'
 for key in ['Normal','BodyText']:styles[key].fontSize=9;styles[key].leading=13;styles[key].spaceAfter=7
 styles['Title'].fontSize=26;styles['Title'].leading=31
 styles['Heading1'].fontSize=19;styles['Heading1'].leading=24
 body=[];width=A4[0]-88
 def p(t,style='BodyText'):return Paragraph(escape(str(t)),styles[style])
 def text(t,style='BodyText'):body.append(p(t,style))
 def section(t):body.extend([PageBreak(),p(t,'Heading1')])
 def table(head,rows,widths=None):
  data=[[p(v) for v in row] for row in [head,*rows]]
  t=Table(data,colWidths=widths or [width/len(head)]*len(head),repeatRows=1)
  t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e3eeeb')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#cedbd5')),('LEFTPADDING',(0,0),(-1,-1),7),('RIGHTPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
  body.extend([t,Spacer(1,8)])
 text('RE:BUILD / 23. 10. 2026','Heading2');text('Pracovní podklad pro PENB','Title');text('Rodinný dům Hlušičkova A','Heading1')
 text('NEÚPLNÝ A NEOVĚŘENÝ VÝPOČTOVÝ PROTOKOL — nelze použít jako vydaný PENB. Prázdný podpisový blok neodstraňuje neuzavřené metody.')
 text('A / Budova a stav','Heading2')
 text('Praha–Stodůlky, Hlušičkova, parcela 614/1; návrhový stav z veřejného PENB 704343.0 ze 17. 3. 2025 je oddělený od pozdějšího vybavení klimatizací.')
 table(['Veličina','Vstup'],[['Energeticky vztažná plocha / vnější objem','209,8 m² / 679,4 m³'],['Plocha obálky','449,8 m²'],['Čistá plocha / vzduchový objem','163,64 m² / 441,83 m³ — pracovní zadání'],['Normové klima','Hodinové klima MPO, 8 760 hodin; provozní klimatická stanice není vstupem tohoto normového porovnání.']],[width*.42,width*.58])
 text('Srovnání potřeby tepla','Heading2')
 table(['Výpočet','kWh/rok'],[['RE:BUILD, vlastní tepelné řešení',fmt(report['own_heating_kwh'])],['DEKSOFT 8.1.4, pracovní kopie 1007186',fmt(report['native_heating_kwh'])],['Původní zveřejněný PENB',fmt(5760)],['RE:BUILD minus DEKSOFT',fmt(report['thermal_delta_kwh'])+' / '+fmt(report['thermal_delta_percent'])+' %']],[width*.7,width*.3])
 text('Původní průkaz má jiné úplné zadání a dřívější vydání některých požadavků; jeho výstup není přejímacím cílem aktuálního normového postupu.')
 section('E / Hodinový tepelný výpočet')
 text('Použitý uzlový výpočet ISO 52016 nevyužívá EnergyPlus; suterén má společnou fyzickou podlahu a stěny podle modelu ISO 13370.')
 text('Zisky od osob, spotřebičů, osvětlení a propuštěného slunečního záření jsou ověřené ve všech hodinách; zbývající tepelný rozdíl není prohlášený za vyřešený.')
 table(['Měsíc','RE:BUILD kWh','DEKSOFT kWh','Rozdíl kWh'],[[m['month'],fmt(m['own']),fmt(m['native']),fmt(m['own']-m['native'])] for m in monthly])
 text('Rekuperace je výslovně oddělená od nezpětně získaného větrání; její předchozí hodinová teplota snižuje nesoulad definice hranice, ale sama roční odchylku neřeší.')
 text('Číselná energetická bilance vlastního modelu má maximální odchylku '+f"{report['maximum_energy_balance_error_w']:.3g}"+' W; uzavřená bilance sama nepotvrzuje normovou správnost vstupů.')
 text('Podmíněná diagnostika při předepsání stejné nativní operativní teploty zjistila průměrný zbytkový příkon 86,33 W; bez dlouhovlnného ochlazování oblohou klesl na 10,16 W, což určuje další kontrolovanou zkoušku hranice, ale nedokládá oprávněnost vypnutí sálání.')
 section('B, C, G / Dodaná energie a soustavy')
 text('TČ 6 kW s deklarovaným COP vytápění 4,2 a TV 2,9 pokrývá 94 %; elektrická bivalence 9 kW s účinností 95 % pokrývá 6 %; emise vytápění 83 % a distribuce 92 %.')
 text('TV: 58 m³/rok, pracovní teploty 60/10 °C; účinnost rozvodů 76,6 % je převedená na označený ekvivalent ztráty, nikoli na tvrzení o skutečném dvoumetrovém potrubí.')
 text('Při stejné vstupní hodinové potřebě se všech 12 kontrol přenosu a výroby pro vytápění/TV shoduje u skutečné i referenční varianty; jde o podmíněný test komponent, protože potřeba tepla pochází v tomto dílčím testu z nativního exportu.')
 table(['Vlastní částečná bilance','kWh/rok'],[[k,fmt(v)] for k,v in report['partial_actual_ledger_kwh'].items()],[width*.7,width*.3])
 text('Neuvedené pomocné příkony nejsou fyzická nula a nejsou zahrnuté do konečné klasifikace; detailní modulace, cyklování a časové sdílení zařízení nejsou tímto souhrnným výpočtem přijaté.')
 text('D / Referenční budova a klasifikace','Heading2')
 text('Konečná klasifikace není vydána: česká referenční kapacita, některé hranice a úplné soustavy zůstávají k ověření; samostatná referenční potřeba tepla DEKSOFTu je 11 041,28 kWh/rok.')
 table(['Referenční osvětlení','kWh/rok'],[['Výslovná referenční volba Foc = 1',fmt(1747.884135552)],['Pozorovaná varianta s Foc = 0,95',fmt(1691.440903104)],['Rozdíl',fmt(56.443232448)]])
 section('F / Konstrukce a původ vstupů')
 from scripts.calculate_public_penb_hlusickova import ELEMENTS
 table(['Konstrukce','m²','U W/(m²K)'],[[name,fmt(a,1),fmt(u,3)] for _,name,_,_,a,u,_,_ in ELEMENTS],[width*.61,width*.17,width*.22])
 text('Plochy a U jsou z veřejného průkazu; hmotná třída 175 kJ/(m²K), rozložení I, optika oken g = 0,7, podíl skla 0,75, pevné stínění 0,75, obvod suterénu 30 m a vlastnosti zeminy jsou označené pracovní vstupy.')
 text('Tepelné vazby jsou 0,020 W/(m²K); původní chybná nativní varianta s nulovou přirážkou je archivována a není použita jako přijaté srovnání.')
 section('H až K / Dokončení a odborné převzetí')
 text('H / Doporučená opatření a I / Soubor opatření: nejsou vyhodnocena jako konečné doporučení, dokud není uzavřený základní a referenční výpočet.')
 text('J / Závěr: aktuální dokument je pracovní podklad s původem hodnot a testy, nikoli vyhotovený platný PENB; číslo ENEX ani podpis původního specialisty nejsou přebírány.')
 text('K / Energetický specialista','Heading2')
 for t in ['Jméno a příjmení: __________________________________','Číslo oprávnění: ___________________________________','Evidenční číslo ENEX: ______________________________','Datum a podpis po odborném převzetí: ________________']:text(t)
 text('Nezávislé a softwarové ověření','Heading2')
 text('721 kontrol současného softwaru prošlo na neměnném backendu a 64 samostatných kontrol skutečné cesty HTTP + instalovaný plugin ověřilo pracovní PDF, odhalené chybějící vstupy a samostatný přepočet; syntetické průchodové testy nepotvrzují přesnost rekonstrukce veřejné budovy.')
 text('Šest současných zkoušek má 52 560 shodných hodinových řešení s nezávislým řešičem při společném přepisu vstupů, ale 315 porovnání původních tabulek zůstává otevřených; původní cíle nejsou upraveny.')
 for start in [0,5]:
  section('Příloha / Otevřené body a řešení'+(' (pokračování)' if start else ''))
  for item in issues()[start:start+5]:
   text(item['label'],'Heading2');text(item['reason']);text('Řešení: '+item['resolution'])
 def foot(c,doc):
  c.setFont('P',7);c.setFillColor(colors.HexColor('#9b3d31'));c.drawString(44,28,'NEÚPLNÝ PRACOVNÍ PODKLAD — NELZE POUŽÍT JAKO VYDANÝ PENB');c.drawRightString(A4[0]-44,28,str(doc.page))
 SimpleDocTemplate(str(path),pagesize=A4,leftMargin=44,rightMargin=44,topMargin=40,bottomMargin=50,title='Hlušičkova A — neověřený pracovní podklad PENB',author='RE:BUILD').build(body,onFirstPage=foot,onLaterPages=foot)

def main():
 actual=read_export(D/'run-1007186/data_hodnocena_budova_1007186.xlsx')
 thermal=loadz(D/'explicit-heat-recovery-v1/previous_hour_air-result.json.gz')
 model=loadz(D/'explicit-heat-recovery-v1/previous_hour_air-input.json.gz')
 systems=load(D/'systems-components-v2/verification.json')
 native=series(actual,'Z1','Phi_HC_ld_un_ztc_t','W')
 hours=[dict(hour=n+1,month=inp['month'],own_w=h['zones']['Z1']['power_w'],native_w=v) for n,(h,v,inp) in enumerate(zip(thermal['hourly'],native,model['zones'][0]['hours'][-8760:]))]
 monthly=[dict(month=m,own=math.fsum(h['own_w'] for h in hours if h['month']==m)/1000,native=math.fsum(h['native_w'] for h in hours if h['month']==m)/1000) for m in range(1,13)]
 ledger=systems['annual_component_ledgers_kwh']['own_independent_thermal_actual'];fan=132.549*1662*.7/3600*4380/1000;light=849.995692805
 heat_e=ledger['backup_h_in_w']+ledger['hp_h_in_w'];water_e=ledger['backup_w_in_w']+ledger['hp_w_in_w']
 ambient=ledger['hp_h_out_w']-ledger['hp_h_in_w']+ledger['hp_w_out_w']-ledger['hp_w_in_w']
 electric=heat_e+water_e+fan+light
 report=dict(schema='public-house-native-verification-2026-10-23',can_issue=False,complete_unsigned_penb=False,
  own_heating_kwh=thermal['annual_heating_need_kwh'],native_heating_kwh=math.fsum(native)/1000,
  thermal_delta_kwh=thermal['annual_heating_need_kwh']-math.fsum(native)/1000,
  thermal_delta_percent=100*(thermal['annual_heating_need_kwh']/(math.fsum(native)/1000)-1),
  maximum_energy_balance_error_w=thermal['maximum_whole_zone_balance_error_w'],
  software_regression_tests=721,http_mcp_checks=64,
  normative_cases_accepted=False,printed_comparisons=340,printed_discrepancies=315,
  input_extraction_independently_validated=False,thermal_input_contract_fully_proven=False,
  actual_conditional_components_passed=13,actual_conditional_components_total=13,
  reference_conditional_components_passed=12,reference_conditional_components_total=13,
  partial_actual_ledger_kwh={'Elektřina vytápění bez chybějící pomocné energie':heat_e,'Elektřina TV bez chybějící pomocné energie':water_e,'Ventilátory':fan,'Osvětlení':light,'Teplo okolního prostředí':ambient,'Dílčí dodaná energie bez chybějící pomocné energie':electric+ambient,'Dílčí neobnovitelná primární energie':electric*2.1},
  missing_auxiliary_not_zero=True,issues=issues(),
  conditional_thermal_diagnostic_sha256=sha(D/'conditional-thermal-boundary-v1/summary.json'),
  deployment=load(D/'deployment.json'),live_api=load(D/'live-api-verification.json'),
  offline_replay=load(D/'offline-replay-verification.json'),
  source_code_sha256=sha(Path(__file__)),backend_implementation_sha256=thermal['implementation_sha256'])
 # Confirm fresh software reports, never assert passed from an old campaign.
 regression=ET.parse(D/'regression-current/regression.xml').getroot()
 cases=regression.findall('.//testcase')
 assert len(cases)==721 and not regression.findall('.//failure') and not regression.findall('.//error')
 assert load(D/'regression-current/execution.json')['source_unchanged']
 http=load(D/'http-mcp-e2e-current-2/verification.json')
 assert len(http['checks'])==64 and all(c['passed'] for c in http['checks'])
 with (D/'hourly-thermal-comparison.csv').open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=hours[0]);w.writeheader();w.writerows(hours)
 dump(D/'verification.json',report);dump(D/'monthly-thermal-comparison.json',monthly)
 pdf(report,D/'PENB_Hlusickova_A_pracovni_20261023.pdf',monthly,systems)
 def table(head,rows):return '<table><thead><tr>'+''.join('<th>'+html.escape(str(x))+'</th>' for x in head)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(x))+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>'
 content='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB — ověření veřejného domu 23. 10. 2026</title><style>body{background:#f4f4ee;color:#183e40;font:16px/1.55 system-ui;margin:0}main{max-width:1100px;padding:30px 22px;margin:auto}h1{font-size:35px;line-height:1.2}h2{margin-top:32px}table{border-collapse:collapse;width:100%;background:white;margin:18px 0;font-size:14px}th,td{padding:11px;border-bottom:1px solid #d7e2dd;text-align:left;vertical-align:top}th{background:#dfece5}a{color:#126f78}.status{padding:20px;background:#fff0de;border-left:5px solid #a45c31}select{font:inherit;padding:7px}svg{background:white;width:100%;height:auto}.small{font-size:13px;color:#536c69}details{margin:20px 0}@media(max-width:700px){main{padding:18px 10px}h1{font-size:28px}table{font-size:12px}th,td{padding:7px}}</style><main><p>RE:BUILD / 23. 10. 2026</p><h1>Veřejný dům: vlastní přepočet proti DEKSOFTu</h1><div class="status"><strong>Celý ověřený PENB zatím není dokončen.</strong> Pracovní PDF obsahuje skutečný nový přepočet, podmínky a místo pro podpis; neuzavřené výpočty neodstraňuje prázdná podpisová kolonka.</div><p><a href="PENB_Hlusickova_A_pracovni_20261023.pdf">Vlastní pracovní podklad pro PENB (PDF)</a> · <a href="verification.json">Strojově čitelný stav ověření</a> · <a href="hourly-thermal-comparison.csv">Všech 8 760 hodin (CSV)</a></p>'''
 content+='<h2>Výsledky a meze srovnání</h2>'+table(['Kontrola','Výsledek'],[['Aktuální software','721 prošlých testů; backend během sady neměnný'],['HTTP + instalovaný plugin','64 kontrol průchodu po pracovní PDF a nezávislé přehrání'],['Vytápění + TV při společné potřebě tepla','12/12 kontrol × 8760 hodin pro skutečnou i referenční větev'],['Skutečné osvětlení','Všech 8760 hodin souhlasí'],['Referenční osvětlení','56,44 kWh rozdíl; oddělené varianty řízení 1 / 0,95'],['Šest zkoušek aktuálního ISO 52016','315/340 původních tištěných porovnání stále otevřených']])
 content+='<p>Podmíněná kontrola soustav používá nativní potřebu tepla jako společnou hranici; neověřuje tím nezávisle celý tepelný výpočet.</p>'
 content+='<h2>Potřeba tepla stejného pracovního domu</h2>'+table(['Varianta','kWh/rok'],[['RE:BUILD, vlastní tepelné řešení',fmt(report['own_heating_kwh'])],['DEKSOFT 8.1.4 / nativní výpočet 1007186',fmt(report['native_heating_kwh'])],['Rozdíl',fmt(report['thermal_delta_kwh'])+' / '+fmt(report['thermal_delta_percent'])+' %'],['Původní veřejný PENB, jiné úplné zadání','5 760']])
 content+='<p>U rekuperace byla doložena teplota odtahu z předchozí hodiny; její zavedení změní roční potřebu pouze o 2,24 kWh a nevysvětluje hlavní rozdíl.</p><label for="month">Měsíc hodinového porovnání </label><select id="month">'+''.join(f'<option value="{m}">{m}</option>' for m in range(1,13))+'</select><svg id="plot" viewBox="0 0 1000 310" role="img" aria-label="Hodinová potřeba tepla obou výpočtů"></svg><p class="small">Zelená: RE:BUILD; oranžová: DEKSOFT; osa X: hodina roku, osa Y: W.</p>'
 content+=table(['Měsíc','RE:BUILD kWh','DEKSOFT kWh','Rozdíl kWh'],[[m['month'],fmt(m['own']),fmt(m['native']),fmt(m['own']-m['native'])] for m in monthly])
 content+='<h2>Konkrétní otevřené body a jejich řešení</h2>'+table(['Bod','Co zbývá','Jak dokončit'],[[i['label'],i['reason'],i['resolution']] for i in issues()])
 content+='<h2>Proč nevolíme variantu jen podle roční shody</h2><p>Čistě diagnostické vynulování sálání oblohy a volba vzduchové kapacity 0,33 vedly dříve k roční odchylce jen 0,56 kWh, ale jednotlivá hodina se stále lišila až o 304,52 W; tyto změny proto nebyly přijaty jako oprava fyzikálního zadání.</p>'
 content+='<p>Při další podmíněné kontrole byla oběma výpočtům předepsána stejná operativní teplota: průměrný zbytkový příkon 86,33 W klesl po čistě diagnostickém vypnutí dlouhovlnného ochlazování na 10,16 W; právě tuto hranici je potřeba izolovat nativní zkouškou, nikoli ji bez doložení vypnout.</p><p class="small">Zadané nativní teploty jsou v tomto dílčím testu vstupní hranicí a test není nezávislou celobudovovou validací.</p>'
 content+='<h2>Veřejné zdroje a replikace</h2><p><a href="https://rdhlusickova.cz/wp-content/uploads/2025/03/PENB-dum-A.pdf">Původní zveřejněný PENB domu A</a> · <a href="https://rdhlusickova.cz/wp-content/uploads/2024/10/rdhlusickova-karta-domu-A.pdf">Karta domu a půdorysy</a> · <a href="https://e-sbirka.gov.cz/sb/2020/264">Oficiální znění vyhlášky</a> · <a href="heat-recovery-identity.json">Doložená hranice rekuperace</a> · <a href="systems-components-v2/verification.json">Kontrola soustav a variant reference</a> · <a href="public-thermal-replay.zip">Samostatný opakovatelný výpočet (ZIP)</a> · <a href="offline-replay-verification.json">Ověření rozbaleného ZIP</a></p><p>Všech 8760 hodin vlastního výsledku bylo znovu vypočteno z rozbaleného balíčku bez původní složky na Python cestě a se shodnými teplotami i výkony.</p><p>Úplné chráněné normy, nativní účtové soubory a přístupové klíče nejsou součástí zveřejněné sady; kopie DEKSOFTu zůstává ve vašem účtu.</p>'
 content+='''<script>const rows='''+json.dumps(hours,separators=(',',':'))+''';function draw(){let a=rows.filter(r=>r.month===+document.getElementById('month').value),max=Math.max(1,...a.map(r=>Math.max(r.own_w,r.native_w)));let x=(i)=>55+i*920/(a.length-1),y=(v)=>270-v*235/max;let line=(key,color)=>'<polyline fill="none" stroke="'+color+'" stroke-width="1.3" points="'+a.map((r,i)=>x(i).toFixed(2)+','+y(r[key]).toFixed(2)).join(' ')+'"/>';document.getElementById('plot').innerHTML='<path d="M55 25V270H980" fill="none" stroke="#7c9590"/><text x="5" y="30">'+Math.round(max)+' W</text><text x="15" y="270">0</text><text x="55" y="300">'+a[0].hour+'</text><text x="930" y="300">'+a[a.length-1].hour+'</text>'+line('own_w','#146e69')+line('native_w','#c96e32')}document.getElementById('month').onchange=draw;draw()</script></main></html>'''
 (D/'verification.html').write_text(content)
 allowed=['verification.html','verification.json','PENB_Hlusickova_A_pracovni_20261023.pdf','hourly-thermal-comparison.csv','monthly-thermal-comparison.json','heat-recovery-identity.json','systems-components-v2/verification.json','explicit-heat-recovery-v1/comparison.json','public-thermal-replay.zip','offline-replay-verification.json']
 dest=ROOT/'web/verification/penb-hlusickova-native-2026-10-23';dest.mkdir(parents=True,exist_ok=True)
 copied={}
 for name in allowed:
  source=D/name
  if source.suffix in ['.html','.json','.csv']:
   txt=source.read_text()
   if 'access_key=' in txt or 'Bearer ' in txt:raise ValueError('Credential in public file '+name)
  target=dest/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target);copied[name]=sha(target)
 dump(dest/'publication-manifest.json',dict(files_sha256=copied,can_issue=False,protected_standards_included=False,native_account_files_included=False))
 sealed={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'backend').glob('*.py'))}
 dump(D/'release-manifest.json',dict(files_sha256={str(p.relative_to(D)):sha(p) for p in sorted(D.rglob('*')) if p.is_file() and not any(part.startswith('http-mcp') or part=='regression-current' for part in p.relative_to(D).parts) and p.name!='release-manifest.json'},backend_sha256=sealed,can_issue=False))
 print(json.dumps(dict(report=str(dest/'verification.html'),pdf=str(D/'PENB_Hlusickova_A_pracovni_20261023.pdf'),own_heating_kwh=report['own_heating_kwh'],delta_kwh=report['thermal_delta_kwh'],can_issue=False)))

if __name__=='__main__':main()
