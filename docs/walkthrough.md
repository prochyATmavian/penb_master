# Procházka budovou

V záložce Model budovy otevře tlačítko **Projít budovu** fyzický model
se všemi podlažími, příčkami, stropy, střechou a uloženým okolím. Zobrazení
u modelu převzatého z gbXML používá stejný uložený interiér i vnější obálku
jako **Tepelné zóny** (`zoning.gbxml_geometry`); ostatní projekty používají
`building.parts`. Střechy a stropy jsou v procházce uzavřené. V tepelných
zónách je lze zapnout nebo skrýt přepínačem **Uzavřít střechu**. Pro tento
náhled jsou dveřní křídla a jejich vnitřní členění skryté. Originály, geometrie,
revize projektu, exporty, schválení a energetické podmínky se nemění.

- WASD: vpřed, zpět a úkroky. Šipky nahoru/dolů: pohyb; vlevo/vpravo: otáčení.
- Tažení myší nebo prstem: rozhlížení. Shift: 2,5× rychlejší pohyb. Výchozí rychlost je 3,4 m/s (dříve 1,7 m/s), nastavitelná 1–8 m/s.
- Q/E nebo tlačítka Níže/Výše: svislý pohyb a vypnutí držení podlahy.
- Držet podlahu: sledování skutečných vodorovných/šikmých ploch desek,
  schodiště a terénu s maximálním krokem přibližně 0,46 m. Neseskakuje
  do prázdna a nepřeskakuje na vzdálené horní podlaží. Nejde o fyzikální
  simulaci člověka ani důkaz průchodnosti nebo rozměrové správnosti stavby.
- Průchod stěnami: výslovná kontrolní výjimka pro problematickou geometrii.
  Vypne kolize s fasádami, příčkami a sklem. Držení podlahy je samostatné.
- Výběr místnosti: vstup do skutečného půdorysu v příslušné výšce;
  konkávní obrys a otvory se respektují; místo vstupu se kontroluje podle
  skutečné podlahy a volné výšky pod stropem nebo schodištěm. Zobrazuje i jednotlivé členy
  složené zóny, se společným kódem Zxx. Výška očí je nastavitelná 1,1–2,1 m.
- Kopírovat místo pro připomínku: text s ID projektu, revizí, místností,
  kódem zóny, polohou nohou v kanonických metrech `[x,y,z]`, natočením,
  sklonem a nastavením navigace. Připojte popis chyby a vložte do Codexu.
  Text se sám neodesílá ani neukládá do projektu.
- Esc/Ukončit: návrat do předchozího režimu a původního orbitálního pohledu.
  Celá obrazovka zvětší prohlídku, pokud ji prohlížeč dovolí.

Implementace: `createWalkthrough` ve `web/walkthrough.js` poskytuje
`start`, `stop`, `jump`, `tick`, `state`, `move`, `configure` a `destroy`.
`createScene` je zpřístupňuje jako `walkStart`, `walkStop`, `walkJump`,
`walkState`, `walkMove` a `walkConfigure`. Stav předává událost `walk-state`.
Není to nové MCP rozhraní ani nová metoda rekonstrukce; jde o kontrolu
aktuálního modelu v aplikaci. Při změně projektu nebo opuštění modelu
se navigace ukončí a uvolní vstupy. Při ztrátě fokusu se zastaví pohyb.

Ověření: `npm test` včetně `node --test tests/walkthrough.mjs`. Testy
kontrolují půdorysy s dírami, metrickou rychlost, kolize, explicitní bypass,
reakci na stupně, nepřeskočení patra, hranu podlahy a návrat kamery.

## Venkovní pohyb a prostorové připomínky (0.8.39)

Pohyb pokračuje dveřním otvorem z desky na skutečný uložený terén. Jen mimo
obálku se hledá také nižší venkovní podklad; v interiéru nelze přeskočit patro.
Před budovu použije směr průčelí ze skutečné uložené registrace a zem pod ním.
Bez terénu ČÚZK je rovina náhledu označená jako nedoložená. Rychlé kroky se dělí
na malé úseky proti průchodu tenkými stěnami; sousední budovy jsou překážky.

Označit problém → klik na skutečný povrch → poloměr oblasti nebo celá místnost/
prvek → vlastní popis (včetně systémového diktování) → Uložit připomínku.
Žádné vymyšlené připomínky se do existujícího domu automaticky nevkládají.
Záznam ukládá kanonické XYZ, rozsah, ID, pohled, původní revizi a otisk geometrie
přes implementované API GET/POST model-feedback. Je dostupný i po reloadu.

Uložit a spustit AI opravu nebo Spustit AI opravu zahájí skutečný asynchronní
Codex CLI běh. UI před spuštěním uvádí, že popis, poloha a potřebné podklady
jdou modelové službě OpenAI a pracovní model může být změněn. Samotné uložení
nespouští model. Používá stejný nakonfigurovaný model/úsilí/tier a stávající
přihlášení; desktopové interní transporty se nepřenášejí do standalone CLI.
CLI má read-only sandbox, schvalování on-request a automatického reviewera.
Schvalování nástrojů se neobchází. Jediný vlastní server je omezený na vybraný
projekt a připomínku a nabízí skutečné preview/apply funkce rekonstrukce.
Nevystavuje spouštění dalších agentů, schvalování modelu nebo simulace.

Stav úlohy a její skutečná odpověď jsou u záznamu; úlohu lze zastavit.
Úspěšný proces sám problém neuzavře. review_model_feedback(resolved) musí
odkazovat na skutečně změněnou uloženou revizi odpovídající současné geometrii.
needs-information obsahuje konkrétní chybějící údaj. Výsledek stále kontroluje
člověk. Předat do Codexu nabídne ruční zadání pro případ nedostupného běhu.

Implementované MCP funkce: get_model_feedback, record_model_feedback,
review_model_feedback, start_model_feedback_repair, cancel_model_feedback_repair.
Podrobnosti aktuálního procesu: backend/model_feedback.py,
integrations/feedback_mcp.py a web/model-feedback.js.

Konfigurace schvalování a izolovaného MCP serveru vychází z oficiální dokumentace:
https://learn.chatgpt.com/docs/config-file/config-reference

## Označení stěny v tepelných zónách

V aktuálním gbXML modelu lze v pohledu **Tepelné zóny** kliknout přímo
na stěnu, dveře nebo schodiště. Prvek se zvýrazní oranžově; lišta nad
modelem nabídne **Kopírovat označení pro Codex** a **Napsat připomínku**.
Označení obsahuje skutečné ID prvku, souřadnice, místnost a pohled.
Připomínka uložená přes existující formulář zachová tento konkrétní prvek
i po obnovení stránky; kliknutí samotné geometrii ani záznamy nemění.
Kliknutí na podlahu dál vybírá tepelnou zónu.

### Více prvků v jedné připomínce

Každé kliknutí v tepelných zónách přidá další stěnu, dveře nebo schodiště
do společného výběru; opakované kliknutí stejný prvek odebere. Není potřeba
držet Ctrl ani Shift. Prvky lze odebírat také jednotlivě křížkem v seznamu
nebo celý výběr zrušit tlačítkem. **Napsat společnou připomínku** ukládá
jeden popis s `scope=parts` a přesnými `targets` (ID, bod, místnost a název
každého prvku). Střed výběru nenahrazuje jednotlivé uložené body.
Při zobrazení uložené připomínky se zvýrazní všechny její cíle.
