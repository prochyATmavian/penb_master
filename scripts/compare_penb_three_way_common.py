"""Execute the unchanged RE:BUILD kernels on the preserved vendor box case.

prepare/run read building inputs only; vendor outputs enter in compare, afterwards.
No project mutation, expected-output fitting or changes to the production engine.
Use the application venv for run; bundled Python for CSV comparison.
"""
import argparse
import csv
import gzip
import hashlib
import html
import json
import math
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SOURCE = ROOT / 'artifacts/penb-vendor-common-case-2026-10-22'
OUT = ROOT / 'artifacts/penb-three-way-common-case-2026-10-22'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, value):
    raw = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()
    if name.endswith('.gz'):
        raw = gzip.compress(raw, mtime=0)
    (OUT / name).write_bytes(raw)


def read(name):
    p = OUT / name
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def prepare():
    from backend import penb_climate
    source = SOURCE / 'intended-case-004.json'
    c = json.loads(source.read_text())
    basis = dict(title='Preserved common vendor box, adapted by unchanged RE:BUILD input convention',
                 edition='2026-10-22', sha256=sha(source),
                 locator='intended-case-004.json; penb_project_adapter.py compile_project film conversion; MPO common hourly weather')
    hci = {'external-wall': 2.5, 'roof': 5., 'floor-over-exterior': .7}
    sky = {'external-wall': .5, 'roof': 1., 'floor-over-exterior': 0.}
    surfaces = []
    for item in c['surface_groups']:
        kind = item['kind']
        surfaces.append(dict(id=kind, kind='opaque', boundary='outdoors', area_m2=item['area_m2'],
            resistance_m2k_w=1/item['u_w_m2k']-1/(hci[kind]+5.13)-1/24.14,
            capacity_j_m2k=c['surface_capacity_j_m2k'], mass_class=c['mass_distribution'],
            solar_absorptance=0, window_solar_transmittance=0, solar_plane='HOR',
            hci_w_m2k=hci[kind], hri_w_m2k=5.13, hce_w_m2k=20., hre_w_m2k=4.14,
            sky_view=sky[kind]))
    annual = [dict(month=w['month'], hour_ending=w['hour_end'], temperature_c=w['temperature_c'],
                   irradiation_w_m2={'HOR': w['global_horizontal_w_m2']}, heating_setpoint_c=20.,
                   cooling_setpoint_c=80., airflow_m3_h=0., internal_gains_w=0.)
              for w in penb_climate.hourly()]
    zone = dict(name='Common vendor box 80m2 — RE:BUILD', method='ISO-52016-1:2017-6.5-sensible',
        scope='single_zone_outdoor_sensible', source_basis=basis, solar_data_policy='nonnegative',
        floor_area_m2=80., air_furniture_capacity_j_m2k=10000., air_capacity_wh_m3k=.3364511111111111,
        internal_convective_fraction=.4, solar_convective_fraction=.1, heating_convective_fraction=.4,
        cooling_convective_fraction=.4, heating_capacity_w=1e7, cooling_capacity_w=0.,
        thermal_bridges_w_k=0., sky_temperature_difference_k=11., initial_temperature_c=20.,
        warmup_hours=744, surfaces=surfaces, hours=annual[-744:]+annual)
    building_zone = dict(zone, id='Z1', method='EPB-Center-3.00-research',
                         scope='single_zone_sensible_with_slab_and_internal_mass', ground=None)
    building_zone['hours'] = [dict(h, heating_enabled=True, cooling_enabled=False) for h in zone['hours']]
    building = dict(name=zone['name'], method='EPB-Center-3.00-coupled-research',
        scope='coupled_zones_shared_partitions', source_basis=basis, zones=[building_zone],
        partitions=[], internal_masses=[], air_links=[], thermal_links=[],
        external_unconditioned=[], partition_coupling='uncoupled_iso52016')
    save('hourly-zone-input.json', zone)
    save('building-input.json', building)
    save('input-audit.json', dict(prepared_at=datetime.now().astimezone().isoformat(),
        vendor_outputs_read_during_preparation=False, source_input_sha256=sha(source),
        climate_sha256=penb_climate.EXPECTED_SHA256,
        actual_ua_w_k=math.fsum(s['area_m2']/(s['resistance_m2k_w']+1/(s['hci_w_m2k']+s['hri_w_m2k'])+1/(s['hce_w_m2k']+s['hre_w_m2k'])) for s in surfaces),
        warmup_hours_our_tool=744, warmup_hours_deksoft=336,
        warmup_equivalence_verified=False, surfaces=surfaces,
        film_policy='Current project adapter: R=1/U-1/(hci+hri)-1/(hce+hre), not fitted to vendor outputs',
        source_code_hashes={f: sha(ROOT/'backend'/f) for f in
            ['penb_project_adapter.py', 'epb_building.py', 'penb_hourly.py', 'penb_hourly_verifier.py']}))
    print('Prepared sourced inputs before reading vendor outputs.')


def post(path, body):
    request = urllib.request.Request('http://127.0.0.1:8765/api'+path,
        data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.loads(response.read())


def run():
    from backend import penb_hourly_verifier, epb_building, penb_hourly
    case = read('hourly-zone-input.json')
    building = post('/penb/epb/building?include_hourly=true', read('building-input.json'))
    save('building-api-result.json.gz', building)
    single = post('/penb/hourly-zone?include_hourly=true&trace_hours=5753', case)
    save('hourly-api-result.json.gz', single)
    independent = penb_hourly_verifier.solve(case, trace_hours=[5753])
    save('independent-equations-31days.json.gz', independent)
    fourteen = dict(case, warmup_hours=336, hours=case['hours'][408:])
    shorter = penb_hourly_verifier.solve(fourteen)
    save('independent-equations-14days.json.gz', shorter)
    q = np.array([r['zones']['Z1']['power_w'] for r in building['hourly']])
    qs = np.array([r['power_w'] for r in single['hourly']])
    qi = np.array([r['power_w'] for r in independent['hourly']])
    q14 = np.array([r['power_w'] for r in shorter['hourly']])
    for a in (q, qs, qi, q14):
        if len(a) != 8760 or not np.all(np.isfinite(a)):
            raise ValueError('Incomplete/nonfinite own calculation')
    checks = dict(building_api_matches_workspace_implementation=building['implementation_sha256']==epb_building.IMPLEMENTATION_SHA256,
        hourly_api_matches_workspace_implementation=single['implementation_sha256']==penb_hourly.IMPLEMENTATION_SHA256,
        building_vs_single_max_abs_wh=float(abs(q-qs).max()),
        building_vs_independent_max_abs_wh=float(abs(q-qi).max()),
        independent_14days_minus_31days_kwh=float((q14-qi).sum()/1000),
        independent_warmup_max_hourly_difference_wh=float(abs(q14-qi).max()),
        maximum_matrix_residual_w=building['maximum_matrix_residual_w'],
        maximum_physical_balance_error_w=building['maximum_whole_zone_balance_error_w'],
        annual_api_vs_independent_fsum_difference_kwh=float(building['annual_heating_need_kwh']-math.fsum(qi)/1000),
        expected_outputs_used=False, engine_modified=False, energyplus_used=False)
    save('own-equation-checks.json', checks)
    if checks['building_vs_single_max_abs_wh']>1e-6 or checks['building_vs_independent_max_abs_wh']>1e-6:
        raise ValueError('Own independent equation checks disagree')
    print(json.dumps(dict(our_heating_need_kwh=building['annual_heating_need_kwh'], checks=checks), indent=2))


def compare():
    result = read('building-api-result.json.gz')
    audit = read('input-audit.json')
    for filename, expected in audit['source_code_hashes'].items():
        if sha(ROOT/'backend'/filename) != expected:
            raise ValueError('Production source changed during comparison: '+filename)
    q = np.array([h['zones']['Z1']['power_w'] for h in result['hourly']])
    source_csv = SOURCE/'comparison-hourly.csv'
    frozen = json.loads((SOURCE/'final-manifest.json').read_text())
    if sha(source_csv) != frozen['files'][str(source_csv.relative_to(ROOT))]:
        raise ValueError('Preserved vendor data changed')
    with source_csv.open() as f:
        rows = list(csv.DictReader(f))
    if [int(r['hour']) for r in rows] != list(range(1, 8761)):
        raise ValueError('Unordered vendor hours')
    series = dict(rebuild=q, deksoft=np.array([float(r['deksoft_heat_need_Wh']) for r in rows]),
                  energie=np.array([float(r['energie_heat_need_Wh']) for r in rows]))
    pairs = []
    for a, b in [('rebuild','deksoft'), ('rebuild','energie'), ('deksoft','energie')]:
        diff = series[a]-series[b]
        pairs.append(dict(first=a, second=b, difference_kwh=float(math.fsum(diff)/1000),
            difference_percent=float(math.fsum(diff)/math.fsum(series[b])*100),
            max_abs_hourly_wh=float(abs(diff).max()), rms_hourly_wh=float(np.sqrt(np.mean(diff**2))),
            sum_abs_hourly_kwh=float(abs(diff).sum()/1000),
            hours_within_0_0005wh=int(np.sum(abs(diff)<=.0005))))
    months = np.array([int(r['month']) for r in rows])
    input_months = np.array([h['month'] for h in read('hourly-zone-input.json')['hours'][744:]])
    if not np.array_equal(months, input_months):
        raise ValueError('Vendor and own calendar alignment differs')
    monthly = [dict(month=m, **{k:float(v[months==m].sum()/1000) for k,v in series.items()}) for m in range(1,13)]
    data = dict(created_at=datetime.now().astimezone().isoformat(), case_id='VENDOR-COMMON-BOX-004',
        scope='Actual sensible heating need of one common synthetic zone; not full PENB',
        annual_kwh={k:float(math.fsum(v)/1000) for k,v in series.items()}, pairs=pairs, monthly=monthly,
        input_audit=audit, own_equation_checks=read('own-equation-checks.json'),
        sources=dict(vendor_hourly_csv_sha256=sha(source_csv), source_vendor_manifest_sha256=sha(SOURCE/'final-manifest.json'),
                     own_input_sha256=sha(OUT/'building-input.json'),
                     own_result_sha256=sha(OUT/'building-api-result.json.gz')),
        engine=result['engine'], implementation_sha256=result['implementation_sha256'],
        exact_vendor_input_equivalence_verified=False, output_fitting_performed=False,
        rounding_resolution_is_normative_tolerance=False,
        full_czech_penb_validated=False, can_issue=False)
    save('comparison.json', data)
    with (OUT/'hourly.csv').open('w', newline='') as f:
        writer=csv.writer(f);writer.writerow(['hour','month','rebuild_wh','deksoft_wh','energie_wh'])
        writer.writerows((i+1,months[i],*(series[k][i] for k in series)) for i in range(8760))
    render(data)
    print(json.dumps(dict(annual_kwh=data['annual_kwh'], pairs=pairs),indent=2))


def render(d):
    fmt=lambda x,n=2:f'{x:,.{n}f}'.replace(',',' ').replace('.',',')
    names=dict(rebuild='RE:BUILD — naše jádro v živém MVP', deksoft='DEKSOFT ENERGETIKA 8.1.4 HOD', energie='Energie 2026.0 LT')
    annual=''.join(f'<tr><td>{v}</td><td>{fmt(d["annual_kwh"][k],6)}</td></tr>' for k,v in names.items())
    pairs=''.join(f'<tr><td>{names[p["first"]]} − {names[p["second"]]}</td><td>{fmt(p["difference_kwh"],6)}</td><td>{fmt(p["difference_percent"],6)} %</td><td>{fmt(p["max_abs_hourly_wh"],6)}</td><td>{fmt(p["rms_hourly_wh"],6)}</td></tr>' for p in d['pairs'])
    months=''.join(f'<tr><td>{m["month"]}</td>'+''.join(f'<td>{fmt(m[k])}</td>' for k in names)+'</tr>' for m in d['monthly'])
    c=d['own_equation_checks']
    sci=lambda x:f'{x:.3g}'.replace('.',',')
    page=f'''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>RE:BUILD × DEKSOFT × Energie — společné zadání</title><style>
body{{font:16px/1.55 system-ui,sans-serif;background:#f3f5ef;color:#17312b;margin:0}}main{{max-width:1080px;margin:auto;padding:32px 24px}}h1{{font-size:33px;line-height:1.2}}h2{{font-size:22px;margin-top:32px}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}td,th{{padding:9px 12px;border-bottom:1px solid #dce3da;text-align:right}}td:first-child,th:first-child{{text-align:left}}.box{{padding:18px;background:white;border:1px solid #ccd7cd;border-radius:12px;margin:22px 0}}.note{{border-left:4px solid #b88327;padding:12px 18px;background:#fff8e9}}a{{color:#15664e}}.scroll{{overflow:auto}}small{{color:#50625d}}</style><main>
<small>RE:BUILD · skutečný přepočet přes API · 22. 10. 2026</small><h1>Náš výpočet vedle obou programů</h1>
<p>Kontrolní zóna 80 m² / 216 m³, U stěny 0,30 / střechy 0,20 / podlahy nad exteriérem 0,40 W/(m²K),
stálých 20 °C, bez oken, větrání, tepelných zisků a tepelných mostů; společné hodinové klima MPO,
kapacita konstrukcí 110 kJ/(m²K), rozložení D, vnitřní kapacita 10 kJ/(m²K), sálání oblohy 11 K.</p>
<div class="box"><table><tr><th>Potřeba tepla na vytápění</th><th>kWh/rok</th></tr>{annual}</table></div>
<h2>Rozdíly po skutečném přepočtu</h2><div class="scroll"><table><tr><th>První − druhý</th><th>kWh/rok</th><th>Odchylka</th><th>Max. za hodinu · Wh</th><th>RMS · Wh</th></tr>{pairs}</table></div>
<p>Roční rozdíly se mohou částečně rušit, proto je vedle součtu porovnáno všech 8 760 hodin;
malá roční odchylka sama neprokazuje shodu hodinového výpočtu ani normovou přejímku.</p>
<div class="note"><b>Známé meze srovnání:</b> běžný nástroj má pevný rozběh 31 dní, zatímco zadání DEKSOFTu mělo 14 dní.
Samostatný nezávislý rovnicový přepočet při změně pouze 31 → 14 dní změnil rok o
{sci(c['independent_14days_minus_31days_kwh'])} kWh (největší hodinová změna {sci(c['independent_warmup_max_hourly_difference_wh'])} Wh).
Tento vliv je zde zanedbatelný a zbylý rozdíl nevysvětluje; jeho příčina zatím není doložena.
U je do odporů vrstev převedeno přes současné filmové součinitele projektového adaptéru MVP;
úplná ekvivalence vnitřních voleb výrobců zůstává neověřená. Test zahrnuje potřebu tepla této jedné zóny, nikoli celý PENB.</div>
<h2>Kontrola našeho nástroje</h2><p>Výsledek pochází ze skutečného POST /api/penb/epb/building, stejného jádra jako pracovní výpočet budovy v MVP.
Samostatná cesta /api/penb/hourly-zone se liší nejvýše o {sci(c['building_vs_single_max_abs_wh'])} Wh za hodinu;
nezávislá eliminace povrchových rovnic o {sci(c['building_vs_independent_max_abs_wh'])} Wh.
Nezávislý přepočet sdílí zdrojový přepis vstupů, není tedy samostatným potvrzením všech normových voleb.
Maximální chyba fyzikální bilance je {c['maximum_physical_balance_error_w']:.3g} W.
Jádro ani výsledky výrobců se neměnily a žádný výstup výrobce nebyl vstupem našeho řešiče.</p>
<h2>Měsíční potřeba tepla</h2><table><tr><th>Měsíc</th><th>RE:BUILD · kWh</th><th>DEKSOFT · kWh</th><th>Energie · kWh</th></tr>{months}</table>
<p><a href="penb-three-way-common-case-2026-10-22.json">Strojový přehled</a> · <a href="penb-three-way-common-case-2026-10-22.csv">Hodinové CSV</a> ·
<a href="penb-vendor-common-case-2026-10-22.html">Původní přímý test DEKSOFT × Energie</a></p>
<small>Výsledek je kontrola výpočtu potřeby tepla; úplný český PENB zůstává neověřený a can_issue=false.
Přepočteno {html.escape(d['created_at'])}.</small></main></html>'''
    (OUT/'comparison.html').write_text(page)
    web=ROOT/'web/verification';stem='penb-three-way-common-case-2026-10-22'
    (web/(stem+'.html')).write_text(page)
    (web/(stem+'.json')).write_bytes((OUT/'comparison.json').read_bytes())
    (web/(stem+'.csv')).write_bytes((OUT/'hourly.csv').read_bytes())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare','run','compare'])
    args=parser.parse_args();OUT.mkdir(exist_ok=True,parents=True)
    dict(prepare=prepare,run=run,compare=compare)[args.action]()
