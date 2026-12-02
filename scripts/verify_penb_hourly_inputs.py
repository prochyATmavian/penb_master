"""Separate source-input audit for the six CURRENT ISO 52016 cases.

No solver, extractor or expected-output table is imported. The original ISO
electronic insert is read with xlrd; no spreadsheet code is executed. Printed
rounded conductances, air properties and initialization are reported as choices,
not silently promoted to an independent acceptance of the whole method.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/'validation/penb/iso52016-current-2026-10-19'
CLIMATE_SHA = '7ffa317609c35cf5b36492aedea9b70e8d9c76a75d7dbb8792446f987360f37e'


def check_case(case, number, weather):
    checks = []

    def same(locator, actual, expected):
        ok = (abs(actual-expected) <= 1e-10*max(1., abs(expected))
              if isinstance(expected, (float, int)) else actual == expected)
        checks.append(dict(locator=locator, passed=bool(ok), actual=actual, expected=expected))

    heavy = number[0] == '9'
    free = number.endswith('FF')
    for name, value in dict(floor_area_m2=48., air_furniture_capacity_j_m2k=10000.,
            air_capacity_wh_m3k=1.204*1006/3600,
            internal_convective_fraction=.4, solar_convective_fraction=.1,
            heating_convective_fraction=1., cooling_convective_fraction=1.,
            thermal_bridges_w_k=0., sky_temperature_difference_k=11.,
            heating_capacity_w=0. if free else 1000000.,
            cooling_capacity_w=0. if free else 1000000.).items():
        same('§7.2.2 / '+name, case[name], value)
    expected = {
        'floor': (48., 110000. if heavy else 50000., 'I', .7, 0., 'HOR'),
        'south-wall': (9.6, 175000. if heavy else 50000., 'I' if heavy else 'D', 2.5, .5, 'SV'),
        'south-window': (12., 0., 'I', 2.5, .5, 'SV'),
        'east-wall': (16.2, 175000. if heavy else 50000., 'I' if heavy else 'D', 2.5, .5, 'EV'),
        'west-wall': (16.2, 175000. if heavy else 50000., 'I' if heavy else 'D', 2.5, .5, 'WV'),
        'north-wall': (21.6, 175000. if heavy else 50000., 'I' if heavy else 'D', 2.5, .5, 'NV'),
        'roof': (48., 50000., 'D', 5., 1., 'HOR')}
    same('Table22 / surface identifiers', sorted(s['id'] for s in case['surfaces']), sorted(expected))
    for s in case['surfaces']:
        area, capacity, mass, hci, sky, plane = expected[s['id']]
        for key, value in dict(area_m2=area, capacity_j_m2k=capacity, mass_class=mass,
                hci_w_m2k=hci, hri_w_m2k=5.13, hce_w_m2k=20., hre_w_m2k=4.14,
                sky_view=sky, solar_plane=plane).items():
            same('Tables22–25,B.14 / '+s['id']+'/'+key, s[key], value)
        if s['id'] == 'floor':
            r = .071 if heavy else .179
            links = [.04, 3/r, 3/r, 6/r]
            for i, (a, b) in enumerate(zip(s['nodal_conductance']['conductances_w_m2k'], links)):
                same('Table23/24 note a and eq43 / floor link '+str(i+1), a, b)
            same('Floor network equivalent resistance', s['resistance_m2k_w'], sum(1/h for h in links))
            # This representation gives exactly the prescribed zero solar input
            # to the underside; it is not an assertion that its material alpha=0.
            same('Floor underside has no incident solar gain', s['solar_absorptance'], 0.)
        elif s['id'] == 'south-window':
            same('§7.2.2.6 / glazing resistance excluding declared films', s['resistance_m2k_w'], 1/2.984-.04-.13)
            same('§7.2.2.6 / effective glazing g', s['window_solar_transmittance'], .71)
        else:
            same('Tables23/24 / '+s['id']+'/R', s['resistance_m2k_w'],
                 2.992 if s['id']=='roof' else 1.797 if heavy else 1.789)
            same('§7.2.2.7 / '+s['id']+'/alpha', s['solar_absorptance'], .6)
    same('Original climate row count', len(case['hours']), 9504)
    if len(case['hours']) != len(weather):
        raise ValueError('Incomplete weather/input axis')
    differences = []
    values_checked = 0
    for i, (h, w) in enumerate(zip(case['hours'], weather)):
        ending = i % 24 + 1
        targets = dict(month=int(w[1]), hour_ending=ending, temperature_c=w[5],
            heating_setpoint_c=10. if number in ('640','940') and (ending<=7 or ending==24) else 20.,
            cooling_setpoint_c=27., airflow_m3_h=.41*129.6, internal_gains_w=200.)
        targets.update({'irradiation/'+plane:w[col] for plane,col in
            zip(('NV','EV','SV','WV','N45','S45','VOID','HOR'), range(6,14))})
        for key, value in targets.items():
            actual = h['irradiation_w_m2'][key.split('/')[1]] if '/' in key else h[key]
            values_checked += 1
            if abs(actual-value)>1e-10*max(1.,abs(value)):
                differences.append(dict(source_row=i+6, metric=key, actual=actual, expected=value))
    return dict(case=number, scalar_checks=checks,
        scalar_checks_matching=sum(c['passed'] for c in checks),
        hourly_input_values_checked=values_checked, hourly_input_differences=differences,
        passed=all(c['passed'] for c in checks) and not differences,
        expected_outputs_read=False, production_solver_imported=False,
        whole_input_specification_accepted=False,
        unresolved_choices=['Independently confirm the numerical initialization of the supplied December warmup.',
            'The explicit floor h1 exception is retained; its network resistance differs from the printed layer total.'])


def run(output):
    import xlrd
    source = DATA.parent/'iso52016-2017/ISO_52016_1_BESTEST_ClimData_2016.08.24.xls'
    if hashlib.sha256(source.read_bytes()).hexdigest()!=CLIMATE_SHA:
        raise ValueError('Original electronic ISO climate changed')
    sheet=xlrd.open_workbook(source).sheet_by_index(0)
    weather=[sheet.row_values(i) for i in range(5,9509)]
    manifest=json.loads((DATA/'source.json').read_text())
    results=[]
    for row in manifest['cases']:
        path=DATA/row['input_file']
        if path.parent!=DATA or hashlib.sha256(path.read_bytes()).hexdigest()!=row['input_sha256']:
            raise ValueError('Original test input changed')
        results.append(check_case(json.loads(gzip.decompress(path.read_bytes())),row['id'],weather))
    report=dict(reviewed_on='2026-10-22',catalogue_number='508210',
        authorized_read_only_locators=['§6.3.6 Table20 p56','§7.2.2 pp120–126','Tables B.13–B.14 p156'],
        source_climate_sha256=CLIMATE_SHA, cases=results,
        hours_per_case_including_warmup=9504,
        total_hourly_values_checked=sum(r['hourly_input_values_checked'] for r in results),
        cases_passing_selected_input_checks=sum(r['passed'] for r in results),
        full_normative_input_acceptance=False,can_issue=False,
        originals_modified=False,expected_outputs_used=False,
        numerical_equality_limit_is_not_normative_acceptance=True,
        floor_zero_absorptance_is_zero_underside_irradiance_representation=True,
        air_density_altitude_correction_already_in_prescribed_flow_not_applied_twice=True,
        internal_gain_total_200w_preserved_despite_inconsistent_printed_1_453_w_m2=True)
    if output.exists():raise ValueError('Use a fresh evidence destination')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='cases'}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    run(p.parse_args().output.resolve())
