# STORYBOARD.md: PENB master, product film v2

Remake of v1 per `docs/video/produktove-video-skill/SKILL.md` and the review of 9 Dec 2026 (screenshots in `chyby_videa`):
the app is on screen almost the whole time (1440×810 viewport at 1,2× = 1728×972), the viewer sees exactly where things are clicked and typed,
there are no slides or text blocks, the AI part and the deterministic core are animations, and the film is under 3 minutes.
Removed: "Proč právě teď", "Férové srovnání", "Test s reálnými uživateli", "Ruční převzetí" and the code end card.

Length **2:22.7** (142,67 s), 7 scenes, voice cs-CZ-AntoninNeural (+8 %), -14 LUFS. Cue notation: `w:slovo` = the moment the voice says the word.
Clicks switch the screen instantly (no crossfade); the cursor arrives 0,3 s before each click; camera zooms 1,2–1,75×.

| # | Time | On screen (real UI unless marked) | Motion / cue |
|---|---|---|---|
| **1 Hook** | 0–13,7 | Illustrative drawing, report and owner's note on the desk; "Příprava PENB"; chip "≈ 4–6 h ručního přepisu · odhad"; a desktop form being typed by hand while the matching rows light up on the drawing | sheets fly in 0–0,6 s; typing on "přepisování / zpráv / fotek" |
| | 6,5–13,7 | The real app slides up full screen (S AI, empty project). The ring walks the stepper Podklady → Dotazník → Výpočet → Výsledek; chip "Hodinová metoda · vyhláška 264/2020 Sb. ve znění 222/2024 Sb." | slide-up on "PENB master"; zoom 1,3× on the stepper |
| **2 S AI** | 0–9 | Persona Petr; the owner's three attachments appear on "výkres / technickou / popis"; the cursor drags them into the drop zone → the upload screen (3 files · 266 kB) | drop = instant state change |
| | 9–17 | Zoom 1,35× on the files; SHA-256 chips type out (real hashes of the illustrative files); click "Zpracovat podklady" on "rozbor" → analysis screen | |
| | 18,5–24 | Split: the app shrinks right, the drawing opens left. Lane "AI · čte podklady" is lit. A scan line passes over the drawing, the area, volume and address light up, and the values 210,0 m² and 655 m³ fly into the questionnaire (Ilustrační podklady a hodnoty) | on "á í", "údaje" |
| | 24–33 | The app grows back: the questionnaire with its source link; click → preview of the drawing's area table; then the open group "Identita a rozsah budovy 0/2" and the empty field | zoom 1,55× / 1,3× |
| **3 Ručně** | 0–10 | "Převzato z dokumentace (12)" → click "Ručně" → manual editor; the address is typed (16 chars/s); the cursor runs over Zóna, Obálka, TZB; click "Stěny" | on "editoru", "Stejně", "sekce" |
| | 11–19,8 | Click "Katalog" → the real dialog → pick "Plná pálená cihla 450 mm + EPS 70F 160 mm" → layers replaced, U recomputed 0,2079 ("dopočteno ze skladby") | zoom 1,2 → 1,4 → 1,7× |
| **4 Jádro** | 0–3 | Click "Přepočítat PENB" → the editor shrinks into a card on the left | |
| | 3–11 | Lanes: "AI · čte podklady" is crossed out on "končí", "Jádro · počítá" lights. Deterministic core card with the real input hash; the output "257,81" from the app and from the repeated run (= same result) | on "končí", "Výpočet", "stejné", "výsledek" |
| | 11–19 | Heat map of the real MPO hourly temperature (365 × 24) fills with the hour counter 0 → 8 760; ✓ Hodnocený dům, ✓ Referenční budova | on "osm", "hodnocený", "referenční" |
| | 20,6–30,5 | The real result slides up; zoom 1,4×; ring 122,77 · C on "zateplená", ring 257,81 · G on "elektrokotel", chip "122,77 × 2,1 (faktor elektřiny) = 257,81", ring on the G badge | |
| **5 Výstupy** | 0–5 | Click "Stáhnout návrh PENB" → real PDF pages 1, 3, 4 fan out of the button; "PENB-nepodepsany.pdf · nepodepsaný návrh · 13 stran" | |
| | 5–12,3 | Click "Upravit vstupy" → "Vstupy do výpočtu" → the real inputs table (zoom 1,35×) → click "Stáhnout vstupy JSON" → file chip with the input hash | |
| **6 Co kdyby** | 0–20,5 | Left (large): the editor; the camera zooms 1,4× on the form while Petr clicks. Right (narrow): the owner's question, the A–G scale, the progress bar. Clicks: heat source → heat pump COP 3,4; FVE 5,4 kWp + battery 10 kWh; ventilation with recovery 80 %; "Přepočítat PENB" → progress 8 760 h ✓. Zoom out on "Dům"; marker G 257,81 → B 58,20 → A 49,32. Tag "Varianta · stejný dům · změněny jen TZB · neuloženo" | clicks on "tepelné", "fotovoltaiku", "rekuperaci", "Přepočet"; marker on "Dům…B", "A" |
| **7 Závěr** | 0–3,4 | The real PDF page 1 slides in ("PENB-nepodepsany.pdf · strana 1"); ring on the class scale and the result G · 257,81 | on "výpočet" |
| | 3,4–8,5 | Zoom 1,8× on the empty fields "Údaje pro vydání průkazu"; rings on the ENEX row and the signature row; chip "energetický specialista" | on "Podpis", "enex", "specialistovi" |
| | 8,5–12,8 | Logo lockup "PENB master · Podklady · kontrola · hodinový výpočet · návrh PENB" | hold |

What is real and what is illustrative: `facts.md`.
