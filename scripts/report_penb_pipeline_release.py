"""Publish bounded, evidence-derived results; never infer universal acceptance."""
import argparse,hashlib,html,json,shutil,sys,xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(run):
    base=ROOT/'artifacts/penb-pipeline-2026-10-28'
    assert run.parent==base and run.is_dir()
    complete=read(run/'completion.json');replay=read(run/'replay.stdout.json')
    result=read(run/'result.json');ready=read(run/'pipeline-readiness.json')
    assert complete['passed']==complete['checks'] and complete['source_to_PDF_and_hourly_replay_passed']
    assert ready['can_generate_complete_unsigned_penb'] and ready['rendered_current_template_verified']
    assert not ready['can_issue'] and not any(result['protocol']['signature_block'].values())
    frozen=read(run/'backend-freeze.json')
    assert all(sha(ROOT/name)==digest for name,digest in frozen.items()),'Release differs from final E2E engine'
    reports=read(base/'tests-summary001.json')['input_reports']+[
        'artifacts/penb-pipeline-2026-10-28/document-operands-tests001.xml',
        'artifacts/penb-pipeline-2026-10-28/final-pipeline-regression004.xml',
        'artifacts/penb-pipeline-2026-10-28/output/current-template/document-tests.xml',
        'artifacts/penb-pipeline-2026-10-28/output/final006-qa/caption-fix-document-tests.xml',
        'artifacts/penb-pipeline-2026-10-28/output/final008-qa/hash-width-document-tests.xml']
    tests={};report_rows=[]
    for name in dict.fromkeys(reports):
        path=ROOT/name;tree=ET.parse(path);cases=list(tree.iter('testcase'))
        assert cases and not any(c.find('failure') is not None or c.find('error') is not None for c in cases),name
        for case in cases:
            if case.find('skipped') is None:tests[(case.get('classname'),case.get('name'))]=name
        report_rows.append(dict(path=name,sha256=sha(path),test_cases=len(cases)))
    test_summary=dict(unique_passing_tests=len(tests),deduplicated_by='classname and testcase name',
        reports=report_rows,test_counts_do_not_establish_universal_normative_coverage=True)
    (base/'tests-summary-final.json').write_text(json.dumps(test_summary,ensure_ascii=False,indent=2)+'\n')
    steps=[
        ('Rozsah a matice schopností','Implementováno','Každý výpočet přiznává použitou metodu a nepodporované kombinace; celosvětová ani úplná ekvivalence DEKSOFTu se nedeklaruje.'),
        ('Rozdělení práce','Ověřeno','Oddělené vlastnictví souborů a otisky osmi uzavřených původních výpočtových modulů zůstaly zachovány.'),
        ('Vratné teplo soustav','Ověřeno ve vybraném rozsahu','Přejímka reprodukuje oprávněnou transformaci hodinových zisků a odmítne změnu nesouvisejících fyzikálních vstupů.'),
        ('Roční propojení soustav','Částečné pokrytí','Přibyla zdrojově vázaná jednozónová větev chlazení; aktivní VZT, vlhkost a libovolné vícezónové soustavy nejsou dokončené.'),
        ('Nově dodané normové metody','Vybrané komponenty','Doplněny zvolené rovnice CHP, síťových ukazatelů a chlazení; CHP nemá úplné roční přidělení elektřiny a tepla do budovy.'),
        ('Právní účel a reference','Implementováno s vymezenou účinností','Samostatné právní režimy určují požadavkovou referenci a nezaměňují ji s klasifikační referencí.'),
        ('Podklad až použitý operand','Ověřeno v E2E','Obnovené originály z archivu znovu vytvoří stejnou konfiguraci i fyzikální vstupy; nepřenesené údaje blokují výpočet.'),
        ('Společný soubor opatření','Implementováno a přezkoušeno','Výslovné změny se přepočítají společně s vlastními referencemi; K4 má zdrojové posouzení na stavu po K1–3.'),
        ('Nezávislé výpočetní ověření','Vymezené přejímky','Dílčí normové svědky a čerstvé přejímky použitých metod nenahrazují dosud nedokončené všeobecné normové pokrytí.'),
        ('Předepsaný výstup PENB','Ověřeno pro tento příklad','Grafika a části A–K prošly kontrolou aktuální předlohy, hodnot, tabulek a vykreslených stránek; podpis zůstal prázdný.'),
        ('E2E a komerční porovnání','E2E prošlo; úplné srovnání zbývá','Syntetický úplný průchod i opakovaný hodinový přepočet prošly; nový stejný celý případ v obou komerčních programech zatím chybí.'),
        ('API, web a plugin','Nasazeno a ověřeno','Čtyři MCP operace, devět živých kroků, klientský PDF, příloha a soukromý reprodukční ZIP mají samostatné ověřitelné výstupy.')]
    remaining=[
        dict(id='active_AHU',reason='Chybí hlavní roční propojení aktivní VZT a vlhkosti s teplotním modelem a jediné účelové účtování.',resolution='Připojit kapacitně omezené porty AHU do hodinové iterace a samostatně ověřit skutečný i oba referenční případy.'),
        dict(id='CHP_annual',reason='Implementované komponenty CHP zatím nepokrývají roční řízení a přidělení paliva, tepla, elektřiny a exportu.',resolution='Doplnit fyzikální roční dispečink a nezávislé palivové, elektrické a tepelné bilanční svědky.'),
        dict(id='cooling_combinations',reason='Nová hlavní větev chlazení má vymezený rozsah jedné přímo obsluhované místnosti.',resolution='Každé další zapojení, více místností nebo AHU přijmout samostatným kontraktem, alokací a tepelnou vazbou.'),
        dict(id='other_used_combinations',reason='Bezokenní příklad neověřuje všechny kombinace oken, stínění, tepelných kapacit, referencí a zásobníků.',resolution='Zachovat již doložené vybrané větve a další kombinace přidávat pouze po samostatném ověření konkrétních použitých metod.'),
        dict(id='vendors',reason='Pro tento finální syntetický model není nový úplný číselný výstup ze shodného zadání DEKSOFTu a Energie.',resolution='Dokončit přesný přenos profilů, soustav, klimatu a ostatních vstupů a zachovat nativní výsledky obou programů.'),
        dict(id='public_case',reason='Veřejný skutečný případ je připraven k příjmu, ale není tímto syntetickým E2E vypočten ani ověřen.',resolution='Vyřešit doložené rozdíly verzí veřejné dokumentace a zpracovat celý konkrétní případ stejným postupem.'),
        dict(id='ENEX',reason='Oficiální XSD, číselníky a autorizovaný import jsou uživatelem odložené TODO.',resolution='Po zpřístupnění oficiální specifikace doplnit validační a skutečný importní test bez změny místního výpočtu.')]
    installed=read(base/'installed-mcp-proof-final.json')
    engine=base/('runtime'+run.name.removeprefix('e2e'))/'engine.zip'
    qa_path=base/'output'/('final'+run.name.removeprefix('e2e')+'-qa')/'verification.json'
    qa=read(qa_path)
    assert qa['status']=='passed' and qa['client_pdf']['sha256']==sha(run/'penb.pdf')
    review_path=base/'chp-district'/('final'+run.name.removeprefix('e2e')+'-acceptance.json')
    summary=dict(version='penb-pipeline-delivery-evidence-1',run=run.name,
        implemented_supported_pipeline=True,universal_DEKSOFT_equivalence=False,all_plan_scopes_complete=False,
        synthetic=True,real_property=False,source_to_unsigned_document=True,can_issue=False,
        checks=complete['checks'],passed=complete['passed'],PDF_pages=complete['PDF_pages'],
        PDF_sha256=sha(run/'penb.pdf'),implementation_sha256=result['implementation_sha256'],
        replay=replay,tests=test_summary,installed_plugin=installed,
        exact_backend_archive=dict(path=str(engine),sha256=sha(engine),
            external_workspace_reference_corpus_required=True,standalone_portable_installation_verified=False),
        independent_visual_review=dict(path=str(qa_path),sha256=sha(qa_path),status=qa['status'],
            client_pages=qa['client_pdf']['pages']),
        independent_saved_data_audit=(dict(path=str(review_path),sha256=sha(review_path)) if review_path.exists() else None),
        plan=[dict(id=i,title=t,status=s,detail=d) for i,(t,s,d) in enumerate(steps,1)],
        remaining=remaining,closed_original_modules=read(base/'closed-calculations-preservation-final.json'),
        official_template=ready['document_contract']['current_template_source'],
        source_intake_boundary='Agent extracts and reviews supplied evidence; uploading arbitrary documents alone does not fabricate a verified thermal model.',
        evidence={n:dict(path=str(run/n),sha256=sha(run/n)) for n in ['completion.json','checks.json','pipeline-readiness.json','replay.stdout.json','penb.pdf','calculation-annex.pdf','replay.zip']},
        historical_attempts_preserved=True)
    (base/'implementation-result-final.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    web=ROOT/'web/verification/penb-pipeline-2026-10-28';web.mkdir(parents=True,exist_ok=True)
    for name in ['penb.pdf','calculation-annex.pdf','replay.zip','completion.json']:
        shutil.copy2(run/name,web/name)
    shutil.copy2(base/'implementation-result-final.json',web/'summary.json')
    esc=html.escape
    rows=''.join(f'<tr><td>{i}</td><td>{esc(t)}</td><td>{esc(s)}</td><td>{esc(d)}</td></tr>' for i,(t,s,d) in enumerate(steps,1))
    open_rows=''.join(f'<li><strong>{esc(r["reason"])}</strong><p>{esc(r["resolution"])}</p></li>' for r in remaining)
    document=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RE:BUILD · průchod od podkladů po PENB</title><style>body{{font:16px/1.55 system-ui;color:#24343b;max-width:1120px;margin:38px auto;padding:0 22px;background:#f8faf9}}h1{{line-height:1.2}}.card{{background:white;border:1px solid #dce5e1;border-radius:12px;padding:20px;margin:20px 0}}a{{color:#126654}}nav{{display:flex;gap:18px;flex-wrap:wrap}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:11px;border-bottom:1px solid #dde4e1;text-align:left;vertical-align:top}}.tag{{color:#126654;font-weight:650}}code{{overflow-wrap:anywhere}}li{{margin:14px 0}}li p{{margin:4px 0}}small{{color:#566b66}}@media(max-width:700px){{table{{display:block;overflow-x:auto}}}}</style>
<small>Ověřený stav 28. 10. 2026 · {esc(run.name)} · plugin {esc(installed['installed_version'])}</small>
<h1>Od podkladů po nepodepsaný PENB</h1>
<p class="tag">{complete['passed']}/{complete['checks']} E2E kontrol · {complete['PDF_pages']} stran · {len(tests)} různých regresních testů</p>
<div class="card"><p><strong>Funguje celý průchod pro doložený podporovaný případ.</strong> Tento příklad je výslovně syntetický: jedna zóna, zemina, plynové vytápění a TV, pasivní suchá VZT, osvětlení a společný soubor opatření; neobsahuje okna, chlazení ani FVE.</p>
<p>Jde o nepodepsaný kontrolovatelný výstup pro odborné převzetí, nikoli vydaný průkaz nebo důkaz univerzální ekvivalence DEKSOFTu a Energie.</p>
<nav><a href="penb.pdf">Ukázkový nepodepsaný PENB</a><a href="calculation-annex.pdf">Výpočtová příloha</a><a href="replay.zip">Reprodukční ZIP</a><a href="summary.json">Strojový přehled důkazů</a></nav></div>
<div class="card"><h2>Co ověření skutečně provedlo</h2><p>Nahrání originálů přes HTTP → záznam zdrojových údajů → přesná konfigurace → geometrický překlad → skutečný případ a dvě reference → společná opatření s vlastními referencemi → čerstvé kontroly metod → předepsaný PDF → nový přepočet z uložených originálů.</p>
<p>Opakování porovnalo {replay['case_hours_checked']:,} případových hodin, {replay['scalar_values_checked']:,} skalárních hodnot a všech {replay['files_verified']} souborů manifestu. Shoda replay potvrzuje reprodukovatelnost, nikoli sama normovou správnost.</p>
<p>Výsledek původního testovacího návrhu nesplňuje všechny požadavky novostavby; dokument to uvádí. Úplnost průkazu a splnění požadavků budovou jsou dvě různé kontroly.</p>
<p>Aktuální obsah a uspořádání byly kontrolovány proti <a href="https://e-sbirka.gov.cz/sb/2020/264">oficiální příloze 4 vyhlášky 264/2020</a>; pixelově totožná kopie úřední předlohy se netvrdí.</p></div>
<div class="card"><h2>Stav schválených kroků</h2><table><thead><tr><th>Krok</th><th>Oblast</th><th>Stav</th><th>Rozsah ověření</th></tr></thead><tbody>{rows}</tbody></table></div>
<div class="card"><h2>Co ještě není uzavřené a jak pokračovat</h2><ul>{open_rows}</ul><p>Přenos připraveného zadání do DEKSOFTu od druhého agenta je samostatný pilot: uložení a zpětné čtení geometrie nepokrývá celý komerční výpočet.</p></div>
<div class="card"><h2>Použití v aplikaci a pluginu</h2><p>V projektu otevřete PENB → Od podkladů po PENB; agent přes živé schéma připraví účel, doplní zdrojové údaje, projde náhled, spustí výpočet a předá soubory. UI odděluje chybějící podklady od nepodporovaných metod a chybějícího obsahu dokumentu.</p><p>API začíná <code>/api/penb/pipeline/schema</code>; MCP publikuje <code>get_penb_pipeline_schema</code>, <code>get_penb_pipeline</code>, <code>preview_penb_pipeline</code> a <code>run_penb_pipeline</code>.</p><p>Identita a podpis specialisty i evidence ENEX zůstávají prázdné. Reprodukční balíček skutečné budovy obsahuje soukromé originály a nepatří na veřejné úložiště.</p></div>
<small>PDF SHA256 <code>{sha(run/'penb.pdf')}</code><br>Implementace <code>{result['implementation_sha256']}</code><br>Původní neúspěšné vývojové pokusy jsou zachované; žádná historická normová odchylka nebyla přepsána na PASS.</small></html>'''
    (web/'index.html').write_text(document)
    shutil.copy2(web/'index.html',base/'verification.html')
    print(json.dumps(dict(run=run.name,unique_passing_tests=len(tests),E2E_checks=complete['checks'],
        report=str(web/'index.html'),supported_pipeline=True,universal_DEKSOFT_equivalence=False),ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('run',type=Path);a=p.parse_args();generate(a.run.resolve())
