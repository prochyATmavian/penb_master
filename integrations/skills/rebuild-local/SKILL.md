---
name: rebuild-local
description: Ovládej lokální RE:BUILD přes MCP, vytvoř model budovy, oprav geometrii a porovnej opatření v EnergyPlus. Postupně odhaluj spotřebu z faktur, CSV/Excel měření a lokálních API Home Assistant/Loxone; vybírej další cílené testy a eviduj nejistoty.
---

# RE:BUILD: rebuild-local

Ovládej model, výpočet nebo měření.

**Nejprve přečti [společný proces](references/process-core.md).**
Urči cíl, načti stav a plán, proveď zadání.

## Technické návody podle aktuálního kroku

| Situace / krok | Přečti před provedením |
| --- | --- |
| Příjem, zdroje, fotografie, okolí, evidence a předání | [evidence](references/manuals/evidence.md), [veřejné podklady](../reconstruct-building/references/public-sources-workflow.md), [vnější podmínky](../reconstruct-building/references/environment-workflow.md) podle právě řešeného tématu |
| Neúplné podklady, obhlídka a odhady | [sběr dat](references/data-collection.md); AI nepotvrzuje odborné přijetí ani návštěvu |
| Dokumentový model: kalibrace, patra, přepis, přejímka | [výkresy](../reconstruct-building/references/drawing-workflow.md), [audit dispozice](../reconstruct-building/references/drawing-audit-workflow.md), [fyzická přejímka](references/manuals/document-quality.md) |
| Úplný první rozbor → kontrola 3D → reálný stav podle fotografií → PENB | [návazný příjem](references/intake-flow.md); načti get_intake_flow a get_intake_audit; pro nové snímky ve čtvrtém kroku načti get_actual_state |
| Překryv výkresů, ruční opravy a konkrétní vazby | [kontrolní průvodce](../reconstruct-building/references/review-workspace-flow.md); stejný přepis a funkce pro AI i UI |
| Nový nebo opravovaný LLM přepis geometrie výkresů | [tři nezávislí subagenti a konsenzus](../reconstruct-building/references/llm-drawing-consensus.md); povinně před přepisem, všichni řeší stejný rozsah pomocí funkcí |
| Přiřazení řezů k půdorysům, výšky a otvory mezi listy | [vazby řezů a půdorysů](../reconstruct-building/references/section-plan-association.md); nejdříve mapa částí a stavů, potom otvory |
| Předvolby užívání, obsazenosti, konstrukcí a technologií | [předvolby budovy](references/building-presets.md); stejné katalogy a funkce pro AI a UI, zdroje mají přednost před předpoklady |
| Stav modelu, skladby, U, zdrojové objemy, přenos údajů | [přenos a stav](references/manuals/source-transfer.md); povinně před přiřazením katalogu / přípravou výpočtu |
| Otvory, hostitelé, světlíky, schodišťová rozhraní | [otvory a rozhraní](references/manuals/openings.md); související vzduchové objemy také přenos a stav |
| RoomPlan, IFC, GLB, registrace, prostorové opravy | [scany](../reconstruct-building/references/scan-workflow.md), [návaznosti a opravy](references/manuals/scans-and-repair.md) |
| Provozní EnergyPlus: zóny, export, všechny varianty, roční běh | [provozní postup](references/manuals/operational.md), [zemina](references/manuals/ground.md); před solverem také přenos a stav a přezkum prostředí |
| PENB, reference, porovnání s DEKSOFT / Energie, pracovní protokol | [normová větev](../reconstruct-building/references/penb-workflow.md), [metody a omezení](references/manuals/penb.md); aktuální stav ověř v API |
| Celý nepodepsaný PENB a závěrečné ověření | [pipeline](references/penb-pipeline.md), [přejímka průchodu](references/penb-full-chain-review.md); samostatně ověř návaznosti, klientský PDF, vývojovou přílohu a nový replay |
| PENB: návrhy alternativ H | [příjem H1](references/penb-alternative-studies.md); registrace nepotvrzuje výpočet ani proveditelnost |
| H/J | [postup](references/penb-source-H-document.md) |
| Společný plynový kotel H/TV, podlahovka a zásobník z FVE | [samostatná přejímka společné soustavy](references/penb-shared-floor-store.md); zdroj, pomocná elektřina, skutečné litry a reference musí mít vlastní ověřené knihy |
| PENB: odborně připravený inventář kapacity nebo úplný zemní balíček | [výslovné operandy](references/penb-explicit-operands.md); nejdříve získat vlastní kontexty rolí z preview, neodvozovat normové přijetí ze správného přepisu |
| PENB: aktivní VZT, recirkulace, vlhkost, kogenerace a CHP v H | [aktivní soustavy](references/penb-active-systems.md), [recirkulace](references/penb-recirculation.md), [těsné potrubí](references/penb-ahu-ducts.md), při netěsnosti [skutečné proudy](references/penb-leaky-ducts.md); dolož role a bilance |
| PENB: U, výplně, materiály, dynamika, soustavy a ENEX | [konstrukce](references/penb-construction-methods.md), [další metody](references/penb-six-standards.md), [rozšíření](references/penb-functional-completion.md); dodrž rozsah a původ |
| Připravená data extraktoru a specialisty → náš vlastní výpočet PENB | [příjem v RE:BUILD](references/penb-pipeline.md#připravené-vstupy-do-našeho-nástroje); ulož údaje do našich zdrojových skupin s engine custom a použij naši pipeline |
| PENB: společný případ DEKSOFT/Energie, nativní exporty a přejímka porovnávače | [porovnání výrobců](references/penb-parity.md); nejprve vymez případ, zdroje a předem zdůvodněná kritéria |
| Výslovně požadované zadání srovnávací kopie do DEKSOFTu | [pomocný přenos vstupů](references/deksoft-input-workflow.md); pouze pro samostatné porovnání výrobce, nikdy jako náhrada našeho výpočtu |
| PENB: doložený pasivní výměník bez námrazy, přepočet přívodní teploty po opatření | [vymezená prediktivní větev](references/manuals/penb.md#prediktivní-pasivní-výměník-v-doložené-oblasti-bez-námrazy); nejprve ověř provozní rozsah v aktuálním schématu |
| PENB: vnitřní plocha, plynové vytápění a referenční doklady | [plocha a vytápění](references/manuals/penb.md#doložená-plocha-a-sezonní-vytápění); dílčí přijetí nepotvrzuje celý PENB |
| PENB: sezonní TČ nebo doložené hodinové denní světlo | [TČ a přenos FDS/FDC](references/manuals/penb.md#implementovaná-sezonní-větev-tč); zkontroluj zdroje a samostatné provozní podíly dne a noci |
| PENB: denní světlo z geometrie | [F9](references/penb-daylight-native.md): fotometrie, příčky, řízení |
| PENB: příjem řad 8760 hodin a odlišné konvence referenčního větrání | [přenos a větrání](references/manuals/penb.md#přenos-hodinových-vstupů-a-referenční-větrání); vlastnictví a přesné limity ověř v živém schématu |
| PENB: roční, měsíční nebo hodinová výroba FVE | [výroba FVE](references/manuals/penb.md#výroba-fve-podle-dodané-čsn-en-15316-4-3); zvol doloženou montáž a přesné jednotky, výroba sama nepřijímá celý PENB |
| PENB: více výrobců, priority a akumulace | [společná kniha OZE](references/penb-renewable-dispatch.md); skutečné porty, jediný účet, samostatná přejímka |
| PENB: vlastní spotřeba FVE a rozlišení přebytku hodnocení od přetoku do sítě | [hodinové účtování FVE](references/manuals/penb.md#hodinové-započtení-fve-bez-benefitu-přetoků); výslovný omezený nárok, bez baterie a exportního benefitu |
| PENB: volitelný skutečný přetok do sítě | [zápočet přetoku](references/manuals/penb.md#doložený-benefit-skutečného-přetoku-fve-do-sítě); pouze skutečný hodinový tok do sítě a čerstvé ověření výsledků |
| PENB: baterie jako společný subsystém nebo fyzikální test předehřevu | [bateriová kniha](references/manuals/penb.md#baterie-jako-zdrojově-doložený-společný-subsystém), [fyzikální test](references/manuals/penb.md#fyzikální-test-baterie-a-přebytkového-ohřevu); odliš alokovaný vstup, skutečné porty a samostatnou normovou tepelnou komponentu |
| PENB: zásobníky TV a elektrický dohřev | [vrstvená MethodA, solární ohřev](references/penb-stratified-storage.md), [homogenní MethodB](references/manuals/penb.md#homogenní-předehřívací-zásobník-podle-čsn-en15316-52026), [roční předehřev](references/manuals/penb.md#předřazený-zásobník-v-hlavním-ročním-průchodu); skutečné zdroje, voda a přejímka |
| Faktury, měření, Home Assistant / Loxone, odhalování spotřeby | [spotřeba a cílené testy](references/manuals/consumption.md) |

Přečti vybraný návod před prvním zásahem nebo závěrem v dané větvi.
Návody pro jinou větev načítej až při její potřebě. Neznámý nástroj
nejprve ověř přes get_rebuild_operations a skutečné schéma; nevymýšlej
parametry. Chybějící připojení není úspěšně provedená kontrola.

## Podmínka dokončení

Předej skutečně uložené a zkontrolované výstupy v požadovaném rozsahu,
jejich zdroje a konkrétní omezení. Úspěch solveru ani replay sám
nepotvrzuje věrnost budovy nebo úplnou normovou shodu PENB.
Výsledek pouze z dostupné části budovy označ jako částečný.

Při úpravě pluginu použij [pravidla příspěvků](references/contributing-process.md).
