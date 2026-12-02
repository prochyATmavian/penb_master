"""Publish the dated implementation evidence without promoting normative gates."""
from pathlib import Path
import argparse,hashlib,html,json,shutil,xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-delivery-2026-10-25'

def load(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def publish(stage=None):
    tested=OUT/stage if stage else OUT
    execution=load(tested/'regression-final/execution.json')
    suites=ET.parse(tested/'regression-final/regression.xml').getroot()
    cases=suites.findall('.//testcase')
    failures=[dict(test=c.get('classname')+'::'+c.get('name'),detail='\n'.join(x.text or '' for x in c.findall('failure')+c.findall('error'))) for c in cases if c.findall('failure') or c.findall('error')]
    plugin=load(tested/'plugin-e2e-final/verification.json')
    vendor=load(tested/'vendor-submission/verification.json')
    delayed=load(OUT/'thermal/annex-d-prototype-verification.json')
    systems=load(OUT/'systems/capability-prototype/verification.json')
    native=load(OUT/'windows/clean-retry-verification.json')
    production=load(OUT/'thermal/d2-production/audit.json') if stage else None
    assert execution['source_unchanged'] and execution['exit_code']==0 and not failures
    source=load(tested/'regression-final/selection.json')['source_sha256']
    assert all(sha(ROOT/name)==digest for name,digest in source.items())
    assert plugin['passed'] and plugin['source_sha256']=={Path(name).name:digest for name,digest in source.items()}
    issues=load(ROOT/'artifacts/penb-delivery-planning-2026-10-25/issues.json')
    issues.update(reviewed_on='2026-10-25',new_calculations_performed=True,all_items_are_open=False,
        complete_unsigned_penb=False,normative_acceptance=False)
    for row in issues['issues']:
        row['status']='open'
        if row['id']=='P04':
            row.update(status='implemented_pending_normative_vendor_acceptance',
                problem='Samostatné reference jsou implementované; zbývá potvrdit celou českou konvenci a nezávislou shodu.',
                proposed_resolution='Porovnat obě úplné reference na totožném doloženém zadání s DEKSOFTem a Energií v podporovaném rozsahu.',
                implementation='Samostatná klasifikační a požadavková reference mají vlastní zadání, roční teplo/chlad, soustavy, primární energii, Uem a účelové otisky.',
                evidence_path='artifacts/penb-delivery-2026-10-25/plugin-e2e-final/verification.json')
        if row['id']=='P09':
            row.update(status='implemented_and_software_verified',
                problem='Vyřešeno: otázky, odpovědi i přijetí konkrétní revize mají trvalou historii a kontrolu změn.',
                proposed_resolution='Používat nové MCP kroky pro evidenci odpovědí a přijetí vstupů, které je oddělené od normové přejímky výpočtu.',
                implementation='Trvalý ledger, přesné cesty a zdrojové otisky, unknown/conflict, přenos operandů, přijetí konkrétní revize a ochrana starých klientů i falešných potvrzení jsou otestované přes HTTP a instalovaný MCP.',
                evidence_path='artifacts/penb-delivery-2026-10-25/plugin-e2e-final/verification.json')
        if row['id']=='P08':
            row.update(status='partial',implementation='Dvě nová veřejná PDF: oba extraktory15/15 development a10/11 heldout, s dohledatelnými stránkami; není to úplné AI vytěžení a modelace z raw dat.',
                evidence_path='artifacts/penb-delivery-2026-10-25/pipeline/raw-pdf/README.md')
        if row['id']=='P12':
            row.update(status='partial',implementation='Přidán režim novostavby a změn včetně hranice2,5, nezávislých referencí a OR alternativ §6; všechny technologie tím pokryté nejsou.',
                evidence_path='artifacts/penb-delivery-2026-10-25/systems/changed-requirements-verification.json')
        if row['id']=='P01':
            row['evidence_path']='artifacts/penb-delivery-2026-10-25/thermal/report.json'
            row['finding']='Čerstvá Energie dokončila skutečnost i referenci a 13 stacionárních kontrol souhlasí; její celý kontrolní objekt má ale jinou nadzemní geometrii a zisky než izolovaný DEK případ, proto tyto roční součty nejsou srovnatelným třístranným testem.'
        if row['id']=='P02':
            row['evidence_path']='artifacts/penb-delivery-2026-10-25/thermal/940-source-gain-counterfactual/verification.json'
            row['finding']='Nižší původní zisky vysvětlují směr, ale ne celý rozdíl940; inicializace po744h byla numericky vyloučena a315/340 popisných odchylek zůstává.'
        if row['id']=='P05':
            row['evidence_path']='artifacts/penb-delivery-2026-10-25/systems/heat-pump-cycling-source-protocol.json'
            row['finding']='Nová primární kontrola odhalila neslučitelnou časovou interpretaci cyklování TČ; diagnostika ji uchovává a neaktivuje neověřenou metodu.'
        if row['id']=='P13':
            row['fresh_native_vendor_run_this_iteration']=native['completed']
            row['native_submission_completed']=True
            row['evidence_path']='artifacts/penb-delivery-2026-10-25/windows/clean-retry-verification.json'
        if row['id']=='P10':
            row['evidence_path']='artifacts/penb-delivery-2026-10-25/pipeline/section-e/section-e-mapping-proposal.json'
    (OUT/'issues.json').write_text(json.dumps(issues,ensure_ascii=False,indent=2)+'\n')
    refs=load(tested/'plugin-e2e-final/result.json')['reference_calculations']
    report=dict(date='2026-10-25',status='partial_implementation_verified_not_complete_penb',
        plugin_version=plugin['version'],software_tests=dict(total=len(cases),failed=len(failures),skipped=len(suites.findall('.//skipped')),source_unchanged=True),
        installed_plugin=dict(tools=plugin['tools'],actual_calls=len(plugin['receipts']),annual_cases=plugin['annual_cases'],hours_per_case=8760,replay=plugin['replay']),
        references=refs,issues=issues['issues'],
        vendor_submission=vendor,native_energie=native,production_previous_surface=production,
        production_common_software_verification=dict(passed=bool(production),
            installed_plugin_e2e_passed=bool(production and plugin['passed']),
            source_unchanged=True,normative_acceptance=False),
        software_evidence_stage=stage or 'original_0.8.66',
        isolated_prototypes=dict(delayed_surface=dict(tests=delayed['fresh_tests']['tests'],production_integrated=bool(production),normative_acceptance=False),
            cooling_distribution=dict(evidence_path='artifacts/penb-delivery-2026-10-25/systems/capability-prototype/verification.json',production_integrated=False,normative_acceptance=False)),
        primary_source_crosschecks=['artifacts/penb-delivery-2026-10-25/systems/official-section6-crosscheck.json',
            'artifacts/penb-delivery-2026-10-25/public-protocol/annex4-source-conflict.json'],
        fixed_integration_defects=['Oddělené úplné reference a účelové ukazatele','Právní alternativy změn a shoda deklarované EVP',
        'Otisky geometrie/ID shodné před a po JSON uložení','Ochrana historie odpovědí při starším PUT/restore',
        'Odmítnutí falešného přijetí přes obecný PUT','Stejná referenční preflight v workflow i skutečném výpočtu',
        'Neúplná část I se nevykazuje jako dokončená','Opraven nepravdivý claim annex_d_implemented=true']+
        (['Samostatná D.2 větev s předchozím sousedním povrchem, preflightem a odděleným účetním auditem'] if production else []),
        source_extraction_by_ai_tested=False,fresh_native_vendor_run_this_iteration=native['completed'],
        normative_acceptance=False,complete_unsigned_penb=False,can_issue=False,source_sha256=source,
        required_external_help=[
            'Zpřístupnit oprávněné plné znění ČSN EN ISO 13789:2019 (507363), které sponzorovaný portál po přihlášení nenabízí.',
            'Získat autoritativní upřesnění původních operandů šesti ISO zkoušek a rozporných rovnic cyklování; samotné nové přihlášení ani údaje domu tuto mezeru neodstraní.',
            'Pro ověřený elektronický import získat aktuální ENEX kontrakt/XSD a autorizovanou testovací cestu specialisty.'
        ])
    (OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    web=ROOT/'web/verification/penb-delivery-2026-10-25';web.mkdir(parents=True,exist_ok=True)
    for name in ['report.pdf','result.json','protocol-data.json']:
        shutil.copy2(tested/'plugin-e2e-final'/name,web/name)
    for name in ['verification.json','issues.json']:shutil.copy2(OUT/name,web/name)
    shutil.copy2(OUT/'external-questions.json',web/'external-questions.json')
    shutil.copy2(OUT/'pipeline/enex-native-field-map.json',web/'enex-field-map.json')
    shutil.copy2(OUT/'windows/native-clean-completed.png',web/'energie-completed.png')
    status_labels={'open':'Otevřené','partial':'Částečně hotové',
        'implemented_pending_normative_vendor_acceptance':'Implementováno; zbývá normová a nezávislá přejímka',
        'implemented_and_software_verified':'Implementováno a softwarově ověřeno'}
    rows=''.join('<tr><td>'+html.escape(r['id'])+'</td><td>'+html.escape(status_labels[r['status']])+'</td><td>'+html.escape(r['problem'])+'</td><td>'+html.escape(r['proposed_resolution'])+'</td></tr>' for r in issues['issues'])
    fixes=''.join('<li>'+html.escape(t)+'</li>' for t in report['fixed_integration_defects'])
    cooperation=''.join('<li>'+html.escape(t)+'</li>' for t in report['required_external_help'])
    body=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><title>PENB · implementace a ověření25.10.2026</title>
<style>body{{font:16px/1.6 system-ui;max-width:1140px;margin:40px auto;padding:0 24px;color:#173e35;background:#f6f5ef}}h1{{line-height:1.2}}.notice{{background:#fff0cf;border-left:5px solid #b16d1c;padding:18px}}a{{color:#145f57}}table{{border-collapse:collapse;width:100%;background:white;font-size:14px}}td,th{{padding:12px;text-align:left;border-bottom:1px solid #ccd5cc;vertical-align:top}}code{{overflow-wrap:anywhere}}.stats{{display:flex;gap:24px;flex-wrap:wrap;margin:20px 0}}.stats div{{background:white;padding:16px;border-radius:8px}}small{{color:#52665f}}</style>
<h1>PENB · ověřená implementační etapa</h1><p>25. 10. 2026 · plugin RE:BUILD {plugin['version']}</p>
<p class="notice"><strong>Úplný ověřený PENB není dokončený.</strong> Software má funkční průchod do nepodepsaného pracovního PDF; níže jsou konkrétní zbývající normové a implementační překážky.</p>
<div class="stats"><div><b>{len(cases)}</b> softwarových testů · 0 selhání</div><div><b>{len(plugin['receipts'])}</b> skutečných volání instalovaného MCP</div><div><b>5 × 8 760</b> hodin · 3 zóny · shodné zopakování z exportu</div></div>
<p><a href="report.pdf">Pracovní PDF</a> · <a href="verification.json">Úplné ověření JSON</a> · <a href="issues.json">Problémy a řešení</a> · <a href="protocol-data.json">Data protokolu</a> · <a href="external-questions.json">Konkrétní technické dotazy</a> · <a href="enex-field-map.json">Mapa nativního XML</a></p>
<h2>Co se skutečně změnilo</h2><ul>{fixes}</ul>
<h2>Výpočtové závěry</h2><p>Šest ISO případů má 52&nbsp;560 přepočtených hodin a shodu s nezávislou implementací, ale 315 z 340 původních popisných rozdílů vůči tištěným tabulkám zůstává; tolerance ani cíle se nezměnily.</p>
<p>U suterénu je doložená správná numerická eliminace deklarované odporové sítě, zatímco mapování virtuální hranice mezi normami a shoda s DEKSOFTem zůstávají otevřené. Starší iterátor příček řeší současnou soustavu; nová samostatná větev D.2 používá sousední povrch z předchozí hodiny a výslovně vykazuje zpožděné hraniční toky a akumulaci lokálních kopií.</p>
<p>Samostatné roční reference jsou implementované a přehratelné; jejich úplná česká konvence a nová nezávislá přejímka tím nejsou potvrzené. DEKSOFT dokončil nové odeslání nezměněného kontrolního suterénu a stáhl se nový export, ale vrátil původní ID 1007716 a všech 66 hodinových sloupců je shodných s archivem, takže nový běh solveru není potvrzený.</p>
<p>Kontrolní suterén: náš výpočet {vendor['comparison']['own_heating_kwh']:.2f} kWh proti DEKSOFTu {vendor['comparison']['native_heating_kwh']:.2f} kWh; rozdíl {vendor['comparison']['annual_difference_kwh']:.2f} kWh zůstává. Srovnání neprokazuje shodu skrytých okrajových stavů zeminy.</p>
<p>Produkční větev zpožděných příček prošla {production['fresh_tests']['tests'] if production else 0} cílenými zkouškami a je také v novém instalovaném MCP průchodu včetně obou referencí, PDF a úplného replay. Její podporovaný rozsah a odmítnuté kombinace vrací přímo API. Zkouška 940 nemá mezizónovou příčku, takže touto změnou její rozdíl nelze vyřešit.</p>
<p>Energie tentokrát úspěšně dokončila nový nativní výpočet za 5 min 42 s a export obsahuje tři úplné řady po 8 760 hodinách. V dílčím přepočtu soustav z její potřeby tepla se plynové účinnosti, TV a pomocná elektřina shodují v přesnosti CSV, kromě poslední hodiny plynu, kde export opakuje první hodinovou spotřebu při jiné tepelné potřebě; roční rozdíl je pod 0,02 kWh. Tento podmíněný test neověřuje náš tepelný solver.</p>
<p>Nový test Energie má jinou nadzemní geometrii a zisky než izolovaný suterén DEKSOFTu, proto se jejich roční potřeby nesmějí považovat za shodu či odchylku na totožných vstupech. Třináct stacionárních kontrol zeminy souhlasí; úplná třístranná dynamická přejímka zůstává otevřená. První neúspěšný běh je zachovaný a možná kolize souborů není prokázanou příčinou.</p>
<p><a href="energie-completed.png">Důkaz dokončení nového nativního běhu Energie</a>; jeho zděděný starý PDF průkaz se za nový výstup nepovažuje.</p>
<p>Další ověření pokrylo čtyři roční systémové dvojice skutečnost/reference pro přímotopy a společný plynový kotel s TV a zásobníkem; jde o systémové průchody, nikoli nové úplné tepelné modely budov. Fyzikální prototyp vodního chlazení zůstává oddělený od normově ověřených metod.</p>
<h2>Co vyžaduje vnější podklad nebo součinnost</h2><ul>{cooperation}</ul>
<h2>Přehled položek a dalšího řešení</h2><table><thead><tr><th>ID</th><th>Stav</th><th>Problém</th><th>Jak jej vyřešit</th></tr></thead><tbody>{rows}</tbody></table>
<p><small>Ověření surových PDF je jen dílčí numerická extrakce, nikoli ověřená AI modelace od podkladů. Historické normové cíle jsou z aktuální přejímky vyřazené a jejich seznam je zachovaný v regression-final/selection.json. Prázdný podpis specialisty nenahrazuje přejímku enginu.</small></p></html>'''
    (web/'index.html').write_text(body)
    (OUT/'verification.html').write_text(body)
    files={str(p.relative_to(ROOT)):sha(p) for p in [OUT/'verification.json',OUT/'issues.json',web/'index.html',web/'report.pdf']}
    (OUT/'delivery-manifest.json').write_text(json.dumps(dict(files=files,source_sha256=source),ensure_ascii=False,indent=2)+'\n')
    plan=load(ROOT/'docs/penb-delivery-plan.json');plan['status']='implementation_in_progress_verified_partial_release'
    plan['latest_evidence']='artifacts/penb-delivery-2026-10-25/verification.json'
    plan['plugin_version']=plugin['version']
    for milestone in plan['milestones']:
        milestone['status']='implementation_in_progress'
        milestone['complete']=False
        milestone['latest_evidence']=plan['latest_evidence']
    (ROOT/'docs/penb-delivery-plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(status=report['status'],software_tests=len(cases),plugin=plugin['version'],report=str(web/'index.html')),ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',choices=['d2-release'])
    args=parser.parse_args();publish(args.stage)
