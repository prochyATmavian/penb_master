"""Independently total the emitted CSVs and inspect every PDF page boundary.

Numerical limits here cover saved floating point sums only; they are never
normative acceptance margins. Rendered contacts still require visual review.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import zipfile

import fitz
from PIL import Image,ImageDraw


def audit(folder,output):
    output.mkdir(parents=True,exist_ok=True)
    result=json.loads((folder/'result.json').read_text())
    rows=[]
    def same(id_,a,b):
        rows.append(dict(id=id_,passed=math.isfinite(a) and math.isfinite(b) and abs(a-b)<=1e-6,
            calculated=a,recorded=b,difference=a-b,numerical_sum_limit_kwh=1e-6))
    with zipfile.ZipFile(folder/'replay.zip') as archive:
        manifest=json.loads(archive.read('manifest.json'))
        integrity=all(hashlib.sha256(archive.read(name)).hexdigest()==digest for name,digest in manifest['files'].items())
        for key,case in result['cases'].items():
            physical=case['thermal'];systems=case['systems']
            zone_hours=list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(key+'-zones.csv.gz')).decode())))
            powers=[float(row['power_w']) for row in zone_hours]
            same(key+'.heating_from_all_zone_hours',math.fsum(max(0,p) for p in powers)/1000,physical['annual_heating_need_kwh'])
            same(key+'.cooling_from_all_zone_hours',math.fsum(max(0,-p) for p in powers)/1000,physical['annual_cooling_need_kwh'])
            same(key+'.heating_months',math.fsum(m['heating_need_kwh'] for m in physical['monthly']),physical['annual_heating_need_kwh'])
            same(key+'.cooling_months',math.fsum(m['cooling_need_kwh'] for m in physical['monthly']),physical['annual_cooling_need_kwh'])
            hours=list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(key+'-systems.csv.gz')).decode())))
            assert len(hours)==8760 and physical['hours_calculated']==8760
            for field,annual in [('delivered_kwh','annual_delivered_kwh'),('nonrenewable_primary_kwh','annual_nonrenewable_primary_kwh')]:
                same(key+'.'+field+'_hours',math.fsum(float(h[field]) for h in hours),systems[annual])
                same(key+'.'+field+'_months',math.fsum(m[field] for m in systems['monthly']),systems[annual])
            for use,value in systems['end_uses'].items():
                same(key+'.end_use_'+use+'_hours',math.fsum(float(h[use+'_kwh']) for h in hours),value)
                same(key+'.end_use_'+use+'_months',math.fsum(m['end_uses'][use] for m in systems['monthly']),value)
            same(key+'.annual_carrier_total',math.fsum(systems['carriers'].values()),systems['annual_delivered_kwh'])
            for carrier,value in systems['carriers'].items():
                same(key+'.carrier_'+carrier+'_months',math.fsum(m['carriers'].get(carrier,0) for m in systems['monthly']),value)
                same(key+'.carrier_'+carrier+'_uses',math.fsum(systems['carrier_end_uses_kwh'][carrier].values()),value)
    pages=[];contacts=[];bounds=[]
    with fitz.open(folder/'report.pdf') as pdf:
        for index,page in enumerate(pdf):
            bad=[]
            for block in page.get_text('dict')['blocks']:
                for line in block.get('lines',[]):
                    for span in line.get('spans',[]):
                        box=fitz.Rect(span['bbox'])
                        if box.x0<8 or box.x1>page.rect.width-8 or box.y0<8 or box.y1>page.rect.height-8:
                            bad.append(dict(text=span['text'],bbox=span['bbox']))
            bounds.extend(dict(page=index+1,**b) for b in bad)
            pix=page.get_pixmap(matrix=fitz.Matrix(1,1),alpha=False)
            image=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
            image.save(output/('page-%02d.png'%(index+1)))
            pages.append(dict(page=index+1,characters=len(page.get_text()),bbox_violations=len(bad)))
            contacts.append(image)
        for start in range(0,len(contacts),16):
            sheet=Image.new('RGB',(1640,2400),'#dfe4e0');draw=ImageDraw.Draw(sheet)
            for n,image in enumerate(contacts[start:start+16]):
                image=image.copy();image.thumbnail((390,565))
                x=(n%4)*410+10;y=(n//4)*600+25
                sheet.paste(image,(x,y));draw.text((x,y-18),'Page '+str(start+n+1),fill='black')
            sheet.save(output/('contact-%02d.png'%(start//16+1)))
    sections=result.get('protocol',{}).get('sections',[])
    report=dict(passed=integrity and all(row['passed'] for row in rows) and not bounds,
        archive_sha256_verified=integrity,numerical_checks=len(rows),numerical_failures=[r for r in rows if not r['passed']],
        checks=rows,pages=pages,page_count=len(pages),bbox_violations=bounds,
        complete_protocol_data=all(s['data_available'] for s in sections),
        incomplete_protocol_sections=[s for s in sections if not s['data_available']],
        visual_review_complete=False,can_issue=False,numerical_checks_are_normative_acceptance=False)
    (output/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('checks','pages','incomplete_protocol_sections')}))
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=Path);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();r=audit(a.folder,a.output)
    raise SystemExit(0 if r['passed'] else 1)
