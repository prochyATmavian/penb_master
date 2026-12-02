"""Publish saved two-norm implementation evidence; never runs a calculation."""
import argparse
import hashlib
import html
import json
import math
import shutil
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASE=ROOT/'artifacts/penb-two-norms-2026-10-26'


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def publish(qa_path,output):
    full=BASE/'full001';result=read(full/'result.json')
    old=read(ROOT/'artifacts/penb-paid-norms-2026-10-26/full001/result.json')
    completed=read(full/'completion.json');checks=read(full/'checks.json')
    replay=read(full/'replay.stdout.json');qa=read(qa_path)
    physical=read(full/'physical-comparison.json');tests=read(BASE/'focused-tests-summary.json')
    manifest=BASE/'source-manifest001.json';freeze=read(manifest)['backend_sources_sha256']
    assert freeze=={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'backend').glob('*.py'))}
    assert completed['checks']==completed['passed']==len(checks)==34 and all(c['passed'] for c in checks)
    assert not completed['production_database_used'] and not tests['errors']
    assert replay['status']=='reproduced' and replay['cases']==5 and replay['hours_per_case']==8760
    assert physical['all_physical_hourly_and_systems_unchanged']
    assert qa['pdf_sha256']==sha(full/'report.pdf') and qa['visual_qa_passed']
    assert qa['reviewed_pages']==list(range(1,qa['pages']+1)) and not qa['remaining_defects']
    assert qa['specialist_K_blank'] and not qa['claims_calculation_method_acceptance']
    assert result['case_readiness']['can_generate_complete_unsigned_penb'] and not result['can_issue']
    assert all(v=='' for v in result['signature_block'].values())
    targets=read(BASE/'acceptance001/independent-scalar-targets003.json')['values']
    scalars={};rows=[]
    for key,label in [('actual','Hodnocená budova'),('classification','Reference klasifikace'),('requirement','Reference požadavku')]:
        current=result['envelope_actual'] if key=='actual' else result['envelope_references_by_purpose'][key]
        previous=old['envelope_actual'] if key=='actual' else old['envelope_references_by_purpose'][key]
        assert math.isclose(current['mean_u_w_m2k'],targets[key]['mean_u_w_m2k'],rel_tol=0,abs_tol=1e-10)
        scalars[key]=dict(before_Uem_w_m2k=previous['mean_u_w_m2k'],after_Uem_w_m2k=current['mean_u_w_m2k'],
            before_H_w_k=previous['htr_w_k'],after_H_w_k=current['htr_w_k'])
        rows.append('<tr><td>'+label+'</td><td>'+f"{previous['mean_u_w_m2k']:.5f}"+'</td><td>'+f"{current['mean_u_w_m2k']:.5f}"+'</td></tr>')
    from backend import penb_standards_review
    registry=penb_standards_review.summary()
    todo=[
        ('ČSN EN 15316-3:2018','505871','Po dodání doověřit české národní volby pro rozvody a čerpadla proti dosavadním dílčím mezinárodním rovnicím.'),
        ('ČSN EN ISO 52010-1:2022','515061','Po dodání doplnit kontrolu českých voleb převodu klimatických dat.'),
        ('ČSN EN ISO 52000-1:2018 + Opr. 1','506178','Po dodání dokončit kontrolu hranic, alokace a energetických bilancí pro skutečně použité metody.'),
        ('ČSN EN 15316-5:2026','522970','Podrobný model zásobníku rozšířit až po dodání aktuálního postupu, pokud bude tato metoda použita.'),
        ('ČSN EN 16798-5-1:2020','511613','Podrobnou vzduchotechniku doplnit po dodání postupu a při použití této soustavy.'),
    ]
    summary=dict(schema='two-supplied-standards-implementation-release/v1',
        scoped_work_completed=True,universal_all_building_normative_acceptance=False,can_issue=False,
        supplied_catalogues=['507363','72542'],selected_source_reviews=registry['selected_clause_reviews'],
        characterization_policy='ISO13789:2017-9.2-standardized-ground-Hg',
        annual_soil_conductivity_w_mk=1.5,characterization_soil_conductivity_w_mk=2.0,
        synthetic_control_case=True,real_building=False,scalars=scalars,physical=physical,
        focused_tests=tests['unique_tests'],HTTP_E2E=completed,replay=replay,PDF_QA=qa,
        deferred_norms=[dict(standard=n,catalogue=k,next_step=s,status='TODO_deferred_by_user',method_approval=False) for n,k,s in todo],
        new_vendor_runs=0,source_manifest_sha256=sha(manifest),
        source_reviews=[dict(path=str(p.relative_to(ROOT)),sha256=sha(p)) for p in [
            ROOT/'artifacts/penb-user-iso13789-2026-10-26/primary-clause-review.json',
            BASE/'thermal-source001/primary-review.json',
            BASE/'thermal-source001/implementation-readonly-review.json',
            BASE/'acceptance001/scalar-integration-independent-review003.json']])
    output.mkdir(parents=True,exist_ok=True)
    for name,source in {'PENB-test.pdf':full/'report.pdf','replay.zip':full/'replay.zip',
            'http-e2e.json':full/'completion.json','checks.json':full/'checks.json',
            'pdf-qa.json':qa_path,'physical-comparison.json':full/'physical-comparison.json',
            'replay-receipt.json':full/'replay.stdout.json','source-manifest.json':manifest}.items():
        shutil.copyfile(source,output/name)
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    todo_rows=''.join('<tr><td><a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k='+k+'">'+html.escape(n)+'</a></td><td>'+html.escape(s)+'</td></tr>' for n,k,s in todo)
    page=f'''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RE:BUILD | Zapracování dodaných norem</title><style>
body{{margin:0;background:#f1f5ef;color:#193d34;font:16px/1.65 system-ui,sans-serif}}main{{max-width:1050px;margin:auto;padding:38px 22px}}h1{{font-size:34px;line-height:1.2}}h2{{font-size:23px;margin-top:30px}}.card{{background:#fff;border:1px solid #cedbd2;border-radius:12px;padding:22px;margin:20px 0}}.note{{border-left:5px solid #b77b2f}}a{{color:#236951}}.links{{display:flex;gap:16px;flex-wrap:wrap}}table{{border-collapse:collapse;width:100%}}td,th{{padding:12px;border-bottom:1px solid #d8e3d8;text-align:right;vertical-align:top}}td:first-child,th:first-child{{text-align:left}}.todo td{{text-align:left}}small{{color:#5b7067}}.scroll{{overflow:auto}}code{{font-size:12px;overflow-wrap:anywhere}}li{{margin-bottom:8px}}
</style></head><body><main><small>RE:BUILD · 26. 10. 2026 · zdrojově ověřené zapracování dvou dodaných norem</small>
<h1>ISO 13789 a ČSN 73 0540-4 zapracovány</h1>
<div class="card"><b>{tests['unique_tests']} cílených testů a 34/34 kontrol celého průchodu prošlo.</b>
<p>Nový výpočet prošel od příjmu podkladů přes obě reference a soustavy až po {qa['pages']}stránkový testovací PENB; reprodukční balíček znovu spočítal pět variant po 8760 hodinách.</p>
<div class="links"><a href="PENB-test.pdf">Otevřít nový testovací PENB</a><a href="replay.zip">Reprodukční balíček</a><a href="summary.json">Přesné výsledky a důkazy</a><a href="pdf-qa.json">Kontrola PDF</a></div></div>
<h2>Konkrétní oprava výpočtu</h2><p>Dosavadní Uem přebíralo vodivost zeminy přímo z ročního modelu. Nyní má samostatný ustálený výpočet s normovou vodivostí <b>2 W/(m·K)</b>; roční model si ponechává původní <b>1,5 W/(m·K)</b>, odpory, kapacity i teplotní hranice.</p>
<p>Návaznost: ČSN 73 0540-4, kapitola 14 a H.1/H.2, odkazuje výpočet Uem/HT na ISO 13789; její 9.1/9.2 rozlišuje roční odhad od standardizované charakteristiky. Pro zemní U zahrnující vliv zeminy zůstává b=1, tepelná vazba je jednou a zákonné minimum referenční podlahy je samostatné.</p>
<div class="scroll"><table><thead><tr><th>Uem [W/(m²K)]</th><th>Před opravou</th><th>Po opravě</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p><a href="physical-comparison.json">Přímé porovnání všech uložených fyzických vstupů, hodinových řad a bilancí soustav</a> potvrzuje, že roční výpočet zůstal nezměněný; změnila se správná charakterizace obálky a její vykázání.</p>
<h2>Co je nyní podložené</h2><ul>
<li>Potřebné články obou norem byly přečtené z dodaných fotografií; staré omezení přenosu obrazu z Readeru už nebrání jejich kontrole.</li>
<li>Nezávislé rovnice ověřily novou skutečnou i obě referenční obálky, neměnnost ročních vstupů, plochy, zemní přenos a mosty právě jednou.</li>
<li>Kontroly hlídají platnost odvozeného výpočtu i při jiné fyzické vodivosti zeminy a u okrajové izolace.</li>
<li>JSON a PDF odděleně uvádějí fyzické a standardizované hodnoty; zdrojové fotografie ani plná znění norem se do reportu nebo replay nekopírují.</li></ul>
<h2>Další normy lze dodat později</h2><p>Tyto úkoly jsou evidované jako TODO; jejich odložení nepředstírá ověřenou chybějící metodu a neruší nyní dokončené části.</p>
<div class="scroll"><table class="todo"><thead><tr><th>Podklad</th><th>Navazující práce po dodání</th></tr></thead><tbody>{todo_rows}</tbody></table></div>
<div class="card note"><b>Rozsah tohoto výsledku</b><p>Výstup je nepodepsaný kontrolní PENB smyšleného suterénu 80 m² s jednou vytápěnou zónou, plynovým vytápěním/TV a osvětlením bez denního světla; nejde o PENB skutečného domu nebo hasičské zbrojnice.</p>
<p>Hotové zapracování těchto článků není prohlášením úplné shody všech metod modulu; další soustavy, původních 315 tabulkových rozdílů a odložené rozhraní ENEX zůstávají oddělenými úkoly a podpisová část K je prázdná.</p>
<p>Nové přepočty DEKSOFTu ani Energie se v tomto běhu nespouštěly; opravu určila dodaná primární normová pravidla a nezávislá aritmetika.</p></div>
<details><summary>Důkazy a opakování</summary><p><a href="http-e2e.json">HTTP E2E</a> · <a href="checks.json">Jednotlivé kontroly</a> · <a href="replay-receipt.json">Replay</a> · <a href="source-manifest.json">Pevná verze zdrojů</a></p>
<p>PDF SHA256 <code>{qa['pdf_sha256']}</code><br>Zdrojová verze <code>{sha(manifest)}</code></p></details></main></body></html>'''
    (output/'index.html').write_text(page)
    return dict(report=str(output/'index.html'),tests=tests['unique_tests'],checks=34,pages=qa['pages'],can_issue=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf-qa',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'web/verification/penb-two-norms-2026-10-26')
    args=parser.parse_args();print(json.dumps(publish(args.pdf_qa.resolve(),args.output.resolve()),ensure_ascii=False))
