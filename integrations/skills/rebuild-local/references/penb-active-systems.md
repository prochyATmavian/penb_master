# Aktivní VZT a kogenerace v pipeline PENB

Použij pouze při instalované aktivní úpravě přiváděného vzduchu nebo CHP;
uzavřené plynové, pasivní větrací a ostatní větve se tím nenahrazují.
Nejdříve přečti `get_penb_pipeline_schema` a aktuální projektové podklady.

## Zdrojové zadání

Aktivní VZT patří do `ventilation.value.pipeline_systems`, CHP do
`heating.value.pipeline_systems`; úplný typovaný kontrakt obsahuje živé
schéma. Skutečné provozní řady, jednotky, kapacity, řízení, umístění a odkazy
na registrované originály musí mít vlastní zdroj; nejde o import ročních
výsledků výrobce. Jmenovité průtoky a výkony eviduj samostatně v nameplates,
nikdy je nevyráběj z vypočtených maxim.

Připrav actual, classification a použitou requirement VZT samostatně;
referenci nesmí tvořit jen přejmenovaný skutečný výsledek. CHP ve skutečné
budově neznamená stejný zdroj v referenční budově. Záložní zdroje deklaruj
výslovně; dřívější kotel v konfiguraci není automaticky instalovaná záloha.

Před uložením zavolej `prepare_penb_active_inputs(project_id,
expected_revision,inputs,legal_scope)` a předej vrácenou `configuration`
celou do jediného `record_penb_inputs` se stejným expected_revision,
inputs, engine a goal_enabled. Příprava nic neukládá ani nepočítá; mění jen
vazby fyzických hashů na právě jednu následující revizi. Při konfliktu nebo
další změně projektu ji proveď znovu; nespravuj hash ručně a neměň zařízení,
řady či zdrojové hodnoty kvůli průchodu validací. UI import připraveného JSON
volá totožnou přípravu před jediným uložením.

## Roční kontrola

Použij běžné preview → run pipeline se stejnou revizí a otiskem; bez
explicitní konfigurace se převezmou uložené zdroje. Počkej na dokončení jobu.
Ověř společnou iteraci přívodní teploty/vlhkosti a vratného tepla s místností,
dosažené stavy i výkonová omezení, následně součty vody, užitečného tepla,
elektřiny/paliva a účelů H/C/TV/VZT/HU/L. Úspěch psychrometrické komponenty
nepotvrzuje celou tepelnou ani národní referenční metodu.

Pro vybranou systémově specifickou aplikaci rozliš potřebu místností M2
od užitečného ohřevu hygienického vzduchu M5 a vstupu jeho zdroje. Část E,
grafický ukazatel a referenční E_A,R používají příslušnou potřebu M2;
ohřívač má samostatné účelové zaúčtování v dodané energii. Zkontroluj
heating_need_views, roli, všechny hodinové výkony, zdrojovou vztažnou plochu
a současný method gate. Tuto aplikaci nevydávej za BASIC ani za jedinou
obecně závaznou českou volbu a nepřičítej automaticky celý výměník k M2.

Přepočet části E bez zisků musí znovu předpovědět přívod podle vlastního
teplotního průběhu. Jeho odvozený fyzický hash se proto může změnit;
ověř active_counterfactual_witness, původní profil a provozní řady,
pevný bod přívodu i denní průběh z vlastních 8760 hodin. Samotný příznak
opakované predikce ani přeznačený hash nezávislý výpočet nedokládá.

Elektrická pára podle EN16798 má přímý vstup elektřiny; neděl jej znovu
účinností výroby. Referenční užitečný účinek a referenční účinnost mají vlastní
zdrojovou definici. Dohřev při odvlhčování musí mít doložený účel, nesmí se
tiše přidělit vytápění. Při chybějící referenční metodě zůstává pracovní výstup.

## Více místností a přenos vlhkosti

Samostatné zónové jednotky zachovávají jeden původní tepelný model;
neměň příčky ani neskládej samostatné jednozónové domy. Upravený přívod
má znaménkový tepelný účinek a zachovává skutečný průtok také u zvolené
metody návazných povrchů D.2. Není dalším vratným vnitřním ziskem.

Při skutečném přenosu vzduchu mezi místnostmi vyplň v příslušném
`AnnualAHU` také `moisture_network` podle živého schématu. Použij skutečné
`air_links` nebo hmotnostně/objemově uzavřenou směrovou síť z tepelného
modelu. Každá místnost potřebuje objem, počáteční obsah vody, hodinovou
produkci vlhkosti, RH meze a skutečný venkovní průtok se zdroji.
Místnosti bez jednotky patří do `passive_zones`; nevytvářej jim fiktivní
VZT, ventilátor ani zvlhčovač. Jedna místnost nesmí mít obě identity.

ISO52016 §6.5.14.1.3 přebírá ze sousední místnosti **předchozí** skutečný
obsah vlhkosti; aktuální teplota dárce ve směrovém tepelném výpočtu je jiný
údaj. Všechny předchozí vodní stavy zůstanou během hodiny neměnné.
Zkontroluj `moisture_network_audit`, vlastní bilance místností a výslovný
zpožděný okrajový tok vody; nesmí se skrýt do neuzavřené globální bilance
ani vydávat za okamžité vyrušení mezizónových toků. Odvozený otisk přívodu
váže skutečnou síť a není schválením metody.

Tlakovou obálku lze připojit přes výslovné `moisture_network.pressure_flow`:
zachovej původní EN16798-7 netěsnosti, n50, objem, nadmořskou výšku,
hodinový vítr a vyvážené mechanické pozadí. Aktuální hmotnost infiltrace se
převede přes předepsanou ISO hustotu pro vodní rovnici; venkovní objem ani
odhad ACH ji nenahrazují. Tepelný tlakový tok zůstává v nativním řešiči a
nepřidává se podruhé do přívodu. Ověř aktuální vlastní teplotu, bilanci
hmotnosti a vodní audit. Nezávislá metodická přejímka zůstává oddělená od
fungující zdrojové kompozice.

Jedna společná jednotka pro více místností patří do `central_groups` a má
jedno `physical_device_id`, úplný seznam skutečných místností a jednoho
`equipment_owner_room_id` s doloženými komponentami a jmenovitými limity.
Ostatní větve nesmí kopírovat její výkony, zvlhčovač, ZZT ani pomocné příkony;
uchovají vlastní objem, počáteční vodu, produkci, RH meze a průtok. Všechny
větve mají výslovný centrální flow_scope a společnou moisture_network.
Zvolená první větev vyžaduje doložené rovnotlaké venkovní proudy, těsné
potrubí a nulovou výměnu tepla potrubí; nelze ji použít pro recirkulaci či
nedoložené netěsnosti.

Nenulovou výměnu těsného přívodního potrubí za jednotkou připoj pouze
samostatnou rodinou `supply_ducts` podle [potrubního postupu](penb-ahu-ducts.md).
Neměň tím uzavřené centrální zařízení ani nezdvojuj jeho výkon a ventilátory.

Společný přívod vzniká z jednoho smíšeného odvodu a jednoho řídicího
profilu. Zvol doložený průnik dosažitelných vodních mezí místností nebo
konkrétní kritickou místnost; chybějící regulaci nevymýšlej. Požadavky ISO
na přidání/odebrání vody nejsou dolní/horní mez společného přívodu: tu
určuje vlastní vodní bilance. Kontroluj central_device_audit, shodný přívod,
součet jedné kapacity a součet jednoho příkonu. Také společný zdroj chladu
a jeho regulace mají právě jednoho vlastníka u equipment_owner_room_id;
ostatní coil_supplies nesmí zdvojit kompresor ani standby příkony. Při nulovém průtoku má
standby právě jednoho doloženého vlastníka. Sada samostatných zónových
jednotek ani virtuální místnost nenahrazují skutečnou centrální jednotku.

## Recirkulační komponenta

Pro výslovné ověření těsného směšování za ZZT načti
`get_penb_extended_methods` a schéma `tight_AHU_recirculation`; samostatně
zachovej skutečný přívod, venkovní a oběhový průtok každé větve a původ
minimálního podílu venkovního vzduchu. Směšování není zdrojem tepla ani
dalším ventilátorem. Nepokrytý hygienický průtok zůstane požadavkem.

Řízená rovnice36b má oddělenou doslovnou variantu a výslovný návrh EPB Center
comment10 z2022-10-03; návrh není oficiální opravou ČSN. Kontroluj požadovanou
i fyzicky dosažitelnou teplotu, skutečný směšovací podíl, bilance vody/hmoty
a `physically_usable_mixing_result`. Neuzavřenou doslovnou hodnotu nesmí
vyrovnat vymyšlený výměník nebo latentní energie. Roční návaznost je
samostatné typované zadání podle [recirkulačního postupu](penb-recirculation.md),
s doloženými celkovými průtoky a jednou společnou jednotkou. Zvol
doloženou teplotní oblast bez námrazy nebo podporovanou protimrazovou
ochranu. Komponentní JSON roční zadání nenahrazuje.

## Společné zdroje

CHP má oddělené fyzické knihy paliva, tepla, hrubé/čisté elektřiny, vlastní
spotřeby a exportu; zákonné ukazatele nesmí zaměnit tyto hranice. Baterie FVE
se nenabíjí elektřinou CHP. Pro vybraný zdroj dolož konkrétní společné
kritérium rozdělení paliva mezi teplo a čistou elektřinu a ověř je v každé
hodině; přípustnost určuje aktuální samostatný method gate. Takto přijaté
zdrojové kritérium nevydávej za univerzální českou výchozí hodnotu a_W/a_Q
a neodvozuj je z výsledného součtu DEKSOFTu ani Energie. Zákonný ukazatel
dodané energie, váženou dodanou energii, odpočet vlastní výroby a následný
krok exportu kontroluj odděleně od fyzických dovozů paliva a elektřiny.

Aktivní soustavy s přebytkovým předehřevem/patronou, obecná vícezónová VZT,
společná reference H/C a odvlhčování potřebují vlastní přijatou kompozici;
podporu určuje živé schéma a přejímka, nikoli tento seznam zařízení.

## Výstup a srovnání

V replay jsou původní zdroje, nativní fyzické vstupy, current/applied VZT
knihy a konvergence; zkontroluj je proti aktuálnímu výsledku. PDF G musí
zobrazit skutečnou CHP/VZT a doložené jmenovité parametry bez zděděného
neinstalovaného kotle. Klientský PENB smí mít označení úplný nepodepsaný jen
při kladné současné pipeline_readiness a kontrole vykreslené předlohy.
Nedokončený export nebo adresář po selhání jobu není PENB ani platný replay;
zachovej diagnostické soubory odděleně a oprav příčinu před novým průchodem.

Pro vendory použij samostatné kopie a předem zmrazené vlastní vstupy;
zkontroluj také zděděnou FVE, baterii, spotřebiče, čerpadla a přesný kalendář.
Rozdílná zadání nejsou důkaz rozdílných metod. V Energii nejprve archivuj
výsledek a pak bezpečně ulož/zavři pouze vlastní testovací formuláře.
Chráníš původní úlohy i nepodepsaný stav bez falešného specialisty či ENEX.

U VZT rozliš externě předepsanou přívodní teplotu od ohřevu hrazeného
zdrojem budovy; shoda teplot a ventilátorů sama nepotvrzuje palivo ohřívače.
U světla porovnej použitou regulaci denního světla a u TV i hodinový odběr,
nikoli pouze stejné roční součty. Chybějící zdrojové FDS/FDC nevyráběj
zpětným rozkladem výsledného FD výrobce.

## Posouzení nového kogeneračního návrhu v části H

Použij tuto větev, pokud živé schéma nabízí `alternative_chp` a je požadováno
posouzení samostatného nového návrhu B proti již zvolenému zdroji A. Zdroj A
zůstává skutečným zdrojem v části G. Jeho použití nedokládá technickou
neproveditelnost kogenerace ani nevytváří výjimku z posouzení části H.

Výchozím stavem je aktuální budova po doporučených krocích 1–3, včetně zdroje
A; pro tuto větev jde o `recommended_package`. Starší srovnání původního
plynového kotle s A nesmí sloužit jako výchozí hodnota nového návrhu B.
Návrh B potřebuje vlastní doložené výrobkové body, technické podmínky výměny,
řízení, palivovou bázi, pomocné příkony a jmenovité parametry. Pouhé nové
jméno stejné jednotky není nový investiční návrh.

Vyžádej nebo dohledávej investici, životnost, cenu plynu na bázi LHV, cenu
síťového importu, samostatné ocenění skutečného exportu a rozdíl stálých či
provozních nákladů. Neznámou údržbu nevydávej za nulu; předpoklad musí mít
výslovný zdroj a nejistotu. Cenové vstupy fiktivní zkoušky nejsou cenovou
nabídkou pro skutečnou budovu. Návratnost počítej z fyzicky nakoupeného
paliva a finálního síťového importu po výrobě a akumulaci, se samostatným
výnosem exportu; nepoužívej zákonný ukazatel dodané energie CHP jako účet za
nakoupené palivo. Ekologická proveditelnost má samostatné porovnání
neobnovitelné primární energie.

Návrh patří do `heating.value.pipeline_systems.alternative_chp`, pod klíč
shodný s identifikátorem původního posouzení kogenerace. Přesná pole určuje
`CHPAlternativeProposal` v aktuálním schématu. Zdrojové posouzení má doložené
technické ANO, ale pole ročních energií, jejich výpočtové báze a původní
ručně předané ekonomické výsledky zůstanou pro odvozenou větev prázdné;
energetické a peněžní výsledky dopočítá pipeline. Nevymýšlej je kvůli
úplnosti formuláře. Všechny čtyři rodiny alternativ si zachovají vlastní
posouzení; chybějící jiná metoda se tímto návrhem nevyřeší.

Při přenosu použij stejnou přípravu příští revize jako u ostatních aktivních
zdrojů. Také dva originové hashe `after_chp` odvodí server. Zdrojové fakty
važ na neměnné výrobkové, řídicí a cenové podstromy; originové hashe nejsou
údajem změřeným v původním dokumentu. Po uložení ověř, že skutečně použitá
A/B data a ceny odpovídají zdrojům a nezměnily původní zařízení A.

Pipeline přepočítá B jako samostatný skutečný případ
`alternative_chp_<identifikátor>` se stejnou obálkou a službami po krocích
1–3. Zkontroluj `chp_alternative_cases`, původní zdrojová pole a odvozený
řádek v `alternative_review.assessments`. Nulová nebo záporná peněžní úspora
znamená ekonomické NE a návratnost bez číselné hodnoty; ekologické posouzení
se přesto provede. Pokud návrh vyjde ve všech třech hlediscích proveditelný,
musí být řešeno jeho výslovné zařazení do výsledného souboru opatření a nový
výpočet; samotné spočtení kandidáta nesmí změnit skutečný zdroj nebo obejít
požadavek doporučení.

Ověř klientský PDF, výpočtovou přílohu i skutečně spuštěný replay této
revize. Dokončený job s neúplnou `pipeline_readiness` zůstává pracovním
návrhem, i když jeho fyzikální replay souhlasí. U přerušeného exportu
zachovej úplný privátní checkpoint a jeho původní engine/runtime; CSV ani
jiná verze programu jej nenahrazují. Obnova exportu musí znovu ověřit vstupy
a metody a nesmí pod novým hashem vydávat staré výsledky za čerstvý běh.
