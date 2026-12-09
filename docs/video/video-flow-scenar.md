# Flow a scénář obhajobového videa – PENB master (pro Claude Code)

- **Produkční nástroj:** **Claude Code** (programatické video v **Remotion** / React + HTML/CSS/SVG animace + synchronizovaný český voiceover + titulky, export `1920×1080`, `30 fps`, MP4).
- **Cílová délka:** ~3 minuty 45 sekund (`6 750 framů` při 30 fps; finální délka každé scény se přesně přizpůsobí stopáži vygenerovaného voiceoveru).
- **Vizuální styl:** Identický s aplikací **PENB master** (`penb-master/frontend/style.css`) – světlé čisté pozadí `#f3f6fb`, tmavě modrý text `#14233e`, akcent `#1857da`, jemné karty s linkou `#dce4ef`, písmo `Inter`, nulové přeplácané intro animace.
- **Hlavní postava (Hero Case):** **Petr** – energetický specialista, který zpracovává energetický štítek (PENB) pro reálný dvoupodlažní rodinný dům v Lysicích (`nám. Osvobození 213`).
- **Klíčové sdělení:** Neukazujeme kód ani názvy tlačítek – ukazujeme, jak se z hodin úmorného přepisování výkresů stane přehledný, dohledatelný proces v minutách nad reálným hodinovým výpočtem.

---

## Přehled časové osy (Flow pro Claude Code / Remotion)

```mermaid
flowchart LR
    A["Scéna 1 · 0:00–0:35<br/>Hook + Split-screen Před/Po"] --> B["Scéna 2 · 0:35–1:05<br/>Hero Case (Petr) + Why Now"]
    B --> C["Scéna 3 · 1:05–2:00<br/>3 kroky: Vstup → Magie → Výsledek"]
    C --> D["Scéna 4 · 2:00–2:35<br/>2× Aha moment (Delighter)"]
    D --> E["Scéna 5 · 2:35–3:15<br/>Architektura + Živé vs. Prototyp<br/>+ Srovnání"]
    E --> F["Scéna 6 · 3:15–3:45<br/>Validace + Iterace + Závěr"]
```

---

## Detailní scénář po scénách (zadání pro Claude Code)

### SCÉNA 1: Prvních 30 sekund – Problém, výsledek a „Před / Po“ (`0:00–0:35`)
> **Požadavek zadání:** Okamžitý problém a výsledek v 1. větě, civilně; 15s sestřih „Před a Po“; bez úvodní logo animace; do 45. sekundy divák ví, proč se dívat dál.

| Čas | Vizuální realizace v Claude Code (Remotion) | Text / štítky na obrazovce | Mluvený komentář (Voiceover) |
|---|---|---|---|
| `0:00–0:10` | **Žádné intro logo!** Hned na framu 0 čistá animovaná kompozice: vlevo hromada rozházených ikon/karet (`výkres.pdf`, `katastr`, `fotky z mobilu`, `Excel tabulka`, červený časovač `4–6 hod`), přes ni plynulý sweep do čisté karty **PENB master** (`pár minut`). | `PENB master · Příprava PENB z hodin na minuty` | **„Stavíme AI asistenta PENB master pro energetické specialisty, který zkracuje přípravu podkladů a výpočet energetického štítku budovy z hodin ručního přepisování na pár minut.“** |
| `0:10–0:25` | **Animovaný split-screen `PŘED` vs. `PO`**: vlevo (`PŘED`) rychlý sled přeplněných tabulek, ručního přepisování rozměrů a hlášek o chybějících údajích; vpravo (`PO`) čisté rozhraní PENB master (karty *Podklady → Dotazník → Výpočet → Výsledek*) plynule dobíhající k vygenerovanému PDF. | `PŘED: hodiny přepisování`<br>`PO: minuty + hodinový výpočet` | „Dnes specialista stráví většinu času ne odborným posouzením, ale ručním přepisováním rozměrů z PDF výkresů, fotek a katastru. S PENB masterem nahraje podklady, zkontroluje jen nejasnosti a za pár sekund má kompletní hodinový výpočet i pracovní PDF průkazu.“ |
| `0:25–0:35` | **Zoom na finální výsledek**: ostrá animovaná stupnice energetických tříd **A–G** + náhled skutečného grafického listu vygenerovaného PDF (nebo čistá React kopie výsledkové karty) a běžící čítač `0 → 8 760 hodin`. | `Reálný hodinový výpočet ISO 52016 · 8 760 h/rok` | „Žádný odhad jazykového modelu – za výpočtem stojí vlastní deterministické jádro, které spočítá všech 8 760 hodin v roce.“ |

---

### SCÉNA 2: Hero Case + Why Now (`0:35–1:05`)
> **Požadavek zadání:** Konkrétní osoba a její dnešní postup (žádné tržní statistiky) + jednou větou *Why Now*.

| Čas | Vizuální realizace v Claude Code (Remotion) | Text / štítky na obrazovce | Mluvený komentář (Voiceover) |
|---|---|---|---|
| `0:35–0:53` | **Karta postavy „Petr“ + příchozí e-mail od majitele**: minimalistická animace příchozí zprávy *„Dobrý den, potřebujeme štítek na náš dům v Lysicích, posílám pár fotek, starý výkres, máme zateplenou fasádu a elektrokotel.“* Vedle vyskočí 4 dnešní bolestivé kroky (*Katastr → Ruční měření → Přepis skladeb → Dolaďování chyb*). | `Petr · energetický specialista`<br>`Zakázka: nám. Osvobození 213, Lysice` | „Tohle je Petr, energetický specialista. Majitel dvoupodlažního rodinného domu v Lysicích po něm chce energetický průkaz. Pošle mu ale jen pár fotek z mobilu, starý výkres a krátkou zprávu. Dnes Petr otevírá katastr, ručně měří fasády, přepisuje skladby zdiva do starého desktopového softwaru a půl dne dolaďuje neúplné údaje.“ |
| `0:53–1:05` | **Karta „Proč právě teď?“ (3 pilíře vyskakující synchronně s hlasem)**: 1) Multimodální AI (čtení výkresů + odkaz na stránku), 2) Otevřená 3D data ČÚZK (RÚIAN, DMP, ortofoto – lze vložit i reálný letecký výřez domu v Lysicích), 3) Novela vyhlášky 264/2020 Sb. (222/2024 Sb. · hodinová metodika). | `Proč právě teď?`<br>`Multimodální AI · Otevřená data ČÚZK · Hodinová metodika` | „Proč to jde vyřešit až dnes? Protože dnešní multimodální AI modely konečně dokážou číst stavební výkresy i fotky s odkazem na konkrétní stránku, v Česku jsou otevřená přesná 3D data ČÚZK a nová vyhláška posouvá výpočty k hodinové metodice.“ |

---

### SCÉNA 3: Průběh dema – 3 jasné kroky (Vstup → Magie → Výsledek) (`1:05–2:00`)
> **Požadavek zadání:** Bez přihlašování, bez menu, bez načítání! Jeden souvislý scénář na reálném domě **`nám. Osvobození 213, Lysice`**. Komentovat *přínos pro uživatele*, ne názvy tlačítek.

| Čas | Krok | Vizuální realizace v Claude Code (Remotion) | Text / štítky | Mluvený komentář (Voiceover) |
|---|---|---|---|---|
| `1:05–1:22` | **1. VSTUP** | **Animovaný UI rám PENB master** (vzhled 1:1 s aplikací nebo ostrý screenshot se zvýrazněním): nahrávací zóna (přiletí `výkres.pdf`, `foto-fasáda.jpg`, `popis.txt` s badge `SHA-256`) a hladký přechod na vyplněnou kartu budovy: `nám. Osvobození 213, Lysice`, parcela `st. 112`, `210 m²`, `655 m³`, společná stěna se sousedem č.p. 149 (exponovaný obvod `37,2 m`). | `1 · VSTUP`<br>`Podklady se SHA-256 nebo přímé zadání` | „Petr začíná bez zdlouhavého nastavování. Do projektu nahraje podklady od majitele – nebo v režimu ručního zadání rovnou převezme geometrii a parametry budovy. Každý originální soubor dostane kryptografický otisk, takže se nic neztratí.“ |
| `1:22–1:42` | **2. MAGIE** | **Animace extrakce + katalogu konstrukcí**: vlevo řízený dotazník (převzaté pole s klikacím odkazem `výkres.pdf, str. 2 · hlavička`), vpravo se rozbalí skladba obvodové stěny (*zdivo 400 mm + 120 mm EPS 70F*) a okamžitě se animovaně dopočítá součinitel $U \approx 0{,}20\text{ W/(m}^2\cdot\text{K)}$; pod tím rychlý pohled na sekci **TZB** (`Elektrokotel + el. bojler`). | `2 · ZPRACOVÁNÍ`<br>`AI vytěží fakta · validuje deterministický kód` | „AI nepíše průkaz od boku. Jen vytěží konkrétní údaje z podkladů do strukturovaného dotazníku a zbytek hlídá pevná validace. U konstrukcí si Petr jedním klikem vybere reálnou skladbu vrstev z katalogu a systém sám dopočítá součinitel prostupu tepla – šetří tím desítky minut ručního hledání v tabulkách.“ |
| `1:42–2:00` | **3. VÝSLEDEK** | **Výsledková obrazovka projektu `nám. Osvobození 213, Lysice`** + vysunutý náhled skutečného vygenerovaného PDF (`PENB-nepodepsany.pdf` – grafický list A–G a protokol A–K) a 3 štítky stažitelných výstupů (`PDF`, `vypocet.json`, `replay.zip`, `enex-draft.xml`). | `3 · VÝSLEDEK`<br>`Nepodepsaný PENB (PDF) + JSON + replay.zip` | „Během pár sekund spočítá jádro celý rok hodinu po hodině. Petr má před sebou jasnou energetickou třídu, podrobnou bilanci po službách i hotový nepodepsaný návrh PDF připravený ke kontrole a převzetí. Spolu s ním získá kompletní JSON i reprodukční balíček.“ |

---

### SCÉNA 4: „Aha“ momenty (Delighter) (`2:00–2:35`)
> **Požadavek zadání:** Zpomalit u 1–2 klíčových funkcí, kde nástroj dělá něco nečekaně chytrého.

| Čas | Delighter | Vizuální realizace v Claude Code (Remotion) | Text / štítky | Mluvený komentář (Voiceover) |
|---|---|---|---|---|
| `2:00–2:18` | **Aha #1: Žádný AI black-box + okamžité vysvětlení třídy G** | **Pomalý zoom na výsledkovou tabulku domu `nám. Osvobození 213`**: zvýrazní se dva řádky proti sobě:<br>• Celková dodaná energie: **`122,77 kWh/(m²·rok)` → třída `C`**<br>• Neobnovitelná primární energie: **`257,81 kWh/(m²·rok)` → třída `G`** *(kvůli faktoru elektřiny 2,1)*<br>Pak animované přepnutí horního přepínače **`S AI` → `Ručně`** a otevření panelu **Vstupy do výpočtu**. | `AHA #1`<br>`Průhledný výpočet · žádný AI black-box` | „Tady je první ‚aha‘ moment. Podívejte se na výsledek domu v Lysicích: zateplená fasáda drží dodanou energii ve třídě C, ale elektrokotel sráží primární energii až do třídy G. A místo slepé důvěry v AI může Petr jedním kliknutím otevřít přesná čísla, která šla do výpočtu, a kdykoli přejít do ručního editoru bez dalšího volání AI.“ |
| `2:18–2:35` | **Aha #2: Okamžitý přepočet „Co kdyby“ (G → A)** | **Plynulá animace přepočtu varianty**: v sekci TZB se přepne `Elektrokotel` → `Tepelné čerpadlo (COP 3,4) + FVE 5,4 kWp + baterie 10 kWh`. Běží krátký progress bar, pak se celá barevná škála **A–G** plynule přesune z červeného **G** (`257,8 kWh/m²·rok`) až do zeleného **A** (`22,4 kWh/m²·rok` – reálný výsledek z našeho druhého vypočteného modelu RD v Lysicích!). | `AHA #2`<br>`Elektrokotel [G] → TČ + FVE [A]` | „A druhý moment: majitel se zeptá, co se stane, když vymění elektrokotel za tepelné čerpadlo a přidá fotovoltaiku. Petr změní jedinou sekci technických systémů a za pár sekund má před sebou reálný hodinový dopad – posun z třídy G až do nejúspornější třídy A.“ |

---

### SCÉNA 5: Architektura, Živé vs. Prototyp a Srovnání s alternativami (`2:35–3:15`)
> **Požadavek zadání:** Až poté, co divák viděl hodnotu! Jasné oddělení hotového vs. prototypu, jednoduché schéma architektury a férové srovnání s alternativami.

| Čas | Vizuální realizace v Claude Code (Remotion) | Text / štítky | Mluvený komentář (Voiceover) |
|---|---|---|---|
| `2:35–2:50` | **Animované schéma architektury (3 čisté boxy zleva doprava)**:<br>`1. Vstupy` *(PDF, fotky, ruční zadání + normová data MPO ENB2023)* → `2. AI extrakce` *(omezená jen na čtení a návrh s odkazy)* → `3. Deterministické Python jádro` *(ISO 52016 · 8 760 h → PDF, JSON, ENEX XML, replay.zip)*. | `AI čte podklady · Fyziku počítá deterministický kód` | „Jak to funguje uvnitř? Záměrně oddělujeme AI od fyziky. AI má jediný úkol – přečíst dokumentaci a převést ji do struktury. Samotný výpočet, validace i generování PDF běží deterministicky v našem Python jádru nad oficiálními hodinovými daty Ministerstva průmyslu a obchodu.“ |
| `2:50–3:03` | **Dvou-sloupcová karta „Běží naživo“ vs. „Prototyp / Roadmapa“**:<br>• Zelený sloupec **Běží naživo**: Ruční & AI režim, katalogy, hodinový výpočet ISO 52016, PDF návrh A–K, JSON, `replay.zip`, 3D ČÚZK modul v RE:BUILD.<br>• Modro-šedý sloupec **Prototyp / Další krok**: Úřední podpis & přímé odeslání do ENEX, kompletní normová přejímka všech typů budov, tlačítko *Předvyplnit z adresy přes RÚIAN + DMP OK*. | `Transparentní stav projektu` | „Jsme maximálně upřímní v tom, co je hotové: celý hodinový výpočet, ruční editor, katalogy i generování nepodepsaného PDF běží naživo lokálně. Naopak aplikace průkaz sama nepodepisuje ani neodesílá do státního systému ENEX – finální odpovědnost zůstává na specialistovi. Jako nejbližší rozšíření připravujeme automatické předvyplnění geometrie přímo z adresy přes RÚIAN a 3D data ČÚZK.“ |
| `3:03–3:15` | **Čistá srovnávací matice (3 sloupce × 4 řádky)**: *Excel / ručně* vs. *Klasický SW (DEKSOFT / Energie)* vs. **PENB master** (zvýrazněný sloupec: AI příjem PDF/fotek + dohledatelnost + přepnutí AI↔Ručně + otevřený `replay.zip`; férově označeno, že certifikované vydání má klasický SW). | `Srovnání s alternativami` | „Neříkáme, že nemáme konkurenci – na trhu jsou zavedené nástroje jako DEKSOFT nebo Energie. Ty jsou ale postavené čistě na ručním zadávání bez AI příjmu dokumentů a bez rychlého převzetí dat. PENB master mezi ně přidává chytrou přípravu podkladů, dohledatelnost ke každé stránce a okamžité variantní přepočty.“ |

---

### SCÉNA 6: Validace s reálnými uživateli + Iterace + Závěr (`3:15–3:45`)
> **Požadavek zadání:** Konkrétní pozorování z testu s 2–5 reálnými uživateli (citace / měřený čas) + jedna konkrétní iterace na základě zpětné vazby.

> [!IMPORTANT]
> **Před finálním renderem v Claude Code nahraďte závorky `[DOPLNIT]` skutečnými daty z testování s 2–5 lidmi.**

| Čas | Vizuální realizace v Claude Code (Remotion) | Text / štítky | Mluvený komentář (Voiceover) |
|---|---|---|---|
| `3:15–3:32` | **Karta validace**: 2 velká metrická čísla (`[X] testerů`, `[Y] min průměrný čas`) + výrazná citace v uvozovkách od reálného uživatele (volitelně krátký vložený klip / fotka z testování). | `Validace s [DOPLNIT: X] uživateli`<br>`„[DOPLNIT: citace uživatele]“` | „Aplikaci jsme otestovali s `[DOPLNIT: např. 4]` reálnými uživateli na zadání běžného rodinného domu. `[DOPLNIT: např. 3 ze 4]` zvládli zadat dům a vygenerovat návrh PENB bez nápovědy za `[DOPLNIT: např. 8 minut]`. Jeden z testerů k tomu řekl: ‚`[DOPLNIT: konkrétní citaci]`‘.“ |
| `3:32–3:45` | **Karta iterace + čistý závěr**: krátký vizuál přepínače **`S AI / Ručně`** + tlačítka **`Katalog`**, přechod na závěrečnou čistou kartu **PENB master** s poznámkou `Zdrojový kód, dokumentace a návod ke spuštění v repozitáři`. | `Iterace: Ruční převzetí + katalogy skladeb`<br>`PENB master · odkaz na repozitář v příloze` | „Na základě zpětné vazby jsme přidali plnohodnotné ruční převzetí zadání bez nutnosti volat AI a katalog typických českých skladeb, aby uživatel nikdy nezůstal zablokovaný. Děkujeme za pozornost – kompletní kód i návod ke spuštění najdete v repozitáři.“ |

---

## Pravidla produkce v Claude Code (checklist před finálním renderem)
- [ ] **Žádná intro animace** – na `0:00` (frame `0`) začíná rovnou mluvený hlas i vizuál problému.
- [ ] **Synchronizace na reálnou délku audia** – délka každé Remotion `<Sequence>` je spočítaná ze skutečné délky audio segmentů, ne natvrdo odhadnutá.
- [ ] **České titulky (burn-in)** – čitelné bílé titulky s tmavým jemným podkladem dole uprostřed (písmo `Inter`, 100 % správná česká diakritika).
- [ ] **Plynulý pohyb, žádná nuda** – každý element používá `spring()` / `interpolate()` s přirozeným easingem, žádné statické slidy delší než 4 sekundy bez změny nebo zvýraznění.
- [ ] **Doplněná skutečná validace** – nahrazené všechny `[DOPLNIT]` bloky pravými výsledky z testu s 2–5 uživateli.
