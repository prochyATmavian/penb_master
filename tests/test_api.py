import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import store
from backend.app import app


@pytest.fixture(scope='module')
def client(tmp_path_factory):
    original=store.DATA;store.DATA=tmp_path_factory.mktemp('api')
    with TestClient(app,base_url='http://127.0.0.1:8765') as client:
        yield client
    store.DATA=original


def test_revision_conflict_and_review_invalidation(client):
    doc=client.post('/api/projects',json={'demo':True,'name':'Isolated API check'}).json();pid=doc['id']
    approved=client.post(f'/api/projects/{pid}/approve',json={'revision':1,'accept_assumptions':True})
    assert approved.status_code==200
    doc['settings']['setpoint']=20
    response=client.put(f'/api/projects/{pid}',json=doc)
    assert response.status_code==200
    changed=response.json();assert changed['revision']==2 and changed['approved_revision'] is None
    assert client.put(f'/api/projects/{pid}',json=doc).status_code==409
    assert client.post(f'/api/projects/{pid}/simulate',json={'revision':1,'accept_assumptions':True}).status_code==409
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':2,'accept_assumptions':False}).status_code==422
    restored=client.post(f'/api/projects/{pid}/restore',json={'revision':1,'expected_revision':2}).json()
    assert restored['revision']==3 and restored['settings']['setpoint']==21


def test_roomplan_original_is_byte_identical_and_old_revision_remains(client):
    doc=client.post('/api/projects',json={'demo':True,'name':'RoomPlan import check'}).json();pid=doc['id']
    raw=(Path(__file__).parents[1]/'samples/demo-roomplan.json').read_bytes()
    response=client.post(f'/api/projects/{pid}/roomplan',files={'file':('scan.json',raw,'application/json')})
    assert response.status_code==200,response.text
    imported=response.json();eid=imported['evidence'][0]['id']
    assert client.get(f'/api/projects/{pid}/assets/{eid}').content==raw
    assert len(client.get(f'/api/projects/{pid}/history').json())==2
    assert client.get(f'/api/projects/{pid}/validation').json()['valid']
    ifc=client.get(f'/api/projects/{pid}/ifc')
    assert ifc.status_code==200 and b'ISO-10303-21' in ifc.content
    bundle=client.get(f'/api/projects/{pid}/package')
    assert bundle.status_code==200 and bundle.content[:2]==b'PK'


def test_loopback_rebinding_and_cross_origin_are_rejected(client):
    assert client.get('/api/projects',headers={'Host':'evil.example'}).status_code==400
    assert client.post('/api/projects',json={'demo':True,'name':'blocked'},headers={'Origin':'https://evil.example'}).status_code==403


def test_bad_geometry_is_saved_as_draft_but_cannot_be_approved(client):
    doc=client.post('/api/projects',json={'demo':True,'name':'Invalid draft'}).json();pid=doc['id']
    doc['rooms'][0]['openings'][0]['width']=20
    assert client.put(f'/api/projects/{pid}',json=doc).status_code==200
    assert not client.get(f'/api/projects/{pid}/validation').json()['valid']
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':2,'accept_assumptions':True}).status_code==422


def test_empty_project_requires_own_geometry(client):
    doc=client.post('/api/projects',json={'name':'My building, no demo'}).json();pid=doc['id']
    assert doc['rooms']==[] and doc['evidence']==[]
    assert not client.get(f'/api/projects/{pid}/validation').json()['valid']
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':1,'accept_assumptions':True}).status_code==422


def test_completed_job_package_preserves_exact_solver_input_after_generator_changes(client,monkeypatch):
    import io,zipfile
    from backend import energy
    doc=client.post('/api/projects',json={'demo':True,'name':'Immutable run export'}).json();pid=doc['id']
    job=store.new_job(pid,'simulation',doc['revision']);job['status']='complete';store.put_job(job)
    run=store.DATA/'runs'/job['id'];(run/'baseline').mkdir(parents=True)
    (run/'project.json').write_text(json.dumps(doc))
    original=b'{\n  "stored_solver_input": "exact bytes from the historical run"\n}\n'
    (run/'baseline/input.epJSON').write_bytes(original);(run/'weather.epw').write_bytes(b'original run weather')
    doc['settings']['setpoint']=20;assert client.put(f'/api/projects/{pid}',json=doc).status_code==200
    def changed_generator(*args,**kwargs):raise AssertionError('Historical package must not regenerate EnergyPlus input')
    monkeypatch.setattr(energy,'epjson',changed_generator)
    response=client.get(f'/api/projects/{pid}/package',params={'job_id':job['id']});assert response.status_code==200,response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read('building.epJSON')==archive.read('simulation/baseline/input.epJSON')==original
        assert archive.read('weather.epw')==b'original run weather'
        assert json.loads(archive.read('project.json'))['revision']==1


def test_room_registration_preview_is_read_only_apply_preserves_sources_and_guards_revision(client):
    doc=client.post('/api/projects',json={'name':'Registration source preservation'}).json();pid=doc['id']
    raw=(Path(__file__).parents[1]/'samples/demo-roomplan.json').read_bytes()
    doc=client.post(f'/api/projects/{pid}/roomplan',files={'file':('scan.json',raw,'application/json')}).json()
    before=client.get(f'/api/projects/{pid}/history').json()
    body=dict(revision=doc['revision'],moving_room_ids=[doc['rooms'][0]['id']],reference_room_ids=[doc['rooms'][1]['id']],
              source_points=[[0,0,0],[4,0,0],[0,3,1]],target_points=[[.2,0,0],[4.2,0,0],[.2,3,1]])
    assert client.get(f'/api/projects/{pid}/room-alignment').json()['revision']==doc['revision']
    r=client.post(f'/api/projects/{pid}/room-alignment/preview',json=body)
    assert r.status_code==200,r.text
    assert r.json()['fit']['translation']==pytest.approx([.2,0,0])
    assert client.get(f'/api/projects/{pid}').json()==doc
    assert client.get(f'/api/projects/{pid}/history').json()==before
    r=client.post(f'/api/projects/{pid}/room-alignment/apply',json=body)
    assert r.status_code==200,r.text
    changed=r.json();assert changed['revision']==doc['revision']+1 and changed['approved_revision'] is None
    assert changed['rooms'][1]==doc['rooms'][1] and changed['evidence']==doc['evidence']
    assert client.get(f'/api/projects/{pid}/assets/{doc["evidence"][0]["id"]}').content==raw
    assert len(client.get(f'/api/projects/{pid}/history').json())==len(before)+1
    assert client.post(f'/api/projects/{pid}/room-alignment/apply',json=body).status_code==409
    assert client.post(f'/api/projects/{pid}/room-alignment/preview',json=body).status_code==409


def test_relative_sfm_scale_cannot_be_approved_as_metres(client):
    doc=client.post('/api/projects',json={'demo':True,'name':'Relative-scale reconstruction'}).json();pid=doc['id']
    doc['reconstruction']={'units':'arbitrary','method':'graham-hall-benchmark'}
    changed=client.put(f'/api/projects/{pid}',json=doc).json()
    report=client.get(f'/api/projects/{pid}/validation').json()
    assert not report['valid'] and any('měřítko' in e['message'] for e in report['errors'])
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':changed['revision'],'accept_assumptions':True}).status_code==422


def test_assumed_metric_benchmark_stays_unapproved_and_test_run_requires_acknowledgment(client):
    doc=client.post('/api/projects',json={'demo':True,'name':'Assumed metric benchmark'}).json();pid=doc['id']
    doc['reconstruction']={'units':'assumed_m','energy_model':{'test_only':True}}
    changed=client.put(f'/api/projects/{pid}',json=doc).json()
    assert client.get(f'/api/projects/{pid}/validation').json()['valid']
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':changed['revision'],'accept_assumptions':True}).status_code==422
    assert client.post(f'/api/projects/{pid}/simulate-test',json={'revision':changed['revision'],'acknowledge_test_assumptions':False}).status_code==422
    assert client.get(f'/api/projects/{pid}').json()['approved_revision'] is None


def test_document_and_photo_previews_preserve_originals_and_roles(client):
    import io
    from PIL import Image
    from pypdf import PdfWriter
    doc=client.post('/api/projects',json={'name':'Evidence check'}).json();pid=doc['id']
    photo=io.BytesIO();Image.new('RGB',(300,200),'#8a9f70').save(photo,'JPEG');photo=photo.getvalue()
    pdf=io.BytesIO();writer=PdfWriter();writer.add_blank_page(width=300,height=200);writer.add_blank_page(width=300,height=200);writer.write(pdf);pdf=pdf.getvalue()
    r=client.post(f'/api/projects/{pid}/assets',data={'role':'document'},files=[('files',('plan.pdf',pdf,'application/pdf')),('files',('plan.jpg',photo,'image/jpeg'))])
    assert r.status_code==200,r.text
    evidence=r.json()['evidence'];assert all(e['kind']=='document' for e in evidence)
    assert evidence[0]['pages']==2
    assert client.get(f'/api/projects/{pid}/assets/{evidence[0]["id"]}').content==pdf
    assert client.get(f'/api/projects/{pid}/assets/{evidence[1]["id"]}').content==photo
    for e in evidence:
        r=client.get(f'/api/projects/{pid}/assets/{e["id"]}/preview');assert r.status_code==200 and r.content[:2]==b'\xff\xd8'
    assert client.get(f'/api/projects/{pid}/assets/{evidence[0]["id"]}/preview?page=3').status_code==422
    bad=client.post(f'/api/projects/{pid}/assets',files={'files':('not-a-photo.jpg',b'not-an-image','image/jpeg')})
    assert bad.status_code==422
    assert len(client.get(f'/api/projects/{pid}').json()['evidence'])==2


@pytest.mark.parametrize('filename,role',[('facade.HEIC','photo'),('floorplan.heif','document')])
def test_heif_upload_preview_processing_and_export_preserve_original(client,filename,role):
    import io
    import hashlib
    import zipfile
    from PIL import Image,ImageDraw
    from backend import evidence
    doc=client.post('/api/projects',json={'demo':True,'name':'HEIF regression fixture'}).json();pid=doc['id']
    image=Image.new('RGB',(1920,1080),'#b02130');ImageDraw.Draw(image).rectangle((960,0,1920,1080),fill='#245baf')
    exif=Image.Exif();exif[271]='REBUILD regression camera';exif[37386]=4.2
    buffer=io.BytesIO();image.save(buffer,'HEIF',quality=90,exif=exif);raw=buffer.getvalue()
    assert raw[4:12]==b'ftypheic'  # Actual HEVC container, not a renamed JPEG.
    response=client.post(f'/api/projects/{pid}/assets',data={'role':role},files={'files':(filename,raw,'application/octet-stream')})
    assert response.status_code==200,response.text
    uploaded=response.json();record=uploaded['evidence'][0];eid=record['id']
    assert record['filename']==filename and record['kind']==role and record['preview'] is True
    assert record['sha256']==hashlib.sha256(raw).hexdigest()
    assert client.get(f'/api/projects/{pid}/assets/{eid}').content==raw
    preview=client.get(f'/api/projects/{pid}/assets/{eid}/preview')
    assert preview.status_code==200 and preview.headers['content-type']=='image/jpeg'
    with Image.open(io.BytesIO(preview.content)) as thumbnail:
        assert thumbnail.width==1800 and abs(thumbnail.width/thumbnail.height-1920/1080)<.002
        assert not thumbnail.getexif()
    info=client.get(f'/api/projects/{pid}/assets/{eid}/inspection').json()
    assert (info['width'],info['height'])==(1920,1080)
    path=store.DATA/'evidence'/pid/eid/filename
    if role=='photo':
        processed,mime=evidence.processing_image(path)
        assert mime=='image/jpeg' and processed.name=='processing.jpg'
        with Image.open(processed) as full:
            assert full.size==(1920,1080)  # Do not send the 1800px thumbnail to reconstruction.
            assert full.getexif()[271]=='REBUILD regression camera'
            assert float(full.getexif()[37386])==pytest.approx(4.2)
            assert full.getpixel((100,100))[0]>full.getpixel((100,100))[2]
            assert full.getpixel((1800,100))[2]>full.getpixel((1800,100))[0]
        assert record['processing_image']['sha256']==hashlib.sha256(processed.read_bytes()).hexdigest()
        assert record['processing_image']['source_sha256']==record['sha256']
        package=client.get(f'/api/projects/{pid}/package')
        assert package.status_code==200,package.text[:300]
        with zipfile.ZipFile(io.BytesIO(package.content)) as z:
            assert z.read(f'evidence/{eid}/{filename}')==raw
            assert z.read(f'evidence/{eid}/processing.jpg')==processed.read_bytes()
    else:
        assert 'processing_image' not in record
    bad=client.post(f'/api/projects/{pid}/assets',files={'files':('broken.heic',b'invalid heif','image/heic')})
    assert bad.status_code==422
    assert client.get(f'/api/projects/{pid}').json()==uploaded


def test_heif_orientation_is_applied_once_and_sources_remain_intact(tmp_path):
    import hashlib
    from PIL import Image
    from backend import evidence
    from pillow_heif import from_pillow
    source=Image.new('RGB',(96,64),'#836a29')
    heif=from_pillow(source)
    exif=Image.Exif();exif[274]=6;exif[271]='Orientation fixture'
    heif.info['exif']=exif.tobytes()
    path=tmp_path/'portrait.heic';heif.save(path,quality=90)
    original=path.read_bytes()
    with Image.open(path) as decoded:
        expected=decoded.size
    output,_=evidence.processing_image(path)
    with Image.open(output) as converted:
        assert converted.size==expected and converted.getexif().get(274,1)==1
        assert converted.getexif()[271]=='Orientation fixture'
    assert hashlib.sha256(path.read_bytes()).digest()==hashlib.sha256(original).digest()


def test_ifc_upload_analyze_apply_uses_real_spaces_and_revision(client,tmp_path):
    import time
    from backend.ifc import export_ifc
    from backend.models import demo_document
    doc=client.post('/api/projects',json={'name':'IFC workflow'}).json();pid=doc['id']
    source=tmp_path/'building.ifc';export_ifc(demo_document('fixture'),source);raw=source.read_bytes()
    response=client.post(f'/api/projects/{pid}/assets',files={'files':('building.ifc',raw,'application/octet-stream')})
    uploaded=response.json();assert response.status_code==200 and not uploaded['rooms']
    eid=uploaded['evidence'][0]['id'];assert client.get(f'/api/projects/{pid}/assets/{eid}').content==raw
    response=client.post(f'/api/projects/{pid}/ifc/analyze',json={'asset_id':eid,'revision':uploaded['revision']});assert response.status_code==200,response.text
    jid=response.json()['id']
    for _ in range(100):
        job=client.get(f'/api/jobs/{jid}').json()
        if job['status'] in ('complete','failed'): break
        time.sleep(.03)
    assert job['status']=='complete',job
    current=client.get(f'/api/projects/{pid}').json();assert not current['rooms'] and current['exterior']['source']=='ifc'
    body={'job_id':jid,'storey_id':job['result']['storeys'][0]['id'],'revision':uploaded['revision']}
    assert client.post(f'/api/projects/{pid}/ifc/apply',json=body).status_code==409
    body['revision']=current['revision'];response=client.post(f'/api/projects/{pid}/ifc/apply',json=body)
    assert response.status_code==200,response.text
    imported=response.json();assert len(imported['rooms'])==3 and imported['approved_revision'] is None
    assert client.get(f'/api/projects/{pid}/validation').json()['area_m2']==70
    assert all(r['source_ids']==[eid] for r in imported['rooms'])
    assert client.get(f'/api/projects/{pid}/assets/{imported["exterior"]["asset_id"]}').content[:4]==b'glTF'


def test_evidence_draft_requires_existing_source_and_keeps_provenance(client):
    doc=client.post('/api/projects',json={'name':'Draft from documents'}).json();pid=doc['id']
    uploaded=client.post(f'/api/projects/{pid}/assets',files={'files':('dimensions.txt','Svetla vyska 2.8 m; pudorys 4 x 5 m.'.encode(),'text/plain')}).json()
    eid=uploaded['evidence'][0]['id']
    body={'revision':uploaded['revision'],'rooms':[{'id':'measured','name':'Místnost','polygon':[[0,0],[4,0],[4,5],[0,5]],'height':2.8,'source_ids':[eid]}],
          'source_ids':['missing'],'observations':['Rozměry z dokumentu; okna nejsou doložena.']}
    assert client.post(f'/api/projects/{pid}/draft-from-evidence',json=body).status_code==422
    body['source_ids']=[eid];r=client.post(f'/api/projects/{pid}/draft-from-evidence',json=body)
    assert r.status_code==200,r.text
    draft=r.json();assert draft['rooms'][0]['origin']=='documents' and draft['approved_revision'] is None
    assert draft['evidence']==uploaded['evidence'] and draft['reconstruction']['source_ids']==[eid]


def test_roomplan_multilevel_and_low_height_import_as_preserved_draft(client):
    from copy import deepcopy
    raw=json.loads((Path(__file__).parents[1]/'samples/demo-roomplan.json').read_text())
    raw=deepcopy(raw);raw['rooms']=raw['rooms'][:2]
    for i,r in enumerate(raw['rooms']):
        r['story']=i
    for w in raw['rooms'][0]['walls']:w['dimensions'][1]=1.897
    data=json.dumps(raw).encode()
    doc=client.post('/api/projects',json={'name':'Multilevel real scan format'}).json();pid=doc['id']
    response=client.post(f'/api/projects/{pid}/roomplan',files={'file':('structure.json',data,'application/json')})
    assert response.status_code==200,response.text
    imported=response.json();assert len(imported['rooms'])==2 and imported['rooms'][0]['height']==1.897
    assert [r['story'] for r in imported['rooms']]==[0,1]
    assert imported['reconstruction']['stories']==[0,1]
    assert client.get(f'/api/projects/{pid}/assets/{imported["evidence"][0]["id"]}').content==data
    assert not client.get(f'/api/projects/{pid}/validation').json()['valid']
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':imported['revision'],'accept_assumptions':True}).status_code==422


def test_scan_repair_uses_photo_provenance_preview_revision_and_keeps_measured_source(client):
    import copy,io,hashlib
    from PIL import Image
    source=json.loads((Path(__file__).parents[1]/'samples/demo-roomplan.json').read_text());source['rooms']=source['rooms'][:1]
    source['rooms'][0]['story']=0;upper=copy.deepcopy(source['rooms'][0]);upper['story']=1
    for field in ('walls','floors','windows','doors'):
        for surface in upper.get(field,[]):
            surface['transform'][12]+=.3;surface['transform'][13]+=3.;surface['transform'][14]+=.2
    source['rooms'].append(upper);raw=json.dumps(source).encode()
    doc=client.post('/api/projects',json={'name':'Scan repair isolated API'}).json();pid=doc['id']
    doc=client.post(f'/api/projects/{pid}/roomplan',files={'file':('storeys.json',raw,'application/json')}).json()
    eid=doc['reconstruction']['source_ids'][0]
    photo=io.BytesIO();Image.new('RGB',(100,80),'#779984').save(photo,'JPEG')
    doc=client.post(f'/api/projects/{pid}/assets',files={'files':('facade.jpg',photo.getvalue(),'image/jpeg')}).json()
    photo_id=next(e['id'] for e in doc['evidence'] if e['kind']=='photo')
    review={'revision':doc['revision'],'observations':[{'asset_id':'missing','observation':'Test observation referencing real source.'}]}
    assert client.post(f'/api/projects/{pid}/scan-repair/photo-review',json=review).status_code==422
    review['observations'][0]['asset_id']=photo_id
    doc=client.post(f'/api/projects/{pid}/scan-repair/photo-review',json=review).json()
    audit=client.get(f'/api/projects/{pid}/scan-repair').json()
    assert audit['photo_observations'][0]['source_sha256']==hashlib.sha256(photo.getvalue()).hexdigest()
    assert audit['photo_observations'][0]['role'].startswith('visual-check-only')
    request={'revision':doc['revision'],'reference_room_id':'room-1','same_outline':True}
    before=client.get(f'/api/projects/{pid}/history').json()
    response=client.post(f'/api/projects/{pid}/scan-repair/preview',json=request)
    assert response.status_code==200,response.text
    assert response.json()['changes'][0]['after']['rmse_m']<.001
    assert client.get(f'/api/projects/{pid}').json()==doc and client.get(f'/api/projects/{pid}/history').json()==before
    response=client.post(f'/api/projects/{pid}/scan-repair/apply',json=request)
    assert response.status_code==200,response.text
    changed=response.json();assert changed['revision']==doc['revision']+1 and changed['approved_revision'] is None
    assert changed['rooms'][0]==doc['rooms'][0]
    assert changed['reconstruction']['measured_asset_id']==doc['reconstruction']['measured_asset_id']
    assert client.get(f'/api/projects/{pid}/assets/{eid}').content==raw
    mesh=changed['reconstruction']['registered_asset_id']
    assert client.get(f'/api/projects/{pid}/assets/{mesh}').content.startswith(b'# Registered RoomPlan')
    assert client.post(f'/api/projects/{pid}/scan-repair/preview',json=request).status_code==409
    assert client.post(f'/api/projects/{pid}/scan-repair/apply',json=request).status_code==409
    assert client.post(f'/api/projects/{pid}/approve',json={'revision':changed['revision'],'accept_assumptions':True}).status_code==422
