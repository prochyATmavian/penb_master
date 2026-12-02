# Kontrola výsledku a omezení

- Vstupní soubory jsou uložené beze změny a jejich hashe odpovídají; jeden nový dům nepřepsal jiný projekt. Opakování příjmu nezaloží druhou kopii stejného balíčku.
- Každá oprava má původ, parametry a nejistotu. Chybějící data se nevydávají za měření.
- U každé modelace včetně IFC a RoomPlan je zkontrolované skutečné fotografické pokrytí všech fasád. Pokud fotografie chyběly nebo nepokrývaly všechny strany, je doložený vlastní pokus agenta dohledat snímky na internetu: hledané strany, dotazy, datum, zdroje a výsledek. Každý použitý snímek má ověřenou polohu i viditelné znaky správné budovy, původ a přiřazení k částem. Nedohledané pohledy zůstávají mezerou; aktuální záznam ani úplný inventář otvorů nenahrazuje fotografické pokrytí. Při úplných fotografiích není další hledání nutné; výslovný zákaz internetu je zaznamenané omezení.
- Rigidní registrace zachovává měřítko a Z; uvádí rezidua a zbylé odchylky, nikoli absolutní přesnost domu.
- Rozdělení zón pokrývá podlahu, otvory mají hostitele/protější strany a doplněné hranice jsou označené. Čtyři libovolné stěny nejsou důkaz uzavřené místnosti.
- Střešní sklon má doložený zdroj. Hřeben nad rovnou částí se nesmí vydávat za změřený; rovná stropní úroveň z horních hran je proxy, dokud není doložený skutečný strop.
- Vlastní dům je z mapového DSM vyjmutý; soused dvojdomu zachovaný. Okolí má platný podpis aktuálního domu a registrační audit.
- Vizuální obálka a energetické zóny jsou oddělené. Stropní vizuální balík nevyřeší tepelné návaznosti. Příznak energy_applied=false u zeminy/souseda je skutečné omezení exportu.
- Web není autonomní vision inference služba; nová interpretace fotografií probíhá v Codexu. Uložený recept lze opakovat deterministicky, nové AI posouzení nemusí dát stejné anotace.
- Výstup obsahuje odkazy na model/půdorysy, důležité nejasnosti a stav simulace. Neříkat hotový energetický model, pokud validace nebo fyzikální okrajové podmínky chybí.

Při chybě importu se nejprve opraví formát a výchozí souřadnice. Při rozporu scanu a fotografie se uchovají oba zdroje a vyhledá se korespondence nebo kontrolní měření. Při 409 se načte nová revize. Není dovoleno mazat měření nebo měnit měřítko jen kvůli vizuálně přesvědčivému výsledku.


## Dokumentová větev a register zjištění

- Pro vstup pouze z PDF/fotek není vyžadovaný model_path. Příjem dává mapování filename/hash → asset_id a bezpečné opakování.
- Trasování používá celý list a kalibrační délku, obrazové Y se převrací; půdorys je CCW. U výřezů je zaznamenaný zpětný převod. Polohy a rozměry nejsou opis ze syntetického příkladu.
- Stávající stav je oddělen od návrhu opatření; třetí patro, skrytá dispozice ani návrhové U se nepřebírají bez zdroje nebo explicitního odhadu.
- Každý odhad je dohledatelný v receptu a get_reconstruction_report. missing/conflict mají konkrétní další krok; neposouzené téma není označené jako známé. Po změně zdrojů nebo geometrie report zastará.
- Chybějící metrická kotva blokuje tvrzený metrický model, nikoli příjem, prohlížení a přehled chybějících údajů.
- V UI fungují model, výběr podlaží, příčky, zdrojové odkazy a stažení reportu. Aktuální replay obsahuje reconstruction-report.json.

- Při známé poloze má model aktuální terén/ortofoto/okolní zástavbu ČÚZK. Při chybějícím okolí je uveden konkrétní důvod. Dokumentová větev používá výškovou kotvu s nejistotou, nikoli fingovaný fotografický terén. Vedlejší nevybudované části nezmizely odečtením celého mapového prvku.

- Každý model má povinné sedmibodové posouzení vnějších podmínek a aktuální environment-assessment.json. Samostatně je označené, zda jsou podmínky skutečně zapojené do solveru; konstantní zemina ani EPW nenarušený profil nejsou vydávané za sezónní řešení základů. Změna geometrie/počasí/provozu/půdy/mapy zneplatní staré závěry.
