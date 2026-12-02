Toto je pouze syntetická ukázka doménového formátu a explicitního mapování.
Není úplným zadáním PENB ani použitelnou mapou skutečného DEKSOFTu.
Selektory, názvy formulářů a enumy jsou záměrně označené SYNTHETIC/TESTOVACÍ;
pro živý přenos je nahraďte samostatně pozorovaným, verzovaným registrem.

Lokální příprava bez přístupu do prohlížeče:

.venv/bin/python -m integrations.deksoft schema
.venv/bin/python -m integrations.deksoft prepare --input integrations/deksoft/examples/prepared-synthetic.json --bindings integrations/deksoft/examples/bindings-synthetic.json --output /tmp/deksoft-synthetic-record-001

Každý výstup vyžaduje novou složku; existující záznam CLI nepřepisuje.
Stav prepared potvrzuje jen zde předepsané položky; žádný import, uložení,
otevření v DEKSOFTu, výpočet, ČSN shodu ani podpis neprovádí.
Pro skutečný saved/reopened readback použijte verify s odpovídajícím capture.
