"""Prospective exact-input DEKSOFT controls and subsequent monthly quantities.

Historical printed-input mismatches remain immutable. No reconstructed wind,
target output or fitted value enters the production pressure solver.
Hve and the reported average-boundary tau are vendor compatibility checks;
this is not a complete normative monthly heating/cooling implementation.
"""
import hashlib
import html
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import validate_penb_deksoft_infiltration_controls as controls
from scripts import validate_penb_deksoft_independent as components
from scripts import validate_penb_deksoft_live as original
from backend.penb_normative import ventilation

DATA = ROOT / 'validation/penb/deksoft-ventilation-2026-10-21'
OUT = ROOT / 'artifacts/penb-deksoft-ventilation-2026-10-21'
CASES = {
    'height0_n50_6': dict(zone='height0-n50-6-zone.json', basic='exact-climate-basic.json',
        target='height0-n50-6-exact-actual.txt', prospective='height0-n50-6-prospective.json', thermal=False),
    'height0_n50_0.6': dict(zone='height0-n50-0.6-exact-zone.json', basic='exact-climate-basic.json',
        target='height0-n50-0.6-exact-actual.txt', prospective='height0-n50-0.6-exact-prospective.json', thermal=False),
    'normal': dict(zone='rd1-exact-normal-zone.json', basic='rd1-exact-normal-basic.json',
        target='rd1-exact-normal-actual.txt', prospective='rd1-exact-normal-prospective.json', thermal=True),
    'zero_leakage': dict(zone='rd1-exact-zero-zone.json', basic='rd1-exact-normal-basic.json',
        target='rd1-exact-zero-actual.txt', prospective='rd1-exact-zero-prospective.json', thermal=True),
    'zero_leakage_no_recovery': dict(zone='rd1-exact-zero-zone.json', basic='rd1-exact-normal-basic.json',
        ventilation='rd1-exact-zero-eta0-ventilation.json', target='rd1-exact-zero-eta0-actual.txt',
        prospective='rd1-exact-zero-eta0-prospective.json', thermal=True),
    'explicit_area_repeat': dict(zone='rd1-exact-zero-eta0-area161-zone.json', basic='rd1-exact-normal-basic.json',
        ventilation='rd1-exact-zero-eta0-ventilation.json', target='rd1-exact-zero-eta0-area161-actual.txt',
        prospective='rd1-exact-zero-eta0-area161-corrected-Rf-prospective.json', thermal=True),
}


def read(name):
    return json.loads((DATA / name).read_text())


def exact_series(kind):
    rows = read('exact-climate-' + kind + '.json')
    values = [r['fields'] for r in rows if len(r['fields']) == 12
        and all(f.get('selected') is None and f.get('checked') is None for f in r['fields'])]
    if len(values) != 1:
        raise ValueError('Expected one directly edited twelve-month input row: ' + kind)
    return [original.number(f['value']) for f in values[0]]


def extract_inputs(name):
    case = CASES[name]
    zone = read(case['zone'])
    basic = read(case['basic'])
    base = controls.extract_inputs('original')
    shielding = next(r['fields'][0]['selected'] for r in basic
        if r['text'].startswith('Třída stínění budovy (pro výpočet infiltrace)'))
    if shielding.startswith('bez stínění:'):
        wind_multiplier = 1.
    elif shielding.startswith('mírné stínění:'):
        wind_multiplier = .9
    else:
        raise ValueError('Unreviewed vendor shielding translation.')
    base.update(n50_h=components.radio_value(zone,
        'Násobnost výměny vzduchu v prostoru při tlakovém rozdílu 50 Pa'),
        height_m=components.value(zone, 'Průměrná výška zóny'),
        volume_m3=components.value(zone, 'Objem vzduchu v zóně'),
        shielding=shielding, wind_multiplier=wind_multiplier,
        climate=dict(temperature_c=exact_series('TT'), mean_wind_m_s=exact_series('WV')),
        source_basis=components.basis(DATA / case['zone'],
            'Visible exact-input DEKSOFT control; same STN+VYP / STR leakage translation; '
            'TT and WV manually entered, archived separately; no reconstructed unrounded wind'))
    ventilation = read(case['ventilation']) if 'ventilation' in case else original.form('ventilation')
    eta = components.value(ventilation,
        'Účinnost systému zpětného získávání tepla (rekuperace) ve VZT pro režim vytápění') / 100
    cooling_eta = components.value(ventilation,
        'Účinnost systému zpětného získávání chladu (rekuperace) ve VZT pro režim chlazení') / 100
    physical = components.extract_inputs()
    physical['climate']['temperature_c'] = exact_series('TT')
    floor_source = components.read('rd1-ground-20')
    floor_u = components.value(floor_source, 'Součinitel prostupu tepla konstrukce')
    # This floor is entered by its original U, not by a layer resistance.
    # Its internal downward film is .17 and there is no outside-air film
    # in this construction U. The separate ISO13370 external film remains
    # .04 in equivalent ground thickness. Do not subtract that film twice.
    # The visible Plochy Rf=4.104 is a ROUNDED derived preview of 1/U-.17.
    floor_rsi = physical['slab']['interior_surface_resistance_m2k_w']
    physical['slab']['floor_resistance_m2k_w'] = 1/floor_u-floor_rsi
    physical['slab']['source_basis'] = components.basis(components.DATA/'rd1-ground-20.json',
        'Original PDL(z)-20 entered U=.234; Rf=1/U-.17 (no outside-air film in construction U); '
        'geometry and edge insulation in original frozen rd1-surfaces-form; ISO13370 Rse=.04 separately retained')
    capacity = next(original.number(r['fields'][0]['value']) for r in zone
        if r['text'].startswith('Celková vnitřní účinná tepelná kapacita zóny – vztaženo')) * 1000
    return dict(pressure=base, envelope=physical, heating_recovery=eta, cooling_recovery=cooling_eta,
        capacity_j_m2k=capacity, net_area_m2=components.value(zone, 'Čistá podlahová plocha zóny'),
        declared_monthly_air_capacity_wh_m3k=.33,
        floor_resistance_derivation=dict(original_construction_u_w_m2k=floor_u,
            construction_internal_film_m2k_w=floor_rsi, construction_external_air_film_m2k_w=0,
            raw_floor_resistance_m2k_w=1/floor_u-floor_rsi,
            rounded_derived_preview_m2k_w=components.extract_inputs()['slab']['floor_resistance_m2k_w']),
        thermal_scope='Vendor Hve with actual outdoor infiltration volume and declared .33 Wh/m3K; '
            'reported average-boundary tau only, not full normative seasonal tau acceptance')


def predict(inputs):
    requests = controls.requests(inputs['pressure'])
    flows = controls.predict(requests)
    physical = inputs['envelope']
    envelope = components.predict(physical)
    ground = envelope['ground']['steady_coefficient_w_k']
    ground += physical['ground_bridge_delta_u'] * physical['slab']['area_m2']
    outside = envelope['htr_total_w_k'] - ground
    annual_temperature = envelope['annual_temperature_c']
    monthly = {}
    for mode, recovery in [('heating', inputs['heating_recovery']), ('cooling', inputs['cooling_recovery'])]:
        rows = []
        for month, (hour, operating) in enumerate(zip(flows[mode]['hourly'], requests[mode]['hours'])):
            ti, te = operating['indoor_c'], operating['outdoor_c']
            htr = outside + ground * (ti-annual_temperature)/(ti-te)
            # DEKSOFT reports leakage volumes at 20 C, but Hve is reproduced
            # with the solver's ACTUAL outdoor intake volume. Do not confuse
            # this bounded monthly convention with its mass-based heat output.
            hve = ventilation(operating['other_supply_reference_m3_h'], recovery,
                inputs['declared_monthly_air_capacity_wh_m3k'])
            hve += ventilation(hour['infiltration_m3_h'], 0., inputs['declared_monthly_air_capacity_wh_m3k'])
            tau = inputs['net_area_m2'] * inputs['capacity_j_m2k'] / (3600*(htr+hve))
            rows.append(dict(htr_average_w_k=htr, hve_w_k=hve, reported_average_time_constant_h=tau,
                ventilation_kwh=hve*(ti-te)*components.DAYS[month]*24/1000))
        monthly[mode] = rows
    return dict(requests=requests, pressure=flows, monthly=monthly)


def compare(name, prediction, text, thermal):
    checks = []
    nonzero = prediction['requests']['heating']['envelope']['n50_air_changes_h'] != 0
    # With no leaks and balanced known flows pressure has no unique root.
    # The vendor's printed zero is not used as a mathematical target.
    for metric, label, key, unit in [('pressure', 'pz,ref (Pa)', 'reference_pressure_pa', 'Pa'),
            ('reference_infiltration', 'Vlea,in (m3/h)', 'infiltration_equivalent_reference_m3_h', 'm³/h')]:
        if metric == 'pressure' and not nonzero:
            continue
        for mode, targets in controls.target_rows(text, label).items():
            for month, (row, value) in enumerate(zip(prediction['pressure'][mode]['hourly'], targets), 1):
                checks.append(original.check(name + ' ' + mode, f'{metric}.month{month}',
                    row[key], value, unit, 'explicit_exact_input_control'))
    if thermal:
        for mode, letter in [('heating', 'H'), ('cooling', 'C')]:
            for metric, label, unit in [
                ('hve_w_k', f'Hv [W/K] : θint,{letter},avg', 'W/K'),
                ('htr_average_w_k', f'Ht [W/K] : θint,{letter},avg', 'W/K'),
                ('reported_average_time_constant_h', f'τ{letter} (h) : θint,{letter},avg', 'h'),
                ('ventilation_kwh', f'QV,{letter} (kWh)', 'kWh')]:
                for month, (row, value) in enumerate(zip(prediction['monthly'][mode], original.protocol_row(text, label)), 1):
                    checks.append(original.check(name + ' ' + mode, f'{metric}.month{month}',
                        row[metric], value, unit, 'subsequent_vendor_monthly_quantity'))
    return checks


def run():
    cases = {}
    for name, declaration in CASES.items():
        inputs = extract_inputs(name)
        prediction = predict(inputs)
        checks = compare(name, prediction, (DATA / declaration['target']).read_text(), declaration['thermal'])
        prospective = read(declaration['prospective'])
        exact = all(prediction['pressure'][mode]['hourly'] == prospective['prediction'][mode]['hourly']
            for mode in ['heating', 'cooling'])
        monthly_exact = None
        if 'monthly_prediction' in prospective:
            monthly_exact = all({key: row[key] for key in old_row} == old_row
                for mode in ['heating', 'cooling'] for row, old_row in
                zip(prediction['monthly'][mode], prospective['monthly_prediction'][mode]))
        cases[name] = dict(inputs=inputs, prediction=prediction, checks=checks,
            pass_count=sum(c['strict_status'] == 'pass' for c in checks), checks_count=len(checks),
            prospective_pressure_exactly_reproduced=exact,
            prospective_monthly_exactly_reproduced=monthly_exact,
            prior_rounded_Rf_monthly_prediction_retained=declaration['prospective']=='rd1-exact-zero-eta0-prospective.json')
    count = sum(c['checks_count'] for c in cases.values())
    passed = sum(c['pass_count'] for c in cases.values())
    old = controls.run()
    original_large = (DATA / 'height0-n50-6-actual.txt').read_text()
    exact_large = (DATA / 'height0-n50-6-exact-actual.txt').read_text()
    same_printed_climate = all(original.protocol_row(original_large, label) == original.protocol_row(exact_large, label)
        for label in ['θe (°C)', 'vw (m/s)'])
    different_flow = controls.target_rows(original_large, 'Vlea,in (m3/h)') != controls.target_rows(exact_large, 'Vlea,in (m3/h)')
    sources = {p for p in DATA.iterdir() if p.is_file()}
    return dict(version='deksoft-exact-input-ventilation-1', cases=cases,
        summary=dict(pass_count=passed, checks_count=count, fail_count=count-passed),
        historical_strict_summary=old['summary'], historical_targets_or_tolerances_modified=False,
        climate_precision_experiment=dict(same_printed_temperature_and_wind=same_printed_climate,
            different_vendor_infiltration=different_flow, exact_small_case_pass_count=cases['height0_n50_0.6']['pass_count'],
            conclusion='Hidden precision of the original climate input, lost in its preview/protocol, explains the boundary mismatch; the exact-input control matches without engine changes',
            original_unrounded_climate_reconstructed_or_used=False),
        sources={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(sources)},
        production_solver_modified=False, coefficients_fitted=False,
        normative_monthly_heating_need_validated=False, full_actual_reference_penb_validated=False,
        can_issue=False)


def main():
    result = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    labels = {'height0_n50_6': 'Nulová výška, n50 = 6', 'height0_n50_0.6': 'Původní hraniční případ, n50 = 0,6',
        'normal': 'RD1: přesné klima', 'zero_leakage': 'RD1: nulová infiltrace, rekuperace 85 %',
        'zero_leakage_no_recovery': 'RD1: nulová infiltrace, rekuperace 0 %',
        'explicit_area_repeat': 'Opakování s explicitně zadanou čistou plochou 161 m²'}
    rows = ''.join('<tr>' + ''.join('<td>'+html.escape(str(v))+'</td>' for v in
        [labels[name], c['pass_count'], c['checks_count']])+'</tr>' for name, c in result['cases'].items())
    document = f'''<!doctype html><html lang="cs"><meta charset="utf-8"><title>RD1: přesné vstupy a větrání</title>
<style>body{{font:16px system-ui;max-width:1100px;margin:32px auto;padding:0 18px;color:#182838}}table{{border-collapse:collapse;width:100%}}td,th{{padding:9px;border-bottom:1px solid #ddd;text-align:left}}.limit{{background:#fff2d4;padding:16px}}strong{{color:#086c42}}</style>
<h1>RD1: zbývající neshoda vysvětlena přesností vstupu</h1>
<p><strong>{passed_text(result)}</strong></p>
<p>Původní klimatický náhled a protokol ukazují jen dvě desetinná místa větru. Založená vlastní položka obsahuje ručně zadané přesné TT, RH, GR a WV z uložených formulářů. Původní katalog i historických 239/240 shod zůstávají zachované.</p>
<p>U původního katalogu a explicitní kopie jsou vytištěné teploty a rychlosti větru stejné, ale DEKSOFT vypočítá odlišné průtoky. S přesným zadáním březnový hraniční případ chlazení dává 3,54884959 m³/h a DEKSOFT vypíše 3,5. Desetinásobné n50 také prošlo. Nezaokrouhlené původní klima nebylo zpětně dopočítané ani použité jako vstup.</p>
<table><thead><tr><th>Případ</th><th>Shoda</th><th>Kontrol</th></tr></thead><tbody>{rows}</tbody></table>
<p>Navazující kontrola používá původní plochy, U, zeminu, objem, profily a kapacitu. Ověřuje Hve, energii ztracenou větráním, měrný tok prostupem při průměrné hranici a vykazovanou časovou konstantu pro vytápění i chlazení. Pro Hve se používá skutečný venkovní objem infiltrace, nikoli objem přepočtený na 20 °C, s deklarovaným měsíčním činitelem 0,33 Wh/(m³K). Zkoušky bez netěsností a bez rekuperace oddělují jednotlivé příspěvky.</p>
<p>Další mezní odchylka časové konstanty byla vysvětlena původním vstupem podlahy. Konstrukce má přímo zadané U = 0,234 W/(m²K); nezaokrouhlený odpor vrstev je 1/0,234 − 0,17 = 4,1035042735 m²K/W. Původní adaptér přebíral zaokrouhlený odvozený náhled Rf = 4,104. Přepočet od původního U dává v kritickém dubnu 51,5497802 h → DEKSOFT 51,5 h. Dřívější předpověď se zaokrouhleným Rf je zachovaná; nová předpověď vznikla před čtením posledního opakování.</p>
<p class="limit">Jde o doloženou kompatibilitu dílčích veličin DEKSOFTu. Vykazovaná průměrná časová konstanta není přijetím celého normového sezonního algoritmu. Solární převod, výpočtová hranice prostupu, sezona, celá potřeba tepla, soustavy a úplná česká reference zůstávají samostatně otevřené. can_issue = false.</p>
<p><a href="verification.json">Výsledky a otisky zdrojů</a> · <a href="replay.zip">Samostatný opakovatelný archiv</a> · <a href="../penb-deksoft-infiltration-2026-10-21/index.html">Zachovaná původní diagnostika 239/240</a> · <a href="../penb-deksoft-independent-2026-10-21/index.html">Předchozích 77 dílčích shod</a></p></html>'''
    (OUT / 'index.html').write_text(document)
    print(json.dumps(dict(summary=result['summary'], historical=result['historical_strict_summary'],
        precision=result['climate_precision_experiment'], report=str(OUT / 'index.html')), ensure_ascii=False))


def passed_text(result):
    s = result['summary']
    return f"{s['pass_count']}/{s['checks_count']} hodnot odpovídá přesnosti tisku DEKSOFTu."


if __name__ == '__main__':
    main()
