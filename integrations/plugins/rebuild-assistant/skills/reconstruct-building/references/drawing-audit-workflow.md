# Oprava dispozice a přejímka přepisu výkresů

Tento postup je povinný při vytvoření i opravě dokumentového modelu. Uzavřenost
energetické buňky není důkaz úplnosti výkresu. Používej skutečně objevené funkce
z get_rebuild_operations; nepřepisuj databázi ani uložené sítě mimo aplikaci.

0. get_document_building_schema.quality_contract → get_rebuild_operations:
   všechny required_operations musejí být skutečně dostupné. Starý seznam
   připojeného MCP není výjimka z povinné kontroly; použij aktuální instalovaný
   bridge nebo obnov připojení. Ověřené kroky zaznamenej, nedostupný krok
   nikdy nepovažuj za úspěšný.
1. get_project → read_evidence pro celé relevantní listy a jejich detaily.
   Rozliš stávající/návrhový stav, jednotlivá patra, číslování místností,
   vstupy, vratnici/přístavby, úrovně schodišť a skutečné mezery ve stropě.
   Když nadpis nesouhlasí s obsahem, zapiš konflikt i důvod pracovního přiřazení.
2. get_document_building_schema poskytuje aktuální kontrakt. Sheet.story
   spojí každý list se skutečným podlažím. blocks a partitions musejí používat
   správné trasování. Reference jiného souboru/strany musí mít inferred/assumed;
   nikdy nepřepiš číslo reference a nevydávej stejnou dispozici za dvě přečtená patra.
3. Sestav úplný recept: skutečné obrysy včetně předsazených částí, příčky
   ukončené ve správných místnostech, dveře ve správných hostitelích a
   vnější dveře/vrata. Nepokračuj příčkami přes spojitou chodbu jen kvůli síti.
   Půdorysné popisky ulož do room_labels; nejsou samy potvrzením tepelného režimu.
   Při změně výšky patra zkontroluj i souvislé prosklení: otvor přes více
   výškových bloků rozděl na příslušné Z části s jedním source_opening_id.
   opening_inventory mapuje původní ID na úplnou plochu otvoru v m²;
   kompilátor odmítne chybějící fragment nebo změnu součtu. Není to měření
   z fotografie. Změnu na dveře nebo vynechání musí doložit konkrétní zdroj.
4. stairs podporuje více navazujících flights a landings: id, name,
   lower_block_id/upper_block_id, directed trace, width_m, risers,
   start_fraction/end_fraction, podesta trace/fraction, upper_opening trace,
   reference, level_reference a dimension_note. Hodnoty konkrétního domu zde
   nejsou výchozí parametry. Čti výškové značky; počet pater není výška patra.
   Kompilátor kontroluje návaznost a pokrytí, vyřízne fyzickou horní desku
   a barevnou podlahu a zachová source reference. Neověřené proudění a otvor
   dál blokují energetické schválení; jejich chyby neobcházej.
5. Otevřený vysoký prostor nesmí mít falešný strop/podlahu mezi částmi.
   floor_present=false označuje doložený horní vzduchový objem, nikoli obytné patro.
   Po zónování jej podle podkladů spoj s dolní částí pomocí merge_thermal_zones
   s preserve_level_parts=true. Zkontroluj skutečné výškové části a plochu
   sjednoceného půdorysu; příčky a různé úrovně se nesmějí ztratit.
   Prohlédni také zastřešení přízemních přístavků a rozdílných obrysů pater.
   roof_kind=none smí bez nálezu zůstat jen pod navazujícím horním blokem.
   get_document_model_audit.roof_coverage a uncovered_top_area_m2 odhalují
   nepokryté horní povrchy (uncovered_block_top). Uzavřenost jednotlivých dílů
   je nezachytí. Kryt oprav podle zdroje, jeho nezjištěný tvar/výšku označ jako
   odhad; nepřidávej automatický strop do floor_present=false vzduchového objemu.
6. floor_reviews eviduje každý story/sheet_id samostatně: note, coverage,
   missing. Částečný přepis musí konkrétně uvést co zbývá. preview_document_building
   → prohlédnout model/otvory/ramena/části bez podlahy → apply_document_building
   se stejným receptem a aktuální revizí. get_document_model_audit musí ukázat
   vstupy, schodiště a přezkum všech pater, nebo konkrétní nevyřešený nález.
7. preview_thermal_zoning → kontrola pokrytí pater, návaznosti chodby,
   přiřazení dveří, popisků a unresolved_openings → apply_thermal_zoning.
   Nezvyšuj minimální plochu jen pro odstranění skutečných malých místností.
   Neuzavírej nezjištěný průchod automaticky jako změřenou stěnu.
8. Po změně obrysů vždy obnov ČÚZK: preview_map_alignment → apply_map_alignment
   s prohlédnutými shodnými fyzickými rohy, jednotným měřítkem a zdrojem výšky.
   Nepřiřazuj roh předsunuté přístavby k rohu hlavního obdélníku. Zkontroluj
   všechna rezidua, ortofoto a průniky. own_feature_residuals a
   same_target_feature rozlišují nemodelovaná křídla stejného objektu;
   automaticky je nemaž a nezvětšuj rezervu jen pro potlačení chyby registrace.
9. record_reconstruction_review, get_source_coverage/record_source_coverage,
   posouzení okolí a chybějících fasád podle společných postupů. Neznámé tvary,
   kóty, otvory a provozní režimy zůstávají konkrétní estimated/missing/conflict.
10. get_document_plan_comparison(project_id,sheet_id) pro každý půdorys:
    prohlédni SVG originálu a přepisu ve stejné kalibraci, včetně odskoků,
    každé příčky a dveří. shared_contacts a uncovered_length_m odhalí společné
    hrany hmot bez fyzické konstrukce; analytický polygon stěnu nevytváří.
    Doložené kontaktní stěny zapiš přes partitions; otevřený prostor automaticky
    nezazdívej. Dveře v kontaktní příčce musí při zónování dostat oba sousedy
    i přes hranici zdrojových bloků. Překryv není automatická detekce úplnosti
    PDF a není zaměření. Vnitřní prosklení/výšky bez podkladu zůstávají missing.
11. get_document_quality_gate: vyžaduj physical.passed a při chybě oprav
    fyzickou sestavu nebo konkrétní chybějící informaci. Hlavní validace nově
    blokuje chybějící stěny/kryty/podlahy, falešnou desku v air volume a chybějící
    otvory/ramena/podesty i tehdy, když jsou analytické hranoly uzavřené.
    can_claim_verified_reconstruction=false znamená povinně přiznat zbývající
    zdrojové mezery, odhady a rozpory; testy a replay nedokazují správný přepis.
    Plochy legendy porovnej se stejným typem plochy, ne s jinými líci.
12. Zkontroluj skutečné UI: obě patra, tepelné zóny bez stropu, vstup a ramena,
    okolí. get_document_model_audit a get_reconstruction_report se nesmějí
    vydávat za geodetickou nebo energetickou přejímku. export_completed_building
    musí obsahovat zdroje, recept, kód schodišť a nezávislý replay. Ověř reprodukci.

Změna geometrie/listů zneplatňuje předchozí posouzení. Zachovej originály,
historii a ostatní projekty. Neschvaluj model ani nespouštěj výpočet bez zadání.


## Oprava otvorů a analytických světlíků (0.8.53)

Před přiřazením typu otvoru porovnej konkrétní místnost, značku v půdorysu,
orientaci fasády (sever projektu + venkovní normála stěny), fotografie a
položku U. Název dosavadního prvku není důkaz jeho identity. Sousední dveře
oddělené pilířem nejsou jedna široká vrata. Zachovej doložený pilíř i dvě
samostatné výplně; neznámou výšku označ jako odhad. Rozměry návrhových vrat
nepřenášej jako zaměřené rozměry stávajícího stavu.

Pro opravu pouze otvorů použij `get_document_openings` → úplný aktuální recept
se změnami pouze blocks.openings/rooflights → `preview_document_opening_repair`
→ prohlídka změn a reportu → `apply_document_opening_repair` se shodným hashem
náhledu a revizí. Tato implementovaná funkce přepočítá stavební model, přenos
výplní do zón, původní sloučení a stejné mapové kontrolní body. Odmítne změnu
obrysů, schodů, příček, měřítka nebo topologie původních buněk. Nepřepisuj JSON
projektu, SQL ani sítě. Neopakuj obecný rebuild s ručním opomenutím sloučení.

Světlík musí mít skutečné analytické Window v rovině venkovní střechy,
jednoznačný existující hostitel a zachovanou celkovou promítnutou plochu přes
všechny díly a zóny. Hrubá střecha zůstává uzavřená; solver odečítá otvory
právě jednou. Fyzický kryt ve 3D není analytická výplň. Překryv světlíků,
chybějící hostitel a únik plochy jsou chyby, které blokují kontrolu. Plochý
promítnutý ekvivalent neprokazuje oblý profil, rám, SHGC ani plochu zakřiveného
krytu. Množství návrhového zasklení nikdy nevynucuj jako plochu existujícího
půdorysného otvoru. U známého U a neznámé optiky zachovej oba různé stavy.

Po opravě obnov přes preview/apply_construction_inputs konkrétní přiřazení
k aktuální geometrii. Dokazuj skutečnou spotřebu typu každým analytickým
source_opening_id, nikoli pouhou přítomností katalogu. Kovová vrata jsou Door,
nikoli GlassDoor/Window. Vysoké doložené U nesnižuj na limit adaptéru; vyžaduje
podporovaný fyzikální převod nebo zůstává explicitním blokátorem výpočtu.
Obnov posouzení podkladů, PENB vazby a source_data podle čtení zpět, zachovej
nesouvisející údaje. Nakonec get_document_openings, get_source_data,
get_document_quality_gate, 1:1 podklad a skutečná kontrola UI; replay ověřuje
opakovatelnost, nikoli pravdivost odhadu nebo souhlas uživatele. Roční simulaci
nevydávej za provedenou po samotné kontrole geometrie.


Reprodukční balíček0.8.53 obsahuje analytical-openings.json a opening_pipeline v manifestu; offline replay kontroluje stejné střešní hostitele, plochy, ID výplní a skutečná přiřazení konstrukcí vedle fyzické geometrie. Chyba nebo odhad zůstává chybou/odhadem i při shodném replay.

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

Výsledky analytického kompilátoru mají omezenou paměťovou cache podle skutečného obsahu buněk, otvorů, receptu a návazností, nikoli podle revize nebo příznaku ready. Vrací oddělené kopie. Změna otvoru, buňky nebo schodiště vynutí nový výpočet. MCP spojení pro místní synchronní kontroly používá90s, oprava schodišť120s; vlastní roční simulace nadále běží jako asynchronní job, ne v tomto požadavku.

Oprava schodišť smí aktualizovat také související text warnings, aby neudržovala vyvrácené staré kóty. Ostatní geometrii receptu nemění. Kontrola uzavření používá stejný6desetinný metrický zápis a sjednocení kolineárních hran jako skutečný EnergyPlus export; audit uvádí maximální zaokrouhlení0,5µm na osu. Nesmí rozšířit toleranci, vynechat plochu nebo zaměnit nezměřený detail za ověřený.

Nativní předběžný běh je povinný před ročním během, pokud se mění exportní
geometrie. Obecná konvexní triangulace střechy může rozříznout běžný světlík
na fragment s hranou pod10mm; EnergyPlus jej odmítá jako degenerate surface.
Standardní analytický kompilátor proto vyčlení konvexní hrubé hostitele okolo
původních otvorů s20mm okrajem a rozděluje zbytek střechy. Zachovává původní
půdorys i každou kladnou plochu světlíku, hrubou/čistou plochu střechy a U.
Nikdy nevynechá malý průnik, nezmenší okno nebo nesníží U kvůli chybě solveru.
Skutečné rozdělení mezi dvěma tepelnými zónami zůstává zachované; složitý
nepodporovaný detail se odmítne, neoznačí za ověřený. Osiřelá přiřazení
analytických ploch po změně kompilátoru blokují výpočet. Znovu načti
get_document_openings, obnov skutečné opening_ids v zadání a protokolech přes
record_penb_inputs/record_source_data; starý počet pomocných dílů není zdrojový
počet světlíků. Doložené parametry, fyzické díly a původní podklady se zachovají.

Reprodukci ověř skutečným spuštěním skriptu z nově exportovaného, hashově
ověřeného balíčku, včetně schodišť a analytických otvorů. Souřadnice porovnávej
ve stejném JSON formátu jako manifest (tuple i list se serializují na array);
nesmí se vypnout kontrola ploch, vlastnictví ani konstrukcí. Balíček musí
obsahovat i importované skripty a knihovny mapového modulu, a to také u projektu
bez mapového výřezu. Samotná dostupnost těchto závislostí nespouští síťové volání.
Pokud se změní pouze balení/reprodukční kód, obnov preview/prepare_energy_export.
Dokončený roční výsledek lze převzít pouze přes reuse_energy_export_result,
které ověří skutečný nativní fyzikální vstup, EPW i solver a zachová původní
simulovanou revizi. Převzetí nikdy neoznačuj za nový běh; neshoda vyžaduje nový
úplný výpočet. Původní nativní protokol, varování i odhady zůstávají zachované.
