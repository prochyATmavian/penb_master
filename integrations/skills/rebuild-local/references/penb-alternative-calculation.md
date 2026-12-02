# Roční výpočet zdrojových kandidátů H2

Použij po dokončení zdrojového příjmu H1, pokud je požadovaný skutečný výpočet
technického návrhu; nevyplňuj roční úspory ani energie za výpočetní nástroj.

1. Načti `get_penb_alternative_calculation_schema`, aktuální projekt/revizi a
   `preview_penb_alternative_study`; původní `Study`, návrhy i celý balíček
   po krocích1–3 musejí mít vlastní úplné Facts a přezkoumané originály.
2. Zavolej `preview_penb_alternative_calculation(project_id, expected_revision,
   study_id)`. Provider vytvoří vlastní před/po konfiguraci a před rokem
   prověří i použité sluneční zisky, osvětlení a referenční akumulaci.
   `provider_not_implemented` znamená chybějící implementaci;
   `provider_preflight_rejected` či `static_source_method_not_prepared`
   vyžadují konkrétní diagnostiku, nikoli změnu skutečnosti na technické NE.
3. Zjisti přesný podporovaný rozsah z náhledu: první FVE cesta je jednozónová
   method6 bez baterie/patrony/CHP, s plynovým nebo přímým elektrickým zdrojem;
   první sezonní TČ cesta má samostatná H/TV zařízení, jednozónovou venkovní
   obálku, žádné FVE, zeminu, chlazení ani mechanickou VZT. Kombinace jejich
   samostatných přijetí neznamená společné přijetí FVE+TČ nebo dalších soustav.
4. Jen při `ready_to_calculate=true` a na zadání uživatele spusť
   `run_penb_alternative_study` se stejnou revizí, studyID a přesným
   `preview_sha256`. Přenášej pouze tento identifikovaný požadavek; API
   nepřijímá cizí výsledky, callback, roční cíle ani approval přepínače.
5. Sleduj `get_job` a `get_penb_alternative_study_runs`. Úloha přepočítá vlastní
   skutečné i použitelné referenční role před/po a uchová každý celý nativní
   checkpoint před výsledkovou přejímkou. Selhání pozdější kontroly není
   důvod automaticky opakovat již uložený rok; nejdřív diagnostikuj přesný
   zdroj/vstup/verzi a vyžaduj nový rok jen při relevantní změně.
6. Výsledek porovná fyzické8760 dovozní a skutečné vývozní porty s doloženými
   cenami a jednou započte změnu fixních/O&M nákladů. Nezaměňuj Edel/Ep za
   nákupní energii. Nulová i záporná peněžní úspora zůstávají výsledkem;
   technické, ekonomické a ekologické závěry se nevynucují do shody.
7. `missing_families` a doložené zdrojové výluky zachovej. Úspěšná kandidátní
   úloha zatím nedokončuje čtyřrodinové H, společné doporučení ani dokument:
   `full_four_family_H_accepted=false` a
   `can_generate_complete_unsigned_penb=false`. Pro celý dokument zůstává
   rozhodující samostatná hlavní pipeline a její skutečná přejímka A–J;
   K je připravené prázdné místo specialisty, ENEX import zůstává TODO.

API: `GET /api/penb/alternative-studies/calculation-schema`,
`POST /api/projects/{id}/penb/alternative-studies/calculation-preview`,
`POST .../alternative-studies/run`, `GET .../alternative-studies/runs`.
Studijní JSON shrnutí je nabízené pouze z dokončené úlohy přes přesně
uvedený soubor; interní nativní checkpoint není klientem dodávaný PASS.

Pro požadavek na celý dokument a zdrojové čtyři rodiny H přejdi na
[hlavní zdrojový průchod H/J](penb-source-H-document.md); použij jej jen při
dostupném živém schématu a konkrétně podporovaném rozsahu.
