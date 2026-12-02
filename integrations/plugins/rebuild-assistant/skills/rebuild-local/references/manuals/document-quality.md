# Technický postup: document-quality

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Povinná přejímka fyzické sestavy (0.8.49)

Nejdříve přečti get_document_building_schema.quality_contract a ověř přes
get_rebuild_operations, že jsou připojené všechny required_operations.
Starý seznam nástrojů nesmí způsobit přeskočení kontroly: použij aktuální
nainstalovaný MCP bridge (workspace scripts/rebuild_operation.py a .venv),
nebo obnov připojení. Chybějící/neprovedená kontrola nikdy není úspěšná.
Otevřené styky zapisuj do open_interfaces s konkrétní dvojicí bloků, čistou
trace úsečkou, elevation/height a zdrojem; neznámá hranice není automaticky
volný průchod ani zeď. Nezaměňuj vnitřní sklo s otevřeným vzduchovým stykem.

get_document_quality_gate je povinný po sestavení, po zónování a při předání.
physical.passed kontroluje skutečné uložené trojúhelníky, celou výšku stěn,
podlahy/vzduchové objemy, kryty a přítomnost otvorů/ramen/podest z receptu.
Chyby blokují hlavní validate, schválení i výpočet; pracovní draft a export
nejistot lze zachovat. Kontrola není omezená na jednu středovou výšku ani
na uzavřenost syntetických hranolů. can_claim_verified_reconstruction=false
musí být v závěru vysvětleno konkrétními zdrojovými mezerami/odhady/rozpory.

Počet testů, uzavřenost jednotlivých dílů a shodný replay nesmějí sloužit
jako důkaz věrného přepisu půdorysu. Prohlédni překryv každého použitého
patra, přezkoumej vstupy, stěny, odskoky, schody a tabulky místností.
Rozliš čistou plochu mezi líci od analytického obrysu; neslaďuj je deformací
místnosti bez geometrického podkladu. Při známém rozporu netvrď shodu 1:1.


## Překryv půdorysu a skutečné stěny na styku bloků (0.8.48)

get_document_plan_comparison(project_id,sheet_id) vrací překryv originálního
listu s modelem v jednotné kalibraci, SVG a per-zone uncovered_length_m.
get_document_model_audit.shared_contacts odhaluje odstraněné kontakty hmot
bez fyzické příčky. Uzavřená analytická zóna ani společná hrana nenahrazují
stěnu. Před předáním prohlédni překryv každého patra a porovnej konkrétní
stěny, dveře a odskoky. Je to půdorysná kontrola přepisu, nikoli automatická
identifikace všech čar PDF nebo zaměření. Pro doložené stěny na styku bloků
použij partitions se zdrojem; nesmíš automaticky zazdít doložený otevřený
prostor. Dokumentové dveře/okna příčky se při zónování přiřazují i dvojici
místností z různých hmotových bloků na stejném patře. Po opravě znovu proveď
preview/apply zón, doložená sloučení a kontrolu unresolved_openings.


## Kryt přístavků a rozdílných obrysů podlaží (0.8.47)

get_document_model_audit vrací roof_coverage a uncovered_top_area_m2.
Nález uncovered_block_top znamená skutečný horní povrch bez krytu a bez
navazujícího horního bloku; uzavřené sítě jednotlivých stěn jej nenahrazují.
Oprav jej přes preview_document_building/apply_document_building pouze podle
podkladů, nezjištěný tvar/výšku ponech jako odhad nebo chybějící údaj. Ověř
nulovou nepokrytou plochu i skutečný pohled se zapnutou střechou. Horní
vzduchový blok floor_present=false nesmí dostat falešnou mezilehlou desku.


## Přejímka dispozice z výkresů (0.8.44)

get_document_model_audit rozlišuje úplnost zdrojového přepisu od geometrické uzavřenosti. Dokumentový recept podporuje Sheet.story, room_labels, floor_reviews, více ramen schodiště s podestami a horními výřezy; floor_present=false je doložený horní vzduchový objem bez fyzické podlahy. Vždy ověř konkrétní vchody, správné hostitele dveří, spojitost chodby a každý půdorys zvlášť. Různé zdrojové stránky nesmějí být vydávány za stejné traced souřadnice. Po opravě proveď preview/apply dokumentového receptu, preview/apply zónování, případně doložené sloučení výškových částí a čerstvé mapové zarovnání. Okolí identifikuje own_feature_residuals stejné stavby; vynechané přístavby nemaž jako údajné cizí objekty. Výšky, počet stupňů, otvor a proudění bez důkazů ponech jako odhad/neověřené. Podrobný postup je v rekonstrukční dovednosti: references/drawing-audit-workflow.md.


## Povinná přejímka před předáním (0.8.49)

get_document_building_schema.quality_contract a get_rebuild_operations musejí
potvrdit dostupné povinné funkce. Staré připojení není důvod kontrolu přeskočit;
použij aktuální nainstalovaný MCP bridge nebo obnov připojení. Vždy zavolej
get_document_quality_gate po sestavení/zónování a při předání. Fyzické chyby
uložených sítí blokují hlavní validaci, schválení a výpočet. Počet úspěšných
testů, uzavřenost hranolů a shodný replay nejsou důkazem věrného přepisu PDF.
can_claim_verified_reconstruction=false vyžaduje v závěru konkrétně uvést,
co zůstává nejisté/chybějící/rozporné. Netvrď pak úplnou shodu 1:1.


## Přepis pater, vstupy a schodiště (0.8.44)

Při každé dokumentové rekonstrukci nebo opravě je povinný [přezkum dispozice](../../../reconstruct-building/references/drawing-audit-workflow.md). Použij samostatné listy pater, skutečné vnější vstupy, room_labels, stairs s rameny/podestami a floor_reviews. Po změně znovu vytvoř tepelné zóny a registraci okolí, zkontroluj get_document_model_audit a nemodelované části stejného ČÚZK objektu. Uzavřenost buněk nepotvrzuje úplnost půdorysu.


## Dokumentace bez scanu

Pro modelaci **jen z veřejných dat** nebo doplňování podle nalezených fotografií
nejprve použij [references/public-sources-workflow.md](../../../reconstruct-building/references/public-sources-workflow.md).
Obsahuje zdrojovou hierarchii, obecné metrické a výškové nástroje a povinnou
kontrolu pokrytí všech fasád. Chybějící pohled není důkaz nulového počtu oken.

Použij [references/drawing-workflow.md](../../../reconstruct-building/references/drawing-workflow.md), schema z `get_document_building_schema` a syntetický příklad [references/drawing-example.json](../../../reconstruct-building/references/drawing-example.json). Příklad je výhradně formát; jeho rozměry, adresu ani hodnoty nesmíš převzít do nové budovy.

1. Rozliš identitu, datum, stávající stav, návrhový stav a případné změny od data podkladů. Rok výstavby není rok výkresu. PENB může hodnotit rekonstrukci před realizací; navržené zateplení, nástavbu, FVE nebo nová okna nepřebírej do baseline. Projev zájmu o staré budovy bez opatření je výběrové kritérium, nikoli důkaz, že ho libovolný objekt splňuje.
2. Najdi doloženou metrickou kotvu (kóta, ověřená délka, skutečně známý rozměr). Zkontroluj měřítko ve druhém směru a registraci listů. Pro každý list uchovej rozměr **celé** použité rastrové strany, body kotvy a počátek normalizované do 0–1. Výřez nejdřív převeď zpět do souřadnic celé strany. Měřítko „1:100“ bez ověření rozměru listu není samo kalibrace zmenšeného obrázku. Plochy v PENB mohou pokrývat jiný rozsah nebo vnější/vnitřní líc; pro kalibraci je použij jen s jednoznačným přiřazením a označenou metodou/nejistotou.
3. Trasuj vnější obrysy doložených částí/podlaží. Zadej Z úrovně, výšky, střechu, příčky a otvory, které lze podložit. Neznámou výšku lze použít jako výslovný pracovní odhad a zapsat hodnotu a důvod do review; počet pater, dispozici skrytých částí a přesné schodiště nevydávej za zaměření. Jiný tvar podlaží neobdélníkuj jen kvůli generátoru. Souřadnice jsou místní metry XYZ, svislá osa Z; obrys po převodu obrazového Y musí být CCW.
4. Střecha je explicitní: flat / gable / none podle implementovaného schématu. Neznámý nebo nepodporovaný tvar neoznačuj za plochý; ponech none a chybějící část. Sedlový tvar musí mít kladné roof_rise_m a konkrétní ridge_axis, metrický odhad označ. Světlíky jsou podporované jen na ploché střeše a jejich případné hranolové zjednodušení musí být popsané. Materiál ani U nelze zjistit jen z barvy fotografie.
5. Sestav **jeden celý recept** a zavolej `preview_document_building(project_id,expected_revision,recipe)`. Zkontroluj obrysy/plochy proti výkresům, úrovně, kontakty, skutečné výřezy otvorů a seznam upozornění. Při přeházených patrech nebo rozporu čísel místností zapiš konflikt; nerozhodni potichu. Kompilátor není interpret PDF. Po opravě konkrétní chyby použij `apply_document_building` se stejným posouzeným receptem a čerstvou revizí. Konflikt revize řeš novým načtením, nikoli slepým přepsáním.
6. Pokud měřítková kotva chybí, dokonči příjem a přehled nejasností a vyžádej jeden konkrétní kontrolní rozměr. Nevytvářej libovolně škálovanou budovu označenou v metrech. Fotky samy neposkytují přesnou geometrii interiéru. Tento případ je skutečná blokace metrického modelu; chybějící skladby či řez samy nejsou důvod zastavit nezávislou geometrickou práci.

