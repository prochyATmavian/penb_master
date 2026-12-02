# Photo Survey

Samostatný opakovatelný prototyp pro odvozování **vnějších** rozměrů a ploch
budovy z fotografií. Nemá importy z `backend`, nesahá na projekty RE:BUILD,
nezavádí endpointy, MCP nástroje ani UI do aplikace. Každá budova je datový
adresář s originály, anotacemi a výsledky; výpočet je společný pro všechny.

## Co je implementováno

- Příjem HEIC/HEIF/JPEG/PNG, zachování originálních bajtů a SHA-256, korekce
  orientace, oddělené plné obrazy pro anotace a menší obrazy pro SfM.
- Skutečný COLMAP/SfM přes volitelný `pycolmap`: kamerové skupiny podle
  objektivu a ohniska, párování snímků, geometrické ověření, kamery a řídká
  mračna. Oddělené komponenty mají oddělené neznámé měřítko.
- Metrické narovnání roviny ze dvou směrů rovnoběžek a kalibrace kamery.
  Čtyři rohy se **neprotahují na libovolný obdélník**. Výchozí kalibrace
  používá diagonální ekvivalent 35 mm z EXIF; je to pracovní předpoklad.
- Sdílení měřítka přes konkrétní stejné fyzické úseky. Graf měřítek vrací
  odchylky vazeb a části, které nejsou propojeny s žádnou kotvou.
- Více samostatných scénářů měřítka a nezávislé kontrolní délky. Rozpor
  nezmění původní referenci a nevytvoří tichý průměr dvou neslučitelných zdrojů.
- Triangulace ručně přiřazeného bodu v jedné SfM komponentě s kontrolou
  paralaxy, kladné hloubky a reprojekční chyby.
- Plochy polygonů, jednotlivých otvorů a jejich podíly. Okna, dveře,
  garážová vrata a zasklené dveře mají odlišný význam. Fyzické otvory nelze
  v jedné fasádě zadat dvakrát nebo překrýt.
- Explicitní nejistoty: neúplný inventář vrací zbývající neprůsvitnou plochu
  jako **horní mez**, nikoli potvrzenou neprůsvitnou stěnu. U celého okna
  jde o plochu včetně rámů; čistá plocha skla vyžaduje další obrysy.
- Volitelné veřejné podklady ČÚZK: adresní kandidáti, původní GML polygonů,
  georeferencované ortofoto, numerické DMP a DMR. Budovu explicitně vybere
  autor podle skutečných snímků. Výpočet nepoužívá Google 3D dlaždice.
- Kandidátní střešní rovina z reálných buněk DMP s podílem shody a rezidui.
  Dominantní rovina se automaticky nevydává za tvar celé střechy.
- Anotované fotografie, narovnané pohledy, CSV, úplný JSON a HTML s přepínáním
  předem vypočtených scénářů. Offline ZIP s kódem, vstupy a kontrolou replay.

## Instalace

Python 3.10 nebo vyšší. Z tohoto adresáře:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[sfm,maps,test]'
```

Pro samotné přepočítání uložené geometrie není `pycolmap` potřeba. Balíček
nemění závislosti ani virtuální prostředí hlavní aplikace. Pro tuto konkrétní
ověřovací práci bylo využito již dostupné prostředí projektu přes `PYTHONPATH`.

## Opakovatelný postup

```bash
photo-survey ingest --case cases/moje-budova /cesta/foto1.HEIC /cesta/foto2.HEIC
photo-survey reconstruct --case cases/moje-budova
photo-survey search-address 'Vranov 338' --out cases/moje-budova/address-search.json
# Po porovnání adresních kandidátů se zadáním:
photo-survey fetch-map --case cases/moje-budova --latitude 49.3095163773 --longitude 16.6159806069
photo-survey inspect-map --case cases/moje-budova
# Autor prohlédne fotky a ortofoto; doplní recipe.json podle popisu níže.
photo-survey evaluate --case cases/moje-budova
photo-survey report --case cases/moje-budova
photo-survey bundle --case cases/moje-budova --out moje-budova-replay.zip
photo-survey verify-replay moje-budova-replay.zip --out cases/moje-budova/replay-check.json
```

Příjem s totožnými vstupy je idempotentní. Změna originálů, počtu snímků nebo
velikosti obrazu v existujícím případu je odmítnuta **před přepisem** odvozených
souborů. Pro rozšířený soubor fotografií použij nový adresář případu. Recept
lze měnit a znovu přepočítávat v tomtéž případu; jeho změna mění podpis výsledku.

`evaluate` a `report` pracují offline. Síť používají jen explicitní příkazy
`search-address` a `fetch-map`, které stahují veřejná data z uvedených služeb.

## Datový recept

Pracovní příklad je `cases/vranov-338/recipe.json`; formální základ smlouvy
popisuje `src/photo_survey/schemas/recipe.schema.json`, validovaný při každém
výpočtu CLI i Python API. Všechny obrazové souřadnice jsou relativní
k **orientovanému** obrazu: `[x/šířka, y/výška]`, počátek vlevo nahoře.
Souřadnice se nepřebírají z neorientovaného EXIF náhledu. Každý pohled nese
SHA-256 konkrétního originálu, takže opravený recept nemůže omylem patřit
jinému snímku.

`views` obsahuje rovinu v konkrétním snímku, alespoň dvě vodorovné a dvě svislé
vodicí úsečky, volitelný polygon fasády, otvory a pojmenované měřené úseky.
Vodicí linie musí skutečně ležet v jedné rovině a odpovídat vzájemně kolmým
směrům. Šikmý okraj střechy nesmí být automaticky považován za vodorovný.
Otvory používají čtyři body v pořadí levý horní, pravý horní, pravý dolní,
levý dolní. U nejistých hran se zachová `boundary_basis` a `extent_note`.

`scale_links` spojuje konkrétní fyzický úsek pozorovaný v různých pohledech,
včetně vysvětlení identity. Podobně vypadající okna nejsou stejná okna.
`scale_scenarios` zadává kotvy odděleně od kontrolních rozměrů. Kontrolní
rozměr nevstupuje do fitu. Podstatný rozpor je vidět v `checks[].status`.

Jedna fyzická fasáda může mít více pohledů. Jejich plochy se **nesčítají**;
v tomto prototypu se metriky vykazují po pohledech. Automatické slučování
částečných polygonů a rozpoznávání otvorů z pixelů není implementováno.
Anotace připravuje člověk nebo agent a kontroluje je proti fotografiím.

## Stabilní Python funkce

| Modul / funkce | Účel |
|---|---|
| `evidence.ingest_photos`, `verify_manifest` | Neměnné originály a ověření bajtů |
| `sfm.reconstruct` | Skutečné kamery a řídké komponenty COLMAP |
| `geometry.plane_from_lines`, `rectify_points` | Narovnání se zachováním poměru stran |
| `geometry.solve_scale_graph` | Přenos měřítka a detekce neukotvených částí |
| `geometry.triangulate`, `polygon_area_3d` | Bod a plocha z více pohledů |
| `geometry.facade_areas` | Plochy, rozlišení otvorů a neúplného inventáře |
| `geodata.search_address`, `fetch_snapshot`, `inspect_snapshot` | Dohledatelné veřejné podklady |
| `map_analysis.fit_height_plane`, `analyze_map` | Půdorys a kontrolovaný fit DMP |
| `survey.evaluate` | Celý datový recept, scénáře, kontroly a citlivost |
| `report.build_report` | Náhledy skutečných hran, HTML a CSV |
| `replay.export_replay`, `verify_replay` | Přenositelnost a skutečný offline přepočet |

## Vranov 338: co výsledek znamená

Zdrojů je devět původních HEIC z 12.11.2026, uživatelem potvrzená celková
šířka vysokého okna **1,70 m** a veřejný polygon ČÚZK `BU.385899`. Adresu a
polohu objektu je nutné rozlišit od okolních podobných dvojdomů. Výběr je
vizuálně doložen v `map/selection-review.jpg`.

Uživatel 12.11.2026 opravil původní údaj 0,67 m na 1,70 m. Předchozí
číselné výstupy a recept jsou uchované v `history/vranov-338/reference-067`;
aktivní scénář je `user-170`. Kotva 1,70 m dává šířku čela přibližně
6,77 m, výšku označeného čela 8,44 m a šířku vrat 2,50 m. ČÚZK udává
čelní hranu 6,51 m; rozdíl je přibližně 4 %. Obě nezávislé kontroly nyní
splňují předem nastavenou toleranci 10 %. Tato tolerance není odhad chyby
měření ani potvrzení skutečné přesnosti.

Ve scénáři podle opraveného okna vychází označené čelo přibližně 57,6 m²
a známá okna včetně rámů 7,4 m² (12,9 %). Zbytek po odečtení všech známých
oken, dveří a vrat je nejvýše 39,6 m²; neúplné pokrytí zůstává označené.

Ve scénáři měřítka z ČÚZK vychází označené čelo přibližně 53,3 m² a známá
okna 6,9 m² (12,9 %). Zadní stěna **jen nad terasou** přibližně 32,9 m²,
okna 1,4 m² a zasklené dveře 10,2 m². Čísla jsou odhady, nikoli zaměření.
Podíly ploch jsou na absolutním měřítku nezávislé.

Automatické SfM registruje šest snímků do dvou oddělených komponent, tři
snímky se nezaregistrovaly. To není souvislý 3D model celé budovy. Částečné
boční rozměry jsou odvozeny přes explicitní graf shodných úseků. Celá boční
plocha a úplný součet oken budovy nejsou z těchto anotací určeny.

Zastavěná plocha 71,78 m² není plocha šikmé krytiny. Jedna kandidátní rovina
DMP vysvětluje jen zhruba 54 % vzorků, proto plocha celé střechy zůstává
neurčena. DMP/ortofoto nemají ověřené datum snímkování.

## Ověření

```bash
python -m pytest -q -c pyproject.toml tests
```

Analytické testy zahrnují známou prostorovou geometrii, radiální zkreslení,
kolmé směry při různém natočení, odmítnutí malé paralaxy a chybných bodů,
propojené a oddělené měřítko, rozporné reference, plochy a nepřekrývající se
otvory, komínové odlehlé buňky DMP a ochranu originálů před přepisem.
Skutečný ZIP se rozbalí do dočasného adresáře, ověří všechny hashe a spustí
nový interpreter bez RE:BUILD; celé `results.json` musí být shodné.

Přesnost skutečné stavby vyžaduje nezávislý kontrolní rozměr. Citlivost na
ohnisko ±5 % není statistický interval a nepokrývá chybu označení hran.
