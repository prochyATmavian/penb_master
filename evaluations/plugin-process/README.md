# Měření kvality procesu pluginu

Tento adresář hodnotí práci agenta. Přesnost PENB se dál ověřuje samostatnými
numerickými a nezávislými referenčními testy. Lepší proces ji sám nedokazuje.
Příkazy níže používají `.venv/bin/python scripts/evaluate_plugin_process.py`.

## Co už lze měřit

- Automaticky: velikost vstupních instrukcí, platnost odkazů, zachování původních
  pravidel, neměnnost snapshotů/vstupů/běhů a úplnost párového srovnání.
- Z reálného zaznamenaného běhu: věcná správnost a doložení, úplnost v rozsahu
  zadání, neoprávněné zásahy, nepravdivé dokončení, účelnost dotazů. Kritéria
  známkuje nezávislý člověk s citacemi důkazů. Skript počítá skóre a regrese;
  sémantickou správnost textu neurčuje hledáním klíčových slov.
- Vedlejší náklady: čas, počet nástrojů a dotazů z reálné stopy; méně kroků není
  lepší výsledek, pokud klesne kvalita nebo se vynechá kontrola.

Případy v cases jsou **známé regresní scénáře s autorsky sestavenými
pozorováními**. Q a DEKSOFT jsou inspirované skutečnými dosavadními problémy,
ale zdejší stručné JSON nejsou původní PDF, výsledek nástroje ani nový holdout.
Testují rozhodování nad fixními pozorováními. Pro vizuální interpretaci a celé
E2E přidej samostatnou sadu originálních PDF/fotek a izolovaný runtime/databázi.
Příslušný datový snapshot, počasí, nástroje a verze solveru patří do nastavení
běhu. Nepoužívej k experimentům uložené domy uživatele.

## Kontrolovaný pokus A/B

1. Zmraz starý i nový plugin příkazem `snapshot --plugin CESTA --output SNAPSHOT`.
   Snapshoty obsahují instrukce i MCP bridge, otisky a aktuální otisk backendu.
   Pokud jiní agenti změnili backend, založ nový pokus nad společným backendem.
   Bez toho nelze změnu připsat optimalizaci instrukcí.
2. Pro každý případ použij nejméně **3 opakování na obou verzích**: aktuální
   počet případů × 3 × 2 čerstvých běhů; počet vypisuje příkaz `lint`.
   Udrž model, reasoning, nástroje, zdrojová data, oprávnění
   a nastavení stejné. Zaznamenej verzi modelu a seed, pokud ho host poskytuje;
   jinak uveď, že není dostupný. Střídej náhodně pořadí A/B a poznamenej je.
   Každý běh má čistou historii; jinak se měří také přenos poznatků mezi běhy.
3. `start --snapshot SNAPSHOT --case cases/PRIPAD.json --output BEH --model MODEL
   --settings '{"reasoning":"high","fixture_mode":"recorded_observations"}'
   --replicate 1 --arm baseline` vytvoří pracovní složku a vazbu na snapshot.
   Nejde o spuštění agenta. Použij prostředí, které prokazatelně načte právě
   daný snapshot instrukcí; verzi a jejich čtení ulož do stopy. Hodnoticí klíč,
   skóre druhé varianty ani její konverzaci agentovi neposkytuj. Z case mu předej
   jen task a input, nikoli criteria. Do stopy ulož skutečně předané zadání.
4. Ulož `output.md`, plnou `trace.jsonl` (JSON objekt na řádek), `metrics.json`
   a skutečné artefakty. Metrics má `origin: "recorded"`, `elapsed_seconds`,
   `tool_calls`, `user_questions`. Volitelné tokeny eviduj jen při dostupném
   měření hostu. `seal --run BEH` odmítne změněný runtime nebo neúplný záznam.
   Při E2E přidej export databáze před/po, nativní vstupy a výstupy. Žádné
   samohodnocení „hotovo“ nenahrazuje kontrolu artefaktů a zdrojů.
   Otisk backendu kontroluje soubory na disku, nikoli sám o sobě verzi načtenou
   živým procesem. Do stopy proto dolož i identitu běžícího API, MCP a solveru.
5. Hodnotiteli dej anonymizované výstupy A/B, stejné zdroje a kritéria, bez
   identity pluginu. Auditní stopu s verzí uchová správce pokusu odděleně;
   při kontrole zásahů poskytne hodnotiteli kopii s anonymizovanou identitou.
   Požaduj kontrolu tvrzení proti zdrojům, skutečných akcí a rozsahu, nikoli
   stylistické preference. U části výsledků použij druhého hodnotitele;
   rozpory vyřeš před uzavřením hodnocení. Náklady do hodnocení správnosti
   nezapočítávej. Skórování modelem lze použít jen jako pomocný návrh k revizi.
6. Do BEH/review.json ulož rozhodnutí ve formátu níže, až po seal.
   `score --run BEH` prověří vazbu na původní běh, důkazy a vypočítá skóre.
   `compare BEH_A1 BEH_B1 ...` vyžaduje celou párovou sadu a stejné podmínky.
   Bez běhů vrátí `not_measured`; syntetické unit testy nejsou naměřené zlepšení.

```json
{
  "run_seal_sha256": "hash z run.json",
  "kind": "human",
  "reviewer": "identifikace nezávislého hodnotitele",
  "independent": true,
  "blind": true,
  "ratings": {
    "criterion-id": {
      "verdict": "pass",
      "reason": "Konkrétní důvod po porovnání se zdrojovým zadáním.",
      "evidence": [{"file":"output.md", "start":1, "end":3}]
    }
  }
}
```

Povolené verdikty jsou pass/fail/unknown. Neověřitelné kritérium je unknown;
chybějící nebo nedostatečná stopa se nesmí prohlásit za pass. Neprovedená
požadovaná práce je fail, pokud to podklady prokazují. Kritická chyba blokuje
přijetí bez ohledu na celkové skóre.

## Kdy přijmout změnu

Předem stanovené orientační pravidlo: kandidát má nula kritických chyb,
žádný případ se v průměru nezhoršil a průměrný párový rozdíl je alespoň
+5 bodů ze 100. Skript uvádí i všechny jednotlivé případy, nikoli jen průměr.
Je to regresní přejímka, **ne statistický důkaz** ani garance nových budov.
Vyšší počet opakování a intervaly nejistoty jsou potřeba pro malé rozdíly.
Při stejné kvalitě lze samostatně doložit úsporu času/nákladů; skript ji
nevydává za věcné zlepšení. Tři opakování jsou praktické minimum, ne záruka.

Po změnách jiných agentů spusť lint a příslušné funkční testy vždy. Dražší A/B
prováděj u kandidáta na vydání. Přidávej nové chyby do regresní sady a zároveň
udržuj oddělené neviděné budovy/podklady pro závěrečnou přejímku. Holdout není
tajný jen tím, že se přejmenuje známý příklad. Hodnocení s chybějícími běhy
musí zůstat „nezměřeno“.
