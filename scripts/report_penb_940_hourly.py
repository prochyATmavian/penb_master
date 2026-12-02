"""Publish auditable hourly diagnostics and a clearly incomplete working PENB.

The report cannot promote numerical agreement, partial energy accounting, an
inherited vendor result or a blank signature to a valid issued certificate.
"""
import argparse
import csv
import gzip
import hashlib
import html
import json
import math
from pathlib import Path
import shutil
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,TableStyle,Spacer,PageBreak

ROOT=Path(__file__).resolve().parents[1]
PUBLIC_URL='https://rdhlusickova.cz/wp-content/uploads/2025/03/PENB-dum-A.pdf'
PLAN_URL='https://rdhlusickova.cz/wp-content/uploads/2024/10/rdhlusickova-karta-domu-A.pdf'


def load(p):return json.loads(p.read_text())
def loadz(p):return json.loads(gzip.decompress(p.read_bytes()))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def num(v,n=1):return f'{v:,.{n}f}'.replace(',',' ').replace('.',',')


def working_pdf(campaign,out):
    calc=campaign/'public-calculation-v2'
    a=loadz(calc/'actual-result.json.gz');r=loadz(calc/'reference-result.json.gz')
    comparison=load(calc/'comparison.json');assumptions=load(calc/'assumptions.json')
    envelope=load(calc/'envelope-inputs.json');sy=a['annual_systems'];thermal=a['thermal']
    for name,file in [('R','Arial.ttf'),('RB','Arial Bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name,'/System/Library/Fonts/Supplemental/'+file))
    pdfmetrics.registerFontFamily('R',normal='R',bold='RB',italic='R',boldItalic='RB')
    styles=getSampleStyleSheet()
    for key in ['Normal','BodyText','Title','Heading1','Heading2']:
        styles[key].fontName='R';styles[key].textColor=colors.HexColor('#203f45')
    styles['BodyText'].fontSize=9;styles['BodyText'].leading=13;styles['BodyText'].spaceAfter=8
    styles['Normal'].fontSize=8;styles['Normal'].leading=11
    styles['Title'].fontSize=26;styles['Title'].leading=31;styles['Title'].spaceAfter=15
    styles['Heading1'].fontSize=20;styles['Heading1'].leading=25;styles['Heading1'].spaceAfter=12
    styles['Heading2'].fontSize=12;styles['Heading2'].leading=16;styles['Heading2'].spaceAfter=8;styles['Heading2'].spaceBefore=12
    body=[];width=A4[0]-92
    def p(s,style='BodyText'):return Paragraph(escape(str(s).replace('h⁻¹',' 1/h')).replace('\n','<br/>'),styles[style])
    def text(s,style='BodyText'):body.append(p(s,style))
    def section(s):body.extend([PageBreak(),p(s,'Heading1')])
    def table(headers,rows,widths=None):
        t=Table([[p(s,'Normal') for s in row] for row in [headers,*rows]],
            colWidths=widths or [width/len(headers)]*len(headers),repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dfebe8')),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),.6,colors.HexColor('#8fa49e')),
            ('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#d5dedb')),
            ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),
            ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
        body.extend([t,Spacer(1,8)])
    text('RE:BUILD / VEŘEJNÝ KONTROLNÍ PŘÍPAD','Heading2')
    text('Pracovní podklad\npro PENB','Title')
    text('Rodinný dům Hlušičkova A','Heading1')
    text('Praha, k. ú. Stodůlky 755541, parcela 614/1')
    table(['Stav','Rozsah'],[['NEÚPLNÝ A NEOVĚŘENÝ PRACOVNÍ NÁVRH','Vlastní hodinový tepelný výpočet a částečná bilance soustav; nelze použít jako vydaný PENB.'],
        ['Datum přepočtu','22. 10. 2026'],['Hodnocený stav','Návrh podle veřejného PENB ze 17. 3. 2025; pozdější klimatizace není přimíchána.']],[width*.32,width*.68])
    text('A / Identifikace a původ zadání','Heading2')
    text('Podklady: zveřejněný PENB 704343.0, karta domu A a později zveřejněné stavební standardy; původní průkaz je samostatnou srovnávací přílohou, jeho podpis ani identita specialisty nejsou převzaté do našeho dokumentu.')
    table(['Parametr','Doložený / pracovní vstup'],[['Energeticky vztažná plocha','209,8 m²'],['Vnější objem / plocha obálky','679,4 m³ / 449,8 m²'],['Čistá plocha / vzduchový objem','163,64 m² / 441,828 m³ — pracovní odhad'],['Zóna a klima','Jedna obytná zóna; hodinové klima MPO ENB2023, 8760 hodin']])
    text('Základní srovnání','Heading2')
    delta=thermal['annual_heating_need_kwh']-5760.
    table(['Potřeba tepla','RE:BUILD','Zveřejněný PENB'],[['Ročně',num(thermal['annual_heating_need_kwh'])+' kWh','5 760 kWh'],['Rozdíl',num(delta)+' kWh / '+num(100*delta/5760)+' %','Zaokrouhlený veřejný výstup']])
    text('Shodné kompletní fyzikální zadání není prokázané; tento rozdíl neprokazuje chybu původního specialisty ani přijetí našeho výpočtu.')
    section('F / Konstrukce obálky')
    text('Plochy a U jsou přepsané ze vstupních tabulek veřejného průkazu; nejde o nezávislé odměření všech rozměrů z kótované dokumentace ani o kontrolu uzavřeného 3D modelu.')
    table(['Označení / konstrukce','Plocha m²','U W/(m²K)','Azimut / sklon'],[[e['id']+' / '+e['name'],num(e['area_m2']),num(e['u_w_m2k'],3),f"{e['azimuth_deg']}° / {e['tilt_deg']}°" if e['boundary']=='outdoors' else 'Zemina'] for e in envelope],[width*.49,width*.15,width*.19,width*.17])
    text('Součet čistých ploch 449,8 m² zachovává tabulkovou obálku; tepelné vazby jsou zadané přirážkou 0,020 W/(m²K), v pracovní referenci 0,014 W/(m²K).')
    text('Neprůsvitné prvky mají pracovní třídu kapacity 175 kJ/(m²K), rozložení I; skutečné skladby a kapacity se musejí doložit, jinak tato volba zůstává scénářem.')
    text('Před nativním srovnáním je nutné sjednotit převod U zemních konstrukcí na odpor vrstev: tento běh odečítá Rse = 0,04 m²K/W, zatímco kontrola formuláře DEKSOFT ukazuje převod bez této vnější vrstvy. Výklad není zde přijatý jako vyřešený.')
    text('Původní průkaz vykazuje poměr průsvitných ploch 20,7 %, zatímco pracovní varianta s neprůsvitnými dveřmi dává 17,5 %; je potřeba doložit průsvitnost dveří a příslušné započítání do A_W.')
    section('E / Tepelný výpočet')
    text('Hodinové uzlové rovnice ISO 52016 jsou použité bez EnergyPlus; suterén má společný model ISO 13370, pracovní obvod 30 m, hloubku 1,6067 m a nezávislé plochy podlahy a stěn.')
    table(['Měsíc','Hodnocený stav kWh','Pracovní reference kWh'],[[str(x['month']),num(x['heating_need_kwh']),num(y['heating_need_kwh'])] for x,y in zip(thermal['monthly'],r['thermal']['monthly'])]+[['Rok',num(thermal['annual_heating_need_kwh']),num(r['thermal']['annual_heating_need_kwh'])]])
    bal=thermal['annual_balance']
    table(['Bilance tepelného modelu','kWh/rok'],[['Dodané teplo do zóny',num(bal['heating_kwh'])],['Vnitřní zisky',num(bal['internal_gains_kwh'])],['Propuštěné solární zisky',num(bal['transmitted_solar_kwh'])],['Čistý tok vnějšími hranicemi',num(bal['external_boundary_net_kwh'])],['Změna zásoby tepla',num(bal['storage_change_kwh'])]])
    text('Vnější tok má znaménko kladné směrem do modelu a zahrnuje obálkové uzly; nejde o normově přijatou atribuci ztrát pro celou část E průkazu.')
    section('B, C, G / Energie a soustavy')
    table(['Systém','Doložené parametry / doplněná hranice'],[['Vytápění','TČ vzduch–voda 6 kW, COP 4,2 a 94 %; elektrická bivalence 9 kW, účinnost 95 % a 6 %; distribuce 92 %, sdílení 83 %.'],['Teplá voda','58 m³/rok, distribuce 76,6 %, TČ COP 2,9 a 94 %, bivalence 95 % a 6 %; pracovní teploty 60/10 °C.'],['Větrání','Jmenovitě 325 m³/h, provozní průtok 134 m³/h, 50 % roku, rekuperace 90 %; pracovní rozložení 07–19 h.'],['Osvětlení','100 lx, plocha 163,64 m² a zveřejněné korekce; hodinové rozložení a udržovací činitel jsou pracovní.']],[width*.23,width*.77])
    table(['Částečná energetická bilance','Elektřina kWh','Teplo prostředí kWh'],[
        ['Vytápění bez chybějících pomocných příkonů',num(sy['heating_hp_electricity_kwh']+sy['heating_resistance_electricity_kwh']),num(sy['heating_ambient_kwh'])],
        ['Teplá voda bez chybějících pomocných příkonů',num(sy['dhw_electricity_kwh']),num(sy['dhw_ambient_kwh'])],
        ['Ventilátory',num(sy['ventilation_fans_kwh']),'—'],['Osvětlení',num(sy['lighting_kwh']),'—']],[width*.54,width*.23,width*.23])
    text('Konečná dodaná energie ani konečná neobnovitelná primární energie nejsou stanovené, protože pomocná energie vytápění, TV a úplný systémový postup nejsou uzavřené; chybějící energie není fyzikálně nulová.')
    table(['Dílčí výsledek — nelze použít pro klasifikaci','Hodnota'],[['Součet zahrnutých dílčích dodávek',num(sy['delivered_excluding_unknown_auxiliary_kwh'])+' kWh'],['Primární energie pouze zahrnutých složek',num(sy['nonrenewable_primary_excluding_unknown_auxiliary_kwh'])+' kWh'],['Použitý faktor síťové elektřiny','2,1']])
    text('Souhrnné roční COP a pokrytí jsou deklarované vstupy; tento přepočet neověřuje časové sdílení TČ mezi vytápěním a TV, výkonovou křivku ani úplnou metodu EN 15316.')
    section('D, H, I, J, K / Uzavření dokumentu')
    table(['Část','Stav a potřebný krok'],[['D / Klasifikace a požadavky','Nevyhodnoceno: uzavřít úplné soustavy, referenční kapacitu, zemní konvenci, klasifikační a požadavkovou referenci; poté sestavit stupnici.'],['H / Opatření','Bez převzatého závěru: vlastní technické, ekonomické a ekologické posouzení není součástí tohoto kontrolního výpočtu.'],['I / Opatření jako soubor','Nevypočteno: určit konkrétní opatření a jejich společný stav, ceny a příslušné hodnocení.'],['J / Závěr','Nevydáno: otevřené vstupy a metody musí být vyřešené před odborným převzetím; samotná shoda s jedním programem nestačí.'],['K / Energetický specialista','Pro vlastní posouzení zůstává nevyplněné; číslo a podpis původního zpracovatele se nekopírují.']],[width*.30,width*.70])
    text('Stav ověření výpočetního jádra','Heading2')
    text('Šest současných hodinových zkoušek bylo porovnáno s veřejným řešičem EURAC pyBuildingEnergy 2.1.0 ve všech 52 560 hodinách včetně teplot uzlů a vodivých toků; přepis zdrojového zadání je sdílený a 315 porovnání se stále liší od původních tištěných tabulek.')
    text('Nejvyšší nově zjištěná shoda numeriky nenahrazuje přejímku celého PENB; zbývající otázky včetně přesného přepisu původního normového zadání jsou zachované v kontrolním protokolu.')
    text('Převzetí po odstranění nedostatků','Heading2')
    text('Jméno a příjmení specialisty: ____________________________________')
    text('Číslo oprávnění / evidence ENEX: _________________________________')
    text('Datum / podpis: ______________________________________________')
    text('Zdrojové dokumenty','Heading2')
    body.append(Paragraph('<link href="'+PUBLIC_URL+'">Zveřejněný původní PENB 704343.0</link><br/><link href="'+PLAN_URL+'">Veřejná karta domu A</link>',styles['Normal']))
    labels=dict(net_area='Čistá plocha',air_volume='Vzduchový objem',ground_exposed_perimeter='Exponovaný obvod suterénu',
        soil='Zemina',capacities='Tepelná kapacita',glazing='Optika oken',shading='Pevné stínění',
        mechanical_schedule='Kalendář větrání',lighting_calendar='Kalendář osvětlení',reference_ventilation_fans='Referenční ventilátory',
        infiltration='Infiltrace',reference_capacity='Referenční kapacita',dhw='Teplá voda',auxiliary='Pomocná energie')
    for start in [0,7]:
        section('Příloha / Nejasnosti a způsob řešení'+(' (pokračování)' if start else ''))
        for item in assumptions[start:start+7]:
            text(labels[item['id']],'Heading2');text(item['reason']);text('Řešení: '+item['resolution'])
    def footer(c,doc):
        c.saveState();c.setStrokeColor(colors.HexColor('#cad6d2'));c.line(46,40,A4[0]-46,40)
        c.setFont('R',7);c.setFillColor(colors.HexColor('#7c4037'))
        c.drawString(46,28,'NEÚPLNÝ PRACOVNÍ NÁVRH — NELZE POUŽÍT JAKO VYDANÝ PENB')
        c.setFillColor(colors.HexColor('#203f45'));c.drawRightString(A4[0]-46,28,str(doc.page));c.restoreState()
    out.parent.mkdir(exist_ok=True,parents=True)
    SimpleDocTemplate(str(out),pagesize=A4,rightMargin=46,leftMargin=46,topMargin=42,bottomMargin=55,
        title='RD Hlušičkova A — neúplný pracovní podklad pro PENB',author='RE:BUILD').build(body,onFirstPage=footer,onLaterPages=footer)
    return dict(path=str(out),sha256=sha(out),can_issue=False,complete_unsigned_penb=False)


def report(campaign):
    evidence=load(campaign/'verified-hourly-evidence.json');public=load(campaign/'public-calculation-v2/comparison.json')
    actual=loadz(campaign/'public-calculation-v2/actual-result.json.gz')
    attr=load(campaign/'public-input-attribution/summary.json')
    output=ROOT/'output/pdf/PENB_Hlusickova_A_pracovni.pdf';pdf=working_pdf(campaign,output)
    shutil.copy2(output,campaign/output.name)
    files=dict(working_pdf=pdf,whole_penb_validated=False,can_issue=False,
        independent_hourly_equations=evidence['independent_numerical_comparison_passed'],
        printed_comparison_count=evidence['published_comparisons'],printed_discrepancies=evidence['outside_printed_precision'],
        public_heating_kwh=actual['thermal']['annual_heating_need_kwh'],public_original_heating_kwh=5760.,
        native_public_case_energie_complete=False,native_public_case_deksoft_complete=False,
        public_identical_input_contract_proven=False)
    e2e_folder='frozen-regression/artifacts/http-mcp-e2e-release'
    e2e=load(campaign/e2e_folder/'verification.json')
    if not e2e['software_path_passed'] or not all(c['passed'] for c in e2e['checks']):
        raise ValueError('The complete HTTP/MCP software-path checks did not pass')
    files['http_mcp_software_path']=dict(passed=True,checks=len(e2e['checks']),
        synthetic=True,source_extraction_by_ai_tested=False,
        complete_unsigned_penb=e2e['complete_unsigned_penb'],
        evidence=e2e_folder+'/verification.json')
    (campaign/'verification.json').write_text(json.dumps(files,ensure_ascii=False,indent=2)+'\n')
    with (campaign/'printed-comparison-ledger.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(evidence['ledger'][0]));w.writeheader();w.writerows(evidence['ledger'])
    def table(headers,rows):return '<table><thead><tr>'+''.join('<th>'+html.escape(str(c))+'</th>' for c in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(str(c))+'</td>' for c in row)+'</tr>' for row in rows)+'</tbody></table>'
    case_rows=[[c['case'],c['hours'],num(c['annual_heating_kwh']),num(c['annual_cooling_kwh']),f"{c['maximum_power_w']:.3g}",f"{c['maximum_surface_node_k']:.3g}"] for c in evidence['cases']]
    c940=load(campaign/'confirmed/comparison-940/summary.json')
    jan=c940['january04_published_comparisons']
    first=c940['first_printed_disagreement']
    notes=[('Původní tištěné tabulky','315 ze 340 porovnání leží mimo tištěné rozlišení; nejde o 315 nezávisle prokázaných chyb softwaru.','Zachovat originály, oddělit doložené autorské připomínky a získat původní úplnou výpočtovou specifikaci nebo formální vysvětlení zbývajících odchylek.'),
        ('Přepis normového zadání','Nezávislý řešič používá stejný přepis vstupů, a proto nemůže sám odhalit chybu tohoto přepisu.','Zkontrolovat geometrické, materiálové a provozní vstupy nezávisle na tomto přepisu; nepřizpůsobovat parametry cílovým spotřebám.'),
        ('Referenční konvence','Převod účinné kapacity na hodinový model a zemní okrajová konvence nejsou u veřejného domu sjednocené.','Uchovat explicitní varianty a před srovnáním doložit shodné fyzické kapacity, rozložení, filmové odpory a referenční soustavy.'),
        ('Veřejné podklady','Půdorysy a zveřejněný PENB neobsahují úplné původní zadání včetně optiky, stínění a kalendářů.','Doplnit původní výpočtový soubor nebo podrobný vstupní protokol; do té doby označovat odhady a netvrdit srovnání shodných kompletních vstupů.'),
        ('Energie LT','Verze LT umožňuje pouze jeden zdroj vytápění a jeden zdroj TV, zatímco tento veřejný dům má TČ a bivalenci.','Použít plnou Energii nebo samostatný další veřejný příklad s jediným zdrojem; bivalenci nevymazat kvůli zdánlivé shodě.'),
        ('DEKSOFT','Samostatná kopie obsahuje přenesenou obálku, ale nový celý výpočet domu ještě není hotový.','Po schválení změny zdrojů doplnit soustavy, ověřit přenesené hodinové vstupy a provést nový výpočet; zděděné syntetické výsledky nejsou výsledkem domu.'),
        ('Konečný PENB','Pomocná energie a celý referenční a systémový postup nejsou uzavřené.','Uzavřít metody a podklady, znovu provést celý výpočet a teprve poté klasifikovat a předat průkaz specialistovi.')]
    content='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>RE:BUILD — zkouška 940 a veřejný PENB</title><style>
    body{font:16px/1.55 system-ui,sans-serif;margin:0;background:#f5f4ef;color:#193c42}main{max-width:1120px;margin:auto;padding:36px 24px}h1{font-size:36px;line-height:1.2}h2{margin-top:36px}a{color:#126473}table{border-collapse:collapse;background:white;width:100%;font-size:14px;margin:16px 0}td,th{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid #d7e1dd}th{background:#e1ebe7}.status{background:#fff0de;border-left:5px solid #ae6333;padding:18px}.card{background:white;padding:20px;margin:18px 0}label{display:inline-block;margin-right:24px}input,select{padding:8px;font:inherit}svg{width:100%;height:auto;background:white}.muted{color:#537076}details{margin:14px 0}pre{white-space:pre-wrap;word-break:break-all;font-size:12px}.small{font-size:13px} @media(max-width:700px){table{font-size:12px}td,th{padding:7px}main{padding:20px 12px}h1{font-size:28px}} </style><main>
    <p>RE:BUILD / OVĚŘENÍ 22. 10. 2026</p><h1>Zkouška 940 hodinu po hodině<br>a přepočet veřejného domu</h1>
    <div class="status"><strong>Celý ověřený PENB dosud není hotový.</strong> Nový vlastní pracovní dokument je níže; shoda numerických rovnic neuzavírá nejasnosti vstupů, soustav a referenční budovy.</div>
    <p><a href="PENB_Hlusickova_A_pracovni.pdf">Otevřít vlastní pracovní podklad pro PENB (PDF)</a> · <a href="public-project/published-penb-A.pdf">Původní zveřejněný PENB</a> · <a href="public-project/floorplans-A.pdf">Veřejné půdorysy</a></p>
    <h2>Co bylo nově skutečně ověřeno</h2>'''
    content+=f'<p>Ve všech <strong>{evidence["hours"]:,}</strong> hodinách se shoduje řešení RE:BUILD s veřejným řešičem EURAC pyBuildingEnergy 2.1.0, včetně {evidence["surface_nodes"]:,} teplot povrchových uzlů a {evidence["conduction_links"]:,} vodivých toků. Oba řešiče mají shodný přepis zadání; rekonstrukce toků má společný následný výpočet a první akumulační hodina sdílí předchozí stav.</p>'
    content+=table(['Zkouška','Hodin','Vytápění kWh','Chlazení kWh','Max. rozdíl W','Max. rozdíl uzlu K'],case_rows)
    content+='<p>Všechny hodiny v CSV: '+ ' · '.join(f'<a href="confirmed/comparison-{c}/hourly-comparison.csv">{c}</a>' for c in ['940','600','640','900','600FF','900FF'])+'</p>'
    content+='<p>Numerické meze 10⁻⁶ W a 10⁻⁸ K jsou pouze kontrolou dvou implementací a nejsou přejímací tolerancí normy. Přesný zdrojový kód veřejného řešiče zůstal nezměněný.</p><h2>940: první rozchod s tištěným výsledkem</h2>'
    content+=f'<p>Dne 4. ledna, hodina končící {first["hour_ending"]:02}:00: RE:BUILD {num(first["own_w"],3)} W, nezávislý řešič {num(first["peer_w"],3)} W, tištěná tabulka {first["published_w"]} W. Odchylka tak není vysvětlená rozdílným řešením stejné uzlové soustavy; původní vstupní interpretace zůstává otevřená.</p>'
    content+=table(['Konec hodiny','RE:BUILD W','EURAC W','Tištěný cíl W','Rozdíl W'],[[f'{x["hour_ending"]:02}:00',num(x['own_w'],2),num(x['peer_w'],2),x['published_w'],num(x['difference_w'],2)] for x in jan])
    content+='<p><a href="confirmed/comparison-940/hourly-comparison.csv">Všech 8760 hodin zkoušky 940 (CSV)</a> · <a href="printed-comparison-ledger.csv">Všech 340 porovnání původních tabulek (CSV)</a></p>'
    content+='<h2>Proč nebyly přepsané očekávané výsledky</h2><p>Autorské připomínky EPB Center popisují historické rozdělení kapacit u lehkých případů a chybný sloupec případu 900; nevysvětlují všechny rozdíly případu 940. Novější příklad EPB 3.00 má navíc jiné kapacity, odpor okna, solární řady a jednu hodinu útlumového režimu, proto není totožným zadáním původní zkoušky.</p><p>Při stejných vstupech tohoto příkladu se vlastní výpočet 940 od jeho uloženého výsledku liší nejvýše přibližně 0,000041 W. Původních 315 neshod proto zůstává viditelných a nebyla odstraněna úpravou cíle ani svévolnou změnou fyzikálních parametrů.</p>'
    content+='<h2>Veřejný kontrolní dům Hlušičkova A</h2><p>Byl nalezen zveřejněný průkaz 704343.0 ze 17. 3. 2025 i karta domu; k prvotnímu přepočtu slouží jeho vstupní tabulky ploch a U, nikoli výsledné spotřeby. Pozdější standardy uvádějí klimatizaci, zatímco původní průkaz chlazení neobsahuje, a oba stavy se proto nemíchají.</p>'
    content+=table(['Přepočet potřeby tepla','kWh/rok'],[['První pracovní přepis',num(attr['baseline_kwh'])],['Opravené větrání + osvětlení',num(attr['corrected_kwh'])],['Zveřejněný PENB',num(5760.)]])
    content+=f'<p>Samostatná změna větrání přidala {num(attr["ventilation_only_change_kwh"])} kWh, samostatná změna osvětlení {num(attr["lighting_only_change_kwh"])} kWh a jejich interakce {num(attr["interaction_kwh"])} kWh. Příčina velké prvotní odchylky tedy byla z velké části chybná představa, že s vypnutím rekuperace zmizí i hygienické větrání. Nejde o změnu numerického jádra a nová blízkost k původnímu průkazu není důkazem úplné správnosti.</p>'
    content+='<h2>Skutečný průchod aplikací a pluginem</h2>'
    content+=f'<p>Čerstvý izolovaný průchod splnil všech {len(e2e["checks"])} kontrol: nahrání zdroje, kontrola jednotlivých vytěžených údajů, geometrie, čtyři roční varianty se třemi zónami, PDF, export a přesná reprodukce z archivovaného výpočtu. Neměnná kopie instalovaného pluginu 0.8.62 provedla čtyři skutečná volání. Toto zadání je syntetický softwarový test a neověřuje automatické vytěžení všech údajů z veřejného projektu.</p>'
    content+='<p>Byla opravena chyba, při které dosud nezkontrolovaná stránka podkladu způsobila pád na chybějícím poli geometrie <code>surfaces</code>; aplikace nyní vrátí konkrétní požadavek na kontrolu zdrojové stránky a další krok pro agenta. Tato změna nemění tepelné rovnice.</p>'
    content+='<p><a href="frozen-regression/artifacts/http-mcp-e2e-release/verification.json">Všech 64 kontrol HTTP/MCP</a> · <a href="frozen-regression/artifacts/http-mcp-e2e-release/replay.json">Samostatná reprodukce čtyř ročních variant</a></p>'
    if (campaign/'software-regression-summary.json').exists():
        regression=load(campaign/'software-regression-summary.json')
        files['software_regression']=regression
        content+=f'<p>Regrese nad neměnnou kopií: {regression["passed"]} úspěšných, {regression["remaining_failures"]} neuzavřených softwarových kontrol; původní neúspěšné běhy zůstávají uložené. {html.escape(regression["note"])}</p>'
        content+='<p><a href="software-regression-summary.json">Úplný stav softwarové regrese</a></p>'
    content+='<h2>Co brání úplnému uzavření a jak to vyřešit</h2>'+table(['Oblast','Problém','Řešení'],notes)
    content+='<h2>Reprodukce a zdroje</h2><p><a href="verified-hourly-evidence.json">Nový ověřený numerický protokol</a> · <a href="public-calculation-v2/comparison.json">Srovnání veřejného domu a všechny odhady</a> · <a href="public-input-attribution/summary.json">Samostatné přepočty vlivu oprav</a></p><p><a href="https://github.com/EURAC-EEBgroup/pyBuildingEnergy">Veřejný řešič EURAC</a> · <a href="https://epb.center/document/demo-en-iso-52016-1/">Příklady EPB Center</a> · <a href="https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf">Autorské připomínky k současnému znění</a> · <a href="https://kcad.cz/cz/stavebni-fyzika/tepelna-technika-lt/energie-lt/">Oficiální omezení Energie LT</a></p><p class="small">Nebyly upravené původní normové vstupy, očekávání, starší uzavřené kampaně ani numerické jádro produkčního modulu. Starší srovnání syntetického modelu s DEKSOFT a Energií nelze vydávat za nový výpočet veřejného domu.</p></main></html>'
    (campaign/'verification.html').write_text(content)
    (campaign/'verification.json').write_text(json.dumps(files,ensure_ascii=False,indent=2)+'\n')
    return files


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--campaign',type=Path,required=True)
    a=p.parse_args();print(json.dumps(report(a.campaign.resolve()),ensure_ascii=False,indent=2))
