"""Publish source-bound ISO52000 evidence, never a new calculation or norm copy."""
import hashlib,html,json,shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'artifacts/penb-iso52000-2026-10-27'
read=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def publish():
    full=BASE/'full001';r=read(full/'result.json');run=read(full/'completion.json')
    qa=read(BASE/'pdf-QA001/visual-qa-receipt.json');tests=read(BASE/'focused-tests-summary.json')
    independent=read(BASE/'primary001/e2e-numeric-review.json')
    example=read(BASE/'component-example-output.json')
    source=read(BASE/'supplied-source-manifest.json')
    assert run['passed']==run['checks']==34 and run['PDF_and_replay_executed']
    assert qa['pdf_sha256']==sha(full/'report.pdf') and qa['visual_qa_passed']
    assert not qa['remaining_defects'] and qa['reviewed_pages']==list(range(1,qa['pages']+1))
    assert qa['specialist_K_blank'] and not qa['claims_calculation_method_acceptance']
    assert not r['can_issue'] and r['case_readiness']['can_generate_complete_unsigned_penb']
    assert not tests['errors']
    frozen=read(BASE/'source-manifest001.json')['backend_sources_sha256']
    current={str(p.relative_to(ROOT)):sha(p) for p in sorted((ROOT/'backend').glob('*.py'))}
    # Other selected norms can be implemented concurrently. This report binds
    # the actual archived E2E snapshot, and separately declares later changes.
    selected=['backend/penb_iso52000.py','backend/penb_systems.py','backend/penb.py','backend/app.py']
    assert all(current[p]==frozen[p] for p in selected)
    changes=[p for p in sorted(set(frozen)|set(current)) if current.get(p)!=frozen.get(p)]
    out=ROOT/'web/verification/penb-iso52000-2026-10-27';out.mkdir(parents=True,exist_ok=True)
    copies={'PENB-test.pdf':full/'report.pdf','replay.zip':full/'replay.zip',
        'pdf-qa.json':BASE/'pdf-QA001/visual-qa-receipt.json',
        'source-review.json':BASE/'primary001/source-review.json',
        'numeric-review.json':BASE/'primary001/e2e-numeric-review.json',
        'source-manifest.json':BASE/'source-manifest001.json','checks.json':full/'checks.json',
        'http-e2e.json':full/'completion.json','component-example.json':BASE/'component-example-output.json',
        'component-input.json':BASE/'component-example-input.json','tests.json':BASE/'focused-tests-summary.json'}
    for name in ['deployment.json','plugin-readback.json']:
        if (BASE/name).exists():copies[name]=BASE/name
    for name,p in copies.items():shutil.copyfile(p,out/name)
    values=[]
    old=read(ROOT/'artifacts/penb-two-norms-2026-10-26/full001/result.json')
    labels=dict(actual='Hodnocená budova',reference='Reference klasifikace',reference_requirement='Reference požadavku',retrofit='Zateplení a zdroj',heat_pump='Tepelné čerpadlo')
    for key in ['actual','reference','reference_requirement','retrofit','heat_pump']:
        s=r['cases'][key]['systems'];prior=old['cases'][key]['systems']
        a=s['iso52000_accounting_audit']
        assert a['weighted_result_used_in_primary_indicator'] and a['status']=='selected_no_export_carrier_weighting'
        assert a['annual']['weighted_net_kwh']==s['annual_nonrenewable_primary_kwh']
        values.append(dict(case=key,label=labels[key],delivered_kwh=s['annual_delivered_kwh'],
            primary_kwh=s['annual_nonrenewable_primary_kwh'],prior_primary_kwh=prior['annual_nonrenewable_primary_kwh'],
            primary_difference_kwh=s['annual_nonrenewable_primary_kwh']-prior['annual_nonrenewable_primary_kwh']))
    summary=dict(schema='supplied-ISO52000-scoped-release/v1',date='2026-10-27',
        selected_supplied_methods_and_correction_completed=True,universal_ISO52000_or_PENB_acceptance=False,
        sources=source,tests=tests,E2E=run,PDF_QA=qa,independent_data_review=independent,
        main_case_values=values,example=example,can_issue=False,new_vendor_runs=0,
        E2E_snapshot_sha256=sha(BASE/'source-manifest001.json'),
        selected_ISO_code_unchanged_since_E2E=True,concurrent_changes_outside_selected_ISO_code=changes,
        current_observed_backend_sources_sha256=current,
        deployment=read(BASE/'deployment.json') if (BASE/'deployment.json').exists() else None,
        installed_MCP_readback=read(BASE/'plugin-readback.json') if (BASE/'plugin-readback.json').exists() else None,
        remaining=[
            'Komponenta výslovných toků a faktorů neurčuje právní způsobilost exportu; pro skutečný PENB s exportem je nutná doložená česká volba hranic a parametrů.',
            'Pracovní model výroby FVE a baterie se nestal normovým modelem dodáním rámcové normy; musí dostat samostatnou příslušnou metodu a její přejímku.',
            'Přínos exportu se podle přílohy E nesmí připsat jen elektrickým spotřebám; úplné zapojení alokace mezi služby zůstává samostatně označené.',
            'Nové ověření DEKSOFTu a Energie nebylo v této úloze provedeno; autoritou pro zapracování jsou dodané články a nezávislé aritmetické kontroly.'
        ])
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    rows=''.join('<tr><td>'+x['label']+'</td><td>'+f"{x['delivered_kwh']:.3f}"+'</td><td>'+f"{x['primary_kwh']:.3f}"+'</td><td>'+f"{x['primary_difference_kwh']:.3g}"+'</td></tr>' for x in values)
    e=example['annual'];flows=''.join('<tr><td>'+label+'</td><td>'+f"{e[key]:g}"+'</td></tr>' for key,label in [
        ('production_kwh','Místní výroba'),('epb_self_use_kwh','Použití pro technické funkce ENB'),
        ('assessment_export_kwh','Export z hodnocení'),('non_epb_self_use_kwh','Z toho jiné spotřeby v budově'),
        ('grid_export_kwh','Z toho export do sítě'),('weighted_export_step_a_kwh','Vážený export v kroku A'),
        ('weighted_export_step_ab_kwh','Rozdíl kroků B a A'),('weighted_exported_kwh','Zápočet A + k × (B − A)')])
    concurrent=('<p>Po uzavření tohoto výpočtu vznikly souběžné změny dalších norem: '+html.escape(', '.join(changes))+'. Zdejší PDF a replay zůstávají svázané s uvedeným neměnným výpočtovým snapshotem; čtyři výpočetní a API soubory tohoto zapracování ISO 52000 se nezměnily. Pozdější renderer a další souběžné metody nejsou tímto uloženým během prohlášeny za ověřené.</p>' if changes else '')
    page=f'''<!doctype html><html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD | ISO 52000 a Oprava 1</title><style>
body{{background:#f2f5f0;color:#193e35;margin:0;font:16px/1.65 system-ui,sans-serif}}main{{max-width:1040px;margin:auto;padding:35px 22px}}h1{{font-size:34px;line-height:1.2}}h2{{font-size:23px;margin-top:32px}}.card{{background:white;border:1px solid #cfddd2;border-radius:12px;padding:22px;margin:24px 0}}.note{{border-left:5px solid #bb8543}}a{{color:#21684e}}.links{{display:flex;gap:17px;flex-wrap:wrap}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:right;border-bottom:1px solid #d5e0d5;padding:12px;vertical-align:top}}th:first-child,td:first-child{{text-align:left}}.scroll{{overflow:auto}}small{{color:#60766c}}code{{font-size:12px;overflow-wrap:anywhere}}li{{margin:9px 0}}
</style></head><body><main><small>RE:BUILD · 27. 10. 2026 · dodaná ČSN EN ISO 52000-1:2018 + Oprava 1:2023</small><h1>Rámec bilance energie zapojený do PENB</h1>
<div class="card"><b>{tests['passed']} cílených testů a 34/34 kontrol celého průchodu prošlo.</b><p>Hlavní ukazatel neobnovitelné primární energie přímo používá nový zdrojově kontrolovaný výpočet nad skutečnou maticí energonositelů a účelů. Kontrolní dům prošel přes obě reference a soustavy až do {qa['pages']}stránkového nepodepsaného PENB; replay skutečně přepočítal všech pět variant po 8760 hodinách.</p><div class="links"><a href="PENB-test.pdf">Nový testovací PENB</a><a href="component-example.json">Příklad toků a exportu</a><a href="summary.json">Výsledky a přesný rozsah</a><a href="replay.zip">Reprodukční balíček</a></div></div>
<h2>Co je zapracované</h2><ul><li>Časové vážení dodané energie, oddělení exportu a výsledek podle vybraných článků 9.6 a 11.6; české faktory nebyly nahrazené informativními evropskými hodnotami.</li><li>Samostatná hodinová komponenta FVE/vítr bez akumulace rozlišuje spotřeby ENB a mimo ENB, export z hodnocení a export do sítě, rozdílné faktory obou míst určení a kroky A/B.</li><li>Oprava 1 upřesňuje pět pojmů a spojení automatizace a řízení budovy; nemění výpočetní rovnice ani obecnou regulaci otopných okruhů.</li><li>W/m² označuje výkonovou hustotu záření; Wh/m² dávku za určený interval. Zachované starší názvy vstupních polí jsou doplněné přesným významem jednotek.</li><li>PDF výslovně uvádí hranice a použité vážení; zdrojové normové fotografie ani úplné texty se do výstupů nekopírují.</li></ul>
<h2>Kontrolní dům bez FVE</h2><p>Fyzické zadání a hodinové tepelné výsledky zůstaly stejné. Dosavadní vážené součty pro tento případ byly správné; nově je počítá jednotný ověřený postup a jsou dohledatelné v dokumentu. Největší změna primární energie je pouze zaokrouhlovací rozdíl 1,82 × 10⁻¹² kWh v alternativě TČ.</p><div class="scroll"><table><thead><tr><th>Varianta</th><th>Dodaná kWh</th><th>Primární kWh</th><th>Změna primární kWh</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>Proč export není jen přetok do sítě</h2><p>Kontrolní tokové množství vychází z příkladu na obrázku 7; váhové faktory a k = 0,5 jsou samostatně zvolené syntetické testovací vstupy. Nejde o měření domu ani potvrzení české způsobilosti zápočtu.</p><table><thead><tr><th>Tok / vážení</th><th>kWh nebo vážené kWh</th></tr></thead><tbody>{flows}</tbody></table><p>Celkem se z hodnocení exportuje 128 kWh, z toho 30 kWh do jiných spotřeb a 98 kWh do sítě; kroky A a B se počítají zvlášť. Nezávislé testy ověřují i záporný rozdíl obnovitelného kroku B−A a jeho součet s neobnovitelnou částí.</p>
<div class="card note"><b>Rozsah výsledku</b><p>Dokument je nepodepsaný kontrolní PENB smyšleného suterénu 80 m² s jednou zónou, plynovým vytápěním a TV; nejde o průkaz skutečného domu. Podpisová část K je prázdná.</p><p>Vybrané účetní metody a terminologická oprava jsou ověřené; nejde o přijetí všech 140 stran, všech technologických kombinací nebo oprávnění k vydání. Další dodané normy lze připojit samostatně.</p></div>
<h2>Konkrétně zbývá</h2><ul>{''.join('<li>'+html.escape(s)+'</li>' for s in summary['remaining'])}</ul>
<details><summary>Zdroje, kontroly a souběžná práce</summary><p><a href="source-review.json">Přečtené články a oficiální identita vydání</a> · <a href="numeric-review.json">Nezávislý audit výsledku</a> · <a href="pdf-qa.json">Vizuální kontrola PDF</a> · <a href="checks.json">E2E kontroly</a> · <a href="tests.json">Cílené testy</a> · <a href="source-manifest.json">Výpočtový snapshot</a></p><p>Hlavní norma: <a href="https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=506178">oficiální katalog 506178</a>; oprava: katalog 516448. Původní dokument má první stranu na začátku a zbývající strany obráceně; oba listy opravy byly přečtené v opraveném pořadí.</p>{concurrent}<p>Výpočtový snapshot <code>{sha(BASE/'source-manifest001.json')}</code><br>PDF <code>{qa['pdf_sha256']}</code></p></details></main></body></html>'''
    (out/'index.html').write_text(page)
    return dict(report=str(out/'index.html'),tests=tests['passed'],E2E=34,PDF_pages=qa['pages'],concurrent_other_source_changes=changes,can_issue=False)

if __name__=='__main__':print(json.dumps(publish(),ensure_ascii=False))
