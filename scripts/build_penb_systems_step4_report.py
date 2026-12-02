"""Publish reviewed component evidence, never a fabricated complete PENB."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,shutil,html,sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-systems-step4-2026-10-28'
WEB=ROOT/'web/verification/penb-storage-systems-2026-10-28'
SHA=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def run():
    evidence={
        'point3':ROOT/'artifacts/penb-systems-step3-2026-10-28/point3-gate001.json',
        'battery-math':OUT/'independent/battery-book-audit001.json',
        'battery-main':OUT/'independent/battery-main-decimal-audit002.json',
        'independent-handoff':OUT/'independent/battery-book-handoff001.json',
        'battery-policy':OUT/'source-review/battery-accounting-selected-policy-review002.json',
        'battery-peer':OUT/'source-review/battery-book-source-code-peer-review001.json',
        'native-battery':OUT/'independent/native-battery-comparison002.json',
        'export-main':OUT/'independent/integrated-export-audit001.json',
        'preservation':OUT/'preservation/attempt003/gas-six-case-preservation.json',
        'dependency-review':OUT/'preservation/manual-dependency-review003.json',
        'transport':OUT/'transport/run005/receipt.json',
        'thermal-standard':OUT/'source-review/current-thermal-storage-availability001.json',
    }
    parsed={k:json.loads(p.read_text()) for k,p in evidence.items()}
    for key in ['battery-math','battery-main','native-battery','export-main']:
        assert parsed[key]['status']=='PASS',key
    assert parsed['point3']['point4_unlocked']
    assert parsed['battery-peer']['status'].startswith('PASS_')
    assert parsed['preservation']['passed'] is True
    assert parsed['transport']['status']=='PASS'
    for rel,digest in parsed['transport']['source_manifest'].items():assert SHA(ROOT/rel)==digest,rel
    assert parsed['battery-main']['source_files_before']==parsed['battery-main']['source_files_after']
    for rel,digest in parsed['battery-main']['source_files_after'].items():
        assert SHA(ROOT/rel)==digest,rel
    from backend import penb_seasonal_gas_proof
    for name,digest in penb_seasonal_gas_proof.REVIEWED_DEPENDENCIES.items():
        assert SHA(ROOT/'backend'/name)==digest,name
    junit={
        'Root hlavní kniha a mutace, finální stav':OUT/'battery-main-final002.xml',
        'Dokument a skutečný PDF výřez':OUT/'battery-reporting001.xml',
        'Běžný vstup agenta':OUT/'battery-intake002.xml',
        'TČ + FVE + baterie, včetně poškozeného auditu TČ':OUT/'battery-HP-composition003.xml',
        'Nezávislé opravené metadata':OUT/'independent/battery-metadata-mutations002.xml',
        'FVE, export, protokol a zachování bodu3':OUT/'final-source-regressions001.xml',
        'Uzavřené H/TV/reference po přezkumu závislostí':OUT/'preservation/final-pinned-regressions003.xml',
    }
    checks=[]
    for label,path in junit.items():
        tree=ET.parse(path).getroot();suites=list(tree) if tree.tag=='testsuites' else [tree]
        tests=sum(int(s.get('tests',0)) for s in suites)
        failures=sum(int(s.get('failures',0))+int(s.get('errors',0)) for s in suites)
        assert tests and failures==0,(path,tests,failures)
        checks.append(dict(label=label,tests=tests,failures=failures,path=str(path.relative_to(ROOT))))
    sources=[
        'backend/penb_battery_book.py','backend/penb_battery_project.py','backend/penb_pv_storage.py',
        'backend/penb_pv_export.py','backend/penb_pv_export_project.py','backend/penb_systems.py',
        'backend/penb_assessment_models.py','backend/penb_verification_scope.py',
        'backend/penb_seasonal_gas_proof.py','backend/penb_document.py','backend/penb_assessment_pdf.py',
        'backend/penb_protocol_acceptance.py','backend/penb.py','backend/penb_assessment.py','backend/app.py',
        'integrations/mcp_server.py','integrations/skills/rebuild-local/SKILL.md',
        'integrations/skills/rebuild-local/references/manuals/penb.md',
        'tests/test_penb_battery_project.py','tests/test_penb_battery_project_independent.py',
        'scripts/verify_penb_step4_candidate_mcp.py',
    ]
    gate=dict(schema='selected-systems-point3-4-handoff/v1',created_at_utc=datetime.now(timezone.utc).isoformat(),
        point3='closed_for_selected_source_declared_HP_and_supplied_daylight_methods',
        point4='partial_thermal_preheater_current_standard_pending',
        closed_selected_methods=['actual_public_grid_export_without_storage',
            'PV_only_cyclic_battery_declared_annual_common_input_book_without_export_benefit'],
        battery_SOC_is_prescribed_CSN_equation=False,
        preheater_physical_component_verified=True,preheater_normative_main_method_verified=False,
        required_user_material=dict(standard='ČSN EN15316-5:2026',catalogue='522970',original='EN15316-5:2025',
            clauses=['6.4.4 MethodB','6.4.6'],reason='Full current text unavailable in authenticated sponsored access; old2019 withdrawn2026-04-01 is not accepted as current.'),
        whole_building_vendor_E2E_deferred_by_user=True,release_install_deployment_deferred_by_user=True,
        energy_LT_used_this_turn=False,can_issue=False,whole_PENB_accepted=False,
        source_files={name:SHA(ROOT/name) for name in sources},
        evidence={key:dict(path=str(path.relative_to(ROOT)),sha256=SHA(path)) for key,path in evidence.items()},
        root_regression_sets=checks,failed_attempts_preserved=True,
        fixed_findings=['Original main summary/keyset proof coverage',
            'Three previously accepted numeric metadata mutations now rejected',
            'Selected HP receives a separate prePV source book while original HVAC audits remain visible'])
    WEB.mkdir(parents=True,exist_ok=True);(WEB/'evidence').mkdir(exist_ok=True)
    for key,path in evidence.items():shutil.copy2(path,WEB/'evidence'/f'{key}.json')
    for item in checks:shutil.copy2(ROOT/item['path'],WEB/'evidence'/(Path(item['path']).name))
    native=OUT/'deksoft/native-run1008693.png'
    if native.exists():shutil.copy2(native,WEB/'native-deksoft.png')
    excerpt=OUT/'battery-reporting-render001/test_production_battery_disclo0/battery-disclosure-regression.pdf'
    shutil.copy2(excerpt,WEB/'battery-disclosure-regression.pdf')
    (OUT/'point4-gate001.json').write_text(json.dumps(gate,ensure_ascii=False,indent=2)+'\n')
    shutil.copy2(OUT/'point4-gate001.json',WEB/'summary.json')
    rows=''.join('<tr><td>'+html.escape(r['label'])+'</td><td>'+str(r['tests'])+' / 0</td><td><a href="evidence/'+Path(r['path']).name+'">JUnit</a></td></tr>' for r in checks)
    links=''.join('<li><a href="evidence/'+k+'.json">'+html.escape(k)+'</a> · <code>'+v['sha256'][:16]+'…</code></li>' for k,v in gate['evidence'].items())
    text='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB — uzavřené soustavy a bateriová kniha</title><style>
body{font:16px/1.55 system-ui,sans-serif;color:#152e36;background:#f4f6f2;margin:0}main{max-width:1080px;margin:38px auto;padding:0 24px 60px}h1{font-size:34px;line-height:1.2}h2{margin-top:32px}p{max-width:900px}.card{background:white;padding:24px;border-radius:12px;border:1px solid #d7dfda;margin:18px 0}.ok{color:#156547}.wait{color:#87551b}table{border-collapse:collapse;width:100%;background:white}td,th{padding:12px 14px;text-align:left;border-bottom:1px solid #d7dfda}th{background:#e7eeea}a{color:#086ca3}code{font-size:12px;overflow-wrap:anywhere}img{max-width:100%;border:1px solid #d7dfda}summary{cursor:pointer;font-weight:600}.small{font-size:14px;color:#496269}</style><main>
<p class="small">RE:BUILD · ověření vymezených metod · 28. 10. 2026</p><h1>TČ a denní světlo uzavřeny.<br>Baterie a přetoky zapojeny do energetické knihy.</h1>
<p>Výsledek tohoto kroku: zdrojové zadání → konfigurace → hodinové soustavy → roční a měsíční tabulky → protokol, API a MCP. Kompletní PENB konkrétní budovy a finální vydání nejsou tímto komponentním ověřením potvrzeny.</p>
<div class="card"><h2 class="ok">Co je dokončené</h2><ul><li>Bod 3: zdrojově doložený sezonní TČ pro H/TV a dodané hodinové činitele denního světla s vlastním provozním časem.</li><li>Skutečné přetoky do veřejné sítě: samostatný benefit, hrubá kniha zachována a čistý roční výsledek rozdělen podle přílohy E ISO52000.</li><li>Baterie pouze z FVE: cyklická zásoba, fyzické porty oddělené od alokovaných vstupů, skutečné ztráty zahrnuty jednou, podíl nehodnocené spotřeby vyloučen.</li><li>Samostatná přejímka výroby a baterie se skládá s vlastním zdrojovým přepočtem TČ; změněný audit TČ se neztratí v pomocném přepočtu.</li><li>Typed vstup přes běžný postup agenta, API a MCP, spolu s instrukcemi v kanonickém pluginu.</li></ul><p><strong>Vymezení baterie:</strong> rozdělení společných vstupů je výslovně deklarovaná inženýrská volba přes rozhraní subsystému ISO52000; nevydává se za předepsanou SOC rovnici ČSN. Tato větev nepřijímá nabíjení ze sítě, využitelné teplo ztrát, předehřev TV ani současný exportní benefit.</p></div>
<h2>Nezávislé ověření</h2><table><tr><th>Kontrola</th><th>Výsledek</th><th>Meze tvrzení</th></tr>
<tr><td>Bateriová vstupní kniha</td><td>1 420 261 kontrol, 0 neshod</td><td>Předem zmrazené Decimal cíle, 7 úplných ročních vstupů včetně správného odmítnutí nedefinovaného podílu.</td></tr>
<tr><td>Vazba baterie na hlavní knihu</td><td>315 934 kontrol, 0 neshod</td><td>Největší rozdíl 3,80 × 10⁻¹² kWh; předepsané tepelné odběry, nikoli nové ověření tepelné predikce.</td></tr>
<tr><td>DEKSOFT, běh 1008693</td><td>52 560 hodinových kontrol prošlo</td><td>Fyzické účetní porty ze stejných nativních operandů v předem doložené přesnosti; nejde o celý PENB ani normový tepelný zásobník.</td></tr>
<tr><td>Zachování uzavřeného plynu H/TV</td><td>6 × 8760 hodin; 1 370 488 čísel přesně</td><td>13 původních výpočetních definic nezměněno; změny rozcestníku přiznány a neaktivní větve samostatně prověřeny.</td></tr>
<tr><td>MCP → HTTP → typed API</td><td>__TRANSPORT_CHECKS__ kontrol, 0 selhání</td><td>Skutečné stdio volání kandidáta, 3 schémata, komponentní výpočty včetně8760 bateriových hodin; bez databáze a zásahů do projektů. Běžná odpověď pluginu je kompaktní, úplná data zůstávají na API.</td></tr></table>
<h2>Regresní sady</h2><p class="small">Sady se částečně překrývají; počty nesčítáme do tvrzení o úplném normovém pokrytí.</p><table><tr><th>Sada</th><th>Testy / selhání</th><th>Doklad</th></tr>'''+rows+'''</table>
<div class="card"><h2 class="wait">Co přesně chybí</h2><p><strong>Tepelný zásobník přebytkového ohřevu TV:</strong> potřebujeme plné aktuální znění <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=522970">ČSN EN 15316-5:2026, katalog 522970</a>, zejména §6.4.4 (metoda B) a §6.4.6, protože přihlášený sponzorovaný přístup toto vydání nenabízí a vydání 2019 už není aktuální.</p><p>Samostatná fyzikální bilance je připravená; normovou metodu zásobníku a její tepelnou zpětnou vazbu bez aktuálního znění neoznačujeme za ověřenou.</p><p><strong>Poslední kroky odložené zadáním:</strong> společný výpočet celé budovy proti DEKSOFTu a finální sestavení/instalace vydání; aktuální práce je ověření zdrojového kandidáta, nikoli certifikace instalované cache nebo vystavení PENB.</p></div>
<h2>Výstup a původ výsledků</h2><p><a href="summary.json">Souhrnný strojový doklad a hashe</a> · <a href="battery-disclosure-regression.pdf">Skutečně vykreslený regresní PDF výřez bateriového vysvětlení</a></p><p>PDF výřez je test produkčního textu, nikoli PENB budovy. Tři původně propustné mutace zobrazovaných metadat byly zachovány jako selhání a jejich oprava ověřena na stejných změnách.</p><ul>'''+links+'''</ul><details><summary>Doklad samostatného nativního běhu DEKSOFT</summary><p>Vlastní syntetická testovací kopie, bez údajů o skutečné budově.</p><img src="native-deksoft.png" alt="DEKSOFT kontrolní běh 1008693"></details><p class="small">Energie LT nebyla v tomto kroku použita; její nepodporované režimy nejsou podmínkou. Normové zdroje mají přednost před shodou s výrobcem.</p></main></html>'''
    (WEB/'index.html').write_text(text.replace('__TRANSPORT_CHECKS__',str(parsed['transport']['checks'])))
    print(json.dumps(dict(report=str(WEB/'index.html'),gate_sha256=SHA(OUT/'point4-gate001.json')),ensure_ascii=False))


if __name__=='__main__':run()
