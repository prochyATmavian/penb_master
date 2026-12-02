"""Download explicitly selected municipal galleries, preserving source URL mappings."""
import asyncio,html,json,re
from pathlib import Path
from urllib.parse import urljoin,parse_qs,urlparse
import httpx
from PIL import Image,ImageOps,ImageDraw

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/vranov-hasicka-other-facades/photos'
OLD=ROOT/'artifacts/research/vranov-hasicka/photos'
PAGES=[
 'https://www.vranov.cz/volny-cas/fotogalerie/2019/ostatky-2019-450cs.html',
 'https://www.vranov.cz/volny-cas/fotogalerie/2020-1/ostatky-2020-396cs.html',
 'https://www.vranov.cz/volny-cas/fotogalerie/2022-1/kaceni-maje-2022-572cs.html',
 'https://www.vranov.cz/volny-cas/fotogalerie/2020-1/vranov-pod-snehem-414cs.html',
 'https://www.vranov.cz/volny-cas/fotogalerie/fotky-obce/obec-29cs.html',
 'https://www.vranov.cz/volny-cas/fotogalerie/2006/zehnani-praporu-39cs.html',
]

async def main():
    sem=asyncio.Semaphore(5)
    async with httpx.AsyncClient(timeout=40,follow_redirects=True) as client:
        async def get(u):
            async with sem:
                r=await client.get(u);r.raise_for_status();return r.content
        manifest=[]
        for u in PAGES:
            name=u.rsplit('/',1)[-1];data=await get(u);(OUT/name).write_bytes(data)
            text=data.decode('utf-8')
            urls=list(dict.fromkeys(urljoin(u,html.unescape(a)) for a in re.findall(r'<a[^>]*href="([^"]*evt_image.php[^\"]*)"[^>]*class="[^\"]*pswp-image',text)))
            manifest.append(dict(page=u,images=urls))
        async def photo(u):
            n=parse_qs(urlparse(u).query)['img'][0];p=OUT/('img-'+n+'.jpg');old=OLD/p.name
            if not p.exists():p.write_bytes(old.read_bytes() if old.exists() else await get(u))
            return p
        files=await asyncio.gather(*(photo(u) for g in manifest for u in g['images']))
        pano='https://www.vranov.cz/data/pano2/pano01/pano01data/spheric_16/preview.jpg'
        (OUT/'panorama-preview.jpg').write_bytes(await get(pano))
        manifest.append(dict(page='https://www.vranov.cz/obec/panorama-360/',images=[pano]))
        (OUT/'gallery-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
        for g in manifest[:-1]:
            paths=[OUT/('img-'+parse_qs(urlparse(u).query)['img'][0]+'.jpg') for u in g['images']]
            for batch in range(0,len(paths),20):
                canvas=Image.new('RGB',(1200,5*210),'#eeeeee');d=ImageDraw.Draw(canvas)
                for j,p in enumerate(paths[batch:batch+20]):
                    im=Image.open(p);im.thumbnail((290,185))
                    x=(j%4)*300;y=(j//4)*210;canvas.paste(im,(x+(290-im.width)//2,y));d.text((x+5,y+187),p.name,fill='black')
                canvas.save(OUT/(g['page'].rsplit('/',1)[-1].replace('.html',f'-contact-{batch//20}.jpg')))
        print(json.dumps([dict(page=g['page'],photos=len(g['images'])) for g in manifest],ensure_ascii=False))

if __name__=='__main__':asyncio.run(main())
