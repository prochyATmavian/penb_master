"""Prepare PDF layout review independently while isolated replay runs.

Final QA must match these rendered pages/contact sheets byte for byte before
using the author's visual review; this script never marks a review complete.
"""
import argparse,hashlib,json
from pathlib import Path
import fitz
from PIL import Image,ImageDraw


def prepare(root,out,previous,reviewed_baseline=None):
    out.mkdir(parents=True,exist_ok=True);changed=[];unchanged=0
    accepted=set(json.loads(reviewed_baseline.read_text())['reviewed_images']) if reviewed_baseline else set()
    for folder in sorted(p.parent for p in root.glob('*/report.pdf')):
        with fitz.open(folder/'report.pdf') as pdf:
            for n,page in enumerate(pdf,1):
                data=page.get_pixmap(matrix=fitz.Matrix(.9,.9)).tobytes('png')
                old=previous/folder.name/f'page-{n}.png'
                if hashlib.sha256(data).hexdigest() in accepted or (old.exists() and old.read_bytes()==data):unchanged+=1;continue
                p=out/f'pdf-{folder.name}-{n}.png';p.write_bytes(data)
                changed.append(dict(case=folder.name,page=n,path=str(p),sha256=hashlib.sha256(data).hexdigest()))
    sheets=[]
    for offset in range(0,len(changed),6):
        canvas=Image.new('RGB',(1100,3*820),'#dddddd');draw=ImageDraw.Draw(canvas)
        for i,row in enumerate(changed[offset:offset+6]):
            pic=Image.open(row['path']).convert('RGB');pic.thumbnail((530,780))
            x=(i%2)*550+10;y=(i//2)*820+28
            canvas.paste(pic,(x,y));draw.text((x,y-22),f"{row['case']} / {row['page']}",fill='black')
        p=out/f'pdf-review-{offset//6+1}.jpg';canvas.save(p,quality=92);sheets.append(str(p))
    data=dict(changed_pages=changed,previously_reviewed_unchanged_pages=unchanged,review_sheets=sheets,visual_review_complete=False)
    (out/'preview-quality.json').write_text(json.dumps(data,indent=2))
    return dict(changed_pages=len(changed),unchanged_pages=unchanged,sheets=len(sheets))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('annual_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--previous',type=Path,required=True);p.add_argument('--reviewed-baseline',type=Path);a=p.parse_args()
    print(json.dumps(prepare(a.annual_root.resolve(),a.output.resolve(),a.previous.resolve(),a.reviewed_baseline)))
