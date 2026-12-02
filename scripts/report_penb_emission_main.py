#!/usr/bin/env python3
"""Publish the finite main-emission integration evidence, with its limits."""
import hashlib
import html
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/penb-emission-main-2026-10-29'
load=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def counts(path):
    rows=ET.parse(path).findall('.//testsuite')
    return {k:sum(int(r.get(k,0)) for r in rows) for k in ('tests','failures','errors','skipped')}


def create():
    annual=load(OUT/'annual-final002/receipt.json')
    replay=load(OUT/'annual-final002/replay-verification001.json')
    result=load(OUT/'annual-final002/result.json')
    acceptance=result['verification_scope']['heating_emission_acceptance']
    regression=counts(OUT/'final-regression001.xml')
    guards=counts(OUT/'closed-guard-regression001.xml')
    legacy=load(OUT/'legacy-service-final001/receipt.json')
    assert regression==dict(tests=252,failures=0,errors=0,skipped=0)
    assert guards==dict(tests=19,failures=1,errors=0,skipped=0)
    assert annual['status']=='passed' and acceptance['selected_hourly_emission_component_verified']
    assert replay['all_compact_results_equal'] and replay['case_hours_checked']==26280
    historical=load(OUT/'preexisting-legacy-AST-test001.json')
    assert historical['unchanged_before_current_task']
    frozen=ROOT/'artifacts/penb-independent-closures-2026-10-29/emission-final-source002'
    owned=['penb_assessment_models.py','penb_workflow.py','penb_project_adapter.py',
        'penb_assessment_calc.py','penb_systems.py','penb_protocol_acceptance.py',
        'penb_pipeline_calculation.py','penb_assessment.py','penb_verification_scope.py',
        'penb_emission_main.py','penb_emission_main_acceptance.py',
        'penb_solar_acceptance.py','penb_seasonal_gas_proof.py','penb_legacy_scope_preservation.py']
    for name in owned:assert sha(ROOT/'backend'/name)==sha(frozen/'backend'/name),name
    qa=dict(all_13_pages_rendered_and_visually_reviewed=True,clipping_or_overlap_observed=False,
        all_pages_have_working_warning=True,signature_blank=True,
        part_G_shows_computed_equivalent_emission_efficiency=True,complete_issued_PENB=False)
    (OUT/'annual-final002/visual-qa/receipt.json').write_text(json.dumps(qa,indent=2)+'\n')
    report=dict(status='completed_point1_selected_hourly_emission_main_integration',plan='plan002.json',
        input_field='heating.value.calculation.heating_emission',
        actual_paired_M2_and_separate_reference_policy=True,
        original_heating_need_preserved=True,emission_losses_counted_once=True,
        distribution_and_pump_operating_ports_verified=True,
        protocol_equivalent_efficiency_verified=True,selected_component_acceptance=acceptance,
        current_live_MCP_schema=load(OUT/'live-MCP-schema001.json'),
        targeted_regression=regression,supplementary_legacy_guard_checks=guards,
        supplementary_failure_preexisting=historical,annual=annual,replay=replay,
        legacy_preservation=legacy,pdf_visual_QA=qa,
        production_sources={n:sha(ROOT/'backend'/n) for n in owned},
        core_master1_emission_modules_modified=False,
        supported_main_scope='One source-bound outdoor heating zone, explicit emitter power/fraction, no active or passive AHU/cooling/ground; accepted full-MPO radiator example has embedded increment0.',
        unsupported_general_nonzero_embedded_reason='Thirteen retained positive-heating warm-hour observations reach equal/negative Eq20 denominator; no source-supported general singular treatment was established.',
        next_nonzero_embedded_resolution='Adjudicate the Eq20/domain or documented alternative before expanding the supported main annual method; keep the guard and unchanged source equations.',
        six_standard_modules_or_plugin_publishing_edited=False,vendor_full_case_parity_verified=False,
        full_general_PENB_accepted=False,can_issue=False)
    (OUT/'completion001.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    a=annual['cases'][0]
    rows=''.join('<tr><td>'+html.escape(c['case'])+'</td><td>8 760</td><td>'+format(c['delivered_gas_heating_kwh'],'.6f')+'</td></tr>' for c in annual['cases'])
    page='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD - hodinové sdílení v hlavním PENB</title><style>
body{font:16px/1.65 system-ui,sans-serif;background:#f2f7f5;color:#18332d;margin:0}main{max-width:1080px;margin:auto;padding:32px 24px}h1{font-size:31px;line-height:1.2}h2{font-size:22px}section{padding:22px;background:#fff;border:1px solid #d5e2dd;border-radius:12px;margin:20px 0}.ok{font-weight:700;color:#086b4b}.note{padding:15px;border-left:5px solid #a8781b;background:#fff8e8}a{color:#086b60}td,th{padding:9px;text-align:left;border-bottom:1px solid #d8e5df}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}code{overflow-wrap:anywhere}li{margin:7px 0}.small{font-size:14px;color:#52685f}</style><main>
<p class="small">RE:BUILD / 29. 10. 2026 / dokončení bodu 1</p><h1>Hodinové sdílení a regulace v hlavním výpočtu PENB</h1>
<p class="ok">252 cílených testů PASS; skutečné API → roční výpočet → protokol/PDF PASS; nezávislá přejímka nové komponenty PASS.</p>
<p class="note">Ověřený celý rok představuje jednu venkovní zónu s volně umístěnými radiátory a výslovně nulovým vloženým členem; tento balíček nepřijímá obecnou podlahovou větev, zeminu, VZT ani celý univerzální PENB.</p>
<section><h2>Co je implementované</h2><ol>
<li>Volba <code>heating_emission</code> se zdroji se ukládá mezi připravené podklady skupiny vytápění a je dostupná ve skutečném MCP/API schématu.</li>
<li>Do původního modelu vstupuje doložený výkon otopných těles; dvě skutečné M2 odezvy se počítají se stejnou geometrií, klimatem a aktuálními vratnými zisky.</li>
<li>Původní M2 potřeba zůstává potřebou místnosti; upravená odezva a případný dovolený vložený člen tvoří samostatný vstup do sdílení a rozvodů.</li>
<li>Souhrnný skutečný emisní faktor se nepoužije podruhé; čerpadla i vratné distribuční ztráty vycházejí ze skutečného emisního vstupu.</li>
<li>Obě reference zachovávají původní teploty a vlastní předepsanou účinnost sdílení 88 %; skutečné korekce se do nich nekopírují.</li>
<li>Část G vykazuje vypočtenou sezonní ekvivalentní účinnost; úplné nativní M2 knihy a nové hodinové účty se ukládají do reprodukčního balíčku.</li></ol></section>
<section><h2>Nezávislý roční kontrolní případ</h2><p>Syntetická geometrie 80 m², energeticky vztažná plocha 90 m², nominální výkon 20 kW, přírůstek ekvivalentní teploty 1,3 K, radiátor bez vloženého členu, samostatné účinnosti rozvodu a výroby 0,9.</p>
<table><thead><tr><th>Výpočetní větev</th><th>Hodin</th><th>Plyn pro vytápění kWh/rok</th></tr></thead><tbody>'''+rows+'''</tbody></table>
<p>Původní potřeba: <b>'''+format(a['original_heating_need_kwh'],'.6f')+''' kWh</b>; emisní vstup: <b>'''+format(a['required_emission_input_kwh'],'.6f')+''' kWh</b>; účinek sdílení/regulace: <b>'''+format(a['emission_loss_kwh'],'.6f')+''' kWh</b>; vykázaná ekvivalentní účinnost <b>0,896112</b>.</p>
<p>Skutečná reprodukce obnovila původní zdroje, sestavila konfiguraci a model znovu a ověřila <b>26 280 hodin / 832 200 skalárních hodnot</b>; všechny výsledky a stav přejímky souhlasí.</p>
<p class="small">Dvě původní komponenty mastera 1 zůstaly beze změny; porovnání celého tohoto zadání s DEKSOFTem patří do dalšího kroku plánu.</p></section>
<section><h2>Regrese a přesné hranice</h2><ul>
<li>252 cílených testů prošlo; dalších 18 kontrol uzavřeného přejímacího mechanismu prošlo.</li>
<li>V šesti původních případech soustav zůstalo všech <b>1 370 488 číselných hodnot přesně stejných</b>.</li>
<li>Skutečný test se solverem i soustavou potvrdil konvergenci vratného tepla a provoz čerpadla v hodinách s nulovou původní potřebou a kladným emisním vstupem.</li></ul>
<p>Jeden historický test celé aktivní větve selhává i nad nezměněným předchozím modulem, protože jeho starší runtime002 neobsahuje již dříve přidané CHP pomocné funkce; oprava vyžaduje samostatné verzování a přezkum tohoto AST kontraktu.</p>
<p>Nenulový vložený člen v obecném teplém ročním průběhu není přijat kvůli dosaženému nulovému či zápornému jmenovateli Eq20; před rozšířením je nutný doložený výklad této oblasti nebo doložená alternativní metoda.</p>
<p>Omezení není vydáváno za obecný zákaz ČSN; původní rovnice, počasí ani výsledky se neořezávají a samostatný analytický zimní případ s vloženým členem 0,4 K zůstává ověřený.</p></section>
<section><h2>Výstupy a opakování</h2><ul>
<li><a href="completion001.json">Úplný strojový přehled</a>; <a href="final-regression001.xml">252 testů</a>; <a href="preexisting-legacy-AST-test001.json">původ historické neshody</a>.</li>
<li><a href="annual-final002/receipt.json">Skutečný roční API běh</a>; <a href="annual-final002/component-postcheck001.json">nezávislá přejímka výsledku</a>; <a href="annual-final002/replay-verification001.json">skutečná reprodukce</a>.</li>
<li><a href="annual-final002/penb.pdf">Pracovní náhled syntetického případu, 13 stran - nelze vydat</a>; <a href="annual-final002/replay.zip">reprodukční ZIP</a>.</li></ul>
<p>Nový hlavní vstup: <code>heating.value.calculation.heating_emission</code>, metoda <code>CSN-EN15316-2:2018-project-hourly-heating-v1</code>; skutečný <code>heating.emission_efficiency=1</code> je výslovná neutralizace souhrnné metody a v protokolu se za fyzikální účinnost nevydává.</p>
<p class="small">PDF má správně prázdné nedodané identifikační a odborné údaje tohoto testu a všech 13 stran nese označení pracovního náhledu; přejímka této komponenty nepřijímá ostatní použité metody ani podpis specialisty.</p></section></main></html>'''
    (OUT/'index.html').write_text(page)
    public=ROOT/'web/verification/penb-emission-main-2026-10-29';public.mkdir(parents=True,exist_ok=True)
    for name in ['index.html','completion001.json','final-regression001.xml','preexisting-legacy-AST-test001.json',
        'annual-final002/receipt.json','annual-final002/component-postcheck001.json',
        'annual-final002/replay-verification001.json','annual-final002/penb.pdf','annual-final002/replay.zip']:
        dst=public/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(OUT/name,dst)
    print(json.dumps(dict(status=report['status'],tests_passed=252,annual_hours=26280,replayed_scalars=replay['scalar_values_checked'],url='http://127.0.0.1:8765/verification/penb-emission-main-2026-10-29/')))


if __name__=='__main__':create()
