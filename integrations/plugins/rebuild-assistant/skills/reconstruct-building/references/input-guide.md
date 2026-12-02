# Dokumenty a fotografie bez IFC/RoomPlan

Přiložte dostupné půdorysy v PDF nebo obrázku; řez, PENB a fotografie jsou užitečné doplnění. Není potřeba předem vytvořený scan. Pro metrický model je potřeba alespoň jedna jednoznačně doložená délka, známé měřítko s ověřeným rozměrem listu nebo jiná evidovaná metrická kotva. Chybějící části se označí jako odhad/neznámé, nemusíte doplňovat všechna data předem.

Zadání: „Z těchto půdorysů, PENB a fotografií vytvoř v RE:BUILD model další budovy. Použij stávající stav, označ odhady a chybějící údaje a připrav IFC i reprodukční balíček.“

Bez délkové kotvy lze uložit přílohy a přehled nejasností; plugin si vyžádá konkrétní rozměr, nevymyslí metry podle dojmu z fotografie. Dokumentace může být zastaralá. Datum výstavby, datum výkresu, datum fotky a ověřený současný stav jsou různé údaje.

# Vstupy pro první průchod

Fotografie nemusíte mít předem. Při každé modelaci agent zkontroluje jejich
pokrytí a chybějící pohledy na fasády sám zkusí dohledat na internetu. Ověří,
že snímek odpovídá poloze a vzhledu správné budovy, a uloží zdroj i zbývající
mezery. Stačí jednoznačně určit budovu; při nejasné identitě se konkrétně
doptá. Veřejné snímky všech stran nemusí existovat. Vlastní aktuální fotografie
proto pomohou, zejména u interiéru, zakrytých částí a nedávných změn.

Pro implementovanou RoomPlan cestu připravte jeden nativní JSON CapturedStructure se všemi patry, `story`, podlahami, stěnami a vazbami otvorů. Zachovejte originál; GLB přiložte pouze jako kontrolní náhled. Více nezávislých exportů není automaticky společný souřadnicový systém.

Fotografie mají ukazovat čelo, zahradní stranu a přístupné boky, každou celou fasádu i detaily oken, střechu/hřeben/okapy, okolní objekty vrhající stín a kontakt se zeminou. U svahu zachyťte návaznost podlah/vstupu/terasy na terén. U dvojdomu zachyťte hranici souseda. Přiložte vnitřní fotografie schodiště a podkrovního stropu. HEIC je podporovaný; ponechte originály. Pokud je to možné, přidejte přehled, ke které straně patří každý snímek. Není nutné ovládat web.

Jedním textem nebo podle příkladu `building-facts.json` doplňte již známé údaje: přibližně společný obrys pater, tvar schodiště, společnou stěnu dvojdomu a polohu. Každý údaj může zůstat neznámý. Žádný údaj o tomto vzorovém domě se nesmí kopírovat do dalšího projektu.

Pro přesnější model doplňte 2–3 fyzicky identické kontrolní body mezi scany, ověřené podlahové úrovně a vzdálenosti mezi nimi, skutečnou tloušťku/navazující líce stropů, alespoň jeden spolehlivý rozměr každé fotografované fasády nebo výplně, případně zaměřený terén. Fotografie z více stran mohou omezit nejasnosti hřebene; bez kalibrace nenahrazují zaměření.

Řez budovou, skladby konstrukcí a půdorysy nejsou standardně dostupné ani povinné. Pokud je máte, poslouží ke kontrole jako bonus. Pro EnergyPlus se běžně zadávají ručně U stěn/střechy/podlahy, Uw oken, Ud dveří, solární faktor g a současná izolace (mm a λ); neznámé hodnoty mohou zůstat označenými pracovními odhady. Při známém U celé skladby se izolace nezadává podruhé. Dále nastavte provozní teploty, větrání, režim půdy/souseda a kontakt se zeminou. Chybějící dokumentace sama návrh neblokuje. Před otázkou na schodiště zkontroluje agent skutečné detekce; podrobný mesh může mít více informací než RoomPlan obalové kvádry.

Příklad uživatelského zadání: „Tady je společný RoomPlan JSON a fotografie domu. Vytvoř model podle podkladů, rozděl místnosti, zachovej šikminy a ukaž mi jen konkrétní nejasnosti. Patra mají stejný obrys, schodiště je přímé, jde o dvojdům. Energetický výpočet zatím nespouštěj.“


## Slovní doplnění údajů

Stačí napsat např. „Dům je ve Vranově u Brna, má dřevěná okna s trojskly, ve střeše asi 20 cm vaty, větráme okny, topíme plynem do podlahy.“ Codex se doptá na podstatné nejasnosti a uloží původní text i oddělené skutečnosti/odhady. Neznalost U nebo skladby není důvod vyplňovat formulář. Pokud se neví teplota, tloušťka nebo účinnost, zůstane neznámá nebo výslovně označeným dohodnutým předpokladem.

Počasí se automaticky vybírá jako nejbližší dostupný soubor EPW podle lokality. Adresu/obec lze dohledat přes ČÚZK; nejednoznačný název vyžaduje upřesnění okresu. Pole stanice v UI je pouze volitelná ruční výjimka. Klimatický typický rok není aktuální předpověď.
