# Stejné vstupy při porovnání PENB programů

Použij před novým porovnáním s DEKSOFTem nebo Energií, včetně LT; tento
postup nenahrazuje normové ověření metody ani připravenost skutečného PENB.

1. Před výsledky ulož původní podklady, verze programů a tabulku skutečně
   použitých vstupů: geometrie, klimatická data a časová osa, zisky, větrání,
   konstrukce, reference, soustavy a hranice jejich energie. Každá položka má
   vlastní původ, jednotku a způsob zadání v obou programech.
2. Nestačí stejně pojmenované pole nebo viditelná nabídka. Ověř přijetí
   konkrétní hodnoty a její zpětné zobrazení; omezená licence může nabídku
   zobrazit a po výběru ji odmítnout. Takový vstup je nepřenositelný, nikoli
   nula nebo potvrzený výpočet.
3. Pevná výměna vzduchu v 1/h a těsnost n50/q50 při 50 Pa jsou odlišné
   vstupy. Nepřeváděj je odhadem ani přizpůsobováním roční spotřebě; tlakový
   výpočet navíc potřebuje vítr, teploty a další skutečně použité parametry.
   Podporu jeho kombinace s rekuperací ověř v aktuálním schématu a přejímce,
   nikoli pouze existencí dvou samostatných funkcí.
4. U FVE zachovej celý původní hodinový průběh a jeho jednotky. Odděl DC,
   AC, konverzní ztráty, vlastní užití a export; součet importovaných dat
   potvrzuje přenos vstupu, nikoli shodu celého PENB. Výrobu zadej ze
   zdrojového návrhu, nikoli z cílové roční spotřeby budovy.
5. Pokud se vstup nebo zapojení nedá zadat stejně, označ přesnou překážku
   zvlášť jako omezení licence, zadání nebo naší implementace; nejde o
   technickou nemožnost instalace. Nový společný kontrolní případ musí mít
   nové doložené zadání před výsledky, zatímco původní případ zůstane zachovaný.
6. Teprve po srovnání vstupů proveď výpočty a porovnávej stejné role skutečné
   a referenčních budov, dílčí hodinové a roční energie, soustavy a PDF.
   Numerický rozdíl vysvětli na příslušných operandech a platné normě;
   výsledky komerčního programu nejsou náhradou normového postupu.
7. Pracuj v samostatných pojmenovaných testovacích kopiích a zachovej jejich
   nativní zadání, výstupy i selhání. Po práci ulož a zavři pouze vlastní
   formuláře a procesy; rozpracované cizí úlohy ani jejich chybové dialogy
   bez odpovídajícího oprávnění neukončuj.

Přenos zdrojové studie H do hlavního dokumentu popisuje
[zdrojový dokumentový průchod](penb-source-H-document.md). Jeho případná
úplná připravenost se vztahuje pouze na skutečně ověřené použité metody;
nepotvrzuje univerzální shodu všech programů a podporovaných soustav.
