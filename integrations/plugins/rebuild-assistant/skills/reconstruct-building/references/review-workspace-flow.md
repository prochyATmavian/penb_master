# Průvodce podklady → překryv → vazby → materiály

Použij při rekonstrukci z výkresů a při ruční kontrole jejich přepisu v UI.
Nejprve načti [návazný příjem](../../rebuild-local/references/intake-flow.md)
a `get_intake_flow`. Výchozí UI má jednu navigaci; tři samostatná lidská
kola, pracovní 3D před obhlídkou a zdrojové předání PENB masters.
Potom načti `get_drawing_workspace_schema` a `get_drawing_workspace`.
Všechny zápisy prováděj `edit_drawing_workspace` s čerstvou revizí a SHA.
UI i AI používají stejné funkce a stejný uložený pracovní přepis.

1. **Podklady.** Vyžádej dostupné půdorysy, řezy/pohledy a skladby či výpisy
   prvků. V jednom PDF rozliš skutečné strany a stav stavby. Přiřaď soubory
   a strany přes `set_documents`. Chybějící skladba zůstává chybějící;
   neblokuje kontrolu známé geometrie. Originály a jejich hashe zachovej.
2. **Kontrola extrakce.** Zobraz původní obraz a registrovaný překryv v
   `?project=ID&view=sources&step=extraction`. Každá čára má kótu a původ:
   převzatá kóta/výškové body, měření podle doloženého měřítka, odvozený
   výpočet, ruční zadání nebo neznámá hodnota. Ulož konkrétní zdroj a vzorec.
   Kóta má přednost před měřítkem, měřítko před kalibrací známým rozměrem;
   rozpor nezakryj přepsáním čísla. Použij originální souřadnice stránky,
   `upsert_view` pro kalibraci a `upsert_feature` pro doložené úseky.
   Nové LLM trasování musí projít třemi nezávislými přepisy a konsenzem podle
   [příslušného postupu](llm-drawing-consensus.md). Převzetí existujícího
   receptu do UI je deterministický import, nikoli nové nezávislé měření.
   Zachovej ručně doplněné prvky a vlastnosti při dalším zpracování AI.
3. **Propojení řezů začíná stěnou.** V `step=wall-links` nejprve zobraz
   obvodové stěny zvoleného půdorysu. `get_drawing_workspace.plan_perimeters`
   je odvozený vnější obvod sjednocených přepsaných bloků; společné vnitřní
   hrany nezobrazuje. Nezaměňuj jej za novou nativní geometrii či přijetí výměr.
   Kliknutí na konkrétní stěnu vyhledá její uložené vazby, otevře odpovídající
   řez a zvýrazní **přímo skutečný úsek téže stěny v řezu** stejnou barvou.
   Výběr řezu není primární navigace a nesmí změnit vybranou stěnu.
   Pro zvýraznění ulož `WallLink.section_highlight`: zdrojové polygony/čáry
   v původních souřadnicích listu, source_path_ids, source_sha256, basis a note.
   Samotné označení left/right/facade/background ani obecný bbox řezu není
   přesným obrysem stěny. Bez konkrétní geometrie ukazuj chybějící vyznačení;
   při chybějící vazbě nezobrazuj nesouvisející řez.
   Nové LLM přiřazení a obrysy vyžadují [tři nezávislé přezkumy](section-plan-association.md).
   Zapiš `set_link` se stavem inferred/unresolved. Confirmed je pouze skutečné
   potvrzení uživatele. Vyznačení je evidencí vztahu, nemění model ani výšky.
4. **Materiály a vlastnosti.** V `step=materials` zobraz u každé stěny,
   okna, dveří či dalšího prvku materiál, nebo výslovně „materiál neurčen“.
   Přes `set_properties` ukládej zdroj, doložený/odhadnutý/ruční původ,
   vrstvy, U/Uw/Ud, g, rám, požární odolnost a další konkrétní vlastnosti.
   Dostupný podklad má přednost; žádnou neznámou vlastnost nedoplň výchozím
   materiálem. Vlastnosti se vážou na ID prvku, jsou přístupné v půdorysu
   i při výběru nativního dílu ve 3D a exportují se do IFC. Pro spotřebu
   musí následovat samostatné přiřazení/kontrola skutečných výpočetních vstupů.

## Ruční otvor a skutečný přenos do 3D

Uživatel zvolí Okno/Dveře, hostitelskou stěnu a dva konce otvoru v překryvu.
`add_opening` vytvoří stejný typ prvku jako AI, původ manual, metrickou
šířku a dosud známé výškové údaje. Neznámá výška a parapet zůstanou null.
Změna přepisu sama nemění síť modelu. Celý otvor s doloženou/ručně zadanou
výškou a parapetem přenes přes `preview_drawing_workspace_opening`, prohlédni
skutečné změny a použij `apply_drawing_workspace_opening` s přesným SHA.
Potom ověř nový nativní díl, otvor hostitele a export. Nepřidávej kvádr před
stěnu místo skutečného otvoru. Zdrojový rámový fragment není celé okno;
bez určení obou hran nemá být použit jako celá výška.

JSON export obsahuje všechny souřadnice, kóty, zdroje, vztahy, vlastnosti
a historii; replay jej zachovává. Změna geometrie nebo zdrojového hashe
zneplatní starý přepis. Obnovení zachová ruční doplnění a vlastnosti,
vazby vyžádají nový přezkum. Úspěch průvodce neznamená úplnost podkladů.

## Povinná materiálová přejímka

Po sestavení i po změně geometrie načti `get_building_material_audit`.
Kontroluje nativní ID všech skutečných fasád, příček, podlah/stropů, střech,
oken, dveří a schodišť, nejen neprázdná pole v přepisu. Doložené vlastnosti
mají `source_refs`, `state`, `assignment_basis` a `detail_level`; neurčené
hodnoty a odvozené přiřazení nemohou potvrdit úplný model. Obecný popis
zdiva nesmí automaticky vyplnit tenké WC panely a střešní PZD panely
nesmějí bez podkladu vyplnit všechny mezistropy. Datum podkladu a
platnost pro konkrétní modelovaný stav uveď v poznámce. Samotné U ani barva
neidentifikují materiál.

Pro doložené přiřazení více prvkům lze použít `edit_drawing_workspace`
s operací `set_properties_batch`, payload `entries=[{feature_id,properties}]`.
Zachová ochranu ručních vlastností; nepřepisuj je hromadným AI přenosem.
Hromadné přiřazení není automatickým rozpoznáváním a nesmí obejít chybějící
podklady. Výsledek přejímky zobraz v kroku Materiály a vlastnosti i v reportu.
Pokud nejsou pokryté všechny skutečné díly, předání označ jako pracovní
nebo částečné a vypiš konkrétní díly; nezakryj mezeru generickým materiálem.

## Po extrakci nejprve kontrola3D modelu

Po čtvrtém kroku sestav pracovní 3D z dostupných dat ještě před prohlídkou;
chybějící materiály tento náhled neblokují. Potom otevři model a porovnej jej s půdorysy a řezy. Kontrolu
uživatel uloží v Modelu budovy; AI ji nesmí potvrdit jeho jménem. Dokud
není kontrola aktuální pro geometrii a podklady, předvolby se nepřiřazují.
Potom následuje část PENB a [energetické předvolby](../../rebuild-local/references/building-presets.md)
v `view=penb&step=presets`. U každé volby zachovej podlaží, místnost/zónu,
konkrétní prvek, vyznačení v půdorysu a odkazy do3D a původního výkresu.
