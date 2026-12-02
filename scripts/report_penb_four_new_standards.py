"""Build the bounded four-standard receipt; never run a solver or refresh a gate.

Run from the repository root: .venv/bin/python scripts/report_penb_four_new_standards.py
Original PDFs are read only for hash verification; no pages are copied.
"""
from datetime import datetime,timezone
import hashlib
from html import escape
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_standards_review as standards

OUT=ROOT/'artifacts/penb-four-new-standards-2026-10-28'
WEB=ROOT/'web/verification/penb-four-new-standards-2026-10-28'


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def load(path):return json.loads(Path(path).read_text())


def main():
    previous=load(OUT/'registry-existing-records001.json')
    assert all(standards.USER_PROVIDED_DOCUMENTS[k]==v for k,v in previous['user'].items())
    assert all(standards.REVIEWS[k]==v for k,v in previous['reviews'].items())
    supplied=load(OUT/'received-files002.json')
    source_checks=[dict(path=row['path'],sha256=row['sha256'],
        original_sha_unchanged=sha(row['path'])==row['sha256']) for row in supplied['files']]
    assert len(source_checks)==5 and all(r['original_sha_unchanged'] for r in source_checks)
    old_gate_path=ROOT/'artifacts/penb-thermal-store-2026-10-28/thermal-store-gate001.json'
    assert sha(old_gate_path)=='e0b761574ea2b28e940d97acfba8423ffbaeace930dbf1aeb6e79caa758a7a85'
    old_gate=load(old_gate_path)
    changed=[key for key,value in old_gate['source_manifest'].items() if sha(ROOT/key)!=value]
    expected_metadata={'backend/penb_standards_review.py'}
    earlier_unrelated=set(load(OUT/'preserved-handoff001.json')['mismatches'])
    concurrent=load(OUT/'concurrent-source-review002.json')['files']
    assert all(sha(ROOT/r['path'])==r['current_sha256'] for r in concurrent)
    reviewed_concurrent={r['path'] for r in concurrent}
    unexpected=set(changed)-expected_metadata-reviewed_concurrent
    assert not unexpected,('Previously accepted sources changed unexpectedly',sorted(unexpected))
    suite_path=OUT/'component-regression004.xml'
    tree=ET.parse(suite_path).getroot()
    suites=list(tree) if tree.tag=='testsuites' else [tree]
    counts={k:sum(int(s.get(k,0)) for s in suites) for k in ('tests','failures','errors','skipped')}
    assert counts==dict(tests=239,failures=0,errors=0,skipped=0),counts
    peer=load(OUT/'cooling/general/generation-peer-review002.json')
    # The independent reviewer freezes its own receipt; code hash must still occur there.
    assert sha(ROOT/'backend/penb_cooling_generation.py') in json.dumps(peer)
    chp_peer=load(OUT/'chp/CHP-independent-review.json')
    assert sha(ROOT/'backend/penb_chp.py') in json.dumps(chp_peer)
    assert not list(OUT.rglob('*.pdf')) and not list(OUT.rglob('*.png'))
    rows=[
        dict(number='514042',label='ČSN EN16798-9:2022',
            implemented='Hodinová metoda1: jedna vodní síť CONST/CONST nebo DX místnost/AHU, požadavek generátoru, skutečné rozdělení odebraného tepla.',
            equations='1–3,5,7–12',tests=47,
            pending='Metoda2, regulace ODA/LOAD, více sítí, akumulace a roční hlavní propojení.'),
        dict(number='515325',label='ČSN EN16798-13:2022',
            implemented='Jeden elektrický kompresor AIR_C_COND, jmenovitý EER EN14511, teplotní a kapacitní kontrola, externí regulace, přesný most do části9.',
            equations='4,5,8a,9a,14a,15–19,20c,25,28',tests=55,
            pending='Úplný prioritní regulátor, EN14825 částečné zatížení, absorpce/VRF, další odvody tepla, česká reference a roční hlavní propojení.'),
        dict(number='505872',label='ČSN EN15316-4-4:2018',
            implemented='Vybraný kogenerační komponent ze zkušebních bodů a předepsaného výkonu; palivo, hrubá/čistá elektřina, samostatná pomocná energie a vratné ztráty.',
            equations='2–4,11–19 při vymezených vstupních portech a nulovém standby tepelném výkonu',tests=22,
            pending='Čisté strany18/20, odvození chybějících výkonů/pomocných příkonů, plné řízení a hlavní účelové zaúčtování.'),
        dict(number='505873',label='ČSN EN15316-4-5:2018 + oprava2018',
            implemented='Síťový váhový ukazatel, samostatný exportní kredit, bilance rozvodů a podíl kogeneračního tepla se shodnou hranicí/obdobím.',
            equations='1,2,17,22; oprava nemění rovnice',tests=41,
            pending='Chybějící strany11/13/17, podrobná kogenerační alokace a samostatné ověření použitelného českého faktoru pro objekt.'),
    ]
    requests=[
        dict(standard='ČSN EN15316-4-4:2018',printed_pages=[18,20],priority='potřebné pro navazující metody',
            reason='Rovnicové stránky jsou v originálních snímcích proložené předchozí stránkou, proto prosím dodat čisté fotografie18 a20.'),
        dict(standard='ČSN EN15316-4-5:2018',printed_pages=[11,13,17],priority='17 pro podrobnou alokaci;11/13 pro úplnost',
            reason='Stránky11,13 a17 chybějí kvůli duplicitním snímkům jiných stran, proto prosím doplnit právě tyto tištěné stránky.'),
        dict(standard='ČSN EN16798-9:2022',printed_pages=[21],priority='pro podrobnou metodu2, neblokuje vybranou metodu1',
            reason='PDF obsahuje dvakrát tištěnou20 a postrádá21, kterou bude potřeba dodat pro podrobnou metodu2.'),
    ]
    changed_metadata=next(key for key in changed if key in expected_metadata)
    methods={p:sha(ROOT/p) for p in [
        'backend/penb_cooling_network.py','backend/penb_cooling_generation.py',
        'backend/penb_chp.py','backend/penb_district.py','backend/penb_standards_review.py',
        'tests/test_penb_cooling_network.py','tests/test_penb_cooling_generation.py',
        'tests/test_penb_chp.py','tests/test_penb_district.py','tests/test_penb_four_new_standards.py',
        'tests/test_penb_standards_review.py','scripts/report_penb_four_new_standards.py']}
    summary=dict(schema='four-new-standards-selected-component-handoff/v1',
        created_utc=datetime.now(timezone.utc).isoformat(),
        status='readable_selected_components_implemented_and_checked; not_whole_PENB',
        methods=rows,source_checks=source_checks,source_registry_records_added=['514042','515325','505872','505873','506228'],
        previous_registry_records_preserved=True,source_files=methods,
        tests=dict(**counts,new_component_tests=165,source_metadata_tests=15,
            old_A25_A26_regression_tests=59,junit_path=str(suite_path.relative_to(ROOT)),junit_sha256=sha(suite_path)),
        independent_reviews=['root-network-district-review001.json','cooling/general/generation-peer-review001.json',
            'cooling/general/generation-peer-review002.json','chp/CHP-independent-review.json'],
        raw_failed_attempts_retained=['cooling/generation/tests001.xml','registry-baseline001.xml'],
        failures_resolved=['Metamorphic test assignment8 exceeded hot-air capacity7.67; valid comparison assignment6 used, immutable witness targets unchanged.',
            'Pre-existing registry test still expected supplied storage522970 to be deferred; changed to source-selected without method approval.',
            'Independent CHP reviewer found nonfinite consistency ratio; explicit finite guard and mutation regression added.',
            'Independent cooling reviewer found inactive winter hours evaluated active product limits; explicit zero/zero controls-only route added.'],
        source_quality_requests=requests,
        preserved_gate=dict(path=str(old_gate_path.relative_to(ROOT)),sha256=sha(old_gate_path),unchanged=True,
            previous_source_count=len(old_gate['source_manifest']),changed_sources=changed,
            own_metadata_only_change=changed_metadata,preexisting_unrelated_changes=sorted(earlier_unrelated),
            reviewed_concurrent_changes=concurrent,
            unexplained_changes=sorted(unexpected),PENB_numeric_kernel_and_service_sources_preserved=True,
            whole_building_input_or_API_acceptance_refreshed=False,previous_acceptance_not_refreshed=True),
        execution=dict(new_component_annual_thermal_runs=0,old_cooling_regression_annual_synthetic_role_runs=3,
            whole_building_worker_runs=0,native_vendor_runs=0,PENB_PDF_generated=False,
            main_H_TV_C_posting_changed=False,plugin_release_or_install=False,whole_building_E2E_deferred_by_user=True),
        main_integration='Standalone typed components and exact -9/-13 interval bridge; new methods are not hooked into the main annual PENB worker.',
        full_standards_implementation_verified=False,full_czech_PENB_verified=False,can_issue=False)
    (OUT/'verification-summary005.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    WEB.mkdir(parents=True,exist_ok=True)
    (WEB/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    cards=''.join('<tr><td><strong>'+escape(r['label'])+'</strong><small>rovnice '+escape(r['equations'])+'</small></td><td>'+escape(r['implemented'])+'</td><td>'+str(r['tests'])+'</td><td>'+escape(r['pending'])+'</td></tr>' for r in rows)
    requests_html=''.join('<li><strong>'+escape(r['standard'])+'</strong>: '+escape(r['reason'])+' <small>'+escape(r['priority'])+'</small></li>' for r in requests)
    html='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD — dodané normy 28.10.2026</title><style>
body{font:16px/1.55 system-ui,sans-serif;color:#18302b;background:#f4f6f1;margin:0}main{max-width:1200px;margin:40px auto;padding:0 24px}h1{font-size:34px;line-height:1.15}h2{font-size:24px;margin-top:36px}.box{padding:18px 24px;border-radius:12px;background:white;margin:20px 0}.ok{border-left:5px solid #247c58}.scope{border-left:5px solid #b77818}small{display:block;color:#526860;margin-top:6px}table{width:100%;border-collapse:collapse;background:white}td,th{text-align:left;padding:16px;border-bottom:1px solid #d9e1d9;vertical-align:top}th{background:#e4ece4}a{color:#086650}li{margin:16px 0}.scroll{overflow:auto}code{word-break:break-word;font-size:14px}</style><main>
<p>RE:BUILD / přejímka dodaných zdrojů / 28. 10. 2026</p><h1>Čtyři nové normy a jedna oprava</h1>
<div class="box ok"><strong>239/239 vybraných testů prošlo.</strong><br>165 testů nových komponent,15 testů zdrojového registru a59 regresních testů původní citelné chladicí služby; navíc nezávislé číselné kontroly a přezkum druhým agentem.</div>
<div class="box scope"><strong>Stav: ověřené vymezené komponenty.</strong><br>Nové metody mají typované vstupy a síť chlazení je propojená s generátorem v přesném intervalu; hlavní roční výpočet PENB tyto nové větve zatím nepoužívá, a úplné PENB tím není přijaté.</div>
<h2>Co bylo skutečně implementováno</h2><div class="scroll"><table><thead><tr><th>Primární zdroj</th><th>Nový výpočet</th><th>Testy</th><th>Co je ještě oddělené</th></tr></thead><tbody>'''+cards+'''</tbody></table></div>
<h2>Co je potřeba doplnit ve snímcích</h2><p>Jde o čísla vytištěná na stránce normy, nikoli pořadí stránek v PDF; celé dokumenty není potřeba fotit znovu.</p><ul>'''+requests_html+'''</ul>
<h2>Jak proběhlo ověření</h2><p>Primární rovnice byly přečtené vizuálně z dodaných PDF; před kódem vznikly přesné racionální kontrolní výpočty, následovaly testy mezních podmínek, účelů a vazeb na stejný model, službu a hodinu.</p><p>Nezávislý přezkum opravil nečíselný poměr kogenerace a vypnuté zimní hodiny chlazení; původní neúspěšné pokusy zůstaly zachované.</p>
<h2>Zachování hotové práce a další zapojení</h2><p>Původní číselné metody včetně zeminy, plynu, FVE a tepelného zásobníku nebyly upravené; zdrojový registr dostal pět nových záznamů a všechny dosavadní záznamy zůstaly stejné.</p><p>Proběhly tři syntetické roční role původního chladicího regresního testu; úplný hlavní worker, nové přepočty DEKSOFT/Energie ani nový dokument PENB spuštěné nebyly, protože závěrečné celé budovy a vydání pluginu zůstávají odložené podle zadání.</p>
<p>Další implementace: doplnit nečitelné rovnice a chybějící stránky, dokončit zbývající regulaci a české referenční volby, připojit nové komponenty do jedné hodinové energetické knihy a teprve poté spustit odloženou přejímku celého PENB.</p>
<div class="box"><a href="verification.json">Úplný strojově čitelný protokol, hashe a důkazy</a><small>Originály PDF zůstaly beze změny; žádné stránky norem nejsou součástí aplikace ani pluginu.</small></div></main></html>'''
    (WEB/'index.html').write_text(html)
    print(json.dumps(dict(tests=counts,report=str(WEB/'index.html'),
        originals_unchanged=True,previous_numeric_sources_preserved=True,
        whole_PENB_verified=False),ensure_ascii=False))


if __name__=='__main__':main()
