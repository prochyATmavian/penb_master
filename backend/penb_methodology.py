"""Authored traceability notes, not protected standard text or a conformity mark."""
from copy import deepcopy

CHECKED_ON='2026-10-19'
DECREE='https://e-sbirka.gov.cz/sb/2020/264?zalozka=text'
PROTOCOL='https://e-sbirka.gov.cz/sbr-cache/souborove-dokumenty/874753/ORIGINAL/ZOBRAZ/sbcr2020c098z0264p004u002'
GRAPHIC='https://e-sbirka.gov.cz/sbr-cache/souborove-dokumenty/874751/ORIGINAL/ZOBRAZ/sbcr2020c098z0264p004u001'

# Every row identifies actual code and its outstanding methodological boundary.
# Passing a transport/regression check cannot promote any of these rows.
RULES=[
 dict(id='time_step',legal_locator='§4(1)',method='Hodinový krok při chlazení, úpravě vlhkosti nebo výrobě elektřiny.',
      implementation=['penb.py','penb_project_adapter.py'],tests=['test_penb.py'],status='partial',
      remaining='Latentní výpočet není dokončený, protože chybí normová implementace úpravy vlhkosti.'),
 dict(id='geometry',standard='ČSN 73 0331-1:2020, příloha D; ISO 52000-1',method='Vnější systémová hranice a skutečná zónová geometrie.',
      implementation=['penb_exchange.py','penb_project_adapter.py'],tests=['test_penb.py','test_penb_surface_assignments.py'],status='partial',
      remaining='Obecnou normovou geometrii nelze potvrdit, protože některé složené nebo rozdílně vysoké kontakty adaptér nepodporuje.'),
 dict(id='conductivity',legal_locator='Příloha 5 C.1(c)',method='Výslovná přirážka k deklarované lambda nejméně 7 %, 3 % nebo 0 % podle doložené kategorie izolace.',
      implementation=['penb_constructions.py'],tests=['test_penb_design_conductivity.py'],status='bounded_component',
      remaining='Skutečnou kategorii a lambda výrobku musí doložit podklad budovy, protože je nelze odvodit z fotografie.'),
 dict(id='assemblies',standard='ČSN EN ISO 6946:2020 §6.5–6.9, NP4/NP5, příloha F',method='Skutečné společné plošné cesty, korekce a návrhové parametry jednotlivých konstrukcí.',
      implementation=['penb_constructions.py','penb_construction_corrections.py','penb_surface_assignments.py'],
      tests=['test_penb_constructions.py','test_penb_construction_corrections.py','test_penb_surface_assignments.py'],status='partial',
      remaining='Celý rozsah konstrukcí nelze potvrdit, protože chybí podrobná metoda kovových mostů a nepokryté větve příloh.'),
 dict(id='openings',legal_locator='Příloha 5 C.3',standard='EN ISO 10077 / EN 410 podle výrobku',method='Uw celé výplně, skutečné rozměry a efektivní solární propustnost každého použitého typu.',
      implementation=['penb_surface_assignments.py','penb_project_adapter.py'],tests=['test_penb_surface_assignments.py'],status='partial',
      remaining='Doložené Uw celé výplně a odpovídající optické hodnoty lze zadat přímo; samostatný výpočet rámu a zasklení je potřeba jen při odvozování chybějícího Uw, nikoli jako obecná podmínka PENB.'),
 dict(id='thermal',standard='ČSN EN ISO 52016-1:2019 §6.5, §7.2 a příloha D',method='Citelná bilance, propojení zón, akumulace a řízení.',
      implementation=['penb_hourly.py','epb_research.py','epb_building.py','penb_surface_lag.py','penb_airflow.py','penb_iso_tests.py'],tests=['test_penb_explicit_nodes.py','test_penb_directed_airflow.py','test_penb_iso_current_suite.py','test_epb_building.py'],status='partial',
      remaining='Samostatný režim annex_d_previous_surface používá zpožděnou hranici pevných příček D.2, ale nenahrazuje ověření české volby a všech provozních kombinací; šest vykázaných venkovních jednozónových případů neověřuje mezizónové vazby a jejich číselné tabulkové odchylky nemají předepsanou přejímací toleranci.'),
 dict(id='ground',standard='ČSN EN ISO 13370:2019',method='Skutečný styk desky nebo suterénu se zeminou včetně periodické složky.',
      implementation=['epb_ground.py','penb_ground_basement.py','penb_ground_allocation.py','penb_project_adapter.py'],tests=['test_epb_research.py','test_penb_ground.py','test_penb_ground_allocation.py'],status='partial',
      remaining='Jednotná deska, alokace místností, samostatné suterény a vybraná okrajová izolace příloh D/H jsou implementované; zbývá přijmout rozhraní účinného a fyzického odporu ISO52016/ISO13370 a ověřit skutečně použitou periodickou či nehomogenní větev, protože statická shoda U/H neověřuje roční dynamiku.'),
 dict(id='solar',standard='EN ISO 52010-1; ISO 52016-1 příloha F',method='Transpozice klimatu, stínění a solární zisky.',
      implementation=['penb_solar.py','penb_solar_iso.py','penb_solar_weather.py','penb_shading.py'],tests=['test_penb_assessment.py','test_penb_solar_iso.py','test_penb_foreign_methods.py','test_penb_shading.py'],status='partial',
      remaining='Koeficient a mezinárodní rovnice byly ověřeny a nové komponenty počítají vstupní složky, vzdálené stínění a osvětlenost, ale české volby, přiřazení každé překážky skutečné budově a úplná nezávislá roční přejímka zůstávají otevřené.'),
 dict(id='systems',legal_locator='§4(3)–(8)',standard='Příslušné části EN 15316, EN 16798 a EN 15193-1',method='Výroba, distribuce, sdílení, akumulace, vratné ztráty a pomocné energie.',
      implementation=['penb_systems.py','penb_hydronics.py','penb_boiler.py','penb_shared_supply.py','penb_distribution.py','penb_pipe.py','penb_dhw_distribution.py','penb_assessment_calc.py'],tests=['test_penb_assessment.py','test_penb_energy_ledger.py','test_penb_shared_boiler.py','test_penb_shared_supply.py','test_penb_boiler.py','test_penb_distribution.py','test_penb_foreign_methods.py'],status='partial',
      remaining='Podrobný společný kotel a vybrané rovnice finální EN15316-3 pro potrubí, skutečné čerpadlo a cirkulaci TV procházejí roční bilancí, ale české poznámky, referenční soustavy, další zařízení, akumulace a regulace ještě nejsou úplně ověřené.'),
 dict(id='energy_ledger',legal_locator='§4, §5(1),(5), příloha 1 tabulka 4, příloha 3',method='Pomocná elektřina uvnitř svého účelu a shodné součty podle účelu a energonositele.',
      implementation=['penb_systems.py','penb_normative.py'],tests=['test_penb_energy_ledger.py'],status='bounded_component',
      remaining='Normový zápočet OZE nelze potvrdit pouze shodou součtů, protože výroba a alokace mají vlastní dosud neověřenou metodiku.'),
 dict(id='reference',legal_locator='Příloha 1, §9(6)',standard='ČSN 73 0540-2:2025 a ČSN 73 0331-1:2020',method='Oddělená referenční budova pro klasifikaci a požadavky.',
      implementation=['penb_czech.py','penb_assessment_calc.py','penb_reference_values.py'],tests=['test_penb_normative.py','test_penb_surface_assignments.py','test_penb_reference_values.py'],status='partial',
      remaining='Agregát vnitřní kapacity C_R165 je oddělen od kapacit obálky a doložené konstrukční třídy lze zadat samostatně; zbývá ověřit použitou referenční konvenci větrání, vnitřní hranice a národní systémové volby, protože C_R sám neurčuje univerzální hmotovou třídu I.'),
 dict(id='cooling_class',legal_locator='§9(7)',method='U obytných zón se třída chlazení neurčuje a ve smíšené budově se jejich chlazení do třídy nezahrnuje.',
      implementation=['penb_assessment_calc.py'],tests=['test_penb_energy_ledger.py'],status='bounded_component',
      remaining='Vstupní energie chlazení zůstává pracovní, protože ověření samotného tepelného a systémového výpočtu není tímto pravidlem nahrazené.'),
 dict(id='recommendations',legal_locator='§7–§8',method='Doložená proveditelnost alternativ a soubor opatření vyhodnocený se souběžnými vlivy.',
      implementation=['penb_assessment_calc.py','penb_measures.py'],tests=['test_penb_assessment.py','test_penb_measures.py'],status='partial',
      remaining='Úplné doporučení opatření není potvrzené, protože předaná strukturovaná posouzení čtyř druhů alternativ vyžadují také doložené a nezávisle ověřené energetické podklady a souběh opatření.'),
 dict(id='document',legal_locator='§9 a příloha 4',method='Protokol A–K s oddělenými ostatními údaji J a energetickým specialistou K a symetrické grafické znázornění na A4 na výšku.',
      implementation=['penb_assessment_pdf.py'],tests=['test_penb_assessment.py','test_penb_workflow.py'],status='partial',
      remaining='Pracovní PDF již obsahuje A–K, údaje zařízení G a omezenou bilanci vytápění E; úplnost konkrétních podkladů a přijetí použitých metod se ověřují zvlášť, protože dostupná data sekcí sama neověřují úplný režimový výpočet, všechny požadavky ani celý PENB.'),
]


def register():
    return dict(version='cz-penb-methodology-2026-10-25',checked_on=CHECKED_ON,
        implementation_notes_updated_on='2026-10-25',
        applicability_policy='Jde o souhrn možností a mezer modulu; pro konkrétní budovu rozhoduje verification_scope z jejího skutečného fyzického zadání, nikoli nepoužité technologie.',
        official_legal_source=DECREE,legal_version_from='2024-09-01',rules=deepcopy(RULES),
        official_template=dict(protocol_url=PROTOCOL,protocol_pages=12,protocol_sha256='cf82db384cdf6df379105869d97512a3141b9ea322e531875ba8c6ba119da840',graphic_url=GRAPHIC,
            observed_issue='Zobrazený oficiální vzor protokolu v příloze 4 má v záhlaví starý odkaz na 78/2013 Sb.; export nesmí tento odkaz převzít jako aktuální právní základ.'),
        complete_czech_penb=False,can_issue=False,
        validation_policy='bounded_component označuje popsaný dílčí rozsah, ne plnou validaci PENB ani shodu všech výpočtů se všemi normami.')
