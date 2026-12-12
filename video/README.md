# PENB master · obhajoba (video)

Video podle `docs/video/` (tutorial.md, video-flow-scenar.md, ai-prompty-produkce.md).
Postaveno jen z HTML, CSS, Playwright a FFmpeg: film je jedna HTML stránka, která umí
deterministicky skočit na libovolný čas (`window.seek(t)`), Playwright ji snímek po snímku
vyfotí a FFmpeg z toho udělá MP4 s voiceoverem.

## Struktura

| Cesta | Co obsahuje |
|---|---|
| `facts.md` | Každé číslo ve videu a jeho zdroj (reálné běhy aplikace), co je ilustrace, co je potřeba ověřit |
| `STORYBOARD.md` | Rozpad 7 scén na záběry s časovými značkami (v3) a tabulka, jak film plní zadání |
| `vo/script.txt` | Text voiceoveru (`## scene-NN`, ` \| ` = hranice titulku, `{zobrazeno\|vysloveno}`) |
| `film/index.html`, `film.css` | Celý film: 7 scén, animace jako CSS `@keyframes` |
| `film/engine.js` | Časování z voiceoveru (`@w:slovo`, `@s:n`), kamera, kurzor, počítadla, titulky, `seek(t)` |
| `film/timing.js`, `film/boxes.js` | Generované: časy slov a scén, pozice prvků v zachycených obrazovkách |
| `brand/screens/` | Snímky skutečné aplikace (Playwright, DPR 2, okno 1440×810) a stránky PDF |
| `brand/docs/` | Ilustrační podklady pro režim S AI (výkres, technická zpráva, popis) a jejich SHA-256 |
| `data/app-copy.json`, `data/climate.json` | Ukázkové projekty kopie aplikace, otisk a doba výpočtu; hodinová teplota MPO |
| `data/variants.json` | Přepočty variant TZB pro Bytový dům A (D → B → A) |
| `tools/gemini.py`, `tools/align.py` | Volání Gemini TTS (nahrávky se ukládají do `vo/gemini/`, stejný text nestojí další požadavek) a zarovnání slov na známý text |
| `tools/house.py` | Dům z filmu: Bytový dům A, hodnoty z anonymizované ukázky aplikace |
| `tools/` | Skripty pro build (níže) |

## Build

Python prostředí: `python -m venv .venv` a `.venv/Scripts/pip install playwright pillow faster-whisper`,
pak `.venv/Scripts/playwright install chromium`. FFmpeg musí být v PATH (nebo winget Gyan.FFmpeg).
Hlas potřebuje bezplatný klíč z https://aistudio.google.com/apikey v souboru `video/.env` (`GEMINI_API_KEY=...`, git ho ignoruje).

```
cd video/tools
../.venv/Scripts/python tts.py          # voiceover: Gemini 3.8 Flash TTS, český hlas cs-cz-advisor-1, časy slov lokálně přes faster-whisper -> vo/
../.venv/Scripts/python timeline.py     # časová osa -> film/timing.js, mix -14 LUFS -> out/voiceover.wav
../.venv/Scripts/python make_docs.py    # ilustrační podklady -> brand/docs/ (PDF, PNG, SHA-256)
../.venv/Scripts/python make_climate.py # heatmapa 8 760 h z klimatických dat MPO -> brand/data/climate.png
../../.venv/Scripts/python app_copy.py <dočasná složka>   # aktuální aplikace s PRÁZDNÝMI daty, založí a spočítá dům, port 8789 (nechat běžet)
../.venv/Scripts/python capture_ui.py   # snímky z kopie aplikace -> brand/screens/, film/boxes.js
../../.venv/Scripts/python variants.py  # přepočet variant TZB pro film -> data/variants.json
../.venv/Scripts/python render.py --stills 12,40,95   # kontrolní snímky -> out/stills/
../.venv/Scripts/python render.py --draft             # 960x540 -> out/draft.mp4
../.venv/Scripts/python render.py --workers 2         # 1920x1080 master -> out/penb-master-obhajoba.mp4
```

Aplikace pro snímky běží nad vlastní prázdnou složkou, skutečné projekty se neotevírají. `make_docs.py` a `app_copy.py`
znovu nespouštět bez důvodu: otisky podkladů i vstupů a doba výpočtu se změní a jsou vidět ve filmu. Na Windows potřebuje aplikace `PENB_FONT_DIR`
(složka s `Regular.ttf` a `Bold.ttf`); `app_copy.py` ji nastaví sám.

## Druhý film: architektura

Stejné nástroje, jiný projekt. Přepíná je proměnná `FILM_PROJECT=architektura` (složka `architektura/`, nastavení v `project.json`,
mezivýstupy v `out/architektura/`). Scénář a zdroje tvrzení jsou v `architektura/SCENAR.md`.

```
cd video
export FILM_PROJECT=architektura
.venv/Scripts/python tools/tts.py            # hlas -> architektura/vo/
.venv/Scripts/python tools/timeline.py       # časová osa a mix
../.venv/Scripts/python tools/make_core.py <složka s vypocet.json a vstupy.json> <prázdná složka>   # matice a rok vytápění ze skutečného jádra -> architektura/data/ (PENB_FONT_DIR = složka s fonty aplikace)
.venv/Scripts/python architektura/build.py   # diagram -> architektura/film/index.html
.venv/Scripts/python tools/render.py         # -> out/penb-master-architektura.mp4
```

## Třetí film: stav a ověření

`FILM_PROJECT=stav`, složka `stav/`. Co běží naživo, omezení umělé inteligence, vyřazený 3D model a jak se aplikace
ověřovala. Scénář, zdroje tvrzení a postup stavby jsou v `stav/SCENAR.md`; výsledek `out/penb-master-stav.mp4`.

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
