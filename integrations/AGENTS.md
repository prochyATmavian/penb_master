# Změny RE:BUILD pluginu

Při změně pluginu přečti
`skills/rebuild-local/references/contributing-process.md` a společný
`process-core.md`. SKILL.md je krátký rozcestník; nové podrobné instrukce patří
do příslušné reference s jasnou podmínkou použití. Nepřidávej historii verzí
před společný proces. Zachovej konkrétní omezení platných funkcí.

Kanonický provozní skill je `skills/rebuild-local/`, včetně references.
`scripts/package_local_plugin.py` z kořene projektu jej kopíruje do
`integrations/plugins/rebuild-assistant/skills/rebuild-local/`. Rekonstrukční
skill se upravuje přímo v pluginu. Neupravuj instalovanou cache.

Před přepisem znovu přečti soubor; pracují zde další agenti. Při překryvu změn
sluč aktuální obsah, nevracej starou kopii. Hodnocení vždy váže výsledky na
zmrazené hashe pluginu, backendu a vstupů. Chybějící skutečné běhy nelze
nahradit tvrzením o lepší kvalitě podle počtu testů či délky instrukcí.

Po změně sestav balíček, spusť
`.venv/bin/python scripts/evaluate_plugin_process.py lint` a příslušné
funkční testy. Pro procesní regrese použij
`tests/test_plugin_process_evaluation.py`; návod na skutečné A/B je v
`evaluations/plugin-process/README.md`. Při novém selhání přidej jeho
zdroje a hodnoticí kritéria do regresní sady, bez dat nebo klíčů uživatele
v distribuovaném pluginu. Nezměň dílčí výpočet na tvrzení o úplné shodě PENB.
