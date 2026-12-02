"""Publish checked selected ventilation-method integration, no calculations."""
import hashlib,json,shutil,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'artifacts/penb-en16798-5-1-2026-10-27'
read=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def publish():
    engine=BASE/'engine002';full=engine/'artifacts/full002';result=read(full/'result.json');checks=read(full/'checks.json');done=read(full/'completion.json');replay=read(full/'replay.stdout.json')
    qa=read(BASE/'pdf-qa001/visual-qa-receipt.json');audit_path=BASE/'acceptance001/final-e2e-review.json';independent=read(audit_path)
    assert len(checks)==done['checks']==done['passed']==34 and all(c['passed'] for c in checks)
    assert replay['status']=='reproduced' and replay['cases']==5 and replay['hours_per_case']==8760
    assert qa['pdf_sha256']==sha(full/'report.pdf') and qa['visual_qa_passed'] and qa['remaining_defects']==[]
    assert qa['reviewed_pages']==list(range(1,qa['pages']+1)) and qa['specialist_K_blank']
    assert not done['production_database_used'] and done['document_expectation']=='working'
    assert not result['can_issue'] and not result['case_readiness']['can_generate_complete_unsigned_penb']
    manifest=read(engine/'source-manifest.json')['backend_sources_sha256']
    assert manifest=={str(p.relative_to(engine)):sha(p) for p in sorted((engine/'backend').glob('*.py'))}
    tests=set()
    for file in ['focused-tests001.xml','source-regressions001.xml']:
        tree=ET.parse(BASE/file)
        for t in tree.getroot().iter('testcase'):
            assert t.find('failure') is None and t.find('error') is None and t.find('skipped') is None
            tests.add(t.get('classname')+'::'+t.get('name'))
    ventilation=result['cases']['actual']['thermal']['passive_heat_recovery_audit']['Z1']
    primary=BASE/'source001/primary-clause-review.json'
    assert primary.is_file()
    summary=dict(schema='supplied-EN16798-5-1-integration-release/v1',date='2026-10-27',
        standard='ČSN EN16798-5-1:2020 / EN16798-5-1:2017',catalogue='511613',
        source_sha256='838278df3f17473c5973a84e6e3d7ec2f06b1988099cfabd2305d83cb65c1ce0',
        primary_clause_receipt=dict(path=str(primary.relative_to(ROOT)),sha256=sha(primary)),
        selected_method_scope='Balanced passive sensible design-flow/off, source-declared dry no-frost domain, no extra treatments, EN13141 whole-unit or separately declared core efficiency.',
        source_to_working_PDF_verified=True,full_Czech_PENB_verified=False,can_issue=False,
        focused_tests=len(tests),HTTP_E2E=done,replay=replay,PDF_QA=qa,independent_audit=independent,
        native_ventilation=ventilation,actual_heating_need_kwh=result['cases']['actual']['thermal']['annual_heating_need_kwh'],
        immutable_engine_manifest_sha256=sha(engine/'source-manifest.json'),concurrent_main_workspace_edits_allowed=True,
        actual_selected_method_operators_unchanged_since_test=True,
        other_norms='User-reported prior ISO52010/storage work not reopened; concurrent ISO52000 work preserved.',
        new_vendor_runs=0,
        remaining=[
            'Ostatní regulace, bypass, námraza, kondenzace, aktivní výměníky a společná vícezónová VZT vyžadují vlastní metodu a její samostatné ověření.',
            'Úplné české referenční mapování soustav zůstává samostatný úkol; roční parametr0/30% nelze automaticky vydávat za jmenovitou účinnost výměníku.',
            'U skutečné budovy je nutné doložit zkušební normu, účinnost při použitém průtoku, příkony a provozní rozsah jednotky; zde použitá jednotka je výslovně smyšlená.'])
    out=ROOT/'web/verification/penb-en16798-5-1-2026-10-27';out.mkdir(parents=True,exist_ok=True)
    for name,source in {'working-document.pdf':full/'report.pdf','replay.zip':full/'replay.zip','checks.json':full/'checks.json',
        'pdf-qa.json':BASE/'pdf-qa001/visual-qa-receipt.json','independent-review.json':audit_path,
        'replay-receipt.json':full/'replay.stdout.json','source-manifest.json':engine/'source-manifest.json'}.items():shutil.copyfile(source,out/name)
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    todos=''.join('<li>'+s+'</li>' for s in summary['remaining'])
    html=f'''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD | VZT ČSN511613</title><style>
body{{margin:0;background:#f1f5ef;color:#193d34;font:16px/1.65 system-ui,sans-serif}}main{{max-width:1000px;margin:auto;padding:38px 22px}}h1{{font-size:34px;line-height:1.2}}h2{{font-size:23px;margin-top:30px}}.card{{background:#fff;border:1px solid #cedbd2;border-radius:12px;padding:22px;margin:20px 0}}.note{{border-left:5px solid #b77b2f}}a{{color:#236951}}.links{{display:flex;gap:16px;flex-wrap:wrap}}li{{margin-bottom:8px}}small{{color:#5b7067}}code{{font-size:12px;overflow-wrap:anywhere}}</style></head><body><main>
<small>RE:BUILD · 27.10.2026 · dodaná norma511613</small><h1>Větrání a rekuperace podle dodané ČSN</h1>
<div class="card"><b>{len(tests)} cílených testů a34/34 kontrol technického průchodu prošlo.</b><p>Nový výběr zkušební hranice prošel od zdrojových vstupů přes hodinový výpočet a soustavy až po{qa['pages']}stránkový pracovní dokument; replay znovu spočítal všech pět variant po8760hodinách.</p><div class="links"><a href="working-document.pdf">Pracovní dokument</a><a href="summary.json">Výsledky a rozsah</a><a href="independent-review.json">Nezávislá kontrola</a><a href="replay.zip">Reprodukční balíček</a></div></div>
<h2>Konkrétní zapracování</h2><ul><li>Účinnost celého zařízení zkoušeného podleEN13141-7/-8 je oddělená od účinnosti samotného výměníku podleEN308 nebo samostatného doloženého podkladu.</li><li>Podle vztahu30a má jednotkaEN13141 nulové dodatečné zvýšení teploty ventilátorem na přívodu i odvodu; neplatné dvojí přičtení se odmítá, elektřina zůstává v bilanci jednou.</li><li>Aktuální přívodní teplota se počítá z odvodu téže hodiny pro každou novou variantu; fyzický průtok a samostatná infiltrace se nezaměňují za účinností snížený průtok.</li><li>Článek7 se vykazuje v JSON i PDF: SFP, ventilátory, použitá kapacita vzduchu a podklady ostatních nulových/adiabatických úprav; žádná chybějící měření nejsou automaticky nahrazena nulou.</li><li>Předchozí větev z demonstrátoru je zachovaná; nový výběr požaduje zdroj voleb, zkušební normu a samostatný podklad omezeného rozsahu.</li></ul>
<h2>Kontrolní případ</h2><p>Smyšlená budova80m² má rovnotlakou jednotku při64,8m³/h a teplotní účinnosti0,70; každý ze dvou ventilátorů má SFP800W/(m³/s). Za rok spotřebovaly ventilátory <b>{ventilation['fan_electricity_kwh']:.3f}kWh</b>, součet zůstává shodný v tepelném i elektrickém vykázání; roční potřeba tepla je{summary['actual_heating_need_kwh']:.3f}kWh.</p>
<p>Časová bilance používá zvolenou objemovou kapacitu vzduchu{ventilation['air_capacity_wh_m3k']:.9f}Wh/(m³K) na obou stranách rozhraní; dokončené parametry ISO52016 nebyly automaticky přepsané jinak zaokrouhleným výchozím údajem jiného modulu.</p>
<h2>Rozsah a návaznosti</h2><p>Ověření proběhlo v neměnné kopii zdrojového kódu kvůli souběžné práci naISO52000; její změny i předchozí práce naISO52010 a zásobnících byly zachované.</p><div class="card note"><b>Výstup je neověřený pracovní návrh s prázdnou částíK.</b><ul>{todos}</ul></div>
<p><a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511613">Oficiální katalog ČAS</a> · <a href="checks.json">E2E kontroly</a> · <a href="pdf-qa.json">Vizuální kontrola</a> · <a href="replay-receipt.json">Replay</a> · <a href="source-manifest.json">Ověřená kopie zdrojů</a></p><p>Dodané normové fotografie ani celé znění nejsou v reportu nebo replay.</p><code>PDF SHA256{qa['pdf_sha256']}</code></main></body></html>'''
    (out/'index.html').write_text(html)
    return dict(report=str(out/'index.html'),tests=len(tests),E2E_checks=34,pages=qa['pages'],can_issue=False)

if __name__=='__main__':print(json.dumps(publish(),ensure_ascii=False))
