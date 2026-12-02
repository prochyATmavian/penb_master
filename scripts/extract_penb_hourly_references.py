"""Read cached EPB Center values; never execute Excel, formulas or VBA.

Input and expected output are separate files. Original demo is retained locally
under CC BY-NC-ND 4.0; these research fixtures are not packaged with the plugin.
"""
import gzip
import hashlib
import io
import json
import zipfile
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'validation/penb/epb-2026'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    # Reproducible compressed bytes, no current timestamp in the gzip header.
    path.write_bytes(gzip.compress(json.dumps(value, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode(), mtime=0))


def extract(name):
    original = DEST / 'demo.zip'
    with zipfile.ZipFile(original) as archive:
        member = next(n for n in archive.namelist() if '/DemoCalc_' in n and name + '_' in n)
        data = archive.read(member)
    w = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    iz = w['Input_z']
    surfaces = []
    for col in range(6, 13):
        v = lambda row: iz.cell(row, col).value
        assert v(30) in ['OP', 'W']
        surfaces.append(dict(id=str(v(29)), kind='window' if v(30) == 'W' else 'opaque',
            boundary='outdoors', area_m2=v(33), resistance_m2k_w=v(35),
            capacity_j_m2k=0 if v(30) == 'W' else v(36), mass_class=v(37),
            solar_absorptance=v(38), window_solar_transmittance=v(39) if v(30) == 'W' else 0,
            solar_plane=v(41), hci_w_m2k=v(43), hri_w_m2k=v(44),
            hce_w_m2k=v(45), hre_w_m2k=v(46), sky_view=v(47)))
    climate_rows = list(w['ClimDat_t'].iter_rows(min_row=21, max_row=9524, max_col=36, values_only=True))
    profile_rows = list(w['Input_t'].iter_rows(min_row=7, max_row=9510, max_col=21, values_only=True))
    expected_rows = list(w['Output_t'].iter_rows(min_row=7, max_row=9510, max_col=33, values_only=True))
    assert len(climate_rows) == len(profile_rows) == len(expected_rows) == 9504
    planes = {w['ClimDat_t'].cell(16, c).value: c - 1 for c in range(21, 37, 2)}
    hours = []
    for c, p in zip(climate_rows, profile_rows):
        assert c[5] == p[2] and c[7] == p[5]
        hours.append(dict(month=c[5], hour_ending=c[7], temperature_c=c[12],
            irradiation_w_m2={plane: c[col] for plane, col in planes.items()},
            heating_setpoint_c=p[13], cooling_setpoint_c=p[14],
            airflow_m3_h=p[16], internal_gains_w=p[20]))
    assert hours[744]['month'] == 1 and hours[744]['hour_ending'] == 1
    basis = dict(title=f'EPB Center ISO 52016-1 demo {name}', edition='3.00 / 2026-02-16',
        sha256=digest(data), locator=member)
    case = dict(name=f'EPB {name} hourly', method='ISO-52016-1:2017-6.5-sensible',
        scope='single_zone_outdoor_sensible', source_basis=basis,
        solar_data_policy='signed_published_reference',
        floor_area_m2=iz['D12'].value, air_furniture_capacity_j_m2k=iz['D13'].value,
        air_capacity_wh_m3k=iz['D8'].value, internal_convective_fraction=iz['D14'].value,
        solar_convective_fraction=iz['D15'].value, heating_convective_fraction=iz['D16'].value,
        cooling_convective_fraction=iz['D17'].value, heating_capacity_w=iz['D18'].value,
        cooling_capacity_w=iz['D19'].value, thermal_bridges_w_k=iz['D21'].value,
        sky_temperature_difference_k=iz['D6'].value, initial_temperature_c=20,
        warmup_hours=744, surfaces=surfaces, hours=hours)
    expected = dict(annual_heating_need_kwh=w['Output_m']['Z21'].value,
        annual_cooling_need_kwh=w['Output_m']['AA21'].value,
        monthly=[dict(month=r - 8, heating_need_kwh=w['Output_m'].cell(r, 26).value,
            cooling_need_kwh=w['Output_m'].cell(r, 27).value) for r in range(9, 21)],
        hourly=[dict(power_w=r[29], operative_temperature_c=r[30], air_temperature_c=r[31],
            radiant_temperature_c=r[32]) for r in expected_rows[744:]])
    w.close()
    base = dict(id=f'EPB-2026-{name}-hourly', source_archive_sha256=digest(original.read_bytes()),
        source_member=member, source_member_sha256=digest(data),
        source_url='https://epb.center/document/demo-en-iso-52016-1/',
        scope='ISO 52016 sensible hourly example, outdoor boundaries; not full Czech PENB',
        extraction='Input_z F:L rows 29–47; ClimDat_t rows 21–9524; Input_t rows 7–9510. Expected: Output_t rows 751–9510, AD:AG and Output_m Z:AA rows 9–21.',
        initial_temperature_basis='Explicit numerical initialization 20 C; December 744-hour warmup; initial state not independently specified by this fixture.',
        source_anomalies='The published climatic sheet has 20 negative NV/WV plane irradiances in 10 hours. Retained exactly for reproduction, not silently clipped. This research input is unsuitable as physically validated normative climate.',
        tolerance=dict(kind='project_numerical_reproduction', absolute_kwh=1e-6,
            absolute_w=1e-5, absolute_k=1e-7,
            origin='Project diagnostic criterion; NOT a tolerance prescribed by ISO, EPB Center or MPO.'))
    inp = DEST / f'{name}-hourly-input.json.gz'
    exp = DEST / f'{name}-hourly-expected.json.gz'
    save(inp, case)
    save(exp, expected)
    base.update(input_file=inp.name, input_sha256=digest(inp.read_bytes()),
        expected_file=exp.name, expected_sha256=digest(exp.read_bytes()))
    (DEST / f'{name}-hourly.json').write_text(json.dumps(base, ensure_ascii=False, indent=2) + '\n')
    print(f'{name}: 9504 input hours, 8760 independent output hours; {inp.stat().st_size + exp.stat().st_size} bytes')


if __name__ == '__main__':
    for name in ['BEST600', 'BEST940']:
        extract(name)
