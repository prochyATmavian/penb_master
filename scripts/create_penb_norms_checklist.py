"""Author the user's preparation checklist; contains no standard full texts."""
from pathlib import Path
import json
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/pdf/Normy-k-priprave-PENB-2026-10-26.pdf'
CAT='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k='

PRIORITY=[
 ('ČSN 73 0540-4:2005','72542','České výpočtové metody a Uem; ověřit návaznost zeminy na deklarované hodnocení. Katalog neuvádí ukončení platnosti.'),
 ('ČSN EN 15316-3:2018','505871','Rozvody teplé vody, vytápění a chlazení; české národní poznámky, čerpadla a pomocná energie.'),
 ('ČSN EN ISO 52010-1:2022','515061','Převod klimatických dat, sluneční záření do rovin a české volby.'),
 ('ČSN EN ISO 52000-1:2018','506178','Hranice hodnocení, bilance, alokace a primární energie; také Opr. 1:2023, katalog 516448.'),
]
CONDITIONAL=[
 ('ČSN EN 15316-5:2026','522970','Podrobný model akumulace tepla a teplé vody; přejímá EN 15316-5:2025, účinnost od 1. 4. 2026.'),
 ('ČSN EN 16798-5-1:2020','511613','Podrobná vzduchotechnika: přívodní teplota, zpětné získávání tepla a ventilátory.'),
]
KEEP=[
 ('ČSN EN ISO 52016-1:2019','508210','Hodinová potřeba tepla/chladu, kapacity, vazby zón a šest zkoušek; také Opr. 1:2023, katalog 516447.'),
 ('ČSN EN ISO 13370:2019','508211','Zemina, suterény, periodické toky a virtuální hranice.'),
 ('ČSN 73 0540-2:2025','520674','Aktuální požadované a doporučené hodnoty U konstrukcí.'),
 ('ČSN 73 0331-1:2020','511032','České typické užívání, profily, geometrie a parametry soustav.'),
 ('ČSN EN ISO 6946:2020','510854','Odpory a prostup tepla stavebními konstrukcemi.'),
 ('ČSN EN 15316-1:2018','505869','Obecná bilance potřeb a účinností soustav.'),
 ('ČSN EN 15316-4-1:2020','509870','Výroba tepla a teplé vody spalovacími zdroji.'),
 ('ČSN EN 15316-4-2:2020','509871','Tepelná čerpadla, dílčí zatížení a cyklování.'),
 ('ČSN EN 16798-7:2021','513771','Průtoky větracího vzduchu a infiltrace.'),
 ('ČSN EN 15193-1+A1:2021','513061','Osvětlení, řízení a denní světlo.'),
]


def create():
    fonts=Path('/System/Library/Fonts/Supplemental')
    pdfmetrics.registerFont(TTFont('ListArial',str(fonts/'Arial.ttf')))
    pdfmetrics.registerFont(TTFont('ListArialBold',str(fonts/'Arial Bold.ttf')))
    pdfmetrics.registerFontFamily('ListArial',normal='ListArial',bold='ListArialBold')
    green=colors.HexColor('#244F43'); ink=colors.HexColor('#233A34')
    styles={
        'title':ParagraphStyle('title',fontName='ListArialBold',fontSize=23,leading=28,textColor=green,spaceAfter=12),
        'heading':ParagraphStyle('heading',fontName='ListArialBold',fontSize=13,leading=17,textColor=green,spaceBefore=12,spaceAfter=8),
        'body':ParagraphStyle('body',fontName='ListArial',fontSize=10,leading=14,textColor=ink,spaceAfter=8),
        'cell':ParagraphStyle('cell',fontName='ListArial',fontSize=9.3,leading=12.5,textColor=ink),
        'head':ParagraphStyle('head',fontName='ListArialBold',fontSize=9,leading=12,textColor=colors.white),
        'small':ParagraphStyle('small',fontName='ListArial',fontSize=8.4,leading=11.5,textColor=colors.HexColor('#526960')),
    }
    p=lambda text,kind='body':Paragraph(text,styles[kind])
    width=A4[0]-88
    def table(rows):
        data=[[p('Norma / vydání','head'),p('Katalog ČAS','head'),p('K čemu ji potřebujeme','head')]]
        for norm,number,why in rows:
            if number=='506178':
                why=why.replace('katalog 516448',f'<link href="{CAT}516448" color="#21614D">katalog 516448</link>')
            if number=='508210':
                why=why.replace('katalog 516447',f'<link href="{CAT}516447" color="#21614D">katalog 516447</link>')
            data.append([p('<b>'+norm+'</b>','cell'),p(f'<link href="{CAT}{number}" color="#21614D">{number}</link>','cell'),p(why,'cell')])
        t=Table(data,colWidths=[width*.32,width*.14,width*.54],repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,0),green),('VALIGN',(0,0),(-1,-1),'TOP'),
            ('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),
            ('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7),
            ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.HexColor('#F0F5EF'),colors.white]),
            ('LINEBELOW',(0,0),(-1,-1),.35,colors.HexColor('#CED9D1'))]))
        return t
    story=[p('Normy k přípravě pro PENB','title'),p('Pracovní seznam pro dokončení ověření modulu RE:BUILD | stav k 26. 10. 2026','small'),Spacer(1,12),
        p('<b>ISO 13789 už je dodaná:</b> soubor <b>ISO_13789.pdf</b> obsahuje čitelné fotografie ČSN EN ISO 13789:2019, katalog <link href="'+CAT+'507363" color="#21614D">507363</link>; pořadí stránek je obrácené a při čtení je zohledňujeme.'),
        p('1. Připravit přednostně','heading'),table(PRIORITY),
        p('2. Připravit pro příslušné rozšíření','heading'),table(CONDITIONAL),
        Spacer(1,9),p('<b>Akumulace:</b> použít vydání 2026 / katalog 522970; vydání 2019 / katalog 507304 bylo nahrazeno. Podrobná norma není další podmínkou prostého použití doložených pohotovostních ztrát zásobníku.','small'),
        p('<b>Rozsah:</b> připravit celé platné vydání včetně národní předmluvy, příloh a uvedených oprav; nejde o seznam nových nákupů a můžete využít již zaplacený přístup.','small'),
        PageBreak(),p('Další texty ponechat dostupné','title'),
        p('U následujících norem už proběhlo čtení vybraných článků; nejde o nově chybějící nákupy ani o tvrzení, že už bylo ověřeno celé jejich použití.'),table(KEEP),
        p('Volitelný výklad k hodinovým zkouškám','heading'),
        p('<b>TNI CEN ISO/TR 52016-2:2020</b>, katalog <link href="'+CAT+'508947" color="#21614D">508947</link> (ISO/TR 2017): vysvětlení a zdůvodnění metody; tato technická zpráva nenahrazuje výpočtovou ČSN EN ISO 52016-1.','small'),
        p('Zdroje: odkazy katalogových čísel vedou přímo do oficiálního katalogu ČAS; seznam vychází z aktuálního registru modulu a kontroly dosavadních čtení. Další normy pro zvláštní technologie se vybírají podle skutečně použité výpočtové metody.','small')]
    OUT.parent.mkdir(parents=True,exist_ok=True)
    def footer(canvas,doc):
        canvas.setStrokeColor(colors.HexColor('#CED9D1'));canvas.line(44,36,A4[0]-44,36)
        canvas.setFont('ListArial',8);canvas.setFillColor(colors.HexColor('#526960'))
        canvas.drawString(44,24,'RE:BUILD | seznam podkladů, nikoli obsah technických norem')
        canvas.drawRightString(A4[0]-44,24,str(doc.page))
    SimpleDocTemplate(str(OUT),pagesize=A4,leftMargin=44,rightMargin=44,topMargin=40,bottomMargin=48,
        title='Normy k přípravě pro PENB',author='RE:BUILD',pageCompression=1).build(story,onFirstPage=footer,onLaterPages=footer)
    print(json.dumps(dict(output=str(OUT),priority=len(PRIORITY),conditional=len(CONDITIONAL),already_partly_read=len(KEEP),received='ISO13789:2019'),ensure_ascii=False))


if __name__=='__main__':create()
