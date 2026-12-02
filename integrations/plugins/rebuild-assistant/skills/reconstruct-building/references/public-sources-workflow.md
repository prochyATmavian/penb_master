# Budova z veřejných podkladů

Tato větev je ověřená pro pracovní vnější model, nikoli automatické zaměření,
úplný interiér nebo kalibraci spotřeby. Agent dohledává a interpretuje skutečné
zdroje; funkce přebírají metrickou geometrii, fitují rastr, kontrolují úplnost
záznamů a sestavují uložená rozhodnutí. Nevyžaduje se scan ani placená služba.

## Kontrola fotografií a dohledání chybějících pohledů

Tato společná část je **povinná při každé modelaci**, nejen při vytváření domu
z veřejných geodat. Platí pro výkresy, IFC, RoomPlan i doplňování existujícího
modelu. Nevyžaduje přegenerovat metrickou geometrii geodatovou větví níže.

1. Načti stávající podklady a `get_source_coverage`, prohlédni skutečné snímky
   přes `read_evidence`. Přiřaď fotografické pohledy ke všem stranám, dvorům
   a odhaleným vyšším částem, včetně všech výškových úrovní. Před vznikem
   obrysu veď pracovní seznam stran a později jej spáruj s vrácenými face_id.
   Čtyři názvy světových stran samy nedokládají pokrytí nepravidelné budovy.
   Výkres, IFC, scan, ortofoto ani `complete_opening_inventory=true` nejsou
   samy důkazem úplného fotografického pokrytí.
2. **Žádné dodané fotografie nebo neúplné fotografické pokrytí kterékoli
   fasády → agent sám povinně zkusí dohledat chybějící snímky na internetu.**
   Nesmí pouze doporučit uživateli dodat fotky ani čekat na další zadání.
   Využij známou adresu, obec, polohu, parcelu či provozovatele. Při nejasné
   identitě nejprve využij podklady a mapu; neřešitelnou nejednoznačnost
   upřesni konkrétní otázkou a zatím pokračuj v nezávislé práci. Výslovný
   zákaz internetu má přednost; ulož jej jako omezení kroku.
3. Hledej dostupným webovým vyhledáváním i vyhledáváním obrázků. Kombinuj
   přesnou identitu s galerií, zadní/boční fasádou, rekonstrukcí či akcí.
   Projdi relevantní web vlastníka/provozovatele, obce a organizace, veřejné
   reportáže a galerie místních akcí. U veřejných budov jsou užitečné také
   školní návštěvy a obecní či spolkové akce s fasádou v pozadí. Mapové
   fotografie/pohledy použij podle jejich dostupnosti a podmínek, nikoli
   získáváním skrytých 3D dlaždic. Veřejný odkaz sám neopravňuje k přístupu
   do neveřejného alba nebo použití přihlášeného účtu bez příslušného svolení.
4. **Ověř každý použitý snímek:** dolož adresu či mapovou polohu a současně
   srovnej viditelné znaky s ověřenými podklady (obrys, střecha, uspořádání
   otvorů, sousední objekty nebo terén). Název galerie ani výsledek hledání
   sám nestačí. Rozporného či neurčitého kandidáta nepoužij ke geometrii;
   uchovej důvod odmítnutí. Rozliš datum pořízení, zveřejnění a získání;
   starý snímek nepotvrzuje dnešní stav. Různé záběry téhož okna nezapočítej
   dvakrát a členění rámu nezaměňuj za samostatné stavební otvory.
5. Použité a dostupné snímky ulož přes `upload_evidence`, potom prohlédni
   `read_evidence` a přiřaď k částem modelu. Zachovej veřejnou URL, vydavatele,
   podmínky použití, známé datum pořízení a datum získání, identity_basis
   a konkrétní pozorování. U výřezu bez osob uchovej v source.note také
   původní URL, rozměr originálu a souřadnice výřezu, jsou-li dostupné;
   chybějící údaje přiznej. Nedostupný originál ani samotný náhled z hledání
   nevydávej za prohlédnutý a uložený důkaz. Respektuj pravidla použitého
   nástroje pro získání médií; neobcházej omezení zobrazení stahováním.
6. Zapiš opakovatelný výsledek: v tématu openings přes
   `record_reconstruction_review` uveď hledané strany, skutečné dotazy,
   datum, prověřené zdroje a výsledek (nalezeno / nedohledáno / nedostupné /
   neověřená identita / výslovně zakázáno). Zachovej ostatní položky review.
   Přes `record_source_coverage` ulož všechny zachované zdroje a pokrytí;
   source.note obsahuje konkrétní využití, odmítnutí nebo výsledek hledání.
   Nenalezený snímek nezakládej jako smyšlený zdroj. Zbývající chybějící
   pohledy a nelokalizovaná okna patří do known_gaps a next_action fasády.
   Úspěšně vyřešené hledání samo není known_gap. Části, které nejsou
   samostatným face_id, popiš v review; nevymýšlej identifikátory.
7. Před předáním zopakuj kontrolu pokrytí aktuální geometrie. Nově odhalená
   část spouští cílené dohledání; stejné neúspěšné hledání během jedné práce
   bez nového vodítka neopakuj. Povinný je skutečný zaznamenaný pokus,
   nikoli záruka veřejných fotografií. Neúspěch neblokuje nezávislou modelaci;
   neviděné části zůstávají neznámé, nikoli bez oken. `current=true` znamená
   aktuální záznam, nikoli úplné pokrytí nebo ověřenou přesnost.

## Který zdroj co dokládá

| Zdroj | Relevantní použití | Co z něj samotného neplyne |
|---|---|---|
| ČÚZK RÚIAN / INSPIRE Buildings | Identita, parcela, vnější metrický polygon, poloha a měřítko | Vnitřní dispozice, přesah střechy, výšky pater a materiály |
| Georeferencované ortofoto ČÚZK | Vzájemná poloha střech a částí, okolí, půdorysný kontext | Přesné fasádní otvory, skryté části, měřítko z náhledu bez georeference |
| ČÚZK DMP | Výšky povrchu, odhad rovin/sklonů/hřebene, členění střech | Typ střechy bez prohlídky, skladby, vnitřní výšky; stromy a zařízení mohou být odlehlé vzorky |
| ČÚZK DMR 5G | Terén, svah, pracovní Bpv otevřené plochy | Zaměřený práh/podlaha, hloubka základů, zeminový kontakt celé stěny nebo teplota pod deskou |
| Fotografie vlastníka, obce, sboru, školních návštěv a skutečných akcí u objektu | Existence a typ otvorů, průčelí, balkon, rámy, fasádní vzhled, kontrola štítu a terénu po ověření identity | Přesné rozměry bez kotvy, neviditelné strany, U, dnešní stav ze starého snímku |
| Aktuální půdorys / IFC / scan | Dispozice, měřítko, příčky, otvory a úrovně podle rozsahu podkladu | Současnost bez ověření, režimy vytápění ani správná energetická klasifikace |
| Zpravodaj, obecní zpráva, PENB, dotační dokument | Identita, historie změn, doložený stav a konkrétně uvedené technické údaje | Realizace plánovaného opatření nebo metrická geometrie, která v dokumentu není |

Oficiální služby: RÚIAN `https://vdp.cuzk.gov.cz/`, budovy
`https://services.cuzk.gov.cz/wfs/inspire-bu-wfs.asp`, DMP
`https://ags.cuzk.gov.cz/arcgis2/rest/services/dmp/ImageServer`, DMR 5G
`https://ags.cuzk.gov.cz/arcgis2/rest/services/dmr5g/ImageServer`.
Konkrétní URL, odpovědi a metadata používá existující `load_map_context`.
Mapy.com / jiné mapové prohlížeče mohou být vizuální vodítko; nepřebírej jejich
3D mesh nebo fotografie bez ověřeného zdroje a podmínek použití. Přednost má
licencovaný metrický vstup. Licence ČÚZK nepřelicencovává fotografie obce.

## Opakovatelná posloupnost

1. Ověř objekt podle obce/okresu, čísla, parcely, polohy a skutečného průčelí.
   Shodný název sboru nestačí. Hledej i obecní galerie, hody, slavnostní předání,
   dětské akce a veřejné dokumenty; fasáda bývá v pozadí snímku. Vyhledávání na
   webu provádí agent dostupným vyhledávacím nástrojem, nikoli skrytý crawler.
   Originály skutečně použité pro model zachovej přes `upload_evidence` a
   prohlédni `read_evidence`. Nefotografické obrázky nesmí nahrazovat důkaz.
2. `search_building_location` → `load_map_context` → dokončený `get_job` →
   skutečné polygony bundle a ortofoto. Vyber doložený target_id. Novou budovu
   modeluj v samostatném projektu, stávající podklady nepřepisuj.
3. `get_public_building_schema` → `inspect_public_building_data`. Vrací přesný
   polygon, případné dvory/vynechané části, místní metrický rám, původní
   souřadnice, velikost rastru a hashe. Ponech měřítko 1; rám není kamera ani
   geodeticky ověřený sever. U výkresů dál použij kalibrační kotvy původní větve.
4. Agent podle ortofota, fotografií a případného scanu výslovně určí střešní
   oblasti a typy. `fit_public_roof` dostane region, flat/gable a směr hřebene.
   Čte skutečné buňky DMP, odečte okraj, vrací vzorky, odlehlé hodnoty, obě
   šikminy, hřeben a rezidua. Nejde o automatickou klasifikaci. Nedostatek dat,
   jednostranné sedlo či nestabilní fit neobcházej vložením smyšlené střechy.
   Plochá náhrada vyžaduje výslovnou volbu; neznámý/nepodporovaný tvar zůstane
   `none`. Symetrie a vodorovný hřeben jsou omezení kompilátoru, nikoli měření.
5. `preview_public_building` přijme adresu/datum, originální outline_reference,
   posouzené regiony, ground_sample_local mimo všechny budovy,
   floor_above_ground_m a ground_note s původem a nejistotou. Nulový rozdíl
   podlahy a terénu je pracovní předpoklad. Funkce zachová skutečný obrys,
   ohlídá pokrytí celé budovy, načte výšky, sestaví dokumentový recept a
   zarovná reálné okolí. Nevyplňuje dvory a neodstraňuje křídla. Zkontroluj
   návrh a použij `apply_public_building` se stejnými parametry a čerstvou revizí.
   Existující model lze pouze prohlédnout/fitovat, aniž by se přepsal.
6. Fotografie přiřaď ke konkrétním částem. Ve **celém** dokumentovém receptu
   doplň prokázané otvory (`openings`, skutečné výřezy stěn), barevnost se
   samostatnými `color_reference` / `roof_color_reference` a případně
   `visual_details` (balkon, rámy, madla). Jsou to uzavřené natočené kvádry s
   odkazy na skutečné fotky; nevytvářejí místnosti ani energetické hranice.
   Uveď zjednodušené zakřivení a předpokládané hloubky. Barevnost neprokazuje
   tepelnou skladbu. `preview_document_building` → kontrola →
   `apply_document_building`; poté obnov původní mapové kotvy beze změny měřítka.
7. `get_source_coverage` vrátí skutečné úseky vnějšího obrysu. Pomocí
   `record_source_coverage` ulož původ všech použitých zdrojů, datum pořízení
   oddělené od získání, licenci každého zdroje, důvod shody objektu a pokrytí
   **všech** stran ve všech viditelných výškových úrovních. Registry mohou
   uchovat i odmítnuté kandidáty s důvodem. Žádná URL se tím nestahuje.
8. Každá fasáda dostane full/partial/occluded/unseen a seznam otvorů
   complete/partial/unknown. Zakrytý/částečný záběr nesmí potvrdit úplnost.
   Ortofoto, DMP ani textová zpráva nepotvrzují absenci oken. Nezapsané strany
   automaticky zůstávají neznámé. Uživatelem hlášená, ale nelokalizovaná okna
   zapiš do known_gaps; nevymýšlej jejich polohu. `complete_opening_inventory`
   musí zůstat false. Úspěšná kompilace nebo hezké průčelí tuto kontrolu nenahrazují.
9. Aktualizuj devět témat `record_reconstruction_review` i sedm vnějších
   podmínek. Zdrojová shoda a reziduum registrace nejsou nezávislá přesnost.
   Rozmezí typu ±0,3 m je přiznaný pracovní scénář, ne garantovaná/statistická
   chyba. Při rozporu názvu galerie a zachyceného plakátu zapiš oba údaje.
   Nepřenášej historický vzhled automaticky na dnešek ani plánovanou FVE do modelu.
10. Ukaž model i relevantní pixely, půdorys a okolí. Předej IFC/OBJ, přehled
    původu/pokrytí a replay; uložený recept je přehratelný bez další AI inference.
    Nová geodatová větev uchovává také surové mapové rastry a parametry fitu.
    Shoda replay potvrzuje opakovatelnost, nikoli přesnost skutečné budovy.

## Rozdělení práce

**Agent:** hledání, identita/datum, prohlídka pixelů, výběr oblastí a typů,
výklad otvorů a rozporů, formulace nejistot a konkrétních otázek.

**Funkce:** hash originálů, souřadnice/měřítko, vzorkování a numerický fit,
kompilace skutečných otvorů/dílů, revize, registrace okolí, nezapsané fasády,
zneplatnění zastaralého hodnocení a přehratelné exporty. Nehádají skrytá okna
a nemohou potvrdit správnost vizuální interpretace.
