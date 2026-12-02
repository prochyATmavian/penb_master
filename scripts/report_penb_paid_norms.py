"""Publish bounded paid-access/PENB evidence; no solver or protected norm reads."""
import argparse
import hashlib
import html
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASE = ROOT / 'artifacts/penb-paid-norms-2026-10-26'


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish(qa_path, output):
    full = BASE / 'full001'
    current = read(full / 'result.json')
    completion = read(full / 'completion.json')
    checks = read(full / 'checks.json')
    replay = read(full / 'replay.stdout.json')
    comparison = read(full / 'physical-comparison-vs-full004.json')
    tests = read(BASE / 'focused-tests-summary.json')
    qa = read(qa_path)
    guard = read(full / 'source-guard.json')
    manifest = Path(guard['manifest_path'])
    freeze = read(manifest)['backend_sources_sha256']
    assert digest(manifest) == guard['manifest_sha256']
    assert freeze == {str(p.relative_to(ROOT)):digest(p) for p in sorted((ROOT/'backend').glob('*.py'))}
    assert completion['checks'] == completion['passed'] == len(checks) == 34
    assert all(row['passed'] for row in checks) and not completion['production_database_used']
    assert not tests['failures'] and comparison['all_physical_hourly_and_systems_unchanged']
    assert replay['status'] == 'reproduced' and replay['hours_per_case'] == 8760
    assert qa['pdf_sha256'] == digest(full/'report.pdf') and qa['pages'] == 32
    assert qa['reviewed_pages'] == list(range(1,33)) and not qa['remaining_defects']
    assert qa['visual_qa_passed'] and qa['specialist_K_blank']
    assert not qa['claims_calculation_method_acceptance']
    assert current['case_readiness']['can_generate_complete_unsigned_penb']
    assert not current['can_issue'] and all(v == '' for v in current['signature_block'].values())
    # Vendor values are retained historical observations, never new runs.
    native_path = ROOT/'web/verification/penb-ground-final-2026-10-26/summary.json'
    native = read(native_path)
    for role, case in [('actual','actual'),('classification','reference'),('requirement','reference_requirement')]:
        assert native['results']['REBUILD'][role]['QH_kwh'] == current['cases'][case]['thermal']['annual_heating_need_kwh']
    from backend.penb_standards_review import paid_document_observation
    paid = paid_document_observation('507363')
    summary = dict(schema='paid-access-bounded-PENB-release/v1',
        source_manifest_sha256=digest(manifest),
        scope='Authored single-zone BGFINAL heated-basement test; declared ISO52016 ground alternative.',
        synthetic=True,real_building=False,source_clause_read=False,
        paid_access=paid,unit_checks=tests['unique_test_cases'],HTTP_E2E=completion,
        physical_comparison=comparison,replay=replay,PDF_QA=qa,
        active_minimum_policy='Mandatory steady design scalar retained; active case discloses an unverified hourly interpretation without an extra5C clamp.',
        actual_new_numerical_core_change=False,
        preserved_vendor_values=native['results'],new_vendor_calculations=0,
        preserved_vendor_source=dict(path=str(native_path.relative_to(ROOT)),sha256=digest(native_path)),
        original_six_case_discrepancies_retained=315,
        full_applicable_normative_conformance_established=False,can_issue=False)
    output.mkdir(parents=True,exist_ok=True)
    for name, source in {
        'PENB-test.pdf':full/'report.pdf','replay.zip':full/'replay.zip',
        'http-e2e.json':full/'completion.json','checks.json':full/'checks.json',
        'replay-receipt.json':full/'replay.stdout.json','pdf-qa.json':qa_path,
        'physical-comparison.json':full/'physical-comparison-vs-full004.json',
        'source-manifest.json':manifest,
    }.items():
        shutil.copyfile(source,output/name)
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    rows=[]
    for role,label in [('actual','Hodnocená budova'),('classification','Reference klasifikace'),('requirement','Reference požadavku')]:
        values=[native['results'][tool][role]['QH_kwh'] for tool in ['REBUILD','Energie_H','DEKSOFT_1008156']]
        rows.append('<tr><td>'+label+'</td>'+''.join('<td>'+f'{v:,.2f}'.replace(',',' ')+'</td>' for v in values)+'</tr>')
    page=f"""<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RE:BUILD · Reader a ověření PENB</title><style>
body{{margin:0;background:#f3f5ef;color:#183d35;font:16px/1.65 system-ui,sans-serif}}main{{max-width:1020px;margin:auto;padding:36px 22px}}h1{{font-size:34px;line-height:1.2}}h2{{font-size:23px;margin-top:30px}}.card{{background:#fff;border:1px solid #cedbd2;border-radius:12px;padding:22px;margin:20px 0}}.pending{{border-left:5px solid #b87b27}}a{{color:#1c6d56}}.links{{display:flex;gap:16px;flex-wrap:wrap}}table{{border-collapse:collapse;width:100%}}td,th{{padding:12px;text-align:right;border-bottom:1px solid #dce5dc}}td:first-child,th:first-child{{text-align:left}}.scroll{{overflow-x:auto}}small{{color:#5a7067}}code{{overflow-wrap:anywhere;font-size:12px}}li{{margin-bottom:8px}}
</style></head><body><main><small>RE:BUILD · 26. 10. 2026 · izolovaný běh full001</small>
<h1>Reader funguje; nový průchod vytvořil testovací PENB</h1>
<div class="card"><b>{tests['unique_test_cases']} cílených testů a 34/34 kontrol celého průchodu prošlo.</b>
<p>Podklady prošly skutečným HTTP příjmem, výpočtem budovy i obou referencí, soustavami a exportem 32stránkového PDF; reprodukční balíček znovu spočítal pět variant po 8760 hodinách.</p>
<div class="links"><a href="PENB-test.pdf">Otevřít testovací PENB</a><a href="replay.zip">Reprodukční balíček</a><a href="summary.json">Důkazy JSON</a><a href="pdf-qa.json">Kontrola PDF</a></div>
<p><small>Jde o smyšlený kontrolní suterén 80 m² s jednou zónou, plynovým vytápěním/TV a osvětlením bez denního světla; dokument neposuzuje skutečný dům ani hasičskou zbrojnici a podpis K je prázdný.</small></p></div>
<h2>Co bylo opraveno</h2><ul>
<li>Hodinová alternativa zeminy nyní výslovně uvádí volbu A.10 = NE a vlastní rozdělení fyzických podlahových a stěnových větví; nepředstírá doslovné rozdělení celého vztahu F.2.</li>
<li>Zákonné návrhové minimum podlahy zůstalo ve skalárním Uem,R; u aktivního případu se zveřejní použitý výklad hodinového modelu a nevymýšlí se povinná náhrada teplotou 5 °C.</li>
<li>Kontrola chybějící podlahy nyní vrací konkrétní blokaci vstupu místo pádu výpočtu reference; chybějící zdroje, neznámá aktivace a změněné fyzikální jádro výpočet dál nepřejmou.</li>
<li>FileOpen a Reader jsou zprovozněné a uživatel potvrdil čitelnost otevřené normy; dostupnost, přečtení článků a ověření metody se evidují odděleně.</li></ul>
<p>Úpravu výkladu opírá kontrola <a href="https://e-sbirka.gov.cz/sb/2020/264">vyhlášky 264/2020 Sb., přílohy 1 odst. 4–6</a>; určený skalární návrhový limit sám neurčuje jednoznačný dodatečný hodinový algoritmus, proto tento výklad zůstává viditelný pro odborné převzetí.</p>
<h2>Výsledky se neměnily přizpůsobováním programům</h2>
<p>Všech pět nových hodinových CSV i soustavových bilancí je totožných s posledním zachovaným během full004; <a href="physical-comparison.json">kontrola porovnává přímo celé uložené řady</a>.</p>
<div class="scroll"><table><thead><tr><th>Potřeba vytápění [kWh/rok]</th><th>RE:BUILD nově</th><th>Energie LT uložená</th><th>DEKSOFT uložený</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p><small>V tomto běhu nebyly spuštěny nové vendor výpočty; Energie má jeden fyzický referenční výpočet zobrazený pro oba účely a shoda těchto programů není prokázaná.</small></p>
<div class="card pending"><h2>Co ještě brání dokončení zdrojové kontroly</h2>
<p>Placená ČSN EN ISO 13789 je místně čitelná, ale běžný obraz ani povolené čtení přes asistivní funkce nepředávají agentovi články 7.4 a 9.2; řešením jsou stručné vlastní poznámky uživatele nebo přístupná verze od vydavatele.</p>
<p>Původních 315 rozdílů proti tištěným tabulkám šesti zkoušek zůstalo doložených a jejich cíle se nezměnily; tento běh je neoznačuje za vyřešené ani za nově prokázanou úplnou normovou shodu.</p>
<p>ENEX zůstává podle zadání odloženým integračním TODO.</p></div>
<details><summary>Ověření a opakování</summary><p><a href="http-e2e.json">Výsledek HTTP E2E</a> · <a href="checks.json">Jednotlivé kontroly</a> · <a href="replay-receipt.json">Skutečný replay</a> · <a href="source-manifest.json">Pevná verze zdrojů</a></p>
<p>PDF SHA256: <code>{qa['pdf_sha256']}</code><br>Source manifest: <code>{digest(manifest)}</code></p>
<p>Chráněné normy, jejich obsah, přihlašovací údaje a dočasné download URL nejsou součástí reportu ani reprodukčního balíčku.</p></details></main></body></html>"""
    (output/'index.html').write_text(page)
    return dict(report=str(output/'index.html'),checks=34,tests=tests['unique_test_cases'],
        PDF_sha256=qa['pdf_sha256'],paid_clauses_read=False,can_issue=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf-qa',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'web/verification/penb-paid-norms-2026-10-26')
    args=parser.parse_args()
    print(json.dumps(publish(args.pdf_qa.resolve(),args.output.resolve()),ensure_ascii=False))
