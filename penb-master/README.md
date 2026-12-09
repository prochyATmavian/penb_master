# PENB master

Lokální aplikace pro ruční zpracování PENB nebo převzetí údajů z dokumentace pomocí AI. Oba režimy používají stejné výpočtové jádro. Frontend je ve Vue, backend ve FastAPI. Projekty, originální soubory, odpovědi a výsledky se ukládají do vlastního adresáře `runtime/`.

## Spuštění

Po prvním stažení repozitáře připravte v jeho kořenovém adresáři závislosti a lokální Vue. Potřebujete Python, Node.js a npm podle [návodu k jádru](../README.md).

```sh
./setup.sh
cd penb-master
./start.sh
```

Otevřete [PENB master](http://127.0.0.1:8788). Při dalším spuštění stačí v adresáři aplikace zavolat `./start.sh`. Aplikace načítá jádro z nadřazeného adresáře. V samostatné pracovní kopii podporuje i původní sousední složku `semestrální projekt`. Přesunuté jádro lze vybrat pomocí `REBUILD_ROOT`, interpret pomocí `PENB_PYTHON`, port pomocí `PENB_PORT` a úložiště pomocí `PENB_DATA`.

Rozbor a převod vyžadují přihlášený Codex CLI a přístup ke službě OpenAI. Přihlášení lze zkontrolovat pomocí `codex login status`. Backend najde CLI v systému nebo v místní aplikaci ChatGPT. Model lze nastavit pomocí `PENB_CODEX_MODEL`. Nahrané soubory se nejprve uloží lokálně. Tlačítko **Zpracovat podklady** zahájí odesílání obsahu do Codexu. Diktování používá rozpoznání řeči prohlížeče, text lze také napsat.

## Ruční zadání

V dialogu **Nový projekt** vyberte **Ručně**. Tento postup nevyžaduje soubory ani přihlášení do Codexu. V oddílech lze pracovat v libovolném pořadí. Číslo vedle oddílu udává počet polí nebo tabulek k doplnění. Předvyplněné technické předpoklady můžete přepsat. Desetinné hodnoty lze zadat s čárkou i tečkou.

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

Vlastní položky můžete uložit pro další projekty ve stejném prohlížeči na stejné adrese. Pokud úložiště prohlížeče vymažete, vlastní katalog se ztratí. Uložený projekt obsahuje přímo použité hodnoty a na katalogu již nezávisí. Dotazník v režimu AI připojí vybrané vlastnosti k rozepsané odpovědi a vyčká na její uložení. V ručním režimu se hodnoty doplní přímo bez AI.

## Převzetí zadání z AI

V kroku **Výpočet** otevřete **Vstupy do výpočtu**. Zobrazí se původní číselné zadání předané jádru, i když už v projektu existují ruční změny. U souhrnného výpočtu jsou k dispozici přehled, parametry jednotlivých soustav, konstrukce a volba konkrétní hodiny. **Úplná data** obsahují také referenční výpočtová zadání, 744 hodin rozběhu a 8 760 hodnocených hodin. U podrobného výpočtu se zobrazí přímo struktura připravená jádrem. Přesná data lze stáhnout jako JSON. Odvozené veličiny a normové řady v náhledu jsou pouze pro čtení.

Přepínač **S AI / Ručně** je v záhlaví projektu. Ve třetím kroku **Výpočet** zvolte **Zkontrolovat a upravit ručně**. U souhrnného zadání editor načte i číselný výkaz fasád, účinnosti, předpoklady a výsledné vstupy z výměr místností. U podrobného zadání zpřístupní připravené skupiny výpočtu, místnosti a parametry posouzení. V obou případech můžete bez dalšího volání AI doplnit nucené větrání, chlazení i FVE s baterií. U podrobného zadání se doplněné větrání a chlazení řídí profily všech upravovaných zón. Doplnění FVE tímto způsobem je dostupné, pokud v zadání chybí také ostatní vlastní zdroje. Již připravené podrobné soustavy si ponechávají své původní parametry. Jiné změny rozsahu dotazníku mohou vyžadovat novou přípravu. Úprava textové poznámky sama nepřepočítá číselné parametry.

Při návratu k AI se ruční změny uloží samostatně v témže projektu. Původní zadání i případný výsledek AI zůstanou dostupné. Změny se do výpočtu promítnou po volbě **Vypracovat PENB** v ručním režimu. Při dalším uložení změněných vstupů přestane být předchozí ruční výsledek aktuální. Po souběžné úpravě z jiného okna server odmítne přepis starší verzí.

## Práce s budovou v režimu AI

1. **Příprava dokumentů.** Nahrajte PDF, DOCX, fotografie, IFC nebo text. Přidejte popis skutečného provozu. Každý originál má otisk SHA-256. U SKP a SKB aplikace uchová soubor a načte dostupný vložený náhled. K přesné geometrii takového modelu slouží výkres nebo export IFC.

   Po volbě **Zpracovat podklady** backend sestaví seznam stran, čte původní text a vykresluje grafické podklady. Codex vrací hodnoty, místo ve zdroji, technické poznámky a označení neúplnosti či rozporu. Během rozboru se zobrazují uplynulý čas, průběžný odhad zbývající doby a stav každého souboru včetně počtu zpracovaných stran. Rozpracovaný rozbor lze zastavit a opakovat. Úspěšné dílčí extrakce se znovu použijí.

2. **Doplnění dotazníku.** Backend prochází katalog ve stálém pořadí. Shodné doložené údaje předvyplní, rozdílné hodnoty předloží k rozhodnutí. Výběr vybavení určuje doplňující otázky ve stejném formuláři. Zdrojovou stránku lze otevřít a převzatý údaj opravit. Číselné rozsahy, celé počty, data, výčty a povinná pole kontroluje backend.

3. **Výpočet.** Po volbě **Pokračovat ve zpracování** backend uzavře odpovědi. Pro dokončený jednózónový bytový dům s plochou střechou, podlahou na zemině, společným zdrojem pro vytápění a centrální teplou vodu (dálkové teplo, plynový kotel nebo přímá elektřina) a přirozeným větráním stačí čisté výměry stěn a souhrnné plochy výplní podle fasád a typu konstrukce. Codex přepíše údaje do číselného výkazu. Program zkontroluje rozměry, orientace, součet ploch a účinnosti. Další typy budov zpracovává podrobná větev jádra.

   Po volbě **Vypracovat PENB** server ověří otisk a revizi výkazu. Hodnocená budova, klasifikační reference, reference pro dokončenou budovu a vyčíslená opatření mají samostatné energetické bilance.

4. **Výsledek.** Výsledkem souhrnného režimu je nepodepsaný návrh s grafickým listem, protokolem A–K, třídami a výpočtovými předpoklady. Vydání přebírá energetický specialista. K opakování slouží uzavřené vstupy a strojově čitelný výpočet.

## Vstupy a rozhodování

Rozhodovací pravidla jsou v `studio/contract.py`, přechody mezi kroky v `studio/server.py` a převod v `studio/mapping.py`. Codex přijímá omezené úlohy pro čtení a převod. Ukládání, přípustné otázky, kontrola úplnosti, spuštění výpočtu i zpřístupnění výsledku mají pevná pravidla. Nová extrakce modelem může dát odlišnou interpretaci obtížně čitelného výkresu. Aplikace uchovává skutečně použitý rozbor, jeho zdroje a uzavřený soupis.

## Třeboňská 672 a ověření

Soukromé podklady ve složce `testovací vzorek/` a místní výstupy `overeni/trebonska-672/` nejsou součástí repozitáře. Testy, které je potřebují, se bez nich přeskočí.

Pokud jsou místní podklady k dispozici, tlačítko **Načíst vzorek Třeboňská 672** načte 21 originálů testovací budovy. S vloženými náhledy prochází rozborem 34 zdrojových stran a obrázků. Referenční průkaz je uložený odděleně. Až u hotového výpočtu aplikace nabídne jeho PDF a porovná vztažnou plochu, celkovou dodanou energii a neobnovitelnou primární energii včetně rozdílů.

Automatické testy lze spustit v adresáři projektu:

```sh
PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -m pytest -q -p no:cacheprovider tests
```

Testy kontrolují zdrojové soubory vzorku, vyplňování dotazníku, konflikty, ochranu proti souběžnému přepisu a výpočet syntetické budovy včetně stažení PDF. V integračním testu jsou pod kontrolou obě odpovědi modelu. Používá skutečné HTTP rozhraní aplikace, validátory i výpočtové jádro a zapisuje do dočasného úložiště.

### Ověření na skutečné budově

Skripty ve složce `overeni/` slouží k místnímu přepočtu Třeboňské, kontrole ohřevu vody a porovnání s hodinovými exporty DEKSOFTu. Vyžadují původní vstupy a výstupy uložené odděleně od zdrojového kódu.

U souhrnného výpočtu jedné obytné zóny lze využít úplné tabulky místností pro všechna vytápěná podlaží. Extraktor přepisuje řádky z výkresů a jádro kontroluje pokrytí podlaží, vyřazuje výtahové šachty a počítá součty. Opakované kopie téže tabulky se započítají jednou. Při chybějící tabulce nebo rozporu v plochách se použijí ostatní doložené vstupy. Doložené hodnoty čisté plochy, vnitřního objemu a činitele denní osvětlenosti mají přednost. Ke dříve uzavřenému projektu umí rozhraní `POST /studio/projects/{id}/calculate` přijmout také ověřený přepis v položce `drawings` spolu s revizí. Každá zdrojová strana musí odpovídat názvu a otisku originálu uloženého v projektu.
