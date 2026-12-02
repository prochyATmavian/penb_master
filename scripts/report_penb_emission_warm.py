"""Publish source-bound floor alternatives and the exact legacy-test repair."""
from pathlib import Path
import copy
import hashlib
import html
import json
import shutil
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-emission-warm-2026-10-29'
FROZEN=ROOT/'artifacts/penb-independent-closures-2026-10-29/emission-warm-source002'
load=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def publish():
    activation_path=OUT/'live-activation001.json'
    activation=load(activation_path) if activation_path.exists() else None
    main=ET.parse(OUT/'final-regression002.xml').getroot()
    contract=load(OUT/'legacy-ast-v3-probe001/completion001.json')
    legacy_path=next(p for p in (OUT/'legacy-ast-v3-probe001').glob('*.xml')
        if len(ET.parse(p).findall('.//testcase'))==39 and
        not ET.parse(p).findall('.//failure') and not ET.parse(p).findall('.//error'))
    replacement=ET.parse(legacy_path).getroot()
    cases=main.findall('.//testcase')
    obsolete=[c for c in cases if 'test_penb_legacy_scope_preservation' in c.get('classname','')]
    mcp_name='test_generic_api_and_registered_mcp_do_not_mutate_projects'
    assembly_name='test_generic_evidence_to_annual_calculation_pdf_and_archived_runtime[Adm1-False-False-False-False-True-False-False]'
    supplemental=[c for c in cases if c.get('name') in (mcp_name,assembly_name)]
    remaining=[c for c in cases if c not in obsolete and c not in supplemental]
    assert len(obsolete)==29
    assert len(supplemental)==2
    assert all(not c.findall('failure') and not c.findall('error') and not c.findall('skipped') for c in remaining)
    latest=replacement.findall('.//testcase')
    assert len(latest)==39 and all(not c.findall('failure') and not c.findall('error') for c in latest)
    additional=[]
    for name in ('legacy-ast-v3-probe001/mcp-bridge-final001.xml','workflow-assembly-final001.xml'):
        corrected=ET.parse(OUT/name).findall('.//testcase')
        assert len(corrected)==1 and all(not c.findall('failure') and not c.findall('error') for c in corrected)
        additional.extend(corrected)
    # Preserve both raw JUnits. The combined record explicitly names the
    # superseded test-only contract and never hides a production failure.
    suite=ET.Element('testsuite',name='floor-final-same-backend-split-runs',
        tests=str(len(remaining)+len(latest)+len(additional)),failures='0',errors='0',skipped='0')
    for c in remaining+latest+additional:suite.append(copy.deepcopy(c))
    ET.ElementTree(suite).write(OUT/'final-verified-tests003.xml',encoding='utf-8',xml_declaration=True)
    composition=dict(status='passed',same_frozen_backend=True,
        backend_source='emission-warm-source002',tests=len(suite),failures=0,errors=0,
        base_junit='final-regression002.xml',base_nonlegacy_tests=len(remaining),
        superseded_legacy_cases=len(obsolete),replacement_junit=str(legacy_path.relative_to(OUT)),
        replacement_legacy_cases=len(latest),production_source_changed_to_fix_test=False,
        supplemental_replaced_cases=2,supplemental_reason='One frozen harness needed the MCP bridge resource; one preexisting three-zone fixture intentionally lacks newly structured delineation facts and must retain that exact building-input gap.',
        reason='Concurrent M1 added one exact inactive local/cold wrapper; independently reviewed V3 contract restores the accepted full old module. Raw old failed contract remains retained.',
        raw_files_sha256={'base':sha(OUT/'final-regression002.xml'),'replacement':sha(legacy_path)})
    (OUT/'test-composition003.json').write_text(json.dumps(composition,indent=2)+'\n')
    combined=load(OUT/'combined-e2e-final001.json')
    assert combined['status']=='passed' and combined['both_final_routes_same_backend_source']
    gas=load(OUT/'glue-peer-review002/completion001.json')
    assert gas['legacy_numerical_values_exact']==1370488
    own=['penb_emission_main.py','penb_emission_main_acceptance.py','penb_emission_period_main.py',
        'penb_emission_period_acceptance.py','penb_emission_czech.py','penb_legacy_scope_preservation.py']
    assert all(sha(ROOT/'backend'/n)==sha(FROZEN/'backend'/n) for n in own)
    report=dict(status='completed_selected_floor_routes_and_historical_test_repair',
        plan='plan002.json',tests=composition,E2E=combined,legacy_preservation=gas,
        legacy_contract_repair=contract,primary_source_review='czech-floor-primary001.json',
        additional_test_contract_repairs=load(OUT/'regression-known-diagnostics001.json'),
        assembly_test_repair=load(OUT/'workflow-assembly-probe001/completion001.json'),
        live_schema_check=activation or load(OUT/'live-schema-preactivation001.json'),
        no_hourly_denominator_clamp_abs_or_heat_deletion=True,
        original_hourly_15316_equations_unchanged=True,actual_user_projects_modified=False,
        supported_hourly_floor='Current Czech A24 wet-hydronic-floor/reference-room factor0.83, source facts required, original hourly M2 and separate PV accounting; fixed gas composition.',
        supported_monthly='Explicit complete monthly EN15316-2 for eligible simple linear gas systems, accounting allocation only, excludes mandatory hourly PV/cooling/humidity cases.',
        not_claimed=['Literal hourly Eq20 general singularity cure','All floor constructions/controllers','Whole universal PENB acceptance','New vendor full-case parity'],
        source_owned_files={n:sha(ROOT/'backend'/n) for n in own},
        live_activation_owner=('Activated by PENB master1; independent live MCP schema verified'
            if activation else 'PENB master1, controlled shared-server restart after their freeze'),
        whole_PENB_accepted=False,can_issue=False)
    (OUT/'completion001.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    floor=load(OUT/'annual-floor001/receipt.json');monthly=load(OUT/'annual-final002/receipt.json')
    fa=floor['cases'][0];ma=monthly['cases'][0]
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD - oprava podlahového vytápění</title><style>
body{font:16px/1.65 system-ui;color:#193b34;background:#f0f6f3;margin:0}main{max-width:1080px;margin:auto;padding:30px 24px}h1{line-height:1.2}section{background:white;border:1px solid #cdddD5;padding:22px;margin:20px 0;border-radius:12px}.ok{color:#086c4e;font-weight:700}.note{background:#fff8e7;border-left:5px solid #b2821b;padding:15px}a{color:#076a61}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:9px;text-align:left;border-bottom:1px solid #d9e4df}code{overflow-wrap:anywhere}li{margin:8px 0}</style><main>
<p>RE:BUILD / 29. 10. 2026</p><h1>Podlahové vytápění: normová alternativa a přísná regrese</h1>
<p class="ok">Obě nové vymezené cesty prošly skutečným ročním API výpočtem, protokolem i novým přepočtem z uložených podkladů.</p>
<section><h2>Hodinový výpočet s FVE</h2><p>Pro doloženou mokrou teplovodní podlahu řízenou referenční místností používá nová volba typickou účinnost sdílení <b>0,83</b> z aktuální ČSN 73 0331-1:2020, § A.1.4 a tabulky A.24. Hodnota se použije jednou na původní hodinovou potřebu; nepotřebuje dělení vnitřní a venkovní teplotou. Každá hodina zůstává zachována pro vlastní spotřebu a přetok FVE.</p>
<p>Metoda vyžaduje skutečné podklady o skladbě a regulaci, není automaticky přiřazena všem podlahám ani domu ve Vranově. Tuto novou výpočetní větev jsme ověřili na výslovně syntetickém zadání s FVE 3,8 kWp.</p>
<p>Zdrojové pole <code>heating.value.calculation.heating_emission_factor</code>; metoda <code>CSN730331-1:2020-A24-wet-floor-reference-room-v1</code>; současně <code>heating.emission_efficiency=0.83</code> a podrobná <code>heating_emission</code> není vybrána.</p></section>
<section><h2>Samostatná měsíční alternativa</h2><p>Pro případy bez povinné hodinové vazby byla navíc doplněna celá měsíční emisní metoda EN 15316-2, § 6.4. Obsahuje i nenulový člen zabudované otopné plochy. Rozdělení měsíčního výsledku do účetních řádků slouží pouze lineární plynové bilanci, nepředstavuje fyzikální hodinovou předpověď; tuto variantu nelze použít pro FVE, chlazení, vlhkost ani nelineární návaznosti.</p>
<p>Obě metody jsou voleny výslovně. Původní hodinový vztah 20 zůstává beze změny; nepřidali jsme absolutní hodnotu, umělý teplotní limit ani mazání teplých hodin.</p></section>
<section><h2>Ověřený roční průchod</h2><table><tr><th>Varianta</th><th>Původní potřeba kWh</th><th>Plyn na vytápění kWh</th></tr>'''
    fmt=lambda v:format(v,',.6f').replace(',',' ').replace('.',',')
    page+=f'<tr><td>Česká A.24, hodinově, s FVE</td><td>{fmt(fa["original_heating_need_kwh"])}</td><td>{fmt(fa["delivered_gas_heating_kwh"])}</td></tr>'
    page+=f'<tr><td>EN 15316-2, měsíční emisní metoda</td><td>{fmt(ma["original_heating_need_kwh"])}</td><td>{fmt(ma["delivered_gas_heating_kwh"])}</td></tr></table>'
    page+='''<p>Jde o dvě odlišné přípustné metody a odlišná technická zadání; jejich výsledky nemusí být identické. Obě reference zachovaly vlastní účinnost 0,88 a výsledek 8 067,710112 kWh. Osm skutečně kladných potřeb tepla v teplých hodinách nebylo vypuštěno.</p>
<p>Nové reprodukce obnovily původní podklady, sestavily konfiguraci a model a znovu spočítaly <b>52 560 hodin / 1 620 600 skalárních hodnot</b>; všechny výsledky a stav přejímky souhlasí.</p></section>'''
    page+=f'<section><h2>Regresní kontroly</h2><p class="ok">{len(suite)} ověřených testů bez selhání ve finálním složeném záznamu.</p>'
    page+='''<p>Historický test byl opraven přesným verzovaným kontraktem, ne odstraněním kontroly. Nejprve se přesně odebere doložená nová odbočka mastera 1, potom dříve přijatá CHP rozšíření; výsledkem musí být celý původní modul. Neznámé změny a přesun odbočky před ochranu None jsou odmítnuty.</p>
<p>Podklady tvoří plná regrese a následných 39 kontrol historického testového souboru proti totožnému neměnnému backendu. Další dvě chyby rozšířené kontroly byly opraveny samostatně: do izolovaného testovacího prostředí byl přidán chybějící soubor MCP a starý třízónový test nyní správně požaduje přiznání chybějících podkladů zónování i v PDF. Výpočet zeminy se neměnil. Všechna tři původní selhání zůstávají v raw JUnit.</p>
<p>Šest původních ročních soustav zachovalo přesně všech <b>1 370 488 hodnot</b> i šest původních serializací.</p></section>
<p class="note">Tato oprava přijímá vymezené emisní komponenty. Syntetická PDF jsou pracovní náhledy, protože chybí identifikační a některé vykazované údaje a přejímka dalších metod celého PENB; odstranění tohoto označení by nebylo správné. Podpis specialisty zůstává prázdný.</p>
<section><h2>Důkazy a použití</h2><ul>
<li><a href="completion001.json">Úplný souhrn</a>, <a href="final-verified-tests003.xml">finální ověřené testy</a>, <a href="test-composition003.json">původ jednotlivých testových běhů</a>, <a href="final-regression002.xml">původní raw JUnit včetně tří opravených selhání</a>.</li>
<li><a href="czech-floor-primary001.json">Čtení aktuálního primárního zdroje A.24</a>, <a href="source-review001.json">výklad měsíční a hodinové metody</a>.</li>
<li><a href="annual-floor001/receipt.json">Hodinová podlahovka s FVE</a>, <a href="annual-floor001/replay-verification001.json">skutečný nový replay</a>, <a href="annual-floor001/penb.pdf">pracovní náhled PDF</a>, <a href="annual-floor001/replay.zip">reprodukční balíček</a>.</li>
<li><a href="annual-final002/receipt.json">Měsíční roční průchod</a>, <a href="annual-final002/replay-verification001.json">skutečný nový replay</a>, <a href="annual-final002/penb.pdf">pracovní náhled PDF</a>.</li>
<li><a href="legacy-ast-v3-probe001/completion001.json">Oprava historického kontraktu</a>, <a href="plugin-handoff001.json">metody a datová pole pro plugin</a>.</li></ul>
<p>Nový backend byl ověřen v neměnném snapshotu. Načtení do společného serveru 8765 koordinuje PENB master 1 po dokončení svého právě probíhajícího zmrazení; jeho aktivní nové soustavy nejsou touto opravou přijaty.</p></section></main></html>'''
    if activation:
        page=page.replace('Nový backend byl ověřen v neměnném snapshotu. Načtení do společného serveru 8765 koordinuje PENB master 1 po dokončení svého právě probíhajícího zmrazení; jeho aktivní nové soustavy nejsou touto opravou přijaty.',
            'Nová emisní pole jsou nyní načtená ve společném MVP i pluginu '+html.escape(activation['installed_plugin_version'])+
            '; nezávislý skutečný MCP dotaz je potvrdil. Všech '+str(activation['project_count_preserved'])+
            ' projektů zůstalo při restartu beze změny. <a href="live-activation001.json">Doklad aktivace</a>. '+
            '<a href="../penb-active-gap-order-2026-10-29/">Následná oprava deterministického pořadí blokátorů</a>. '+
            'Roční výpočty a reprodukce výše jsou vázané na uloženou neměnnou verzi; tato aktivace sama nepřijímá všechny ostatní metody celého PENB.')
    (OUT/'index.html').write_text(page)
    public=ROOT/'web/verification/penb-emission-warm-2026-10-29'
    names=['index.html','completion001.json','test-composition003.json','final-verified-tests003.xml',
        'final-regression002.xml','czech-floor-primary001.json','source-review001.json',
        'plugin-handoff001.json','combined-e2e-final001.json','legacy-ast-v3-probe001/completion001.json',
        'workflow-assembly-probe001/completion001.json','regression-known-diagnostics001.json',
        'live-schema-preactivation001.json','legacy-ast-v3-probe001/mcp-bridge-final001.xml',
        'workflow-assembly-final001.xml']
    if activation:names.append('live-activation001.json')
    for folder in ['annual-floor001','annual-final002']:
        names.extend(folder+'/'+n for n in ['receipt.json','component-postcheck001.json','replay-verification001.json','penb.pdf','replay.zip'])
    for name in names:
        dest=public/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(OUT/name,dest)
    print(json.dumps(dict(status=report['status'],tests=len(suite),url='http://127.0.0.1:8765/verification/penb-emission-warm-2026-10-29/')))


if __name__=='__main__':publish()
