"""Audit a preserved Energie 2026 LT run without fitting our engine to its output.

The original hourly CSV contains INPUTS; a completed run appends separate
actual- and reference-building OUTPUT tables, each with8760hours.  The
comparisons below deliberately keep climate/profile/selection checks apart
from acceptance of the full thermal and systems calculation.
"""
import argparse
import csv
import hashlib
import html
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_climate, penb_profiles, penb_reference_values

MONTHS = ['leden', 'únor', 'březen', 'duben', 'květen', 'červen',
          'červenec', 'srpen', 'září', 'říjen', 'listopad', 'prosinec']


def number(value):
    result = float(value.strip().replace(',', '.'))
    if not math.isfinite(result):
        raise ValueError('Non-finite source number')
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_originals(directory):
    rows = json.loads((directory / 'source-manifest.json').read_text(encoding='utf-8-sig'))
    if not rows or len({r['File'] for r in rows}) != len(rows):
        raise ValueError('Missing or duplicate source manifest entries')
    for row in rows:
        name = row['File']
        if Path(name).name != name or '/' in name or '\\' in name:
            raise ValueError('Unexpected source path')
        if digest(directory / name).lower() != row['Sha256'].lower():
            raise ValueError('Preserved vendor sample changed: ' + name)
    return rows


def parse_hourly_inputs(path):
    records = list(csv.reader(path.read_text(encoding='cp1250').splitlines(), delimiter=';'))
    if not records or records[0][:2] != ['Hour', 'Temperature: heating [°C]']:
        raise ValueError('Unrecognised hourly INPUT export')
    header = records[0]
    rows = [r for r in records[1:] if any(cell.strip() for cell in r[:len(header)])]
    footers = [r for r in records[1:] if not any(cell.strip() for cell in r[:len(header)])]
    if any(cell.strip() not in ('', '0', 'None') for row in footers for cell in row[len(header):]):
        raise ValueError('Unexpected nonzero unlabeled CSV footer')
    if len(rows) != 8760 or [r[0] for r in rows] != [str(i) for i in range(1, 8761)]:
        raise ValueError('Vendor hourly inputs must have exactly hours 1–8760')
    if any(len(r) < len(header) for r in rows):
        raise ValueError('Truncated hourly input row')
    return header, rows


def audit(directory, text_path):
    originals = verify_originals(directory)
    text = text_path.read_text()
    if 'Energie 2026.0 LT' not in text or 'ČSN 730540-2 (2025)' not in text:
        raise ValueError('Source is not the observed current LT / 2025 construction case')
    climate = penb_climate.hourly()
    climate_checks = []
    for month, name in enumerate(MONTHS, 1):
        pattern = r'^\s*' + re.escape(name) + r'\s+([-\d,]+) °C\s+([\d,]+) %\s+([\d,]+) kWh/m2\s*$'
        matches = re.findall(pattern, text, flags=re.M)
        if len(matches) != 1:
            raise ValueError('Missing or ambiguous monthly source climate: ' + name)
        target = list(map(number, matches[0]))
        hours = [h for h in climate if h['month'] == month]
        values = [math.fsum(h['temperature_c'] for h in hours) / len(hours),
                  math.fsum(h['relative_humidity_percent'] for h in hours) / len(hours),
                  math.fsum(h['global_horizontal_w_m2'] for h in hours) / 1000]
        for field, value, expected in zip(['temperature_c', 'relative_humidity_percent', 'global_kwh_m2'], values, target):
            climate_checks.append(dict(month=month, metric=field, calculated=value, vendor_printed=expected,
                status='match_printed_precision' if abs(value - expected) <= .05 + 1e-12 else 'difference',
                comparison_limit=.05, limit_origin='Half unit of the printed 0.1 source cell; not normative solver acceptance'))

    hourly_file = directory / 'Demo LT 2026_HodinovaData_Zona01.csv'
    header, rows = parse_hourly_inputs(hourly_file)
    profile = penb_profiles.expand('Obyt2')['hours']
    # Only independently evidenced columns are compared.  Other columns,
    # including trailing unlabeled values, are preserved without interpretation.
    fields = [(1, 'heating_c', 1., 1e-12), (3, 'air_changes_h', 1., 1e-12),
              (7, 'people_sensible_w_m2', 1., .005 + 1e-12),
              (8, 'equipment_w_m2', 1., 1e-12),
              (9, 'dhw_l_h_unit', .002, 1e-12),
              (10, 'moisture_g_h_m2', 1., .005 + 1e-12)]
    profile_checks = []
    for column, field, multiplier, limit in fields:
        exported = [number(row[column]) for row in rows]
        ours = [h[field] * multiplier for h in profile]
        errors = [abs(a - b) for a, b in zip(exported, ours)]
        differing = [i + 1 for i, err in enumerate(errors) if err > limit]
        profile_checks.append(dict(metric=field, vendor_header=header[column], hours=8760,
            matching_hours=8760 - len(differing), differing_hours=len(differing),
            max_absolute_difference=max(errors), first_differing_hours=differing[:24],
            our_sum=math.fsum(ours), exported_sum=math.fsum(exported), comparison_limit=limit,
            limit_origin='Source fixed two-decimal profile fields' if limit > 1e-10 else 'Numerical input agreement; no annual solver tolerance',
            status='input_difference' if differing else 'match', independent_output_validation=False))
    weather_error = max(abs(number(r[11]) - h['temperature_c']) for r, h in zip(rows, climate))
    # Required U values are source-declared inputs and independent selection
    # checks, never simulated annual output targets.
    basis = dict(title='Original Energie LT2026 native demo and observed run', edition='2026.0 LT',
        sha256=digest(directory / 'Demo LT 2026.DT1'), locator='Source preserved; current recap ČSN730540-2(2025)')
    selections = []
    def table_target(name):
        values = []
        for line in text.splitlines():
            cells = [c.strip() for c in line.split('\t') if c.strip()]
            if len(cells) == 6 and cells[0] == name:
                try: values.append(number(cells[-1]))
                except ValueError: pass
        if not values or len(set(values)) != 1:
            raise ValueError('Missing or conflicting declared construction U: ' + name)
        return values[0]
    floor_targets = re.findall(r'^\s*podle ČSN 730540-2 pro Tim=18-22 C:\s+([\d,]+) W/\(m2K\)', text, flags=re.M)
    if len(floor_targets) != 1:
        raise ValueError('Ambiguous required floor U in ground recap')
    for element, adjacent, tilt, target in [('wall', 'outdoors', None, table_target('Stěna obvodová')),
            ('window', 'outdoors', 90, table_target('Okno 1500/1500')),
            ('door', 'outdoors', None, table_target('Dveře 1000/2000')),
            ('floor', 'ground', None, number(floor_targets[0])),
            ('ceiling', 'unheated_attic_uninsulated_roof', None, table_target('Strop pod půdou'))]:
        case = penb_reference_values.Selection(element=element, adjacent=adjacent, tilt_deg=tilt, source_basis=basis)
        value = penb_reference_values.select(case)['required_un20_w_m2k']
        selections.append(dict(element=element, adjacent=adjacent, calculated=value, vendor_declared=target,
            status='match' if abs(value-target) < 1e-12 else 'difference', scope='Current required construction U input selection only'))
    blockers = [
        dict(id='climate-recap', reason='Měsíční rekapitulace vzoru se v jedenácti tištěných buňkách liší od agregace našeho původního hodinového klimatu, přestože všech 8760 exportovaných teplot souhlasí.', solution='Porovnat původní smluvní klimatické CSV a metodu agregace výrobce; odchylky zatím ponechat viditelné a nezvětšovat přejímací meze.'),
        dict(id='dhw-input-scaling', reason='Hodinový export TV vzoru má roční součet 29,199521m³, zatímco původní profil MPO pro dvě osoby dává 29,2m³.', solution='Dohledat původ drobného škálování v nativním zadání a případné srovnání provozovat s přesně přiznanými vstupními řadami.'),
        dict(id='slab-edge', reason='Vzor používá svislou okrajovou izolaci, kterou současná hodinová vazba naší desky nepodporuje.', solution='Implementovat a nezávisle ověřit tuto větev ISO13370 a přenést její přesné odpory a periodické podmínky do hodinového modelu.'),
        dict(id='attic', reason='Vzor samostatně počítá nevytápěné podkroví, jehož kompletní shodné hodinové zadání ještě není namapováno.', solution='Z protokolu konstrukcí a nativního zadání převzít obě strany rozhraní, kapacity, větrání a případné zisky půdy.'),
        dict(id='air-leakage', reason='Vzor připočítává infiltraci odvozenou z n50 podle tlakové metody EN16798-7.', solution='Doplnit a ověřit odpovídající tlakovou síť nebo nejdříve vytvořit oddělený test s výslovně shodnou nulovou infiltrací.'),
        dict(id='capacity-and-options', reason='Převod účinné vnitřní kapacity 165kJ/(m²K), kapacit konstrukcí a pokročilých voleb není ve společném testu ještě ověřen.', solution='Zmapovat konstrukční protokol a volby výpočtu na stejné uzly, inicializaci, kapacitu vzduchu a regulaci bez přizpůsobování očekávaným výsledkům.'),
        dict(id='systems-and-solar', reason='Úplná shoda zpětných zisků, TV, solárních systémů a referenční budovy ještě není pro tento dům prokázána.', solution='Porovnat dílčí bilance proti uloženým výstupům a následně provést celé roční přepočty se shodně doloženými vstupy.'),
    ]
    return dict(case_id='ENERGIE-2026-LT-OFFICIAL-DEMO', source_files_verified=len(originals),
        climate_checks=climate_checks, profile_input_checks=profile_checks, required_u_selection_checks=selections,
        weather_hourly_input=dict(hours=8760, max_difference_c=weather_error, status='match' if weather_error <= 1e-12 else 'difference'),
        csv_shape=dict(header_columns=len(header), row_widths=sorted(set(map(len,rows))),
            note='Three unlabelled trailing columns and empty footer with literal None retained; excluded from interpreted input comparisons'),
        annual_comparison_status='not_accepted_pending_identical_inputs', complete_vendor_cases_accepted=0,
        scope='Input interoperability and current national construction selection; not a full annual vendor comparison or normative acceptance',
        unresolved=blockers, can_issue=False, full_czech_penb_validated=False,
        sources=dict(hourly_input_sha256=digest(hourly_file), recap_sha256=digest(text_path),
            mpo_climate_sha256=penb_climate.EXPECTED_SHA256, mpo_profile_sha256=penb_profiles.PROFILE_SHA))


def verify_run_files(directory):
    run_dir = directory/'run-001'
    rows = json.loads((directory/'run-001-manifest.json').read_text(encoding='utf-8-sig'))
    for row in rows:
        name = row['File']
        if Path(name).name != name or '/' in name or '\\' in name:
            raise ValueError('Unexpected result path')
        if digest(run_dir/name).lower() != row['Sha256'].lower():
            raise ValueError('Preserved vendor result changed: '+name)
    return run_dir, rows


def completed_run(directory):
    run_dir, manifest = verify_run_files(directory)
    p = run_dir/'Demo LT 2026_HodinovaData_Zona01.csv'
    records = list(csv.reader(p.read_text(encoding='cp1250').splitlines(), delimiter=';'))
    starts = [i for i,r in enumerate(records) if r and r[0]=='Hour']
    if len(starts) != 3:
        raise ValueError('Completed LT export requires input, actual-output and reference-output tables')
    blocks = []
    for i, start in enumerate(starts):
        end = starts[i+1] if i+1<len(starts) else len(records)
        header = records[start]
        rows = [r for r in records[start+1:end] if r and r[0].isdigit()]
        if len(rows)!=8760 or [r[0] for r in rows] != [str(h) for h in range(1,8761)]:
            raise ValueError('Missing or duplicate completed-run hours')
        if any(len(r)<len(header) for r in rows):
            raise ValueError('Incomplete output row')
        blocks.append((header,rows))
    if blocks[0][0][1]!='Temperature: heating [°C]':
        raise ValueError('First table must be the INPUT table')
    outputs = {}
    fields = {'heating_need_kwh':'Energy need for heating [Wh]',
        'heating_use_kwh':'Energy use for heating [Wh]',
        'dhw_use_kwh':'Energy use for hot water preparation [Wh]',
        'lighting_use_kwh':'Energy use for lighting (+ appliances) [Wh]',
        'auxiliary_use_kwh':'Energy use for auxiliary devices including warm/cold air transport [Wh]',
        'total_use_kwh':'Total energy use [Wh]',
        'nonrenewable_primary_kwh':'Non-renewable primary energy use [Wh]'}
    for label,(header,rows) in zip(['actual','reference'], blocks[1:]):
        if header[1]!='External air temperature [C]':
            raise ValueError('Unrecognised OUTPUT table')
        totals = {}
        for metric,title in fields.items():
            if header.count(title)!=1:
                raise ValueError('Missing or ambiguous output column '+title)
            column=header.index(title)
            totals[metric]=math.fsum(number(r[column]) for r in rows)/1000
        text=(run_dir/'derived'/('Demo LT 2026.txt' if label=='actual' else 'Demo LT 2026_REFERENCE.txt')).read_text()
        targets = [
            ('heating_need_kwh',r'Potřeba tepla na vytápění budovy za rok Q,H,nd:\s+([\d,]+) MWh'),
            ('total_use_kwh',r'Celková roční dodaná energie:\s+([\d,]+) MWh'),
            ('nonrenewable_primary_kwh',r'Primární energie z neobnovitelných zdrojů za rok:\s+([\d,]+) MWh')]
        # The reference report applies a Czech reduction to its final primary
        # indicator; its unreduced hourly series must not be compared to that.
        if label=='reference': targets=targets[:2]
        reconciliations=[]
        for metric,pattern in targets:
            values=re.findall(pattern,text)
            if not values or len(set(values))!=1:
                raise ValueError('Missing unique annual RTF total '+label+' '+metric)
            expected=number(values[0])*1000
            reconciliations.append(dict(metric=metric,hourly_sum_kwh=totals[metric],rtf_printed_kwh=expected,
                status='match_printed_precision' if abs(totals[metric]-expected)<=.5+1e-9 else 'difference',
                limit_kwh=.5,limit_origin='Printed0.001MWh cell; export reconciliation only, not independent engine acceptance'))
        outputs[label]=dict(hours=8760,totals=totals,export_reconciliation=reconciliations,
            operative_temperature_c=dict(min=min(number(r[3]) for r in rows),max=max(number(r[3]) for r in rows)),
            independent_our_engine_comparison=False)
    return dict(executed=True,completed=True,program='Energie2026.0LT',observed_runtime_seconds=440,
        runtime_evidence='vendor-calculation-completed.png; native actual219s and reference220s',
        source_files_verified=len(manifest),tables=dict(inputs=8760,actual_outputs=8760,reference_outputs=8760),
        outputs=outputs,current_enex_xml_available=True,enex_import_verified=False,
        can_issue=False,complete_vendor_cases_accepted=0)


def construction_checks(directory):
    from backend import penb_constructions
    path=directory/'run-001'/'derived'/'Demo LT 2026_Konstrukce.txt'
    text=path.read_text()
    basis=dict(title='Observed current Energie2026LT construction protocol',edition='2026.0 LT; current ISO6946 assembly calculation',
        sha256=digest(directory/'run-001'/'Demo LT 2026_Konstrukce.out'),locator='Unmodified vendor layers, declared design conductivity and surface resistances')
    results=[]
    for block in re.split(r'Název konstrukce:\s*\t',text)[1:]:
        name=block.splitlines()[0].strip()
        if 'Přímo zadaná hodnota' in block:
            results.append(dict(name=name,status='not_an_independent_computation',reason='Roof U was directly declared by the sample; no independent assembly target.'))
            continue
        ri=re.search(r'v interiéru Rsi:\s+([\d,]+)',block)
        ro=re.search(r'v exteriéru Rse:\s+([\d,]+)',block)
        if not ri or not ro:raise ValueError('Missing assembly films')
        rsi,rse=number(ri[1]),number(ro[1])
        if rse==0:
            results.append(dict(name=name,status='outside_air_to_air_component_scope',reason='Ground-contact assembly explicitly has Rse0; no epsilon or artificial outdoor film substituted.'))
            continue
        rows=[]
        for line in block.splitlines():
            cells=[c.strip() for c in line.split('\t') if c.strip()]
            if len(cells)==6 and cells[0].isdigit():
                try:values=list(map(number,cells[2:]))
                except ValueError:continue
                rows.append((cells[0],cells[1],*values))
        if not rows:raise ValueError('No layers in declared assembly')
        layers=[dict(id='L'+n,name=label,thickness_m=d) for n,label,d,lam,cp,rho in rows]
        materials={'L'+n:dict(name=label,kind='solid_nonmetal',conductivity_w_mk=lam,basis=basis) for n,label,d,lam,cp,rho in rows}
        case=penb_constructions.Assembly(name=name,scope='opaque_plane_air_to_air',source_basis=basis,input_status='documented',
            layout_note='One homogeneous path explicitly tabulated in the vendor demo; check uncorrected resistance/U only.',
            surface_resistance_inside_m2k_w=rsi,surface_resistance_outside_m2k_w=rse,surface_resistance_basis=basis,
            layers=layers,sections=[dict(id='uniform',area_fraction=1,materials=materials)],
            corrections=[dict(kind=kind,status='unknown',note='Only an aggregate dU0 is printed by this demo; detailed applicability not independently evidenced.') for kind in ['air_voids','mechanical_fasteners','inverted_roof']],
            correction_policy='apply_all')
        value=penb_constructions.calculate(case)
        resistance=re.search(r'Tepelný odpor konstrukce R:\s+([\d,]+)',block)
        u=re.search(r'Součinitel prostupu tepla konstrukce U:\s+([\d,]+)',block)
        if not resistance or not u:raise ValueError('Missing assembly numeric targets')
        targets=[('layer_resistance_m2k_w',value['total_resistance_m2k_w']-rsi-rse,number(resistance[1]),.0005),
            ('uncorrected_u_w_m2k',value['uncorrected_u_w_m2k'],number(u[1]),.005)]
        checks=[dict(metric=m,calculated=v,vendor_printed=t,comparison_limit=lim,
            status='match_printed_precision' if abs(v-t)<=lim+1e-12 else 'difference',
            limit_origin='Half printed source unit; component comparison, not normative solver tolerance') for m,v,t,lim in targets]
        results.append(dict(name=name,layers=len(layers),status='match' if all(c['status']=='match_printed_precision' for c in checks) else 'difference',
            checks=checks,scope='Uncorrected homogeneous layers/films only; no correction applicability or complete-building acceptance',
            input=case.model_dump(mode='json'),implementation_sha256=value['implementation_sha256']))
    return results


def native_climate_check(directory):
    import datetime as dt
    path=directory/'Smluvní_obecná_klimatická_data_pro_PENB_RKR.csv'
    if digest(path)!='065c1dd120ce6e2b2d1e78e698168f4cdd396e115069a8849ecb0b78094d52b3':
        raise ValueError('Preserved native contractual climate changed')
    records=list(csv.DictReader(path.read_text(encoding='cp1250').splitlines(),delimiter=';'))
    keyed={}
    for row in records:
        month,day,hour=map(int,[row['mes'],row['den'],row['hod']])
        if not 0<=hour<=23:raise ValueError('Unknown native hour convention')
        # RKR uses observation hour0 for midnight ending the previous day;
        # our original MPO data use hour-ending1..24. Map calendar timestamps,
        # never search for a lag by maximising correlation with the outputs.
        if hour==0:
            date=dt.date(2001,month,day)-dt.timedelta(days=1)
            month,day,hour=date.month,date.day,24
        key=(month,day,hour)
        if key in keyed:raise ValueError('Duplicate native climate timestamp')
        keyed[key]=row
    if len(keyed)!=8760:raise ValueError('Incomplete native climate calendar')
    checks=[]
    columns=[('tep','temperature_c'),('rv','relative_humidity_percent'),('glb','global_horizontal_w_m2'),
        ('dif','diffuse_horizontal_w_m2'),('insol','beam_horizontal_w_m2'),('rychvetru','wind_m_s'),
        ('smervetru','wind_deg'),('tlakvzduchu','pressure_hpa')]
    for source,field in columns:
        errors=[]
        for h in penb_climate.hourly():
            key=(int(h['month']),int(h['day']),int(h['hour_end']))
            errors.append(abs(number(keyed[key][source])-h[field]))
        checks.append(dict(field=field,hours=8760,max_difference=max(errors),status='match' if max(errors)==0 else 'difference'))
    return dict(source_sha256=digest(path),timestamp_mapping='RKR midnight0 -> previous calendar date hour-ending24; periodic year',
        fields=checks,matching_cells=sum(c['hours'] for c in checks if c['status']=='match'),
        scope='Hourly source climate equivalence; does not validate solar transposition or the rounded monthly recap')


def render(report):
    esc = lambda value: html.escape(str(value))
    rows = []
    for item in report['profile_input_checks']:
        rows.append('<tr>'+''.join('<td>'+esc(item[k])+'</td>' for k in ['metric','matching_hours','differing_hours','max_absolute_difference'])+'</tr>')
    native = report['native_run']
    actual = native['outputs']['actual']['totals']
    reference = native['outputs']['reference']['totals']
    outcome = '<h2>Skutečně dokončený běh výrobce</h2><p>Energie 2026.0 LT · oficiální Demo LT 2026 · 120m² · výpočet 7min20s · skutečná i referenční budova po8760hodinách; původní soubory a výsledky jsou uchovány s SHA-256.</p><table><tr><th>Veličina [kWh/rok]</th><th>Hodnocená budova</th><th>Referenční budova</th></tr>'
    for key,label in [('heating_need_kwh','Potřeba tepla na vytápění'),('total_use_kwh','Celková dodaná energie'),('nonrenewable_primary_kwh','Primární energie před referenční redukcí')]:
        outcome += '<tr><td>'+esc(label)+'</td><td>'+esc(round(actual[key],3))+'</td><td>'+esc(round(reference[key],3))+'</td></tr>'
    outcome += '</table><p>To jsou výsledky Energie, nikoli naše předpovědi; hodinové součty se shodují s jejími tištěnými ročními součty v přesnosti výstupu. Úplný roční přepočet našeho enginu se shodným zadáním zatím není přijatý.</p><h2>Nezávislé přepočty konstrukcí naším enginem</h2><table><tr><th>Konstrukce</th><th>Veličina</th><th>Náš výsledek</th><th>Protokol Energie</th></tr>'
    for c in report['construction_comparisons']:
        for x in c.get('checks',[]):
            outcome += '<tr><td>'+esc(c['name'])+'</td><td>'+esc(x['metric'])+'</td><td>'+esc(round(x['calculated'],6))+'</td><td>'+esc(x['vendor_printed'])+'</td></tr>'
    outcome += '</table><p>Všech šest porovnání R a nekorigovaného U tří skladeb odpovídá přesnosti tisku; zemní kontakt s Rse0 a přímo zadaná hodnota střechy se za tuto validaci nevydávají.</p><h2>Shoda hodinového klimatu</h2><p>'+esc(report['native_climate']['matching_cells'])+' / 70080 buněk osmi původních hodinových řad přesně souhlasí po převodu popisu půlnoci0 na konec předchozího dne24; jedenáct rozdílů měsíční rekapitulace zůstává viditelných a vyžaduje samostatné vysvětlení.</p>'
    return ('<!doctype html><html lang="cs"><meta charset="utf-8"><title>Energie LT – živé ověření</title>'
        '<style>body{max-width:1050px;margin:36px auto;font:16px/1.5 system-ui;color:#203b3b}td,th{border:1px solid #ccd;padding:8px;text-align:left}table{border-collapse:collapse;width:100%}.note{background:#fff0d5;padding:16px}</style>'
        '<h1>Energie 2026 LT – ověření skutečného běhu</h1><p class="note">Shoda vstupů a normových voleb není shoda celého ročního výpočtu; úplný případ zatím není přijatý a vydání PENB zůstává zablokované.</p>'
        '<p>Ověřeno '+esc(report['source_files_verified'])+' původních souborů; '+esc(sum(x['status']=='match_printed_precision' for x in report['climate_checks']))+'/36 měsíčních klimatických buněk; '+esc(sum(x['status']=='match' for x in report['required_u_selection_checks']))+'/5 různých výběrů požadovaného U podle ČSN 73 0540-2:2025.</p>'
        +outcome+'<h2>Hodinové vstupy</h2><p>První tabulka obsahuje zadání, po výpočtu následují samostatné tabulky skutečných a referenčních výsledků; meze zobrazení zdroje nejsou normovou přejímací tolerancí.</p><table><tr><th>Veličina</th><th>Shodných hodin</th><th>Rozdílných hodin</th><th>Největší rozdíl</th></tr>'+''.join(rows)+'</table>'
        '<h2>Co zbývá sjednotit a jak</h2><ul>'+''.join('<li>'+esc(x['reason'])+' '+esc(x['solution'])+'</li>' for x in report['unresolved'])+'</ul>'
        '<p><a href="live-input-validation.json">Podrobný strojový audit</a></p></html>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case-dir', type=Path, required=True)
    parser.add_argument('--recap-text', type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.case_dir, args.recap_text)
    result['native_climate'] = native_climate_check(args.case_dir)
    result['native_run'] = completed_run(args.case_dir)
    result['construction_comparisons'] = construction_checks(args.case_dir)
    (args.case_dir/'live-input-validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    (args.case_dir/'verification.html').write_text(render(result))
    print(json.dumps(dict(climate_matching=sum(x['status']=='match_printed_precision' for x in result['climate_checks']),
        required_u_matching=sum(x['status']=='match' for x in result['required_u_selection_checks']),
        profile_fields_with_input_difference=[x['metric'] for x in result['profile_input_checks'] if x['status']=='input_difference'],
        complete_vendor_cases_accepted=0, can_issue=False), ensure_ascii=False))
