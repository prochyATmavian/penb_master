---
name: reconstruct-building
description: Vytvoř pracovní 3D model budovy v lokálním RE:BUILD z PDF půdorysů, řezů, PENB, fotografií, IFC, RoomPlan nebo veřejných dat. Připrav normové zadání PENB s doloženými vstupy a předáním specialistovi. Při každé modelaci zkontroluj fotografické pokrytí všech fasád; chybějící pohledy povinně zkus dohledat na internetu a ověř správnou budovu. U každé části označ zdroj, odhad, chybějící informace a rozpory, zachovej originály a připrav opakovatelné exporty.
---

# RE:BUILD: reconstruct-building

Sestav a ověř pracovní model z doložených podkladů nebo připrav zadání PENB.

**Nejprve přečti [společný proces](../rebuild-local/references/process-core.md).** Urči cíl,
rozsah a stav projektu. Postupuj jeho šesti kroky v rozsahu zadání;
při pokračování načti aktuální plán a navazuj na doložený stav.
Jasné zadání proveď, nezůstávej u návrhu postupu.

## Technické návody podle aktuálního kroku

| Situace / krok | Přečti před provedením |
| --- | --- |
| Příjem, zdroje, fotografie, okolí, evidence a předání | [evidence](../rebuild-local/references/manuals/evidence.md), [veřejné podklady](references/public-sources-workflow.md), [vnější podmínky](references/environment-workflow.md) podle právě řešeného tématu |
| Dokumentový model: kalibrace, patra, přepis, přejímka | [výkresy](references/drawing-workflow.md), [audit dispozice](references/drawing-audit-workflow.md), [fyzická přejímka](../rebuild-local/references/manuals/document-quality.md) |
| Úplný rozbor → geometrie a 3D → materiály → zóny → soustavy → PENB | [návazný příjem](../rebuild-local/references/intake-flow.md); načti get_intake_flow a get_intake_audit, všechny listy a požadavky musí být posouzené; lidské kontroly nepotvrzuje AI |
| Překryv výkresů, ruční opravy a konkrétní vazby | [kontrolní průvodce](references/review-workspace-flow.md); stejný přepis a funkce pro AI i UI |
| Nový nebo opravovaný LLM přepis geometrie výkresů | [tři nezávislí subagenti a konsenzus](references/llm-drawing-consensus.md); povinně před přepisem, všichni řeší stejný rozsah pomocí funkcí |
| Přiřazení řezů k půdorysům, výšky a otvory mezi listy | [vazby řezů a půdorysů](references/section-plan-association.md); nejdříve tři nezávislé mapy částí/stavů, pak tři přepisy otvorů |
| Stav modelu, skladby, U, zdrojové objemy, přenos údajů | [přenos a stav](../rebuild-local/references/manuals/source-transfer.md); povinně před přiřazením katalogu / přípravou výpočtu |
| Otvory, hostitelé, světlíky, schodišťová rozhraní | [otvory a rozhraní](../rebuild-local/references/manuals/openings.md); související vzduchové objemy také přenos a stav |
| RoomPlan, IFC, GLB, registrace, prostorové opravy | [scany](references/scan-workflow.md), [návaznosti a opravy](../rebuild-local/references/manuals/scans-and-repair.md) |
| Provozní EnergyPlus: zóny, export, všechny varianty, roční běh | [provozní postup](../rebuild-local/references/manuals/operational.md), [zemina](../rebuild-local/references/manuals/ground.md); před solverem také přenos a stav a přezkum prostředí |
| PENB, reference, porovnání s DEKSOFT / Energie, pracovní protokol | [normová větev](references/penb-workflow.md), [metody a omezení](../rebuild-local/references/manuals/penb.md); aktuální stav ověř v API |
| Celý PENB od podkladů po klientský dokument | [pipeline PENB](../rebuild-local/references/penb-pipeline.md); postupuj podle aktuálních etap a obsahové i výpočtové přejímky |
| Faktury, měření, Home Assistant / Loxone, odhalování spotřeby | [spotřeba a cílené testy](../rebuild-local/references/manuals/consumption.md) |

Přečti vybraný návod před prvním zásahem nebo závěrem v dané větvi.
Návody pro jinou větev načítej až při její potřebě. Neznámý nástroj
nejprve ověř přes get_rebuild_operations a skutečné schéma; nevymýšlej
parametry. Chybějící připojení není úspěšně provedená kontrola.

## Podmínka dokončení

Předej skutečně uložené a zkontrolované výstupy v požadovaném rozsahu,
jejich zdroje a konkrétní omezení. Úspěch solveru ani replay sám
nepotvrzuje věrnost budovy nebo úplnou normovou shodu PENB.
Výsledek pouze z dostupné části budovy označ jako částečný.

Při úpravě pluginu použij [pravidla příspěvků](../rebuild-local/references/contributing-process.md).
