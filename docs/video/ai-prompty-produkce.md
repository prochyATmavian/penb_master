# Zadání a prompty pro tvorbu videa v Claude Code

Tento soubor slouží jako přímý **brief a technická specifikace pro Claude Code**, aby dokázal vytvořit, nastylovat a vyrenderovat celé obhajobové video pro projekt **PENB master** (pomocí **Remotion** / React video kompozic, čisté české typografie, přesných design tokenů aplikace a synchronizovaného hlasu).

---

## 1. Master prompt pro Claude Code (stačí zkopírovat a spustit)

Otevřete **Claude Code** v kořenovém adresáři tohoto repozitáře (`penb_master`) a zadejte mu následující prompt:

```text
Chci vytvořit obhajobové produktové video (~3:45 min, 1920x1080, 30 fps, MP4) pro naši lokální aplikaci PENB master (ve složce penb-master/).

Než začneš kódovat, přečti si prosím kompletní zadání a scénář v:
- docs/video/README.md
- docs/video/video-flow-scenar.md
- docs/video/ai-prompty-produkce.md

Požadavky na realizaci:
1. Vytvoř samostatný video projekt ve složce `video/` pomocí Remotion (TypeScript + React) tak, aby nezasahoval do backendu ani frontendu aplikace.
2. Použij přesné vizuální design tokeny a styl aplikace PENB master z `penb-master/frontend/style.css` (font `Inter` z `penb-master/frontend/assets/inter.woff2`, logo `penb-master/frontend/assets/mark.svg`, barvy `#f3f6fb`, `#14233e`, `#334560`, `#62728a`, `#1857da`, `#1045b5`, `#dce4ef`).
3. Rozděl video přesně do 6 scén podle `docs/video/video-flow-scenar.md` (Scéna 1: Hook + Split-screen Před/Po bez úvodní logo animace; Scéna 2: Hero Case Petr v Lysicích + Why Now; Scéna 3: Vstup -> Magie -> Výsledek na reálném domě nám. Osvobození 213, Lysice; Scéna 4: 2x Aha moment včetně animovaného skoku třídy G -> A; Scéna 5: Architektura + Běží naživo vs. Prototyp + Srovnání s DEKSOFT/Energie/Excel; Scéna 6: Validace + Iterace + Závěr).
4. Všechny UI karty, stupnice A–G, tabulky energií a schémata vykresli čistě programaticky v Reactu/SVG (100 % ostrá česká diakritika), případně vlož připravené obrázky ze složky `video/public/assets/` (pokud existují).
5. Přidej čisté spodní české titulky synchronizované se scénami a připrav podporu pro připojení audio stop voiceoveru ze složky `video/public/audio/` (s automatickým výpočtem délky scén podle délky audia a jemnou hudbou na pozadí -24 dB, pokud je přítomna).
6. Ověř, že jde spustit `npm run studio` pro náhled a `npx remotion render` do finálního `video/out/penb-master-obhajoba.mp4`.
```

---

## 2. Design tokeny a reálná data pro Claude Code (aby video sedělo 1:1 s aplikací)

### Design tokeny (z `penb-master/frontend/style.css`)
- **Písmo:** `Inter` (`penb-master/frontend/assets/inter.woff2`)
- **Logo / značka:** `penb-master/frontend/assets/mark.svg` + text `PENB master`
- **Barvy:**
  - Pozadí plátna: `#f3f6fb`
  - Karty / panely: `#ffffff`, okraj `1px solid #dce4ef`, jemný stín
  - Hlavní text (`--ink`): `#14233e`
  - Sekundární text (`--text`): `#334560`, tlumený (`--muted`): `#62728a`
  - Primární akcent (`--blue`): `#1857da`, tmavší (`--deep`): `#1045b5`, světlý podklad (`--mist`): `#f0f5ff`
- **Energetická škála A–G (český PENB standard):**
  - `A`: `#16803c` · `B`: `#4ca635` · `C`: `#94c11f` · `D`: `#f2d600` · `E`: `#f39200` · `F`: `#e84e1b` · `G`: `#c8102e`

### Skutečná spočítaná data (Hero Case – pro Scény 2, 3 a 4)
Všechna čísla níže pocházejí přímo ze skutečného běhu jádra **PENB master** a oficiálních otevřených dat **ČÚZK (RÚIAN / DKM / DMR 5G / DMP OK / Ortofoto)**:

- **Stávající dům (Hero Case): `nám. Osvobození 213, 679 71 Lysice`**
  - Katastr: k.ú. `Lysice [689661]`, parcela `st. 112` (`178 m²`), zastavěná plocha `114,3 m²`, 2 NP (1. NP + obytné podkroví se 4 střešními okny), 2 byty, přiléhá k sousednímu domu č.p. 149 (exponovaný obvod `37,2 m`).
  - Energeticky vztažná plocha: **`210,00 m²`**, vnější objem: **`655 m³`**.
  - Konstrukce: zateplená fasáda (zdivo 400 mm + 120 mm EPS), novější plastová dvojskla ($U_w = 1{,}25$ / střešní $1{,}35$), sedlová střecha (2010, starší skelná vata).
  - TZB: elektrokotel + elektrický bojler (`160 l`), přirozené větrání, bez FVE.
  - **Výsledek PENB master:**
    - Průměrný součinitel prostupu tepla $U_{em}$: **`0,39 W/(m²·K)`** (**D**)
    - Potřeba tepla na vytápění: **`76,18 kWh/(m²·rok)`**
    - Celková dodaná energie: **`122,77 kWh/(m²·rok)`** (**C**)
    - Neobnovitelná primární energie: **`257,81 kWh/(m²·rok)`** (**G**)
    - Celková třída: **`G`** (kvůli faktoru přímé elektřiny `2,1`)

- **Srovnávací modernizovaná varianta (Aha moment #2 – RD Lysice s TČ + rekuperací + FVE):**
  - TZB: tepelné čerpadlo vzduch–voda (COP `3,4` / `2,6`), rovnotlaké větrání s rekuperací `80 %`, FVE `5,4 kWp` + baterie `10 kWh`.
  - **Výsledek PENB master:**
    - Celková dodaná energie: **`55,85 kWh/(m²·rok)`** (**A**)
    - Neobnovitelná primární energie: **`22,39 kWh/(m²·rok)`** (**A**)
    - Výroba FVE: **`5 472,9 kWh/rok`**, využití v TZB: **`2 033,8 kWh/rok`**
    - Celková třída: **`A`**

---

## 3. Doporučená struktura Remotion projektu pro Claude Code

```text
video/
├── package.json
├── remotion.config.ts
├── public/
│   ├── assets/          # volitelné reálné PNG/PDF výřezy z PENB master + ortofoto ČÚZK
│   └── audio/           # scene-01.mp3 ... scene-06.mp3 + bg-music.mp3 (volitelné)
└── src/
    ├── Root.tsx         # hlavní kompozice PenbMasterDemo (1920x1080, 30 fps)
    ├── theme.ts         # design tokeny z penb-master/frontend/style.css + škála A-G
    ├── data.ts          # centralizovaná data pro Lysice 213, validaci [DOPLNIT] a titulky
    ├── components/
    │   ├── AppWindow.tsx      # čistý rám aplikace PENB master (topbar + přepínač S AI / Ručně)
    │   ├── GradeScale.tsx     # animovaná stupnice A–G s přechodem mezi třídami
    │   ├── MetricTable.tsx    # animovaná tabulka výsledků s highlights
    │   └── Subtitles.tsx      # spodní české titulky
    └── scenes/
        ├── Scene1HookBeforeAfter.tsx
        ├── Scene2HeroWhyNow.tsx
        ├── Scene3ThreeSteps.tsx
        ├── Scene4AhaMoments.tsx
        ├── Scene5ArchitectureCompare.tsx
        └── Scene6ValidationOutro.tsx
```

---

## 4. Volitelné reálné podklady z aplikace (pro vložení do `video/public/assets/`)

Claude Code zvládne většinu obrazovek vykreslit čistě v Reactu, ale autenticitě extrémně pomůže vložit do `video/public/assets/` 3–4 skutečné výstupy přímo z běžící aplikace (`http://127.0.0.1:8788`):

1. **`penb-pdf-page1.png`** – první stránka skutečného vygenerovaného PDF (`PENB-nepodepsany.pdf`) z projektu `nám. Osvobození 213, Lysice` (grafický list A–G).
2. **`penb-ui-result.png`** – čistý screenshot výsledkové stránky `nám. Osvobození 213, Lysice` z prohlížeče (zoom 115 %, bez lišty záložek).
3. **`penb-ui-layers.png`** – screenshot rozbalené skladby stěny v ručním editoru (ukazuje reálnou práci s vrstvami a katalogem).
4. **`lysice-213-ortho.jpg`** – reálné letecké ortofoto ČÚZK domu v Lysicích (použitelné ve Scéně 2 u *Why Now* + *ČÚZK data*).

---

## 5. Čistý text pro český voiceover (rozdělený na 6 audio stop pro Claude Code)

> Doporučení: vygenerujte každý blok zvlášť (např. přes **ElevenLabs** – model *Eleven Multilingual v2*, nebo OpenAI TTS / Edge TTS *cs-CZ-AntoninNeural*) a uložte jako `video/public/audio/scene-01.mp3` až `scene-06.mp3`. Claude Code pak automaticky zjistí délku každé stopy a přesně na ni napasuje délku příslušné scény!

### `scene-01.mp3` (Hook + Před/Po · ~30–35 s)
```text
Stavíme AI asistenta PENB master pro energetické specialisty, který zkracuje přípravu podkladů a výpočet energetického štítku budovy z hodin ručního přepisování na pár minut. Dnes specialista stráví většinu času ne odborným posouzením, ale ručním přepisováním rozměrů z PDF výkresů, fotek a katastru. S PENB masterem nahraje podklady, zkontroluje jen nejasnosti a za pár sekund má kompletní hodinový výpočet i pracovní PDF průkazu. Žádný odhad jazykového modelu — za výpočtem stojí vlastní deterministické jádro, které spočítá všech osm tisíc sedm set šedesát hodin v roce.
```

### `scene-02.mp3` (Hero Case + Why Now · ~30 s)
```text
Tohle je Petr, energetický specialista. Majitel dvoupodlažního rodinného domu v Lysicích po něm chce energetický průkaz. Pošle mu ale jen pár fotek z mobilu, starý výkres a krátkou zprávu. Dnes Petr otevírá katastr, ručně měří fasády, přepisuje skladby zdiva do starého desktopového softwaru a půl dne dolaďuje neúplné údaje. Proč to jde vyřešit až dnes? Protože dnešní multimodální AI modely konečně dokážou číst stavební výkresy i fotky s odkazem na konkrétní stránku, v Česku jsou otevřená přesná 3D data ČÚZK a nová vyhláška posouvá výpočty k hodinové metodice.
```

### `scene-03.mp3` (Vstup → Magie → Výsledek · ~50–55 s)
```text
Petr začíná bez zdlouhavého nastavování. Do projektu nahraje podklady od majitele, nebo v režimu ručního zadání rovnou převezme geometrii a parametry budovy. Každý originální soubor dostane kryptografický otisk, takže se nic neztratí. AI nepíše průkaz od boku. Jen vytěží konkrétní údaje z podkladů do strukturovaného dotazníku a zbytek hlídá pevná validace. U konstrukcí si Petr jedním klikem vybere reálnou skladbu vrstev z katalogu a systém sám dopočítá součinitel prostupu tepla — šetří tím desítky minut ručního hledání v tabulkách. Během pár sekund spočítá jádro celý rok hodinu po hodině. Petr má před sebou jasnou energetickou třídu, podrobnou bilanci po službách i hotový nepodepsaný návrh PDF připravený ke kontrole a převzetí. Spolu s ním získá kompletní JSON i reprodukční balíček.
```

### `scene-04.mp3` (2× Aha moment · ~35 s)
```text
Tady je první aha moment. Podívejte se na výsledek domu v Lysicích: zateplená fasáda drží dodanou energii ve třídě C, ale elektrokotel sráží primární energii až do třídy G. A místo slepé důvěry v AI může Petr jedním kliknutím otevřít přesná čísla, která šla do výpočtu, a kdykoli přejít do ručního editoru bez dalšího volání AI. A druhý moment: majitel se zeptá, co se stane, když vymění elektrokotel za tepelné čerpadlo a přidá fotovoltaiku. Petr změní jedinou sekci technických systémů a za pár sekund má před sebou reálný hodinový dopad — posun z třídy G až do nejúspornější třídy A.
```

### `scene-05.mp3` (Architektura + Živé vs. Prototyp + Srovnání · ~40 s)
```text
Jak to funguje uvnitř? Záměrně oddělujeme AI od fyziky. AI má jediný úkol — přečíst dokumentaci a převést ji do struktury. Samotný výpočet, validace i generování PDF běží deterministicky v našem Python jádru nad oficiálními hodinovými daty Ministerstva průmyslu a obchodu. Jsme maximálně upřímní v tom, co je hotové: celý hodinový výpočet, ruční editor, katalogy i generování nepodepsaného PDF běží naživo lokálně. Naopak aplikace průkaz sama nepodepisuje ani neodesílá do státního systému ENEX — finální odpovědnost zůstává na specialistovi. Jako nejbližší rozšíření připravujeme automatické předvyplnění geometrie přímo z adresy přes RÚIAN a 3D data ČÚZK. Neříkáme, že nemáme konkurenci — na trhu jsou zavedené nástroje jako DEKSOFT nebo Energie. Ty jsou ale postavené čistě na ručním zadávání bez AI příjmu dokumentů a bez rychlého převzetí dat. PENB master mezi ně přidává chytrou přípravu podkladů, dohledatelnost ke každé stránce a okamžité variantní přepočty.
```

### `scene-06.mp3` (Validace + Iterace + Závěr · ~30 s)
```text
Aplikaci jsme otestovali se [DOPLNIT: např. čtyřmi] reálnými uživateli na zadání běžného rodinného domu. [DOPLNIT: např. Tři ze čtyř] zvládli zadat dům a vygenerovat návrh PENB bez nápovědy za [DOPLNIT: např. osm minut]. Jeden z testerů k tomu řekl: [DOPLNIT: přesnou citaci z testování]. Na základě zpětné vazby jsme přidali plnohodnotné ruční převzetí zadání bez nutnosti volat AI a katalog typických českých skladeb, aby uživatel nikdy nezůstal zablokovaný. Děkujeme za pozornost — kompletní kód i návod ke spuštění najdete v repozitáři.
```

---

## 6. Rychlý 15minutový protokol validace (pro doplnění `scene-06.mp3` a `video/src/data.ts`)

1. Posaďte **2–5 lidí** k běžící aplikaci na `http://127.0.0.1:8788` s krátkým popisem domu (rozměry, zateplení, okna, vytápění).
2. Nechte je **bez napovídání** vytvořit ruční projekt a vygenerovat PENB.
3. Poznamenejte si **počet úspěšných dokončení, průměrný čas a 1 autentickou citaci** – pak je doplňte do `video/src/data.ts` a přegenerujte jen `scene-06.mp3` + finální render.
