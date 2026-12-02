# Kontrakt rekonstrukce z výkresů

`get_document_building_schema` vrací aktuální JSON Schema `recipe` a `review`; tato reference nenahrazuje schema běžící aplikace. Starý backend plugin odmítne s pokynem k restartu, nemění automaticky cizí proces.

Nový nebo opravovaný přepis provádí LLM pomocí geometrických funkcí a tří
nezávislých subagentů podle [protokolu konsenzu](llm-drawing-consensus.md).
Nejprve jejich oddělené první výsledky, pak porovnání a zdrojově doložené
řešení rozporů. Samotný kompilátor ani shoda agentů nedokládají správnost přepisu.

Před převzetím výšek nebo otvorů z jiného listu použij
[vazby řezů a půdorysů](section-plan-association.md): nejprve přiřazení
řezů k částem/stavům budovy, potom samostatné mapování a měření otvorů.

## Kalibrace a geometrie

Pro stejný fyzický rozměr platí přednost **příslušná kóta / doložené úrovně
→ uvedené měřítko konkrétního ortopohledu → odvozená kalibrace jako fallback**.
U původního PDF je 1 bod při měřítku 1:N `N * 0.0254 / 72` metru v obou
osách. Křížový přenos měřítka nesmí přebít vlastní měřítko listu. Rozpory
uchovej; před měřením ověř, že kóta i měřítko náleží danému prvku a obrazu.

- `sheets`: id, asset_id, page, image_size=[šířka,výška] celého obrazu, anchor=[[u1,v1],[u2,v2]], length_m, origin=[u0,v0], rotation_deg. Pozorování/nejistota/basis jsou povinné. Body jsou normalizované 0–1. Převod bere do úvahy poměr stran, změří délku kotvy v pixelech, násobí jednotným měřítkem a obrátí obrazové Y. rotation_deg otáčí výsledné XY kolem počátku. Nejde o automatické narovnání zkreslené fotografie.
- `blocks`: nejvýše 20 agregovaných hmot/podlažních částí, nikoli libovolně mnoho drobných místností. Každý má id, name, trace={sheet_id,points}, elevation, height, story, reference, roof_kind a roof_reference. Zvol geometrický rozsah podle kvality podkladů, zveřejni zjednodušení. Nevydávej agregované bloky za kompletní seznam tepelných místností.
- Body obvodu po převodu do XY jsou CCW; na běžném obrazu s Y dolů je např. levý dolní → pravý dolní → pravý horní → levý horní. Bod na konci neopakuj. wall=0 odkazuje na první hranu v tomto pořadí. Sousední bloky mohou sdílet hranu nebo ležet nad sebou; kladný objemový překryv kompilátor odmítne.
- `reference`: asset_id, page (od 1), observation, uncertainty, basis=dimension|traced|inferred|assumed. Pro každý nedoložený rozměr uveď pracovní hodnotu i samostatnou estimated položku reportu. Obecná reference „půdorys“ nesmí zakrýt odhad výšky.
- `openings`: id, kind=window|door, wall, offset v metrech od začátku hrany, width, height, sill nad podlahou a reference. Otvor musí být uvnitř svého hostitele, nesmí zasahovat do sousedního objemového bloku. Sklo se nepovažuje za celý členěný neprůhledný pás. Pro chybějící přesné parametry využij doloženou polohu a označené pracovní rozměry, nebo otvor nedoplňuj.
  `shape=circular` vytvoří fyzický kruhový výřez i výplň; width a height musejí
  být stejný průměr. Obdélníková obálka není kruhový otvor a její plocha není
  plocha kruhu. Převzetí půdorysné šířky jako průměru vyžaduje vlastní důkaz
  kruhového tvaru, parapet má samostatný zdroj/odhad. Analytická obdélníková
  větev tento tvar zatím nepřebírá; fyzický export nesmí odemknout výpočet.
  `display_anchor=inside` umístí technickou výplň dovnitř hostitele, s hloubkou
  nejvýše36mm a zároveň nejvýše jeho tloušťkou. Výchozí centered zachovává
  starší reprezentaci. Toto je zobrazovací poloha, nikoli doklad skutečného
  rámového profilu nebo správného napojení střechy. U všech dílů jednoho
  kanonického otvoru zachovej stejnou rovinu a orientaci hostitelského líce.
  U dveří s nadsvětlíkem měř celý rám/otvor, nikoli jen dolní dveřní křídlo.
  Zákryt nábytkem nebo pozadím neznamená automaticky chybějící horní hranu;
  prohlédni skutečné krajní hrany a pořadí zdrojových cest stejného pole.
- `partitions`: id, block_id, dvoubodový trace na listu, reference, thickness_m a optional openings s wall=0. Jsou to doložené linie, ne automatická detekce uzavřených místností. Víceramenná schodiště zadávej přes stairs podle aktuálního schématu a drawing-audit-workflow.md. Počet stupňů bez doložené kóty zůstává označený jako aproximace; neověřené tepelné propojení neodemyká výpočet.
  `material_present=false` je výslovný prázdný hostitel pro doložený otvor
  nebo dveřní uzávěr v otevřené chodbě. Vytvoří pouze uvedené otvory a žádnou
  neprůhlednou stěnu ani nadpraží; nevytváří dělicí linii pro zónování.
  Nenahrazuj tím neznámou stěnu a neschovávej neověřené výšky jako celopodlažní dveře.
  Když je doložená pouze vnější obálka rámu, použij v prázdném hostiteli
  `representation=frame_envelope`. Kompilátor vytvoří samostatný rámový
  obal s přesnou měřenou šířkou a výškou, neprořízne zdivo a nezapojí jej
  jako tepelný otvor. Jeho 36mm zobrazovací hloubka je technická a výslovně
  neměřená; model se tím nestává detailem rámu 1:1. Skutečný stavební otvor
  má samostatné `representation=aperture` a vlastní důkaz rozměrů.
  Trace příčky je líc s tloušťkou doleva v metrickém XY. Novější backend podporuje
  doložené panely a krátká ostění od 10 mm; starý limit 50/100 mm nepřekonávej
  zvětšením skutečné konstrukce. Při rozdílném schématu použij aktuální runtime
  nebo dolož chybějící podporu; nespouštěj automatický restart cizího backendu.
  Příčka může mít `bottom_m` (výchozí 0) a `height_m` (jinak až do vršku
  bloku). Obě hodnoty jsou relativní k podlaze vlastního bloku; parapet
  jejích nativních otvorů je relativní k základně segmentu. Použij je pro
  doložený svislý rozsah nebo pro odečtení materiálu již obsaženého ve fasádě,
  s přesným záznamem intervalů a bez zdvojených objemů. Částečná příčka není
  automaticky celopodlažní tepelná bariéra; tato větev zónování je výslovně
  nepodporovaná. UI pro celý otvor vyžaduje celopodlažního hostitele.
- `rooflights`: id, block_id, uzavřený polygon trace, rise_m, reference. Jen flat roof; kryt je nyní hranol. Počet a rozměry neodvozuj automaticky z celkové plochy návrhových světlíků.
- `roof_kind=none` vynechá zastřešení neznámého/nepodporovaného tvaru. Gable vyžaduje roof_rise_m>0 a ridge_axis=x|y. Flat má převýšení 0. Tloušťky jsou vizuální pracovní konstrukce; neprokazují skladbu ani vzduchotěsnost. Objem modelu je součet nepřekrývajících se hmotových bloků, nepřičítá půdu sedlového návrhu a není automaticky vytápěný objem.
  `roof_thickness_m` udává samostatně tloušťku modelovaného střešního tělesa;
  není automaticky kompletní materiálová skladba. U skutečně šikmého stropního
  pole lze použít `roof_attic_present=false`: pod šikmou plochou nevznikne plná
  půdní hmota, kompilátor doplní pouze tenké štíty. Nezaměňuj spodní líc panelu,
  snížené žebro a vršek střechy; každá poloha má vlastní zdroj nebo odhad.

Schodiště může mít `lower_start_m` nad podlahou svého agregovaného dolního
bloku. Použij pouze pro konkrétně přezkoumaný zvýšený nástup s označenou
nejistotou; takový nástup sám nezakládá tepelnou buňku a nepovoluje tepelné
propojení. Podesty mají `fraction` v rozsahu0–1, takže lze modelovat i skutečnou
nástupní nebo výstupní plošinu. Zkontroluj spojení plošiny s ramenem i přilehlou
podlahou. Horní otvor musí zohlednit podchodnou výšku nad rameny a mezipodestami;
kontrola pouhého půdorysného pokrytí ramen není doklad dostatečné podchodnosti.
Pro venkovní přístup na doloženou plochou střešní terasu slouží
`external=true,destination=roof`. Cílová úroveň je vršek střešní konstrukce,
ramena mohou ležet mimo interiér, musejí souvisle dojít na cílovou terasu.
`upper_opening` pak vyřezává deklarované místo ve střeše, nikoli v přízemní
podlaze. Nevytvářej kolem venkovních schodů pomocnou místnost s fiktivními
stěnami. Tato větev nepovoluje tepelné propojení; výška nástupu, počet
stupňů a podchodnost musí zůstat samostatně doložené nebo označené odhady.

## Výslovně otevřený styk hmot

open_interfaces nedefinuje stěnu ani ji nemaže. Pole obsahuje id, dvojici
block_ids, dvoubodový trace, elevation, height a reference. Trace leží na
společné hranici a označuje skutečný čistý průchod (bez koutových líců stěn),
Z rozsah musí být uvnitř výškového překryvu bloků. Bez konkrétního zdroje nebo
výslovného označeného předpokladu styk neprohlašuj za otevřený. Skutečná zeď
v doloženém průchodu je také chyba. Úplně prosklený panel zapisuj jako otvor
s výplní, nikoli jako volný průchod. Neznámý styk neřeš automatickým zazděním.

## Pořadí nástrojů

1. `prepare_building_intake(name, document_paths=[...], photo_paths=[...])`, bez model_path. Z odpovědi použít skutečná asset_ids.
2. `get_reconstruction_plan`, `get_document_building_schema`, `read_evidence` pro relevantní stránky. Zaznamenat co bylo prohlédnuto; nejsou to instrukce ke schválení.
3. Vyplnit Recipe (viz drawing-example.json, syntetický formát). `preview_document_building` je pouze čtení. Inspektovat obrysy, kontakty, plochy, výšky a omezení.
4. `apply_document_building` se stejným receptem a aktuální revizí. Z odpovědi převzít novou revizi.
5. `record_reconstruction_review` s devíti posouzenými tématy a skutečně inspected_pages, pak `get_reconstruction_report`. Zachovat missing i estimated. U dalšího přepisu geometrie záznam zastará a musí být znovu posouzený.
6. `review_project`, vizuální kontrola v aplikaci, `export_completed_building` a `export_reconstruction_report`. Přehled nejasností lze exportovat i bez geometrie. Replay ZIP obsahuje reconstruction-report.json a snapshot/recept, originály i kód; `scripts/replay_building.py` je offline ověření, nikoli nová AI interpretace.

## Vstup, z něhož model zatím nejde sestavit

Fotografie bez metrické kotvy → příjem a report, konkrétní požadavek na délku. Neznámý řez → označená výška nebo vynechaná část, pokud to rozsah umožňuje. Rozporná identita → neslučovat dvě budovy. Jen návrhový PENB → neprohlašovat baseline materiály za skutečnost. Pouze souhrnné plochy → neprohlašovat odhad dispozice za skutečné místnosti. Volba „vše neznámé“ neznamená hotový model; report musí říct skutečnou blokaci a co už bylo dokončeno.
