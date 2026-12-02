"""Independent checks of the actual source-derived thermal simulation/export."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import hashlib
import json
import zipfile
from collections import Counter
import numpy as np
import httpx
import ifcopenshell
import ifcopenshell.validate
from backend import store

PID='9fa36967-7b2d-4117-98fa-a312f713ad73'


def closed_volume(surfaces):
    edges=Counter();volume=0.
    for s in surfaces:
        v=[tuple(round(float(p[k]),6) for k in ('vertex_x_coordinate','vertex_y_coordinate','vertex_z_coordinate')) for p in s['vertices']]
        for a,b in zip(v,v[1:]+v[:1]):edges[tuple(sorted((a,b)))]+=1
        for i in range(1,len(v)-1):volume+=float(np.dot(v[0],np.cross(v[i],v[i+1])))/6
    assert all(n==2 for n in edges.values()),'Open or nonmanifold thermal zone'
    assert volume>0,'Inverted thermal zone'
    return volume


with httpx.Client(base_url='http://127.0.0.1:8765',timeout=180) as client:
    doc=client.get(f'/api/projects/{PID}').raise_for_status().json()
    validation=client.get(f'/api/projects/{PID}/validation').raise_for_status().json()
    assert validation['valid'] and len(doc['rooms'])==10 and doc['approved_revision'] is None
    jobs=client.get(f'/api/projects/{PID}/jobs').raise_for_status().json()
    job=next(j for j in jobs if j['kind']=='simulation' and j['status']=='complete' and j['revision']==doc['revision'])
    assert job['result']['test_mode'] and job['test_mode']
    run=store.DATA/'runs'/job['id']
    baseline=json.loads((run/'baseline/input.epJSON').read_text())
    zones=baseline['Zone'];surfaces=baseline['BuildingSurface:Detailed']
    computed_volume=0.
    for zid,zone in zones.items():
        volume=closed_volume([s for s in surfaces.values() if s['zone_name']==zid])
        assert abs(volume-zone['volume'])<.02
        computed_volume+=volume
    for name,s in surfaces.items():
        if s['outside_boundary_condition']=='Surface':
            peer=surfaces[s['outside_boundary_condition_object']]
            assert peer['outside_boundary_condition_object']==name
            assert {tuple(v.values()) for v in s['vertices']}=={tuple(v.values()) for v in peer['vertices']}
    for v in job['result']['variants']:
        ep=json.loads((run/v['id']/'input.epJSON').read_text())
        assert ep['BuildingSurface:Detailed']==surfaces
        assert ep['FenestrationSurface:Detailed']==baseline['FenestrationSurface:Detailed']
        assert len(v['monthly'])==12
        assert v['weather_sha256']==job['result']['variants'][0]['weather_sha256']
        assert '** Severe **' not in v['diagnostics'] and '**  Fatal  **' not in v['diagnostics']
    path=store.ROOT/f'artifacts/graham-thermal-r{doc["revision"]}.ifc'
    path.write_bytes(client.get(f'/api/projects/{PID}/ifc').raise_for_status().content)
    f=ifcopenshell.open(path);logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(f,logger)
    assert not logger.statements,logger.statements
    assert len(f.by_type('IfcSpace'))==10 and len(f.by_type('IfcBuildingStorey'))==2
    (store.ROOT/f'artifacts/graham-thermal-r{doc["revision"]}.epJSON').write_text(json.dumps(baseline,indent=2))
    # Trigger normal API packaging, but avoid keeping another 500 MB copy in RAM.
    with client.stream('GET',f'/api/projects/{PID}/package',params={'job_id':job['id']}) as response:
        response.raise_for_status()
        for _ in response.iter_bytes(1024*1024):pass
    archive=store.DATA/'exports'/f'{PID}-r{doc["revision"]}-{job["id"]}.zip'
    verified=0
    with zipfile.ZipFile(archive) as z:
        snapshot=json.loads(z.read('project.json'))
        assert snapshot['revision']==doc['revision'] and snapshot['approved_revision'] is None
        assert json.loads(z.read('simulation/results.json'))['test_mode']
        for e in doc['evidence']:
            assert hashlib.sha256(z.read(f'evidence/{e["id"]}/{e["filename"]}')).hexdigest()==e['sha256']
            verified+=1
        assert hashlib.sha256(z.read('weather.epw')).hexdigest()==job['result']['variants'][0]['weather_sha256']
        assert 'simulation/baseline/eplusout.sql' in z.namelist()
    report=dict(project_id=PID,revision=doc['revision'],job_id=job['id'],approved_revision=None,test_mode=True,
                dimensions_m=doc['reconstruction']['energy_model']['fit']['dimensions_m'],zones=len(zones),storeys=2,
                zone_boundary_edges=0,zone_volume_m3=computed_volume,ifc_validation_errors=0,verified_assets=verified,
                archive_bytes=archive.stat().st_size,archive_path=str(archive),weather=job['result']['weather'],
                variants=[{k:v[k] for k in ('id','name','heating_kwh','cooling_kwh','saving_percent')} for v in job['result']['variants']])
    target=store.ROOT/'artifacts/graham-thermal-pipeline-report.json';target.write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps(report,ensure_ascii=False,indent=2))
