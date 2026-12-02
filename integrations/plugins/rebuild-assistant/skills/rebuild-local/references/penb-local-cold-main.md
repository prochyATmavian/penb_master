# Lokální zdroj a akumulace chladu v ročním PENB

Použij pouze při skutečně zvoleném lokálním zdroji tepla nebo akumulaci
chladu; jde o vybraný pracovní rozsah, nikoli univerzální přejímku soustav.
Nejprve načti aktuální `get_penb_pipeline_schema` a
`get_penb_extended_methods`; názvy polí a jednotky přebírej z jejich schémat.

## Zdrojový příjem

Zařízení jsou součástí vlastního zdrojového zadání `pipeline_active_systems`:
`local_generation.actual`, `cold_storage.actual` a samostatně
`local_cold_reference.classification` / `.requirement`. Přenes je stávajícím
připraveným příjmem skupin vytápění/chlazení, potom proveď preview a run se
stejnou revizí a otiskem. Výsledek pomocné komponenty sám projekt nemění.
Nedoplňuj roční účinnost odvozenou tak, aby vyšel součet výrobce.

Každé zařízení má identitu, podklady, konkrétní zónu a roli, otisk původního
fyzického zadání i služeb, období a 8760 hodin místního standardního času
bez změny letního času. API odmítá převzatý výsledek jiné role nebo zadání.
Změněné zisky v iteraci váže na nový otisk server; agent nesmí přeznačovat
staré výsledky jako nově spočtené.

## Lokální zdroj

Ulož palivový příkon na bázi výhřevnosti odděleně od užitečného výkonu,
naměřené ztráty a jejich teplotní podmínky, provozní dostupnost, pomocné
příkony a využitelný podíl pomocného tepla. Neznámou minimální modulaci
neodhaduj z jmenovitého výkonu. `local_generator_interval` je samostatná
hodinová kontrola; roční zadání používá `AnnualLocalGeneration`.
Pro doložený komponentní výklad doprovodné přílohy B vyber explicitní
profil v3 a jeho politiku z aktuálního schématu; starší v2 experimenty
s interpolací celkových ztrát zůstávají oddělené a nemigrují automaticky.

Více samostatných lokálních zařízení patří do
`local_generation_network.actual`; každý fyzický přístroj se vyskytne pouze
jednou se svou zónou, provozním kalendářem a výkonovým rozpočtem. Ulož
`local_network_dispatch_basis` a zařízení seřaď podle doložené priority:
další dostane pouze nepokrytou potřebu své místnosti. Pokryj všechny
vytápěné zóny; chybějící výkon nesmí nahradit skrytý kotel. Zachovej jeden
celý tepelný model se skutečnými příčkami a teplotami, nevytvářej nezávislé
jednozónové domy. Každá místnost účtuje vlastní vypočtené palivo, nikoli
podíl ze společného součtu podle potřeby tepla. Pro příslušné reference
vyplň `local_network_reference` s předepsaným vytápěním a samostatně
doloženou pomocnou soustavou. Aktivní VZT, kogenerace, akumulace chladu,
přebytkový ohřev a baterie mají vlastní kombinované návaznosti; tato větev
jejich blokace neobchází. Před uložením použij `prepare_penb_active_inputs`.

V běžném souhrnném, samostatném i sdíleném H/TV zdroji lze použít všechny
vstupní kategorie aktuální přílohy3 vyhlášky, včetně LPG, topného oleje,
tuhých fosilních paliv, účinné SZTE s více než80% OZE a odpadního tepla.
Kategorii dolož; nulový faktor odpadního tepla nenahrazuje jeho dostupné
množství, systémovou hranici ani účinnost předání. U paliv dolož správnou
bázi účinnosti a případný poměr spalného tepla/výhřevnosti. Solární energii
a teplo prostředí nevkládej jako univerzální bezplatný zdroj: vznikají až
v příslušné fyzické bilanci výrobny nebo TČ. Podrobný výrobkový model
musí být použitelný pro skutečný typ zařízení; přejmenování paliva samo
nepotvrzuje jeho působnost.

V hlavním výpočtu vstupuje nová palivová a elektrická bilance před účtování
nosičů, primární energie a FVE. Nepoužívá další obecnou účinnost výroby na
již dopočtené palivo. Užitečný podíl pomocné elektřiny patří do dodaného
tepla; pouze skutečné přebytečné teplo se vrací jako další zisk místnosti.
Pokud je zvoleno samostatné sdílení tepla EN15316-2, vstupem zdroje je jeho
vypočtená potřeba, nikoli znovu násobená původní potřeba místnosti.

## Akumulace chladu

Dolož výrobek, tepelnou kapacitu/fázové meze a zdroje výkladu PCM, průtoky,
kladné teplotní spády, výkonové meze výměníků, příkony čerpadel a skutečné
hodinové povolení nabíjení. Výměníkový limit nenahrazuj vymyšleným vztahem
z pouhého Kv. Řízení CONT/TIME/TEMP/LOAD_PRED vyžaduje vlastní doložené
parametry; nástroj sám nevytváří tarifní optimalizátor.

U zapouzdřeného PCM rozliš vlastní fázový materiál a samostatné teplonosné
médium podle rovnice2 ČSN EN16798-15. Ve výslovné rovnovážné entalpické
větvi lze zadat `initial_state.equilibrated_transfer_fluid`: doložený objem,
vlastní měrnou kapacitu, podklad pro společnou teplotu a volbu
`thermal_equilibrium_with_phase_material`. Hustota média je samostatný
`product.storage_liquid_density_kg_m3`; kapacita kapalného PCM ji
nenahrazuje. Objem kapaliny a větší z objemů obou fází musejí společně
vejít do téhož zásobníku. Médium přidává citelnou kapacitu nad i pod
teplotou přechodu, ale žádné další latentní teplo; přechod má stejnou
energetickou hranici při nabíjení, vybíjení i hledání periodického stavu.
Nedoloženou rovnováhu, nulový objem ani vlastnosti kapaliny nevymýšlej.
Tato větev neřeší protichůdná znaménka tištěných PCM rovnic a není modelem
nerovnovážného přenosu mezi kapslemi a médiem.

Roční kompozice počítá potřebné teplo generátoru a jeho elektřinu pomocí
zadaného modelu EN16798-13, respektuje společnou dostupnost zdroje,
hydrauliky a výměníku a účtuje čerpadla právě jednou. U zásobníku uvnitř
zóny se okolní teplota bere ze současného tepelného výpočtu místnosti;
vnější teplotní řada se nesmí současně vydávat za její vnitřní teplotu.
Kladný i záporný tepelný tok musí projít stejnou kontrolovanou návazností
zisků; nepodporovanou kombinaci konvekčních podílů nelze tiše sjednotit.

Počáteční zásoba je nalezena v dovolené stavové oblasti s podmínkou
periodického návratu. Uchovej zkoušené stavy, otisky vstupů/výstupů,
reziduum, nepřenesenou energii a nepokryté chlazení; přebytek zásoby na
konci roku nelze skrýt jako dodanou energii. Hodinová předepsaná komponenta
`cooling_storage_dispatch` sama roční počáteční stav nehledá.

## Reference a předání

Obě české reference vznikají novým výpočtem s vlastní předepsanou soustavou;
nepřebírají skutečnou výkonovou křivku, zásobník ani jeho počáteční stav.
Vybraný obytný rozsah nemá referenční chlazení ani zásobník. Pomocné příkony
reference vyžadují samostatný zdroj a topologii: ventilátor lokálního zdroje
není automaticky čerpadlem vodní referenční soustavy. Parametrický výpočet
A.13 nepotvrzuje správnost automatického výběru topologie.

Přečti porty `local_cold_source_ports`, přehled ztrát/zisků, diagnostiku
konvergence, soustavy v části G protokolu a všechny metodové blokace.
Stáhni PDF i replay, ověř součty a skutečný opakovaný výpočet. Zachovej
neověřený výklad rovnic a přijetí soustav jako samostatné stavy; funkční
zdrojový průchod neznamená normově přijatý nebo vydaný PENB.
