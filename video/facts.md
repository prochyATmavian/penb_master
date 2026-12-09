# facts.md: every number and claim on screen, with its source

Rule (from docs/video/tutorial.md): a number that isn't here doesn't go on screen. Anything illustrative carries an on-screen label.
Checked on 9 Dec 2026 against the local app (http://127.0.0.1:8788) and runtime data.

## Hero case: nám. Osvobození 213, 679 71 Lysice (real run)
Project `4a2499ff-82c9-4cf6-8660-264e3f64e8b4`, run `bcaf9412-75a7-4cc5-9d97-d96f39d3ecd7`, manual mode (Ručně), summary calculation ("Souhrnný výpočet podle fasád").
Source: `penb-master/runtime/studio/4a2499ff…/facades/bcaf9412…/vypocet.json` + `penb.pdf` + the app's result screen.

| On screen | Value | Field |
|---|---|---|
| Katastr | Lysice [689661], parc. č. st. 112 (výměra 178 m²) | editor › Budova |
| Energeticky vztažná plocha | 210 m² | `area` |
| Vnější vytápěný objem | 655 m³ | editor › Zóna a geometrie (docs + form) |
| Exponovaný obvod | 37,2 m | `perimeter_m` |
| Průměrný součinitel U_em | 0,39 W/(m²·K) → D | `classifications.mean_u` (0.3908) |
| Potřeba tepla na vytápění | 76,18 kWh/(m²·rok) | `annual_heating_need_kwh / area` |
| Celková dodaná energie | 122,77 kWh/(m²·rok) → C | `classifications.delivered` |
| Neobnovitelná primární energie | 257,81 kWh/(m²·rok) → G | `classifications.nonrenewable_primary` |
| Celková třída | G | `energy_class` |
| Faktor elektřiny | 2,1 | `carrier_factors.electricity` |
| Hodnocené hodiny | 8 760 | `operating_hours` |
| Hranice tříd NRPE (A…F, horní) | 54,5 · 81,7 · 108,9 · 156,6 · 204,2 · 251,9 | `primary_limits` (also PDF p. 1) |
| Vytápění / TV / osvětlení | 99,19 D · 18,96 B · 4,61 B | result table |
| Zdroj vytápění | Přímá elektřina (elektrokotel), jeden zdroj | editor › Vytápění |
| Obvodová stěna (V fasáda) | omítka 15 + zdivo 400 (λ 0,25) + EPS 70F 120 (λ 0,039) + omítka 6 mm → U = 0,2052 | editor › Stěny |
| PDF | 13 stran, nepodepsaný návrh, vyhláška 264/2020 Sb. ve znění 222/2024 Sb. | `penb.pdf` |
| Výstupy souhrnného režimu | návrh PENB (PDF, staženo jako `PENB-nepodepsany.pdf`), `vypocet.json`, `vstupy.json` | result screen › Výpočtové podklady |

Not in this run (don't show them as outputs of the hero case): `replay.zip`, `enex-draft.xml`. They exist only in the detailed (native) mode (`server.py:368`).

## What-if variants on the SAME house (recomputed the app's way)
Script: `tools/variants.py`. It takes the hero's saved manual draft, changes only TZB form fields, and runs the same code as the app's "Přepočítat PENB" (`manual.compile_facades` → `facades.calculate`), on a temporary copy of the app database. Nothing is written to the app. The baseline reproduces the real run exactly (257,81 G). The film shows the same form values (`tools/capture_ui.py` fills them in the real UI without saving).
Output: `data/variants.json`.

| Variant (only TZB form fields changed) | NRPE kWh/(m²·rok) | Class | Delivered |
|---|---|---|---|
| Stávající: přímá elektřina, přirozené větrání | 257,81 | G | 122,77 C |
| Tepelné čerpadlo (COP vytápění 3,4 / TV 2,6) + FVE 5,4 kWp (střídač 5 kW) + baterie 10 kWh / 5 kW | 58,20 | B | 120,05 C |
| + rovnotlaké větrání s rekuperací 80 % | 49,32 | A | 102,83 B |

Each calculation took ≈ 7.5–9.4 s on this PC (actual building + 2 reference buildings, 8 760 h each), which backs "během pár sekund".
Label on screen: "Přepočet varianty · stejný dům · změněny jen TZB".

The scenario's "22,4 kWh/(m²·rok) → A" comes from a DIFFERENT house (Komenského 412, project e8d7a82f). We don't use it.

## Film v2 additions (checked 9 Dec 2026)
| On screen | Value | Source |
|---|---|---|
| Catalogue pick on the East facade | "Plná pálená cihla 450 mm + EPS 70F 160 mm" → U 0,2052 → **0,2079** W/(m²·K), status "Neuložené změny" | real client-side editor behaviour, `tools/capture_ui.py` (nothing saved; the later result is the saved run with U 0,2052) |
| Otisk vstupů (input hash) of the hero run | `82d8294d403ef92c…9864e009` | jobs table, run bcaf9412, `input_hash` |
| "Opakovaný výpočet 257,81" | baseline recomputed by `tools/variants.py` = 257,81 G exactly | data/variants.json |
| Hourly outdoor temperature (heat map) | 8 760 h, −8,7 … 33,2 °C, mean 9,33 °C | `validation/penb/mpo-2022/ENB2023-klima_data-csv.csv` → `tools/make_climate.py` |
| "Rozbor podkladů využívá Codex přes OpenAI." | text of the real upload screen | app UI (AI mode) |

## Illustrative (labelled on screen: "Ilustrační podklady", "ilustrační persona", "ilustrace", "odhad")
- Petr and the owner (persona; the owner's question "A co by udělalo tepelné čerpadlo?").
- The three source documents `vykres-puvodni.pdf`, `technicka-zprava.pdf`, `popis-majitele.txt` were made for the film (`tools/make_docs.py`) with the hero house's values. Their SHA-256 on screen is the real hash of those files (`brand/docs/docs.json`).
- AI-mode screens (upload, analysis, questionnaire with "Převzato z dokumentace (12)" and source links): the REAL app UI fed with example data in the browser only. `tools/mock_ai.py` builds the questionnaire with the app's own `studio.contract.form`; `tools/capture_ai.py` serves it to the page via Playwright; nothing is sent to or stored by the app. The hero house has no AI run.
- The extraction animation (scan over the drawing, values flying into the questionnaire) and the source preview pop-over.
- "≈ 4–6 h ručního přepisu · odhad" and the "Výpočetní program · ruční zadání" typing panel in the opening: the authors' estimate from the scenario, not measured.
- The variant recalculation progress is sped up on screen (real runs take ≈ 7.5–9.4 s).

## Removed from v1 (user feedback 9 Dec 2026)
"Proč právě teď", "Férové srovnání", "Test s reálnými uživateli", "Ruční převzetí" and the code/repo end card are gone, so their unchecked claims (competitors, user-test placeholders) no longer appear.
