# Druhé video: architektura PENB master

Schválený scénář a hotové video, 11. 12. 2026. Délka 1:54, limit 2:00. Text hlasu je v `vo/script.txt`, obraz skládá `build.py`.
Hlas: stejný jako v prvním videu (Gemini `cs-cz-advisor-1`, asi 4,9 slabiky za sekundu).

## Hlavní myšlenka

Umělá inteligence čte, člověk potvrzuje, jádro počítá. Server řídí každý krok a jako jediný zapisuje.

## Obraz

Celé video je **jeden velký diagram** se třemi drahami (prohlížeč, server, umělá inteligence a vedle ní jádro). Kamera po něm sleduje jeden dům od podkladů k návrhu průkazu a na konci ukáže celek. Vzor je diagram v repozitáři Whisper:
barevné bloky, šipky a mezi bloky vždy **skutečná data**, která jimi tečou (stránka výkresu, údaj s odkazem, výkaz, teploty, třída).
U jádra se otevře spodní panel s detailem, stejně jako u Whisperu.

Tři barvy v legendě po celou dobu: oranžová = umělá inteligence, zelená = člověk, modrá = kód (server a jádro).
Anglické a technické názvy jsou jen v obraze, hlas je neříká, protože je špatně vyslovuje.

```
 PODKLADY      SERVER         UMĚLÁ INT.     SERVER        ČLOVĚK       UMĚLÁ INT.      SERVER        JÁDRO                  SERVER
 PDF, DOCX, -> originál,   -> čte stránky -> jednotky,  -> potvrdí,  -> přepíše do   -> plochy,   -> 97 rovnic × 8 760 h -> PDF + 2× JSON
 fotky, IFC    SHA-256,       (až 3 naráz)   rozsahy,      rozhodne     číselného       orientace,   + referenční budova    + SHA-256
               text a obraz                  povinná pole  rozpory      výkazu          účinnosti    = třída A–G
                                                                └-------- ruční zadání (bez AI) --------^
 Pod tím celou dobu: SQLite (projekty, revize) a soubory (originály, výsledky)
```

## Scény

| # | Čas | Hlas | Obraz |
|---|---|---|---|
| 1 Čtyři části | 0:00–0:15 | PENB master má čtyři části: rozhraní v prohlížeči, server, umělou inteligenci a vlastní výpočetní jádro. Každý krok řídí server. Umělá inteligence mu jen vrací data. | Čtyři bloky se poskládají: Vue · FastAPI · Codex · Python (NumPy, SciPy), pod nimi SQLite a soubory. Šipky vedou vždy přes server. Pak se bloky rozloží do pásu diagramu. |
| 2 Vstup | 0:15–0:28 | Na začátku jsou podklady: výkresy, zprávy a fotografie. Server uloží originály, jejich otisky zapíše do databáze a ze stránek vytáhne text a obrázky. | Ilustrační výkres a zpráva vjedou do bloku „Příjem“. Vypíše se SHA-256, výkres se rozdělí na text a obraz. |
| 3 Rozbor | 0:28–0:43 | Stránky pak čte umělá inteligence, až tři najednou. Odpověď má předepsaný tvar a u každého údaje je místo, odkud pochází. Na webu hledat nemůže a do projektu sama nic nezapíše. | Tři stránky jdou souběžně do oranžového bloku. Ven vypadne záznam: pole, 1 783,7 m², „Tabulka ploch, str. 1“. Štítky: JSON Schema · sandbox read-only · web vypnutý · shell vypnutý. Popisek „místní verze“. |
| 4 Kontrola | 0:43–1:02 | Server zkontroluje jednotky, rozsahy a povinné údaje. Když se dva podklady liší, rozhodne člověk. Potvrzené odpovědi umělá inteligence přepíše do číselného výkazu a server ho znovu ověří. Tím její práce končí. | Údaje projdou kontrolou, jeden (dvě různé hodnoty) odbočí k zelenému bloku „Člověk“ a vrátí se potvrzený. Výkaz 24 konstrukcí dostane zámek s otiskem. Oranžová barva v diagramu zhasne. |
| 5 Jádro | 1:02–1:23 | Dál počítá jen jádro. Z ukázkového domu sestaví 97 rovnic a vyřeší je pro každou hodinu roku. V každé hodině ověří energetickou bilanci. Když nesedí, výpočet se zastaví. Z potřeby tepla pak dopočítá zdroje, teplou vodu a osvětlení. | Otevře se detail: řez domem, stěna jako řetězec 5 uzlů, okno 2 uzly, uprostřed vzduch. Z uzlů vznikne matice 97 × 97. Běží 8 760 hodin, u každé „bilance ✓ < 0,0001 W“. Tohle je hlavní moment, zpomalit. |
| 6 Třída | 1:23–1:33 | Stejný dům spočítá ještě jednou s referenčními vlastnostmi podle vyhlášky a normy. Poměr obou výsledků určí energetickou třídu. | Dva stejné domy vedle sebe: 123,72 ÷ 68,90 = 1,80. Hodnota dopadne na stupnici do pásma D (1,6–2,3). |
| 7 Výstup | 1:33–1:53 | Výstupem je návrh průkazu v PDF a soubory se vstupy a výpočtem. Když se některý dodatečně změní, aplikace výsledek neukáže. Umělá inteligence čte, člověk potvrzuje a jádro počítá. | penb.pdf, vstupy.json, vypocet.json, u každého otisk. Jeden znak v souboru se změní, otisk zčervená. Kamera odjede na celý diagram a světlo projde od vstupu k výstupu. Logo. |

## Odkud jsou tvrzení

| Tvrzení | Zdroj v kódu |
|---|---|
| Model vrací data, zapisuje server | `studio/agent.py` (první řádek modulu), `studio/extract.py` |
| Až tři stránky souběžně, u údaje povinné místo ve zdroji | `studio/extract.py`: `workers = 3`, kontrola `locator` |
| Web a shell vypnuté, sandbox jen pro čtení | `studio/agent.py`, `studio/penb_codex.py`. Platí pro místní verzi a konektor, ne pro plugin v Codexu uživatele |
| Rozpor nebo neúplný údaj jde k člověku | `studio/contract.py`: `form()` |
| Druhá úloha: převod odpovědí na výkaz a jeho kontrola | `studio/facades.py`: `prepare()`, `studio/comparison.py`: `validate()` |
| 97 rovnic | Spočítáno 11. 12. 2026 kódem aplikace: 16 neprůsvitných ploch po 5 uzlech, 8 výplní po 2 a vzduch |
| 8 760 hodin, předtím 744 hodin rozběhu | `backend/epb_research.py` |
| Bilance se kontroluje každou hodinu, mez 0,0001 W, jinak chyba | `backend/epb_research.py` (`ArithmeticError`). Skutečná odchylka u ukázkového domu: 0,000000002 W |
| 123,72 ÷ 68,90 = 1,80, třída D je 1,6–2,3 násobek reference | `vypocet.json` ukázkového domu |
| Změněný soubor se nezobrazí | `studio/server.py`: `results()` porovná SHA-256 |

| Každé číslo výkazu musí být v potvrzených odpovědích, součet ploch musí sedět na obálku | `studio/comparison.py`: `validate()` |
| Matice, teploty uzlů a výkon vytápění po hodinách | `tools/make_core.py` spouští jádro aplikace na ukázkovém domě a jen poslouchá. Výsledek se musí shodovat s `vypocet.json` |
| Otisky podkladů leží v databázi projektu | `studio/evidence.py` (`sha256` u podkladu), `backend/store.py` (tabulka `projects`) |
| Hláška „Otisk nebo revize průkazu nesouhlasí.“ | `studio/server.py`: `results()` |

## Co film netvrdí

- Popisuje souhrnný výpočet (dům s jednou zónou), který ukazuje první video. Ostatní domy jdou podrobnou větví jádra, ta ve filmu není.
- Výsledek je nepodepsaný návrh k odborné kontrole.
- Podklady, údaje z rozboru, rozpor 87 × 90 % a otisk změněného souboru jsou ilustrační. Výpočet, otisky výstupů a třída jsou skutečné.
- Skutečný běh ukázkového domu vznikl ručním zadáním výkazu. Film na jeho číslech ukazuje cestu s umělou inteligencí, jádro je pro obě cesty stejné.
