## DEKSOFT: audit celého řetězce a přejímka — 22. 10. 2026

Auditní kampaň všech 14 kroků je vyhodnocená. Celková shoda PENB zůstává
nepřijatá: kompletní produkční schéma nepřijímá měsíční metodu RD1.
Měsíční komponenta není úplnou cestou skutečná/reference → soustavy →
primární energie → třídy → dokument. U hodinových vzorů není uzavřený
úplný auditovaný převod fyzikálních vstupů do produktu. Počty dílčích shod
se proto nesčítají do procenta správnosti celého PENB.

V DEKSOFTu bylo znovu vypočteno všech šest českých vzorů: RD1, BD1 a AB1,
každý měsíčně i hodinově, vždy pod samostatným názvem. Jejich vstupy a
výstupy jsou zmrazené jako cíle, nikoli vydávané za naše výsledky.
BD1 má rozdílné reference pro požadavek a klasifikaci; AB1 pokrývá dvě
zóny, aktivní chlazení i úpravu vlhkosti. Původní RD1 opakuje 3036 hodnot.

Nová předem zmrazená kontrola RD1 s n50=0 a bez solárních zisků má
132/132 shod v omezeném tepelném a zdrojovém řetězci. Před opětovným
zadáním zobrazeného COP 2,91 měla 124 shod a 8 odchylek elektřiny.
Předpověď se nezměnila; původní odchylky zůstávají v evidenci. Tento
experiment nerozlišuje skrytou přesnost od neobnoveného odvozeného údaje.
Referenční TV souhlasí 84/84. Měsíční referenční Ht souhlasí 24/24 při
explicitní 5°C minimální zemní hranici; čistě roční hypotéza selhává 24/24
 a nebyla vymazaná. Normová přejímka obecné periodické interpretace zůstává
samostatnou podmínkou.

Plná izolovaná regrese měla 641 testů (634 prošlo, 7 selhalo). Pět selhání
bylo způsobeno chybějícími testovými podklady v izolaci, dvě validačním
spouštěčem a zastaralým očekáváním registru. Všech sedm se po opravě znovu
ověřilo mezi 42 úspěšnými souvisejícími testy; sedm nových ochranných testů
kampaně prošlo zvlášť. Nešlo o jeden opakovaný plný zelený běh.
Referenční numerická přejímka stále obsahuje 180/183 shod a šest normových
hodinových případů se počítá, ale není přijato. Zelená softwarová regrese
neznamená zelenou normovou přejímku. Čtrnáct striktních odchylek veřejných
podkladů se zachovává i při překryvu intervalů zaokrouhlení.

Skutečná cesta API → worker → 4×8760 h → PDF → engine/replay prošla na
oddělené syntetické budově; 22 stran bylo vizuálně zkontrolováno. Test je
vázaný na přiložený engine s otiskem, nikoli na pozdější souběžné změny
pracovního adresáře. Produkční matematické rovnice ani tolerance se touto
kampaní neměnily. Opravený validační CLI zachovává staré výsledky a vrací
neúspěch při skutečných odchylkách místo pádu před vytvořením reportu.

Další implementační přejímka musí postupně uzavřít: úplnou metodu a
vstupní kontrakt; původní solární bilanci včetně větrané střechy a dlouhovlnné
výměny; sezonní tau a QH/QC; sdílené zdroje, čerpadla, ventilátory a vlhkost;
obě referenční budovy; nakonec nezávislé energie, všechny třídy a PDF.
Chráněné plné normy ani přihlášení nejsou součástí uložených podkladů.

Report: `artifacts/penb-deksoft-e2e-2026-10-22/index.html`.
Audit: `scripts/validate_penb_deksoft_e2e.py` (správně vrací kód 2, protože
úplná přejímka neprošla). Balíček: `scripts/bundle_penb_deksoft_e2e.py`.
`full_czech_penb_validated=false`, `can_issue=false`.

## DEKSOFT RD1: výpočtová zemní hranice a energie – 22. 10. 2026

Tři nové živé kontrolní výpočty souhlasí 576/576 při přesnosti tisku:
roční zemní hranice bez paušálních tepelných vazeb, měsíční zemní hranice
bez vazeb a předem vypočtená nová hloubka svislé okrajové izolace 1 m.
Ověřené jsou průměrný/výpočtový Ht, Hv, obě vykazované tau, QT, QV a QT+V
pro vytápění a chlazení ve všech dvanácti měsících. Předpovědi pro měsíční
hranici a novou hloubku se přehrávají přesně. Původní chybná hypotéza
shodného průměrného a výpočtového Ht bez paušální přirážky je zachovaná.

Příčina rozdílu je v rozdělení účinku okrajové izolace mezi teplotní hranice.
DEKSOFT story141 (Varga, 23.6.2020) výslovně používá plošný tok s U bez
okrajové korekce při ročním rozdílu teplot a P*psi okrajové izolace při
měsíčním rozdílu. Převod z dříve ověřeného průměrného Ht je
P*psi*(Te,year-Te,month)/(Ti-Te,month). Psi vypočítá stávající komponent
z geometrie, tloušťky a vodivostí; žádná hodnota není laděná na protokol.
Tím nově prošlo i 384/384 hodnot výpočtového Ht, výpočtové tau, QT a QT+V
ze čtyř dříve uložených variant RD1. Předchozí sada 600/600 je zachovaná.

Normový stav je samostatný: ČAS508211 C.3/C.4 str35 a D.1/D.3/D.4 str37
byly prohlédnuty v oficiálním vieweru. C.4 obsahuje psi styku stěna–podlaha,
příloha D rozlišuje korekci okrajové izolace a D.4 výslovně popisuje převod
do U pro ustálený stav. Produkční periodická větev epb_ground používá
distribuované U také v C.4; převzetí nově doloženého rozdělení do obecné
periodické/hodinové F.2 vyžaduje samostatný audit definic a dotčených testů.
Tato práce opravila srovnávací adaptér; produkční rovnice nezměnila a
měsíční roční hranice se neprohlašuje za dokončenou sezonní tau podle ISO13789.
Měsíční zemní hranice byla pouze rozlišující diagnostika, ne doporučená
náhrada roční volby pro ISO52016. Chráněné texty ani snímky norem se neukládají.

Report: `artifacts/penb-deksoft-ground-bridges-2026-10-22/index.html`.
Replay: `scripts/validate_penb_deksoft_ground_boundaries.py`.
Následují solární převod, potřeba tepla a sezona, soustavy a úplná česká
reference. `can_issue=false`.

## DEKSOFT RD1: přesnost vstupů, Hve a energie větrání – 21. 10. 2026

Zbývající historická neshoda infiltrace byla vysvětlena řízeným testem
přesnosti vstupu. Původní katalog a vlastní položka s ručně přesně zadanými
TT/RH/GR/WV mají stejné tiskové klima, ale různé průtoky DEKSOFTu.
Původní hraniční případ při přesném zadání tiskne 3,5 místo 3,6 m³/h
a souhlasí s 3,54884959 m³/h řešiče. Desetinásobné n50 také prošlo 48/48.
Nezaokrouhlený původní vítr nebyl zpětně rekonstruovaný ani použitý jako vstup.
Historických 239/240 buněk, cíle, tolerance a předchozí archiv jsou zachované.

Nová sada šesti kontrolních variant dává 600/600 shod: tlak/průtok,
Hve, měsíční energie ztracená větráním, Ht při průměrné hranici a vykazovaná
průměrná časová konstanta pro vytápění i chlazení. Nulová netěsnost nemá
jedinečný tlak, takže její tiskový tlak 0 není přejímacím cílem. Případy
s rekuperací 85 % a 0 % oddělují nucené větrání od infiltrace. Hve používá
skutečný venkovní objem infiltrace a deklarovaný měsíční činitel 0,33;
nesměšuje se s objemem při 20 °C ani s dynamickým hmotnostním tepelným tokem.

Nová mezní odchylka tau odhalila další zaokrouhlený odvozený vstup:
Rf = 4,104 je náhled automaticky odvozený z původního U podlahy 0,234.
Nový adaptér používá Rf = 1/0,234 − 0,17 = 4,1035042735; vnější film
ISO13370 0,04 zůstává započten samostatně. Kritický duben pak dává
51,5497802 → 51,5 h. Předchozí předpověď s Rf4,104 zůstává v archivu;
opravená předpověď před čtením posledního opakování přesně souhlasí.
Viditelná nápověda DEKSOFTu potvrzuje automatické odvození Rf z U konstrukce.

Prošlo 21 regresních testů; šest skutečných MCP volání přesně reprodukuje
lokální tlakový řešič. Předchozích 77 hodnot se přehrává identicky a
referenční sada zůstává 180/183. Produkční rovnice ani tolerance se neměnily.
Report: `artifacts/penb-deksoft-ventilation-2026-10-21/index.html`;
replay: `scripts/validate_penb_deksoft_ventilation.py`.

Ověření průměrné vykazované tau není přijetím celého normového sezonního
postupu. Hranice prostupu pro výpočtovou teplotu, solární převod, sezona,
celá potřeba tepla, soustavy a úplná česká reference zůstávají otevřené.
Vlastní přesně zadané klima slouží diagnostice, nenahrazuje normový katalog.
`can_issue=false`.

## DEKSOFT RD1: tlak a infiltrace po kontrolních experimentech – 21. 10. 2026

Původní rozdíl RD1 je vysvětlený převodem vstupů do nezměněného tlakového
řešiče. DEKSOFT pro rozdělení netěsností řadí všechny VYP včetně střešních
oken k fasádě (155,4 m²), STR ke střeše (118,4 m²). Původní adaptér
geometricky zařadil 3,6 m² střešních oken ke střeše. Mírné stínění ve
zkoušeném vzoru odpovídá násobku větru 0,9. Nejde o obecné normové
ztotožnění stínění a drsnosti terénu. Změna nadmořské výšky 300 → 0 m
nezměnila žádný tiskový tlak ani průtok; pro reprodukci tohoto vzoru se
výslovně používá stávající hustota na hladině moře. Normová volitelná
korekce hustoty v enginu se tím nemění.

Všech 48 původních tlaků a průtoků odpovídá přesnosti tisku. Stejně prošlo
48 hodnot změny jediného střešního okna z 1,8 na 18 m², jejíž předpověď
byla zmrazena před načtením výstupu DEKSOFTu. Celkem pět případů dává
239/240 striktních shod; jediná neshoda zůstává u syntetické zóny s nulovou
výškou a bez stínění, chlazení v březnu: 3,54884959 proti 3,6 m³/h.
Příčina této malé neshody není doložená, tolerance se nerozšiřuje.
Diagnostická kopie byla vrácena k původním vstupům a všechny její tiskové
tlaky a průtoky znovu souhlasí s původním protokolem.

Čtyři skutečná MCP volání (původní RD1 a předpovězená změna okna, oba
teplotní režimy) přesně reprodukují lokální řešič. Prošlo 15 testů a po
přechodu na přímý náhled klimatického vstupu znovu čtyři kontroly adaptéru.
Předchozí replay 77 hodnot je identický; referenční sada zůstává 180/183.
Report: `artifacts/penb-deksoft-infiltration-2026-10-21/index.html`;
opakování: `scripts/validate_penb_deksoft_infiltration_controls.py`.

Přijatý rozsah je kompatibilita tlaků a referenčních objemů infiltrace
tohoto RD1. Nejde o přejímku normového rozdělení nejméně pěti rychlostí
větru, Hve, celého měsíčního řetězce, české reference ani dalších budov.
`can_issue=false`. Historická diagnostika a původní cíle jsou zachované.

## DEKSOFT RD1: stav před kontrolními experimenty – 21. 10. 2026

Zmrazený vzor `001_RD1 (MĚS_52016) v3.dkp` má samostatný přepočet
podlahy s okrajovou izolací, skutečné obálky, osob, spotřebičů, osvětlení
a výroby FVE. Všech 77 dílčích hodnot odpovídá přesnosti zobrazení
DEKSOFTu. Tabulkové činitele osvětlení a FVE jsou deklarované formulářové
vstupy; nezávislý výběr všech těchto činitelů z norem tím není potvrzen.
Report: `artifacts/penb-deksoft-independent-2026-10-21/index.html`.

Přidána výslovná korekce hustoty podle tabulky 11 EN16798-7 při doložené
nadmořské výšce a společné referenční hustotě ostatních průtoků. Skutečné
MCP volání souhlasí s lokálním výsledkem; 49 testů tlakové bilance, zeminy,
měsíční metody a návazností prošlo. Referenční sada zachovává 180/183 shod,
bez změny cílů nebo tolerancí. Devět uložených projektů zůstalo při načtení
opravy beze změny.

Nový replay tlakových tras B.8/B.12 porovnává objemy při 20 °C a uchovává
první odchylku již v tlaku: leden −3,07561198 Pa oproti −3,04 Pa.
Nekorigovaný měsíční průměr větru není měsíční normová přejímka: §6.4.1
vyžaduje nejméně pět rychlostí větru. Místní korekce větru a nadmořská
výška potřebují úplný původní záznam; 300 m je pouze označená citlivost,
nikoli dodatečně přijatý vstup. Diagnostika:
`artifacts/penb-deksoft-independent-2026-10-21/airflow.html`.
Celý skutečný ani referenční PENB zatím není nezávisle přepočítaný;
solární převod, časová konstanta, sezona, soustavy a další vzory zůstávají
otevřené. `can_issue` zůstává `false`.

## Hodinový audit a analytická kontrola 0.8.31 – 21. 10. 2026

Přidán audit uzlových teplot, vedení, přestupů, zisků a akumulace pro nejvýše
48 vybraných hodin jedné zóny přes API a stávající MCP nástroj; výběr auditu
nemění fyzikální vstup, jeho otisk ani výsledky. Šest aktuálních ISO případů
má audit 4. ledna a 27. července a oddělené označení komentářů zdroje.

Dvanáct nezávisle odvozených skalárních RC případů porovnává všech 8760 hodin
pro neprůsvitnou i průsvitnou bezakumulační obálku, vzduchovou kapacitu,
volný provoz, ideální i omezené výkony a konvekční/radiační podíly zisků.
Jde o matematické kontroly implementace; neověřují normové rozložení kapacit,
českou referenci, zeminu, více zón ani technické soustavy.

Prošlo 75 regresních testů a samostatně jeden roční integrační případ se třemi
zónami a čtyřmi variantami; 23 stran pracovního PDF je vizuálně ověřených
a celý běh přesně reprodukován z archivovaného enginu. Plugin 0.8.31 je
nainstalován, má 151 nástrojů a čtyři skutečná MCP volání prošla.
Devět projektů a 3597 chráněných souborů zůstalo beze změny.

Původní hodinové výsledky jsou číselně identické: zůstává 315/340 rozdílů
nad přesnost tisku a 0/6 normově přijatých případů; numericky uzavřený
uzlový audit je nepřevádí na splněné normové zkoušky. Úplný nepodepsaný PENB
není dokončený. Další práce na jádře nevyžaduje aktivní DEKSOFT ani nové
podklady konkrétního domu.

Důkazy a jednověté důvody i řešení zbývajících částí:
`artifacts/penb-hourly-diagnostics-2026-10-21/verification.html` a JSON;
opakování kontroly: `scripts/report_penb_diagnostics.py`.

## Aktuální ověření 0.8.26 – pouze platná vydání

Výchozí přejímka nyní vyřazuje historická zadání a pracovní návrhy; konkrétní
vydání deseti norem jsou ověřena proti katalogu ČAS k 19. 10. 2026.
Do konstrukcí, API, pluginu a pracovního PDF jsou zapojené spádové vrstvy
ISO 6946, příloha E, a zapuštěné či šikmé kotvy F.5 s kontrolou geometrie.
Prošlo 107 testů implementace, jeden syntetický roční průchod i přesná
reprodukce z izolovaného enginu; všech 14 finálních stran bylo vizuálně ověřeno.

Současné dílčí reference mají 180 shod ze 183 kontrol, jednu doloženou
zdrojovou neshodu a dvě nevysvětlené neshody; šest povinných hodinových
zkoušek ISO 52016-1 není přijato a nelze je nahradit demonstracemi EPB.
Původních 14 neshod zůstává zachovaných: deset má historický právní základ
a čtyři nemají potvrzenou použitou metodu a samostatné korekce.
Jejich vyřazení z aktuální přejímky není oprava numerického výsledku.

Plugin 0.8.26 je nainstalován, šest skutečných volání prošlo; devět projektů
a 749 souborů předchozích vydání zůstalo beze změny.
Souhrn, dvanáct zbývajících implementačních oblastí a důvod i řešení každého
problému jsou v `artifacts/penb-current-validation/verification.html`.
Úplný nepodepsaný ani platný PENB zatím dokončený není.

Následující oddíly jsou historie implementace a jejich tehdejší počty
referencí se nepoužívají pro současnou přejímku.

## Doplnění 0.8.25 – zóny, kapacita, souběh služeb a protokol

Ověřeny vybrané články v ČAS a implementována nepropojená větev ISO52016 s adiabatickými řezy; nejedná se o propojený algoritmus přílohy D.
Kapacitní třídy B.13/B.14 jsou explicitní, numerický součet fyzických kapacit se nepovažuje za účinnou kapacitu C_R a automatické škálování bylo odstraněno.
Společné zdroje střídají vytápění a TV v jednom hodinovém rozpočtu doby; dostupné výkony, účinnosti obou režimů a pohotovostní alokace mají vlastní podklad.
Varianty výměny vytápění zachovají původní společné zdroje pro TV jako vyhrazenou větev s původním výkonem a účinností; nepoužijí souhrnný zástupný ohřívač.
Výstup zahrnuje pracovní data protokolu A–J, doložené referenční plochy zón a přehled ENEX; současný veřejný portál vyžaduje účet specialisty a aktuální veřejné XSD nebylo dohledáno.

Prošlo 380 výpočtových testů a 2 testy spouštění pluginu; všech 11 ročních případů je přesně reprodukovaných z izolovaného enginu.
Po opravě stránkování je vizuálně pokryto 163 stran PDF, všechny numerické výstupy a konfigurace jsou identické s předchozím během a 9 projektů i 406 historických souborů zůstalo beze změny.
Plugin 0.8.25 má 148 nástrojů a 17 skutečně ověřených volání; zdrojové kontroly zůstávají 441/444 se třemi vysvětlenými striktními neshodami.
Aktuální důkazy, dvanáct zbývajících oblastí, omezení zdrojů a jednotlivé neshody včetně řešení jsou v `artifacts/penb-coupling/verification.html` a `verification.json`.

Celkových šest přejímacích kroků nadále není dokončených; platný PENB ani úplný nepodepsaný PENB se nevydává před ověřením zbývajících metod.

## Referenční hranice, stínění a Perez – 0.8.24, 19. 10. 2026

Obecný výběr běžných konstrukcí nyní rozlišuje prostředí, střechy na hranici
60°, nevytápěnou půdu a doporučené vnitřní U; fyzické plochy mají stabilní
ID, úplné přiřazení a kontrolu skutečné geometrie. Výslovné návrhové teploty
oddělují obálku od nevytápěných prostorů a u zeminy zachovávají minimum
referenčního toku. Zvláštní konstrukce a plná česká aplikace zůstávají otevřené.

Hlavní hodinový přepočet používá Perez s převodem vodorovné složky MPO na
DNI, jehož zpětná projekce je kontrolovaná; nízké slunce se nenormalizuje
na vybraný roční cíl. Referenční žaluzie mají vlastní hysterézi 300/200 W/m²
a činitel 0,2, nezávisle na skutečném řízení oken a neprůsvitných plochách.
Strukturované posouzení čtyř alternativ uvádí předané podklady a aritmetiku,
nikoli neověřené automatické prohlášení proveditelnosti nebo ekonomiky.

Dohledané veřejně čitelné kopie ISO 52010-1:2017 a německé EN 15316-3:2017
umožnily 11 dalších dílčích kontrol, všechny souhlasí; ISO soubor končí na
první straně přílohy A a původ kopií ani všechny české národní poznámky
nejsou potvrzené. Úplné texty norem se neukládají do pluginu ani reprodukcí.
Konkrétní odkazy, články, omezení a řešení jsou v
`artifacts/penb-national/online-standard-audit.json`.

Prošlo 361 regresních testů; devět syntetických ročních průchodů se přesně
reprodukovalo ze zmrazeného samostatného enginu a 126 stran PDF je vizuálně
pokryto (111 nových a 15 pixelově shodných s minulou kontrolou). Plugin0.8.24
má 146 nástrojů a 15 skutečných ověřovacích volání, devět uložených projektů
zůstalo beze změny. Původní sada má 441 shod ze 444 a tři vysvětlené
striktní neshody bez změn cílů nebo tolerancí.

Roční testy nově implicitně zapisují pouze do dočasné QA složky a trvalý
výstup vyžaduje `REBUILD_PENB_QA_ROOT`; předchozí historické roční důkazy
jsou byteově zachované. První odmítnutý běh a obnova historických souborů
zůstávají doložené v `artifacts/penb-national-attempt-1`.

**Úplný PENB není dokončený a nejde o dokument připravený pouze k podpisu.**
Dvanáct zbývajících metodických či výstupních bodů má jednovětý důvod,
řešení a přejímací podmínku v `artifacts/penb-national/verification.html`
a `verification.json`; obsahují i konkrétní potřebnou součinnost. Všech šest
hlavních kroků plánu proto zůstává ve stavu `in_progress`.

## Výslovné vytápěcí rozvody – 0.8.23, 19. 10. 2026

Přidán `penb_distribution.py`, API a `calculate_penb_heating_distribution`:
jednotlivé úseky s délkou, lineárním U a skutečnou okolní zónou či výslovnou
teplotní řadou, doložené čerpadlo a rozdělení jeho tepla do vody a místností.
`heating_circuits` v obecné evidenci přesně pokrývají vytápěné zóny,
nenahrazují účinnost sdílení a nepřipustí souběžnou souhrnnou distribuční
účinnost, příkon nebo vratný činitel. Teplo do vody se od požadavku na zdroj
odečte jednou, prostorové teplo je propojené s fyzikálním modelem.

První roční pokus odhalil kmitání celohodinového zapínání při malých
potřebách; zachovává se jako odmítnutý výpočet. Doplněna výslovná poměrná
doba Q/Pn s doloženým jmenovitým příkonem sdílení, bez odhadu Pn z výsledku.
Výměna zdroje za čerpadlo znovu řeší tepelnou bilanci, aby nezachovala
vratné ztráty odstraněného kotle. Nová finální QA používá samostatnou
složku `artifacts/penb-distribution-reviewed-final`; starší enginy se nepřepisují.

Deset uložených komponent veřejného návrhu EPB2014 je samostatná
kontrola, celý sešit má chybné odkazy a jednotky a není přijat. Konečná
EN15316-3 není v dostupném sponzorovaném seznamu, její úplné české
ověření zůstává otevřené. Autorské připomínky EPB2022 a průvodce2026 jsou
zdrojovým vysvětlením historických zkoušek ISO, nikoli korigendem nebo
oprávněním upravovat původní reference a tolerance.

Prošlo 319 testů; všech osm ročních průchodů se přesně zopakovalo z odděleného enginu a všech 94 stran PDF je vizuálně pokrytých (38 nových, 56 pixelově shodných). Nainstalovaný plugin0.8.23 má 145 nástrojů, prošlo 14 skutečných volání i kontrola registru a devět projektů zůstalo beze změny.

Finální stav a dvanáct jednovětých důvodů zbývajících mezer jsou v `artifacts/penb-distribution/verification.json` a čitelně ve `verification.html`; celý platný PENB zůstává nedokončený.

## Jedna deska, více místností – 0.8.22, 19. 10. 2026

Do obecného workflow je zapojeno `ground_assemblies`: jedna rovnoměrná
fyzická deska se skutečným vnějším obvodem a okrajovými či centrálními
místnostmi podle informativní přílohy E ISO 13370. E.1–E.4 rozdělují
ustálené toky, vnější roční periodická složka náleží jen okraji; měsíční
součty přesně zachovávají celou desku. Každá místnost používá samostatnou
virtuální vrstvu F.1/F.2, B se nikdy neodvodí z jejího obvodu.

Adaptér kontroluje všechny zemní kontakty, plochy, vnější stěny i celoplošné
výplně a společný odpor; v hodinovém vstupu nedovolí rozporné kopie jedné
desky. Reference se přepočítá a průměrný prostup pro zeminu používá ekvivalentní U při
b=1. Nenulová vnitřní roční amplituda, samostatný obvodový most a různé
odpory jedné desky jsou v této dílčí větvi odmítnuté.

Prošlo 301 testů; šest ročních případů, včetně nové třízónové budovy, se
přesně přepočítalo z odděleného enginu. Všech 69 stran PDF je vizuálně
pokrytých, 51 z nich je pixelově stejných s dříve kontrolovanou verzí.
Nainstalovaný plugin 0.8.22 má 144 nástrojů; třináct výpočtových a jedno
registrační volání prošly, všech devět projektů zůstalo beze změny.

Úplný PENB zůstává nedokončený: jednověté důvody a skutečné doklady jsou
v artifacts/penb-allocation/verification.json; finální roční výstupy jsou
v artifacts/penb-allocation-final. Vnější veřejný úplný příklad alokace E
nebyl nalezen a algebraické kontroly se za něj nevydávají.

Další zdrojová kontrola našla přímo u EPB Center veřejné připomínky z roku
2022: původní lehké testy použily rozložení akumulace staršího návrhu bez
povrchových kapacit; hodnoty případu900 byly chybně zkopírovány. Průvodce
2026 navíc potvrzuje přechod z tříd na kapacity skutečných vrstev a opravu
vnitřních zisků. Originály a vlastní poznámky jsou uchované v
validation/penb/iso52016-source-issues-2022, nejsou oficiálním korigendem
a zatím nemění produkční solver, očekávané výsledky ani tolerance.

## Kotel ze zkušebních bodů – 0.8.21, 19. 10. 2026

Výpočet podle vybraných článků EN 15316-4-1:2017 rozlišuje účinnosti podle
výhřevnosti a dodávku paliva podle spalného tepla, teplotní korekce, tři body
zatížení, horkou pohotovost, pomocnou elektřinu a vratné teplo vody a konkrétní
zóny. Stejná aritmetika slouží samostatnému API/MCP i hodinové bilanci budovy;
provozní teploty a doby jsou výslovné vstupy a nedostatečný výkon se odmítá.
Vratné teplo do zóny se iteruje s budovou a samostatná spotřeba pohotovosti
bez potřeby budovy se nevydává za vytápění místnosti.

Z veřejného původního sešitu EPB 2013 bylo přijato pouze šest správných
dílčích hodnot, všechny mají shodu při absolutní mezi 1e-9; celý příklad
zůstává odmítnutý kvůli rozporu zatížení a částečného výkonu. Starší návrh
neověřuje celou finální metodu 2017 ani české volby. Originál, hashe a
normalizace jsou v validation/penb/boiler-2013; makra nebyla spuštěna.

Prošlo 287 odlišných implementačních testů; po finální úpravě sazby dalších
pět ročních průchodů. Všech pět případů i jejich čtyři varianty se zopakovaly
z odděleného archivovaného enginu, všech 57 stran PDF je vizuálně pokrytých.
Plugin 0.8.21 je nasazený se 143 nástroji; dvanáct výpočtových volání a jedno
volání registru prošly, devět uložených projektů zůstalo beze změny.

Úplný nepodepsaný PENB není hotový: zbývajících dvanáct položek enginu má
v artifacts/penb-boiler/verification.json samostatné jednověté důvody.
Finální syntetické průchody a přesný engine jsou v
artifacts/penb-boiler-reviewed-final; opakovatelnou kontrolu archivů a PDF
poskytuje scripts/verify_penb_outputs.py, vizuální přejímku neprovádí automaticky.

## Zemina a vysvětlení uložených iterací – 0.8.20, 19. 10. 2026

Samostatná reprodukce zdrojového chování vysvětluje všech 13 rozdílů teplot
okruhu: ve stejných intervalech změna vstupu nepřekročí výchozí iterační mez
Excelu 0,001 a uložené teploty přesně odpovídají vstupu předchozí hodiny.
Predikce těchto intervalů čte jen vstupy; všech 2850 uložených teplot souhlasí
v nezměněné přesnosti 1e-9 K, originální vstupy a očekávání mají původní hashe.
Fyzikální výpočet používá aktuální potřebu a jeho 13 rozdílů zůstává viditelných;
nejde o přejímku úplné normové metody ani obecný emulátor Excelu.

Výslovná celá rovnoměrná deska bez okrajové izolace je zapojená do hodinového
modelu, reference, průměrného U, PDF a přesného replay. Podlahové vrstvy,
0,5 m zeminy a virtuální vrstva mají samostatné odpory; plocha, skladba a Rsi
musí souhlasit s doloženým modelem. Reference zeminu přepočítá a tato větev
nepoužije pevné b=0,5. Rozdělení jedné desky na místnostní obvody je odmítnuté,
protože by nedodrželo vymezení celého půdorysu a rozdělení podle přílohy E.

Nový samostatný nástroj suterénu počítá vytápěnou, nevytápěnou a částečně
vytápěnou větev včetně H.7/H.8 a fází alfa=0/beta=1 z vizuálně přečtené
tabulky H.2. Sedm zaokrouhlených maximálních U stěny souhlasí s veřejnými
cíli BBA 22/6048 PS3 (2025); jedno překročení nezaokrouhleného cíle zůstává
zveřejněné a toto srovnání neověřuje všechny měsíční toky ani celý PENB.

Prošlo 274 testů, po opravě locátoru syntetické desky dalších 16 cílených
testů; čtyři roční pracovní průchody a všechny jejich varianty se přesně
zopakovaly z odděleného enginu. Vizuálně pokryto 45 stran PDF, 27 z nich je
pixelově stejných jako dříve kontrolovaná verze a 18 nových bylo prohlédnuto.
Plugin 0.8.20 je nainstalovaný se 142 nástroji, jedenáct skutečných volání
prošlo a všech devět uložených projektů zůstalo beze změny.

Úplný nepodepsaný PENB není hotový; dvanáct zbývajících položek enginu je
uvedeno po jedné větě v artifacts/penb-convergence/verification.json.
Nejde o chybějící podklady konkrétní lokality ani o požadavek na podpis pro
dokončení softwaru. Doklady: reference-report.json, standalone-replay.json,
pdf-quality.json a plugin-0.8.20-execution.json v téže složce.

## Otopné okruhy a oddělené zdroje – 0.8.19, 19. 10. 2026

Doplněny provozní podmínky čtyř typů otopných okruhů a řazení 1–20 zdrojů
vyhrazených pro vytápění podle EN 15316-1 §6.7.1; každému zůstává vlastní
energonositel, účinnost/COP s výslovným základem, dostupný výkon a pomocná
energie, přičemž nepokrytá potřeba zablokuje výstup a zdroje se neprůměrují.
Převod z doložených podkladů kontroluje přesná ID, společný pomocný příkon
je výslovně jen rozvod a pracovní alternativy nahrazují celou soustavu.

Prošlo 264 testů a tři úplné pracovní roční průchody do jedenáctistránkového
PDF; všechny hodiny a varianty se přesně zopakovaly ze samostatného enginu.
Vizuálně pokryto všech 33 stran, podpisová pole zůstala prázdná; nasazený
plugin 0.8.19 má 141 nástrojů a prošlo deset skutečných MCP/API volání,
přičemž všech devět uložených projektů zůstalo beze změn.

Původní přísné kontroly zůstávají 441/444 se třemi vysvětlenými zdrojovými
rozpory, vedle nich se porovnává všech 2850 uložených intervalů nového okruhu:
2837 se shoduje a 13 odchylek do 0,00242 K zůstává nepřijatou diagnostikou.
Tato nová řada není součástí přijaté validace a její tolerance se nezvyšovala.
Úplný český PENB není dokončený; nehotové metody enginu jsou jednotlivě
uvedené v artifacts/penb-systems-reviewed/verification.json i na straně 10 pracovních PDF.

ČAS zůstal během práce přihlášený a relace byla průběžně obnovovaná; ISO
52010-1, katalog 515061 (2022), se v dostupném sponzorovaném vyhledávání
nezobrazilo, což není zaměněné za vypršené přihlášení.
Doklady: artifacts/penb-systems-reviewed/verification.json, reference-report.json,
standalone-replay.json a plugin-0.8.19-execution.json.

## Kontrola neshod a solárního komponentu – 0.8.17, 19. 10. 2026

Původní sada má 407/410 přísných shod; 59 hodinových neshod opravila
reprodukce doložené Single aritmetiky vnitřních zisků a tři zdrojové rozpory
zůstávají číselně viditelné s vysvětlením, bez změny očekávání či tolerancí.
Nový explicitní Perezův komponent přidal 34 kontrol maximálních odchylek
přes dvě roční klimata a osm rovin, tedy aktuálně 441/444 shod.
Konstanta epsilon ve vzoru EPB a v popisu ISO je oddělená; český produkční
převod BR, stínění a normová akceptace tohoto komponentu nejsou uzavřené.

Prošlo 232 testů, oba pracovní roční průchody vytvořily jedenáctistránkové
nepodepsané PDF a všechny hodiny byly znovu přepočteny z odděleného enginu.
Strany 1–9 jsou obrazově totožné s dříve kontrolovanými; nové strany 10–11
obou výstupů byly prohlédnuty. Skutečně nainstalovaný plugin 0.8.17 má
140 nástrojů, devět kontrolních volání prošlo a žádný z devíti projektů
se nezměnil. To ověřuje dostupný pracovní průchod, nikoli celé platné PENB.

Zbývající normové metody a české volby jsou nadále úkolem enginu; úplnost
podkladů konkrétní budovy je samostatná. ČAS aktuálně vyžaduje nové přihlášení
pro otevření dalších norem, již otevřené dva dokumenty jsou nadále čitelné.
Doklady: artifacts/penb-resolution/verification.json a resolution-ledger.json.

# Implementační plán PENB

## Obecný modul – 0.8.15, 19. 10. 2026

Aktuální požadavek: přijmout potřebné podklady libovolné budovy, doplnit pouze
konkrétní nejasnosti a sestavit obecné zadání pro nepodepsaný normový PENB.
Dřívější běhy první budovy níže jsou historické regresní doklady, nikoli
produktové zadání, univerzální fyzikální parametry ani dokončená metoda.

Plán tohoto kroku:
1. Odstranit automatický obytný profil podle názvů a speciální rozpoznávání FVE.
2. Propojit 20 skupin evidence se strojově čitelným výpočtovým zadáním.
3. Oddělit chybějící podklady, rozpory a nepodporované výpočtové metody.
4. Vystavit workflow přes API/MCP a UI, včetně nejvýše tří cílených otázek.
5. Ověřit různé lokality a účely, explicitní nepřítomnost systémů, rozpory,
   změnu zdrojů, celé roční pracovní běhy, PDF a přesnou reprodukci.
6. Zabalit a ověřit instalovaný lokální plugin; zachovat existující projekty.

Výpočtová data jsou v `value.calculation` existujících záznamů; sdílí jejich
původ a platnost, nejsou paralelní nesynchronizovaný formulář. Automatický
náhled bez configuration přijímá pouze úplné aktuální zadání. Explicitní
výzkumné JSON zůstává možné, ale nepromění se tím v doložený normový vstup.
Úplné podklady nezapínají dosud nevalidované metody. Nepodporovaný profil,
klima, latentní zařízení, více zdrojů a heterogenní konstrukční přiřazení se
hlásí jako omezení enginu; údaje se neodstraňují a nenahrazují průměry.

Závěrečné ověření: 100 cílených testů po úpravě skutečně potřebných konstrukcí; předchozí širší sada měla 149 shod. Tři typy užívání prošly příjmem, kancelář a obytný profil i celým ročním pracovním výpočtem a devítistránkovým PDF; všech 18 stran bylo vizuálně zkontrolováno. Reference zůstávají 348/410, 62 neshod se neskrývá. Devět produkčních projektů je bajtově shodných. Balíček 0.8.15 má 137 registrovaných nástrojů, ověřených v registru a testovacím API. Aktivace do běžícího API, instalace do cache a browser QA nebyly provedeny, protože automatická schvalovací kontrola opakovaně skončila chybou nedostupné kapacity modelu. Podrobný doklad: artifacts/penb-generic/verification.json.

Zbývající obecný vývoj (není žádost o podklady první lokality): úplná normová
hodinová vazba a národní volby, obecné přiřazení konstrukcí a souběh zdrojů,
celý ISO 13370 a příslušné systémové metody, úplná reference, alternativy,
závazný dokument a ověřený elektronický formát. Nezávislé referenční neshody
musí zůstat viditelné až do jejich věcného vysvětlení nebo opravy algoritmu.

## Obnovené čtení ČAS – 0.8.14, 18. 10. 2026

Přihlášení bylo skutečně ověřené v prohlížeči a přečtené vybrané články
ČSN EN ISO 6946:2020, kat. 510854: §6.3–6.9.4, NP4/NP5, A.1–A.4 a F.1–F.4.
Uchované jsou vlastní auditní závěry a locátory, nikoli chráněný plný text.
Čtyři ze sedmi základních vydání mají dílčí článkovou kontrolu; celé národní
volby a všechny ostatní moduly tím zůstávají neověřené.

Implementované a testované: přesnější český limit poměru mezí 1,25 v integraci,
kontrola povrchových odporů podle směru toku a hranice, zejména silně větrané
mezery s vyloučenými vnějšími vrstvami; korekce F.2, doložené χ podle F.3.1,
plně průchozí kolmé kotvy F.3.2 a XPS v otopné sezóně F.4. Zvolená homogenní
cesta určuje odpor F.2/F.3 bez tepelných mostů, nepoužívá se kombinovaný průměr.
Zapuštěné/šikmé kotvy a přímé spojení kovových opláštění zjednodušená větev
odmítá; případné chlazení se neopraví stejným ročním dešťovým U.

Prošlo 90 testů včetně celého API–PDF–samostatný runtime replay. Referenční
report má 348/410 shod; původních 61 neshod se nezměnilo, přibyla neshoda
publikovaného výsledného U nerezových kotev (0,19 ve zdroji, přibližně 0,18437
před konečným zaokrouhlením na 0,18). Obě vlastní korekce kotev odpovídají
publikované přesnosti, očekávání nebyla přepsána a neshoda zůstává zobrazená.
Nová konfigurace domu zachovává adresu, revizi i původní podklady; materiály,
podíl dřeva a provedení střechy zůstávají označené jako pracovní předpoklady.
can_issue=false a celý český PENB zůstává nedokončený.

Skutečný nový běh domu: 1c542450-ac1a-4cfe-ac7d-7df48f77231c, revize 27,
14 zón / 593 uzlů, zaznamenaná výpočtová část 286 s. U střechy je v této
podmíněné variantě 0,229088 před korekcí a 0,238158 po korekci 0,009070;
potřeba tepla 22 121,11 kWh/rok, rozdíl proti předchozí pracovní variantě
26,39 kWh. Devět stran PDF bylo vykreslených a vizuálně zkontrolovaných,
UI ukazuje hranici, korekci, nejistoty a shodné výsledky. Přesný runtime
je exportovaný přes instalovaný plugin; integrace samostatné reprodukce
prošla v testu, tento produkční běh se znovu celý nereplikoval. Dokumenty
všech devíti projektů zůstaly bajtově stejné. Výstupní balíček zachovává
18 jednovětých důvodů neověření a vlastní auditní poznámky bez plného textu ČSN.

## Pokračování 18. 10. 2026 – skladby konstrukcí, plugin 0.8.13

Implementovaný další celek: explicitní ISO 6946 pro rovinné neprůsvitné
skladby, homogenní i kombinovanou metodou horní/dolní meze odporu. Skutečné
společné tepelné cesty zahrnují dřevo v izolaci; neznámé korekce nejsou nula,
kovové mosty a poměr mezí nad 1,5 se odmítnou. Návrhové vodivosti, filmy,
uspořádání, korekce a původ musí zadat agent z doložených podkladů nebo jako
výslovné předpoklady. Vlastní výpočet korekcí přílohy F, kapacit a českých
národních voleb tento celek neuzavírá.

Nové nástroje `get_penb_construction_schema` a `calculate_penb_construction`
jsou ve skutečně nainstalovaném pluginu, který zveřejňuje 135 nástrojů.
Konfigurace celé budovy přijímá skladbu místo ručního U; odvozené U a původ
se zachovají v náhledu, výsledku, UI, PDF a replay. Rozporné U a použití této
metody na okna nebo dveře se odmítnou, assumed/mixed zachová konkrétní neověření.

Nezávislé veřejné vládní příklady TGD L Dwellings 2022 A1/A3 přidaly osm
kontrol R/U v publikované přesnosti; všechny prošly, nový souhrn je 345/406
shod a původních 61 přísných neshod zůstává beze změny. Originál je připnutý
SHA256 v validation/penb/constructions. Vstupy a očekávání jsou samostatné;
irské příklady nedokládají české parametry, jejich dodaná korekce nedokládá
náš vlastní výpočet přílohy F. Očekávání ani tolerance nebyly přelaďovány.

Prošlo 54 integračních/jednotkových testů včetně PDF a samostatného runtime
replay; přidaný test zachování předpokladů rovněž prošel v závěrečné sadě
23 testů. Po doplnění původu a mezivýsledků do PDF se kontroluje skutečný
produkční výstup domu Vranov. Původní dokumenty devíti projektů jsou zachované.

Čtecí relace ČAS mezitím vypršela, žádost o opětovné přihlášení je u uživatele;
doložené dřívější otevření sedmi vydání se nezaměňuje za nynější živé přihlášení
ani za ověření celého jejich obsahu. can_issue=false a hlavní nedokončené
podmínky platného PENB zůstávají zachované.

Závěrečný běh 3597d431-856c-41e8-ac54-f964b15c667e má původní adresu,
14 zón, citlivost a 18 jednovětých neověření; trval 185,6 s a vytvořil
devítistránkové vizuálně zkontrolované PDF. Pracovní U střechy 0,232675
W/(m²K) dává potřebu tepla 22 094,72 kWh oproti původním 21 725,58 kWh;
rozdíl 369,14 kWh je změna celého pracovního popisu střechy, nikoli měřený
nebo izolovaný vliv dřeva. Materiály a podíl dřeva 10 % jsou explicitní předpoklady.
Všechny výsledky, čtyři stavy, citlivost i exportované hodiny byly skutečně
zopakované ze samostatně rozbaleného engine.zip; původní projektové dokumenty
všech devíti projektů jsou bajtově stejné. Opakovaný export runtime nyní
ponechává přesné bajty a hash a odmítne přepsat odlišný či poškozený archiv;
dva nové testy této vlastnosti rovněž prošly. Celkem prošlo 57 různých testů
v navazujících sadách (54 před doplněním tří testů, závěrečná cílená sada 25).
Nezávislý referenční report zůstává 345/406, nikoli úplná normová shoda.

## Dokončení dostupného rozsahu dle zadání uživatele

Aktuální zadání: doimplementovat souvislý průchod v dostupném rozsahu bez
čekání na normy a na konci oddělit každou neověřenou část jednou větou s důvodem.

1. Načíst a křížově ověřit 46 profilů a 365denní kalendáře MPO, připojit klima
   a transparentní přepočet ozáření do rovin skutečného modelu.
2. Převést uzavřené plochy projektu včetně otvorů, příček, půdy, souseda,
   zeminy a schodišťových průchodů do samostatné řídké tepelné soustavy;
   pracovní materiály i zjednodušení mají výslovný původ a příznak neověření.
3. Doplnit výpočet vytápění, chlazení, TV, osvětlení, ventilátorů, pomocných
   energií, FVE, baterie a předehřevu vody se samostatnými hodinovými bilancemi.
4. Sestavit parametrickou českou referenci a varianty zlepšení; kandidátní
   normové hodnoty se nesmějí vydávat za ověřené tabulky vydání 2025.
5. Vytvořit čitelný nepodepsaný pracovní protokol a grafickou část PDF,
   přesné výsledky, seznam neověření a balíček pro opakování celého běhu.
6. Integrovat API/web/MCP, otestovat fyziku i účetnictví na nezávislých
   případech a spustit celou větev na skutečném modelu domu Vranov.

Dokument z neověřených pracovních vstupů ponese zřetelné označení pracovního
návrhu; generování PDF samo nesmí změnit can_issue ani normovou validaci.

Zadání 17. 10. 2026: úplná samostatná normová cesta bez EnergyPlus, skutečné
referenční výpočty, protokol a grafické znázornění PENB. Žádné smyšlené normové
vstupy, podpis, registrace ENEX nebo tvrzení o certifikaci.

## Podmínky dokončení

- [ ] Dohledatelné aktuální předpisy, vydání norem, národní volby a testovací data.
- [ ] Všechny povinné vstupy konkrétní budovy doložené nebo stanovené přípustnou metodou.
- [ ] Nezávislá hodinová a měsíční fyzika v příslušném rozsahu; vazby zón a zemina.
- [ ] Hodnocená a česká referenční budova; úplné systémy, pomocné energie a OZE.
- [ ] Nezávislé reference bez nevyřešených chyb a bez účelové změny tolerancí.
- [ ] Úplný protokol a grafická část podle přílohy 4 vyhlášky, reprodukovatelný vstup.
- [ ] Skutečný běh přes lokální API, UI a instalovaný plugin, kontrola výsledných souborů.
- [ ] Úplný nepodepsaný PENB s prázdným místem pro jméno, číslo oprávnění, datum a podpis specialisty.

Upřesnění uživatele 18. 10. 2026: dostupnost specialisty není podmínkou dokončení
softwaru; nástroj připraví kompletní nepodepsaný průkaz s prázdným podpisovým
blokem a údaji zpracovatele. Navazující odborné převzetí, skutečný podpis a
příslušná evidence zůstávají samostatnou etapou právního vydání. Agent tyto
údaje automaticky nedoplňuje ani si nevymýšlí podpis nebo číslo evidence.

## Pořadí práce

1. **Požadavky a zdroje** — matice právní požadavek → metoda → implementace →
   nezávislý test → povinná část výstupu. Ověřit účinnost a změny po roce 2024.
   Oddělit měsíční historické příklady MPO 2014 od současných národních dat.
2. **Tepelná fyzika** — posoudit otevřené ISO 52016 jádro v přesně připnuté verzi,
   izolovat jeho runtime, použít výhradně explicitní lokální normové klima/profily.
   Zakázat náhradní počasí, zahraniční národní volby a nepodporované hranice.
   Více zón, geometrická a energetická návaznost, ISO 13370 a nevytápěné prostory.
3. **České hodnocení** — skutečná/reference, Uem a omezení, soustavy a ztráty,
   pomocné energie, TV, osvětlení, vlhkost, OZE, vlastní využití/export/akumulace,
   faktory, třídy a požadavky podle účelu a stavu budovy.
4. **Validace** — originály a hashe, oddělené vstupy/očekávání, publikovaná přesnost
   a tolerance, mezivýsledky i celky; historický a současný režim zvlášť. Nejprve
   diagnostikovat dvě neshody MPO 03, nepřepisovat reference. Testovat energetické
   bilance, čas, jednotky, odečet otvorů, sdílené hranice a alokaci výroby.
5. **Dokumenty** — aktuální vzor přílohy 4, úplný protokol a grafika, autor/stav,
   opatření a alternativy, strojově čitelné přílohy dle skutečně ověřeného ENEX
   rozhraní. Renderovat a vizuálně ověřit každou stránku, žádný falešný podpis.
6. **Integrace a převzetí** — asynchronní lokální API, UI a MCP, revize/otisky,
   původní podklady, opakovatelný balíček, průchod na referenci i reálném domě,
   odborná kontrola a příslušné vydání specialistou.

## Výchozí stav

Plugin 0.8.3, 119 MCP nástrojů. Samostatné měsíční výpočty ISO 52016 pro jednu
zónu včetně jednoho útlumu; MPO 01–03 jen komponenty. Šest validačních skupin,
200 shod / 202 kontrol; dvě přísné neshody MPO 03, úplné historické testy nejsou
ověřené. Hodinová data MPO 2022 uložená a hash ověřený; profily dosud nenamapované.
Žádný právně vydaný PENB ani úplný současný český výpočet.

## Průběžný záznam

### Výzkumná cesta podle tabulek EPB Center, 18. 10. 2026

Uživatel povolil pokračovat podle zveřejněných výpočtových tabulek, plné normy
dodá později. Tato větev nebude vyžadovat normový vstupní audit pro spuštění
výzkumného výpočtu a nebude tvrdit úplnost českého PENB.

1. Připnout originály EPB 3.00 a zachovat oddělení vstupů a očekávaných výstupů.
2. Doplnit výpočet desky na zemině podle Calc_GrFl včetně všech 12 měsíců.
3. Zpřístupnit opakovatelné výpočty EPB a změn vstupů přes API, web a plugin,
   včetně strukturovaných vstupů vlastní budovy, původu a výsledkového exportu.
4. Ověřit skutečné přepočty, změnu výsledku při změně vstupu, úplnost hodin,
   zachování původních referencí a viditelnost neshod a nepodporovaných částí.
5. Aktualizovat plugin a ověřit skutečný průchod instalovaným nástrojem.

- 2026-10-17: plán uložen před implementací pokračování; zjišťuje se oprávněný
  přístup k plným normám. Vývoj a veřejné referenční podklady na odpověď nečekají.

### Provedené pokračování 17. 10. 2026

- Dohledán oficiální katalog sedmi základních aktuálních ČSN, včetně
  73 0540-2:2025 a veřejných oprav 52016/52000 z roku 2023. Metadata jsou
  ověřená, plná znění a národní volby nejsou. Sponzorovaný přístup byl dohledán,
  vyžaduje osobní registraci; dostupnost konkrétních vydání není potvrzená.
  Uživatel uvedl, že přístup nemá; dotaz na přihlášení zůstává otevřený.
- Přidán vlastní hodinový citelný řešič jedné zóny bez EnergyPlus, s explicitními
  venkovními hranicemi, 5/2 uzly, kapacitou, operativní regulací, 744 h
  inicializace, otisky a kontrolou matice i celkové energetické bilance.
- Přidány české dílčí vzorce pro referenční obálku, příkon ventilátoru a
  referenční primární energii se snížením/interpolací a vážením plochami.
  Aktuální tabulky UN20 nebyly vymyšleny ani převzaty ze zrušeného vydání.
- EPB hodinové vstupy/výstupy jsou oddělené soubory s původem a hashi.
  Kontrolují se 12 měsíců, oba roční součty a všech 8760 hodin ve 4 veličinách.
  Bylo nalezeno 20 záporných hodnot ozáření ve zdroji, označeny pro výzkumnou
  reprodukci. Přísné malé numerické neshody zůstávají otevřené.
- Relevantní integrační a vývojové testy: 86 prošlo. Referenční přepočet:
  8 skupin, 217/262 shod, 45 přísných neshod; validátor správně končí kódem 1.
  Úspěšný pytest není úspěšná úplná normová validace.
- Plugin 0.8.4 byl zabalen, podporovaným CLI aktualizován a skutečně spuštěn.
  123 MCP nástrojů, z toho 16 pro PENB. Šest zaznamenaných čtecích/výpočtových
  volání prošlo přes instalovaný bridge; schémata a balíček jsou ověřené.
  Web zobrazuje neshody a aktuální přehled normových i implementačních mezer.
  Uložené dokumenty všech 9 projektů zůstaly bajtově beze změny.
- Izolovaně byl prozkoumán pyBuildingEnergy 2.1.0. Produkční řešič ho
  nepoužívá, spoléhá na již používané NumPy/SciPy; výzkumný lock a logy jsou
  v artifacts/penb-validation, nikoli v distribuovaném pluginu.

### Hledání bezplatných plných znění 18. 10. 2026

Ověřeny dvě přístupové cesty: sponzorované čtení ČAS po registraci a ČSN online
přes MENDELU (vzdáleně aktivní studenti AF/LDF/ZF, jinak vyhrazené počítače
v knihovně). Dostupnost jednotlivých vydání po přihlášení zůstává neověřená.
Odkaz ČVUT na 73 0331-1:2020 poskytuje pouze náhled. Dva veřejně indexované
odkazy vypadající jako PDF ISO přesměrovaly na obchod a vrátily HTML; nebyly
přijaty jako normové zdroje. Potvrzeny veřejné české opravy 52016/52000,
demonstrační tabulky EPB Center a bezplatná nabídka opravy DIN ISO 6946;
tyto materiály nenahrazují úplná aktuální česká znění a národní volby.
Úplná sada nebyla získána, příznaky shody ani výpočty nebyly změněny.
Podrobný přehled odkazů a stavů je v
`validation/penb/standards-access-2026-10-18.json`.

### Implementovaná výzkumná větev EPB 18. 10. 2026

- Přidáno samostatné jádro desky na zemině a rozšíření citelné hodinové
  bilance o zeminu a akumulační hmotu PART podle tabulek EPB 3.00.
- Původní SFHn se čte beze změny a bez spuštění maker. Vstupy jsou samostatně
  od očekávání; ověřují se koeficienty zeminy, 12 měsíců a všechny hodinové
  výkony a tři teploty. Podezřelý odkaz D28 zůstává zaznamenaný.
- API, web a plugin mají spustitelné příklady i vlastní explicitní JSON,
  variantu teploty vytápění, asynchronní úlohu, historii, report a export.
  Normové zadání ani dostupnost norem tento výzkumný běh neblokují.
- Reprodukční ZIP zachovává přesné vstupy, výsledky a všechny hodinové řady;
  replayer kontroluje SHA256 a verzi implementace a skutečně přepočte oba stavy.
- Deska má 106/106 shod. Celý referenční report má 337/398 shod, 61 přísných
  neshod; výzkumný běh nikdy nevytváří falešně úspěšnou normovou validaci.
- Automatické mapování celé existující geometrie, propojené místnosti,
  suterény, TZB/TUV/FVE a úplná česká reference stále zbývají. Kompletní
  nepodepsaný PENB nevznikl; nejde o dokončení hlavního cíle PENB.

### Nedokončené podmínky

Žádný z šesti celkových milníků není celý uzavřen. Stále chybí plné ověření
ČSN/národních voleb, ISO 13370, propojené/nevyhřívané zóny, české profily a
transpozice klimatu, úplné TZB/OZE, úplná referenční budova, normové zkoušky,
obsah a grafika podle přílohy 4 a skutečné ENEX rozhraní. Reálné zadání domů
také není pro PENB odborně přijaté. Nevznikl vyhotovený PENB ani úplný nepodepsaný
průkaz. can_generate_unsigned_penb=false, can_issue=false. Registr zdrojů
a otevřených kroků poskytuje GET /api/penb/compliance.

### Propojené místnosti a opětovné ověření, 18. 10. 2026, plugin 0.8.6

- Znovu přečten oficiální popis a aplikační příručka EPB 3.00. Veřejný MuZo
  je roční iterace samostatných zón s operativními hraničními teplotami,
  měsíčním RMS kritériem a výslovně volnou tolerancí; nejde o přesnou referenci
  současného společného nodálního řešiče. Originální ZIP je připnutý SHA256.
- Nový samostatný výzkumný solver řeší současně 2–20 místností, nejvýše 600
  uzlů. Každá společná příčka má jednu kapacitu, dva fyzické líce a nezávislou
  kontrolu uložené energie, rozdělených zisků a obou tepelných toků. Nevytápěný
  prostor volně mění teplotu; omezený výkon má přiznané nedotápění/přehřívání.
- Výsledky tří veřejných místností: 6019,29 kWh/rok tepla; snížení teploty
  aktivně vytápěných zón o 2 K dává 4678,27 kWh/rok. Není to dům Vranov.
  Rozdíl proti původní iteraci EPB není zamlčen: např. Z1 −88,66 kWh tepla
  a +103,25 kWh chladu. Zdroji nebyla dodatečně vymyšlena tolerance.
- Sedmnáct nových testů ověřuje uzavřené analytické obvody (220/140 W),
  nevytápěnou místnost, současné vytápění/chlazení, kapacity, akumulaci,
  sálavé zisky, obrácení příčky, oddělení zeminy od venkovních hranic,
  chybné topologie, skutečný export/replay všech hodin a toků a odmítnutí
  nekonečných/nečíselných hodnot či neúplných výsledků při opakování.
- Původních 61 přísných neshod nezmizelo. Experiment s explicitním Single
  doplňkem podílů reprodukci zhoršil a byl vrácen; žádná účelová oprava ani
  změna očekávaných výsledků/tolerancí nezůstala. Záznam je uložen v
  artifacts/epb-research/numerical-investigation-0.8.6.json.
- Web, API a instalovaný plugin mají vícezónový vstup, varianty, výsledky po
  místnostech, numerické rozdíly, partitions.csv a reprodukční ZIP. Výzkumná
  bilance se nevydává za úplné normové ověření ani za hotový PENB.

Další implementační celek: doložené české klima/profily a kontrolovaný převod
projektové geometrie do tohoto zadání; potom úplná systémová bilance a česká
referenční budova. Proudění vzduchu mezi místnostmi, latentní potřeby, celý
rozsah zeminy a úplné normové zkoušky stále chybí. Normy uživatel dodá později.


### Celý pracovní průchod do PDF, 18. 10. 2026

Implementovaný dostupný rozsah: převod skutečné uzavřené geometrie, 1–20 zón
(nejvýše 2500 uzlů), společné příčky a dvoulícové hmoty, oboustranné proudění,
nevytápěná půda a adiabatický soused, harmonická výzkumná zemina, 46 veřejných
MPO profilů s úplnými kalendáři, společné české klima a izotropní sluneční
transpozice. Systémy: deklarované účinnosti/COP, TV včetně ztrát zásobníku a
rozvodů, osvětlení, ventilátory a pomocné energie, FVE s oddělenými spotřebiči,
PV baterie a přebytkový předehřev s periodickou roční bilancí.

Sestavuje skutečný stav, pracovní českou referenci, zateplení se změnou zdroje
a alternativní tepelné čerpadlo; osm OAT přepočtů řadí vliv U stěn, U střechy,
větrání a teploty. Kandidátní referenční U nejsou vydávány za ověřenou tabulku
2025, zemina za plné ISO 13370 ani souhrnné soustavy za celé EN 15316.

API/web/MCP exportuje označený neověřený nepodepsaný pracovní dokument PDF,
prázdná pole specialisty, konfiguraci, původní projekt, uzavřené gbXML, audit,
vstupy všech fyzikálních stavů, hodinové soustavy/zóny/toky příček a ZIP s hashi.
Replayer skutečně přepočítává scénáře, citlivost i všechny exportované hodiny;
reprodukce není nezávislá normová validace. Každá neověřená část má jednu větu
s důvodem v UI/PDF/JSON. can_issue=false zůstává zachováno.

92 relevantních vývojových testů prošlo; samostatná nová sada má 8 testů,
včetně nezávislých obvodů, kalorické a elektrické bilance, českých zdrojů a
celého průchodu s PDF a replay. Původní přísný referenční report se nezměnil:
10 skupin, 337/398 shod, 61 neshod; očekávání ani tolerance nejsou upravovány.
Úplný platný PENB, aktuální úplné normy/národní volby, normové detaily zeminy,
latentní bilance, závazná forma a ověřené ENEX zůstávají neuzavřené podmínky.


### Závěrečné ověření dostupného rozsahu, 18. 10. 2026

Dokončený pracovní běh domu Vranov č. 338: projekt
ca911b49-0590-411c-ba43-6a22c9d0297a, revize 27, úloha
43f7f7e8-baee-492e-847e-004cfe3652fe. Má 14 zón / 593 uzlů / 45 příček / 5
vzduchových vazeb; běh trval přibližně 187 s před závěrečným zabalením.
Výchozí potřeba tepla 21 725,58 kWh, varianta zateplení 10 227,88 kWh;
největší pracovní citlivost je na U stěn (rozpětí 5 567,63 kWh).

Celý replay skutečně zopakoval čtyři hlavní stavy, osm citlivostních běhů a
všechny exportované hodiny soustav, zón a toků příček. Exportováno a vizuálně
zkontrolováno všech osm stran PDF, prázdné pole jména/oprávnění/data/podpisu,
17 jednovětých neověření a shoda webového PDF s kontrolním součtem manifestu.
Starší provozní poznámky včetně GPU a provozního setpointu se do zadání ani
PDF nepřenášejí; integrační test záměrně kontroluje odlišný provozní setpoint.

Plugin 0.8.11 přidává export_penb_replay_runtime: archivuje pouze skutečně
shodné backendové zdroje a replay skripty s verzemi knihoven a odmítá změněný
kód; neobsahuje modely ani licencované tabulky. Spuštění z rozbaleného kódu
mimo workspace je součástí integračního testu. Vytvořen soukromý společný
balíček replay + engine + PDF + seznam neověření s SHA256.

96 relevantních vývojových testů prošlo v dosavadních regresních a doplněných
sadách; přísný nezávislý normový/referenční report zůstává 337/398 shod,
61 neshod, beze změny tolerancí nebo očekávání. Dokumenty všech devíti projektů
zůstaly bajtově stejné. Hasička 279 se správně odmítne s jednovětým důvodem,
protože její agregované bloky nemají ověřené tepelné hranice a mají částečná
výšková napojení; nebyla nahrazena ukázkovou geometrií.

Dostupný pracovní průchod je hotový; úplný platný český PENB a normová shoda
nadále splněné nejsou a can_issue=false se nemění. Doklady a konečné soubory:
artifacts/penb-complete/final-verification-summary.json a output/.
