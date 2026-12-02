# Zdrojové návrhy alternativ H — příjem H1

Použij při přípravě technických variant pro část H, před výpočtem jejich
roční energie. Nejdříve ověř dostupnost nástrojů v aktuálním schématu;
nové nástroje se mohou objevit až po obnovení připojení pluginu.

1. Načti `get_penb_alternative_study_schema` a aktuální projekt/revizi.
   Backendové schéma je `GET /api/penb/alternative-studies/schema`.
2. Připrav celý `Study`: `id`, `source_basis`,
   `post_steps_1_3_package_id`, `candidates`. Člověk nebo podklady dodají
   technický návrh, místní fakta, kapacitu, řízení, investici, životnost,
   tarify a změnu fixních/provozních nákladů; roční úspory a primární energie
   mají vzniknout naším výpočtem, nikoli jako vstup této automatické cesty.
3. Každý kandidát má `id`, `family`, `source_basis` a `technical`.
   `technical.declaration` je `proposed_feasible`, `source_excluded` nebo
   `undetermined`, s konkrétním zjištěním a skutečnými odkazy `source_refs`.
   Odkaz určuje `fact_id`, přesný `target_path`, `asset_sha256`, `locator`.
   Zjištění o neproveditelnosti nevytvářej z chybějících údajů ani z toho,
   že software danou skladbu zatím neumí. AI nepotvrzuje odborné přijetí.
4. Možný kandidát vyžaduje `design` a `economics`. `design.provider_id`
   vybírá známý typ a `design.source_ref` odkazuje na celý registrovaný
   návrh v podkladech projektu. FVE/TČ/SZTE používají příslušný celý typovaný
   Package; upgrade již instalované CHP dosavadní CHPAlternativeProposal.
   Nová CHP instalace zatím nemá obecný návrhový adaptér ani runner.
   Technické vyloučení nebo neurčený stav `design/economics` neobsahují.
5. `economics` obsahuje konečné vstupní ceny skutečných dovozů/vývozů
   (`tariffs`), výslovnou energetickou bázi, investici, životnost a změnu
   fixních/O&M nákladů. Neposílej `annual_saving_czk`, roční `Ep_before/after`,
   cílovou spotřebu, `approved`, `verified` nebo uložený PASS.
6. Zaregistruj celý návrh přes `record_penb_alternative_study` se současnou
   revizí. POST je `/api/projects/{project_id}/penb/alternative-studies`
   s tělem `revision, study`. Originální soubory musí už existovat.
   Shodné ID/tělo při současné revizi je idempotentní; jiné tělo vyžaduje nové
   ID. Registrace neaktivuje výpočet, nevytvoří Fact a nepřijímá metodu.
7. Přes běžné `record_source_data` dolož celý vrácený `study` jako jeden
   `documented/use/whole_building` Fact s přesně vráceným `registry_target`.
   Cituj všechny originály návrhů a cen v celé studii a skutečně přezkoumané
   stránky s tímto Fact ID. Stejně musí být doložen celý výchozí balíček a
   návrhy, na které kandidáti odkazují; samotný uložený JSON nestačí.
8. Zavolej `preview_penb_alternative_study(project_id, expected_revision,
   study_id)`. Stejné API je POST `.../alternative-studies/preview` s tělem
   `revision, study_id`. Náhled kontroluje celou hodnotu, původní bajty,
   stránky, revizi i zdroje stavu po krocích1–3. Neúplný draft může mít méně
   než čtyři rodiny; `missing_families` není doklad nepoužitelnosti rodiny.
9. Zpracuj `questions` pouze jako otázky na konkrétní fakta budovy.
   `provider_not_implemented` a jiné engine blokace patří vývoji, nikoli
   požadavku, aby uživatel dodal náš hotový energetický výpočet.

## Přesná hranice tohoto kroku

`source_intake_complete` potvrzuje jen tento zdrojový příjem. Typová kontrola
je `typed_payload_validated`; nerozhoduje, zda skutečný výsledný zdroj odpovídá
rodině nebo zda je jeho soustavová kombinace normově přijatá.
`source_declared_technically_infeasible` zachovává doložené zdrojové tvrzení;
`technical_conclusion_accepted` zůstává false. Ani čtyři taková tvrzení
nedokončí metodickou přejímku H nebo PENB.

V H1 jsou nové obecné roční providery výslovně neimplementované:
`generic_annual_runner_implemented=false`, `ready_to_calculate=false`,
`method_acceptance_granted=false`. Nástroje samy roční job nespustí.
Dosavadní vymezený CHP upgrade zůstává dostupný původní cestou; nepřenášej
jeho přijetí na novou CHP nebo jiné soustavy. Samostatná omezená H2 cesta má vlastní energetické páry a fyzické cenové
knihy; postup je v [penb-alternative-calculation.md](penb-alternative-calculation.md).
H1 samotné přijetí této cesty neuděluje.
