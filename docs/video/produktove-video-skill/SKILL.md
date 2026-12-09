# Skill: produktové / launch video z HTML + deterministický čas + Playwright + FFmpeg

> **Pro Lukáše (30 s):** Tenhle soubor je „skill“ pro tvého coding agenta (Claude Code). Dej mu ho celý (`/skills/product-video/SKILL.md`, nebo ho prostě vlož do projektu a řekni „řiď se tímhle souborem“). Popisuje, jak z naší webové aplikace postavit produktové video **bez HyperFrames, bez Remotionu, bez placených nástrojů**: scény jsou čisté HTML/CSS/JS řízené jednou funkcí času `seek(t)`, Playwright je snímek po snímku vyfotí a FFmpeg z nich složí MP4 se zvukem. Jádro dokumentu je **rozbor 5 videí, která jsi schválil** – ne jejich design, ale tempo, střihy, energie, typy animací, klikání kurzorem, zoomy a sync se zvukem – a převod těch vzorů do **3+ minutového, pomalejšího** videa, kde je hlavně vidět proklikávání aplikace. Funkčnost pipeline jsem ověřil na boxu (5s demo, viz kap. 18). Na Windows jsem to netestoval (jen Linux), viz poznámky u instalace.
>
> Pět referenčních videí (X): [moritzkremb – Notion, 46 s](https://x.com/moritzkremb/status/2103066071838466494) · [RaphaelAubryy – Howseen, 24 s](https://x.com/RaphaelAubryy/status/2104300246268571733) · [xserart – Litra, 30 s](https://x.com/xserart/status/2107149734100062383) · [arpittalksstuff – Unmute, 48 s](https://x.com/arpittalksstuff/status/2110064437952745656) · [arishinme – drifty MCP, 25 s](https://x.com/arishinme/status/2120714222678212637)

---

# ČÁST A – INSTRUKCE PRO AGENTA

Níže je text adresovaný tobě, agente. Čti všechno, než začneš. Nic nevymýšlej: žádné funkce aplikace, čísla, zákazníky ani loga, které nemáš ze vstupů. Kód v blocích je otestovaný (viz kap. 18) a můžeš ho zkopírovat 1:1; texty videa píšeš česky nebo anglicky podle zadání, kód a komentáře anglicky.

## 1. Účel a kdy to použít

Použij tento skill, když máš vyrobit **produktové / launch / overview video aplikace** (16:9 MP4, 30–240 s) s animovaným reálným UI: krátké titulky, kapitoly s proklikáváním aplikace, kurzor, psaní, počítadla, zoom na detail, závěrečná karta s logem. Cílové video našeho týmu: **3–4 minuty, klidnější než reference, ale se stejnými vzory** (kap. 9). Nepoužívej ho pro talking-head videa ani pro 3D/AI generované záběry.

Pipeline (vše free a lokální):

```
scéna = HTML/CSS/JS, vše počítá window.seek(t)   (žádné časovače, žádné CSS transitions, žádný Math.random)
      → Playwright (headless Chromium) pro každý snímek: seek(t) → 2× rAF → screenshot PNG
      → FFmpeg (stdin pipe) → H.264 MP4 (yuv420p, bt709, faststart)
      → audio: hudba + SFX umístěné na přesné časy → amix → loudnorm (−14 LUFS) → mux AAC
```

## 2. Vstupy – zeptej se, nebo je vyžaduj (checklist)

Než napíšeš první řádek, ověř, že máš tohle. Co chybí, **se zeptej** (jednou, jedním seznamem) a mezitím nic nestav.

| Vstup | Co přesně | Poznámka |
|---|---|---|
| `[APP_NAME]`, `[APP_URL]` | název a veřejná URL (landing) | z landingu vytáhni věty, hodnoty, claimy (citovat doslova) |
| Přístup do aplikace | lokální/dev URL + **demo účet** s ukázkovými daty (nikdy data zákazníků) | bez toho nelze zachytit reálné UI → viz kap. 10 |
| Funkce ke ukázání | 3–4 hlavní „kapitoly“ (např. `[FEATURE_1..4]`) + pro každou 1 věta: *co uživatel chce* a *jaký výsledek uvidí* | bez „výčtu všeho“; každá kapitola je dokončený úkol |
| Obrazovky / nahrávky | PNG screenshoty stavů (2–3× hustota) nebo nahrávky obrazovky | pokud nejsou, vytvoř je podle `capture-plan.md` (kap. 10) |
| Značka | `logo.svg`, 1 akcentní barva + pozadí + text (hex), font(y) jako `.woff2` | když chybí, vyčti z CSS aplikace (computed styles) a barvy potvrď |
| Délka a formát | cílová délka (výchozí 3:30), poměr 16:9 1920×1080, 30 fps | 9:16 verze je samostatný layout, ne ořez |
| Zvuk | licencovaná hudba (soubor + licence) nebo povol syntetický placeholder; voiceover ano/ne | výchozí: bez voiceoveru, hudba + UI zvuky |
| Fakta / claimy | `facts.md`: každé číslo/tvrzení se zdrojem a datem | žádný fakt = žádné číslo ve videu; ilustrativní data označit **„Example data“** |
| CTA | text tlačítka + URL | např. `[CTA]`, `[APP_URL]` |

## 3. Scaffold projektu (vytvoř)

```
product-video/
  SKILL.md                     # tento soubor (kopie)
  brand/  logo.svg  palette.json  fonts/*.woff2  screenshots/<state>.png   # reálné UI @2–3×
  facts.md  capture-plan.md  BEATS.md  STORYBOARD.md
  src/
    kit.js  patterns.js        # kap. 11 (zkopíruj beze změn)
    ui-tokens.css              # barvy, rádius, stíny, písma vyčtené z reálné aplikace
    scene.html                 # kořen: načte kit.js, patterns.js, kapitoly, definuje window.seek
    chapters/00_intro.js  01_<feature>.js  ...  98_recap.js  99_end.js
  tools/  capture.mjs  audio.mjs  sheet.mjs  shoot-states.mjs        # kap. 11
  assets/ audio/bed.mp3  (licence v facts.md)
  out/    stills/  sheets/  draft.mp4  final.mp4
  package.json                 # { "type":"module", "dependencies": { "playwright": "^1.50.0" } }
```

## 4. Workflow s kontrolními body (CP)

Dodržuj pořadí. U každého CP **zastav a počkej na schválení**, pokud není řečeno „udělej bez ptaní“.

1. **CP0 – vstupy.** Projdi kap. 2. Vypiš, co máš a co chybí.
2. **CP1 – `facts.md` + brand.** Přečti landing a aplikaci, vytáhni texty a tokeny (barvy z computed styles, ne z hlavy), ulož `brand/`.
3. **CP2 – `capture-plan.md` + zachycení UI** (kap. 10): pro každý stav příběhu stránka, kroky (kliky/psaní), prvky, na které se bude zoomovat. Zachyť, **prohlédni každý snímek** (popisky vycentrované v tlačítkách, žádná osobní data), uložit jako `brand/screenshots/<kapitola>_<stav>.png`.
4. **CP3 – `STORYBOARD.md` + `BEATS.md`** (kap. 7 a 9): kapitoly, časy v taktech (96 BPM → 1 takt = 2,5 s), u každého beatu přesný text titulku (v uvozovkách), akce kurzoru, zoom, zvuk. Pro každý beat uveď, **který vzor z katalogu (P1–P16)** použiješ. **STOP – čekej na OK.**
5. **CP4 – stills pro schválení.** Postav jen `scene.html` + kapitolu 00 a po jednom klíčovém snímku z každé kapitoly (`node tools/capture.mjs src/scene.html --stills t1,t2,...`), udělej contact sheet a ukaž ho. **STOP.**
6. **CP5 – build po kapitolách.** Jeden soubor = jedna kapitola (jde ji předělat bez dotyku ostatních). Po každé kapitole: `--stills` v klíčových časech + `--range` draft.
7. **CP6 – draft render** (kap. 11): celé video, 960×540 nebo scale 1, `--crf 23`; contact sheet + phone sheet + cut strips (kap. 12). Zhodnoť podle checklistu (kap. 13), skóre 1–10 u každé osy.
8. **CP7 – iterace.** Sepiš 3 nejhorší problémy s časy, oprav **jednu věc na zprávu**, přerenderuj jen dotčený úsek (`--range`), znovu skóruj. Opakuj, dokud každá osa není ≥ 8 (typicky 3–6 kol, kap. 9.5).
9. **CP8 – master:** `capture.mjs` bez `--range`, `--scale 2` (supersampling, ostřejší text), `audio.mjs`, kontrola `ffprobe` + loudness + 1fps sheet **hotového MP4**. Dodej cestu k souboru a pravdivý popis (co je syntetické, co licencované).

---

# ČÁST B – ROZBOR 5 REFERENČNÍCH VIDEÍ (tempo, energie, vzory)

Měřeno z reálných souborů stažených z X (`product/x_<id>.mp4`, varianty 480p–720p; originály jsou podle metadat 1080p / 1080×1350 / 1080×1080). Metody a jejich limity:

- **Střihy / délky sekcí:** ffmpeg + numpy, rozdíl po sobě jdoucích snímků (128×72, šedá). Detekuje jen *tvrdé* střihy a záblesky; spojité morfy a zoomy jako střih nevyjdou. Proto jsem navíc **ručně** přečetl contact sheety (po 0,5–1 s) a z nich sestavil sekce (beaty) s časy. Časy z ručního čtení jsou ±0,25–0,5 s.
- **„Vizuální události“** = shluk snímků s výraznější změnou (práh 0,6 průměrné změny jasu, sloučeno <0,15 s). Je to hrubá metrika citlivá na práh, bereš ji jen **srovnávací** mezi videi.
- **Zvuk:** hlasitost (EBU R128) je změřená spolehlivě; BPM je odhad z autokorelace obálky zvuku (jen u Notion a drifty vyšlo ≈119 a sedí s mřížkou střihů); SFX od hudby jsem automaticky oddělit nedokázal, takže o jednotlivých SFX tvrdím jen to, co je vidět na střizích a na animacích.

## 5. Naměřená čísla

| | Notion (moritzkremb) | Howseen (RaphaelAubryy) | Litra (xserart) | Unmute (arpittalksstuff) | drifty (arishinme) |
|---|---|---|---|---|---|
| Délka / poměr / fps | 46,0 s · 16:9 · 30 | 24,0 s · 4:5 · 60 | 30,1 s · 1:1 · 60 | 47,8 s · 16:9 · 60 | 25,0 s · 16:9 · 60 |
| Sekcí (beatů, ručně) | 11 | 12 | 11 | 8 | 12 |
| Průměr / medián / max sekce | 4,2 / 4,0 / 6 s | 2,0 / 2,0 / 4 s | 2,7 / 3,0 / 6 s | 6,0 / 5,0 / 11 s | 2,1 / 2,3 / 3 s |
| Tvrdé střihy (detekce) | 4: 4,0 · 20,1 · 32,0 · 35,9 s | 2 (flood 8,3–8,5 s) | 19, medián 0,57 s | 7: 19,6 · 20,4 · 20,9 · 29,6 · 32,5 · 33,3 · 44,4 s | 6: 4 · 5 · 7,7 · 12 · 15 · 17 s |
| Střihy na mřížce 0,5 s (±0,1 s) | 3/4 (a všechny na násobcích 4 s) | 1/2 | 16/19 | 1/7 (není na mřížce) | 5/6 |
| Vizuální události /10 s (medián mezery) | 6,7 (1,1 s) | 6,2 (1,8 s) | 11,6 (0,5 s) | 3,1 (2,4 s) | 3,6 (2,4 s) |
| Podíl „klidných“ snímků (změna <0,15) | 52 % | 29 % | 64 % | 38 % | 62 % |
| Hlasitost (integrovaná) | −14,5 LUFS | −13,7 LUFS | −14,0 LUFS | −14,5 LUFS | −14,1 LUFS |
| Tempo hudby (odhad) | ≈119 BPM | nespolehlivé | mřížka 0,5 s = 120 BPM | mimo mřížku | ≈119 BPM |
| Typ | titulkový „motion“ + UI karty | titulkový + dashboardy | karty-slova + UI scény | 3D klávesnice + UI | kurzorové demo |

Co z toho plyne:

- **Všech pět je v −14 LUFS** (−13,7 až −14,5) → cílová hlasitost.
- **Tempo = 120 BPM (0,5 s/doba) u tří videí** (Notion, Litra, drifty). Notion střihá na násobcích 4 s (= 2 takty), Litra na půlsekundách. **Nepřesouvej ale střihy slepě na mřížku**: Unmute (nejklidnější) mřížku nemá a působí dobře.
- **Dvě „rychlosti“:** karty-slova (Litra: nová věc každých 0,5 s) vs. proklikání UI (drifty/Unmute: nová věc každých ≈2,4 s medián). Naše video bude ve druhém režimu, jen ještě pomalejší, a rychlý režim použijeme **jen** pro kapitolové karty a recap.
- **Typická sekce = 2–6 s.** V žádném videu není sekce delší než 11 s a ta nejdelší (Unmute 29–40 s) má uvnitř pohyb (notifikace, text, přepínání).
- **52–64 % času je „klidné“** (držení výsledku) u videí s UI → klid je záměr, ne chyba: výsledek se drží, než se rozhodne další pohyb.

## 6. Beaty jednotlivých videí (s časy)

### 6.1 Notion (46 s) – titulky + UI karty
| Čas | Beat | Mechanika |
|---|---|---|
| 0–4 | Hook: 3 řádky „Docs here. / Chats there. / Tasks everywhere.“ | řádky se **přidávají** po 1,0 s (1,0 / 2,0 / 3,0 s), kolem plují ikony aplikací, poslední řádek má akcentní slovo; tmavé pozadí |
| 4–5 | Logo | tvrdý střih na světlé pozadí, logo (cut na hranici 4 s) |
| 5–8 | „Where teams and agents **Think / Ship** together.“ | pevný prefix, výměnné slovo každou 1,0 s (6 s, 7 s) s akcentní „pilulkou“ |
| 8–14 | „The AI workspace that works for you.“ + UI | titulek, pod ním **vyjede okno aplikace zdola** (board), 6 s |
| 14–20 | Feature 1: „Bring everything into one system of record.“ | tabulka „Meetings“, řádky naběhnou, **chipy/callouty** vyskakují po ≈0,5–1 s |
| 20–26 | Feature 2: vyhledávací pole se **píše** („What are our biggest opportunities in Q2?“, ≈20 znaků/s), pak dashboard, „Get answers, instantly.“ → „… With citations.“ (25 s) | psaní → výsledek → doplnění titulku |
| 26–30 | Feature 3: karta „Coding Agent“ → board „Engineering Tasks“ | karta se zvedne, vedle se otevře board |
| 30–32 | „24/7 Keep work moving with agents.“ | **velké číslo** jako kotva, text pod ním |
| 32–36 | Tmavé pozadí: „Build agents that … resolve tickets in Slack / answer security alerts / automate weekly reports.“ | tvrdý střih na tmavé (32,0 s), výměna konce věty ≈1 s |
| 36–42 | Proof: „Trusted by teams that ship.“ | logo-zeď, pak **tři počítadla** (80→100M, 62 %, 50 %+) naběhnou kolem 39–41 s |
| 42–46 | Závěr | logo, podtitul, **CTA tlačítko** (44 s) + kurzor, jemný glow |

### 6.2 Howseen (24 s, 4:5) – titulek vždy 2 s, uvnitř jedna „věc“
| Čas | Beat | Mechanika |
|---|---|---|
| 0–2,5 | „Your buyers ask AI what to buy. **Is it naming you?**“ | bubliny otázek přilétají po 0,5 s, druhá věta od 1,5 s |
| 2,5–4,5 | „Scan your brand in 30 seconds.“ | vstupní pole, URL se píše, **kliknutí na tlačítko** (≈3,5 s, kurzor + stisk) |
| 4,5–6,5 | „We run your buyers’ prompts on 5 AI engines.“ | strom: prompty se rozvětví na 5 ikon |
| 6,5–8 | „Then we read every answer.“ | karty odpovědí naskočí |
| 8–8,5 | Přechod: modrý kruh zaplaví obraz (**flood**) | 0,5 s |
| 8,5–10 | „Here’s where you stand.“ | **3 počítadla** (2→22, 0→34, →73) 0,5–1 s, kruhové ukazatele |
| 10–12 · 12–14 · 14–16 · 16–18 | tabulka promptů · matice share of voice · zdroje · „From gap to published article“ (tlačítko Publish→zelené) | každý beat ≈2 s, karta **vjede s 3D náklonem**, jedno slovo titulku v akcentní barvě |
| 18–20 | „Any CMS.“ | loga CMS plují |
| 20–24 | Logo + „Get recommended by AI.“ + tlačítko | **4 s držení**, kurzor se objeví a „klikne“ |

### 6.3 Litra (30 s, 1:1) – karty-slova a UI scény
| Čas | Beat | Mechanika |
|---|---|---|
| 0–3 | „Most / reading / apps / just / turn / pages.“ | **celoplošné barevné karty, 1 slovo, 0,5 s každá** (střih na dobu) |
| 3–6 | UI čtečky, text se zvýrazňuje barevnými pruhy (4–5,5 s) | zvýraznění se „dopisuje“ |
| 6–7 · 11,5–12,5 · 17–18 | **Kapitolové karty** „Ask.“ / „Explain.“ / „Listen.“ | 1 s, plná barva, vždy jiná |
| 7–11,5 · 12,5–17 · 18–21,5 | UI scény (4,5 / 4,5 / 3,5 s) | **trvalá spodní lišta** s popiskem („Ask. Orb answers from the page.“) po celou dobu scény |
| 21,5–22 | diagonální **pruhový wipe** | 0,5 s |
| 22–24 | **Recap**: Ask. / Explain. / Listen. / Recap. | 4 karty po 0,5 s |
| 24–30 | „Litra reads … with you.“ → značka se vykreslí → logo | 6 s, poslední ≈2 s klid |

### 6.4 Unmute (48 s) – klidnější, „kamerové“ pohyby
| Čas | Beat | Mechanika |
|---|---|---|
| 0–5 | 3D klávesnice, titulek „Still typing to Claude?“ | pomalý pohyb kamery, titulek jako **spodní třetina** |
| 5–8 | „Tap right ⌥. Say it.“ → klávesa se rozsvítí fialově (7 s) | zaostření na klávesu, fialový záblesk 7,5–8,5 s je přechod |
| 8–15 | editor kódu + hlasový prompt | titulek se mění po 2–4 s („unmute starts it“) |
| 15–20 | „You don’t go to the session. It comes to you.“ → chat | |
| 20–29 | landing + app vedle sebe („Claude Code or Codex. Side by side.“) | scroll, 9 s |
| 29–40 | „A session needs you? Just answer.“ → Slack-like notifikace a odpověď | 11 s: nejdelší sekce, ale uvnitř se děje psaní/odpověď |
| 40–44 | „Every session. One key.“ → „Meet your new favourite key.“ | návrat k 3D klávese |
| 44–48 | Logo + „Press it. Say it. Ship it.“ | 4 s držení |

### 6.5 drifty MCP (25 s) – čisté kurzorové demo (nejbližší našemu cíli)
| Čas | Beat | Mechanika |
|---|---|---|
| 0–2 | titulek / lockup „drifty MCP × Claude“ | 2 s |
| 2–4 | otevře se okno aplikace | zoom do vstupního pole (≈4–5 s) |
| 4–7 | kurzor → „+“ → Connectors → Add connectors → Browse connectors | každý hop 0,5–1 s, **kamera drží ≈2× zoom na cíli** |
| 7–9,5 | karta konektoru, **přepínač** se zapne (8,5–9 s) | tlačítko při hoveru změní barvu, stisk |
| 9,5–12 | nový chat, **psaní** „How much did I focus yesterday?“ (≈19 znaků/s, 10,3–11,9 s) | odpověď naskočí ≈12 s |
| 12–15 | odpověď, **zoom na číslo „4h 23m“** (≈14 s), číslo akcentní | zoom ≈2,5× |
| 15–17,5 | druhý prompt „Compare my focus and drift for each day this past week.“ (≈23 znaků/s) | |
| 17,5–22,5 | **graf** (sloupce narůstají, 18–19 s) → **tabulka** (20–22 s) | postupné vrstvení |
| 22,5–25 | závěrečný lockup | **2,5–3 s klid** |

## 7. Katalog vzorů (pravidla + parametry + kde to vidět)

Zkratky: **N** = Notion, **H** = Howseen, **L** = Litra, **U** = Unmute, **D** = drifty. Čísla „naše“ jsou pro pomalejší 3+ minutové video (kap. 9). Kód používá `kit.js` a `patterns.js` z kap. 11.

| # | Vzor | Reference (kde) | Pravidlo / parametry reference | Naše (pomalejší) | Kód |
|---|---|---|---|---|---|
| P1 | **Žebřík titulků** – řádky se přidávají, nenahrazují | N 1–4 s | 1,0 s na řádek, poslední s akcentním slovem | 2,0–2,5 s na řádek | `P.ladder` |
| P2 | **Karty-slova** | L 0–3 s, recap 22–24 s | 0,5 s/slovo, celoplošná barva, tvrdý střih | jen pro recap/kapitoly, 0,6 s (96 BPM = 1 doba) | střih na době |
| P3 | **Kapitolová karta + trvalá spodní lišta** | L 6–7, 11,5–12,5, 17–18; lišta v UI scénách | karta 1 s, lišta vždy viditelná | karta 1 takt = 2,5 s, lišta se jménem kapitoly | kap. 11.7 (registr kapitol) |
| P4 | **Výměna fráze** (pevný prefix, měnící se konec) | N 5–8 (1 s), N 32–36 (≈1 s) | slovo se mění po 1,0 s, vjezd 0,3 s | 2,0 s, vjezd 0,4 s | `P.swap` |
| P5 | **Vjezd okna/karet** zdola + stagger řádků | N 8–14, H 8,5–10 | spring, stagger 0,08–0,12 s | stagger 0,12–0,18 s, spring k=120–170 | `P.stagger` |
| P6 | **Chipy / callouty** vyskakují | N 14–20, H 6,5–8 | po ≈0,5–1 s, drobný overshoot | po 1,0–1,5 s | `P.stagger` + `E.back` |
| P7 | **Psaní do pole → výsledek** | N 20–24 (≈20 zn/s), D 10,3–12 (≈19), D 15–17,5 (≈23), H 3–4 | pole se zvýrazní → text → odpověď naskočí ≈0,2–0,5 s po posledním znaku | **14–18 zn/s**, max 3 s psaní | `K.typed` |
| P8 | **Počítadla** | H 8,5–9,5; N 30–31, 39–41 | count-up 0,5–1 s, ease-out, tabulární číslice | 1,0–1,4 s, výsledek držet ≥ 2 s | `K.countUp`, `P.num` |
| P9 | **Graf / tabulka se staví** | D 17,5–22,5 | sloupce rostou ≈1 s, pak tabulka | 1,5 s + 1,5 s | `K.prog` + `E.out` |
| P10 | **Kurzor proklikává UI** | D 3,5–10, H 3,5 a 21–24, N 44–46 | hop 0,5–1 s, krátká prodleva, hover změní barvu, stisk (scale ≈0,9), ripple, změna stavu hned | hop 0,8–1,3 s, **prodleva na cíli 0,3–0,4 s před klikem**, výsledek ≥ 1,2 s | `P.cursorAt` |
| P11 | **Zoom-follow** na cíl kurzoru a na detail výsledku | D 4–5, 7, 14 s (≈2×, ≈2,5×) | kamera jede ke kurzoru před klikem, drží, vrací se | zoom 1,4–1,8×, pohyb 1,0–1,4 s, držení ≥ 1,5 s, logaritmická interpolace | `K.camera` |
| P12 | **Přechody** | tvrdý střih na dobu (N 4/20/32/36 s, L), flood (H 8–8,5), pruhový wipe (L 21,5), záblesk barvy (U 7,5–8,5), 3D náklon karty (H 12–14), spojité morfy | přechod trvá 0,3–0,5 s; střih na hranici 2 taktů | přechod 0,5–0,8 s, tvrdé střihy jen na hranicích kapitol | `P.flood`, `P.wipeX` |
| P13 | **Kontinuita prvku** (to, co opouští krok, je vstupem dalšího) | H, N (karta → board) | stejný kontejner mění obsah | stejný kontejner celou kapitolu | `kit.js` |
| P14 | **Proof** – logo-zeď + počítadla, „breadth“ montáž loga | N 36–42, H 18–20 | 6 s | 8–12 s, **jen se zdroji v `facts.md`** | `P.stagger` |
| P15 | **Závěrečná karta** – logo (vykreslí se) → tagline → tlačítko CTA, kurzor klikne, jemný idle | N 42–46, L 24–30, U 44–48, D 22,5–25, H 20–24 | držení 2,5–6 s, nikdy úplně statické | držení ≥ 4–5 s | `P.drift` |
| P16 | **Spodní třetina** – jednořádkový titulek na stejném místě, mění se po 2–4 s | U celé | stejné místo, akcentní sloveso | stejné; mění se po 3–5 s | `P.swap` |

Další pravidla, která se opakují ve všech pěti:

1. **Jedna věc se hýbe naráz**, ostatní drží (N, D, U). Při rychlých beatech (L) se hýbe jen tolik, kolik se dá přečíst za 0,5 s – jedno slovo.
2. **Titulek vždy říká, co se děje, a UI to hned dokazuje** (titulek → akce kurzoru → výsledek). Nikdy tour bez dokončeného úkolu.
3. **Akcentní slovo** v titulku (jedna barva): N, H, U.
4. **Reálné texty z UI** (prompt, názvy sloupců), ne lorem ipsum. Co je ilustrativní, má štítek **„Example data“** (u nás povinně).
5. **Nic nestojí úplně:** i držení má mikropohyb (drift ≤ 1–2 % měřítka, pulz tlačítka), kromě posledního snímku.
6. **Výsledek se drží** (52–64 % času je klidných): krátký pohyb → držení → další pohyb.

## 8. Zvuk – co z reference přebrat

- Hlasitost −14 LUFS (všech pět), peak ≤ −1,5 dBTP.
- Hudba s pulzem: Notion/drifty ≈120 BPM (odhad), Litra střih na půlsekundách. **Naše: 90–100 BPM** (doporučeno 96 → doba 0,625 s, takt 2,5 s), kapitoly po celých taktech.
- **SFX jen na viditelné akce**: klik (kratičký, ≈1,9 kHz), tik na každý znak při psaní (stejná konstanta jako rychlost psaní!), pop při vzniku karty, whoosh na přechod, thump na logo. Všechny SFX umísťuj **z těch samých konstant časů jako animaci** (viz `audio.mjs` v kap. 11.5, `cues`).
- Hudba musí být **aspoň tak dlouhá jako video** (3,5 min). Chyba z praxe: hudba 20 s u 35 s videa. Hudbu zkrátíš/protáhneš na hranicích taktů (`atrim` + `acrossfade`) nebo použiješ delší licencovanou skladbu. Licenci ulož do `facts.md`; nepoužívej hudbu z referenčních videí.

---

# ČÁST C – ADAPTACE NA NAŠE 3+ MINUTOVÉ VIDEO A TECHNIKA

## 9. Naše video: 3:30, klidnější, hlavně proklikání aplikace

### 9.1 Tempo: reference vs. naše (závazná čísla)

| Veličina | Reference (změřeno / přečteno) | **Naše 3+ min video** |
|---|---|---|
| Tempo hudby | ≈120 BPM (N, D, L) | **96 BPM** (doba 0,625 s, takt 2,5 s) |
| Délka beatu / sekce | 2–6 s (medián 2–4 s) | **6–12 s** na beat, kapitola ≈ 37,5 s |
| Nová vizuální událost | medián mezery 0,5–2,4 s | **každé 2,5–4 s**; nikdy > 5 s bez změny |
| Držení titulku | 0,5–1 s na frázi (N, L), 2 s (H) | **2,0–3,0 s** (pravidlo ze skillu anudeepadi: ≥ 0,6 s + 0,3 s na slovo) |
| Psaní | ≈19–23 znaků/s | **14–18 znaků/s**, text ≤ 3 s |
| Hop kurzoru | 0,5–1 s | **0,8–1,3 s**, prodleva před klikem 0,3–0,4 s |
| Zoom na cíl | ≈2× / 2,5× za ≈0,6–1 s | **1,4–1,8×** za **1,0–1,4 s**, držení ≥ 1,5 s |
| Výsledek po kliku | ≈1 s | **≥ 1,2 s** (omnigami: pod 0,9 s nepřijatelné) |
| Přechod | 0,3–0,5 s | **0,5–0,8 s**, tvrdý střih jen na hranici kapitoly |
| Statické držení | do ≈3 s, jinak mikropohyb | do 3 s s mikropohybem (drift 1–2 %) |
| Závěrečná karta | 2,5–6 s | **≥ 5 s** |
| FPS | 30 (N), 60 (ostatní) | 30 (stačí; 60 jen když chceš motion blur) |

### 9.2 Struktura 3:30 (84 taktů při 96 BPM, 1 takt = 2,5 s)

| Čas | Takty | Blok | Obsah | Vzory |
|---|---|---|---|---|
| 0:00–0:05 | 2 | **Hook** | problém slovy uživatele, 2–3 řádky (žebřík), akcentní slovo | P1, P4 |
| 0:05–0:15 | 4 | **Product reveal** | logo → okno aplikace vyjede zdola, 1 věta slibu (`[PROMISE]`) | P5, P12 |
| 0:15–0:30 | 6 | **Mapa videa** | kurzor přejede 4 položky navigace, každá se na 1 takt zvýrazní; „4 věci, které stihneš za 3 minuty“ | P10, P11 |
| 0:30–1:07,5 | 15 | **Kapitola 1** `[FEATURE_1]` | viz 9.3 | P3 + P5–P11 |
| 1:07,5–1:45 | 15 | **Kapitola 2** `[FEATURE_2]` | | |
| 1:45–2:22,5 | 15 | **Kapitola 3** `[FEATURE_3]` | | |
| 2:22,5–3:00 | 15 | **Kapitola 4** `[FEATURE_4]` | | |
| 3:00–3:20 | 8 | **Recap + proof** | 4 karty-slova po 1 době (jména kapitol) → 1 beat se 3 počítadly / logy **jen s fakty** → shrnutí | P2, P8, P14 |
| 3:20–3:30 | 4 | **Závěrečná karta** | logo se vykreslí → tagline → tlačítko `[CTA]` + `[APP_URL]`, kurzor klikne, drží ≥ 5 s | P15 |

### 9.3 Šablona jedné kapitoly (15 taktů ≈ 37,5 s)

| Takty | Čas v kapitole | Beat | Co |
|---|---|---|---|
| 1 | 0–2,5 s | **Kapitolová karta** | číslo + název (`1 · [FEATURE_1]`), 1 věta „co z toho máš“; od teď trvalá spodní lišta s názvem kapitoly + tečkami postupu (P3) |
| 2–5 | 2,5–12,5 s | **A – Otevři a najdi** (klid) | titulek (1 věta) → okno se objeví → kurzor hop → hover → klik → nový stav (instantně, jako v aplikaci) |
| 6–10 | 12,5–25 s | **B – Hlavní úkol** (výška kapitoly) | zoom-follow na pole → psaní (14–18 zn/s) → potvrzení → výsledek naskočí → **zoom na výsledek** a držet ≥ 1,5 s; titulek „co se právě stalo“ |
| 11–14 | 25–35 s | **C – A ještě to** (rychlejší) | 2–3 stavy rychle po sobě (po 1 době = 0,625 s) jako montáž, nebo počítadlo/graf (P8, P9) |
| 15 | 35–37,5 s | **Shrnutí** | 1 věta + výsledné číslo/benefit (jen reálné); tvrdý střih na další kapitolovou kartu |

### 9.4 Jak udržet energii přes 3 minuty

1. **Střídej tři typy beatů:** A *klid* (otevři/najdi), B *soustředění* (zoom + psaní + výsledek), C *montáž* (rychlé stavy po době). Žádná kapitola neběží celá jedním typem.
2. **Kapitolové karty každých ≈ 37 s** jsou reset pozornosti (L jich použil 3 za 30 s). Spodní lišta s tečkami postupu říká „kde jsem“.
3. **Měň měřítko kamery:** široký záběr → zoom → široký. Nikdy dvakrát po sobě zoom ve stejném směru (zoom interpoluj v log prostoru, `K.camera`).
4. **Každá kapitola má jeden „wow“ moment:** počítadlo, graf, který naroste, výsledek, který se „přesune“ do další obrazovky (P13).
5. **Hudba má dynamiku:** intro tišší → kapitola 1 plná → mírné odlehčení uprostřed kapitoly 3 → recap znovu plný. (Když máš jen jednu smyčku, měň hlasitost o 2–3 dB, ne tempo.)
6. **Recap v 3:00** (P2) zrychlí tempo na 0,6 s/slovo (stejně jako L 22–24 s) a vrátí energii před finále.
7. **Pravidlo 5 s:** když se 5 s nic nové neděje, přidej mikropohyb/popisek/kurzor; když se děje moc, zruš jednu věc.
8. **Titulky:** max 7–9 slov, jedna řádka, akcentní slovo; text vždy *před* akcí a po akci zůstane výsledek.

### 9.5 Iterace (realisticky)

Zdroje uvádějí: Howseen launch **5 iterací** (repo howseen-ai), omnigami a anudeepadi doporučují „několik review passů“. Pro 3:30 počítej: storyboard + stills (1 kolo) → v1 draft → **3–6 kol** po jedné změně → master. Pomalejší kroky: zachycení UI (jednou), hudba. Rychlé: `--range` přerenderuje jen dotčených 5–10 s.

## 10. Jak získat reálné UI aplikace

### 10.1 Co zvolit (rozhodovací pravidlo)

| Varianta | Kdy | Plus | Minus |
|---|---|---|---|
| **A. Screenshoty stavů (2–3×) + HTML overlay** *(výchozí)* | webová aplikace, kterou umíš spustit s demo účtem | 100 % pravdivé UI, ostré, deterministické; kurzor/zoom/psaní dodáš v HTML | musíš zachytit každý stav (po kliku, po napsání) |
| **B. UI přestavět v HTML z design tokenů** | UI se musí hodně animovat (řádky, graf, přepínače) nebo nemáš přístup | úplná kontrola, lze animovat po prvcích | riziko, že se liší od reálu → porovnej side-by-side se screenshotem |
| **C. Nahrávka obrazovky → snímky** | animace přímo v aplikaci (grafy, přechody) | reálný pohyb | těžké soubory, nelze zoomovat bez ztráty; jen krátké klipy (≤ 5 s) |

**Doporučení: A + B hybrid.** Stavy bere z reálných screenshotů; prvky, které se mají „dít“ (psaný text, počítadlo, nově přidaná karta, přepínač), nakresli HTML nad screenshotem (zamaskuj původní místo barvou pozadí). Totéž dělá omnigami (zachytit reálné stavy, změna stavu **okamžitě** jako v aplikaci; crossfade skrývá příčinu změny) a howseen (přestavět z pixel-vzorkovaných tokenů, ověřit side-by-side).

### 10.2 `capture-plan.md` (vytvoř)

```
# Capture plan for [APP_NAME]
Viewport 1440x900, scale 3, light theme, DEMO account [DEMO_USER] (sample data only, no customer data)
| id        | page            | steps (click/type/…)                       | targets for camera/cursor (selector)         | used in chapter/time |
| ch1_01    | /dashboard      | –                                          | newBtn: text=New task ; list: [data-testid]  | ch1 beat A           |
| ch1_02    | /dashboard      | click New task ; type "[EXAMPLE TASK]"     | field: #name                                 | ch1 beat B           |
| ch1_03    | /dashboard      | press Enter                                | list                                         | ch1 beat B (result)  |
Review each PNG: labels centred in buttons, no personal data, no dev banners, no cut-off text.
```

### 10.3 Zachycení stavů (skript `tools/shoot-states.mjs`)

Skript uloží PNG ve vysokém DPI a **`boxes.json` se skutečnými souřadnicemi cílů** (CSS px) – podle nich nastav cíle kurzoru a kamery místo odhadování. Přihlášení: jednou se přihlas demo účtem a ulož `ctx.storageState({ path: 'auth.json' })`, pak `"storageState": "auth.json"` v `states.json`. Hesla nikdy nepiš do repozitáře ani do promptu.

Rychlost: Chromium si při běžných screenshotech vystačí s 3× DSF (1440×900 CSS px → 4320×2700 px). Pravidlo hustoty: potřebné DSF ≥ zoom kamery × (zobrazená šířka okna / CSS šířka zachyceného viewportu) × 1,5 (rezerva). U zoomu 1,8× a okna 1400 px široko na 1440 CSS px vychází ≈ 2,6 → použij **3×**.

```bash
node tools/shoot-states.mjs states.json     # -> brand/screenshots/<id>.png + boxes.json
```

### 10.4 Jak to použít ve scéně

- Každý stav = `<img>` (nebo `background-image`) ve stejném rámečku okna. **Přepni stav v čase kliku** (`visibility`/`opacity` 0↔1 podle `t >= tClick`), ne crossfadem.
- Kurzor: SVG šipka `P.cursorAt(t, waypoints)`. Cíle převeď ze `boxes.json`: `x = win.left + (box.x + box.width/2) * s`, kde `s` = zobrazená šířka okna / CSS šířka viewportu.
- Zoom: `K.camera([[t, zoom, cx, cy], …], t)` s cílem ve středu boxu; viz `scene.html` (kamera najede na tlačítko 1,3→2,0 s, drží, vrací se).
- Psaný text a počítadla: HTML nad screenshotem, `K.typed(...)`, `K.countUp(...)`.
- „Example data“: štítek 14 px v rohu okna (viz `#tag` ve `scene.html`).
- Krátký klip z nahrávky (varianta C): `ffmpeg -i rec.mp4 -vf fps=30 frames/%05d.jpg` a ve `seek(t)` nastav `img.src = frames[Math.round(t*30)]` a **`await img.decode()`** (proto je `seek` v `capture.mjs` awaitovaný). Nehraj `<video>` – není deterministické.

## 11. Pipeline: funkční kód

Otestováno na Linuxu (Node 24, Playwright 1.65, Chromium headless shell 159, FFmpeg 7.1) – viz kap. 18. Soubory zkopíruj beze změn; je to kompletní minimum.

**Instalace (jednou):**
```bash
# Node.js >= 20 (testováno 24), FFmpeg v PATH
#   Windows (PowerShell): winget install Gyan.FFmpeg    macOS: brew install ffmpeg    Ubuntu: sudo apt install ffmpeg
npm init -y && npm pkg set type=module
npm install playwright
npx playwright install chromium        # vlastní Chromium, bez přihlašování a bez účtů
ffmpeg -version && node --version
# Systémový Chrome místo staženého Chromia:  PW_CHANNEL=chrome node tools/capture.mjs ...
```
**Příkazy:**
```bash
node tools/capture.mjs src/scene.html --stills 0.5,2.1,3.6               # jen vybrané snímky -> stills/*.png (review)
node tools/capture.mjs src/scene.html out/draft.mp4 --scale 1 --crf 23   # celý draft
node tools/capture.mjs src/scene.html out/part.mp4 --range 12.5,25       # jen úsek (rychlá oprava)
node tools/capture.mjs src/scene.html out/silent.mp4 --scale 2 --crf 16 --workers 4   # master (supersampling 2x)
node tools/audio.mjs out/silent.mp4 out/final.mp4                        # hudba + SFX + loudnorm + mux
node tools/sheet.mjs out/final.mp4 out/sheet.png 1 6 320                 # contact sheet 1 snímek/s, 6 sloupců
```
Rychlost (box, 8 jader): 150 snímků 1080p za ≈ 4,5–9 s při `--workers 4` (≈ 17–33 snímků/s). Pro 3:30 při 30 fps = 6 300 snímků odhad **≈ 3–6 min** na podobném stroji při `--scale 1` (extrapolace, neměřeno), `--scale 2` zhruba 2× déle.

Důležité vlastnosti `capture.mjs`: čeká na `window.ready`, volá `await window.seek(t)` a dva `requestAnimationFrame`, snímek je PNG (JPEG by rozmazal text), snímky teče rourou do FFmpegu (žádné tisíce souborů na disku), víc workerů = víc procesů Chromia se zachováním pořadí snímků, výstup `yuv420p` + `bt709` + `+faststart` (přehraje Windows, telefon, X).

### 11.1 `src/kit.js`
```js
// kit.js - pure time helpers. NO timers, NO Math.random, NO Date.now(): every value is f(t).
(() => {
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const lerp = (a, b, p) => a + (b - a) * p;
const prog = (t, t0, t1) => clamp((t - t0) / (t1 - t0));           // 0..1 progress of a segment

const E = {                                                          // easings: p in 0..1 -> 0..1
  lin: p => p,
  out: p => 1 - Math.pow(1 - p, 3),                                  // decelerate (arrivals)
  in: p => p * p * p,                                                // accelerate (exits)
  io: p => (p < .5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2), // camera / cursor
  expo: p => (p >= 1 ? 1 : 1 - Math.pow(2, -10 * p)),                // fast start, long tail
  back: p => { const c = 1.70158, c3 = c + 1; return 1 + c3 * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2); },
};

// Closed-form damped spring step response 0 -> 1 (seconds since the trigger). zeta<1 = small overshoot.
function spring(s, { k = 170, zeta = 0.75 } = {}) {
  if (s <= 0) return 0;
  const w0 = Math.sqrt(k), wd = w0 * Math.sqrt(1 - zeta * zeta);
  return 1 - Math.exp(-zeta * w0 * s) * (Math.cos(wd * s) + (zeta * w0 / wd) * Math.sin(wd * s));
}

// Keyframes [[t, value], ...] with an easing per segment. Values may be numbers.
function track(keys, t, ease = E.io) {
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i++) {
    if (t <= keys[i][0]) return lerp(keys[i - 1][1], keys[i][1], ease(prog(t, keys[i - 1][0], keys[i][0])));
  }
  return keys[keys.length - 1][1];
}

// Typing: how many characters are visible at time t (constant chars per second, optional pauses).
const typed = (str, t, t0, cps = 16) => str.slice(0, Math.max(0, Math.min(str.length, Math.floor((t - t0) * cps))));
const countUp = (from, to, t, t0, t1, ease = E.out) => Math.round(lerp(from, to, ease(prog(t, t0, t1))));

// Camera zoom: interpolate in LOG space so zoom in/out feel symmetric. keys: [[t, zoom, x, y], ...]
function camera(keys, t) {
  const z = Math.exp(track(keys.map(k => [k[0], Math.log(k[1])]), t));
  return { z, x: track(keys.map(k => [k[0], k[2]]), t), y: track(keys.map(k => [k[0], k[3]]), t) };
}

// Make CSS animations / Web Animations deterministic too (optional): call inside seek(t).
function seekWAAPI(t) {
  document.getAnimations().forEach(a => { a.pause(); a.currentTime = t * 1000; });
}
window.K = { clamp, lerp, prog, E, spring, track, typed, countUp, camera, seekWAAPI };
})();
```

### 11.2 `src/patterns.js`
```js
// patterns.js - reusable pure-time building blocks (needs kit.js). Everything is f(t).
(() => {
const { prog, lerp, E, spring, track, clamp } = K;

// P1 text ladder: lines appear one after another, `step` seconds apart. Returns how many are visible (float: 2.4 = 2 full + 3rd at 40%).
const ladder = (t, t0, step) => Math.max(0, (t - t0) / step + 1);

// P4 phrase swap: fixed prefix, tail changes every `hold` seconds. Returns {i, p}: index, and 0..1 progress of the swap-in animation.
function swap(t, t0, n, hold, inDur = 0.35) {
  const k = Math.max(0, t - t0), i = Math.min(n - 1, Math.floor(k / hold)), p = i === n - 1 && k >= n * hold ? 1 : prog(k - i * hold, 0, inDur);
  return { i, p: E.out(p) };
}

// P5/P6 stagger: i-th element of a group enters `gap` seconds after the previous. Returns spring value 0..1 (can overshoot a little).
const stagger = (i, t, t0, gap = 0.1, o = { k: 200, zeta: 0.78 }) => spring(t - (t0 + i * gap), o);

// P12 circular flood (clip-path). Apply returned CSS to a full-screen element. cx, cy = origin (e.g. the clicked button).
function flood(t, t0, dur, cx, cy, W = 1920, H = 1080) {
  const p = E.io(prog(t, t0, t0 + dur));
  return { clip: `circle(${Math.hypot(W, H) * 1.05 * p}px at ${cx}px ${cy}px)`, on: p > 0 };
}
// P12 diagonal stripe wipe: a skewed bar crosses the screen. Returns translateX in px.
const wipeX = (t, t0, dur, W = 1920) => lerp(-W * 1.3, W * 1.3, E.io(prog(t, t0, t0 + dur)));

// P10 cursor along waypoints [{t, x, y, click?, dwell?}] -> {x, y, down, since}. Travel to wp[i] starts after the previous waypoint's dwell.
function cursorAt(t, wps, defaultDwell = 0.35) {
  let a = wps[0], x = a.x, y = a.y;
  for (let i = 1; i < wps.length; i++) {
    const b = wps[i], from = wps[i - 1], start = from.t + (from.dwell ?? defaultDwell);
    if (t >= start) { const p = E.io(prog(t, start, b.t)); x = lerp(from.x, b.x, p); y = lerp(from.y, b.y, p); a = b; }
  }
  const clicks = wps.filter(w => w.click && w.t <= t);
  const last = clicks.length ? clicks[clicks.length - 1].t : null;
  return { x, y, down: last !== null && t - last < 0.14, since: last === null ? Infinity : t - last };
}

// P8 counter with thousands separator / suffix
const num = (v, { sep = ' ', suffix = '' } = {}) => String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, sep) + suffix;

// Idle drift: nothing is ever fully still (use on holds and end cards). amp in px / scale units.
const drift = (t, amp = 6, period = 6) => Math.sin(2 * Math.PI * t / period) * amp;

window.P = { ladder, swap, stagger, flood, wipeX, cursorAt, num, drift };
})();
```

Použití (výřez z otestované `demo/scene_patterns.html`; obsahuje i žebřík, výměnu fráze, počítadla, wipe):
```js
const n  = P.ladder(t, 0.3, 0.6);                                   // P1: 1 řádek / 0.6 s
const sw = P.swap(t, 1.2, TAILS.length, 0.9);                       // P4: konec věty se mění po 0.9 s -> {i, p}
const s  = P.stagger(i, t, 2.0, 0.12);                              // P5/P6: spring 0..1 pro i-tý prvek
el.textContent = P.num(K.countUp(0, 4200, t, 2.1, 3.1), { sep: ' ' });   // P8: počítadlo
const c  = P.cursorAt(t, [{t:0.6,x:1700,y:900},{t:2.6,x:1450,y:302,click:true,dwell:0.4}]);   // P10 -> {x,y,down,since}
const cam = K.camera([[0,1,960,540],[1.8,1,960,540],[2.6,1.6,1400,330],[3.6,1.6,1400,330],[4.4,1,960,540]], t);  // P11 (log zoom)
world.style.transform = `translate(${960-cam.x*cam.z}px,${540-cam.y*cam.z}px) scale(${cam.z})`;
const f  = P.flood(t, 5.6, 0.5, 1450, 682); flood.style.clipPath = f.clip; flood.style.opacity = f.on ? 1 : 0;   // P12
```

### 11.3 `src/scene.html` – funkční minimální scéna (5 s)
Okno aplikace vyjede, karty se zvednou (stagger), kurzor se přesune na tlačítko, **kamera najede** (zoom), klik s ripple, otevře se dialog, **psaní**, Enter → nová karta (spring) + **počítadlo** 4→5, kamera se vrátí, **flood přechod** na závěrečnou kartu s logem. Všechny hodnoty jsou funkce `t`.
```html
<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>demo scene</title>
<style>
  :root{ --bg:#f5f4ef; --ink:#14141a; --muted:#7b7b86; --accent:#4f46e5; --card:#ffffff; --line:#e6e4dc; }
  *{ box-sizing:border-box; margin:0; padding:0 }
  html,body{ width:1920px; height:1080px; overflow:hidden; background:var(--bg); font-family:Inter,"Segoe UI",system-ui,Arial,sans-serif; color:var(--ink) }
  #stage{ position:absolute; inset:0; overflow:hidden }
  #world{ position:absolute; left:0; top:0; width:1920px; height:1080px; transform-origin:0 0; }  /* camera target */
  .abs{ position:absolute }
  /* headline */
  #headline{ left:160px; top:96px; font-size:84px; font-weight:800; letter-spacing:-2px; line-height:1.05 }
  .wmask{ display:inline-block; overflow:hidden; vertical-align:top; padding-bottom:10px; margin-right:22px }
  .w{ display:inline-block; }
  .acc{ color:var(--accent) }
  /* app window */
  #win{ left:260px; top:300px; width:1400px; height:700px; background:var(--card); border:1px solid var(--line); border-radius:22px;
        box-shadow:0 40px 90px rgba(20,20,40,.18), 0 6px 18px rgba(20,20,40,.08); overflow:hidden }
  #side{ left:0; top:0; width:230px; height:100%; background:#fafaf7; border-right:1px solid var(--line); padding:28px 22px }
  .nav{ height:44px; border-radius:10px; margin-bottom:8px; padding:12px 14px; font-size:18px; color:var(--muted) }
  .nav.on{ background:#eceafd; color:var(--accent); font-weight:600 }
  #top{ left:230px; top:0; right:0; height:86px; border-bottom:1px solid var(--line); padding:0 36px; display:flex; align-items:center; justify-content:space-between }
  #top h2{ font-size:30px; font-weight:700 }
  #counter{ font-size:18px; color:var(--muted); margin-left:14px }
  #counter b{ color:var(--ink); font-variant-numeric:tabular-nums }
  #btn{ background:var(--accent); color:#fff; font-size:20px; font-weight:600; padding:14px 26px; border-radius:12px; position:relative }
  #list{ left:266px; top:120px; width:1100px }
  .card{ position:absolute; left:0; width:1100px; height:96px; background:#fff; border:1px solid var(--line); border-radius:16px; padding:0 28px;
         display:flex; align-items:center; justify-content:space-between; font-size:24px; font-weight:600 }
  .card small{ font-size:16px; font-weight:500; color:var(--muted); display:block; margin-top:4px }
  .chip{ font-size:15px; font-weight:600; padding:6px 14px; border-radius:99px; background:#e9f7ee; color:#1f8a4c }
  .chip.b{ background:#eceafd; color:var(--accent) }
  /* modal */
  #modal{ left:430px; top:200px; width:760px; background:#fff; border:1px solid var(--line); border-radius:20px; padding:30px; box-shadow:0 30px 80px rgba(20,20,40,.25) }
  #modal label{ font-size:15px; color:var(--muted); font-weight:600 }
  #field{ margin-top:10px; height:64px; border:2px solid var(--accent); border-radius:12px; padding:0 18px; font-size:26px; display:flex; align-items:center; box-shadow:0 0 0 5px #4f46e522 }
  #caret{ display:inline-block; width:2px; height:32px; background:var(--ink); margin-left:2px }
  #hint{ margin-top:16px; font-size:15px; color:var(--muted) }
  #tag{ right:26px; bottom:14px; font-size:14px; color:var(--muted) }
  /* cursor + ripple */
  #cursor{ left:0; top:0; width:36px; height:36px; z-index:50;; filter:drop-shadow(0 3px 5px rgba(0,0,0,.35)) }
  .rip{ width:64px; height:64px; border-radius:50%; border:3px solid var(--accent); z-index:49; margin:-32px 0 0 -32px }
  /* transition + end card */
  #flood{ left:0; top:0; width:1920px; height:1080px; background:var(--accent); z-index:60 }
  #end{ left:0; top:0; width:1920px; height:1080px; z-index:70; display:flex; flex-direction:column; align-items:center; justify-content:center; color:#fff }
  #logo{ width:150px; height:150px; border-radius:38px; background:#fff; display:flex; align-items:center; justify-content:center; font-size:92px; font-weight:900; color:var(--accent) }
  #end h1{ font-size:96px; font-weight:800; letter-spacing:-2px; margin-top:34px }
  #end p{ font-size:34px; opacity:.85; margin-top:10px }
  #cta{ margin-top:44px; background:#fff; color:var(--accent); font-size:30px; font-weight:700; padding:20px 44px; border-radius:16px }
</style></head>
<body>
<div id="stage"><div id="world">
  <div id="headline" class="abs"></div>
  <div id="win" class="abs">
    <div id="side" class="abs"><div class="nav on">Tasks</div><div class="nav">Calendar</div><div class="nav">Reports</div><div class="nav">Team</div></div>
    <div id="top" class="abs"><div style="display:flex;align-items:baseline"><h2>This week</h2><span id="counter">Tasks <b id="cnt">4</b></span></div><div id="btn">+ New task</div></div>
    <div id="list" class="abs"></div>
    <div id="modal" class="abs"><label>TASK NAME</label><div id="field"><span id="txt"></span><span id="caret"></span></div><div id="hint">Press Enter to add</div></div>
    <div id="tag" class="abs">Example data</div>
  </div>
  <div id="ripple" class="abs rip"></div>
  <svg id="cursor" class="abs" viewBox="0 0 24 24"><path d="M3 2 L3 19 L8 14.5 L11.5 22 L14.5 20.6 L11 13.2 L18 13 Z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>
</div>
<div id="flood" class="abs"></div>
<div id="end" class="abs"><div id="logo">A</div><h1>Acme Tasks</h1><p>Plan your week in seconds.</p><div id="cta">Try it free →</div></div>
</div>
<script src="kit.js"></script>
<script>
const { prog, lerp, E, spring, track, typed, countUp, camera } = K;
const $ = id => document.getElementById(id);
const FPS = 30, DURATION = 5.0;
window.__duration = DURATION;

// ---- static DOM built once (state is NEVER mutated between frames except via seek) ----
const HEAD = ['Plan', 'your', 'week', 'in', 'seconds.'];
$('headline').innerHTML = HEAD.map((w, i) =>
  `<span class="wmask"><span class="w ${i === 4 ? 'acc' : ''}" id="w${i}">${w}</span></span>`).join('');
const TASKS = [['Design review', 'Today, 10:00', 'Done', ''], ['Write launch notes', 'Today, 14:00', 'In progress', 'b'],
               ['Customer calls', 'Tomorrow', 'Planned', 'b'], ['Update pricing page', 'Friday', 'Planned', 'b']];
const NEW = ['Ship demo video', 'Just now', 'New', 'b'];
const all = [NEW, ...TASKS];
$('list').innerHTML = all.map((c, i) =>
  `<div class="card" id="c${i}"><div>${c[0]}<small>${c[1]}</small></div><span class="chip ${c[3]}">${c[2]}</span></div>`).join('');
$('modal').style.opacity = 0;

// Layout positions of the cards (existing 4 slide down by 112px when NEW arrives at 3.55 s)
const ROW = 112, T_ADD = 3.55;

// Key points (all in world coordinates). Button centre ~ (1660-... ) measured from DOM once fonts are ready.
let BTN = { x: 1500, y: 343 };
function measure() {
  const r = $('btn').getBoundingClientRect();
  BTN = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

// ---- pure frame function ----
window.seek = function (t) {
  // 1) headline: masked word rise, 80 ms stagger, springs
  HEAD.forEach((_, i) => {
    const s = spring(t - (0.10 + i * 0.08), { k: 220, zeta: 0.8 });
    $('w' + i).style.transform = `translateY(${(1 - s) * 110}%)`;
  });
  // 2) window rises + fades in (spring), starts 0.45 s
  const ws = spring(t - 0.45, { k: 120, zeta: 0.85 });
  $('win').style.transform = `translateY(${(1 - ws) * 90}px)`;
  $('win').style.opacity = K.clamp(ws * 1.6);
  // 3) the 4 existing cards stagger-lift (rise + fade) between 0.7 and 1.4 s; after T_ADD they slide down one row
  const slide = E.io(prog(t, T_ADD, T_ADD + 0.35));
  for (let i = 0; i < 4; i++) {
    const s = spring(t - (0.70 + i * 0.12), { k: 200, zeta: 0.78 });
    const y = i * ROW + slide * ROW + ROW;                              // row 0 is reserved for the NEW card
    $('c' + (i + 1)).style.transform = `translateY(${y + (1 - s) * 36}px)`;
    $('c' + (i + 1)).style.opacity = K.clamp(s * 1.4);
  }
  // 4) NEW card: pops in with a spring + 'lift' shadow right after Enter (T_ADD)
  const ns = spring(t - T_ADD, { k: 260, zeta: 0.7 });
  const nc = $('c0');
  nc.style.opacity = t >= T_ADD ? K.clamp(ns * 3) : 0;
  nc.style.transform = `translateY(${ROW * 0 + (1 - ns) * -30}px) scale(${0.96 + 0.04 * ns})`;
  nc.style.boxShadow = `0 ${10 + 14 * (1 - E.out(prog(t, T_ADD + .1, T_ADD + .8)))}px 30px rgba(79,70,229,${0.22 * (1 - E.out(prog(t, T_ADD + .1, T_ADD + .9)))})`;
  // 5) counter ticks 4 -> 5
  $('cnt').textContent = countUp(4, 5, t, T_ADD, T_ADD + 0.3);

  // 6) modal: appears at 2.30 s, typing 2.40-3.30, closes on Enter at T_ADD
  const mIn = E.out(prog(t, 2.25, 2.5)), mOut = E.in(prog(t, T_ADD - 0.05, T_ADD + 0.12));
  $('modal').style.opacity = mIn * (1 - mOut);
  $('modal').style.transform = `translateY(${(1 - mIn) * 24}px) scale(${0.97 + 0.03 * mIn})`;
  const str = typed('Ship demo video', t, 2.45, 17);
  $('txt').textContent = str;
  $('caret').style.opacity = (Math.floor(t * 2) % 2 === 0 || str.length < 15) ? 1 : 0;   // blink = f(t)

  // 7) cursor: keyframed path (x,y), eased segments. Click 1 at 2.05 s on the button, click 2 (Enter 'press') is key-only.
  const cx = track([[0, 1750], [1.2, 1750], [2.0, BTN.x]], t, E.io);
  const cy = track([[0, 1000], [1.2, 1000], [2.0, BTN.y]], t, E.io);
  const hover = prog(t, 1.9, 2.05);
  const press = t > 2.05 && t < 2.2 ? 1 : 0;
  $('cursor').style.transform = `translate(${cx - 3}px, ${cy - 2}px) scale(${press ? 0.88 : 1})`;
  $('cursor').style.opacity = prog(t, 1.15, 1.35) * (1 - prog(t, 2.5, 2.7));
  $('btn').style.transform = `scale(${press ? 0.95 : 1 + 0.03 * hover})`;
  $('btn').style.filter = `brightness(${1 - 0.08 * hover})`;
  // ripple on click
  const rp = prog(t, 2.05, 2.55);
  const rip = $('ripple');
  rip.style.left = BTN.x + 'px'; rip.style.top = BTN.y + 'px';
  rip.style.opacity = rp > 0 && rp < 1 ? 0.8 * (1 - rp) : 0;
  rip.style.transform = `scale(${0.4 + 1.6 * E.out(rp)})`;

  // 8) camera: zoom into the button for the click, hold while typing, ease back after Enter. Log-space zoom.
  const cam = camera([[0, 1, 960, 540], [1.3, 1, 960, 540], [2.0, 1.55, 1290, 500],
                      [3.3, 1.55, 1290, 500], [3.95, 1, 960, 540]], t);
  // transform maps world point (x,y) to screen centre: translate(960-x*z, 540-y*z) scale(z)
  $('world').style.transform = `translate(${960 - cam.x * cam.z}px, ${540 - cam.y * cam.z}px) scale(${cam.z})`;

  // 9) transition: circular flood from screen centre-right (clip-path), then end card content settles
  const fp = E.io(prog(t, 3.95, 4.4));
  const R = Math.hypot(1920, 1080) * 1.05 * fp;
  $('flood').style.clipPath = `circle(${R}px at 1500px 700px)`;
  $('flood').style.opacity = fp > 0 ? 1 : 0;
  const es = spring(t - 4.35, { k: 150, zeta: 0.8 });
  $('end').style.opacity = t > 4.3 ? 1 : 0;
  $('logo').style.transform = `scale(${0.6 + 0.4 * es})`;
  $('end').style.transform = `translateY(${(1 - es) * 30}px) scale(${1 + 0.012 * prog(t, 4.4, 5)})`; // slow drift: never fully static
  $('cta').style.transform = `scale(${1 + 0.02 * Math.sin(Math.max(0, t - 4.6) * 5)})`;
};

// ---- readiness handshake for the capture script ----
Promise.all([document.fonts.ready]).then(() => { measure(); window.seek(0); window.ready = true; });

// ---- optional live preview (the ONLY place a real clock is allowed): open scene.html?play=1 ----
if (new URLSearchParams(location.search).has('play')) {
  let t0; const loop = ts => { t0 ??= ts; window.seek(((ts - t0) / 1000) % DURATION); requestAnimationFrame(loop); };
  requestAnimationFrame(loop);
}
</script></body></html>
```

### 11.4 `tools/capture.mjs`
```js
// capture.mjs - deterministic frame capture: Playwright (headless Chromium) + ffmpeg pipe.
// usage: node capture.mjs [scene.html] [out.mp4] [--fps 30] [--workers 4] [--scale 1] [--crf 16]
//        node capture.mjs scene.html --stills 0.5,2.1,3.6      -> stills/*.png only (review loop)
//        node capture.mjs scene.html out.mp4 --range 2.0,3.5   -> render only a time range
import { chromium } from 'playwright';
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const args = process.argv.slice(2);
const pos = args.filter((a, i) => !a.startsWith('--') && !(args[i - 1] || '').startsWith('--'));
const opt = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : d; };
const scenePath = path.resolve(pos[0] || 'scene.html');
const outPath = path.resolve(pos[1] || 'out/video_silent.mp4');
const FPS = +opt('fps', 30), WORKERS = +opt('workers', 4), SCALE = +opt('scale', 1), CRF = opt('crf', '16');
const W = +opt('width', 1920), H = +opt('height', 1080);
const stills = opt('stills', null), range = opt('range', null);
// Use the system Chrome if PW_CHANNEL=chrome (no download needed); default = Playwright's own Chromium.
const ARGS = ['--font-render-hinting=none', '--force-color-profile=srgb', '--disable-lcd-text', '--disable-gpu'];
const launch = () => chromium.launch({ args: ARGS, ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}) });

async function openPage(browser) {
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: SCALE });
  const page = await ctx.newPage();
  await page.goto(pathToFileURL(scenePath).href);
  await page.waitForFunction('window.ready === true', null, { timeout: 30000 });
  return page;
}
async function frameAt(page, t) {
  await page.evaluate(async t => {
    await window.seek(t);                                                          // seek may be async (e.g. await img.decode())
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));   // let layout/paint settle
  }, t);
  return page.screenshot({ type: 'png', animations: 'disabled', caret: 'initial' });
}

const browser = await launch();
const probe = await openPage(browser);
const DURATION = await probe.evaluate('window.__duration');

if (stills) {                                    // ---- review stills ----
  mkdirSync('stills', { recursive: true });
  for (const t of stills.split(',').map(Number)) {
    const f = `stills/t_${t.toFixed(2).padStart(6, '0')}.png`;
    writeFileSync(f, await frameAt(probe, t)); console.log('wrote', f);
  }
  await browser.close(); process.exit(0);
}

const [r0, r1] = range ? range.split(',').map(Number) : [0, DURATION];
const first = Math.round(r0 * FPS), total = Math.round((r1 - r0) * FPS);
mkdirSync(path.dirname(outPath), { recursive: true });

// ffmpeg reads PNG frames from stdin. yuv420p + bt709 + faststart = plays everywhere (Windows Media Player, phones, X).
const ff = spawn('ffmpeg', ['-y', '-v', 'error', '-f', 'image2pipe', '-framerate', String(FPS), '-i', '-',
  '-vf', `scale=${W}:${H}:flags=lanczos,format=yuv420p`, '-c:v', 'libx264', '-preset', 'medium', '-crf', CRF,
  '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-movflags', '+faststart', outPath],
  { stdio: ['pipe', 'inherit', 'inherit'] });
ff.stdin.on('error', () => {});
const ffDone = new Promise(res => ff.on('close', res));

// Worker pool: N pages render frames out of order; we write them to ffmpeg strictly in order (bounded look-ahead).
// one browser PROCESS per worker: parallel pages inside a single Chromium gave tiny non-reproducible raster differences
const extra = await Promise.all(Array.from({ length: WORKERS - 1 }, async () => { const b = await launch(); return [b, await openPage(b)]; }));
const pages = [probe, ...extra.map(e => e[1])];
const done = new Map(); let next = 0, written = 0; const t0 = Date.now();
async function worker(page) {
  while (true) {
    const i = next; if (i >= total) return;
    if (i - written > WORKERS * 4) { await new Promise(r => setTimeout(r, 5)); continue; }  // backpressure
    next++;
    done.set(i, await frameAt(page, (first + i) / FPS));
  }
}
const pump = (async () => {
  while (written < total) {
    if (!done.has(written)) { await new Promise(r => setTimeout(r, 2)); continue; }
    const buf = done.get(written); done.delete(written);
    if (!ff.stdin.write(buf)) await new Promise(r => ff.stdin.once('drain', r));
    if (++written % 30 === 0) process.stdout.write(`\rframe ${written}/${total}`);
  }
  ff.stdin.end();
})();
await Promise.all([...pages.map(worker), pump]);
await ffDone; await browser.close(); await Promise.all(extra.map(e => e[0].close()));
console.log(`\ndone: ${outPath}  ${total} frames @${FPS}fps in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
```

### 11.5 `tools/audio.mjs` (syntetická hudba + SFX → mix → loudnorm → mux)
Syntetická hudba je **jen placeholder**; do finálního videa dej licencovanou skladbu (`assets/audio/bed.mp3` – nahraď vstup `out/audio/bed.wav` a zkontroluj délku). SFX časy v poli `cues` jsou **stejné konstanty jako ve scéně** (klik 2,05 s, psaní od 2,45 s při 17 zn/s, Enter 3,55 s, flood 3,95 s).
```js
// audio.mjs - synthesize placeholder music + SFX with ffmpeg only, place SFX on exact times, mix, normalize, mux.
// usage: node audio.mjs out/video_silent.mp4 out/final.mp4
// Replace out/audio/bed.wav with a licensed track for the real video (keep the same mix/loudnorm/mux steps).
import { spawnSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
const [video = 'out/video_silent.mp4', final = 'out/final.mp4'] = process.argv.slice(2);
const ff = (...a) => { const r = spawnSync('ffmpeg', ['-y', '-v', 'error', ...a]); if (r.status) throw new Error(r.stderr.toString()); };
mkdirSync('out/audio', { recursive: true });
const DUR = +spawnSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', video]).stdout.toString();

// --- 1) SFX one-shots (mono 48k) ---
ff('-f', 'lavfi', '-i', 'sine=f=1900:d=0.07', '-af', 'afade=t=out:st=0.01:d=0.06,volume=0.9', 'out/audio/click.wav');
ff('-f', 'lavfi', '-i', 'sine=f=3200:d=0.025', '-af', 'afade=t=out:st=0.005:d=0.02,volume=0.5', 'out/audio/tick.wav');
ff('-f', 'lavfi', '-i', 'aevalsrc=sin(2*PI*(380+500*t)*t)*exp(-14*t):d=0.18:s=48000', 'out/audio/pop.wav');
ff('-f', 'lavfi', '-i', 'anoisesrc=d=0.6:c=pink:a=0.6', '-af',
   'highpass=f=500,lowpass=f=5000,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3', 'out/audio/whoosh.wav');
ff('-f', 'lavfi', '-i', 'aevalsrc=0.9*sin(2*PI*(50+110*exp(-30*t))*t)*exp(-6*t):d=0.9:s=48000', 'out/audio/thump.wav');

// --- 2) placeholder music bed: 120 BPM kick + soft chord pad, fade in/out ---
const kick = '0.55*sin(2*PI*(55+120*exp(-40*mod(t,0.5)))*mod(t,0.5))*exp(-9*mod(t,0.5))';
const pad = '0.05*(sin(2*PI*220*t)+sin(2*PI*261.63*t)+sin(2*PI*329.63*t))*(0.8+0.2*sin(2*PI*0.25*t))';
ff('-f', 'lavfi', '-i', `aevalsrc='${kick}+${pad}':d=${DUR}:s=48000`, '-af',
   `afade=t=in:d=0.5,afade=t=out:st=${DUR - 0.8}:d=0.8,volume=0.5`, 'out/audio/bed.wav');

// --- 3) SFX timeline: SAME constants as scene.html (click at 2.05, typing from 2.45 @17cps, Enter at 3.55, flood at 3.95) ---
const cues = [['click', 2.05], ['pop', 0.45], ['pop', 3.55], ['whoosh', 3.85], ['thump', 4.35]];
for (let i = 0; i < 15; i++) cues.push(['tick', 2.45 + i / 17]);
const inputs = ['-i', 'out/audio/bed.wav'], chains = ['[0:a]volume=0.8[bed]']; const labels = ['[bed]'];
cues.forEach(([name, t], i) => {
  inputs.push('-i', `out/audio/${name}.wav`);
  const vol = { click: 0.8, tick: 0.35, pop: 0.6, whoosh: 0.5, thump: 0.9 }[name];
  chains.push(`[${i + 1}:a]aformat=sample_rates=48000:channel_layouts=mono,adelay=${Math.round(t * 1000)},volume=${vol}[s${i}]`);
  labels.push(`[s${i}]`);
});
const filter = chains.join(';') + `;${labels.join('')}amix=inputs=${labels.length}:normalize=0:duration=first,` +
  `aformat=channel_layouts=stereo[a]`;
ff(...inputs, '-filter_complex', filter, '-map', '[a]', '-t', String(DUR), '-ar', '48000', 'out/audio/mix_raw.wav');

// two-pass loudnorm: measure, then apply with the measured values (more accurate than single-pass on short clips)
const T = 'I=-14:TP=-1.5:LRA=11';
const p1 = spawnSync('ffmpeg', ['-nostats', '-i', 'out/audio/mix_raw.wav', '-af', `loudnorm=${T}:print_format=json`, '-f', 'null', '-']).stderr.toString();
const j = JSON.parse(p1.slice(p1.lastIndexOf('{'), p1.lastIndexOf('}') + 1));
ff('-i', 'out/audio/mix_raw.wav', '-af', `loudnorm=${T}:measured_I=${j.input_i}:measured_TP=${j.input_tp}:measured_LRA=${j.input_lra}:measured_thresh=${j.input_thresh}:offset=${j.target_offset}:linear=true`, '-ar', '48000', 'out/audio/mix.wav');

// --- 4) mux: copy video stream, encode AAC ---
ff('-i', video, '-i', 'out/audio/mix.wav', '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', final);
const m = spawnSync('ffmpeg', ['-nostats', '-i', final, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-']).stderr.toString();
console.log('wrote', final); console.log(m.split('\n').filter(l => /^\s+(I:|Peak:)/.test(l)).join('\n'));
```

### 11.6 `tools/sheet.mjs`
```js
// sheet.mjs - contact sheet from ffmpeg (no extra deps): node sheet.mjs out/video.mp4 out/sheet.png [fps=2] [cols=5] [tileW=384]
import { spawnSync } from 'node:child_process';
const [inp, out, fps = '2', cols = '5', tw = '384'] = process.argv.slice(2);
const dur = +spawnSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', inp]).stdout.toString();
const n = Math.ceil(dur * +fps), rows = Math.ceil(n / +cols);
const r = spawnSync('ffmpeg', ['-y', '-v', 'error', '-i', inp, '-vf',
  `fps=${fps},scale=${tw}:-1,tile=${cols}x${rows}:padding=4:color=black`, '-frames:v', '1', out]);
console.log(r.status === 0 ? `wrote ${out}` : r.stderr.toString());
```

### 11.7 `src/scene.html` pro 3+ minuty: registr kapitol (kostra, otestovaná na 2 kapitolách)
Každá kapitola má své okno času (`t0`, `dur` v taktech) a čistou funkci `seek(tLocal)`; v daném čase je viditelná právě jedna (tvrdý střih na hranici taktu). Kapitolu můžeš přepsat bez dotyku ostatních. Do `build()` kapitoly patří DOM (screenshoty stavů, titulky), do `seek()` jen styly jako funkce času.
```html
<!doctype html><html><head><meta charset="utf-8"><title>multi-chapter skeleton</title>
<style>
*{box-sizing:border-box;margin:0;padding:0} html,body{width:1920px;height:1080px;overflow:hidden;background:#f5f4ef;font-family:Inter,"Segoe UI",Arial,sans-serif;color:#14141a}
.chapter{position:absolute;inset:0;visibility:hidden} .abs{position:absolute}
.title{left:160px;top:420px;font-size:120px;font-weight:800;letter-spacing:-3px}
.sub{left:164px;top:580px;font-size:40px;color:#7b7b86}
#progress{left:0;bottom:0;height:8px;background:#4f46e5;z-index:99}
</style></head><body>
<div id="root"></div><div id="progress" class="abs"></div>
<script src="kit.js"></script><script src="patterns.js"></script>
<script>
// ===== chapter registry: each chapter owns a time window and a pure seek(tLocal) =====
const BPM = 96, BEAT = 60 / BPM, BAR = 4 * BEAT;          // 0.625 s / 2.5 s : lay out chapters in whole bars
const CH = [];
const $ = id => document.getElementById(id);
const el = (html) => { const d = document.createElement('div'); d.className = 'chapter'; d.innerHTML = html; $('root').appendChild(d); return d; };

// chapter 0: chapter card (1 bar): number + title, springs in, hard cut out on the bar line
CH.push({ name: 'card-1', t0: 0, dur: BAR, build() { this.el = el(`<div class="abs title" id="ct1">1 · Plan</div><div class="abs sub" id="cs1">Everything for the week in one view</div>`); },
  seek(tl) { const s = spring(tl - 0.1), s2 = spring(tl - 0.25); $('ct1').style.transform = `translateX(${(1 - s) * -80}px)`; $('ct1').style.opacity = K.clamp(s * 2);
             $('cs1').style.opacity = K.clamp(s2 * 2); } });
// chapter 1: a feature walkthrough window (3 bars) - here only a stub with a moving block
CH.push({ name: 'feature-1', t0: BAR, dur: 3 * BAR, build() { this.el = el(`<div class="abs" id="blk" style="left:260px;top:300px;width:1400px;height:500px;border-radius:24px;background:#fff;border:1px solid #e6e4dc"></div>`); },
  seek(tl) { $('blk').style.transform = `translateY(${(1 - spring(tl - 0.2, { k: 120, zeta: .85 })) * 80}px)`; } });
const { spring } = K;
const DURATION = CH.reduce((m, c) => Math.max(m, c.t0 + c.dur), 0); window.__duration = DURATION;
CH.forEach(c => c.build());

window.seek = function (t) {
  for (const c of CH) {                                       // exactly one chapter visible; hard cut on bar lines
    const on = t >= c.t0 && t < c.t0 + c.dur;
    c.el.style.visibility = on ? 'visible' : 'hidden';
    if (on) c.seek(t - c.t0);
  }
  $('progress').style.width = (t / DURATION * 1920) + 'px';    // optional debug bar - remove for final
};
Promise.all([document.fonts.ready]).then(() => { window.seek(0); window.ready = true; });
</script></body></html>
```

### 11.8 `tools/shoot-states.mjs` (zachycení reálné aplikace)
```js
// shoot-states.mjs - capture real app states for the video: node shoot-states.mjs states.json
// Writes brand/screenshots/<id>.png at high DPI + brand/screenshots/boxes.json (CSS-pixel boxes of the elements the camera/cursor will target).
// states.json: { "baseUrl": "...", "storageState": "auth.json"?, "viewport": {"width":1440,"height":900}, "scale": 3,
//   "states": [ { "id":"dash_01", "goto":"/dashboard", "steps":[ {"click":"text=New task"}, {"fill":["#name","Ship demo"]}, {"press":"Enter"}, {"wait":300} ],
//                 "targets": { "newBtn": "text=New task", "list": "[data-testid=task-list]" } } ] }
import { chromium } from 'playwright';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
const cfg = JSON.parse(readFileSync(process.argv[2] || 'states.json', 'utf8'));
const outDir = 'brand/screenshots'; mkdirSync(outDir, { recursive: true });
const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
const ctx = await browser.newContext({
  viewport: cfg.viewport || { width: 1440, height: 900 }, deviceScaleFactor: cfg.scale || 3,
  ...(cfg.storageState ? { storageState: cfg.storageState } : {}),          // log in once with a DEMO account, save with ctx.storageState({path})
  reducedMotion: 'reduce', colorScheme: cfg.colorScheme || 'light' });
const page = await ctx.newPage(); const boxes = {};
for (const s of cfg.states) {
  if (s.goto) await page.goto(new URL(s.goto, cfg.baseUrl).href, { waitUntil: 'networkidle' });
  for (const st of s.steps || []) {
    if (st.click) await page.click(st.click);
    else if (st.fill) await page.fill(st.fill[0], st.fill[1]);
    else if (st.type) await page.locator(st.type[0]).pressSequentially(st.type[1]);
    else if (st.press) await page.keyboard.press(st.press);
    else if (st.hover) await page.hover(st.hover);
    else if (st.wait) await page.waitForTimeout(st.wait);
  }
  await page.evaluate(() => document.fonts.ready);
  await page.addStyleTag({ content: '*{caret-color:transparent!important;animation:none!important;transition:none!important}' });
  await page.screenshot({ path: `${outDir}/${s.id}.png`, animations: 'disabled' });
  boxes[s.id] = {};
  for (const [name, sel] of Object.entries(s.targets || {})) boxes[s.id][name] = await page.locator(sel).first().boundingBox();   // {x,y,width,height} in CSS px
  console.log('shot', s.id);
}
writeFileSync(`${outDir}/boxes.json`, JSON.stringify(boxes, null, 2));
await browser.close();
```

## 12. Review smyčka (still-frame loop)

Před každým plným renderem a po něm. **Dívej se na obrázky (Read), nehádej z kódu.**

```bash
# a) vybrané klíčové snímky (jeden na beat + 0,3 s po něm)
node tools/capture.mjs src/scene.html --stills 2.5,8,14,21,30
# b) přehled celého filmu: 1 snímek / 2 s
node tools/sheet.mjs out/draft.mp4 out/sheets/overview.png 0.5 6 320
# c) čitelnost na telefonu (šířka 360 px)
node tools/sheet.mjs out/draft.mp4 out/sheets/phone.png 1 5 360
# d) pás souvislých snímků přes rychlý pohyb / střih (12 snímků od času T)
ffmpeg -y -ss <T-0.1> -i out/draft.mp4 -vf "scale=320:-1,tile=12x1" -frames:v 1 out/sheets/strip.png
# e) audio
ffmpeg -nostats -i out/final.mp4 -vn -af ebur128=peak=true -f null - 2>&1 | findstr /R "I: Peak:"   # Windows
ffmpeg -nostats -i out/final.mp4 -vn -af ebur128=peak=true -f null - 2>&1 | grep -E "^\s+(I:|Peak:)"   # bash
```

Skóruj **1–10**: hook v prvních 2 s · čitelnost na 360 px · kvalita pohybu (spring, žádné lineární pohyby, žádné „mrtvé“ snímky) · pestrost (nová věc každých 2,5–4 s) · kompozice · přesnost (žádné vymyšlené UI/čísla, „Example data“) · sync zvuku · rytmus kapitol. Napiš **3 nejhorší problémy s časy**. Oprav jednu věc, přerenderuj jen `--range`, znovu skóruj. **Opakuj do ≥ 8 u všeho.** Pak nech skóre udělat **čerstvou session**, která dostane jen snímky a `STORYBOARD.md` (builder přestane vidět vlastní chyby; shrnutí videa z obrázků musí sedět s příběhem).

---

# ČÁST D – PROMPTY (vlož do Claude Code)

## 13. Master prompt

```text
You are the director, animator, sound designer and render engineer for a product video made in code.
Follow /SKILL.md exactly (workflow CP0..CP8, pattern catalogue P1..P16, pacing table 9.1, code in chapter 11).

PRODUCT: [APP_NAME] ([APP_URL]); one-line promise: "[PROMISE]"; audience: [AUDIENCE].
Video: ~[3:30] long, 16:9 1920x1080, 30 fps, 96 BPM grid (1 bar = 2.5 s), music-led, no voiceover [or: voiceover: ...].
Structure: hook (2 bars) -> product reveal (4) -> map of the video (6) -> 4 chapters x 15 bars:
  1 [FEATURE_1]: user goal "[GOAL_1]", result "[RESULT_1]"
  2 [FEATURE_2]: ...
  3 [FEATURE_3]: ...
  4 [FEATURE_4]: ...
-> recap + proof (8) -> logo end card with CTA "[CTA]" (4 bars, hold >= 5 s).
Brand: bg [#BG], text [#TEXT], ONE accent [#ACCENT], font [FONT] (woff2 in brand/fonts), logo brand/logo.svg.
Real UI: I will give you / you will capture screenshots of the real app (demo account [DEMO_ACCOUNT_INFO], sample data only).
Facts: only what is in facts.md. Anything illustrative gets a visible label "Example data". Never invent features, numbers, customers, logos.

Rules: one thing moves at a time; springs (damping ratio >= 0.7), no bounce cartoons, no rainbow gradients/particles/emoji;
text readable at 360 px width; nothing fully static except the final frame; results hold >= 1.2 s;
typing 14-18 chars/s; cursor hop 0.8-1.3 s with 0.3-0.4 s dwell before the click; zoom 1.4-1.8x over 1.0-1.4 s;
state changes happen instantly at the click time (no crossfade between screenshots); hard cuts only on chapter boundaries.
Scene code: only functions of time (window.seek(t)); no timers, no CSS transitions, no Math.random, no video elements.

Work in checkpoints and STOP for my approval at CP0 (inputs), CP3 (STORYBOARD.md + BEATS.md), CP4 (stills contact sheet).
Do not start building chapters before CP4 is approved.
Start now with CP0: list what you have and what is missing.
```

## 14. Prompt pro jednu kapitolu

```text
Build chapter [N] "[FEATURE_N]" in src/chapters/0[N]_[slug].js (15 bars = 37.5 s, t0 = [T0] s). Only this file may change, plus brand/screenshots/ch[N]_*.png.
Use the chapter template (9.3): bar 1 chapter card; bars 2-5 beat A (open/find); bars 6-10 beat B (main task: zoom-follow, typing 14-18 chars/s, result, zoom on result, hold >= 1.5 s);
bars 11-14 beat C (fast montage of 2-3 states, or counter/chart); bar 15 one-sentence summary + real result number (only if in facts.md).
Screens: brand/screenshots/ch[N]_*.png and boxes.json (use real box coordinates for cursor and camera targets).
Exact copy (quoted): card "[CARD_TITLE]" / "[CARD_SUB]"; captions: "[CAPTION_A]" / "[CAPTION_B]" / "[CAPTION_C]"; summary "[SUMMARY]".
Patterns to use: P3, P5, P7, P10, P11 + [P8|P9].
Timeline rule: write every time as a named constant (e.g. T.click1 = [T0] + 4*BAR) so the audio cues in tools/audio.mjs reuse the same numbers.
When done: run `node tools/capture.mjs src/scene.html --stills <one time per beat>`, make a contact sheet, LOOK at it, list 3 problems with timestamps, fix them, and show me the sheet. Do not render the full video yet.
```

## 15. Review prompty

**R1 – Kritik pohybu (nový read-only agent / čerstvá session):**
```text
You are a harsh motion director. You did NOT build this video. Input: out/sheets/overview.png, phone.png, strips, and STORYBOARD.md.
1) Restate in 3 sentences what the video tells and shows, from the frames alone. If it doesn't match STORYBOARD.md, say where it breaks.
2) Score 1-10: hook in first 2 s; readability at 360 px; motion quality (springs, linear moves, dead frames); variety (something new every 2.5-4 s, never >5 s); composition; accuracy (invented UI/numbers, "Example data" labels); sound sync; chapter rhythm/energy over 3 minutes.
3) List the 3 worst problems with timestamps and a MEASURABLE fix each (absolute values, not "a bit bigger").
4) List what is at 9+ and must not be touched. Be specific. Do not edit any files.
```

**R2 – Oprava (builder):**
```text
Apply ONLY fix #1 from the critique: [FIX_1 with timestamp and absolute value]. Freeze everything else (framing and motion elsewhere are right; don't touch them).
Re-render only the affected seconds with --range [A,B], produce a strip/contact sheet, look at it, and show me before/after. One change per message.
```

**R3 – Fakta a pravdivost:**
```text
Audit the video against facts.md. For every on-screen number, claim, logo and UI label list: the frame time, the source in facts.md or the screenshot, and OK/NOT OK.
Anything illustrative must show "Example data". Anything that appears in no source: remove or flag. Do not invent a source.
```

**R4 – Finální QA:**
```text
Check out/final.mp4: ffprobe (h264 + aac, 1920x1080, 30 fps, expected duration), loudness about -14 LUFS (peak <= -1.5 dBTP), a 1 fps contact sheet of the FINAL file (look at every tile; fonts/media can differ from stills),
music length >= video length with a fade-out, SFX on the same frames as the visible actions, end card held >= 5 s. Report problems with timestamps. Then give me the file path and an honest description (what is synthetic, what is licensed).
```

---

# ČÁST E – KONTROLA KVALITY, CHYBY, TEST, ZDROJE

## 16. Quality checklist (před odevzdáním)

☐ Každá kapitola dokončí úkol (titulek → akce → viditelný výsledek) ☐ žádný beat > 5 s bez změny ☐ výsledky drží ≥ 1,2 s ☐ psaní 14–18 zn/s ☐ kurzor se zastaví na cíli před klikem ☐ stav se mění okamžitě při kliku ☐ zoom 1,4–1,8× s držením ≥ 1,5 s ☐ jedna akcentní barva, jedno písmo ☐ text čitelný na 360 px ☐ „Example data“ u ilustrativních dat ☐ žádná vymyšlená čísla/loga (vše v `facts.md`) ☐ hudba ≥ délka videa + fade-out, licence zapsaná ☐ ≈ −14 LUFS, peak ≤ −1,5 dBTP ☐ závěrečná karta ≥ 5 s, nikdy úplně statická ☐ kontrola 1 fps sheetem hotového MP4 ☐ 3 nejhorší problémy opraveny, všechny osy ≥ 8.

## 17. Časté chyby (většinu jsem při testu potkal nebo čerpám z uvedených zdrojů)

| Chyba | Důsledek | Oprava |
|---|---|---|
| `setTimeout`, CSS `transition`/`animation`, `Math.random`, `Date.now()` ve scéně | trhání, různé snímky při opakování | všechno jako funkce `t`; náhodu jen seedovaným PRNG; pro CSS animace `K.seekWAAPI(t)` |
| `const { prog, lerp } = K;` v druhém `<script>` při globálních `const` v `kit.js` | `SyntaxError: Identifier already declared`, `window.ready` se nikdy nenastaví, `capture` čeká 30 s | `kit.js`/`patterns.js` jsou v IIFE a sdílejí se přes `window.K`/`window.P` (viz kód) |
| Fonty se nenačtou včas | jiné písmo ve snímku než v náhledu | `@font-face` z `brand/fonts/*.woff2`, čekat na `document.fonts.ready` před `window.ready` |
| Víc workerů ⇒ snímky nejsou bit-identické | rozdíly ≤ 2/255 na hranách (antialiasing karet), po kódování PSNR ≥ 49 dB, pouhým okem nerozlišitelné | když potřebuješ bit-exact, `--workers 1` (3 opakování stejný hash). Nepřidávej `--deterministic-mode` ani `--disable-threaded-compositing`: v headless shellu jsem tím zaseknul screenshoty |
| Crossfade mezi dvěma screenshoty stavu | divák nevidí, *co* změnu způsobilo | okamžitý přepínač v čase kliku, jak to dělá aplikace |
| Screenshoty jako JPEG | rozmazaný text (4:2:0) | PNG; kódování až FFmpegem |
| Zoom 1,8× na screenshotu 1× | rozmazané UI | zachytit 3× DSF (10.3) |
| Jednoprůchodový `loudnorm` | −15,2 LUFS místo −14 u krátkého klipu | dvouprůchodový (viz `audio.mjs`: −14,6 LUFS) |
| Hudba kratší než video | ticho na konci | hudba ≥ délka, fade-out 0,8–2 s |
| Reference zkopírované 1:1 na 3 minuty | únava, příliš rychle | tabulka 9.1; střídat typy beatů (9.4) |
| Velké `filter: blur`, `backdrop-filter`, blend módy přes celou plochu | pomalý render, rozdíly mezi snímky | nepoužívat (doporučení skillu anudeepadi); pro hloubku stíny a průhlednost |
| Vymyšlené UI/čísla, loga zákazníků | důvěra, právo | jen `facts.md` a reálné screenshoty; „Example data“ |
| Titulek v poslední sekundě před akcí | divák nestihne přečíst | titulek 0,6 s + 0,3 s/slovo **před** akcí |
| Nulový mikropohyb na držení | video „zamrzne“ | `P.drift`, pulz CTA, pomalý push-in 1–2 % |
| Cesty s mezerami / Windows | `ENOENT` | skripty používají `path.resolve` + `pathToFileURL`; FFmpeg musí být v PATH |

## 18. Výsledek testu pipeline (provedeno na boxu)

- Prostředí: Linux, 8 jader, Node 24.22.1, Playwright 1.65.2 (+ stažený Chromium headless shell 159), FFmpeg 7.1.5. **Windows netestováno** (kód používá `path`/`pathToFileURL` a `spawn('ffmpeg')`, nic specifického pro Linux; FFmpeg instaluj přes `winget` nebo ručně do PATH).
- **Demo 5 s** (okno aplikace, stagger karet, kurzor, zoom 1,55×, klik + ripple, psaní, nová karta + počítadlo, flood přechod, závěrečná karta, zvuk): **`/workspace/claude-video-research/demo/demo_5s.mp4`** – 1920×1080, 30 fps, H.264 + AAC stereo, 5,000 s, 150 snímků, ≈ 0,9 MB, −14,6 LUFS, peak −1,3 dBFS. Render snímků 4,5–9,3 s (`--workers 4`).
- Opakovatelnost: `--workers 1` 3× po sobě **stejný hash všech 150 snímků**; `--workers 4` dva běhy se liší jen antialiasingem (min. PSNR 49 dB, žádný snímek pod 40 dB).
- Další ověřeno: `--stills`, `--range 2.0,3.0 --scale 2` (30 snímků, 6,1 s), knihovna vzorů `patterns.js` (žebřík, výměna fráze, stagger, počítadla, kurzor po waypointech + zoom, flood, wipe – `demo/scene_patterns.html`), registr kapitol (`demo/scene_chapters.html`), `shoot-states.mjs` na zkušební stránce (PNG 2×, `boxes.json`).
- Soubory: `/workspace/claude-video-research/demo/` (`scene.html`, `kit.js`, `patterns.js`, `capture.mjs`, `audio.mjs`, `sheet.mjs`, `shoot-states.mjs`, `scene_patterns.html`, `scene_chapters.html`, `out/`).
- **Neověřeno:** běh na Windows; render celých 3:30 (jen extrapolace); jak aplikace Lukáše vypadá (přizpůsobí se v CP2).

## 19. Zdroje (otevřeno / přečteno 9. 12. 2026)

- Referenční videa (X): [moritzkremb](https://x.com/moritzkremb/status/2103066071838466494) · [RaphaelAubryy](https://x.com/RaphaelAubryy/status/2104300246268571733) · [xserart](https://x.com/xserart/status/2107149734100062383) · [arpittalksstuff](https://x.com/arpittalksstuff/status/2110064437952745656) · [arishinme](https://x.com/arishinme/status/2120714222678212637)
- Pravidla a pipeline `seek(t)` + Playwright + ffmpeg (MIT): [howseen-ai/claude-motion-design](https://github.com/howseen-ai/claude-motion-design) (zdroj: beat map, 4 stills před renderem, critique loop 1–10, „Example data“, hloubka subframe blur, loudness −14 LUFS).
- Metoda „příběh → reálné obrazovky → kód → review jako editor → render“: [omnigami guide](https://omnigami.ai/guides/launch-video-with-claude-code) (výsledek ≥ 0,9 s, zachytávání 3× hustota, contact/phone sheet; jejich skill vyžaduje účet a omezuje redistribuci – nepoužíváme ho, jen metodu).
- Craft pravidla (hook do 2 s, držení titulku, „professional vs. AI slop“): [anudeepadi/launch-video-skills](https://github.com/anudeepadi/launch-video-skills) (MIT).
- Esej o „harness“ (brief, reference, critique loop): [nex-ai guide](https://nex-ai.co/en/guides/opus-5-5-ai-video-harness-guide/).
- Volitelná alternativa (jedna řádka, **nepoužíváme**): HyperFrames od HeyGen, Apache-2.0 – [product launch video guide](https://hyperframes.heygen.com/guides/product-launch-video).
- Hudba: používej jen skladby s licencí, kterou si ověříš (např. Mixkit – [licence](https://mixkit.co/license/), je třeba ji přečíst a zapsat do `facts.md`); hudbu z referenčních videí nepoužívej.
- Podrobnosti měření: `/workspace/claude-video-research/analysis/` (`measure.py`, `events.py`, `measure.json`, `events.json`, contact sheety `sheet_*.jpg`).
