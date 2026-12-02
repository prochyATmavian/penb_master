# Roční těsná recirkulační VZT

Použij pro doložený vyvážený přívod a odvod s recirkulací za ZZT.
Rozliš výrobek bez námrazy a níže popsanou větev s protimrazovou ochranou.
Nejprve přečti [aktivní soustavy](penb-active-systems.md) a aktuální
`get_penb_pipeline_schema`. Původní venkovní/pasivní větev nenahrazuj
recirkulací, která ve skutečné budově není.

## Zdrojové zadání

V `AnnualAHU.central_groups` zvol metodu
`EN16798-5-1-one-central-device-tight-balanced-return-recirculation-v1`
a hranici `balanced_supply_return_post_recovery_recirculation_tight_ducts`.
Skutečné místnosti mají scope
`central_shared_balanced_post_recovery_recirculation_tight_ducts`, jednu
fyzickou jednotku a jednoho vlastníka komponent. Skupina může obsluhovat
i jedinou skutečnou místnost; nepřidávej virtuální zónu kvůli schématu.

`recirculation.actual_supply_flow_by_zone` je skutečný celkový přívod,
nikoli venkovní průtok. Hygienická potřeba venkovního vzduchu zůstává
v původních provozních řadách. Dolož návrhové venkovní průtoky, jmenovitý
přívod, FIX/VARIABLE, regulaci teploty/ZZT a zdroje všech voleb. Čísla
nepřepisuj, aby potřebný venkovní podíl vyšel pohodlněji.

Vybraná ventilátorová hranice používá těsné činitele rovnic25/26 a skutečný
celkový přívod/odvod u jednotky. Specifikuj počet, měrný příkon a výrobkový
podklad společných ventilátorů jednou; nepřidávej jejich kopii pro každou
místnost. Jinou polohu nebo průtokovou hranici ventilátoru tím nepředstírej.
Příslušné referenční ventilátory zachovávají vlastní národní výpočet.

Uveď doložený teplotní rozsah bez námrazy a metodu společného bypassu
teplotního/vlhkostního získávání. Nedosažitelný stav nebo kondenzaci řeš
vlastním zařízením/metodou, nikoli ignorováním požadavku. Potrubní strom
za jednotkou podle [potrubního postupu](penb-ahu-ducts.md) přebírá skutečný
celkový přívod včetně oběhové části.

## Výpočet a přejímka

Řízená rovnice36b má samostatnou doslovnou variantu a výslovný návrh
EPB Center comment10 z2022-10-03. Návrh není oficiální opravou ČSN;
žádnou variantu nepřeznačuj na obecně přijatou českou metodu. Nedosažitelná
teplota směsi není nový zdroj chladu nebo tepla. Samostatnou komponentu
lze prověřit přes `tight_AHU_recirculation`; její vstup není celé roční zadání.

Roční smyčka znovu počítá aktuální návrat, skutečný venkovní podíl, ZZT,
směšování a dosažené cívky. Nativní tepelný port odlišuje venkovní a oběhový
průtok; skutečný přívod určuje výměnu tepla s místností. Původní venkovní
počasí ani objem místnosti se recirkulací nezvětšují.

Ideální ISO potřeba vlhkosti vychází z venkovního průtoku; dosažená vlhkost
ze skutečného celkového přívodu. Vrácená voda není výroba páry. Kontroluj
samostatný předchozí vratný vodní okraj v `moisture_network_audit`; jeho
časová konvence není odhad fyzického objemu potrubí. Generátor páry a
čerpadlo používají vlastní skutečné výrobkové a energetické hranice.

Ověř pevný bod teploty, vody i obou průtoků, součet přívodu proti výrobku,
nepokryté větrání, jednu kapacitu výměníků, jedinou spotřebu ventilátorů
a navazující palivo/elektřinu. Část E potřebuje vlastní čerstvý přepočet
směšování a přívodu. Změna venkovního podílu je odvozená iterace, nikoli
oprávnění měnit zdrojový celkový průtok nebo zařízení.

V G zkontroluj skutečný `recirculation` souhrn a doložené jmenovité údaje;
protokolový jmenovitý průtok jediné jednotky musí odpovídat jejímu výrobku.
Fungující zdrojové propojení ani tento návod nepotvrzují nezávislou normovou
přejímku celé české reference a PENB. Nevyřešené další varianty zůstávají
v aktuálním funkčním inventáři.

## Protimrazová ochrana pevného suchého jádra

Pro skutečnou jednotku s FIX nebo VARIABLE použij hranici
`owned_fixed_dry_core_frost_on_balanced_post_recovery_recirculation`.
Dolož `frost_protection` DIRECT nebo INDIRECT_PREHEAT, pevný režim ZZT
NO_CTRL a skutečný teplotní požadavek přívodu. Zadej nulovou vlhkostní
účinnost výměníku a údaje k vybrané ochraně. Požadavky na odvodní teplotu
a kondenzaci zůstávají v kontrole provozního rozsahu.

Při kladném minimálním podílu čerstvého vzduchu je poměr47b pro vyváženou
jednotku přesně 1. Skutečný venkovní podíl podle38 určuje průtok jádrem
i elektřinu tělesa. V protokolu ověř celkový průtok ventilátorů, průtok
jádrem, množství 77 a 79 a jediný účet elektřiny 90.

## Řízené suché jádro a ochrana proti námraze

Pro stejnou fyzickou jednotku zvol hranici
`owned_controlled_dry_core_39_48_on_balanced_post_recovery_recirculation`
a řízené ZZT. Dolož režim DIRECT, INDIRECT_BYPASS nebo INDIRECT_PREHEAT.
Při obtoku se skutečný venkovní podíl odvodí ze stavu po omezení 48c.
Při předehřevu se společně řeší výkon tělesa, stav jádra a podíl 38.
Jediný přípustný bod je podmínkou této metody. Omezení příkonu tělesa
zůstává požadavkem i v hodině, kdy směs dosáhla požadované teploty.
Výklad 36b podle návrhu EPB Center zůstává samostatnou zdrojovou volbou.

## Ochrana vratným vzduchem před výměníkem

Zvol `owned_upstream_frost_return_dry_balanced_central_device` a vyplň
`upstream_frost_return` pro doloženou odbočku před odvodní stranou ZZT.
Zadej skutečný podíl vratného proudu, účinnost suchého jádra při
skutečných průtocích za chodu a doloženou mez odpadního vzduchu.
Místo přímo doložené účinnosti lze zadat `dry_core_curve` s výrobkovými
koeficienty a mezemi přívodu a poměru odvodu k přívodu. Použij jen jednu
z těchto možností. Křivku mimo doložený rozsah neextrapoluj.

U vlhkostního jádra zvol
`owned_upstream_frost_return_moisture_balanced_central_device` a zadej
doložené účinnosti tepla a vlhkosti při stejných
skutečných průtocích a samostatnou hodinovou elektřinu zařízení.
Tato volba vyžaduje pomocný pohon bez přenosu tepla do obou proudů.
Místo zadaných účinností lze u pevně řízeného rotačního jádra nebo OTHER
zadat `core_product` a doložit `core_product_upstream_application_basis`
pro skutečný smíšený vstup a nerovné průtoky. U rotoru použij venkovní
klima pro D.5, skutečnou směs pro 44 a vlastní dobu chodu pro elektřinu
pohonu. Pro OTHER použij doloženou volbu 45b nebo informativní nulovou B.7.

Pro kapalinový okruh použij suchou variantu s `core_product`, doloženou
oblastí smíšeného vstupu a `liquid_loop_88b_actual_core_basis`. Tato volba
počítá příkon čerpadla z celého skutečného přívodu jádrem a tepla, které
skutečně předal okruh. Teplo přinesené vratným vzduchem patří do směsi
před jádrem. Při řízení teploty ověř skutečný stav po omezení podle 39
a jediný roční příkon čerpadla ve větrání.

U rotoru s proměnnými otáčkami dolož `rotary_upstream_D2_basis` a
definující řešení D.1. Podle 34 se stanoví požadavek před protimrazovým
směšováním. Do D.2 patří původní venkovní teplota, zatímco dosažený
stav jádra vychází ze skutečné směsi. V protokolu ověř rozsah otáček
a skutečnou spotřebu pohonu. Výměník nemusí dosáhnout teploty požadavku D.2.
Přenos vody ověř na obou proudech. Voda předaná výměníkem vstupuje
do úpravy přívodu před cívkami a nesmí vstoupit podruhé do účtu zvlhčovače.
Tato varianta má odvodní ventilátor před odbočkou, přívodní ventilátor
za úpravou vzduchu a žádný přenos tepla odvodního motoru do vzduchu.

Přívod výměníkem zůstává celý, odvod výměníkem se o vratný proud sníží.
Kontroluj skutečnou teplotu odpadního vzduchu a vodní bilanci směsi.
Z této topologie nevyvozuj elektrický předehřev ani výpočet množství 79
pro směšování za výměníkem. Návaznost na samostatnou českou referenci
vyžaduje vlastní přejímku.

Pro řízený obtok OTHER před výměníkem nastav skutečnou cílovou teplotu
přívodu, oblast použití pro smíšený vstup a nerovné průtoky a pro nenulový
přenos vody dolož `other_upstream_A7_basis`. Mapa 45b používá polohu
obtoku dosaženou podle 39, rychlost 43 a skutečný stav po směšování.
Informativní B.7 je zvláštní nulová větev. Protokol uvádí skutečný rozsah
podílu vzduchu jádrem a roční přenos vody. Samostatnou národní referenci
ověř podle jejího vlastního zadání.
