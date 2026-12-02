"""Extract published reference data without Excel/VBA execution.

Only locally retained originals. Expected outputs never enter the calculator.
EPB spreadsheets are CC BY-NC-ND 4.0; keep originals unmodified, local research
use, do not redistribute workbooks through the plugin.
"""
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import fitz
import openpyxl

DEST=ROOT/'validation/penb'


def sha(data):return hashlib.sha256(data).hexdigest()


def extract(epb_case='BEST600'):
    archive=DEST/'epb-2026/demo.zip'
    z=zipfile.ZipFile(archive)
    member=next(n for n in z.namelist() if '/DemoCalc_' in n and epb_case+'_' in n)
    data=z.read(member)
    w=openpyxl.load_workbook(io.BytesIO(data),data_only=True,read_only=True,keep_links=False)
    iz=w['Input_z'];cl=w['ClimDat_m'];mh=w['Calc_H_m'];t=w['Input_t']
    assert all(mh[x].value==0 for x in ['AA5','AH5'])
    assert iz['E33'].value==0 # Ground absent, so this scope genuinely applies.
    basis=dict(title=f'EPB Center ISO 52016-1 demo {epb_case} 2026',edition='3.00 / 2026-02-16',sha256=sha(data),locator=member)
    elements=[]
    for col in range(6,13):
        v=lambda r:iz.cell(r,col).value
        area=v(33);u=1/(v(35)+1/(v(43)+v(44))+1/(v(45)+v(46)))
        elements.append(dict(id=str(v(29)),kind='window' if v(30)=='W' else 'opaque',boundary='outdoors',
            area_m2=area,u_w_m2k=u,solar_plane=v(41),
            solar_aperture_m2=area*v(39) if v(30)=='W' else area*u*v(38)/(v(45)+v(46)),
            sky_loss_w=area*u/(v(45)+v(46))*v(46)*v(47)*iz['D6'].value))
    climate=[]
    for r in range(8,20):
        climate.append(dict(month=cl.cell(r,2).value,hours=cl.cell(r,3).value,temperature_c=cl.cell(r,6).value,
            irradiation_kwh_m2={cl.cell(6,c).value:cl.cell(r,c).value for c in range(12,20)}))
    # Input_t row 751 is Jan 1, 01:00 after initialization. This case has
    # invariant airflow, gains and heating setpoint; verify the entire year.
    profiles=list(t.iter_rows(min_row=751,max_row=9510,values_only=True))
    assert len(profiles)==8760
    lower=w['Method_input']['D126'].value
    assert all(abs(r[16]-53.136)<1e-9 and r[20]==200 and r[13] in [20,lower] for r in profiles)
    intermittent=mh['T5'].value>0
    case=dict(name=f'EPB Center {epb_case} / monthly heating',method='ISO-52016-1:2017-6.6-recurring-setback' if intermittent else 'ISO-52016-1:2017-6.6-continuous',
        scope='single_zone_recurring_setback_heating' if intermittent else 'single_zone_continuous_heating',
        setback=dict(duration_h=mh['T4'].value,repeats_per_week=mh['T5'].value,lower_setpoint_c=lower) if intermittent else None,
        climate_basis=basis,profile_basis=basis,parameter_basis=basis,
        floor_area_m2=iz['D12'].value,capacity_j_m2k=iz['D23'].value,air_capacity_wh_m3k=iz['D8'].value,
        airflow_m3_h=53.136,recovery_efficiency=0,heating_setpoint_c=20,internal_gains_w=200,
        thermal_bridges_w_k=iz['D21'].value,utilization_a0=mh['AV6'].value,utilization_tau0_h=mh['AV7'].value,
        surfaces=elements,climate=climate)
    expected=dict(htr_w_k=iz['Y66'].value,hve_w_k=mh['H14'].value,time_constant_h=mh['L14'].value,
        annual_heating_need_kwh=mh['AW26'].value,
        monthly=[dict(month=mh.cell(r,2).value,heating_need_kwh=mh.cell(r,49).value,
            transmission_kwh=mh.cell(r,43).value,ventilation_kwh=mh.cell(r,44).value,
            solar_kwh=mh.cell(r,13).value,sky_loss_kwh=mh.cell(r,14).value,
            gain_utilization=mh.cell(r,48).value) for r in range(14,26)])
    epb=dict(id=f'EPB-2026-{epb_case}-monthly',source_archive_sha256=sha(archive.read_bytes()),
        source_member_sha256=sha(data),source_member=member,
        scope='Monthly heating (explicit recurring setback if present), not hourly BESTEST and not whole Czech PENB',
        extraction='Input_z: areas, layer resistance, film coefficients, optical properties, capacity; Input_t: constant profiles; ClimDat_m: climate. Expected: Calc_H_m and Input_z Y66.',
        tolerance=dict(kind='numerical_reproduction',relative=1e-10,absolute=1e-7,
            origin='Project numerical reproduction criterion, NOT an ISO or MPO prescribed tolerance'),input=case,expected=expected)
    (DEST/f'epb-2026/{epb_case}.json').write_text(json.dumps(epb,ensure_ascii=False,indent=2)+'\n')
    # Three independent published MPO system/geometry cases. Shared geometry is
    # intentionally retained; heating and cooling demands below are COMPONENT
    # boundary inputs from appendix 3, not recomputed or claimed as validated.
    original=DEST/'mpo-2014/reference.pdf';pdf=fitz.open(original)
    elements=[dict(area_m2=a,u_w_m2k=u,b=1,reference_u_w_m2k=un) for a,u,un in
        [(350,.25,.30),(100,.20,.24),(100,.30,.45),(25,1.2,1.5),(25,1.2,1.5)]]
    fixtures=[]
    for num,first,output,need,cooling in [(1,36,91,18772,0),(2,38,94,12044,0),(3,40,97,12044,5928)]:
        p=output
        input_case=dict(elements=elements,delta_u=.10,reference_delta_u=.02,reference_reduction=.8,
            flow_m3_h=270 if num==1 else 156.25,recovery=0 if num==1 else .8,air_capacity_wh_m3k=.33,
            floor_area_m2=250,lighting_kwh_m2a=4.5,heating_need_kwh=need,cooling_need_kwh=cooling,
            generation=.9,emission=.88,distribution=.90,
            cooling_generation=3.5,cooling_emission=.95,cooling_distribution=.90,
            fan_sfp_ws_m3=0 if num==1 else 1000,fan_hours=8760,
            dhw=dict(volume_m3=1000,hot_c=60,cold_c=10,storage_l=500,storage_loss_wh_l_day=5,
                pipes_m=20,pipe_loss_wh_m_day=100,generation=.9,days=365,water_capacity_j_kgk=4180),
            primary_factors_historical=dict(gas=1.1,electricity=3.0))
        expected=dict(htr_w_k=257.5,mean_u_w_m2k=.429,reference_htr_w_k=208.8,reference_mean_u_w_m2k=.348,
            hve_w_k=89.1 if num==1 else 10.3,hve_cooling_w_k=89.1 if num==1 else 51.6,
            heating_delivered_kwh=26336 if num==1 else 16897,dhw_delivered_kwh=66331,
            cooling_delivered_kwh=1981 if num==3 else 0,lighting_delivered_kwh=1125,
            fan_delivered_kwh=0 if num==1 else 380,
            total_delivered_kwh=[93792,84733,86713][num-1],nonrenewable_primary_kwh=[105308,96066,102008][num-1])
        # Verify source transcription with original text, not calculator results.
        texts=[pdf[n-1].get_text(sort=True) for n in [first,first+1,p,p+1]]
        (DEST/f'mpo-2014/test-{num:02d}-source.txt').write_text('\n\n'.join(f'PDF page {n}\n{text}' for n,text in zip([first,first+1,p,p+1],texts)))
        fixtures.append(dict(id=f'MPO-2014-{num:02d}',source_sha256=sha(original.read_bytes()),input_pages=[first,first+1],
            expected_pages=[p,p+1],tolerance_pages=[163,164],
            scope='Component tests only: envelope, ventilation, prescribed system factors, DHW, lighting and accounting',
            additional_assumptions=dict(cold_water_temperature_c=10,water_heat_capacity_j_kgk=4180,
                source='Explicit engineering inputs for water energy balance; these two constants are not printed on the MPO system input pages. Not an independent validation of their national normative selection.'),
            supplied_boundary_inputs=['heating_need_kwh','cooling_need_kwh'],
            unvalidated=['Monthly heat/cooling needs from TNI climate','Complete reference building/system chain','Historical classes'],
            precision={k:3 if 'mean_u' in k else 1 if 'w_k' in k else 0 for k in expected},
            tolerance_percent=0,input=input_case,expected=expected))
    (DEST/'mpo-2014/cases.json').write_text(json.dumps(fixtures,ensure_ascii=False,indent=2)+'\n')
    print(f'Extracted EPB {epb_case} and 3 MPO component cases. No Excel macros executed.')


if __name__=='__main__':
    extract('BEST600')
    extract('BEST940')
