# PENB master

PENB master je webová aplikace pro energetické specialisty, kteří připravují **průkaz energetické náročnosti budovy (PENB)**. V jednom projektu mají původní dokumentaci, odpovědi zákazníka, výpočtové zadání i výsledný návrh průkazu.

V režimu **Vyzkoušet DEMO bez registrace** vás PENBáček provede ukázkovým projektem **Bytový dům A**. Ukázka obsahuje podklady, doplňující otázky, číselné vstupy i výsledný průkaz. Funguje bez spuštění Codexu. [Otevřít ukázkový projekt](https://penb.sunio.cz/?ukazka=1)

## Od podkladů k průkazu

1. **Převzetí dokumentace.** Specialista založí projekt. Na testovacím webu může zákazníkovi před návštěvou poslat odkaz na vstupní dotazník. Zákazník přiloží půdorysy, řezy, technické zprávy, fotografie nebo štítky zařízení a popíše, jak se budova používá. Rozpracovaný dotazník mohou postupně doplnit oba.
2. **Příprava zadání.** Při volbě **Zpracovat s AI** vyhledá Codex údaje v podkladech a uvede, odkud je převzal. Specialista pak doplní chybějící údaje a rozhodne, které hodnoty použít, pokud si podklady odporují. Při volbě **Zadat ručně** specialista vyplní geometrii, konstrukce a technické systémy přímo ve formuláři. Ruční režim funguje bez AI.
3. **Kontrola a výpočet.** I po rozboru s AI si specialista může otevřít ruční zadání a upravit konkrétní hodnoty, například plochy oken podle fasád nebo účinnost zdroje tepla. Oba režimy používají stejné výpočtové jádro. Z potvrzených vstupů vypočítá energetické ukazatele a u podporovaného úplného zadání také energetickou třídu.
4. **Výstup.** Specialista si stáhne návrh průkazu v PDF a může zkontrolovat použité vstupy a výsledky výpočtu. Za odbornou kontrolu a vydání průkazu odpovídá energetický specialista.

## Jak začít

**Na webu** si zaregistrujte účet. Po schválení otevřete **Moje projekty** a zvolte **Založit projekt** nebo **Projít ukázku**. [Otevřít PENB master](https://penb.sunio.cz/)

Hotové projekty můžete archivovat a později vrátit mezi aktivní. Rozpracovaný projekt můžete po potvrzení odstranit i s podklady. Chyby a náměty pošlete správci tlačítkem **Nahlásit chybu**.

**Na vlastním počítači** potřebujete Python 3.10 nebo novější, Node.js a npm. V kořenovém adresáři repozitáře spusťte následující příkazy.

```sh
./setup.sh
./penb-master/start.sh
```

Aplikace poběží na [127.0.0.1:8788](http://127.0.0.1:8788). Pro místní rozbor s AI potřebujete také přihlášený Codex CLI. Zákaznické odkazy pro sdílený dotazník obsluhuje hostovaný portál. Tester může mít tři rozpracované projekty a dokončit tři za měsíc.

## Dokumentace a zdrojový kód

- [Uživatelský a provozní návod](penb-master/README.md) popisuje ruční zadání, práci s Codexem a ověření výsledků na referenční budově.
- [Frontend](penb-master/frontend) obsahuje rozhraní ve Vue. [Backend aplikace](penb-master/studio) ve FastAPI spravuje projekty, podklady, dotazníky a jednotlivé kroky zpracování.
- [Výpočtové jádro](backend) pochází z projektu RE:BUILD. Jeho původní technický popis včetně simulací v EnergyPlus je v [dokumentaci RE:BUILD](REBUILD.md).
