"""Verify actual upload bytes to NodeODM without running or faking reconstruction."""
import io
from email import policy
from email.parser import BytesParser
import httpx
from PIL import Image
from backend import evidence,photogrammetry,store
from backend.models import Document


def test_nodeodm_receives_full_jpeg_for_heic_and_correct_mime_for_webp(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    monkeypatch.setattr(store,'put_job',lambda job:None)
    monkeypatch.setattr(photogrammetry,'status',lambda:{'available':True})
    doc=Document(id='isolated-input-check',name='Upload check')
    for index in range(8):
        suffix,fmt=('.HEIC','HEIF') if index==0 else ('.webp','WEBP') if index==1 else ('.jpg','JPEG')
        item={'id':f'photo-{index}','filename':'same-stem'+suffix,'kind':'photo'}
        directory=tmp_path/'evidence'/doc.id/item['id'];directory.mkdir(parents=True)
        image=Image.new('RGB',(1920,1080),'#669a83');image.save(directory/item['filename'],fmt)
        doc.evidence.append(item)
    received=[]
    def handle(request):
        headers=f'Content-Type: {request.headers["content-type"]}\r\nMIME-Version: 1.0\r\n\r\n'.encode()
        message=BytesParser(policy=policy.default).parsebytes(headers+request.read())
        for part in message.iter_parts():
            if part.get_filename():
                payload=part.get_payload(decode=True)
                with Image.open(io.BytesIO(payload)) as image:
                    received.append((part.get_filename(),part.get_content_type(),image.format,image.size))
        return httpx.Response(422,json={'error':'Test stops after checking actual upload bytes.'})
    client=httpx.Client
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:client(transport=httpx.MockTransport(handle),**kwargs))
    job={'id':'test-only','project_id':doc.id}
    photogrammetry.reconstruct(job,doc)
    assert len(received)==8 and len({x[0] for x in received})==8
    assert received[0]==('photo-0.jpg','image/jpeg','JPEG',(1920,1080))
    assert received[1]==('photo-1.webp','image/webp','WEBP',(1920,1080))
    assert all(item[3]==(1920,1080) for item in received)
    assert len(job['image_inputs'])==8 and all(item['sha256'] for item in job['image_inputs'])
    assert job['status']=='failed' and 'result' not in job  # No simulated 3D result.
