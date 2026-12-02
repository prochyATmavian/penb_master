# Technický postup: ground

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Automatické odvození teplot zeminy (0.8.64)

Teploty styku zeminy s budovou nejsou chybějící podklad od uživatele. Jsou
ODVOZENÝM výsledkem počasí EPW, skutečné geometrie základů a skladeb, provozu
a nativního výpočtu Slab/Basement. Místní λ, hustota, kapacita půdy a povrch
jsou samostatné doložené údaje nebo výslovné pracovní předpoklady; neměřené
hodnoty neoznačuj jako místní průzkum. Nenahrazuj styčnou teplotu nenarušenou
půdou EPW ani jedinou konstantou pro finální sezonní model.

get_calculation_review rozlišuje derived_pending / ready_for_preparation a
preparation_tasks od chybějících dokumentů. Při derivovatelném profilu použij
prepare_ground_model(project_id,expected_revision,baseline_only=false) BEZ
reference_job_id. Funkce sama vytvoří izolovanou ground-reference úlohu:
1. Roční referenční výpočet skutečné budovy a všech opatření se stejným počasím
   a okolím; konstantní zemina existuje pouze v pomocném snapshotu, nikdy
   nepřepíše projekt a nikdy se nevydává za finální výsledek.
2. Z každé vlastní reference převezme 12 měsíčních vnitřních teplot kontaktních
   zón a nativním Slab/Basement odvodí vnější teploty základů každé varianty.
3. Vyžaduje konvergenci, 12 platných měsíců, shodu fyzikálních vstupů/EPW
   a uloží profily, nativní vstupy, hashe a provenance.temperature_basis=derived.
   Bez změny geometrie či původních zdrojů vznikne nová neschválená revize.

Vyčkej get_job complete, načti novou revizi a get_calculation_review. Finální
porovnání vyžaduje nově prohlédnutý hash; nedělej automatické lidské schválení.
Přezkum okolí mohl zastarat a musí se znovu posoudit, nikoli přeznačit hashem.
Pokud metoda není podporovaná nebo solver nekonverguje, řeš konkrétní příčinu;
nepožaduj po člověku dodání vypočtených teplot. baseline_only=true je výslovná
omezená diagnostická cesta, pro porovnání opatření standardně patří false.
UI před výpočtem nabízí stejnou implementovanou akci „Dopočítat zeminu pro
všechny varianty“. Program odvození provede, uživatel nedodává tabulku teplot.



## Sezonní zemina pro budovu bez suterénu (0.8.61)

get_ground_model rozlišuje foundation_kind=slab/basement zaktuálních
analytických kontaktů Ground; nesmí vymyslet zapuštěnou stěnu jen kvůli
spuštění staré metody. prepare_ground_model používá pro desku bez zapuštěných
stěn nativní Slab26.1, pro suterén dosavadní Basement. Slab vyžaduje jednu
úroveň desky a skutečné A/P vpodporovaném rozsahu1,5–22m. Nestejné podlahy
se pro pomocný půdní výpočet sdruží plošně váženou paralelní vodivostí a
plošnou hmotou/kapacitou; hlavní model zachová každou přiřazenou skladbu.
Veškerý její odpor je už vMatlProps, takže pomocná Insulation=0 jej nesmí
započítat podruhé. Ekvivalentní tloušťka0,2m je pomocná numerická reprezentace,
ne změna doložené skladby. Povrchy půdy, místní půdní vlastnosti a společný
měsíční profil zůstávají výslovné odhady; nejde o Kiva ani normový ISO13370.

Ulož původní plný roční běh, přípravu půdy přes API, hash skutečného
Slab/Basement a jeho IDD, nativní vstup, dosaženou konvergenci a12měsíčních
teplot VNĚJŠÍHO líce. Neber EPW nenarušené teploty ani vnitřní povrch jako
náhradu. Nulový návratový kód bez konvergence či úplného rozvrhu nestačí.
Po přípravě obnov posouzení okolí a celý výpočet se sezonní hranicí opakuj.
Zdroj: oficiální26.1 SlabGHT.idd, src/Slab a AuxiliaryPrograms.

