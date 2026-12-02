Při požadavku na celý průchod od podkladů po PENB nejprve použij
[aktuální pipeline](../../rebuild-local/references/penb-pipeline.md);
následující technické oddíly vybírej pouze pro právě aktivní větev.

Při doplňování podkladů a před přijetím vstupů použij
[postup dotazů, odpovědí a referenční politiky](../../rebuild-local/references/manuals/penb.md).
Uložené nevím neopakuj; odpověď musí projít skutečným přenosem do zadání.
Přijetí vstupů nepřijímá normový engine ani celý PENB.
Při propojení zón rozliš současný a zpožděný povrchový režim a při nativním
porovnání sbírej soubory až po skončení výpočtu; přesný postup a meze jsou
v oddílu „Zpožděné příčky a sběr nativních výsledků“ téhož návodu.

## Iterace, skutečné překážky a rozšíření soustav (0.8.30)

1. `zone_coupling=annex_d_iterated` inicializuje sousední povrchy předchozí
   hodinou a přesně eliminuje vnitřní uzly jediné fyzické příčky; bloková Newtonova
   akcelerace uzavírá stejné rovnice bez duplikace kapacity, při nekonvergenci
   výpočet skončí chybou. Předchozí hodina je pouze počáteční odhad současného
   řešení; v této starší větvi pevná hranice D.2 není implementovaná a
   `annex_d_implemented=false`; samostatný nový režim popisuje společný návod.
   České přijetí postupu a C_R nejsou potvrzené.
2. `shading.value.calculation.element_shading` mapuje skutečná source_surface
   a source_opening ID z geometrického auditu na DistantShading; otvor dědí
   obzor rodiče, pokud nemá vlastní výslovný vstup. Různé obzory rozdělí dosud
   slučované roviny a platí shodně pro skutečnou i referenční budovu před clonami.
3. `dhw_distribution.circulation[].cooldown` přijme doloženou počáteční teplotu,
   známý interval od odběru, objem vody a tepelnou kapacitu potrubí v J/K;
   vztahy11–14 počítají koncovou a aritmetickou střední teplotu bez míchání kWh/W.
   Neodvozuje se neznámý kalendář odběrů. `heat_source=electric_trace` podporuje
   pouze udržování deklarované teploty po celou hodinu, odečte tepelný příspěvek
   od centrálního zdroje a elektřinu započítá jednou do TV.
4. `heating_circuits[].pump.eei_estimation` je explicitní mokroběžný odhad
   pouze v rozsahu hydraulického výkonu1–2500 W; referenční vztah EU622/2012
   se vyhodnocuje ve W a převádí jednou na kW. Současná skutečná příkonová
   křivka se s odhadem nekombinuje a skutečná data mají přednost.
5. `boundaries.value.calculation.ground_basements` vymezí jeden celý fyzický
   vytápěný suterén v jedné zóně se samostatnou podlahou a podzemními stěnami;
   jejich skutečné plochy, odpory a přestupy musí souhlasit. Kombinované U domu
   nikdy nepřiřazuj každé stěně. Nevytápěná souhrnná, nehomogenní a okrajově
   izolovaná větev nejsou tímto hodinovým propojením nově přijaté.
6. `purpose.value.calculation.requirement_route` výslovně rozliší existující
   budovu pro prodej/pronájem a novostavbu od2022 bez tvrzené výjimky; neodvozuj
   účel z názvu domu. Měsíční bilance každé zóny a členění hodin provozu se
   vypisují do PDF i JSON, ale nejsou součiniteli využitelnosti pro část E PENB.
7. `run_penb_reference_tests.public_precision_review` ověřuje současnou
   slučitelnost všech vytištěných buněk; matematický svědek není původní zadání
   a nesmí vstoupit do energetického enginu. U šesti hodinových zkoušek zůstávají
   původní cíle a odchylky, nyní s konkrétními poznámkami k chybám zdroje.


## Zahraniční převzetí finálních metod (0.8.29)

1. Podklad EN/ISO lze číst z totožného zahraničního převzetí po ověření vydání
   a oprav proti oficiální české předmluvě; jazyk není překážkou implementace.
   Zvlášť eviduj české poznámky a právní/národní volby; přečtená rovnice není
   nezávisle přijatý celý PENB. `standards_access_review.foreign_equation_reviews`
   a `run_penb_reference_tests.international_method_checks` vracejí skutečný rozsah.
2. `calculate_penb_pipe_transmittance` a schéma `pipe_geometry` počítají čtyři
   větve finálních rovnic EN15316-3 (3–6). Stejnou `geometry` vlož do potrubí
   otopného okruhu nebo cirkulace TV a vždy dolož `equivalent_length_m`, i nulu;
   geometrie a souběžné lineární U se musí shodovat. Parametry nehádej z materiálu.
3. `heating_circuits[].pump.power_curve` může nahradit korelaci skutečnými
   doloženými body průtok/příkon od nuly po návrhový průtok bez extrapolace;
   návrhový bod musí souhlasit, c1=1/c2=0 a korekce=1 zabrání druhé korelaci.
4. `dhw.value.calculation.dhw_distribution` používá schéma
   `dhw_distribution_component.distribution`: cirkulační úseky s dobou chodu,
   střední teplotou vody a povinnou teplotou mimo provoz, slepé větve s objemem
   a počtem odběrů a případně skutečný příkon čerpadla. Předávej skutečná ID
   přijímajících zón. Nahrazuje souhrnnou skutečnou ztrátu potrubí, nikoli
   zásobník; původní souhrnné parametry zůstávají v oddělené pracovní referenci.
   Samočinné vychladnutí, EEI, elektrický doprovodný ohřev a souběh s přebytkovým
   FVE předehřevem zatím nejsou podporované. Pole projde do ročního PDF a replay.
5. `calculate_penb_solar_weather` přijme zdrojově rozlišené GR/DR/DNI/BR,
   doslovnou metodu 1 bez přímé složky, vzdálené stínění a osvětlenost podle
   přečtené ISO2017. K=1,014 je potvrzené v tabulce 9 a převod BR/sin ve 6.4.2.
   Malé odchylky při nízkém slunci norma připouští; nevyrovnávej je skrytým
   přeškálováním. Stínění složek je jednou a difuzní složka zůstává zachovaná.
   Jde o obecný komponent; přiřazení obzorů jednotlivým plochám do sestavení
   budovy zatím není automaticky propojené a nelze tvrdit, že okolí už bylo použito.
6. Nové ruční příklady jsou označené jako kontrola rovnic a bilancí, nikoli
   publikované normové etalony; šest nepřijatých hodinových zkoušek, české C_R,
   pevná příloha D, další soustavy a závazný PENB zůstávají samostatné úkoly.


## Obecný PENB z podkladů libovolné budovy (0.8.27)

## Šest provedených zkoušek a nové soustavy 0.8.27

`run_penb_reference_tests.hourly_verification_suite` počítá všech šest
současných případů ISO 52016 §7.2 ze samostatných vstupů a původního klimatu;
vrací 340 popisných porovnání, nikoli 340 přijatých normových testů.
Vstupy a publikovaná čísla byly zkontrolovány v českém vydání 508210,
zbývající výklad podlahové sítě i známé konflikty výsledkových tabulek
zůstávají viditelné; neměň cíle ani tolerance, aby zkouška vyšla.

V aktuálním pracovním schématu lze doložit `directed_airflow` se skutečnými
ID zón, acyklickými toky a přesně vyváženým venkovním přívodem a odvodem;
jde o přídavnou jednosměrnou síť, nikoli odstranění obousměrných vazeb.
Pevná simultánní vazba příček nadále není zpožděná příloha D.
Společný zdroj přijme `sources[].boiler` s podrobnými body zařízení a třemi
teplotními režimy, jedním časovým rozpočtem, jednou pohotovostí a rozdělením
pomocné energie a vratného tepla pro vytápění i TV; souhrnné účinnosti 1
a pomocné příkony 0 zabrání druhému výpočtu stejného zdroje.
Nové vstupy procházejí evidencí do ročního pracovního PDF a samostatného replay;
česká účinná kapacita C_R a úplné metody soustav zůstávají neověřené.

## Aktuální přejímka a konstrukce 0.8.26

`run_penb_reference_tests` spouští pouze příklady s doloženou vazbou na platné
vydání a současná česká pravidla; historická zadání MPO2014 a návrhy
kotle2013/rozvodu2014 nejsou přejímací důkaz a standardně se nespouštějí.
Rok vzniku sešitu nerozhoduje o platnosti normy; reprodukce komponentu
není nezávislé ověření celého českého PENB.
Původních 14 neshod má samostatný přezkum bez jejich změny na shody.

`Assembly.tapered_layer` má doloženou návrhovou vodivost a skutečnou geometrii
obdélníkových/trojúhelníkových částí se spádem nejvýše 5 procent;
E.1–E.8 počítají plošný integrál a vrstva se znovu nepřičítá v základní skladbě.
F.5 rozlišuje délku a odpor proniknuté části u zapuštěných kolmých kotev
a délku odpovídající úhlu u plně šikmých kotev; přibližné korekce pro
souběh se spádovou vrstvou a zapuštěné šikmé kotvy zůstávají odmítnuté.
Stejné zadání prochází přes evidenci do náhledu, PDF a replay, ale `can_issue`
a úplný nepodepsaný PENB zůstávají uzavřené do dokončení ostatních metod.


PENB je obecný modul, nikoli recept pro první testovací dům. Neodvozuj použití
budovy z názvů místností, nepřebírej parametry jiné budovy a neparsuj čísla FVE
pomocí zvláštního pravidla pro dřívější vzorek. Potřebné podklady uživatel dodá,
nebo si agent vyžádá konkrétní chybějící informaci po prohlédnutí souborů.

1. Načti `get_penb_workflow_schema` a `get_penb_workflow(project_id)`.
   `building_inputs` je stav podkladů této budovy; `engine` je stav implementace
   a validace softwaru. Úplné podklady neoznačuj za chybějící kvůli nehotové metodě.
2. Použij stávajících 20 skupin `record_penb_inputs`; zdroj, stránku, metodu,
   nejistotu a dostupnost zachovej. Číselné výpočtové parametry zapisuj do
   `value.calculation` ve skupině předepsané `fields_by_group`; jsou svázané
   s původem a otiskem téže evidence. Není to nová sada formulářů pro uživatele.
3. `missing_parameters` uvádí přesné cesty; nejdříve je vytěž z dostupných
   dokumentů, pak polož nejvýše tři související otázky. Neznámé není nula.
   Výslovně doložená absence systému odstraní potřebu jeho nepoužitých parametrů.
   `conflicts` vyřeš, nepřepisuj je poslední zadanou hodnotou. Nedostupné podklady
   nevyžaduj stále znovu; případnou náhradní normovou metodu musíš doložit.
4. Samostatně zkontroluj `engine.unsupported_inputs`; nepodporované klima nebo
   profil se nenahradí vestavěnou sadou. Adaptér zachovává různé vlastní typy
   konstrukcí a oken pomocí přiřazení ke zdrojovým plochám a otvorům; každý typ
   má výslovný kind a vlastní U, kapacitu a případnou optiku. Požaduje jen typy
   skutečných ploch, nikoli automaticky půdu či dveře, které v modelu nejsou.
   Více vyhrazených zdrojů vytápění lze zadat v `heating_supply` s jednotlivými
   ID, dostupnými výkony, účinnostmi, energonositelem a prioritním/paralelním
   řazením; ID musí souhlasit s doloženým seznamem `generators` a pomocná
   elektřina společného rozvodu musí být oddělená od zdrojů.
   Kotel s doloženými zkušebními body lze zadat přes `boiler_profile`: přesné
   účinnosti podle výhřevnosti a poměr ke spalnému teplu, provozní teploty,
   doby, pomocné příkony a podíl využitelných ztrát; jejich přijímající zóna
   musí být výslovná. Souhrnný `performance` je pak null a příkon zdroje nula,
   aby se metoda ani elektřina nezdvojily; samostatné schéma a výpočet poskytuje
   `calculate_penb_boiler`. Vypnutí není totéž jako horká pohotovost bez odběru.
   Společná výroba vytápění/TV, latentní úpravy a jiné OZE vyžadují další implementaci,
   i když všechny podklady existují. Nezamlčuj tato omezení ani neprůměruj vstupy.
5. Při `calculation.ready_for_working_preview=true` zavolej
   `preview_penb_working_calculation` bez configuration; sestaví přesné zadání
   z aktuálních doložených vstupů. Prázdné zadání se už nedoplní provozními U,
   obytným profilem, plynovým kotlem ani hodnotami prvního testovacího domu.
   Explicitní configuration zůstává oddělenou cestou výzkumného pracovního běhu;
   nahrání JSON nepotvrzuje úplnost ani normovou správnost podkladů.
6. Úplnost podkladů, pracovní výpočet a úplně validovaný nepodepsaný PENB jsou
   oddělené stavy. Vývojové testy, reprodukce a nezávislé normové reference také
   nerozlišuj jen jedním zeleným příznakem. Zbývající metody jsou úkol vývoje,
   nikoli opakovaný požadavek na dokumenty konkrétní lokality.

# PENB: oddělená normová cesta

## Kontroly přímo proti dostupným normám (0.8.16)

Okna i dveře se převádějí na dva bezkapacitní uzly podle ISO 52016-1 §6.5.7.4;
Ud neprůsvitných dveří jim nepřidává solární propustnost. Při převodu Uw/Ud se
podle §6.5.8.3 odečte 0,13 + 0,04 m²K/W, nikoli okamžitý hodinový film.

`calculate_penb_ground_slab` přijme schéma `normative_ground_slab` z
`get_penb_schema`. Podporuje rovnoměrnou desku bez izolace okraje i s explicitní
vodorovnou či svislou izolací přílohy D: obvod podle
ISO 13370 §6.7, U podle §7.1, měsíční periodický tok, virtuální vrstvu F a H.2–H.4.
Skutečné Rsi je součástí ekvivalentní tloušťky; hloubka průniku se odvodí ze
zadané vodivosti a objemové kapacity půdy. Nepřebírej do této větve prázdné D28
ze vzoru EPB. U přílohy D dolož podmínky použití a vyber nejsilnější alternativní
korekci, nikdy součet více variant nebo druhý obvodový most. Deklarované U podlahy,
zeminový výpočet a hodinový film mají samostatné odpory. Suterén a zvýšená podlaha
se tím nenahrazují; úplná roční normová přejímka zůstává otevřená.
Do projektového adaptéru je zapojena výslovná celá rovnoměrná deska jedné
zóny přes `boundaries.value.calculation.ground_slabs`; Rsi, plocha a odpor
musí souhlasit s konstrukcí a geometrií a nulový samostatný obvodový most
brání dvojímu započtení. Pro více místností jedné rovnoměrné desky použij
`ground_assemblies` a `calculate_penb_ground_allocation`: společný vnější
obvod a příloha E rozliší okrajové a centrální místnosti; plocha, vnější
stěny a společný odpor se kontrolují a reference se přepočítá. Tato větev
vyžaduje nulovou vnitřní roční amplitudu a nulový samostatný obvodový most;
suterény, nehomogenní desky a okrajová izolace vyžadují další implementaci.
Harmonická pracovní hranice se nesmí vydávat za tento komponent.

`run_penb_reference_tests.iso52016_climate_suite` nově spouští 600, 640, 900,
940, 600FF a 900FF s původní elektronickou klimatickou přílohou ISO, odlišnou
od novějšího vzoru EPB. Výstup zahrnuje měsíce, špičky, volné teploty a určené
lednové/červencové hodiny. Převod celé testovací buňky není uzavřený a české
tabulky 28/29 mají rozpor případu 900; tyto běhy mají stav diagnostic_only,
žádnou vymyšlenou přejímací toleranci a neodemykají PENB. Původní přísné
reprodukční testy EPB/MPO a jejich neshody zůstávají samostatné a nezměněné.


## Jednotlivé konstrukce, energetická bilance a veřejná pravidla (0.8.16)

`preview_penb_package` vrací aktuální zdrojová ID ploch a otvorů z uzavřené
geometrie. Do opaque.value.calculation.surface_constructions zapisuj
{source_surface: construction_id}; do openings.value.calculation.opening_constructions
{source_opening: construction_id}. Protější líc sdílené plochy je alias téhož
prvku, nelze mu přidělit odlišnou skladbu. Vlastní typ má kind z existujících
fyzických kategorií, vlastní reference_un20 a okno explicitní
`effective_solar_transmittance` celé výplně včetně rámu; solární faktor samotného
zasklení není stejný údaj. Přiřazení musí souhlasit se soupisem zone_ids a
opening_ids v doložených vstupech; neexistující či zastaralá ID se odmítnou.
Nepoužitý vlastní typ nelze prohlásit za zahrnutý do výpočtu.

U doložené deklarované vodivosti izolace lze použít Material.declared_insulation
podle schématu calculate_penb_construction: cz264_annex5_simplified, lambda_D,
prokázaná moisture_category a explicitní uplift_fraction nejméně 0.07 pro
absorbent, 0.03 pro less_absorbent a 0 pro non_absorbent. Skutečný název pole
lambda je `declared_lambda_w_mk`; nepřepisuj již návrhovou lambda dalším navýšením.
Každá konverze zachová původ výrobku i metody. Kategorie se nehádá podle fotky.

Výsledek soustav obsahuje carrier_end_uses_kwh, primary_carrier_end_uses_kwh,
auxiliary_by_end_use_kwh a měsíční matice. Pomocná elektřina je započtená jednou
v příslušném vytápění/TV; pomocný rozklad se k celku podruhé nepřičítá.
Referenční primární faktory přitom dál váží pomocnou elektřinu zvlášť. Chlazení
obytných zón se podle §9(7) neklasifikuje a ve smíšené budově se do této třídy
nezahrnuje; energie chlazení zůstává v celkové energetické bilanci.

`boundary_flow_audit` rozkládá čisté fyzikální toky po konstrukcích a měsících,
odděluje sluneční absorpci, oblohu, větrání a tepelné vazby. Nezaměňuj tyto
podepsané celoroční toky s normovou tabulkou využitelných zisků v režimech
vytápění/chlazení; tato část úplného PENB ještě není validovaná.

`calculate_penb_alternative` používá get_penb_schema.alternative a veřejný §7:
technické zamítnutí zastaví další posouzení, běžná návratnost musí být kratší
než životnost, u district_heat se porovnává delší návratnost výslovně zadané
náhrady nealternativního systému. Rovnost návratnosti nestačí; ekologická
proveditelnost připouští stejnou nebo nižší primární energii. Chybějící ekonomika
nebo srovnatelné energetické stavy zůstanou incomplete. Funkce sama neodhadne
životnost, cenu ani proveditelnost a nenahrazuje celý výpočet alternativ.

get_penb_compliance_register.methodology uvádí konkrétní právní/normový postup,
implementované soubory, související testy a zbývající důvod. bounded_component
není celá normová validace. Sedm dříve otevřených norem neznamená plné pročtení
a ověření celého požadovaného souboru norem. Pracovní PDF, testy, vlastní replay,
normová shoda a nepodepsaný úplný PENB zůstávají samostatnými stavy.

## Kontrola českého znění a korekcí (0.8.14)

Po obnovení přihlášení bylo v oficiálním vieweru přečteno §6.3–6.9.4,
NP4/NP5, příloha A.1–A.4 a F.1–F.4 ČSN EN ISO 6946:2020 (kat. 510854).
Čtyři ze sedmi základních vydání nyní mají dílčí článkovou kontrolu;
nejde o úplné ověření všech norem nebo českých dat.

Kombinovaná metoda má obecný limit mezí 1,5, ale české průkazné hodnocení
se kontroluje vůči 1,25 podle NP5; integrace vyšší poměr odmítne.
`surface_boundary` a `heat_flow` mohou ověřit konvenční povrchové odpory;
`well_ventilated_cavity` vyžaduje vyloučení dutiny a vnějších vrstev i odpor
pro klidný vzduch, `inside_or_unheated` má odpovídající vnitřní odpory z obou stran.
Nezaokrouhlené U se přenáší do dalších výpočtů, `reported` má vykázané hodnoty;
pro porovnání českého požadavku se podle NP4 stanoví další platné místo.

Korekce může mít předem doloženou hodnotu nebo `calculation.method`:
`air_voids_f2`, `fasteners_point_f3_1`, `fasteners_full_f3_2`, `inverted_xps_f4`.
F.2/F.3 používají odpor vybrané homogenní cesty bez mostů; automatické použití
kombinovaného průměru je chybné. Instalaci, χ, geometrii kotvy, srážky a činitel
vody musí mít agent doložené nebo jasně označené jako předpoklad.
Geometrie kotev se řídí částí 0.8.26; přímý spoj kovových opláštění není přibližnou větví nahrazovaný; předem doložené χ z ISO 10211 není vlastní výpočet bodového mostu.
F.4 je omezené na XPS a otopnou sezónu, jediné opravené U se nepoužije zároveň
do chlazení bez samostatné sezónní vazby. Přesně tříprocentní korekce se
konzervativně započítá podle §6.5.2, staré označení politiky je jen alias.

Ke třem původním příkladům přibyly dvě varianty kotev z TGD L 2022 str. 47–49;
nové čtyři přísné kontroly zachovají i neshodu publikovaného výsledného U
nerezové varianty způsobenou předčasným zaokrouhlením v příkladu.
Očekávání ani původní tolerance se neupravují podle našeho výsledku.

## Výpočet U ze skladeb (0.8.13)

`get_penb_construction_schema` → `calculate_penb_construction(case)` nabízí
homogenní a kombinovanou metodu ISO 6946 z explicitních vrstev a skutečných
společných plošných cest. Materiál má buď návrhovou lambda a tloušťku vrstvy,
nebo doložený odpor, vždy se zdrojem; vzduchové vrstvy vyžadují vlastní R.
Filmy, podíly a jejich geometrické uspořádání nemají skryté výchozí hodnoty.
Nástroj nepřijme kovový most přerušující izolaci ani poměr mezí nad 1,5.
Tři korekce se zadávají samostatně jako vypočtené/nepoužitelné/neznámé;
neznámá korekce není nula a blokuje použití celé skladby do výpočtu budovy.
Příloha F ani materiálové návrhové hodnoty se tímto nástrojem nepočítají.

Skladba v `configuration.constructions.<key>.assembly` odvodí U, uloží
mezivýsledky a původ do náhledu, výsledku, PDF i replay a odmítne rozporné U.
`input_status=assumed/mixed` zachová viditelnou neověřenost vstupů; kopie
publikovaného příkladu není doklad o skladbě uživatelova domu. Kapacita zůstává
samostatný vstup. Okna, dveře, zemina a proměnná tloušťka do této metody nepatří.

Nezávislé reference: veřejný vládní TGD L Dwellings 2022, A1 str. 49 a A3
str. 52–53, osm hodnot R/U v publikované přesnosti, originál s hashem.
Referenční tabulka používá zveřejněné odpory a předem dodanou korekci A1,
neprokazuje výpočet této korekce, správnost českých materiálů či celý PENB.
Zdroj: https://assets.gov.ie/static/documents/technical-guidance-document-l-conservation-of-fuel-and-energy-dwellings-2022.pdf

## Doložený čtecí přístup a rozsah kontroly (0.8.12)

`get_penb_compliance_register` nyní odděluje dostupnost textu, skutečně
kontrolované články a ověření implementace; sedm základních vydání bylo
18. 10. 2026 čitelných v přihlášeném oficiálním vieweru, tři mají dílčí
článkovou kontrolu a čtyři zatím jen ověřenou čitelnost.
Závěry a odkazy jsou v backend/penb_standards_review.py; chráněné texty se
nestahují, nekopírují do pluginu a nešíří v reprodukčních výstupech.
Existující oprávněné přihlášení použij bez nové žádosti o registraci.

Ověřené dílčí závěry: základní vnější hodnoty U souhlasí s kontrolovanými
řádky vydání 2025, jejich přiřazení k půdě a vnitřním konstrukcím však zůstává
pracovní; čistá plocha scanu nedokládá energeticky vztažnou plochu a společný
výzkumný řešič zón není přímou implementací hodinové přílohy D ISO 52016-1.
Validační plán této normy zahrnuje i chybějící případy 640, 900, 600FF a 900FF;
shoda jen BEST600/940 ani opakování vlastního výpočtu úplnou shodu neprokazuje.
Původní přísné neshody nepřepisuj ani neuvolňuj jejich toleranci.

Stav analýzy: 18. 10. 2026. Výsledkem je kontrolované zadání, geometrický výměnný
soubor, dílčí vlastní normové výpočty a spustitelné nezávislé reference.
**Úplný český normový PENB a automatické ovládání DEKSOFT/Energie nejsou
implementované. Z tohoto pluginu zatím nelze vydat legitimní PENB.**

## Výzkumná cesta EPB před doplněním norem (0.8.6)

Uživatel může výslovně odložit doplnění norem a pokračovat podle tabulek EPB.
Použij `get_epb_research_workbench` a `run_epb_research`; úplné normové zadání
není podmínkou tohoto výzkumného běhu. Původní příklady nejsou geometrií
uživatelova domu. Vlastní explicitní zadání lze předat jako JSON/JSON.gz;
převod uzavřeného modelu poskytuje samostatná pracovní větev popsaná výše.
Jednozónová hodinová větev přidává desku na zemině a akumulační hmotu PART;
nejde o celý výpočet soustav a českého PENB. Sdílený vícezónový řešič je
samostatné výzkumné rozšíření: `calculate_epb_research_building(case_file)`
podle schemas.building počítá 2–20 zón, jednu fyzickou příčku na každý skutečný
kontakt a její akumulaci pouze jednou. Kapacita HVAC 0 znamená vypnutý systém,
nikoli venkovní teplotu; nedostatečná kapacita má hlášené hodiny nedotápění.
MuZo má veřejnou geometrii tří místností EPB. Originální MZ2 používá jiný,
roční iterační postup a volnou měsíční RMS toleranci, proto se rozdíly
zveřejňují jako diagnostika bez tvrzení normové shody. Výsledkový ZIP obsahuje
hodinové teploty/výkony po místnostech i oba toky, akumulaci a bilanci příček.
Příčky neuváděj současně do vnějších surfaces, stejnou hmotu neduplikuj.
Výzkumná větev dnes má vyvážené vzduchové vazby a převod uzavřeného modelu;
latentní potřeby, úplné soustavy a národní volby nadále nejsou úplně ověřené.
Samostatně lze volat `calculate_epb_ground_slab` a `calculate_epb_research_zone`.
Nové reference čtou vstupy odděleně od očekávání z původních tabulek:
SFHn Calc_GrFl (106 hodnot) a celý roční hodinový příklad (30 přísných kontrol,
včetně maximálních chyb přes všech 8760 hodin). Původní malé neshody nezmizely.
Podezřelý odkaz Calc_GrFl!D7 → prázdné Input_GrFl!D28 zůstává označený.
Report, přesné vstupy, hodinové CSV a reprodukční ZIP jsou součástí skutečného
běhu. Opakuj `scripts/replay_epb_research.py <ZIP>`; toto opakování není další
nezávislá validace. Normy a národní volby budou potřebné pro konečné ověření
českého PENB, nikoli pro spuštění tohoto označeného výzkumného výpočtu.

## Vlastní normové jádro a skutečné testování (0.8.4)

PENB nepočítej z EnergyPlus. Výchozí cesta je `custom`.
`get_penb_normative_capabilities` vrací přesný rozsah a dostupnost normových dat.
`get_penb_compliance_register` uvádí dohledaná vydání ČAS, přístup k plnému znění,
opravám, národním volbám a konkrétní blokující kroky. ČSN 73 0540-2:2025 je
účinná od září 2025; tabulky z roku 2011 se bez ověření nepřebírají.
Oficiální sponzorovaný přístup https://sponzorpristup.agentura-cas.cz/ vyžaduje
osobní registraci a čtení v prohlížeči; nezaručuj dostupnost konkrétního vydání
před přihlášením, nestahuj ani nešiř chráněné normy.
`calculate_penb_monthly_zone` provádí ISO 52016-1:2017 §6.6 pro jednu zónu,
nepřetržitě nebo s jedním opakovaným útlumem podle §6.6.11.3. Vyžaduje explicitní
měsíční teploty a ozáření všech rovin, vlastnosti konstrukcí, zisky, průtok,
kapacitu i činitele využitelnosti s původem. Nepřebírá provozní EPW ani nastavení
modelace. Nepodporované hranice nebo pole odmítne. Nemění stav projektu na hotový PENB.

Před použitím nebo po změně jádra spusť `run_penb_reference_tests`. Testy mají
samostatné vstupy a nezávislé očekávané výstupy; kalkulátor reference nečte.
Protokol je dostupný v `/api/penb/reference-report` a UI **05 PENB → Přepočítat
referenční testy**. Uchovej zdrojové hashe, čísla stran/buněk, přesnost, verzi
jádra a všechny odchylky. Nepřepisuj očekávání podle našeho výsledku.

- MPO/EFEKT/ČVUT 2014: sada 24 případů pro 78/2013, TNI 73 0331 a měsíční ISO 13790.
  Aktuálně se počítají dílčí kontroly případů 01–03: obálka hodnocené i referenční
  budovy, větrání, soustavy, TV, osvětlení a účtování. Potřeba tepla/chladu je
  zveřejněný zaokrouhlený **vstup komponentového testu**, nikoliv ověřený výstup
  našeho jádra. Studená voda 10 °C a kapacita vody 4180 J/(kg K) jsou explicitní
  doplňující inženýrské vstupy, nikoliv ověření národního normového výběru.
  Tolerance šablony na str. 163–166 je 0 %; porovnává se publikovaná přesnost.
  U případu 03 zůstávají dvě neshody ročních součtů přibližně 1 kWh. Interval
  zaokrouhlení vstupů je diagnostika, nesmí z těchto neshod udělat splněný test.
- EPB Center 3.00 / únor 2026: BEST600 a BEST940, měsíční bilance vytápění,
  všechny měsíce a mezivýsledky. BEST940 zde zahrnuje noční útlum. Nejde o
  hodinové ověření BESTEST. Přísné numerické kritérium reprodukce je naše,
  není vydávané za předepsanou toleranci ISO. Originály CC BY-NC-ND 4.0 zůstávají
  nezměněné a lokální pro výzkumný test; Excel ani makra se nespouštějí.
- Současná česká vyhláška: samostatně faktory neobnovitelné energie hodnocené
  budovy, faktory referenční budovy podle účelu a hranice tříd. Historické
  faktory plynu 1,1 a elektřiny 3,0 se nesmějí přenést do dnešního režimu.

Veřejná hodinová klimadata MPO 2022 jsou lokálně uložená, SHA256 ověřená a mají
8760 hodin, pevné UTC+1 bez letního času; přímé záření BR je na horizontální
rovinu, nikoli DNI. Profily jsou uložené, jejich mapování zatím není ověřené.
Tato sada nenahrazuje původní měsíční klima TNI pro historické testy. Nevymýšlej
chybějící normovou tabulku nebo původní nezaokrouhlená data podle očekávaných výsledků.

`calculate_penb_hourly_zone` řeší citelnou hodinovou bilanci jedné zóny s
venkovními hranicemi, pěti uzly neprůsvitných a dvěma uzly průsvitných prvků.
Vyžaduje všechny filmové součinitele, rozložení kapacity, efektivní optiku,
profily a ozáření rovin; 744 h prosince + 8760 h roku bez DST. Regulace sleduje
operativní teplotu s explicitními výkony. Výsledky obsahují otisk vstupu a
uzavřenost matice i celkové energetické bilance. Žádné skryté profily nebo klima.
Hodinové nezávislé reference BEST600/940 jsou oddělené od měsíčních; porovnávají
12 měsíců a všech 8760 hodin. Přísné malé numerické neshody se neskrývají.
Zdrojové klima má 20 záporných hodnot ozáření v 10 hodinách; pro přesnou
reprodukci zůstávají označené, nejsou fyzikálně validovaným klimatem PENB.
Původní VBA má některé podíly typu Single; tím zatím není prokázaný celý původ
malých rozdílů proti našemu double výpočtu.

`calculate_penb_reference_envelope` počítá přílohu 1(4)–(6) z explicitních
aktuálních UN20, vnějších ploch, b a návrhových teplot: fr, e1, maximální U,
minimum referenčního toku podlahou a přirážku vazeb. Není to solver zeminy.
`calculate_penb_reference_primary` používá již vypočtené referenční dodané
energie, tabulku 4 a interpolaci tabulky 6 s vážením přes energeticky vztažné
plochy zón. Pro klasifikaci se vždy používá NZEB po 2022 i u prodeje starého
domu; referenční podmínky pro posouzení požadavku mohou být jiné.

Stále chybí úplná hodinová vazba, ISO 13370, nevytápěné a propojené zóny,
podrobné TZB, OZE/akumulace/alokace, celá česká referenční budova a kompletní
ověření národních voleb a vydání norem, protokolu a ENEX. Měsíční graf z hodin
nenahrazuje hodinový výpočet. U domu s FVE je měsíční jádro pro celý PENB nedostatečné.

Zdroje: [MPO referenční příklady 2014](https://efekt.gov.cz/upload/7799f3fd595eeee1fa66875530f33e8a/ef13_3130_new_web_cvut_projekt-zprava_celek_v0.pdf),
[EPB Center 2026](https://epb.center/document/demo-en-iso-52016-1/),
[MPO klima a profily 2022](https://mpo.gov.cz/cz/energetika/energeticka-ucinnost/prohlaseni-k-vyuzivani-hodinovych-klimatickych-dat-pri-vypoctu-energeticke-narocnosti-budov--270834/).

## Co znamená cíl „nahraji data a dostanu PENB“

Uživatel dodá dostupné podklady a odpoví na podstatné otázky vlastními slovy.
Agent z nich připraví model a normové zadání, doloží náhradní metody pro
nedostupné údaje, předá je skutečnému výpočtovému programu, ověří výsledek a
připraví úplný editovatelný balíček pro energetického specialistu. Specialista
musí práci odborně převzít a odpovídá za vydání, podpis a příslušnou evidenci;
jeho role není pouhé mechanické připojení podpisu k neověřenému výstupu AI.

Pracovní geometrie může vzniknout i s odhady. Přijetí odhadů pro skutečný
PENB vyžaduje doložený a přípustný postup; nejde o automatické povýšení
výchozího U nebo intuice z fotografie na normový vstup.

## Používané nástroje

1. `get_penb_requirements`, `get_penb_schema`, `get_penb_assessment(project_id)`.
   Zkontroluj verzi metodiky, skutečné schopnosti enginu a existující podklady.
   Nezaměň jednotlivé projekty a nepřebírej mezi nimi fyzikální parametry.
   Pro vybrané soubory zavolej `prepare_penb_intake(name,model_path?,photo_paths?,document_paths?)`;
   pro již nahraný dům totéž s `project_id` bez nového výběru souborů. Nástroj
   propojí normovou větev s běžným příjmem a vrátí oba plány; jeho výstup není
   automatická interpretace dokumentů ani hotový PENB.
2. Projdi původní soubory přes `read_evidence`, geometrii a aktuální pokrytí
   fasád. Při chybějících fotografiích platí povinné internetové hledání z hlavního
   skillu. Skrytá okna nejsou nulová plocha. Použij i výkresy, místní šetření a
   ověřitelné údaje výrobce; fotografie neprokáže skrytou skladbu konstrukce.
3. Zapni větev přes `record_penb_inputs(...,inputs=[],goal_enabled=true)`;
   zvol výchozí `custom`; `deksoft` a `energie` jsou volitelné cesty předání,
   pokud je uživatel zvolí a máme skutečný přístup. Není to souhlas s nákupem
   licence nebo odesláním budovy do cloudu.
4. Vyplň postupně **20 strukturovaných skupin** podle schématu. Záznam obsahuje
   hodnotu, stav, metodu/původ, soubor a stranu nebo konkrétní zdůvodnění,
   nejistotu, dostupnost a další krok. `unknown` má null. `unavailable` zůstává
   otevřený problém s náhradní cestou; na stejný nedostupný dokument se neptej
   znovu. `not_applicable` vyžaduje fyzický/metodický důvod. Statusy jsou
   deklarace původu, nikoli nezávislé potvrzení pravdivosti nebo podpis.
5. Doplň nejprve údaje z podkladů, pak nejvýše tři související otázky. Rozliš
   vstup pro současný a navržený stav. Revizi čti před každým zápisem. Změna
   modelu nebo použitých originálů zneplatní přijetí vstupů; samotné přepnutí
   enginu nebo prázdný zápis je znovu nepotvrdí.
6. `preview_penb_package` → prohlédni blockers → `prepare_penb_package`
   s totožnou revizí a preview_sha256. ZIP lze připravit i neúplný, ale musí
   tak zůstat označený. Obsahuje zadání, přehled požadavků/nejasností, hashe,
   použité originály a uzavřenou geometrii gbXML 7.03, pokud projde kompilací
   a oficiálním XSD. gbXML není ENEX XML ani nativní projekt všech TZB.
   Audit rozlišuje hrubé plochy, plochy výplní a neprůsvitné části, vzduchový
   a uzavřený analytický objem. Čistá podlahová plocha není energeticky vztažná
   plocha; vnější plochy/objemy nejsou automaticky doměřené. DEKSOFT od února
   2026 dokumentuje převzetí AirVolume/FloorArea přes AnalysisParameter; přenos
   je přesto nutné ověřit skutečným importem.
7. **Skutečný normový výpočet:** pro vlastní jádro postupuj podle rozsahu a testů
   výše. Je-li zvolené předání, použij přístupnou licencovanou verzi zvoleného
   programu. Neexistuje implementované volání API nebo CLI, které bys mohl
   předstírat. DEKSOFT dokumentuje import gbXML a pomocný import ploch z Excelu;
   rozsah přenosu všech parametrů a import konkrétního exportu je třeba
   skutečně ověřit. Energie 2026 je podle výrobce aplikace pro Windows 10/11;
   běh na místním Macu a její import nelze slíbit bez ověření.
8. Vrať původní protokol PDF, skutečný editovatelný nativní vstup a výsledková
   data přes `upload_penb_artifact` pro tři odpovídající role. Soubory mohou
   obsahovat ZIP, který se pouze uchová. Nespouštěj ani nerozbaluj jeho obsah.
   `record_penb_calculation` přijímá pouze doložený výsledek pro přesný otisk
   zadání, DEKSOFT/Energie, verzi/metodu, hodnocené i referenční ukazatele,
   12 měsíců, energonositele a šest účelů. Ověřuje numerickou bilanci a soubory;
   neověřuje autentický původce programu ani správnost celého jeho jádra.
9. Připrav kompletní balíček pro specialistu a uveď, co je neověřené. Aktuální
   MVP vždy vrací `can_issue=false`. Nefalšuj oprávnění, podpis, identifikátor
   evidence, ENEX XML, výstup výrobce nebo energii z IdeaI Loads.

## Zásadní rozlišení

| Oblast | Provozní simulace RE:BUILD | PENB |
|---|---|---|
| Počasí | Nejbližší použitelný EPW, případně měřený rok | Předepsané normové klimatické údaje |
| Užívání | Reálné teploty, lidé a kalendáře | Typické užívání příslušných prostor dle metodiky |
| Geometrie | Scan a analytické tepelné hranice | Ověřená obálka a předepsané rozměrové konvence |
| Plocha | Čistá podlahová plocha či plocha zóny | Samostatně energeticky vztažná plocha |
| Teplo | Ideal Loads: potřeba tepla/chladu | Systémy, účinnosti, ztráty, pomocné energie, energonositele |
| Referenční objekt | Baseline téže budovy | Česká referenční budova podle vyhlášky |
| FVE | Nynější popis není simulovaná výroba | Metodicky správná výroba, využití, export a alokace |
| Výstup | Provozní a citlivostní analýza | Ukazatele, třídy, protokol, grafika, opatření a evidence |

Pro chlazení, úpravu vlhkosti nebo výrobu elektřiny vyžaduje § 4 odst. 1
vyhlášky 264/2020 Sb. výpočet v nejvýše hodinovém kroku. Měsíční graf po
agregaci hodinových výsledků není měsíční výpočtová metoda. Není-li přítomnost
těchto systémů doložená, připrav hodinovou cestu.

Obytné a neobytné prostory nelze spojovat do jediné výpočtové zóny. Samostatná
místnost není vždy samostatná normová zóna. Sloučení je odborné rozhodnutí
podle podmínek užívání, systémů a výpočtové metody, s uchováním geometrie.

Nezaměň Ug skla za Uw celé výplně, základní U bez izolace za U celé konstrukce,
suchou laboratorní lambdu za návrhovou hodnotu, infiltrační odhad za normové
větrání a teplotu nenarušené zeminy z EPW za řešení styku budovy se zeminou.
Zahrň tepelné vazby, styk se sousedem/nevytápěným prostorem a skutečné stínění.

## Minimální důkaz a náhradní cesta

| Skupina | Obvyklý podklad | Když není dostupný |
|---|---|---|
| Identita/rozsah/stav | Adresa, RÚIAN/katastr, zadání, aktuální dokumentace | Ověřit objekt podle polohy a šetřením; nerozhodnutý rozsah blokuje průkaz |
| Rozměry/otvory | Plány a kontrolní zaměření, IFC nebo scan s převodem na obálku | Doplnit několik účelných měření; veřejný model je pracovní hypotéza |
| Konstrukce | Projekt, technické listy, průzkum | Doložený přípustný náhradní normový postup nebo cílená sonda; citlivost určí prioritu |
| Výplně | Štítky, doklady, výrobce, ověřené rozměry | Typ, stáří, místní šetření a přípustné náhradní hodnoty |
| TZB | Projekt, štítky, zařízení a rozvody, regulace | Fotografie štítků/technické místnosti a rozhovor; specialista doplní metodické zjednodušení |
| Užívání | Funkce prostor a běžné provozní členění | Popsat slovně a přiřadit normový profil; osobní kalendář není normový profil |
| Klima | Datový soubor/vestavěná normová sada ověřené verze programu | Zajistit přípustnou normovou sadu; ne nahradit libovolným EPW |

Řez a podrobné skladby jsou vítaný bonus, nejsou povinný formát příjmu dat.
Povinné jsou dostatečně odůvodněné výsledné vstupy. Měření spotřeb pomůže
odhalit chyby a kalibrovat provozní model, samo neurčí jednoznačně skladbu
stěny a nenahradí normové podmínky PENB.

## Právní a metodická vazba

- [406/2000 Sb., § 7a a § 10](https://www.zakonyprolidi.cz/cs/2000-406):
  průkaz a odpovědnost oprávněného energetického specialisty, příslušná evidence.
- [264/2020 Sb. ve znění 222/2024 Sb.](https://www.zakonyprolidi.cz/cs/2020-264):
  § 2–6 hodnocení a referenční budova, § 4 krok výpočtu, § 7 alternativy,
  § 8 opatření, § 9 a příloha 4 protokol/grafika, příloha 5 výpočtové podmínky.
- [280/2023 Sb.](https://www.zakonyprolidi.cz/cs/2023-280) a
  [MPO, říjen 2024, kapitola 5](https://mpo.gov.cz/assets/cz/energetika/uspory-energie/energeticti-specialiste/informace-pro-energeticke-specialisty/2024/10/Metodika-vykon-cinnosti-ES-rijen-2024.pdf):
  původní editovatelné vstupy, příslušná elektronická data a PDF pro evidenci.
  Ověř aktuální předepsaný formát; obecné JSON ani gbXML jej nenahrazuje.

Sedm základních vydání ČSN bylo dostupných v oprávněném čtecím přístupu;
chráněné plné texty nejsou ukládané v projektu ani pluginu. Před skutečným
vydáním ověř aktuální právní stav, vydání odkazovaných norem a národní volby
se specialistou; nezaměň časové razítko této rešerše za průběžnou právní kontrolu.

## Software: co je a není doložená certifikace

Z prověřených předpisů nevyplývá obecná povinnost používat jeden státem
certifikovaný seznam programů. Jde o závěr z rešerše, nikoli potvrzení MPO
konkrétnímu našemu softwaru. Povinnost správné metodiky a odpovědnost specialisty
zůstávají. Obecný EnergyPlus také není hotová implementace českého PENB.

DEKSOFT zveřejňuje testování podle ASHRAE 140 a EN 15265; Energie zveřejnila
porovnání podle ASHRAE 140 pro konkrétní ročník. Historická oznámení o uznání
BRE/BREEAM pro určitý účel/produkt nejsou automaticky aktuální certifikací
každé nové verze pro český PENB. Ověř přesnou verzi, metodu, rozsah testů a
odchylky; samotné logo nebo shoda s jedním konkurenčním programem nestačí.

Zdroje: [DEKSOFT testování](https://deksoft.eu/programy/energetika/testovani-energetika),
[DEKSOFT import gbXML](https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/story-255),
[Energie 2026](https://kcad.cz/cz/stavebni-fyzika/tepelna-technika/energie/),
[BRE schválené programy pro Ene 01](https://kb.breeam.com/us/knowledgebase/internationally-approved-ene-01-calculation-software/).

## Co musí být doplněno před produkčním vydáváním

1. **Výpočet:** ověřený adapter konkrétního DEKSOFT/Energie, oprávněný přístup
   a licence, nebo vlastní české normové jádro s licencovanými normami/data.
   Nevyvozuj existenci veřejného API; dosud nebylo ověřeno.
2. **Přenos:** referenční dům včetně všech ploch, otvorů, U, vazeb, TZB, profilů
   a OZE importovat, otevřít v programu a porovnat hodnoty/počty/plochy.
   XML proti XSD prokazuje strukturu, nikoli fyzikální správnost importu.
3. **Validace výpočtu:** verze jádra, referenční příklady, použitelné ASHRAE/EN
   testy, samostatné české referenční hodnoty, faktory primární energie,
   třídy, okrajové případy, FVE a úplnost protokolu. Zapisovat odchylky.
4. **Odborné převzetí:** dohodnutý specialista s aktuálním oprávněním, kontrola
   zdrojů a důležitých vstupů, záznam jeho skutečného rozhodnutí a podpisu.
   Agent nemůže tvrdit, že tuto kontrolu vykonal specialista.
5. **Evidence:** skutečný postup ENEX, požadovaná data v aktuálním formátu,
   archivace editovatelného zadání a finálního PDF; bez vymyšlených ID.
6. **Provoz:** verzování metodiky a dat, přístupová práva, uchování podkladů,
   zálohy/obnova, ochrana přístupů a ověřitelná historie změn. U cloudového
   výpočtu řešit rozsah odesílaných údajů a přístup; lokální export nic neposílá.

Hodnocení G může být správně vydaný PENB. Připravenost nebo platnost dokumentu
není totéž jako splnění požadavků na novostavbu či změnu dokončené budovy.

## Celý pracovní výpočet a dokument v dostupném rozsahu (0.8.7)

Pro skutečnou uzavřenou budovu použij get_penb_working_schema a
get_penb_working_calculations; preview_penb_working_calculation vrací přesnou
konfiguraci a podpis náhledu. Bez explicitní configuration se použije pouze úplné zadání obecného workflow;
neexistuje automatický kandidát odhadnutý z provozního nastavení projektu.
Se stejnými argumenty spusť run_penb_working_calculation s acknowledgement
unsigned_working_draft a počkej přes get_job na complete. Výsledek obsahuje
PDF s prázdnými poli specialisty a jasným pracovním označením, čtyři scénáře,
osm citlivostních přepočtů, hodinové bilance a replay ZIP. Žádný projekt se
nepřepisuje ani neschvaluje. Neuzavřené nebo agregované bloky se odmítnou.

MPO profily se párují podle názvu a všech 365 dnů; zachovávají se chyby
zdrojových čísel profilů i pojmenování společného kalendáře Obch2. Hodinové
klima je společné české MPO, nikoli nejbližší provozní EPW. Hranice zeminy
je označenou 1D harmonickou aproximací a sluneční transpozice izotropním
výzkumným modelem. Souhrnné TZB a PV řízení nelze vydávat za úplné EN 15316.
Reprodukce všech vstupů, scénářů, hodin a toků příček se provádí skriptem
scripts/replay_penb_assessment.py ve stejné verzi RE:BUILD; neopravňuje vydat PENB.

V přehledu každé neověřené části zachovej jednu větu obsahující konkrétní
důvod; stejné věty musí být v PDF/UI/JSON a nezaměňují se s úspěšnými testy.
PDF po vygenerování vykresli a prohlédni všechny stránky, ne jen součty.

## Reprodukce a neshody (0.8.17)

Z původních 410 kontrol je 407 přísně shodných; 59 dřívějších odchylek
odstranilo přesné napodobení Single doplňku vnitřních zisků ve zvláštním
reprodukčním režimu, nikoli změna tolerance nebo fyzikálních parametrů.
Běžná fyzikální bilance tento nepatrný numerický přebytek nepřebírá.
Dva součty MPO nemají zveřejněné nezaokrouhlené mezivýsledky a třetí
příklad zaokrouhluje předčasně; jejich status fail a původní čísla zůstávají,
objekt resolution vysvětluje důvod a není původním vstupem.

Nový calculate_penb_solar_perez reprodukuje dvě roční reference × osm rovin
včetně difuzních složek a sluneční výšky. Vyžaduje source_basis a explicitní
konstantu epsilon; 1,104 je reprodukce EPB a 1,014 oddělená větev čekající
na úplnou normovou kontrolu. Vstup je DHI + DNI, nikoli české BR.
Tento nástroj nemění produkční solární adaptér ani stav celého PENB.

### Výslovné vytápěcí okruhy a zdrojové rozpory

Nové `calculate_penb_heating_distribution` přijímá schéma
`heating_distribution_component`; roční `heating_circuits` patří do skupiny
`heating.value.calculation`. Zachovej délky, lineární U, teplotní hranice,
návrhové údaje čerpadla, skutečné provozní doby a příjemce vratného tepla.
Každá vytápěná zóna musí patřit právě jednomu okruhu, okolní zóna potrubí
může být jiná. Souhrnná distribuční účinnost musí být 1, společný pomocný
příkon a souhrnný činitel vratných ztrát 0, aby se nic neduplikovalo.

Deset vybraných uložených hodnot návrhu EPB2014 má vlastní oddělené porovnání,
celý rozporný sešit není přijat. Finální EN15316-3 nebyla ve sponzorovaném
seznamu dostupná; její úplné postupy a české volby tedy zůstávají neověřené.
Připomínky autora EPB2022 vysvětlují historické problémy zkoušek ISO a
průvodce2026 změny vstupů; nejde o oficiální korigendum a původní reference
ani tolerance se jimi nepřepisují. Výměna zdroje musí znovu přepočítat
tepelnou bilanci budovy se změněnými vratnými ztrátami.

Při doloženém jmenovitém příkonu sdílení lze zvolit poměrnou dobu chodu
`load_proportional_runtime` s `nominal_emitter_input_kw`; Q/Pn nesmí
překročit dostupnou dobu. Tato větev je spojitá i pro malé potřeby, což
řeší kmitání celohodinového zapínání v iteraci vratných ztrát. Jmenovitý
příkon neodhaduj z maxima roční simulace; bez jeho podkladu si vyžádej
konkrétní údaj nebo doložený provozní časový průběh.
