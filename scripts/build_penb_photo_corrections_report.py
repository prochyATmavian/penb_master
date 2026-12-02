"""Publish a small local verification view, never full standards or their photos."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,html,json,shutil
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'artifacts/penb-photo-corrections-2026-10-29'
WEB=ROOT/'web/verification/penb-photo-corrections-2026-10-29'

def read(path):return json.loads(Path(path).read_text())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def run():
    repair=read(ART/'source001/final-receipt001.json')
    assert repair['status']=='passed' and repair['final_visual_qa_passed']
    assert not repair['user_originals_modified']
    for r in repair['outputs']:assert sha(r['path'])==r['sha256']
    native=read(ART/'vendor001/receipt001.json')
    deployment=read(ART/'live-deployment001.json')
    installed=read(ART/'installed-plugin001.json')
    assert native['passed'] and deployment['passed'] and installed['passed']
    integration_files=list(ART.glob('integration-repeat-*/receipt001.json'))
    integration_path=max(integration_files,key=lambda p:p.stat().st_mtime_ns)
    integration=read(integration_path)
    assert integration['passed'] and integration['corrected_pages_transport']
    assert integration['actual_M2_calls']==0
    cases={}
    junit=[]
    for name in ('combined-tests001.xml','final-tests002.xml'):
        path=ART/name
        for case in ET.parse(path).getroot().iter('testcase'):
            assert case.find('failure') is None and case.find('error') is None
            assert case.find('skipped') is None
            cases[(case.get('classname'),case.get('name'))]=True
        junit.append(dict(path=str(path.relative_to(ROOT)),sha256=sha(path)))
    assert len(cases)==178
    sources=[]
    for r in read(ART/'source001/repair-manifest001.json')['outputs']:
        assert sha(r['source_path'])==r['source_sha256']
        for photo in r['replacements']:
            assert sha(photo['original_photo_path'])==photo['original_photo_sha256']
        sources.append(dict(catalogue=r['catalogue'],working_pdf_sha256=r['output_sha256'],
            original_pdf_sha256=r['source_sha256'],original_unchanged=True,
            corrected_printed_pages=[p['printed_page'] for p in r['replacements']],
            original_pdf_pages_retained=r['page_count_after']-len(r['replacements'])))
    snapshot=ART/'runtime-snapshot001';snapshot.mkdir(exist_ok=True)
    paths=['backend/penb_local_generation15316.py','backend/penb_cooling_storage_state.py',
        'backend/penb_cooling_storage16798.py','backend/penb_extended_methods.py',
        'backend/penb_six_standards_sources.py','backend/penb_compliance.py',
        'integrations/mcp_server.py','integrations/skills/rebuild-local/references/penb-six-standards.md',
        'scripts/validate_penb_corrected_heater_vendor.py','scripts/validate_penb_six_standards_mcp.py',
        'tests/test_penb_local_generation_derived15316.py','tests/test_penb_cooling_storage_state.py',
        'tests/test_penb_cooling_storage_state_api.py','tests/test_penb_corrected_pages_contract.py',
        'tests/test_penb_corrected_heater_vendor_identity.py']
    files={}
    for relative in paths:
        src=ROOT/relative;dst=snapshot/relative;dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,dst);assert sha(src)==sha(dst)
        files[relative]=sha(dst)
    save(snapshot/'manifest.json',dict(files=files,normative_PDFs_or_photos_included=False))
    issues=[
        dict(id='heater-modulation',scope='EN15316-4-8 Eq61/69',
            problem='Doslovné symboly rovnic61/69 mohou porušit samostatně rekonstruovanou fyzickou bilanci.',
            resolution='Ponechat výslovné varianty a zákaz automatického převzetí neuzavřené bilance, dokud nebude doložena oprava nebo normový výklad.'),
        dict(id='PCM',scope='EN16798-15 Eq10/15/18/21/22',
            problem='Tištěné vztahy PCM mají rozporné směry toku a některé teplotní členy.',
            resolution='Používat jen označené fyzikální interpretace a oddělit je od normového přijetí PCM do roční soustavy.'),
        dict(id='coupled-system-coverage',scope='Širší automatická kompozice',
            problem='Nové komponenty zatím nepokrývají automatické řízení a predikci výkonu zásobníku ani nenulové využití pomocného tepla v celém modulačním generátoru.',
            resolution='Rozšířit jednotlivé vazby samostatně s úplnou tepelnou a elektrickou bilancí a odpovídajícím zdrojovým zadáním.'),
        dict(id='native-oracle-scope',scope='Komerční ověření',
            problem='Pozorovaný formulář DEKSOFTu přijímá souhrnnou sezonní účinnost, takže provedený běh neověřuje nezávisle detailní odvození ztrát ani dynamickou akumulaci chladu.',
            resolution='Pro tyto další metody získat odpovídající nezávislý komponentový protokol se stejnými operandy a ponechat nynější srovnání pouze v jeho skutečném rozsahu.')]
    summary=dict(schema='rebuild.corrected-source-coverage-summary/v1',timestamp_utc=datetime.now(timezone.utc).isoformat(),
        known_photo_gaps_before=3,known_photo_gaps_after=0,source_repairs=sources,
        verified_retained_other_PDF_pages=85,distinct_automated_tests_passed=len(cases),junit=junit,
        added_typed_operations=9,total_typed_operations=24,stdio_calculation_calls=len(integration['component_operations'])-1,
        stdio_receipt=str(integration_path.relative_to(ROOT)),native_downstream_test=native,
        installed_plugin=installed,main_API_loaded=True,
        main_API_project_documents_unchanged=deployment['project_documents_unchanged'],
        new_annual_M2_runs_by_this_task=0,unresolved_method_scopes=issues,
        source_snapshot_manifest_sha256=sha(snapshot/'manifest.json'),
        all_six_standards_completely_implemented=False,whole_PENB_accepted=False,can_issue=False)
    save(ART/'summary001.json',summary)
    WEB.mkdir(parents=True,exist_ok=True)
    # The public/local web folder contains authored summaries and a synthetic
    # vendor UI screenshot only; user normative pages/PDFs remain private.
    save(WEB/'summary.json',summary)
    shutil.copy2(ART/'vendor001/deksoft-input-1009194.png',WEB/'deksoft-input.png')
    rows=''.join(f'<tr><td>{html.escape(r["scope"])}</td><td>{html.escape(r["problem"])}</td><td>{html.escape(r["resolution"])}</td></tr>' for r in issues)
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Opravené normové stránky – ověření výpočtů</title><style>
body{font:17px/1.55 system-ui,sans-serif;color:#172b35;background:#f5f5f0;margin:0}main{max-width:1120px;margin:auto;padding:40px 28px}h1{font-size:32px;line-height:1.15}h2{font-size:23px;margin-top:34px}.lead{max-width:900px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}.card{background:white;border:1px solid #cbd5d1;border-radius:9px;padding:17px}.card strong{display:block;font-size:30px;color:#17604c}table{width:100%;border-collapse:collapse;background:#fff}td,th{padding:12px;border:1px solid #ccd5d5;text-align:left;vertical-align:top}th{background:#e8eeeb}code{font-size:.85em;overflow-wrap:anywhere}.note{border-left:4px solid #a87821;padding:12px 20px;background:#fff5df}img{display:block;width:100%;height:auto;border:1px solid #ccd5d5}a{color:#116958}@media(max-width:700px){main{padding:20px 12px}table{font-size:14px}td,th{padding:8px}}
</style><main><p>RE:BUILD · 29. 10. 2026</p><h1>Opravené stránky jsou zapracované</h1>
<p class="lead">Všechny tři dodané fotografie jsou čitelné, vložené do samostatných pracovních kopií a navázané na nové výpočty přes API a MCP; originální normy i fotografie zůstaly beze změny.</p>
<div class="grid"><div class="card"><strong>3 / 3</strong>známé mezery ve stránkách opraveny</div><div class="card"><strong>9</strong>nových typovaných funkcí</div><div class="card"><strong>178</strong>různých cílených testů prošlo</div><div class="card"><strong>8 760</strong>hodin nativní palivové bilance porovnáno</div></div>
<h2>Opravené podklady a nové funkce</h2><table><tr><th>Norma</th><th>Dodané stránky</th><th>Doplněné výpočty</th></tr>
<tr><td>ČSN EN 15316-4-8:2019</td><td>Tištěná 23 → PDF 34<br>Tištěná 31 → PDF 26</td><td>Palivový příkon, odvození ztrát, ON/OFF bilance, korekce minimálního výkonu a vymezený modulační provoz.</td></tr>
<tr><td>ČSN EN 16798-15:2022</td><td>Tištěná 15 → PDF 18</td><td>Výrobkové parametry, předepsané hodinové stavy vody/ledu a označené PCM interpretace, ztrátové porty a čerpadla.</td></tr></table>
<p>Počet stran PDF zůstal 56 a 32; všech ostatních 85 stran má zachovaný obsah, geometrii i původní obrazy a tři nové vložené obrazy byly zkontrolované pixel po pixelu i vizuálně po vykreslení.</p>
<h2>Co bylo skutečně ověřeno</h2><p>Vedle 178 různých testů prošlo 18 výpočtových volání přes zabalený stdio MCP a izolované API; nainstalovaný plugin 0.8.117 nabízí 243 nástrojů a kontrakt 24 vybraných operací.</p>
<p>Živá aplikace načetla opravený registr a skutečné HTTP výpočty topidla i vodního zásobníku; při obnovení nebyly aktivní úlohy a všech 23 uložených projektových dokumentů zůstalo hashově totožných.</p>
<h2>DEKSOFT: stejný tepelný port a přenos účinnosti</h2><p>Samostatná syntetická kopie <code>REBUILD_LOCALGEN_CORRECTIONS_20261029.dkp</code>, výpočet <strong>1009194</strong>, užitečný výkon 12 kW a ručně přenesená účinnost 80 %; u nás palivový příkon 15 kW a předem deklarovaná ztráta 20 %, bez dalších ztrát a využité pomocné energie.</p>
<table><tr><th>Veličina</th><th>DEKSOFT</th><th>RE:BUILD</th></tr><tr><td>Roční palivo na vytápění při stejných 8 760 tepelných portech</td><td>8 985,084507366577 kWh</td><td>8 985,084507366570 kWh</td></tr><tr><td>Největší hodinový rozdíl paliva</td><td colspan="2">1,006 × 10⁻¹³ kWh</td></tr></table>
<p class="note">Toto je ověření přenosu agregované účinnosti a navazujícího účtování paliva, nikoli nezávislé odvození účinnosti v DEKSOFTu ani nové porovnání tepelné bilance, referenční budovy nebo celého PENB; zděděná TV do tohoto srovnání nepatří.</p>
<details><summary>Uložené vstupy samostatné kopie DEKSOFTu</summary><img src="deksoft-input.png" alt="Nativní formulář DEKSOFTu se syntetickým zdrojem12kW a účinností80procent"></details>
<h2>Rozsah, který ještě není normově přijatý</h2><table><tr><th>Část</th><th>Konkrétní důvod</th><th>Jak pokračovat</th></tr>'''+rows+'''</table>
<p>Oprava čitelnosti uzavírá známé tři mezery ve zdrojích; úplná inventura každé stránky a univerzální implementace celých šesti norem z toho neplynou a ze stejného důvodu tento běh nepřijímá celý český PENB.</p>
<p>Fotografie stran 23, 31 a 15 již není potřeba dodávat znovu; další vývoj řeší výše uvedené metody a vazby, nikoliv nové focení těchto stránek.</p>
<p>Kontrola veřejných podkladů: <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=514567">katalog ČAS pro16798-15</a> nezobrazuje opravu; <a href="https://www.evs.ee/en/evs-en-15316-4-8-2017">katalog vydavatele EN15316-4-8</a> vymezuje vzduchové/sálavé zdroje a dostupné vydání, ale neřeší zde pozorované symboly; historické demonstrační prEN tabulky z roku2014 nejsou přijaty jako normové rozřešení těchto aktuálních vztahů.</p>
<p><a href="summary.json">Strojově čitelný souhrn a přesná identita dokladů</a></p></main></html>'''
    (WEB/'index.html').write_text(page)
    print(json.dumps(dict(report=str(WEB/'index.html'),tests=len(cases),added_operations=9,
        photo_gaps_closed=3,whole_PENB_accepted=False)))

if __name__=='__main__':run()
