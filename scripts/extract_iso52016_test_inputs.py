"""Extract six test inputs, keeping the original ISO electronic insert intact.

Requires the research environment (openpyxl and xlrd). No macros or formulas
are executed. This is local validation material, excluded from the plugin.
Expected values are deliberately absent from the input files.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile

import openpyxl
import xlrd

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'validation/penb/iso52016-2017'


def sha(data):return hashlib.sha256(data).hexdigest()


def extract():
    original=DEST/'ISO_52016_1_BESTEST_ClimData_2016.08.24.xls'
    sheet=xlrd.open_workbook(original).sheet_by_index(0)
    climate=[sheet.row_values(i) for i in range(5,9509)]
    assert len(climate)==9504 and climate[744][1]==1
    archive=ROOT/'validation/penb/epb-2026/demo.zip'
    sources=[]
    with zipfile.ZipFile(archive) as z:
        for name in ['600','640','900','940']:
            member=next(n for n in z.namelist() if '/Input_ISO' in n and f'BESTEST{name}_' in n)
            data=z.read(member)
            book=openpyxl.load_workbook(io.BytesIO(data),read_only=True,data_only=True,keep_links=False)
            iz,ic,im=book['Input_z'],book['Input_c'],book['Method_input']
            materials={ic.cell(r,3).value:[ic.cell(r,c).value for c in range(4,9)] for r in range(7,15)}
            surfaces=[]
            for col in range(6,13):
                v=lambda r:iz.cell(r,col).value
                resistance,capacity,mass,absorptance,g=materials[v(32)]
                surfaces.append(dict(id=v(29),kind='window' if v(30)=='W' else 'opaque',boundary='outdoors',
                    area_m2=v(33),resistance_m2k_w=1/2.984-.17 if v(30)=='W' else resistance,capacity_j_m2k=0 if v(30)=='W' else capacity,
                    mass_class=mass,solar_absorptance=absorptance,window_solar_transmittance=g,
                    solar_plane=v(36),hci_w_m2k=v(38),hri_w_m2k=v(39),hce_w_m2k=v(40),hre_w_m2k=v(41),sky_view=v(42)))
            assert sum(s['area_m2'] for s in surfaces if s['kind']=='window')==12
            profile=list(book['Input_p'].iter_rows(min_row=17,max_row=9520,max_col=23,values_only=True))
            hours=[]
            for i,(w,p) in enumerate(zip(climate,profile)):
                assert p[2]==i+1 and p[5]==i%24+1
                hours.append(dict(month=int(w[1]),hour_ending=i%24+1,temperature_c=w[5],
                    irradiation_w_m2=dict(zip(['NV','EV','SV','WV','N45','S45','VOID','HOR'],w[6:14])),
                    heating_setpoint_c=p[15],cooling_setpoint_c=p[16],airflow_m3_h=p[19]*48*3.6,
                    internal_gains_w=sum(p[20:23])*48))
            assert all(abs(h['internal_gains_w']-200)<1e-10 and abs(h['airflow_m3_h']-53.136)<1e-10 for h in hours)
            basis=dict(title='ISO 52016-1 test climate with EPB Center test-cell input transcription',
                edition='2017 test specification / EPB input 2026-02-12',sha256=sha(data+original.read_bytes()),
                locator=member+'; ISO 52016-1 7.2.2 and original electronic climate insert')
            case=dict(name='ISO 52016-1 case '+name,method='ISO-52016-1:2017-6.5-sensible',scope='single_zone_outdoor_sensible',
                source_basis=basis,solar_data_policy='signed_published_reference',floor_area_m2=im['D10'].value,
                air_furniture_capacity_j_m2k=im['D13'].value,air_capacity_wh_m3k=1.204*1006/3600,
                internal_convective_fraction=im['D42'].value,solar_convective_fraction=im['D43'].value,
                heating_convective_fraction=im['D23'].value,cooling_convective_fraction=im['D24'].value,
                heating_capacity_w=1e6,cooling_capacity_w=1e6,thermal_bridges_w_k=im['D17'].value,
                sky_temperature_difference_k=im['D44'].value,initial_temperature_c=20,warmup_hours=744,surfaces=surfaces,hours=hours)
            for suffix in ['', 'FF'] if name in ['600','900'] else ['']:
                value={**case,'name':case['name']+suffix}
                if suffix:value.update(heating_capacity_w=0,cooling_capacity_w=0)
                content=gzip.compress(json.dumps(value,separators=(',',':'),allow_nan=False).encode(),mtime=0)
                filename=f'{name}{suffix}-input.json.gz';(DEST/filename).write_bytes(content)
                sources.append(dict(id=name+suffix,input_file=filename,input_sha256=sha(content),source_member=member,source_member_sha256=sha(data)))
            book.close()
    metadata=dict(climate_url='https://standards.iso.org/iso/52016/-1/ed-1/ISO_52016_1_BESTEST_ClimData_2016.08.24.xls',
        climate_file=original.name,climate_sha256=sha(original.read_bytes()),
        licence_url='https://www.iso.org/terms-conditions-licence-agreement.html#Customer-Licence',
        use='Local tests for the purpose specified in ISO 52016-1; original insert retained unmodified, not packaged in plugin.',
        test_cell_archive_sha256=sha(archive.read_bytes()),cases=sources,
        initialization='20 C numerical initial state and original December 744-hour warmup.',
        source_anomalies=['Original ISO climate contains 20 negative plane irradiation values; retained for exact source tests only.',
            'Czech printed annual case-900 entries in tables 28/29 conflict with the pattern of their monthly values and primary implementer reports; no case-900 expected result is silently substituted.'],
        input_transcription_complete=False,
        remaining_input_checks=['The floor first-conductance exception and the selection of layer capacities versus prescribed capacity classes still require resolution.',
            'The EPB construction resistances are retained unrounded; the norm prints rounded layer sums and a different glazing resistance, which is explicitly applied here.'],
        acceptance='ISO 52016-1 7.2 supplies reference results but no numerical pass/fail tolerance; report deviations without inventing one.')
    (DEST/'source.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':extract()
