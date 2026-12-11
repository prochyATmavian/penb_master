# STORYBOARD.md: PENB master, product film v3

v3 (10 Dec 2026) follows the assignment's section "Průběh dema" and the current UI of the app (main b76e508).
The house is "Bytový dům A", the app's own anonymized example with 36 flats (it replaced the Lysice house on 10 Dec 2026).
One person, one house, one continuous scenario: **Vstup → Magie → Výsledek**, then the what-if. No login, no menus, no loading screens.
The app is on screen almost the whole time (1440×810 viewport at 1,2×); the browser bar carries the three steps
"1 · Podklady  2 · AI a výpočet  3 · Průkaz" with the current one lit.

Length **2:44** (163,78 s), 7 scenes, -14 LUFS. Voice since v3.1: Gemini 3.8 Flash TTS `cs-cz-advisor-1` at about 4,9 syllables a second (the old Edge voice read 6,0; the user found it too fast). Cue notation: `w:slovo` = the moment the voice says the word.

## How the film answers the assignment
| Requirement | Where | How |
|---|---|---|
| Concrete person, how they do it today | 0:00–0:10 | Petr, energy specialist, retypes numbers from a drawing and a report into a table by hand |
| Why Now, one sentence | 0:16–0:29 | "nové modely umělé inteligence přečtou i naskenovaný výkres a vyhláška od září 2024 počítá s hodinovým výpočtem": a scanned drawing being read, 12 monthly steps turning into 8 760 hourly ones |
| No login, menus, loading, form filling | 0:29 | starts at the drop zone; the analysis wait is cut; the form arrives filled in |
| Three clear steps | whole film | step indicator in the browser bar; scenes 2 / 3–4 / 5 |
| WHY at every click | voice | "nic netřídí a nic nepřepisuje", "nemusí věřit naslepo", "nemusí ho sestavovat ručně", "nezačíná znovu" |
| Delighter 1 | 1:02–1:09 | a number in the form links to the page of the drawing it came from (pause after it) |
| Delighter 2 | 2:00–2:30 | one changed system, recalculated: D → B → A (pauses of 2,0 s, 1,1 s and 1,3 s); it ends on the scale alone, "123,72 dnes" next to 50,09 |

## Shots
| # | Time | On screen (real UI unless marked) | Cue |
|---|---|---|---|
| **1 Petr a proč teď** | 0,0–9,5 | Persona card, illustrative drawing and report; a table typed by hand row by row while the matching rows light up on the drawing; chip "≈ 4–6 h ručního přepisu · odhad" | výkresů, zpráv, přepisuje, ručně |
| | 9,5–16,5 | The app slides up: the same numbers already in the form; then the result, ring on D | čísla, přečte, spočítá |
| | 16,5–28,6 | Left: the aged scan with a scan line and lit rows. Right: 12 monthly columns turn into the hourly heat map, 12 → 8 760 | modely, naskenovaný, počítá |
| **2 Podklady** | 28,6–46,6 | Three attachments from the house manager are dragged into the drop zone; file chips; SHA-256 types out; click "Zpracovat podklady" | přetáhne, výkres, kryptografický |
| **3 AI** | 46,6–58,0 | The app shrinks right, the drawing opens left; scan; 1 783,7 m² / 5 439,9 m³ / 143,7 m / 14 stěn fly into the form | najít, Plocha, objem, stěny |
| | 58,0–62,0 | The app grows back; zoom on the filled fields, chips "z výkresu" | neopisuje, kontroluje |
| | 62,0–70,2 | **Delighter 1**: open "Doložené údaje k tomuto oddílu" → link "vykres-puvodni.pdf, str. 1" → preview with the row 1 783,7 m² | naslepo, odkaz, stránku |
| | 70,2–79,2 | Windows: U of the staircase windows is missing → Katalog → "Dvojsklo · izolační" → U 1,3 filled | chybí, vybere, vyplní |
| **4 Výpočet** | 79,2–101,0 | Click "Vypracovat PENB"; the app becomes a card; lane AI is crossed out, lane Jádro lights; the core with the input hash; 123,72 twice; heat map fills 0 → 8 760; "hotovo za 10 s" | končí, Tu, vstupy, výsledek, všech, deset |
| **5 Průkaz** | 101,0–120,0 | Result: ring on D, on delivered energy C, on primary energy D with "teplo 104,77 + elektřina 18,95 = 123,72"; click "Stáhnout návrh PENB" → PDF pages fan out, 13 stran | dé, dodaná, primární, návrh |
| **6 Co kdyby** | 120,0–149,8 | Left (large) the editor, right (narrow) the manager's question, progress and the A–G scale. District heat → heat pump, recalculation, D → B; photovoltaics and a battery, second recalculation, B → A; "123,72 → 50,09 · o 60 % méně" | zdroj, přepočítat, Z, fotovoltaiku, baterií, á |
| **7 Závěr** | 149,8–163,8 | PDF page 1; zoom on the empty issue block, ENEX and signature rows; "vyplní a podepíše Petr"; wordmark | Kontrola, podpis, enex |

What is real and what is illustrative: `facts.md`.
