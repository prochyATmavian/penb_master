"""Read cached public EPB results; do not execute Excel formulas or macros."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile
import openpyxl

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'validation/penb/solar-2019'

def sha(data):return hashlib.sha256(data).hexdigest()

def extract():
    archive=DEST/'demo.zip';cases=[]
    with zipfile.ZipFile(archive) as z:
        for key,output_key in [('DeBilt','De_Bilt'),('DRYCOLD','DRYCOLD')]:
            im=next(n for n in z.namelist() if f'_Input_{key}' in n and n.endswith('.xlsx'))
            om=next(n for n in z.namelist() if f'_Output_2019-11-20_{output_key}' in n and n.endswith('.xlsx'))
            ib=z.read(im);ob=z.read(om)
            book=openpyxl.load_workbook(io.BytesIO(ib),data_only=True,read_only=True,keep_links=False)
            sheet=book.worksheets[0]
            latitude,longitude,altitude,tz=[sheet.cell(r,4).value for r in range(10,14)]
            first=next(r for r in range(28,35) if sheet.cell(r,6).value==1)
            rows=list(sheet.iter_rows(min_row=first,max_row=first+8759,max_col=18,values_only=True))
            assert len(rows)==8760 and all(r[5]==i+1 for i,r in enumerate(rows))
            source_input=dict(latitude_deg=latitude,longitude_deg=longitude,utc_offset_hours=tz,
                day_of_year=[i//24+1 for i in range(8760)],hour_ending=[i%24+1 for i in range(8760)],
                diffuse_horizontal_w_m2=[r[10] for r in rows],direct_normal_w_m2=[r[9] for r in rows],
                ground_reflectivity=[r[16] for r in rows],epsilon_coefficient=1.104)
            book.close()
            book=openpyxl.load_workbook(io.BytesIO(ob),data_only=True,read_only=True,keep_links=False)
            sheet=book['data']
            planes={str(sheet.cell(16,c).value):dict(azimuth_deg=(180-sheet.cell(17,c).value)%360,
                tilt_deg=sheet.cell(18,c).value) for c in range(21,37,2)}
            rows=list(sheet.iter_rows(min_row=765,max_row=9524,max_col=36,values_only=True))
            assert len(rows)==8760
            expected=dict(altitude_deg=[r[17] for r in rows],planes={})
            for c,name in zip(range(20,36,2),planes):
                expected['planes'][name]=dict(total_w_m2=[r[c] for r in rows],diffuse_w_m2=[r[c+1] for r in rows])
            source_input['planes']=planes;book.close()
            entry=dict(id=key,input_member=im,input_member_sha256=sha(ib),expected_member=om,expected_member_sha256=sha(ob),
                tolerance_w_m2=1e-7,tolerance_degrees=1e-8,altitude_m=altitude)
            for kind,value in [('input',source_input),('expected',expected)]:
                content=gzip.compress(json.dumps(value,separators=(',',':'),allow_nan=False).encode(),mtime=0)
                filename=f'{key}-{kind}.json.gz';(DEST/filename).write_bytes(content)
                entry[kind+'_file']=filename;entry[kind+'_sha256']=sha(content)
            cases.append(entry)
    source=json.loads((DEST/'source.json').read_text());source.update(cases=cases,
        extraction='Cached values only, two climates × 8760 h × eight plane totals and eight diffuse components; inputs and expected outputs are separate.',
        epsilon_discrepancy='Original EPB Method_input!D41 is 1.104; primary ISO research reports 1.014, so EPB reproduction is a distinct arithmetic setting.',
        status='extracted_pending_validation')
    (DEST/'source.json').write_text(json.dumps(source,ensure_ascii=False,indent=2)+'\n')

if __name__=='__main__':extract()
