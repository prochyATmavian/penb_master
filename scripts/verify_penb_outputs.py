"""Repeatable QA of synthetic annual outputs and their isolated runtime.

Creates review contact sheets but never declares visual review automatically;
the author must inspect them and record that separately. Numerical replay is
an implementation regression, not independent normative acceptance.
"""
import argparse,hashlib,json,subprocess,sys,tempfile,zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import fitz
from PIL import Image,ImageDraw


def digest(data):return hashlib.sha256(data).hexdigest()


def replay(folder,isolated,cache=None,engine_sha=None):
    cache_file=cache/(folder.name+'.json') if cache else None
    inputs=dict(engine_sha256=engine_sha,replay_sha256=digest((folder/'replay.zip').read_bytes()))
    if cache_file and cache_file.exists():
        saved=json.loads(cache_file.read_text())
        if saved.get('inputs')==inputs and saved.get('result',{}).get('status')=='reproduced':return saved['result']
    command=[sys.executable,str(isolated/'scripts/replay_penb_assessment.py'),str(folder/'replay.zip')]
    run=subprocess.run(command,cwd=isolated,capture_output=True,text=True,timeout=600)
    if run.returncode:raise RuntimeError(folder.name+': '+run.stderr[-3000:])
    result=json.loads(run.stdout);assert result['status']=='reproduced'
    if cache_file:
        cache_file.parent.mkdir(parents=True,exist_ok=True)
        cache_file.write_text(json.dumps(dict(inputs=inputs,result=result),indent=2)+'\n')
    return result


def verify(annual_root,output,previous=None,workers=1,replay_cache=None):
    if not 1<=workers<=4:raise ValueError('Use 1–4 isolated replay workers.')
    annual_root=annual_root.resolve();output=output.resolve();output.mkdir(parents=True,exist_ok=True)
    folders=sorted(p.parent for p in annual_root.glob('*/report.pdf'))
    if not folders:raise ValueError('Chybí roční výstupy.')
    rows=[];changed=[];replays=[]
    engine_sha=digest((annual_root/'runtime/engine.zip').read_bytes())
    replay_cache=replay_cache.resolve() if replay_cache else None
    with tempfile.TemporaryDirectory(prefix='rebuild-penb-isolated-') as directory:
        isolated=Path(directory)
        with zipfile.ZipFile(annual_root/'runtime/engine.zip') as z:
            if any(Path(n).is_absolute() or '..' in Path(n).parts for n in z.namelist()):raise ValueError('Nepřípustná cesta enginu.')
            z.extractall(isolated)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures={folder:pool.submit(replay,folder,isolated,replay_cache,engine_sha) for folder in folders}
            for folder in folders:
                result=json.loads((folder/'result.json').read_text())
                assert not result['can_issue'] and not result['full_czech_penb_validated']
                assert all(v=='' for v in result['signature_block'].values())
                reproduced=futures[folder].result()
                replays.append(dict(case=folder.name,**reproduced))
                print(json.dumps(dict(case=folder.name,replay='reproduced')),flush=True)
                same=0
                with fitz.open(folder/'report.pdf') as pdf:
                    for n,page in enumerate(pdf,1):
                        if len(page.get_text().strip().splitlines())<=2:
                            raise ValueError(f'Prázdná stránka s pouhým zápatím: {folder.name}/{n}')
                        for block in page.get_text('dict')['blocks']:
                            if block.get('type')!=0:continue
                            for line in block['lines']:
                                for span in line['spans']:
                                    x0,y0,x1,y1=span['bbox']
                                    if span['text'].strip() and (x0<0 or y0<0 or x1>page.rect.width+.1 or y1>page.rect.height+.1):
                                        raise ValueError(f'Text mimo stránku: {folder.name}/{n}: {span["text"]}')
                        pixels=page.get_pixmap(matrix=fitz.Matrix(.9,.9)).tobytes('png')
                        old=previous/folder.name/f'page-{n}.png' if previous else None
                        if old is not None and old.exists() and digest(old.read_bytes())==digest(pixels):same+=1
                        else:
                            p=output/f'pdf-{folder.name}-{n}.png';p.write_bytes(pixels)
                            changed.append(dict(case=folder.name,page=n,path=str(p)))
                    rows.append(dict(case=folder.name,pages=len(pdf),pixel_identical_to_previous=same))
    sheets=[]
    for offset in range(0,len(changed),6):
        selected=changed[offset:offset+6];canvas=Image.new('RGB',(1100,3*820),'#dddddd');draw=ImageDraw.Draw(canvas)
        for i,row in enumerate(selected):
            pic=Image.open(row['path']).convert('RGB');pic.thumbnail((530,780))
            x=(i%2)*550+10;y=(i//2)*820+28
            canvas.paste(pic,(x,y));draw.text((x,y-22),f"{row['case']} / {row['page']}",fill='black')
        name=output/f'pdf-review-{offset//6+1}.jpg';canvas.save(name,quality=92);sheets.append(str(name))
    qa=dict(cases=rows,changed_pages=changed,review_sheets=sheets,page_bounds_check='pass',
        visual_review_complete=False,unchanged_pages_are_previously_reviewed=bool(previous),
        policy='Contact-sheet creation is not visual review; isolated replay is not normative acceptance.')
    (output/'pdf-quality.json').write_text(json.dumps(qa,ensure_ascii=False,indent=2)+'\n')
    (output/'standalone-replay.json').write_text(json.dumps(replays,ensure_ascii=False,indent=2)+'\n')
    return dict(cases=len(rows),pages=sum(r['pages'] for r in rows),changed_pages=len(changed),review_sheets=sheets,standalone_replays=len(replays))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('annual_root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--previous',type=Path)
    p.add_argument('--workers',type=int,default=1);p.add_argument('--replay-cache',type=Path)
    a=p.parse_args();print(json.dumps(verify(a.annual_root,a.output,a.previous,a.workers,a.replay_cache),ensure_ascii=False))
