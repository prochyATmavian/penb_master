# Technický postup: penb

Přečti při odpovídající situaci z rozcestníku SKILL.md. Text zachovává
technická pravidla výchozí verze 0.8.64, totožné oddíly jsou sloučené.
Dílčí příklady nejsou výchozí hodnoty pro novou budovu. Při změně API
ověř aktuální schéma a stav. Novější konkrétní pravidlo nahrazuje starší
postup ve stejném rozsahu; ostatní omezení zůstávají platná.

## Rozsah PENB a shoda s Energií / DEKSOFTem

Pro společný nativní případ a manifestové vyhodnocení přečti
[postup porovnání výrobců](../penb-parity.md); rozlišuje předem vyhlášené
numerické meze, přezkum vstupů a úplnou přejímku.

Použij při vývoji, výběru metody a přejímce normové větve. Cílem je PENB podle
aktuálně použitelných ČSN a českých pravidel, se shodnými výsledky v předem
zdůvodněné numerické toleranci vůči Energii a DEKSOFTu při ekvivalentních
vstupech a shodné přípustné metodě. Pro tento cíl nevyžaduj podrobnější
provozní model, než vyžaduje příslušný normový postup PENB.

1. Zafixuj podklady, geometrii, klima, profily, systémové hranice, referenci,
   sezonní faktory, pomocné spotřeby, verze a volby metod ve všech programech.
   Rozdílné metody nesrovnávej jako stejné zadání jen podle shodné geometrie.
2. U TČ preferuj doložený sezonní/provozní topný faktor pro vytápění a TV,
   jestliže je tento postup přípustný pro daný případ. Pomocné spotřeby ani
   regulaci nezapočítej podruhé. Podrobná provozní simulace jednotlivých
   startů a cyklování není všeobecnou podmínkou dokončení PENB; je mimo
   aktuální cíl, pokud ji zvolená přípustná metoda výslovně nepotřebuje.
3. Při rozdílu Energie a DEKSOFTu zachovej oba výsledky a odliš nastavení
   od výpočtové metody. Rozhodne doložený výklad ČSN a českých pravidel;
   výsledek neprůměruj, neladíš k němu fyzikální vstupy a neoznačíš současnou
   shodu s oběma za ověřenou, dokud rozdíl nevyřešíš.
4. Tepelné jádro dál nezávisle ověřuj. Testy ASHRAE a ISO se stejným číslem
   mohou mít jiné vstupy a klima; vyžaduj shodnou sadu a předem určená
   kritéria. Staré neshody nemaž ani z úspěchu jiné sady nevyvozuj jejich
   vyřešení. Porovnání výrobců samo nepřijímá ČSN.
5. Provozní regulace, predikce spotřeby a výzkumné detailní modely zůstanou
   samostatně; jejich dokončení nepřidávej jako podmínku tohoto PENB modulu.
   Lokální ENEX export a jeho schéma zůstávají aktivní prací; odložené je pouze skutečné nahrání do portálu.

### Výroba FVE podle dodané ČSN EN 15316-4-3

Použij `get_penb_schema.photovoltaic_production` a aktuální pracovní schéma.
Metody4/5/6 počítají čistou výrobu z dávky záření **kWh/m² za interval**,
výkonu STC a výslovně zvoleného činitele výkonnosti. Roční dávku nerozděluj
uměle do8760hodin; měsíční metoda má12měsíců. Výkon dolož buď údajemSTC,
nebo čistou plochou bez rámu/mezer a doloženýmKpk; obě cesty nesčítej.
U hodinové metody neintegrovaných panelů s volnou zadní plochou je činitel1;
jiná montáž vyžaduje doložený výběr. InformativníC.4 není automatická česká
volba a francouzské zónyC.1/C.2 nejsou české klima. Do rovnice68 nepřidávej
druhý teplotní pokles ani pracovní ořez střídačem.

Do hlavního zadání přenášej `pv.normative_production` ve skupině`renewables`
přes stávající evidenci a `preview_penb_working_calculation`; dodrž přesnou
revizi a otisk náhledu. Instalovaný `capacity_kwp` musí odpovídat doloženému
STC. Adaptér převádí své průměrnéW/m² jednou na hodinovékWh/m². Jeho tato
vymezená větev zatím vyžaduje doloženou absenci překážek FVE; tvrzení
`already_included` nepřijímá, protože obecný obzor fasády sám nestíní panely.
Samostatný produkční komponent naopak umí už zastíněnou zadanou řaduPOA.

Ve vymezeném propojení není baterie, přebytkový předehřev ani benefit přetoku;
EPB odběry mají přednost, ostatní spotřebiče nepatří do dodané energiePENB,
přetok zůstává vykázaný. Skutečná výroba se nepřebírá do reference. Původní
pracovní PR/střídačové nastavení starých projektů nesmíš tiše přepnout.
Zkontroluj `storage.photovoltaic_production_audit`, všech8760výrob, roční
součet a obě reference v JSON/PDF/replay. Aritmetická přejímka výroby
nepotvrzuje transpozici, české vstupy, solárnětepelné metody1–3, akumulaci
ani celkový `case_readiness`; rozhodují aktuální oddělené doklady a mezery.

### Hodinové započtení FVE bez benefitu přetoků

Použij při FVE na hodnocené budově nebo uvnitř její systémové hranice,
která patří pouze tomuto hodnocení, bez baterie, PVT a přebytkového ohřevu.
Načti `get_penb_schema.photovoltaic_accounting`; zdrojové skutečnosti předej
v `pv.accounting_evidence` společně s `pv.normative_production` ve skupině
`renewables`. Metoda `CZ264-2024-hourly-PV-no-export-benefit` výslovně
neuplatňuje volitelný benefit exportu podle §5 odst.2; není tvrzením, že
česká výchozí hodnota `k_exp` je0, ani přijetím obecného exportního postupu.

Hodinový výpočet nejprve pokrývá elektrické služby PENB, pak modelované
ostatní spotřeby a zbytek vykáže jako přetok do sítě. Přebytek za hranicí
hodnocení PENB zahrnuje i použití pro ostatní spotřebiče; nesmíš jej vydat
za měřený fyzický přetok. Vlastní FVE mění energonositel, nemaže energetickou
potřebu služeb; použitá sluneční energie zůstává v dodané energii. Neprováděj
roční zápočet proti nočním odběrům ani druhý odpočet celé výroby od primární energie.

Přezkum `verification_scope.photovoltaic_accounting_acceptance` se počítá
znovu pro aktuální rovinu a klima8760, výrobu, hranice, profilové ostatní
spotřeby, skutečné výsledky a nulové převzetí FVE do obou potřebných referencí.
Náhled operátoru není přijetím výsledků a potvrzovací pole klienta jej
nenahradí. Zvlášť ověř upstream soustavy a konečný `case_readiness`; tento
komponent nepřijímá jejich metody ani celý PENB. Při vendor porovnání odděl
shodu celkového hodinového pokrytí od rozdělení mezi jednotlivé účely:
cyklické a poměrné rozdělení nemusí vrátit stejné účelové ukazatele.

### Doložený benefit skutečného přetoku FVE do sítě

Pro jedno hodnocení bez akumulace načti
`get_penb_schema.photovoltaic_grid_export`. Ve skupině `renewables` použij
`pv.grid_export_evidence` s doloženým místem výroby, vlastnictvím výroby
a skutečným připojením přebytků do veřejné sítě; současně dolož
`pv.normative_production`. Tato volba se vylučuje s účetním vzdáním se
stejného benefitu v `pv.accounting_evidence` i se starým výzkumným
`export_credit`; další údaje nehádej podle cílové třídy.

Metoda započte po hodinách pouze zbývající skutečný přetok po vlastní
spotřebě PENB i modelované ostatní spotřebě. Uplatní faktor −2,1 podle
aktuální přílohy3 vyhlášky264/2020 Sb.; nevrací historický dvojnásobný
limit, roční netting ani vymyšlené oříznutí záporné primární energie na nulu.
Vnitřní nehodnocený odběr má samostatný tok a jeho volitelný benefit se
v této vymezené cestě neuplatňuje. Celková dodaná energie služeb se nemění.

Server ověří původní fyzickou cestu FVE a nový zápočet samostatně;
`verification_scope.photovoltaic_accounting_acceptance` vyžaduje čerstvé
výsledky skutečnosti i nulovou FVE/přetokový benefit potřebných referencí.
Roční čisté účelové ukazatele používají přílohuE E13/E14 ISO52000,
nikoli libovolný hodinový poměr. Hrubá kniha a původní faktory zůstávají
uchované; čistý rozpad po nositelích je označená poměrná prezentace.
Nulový hrubý vážený základ s nenulovým přetokem nemá vymyšlené dělení:
souhrnný výsledek je dostupný, ale přijetí úplných účelových výstupů zůstane
zablokované s konkrétním důvodem. Samostatnou aritmetiku lze provést
`calculate_penb_pv_grid_export`; není tím přijat původ podkladů celé budovy.

### Fyzikální test baterie a přebytkového ohřevu

`calculate_penb_pv_storage_physics` používá striktní schéma
`get_penb_schema.photovoltaic_storage_physics`. Dodává se čistá AC výroba,
hodinové odběry PENB/ostatních spotřebičů, užitečná potřeba TV, doložené
vnitřní energetické kapacity, směry účinností, výkonové limity, ztráty
a výslovné řízení. Kapacita vnitřní zásoby není kapacitou dostupného AC
výstupu; převod přes účinnost vybíjení proveď právě jednou.

Pro opakující se rok se řeší nejnižší periodický stav; samostatná diagnostika
s předepsaným počátečním stavem uchovává jeho původ i změnu zásoby.
Vlastní počáteční energie se nevydává za výrobu FVE testovaného roku.
Výstupy rozlišují nabíjení, vybíjení, převodní a klidové ztráty, zásoby,
užitečný předehřev a zbývající potřebu TV. Zbývající potřeba není automaticky
přepočtený plyn nebo elektřina hlavního zdroje: musí následovat samostatná
vazba na tento zdroj bez druhého odpočtu ztrát a tepla prostředí.

Jde o ověřený fyzikální operátor, ne o normou předepsanou SOC rovnici.
Jeho samostatný PASS nepřiděluje ztráty službám PENB; bateriová kniha
níže k tomu používá zvlášť doloženou metodu společného subsystému.
Pro tepelný zásobník použij samostatnou aktuální normovou komponentu níže;
fyzikální SOC operátor její rovnice ani návaznost na hlavní zdroj TV nenahrazuje.

### Homogenní předehřívací zásobník podle ČSN EN15316-5:2026

Pro samostatné ověření jedné elektricky ohřívané homogenní nádrže TV načti
`get_penb_schema.thermal_storage` a použij `calculate_penb_thermal_storage`.
Jde o vybranou MethodB z EN15316-5:2025, převzaté do aktuální ČSN v březnu2026;
nezahrnuje vrstvení, solární termický okruh, vytápění, cirkulaci, výměník ani
souběžný záložní ohřívač během odběru. Volbu homogenního modelu dolož.

Dodej zdrojově označený objem v litrech, hustotu v kg/m³, explicitní
`specific_heat_wh_kg_k=1.16`, ztrátový činitel v W/K a skutečné přípojky.
Hustota1000 není číselným výchozím údajem tabulky10; zapiš její vlastní podklad.
Ztrátu dolož parametrem výrobce nebo pohotovostní spotřebou a zkušebními
teplotami, nevymýšlej ji z objemu zásobníku. Odděl souhrnný faktor přípojek
od podrobného dodatečného H, aby nevstupovaly dvakrát. Řady požadovaného
užitečného odběru, skutečně dostupného tepla ohřívače a okolní teploty musí
mít totožný krok nejvýše1hodinu. Celý objem vody za jeden krok nebo nestabilní
explicitní ztráta vyžadují kratší vstupní krok, nikoli ořezání toku.

Komponenta nejprve počítá dílčí teplo odběru podle skutečné teploty,
potom ohřev a nakonec podepsanou ztrátu. Záporná ztráta je tepelný zisk
z okolí, nikoli výroba FVE. Výstup při teplotě pod požadovanou hodnotou
ponechává deficit následnému zdroji; nad požadovanou teplotou nepřidává
nadbytečný odběr. Využitelné teplo do místnosti zůstává zvláštním portem,
ne automatickou slevou vytápění. Převod W/K na kW/K v rovnici65 je výslovná
rozměrová normalizace, ne tvrzení o oficiální opravě vydavatele.

Počáteční teplotu diagnostiky nebo periodickou teplotní hranici vyber
výslovně a dolož; samotná norma neurčuje zde použitý periodický solver.
Výchozí MCP odpověď je stručná: součty za dodané období, délka období,
počáteční/konečný stav, bilance, zdroje, hashe vstupů a celého výsledku
a všechna omezení. Neopakuje hodinové řady. `include_hourly=True` vrať jen
technickému klientovi potřebujícímu plný výsledek; HTTP zůstává úplné.
Krátký profil není roční výpočet a hash není přijetí metody ani ověření podkladu.
Tato samostatná komponenta sama nepřepočítává hlavní zdroj TV, neurčuje původ
tepla jako FVE a nevydává PENB; aktuální napojení projektu vždy ověř v živém API.

### Předřazený zásobník v hlavním ročním průchodu

Při normovém přebytkovém předehřevu načti
`get_penb_schema.photovoltaic_thermal_preheater` a stejný klíč pracovního
schématu. Vlastníkem vstupu je `pv.thermal_preheater`; výsledek leží v
`cases.actual.systems.photovoltaic_thermal_store`. Zdrojové skutečnosti
nejsou schválení metody a souhrn v protokolu není její přejímka.

Vybraná hlavní větev vyžaduje jeden homogenní zásobník přímo uvnitř
pojmenované tepelné zóny, přímou odporovou patronu s doloženým převodem
elektřiny na teplo1 a úplný přenos ztráty do vlastní zóny `fr=1`.
Nejde o české výchozí hodnoty; umístění a hranice musí být doložené.
Teplota okolí pochází z aktuálního tepelného výsledku téže zóny a vazba
se kontroluje při souběžném přepočtu. Podepsaný přenos z místnosti do vody
není výroba FVE; nepodporovaný záporný výsledný zisk zóny se odmítne,
nikoli ořízne. Aktuální kritéria konvergence a přejímky čti v API.

Potřeba TV se předehřevem sníží pouze o jeho skutečný tepelný výstup,
následný zdroj se přepočítá. V tomto vymezení je následným zdrojem samostatný
souhrnný plynový kotel, trvalé souhrnné potrubní ztráty a nulová původní
vratná ztráta TV. Výslovné rozvody, zdroje sdílené s vytápěním, vyhrazené
zdrojové sestavy TV, elektrický dohřev nebo jiný nositel vyžadují vlastní
navazující metodu a nejsou nahrazené tímto souhrnem.

Skutečné litry vody a časování odběru se zachovají. Pomocné reziduální
virtuální litry pouze kódují zbývající teplo pro kontrolu následného zdroje;
nesmějí měnit skutečné profily ani mazat cirkulaci či potrubní ztráty.
Skutečný AC vstup patrony se účtuje právě jednou po ostatních elektrických
službách, ostatní spotřebě a případné samostatně přijaté baterii.
Vyžaduje se normová výroba FVE a její účetní podklady; současný benefit
přetoku, staré akumulační přepínače a dvojí patrona jsou nepřípustné.
Reference má vlastní původní nezávislý přepočet bez této skutečné FVE.

Protokol odděleně ukazuje AC vstup, teplo patrony, užitečný předehřev,
zbývající potřebu, podepsaný přenos s místností a skutečné versus virtuální
odběry. Výkon patrony, objem a horní teplota nestačí k určení Hsto;
pro skutečnou budovu vyžádej výrobní údaj nebo doložené měření ztrát.
Autorská testovací hodnota například1W/K není doloženým parametrem výrobku.
Samostatná přejímka této větve nenahrazuje následný zdroj, referenci,
ostatní soustavy ani úplné podmínky vyhotovení PENB.

### Baterie jako zdrojově doložený společný subsystém

Použij při baterii nabíjené výhradně místní FVE, bez předehřevu TV,
exportního benefitu a využití ztrát jako tepla vytápěné místnosti.
Načti `get_penb_schema.photovoltaic_battery_subsystem` nebo stejný klíč
v `get_penb_working_schema`; aktuální kontrakt určuje striktní `spec`,
`request`, vlastnictví a cestu čerstvého přijetí výsledků. Samostatný
výpočet poskytuje `calculate_penb_pv_battery_subsystem`, případně
`POST /api/penb/accounting/photovoltaic-battery`; nemění projekt ani
nevydává úplný PENB.

MCP nástroj standardně vrací kompaktní roční/měsíční knihy, váhy,
nabíjení/výstup/ztráty, roční nehodnocené vstupy, zdroje a bezpečnostní
příznaky. `full_result_sha256` identifikuje celý nezměněný výsledek,
nikoli potvrzený původ podkladů nebo uložené přijetí; serializace je
UTF-8 JSON se seřazenými klíči, bez ASCII escapování a bez mezer.
Úplné hodinové řady vyžádej `include_hourly=true` jen pro technického
klienta; API vrací úplný výsledek vždy. Nevypisuj opakované8760hodinové
vstupy do kontextu agenta, pokud jsou pro další krok dostačující souhrny.

1. Ve skupině `renewables` vyplň `pv.battery_subsystem` podle `spec`.
   Dolož jmenovitou a využitelnou vnitřní energetickou kapacitu, směry
   AC účinností, výkonové limity, klidové ztráty, řízení a zdroj pravidla
   alokace. Neomezený výkon je výslovná doložená volba, nikoli vynechaný
   údaj. Externí pomocná energie musí už být v odpovídajícím odběru.
   Předej také `pv.normative_production` a `pv.accounting_evidence`
   s výslovným neuplatněním exportního benefitu. Staré `battery_kwh`,
   `immersion_kw` a `export_credit` ponech nulové/vypnuté a
   `grid_export_evidence` prázdné; kombinované cesty tato větev nepřijímá.
2. Použij stejný úplný rok8760 pro čistou AC výrobu, skutečné účely
   elektřiny PENB a ostatní odběry. Řeší se nejnižší periodický stav;
   diagnostika s předepsanou počáteční energií není hlavní účetní metodou.
   Nulová kapacita znamená vynechat `battery_subsystem` a zachovat původní
   cestu bez akumulace.
3. Pravidlo `source_declared_annual_AC_output_proportional_shared_input`
   přiděluje společné ztráty podle ročních výstupů baterie `D_i`, včetně
   samostatného nehodnoceného odběru: `w_i=D_i/sum(D_i)`. Přímá FVE není
   výstupem baterie a do vah nevstupuje. Roční nabíjení `C`, výstup `D`
   a skutečné ztráty `L` splňují `C-D=L`; vstup služby je
   `D_i+L*w_i=C*w_i`. Hodinová ztráta se rozděluje `L_h*w_i` podle
   předem doložené roční společné alokační konvence. Jde o inženýrskou
   adaptaci principů subsystémových portů ISO52000 §7.3.3/tabulky6
   a společných vstupů přílohyE, nikoli doslovnou normovou SOC rovnici.
4. Odděl fyzické nabíjení, vybíjení, stav a výrobu od alokované knihy.
   Alokovaný solární vstup služby zahrnuje přímou FVE, výstup baterie
   a její podíl ztrát; může tedy nastat bez výroby FVE v téže hodině.
   Nevydávej jej za hodinovou výrobu či nabíjení a nevracej jej do výpočtu
   výroby ani starého minima hodinové vlastní spotřeby. Nehodnocený podíl
   ztrát nepatří do ukazatelů PENB. Ostatní nositele ani teplo prostředí
   baterií neodečítej; jejich původní knihy se zachovají.
5. Sleduj `verification_scope.photovoltaic_accounting_acceptance` a
   `cases.actual.systems.photovoltaic_battery_subsystem`. Samotný podklad,
   náhled či komponentní PASS není přijetím aktuálního výsledku budovy.
   Server zvlášť ověřuje původní terminální spotřeby H/TV/VZT, zdrojovou
   výrobu, novou alokovanou knihu i nulovou FVE/baterii referencí.
   Kniha obsahující ztráty není náhradou důkazu potřeby tepla nebo příkonu
   čerpadla. Při nulovém výstupu a kladném vstupu či ztrátách je nutná
   externě doložená náhradní alokace, která zatím implementována není;
   nevymýšlej stejné podíly ani dělení nulou.

Tato větev nepřijímá tepelný předřazený zásobník ani přetokový benefit.
Jejich nepoužití není další mezerou bateriové metody. Celý PENB musí
samostatně splnit ostatní metody a dokumentové podmínky aktuálního stavu.

### Okna, sluneční zisky a jednoduché pevné stínění

Použij při skutečně použitých solárních portech. Aktuální přijatá větev je
jedna vytápěná zóna, bez aktivního chlazení, s doloženými konstantními
optickými vlastnostmi a jednoznačnou světovou orientací. Načti
`get_penb_working_schema.solar_verification`, jeho `evidence_schema` a
vlastnictví polí v `get_penb_workflow_schema`; samotná registrace podkladu
není důkazem přenosu do tepelného vstupu.

1. Ve skupině `openings` předej přiřazenou konstrukci celého okna s `Uw`
   zvlášť od optiky `glazing_optics`: solární faktor samotného skla,
   `glazing_fraction`, význam `glass_g_basis` a zdroje. U kolmého dopadu
   předej výslovné `incidence_correction_factor` a jeho zdroj; již korigované
   g nedostane druhou korekci. Součin sklo × podíl skla × Fw se použije jen
   jednou, rám se nesmí znovu odečíst. Ug samo neurčuje Uw celého okna.
2. Ve skupině `shading` patří `solar_evidence`, `fixed_shading_factor` a
   `reference_blind_control`. Pro tuto větev použij
   `solar_evidence.method=cz264_annex5_c5_simplified`, zdrojový
   `fixed_shading_factor.value` se shodným hlavním skalárem a zdrojové
   `opaque_absorptance_by_construction` pro použité neprůsvitné konstrukce.
   Každá hodnota má `source_basis`. Souhrnné pevné Fsh≤0,75 podle přílohy5
   C.5 nepřenáší podíl rámu a nesmí se násobit druhým `element_shading`
   pro stejné překážky. Podrobná geometrie překážek není touto přejímkou přijata.
   Paušál C.5 a koeficient doslovné rovnice69 nejsou automaticky stejný
   parametr: větev `cz264_annex5_c5_simplified` výslovně představuje
   souhrnný faktor pro celé ozáření. C.5(a) je samostatná zjednodušená
   alternativa k podrobnému výpočtu C.5(b), proto její přijetí nevyžaduje
   tvrzení, že její koeficient je totožný s výstupem F.1 nebo přímým
   koeficientem rovnice69. Přijatelná je pouze při úspěchu všech aktuálních
   kontrol zdrojů, optiky, hodinových portů a výsledků použitého rozsahu.
   Samostatná `iso52016_eq69_constant_direct_obstacle` představuje doslovný
   operátor `I_dif_včetně_cirkumsolárního + f × I_přímé_bez_cirkumsolárního`;
   koeficient se v ní nevkládá do g. Stejná hodnota0,75 nedokládá totožné
   operandy těchto dvou definic. Pro kontrolu návaznosti přílohy F a rovnice69
   vyžaduj zvláštní zdrojový přezkum; samotný komponentní PASS ani popis
   výrobce není nezávislým potvrzením této návaznosti nebo obecného PENB.
   Výstup F.1 je vážený poměr celkových toků; vstupní přímá složka této
   metody zahrnuje cirkumsolární záření. Nepřenášej výsledek jako přímý
   koeficient rovnice69, jejíž definice odděluje čistý přímý paprsek.
   Pomocné typované rozhraní `ObstacleCoefficient` / `IrradiancePort`
   rozlišuje definici koeficientu i stav před/po pevných překážkách a
   odmítá druhou aplikaci. Jeho aritmetika nepřijímá podrobnou geometrii.
3. Referenční `reference_glazing_optics` patří samostatně do `openings`.
   Současná přijatá konvence je právní g_R=0,5 jako kolmý dopad
   (`solar_factor_basis=normal_incidence`), vlastní zdroj a Fw=0,9 podle
   E.3/B.22 ČSN EN ISO52016-1. Nepřebírej Fw skutečného výrobku a nepřijímej
   libovolnou referenční korekci jen podle neprázdného zdrojového popisu.
   Zachovej skutečný podíl skla a pevné okolní překážky. Použij
   `reference_blind_control=iso52016_manual`; ruční clona zavře při I>300
   a otevře při I<200 W/m², na rovnosti drží stav. První vymezená přejímka
   používá ozáření na prvku po pevných překážkách, před aktivní clonou
   (G.2.2.1/B.24); k oběma korekcím patří samostatná hodinová kontrola.
   Přejímka
   zahrnuje přesné hlavní světové směry a vodorovná okna, nikoli odhad hranice
   sektoru mezi nimi. Clona není druhý rám ani druhý pevný Fsh.
4. Ve skupině `climate` předej výslovný `solar_perez` se zdrojem albeda,
   úplnými 8760 hodinami, DNI a difuzním vodorovným zářením; použij
   `solar_transposition=perez_mpo_midpoint_research` a ε-koeficient1,014.
   Pro tuto větev předepsaného MPO souboru čti jeho vlastní hlavičku
   49,74° / 15,34° / UTC+1; nenahrazuj ji polohou domu. BR je vodorovné,
   DNI normálové záření: jejich projekce musí souhlasit i při nízkém slunci,
   bez skrytého ořezu či změny energetické dávky. V kubickém členu ε je
   výška Slunce převedená na radiány, nikoli zenitový úhel.
5. Proveď příjem podkladů a náhled bez interního `configuration` override.
   Zkontroluj `verification_scope.solar_acceptance`: fáze
   `inputs_and_operator_only` není kontrola výsledku. Po skutečném workeru
   požaduj fázi `results`, `heat_results_checked=true`, samostatné hodnocené
   i použité referenční role, 8760 tepelných vstupů a měsíční/roční součty.
   Pokud proof vrací `legal_operator_choice_fully_verified=false`, zůstává
   samostatný použitý komponent `solar_obstacle_operator_definition`
   neověřený a úplný normově přijatý dokument tím není dokončen; veřejný
   souhlas ani uložený testový PASS tento zdrojový rozpor neodstraňuje.
   U úspěšné výslovné C.5(a) může být tato zdrojová volba ověřená bez
   přijetí alternativní detailní F.1. Vždy čti `method_route`,
   `detailed_interface_required`, `source_choice_review` a fázi; náhled
   s přijatou volbou metody stále není zkontrolovaný roční výsledek.
   Vnější absorpce neprůsvitných ploch se nesmí zaměnit za teplo prošlé okny
   přímo do místnosti. Veřejný approval příznak metodu nepřijímá.
6. Rozsah osvětlení D=0 zůstává samostatný; přítomnost okna nedokládá
   skutečné využití denního světla a skutečnou budovu s D>0 kvůli přejímce
   nepřepisuj. Kladná absorpce neprůsvitných dveří, rozptylující/úhlové
   modely mimo doloženou větev, neurčitá orientace a podrobné překážky mají
   vlastní omezení. Nepoužitá optika nemá blokovat skutečně doložený případ
   pouze s neprůsvitnými plochami; deklarovaná absence však nesmí zakrýt
   kladný fyzický solární port.

Vyhodnoť celý `case_readiness` a skutečný PDF/replay, ne pouze solární PASS.
Syntetický případ a jeho dokončený HTTP/MCP průchod nedokládají totožnost
vstupů nebo číselnou shodu s DEKSOFTem či Energií: vyžadují vlastní čerstvý
nativní přepočet a [přejímku původních exportů](../penb-parity.md).
Selhání zdrojového či dokumentového gate uchovej; oprava ve stejné fyzice
má vlastní novou revizi a výstup, nikoli přepsaný starý úspěch.

### Co skutečně ověřuje šest hodinových zkoušek

U aktuální ČSN EN ISO 52016-1 odděl požadovaný výpočet a vykázání šesti
případů podle §7.2 od volitelného porovnání s vytištěnými tabulkami.
Požadovaný protokol obsahuje dvanáct měsíčních a roční výsledky a celé
průběhy 4. ledna a 27. července. Ověř i samostatné sestavení rovnic a všech
8760 hodin; správná délka výstupu sama správnost výpočtu nedokládá.

Vytištěnou přesnost neprohlašuj za normovou číselnou toleranci, pokud ji
zdroj nestanoví. Původní rozdíly a známé rozpory zdroje zachovej, popiš
jejich rozsah a nepřepisuj cíle nebo vstupy podle požadovaného výsledku.
Optickou expozici podlahy dolož zvlášť od její pohltivosti a tepelné hranice;
samotné nastavení pohltivosti na nulu není dokladem zakrytí. Shoda dvou
řešičů nad stejnými vstupy neověřuje přepis těchto vstupů ze zdroje.
Tyto zkoušky nezahrnují zeminu ani mezizónové kontakty a nelze jimi přijmout
neověřený model suterénu.

## Doložená plocha a sezonní vytápění

Použij při kontrole kapacity reference nebo při výběru sezonního plynového
vytápění; nejdřív načti aktuální pracovní schéma a vlastnictví polí workflow.

- Užitečná vnitřní plocha pro kapacitu není energeticky vztažná plocha.
  Přes `record_source_data` eviduj skutečně použitý polygon i otvory podlahy
  jako `useful_internal_floor_polygon` a `useful_internal_floor_holes`,
  včetně prázdného seznamu otvorů, přesných cest `/rooms/i/polygon` a
  `/rooms/i/holes` nebo odpovídajících `/thermal_zones/i/...`, ID zóny,
  metrických hodnot a konkrétního zdroje/strany/přezkumu podle schématu.
  Registrace souboru, origin místnosti ani stejná číselná plocha nestačí.
  Po změně geometrie, evidence nebo revize znovu kompiluj; starý archiv
  reprodukuje původní snapshot bez nové autentizace podkladů.
- `heating.seasonal_gas_heating` je volitelný doklad pro úzkou sezonní větev
  kondenzačního modulovaného plynového kotle pouze pro vytápění do 35 kW;
  jeho absence neblokuje jinak úplné pracovní zadání ani nepotvrzuje metodu.
  Větev vyžaduje doloženou použitelnost parametrů výroby, rozvodů a sdílení
  i provozní střední příkon pomocných zařízení a samostatnou dobu chodu.
  Jmenovitý příkon čerpadla nepřeváděj na střední příkon samotným činitelem
  regulace; při podrobných okruzích nebo sdílení H/TV použij jinou větev.
- `reference_heating_evidence` patří do `heating.value.calculation`;
  klasifikace a požadavek mají vlastní doklady, provozní časy a účel.
  Referenční činitel čerpadla se použije právě jednou na doložený provozní
  základ stejné soustavy; skutečné účinnosti ani přijetí se nedědí.
- Čti odděleně mapování uzlů, referenční agregaci C_R, doložení plochy
  a přijetí konkrétní soustavy. Dílčí `verified_component_for_declared_scope`
  nepotvrzuje celou tepelnou bilanci, ostatní soustavy ani celý PENB.
  Při výměně zdroje se původní doklady plynové větve nepřenášejí.

## Přenos hodinových vstupů a referenční větrání

Použij při obecném příjmu celoročních řad nebo při porovnání referenčního
větrání. Nejdříve načti aktuální `get_penb_workflow_schema`; jeho
`fields_by_group` určuje skupinu každého výpočtového pole, nikoli seznam
povinných údajů. `air_properties` patří do geometrie, referenční přívodní
profily a výměníky do větrání a `include_gain_attribution` do alternativ.
Volitelné metody nevynucuj, pokud se nepoužívají. Výjimku kontrolního mostu
nepřenášej přes běžný příjem.

Platné řady 8760 hodnot ulož v původní přesnosti přes `value.calculation`
se zdrojem téže skupiny; nezkracuj je kvůli starému textovému limitu ani je
nenahrazuj ročním průměrem. Rozšířený přenos validuje typ, délku a vlastnictví
polí, má pevný limit velikosti a ponechává zvláštní limit pro metadata.
Přesné limity čti ze schématu. Po uložení ověř zpětně obsah a pracovní
náhled; samotné přijetí JSON nedokládá časovou či fyzikální použitelnost řady.

`reference_ventilation_convention` je výslovná volba samostatné roční
H reference s aktuálním součinitelem větrání; bez ní zůstává dosavadní
konvence předchozí teploty zachovaná. Každý použitý referenční účel má vlastní
úplné přiřazení zón, jejich typologie a zdrojů podle aktuálního schématu.
Činitel 0/30 % je právní parametr, nikoli jmenovitá účinnost skutečného
výměníku. Fyzický průtok ani infiltraci nepřepisuj. Nevkládej současně
referenční přívodní profil nebo jiný model rekuperace pro tentýž proud.

Pro mechanickou větev ročního vytápění načti také
`get_penb_working_schema.reference_ventilation`. U každého použitého účelu
a zóny ulož `fan_design.nominal_flow_m3_h`, `fan_count` a `source_basis`
do `reference_ventilation_convention.references`; vlastník je skupina
`ventilation.value.calculation`. Jmenovitý průtok dolož ze štítku, výběru
zařízení nebo projektového návrhu, nikoli z maxima hodinového profilu.
Údaje zařízení v části G tento operand samy nedoplňují; jejich rozpor
s fyzickým návrhem vyřeš. Oba referenční účely zachovávají stejné fyzické
ventilátory, typologii a úplnou časovou osu, ale vlastní zdrojovou vazbu.

Po výpočtu zkontroluj
`verification_scope.reference_ventilation_acceptance`: stav, účely,
`fan_results_checked`, samostatný zákonný ηH a jmenovitý i maximální profilový
průtok. Přejímka ročních výsledků vyžaduje skutečně ověřených 8760 hodin,
elektřinu ventilátorů a uzavření energonositelů; vstupní náhled má pouze
fázi `inputs_and_operator_only`. Chybějící zdroj nenech nahrazovat zeleným
příznakem či starým výsledkem. Bez výslovného výběru se zachová starší
konvence a její omezení. Dílčí přejímka reference nepřijímá skutečnou VZT,
tepelnou větev, přirozené větrání, chlazení ani celý PENB.

Při srovnání odděl aktuální součinitel od zaznamenané rekurence DEKSOFTu;
volbu neladíš podle požadované spotřeby. Tato H větev sama nedokládá
přípustnost rozšíření na chlazení či přirozené větrání ani úplnou českou
referenci. Čti konkrétní audit použitelnosti a stav ověření; dílčí kontrola
rovnic neopravňuje vydat ověřený PENB.

## Implementovaná sezonní větev TČ

Načti `get_penb_working_schema.seasonal_heat_pump` a
`get_penb_schema.heat_pump_seasonal_component`. Nástroj
`calculate_penb_heat_pump_seasonal` ověřuje samostatnou bilanci; celý projekt
používá stejnou komponentu přes `seasonal_heat_pump` na zdroji.

1. Dolož zvlášť provozní faktor vytápění a TV, nebo jmenovité COP s přesným
   zkušebním bodem a samostatným sezonním činitelem příslušné služby; katalogové
   SCOP není automaticky český provozní faktor. Příklad SEI 4,6×0,83 a
   4,6×0,685 je validační příklad, nikoli přednastavení neznámé budovy.
2. U `Generator` nastav původní `performance=1`; profil jej nahrazuje.
   U `HeatingSource` musí být `performance=null` a
   `performance_basis=seasonal_operating_factor`. U společného zdroje H/TV
   nastav oba původní faktory na1 a zadej profil pro všechny dostupné služby.
   Zachovej skutečný dostupný výkon a jeden společný časový rozpočet zařízení.
3. Komponenta počítá elektřinu jako přidělené teplo na výstupu zdroje dělené
   provozním faktorem a teplo okolí jako jejich rozdíl. Ztráty rozvodů/emise
   patří před tento převod. Vnitřní pomocná elektřina a regulace zahrnuté ve
   faktoru jsou neaditivní; jen výslovná vnější zařízení se přičtou jednou.
4. Přečti `seasonal_heat_pump_audit` nebo audit jednotlivých zdrojů;
   klasifikační a požadavková reference nepřebírají skutečné faktory TČ.
   Úspěch této komponenty nedokládá celou tepelnou potřebu, pokrytí výkonem
   ani shodu celého PENB s výrobcem. Porovnávej odpovídající mezivýsledky.

Pro přijetí této vymezené projektové metody načti také
`get_penb_schema.seasonal_heat_pump_verification`: vstupní
`seasonal_heat_pump_evidence` patří do `heating.value.calculation`.
Dolož přidělení každé služby jedinému sezonnímu zdroji, agregované ztráty
a časový základ vnějších čerpadel; skutečná a obě referenční zadání se
posuzují samostatně. `verification_scope.seasonal_heat_pump_acceptance`
znovu kontroluje skutečné hodinové, měsíční a roční výsledky. Doklad vstupů
není přijatý výsledek, převzatý souhlas plynové větve ani důkaz výkonového
návrhu či podrobné dynamiky TČ.

### Hodinové denní světlo z doloženého výpočtu

Použij `zones[zone_id].lighting_hourly.parameters.daylight_method=declared_factors`
a aktuální typ `SuppliedDaylightFactors` ve schématu; nejde o dosazení
procentního činitele denní osvětlenosti D za FDS. Doložený výpočet podle
ČSN EN15193-1+A1 F.9 (radiosita / sledování paprsku) nebo ISO10916 dodává
oddělené řady `daylight_factors` a `reference_daylight_factors` po8760 hodinách.
Uveď skutečný referenční bod řízení umělého osvětlení na pracovní rovině,
oblast jednoho řízení, fasádu, clony, klima a původ řady. Tato cesta takový
geometrický výpočet věrně použije; sama jej z fotografií ani půdorysu nevyrobí.

Každá hodina má samostatný denní a noční provozní podíl
`daylight_time_fraction` a `night_time_fraction`, jejich součet nejvýše1;
zbytek znamená vypnutí. Časy musí být před účinkem FD/FO/FC, s doloženým
`operating_time_source_basis` a
`time_basis=EN15193-Eq10-operating-times-before-FD-FO-FC`.
Koeficient energie podle rovnice10 je `tD*(1-FDS*FDC)+tN`, nikoli
`1-tD*FDS*FDC`; venkovní světlo samo neurčuje dobu svícení. Nenásob
podruhé provozní profil ani reakci světelného řízení. Časy provozu a fyzické
řízení se dědí do reference, FDS může mít samostatný doložený referenční výpočet.
Samostatné průměrování FDS a FDC více oblastí nenahrazuje jejich prostorovou
integraci. Historická aproximace deficitu vnitřních lx s kladným D zůstává
výzkumnou větví a nesmí se tímto přejmenovat na přílohu F.

### Sjednocení hodinových srovnávacích případů

Před vyhodnocením odchylky zkontroluj skutečně uložené nativní vstupy,
nikoli jen zamýšlené zadání. Porovnej profil teplot včetně útlumu, všechny
vnitřní zisky, tepelnou kapacitu, ΔU tepelných vazeb, hodinové fyzické průtoky
a zdroj venkovní osvětlenosti. Pro české klima s přímou řadou MPO nepovažuj
Perezův odhad osvětlenosti za stejný vstup. Základní příkon osvětlení,
instalovaný příkon a referenční příkon rozlišuj a ověř hodinovou rovnici.

Energie může sezonní faktory uložit na dvě desetinná místa; uchovej původní
i skutečně uloženou hodnotu a případnou variantu výslovně označ. Rozdíl
normalizace odběrového profilu TV na 99 nebo 100 % vyčísli samostatně.
Referenční kapacita 165 kJ/(m²K) zahrnuje vzduch, nábytek a agregovanou hmotu
uvnitř zóny; mezizónová příčka je samostatná fyzická hranice započtená jednou.
Tato hodnota není cílem součtu kapacit obálky. Referenční účinnost větrání není skutečné
zařízení ani snížení fyzického průtoku. Zkontroluj její samostatný právní
požadavek a podporovaný režim výpočtu v aktuálním schématu. Změnu výstupu
přisuzuj opravě jádra až po vyloučení těchto rozdílů v zadání a konvencích.

Při převodu mezi programy kontroluj zvlášť následující významy:

- Jeden sdílený generický kotel může mít v nativním programu jedinou
  účinnost pro vytápění i TV. Nepovažuj dvě různá zadání účinnosti za
  společný případ; zvol doloženou společnou variantu nebo rozdíl výslovně
  vykaž. Nevytvářej druhý fiktivní zdroj pro přiblížení spotřeby.
- Skutečné a referenční ztráty zásobníku jsou samostatná pole; po uložení
  zpětně ověř obě hodnoty i jednotky. Nestačí úspěšně vyplnit pole podle
  jeho pořadí nebo ověřit jen skutečnou budovu.
- U osvětlení odvoď index místnosti z doložené geometrie a výšky mezi
  svítidly a srovnávací rovinou podle A.60 ČSN 73 0331-1; zděděný index
  není podklad. Zachovej přesný tabulkový či interpolovaný měrný příkon,
  jeho zdrojové buňky a zvolený způsob interpolace. Zaokrouhlený tisk
  vypočteného parametru nenahrazuje skutečný operand.
- Rozliš příkon svítidel, požadovanou osvětlenost, činitel údržby, obsazenost
  a hodinovou regulaci podle denního světla. Údaj činitele denní osvětlenosti
  lze přijmout jako doložený vstup, ale jeho shoda v umělém testu nepotvrzuje
  soulad s geometrií skutečné budovy.
- Provozní dostupnost čerpadla 100 % vždy vztáhni ke konkrétnímu časovému
  základu: celý rok, hodiny odběru TV nebo doba chodu vytápění nejsou totéž.
  Již regulovaný střední příkon nenásob znovu činitelem regulace.

Každou opravenou srovnávací variantu znovu zmraz před výpočtem a uchovej
odmítnutý původní běh s konkrétní příčinou. Výrobní chybu poslední hodiny,
exportní alias nebo zaokrouhlení vykaž samostatně; původní nativní řady
neopravuj a nepoužívej jako vstup vlastní predikce.

### Statická kontrola zeminy a přesnost nativních vstupů

Použij při porovnávání podlahy se zeminou mezi programy. Před přepočtem ulož
zadané vrstvy/Rf i skutečně uložené U a zpětně zobrazený Rf; ručně zadané U
a U odvozené ze skladby mohou mít stejný tisk, ale jiný výpočtový odpor.
Nativní formulář může vstup zaokrouhlit. Původní operand, normalizovaný operand
a odvozené projekce uchovej odděleně; výsledné H nikdy nepoužij k doladění Rf.

Rozliš film deklarace U podlahy, film ekvivalentní tloušťky zeminy a hodinový
film řešiče. Nejprve porovnej samotné B, d, Ug a H nad stejnými fyzickými
operandy, samostatně případný most a okrajovou izolaci. Tiskovou přesnost
stanov před výsledkem; zachovej i hodnotu, která mimo tento interval vyjde.
Shoda statického H ani zaokrouhleného Rv neověřuje měsíční virtuální teploty,
kapacitu zeminy, uzlové rozdělení, inicializaci nebo roční potřebu energie.
Rozpor účinného a fyzického odporu v rozhraní ISO52016/ISO13370 uzavírej
primárním výkladem a nezávislou dynamickou zkouškou, nikoli shodou jedné buňky.

### Doložené rozdělení zisků osvětlení

V `ZoneUse` lze zadat `lighting_convective_fraction` spolu s
`lighting_gain_fraction_basis`; odlišná hodnota od dosavadní konvence 0,4
vyžaduje vlastní podklad. Jde o konvektivní podíl již vypočteného tepla ze
svítidel, nikoli o podíl elektřiny přeměněné na teplo. Například zobrazený
sálavý podíl 50 % znamená konvektivní podíl 0,5, sám ale neurčuje normový
výchozí parametr pro další budovu.

Reference používá samostatné `reference_lighting_convective_fraction` a
`reference_lighting_gain_fraction_basis`. Bez těchto údajů zachová dosavadní
konvenci 0,4, nepřebírá skutečnou budovu a při explicitním vstupu přepočítá
směs z vlastního referenčního osvětlení. Ostatní vnitřní zisky i následně
navrácené teplo soustav zachovají dosavadní podíl 0,4. Kontroluj
`internal_gain_fraction_audit`, `reference_internal_gain_fraction_audit`
a `internal_gain_recovery_audit`; změna rozdělení nesmí změnit množství
elektřiny ani celkového dodaného tepla. Shoda této aritmetiky nenahrazuje
ověření přípustnosti zvolené české normové konvence.

### Doložená výška budovy a tepelné vlastnosti vzduchu

V `Assessment.air_properties` lze zadat
`method=ISO52016-1:2017-table20-altitude`, `altitude_m` a vlastní
`source_basis`. Výška patří konkrétnímu pozemku budovy; údaj nejbližší
meteorologické stanice ji nenahrazuje. Tabulka 20, poznámka b ČSN EN ISO
52016-1 stanoví hustotu při 20 °C jako
`rho=1.204*(1-0.00651*h/288)^4.255` a měrnou tepelnou kapacitu 1006 J/(kgK).
Převod na Wh/(m³K) je `rho*1006/3600`, bez zaokrouhlení na koeficient výrobce.

Při `air_properties=null` zůstává dosavadní koeficient přesně zachovaný,
ale výška je neznámá; nejde o doložení polohy v nule metrů. Explicitní
koeficient používá skutečná budova, obě reference a automatická vzduchová
propojení. Zadané objemové průtoky se již podruhé nepřepočítávají. Přečti
`air_properties_audit` v náhledu i výsledku. Rozsah −500 až 9000 m je
implementační omezení, nikoli normová mez.

Kombinace s dosud samostatným tlakovým modelem `pressure_infiltration`
není v této nové větvi ověřená a je odmítnutá; jeho odlišný postup EN 16798
se tiše nepřepisuje. U výslovné `directed_airflow` musí vlastní deklarovaný
koeficient odpovídat vypočtené hodnotě, jinak se zadání odmítne. Toto
ověření jedné rovnice nepřijímá celý český PENB ani shodu s výrobcem.

### Doložená hodinová teplota přiváděného vzduchu

Použij pouze tehdy, když podklady obsahují samostatně vypočtenou nebo předepsanou
řadu skutečné přívodní teploty pasivního rovnotlakého větrání; samotná účinnost
rekuperace tuto řadu nenahrazuje. Načti aktuální definici
`PrescribedPassiveSupplyProfile` z `get_penb_working_schema.configuration`.
Skutečná zóna používá `ZoneUse.ventilation_supply_profile`; reference mají
vlastní `Assessment.reference_ventilation_supply_profiles` podle účelu
`classification` nebo `requirement` a ID zóny. Vypočtenou skutečnou řadu do
reference automaticky nekopíruj. Referenční parametr vytápění 0/30 % sám
neurčuje hodinovou teplotu, účinnost při chlazení, bypass ani protimrazovou ochranu.

Každá řada potřebuje vlastní původ a doloženou použitelnost, správný účel,
úplných 8760 teplot a fyzických průtoků, shodný nepřestupný hodinový kalendář
bez letního času a přesně opakovaných posledních 744 hodin pro rozběh.
`climate_sha256` identifikuje normalizované trojice měsíc, konec hodiny a
venkovní teplota; není to otisk celého EPW ani důkaz správnosti upstream modelu.
Samostatnou infiltraci ponech bez rekuperace. Nástroj zachová fyzický průtok
a Hve a přidá člen `q*Cvol*(Tsup-Tout)` do vzduchové bilance; nejde o vnitřní
zisk ani o druhé násobení skalární účinností rekuperace.

Tato větev je podmíněná vnější hranice, nikoli predikce M5-6 nebo zpětnovazební
výpočet rekuperátoru. Výslovná použitelnost stejné pevné hranice pro opatření
neprokazuje chování skutečné jednotky při změně teplot místností. Příslušný
audit musí tuto podmíněnost uvést. Aktivní ohřívače/chladiče, úprava vlhkosti,
recirkulace, tlaková a směrovaná síť vyžadují jiné ověřené zapojení; neoznačuj
je za podporované přejmenováním vstupu. Elektřinu ventilátorů eviduj jednou
v existující službě větrání a dolož, zda je jejich teplo již v přívodní teplotě.
Pokud zvolený rozsah odmítne přepočet bez zisků nebo citlivostní změny průtoku,
neobcházej odmítnutí opětovným použitím neplatné řady. Bez této výslovné větve
zůstává dřívější výpočet beze změny; její úspěch nepřijímá celý PENB.

### Prediktivní pasivní výměník v doložené oblasti bez námrazy

Použij pouze pro samostatný rovnotlaký deskový výměník bez řízení, s doloženou
účinností při návrhovém průtoku a doloženou suchou oblastí bez kondenzace
a námrazy. Nejdříve načti
`get_penb_working_schema.predictive_passive_heat_recovery` a odpovídající
definice v `configuration`;
nepřeváděj na tuto větev běžnou jednotku s bypassem, předehřevem nebo neznámou
protimrazovou regulací. Výpočet odmítne hodinu mimo deklarovanou oblast;
teploty ani použitelnost neořezávej, aby celoroční běh prošel.

Skutečné parametry patří do `ZoneUse.passive_balanced_heat_recovery`;
`heat_recovery_efficiency` ponech nulové a nepřidávej předepsanou řadu Tsup.
Reference mají vlastní parametry v
`Assessment.reference_passive_balanced_heat_recovery` podle účelu a zóny.
Účinnost konkrétního výměníku, roční referenční parametr 0/30 % a podklad
jejich vzájemného výkladu jsou oddělené vstupy; roční parametr sám neurčuje
jmenovitou účinnost. Požadavek na nové/měněné zařízení podle EN308 při
50 % jmenovitého výkonu také není univerzální hodinový referenční parametr.

Řešič počítá Tsup z aktuální teploty vzduchu téže hodiny, včetně nové reference,
opatření i bez-ziskového přepočtu; dřívější skutečná řada není vstupem nové
varianty. Fyzický přívod a nerekuperovaná infiltrace zůstávají oddělené.
Teplo ventilátorů potřebuje doložené rozdělení do proudů a používá tentýž
příkon jako elektrický ledger větrání, kde se započte pouze jednou.
Zkontroluj `passive_heat_recovery_audit`, energetickou bilanci
a skutečný rozsah všech použitých hodin. Citlivost změny průtoku mimo
doložený návrhový bod tato úzká větev nenahrazuje.

Starší metoda `EPB-EN16798-5-1:2026-passive-plate-no-control-no-frost`
zachovává omezený veřejný demonstrátor. Pro doloženou aktuální normovou
větev zvol `CSN-EN16798-5-1:2020-selected-passive-dry-design-flow`;
nepřeznačuj starý výsledek za nové ověření. Nová větev vyžaduje
`efficiency_test_standard`, `choices_basis` a `zero_other_treatments_basis`.
Účinnost celého rezidenčního zařízení EN13141-7/-8 používá nulové
dodatečné teplotní příspěvky ventilátorů SUP i ETA; elektřina zůstává
započtená samostatně. U EN308 samotného výměníku dolož fyzické umístění
ventilátorů a jejich příspěvky jako podíly celkového příkonu.

Před přejímkou načti `get_penb_working_schema.actual_ventilation_verification`.
Výsledek `verification_scope.actual_ventilation_acceptance` se vždy znovu
počítá pro zdroje a operátor tohoto zadání; výsledková fáze kontroluje
8760 hodin, skutečné přívodní/odvodní teploty, ventilátorovou elektřinu,
měsíční tepelné porty a vratné zisky soustav. Návrhové účinnosti ani
zdrojové volby se neodvozují z požadované roční spotřeby. Příslušné CSV
obsahuje `passive_supply_temperature_c` a
`passive_return_hr_temperature_c`, které skutečný replay porovnává.

Přijatý rozsah této přejímky je jedna vytápěná zóna bez chlazení, dva
stejné ventilátory s doloženým SFP a návrhový průtok nebo vypnutí.
Každý z obou příspěvků tepla ventilátoru má při této konkrétní reprezentaci
nejvýše polovinu celkového příkonu. Sleduj samostatnou
`actual_ventilation_thermal_composition`: přijatý tepelný základ se skládá
s aktuálním ověřeným portem, samotná VZT nepotvrzuje neověřenou podlahu,
mezizónovou síť nebo všechny povrchové uzly. Úplná fyzická bilance celé
jednotky a autenticita výrobku nejsou dokázané nulovým modelovým reziduem.

`ventilation_services_composition` může pokrýt samostatný dluh větrání
v již ověřené soustavě H/TV pouze čerstvými výsledkovými doklady skutečné
i všech použitých referenčních rolí nad totožnými řadami; jiné dluhy
neodstraňuje. Celý dokument posuzuj podle `case_readiness`, nikoli podle
jediného dílčího stavu. Aktivní úpravy, vlhkost, recirkulace, společná
vícezónová jednotka a další řízení vyžadují vlastní použitelnou metodu.

### Aktuální příklady EPB Center a původní zkoušky ISO

Průvodce EPB Center 3.00 z 16. 2. 2026, strany 17 a 19, dokumentuje autorskou
opravu vnitřních zisků BESTEST z 1,453 na 4,167 W/m² a přechod na součet
kapacit skutečných vrstev. Nejde o formální korigendum ISO. Originální šestice
ISO §7.2 a opravené příklady EPB zůstávají samostatné sady; shodné číslo 940
neznamená shodné operandy. Původní očekávání ani kritéria se nepřepisují.

Při místním vývoji použij `scripts/validate_penb_epb_demo_3_current.py` nad
ověřenými originály: kontroluje přepis vstupů, všech 8760 výkonů a tří teplot,
měsíční výsledky a 48 hodin teplot jednotlivých uzlů v příkladech 600 a 940.
Očekávání pocházejí výhradně z uložených výsledků vydavatele. Výslovná
reprodukční aritmetika `epb_vba_single` je oddělená od konzervativní produkční
aritmetiky; její shoda není přijetím celého českého PENB. Projektové numerické
meze neoznačuj za toleranci předepsanou ČSN.

ČSN EN ISO 52016-1 §7.2.3–7.2.4 vyžaduje provedení a výkaz příkladů,
měsíčních a ročních potřeb, operativních teplot i hodinových výstupů pro
4. ledna a 27. července; přímé porovnání s tabulkami 28–34 uvádí jako
možnost a nestanovuje číselnou přejímací toleranci. Vždy zachovej všech šest
případů tabulky 27 a jejich odchylky. Počet hodnot mimo tištěnou přesnost
není sám o sobě počet prokázaných chyb programu ani normou předepsaná
číselná blokace. Rozliš splnění výkazů, nezávislé ověření rovnic, shodu
přepisu vstupů a úplnou přijatelnost metody; samotná absence tolerance
žádnou z těchto věcí nedokazuje. Alternativy podle §7.3 a A.10/B.10 nadále
vyžadují případy §7.2 a uvedení odchylek; demonstrace EPB je nenahrazuje.

Originály a odvozené testovací řady zůstávají místními výzkumnými podklady,
nejsou součástí pluginu ani veřejného přehledu. Respektuj CC BY-NC-ND 4.0
a nešiř upravené sešity. Pro vlastní report použij souhrn ověření, otisky
a odkaz na původního vydavatele.

U reference nezaváděj hmotovou třídu I jen podle výsledku výrobce nebo C_R.
ČSN EN ISO 52016-1 §6.5.7.2 a B.13 ji vážou k poloze hmoty a izolace.
`reference_capacity_inputs` již dovoluje samostatné doložené kapacity a třídy
pro všechny použité neprůsvitné typy; bez takového podkladu zůstává rozdíl
metod otevřený. Rozlišuj číselnou identifikaci nativního operátoru od normové
přípustnosti jeho automatického použití.

### Úplnost dokumentu a ověření použitých metod

Posuzuj konkrétní uložené zadání a skutečně použité větve. Jednozónový model
bez zeminy nepotřebuje ověření nevyužitého suterénu či mezizónové příčky;
skutečné podzemní části ale nesmíš odstranit, abys získal příznivější stav.
Nezaměňuj globální seznam možností programu s blokací konkrétního případu.
Referenční U kontroluj podle skutečného auditu přiřazených konstrukcí, nikoli
jen podle toho, zda uživatel ručně vyplnil mapu výběrů. Doložená referenční
kapacita nepotřebuje obecné pravidlo třídy I pro všechny budovy.

Samostatně čti úplnost požadovaných částí A–J, možnost vykreslení pracovního
dokumentu a ověření výpočtových metod. Úplný a čitelný pracovní dokument může
mít stále neověřený výpočet; chybějící průkaz metody naopak není další faktura
či fotografie, kterou by měl dodat vlastník. Pole specialisty K a odložený
import ENEX nezaměňuj za chybějící softwarovou funkci nepodepsaného dokumentu.
Převzetí podkladů, správná bilance ani shoda s jedním výrobcem sama nezmění
neověřenou metodu na přijatou; rozhodující jsou konkrétní zdrojové a nezávislé
výpočetní doklady v odpovídajícím rozsahu.

### Doložené údaje zařízení pro část G

Přečti `get_penb_working_schema.documentary_equipment_reporting` a aktuální
schéma `document_data.equipment_metadata`. Protokol přijímá jmenovité výkony
zdrojů, jmenovité průtoky větrání a instalační údaje osvětlení s vlastním
`source_basis`. Zdroj vázej na aktivní `branch` a u seznamu také přesné
`source_id`; větrání a osvětlení na skutečné ID zóny. Společné zařízení H/TV
je jeden zdroj s více službami, nikoli dva výkony k sečtení.

Jmenovitý výkon neodvozuj ze špičky, roční energie ani dostupného výkonu při
jiných podmínkách. U svítidel rozliš instalovaný příkon, typ zdrojů a
průměrnou požadovanou osvětlenost od okamžitých či průměrných hodnot profilu.
Instalovaný příkon je volitelný doplňující údaj, pokud ho příslušný závazný
vzor nepožaduje; nevytvářej z něj další podmínku úplnosti tabulky G.
Chybějící údaje zůstanou chybějící; použij podklad nebo cílený dotaz. Při
změně fyzikální větve obnov i vazby dokumentových údajů; staré ID, jiný druh
zařízení nebo vypnutá soustava se odmítnou. Pole jsou pouze dokumentová:
jejich doplnění samo nemění výpočet potřeby, sezonní faktor ani příkon
počítaný dosavadní metodou. Úplná data části G neprokazují přijatelnost této
metody ani shodu s fyzickým zařízením. Zkontroluj `complete_row_data`, původ
jednotlivých údajů a zbývající výpočtová omezení.

### Kapitola E pro podporovaný případ pouze s vytápěním

Přečti `get_penb_working_schema.heating_gain_reporting`. Při přípravě výstupu
nastav `include_gain_attribution=true` a proveď běžný náhled i roční běh;
vznikne také skutečný roční přepočet bez interiérových zisků se stejnou
geometrií, regulací, venkovními podmínkami a inicializací. Nepřebírej jako
jeho výsledek původní vytápění ani součet hrubých zisků.

Výsledek je v `interior_gain_attribution.section_E`. Pro tabulku požaduj
`data_available=true`, podporovaný rozsah a uzavřené účetní kontroly.
Prostup obálkou zahrnuje výslovně vykázanou změnu akumulace vzduchu a vybavení;
audit uchovává samotný prostup, vazby a akumulaci odděleně. Větrání a infiltrace
mají vlastní řádky. Hodiny se vybírají podle vytápění přepočtu bez zisků,
nikoli podle původního provozu budovy.

Lidé, technologie, osvětlení a skutečně aplikované vratné teplo soustav jsou
samostatné hodinové řady. Jejich součet se ověří proti skutečnému fyzickému
vstupu včetně prosincové inicializace. Rozdíl obou potřeb se rozděluje podle
denních podílů; jde o doloženou orientační vykazovací konvenci. Neomezuj denní
účinek na 100 % hrubých zisků a nepřiřazuj přenesenou akumulaci v den bez
zisků vymyšlenému zdroji. Nepřiřazený účinek zůstává viditelný a brání označení
tabulky za úplnou.

Zapojené chlazení, mezizónové vazby, směrované proudění nebo tlaková infiltrace
zatím úplnou tabulku této větve neposkytují; běžný pracovní výpočet tím není
nahrazen nulovými hodnotami. Starý replay bez samostatných zdrojových řad
nepovýš do úplné E pouhým přepsáním příznaků. Při nové potřebě výstupu sestav
doložené zadání a znovu je přepočítej.

Aktuální kontrolní protokol DEKSOFT EVO2 slouží k porovnání tištěných řádků,
jejichž zaokrouhlení není normovou přejímací tolerancí. Úplná data této
podporované vykazovací konvence nepřijímají všechny výpočtové metody ani celý
PENB; stav `can_issue=false` a prázdný podpis zůstávají zachované.

## Pracovní ENEX export a odložené ověření ISO 13789

Použij při exportu pracovního PENB nebo pokračování vývoje bez úplného textu
ISO 13789. Přečti `get_penb_enex_status` a `get_penb_schema.vendor_transfer_proxy`.

1. Nový pracovní výpočet vrací `enex-draft.xml` a `enex-export-audit.json`
   v `result.files`. XML má pozorovanou strukturu Energie2026LT a naše výsledky;
   není potvrzeným importním kontraktem. Měrné energetické ukazatele se
   nepřevádějí znovu přes EVP. Použij klasifikační referenci příslušného
   ukazatele, nikoli automaticky referenci pro stavební požadavek.
2. Chybějící údaje a číselníky čti z auditu; nenahrazuj je nulou, cizími
   kontakty, rokem výstavby z intervalu ani jmenovitým výkonem odhadnutým
   z roční spotřeby. `document_data.enex_export` může uchovat výslovně doložené
   kódy, rok a mapování typů konstrukcí. Podíly energonositelů se při neznámém
   rozsahu neomezí jen na známé položky a nepřenormalizují na100%.
3. Odložené TODO je pouze skutečné odeslání/nahrání do portálu ENEX;
   místní export, úplnost soustav, XSD a číselníky jsou aktivní práce.
   `can_submit=false` zůstává a bez oficiálního schématu netvrď jeho ověření.
   Dodaný balíček ověř přes `validate_penb_enex_xsd`. Předej původní bajty
   XML a hlavního XSD v Base64 a závislosti pod relativními názvy z balíčku.
   Pokud závislost odkazuje na hlavní soubor, předej jeho název v `entry_name`.
   Pokud máš doložený číselník, předej jej v `codebook` s `source_basis`
   a `values` podle kategorií z `get_penb_enex_status`. Vyhodnoť odděleně
   `xsd_valid`, nepokryté kategorie a chybné hodnoty v `local_codebook_check`.
   Výsledek váže kontrolu k otiskům skutečně dodaných souborů.
4. `calculate_penb_vendor_transfer_proxy` je samostatná pracovní náhrada
   z nápovědy Energie2026.11, položky107/111: b=Hue/(Hiu+Hue), Hu=b*Hiu,
   H=Hd+Hg+Hu. Vyžaduje doložené explicitní měrné toky. Není výpočtem celé
   ISO13789, sezonního upraveného Hg ani fyzického odporu podlahy; tyto mezery
   zůstávají neuzavřeným rozsahem této náhrady; nepřenášej ji místo přímo
   ověřené normové metody a neměň kvůli ní hotové hodinové rovnice.
5. Přesné normové ověření náhrady není blokace dalšího vývoje; samotná náhrada
   ale nepřijímá celý PENB. Neshody šesti hodinových zkoušek budovy a
   interpretace cyklování TČ jsou oddělené úlohy výpočtu, nikoli problém ENEX
   nebo důvod automaticky žádat další podklad budovy.

## Dotazy, odpovědi a přijetí vstupů

Použij při příjmu podkladů, doplňování údajů a před automatickým pracovním
výpočtem. Načti `get_penb_workflow_schema`, `get_penb_workflow`,
`get_penb_questions_schema` a `get_penb_questions` pro tentýž projekt.
`building_inputs` popisuje podklady budovy; `engine` samostatně popisuje
implementaci a ověření metod. Chybu enginu nepřeváděj na dotaz po dalším
dokumentu, který ji nemůže vyřešit.

1. Nejprve prohlédni skutečné originály a aktuální `get_source_data`.
   Textová čísla bez významu sloupce, jednotky, stránky a modelovaného stavu
   nejsou hotové normové vstupy. U tabulek a výkresů prohlédni také pixely.
   Zvlášť zachovej Uf, Ug a Uw, skutečnou a referenční budovu, užitnou a
   energeticky vztažnou plochu. Neodvozuj celé okno z Ug ani vnější plochu
   z čisté podlahové plochy. Čísla s jednotkou připojenou bez mezery zkontroluj
   i vizuálně; úspěšná textová extrakce neprokazuje úplnost dokumentu.
2. Použij přesné `question_id`, `context_sha256`, `path` a `should_ask`
   vrácené API; názvy cest, ID ani otisky nevytvářej z odhadu. Když údaje
   nevytěžíš z dostupných zdrojů, polož nejvýše tři související konkrétní
   otázky s dopadem na výsledek. `record_penb_question_events` uchová skutečně
   položený dotaz (`asked`), skutečnou odpověď (`answered`), výslovné nevím
   (`unknown`) nebo rozpor (`conflict`). Záznam odpovědi zachová její význam,
   poznámku a dostupné konkrétní zdroje; rozpor uchová alespoň dvě hodnoty.
3. Již položenou otázku ani nezměněné nevím neopakuj. Čti uloženou historii
   i dostupnost podkladů. Změněný zdrojový kontext může otevřít nový přezkum;
   sám nezmění neznámou hodnotu na nulu. `answered_pending_transfer` znamená,
   že odpověď čeká na skutečný přenos. Událost dotazu nemění výpočtové údaje,
   nesplní povinný vstup a nepřisuzuje schválení uživateli.
4. Ověřenou odpověď přenes existujícími `record_penb_inputs` a podle potřeby
   nástroji source-data do skutečných skupin a podporovaných modelových polí.
   Zachovej stránku/lokátor či bbox, jednotku, stávající/navržený stav,
   nejistotu a odborný důvod případné náhradní metody. Rozpor neřeš posledním
   zápisem ani výběrem hodnoty podle shody výsledku s výrobcem. Znovu načti
   workflow: historický příznak `issue_no_longer_reported` není sám dokladem
   odborného vyřešení. Zkontroluj skutečné hodnoty a jejich původ.
5. Když je zadání úplné, `preview_penb_input_review` vrátí konkrétní revizi,
   otisk a celý seznam `critical_operand_paths`. Prohlédni uvedené přenosy
   do validované konfigurace; výchozí hodnoty schématu se tím nestávají
   doloženými podklady. Po skutečném přezkumu lze
   `accept_penb_input_review` předat stejnou revizi, `preview_sha256` a přesně
   celý seznam cest. `reviewer_role=agent` zaznamená provedenou kontrolu
   agenta. `reviewer_role=user` použij pouze při skutečném schválení uživatele
   této konkrétní revize; nevyžaduj nový souhlas, je-li již platně udělen.
   Změněnou revizi či otisk nepřeznačuj jako staré přijetí.

Přijetí má rozsah `building_inputs_only`. Neprokazuje provedení solveru,
normovou přejímku enginu, úplný nepodepsaný PENB ani převzetí specialistou.
Pro pracovní běh dál platí konkrétní náhled, jeho otisk, skutečná úloha,
kontrola výstupů a oddělené normové a dokumentové podmínky dokončení.

## Explicitní politika referenčních vstupů

Před přípravou reference načti aktuální schéma a náhled skutečných prvků.
Do `opaque.value.calculation.reference_selection_policy` patří výslovná volba
`declared_legacy` nebo `source_checked_geometry`. První zachovává doložené
ručně zadané reference starších projektů; její název nepotvrzuje současnou
normovou platnost. Druhá používá skutečnou geometrii a zdrojově přezkoumaný
výběr referenčních řádků. Charakter sousedního nevytápěného prostoru se
neodvozuje z názvu místnosti. Potřebné doložené kontexty konkrétních prvků
patří do `boundaries.value.calculation.reference_boundary_contexts`; jejich
neznámé parametry nevymýšlej. Kontexty se nesmějí v režimu `declared_legacy`
tiše ignorovat; ID převezmi z aktuálního náhledu, nikoli z jiného domu.

`purpose.value.calculation.requirement_reference_regime` může výslovně
požadovat další referenci `existing_or_changed` nebo `nzeb_2022`. Toto pole
samo neurčuje právní použitelnost režimu; účel a požadavky posuzuj zvlášť
podle doloženého `requirement_route`. Rozliš skutečnou budovu, referenci
pro požadavek a referenci pro klasifikaci; ponech jejich vstupy a výsledky
samostatné. Nevybírej politiku podle toho, která napodobí výstup výrobce,
a přítomnost nového pole nevydávej za přejímku celé české reference.

## Zpožděné příčky a sběr nativních výsledků

Použij při hodinové vazbě samostatných zón nebo při porovnání programů.
Přečti aktuální enum a omezení ze schématu před přípravou náhledu.

1. `zones.value.calculation.zone_coupling=annex_d_previous_surface` je
   samostatná větev pevných příček D.2: každá zóna řeší celou konstrukční
   kopii a na vzdálené straně použije povrch souseda z předchozí hodiny.
   `annex_d_iterated` nadále řeší současnou soustavu; změna názvu ani použití
   předchozího stavu jako počátečního odhadu tyto postupy nesjednotí.
   Nepodporovanou kombinaci nepřepínej tiše na jiný režim a neměň tepelné
   kapacity, aby se napodobil výsledek jiného programu.
2. U nové větve prohlédni `coupling_audit`, `initial_state_audit` a
   `boundary_flow_audit.accounting_scope`. Tok
   `lagged_partition_boundary_net_kwh` je výměna na zpožděných hranicích;
   tyto toky se v téže hodině nemusí rušit. Součet akumulace lokálních kopií
   není fyzická akumulace jediné budovy. Fyzický inventář konstrukcí vykazuj
   odděleně. Roční uzavření algoritmu ani nový režim samo nepřijímá šest ISO
   zkoušek, českou kapacitní volbu či celý PENB.
3. Při nativním přepočtu Energie nečti, nehashuj a nekopíruj její pracovní
   soubory během výpočtu; sleduj pouze proces a závěrečné hlášení. Až po
   ukončení výpočetního procesu ulož originály do nové složky a ověř hashe
   před/po přenosu. Dokončený hodinový export má tři úplné tabulky po8760
   hodinách: vstup, skutečnost a reference. PDF z dřívějšího dne není důkaz
   nového výpočtu; porovnej čas vzniku a otisky každého konkrétního souboru.
4. Stejná čísla zeminových U/H nedokládají totožný tepelný model: ověř také
   venkovní konstrukce, plochy, zisky, objem, kalendáře a okrajové teploty.
   Při dílčím testu soustav smí být nativní potřeba tepla výslovným vstupem
   pouze tohoto dílčího testu; jeho shodu nevydávej za ověření naší potřeby
   tepla nebo celého PENB. Nativní XML je zdroj mapování polí, nikoli samo
   potvrzení aktuálního XSD nebo úspěšného importu do ENEX.

## Hodinové ověření a nepřetržitá modulace TČ (0.8.43)

1. `get_penb_schema.heat_pump_continuous_component` a
   `calculate_penb_heat_pump_continuous` počítají vyhrazené elektrické TČ
   podle finálních rovnic18–24 a31–32 EN15316-4-2:2017, nikoli návrhu2022.
   Použij skutečné teploty zdroje a kondenzátoru, doložený výkon a COP při
   těchto podmínkách, minimum modulace, zahrnuté pomocné příkony a stav napájení.
   Sezonní SCOP ani automatická interpolace chybějící provozní body nenahrazují.
2. Roční `heating_supply.sources[].heat_pump_profile` vyžaduje
   `performance=null`, `auxiliary_active_w=0` a
   `auxiliary_operation=heat_pump_continuous_included_auxiliary`; zahrnutá
   pomocná elektřina je neaditivní část celkového vstupu, ne druhá spotřeba.
   Pohotovostní ztráty tato větev přijímá jen mimo upravované zóny.
   Cyklování, společná TV, akumulace a nedoložené teplotní body jsou nepodporované.
3. Přechod pod minimum není automatický: `below_minimum_heat_pump_control`
   může s výslovnou prioritou a `minimum_load_control_basis` předat potřebu
   následujícímu skutečnému zdroji; bez doložené zálohy výpočet selže.
4. `reference_glazing_optics` patří do skupiny `openings`; určuje samostatně,
   zda g_R=0,5 potřebuje korekci dopadu, nebo je již opravené.
   Podíl skla je skutečný a doložený, korekci skutečného skla nepřebírej
   do reference automaticky a žádný z těchto činitelů nepoužij dvakrát.
5. `run_penb_reference_tests.hourly_verification_suite.independent_equation_checks`
   porovnává dvě samostatné numerické formulace všech52560hodin; sdílí
   přepis zdrojových vstupů a neuzavírá zbývající rozpory původních cílových tabulek.
   Nativní formuláře Energie mohou při uložení měnit U i generované profily,
   proto před přijetím experimentu kontroluj zdrojové soubory i všechny hodiny.


## Srovnání s Energií LT a nové explicitní vstupy

1. `get_penb_schema` poskytuje přílohu D zeminy, `pressure_airflow_component`
   a pracovní konfiguraci s `internal_capacity`, `glazing_optics` a palivovou
   bází; používej skutečná aktuální schémata místo starších popisů níže.
   Vodorovná izolace potřebuje vnitřní/vnější umístění; H.5 počítá její periodický
   vliv a H.1 rozlišuje rovnicovou hloubku od explicitní kategorie zeminy.
   Virtuální F.2 používá C.4 z obou měsíčních řad s původem, nebo označenou
   harmonickou aproximaci C.1/C.2; fázově posunutý C.3 není touto hranicí.
2. `calculate_penb_pressure_airflow` řeší hmotovou bilanci doložených netěsností
   podle EN16798-7 bez odhadu n50/20. Pracovní `pressure_infiltration` navíc
   iteruje s aktuální hodinovou teplotou zóny; vyžaduje skutečné výšky, Cp,
   expozici větru a potvrzený rozsah cest. Nezaměňuj dílčí komponentu s touto vazbou.
3. Doloženou agregovanou vnitřní kapacitu nezapočítej současně do dalších
   vnitřních hmot a neškáluj kvůli ní obálku. Optika rozlišuje propustnost skla,
   podíl prosklení a pevné stínění, každý činitel právě jednou.
4. Palivo na bázi spalného tepla potřebuje doložený poměr k výhřevnosti;
   převod na výhřevnost se provádí před českými ukazateli pouze jednou.
   Provoz potrubí TV a čerpadel vyžaduje explicitní režim a podklad.
5. Audit Energie LT odděluje vlastní tepelný výpočet od dílčích soustav,
   které přebírají potřebu tepla od výrobce. Nový výpočet osvětlení používá
   vstupní lx a absenci, nikoli výslednou spotřebu výrobce. Shoda soustav,
   analytické testy ani samostatný replay nejsou úplná normová přejímka.
   Šest hodinových normových zkoušek zatím není přijatých a pracovní PDF
   není vyhotovený PENB; `can_issue` zůstává false a podpis specialisty prázdný.
6. `calculate_penb_lighting_hourly` rozlišuje příkon, korekci údržby0,8/MF,
   obsazenost, denní světlo a pohotovost; světelná účinnost ovlivní tepelné zisky,
   nikoli odebranou elektřinu. `zones[].lighting_hourly` vyžaduje zdroj D,
   explicitní násobitel clon a volbu absence; nepřičítej starý konstantní faktor.
   Deficit vnitřních lx je označená hodinová aproximace z nápovědy Energie,
   ne úplný geometrický model přílohy F/ISO10916; obecná komponenta také přijímá
   doložené činitele F_D a jejich denní časové podíly.


## Hodinový audit a nezávislá analytická kontrola (0.8.31)

1. `calculate_penb_hourly_zone(..., trace_hours=[72, 73])` přijímá nejvýše 48
   různých indexů 0–8759; inicializačních 744 hodin se do indexů nepočítá.
   Audit vrací všechny uzlové teploty, vedení mezi uzly, vnější a vnitřní
   přestupy, zisky a akumulaci. Součet uzlů znovu ověřuje nezávisle na matici;
   výběr hodin nemění fyzikální vstup, výsledky ani jeho otisk.
2. `run_penb_reference_tests.analytical_hourly_checks` odděleně počítá
   dvanáct syntetických případů se skalární analytickou RC referencí pro
   všech 8760 hodin, včetně omezeného výkonu a radiačních podílů zisků.
   Jsou to matematické kontroly, nikoli publikované normové etalony; jejich
   numerické limity se nesmí vydávat za přejímací toleranci ISO.
3. Šest ISO případů má v `nodal_audit` audit 4. ledna a 27. července a
   v `discrepancy_diagnosis` rozdíly s komentářem zdroje i bez něj.
   Komentář zdroje sám nedokazuje příčinu konkrétní odchylky a neuzavírá test.
   Původní cíle, klima, kapacitní třídy a normový stav zůstávají zachované.


## Iterace, skutečné překážky a rozšíření soustav (0.8.30)

1. `zone_coupling=annex_d_iterated` inicializuje sousední povrchy předchozí
   hodinou a přesně eliminuje vnitřní uzly jediné fyzické příčky; bloková Newtonova
   akcelerace uzavírá stejné rovnice bez duplikace kapacity, při nekonvergenci
   výpočet skončí chybou. Předchozí hodina je pouze počáteční odhad současného
   řešení; v této starší větvi pevná hranice D.2 není implementovaná a
   `annex_d_implemented=false`; samostatný nový režim je popsán výše.
   České přijetí postupu a C_R nejsou potvrzené.
2. `shading.value.calculation.element_shading` mapuje skutečná source_surface
   a source_opening ID z geometrického auditu na DistantShading; otvor dědí
   obzor rodiče, pokud nemá vlastní výslovný vstup. Různé obzory rozdělí dosud
   slučované roviny a platí shodně pro skutečnou i referenční budovu před clonami.
3. `dhw_distribution.circulation[].cooldown` přijme doloženou počáteční teplotu,
   známý interval od odběru, objem vody a tepelnou kapacitu potrubí v J/K;
   vztahy11–14 počítají koncovou a aritmetickou střední teplotu bez míchání kWh/W.
   Neodvozuje se neznámý kalendář odběrů. `heat_source=electric_trace` podporuje
   pouze udržování deklarované teploty po celou hodinu, odečte tepelný příspěvek
   od centrálního zdroje a elektřinu započítá jednou do TV.
4. `heating_circuits[].pump.eei_estimation` je explicitní mokroběžný odhad
   pouze v rozsahu hydraulického výkonu1–2500 W; referenční vztah EU622/2012
   se vyhodnocuje ve W a převádí jednou na kW. Současná skutečná příkonová
   křivka se s odhadem nekombinuje a skutečná data mají přednost.
5. `boundaries.value.calculation.ground_basements` vymezí jeden celý fyzický
   vytápěný suterén v jedné zóně se samostatnou podlahou a podzemními stěnami;
   jejich skutečné plochy, odpory a přestupy musí souhlasit. Kombinované U domu
   nikdy nepřiřazuj každé stěně. Nevytápěná souhrnná, nehomogenní a okrajově
   izolovaná větev nejsou tímto hodinovým propojením nově přijaté.
6. `purpose.value.calculation.requirement_route` výslovně rozliší existující
   budovu pro prodej/pronájem a novostavbu od2022 bez tvrzené výjimky; neodvozuj
   účel z názvu domu. Měsíční bilance každé zóny a členění hodin provozu se
   vypisují do PDF i JSON, ale nejsou součiniteli využitelnosti pro část E PENB.
7. `run_penb_reference_tests.public_precision_review` ověřuje současnou
   slučitelnost všech vytištěných buněk; matematický svědek není původní zadání
   a nesmí vstoupit do energetického enginu. U šesti hodinových zkoušek zůstávají
   původní cíle a odchylky, nyní s konkrétními poznámkami k chybám zdroje.


## Zahraniční převzetí finálních metod (0.8.29)

1. Podklad EN/ISO lze číst z totožného zahraničního převzetí po ověření vydání
   a oprav proti oficiální české předmluvě; jazyk není překážkou implementace.
   Zvlášť eviduj české poznámky a právní/národní volby; přečtená rovnice není
   nezávisle přijatý celý PENB. `standards_access_review.foreign_equation_reviews`
   a `run_penb_reference_tests.international_method_checks` vracejí skutečný rozsah.
2. `calculate_penb_pipe_transmittance` a schéma `pipe_geometry` počítají čtyři
   větve finálních rovnic EN15316-3 (3–6). Stejnou `geometry` vlož do potrubí
   otopného okruhu nebo cirkulace TV a vždy dolož `equivalent_length_m`, i nulu;
   geometrie a souběžné lineární U se musí shodovat. Parametry nehádej z materiálu.
3. `heating_circuits[].pump.power_curve` může nahradit korelaci skutečnými
   doloženými body průtok/příkon od nuly po návrhový průtok bez extrapolace;
   návrhový bod musí souhlasit, c1=1/c2=0 a korekce=1 zabrání druhé korelaci.
4. `dhw.value.calculation.dhw_distribution` používá schéma
   `dhw_distribution_component.distribution`: cirkulační úseky s dobou chodu,
   střední teplotou vody a povinnou teplotou mimo provoz, slepé větve s objemem
   a počtem odběrů a případně skutečný příkon čerpadla. Předávej skutečná ID
   přijímajících zón. Nahrazuje souhrnnou skutečnou ztrátu potrubí, nikoli
   zásobník; původní souhrnné parametry zůstávají v oddělené pracovní referenci.
   Samočinné vychladnutí, EEI, elektrický doprovodný ohřev a souběh s přebytkovým
   FVE předehřevem zatím nejsou podporované. Pole projde do ročního PDF a replay.
5. `calculate_penb_solar_weather` přijme zdrojově rozlišené GR/DR/DNI/BR,
   doslovnou metodu 1 bez přímé složky, vzdálené stínění a osvětlenost podle
   přečtené ISO2017. K=1,014 je potvrzené v tabulce 9 a převod BR/sin ve 6.4.2.
   Malé odchylky při nízkém slunci norma připouští; nevyrovnávej je skrytým
   přeškálováním. Stínění složek je jednou a difuzní složka zůstává zachovaná.
   Jde o obecný komponent; přiřazení obzorů jednotlivým plochám do sestavení
   budovy zatím není automaticky propojené a nelze tvrdit, že okolí už bylo použito.
6. Nové ruční příklady jsou označené jako kontrola rovnic a bilancí, nikoli
   publikované normové etalony; šest nepřijatých hodinových zkoušek, české C_R,
   pevná příloha D, další soustavy a závazný PENB zůstávají samostatné úkoly.


## Hodinové zkoušky, jednosměrný vzduch a společný kotel (0.8.27)

1. `run_penb_reference_tests.hourly_verification_suite` skutečně provede šest
   případů ISO 52016 §7.2 s původním elektronickým klimatem a samostatně
   přepsanými vstupy; vrací roční/měsíční potřeby a teploty i hodinové průběhy
   4. ledna a 27. července. Publikované cíle se nepřepisují a přímé srovnání
   poslední tištěné číslice není normativní tolerancí. Stav provedených
   výkazů není přijetí celého výpočtového postupu ani oprávnění vydat PENB;
   přímé odchylky se vykazují samostatně podle aktuálního pravidla výše.
2. `zones.value.calculation.directed_airflow` přijímá pouze doloženou
   acyklickou jednosměrnou síť se všemi venkovními přívody/odvody pro skutečná
   ID zón; hmotová bilance musí souhlasit v každé zóně. Jde o další průtoky
   vedle vyváženého venkovního větrání; neschovávej do nich obousměrné dveřní
   proudění. Pevné simultánní příčky zůstávají alternativní metodou, nikoli
   zpožděným postupem přílohy D.
3. `shared_heating_dhw_supply.sources[].boiler` použije podrobný kotel podle
   zkušebních bodů EN 15316-4-1, doložené teploty vytápění, TV a pohotovosti
   a skutečné dostupné výkony; souhrnné účinnosti musí být 1 a pomocné příkony
   0. Pohotovost zbývající společné doby se započítá jednou a pomocná elektřina
   i vratné teplo se rozdělí mezi obě služby a určenou zónu bez duplikace.
   Vypnutí, pohotovost a aktivní režim se nezaměňují.
4. Doložené kapacitní třídy, tato síť a podrobný kotel procházejí stejnou
   evidencí, náhledem, ročním výpočtem, pracovním PDF a samostatným replay;
   nepoužívají EnergyPlus. Neodemykají úplný PENB a nenahrazují dosud
   neověřené české C_R, finální rozvody ani ostatní systémové metody.


## Platná vydání a doplněné konstrukce (0.8.26)

1. `run_penb_reference_tests` nyní spouští pouze příklady přiřazené ke konkrétním
   platným vydáním a aktuálním českým právním pravidlům; starší návrhy EPB,
   MPO2014 ani cizí historické PENB se do přejímky nezapočítávají.
   Rok souboru není platnost normy a samotná katalogová platnost nedokládá
   normovou správnost příkladu, české volby nebo celého PENB.
2. Původních 14 neshod má samostatný přezkum s důvodem vyřazení a dalším
   postupem; vyřazení nikdy není číselná shoda a nezaokrouhlený svědek
   intervalové slučitelnosti se nepoužije jako původní vstup.
3. `Assembly.tapered_layer` podle aktuálního schématu přijme jednu homogenní
   spádovou izolaci, návrhovou vodivost a dílčí obdélníky či trojúhelníky
   se skutečnými rozměry/tloušťkami a původem; obdélník uvádí délku ve směru
   spádu a šířku, trojúhelník tři body (x,y,tloušťka) v metrech.
   Izolace nesmí být zároveň v základních vrstvách a spád nesmí přesáhnout
   5 procent; E.1–E.8 integrují U, nikoli průměrnou tloušťku.
4. F.5 přijímá `fasteners_recessed_f3_2` s kolmou délkou průniku a
   `fasteners_oblique_f3_2` s délkou a úhlem od normály; ostatní povinné
   parametry zůstávají podle aktuálního schématu.
   Zapuštěná kotva používá odpor proniknuté části, šikmá skutečnou délku;
   rozpor délky a geometrie se odmítne a spoj obou kovových plášťů vyžaduje
   ISO10211; přibližné korekce v kombinaci se spádovou vrstvou jsou odmítnuté.
5. Stejná assembly se přenáší přes obecné doložené vstupy do náhledu budovy,
   pracovního PDF a replay; neznámé korekce blokují korigované U.
   Úplný PENB, příloha D zón, česká kapacita a všechny soustavy tím nejsou
   dokončené a `can_issue=false` se neobchází.


## Zóny, kapacity, společná výroba a protokol (0.8.25)

1. `zone_coupling=uncoupled_iso52016` patří do `zones.value.calculation`;
   rozděluje příčky adiabatickým řezem bez duplikace fyzické kapacity podle
   §6.5.6.3.6–7. Tato větev není propojeným algoritmem přílohy D a nepotvrzuje
   národní použitelnost ani celou validaci. Při obousměrném proudění nejdříve
   sluč prostory stávajícím `merge_thermal_zones`; nevynechávej otevřený otvor
   ani neodstraňuj vzduchovou vazbu jen kvůli průchodu kontroly. Odlišné použití
   nebo regulaci před sloučením vyřeš podle podkladů, nikoli zprůměrováním.
2. `get_penb_schema.construction_capacity` a nový
   `calculate_penb_construction_capacity` přijímají doložený výběr B.14/B.13
   nebo výslovně alternativní součet hustoty, měrné kapacity a tloušťky vrstev.
   Použij `Construction.capacity_input`; souběžné číselné zadání musí souhlasit.
   `opaque.value.calculation.reference_capacity_inputs` může přesně pokrýt
   použité neprůsvitné typy samostatnými referenčními kapacitami. Žádný součet
   fyzických kapacit není automaticky účinnou kapacitou C_R=165 kJ/(m²K),
   automatické škálování bylo odstraněno a český hodinový převod zůstává otevřený.
3. `heating.value.calculation.shared_heating_dhw_supply` počítá střídavé
   sdílení zdroje mezi vytápěním a TV s jedním hodinovým rozpočtem provozní doby.
   Každý zdroj má vlastní doložený výkon a účinnost obou režimů, dostupnou dobu,
   pomocné příkony a explicitní rozdělení pohotovosti. Nahrazuje samostatnou
   výrobu; souhrnné performance obou služeb musí být 1 a jejich pomocný příkon 0.
   Výkony jsou při skutečných provozních podmínkách, nikoli jen ze štítku.
   Nedostatečný výkon se odmítá a přebytkový předehřev je dosud nepodporovaný
   souběh. Doložené COP/účinnosti nenahrazují finální metodu zařízení EN15316-4.
4. `identity.value.calculation.document_data` uchová katastrální a identifikační
   údaje, vnější objem, popis, památkovou ochranu, případnou projektovou
   dokumentaci a doložené energeticky vztažné plochy všech zón; součet upravovaných
   zón musí souhlasit s celkem. Nezaměňuj je s čistými plochami scanu.
5. Výstup má `protocol-data.json` s přehledem A–J a prázdnými poli specialisty;
   `enex-handoff.json` je místní předávací přehled, nikoli XML pro import ENEX.
   `enex-draft.xml` je samostatný pracovní export s auditem podle oddílu výše;
   `get_penb_enex_status` uvádí zdroje, aktivní kontrolu formátu a pouze odložené odeslání do ENEX.
   Staré návody DEKSOFT nepotvrzují rozhraní roku 2026; číslo oprávnění,
   evidenční číslo, datum vydání ani podpis nevymýšlej.
6. Úplnost částí protokolu není normová validace a žádná nová větev sama
   neodemyká `can_issue` nebo úplný nepodepsaný PENB; vždy ukaž konkrétní
   zbývající důvod, navržené řešení a kritérium dokončení.


## Referenční konstrukce, slunce a dokončování PENB (0.8.24)

1. Nejdříve přečti aktuální `get_penb_working_schema`, `get_penb_schema` a
   přehled ověření; tato verze sama neodemyká ověřený nebo platný PENB.
2. `preview_penb_working_calculation.reference_elements` poskytuje ID skutečně
   sestavených prvků, jejich původ, hranice a přesné zdrojové sklony; nejde o ID
   odhadnutá podle názvů místností. Nový `select_penb_reference_value` přijímá
   source-backed prvek a sousední prostředí, sklon střechy či návrhový rozdíl
   teplot a vybírá dílčí hodnoty ČSN 73 0540-2:2025. Požadované U_N,20 není
   doporučené vnitřní U ani ekvivalentní U se zeminou. Zvláštní nepodporovaný
   případ se nesmí nahradit nejbližším řádkem.
3. Kompletní `configuration.reference_selections` je mapa těchto sestavených ID
   na doložené výběry; pole patří do `opaque.value.calculation`. Musí přesně
   pokrývat prvky modelu a odpovídat skutečnému sousednímu prostředí. Neizolovaná
   půda, garáž a uzavřené schodiště nejsou zaměnitelné a nepoznávají se podle
   názvu. Je-li to nejasné, zkontroluj podklady nebo se konkrétně doptej.
4. Výchozí `solar_transposition=perez_mpo_midpoint_research` převádí MPO BR
   na normálové DNI a měří nízké slunce; nenahrazuje úplnou kontrolu českého
   ISO 52010. Starší `noaa_isotropic_research` je výslovná srovnávací volba.
   Obě patří do `climate.value.calculation`; nepředávej BR přímo jako DNI.
   Volitelné `solar_perez` musí mít stejnou časovou osu a difuzní složku MPO.
5. `reference_blind_control=iso52016_manual` používá ověřenou ruční hysterezi
   nad 300 / pod 200 W/m² a uzavřený referenční činitel 0,2; na mezích zachová
   stav. Tím se nepřepisují skutečné žaluzie, neprůsvitné povrchy ani pevné
   překážky společné oběma budovám. Přiřazení orientací a úplná optika zůstávají
   zvlášť označené k ověření; pravidlo není celá solární metoda.
6. `boundaries.value.calculation.envelope_design` obsahuje původ, návrhový
   venek a teploty všech zón včetně nevytápěných; nevytápěnou teplotu nehadej
   z faktur ani průběhu jedné simulace. Tato větev Uem započítá rozhraní právě
   jednou a vyžaduje skutečný model zeminy místo pevného b=0,5. Příslušné
   národní vymezení a původ teplot stále potřebují odbornou kontrolu.
7. `alternatives.value.calculation.alternative_assessments` uchová skutečně
   doložené posouzení čtyř druhů systémů podle schématu Alternative; technické
   vyloučení vyžaduje podklad. Dva automatické výzkumné scénáře ani import
   cizích výsledků nepotvrzují technickou proveditelnost nebo normovou metodu.
8. Otevřené položky výsledku nyní vracejí `proposed_resolution`,
   `acceptance_criteria` a odpovědnost; ukaž konkrétní další krok a odděl
   chybějící podklad budovy od vývoje či nezávislé validace enginu. Pole podpisu
   specialisty ponech prázdné a `can_issue=false` neobcházej.


## Obecný PENB z podkladů libovolné budovy (0.8.16)

PENB je obecný modul, nikoli recept pro první testovací dům. Neodvozuj použití
budovy z názvů místností, nepřebírej parametry jiné budovy a neparsuj čísla FVE
pomocí zvláštního pravidla pro dřívější vzorek. Potřebné podklady uživatel dodá,
nebo si agent vyžádá konkrétní chybějící informaci po prohlédnutí souborů.

1. Načti `get_penb_workflow_schema` a `get_penb_workflow(project_id)`.
   `building_inputs` je stav podkladů této budovy; `engine` je stav implementace
   a validace softwaru. Úplné podklady neoznačuj za chybějící kvůli nehotové metodě.
2. Použij stávajících 20 skupin `record_penb_inputs`; zdroj, stránku, metodu,
   nejistotu a dostupnost zachovej. Číselné výpočtové parametry zapisuj do
   `value.calculation` ve skupině předepsané `fields_by_group`; jsou svázané
   s původem a otiskem téže evidence. Není to nová sada formulářů pro uživatele.
3. `missing_parameters` uvádí přesné cesty; nejdříve je vytěž z dostupných
   dokumentů, pak polož nejvýše tři související otázky. Neznámé není nula.
   Výslovně doložená absence systému odstraní potřebu jeho nepoužitých parametrů.
   `conflicts` vyřeš, nepřepisuj je poslední zadanou hodnotou. Nedostupné podklady
   nevyžaduj stále znovu; případnou náhradní normovou metodu musíš doložit.
4. Samostatně zkontroluj `engine.unsupported_inputs`; nepodporované klima nebo
   profil se nenahradí vestavěnou sadou. Adaptér zachovává různé vlastní typy
   konstrukcí a oken pomocí přiřazení ke zdrojovým plochám a otvorům; každý typ
   má výslovný kind a vlastní U, kapacitu a případnou optiku. Požaduje jen typy
   skutečných ploch, nikoli automaticky půdu či dveře, které v modelu nejsou.
   Souběh více zdrojů, latentní úpravy a jiné OZE vyžadují další implementaci,
   i když všechny podklady existují. Nezamlčuj tato omezení ani neprůměruj vstupy.
5. Při `calculation.ready_for_working_preview=true` zavolej
   `preview_penb_working_calculation` bez configuration; sestaví přesné zadání
   z aktuálních doložených vstupů. Prázdné zadání se už nedoplní provozními U,
   obytným profilem, plynovým kotlem ani hodnotami prvního testovacího domu.
   Explicitní configuration zůstává oddělenou cestou výzkumného pracovního běhu;
   nahrání JSON nepotvrzuje úplnost ani normovou správnost podkladů.
6. Úplnost podkladů, pracovní výpočet a úplně validovaný nepodepsaný PENB jsou
   oddělené stavy. Vývojové testy, reprodukce a nezávislé normové reference také
   nerozlišuj jen jedním zeleným příznakem. Zbývající metody jsou úkol vývoje,
   nikoli opakovaný požadavek na dokumenty konkrétní lokality.



## Jednotlivé konstrukce, energetická bilance a veřejná pravidla (0.8.16)

`preview_penb_package` vrací aktuální zdrojová ID ploch a otvorů z uzavřené
geometrie. Do opaque.value.calculation.surface_constructions zapisuj
{source_surface: construction_id}; do openings.value.calculation.opening_constructions
{source_opening: construction_id}. Protější líc sdílené plochy je alias téhož
prvku, nelze mu přidělit odlišnou skladbu. Vlastní typ má kind z existujících
fyzických kategorií, vlastní reference_un20 a okno explicitní
`effective_solar_transmittance` celé výplně včetně rámu; solární faktor samotného
zasklení není stejný údaj. Přiřazení musí souhlasit se soupisem zone_ids a
opening_ids v doložených vstupech; neexistující či zastaralá ID se odmítnou.
Nepoužitý vlastní typ nelze prohlásit za zahrnutý do výpočtu.

U doložené deklarované vodivosti izolace lze použít Material.declared_insulation
podle schématu calculate_penb_construction: cz264_annex5_simplified, lambda_D,
prokázaná moisture_category a explicitní uplift_fraction nejméně 0.07 pro
absorbent, 0.03 pro less_absorbent a 0 pro non_absorbent. Skutečný název pole
lambda je `declared_lambda_w_mk`; nepřepisuj již návrhovou lambda dalším navýšením.
Každá konverze zachová původ výrobku i metody. Kategorie se nehádá podle fotky.

Výsledek soustav obsahuje carrier_end_uses_kwh, primary_carrier_end_uses_kwh,
auxiliary_by_end_use_kwh a měsíční matice. Pomocná elektřina je započtená jednou
v příslušném vytápění/TV; pomocný rozklad se k celku podruhé nepřičítá.
Referenční primární faktory přitom dál váží pomocnou elektřinu zvlášť. Chlazení
obytných zón se podle §9(7) neklasifikuje a ve smíšené budově se do této třídy
nezahrnuje; energie chlazení zůstává v celkové energetické bilanci.

`boundary_flow_audit` rozkládá čisté fyzikální toky po konstrukcích a měsících,
odděluje sluneční absorpci, oblohu, větrání a tepelné vazby. Nezaměňuj tyto
podepsané celoroční toky s normovou tabulkou využitelných zisků v režimech
vytápění/chlazení; tato část úplného PENB ještě není validovaná.

`calculate_penb_alternative` používá get_penb_schema.alternative a veřejný §7:
technické zamítnutí zastaví další posouzení, běžná návratnost musí být kratší
než životnost, u district_heat se porovnává delší návratnost výslovně zadané
náhrady nealternativního systému. Rovnost návratnosti nestačí; ekologická
proveditelnost připouští stejnou nebo nižší primární energii. Chybějící ekonomika
nebo srovnatelné energetické stavy zůstanou incomplete. Funkce sama neodhadne
životnost, cenu ani proveditelnost a nenahrazuje celý výpočet alternativ.

get_penb_compliance_register.methodology uvádí konkrétní právní/normový postup,
implementované soubory, související testy a zbývající důvod. bounded_component
není celá normová validace. Sedm dříve otevřených norem neznamená plné pročtení
a ověření celého požadovaného souboru norem. Pracovní PDF, testy, vlastní replay,
normová shoda a nepodepsaný úplný PENB zůstávají samostatnými stavy.


## Celý pracovní výpočet skutečné budovy do PDF

Při požadavku dokončit výpočet v dostupném rozsahu bez čekání na normy použij
`get_penb_working_schema`, `get_penb_working_calculations` a
`preview_penb_working_calculation(project_id,expected_revision,configuration?)`.
Bez configuration náhled vyžaduje úplné doložené zadání z obecného workflow;
přečti odhady a uprav je pouze podle doložených podkladů nebo výslovných pracovních
předpokladů, nikoli tvrzením, že jsou ověřenou normou. S přesným configuration,
preview_sha256 a acknowledgement="unsigned_working_draft" spusť
`run_penb_working_calculation`; vyčkej přes `get_job` a otevři výsledné PDF.
Model se nepřepisuje, výsledky jsou samostatnou úlohou.

Tato větev automaticky převede 1–20 zón, příčky, vnitřní hmotu, nevytápěnou půdu,
adiabatického souseda a oboustranný přenos vzduchu ve schodišti do nejvýše 2500 uzlů.
Připojí 46 veřejných profilů MPO podle názvů a jejich kalendářů, společné české
klima a výslovnou výzkumnou transpozici ozáření. Zemina má označenou harmonickou
teplotu a 1D odpor; nejde o ověřený celý ISO 13370. TZB používají deklarované
souhrnné účinnosti, hodinové TV, osvětlení, ventilátory a pomocné energie; FVE,
baterie i předehřev mají uzavřené bilance a periodický roční stav. Neregulované
spotřebiče zůstávají oddělené. Referenční U se předávají výslovně s podkladem;
kontrola vybraných hodnot vydání 2025 nepotvrzuje úplnou normovou knihovnu. Agregované bloky s neuzavřenými/nerovnými
výškami se odmítnou; nikdy je nenahraď publikovaným příkladem.

Výstup obsahuje skutečný/reference/zateplení/tepelné čerpadlo, standardně osmi
běhy citlivosti řadí neznámé podle vlivu, má měsíční a hodinová data, prázdná
pole specialisty a viditelný pracovní stav. `scripts/replay_penb_assessment.py`
ověří SHA a verzi a zopakuje všechny stavy, citlivost, hodinové soustavy, zóny
a toky příček. Po dokončení povinně spusť export_penb_replay_runtime(project_id,job_id)
a přilož také engine.zip se skutečně shodnými zdroji a verzemi knihoven; bez kódu by
starý replay po změně workspace nešel zopakovat. Starší změněný kód nikdy nevydávej za
shodný archiv. Zdrojový archiv neobsahuje budovu a zůstává oddělený od soukromého replay.zip.
PDF všechny stránky vykresli a zkontroluj. Každá neověřená část
musí mít jednu větu obsahující konkrétní důvod; stejný přehled je v UI/PDF/JSON.
Úspěšný průchod ani reprodukce nejsou nezávislá normová validace; can_issue=false
zůstává zachováno a pracovní dokument se nesmí prohlásit za platný PENB.


## Výzkumný výpočet podle tabulek EPB Center před dodáním norem

Pokud uživatel chce pokračovat podle veřejných postupů EPB a normy doplnit
později, spusť výzkumnou větev; nevyžaduj nejprve úplné normové zadání ani
registraci ČSN. `get_epb_research_workbench(project_id)` vrací schémata,
příklady a historii. `run_epb_research(project_id,expected_revision,case_id,
heating_offset_k,case_file?)` spustí výchozí stav a variantu; vyčkej `get_job`.
Příklady BEST600/BEST940/SFHn/MuZo mají VLASTNÍ geometrii a klima: nejsou domem
vybraného projektu. Vlastní budova vyžaduje `case_id=custom` a výslovně vybraný
JSON/JSON.gz s úplnými fyzikálními vstupy a původem; automatický převod projektu poskytuje výše popsaná samostatná pracovní větev, nikoli volba publikovaného příkladu.

`calculate_epb_ground_slab` a `calculate_epb_research_zone` jsou skutečné
samostatné výpočty rovnic z tabulek, nikoli spuštění Excelu, VBA nebo EnergyPlus.
Jednozónová větev podporuje desku na zemině a vnitřní hmotu PART. Samostatné
`calculate_epb_research_building(case_file,include_hourly=false)` počítá 2–20
propojených místností a nejvýše 2500 uzlů podle schemas.building. Každá fyzická
příčka je zadána JEDNOU, není zároveň v surfaces místností a její kapacita se
neduplikuje. Vyžaduje původ vstupů, stejné klima a časovou osu všech zón.
MuZo přebírá veřejné vstupy tří místností EPB a ověřené protější příčky; jejich
teploty řeší současně. Není to původní roční iterační workaround EPB: rozdíly
proti MZ2 jsou diagnostika, nikoli zelená normová zkouška. Výpočet vykazuje
energii obou líců, akumulaci a zisky příček; dynamické toky nemusí být opačné
právě kvůli akumulaci. Vypnuté topení/chlazení má kapacitu 0 a zóna volně mění
teplotu; nedostatečný výkon má hodiny nedotápění/přehřívání. Teplotní varianta
budovy mění jen zóny se zapnutým topením. Sdílený řešič přijímá samostatnou dvoulícovou hmotu stejné zóny a vyvážené vzduchové propojení.
Latentní potřeby, normové okrajové izolace a plné podrobné TZB nejsou ověřené;
pracovní souhrnné modely této budovy viz výše, nenahrazuj je publikovaným příkladem. Normové ověření propojených
zón stále zbývá, analytická fyzikální kontrola není celý normový test.
Calc_GrFl!D7 odkazuje na prázdné Input_GrFl!D28; operand je výslovný vstup,
reprodukce zdroje není potvrzení správnosti proti normě. U variant se harmonika
zeminy upraví jen při shodě konvence návrhových teplot, jinak je nutné dodat
nový model zeminy. Odhady zůstávají označené, nejsou normovými hodnotami.

Výsledek obsahuje skutečné vstupy, měsíce, hodinové CSV po místnostech,
partitions.csv s toky a bilancemi příček, kontrolu vůči nezávislým
uloženým výstupům příkladu, report a ZIP s hashi. Přísné numerické neshody
zůstávají viditelné. `scripts/replay_epb_research.py` přepočte oba stavy ze ZIP
a ověří všechny hodiny; opakování vlastního výsledku není nezávislá validace.
Originální sešity EPB zůstávají nezměněné lokálně pro nekomerční výzkum dle
CC BY-NC-ND 4.0 a nejsou baleny do pluginu ani exportu. Úspěšný výzkumný běh
nikdy nevytvoří normový doklad, schválení modelu nebo vyhotovený PENB.


## Normová cesta PENB

`get_penb_construction_schema` a `calculate_penb_construction(case)` počítají
dílčí ISO 6946 pro neprůsvitné rovinné skladby mezi vzduchem: homogenní vrstvy
i skutečně společné plošné cesty dřevem/izolací. Zadej doložené návrhové lambda
nebo R, tloušťky, filmy, skutečné podíly a jejich uspořádání; nezávislé podíly
různých vrstev nesměšuj bez znalosti jejich vzájemné polohy. `input_status`
rozlišuje documented/assumed/mixed; zdroj a jeho otisk jsou povinné. Výslovně
posuď všechny tři korekce; unknown vrátí U s korekcemi null a nesmí do výpočtu
budovy. Návrhové lambdy a provedení musí zůstat doložené; korekce lze zadat externě nebo vypočítat z parametrů F.2, F.3.1, plně průchozí kolmé větve F.3.2 a XPS pro otopnou sezónu F.4.
Kovové mosty přes izolaci a obecný poměr mezí nad 1,5 vyžadují podrobnou metodu; české průkazné posouzení přijme nejvýše 1,25 podle NP5. Povrchová hranice a směr toku musí souhlasit s odpory; za silně větranou mezerou se vnější vrstvy vyloučí a použije se odpor pro klidný vzduch.
Původních osm hodnot TGD L 2022 a další čtyři kontroly kotev nejsou celý PENB; publikované korigované U nerezové varianty má viditelnou neshodu zaokrouhlení.
Celobudovová konfigurace přijme `constructions.<key>.assembly`; odvozené U
se propíše do náhledu, výsledku, PDF a replay, rozporné ruční U se odmítne.
Korekce F.2/F.3 vyžaduje výslovnou homogenní cestu bez mostů, nikoli průměrný odpor konstrukce. Podporované geometrie kotev jsou popsané v části 0.8.26; zapuštěné šikmé kotvy a souběh přibližné korekce se spádovou vrstvou zůstávají nepodporované; doložené χ z ISO 10211 má vlastní původ a nesmí se započítat dvakrát. Déšť obrácené střechy potřebuje místní data a ověřený součinitel vody; jedna celoroční hodnota U se nesmí bez sezónní vazby přenést i do chlazení. Přirážka přesně 3 % se konzervativně započítá podle §6.5.2; starý název politiky je jen kompatibilní alias. Tato cesta nenahrazuje výplně, zeminu, dynamickou kapacitu ani kondenzaci.
Pokud podíl dřeva nebo materiály neznáme, neprohlašuj pracovní variantu za
ověřený skutečný stav; vytvoř označené předpoklady a srovnání citlivosti.

Přístup k normám nezaměňuj za ověřenou implementaci: `get_penb_compliance_register`
odděluje datum otevření plného textu, kontrolované články a zbývající výpočtové
neshody. Dne 18. 10. 2026 bylo přes oprávněný přihlášený prohlížeč čitelných
sedm základních vydání; čtyři mají jen dílčí kontrolu článků a tři zatím kontrolu
dostupnosti. Neopakuj žádost o registraci, pokud přihlášení už existuje.
Texty prohlížej oficiálním viewerem, neobcházej ochrany a neukládej je do pluginu
ani replay ZIP; ukládej vlastní závěry a přesné odkazy na vydání/článek/stranu.
Příloha D ISO 52016-1 popisuje jinou hodinovou vazbu než společný výzkumný
řešič; konzervace energie sama nedokládá jeho normovou shodu.

Je-li cílem PENB, začni `get_penb_workflow_schema` a `get_penb_workflow`, potom načti `get_penb_requirements`, `get_penb_schema`, `get_penb_normative_capabilities` a
`get_penb_assessment` a `get_penb_compliance_register`. `prepare_penb_intake` přijme vybrané soubory nebo naváže
na již nahraný projekt. `record_penb_inputs` ukládá 20 skupin normových údajů
s původem, nejistotou a dostupností; nepřebírej automaticky pracovní U,
nejbližší provozní EPW, skutečné kalendáře ani Ideal Loads. Ověř vnější rozměry,
energeticky vztažnou plochu, skutečné výplně, normové profily a klima, systémy,
ztráty, tepelné vazby a referenční budovu. Nedostupné podklady neopakuj; navrhni
přípustnou a doloženou náhradní metodu. Ptej se nejvýše na tři související věci.

`preview_penb_package` → `prepare_penb_package` vytvoří lokální zadání,
kontrolní přehled, použité originály s hashi a geometrické gbXML při uzavřeném
modelu. Export není ENEX ani kompletní nativní projekt programu. Skutečné
ovládání DEKSOFT/Energie není připojené. Výchozí `engine=custom` používá samostatnou
normovou větev; PENB nepočítej EnergyPlus. Jádro zatím počítá měsíční potřebu tepla
jedné zóny podle ISO 52016-1:2017 §6.6, nepřetržitě nebo s jedním opakovaným útlumem.
`calculate_penb_monthly_zone` použij jen se skutečnými normovými vstupy dle schématu;
není to úplná hodnocená a referenční budova ani dodaná energie. Před použitím a po
změně jádra spusť `run_penb_reference_tests`. Uveď shody, neshody, převzaté okrajové
vstupy dílčích testů a neověřený rozsah; výsledky nepřelaďuj změnou tolerancí.
MPO2014, návrhy kotle2013 a rozvodu2014 se standardně nespouštějí; archiv neověřuje současný PENB.
`calculate_penb_ground_slab` je dílčí výpočet rovnoměrné desky bez izolace okraje
nebo s explicitní vodorovnou či svislou izolací přílohy D podle vybraných článků
ISO 13370; vyžaduje skutečnou geometrii, zeminu a teplotní statistiky. Rozlišuj
filmy deklarovaného U podlahy, ekvivalentní tloušťky zeminy a hodinového povrchu.
Projektový adaptér přijímá celou desku jedné zóny; rozdělení přílohy E dosud
nepodporuje izolaci okraje. Šest běhů s původní klimatickou přílohou ISO
je v `run_penb_reference_tests.iso52016_climate_suite`; kvůli neuzavřenému přepisu
buňky a rozpornému případu 900 jde o diagnostiku, ne úspěšnou normovou validaci.
EPB Center 2026 zde poskytuje samostatné měsíční i hodinové příklady; hodinová reprodukce porovnává všech 8760 hodnot výkonu a tří teplot a 12 měsíců. Reprodukční režim výslovně napodobuje Single doplněk vnitřních zisků zdroje; běžný výpočet zachovává konzervativní bilanci. Očekávání a původní přísné tolerance se nemění, v aktuální sadě zůstává jeden doložený rozpor zaokrouhlení podle platné ISO6946 a starší dva součty jsou pouze v archivu. `calculate_penb_hourly_zone` řeší pouze citelnou bilanci jedné zóny s explicitními venkovními hranicemi, 5/2 uzly, operativní regulací, filmovými součiniteli a 744 h inicializace. Nikdy nedoplňuje zahraniční profily, nezamění venkovní podlahu se zeminou a nepoužije očekávané výsledky jako vstup. Záporná ozáření původní reference jsou povolena jen explicitní výzkumnou politikou a zůstávají označena.
`calculate_penb_reference_envelope` a `calculate_penb_reference_primary` počítají pouze dílčí česká pravidla z doložených vstupů, nikoli celý referenční objekt. Klasifikace používá NZEB po 2022 i pro starý dům. U tabulek UN20 vyžaduj ověřené vydání ČSN 73 0540-2:2025; náhled katalogu není celé znění. Bezplatný sponzorovaný portál ČAS vyžaduje osobní registraci; přístupnost konkrétních vydání se musí ověřit.
Hodinová data MPO 2022 jsou dostupná samostatně, profily a transpozice do rovin zatím nejsou ověřeným vstupním řetězcem. Zemina ISO 13370, více propojených zón, úplné TZB,
OZE a česká referenční budova zatím nejsou kompletní; výsledek v tomto rozsahu nepředstírej.
Nepředstírej dostupné API, licenci nebo výpočet. `upload_penb_artifact` uloží
skutečný protokol PDF, editovatelný nativní vstup a výsledková data externího
programu; `record_penb_calculation` je přiřadí k aktuálnímu zadání a ověří
bilanci, použitý krok, soubory a otisky. Doložení není nezávislé ověření jádra.
Vydání musí odborně převzít oprávněný specialista; aktuální MVP má vždy
`can_issue=false`. Nefalšuj podpis ani evidenci. Chlazení, úprava vlhkosti nebo
výroba elektřiny vyžadují nejvýše hodinový krok. Podrobný postup v pluginu:
`reconstruct-building/references/penb-workflow.md`.


### Otopné okruhy a více zdrojů (0.8.19)

`calculate_penb_heating_circuit` poskytuje výslovné provozní podmínky čtyř
typů regulace podle vybraných článků EN 15316-1; přečti nejdříve
`get_penb_schema.heating_circuit_component`. Zadává se teplo na vstupu
otopné plochy včetně ztrát sdílení, dostupný čas, jmenovité parametry,
regulace a směšování; nedomýšlej je z označení kotle. Nástroj odděluje
průměrný průtok od průtoku při zapnutí, odmítá nedostatečnou teplotu nebo
dobu a zveřejňuje rozpory znamének a odkazů v původních zdrojích.

Do `value.calculation.heating_supply` ve skupině `heating` lze vložit
1–20 zdrojů vyhrazených pro vytápění; jejich ID musejí přesně odpovídat
doloženému `value.generators`. Každý má vlastní `source_basis`, druh,
energonositel, účinnost/COP a její základ, dostupný výkon (doložená konstanta
nebo 8760 hodin), pomocný příkon a výslovný provozní režim. Nezaměňuj
jmenovitý výkon za dostupný výkon při skutečných teplotách. `dispatch`
je `priority` nebo `parallel`; `common_auxiliary_basis` musí potvrdit,
že společný pomocný příkon vytápění patří jen rozvodu, aby se neopakovala
čerpadla zdrojů. Samostatná účinnost zdrojů se nikdy neprůměruje.
Nedostatek výkonu výpočet zablokuje. Sdílený výkon vytápění/TV a podrobné
metody zařízení tím nejsou implementované. Výchozí stav zachová celou
soustavu v JSON, PDF i replay; pracovní alternativy ji výslovně nahrazují
jedním plynovým kotlem nebo čerpadlem.

`run_penb_reference_tests.heating_circuit_comparison` porovnává všech
2850 uložených intervalů veřejného vzoru EPB: fyzikální výpočet má 2837 shod
a 13 viditelných rozdílů, samostatná reprodukce iterací zdroje shoduje všech
2850 teplot. Změny vstupu pod dokumentovanou výchozí mezí Excelu 0,001
předpovídají právě těchto 13 použití vstupu předchozí hodiny, bez čtení
očekávaných teplot. Výroba tepla v enginu musí stále použít aktuální vstup;
reprodukce chyby zdroje není normová fyzika ani validace celého PENB.


### Zemina a suterény (0.8.20)

`calculate_penb_ground_basement` přijímá `normative_ground_basement`
z `get_penb_schema`: skutečnou hloubku, plochu a exponovaný obvod,
odpory podlahy a stěny s filmy, vlastnosti zeminy a roční teplotní statistiky
s původem. Rozlišuje vytápěnou, nevytápěnou a částečně vytápěnou větev;
u nevytápěné části vyžaduje strop, nadzemní stěnu a větrání, podíl plochy
se nikdy nehádá. Vrací ustálené i periodické koeficienty a měsíční toky.
Sedm veřejných cílů BBA pro U stěny nepředstavuje nezávislou validaci všech
suterénních toků a jejich vícezónová hodinová integrace dosud není hotová.

Pro jednu celou rovnoměrnou desku bez okrajové izolace lze do skupiny
`boundaries.value.calculation.ground_slabs` vložit mapu `zone_id -> ISOSlab`.
Plocha musí přesně souhlasit s geometrickou podlahou, R s doloženou skladbou
a Rsi se skutečným přestupem hodinové soustavy; samostatný obvodový most
musí být nulový, aby se nezapočítal podruhé k plošnému delta-U. Tato vazba
odděluje podlahové vrstvy, 0,5 m zeminy a virtuální vrstvu F.1/F.2;
reference zeminu znovu spočítá a průměrné U nepoužije pevné b=0,5.
Nevytvářej B pro každou místnost jedné desky: příloha E a více zemních zón
zatím vyžadují dokončení enginu, nikoli vymyšlené obvody. Nepřiřazená
pracovní zemina a normový komponent zůstávají viditelně odlišené v PDF.


### Perezův solární komponent (0.8.17)

`calculate_penb_solar_perez` přijímá schéma `solar_perez_component` z
`get_penb_schema`: DHI vodorovně, DNI normálově, souvislou časovou interpretaci
bez letního času, polohu, albedo, orientace a původ vstupu. Konstanta epsilon
je povinná: 1,104 přesně reprodukuje EPB 2019, varianta 1,014 je oddělená
a čeká na kontrolu licencovaného článku. Nezaměň BR českého klimatu za DNI.
Nástroj neořezává záporné zdrojové hodnoty, vykazuje nízké slunce a nenahrazuje
produkční transpozici, stínění ani ověření celého PENB.


### Kotel ze zkušebních bodů (0.8.21)

`calculate_penb_boiler` používá přesné schéma `boiler_component` z
`get_penb_schema`: výkony a účinnosti ze zkoušek, výhřevnost/spalné teplo,
teplotní korekce, pohotovostní ztráty, pomocné příkony a rozdělení vratného
tepla. Pro roční cestu vlož do `heating.value.calculation.heating_supply`
zdroj s `boiler_profile`, `performance: null`, `auxiliary_active_w: 0` a
`auxiliary_operation: boiler_test_point_interpolation`; provozní doby a
teploty jsou explicitní konstanty nebo přesně 8760 hodnot, nikoli odhad
agenta. `recoverable_zone_id` určuje skutečnou přijímající zónu a její zisky
se iterují s tepelným modelem; bez takové zóny musí být prostorové ztráty
výslovně nevyužitelné. Kladná doba bez zatížení znamená horkou pohotovost,
nulová doba vypnutí. Dostupný výkon nesmí překročit výkon násobený dobou;
nedostatečná kapacita se odmítá. Společná elektřina soustavy zůstává pouze
rozvodem a žádná pomocná energie se nepřičte dvakrát. Spotřeba paliva při
nulové potřebě budovy zůstává samostatně vykázanou pohotovostí zdroje,
nevydává se za teplo potřebné konkrétní místnosti.

Šest shod dílčích uložených hodnot veřejného návrhu EPB 2013 se zobrazuje
odděleně v `boiler_component_comparison`; celý příklad má rozporné zatížení
a částečný výkon a nesmí se označit jako přijatá reference celého kotle.
Metoda ze spalin, přímé ohřívače TV, sdílená doba více služeb a úplné české
volby zůstávají nedokončené; použití komponentu neodemyká platný PENB.


### Jedna deska, více místností (0.8.22)

`calculate_penb_ground_allocation` počítá informativní přílohu E ISO 13370:
celou rovnoměrnou desku se skutečnou plochou a exponovaným obvodem a seznam
místností s plochou a zařazením `perimeter` nebo `central`; použij schéma
`normative_ground_allocation`. Vnější periodická složka se přidělí jen
okrajovým místnostem, ustálené toky podle E.1–E.4 a virtuální hranice podle F.
Celková měsíční bilance musí souhlasit s celou deskou, nepřepočítávej B pro
jednotlivé místnosti. Nenulová vnitřní roční amplituda, samostatný obvodový
most a nehomogenní podlaha nejsou v této dílčí metodě podporované.

Pro projekt použij `boundaries.value.calculation.ground_assemblies` jako
mapu `assembly_id -> Allocation`, nikoli zároveň `ground_slabs`. Jediné
společné vymezení musí přesně pokrýt všechny zóny zemních kontaktů a každá
zóna mít jednu vodorovnou podlahu; adaptér kontroluje plochy, společný odpor
a okrajové zařazení podle vnějších stěn a výplní, včetně úplně prosklené
fasády. Vnější obvod dodá doložený podklad, nikdy součet obvodů pokojů.
Všechny kopie desky v hodinovém vstupu musí být stejné, reference se celá
přepočítá a případné různé referenční podlahové odpory se nevyřeší průměrem.
V PDF rozlišuj předepsané měsíční hraniční toky od skutečných výsledků
hodinového modelu. Algebraické a bilanční kontroly nenahrazují nezávislou
validaci celého ročního případu a českého PENB.


### Výslovné vytápěcí rozvody (0.8.23)

`calculate_penb_heating_distribution` používá `heating_distribution_component`
z `get_penb_schema`. Zadej teplo do sdílení, přívod/zpátečku, dostupnou dobu,
úseky potrubí s doloženou délkou a lineárním U a čerpadlo s návrhovým
elektrickým příkonem, průtokem, tlakem a doloženými činiteli řízení. Úseky mají
buď okolní zónu, nebo explicitní teplotu; využitelné ztráty vždy potřebují
konkrétní přijímající zónu. Nulové teplo při `declared_schedule` může znamenat
horký rozvod; `when_emitter_heat_required` jej vypíná mimo potřebu sdílení.
Překročený průtok, chladnější potrubí a přebytek tepla vyžadující akumulaci
se odmítají, neřeší se oříznutím hodnot.

Roční okruhy patří do `heating.value.calculation.heating_circuits` a právě
jednou pokrývají všechna ID vytápěných zón; teploty a doby jsou konstanty
nebo 8760 hodnot. Nastav `heating.distribution_efficiency: 1`,
`recoverable_distribution_fraction: 0`, `auxiliary_active_w: 0`, aby se
potrubí a čerpadla nezapočítala dvakrát; účinnost sdílení zůstává samostatná.
Prostorové ztráty se iterují s tepelnou bilancí; teplo čerpadla do vody se
od požadavku na zdroj odečítá jednou. Výměna zdroje musí tepelnou bilanci
znovu řešit, protože může změnit vratné teplo do místností.

`distribution_component_comparison` obsahuje deset shod vybraných uložených
hodnot návrhu EPB2014; celý sešit má chybné odkazy a jednotky a není přijatý.
Norma EN15316-3 není v dostupném sponzorovaném seznamu, její konečné metody
a české volby tedy nejsou tímto výpočtem potvrzené, stejně jako TV a chlazení.
Autorské připomínky EPB2022 ke zkouškám ISO a průvodce2026 jsou samostatným
zdrojovým auditem, nikoli oficiálním korigendem nebo oprávněním přepisovat
očekávané výsledky, tolerance či ladit uzlové kapacity na uložené cíle.

Pro iterovanou vazbu využitelných ztrát a místností preferuj při doloženém
jmenovitém příkonu sdílení `operation_mode: load_proportional_runtime` a
`nominal_emitter_input_kw`: skutečná doba je Q/Pn, omezená dostupnou dobou.
Nevymýšlej Pn z maxima ročního výsledku; patří do podkladů. To umožní
spojitý přechod k nulové potřebě. Režim přepínání celé hodiny může u malých
potřeb v iteraci kmitat; neustálený výpočet se odmítá a jeho zbytky se
nevydávají za uzavřený model. Při jiném režimu se Pn nevyužívá a nezadává.


## Obecný PENB z podkladů libovolné budovy (0.8.15)

PENB je obecný modul, nikoli recept pro první testovací dům. Neodvozuj použití
budovy z názvů místností, nepřebírej parametry jiné budovy a neparsuj čísla FVE
pomocí zvláštního pravidla pro dřívější vzorek. Potřebné podklady uživatel dodá,
nebo si agent vyžádá konkrétní chybějící informaci po prohlédnutí souborů.

1. Načti `get_penb_workflow_schema` a `get_penb_workflow(project_id)`.
   `building_inputs` je stav podkladů této budovy; `engine` je stav implementace
   a validace softwaru. Úplné podklady neoznačuj za chybějící kvůli nehotové metodě.
2. Použij stávajících 20 skupin `record_penb_inputs`; zdroj, stránku, metodu,
   nejistotu a dostupnost zachovej. Číselné výpočtové parametry zapisuj do
   `value.calculation` ve skupině předepsané `fields_by_group`; jsou svázané
   s původem a otiskem téže evidence. Není to nová sada formulářů pro uživatele.
3. `missing_parameters` uvádí přesné cesty; nejdříve je vytěž z dostupných
   dokumentů, pak polož nejvýše tři související otázky. Neznámé není nula.
   Výslovně doložená absence systému odstraní potřebu jeho nepoužitých parametrů.
   `conflicts` vyřeš, nepřepisuj je poslední zadanou hodnotou. Nedostupné podklady
   nevyžaduj stále znovu; případnou náhradní normovou metodu musíš doložit.
4. Samostatně zkontroluj `engine.unsupported_inputs`; nepodporované klima nebo
   profil se nenahradí vestavěnou sadou. Adaptér nyní používá sedm základních
   konstrukčních kategorií a jeden souhrnný zdroj; požaduje jen konstrukce
   skutečných ploch, nikoli automaticky půdu či dveře, které v modelu nejsou; heterogenní přiřazení ploch,
   souběh více zdrojů, latentní úpravy a jiné OZE vyžadují další implementaci,
   i když všechny podklady existují. Nezamlčuj tato omezení ani neprůměruj vstupy.
5. Při `calculation.ready_for_working_preview=true` zavolej
   `preview_penb_working_calculation` bez configuration; sestaví přesné zadání
   z aktuálních doložených vstupů. Prázdné zadání se už nedoplní provozními U,
   obytným profilem, plynovým kotlem ani hodnotami prvního testovacího domu.
   Explicitní configuration zůstává oddělenou cestou výzkumného pracovního běhu;
   nahrání JSON nepotvrzuje úplnost ani normovou správnost podkladů.
6. Úplnost podkladů, pracovní výpočet a úplně validovaný nepodepsaný PENB jsou
   oddělené stavy. Vývojové testy, reprodukce a nezávislé normové reference také
   nerozlišuj jen jedním zeleným příznakem. Zbývající metody jsou úkol vývoje,
   nikoli opakovaný požadavek na dokumenty konkrétní lokality.


## Pracovní dokončení PENB v dostupném rozsahu

Pro celý skutečný model použij postup `rebuild-local` „Celý pracovní výpočet
skutečné budovy do PDF“: get_penb_working_schema → preview_penb_working_calculation
→ run_penb_working_calculation → get_job. Zkontroluj pracovní odhady, zóny, bilance,
PDF, citlivost a replay ZIP; nedostatek plných norem tento výzkumný průchod
neblokuje. Každé neověření vysvětli jednou větou s důvodem, výsledky nepovyšuj
na platný PENB, nevymýšlej podpis ani ENEX a neúplnou geometrii nenahrazuj příkladem.

## Převzetí úplného nepodepsaného dokumentu pro konkrétní zadání

Stejná cesta nyní rozlišuje pracovní návrh a dokončený nepodepsaný dokument
podle `result.case_readiness`, nikoli podle názvu PDF nebo úspěšného konce jobu.
Použij aktuální schéma; nepřebírej příznak přijetí z jiného projektu či běhu.

1. Dolož skutečnou užitnou plochu z polygonů a případných otvorů zvlášť od
   vnější energeticky vztažné plochy. Pro vnější plochu zaznamenej zdrojový
   fakt `external_energy_reference_area_m2`, jednotku `m2`, rozsah
   `whole_building` a přesnou cestu do `reference_area.value.value_m2`.
   Cílová cesta faktu obsahuje skutečný index `/penb/inputs/{i}/value/value_m2`;
   ověř její skutečný stav po uložení. Samotná shoda dvou čísel není důkaz
   použití správné plochy. Vnější plocha se může od součtu ploch místností lišit.
2. U doloženého společného konstantního sezonního plynového zdroje H/TV
   načti ze schématu `shared_constant_gas_evidence` a ulož fyzické podklady
   v `heating.value.calculation`. Evidence obsahuje účinnosti, jejich
   použitelnost, základ výhřevnosti, teploty a ztráty TV, časové základy
   provozních středních příkonů a zdroje jednotlivých údajů. Není to souhlas
   agenta s metodou a neodemyká více zdrojů, podrobný kotel, TČ, chlazení,
   mechanické větrání ani využitelné ztráty do místností.
3. Pro hodinové osvětlení zvol doložené nepoužití denního světla (`D=0`,
   `F_D=1`), nebo výše popsaný import hodinových FDS/FDC se samostatnými
   časy svícení. Skutečnou budovu s denním světlem nepřepisuj na nulu.
   Kladné D v metodě deficitu vnitřních lx zůstává podmíněnou softwarovou
   aproximací; shoda s výrobcem sama neprokazuje její normový vztah.
4. Zajisti části A až J včetně údajů zařízení, doporučení a posouzení
   alternativ. Pro bilanci E použij explicitní další roční přepočet bez
   interiérových zisků; denní rozdělení využitých zisků je označená orientační
   konvence podle aktuálního vysvětlení DEKSOFT EVO2. Chybějící podklady se
   nenahrazují fiktivní technickou neproveditelností alternativ.
5. Proveď preview bez `configuration` a následný
   `run_penb_working_calculation` rovněž bez `configuration`, se stejnou
   revizí a otiskem preview. Tím se zadání znovu sestaví z aktuálních
   podkladů; explicitní JSON je oddělená výzkumná cesta. Po dokončení přečti
   `case_readiness.blockers`, `document_status`, části protokolu a skutečný
   PDF receipt. Stav `complete_unsigned_penb_ready_for_specialist` je
   přejímka pouze tohoto zadání a jeho skutečně použitých metod.
6. Stáhni PDF a replay ZIP, prohlédni všechny stránky a ověř skutečnou
   reprodukci s odpovídajícím runtime. Část K ponech prázdnou; podpis ani
   evidenční číslo nevymýšlej. Lokální návrh exportu ENEX a jeho dosud neověřené XSD
   nejsou důvodem odmítnout hotové výpočtové části, ale neprokazují úřední import.

Pokud je některá použitá metoda neověřená, dokument zůstává pracovním
návrhem a každá položka musí mít konkrétní důvod a další krok. Testovací
syntetická budova nesmí nahradit nemodelované části skutečné budovy.


## Hodinová zemina: normový výpočet a diagnostika konvence výrobce

Před porovnáním odděl fyzické Rf konstrukce, efektivní odpor z rovnice 20,
skutečný uzlový Rc, virtuální odpor F.1 a použitý vnitřní povrchový odpor.
ISO 13370 používá v F.1/20 statické Rsi podle ISO 6946; hodinový řešič má
vlastní součinitele konvekce a sálání. Jeden údaj nesmí tiše přepsat druhý.
Ve výstupu mají být oba odpory konstrukce a skutečná zvolená mapa.

U suterénu ověř samostatně půdorysnou plochu, plochu podzemních stěn,
obvod a hloubku. Součinitel celého suterénu nemůžeš bez doložené transformace
přidělit každému prvku zvlášť. Statická rovnice 16 zahrnuje násobitel vazby
na podlahu; shoda s výrobcem sama neopravňuje tento člen vypustit z normového
výpočtu. Chybějící normový rozsah neřeš kalibrací teploty zeminy.

Nulové měsíční periodické koeficienty ještě neznamenají konstantní virtuální
teplotu: F.2 závisí také na použitých měsíčních a ročních vnitřních teplotách.
Zachovej jejich původ a rozliš skutečné měření, zadaný profil a předzpracování
výrobce. Referenční teplotu zeminy nesmíš doplnit číslem odvozeným tak, aby
vyšel požadovaný roční součet.

Při diagnostice doložené konvence DEKSOFT 8.1.4 lze v tomto vývojovém
checkoutu použít samostatný CLI
`artifacts/penb-closure-2026-10-26/ground/reusable/ground_diagnostic.py`.
Nejprve ověř jeho existenci a `--help`, pak použij výslovné `prepare` s profilem
`deksoft-8.1.4-heated-basement-periodic-off`, přečti zmrazený kontrakt a teprve
potom proveď `run`. Příkazy a skutečný podporovaný rozsah jsou v sousedním
README. Návod nevytváří novou MCP operaci a adaptér není výchozí metodou PENB.

Předání musí rozlišit: opravený normový operand, shodu diagnostického
výpočetního mechanismu a přijetí celé normové metody. Profil výrobce
neopravňuje `can_issue`, specialistův podpis ani automatické přijetí jiné
budovy. Před označením pluginového průchodu za otestovaný musí být skutečně
spuštěna právě použitá cesta; kontrola `prepare` není roční výpočet.

## Výběr metody sdílení tepla

Při zadání `heating.value.calculation` zvol pouze jednu doloženou cestu;
hodinovou nebo měsíční podrobnou `heating_emission` nekombinuj s
`heating_emission_factor`. Dostupný rozsah a zdrojové položky vždy ověř
v aktuálním `get_penb_pipeline_schema`.

- Podrobná hodinová `CSN-EN15316-2:2018-project-hourly-heating-v1`
  zachovává dva skutečné M2 výpočty ve svém ověřeném teplotním rozsahu;
  původní souhrnná účinnost sdílení je při této náhradě neutrální 1,
  nikoli předstíraná vlastnost zařízení. Teplé hodiny, jmenovité omezení
  výkonu ani singularitu rovnice nelze obejít oříznutím či absolutní hodnotou.
- Výslovná měsíční `CSN-EN15316-2:2018-project-monthly-heating-v1`
  používá původní hodinový M2 a samostatné měsíční vztahy pro zvolenou
  lineární soustavu s konstantním plynovým zdrojem; není hodinovou
  náhradní teplotou. Její omezení bez FVE, chlazení, vlhkosti, pomocných
  příkonů a vraceného tepla se nesmí odstranit pouhým přerozdělením součtů.
- `heating_emission_factor` s metodou
  `CSN730331-1:2020-A24-wet-floor-reference-room-v1` má doloženou mokrou
  teplovodní podlahu řízenou referenční místností, účinnost 0,83 a vlastní
  `source_basis`, `selection_basis`, `served_zone_ids`,
  `emitter=wet_hydronic_floor`, `controller=reference_room`.
  V podporované jednoduché plynové kompozici zachovává původní hodinovou
  potřebu včetně FVE. Nevol ji pro neznámé řízení, suchou podlahu nebo jen
  podle názvu budovy. Původní souhrnné `eta_em` musí odpovídat 0,83.

Tato tabulková větev podporuje také vybrané propojení s homogenním
předehřívacím zásobníkem MethodB: připrav samostatný zdroj vytápění a
zbytkové TV, dolož přiřazení zásobníku do skutečné vytápěné zóny a ověř
čerstvou přejímku `CSN730331_A24_wet_floor_current_MethodB_store_signed_room_composition`.
Roční iterace smí změnit jen doložený tok zásobníku do místnosti a odpovídající
konvektivní/sálavé rozdělení, včetně záporných hodin; geometrie a požadované
teploty zůstávají zdrojové. Reference mají vlastní předepsané soustavy a
nepřebírají skutečný zásobník. Toto propojení samo nepřijímá solární metodu
více zón ani libovolný společný kotel H/TV s novými pomocnými kalendáři;
jejich aktuální blokace musí zůstat viditelné.

Obě reference zachovávají předepsané sdílení 0,88 a původní požadované
teploty; skutečný typ podlahy není důkazem vlastnosti reference. Po výpočtu
načti `verification_scope.heating_emission_acceptance` nebo
`heating_emission_factor_acceptance` a všechny blokace zadání; přijetí
zvolené komponenty nepřebírá odpovědnost za ostatní metody PENB.

