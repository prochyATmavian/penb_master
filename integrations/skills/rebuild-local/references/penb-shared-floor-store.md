# Společný kotel, podlahovka a předehřev TV z FVE

Použij pouze pokud aktuální výsledek uvádí metodu
`shared-seasonal-Hi-A24-floor-MethodB-preheater-v1`. Dostupnost nové větve
ověř ve skutečně spuštěné verzi; tato reference sama žádnou metodu nepřijímá.

1. Do našich zdrojových skupin přenes jeden fyzický plynový kotel pro H i TV,
   jeho ID, tepelné výkony pro obě služby a jeden společný časový rozpočet.
   Generátor v souhrnných portech má neutrální `performance=1`; doložené
   sezonní účinnosti H a TV na výhřevnostní bázi patří fyzickému zdroji.
   Nevytvářej dva kotle ani nepoužívej dostupný výkon jako náhradu štítku.
2. Dolož zvolenou mokrou podlahu s regulací podle referenční místnosti,
   příslušnost všech obsluhovaných zón a samostatnou účinnost distribuce.
   Faktor A.24 se použije jednou; stejně musí být doložen původ čerpadel,
   význam jejich výkonu, řízení a provozní kalendář. Průměrný regulovaný
   příkon znovu nesnižuj regulačním činitelem.
3. Zachovej původní hodinové litry TV, teploty vody a vlastníka zásobníku.
   Virtuální reziduální litry pouze předávají sníženou potřebu dohřevu;
   nejsou skutečným odběrem a nesmějí změnit vlastníky trvalých ztrát.
   Příkon patrony patří TV a nesmí být zároveň vykázán jako elektřina čerpadla.
4. Použij standardní preview a pipeline. Výsledková přejímka musí znovu
   ověřit skutečné hodinové knihy zdroje, jeho čas a pomocnou energii,
   původní vodní profil, samostatnou bilanci FVE a MethodB zásobníku,
   znaménkový tok do jeho vlastní místnosti a konvergenci tepelné vazby.
   Nulové jiné vratné teplo se ověřuje ze zdrojových faktorů i knih;
   součet s navzájem vyrušenými toky nestačí.
5. Obě použité reference mají vlastní tepelný výsledek, normové parametry
   a doloženou hydraulickou bázi čerpadla; skutečný sdílený dispečink, FVE
   a zásobník se do nich nepřenášejí. Reference používají původní odběr TV.

Současná vymezená kombinace vyžaduje jeden sezonní plynový zdroj, explicitně
nulové pomocné příkony samotného zdroje, samostatně doložená čerpadla,
souhrnné trvalé ztráty TV a žádné jiné vratné ztráty H/TV. Nepřijímá další
zdroje, baterii, aktivní VZT/CHP ani detailní rozvod. Podporu vícezónového
tepelného a solárního modelu posuzuj odděleně podle jeho aktuální přejímky.
Tyto podmínky nesmějí vzniknout vynulováním skutečně instalovaného zařízení.

Pokud předehřev změní pomocnou elektřinu dohřevu, původní elektrický rozvrh
už neplatí a tato větev jej odmítne. Nevypínej čerpadlo ani neměň kalendář
jen proto, aby kontrola prošla; jde o potřebu jiné výpočetní návaznosti.
Neznámé údaje budovy vyžádej, nepodporovanou metodu předej jako vývojovou
mezeru. Testovací 30kW kotel ani generické parametry zásobníku nejsou
předvolbami pro skutečný dům.

Úspěch této soustavy není přijetím celého PENB. Samostatně zkontroluj všechny
použité metody, protokol A–K, alternativy a opatření podle
[přejímky celého průchodu](penb-full-chain-review.md). Chybějící vykazovací
účinnost TV nesmí být nahrazena účinností samotného kotle; nejdříve dolož
hranici a definici příslušného údaje. Podpis a ověření importu ENEX zůstávají
samostatnými stavy.
