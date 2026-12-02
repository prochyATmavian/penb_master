"""Extract public EPB inputs and INDEPENDENT cached results without VBA.

Only local research fixtures; not distributed in the plugin. No calculated
result from our implementation is ever written into the expected files.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'validation/penb/epb-2026'
SOURCE_SHA = '53563bf1fe4b5dbf9cff59768532ff6edafd49598361d994f859e41a1d2edb8e'


def sha(data): return hashlib.sha256(data).hexdigest()


def save(path, data):
    path.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode(), mtime=0))


def extract():
    original = (BASE / 'demo.zip').read_bytes()
    if sha(original) != SOURCE_SHA: raise ValueError('EPB original hash mismatch')
    with zipfile.ZipFile(io.BytesIO(original)) as archive:
        member = next(n for n in archive.namelist() if '/DemoCalc_' in n and 'SFHn_Sbg_2026' in n)
        data = archive.read(member)
    w = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    # Read small sheets once. Repeated cell() on read_only sheets rescans XML.
    iz = list(w['Input_z'].iter_rows(max_row=84, max_col=24, values_only=True))
    gi = list(w['Input_GrFl'].iter_rows(max_row=45, max_col=4, values_only=True))
    go = list(w['Calc_GrFl'].iter_rows(max_row=29, max_col=15, values_only=True))
    z = lambda row,col=4: iz[row-1][col-1]
    g = lambda row: gi[row-1][3]
    basis = dict(title='EPB Center SFHn Strasbourg slab example', edition='3.00 / 2026-02-16',
                 sha256=sha(data), locator=member)
    ground = dict(method='EPB-Center-3.00-slab-on-ground', source_basis=basis,
        area_m2=g(6), exposed_perimeter_m=g(7), wall_thickness_m=g(9),
        floor_resistance_m2k_w=g(41), ground_conductivity_w_mk=g(37),
        ground_volumetric_capacity_j_m3k=g(38), interior_surface_resistance_m2k_w=g(45),
        exterior_surface_resistance_m2k_w=g(44), thickness_internal_resistance_m2k_w=g(28) or 0,
        perimeter_bridge_w_mk=g(30), internal_mean_c=g(15), internal_amplitude_k=g(16),
        external_mean_c=g(18), external_amplitude_k=g(19), internal_lead_months=g(21) or 0,
        external_lag_months=g(22), minimum_temperature_month=int(g(23)), periodic_penetration_depth_m=g(24))
    surfaces = []
    for col in range(5,25):
        subtype, area = z(30,col), z(33,col)
        if subtype == 'NA': break
        if not area: continue
        if subtype not in ['GR','OP','W','PART']: raise ValueError('Unsupported source subtype '+str(subtype))
        if subtype == 'PART' and z(42,col) not in [None,0]: raise ValueError('Adjacent zone requires separate implementation')
        numeric = lambda row: float(z(row,col)) if isinstance(z(row,col),(float,int)) else 0.
        surfaces.append(dict(id=f'eli{col-4}: {z(29,col)}',kind='window' if subtype=='W' else 'opaque',
            boundary={'GR':'ground','OP':'outdoors','W':'outdoors','PART':'internal_mass'}[subtype],
            area_m2=area, resistance_m2k_w=z(35,col), capacity_j_m2k=numeric(36),
            mass_class=z(37,col), solar_absorptance=numeric(38),
            window_solar_transmittance=numeric(83) if subtype=='W' else 0.,
            solar_plane=z(41,col), hci_w_m2k=numeric(43), hri_w_m2k=numeric(44),
            hce_w_m2k=numeric(45), hre_w_m2k=numeric(46), sky_view=numeric(47)))
    clim = list(w['ClimDat_t'].iter_rows(min_row=21,max_row=9524,max_col=64,values_only=True))
    profiles = list(w['Input_t'].iter_rows(min_row=7,max_row=9510,max_col=21,values_only=True))
    headings = list(w['ClimDat_t'].iter_rows(min_row=16,max_row=16,max_col=64,values_only=True))[0]
    wanted = {s['solar_plane'] for s in surfaces}
    planes = {headings[c]:c for c in range(20,64,2) if headings[c] in wanted}
    if set(planes)!=wanted: raise ValueError('Missing source solar plane')
    hours = [dict(month=int(c[5]),hour_ending=int(c[7]),temperature_c=c[12],
        irradiation_w_m2={plane:c[index] for plane,index in planes.items()},
        heating_setpoint_c=p[13],cooling_setpoint_c=p[14],airflow_m3_h=p[16],internal_gains_w=p[20])
        for c,p in zip(clim,profiles)]
    case = dict(name='EPB SFHn Strasbourg',method='EPB-Center-3.00-research',
        scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=basis,
        solar_data_policy='signed_published_reference',floor_area_m2=z(12),
        air_furniture_capacity_j_m2k=z(13),air_capacity_wh_m3k=z(8),
        internal_convective_fraction=z(14),solar_convective_fraction=z(15),
        heating_convective_fraction=z(16),cooling_convective_fraction=z(17),
        heating_capacity_w=z(18),cooling_capacity_w=abs(z(19)),thermal_bridges_w_k=z(21),
        sky_temperature_difference_k=z(6),initial_temperature_c=20,warmup_hours=744,
        surfaces=surfaces,hours=hours,ground=ground)
    out = list(w['Output_m'].iter_rows(min_row=9,max_row=21,max_col=27,values_only=True))
    hourly = list(w['Output_t'].iter_rows(min_row=751,max_row=9510,min_col=30,max_col=33,values_only=True))
    expected = dict(annual_heating_need_kwh=out[-1][25],annual_cooling_need_kwh=out[-1][26],
        monthly=[dict(month=i+1,heating_need_kwh=r[25],cooling_need_kwh=r[26]) for i,r in enumerate(out[:12])],
        hourly=[dict(power_w=r[0],operative_temperature_c=r[1],air_temperature_c=r[2],radiant_temperature_c=r[3]) for r in hourly])
    expected_ground = {key:go[row-1][3] for key,row in dict(characteristic_dimension_m=5,equivalent_thickness_m=7,
        u_ground_w_m2k=10,effective_floor_resistance_m2k_w=11,steady_coefficient_w_k=13,
        internal_periodic_coefficient_w_k=14,external_periodic_coefficient_w_k=15,
        half_metre_ground_resistance_m2k_w=16,half_metre_ground_capacity_j_m2k=17,
        virtual_layer_resistance_m2k_w=18).items()}
    expected_ground['monthly'] = [dict(month=i+1,**{key:go[row-1][i+3] for key,row in dict(
        internal_temperature_c=21,external_sinusoid_c=22,steady_flow_w=23,internal_periodic_flow_w=24,
        external_periodic_flow_w=25,heat_flow_w=26,virtual_temperature_c=27,annual_delta_coefficient_w_k=29).items()}) for i in range(12)]
    w.close()
    inp, exp = BASE/'SFHn-research-input.json.gz', BASE/'SFHn-research-expected.json.gz'
    save(inp,case); save(exp,dict(thermal=expected,ground=expected_ground))
    manifest=dict(id='EPB-2026-SFHn-research',name='Rodinný dům EPB · Štrasburk',
        source_url='https://epb.center/document/demo-en-iso-52016-1/',source_archive_sha256=SOURCE_SHA,
        source_member=member,source_member_sha256=sha(data),input_file=inp.name,input_sha256=sha(inp.read_bytes()),
        expected_file=exp.name,expected_sha256=sha(exp.read_bytes()),
        extraction='Input_z E:Q, Input_GrFl D6:D45, Input_t rows 7:9510, ClimDat_t rows 21:9524. Expected: Output_m Z:AA9:21, Output_t AD:AG751:9510, Calc_GrFl D5:O29.',
        source_anomalies=['Calc_GrFl!D7 uses blank Input_GrFl!D28; zero operand retained explicitly.',
            'PART internal-mass boundary follows the spreadsheet approximation, not a coupled-room solver.'],
        tolerance=dict(absolute_kwh=1e-6,absolute_w=1e-5,absolute_k=1e-7,
            origin='Pre-existing project numerical-reproduction criteria, not normative acceptance limits.'),
        license='CC BY-NC-ND 4.0; unmodified original, local noncommercial research; not plugin distribution')
    (BASE/'SFHn-research.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Extracted SFHn: 9504 input / 8760 independent expected hours; separate ground expected values.')


if __name__=='__main__': extract()
