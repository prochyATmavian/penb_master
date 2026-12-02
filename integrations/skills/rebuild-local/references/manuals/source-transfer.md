# Technický postup: source-transfer

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Zdrojové objemy, větrání a rozdělená schodišťová rozhraní (0.8.60)

Pokud vzduchový průřez schodiště tvoří více nespojitých částí, zadej
thermal_connection.air_openings jako seznam explicitních tras a společný
air_reference. Používá se jediná vazba dvojice zón a jediný odhad mixing_ach;
nejde o více nezávislých průtoků. Sealed_lower_cell_ids zachovává pevnou
konstrukci nad uzavřenou místností. Náhled musí doložit pokrytí celého
fyzického otvoru, bez průniku vzduchových masek do uzavřené místnosti.

get_zone_thermal_conditions → set_zone_thermal_conditions umožňuje uložit
celé mapování zón s air_volume_components. Každá zdrojová místnost má vlastní
čistou plochu, světlou výšku, původ a nejistotu přiřazení. Nativní Zone.volume
spotřebuje součet jejich objemů; hrubé povrchy se tím neposunou. Nezapočítej
terasu, smazanou místnost ani stejnou zdrojovou místnost dvakrát. Odlišnost
nominální výšky pod schody a skutečného šikmého podhledu zůstává rozporem.

Je-li doložen jen průměrný průtok a roční doba provozu VZT, lze výslovně
použít annual_ventilation jako ODHAD ročního průměru citelného toku:
design_flow_m3h × operating_flow_factor × annual_operating_fraction ×
(1−recovery_percent/100) × allocation_fraction. Rozdělení každého systému
musí mít součet1; infiltrace se zadá zvlášť jako infiltration_ach. Backend
přepočítá tok skutečným vzduchovým objemem na efektivní ACH. Není to hodinový
model VZT, latentních toků, ventilátorů, kotle, VRV ani spotřeby paliva.
Doložené parametry zdrojů a historické výsledky zachovej v doménovém zadání
PENB, odlišně od skutečně spotřebovaných parametrů provozního modelu.

Nejdřív proveď plný dvoudenní nativní test, poté plný roční běh s okolím.
Dokončený PŮVODNÍ full/annual energy-export-check bez severe a s ověřenými
příjemci stínění může sloužit jako reference prepare_ground_model s výslovným
baseline_only=true. Připraví sezonní zeminu jen pro základní stav; nevydávej
nepřipravené varianty za hotové. Po dokončení přípravy znovu exportuj a spusť
celý roční výpočet se sezonní zeminou. Dvoudenní test, přeznačený reuse ani
výsledek bez stínění nejsou roční reference. Ulož průběh, diagnostiku,
zdrojové rozpory, přesný replay a ověř UI. Úspěšný solver nepotvrzuje přesnost
rekonstrukce ani úplný PENB.


## Dokončení návrhového modelu, uzavřené prostory pod schody a rozpory U (0.8.59)

Před katalogem ověř get_source_data.model_state. preview/apply_construction_inputs
vyžadují stejný state na přiřazené skladbě i modelu; stejné pravidlo platí pro
surface_assignments a pro čtení již uloženého katalogu. Nikdy návrhovou skladbu
nepřeznač existing kvůli průchodu starým adaptérem. Doložený součet tlouštěk
vrstev se zachová i při neznámé hustotě/kapacitě; náhradní akumulace je odhad.

thermal_connection.air_opening je samostatné explicitní trasování vzduchového
průřezu s air_reference. upper_opening dál popisuje celý fyzický otvor.
sealed_lower_cell_ids označí uzavřené dolní prostory pod ramenem. Backend
vyžaduje, aby vzduch ležel uvnitř obou vybraných buněk i fyzického otvoru,
nevstupoval do uzavřených buněk a aby jejich projekce spolu pokryly celý
fyzický otvor. Nevybírá průřez automaticky a neřeší tím přesný šikmý podhled.
Uzavřený prostor má v analytickém rozhraní stále pevnou konstrukci, nikdy
AirBoundary. Nepřesné hrubé prizmatoidy, výškové rozpory a ACH zůstávají
výslovnými odhady/rozpory; nativní výpočet není potvrzení shody1:1.

Rozpor U celé konstrukce zachovej jako status=conflict se všemi zdroji.
Pro výslovný provozní scénář lze vybrat jednu PŮVODNÍ hodnotu přes katalog:
u_basis=estimated a u_w_m2k=vybraná hodnota. Fact.operational_resolution:
method=explicit-construction-u-scenario,construction_id,selected_u_w_m2k.
Backend kontroluje shodu modelovaného stavu, skutečnou spotřebu typu,
zvolenou hodnotu z původního rozporu a označení estimated. Rozpor se tím
nezmění na doloženou skutečnost. Ug a celkové U nejsou zaměnitelné.

Přenášej každé doložené pole do skutečného doménového vstupu. Historické
výsledky a agregované plochy uchovej jako srovnávací zadání PENB, nikoli
jako přepsání aktuální geometrie. documented_registered znamená zadání,
nikoli spotřebu nativním modelem. Neřeš nepřiřazené údaje hromadným vyloučením.
Před ročním během prohlédni všechny stránky, doplň i obrázkové tabulky,
obnov přiřazení po geometrii, prověř replay a skutečný nativní dvoudenní
předběžný běh. Potom run_energy_export_check(scope=full,period=annual);
výsledky jsou provozní Ideal Loads, nikoli vydaný PENB nebo účty za energii.


## Explicitní modelovaný stav: návrh není skutečnost (0.8.56)

Před přenosem údajů zkontroluj get_source_data.model_state/model_context.
Starší projekt bez kontextu nadále znamená existing; návrhové hodnoty se do něj
nesmějí aplikovat. Modeluje-li úkol výslovně návrh/novostavbu, ulož přes skutečné
record_source_data model_context={state:proposed,note,source_refs}; source_refs
mají asset_id,page,locator,method a musí doložit tento návrh. Hodnoty faktů dál
nesou state=proposed. Nikdy je nepřeznač existing kvůli průchodu validátorem.

Stejný princip platí obráceně: existing se nesmí tiše aplikovat do proposed.
Změna kontextu kontroluje i všechny dříve uchované cíle; vynechání faktů je
nemaže. Změněný zdroj kontextu blokuje nový přenos i schválení/výpočet. UI a
reprodukce uchovávají zvolený stav i jeho důvod. preview_source_data_application
stále vyžaduje správné jednotky, celobudovový rozsah společných Settings a
žádné dvojí započtení izolace. Oprava stavu neřeší zdrojové rozpory ani neuzavírá
neprohlédnuté stránky. Různé roky/stupně projektu nemíchej automaticky; význam
kódů podlah a souhrnné plochy se mohou mezi PENB a DPS změnit.

Při přenosovém testu s místností pod ramenem schodiště neotvírej celý půdorys
schodů do jedné dolní buňky. Prohlédni řez, skutečný podhled, šachtu a průchozí
vzduch. Současná single-pair návaznost odmítá otvor zasahující sousední uzavřený
prostor; její odmítnutí není důvod tuto místnost vymazat/sloučit nebo zvětšit
toleranci. Takový případ vyžaduje prostorové rozdělení a zdrojový přezkum.


## Návaznost dokumentových schodišť a rozpory tloušťky (0.8.55)

Před výpočtem použij `get_document_stair_connections`. Prohlédni KAŽDÉ schodiště
na obou skutečných listech, samostatně přečti jeho výškové kóty. Nikdy nekopíruj
mezipodestu poloviny výšky z jiného schodiště. Různé výšky zapiš do
flights.start_fraction/end_fraction a landings.fraction z konkrétních kót;
počet stupňů, tloušťka ramene a neokótované rozměry zůstávají odhady.

Použij `preview_document_stair_connections` → prohlédni změny a analytické
plochy → `apply_document_stair_connections`. Mění pouze stairs úplného receptu.
thermal_connection explicitně váže lower_cell_id,upper_cell_id na původní buňky
a mixing_ach s mixing_basis=estimated a zdůvodněním. Horní otvor musí být
uvnitř OBOU buněk; nesmí se rozšířit do sousední učebny. Nástroj přegeneruje
skutečné díly, podlahové výřezy a vzájemné analytické Floor/Ceiling AirBoundary.
Kontroluje shodnou plochu obou stran, příjemce, zachování objemů/uzavření,
původní topologii buněk, uživatelská sloučení a přesnou registraci okolí.
Pouhé thermal_ready=true ani zobrazení schodů není doklad analytické návaznosti.

EnergyPlus Construction:AirBoundary SimpleMixing dává jeden pár výměn mezi
dvojicí zón, s objemem menší zóny jako základem ACH. Není to výpočet komínového
efektu z tvaru schodiště ani měření. Zvolené ACH vždy uveď jako scénář a
doporuč citlivost; plocha otvoru se nepočítá jako pevná podlaha nebo zdvojená
konstrukce. Více schodišť mezi stejnými dvěma zónami vyžaduje společný model
proudění; aktuální jednotlivá rozhraní se nesmějí sčítat bez dalšího posouzení.
Reference: https://bigladdersoftware.com/epx/docs/26-1/input-output-reference/group-surface-construction-elements.html#constructionairboundary

Rozpor nominálního označení tloušťky a podrobných vrstev nemaž ani neopravuj
odstraněním vrstvy. Pokud jsou doložené všechny vrstvy s kapacitou i samostatné U,
lze přes preview/apply_construction_inputs výslovně vybrat thickness_resolution:
method=retain-source-difference-use-layer-sum,basis=operational_assumption,note.
Ekvivalent použije úplný součet vrstev; nominální údaj a rozdíl zůstanou viditelné.
To nepotvrzuje skutečnou stavební tloušťku ani význam nominálního označení.
Fakt zůstává status=conflict s operational_resolution:
method=retained-nominal-vs-layer-total,construction_id. Backend kontroluje
obě zachované hodnoty proti skutečné skladbě; bez tohoto řešení rozpor blokuje.

Historické vypočtené Uem/tepelné ztráty a souhrnné procento zasklení nejsou
nové materiálové ani geometrické vstupy. Uchovej jejich hodnoty a konkrétní
rozpor, s odůvodněným disposition=exclude pouze z aktivních vstupů, pokud model
používá skutečné jednotlivé konstrukce a otvory. Duplicitní číslo místnosti
nesmí přepsat jiný prostor; přeškrtnutý řádek sám nedokládá demolici.

Teploty nejdříve zkontroluj na správné stránce a ve správném stavu budovy.
`get_zone_thermal_conditions` → `set_zone_thermal_conditions` ukládá úplné
přiřazení teplot ke skutečným logickým zónám, které konzumují nativní schedules.
Rozporné teploty (např.18/20) uchovej ve zdrojovém faktu; vybraná pracovní
hodnota musí mít basis=estimated. Její operational_resolution může mít
method=explicit-zone-temperature-scenario,zone_ids,selected_temperature_c.
Backend ověří skutečné odhadované teploty těchto zón a shodu volby s jednou
z původních hodnot; neprohlásí tím původní rozpor za vyřešené měření.
Po změně geometrie obnov přiřazení konstrukcí a přezkum zdrojů; proveď
quality gate, reprodukci a skutečnou nativní roční zkoušku se stíněním, pokud
je požadovaná. Úspěch technické zkoušky není odborně přijatý PENB ani souhlas
s geometrií.


## Převod vysokého U neprůsvitných vrat (0.8.54)

Známé U celé výplně nesnižuj a vysoké U neopravuj změnou Door na Window nebo
GlassDoor. Převod s pevnými odpory0.17 může mít záporný odpor vlastní výplně.
`get_construction_inputs` vrací u_conversion a operational_u_conventions.
Pro skutečné vnější neprůsvitné dveře lze VÝSLOVNĚ vybrat na konkrétním typu
`u_conversion=energyplus-exterior-door-nominal` přes existující
preview_construction_inputs → kontrola operational_conversions → apply.
Ostatní typy a přiřazení přenes beze změny. Není to automatický výběr podle U.

Reference nativního EnergyPlus26.1 ComputeNominalUwithConvCoeffs používá
Rsi0.1197548 + Rse0.0299387 m²K/W pro vnější Door. Rvýplně=1/U−Rsi−Rse musí
být kladné a splnit limit zvoleného materiálu; nikdy neomezuj výsledný odpor.
U6.5 dává Rvýplně0.004152653846 m²K/W. Jde o provozní referenční ekvivalent,
nikoli ověřenou českou/ISO konvenci původního posudku nebo změřené přestupy.
Nativní hodinové přestupy zůstávají dynamické; nominální U není konstantní
hodinový tepelný tok při libovolném počasí. Neprohlašuj shodu s normovým PENB.

Neznámé vrstvy ani hmotnost nedoplňuj zděnou konstrukcí. Tento převod při
neznámé kapacitě používá výslovný Material:NoMass; doložená kapacita vrstev se
jinak zachovává. Akumulace a pohltivosti mají vlastní nejistoty. Reference
nesmí být použita pro vnitřní dveře nebo jiný druh konstrukce.

Po uložení spusť implementovaný `run_construction_conversion_check` s typem,
aktuální revizí a projektem. Vyčkej `get_job` status complete, result.passed,
ve skutečném nativním reportu Exterior Door ověř U-Factor with Film=zdrojovéU,
kladný odpor a zachované Door. Funkce používá stejný produkční materiálový
kompilátor a skutečné ID/rozměry výplní v izolovaných kontrolních buňkách.
Není to roční výpočet budovy a neodstraňuje jiné blokace podkladů/geometrie.
Přenes výsledek do posouzení a zadání, odstraň jen technickou blokaci, která
opravdu zmizela. Zachovej původní U, odhady rozměrů a neznámou konvenci zdroje.
`record_source_data` může evidovat odvozený/odhadovaný výběr u_conversion
jako unit=enum s cílem skutečného konstrukčního pole; poznámka není parametr.
Před předáním get_source_data, get_document_quality_gate, UI a replay.


## Různé konstrukce a skutečné přiřazení (0.8.52)

Pro heterogenní obálku použij `get_construction_inputs` → `preview_construction_inputs`
→ prohlédni plochy a rozpory → `apply_construction_inputs` s revizí a hashem.
`types` uchovává původní U a vrstvy od interiéru, `assignments` skutečné fyzické
ID. `surface_assignments` umožňuje odlišné skladby jednotlivých skutečných
analytických ploch stejného velkého dílu; ID převezmi z implementované geometrie,
neodvozuj je jako imaginární operaci. Přiřazení podle polohy je inferred,
i když je samotná skladba doložená. Neznámou hranici materiálů nepředstírej jako
zaměření. Geometry/source drift zneplatní přiřazení. Katalog bez skutečných
spotřebujících ploch není použitý údaj. `get_source_data` ověřuje čtení zpět.

Operativní EnergyPlus adaptér zachovává doložené U a celkovou plošnou kapacitu
vrstev v explicitním jednovrstvém ekvivalentu. Neprohlašuj jej za normový výpočet
vrstev, vlhkosti nebo účinné kapacity. Neznámé optické vlastnosti a akumulaci
uveď samostatně. Rozpor nominální tloušťky se součtem vrstev ani U mimo možnosti
adaptéru neřeš tichým omezením. Návrhové skladby nikdy nepřiřazuj stávajícímu
stavu. Údaje o systémech a provozu zapisuj `record_penb_inputs`; stav
`documented_registered` znamená převzetí do zadání, nikoli provedenou simulaci.


## Povinný přenos všech doložených údajů (0.8.50)

Před modelací a před předáním spusť `get_source_data`. Inventář zahrnuje všechny
stránky všech dodaných PDF a fotografie, nikoliv pouze listy použitých půdorysů.
Proveď triáž všech stránek: identita/stav, geometrie a řezy, materiály/skladby/U,
otvory, technické systémy, provoz a spotřeby. Doložený údaj není volitelný bonus.
PDF text neobsahuje obrázkové tabulky: visual_required vyžaduje `read_evidence`
a skutečné přečtení obrazu. Drobné tabulky zvětši; nečitelné buňky zaznamenej
jako missing/conflict, nikdy je nenahrazuj typickou hodnotou.

1. `record_source_data` ukládá jednotlivé facts podle vráceného record_schema:
   subject, property, status, value, unit, state(existing/proposed/unknown),
   source_refs(asset_id,page,locator,method,bbox), element_ids, targets a scope.
   Jednotlivé vlastnosti rozděl: známé U, vrstvy, tloušťka a akumulace mají
   vlastní stav. Chybějící vrstvy nejsou důvod zapomenout známé U.
2. Každý list posuď pouze po skutečném čtení. pages.extracted vyžaduje fact_ids
   ze stejného listu; no_model_data/excluded konkrétní zdůvodnění; deferred je
   neuzavřený krok. Nikdy neoznačuj celý dokument za přečtený po několika listech.
   Na konci znovu projdi všechny tabulky a kritické hodnoty proti inventáři facts;
   eviduj rozpory ve zdroji, nevyrovnávej je průměrem. Druhé čtení týmž agentem
   není nezávislá odborná přejímka. Není-li práce dokončená, řekni to výslovně.
3. Pro každý údaj určete skutečné cílové pole backendu (JSON pointer), nebo
   ponech documented_unapplied. Pouhé uložení do evidence není použití ve výpočtu.
   scope=whole_building je podmínkou změny společných Settings: jednu skladbu
   střechy nesmíš kopírovat na ostatní odlišné střechy. Návrhové hodnoty nesmí
   přepsat stávající stav. U celé skladby nezapočítej s izolací podruhé.
4. Podporované Settings zapisuj přes `preview_source_data_application` →
   prohlédni přesný diff → `apply_source_data` s aktuální revizí a preview_sha256.
   Ostatní doménové vstupy zapisuj jen jejich implementovanou MCP funkcí podle
   skutečného schématu; `targets` pak ukazují na konkrétní parametr, nikdy zpět
   do source_data. Chybí-li potřebné přiřazení konstrukcí, ponech konkrétní
   blokaci a implementuj/otestuj funkci; nevydávej uložení poznámky za použití.
5. `get_source_data` znovu porovná reálné hodnoty. Documented_unapplied, změněný
   zdroj, konflikt nebo neuzavřené stránky blokují schválení i výpočet a nelze
   je obejít accept_assumptions. Odhad/nezjištěná vrstva zůstává viditelná;
   explicitní vyloučení potřebuje skutečný důvod, nesmí maskovat opomenutí.
   UI ukazuje stejné per-field stavy a odkazy jako MCP, včetně detailu konstrukce.
   Ani nulové technické nálezy nedokazují bezchybnou interpretaci dokumentu.

