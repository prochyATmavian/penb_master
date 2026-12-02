# Jeden vrstvený zásobník pro solární ohřev a dohřev TV

Použij pro současnou MethodA podle ČSN EN15316-5:2026 / EN15316-5:2025;
nejprve načti živé schéma `get_penb_pipeline_schema.solar_thermal` a
`get_penb_extended_methods`. Samostatná starší homogenní MethodB zůstává
samostatnou větví a její vstupy se nepřejmenovávají na vrstvený zásobník.

## Samostatná tepelná komponenta

`calculate_penb_extended_method(operation=stratified_thermal_store,...)`
(HTTP `POST /api/penb/thermal-storage/stratified`) vyžaduje jeden fyzický
zásobník, skutečné objemy/ztráty jednotlivých vrstev, přípojky, řídicí
teploty a priority zdrojů. Každý zdroj má jednu identitu a jeden dostupný
tepelný rozpočet po omezení výkonem a délkou kroku. Dostupné teplo není
automaticky spotřebovaná elektřina, palivo ani výroba FVE.

Odběr TV, podmíněný odběr cirkulace, odběr H, přijetí solárního tepla,
dohřevy a podepsané ztráty tvoří jeden stavový krok. H se odebírá ze
skutečně vybrané vrstvy; dohřev ovlivňuje svou vrstvu a vrstvy nad ní.
Po každém vstupu se vyrovnají teplotní inverze. Případná oprava souběžné
TV podle rovnice17 spotřebuje tentýž rozpočet zdroje; nevytváří druhou
zásobu vody. Objemově příliš velký odběr vyžaduje kratší skutečný krok.

Rozliš `prescribed_initial_temperatures` pro diagnostiku a
`periodic_temperatures` pro opakovaný interval; počáteční teplo nepřidávej
do roční výroby. Záporná ztráta je příjem tepla z okolí a není solární
výrobou. Samostatná komponenta ještě nedokládá palivovou/elektrickou knihu
ani přijetí celé metody či PENB.

## Zapojení do hlavního hodinového výpočtu

Pro vybranou přípravu TV použij
`layout=integrated_solar_resistance_DHW_MethodA` a `method_a_store`:

1. Zadej tentýž fyzický objem, vrstvy, ztráty a teploty v kolektorovém
   i zásobníkovém rozhraní; rozporné dvojí popisy se odmítají.
2. Dolož přímé odporové patrony s účinností1, jejich priority, polohy,
   zapínací/vypínací teploty a dostupnost každé ze8760hodin.
3. Souhrnný `hot_water.storage_l` nastav na0, protože vrstvená MethodA
   tento zásobník nahrazuje; původní rozvody zůstávají zachované a jejich
   tepelná potřeba se odebírá ze společného zásobníku právě jednou.
4. Umístění `thermal_zone_air` musí uvést skutečnou `thermal_zone_id`;
   používá její aktuální teplotu a podepsané vratné teplo vstoupí do M2.
   U `unheated_fixed_ambient` se vratné teplo do budovy nevymýšlí.
5. Kolektor a celý krok zásobníku se řeší ze stejného předchozího stavu;
   vratná teplota kolektoru musí odpovídat konečnému stavu po dohřevu.
   Zkušební iterace nespotřebovávají další fyzickou energii.
6. Skutečný elektrický příkon patron vstupuje do potřeby TV před alokací
   samostatné FVE/baterie. Jde o běžné síťově připojené řízení teplotou,
   nikoli o tvrzení, že patrona odebírá pouze přebytek FVE.
7. `onsite_solar_thermal` vykazuje přijaté kolektorové teplo včetně
   skutečných ztrát zásobníku, elektřina dohřevu má vlastní vstup a
   nevyřízený odběr dostane původní navazující zdroj. Reference skutečný
   solární zásobník a jeho patrony nepřebírají.

Pro obě reference zůstává zachovaný skutečný fyzický objem a umístění
zásobníku. Nulový skutečný agregát není nulový objem: referenční výpočet
nad fyzickým objemem použije svou předepsanou ztrátu a původní referenční
plynový zdroj; skutečný kolektor a patrony do něj nepřecházejí. Vratné teplo
nádrže patří do její místnosti, nikoli automaticky podle podílu odběrů TV;
příslušná reference musí mít vlastní zpětný přepočet místnosti a čerstvou
reprodukci `reference_physical_storage_audit`.

Pro tabulku G dolož v `solar_thermal.reporting` skutečný typ a počet
kolektorů, celkovou plochu apertury a zda účinnostní parametry výrobku
používají hrubou plochu nebo aperturu. Plochy nezaměňuj ani nepřepočítávej
bez výrobkového podkladu. Zvol a zdrojově popiš `gain_boundary`:
`method3_store_inlet` je přijaté kolektorové teplo podle tabulky14 metody3;
obsahuje následné ztráty zásobníku, ale žádné teplo elektrického dohřevu.
`solar_only_store_outlet` je výstup pouze solárního zásobníku bez jeho
ztrát a je přípustný pouze ve větvi bez vnitřního dohřevu. Celkový odběr
smíšeného zásobníku se nesmí označit za solární. Chybějící údaje znamenají
neúplně doloženou instalovanou soustavu, nikoli „X / není instalována“.

Společná TV se vykazuje jednou s původním odběrem vody, fyzickým objemem,
podepsanou výměnou a tepelnými vstupy všech zdrojů. Palivo ani pomocná
elektřina nejsou jmenovatelem tepelné distribuce/akumulace; patrona má svůj
samostatný vstup AC před FVE. Solární soustava zůstává ve vlastní tabulce G.
Vykazovací hranice je výslovná konvence; její číselná konzistence sama
neuděluje normovou přejímku ani právo vydat celý PENB.

Tato konkrétní hlavní větev je pouze pro TV; společný H/TV zásobník,
přebytkový regulátor, vnější elektrický výměník a kombinace s aktivní VZT
či kogenerací vyžadují vlastní skutečné propojení. Nepřeznačuj je na tuto
větev. Starý `pv.immersion_kw` ani samostatný `thermal_preheater` nesmějí
tutéž vodu či patronu započítat znovu.

Zachovej zdrojové rovnice, interpretace, periodickou hranici, všechny
elektrické/tepelné porty a aktuální přejímku. Kontrola bilance, komponentní
testy či pracovní PDF nejsou samy nezávislou normovou přejímkou celé
solární metody ani oprávněním vydat PENB.
