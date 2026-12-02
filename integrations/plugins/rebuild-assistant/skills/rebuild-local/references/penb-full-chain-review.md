# Přejímka celého průchodu PENB

Použij při dokončování PENB nebo při ověřování změny výpočetního modulu.
Připravená data nejdříve přijmi standardní pipeline; srovnávací program
nenahrazuje náš výpočet ani zdroje skutečné budovy.

1. Zmraz zadání, verzi programu a předem stanovená kritéria. Rozliš skutečnou
   budovu a každou použitelnou globální referenci podle čerstvého právního
   plánu; každá použitá role musí mít vlastní vstup a výsledek. Stejná roční
   suma ještě neznamená stejné vstupy.
2. Ověř dostupnost konkrétní kombinace metod v aktuálním preview. Přijatá
   jednotlivá podlahovka, FVE nebo zásobník nepotvrzují jejich libovolné
   společné zapojení. U více zón ověř také solární přejímku a odděleně
   zdrojovou EVP celé budovy i tabulku vnějších ploch jednotlivých zón.
3. Proveď roční výpočet a kontroly bilancí. U předehřívacího zásobníku ověř
   elektrický vstup, užitečné teplo, změnu zásoby a znaménkový tok do místnosti;
   záporný tok nesmí být oříznut. Zkontroluj konvergenci tepelné návaznosti.
4. Odliš tři druhy problému: chybějící údaj budovy, nepřijatá kombinace metod
   a změněná zdrojová revize programu. Kontrola posledního typu vyžaduje
   vývojářský přezkum zachování původní větve; není pokynem přepsat hash,
   potvrdit klientské `verified=true` nebo opakovaně žádat údaj od uživatele.
5. Při porovnání s DEKSOFTem/Energií porovnej hodinu po hodině zvlášť potřebu
   tepla, výrobu, distribuci, sdílení, pomocnou energii, paliva a elektrické
   toky. Shoda tepla a plynu nepotvrzuje shodu pomocné elektřiny ani celého
   PENB. Tištěný údaj posuzuj v jeho skutečné přesnosti; inženýrský cíl
   porovnávače nevydávej za obecnou normovou toleranci.
6. Exportuj klientské PDF, vývojovou přílohu a reprodukční balíček. Otevři
   všechny stránky PDF, ověř části A–K, tabulky nosičů, opatření a alternativy.
   Nový replay musí znovu spočítat hodnoty; pouhé načtení uloženého PASS
   nenahrazuje reprodukci. Chybu kontroly PDF odděl od číselné neshody solveru.

### Dvě zóny se zjednodušeným stíněním C.5(a)

Pokud aktuální výsledek použije `source_bound_two_zone_uncoupled_C5_solar_ports_v1`,
ověř přesně dvě zdrojově vymezené zóny a společnou fyzickou příčku v režimu
`uncoupled_iso52016`. Celý zdrojový dokument předej beze změny; klasifikační
i případnou požadavkovou referenci sestav pro celou budovu, nikdy jako dva
menší projekty.
Poměr oken k fasádám se odvozuje z celé budovy a každé okno si ponechává svou
plochu, orientaci, optiku a historii referenční clony.

Vstupní kontrola musí mít čerstvou vazbu na podklady, kapacity a zdrojové
revize; pro výsledek navíc vyžaduj `heat_results_checked=true` a všechny
použité role. Ověř měsíční solární zisky obou zón, měsíční součet absorpce
i roční absorpci jednotlivých ploch. Případný vratný tok zásobníku patří
pouze vlastní zóně a musí projít znaménkovou konvergencí s její teplotou.
Změna pořadí zón nesmí přesunout okno ani tok do jiné místnosti.

Tato větev nepřijímá detailní překážky, předchozí povrch podle přílohy D,
další zóny, aktivní přívod VZT ani nové zdrojové zemní nebo hmotové balíčky.
Nepoužitou identitu detailní F.1/rovnice 69 nevyžaduj jako překážku zvolené
C.5(a); její `not_applicable` nezaměň za ověření detailní metody. Dílčí
solární přejímka nepotvrzuje zapojení zdrojů, FVE, zásobníku, celý PENB ani
novou nativní shodu s výrobci; rozhoduje aktuální souhrn skutečně použitých
metod a dokumentová připravenost.

U podporované tepelné větve musí aktuální přehled ověřit také skutečnou budovu
a všechny použitelné reference: vlastní počáteční stav, 744 rozběhových a 8760
výsledných kroků, řízení, kapacity příček a odvozené bilance. Ověření solárních
portů tuto kontrolu nenahrazuje. Nepřítomné zemní, hmotové nebo aktivní porty
ponech jako `None`; nepřidávej prázdný objekt, který by vypadal jako instalovaná
nepřijatá metoda.

U zdrojově doloženého prodeje nebo pronájmu existující budovy smí aktuální
právní plán výslovně stanovit pouze skutečnost a klasifikační referenci;
požadavková reference pak musí být `None`. Absence výsledku sama toto
rozhodnutí neurčuje. Novostavba dál vyžaduje obě reference a nesmí se
převést do jednodušší větve kvůli chybějícímu výpočtu. Nové dvourolové
přijetí potřebuje svůj vlastní čerstvý běh a otisk, nikoli přeznačení
starého neověřeného reportu.

Pro úplnou část E nastav ve zdrojově přeneseném zadání
`include_gain_attribution=true` před ročním během. Změna patří nové revizi
zadání; starý výsledek s jiným otiskem se nesmí přejmenovat. Vybraná
nepropojená větev provede jeden další výpočet celé budovy bez vnitřních
a okenních solárních zisků a nezávisle zkontroluje oba průběhy. Denní
proporcionální rozdělení je výslovná vykazovací konvence; hodinový záporný tok
zásobníku se zachová a nesmí být připsán obálce ani výrobě FVE.

### Zdrojově doložená opatření

Při přípravě čtyř rodin H nejprve použij [příjem návrhů H1](penb-alternative-studies.md).
Jeho výsledek nepředstavuje roční výpočet ani přijetí alternativ.

Než předáš `measures_package`, ověř v aktuálním schématu dostupnost
`record_penb_measures_proposal`. Zaregistruj celý typovaný návrh s původem
v již uloženém originálu a následně přes `record_source_data` dolož přesný
celobudovový záznam i zkontrolovanou stránku podle vrácené cílové cesty.
Samotné uložení návrhu nepřijímá jeho zdroj ani výpočetní metodu. Existující
návrh nepřepisuj jinými parametry; nová varianta má vlastní ID a podklad.

Při ověření musí nová konfigurace přesně vzniknout použitím tohoto návrhu
na původní úplné zadání. Zachovej celý původní dokument, geometrii zón,
lokalitu, právní účel a referenční konvence. Stav před zařazenou alternativou
vzniká doloženou filtrací jejího opatření z celého balíku; libovolný podmnožinový
návrh není zdrojovým důkazem. Nové fyzikální větve stále potřebují vlastní
přejímku.

Před dalším ročním během zkontroluj také skutečné podklady části H a J.
Chybějící posouzení čtyř alternativ nevyplňuj odhadnutou úsporou a neoznačuj
všechny alternativy za technicky neproveditelné kvůli průchodu kontrolou.
Vyžádej konkrétní technický návrh, místní provozní omezení, ceny, investici
a životnost. Roční energie a úspory má dopočítat nástroj ze srovnatelných
vstupů; nežádej uživatele, aby nahradil chybějící výpočetní větev vlastním
výpočtem. Neověřená kombinace soustav nebo chybějící automatika čtyř alternativ
je úkol vývoje. Vstupní podklady a implementační mezeru vykazuj odděleně.

Existující externí studie může být samostatným podkladem, ale samotné zapsání
jejích ročních čísel nepřijímá metodu. Současná automatická větev H má omezený
scénář upgradu již instalované KVET; nepřenášej toto přijetí na společný kotel,
podlahovku a předehřev ani na další TČ/SZTE/OZE varianty. Nulovou nebo zápornou
úsporu nepřeváděj na kladnou kvůli průchodu schématem. Chybí-li dané větvi
podpora takového výsledku, jde o omezení programu. Obecný peněžní
porovnávač přijímá i nulový a záporný rozdíl nákladů v Kč/rok; nezaměňuj jej
s energií v kWh/rok ani s ekologickým porovnáním primární energie.
U kladné investice a nekladné peněžní úspory běžné alternativy nevypisuje
číselnou návratnost a ekonomické kritérium není splněné; nulová investice
s nekladným tokem a zvláštní nekladná větev SZTE zůstávají výslovně
`criterion_unresolved`, pokud není doložen použitelný výklad. Plný
diskontovaný výpočet EN 15459 toto kritérium automaticky nenahrazuje.
Neúplná metoda není pokynem k úpravě skutečných čísel. Zkušební autorský scénář
nenahrazuje údaje skutečného domu.

Předání musí uvést přesný rozsah skutečně dokončeného případu, zbývající
výpočtové a dokumentové blokace a vazbu na zdrojovou revizi. Úspěšný
syntetický případ s aktivní VZT a kogenerací nepotvrzuje automaticky běžný
vícezónový dům s podlahovkou, FVE a zásobníkem. Nepodepsaný dokument k odborné
kontrole není vydaný PENB; ENEX a podpis mají samostatné integrační stavy.

### Společná příprava teplé vody

Pokud výsledek G obsahuje `dhw_systems`, přečti společnou potřebu a zdrojové
řádky jako dva různé pohledy: potřeba TV se vykáže jednou, zatímco kotel
a elektrická vložka mají každý vlastní tepelný výstup a vstup energonositele.
Podíl zdroje na dodaném teple není automaticky jeho podílem na užitečné
potřebě. Neutrální účinnost výpočtového portu není účinnost celé soustavy.

Poměr užitečné potřeby k teplu na výstupu zdrojů se smí uvést jen s přesným vymezením
hranice, obdobím a názvem použité vykazovací konvence. Neoznačuj jej za
jediný normový vzorec bez doloženého článku a použitelné národní volby.
Palivo a pomocná elektřina zůstávají v knihách dodané a primární energie,
i když nejsou jmenovatelem zvoleného čistě tepelného poměru. Dva souhrny
části G musí ukazovat stejnou zvolenou hranici; opačná znaménka tepelných
toků do místnosti se nesmějí ztratit při formátování.
