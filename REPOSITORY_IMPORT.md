# Import existujícího projektu do Gitu

Tento repozitář byl založen importem existujícího pracovního projektu dne **2. 12. 2026**.
Dřívější vývoj probíhal bez Git commitů. Úvodní série commitů proto rozděluje
jeden dochovaný stav podle technických částí; nepředstavuje původní historickou
posloupnost editací. Datum autora i vytvoření commitů zůstává skutečným datem importu.

Dřívější milníky a jejich podklady jsou v [přehledu vývoje](docs/development-history.md).
Přehled uvádí datované soubory a jejich SHA-256, nikoli domyšlené pracovní hodiny
nebo zpětně vytvořenou aktivitu na GitHubu.

## Rozsah

Součástí jsou backend RE:BUILD a výpočtové jádro PENB, web, syntetické testovací
případy, nástroje vývoje a validace, MCP integrace a zdrojový plugin. Samostatný
kód aplikace SUNIO je v jiném pracovním projektu a tento import jej nekopíruje.

Mimo repozitář zůstávají originály dokumentů budov a fotografií, projekty uživatelů,
licencovaná znění norem, komerční exporty a rozsáhlé výpočetní artefakty, databáze,
virtuální prostředí, stažený EnergyPlus/COLMAP a balíčky třetích stran. Tyto soubory
se v původní pracovní složce nemažou.

Číselné klimatické a uživatelské profily MPO ENB2023 jsou výjimkou: jádro je
přímo používá, proto jsou přiložené spolu s původními URL a kontrolními součty.
Nejde o přiložená plná znění ČSN.

Po importu do soukromého repozitáře přibyla také
[testovací sada BD Třeboňská 672](penb-master/README.md#třeboňská-672-a-ověření)
pro beta test PENBMasteru.

## Spuštění a ověření

Spuštění původní aplikace a rozsah jejích výpočtů popisuje [technická dokumentace RE:BUILD](REBUILD.md). EnergyPlus,
EPW počasí a některé zdrojové validační sady vyžadují samostatné místní nastavení;
proprietární ani licencované podklady se jejich absencí nenahrazují.

Kompilace Pythonu, webové testy a vybrané regresní testy jsou zachyceny v
[protokolu importu](docs/history/import-verification.json). Jde o kontrolu tohoto
importu, nikoli nové potvrzení normové správnosti všech metod nebo celého PENB.
Starší číselné stavy v dokumentaci RE:BUILD a vývojových plánech zachovávají tehdejší kontext.
