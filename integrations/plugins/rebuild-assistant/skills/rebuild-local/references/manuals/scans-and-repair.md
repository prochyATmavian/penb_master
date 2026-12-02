# Technický postup: scans-and-repair

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Více GLB scanů jedné budovy (0.8.33)

- Nahraj vybrané GLB společně přes upload_evidence nebo vícenásobný výběr modelů.
  Nevyměňuj cílovou budovu podle podobnosti; uživatel určí správný projekt.
- get_scan_assembly vrátí původní scany, metrické lokální souřadnice a obrys
  existujícího exteriéru. GPS ani společný počátek neodvozuj z názvu Wall0,
  podobných hodnot či pořadí souborů. Exteriér není automaticky přesná reference.
- fit_scan_to_exterior vrátí čtyři nejednoznačné kandidáty pevného měřítka
  podle obrysu. Nepotvrzuje patro ani sousednost, Z=0 je pracovní předpoklad.
  Prohlédni geometrii, podíl mimo obrys a společné dveře/stěny; při chybějících
  korespondencích předej varianty a konkrétní zbývající nejasnost.
- preview_scan_assembly přijme placements pro 2–20 scanů: asset_id,
  rotation_deg, translation [x,y,z] v kanonických metrech, basis a note.
  estimated potřebuje konkrétní důvod a nejistotu. control-points má alespoň
  tři nekolineární stejné fyzické source_points/target_points; rigidní fit
  nemění měřítko a odmítá RMSE nad explicitní max_rmse_m (výchozí 0,1 m).
  unregistered lze pouze prohlížet; takové překrytí není sesazená budova.
- Kontroluj náhled a XY překryvy (mohou znamenat patro i společný úsek),
  výšky a příslušnost fasád. apply_scan_assembly se stejnými placements,
  preview_sha256 a čerstvou revizí uloží neschválenou sestavu. Originály,
  analytické místnosti a dosavadní stavební exteriér zůstávají zachované;
  aktivní referenční GLB se přepne na sestavu. Neslučuje duplicitní příčky
  ani tepelné zóny. Originální materiály a vnitřní transformace se zachovají.

- Při pouze předpokládaném společném podlaží lze použít fit_scan_layout:
  anchor je již prohlédnutá poloha, moving_asset_ids obsahuje 1–2 další scany,
  floor_elevation_m a note uvedou skutečný původ a nejistotu výšky/patra.
  Deterministické hledání (seed 431) zkouší čtyři orientace a minimalizuje plochu
  mimo obrys plus párové překryvy. Ani nejlepší skóre není shoda fyzických bodů.
  Neskrývej zbylé překryvy; mohou znamenat společné části nebo špatné patro.
- fit_scan_to_exterior má volitelné reference_room_ids: může hledat například
  vůči skutečnému střednímu bloku, bez vymýšlení jeho nového obrysu. Odhad
  výšky horní podlahy odvozuj z existujícího doloženého/odhadnutého prvku,
  uveď jeho původ a nepřeváděj tento údaj na měření.



### Párování otvorů a správná strana vstupu (0.8.34)

- Po get_scan_assembly čti get_scan_openings: vrací skutečné pojmenované dveře
  a okna, jejich původní i umístěné středy, osy meshe, rozměry a zdrojové otisky.
  Předběžný fit obrysu může zaměnit předek a zadek budovy i po minimalizaci
  překryvů. Vstupy kontroluj proti skutečně prohlédnutému průčelí.
- fit_scan_openings přijme asset_id, floor_elevation_m, matches a note.
  Každá vazba má source_name, target={building_part_id} nebo
  target={asset_id,part_name}, a note s důvodem totožnosti fyzického otvoru.
  Pro navazující scan lze předat context_placements z již prohlédnutého návrhu,
  aniž by se projekt předčasně měnil. Sousednost nesmí vzniknout jen z blízkosti.
- Funkce zkouší čtyři orientace půdorysu, polohu podle středů otvorů, obrys
  a překryvy na témže patře. Osa otevřeného dveřního křídla nemusí být osou
  zárubně. Kontroluj odchylku středu, osy, šířky i výšky; měřítko se nemění.
  Fotografií odhadnutý exteriér se tím nestává zaměřením. Pokud nelze otvory
  jednoznačně identifikovat, označ přiřazení jako pracovní hypotézu.
- Do preview_scan_assembly předej přesnou vrácenou placement včetně
  opening_matches a tolerancí. Preview a apply znovu přečtou skutečné otvory
  a jejich aktuální polohy, kontrolují geometrické otisky a odmítnou porušené
  tolerance nebo více než 10 % párované podlahy mimo obrys. To rozlišuje
  dvě 180° varianty se stejným středem dveří, z nichž jedna míří ven z budovy.
  Neshodu neobcházej odstraněním vazby ani bezdůvodným zvětšením tolerancí.



### Tepelné místnosti a společné stavební/tepelné výplně z GLB (0.8.35)

1. Po sesazení GLB čti get_scan_thermal_schema. Každému scanu přiřaď skutečné
   nebo označené odhadnuté podlaží, výšku a note. Pořadí scans je výslovné
   vlastnictví překryvů na témže patře, nikoli další geometrické zarovnání.
2. preview_scan_thermal_model parameters odpovídá vrácenému schématu bez
   revision/preview_sha256. Použij photo_links jen pro skutečně prohlédnuté
   shodné otvory; photo_only_ids jen pro výplně doložené fotografií, které
   ve scanu nejsou přiřazené. Neurčená starší fotografická okna se nepřidávají
   podruhé. Odchylky poloh a rozměrů ponech jako odhady, nezmenšuj sklo kvůli fitu.
3. Funkce vytvoří místnosti z rovinné sítě skutečných stěn/dveří. Měřítko,
   originály a registrace zůstávají zachované. Výškové části jedné místnosti
   se zachovají ve složené zóně; neznámé stropy, otevřené hranice, odečtené
   překryvy a malé nepokryté fragmenty jsou v reportu. Nejsou automaticky
   potvrzeným tepelným režimem ani hotovým podkladem pro výpočet.
4. canonical_openings spojuje skutečný otvor v nové stavební stěně s ID
   analytického otvoru a vazbami na scan/foto. Před apply ověř jejich počet,
   physical_part_ids, thermal_opening_ids a skutečné vyříznutí stěny. Již
   přezkoumané vazby opening_matches mezi scany sloučí původ téhož otvoru.
   Nespárované vnitřní dveře ani nejasné fotografické protějšky se nezamlčují.
5. apply_scan_thermal_model se stejnými parameters a preview_sha256 uloží
   neschválený návrh, zachová původní stavební model pro reset a aktualizuje
   uložené okolí ze stejného mapového výřezu a registrace. Vnitřní sklo nemá
   vymyšlenou venkovní orientaci. Staré fasády/skla se nepřekrývají přes nové.
   get_thermal_zoning vrací popisky, běžné merge/unmerge dál funguje.
6. export_completed_building vrací odkazy na IFC, OBJ a replay ZIP. Replay ZIP
   znovu ověří převod originálů,
   společné otvory i případná ruční sloučení a uloží zdroje, recept a kód.
   Náhled ani úspěšný export nenahrazuje lidské schválení a roční výpočet.



## Schodiště a řetězení scanů (0.8.36)

1. Vstup může být 2–20 samostatných originálních GLB. Nahraj je přes
   upload_evidence do stejného projektu nebo vícenásobný výběr modelů v aplikaci.
   get_scan_assembly vrací také registration_graph: uzly, výslovné vazby
   stejných otvorů a samostatné skupiny. Shoda souřadnic, souběh podlah nebo
   propojený graf samy nepotvrzují fyzickou správnost ani správné patro.
2. Prohlédni všechny originály, urči měřítko, podlaží a kotevní scan.
   get_scan_openings → fit_scan_openings s vazbami na stejné dveře/okna již
   umístěného scanu; context_placements umožní řetězit ještě neuložený návrh.
   Jsou-li k dispozici tři nekolineární stejné fyzické body, použij místo
   odhadu control-points v preview_scan_assembly. fit_scan_to_exterior a
   fit_scan_layout poskytují pouze kandidáty, nikoli nalezené korespondence.
3. Zkontroluj fasády, směry vstupů, podlaží, rezidua a překryvy. Poté ulož
   apply_scan_assembly s přesným preview_sha256. Zápis sestavy sám neřeší
   duplicity konstrukcí, místnosti, společné výplně ani svislý přístup.
4. get_scan_thermal_schema → preview_scan_thermal_model →
   apply_scan_thermal_model vytvoří společné zóny a stavební/tepelné otvory.
   Při každé vícepodlažní budově proveď analyze_scan_stairs. Více pater znamená
   potřebu ověřit svislé propojení; neznamená automaticky vnitřní přímé schodiště.
   Může jít o více ramen, vnější přístup či rampu. Neurčené spojení musí zůstat
   viditelné jako missing_connections, ne jako vymyšlené stupně.
5. analyze_scan_stairs čte RoomPlan i všechny původní GLB v uložených polohách.
   Rozlišuje opakované horní vodorovné plochy stupňů (kandidát tread-mesh),
   pojmenovaný obal a hypotézu prostoru z výrazně vyšších stěn. Detektor má
   záměrně omezené výškové/plošné prahy a nepozná všechny rampy, točitá nebo
   hlučná schodiště. Žádná detekce není důkaz absence schodiště v budově.
6. get_scan_stair_schema vrátí kandidáty, skutečné podlahové úrovně a schéma.
   preview_scan_stairs přijímá stairs: asset_id, candidate_id, method,
   lower_story, upper_story, shape_basis, shape_note, placement_note, id, name.
   source-mesh vyžaduje skutečné rozpoznané stupně, nikoli obal. Přímý
   straight-estimate vyžaduje výslovné potvrzení tvaru člověkem/dokumentem,
   start/end XY v metrech, width_m a risers. Všechny neověřené rozměry,
   směr, výškové zasazení a konstrukční objem označ jako odhad.
7. create_upper_opening=true s konkrétním opening_note vyřízne pracovní
   vizuální otvor podle půdorysu ramene, ve stavební desce i barevném půdorysu.
   Není to měření hrany stropního otvoru. Stav thermal_status=unverified
   blokuje výpočet: proudění, tepelné sousedství, výškové napojení a skutečný
   stropní otvor se samotným zobrazením neověří ani automaticky neslučují.
8. apply_scan_stairs s čerstvou revizí a přesným preview_sha256 přegeneruje
   uložený recept, zachová originály, okna, případná ruční sloučení zón a
   registraci ČÚZK. stairs=[] je výslovný vratný reset odvozených ramen.
   export_completed_building zahrnuje schodiště v IFC/OBJ a nezávislý replay
   z původních GLB; shodná reprodukce neznamená zaměření nebo schválení.



## Jednotná obálka, interiér a okolí (0.8.37)

1. Po sesazení více scanů a vytvoření společných zón vždy prohlédni celý dům
   v režimu Okolí a stíny se všemi podlažími. Složená zóna zahrnuje všechny
   své původní členy; logické sloučení nesmí skrýt polovinu fyzické budovy.
   Stěny místností ukončené u pracovního stropu nejsou kompletní fasády.
2. read_evidence skutečných fotografií a get_source_coverage zkontrolují
   průčelí, boky, zadní a vyšší fasády. Chybějící pohledy zkus dohledat na webu;
   neúspěšný pokus ani obecný snímek jiné budovy se nevydává za ověření.
3. get_building_fusion_schema vrací skutečné schema a dostupné zdroje.
   Tento kompilátor vyžaduje již uložený metricky ukotvený document_recipe;
   nevytvoří rozměry samotným zadáním fotografie. Chybí-li recept, použij
   stávající dokumentový/veřejný rekonstrukční postup před jeho sjednocením.
4. preview_building_fusion přijímá envelope: photo_reviews s konkrétními
   prohlédnutými asset_id/observation/uncertainty, max_projection_m, note,
   internal_opening_ids, glazed_door_ids, sectional_door_ids, retain_detail_ids.
   collinear_tolerance_m (výchozí 0,005 m) sloučí téměř přímé vrcholy odvozené
   fasády, aby jeden otvor nerozdělil milimetrový zlom. Každou změnu zaznamená;
   původní obrys, scany a tepelné zóny zůstanou byte/geometricky zachované.
5. Obálka používá vnější obrys, výšky, střechy a vzhled prohlédnutých podkladů;
   okenní/dveřní rozměry a ID zůstávají ze scanu. Posuny mezi vnitřním a vnějším
   lícem se zapisují do assignments v metrech. Nepotvrzují tloušťku ani skladbu.
   Fotografií přiřazený otvor bez platného hostitele kompilátor odmítne.
   Staré fotografické výplně a rámy se nepřekrývají s novými.
6. Kontroluj celou obálku, napojení štítů/střech, počet a plochy skel,
   balkon/vrata, skutečné fotografie, záznam nevyřešených dveří a nejistoty.
   Pohled tepelných zón je označený vnitřní řez z původních skenovaných líců;
   physical_part_ids ukazují skutečné výplně jednotné vnější obálky.
7. apply_building_fusion s čerstvou revizí a přesným preview_sha256 uloží
   neschválený model, zachová schodiště i ruční sloučení a znovu naváže tentýž
   mapový výřez ČÚZK se stejnými kontrolními body a výškovým datem.
   get_building_fusion poskytuje společný přehled interiéru, exteriéru,
   zdrojů/posunů, sousedů/vegetace, počasí, půdy, dalších vlivů a nedořešených
   bodů. Jednotný vzhled neodemyká výpočet ani nepotvrzuje skryté fasády.
8. export_completed_building obsahuje skutečný IFC/OBJ a replay z původních
   GLB, metrického receptu a uložených foto pozorování. Ověř samostatné přehrání.



## Připomínky z procházky a opravy modelu (0.8.39)

1. Před opravou vždy čti get_model_feedback a get_project. Připomínka obsahuje
   bod/poloměr nebo ID místnosti/prvku, pohled, původní revizi a otisk geometrie.
   Jde o uživatelské tvrzení; není to samo o sobě měřený rozměr nebo schválení.
2. record_model_feedback uloží popsaný problém bez změny geometrie. Nezakládej
   vymyšlené připomínky. Pokud se model od označení změnil, znovu ověř místo.
3. Prohlédni relevantní read_evidence a skutečné schéma vhodného kompilátoru.
   U scanů navazují get_scan_openings/fit_scan_openings a preview/apply_scan_assembly,
   poté preview/apply_scan_thermal_model se zachovanými uloženými parameters
   (včetně schodů, envelope a sloučení). Pro samotnou obálku použij
   get_building_fusion_schema → preview_building_fusion → apply_building_fusion.
   U dokumentového modelu get_document_building_schema →
   preview_document_building → apply_document_building. Neprováděj přímé SQL
   zápisy, ad hoc přepis meshe ani změny originálů.
4. Každý apply musí odpovídat prohlédnutému preview, jeho skutečnému hashi
   a čerstvé revizi. Zachovej nesouvisející části modelu, scany a okolí.
   Neznámý rozměr, podlaží nebo topologii nehádej: review_model_feedback
   se status=needs-information a konkrétní otázkou ponechá problém viditelný.
5. Po kontrole skutečné změny použij review_model_feedback(status=resolved,
   applied_revision=skutečná revize změněné geometrie, note=co/proč). API odmítne
   označení za opravené bez odlišné uložené aktuální geometrie. To není lidské
   schválení výsledku. Bez zadání nespouštěj energetický výpočet.
6. V aplikaci Projít budovu → Označit problém → klik na povrch → rozsah a
   popis. Uložit a spustit AI opravu spouští skutečný lokální Codex CLI
   s omezeným MCP serverem pro vybraný projekt/připomínku; nikoli skrytou
   vision službu. Oprava je asynchronní a lze ji zastavit; historie zůstává.
   Bez dostupného/přihlášeného CLI je uložená připomínka dostupná pluginu
   přes get_model_feedback a připravené zadání lze vložit do Codexu ručně.



## Obloukový balkon a živá prostorová oprava (0.8.41)

- get_building_fusion_schema obsahuje envelope.curved_balconies. Každá položka
  uvádí existující zachované slab_id, handrail_id, post_ids, side_rail_ids,
  photo_asset_id, segments (16–96), shape_note a uncertainty. Všechny ID musí
  patřit původním visual_only detailům a zůstat v retain_detail_ids; fotografie
  musí být skutečně prohlédnutá a uvedená v photo_reviews.
- Funkce nahradí kvádrovou desku a madlo vepsaným půleliptickým obloukem;
  převezme stávající odhadnutou šířku, hloubku, výšku i průřezy. Původní tyče
  rozmístí po oblouku, přímé boční návraty nahradí konci oblouku. Nevytváří
  nové měření z fotografie. Počet tyčí a přesná křivka zůstávají odhady.
- Parametr je součástí skutečných preview_building_fusion/apply_building_fusion
  a nezávislého replay. Zachovej všechny ostatní parametry, scany, tepelné
  zóny, otvory, schodiště a registraci okolí. Needituj mesh nebo databázi ručně.



## Přezkum všech chyb modelu (0.8.42)

1. Před opravou čti get_project, get_model_diagnostics a get_reconstruction_report.
   Pokud audit dosud neexistuje, capture_model_diagnostics s čerstvou revizí
   zachytí všechna skutečná hlášení, otisky geometrie, zdrojů a validátoru.
   Existující výchozí audit nepřepisuj; zůstává stopou původních závad.
2. Projdi každé zachycené ID proti skutečným podkladům. U GLB používej
   get_scan_openings, analyze_scan_stairs a get_scan_thermal_schema; u fotografií
   read_evidence. Naměřená výška celé detekce není potvrzení reálné výšky dveří.
   Částečný rám ani blízkost otvorů neprokazuje totožnost. Fragment plochy,
   neznámý uzávěr nebo rozestup scanů neopravuj zvýšením tolerancí jen pro průchod.
3. Doloženou geometrii uprav přes existující preview/apply s přesným hashem
   a revizí. Zachovej všechny scany, obálku, zakřivený balkon, schody, výplně,
   zóny/sloučení i stejnou registraci okolí. Nezaměňuj opravu validátoru za
   změnu fyzické stavby. Blízké rohy nejsou protilehlé stěny a obsažený
   duplicitní úsek téže neověřené hranice je jedno hlášení.
4. review_model_diagnostics vyžaduje právě všechna původní ID a aktuální
   snapshot_id: corrected / estimated / missing / conflict, note, value,
   next_action a skutečné source_refs. estimated potřebuje výslovnou pracovní
   hodnotu, missing má null. corrected API povolí jen bez současného hlášení
   a se skutečnou změnou geometrie nebo validátoru; druh opravy uloží do proof.
   Žádné označení odhadu, chybějící informace nebo rozporu neodemyká výpočet.
   source_refs u GLB používá page=1 jako odkaz na celý asset, nikoli stránku výkresu.
5. Aktualizuj i record_reconstruction_review včetně všech zachovaných položek:
   staré tvrzení „chybí interiér“ po dodání scanů nebo „obdélníkový balkon“ po
   doložené opravě nesmí zůstat současným závěrem. Odkazuj na aktuální ID dílů
   a zón; nepřidávej staré odstraněné ID z fotografické aproximace.
6. get_model_diagnostics znovu ověří aktuálnost a případná nová hlášení mimo
   původní audit. Změna zdroje, geometrie či validátoru vyžaduje přezkum znovu.
   export_completed_building zahrnuje model-diagnostics.json do replay ZIP.
   Ověř nezávislé přehrání a skutečný zbývající počet chyb. Neschvaluj model
   ani nespouštěj simulaci bez výslovného zadání.

## Částečné GLB scany jedné budovy

Více originálů lze nahrát společně. Prohlédni get_scan_assembly a řiď se
částí „Více GLB scanů jedné budovy“ ve skillu rebuild-local. Lokální pozice
GLB nejsou georeference. fit_scan_to_exterior vrací pouze nejednoznačné
návrhy; nezakládá společnou soustavu ani znalost pater. Použij skutečné
korespondence nebo výslovně přiznané odhady přes preview_scan_assembly a
apply_scan_assembly. Nezařazené scany se nesmějí vydávat za spojenou budovu.
Původní exteriér a analytické místnosti se při vizuálním spojení nemění.



## Přenos opraveného gbXML do skutečných tepelných zón

Samostatný prohlížeč nebo nahrané referenční GLB nemění `thermal_zones`.
Pokud uživatel žádá přenos existujícího exportu, použij
`get_gbxml_thermal_schema` → `preview_gbxml_thermal_zones` → prohlídnutí
uzavřených 3D obálek, prostorů, dveří, příček a vazeb na skutečné střešní díly
→ `apply_gbxml_thermal_zones` s přesným hashem náhledu a revizí.
Zdrojový soubor/hash, ENU převod vůči uložené registraci a hash vnější obálky
musí být konkrétní; nenatáčej model dvakrát. Příčky měň pouze podle skutečného
zadání a referenční výšky odkazuj na existující střešní díly, nikoli nové odhady.
Přenášej skutečné skořepiny včetně šikmého prostoru pod schody; ohraničující
půdorys/výška v `Room` není jejich náhradní hranol. Originální scany, obálka,
okolí, podklady a historie zůstávají zachované. Po uložení ověř skutečná
`thermal_zones` a `zoning.gbxml_geometry`, odpovídající stažené gbXML a přímo
režim „Tepelné zóny“ v hlavním RE:BUILD. Import je geometrický pracovní návrh;
nevytváří výpočtové přijetí, neznámé materiály ani lidské schválení.
