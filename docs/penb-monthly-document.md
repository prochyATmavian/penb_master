# Měsíční dokumentový průchod A–K

Stav k 12. listopadu 2026. Tento doplněk dokončuje dokumentovou cestu nad uzavřeným měsíčním výpočtem. Nemění tepelné metody, referenční budovu, soustavy ani původní pracovní export. Stavy jejich přejímek zůstávají zachované.

## Co chybělo a co bylo doplněno

Původní projektový výpočet končil pracovním protokolem a označoval formální části E/F/G jako nedokončené. Nová samostatná vrstva skládá části A–K, grafické znázornění a prázdná pole specialisty. Přidává názvy a popisy zón, konstrukcí a soustav, podklady k vykazovaným údajům VZT/osvětlení a zdroje informací k realizaci opatření. Chybějící údaje vrací jako konkrétní otázky s cestou do vstupu; úplné PDF se při jejich absenci nevytvoří.

Část E přebírá uzavřenou bilanci a rozděluje prostup na stěny, střechy, exponované podlahy, okna, dveře, zeminu, nevytápěné sousedy a mosty. Zachovává vlastní teploty provozních stavů, znaménka, využití zisků a samostatné mezizónové/korekční členy. Součty se musí rovnat původnímu výsledku. Část F rozlišuje konstrukční U podlahy od zemního H a odděluje klasifikační a požadavkovou referenci. Část G zachovává zónové a společné fyzické zdroje, pomocnou energii, účinnosti přenosu, TV v m³, ventilátory, osvětlení a účty solárního tepla. Pomocná elektřina se nepřičítá dvakrát.

## Použití z připravených dat

1. Zaregistrujte a přezkoumejte běžný měsíční případ přes stávající `monthly-comparison`; připravte jeho platný `Request` se současnou revizí, geometrií a zdrojovým faktem.
2. Načtěte `GET /api/penb/monthly-document/schema`; připravte `Supplement` podle skutečně použitých konstrukcí, zón a zařízení.
3. Uložte doplněk přes `POST /api/projects/{id}/penb/monthly-document/supplements`. Registrace sama nevytváří zdrojový fakt. Doplněk musí mít vlastní přezkoumaný fakt `whole_building`, `status=documented`, `disposition=use`, který odkazuje na originál a vrácený `target_path`.
4. Sestavte požadavek `{calculation, supplement, supplement_ref}` a odešlete jej na `POST /api/projects/{id}/penb/monthly-document`. Přezkoumaná hodnota faktu musí přesně odpovídat celému doplňku; změněný originál, revize nebo geometrie se odmítnou.
5. Při `content_complete=false` zodpovězte položky `missing[].question` a přezkoumejte doplněné podklady. Původní zaregistrovaný doplněk se nepřepisuje; změna dostane nové ID a novou zdrojovou kontrolu.
6. Při úplných podkladech vytvořte `/pdf` a `/bundle`; `/verify` znovu načte originály, provede výpočet a zkontroluje protokol i volitelný SHA-256 PDF.

Příkaz pro lokální API:

```sh
.venv/bin/python scripts/create_monthly_penb.py ID_PROJEKTU request.json output/moje-penb
```

Balíček obsahuje `penb.pdf`, přesný požadavek, dokumentový protokol, výpočet, stav ENEX a manifest s otisky. Originály podkladů zůstávají v projektu. Balíček bez nich nenahrazuje opětovnou kontrolu zdrojových faktů.

## Ověření a jeho meze

Ověření zahrnuje nové přijímací a negativní zkoušky, regresní testy stávajících měsíčních větví, případy se samostatnými i společnými zdroji a skutečný HTTP průchod přes dočasnou SQLite databázi. PDF je reprodukovatelné po bajtech. Výsledky jsou v `artifacts/penb-monthly-complete-2026-11-12/verification.json`; nové výpočty a PDF mají vlastní evidenci a nepřepisují dřívější přejímky.

DEKSOFT se porovnává s dříve autenticky získanými cíli na totožných číselných kontrolních zadáních; nový serverový výpočet DEKSOFTu se tímto během netvrdí. Rozdíl propojeného útlumu byl podle ČSN vysvětlen a uzavřen v předchozí přejímce a nepřelaďuje se. Zde se kontroluje zachování jeho výsledku.

Syntetické zkoušky ověřují funkční návaznost a číselnou integritu. Jejich profily, adresy a technické nálezy H jsou výslovně fiktivní; nejde o PENB skutečné nemovitosti ani o důkaz nezávislé normové správnosti všech kombinací obecného programu. `content_complete=true` znamená úplnost dokumentových podkladů. Nemění `used_methods_independently_accepted` ani `can_issue`; ty zůstávají false. Úplný nezávislý přejímací případ konkrétní reálné budovy se musí hodnotit samostatně, nikoli nahrazovat počtem testů.

K oficiálnímu vydání patří odborné převzetí, identifikace a podpis oprávněného specialisty a evidence ENEX. Autentizované odeslání a přejímka oficiálního XSD jsou nadále odložené uživatelem. U budov vyžadujících nejvýše hodinový krok se měsíční export nepoužije; dosavadní kontrola použitelnosti to vynucuje.

## Zdroje rozsahu dokumentu

- Vyhláška č. 264/2020 Sb. v účinném znění: § 9 a příloha 4, části A–K; [e-Sbírka](https://e-sbirka.gov.cz/sb/2020/264).
- MPO: [Průkaz energetické náročnosti budovy](https://mpo.gov.cz/cz/energetika/uspory-energie/uspory-v-praxi/prukaz-energeticke-narocnosti-budov/prukaz-energeticke-narocnosti-budovy--277417/).
- Použitý lokální konsolidovaný vzor: `artifacts/penb-pipeline-2026-10-28/output/current-template/source/Sb_2020_264_2024-09-01_IZ.pdf`, SHA-256 `da130924ddf434788f450919c860919b63e86202954e7e2e75b40280c6e161e8`.
