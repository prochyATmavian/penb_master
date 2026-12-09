# Obhajoba projektu PENB master – podklady pro video (Claude Code)

Tato složka obsahuje kompletní návrh **flow, scénáře a technické specifikace pro tvorbu obhajobového videa v nástroji Claude Code** (programatická tvorba videa – typicky pomocí **Remotion** / React video kompozic s čistými UI animacemi, infografikou, synchronizovaným TTS voiceoverem a titulky, vyrenderované do `1920×1080` MP4).

Dokumenty jsou sestavené přesně podle zadání obhajoby: neukazují „co jsme naprogramovali“, ale **jak nástroj reálně mění práci energetického specialisty a majitele budovy**.

## Soubory v této složce

1. **[video-flow-scenar.md](video-flow-scenar.md)** – kompletní minutový scénář videa (`~3:45 min`, `30 fps`), přesné rozdělení na sekce podle zadání, hotový český voiceover, popis jednotlivých **Claude Code / Remotion scén**, „Aha“ momenty, schéma architektury, srovnání s alternativami a šablona pro validaci s reálnými uživateli.
2. **[ai-prompty-produkce.md](ai-prompty-produkce.md)** – hotový **master prompt pro Claude Code**, design tokeny přímo z aplikace (`penb-master/frontend/style.css`), komponentová specifikace všech scén, text pro hlasovou stopu (TTS) a seznam volitelných ostrých screenshotů/PDF z běžící aplikace (`http://127.0.0.1:8788`), které může Claude Code vložit přímo do videa.

---

## Kontrola splnění všech bodů zadání

| Požadavek zadání | Jak je ve scénáři splněn | Čas ve videu |
|---|---|---|
| **Prvních 30 s: okamžitý problém + výsledek v 1. větě + 15s „před a po“** | Civilní 1. věta pro koho a co nástroj zkracuje (příprava podkladů a výpočtu PENB z hodin přepisování na minuty) + animovaný split-screen „PŘED vs. PO“ a finální grafický list A–G. | `0:00–0:35` |
| **Hero Case + konkrétní osoba + Why Now** | Energetický specialista **Petr** (žádné obecné statistiky o trhu) řeší reálný dům v Lysicích (`nám. Osvobození 213`). *Why Now*: multimodální AI čte skeny/výkresy + otevřená 3D data ČÚZK + hodinový výpočet dle vyhlášky 264/2020 Sb. (222/2024 Sb.). | `0:35–1:05` |
| **Bez přihlašování a menu → Vstup → Magie → Výsledek** | Rovnou v akci bez načítání a nudného klikání: podklady domu → AI vytěžení / katalogy skladeb a TZB → hodinový výpočet a nepodepsaný návrh PENB (PDF + JSON + ENEX návrh). | `1:05–2:00` |
| **„Aha“ moment (Delighter)** | 1) **Žádný AI black-box**: dohledatelnost ke zdroji + přepnutí *S AI ↔ Ručně* a inspekce přesných vstupů. 2) **Okamžitý přepočet opatření**: změna *elektrokotel → tepelné čerpadlo + FVE* během sekund přepočte všech 8 760 hodin a ukáže skok ze třídy **G** do **A/B**. | `2:00–2:35` |
| **Produkce videa (Claude Code)** | Vytvořeno kompletně v **Claude Code** (Remotion / React + přesné design tokeny PENB master + SVG/HTML animace + vložené reálné PDF/UI ukázky + čistý TTS voiceover a české titulky). Žádné intro logo, nulové chyby v české diakritice. | celé video |
| **Nedodělané funkce + Architektura + Srovnání** | Teprve po ukázce hodnoty! Jasné oddělení **Co běží naživo** vs. **Prototyp / Roadmapa**, čistý 3vrstvý animovaný diagram architektury a věcné srovnání s DEKSOFT / Energie / Excelem. | `2:35–3:15` |
| **Validace (2–5 uživatelů) + Iterace** | Připravený slot pro skutečná data z testování s 2–5 uživateli (časy, citace) + reálná iterace z vývoje (přidání přepínače *S AI / Ručně* a katalogů skladeb, aby specialista nebyl zamčený v AI black-boxu). | `3:15–3:45` |

---

## Co už běží naživo vs. Prototyp & smysluplná rozšíření (Roadmapa)

> Pro obhajobu je klíčové **nepřehánět stav hotovosti** a jasně ukázat hranici mezi funkčním produktem a dalším rozvojem.

### Běží naživo dnes (v tomto repozitáři)
- **Webová aplikace PENB master** (`penb-master/`, Vue 3 + FastAPI) se dvěma režimy (**S AI** přes Codex CLI i **Ručně** zcela offline).
- **Vlastní deterministické výpočtové jádro** (`backend/`): hodinový výpočet dle ISO 52016 na oficiálních normových datech **MPO ENB2023** (8 760 hodin + 744 h rozběh), souhrnný 1zónový i podrobný vícezónový režim.
- **Výstupy**: nepodepsaný návrh PENB v PDF (grafický list + protokol A–K), výpočtová příloha, strojově čitelný JSON (`vypocet.json`, `vstupy.json`), reprodukční `replay.zip` a lokální návrh XML pro ENEX.
- **Katalogy konstrukcí, oken a TZB**, ukládání vlastních předvoleb, výpočet $U$ ze skladby vrstev, bivalentní zdroje, rekuperace, chlazení, FVE + baterie.
- **Podkladová platforma RE:BUILD**: 3D model ze skenů (IFC / RoomPlan), napojení na otevřená 3D data ČÚZK (DMR 5G, DMP OK, ortofoto, INSPIRE), citlivostní analýza a odhalování reálné spotřeby.

### Co je zatím prototyp / otevřené (říct na obhajobě narovinu)
- **Právní a normová přejímka**: aplikace generuje **nepodepsaný návrh pro energetického specialistu**, nikoli úředně podepsaný PENB a sama neodesílá data do státního systému ENEX. Část komplexních vícezónových/normových případů ISO 52016 zůstává v otevřené validaci.
- **AI extrakce z dokumentace**: vyžaduje lokální Codex CLI a u špatně čitelných výkresů je nutná lidská kontrola v dotazníku (což je záměrná pojistka proti halucinacím).

### Nejlepší funkcionality pro další rozšíření (Roadmapa – co zmínit u obhajoby)
1. **Tlačítko „Předvyplnit z adresy“ (ČÚZK RÚIAN + DMR 5G / DMP OK + NPÚ + Ortofoto)** – ze samotné adresy automaticky předvyplní ~40–50 % formuláře (parcelu, památkovou ochranu, půdorys, exponovaný obvod bez sousedních stěn, orientace fasád, výšku/objem z DMP OK, podlaží/byty z RÚIAN a z ortofota ověří FVE i střešní okna).
2. **Interaktivní porovnávač „Co kdyby“** – přepínání variant opatření vedle sebe (např. elektrokotel [G] vs. TČ [B] vs. TČ + FVE [A]) s orientační roční úsporou v Kč.
3. **Asistovaný sběr podkladů od majitele** – jednoduchý sdílený mobilní formulář (adresa + fotky fasád a kotle), který naplní projekt specialistovi.
4. **Hladký přenos do komerčních programů a ENEX** – plně validovaný export do DEKSOFT / Energie a produkční ENEX balíček po normové přejímce.

---

## Jak video vyrobit přes Claude Code (doporučený workflow)

Výhoda tvorby videa v **Claude Code** (typicky s **Remotion** v samostatné složce např. `video/`):
- **100 % ostrá česká typografie a diakritika** (použije přímo lokální font `penb-master/frontend/assets/inter.woff2`, logo `mark.svg` a barvy z `penb-master/frontend/style.css`).
- **Dokonalé animace UI, grafů a stupnice A–G** bez artefaktů a zdeformovaného textu, kterým trpí generativní video modely.
- **Přímý přístup k reálným datům projektu** – Claude Code může přímo načíst vygenerované obrázky PDF stránek, screenshoty z `http://127.0.0.1:8788` i skutečná čísla z výpočtu domu `nám. Osvobození 213, Lysice`.
- **Snadné iterace** – změna textu, rychlosti scény nebo doplnění výsledků uživatelské validace je otázka jednoho promptu a přerenderování (`npx remotion render`).

Postup:
1. Zkontrolujte a doplňte reálná data validace (`[DOPLNIT]`) v [video-flow-scenar.md](video-flow-scenar.md).
2. Vygenerujte český voiceover (ElevenLabs / OpenAI TTS / Edge TTS) podle čistého textu v [ai-prompty-produkce.md](ai-prompty-produkce.md) (ideálně rozdělený po 6 blocích, aby se v Claude Code/Remotion přesně synchronizovala délka každé scény na délku audia).
3. Otevřete **Claude Code** v tomto repozitáři a vložte mu připravený **Master prompt pro Claude Code** z [ai-prompty-produkce.md](ai-prompty-produkce.md).
