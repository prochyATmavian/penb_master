# Společná hodinová kniha OZE, KVET a akumulace

Použij při více výrobcích, odděleném pořadí tepla/elektřiny, baterii KVET,
přímém OZE ohřevu vytápění či více TVsys, nebo exportu po akumulaci.
Nejde o samostatný projektantský program FVE od DEKSOFTu.

1. Načti `get_penb_renewable_dispatch_contract`; používej skutečné schéma.
2. Výrobu poskytne příslušná zdrojová metoda: FVE EN15316-4-3, KVET
   EN15316-4-4, ostatní doložený čistý výrobní port; nefabrikuj hodinovou
   výrobu z roční spotřeby nebo srovnávacího výsledku.
3. Nastav `renewables.value.calculation.renewable_hub`; konfiguraci potom
   převeď obvyklou pipeline. Samotný komponentový nástroj
   `calculate_penb_renewable_dispatch` nepočítá budovu ani celý PENB.
4. Každý fyzický výrobce, zásobník i příjemce má jedno ID a jeden vlastnický
   záznam. Obě pořadí obsahují každý zdroj právě jednou. DC/AC bod připojení,
   účinnosti, výkony a počáteční/periodické stavy musejí mít podklad.
5. `native_PV_producer_id` váže původní FVE metodu na čistý AC port;
   DC odběr vyžaduje samostatně doloženou DC výrobu před měničem.
   Nová kniha vlastní celé rozdělení, nekombinuj ji s druhým legacy
   bateriovým ani přebytkovým dispečerem pro stejné zařízení.
6. `native_CHP_producer_id` propojí současnou nativní heat-led KVET v
   `active_systems.chp` s jediným výrobcem nové knihy: původní metoda
   přepočítá skutečnou potřebu, palivo a vlastní spotřebu; elektřina se
   rozdělí novým pořadím a může nabíjet vlastní baterii. Pro samostatný
   již vypočtený port slouží `bind_penb_chp_renewable_producer`.
   Nativní regulátor je bez tepelné akumulace; nezaměň jej s regulátorem
   nabíjení zásobníku. Tepelný port úpravy vlhkosti má vlastní službu a doložené pořadí;
   nezaměň jej s vytápěním. Elektrické odběry vlhkosti a chlazení zůstávají
   ve vlastních sloupcích.
7. Tepelné vazby jmenují skutečné zóny a H/TV/teplo pro vlhkost; jeden zónový port nelze
   přiřadit dvakrát. TVsys mohou mít odlišné HotWater teploty, ztráty a
   záložní zdroje. Přednost TV, poměrné rozdělení uvnitř stejné služby a
   pozice přímého ohřevu vůči elektrické spotřebě jsou výslovné regulace.
8. Sdílený vrstvený zásobník používá existující EN15316-5 Method A, jediný
   výkonový rozpočet a skutečné okolí; ztrátový port patří jedné zóně.
   Neoznač vložený výkon za jmenovitý výkon zařízení.
9. Výstupy kontroluj podle hodinové fyzikální knihy, zdrojového fA a
   následného M6/B/C/G. Exportní benefit je volitelný, jen po všech
   skutečných odběrech a akumulacích; fA KVET se nesmí zaměnit s nulou PV.
10. Obě reference nezdědí skutečnou výrobu ani baterie a při více TVsys
    zachovají příslušné provozní potřeby. Netvrď plnou shodu PENB z
    úspěšné bilanční kontroly; živé číselné porovnání DEKSOFT eviduj zvlášť.

Podklady: ČSN EN ISO52000-1:2018 + Opr.1:2023, 9.5/9.6/11.6/příloha E;
ČSN EN15316-5:2026; vyhláška264/2020 ve znění222/2024; oficiální
ENERGETIKA story184,228,250 (samostatné priority, přímý ohřev a baterie).
