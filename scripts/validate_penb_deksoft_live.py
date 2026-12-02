"""Replay the DEKSOFT RD1 capture against production RE:BUILD components.

Original editable DKP is encrypted by its vendor and is preserved unchanged.
Only visible, captured forms and protocols are parsed. Expected values never
enter a complete building simulation. This is an explicitly partial benchmark.
Run: .venv/bin/python scripts/validate_penb_deksoft_live.py
"""
from __future__ import annotations

import hashlib
import html
import itertools
import json
import math
import sys
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_czech as cz, penb_normative as calc

DATA = ROOT / 'validation/penb/deksoft-live-2026-10-21'
OUT = ROOT / 'artifacts/penb-deksoft-live-2026-10-21'


def number(value):
    return float(value.replace('\xa0', '').replace(' ', '').replace(',', '.'))


def form(name):
    return json.loads((DATA / f'rd1-{name}-form.json').read_text())


def field(rows, label):
    matches = [r for r in rows if r['text'].split('\t')[0].strip() == label]
    if len(matches) != 1 or not matches[0]['fields']:
        raise ValueError(f'Expected one captured input: {label}')
    return number(matches[0]['fields'][0]['value'])


def protocol_row(text, label):
    rows = [line.split('\t')[1:] for line in text.splitlines()
            if line.startswith(label + '\t')]
    if not rows or len(rows[0]) < 12:
        raise ValueError(f'Missing monthly source row {label}')
    # Repeated technical-system tables must show the same monthly values.
    if any(r[:12] != rows[0][:12] for r in rows[1:]):
        raise ValueError(f'Conflicting repeated source row {label}')
    return rows[0][:12]


def overview(text, reference=False):
    marker = ('Referenční budova pro požadavek -' if reference else 'Hodnocená budova\n')
    part = text.split(marker, 1)[1].split('Referenční budova pro klasifikaci', 1)[0]
    if not reference:
        part = part.split('Referenční budova pro požadavek -', 1)[0]
    return {r[0]: r[1:] for line in part.splitlines() if '\t' in line
            for r in [line.split('\t')]}


def check(case, metric, result, printed, unit='', scope='component', boundary_inputs=()):
    literal = printed.replace(' ', '').replace('\xa0', '').replace(',', '.')
    decimals = len(literal.split('.')[1]) if '.' in literal else 0
    quantum = Decimal(1).scaleb(-decimals)
    strict = Decimal(str(result)).quantize(quantum, rounding=ROUND_HALF_UP) == Decimal(literal)
    roundoff_only = (not strict and Decimal(format(result, '.15g')).quantize(quantum,
                        rounding=ROUND_HALF_UP) == Decimal(literal))
    return dict(case=case, metric=metric, calculated=result, deksoft=number(printed),
                printed=printed, unit=unit, strict_status='pass' if strict else 'fail',
                difference=result-number(printed), scope=scope,
                binary_roundoff_at_printed_rounding_boundary=roundoff_only,
                supplied_boundary_inputs=list(boundary_inputs))


def extract():
    """Separate physical/boundary operands from immutable vendor targets."""
    zone, water, dhw, hp, boiler = [form(n) for n in
                                  ['zone', 'water', 'dhw-system', 'heatpump', 'boiler']]
    useful_label = 'Podlahová plocha zóny z vnějších rozměrů'
    monthly_water = [r for r in water if r['text'].split('\t')[0] in map(str, range(1, 13))
                     and len(r['fields']) == 1]
    if len(monthly_water) != 12:
        raise ValueError('All 12 original water volumes are required')
    share_rows = [r for r in hp if r['text'].strip() == '' and len(r['fields']) == 2]
    water_share_rows = [r for r in dhw if r['text'].strip() == '' and len(r['fields']) == 2]
    shares = [[number(f['value'])/100 for f in rows[-1]['fields']]
              for rows in [share_rows, water_share_rows]]
    if any(abs(sum(s)-1) > 1e-12 for s in shares):
        raise ValueError('Source allocation must close')
    inputs = dict(
        source_case='001_RD1 (MĚS_52016) v3.dkp', vendor_version='8.1.4',
        reference_area_m2=field(zone, useful_label),
        net_floor_area_m2=field(zone, 'Čistá podlahová plocha zóny'),
        capacity_j_m2k=1000*field(zone, 'Celková vnitřní účinná tepelná kapacita zóny – vztaženo k Af,int'),
        water_monthly_m3=[number(r['fields'][0]['value']) for r in monthly_water],
        water_hot_c=field(water, 'Výstupní teplota TV'),
        water_cold_c=field(water, 'Teplota vstupní vody pro přípravu TV'),
        storage_l=field(dhw, 'Objem zásobníku'),
        storage_loss_wh_l_day=field(dhw, 'Tepelné ztráty zásobníku'),
        pipe_m=field(dhw, 'Celková délka distribuční větve'),
        pipe_loss_wh_m_day=field(dhw, 'Tepelné ztráty potrubí'),
        water_emission=field(dhw, 'Účinnost emise výtokových armatur této distribuční větve')/100,
        heating_emission=field(zone, 'Účinnost sdílení (emise) tepla v této zóně otopnou soustavou')/100,
        heating_distribution=field(zone, 'Účinnost systému distribuce tepla na vytápění od tepelného zdroje ke koncovým prvkům sdílení tepla v této zóně otopnou soustavou')/100,
        hp_heating_cop=field(hp, 'Výsledný sezónní topný faktor tepelného čerpadla po zahrnutí činitele regulace pro vytápění'),
        hp_water_cop=field(hp, 'Výsledný sezónní topný faktor tepelného čerpadla po zahrnutí činitele regulace pro přípravu TV'),
        backup_efficiency=field(boiler, 'Výsledná sezónní účinnost tepelného zdroje po zahrnutí činitele regulace')/100,
        heating_shares=shares[0], water_shares=shares[1],
        fixed_component_parameters=dict(water_capacity_j_kgk=4180,
            utilization_a0=1, utilization_tau0_h=15,
            basis='Existing RE:BUILD equations and independent ISO52016 monthly fixtures; no fit to this case'),
        monthly_boundaries={})
    targets = dict(monthly={}, annual={})
    surface_rows = [r for r in form('surfaces') if r['text'].split('\t')[0].startswith(('VYP-', 'STN-', 'STR-'))]
    inputs['exterior_elements'] = [dict(id=r['text'].split('\t')[0],
        area_m2=number(r['fields'][5]['value']), u_w_m2k=number(r['text'].split('\t')[3]),
        un20_w_m2k=number(r['text'].split('\t')[-1])) for r in surface_rows]
    if len(inputs['exterior_elements']) != 19:
        raise ValueError('Expected the 19 source exterior elements; ground is separate')
    uem_text = (DATA/'rd1-uem.txt').read_text()
    targets['exterior_elements'] = {cols[0]: dict(reference_htr=cols[5], actual_htr=cols[9])
        for line in uem_text.splitlines() for cols in [line.split('\t')]
        if len(cols) == 10 and cols[1] == '1-EXT'}
    summary = (DATA/'rd1-overview.txt').read_text()
    for name in ['actual', 'reference']:
        text = (DATA/f'rd1-monthly-{name}.txt').read_text()
        labels = dict(loss='QT+V,H (kWh)', gains='ΣQH,int (kWh)',
                      tau='τH (h) : θint,H,avg', htr='Ht [W/K] : θint,H,avg',
                      hve='Hv [W/K] : θint,H,avg')
        inputs['monthly_boundaries'][name] = {
            key: [number(v) for v in protocol_row(text, label)] for key, label in labels.items()}
        targets['monthly'][name] = {key: protocol_row(text, label) for key, label in dict(
            heating='QH,nd (kWh)', eta='ηH,gn,I (-)', heating_fraction='fH,I (-)',
            water_useful='Qnd,TV1 (kWh)', water_emission_loss='ΔQW,em,TVsys1 (kWh)',
            water_pipe_loss='ΔQW,dis,TVsys1 (kWh)', water_storage_loss='ΔQW,st,TVsys1 (kWh)',
            water_thermal='QTVsys1 (kWh)', water_electric='QW,el (kWh)',
            heating_thermal='ΣQH (kWh)', heating_electric='QH,el (kWh)').items()}
        # Useful heating need is a boundary input ONLY for the system test.
        inputs['monthly_boundaries'][name]['system_heating_need_kwh'] = [
            number(v) for v in protocol_row(text, 'QH,nd (kWh)')]
        targets['annual'][name] = overview(summary, name == 'reference')
    ref = targets['annual']['reference']
    inputs['reference_primary_boundary'] = dict(purpose='classification', requirement_regime='nzeb_2022',
        zones=[dict(id='Z1', residential=True, reference_area_m2=inputs['reference_area_m2'],
                    reference_heating_need_kwh=number(ref['vytápění'][1]))],
        reference_delivered_by_end_use_kwh=dict(heating=number(ref['vytápění'][2]),
            dhw=number(ref['příprava teplé vody'][1]), ventilation=number(ref['nucené větrání'][1]),
            lighting=number(ref['umělé osvětlení'][1]), auxiliary=number(ref['celkem energie'][2])))
    return inputs, targets


def run(inputs, targets):
    checks, diagnostics = [], {}
    uem_path = DATA/'rd1-uem.txt'
    reference_envelope_case = dict(purpose='classification', requirement_regime='nzeb_2022',
        norm_basis=dict(title='DEKSOFT 8.1.4 captured Uem protocol and input forms',
            edition='ENB264/2020 amended222/2024; CSN730540-2:2025',
            sha256=hashlib.sha256(uem_path.read_bytes()).hexdigest(),
            locator='rd1-uem.txt; explicit UN20 from rd1-surfaces-form.json; selection not independently validated'),
        norm_catalogue_number='520674', design_outdoor_c=-17,
        vertical_window_area_m2=29.5, vertical_facade_area_m2=151.8,
        window_un20_w_m2k=1.5,
        elements=[dict(id=e['id'], area_m2=e['area_m2'], un20_w_m2k=e['un20_w_m2k'],
                       boundary='outdoors', reduction_b=1, design_indoor_c=20)
                  for e in inputs['exterior_elements']])
    exterior_reference = cz.reference_envelope(cz.ReferenceEnvelope.model_validate(reference_envelope_case))
    reference_by_id = {r['id']: r for r in exterior_reference['elements']}
    for element in inputs['exterior_elements']:
        value = calc.envelope([dict(area_m2=element['area_m2'], u_w_m2k=element['u_w_m2k'], b=1)])
        for case, actual, expected in [
                ('actual', value['htr_w_k'], targets['exterior_elements'][element['id']]['actual_htr']),
                ('reference', reference_by_id[element['id']]['htr_reference_w_k'],
                 targets['exterior_elements'][element['id']]['reference_htr'])]:
            row = check('RD1 '+case, 'exterior_htr.'+element['id'], actual, expected, 'W/K',
                        'source_input_exterior_envelope', ['vendor UN20 selection'] if case == 'reference' else [])
            if case == 'actual':
                row['source_u_display_precision'] = .001
            checks.append(row)
    days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    water_totals = dict(useful=0., thermal=0., electric=0.)
    for i, (volume, day) in enumerate(zip(inputs['water_monthly_m3'], days)):
        w = calc.dhw(volume, inputs['water_hot_c'], inputs['water_cold_c'],
                     inputs['storage_l'], inputs['storage_loss_wh_l_day'],
                     inputs['pipe_m'], inputs['pipe_loss_wh_m_day'], 1, day, 4180)
        emission = calc.system_delivery(w['useful_kwh'], 1, 1, inputs['water_emission'])
        generator_heat = emission+w['losses_kwh']
        a, b = inputs['water_shares']
        electric = (calc.system_delivery(a*generator_heat, inputs['hp_water_cop'], 1, 1)
                    + calc.system_delivery(b*generator_heat, inputs['backup_efficiency'], 1, 1))
        thermal = a*generator_heat+calc.system_delivery(b*generator_heat, inputs['backup_efficiency'], 1, 1)
        values = dict(water_useful=w['useful_kwh'], water_emission_loss=emission-w['useful_kwh'],
                      water_pipe_loss=day*inputs['pipe_m']*inputs['pipe_loss_wh_m_day']/1000,
                      water_storage_loss=day*inputs['storage_l']*inputs['storage_loss_wh_l_day']/1000,
                      water_thermal=thermal, water_electric=electric)
        for key, value in values.items():
            checks.append(check('RD1 actual', f'{key}.month{i+1}', value,
                                targets['monthly']['actual'][key][i], 'kWh', 'source_input_dhw_chain'))
        water_totals['useful'] += w['useful_kwh']
        water_totals['thermal'] += thermal
        water_totals['electric'] += electric
    actual = targets['annual']['actual']
    for key, col in [('useful', 0), ('thermal', 1)]:
        checks.append(check('RD1 actual', f'water_{key}.annual', water_totals[key],
                            actual['příprava teplé vody'][col], 'kWh', 'source_input_dhw_chain'))
    for name, boundaries in inputs['monthly_boundaries'].items():
        target = targets['monthly'][name]
        needs = []
        for i in range(12):
            loss, gains, tau = [boundaries[k][i] for k in ['loss', 'gains', 'tau']]
            eta = calc.gain_utilization(gains, loss, 1+tau/15)
            need = max(0., loss-eta*gains)
            needs.append(need)
            # This corner sensitivity is diagnostic, not a substitute target or
            # a legal/normative acceptance tolerance. Keep strict failures.
            corners = [calc.gain_utilization(g, l, 1+t/15) for g, l, t in itertools.product(
                [gains-.5, gains+.5], [loss-.5, loss+.5], [tau-.05, tau+.05])]
            row = check('RD1 '+name, f'gain_utilization.month{i+1}', eta,
                        target['eta'][i], '', 'supplied_monthly_boundaries', ['loss', 'gains', 'tau'])
            row['rounding_corner_range'] = [min(corners), max(corners)]
            row['rounding_corner_overlaps_printed_interval'] = min(corners) < number(target['eta'][i])+.0005 and max(corners) > number(target['eta'][i])-.0005
            checks.append(row)
            checks.append(check('RD1 '+name, f'continuous_balance_need.month{i+1}', need,
                                target['heating'][i], 'kWh', 'continuous_kernel_diagnostic',
                                ['monthly_heat_loss', 'monthly_heat_gains', 'monthly_time_constant']))
            capacity_tau = inputs['net_floor_area_m2']*inputs['capacity_j_m2k']/(
                3600*(boundaries['htr'][i]+boundaries['hve'][i]))
            checks.append(check('RD1 '+name, f'time_constant.month{i+1}', capacity_tau,
                                str(tau), 'h', 'supplied_transfer_coefficients', ['Ht', 'Hv']))
            # Separate downstream production system test; NOT a new heat-need result.
            q = boundaries['system_heating_need_kwh'][i]
            distributed = calc.system_delivery(q, 1, inputs['heating_distribution'] if name == 'actual' else .9,
                                               inputs['heating_emission'])
            if name == 'actual':
                a, b = inputs['heating_shares']
                heat = a*distributed+calc.system_delivery(b*distributed, inputs['backup_efficiency'], 1, 1)
                electricity = (calc.system_delivery(a*distributed, inputs['hp_heating_cop'], 1, 1)
                               +calc.system_delivery(b*distributed, inputs['backup_efficiency'], 1, 1))
            else:
                heat = calc.system_delivery(distributed, .92, 1, 1)
                electricity = 0.
            for key, value in [('heating_thermal', heat), ('heating_electric', electricity)]:
                checks.append(check('RD1 '+name, f'{key}.month{i+1}', value, target[key][i],
                                    'kWh', 'supplied_heat_need_system_chain', ['DEKSOFT heating need']))
        # Heating row starts with Uem, then need, consumption, auxiliary, total.
        vendor_need = number(targets['annual'][name]['vytápění'][1])
        diagnostics[name] = dict(continuous_kernel_kwh=math.fsum(needs),
            vendor_heating_need_kwh=vendor_need, difference_kwh=math.fsum(needs)-vendor_need,
            difference_percent=100*(math.fsum(needs)/vendor_need-1),
            monthly_kernel_kwh=needs,
            zero_heating_season_months=[i+1 for i, v in enumerate(target['heating_fraction']) if number(v) == 0],
            not_a_full_building_recalculation=True,
            interpretation='Production gain-utilization function with imported DEKSOFT monthly losses/gains/tau; current continuous kernel retains summer residuals. Ground, solar, infiltration and heating-season calculation are not independently reproduced.')
    ref = targets['annual']['reference']
    reference_case = inputs['reference_primary_boundary']
    primary = cz.reference_primary(cz.ReferencePrimary.model_validate(reference_case))
    checks.append(check('RD1 reference', 'nonrenewable_primary.annual',
                        primary['nonrenewable_primary_reference_kwh'], ref['celkem primární neob. energ.'][3],
                        'kWh', 'reference_primary_accounting', ['DEKSOFT reference delivered energies', 'DEKSOFT reference heating need']))
    checks.append(check('RD1 reference', 'reduction_percent', primary['reduction_percent'], '41,0', '%',
                        'reference_primary_accounting', ['DEKSOFT reference heating need']))
    return dict(checks=checks, diagnostics=diagnostics, water_totals=water_totals,
                reference_primary_input=reference_case, reference_primary_result=primary,
                exterior_reference_input=reference_envelope_case,
                exterior_reference_result=exterior_reference)


def report(result):
    e = html.escape
    rows = ''.join(f'<tr><td>{e(x["case"])}</td><td>{e(x["metric"])}</td>'
                   f'<td>{x["calculated"]:.6f}</td><td>{e(x["printed"])}</td>'
                   f'<td>{x["difference"]:+.6f}</td><td>{e(x["strict_status"])}</td>'
                   f'<td>{e(x["scope"])}</td></tr>' for x in result['checks'])
    heat = ''.join(f'<tr><td>{e(k)}</td><td>{v["continuous_kernel_kwh"]:.2f}</td>'
                   f'<td>{v["vendor_heating_need_kwh"]:.2f}</td><td>{v["difference_percent"]:+.3f} %</td></tr>'
                   for k, v in result['diagnostics'].items())
    return f'''<!doctype html><html lang="cs"><meta charset="utf-8">
<title>RE:BUILD × DEKSOFT — skutečný vzor RD1</title>
<style>body{{font:16px/1.55 system-ui;max-width:1350px;margin:35px auto;padding:24px;color:#203330}}h1{{font-size:30px}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{padding:8px;border-bottom:1px solid #d7dfdc;text-align:left}}th{{background:#edf3f0}}.note{{padding:20px;background:#fff0d7;border-left:5px solid #be7523}}img{{max-width:100%;border:1px solid #ccd9d3}}code{{background:#edf3f0;padding:3px}}a{{color:#125e60}}</style>
<h1>RE:BUILD × DEKSOFT: vzorový rodinný dům</h1>
<p>21. 10. 2026 · ENERGETIKA 8.1.4 · 001_RD1 (MĚS_52016) v3.dkp · EN ISO 52016-1 · 264/2020 (222/2024) · ČSN 73 0540-2:2025</p>
<p class="note"><b>Úplná shoda PENB není potvrzena.</b> Teplá voda se přepočítává od skutečných vstupů. Referenční primární energie a soustavy používají výslovně převzaté mezivýsledky. Tepelná bilance níže je test produkčního součinitele využití a navazujícího vztahu s převzatými měsíčními ztrátami, zisky a časovou konstantou; není nezávislým výpočtem celé budovy.</p>
<h2>Co vyšlo</h2><p>TV od objemů a teplot: <b>{result['water_totals']['useful']:.4f} kWh/rok</b> proti 3 153,1. Po emisi, rozvodu, zásobníku a dvou zdrojích: <b>{result['water_totals']['thermal']:.4f} kWh/rok</b> proti 3 834,7. Referenční primární energie: <b>{result['reference_primary_result']['nonrenewable_primary_reference_kwh']:.4f} kWh/rok</b> proti 12 988. Jde o různé rozsahy testu popsané v tabulce.</p>
<h2>Rozdíl měsíčního bilančního jádra</h2>
<table><tr><th>Budova</th><th>Náš průběžný vztah [kWh]</th><th>DEKSOFT [kWh]</th><th>Odchylka</th></tr>{heat}</table>
<p>U hodnocené budovy má DEKSOFT v květnu–srpnu nulový otopný podíl i potřebu. Náš průběžný vztah ponechává malé kladné zbytky. U referenční budovy je rozdíl výrazný v červenci. Jde o konkrétní rozdíl postupu pro otopné období. Menší rozdíly ostatních měsíců nelze bez nezaokrouhlených mezivýsledků jednoznačně připsat implementaci. Cíle ani parametry nebyly doladěny na shodu.</p>
<h2>Co brání plnému porovnání stejného zadání</h2><ul>
<li>Měsíční adaptér přijímá pouze venkovní plochy; vzor má zemní podlahu s okrajovou svislou izolací. Ta se nenahrazuje venkovní stěnou.</li>
<li>Vzor má proměnný měsíční prostup, infiltraci i zisky z osvětlení. Náš měsíční adaptér přijímá skalární průtok, přestupy a vnitřní zisky.</li>
<li>Je třeba doplnit/ověřit určení délky otopného období a letních zbytků podle stejné metody.</li>
<li>Celé OZE/FVE, světlo, pomocné příkony, vazba zdrojů a klasifikace celé budovy nejsou tímto testem reprodukovány.</li></ul>
<p>Účinná kapacita je 165 kJ/(m²K) vztažených k <b>161 m² čisté plochy</b>; energeticky vztažná plocha je 192 m². Tyto dvě plochy nelze zaměnit.</p>
<h2>Všechny přepočty</h2><p>Souhrn: {e(json.dumps(result['counts'],ensure_ascii=False))}. Pass znamená shodu zaokrouhlení na vytištěnou přesnost dané buňky. Fail zůstává zachován i při možném vlivu zaokrouhlených operandů. Není to normativní přejímací tolerance ani počet validovaných metod.</p>
<table><tr><th>Případ</th><th>Veličina</th><th>Náš přepočet</th><th>DEKSOFT</th><th>Rozdíl</th><th>Striktní stav</th><th>Rozsah</th></tr>{rows}</table>
<h2>Podklady a reprodukce</h2><p><a href="verification.json">Výsledky JSON</a> · <a href="../../validation/penb/deksoft-live-2026-10-21/inputs.json">Oddělené vstupy</a> · <a href="../../validation/penb/deksoft-live-2026-10-21/expected.json">Původní cíle</a> · <a href="../../validation/penb/deksoft-live-2026-10-21/source-manifest.json">Otisky originálů a kódu</a></p>
<p><code>.venv/bin/python scripts/validate_penb_deksoft_live.py</code> spouští současné produkční funkce; neupravuje budovy, očekávané hodnoty ani výpočetní jádro. DKP zůstává originálním šifrovaným souborem výrobce a nerozšifrovává se.</p>
<img alt="Skutečný základní přehled vypočtený v DEKSOFTu" src="../../validation/penb/deksoft-live-2026-10-21/rd1-overview.png">
</html>'''


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    inputs, expected = extract()
    for name, value in [('inputs.json', inputs), ('expected.json', expected)]:
        (DATA/name).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n')
    result = run(inputs, expected)
    result.update(vendor_version='8.1.4', full_same_input_status='unsupported_input',
                  full_penb_validated=False, engine_modified=False, can_issue=False)
    result['counts'] = dict(Counter(x['strict_status'] for x in result['checks']))
    result['roundoff_boundary_failures'] = sum(c['binary_roundoff_at_printed_rounding_boundary'] for c in result['checks'])
    manifest = dict(captured_on='2026-10-21', source='Authenticated DEKSOFT UI; vendor training sample',
                    source_url='https://deksoft.eu/codek/', result_archive_id='1006607',
                    native_input_encrypted=True,
                    files={p.name:dict(bytes=p.stat().st_size, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                           for p in sorted(DATA.iterdir()) if p.name != 'source-manifest.json'},
                    implementations={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in
                        [ROOT/'backend/penb_normative.py', ROOT/'backend/penb_czech.py', Path(__file__)]})
    (DATA/'source-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')
    (OUT/'verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    (OUT/'index.html').write_text(report(result))
    print(json.dumps({k: result[k] for k in ['counts', 'water_totals', 'diagnostics', 'full_same_input_status']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
