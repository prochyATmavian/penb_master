# Ověřený lokální test Energie LT v Parallels

Tento pomocník používat jen při uživatelem povoleném ovládání Windows;
nejde o veřejné API dodavatele ani o automatické schválení PENB.

- Spouštět v interaktivní relaci (`prlctl exec … --current-user`), nikoli v systémové relaci pro ovládání oken; systémový kontext byl použit jen pro krátkou vlastní ETW stopu a opravu konkrétní instalované komponenty.
- Celé tělo předat jako jediný příkaz s jedním `try/catch` přes `scripts/energie_windows.py`; samostatné řádky na stdin PowerShellu mohou po chybě pokračovat další změnou a nakonec vrátit kód0, což ověřil řízený test21.10.2026, zatímco opravený pomocník skončil před následujícím příkazem.
- Čísla načtená z českého formuláře převádět po nahrazení čárky tečkou s invariantní kulturou; samotný invariantní převod textu `0,02` může čárku vyhodnotit jako oddělovač tisíců.
- `Get-ETop` čte skutečná viditelná okna Win32; `MainWindowHandle` procesu i kořenová UI Automation u VB6 mohou vracet skrytý vlastnický rám a vynechat editor.
- `Assert-EHandle` kontroluje příslušnost prvku k běžícímu procesu Energie; všechny HWND a identifikátory nabídek znovu načíst v aktuální relaci, nikdy nepřebírat uložené hodnoty z minulého běhu.
- `Set-EText` ověřuje zpětné čtení; `Select-EOption` vyžaduje jednoznačně odpovídající skutečný text nabídky.
- Změnové notifikace a příkazy tlačítek předávat neblokujícím `PostMessage`; synchronní notifikace do formuláře s následným COM voláním v tomto prostředí způsobila chybu8001010d.
- Před zavíráním formulářů ověřit dokumentované automatické ukládání, uložený soubor a zálohu hodnot; nikdy nepotvrzovat neznámý dialog naslepo.
- Soubor EHX je pouze krátký index projektu; pro úplnou diskovou zálohu zachovat jeho související datové soubory, nikoli jen samotný EHX, a pro pracovní kopie preferovat nativní „Uložit jako“.
- Význam polí ověřit také v nově vygenerovaném protokolu: ve formuláři vytápěného suterénu v Energii 2026 LT je pole63 tloušťka stěny a pole72 hloubka podlahy; starší automatizace je zaměnila a takový běh byl vyřazen.
- Vypočtená plocha stěny může v otevřeném formuláři zůstat zastaralá; použije-li se podporované ruční zadání plochy, znovu ověřit skutečně spotřebovanou hodnotu v protokolu, ne jen text kontrolního prvku.
- Při výpočtu pouze Uem nepřebírat zděděné PDF PENB ani vstupní CSV jako nový roční výsledek; kontrolovat datum souboru, úplné výstupní řady a rozsah nativní volby výpočtu.
- Původní podklady a vzory neměnit, výpočet spouštět jen v samostatné pracovní kopii a ověřit SHA-256; plný DEMO1 překračuje LT limitem počtu zdrojů, vlastní „Demo LT2026“ je podporované.
- Pro výpočet dočasně vypnout `--pause-idle`, jen pokud je potřeba; uchovat původní hodnotu a po dokončení ji obnovit.
- CSV před výpočtem obsahuje8760 vstupů; po dokončení má tři samostatné tabulky po8760 hodinách: vstupy, skutečné výsledky a referenční výsledky; jednotky Wh převést na kWh právě jednou.
- Každý kontrolní zásah ověřit v nativním formuláři a pak v protokolu: souborO01 obsahuje kopie přiřazených oken, kdežto knihovna typů má vlastní hodnoty, které mohou kopie při uložení přepsat, takže změna jen odhadnutého pole není důkazem shodného zadání.
- Tlačítka bez popisku nehádat; nabídku konkrétního formuláře načíst `Get-EMenu`, například ověřené „Rychlé posuny / Další formulář“ dovoluje postupně ověřit všechny zadané typy a nesmí se použít za posledním existujícím typem.
- Kontrolní běh z21.10.2026 má archiv pod `validation/penb/energie-lt-current-2026-10-21`, porovnání `scripts/validate_energie_lt_live.py` a HTTP audit `/api/penb/energie-lt-live-report`; původní numerické cíle se neupravují podle výsledku našeho řešiče.

Chybu80040154 při načítání klimatu způsobovala chybějící registrace
`Chilkat_9_5_0.Csv`, nikoli nepodporovaná fyzika modelu; krátká ETW stopa a typová
knihovna doložily CLSIDe9464a9f-b8d4-443d-88c3-df3e9c6308aa.
Byla zaregistrována již dodaná32bitová DLL se stejným SHA-256 jako oficiální
balíček K-CAD, bez stahování a nahrazení souborů nebo zásahu do licencování;
opravný zásah není obecnou součástí každého testu a nesmí se opakovat naslepo.
