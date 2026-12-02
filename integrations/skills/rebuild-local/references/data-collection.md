# Sběr dat, prohlídka a konstrukční výměry

Použij při neúplných podkladech, přípravě návštěvy specialisty, evidenci
pozorování, odborných odhadech konstrukcí nebo hromadném zadávání výměr.
UI je `view=sources&step=survey` v [jednom průvodci](intake-flow.md).
Před obhlídkou již vznikne pracovní 3D z dostupných podkladů, po
kontrolách přepisu a propojení řezů; následuje přiřazení materiálů a zón. Neúplné údaje
se seskupí do krátkých konkrétních akcí pro obhlídku, dokumentaci a specialistu.
Předvolby provozu nadále patří až za kontrolu modelu do části PENB.

1. Načti `get_data_collection`. Vrací skutečná schémata, cíle s podlažím,
   hrubé/čisté výměry, úkoly, návštěvy, poznatky a samostatná posouzení.
   Nezakládej novou budovu pro doplnění existujícího projektu. Zkontroluj
   modelovaný stav: prohlídka stávajícího objektu nedokládá nové konstrukce
   návrhu. Zachovej rok stavby i přestaveb a konkrétní rozsah zjištění.
2. `preview_data_collection(operation=prepare)` navrhne pracovní skupiny
   podle druhu, bloku a sousedního prostředí, potom použij přesný náhled přes
   `apply_data_collection`. Shodná skupina není důkaz stejné skladby.
   Rozdílné části odděl přes `split_type`; shodné pracovní skupiny lze
   výslovně sloučit přes `merge_types`, bez přepsání odlišných hodnot/zdrojů.
3. Výpočtové výměry vycházejí z analytických hraničních polygonů:
   hrubá plocha minus plocha konkrétních otvorů. Výplně jsou samostatně,
   protější sdílená hranice jen jednou. Nejde o součet líců uzavřeného meshe
   ani automatické potvrzení vnějších rozměrů pro PENB. Prohlédni jednotlivé
   řádky a vazby do3D a výkresu. Fyzické příčky, schody a další díly bez
   samostatné analytické plochy zůstávají v materiálovém soupisu s neurčenou
   výměrou; nikdy se jim nedosazuje nula. Rozdíl modelů je úkol k posouzení.
4. Rozliš pozorování od závěru. Např. dutý zvuk při poklepu je pozorování;
   předpokládané dutinové zdivo je odborný odhad. Rok a poklep samy nedokládají
   přesné skryté vrstvy ani U. `upsert_observation` uvádí konkrétní cíl,
   původ, autora a modelovaný stav. Dokument/katalog vyžaduje platný uložený
   podklad, stranu a místo. Hodnoty `site_measurement/site_observation`
   vyžadují skutečnou dokončenou návštěvu. Návštěvu nikdy nevymýšlej;
   `plan_visit` je pouze plán. Dokončení návštěvy zapisuje člověk v UI,
   přiřadí skutečné fotografie a uvede datum/účastníka/zjištění. Chybějící
   fotografie zůstávají viditelným nedostatkem.
5. `upsert_type` eviduje materiál, U celé konstrukce a tloušťku s nezávislým
   původem každé hodnoty. U/Uw/Ud není tepelná vodivost materiálu λ.
   AI může navrhnout kandidáta s `ai_suggestion` a důvodem; skryté složení
   nevydávej za rozpoznané. Odborný odhad může zůstat bez úplných vrstev.
   Nezadávej chybějící vrstvy, hustotu nebo kapacitu jen pro splnění úplnosti.
6. Původ a přijetí jsou dvě osy. Přijatý odhad dál zůstává odhadem.
   Posouzení konkrétních uložených hodnot a ploch provádí specialista v UI;
   agent nemá nástroj k jeho podpisu. Změna hodnot, zdrojů nebo geometrie
   zneplatní platnost posouzení, historie zůstává. Zápis jména je lokální
   záznam osoby, nikoli ověření jejího oprávnění nebo vydání PENB.
7. Neznalost celé skryté skladby není automatická blokace energetického
   zadání, pokud má zvolená metoda potřebné odborně přijaté parametry.
   Samotné U však nedokládá materiál ani další potřebné vlastnosti.
   `collection_ready_for_transfer` znamená pokrytí venkovních/zemních ploch
   přijatým U, nikoli přenos do solveru, úplný model nebo hotový PENB.
   Sběr nemění geometrii, předvolby ani výpočetní vstupy; následný přenos
   využije jejich vlastní preview/apply a přejímku skutečné spotřeby.

Při ověřování na skutečném vzorku zachovej originály a geometrii. Do živého
projektu ukládej jen doložitelné poznatky a otevřené úkoly. Hypotetická U,
návštěvy a testovací přijetí testuj v izolované kopii zřetelně označené jako
test; nevydávej je za skutečnou prohlídku nebo úsudek specialisty.

## Fotografie a konkrétní prvky ve3D

V kroku **Obhlídka → Fotografie a3D** lze přes běžný upload nahrát původní
JPG/PNG/WebP/HEIC/HEIF. Pracovní fyzický model existuje už před návštěvou.
Uživatel vybere skutečnou stěnu, příčku, okno, dveře, desku, schodiště nebo
střechu v modelu; volitelně vyznačí oblast na snímku a přidá poznámku. Jedna
fotografie má více přiřazení, jeden prvek více fotografií; vybrané místo se
zvýrazní a opačným směrem otevře související snímky. Nahrání fotografie ani
její přiřazení nezapisuje dokončenou návštěvu.

Pro AI použij `get_photo_evidence` a aktuální vrácené schéma. Po skutečném
prohlédnutí pixelů přes `read_evidence` ukládej návrh přes
`record_photo_annotation` s čerstvou revizí a `evidence_sha256`. Body `region`
jsou normalizované0–1 vůči orientovanému náhledu fotografie (EXIF upright),
nikoli souřadnice PDF nebo metry. Volitelný `model_point` musí ležet na
skutečném povrchu zvoleného mesh prvku v místním XYZ v metrech. Dílčí meshe
jednoho okna/dveří mají společnou vazbu přes původní opening ID; nevytvářej
nové otvory ani kopie geometrie kvůli fotografickému označení.

Rozliš `depicted_state=existing/proposed/unknown`: snímek dnešního objektu
nedokládá navrženou přístavbu. Přiřazení dokládá identitu a viditelnou oblast,
ne měřítko fotografie, rozměry, U nebo přijetí specialistou. Zdrojový hash a
hash konkrétní cílové geometrie jsou uložené; při změně zůstane vazba jako
neaktuální ke kontrole. AI nepřepisuje ruční přiřazení. Odebrání v UI je
archivace s historií a možností obnovy. Podklady pro PENB masters obsahují
stejné fotografické vazby včetně aktuálnosti. Starší `assign_building_photos`
slouží původnímu obecnému fasádnímu receptu, nikoli tomuto přesnému výběru
prvků dokumentového modelu.

Pro celou zachycenou fasádu nebo členitou část použij v UI **Obkreslit plochu**:
klikáním zadej obrys, případně vrať poslední bod a obrys uzavři. V režimu
**Více prvků / celá fasáda** přidej konkrétní viditelné stěny, okna a dveře
v modelu a plochu pojmenuj. Jedna uložená vazba obsahuje polygon `region`,
seznam `target_ids` a volitelný `label`; `part_id` zůstává primárním cílem
případného bodu. Neoznačuj automaticky celou budovu včetně skrytých stran.
Stejná normalizace a kontrola platného polygonu i skutečných cílových prvků
platí pro AI. Změna kteréhokoli vybraného prvku zneplatní celou vazbu; starší
jednoprvkové záznamy zůstávají platné bez migrace. Obrys ve fotografii není
metrická výměra ani nová geometrie budovy.

Při zpřesnění podle fotografií zachovej stavební stav a kótované rozměry
z výkresů. Vnější rám, ostění a hrubý otvor eviduj odděleně. Homografie
kalibrovaná odhadnutou výškou okna tuto výšku nezměří; svislá metrická
změna potřebuje vlastní kotvu nebo výslovně označený předpoklad.
Fotograficky doložené rámy lze doplnit přes `Recipe.visual_details` jako
`kind=frame, host_opening_id=<skutečné ID otvoru stejného bloku>`. Zůstávají
visual_only bez přijetí materiálu/U. Kliknutí na takový rám při přiřazování
fotografie vybere jeho celé okno/dveře; souřadnice bodu na předsazeném rámu
se nevydávají za bod na síti původního otvoru. Zakryté rohy ponech neznámé.
