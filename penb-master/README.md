# PENB master

Tento návod popisuje ovládání PENB master, místní spuštění a provoz testovacího webu. Přehled obou způsobů zadání a příklad průchodu najdete v [představení projektu](../README.md).

U místně spuštěné aplikace se projekty, originální soubory, odpovědi a výsledky ukládají do adresáře `runtime/`. Na serveru jsou jednotlivé projekty přiřazené k přihlášenému účtu.

## Spuštění

Po prvním stažení repozitáře připravte v jeho kořenovém adresáři závislosti a lokální Vue. Potřebujete Python 3.10 nebo novější, Node.js a npm.

```sh
./setup.sh
cd penb-master
python3 deploy/prepare_voice.py
./start.sh
```

Otevřete [PENB master](http://127.0.0.1:8788). Při dalším spuštění stačí v adresáři aplikace zavolat `./start.sh`. Aplikace načítá jádro z nadřazeného adresáře. V samostatné pracovní kopii podporuje i původní sousední složku `semestrální projekt`. Přesunuté jádro lze vybrat pomocí `REBUILD_ROOT`, interpret pomocí `PENB_PYTHON`, port pomocí `PENB_PORT` a úložiště pomocí `PENB_DATA`.

Rozbor a převod vyžadují přihlášený Codex CLI a přístup ke službě OpenAI. Přihlášení lze zkontrolovat pomocí `codex login status`. Backend najde CLI v systému nebo v místní aplikaci ChatGPT. Pro rozbor, kontrolu podkladů a přípravu vstupů používá serverový Codex `gpt-6.3-astra` s úrovní uvažování `high`. Stejné nastavení má aktuální konektor i místní aplikace, ve které lze model přepsat pomocí `PENB_CODEX_MODEL`. Při novém rozboru se uložené extrakce využijí jen při shodě modelu a úrovně uvažování. Nahrané soubory se nejprve uloží lokálně. Tlačítko **Zpracovat podklady** zahájí odesílání obsahu do Codexu. Český přepis probíhá přímo v zařízení. Přípravu modelu popisuje oddíl České diktování.

## Průchod testera na webu

Po schválení registrace otevřete **Moje projekty**, zvolte **Založit projekt** a **Zpracovat s AI**. Nahrajte podklady, klikněte na **Zpracovat podklady**, doplňte zbývající odpovědi a spusťte výpočet. Výsledný návrh PENB se stáhne z projektu. [Otevřít PENB master](https://penb.sunio.cz/)

## Test na e‑INFRA v Brně

Na [penb.sunio.cz](https://penb.sunio.cz/) vyplňte přihlašovací formulář nebo zvolte **Zaregistrovat se**. Registrace vyžaduje jméno, e-mail a heslo dlouhé alespoň 12 znaků. Přístup získáte až po schválení. E-mail slouží jako přihlašovací jméno. Aplikace neověřuje vlastnictví e-mailu. Při schválení zařadí do fronty potvrzení s odkazem na web a výzvou ke zpětné vazbě. Stav odeslání je u vyřízené žádosti.

Správce **PENB** najde pod ikonou zvonku **Notifikační centrum** s žádostmi. Před schválením ověřte totožnost žadatele. U žádosti zvolte **Schválit** nebo **Zamítnout**. Rozhodnutí uvidíte ve vyřízených žádostech. Každý účet včetně správce může upravovat pouze vlastní projekty. Původní projekty byly při prvním spuštění přiřazeny správci. Přihlášení platí 12 hodin. Na sdíleném zařízení se po práci odhlaste.

Tlačítko **Administrace** v horní liště vedle zvonku otevře správci záložky **Uživatelé** a **Zpětná vazba**. Řádek schváleného účtu rozbalí přehled jeho projektů s poslední uloženou fází a odkazem na případná hlášení. Počet zahrnuje archivované projekty. Volba **Otevřít projekt** zpřístupní správci náhled pouze pro čtení. Zobrazí průběh zpracování a případnou chybu, podklady, uložené odpovědi, zadání a dostupný výsledek. Z náhledu nelze spustit rozbor ani výpočet. Volba **Pohled uživatele** otevře stejné obrazovky jako u vlastníka projektu. Na liště kroků lze přejít k dřívějším podkladům a uloženým odpovědím. V režimu **Ručně** lze procházet jednotlivé oddíly. Náhled ukazuje uložený stav projektu. Rozpracované změny v prohlížeči vlastníka nejsou vidět. Počítají se úspěšná přihlášení od data uvedeného v přehledu. U dřívějších účtů se z dochovaných záznamů uvádí pouze doložený přístup nebo neznámá historie. Obnovení stránky, neúspěšný pokus ani vstup do dema počet nezvýší.

Ve sloupci **E-mail po schválení** správce vidí, zda poštovní server zprávu přijal. U nových odeslání se zobrazuje i čas. Stav **Bez záznamu** znamená, že odeslání nelze ověřit. Filtr **Problém s odesláním** zobrazí selhání a chybějící nastavení pošty. Ve vyřízených žádostech v notifikačním centru lze odeslání zopakovat. Doručení do schránky aplikace nesleduje.

V rozbaleném řádku uživatele najdete pod projekty **Historii aktivit**. Volba **Jen přihlášení** zobrazí jednotlivá úspěšná přihlášení. Časy jsou v pražském pásmu. Starší historie obsahuje jen poslední uložené přihlášení a doložené odeslání zpětné vazby. Přehled zaznamenává hlavní úkony účtu, například otevření projektu ze seznamu, uložení dotazníku nebo spuštění výpočtu. Automatické obnovování ani práci zákazníka přes sdílený odkaz nepřipisuje specialistovi. Po odstranění projektu v historii nezůstane jeho název.

V **Moje projekty** zvolte **Založit projekt**, vyplňte název a potvrďte **Vytvořit**. Způsob zadání si vybíráte uvnitř projektu. Můžete jej později přepnout v záhlaví. Samotné založení ani otevření projektu nevolá Codex.

### Podklady od zákazníka před prohlídkou

Na testovacím webu otevřete v novém projektu **Vstupní dotazník**. Zvolte **Připravit odkaz pro zákazníka** a odkaz mu pošlete. Tlačítkem **Vyplnit zde** můžete dotazník otevřít i vy. Zákazník i specialista mohou rozpracované odpovědi a přílohy průběžně ukládat.

Zákazník může nahrát dokumentaci, odpovědět na otázky o využití budovy a technických zařízeních a přiložit fotografii výrobního štítku. Tlačítko **Uložit rozpracované** zpřístupní uložené odpovědi a přílohy také specialistovi. Po kliknutí na **Odevzdat dotazník** se dokumenty i odpovědi zařadí mezi podklady pro rozbor. Před prohlídkou tak můžete zjistit, co ještě potřebujete ověřit na místě.

Mapová kontrola vyhledá přesnou adresu v RÚIAN. Dokáže spojit název obce z dokumentace s číslem domu na fotografii. Do zadání převezme jen jednoznačnou shodu doloženou podklady. Pokud se údaje rozcházejí, aplikace nechá adresu k ověření specialistou. V kroku **Doplnění údajů** lze rozbalit **ČÚZK** a zvolit **Ověřit adresu a mapu**. Tím zopakujete jen mapovou kontrolu bez spuštění AI. Při nedostupnosti výškových dat zůstane adresa ověřená.

V seznamu **Aktivní** můžete hotový PENB přesunout do **Archivu**. Podklady i výsledky zůstanou uložené. Pro další práci zvolte **Vrátit mezi aktivní**. Archivace nezmění počet dokončených projektů. U rozpracovaného projektu bez hotového PENB můžete zvolit **Odstranit**. Po potvrzení aplikace zruší odkaz pro zákazníka, smaže projekt i s dokumentací a uvolní místo v limitu. Tento krok nelze vrátit. Během zpracování jsou obě akce nedostupné.

### Ukázka pro nového uživatele

Na přihlašovací stránce zvolte **Vyzkoušet DEMO bez registrace**. Dostanete vlastní dvouhodinovou relaci s přístupem k ukázce bez přístupu ke skutečným projektům. Při prvním přihlášení i při vstupu do dema vás přivítá PENBík. V uvítacím okně můžete spustit průvodce se 17 kroky nebo ho přeskočit. Běžným uživatelům se uvítání po výběru už nezobrazí. U vybraných testovacích účtů se opakuje při každém novém přihlášení. Prohlídka zahrnuje předání dotazníku majiteli, předvyplněné podklady, kontrolu vstupů a stažení vzorového průkazu. Na závěr si vyzkoušíte přepnutí z hlášení chyby na návrh zlepšení a označení místa na snímku. Cvičné hlášení se nikam neodesílá. Kopírování odkazu a odevzdání formuláře jsou v průvodci simulované. Průvodce lze kdykoli spustit znovu tlačítkem **?**.

<details><summary>Ilustrace PENBíka</summary>

[Obrázek](frontend/assets/penbacek.png) vznikl ve vestavěném nástroji ImageGen podle tohoto zadání.

> PENBík, malý usměvavý bílý domek s modrou střechou, kulatými brýlemi, svinutým plánem a mávající rukou. Původní česká knižní ilustrace, čistá tmavomodrá linka, modrá a jantarová, jednoduchá silueta čitelná ve 120 px. Jedna postava vcelku, těsně v čtvercovém formátu, průhledné pozadí, bez textu, loga nebo dalších objektů.

Směr gesta se mění podle polohy tlačítka. Nové pózy vznikly ve vestavěném nástroji ImageGen s původním obrázkem jako předlohou. Při zapnutém omezení pohybu v systému se přechody mezi kroky neanimují.

[Nahoru](frontend/assets/penbacek-up.png)

> Edit the supplied PENBík house mascot, a transparent PNG used as the original design reference. Make ONE full-body sticker of this exact same character in one new gesture. Preserve the white house, bold navy outline, blue gable roof, chimney, two golden windows, golden door, round glasses, and blue shoes. Keep the rolled golden drawing in the viewer's LEFT hand. The other arm on the viewer's RIGHT is now pointing with ONE fully extended white index finger and curled other fingers. The fingertip must be the outermost feature on that side. Point steeply UP and RIGHT towards the very top right corner, above the roofline. Look up to the right, with an excited open smile, lean into the gesture and lift one foot. Same flat vector-like illustration, saturated solid colors, no additions, no arrows, no captions or surrounding marks, no shadow. Tight square canvas with a small safe margin. Entire figure visible on fully transparent background.

[Dolů](frontend/assets/penbacek-down.png)

> Edit the supplied PENBík house mascot, a transparent PNG used as the original design reference. Make ONE full-body sticker of this exact same character in one new gesture. Preserve the white house, bold navy outline, blue gable roof, chimney, two golden windows, golden door, round glasses, and blue shoes. Keep the rolled golden drawing in the viewer's LEFT hand. The other arm on the viewer's RIGHT is now pointing with ONE fully extended white index finger and curled other fingers. The fingertip must be the outermost feature on that side. Reach well DOWN and RIGHT towards the bottom right corner below the windows, point the index finger downwards at 60 degrees below horizontal. Look down at the finger, lean forward, with a warm closed smile and feet braced. Same flat vector-like illustration, saturated solid colors, no additions, no arrows, no captions or surrounding marks, no shadow. Tight square canvas with a small safe margin. Entire figure visible on fully transparent background.

[Do strany](frontend/assets/penbacek-side.png)

> Edit the supplied PENBík house mascot, a transparent PNG used as the original design reference. Make ONE full-body sticker of this exact same character in one new gesture. Preserve the white house, bold navy outline, blue gable roof, chimney, two golden windows, golden door, round glasses, and blue shoes. Keep the rolled golden drawing in the viewer's LEFT hand. The other arm on the viewer's RIGHT is now pointing with ONE fully extended white index finger and curled other fingers. The fingertip must be the outermost feature on that side. Point straight horizontally RIGHT at eye level. Look to the right along the outstretched arm, smile broadly and take a confident step forward. Same flat vector-like illustration, saturated solid colors, no additions, no arrows, no captions or surrounding marks, no shadow. Tight square canvas with a small safe margin. Entire figure visible on fully transparent background.

</details>

Na stránce **Moje projekty** zvolte **Založit projekt**. U prázdného účtu na tlačítko ukazuje PENBík. Z detailu se vrátíte odkazem **Zpět na projekty** nad názvem budovy. V průvodci si tím otevřete cvičný projekt se vzorovými daty. Mimo průvodce se přihlášenému uživateli otevře formulář pro nový projekt. Průvodce můžete kdykoli spustit tlačítkem **?**.

V dotazníku pro zákazníka můžete přiložit fotku štítku, zvolit **Nevím** nebo uložit rozpracované odpovědi. Odeslání odkazu je dobrovolné.

V kroku **Podklady** je vidět odevzdaný dotazník. Tlačítko **Nahrát soubory** v průvodci přidá vzorový řez. Po kliknutí na **Zpracovat podklady** ukázka postupně zobrazí výkresy a údaje, které z nich lze získat. Při rozboru ukáže počet zpracovaných stran a při přípravě vstupů počet zpracovaných vzorových odpovědí. Oba kroky lze zastavit. Čas a odhad do konce odpovídají zrychlené ukázce. Mezi kroky lze přecházet bez čekání.

Po rozboru podkladů PENBík ukáže na přepínač **S AI / Ručně** u názvu projektu. V krocích **Doplnění údajů** a **Výpočet** volba **Ručně** otevře stejný formulář jako v běžném projektu. Otevře se také po volbě **Zadat ručně** na začátku průvodce. Oddíly najdete vlevo, na mobilu v nabídce nad formulářem. V souhrnném zadání značí oranžové číslo chybějící nebo neplatné položky, fajfka vyplněné povinné údaje a šedé číslo počet konstrukcí. Zkuste třeba v oddílu **Okna a stínění** vybrat trojsklo z katalogu.

Souhrnné a podrobné zadání mají v ukázce vlastní upravitelnou kopii vzorových dat. Podrobný formulář nabízí také vstupy pro jednotlivé místnosti. Ze souhrnných ploch fasád se poloha jednotlivých oken nedopočítává. Místnosti a anonymizované parcelní údaje tak můžete doplnit sami. Ukázka nic neukládá do skutečného projektu, nemění osobní katalog a nespouští přepočet.

Přepnutím zpět na **S AI** se vrátíte k otázkám. V ukázce se při přepínání zachovají ruční úpravy i rozepsané odpovědi. V dotazníku můžete odpověď o vytápění napsat, vybrat z katalogu nebo nadiktovat, pokud to podporuje prohlížeč. Cvičné odpovědi a přílohy zůstávají v paměti okna do ukončení nebo obnovení ukázky. PENB master je neposílá na server. Výpočet a PDF nadále vycházejí ze vzorových dat.

Kliknutím na své jméno otevřete **Nastavení** nebo se odhlásíte. V profilu lze změnit jméno, organizaci a telefon. Přihlašovací údaj se nemění. V části **Moje dokumenty** můžete uložit oprávnění, podpis a razítko jako PDF, PNG nebo JPEG do 5 MB na soubor. Jsou dostupné jen pod vaším účtem, do průkazu se automaticky nevkládají.

V části **Podklady projektů** najdete soubory podle projektu. Před zpracováním lze podklady přidávat, stahovat, nahrazovat a odstraňovat. Odevzdaný dotazník s přílohami a podklady dokončených či archivovaných projektů jsou pouze ke čtení.

Pro přihlášení k jinému účtu nebo spuštění dema otevřete [PENB master](https://penb.sunio.cz/) v novém okně prohlížeče. Při obnovení stránky zůstane vybraný účet přihlášený. Odhlášení v jednom okně nezruší přihlášení druhého účtu.

Ukázka bere výsledky z předem sestavených souborů v `studio/demo_data`. Neukládá žádné projekty a nepřipojuje počítač uživatele ke Codexu. Schémata jsou ilustrativní, identifikace budovy je nahrazená a podklady neobsahují původní skeny. Pro aktualizaci ukázky spusťte v kořeni aplikace `PYTHONPATH=. python3 deploy/build_demo.py` s nastaveným jádrem. Skript má vlastní sadu technických hodnot a přepočítá průkaz bez přístupu k soukromým projektům. Před nasazením zkontrolujte výstupy a spusťte `tests/test_portal.py`.

### Hlášení a pošta

Každá nově odeslaná chyba nebo podnět včetně hlášení z dema zařadí do fronty jedno upozornění pro správce. E-mail obsahuje typ, číslo a odkaz, který po přihlášení správce otevře konkrétní hlášení. Popis, snímek a informace o autorovi zůstávají v administraci. Cvičná hlášení v průvodci, hodnocení PENB ani změna stavu upozornění nespouštějí.

Příjemce nastavte výhradně v poštovní službě na serveru. Do souboru `/etc/systemd/system/penb-mail@.service.d/feedback.conf` vložte následující nastavení s adresou správce a spusťte `sudo systemctl daemon-reload`. Nastavení platí od dalšího spuštění poštovní služby přes socket.

```ini
[Service]
Environment=PENB_FEEDBACK_TO=spravce@example.org
```

Portál uloží požadavek na e-mail ve stejné transakci jako hlášení. Při výpadku pošty odeslání opakuje, celkem provede nejvýše pět pokusů. Při chybějícím nastavení požadavek počká ve frontě `feedback_mail`.

Po spuštění stahování ukázkového PDF průvodce nabídne dobrovolné hodnocení. Potom PENBík ukáže na tlačítko **Chyba nebo podnět** vpravo dole. Kliknutím otevřete okno, ve kterém si můžete vyzkoušet nahlášení chyby nebo návrh na zlepšení. Napište krátký popis a klikněte na **Další krok**. PENBík vám ukáže tlačítko **Vyfotit stránku**. Zkuste tužkou označit místo na vzorovém snímku a klikněte na **Dokončit průvodce**. Pokud snímek nepotřebujete, zvolte **Dokončit bez snímku**. Průvodce nesnímá obrazovku ani neodesílá cvičné hlášení.

Na závěr vám PENBík pogratuluje. Na novém účtu volba **Založit první projekt** otevře formulář pro zadání názvu. V demu se tlačítkem **Ukončit demo** vrátíte na přihlášení.

Tlačítko **Chyba nebo podnět** otevře formulář zpětné vazby. U hotového průkazu lze také ohodnotit výsledek a zvlášť popsat, co zlepšit na průkazu a co při práci v aplikaci. Hodnocení z ukázky se odešle správci pouze po výslovném odeslání. V podporovaném prohlížeči zvolte **Vyfotit stránku** nebo přiložte vlastní obrázek. Na snímek můžete **tužkou** kreslit myší nebo prstem. Tlačítkem **Vrátit tah** odeberete poslední čáru. Před odesláním zkontrolujte, že na snímku nejsou citlivé údaje. Správce PENB najde [Zpětnou vazbu](https://penb.sunio.cz/?prehled=hlaseni) v přehledu projektů. Hlášení může filtrovat a měnit jejich stav.

Pro odesílání potvrzení registrace nainstalujte jednotky [penb-mail.socket](deploy/penb-mail.socket) a [penb-mail@.service](deploy/penb-mail@.service). Portál používá `PENB_MAIL_SOCKET=/run/penb-mail.sock`. Při první instalaci vytvořte v adresáři `/etc/penb-mail` přístupném pouze správci soubor `smtp.json` s obsahem `{}` a právy `0600`. Aktivujte socket. Na připraveném Macu otevřete [Nastavit poštu](deploy/Nastavit-postu.command). Nástroj přes SSH ověří přihlášení přes TLS na portu 465 nebo STARTTLS na 587 a uloží nastavení na serveru. Webová služba nemá přístup k heslu. Do nastavení SMTP zůstávají potvrzení ve frontě. Po připojení odesílatele se odešlou automaticky.

### Serverový Codex a měsíční limity

Tester může mít tři rozpracované projekty a dokončit tři různé projekty za kalendářní měsíc (UTC). Správce PENB je z obou počtů vyňatý. Počítá se první úspěšný výsledný výpočet v ručním nebo AI režimu. Při opravě již dokončeného projektu se další místo neodečítá. Na jeden projekt připadá nejvýše 60 dokumentů včetně příloh zákaznického dotazníku. Originály jsou v úložišti aplikace na serveru.

Registrace uvádí kontaktní e-mail a umožňuje doplnit organizaci a telefon. Vyžaduje potvrzení podmínek pilotu a informací o zpracování osobních údajů. Volby pro vývoj a pro diplomovou práci jsou samostatné a dobrovolné. Uživatel je může změnit kliknutím na své jméno a volbou **Nastavení → Soukromí**. Portál eviduje verzi a čas každého rozhodnutí. [Informace k pilotu](https://penb.sunio.cz/ochrana-udaju)

V uzavřeném pilotu mohou schválení testeři zpracovat vlastní projekty přes serverový Codex. Po registraci musí správce schválit každý účet. Tester spouští rozbor a přípravu přímo ve webu. Web předává jednorázový projektový kód přes skupinově omezený unixový socket. Přihlášení je uložené v soukromém domovském adresáři samostatného systémového účtu `penb-codex`. Tento účet čte přidělené části podkladů přes projektové rozhraní.

Pro nasazení slouží [socket](deploy/penb-codex.socket) a [služba pracovníka](deploy/penb-codex@.service). Služba očekává oficiální binární soubor v `/opt/penb/codex-0.177.4/codex`. Na připraveném Macu otevřete [přihlášení serverového Codexu](deploy/Prihlasit-serverovy-Codex.command) a potvrďte účet ve svém prohlížeči. Po přihlášení spusťte socket a nastavte webové službě `PENB_OWNER_CODEX_SOCKET=/run/penb-owner-codex.sock`. Volba `PENB_SERVER_CODEX_ACCESS=approved` povolí serverové zpracování schváleným účtům. Výchozí režim jej nabízí pouze správci `penb`.

Pracovník pouští nejvýše jeden proces `codex exec` současně. Výchozí nastavení služby `PENB_OWNER_MONTHLY_CALLS=unlimited` eviduje počet volání za kalendářní měsíc (UTC) včetně neúspěšných pokusů bez společného stropu. Rozsáhlý projekt nebo opakovaný rozbor může vyčerpat dostupnou kapacitu předplatného. Pro volitelný společný strop lze místo `unlimited` zadat celé číslo. Nula zastaví všechna další volání. Pro okamžité pozastavení osobního konektoru zastavte socket i aktivní instance služby. Odcizené přihlášení lze použít mimo server. Případné automatické nákupy kreditů spravuje vlastník v nastavení OpenAI.

### Zpracování s pluginem PENBMaster

1. V projektu zvolte **Zpracovat s AI**, vložte podklady a klikněte na **Zpracovat v Codexu**.
2. Codex otevře připravenou úlohu. Odešlete zadání. Při prvním použití potvrďte instalaci pluginu, pokud ji Codex nabídne, a propojte svůj účet PENBMaster.
3. Výsledek se zobrazí v původním projektu. Po doplnění dotazníku spusťte **Pokračovat v Codexu**. Samotný výpočet PENB spustíte na webu.

Plugin ve složce [plugins/penbmaster](plugins/penbmaster) používá HTTPS rozhraní `/mcp` na `penb.sunio.cz`. Nasazení vyžaduje aktuální konfiguraci Caddy a dostupnost pluginu v Codexu pro cílové uživatele. `PENB_CODEX_PLUGIN_ID` je identifikátor nainstalovatelného pluginu v Codexu. Pro pilot lze v `PENB_CODEX_PLUGIN_LOGINS` zadat přihlašovací jména oddělená mezerami. Bez seznamu se tlačítko zobrazí všem schváleným účtům.

### Připojení počítače ve starším režimu

1. V projektu zvolte **Zpracovat s AI**. Vložte podklady a otevřete **Připojit Codex**. Na server se ukládají originály. Pro rozbor se příslušné stránky a údaje zpracují přes OpenAI.
2. Na počítači potřebujete Python 3.10 nebo novější a Codex CLI přihlášený přes ChatGPT. Stav zkontrolujte příkazem `codex login status`. V dialogu stáhněte konektor a spusťte `python3 ~/Downloads/penb_codex.py`. V této pracovní kopii na Macu můžete otevřít [Pripojit-Codex.command](deploy/Pripojit-Codex.command).
3. Zvolte **Získat kód** a do pěti minut ho zadejte v terminálu. Zkontrolujte zobrazený název projektu. Nechte konektor spuštěný při rozboru i při přípravě vstupů po dotazníku. Výpočet provádí server.
4. Odpojte počítač v projektu nebo v terminálu pomocí Ctrl+C. Párování platí jen pro vybraný projekt, maximálně čtyři hodiny, a končí také odhlášením příslušné relace. Po přerušení získáte nový kód.

Konektor navazuje odchozí HTTPS požadavky na pevně nastavenou doménu `penb.sunio.cz`. Přihlašovací údaje ke Codexu zůstávají na počítači. Konektor nepotřebuje příchozí spojení ani veřejný WebSocket. Server ověřuje formát odpovědí a úplnost vstupů.

### Provoz na e‑INFRA

V Active24 je pro jméno `penb` v zóně `sunio.cz` samostatný záznam A s TTL 600. Před uvolněním adresy serveru odstraňte příslušný záznam a vyčkejte na vypršení TTL. Osobní projekt je [dočasný](https://docs.platforms.cloud.e-infra.cz/en/docs/additional-information/cloud-policy). Zálohujte data před ukončením projektu.

Veřejný je pouze web na TCP 443. [Caddy](deploy/Caddyfile) spravuje certifikát Let's Encrypt pomocí TLS-ALPN-01. [Služba penb-gateway](deploy/penb-gateway.service) předává požadavky aplikaci [penb-master](deploy/penb-master.service). Aplikace ověřuje správce proti původnímu bcrypt otisku v `/etc/penb-gateway/users`, který službě zpřístupňuje systemd. Pro tento způsob ověření použijte na Ubuntu Python 3.12 s modulem crypt. Hesla registrovaných uživatelů se ukládají pomocí scrypt s náhodnou solí. Pro párování v paměti běží jediný proces aplikace. Konfigurace je v `/etc/penb-gateway/Caddyfile`. Binární soubor `/usr/local/bin/penb-caddy` pochází z oficiálního vydání Caddy a aktualizuje se ručně. Stav služeb ověříte příkazem `systemctl status penb-gateway penb-master`. Kontrolu HTTPS, přihlášení a blokovaných požadavků z Macu provede `python3 deploy/check_https.py` bez vytvoření projektu.

### Volitelný přístup přes SSH

Na připraveném Macu otevřete [Otevrit-eINFRA.command](deploy/Otevrit-eINFRA.command). Spouštěč připojí [PENB master na portu 8791](http://127.0.0.1:8791/) přes SSH a otevře výchozí prohlížeč. Po odpojení nebo restartu spusťte soubor znovu. Tunel ukončíte příkazem `./deploy/Otevrit-eINFRA.command --stop`.

Tunel slouží pro diagnostiku. Pro běžnou práci použijte veřejnou HTTPS adresu se zabezpečenou přihlašovací cookie.

Spouštěč čte adresu z `runtime/einfra-host` nebo `PENB_EINFRA_HOST`. Používá klíč `~/.ssh/penb_master_einfra` a ověřený záznam `~/.ssh/penb_master_einfra_known_hosts`. Při změně veřejné IP počítače aktualizujte v OpenStacku zdroj pravidla TCP 22 ve skupině `penb-master-private` na novou adresu s maskou `/32`. Zachovejte přístup pouze z jedné adresy. Aplikace běží na serveru na `127.0.0.1:8788` pod samostatným účtem. Při aktualizaci zachovejte `/var/lib/penb` a vstupní bod `studio.portal:app` s ověřováním uživatelů a vlastnictví projektů.

Po spuštění tunelu příkaz `python3 deploy/check_private.py` porovná rozhraní s lokální kopií a ověří ochranu proti požadavkům z cizích stránek, zákaz WebSocketu a odmítnutí anonymního přístupu k projektům. Nemění projekty.

## Soukromý test na Oracle

Na nastaveném Macu otevřete [Otevrit-PENB-master.command](deploy/Otevrit-PENB-master.command). Spouštěč přes SSH propojí [port 8790 na Macu](http://127.0.0.1:8790/) s aplikací na serveru. Po restartu nebo přerušení spojení ho spusťte znovu. Místní aplikace na portu 8788 má samostatná data. Pro odpojení použijte `./deploy/Otevrit-PENB-master.command --stop`.

Na serveru je dostupné ruční zadání a výpočet. Pro rozbor podkladů s AI je zatím potřeba místní aplikace s přihlášeným Codexem. Serverová verze má společné úložiště pro jednoho uživatele a nemá přihlašování. Nezveřejňujte její HTTP port.

### Provoz

- SSH používá uživatele `ubuntu`, adresu z lokálního souboru `runtime/oci-host` nebo proměnné `PENB_SSH_HOST`, klíč `~/.ssh/penb_master_oci` a ověřený záznam serveru v `~/.ssh/penb_master_oci_known_hosts`.
- Starší soukromá služba `penb-master` na Oracle běží na Ubuntu pod účtem `penb`. Kód je v `/opt/penb/current`, virtuální prostředí v `/opt/penb/venv` a projekty v `/var/lib/penb`. Při aktualizaci zachovejte datový adresář. Stav ukáže `systemctl status penb-master` a poslední chyby `sudo journalctl -u penb-master -n 40`.
- Z kořene aplikace příkaz `python3 deploy/bundle.py > /tmp/penb-master.tar` vytvoří archiv kódu a statických podkladů bez pracovních dat. V samostatné kopii nastavte `REBUILD_ROOT` na adresář jádra a podle potřeby `PENB_WEB_VENDOR` na adresář s připraveným Vue. Pro české PDF používá Linux systémové písmo Liberation Sans nebo DejaVu Sans. Vlastní dvojici souborů `Regular.ttf` a `Bold.ttf` lze vybrat pomocí `PENB_FONT_DIR`.

## Ruční zadání

Po založení projektu vyberte **Zadat ručně**. Tento postup nevyžaduje soubory ani přihlášení do Codexu. V oddílech lze pracovat v libovolném pořadí. Číslo vedle oddílu udává počet polí nebo tabulek k doplnění. Předvyplněné technické předpoklady můžete přepsat. Desetinné hodnoty lze zadat s čárkou i tečkou.

Ruční projekt od nuly používá souhrnný výpočet pro celý dokončený obytný dům s jednou zónou Obyt1, plochou střechou a deskou na zemině. V levém menu najdete **Technické systémy (TZB)**. Při výběru zařízení se zpřístupní související parametry. Katalog obsahuje upravitelné příklady. Skryté údaje vypnutých zařízení se do výpočtu nezapočítají.

- **Vytápění a teplá voda** podporují tepelná čerpadla se samostatným COP pro každou službu, přímou elektřinu, dálkové teplo a kotle na plyn, LPG, olej, uhlí, dřevo nebo pelety. Pro dva zdroje vytápění zadejte dostupné výkony pro vytápění. Druhý zdroj může pokrývat špičky nebo se potřeba každou hodinu rozdělí v poměru výkonů. Při nedostatku výkonu se výpočet zastaví. Kapacita pro centrální přípravu teplé vody se posuzuje odděleně.
- **Větrání** může být přirozené, odtahové s jedním ventilátorem nebo rovnotlaké se dvěma. Průtok se řídí profilem Obyt1, případně lze zadat stálý celoroční průtok. Měrný příkon platí pro jeden ventilátor. Rekuperace se zadává v procentech a snižuje pouze tepelnou ztrátu větráním. Infiltrace zůstává samostatná.
- **Chlazení** je elektrické pro celou zónu. Hodinovou potřebu omezují požadovaná teplota a dostupný výkon. Spotřeba vychází z EER a účinností rozvodu a sdílení.
- **Fotovoltaika a baterie** počítá hodinovou výrobu pro jednu orientaci, sklon, výkonnostní poměr a limit střídače. Elektřina slouží technickým systémům budovy, přebytek může nabíjet baterii. Započtou se ztráty a cyklický stav baterie. Přetoky nepřinášejí kredit.
- **Opatření** jsou samostatnou variantou. Nulový návrh ponechá příslušnou instalaci v původním stavu. Nenulový návrh FVE nahradí instalaci novou soustavou bez baterie. Navržená rekuperace nahradí stávající větrání při zachování venkovního průtoku.

Souhrnný režim nezahrnuje aktivní úpravu vlhkosti, solární termické kolektory, kogeneraci ani více energetických zón. Výsledek je nepodepsaný návrh k odborné kontrole.

V **Obálce budovy** vyplňte čisté plochy bez otvorů. Slučujte jen prvky se stejnou orientací, U, stíněním a dalšími vlastnostmi. Každé okno může mít vlastní azimut, podíl skla, solární faktor, optickou korekci, pevné stínění a pohyblivou clonu. Úhel dopadu slunce se počítá pro každou hodinu podle polohy slunce a orientace okna. U stěn, střech a podlah můžete zadat U přímo nebo ho spočítat z jednotlivých vrstev. Tepelné vazby lze rozepsat na lineární a bodové, osvětlení rozdělit na více částí.

**Uložit** uchová i neúplnou práci. **Vstupy do výpočtu** ověří aktuální hodnoty včetně neuložených úprav a zobrazí připravená data bez uložení a bez spuštění AI. **Vypracovat PENB** spustí kontroly, hodinový výpočet a sestavení nepodepsaného návrhu pro odbornou kontrolu.

## Podrobné zadání jádra

V režimu **Ručně** otevřete **Podrobné zadání jádra**. Stejná volba je dostupná po přechodu z třetího kroku AI. Podrobná varianta se ukládá odděleně. Při prvním otevření přebírá připravený prostorový model, případně přenositelné hodnoty ze souhrnného zadání. Pozdější změny se mezi variantami nesynchronizují. Při ručním zpracování se Codex nespouští.

1. V **Údajích o budově** rozbalte údaje pro průkaz. V **Účelu a požadavcích** zkontrolujte právní rozsah včetně skutečného data posouzení. Rozsah dat, který daná verze jádra přijímá, je uveden u formuláře.
2. V **Geometrii a otvorech** zadejte vnější rozměry zón, výšky a umístění. Obdélníky lze upravit po jednotlivých bodech. Každý otvor má stěnu, polohu, rozměry a typ. Plochy stěn u formuláře jsou předběžné, sousední zóny zohledňuje až výpočet. Ze souhrnných ploch fasád nelze spolehlivě odvodit polohu otvorů. Zkontrolujte plochy zón i celkovou vztažnou plochu.
3. Vyberte profily užívání, upravte konstrukce a systémy. Nabídka **Přidat parametr** zpřístupňuje další volitelné vstupy podle schématu jádra. Některé podrobné parametry mají technické názvy. Výchozí hodnoty jsou upravitelné pracovní předpoklady. Identifikátor budovy, otisky podkladů, kontrolní součty a vazby na běh spravuje server.
4. **Vstupy do výpočtu** provede kontrolu a ukáže připravenou konfiguraci. **Vypracovat PENB** spustí nativní výpočet. Výsledky mohou zahrnovat nepodepsané PDF, přílohy a místní návrh XML pro ENEX. Aplikace průkaz nepodepisuje ani neodesílá.

## Katalogy a vlastní předvolby

Tlačítko **Katalog** nabízí předvolby celého prvku nebo oddílu. Ikona knihy u čísla otevře nabídku dané vlastnosti. U okna lze vybrat typ přímo ve formuláři. Výběr doplní hodnotu Uw a solární faktor g. Stínění a podíl rámu mají vlastní nabídky. U stěn, střech a podlah vyberte způsob zadání U před otevřením katalogu. V režimu **Výpočet ze skladby** se vloží upravitelné vrstvy. Přímé zadání doplní pouze U. Předvolby nemění plochu ani orientaci prvku.

V katalogu lze hledat podle názvu i hodnoty. U technických údajů s odkazem zkontrolujte podmínky ve zdroji. Číselné zkratky jsou jen usnadnění zápisu. Modelové skladby jsou zjednodušené příklady a deklarovanou vodivost materiálů lze nahradit návrhovou. Součinitele clon odpovídají uvedenému typu referenčního skla a odstínu. U zásobníků se měrná ztráta určí ze statické ztráty ve wattech násobené 24 hodinami a vydělené skutečným objemem v litrech.

Vlastní položky můžete uložit pro další projekty ve stejném prohlížeči na stejné adrese. Na serveru se v rozhraní zobrazují odděleně podle přihlášeného účtu. Jsou uložené v profilu prohlížeče, proto na sdíleném zařízení nepoužívejte v katalogu citlivé údaje. Pokud úložiště prohlížeče vymažete, vlastní katalog se ztratí. Uložený projekt obsahuje přímo použité hodnoty a na katalogu již nezávisí. Dotazník v režimu AI připojí vybrané vlastnosti k rozepsané odpovědi a vyčká na její uložení. V ručním režimu se hodnoty doplní přímo bez AI.

## Převzetí zadání z AI

V kroku **Výpočet** otevřete **Vstupy do výpočtu**. Zobrazí se původní číselné zadání předané jádru, i když už v projektu existují ruční změny. U souhrnného výpočtu jsou k dispozici přehled, parametry jednotlivých soustav, konstrukce a volba konkrétní hodiny. **Úplná data** obsahují také referenční výpočtová zadání, 744 hodin rozběhu a 8 760 hodnocených hodin. U podrobného výpočtu se zobrazí přímo struktura připravená jádrem. Přesná data lze stáhnout jako JSON. Odvozené veličiny a normové řady v náhledu jsou pouze pro čtení.

Ve druhém kroku můžete v záhlaví přepnout z **S AI** na **Ručně**. Editor předvyplní dostupné výpočtové hodnoty z rozboru a zobrazí poznámky k podkladům. Po doplnění spusťte **Vypracovat PENB** přímo z editoru. Po dokončení dotazníku lze ve třetím kroku převzít i celé zadání připravené AI tlačítkem **Zkontrolovat a upravit ručně**. U souhrnného zadání editor načte číselný výkaz fasád, účinnosti, předpoklady a výsledné vstupy z výměr místností. U podrobného zadání zpřístupní připravené skupiny výpočtu, místnosti a parametry posouzení. V obou případech můžete bez dalšího volání AI doplnit nucené větrání, chlazení i FVE s baterií. U podrobného zadání se doplněné větrání a chlazení řídí profily všech upravovaných zón. Doplnění FVE tímto způsobem je dostupné, pokud v zadání chybí také ostatní vlastní zdroje. Již připravené podrobné soustavy si ponechávají své původní parametry. Jiné změny rozsahu dotazníku mohou vyžadovat novou přípravu. Úprava textové poznámky sama nepřepočítá číselné parametry.

Při návratu k AI se ruční změny uloží samostatně v témže projektu. Původní zadání i případný výsledek AI zůstanou dostupné. Změny se do výpočtu promítnou po volbě **Vypracovat PENB** v ručním režimu. Při dalším uložení změněných vstupů přestane být předchozí ruční výsledek aktuální. Po souběžné úpravě z jiného okna server odmítne přepis starší verzí.

## Práce s budovou v režimu AI

1. **Příprava dokumentů.** Nahrajte PDF, DOCX, fotografie, IFC nebo text. Přidejte popis skutečného provozu. Každý originál má otisk SHA-256. U SKP a SKB aplikace uchová soubor a načte dostupný vložený náhled. K přesné geometrii takového modelu slouží výkres nebo export IFC.

   Po volbě **Zpracovat podklady** backend sestaví seznam stran, čte původní text a vykresluje grafické podklady. Codex vrací hodnoty, místo ve zdroji, technické poznámky a označení neúplnosti či rozporu. Během rozboru se zobrazují uplynulý čas, průběžný odhad zbývající doby a stav každého souboru včetně počtu zpracovaných stran. Rozpracovaný rozbor lze zastavit a opakovat. Úspěšné dílčí extrakce se znovu použijí.

2. **Doplnění údajů.** Můžete otevřít ruční zadání s doloženými výpočtovými hodnotami nebo doplnit dotazník a pokračovat třetím krokem. Backend prochází katalog dotazníku ve stálém pořadí. Shodné doložené údaje předvyplní, rozdílné hodnoty předloží k rozhodnutí. Výběr vybavení určuje doplňující otázky ve stejném formuláři. Zdrojovou stránku lze otevřít a převzatý údaj opravit. Číselné rozsahy, celé počty, data, výčty a povinná pole kontroluje backend.

3. **Výpočet.** Po volbě **Pokračovat ve zpracování** backend uzavře odpovědi. Pro dokončený jednózónový bytový dům s plochou střechou, podlahou na zemině, společným zdrojem pro vytápění a centrální teplou vodu (dálkové teplo, plynový kotel nebo přímá elektřina) a přirozeným větráním stačí čisté výměry stěn a souhrnné plochy výplní podle fasád a typu konstrukce. Codex přepíše údaje do číselného výkazu. Program zkontroluje rozměry, orientace, součet ploch a účinnosti. Další typy budov zpracovává podrobná větev jádra.

   Po volbě **Vypracovat PENB** server ověří otisk a revizi výkazu. Hodnocená budova, klasifikační reference, reference pro dokončenou budovu a vyčíslená opatření mají samostatné energetické bilance.

4. **Výsledek.** Výsledkem souhrnného režimu je nepodepsaný návrh s grafickým listem, protokolem A–K, třídami a výpočtovými předpoklady. Vydání přebírá energetický specialista. K opakování slouží uzavřené vstupy a strojově čitelný výpočet.

## Vstupy a rozhodování

Rozhodovací pravidla jsou v `studio/contract.py`, přechody mezi kroky v `studio/server.py` a převod v `studio/mapping.py`. Codex přijímá omezené úlohy pro čtení a převod. Ukládání, přípustné otázky, kontrola úplnosti, spuštění výpočtu i zpřístupnění výsledku mají pevná pravidla. Nová extrakce modelem může dát odlišnou interpretaci obtížně čitelného výkresu. Aplikace uchovává skutečně použitý rozbor, jeho zdroje a uzavřený soupis.

## Třeboňská 672 a ověření

Soukromý beta repozitář obsahuje 21 původních podkladů ve složce `testovací vzorek/BD - Třeboňská 672/`, referenční průkaz v samostatné složce a soubory v `overeni/trebonska-672/` pro regresní testy výpočtu a výstupů bez volání AI. Úplná sada je určena pro schválené beta testery.

V lokální aplikaci tlačítko **Načíst vzorek Třeboňská 672** načte podklady do prázdného projektu. S vloženými náhledy prochází rozborem 34 zdrojových stran a obrázků. Až u hotového výpočtu aplikace nabídne PDF referenčního průkazu a porovná vztažnou plochu, celkovou dodanou energii a neobnovitelnou primární energii včetně rozdílů.

Automatické testy lze spustit v adresáři projektu:

```sh
PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -m pytest -q -p no:cacheprovider tests
```

Testy kontrolují zdrojové soubory vzorku, vyplňování dotazníku, konflikty, ochranu proti souběžnému přepisu a výpočet syntetické budovy včetně stažení PDF. V integračním testu jsou pod kontrolou obě odpovědi modelu. Používá skutečné HTTP rozhraní aplikace, validátory i výpočtové jádro a zapisuje do dočasného úložiště.

### Ověření na skutečné budově

Skripty ve složce `overeni/` slouží k místnímu přepočtu Třeboňské, kontrole ohřevu vody a porovnání s hodinovými exporty DEKSOFTu. Vyžadují původní vstupy a výstupy uložené odděleně od zdrojového kódu.

U souhrnného výpočtu jedné obytné zóny lze využít úplné tabulky místností pro všechna vytápěná podlaží. Extraktor přepisuje řádky z výkresů a jádro kontroluje pokrytí podlaží, vyřazuje výtahové šachty a počítá součty. Opakované kopie téže tabulky se započítají jednou. Při chybějící tabulce nebo rozporu v plochách se použijí ostatní doložené vstupy. Doložené hodnoty čisté plochy, vnitřního objemu a činitele denní osvětlenosti mají přednost. Ke dříve uzavřenému projektu umí rozhraní `POST /studio/projects/{id}/calculate` přijmout také ověřený přepis v položce `drawings` spolu s revizí. Každá zdrojová strana musí odpovídat názvu a otisku originálu uloženého v projektu.

### České diktování

Před spuštěním z čistého repozitáře a sestavením serverového balíčku spusťte v adresáři aplikace
`python3 deploy/prepare_voice.py`. Skript ověří kontrolní součty Vosk Browser a českého modelu
Rhasspy a vytvoří lokální soubory v `frontend/assets/voice/` včetně licencí.
Prohlížeč potřebuje HTTPS nebo localhost a přístup k mikrofonu. Model se načte při prvním použití
(přibližně 49 MB). Přepis probíhá v zařízení. Do projektu se ukládá až text odpovědi.

### Srovnání dotazníků V1 a V2

V režimu **S AI** vyberte v nabídce **Průchod** buď původní dotazník V1 (výchozí), nebo V2 se stávajícím stavem, návrhem či skutečným provedením. Verzi lze měnit i v kroku **Doplnění údajů** před uzavřením zadání. Odpovědi, úpravy prvků a krok zpět jsou oddělené. Administrátor může v náhledu porovnat již připravené verze bez přepnutí projektu vlastníka. Ruční režim nevolá AI.

V2 nad stejným rozborem stran sestaví soupis prvků s odkazy do dokumentů. První sestavení přidává volání modelu. Po změně stavu se soupis znovu použije. Plochy obdélníků dopočítá server z počtu a rozměrů. Starší datované návrhy stejné skupiny ponechá k ověření. Úplnost nelze předpokládat z dílčího výpisu. Například známá plocha okna sama nestačí k určení propustnosti skla. Ověřte soupis, nezařazené prvky i hranici vytápěné části.

**Srovnání před vyplněním** porovnává stejné zadání stavu bez dalších odpovědí. Počet otázek ovlivňuje větvení. Sledujte zvlášť nově doložené údaje, odložené otázky, dotazy zpřesněné podle prvků a nové požadavky na ověření. Při kontrole porovnejte počty kusů, výměry a orientace s nezávislým výkazem. Menší počet otázek sám nepotvrzuje vyšší přesnost PENB.

Nad jedním nebo více uloženými rozbory s již vytvořeným modelem lze ze složky aplikace přepočítat všechny tři stavy offline. Příkaz nic neukládá, nečerpá AI a vypíše souhrnné metriky a otisky vstupů do JSON.

```sh
python -m studio.benchmark runtime/studio/ID_PROJEKTU/extraction.json
```

### Automatické doplnění a půdorysy ve V2

V kroku **Doplnění údajů** otevřete **Automaticky doplněno**. U každé položky je vidět její původ. Výpočet upřednostní úpravu specialisty a doložené údaje před pracovními odhady. Při novém odeslání vstupního dotazníku se přenášejí jednoznačné volby pro odpovídající stav budovy. Volba „Nevím“ nepotvrzuje nepřítomnost zařízení. V porovnání verzí se zvlášť počítají pracovní odhady, automatická pravidla a návrhy.

- Datum posouzení se aktualizuje při spuštění výpočtu podle času v Praze. Datum rozhodné pro stavební řízení zůstává samostatné. Jádro kontroluje období účinnosti ověřeného znění právních předpisů.
- Bez podrobného výpočtu tepelných vazeb a bez doložené hodnoty se použije upravitelný pracovní odhad ΔU 0,05 W/(m²·K) pro mírné tepelné vazby. Tento předpoklad nelze vztáhnout na každou budovu. Viz [vyjádření Státní energetické inspekce](https://sei.gov.cz/?page_id=3476) a [příloha č. 5 bod 4 vyhlášky č. 264/2020 Sb.](https://www.zakonyprolidi.cz/cs/2020-264#prilohy). Při rozporu v hodnotách je potřeba vybrat platný údaj.
- Tlačítko **Označit vytápěné místnosti** otevře stránky podkladů. Vyberte režim, klikněte do místnosti a případně ji spojte s řádkem tabulky. Zkontrolujte všechna podlaží a výběr uložte. Úplná tabulka umožňuje sečíst čisté plochy vytápěných místností. Energeticky vztažná plocha se měří po vnějším obvodu, body samy neurčují plochy.
- V1 i V2 zpracují vyžádaný průkaz bez dotazu na povinnost ho opatřit. Výchozí postup neuplatňuje výjimku. Dříve výslovně zadané výjimky zůstávají zachované. Skutečná plocha a účel se dále používají ve výpočtu.
- Systém seřadí konstrukce podle součtu ploch násobených kladným rozdílem U vůči porovnávacím hodnotám. Navrhne až tři skupiny konstrukcí a opatření podle technologií. Souhrnný výpočet umí přepočítat obálku a porovnat účinek modelové rekuperace včetně ventilátorů. Výchozí klasifikace zůstává samostatná. Technická, ekonomická a ekologická proveditelnost ani dosažení cíle podle [§ 7 a § 8 vyhlášky č. 264/2020 Sb.](https://www.zakonyprolidi.cz/cs/2020-264#p8) nejsou zaručeny.
