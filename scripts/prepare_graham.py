"""Prepare genuine indoor geometry + outdoor photographs of the same building."""
import sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pycolmap
from PIL import Image, ImageDraw, ImageOps
from scripts.fetch_colmap_benchmark import Archive

ROOT = Path('data/benchmarks/graham-hall')
SOURCE = ROOT/'graham-hall'
OUT = ROOT/'fixture'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    r = pycolmap.Reconstruction(str(SOURCE/'sparse'))
    outside = sorted((i for i in r.images.values() if i.name.startswith('exterior/')), key=lambda i: i.name)
    inside = sorted((i for i in r.images.values() if i.name.startswith('interior/')), key=lambda i: i.name)
    chosen = [outside[int(i)] for i in np.linspace(0,len(outside)-1,48)]
    check_inside = [inside[int(i)] for i in np.linspace(0,len(inside)-1,6)]
    selected = chosen+check_inside
    index = {e['name']:e for e in json.loads((ROOT/'archive-index.json').read_text())}
    def download(image):
        return Archive().extract(index['graham-hall/images/'+image.name], ROOT)
    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(download, selected))
    # Keep only points observed by at least three indoor cameras and no outdoor
    # cameras. The published exterior geometry never becomes an input model.
    indoor_ids = {i.image_id for i in inside}
    indoor_points = []
    for p in r.points3D.values():
        ids = {e.image_id for e in p.track.elements}
        if len(ids) >= 3 and ids <= indoor_ids:
            indoor_points.append(p)
    # Published SfM has an arbitrary scale. Rotation puts average camera-up on Z;
    # there is deliberately no invented metre conversion.
    up = np.mean([-i.cam_from_world().rotation.matrix()[1,:] for i in inside], axis=0)
    up /= np.linalg.norm(up)
    x = np.array([1.,0.,0.]);x -= up*np.dot(x,up);x /= np.linalg.norm(x)
    rotation = np.stack([x,np.cross(up,x),up])
    with (OUT/'interior.ply').open('w') as f:
        f.write('ply\nformat ascii 1.0\ncomment Genuine Graham Hall indoor observations, COLMAP dataset. Units arbitrary.\n')
        f.write(f'element vertex {len(indoor_points)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n')
        for p in indoor_points:
            xyz = rotation@p.xyz
            f.write(' '.join(map(str,[*xyz,*p.color]))+'\n')
    cameras = []
    for i in chosen:
        c = r.cameras[i.camera_id]
        pose = i.cam_from_world()
        cameras.append(dict(name=i.name.split('/')[-1], source_name=i.name,
                            model=c.model.name,width=c.width,height=c.height,params=c.params.tolist(),
                            rotation=(pose.rotation.matrix()@rotation.T).tolist(),translation=pose.translation.tolist()))
    manifest = dict(id='graham-hall',title='Graham Hall · skutečný interiér a venkovní fotografie',
                    source='https://colmap.github.io/datasets.html',research='https://cvg.ethz.ch/research/indoor_outdoor_3D_reconstruction_alignment',
                    archive='https://github.com/colmap/colmap/releases/tag/3.11.1',units='arbitrary',
                    indoor_points=len(indoor_points),outdoor_photos=len(chosen),indoor_check_photos=len(check_inside),
                    indoor_method='Published SfM points seen by at least 3 interior cameras and no exterior cameras; display rotation only.',
                    alignment='Publisher camera poses in the same frame as the indoor model; calibrated benchmark, not estimated indoor/outdoor alignment.',
                    original_to_view_rotation=rotation.tolist(),cameras=cameras,
                    inputs=[dict(path=str(path),source_name=i.name,role='exterior' if i in chosen else 'interior-check') for i,path in zip(selected,paths)])
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2))
    thumbs=[]
    for i,path in zip(selected,paths):
        with Image.open(path) as im:
            thumb=ImageOps.contain(ImageOps.exif_transpose(im).convert('RGB'),(250,165))
        tile=Image.new('RGB',(260,190),'white');tile.paste(thumb,((260-thumb.width)//2,0));ImageDraw.Draw(tile).text((5,170),i.name,fill='black');thumbs.append(tile)
    sheet=Image.new('RGB',(260*6,190*((len(thumbs)+5)//6)), '#dddddd')
    for n,tile in enumerate(thumbs): sheet.paste(tile,((n%6)*260,(n//6)*190))
    sheet.save(OUT/'contact-sheet.jpg')
    print(json.dumps({k:v for k,v in manifest.items() if k not in ('cameras','inputs')},indent=2))


if __name__=='__main__':main()
