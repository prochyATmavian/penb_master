# Netěsné potrubí: skutečné proudy a tlak místností

Použij při doložené netěsnosti nebo nevyváženém přívodu a odvodu. Nejdříve
načti `get_penb_extended_methods`, aktuální inventář a
[aktivní soustavy](penb-active-systems.md). Tato větev nenahrazuje již
propojené [těsné potrubí](penb-ahu-ducts.md) ani
[těsnou recirkulaci](penb-recirculation.md).

`detailed_duct_leakage_flow` počítá požadované a skutečné proudy podle
rovnic4a–9 ČSN EN16798-5-1. Požadovaný odvod M5-5 je záporný, skutečný
průtok odvodního zařízení je kladná velikost. Každý terminál a únik mají
vlastní fyzické ID a zdroj. Díly činitele netěsnosti musí přesně pokrýt jeho
celou hodnotu. Každý únik patří skutečné tepelné místnosti nebo výslovně
mimo model; přívodní únik do chodby není vnější ztráta ani pouhý tepelný zisk.
Odvodní netěsnost nasává skutečný vzduch z okolí. Nedostatečný průtok zůstává
požadavkem a nenulové zařízení při nulovém požadavku potřebuje vlastní bypass.

`detailed_duct_pressure` propojuje tyto proudy s existujícím tlakovým
řešičem a současnými teplotami místností a větrem. Vyžaduje vlastní skutečné
obálky, objemy, netěsnosti a doložené tlakové oddělení všech místností bez
dalších známých proudů. Přisátý vzduch se počítá z tlakové rovnováhy, nikoli
odhadovaným počtem výměn. Referenční hustota a výška musí souhlasit;
venkovní objem, objem při pokojové teplotě a společný referenční objem nejsou
zaměnitelné. Mezimístnostní tlakové cesty tato komponenta nedopočítává.

`adiabatic_leaky_duct_state` přenáší skutečný přívod a směšuje skutečný
odvod v explicitní oblasti bez prostupu tepla/vody stěnou potrubí. Používá
aktuální pokojovou teplotu a předchozí vodní stav odvodu. Doslovná rovnice20
a výslovné normalizované hmotnostní směšování jsou samostatné volby se
zdrojem výkladu. Neuzavřený doslovný výsledek nebo přesycený proud nesmí
napájet další bilanci. Normalizace se nevydává za oficiální opravu normy;
sporný nenulový prostup rovnice19 zůstává mimo tuto adiabatickou oblast.

`leaky_duct_room_water` propojuje tento skutečný stav, tlak a implicitní
vodní akumulaci skutečných místností v jedné hodině. Zachovává samostatnou
hustotu vzduchové akumulace ISO a přenášené hmoty M5. Potřeba neupravované
místnosti není skutečná výroba páry. Předchozí vodní stav odvodu má vlastní
bilanční člen; nevytvářej fiktivní zásobník vody v potrubí. Přesycení místnosti
zůstává nevyřešeným kondenzačním požadavkem bez oříznutí vlhkosti.

`native_duct_pressure_prepare` spotřebuje přesných8760 receptů téže role,
fyzické sítě, hustoty a místností. Vrací skutečný terminálový přívod plus
vnitřní úniky a skutečný odvod plus vnitřní nasávání. Port
`active_ahu_supply.duct_pressure_airflow` je navázaný na stejnou roli, zónu,
zdrojový profil a klima jako přívod; jeho skutečný přívod musí přesně
odpovídat existujícímu tepelnému portu. Nativní i D.2 řešič z těchto známých
proudů počítají tlak a teplo při aktuální pokojové teplotě. Úniky se
nepřidávají podruhé jako zisky a nenahrazují je domnělé vstupní průtoky.

`central_unit_treatment` předpovídá jednu skutečnou úpravu vzduchu před
rozdělením do potrubí: ohřívač, chladič, zvlhčovač, jejich kapacity a tepelnou
bilanci. Používá skutečný CELÝ průtok jednotkou včetně pozdějších úniků.
Vstupní stav, cílové meze, zařízení a polohy mají vlastní zdroje; metoda
nevymýšlí virtuální místnost nebo její akumulaci. Pro zdroj páry zachovej
přesné současné metody ze schématu a vlastní skutečnou/referenční roli.
Výroba páry zahrnuje i vodu později uniklou ven; její elektřina není ideální
potřeba místností. Chybějící ohřívač nebo omezený výkon ponechá dosažený stav
a nepokrytý požadavek. Elektrický vstup vytápění/chlazení a ventilátory se
musí doplnit vlastní zdrojovou knihou jednou. Samostatná cílová teplota
nepotvrzuje zónové řízení ani konečný PENB.

Pro doložené skutečné jednotky nyní použij v běžné pipeline
`ahu[role].method=source-bound-detailed-leaky-AHU-annual-v1` podle
`get_penb_pipeline_schema`; komponentní JSON sám není roční profil.
`zones` jsou VŠECHNY skutečné pokojové vodní stavy, včetně pasivních;
`devices` jsou jediné fyzické jednotky s vlastní sítí, výměníky, ventilátory,
zdrojovou dodávkou `source` a jedinou účetní místností
`equipment_owner_room_id`. Pro tento profil se nepřidává druhá role do
starého `coil_supplies` ani další `supply_ducts` přes tutéž síť.

Pro odvození provozních průtoků vyplň `network.operating_flow_control`
podle schématu: rovnice23/24 podporují NO_CTRL, ON/OFF_CTRL, MULTI_STAGE
a VARIABLE. NO_CTRL běží nepřetržitě a nemá skrytý signál obsazenosti;
ostatní režimy potřebují vlastní8760hodinový `operation_fraction`.
Skutečné stupně/minimální podíl mají vlastní zdroj, nenahrazuj je odhadem.
Přísné nerovnosti stupňové regulace jsou zachované podle tištěných rovnic;
neinterpoluj je ani nepřidávej nezadané omezení jmenovitým průtokem.
Odvozené skutečné řady může profil dopočítat bez ručního přepisu; dodané
řady musí zvolené regulaci přesně odpovídat. Při změně řízení nepřenášej
staré vypočtené řady jako nové měření. Jmenovitý přívod řízení stejné jednotky
musí souhlasit s jejím `documentary_rating`; neurčitý společný štítek systému
nenahrazuje štítky jednotlivých zařízení.

Nenulový chod při nulovém požadavku všech terminálů potřebuje vlastní
skutečné rozdělení: buď doložené podíly vstupního průtoku skutečných větví
`zero_request_supply_branch_distribution` / `zero_request_extract_branch_distribution`,
nebo skutečnou venkovní cestu `zero_request_supply_outdoor_bypass` /
`zero_request_extract_outdoor_bypass`. Podíly pokrývají přesně všechna
fyzická ID terminálů, mají součet1 a mohou mít vlastní hodinový průběh;
netěsnost každé větve se zachová. Neodvozuj je z nulových hygienických
požadavků a stejný celý proud nerozděl současně do větví i do obtoku.
Venkovní cesty mají fyzické ID a zdroj,
nezastupují netěsnost, místnost, recirkulaci ani nedefinované dělení rovnic6/7.
Přívodní obtok odvádí skutečně upravený vzduch ven; odvodní nasává skutečný
venkovní stav. Celý výměník, ventilátory i odcházející teplo/voda se stále
počítají. Bez doložené cesty nelze vymyslet bypass, přiřazení vzduchu k
místnosti nebo nulu spotřeby. Běžná jednotka s doloženým proudem do
místností tím nezískává domnělý venkovní bypass. Nepokrytý mechanický terminálový požadavek
zůstává požadavkem, i když tlaková infiltrace doplní venkovní vzduch.

Každá místnost potřebuje doložený nativní tlakový okraj, objem, výšku,
počáteční obsah vody, RH meze a samostatné skutečné přirozené/infiltrační
pozadí. Součty požadovaných terminálů všech jednotek musí odpovídat
původnímu normovému mechanickému požadavku, ale jejich skutečný přívod a
odvod se dopočítají z provozních průtoků a úniků. Více jednotek se sčítá
PŘED jednou tlakovou a vodní bilancí místnosti. Pasivní příjemce úniku
nezískává fiktivní ventilátor, výměník ani jmenovitý výkon; zcela nepřipojená
pasivní místnost zůstává bez aktivního přívodního portu. Pozadí se nemaže,
akumulace ISO a přenášená hmota M5 mají vlastní hustoty.

Řízení vlhkosti vyžaduje vlastní společné meze/zdrojovou kritickou místnost
a výslovné pořadí skutečných jednotek; prioritu nevyráběj podle výsledku.
Roční predikce opakuje744hodinový rozběh a8760hodinový rok, zachovává
předchozí vodní stavy všech místností a skutečnou venkovní vodní bilanci.
Přesycený přívod/odvod nebo nepokrytá kapacita zůstává požadavkem; obsah
vody se neořízne. Úprava i ventilátory používají celý skutečný průtok
jednotkou včetně pozdějších vnějších úniků. Ohřev M5 se nepřičítá k potřebě
místností M2, ale jednou k vlastnímu zdroji energie. Účinnost vodního rozvodu
ke skutečnému výměníku nenahrazuje ani neopakuje vzduchovou ztrátu.

Použij obvyklou přípravu zdrojových vstupů, jediný revizní zápis a preview/run,
nikoli ruční přepis otisků. Hlavní iterace spotřebuje skutečný tlak/teplo,
čerpá zdrojovou energii a oddělené přívodní/odvodní ventilátory, část E znovu
předpoví jednotky bez zisků a G eviduje fyzická zařízení pouze jednou.
`documentary_rating` patří konkrétní jednotce; odhad má důvod a není doklad.
Chybějící štítek nenahrazuj špičkou průtoku ani jmenovitým průtokem ventilátoru.
Nerovné proudy se pro G nezprůměrují: každý ventilátor má vlastní proud/SFP.
Je-li doložen provozní podíl hodiny, G rozliší jeho součet od počtu hodin s
nenulovým průměrným průtokem; nepřičte provozní podíl do energie podruhé.
Polovina každé hodiny znamená50% dobu provozu a vlastní průtok za chodu,
nikoli100% dobu s polovičním průtokem. Označený odhad štítku zůstává odhadem
také v dokumentu; samostatná pomocná elektřina se nevydává za SFP ventilátoru.

Pro skutečné výrobkové funkce ventilátorů použij samostatné
`fan_operating_control` jednotky a `supply_fan.product_performance` /
`extract_fan.product_performance` podle schématu. Každý ventilátor má
právě jednu metodu elektřiny: dosavadní doložené SFP, nebo vlastní
výrobkové funkce72–75. Neponechávej současně druhý činný vstup SFP.
Přívod i odvod mají vlastní účinnost, tlaky a jmenovitý bod, společné
SYS_TYPE/FAN_CTRL však musí odpovídat skutečným větracím zónám.

Podporované jsou SINGLE_ZONE NO_CTRL/DIRECT a MULTI_ZONE
NO_CTRL/CONST_PRES/MIN_PRES. Relativní funkce účinnosti a případně
tlaku mají vlastní výrobkový zdroj podle EN ISO5801, výslovnou platnou
oblast a buď doložený polynom, nebo doložené kusově lineární body.
Nevymýšlej národní výchozí charakteristiku, neextrapoluj a neměň
jmenovitý bod, aby vyšla spotřeba. Návrhový tlak, jmenovitý tlak a
regulovaný podíl jsou různé údaje; schéma vyžaduje vstupy příslušné
zvolené rovnici. Skutečný jmenovitý bod musí souhlasit se štítkem
a provozní regulací stejné jednotky.

MIN_PRES potřebuje vlastní návrhová maxima všech skutečných větracích
zón `terminal_design_maximum_supply_by_ventilation_zone_m3_h`.
Rovnice11a používá skutečné terminálové proudy podle6, se součtem
terminálů stejné větrací zóny; nepoužívej maximum naměřeného roku,
původní hygienický požadavek ani domyšlenou stejnou návrhovou hodnotu.
Při nulových požadavcích zůstává nutné doložené skutečné rozdělení větví
nebo venkovní bypass.

Rovnice72–75 zde vyhodnocují skutečný hodinový průměr jednotkového
průtoku; provozní podíl již obsahují23/24 a nesmí se přičíst podruhé.
Tento výpočetní bod nepřeznačuj na nedoložený okamžitý bod za chodu.
Přesto se zvlášť kontroluje, zda vlastní podhodinový průtok nepřekračuje
výrobkový rozsah. Nulový průtok musí mít doloženou hranici vypnutého
ventilátoru a případná pohotovost patří do samostatné pomocné elektřiny.

Stejná vypočtená elektřina ventilátoru se použije jednou v knize větrání;
její doložený podíl zahřívá skutečný celý přívod a ovlivní ohřívač před
rozdělením do potrubí. G znovu ověří vlastní funkce a skutečný objem.
Uvedené SFP této větve je efektivní roční elektřina dělená skutečným
objemem, nikoli předstírané jmenovité SFP výrobku. Skutečné výrobkové
křivky se nesmějí zkopírovat do předepsané české reference; její
dosavadní metoda zůstává samostatná. Bez zdrojové volby a příslušné
přejímky není celý PENB schválený.

U netěsné skříně jednotky použij `devices[].external_casing_leakage` podle
živého schématu. Vybraná návazná větev bez ZZT/recirkulace rozlišuje vlastní
činitele skříně, skutečný průtok ventilátoru a průtok do potrubí podle
rovnic25–28. TřídaL2/L3 není číselný činitel a tabulkaB.5 ZZT není náhradou
měření nebo doloženého výpočtu skříně. Každý únik má fyzické ID, zdroj,
celý rozdělený podíl a skutečného příjemce/dárce. Vnější okraj zde znamená
skutečné venkovní počasí; nevyměň za něj neznámou sousední místnost.

Aktuální vybrané umístění má přívodní netěsnost až za úplnou úpravou
vzduchu včetně doloženého tepla ventilátoru a odvodní nasávání před
konečným odvodem bez ZZT. Prostup tepla/vody stěnou skříně musí být pro
tuto větev výslovně doložený jako nulový; jiné polohy, vedení stěnou a
vnitřní křížové úniky ZZT zůstávají dalšími doménami. Přívodní únik do
technické místnosti je vzduchový proud se skutečným dosaženým T/x;
odvodní nasávání bere její aktuální teplotu a předchozí vodní stav.
Nejde pouze o wattový zisk a energetický účetní vlastník není automaticky
fyzickým příjemcem úniku. Nevytvářej fiktivní místnost jednotky.

Výměníky a pára zpracují celý skutečný průtok jednotkou, ventilátory mají
vlastní průtok včetně skříně, zatímco místnosti/nativní tlak spotřebují
skutečné potrubní i skříňové cesty. Teplo a voda unikající ven zůstávají
částí stejného zdrojového rozpočtu; neodečítej je z výroby ani je nepřidávej
podruhé jako další energii. Při částečném provozu ověř i skutečný průtok
za chodu vůči vlastnímu výrobkovému rozsahu, nikoli pouze hodinový průměr.
G má jednu fyzickou jednotku a samostatně označené skříňové/kanálové úniky
a obtoky, část E znovu počítá vlastní skutečný přívod.

Pro normové ztráty jednotky bez ZZT/předehřevu použij samostatný zdroj
`devices[].normative_generation_loss` podle živého schématu. Nelze jej
kombinovat se skutečnými skříňovými cestami `external_casing_leakage`
téže jednotky: stejný přenos by se započetl dvakrát. Plocha a součinitel
prostupu každé strany mají vlastní zdroj a výslovnou jednotku W/(m².K)
nebo kW/(m².K); převod probíhá právě jednou. Vlastní číselné činitele
skříně upraví průtok ventilátorů i celé úpravy vzduchu.

Rovnice85a používá teplotu skutečné přijímající vytápěné místnosti
`recipient_thermal_zone_id`, nikoli venkovní počasí pod podobným symbolem.
Rovnice85b potřebuje doloženou teplotu neupravovaného okolí a obsahuje
také odvodní netěsnost;86b předává do M2 nulu. SUP;hr je zde venkovní
stav PŘED výměníky, nikoli dosažená konečná přívodní teplota. Odtah
používá současnou směsnou teplotu skutečného potrubí; při nulovém
odtahu má vlastní zdrojovou teplotu, kterou nelze automaticky vynulovat.

Záporné i kladné85/86 se zachovávají. Podepsané teplo86 vstupuje jednou
do M2 skutečného příjemce; přijatá větev výslovně požaduje doložené čistě
konvektivní sdílení. Není druhou energií ohřívače M3 ani kladným ziskem
po oříznutí záporné části. Příjemce pouze tepla není vlhkostní akční
místnost nebo fiktivní ventilátor. Hlavní iterace i přepočet bez zisků
znovu počítají tepelný port z vlastních aktuálních teplot. Vlastní
závislost tohoto tepla na teplotě příjemce je navázaná zdrojovým
`convective_heat_feedback` na tentýž nativní přívod: kladný součinitel
se řeší v diagonále tepelné matice a odpovídající zdrojový člen na pravé
straně. Proud vzduchu se kvůli tomu nezvyšuje. Tato volitelná návaznost
platí ve společném i D.2 řešiči a brání cyklování prosté vnější iterace
v místnosti s vypnutým vytápěním. Koeficient ani referenční teplotu
nepřepisuj ručně z jiného výsledku.

Tabulka4 nevydává dodatečné skříňové pokojové proudy této standardizované
aproximace. Korekční proud proto zůstává výslovným samostatným řezem
modulu M5 se svým vodním účtem, nikoli domyšlenou infiltrací či vzduchem
do přijímající místnosti. Uzavřený účet tohoto modulového rozhraní se
nevydává za skutečnou vodní bilanci celé budovy. G odděluje podepsané
ztráty/využitelné teplo, fyzické skříňové cesty a energii zdroje.

Zemní předehřev/předchlazení vzduchu má vlastní volitelný zdroj
`devices[].ground_air_preheater` a odpovídající `unit_air_boundary`
podle živého schématu. Nezaměň jej s modelem podlahy nebo suterénu
ISO13370. Potřebuje vlastní geometrii, stejné paralelní trubky, vlastnosti
zeminy a časový posun. C2–C4 používají průměr a nejvyšší měsíční průměr
STEJNÉHO8760hodinového počasí; jednoznačné nejnižší měsíční období může
využít tabulkuC.1, jinak potřebuje vlastní doložený čas. Nezadávej
konstantní teplotu zeminy ani ručně přepsanou řadu z jiné lokality.

Metoda U je výslovná: buď doložené U vztažené k vnitřní ploše, nebo
číselně doslovná C.5 označená jako vyžadující rozměrové ověření.
V dodaném tištěném C.5 je rozpor rozměrů odporů; nevyměň tento vztah
potichu za fyzikálně odvozený vzorec z odborného článku a netvrď,
že je tím normový výklad uzavřený. Dokument/PENB musí ponechat použitou
volbu a neověřenou C.5 viditelnou. C6 dovoluje vlastní zjednodušení
průměrné teploty v potrubí venkovní teplotou.

C1 upravuje skutečný CELÝ jednotkový průtok před ohřívačem/chladičem.
C7–C10 mohou odvést kondenzát; je to samostatný odvod vody do okolí,
nikoli záporná výroba páry nebo oříznutí pokojové vlhkosti. Bypass má
výslovně doložený model směšování suchých hmot po výpočtu C1 a regulaci32;
nepředstírá se jako nevyřčená oprava normy. Namrzající kondenzát zůstává
požadavkem na odpovídající fázovou metodu. Není-li chladič, cíl přívodu
pod skutečně dosažitelnou teplotou musí zůstat nesplněný, ne vést k
vymyšlenému chlazení nebo potlačení varování.

Roční predikce, skutečné pokojové vodní bilance a přepočet bez zisků
použijí týž aktuální zdroj a počasí. Ohřev/předchlazení podle76 se
nepřičte podruhé do M2/M3; jeho účinek již mění skutečný přívod a energii
výměníků. Tlaková ztráta zemního výměníku musí mít doložené zahrnutí ve
vlastním celkovém tlakovém/SFP účtu ventilátorů, ne druhou elektřinu.
G a PDF rozlišují kladný ohřev, předchlazení, podepsané saldo, kondenzát
a zdrojovou metoduU. Skutečný zemní výměník se nekopíruje do české
reference bez vlastní normové volby. Samostatná referenční/přejímací
omezení a neověřený rozměrový výkladC.5 zůstávají výslovné.

Tato zapojená větev má zatím výslovný rozsah adiabatických potrubí,
tlakově oddělených místností a jednotek bez vnitřních úniků a recirkulace;
zemní předehřev a deskové ZZT mají vlastní zdrojové větve popsané zde. Další příslušné domény zůstávají ve
vývoji; úplnost větrání ani PENB není potvrzená. Nezávislé české referenční
metody a normová přejímka se tím neudělují. Reference připrav samostatně,
nepřeznačuj skutečnou jednotku. Dosavadní vyvážená roční vodní větev nový
nevyvážený port dál výslovně odmítá; nový profil je samostatný výpočetní
postup, nikoli obejití této kontroly.


## Skutečné deskové ZZT s vlastním odpadním proudem

Použij při vlastním `devices[].heat_recovery` v detailním ročním profilu,
ne jako skrytý roční skalár rekuperace. `unit_air_boundary` musí přesně
odpovídat zdroji podle aktuálního schématu. Výrobek EN308 má vlastní
jmenovitou teplotní účinnost, jmenovitou i návrhovou rychlost, vlastní
jmenovitý průtok a doložené C1/C2 opravy rychlosti42. Nepřebírej návrhové
maximum ze skutečného ročního maxima ani výsledek z jiné jednotky.

39a/40–43 používají celé skutečné SUP/ETA průtoky po korekcích, nikoli
průměr obou ventilátorů nebo jen pokojový požadavek. Vratná teplota
vzniká z aktuálních pokojových teplot a vlastních přisávaných úniků,
vratná voda ze stejných předchozích pokojových stavů jako skutečná vodní
bilance. Zemní předehřev, je-li doložen, je před ZZT. Ohřívač/chladič
přebírá skutečný stav za ZZT a přívodní ventilátor za úpravou má svůj jediný
teplotní vzestup. Doložený podíl tepla ETA ventilátoru před ZZT se
nepřidává podruhé k jeho elektřině. Hranice EN13141 celé jednotky se
nepřeznačuje na zdejší EN308 jádro.

Zvol buď vlastní oblast bez námrazy, nebo doložené výsledné přímé
odmrazovací účinnosti46 se dvěma skutečnými teplotními mezemi. Přímé
účinnosti se neopravují podruhé činiteli40. Nevymýšlej protimrazový
předehřívač a jeho elektřinu/palivo. Nevyhovující teplota odpadního
vzduchu, kondenzace/led nebo překročení kapacity pasivního proudu musí
zůstat konkrétním nesplněným požadavkem, nikoli oříznutou účinností.

Řízené39b–d mají výslovnou volbu zdrojového výkladu nejednotných
teplotních symbolů; zatím se nevydávají za potvrzenou normovou opravu.
Nepřímý obtok48c má navíc povinnou volbu: doslovná tištěná48c nebo
zdrojově deklarovaná kapacita skutečného odpadního proudu s označením
vyžadujícího normového ověření. Při plně venkovním proudu první používá
poměr qSUP/qETA, druhá qETA/qSUP; při nerovnováze nejsou stejné.
Například vstupy0/20°C, minimum odpadního vzduchu12°C a SUP/ETA100/50m³/h
dávají meze16°C a4°C. Doslovnou variantu neopravuj potichu a nepovažuj
žlutě označenou buňku D104 demonstračního XLSM za oficiální opravu ČSN.
PDF/G musí tuto neověřenou volbu ponechat viditelnou.

Odpadní teplota se kontroluje samostatnou rovností energie mezi oběma
skutečnými proudy a stejným ETA ventilátorem. Tato desková větev
nepřenáší vodu45c, neodvádí skrytý kondenzát a neobsahuje křížový únik.
Dosavadní fyzická skříň se svou výslovnou noHR hranicí se s ní nekombinuje.
Pro85/86 lze zvolit novou vlastní `recovery-generation-loss` metodu:
SUP je skutečný stav za ZZT a vlastní nativní diagonála obsahuje také
derivaci tohoto stavu podle skutečného podílu odtahu přijímajícího pokoje.
Roční přepočet bez zisků tuto vazbu počítá znovu, nikoli z profilu základu.

G/PDF vykáže skutečný výrobek, řídicí a protimrazovou volbu, získané teplo
a chlad77 a tentýž účet ventilátorů. ZZT je ve skutečném přívodu a energii
výměníků; nepřičítej jej podruhé do M2 nebo zdroje. Jmenovitou η výrobku
nevydávej za sezonní český referenční parametr. Skutečný výrobek se bez
samostatné české metody nekopíruje do reference. Celé větrání ani PENB
tím nezískává nezávislé normové přijetí.


## Rotační ZZT, přenos vody a vlastní pohon

Použij pro vlastní typ ROT_NH/ROT_HYG/ROT_SORP v `devices[].heat_recovery`
a odpovídající rotační hranici jednotky. Potřebuje samostatné jmenovité
teplotní a vlhkostní parametry, úplné doložené konstanty přílohyD,
nejvyšší otáčky, příkon motoru a skutečnou dobu jeho chodu. C8 je právě
u hygroskopického typu. Rotační zdroj se bez dokladu nevydává za těsné
jádro: tato větev výslovně potřebuje nulový přenos suchého vzduchu,
purge/carryover a křížové úniky, bez vnějšího odvodu kondenzátu. Jiné
fyzické hranice zůstávají samostatnou otevřenou metodou.

NO_CTRL používá vlastní jmenovité otáčky. U řízení SPEED výslovně
rozliš tištěnou D.3 od řešení definující D.1. V dodané D.3 znaménko
u členu C3 vede pro obvyklé operandy k nereálné mocnině; tento výsledek
nesmí být potichu změněn na nulu nebo na opravený vzorec. Volitelný
zdrojový řešič monotónně hledá reálné otáčky podle D.1 a kontroluje
její reziduum proti vlastnímu požadavku D.2/D.4. Volbu a dosud
nepřijatý normový výklad ponech v G/PDF viditelný; neoznačuj jej
za oficiální opravu normy nebo nezávisle potvrzenou přejímku.

Při zastaveném rotoru platí doložená samostatná fyzická hranice
nulové výměny; nepoužívej záporný f_n, který doslovná D.1 může dát
při nule. Motor může mít doložený chod i bez průtoku, ale tím nevzniká
dosažený přívod ani přenos tepla/vody. 88a používá skutečnou dobu
motoru jednou; stejný provozní podíl se znovu nenásobí do již
průměrných vzduchových toků. Při částečném chodu musí doba průchodu
vzduchu odpovídat zvolenému zdrojovému regulátoru jednotky.

D5–D10/44/45a vypočítají aktuální přenos vlhkosti. Voda se odebere
ze stejného skutečného odpadního proudu, nikoli z dalšího ideálního
zvlhčovače. Skutečný ohřívač/chladič/zvlhčovač přebírá stav za ZZT;
roční globální voda odděluje přenos rotoru, případný kondenzát zemního
výměníku, skutečné parní/odvlhčovací zdroje a předchozí pokojovou vodu.
Překročená zásoba páry, nasycení nebo led se neřeší oříznutím x.
77 obsahuje samostatné citelné i latentní teplo; motor88a se započte
jednou do pomocné elektřiny větrání, vedle obou skutečných ventilátorů
a ostatních doložených regulátorů. Jeho vnější teplo není další
přívodní ventilátor nebo zisk místnosti. Přepočet bez zisků používá
čerstvé vratné teploty/vodu a znovu řídí otáčky.


## Kapalinový okruh ZZT a tlakově přiřazená elektřina

PUMP_CIRC má vlastní `heat_recovery` zdroj a kapalinovou hranici
jednotky. Jmenovitá účinnost a rychlostní opravy40–43 patří vlastnímu
výrobku; nejvyšší přenášený výkon se přebírá z návrhu nebo dokladu,
nikoli z roční špičky výpočtu. Příkon skutečného ohřívače zůstává
samostatný a není tímto výkonem ZZT.

88b potřebuje vlastní měrnou elektřinu čerpadla s výslovnou jednotkou
Wh/m³ nebo kWh/m³, minimum částečného zatížení a nejvyšší přenášený
výkon. Převod1000 se provede právě jednou; číselnou hodnotu0,03
bez podkladu nepřeznačuj na jinou jednotku. V tištěné88b zůstává
podepsané Q77, takže při získávání chladu působí zadané minimum;
nenahrazuj je neoznačeným abs(Q). Překročení doložené kapacity
zůstává požadavkem, nikoli potichu upravenou účinností.

Skutečný přepínač `pump_enabled` je typovaná logická hodnota nebo
její8760hodinový plán. Není číselným operandem a hodnota1 jej
nenahrazuje; ostatní číselné vstupy nadále nesmějí být booleovské.
Vypnutý okruh má doloženou nulovou výměnu, teplo motoru mimo upravovaný
vzduch a při nulovém přívodu nulovou88b. Případná doložená pohotovostní
spotřeba patří samostatným regulátorům. Čerpadlová energie je jednou
pomocnou elektřinou větrání vedle obou ventilátorů, rotoru a dalších
skutečně instalovaných zařízení; nevzniká druhý zisk M2 nebo teplo
o pár wattů navýšeného ohřívače. Regulovaný kapalinový okruh má
výslovně doložený teplotní výklad39 a jeho neuzavřená přejímka
zůstává v G/PDF viditelná.

### Kapalinový okruh s nepřímým elektrickým předehřevem

Pro skutečnou společnou47/77/88b/90 použij `controlled_liquid_loop`, vlastní
`INDIRECT_PREHEAT` se skutečným předehřívačem a výslovnou
`indirect_preheat_pump_boundary`
`own47_90_air_preheater_formal77_for88b_free_transfer_for_recovery_capacity`
s `indirect_preheat_pump_basis`. Nepřebírej tím vzduchový obtok48c,
rotační odmrazovací funkci ani společný zemní předehřev bez jeho návaznosti.

Předehřívač má vlastní příkon, provoz a skutečný vstup. Kapalinový okruh
má vlastní přepínač a měrnou elektřinu čerpadla. V88b použij normové77,
které podle zvolených teplotních operandů zahrnuje i předehřev; nakoupené
teplo současně nevydávej za volný přenos samotného výměníku. Proto dolož
odděleně `maximum_free_recovery_output_kw` s vlastním podkladem
`maximum_free_recovery_output_basis` a příslušný jmenovatel
`maximum_recovery_output_kw`/basis pro88b. Definici výkonového údaje
nepřejmenuj bez podkladu; neodvozuj ani jednu mez z dosažené roční špičky.
Překročení kterékoli použité meze zůstane požadavkem a nevyřeší se oříznutím
88b, záměnou jmenovatele nebo dodatečným bezplatným teplem.

Při vypnutém čerpadle je přenos okruhu nulový; skutečně řízené těleso může
mít vlastní odběr. Při omezeném předehřívači se předá dosažená teplota a
skutečný zbytek požadavku. Společná39 teplotní citlivost v85 zahrnuje
skutečný předehřev a vlastní řízení, nikoli ideální požadovanou teplotu.
V G/PDF zkontroluj `indirect_preheat_pump`, obě zdrojové výkonové definice,
samostatný volný přenos a jeden společný účet elektřiny87. Jejich správný
přenos nenahrazuje nezávislou českou referenční a normovou přejímku.

Pro kterýkoli skutečně instalovaný deskový/rotační/kapalinový výměník
lze doložit `heat_recovery_fan_pressure_allocation`. 89 potřebuje
vlastní návrhový součet tlakových ztrát ZZT a skutečné návrhové tlaky
SUP/ETA. Je to POUZE část stejné elektřiny obou ventilátorů72:
nepřiřazuje se z motoru/čerpadla/ostatních regulátorů87 a nepřičítá
se podruhé k dodané energii. Součet tlaků musí být kladný a podíl
ZZT nejvýše celý; jsou-li stejné návrhové tlaky použity ve výrobkové
regulaci ventilátorů, musejí odpovídat. G/PDF kontroluje přiřazenou
část proti skutečnému celému účtu ventilátorů. Tento pomocný údaj
sám nevytváří instalované ZZT ani referenční zařízení.


## Předepsané porty M5 a vnější fáze odpadního vzduchu

Pro deskové, rotační i kapalinové ZZT rozliš vlastní deklarovanou hranici
`air_boundary`. Původní suchá fyzikální větev počítá vnější odpadní stav
bez kondenzátu a zachovává všechny své fázové i kapacitní podmínky.
Výslovná varianta `normative_M5_ports_…` používá předepsané porty tabulky4
ČSN EN16798-5-1, stejné rovnice39–49/77/88 a celkovou odcházející vodu;
neprohlašuje však obecný vnější stav teploty, páry, kondenzátu nebo ledu
za dopočítanou fyzikální veličinu. Volba musí odpovídat požadovanému
rozsahu a zdroji metody, nikoli sloužit ke skrytí chybného výrobku.

Suchý extrapolovaný odpadní stav je v této variantě jen samostatnou
diagnostikou. Skutečné přívodní nasycení, dostupná voda v odvodu, podmínky
výrobku/protimrazového režimu a pokojové/akční požadavky se nadále kontrolují;
nezaměň je za tuto diagnostiku. Výstup skutečné odpadní teploty/vlhkosti
a fyzikálního rezidua je prázdný, nikoli falešná nula; algebraický suchý
odhad má vlastní označení a nesmí potvrzovat celkovou fyziku výfuku.
Intervaly tabulky4 jsou podle její poznámky praktické a informativní,
nenahrazují podepsanou rovnici77 oříznutím chladicího toku.

Stejný výběr zdroje ověř v současném ročním M2/M5, účtech zdrojů,
přepočtu bez zisků a G/PDF. G musí sdělit, že fázové rozdělení výfuku
není řešeno. Výběr modulové hranice neuděluje odborné přijetí, českou
referenční konvenci ani úplnou normovou přejímku PENB.


## Zdrojová teplotní regulace29

Pokud aktuální schéma nabízí `supply_temperature_control`, přebírej vlastní
nastavení regulátoru, nikoli předpočítanou dosaženou teplotu. Zvol právě
jednu z možností: původní doložený8760hodinový teplotní plán se svým
zdrojem, nebo nový typovaný regulátor s vlastním `source_basis`.
Nekombinuj oba a nepřenášej konfliktní druhý zdroj regulace.

CONST přebírá vlastní nastavenou teplotu29a. ODA_COMP potřebuje minimum,
maximum, činitel f_e, kompenzaci a výslovný výklad operátoru29b; řídí se
stejným současným fyzickým počasím, nikoli jinou řadou připravenou k dorovnání
roční energie. Dodané české znění tiskne `f_e + venkovní teplota + offset`;
EPB Center navrhuje násobení, ale výslovně nejde o vydané corrigendum.
`printed29b_additive` zachová číselně sčítání. Násobná zdrojová varianta
`source_declared_multiplicative_review_required` potřebuje samostatný
`law_interpretation_basis`, například doložený výrobkový regulační vztah
s označeným výkladem. Ani doslovná nebo zdrojová volba neuděluje přijetí
české normové metody. Chybějící volba v dřívějším zadání zachová dosavadní
čísla, ale výstup ji výslovně označí jako nezkontrolovaný zděděný násobný
algoritmus; takové implicitní zadání nově nevytvářej. Původní data neměň
kvůli skrytému srovnání výsledku a nerozhodnutý normový výklad nezaměňuj za
běžný chybějící parametr domu, který má uživatel odhlasovat. Ověř tutéž
volbu a neuzavřenou přejímku v hodinové knize, G i PDF.

LOAD_COMP přebírá
skutečný zdrojový požadavek rozvodu M5-5 před kompenzací ventilátoru29c;
není tím doloženo automatické odvození požadavku z tepelné zátěže M2.
V každé hodině se odečte právě skutečné zvýšení teploty stejným již
započteným přívodním ventilátorem a výkon výměníků zůstává fyzicky omezený.

Vybraná NO_CTRL větev deklaruje nepřítomné ohřívací, chladicí, zvlhčovací
a parní akční členy; upstream zemní a zpětné výměníky musejí mít vlastní
NO_CTRL. Nezdědí štítkový výkon neinstalovaného ohřívače. Dosažená teplota
vzniká z aktuálního počasí, případného ZZT/zemního výměníku a ventilátoru;
požadovaná teplota je prázdná, nikoli nula ani kopie výsledku. Bez průtoku
není ani dosažený přívodní stav. Další kombinace NO_CTRL s aktivní úpravou
vlhkosti vyžadují vlastní návaznost53/67 a tato větev je nesmí předstírat.

Nová výslovná hranice `no_temperature_coils_independent_humidifier_no_thermal_setpoint`
dovoluje samostatný skutečný parní nebo adiabatický zvlhčovač při NO_CTRL
bez instalovaného ohřívače/chladiče. Má vlastní vlhkostní regulaci a zdroje;
nevytvářej pro ni teplotní plán kopií dosažené teploty. Přívodní voda65/66
a tentýž ventilátor určují skutečný stav. Podle53a/67a však zůstává interní
požadavek na kompenzaci adiabatického ochlazení: bez dohřevu je celý nesplněný,
nikoli vymazaný, dodaný nebo nakoupený. Doložený jmenovitý vstup zvlhčovače
je přípustný, zděděný výkon neinstalovaného teplotního výměníku ne.
Přesycený stav potřebuje vlastní fázovou metodu; nepřizpůsobuj mez nebo
výkon tak, abys předstíral splněný požadavek konkrétní budovy. Ověř zvlášť
nesplněnou vodu a nesplněný interní dohřev, skutečně chladnější vzduch vM2,
jednu páru/palivo nebo čerpadlo92/93 a tutéž informaci vG/PDF. Tato vlastní
skutečná větev není automatickou českou referencí ani obecnou NO_CTRL
metodou s dalšími teplotními výměníky.

Varianta `internal_53a_54_67a_control_without_external_temperature_setpoint`
umí také vlastní ohřívač před nebo za zvlhčovačem:67a obnovuje teplotu
před vlhkostní úpravou, ale nevytváří vnější teplotní plán. Skutečnou
kapacitu, polohu a přiřazení účelu dohřevu převeď se zdrojem; množství
vG musí být požadavek = dodávka + nesplněný zbytek. Chybějící výkon
neobcházej ideálním palivem ani příznakem přijetí. NO_CTRL s chladičem
53a/54/61 potřebuje níže uvedený vlastní zdrojový M4 regulátor; původní
řízenou53b nelze pouze přejmenovat na NO_CTRL. Původní řízený chladič
a jeho výsledky neměň.

Ve stejném ročním zdroji, přepočtu bez zisků a G/PDF ověř skutečný režim,
oddělený požadovaný/dosažený rozsah, jednu elektřinu ventilátoru a pouze
skutečně dodané teplo/chlad. Zdroj regulátoru neuděluje odborné přijetí
metody ani nenahrazuje samostatnou předepsanou českou referenci.


## Nepřímá protimrazová ochrana předehřívačem47b

Vybraný skutečný deskový výrobek nabízí `frost_protection.method =
INDIRECT_PREHEAT` s vlastním typovaným `preheater`. První zdrojová větev
má přímý elektrický odporový předehřívač, všechen jeho vstup do stejného
venkovního proudu, bez zemního předehřevu. Má vlastní jmenovitý příkon,
zdrojový provozní podíl a hranice účtování; jeho výkon není výkonem hlavního
ohřívače. Kapalinový výrobek vyžaduje vlastní společnou větev popsanou výše; nepřenášej tuto deskovou větev do rotačního výrobku nebo
jiného zdroje bez jejich samostatné návaznosti. Provozní podíl musí patřit
stejné době skutečného průchodu vzduchu; průměrný průtok se jím nenásobí
podruhé. Regulátory91 jsou samostatně ve stávajícím doloženém účtu jednotky.

Doslovná47b/49 používá poměr SUP/ETA a současný vratný stav včetně tepla
téhož odvodního ventilátoru. Poměr nesmí být potichu obrácen podle fyzikální
intuice. Skutečný předehřev je omezen vlastním výkonem a dobou; nedosažená
protimrazová teplota zůstává požadavkem i tehdy, když hlavní ohřívač později
splní teplotu přívodu. Bez dvoustranného provozu ZZT není jeho potřeba
předehřevu odvozena a při nulovém přívodu není dosažená teplota proudu.

Rozliš tři knihy: čisté fyzikální teplo odebrané z odvodu, dodané teplo
předehřívače a formální77. Tištěná77 má základ před protimrazovým
předehřevem, takže v této variantě obsahuje i nakoupené teplo; není celé
bezplatným zpětně získaným teplem. Tištěná90 má základ venkovní teploty
a žádný jmenovatel účinnosti. V uvedené přímé elektrické větvi bez zemního
výměníku proto stejná skutečná elektřina90 vstoupí jednou do větrání87.
Zemní teplo nepřeznačuj na elektřinu a nepřidávej nevysvětlenou účinnost.

Ověř stejný zdroj v nativní tepelné bilanci, zbývající potřebu hlavního
výměníku, zdrojové palivo, čerstvý přepočet bez zisků a G/PDF. G má vlastní
příkon předehřívače a oddělené teplo/elektřinu90 i čisté získané teplo.
Formální77 ani teplo předehřívače se nepřičítají podruhé do M2 nebo M3.
Původní deskové/rotační/kapalinové varianty si zachovávají původní výsledky;
nový zdroj sám neuděluje českou referenční ani celkovou normovou přejímku.


## Odvodní ventilátor za ZZT podle31b

U skutečného deskového, rotačního nebo kapalinového výrobku lze zvolit
`fan_layout` s ETA za ZZT; SUP zůstává za všemi úpravami. Nová varianta
potřebuje vlastní `extract_downstream_fan_air_heat_fraction` a nulový
`extract_upstream_fan_air_heat_fraction`. Původní varianta ETA před ZZT
nesmí mít osiřelý dolní podíl. Přenášej skutečnou polohu a zdroj tepelného
podílu motoru, ne volbu výhodnější spotřeby.

Podle31b jde do výměníku skutečná vratná teplota bez tepla dolního ETA
ventilátoru. Jeho teplo se předá až odpadnímu proudu, nevstoupí do přívodu,
47b ani do získaného tepla77. Oba ventilátory jsou stále stejné fyzické
ventilátory72 s jedním nákupem elektřiny;89 je pouze jejich tlaková část.
Neproměň tuto energii na dodatečný zisk pokoje, rotor88a nebo čerpadlo88b.

Fyzická větev vede vlastní teplotu za ventilátorem a citelnou bilanci
jádra plus téhož ventilátoru. V `normative_M5_ports_…` je teplota výfuku
pouze samostatným suchým diagnostickým odhadem; skutečný vnější fázový stav
ani úplná fyzikální bilance se tím nepotvrzují. Bez odpadního proudu nelze
předat nenulové deklarované teplo ventilátoru do tohoto vzduchu. Rotační
vodní přenos a jeho jádrová entalpická bilance zůstávají samostatné.

Ověř stejnou skutečnou polohu v současném zdroji, požadavku předehřívače,
zbývající potřebě výměníku, zdrojové elektřině/palivu, čerstvém přepočtu bez
zisků a G/PDF. V G se dolní roční teplo rovná vlastnímu podílu stejné ETA
elektřiny a horní teplo je nulové. Ostatní polohy SUP a neřešené kombinace
nelze odvodit přeznačením této varianty; samostatná česká reference zůstává
nezávislá na skutečném výrobku.


## Samostatný neelektrický parní zdroj82

Pokud má skutečná podrobná jednotka plynový nebo jiný nakupovaný parní
zdroj, zadej `steam_generation` typu
`EN16798-5-1-source-owned-standalone-steam-carrier82-v1`; energonositel
musí odpovídat zvlhčovači. Přímá82 je již vstupem energonositele, proto
ji znovu neděl účinností. Samostatný doložený poměr energie vyrobené páry
ku vstupu generátoru má jinou výslovnou metodu a vlastní energetickou bázi;
nejde o domyšlenou rovnici95. EN16798-5-1 končí rovnicí93.

Převezmi vlastní fyzické ID, jmenovitý vstup, zdroj doby chodu, palivovou
bázi a případný HHV/LHV. Spalná báze se převádí na výhřevnost právě jednou;
dálkové teplo má vlastní konečný tepelný vstup. Poměr nad1 nesmí vytvářet
fiktivní teplo a potřebuje doloženou výhřevnou/spalnou konvenci. Příkon
a stejná doba vzduchového provozu omezují vodu ještě před úpravou vzduchu;
nedostatek vody zůstane nesplněným požadavkem, nikoli ideální výrobou.

První samostatná větev má jednoho výrobce pro jednu jednotku, jeho doložené
tepelné ztráty mimo upravovaný vzduch i vytápěné místnosti a elektrické
pomocné části již zahrnuté ve vlastním účtu jednotky87/91. Nepřidávej je
podruhé a nepředpokládej nulový příkon bez zdroje. Společný/solární výrobce
a získání ztrát do pokojů potřebují skutečné další porty; neobcházej tuto
hranici přeznačením paliva nebo fiktivní bezplatnou solární energií.

Zkontroluj shodnou skutečnou vodu, nominální vstup a bázi v hodinové knize
a G/PDF. Nakoupené palivo patří jednou do účelu úpravy vlhkosti před
stávajícím zápočtem FVE/CHP; není elektřinou pokrytou FVE ani potřebou
pokojového kotle. Český faktor primární energie se aplikuje na skutečný
nositel. Skutečná větev nepřenáší výrobek do samostatné české reference
a její zdrojové propojení samo nepotvrzuje normovou přejímku celého PENB.


## Jiný nerotační výrobek OTHER podle45b

Pro skutečný výrobek `HEAT_REC_TYPE=OTHER` převeď vlastní
`EN16798-5-1-source-owned-OTHER-recovery45b-v1` a odpovídající hranici
jednotky. Není to přejmenovaný ROT_HYG ani navrhovaná nová PLATE_HYG.
Jmenovitá teplotní i vlhkostní účinnost mají vlastní podklady; teplotní
opravy40-43 používají stejné skutečné průtoky, bez rotační rychlosti/motoru.
Funkce45b je výslovná výrobková závislost na skutečné rychlosti43: předávej
seřazené body a vlastní podklad její platnosti pro zvolenou teplotní a
vlhkostní oblast. Body nepřerovnávej, neextrapoluj a nedoplňuj koeficient
z rotační přílohyD. Bez těchto údajů požádej o výrobkový podklad nebo
odborně doložený parametr; neodhaduj funkci k dorovnání roční spotřeby.

První zdrojová větev má regulaci samotného ZZT `NO_CTRL` a doloženou
oblast bez námrazy. To není automaticky NO_CTRL přívodní teploty celé
jednotky; její vlastní regulátor a skutečný ohřívač zůstávají oddělené.
Řízený obtok má samostatnou `controlled_moisture_function` typu
`manufacturer_bilinear_OTHER45b_velocity_and_actual_recovery_air_path`:
vlastní seřazené řezy skutečného podílu cesty přes jádro0–1, společnou
rostoucí rychlostní osu a vlastní doložené meze vstupníchT/x obou proudů.
Úplný obtok má nulový přenos, celý rozsah musí respektovat pasivní účinnost
0–1 a mimo doloženou oblast se neextrapoluje. Při dodání této společné
funkce se plná rychlostní křivka nemusí zadávat podruhé; pokud přítomná je,
musí se shodovat s jejím plným řezem. Samotnou rychlostní NO_CTRL funkci
do řízené větve nekopíruj a vlhkostní účinnost neodhaduj jako tepelný podíl.

Skutečný regulátor39 poskytne tentýž úplný/částečný/odpojený obtok jednou
oběma výpočtům; nevzniká druhý průtok, teplo ani vodní zdroj. Vlastní
řízená34/36b s normovou korekcí potřebuje i své výrobkové25/26/35 koeficienty,
protože B.5 nemá výchozí OTHER. G/PDF odděluje tuto společnou výrobkovou
funkci od původní NO_CTRL křivky. Společná odmrazovací závislost této
funkce zůstává samostatnou variantou; oblast bez námrazy ji nepředstírá.

Skutečná45b mění vodu přívodu44 a latentní77. Přenos se odebírá ze stejného
odvodu a může být v létě záporný; nedostatek odvodní vody zůstává výslovným
nesplněným požadavkem. Fáze přívodu se kontroluje až po skutečném přenosu
vlhkosti, nikoli podle původního suchého deskového x. Table4 M5 vykazuje
celkovou odcházející vodu, ne dosaženou vnější páru/kondenzát/led. Původní
suchá výfuková projekce je jen diagnostika.

Ve stejném nativním roce, aktuální vratné vodě, potřebách výměníků, zdrojovém
palivu, přepočtu bez zisků a G/PDF ověř vlastní funkci a vodní/latentní účet.
Získaná voda již mění přívod a není dalším pokojovým zvlhčovačem; neexistuje
druhý rotorový motor či čerpadlo. Skutečný výrobek se nepřenáší do české
reference a samotná integrita knih nepřijímá jeho normovou metodu ani PENB.


## Normová mezivrstva chladiče B.8 a samostatná NO_CTRL53a

Pokud stav chladiče z platných rovnic56-64 vyhovuje exponenciální B.8,
ale jiná fyzikální korelace jej označí za přesycený, nezvětšuj toleranci
a neprohlašuj opravu ČSN. Ověř stejné konstanty i stavy a explicitně
převezmi `cooling_coil.m5_intermediate_boundary` typu
`EN16798-B8-intermediate-vapour-approximation-final-SUP-physics-checked-v1`
se zdrojem a přesnými B.8 konstantami. Původní přísná fyzikální větev
zůstává zachovaná. Nová mezivrstva nepředstírá přesnou fázi mezistavu;
reálný vstup a konečný přívod se dále kontrolují původní fyzikální
korelací bez změny tolerance. Nedostatečný dohřev, který nechá přesycený
konečný přívod, nelze přijmout. První společný rozsah má chladič, případně
ohřívač za ním a žádný zvlhčovač; upstream ohřívač/souběžná vlhkostní
zařízení se do této mezivrstvy nekopírují.

Skutečná role je výchozí. Reference musí mít vlastní `role` classification
nebo requirement a samostatný `reference_selection_basis`, vedle všech
svých zdrojových vstupů; nedědí skutečnou mezivrstvu přeznačením výsledku.
Podklad role není sám odborným přijetím české volby A.8/B.8.

NO_CTRL chladič má odlišnou53a: teplotní požadavek před chlazením, samostatnou
vlhkost54 a požadovaný vstup látky61. Vyžaduje výslovný
`NO_CTRL53a_M4_total_exchange80_modulation_in_nonfreezing_surface_domain`
a vlastní `noctrl_m4_controller_basis`; tento skutečný zdrojový regulátor
plní80 v deklarované kapacitě/teplotní oblasti, není normovým výchozím
regulátorem. Nepřebírej jej bez zdroje skutečného řízení a nezaměňuj
s řízenou53b. Má absentní vnější teplotní zadání, ale skutečný stav62-64,
interní67/84 i vlastní generátorové vstupy zůstávají vypočtené. Požadovaná
a skutečně dosažená teplota teplonosné látky jsou různé veličiny; výrobce
chladu/EER přebírá skutečnou. Bez dostupného chladného vstupu není dosažená
teplota látky, nikoli0°C nebo kopie požadavku.

Splnění energetického požadavku80 samo nepotvrzuje vlhkost54. Nesplněná
vlhkost a vnitřní dohřev zůstávají ve výstupu i přejímce, bez ideálních
zdrojů a bez přepočítání nesplněné potřeby na nakoupené palivo. Stejnou
volbu, skutečný provoz a oddělené požadované/dosažené rozsahy ověř v
hodinové knize, M2, zdrojových nositelích, čerstvém přepočtu bez zisků
a G/PDF. Nový M4 NO_CTRL je zatím skutečnou větví, reference jej nedědí.


## Nepřímé adiabatické chlazení odvodu51/52

Při skutečném odpařovači na odvodu použij vlastní
`extract_adiabatic_cooling` typu
`EN16798-5-1-source-owned-extract-adiabatic51-52-v1`;
přívodní zvlhčovač65/66 jej nenahrazuje. Dolož jedinou fyzickou identitu,
účinnost, odpařovací kapacitu a dobu skutečného průchodu vzduchu, vlastní
požadavek teploty na vstupu distribuce51 a vodní zdroj. Tento požadavek
není automaticky29 ani kopie dosaženého přívodu. Vybraný rozsah je plný
NO_CTRL výměník bez námrazy, plně venkovní proudy a výslovná M5 hranice;
recirkulaci či jiný regulátor do této volby nekopíruj.

Odpar následuje distribuci a předchází témuž ZZT. Tištěná51 používá
`ETA_dis_out`; doslovná volba potřebuje nulový ohřev horním odvodním
ventilátorem. Jinak musí zdroj výslovně vybrat
`source_declared51_52_on_actual_after_fan_state_normative_review_required`
a doložit skutečné pořadí; tuto fyzikální kombinaci nevydávej za
neoznačenou doslovnou51 ani opravu ČSN. Polohy téhož ventilátoru již určuje zdroj ZZT; jeho teplo ani
nákup elektřiny se nepřidávají podruhé. Pomocná energie odpařovače je
výslovným podílem stejného existujícího účtu87, ne dalším přírůstkem.
Odpařovací voda se vykazuje jako skutečný vnější vstup do odvodu a stejná
voda do jeho celkového výstupu; jen skutečně přenesená část ZZT vstupuje
s přívodem do místností. Nejde o druhý pokojový zvlhčovací akční člen.

Mokrá teplota má vlastní deklarovanou psychrometrickou metodu: iterovanou
kapalnou SI energetickou rovnici se stejnou ISO52016 křivkou sytosti jako
reálné vzduchové porty. Tištěný odkaz[5] neidentifikuje psychrometrickou
příručku, proto jej nevydávej za důkaz konkrétního algoritmu. Podnulová
mokrá teplota, přesycený vstup nebo dosažený stav zůstávají požadavkem na
jinou fázovou metodu; nulový mokrý rozdíl nevytváří dělení nulou ani vodu.

51a omezuje požadované ochlazení účinností a teplotním zadáním,52a odvozuje
vodu. Vlastní skutečná kapacita omezuje dosažený stav, nikoli normový
požadavek: nesplněný odpar zůstává ve zdrojové přejímce. Jeho skutečná
teplota/voda vstupují do stejného deskového, rotačního, kapalinového nebo
OTHER výměníku a do nativní zpětné vazby. Ověř vodní součet, analytickou
teplotní citlivost, jednu ventilátorovou/pomocnou knihu a stejný G/PDF.
Skutečný výrobek se nekopíruje do české reference a komponentové ověření
nepřijímá celý PENB.


## Jediná skutečná poloha přívodního ventilátoru32/70

Při doloženém přívodním ventilátoru před ZZT použij vlastní
`supply_fan_position` typu
`EN16798-source-owned-SUP-fan-one-position32-70-v1` s `SUP_FAN_LOC=UP_HR`;
zdroj ZZT musí mít shodné horní schéma. `DOWN_HR` zachovává umístění za
úpravami. Při nepřítomné nové volbě se původní vstupy a výsledky nemění.

32a–c uvádí horní teplo a70 neuvádí výslovnou podmínku polohy. Nová
hranice jediné fyzické polohy je proto výslovným zdrojovým výkladem32/70
s vlastním podkladem, nikoli neoznačenou opravou ČSN. Stejný72 nákup a
stejný motorový tepelný podíl rozděl pouze jednou: před ZZT/úpravami nebo
na konečný přívod. Horní teplo se podruhé nepřidává v70 a neodečítá jako
druhý dolní ventilátor v29. Metadata regulace odlišují celkový skutečný
nárůst od kompenzace dolní části. Voda se ohřevem ventilátoru nevytváří.

Zemní NO_CTRL stupeň předchází hornímu ohřevu. Společný zemní BYPASS
potřebuje `ground_bypass_boundary` a vlastní podklad: plný výkon zemního
výměníku, formální32 omezení a skutečné mísení před stejným ventilátorem.
Podíl skutečného mísení je fyzicky0–1; nedosažitelná formální32 teplota
zůstává výslovným požadavkem, nevytváří opačný tok zeminy ani snížení
skutečného motorového tepla. Odvod kondenzátu i získané zemní teplo se
počítají ze stejného skutečného podílu. Horní ohřátý vstup přímého
protimrazového předehřívače musí souhlasit s týmž72 teplem; dosavadní
omezení společného zemního/protimrazového zdroje se tím neobcházejí.

Ověř stejný skutečný rok, zdrojové nositele, vratné stavy, ztráty skříně,
čerstvý výpočet bez zisků a G/PDF. Výkaz má jeden přívodní ventilátor a
samostatné části32/70 s jejich součtem, nikoli další zdroj tepla. Při
nulovém vzduchu neexistuje dosažená teplota ventilátoru. Skutečná poloha se
nekopíruje do české reference a její integrita není přejímkou normové volby
ani celého PENB.


## Normové korekce netěsností ZZT25/26 a35–38

Pro předpisové opravné činitele zvol vlastní `recovery_flow_correction`
typu `EN16798-source-owned-M5-HR-correction25-26-35-38-v1` a výslovnou
hranici jednotky
`standardized_M5_recovery_corrections_on_owned_core_no_microscopic_internal_path_claim`.
Nezměň tím původní skutečně těsnou fyzickou větev. Základní propojený rozsah
je jádro NO_CTRL bez úmyslné recirkulace35c. Řízená34/36b a skutečně
dosažená50 mají následující samostatné zdrojové volby; nepřebírají se
automaticky z původní komponenty36/50 ani do české reference.

Koeficienty přebírej z vlastních výrobkových podkladů nebo výslovně
vyber tištěnou aktuální B.5; rodina jádra a obě polohy ventilátorů musejí
souhlasit se skutečným zadáním. B.5 nemá výchozí OTHER, ten potřebuje
vlastní koeficienty a provozní oblast. Tištěný deskový činitel venkovního
vzduchu1,02 zachovej; nejde o důvod k oříznutí1 ani o měřenou fyzikální
pravděpodobnost. Nejmenší podíl35c a25/26 se odvozují ze stejných údajů. Tentýž vlastní
činitel35 musí vstoupit i do jmenovatele poměru41, násobitele rychlosti43
a rotačníchD.8/D.9; samotná následná úprava36/37 tuto návaznost nenahrazuje.
Při činiteli odlišném od1 nepoužívej zjednodušený poměr ETA/SUP ani
rychlost bez tohoto činitele. Mimo reálnou konečnou oblast41 se hodnota
neořezává; při chybějících obou proudech se žádný aktivní poměr nevymýšlí.

Fan25/26 používá existující AHU korekci a vlastní HR opravu právě jednou.
Ověř skutečné jmenovité průtoky a dobu chodu. Vratné T/x se stále mísí ze
stejného rozvodu; větší opravený ventilátorový průtok nesmí vratný stav
fiktivně zředit. Původní39/44 jádro je oddělené od následného36a/37/38
stavu, který vstupuje do úpravy vzduchu, zdrojů a M2. Ztráty85 používají
samotnou teplotu SUP_hr před36; jejich zpětná vazba přebírá úplnou derivaci
skutečného řízeného39 včetně závislosti jeho požadavku na vratné teplotě,
nikoli sklon po směšování ani pouze parciální sklon při pevném požadavku.

Table4 M5 vodní řez samostatně vykazuje dodatečný přívodní průtok,
vyrovnaný vstup/výstup vratné korekce a podepsanou vnitřní změnu37.
Současné85 má vlastní AHU řez a nesmí být přidán dvakrát. Podepsaná
citelná změna36 má vlastní řez; nenahrazuje jádro77 ani další nakoupený
zdrojM3 či přímý ziskM2. Změna vlhkosti37 není druhý pokojový zvlhčovač.
Nevydávej tyto předpisové korekce za měřené mikroskopické purge/carryover
cesty nebo za úplnou fyzikální bilanci vnějšího výfuku.

Bez obou skutečných proudů se žádný vratný směšovací stav nevymýšlí;
platný normový koeficient může existovat i v neaktivní hodině. Záporná
vlhkost z nekonformních operandů se neořízne, ale vyžaduje opravu vstupního
rozsahu/metody. Ověř tentýž native/source/carrier/no-gain/G/PDF a uzavřený
podepsaný M5 vodní účet. Skutečné koeficienty se nekopírují do české
reference a komponentová integrita neznamená nezávislé normové přijetí PENB.


## Energetická množství76/77/88/90 se stejnými35/38

Při nejednotkovém35/38 potřebuje předehřívač vlastní dvojici hranic
`same_outdoor_path_owned35_38_no_ground_actual_inlet_power_separate_literal90_quantity`
a `printed47b_owned35_SUP_fraction_over_effective_ETA_not_silently_inverted`.
Původní zdroj fODA1 se nesmí použít při jiném činiteli. Tentýž35 určuje
poměr47b/48c `qSUP*f35/(qETA-qSUP*(1-f35))`; neplatný odvodní jmenovatel
neopravuj oříznutím. Předehřev má skutečný jmenovitý příkon a dobu chodu.
Při nedostatku výkonu zůstává dosažená teplota a nesplněný požadavek.

Množství77 se počítá ze skutečného činitele38 a rozdílů T/x samotného jádra
vůči ODApreh před protimrazovým předehřevem; není teplem směšování36.
G/PDF obsahuje `prescribed_energy77` s hodinovými průtokově váženými
operandy a oddělenou `base_producer_annual`. Základní vodní bilanci
nepřeznačuj za normově vykázané množství vody nebo za řešení mikroskopického
výfuku. Kapalinové88b používá tentýž normový77 a objem qSUP*f38; nepřebírá
neopravené Q nebo druhý časový násobitel.

Zemní76 je oddělené od původního výkonového C1, do kterého se f dodatečně
nevkládá. Případné teplo horního ventilátoru v ODApreh má stále jediný
elektrický účet. Skutečný příkon protimrazového tělesa vychází ze skutečného
vstupu; doslovná90 vůči venkovní teplotě je samostatná diagnostika
`prescribed90`, nikoli druhý nákup ventilátorového tepla. Bez instalované
recirkulace je79 nulová i při B.5 nad1. Širší zemní/protimrazové kombinace
a nezávislá česká reference vyžadují vlastní další návaznost.

### Společný zemní a protimrazový předehřev

U doloženého deskového nebo kapalinového výrobku může vlastní předehřívač
zvolit `inlet_boundary`
`source_owned_ground_ODApreh_before_frost_actual_inlet_power_separate_literal90_quantity`
spolu s `printed47b_owned35_SUP_fraction_over_effective_ETA_not_silently_inverted`.
Jednotka musí mít skutečný `ground_air_preheater`; bez něj se tato hranice
nepoužije. Původní bez-zemní zdroj se na zemní výkon nepřejmenuje.
Samotný kapalinový výrobek potřebuje i společnou47/77/88b/90 větev a oba
vlastní výkonové doklady uvedené výše.

Nejdříve se vypočte skutečný zemní výměník z geometrie, U a stejného
ročního klimatu, případně skutečné směšování bypassu. Potom se přidá
teplo téhož horního ventilátoru a teprve z tohoto dosaženého stavu se
určuje potřebný elektrický předehřev. Výpočet nesmí místo skutečného
zemního výstupu vložit požadovanou či odhadnutou teplotu. Kondenzát má
jediný zemní vodní účet; elektrické těleso jej nevyrábí podruhé.

Skutečný příkon90 je omezen vlastním tělesem a dobou chodu a vychází
z rozdílu proti skutečnému vstupu. Doslovná diagnostika90 proti venkovní
teplotě může obsahovat již dodané zemní a ventilátorové teplo; nekupuj
je znovu. G/PDF má vlastní `prescribed_energy76`, `prescribed90` a
`same_ground_inlet_not_purchased_again`. Normové76 používá ODApreh
včetně příslušné32; základní C1 se dodatečně nepřenásobuje činitelem38.
77 je vztaženo k ODApreh před protimrazovým tělesem. Ověř stejnou
teplotní návaznost, skutečné zdrojové nositele, podepsané množství a
čerstvý přepočet bez zisků. Skutečný souběh neuděluje přijetí rotačního
výrobku, úmyslné recirkulace nebo české referenční metody.

## Řízená34/36b a skutečně dosažená adiabatická50

Pouze v uvedené normové M5 hranici, bez úmyslné recirkulace35c, zadej pro
skutečně řízený výměník vlastní `controlled_temperature_interpretation`
`printed34_full_capability_post36b_to39_inverse35c_actual_attainment_source_review_required`
a `controlled_temperature_basis`. Plná tepelná účinnost před modulací
vytváří34; samostatná sonda kapacity nepřidává druhou elektřinu88/90,
teplo77 ani přenos vody. Jde o výslovný zdrojový výklad, nikoli o
neoznačenou opravu normy nebo nezávislé přijetí české volby.

Požadavek34 je výsledná teplota36b. Na skutečný regulátor jádra39 se
převádí přes stejnou35c: `(T34-(1-f)*T_ETA)/f`. Nepředávej T34 přímo
jako cíl jádra, pokud f není1. Skutečný výrobek, omezení a jeho přesné
lokální parciální derivace určují dosažený stav i zpětnou vazbu85 do M2.
Při nedosažení uchovej rozdíl od formálního cíle; nevytvářej bezplatné
teplo nebo chlad. U otáčkového rotoru tato větev vyžaduje vlastní řešení
definujícíD1, nikoli neuzavřenou tištěnouD3 diagnostiku; společné výrobkové
protimrazové kombinace nepřebírá bez jejich vlastní podpory.

Při současném skutečném odvodním odpařovači51/52 potřebuje NO_CTRL jádro
vlastní `adiabatic50_interpretation`
`printed50_limit_separate_from_actual51_52_attainment_no_free_cold`
a `adiabatic50_basis`. Formální min-limit50 nezamění skutečnou teplotu
po51/52 za ideální stav. Chybějící volný chlad může dodat skutečný
navazující chladič s vlastním zdrojem a elektřinou; samotný tento rozdíl
není konečné nesplnění přívodu, pokud chladič skutečně dosáhne cíle.
Bez vnějšího teplotního požadavku se žádný limit50 nevymýšlí. Při nulovém
proudu se nevytváří vratný směšovací stav ani aktivní hodina regulace.

V témže G/PDF ověř zvlášť rozsah požadavků34/39, skutečný rozdíl36b,
chybějící citelný chlad50 a skutečné energetické knihy chladiče. Uchovej
podepsaný vodní/citelný M5 řez, jednu ventilátorovou knihu, aktuální
native/source/carrier přepočet a čerstvý výpočet bez zisků. Tyto skutečné
výrobkové volby se nekopírují do nezávislé české reference.

## Rotační výměník s nepřímým protimrazovým předehřevem

Pro ROT_NH, ROT_HYG a ROT_SORP s vlastním INDIRECT_PREHEAT dolož
`indirect_preheat_control_basis` a vyber současně obě hranice
`printed_D2_ODApreh_speed_and_actual47_39_states_no_ideal_outlet` a
`main_owned34_before_modulation_no_external_NOCTRL_setpoint`.
Doslovná D.2 řídí otáčky z ODApreh před protimrazovým tělesem.
Skutečný výstup tělesa47 je samostatný vstup jádra39 a přenosu vody44.
Pro D.5 použij venkovní teplotu a pro kontrolu HYG venkovní měrnou vlhkost.

Použij pevný režim nebo doložené řešení definující D.1. Když rovnice 34
vybere plnou schopnost, zachovej maximální otáčky i po převodu 36b a D.2.
Při NO_CTRL je požadavek pro rotor určen podle 34b a skutečný stav po
smísení podle 36a. V G ověř skutečný rozdíl
požadavku a dosažené teploty jádra, vodní bilanci a jediný účet skutečné
elektřiny tělesa90 a motoru88a. Zachovej případné nesplnění přívodu i
omezení fáze na výstupu. Tato větev má vlastní zdrojové doklady a česká
referenční metoda podléhá samostatné přejímce.

## Výměník OTHER s protimrazovou ochranou

Při volbě `informative_B7_zero_OTHER_moisture_recovery` dolož tabulku
B.7 a nastav jmenovitý vlhkostní přenos na nulu. Ostatní tepelné
charakteristiky a protimrazový režim dolož podle skutečného výrobku.

Pro nepřímý obtok nebo předehřev zvol
`owned_OTHER_34_39_46_49_and_44_at_attained_frost_inlet`. Pro nenulový
přenos vlhkosti vyžádej doklad volby A.7 a výrobkovou mapu
`frost_moisture_function` pro zvolený režim ochrany. Použij stejný
skutečný obtok39 a rychlost43. Oblast mapy kontroluj na dosažené teplotě
za předehřívačem a pro vztah44 zachovej měrnou vlhkost z ODApreh.
V ročním účtu G ověř samostatnou elektřinu předehřívače90 a stejnou
vodní bilanci 44/45b/77. Nenulová mapa vyžaduje vlastní odbornou přejímku.
