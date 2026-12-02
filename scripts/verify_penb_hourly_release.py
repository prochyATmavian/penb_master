"""Assemble release evidence without equating regression with normative proof."""
import hashlib,html,json,re,sqlite3,zipfile
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-hourly-completion'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    baseline=json.loads((OUT/'baseline.json').read_text())
    with sqlite3.connect('file:'+str(ROOT/'data/projects.sqlite3')+'?mode=ro',uri=True) as c:
        documents={i:hashlib.sha256(d.encode()).hexdigest() for i,d in c.execute('select id,document from projects')}
    assert documents==baseline['project_documents']
    assert all((ROOT/name).is_file() and sha(ROOT/name)==value for name,value in baseline['protected_artifacts'].items())
    result=json.loads((OUT/'annual-release/air-capacity-boiler/result.json').read_text())
    assert not result['can_issue'] and not result['full_czech_penb_validated']
    assert set(result['source_hashes'])=={p.name for p in (ROOT/'backend').glob('*.py')}
    assert all(sha(ROOT/'backend'/name)==value for name,value in result['source_hashes'].items())
    regression=(OUT/'regression-final-tests.txt').read_text();annual=(OUT/'annual-release-tests.txt').read_text()
    assert re.search(r'98 passed, 13 deselected',regression)
    assert re.search(r'1 passed,',annual)
    assert re.search(r'2 passed', (OUT/'register-final-tests.txt').read_text())
    replay=json.loads((OUT/'release-pdf-qa/standalone-replay.json').read_text())
    assert len(replay)==1 and replay[0]['status']=='reproduced'
    qa=json.loads((OUT/'release-pdf-qa/pdf-quality.json').read_text())
    assert qa['visual_review_complete'] and qa['page_bounds_check']=='pass'
    installed=json.loads((OUT/'plugin-installation.json').read_text())
    plugin=Path(installed['installedPath']);manifest=json.loads((plugin/'plugin.json').read_text())
    # The supported installer cleans obsolete cache versions; the preserved
    # prior release archive is the stable identity/presentation witness.
    with zipfile.ZipFile(ROOT/'artifacts/rebuild-assistant-0.8.26.zip') as archive:
        old=json.loads(archive.read('plugin.json'))
    a=manifest['extensions']['com.openai']['interface'];b=old['extensions']['com.openai']['interface']
    assert manifest['name']==old['name'] and a['defaultPrompt']==b['defaultPrompt']
    assert len(a['shortDescription'])<=30
    for p in plugin.glob('skills/*/SKILL.md'):
        meta=yaml.safe_load(p.read_text().split('---',2)[1]);assert meta['name'] and meta['description']
    package=json.loads((plugin/'package-manifest.json').read_text())
    assert all(sha(plugin/name)==value for name,value in package['files'].items())
    assert not package['house_data_included']
    receipts=json.loads((OUT/'plugin-execution.json').read_text())
    assert receipts['version']=='0.8.28' and receipts['actual_calls']==7
    report=json.loads((OUT/'reference-report.json').read_text());suite=report['hourly_verification_suite']
    assert suite['executed_cases']==6 and not suite['all_cases_accepted']
    assert suite['summary']['comparisons']==340
    gaps=list(result['verification'])
    gaps.extend(dict(id=r['id'],scope='source',reason=r['reason'],proposed_resolution=r['proposed_resolution']) for r in suite['source_conflicts'])
    gaps.extend([
      dict(id='missing_standard_access',scope='source',reason='Plná česká vydání EN 15316-3:2018 (505871) a ISO 52010-1:2022 (515061) nejsou ve sponzorovaném seznamu a nalezené náhledy ani neověřené zahraniční kopie nedokládají všechny české volby.',proposed_resolution='Získat oprávněný přístup přes úplné ČSN online nebo instituci a porovnat konkrétní finální články a národní volby s implementací.'),
      dict(id='other_devices',scope='engine',reason='Celý modul nelze označit za dokončený, protože mimo nové podrobné kotle stále zbývají normové větve ostatních zdrojů, chlazení, větrání, osvětlení, latentních systémů a OZE podle skutečně přítomných zařízení.',proposed_resolution='Implementovat a nezávisle ověřit jednotlivé podporované technologie a nepodporovanou sestavu při úplném zadání výslovně odmítnout.')])
    online=[dict(url='https://epb.center/media/filer_public/e1/23/e1235032-2525-4367-a16a-f19de27f3e23/epb_center_commentsheet_en-iso_52016-1_2022-08-15.pdf',finding='Autorské připomínky 28 a 31 popisují konflikty případu 900 a staršího rozdělení kapacit lehkých zkoušek; nejsou vydanou formální opravou.'),
      dict(url='https://standards.iteh.ai/catalog/standards/cen/83efbbeb-85d7-4c69-b096-d76bc2b42e82/en-15316-3-2017',finding='Oficiální náhled končí před potřebnými výpočtovými články finálního vydání.'),
      dict(url='https://www.scribd.com/document/1072814033/ISO-52016-1-2017-en-1',finding='Zahraniční znění posloužilo k vyhledání článků, numerické vstupy a cíle byly následně porovnány s přihlášeným českým vydáním 508210.'),
      dict(url='https://de.scribd.com/document/565734771/DIN-EN-15316-3-2017-09',finding='Uživatelská kopie německého vydání sama neověřuje úplnost, autenticitu ani české národní volby.')]
    payload=dict(version='0.8.28',complete_unsigned_penb=False,can_issue=False,
      regression=dict(unique_tests_passed=99,regression_suite=98,annual_end_to_end=1,register_recheck=2,historical_reference_tests_executed=False),
      current_component_comparisons=report['summary'],six_hourly_suite=dict(executed=6,accepted=0,**suite['summary']),
      annual_working_path=dict(evidence_bound_inputs=True,annual_variants=len(result['cases']),pages=16,isolated_replay='reproduced',visual_review_complete=True,source_files_frozen=len(result['source_hashes']),implementation_sha256=result['implementation_sha256']),
      plugin=dict(version=receipts['version'],actual_calls=7,tools=receipts['tools'],installed_path=str(plugin),identity_and_prompt_preserved=True,private_audience_preserved=True),
      existing_data=dict(project_documents=len(documents),protected_artifacts=len(baseline['protected_artifacts']),unchanged=True),
      unresolved=gaps,online_findings=online,
      cooperation=[dict(need='Čtecí přístup k uvedeným dvěma chybějícím českým vydáním přes úplné ČSN online nebo instituci.',why='Opětovné přihlášení ke sponzorovanému portálu tyto konkrétní tituly nezpřístupní.'),
        dict(need='Pro nezávislou přejímku nativní anonymizované zadání a výstup současného úplného PENB a pro ENEX oficiální specifikace nebo povolený test importu.',why='Veřejné komponenty a přepočet vlastního enginu nepotvrzují správnost celého českého průkazu ani elektronické předání.')],
      remaining_software_work_is_not_missing_building_input=True)
    (OUT/'verification.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    e=lambda s:html.escape(str(s))
    parts=['<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>RE:BUILD PENB 0.8.28 – ověření</title><style>body{font:16px/1.55 system-ui;color:#213d37;max-width:1100px;margin:40px auto;padding:20px}section{border-top:1px solid #cad7d1;margin-top:28px;padding-top:18px}.notice{background:#fff0cc;padding:18px}table{border-collapse:collapse;width:100%}td,th{text-align:left;border-bottom:1px solid #d7dfda;padding:10px}a{color:#12654f}</style><h1>RE:BUILD PENB 0.8.28: skutečný stav</h1><p class="notice"><b>Úplný PENB není dokončený ani normově přijatý.</b> Ověřený je pracovní průchod do PDF a samostatný přepočet, nikoli správnost všech normových metod.</p><p>99 testů implementace prošlo; 7 skutečných MCP volání ověřilo nainstalovaný soukromý plugin. Žádný historický normový návrh se do současné přejímky nezapočítává.</p><section><h2>Co přibylo</h2><ul><li>Samostatná zadání všech šesti hodinových zkoušek ISO 52016 s původním klimatem, předepsanými třídami a výslovnou podlahovou sítí.</li><li>Hmotově a energeticky uzavřená jednosměrná síť vzduchu se skutečnými přívody a odvody.</li><li>Podrobný společný kotel pro vytápění i TV s oddělenými teplotami, jedním časovým rozpočtem a jedinou pohotovostí.</li><li>Doložené kapacity, síť a kotel v celém toku evidence → náhled → roční varianty → PDF → samostatný replay.</li></ul></section><section><h2>Výsledek předepsaných zkoušek</h2><p>6 / 6 případů skutečně vypočteno, 0 přijatých; 25 / 340 porovnání v přesnosti tištěných čísel a 315 mimo ni, což není samo o sobě klasifikace příčiny ani normativní přejímací tolerance.</p><table><tr><th>Případ</th><th>Vytápění kWh/rok</th><th>Chlazení kWh/rok</th><th>Stav</th></tr>']
    for c in suite['cases']:parts.append('<tr><td>'+e(c['id'])+'</td><td>'+e(round(c['annual']['heating_need_kwh'],3))+'</td><td>'+e(round(c['annual']['cooling_need_kwh'],3))+'</td><td>Vypočteno, nepřijato</td></tr>')
    parts.append('</table><p><a href="reference-report.html">Úplná současná referenční porovnání a přezkum původních 14 neshod</a></p></section><section><h2>Pracovní průchod a dokument</h2><p>16 stran prošlo kontrolou hranic textu i vizuálním čtením; samostatný replay zopakoval všechny uložené varianty a zdrojová kopie obsahuje '+e(len(result['source_hashes']))+' souborů backendu.</p><p><a href="annual-release/air-capacity-boiler/report.pdf">Syntetický pracovní podklad PDF</a> · <a href="annual-release/air-capacity-boiler/result.json">Výsledky JSON</a> · <a href="annual-release/air-capacity-boiler/replay.zip">Reprodukční vstup</a> · <a href="annual-release/runtime/engine.zip">Přesný engine</a></p><p>Jde o izolovanou syntetickou zkoušku, nikoli nový PENB domu ve Vranově; podpis, jméno a oprávnění specialisty zůstávají prázdné.</p></section><section><h2>Každý zbývající problém a jeho řešení</h2>')
    for g in gaps:parts.append('<section><h3>'+e(g['id'])+'</h3><p><b>Důvod:</b> '+e(g['reason'])+'</p><p><b>Řešení:</b> '+e(g['proposed_resolution'])+'</p></section>')
    parts.append('</section><section><h2>Co může vyžadovat součinnost</h2>')
    for c in payload['cooperation']:parts.append('<p>'+e(c['need'])+'</p><p>'+e(c['why'])+'</p>')
    parts.append('<p>Zbývající implementace je úkolem vývoje modulu a nesmí být vykázána jako chybějící podklad konkrétní budovy.</p></section><section><h2>Výsledek dohledávání zdrojů</h2>')
    for f in online:parts.append('<p><a href="'+e(f['url'])+'">Zdroj</a> — '+e(f['finding'])+'</p>')
    parts.append('</section><p>Všech '+e(len(documents))+' projektů a '+e(len(baseline['protected_artifacts']))+' dřívějších souborů výsledků zůstalo obsahově beze změny.</p></html>')
    (OUT/'verification.html').write_text(''.join(parts))
    plan=json.loads((OUT/'plan.json').read_text())
    for row in plan['steps']:row['status']='working_path_verified' if row['id']==6 else 'partial'
    plan.update(complete=False,working_path_verified=True,full_normative_penb_verified=False,verification_report='verification.json')
    (OUT/'plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
    deployment=json.loads((OUT/'deployment.json').read_text());deployment.update(live_reference_verification_pending=False,installed_plugin_calls_verified=7,plugin_version='0.8.28')
    (OUT/'deployment.json').write_text(json.dumps(deployment,indent=2)+'\n')
    print(json.dumps({k:v for k,v in payload.items() if k not in ['unresolved','online_findings','cooperation']},ensure_ascii=False))


if __name__=='__main__':verify()
