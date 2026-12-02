# LLM přepis výkresů pomocí funkcí a tří nezávislých subagentů

Použij při novém přepisu nebo opravě geometrie z půdorysů, řezů a pohledů.
Neplatí pro pouhý dotaz na dokumenty ani pro deterministický import IFC či
replay již doloženého receptu. Výkresový přepis řídí hlavní agent pomocí
funkcí a **přesně tří nezávislých subagentů A, B, C**. Nejde o tři role ve
stejné historii. Subagenti používají stejné podklady a všichni zpracují celý
stejný vymezený rozsah; nerozděluj mezi ně okna, dveře a stěny.

## 1. Stejné zadání, oddělené první přepisy

- Zmraz pracovní balíček: identita budovy, stav a datum, originální asset IDs,
  SHA-256 souborů, strany, souřadný systém, rotace, výřez/transformace,
  požadované prvky, definici a členění prvků, jednotky a předem zdůvodněné tolerance.
  Jeden otvor může mít dvě křídla; schodišťové místo, sada stupňů a podesta
  jsou různé entity a jejich obrysy musí zůstat rozlišené. Zaznamenej revizi
  projektu, verzi pluginu a dostupné funkce. U každého typu uveď, zda se v
  rozsahu skutečně kontroluje; chybějící položka není důkaz absence.
- Rozsah musí odpovídat uživatelskému cíli. Zadání přepsat půdorys budovy
  nesmí hlavní agent sám zúžit na jednu fasádu. Dílčí pokus označ jako dílčí
  a pokračuj ve zbytku rozsahu; jeho konsenzus neuzavírá celý půdorys.
  U oken vytvoř kontrolní seznam celého obvodu, včetně hran nahoře, dole a
  na odvrácené straně. Rozděl členitý obrys po jednotlivých hranách.
- Před omezením podle barvy/vrstvy přečti legendu a eviduj všechny její
  stavební stavy. Barevný filtr „stávající zdivo“ není inventář celé studie.
  Navrženou přístavbu ponech jako samostatnou variantu s vlastními otvory,
  i když se právě modeluje stávající budova. U záměrně nepřenesené oblasti
  uveď list, oblast, stav, důvod vyloučení a viditelné otvory; nezaměňuj
  „mimo tento model“ za „nenalezeno“ nebo „bez oken“. Při volbě návrhu
  přepiš jeho vlastní půdorysy a řezy, nikoli starý model doplněný o pár otvorů.
- V prostředí s delegací založ tři subagenty s čistou historií a stejným
  zadáním (v Codexu např. `spawn_agent` s `fork_turns="none"`). Poskytni
  potřebné instrukce této reference a přístup k originálům, nikoli rodičovu
  interpretaci, očekávané počty, hotový přepis či výstupy ostatních.
  Sdílené soubory nejsou izolace: výslovně zakaž čtení cizích pracovních složek.
- Každý sám prohlédne pixely, změří geometrii funkcemi a uloží vlastní 2D
  návrh, inventář prvků, zdrojové vazby, kontrolní překryv a mezery. Ulož
  skutečnou nástrojovou stopu a hash prvního výstupu, teprve pak sdílej výsledky.
  Předchozí přepis může sloužit k následnému porovnání, nikoli jako výchozí
  návrh tří nezávislých prací.
- Pokud host subagenty neumí, pokračuj v užitečné čtecí práci a předej
  přesnou chybějící schopnost. Tři přejmenované kopie jednoho výsledku ani
  opakované sebepotvrzení nesmějí být vydané za tento protokol.

## 2. LLM volí význam, funkce měří geometrii

`read_evidence` poskytuje originální stránky; `get_document_building_schema`
určuje skutečný přenosový recept. Vektorové PDF čti dostupnými funkcemi pro
zdrojové cesty, vrstvy a text (např. PyMuPDF v lokálním runtime). Převod
souřadnic, kalibraci podle konkrétních kót, průsečíky, šířky a rozestupy
počítej funkcemi. Zachovej zdrojové ID cesty, hash, stranu a transformaci.
LLM může vybrat oblast nebo zdrojové entity a určit jejich význam; volně
vygenerované metrické souřadnice nevydávej za extrakci. Nedostupnou funkci
nevymýšlej jako existující MCP nástroj.

U rastru vyber detail a proveď měření hran dostupným obrazovým nástrojem;
samotný odhad polohy z náhledu zůstává odhad. Zpracuj všechny doložené prvky
v rozsahu: obvod, stěny a tloušťky, okna, dveře, schodiště/podesty/otvory,
sloupy, šachty a další viditelné konstrukce. Neznámé symboly eviduj samostatně.
Dveřní otvor je v hostitelské stěně; otevřené křídlo a oblouk nejsou jeho
poloha, šířka ani orientace. Schodišťová oblast či vrstva není hotové 3D
rameno. Výšky, parapety a návaznosti musí mít vlastní zdroj.
Při vazbě mezi listy použij [vazby řezů a půdorysů](section-plan-association.md):
nejprve tři mapy částí a stavů, potom tři samostatné přepisy otvorů.
V každém celém řezu inventarizuj také pohledová a nepřiřazená okna. Záznam
pozorování zdrojového rámu může zůstat bez 3D hostitele; nejisté přiřazení
nesmí způsobit vynechání viditelného otvoru z kontrolního překryvu. Odděl
protnutou stěnu, fasádu za řezem, výplň, sportovní vybavení a jiné symboly.
U širokého proskleného pásu zachovej celé stavební pole a jeho členění;
počet tabulí není počet stavebních otvorů. U kruhového či jiného netypického
otvoru eviduj tvar a konkrétní podporu nativního kompilátoru.

## 3. Porovnání a opakování do doloženého konsenzu

Po dokončení všech prvních přepisů porovnej **sjednocení všech nalezených
prvků**, ne pouze průnik nebo souhrnné počty. Páruj podle polohy, tvaru,
podlaží, typu, orientace, hostitele a zdroje, nikoli podle názvů agentů.
Shodný počet oken při jiných rozestupech není shoda. Neprůměruj rozporné
souřadnice a nevybírej výsledek hlasováním 2:1.

Lokální pomocný skript [compare_drawing_proposals.py](../../../scripts/compare_drawing_proposals.py)
porovnává tři návrhy v jednom zdrojovém souřadném systému. Spouští se přes
shell hostu, není to samostatný MCP nástroj. Jeho výstup je diagnostika
shody geometrie, nikoli potvrzení nezávislosti nebo správnosti zdroje.
Nepokrývá sám hostitele a 3D výšky; ty musí přezkum zkontrolovat zvlášť.

Vstup pomocného skriptu je JSON s `agent_id`, unikátním `run_id`, společným
`scope_id`, `source_sha256`, `page`, `coordinate_system`, `elements` a `gaps`.
Každý prvek má `id`, `kind`, `points=[[x,y],...]`, `source_path_ids`, `basis`
a poznámku. Zdrojově měřený prvek používá `basis="source_geometry"`; toto
označení samo měření neprokazuje. Souřadnice jsou konečná čísla ve společném
zdrojovém systému. Neznámé hodnoty patří do `gaps`. Příklad příkazu:
`python scripts/compare_drawing_proposals.py --inputs A.json B.json C.json --tolerance T --output comparison-round-N.json`.
`T` je předem zvolená kladná tolerance ve zdrojových jednotkách; není to
automaticky přesnost výsledné stavby. Výstupní soubor musí být nový.

Pro celý obvod přidej `--require-perimeter --source-inventory inventory.json`.
Inventář vzniká funkcí z originálu odděleně od seznamu již přijatých oken;
obsahuje `source_sha256`, `page`, `coordinate_system`, `boundaries` s
`side,points` a kandidáty `id,side,points,source_path_ids`. Například průniky
zdrojových cest s obvodem a případné bílé výplně jsou kandidáti, nikoli
automaticky potvrzená okna. Každý musí být prohlédnut ve zdroji.
Každý návrh má `coverage_by_side` s `side,status,boundary,source_path_ids,
element_ids,unresolved_candidates,note`; `status` je complete/partial/unseen.
Skript ověří konce hran, pokrytí každé strany a opomenuté zdrojové kandidáty.
Shodné opomenutí všemi třemi agenty není úplnost. Bez tohoto pokrytí nevydávej
shodu oken jedné strany za dokončená okna celého traktu. Ani úplný
seznam kandidátů sám nedokazuje úplnost obecného detektoru; zůstává kontrola
originálu po celém obvodu a evidence netypických/rastrových detailů.

U vnitřních stěn porovnej materiálovou plochu včetně `holes`, ne jen počet
segmentů nebo jejich vnější obaly. Členění stejné lomené stěny může být
rozdílné. Režim `--material-union` spouštěj pomocí Pythonu workspace RE:BUILD
s knihovnou Shapely; vrací symetrickou diferenci ploch, vzdálenost hranic a
počet dutin tří návrhů. Nepotvrzuje sám význam šedých ploch ani úplnost zdroje.
Zachovej původní cesty, zuby ostění, tenké WC panely a otevřené průchody.
Nativní `Partition.trace` leží na orientovaném líci; materiál je vlevo v
metrickém XY, nikoli kolem osy. Po obrácení obrazového Y ověř směr normály.
Při rozkladu na obdélníky porovnej jejich sjednocení s původní plochou a při
přenosu do kompilátoru použij stejné šestidesetinné koncové souřadnice i pro
výpočet tloušťky. Jinak mohou mezi sousedními díly vzniknout mikroskopické spáry.
Rozměry pod limitem aktuálního schématu nevynucuj rozšířením ani vynecháním
skutečného prvku; dolož mezeru podpory a funkční opravu. Aktuální podporované
meze čti ze živého API, ne z předchozího seznamu nástrojů.

Při výslovném testu celého procesu proveď skutečné MCP preview/apply na
oddělené testovací databázi, čti uloženou geometrii a quality gate, exportuj
nativní půdorys, IFC/OBJ a replay a replay skutečně spusť. Případná jednotná
technická extruze 2D musí být výslovně testovací parametr, nikdy výška budovy.
Neúspěšný pokus uchovej. Úspěch 2D přenosu nezmění neúplnou 3D budovu na
ověřenou rekonstrukci a nesmí změnit produkční projekt bez odpovídajícího zadání.

1. Ulož tabulku všech rozdílů: chybějící/přebývající prvek, typ, souřadnice,
   rozměr, orientace, hostitel, patro, kóta, zdroj nebo odhad. Uveď původní
   tři návrhy i jejich hashe a tolerance; zachovej starší kola.
2. Všem třem dej stejnou tabulku a původní podklady. Každý samostatně
   přezkoumá sporné místo zvětšením a měřením a uloží zdůvodnění změny nebo
   setrvání. Žádný agent nemění produkční projekt. Sdílení začíná až nyní;
   další kola již neoznačuj za nezávislé první přepisy.
3. Opakuj porovnání a přezkum, **dokud všichni tři nepotvrdí stejný výsledek
   opřený o zdroj a kontroly**. Konsenzus může společně potvrdit konkrétní
   neznámou hodnotu; nesmí ji proměnit na změřený rozměr ani uzavřít neúplný
   rozsah. Samotná shoda tří LLM není nezávislá přejímka skutečné budovy.
4. Změněný zdroj či rozsah zneplatní dotčené návrhy a vyžaduje nový první
   přepis. Rozporné podklady, nerozlišitelné hrany nebo opakované kolo bez
   nového důkazu ponech jako `conflict`/`missing`, dolož potřebný další
   podklad a pokračuj v nezávislých částech. Nevynucuj souhlas kvůli času a
   netoč stejný spor bez nové informace. Nevyřešený spor není konsenzus.

## 4. Společný 2D výsledek a převod do 3D

Hlavní agent uloží společný 2D přepis, mapu zdrojových prvků, překryv každého
listu a záznam souhlasu/rozporů tří agentů. Zkontroluj i vynechání, skutečnou
orientaci otvorů, uzavření obrysů a kontrolní kóty v obou osách. Geometrii
převezmi z ověřeného zdroje; shoda sama nedává oprávnění narovnat nebo
zjednodušit skutečný tvar.

Pouze hlavní agent skládá Recipe a provádí `preview_document_building` →
kontrolu překryvů a drawing_audit → `apply_document_building` v již uděleném
rozsahu, se stejným receptem/revizí a dalšími ochranami aktuálního API.
V náhledu kontroluj skutečné sítě každého celého otvoru, nikoli jen jeho
zdrojovou šířku/výšku nebo součet ploch promítnutých do2D. Dělené výplně
musí mít souvislý rozsah v jediné rovině; součet ploch může projít i při
posunu horního dílu přes celou tloušťku stěny. Nezávisle prořízni otvor
všemi okolními neprůhlednými díly včetně jiných hostitelů, podlah, střech
a schodišť. Kontrola pouze fasád/příček opomene dveře blokované deskou.
Společná stěna nesmí mít dva překrývající se hostitele, z nichž každý
odečítá jen svůj vlastní otvor. Při zvýšené nástupní podestě ověř průraz
desky i nad celým dveřním polem, nejen nad půdorysem schodišťového ramene.
Technická zobrazovací hloubka výplně není její zaměřená skladba; případný
zákryt sousední střechou a neznámá podchodnost zůstávají samostatnou nejistotou.
Ověř také spojení nadpraží a ostění v celé hloubce stěny, rohy sdílených
stěn a návaznost na desky. Pokrytí v průmětu ani uzavřenost jednotlivých
dílů nedokládají geometrické utěsnění sestavy. Při prostorových řezech
zachovej dostatečnou numerickou přesnost, ověř algoritmus negativní
kontrolou a odliš skutečnou mezeru od nezapojených řezových segmentů.
Nález nesmí zmizet pouhým zvětšením tolerance. Geometrické utěsnění není
měření skutečné vzduchotěsnosti budovy.

Při přenosu mezi variantami odděl zachované konstrukce, nové konstrukce
a funkční názvy místností. Podklad jiné varianty může doložit zachovanou
geometrii jako odvození, ale nedokládá automaticky její nové příčky a účely.
Bílé symboly či dutiny v půdorysném tahu samy neurčují celovýškový otvor.
Uchovej je ve zdrojovém překryvu; případnou pracovní svislou interpretaci
označ jako odhad. Tenká stěna a průchod v ní jsou samostatné prvky:
nadpraží doplň podle doložené nebo označené odhadnuté výšky průchodu,
průchod samotný nezazdívej. Schodišťové rameno musí navazovat na podestu
i podlahu horního patra; oprava délky ramene vyžaduje přezkum průrazu.
Schválení projektu a výpočty mají nadále vlastní podmínky. Chybějící výška
zůstane nejistotou podle drawing-workflow, i když je půdorys shodný.

Při předání odděl počet nezávislých prvních přepisů, počet následných kol,
rozsah zdrojově ověřené shody a otevřené body. Uveď skutečný běh nebo
„zatím nezměřeno“; instrukce a syntetické testy nenahrazují pokus na výkresech.
