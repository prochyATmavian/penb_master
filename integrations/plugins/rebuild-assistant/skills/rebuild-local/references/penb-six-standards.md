# Vybrané metody ze šesti dodaných norem

Použij při práci s návrhovými vlastnostmi ČSN730540-3, periodickou dynamikou
ISO13786, sdílením tepla EN15316-2, lokálním zdrojem EN15316-4-8,
ekonomikou EN15459-1 nebo cyklickou akumulací chladu EN16798-15.
Nejdříve načti `get_penb_extended_methods`; jeho schémata určují aktuální
rozsah a jednotky. Výpočty volá `calculate_penb_extended_method`.

1. Dolož skutečný materiál, vrstvy, zařízení, období a zvolenou metodu;
   syntetický kontrolní případ není doklad skutečného provedení budovy.
2. U materiálů odliš charakteristickou a návrhovou vodivost, vlhkostní
   korekci a konkrétní tabulkový řádek; neaplikuj korekci podruhé na návrhovou
   hodnotu a nezaměň návrhovou zimní teplotu za hodinová klimatická data.
3. U ISO13786 uveď pořadí zevnitř ven, periodu a oba povrchové odpory;
   fyzická kapacita všech vrstev, účinné periodické kapacity obou stran
   a kapacita vzduchu/vybavení ISO52016 jsou odlišné veličiny.
   Výstup odděluje doslovnou fázi Z12 v rovnici26 od fyzikální odezvy Y12;
   porovnávej totožnou veličinu, znaménko a přesnost tisku.
4. Hodinové EN15316-2 vyžaduje přípravu ekvivalentní teploty, nový M2 výpočet
   se změněnou teplotou a dokončení s původní i upravenou odezvou;
   zachovej stejnou zónu, roli, kalendář a hashe vstupů a kontroluj dosažený
   výkon. Nenahrazuj druhý běh vynásobením původní potřeby účinností.
   `emission_hourly_m2_pair` provede oba skutečné M2 běhy pro podporovanou
   jednu venkovní zónu, včetně zahřívacího období a omezeného výkonu;
   předem zkontroluj schéma a identitu základního fyzikálního zadání.
5. EN15316-4-8 rozlišuje palivový vstup, užitečný výstup do místnosti/vody,
   pomocnou elektřinu a dobu provozu; společné palivo neúčtuj dvakrát.
   Opravené fotografie tištěných stran 23 a 31 již umožňují odvození
   ztrát a modulačních korekcí; tyto stránky znovu nevyžaduj.
   Volby `local_generator_loss_factors`, `local_generator_derived_onoff`,
   `local_generator_modulation_corrections` a `local_generator_modulating`
   mají vlastní schémata a přesné podmínky; jmenovitý palivový příkon
   není jmenovitý užitečný výkon a procentní ztráta není poměrná účinnost.
   V modulační větvi jsou sporné rovnice 61/69 pojmenované výslovnými
   variantami bez výchozí volby; kontroluj `energy_balance_closed` i fyzické
   reziduum a neuzavřený výsledek nepřenášej do hlavního výpočtu.
   Shodná spotřeba po ručním zadání odvozené účinnosti do DEKSOFTu ověřuje
   přenos výsledného parametru, nikoli nezávisle jeho odvození.
   Pro nenulové využití pomocné elektřiny použij `local_generator_interval`:
   samostatně zachovej palivo, veškerou pomocnou elektřinu, její užitečný
   podíl, dodané teplo, nepokrytou potřebu a skutečný přebytek do místnosti.
   Užitečná pomocná energie je již v dodaném teple a nesmí se přičíst znovu
   jako další zisk. Doslovná tisková diagnostika a fyzická bilance mají
   odlišné výstupy; konvergence sama nepotvrzuje normový výklad.
   Dodané strany 31–35 doprovodné CEN/TR15316-6-9 jsou čitelné a nevyžaduj
   je znovu. Pro její doložený rozklad zvol výslovně profil
   `CSN-EN15316-4-8:2019-local-generator-TR15316-6-9-AnnexB-profile-v3`
   s politikou `component_losses_at_current_input_TR_B3`: komínová a
   kondenzační procentní ztráta se mění s příkonem, obálka má konstantní
   absolutní ztrátu a větrání závisí na doloženém průtoku. Zachovaný v2
   experiment s interpolací celkového procenta na tuto metodu nepřeznačuj.
   Ověřené vybrané odvození přílohy B není vydaná oprava celého EN.
6. Ekonomické varianty musí mít společnou hranici a horizont, cenovou bázi,
   diskont a explicitní konečnou hodnotu či pojmenovanou interpretaci
   zbývající životnosti; rozpor tisku rovnic3/6 s textem se nezatajuje.
   Diskontovaný globální náklad nenahrazuje prostou návratnost vyhlášky§7.
7. Akumulace chladu zachovává doloženou cyklickou měsíční/roční bilanci
   a přidává tabulkové údaje z již doplněné tištěné strany 15;
   nevyžaduj ji znovu a nezaměň výrobcem doložené parametry za jejich odhad.
   Volby `cooling_storage_product`, `cooling_storage_state_trajectory`,
   `cooling_storage_interval_losses` a `cooling_storage_pump` řeší odděleně
   výrobek, předepsané hodinové tepelné porty, ztráty a čerpadlo.
   Zachovej role a kalendář, zásobu a teplotní/fázové meze, nepokrytou energii
   i znaménka toku; teplo odebrané generátorem není jeho elektřina.
   PCM varianty včetně přechodu při 0 °C nejsou potvrzenou doslovnou metodou
   při nevyřešeném znaménkovém rozporu zdroje; předepsaná
   časová řada není automatický regulátor nabíjení ani získávání tepla do zóny.
   `cooling_storage_dispatch` přidává předepsané řízení, výkonové a průtokové
   meze, nabíjení, skutečné doby běhu a tepelný port do místnosti.
   Předepsaný počáteční stav s kontrolou návratu není nalezení ročního
   periodického stavu; rozliš `cyclic_state_closed`, překročení stavové
   oblasti a nepokryté chlazení. Rovnost fyzické bilance není přijetí PCM.

Ulož skutečný požadavek a výsledek s otisky implementace i podkladů.
Do hlavního zadání přenášej pouze odpovídající doložený operand stávajícím
zdrojovým příjmem; samotný pomocný výpočet nemění projekt ani jeho přejímku.
Pro DEKSOFT použij předem zmrazené stejné vstupy a skutečný nativní protokol;
rozliš nezávislý přepočet od pouhého převzetí ručně zadané účinnosti.
Nevydávej tyto komponenty za úplné pokrytí všech šesti norem ani celého PENB.

Pro skutečné roční zapojení těchto dvou zařízení do zdrojového příjmu,
nových referencí, energetické bilance a PDF načti
[lokální zdroj a akumulaci chladu](penb-local-cold-main.md).

## Solární termika a volba regulované teploty

Pro tyto nové volby a přípravu ENEX načti
[rozšíření funkčního rozsahu](penb-functional-completion.md);
`solar_thermal_monthly` je dílčí měsíční komponenta, nikoli hotové roční
propojení kolektoru, zásobníku a celého PENB.
