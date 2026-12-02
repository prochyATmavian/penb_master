"""Prepare reviewable source enrichment; never edit project geometry or apply inputs."""
import json
from pathlib import Path
from backend import source_data as sd
from backend.models import Document

OUT=Path('artifacts/gym-vitezna-plan-extraction-2026-11-12')
DOC=Document.model_validate_json((OUT/'project-before.json').read_text())
DESCRIPTION='f853d7d3-38b1-4ff8-8505-a82ff3dfbcd4'
def source(asset=DESCRIPTION,page=1,locator='Popis budovy a provozní údaje'):
    return dict(asset_id=asset,page=page,locator=locator,method='visual')

# Keep prior machine values, mappings and provenance intact. These are display fields.
DISPLAY={
 'reference-area':('building','Energeticky vztažná plocha','6 229 m² · historický údaj pro celý areál','Nepřebírat jako výměru samotné hlavní školy; nejprve sjednotit rozsah.'),
 'heated-volume':('building','Objem vytápěné části','22 289 m³ · historický údaj pro celý areál','Porovnat pouze s modelem stejného rozsahu; nejde o doložený čistý objem vzduchu.'),
 'occupancy-students':('operation','Počet žáků v popisu','650 žáků · historický provozní údaj','Ověřit aktuální provoz. Není to automaticky normová obsazenost každé místnosti.'),
 'occupancy-staff':('operation','Počet pracovníků v popisu','102 pracovníků · historický údaj','Ověřit aktuální provoz a rozdělení do částí budovy.'),
 'classrooms':('operation','Počet učeben v popisu','36 učeben','Porovnat s půdorysy; údaj není úplným soupisem všech místností.'),
 'storeys':('building','Podlažnost obou objektů','Škola: 1 PP + 4 NP; tělocvična: 1 PP + 3 NP','Kontrolovat školu a sportovní křídlo zvlášť.'),
 'structure':('constructions','Nosná konstrukce','Železobetonový skelet s výplňovým zdivem','Doplnit konkrétní výplň, tloušťky a zateplení; tento obecný popis není skladba stěny.'),
 'facade-history':('constructions','Starší popis zateplení fasády','ETICS z roku 1993, popsaná delaminace a plánovaná oprava','Pro dnešní stav ověřit skladbu po rekonstrukci 2020.'),
 'glazing':('openings','Zasklení podle popisu','Izolační dvojsklo','Doplnit typy rámů, Uw celého okna a solární faktor g; dvojsklo tyto hodnoty neurčuje.'),
 'thermal-bridge-observation':('constructions','Popsaná kondenzace v tělocvičně','Zimní kondenzace u fasádních průvlaků','Při prohlídce ověřit současný stav; popis neurčuje číselný tepelný most.'),
 'boiler-total':('systems','Výkon kotelny v historickém popisu','430 kW','Ověřit skutečně osazené zařízení, účinnost a regulaci; navazující text uvádí návrh rekonstrukce.'),
 'boiler-design':('systems','Navržené kotle','2 × Brötje SGB 215, po 215 kW','Návrh není doklad skutečného provedení. Vyfotit současné štítky.'),
 'tank-count':('systems','Počet zásobníků teplé vody','2 nepřímo ohřívané zásobníky','Zjistit objem, typ, tepelné ztráty a zapojení cirkulace.'),
 'collector-area':('systems','Plocha solárních termických kolektorů','8 m² · solární ohřev vody','Ověřit kolektory, orientaci, sklon a zapojení; nejde o fotovoltaiku.'),
 'kitchen-ahu':('systems','Vzduchotechnika kuchyně','Kuchyň má mechanické větrání','Doplnit průtoky, příkony, zpětné získávání tepla a provozní dobu.'),
 'gas-metering':('operation','Popsané plynoměry','Samostatně kuchyň, laboratoře a kotelna','Ověřit, které odběry zahrnuje návrh monitoringu; jeho počet měřidel může mít užší rozsah.'),
 'gas-2014':('operation','Spotřeba plynu 2014','542,6 MWh/rok · součet uvedený ve zdroji','Historie celého areálu, nikoli normový výpočet. Rozdíl 0,1 MWh proti dílčím hodnotám může být zaokrouhlení.'),
 'gas-2015':('operation','Spotřeba plynu 2015','493,2 MWh/rok · celý areál','Pro srovnání se současností získat aktuální odběry a stejnou hranici bilance.'),
 'electricity-2014':('operation','Spotřeba elektřiny 2014','146,2 MWh/rok · součet uvedený ve zdroji','Dílčí hodnoty se liší o 0,1 MWh; uchovat původní údaje. Historická spotřeba nenahrazuje příkony zařízení.'),
 'electricity-2015':('operation','Spotřeba elektřiny 2015','141,3 MWh/rok · celý areál','Pro srovnání získat aktuální odběry a rozsah měření.'),
 'water-history':('operation','Historická spotřeba vody','2014: 3 573 m³; 2015: 2 621 m³','Jde o celkovou vodu, nikoli samostatnou potřebu teplé vody.'),
 'metering-plan':('other','Návrh monitoringu','Datový koncentrátor, impulzní odečty, venkovní teplota','Rozlišit návrh čidel od skutečně instalovaných technických systémů.'),
 'metering-table':('other','Rozsah souhrnné tabulky měřidel','Gymnáziu patří řádek 2; ostatní řádky jsou jiné budovy','Nezapočítávat další budovy do gymnázia.'),
 'legend':('other','Význam značky TCO₂Rh','Kombinovaný snímač teploty, vlhkosti a CO₂','Legenda popisuje měřidla a čidla. Není to legenda materiálů konstrukcí.'),
 'caretaker-flat':('operation','Byt školníka','1. NP, místnost č. 41','Ověřit aktuální užívání a oddělit jej při návrhu zón od učeben.'),
 'old-penb-date':('building','Datum staršího PENB','23. 6. 2014','Historický podklad před pozdější rekonstrukcí, ne potvrzení dnešního stavu.'),
 'old-envelope-area':('geometry','Plocha obálky ve starším PENB','6 418 m² · historicky celý areál','Porovnávat pouze stejný rozsah a stav; nepřevzít jako novou výměru hlavní školy.'),
 'old-shape':('geometry','Objemový faktor ve starším PENB','A/V = 0,29 m²/m³','Historický souhrnný ukazatel, nikoli rozměr konkrétní konstrukce.'),
 'old-indicators':('operation','Výsledek staršího PENB','Dodaná energie 413 MWh/rok; neobnovitelná primární 598,7 MWh/rok; obě třída C','Nevydávat za nový výpočet po rekonstrukci.'),
 'old-uem':('constructions','Průměrné U obálky ve starším PENB','Uem = 0,69 W/(m²·K) · rok 2014','Průměr celé obálky nelze přidělit každé stěně, oknu nebo střeše.'),
 'old-services':('systems','Dílčí energie ve starším PENB','Vytápění 235,8; větrání 2,1; TV 102,7; osvětlení 72,4 MWh/rok','Historické výsledky neobsahují všechny vstupní parametry zařízení.'),
 'old-carriers':('operation','Energonositele ve starším PENB','Plyn 331,17; elektřina 78,14; solární teplo 3,65 MWh/rok','Historický výpočet; nezaměňovat se skutečnými účty 2014/2015.'),
 'retrofit-2020':('constructions','Doložená rekonstrukce pláště 2020','Dokončeno v květnu 2020, kolaudace 18. 6. 2020','Výroční zpráva je další veřejný podklad. Pro dnešek potřebujeme výsledné provedení, ne jen starý popis.'),
 'sport-uses':('operation','Využití sportovního křídla','Dvě tělocvičny, lezecká stěna a posilovna','Zohlednit rozdílný provoz a požadované vnitřní prostředí.'),
 'public-facade':('geometry','Co zachycuje veřejná fotografie','Hlavní průčelí a část štítu školy','Jeden pohled nestačí pro ověření všech oken, zadní fasády ani celého areálu.'),
}
for i,name in enumerate(['Škola 1. PP','Kotelna a suterén sportovního křídla','Škola 1. NP','Škola 2. NP','Škola 3. NP','Škola 4. NP']):
    DISPLAY['plan-'+str(i)]=('geometry','Dostupný půdorys · '+name,'Měřítko 1 : 100 · '+('09/2018' if i<3 else '02/2019'),'Výkres měření a čidel s architektonickým podkladem; porovnat přepis s originálem. '+('Nadzemní sportovní křídlo je oříznuté.' if i>=2 else 'Tento list nenahrazuje řez.'))

facts=[]
for old in DOC.source_data['facts']:
    f=sd.Fact.model_validate({k:v for k,v in old.items() if k in sd.Fact.model_fields}).model_dump(mode='json')
    category,label,display,action=DISPLAY[f['id']]
    f.update(category=category,label=label,display_value=display,next_action=action);facts.append(f)

def add(id_,label,category,subject,action,note,refs=None,status='missing',value=None,display='',unit='popis'):
    facts.append(dict(id=id_,label=label,category=category,subject=subject,property=id_.replace('-','_'),status=status,value=value,unit=unit,state='existing',
        source_refs=refs or [],scope='unassigned',disposition='defer',targets=[],element_ids=[],note=note,next_action=action,display_value=display))

add('wall-assembly-current','Skladba a tloušťky obvodových stěn','constructions','Fasády školy a sportovního křídla',
    'Získat dokumentaci rekonstrukce; bez ní specialista zaznamená odborný odhad skladby.',
    'Uživatel dne 12. 11. 2026 potvrdil, že má jen tento obecný popis. Ten uvádí skelet, výplňové zdivo a ETICS, nikoli vrstvy a jejich tloušťky. Skryté vrstvy nedoplňujeme smyšlenými čísly.',[source()])
add('wall-u-current','U jednotlivých typů stěn','constructions','Obvodové stěny',
    'Specialista stanoví U z doložené skladby nebo označeného odborného odhadu.',
    'Dodané dokumenty neuvádějí U stěn. Uem ze starého PENB je průměr celé obálky a nelze ho dosadit za U konkrétní stěny.',[source()],unit='W/(m2K)')
add('roof-assembly-current','Skladba a U střechy','constructions','Střecha školy a sportovního křídla',
    'Doložit provedení střechy a izolaci; specialista stanoví odpovídající U.',
    'V dodaných osmi PDF není řez skladbou střechy ani její tepelný parametr. Tvar a rozměry se ověřují samostatně.',[source()])
add('ground-floor-assembly','Skladba a U podlah u zeminy','constructions','Podlahy suterénů',
    'Zjistit provedení podlah a izolace; při nedostatku dokladů zadá specialista označený odhad.',
    'Půdorysy zachycují dispozici suterénu, ne vrstvy podlah, zeminu a okrajové podmínky pro jejich výpočet.',[source('816539f3-7792-4f45-a36e-1be295415700',1,'Půdorys školy 1. PP')])
add('underground-wall-assembly','Konstrukce stěn pod terénem','constructions','Obvod suterénu školy a kotelny',
    'Na místě zaznamenat zapuštění vůči terénu a dostupné známky izolace; U doplní specialista.',
    'Dokumenty nevymezují úplné výšky stěn v zemině ani jejich tepelnou skladbu.',[source('816539f3-7792-4f45-a36e-1be295415700',1,'Vnější obvod 1. PP')])
add('internal-floor-assembly','Skladba mezistropů a vnitřních hranic','constructions','Mezistropy a konstrukce mezi různými provozy',
    'Zjistit skladbu tam, kde konstrukce odděluje různě vytápěné nebo nevytápěné části.',
    'Rozdíl podlažních úrovní neurčuje tloušťku stropu ani jeho U. Vnitřní hranice musí navazovat na skutečné teplotní zóny.',[source()])
add('windows-thermal','Uw a g jednotlivých typů oken','openings','Okna školy i sportovního křídla',
    'Vyfotit typ rámu, distanční rámeček a případný štítek; specialista přiřadí doložené nebo odhadované Uw a g.',
    'Doloženo je izolační dvojsklo, nikoli vlastnosti celého okna, solární faktor a přiřazení jednotlivých typů k fasádám.',[source()])
add('doors-thermal','Ud a provedení vnějších dveří','openings','Vstupy a ostatní venkovní dveře',
    'Nafotit a rozdělit venkovní dveře podle provedení; doplnit rozměry a Ud.',
    'Půdorysné značky dveří nedokládají tepelný parametr a přesné provedení výplně.',[source('447c345c-0cb9-4a1a-ba97-e26919f24faf',1,'Vstupy v půdorysu 1. NP')])
add('opening-vertical-dimensions','Výšky oken, parapetů a dveří','openings','Výplně v půdorysech',
    'Změřit jeden otvor od každého typu včetně parapetu; označit jeho polohu v půdorysu a fotografii.',
    'V dodaných souborech není řez ani pohled s úplným přiřazením svislých rozměrů otvorů. Půdorys sám nezaručuje výšku; pracovní hodnoty v modelu nejsou doložené.',[source('40357d5d-9590-4218-b774-9131358326fa',1,'Fasádní okna v půdorysu 2. NP')])
add('missing-sections-roof','Řezy, suterén a výška posledního podlaží','geometry','Svislé rozměry obou objektů',
    'Získat řez a půdorys střech; jinak zaměřit suterén, světlé výšky, stropy a horní hranu budovy.',
    'Na nadzemních školních plánech jsou výškové úrovně +3,10, +6,80, +10,50 a +14,20. Ty nedokládají všechny světlé výšky, suterén ani výšku nad 4. NP.',[source('d85d7e4e-5a04-401a-8c77-3c5b316b0d5f',1,'Půdorys 4. NP a výšková značka +14,20')])
add('sport-wing-plans','Úplná nadzemní podlaží sportovního křídla','geometry','Tělocvičny a navazující provozy',
    'Pro model celého areálu získat celé půdorysy 1.–3. NP sportovního křídla, případně je zaměřit.',
    'Kotelna v 1. PP je dodaná. Nadzemní školní listy pokračování sportovního křídla ořezávají; úplnou sportovní budovu z nich nepotvrdíme.',[source('447c345c-0cb9-4a1a-ba97-e26919f24faf',1,'Oříznuté napojení sportovního křídla')])
add('heated-boundaries','Které části se vytápějí','operation','Suterény, byt školníka, kuchyň a sport',
    'Správce označí vytápěné a nevytápěné místnosti a skutečné využití bytu, kuchyně a tělocvičen.',
    'Názvy místností neurčují jejich teplotu ani provoz. Oddělení vytápěných prostor ovlivní, které konstrukce patří do obálky.',[source('447c345c-0cb9-4a1a-ba97-e26919f24faf',1,'Dispozice včetně bytu školníka č. 41')])
add('current-heating','Skutečná kotelna, účinnost a regulace','systems','Kotelna pod sportovním křídlem',
    'Vyfotit štítky současných kotlů, čerpadel a regulace; získat schéma otopných okruhů.',
    'Historický popis kolem roku 2016 obsahuje návrh kotlů 2 × 215 kW. Bez dokladu realizace nepotvrzuje dnešní osazení a účinnosti.',[source(page=2,locator='Zemní plyn a návrh rekonstrukce kotelny')])
add('dhw-details','Objemy zásobníků a ztráty rozvodu TV','systems','Příprava teplé vody',
    'Vyfotit oba zásobníky a cirkulaci; získat objemy, izolace a zapojení.',
    'Počet dvou zásobníků je známý. Jejich objemy, tepelné ztráty a časový režim cirkulace v podkladu nejsou.',[source(page=2,locator='Popis přípravy teplé vody')])
add('solar-details','Parametry a zapojení solárního ohřevu','systems','Solární termické kolektory',
    'Ověřit typ kolektorů, sklon, azimut, zastínění a zapojení do ohřevu vody.',
    'Známá plocha 8 m² sama nestačí k určení solárního zisku a soustavy.',[source(page=2,locator='Kolektory 8 m² v odstavci Zemní plyn')])
add('ahu-details','Parametry větrání a rekuperace','systems','Kuchyň a případné další větrané části',
    'Sepsat jednotky, větrané místnosti, průtoky, příkony, rekuperaci a provozní dobu.',
    'Mechanické větrání kuchyně je doložené. Čidla CO₂ v dalších místnostech sama nepotvrzují existenci mechanického větrání či rekuperace.',[source(page=3,locator='Elektrická energie a technologie kuchyně')])
add('lighting-details','Osvětlení a jeho řízení','systems','Učebny, chodby, sport a ostatní místnosti',
    'Zaznamenat typy a příkony svítidel, počty a řízení v jednotlivých částech.',
    'Roční odběr elektřiny a historická energie na osvětlení nenahrazují aktuální instalované příkony a řízení.',[source(page=3,locator='Tabulka spotřeby elektřiny')])
for id_,label,subject,action in [
 ('cooling-presence','Existence a parametry chlazení','Klimatizace a chlazené místnosti','Správce potvrdí, kde klimatizace je nebo není; vyfotit zařízení a štítky.'),
 ('humidity-presence','Aktivní úprava vlhkosti','Zvlhčování nebo odvlhčování','Ověřit existenci zařízení a jejich působnost; čidlo vlhkosti není úpravou vlhkosti.'),
 ('pv-presence','Existence fotovoltaiky','Střecha a elektrická instalace','Potvrdit existenci nebo absenci FVE; u instalované FVE získat parametry a zapojení.')]:
    add(id_,label,'systems',subject,action,'Dodaný popis neposkytuje průkaznou aktuální informaci. Neznámá existence se nesmí automaticky změnit na „není“.',[source(page=2,locator='Popsané zdroje a technologie; bez úplného současného soupisu')])
add('use-schedules','Aktuální provoz jednotlivých částí','operation','Výuka, sport, stravování a byt',
    'Správce doplní časy užívání, večerní pronájmy sportu a aktuální funkce místností.',
    'Historický počet žáků a zaměstnanců není hodinový provoz ani normový profil. Výběr normových předvoleb proběhne až ve výpočtové větvi.',[source()])
add('monitoring-boundary','Rozsah plynových měřidel v monitoringu','operation','Kuchyň, laboratoře a kotelna',
    'Správce označí, které odběry mají být sledované a jak je měřen plyn laboratoří.',
    'Popis spotřeb uvádí tři oddělené odběry; návrh monitoringu pracuje se dvěma plynoměry. Může jít o užší rozsah sledování, nikoli důkaz chyby nebo chybějícího fyzického měřidla.',[source(page=2,locator='Oddělení plynu kuchyň, laboratoře, kotelna'),source(page=5,locator='Navržený rozsah monitoringu')])

# Discrepancies are about time/scope, not invented contradictory measurements.
add('scope-reconciliation','Rozsah podkladů a modelu se liší','building','Celý areál × model hlavní školy',
    'Před porovnáním výměr určit stejný rozsah; při zahrnutí celého areálu doplnit sportovní křídlo.',
    'Historické souhrny 6 229 m² a 22 289 m³ zahrnují školu i tělocvičnu. Uložený model má zatím podlaží hlavní školy. Tato čísla proto nepotvrzují správnost jeho výměr.',
    [source()],status='conflict',value={'source_scope':'škola a sportovní křídlo','model_scope':'hlavní školní budova'},display='Podklady: celý areál. Model: hlavní školní budova.')
add('facade-state-reconciliation','Starý popis nepopisuje současnou fasádu','constructions','Obvodový plášť po rekonstrukci',
    'Pro současný stav doložit provedení rekonstrukce 2020 nebo nechat specialistu vytvořit označený odhad.',
    'Nejde o popření historického ETICS 1993. Starší popis plánuje opravu, zatímco výroční zpráva dokládá dokončení rekonstrukce v květnu 2020. Přenos staré skladby do dnešního stavu zůstává nevyřešený.',
    [source(),source('8a0bcca8-63e5-4c47-ac73-b899983db61f',2,'Oddíl I, bod 8: rekonstrukce dokončena v květnu 2020')],status='conflict',value={'old_description':'ETICS 1993, plán opravy','later_evidence':'rekonstrukce 2020'},display='Starší popis × pozdější realizovaná rekonstrukce 2020.')

add('building-address','Identifikace a adresa','building','Gymnázium Na Vítězné pláni',
    'Používat tutéž identifikaci při přiřazování dalších dokladů.',
    'Adresa je přímo v titulku dodaného obecného popisu.',[source(locator='Titulek a adresa budovy')],status='documented',value='Na Vítězné pláni 1160, Praha 4',display='Na Vítězné pláni 1160, Praha 4')
for story,level,asset in [(1,3.10,'447c345c-0cb9-4a1a-ba97-e26919f24faf'),(2,6.80,'40357d5d-9590-4218-b774-9131358326fa'),(3,10.50,'ae076e94-4cf2-4f6b-ba3a-b2171efe13e2'),(4,14.20,'d85d7e4e-5a04-401a-8c77-3c5b316b0d5f')]:
    add('floor-level-'+str(story),'Výšková úroveň '+str(story)+'. NP','geometry','Hlavní školní budova',
        'Přiřadit stejné nule výšek jako ostatní podlaží; nezaměňovat za světlou výšku.',
        'Převzato z vytištěné výškové značky půdorysu. Nejde o odhad. Rozdíl úrovní nadzemních podlaží je 3,70 m, ale tloušťka stropu tím není doložená.',
        [source(asset,1,'Výšková značka u schodiště +'+f'{level:.2f}'.replace('.',','))],status='documented',value=level,unit='m',display='+'+f'{level:.2f}'.replace('.',',')+' m · vytištěná výšková značka')

request=sd.Record(revision=DOC.revision,facts=facts)
# Validate locally against the exact retained snapshot before any API write.
out=sd.record(DOC,request)
assert out.rooms==DOC.rooms and out.settings==DOC.settings and out.penb==DOC.penb
assert {f['id']:f['value'] for f in DOC.source_data['facts']}=={f['id']:f['value'] for f in out.source_data['facts'] if f['id'] in {x['id'] for x in DOC.source_data['facts']}}
(OUT/'source-enrichment.json').write_text(json.dumps(request.model_dump(mode='json'),ensure_ascii=False,indent=2))
print(json.dumps({'facts':len(facts),'counts':{s:sum(f['status']==s for f in facts) for s in ['documented','missing','conflict']},'geometry_and_inputs_unchanged':True}))
