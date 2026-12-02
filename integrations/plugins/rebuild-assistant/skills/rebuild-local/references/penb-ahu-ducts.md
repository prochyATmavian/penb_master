# Tepelná výměna těsného přívodního potrubí

Použij při skutečném nenulovém prostupu tepla za výstupem aktivní VZT;
nejdříve přečti [aktivní soustavy](penb-active-systems.md) a živé schéma
`get_penb_pipeline_schema`. Volitelná rodina `supply_ducts` patří výhradně
do `ventilation.value.pipeline_systems`, nikoli do vytápění.

Pro každou použitou roli připrav vlastní síť, zdroj, kalendář a vazbu na
její VZT. Uveď skutečné cesty a pořadí úseků, H ve W/K a zdroj parametrů.
Jeden společný kmen nelze zopakovat jako nezávislý úsek každé větve.
Příprava příští revize převáže pouze fyzický/provozní kontext; nesmí měnit
výrobek, časové řady ani parametry, aby prošel výpočet.

Společný přívod před rozdělením zadej do `shared_trunks`. Každý kmen má
své fyzické ID, jedinou `physical_central_device_id` z použité central_groups
a přesný inventář navazujících místností. Jejich cesty odkazují na
`shared_trunk_id`; vlastní seznam úseků může být prázdný, jde-li přímo
o rozdělení proudu. Kmen se počítá jednou z celkového skutečného průtoku,
teprve potom jednotlivé větve ze svých průtoků. Jednotlivé aktivní větve
musí mít shodný zdrojový vstupní stav. Vypnutá větev nesmí naředit společný
proud ani vytvořit vlastní kopii tepla nebo zařízení. Vnořený společný
kmen odkazuje na `upstream_shared_trunk_id`; použij skutečný acyklický strom
téhož zařízení. Inventář každého nadřazeného kmene musí přesně pokrývat
přímé větve a všechny navazující kmeny bez překryvu. Pořadí zadání seznamu
nenahrazuje fyzickou návaznost a cyklus se nesmí obcházet kopiemi.

Vybraná větev zachovává těsný průtok a vodní obsah. Vnější úsek má vlastní
8760hodinovou teplotu okolí; vnitřní má skutečnou přijímající zónu a používá
její právě vypočtenou teplotu. Podíl konvekce a sálání potřebuje vlastní
zdroj. Nezadávej vnitřní okolí náhradní řadou ani neexistující místností.
Kondenzace, netěsnost a recirkulace vyžadují další samostatné metody.

Řízení této větve cíluje výstup jednotky před potrubím. Do místnosti vstoupí
skutečně dosažená teplota po všech úsecích. Teplo předané okolí je opačný
znaménkový tok: studené potrubí může místnost ochlazovat i při nulových
ostatních vnitřních ziscích. Nezastřihuj jej na nulu a nenahrazuj jej záporným
ziskem osob, fiktivní úsporou paliva nebo dalším příkonem ventilátoru.
Jiný regulátor, který cíluje místnost za potrubím, se tímto nastavením
nepředstírá; komponenta umí inverzi teploty, nikoli automaticky další zdroj.

Ověř `post_AHU_distribution`, pořadí a bilance cest, aktuální okolí,
`signed_room_system_heat_audit` a konvergenci obou pokojových tepelných
podílů. Část E bez ostatních zisků znovu předpovídá potrubí podle vlastního
teplotního průběhu. Odstraňuje se pouze předchozí iterace stejného zdroje;
jiný samostatný znaménkový zdroj nelze tiše sloučit a ztratit jeho původ.

Zdrojový recept a opačné tepelné porty mají vlastní otisky. Nevkládej hash
celého fyzického modelu zpět do jeho vnořeného portu: vznikla by kruhová
závislost. Kontext použitého modelu zůstává samostatně kontrolovaný.

M5 Table27 a nativní tepelná konvence M2 mohou mít odlišné objemové
kapacity vzduchu. Zachovej oba předepsané operandy a zkontroluj zveřejněný
`native_minus_AHU_duct_heat_convention_kwh`; rozdíl nevyrovnávej vymyšleným
vratným teplem. Souhrn v části G je zdrojový údaj, nikoli samostatná normová
přejímka tohoto rozhraní nebo důkaz úplnosti PENB.

U samostatně zadané referenční centrální jednotky s těsnými větvemi lze
doložit `central_groups[].reference_fan_design`. Uveď jmenovitý průtok
jednoho ventilátoru, počet ventilátorů se stejným průtokem a původ údaje.
Pro každý krok je základem součet průtoků větví na společném ventilátoru
podle přílohy 1 odst. 8 a 9 vyhlášky 264/2020 Sb. Výsledná elektřina se
rozdělí do zón v poměru jejich průtoků. Tím je doložena ventilátorová
část. Tepelná a vlhkostní metoda reference mají vlastní podklady.
