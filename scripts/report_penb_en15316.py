"""Publish EN15316 integration evidence, without rerunning calculations."""
import argparse,hashlib,json,shutil,sys,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
BASE=ROOT/'artifacts/penb-en15316-3-2026-10-27'
read=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def publish(qa_path):
    full=BASE/'full004';result=read(full/'result.json');checks=read(full/'checks.json');completion=read(full/'completion.json');replay=read(full/'replay.stdout.json');qa=read(qa_path)
    freeze=read(BASE/'source-manifest003.json')['backend_sources_sha256']
    assert freeze=={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'backend').glob('*.py'))}
    assert len(checks)==completion['checks']==completion['passed']==34 and all(c['passed'] for c in checks)
    assert completion['document_expectation']=='working' and not completion['production_database_used']
    assert replay['status']=='reproduced' and replay['cases']==5 and replay['hours_per_case']==8760
    assert qa['pdf_sha256']==sha(full/'report.pdf') and qa['visual_qa_passed'] and not qa['remaining_defects']
    assert qa['reviewed_pages']==list(range(1,qa['pages']+1)) and qa['specialist_K_blank']
    assert not result['can_issue'] and not result['case_readiness']['can_generate_complete_unsigned_penb']
    tests={}
    for filename in ['focused-tests001.xml','document-quality-tests002.xml']:
        for suite in ET.parse(BASE/filename).getroot().iter('testsuite'):
            assert int(suite.get('failures','0'))==int(suite.get('errors','0'))==0
        for t in ET.parse(BASE/filename).getroot().iter('testcase'):tests[t.get('classname')+'::'+t.get('name')]=True
    systems=result['cases']['actual']['systems'];heating=systems['heating_circuits'][0];dhw=systems['dhw_distribution']
    primary_path=BASE/'source001/primary-clause-review.json'
    assert primary_path.is_file()
    summary=dict(schema='supplied-EN15316-3-implementation-release/v1',date='2026-10-27',
        supplied_standard='ČSN EN 15316-3:2018 / EN 15316-3:2017',catalogue='505871',
        supplied_source_sha256='1088c2ae9ec7d8fa1ee04d77703d35ae111b1d9fd37000896034aceab440eb4d',
        supplied_source_full_text_read=False,selected_method_integration_complete=True,
        complete_all_EN15316_3_methods=False,complete_universal_PENB=False,can_issue=False,
        tests=len(tests),http_e2e=completion,replay=replay,PDF_QA=qa,
        heating=heating,dhw=dhw,
        source_manifest_sha256=sha(BASE/'source-manifest003.json'),new_vendor_runs=0,
        additional_primary_clause_receipt=dict(path=str(primary_path.relative_to(ROOT)),sha256=sha(primary_path),
            note='Additional selected A/B/C and Czech-note reading; does not change the frozen runtime acceptance scope or claim full-standard reading.'),
        remaining=[
            'Tištěný vztah34 má nejasné znaménko; do vyjasnění se používají doložené fyzikální podíly tepla, nikoli neověřená automatická normová volba.',
            'Podrobná referenční soustava vyžaduje samostatné mapování fyzických délek a pomocných příkonů podle českých pravidel; současná pracovní reference není pro tuto kombinaci přijata.',
            'Automatický výběr tabulkových hodnot přílohyB, další typy čerpadel, chlazení a neznámé provozní režimy zůstávají mimo ověřenou explicitní větev a vyžadují samostatnou implementaci a testy.',
            'Ostatní dosud nedodané normy zůstávají evidované pro pozdější doplnění; tento běh je nepovažuje za ověřené.'])
    out=ROOT/'web/verification/penb-en15316-3-2026-10-27';out.mkdir(parents=True,exist_ok=True)
    for name,path in {'working-document.pdf':full/'report.pdf','replay.zip':full/'replay.zip','checks.json':full/'checks.json',
        'pdf-qa.json':qa_path,'replay-receipt.json':full/'replay.stdout.json',
        'source-manifest.json':BASE/'source-manifest003.json',
        'independent-review.json':BASE/'acceptance001/final-e2e-review002.json'}.items():shutil.copyfile(path,out/name)
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    hq=heating['quality_control'];dq=dhw['quality_control'];hf=heating['annual_flows_kwh'];df=dhw['annual_flows_kwh']
    rows=''.join('<tr><td>'+label+'</td><td>'+f'{h:.5f}'+'</td><td>'+f'{d:.5f}'+'</td></tr>' for label,h,d in [
        ('Ztráty potrubí [kWh/rok]',hf['pipe_loss_kwh'],df['pipe_loss_kwh']),
        ('Elektřina čerpadla [kWh/rok]',hq['pump_electricity_kwh'],dq['pump_electricity_kwh']),
        ('Hydraulická energie [kWh/rok]',hq['hydraulic_energy_kwh'],dq['hydraulic_energy_kwh']),
        ('Činitel energetické náročnosti čerpadla',hq['pump_energy_effort_factor'],dq['pump_energy_effort_factor'])])
    todos=''.join('<li>'+x+'</li>' for x in summary['remaining'])
    page=f'''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD | ČSN EN15316-3</title><style>
body{{margin:0;background:#f1f5ef;color:#193d34;font:16px/1.65 system-ui,sans-serif}}main{{max-width:1050px;margin:auto;padding:38px 22px}}h1{{font-size:34px;line-height:1.2}}h2{{font-size:23px;margin-top:30px}}.card{{background:#fff;border:1px solid #cedbd2;border-radius:12px;padding:22px;margin:20px 0}}.note{{border-left:5px solid #b77b2f}}a{{color:#236951}}.links{{display:flex;gap:16px;flex-wrap:wrap}}table{{border-collapse:collapse;width:100%}}td,th{{padding:12px;border-bottom:1px solid #d8e3d8;text-align:right;vertical-align:top}}td:first-child,th:first-child{{text-align:left}}small{{color:#5b7067}}.scroll{{overflow:auto}}code{{font-size:12px;overflow-wrap:anywhere}}li{{margin-bottom:8px}}</style></head><body><main>
<small>RE:BUILD · 27.10.2026 · dodaná ČSN EN15316-3:2018, katalog505871</small><h1>Rozvody vytápění a teplé vody</h1>
<div class="card"><b>{len(tests)} testů a 34/34 kontrol technického průchodu prošlo.</b><p>Samostatný syntetický případ přenesl konkrétní rozvody přes příjem zdrojů, hodinový výpočet a soustavy až do pracovního dokumentu; replay skutečně přepočítal pět variant po8760hodinách.</p>
<div class="links"><a href="working-document.pdf">Pracovní dokument</a><a href="summary.json">Výsledky a rozsah</a><a href="independent-review.json">Nezávislá přejímka</a><a href="replay.zip">Reprodukční balíček</a></div></div>
<h2>Co je zapracované</h2><ul><li>Potvrzené explicitní rovnice ztrát potrubí, provozu a odstávek cirkulace, slepých větví a skutečných příkonů čerpadel.</li>
<li>Opravená oblast EEI odhadu: <b>1 W &lt; hydraulický výkon &lt; 2500 W</b>; obě hranice se odmítají a příkonová křivka zůstává samostatná metoda.</li>
<li>Článek7 se vykazuje v JSON i PDF: délky, ztráty, elektřina, hydraulická energie, časově vážené zatížení a doložené vyvážení; nestanovené údaje se nevydávají za nulu.</li>
<li>Podrobný rozvod nahrazuje souhrnné ztráty a pomocný příkon; teplo do vody se započte jednou a doprovodný ohřev nevstupuje do účinnosti čerpadla.</li>
<li>Předmluva vyžaduje přednost aktuálních českých právních a normových voleb před informativními tabulkamiB; explicitní větev jejich hodnoty automaticky nehádá.</li></ul>
<h2>Skutečný kontrolní výpočet</h2><p>Smyšlená zóna80m²; nezměněná geometrie, klima a zemina; nové samostatné čerpadlo vytápění20W a cirkulaceTV10W, potrubí mimo vytápěnou zónu při10°C. Nejde o model skutečné budovy ani nový test DEKSOFTu/Energie.</p>
<div class="scroll"><table><thead><tr><th>Ukazatel</th><th>Vytápění</th><th>Teplá voda</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>Střední částečné zatížení H: {hq['mean_partial_load_fraction']:.8f}; výstupní PDF má{qa['pages']}stran a všechny byly vizuálně prohlédnuté. Zdrojový přepis a číselné hodnoty ověřuje samostatná přejímka.</p>
<h2>Co zůstává oddělené</h2><div class="card note"><b>Pracovní dokument této podrobné soustavy nelze vydat jako ověřený PENB.</b><p>Kontroly schválně zachovávají existující metodické blokace a prázdnou podpisovou částK; nové čtení normy ani úspěšný replay je neobcházejí.</p><ul>{todos}</ul></div>
<p>Zkontrolováno proti <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=505871">oficiálnímu katalogu ČAS</a>; jednotky výrazu referenčního příkonu podle citovaného <a href="https://eur-lex.europa.eu/legal-content/EN/ALL/?uri=CELEX%3A32012R0622">nařízení622/2012, přílohaII</a>. Dodané fotografie ani plná znění norem se nezveřejňují a nejsou v replay.</p>
<details><summary>Důkazy</summary><p><a href="checks.json">34E2Ekontrol</a> · <a href="pdf-qa.json">Kontrola PDF</a> · <a href="replay-receipt.json">Replay</a> · <a href="source-manifest.json">Pevné zdroje</a></p><code>PDF SHA256 {qa['pdf_sha256']}</code></details></main></body></html>'''
    (out/'index.html').write_text(page)
    return dict(report=str(out/'index.html'),tests=len(tests),checks=34,pages=qa['pages'],working=True,can_issue=False)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--pdf-qa',type=Path,required=True);a=p.parse_args();print(json.dumps(publish(a.pdf_qa.resolve()),ensure_ascii=False))
