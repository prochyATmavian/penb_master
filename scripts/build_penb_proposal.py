"""Typeset the PENB project proposal as a restrained academic manuscript."""
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'output/pdf/REBUILD_PENB_proposal_2026-11-01.pdf'
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
FONT = Path('/System/Library/Fonts/Supplemental')
for name, filename in [
    ('ProposalSerif', 'Times New Roman.ttf'),
    ('ProposalSerifBold', 'Times New Roman Bold.ttf'),
    ('ProposalSerifItalic', 'Times New Roman Italic.ttf'),
    ('ProposalSerifBoldItalic', 'Times New Roman Bold Italic.ttf'),
]:
    pdfmetrics.registerFont(TTFont(name, str(FONT / filename)))
pdfmetrics.registerFontFamily('ProposalSerif', normal='ProposalSerif', bold='ProposalSerifBold', italic='ProposalSerifItalic', boldItalic='ProposalSerifBoldItalic')
W, H = 595.276, 841.89
MARGIN = 68
WIDTH = W - 2 * MARGIN
INK = colors.HexColor('#141414')
GRAY = colors.HexColor('#555555')
body = ParagraphStyle('Body', fontName='ProposalSerif', fontSize=11.2, leading=14.7, alignment=TA_JUSTIFY, textColor=INK, spaceAfter=7, allowWidows=0, allowOrphans=0, splitLongWords=False)
styles = {
    'body': body,
    'title': ParagraphStyle('Title', parent=body, fontName='ProposalSerifBold', fontSize=17.5, leading=21, alignment=TA_CENTER, spaceAfter=9),
    'subtitle': ParagraphStyle('Subtitle', parent=body, fontName='ProposalSerifItalic', fontSize=11.5, leading=15, alignment=TA_CENTER, spaceAfter=13),
    'meta': ParagraphStyle('Meta', parent=body, fontSize=10.5, leading=13.5, alignment=TA_CENTER, spaceAfter=15),
    'abstract': ParagraphStyle('Abstract', parent=body, fontSize=10.3, leading=13.3, leftIndent=16, rightIndent=16, spaceAfter=13),
    'heading': ParagraphStyle('Heading', parent=body, fontName='ProposalSerifBold', fontSize=12, leading=15, alignment=TA_LEFT, spaceBefore=11, spaceAfter=7, keepWithNext=True),
    'subheading': ParagraphStyle('Subheading', parent=body, fontName='ProposalSerifItalic', fontSize=11.2, leading=14, alignment=TA_LEFT, spaceBefore=6, spaceAfter=5, keepWithNext=True),
    'measure': ParagraphStyle('Measure', parent=body, leftIndent=13, firstLineIndent=-13, fontSize=10.8, leading=14.1, spaceAfter=6),
    'equation': ParagraphStyle('Equation', parent=body, alignment=TA_CENTER, fontSize=11.2, leading=18, spaceBefore=2, spaceAfter=8),
    'reference': ParagraphStyle('Reference', parent=body, alignment=TA_LEFT, leftIndent=17, firstLineIndent=-17, fontSize=9.5, leading=12, spaceAfter=6),
}

def decorations(c, doc):
    c.saveState()
    c.setTitle('Automatizované zpracování průkazu energetické náročnosti budovy')
    c.setAuthor('Projekt RE:BUILD')
    c.setSubject('Projektový návrh a metodika pilotní případové studie')
    if doc.page > 1:
        c.setFont('ProposalSerifItalic', 9)
        c.setFillColor(GRAY)
        c.drawString(MARGIN, H - 39, 'RE:BUILD: návrh nástroje pro zpracování PENB')
        c.setStrokeColor(colors.HexColor('#AAAAAA'))
        c.setLineWidth(0.35)
        c.line(MARGIN, H - 46, W - MARGIN, H - 46)
    c.setFont('ProposalSerif', 10)
    c.setFillColor(INK)
    c.drawCentredString(W / 2, 34, str(doc.page))
    c.restoreState()

class ProposalDoc(BaseDocTemplate):
    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name == 'Heading':
            title = flowable.getPlainText()
            key = f'section-{self.page}-{len(self.canv._doc.idToObject)}'
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(title, key, level=0)

doc = ProposalDoc(str(OUTPUT), pagesize=(W, H), leftMargin=MARGIN, rightMargin=MARGIN, topMargin=65, bottomMargin=60, pageCompression=1)
doc.addPageTemplates(PageTemplate(id='Manuscript', frames=[Frame(MARGIN, 60, WIDTH, H - 125, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=decorations))
story = []
def p(text, style='body'):
    story.append(Paragraph(text, styles[style]))
def heading(number, text):
    p(f'{number}  {text}', 'heading')

p('Automatizované zpracování průkazu<br/>energetické náročnosti budovy', 'title')
p('Návrh řešení a metodiky pilotního ověření', 'subtitle')
p('Projekt RE:BUILD<br/>1. listopadu 2026', 'meta')
p('<b>Abstrakt.</b> Návrh se zabývá automatizací zpracování průkazu energetické náročnosti budovy (PENB) z odborně připravených dat. Cílovým uživatelem je energetický specialista, který údaje zadává do výpočtového programu a odpovídá za jejich posouzení. Navrhovaný nástroj má omezit ruční přepis, zachovat dohledatelnost vstupů a sestavit výpočet i dokument ke kontrole. Proveditelnost a časový přínos budou ověřeny případovou studií s jedním specialistou a jednou budovou. Studie zahrne porovnání výpočtů, úplnosti dokumentu a aktivního času zpracování.', 'abstract')
heading(1, 'Cílový uživatel')
p('Primárním uživatelem je energetický specialista nebo menší kancelář, která opakovaně zpracovává PENB. První ověření se zaměří na specialistu zpracovávajícího jednodušší rodinné domy. Jeho úkolem je převést doložené údaje o budově do správného výpočtu a úplného průkazu. Vlastník nebo projektant poskytuje podklady a přebírá výstup; samotný nástroj bude používat specialista.')
heading(2, 'Vymezení problému')
p('Zpracování PENB zahrnuje převzetí podkladů, jejich posouzení, zadání do výpočtového programu a přípravu dokumentu. Veřejně popsané postupy uvádějí také sběr dokumentace a prohlídku budovy [2]. Tento projekt se soustředí na fázi, ve které jsou již údaje připravené extraktorem nebo specialistou.')
p('I v této fázi je nutné přiřadit konstrukce a technické soustavy k zónám, ověřit jednotky a vazby, přepočítat varianty a zkontrolovat úplnost výstupu. Změna podkladů se musí promítnout do všech navazujících výsledků. Pracovní hypotézou je, že automatizace těchto úkonů sníží časovou náročnost při zachování odborné kontroly. Rozsah této úspory dosud nebyl empiricky stanoven.')
heading(3, 'Význam a cíl řešení')
p('PENB tvoří protokol a grafická část; jeho zpracování náleží oprávněnému energetickému specialistovi [1]. Cílem projektu je vytvořit nástroj, který z připravených dat sestaví dohledatelný výpočet a úplný nepodepsaný návrh průkazu k odbornému převzetí. Očekávaný přínos spočívá v omezení přepisu a oprav, přehlednější kontrole podkladů a snazší reprodukci výsledku. Odpovědnost specialisty za posouzení vstupů a výstupu zůstává součástí procesu.')
story.append(PageBreak())

heading(4, 'Minimální řešení a rozsah pilotní studie')
p('Pilot bude proveden s <b>jedním energetickým specialistou a jedním konkrétním případem</b>. Pro první ověření bude zvolen existující rodinný dům hodnocený pro prodej nebo pronájem, s jednou tepelnou zónou, plynovým vytápěním a přípravou teplé vody, přirozeným větráním, bez chlazení a fotovoltaiky. Podmínkou je úplné a odborně potvrzené zadání. Takto vymezený případ umožní ověřit celý postup při omezeném počtu výpočtových větví.')
p('4.1  Vstupní podklady', 'subheading')
p('Nástroj převezme identifikační údaje a účel hodnocení, geometrii a energeticky vztažnou plochu, zóny a jejich vazby, konstrukce a otvory, parametry technických soustav a podklady pro doporučená opatření. Každý použitý vstup bude spojen se zdrojem nebo s doloženou normovou výchozí volbou. Neznámé hodnoty budou výslovně označeny; jejich doplnění nebude nahrazeno automatickým zadáním nuly.')
p('4.2  Postup zpracování', 'subheading')
p('Specialista nahraje připravené zadání do našeho nástroje. Systém ověří úplnost a konzistenci údajů a vrátí konkrétní požadavky na doplnění. Odliší chybějící údaj o budově, nepodporovanou výpočtovou metodu a chybu programu. Po vyřešení upozornění specialista potvrdí zadání a spustí výpočet.')
p('Výpočet zahrne hodnocenou a příslušnou referenční budovu, energetické ukazatele a požadované posouzení doporučených opatření a alternativních systémů. Zpracování proběhne v našem výpočtovém jádře; DEKSOFT a Energie budou sloužit jako srovnávací nástroje. Zachována bude verze zadání, použité výpočtové volby i vazba výsledků na podklady.')
p('4.3  Výstup a odborné převzetí', 'subheading')
p('Výstupem bude úplný nepodepsaný návrh PENB, obsahující protokol a grafickou část, a oddělený přehled vstupů, výpočtových voleb a upozornění. Specialista zkontroluje správnost údajů, přiměřenost zvolených metod a výsledný dokument. Úřední evidence a podpis budou dokončeny při odborném převzetí. Automatické podání do ENEX není předmětem pilotu.')
p('4.4  Hranice řešení', 'subheading')
p('Pilot předpokládá připravená data od extraktoru nebo specialisty. Automatické čtení libovolné projektové dokumentace, rekonstrukce 3D modelu z fotografií, měření skutečné spotřeby a řízení budovy jsou navazující témata. Vývojový prototyp již obsahuje dílčí ověřené části; úplná normová správnost obecného modulu dosud nebyla prokázána. Úspěch tohoto pilotu bude vypovídat o zvoleném případu a jeho výpočtovém rozsahu.')
story.append(PageBreak())

heading(5, 'Metodika ověření a kritéria úspěchu')
p('Studie porovná zpracování téhož případu běžným výpočtovým programem a navrhovaným nástrojem. V obou postupech budou použita totožná vstupní data, účel hodnocení a normové volby. Před zkouškou budou zaznamenány verze programů a uzavřená verze zadání. Podle rozhovoru a pozorování bude popsán současný pracovní postup specialisty.')
p('<b>a) Časová náročnost.</b> Změří se aktivní čas od připravených dat po návrh schválený specialistou ke konečnému převzetí. Samostatně se zaznamená zadávání, kontrola a opravy; sběr podkladů bude evidován odděleně. Relativní úspora se vyjádří vztahem:', 'measure')
p('<i>u</i> = (<i>t</i><sub>běžný</sub> - <i>t</i><sub>nástroj</sub>) / <i>t</i><sub>běžný</sub> × 100 %.', 'equation')
p('Navrženým cílem je alespoň 50% snížení aktivního času v tomto případu. Jde o kritérium pilotu, nikoli o dosud naměřený výsledek. Součástí záznamu bude pořadí zpracování a vliv znalosti zadání při druhém průchodu.')
p('<b>b) Výpočtová správnost.</b> Použité metody musí splnit příslušné normové zkoušky. Srovnání s DEKSOFTem zahrne hodnocenou i referenční budovu a mezivýsledky soustav. Energie bude využita v rozsahu dostupné licence. Tolerance budou stanoveny před zkouškou podle normových kritérií a přesnosti příslušné veličiny. Podmínkou přijetí je vysvětlení všech rozdílů nad těmito tolerancemi; rozhodující je normový postup.', 'measure')
p('<b>c) Použitelnost dokumentu.</b> Specialista provede závěrečnou kontrolu správnosti čísel, úplnosti povinných položek a čitelnosti PDF. Výstup bude přijat pouze bez kritických chyb a bez chybějících povinných položek pro daný účel hodnocení.', 'measure')
p('<b>d) Dohledatelnost a reprodukovatelnost.</b> Každý použitý vstup musí mít doložený původ nebo normovou volbu. Opakovaný výpočet stejné verze zadání musí vrátit stejný výsledek. Záměrným vynecháním údaje se ověří, že systém upozorní na neúplnost a neprovede tichou náhradu.', 'measure')
p('<b>e) Samostatné použití.</b> Specialista dokončí případ bez zásahu vývojáře a následně uvede, zda by nástroj použil na další zakázce. Zaznamenají se nejasnosti, potřebné opravy a důvody případného odmítnutí.', 'measure')
p('Pilot ověří proveditelnost a přínos v jedné konkrétní situaci. Z jediného účastníka a případu nelze odvodit reprezentativní úsporu času ani obecnou použitelnost na všechny budovy. Rozšíření rozsahu bude podmíněno splněním výpočtových a dokumentových kritérií a následným ověřením dalších výpočtových větví.')
p('Literatura', 'heading')
p('[1] MINISTERSTVO PRŮMYSLU A OBCHODU. <i>Průkaz energetické náročnosti budovy.</i> Online. 17. 10. 2023. Dostupné z: <link href="https://mpo.gov.cz/cz/energetika/uspory-energie/uspory-v-praxi/prukaz-energeticke-narocnosti-budov/prukaz-energeticke-narocnosti-budovy--277417/" color="#141414"><u>mpo.gov.cz</u></link>. [cit. 2026-11-01].', 'reference')
p('[2] CENERG. <i>Jak postupujeme: proces zpracování PENB.</i> Online. Dostupné z: <link href="https://penb.cenerg.cz/proces" color="#141414"><u>penb.cenerg.cz/proces</u></link>. [cit. 2026-11-01]. Veřejný popis procesu jednoho poskytovatele; nejde o reprezentativní výzkum trhu.', 'reference')
doc.build(story)
print(OUTPUT)
