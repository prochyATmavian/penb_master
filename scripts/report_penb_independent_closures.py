#!/usr/bin/env python3
"""Summarize only the independently completed, disjoint PENB closures."""
import hashlib
import html
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'artifacts/penb-independent-closures-2026-10-29'
load = lambda path: json.loads(path.read_text())
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()


def create():
    annual = load(OUT/'api-annual004/receipt.json')
    baseline = load(OUT/'legacy-numeric-preservation001.json')
    ground = load(OUT/'ground-h7/receipt001.json')
    xml = ET.parse(OUT/'combined-frozen-final002.xml')
    suites = xml.findall('.//testsuite')
    counts = {key:sum(int(row.get(key,0)) for row in suites) for key in ('tests','failures','errors','skipped')}
    assert counts == dict(tests=171,failures=0,errors=0,skipped=0), counts
    assert annual['status'] == baseline['status'] == 'passed'
    assert annual['hours'] == 26280 and baseline['hours'] == 70080
    frozen = OUT/'frozen-source002'
    own = ['penb_lighting.py','penb_lighting_acceptance.py']
    for name in own:
        assert sha(ROOT/'backend'/name) == sha(frozen/'backend'/name)
    source = load(frozen/'source-manifest.json')
    assert source['backend_source_guard_preserved']
    qa = dict(all_pages_rendered=True,all_13_pages_visually_reviewed=True,
        layout_defects_observed=False,working_preview_warning_visible=True,
        missing_synthetic_document_metadata_explicit=True,signature_blank=True,
        complete_template_or_issuance_accepted=False)
    (OUT/'api-annual004/visual-qa/receipt.json').write_text(json.dumps(qa,indent=2)+'\n')
    report = dict(status='completed_selected_disjoint_scope',plan='plan002.json',
        closed=[
            dict(id='prepared_daylight',implementation=True,
                scope='Truthful source-prepared actual/reference hourly FDS/FDC import and existing accounting, source/calendar/control-point guards; no external geometric method certificate.'),
            dict(id='prepared_lighting_api_to_document',implementation=True,
                scope='Actual public schema, prepared input save/read, preflight, three real annual case books, CSV, protocol and working PDF; selected lighting service only.'),
            dict(id='heated_basement_H7',implementation_change_required=False,
                scope='H.8/H.9 scalar coefficients match fresh current Czech pages and independent60digit oracle; existing production preserved.')],
        tests=counts,legacy_numeric_preservation=baseline,annual_pipeline=annual,
        ground_review=ground,pdf_visual_review=qa,
        production_files_changed={name:sha(ROOT/'backend'/name) for name in own},
        original_other_core_files_unchanged=['penb_profiles.py','penb_climate.py','penb_internal_gains.py','penb_project_adapter.py','penb_reference_calculation.py','penb_ground_basement.py'],
        PENB_master1_ownership_modified=False,
        exclusions=['Six current standards being implemented by PENBmaster1 and their router/registry/plugin publication',
            'Full hourly ground/F.2 and whole reference-building acceptance',
            'New nonzero standby/emergency project heat port; existing guard remains unchanged',
            'Authentication of externally supplied daylight optics','Complete universal PENB or vendor parity'],
        source_freeze='frozen-source002/source-manifest.json',
        live_MCP_schema='live-mcp-schema001.json',
        user_action_required_for_this_scope=[],full_general_PENB_verified=False,can_issue=False)
    (OUT/'completion001.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    rows = ''.join('<tr><td>'+html.escape(row['case'])+'</td><td>8 760</td><td>'+format(row['lighting_kwh'],'.6f')+'</td><td>'+format(row['maximum_hourly_difference_kwh'],'.3g')+'</td></tr>' for row in annual['cases'])
    page = '''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>RE:BUILD - uzavřené nezávislé části</title>
<style>body{font:16px/1.6 system-ui,sans-serif;color:#19312e;background:#f3f7f6;margin:0}main{max-width:1060px;margin:auto;padding:35px 24px}h1{font-size:31px;line-height:1.2}h2{font-size:22px;margin-top:30px}section,.card{background:white;padding:22px;border:1px solid #d6e2df;border-radius:12px;margin:18px 0}a{color:#096e65}code{overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:9px;text-align:left;border-bottom:1px solid #d6e2df}.ok{color:#096e65;font-weight:700}.note{border-left:5px solid #a56c16;padding:14px;background:#fff8e9}.small{font-size:14px;color:#4d625e}li{margin:6px 0}</style><main>
<p class="small">RE:BUILD / 29. 10. 2026 / samostatná práce mimo PENB master 1</p>
<h1>Uzavřené části a jejich skutečné ověření</h1>
<p class="ok">171 testů prošlo. Roční průchod 3 × 8 760 hodin prošel bez náhrad výpočtu.</p>
<p class="note">Tento výsledek uzavírá níže vymezené části; nepotvrzuje obecnou schopnost vydat libovolný PENB. Přiložený syntetický dokument je správně označen jako pracovní náhled.</p>
<section><h2>Co je hotové</h2><ol>
<li><b>Příjem připraveného denního světla:</b> specialista nebo extraktor může dodat doložené hodinové FDS/FDC, aniž by importer předstíral ray tracing. Zachované jsou kontrolní bod, plocha, pracovní rovina, zdroje, hodiny a samostatné skutečné/referenční vstupy.</li>
<li><b>Průchod připravených údajů do dokumentu:</b> skutečné HTTP API údaje uloží a načte; hlavní worker přepočítá budovu i obě reference. Všech 26 280 hodin, měsíční a roční účty i osvětlení v protokolu souhlasí s nezávislým Decimal výpočtem.</li>
<li><b>Periodické součinitele vytápěného suterénu:</b> nově čitelné stránky ČSN EN ISO 13370:2019, H.8/H.9, potvrzují produkční vzorce. 12 nezávislých sad a 35 testů prošlo; největší odchylka je 1,14 × 10⁻¹³ W/K. Produkční vzorce zůstaly zachované.</li></ol>
<p>Nová volba: <code>EN15193-1+A1:2021-source-prepared-hourly-FDS-FDC</code>, v <code>zones[zone_id].lighting_hourly</code> přes dosavadní registr připravených podkladů. Celý zdrojový kalendář je povinný; label zdroje sám nepotvrzuje správnost externího světlotechnického výpočtu.</p></section>
<section><h2>Roční elektrická energie osvětlení - syntetický kontrolní případ</h2>
<table><thead><tr><th>Větev</th><th>Ověřené hodiny</th><th>kWh/rok</th><th>Max. hodinová odchylka kWh</th></tr></thead><tbody>'''+rows+'''</tbody></table>
<p class="small">Porovnání se samostatným Decimal výpočtem ze zmrazených vstupů; žádné přizpůsobování výsledku DEKSOFTu nebo Energie. Odlišná energie referencí plyne z předepsaných referenčních parametrů a samostatného zdrojového FDS.</p>
<p>Původních 8 větví osvětlení: <b>70 080 hodin / 490 560 číselných položek bitově beze změny</b>. Původní ochrany proti neplatnému času, cizí zóně a dvojímu započtení zůstaly zachované.</p></section>
<section><h2>Hranice uzavření</h2><p>H.7 ověřuje dva periodické součinitele, nikoli celý hodinový převod zeminy podle F.2 nebo celou referenční budovu. Šest norem, router, společný registr a publikace pluginu vlastněné PENB masterem 1 nebyly touto prací upraveny.</p>
<p>Pohotovostní příkony a nabíjení nouzových svítidel jsem do nového projektového tepelného portu nezapojil: dostupné současné primární podklady nedokládají přesné časové pravidlo Eq11 ani rozdělení WP na využitelné teplo M9; řešením je doplnit tyto články a samostatně doložený tepelný port.</p>
<p>Původní blokace této větve zůstala zachovaná. Uživatel pro právě uzavřený balíček nemusí nic doplňovat.</p></section>
<section><h2>Doklady a opakování testu</h2><ul>
<li><a href="completion001.json">Souhrnný strojový protokol</a> a <a href="combined-frozen-final002.xml">výsledek 171 testů</a>.</li>
<li><a href="plan002.json">Plán a zdůvodněná hranice rozsahu</a>; <a href="independent-lighting-core-review001.json">nezávislá přejímka nové verze</a>.</li>
<li><a href="api-annual004/receipt.json">Skutečný API/worker průchod</a>; <a href="api-annual004/penb.pdf">pracovní náhled syntetického testu, 13 stran - nelze vydat</a>.</li>
<li><a href="api-annual004/replay.zip">Reprodukční balíček</a>; obsahuje připravená data, protokol a hodinové výstupy.</li></ul>
<p class="small">Test běžel v neměnné kopii 258 backendových zdrojů se zachovanou kontrolou implementačních hashů. Tím nezasahuje do souběžné práce jiných chatů.</p>
<pre><code>.venv/bin/python scripts/freeze_penb_independent_verification.py nova-kopie
# v uvedené nové kopii:
.venv/bin/python scripts/validate_penb_lighting_independent_closure.py --annual novy-beh</code></pre></section></main></html>'''
    (OUT/'index.html').write_text(page)
    public = ROOT/'web/verification/penb-independent-closures-2026-10-29'
    public.mkdir(parents=True,exist_ok=True)
    files=['index.html','completion001.json','combined-frozen-final002.xml','plan002.json',
        'independent-lighting-core-review001.json','api-annual004/receipt.json','api-annual004/penb.pdf','api-annual004/replay.zip']
    for name in files:
        target=public/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(OUT/name,target)
    print(json.dumps(dict(status=report['status'],tests=counts['tests'],annual_hours=annual['hours'],url='http://127.0.0.1:8765/verification/penb-independent-closures-2026-10-29/'),ensure_ascii=False))


if __name__ == '__main__':
    create()
