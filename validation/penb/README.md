## Aktuální důkazy a jejich rozsah – 25. 10. 2026

Šest současných ISO případů 600/640/900/940/600FF/900FF bylo skutečně
spočteno také připnutým řešičem pyBuildingEnergy 2.1.0: [původní důkaz](../../artifacts/penb-940-hourly-2026-10-22/verified-hourly-evidence.json)
pokrývá 52 560 hodin. Zdroj se do produkce nekopíroval; byl přímo importován
v odděleném prostředí s výslovnými vstupními adaptéry. Přepis vstupů,
následný výpočet toků a předchozí stav první akumulační hodiny jsou sdílené,
takže numerická shoda není nezávislým ověřením celého zadání ani normovou přejímkou.

[Nový vlastní běh 25. 10.](../../artifacts/penb-delivery-2026-10-25/thermal/iso-six-fresh/verification.json)
s produkčním jádrem a samostatným redukovaným řešičem zachoval **25/340 shod
s tištěnou přesností a 315 popisných odchylek**. Nejde o 315 samostatných
prokázaných chyb; původní cíle a tolerance zůstaly zachované. Tento nový běh
znovu nespouštěl pyBuildingEnergy. Všech šest případů má nadále stav nepřijato.

[Izolovaný suterén](../../artifacts/penb-basement-three-way-2026-10-23/verification.json)
má shodný stacionární součinitel, ale neuzavřený hodinový převod odporů,
virtuálních vrstev a okrajových teplot. [Čerstvé analytické a numerické kontroly](../../artifacts/penb-delivery-2026-10-25/thermal/report.json)
tuto metodickou mezeru nezaměňují za přijetí fyzické sítě. Níže uvedené starší
součty patří vždy k datu a rozsahu příslušného archivu.

## Archiv přejímky – 0.8.26, 19. 10. 2026

Výchozí `backend.penb_validation.run`, API, web a plugin spouštějí pouze
současné doložené komponenty; normativní přejímku nelze zaměnit s reprodukcí.
Tehdejší sada měla **183 porovnání, 180 shod a tři striktní neshody**;
šest povinných hodinových případů je nadále nepřijatých a blokuje celý PENB.
MPO2014, návrhy2013/2014/2015 a neuzavřené reprodukce EPB se nespouštějí.
Deset platných vydání, nové veřejné příklady 2026, původ a konkrétní omezení
jsou v [nové dokumentaci](current-2026-10-19/README.md) a
[současném reportu](../../artifacts/penb-current-validation/verification.html).
Starší sady níže jsou archiv; jejich součty nejsou aktuální přejímací důkaz.

## Archiv veřejných realistických zadání – 19. 10. 2026

Samostatná [sada veřejných případů](public-cases-2026-10-19/README.md) obsahuje
dva PENB a šest skladeb penzionu z VUT a parametry 13 budov MPO.
Výsledek je **27/41 striktních shod a 14 zachovaných neshod**, všechny slučitelné
s testovanými intervaly tiskové přesnosti; shoda intervalů neprokazuje příčinu.
Samostatných 51 kontrol geometrických součtů MPO prošlo, ale neověřuje výpočetní jádro.
Nejde o dokončený výpočet celého PENB a tato čísla se neslévají s původními
444 referenčními kontrolami; všechny důvody a návrhy řešení jsou v
[novém reportu](../../artifacts/penb-public-validation/verification.html).

## Rozdělení jedné desky mezi místnosti – 0.8.22

Informativní příloha E ISO13370 byla přečtená a vztah E.1 vizuálně ověřený;
13 nových kontrol pokrývá mezní případy, nezávislost na rozdělení místnosti,
měsíční součty, skutečné vazby geometrie a shodu kopie společné desky.
Jde o algebraické a bilanční zkoušky, nikoli publikovaný nezávislý úplný
roční příklad. Třízónový průchod do PDF a přesný izolovaný replay doplňují
regresi implementace; všech 301 testů prošlo, současné doklady jsou v
artifacts/penb-allocation/verification.json.

iso52016-source-issues-2022 obsahuje nezměněné veřejné dokumenty autora
EPB: připomínky2022 k původnímu rozložení kapacity a chybně zkopírovanému
případu900 i průvodce2026 ke změně vstupních kapacit a zisků. Připomínky
výslovně nejsou korigendem ISO; jejich nalezení neznamená přijetí všech
šesti původních zkoušek a zatím nemění očekávání ani tolerance.

## Kotel – oddělené dílčí reference, 0.8.21

boiler-2013 uchovává původní veřejný XLS EPB s hashem a šest samostatných
uložených hodnot, nikoli přijatý příklad celého zdroje: sešit sám hlásí
chybu návrhu a deklarované teplo, zatížení a částečný výkon si odporují.
Normalizátor extract_penb_boiler_reference.py nespouští makra ani solver;
explicitně označuje syntetický vstup Q sestavený jen pro ověření interpolace.
Všech šest veličin souhlasí při absolutní mezi 1e-9, ale starší návrh 2013
nevaliduje celou konečnou normu 2017. Nový veřejný report systems-mfh-2021
obsahuje další výrobkové příklady bez úplných původních výpočtových sešitů.

Samotná metoda ze zkušebních bodů má vybrané články ověřené v čtecím přístupu
ČAS a je propojená s roční bilancí, vratnými ztrátami, PDF a přesným replay.
Prošlo 287 odlišných testů; výsledky a neověřené části jsou v
artifacts/penb-boiler/verification.json, finální pětice archivovaných
ročních případů v artifacts/penb-boiler-reviewed-final. Úplný PENB se tím
neoznačuje za dokončený ani normově validovaný.

## Deska, suterény a uložené iterace – 0.8.20

Fyzikální výpočet okruhu má stále 2837/2850 přísných shod a třináct
viditelných rozdílů; samostatná reprodukce iteračního chování zdroje má
2850/2850 shod bez změny vstupů, očekávání nebo meze 1e-9 K.
Zapnuté iterace jsou uložené v původním sešitu, výchozí mez 0,001 má zdroj
v dokumentaci Microsoftu a dotčené intervaly se předpovídají jen ze vstupů.
Tato reprodukce není fyzikálním algoritmem výroby tepla ani emulátorem Excelu.

ground-basement-bba-2025 obsahuje neměněný veřejný certifikát a vlastní
číselný přepis sedmi maximálních zaokrouhlených U stěny; všechny souhlasí
v publikované přesnosti, jeden nezaokrouhlený výsledek mírně překračuje cíl.
Ostatní syntetické parametry jsou výslovně označené a nemohou ovlivnit
ověřovanou veličinu; plné periodické toky suterénu se tím neověřují.
Vládní historické tabulky v ground-scotland-2005 nebyly přijaty jako přesná
reference, protože neuvádějí všechny původní okrajové podmínky.

Celá rovnoměrná deska jedné zóny prošla ročním pracovním převodem do PDF
i samostatným přepočtem; samostatný komponent navíc rozlišuje vytápěný,
nevytápěný a částečně vytápěný suterén včetně periodických složek H.7/H.8.
274 testů prošlo, aktuální doklady jsou v artifacts/penb-convergence;
šest případů původního ISO a úplný český PENB zůstávají neuzavřené.

## Soustavy 2021 – stav 19. 10. 2026, plugin 0.8.19

Oficiální původní soubor je v systems-2021/original.xlsm s hashem v source.json;
makra nebyla spuštěná a chráněné normy ani originál nejsou distribuované v pluginu.
extract_penb_system_references.py čte uložená čísla a odděluje normalizované
vstupy od očekávaných teplot, včetně výslovného označení prázdných potřeb,
které číselný přenos původního VBA chápal jako nulu.

Z 2850 porovnaných intervalů prvního směšovaného ON/OFF okruhu má 2422
kladnou potřebu; 2837 intervalů se shoduje, 13 má rozdíl do 0,00242 K.
heating_circuit_comparison je samostatná nepřijatá diagnostika bez změny
původních 444 kontrol a bez vydávání úplné metody za validovanou.
Referenční teploty, vstupy ani aritmetické meze se k odstranění odchylek nemění.

264 implementačních testů prošlo; tři roční pracovní výpočty a všechny jejich
varianty se přesně přepočítaly z odděleného enginu, všech 33 stran PDF je
vizuálně pokryto a deset skutečných volání pluginu 0.8.19 prošlo.
Doklady jsou v artifacts/penb-systems-reviewed; úplný český PENB zůstává nehotový.

# Aktuální kontrola 19. 10. 2026

Původní sada: 407/410 přísných shod; 59 hodinových neshod EPB odstranila
zdrojově doložená reprodukce Single doplňku vnitřních zisků, nikoli změna
očekávání nebo tolerancí. Dvě zaokrouhlené sumy MPO a jeden předčasně
zaokrouhlený irský příklad zůstávají jako tři vysvětlené striktní neshody.
Společný intervalový svědek MPO není rekonstruovaným původním vstupem.
Přesná kompatibilita je oddělená od konzervativní aritmetiky budovy.

Perezova složka přidává 34 kontrol maximálních odchylek přes dva roky
(2 × 8760 hodin × osm celkových a osm difuzních ozáření a sluneční výška);
originály jsou neměněné, vstupy a očekávání jsou v oddělených gzip souborech,
VBA ani vzorce Excelu se nespouštějí. Konstanta EPB 1,104 je výslovně odlišena
od varianty 1,014 z primární publikace; úplná normová kontrola a začlenění
do českého projektu tím nejsou dokončené.

Následující části jsou historický vývoj, nikoli aktuální souhrn.

# Normové referenční výpočty

Stav 18. 10. 2026. Výpočty nevolají EnergyPlus. Tato složka je lokální výzkumná
validační sada, není součást distribuce pluginu a nedokládá úplný platný PENB.

## Opakování

Výzkumná větev EPB přidaná 18. 10. 2026:

- `.venv/bin/python scripts/extract_epb_research.py` získá ze stejného připnutého
  originálu vstupy SFHn a zvlášť očekávání pro zeminu a roční hodinový dům.
  Zdrojové sešity se nemění, Excel ani VBA se nespouštějí.
- Web **05 PENB → Výzkumný výpočet a teplotní útlum** nebo MCP
  `get_epb_research_workbench` / `run_epb_research` spustí výchozí stav i variantu.
  Normy ani úplné normové zadání nejsou podmínkou tohoto výzkumného běhu.
- Podporována je jedna citelná zóna, deska na zemině a vnitřní hmota PART.
  Příklady mají vlastní geometrii a klima, nejsou modelem vybraného projektu.
  Vlastní zadání lze předat jako JSON; automatický převod celého projektu,
  suterény, soustavy, TUV a FVE nejsou součástí této větve. Propojené místnosti
  nyní podporuje níže popsané samostatné výzkumné rozšíření.
- Export obsahuje přesné vstupy, obě varianty, všechny hodinové výkony a tři
  teploty, měsíce, report, odchylky od nezávislé reference a hashe.
  `.venv/bin/python scripts/replay_epb_research.py <replay.zip>` zkontroluje
  soubory, verzi jádra a skutečně přepočte obě varianty, všech 8760 hodin.
  Zopakovatelnost vlastního běhu není nezávislá validace.
- Aktuální referenční součet: **10 skupin, 398 kontrol, 337 shod a 61 neshod**.
  Nová deska SFHn má všech **106 shod**; roční příklad přidává 30 přísných
  kontrol (14 shod / 16 neshod). Rozdíl ročního tepla je +0,0000526265 kWh,
  chladu −0,0000236767 kWh a maximální hodinový rozdíl výkonu 0,000193263 W.
  Kritéria a očekávání nebyla upravena pro dosažení shody.
- Calc_GrFl!D7 odkazuje na prázdné Input_GrFl!D28. Tato reprodukce má explicitní
  nulový operand, kontrola proti normě zůstává otevřená. Virtuální teplota
  podloží není měřená teplota půdy. U útlumu se mění harmonika pouze při shodě
  konvence návrhových teplot s příkladem EPB; jinak je nutné nové zadání zeminy.
- Plugin 0.8.5 obsahuje čtyři nové nástroje, nikoli chráněné originály sešitů.
  Normové přijetí vstupů, schválení geometrie a úplný PENB se během nemění.

### Společné příčky a nevytápěná místnost, plugin 0.8.6

- `scripts/fetch_penb_references.py` nyní ověří také originál multizone.zip,
  SHA256 `315134fb71634048484c17c3ff8f13d27660ed2a2d4255cee17c80ba02dc159b`.
  `.venv-penb/bin/python scripts/extract_epb_multizone.py` získá skutečné
  plochy, konstrukce, počasí a řízení ze tří MZ2 sešitů. Ověří protější PART
  a uloží je jako dvě fyzické příčky. Žádné výsledkové teploty sousedů se
  nepřenášejí jako vstup do nového řešiče; očekávání jsou v odděleném souboru.
- `backend/epb_building.py` řeší jednu společnou soustavu 2–20 zón do 600 uzlů;
  sdílená kapacita není duplikovaná. Uzavření matice, celé energie i každé
  příčky má stále limit 0,0001 W. To je numerická kontrola, nikoli mez normové
  zkoušky. Příčka má oba toky, uloženou energii a rozdělené sálavé zisky.
- MuZo **není přesná referenční zkouška tohoto algoritmu**: autorův postup
  opakuje celé roky s operativní teplotou souseda a kritériem měsíční RMS
  0,1 K. Průvodce na str. 13–16 výslovně upozorňuje na volné kritérium.
  Rozdíly nového řešiče jsou diagnostika, nikoli dodatečně zelené kontroly.
  Z1: −88,659549 kWh tepla, +103,248018 kWh chladu; všechny teplotní rozdíly
  i ostatní zóny jsou ve výsledku, reportu a webovém rozbalovacím přehledu.
- Nezávislá analytická redukce dvou zón dává 220 W / 140 W; kontrolují se
  všechny hodiny. Nových 17 testů zahrnuje i nevytápěnou zónu, současné
  vytápění a chlazení, nedostatečný výkon, akumulaci, sálavé zisky, obrácení
  příčky a mez téměř nulového kontaktu vůči dřívějšímu solveru zeminy.
  Tyto analytické testy nepřičítáme k 398 nezávislým MPO/EPB kontrolám.
- MCP `calculate_epb_research_building(case_file)` čte zvolený JSON/JSON.gz;
  `run_epb_research(case_id=MuZo)` provede obě varianty a vytvoří CSV po zónách
  a partitions.csv. Replay ověří všech 8760 hodin každé zóny i oba stavy a
  všechny toky/akumulaci příček. Jednozónové exporty dál fungují.
- Zbývá normové vícezónové ověření, převod skutečné geometrie, české
  klima/profily, proudění vzduchu, latentní potřeby, úplné soustavy a PENB.

1. `.venv/bin/python scripts/fetch_penb_references.py` – přesné veřejné originály,
   TLS, SHA256, při změně souboru chyba místo tichého převzetí nové verze.
2. `.venv/bin/python scripts/extract_penb_references.py` – znovu získá vstupy a
   nezávislé reference z původních souborů. Potřebuje PyMuPDF a openpyxl. Excel
   ani VBA se nespouštějí, ochrany se neodstraňují, originály se neupravují.
3. `.venv/bin/python scripts/extract_penb_hourly_references.py` – ze stejného
   originálu odděleně získá hodinové vstupy a nezávislé výstupy BEST600/940.
   Zůstává přísná reprodukce i označení anomálií; makra se nespouštějí.
4. `.venv/bin/python scripts/validate_penb.py` – přepočet; JSON/HTML v
   `artifacts/penb-validation/`. Při neshodě nebo chybějícím podkladu návratový kód 1.
5. `.venv/bin/python -m pytest -q tests/test_penb_hourly.py tests/test_penb_normative.py tests/test_penb.py`
   kontroluje i smlouvy API a nezamaskované chyby. Úspěšný pytest není zelený
   protokol referencí; obsahuje i test, že nevyřešené numerické neshody zůstanou viditelné.

## Zdroje a rozsah

- **MPO/EFEKT/ČVUT, 2014**, PDF SHA256
  `2459d1601d217b7af6ff3488fc09dfebabea16565089777b02b9fe61dc829070`.
  [Originál](https://efekt.gov.cz/upload/7799f3fd595eeee1fa66875530f33e8a/ef13_3130_new_web_cvut_projekt-zprava_celek_v0.pdf)
  obsahuje 24 testů starší 78/2013, TNI 73 0331 a ISO 13790. Str. 36–41 jsou
  vstupy testů 01–03; str. 91–98 očekávané výstupy; str. 163–166 tolerance 0 %.
  Neověřujeme všech 24 případů. Případy 01–03 zde ověřují jen komponenty;
  zaokrouhlená potřeba tepla/chladu je jejich vstup, nikoli výstup našeho jádra.
  Studená voda 10 °C a kapacita vody 4180 J/(kg K) jsou explicitní doplňující
  inženýrské vstupy, na citovaných vstupních stranách nejsou uvedené. Národní
  normový výběr těchto hodnot tímto není ověřen.
- **EPB Center 3.00, 16. 2. 2026**, balíček SHA256
  `53563bf1fe4b5dbf9cff59768532ff6edafd49598361d994f859e41a1d2edb8e`.
  [Zdroj a podmínky](https://epb.center/document/demo-en-iso-52016-1/).
  BEST600 a BEST940: 12 měsíců tepelné bilance ISO 52016-1 §6.6 včetně Htr,
  Hve, kapacity, solárních zisků, vyzařování, využitelnosti a roční potřeby.
  BEST940 zahrnuje opakovaný noční útlum. Vstupy čteme z Input_z, Input_t a
  ClimDat_m; očekávání samostatně z Calc_H_m. U dopočítáváme z odporu a
  přestupových součinitelů, solární aperturu a vyzařování z optických vstupů.
  Měsíční porovnání není hodinové ověření. Kritérium 1e-10 relativně / 1e-7 absolutně
  je naše numerická reprodukce, nikoli tolerance předepsaná ISO. Sešity mají
  **CC BY-NC-ND 4.0**; uchováváme originály nezměněné pro lokální nekomerční
  výzkumný test. Nešířit pozměněné sešity ani je balit do komerčního pluginu.
  Samy podle autora nenahrazují normy a nejsou kompletní výpočet PENB.
- **MPO 2022**, [doporučení a přílohy](https://mpo.gov.cz/cz/energetika/energeticka-ucinnost/prohlaseni-k-vyuzivani-hodinovych-klimatickych-dat-pri-vypoctu-energeticke-narocnosti-budov--270834/).
  Uchované hodinové klima CSV a dva soubory profilů; metadata `.source.json`.
  Parser ověřuje SHA256, sloupce a souvislých 8760 hodin v UTC+1 bez DST.
  GR/DR/BR jsou horizontální záření. Profily zatím nejsou namapované na solver.
  Tato sada nenahrazuje původní měsíční TNI klima historické validace.
- **264/2020 Sb. ve znění 222/2024**, [přílohy 1–3](https://www.zakonyprolidi.cz/cs/2020-264).
  Samostatné testy faktorů skutečné/referenční budovy a hranic tříd. Nejedná
  se o kontrolu úplného českého referenčního modelu nebo národních voleb norem.

## Historický výsledek před rozšířením SFHn (17. 10. 2026)

Osm skupin, 262 přísných číselných kontrol: 217 shod a 45 neshod.
Původních 202 měsíčních/komponentových kontrol má nadále 200 shod a dvě neshody;
60 nových hodinových kontrol přidalo 17 shod a 43 přísných numerických neshod.
Ty se nesmí zaměnit s chybami v řádu kWh v historickém součtu ani zatajit. MPO 01–02
v testovaném dílčím rozsahu prošly; oba měsíční příklady EPB prošly; veřejné
české faktory/třídy prošly. U MPO 03 jsou součty 86 714,079 vs 86 713 kWh
dodané energie a 102 009,192 vs 102 008 kWh neobnovitelné primární energie.
Zaokrouhlení publikovaných potřeb tepla/chladu je s těmito součty intervalově
slučitelné. Neznáme však původní nezaokrouhlené mezivýsledky; tyto kontroly
proto **zůstávají nevyřešené**, tolerance ani očekávání se neposouvají.

Hodinové příklady: z Input_z se přebírají odpory, filmy, kapacity a optika;
ClimDat_t a Input_t mají různé posuny řádků a jsou explicitně spárované.
Očekávání je zvlášť v Output_t AD:AG a Output_m Z:AA. Porovnání zahrnuje
všech 8760 hodin výkonu, operativní, vzduchové a radiační teploty, všechny
měsíce a dva roční součty. Deklarované výzkumné kritérium 1e-6 kWh, 1e-5 W
a 1e-7 K není tolerancí předepsanou ISO/MPO. Očekávání ani kritéria nebyla
přepsána podle výsledku. Roční odchylky BEST600 činí +0,000023315 kWh tepla
a −0,000021277 kWh chladu, BEST940 +0,000010836 a −0,000028066 kWh.
Maximální hodinová odchylka výkonu je 0,000041135 W a teploty pod 0,000000062 K.
Původní VBA má některé podíly typu Single; čtení deklarací bez spuštění maker
tuto skutečnost potvrdilo, celý původ rozdílů však dosud nebyl prokázán.
Záporné NV/WV ozáření v 10 hodinách (20 hodnot) původního sešitu zůstává pro
reprodukční test zachované s explicitní výzkumnou politikou. Běžný vstup
záporné ozáření odmítá. Tyto zdrojové anomálie se nevydávají za ověřené klima PENB.
Vlastní řešič navíc kontroluje uzavřenost matice a samostatně celkovou fyzikální
bilanci (vnější toky, výkon, zisky, změna energie vzduchu i všech uzlů).

České komponenty přílohy 1 se testují syntetickými analytickými příklady podle
zveřejněných vzorců/tabulek (účel klasifikace vs požadavek, e1, minimum toku
podlahou, interpolace snížení primární energie a vážení plochami, příkon
ventilátoru). Syntetické hodnoty UN nejsou přepisem nepřístupné normové tabulky.
Nejde o celý publikovaný referenční model MPO.

Na veřejných souborech profilů MPO bylo zjištěno důležité riziko mapování:
Obyt2-profil má uvnitř profil č. 1 (rodinný dům), zatímco samostatný kalendář
má u sloupce č. 1 bytový dům. Obyt1-profil má č. 2 a bytový dům. Příloha 2 PDF
na str. 1 potvrzuje rodinný dům č. 1. Budoucí parser musí párovat podle obsahu
a ověřit kalendáře, nikoli slepě spojit číselná ID. Zdroj:
https://mpo.gov.cz/assets/cz/energetika/energeticka-ucinnost/2022/11/Priloha2.pdf

Chybí úplný český PENB: hodinová vazba systémů/zón, ISO 13370, nevytápěné a propojené
zóny, kombinované režimy, podrobné soustavy a OZE, referenční budova, národní
volby a vydání norem, úplný protokol a ENEX. Samostatný hodinový citelný modul také
není celá současná hodnocená a referenční budova s FVE. `full_czech_penb_validated=false` a
`can_issue=false` zůstávají povinnou součástí výsledků.

## Výslovné vytápěcí rozvody a autorské rozpory ISO – 0.8.23

`distribution-2014/original.xlsm` je původní veřejný návrh EPB ze 7.2.2014,
SHA256 `ca880f9e752904cca57b1f2dea4fd92ecac0c8814c8e75e6632ae50fcaf79bc4`;
makra nejsou spuštěná. Normalizér `scripts/extract_penb_distribution_reference.py`
importuje pouze openpyxl a původní uložené hodnoty, nikoli produkční řešič.
Deset komponent se porovnává odděleně od dosavadních 444 přísných kontrol.
Chybné odkazy výstupů, smíchaný návrhový průtok, jednotka tepelné kapacity
vody a časové součiny jsou důvodem odmítnutí celého příkladu.

`backend/penb_distribution.py` je vlastní fyzikální hodinový výpočet s
výslovnými úseky, okolními teplotami, čerpadlem a příjemci vratných ztrát;
je zapojen do roční bilance, PDF a samostatné reprodukce. Není označen jako
potvrzená úplná finální EN15316-3, která nebyla v přihlášeném sponzorovaném
seznamu dostupná. Žádné národní či produktové tabulkové hodnoty se nehádají.

`iso52016-source-issues-2022/source.json` dokládá původní veřejné autorské
připomínky2022 i průvodce2026: historické rozložení akumulace, chybné tabulky
případu900 a změny vrstev/zisků nejsou důvodem přizpůsobovat současný řešič
starému uloženému cíli. Audit kontroluje SHA a zachovává původní čísla i
tolerance; nejde o formální korigendum.

Původní čtecí audit `pybuildingenergy-2.1.0` byl později rozšířen o skutečné
spuštění hodinové větve na šesti ISO zadáních; viz aktuální souhrn nahoře
a [source-review.json](pybuildingenergy-2.1.0/source-review.json). Zdroj nebyl
převzat do produkce. Starší posouzení kotle a rozvodu zůstává oddělené od
hodinového peer běhu a nedokládá přijetí celého českého PENB.
