# PENB master

[Webová aplikace PENB master](penb-master/README.md) nabízí ruční zadání i zpracování dokumentace pomocí AI. Využívá výpočtové jádro v `backend/` a samostatné místní úložiště.

[Postup pro beta testery](penb-master/README.md#beta-test-na-penbsuniocz) popisuje instalaci pluginu PENBMaster do Codexu a zpracování přiložené dokumentace BD Třeboňská 672.

```sh
./setup.sh
./penb-master/start.sh
```

Aplikace je dostupná na [127.0.0.1:8788](http://127.0.0.1:8788). Původní aplikaci RE:BUILD lze nadále spustit příkazem `./start.sh`.

# RE:BUILD — lokální MVP

> Git historie začíná tematickým importem 2. 12. 2026; původ a rozsah popisuje [REPOSITORY_IMPORT.md](REPOSITORY_IMPORT.md).


Samostatný prototyp pro ověření konceptu: IFC / RoomPlan + dokumenty a fotografie → upravitelný model → skutečné roční EnergyPlus → porovnání opatření. Web je na **http://127.0.0.1:8765**. Není napojen na databázi SUNIO a nemění jeho aplikaci ani služby.

## Spuštění

```sh
./setup.sh   # pouze při prvním nastavení nebo změně závislostí
./start.sh
```

Python 3.10+, Node.js a npm. Závislosti jsou lokální v `.venv` a `node_modules`; browser používá lokální Vue/Three.js z `web/vendor`, žádný CDN. Příkaz `npm run build` obnoví tyto soubory. Server poslouchá pouze na loopbacku; origin a host jsou kontrolované.

Na tomto počítači se používá existující nativní EnergyPlus 26.1 a český EPW katalog v `/Users/prochy/SUNIO/sunio-ems-monorepo/runtime`, pouze ke čtení. Jinde nastavte:

```sh
export ENERGYPLUS_BIN=/absolutni/cesta/energyplus
export WEATHER_DIR=/absolutni/cesta/k/ceskym/epw
./start.sh
```

Exportér nyní vyžaduje **EnergyPlus 26.1**. Počasí se vybírá explicitně z dostupného katalogu; výchozí demo používá Brno-Tuřany. Běh kopíruje EPW do neměnného výpočetního snapshotu; varianty sdílejí stejné počasí.

## Citlivost jako součást každého modelu

Po úspěšné autorizované roční simulaci standardně naváže citlivost vstupů (`settings.sensitivity_auto=true`). Pro již dokončený výpočet ji lze spustit samostatně. Ve **03 Porovnání opatření → Citlivost vstupních údajů** jsou pracovní rozmezí, vliv na potřebu tepla/chladu, pořadí a navazující doporučení. Nastavení ve formuláři je volitelné; Codex může údaje převzít z rozhovoru přes MCP.

Každý krajní scénář je plný nativní roční EnergyPlus v původním 15minutovém kroku, se stejným EPW a všemi původními stínicími objekty. Reference musí mít totožný epJSON a počasí; kontrolují se skutečné SQL i diagnostiky. Výsledky se znovu používají podle hashů fyzikálního vstupu, počasí a solveru. Samostatné případy běží v omezené souběžnosti; uzavřený projekt, originály a schválení se nemění.

Podklad může být `unknown`, `estimated`, `unavailable` nebo `provided`. Nedostupný dokument není blokace: ponechá se odůvodněné rozmezí a agent jej nesmí opakovaně požadovat. Upřesnění modelu či rozsahů označí staré pořadí jako zastaralé. Změna samotné dostupnosti nemusí vyvolat nové nativní výpočty, pokud už stejné případy existují.

Jde o první jednofaktorovou etapu (OAT), nikoli globální analýzu interakcí či společný interval pravděpodobnosti. Pořadí závisí na pracovních rozsazích. Sezónní teploty základů při změnách konstrukcí/provozu zůstávají fixované; ±2 °C je samostatný scénář chyby styčné hranice, ne místní měření. Významné vazby podlaha–zemina vyžadují navazující spřažené ověření. Geometrie, mosty, časové rozvrhy, akumulace a další neprověřené parametry nejsou tímto screeningem kvantifikované. Kotel/podlahovka, TUV a FVE zůstávají mimo Ideal Loads model.

API: `GET /api/projects/{id}/sensitivity`, `POST /sensitivity/configure` (revision, parameters s key/low/high/availability/note, volitelně include_variants/auto), `POST /sensitivity/run` (revision, source_job_id, acknowledge_test_assumptions=true) a `GET /sensitivity/package?job_id=...`. Standardně se prověřuje stávající dům; `include_variants=true` přidá všechna opatření. ZIP uchovává přesný snapshot, rozmezí, nativní vstupy/SQL/diagnostiky, EPW, zdrojový kód v okamžiku spuštění, SHA-256 manifest a `scripts/replay_sensitivity.py` pro opakování mimo aplikaci.

## Vlastní budova: kam nahrát podklady

Otevřete **01 Podklady budovy**. Tři hlavní nahrávací plochy jsou přímo na této obrazovce:

1. **Nahrát model budovy** — IFC nebo RoomPlan JSON. IFC se automaticky analyzuje přes IfcOpenShell a vytvoří se 3D náhled skutečných stavebních prvků. Vyberte podlaží a klikněte **Vytvořit 3D energetický model**. RoomPlan rovnou vytvoří editovatelné prostory. GLB/OBJ/PLY jsou vizuální reference, samy nepředstavují energetické zóny.
2. **Nahrát dokumenty a půdorysy** — PDF, DOCX, TXT, MD a JPG/PNG/WebP/HEIC/HEIF. PDF má stránkovaný obrazový náhled a extrakci textu; DOCX a texty čitelný text. Obrázky půdorysů patří mezi dokumentaci, aby se neposílaly do fotogrammetrie.
3. **Nahrát fotografie budovy** — JPG, PNG, WebP, HEIC a HEIF. Fotografie zůstávají v galerii vedle modelu a dají se otevřít ve velkém náhledu. Originály a SHA-256 jsou zachované.

**+ Nový** vytváří prázdný projekt pro vaši budovu, nikoli další ukázkový dům. Po nahrání lze Codexu zadat „Projdi podklady mé budovy, vytvoř / oprav 3D model a ukaž mi ho ke kontrole“. Tlačítko **Zpracovat podklady s Codexem** připraví prompt se správným projektem; neposílá samo zprávu ani nespouští samostatný LLM. MCP `read_evidence` skutečně předává agentovi obrazová data fotografií a PDF stran i extrahovaný text. Agent může uložit doložený návrh s odkazy na zdroje přes `apply_evidence_draft`; samotné nahrání PDF/fotek není automatický Scan-to-BIM.

IFC energetické zóny se odvozují z **IfcSpace** vybraného podlaží (IFC2X3 / IFC4 podle podpory IfcOpenShell). Geometrie se převádí do metrů a lokálního počátku společného pro náhled i prostory. Okna/dveře se přiřazují ke stěnám podle geometrie; neúspěšná přiřazení a nepřevedené prvky se hlásí. IFC bez IfcSpace lze zobrazit, ale zóny je nutné dodat z RoomPlan nebo návrhem z doložených plánů. Neúplné podlaží se automaticky nepřebírá. Materiály/U nejsou automaticky převzaté z IFC. Originální IFC může zobrazovat celou budovu, zatímco výpočetní model obsahuje pouze zvolené podlaží.

Limity IFC importu: nejvýše 2000 prvků/prostorů, 500 000 trojúhelníků a 120 sekund průběžného zpracování; modely s komplikovanou geometrií vyžadují zjednodušený výřez. Energetický model podporuje 1–20 zón, rovné podlahy a stropy stejné výšky v rámci úrovně, půdorysy bez atrií a skládané úrovně se shodnými protějšími půdorysy. Mezery odpovídající tloušťce příček se zachovají a validace je označí k opravě analytických návazností; nejsou tiše sloučené. Surový IFC zůstává beze změny.

## První zkouška výpočtu

### Skutečný párový test rekonstrukce: Graham Hall

V záložce **Podklady budovy → Otevřít testovací budovu** je nyní skutečný [dataset COLMAP Graham Hall](https://colmap.github.io/datasets.html). [Výzkum ETH](https://cvg.ethz.ch/research/indoor_outdoor_3D_reconstruction_alignment) jej používá pro spojování interiéru a exteriéru stejné budovy. Lokální balíček má **139 287 bodů interiéru, 48 originálních venkovních fotografií a 6 kontrolních fotografií interiéru**. Interiér je řídké SfM mračno, nikoli LiDAR mesh, IFC ani RoomPlan. Nejde o ručně vymodelovaný testovací dům.

**Rekonstruovat exteriér a spojit s interiérem** skutečně počítá SIFT příznaky, shody a triangulaci v CPU COLMAP. Worker čte pouze fotografie, jejich publikované polohy/kalibrace a vstupní interiérové mračno; nečte publikované exteriérové 3D body ani původní feature tracks. Výstup je nové bodové mračno exteriéru a společné mračno s interiérem. V náhledu lze jednotlivé části přepínat.

Je to **kalibrovaný benchmark**: společné souřadnice a polohy kamer dodal dataset. Není to ověření automatického zarovnání libovolného RoomPlanu/IFC s neznámými fotografiemi. Měřítko SfM není doloženo v metrech; uzavřená obálka a tepelné zóny nejsou odvozené, takže test nemá energetické výsledky. Reprojekční chyba v pixelech hodnotí shodu s fotografiemi, nikoli rozměrovou přesnost nebo úplnost domu.

Příprava na novém počítači (z veřejného děleného archivu se stáhnou pouze potřebné členy, nikoli celých cca 12 GB):

```sh
.venv/bin/python -m pip install -r requirements-photogrammetry.txt
.venv/bin/python scripts/fetch_colmap_benchmark.py
.venv/bin/python scripts/prepare_graham.py
./start.sh
```

Stažené originály jsou v `data/benchmarks/graham-hall`, vstupní manifest v `fixture/manifest.json`, odvozené body interiéru v `fixture/interior.ply`. Každý stažený člen se ověří ZIP CRC, originály v projektu mají SHA-256. Publikovaný celý model zůstává mimo vstupy workeru. Výpočty, logy, databáze nových shod a nový COLMAP model jsou v `data/benchmark-runs/{job_id}`. Po importu se tento skutečný test otevírá jako výchozí na `/`; explicitní odkazy na ostatní projekty zůstávají funkční. API: `GET /api/benchmarks`, `POST /api/benchmarks/graham-hall`, `POST /api/projects/{id}/benchmark/reconstruct` s aktuální `revision`.

1. Samostatný dům se třemi místnostmi a plochou 70 m² je **syntetická ukázka výpočtu**, nikoli rekonstrukce skutečné budovy. Projekt „Ověření importu IFC · syntetický test“ dokládá nahrání, analýzu a převod testovacího IFC; jeho obrazový/textový podklad je také jasně označený jako test.
2. V **02 Model budovy** otáčejte 3D modelem, vyberte místnost, zkontrolujte okna, výšku a půdorys. IFC má samostatný přepínač **Originální IFC**. Vpravo jsou upravitelné energetické parametry a předpoklady.
3. V „Opatření“ upravte izolaci fasády/střechy, Uw oken nebo snížení teploty. Varianty mění výhradně uvedené parametry.
4. Uložte změny, potvrďte geometrii a pracovní předpoklady a spusťte porovnání. Jde o skutečné roční běhy EnergyPlus, nikoli odhad jazykového modelu.
5. V **03 Porovnání opatření** jsou roční a měsíční potřeby tepla/chladu, rozdíly, verze solveru a diagnostika. ZIP obsahuje přesný vypočtený model, IFC, epJSON, EPW, SQL, diagnostiky, výsledky, původní podklady a pracovní předpoklady.

Import RoomPlan lze otestovat souborem `samples/demo-roomplan.json`: jde o **syntetickou fixture** ve tvaru nativního RoomPlan. Místnosti musí sdílet souřadnicový systém a každá musí mít jeden vodorovný podlahový polygon a stěny. Import zachová původní JSON beze změny, vytvoří novou revizi a nahradí analytickou geometrii. Apple Y-up se převádí na pravotočivý Z-up: `(x, y, z) → (x, -z, y)`.

## Dronový exteriér

Lze nahrát OBJ/PLY (Z-up) nebo soběstačný GLB (standardně Y-up) a porovnat ho se stavebním modelem. Originální soubory zůstávají uložené s SHA-256. Exteriér slouží k vizuální kontrole; jeho stínění není v tomto MVP v energetickém modelu.

Pro skutečné zpracování fotografií je připravené napojení na samostatný NodeODM:

```sh
docker compose -f compose.photogrammetry.yml up -d
```

Používá port **3007**, aby nekolidoval s lokálními službami SUNIO. Image se stahuje až tímto příkazem, může být velký; jeho výpočetní výkon a podporu architektury je nutné ověřit na hostiteli. Výchozí image je upstream `latest`; po ověření konkrétního datasetu připněte digest. Alternativní důvěryhodný vlastní NodeODM nastavte proměnnou `NODEODM_URL` před startem.

Po nahrání minimálně osmi fotografií lze spustit skutečnou fotogrammetrii. Výsledek se importuje jako exteriérový OBJ; textura zatím není vykreslovaná. Není-li služba dostupná nebo selže, aplikace ukáže chybu a **nevyrábí náhradní geometrii**.

Zarovnání používá nejméně tři společné nekolineární kontrolní body, měřítko, vodorovné natočení a posun; reportuje RMSE. Body zadávejte v metrech XYZ Z-up (u GLB po převodu z Y-up). Nespárujte vnitřní a vnější líc stěny: jejich rozdíl může být skutečná tloušťka konstrukce. Automatická sémantická rekonstrukce exteriéru do BIM a automatické sloučení se skenem interiéru zatím nejsou implementované.

Pro zkoušku překrytí slouží `samples/synthetic-demo-exterior.obj` a `samples/demo-control-points.json`. Jde o jasně označený syntetický kvádr s uměle posunutými a natočenými souřadnicemi, nikoli sken. V předaném demo projektu už je nahraný a zarovnaný. Přepínače Stavební model / Překrytí / Exteriér umožňují ověřit oba podklady.

## API, MCP a Codex

API dokumentace: http://127.0.0.1:8765/docs. Návod k MCP a skillu: [integrations/README.md](integrations/README.md). Veškeré změny z webu i MCP procházejí stejnou validací, revizemi a kontrolou schválení. V souběhu se používá očekávaná revize; konflikt vrací 409. Žádné nástroje nespouštějí libovolné shellové příkazy.

MCP běží jako stdio bridge a nevyžaduje API klíč k LLM. Inteligentním agentem je Codex; web sám neobsahuje vlastní LLM chat. Změny z Codexu se automaticky promítají do otevřeného webu.

## Rozsah a interpretace

- Skládaná podlaží se shodnými protějšími půdorysy, rovné vodorovné podlahy/stropy, stejná výška zón v rámci úrovně a plochá střecha. Místnosti jsou vytápěné zóny; společné stěny se dělí podle skutečných návazností.
- Stěny a stropy jsou odvozené z půdorysu. Nejde o automatické plnohodnotné Scan-to-BIM; kontrola proti původním podkladům je nutná. Mezery a překryvy blokují schválení.
- Otvory na společné stěně dostanou analytickou protější stranu. IFC exportuje jeden fyzický otvor; původní měřená data se nemění.
- `IdealLoadsAirSystem` počítá **potřebu tepla a chladu**, nikoli odběr elektřiny, paliva či cenu. Kotel, tepelné čerpadlo, TUV, rekuperace a detailní provozní harmonogramy nejsou modelované.
- Tepelná akumulace je ekvivalentní homogenní skladba; výchozí U, solární faktor, větrání, zisky a teplota zeminy jsou explicitní pracovní předpoklady. Model není kalibrovaný proti reálným spotřebám.
- Vnější stínění, tepelné mosty a přesná skladba obálky nejsou součástí této verze. Export IFC obsahuje prostory, stavební prvky, hostované otvory a metadata původu.
- Běhy se ukládají do `data/runs`, podklady do `data/evidence`, revize a stav úloh do SQLite. Restart označí nedokončenou úlohu jako přerušenou; znovu lze spustit výpočet bez opakování importu. Běhy jsou omezené na 180 sekund na variantu, nejvýše 20 místností a 8 variant.

## Ověření

```sh
.venv/bin/python -m pytest -q
npm test
.venv/bin/python scripts/check_mcp.py  # vyžaduje spuštěný ./start.sh
```

43 testů ověřuje prázdné projekty, originály dokumentů/fotografií a jejich náhledy, skutečný IFC import včetně milimetrů a souborů bez prostorů, návrhy s odkazy na zdroje, geometrii, sdílené konstrukce a otvory, zachování originálů, konflikty revizí, schválení, import RoomPlan, IFC export a skutečné roční EnergyPlus se stejným počasím a nezměněnou geometrií mezi variantami. Test ročního výpočtu se explicitně přeskočí, pokud EnergyPlus nebo počasí nejsou nainstalované.

Technický podklad pro IFC import: [IfcOpenShell geometry processing](https://docs.ifcopenshell.org/ifcopenshell-python/geometry_processing.html), [geometry units/settings](https://docs.ifcopenshell.org/ifcopenshell/geometry_settings.html).

## Vícepodlažní RoomPlan a test skutečného skenu

Import přijímá nativní CapturedStructure s `rooms`, společnými souřadnicemi a `story`. Zachovává i naměřené výšky mimo výpočetní profil (např. 1,897 m) jako neschválený 3D návrh. Geometrická validace samostatně hlásí rozdílná podlaží, výšky, nesedící otvory a návaznosti. Nejde o neplatný JSON. Přepínač „Zobrazit úroveň skenu“ filtruje pouze náhled; nemění rozsah energetického modelu ani jeho schválení.

Nahraný `Home – Oct 10.json` obsahuje 11 prostorů na 3 úrovních. Jeho import je ověřený; naměřené různé výšky, otvory a složité návaznosti tohoto skenu stále vyžadují opravu. Podpora jednoduchých skládaných podlaží jej automaticky neopravuje. `backend/glb_structure.py` slouží k diagnostice pojmenovaných GLB podlah a stěn; nevymýšlí chybějící podlahy ani nejasné schodišťové výšky. GLB náhled vynechá trojúhelníky s neplatnými souřadnicemi, zachová originál a oznámí počet.

## Graham Hall: uzavřený tepelný model a celý průchod do EnergyPlus

V Podkladech lze po skutečné fotogrammetrii zvolit **Vytvořit uzavřený model a tepelné zóny**. `backend/thermal_reconstruction.py` fituje podlahovou/stropní rovinu interiéru (RANSAC + SVD), dominantní ortogonální směry fasád a jejich vnější rozteče ze skutečných bodů. Nepravidelnosti a chybějící části regularizuje na **kvádrovou tepelnou obálku**; nezískává detailní historickou architekturu ani skutečné vnitřní příčky.

Měřítko je **předpokládané**: zvolená výška sálu 5,0 m / odvozená relativní výška mezi podlahou a stropem. Výchozí fit dává přibližně 43,25 × 17,31 × 9,40 m. Horní úroveň a plochá střecha jsou zjednodušení; 97. percentil výšky exteriéru poskytuje jejich horní mez, nikoli přesně zaměřenou střešní rovinu. Portikus, terasy a okolí jsou vynechané z vytápěné obálky. Výška a podíl prosklení mají upravitelné testovací vstupy.

Tepelné členění má dvě úrovně a na každé 4 obvodové zóny + jádro, celkem 10 zón. Podíl prosklení 25 % je agregovaný pracovní předpoklad; 84 obdélníkových otvorů v tomto proxy není detekce skutečných oken. Model má 1 497,2 m² součtu podlaží a 7 037,6 m³. Tyto hodnoty nejsou nezávislým zaměřením skutečné budovy.

Původní PLY/fotografie zůstávají nezměněné, odvozené kopie bodů mají stejný posun/rotaci a předpokládané měřítko jako model. `closed-envelope.obj` je uzavřený orientovaný manifold; každý energetický objem je navíc nezávisle kontrolovaný z exportovaných povrchů. Audit obsahuje transformaci, podpory rovin, zdrojová asset ID, zvolené předpoklady a kontrolu uzavřenosti. Vše je součástí exportu.

**Spustit technický test EnergyPlus** spustí skutečné celoroční běhy pro výchozí stav, izolaci fasády/střechy 160/240 mm a okna Uw 1,1. Počasí je explicitně Brno-Tuřany TMYx 2011–2025; jde o test geometrie Graham Hall v českém klimatu. `approved_revision` zůstane prázdné a výsledky/ZIP mají `test_mode=true`. Toto neuděluje souhlas ke schválení skutečné budovy; běžný `/simulate` stále vyžaduje schválení. Test potvrzuje technický průchod zdroje → fotogrammetrie → regularizovaná obálka → zóny → epJSON → EnergyPlus, ne přesnost Scan-to-BIM nebo skutečnou úsporu.

Skládaná podlaží nyní mají správné párování `Ceiling ↔ Floor` a vnitřní konstrukci; mezilehlá podlaha není vnější střechou. Stěny se párují jen na stejné úrovni/výšce. Podporované jsou shodné půdorysy zón napříč úrovněmi, výšky 2–12 m a stejná výška v rámci úrovně; částečné půdorysné a výškové návaznosti se odmítají. IFC obsahuje samostatná podlaží a jednu desku pro sdílený strop/podlahu. Modelové stěny a otvory zůstávají analytickým zjednodušením.

Ověření konkrétního průchodu: `.venv/bin/python scripts/check_thermal_pipeline.py`. Kontroluje uzavřenost a objem všech 10 zón, reciproční návaznosti, shodnou geometrii/počasí variant, všech 12 měsíců, IFC schéma a SHA-256 všech zdrojů v exportním ZIP. Report je `artifacts/graham-thermal-pipeline-report.json`. Automatické testy navíc ověřují nakloněné hrany bez numerických mezer, podlaží bez aliasování stěn, odmítnutí nepodporovaných návazností, oddělení testu od schválení a skutečný roční běh EnergyPlus.


## Oprava scanů po patrech

RoomPlan import nyní rozlišuje vnější obvod podlahy a vnitřní příčky podle vazeb `parentIdentifier` a jejich naměřené geometrie. Vnitřní dveře nepromítá na fasádu; nejasné prvky zachová v reportu a blokuje schválení. Původní JSON i náhled měřených stěn zůstávají dostupné.

Sekce **Spojit scany jednotlivých pater** nabídne návrh rigidního zarovnání obrysů za výslovného předpokladu, že patra mají přibližně stejný obrys. Model zachová metrické rozměry, výšky a místní odchylky; před a po ukáže shodu i maximální zbylé rozdíly. Codex přes MCP může posoudit skutečné fotografie, uložit pozorování s odkazy a hashi a zkontrolovat návrh. Lokální nástroj optimalizuje obrysy, fotografie slouží k vizuální kontrole; nejde o automatické metrické měření z pixelů. Uložení vytvoří neschválenou revizi a nový zarovnaný náhled včetně příček. Jeden podlahový polygon při importu tvoří jednu agregovanou zónu; nyní jej lze následně rozdělit podle naměřených příček. Výškové mezery mezi zjednodušeným stropem a dalším patrem vyžadují doplnění tepelné návaznosti před EnergyPlus. Podrobnosti a názvy MCP nástrojů jsou v [integrations/README.md](integrations/README.md).

## Fotografiemi doložený stavební návrh

Sekce **Doplňte svůj dům** umožňuje přiřazení fotografií ke konkrétním konstrukcím a kontrolu obrazových značek vytvořených Codexem. Recept z vizuálního posouzení lze rychle přegenerovat; změna podkladů vyžaduje nové posouzení. Web samostatně nové AI posouzení nespouští. Sedlový profil se může odvozovat z označených hran a perspektivní kalibrace oknem ze scanu; jeho přesnost závisí na korespondenci, obrazových bodech a zakrytí, nejde o kalibrované zaměření.

Doplněný model obsahuje spojité fasády s otvory, stropy přes výškové mezery, přímá schodiště z detekcí a samostatné šikmé střešní roviny. Originály a naměřené podlahové úrovně se nemění. Společný vnější obrys, skladby, schodišťové stupně a nepřístupné části jsou označené návrhy. Střešní profil se kontroluje vůči horním bodům měřených stěn; případné zvednutí je explicitně oznámené. Vnější náhled a vnitřní konstrukce mají oddělené přepínače pro kontrolu. Stavební IFC/OBJ jsou oddělené od energetických exportů; tepelné zóny stále vyžadují vlastní validaci.

Na projektu Home Oct 15 bylo sestaveno 69 konstrukcí za přibližně 0,1 s: 4 fasády, 2 střešní roviny, 3 podlahové/stropní balíky, 2 schodiště, 42 příček a 16 výplní otvorů. Hrubá obálka a každá konstrukce mají nulový počet otevřených a ne-manifold hran. Originální JSON a všech 7 HEIC byly ověřeny pomocí SHA-256. Audit: `artifacts/oct15-completion-audit.json`. Výsledek je neschválený stavební návrh s nejistým fotografickým profilem střechy, nikoli připravená energetická simulace. API a MCP workflow: [integrations/README.md](integrations/README.md).

## Terén, dvojdům a offline replikace

Dokončený návrh nyní podporuje fotograficky doložený svah (`terrain`) a označení společné stěny (`facade_boundaries`). Vnější okna na společné stěně vyřadí z výsledné obálky, uchová jejich původní detekce a oznámí případné kolize ostatních oken s návrhovým terénem. Naměřené podlahy se neposouvají. Přesná topografie ani tepelný režim souseda se z fasádních snímků nevymýšlejí; pole `energy_applied=false` označuje nepřevzaté energetické okrajové podmínky.

**Balíček pro replikaci** obsahuje vstupní soubory, anotace/recept, snapshot, potřebný zdrojový kód, verze knihoven a manifest. Offline skript ověří hashe a u tohoto RoomPlan zopakuje import, zaznamenané zarovnání a geometrii se shodným SHA-256, bez nové AI inference a bez úprav živého projektu. Revize 12 má 71 konstrukcí; reprodukce a IFC schéma byly ověřené. Podrobný postup včetně omezení a příkazu je v [integrations/README.md](integrations/README.md#replikovatelný-workflow-tohoto-mvp). Balíček zahrnuje soukromé fotografie a model uživatele.

## Aktualizace výplní a příprava okolí

Revize 14 doplňuje fotografický přepočet poměrů předních/zadních oken, souvislé pásy, neprůhledné sekce a návrhové rámy. Terén má explicitní podmínku vedení pod celým suterénním oknem; zvolený odstup 12 cm je předpoklad. Zdrojové otvory a scany zůstávají zachované, úpravy jsou v `opening_edits` a `terrain_profile`. Prošlo 56 testů, kontrola IFC a offline reprodukce geometrie.

`scripts/fetch_cuzk_context.py` ověřuje stažení numerického DMP OK a DMR 5G z oficiální otevřené služby ČÚZK, uloží zdrojová data/metadatové hashe a vytvoří referenční OBJ okolí. Výřez ve `artifacts/cuzk-context` není georeferencovaný vůči scanu ani zapojený do EnergyPlus. Pro skutečné stínění je nutné zarovnání, odstranění vlastního domu z okolí, zjednodušení a klasifikace vegetace. Podrobnosti v [integrations/README.md](integrations/README.md#3d-mapová-data-pro-okolí-a-stínění).


## Okolí stavby a geometrické stínění

MVP má lokální mapovou vrstvu ČÚZK v záložce **Model budovy → Okolí a stíny**. Načítá numerické DMR 5G/DMP OK, ortofoto a polygony INSPIRE BU. Převod S-JTSK na místní skutečný východ/sever zajišťuje pyproj; výšky jsou Bpv. Three.js vykresluje dům a okolí společně, bez API klíče nebo externích mapových knihoven. Rigidní registrace zachová měřítko scanu a zdrojové podklady. Uloží samostatný neschválený `site_context`; změna domu jej zneplatní.

Ovládání nabízí místo v souřadnicích WGS84, poloměr 30–250 m, výběr cílové budovy na ortofotu a čtyři korespondence uliční hrany. Vlastní mapový objekt je odstraněn, sousední polovina dvojdomu zachována. Sousedé jsou půdorysy s návrhovou plochou střechou a výškou z DMP. Vegetace jsou neověřené kandidátní vysoké povrchy mimo budovy, nikoli identifikované stromy. Fotografický terén do 2,5 m od domu zůstává zachovaný; do DMR přechází na dalších 6 m. Starý DMR nenahrazuje současné terénní úpravy.

Datum a čas v Europe/Prague řídí slunce podle přibližných rovnic NOAA. Přímé oslunění testuje 9 paprsků na skleněnou tabuli proti geometrii, včetně vlastního domu. Výsledek není solární zisk ani energetická úspora. Ortofoto má vlastní fotografické stíny; pro kontrolu živých stínů jej lze vypnout. Vegetace je v náhledu neprůhledná. Platné energetické modely se uloženým okolím přebírají stínicí plochy do epJSON, včetně geografické polohy a severu registrace; propustnost vegetačních ploch .15/.7 je sezónní předpoklad, nikoli kalibrace korun.

Na č.p. 338 byla ověřena revize 15: 80 dalších budov, 123 kandidátních vegetačních ploch, výřez 300 × 300 m a reziduum registrace 0,247 m. Jde o shodu obrysů, ne přesnost geodetického zaměření. Originální místnosti, fotografie a stavební model zůstaly beze změny. Dvě dřívější chyby tepelných návazností stále blokují roční výpočet tohoto domu. Audit je `artifacts/oct15-context-audit.json`. Základní testy: `tests/test_site_context.py` (registrace, zachování souseda, hashe, čas/sever, skutečný průsečík stínu, API revize a epJSON integrace). Celá sada: 64 testů.

Export okolí obsahuje zdrojové rastry/GML/ortofoto, transformaci, geometrii, stínicí fragment a kód s verzemi. Offline opakování: `python scripts/replay_context.py --bundle rozbaleny-balicek --output reproduced`; ověří hashe a shodu geometrie bez síťových volání. API/MCP workflow je v integrations/README.md.


## Místnosti a tepelné zóny podle příček

V **Model budovy → Tepelné zóny → Místnosti podle příček** lze vytvořit náhled rozdělení všech RoomPlan scanů, zkontrolovat každé patro a uložit odvozené zóny. Samostatnou místnost určuje uzavřená smyčka, nikoli samotný počet čtyř stěn. Měřené dveře zachovají oddělení místností a propojení na společné hranici. Otvory přes tepelný uzel se analyticky rozdělí se zachováním rozměrů a protějších stran. Místnost uvnitř jiné části půdorysu je podporovaná pomocí vnitřního prstence polygonu.

Nástroj spojí malé odchylky konců příček v nastavitelné toleranci (výchozí 15 cm), použije síť s přesností 1 mm a sjednotí drobné skenovací artefakty pod minimální plochou (výchozí 0,8 m²). Opravy a plochy zapisuje do auditu. Navržené chybějící úseky do 1,2 m jsou oranžové a **neověřené**; lze je označit jako otevřený průchod, plnou stěnu nebo zde zóny nerozdělovat. Otevřený průchod používá Construction:AirBoundary s pracovním promícháním 0,5 h⁻¹. Neověřené hranice a nepřiřazené otvory blokují energetický výpočet.

Originální scany, fotografie, stavební návrh a okolí se nemění. Výšky jsou převzaté z patra; dělení příčkami neopravuje svislé mezery ani nepotvrzuje tepelný režim sousedního domu a zeminy. Sdílené stěny a horizontální konstrukce se párují v EnergyPlus/IFC, včetně odlišného členění zón v navazujících patrech. Předchozí agregované zóny lze obnovit. Reprodukční stavební ZIP zahrnuje parametrizaci dělení a offline kontrolu shodných zón. API/MCP postup: integrations/README.md.

Na projektu č.p. 338 byla uložena revize 16 s 16 navrženými zónami (5/3/8 podle pater). Pět doplněných hranic a dvě původní svislé mezery zůstávají neověřené a blokují energii. Originály, stavební návrh a okolí jsou beze změny. Prošlo 75 testů, MCP se 45 nástroji a offline reprodukce stejného členění; audit: `artifacts/oct15-zoning-audit.json`. Tři krátké skutečné běhy EnergyPlus ověřují odlišné členění pater, místnost uvnitř půdorysu a otevřený průchod na kontrolních modelech.


## Symetrická sedlová střecha z naměřených stěn

V Tepelných zónách přibyl nástroj **Střecha a strop podkroví ze scanu**. Proloží šikmé horní hrany na obou stranách symetrickým profilem, extrapoluje hřeben a zachová naměřený rovný strop uprostřed. Šikminy ovlivňují horní stěny, objem zón i EnergyPlus/IFC. Vnější střechu a vnitřní strop lze zobrazovat odděleně. Originály se nemění, rozporné vysoké detekce příček jsou v auditu. Stavební návrh používá stejný profil; okolí se obnoví se stejnými kontrolními body. Tepelná hranice nezaměřené půdy zůstává neověřená a blokuje simulaci, dokud není zvolený a ověřený vhodný model. Podrobnosti a MCP: integrations/README.md.

Na č.p. 338 je uložená revize 17: šest naměřených šikmých hran, symetrický sklon 22,8°, RMS proložení 2,3 cm a dva rozporné vysoké body příček. Hřeben je extrapolovaný 3,91 m nad horní podlahu; rovná stropní úroveň 2,72 m vychází z vysokých vodorovných hran, nikoli z přímého zaměření stropní roviny. Všech osm podkrovních objemů je uzavřených a původní scany, zóny a registrace mapy zůstaly zachované. Prošlo 83 testů, skutečný krátký běh EnergyPlus nad kontrolním sedlovým modelem, IFC schéma a offline reprodukce. Audit: `artifacts/oct15-roof-scan-audit.json`. Neověřená půda, pět hranic a dvě výškové mezery stále blokují simulaci tohoto domu.

## Sezónní model zeminy

Panel **Parametry → Zemina a základy** nabízí přípravu sezónních teplot z vybraného EPW a dokončené konstantní reference; agent může použít `get_ground_model` / `prepare_ground_model` bez ručního zadávání teplot. Nativní EnergyPlus Basement počítá měsíční teploty styku základů, nezaměňuje je za nenarušené půdní teploty z EPW. Pro částečně zapuštěný dům zachová plocha/vnější obvod a průměrnou hloubku svahu. Půdní parametry jsou označené odhady. Příprava vytvoří neschválenou revizi; navazující roční simulace zobrazí **Vliv sezónní zeminy** a srovnání se stejným domem při původní okrajové podmínce. Původní běh zůstává archivovaný. Změněné vstupy zneplatní profil. Nejde o měření pod domem ani plně spřažený hodinový model; detaily v integrations/README.md.


## Průvodce postupným odhalováním spotřeby

V navigaci **04 Odhalování spotřeby** (`?project=<id>&view=investigation`). Měření mají vlastní verzi a nepřepisují model ani referenční simulaci. Postup: dostupný model → faktura/odečty → zimní časová řada → srovnatelné podmínky → hypotézy → cílené měření/větev/zařízení → záznam zásahu a další ověření.

- PDF faktury: lokální textové vytěžení kandidátů, skutečné rastrové strany pro vizuální kontrolu, potvrzení období/energie/jednotky/rozsahu. Sken bez textu čte agent vizuálně; backend nemá OCR/vision službu. Kandidát může být jednotková cena, proto se automaticky nepovažuje za spotřebu.
- CSV/TSV a první list XLSX do 25 MB / 100 000 řádků: UTF-8/Windows-1250, české desetinné čárky, mapování širokých i filtrovaných dlouhých exportů MaR. Rozlišení energie za interval, kumulativních odečtů, vzorků výkonu a stavů. Časy interně UTC; místní čas Europe/Prague, nejednoznačný DST vyžaduje offset. Originály, hashe a mapování zachované.
- Home Assistant: lokální REST GET /api/states a /api/history/period, výběr senzorů/atributů climate, Recorder historie do 31 dnů, průběžné čtení.
- Loxone: lokální struktura LoxAPP3 a živé numerické stavy přes WebSocket remotecontrol, RSA/AES a JWT autentizace. Historické binární statistiky zatím nejsou dekódované; použijte CSV.
- mDNS hledání Home Assistant/Loxone na viditelné LAN, ruční místní IP jako fallback. Veřejné adresy a přesměrování nejsou povolené, žádné ovládání akčních členů. Vyžaduje autentizaci; žádné přístupy nejsou předvyplněné.
- Sběr běží při zapnutém připojení a běžícím lokálním backendu. Při chybě se pozastaví. Přihlašovací údaje jsou šifrované v lokálním workspace se soubory 0600; klíč je lokální, nikoli ochrana před uživatelem s přístupem do celého workspace. Nejsou v API odpovědích ani exportech.

Porovnání používá skutečný původní hodinový SQL výstup EnergyPlus, stejné pokryté kalendářní intervaly a stálý standardní čas referenčního běhu. Typický meteorologický rok a skutečné počasí nejsou zaměnitelné. Palivo s TUV, net-metering elektřiny a teplo do vytápění nemají stejný význam. Převody jsou explicitní intervaly, nikoli zjištěná účinnost. Výsledek je orientační screening; žádná automatická kalibrace, kauzální diagnóza nebo vyčíslená úspora. Faktura nemá umělý hodinový profil, resety a mezery nejsou nuly a řady se automaticky nesčítají. Otevřené okno + topení je pozorovaný souběh pouze ve shodné zóně, nikoli množství ztraceného tepla.

Pravidla navrhují ověření rozsahu měřidla, počasí, komfortu, kalendářů, TUV, hydrauliky a obálky. Hypotézy mají historii a stav open/checking/unavailable/rejected/addressed; nedostupné měření neblokuje pokračování. Ručně zapsaný zásah nepotvrzuje úsporu. ZIP obsahuje původní měření, mapování, API datový snapshot, historii a přesnou referenci, bez tajemství.

REST prefix `/api/projects/{id}/investigation`: GET stav, POST `/uploads`, `/import`, `/invoice`, `/configure`, `/decision`, GET `/package`. Připojení `/connections`, výběr `/connections/{id}/entities`, čtení `/poll` a HA `/history`. Globální POST `/api/investigation/discover`, GET `/schema` a prázdná `/template.csv`. MCP poskytuje tytéž operace; konkrétní schéma vrací get_measurement_import_schema.

První pilot: Vranov, projekt ca911b49-0590-411c-ba43-6a22c9d0297a. Bez skutečné faktury/exportu nebo autentizované místní jednotky zůstane průvodce ve fázi čekání na data; testovací řady se do domu nevkládají.

## Příprava PENB

Nejnovější komponentní kontrola suterénu a zeminy je na
`/verification/penb-basement-isolation-2026-10-25/verification.html`.
API nyní odděluje povrchové odpory deklarovaného U, ekvivalentní tloušťky
zeminy a hodinového přestupu. Prošel nezměněný backend: 731 vybraných
softwarových testů a 64 produktových kontrol, nikoli úplná normová přejímka.
Tři nové nativní kontroly DEKSOFTu mají nulové zisky a průtoky; hodinový
rozdíl zůstává nevyřešený a úplný ověřený PENB dosud nevzniká.

Aktuální veřejné porovnání Hlušičkova A, vlastní pracovní PDF, hodinové
rozdíly a konkrétní otevřené body jsou na
`/verification/penb-hlusickova-native-2026-10-23/verification.html`.
721 kontrol základní softwarové sady a 64 kontrol izolovaného průchodu
HTTP + instalovaný plugin prošlo; 315 porovnání původních tabulek šesti
současných zkoušek a úplná normová přejímka zůstávají otevřené.
Výpočet veřejného domu dosud není přijatý jako úplný platný PENB.

Výzkumné API `POST /api/penb/epb/building` podporuje výslovnou
`Zone.ventilation_heat_recovery` se zdrojem, citelnou účinností a volbou
`extract_temperature_basis=current_air|previous_hour_air`.
`BuildingHour.mechanical_airflow_m3_h` je samostatný vyvážený mechanický
tok; `airflow_m3_h` nadále představuje nezpětně získaný venkovní tok.
Nenulový mechanický tok bez modelu se odmítne a souběh s neověřenou
tlakovou/jednosměrnou sítí nelze započítat dvakrát.
Bilance i `heat_recovery_audit` zahrnují obnovené teplo; pozorovaná vazba
DEKSOFTu na předchozí hodinu není potvrzením české normové volby.
Hodinové `internal_convective_fraction` umožňuje doložené vážení zisků
od osob, zařízení a osvětlení; bez něj se zachová výslovný podíl zóny.

Záložka **05 PENB** (`?project=<id>&view=penb`) odděluje normové zadání od
provozní simulace. Zobrazuje 20 skupin vstupů s původem, nejistotou,
dostupností a dalším krokem; změna modelu, použitých zdrojů nebo implementace
zneplatní staré přijetí. Výchozí pracovní U, nejbližší EPW, skutečné provozní
kalendáře ani potřeba tepla Ideal Loads se automaticky nepřebírají jako PENB.

Codex přijme vybrané soubory nebo naváže na projekt přes `prepare_penb_intake`.
Dokumenty a fotografie interpretuje agent; server provádí strukturované kontroly,
ne autonomní odborný průzkum. Pracuje se stávajícím příjmem, prohlídkou podkladů
a povinným hledáním chybějících fasád. Dokumentace skladeb a řez nejsou povinný
formát příjmu; pro nedostupné údaje je třeba doložit přípustnou náhradní metodu.

Balíček ZIP obsahuje zadání, kontrolní přehled, použité originály a otisky.
Uzavřená geometrie se předává v gbXML 7.03 s kontrolou oficiálního XSD, skutečnou
adjacencí, okny/dveřmi a auditem ploch/objemů. Analytické hranice a čistá plocha
nejsou automaticky vnější rozměry ani energeticky vztažná plocha. Import do
konkrétního programu dosud není ověřený. Chybějící nebo neuzavřená geometrie
zůstane uvedená jako závada; export ji nezamaskuje náhradním domem.

Po skutečném výpočtu lze uložit protokol PDF, editovatelný nativní vstup a
výsledková data DEKSOFT/Energie. Příjem ověří otisk zadání, program/verzi,
hodnocené a referenční ukazatele, měsíční/účelovou/energonositelovou bilanci
a požadovaný krok. Tím neověřuje fyziku externího programu ani totožnost podpisu.

**Aktuální omezení:** není připojené automatické spuštění DEKSOFT/Energie.
Vlastní jádro umí dílčí hodinové vícezónové i měsíční výpočty ISO 52016, ale úplný český PENB
zatím není implementovaný ani validovaný. Systém připravuje podklady;
nevydává legitimní PENB, podpis ani ENEX. Oprávněný energetický specialista musí
výpočet odborně převzít a průkaz vydat. Podrobná analýza a postup:
[penb-workflow.md](integrations/plugins/rebuild-assistant/skills/reconstruct-building/references/penb-workflow.md).

### Aktuální ověření – 0.8.26

Výchozí kontroly webu i pluginu nyní používají **pouze platná konkrétní vydání
norem a současné české právní parametry**; historické návrhy ani reprodukce
s doloženým nesouladem vstupů se nezapočítávají do současné přejímky.
Katalogová evidence deseti vydání je připnutá ke kontrole 19. 10. 2026.
Původních 14 neshod má oddělený rozbor: vyřazení neznamená číselnou shodu.
Z aktuálních 183 dílčích porovnání má 180 striktní shodu a tři zůstávají
viditelné; všech šest požadovaných hodinových případů ISO52016 zůstává
nepřijatých a blokuje dokončení, i kdyby dílčí kontroly souhlasily.

Konstrukce nově počítají spádové vrstvy podle E.1–E.8 ISO6946 s doloženou
geometrií, návrhovou vodivostí a kontrolou spádu nejvýše 5 % místo průměrné
tloušťky; F.5 rozlišuje kolmé, plně šikmé a zapuštěné kolmé kotvy.
Neznámé korekce se nenahrazují nulou a nepodporované kombinace se odmítají.
Nové větve jsou zapojené do obecného zadání, API, pracovního PDF a replay.

Prošlo 106 cílených testů a jedna roční zkouška celé pracovní cesty do PDF;
vlastní reprodukce a komponentové příklady nejsou nezávislá přejímka PENB.
Podrobný [současný report](artifacts/penb-current-validation/verification.html)
odděluje nové funkce, veřejné zdroje, historický audit, neshody a zbývající metody.
**Úplný nepodepsaný ani platný PENB dosud nevzniká.**

### Předchozí ověření – 0.8.25

Obecné výpočtové zadání zahrnuje doložené kapacitní třídy, nepropojené zóny
s adiabatickými řezy příček a společné zdroje vytápění/TV s jedním rozpočtem
provozní doby. Fyzický součet kapacit nenahrazuje českou účinnou referenční
kapacitu; propojená metoda přílohy D a úplné metody všech soustav zůstávají otevřené.
Pracovní PDF a JSON obsahují přehled částí A–J, prázdné údaje specialisty
a oddělený přehled předání do ENEX, který není importním XML.

Prošlo 380 testů PENB/EPB a 2 testy spuštění pluginu, 11 syntetických ročních
případů se přesně zopakovalo z izolovaného enginu a 163 stran PDF je vizuálně
pokryto včetně přesných shod s dříve kontrolovanými stránkami. Devět uložených
projektů a 406 historických souborů zůstalo beze změny. Zdrojové kontroly mají
441 shod ze 444 a tři zachované vysvětlené striktní neshody.

Úplný nepodepsaný ani platný PENB zatím nevzniká; konkrétní zbývající metody,
jednověté důvody, řešení, přejímací podmínky a potřebná součinnost jsou v
[aktuálním přehledu](artifacts/penb-coupling/verification.html).

### Veřejné vstupy a výsledky – 19. 10. 2026

Nová samostatná [kontrola veřejných případů](artifacts/penb-public-validation/verification.html)
porovnává skutečné funkce jádra se šesti skladbami a dvěma zveřejněnými PENB
stejného penzionu z práce VUT; oba protokoly mají některé rozdílné vstupy,
proto nejsou kontrolovaným porovnáním programů ani automaticky správným etalonem.
Ze 41 dílčích porovnání má 27 striktní shodu a 14 zachovanou neshodu slučitelnou
s publikovaným zaokrouhlením, což samo neurčuje příčinu odchylky.
Dalších 51 kontrol parametrů 13 budov MPO ověřuje pouze konzistenci zdroje.

Audit odděluje původní PDF, vstupy, očekávané výsledky a intervalovou diagnostiku;
u zelené střechy zachovává i šedé vrstvy výslovně vyloučené legendou PDF.
Převzaté roční bilance, potřeby tepla, korekce U a kredit exportu nejsou vlastním
výpočtem těchto veličin; úplně validovaných PENB z této sady je **0**.
Jádro ani uložené projekty se neměnily a tato výzkumná sada zatím není novou
automatickou kontrolou v UI nebo pluginu.
Opakování, omezení a původ podkladů jsou v
[dokumentaci sady](validation/penb/public-cases-2026-10-19/README.md).

### Historický stav normového jádra a referencí – 0.8.2

PENB má samostatnou cestu `custom`, která nevolá EnergyPlus. Nové moduly
`backend/penb_normative.py`, `penb_validation.py` a `penb_climate.py` obsahují
měsíční tepelnou bilanci ISO 52016-1:2017 §6.6 (jedna zóna, nepřetržitě nebo jeden
opakovaný útlum), dílčí systémy/účtování a veřejná hodinová data MPO 2022.
Zemina ISO 13370, propojené zóny, hodinová fyzika, úplné TZB/OZE a celá současná
česká referenční budova dosud nejsou implementované. Samotné načtení 8760 hodin
neznamená hodinový výpočet. `can_issue=false` trvá.

`POST /api/penb/monthly-zone` a MCP `calculate_penb_monthly_zone` provádějí skutečný
dílčí výpočet z explicitních dat podle schématu; neoznačují projekt za hotový PENB.
`GET /api/penb/normative` / `get_penb_normative_capabilities` popisují přesný rozsah.
`POST /api/penb/reference-tests` / `run_penb_reference_tests` skutečně přepočítají
reference. UI **05 PENB → Přepočítat referenční testy**, úplný HTML protokol
`/api/penb/reference-report`. Testy nikdy neoznačují historickou metodiku za současnou.

Opakovatelná lokální kontrola: `.venv/bin/python scripts/validate_penb.py`.
JSON a HTML se uloží do `artifacts/penb-validation/`; návratový kód je nenulový,
pokud některá číselná kontrola nevyjde nebo chybí zdroj. Výstup vždy uvádí neověřený
rozsah celého PENB. Viz `validation/penb/README.md` pro původ, licence a extrakci.
