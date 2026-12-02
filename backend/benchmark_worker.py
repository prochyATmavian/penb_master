"""Fresh exterior triangulation from image pixels and published camera calibration.

The publisher's exterior 3D points and image feature tracks are NEVER read here.
"""
import hashlib
import json
import sys
from pathlib import Path
import numpy as np
import pycolmap
from PIL import Image
from . import store


def ply(path, points):
    with path.open('w') as f:
        f.write(f'ply\nformat ascii 1.0\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n')
        for xyz,color in points:
            f.write(' '.join(map(str,[*xyz,*color]))+'\n')


def main(snapshot, output):
    doc=json.loads(snapshot.read_text());meta=doc['reconstruction']
    assets={a['id']:a for a in doc['evidence']}
    def source(eid):
        a=assets[eid];path=store.DATA/'evidence'/doc['id']/eid/a['filename']
        if hashlib.sha256(path.read_bytes()).hexdigest()!=a['sha256']:
            raise ValueError('Input checksum mismatch')
        return path
    manifest=json.loads(source(meta['calibration_asset_id']).read_text())
    poses={c['name']:c for c in manifest['cameras']}
    images=output/'images';images.mkdir(exist_ok=True)
    for eid in meta['photo_ids']:
        path=source(eid)
        if (images/path.name).exists():
            continue
        with Image.open(path) as im:
            # Keep raw pixel orientation, as used by the published calibration.
            im.thumbnail((1800,1800));im.convert('RGB').save(images/path.name,'JPEG',quality=95)
    dbpath=str(output/'features.db')
    extraction=pycolmap.FeatureExtractionOptions();extraction.max_image_size=1800;extraction.num_threads=4;extraction.sift.max_num_features=3500
    pycolmap.extract_features(dbpath,str(images),camera_mode=pycolmap.CameraMode.PER_IMAGE,extraction_options=extraction,device=pycolmap.Device.cpu)
    db=pycolmap.Database.open(dbpath)
    priors=output/'camera-priors';priors.mkdir(exist_ok=True)
    camera_lines=[];image_lines=[]
    for image in db.read_all_images():
        p=poses[image.name]
        c=pycolmap.Camera(camera_id=image.camera_id,model=p['model'],width=p['width'],height=p['height'],params=p['params'])
        with Image.open(images/image.name) as im: c.rescale(im.width,im.height)
        c.has_prior_focal_length=True;db.update_camera(c)
        camera_lines.append(f'{c.camera_id} {c.model.name} {c.width} {c.height} '+' '.join(map(str,c.params)))
        q=pycolmap.Rotation3d(np.array(p['rotation'])).quat
        q=q/np.linalg.norm(q)
        image_lines.append(' '.join(map(str,[image.image_id,q[3],*q[:3],*p['translation'],c.camera_id,image.name]))+'\n')
    db.close()
    (priors/'cameras.txt').write_text('\n'.join(camera_lines)+'\n')
    (priors/'images.txt').write_text('\n'.join(image_lines)+'\n')
    (priors/'points3D.txt').write_text('')
    matching=pycolmap.FeatureMatchingOptions();matching.num_threads=4
    pycolmap.match_exhaustive(dbpath,matching_options=matching,device=pycolmap.Device.cpu)
    reconstruction=pycolmap.Reconstruction(str(priors))
    options=pycolmap.IncrementalPipelineOptions();options.num_threads=4;options.ba_refine_focal_length=False;options.ba_refine_extra_params=False;options.ba_refine_sensor_from_rig=False;options.fix_existing_frames=True
    options.triangulation.ignore_two_view_tracks=False
    (output/'sparse').mkdir(exist_ok=True)
    result=pycolmap.triangulate_points(reconstruction,dbpath,str(images),str(output/'sparse'),options=options,refine_intrinsics=False)
    if result.num_points3D()<100:
        raise ValueError('Too few newly triangulated points')
    outside=[(p.xyz.tolist(),p.color.tolist()) for p in result.points3D.values()]
    ply(output/'exterior-reconstructed.ply',outside)
    inside=source(meta['interior_asset_id']).read_text().split('end_header\n',1)[1]
    indoor=[(list(map(float,line.split()[:3])),list(map(int,line.split()[3:6]))) for line in inside.splitlines() if line.strip()]
    ply(output/'combined.ply',indoor+outside)
    stats=dict(engine='COLMAP '+pycolmap.__version__,outdoor_photos=len(poses),exterior_points=len(outside),interior_points=len(indoor),
               mean_reprojection_error_px=result.compute_mean_reprojection_error(),photos_with_points=sum(i.num_points3D>0 for i in result.images.values()),units='arbitrary',
               method='Fresh SIFT matching and triangulation from exterior pixels; published fixed camera calibration; published interior points only.',
               energy_ready=False)
    (output/'result.json').write_text(json.dumps(stats,indent=2));print(json.dumps(stats),flush=True)


if __name__=='__main__':main(Path(sys.argv[1]),Path(sys.argv[2]))
