"""Publish the observed bounded E2E result; never approve missing methods."""
import hashlib
import html
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'artifacts/penb-closure-2026-10-26'
WEB = ROOT/'web/verification/penb-closure-2026-10-26'


def read(name):
    return json.loads((BASE/name).read_text())


def main():
    full = read('document/SC1D0-full002/completion.json')
    result = read('document/SC1D0-full002/result.json')
    mcp = read('document/SC1D0-installed-MCP001/completion.json')
    visual = read('document/SC1D0-full002/visual-qa/receipt.json')
    ui = read('document/SC1D0-web-readonly-QA001/receipt.json')
    native = read('systems/SC1D0-three-way-descriptive-comparison.json')
    energie = read('systems/native-D0-run001/component-comparison001/comparison.json')
    dek = read('document/DEK-SC1D0-20261026-001/native-XML-specific-output-summary.json')
    causal = read('document/D0-causal-proxies002/causal-summary.json')
    iso = read('iso940/closure-receipt.json')
    ground = read('ground/causal-resolution-summary.json')
    assert full['checks'] == full['passed'] == 34
    assert mcp['status'] == 'complete' and mcp['evidence']['numerics_and_purposes_equal_to_HTTP']
    assert result['case_readiness']['can_generate_complete_unsigned_penb']
    assert visual['all_pages_rendered_and_reviewed'] and not visual['text_frame_issues']
    assert ui['ready_banner_and_PDF_link_observed'] and ui['server_closed']
    pdf = BASE/'document/SC1D0-full002/report.pdf'
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == visual['pdf_sha256']
    risks = [
        dict(id='positive_daylight', reason='Kladné denní světlo v dosavadní metodě deficitu lx nemá přijatou návaznost na přílohu F/ISO10916, proto je nutné tuto normovou větev doplnit a ověřit na stejných vstupech.'),
        dict(id='ground_dynamic', reason='Dynamické mapování celého suterénu není přijaté, proto je nutné doložit převod celkového U a odporů na podlahu a stěny podle přílohy F a otestovat jej při zachování vazebního členu ISO13370.'),
        dict(id='other_used_systems', reason='Ostatní použité soustavy nemají přejímku celého souběhu, proto je potřeba pro každou použitou větev zmrazit společné zadání a porovnat její hodnocený i oba referenční roční výpočty.'),
        dict(id='vendor_operands', reason='Přísná shoda odvozených vstupů není doložená kvůli vzduchu, nadmořské výšce a pomocným činitelům, proto je nutné potvrdit jejich skutečný význam ze zdroje nebo výrobcem a potom přepočítat shodně definovanou normovou variantu.'),
        dict(id='public_case', reason='Úplný nezávislý veřejný dům obsahuje dosud nepřijaté větve, proto je nutné po jejich dokončení převzít všechny podklady stejného domu a porovnat vlastní kompletní PENB s oběma nativními výstupy.'),
    ]
    summary = dict(schema='penb-closure-honest-release/v1',
        overall_requested_general_module_complete=False,
        bounded_case_end_to_end_complete=True, case='SC1D0', synthetic=True,
        scope='One conditioned zone; opaque outside-air envelope; no daylight; one shared constant seasonal gas H/TV source; declared auxiliaries; no ground, interzone, cooling, mechanical ventilation or PV',
        source_HTTP=full, installed_MCP=mcp, PDF_visual=visual, readonly_web_UI=ui,
        own_configuration_sha256=full['configuration_sha256'],
        current_source_manifest_sha256=hashlib.sha256((BASE/'source-manifest-document002.json').read_bytes()).hexdigest(),
        original_vendor_comparison_strict_same_derived_input_PASS=False,
        causal_diagnostics_are_not_normative_default_changes=True,
        ISO_procedure_complete=iso['mandatory_test_procedure_complete'],
        ISO_independent_hourly_rows=iso['independent_hourly_rows_compared'],
        ISO_optional_printed_discrepancies=iso['indicative_reference_table_discrepancies'],
        residual_methods_and_resolutions=risks, ENEX_import='User-deferred TODO, not a calculation blocker',
        can_issue=False)
    (BASE/'final-status.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    WEB.mkdir(parents=True, exist_ok=True)
    for name, source in {
        'PENB-SC1D0.pdf':pdf,
        'replay.zip':BASE/'document/SC1D0-full002/replay.zip',
        'final-status.json':BASE/'final-status.json',
        'http-e2e.json':BASE/'document/SC1D0-full002/completion.json',
        'mcp-e2e.json':BASE/'document/SC1D0-installed-MCP001/final-receipt.json',
        'causal-comparison.json':BASE/'document/D0-causal-proxies002/causal-comparison.json',
        'causal-summary.json':BASE/'document/D0-causal-proxies002/causal-summary.json',
        'ground-resolution.json':BASE/'ground/causal-resolution-summary.json',
        'iso-six.json':BASE/'iso940/closure-receipt.json',
        'visual-review.json':BASE/'document/SC1D0-full002/visual-qa/receipt.json',
        'ui-review.json':BASE/'document/SC1D0-web-readonly-QA001/receipt.json',
    }.items():
        shutil.copyfile(source, WEB/name)
    own = result['cases']['actual']
    en = energie['roles']['actual']['native_totals_kwh']
    de = dek['values']
    rows = [
        ('Potřeba tepla',own['thermal']['annual_heating_need_kwh'],en['need'],float(de['mernaPotrebaTeplaVyt']['converted_kWh_at_source_EVP80'])),
        ('Dodaná energie',own['systems']['annual_delivered_kwh'],en['total'],float(de['celkovaDodanaEnergie']['converted_kWh_at_source_EVP80'])),
        ('Neobnovitelná primární energie',own['systems']['annual_nonrenewable_primary_kwh'],en['primary'],float(de['neobnovitelnaPrimarniEnergie']['converted_kWh_at_source_EVP80'])),
        ('Elektřina osvětlení',own['systems']['end_uses']['lighting'],en['L'],float(de['osvetleni']['converted_kWh_at_source_EVP80'])),
    ]
    fmt = lambda v: f'{v:,.3f}'.replace(',', ' ').replace('.', ',')
    table = ''.join('<tr><td>'+html.escape(name)+'</td>'+''.join('<td>'+fmt(v)+'</td>' for v in vals)+'</tr>' for name,*vals in rows)
    issues = ''.join('<li>'+html.escape(row['reason'])+'</li>' for row in risks)
    body = f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RE:BUILD | Ověřený kontrolní průchod PENB</title><style>
body{{font:16px/1.65 system-ui,sans-serif;background:#f3f3ed;color:#233d37;margin:0}}main{{max-width:1080px;margin:auto;padding:48px 24px}}h1{{font-size:38px;line-height:1.15}}h2{{font-size:24px;margin-top:36px}}.card{{background:white;border:1px solid #d4ddd4;border-radius:12px;padding:24px;margin:20px 0}}.note{{border-left:5px solid #b98132}}.good{{border-left:5px solid #367b55}}a{{color:#225f54}}.actions{{display:flex;gap:16px;flex-wrap:wrap}}.actions a{{padding:10px 16px;border:1px solid #225f54;border-radius:6px;text-decoration:none}}table{{width:100%;border-collapse:collapse;font-size:15px}}th,td{{padding:11px;border-bottom:1px solid #e2e6e1;text-align:right}}th:first-child,td:first-child{{text-align:left}}small{{color:#5b6d64}}li{{margin-bottom:10px}}code{{background:#edf1eb;padding:2px 5px}}@media(max-width:650px){{h1{{font-size:29px}}table{{font-size:12px}}td,th{{padding:7px 3px}}}}
</style><main><small>RE:BUILD · 26. 10. 2026 · plugin 0.8.80</small>
<h1>Dokončený kontrolní průchod až po nepodepsaný PENB</h1>
<div class="card good"><b>SC1D0: podklady → HTTP → výpočet → PDF → reprodukce → instalovaný MCP.</b><p>Pro tento přesně vymezený syntetický případ vznikl úplný 30stránkový dokument s částmi A–J a prázdným podpisem K; skutečný replay znovu spočítal všech pět variant × 8760 hodin.</p><div class="actions"><a href="PENB-SC1D0.pdf">Otevřít nepodepsaný testovací PENB</a><a href="replay.zip">Reprodukční balíček</a><a href="final-status.json">Úplná evidence JSON</a></div></div>
<div class="card note"><b>Obecný požadovaný modul ještě není dokončený.</b><p>Výsledek platí pro jednu zónu bez denního světla, styku se zeminou, mezizónových kontaktů, chlazení, nuceného větrání a FVE, se společným konstantním sezonním plynovým zdrojem vytápění a TV; není to PENB skutečného domu ani přijetí nepoužitých metod.</p></div>
<h2>Co bylo skutečně ověřeno</h2><ul><li>Zdrojový dokument, přesné zdrojové fakty, geometrie, užitná a vnější vztažná plocha přešly přes skutečné HTTP rozhraní; celý běh prošel <a href="http-e2e.json">34/34 kontrolami</a>.</li><li>Instalovaný plugin provedl skutečné stdio MCP volání včetně spuštění bez dodatečné konfigurace, šesti ročních přepočtů a stažení PDF; jeho <a href="mcp-e2e.json">výsledky odpovídají HTTP běhu</a>.</li><li>Byly opraveny kontroly aktuální reference, zdrojové plochy, kalendáře a nezáporné bilance; část E má vlastní kontrolu vykazovací konvence a F odmítá chybějící návrhovou teplotu.</li><li>Všech <a href="visual-review.json">30 stran prošlo vizuální kontrolou</a>, podpis zůstává prázdný a 10 původních projektů se při nasazení nezměnilo.</li></ul>
<h2>Tři samostatné výpočty stejného kontrolního zadání</h2><p>Jednotka kWh/rok; tabulka zachovává skutečné výsledky a rozdíly odvozených operandů, nejde o přísný test shodných všech interních voleb.</p><div class="card"><table><thead><tr><th>Veličina</th><th>RE:BUILD</th><th>Energie 2026 LT</th><th>DEKSOFT 1008137</th></tr></thead><tbody>{table}</tbody></table></div>
<p>Malý rozdíl celkové dodané energie proti Energii zahrnuje i vzájemné kompenzace složek; nedokazuje sám správnost každé z nich.</p>
<h2>Příčiny rozdílů, nikoli přizpůsobení výsledku</h2><ul><li>DEK: samostatná diagnostická varianta pouze s efektivní konstantou vzduchu 0,33 odstranila rozdíl potřeby tepla 41,571 kWh a 39,462 kWh u referencí a reprodukuje všech 8760 hodin výkonu i teplot na úrovni numerického zaokrouhlení.</li><li>Energie: přenos jejího skutečně použitého měrného příkonu osvětlení 0,023 místo plné interpolace vysvětlil hlavní rozdíl; zbývá 0,372 kWh/rok potřeby tepla, jehož přesná příčina nebyla prokázána.</li><li>Primární řady zůstaly zachované včetně odchylky poslední exportované hodiny Energie; pomocné příkony DEK mají samostatnou neuzavřenou interpretaci.</li></ul><p><a href="causal-summary.json">Shrnutí příčin</a> · <a href="causal-comparison.json">Hodinové důkazy a původ operandů</a></p><div class="card note">Normový výchozí výpočet nebyl přepsán na 0,33 ani na zaokrouhlený příkon podle cílové spotřeby; DEK má navíc doloženou nadmořskou výšku 300 m, jejíž vazba na interní hustotu není ve zpřístupněné nápovědě vysvětlená.</div>
<h2>Zemina a šest hodinových zkoušek</h2><p>U zeminy se podařilo přesně reprodukovat rozdíl základního suterénu i zásahu do stěny a opravit oddělení statického Rsi od hodinového přestupu; <a href="ground-resolution.json">diagnostika konvence výrobce</a> sama nepřijímá celé dynamické mapování suterénu podle ČSN.</p><p>U šesti aktuálních zkoušek je dokončen předepsaný výpočet a vykázání a porovnání 52 560 hodin s nezávisle sestaveným řešičem; <a href="iso-six.json">315 rozdílů proti orientačním tištěným tabulkám</a> zůstává zachovaných a není přepsáno na nulu ani vydáváno za normou určenou číselnou toleranci.</p>
<h2>Co zbývá pro celý původní cíl</h2><ol>{issues}</ol><p>ENEX zůstává podle zadání lokálním návrhem exportu s odloženým ověřením XSD a importu; tuto integraci nezaměňujeme za ověření výpočtu ani za podpis specialisty.</p>
<h2>Příště přes plugin</h2><p>Přiložit podklady, uvést účel PENB a požádat RE:BUILD o sestavení zadání; agent vytěží data, vyžádá konkrétní mezery, provede náhled a běh ze stejné evidence a předá PDF i reprodukční balíček podle aktuálního <code>case_readiness</code>.</p><p>Stav úplného nepodepsaného dokumentu je samostatný od splnění energetických požadavků: kontrolní případ má třídu D a požadavky na novostavbu nesplňuje, což je řádně vykázaný výsledek, nikoli důvod upravit jeho vstupy.</p>
<small>Výpočtový základ {html.escape(full['configuration_sha256'])}; všechny soubory jsou lokální a údaje SC1D0 jsou výslovně smyšlené.</small></main></html>'''
    (WEB/'index.html').write_text(body)
    print(json.dumps(dict(report=str(WEB/'index.html'),summary=str(BASE/'final-status.json'),
        bounded_case_complete=True,overall_general_goal_complete=False),ensure_ascii=False))


if __name__ == '__main__':
    main()
