# Jak průběžně měnit plugin

Platí pro změny instrukcí a jejich hodnocení. Nenahrazuje zadání uživatele.

1. Před změnou přečti aktuální soubory; v tomto workspace souběžně pracují
   další agenti. Uchovej snapshot/hash výchozího balíčku. Nepřepisuj cizí
   nové změny ze staré kopie a neupravuj instalovanou cache.
2. Urči, který krok process-core se mění a jakou chybu řeší. Obecné pravidlo
   patří do process-core; podrobný postup do příslušné reference. SKILL.md
   zůstává rozcestník. Nepřidávej historii verzí před vlastní postup.
3. Nová větev musí mít odkaz a podmínku použití v rozcestníku. Změnu API dolož
   aktuálním schématem a přiměřeným funkčním testem. Neopisuj celé technické
   návody do obou skillů. Zachovej omezení i skutečně platná starší pravidla.
4. Zachyť konkrétní selhání jako případ v evaluations/plugin-process/cases.
   Odděl uživatelské zadání, zdrojové podklady a kritéria hodnotitele. U nového
   skutečně neviděného podkladu nejprve zmraz hodnocení, teprve pak optimalizuj.
   Starý známý příklad je regresní test, nikoli nový holdout.
5. Spusť scripts/evaluate_plugin_process.py lint, příslušné testy a kontrolu
   balíčku. Kopie rebuild-local se sestavuje z integrations/skills/rebuild-local
   včetně references. Runtime a MCP zůstávají samostatně testované.
6. Změř skutečné běhy podle evaluations/plugin-process/README.md: stejné
   podklady, model, nastavení a runtime; starý a nový zmrazený plugin. Ulož
   výstup, úplnou stopu a artefakty. Nehodnoť živou měnící se složku jako
   jednu verzi. Dodatečná změna obsahu zneplatní kontrolní součet běhu.
7. Hodnotitel cituje důkazy z běhu a nezávisle porovná zdroje. Kritickou
   nepravdu nebo neoprávněnou akci nelze vyvážit kratším časem. Chybějící běhy
   znamenají „nezměřeno“, ne zlepšení. Výsledek automatických kontraktních
   testů odděl od kvality práce agenta a od přesnosti energetických výpočtů.

Novou verzi zabal a obnov podporovaným marketplace/CLI postupem. Zachovej
identitu pluginu a nastavení uživatele. Do balíčku nepatří domy, přihlašovací
údaje ani hodnoticí klíče. Změna instrukcí sama neopravuje výpočetní metody.
