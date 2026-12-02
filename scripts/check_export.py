"""Read-only verification of the latest completed simulation package."""
import hashlib
import io
import json
import zipfile
import httpx

with httpx.Client(base_url='http://127.0.0.1:8765',timeout=45) as c:
    p=c.get('/api/projects').json()[0]
    j=next(j for j in c.get(f'/api/projects/{p["id"]}/jobs').json() if j['kind']=='simulation' and j['status']=='complete')
    r=c.get(f'/api/projects/{p["id"]}/package',params={'job_id':j['id']});r.raise_for_status()
    z=zipfile.ZipFile(io.BytesIO(r.content));snapshot=json.loads(z.read('project.json'))
    assert snapshot['revision']==j['result']['revision']
    assert 'building.ifc' in z.namelist() and 'simulation/baseline/eplusout.sql' in z.namelist()
    assert hashlib.sha256(z.read('weather.epw')).hexdigest()==j['result']['variants'][0]['weather_sha256']
    assert z.read('weather.epw')==z.read('simulation/weather.epw')
    print(f'ZIP OK: {len(z.namelist())} files, {len(r.content)} bytes, exact revision {snapshot["revision"]}.')
