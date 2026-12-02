# Volba teploty, solární termika a export ENEX

Použij při zadávání těchto voleb nebo při pokračování implementace;
nejdříve načti aktuální `get_penb_working_schema` a `get_penb_extended_methods`.

Při vývoji úplného modulu načti také `get_penb_functional_inventory`.
Zachovává původních23oblastí a uvádí konkrétní funkce, zdrojové soubory,
vstupy, výstupy a zbývající práci; nejde o procento normové přejímky.
Podle současného vývojového plánu nejprve dokonči funkce a napojení,
průběžně kontroluj rovnice a změněné komponenty a teprve po uzavření
funkčního rozsahu spusť celkové průchody a nová porovnání s výrobci.
Nezaměň chybějící metodu, chybějící zapojení, neuzavřený výklad a pouhý
chybějící údaj konkrétní budovy; poslední patří do dotazů na podklady.
`remaining_implementation_functions` blokují vstup do závěrečné fáze;
`remaining_independent_validation` se v této fázi teprve ověřují.
Nevytvářej kruh, ve kterém závěrečné testy smějí začít až po svém úspěšném
dokončení. Oba seznamy zůstávají v inventáři a jejich oddělení nepřijímá
žádný výpočet, normovou zkoušku ani výsledný průkaz.

1. Standardní požadavek profilu zůstává operativní; nevyplněná
   `zones.<id>.temperature_control` zachovává dosavadní výpočet i serializaci.
   Výslovná volba `{kind: air|operative, source_basis: ...}` mění pouze
   regulovanou veličinu, nikoli fyzické povrchové teploty nebo profil offsetem.
   Stejná volba se dědí do samostatně sestavených referencí a platí i ve
   větvích s příčkami. Vykázaná operativní teplota zůstává polovinou součtu
   teploty vzduchu a plošně vážené sálavé teploty. U vzduchové volby dolož
   technologický požadavek; její normovou použitelnost pro PENB nepovažuj
   za ověřenou jen podle uzavřené numerické bilance nebo nabídky DEKSOFTu.
   Podporovaná detailní metoda sdílení s operativním požadavkem není bez
   další doložené vazby kombinovatelná se vzduchovou volbou.
2. `calculate_penb_extended_method(operation=solar_thermal_monthly,...)`
   počítá připravené měsíční servisní vstupy ČSN EN15316-4-3, metoda2,
   rovnice29–48; vyžaduje dvanáct měsíců, příslušné koeficienty a zdroje.
   Podíly H/TV rozdělí jednu plochu kolektoru, zásobník a čerpadlo; výstupy
   ponechají solární teplo, zálohu, ztráty a pomocnou elektřinu odděleně.
   Nedopočítávej neověřenou referenční teplotu TV ani nerozděluj měsíční
   výrobu na vymyšlenou hodinovou řadu. `main_assessment_integration=false`
   u tohoto měsíčního nástroje vymezuje jeho samostatný rozsah; pro hlavní
   hodinový průchod použij `get_penb_pipeline_schema.solar_thermal` a postup
   v `penb-pipeline.md`, část „Solární termika v hlavním hodinovém výpočtu“.
   Vymezené zapojení už počítá kolektor, vrstvený zásobník, zbytkové H/TV,
   čerpadlo a reference, ale nemá automatickou úplnou normovou přejímku.
   Aktuální vícevrstvou MethodA a vybrané zapojení společného solárního
   a přímo odporového zásobníku TV popisuje
   [jeden zásobník a jedna energetická kniha](penb-stratified-storage.md);
   nezaměň jej za starý měsíční výpočet či jednoduchý předehřev MethodB.
3. TODO smí zůstat pouze u skutečného odeslání do ENEX; místní příprava XML,
   jmenovité údaje, číselníky a oficiální XSD jsou aktivní práce.
   `document_data.enex_export.zones` přijímá výslovná vykazovací fakta;
   příkon TV nesmí být nahrazen tepelným výkonem H, procenta pokrytí musejí
   být úplná a n50 není běžná provozní infiltrace. Chybějící hodnoty nevyplňuj
   nulou a ze syntakticky správného XML nevyvozuj úřední kompatibilitu.
   Starý export verze1 se při reprodukci historického protokolu zachovává.
4. Funkčnost, samostatná normová přejímka a konkrétní porovnání s výrobci
   mají odlišné stavy; jediný přijatý etalon ani počet dílčích testů neznamená
   úplné funkční pokrytí, stoprocentní shodu nebo oprávnění vydat PENB.
