"""Verify the real local benchmark, originals, output and fixed camera frame."""
import sys
sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parents[1]))
import hashlib
import json
from pathlib import Path
import httpx
import numpy as np
import pycolmap
from backend import store

with httpx.Client(base_url='http://127.0.0.1:8765',timeout=30) as client:
    projects=client.get('/api/projects').raise_for_status().json()
    doc=next(d for d in projects if (d.get('reconstruction') or {}).get('method')=='graham-hall-benchmark')
    jobs=client.get(f'/api/projects/{doc["id"]}/jobs').raise_for_status().json()
    job=next(j for j in jobs if j['kind']=='benchmark' and j['status']=='complete')
    assert doc['reconstruction']['status']=='reconstructed'
    verified=0
    for asset in doc['evidence']:
        response=client.get(f'/api/projects/{doc["id"]}/assets/{asset["id"]}').raise_for_status()
        assert hashlib.sha256(response.content).hexdigest()==asset['sha256']
        verified+=1
    assert len([e for e in doc['evidence'] if e.get('benchmark_role')=='exterior'])==48
    assert not client.get(f'/api/projects/{doc["id"]}/validation').json()['valid']
    assert not doc['rooms'] and doc['approved_revision'] is None
    directory=store.DATA/'benchmark-runs'/job['id']
    priors=pycolmap.Reconstruction(str(directory/'camera-priors'))
    result=pycolmap.Reconstruction(str(directory/'sparse'))
    def normalized_quaternion(image):
        q=image.cam_from_world().rotation.quat
        return q/np.linalg.norm(q)
    rotation_delta=max(min(np.linalg.norm(normalized_quaternion(result.images[i])-normalized_quaternion(im)),np.linalg.norm(normalized_quaternion(result.images[i])+normalized_quaternion(im))) for i,im in priors.images.items())
    translation_delta=max(np.linalg.norm(result.images[i].cam_from_world().translation-im.cam_from_world().translation) for i,im in priors.images.items())
    assert rotation_delta<1e-10 and translation_delta<1e-10
    assert priors.num_points3D()==0 and result.num_points3D()==job['result']['exterior_points']
    report=dict(project_id=doc['id'],project_revision=doc['revision'],job_id=job['id'],sha256_verified_assets=verified,
                input_prior_3d_points=priors.num_points3D(),fixed_pose_normalized_quaternion_delta=float(rotation_delta),fixed_pose_translation_delta=float(translation_delta),**job['result'])
    target=store.ROOT/'artifacts/graham-benchmark-report.json';target.write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))
