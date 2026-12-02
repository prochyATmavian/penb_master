# PENB: porovnání s DEKSOFTem a Energií

Použij při návrhu společného případu, nativním přepočtu nebo vyhodnocení
výpočtové shody. Nejprve přečti [společný proces](process-core.md) a aktuální
[metody PENB](manuals/penb.md). Dostupnost API a použité metody ověř ve skutečném
schématu. Pokračuj podle aktuálního plánu a doložených výsledků.

## 1. Vymez případ a nezávislé podmínky dokončení

Odděl shodu vstupů, numerické porovnání, použitelnost aktuální normové metody,
úplnost konkrétního protokolu a skutečný průchod nainstalovaným pluginem.
Dílčí numerická shoda žádný z ostatních stavů automaticky nepřijímá.
Případ má ID, fyzické podklady, jednotky, zvolenou metodu, verzi programu,
klima, kalendář, dobu inicializace, skutečné plochy/objemy, zisky, průtoky,
regulaci, soustavy a odkazy na zdroje. Při rozdílných metodách zaznamenej obě
varianty; nevybírej fyzikální hodnotu podle bližší výsledné spotřeby.

Hodnocená budova, klasifikační reference a požadavková reference mají vlastní
vstupy a výstupy. Jednoduchá kontrola pouze `actual` je výslovně omezený případ;
celé PENB vyžaduje obě příslušné reference a všechny skutečně použité soustavy.
Nevyžaduj dokončení nepoužitého zařízení jako podmínku jiné budovy.
Předepsaná tepelná potřeba převzatá z výrobce může izolovat soustavu; takový
komponentní test neprokazuje nezávislou předpověď tepelného modelu.

## 2. Zafixuj kritéria před skórovaným během

Numerická politika určí porovnávané veličiny, jednotky a hodinové, měsíční a
roční meze s konkrétním zdrojem a důvodem. Nepoužívej univerzální limit v kWh.
Tiskové rozlišení není normová tolerance. Rozliš předepsané normové kritérium,
zdůvodněnou aritmetickou kontrolu a pouhý popis rozdílu. Chybějící teplotní mez
se nedoplní stejným číslem jako výkonová mez; potřebuje vlastní zdůvodnění.

Přesné bajty politiky hashuj před oběma skórovanými výpočty. Tentýž otisk a
skutečné časy začátku/konce zaznamenej u obou běhů. Změna vstupů nebo metody
vyžaduje nový samostatný případ. Neměň původní očekávání ani meze po zjištění
výsledků. Dodatečný přezkum skutečných vstupů lze předat samostatně; nezmění
předem vyhlášená numerická kritéria.

## 3. Spusť a uchovej původní nativní výstupy

Vytvoř oddělené syntetické kopie a před přepočtem odečti skutečně uložené
hodnoty včetně výchozích voleb. Ovládání společného prohlížeče/Windows má
jednoho vlastníka; více agentů nesmí současně měnit nativní úlohu.
Soubory čti a kopíruj až po dokončení výpočtu. Uchovej originální nativní
zadání, identitu úlohy a verzi, hodinové exporty, PDF a jejich otisky.
Historický soubor zůstává historickým souborem i při novém porovnání.

U baterie přečti aktivní způsob zadání: nedostupná akumulace, kapacita
v kWh, nebo počet akumulátorů × Ah × V. Nula na neaktivní kartě nedokládá
absenci baterie. Přijatou konfiguraci ověř také v původním nativním výstupu
a hodinových tocích; rozpor vyřadí běh z bezbateriové přejímky. Uchovej jej
a po opravě vstupu vytvoř nový zmrazený případ, neměň původní kritéria.

U Energie 2026.0 LT nejprve ověř konkrétní licenci přímo v programu:
zaznamenaný dialog odmítl volbu přímého zadání výsledných 8 760 hodinových
produkcí FVE, přestože obecná nápověda plné verze import popisuje.
Tento zákaz neobcházej zápisem do nativních souborů. Pro společnou
předepsanou řadu použij podporovanou plnou verzi nebo DEKSOFT. Samostatný
test s výrobou vypočtenou uvnitř LT může ověřit účetní operátor při
stejných převzatých operandech, ale není důkazem shodného vstupu výroby
mezi všemi třemi nástroji ani nezávislé tepelné předpovědi.

Po změnách v Energii ukliď vlastní pracovní stav: nejprve zachovej nativní
zadání, exporty a jejich otisky. Ověř i dokončovací modály hlavní aplikace;
samotný konec výpočtového procesu nestačí k bezpečnému zavření formuláře.
Potvrď dokončení, potom ulož a zavři naše formuláře a vlastní
instanci. Testovací kopie přesuň vratně do pojmenovaného archivu s mapou
původních cest a kontrolou souborů; nemaž je trvale. Původní úlohu a cizí
otevřené instance ponech zachované. Dolož závěrečný stav a možnost obnovy.

U solárního případu postupuj také podle
[optiky, klimatu a stínění](manuals/penb.md#okna-sluneční-zisky-a-jednoduché-pevné-stínění).
Před přepočtem odečti skutečně uložené g skla, podíl skla/rámu, Fw, pevné
a řízené stínění, orientace a zdroj záření pro hodnocenou i obě reference.
Ověř také zapnutí solárních zisků na úrovni zóny a samostatný Fsky každé
plochy. Absorpce povrchu a výhled na oblohu jsou různá pole; černý povrch
není nulový Fsky. Rozliš souhrnný roční Fsh pro celkové ozáření od koeficientu
přímé složky v doslovné rovnici69. Ani stejný symbol ani číslo nedokládá
stejný operátor. Jejich návaznost přes přílohu F vyžaduje zvláštní zdrojový
přezkum; nepřepisuj jednu definici druhou na základě shody výsledné spotřeby.
Zjednodušená C.5(a) je alternativou k detailní C.5(b); nevyžaduj identitu
koeficientů nepoužité detailní metody jako podmínku přijetí zvolené C.5(a).
Při nulovém diagnostickém faktoru odděl ztráty sáláním od solárních zisků;
měsíční přibližný výkaz nenahrazuje hodinový tepelný tok. Porovnej též
zdrojovou nadmořskou výšku a použitou kapacitu vzduchu podle tabulky20;
nadpis pole nebo shodné klima nedokládá stejnou konstantu solveru.
Rozdíl účinku referenční clony prověř přes definici Fc, g kombinace a
její optické parametry, nikoli dosazením poměru odvozeného z výsledku.
Celkové g okna není totéž jako g samotného skla. Zkontroluj také skutečné
solární zisky v původním exportu: nula při kladném zdrojovém okně a záření
vyžaduje kontrolu přenosu polí či parsování čísel, nikoli automaticky chybu
našeho tepelného jádra. Selhaný první nativní případ zachovej; změněný vstup
nebo opravený přenos má samostatný run a zdrojové otisky. Dokončené vlastní
HTTP/PDF/replay ani předchozí bezokenní etalon samy čerstvou nativní shodu
solárního případu nenahrazují.

### Ověř účel obou referenčních exportů proti pojmenovanému protokolu

Povinně ověř obsah zvlášť pro klasifikaci a pro splnění požadavků. Název
XLSX, popisek odkazu ani parametr URL nedokládají, kterou řadu export
obsahuje. U stejného dokončeného nativního run ID odečti pojmenované hodnoty
z PDF nebo základního přehledu a ulož konkrétní stranu/řádek, jednotky a hash.
Z každého hodinového souboru nezávisle dopočti odpovídající roční potřebu H/C;
rozliš podepsaný výkon od kladné potřeby vytápění a záporné potřeby chlazení,
jednohodinový převod W→Wh i potřebu tepla od spotřeby po účinnostech soustav.
Podle rozsahu stejně zkontroluj ukazatele soustav a energonositelů.

Součty porovnej s hodnotou pro tentýž pojmenovaný účel v rámci doloženého
zaokrouhlení tisku; jde o kontrolu identity exportu, ne novou normovou
toleranci. Pokud jsou referenční řady stejné, ověř, že i pojmenované výsledky
mají být stejné. Shodné řady mohou být legitimní; různé pojmenované výsledky
s neodpovídajícími exporty vyžadují vyřešení významu souborů před hodnocením
jádra. Při nejednoznačném tisku si vyžádej další rozlišující mezivýsledek.

U doloženého exportního aliasu označ větev jako nesprávně přiřazenou nebo
nedostupnou. Zachovej raw soubor, URL/selektor, run ID a pojmenovaný PDF
doklad; původní porovnání neopravuj přepsáním jeho historie. Selektor
`ref_null2022` v jednom zaznamenaném postupu nevrátil zamýšlenou klasifikační
řadu; toto pozorování není univerzální mapovací pravidlo jiných běhů/verzí.
Neoznač správně odlišený nativní výpočet za chybu zákonného referenčního
faktoru. Řadu nepřeznačuj podle názvu souboru, neškáluj ji na požadovaný
součet a nevytvářej domnělý sloupec jako náhradní původní export.

Jestliže přímou správnou řadu nelze získat, lze připravit samostatný řízený
ekvivalentní případ. Jeho zadání a jedinou zamýšlenou změnu zafixuj před
výpočtem, dolož ekvivalenci skutečně použitých tepelných operandů a zachovej
samostatné run/case ID, verzi, vstupní i výstupní hashe. Přezkum musí výslovně
svázat původní účel, původní pojmenovaný PDF výsledek a tento jiný kontrolní
běh. Výsledek označ jako řízený ekvivalent; přímý hodinový export původního
běhu zůstává nezískaný. Shoda s kontrolním případem sama nepotvrzuje jeho
obecnou normovou použitelnost nebo univerzální referenční kapacitní třídu.

Výstup s nulovými zisky může odhalit chybu volitelného grafického exportu
výrobce: zaznamenaná chyba mPDF „Illegal pie plot. Sum of all data is zero“
znamená neúspěšné vytvoření tohoto protokolu. Není to důkaz neprovedeného
výpočtu, pokud příslušný dokončený běh a jiné výstupy existují. Zachovej chybu,
použitelné originály a přesnou mezeru; nedoplňuj chybějící koeficienty či
počáteční stav z blízkosti ročních výsledků a neopakuj tutéž akci bez změny
podmínek. Nepoužij nedoložené interní rozhraní jako náhradu zdrojového dokladu.

## 4. Použij dostupný manifestový porovnávač

V lokálním vývojovém checkoutu RE:BUILD slouží `scripts/compare_penb_parity.py`.
Jde o repozitářový CLI nástroj; nejde o novou MCP operaci zabalenou samotným
návodem. Nejdříve ověř skutečnou cestu, verzi a `--help`. Chybějící nástroj
neoznač za provedený. Podrobné API a příklady mají vlastní zdrojové otisky.

```text
.venv/bin/python scripts/compare_penb_parity.py
  --left LEFT_RUN.json --right RIGHT_RUN.json
  --policy PREDECLARED_POLICY.json --output NEW_COMPARISON.json
  --equivalence OPTIONAL_REVIEW.json
```

Všechny argumenty nahraď skutečnými cestami; použij nový výstupní soubor.
Manifesty `penb-parity-run-v1` mají explicitní verze, run ID, zdrojové otisky,
clock a oddělená `actual`, `classification`, `requirement`. Otisky zdrojů enginu
ověř proti právě použitým zmrazeným souborům. Historický engine po úpravě PDF
nepřejmenuj na nový výpočet; jeho přesné zdroje lze uchovat v samostatné kopii
a tuto cestu výslovně zapsat do manifestu. Cesty k podkladům se řeší vůči
příslušnému manifestu/přezkumu, pokud nejsou absolutní.

CSV/XLSX vyžadují explicitní sloupce, jednotky, případně list/počáteční řádek,
ID zóny a přesných 8760 jedinečných chronologických hodin. Ověř měsíc,
hour-ending, standardní čas a inicializaci; hodinový W a Wh rozliš a převáděj
jen pro doložený jednohodinový interval. Neznámý hash či parametr zůstává
`null` a `unproven`; nenahrazuj jej nulou ani hashem vymyšleného popisu.

Politika `penb-parity-policy-v1` se po běhu nemění. `--equivalence` může
předat nový samostatný hashovaný přezkum vstupů, pokud politika již nepřipíná
jiný přezkum; vztahuje se na skutečné run ID, jejich vstupní vazby a originály.
Samotná deklarace úplnosti nemění doložené rozpory. Nezveřejněný nativní seed
nepředpokládej jako 20 °C: potřebuje zdroj nebo explicitní, nezávisle doloženou
omezenou ekvivalenci inicializace s uvedenou oblastí platnosti.

## 5. Vyhodnoť jednotlivé stavy a zachovej rozsah

Porovnej všech 8760 hodnot, dvanáct měsíců, roční sumy/průměry, maximální
absolutní rozdíl, RMS, součet absolutních odchylek, extrémy a provozní stavy.
Stejný roční součet může skrývat opačné hodinové chyby. Mimo energii používej
příslušné agregace; teploty se nevykazují jako energetické roční součty.

- `0`: všechny deklarované numerické kontroly jsou v předem zdůvodněných
  mezích při přijaté shodě vstupů. Nejde o přijetí celé normové metody/PENB.
- `1`: platný report popisuje neshodu nebo `inconclusive`; prohlédni jeho
  konkrétní důvody, nespouštěj automaticky další roční solver kvůli exit kódu.
- `2`: neplatná či změněná evidence, neúplný clock, jednotky nebo schéma;
  naprav příčinu v nové revizi, nepřepisuj původní uložený výsledek.

`arithmetic_bound_evaluation` a `checks` mohou doložit, že vypočtený rozdíl
splňuje zvolenou aritmetickou mez, zatímco `input_equivalence` a celkový stav
zůstávají `inconclusive`. Výsledek takto popiš; neoznač jej jako plnou shodu.
Chybějící reference, nenastavené meze nebo nepřijatý počáteční stav zachovej.
Normové ISO a veřejné vendor ASHRAE případy se stejným číslem mají vlastní
zadání/klima a oddělený závěr. Staré neshody nezmizí úspěchem jiné sady.

## 6. Předání a další práce

Předej původní vstupy/výstupy, skutečné run ID a verze, source manifesty,
nezměněnou politiku, přezkum vstupů, report a konkrétní zbývající položky.
Nedoložený volitelný export, nepoužitá metoda a chyba předání PDF mají vlastní
rozsah. Jejich evidence nemusí zastavit nezávislou opravu dokumentové části,
pokud zůstane zachovaná identita starých výpočtů a nová změna má vlastní test.

Úplný pracovní průchod dále ověřuje příjem podkladů bez interního override,
vlastní hodnocenou i obě referenční budovy, soustavy, primární energii,
klasifikaci, příslušné části A–K a jejich skutečné hodnoty, všechny strany PDF,
replay a skutečná volání nainstalovaného pluginu. Pole specialisty zůstává
prázdné. Pouze nahrání do portálu ENEX je odložené TODO; místní XML, XSD a číselníky jsou aktivní práce. Počet testů ani tento
návod neodemyká `can_issue` a neprokazuje rychlejší či lepší práci agenta;
pro takové tvrzení je potřeba skutečné párové měření podle procesu hodnocení.
