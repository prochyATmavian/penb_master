# Předvolby konstrukcí, užívání a technologií

Použij až po dokončení a uživatelské kontrole modelu. Kontrola podkladů
a extrakce končí prohlídkou3D; předvolby jsou samostatně v části PENB:
`view=penb&step=presets`. AI a UI používají stejné funkce.

Nejprve načti `get_model_review`. Bez aktuální uživatelské kontroly
se předvolby nepřiřazují. Model opravuj a porovnávej s půdorysy a řezy.
Uživatelskou kontrolu nikdy nepodepisuj za člověka; uživatel ji uloží ve3D
UI po vlastní kontrole. Přijetí je vázané na konkrétní geometrii a původní
podklady, nikoli na každou změnu provozního parametru. Není vydáním PENB.

1. Načti `get_building_presets_schema` a `get_building_presets(project_id)`.
   Vyber skutečný cíl z aktuálního seznamu. Zkontroluj jeho prostorový
   kontext: podlaží, rodičovský blok či zónu, konkrétní prvek, vyznačený
   půdorys a vazbu na původní výkres. Globální údaj označ jako celou budovu;
   dílčí systém nevydávej za systém obsluhující všechny prostory. `space` je zdrojový prostor,
   `zone` je existující energetická zóna; souhrnný blok patra ani popisek
   místnosti nepovažuj automaticky za homogenní výpočtovou zónu.
2. Použij původní hodinový profil MPO/STP2022 a jeho kalendář podle účelu
   místnosti. ID vybírej z katalogu, ne z paměti. Čistá geometrická plocha
   po odečtení otvorů v půdorysu / m² na osobu poskytuje návrhovou obsazenost,
   nikoli zjištěný počet osob. Nezaměň jednotky osoba, m², lůžko a další.
3. Rozliš standardní doporučení, doložený výrobek/skladbu a vlastní odhad.
   Katalogová hodnota nedokládá materiál ani přítomnost zařízení v budově.
   Doložené kóty, skladby a výrobkové údaje mají přednost. Části se stejným
   názvem nebo vzhledem nemusí mít stejné materiály či provoz.
4. Doporučení Energie2026.11 obsahují konkrétní HelpIndex, vydání a otisk
   zdroje. Zkontroluj podmínky: typ a výkon kotle, palivo, vedení a izolaci
   rozvodů, teplotu média a regulaci. Nevybírej podobný řádek pro odlišný
   systém. Historické tabulky TNI a zahraniční doporučení nejsou importované.
5. `preview_building_presets` připraví rozdíl pro přesnou revizi. Každá
   ruční hodnota patří do `overrides` s konkrétním `override_note`, každá
   volba má zdůvodnění. Prohlédni všechny změny a použij stejný obsah a hash
   v `apply_building_presets`. Změna existujícího přiřazení vyžaduje
   `replace=true`; nevytváří nové uživatelské schvalování celé budovy.
6. Vlastní typ ulož přes `save_building_preset_type`. Standardní položky
   jsou neměnné. Změna vlastního typu zneplatní stará přiřazení; nejprve
   prohlédni nový náhled. Zdroj výrobku uvádí URL, vydání a stranu/tabulku.
   Typ bez doložení zůstává odhadem. Geometrii a tloušťku z výkresů neměň
   podle katalogové šablony.
7. Přečti znovu stav a `get_penb_workflow.preset_transfer`: uložené, skutečně
   přenesené, čekající a rozporné údaje jsou různé stavy. Předvolby doplňují
   jen chybějící slučitelné operandy. Rozpor s přepisem zůstane blokací,
   skutečné zdroje se nepřepisují. Podrobná soustava nepřebírá druhý
   souhrnný ztrátový činitel. Souhrnný SFP celé VZT jednotky není příkon
   jednoho ventilátoru: převod vyžaduje doložený počet ventilátorů a shodné
   přívodní/odvodní průtoky. Neznámé okolnosti zůstávají nepřenesené.

Katalog pokrývá 18 oblastí. Hotová data jsou 46 profilů MPO, české klima,
sada energonositelů a vybraná doporučení účinností/VZT. U ostatních oblastí
použij konkrétní podklady a vlastní opakovaně použitelné typy; prázdnou
šablonu nevydávej za výrobkový katalog DEKSOFT. Materiálové předvolby se
ukazují v překryvech a IFC jako odhad, nepředstírají úplnou normovou skladbu.
`not_applicable` vyžaduje doložený důvod; neznámé není nula ani nepřítomnost.
Přiřazení samo nepotvrzuje úplnost vstupů, nemění schválení a nespouští solver.
