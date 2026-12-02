# Strukturovaný příjem podkladů pro PENB

První průchod znamená úplné prověření dodané sady a všech oblastí zadání,
nikoli první odpověď modelu. Výsledkem je trvalý registr nalezených hodnot,
rozporů a konkrétních mezer za celou budovu. Úplný rozbor může skončit
s chybějícími vstupy; ty jsou vyjmenované a mají další krok a odpovědnou roli.

## Postup v aplikaci

1. **Podklady:** společné nahrání a úplný rozbor celé sady.
2. **Kontrola budovy:** jediné spuštění přípravy 3D, materiálů, zón a soustav;
   potom výslovná lidská kontrola. Opravy jsou v rozbalených detailech.
3. **Doplnění údajů:** formulář ukládá dokončené odpovědi automaticky.
   Tlačítko **Zpracovat doplněné informace** předá odpovědi AI v jedné dávce
   a ukáže odhad, uplynulý čas a průběh. Odborné úkoly jsou v detailu.
4. **PENB:** přehled připravenosti a spuštění naší výpočtové pipeline.

Při příjmu se prohlédnou všechny oblasti už v prvním průchodu. Pozdější
obrazovky navazují na uložená zjištění; nezačínají jednotlivá témata od nuly.
Výpočtové volby a podmíněné větve se označí výslovně, včetně nevybraných metod.

## Převzetí Uw u oken

Je-li u konkrétního typu okna v podkladech uvedena hodnota **Uw**, převezmi ji
pro tento typ včetně odkazu na zdroj a považuj ji při příjmu podkladů za
vyplněný údaj. Otázku, zda se uvedené Uw vztahuje na celé okno nebo na rám,
z dotazníku vynech. Samostatně uvedené hodnoty **Uf** pro rám a **Ug** pro sklo
zachovej pod jejich původním označením. Pokud pro PENB chybí ještě jiný údaj,
například solární faktor zasklení **g**, použij dostupný výrobkový podklad
nebo níže uvedený typový odhad.

Chybějící **Uw** a **Ud** se v dotazníku nepíšou ručně. Pro okna použij
typ zasklení a materiál rámu, pro dveře a vrata vybrané provedení, materiál
a známé informace o zateplení. Chybějící hodnotu odvoď z doložených údajů
o výplni a geometrii nebo použij podložený typový odhad celé sestavy.
U vrat a nestandardních výplní zohledni rozměry a členění. Předpoklady
a původ hodnoty zapiš k odhadu.
[Typová Uw oken v tabulce 6e](https://files.bregroup.com/SAP/SAP%2010.2%20-%2021-04-2022.pdf#page=179)

## Zvýraznění prvků v dotazníku

U každé otázky na konkrétní stavební prvek zobraz přímo u otázky půdorys
příslušného podlaží nebo střechy a zvýrazni skutečnou polohu prvku. U otázky
na více prvků vyznač všechny dotčené prvky v odpovídajících půdorysech.
Uveď název zdrojového souboru a číslo strany. Pohledy, řezy, výpisy a
technické listy připoj jako doplňující podklady.

Pokud polohu prvku nelze ze zdrojů ověřit, pošli ji nejprve ke kontrole
modelu. Do otázky převezmi jednu srozumitelnou větu a odkaz na ověřené
umístění. Při zápisu rozboru použij `owner_plan_elements` a
`owner_references` s vyznačenými prvky.

## Uzavřené odpovědi

Před sestavením formuláře porovnej každé pole s celým registrem
podkladů pro stejný prvek, rozsah a hodnocený stav.

1. Doloženou hodnotu rovnou převezmi se zdrojem a stranou. Například
   z výpisu převezmi hliníková sekční vrata D1 a plné ocelové dveře D3
   včetně toho, že zateplení je neurčené.
2. Odvoditelné údaje, typové odhady a výrobkové hodnoty dohledatelné podle
   doloženého typu předej do modelování nebo odborného zpracování.
   Pokud zvolený typ řídí výpočet či další otázky, připoj jej s `documented_choice`
   a odkazy na zdrojová fakta. Tato pole se ve formuláři nezobrazí.
3. Zobraz pouze skutečně chybějící nebo rozpornou část. Sluč duplicitní
   otázky, u rozporu dolož alternativy a ukaž půdorys prvku. Přítomnost
   doložené soustavy se přebírá pro stav uvedený v podkladu.

Formulář zobrazí přímo pole pro každý chybějící údaj. Procenta se zadávají
jako číslo od 0 do 100. Číselné pole s více než pěti možnostmi přepni na
přímé zadání čísla a uveď jednotku a povolený rozsah podle dané veličiny.
Desetinná místa přijímej s čárkou nebo tečkou. Počet kusů vyžaduje celé
číslo. Při výběru z doložených hodnot rozporu zachovej jejich omezení.
Výběr ponech u čísel s nejvýše pěti možnostmi a u kategorií. U dokladových
údajů se rovnou volí soubor a strana.
Technické pole může přijmout volbu **Použít odhad**. Podrobnosti se zobrazí
podle předchozí volby.

Záznam odpovědi obsahuje identitu pole, konkrétní hodnotu a jednotku,
odkaz na zdrojovou stranu nebo výslovný požadavek na odhad. Analyzátor
používá tato strukturovaná pole při dalším zpracování. Chybějící solární
faktor běžné výplně se odhaduje z typu zasklení a materiál rámu slouží
k odhadu podílu prosklení. Typové předpoklady přebíráme z tabulek 6b a 6c.
Přednost mají doložené výrobkové hodnoty a podíl vypočtený z geometrie.
U nestandardních výplní je potřeba odpovídající výrobkový údaj nebo odborný
odhad. Úhlovou korekci řeší použitá výpočtová metoda.
[SAP 10.2, tabulky 6b a 6c](https://files.bregroup.com/SAP/SAP%2010.2%20-%2021-04-2022.pdf#page=178)

## Znění otázky a výběr v půdorysu

V jedné větě uveď, který údaj a ke kterému prvku chybí, kde nebo jak ho
zadavatel zjistí a k čemu ho PENB použije. Každé pole pojmenuj tak, aby
bylo jasné, co vybrat nebo zadat i při čtení samotného popisku. U výběru
souboru a strany v popisku popiš, co má být v dokladu vidět.

U stínění například napiš „Ve výkresu fasády nebo v technické zprávě
ověřte, u kterých vyznačených oken a prosklených dveří jsou žaluzie či
rolety, aby PENB zohlednil jejich vliv na teplo ze slunce.“ Pokud se ptáš, které konkrétní prvky mají stínění,
začni otázkou, zda má stínění alespoň jeden prvek. Po volbě **Ano**
zobraz všechny dotčené půdorysy a nech zadavatele vybrat konkrétní prvky
kliknutím na jejich značky. Každý výskyt stejného typu musí jít vybrat
samostatně. Ulož soubor, stranu, značku a polohu každého vybraného prvku.
V auditu pro takové pole použij dataset `plan_elements`.

Pokud je u dokladového pole povolen odhad, nabídni ve stejném výběru jako
soubory také **V podkladech není (použít odhad)**. Tato volba uloží požadavek
na odhad bez souboru a strany. U otázky na přítomnost rozliš potvrzené
**Ne** od chybějícího údaje. **Ne** skryje podrobnosti o potvrzeně
nepřítomném prvku. Chybějící údaj se dále zpracuje jako odhad, pokud jej
metoda umožňuje.

## Účel PENB a rozhodné datum

Účel průkazu převezmi ze zadání nebo jej nech vybrat zadavateli.
Hodnocený stav ověř samostatně, pokud chybí. Při povolení či dokončení
stavby nebo změně dokončené budovy zjisti, jaká událost určuje datum
pro použití příslušných požadavků. Datum právní moci povolení nebo zahájení
změny bez povolení lze zadat přímo bez nahrání souboru. Ulož je jako
sdělení zadavatele. Při přípravě před právní mocí povolení použij datum
posouzení pro pracovní výstup. U prodeje a pronájmu tuto otázku skryj.
Datum vypracování průkazu doplní energetický specialista.
[Zákon č. 406/2000 Sb., § 7 a § 7a](https://e-sbirka.gov.cz/sb/2000/406?odkazId=214755501)

## Co brání ztrátě údajů

- Existující `source_data` drží konkrétní hodnotu, jednotku, část budovy,
  stav, zdroj, stranu, místo ve zdroji a vazby na požadavky PENB.
- Upsert po malých dávkách zachová dřívější fakta. Doloženou hodnotu nelze
  přepsat na `missing`; známé Uw a chybějící g mají částečné pokrytí.
- Nad registrem je audit všech požadavků. Posouzení musí zahrnout všechny
  propojené hodnoty i kontext a pojmenovat všechny odlišné části/typy/provozy.
- Každý list je prověřený, výslovně vyloučený s důvodem nebo neuzavřený.
  Nečitelný či odložený list blokuje dokončení prvního průchodu.
- Dlouhé texty mají stránkované čtení bez ořezu a úplné intervaly přečteného
  textu. Vizuální tabulky a výkresy nadále vyžadují kontrolu obrazového podkladu.
- Změna zdroje nebo relevantního faktu zneplatní odpovídající posouzení.
  Předchozí zjištění a historie dokončených průchodů zůstávají uložené.
- Automatické uložení odpovědí nemění sadu původních výkresů a zpráv.
  Při zpracování vznikne jeden soubor sdělení zadavatele. Audit kontroluje
  jeho strany a dotčené oblasti zvlášť od původního rozboru.
- Následný kontext se načítá po požadavcích. Odpověď na zápis neposílá znovu
  celý narůstající registr. Po přerušení se pokračuje neprověřenou položkou.
- Sdělení vlastníka se ukládá jako původní textový podklad. Číselný parametr
  ani odborné přijetí nevznikají automaticky z volného textu.

## Rozhraní

- `GET /api/projects/{id}/intake-flow/audit`: formulář, pokrytí, aktuální hash,
  schémata a stránkovaný inventář; filtr `requirement_id` načte konkrétní fakta.
- `POST …/audit`: dávková posouzení požadavků s revizí a otiskem celé sady.
- `POST …/audit/finish`: uzavření až po prověření listů, všech bodů a všech faktů.
- `GET …/audit/export`: úplný registr i zdrojové hodnoty v JSON.
- `GET /api/projects/{id}/assets/{asset}/text-chunk`: původní text po úsecích.

Stejné operace poskytuje MCP. Jednotlivé běhy Codexu mají omezené nástroje
pro analýzu, model, materiály, zóny, soustavy nebo závěrečný PENB. Závěrečná
zpráva ani návratový kód procesu nedokazují úplnost prvního průchodu.

Audit dokládá úplnost evidovaného průchodu. Nezaručuje správnost každého
výkladu AI, nezastupuje prohlídku, odborné přijetí nebo ověření výpočtových
metod. Před PENB zůstávají účinné existující kontroly modelu a pipeline.
