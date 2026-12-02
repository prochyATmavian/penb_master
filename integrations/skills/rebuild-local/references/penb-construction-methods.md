# Konstrukce a výplně: výpočty a přenos do běžného příjmu PENB

Nejdříve načti `get_penb_extended_methods`; každá zde uvedená operace má
pevné schéma a volá se přes `calculate_penb_extended_method`.
Tyto nástroje nenahrazují výběr skutečného materiálu ani nezávislou přejímku
celé stavby a nepřidávají do hotových případů nové výchozí hodnoty.

U navazujících prizmatických místností s různou výškou nebo výškovou úrovní
kompilátor rozdělí skutečný společný styk a ponechá zbytek jako venkovní
stěnu; nevyplňuje mezeru zvýšením celého patra. Rozdělená výplň zachová
`original_opening_ids`, takže přiřazení materiálu původnímu otvoru pokryje
právě všechny jeho díly. Rozpor s přiřazením konkrétního dílu se musí vyřešit.
Toto rozšíření nedokládá podporu složených buněk se šikmou střechou.

1. Rozliš U celé konstrukce, Ug skla, Uf rámu, odpory bez povrchů a U se
   zeminou; do konstrukční knihovny přenášej U celé konstrukce se správně
   vymezenými povrchovými podmínkami, nikoli zemní ekvivalent nebo samotné Ug.
2. Pro fyzikální povrchové odpory použij `construction_surface_iso6946`:
   tabulku7 nebo explicitní emisivitu, teplotu a venkovní rychlost větru
   podle přílohyC; neodvozuj je ze vzhledu fotografie.
3. `construction_air_gap_iso6946` rozlišuje tabulku8, velkou vzduchovou
   vrstvu a malou dutinu přílohyD. Výstup `material` patří přímo do příslušné
   sekce stávajícího výpočtu skladby; hodnotu neodvozuj z vodivosti stojatého
   vzduchu a nepoužívej ji pro dutiny zasklení či rámů.
4. `construction_ventilated_assembly_iso6946` vyžaduje pořadí vrstev zevnitř
   ven a správné jednotky otvorů. Silné větrání vylučuje dutinu i vnější
   vrstvy a používá přestup pro klidný vzduch. Slabé větrání interpoluje
   neopravované R podle rovnice11, nikdy přímo U.
   Spádová vrstva vyžaduje doloženou polohu a rovnoměrnost větrání;
   lokální R se upraví před plošnou integrací. Korekce po odstranění vrstev
   musí mít samostatné posouzení a pro slabé větrání samostatný doložený
   výsledný přírůstek, pokud se uplatňují; původní korekce se nekopírují.
5. Homogenní a skutečné nehomogenní skladby, spád a přípustné korekce
   zpracovává existující `calculate_penb_construction`; použij skutečné
   společné sekce, návrhové vodivosti a explicitní posouzení každé korekce.
   České omezení poměru odporových mezí1,25 platí i pro větranou skladbu.
   Podrobnou kovovou vazbu nenahrazuj kombinovanou metodou; externě stanovené
   χ či doložené celé U mají vlastní zdroj a nesmějí být započtené podruhé.
   `thermal_bridge_linear_iso10211` odečítá od doloženého L2D všechny
   příspěvky U×délka průřezu; `thermal_bridge_point_iso10211` od L3D odečítá
   plošné U×A i délkové ψ×l. Zadej společnou vnitřní nebo vnější rozměrovou
   konvenci a doklad použitelnosti i validace původního numerického modelu.
   Záporný zbytek se neořezává. Tyto operace nepočítají 2D/3D teplotní pole.
   `construction_point_fastener_iso10211` převádí samostatně doložené χ
   izolované kotvy a její hustotu na skutečný objekt korekce ISO6946;
   vlož jej do `corrections` místo původní mechanické korekce, nikoli navíc.
   Výsledek s více neoddělenými body nebo původně započtenou kotvou nepoužij.
   Rozhraní zeminy má vlastní postup; těmito operacemi se nesmí nahradit.
   Pro úplný doložený soupis venkovních detailů použij
   `thermal_bridge_prepare_input`. Každý fyzický úsek/bod má jediné ID,
   vlastní délku/počet, skutečnou zónu a ID svých venkovních ploch.
   Dodrž společnou rozměrovou konvenci a doklad úplnosti soupisu.
   Vrácený vstup `bridges` nastaví `detailed_thermal_bridges` a výslovné
   `thermal_bridge_delta_u=0`: soupis nahrazuje plošnou přirážku, nepřičítá
   se k ní. Kompilátor ověří skutečné plochy, hranici a zónu. Záporné
   ψ/χ se zachovávají, celkový venkovní prostup však musí zůstat kladný.
   U přepočítaného numerického výsledku zadej `element_u_bindings`:
   každé odečítané U průřezu/plošného operandu musí patřit skutečné ploše
   detailu a souhlasit s její přiřazenou konstrukcí. Po změně skladby se
   zastaralé U/L/ψ/χ nepřenese jen přepsáním popisu použitelnosti.
   Přenesené L/χ ani zdrojový odkaz nedokládají nezávislou kontrolu modelu.
   Referenční budovy si počítají vlastní předepsanou přirážku; detail
   zeminy, jiné prostředí ani již započtená kotva do tohoto soupisu nepatří.
6. `opening_transmittance_iso10077` sčítá plošné příspěvky rámu/skla/panelu
   a délkové příspěvky jejich spár i příček zasklení. Součet přesných průmětů
   musí odpovídat celé ploše; zaokrouhlené komponenty se nenormalizují.
   Metoda platí pro okna a dveře pro pěší; pro průmyslová či garážová vrata
   dodej celý výrobkový součinitel podle příslušné metody.
   U a podíl rámu závisejí na rozměrech: nevydávej údaj pro referenční výrobek
   za výpočet skutečné jiné velikosti; případné přípustné použití referenčního
   Uw dolož zvlášť a zachovej skutečnou geometrii solárních zisků.
   Pro dvojitá okna použij `opening_double_window_iso10077`: skládá dvě
   celá Uw rovnicí4, odečítá přilehlé povrchové odpory a přidává odpor
   prostoru mezi okny. Vyžaduje doložený společný průmět a samostatnou
   optiku celé sestavy; dílčí g se nesmějí prostě násobit.
   `opening_coupled_glazing_iso10077` počítá pouze Ug dvojice skel rovnicí5;
   `opening_coupled_window_iso10077` následně počítá celé zdvojené okno
   s Uf celého sdruženého rámu a ψ celého styku. Uf jednoho křídla ani
   samotné vypočtené Ug se nesmí vydávat za Uw celé sestavy.
   Při obvodové spáře přes3mm dolož omezení nadměrného větrání, jinak
   metoda sestavení není přípustná.
   `opening_surface_films_iso10077` používá tabulkuD.1 pro emisivitu≥0,8;
   od60° k vodorovné včetně používá Rsi0,13, pod60° Rsi0,10, Rse0,04.
   Pro odlišné podmínky dodej skutečné povrchové odpory z podkladů.
   `opening_air_space_iso10077` je omezená tabulkaE.1: přesné uvedené
   tloušťky, svislá nevětraná mezera, vzduch a dané povrchové podmínky;
   neinterpoluje, neextrapoluje ani nedosazuje jiný plyn. Pro jiné mezery
   použij doložené Rs odpovídající skutečné geometrii a povrchům.
   `opening_calculation_record_iso10077` přepočítá skutečnou variantu
   a sestaví záznam podle kapitoly7: organizace, datum, identifikace výrobku,
   pohled zevnitř, průřezy každého rámu/výplně a zdroje použitých operandů.
   Detaily závisejí na materiálu rámu; nepřítomnost výztuhy, dutiny nebo
   okenice se dokládá výslovně, nikoli vymyšleným výchozím parametrem.
   `product_report_u` má podle §7.2.3 dvě platné číslice; do hlavního
   výpočtu vždy patří nezaokrouhlené U z `implementation_fields`.
   Úplnost struktury záznamu není nezávislou kontrolou obsahu výkresů.
7. Pro g uveď, zda jde o kolmý dopad, nebo již korigovanou hodnotu, a dolož
   případný úhlový činitel. Neznámá optika není nula. Přenos přes
   `construction_prepare_input` odmítne prosklené okno či dveře bez všech
   optických vstupů a u prosklených dveří zachová skutečnou identitu skla
   prostřednictvím `glazing_optics`, kterou hlavní kompilátor spotřebovává.
8. Pro celé okno zadej skutečný sklon a podmínky deklarovaného U;
   orientační přírůstky poznámky2 §5.2.7 ČSN730540-2:2025 jsou jen výslovná
   volba pro svisle deklarované dvojsklo/trojsklo, nikoli odvození typu skla
   nebo náhrada doloženého U pro skutečný sklon. Rozdílné sklony vyžadují
   samostatné typy konstrukcí.
9. `opening_shutter_declared_resistance` používá doložené přídavné R
   zavřené okenice. Její časový průměr U se nesmí vložit místo skutečného
   hodinového řízení; odpor či třídu průvzdušnosti nástroj neodhaduje.
   ISO10077-1 §6.4.2.2 a C.1 odkazuje pro ΔR a průvzdušnost na výrobkové
   metody EN13125, EN13659 nebo EN13561 podle výrobku; samotný materiál
   okenice není dostatečným podkladem pro ΔR.
   Pro skutečný hodinový výpočet předej `thermal_shutter` konstrukci
   okna nebo `construction_prepare_input`: doložené ΔR, nezávislý poměr
   zavřených/otevřených solárních zisků a8760 výslovných stavů `closed_hours`
   na stejném kalendáři bezDST. Posledních744hodin se opakuje pro předehřev.
   Při jiném řízení použij jiné ID konstrukce a skutečné přiřazení otvorů.
   Solver mění odpor okna v jednotlivých hodinách a optiku mění odděleně;
   samotné ΔR neurčuje g. Původní sluneční rovina zůstane zachovaná pro
   nezávislou referenční clonu; skutečná okenice se do ní nekopíruje.
   Jde o tepelně-solární větev; potřebné odvození denního světla a jeho
   souběh s řízením osvětlení mají vlastní metodu a zdrojové podklady.
10. `construction_prepare_input` připraví skutečný objekt Construction,
    zdrojový záznam a vstup běžného `record_penb_inputs`. Dodej také samostatně
    doloženou tepelnou kapacitu a absorptanci. Při změně existující skupiny
    předej její aktuální úplný `existing_input_entry`; nástroj zachová ostatní
    konstrukce, jejich reference, poznámky a zdroje. Celou skupinu nikdy
    nenahrazuj seznamem obsahujícím jen právě změněnou stěnu.
    Pro dvojitá a zdvojená okna použij zdroj `ISO10077-window-system` s
    odpovídajícím typovaným výpočtem; do běžného příjmu se přenese celé Uw
    i skutečná optika, nikoli pouze výsledek pomocného výpočtu Ug.
    Pro právě vypočtenou výplň lze přidat `opening_record_metadata`;
    záznam zůstane pod jejím ID v `value.opening_calculation_records`.
    Doložené výrobkové Uw nepotřebuje nově odvozený výrobkový výpočet:
    zachovej jeho původní použitelný protokol a skutečné podmínky použití.

11. Pro numerický detail se třemi nebo více teplotními prostředími použij
    `thermal_bridge_boundary_couplings`. Zachovej původní toky a teploty
    jednotlivých numerických běhů, jejich jednotku, délku u 2D a doloženou
    přesnost. Pro kontrolu dodej i další numerický stav, který nebyl použit
    při odvození. Sepiš součinitele stejných cest již zahrnutých v základním
    prostupu. Pro vnitřní provozní okraj dodej teplotu vzduchu i střední
    radiační teplotu. Výsledek rozlišuje celkové a přírůstkové vazby a toky.
    Ulož ho jako výpočtový podklad k detailu. Zapojení do hlavního projektu
    a nezávislé ověření numerického pole mají vlastní přejímku.

Ulož `source_request` i výsledek s otisky mezi podklady a odkazuj na původní
výkres nebo výrobkový dokument; samotná vypočtená hodnota bez vstupů není
reprodukovatelný podklad. Po zápisu spusť běžné workflow a náhled pipeline;
nesmí se obejít porovnání zdrojového U, přiřazení skutečných ploch nebo
přejímka skutečně použitých metod. Souřadnice, velikosti otvorů a jejich
přiřazení ověř proti modelu, nikoli pouze proti názvu typu.

Ověřené rovnice z dodané ČSNENISO6946 a22 kontrolních hodnot nezávislé
laboratoře ENSATEC ověřují příslušné komponenty a přenos; rovnice4/5,
povrchové odporyD.1, rozsahE.1 a rozklad výsledků ISO10211 mají samostatnou
kontrolu proti plnému licencovanému textu. Tím není potvrzena numerická
validace převzatého 2D/3D modelu ani kompletní PENB. Plná přejímka konstrukční
oblasti zůstává otevřená, dokud se neuzavřou její konkrétní normové varianty;
úspěšný pomocný výpočet ani totožné zaokrouhlení není její náhradou.
