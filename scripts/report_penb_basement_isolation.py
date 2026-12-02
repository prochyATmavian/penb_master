"""Publish the controlled basement audit without claiming an accepted PENB.

Only derived results and explicit synthetic input contracts are published.
Native account exports and protected standards remain in private artifacts.
"""
import calendar, csv, gzip, hashlib, html, json, math, shutil, sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.validate_public_penb_native import read_export, series

B = ROOT / 'artifacts/penb-basement-three-way-2026-10-23'
DEST = ROOT / 'web/verification/penb-basement-isolation-2026-10-25'


def load(p):
    return json.loads(p.read_text())


def loadz(p):
    return json.loads(gzip.decompress(p.read_bytes()))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def dump(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def fmt(n):
    return f'{n:,.3f}'.replace(',', ' ').replace('.', ',')


def table(head, rows):
    return '<div class="scroll"><table><thead><tr>' + ''.join('<th>' + html.escape(str(x)) + '</th>' for x in head) + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join('<td>' + html.escape(str(x)) + '</td>' for x in row) + '</tr>' for row in rows) + '</tbody></table></div>'


def run():
    cases = []
    monthly = []
    for label, folder, identifier, own_folder in [
        ('Měsíční kolísání zeminy ANO', 'native-1007711-no-vzt', '1007711', 'two-surface-control'),
        ('Měsíční kolísání zeminy NE', 'native-1007716', '1007716', 'two-surface-steady'),
        ('Kolísání NE, kontrolní U stěny 0,010', 'native-1007727', '1007727', 'two-surface-wall-u001'),
    ]:
        xlsx = B / folder / f'data_hodnocena_budova_{identifier}.xlsx'
        native = read_export(xlsx)
        if any('VZT' in key for key in native['Z1']):
            raise ValueError('Inherited VZT still present in purported zero-flow control')
        checked = {}
        for field, unit in [('Phi_sol_ztc_t', 'W'), ('Phi_int_A_t', 'W'),
                            ('Phi_int_Oc_t', 'W'), ('Phi_int_L_t', 'W'),
                            ('Phi_int_W_t', 'W'), ('V_nd_arg', 'm3/h'), ('q_V_lea_in', 'm3/h')]:
            values = series(native, 'Z1', field, unit)
            checked[field] = dict(unit=unit, hours=8760, maximum_absolute_value=max(abs(v) for v in values))
            if checked[field]['maximum_absolute_value'] != 0:
                raise ValueError('Nonzero diagnostic gain/flow: ' + field)
        operative = series(native, 'Z1', 'theta_int_op3_ztc_t', '°C')
        if max(abs(t-20) for t in operative) > 1e-8:
            raise ValueError('Native operative temperature differs from explicit 20 C control')
        own = loadz(B / own_folder / 'result.json.gz')
        inputs = loadz(B / own_folder / 'input.json.gz')
        zone = inputs['zones'][0]
        if len(zone['surfaces']) != 2 or any(s['boundary'] != 'ground' for s in zone['surfaces']):
            raise ValueError('Control must contain exactly the two ground faces')
        outside = series(native, 'Z1', 'theta_sup_v_nat', '°C')
        if max(abs(h['temperature_c']-t) for h, t in zip(zone['hours'][744:], outside)) > 1e-10:
            raise ValueError('Weather inputs differ')
        power = series(native, 'Z1', 'Phi_HC_ld_un_ztc_t', 'W')
        native_total = math.fsum(max(0, q) for q in power)/1000
        ours = [h['zones']['Z1']['power_w'] for h in own['hourly']]
        cases.append(dict(label=label, native_calculation_id=identifier,
            native_export_sha256=sha(xlsx), own_input_sha256=sha(B / own_folder / 'input.json.gz'),
            own_result_sha256=sha(B / own_folder / 'result.json.gz'),
            own_heating_kwh=own['annual_heating_need_kwh'], native_heating_kwh=native_total,
            difference_kwh=own['annual_heating_need_kwh']-native_total,
            maximum_hourly_difference_w=max(abs(a-b) for a, b in zip(ours, power)),
            native_zero_gain_flow_checks=checked, weather_matches_8760_hours=True,
            operative_control_matches_8760_hours=True,
            complete_hidden_ground_layer_input_equivalence_proven=False,
            accepted_normative_comparison=False))
        start = 0
        for month in range(1, 13):
            count = calendar.monthrange(2025, month)[1]*24
            qown = math.fsum(max(0, q) for q in ours[start:start+count])/1000
            qnative = math.fsum(max(0, q) for q in power[start:start+count])/1000
            monthly.append(dict(case=label, month=month, own_kwh=qown, native_kwh=qnative,
                difference_kwh=qown-qnative))
            start += count
    tests = ET.parse(B / 'final-current-regression/regression.xml').getroot()
    if tests.findall('.//failure') or tests.findall('.//error'):
        raise ValueError('Final software regression failed')
    execution = load(B / 'final-current-regression/execution.json')
    if execution['exit_code'] or not execution['source_unchanged']:
        raise ValueError('Regression source was not fixed')
    selection = load(B / 'final-current-regression/selection.json')
    if selection['historical_targets_executed']:
        raise ValueError('Historical targets executed in current acceptance set')
    e2e = load(B / 'final-http-mcp-e2e/verification.json')
    if not all(x['passed'] for x in e2e['checks']):
        raise ValueError('Product E2E failed')
    for source in (ROOT / 'backend').glob('*.py'):
        if source.read_bytes() != (B / 'final-http-mcp-e2e/frozen-engine/backend' / source.name).read_bytes():
            raise ValueError('Backend changed since final E2E: ' + source.name)
    report = dict(schema='penb-basement-isolation-20261025', can_issue=False,
        complete_unsigned_penb=False, three_way_comparison_complete=False,
        isolated_cases=cases, steady_component_audit=load(B / 'separate-film-component-isolation/isolation.json'),
        normative_interface_review=load(B / 'current-ground-method-review-20261025.json'),
        baseline_after_separate_films=load(B / 'thermal-rerun/comparison.json'),
        software_tests_passed=len(tests.findall('.//testcase')), product_e2e_checks_passed=len(e2e['checks']),
        software_tests_are_not_full_normative_acceptance=True,
        initial_F2_hypothesis_rejected=True, F2_production_formula_unchanged=True,
        production_parameters_fitted_to_vendor=False, native_targets_used_as_operands=False,
        energie_status=load(B / 'energie-status.json'),
        energie_component_verification=load(B / 'energie-bg27-corrected-native/verification.json'),
        monthly_boundary_probes=load(B / 'monthly-boundary-probes/verification.json'),
        producer_sha256=sha(Path(__file__)))
    reference, wall_control = cases[1], cases[2]
    report['wall_resistance_response'] = dict(
        own_reduction_kwh=reference['own_heating_kwh']-wall_control['own_heating_kwh'],
        native_reduction_kwh=reference['native_heating_kwh']-wall_control['native_heating_kwh'],
        response_difference_kwh=reference['difference_kwh']-wall_control['difference_kwh'],
        interpretation='Difference in response to wall resistance, including possible coupled floor/ground effects; not an independently measured wall heat loss.',
        accepted_normative_comparison=False)
    dump(B / 'verification.json', report)
    with (B / 'monthly-isolated-comparison.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(monthly[0])); writer.writeheader(); writer.writerows(monthly)
    body = '''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PENB · izolace suterénu a zeminy</title><style>body{background:#f3f5f1;color:#203b3a;font:16px/1.5 system-ui;margin:0}main{max-width:1100px;margin:auto;padding:30px 22px}h1{font-size:34px;line-height:1.2}table{border-collapse:collapse;background:white;width:100%;font-size:14px;margin:18px 0}th,td{padding:10px;border-bottom:1px solid #d7dfda;text-align:left;vertical-align:top}th{background:#dae9e1}.status{padding:18px;border-left:5px solid #a45d30;background:#fff0df}.scroll{overflow:auto}a{color:#066c76}code{overflow-wrap:anywhere}@media(max-width:650px){main{padding:18px 12px}h1{font-size:26px}td,th{padding:7px;font-size:12px}}</style><main><p>RE:BUILD · 25. 10. 2026</p><h1>Izolace suterénu a zeminy</h1><p class="status"><strong>Celý ověřený PENB ještě není dokončen.</strong> Opraveno oddělení vstupních odporů při přestupu tepla; hlavní hodinový rozdíl zůstává otevřený.</p>'''
    body += '<h2>Co bylo opraveno</h2><p>API nyní rozlišuje normový stacionární odpor na vnitřním povrchu, odpor použitý při deklaraci U konstrukce a hodinový odpor odvozený ze součinitelů přestupu. Tyto hodnoty již není nutné násilně sjednocovat; výchozí chování starších vstupů zůstalo numericky stejné.</p>'
    rows = report['steady_component_audit']['cases']
    energy = report['energie_component_verification']
    if not all(c['passed'] for c in energy['checks']) or not energy['wrong_geometry_run_rejected']:
        raise ValueError('Native Energie component input audit failed')
    energy_H = next(c['native'] for c in energy['checks'] if c['id']=='steady_H')
    body += table(['Stacionární případ', 'RE:BUILD W/K', 'DEKSOFT W/K', 'Energie LT W/K', 'Shoda při tištěném rozlišení 0,01'], [[r['case'], fmt(r['own']['steady_coefficient_w_k']), fmt(r['deksoft']['reported_steady_coefficient_w_k']), fmt(energy_H) if r['case']=='baseline' else 'neprovedeno', 'ANO' if r['deksoft']['equal_at_reported_precision'] else 'NE'] for r in rows])
    body += '<p>Nový nativní přepočet Energie LT BG27 byl spuštěn výslovně pouze pro Uem. Všech 13 kontrol geometrie, fyzických odporů, zemních U, H a virtuálních odporů prošlo při rozlišení protokolu; první běh se zaměněnou tloušťkou stěny a hloubkou byl zachován jako zamítnutá kontrola. Zděděné staré PDF PENB ani vstupní CSV nejsou použity jako nový roční výsledek.</p>'
    body += table(['Dílčí veličina', 'RE:BUILD', 'Energie LT', 'Rozlišení protokolu'], [[c['id'], fmt(c['ours']), fmt(c['native']), c['printed_digits']] for c in energy['checks'] if c['id'] in ['ground_floor_U','ground_wall_U','floor_virtual_R','wall_virtual_R']])
    body += '<p>Rozsahy virtuálních teplot zatím úplnou shodu nemají; nejde tedy o přejímku měsíční ani hodinové hranice. Pro naši větev jsou zde skutečné měsíční průměry počasí a výslovná objemová kapacita zeminy 1,8 MJ/(m³K), jejichž úplnou shodu s interními volbami Energie ještě nemáme doloženou.</p>'
    body += table(['Virtuální teplota', 'RE:BUILD min–max °C', 'Energie min–max °C'], [[c['role'], '–'.join(fmt(v) for v in c['own_range_c']), '–'.join(fmt(v) for v in c['native_range_c'])] for c in energy['virtual_temperature_ranges']])
    body += '<h2>Skutečné hodinové kontroly</h2><p>Komponentní test obsahuje jen podlahu 75,8 m² a podzemní stěnu 48,2 m²; nejde o uzavřenou skutečnou budovu. Ve všech třech exportech je všech sedm kontrolovaných řad zisků a průtoků nulových, VZT je odstraněna, operativní teplota je 20 °C a venkovní klima souhlasí ve všech 8 760 hodinách.</p>'
    body += table(['Scénář', 'RE:BUILD kWh/rok', 'DEKSOFT kWh/rok', 'Rozdíl kWh/rok'], [[c['label'], fmt(c['own_heating_kwh']), fmt(c['native_heating_kwh']), fmt(c['difference_kwh'])] for c in cases])
    body += '<p>První stažený export pod identifikátorem 1007711 ještě obsahoval zděděnou VZT a byl vyřazen; DEKSOFT při přepočtu stejného souboru zachoval identifikátor, proto se důkazy odlišují kontrolním součtem exportu.</p>'
    response=report['wall_resistance_response']
    body += '<h2>Co ukazuje změna odporu stěny</h2><p>Při stejné geometrii, kapacitě a vypnutém měsíčním kolísání změna deklarovaného U podzemní stěny z 0,176 na 0,010 W/(m²K) snížila náš výsledek o '+fmt(response['own_reduction_kwh'])+' kWh/rok a DEKSOFT o '+fmt(response['native_reduction_kwh'])+' kWh/rok. Rozdíl reakcí je '+fmt(response['response_difference_kwh'])+' kWh/rok; kontrola tedy lokalizuje podstatnou část odchylky do vazby odporu stěny a zeminy, ale sama neodděluje provázaný vliv podlahy ani neurčuje chybný program.</p>'
    probes=report['monthly_boundary_probes']['alternatives']
    body += '<p>Samostatný předem definovaný přepočet se skutečnými měsíčními průměry vstupního počasí dal '+fmt(probes['actual_monthly_means_physical_R']['heating_kwh'])+' kWh/rok místo sinusového přiblížení '+fmt(cases[0]['own_heating_kwh'])+' kWh/rok. Doslovná výzkumná záměna uzlového odporu za účinný odpor při ponechání ostatních vrstev dala '+fmt(probes['actual_monthly_means_literal_effective_R']['heating_kwh'])+' kWh/rok a také nedosáhla shody; tato varianta není produkční ani přijatá normová metoda.</p>'
    body += '<h2>Co přesně ještě není rozhodnuto</h2>'
    issues = [
        ('Přenos odporů', 'ISO 52016 §6.5.7.3 uvádí účinný odpor v uzlech, zatímco F.1 ISO 13370 pracuje s fyzickými vrstvami a virtuální vrstvou.', 'Uzavřít jediný úplný převod těchto veličin a ověřit jeho odpory i měsíční okrajové teploty; samotná záměna jednoho odporu není doložená oprava.'),
        ('Celý suterén versus jednotlivé plochy', 'Příloha F odkazuje u vytápěného suterénu na společné U celé zemní části, zatímco současná hodinová cesta rozděluje podlahu a stěnu.', 'Doložit převod na fyzické plochy nebo validovanou alternativu a neřešit záporný virtuální odpor skrytým ořezem.'),
        ('Shoda vstupů', 'Shoda hodinového venkovního počasí ještě nedokládá shodu skrytých měsíčních virtuálních teplot, uzlových odporů a inicializace zeminy.', 'Porovnat také tyto odvozené vstupy; publikované kontroly počasí a zisků nepřejmenovávat na důkaz úplné shody.'),
        ('Alternativní metoda', 'Výchozí tabulka B.10 používá předepsanou metodu a alternativu váže na validaci podle 7.2.', 'Dořešit nezávislé normové zkoušky; stacionární shoda ani shoda s jedním dodavatelem tuto validaci nenahradí.'),
        ('Energie LT', report['energie_status']['reason'], report['energie_status']['resolution']),
        ('Dřívější návrh F.2', 'V prvním návrhu byla přehlédnuta označení ročních průměrů a změna byla nesprávná.', 'Návrh byl stažen, původní formule a zdrojový test jsou obnovené; tato hypotéza není vykazována jako oprava.'),
        ('Celý PENB', 'Neuzavřená tepelná metoda a další referenční a systémové kontroly stále brání přijetí kompletního protokolu.', 'Po uzavření metody zopakovat skutečnou a referenční budovu, soustavy, klasifikaci a všechny povinné části protokolu.')]
    body += table(['Bod', 'Zjištění', 'Jak vyřešit'], issues)
    body += f'<h2>Softwarové ověření</h2><p>Na shodném stavu backendu prošlo {report["software_tests_passed"]} vybraných softwarových testů a {report["product_e2e_checks_passed"]} kontrol API → instalovaný plugin → pracovní PDF → samostatný replay; historické normové cíle byly vyloučeny. Jde o ověření implementace a produktové cesty, nikoli o přijetí celého PENB.</p>'
    body += '<p><a href="verification.json">Přesné hodnoty, zdroje a SHA-256</a> · <a href="monthly-isolated-comparison.csv">Měsíční porovnání CSV</a> · <a href="vendor-question.txt">Připravený technický dotaz k rozhraní zeminy</a></p><p><a href="https://www.iso.org/standard/65716.html">Současné ISO 13370</a> · <a href="https://www.iso.org/standard/65696.html">ISO 52016-1</a></p><p>Plná chráněná znění norem ani nativní účtové exporty nejsou součástí zveřejněných souborů.</p></main></html>'
    (B / 'verification.html').write_text(body)
    DEST.mkdir(parents=True, exist_ok=True)
    for name in ['verification.html', 'verification.json', 'monthly-isolated-comparison.csv', 'vendor-question.txt']:
        p = B / name
        if any(x in p.read_text() for x in ['access_key=', 'Bearer ', '@mavian.cz']):
            raise ValueError('Private account identifier in publication')
        shutil.copy2(p, DEST / name)
    dump(DEST / 'publication-manifest.json', dict(can_issue=False, files_sha256={p.name:sha(p) for p in DEST.iterdir() if p.is_file() and p.name!='publication-manifest.json'}))
    print(json.dumps(dict(report=str(DEST / 'verification.html'), cases=len(cases), software_tests=report['software_tests_passed'], product_checks=report['product_e2e_checks_passed'], can_issue=False)))


if __name__ == '__main__':
    run()
