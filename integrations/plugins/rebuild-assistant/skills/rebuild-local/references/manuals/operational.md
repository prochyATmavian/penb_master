# Technický postup: operational

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Přehled skutečných vstupů před porovnáním (0.8.63)

Před každým provozním porovnáním použij get_calculation_review(project_id).
Přehled kompiluje skutečné nativní vstupy každé varianty, odděluje doložené
hodnoty se zdrojem/stranou, odhady, výchozí náhrady, odvozené ekvivalenty,
chybějící informace a rozpory. source_facts s documented_registered jsou jen
zadání PENB; nesmějí být vydávané za spotřebované parametry Ideal Loads.
Známé U nedokládá neznámou hustotu/kapacitu ani SHGC. Zdrojové vrstvy zůstávají
uchované, ale provozní solver používá explicitní ekvivalent. Ideal Loads má
neomezený výkon a nepočítá automaticky účinnost zdroje, palivo, TV či ventilátory.

Zkontroluj blockers a scénáře pro VŠECHNY varianty před prvním solverem finálního porovnání.
baseline_only půdní profil není příprava opatření. Chybějící, zastaralý nebo
nekonvergentní profil zeminy každé varianty blokuje založení porovnávací úlohy.
Nekopíruj výchozí profil, nevypínej sezonní zeminu a nepřepisuj doložené
hodnoty kvůli průchodu. Potřebuje-li varianta přípravu, připrav odpovídající
referenci a prepare_ground_model pro všechny varianty podle skutečných schémat.

Před vyžádaným během ukaž nejistoty a skutečně použité náhrady uživateli;
nejde o nový souhlas se schválením geometrie. run_comparison, run_model_test
a run_test_comparison vyžadují calculation_review_sha256 ze skutečně
prohlédnutého review_sha256. Změna dat, zdrojů, počasí či implementace vyžaduje
nový přehled. API i worker kontrolují připravenost před solverem; starý hash
nelze nahradit přeznačením odhadů. Oprávnění k běhu/schválení zůstává samostatné.

S úlohou se ukládá calculation-review.json; GET /api/jobs/{id}/calculation-review
vrací přesný historický přehled zahrnutý v balíčku výsledků. Aktuální přehled
projektu není automaticky přehledem dřívějšího běhu. UI Výsledky a dialog před
spuštěním ukazují stejné API, filtry původu, zdroje a oddělenou evidenci údajů.



## Pořadí katalogu a sezonní hranice, diagnostika výplní (0.8.62)

Energetický emitter nejdřív přiřadí skutečný katalog construction_inputs,
a až pak ověří a zapojí sezonní zeminu. Profil připravený nad typyP1/P2/P3
se nesmí porovnávat se záložními podlahami. Test ověřuje skutečný katalog,
platný profil i odmítnutí po změně doloženéhoU; neměň vstup kvůli průchodu.

U run_energy_export_check nepostačí0severe. Prohlédni také get_job a
get_energy_job_diagnostics, včetně geometrií a varování CHKSBS. Skutečný
get_job.result.geometry_audit.fenestration.reports obsahuje přesnýparent_id,
opening_id, outside_parent_area_m2 a touches_parent_edge. Varování pro
výplň na hraně lze ponechat jen s nulovým přesahujícím obsahem a správným
hostitelem v tomto auditu; neznámý hostitel nebo reálný přesah vyžaduje
opravu. Nedělej falešné mezery zmenšováním doložených výplní. Diagnostiku
nezamlčuj ani nevydávej úspěch solveru za přejímku původních výkresů.

Příprava exportu váže přesný otisk implementace. Změna jiného backendového
modulu mezi preview a prepare může správně vyvolat409. Načti aktuální stav,
přezkoumej nový náhled a ulož jej bez odstranění této ochrany. Změna samotné
přípravy nepřepisuje zdrojové údaje ani neuděluje souhlas ke geometrii.


## Pohled a slučování tepelných zón

Tepelné zóny jsou pracovní odhady z naměřených nebo trasovaných příček. Pohled Tepelné zóny vždy otevři bez stropů a v jednom podlaží, s viditelnými stavebními příčkami a různými barvami zón. Pro dokumentový recept použij preview_thermal_zoning / apply_thermal_zoning; původní bloky, konstrukce a zdroje zůstávají zachované. Zkontroluj pokrytí plochy a nevydávej kandidátní místnosti za ověřené tepelné režimy.

Uživatel může vybrat sousední místnosti a sloučit je do jedné tepelné zóny. Společný topný okruh není sám důkaz stejné teploty; do reason ulož výslovný modelový předpoklad. preview_thermal_zone_merge → zkontrolovat výšky, návaznosti, vnější otvory, obálku a tepelné režimy → merge_thermal_zones s čerstvou revizí. Místnosti musí sousedit svislou plochou, mít stejné podlaží, tepelnou roli a režimy; různé podlahy/výšky vyžadují preserve_level_parts=true. Původní příčky se nemažou; export zachová jejich nominální tepelnou kapacitu zjednodušeným InternalMass (skladbu ověřit). unmerge_thermal_zone vrátí původní místnosti/otvory a zachová jiné skupiny. Neprováděj automatické sloučení jen podle roku, fotografie, blízkosti nebo odhadnutého okruhu. Změna zón zneplatní posouzení prostředí a profily půdy; znovu je prověř a nic automaticky neschvaluj.



### Pojmenované zóny a diktování sloučení

Názvy a kódy zón kresli přímo na vodorovnou podlahu každé místnosti, uvnitř jejího obrysu. Jde o text ve 3D scéně, který se s modelem přibližuje a otáčí; nepoužívej plovoucí karty, spojnice ani rozložení popisků mimo místnosti. Malé místnosti vyžadují přiblížení. Zachovej barvy podlah a viditelné příčky. `get_thermal_zoning` vrací `project_id`, `revision` a `labels`: přesné `zone_id`, stabilní krátký `code` (Z01…), celý `name`, zkrácený `caption`, `story` a vnitřní kotevní `point`. Stejná označení používá web a seznam. Zkrácený popisek pouze vypouští opakovaný kontext automatických názvů; plný název je dostupný při najetí a v seznamu. Neodhaduj identitu z pořadí na obrazovce. Před zpracováním povelu „sluč Z01 a Z03“ načti čerstvé zónování právě otevřeného projektu a použij jeho revizi; `preview_thermal_zone_merge`, `merge_thermal_zones` a `unmerge_thermal_zone` přijímají přesná ID i zobrazené kódy. Kódy jsou místní pro projekt, drží se původních buněk při změně podlaží/slučování/vrácení a sloučená skupina získá vlastní kód. Zaniklé členské kódy nelze použít jako aktivní skupinu. Nové odvození příček může kódy změnit; při neplatném nebo nejednoznačném označení načti aktuální mapu, nespojuj jinou zónu odhadem. Název uživatelského návrhu ani kód nedokazuje skutečnou funkci místnosti nebo topný okruh.



### Slučování při různých výškách a podlahách

MCP preview_thermal_zone_merge i merge_thermal_zones podporují preserve_level_parts=true. Při výslovně požadovaném sloučení místností s různými podlahami/výškami zachovej geometrii pomocí této volby; podlahy ani výšky nevyrovnávej. Prohlédni composite_zones a labels.parts z čerstvého get_thermal_zoning: stejné označení skupiny se kreslí na každou původní podlahu a všechny mají jednu barvu. base_zones obsahují přesné původní části; výškový obal v agregovaném Room není společná světlá výška. Objem je skutečný součet objemů částí. Vyžaduje se stejný story, tepelný režim a souvislý kontakt svislou plochou. Výchozí volba false zachovává dosavadní přísné slučování stejných výšek.

Složená zóna má jeden předpokládaný teplotní stav. Energetický export používá skutečné původní hranolové části, dělí stěny v XY i Z, páruje kontakty a zachovává vnější části otvorů. Vnitřní kontakty stejné zóny se neexportují jako obálka; neprůhledné příčky zůstávají ekvivalentní InternalMass. Výškový obal nikdy nepoužívej jako náhradní kvádr. Šikmé střechy složených zón zatím podporované nejsou. unmerge_thermal_zone obnoví původní části a kódy.



## Pouze implementované operace a opakovatelný energetický export

Všechny operace nad projektem prováděj přes registrované MCP funkce RE:BUILD.
Na začátku načti `get_rebuild_operations`; vrací skutečné názvy, popisy a JSON
schémata argumentů přímo z registru běžícího MCP. Dále načti
`get_reconstruction_plan` a `get_energy_export_plan`. Neodvozuj názvy funkcí,
parametry nebo chybějící operace z přirozeného jazyka. Pokud operace chybí,
nejprve ji implementuj v aplikaci a MCP, otestuj a znovu ověř registr. Nepiš
projekt přímo do SQLite/souborů a nepoužívej ad hoc skript jako náhradu nástroje.
Vývoj kódu a izolované testy aplikace jsou samostatná činnost.


## Nativní roční výpočet se stíněním okolí

Standard používá implementované MCP funkce, nikoli improvizované změny DB.
Načti `get_rebuild_operations` a `get_energy_export_plan` pro aktuální revizi.
Nejdřív zavolej `prepare_energyplus_runtime(project_id,expected_revision)` a
vyčkej `get_job` se stavem complete. Funkce sestaví nebo ověří připnutý
oficiální EnergyPlus 26.1 (commit a SHA256 v runtime.json) v samostatném
adresáři. Původní instalaci nemění. První sestavení vyžaduje C++ toolchain,
CMake/Ninja, síť pro oficiální zdroj a volné místo; další volání ověřují cache.

Patch opravuje nativní ID přijímačů v diagnostice a pouze při FullExterior
bez odrazů, PV/generátorů, kolektorů a daylightingu vynechává výpočet
NEPOUŽÍVANÉHO přijímaného ozáření oddělených objektů okolí. Všechny tyto
objekty dál zůstávají ve vrhání stínů na všechny tepelné plochy budovy.
Podmínky nezávisle kontroluje Python i C++; příznak platí jen pro daný
proces. Neprůhledné plochy se řadí před propustné a od největších.
Místo exponenciálního započítávání průniků se přijímač rozdělí na disjunktní
konvexní oblasti. Jejich propustnost je součinem všech příslušných stínů,
včetně sezónních rozvrhů. Již neprůhlednou oblast další stín nezmění.
Průsečíky se počítají v homogenních jednotkách EnergyPlus a zaokrouhlí se
na jeho celočíselnou síť při výstupu; čištění duplicit má pouze strojovou
toleranci 32 epsilon krát měřítko souřadnic. Nejde o zjednodušení terénu.
Nativní referenční testy ověřují měsíční energie do 0,001 kWh a hodinové
teploty do 0,0000001 °C proti původnímu solveru, navíc nezávislé průniky GEOS.
 Verze solveru má příponu REBUILD-context-receivers-7, manifest
obsahuje hashe binárních souborů a přesný patch. Sdílený offline runtime
je `/api/energyplus-runtime/bundle.zip`; nebalí se opakovaně do každého modelu.
Explicitní ENERGYPLUS_BIN se respektuje, neověřený solver nikdy nezíská
výjimku pro chybně identifikované přijímače.

1. Výchozí numerika zachovává přesný terén: tolerance 0 m. Pokud je nutné
   změnit algoritmus/kapacitu, použij `configure_energy_solver`, např.
   terrain_tolerance_m=0, clipping_algorithm="SutherlandHodgman",
   maximum_overlap_figures=200000. Vyčkej preparation_job_id přes get_job;
   jde o přípravu sítě, nikoli simulaci. Vrácená revize je neschválená.
2. `preview_energy_export` zkompiluje skutečné části včetně složených zón
   s různými výškami a podlahami. Zkontroluj uzavření každé zóny, kladný objem,
   protější líce, otvory, EPW, geometrii okolí a odhady. Poté předej přesný
   preview_sha256 do `prepare_energy_export` a používej vrácenou novou revizi.
   Změna kódu, geometrie, parametrů či EPW vyžaduje nový náhled a přípravu.
3. `export_energy_model` uloží roční epJSON, EPW, projekt, audit, skutečný
   plán funkcí, zdroje, runtime manifest/patch a SHA256 každého souboru.
   `scripts/replay_energy_export.py` ověří všechny bajty a při --energyplus
   ověří nativní binárku/verzi, použije zaznamenané prostředí a spustí přesný
   uložený vstup. Runtime ZIP je společný pro všechny modely.
4. Před novým ročním během s okolím proveď
   `run_energy_export_check(project_id,expected_revision,acknowledge_test_assumptions=true,scope="full",period="two-days")`.
   Vyčkej complete, 48 platných hodinových teplot pro každou zónu, nula
   Severe/Fatal a shading_diagnostics.thermal_receivers_valid=true.
5. Na STEJNÉ připravené revizi spusť samostatný
   `run_energy_export_check(...,scope="full",period="annual")`.
   Vyčkej complete, 8760 hodnot pro každou zónu, všech 12 skutečných měsíců,
   nula Severe/Fatal/chyb uzavření a žádné chybné tepelné či neznámé překryvy.
   Krátká kontrola ani scope="geometry" nenahrazují roční výsledek.
6. Dlouhou fázi čti přes `get_energy_job_diagnostics`; native_profile=true
   vzorkuje jen ověřený vlastní proces úlohy. Asynchronní úloha přetrvá
   limit MCP volání; aktivní CPU či zápis souborů udržují heartbeat.
   Nativní běh má bezpečnostní strop 7200 s a detekci 600 s skutečné
   neaktivity, nikoli pevné ukončení produktivního běhu po 180/300/600 s.
   `cancel_energy_job` zachová vstupy a log a ukončí jen vlastní proces.

Nativní kapacitní upozornění se nikdy neignorují podle procesního kódu 0.
Stock EnergyPlus má u těchto hlášení chybné indexy: jakékoli Too many figures /
vertices znamená odmítnutí. Teprve ověřený patch s korektními ID dovolí audit
odlišit výslovně identifikované nepoužité přijímače okolí; tepelný či neznámý
přijímač vždy blokuje výsledek. Originální upozornění se uchovávají a jejich
počet se nesmí popsat jako nula. Historické nativní úspěchy s chybnými stíny
se při čtení označí jako neúspěšné bez přepsání původního archivu.

Koplanární sloučení zachovává sjednocení ploch stejného objektu a propustnosti;
poloprostorový důkaz ponechá potřebnou orientaci vůči VŠEM tepelným vrcholům,
a pokud důkaz chybí, zapíše obě strany. Globální DoNotMirrorDetachedShading
je fyzikální nastavení, nikoli ignorovatelná diagnostická volba. Souřadnice,
sezónní vegetace, sousedé, sever ani rozsah se kvůli rychlosti nemění.
Ořez pod nejnižším přijímačem platí pouze pro solver; původní scéna zůstává.
Staré téměř svislé artefakty terénu oprav přes preview_map_alignment →
apply_map_alignment se STEJNÝMI uloženými body, kotvou a výškovým posunem;
nový ořez používá omezenou triangulaci a rovinu zdrojového DMR trojúhelníku.

Volitelná tolerance terénu >0 je výslovná numerická aproximace, nikoli zdrojový
fakt. Adaptivní TIN musí certifikovat odchylku proti všem zdrojovým trojúhelníkům
včetně průsečíků hran a zachovat XY doménu/otvory. Audit i UI ukážou skutečnou
odchylku a počty ploch. Když redukce není prokazatelná, ponechá původní fasety;
toleranci nezvyšuj potichu. Pro aktuální přesný postup ji ponech 0.

`reuse_energy_export_result` vyžaduje původní úspěšný plný roční běh stejného
projektu, shodný fyzikální vstup, skutečné EPW bajty a přesný solver. Doklad
zachová původní simulated_revision/input hash a původní archiv; nejde o nový
nativní běh. Materiály, provoz, klima, zóny a stínicí nastavení se nemohou lišit.

Výsledek Ideal Loads je potřeba tepla/chladu při označených pracovních
předpokladech. Neznamená kalibraci spotřeby ani lidské schválení budovy;
konstantní zeminu či chybějící skladby neměň jen kvůli potlačení upozornění.
Schválené porovnání dále vyžaduje výslovné approve_project a run_comparison.
Pro reprodukovatelné volání používej scripts/rebuild_operation.py: vybere
skutečnou registrovanou funkci, ověří argumenty proti schématu a uloží účtenku
s přesnými argumenty, schématem a výsledkem. Neprováděj projektové operace
ad hoc SQL či neimplementovanými kroky.


## Samostatná energetická větev

Výsledkem tohoto požadavku je pracovní geometrie, nikoli automaticky energetická simulace. Agregované bloky z výkresů mohou mít jiné rozdělení než tepelné zóny. validace, tepelné návaznosti, materiály a provoz vyžadují samostatné ověření. `approve_project` použij jen po výslovném potvrzení konkrétní revize uživatelem. Požadavek vymodelovat dům není souhlas se schválením nebo simulací. Technický test EnergyPlus spouštěj pouze v jeho vyžádaném rozsahu. Ideal Loads není spotřeba paliva, elektřiny, TUV ani výroba FVE.

Pokračování pro RoomPlan, fotografické doplnění, opravy schodišť, mapové okolí, zónování, sezónní zeminu a citlivost: [references/scan-workflow.md](../../../reconstruct-building/references/scan-workflow.md) a skill `rebuild-local` v tomto pluginu. Vstupní rady: [references/input-guide.md](../../../reconstruct-building/references/input-guide.md). Kontrola výstupu: [references/acceptance.md](../../../reconstruct-building/references/acceptance.md).


