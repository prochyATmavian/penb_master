"""Summarize this bounded foreign-source increment without changing old evidence."""
import hashlib,html,json,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-foreign-methods'

def read(path):return json.loads(path.read_text())
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def report():
    baseline=read(OUT/'baseline.json')
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as db:
        projects={i:hashlib.sha256(d.encode()).hexdigest() for i,d in db.execute('select id,document from projects')}
    assert projects==baseline['project_documents']
    changed=[name for name,sha in baseline['protected_artifacts'].items() if not (ROOT/name).exists() or digest(ROOT/name)!=sha]
    assert not changed,changed
    refs=read(OUT/'reference-report.json');plugin=read(OUT/'plugin-execution.json')
    compliance=next(r['result'] for r in plugin['receipts'] if r['tool']=='get_penb_compliance_register')
    annual=read(OUT/'annual-final/pipe-pump-dhw/result.json');quality=read(OUT/'qa/pdf-quality.json');replay=read(OUT/'qa/standalone-replay.json')
    assert quality['visual_review_complete'] and quality['page_bounds_check']=='pass'
    assert replay[0]['status']=='reproduced'
    assert '90 passed' in (OUT/'regression-final.txt').read_text() and '1 passed' in (OUT/'annual-final-test.txt').read_text()
    assert len(plugin['receipts'])==11 and plugin['tools']==151
    problems=[
      dict(id='czech_choices',reason='Úplné české použití není ověřené, protože zahraniční jádro neobsahuje všechny české poznámky ani národní volby.',
        proposed_resolution='Přezkoumat konkrétní české poznámky a volby podle registru zdrojů a připojit k nim samostatné kontrolní příklady.'),
      dict(id='foreign_source_authentication',reason='Úplnost a autenticitu zahraničních kopií nepotvrdil vydavatel, protože byly dostupné jako veřejné uživatelské nahrávky.',
        proposed_resolution='Před konečnou přejímkou porovnat použité články s vydavatelským nebo institucionálně dostupným vydáním a jeho opravami.'),
      dict(id='hourly_tests',reason='Šest hodinových případů není normově přijato, protože 315 z 340 porovnání zůstává nad přesnost tisku a nejsou vyřešeny všechny metodické a zdrojové rozpory.',
        proposed_resolution='Ověřit výklad podlahové sítě, rozložení kapacit a opravy publikovaných tabulek nezávislým výpočtem bez posouvání cílů nebo tolerancí.'),
      dict(id='zones_and_capacity',reason='Obecná dynamická bilance není dokončená, protože zbývá zpožděná pevná vazba přílohy D a ověřený český převod účinné kapacity C_R.',
        proposed_resolution='Doplnit obě metody s doloženými českými parametry a přijmout je na nezávislých vícezónových zkouškách.'),
      dict(id='solar_integration',reason='Nová komponenta obzoru neznamená automatické použití okolí každé budovy, protože přiřazení obzorů jednotlivým plochám ještě není propojené se sestavením modelu.',
        proposed_resolution='Připojit doložené obzory k plochám a ověřit celý roční převod klimatu i stínění proti nezávislé referenci.'),
      dict(id='remaining_systems',reason='Úplné soustavy nejsou ověřené, protože stále zbývají české referenční rozvody, automatické vychladnutí, odhad EEI, doprovodný ohřev a další technologie.',
        proposed_resolution='Implementovat potřebné větve po technologiích, nezávisle ověřit jejich skutečnou i referenční bilanci a nepodporované sestavy odmítnout.'),
      dict(id='ground_and_envelope',reason='Úplná obálka a reference nejsou přijaty, protože dosavadní větve zeminy, tepelných vazeb, Uem a zvláštních hranic nepokrývají všechny podporované budovy.',
        proposed_resolution='Doplnit a nezávisle ověřit chybějící větve se společnými fyzickými hranicemi a příslušnými českými parametry.'),
      dict(id='public_discrepancies',reason='Ve veřejných dílčích příkladech zůstávají tři neshody, z nichž jedna má doložené předčasné zaokrouhlení a dvě bilance dosud nemají uzavřené vysvětlení.',
        proposed_resolution='Zachovat přesné odchylky a ověřit zdrojové mezivýsledky nebo jiný nezávislý příklad stejné platné metody.'),
      dict(id='final_document',reason='Současné PDF je pracovní protokol, protože úplný závazný vzor a všechny podkladové normové výpočty ještě nejsou ověřené.',
        proposed_resolution='Po přijetí metod přiřadit každé povinné položce aktuálního vzoru ověřený údaj a prověřit protokol i grafickou část s prázdným místem pro specialistu.'),
      dict(id='enex',reason='Elektronické předání není ověřené, protože chybí potvrzené aktuální rozhraní a autorizovaný zkušební import ENEX.',
        proposed_resolution='Získat oficiální specifikaci nebo doložený povolený vzorek, implementovat převod a provést autorizovanou kontrolu importu.')]
    result=dict(version='0.8.29',complete_unsigned_penb=False,can_issue=False,energyplus_used=False,
      implementation=['Final EN15316-3 pipe equations 3–6 and explicit equivalent lengths','Actual heating pump power curves without extrapolation','DHW active/off circulation, dead legs and actual pump electricity integrated into annual plant/room balance','ISO52010 normal/horizontal beam, literal global split, explicit distant shading component and unshaded illuminance','Source review, three MCP tools, current-only validation report and PDF/replay provenance'],
      software_checks=dict(regression=90,annual_end_to_end=1,historical_reference_tests_executed=False),
      authored_hand_checks=dict(checks=15,passed=15,cases=6,published_normative_etalons=False,independently_published_acceptance_cases=0),
      current_component_comparisons=refs['summary'],six_hourly_suite=dict(executed=6,accepted=0,**refs['hourly_verification_suite']['summary']),
      annual_working_path=dict(evidence_bound=True,synthetic_not_a_house_result=True,variants=len(annual['cases']),pages=quality['cases'][0]['pages'],
        isolated_replay='reproduced',visual_review_complete=True,frozen_backend_files=len(annual['source_hashes']),implementation_sha256=annual['implementation_sha256'],
        dhw_flows_kwh=annual['cases']['actual']['systems']['dhw_distribution']['annual_flows_kwh']),
      plugin=dict(version=plugin['version'],tools=plugin['tools'],actual_verified_calls=11,installed_path=plugin['installed_plugin']),
      source_review=refs['international_method_checks']['source_review'],unresolved=problems,
      cooperation=compliance['completion_cooperation'],existing_data=dict(project_documents=len(projects),protected_artifacts=len(baseline['protected_artifacts']),unchanged=True),
      missing_implementation_is_not_missing_building_input=True)
    write(OUT/'verification.json',result)
    write(OUT/'preservation.json',result['existing_data'])
    deployed=read(OUT/'deployment.json');deployed.update(live_reference_verification_pending=False,installed_plugin_calls_verified=11,plugin_version=plugin['version']);write(OUT/'deployment.json',deployed)
    e=lambda v:html.escape(str(v))
    parts=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB - zahraniční normové metody 0.8.29</title><style>body{max-width:1120px;margin:30px auto;padding:20px;font:16px/1.5 system-ui;color:#183f36}section{border:1px solid #cadad3;border-radius:8px;padding:18px;margin:18px 0}td,th{padding:10px;text-align:left;border-bottom:1px solid #cadad3;vertical-align:top}table{width:100%;border-collapse:collapse}a{color:#176b55}.note{padding:20px;background:#fff0cf}code{overflow-wrap:anywhere}</style><h1>Použité zahraniční metody · 0.8.29</h1><p class="note"><b>Nové výpočty jsou implementované a prověřené v uvedeném rozsahu; úplný český PENB zatím není dokončený ani nezávisle přijatý.</b></p>',
      '<section><h2>Co je nově funkční</h2><ul><li>Ztráty čtyř typů potrubí z rozměrů, izolace a materiálu včetně ekvivalentních délek.</li><li>Skutečná příkonová křivka čerpadla bez extrapolace a dvojí korekce.</li><li>Rozvod teplé vody za chodu, v odstávce i ve slepých větvích, navázaný na roční společný zdroj a vratné teplo místností.</li><li>Sluneční složky BR/DNI, metoda rozdělení globálního záření, samostatný komponent vzdáleného stínění a osvětlenosti.</li><li>151 nástrojů v nainstalovaném pluginu, z toho tři nové; 11 skutečných MCP volání ověřeno.</li></ul></section>',
      '<section><h2>Co bylo skutečně ověřeno</h2><table><tr><th>Druh kontroly</th><th>Výsledek a význam</th></tr><tr><td>Software</td><td>90 testů a 1 roční průchod prošlo; nenahrazuje to normovou přejímku.</td></tr><tr><td>Nové rovnice</td><td>15/15 ručních kontrol v šesti vlastních příkladech; žádný z nich není nezávisle publikovaný normový etalon.</td></tr><tr><td>Veřejné příklady platných vydání</td><td>180/183 shod; 3 neshody zůstávají zachované.</td></tr><tr><td>Šest hodinových zkoušek</td><td>6 vypočteno, 0 normově přijatých; 315/340 odchylek nad přesnost tisku zůstává beze změny.</td></tr><tr><td>Roční dokument a replay</td><td>'+e(result['annual_working_path']['pages'])+' stran vizuálně zkontrolováno; 4 varianty; archivovaná kopie 101 backendových souborů reprodukovala výsledek.</td></tr></table><p>Historické návrhy se nespouštěly a tolerance ani publikované cíle nebyly přizpůsobené výsledkům.</p></section>',
      '<section><h2>Doklady a výstupy</h2><p><a href="reference-report.html">Úplný aktuální referenční protokol</a> · <a href="annual-final/pipe-pump-dhw/report.pdf">Syntetický pracovní PDF protokol</a> · <a href="annual-final/pipe-pump-dhw/replay.zip">Vstup a přepočet</a> · <a href="annual-final/runtime/engine.zip">Přesná kopie enginu</a> · <a href="verification.json">Strojová evidence</a></p><p>Nejde o přepočet Vranova ani žádné skutečné budovy: syntetická sestava byla zvolena pro ověření propojení metod; všechny původní projekty zůstaly beze změny.</p></section>',
      '<h2>Použité normové zdroje</h2>']
    for r in result['source_review']['reviews']:
        parts.append('<section><h3>'+e(r['foreign_adoption'])+'</h3><p><a href="'+e(r['original_document_url'])+'">Čtené zahraniční znění</a> · <a href="'+e(r['official_adoption_evidence'])+'">Oficiální doklad totožného českého převzetí</a></p><p>Ověřený rozsah: '+e('; '.join(r['locators']))+'</p>'+''.join('<p>'+e(f)+'</p>' for f in r['findings'])+'</section>')
    parts.append('<p>Uživatelské kopie nebyly vydavatelem autentizovány a české poznámky nebyly převzaté ze zahraničního textu; plné chráněné texty nejsou v pluginu ani v reprodukčním archivu.</p><h2>Co ještě zbývá a jak to vyřešit</h2>')
    for p in problems:parts.append('<section><h3>'+e(p['id'])+'</h3><p><b>Důvod:</b> '+e(p['reason'])+'</p><p><b>Řešení:</b> '+e(p['proposed_resolution'])+'</p></section>')
    parts.append('<h2>Kde může pomoci uživatel nebo specialista</h2>')
    for p in result['cooperation']:parts.append('<section><p><b>Podklad:</b> '+e(p['requested'])+'</p><p><b>Proč:</b> '+e(p['reason'])+'</p></section>')
    parts.append('<p>Ověřeno zachování '+e(len(projects))+' projektů a '+e(len(baseline['protected_artifacts']))+' předchozích artefaktů podle SHA-256; prázdné místo pro specialistu a blokace vydání zůstávají zachované.</p></html>')
    (OUT/'verification.html').write_text(''.join(parts))
    print(json.dumps({k:v for k,v in result.items() if k in ['version','software_checks','authored_hand_checks','plugin','existing_data']},ensure_ascii=False))

if __name__=='__main__':report()
