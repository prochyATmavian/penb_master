"""Publish selected PV implementation evidence; never redistribute source norms."""
import argparse,hashlib,html,json,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
TASK=ROOT/'artifacts/penb-pv15316-2026-10-27'


def publish(run,qa_path):
    run=run.resolve()
    result=json.loads((run/'result.json').read_text())
    completion=json.loads((run/'completion.json').read_text())
    if completion['checks']!=completion['passed'] or not completion['PDF_and_replay_executed']:
        raise ValueError('Actual full E2E and replay evidence is required before publication.')
    qa=json.loads(qa_path.read_text())
    if (qa['pdf']['sha256']!=hashlib.sha256((run/'report.pdf').read_bytes()).hexdigest()
        or not qa['pdf']['all_pages_visually_reviewed'] or qa['pdf']['visual_defects']
        or not qa['pdf']['K_specialist_identity_authorisation_date_signature_empty']):
        raise ValueError('The exact final PDF needs independent all-page QA and blank specialist fields.')
    out=ROOT/'web/verification/penb-pv15316-2026-10-27';out.mkdir(parents=True,exist_ok=True)
    system=result['cases']['actual']['systems'];pv=system['storage']['photovoltaic_production_audit']
    review=json.loads((TASK/'source001/source-review.json').read_text())
    manifest=run.parents[1]/'source-manifest.json'
    summary=dict(standard='ČSN EN15316-4-3:2019',source_sha256=pv['source_review']['source_sha256'],
        implemented='Selected annual/monthly/hourly net PV production and opt-in method6 building integration',
        case='Authored synthetic 80m² heated basement, native balanced passive VZT, shared gasH/DHW, 3.8kWp free-rear PV; not an actual property',
        full_E2E=completion,PDF_QA=qa,production=pv,annual_storage_totals=system['storage']['totals'],
        annual_nonrenewable_primary_kwh=system['annual_nonrenewable_primary_kwh'],
        readiness=result['case_readiness']['status'],can_issue=False,
        source_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
        source_file_count=len(json.loads(manifest.read_text())['backend_sources_sha256']),
        report_pdf_sha256=hashlib.sha256((run/'report.pdf').read_bytes()).hexdigest(),
        not_implemented_by_this_task=['Solar thermal methods1–3 and collector/storage coupling',
            'Electrical storage and PVT (outside these PV methods)',
            'Legal export benefit and full national allocation acceptance',
            'PV obstacle shading in the whole-building adapter; its selected branch requires documented absence'],
        source_note='Full source PDF/photos are deliberately not published. Existing thermal-method and legal gates remain separate.')
    summary['selected_regressions']=json.loads((TASK/'regression-receipt.json').read_text())
    summary['independent_final_data_review']=json.loads((TASK/'e2e-numeric-review004.json').read_text())
    summary['deployment']=json.loads((TASK/'deployment.json').read_text())
    for name,origin in [('report.pdf',run/'report.pdf'),('replay.zip',run/'replay.zip'),
        ('source-manifest.json',manifest),('completion.json',run/'completion.json')]:
        shutil.copyfile(origin,out/name)
    (out/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    shutil.copyfile(qa_path,out/'PDF-QA.json')
    h=html.escape
    def number(v):return f'{v:,.2f}'.replace(',',' ').replace('.',',')
    rows=''.join('<tr><td>'+h(k)+'</td><td>'+h(number(v))+'</td></tr>' for k,v in [
        ('Výroba FVE',system['storage']['totals']['pv_kwh']),
        ('FVE pro regulované odběry PENB',system['storage']['totals']['onsite_regulated_kwh']),
        ('Přetok bez benefitu náhrady primární energie',system['storage']['totals']['export_kwh']),
        ('Síťová elektřina pro odběry PENB',system['storage']['totals']['grid_regulated_kwh']),
        ('Neobnovitelná primární energie',system['annual_nonrenewable_primary_kwh'])])
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RE:BUILD · výroba FVE podle ČSN EN15316-4-3</title><style>
body{font:17px/1.55 system-ui,sans-serif;background:#f3f2eb;color:#203334;margin:0}main{max-width:980px;margin:44px auto;padding:30px}h1{font-size:32px;line-height:1.18}h2{font-size:23px;margin-top:34px}.tag{display:inline-block;padding:6px 12px;background:#d3e8df;border-radius:18px;font-size:14px}a{color:#126255}table{width:100%;border-collapse:collapse;background:white}td,th{padding:12px;text-align:left;border-bottom:1px solid #d7dfda}td:last-child{text-align:right}.note{border-left:5px solid #b77932;background:#fff6e5;padding:18px}code{font-size:13px;overflow-wrap:anywhere}li{margin:8px 0}</style><main>
<span class="tag">Ověřené dílčí metody výroby FVE</span><h1>ČSN EN 15316-4-3:2019 zapojená do PENB</h1>
<p>Roční, měsíční a hodinová výroba FVE mají samostatné zdrojové zadání. Hodinová metoda je propojená s hlavní bilancí, oběma referencemi, PDF a skutečně přepočítaným reprodukčním balíčkem.</p>
<p class="note">Toto je autorský syntetický kontrolní případ, nikoli dům uživatele. Výstup zůstává pracovním nepodepsaným podkladem: přijetí výroby FVE není přijetím celého českého PENB.</p>
<p><a href="report.pdf">Otevřít zkontrolovaný pracovní PDF dokument</a> · <a href="verification.json">Číselné důkazy a přesný rozsah</a> · <a href="replay.zip">Reprodukční balíček</a></p>
<h2>Výsledek ročního testu</h2><table><thead><tr><th>Veličina</th><th>kWh za rok</th></tr></thead><tbody>'''+rows+'''</tbody></table>
<p>Výkon 3,8kWp, neintegrované moduly s volnou zadní plochou, hodinový činitel1. Výpočet používá dávku záření v rovině panelů v kWh/m². Další teplotní pokles, pracovní PR ani druhý ořez střídačem nejsou přičtené.</p>
<h2>Co je ověřeno</h2><ul><li>Nezávislé kontrolní výpočty metod4/5/6, jednotek, STC z plochy a montáže.</li>
<li>Skutečný roční E2E: '''+str(completion['passed'])+'''/'''+str(completion['checks'])+''' kontrol; následně skutečný replay pěti variant po8760hodinách. Prošlo286 vybraných regresních testů a110 nezávislých datových kontrol; všech35stran finálníhoPDF bylo vizuálně prohlédnuto.</li>
<li>FVE pro regulované odběry má přednost před ostatními spotřebiči; obě referenční budovy mají nulovou výrobu. Čerpadla nedostávají druhou elektrickou spotřebu.</li>
<li>Staré pracovní projekty zachovávají původní explicitní metodu; nový výpočet se zapíná doloženým pv.normative_production.</li></ul>
<h2>Co tímto úkolem uzavřeno není</h2><ul><li>Solární tepelné kolektory: metody1–3 vyžadují samostatnou implementaci a ověření vazby zásobníku.</li>
<li>Baterie a PVT jsou mimo rozsah těchto metod FVE; jejich současná pracovní simulace se tím nestává normově přijatou.</li>
<li>Benefit přetoku, úplná česká alokace a ostatní použité metody celého PENB zůstávají oddělenými přejímkami.</li>
<li>Hlavní adaptér zatím nepřijímá zastínění panelů: tato větev potřebuje doloženou absenci překážek; samostatný komponent umí už zastíněné vstupní záření.</li></ul>
<h2>Zdroj a reprodukce</h2><p>Současné vydání: <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508725">ČAS, katalog508725</a>; identické převzetí EN15316-4-3:2017. Zdroj byl čten z uživatelem dodaného PDF, jeho úplný obsah se zde nešíří.</p>
<p>Otisk zdroje: <code>'''+h(summary['source_sha256'])+'''</code><br>Testovaný manifest '''+str(summary['source_file_count'])+''' souborů backendu: <code>'''+h(summary['source_manifest_sha256'])+'''</code></p>
<p><a href="source-manifest.json">Přesná testovaná verze</a> · <a href="completion.json">Záznam dokončení E2E</a></p></main></html>'''
    (out/'index.html').write_text(page)
    return dict(url='http://127.0.0.1:8765/verification/penb-pv15316-2026-10-27/',output=str(out),pdf_sha256=summary['report_pdf_sha256'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',type=Path,required=True);parser.add_argument('--qa',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(publish(args.run,args.qa),ensure_ascii=False))
