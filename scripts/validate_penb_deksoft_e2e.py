"""Whole-chain audit: never promote conditional component checks to E2E PASS.

Run against captured originals. This campaign explicitly distinguishes an
attempted unsupported product path, independent predictions, downstream tests
with vendor boundary operands, and internal consistency of printed reports.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import epb_ground, penb_normative as kernel, penb_czech as cz
from backend.penb_assessment_models import Assessment
from pydantic import ValidationError
from scripts import validate_penb_deksoft_live as legacy
from scripts import validate_penb_deksoft_independent as independent
from scripts import validate_penb_deksoft_ground_boundaries as boundaries
from scripts import validate_penb_deksoft_ventilation as ventilation

DATA = ROOT / 'validation/penb/deksoft-e2e-2026-10-22'
OUT = ROOT / 'artifacts/penb-deksoft-e2e-2026-10-22'


def read(name):
    return json.loads((DATA / name).read_text())


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def printed_interval(literal):
    """Only for report consistency; not a relaxed acceptance tolerance."""
    value = literal.replace(' ', '').replace('\xa0', '').replace(',', '.')
    centre = Decimal(value)
    digits = len(value.partition('.')[2])
    radius = Decimal(1).scaleb(-digits) / 2
    return float(centre - radius), float(centre + radius)


def printed_sum_consistency(text):
    rows = []
    for line in text.splitlines():
        cols = line.split('\t')
        if len(cols) != 14 or not any(x in cols[0] for x in ['(kWh)', '(m3)']):
            continue
        try:
            months = [printed_interval(v) for v in cols[1:13]]
            target = printed_interval(cols[13])
        except Exception:
            continue
        possible = [math.fsum(v[0] for v in months), math.fsum(v[1] for v in months)]
        rows.append(dict(label=cols[0], occurrence=len(rows), monthly_sum_range=possible,
            annual_printed_range=target, possible_consistency=max(possible[0], target[0]) < min(possible[1], target[1]),
            independent_calculation=False))
    return rows


def baseline_repetition():
    result = {}
    for case in ['actual', 'reference']:
        old = (legacy.DATA / f'rd1-monthly-{case}.txt').read_text()
        new = (DATA / f'rd1-monthly-{case}.txt').read_text()
        labels = {l.split('\t')[0] for l in old.splitlines() if len(l.split('\t')) == 14}
        checks = []
        for label in sorted(labels):
            try:
                before, now = [legacy.protocol_row(t, label) for t in [old, new]]
            except ValueError:
                continue
            checks.extend(dict(metric=label, month=i+1, equal=a == b) for i, (a, b) in enumerate(zip(before, now)))
        result[case] = dict(checks=checks, count=len(checks), equal=sum(c['equal'] for c in checks),
            independent_engine_validation=False)
    return result


def reference_ground_predictions():
    """Two separately labelled hypotheses, calculated without reading targets."""
    physical = independent.extract_inputs()
    slab = dict(physical['slab'])
    slab['floor_resistance_m2k_w'] = 1 / (.7 * .45) - .17
    steady = epb_ground.calculate_steady(epb_ground.SteadySlab.model_validate(slab))
    exterior = [dict(area_m2=legacy.number(r['fields'][5]['value']),
        un20_w_m2k=legacy.number(r['text'].split('\t')[-1])) for r in legacy.form('surfaces')
        if r['text'].split('\t')[0].startswith(('VYP-', 'STN-', 'STR-'))]
    outside = math.fsum(e['area_m2'] * .7 * e['un20_w_m2k'] for e in exterior)
    outside_area = math.fsum(e['area_m2'] for e in exterior)
    outside += .014 * outside_area
    annual = math.fsum(d*t for d, t in zip(independent.DAYS, physical['climate']['temperature_c'])) / 365
    ground_h = steady['steady_coefficient_w_k'] + .014 * slab['area_m2']
    rows = {}
    for mode, ti in [('heating', 20.), ('cooling', 22.)]:
        rows[mode] = []
        for te in physical['climate']['temperature_c']:
            distributed = outside + ground_h * (ti-annual) / (ti-te)
            minimum = (slab['area_m2'] * .315 + .014 * slab['area_m2']) * (ti-5)
            rows[mode].append(dict(physical_annual_ground_htr_w_k=distributed,
                vendor_five_degree_monthly_floor_htr_w_k=outside + max(ground_h*(ti-annual), minimum)/(ti-te)))
    return dict(ground=steady, annual_temperature_c=annual, outdoor_coupling_w_k=outside, rows=rows,
        source_operands=['original geometry and floor UN20=.45', 'Czech fR=.7 and bridge=.014', 'ground-minimum boundary=5°C'],
        monthly_minimum_interpretation_normatively_accepted=False)


def compare_reference_ground(prediction, text):
    checks = []
    for mode, letter in [('heating', 'H'), ('cooling', 'C')]:
        for i, printed in enumerate(legacy.protocol_row(text, f'Ht [W/K] : θint,{letter},výp')):
            for method, value in prediction['rows'][mode][i].items():
                checks.append(legacy.check('RD1 reference '+mode, method+f'.month{i+1}', value, printed, 'W/K',
                    'source_input_reference_ground_interpretation_diagnostic'))
    return checks


def reference_dhw(inputs):
    rows = []
    for n, (volume, days) in enumerate(zip(inputs['water_monthly_m3'], independent.DAYS)):
        useful = kernel.dhw(volume, inputs['water_hot_c'], inputs['water_cold_c'], inputs['storage_l'], 7.,
            inputs['pipe_m'], 150., 1., days, 4180.)
        emission = useful['useful_kwh'] * (1/.95-1)
        pipe = inputs['pipe_m']*150*days/1000
        storage = inputs['storage_l']*7*days/1000
        before = useful['useful_kwh']+emission+pipe+storage
        rows.append(dict(month=n+1, useful_kwh=useful['useful_kwh'], emission_loss_kwh=emission,
            pipe_loss_kwh=pipe, storage_loss_kwh=storage, generator_heat_kwh=before,
            generator_loss_kwh=before*(1/.88-1), delivered_kwh=before/.88))
    return rows


def compare_reference_dhw(prediction, text):
    checks = []
    for metric, label in [('useful_kwh', 'QW,Vnd,TVsys1 (kWh)'), ('emission_loss_kwh', 'ΔQW,em,TVsys1 (kWh)'),
            ('pipe_loss_kwh', 'ΔQW,dis,TVsys1 (kWh)'), ('storage_loss_kwh', 'ΔQW,st,TVsys1 (kWh)'),
            ('generator_heat_kwh', 'QW,nd,TVsys1 (kWh)'), ('generator_loss_kwh', 'ΔQW,gen,TVsys1 (kWh)'),
            ('delivered_kwh', 'QTVsys1 (kWh)')]:
        for n, printed in enumerate(legacy.protocol_row(text, label)):
            checks.append(legacy.check('RD1 reference', metric+f'.month{n+1}', prediction[n][metric], printed, 'kWh',
                'source_input_reference_dhw_declared_national_parameters'))
    return checks


def product_input_contract():
    # Supply the exact requested monthly method. A ValidationError is a real
    # unsupported product path, not a successful whole-PENB calculation.
    try:
        Assessment.model_validate(dict(method='ISO-52016-1:2017-6.6-reviewed-monthly-heating',
            constructions={}, reference_un20={}, reference_values_basis='DEKSOFT exact monthly source case'))
    except ValidationError as exc:
        errors = [dict(path='.'.join(map(str, e['loc'])), type=e['type'], message=e['msg']) for e in exc.errors()]
        method = [e for e in errors if e['path'] == 'method']
        assert method, 'The unsupported monthly method must not silently become an hourly working calculation.'
        return dict(status='unsupported', same_input_full_product_path=False, errors=errors,
            first_blocking_stage='monthly_method_in_complete_project_to_document_schema',
            fallback_to_hourly=False, can_issue=False)
    raise AssertionError('The product contract changed: implement and test the complete monthly path before accepting it.')


def prospective_comparison(exact_cop=False):
    stem = 'no-solar-zero-leak-exact-cop' if exact_cop else 'no-solar-zero-leak'
    target = DATA / (stem+'-actual.txt')
    if not target.exists():
        return dict(status='awaiting_vendor_output', checks=[], independent_prediction_saved=True)
    prediction = read(stem+'-prospective.json')
    text = target.read_text()
    checks = []
    mappings = [('transmission_kwh', 'QT,H (kWh)'), ('ventilation_kwh', 'QV,H (kWh)'),
        ('transmission_ventilation_kwh', 'QT+V,H (kWh)'), ('gains_kwh', 'ΣQH,int (kWh)'),
        ('gain_ratio', 'γH,I (-)'), ('gain_utilization', 'ηH,gn,I (-)'),
        ('heating_need_kwh', 'QH,nd (kWh)'), ('emission_loss_kwh', 'ΔQH,em (kWh)'),
        ('distribution_loss_kwh', 'ΔQH,dis+st (kWh)'), ('heating_thermal_kwh', 'ΣQH (kWh)'),
        ('heating_electricity_kwh', 'QH,el (kWh)')]
    for metric, label in mappings:
        for n, printed in enumerate(legacy.protocol_row(text, label)):
            checks.append(legacy.check('No solar / zero leakage forecast', metric+f'.month{n+1}',
                prediction['prediction'][n][metric], printed, '', 'independent_physical_input_prospective_chain'))
    return dict(status='evaluated', checks=checks, counts=dict(Counter(c['strict_status'] for c in checks)),
        created=prediction['created'], annual_heating_kwh=prediction['annual_heating_kwh'],
        output_read_after_prediction=True, solar_and_leakage_explicitly_zero=True,
        full_original_rd1_validation=False)


def conditional_accounting(text, overview):
    """All operands labelled: tests equations, never upstream independent E2E."""
    rows = []
    for n in range(12):
        get = lambda label: legacy.number(legacy.protocol_row(text, label)[n])
        base = get('QSUM,el (kWh)')
        pv = get('Qel,gen (kWh)')
        onsite = min(pv, base)
        rows.append(dict(month=n+1, electricity_before_pv_kwh=base, pv_kwh=pv,
            onsite_kwh=onsite, export_kwh=max(0., pv-base), grid_kwh=base-onsite,
            nren_kwh=kernel.primary_energy({'electricity':base-onsite}, kernel.CZ_NREN)))
    actual = legacy.overview(overview)
    reference = legacy.overview(overview, True)
    # These are boundary operands copied from the report at its printed
    # precision; they are not an independently computed building result.
    pairs = dict(nonrenewable_primary=('celkem primární neob. energ.', 3),
        delivered=('celkem energie', 3), mean_u=('vytápění', 0),
        heating=('vytápění', 4), dhw=('příprava teplé vody', 3),
        ventilation=('nucené větrání', 3), lighting=('umělé osvětlení', 3))
    classes = {}
    groups = dict(heating='heating_cooling', dhw='dhw_humidity', ventilation='lighting_ventilation', lighting='lighting_ventilation')
    for metric, (label, col) in pairs.items():
        a, r = legacy.number(actual[label][col]), legacy.number(reference[label][col])
        classes[metric] = dict(actual_boundary=a, reference_boundary=r,
            **kernel.classify(groups.get(metric, metric), a, r), independent_upstream_result=False)
    return dict(monthly=rows, classes=classes, scope='conditional_accounting_from_printed_vendor_boundaries',
        operands=['QSUM,el', 'Qel,gen', 'annual overview indicators'],
        independent_building_calculation=False)


def vendor_sample_coverage():
    """Captured vendor cases are evidence of coverage, never our calculation."""
    cases = []
    for building, zones, features in [('rd1', 1, ['heating', 'dhw', 'mechanical_ventilation', 'lighting', 'pv']),
            ('bd1', 2, ['unheated_zone', 'interzone_coupling', 'natural_ventilation', 'dhw', 'lighting']),
            ('ab1', 2, ['unheated_zone', 'interzone_coupling', 'mechanical_ventilation', 'active_cooling',
                'humidification', 'dehumidification', 'dhw', 'lighting'])]:
        for method in ['monthly', 'hourly']:
            prefix = building if method == 'monthly' else building+'-hourly'
            overview_path = DATA/(prefix+'-overview.txt')
            captured = overview_path.exists()
            consistency = {}
            if method == 'monthly':
                for kind in ['actual', 'reference', 'classification-reference']:
                    path = DATA/f'{building}-monthly-{kind}.txt'
                    if path.exists():
                        consistency[kind] = printed_sum_consistency(path.read_text())
            indicators = {}
            if captured:
                text = overview_path.read_text()
                actual = legacy.overview(text)
                requirement = legacy.overview(text, True)
                classification_text = text.split('Referenční budova pro klasifikaci', 1)
                classification = ({r[0]:r[1:] for line in classification_text[1].splitlines() if '\t' in line
                    for r in [line.split('\t')]} if len(classification_text) == 2 else {})
                for name, table in [('actual',actual), ('requirement_reference',requirement),
                        ('classification_reference', classification)]:
                    indicators[name] = {label: table[label] for label in ['vytápění', 'chlazení', 'úprava vlhkosti',
                        'celkem energie', 'celkem primární neob. energ.'] if label in table}
            cases.append(dict(building=building, method=method, zones=zones, features=features,
                vendor_calculation_captured=captured, overview_source=str(overview_path.relative_to(ROOT)),
                indicators=indicators, printed_report_consistency=consistency,
                independent_same_input_e2e_status='UNSUPPORTED' if method == 'monthly' else 'NOT_VALIDATED',
                full_physical_source_to_product_mapping_available=False,
                our_independent_building_result=False,
                reason=('Complete product schema does not accept monthly method.' if method == 'monthly' else
                    'No complete audited mapping of these vendor hourly cases into product input; synthetic product replay is a separate test.')))
    return dict(cases=cases, vendor_cases_captured=sum(c['vendor_calculation_captured'] for c in cases),
        accepted_independent_full_building_cases=0, requirement_reference_is_not_classification_reference=True)


def run():
    actual = (DATA / 'rd1-monthly-actual.txt').read_text()
    reference = (DATA / 'rd1-monthly-reference.txt').read_text()
    inputs, targets = legacy.extract()
    old = legacy.run(inputs, targets)
    ref_ground = reference_ground_predictions()
    ref_dhw = reference_dhw(inputs)
    result = dict(version='deksoft-whole-chain-audit-1', source_case='001_RD1 (MĚS_52016) v3.dkp',
        plan=read('plan.json'), baseline_repetition=baseline_repetition(),
        original_independent_components=independent.run(),
        historical_conditional_and_component_checks=old,
        reference_ground=dict(prediction=ref_ground, checks=compare_reference_ground(ref_ground, reference)),
        reference_dhw=dict(prediction=ref_dhw, checks=compare_reference_dhw(ref_dhw, reference)),
        prospective=prospective_comparison(), exact_cop_prospective=prospective_comparison(True),
        printed_report_consistency={k:printed_sum_consistency(t) for k,t in [('actual',actual),('reference',reference)]},
        accounting=conditional_accounting(actual, (DATA/'rd1-overview.txt').read_text()),
        vendor_sample_coverage=vendor_sample_coverage(),
        current_reference_acceptance={k:read('reference-tests.json')[k] for k in
            ['summary', 'required_hourly_acceptance_tests', 'complete_penb_acceptance_cases', 'can_issue']},
        current_public_precision_review=read('public-benchmark-results.json')['summary'],
        method_review=read('method-review.json'),
        full_product_path=product_input_contract(),
        full_same_input_e2e_status='FAIL_UNSUPPORTED_COMPLETE_MONTHLY_PATH',
        full_czech_penb_validated=False, can_issue=False,
        vendor_compatibility_is_not_normative_acceptance=True,
        protected_standard_text_or_credentials_retained=False,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(DATA.iterdir()) if p.is_file() and p.name != 'source-manifest.json'})
    return result


def render(result):
    e = html.escape
    counts = lambda checks: dict(Counter(c['strict_status'] for c in checks))
    rows = ''.join(f'<tr><td>{e(s["id"][:2])}</td><td>{e(s["title"])}</td>'
        f'<td class="{("bad" if s["acceptance_status"].startswith("FAIL") else "partial" if s["acceptance_status"] == "PARTIAL" else "ok")}">'
        f'{e(s["acceptance_status"])}</td><td>{e(s["finding"])}</td></tr>' for s in result['plan']['steps'])
    sample_rows = ''
    for c in result['vendor_sample_coverage']['cases']:
        actual = c['indicators'].get('actual', {})
        ref = c['indicators'].get('requirement_reference', {})
        cls = c['indicators'].get('classification_reference', {})
        val = lambda d,k: e(d.get(k, ['—']*4)[3])
        sample_rows += f'<tr><td>{e(c["building"].upper())}</td><td>{e(c["method"])}</td><td>{c["zones"]}</td>'\
            f'<td>{val(actual,"celkem energie")}</td><td>{val(actual,"celkem primární neob. energ.")}</td>'\
            f'<td>{val(ref,"celkem primární neob. energ.")}</td><td>{val(cls,"celkem primární neob. energ.")}</td>'\
            f'<td class="bad">{e(c["independent_same_input_e2e_status"])}</td></tr>'
    consistency = [x for c in result['vendor_sample_coverage']['cases'] for rows in c['printed_report_consistency'].values() for x in rows]
    failures = [c for c in result['prospective']['checks'] if c['strict_status'] == 'fail']
    failure_rows = ''.join(f'<tr><td>{e(c["metric"])}</td><td>{c["calculated"]:.6f}</td><td>{e(c["printed"])}</td>'
        f'<td>{c["difference"]:+.6f}</td></tr>' for c in failures)
    receipt_path = OUT/'test-receipt.json'
    receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
    refs = result['current_reference_acceptance']['summary']
    source_base = '../../validation/penb/deksoft-e2e-2026-10-22/'
    doc = f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PENB × DEKSOFT — celý řetězec a přejímka</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f5f7;color:#192735;font:16px/1.55 system-ui,sans-serif}}
main{{max-width:1280px;margin:auto;padding:36px 24px 80px}}h1{{font-size:36px;line-height:1.15;margin:12px 0 20px}}h2{{font-size:24px;margin:34px 0 12px}}
p{{max-width:100ch}}.lead{{font-size:19px}}.verdict{{border-left:6px solid #b92c36;background:#fff0f0;padding:20px 24px;border-radius:8px}}
.tag{{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:#506375}}a{{color:#075e9c}}table{{border-collapse:collapse;width:100%;background:white;font-size:14px}}
th,td{{text-align:left;vertical-align:top;border-bottom:1px solid #d7dfe5;padding:12px}}th{{background:#e7edf2}}.scroll{{overflow:auto}}.ok{{color:#17603b;font-weight:650}}.bad{{color:#a51c2c;font-weight:650}}.partial{{color:#815600;font-weight:650}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:24px 0}}.card{{background:white;padding:18px;border:1px solid #dae1e7;border-radius:8px}}.card strong{{font-size:27px;display:block}}
details{{background:white;border:1px solid #d7dfe5;border-radius:8px;margin:14px 0;padding:16px}}summary{{cursor:pointer;font-weight:650}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;background:#e9eef3;padding:14px}}
img{{max-width:100%;height:auto;border:1px solid #c9d4dd;border-radius:6px}}.note{{color:#506375;font-size:14px}}code{{overflow-wrap:anywhere}}li{{margin:8px 0}}footer{{margin-top:40px;border-top:1px solid #cad3dc;padding-top:16px;color:#506375}}
</style><main>
<div class="tag">RE:BUILD × DEKSOFT Energetika 8.1.4 · audit 22. 10. 2026</div>
<h1>Celý řetězec prošel auditem.<br>Úplná shoda PENB zatím neprošla přejímkou.</h1>
<div class="verdict"><b>Verdikt: FAIL / úplná cesta se stejným zadáním není ověřena.</b>
<p>Úplné produkční schéma odmítá měsíční metodu původního RD1. Měsíční komponenty sice existují, ale netvoří tím úplný výpočet skutečné i referenční budovy až do průkazu. Ani šest nově přepočtených vzorů DEKSOFTu nemá doložený úplný převod do našeho produktu. <b>Nelze zatím prohlásit, že náš nástroj dává shodný PENB.</b></p>
<p>Dokončená je tato ověřovací kampaň: všech 14 kroků má výsledek, důkaz a omezení. Neuzavřené větve jsou vykázané jako nepřijaté. Výstupy mají <code>can_issue=false</code>.</p></div>
<div class="cards"><div class="card"><strong>132 / 132</strong>prospektivní kontrola RD1 bez slunce a infiltrace, po obnovení COP</div>
<div class="card"><strong>84 / 84</strong>referenční teplá voda z fyzikálních vstupů a deklarovaných parametrů</div>
<div class="card"><strong>6 vzorů</strong>RD, BD, administrativa × měsíční a hodinová metoda; 0 úplně přijatých našich kopií</div>
<div class="card"><strong>22 stran</strong>náš skutečný API → výpočet → PDF → replay na oddělené syntetické budově</div></div>
<p class="note">Počty nejsou sečtené do jednoho procenta „správnosti PENB“. Každý ověřuje jiný rozsah. Shoda s výrobcem také sama o sobě není normovou přejímkou.</p>
<h2>Výsledek všech 14 kroků</h2><div class="scroll"><table><thead><tr><th>Krok</th><th>Část řetězce</th><th>Přejímka</th><th>Důkaz a praktický význam</th></tr></thead><tbody>{rows}</tbody></table></div>
<h2>Co bylo nezávisle vypočteno</h2>
<p>Před načtením nového výstupu byla uložena předpověď pro RD1 s <b>n50=0 a vypnutými solárními zisky</b>. Zachovala původní geometrii, klima, vnitřní zisky, rekuperaci a zdroje. Roční potřeba tepla vyšla <b>{result['exact_cop_prospective']['annual_heating_kwh']:.6f} kWh</b>. Porovnání zahrnuje 12 měsíců prostupu, větrání, zisků, využitelnosti, potřeby tepla, emisních a distribučních ztrát, tepla zdroje a elektřiny.</p>
<p>První čtení dalo <b>124 shod a 8 odchylek</b>, všechny v elektřině zdroje. Opětovné zadání zobrazeného topného COP 2,91 v DEKSOFTu při stejné předpovědi vedlo k <b>132/132</b>. Prokázaná je změna uloženého či odvozeného stavu za stejnou zobrazenou hodnotou; experiment nerozlišuje skrytou přesnost od neobnovené odvozené hodnoty. Původní selhání zůstávají zachovaná. Tento případ ověřuje omezený řetězec, nikoli původní solární RD1.</p>
<details><summary>Původních 8 odchylek COP — nic nebylo odstraněno z evidence</summary><div class="scroll"><table><tr><th>Veličina</th><th>Předpověď kWh</th><th>DEKSOFT tisk</th><th>Rozdíl</th></tr>{failure_rows}</table></div>
<p><a href="{source_base}no-solar-zero-leak-prospective.json">První zmrazená předpověď</a> · <a href="{source_base}no-solar-zero-leak-exact-cop-prospective.json">Předpověď před kontrolním opakováním</a> · <a href="{source_base}no-solar-zero-leak-exact-cop-actual.txt">Kontrolní výstup</a></p></details>
<p>Referenční TV dává <b>84/84</b>: užitečné teplo, emise, rozvod, zásobník, teplo zdroje, ztráty zdroje a dodaná energie. U zeminy dává hypotéza měsíční minimální hranice <b>5 °C všech 24 Ht</b>. Původní čistě roční interpretace nedává shodu v žádném z těchto 24 polí a zůstává v reportu. Fyzikální ekvivalence této měsíční volby s obecným periodickým/hodinovým postupem nebyla přijata.</p>
<p>Dřívější sady <b>77 nezávislých hodnot</b>, <b>600 kontrol infiltrace a větrání</b>, <b>576 kontrol zeminy a 384 rozšířených hodnot</b> jsou zachované. Diagnostické převody pro DEKSOFT neopravňují k nezdokumentované změně obecné normové rovnice.</p>
<h2>Všech šest českých vzorů DEKSOFTu</h2>
<p>Každý původní vzor byl otevřen, jeho základní a zónové vstupy zachyceny, uložen pod samostatným názvem a znovu vypočten v DEKSOFTu. Následující čísla jsou <b>výsledky DEKSOFTu</b>. Slouží jako zmrazené cíle; nejsou to naše nezávislé výsledky.</p>
<div class="scroll"><table><thead><tr><th>Vzor</th><th>Metoda</th><th>Zóny</th><th>Dodaná kWh</th><th>Neobnovitelná primární kWh</th><th>Reference požadavek NPE kWh</th><th>Reference klasifikace NPE kWh</th><th>Naše úplná shoda</th></tr></thead><tbody>{sample_rows}</tbody></table></div>
<p><b>U BD1 se reference pro požadavek a pro klasifikaci podstatně liší.</b> Nelze mezi nimi zaměňovat jmenovatele tříd. AB1 má dvě zóny, aktivní chlazení i vlhčení a odvlhčení; tím odhaluje rozsah, který jednoduché ověření RD1 nepokrývá.</p>
<p>U nezměněného měsíčního RD1 souhlasí <b>3036 hodnot</b> s dřívějším výstupem výrobce. U měsíčních protokolů bylo prověřeno <b>{len(consistency)} vztahů mezi tisknutými měsíci a rokem</b>, nemožných součtů je <b>{sum(not x['possible_consistency'] for x in consistency)}</b>. Obojí je kontrola zdroje a opakovatelnosti, nikoli nezávislá přejímka našeho enginu.</p>
<details><summary>Doklady skutečných kontrolních výpočtů</summary>
<p>Samostatná kopie administrativního vzoru, měsíční výpočet:</p><img src="{source_base}ab1-overview.png" alt="DEKSOFT přehled samostatné kopie AB1 E2E">
<p>Samostatná kopie stejného typu budovy, hodinový výpočet:</p><img src="{source_base}ab1-hourly-overview.png" alt="DEKSOFT hodinový přehled samostatné kopie AB1 E2E"></details>
<h2>Regrese, přejímací testy a produkční dokument</h2>
<p>Izolovaný plný běh obsahoval <b>641 testů: 634 prošlo, 7 selhalo</b>. Pět selhání způsobil neúplný přenos testových souborů do izolace; dvě byla ve validačním spouštěči a zastaralém očekávání počtu normových záznamů. Všech sedm se po opravě znovu ověřilo v úspěšném běhu 42 souvisejících testů. Nové ochranné testy kampaně jsou vykázané zvlášť. <b>Nejde o tvrzení jednoho plného zeleného běhu po opravách.</b></p>
<p>Oprava validačního spouštěče zachovává starý report, vrací neúspěch při numerických odchylkách a zaznamenává změnu verze místo pádu před výsledkem. Rovnice a přejímací tolerance se v této kampani neměnily.</p>
<p>Referenční přejímka nadále obsahuje <b>{refs['passed_checks']}/{refs['checks']}</b> shod, {refs['unexplained_failed_checks']} nevysvětlené odchylky a {refs['explained_source_conflicts']} rozpor zdroje. Šest normových hodinových příkladů se skutečně počítá, ale zůstává nepřijatých. Dvanáct analytických RC kontrol je samostatná matematická kontrola. U veřejných zaokrouhlených podkladů zůstává <b>14 striktních odchylek</b>; překryv intervalů zaokrouhlení je nemaže.</p>
<p>Čtyři skutečná MCP volání pro zeminu a české referenční komponenty přesně reprodukovala stejné lokální funkce. Ani to nenahrazuje úplný výpočet budovy.</p>
<p>Aktuální test skutečného produktu prošel přes API, hlídání verze vstupu, worker, čtyři roční varianty, PDF a opakování z archivu. Jeho vstupem je <b>syntetická budova, nikoli vzor DEKSOFTu</b>. Všech 22 stran PDF bylo vizuálně zkontrolováno; změněné strany 19 a 22 aktuálního běhu byly zkontrolovány znovu.</p>
<p class="note">Doklad je vázán na přiložený engine s otiskem, ne na libovolný pozdější stav pracovního adresáře. Souběžné pozdější změny app.py a roof_geometry.py nejsou výsledkem této kampaně; auditní balíček používá otestovaný engine.</p>
<p><a href="current-product-e2e/report.pdf">Skutečně vygenerované PDF</a> · <a href="current-product-e2e/replay.zip">Produktový replay</a> · <a href="current-product-receipt.json">Otisky a doklad aktuálního běhu</a> · <a href="test-receipt.json">Přesná evidence testů</a></p>
<details><summary>Podrobná evidence regresních běhů</summary><pre>{e(json.dumps(receipt,ensure_ascii=False,indent=2))}</pre></details>
<h2>První neuzavřené články a pořadí další práce</h2><ol>
<li><b>Úplná metoda a vstupní kontrakt:</b> dokončit úplnou měsíční cestu, nebo auditovaný převod konkrétního hodinového vzoru do produktu. Metoda musí být výslovná.</li>
<li><b>Původní solární tepelná bilance:</b> převod záření do rovin, stínění, dlouhovlnná výměna a větraná střecha; potom sezonní tau, délka sezony a celé QH/QC.</li>
<li><b>Soustavy a reference:</b> sdílené zdroje, ventilátory, čerpadla a vlhkost AB1; počítat nezávisle skutečnou budovu i oba účely reference.</li>
<li><b>Konečná přejímka:</b> teprve z těchto nezávislých mezivýsledků porovnat dodanou a primární energii, všechny třídy a obsah PDF pro stejné zmrazené zadání.</li></ol>
<p>Normy byly čteny v přihlášeném oficiálním vieweru. Uloženy jsou vlastní závěry a lokátory, nikoli chráněné plné texty nebo jejich snímky. <a href="{source_base}method-review.json">Přezkum metody a otevřené podmínky</a>.</p>
<h2>Reprodukovatelné podklady</h2><p><a href="verification.json">Úplný strojový výsledek</a> · <a href="replay.zip">Izolovaně ověřený auditní balíček</a> · <a href="replay-receipt.json">SHA256 a doklad přehrání</a> · <a href="{source_base}plan.json">Plán a výsledek každého kroku</a> · <a href="../../scripts/validate_penb_deksoft_e2e.py">Výpočtový audit</a></p>
<pre>python scripts/validate_penb_deksoft_e2e.py\n# očekávaný návratový kód: 2 (neúspěšná úplná přejímka, úspěšně vytvořený report)</pre>
<p>Archiv neobsahuje přihlašovací údaje, projektovou databázi ani chráněné plné normy. Předchozí reporty a archivy zůstávají beze změny. Součástí jsou i původní negativní výsledky a nezdařené historické hypotézy.</p>
<footer>Výsledek kampaně: celý rozsah přezkoumán; úplná výpočtová a normová přejímka neuzavřena. <code>full_czech_penb_validated=false · can_issue=false</code></footer>
</main></html>'''
    (OUT/'index.html').write_text(doc)


def main():
    result = run()
    OUT.mkdir(parents=True, exist_ok=True)
    dump(OUT/'verification.json', result)
    render(result)
    print(json.dumps(dict(product_path=result['full_product_path']['status'],
        baseline_values=sum(v['equal'] for v in result['baseline_repetition'].values()),
        reference_ground=dict(Counter(c['strict_status'] for c in result['reference_ground']['checks'])),
        reference_dhw=dict(Counter(c['strict_status'] for c in result['reference_dhw']['checks'])),
        prospective=result['prospective'].get('counts', result['prospective']['status']),
        exact_cop=result['exact_cop_prospective'].get('counts', result['exact_cop_prospective']['status']),can_issue=False),ensure_ascii=False))
    return result


if __name__ == '__main__':
    result = main()
    # A successful report write is not successful whole-PENB acceptance.
    raise SystemExit(0 if result['full_same_input_e2e_status'] == 'PASS' else 2)
