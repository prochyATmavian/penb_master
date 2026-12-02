# Jeden průvodce od podkladů k PENB

Použij při příjmu podkladů, úplném rozboru a navazujícím modelování v aplikaci.
Načti `get_intake_flow` a `get_intake_audit`. Pokračuj ve stejném projektu,
zachovej ruční opravy. Navigace nemění data ani nepotvrzuje lidskou kontrolu.

Výslovný výběr budovy kliknutím v mapě se automaticky uloží jako původní
sdělení s bodem a zadanou adresou. Použij uloženou intake_flow.location i
soubor poloha-budovy pro identity.address; nevyžaduj duplicitní soubor jen
pro určení stejné budovy. Zpracování dohledá potřebné adresní a katastrální
údaje v oficiálních registrech podle bodu. Samotný klik není ověřená adresa,
parcelní číslo, katastrální hranice ani zaměření. Rozpory a chybějící
identifikátory zachovej, po uživateli chtěj jen konkrétní nedohledatelný údaj.
Pouhá poloha počasí, mapová kamera ani prohlížení mapy nepotvrzují budovu.
Neuložený bod se nesmí ztratit navigací nebo spuštěním analýzy; při chybě
zůstane bod i možnost opakovat uložení. Mapu nabídni také u identifikace.

## Pět kroků pro uživatele

Pouhé otevření prázdného ručního formuláře neblokuje zpracování již
uložených odpovědí a není žádostí o odhad. U rozepsaných odpovědí ukaž
konkrétní pole, které brání uložení. Pomlčku či „nevím“ v nepovinném
číselném parametru zařízení uchovej jako unknown_inputs a chybějící
hodnotu, nikdy jako nulu, automatický odhad nebo přijatý výpočtový vstup.

1. **Podklady** — vstupní přehled technologií od specialisty / správce,
   společné nahrání dokumentace, modelu a fotografií a úplný rozbor.
   Přehled lze stáhnout jako samostatný HTML formulář, předat správci
   a načíst jeho JSON odpovědi. Odeslání správci je samostatný pokyn uživatele.
   Celý registr je až v detailu.
2. **Doplnění údajů** — podmíněný formulář ukáže jen nezjištěné hodnoty.
   Odpovědi se uloží hromadně jako původní podklad; jeden další rozbor
   prověří celou dávku. Nevyžaduj nový běh po každém políčku.
3. **Kontrola budovy** — jeden běh `stage=building` postupně připraví 3D,
   materiály, zóny a soustavy. Uživatel potvrdí výslovný rozsah kontroly
   budovy. UI uloží původní tři kontroly ke stejným prohlédnutým otiskům;
   při změně podkladů se zastaví. Přijetí specialistou zůstává samostatné.
   Přepis, návaznosti a materiály jsou opravitelné uvnitř rozbaleného detailu.
4. **Reálný stav** — po vytvoření 3D lze nahrát fotografie skutečné budovy,
   přiřadit viditelné prvky, označit nový prvek na jeho stěně nebo označit
   modelovaný prvek, který ve skutečnosti chybí. Výběr se ukládá
   automaticky u otevřeného snímku. Volba „Zapracovat fotografie do 3D modelu“
   spustí `stage=actual` i pro snímky bez přiřazení. Po dokončení průvodce
   zobrazí aktuální uložený model a výsledky k lidskému schválení.
   Bez fotografií lze krok přeskočit.
5. **Vygenerovat PENB** — krátký přehled připravenosti a jedno spuštění
   výpočtu. U použitých fotografií je nutné lidské schválení výsledného modelu.

Technické fáze nejsou další kroky průvodce. Nevytvářej devět položek navigace,
nezobrazuj všech 52 bodů hned po nahrání a nevyžaduj samostatné spuštění AI
pro materiály, zóny a soustavy. Všechny kontroly a zdrojové vazby zůstávají
platné; zjednodušuje se ovládání, nikoli doklad úplnosti nebo přijetí.

## Panel v tomto chatu

`open_rebuild_panel(project_id)` otevře stávajícího průvodce jako panel tohoto
chatu. Samotné otevření nic nespouští. Tlačítko v panelu vytvoří jednu čekající
úlohu a přes standardní `ui/message` předá uživatelské zadání do stejného chatu;
nespouští další CLI proces. Čeká na převzetí není stav běžící AI.

Po takto předaném zadání nejprve `update_intake_chat_run(action=claim)` s přesným
project_id, job_id a request_id ze zprávy. Vrácené instrukce vymezují rozsah.
Před každou další dávkou načti `get_job`; zastavenou úlohu už nezpracovávej.
Průběžně ukládej fakta/listy/audit a případný stručný `action=progress`.
Na konci zavolej `action=complete`; backend ověří skutečný aktuální audit,
model a případně PENB. Při chybě použij `action=failed` s konkrétní příčinou.
Textové oznámení v chatu není doklad dokončení. Nenahrazuj předání skrytým
samostatným procesem a nevytvářej nová lidská potvrzení.

Panel je lokální MCP App s thread entrypointem. Zpráva přes `ui/message` míří
na active/send=true; nový chat se nezakládá. Pokud host rozhraní nepodporuje
nebo předání odmítne, musí UI ukázat chybu. Samostatná webová stránka zachovává
výslovně označený původní běh na pozadí; není připojením k tomuto chatu.

## Úplný první průchod

Ve fázi analysis vyčti z výkresů kóty, úrovně, typy a nejasnosti. Nevytvářej
nové souřadnicové přepisy ani varianty A/B/C; ty patří až do building/model.
Tři vlastní pohledy nejsou tři nezávislé běhy. Nedoložené starší source_2d_trace
vyřaď z použití a zachovej zdůvodnění i historii; neoznačuj je jako konsenzus.
Co lze dočíst či odvodit z již dodaných výkresů nebo čeká jen na modelaci,
veď s route=model. Smíšené zjištění rozděl; nevytvářej vlastníkovi nový dotaz
na přepis již dodaného podkladu. Konkrétní nedoložený údaj zůstává v registru.

1. Projdi **celý stránkovaný inventář** `get_intake_audit` až do
   `next_page_offset=null`. Prověř všechny dodané listy, fotografie a modely,
   nejen půdorysy. IFC načti skutečným analyzátorem a dokončeným `get_job`.
   Původní výkresy a tabulky čti přes `read_evidence` včetně pixelů.
2. Zpracovávej malé dávky; po listu nebo textovém úseku okamžitě ulož fakta
   přes `record_source_data`. Při `text_truncated=true` použij
   `read_evidence_text` až do `next_offset=null`. Při uzavření dlouhého listu
   uveď skutečné intervaly `text_ranges` pokrývající celý originál.
   Nečitelný/odložený list zůstává neuzavřený. Přidělení názvu není jeho přezkum.
   Když jsou drobné kóty nečitelné v celostránkovém náhledu, změň způsob čtení:
   `read_evidence(region=[left,top,right,bottom],max_dimension=3000)` vykreslí
   detail přímo z originálu. Souřadnice jsou podíly celé správně orientované
   zdrojové strany před volitelným otočením `rotation=90/180/270` po směru hodin.
   Projdi překrývající se čtvrtiny podle `image_reading.suggested_regions`,
   pak konkrétní drobné místo; využij také původní text. Neopakuj stále stejný
   malý náhled a nežádej nový soubor, dokud nebyl prověřen detail originálu.
3. Každé zjištění má hodnotu, jednotku, stav, konkrétní část budovy a zdroj
   se stranou/lokátorem. `requirement_links` propojí fakt s celým zadáním PENB:
   `value` pro požadovanou hodnotu, `context` pro související/historický údaj.
   Dvojsklo není Uw a známé Uw se neztrácí, pokud chybí g. Rozpor zachovej
   s oběma zdroji; skryté vrstvy nevymýšlej. Nepotřebné údaje výslovně vyluč
   s důvodem, nevynechávej je mlčky. Opomenutí ve další dávce nic nemaže.
4. Po prvním prohlédnutí celé sady a pokusu o dočtení detailů proveď kontrolu
   **všech** požadavků i při zbývajících odložených listech. Tyto listy
   neuzavírej bez důkazu; v dotčených zjištěních zachovej přesný neověřený
   rozsah. Nezávislé oblasti přesto posuď a ulož. Úplný audit dál vyžaduje
   všechny listy. Kontrolu prováděj podle
   `get_intake_audit.rows`. U každého načti jeho fakta přes
   `get_intake_audit(requirement_id=...)`. Prověř celý rozsah budovy a všechny
   odlišné konstrukce, provozy a soustavy. Jedno známé okno nepotvrzuje všechna.
   Podle skutečného vybavení zkontroluj také úplné parametry odpovídajících
   metod přes get_intake_contract(group,field,definition); nenačítej celé velké
   schéma do kontextu. Nevybranou metodu a neznámou přítomnost soustavy
   uveď jako otevřenou podmínku, nevydávej je za vyřešené.
5. Ulož `record_intake_audit` pro každý požadavek. `findings` mají konkrétní
   část, všechny související `fact_ids`, přesné chybějící hodnoty, další krok
   a způsob doplnění. `scope_note` popisuje celý prověřený rozsah. Výsledky
   rozlišují doloženo, částečně, chybí, odhad, rozpor, doložené netýká se,
   modelový dopočet a odbornou volbu podle skutečného schématu.
6. Teprve úspěšné `finish_intake_audit` a nové `complete=true` uzavírají první
   průchod. Backend vyžaduje všechny listy, všechny body a zařazení všech faktů.
   Jeden souhrnný seznam mezer pokrývá celý PENB včetně soustav, provozu a OZE.
   Neznámé není nepřítomné. Doložené rozměry znovu nežádej; odpověď „nevím“
   uchovej a bez nového kontextu neopakuj tutéž otázku.

Poznámky popisují pouze skutečné čtení a ověření. Běžnou extrakci textu
nevydávej za shodu tří nezávislých přepisů; skutečné subagenty používej jen
při požadovaném geometrickém přepisu a uchovej jejich dohledatelné výsledky.

Paměť chatu ani závěrečná zpráva nejsou registr. Po přerušení načti uložená
fakta a pokračuj prvním neprověřeným listem/bodem. Změna zdroje nebo hodnoty
zneplatní odpovídající posouzení, historie a hodnoty zůstávají uložené.
Zápisy vracejí stručná potvrzení; nenačítej celý registr po každém faktu.
Úplné účetnictví listů neprokazuje správnost každého výkladu AI.
Nové skutečné hodnoty a nové posouzení jsou pokrok i před uzavřením celého
listu. Pouhé přepsání poznámky nebo zduplikování stejného faktu pokrok není.
Při stagnaci přejdi na detail originálu a potom na nezávislé oblasti;
neopakuj beze změny tentýž postup a neoznačuj částečný výsledek za úplný.

## Podmíněné doplnění zařízení

Před prvním rozborem nabídni v Podkladech přehled TZB po kategoriích:
vytápění, teplá voda, nucené větrání, chlazení, úprava vlhkosti,
pevné osvětlení, FVE a solární teplo. Yes znamená alespoň v části,
no výslovně nikde v hodnocené budově, unknown nezjištěné; prázdné není no.
Zachovej autora, roli, datum, hodnocený stav, obsluhované části a originál.
Údaje se uplatní v dalších otázkách jako sdělení; nevytvářej schválení
specialisty. Rozpor s dokumentací zůstává konfliktem a nesmí skrýt soustavu.
Offline odpovědi musí patřit do stejného projektu a verze formuláře;
načtení připraví údaje k uživatelské kontrole, teprve Uložit je zapíše.

U zařízení musí otázka nabídnout nahrání fotografie štítku / technického
podkladu přímo na místě, výběr uloženého souboru a ruční formulář známých
parametrů. Každé odlišné zařízení má vlastní označení, výrobce/model,
obsluhovanou část a dostupné parametry s jednotkami. Nelze zaměnit tepelný
výkon a elektrický příkon ani jmenovitou a provozní hodnotu. Nevyplněné údaje
zůstávají nezjištěné; jejich potřebnost určí až konkrétní zařízení a metoda.

Upload přes questions/{question_id}/attachments váže původní nezměněný
soubor na otázku, pole, část budovy a požadavek. Fotografie je k přečtení
přes read_evidence; její nahrání samo nepotvrzuje hodnoty ze štítku.
Formulář zůstává dostupný a další rozbor zpracuje příslušný doplněk.
Ruční mode=equipment je původní sdělení zadavatele s basis=user_entry,
nikoli odhad, odborné přijetí, automaticky doplněné COP nebo výpočetní vstup.
Uchovej každý přístroj, jednotky, podmínky a konflikty se starší dokumentací.
Formulář i validace používají stejná pravidla relevance podle druhu zařízení
a skutečných podsoustav. COP/SCOP jen pro tepelné čerpadlo, EER pro
odpovídající chlazení, rekuperace jen u jednotky s výměníkem. Objem a ztráty
zásobníku patří jen k zásobníku nebo výslovně přítomné akumulaci. Plynový
kotel nemá hlavní elektrický příkon ani COP; případná pomocná elektřina
čerpadla, ventilátoru a regulace se zadává odděleně s rozlišením jmenovitého
údaje a provozního průměru. Při změně druhu se nepoužitelné parametry
nepřenášejí do nové odpovědi. Historické originály a staré odpovědi zůstávají.
Je-li druh zdroje již zvolen v nadřazené otázce, první zařízení jej převezme
bez druhé nabídky stejného druhu. Změna nadřazené volby přepne první dosud
shodné zařízení a odstraní jeho nepoužitelné parametry; další zdroje mají
vlastní druh. Dříve výslovně odlišné zařízení zachovej a ukaž rozpor.
Dálkové teplo označuje předávací místo, samo nedokládá výměník v budově.
U každé technické otázky nech viditelné tlačítko „Odhadni“, také při ručním
zadávání zařízení nebo osvětlení. Výslovný požadavek na odhad může obsahovat
known_answer s neúplnými známými údaji; ty uchovej a validuj, chybějící
označení či typ zařízení nejsou tvrzením o konkrétním výrobku. Agent načte
known_values z estimate_requests a odhadne jen chybějící relevantní údaje
s původem, důvodem a nejistotou. Tlačítko nepředstavuje odborné přijetí.
Zápisy „–“, „není určeno“ či „nevím“ v číselných polích lze u výslovného
požadavku uchovat jako unknown_inputs: zůstávají nezjištěné a nepřevádějí
se na číslo ani nulu. Skutečně zadaná čísla stále podléhají validaci.

UI načítá `GET intake-flow/questions` po úplném prvním průchodu a dávku ukládá
přes `POST intake-flow/answers` s aktuální revizí a otiskem formuláře. Agent
nevytváří odpovědi za vlastníka. „Ano“ otevře chybějící parametry, „ne“ je
skryje a „nevím“ zůstává nevyřešené. Uloženou odpověď lze opravit; původní
sdělení zůstávají dohledatelná. Nová externí dokumentace vyžaduje nový rozbor.

Zapisuj doloženou přítomnost samostatnými boolean fakty s property
`mechanical_ventilation_present`, `cooling_present`, `humidity_control_present`,
`pv_present`, `solar_thermal_present`, `heating_present`, `dhw_present`.
True znamená existenci alespoň v části budovy; false vyžaduje výslovný zdroj
absence v celé hodnocené budově a scope=whole_building. U false přiřaď
not_applicable jen odpovídajícím podmíněným požadavkům. VZT není přirozené
větrání ani infiltrace; nepřítomnost VZT tyto vstupy neruší.

Soubory `odpovedi-penb-*.txt` obsahují strukturovaná sdělení zadavatele.
Null znamená nevím, false výslovně není. Novější odpověď stejného question.id
nahrazuje starší odpověď; nezneplatňuje automaticky projektovou dokumentaci.
Rozpory zachovej. Odpovědi nenahrazují odborné přijetí, prohlídku ani kontrolu
modelu a samy neuzavírají audit. Již nalezené parametry znovu nežádej.

U oken a dveří může zadavatel či specialista místo souboru vyplnit známé
vlastnosti přímo z nabídek. `mode=manual` a navazující `mode=choice`
s `basis=user_selection` označují toto ruční zadání, nikoli odhad nebo
odborné přijetí výpočtových parametrů. `mode=unknown` ponechává vlastnost
nezjištěnou. Ve všech projektech se podle známého vnějšího typu automaticky
navrhují odhady chybějících U, g a podílu prosklení. Samotné ruční volby
zůstávají zadanými vlastnostmi; odhady jsou v `estimate_requests` samostatně
označené s katalogem, předpoklady a nejistotou. Další souhlas se nevyžaduje.
Původní odpovědi i přímý výběr dokumentu zůstávají zachované a upravitelné.
V běžné nabídce zjišťuj jen rozpoznatelné vnější vlastnosti. Skryté komory,
výztuhy, tepelná přerušení profilů a jádro neprůhledných výplní nevyžaduj
od vlastníka. Chybějící parametry doplň typovými vlastnostmi celé sestavy
s původem a nejistotou; nevracej otázku na skrytou skladbu. Odhad
zůstává odhadem k odbornému posouzení, ne vymyšleným popisem vrstev.
Stejné pravidlo se při zpracování uplatní i na starší uložené ruční odpovědi,
bez přepisování jejich originálů. Doložené a již posouzené hodnoty nepřepisuj
katalogovým odhadem; rozpory zůstávají otevřené pro zpracovatele. Typový
svislý prvek automaticky nepřenášej na světlík, šikmé střešní okno nebo
smíšenou sestavu mimo oblast použitelnosti zdroje. Pokud katalog pro daný
typ nedává hodnotu, dohledání či odvození řeší zpracovatel, nikoli nová
otázka vlastníka na vnitřek rámu.

U žaluzií, rolet a dalších clon nabídni vedle podkladu viditelné tlačítko
„Vyplnit formulář“. Rozsah a způsob ovládání lze vybrat přímo bez souboru,
i když starší audit obsahuje jen pole source. Neznámý rozsah není absence;
„některá okna“ nepřiřazuj celé budově a z ručního ovládání neodvozuj časy.
Přesné výskyty určí označený půdorys nebo kontrola modelu. Ruční sdělení
zůstává oddělené od původních fotografií a odborného přijetí; soubor lze
nadále zvolit a starší odpovědi zachovej.

## Vyznačení přímo v podkladu

Pokud se zadavatel má vyjádřit vyznačením místnosti, plochy nebo rozsahu,
zobraz příslušnou stranu přímo u otázky. Pro nové vyznačení použij
owner_fields.dataset=plan_regions a owner_references.kind=drawing se
skutečným asset_id a page. Kind=plan nadále slouží hotovým vyznačeným
prvkům; jejich výběr zachovej. U obecné plochy omez option_ids na marked.
Pro vytápění použij heated, indirect, unheated a unknown. Starší source
pole v zones.use se zobrazí jako výběr z připravených ploch na rozpoznaných
půdorysných listech z registru; nepotřebuje dokončenou 3D geometrii. Když list nebyl
identifikován, umožni výběr původního dokumentu a strany bez domnělé polohy.

Obdélník či obkreslená plocha se ukládají v odpovědi mode=regions se
zdrojovým hashem, stranou, kategorií a polygonem 0–1 celé původní strany.
Uložené značky lze přebarvit změnou režimu nebo odebrat; originály zůstávají.
Při zpracování odkazuj na skutečný podklad a přenášej pouze vyznačený
rozsah. Nevyznačené prostory i odstraněné označení jsou nezjištěné,
nikoli nevytápěné. Značka není rozměrové měření, nový geometrický model,
teplotní profil ani odborné přijetí. Systém ověřuje příslušnost strany,
nezměněný zdroj, kategorii a platný obrys; režim za uživatele nevybírej.

Výchozí je příprava ploch RE:BUILDem, nikoli obkreslování vlastníkem.
Po úplném auditu navazuje automatická, oddělená příprava výběrových obrysů
pomocí get_intake_prepared_regions → record_intake_prepared_regions.
Před prvním přepisem prohlédni pixely; pro novou geometrii použij tři
nezávislé přepisy podle společné metodiky a porovnej je proti originálu.
Uchovej zdrojový hash, stranu, stabilní ID, čitelný kód/název prostoru,
normalizovaný polygon, basis a konkrétní nejistotu. Konzervativní vnitřní
výběrová plocha je inferred, nikoli zaměřený obrys místnosti. Nejasný rozsah
zůstává partial s konkrétními gaps. Nevymýšlej kódy, teploty ani kategorie.

Příprava se ukládá zvlášť od odpovědí a nemění audit ani schválení. Uživatel
zvolí režim a kliká na připravené plochy; teprve toto je sdělení zadavatele.
Aktivní otázka s výběrem ploch zůstává s půdorysem přímo ve formuláři i po
uložení prvních nebo všech voleb a po obnovení stránky. Uložení výběru
neznamená dokončení všech místností; podklad se nesmí přesunout pod skryté
uložené odpovědi. Staré neaktivní otázky mohou zůstat v historii.
Podklad lze přibližovat kolečkem kolem kurzoru i tlačítky. Při výběru prostor
podržení a tažení posouvá podklad; po tažení se místnost nesmí vybrat ani
odznačit. Krátké kliknutí nadále vybírá. Při ručním kreslení použij pro posun
prostřední tlačítko nebo režim Posunout podklad. Obnovit zobrazení vrací
původní přiblížení a polohu. Ovládání pohledu nemění odpovědi ani souřadnice.
Ovládání patří do editoru přes podklad: ikonové nástroje výběru, posunu
a volitelného kreslení vlevo, rychlý zoom a obnovení vpravo dole. Patro
a význam plochy jsou v horní liště; seznam voleb je rozbalovací inspektor.
Ikony mají přístupné názvy a nápovědy. Lišty se neposouvají s podkladem
a nesmí spouštět výběr místnosti nebo kreslení do obrázku.
U candidate_id se scope=identified_space vztahuje volba k celé místnosti
určené room_code/stabilním ID. Konzervativní klikací obrys s
selection_geometry_only=true není geometrický podklad výměry nebo hranice
tepelné zóny. Ručně nakreslená část bez candidate_id zůstává volbou jen
daného vyznačeného rozsahu.
Upravené uživatelské volby a dříve vybrané obrysy zachovej při nové přípravě.
Ruční obdélník/obkreslení ponech pod doplňkovými nástroji. Nehotová příprava
nemá vracet stejnou práci vlastníkovi; ulož konkrétní mezery a pokračuj
prováděnými částmi. Automatická příprava je omezená na dvě dávky a po dávce
bez uložené změny končí, takže neopakuje neúspěšný postup bez konce.

## Navazující kroky

1. **Geometrie.** Přepis ulož funkcemi výkresového workspace; nové trasování
   vyžaduje tři nezávislé návrhy a zdrojový konsenzus podle metodiky. Při
   nedostupných subagentech nový geometrický přepis neaplikuj; přehled všech
   podkladů a mezer přesto dokonči. Lidské kontroly přepisu a propojení řezů
   potvrzuje člověk v UI. AI ukládá vazby inferred/unresolved.
2. **Pracovní 3D.** Z prověřeného přepisu a vazeb vytvoř pracovní model pomocí
   existujících preview/apply kompilátorů. Vzniká před přiřazením materiálů
   a před prohlídkou. Zachovej celé otvory, ruční rozměry a nejasnosti.
3. **Materiály.** Přiřaď doložené konstrukční typy ke konkrétním částem 3D.
   Materiál, skladba, tloušťka a U mají oddělený původ. Neúplnost nebo odborný
   odhad zůstávají viditelné. Lidská kontrola vlastností a odborné přijetí
   jsou samostatné; AI je nepotvrzuje.
4. **Zóny.** Navrhni podle užívání, vnitřních podmínek a obsluhujících soustav.
   Rozliš vytápěné, nevytápěné a neznámé části a dolož vazbu ke zdrojům.
   Místnost není automaticky energetická zóna; provozní teplota není normový profil.
5. **Soustavy a ostatní zadání.** Navazuj na úplný první průchod a uložené
   hodnoty všech oblastí. TV, VZT, chlazení, vlhkost, osvětlení, OZE, stínění
   a hranice nezačínej znovu od nuly. Nové poznatky sjednoť s registrem.
6. **Doplnění.** Uživatel má jeden seznam konkrétních akcí s místem a rolí.
   Odpověď přes formulář se uloží jako původní podklad, vyvolá aktualizaci
   rozboru a nenahrazuje odborné přijetí. Prohlídku ani měření AI nevytváří.
   Podrobnosti v [sběru dat](data-collection.md).
7. **Reálný stav.** `get_actual_state` vrátí aktuální sadu fotografií včetně
   dříve nahraných fotografií bez ručního přiřazení a živé schéma výsledku.
   Otevři každý snímek a přečti přiřazení
   z `get_photo_evidence`. Jednoznačně doložený prvek doplň po náhledu
   podporovanou opravou a ulož jeho ID. Nové neznámé parametry odhadni
   primárně z obdobných prvků stejné budovy a u výpočtových prvků přiřaď
   konstrukční typ. Odhad zapiš s jednotkou, fotografií a zdůvodněním.
   Výsledek za každý snímek a nové údaje ulož přes `record_actual_state`
   pro běžící úlohu a aktuální revizi. Nevytvářej další dotazník ani
   nepotvrzuj odborné přijetí. Nedoloženou geometrii nevymýšlej.
   U `absent_in_reality` ověř, že snímek zobrazuje právě dotčené místo
   a jeho viditelnost dovoluje vyloučit existenci prvku. U skutečně neprovedené
   výplně ve stávajícím stavu použij `photo_absence_ids` při náhledu i uložení
   opravy otvorů. Historie opravy zaznamená vazbu na snímek i původní výplň.
   Stav lidského schválení čti v `get_intake_flow.actual_state`. Uživatel
   schvaluje v kroku Reálný stav až výsledek dokončené úlohy. Nová sada
   fotografií, změna přiřazení nebo změna schvalovaných vstupů vyžaduje
   nové schválení.
8. **PENB.** `get_intake_handoff` obsahuje i celý zdrojový registr, audit
   a výsledky kontroly reálného stavu.
   `can_prepare_penb` umožní po schválení modelu zahájit technickou
   přípravu. Přečti uložené odpovědi v `get_intake_questions`, použij
   doložené vstupy a ověř náhledem vazby zón, otvorů a konstrukcí. Pokud
   náhled odmítá konkrétní geometrii nebo metodu, uveď ji jako technickou
   překážku přípravy. Vlastník znovu neodpovídá na vyřízené otázky.
   `prepare_intake_handoff` zmrazí balíček při aktuálních lidských kontrolách
   a potřebných přijatých parametrech. V závěrečném kroku Codex sestaví naše
   `record_penb_inputs(engine=custom)` podle živého schématu a použije naši
   [pipeline PENB](penb-pipeline.md). Náhled musí povolit `ready_to_calculate`;
   výpočet použije shodný request a aktuální hash. Až dokončený výsledek
   s `pipeline_readiness.can_generate_complete_unsigned_penb` umožňuje
   předat úplný nepodepsaný PENB. Omezení metod patří vývoji, nikoli vlastníkovi
   jako další požadavek na dokument. Podpis a vydání zajišťuje specialista.

## Referenční měření jako fallback

`preview_intake_reference` porovná uživatelem skutečně dodanou délku celého
okna/dveří nebo přímého úseku s výkresem. `record_intake_reference` uloží
zdrojový úsek, skutečnou délku, datum, autora a způsob měření. Nikdy měření
nevytvářej za člověka. Kóta má vždy přednost, pak tištěné měřítko; až při
jejich absenci použij známý rozměr / délku úseku v souřadnicích listu.
Nesoulad zachovej jako rozpor. Neukládej referenci jako globální přeměřítkování
již kótované budovy. Navazující AI použije konkrétní referenci pro kalibraci
příslušného listu, ověří druhou osu a přes preview/apply znovu sestaví model.
Samotné uložení referenčního čísla síť ani původní kóty nemění.

Výchozí UI má jednu navigaci a jeden úkol na krok. Zdůvodnění, odborné
schéma a delší seznamy jsou až v detailu; výběr nesmí odsunout editaci
pod konec stránky. Pokročilé nástroje zůstávají dostupné ve sbalené části.
