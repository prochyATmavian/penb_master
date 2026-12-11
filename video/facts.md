# facts.md: every number and claim on screen, with its source

Rule (from docs/video/tutorial.md): a number that isn't here doesn't go on screen. Anything illustrative carries an on-screen label.
Checked on 10 Dec 2026 against the current app (main b76e508 plus the fix of the building type in the PDF).

## The house: "Bytový dům A" (the app's own anonymized example)
Quantities come from `penb-master/studio/demo_data/vstupy.json` through `tools/house.py`. The app describes the example as the technical values of a reviewed real building with its identity removed. The film shows no real address, owner, scan or photo.
Run: `tools/app_copy.py` creates the project in an EMPTY data folder, completes the form and presses the app's own "Vypracovat PENB" endpoint. Run id, input hash and duration: `data/app-copy.json`. The user's app data are never opened.

| On screen | Value | Field |
|---|---|---|
| Byty, podlaží | 36 bytů, 3 vytápěná NP | `zones.flats`, `zones.uses` |
| Energeticky vztažná plocha | 1 783,7 m² | `area` |
| Vnější vytápěný objem | 5 439,9 m³ | `geometry.volume` |
| Exponovaný obvod | 143,7 m | `perimeter_m`, rounded to one decimal for the drawing |
| Stěny | 14 stěn, 1 039,7 m² (U 0,278 a 0,328) | `schedule.elements` |
| Průměrný součinitel U_em | 0,41 W/(m²·K) → D | `classifications.mean_u` |
| Potřeba tepla na vytápění | 43,76 kWh/(m²·rok) | `annual_heating_need_kwh / area` |
| Celková dodaná energie | 89,61 kWh/(m²·rok) → C | `classifications.delivered` |
| Neobnovitelná primární energie | 123,72 kWh/(m²·rok) → D | `classifications.nonrenewable_primary` |
| "teplo 104,77 + elektřina 18,95 = 123,72" | 80,59 × 1,3 + 9,02 × 2,1 | `carrier_uses` × `carrier_factors` (factors: district heat 1,3, electricity 2,1) |
| Celková třída | D | `energy_class` |
| Hranice tříd (A…F, horní) | 55,1 · 82,7 · 110,2 · 158,5 · 206,7 · 254,9 | `primary_limits`, also PDF p. 1 |
| Vytápění / TV / osvětlení | 58,44 D · 22,27 C · 8,91 D | PDF p. 1 |
| Zdroj tepla | Dálkové teplo, ostatní soustavy | editor › Vytápění |
| PDF | 13 stran, nepodepsaný návrh, vyhláška 264/2020 Sb. ve znění 222/2024 Sb. | the run's `penb.pdf` |
| Otisk vstupů | start and end of `input_hash` | `data/app-copy.json` |
| "hotovo za 10 s", voice "deset sekund" | 10,0 s from start to finish of the job | `data/app-copy.json`, this PC |
| "Opakovaný výpočet 123,72" | baseline recomputed by `tools/variants.py` | `data/variants.json` |

The app's public demo shows 123,76 for this building. The film's run gives 123,72 because the form takes the perimeter with one decimal and glass g 0,63 from the catalogue for the staircase windows. The film uses only its own run.

## What-if variants on the SAME house
`tools/variants.py` takes the saved form of that project, changes only technical systems and runs the same code as "Přepočítat PENB" (`manual.compile_facades` → `facades.calculate`). `tools/capture_ui.py` types the same values (from `tools/house.py`) into the real form without saving.

| Variant | NRPE kWh/(m²·rok) | Class |
|---|---|---|
| Dnes: dálkové teplo, bez FVE | 123,72 | D |
| Tepelné čerpadlo, COP vytápění 3,4, teplá voda 2,6 | 71,88 | B |
| + FVE 30 kWp (střídač 30 kW) a baterie 30 kWh / 15 kW | 50,09 | A |

"o 60 % méně": 1 − 50,09 / 123,72 = 59,5 %. Each calculation took about 8 to 10 s (the building and its reference buildings, 8 760 h each).
Label on screen: "Varianta · stejný dům · změněny jen technické systémy · neuloženo · průběh zrychlen".
The variants say nothing about price, roof space or whether leaving district heating is allowed or worthwhile; the film claims only the class.

## Other claims
| On screen | Value | Source |
|---|---|---|
| App screens | current UI | `tools/capture_ui.py` on the app copy (port 8789) |
| Files in the project | 3 soubory · 317 kB | the app's own count |
| Form filled from the documents ("· převzato"), "Doložené údaje k tomuto oddílu" with the link "vykres-puvodni.pdf, str. 1 · Tabulka ploch · Celkem vytápěná plocha" | as above | rendered by the app from an example extraction (`app_copy.py`) |
| Catalogue pick for "Okna schodiště" | "Dvojsklo · izolační" → U 1,3 and g 0,63 | real editor behaviour; the calculated project uses the same pick |
| "Vyhláška 264/2020 Sb. ve znění od 1. 9. 2024"; voice: "vyhláška od září 2024 počítá s hodinovým výpočtem" | amendment 222/2024 Sb., effective 1 Sep 2024, text "v hodinovém kroku výpočtu" | https://www.tzb-info.cz/docu/clanky/0272/027225_v222-2024.pdf. We do NOT claim the monthly method is banned |
| "nové modely umělé inteligence přečtou i naskenovaný výkres" | general statement about multimodal models | no measured accuracy is claimed |
| Hourly outdoor temperature (heat map) | 8 760 h, −8,7 … 33,2 °C | `validation/penb/mpo-2022/ENB2023-klima_data-csv.csv` → `tools/make_climate.py` |
| 12 monthly columns in scene 1 | monthly means of the same climate data, same colour scale | computed from the same CSV |

## Illustrative (labelled on screen: "ilustrační persona a podklady", "ilustrační data", "Ilustrační podklady a hodnoty", "ilustrace", "odhad")
- Petr and the house manager (personas; the manager's question "Co by udělalo tepelné čerpadlo?").
- The documents `vykres-puvodni.pdf`, `technicka-zprava.pdf`, `popis-spravce.txt` were made for the film (`tools/make_docs.py`). The quantities are the example's; the floor plan and section are a schematic, not the real building. Their SHA-256 on screen is the real hash of those files (`brand/docs/docs.json`).
- The AI result: the screens are the real app, the extraction in them is example data. Codex is not installed on the capture PC, so `capture_ui.py` turns on the app's `codex` flag in the `/studio/catalog` response.
- The scan over the drawing, the values flying into the form, the aged "scan" in scene 1 and the source preview pop-over are animations.
- "≈ 4–6 h ručního přepisu · odhad" and the hand-typed table in the opening: the authors' estimate from the scenario, not measured.

## Removed
v1: "Férové srovnání", "Test s reálnými uživateli", "Ruční převzetí", the code/repo end card and the slide "Proč právě teď" (the Why Now is one sentence with an animation, because the assignment asks for it).
v2: the questionnaire shots, the address typing, the section tour and the "Vstupy do výpočtu" / JSON shot.
v3: the Lysice house (257,81 G → B → A). Its PDF said "Bytový dům" for a family house; the app now takes the type from the form (`facade_report.py`).
