# Vazba půdorysů, řezů a otvorů

Použij před přenosem výšek, parapetů nebo rozměrů otvorů z jiného listu.
Navazuje na [tři nezávislé přepisy](llm-drawing-consensus.md). Řez může
obsahovat protnuté konstrukce i pohled na vzdálenější fasádu. Okno viditelné
za řezem nemusí ležet na řezové čáře a jeho nepřítomnost v řezu neznamená,
že v budově chybí.

## Dvě kola se stejným rozsahem pro všechny tři agenty

1. Zmraz originály, rozsah a souřadné systémy. Funkcí vytvoř přehled listů,
   textů a zdrojových cest; každý agent samostatně prohlédne relevantní pixely.
   V prvním kole všichni nezávisle určí vztahy **list → oblast řezu/pohledu →
   řezová čára v půdorysu → část budovy → stav/varianta/podlaží**.
   Nezávislost prvních výsledků zachovej i při sdíleném souborovém systému.
2. Hledej názvy, značky, šipky a jejich směr; ulož konce čáry, zdrojové cesty
   a textové bbox. Nepředpokládej, že existuje značka A–A nebo že titul listu
   identifikuje každý dílčí obrázek. Chybějící čáru nevytvářej bez označení
   `inferred`. U stejného listu rozliš více obrazů a protnuté/pozadí.
3. Po zmrazení tří prvních výstupů porovnej sjednocení vazeb a prohlédni
   rozpory v originálu. Zvlášť uchovej přímé vztahy a odvozené přiřazení ke
   stávajícímu půdorysu, když řez patří návrhové variantě. Shodné obrysy
   samy nedokládají stejné výšky, otvor ani jeho stavební stav.
4. Teprve po shodě mapy dej všem třem stejnou mapu a zmrazený 2D inventář.
   Každý **samostatně** vytvoří první mapování všech oken a dveří mezi
   půdorysem a řezy/pohledy, včetně nepřiřazených položek obou stran.
   První návrhy otvorů se před uložením a hashem nesdílejí. Další porovnání
   a zdrojový přezkum probíhá opět všemi třemi, bez hlasování či průměru.

## Geometrické funkce

Pro konkrétní rozměr vždy upřednostni příslušnou výslovnou kótu nebo rozdíl
dvou doložených úrovní. Když chybí, měř podle uvedeného měřítka **daného
ortogonálního obrazu**. Odvozená kalibrace z jiného rozměru nebo listu je až
fallback, pokud kóta ani vlastní měřítko nejsou. Měřítko 1:N v originálním
PDF převádí jeden bod na `N * 0.0254 / 72` metru v obou osách. U rastru
nejprve dolož jeho skutečné rozlišení nebo kalibrační vztah; údaj 1:N sám
po libovolném přerastrování pixely nekalibruje. Neshodu zdrojů uchovej,
neprůměruj ji. Dvě rozporné přímé kóty stejného prvku zůstávají conflict.

Ověř měřítko každého obrazu. Neshodný
rozměr, otočení, zrcadlení a různé měřítko listů musí být výslovné.
Souřadnice obrázku nejsou souřadnice celé stránky. Dvě odpovídající kotvy
určí transformaci; třetí nezávislá kotva ověřuje reziduum. Stejná kóta
použitá pro fit i kontrolu není druhé ověření. Perspektivní vizualizace
není ortogonální měřicí pohled.

Lokální knihovna [drawing_crossview.py](../../../scripts/drawing_crossview.py)
poskytuje funkce `pdf_measure`, `pdf_check_vertical_edges`, `resolve_measurement`, `scale_from_dimension`, `calibrate_from_known_span`, `station`,
`register_axis`, `check_view_axis`, `opening_candidates` a `compare_claims`. Spouští se přes
Python hostu, **není to MCP nástroj ani automatický rozpoznávač**.
`pdf_measure` vyžaduje PyMuPDF z runtime workspace; ostatní funkce používají
standardní knihovnu. Zachovej hashe originálu, kódu a vstupních JSON.

- `pdf_measure(pdf_path, page, path_ids, scale_m_per_pt)` vrátí původní
  bbox, index cesty, seqno a vrstvu. Bbox vybraných cest nemusí být světlý
  otvor; LLM musí vybrat skutečné hranice otvoru a přezkoumat je v detailu.
- `resolve_measurement(points, dimension_m=..., level_pair_m=...,
  printed_scale=..., fallback_scale_m_per_pt=...)` vybere tuto prioritu pro
  již určené hranice, uchová alternativy a rozpory. Nepotvrzuje identitu,
  stavební stav ani význam hranic. Přednost kóty není důkaz správného výběru
  jejího prvku. Perspektivní měření přes měřítko odmítá.
- `pdf_check_vertical_edges(pdf_path,page,bbox,path_ids,tolerance_pt)`
  ověří skutečné vybrané segmenty u horní i dolní hranice ve stejném rozsahu
  X. Samotné souřadnice nalezené někde na listu nejsou důkazem otvoru v tomto
  místě. Chybějící hrany vrať ke zdroji; rozměr nepřenášej. Kontrola stále
  nepotvrzuje viditelnost za překážkou ani stavební význam rámu či mezery.
- `station(points, origin, direction)` počítá podepsanou polohu v ose.
  `register_axis([[source_station,target_station],...], tolerance)` dovoluje
  zrcadlení a vrátí rezidua; dvě kotvy jsou označené jako neověřený fit.
  Ani nulové reziduum nepotvrzuje stavební význam kotev.
- `check_view_axis(view_direction_pdf, source_axis_pdf, registration)`
  kontroluje znaménko převodu proti skutečné šipce pohledu. Pro obrazové
  souřadnice půdorysu x doprava/y dolů a svislici Z nahoru je směr doprava
  v pohledu `[-dy,dx]`. Pravidelná/symetrická okna a obdélníkový obrys mohou
  dát perfektní fit pro obě zrcadlové hypotézy; ani tři takové kotvy nestačí.
  Pozadí stejného ortogonálního obrazu nesmí samo obrátit osu, aby vyšla shoda.
  Rozpor šipky a kresby vyžaduje další zdroj nebo explicitní conflict.
- `opening_candidates(observation, plan_openings, tolerance)` očekává
  zaregistrované intervaly ve stejné ose, ortogonální projekci, `state`,
  `variant`, `floor`, `host`, `kind`. Vrací všechny geometrické kandidáty,
  nikdy nevynutí nejbližší shodu. Jeden kandidát stále vyžaduje kontrolu
  zdroje; neznámé podlaží nebo hostitel zablokuje přenos.
- `compare_claims(proposals,tolerance,required_claim_ids)` porovnává přesně
  tři výsledky. `required_claim_ids` vzniká ze sjednoceného inventáře zdrojů
  a půdorysných otvorů, nikoli jen z jejich společného průniku. Výstup
  kontroluje deklarace, sám nepotvrzuje nezávislost, pravdivost ani úplnost.

Každý otvor má odkaz na půdorysný prvek a zdrojovou oblast řezu, hostitele,
podlaží a stavební stav; stav vazby documented/inferred/missing/conflict;
samostatně šířku, výšku, parapet a jejich zdroj, nejistotu i způsob měření.
Nezaměňuj rozměr skla, rámu, křídla, čistého průchodu a stavebního otvoru.
Půdorysná šířka a řezová výška nejsou zaměnitelné osy. Výšku podlaží
odliš od světlé výšky a absolutní úrovně. Při chybějící podlaze lze někdy
změřit výšku otvoru, ale parapet stále zůstává neznámý.

## Přenos výšky na celé podlaží

Pokud podklady dokládají jednotnou výšku nebo uživatel výslovně povolí
předpoklad jednotné výšky v rámci podlaží, není nutné mít řez každou místností.
Ze správně přiřazeného řezu odměř podlahu, spodní líc stropu a případně podlahu
vyššího podlaží. Tyto úrovně přenes na odpovídající souvislou část stejného
podlaží. Přímé kóty a rozdíly úrovní mají přednost před měřítkem a kalibračním
fallbackem. Neodmítej přenos jen proto, že místnost neleží přímo na řezové čáře.

Jednotná výška **uvnitř jednoho podlaží** neznamená stejnou výšku všech pater
ani všech křídel. Samostatně řeš sál, jeviště, mezipatra, různé úrovně podlah,
schodišťové otvory a snížené či šikmé stropy. Výslovná místní kóta nebo viditelný
rozdíl předpoklad přebíjí. Sklon rozděl do skutečných oblastí/profilů; nenahrazuj
jej průměrnou vodorovnou výškou.

Odděl konstrukční výšku mezi podlahami, světlou výšku ke spodnímu líci stropu
a tloušťku celé mezistropní konstrukce. Například podlahy +0,00 a +3,00 m
určují konstrukční výšku 3,00 m, nikoli automaticky světlou výšku 3,00 m.
Neznámý materiál nebrání modelování doložené geometrie; neznámou tloušťku ale
nevydávej za změřenou. Technická zobrazovací tloušťka musí být samostatný odhad.

V registru a UI uchovej zdrojové hrany a metodu měření, rozsah přenosu,
výjimky a uživatelovo oprávnění. Přímo odměřenou hodnotu a její prostorové
přenesení eviduj odděleně: přenesení na neprotnuté místnosti je inference
opřená o předpoklad, ne další nezávislé měření. Pouhé uložení pravidla není
změna 3D geometrie; při skutečné úpravě dodrž konsenzus a preview → apply.

Toto pravidlo neurčuje výšku ani parapet oken či dveří. U otvoru dále potřebuješ
jeho hranice nebo samostatně doložené pravidlo pro stejný typ otvorů. Výška
patra může omezit rozsah otvoru, nesmí se stát jeho automatickou výškou.

## Celé pracovní otvory s výslovně povolenými odhady

Pokud uživatel výslovně povolí doplňování odhadovaných údajů, dokonči pracovní
geometrii i tam, kde chybí přímé ověření celé výšky. Zachovej skutečné půdorysné
polohy, hostitele, šířky a přednost kót/měřítka. Nejprve hledej odpovídající
úplný typ v řezu; potom lze podle stejné funkce a patra navrhnout typový rozměr
nebo výslovný pracovní odhad. Výšku i parapet musí návrh pojmenovat a odůvodnit;
nepoužívej automaticky výšku celého patra. Nové kopírované osy jiného podlaží
označ jako odhad i v XY. Nepotvrzený druh prvku nejprve vyřeš ve zdroji.

Tři agenti nezávisle posoudí stejný rozsah a rozlišují přímo změřené údaje,
odvozený prostorový přenos a pracovní odhad. Společná volba typového rozměru
je konsenzus o modelovacím předpokladu, nikoli potvrzení skutečné budovy.
Neprůměruj rozporné kóty. Původní profily, varianty a jejich rozpory ponech
dohledatelné, i když pro pracovní model zvolíš jeden označený odhad.

Nativní recept používá pro odhad `reference.basis=assumed` a skutečný celý
`representation=aperture`. V registru vazeb použij `status=estimated`,
`reason_code=estimated`, `estimated_dimensions` a
`height_review.model_use=estimated_aperture`. Zdrojové měření zůstává
`unavailable`/`partial_profile`/`conflict`, pokud skutečně není úplné; nevymýšlej
měřené hrany, aby odhad prošel kontrolou. Sdílený 2D přepis používá u těchto
rozměrů `method=estimated` a UI je označuje „Pracovní ODHAD“.

Po preview → kontrole → apply ověř kompletní plochu a rozměry celého otvoru,
průchod zdí, navazující překlad/parapet, zdrojové vazby, materiály a export.
Samotný rám nebo úsek viditelný za překážkou není náhradou celého otvoru.
Výslovně povolený odhad umožňuje pracovní model; neruší nejistoty, materiálové
mezery ani podmínky schválení či energetického výpočtu.

## Fallback: kalibrace řezu známým rozměrem

Použij pouze když pro konkrétní měření chybí příslušná kóta, dvojice úrovní
i vlastní použitelné měřítko ortogonálního obrazu. Známá šířka otvoru
z kalibrovaného půdorysu může být metrickou kotvou řezu či pohledu: vyber
v něm stejný úplný fyzický rozměr a spočti `s = známá_délka_m / délka_v_obrazu`.
Tímto `s` měř také svislou osu a ostatní viditelné konstrukce téhož obrazu.
Pro každé jiné měřítko, samostatně změněný výřez či jiný obraz vytvoř vlastní
kalibraci. Půdorysná šířka neudává výšku sama; převod vyžaduje viditelné
měřené hranice v cílovém obrazu.

Půdorysnou šířku měř po směru hostitelské stěny a ulož použitou osu.
U svislé fasády v PDF je šířkou rozsah Y; rozsah X může být tloušťka zdi.
První hrana čtyřbodového obrysu okna tedy nemusí být jeho šířka. Ověř to
u každé orientace před použitím šířky jako kalibrační kotvy.

Funkce `calibrate_from_known_span` uloží konce kotvy, známou délku,
zdroj a druh fyzického rozměru, převod v metrech na jednotku a případnou
nezávislou kontrolu. Vyžaduje výslovné ověření stejného fyzického rozměru,
ortogonálního pohledu a stejného měřítka obou os. U okna protnutého řezem
nenahrazuj jeho půdorysnou šířkou hloubku ostění nebo tloušťku zdi. Neúplný
profil, sklo a celý stavební otvor nejsou stejná kotva. Perspektivu, neznámé
protažení rastru ani vlastní kotvu opakovanou jako kontrolu funkce nepřijme.
Nezávislý známý rozměr pokud možno ověř; neshodu ponech jako conflict.
Výsledek předej do `resolve_measurement` jako fallback, nikoli místo vyšší
priority. Je-li vlastní měřítko známé, lze odvozený převod pouze porovnat
jako kontrolu; nevykazuj jej jako skutečně použitý fallback.

Nezávisle eviduj tři výsledky: **naměřená zdrojová geometrie → přiřazení
k půdorysu → použití v modelu**. Nepřiřazený otvor v řezu lze odměřit a
uložit i bez jeho půdorysného ID. Nejisté přiřazení není důvod zahodit
měřitelnou výšku. U všech cílových otvorů vytvoř záznam včetně neúplných
profilů, známé výšky rámu s neznámým stavebním otvorem a konkrétních mezer.
Chybějící dolní hranu netvrď, pokud zdroj skutečně obsahuje spodní lištu;
nejistotu stavebního významu nebo přenosu mezi stavy pojmenuj samostatně.
V UI zobraz zdrojové měření, stav přiřazení a skutečné použití ve 3D zvlášť.

Pokud je doložená poloha a rozsah pouze viditelného dílu profilu, lze jej
po zdrojovém konsenzu ukázat nativním `visual_details` jako samostatně
pojmenovaný zdrojový detail. Uchovej stav/variantu, skutečně změřené hrany,
neznámý zbytek otvoru a případnou technickou zobrazovací hloubku. Detail
nesmí vyříznout domnělý otvor ve zdi ani vstoupit do tepelné geometrie.
Jeho zobrazení nesmí být ve výsledku započtené jako dokončené celé okno.
Při nevyřešené poloze či stavu použij jen registr a výřez, nikoli 3D detail.

## Výstup a přenos

Vazby ulož také do nativního kroku **Podklady → Propojení půdorysů a řezů**.
Použij `get_drawing_links_schema`, `record_drawing_links` s aktuální revizí a
`get_drawing_links`. Registr obsahuje původní asset/hash, stránky, výřezy,
geometrii značek, samostatné rozměry a konkrétní důvod chybějící výšky.
Zachovej odlišný návrhový/stávající stav a odděl kandidáty od přijatých údajů.
Uživatel porovná půdorys a řez vedle sebe a potvrdí, odmítne nebo ponechá
nejasné konkrétní přiřazení. **Nevytvářej za uživatele jeho potvrzení.**
Potvrzení vazby nepřebírá rozměry ani neschvaluje budovu. Změna zdrojů nebo
geometrie zneplatní aktuálnost přezkumu, historie musí zůstat zachovaná.

Ulož prohlédnutelnou mapu vazeb, půdorys i řez se stejnými identifikátory,
kótované překryvy, tři zmrazené návrhy, rozdíly, přezkumy a inventář mezer.
Nezakryté části otvorů mohou dát jen dolní mez rozměru, ne celou výšku.
Opakovaný symbol není oprávnění doplnit stejné výšky do všech oken či dveří.
Návrhový otvor nepřenášej jako stávající a zakrytý prvek neznač jako nulový.
Konsenzus o neznámé hodnotě není hotová 3D rekonstrukce.

Ověřené údaje mapuj do skutečného schématu Recipe a jeho referencí; ostatní
uchovej v doprovodném registru. Nepřidávej nepodporovaná pole do nativního
receptu. Technická extruze předchozího 2D testu není zdroj výšky. U změny
modelu znovu proveď nativní preview a zdrojový audit; pouhé uložení mapy
vazeb nebo SVG není provedený 3D přenos.
