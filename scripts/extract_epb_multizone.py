"""Extract untouched EPB multizone geometry/profiles and separate diagnostics.

The original annual-iteration outputs are NOT an exact oracle for our shared
wall solver. They are retained separately to expose the algorithm difference.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile
import openpyxl

BASE=Path(__file__).resolve().parents[1]/'validation/penb/epb-2026'
SOURCE_SHA='315134fb71634048484c17c3ff8f13d27660ed2a2d4255cee17c80ba02dc159b'
def sha(body): return hashlib.sha256(body).hexdigest()
def save(path,value):
    path.write_bytes(gzip.compress(json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),mtime=0))


def extract():
    original=(BASE/'multizone.zip').read_bytes()
    if sha(original)!=SOURCE_SHA: raise ValueError('Original multizone hash mismatch')
    zones=[]; expected={}; contacts=[]; members=[]
    with zipfile.ZipFile(io.BytesIO(original)) as arc:
        for i in [1,2,3]:
            member=next(n for n in arc.namelist() if '/MZ2-DemoCalc_' in n and f'_Z{i}_' in n)
            data=arc.read(member); members.append(dict(member=member,sha256=sha(data)))
            w=openpyxl.load_workbook(io.BytesIO(data),read_only=True,data_only=True,keep_links=False)
            iz=list(w['Input_z'].iter_rows(max_row=84,max_col=24,values_only=True))
            v=lambda r,c=4:iz[r-1][c-1]
            basis=dict(title='EPB Center multizone example Z'+str(i),edition='3.00 / 2026-02-16',sha256=sha(data),locator=member)
            surfaces=[]
            for col in range(5,25):
                kind,area=v(30,col),v(33,col)
                if kind=='NA' or not area: continue
                numeric=lambda r:float(v(r,col)) if isinstance(v(r,col),(int,float)) else 0.
                if kind=='PART':
                    adjacent=int(v(42,col))
                    if not adjacent: raise ValueError('Same-zone PART is outside shared-wall scope')
                    contacts.append(dict(zone=i,adjacent=adjacent,area=area,r=v(35,col),capacity=v(36,col),mass=v(37,col),
                        hci=v(43,col),hri=v(44,col),hce=v(45,col),hre=v(46,col),basis=basis,cell=f'Input_z column {col}'))
                    continue
                if kind not in ['OP','W']: raise ValueError('Unsupported source boundary '+kind)
                surfaces.append(dict(id=f'eli{col-4}: {v(29,col)}',kind='window' if kind=='W' else 'opaque',boundary='outdoors',
                    area_m2=area,resistance_m2k_w=v(35,col),capacity_j_m2k=0 if kind=='W' else v(36,col),mass_class=v(37,col),
                    solar_absorptance=numeric(38),window_solar_transmittance=numeric(83) if kind=='W' else 0.,solar_plane=v(41,col),
                    hci_w_m2k=v(43,col),hri_w_m2k=v(44,col),hce_w_m2k=v(45,col),hre_w_m2k=v(46,col),sky_view=v(47,col)))
            climate=list(w['ClimDat_t'].iter_rows(min_row=21,max_row=9524,max_col=64,values_only=True))
            profile=list(w['Input_t'].iter_rows(min_row=7,max_row=9510,max_col=21,values_only=True))
            headings=list(w['ClimDat_t'].iter_rows(min_row=16,max_row=16,max_col=64,values_only=True))[0]
            wanted={s['solar_plane'] for s in surfaces}; planes={headings[c]:c for c in range(20,64,2) if headings[c] in wanted}
            if set(planes)!=wanted or len(climate)!=9504 or len(profile)!=9504: raise ValueError('Incomplete climate/profile')
            hours=[dict(month=int(c[5]),hour_ending=int(c[7]),temperature_c=c[12],irradiation_w_m2={k:c[j] for k,j in planes.items()},
                heating_setpoint_c=p[13],cooling_setpoint_c=p[14],airflow_m3_h=p[16],internal_gains_w=p[20]) for c,p in zip(climate,profile)]
            zones.append(dict(id=f'Z{i}',name=f'EPB Z{i} '+('lehká nevytápěná' if i==3 else 'těžká vytápěná'),
                method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=basis,
                solar_data_policy='signed_published_reference',floor_area_m2=v(12),air_furniture_capacity_j_m2k=v(13),air_capacity_wh_m3k=v(8),
                internal_convective_fraction=v(14),solar_convective_fraction=v(15),heating_convective_fraction=v(16),cooling_convective_fraction=v(17),
                heating_capacity_w=v(18),cooling_capacity_w=abs(v(19)),thermal_bridges_w_k=v(21),sky_temperature_difference_k=v(6),
                initial_temperature_c=20,warmup_hours=744,surfaces=surfaces,hours=hours,ground=None))
            monthly=list(w['Output_m'].iter_rows(min_row=9,max_row=21,max_col=27,values_only=True))
            hourly=list(w['Output_t'].iter_rows(min_row=751,max_row=9510,min_col=30,max_col=33,values_only=True))
            expected[f'Z{i}']=dict(annual_heating_need_kwh=monthly[-1][25],annual_cooling_need_kwh=monthly[-1][26],
                monthly=[dict(month=j+1,heating_need_kwh=r[25],cooling_need_kwh=r[26]) for j,r in enumerate(monthly[:12])],
                hourly=[dict(power_w=r[0],operative_temperature_c=r[1],air_temperature_c=r[2],radiant_temperature_c=r[3]) for r in hourly])
            w.close()
    partitions=[]
    for a in contacts:
        if a['zone']>a['adjacent']: continue
        matches=[b for b in contacts if b['zone']==a['adjacent'] and b['adjacent']==a['zone']]
        if len(matches)!=1: raise ValueError('Nonreciprocal or ambiguous source partition')
        b=matches[0]
        for k in ['area','r','capacity','mass']:
            if a[k]!=b[k]: raise ValueError('Inconsistent two-sided partition '+k)
        if a['mass'] not in ['D','M','IE']: raise ValueError('Source mass orientation needs explicit reversal')
        if (a['hce'],a['hre'],b['hce'],b['hre'])!=(b['hci'],b['hri'],a['hci'],a['hri']): raise ValueError('Inconsistent partition film')
        partitions.append(dict(id=f'Z{a["zone"]}-Z{a["adjacent"]}',zone_a=f'Z{a["zone"]}',zone_b=f'Z{a["adjacent"]}',
            area_m2=a['area'],resistance_m2k_w=a['r'],capacity_j_m2k=a['capacity'],mass_class=a['mass'],
            hci_a_w_m2k=a['hci'],hri_a_w_m2k=a['hri'],hci_b_w_m2k=b['hci'],hri_b_w_m2k=b['hri'],source_basis=a['basis']))
    case=dict(name='EPB MuZo · 940 / 940 / 600FF · shared partitions',method='EPB-Center-3.00-coupled-research',
        scope='coupled_zones_shared_partitions',source_basis=dict(title='EPB multizone 3.00: source geometry, climate and controls',
        edition='2026-02-16',sha256=SOURCE_SHA,locator='Demo multizones/MZ2-DemoCalc*.xlsm; Input_z, Input_t and ClimDat_t only'),zones=zones,partitions=partitions)
    inp=BASE/'MuZo-input.json.gz'; exp=BASE/'MuZo-expected.json.gz'; save(inp,case); save(exp,expected)
    manifest=dict(id='EPB-2026-MuZo',name='Tři místnosti EPB · dvě vytápěné a jedna volná',source_url='https://epb.center/document/demo-en-iso-52016-1/',
        source_archive='multizone.zip',source_archive_sha256=SOURCE_SHA,source_members=members,
        input_file=inp.name,input_sha256=sha(inp.read_bytes()),expected_file=exp.name,expected_sha256=sha(exp.read_bytes()),
        extraction='Input_z D6:D21 and E:W29:83; Input_t A:U7:9510, ClimDat_t 21:9524. Expected separately: Output_m Z:AA9:21, Output_t AD:AG751:9510.',
        comparison_kind='different_boundary_algorithm',
        transformation='Reciprocal source PART pairs verified and replaced by one physical shared wall; capacity counted once. Same weather, gains, envelope and controls. No adjacent-temperature result series imported as inputs.',
        limitation='Original MZ2 uses annual operative-temperature iteration with a lenient 0.1 K monthly-RMS criterion; shared-node results are diagnostic comparisons, not exact source reproduction or normative validation.',
        license='CC BY-NC-ND 4.0; original unmodified, local noncommercial research; not plugin distribution')
    (BASE/'MuZo.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('Extracted 3 zones / 2 shared physical walls / 9504 input hours, separate MZ2 diagnostic outputs.')

if __name__=='__main__': extract()
