#!/usr/bin/env python3
"""Read-only literal climate/input audit for six current ISO fixtures.

Uses the original legal electronic climate workbook, not reconstructed weather.
Primary equation facts are explicit fresh-read reports from the parent agent.
This audit changes no calculation, fixture, expected output or tolerance.
"""
from pathlib import Path
import argparse, datetime, gzip, hashlib, json
import xlrd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/'validation/penb/iso52016-current-2026-10-19'
CLIMATE = ROOT/'validation/penb/iso52016-2017/ISO_52016_1_BESTEST_ClimData_2016.08.24.xls'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(output):
    output.mkdir(parents=True, exist_ok=False)
    source = json.loads((DATA/'source.json').read_text())
    sheet = xlrd.open_workbook(str(CLIMATE)).sheet_by_index(0)
    planes = ['NV', 'EV', 'SV', 'WV', 'N45', 'S45', 'VOID', 'HOR']
    climate = [sheet.row_values(5+i) for i in range(9504)]
    findings = []
    for entry in source['cases']:
        path = DATA/entry['input_file']
        assert sha(path) == entry['input_sha256']
        case = json.loads(gzip.decompress(path.read_bytes()))
        errors = dict(month=0, calculation_hour=0, hour_ending=0, temperature_c=0,
            irradiation_w_m2={p:0 for p in planes})
        for index, (hour, row) in enumerate(zip(case['hours'], climate)):
            errors['month'] += hour['month'] != row[1]
            errors['calculation_hour'] += index+1 != row[0]
            errors['hour_ending'] += hour['hour_ending'] != index%24+1
            errors['temperature_c'] = max(errors['temperature_c'], abs(hour['temperature_c']-row[5]))
            for column, plane in enumerate(planes, 6):
                errors['irradiation_w_m2'][plane] = max(errors['irradiation_w_m2'][plane],abs(hour['irradiation_w_m2'][plane]-row[column]))
        assert all(v==0 for k,v in errors.items() if k!='irradiation_w_m2')
        assert all(v==0 for v in errors['irradiation_w_m2'].values())
        repeated = all(a == b for a,b in zip(case['hours'][:744],case['hours'][-744:]))
        assert repeated
        surfaces = case['surfaces']
        air_capacity = case['floor_area_m2']*case['air_furniture_capacity_j_m2k']
        physical_area = sum(s['area_m2'] for s in surfaces)
        assert case['floor_area_m2']==48 and case['air_furniture_capacity_j_m2k']==10000
        assert air_capacity==480000 and physical_area==171.6
        assert case['internal_convective_fraction']==.4 and case['solar_convective_fraction']==.1
        assert case['heating_convective_fraction']==1 and case['cooling_convective_fraction']==1
        assert all(h['internal_gains_w']==200 for h in case['hours'])
        january = case['hours'][744+72:744+96]
        findings.append(dict(case=entry['id'],input_sha256=sha(path),hours_compared=9504,
            climate_scalar_cells_compared=9504*9,climate_scalar_maximum_errors=errors,
            december_warmup_exactly_repeats_final_december_all_hour_fields=repeated,
            warmup_hours=744,year_hours=8760,january04_index_zero_based=72,
            january04_climate_workbook_row_1based=5+744+72+1,
            january04_temperatures_c=[h['temperature_c'] for h in january],
            january04_heating_setpoints_c=[h['heating_setpoint_c'] for h in january],
            january04_first20c_hour_ending=(next((h['hour_ending'] for h in january if h['heating_setpoint_c']==20),None)),
            air_furniture_capacity_j_k=air_capacity,total_interior_area_including_window_m2=physical_area,
            window_area_m2=sum(s['area_m2'] for s in surfaces if s['kind']=='window'),
            internal_gain_total_w=200,literal_conflicting_density_total_w=1.453*48,
            extra_air_capacity_added=False,source_negative_irradiance_preserved=True,
            normative_acceptance=False))
    report=dict(reviewed_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        scope='Fresh literal read-only audit against original9504-row electronicISOclimate and explicitly reported current primary clauses',
        evidence_kind='new_read_of_existing_workbook_and_fixtures;notnewthermaltest',
        climate_source=dict(path=str(CLIMATE.relative_to(ROOT)),sha256=sha(CLIMATE),
            sheet=sheet.name,data_first_excel_row_1based=6,data_rows=9504,
            original_header_initialization_note=sheet.cell_value(0,5),
            original_header_weather_provenance=sheet.cell_value(1,5)),
        primary_equations_read_by_parent=dict(reviewed_on='2026-10-25',
            eq63='CSN508210p87:κ_m,int,a*A_usealreadyincludesairandfurniture,10000J/(m2K).',
            eq39='CSN508210p78: [(1-f_int,c)Φ_int+(1-f_sol,c)Φ_sol+(1-f_HC,c)Φ_HC]/A_tot;A_totincludeswindows;transparentandopaqueinteriorsurfaces.',
            extra_absorptance_or_view_factor_on_radiant_gain_rhs=False,
            limitation='Primary clauses freshly physically read by parent and supplied as trusted task evidence; this subtask did not re-extract thatPDF.'),
        cases=findings,total_hours_compared=sum(c['hours_compared'] for c in findings),
        total_climate_scalar_cells_compared=sum(c['climate_scalar_cells_compared'] for c in findings),
        exact_climate_equal=True,source_gain_conflict_resolved=False,
        source_gain_conflict='Currenttext simultaneously specifies200Wand1.453W/m2;fixtureusesprescribed200Wtotal;neitheralternativeisadoptedfromtargetmatching.',
        shared_kernel_patch_proposed=False,backend_changed=False,original_inputs_changed=False,
        original_targets_changed=False,thresholds_changed=False,normative_acceptance=False)
    path=output/'source-transcription.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    assert json.loads(path.read_text())['total_climate_scalar_cells_compared']==513216
    print(json.dumps(dict(report=str(path),sha256=sha(path),exact_climate_equal=True,cases=len(findings),climate_cells=513216)))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args().output.resolve())
