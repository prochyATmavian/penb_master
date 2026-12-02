# Modul 5 a měsíční výpočet ve srovnání s DEKSOFTem

Stav posouzení k 12. listopadu 2026.

## Co znamená dosavadní uzavření

Mapa označuje implementaci **přípustné měsíční cesty v popsaném rozsahu**. Výpočet používá 12 měsíčních bilancí zón, navazuje vytápění, TV, osvětlení a větrání, připravuje obě referenční role a předává účty modulu 6 a protokolu. Původní uzavírací záznam výslovně ponechává `independent_full_monthly_example_acceptance=false` a `whole_PENB_accepted=false`. Stav `implementation_complete=true` u položky `monthly.full_route` tedy nepotvrzuje úplnou shodu s celým programem DEKSOFT.

Uzavřený rozsah z 11. listopadu je zachován. Nová práce tvoří samostatné volitelné rozšíření vstupu ventilátorů. Původní záznamy o uzavření a starší výsledky přejímek se nepřepisují.

## Jaký rozsah má smysl porovnávat

DEKSOFT rozlišuje modul MĚS a modul HOD. Manuál popisuje u MĚS dvanáct kroků za rok a menší podrobnost než u HOD. Pro nynější český PENB se navíc podle § 4 odst. 1 musí u chlazení, úpravy vlhkosti nebo výroby elektřiny použít nejvýše hodinový krok. Historickou možnost zadat takové zařízení do měsíčního programu proto nelze považovat za požadavek na aktuální měsíční PENB. [Moduly DEKSOFT](https://deksoft.eu/programy/energetika/moduly), [manuál, kap. 9.1](https://deksoft.eu/cms-document/get?id=47), [vyhláška č. 264/2020 Sb.](https://e-sbirka.gov.cz/sb/2020/264)

| Oblast | Současná cesta RE:BUILD | Výsledek porovnání rozsahu |
| --- | --- | --- |
| Měsíční potřeba vytápění | Vlastní postup ISO 52016-1 § 6.6, oddělené zisky a ztráty, kapacita a doba odezvy | Implementace pro doložené měsíční hranice je uzavřená. Celková komerční shoda z dostupného dokladu neplyne. |
| Více zón | Pevné mezizónové vazby a doložené společné stavy obsazenosti | Původní rozsah zachován. Týdenní útlum vzájemně propojených zón má u nás předání do hodinové cesty. |
| Klima a zisky | Doložené měsíční údaje, volitelně odvození z hodinových dat MPO, geometrie a stínění v samostatných větvích | Připravené měsíční údaje nejsou obecně omezené na MPO. Odvozené ozáření z MPO vyžaduje odpovídající zdroj. |
| Zemina | Měsíční tepelná bilance přebírá doložené H a roční venkovní teplotu, pro časovou konstantu vlastní sezónně upravené H | Jde o hranici předání z jiného kroku, nikoli o samostatné doplnění zeminy v této úpravě. |
| Vytápění a TV | Samostatné nebo společné zdroje, výkon a dostupný čas, rozvody, zásobníky a pomocná energie | Původní rozsah zachován. Podrobné časově proměnné stavy zásob mají hodinové předání. |
| Solární teplo | Metody 1 a 2, SER/PAR a doložené vlastníky dohřevu a ztrát | Původní rozsah zachován. |
| Osvětlení | Doložená měsíční řada nebo roční návrh s rozdělením, více soustav, samostatné reference | Původní rozsah zachován. |
| Ventilátory s konstantním SFP | Dosavadní vstup počtu ventilátorů, SFP a činitele regulace | Původní vstup i jeho výpočet zachovány. |
| Jmenovitý příkon, návrhový průtok a částečné zatížení | Nově vlastní návrh a provozní body ventilátoru | Doplněno jako samostatné rozšíření. |
| Více VZT jednotek v jedné zóně | Nově samostatné jednotky s měsíčními podíly průtoku a vlastním počtem ventilátorů | Doplněno. Každý měsíční součet podílů musí být 1. |
| Reference ventilátorů | Vlastní předepsané měsíční SFP 1 500 Ws/m³ a činitel 0,7 | Výrobková křivka hodnoceného zařízení se do reference nepřenáší. U více jednotek se použijí jejich vlastní průtoky a počty ventilátorů. |
| M6 a protokol | Spotřeby podle služeb a energonositelů, oddělené pomocné energie, podklady G a pracovní PDF | Nové vstupy prošly stejným projektovým API i cestou PDF. |

Nativní měsíční cesta a hodinová cesta nemají totožnou množinu přijímaných podrobných zapojení. Projektový měsíční adaptér například neprovádí obecné řešení všech nevytápěných prostorů a otevřených vzduchových propojení. Při jejich posuzování je nutné doložit použitelnou hranici předání nebo použít odpovídající hodinový model. Tato úprava do uzavřených tepelných metod nezasahuje. Seznam nepodporovaných technologií a důvody přechodu se vracejí ze současných kontrol použitelnosti.

## Doložený rozdíl a provedené rozšíření

DEKSOFT umožňuje zadat návrhový průtok, příkon nebo tlakové ztráty a účinnosti, regulaci a závislost SFP na zatížení. Dřívější měsíční vstup RE:BUILD měl jedinou konstantu SFP a pracoval přímo s průměrným mechanickým průtokem. Při proměnném SFP z toho obecně nelze získat součet spotřeb skutečných pracovních bodů. Rovněž nebylo možné oddělit více jednotek s rozdílným průtokem a příkonem v téže zóně. [DEKSOFT, váhový činitel a regulace](https://deksoft.eu/technicke-forum/pdf?id=147), [změny verze 8.1.4](https://deksoft.eu/technicke-forum/technicka-knihovna/story-258)

Rozšíření přidává `fans.operating_design`. Jmenovité SFP se odvodí z elektrického příkonu jednoho ventilátoru a jmenovitého průtoku. Druhou možností je výpočet příkonu z tlaku a účinností motoru, ventilátoru, převodu a regulace. Vlastní soustava pak obsahuje doložené provozní body po měsících a vlastní křivku relativního SFP, případně doklad konstantního SFP. Doby jednotlivých bodů se použijí právě jednou. Součet přepravených objemů musí odpovídat průměrnému průtoku použitému v tepelné bilanci, včetně neobsazenosti.

Dále je možné zadat `fans.method=independent_monthly_fan_systems`. Jednotky mají vlastní vstupy a měsíční podíly průtoku zóny. Pomocná elektřina každé jednotky se eviduje odděleně a je součástí jediné spotřeby větrání. Z doloženého návrhu se odvodí jmenovitý průtok pro část G. Rozpor s dodatečně zadaným jmenovitým údajem se odmítne.

Předdefinované popisné křivky komerčního programu se nepovažují za národní normové výchozí hodnoty. Nová cesta vyžaduje vlastní doloženou charakteristiku. Bez jejího číselného zadání nelze tvrdit, že odpovídá například volbě označené v jiném programu jako „normální“. Výpočetní podklady nových vstupů musí patřit do přezkoumaných zdrojů projektu.

## Normový základ nové části

- ČSN 73 0331-1:2020, katalog 511032, A.4.2 a vztah A.45, str. 43. Doložený jmenovitý průtok a měrný příkon určují instalovaný příkon. [Katalog ČAS](https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032)
- ČSN EN 16798-5-1:2020, katalog 511613, § 6.4.3.3.1, vztahy 72 a 73, str. 44–45. Energie se určuje z příkonu, skutečného průtoku, tlakových a účinnostních podmínek a doby kroku. Nová část sčítá takto doložené provozní body. [Katalog ČAS](https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511613)
- Vyhláška č. 264/2020 Sb. v účinném znění, příloha 1, tabulka 1. Referenční měsíční hodnoty se používají samostatně. [e-Sbírka](https://e-sbirka.gov.cz/sb/2020/264)

Příslušné stránky dodaných plných znění byly při této úpravě přímo přečteny. Otisky použitých lokálních dokumentů jsou v ověřovacím záznamu. 

## Co ověření dokazuje

Analytické zkoušky používají oddělený ruční součet výkonů a dob. Ověřují dvě cesty zadání příkonu, proměnné i konstantní SFP, neobsazenost, více jednotek, oddělenou pomocnou elektřinu a předepsané reference. Odmítají překročení jmenovitého průtoku, nesouhlas s objemem v tepelné bilanci, příliš dlouhý provoz, opakovanou regulační korekci a extrapolaci výrobkové křivky. Projektové zkoušky vedou data přes kontrolu zdrojů až do M6, protokolu a pracovního PDF.

Soubor `preservation.json` porovnává šest původních zadání se zachyceným modulem před změnou. Shodují se všechny výstupní hodnoty včetně otisku vstupů, s výjimkou otisku implementace. Těla funkcí pro měsíční potřebu, útlum, vnitřní tepelný výpočet a bilanci budovy jsou shodná. Zachováno je i původní tělo výpočtu konstantních ventilátorů.

Původní zkouška RD1 porovnává 77 **dílčích** hodnot s uloženými originálními vstupy a výstupy DEKSOFTu. Její vlastní výsledek uvádí, že neověřuje celý výpočet vytápění ani úplný český PENB. V této úpravě neproběhl nový serverový přepočet v DEKSOFTu. Úplnou číselnou rovnocennost všech přípustných měsíčních zadání proto nelze z těchto podkladů označit za ověřenou.

Podrobná evidence a výsledky jsou v `artifacts/penb-monthly-parity-2026-11-12/verification.json`, `final-tests.xml` a `preservation.json`. Původní doklad uzavření zůstává v `artifacts/penb-monthly-closure-2026-11-11/verification.json`.

## Výsledek tohoto běhu

Prošlo 125 závěrečných cílených zkoušek bez selhání. Živé API ověřilo samostatnou jednotku i dvě jednotky s odlišnými parametry, vždy pro hodnocenou budovu a obě reference. Příklad se dvěma ventilátory a proměnným SFP spotřebuje 395,25 kWh/rok, jeho obě měsíční reference 511,00 kWh/rok. Jde o analytické testovací zadání.

Rozšíření je načtené na lokálním serveru. Databáze byla před restartem zálohována a obsahy projektů, revizí i úloh odpovídají záloze. Celkový snímek kódu se během kontroly změnil v souběžně upravovaném `penb_assessment_pdf.py`. Tři soubory rozšíření se shodují s nasazeným snímkem a oba projektové průchody do PDF byly po změně rendereru znovu ověřeny. Přijetí celého měsíčního PENB ani celková shoda s DEKSOFTem tím nejsou potvrzené.

## Navazující rozšíření sousedních prostorů a útlumů — 12. listopadu 2026

Předchozí uzavírací záznam ani výchozí výpočtové cesty se nemění. Nové volitelné `external_unconditioned` odvozuje Hi z doložených rozhraní, b a F z vlastní tepelné sítě a přiřazuje omezené zisky dle E.10 právě jednou. Návrhové He pro Uem je oddělené od měsíční řady. V každé referenci se b znovu vypočte z jejích vlastních U; He a původní zisky souseda se zachovají. Nevytápěná geometrická zóna se vyloučí z EVP a její skutečná rozhraní zůstanou v obálce vytápěné části.

Nové `monthly_coupling` přidává iteraci teplot propojených zón včetně týdenního útlumu a úplného společného vektoru neobsazenosti. Zobecnění metody A používá diagonální vodivost sítě a ekvivalentní pevnou měsíční okrajovou teplotu; zvlášť zachovává roční okrajovou teplotu zeminy. Nejde o změnu uzavřeného samostatného útlumu. Pole `monthly_boundary_audit.closed` označuje pouze numerickou konvergenci; `normative_acceptance=false` a `closure_meaning` toto výslovně rozlišují.

Nové větve prošly projektovým API, oběma referencemi, M6, reprodukcí protokolu a pracovním PDF. Prošlo145 cílených výpočtových/projektových zkoušek a14 kontrol registru. Šest původních případů má shodné celé výstupy mimo otisk implementace; AST funkcí `heating_need` a `_setback_temperature` je shodný. Původní implementační/přejímkové stavy všech54 položek registru zůstaly zachované. Souběžně doplněná evidence FVE nebyla přepisována.

Na serveru DEKSOFT8.1.4 byly skutečně přepočteny samostatné syntetické kopie:

| Případ | DEKSOFT ID | Ověření |
| --- | --- | --- |
| 80m², stálých20°C, bez zisků a větrání | 1013288 | 132/132 kontrol; potřeba7214,668 proti7214,7kWh/rok |
| Stejná vytápěná část a nevytápěný přístavek20m² | 1013308 | 240/240 kontrol včetně obou referencí, meziteplot, časové konstanty a M6; potřeba7019,544 proti7019,5kWh/rok |
| Dvě vytápěné zóny80+20m², hlavní zóna20/15°C osm hodin každou noc | 1013321 | Plná shoda neprošla; potřeba8486,219 proti8588,2kWh/rok |

U posledního případu je přesná příčina doložená diagnostikou: DEKSOFT používá průměr **nastavených** teplot18,333°C pro sousední zónu a předběžný H/τ, přestože jeho vlastní výpočtová teplota první zóny vychází např.19,50°C v lednu. Samostatná diagnostika z těchto vstupů reprodukuje147/147 tištěných měsíčních/ročních kontrol hodnocené budovy i obou referencí. V opravené referenční variantě se správnou kategorií příčky mezi vytápěnými prostory vychází v DEKSOFTu předběžné červnové τ−80,9h. Tato konvence se nepřebírá do produkčního výpočtu. Předchozí kopie1013316 s nesprávně ponechanou kategorií stěny k nevytápěnému prostoru je zachovaná pouze pro audit a není konečným cílem.

ČSN EN ISO52016-1 D.3/D.1 vyžaduje skutečné střední teploty sousedních zón a iteraci. Analytický RC integrál, účtování D.1 a konvergence nové implementace jsou ověřené; nezávislá normová přejímka jejího obecného zobecnění metody A ještě uzavřená není. Úplná shoda měsíčního PENB s DEKSOFTem ani vydatelnost průkazu se proto neoznačují za hotové. Toto zbývající posouzení se týká pouze nového propojeného útlumu.

Úplné zadání, autenticky odečtené číselné cíle bez přístupových tokenů, měsíční diagnóza, původní i nové výsledky, otisky norem a pracovní PDF jsou v `artifacts/penb-monthly-boundaries-2026-11-12/`. Uživatelský přehled je na `/verification/penb-monthly-boundaries-2026-11-12/`. Diagnostika `scripts/diagnose_penb_monthly_coupled_vendor.py` je oddělená od produkčního jádra; nikdy nepovoluje normovou přejímku.

## Normové uzavření otevřeného propojeného útlumu — 12. listopadu 2026

Tento navazující záznam uzavírá pouze dosud otevřenou položku `monthly.iterated_coupled_setback`. Dříve uzavřená měsíční cesta, ventilátory, sousední nevytápěné prostory, zemina a reference se nemění. Původní dokumentace a přejímkové záznamy jsou zachované.

Přímé přečtení ČSN EN ISO 52016-1:2019, kat. 508210, ukázalo, že předchozí vlastní RC zobecnění nebylo předepsanou měsíční metodou A. Otevřená větev nyní používá venkovní vzduch podle vztahů 140–150, H a časovou konstantu podle 6.6.5 a 139 a mezizónové členy energie samostatně podle D.1. V režimu vytápění je skutečná střední výstupní teplota rovna výpočtové podle 6.6.11.6; volná korekce ze zbývajících zisků se k ní nepřidává. Roční teplota pro energetický člen zeminy zůstává oddělená. Výchozí nepropojená volba tabulky B.7 se nepřepíná: propojený výpočet vyžaduje výslovné zadání metody a doloženou použitelnost. Oficiální Oprava 1:2023, kat. 516447, byla získána přímo z ČAS a přečtena; nahrazuje čtyři řádky tabulky 4 a uvedené rovnice nemění.

Oddělený výpočet integrálu ve 45místné desetinné aritmetice ověřuje obě referenční role i hodnocenou budovu bez použití produkčního útlumu nebo výpočtu vazeb. Prošlo 327 teplotních, energetických a návazných kontrol. Další analytické zkoušky pokrývají dosažení dolního termostatu, vypnutí, nenulové zisky, teplé hodiny, úplný společný kalendář neobsazenosti a tři cyklicky propojené zóny s různými útlumy. Mezizónové účty se vyruší.

| Potřeba vytápění kontrolního modelu | Opravený postup ČSN / RE:BUILD | DEKSOFT 8.1.4 | Rozdíl vůči DEK |
| --- | ---: | ---: | ---: |
| Hodnocená budova | 8 485,336 kWh/rok | 8 588,2 kWh/rok | −1,198 % |
| Klasifikační reference | 5 599,314 kWh/rok | 6 262,6 kWh/rok | −10,591 % |
| Požadavková reference | 5 599,314 kWh/rok | 6 262,6 kWh/rok | −10,591 % |

DEKSOFT byl znovu otevřen na shodném uloženém kontrolním zadání a zadání bylo opět odesláno k výpočtu. Server vrátil existující ID 1013321; není tvrzen nový běh bez serverové mezipaměti. Aktuální tabulky obou referencí, hodnocené budovy a přehledu byly znovu odečteny přes běžné rozhraní. Všech 279 odečtených kontrol odpovídá původním cílům. Přístupové odkazy a klíče nejsou v uložené evidenci.

V tomto scénáři je nesoulad DEKSOFTu s D.1 přímo rozlišitelný od případné naší chyby: z potřeby druhé zóny, její venkovní ztráty a známé příčky vyplývá sousední teplota 18,33 °C, zatímco vlastní výpočtový výstup první zóny uvádí v lednu 19,50 °C. Interval zaokrouhlení tyto hodnoty nespojuje. Použití jmenovitého kalendářního průměru a ekvivalentního H/τ reprodukuje 147/147 tištěných hodnot DEKSOFTu, ale tento postup není podle čteného D.1 a 6.6.11.6 správný pro výslovně zvolenou metodu propojených zón. Přibližně 100,44 kWh roční odchylky hodnocené budovy vzniká nesymetrickým mezizónovým tokem a 2,39 kWh rozdílným útlumem. U referencí jde o 654,53 a 8,79 kWh; zbývající rozdíl představuje zaokrouhlení tisku. Tento závěr se týká doloženého kontrolního zadání, nikoli všech výpočtů DEKSOFTu.

Celý kontrolní průchod přes projektové zdroje a geometrii, obě reference, sdílení/rozvody/plynový zdroj, pomocnou elektřinu, M6, dodanou a primární energii, opakovanou reprodukci protokolu a pracovní PDF prošel. Základní případ zachovává 132/132 a nevytápěný přístavek 240/240 kontrol proti DEKSOFTu; jejich celé projektové výstupy jsou proti předchozímu běhu shodné mimo otisky implementace a protokolu. Shodné zůstaly i hodnoty šesti původních jednozónových zadání a všech 50 dříve uzavřených položek registru. Projektový adaptér a dokumentový modul mají stejné bajty jako před touto opravou.

Celkem prošlo 165 cílených zkoušek a kontrol registru. Devět čistých živých výpočtů API odpovídá projektovým výsledkům. Při zálohovaném restartu se obsah projektů, revizí a úloh nezměnil. `normative_acceptance` v auditu nové větve je omezeno na výslovnou metodu D.3 pro měsíční **vytápění**, nikoli na celkové přijetí PENB. Kontrolní profil bez zisků není vydáván za zákonné typické užívání a výstupní dokument zůstává označeným pracovním PENB s `can_issue=false`.

Nová evidence je v `artifacts/penb-coupled-norm-2026-11-12/`; uživatelský report s PDF a rozkladem odchylky je na `/verification/penb-coupled-norm-2026-11-12/`. Celková komerční shoda se nepřeznačuje za splněnou a ostatní otevřené položky nástroje se touto komponentní přejímkou neuzavírají.

## Dokončení samostatné dokumentové návaznosti — 12. listopadu 2026

Nová vrstva `penb_monthly_document` uzavírá obsahovou návaznost pracovního měsíčního výpočtu na nepodepsané A–K. Přebírá původní výsledky, vyžaduje vlastní přezkoumané zdrojové doplňky a při chybějících údajích vrací konkrétní otázky. Přidává formální rozpad E, soupis F, soustavy G, PDF, kontrolní ZIP a opětovný výpočet protokolu i PDF. Podpisová pole zůstávají prázdná. Výpočtové jádro, projektový adaptér, vazby, původní dokumentový mapper, soustavy a ventilátory mají stejné bajty; všechny stávající měsíční položky registru a jejich přejímky jsou zachované.

Prošlo 154 regresních a 10 nových dokumentových zkoušek. Šest syntetických případů vytvořilo 74 stran PDF: novostavba, prodej s propojeným útlumem, nevytápěný přístavek, čtyři služby, společný zdroj vytápění/TV a zemní konstrukce. Samostatná dočasná SQLite databáze prošla skutečným HTTP výpočtem a reprodukcí stejného PDF. Základní a nevytápěný kontrolní model zachovávají 132/132 a 240/240 uložených číselných cílů DEKSOFTu, včetně obou referencí; nový serverový běh DEKSOFTu se tímto netvrdí. Rozdíl propojeného útlumu a jeho normová přejímka zůstávají v předchozím záznamu.

Přijata je dokumentová integrace a číselná integrita v uvedeném rozsahu. Nejde o nezávislou normovou přejímku všech variant celého měsíčního programu nebo o vydání PENB reálné nemovitosti. Hodnoty `used_methods_independently_accepted=false` a `can_issue=false` se exportem nemění. Úplné přezkoumané podklady konkrétní budovy, odborné převzetí a podpis specialisty a odložené ENEX zůstávají oddělenými podmínkami. [Postup použití](penb-monthly-document.md), evidence `artifacts/penb-monthly-complete-2026-11-12/`, report `/verification/penb-monthly-complete-2026-11-12/`.
