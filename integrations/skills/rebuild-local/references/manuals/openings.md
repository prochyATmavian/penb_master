# Technický postup: openings

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Přenosový test MŠ MAXÍK: křídlo není stavební otvor (0.8.58)

Při vektorovém čtení půdorysu počítej stavební otvory, nikoli počet oblouků
otočení křídel. Dva protilehlé oblouky mohou vymezovat jediný dvoukřídlý otvor.
Prohlédni detail, zachovej společnou obálku otvoru a oba zdroje pozorování.
Nesmršťuj křídla ani neuvolňuj toleranci překryvů kvůli průchodu auditem.
Pro opravu už uloženého dokumentového modelu použij existující
preview_document_opening_repair → apply_document_opening_repair s aktuální
revizí, receptem a skutečným preview_sha256. Náhled changes musí obsahovat
i otvory příček a jejich host_id/host_kind; stejné IDs přenesené do jiného
hostitele nesmějí zmizet z rozdílu. Zachovej buněčnou topologii,
teplotní scénáře a osazení. Znovu ověř get_document_openings a skutečné stažení
export_completed_building.replay_url. Vrácené URL není úspěšný export; musí
proběhnout HTTP stažení a offline replay podle README. Po změně geometrie
obnov posouzení, nezamlčuj stále nevyřešené zdrojové a prostorové blokace.

Test MAXÍK zůstává nedokončenou rekonstrukcí: rozpor U celého SV1 v PENB
PDF9/PDF24 (0,900/0,866), oddělená komora pod schody a neuzavřený přenos
PENB2020 versus DPS2022. Funkční dílčí testy/uzavřené fyzické stěny/replay
nejsou důkazem úplnosti ani povolením k energetickému výpočtu.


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

