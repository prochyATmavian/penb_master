# Zdrojové H a doporučení v hlavním dokumentovém průchodu

Použij při požadavku na celý PENB, když hlavní pipeline má současně posoudit
zdrojovou Study a společný doporučený balíček; dostupnost ověř živým schématem
`get_penb_h_document_schema`, nikoli jen přítomností tohoto návodu.

1. Zachovej celý zdrojový příjem H1 a dvacet skupin vstupů. Tento rozsah
   připouští právě jednu proveditelnou FVE variantu a tři **dodané** posudky
   konkrétních instalačních/připojovacích překážek pro ostatní rodiny.
   Chybějící výpočetní provider, neznámé místní podmínky ani nevýhodná cena
   nejsou technické NE; takový případ zůstane blokovaný.
2. Přes `record_penb_h_document_source_input` registruj celé typované posudky,
   cenu **celé kombinace** a informace J o realizaci, nákladech a financování.
   Údaje přepisuj z doložených zdrojů; odborný posudek ani jeho autora si AI
   nevytváří. Každé nové ID je neměnné a původní soubory se kontrolují znovu.
3. Každou vrácenou úplnou hodnotu samostatně dolož běžným `record_source_data`:
   právě celý `registry_target`, documented/use/whole_building ve správném
   stavu, skutečné source_refs a aktuálně přečtené PageReviews s fact_id.
   Registrace sama Fact nevytváří a pravdivost odborného závěru nepotvrzuje.
4. Stejným způsobem registruj `CombinationContext` s odkazy na celé návrhy,
   cenu kombinace a J; `preview_penb_h_recommendation` z něj sestaví plný
   doporučený Package. Tento přesný Package registruj běžným
   `record_penb_measures_proposal` a dolož jeho celý Fact i stránky.
   Nesčítej úspory samostatně počítaných opatření ani jejich srovnávací investice.
5. Registruj `HDocumentPlan` pod registration_id shodným se study_id, dolož
   celý vrácený Fact a stránky; všechny návrhy, kombinace a J připrav **před**
   ročními výpočty. Po změně podkladů neobnovuj platnost starých výsledků
   přepsáním revize nebo kontrolního součtu.
6. Hlavní `preview_penb_pipeline` a `run_penb_pipeline` zavolej se stejným
   `alternative_study_id`, právním účelem, revizí a přesným doporučeným
   Package. Preview hash patří celému požadavku. Samostatná kandidátní H2
   úloha hlavní dokumentový průchod nenahrazuje.
7. Sleduj skutečný job. H2 před/po i hlavní výpočet ukládají nativní výsledky
   před následnou kontrolou. Pozdější chyba přenosu či reportu není důvod
   znovu slepě počítat rok; nejdřív určete konkrétní změněný vstup/verzi.
8. Výstup musí čerstvě propojit čtyři H závěry s jejich zdroji, vlastní energie
   a fyzické peněžní knihy proveditelné varianty, společné doporučení a J.
   Úplný nepodepsaný PENB označ jen při skutečném
   `pipeline_readiness.can_generate_complete_unsigned_penb=true` a ověřeném
   klientském PDF. Podpis K zůstává prázdný a ENEX import je odložené TODO;
   dílčí source/cashflow PASS ani počet testů toto označení neopravňují.

Přenosný nativní záznam slouží k novému přezkumu přesných vlastních vstupů
v odděleném procesu; uložené PASS není autorita a produkční databáze se při
přezkumu nepřepíná. Zkouška na syntetických podkladech nedokládá skutečný
stav konkrétní budovy ani úplnou shodu všech metod s komerčním softwarem.

Před porovnáním stejného zadání s DEKSOFTem nebo Energií nejprve ověř
[skutečnou přenositelnost vstupů a omezení licence](penb-vendor-input-compatibility.md).
