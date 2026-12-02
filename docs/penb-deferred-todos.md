# Odložené úkoly PENB

## Volitelné rozšíření: podrobná akumulace chladu s PCM

- **ID:** `PENB-PCM-COLD-STORAGE`.
- **Stav:** Mimo povinný rozsah shody s ověřeným DEKSOFTem 8.1.4 na výslovný pokyn uživatele dne 11. 11. 2026; dřívější odložení z 29. 10. 2026 zůstává v historii.
- **Podklad rozhodnutí:** [kontrola živého DEKSOFTu](../artifacts/penb-cold-storage-PCM-2026-11-11/deksoft-inspection/findings.json) a [pokyn uživatele k rozsahu](../artifacts/penb-pcm-scope-2026-11-11/scope-decision.json); v kontrolovaném rozhraní je doložená účinnost distribuce a akumulace, samostatný PCM model nalezen nebyl.
- **Povinný rozsah zůstává:** zjednodušené účinnostní zohlednění distribuce a akumulace chladu pro PENB; rozhodnutí nevyřazuje tuto metodu ani ji nenahrazuje ideálním zásobníkem.
- **Rozsah:** podrobný výpočet zásobníku chladu s materiálem měnícím skupenství, například CRISTOPIA STL; tento úkol není obecnou podmínkou PENB budovy bez takového zařízení.
- **Co doplnit:** rozřešit výklad znamének tepelných toků, podílu fází, referenční entalpie a jednotek v PCM větvi EN 16798-15 pomocí čitelného CEN/TR 16798-16:2017 (§9.2–9.3 a příloha D) nebo doloženého vysvětlení vydavatele.
- **Ověření před uzavřením:** doložit zvolený výklad, nezávislé číselné případy nabíjení, vybíjení a přechodu fází, zachování energie, periodický roční stav a návaznost na hlavní výpočet i výstup PENB.
- **Do té doby:** zachovat existující pracovní implementaci a její omezení; interpretovaná PCM větev se nesmí označovat za normově ověřenou.
- **Při použití v budově:** zvolené PCM zařízení musí zůstat výslovně označené jako neověřený rozsah; nelze je tiše vynechat nebo nahradit ověřenou soustavou.

Tato změna rozsahu nemění výpočty, dosavadní přejímací výsledky ani stav ostatních metod. Podrobný PCM výpočet neblokuje dokončení sjednaného rozsahu nástroje a nepřijímá se tím jako normově ověřený. Pokud výrobce doloží samostatný podporovaný PCM postup, jeho zařazení do rozsahu se znovu posoudí.
