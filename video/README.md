# PENB master · obhajoba (video)

Video podle `docs/video/` (tutorial.md, video-flow-scenar.md, ai-prompty-produkce.md).
Postaveno jen z HTML, CSS, Playwright a FFmpeg: film je jedna HTML stránka, která umí
deterministicky skočit na libovolný čas (`window.seek(t)`), Playwright ji snímek po snímku
vyfotí a FFmpeg z toho udělá MP4 s voiceoverem.

## Struktura

| Cesta | Co obsahuje |
|---|---|
| `facts.md` | Každé číslo ve videu a jeho zdroj (reálné běhy aplikace), co je ilustrace, co je potřeba ověřit |
| `STORYBOARD.md` | Rozpad 7 scén na záběry s časovými značkami (v2, produktové video) |
| `vo/script.txt` | Text voiceoveru (`## scene-NN`, ` \| ` = hranice titulku, `{zobrazeno\|vysloveno}`) |
| `film/index.html`, `film.css` | Celý film: 7 scén, animace jako CSS `@keyframes` |
| `film/engine.js` | Časování z voiceoveru (`@w:slovo`, `@s:n`), kamera, kurzor, počítadla, titulky, `seek(t)` |
| `film/timing.js`, `film/boxes.js` | Generované: časy slov a scén, pozice prvků v zachycených obrazovkách |
| `brand/screens/` | Snímky skutečné aplikace (Playwright, DPR 2, okno 1440×810) a stránky PDF |
| `brand/docs/` | Ilustrační podklady pro režim S AI (výkres, technická zpráva, popis) a jejich SHA-256 |
| `data/ai-mock.json`, `data/climate.json` | Ukázkový dotazník (kód aplikace `contract.form`), hodinová teplota MPO |
| `data/variants.json` | Přepočty variant TZB na kopii databáze (G → B → A) |
| `tools/` | Skripty pro build (níže) |

## Build

Python prostředí: `python -m venv .venv` a `.venv/Scripts/pip install playwright edge-tts pillow`,
pak `.venv/Scripts/playwright install chromium`. FFmpeg musí být v PATH (nebo winget Gyan.FFmpeg).

```
cd video/tools
../.venv/Scripts/python tts.py          # voiceover: Edge TTS cs-CZ-AntoninNeural + časy slov -> vo/
../.venv/Scripts/python timeline.py     # časová osa -> film/timing.js, mix -14 LUFS -> out/voiceover.wav
../.venv/Scripts/python make_docs.py    # ilustrační podklady -> brand/docs/ (PDF, PNG, SHA-256)
../../.venv/Scripts/python mock_ai.py   # ukázkový dotazník S AI (Python aplikace) -> data/ai-mock.json
../.venv/Scripts/python make_climate.py # heatmapa 8 760 h z klimatických dat MPO -> brand/data/climate.png
../.venv/Scripts/python capture_ui.py   # snímky aplikace (běží na http://127.0.0.1:8788, jen čtení)
../.venv/Scripts/python capture_ai.py   # režim S AI s ukázkovými daty (odpovědi API jen v prohlížeči)
../.venv/Scripts/python variants.py     # přepočet variant TZB na dočasné kopii DB
../.venv/Scripts/python render.py --stills 12,40,95   # kontrolní snímky -> out/stills/
../.venv/Scripts/python render.py --draft             # 960x540 -> out/draft.mp4
../.venv/Scripts/python render.py --workers 2         # 1920x1080 master -> out/penb-master-obhajoba.mp4
```

`capture_ui.py` povolí jen GET požadavky a `preview=true`; žádný zápis do projektů aplikace.

## Náhled v prohlížeči

```
cd video && python -m http.server 8000
```
Otevřít `http://localhost:8000/film/?play` (přehraje s voiceoverem; mezerník pauza, šipky krok),
nebo `film/?t=95.5` pro jeden konkrétní okamžik.

## Kontrola kvality (tutorial.md)

```
ffmpeg -i out/draft.mp4 -vf "fps=2,scale=270:-1,tile=6x5" -frames:v 1 out/contact.png
ffmpeg -i out/draft.mp4 -vf "fps=1,scale=360:-1,tile=5x3" -frames:v 1 out/phone.png
```
