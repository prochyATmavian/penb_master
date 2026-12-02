"""Append-only handoff for the selected current storage method, not PENB issue."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,html,json,shutil,sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-thermal-store-2026-10-28'
WEB=ROOT/'web/verification/penb-thermal-store-2026-10-28'
SHA=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def run():
    target=OUT/'thermal-store-gate001.json'
    assert not target.exists(),'Append-only handoff already exists'
    evidence={
        'source-peer':OUT/'source-review/source-code-peer003.json',
        'norm-operator':OUT/'independent/operator-audit002.json',
        'main-book':OUT/'independent/main-audit002.json',
        'monthly-summary':OUT/'independent/main-summary-audit002.json',
        'acceptance-raw':OUT/'independent/acceptance-audit002.json',
        'acceptance-disposition':OUT/'independent/acceptance-disposition001.json',
        'reference-role-binding':OUT/'independent/reference-role-audit001.json',
        'adapter':OUT/'intake/project-handoff003.json',
        'preservation':OUT/'preservation/attempt001/six-gas-service-preservation.json',
        'dependency-review':OUT/'preservation/manual-dependency-review001.json',
        'thermal-coupling':OUT/'coupled-final/actual-thermal-coupling002.json',
        'stdio-transport':OUT/'public-api/stdio-receipt002.json',
        'conditional-reporting':OUT/'reporting/reporting-freeze001.json',
    }
    parsed={k:json.loads(p.read_text()) for k,p in evidence.items()}
    for name in ['norm-operator','main-book','monthly-summary','reference-role-binding','thermal-coupling']:
        assert parsed[name]['status']=='PASS',name
    assert parsed['acceptance-raw']['status']=='FAIL'
    assert len(parsed['acceptance-raw']['failures'])==1
    assert parsed['acceptance-raw']['failures'][0]['case']=='reference_purpose'
    assert parsed['preservation']['status']=='passed'
    assert parsed['source-peer']['status']=='accepted_bounded_scope_with_exact_turnover_guard'
    assert parsed['thermal-coupling']['proof']['room_feedback_verified']
    assert not parsed['thermal-coupling']['can_issue']
    assert parsed['norm-operator']['core_sha256']==SHA(ROOT/'backend/penb_thermal_store15316.py')
    for name in ['main-book','monthly-summary']:
        assert parsed[name]['source_files_before']==parsed[name]['source_files_after']
        for path,digest in parsed[name]['source_files_after'].items():
            assert SHA(ROOT/path)==digest,path
    for path,digest in parsed['adapter']['source_files'].items():assert SHA(ROOT/path)==digest,path
    for path,digest in parsed['thermal-coupling']['source_manifest'].items():assert SHA(ROOT/path)==digest,path
    sys.path.insert(0,str(ROOT))
    from backend.penb_seasonal_gas_proof import REVIEWED_DEPENDENCIES
    for path,digest in REVIEWED_DEPENDENCIES.items():assert SHA(ROOT/'backend'/path)==digest,path
    suites={
        'Čerstvá hlavní kniha, reference, mutace a běžný příjem':OUT/'main-integration003.xml',
        'Zdrojové vstupy, plynový doohřev a skutečné podíly místností':OUT/'intake/project-tests003.xml',
        'Nezávislé operátory a Fraction svědci':OUT/'independent/operator-tests005.xml',
        'Původní H/TV/reference a pomocná energie':OUT/'preservation/final-pinned-regressions001.xml',
        'Typed API, protokol a PDF':OUT/'final-api-reporting001.xml',
    }
    checked=[]
    for label,path in suites.items():
        tree=ET.parse(path).getroot();nodes=list(tree) if tree.tag=='testsuites' else [tree]
        count=sum(int(s.get('tests',0)) for s in nodes)
        failed=sum(int(s.get('failures',0))+int(s.get('errors',0)) for s in nodes)
        assert count>0 and failed==0,path
        checked.append(dict(label=label,tests=count,failed=failed,path=str(path.relative_to(ROOT)),sha256=SHA(path)))
    source_paths=list(sorted((ROOT/'backend').rglob('*.py')))+list(sorted((ROOT/'tests').glob('test_penb_thermal_store*.py')))
    source_paths += [ROOT/'integrations/mcp_server.py',ROOT/'integrations/skills/rebuild-local/SKILL.md',
        ROOT/'integrations/skills/rebuild-local/references/manuals/penb.md',Path(__file__).resolve()]
    manifest={str(p.relative_to(ROOT)):SHA(p) for p in source_paths}
    snapshot=OUT/'candidate-source001';assert not snapshot.exists()
    for p in source_paths:
        dest=snapshot/p.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
    limits=[
        'Metoda B: homogenní zásobník TV, jeden přímý elektrický ohřívač, částečný teplotní výstup, bez cirkulace a otopného okruhu.',
        'Hlavní větev: samostatný souhrnný plynový doohřev s trvalým rozvodem, bez vlastního vratného tepla původní TV soustavy; jiné zdroje vyžadují vlastní vazbu.',
        'Přebytek FVE po ostatních odběrech a případné baterii; v této kompozici se neuplatňuje exportní benefit.',
        'Znaménkový tok do místnosti musí být vyjádřitelný stávajícím smíšeným portem; nepřípustný záporný čistý zisk se odmítá bez ořezání.',
        'Homogenní metoda nenahrazuje stratifikační metodu A a roční cyklická teplota je výslovná okrajová volba.',
    ]
    gate=dict(schema='current-thermal-store-selected-method-handoff/v1',created_at_utc=datetime.now(timezone.utc).isoformat(),
        status='closed_for_selected_current_MethodB_and_declared_main_composition',
        supplied_standard='ČSN EN15316-5:2026 / EN15316-5:2025, katalog522970',
        previous_missing_standard_resolved=True,scope_limits=limits,
        source_unit_issue='Eq65: explicit W/K→kW/K conversion /1000; dimensional normalization recorded, not a claimed official corrigendum.',
        actual_house_equipment_facts=dict(path='artifacts/penb-thermal-store-2026-10-28/user-preheater-facts004.json',
            sha256=SHA(OUT/'user-preheater-facts004.json')),
        actual_house_input_still_needed='Exact Dražice tank model or declared standing loss; room21/3.NP and modulating0–2kW control are user-confirmed.',
        actual_house_simulated_in_this_step=False,whole_PENB_accepted=False,can_issue=False,
        vendor_whole_building_E2E_deferred_by_user=True,release_install_deployment_deferred_by_user=True,
        raw_failed_attempts_preserved=True,
        invalid_mutation_disposition='A newly invented, unused reference_purpose key was outside the component contract; raw FAIL remains unchanged, and required reference roles were separately tested.',
        regression_suites=checked,source_manifest=manifest,
        evidence={k:dict(path=str(p.relative_to(ROOT)),sha256=SHA(p)) for k,p in evidence.items()})
    target.write_text(json.dumps(gate,ensure_ascii=False,indent=2)+'\n')
    WEB.mkdir(parents=True,exist_ok=True);(WEB/'evidence').mkdir(exist_ok=True)
    for name,p in evidence.items():shutil.copy2(p,WEB/'evidence'/f'{name}.json')
    for row in checked:shutil.copy2(ROOT/row['path'],WEB/'evidence'/Path(row['path']).name)
    shutil.copy2(target,WEB/'summary.json')
    shutil.copy2(OUT/'reporting/thermal-preheater-disclosure001.pdf',WEB/'reporting-excerpt.pdf')
    rows=''.join('<tr><td>'+html.escape(v['label'])+'</td><td>'+str(v['tests'])+' / 0</td><td><a href="evidence/'+Path(v['path']).name+'">JUnit</a></td></tr>' for v in checked)
    links=''.join('<li><a href="evidence/'+name+'.json">'+html.escape(name)+'</a></li>' for name in evidence)
    limits_html=''.join('<li>'+html.escape(s)+'</li>' for s in limits)
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB – zásobník TV podle aktuální normy</title><style>
body{font:16px/1.6 system-ui,sans-serif;background:#f5f7f4;color:#18343a;margin:0}main{max-width:1000px;margin:40px auto;padding:0 24px 60px}h1{font-size:34px;line-height:1.2}h2{font-size:24px;margin-top:32px}table{border-collapse:collapse;width:100%;background:white}td,th{padding:12px;text-align:left;border-bottom:1px solid #d6dfda}th{background:#e5eeea}a{color:#086ba1}.ok{color:#156445}.small{color:#4c6368;font-size:14px}code{overflow-wrap:anywhere}li{margin:7px 0}</style><main>
<p class="small">RE:BUILD · 28. 10. 2026 · ověření vymezené metody</p>
<h1>Zásobník TV: aktuální normová metoda a návaznost na hlavní výpočet</h1>
<p class="ok"><strong>Dodaná ČSN EN 15316-5:2026 je zapracovaná pro vybranou homogenní metodu B.</strong> Dřívější překážka chybějícího aktuálního textu je odstraněna; celý PENB budovy tímto komponentním ověřením potvrzen není.</p>
<p>Odběr vody → přebytek FVE a patrona → teplota zásobníku → znaménková výměna s místností → zbývající plynový ohřev → hodinová, měsíční a roční kniha → podmíněný protokol, PDF, API a návod pluginu.</p>
<h2>Co bylo skutečně ověřeno</h2><table><tr><th>Kontrola</th><th>Výsledek</th><th>Rozsah</th></tr>
<tr><td>Nezávislý normový operátor</td><td>210 568 kontrol, 0 neshod</td><td>Fraction/Decimal cíle před výstupy produkce, včetně přesné hranice odběru celého objemu.</td></tr>
<tr><td>Hlavní energetická kniha</td><td>894 308 kontrol, 0 neshod</td><td>Dva roční případy bez baterie a s baterií; stejné předem zmrazené cíle i po opravě podílů zón.</td></tr>
<tr><td>Souhrny a měsíce</td><td>302 kontrol, 0 neshod</td><td>Teplo, skutečný příkon, bilance zásoby a podmíněné vykazování.</td></tr>
<tr><td>Skutečná roční tepelná iterace</td><td>3 × 8760 hodin</td><td>Autorská budova a obě referenční role; skutečný případ se zásobníkem se ustálil ve 4 iteracích, rozdíl 3,82 × 10⁻⁸ kWh.</td></tr>
<tr><td>Zachování původního H/TV</td><td>1 370 488 čísel přesně shodných</td><td>Šest stejných ročních zadání před změnou a po ní; původní plynové a pomocné výpočty beze změny.</td></tr></table>
<h2>Opravené nálezy</h2><ul><li>Přesná hranice plného odběru zásobníku: binární zaokrouhlení již nepovolí nepřípustný krok.</li><li>Zbytková potřeba se neplete se skutečnou spotřebou vody; trvalé ztráty rozvodů a zásobníku se rozdělují podle původních odběrů místností.</li><li>Teplo odebrané vytápěné místnosti není výroba FVE; záporná výměna zůstává zachovaná.</li><li>Změněný aktuální výsledek nemůže převzít staré přijetí pouze ze souhrnného příznaku PASS.</li></ul>
<h2>Regresní sady</h2><p class="small">Sady se překrývají; počty nejsou důkazem úplné shody všech metod PENB.</p><table><tr><th>Sada</th><th>Testy / selhání</th><th>Doklad</th></tr>'''+rows+'''</table>
<h2>Rozsah a výslovné meze</h2><ul>'''+limits_html+'''</ul>
<p>Rovnice 65 má v tisku H ve W/K a energii v kWh; převod /1000 je ve zdrojovém přezkumu výslovně uveden. Netvrdíme, že jde o vydanou opravu normy.</p>
<p><strong>Neúspěšný pokus je zachován:</strong> jeden mutační test přidal nepoužívané pole reference_purpose a nesprávně očekával jeho odmítnutí touto komponentou. Nejde o produkční vstup; původní FAIL nebyl přepsán a skutečně povinné referenční role byly ověřeny odděleně.</p>
<h2>Váš zásobník</h2><p>Dražice, 160 l, patrona plynule 0–2 kW pouze z přebytků FVE, maximum 80 °C; 3. NP, místnost 21 – chodba, výklenek s popisem „el. kotel“. Pro skutečný přepočet zbývá přesný typ nebo pohotovostní tepelná ztráta zásobníku. Testovací Hsto = 1 W/K nebylo převzato jako údaj vašeho zařízení.</p>
<p>Společný výpočet celé budovy proti DEKSOFTu a finální sestavení/instalace zůstávají posledními kroky odloženými zadáním; Energie LT nebyla v tomto kroku použita.</p>
<h2>Výstupy a důkazy</h2><p><a href="summary.json">Souhrnný doklad a zdrojové hashe</a> · <a href="reporting-excerpt.pdf">Vykreslený regresní výřez PDF</a> (test textu produkčního protokolu, není PENB budovy).</p><ul>'''+links+'''</ul></main></html>'''
    (WEB/'index.html').write_text(page)
    print(json.dumps(dict(report=str(WEB/'index.html'),gate=str(target),sha256=SHA(target)),ensure_ascii=False))


if __name__=='__main__':run()
