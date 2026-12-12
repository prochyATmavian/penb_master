# PENB master · stav a ověření (třetí video)

Hotové video, 12. 12. 2026. Délka 1:25. Pokrývá dvě části zadání, které první dvě videa nemají:
**Nedodělané funkce** (co běží naživo a co ne) a **Validace s iterací**. Schéma architektury a hlavní algoritmus
ukazuje druhé video, třetí na něj navazuje jeho posledním záběrem.

Hlas, tempo a pravidla jsou stejné jako u druhého videa: Gemini `cs-cz-advisor-1`, asi 5 slabik za sekundu,
„umělá inteligence“ místo „AI“, názvy technologií jen v obraze (API, 3D a PENB vyslovuje foneticky).
Text hlasu je v `vo/script.txt`, obraz skládá `build.py`.

## Rozhodnutí autorů (12. 12. 2026)

- S uživateli se tato verze netestovala, ověřovala se na vstupech. Přesný počet sad vstupů není, ve videu proto žádné číslo není.
- Iterace: první verze skládala 3D model z náčrtů, fotek a skenů RoomPlan, výsledek byl rozbitý, z této verze se vyřadil.
- Umělá inteligence jde jen přes předplatné Codex; plán jsou další předplatná a přístup přes API. Nápad s otevřeným modelem se nezmiňuje.
- Skutečný dům z bety se nezmiňuje. Místo bytového domu je ve videu smyšlený rodinný dům.
- Srovnání s alternativami se vynechává.
- Specialisté: jen že je aplikace pro ně, ne že s nimi byla testována.

## Scény

| Scéna | Čas | Hlas | Obraz |
|---|---|---|---|
| 1 Co běží | 0:00–0:09 | Co z toho dnes opravdu běží? Ruční zadání, kontroly, výpočet i návrh průkazu fungují naplno. | Poslední záběr druhého videa. Diagram zbledne a podle hlasu se rozsvěcují stanice se štítkem **„běží“**. Dráha umělé inteligence zůstane bledá s čárkovaným rámem a štítkem **„s omezením“**. Nahoře panel „Co dnes běží“ s legendou. |
| 2 Omezení | 0:09–0:25 | Umělá inteligence ale zatím funguje jen s jedním placeným předplatným, které musí mít každý uživatel. To je dnes výrazné omezení. Do budoucna chceme přidat další předplatná a hlavně přímé napojení přes API. | Kamera na dráze umělé inteligence. Karta se zámkem **„Vyžaduje předplatné OpenAI Codex“**, „každý uživatel musí mít vlastní“, štítek „dnes výrazné omezení“. Pod dráhou dvě čárkované karty s nápisem **„plán“**: další předplatná a přímé napojení přes API. |
| 3 Co jsme vyřadili | 0:25–0:50 | V první verzi jsme z náčrtů, fotek a skenů místností skládali 3D model budovy. Vstupů bylo moc a často si odporovaly. Stěny na sebe nenavazovaly a některé úplně chyběly. Proto jsme ho z této verze vyřadili a soustředili se na to hlavní: správný výpočet a dokument, který specialistovi ušetří práci. | Kamera sjede na tabuli „první verze“ se štítkem **„ilustrace“**. Náčrt, fotky a sken místností (Apple RoomPlan) se spojí do 3D domu (CSS 3D). Rozpor 10,5 m × 9,9 m, „+ další fotky“. Přední stěna ujede, boční zmizí, štítky „stěny nenavazují“ a „chybí stěna“. Model zešedne, razítko „vyřazeno z této verze“, vedle přijede první strana návrhu průkazu Rodinného domu B. |
| 4 Ověření | 0:50–1:10 | S reálnými uživateli jsme aplikaci zatím netestovali. Ověřovali jsme ji na vstupech: na různých sadách výkresů, zpráv a fotografií i na ručně zadaných domech. Jádro přitom v každé hodině kontroluje energetickou bilanci a ze stejných vstupů spočítá vždy stejný výsledek. | Karta „Test s reálnými uživateli · s touto verzí aplikace · zatím neproběhl“. Nadpis „Ověřeno na vstupech“, stohy výkresů, zpráv, fotografií a ručního zadání (bez počtů). Vpravo skutečný výpočet Rodinného domu B: 8 760 hodin, největší odchylka bilance 0,000 000 000 2 W proti mezi 0,000 1 W, dva výpočty se stejným otiskem `vypocet.json`. |
| 5 Pro koho | 1:10–1:25 | PENB master je nástroj pro energetické specialisty. Podklady a výpočet za ně připraví aplikace, kontrola a podpis průkazu ale zůstávají na nich. | Tabule s názvem a dvěma sloupci: **připraví aplikace** (podklady, hodinový výpočet, nepodepsaný návrh průkazu) a **zůstává na specialistovi** (kontrola, podpis průkazu, odpovědnost). |

## Odkud jsou tvrzení

| Tvrzení | Zdroj |
|---|---|
| Ruční zadání, kontroly, výpočet a návrh PDF běží | Kód aplikace a skutečné běhy z prvního a druhého videa i z tohoto (Rodinný dům B) |
| Umělá inteligence běží jen přes Codex (místní Codex CLI nebo plugin) | `penb-master/studio/agent.py`, `codex_mcp.py`, `bridge.py` |
| Plán: další předplatná a přístup přes API | Autoři, 12. 12. 2026 |
| První verze se 3D modelem, vstupy, rozbité stěny, vyřazení | Autoři, 12. 12. 2026. Kód 3D části (import IFC a RoomPlan) je v repozitáři mimo PENB master |
| Netestováno na lidech, ověřeno na vstupech | Autoři, 12. 12. 2026 |
| Rodinný dům B: třída D, 127,99 kWh/(m²·rok), 189,0 m² | `tools/family_house.py`: kopie aplikace s vlastní datovou složkou, ruční zadání, „Vypracovat PENB“ → `data/house.json`, `data/pdf-p1.png` |
| 8 760 hodin, 41 rovnic, odchylka bilance 2,3 · 10⁻¹⁰ W | `tools/make_core.py … stav/data` → `data/core.json` |
| Stejné vstupy → stejný výsledek | Dva samostatné projekty se stejným zadáním: `vstupy.json` i `vypocet.json` mají stejný SHA-256. PDF se liší jen datem vytvoření, text všech 12 stran je shodný |

## Co je ilustrační

- Celá tabule první verze (scéna 3): náčrt, fotky, sken, 3D model, rozměry 10,5 m × 9,9 m a rozpad modelu. Označeno „ilustrace“. Skutečný snímek 3D modelu autoři nemají.
- Náhledy výkresů, zpráv a fotografií ve scéně 4 jsou kresby, ne skutečné testovací podklady.
- Rodinný dům B je smyšlený dům (stojí to i v jeho průkazu: „smyšlený dům pro video“), jeho výpočet je skutečný.

## Jak se staví

```
cd video
export FILM_PROJECT=stav
../.venv/Scripts/python tools/family_house.py <prázdná složka>              # dům B dvakrát v kopii aplikace -> stav/data/house.json, pdf-p1.png
../.venv/Scripts/python tools/make_core.py <složka výpočtu> <prázdná složka> stav/data   # jádro -> stav/data/core.json
.venv/Scripts/python tools/tts.py && .venv/Scripts/python tools/timeline.py
.venv/Scripts/python stav/build.py
.venv/Scripts/python tools/render.py                                        # -> out/penb-master-stav.mp4
```

`data/diagram.webp` je poslední snímek druhého videa ve dvojnásobném rozlišení (Playwright, DPR 4).
