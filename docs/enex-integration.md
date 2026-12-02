# ENEX – pracovní export a místní ověření

Odložené je autentizované odeslání do ENEX. Místní kontrola dodaného XSD
funguje. Získání aktuálního oficiálního XSD a číselníků a ověření
mapování exportu podle nich zůstává součástí implementace.
`backend/penb_enex.py` připravuje `enex-draft.xml` ve struktuře pozorované
v Energii2026LT a `enex-export-audit.json` s konkrétními vynechanými poli.
Nový výpočet je přidává do souborů a replay ZIP; export ze starého uloženého
výsledku do nové složky připraví:

```
.venv/bin/python scripts/export_penb_enex.py cesta/result.json --output-directory nova-slozka
```

Export nepřebírá hodnoty ani kontakty výrobce. Podklady `document_data.enex_export`
mohou explicitně dodat kód účelu, typu budovy, přesný rok a mapování typů
konstrukcí; neznámé údaje se vynechají a objeví v auditu. Není potvrzena úplnost
payloadu, XSD, číselníky ani import; žádný přístup do ENEX nyní není vyžadován.
Pokud nejsou známé kódy všech nenulových energonositelů, podíly se neexportují
namísto přenormalizování jen elektřiny a plynu. Výrok o splnění vyhlášky se
bez přejímky nevytváří; klasifikace ve výstupu je pracovní a audit ji tak označuje.

Pro samostatný solární zásobník se studeným startem ověřuje export počáteční
a konečný stav vrstev a soulad hodinové a roční bilance. Do pracovní položky
výroby se zapisuje jen teplo dodané na vytápění nebo teplou vodu, pokud je
doložený kód a právě tato hranice vykazování. Konečná zásoba se k dodávce
nepřičítá.

Oficiální vstup: https://enex.mpo.gov.cz/ – požaduje číslo oprávnění energetického specialisty a heslo.

Aktuální veřejné importní XSD ani dokumentované veřejné API nebylo dohledáno; nenahrazujeme je vlastními názvy XML polí.

MPO v odpovědích zveřejněných 1. 11. 2025 odkazuje návody pro hlášenky, opravy, adresy a povinné přílohy do účtu ENEX, záložky **Nápověda**: https://mpo.gov.cz/cz/energetika/uspory-energie/energeticti-specialiste/casto-kladene-dotazy/casto-kladene-dotazy--277131/ .

Primární dokumentace DEKSOFT potvrzuje XML import a obdržení XSD od MPO 9. 12. 2021; stáří dokumentace neprokazuje platné rozhraní roku 2026: https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/nzu/story-174 .

Pro dokončení je třeba z aktuální Nápovědy specialisty získat platné XSD či dokumentovaný vzor XML, číselníky, pravidla příloh a povolenou zkušební cestu; heslo není třeba ukládat do projektu ani sdělovat do chatu.

Veřejná [metodika MPO, část 5](https://mpo.gov.cz/assets/cz/energetika/uspory-energie/energeticti-specialiste/informace-pro-energeticke-specialisty/2025/10/Metodika-vykon-cinnosti-ES-listopad-2025.pdf)
popisuje XML i náhradní vyplnění tabulek. Pro lokální technickou přejímku
potřebujeme od správce ENEX produkční schéma standardní hlášenky PENB,
všechna připojená XSD, hodnoty a verze číselníků, jednotky a podmíněně
povinná pole. [Kontakt správce ENEX](https://mpo.gov.cz/assets/cz/rozcestnik/ministerstvo/o-ministerstvu/2024/9/Informacni-koncepce-MPO.pdf)
je `enex@mpo.cz`.

Potom je nutné implementovat přesné mapování, ověřit lokální XSD validaci, jednotky a číselníky a autorizovaným testovacím importem porovnat stejné hodnoty s protokolem.

`protocol-data.json` je místní pracovní výstup a `enex-handoff.json` předávací přehled; ani jeden není ENEX XML ani dokladem přijetí či vydání průkazu.

## Pozorovaný nativní export 25. 10. 2026

Po dokončeném čistém opakování syntetického případu BG27 byl lokálně získán nový nativní export z programu **Energie 2026.0 LT**, včetně výsledků hodnocené i referenční budovy. Otisk zdrojového XML je `c788194d56db993b9fb21b622b9186fb00d093b0b0436a7e40a39a8f1b28ffb0`. Vlastní [mapa pozorovaných polí](../artifacts/penb-delivery-2026-10-25/pipeline/enex-native-field-map.json) obsahuje strukturu, kandidátní jednotky, vazby na naše výsledky a `DocumentData` a nevyřešené rozdíly. Hodnoty budovy ani kontaktní metadata v ní nejsou převzaty.

Zdroj má kořen `penb`, 45 různých cest elementů a 50 různých hodnotových či atributových cest. Nemá namespace, odkaz na XSD ani samostatnou verzi schématu; verze v `identProgramu` označuje program. Pozorované počty zón, konstrukcí a zdrojů neurčují obecné kardinality, povinné položky ani úplný číselník. Kontakty uvnitř `identProgramu` nejsou údaje energetického specialisty a nesmějí se převzít do podpisové části našeho protokolu.

V tomto exportu `celkovaDodanaEnergie`, `neobnovitelnaPrimarniEnergie`, `vytapeni` a `teplaVoda` odpovídají měrným ukazatelům v kWh/(m²·rok). Přímé převzetí našich ročních kWh by způsobilo chybu o energeticky vztažnou plochu. Jednotky nejsou přímo uvedeny v XML; mapa rozlišuje potvrzení doprovodnými nativními protokoly od pouhého kandidátního významu. Referenční pole vyžadují výslovnou vazbu na účel reference; klasifikační referenční primární energie není obecně totéž jako surová primární energie referenčního výpočetního případu.

Otevřené zůstává zejména kódování účelu, typu budovy, konstrukcí, zdrojů a energonositelů, samostatný rok uvedení do provozu a pravidla zpracování chybějících údajů. `jmenovityPrikon` zdroje TV v tomto vzorku odpovídá položce označené v RTF jako jmenovitý tepelný výkon; tento rozpor názvu příkon/výkon se nesmí zobecnit bez potvrzení významu. Jednotku W/kW pole `osvetleniCelkovyPrikon` tento případ spolehlivě nerozlišuje. Dostupný provozní výkon zdroje ani roční energie osvětlení nenahrazují chybějící jmenovitý či instalovaný příkon.

Jde o mapování jednoho pozorovaného exportu, na kterém je založen nový pracovní adaptér; nebylo získáno úplné aktuální XSD ani provedena XSD validace či autorizovaný import. Export sám nepotvrzuje normovou správnost výpočtu, přijetí ENEX ani možnost vydání PENB.

Aktuální pracovní adaptér převezme instalovaný příkon osvětlení dané zóny z doložených údajů části G, pokud není zadán samostatně pro ENEX. Oba vstupy používají kW. Pokud jsou zadané oba a liší se, adaptér položku vynechá a v auditu označí rozpor. Jednotku a význam položky v oficiálním rozhraní ještě musí potvrdit jeho specifikace. Archivní verze exportu se přehrávají podle původních pravidel.

Aktuální export může u zóny převzít hodnotu n50 přímo z doloženého tlakového
modelu. Pokud se samostatný údaj ENEX od hodnoty použité ve výpočtu liší,
atribut se vynechá a audit uvede rozpor. Běžná provozní infiltrace se
nepoužívá jako zdroj n50.

Nové exporty uvádějí u konstrukcí k zemině konstrukční U. Ekvivalentní
prostup U_g zůstává v energetické bilanci obálky. U sezonního elektrického
TČ lze použít výslovný faktor a ID aktivní výpočtové větve samostatně pro
vytápění a TV. Export zapisuje faktor × 100 po ověření shody se zadaným
výpočtem. Pořadí zdrojů a větrání vychází z uložených nativních XML Energie
a DEKSOFTu. Archivní verze exportu zachovávají původní pravidla.

## Lokální kontrola XSD

Volitelná kontrola číselníků používá JSON se `source_basis` a `values`.
Pod `values` jsou seznamy hodnot podle kategorie, například `purpose`
nebo `heating_source_type`. Úplný seznam kategorií vrací `/api/penb/enex`.
V příkazové řádce použijte `--codebook cesta/ciselnik.json` a v API pole
`codebook`. Výsledek odděluje `xsd_valid` od `local_codebook_check` a u
chybných hodnot uvádí cestu XML. Kategorie nalezená v XML bez dodaných
povolených hodnot je označena jako nepokrytá. Otisk popisuje použité
hodnoty a jejich zdroj, nikoli oficiální schválení číselníku.

Příkaz pro export i příkaz pro kontrolu již vytvořeného XML podporují
stejný lokální balíček XSD. Závislosti se uvádějí opakovaným parametrem
`--dependency` relativně k adresáři vstupního schématu.

Stejnou kontrolu nabízí místní `POST /api/penb/enex/validate-local-xsd`.

Pro konkrétní dokončený výpočet použijte
`POST /api/projects/{project_id}/penb/pipeline/{job_id}/validate-enex-xsd`.
Tělo obsahuje pouze XSD, volitelné závislosti a číselníky. Server načte vlastní
`enex-draft.xml`, ověří jeho SHA-256 z manifestu a vrátí výsledek s ID projektu
a běhu. Kontrola používá dodané schéma a vrací samostatný výsledek.
Pole `xml_base64` a `xsd_base64` obsahují původní bajty souborů v Base64.
Volitelný objekt `dependencies_base64` mapuje relativní názvy závislostí na jejich původní bajty v Base64.
Odpověď uvádí otisky souborů, výsledek validace a případné chyby.

```
.venv/bin/python scripts/export_penb_enex.py cesta/result.json --output-directory nova-slozka --xsd cesta/schema.xsd --dependency codebook/types.xsd
```

Audit uchovává otisky XML, hlavního XSD i závislostí a uvádí řádek,
cestu XML a typ validační chyby. Neshoda se schématem zachová pracovní
export a vrátí kód 1. Chybějící závislost nebo neplatné schéma vrátí kód 2.
Balíček přijímá jen výslovně uvedené lokální soubory. Vnořené schéma může
odkazovat do sousedního adresáře v rámci balíčku, například
`../codebook/types.xsd`. Odkazy mimo kořen balíčku se odmítnou.
Úspěch lokální
kontroly nepotvrzuje původ schématu ani aktuálnost číselníků MPO.
