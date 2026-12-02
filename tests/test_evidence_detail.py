"""Original-source rendering regressions; no AI reading claims."""
import hashlib
import io

import fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import evidence, store
from backend.app import app
from backend.models import Document


@pytest.fixture
def drawing(tmp_path):
    path=tmp_path/'drawing.pdf'
    with fitz.open() as pdf:
        page=pdf.new_page(width=2400,height=1080)
        page.draw_rect(fitz.Rect(0,0,1200,540),color=None,fill=(1,0,0))
        page.draw_rect(fitz.Rect(1200,0,2400,540),color=None,fill=(0,1,0))
        page.draw_rect(fitz.Rect(0,540,1200,1080),color=None,fill=(0,0,1))
        page.insert_text((100,100),'Detail 2400 / 2100',fontsize=6,color=(0,0,0))
        pdf.save(path)
    return path


def decoded(raw):
    return Image.open(io.BytesIO(raw))


def test_detail_renders_pdf_region_at_requested_resolution_without_touching_original(drawing):
    original=drawing.read_bytes()
    overview=decoded(evidence.preview(drawing))
    detail=decoded(evidence.preview(drawing,region=[0,0,.5,.5],max_dimension=3000))
    assert overview.size==(1800,810)
    assert detail.size==(3000,1350)
    assert detail.getpixel((2500,1000))[0]>240  # Only the red original quadrant.
    # Six-point text gets 15 pixels/em in the original-source detail, rather
    # than magnifying the fewer than five pixels/em in the overview.
    assert min(detail.getpixel((x,y))[0] for x in range(250,500) for y in range(230,252))<100
    assert drawing.read_bytes()==original


def test_rotation_and_regions_use_upright_full_source_coordinates(drawing):
    upright=decoded(evidence.preview(drawing,region=[0,0,1,.5],max_dimension=1200))
    rotated=decoded(evidence.preview(drawing,region=[0,0,1,.5],max_dimension=1200,rotation=180))
    assert upright.getpixel((100,100))[0]>240 and upright.getpixel((1000,100))[1]>240
    assert rotated.getpixel((100,100))[1]>240 and rotated.getpixel((1000,100))[0]>240
    assert decoded(evidence.preview(drawing,region=[0,0,1,.5],max_dimension=1200,rotation=90)).size==upright.size[::-1]


@pytest.mark.parametrize('kwargs',[
    dict(region=[0,0,1]),dict(region=[0,0,0,1]),dict(region=[0,0,1,1.1]),
    dict(region=[float('nan'),0,1,1]),dict(max_dimension=6001),dict(rotation=45),
])
def test_invalid_views_are_rejected_before_raster_allocation(drawing,kwargs):
    with pytest.raises(ValueError):evidence.preview(drawing,**kwargs)


def test_image_detail_crops_original_pixels_before_downsizing(tmp_path):
    path=tmp_path/'image.png'
    image=Image.new('RGB',(4000,2000),'red')
    image.paste('blue',(2000,0,4000,2000));image.save(path)
    detail=decoded(evidence.preview(path,region=[.5,0,1,1],max_dimension=3000))
    assert detail.size==(2000,2000) and detail.getpixel((1000,1000))[2]>240


def test_detail_api_validates_views_and_advertises_original_source_recovery(drawing,tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'store');store.init()
    doc=Document(id='synthetic-detail',name='Synthetic PDF detail')
    folder=store.DATA/'evidence'/doc.id/'drawing';folder.mkdir(parents=True)
    (folder/drawing.name).write_bytes(drawing.read_bytes())
    doc.evidence=[dict(id='drawing',filename=drawing.name,kind='document',pages=1,
                      preview=True,sha256=hashlib.sha256(drawing.read_bytes()).hexdigest())]
    store.save(doc)
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    url=f'/api/projects/{doc.id}/assets/drawing'
    response=client.get(url+'/preview',params=dict(region=[0,0,.5,.5],max_dimension=3000,rotation=90))
    assert response.status_code==200,response.text
    assert decoded(response.content).size==(1350,3000)
    info=client.get(url+'/inspection').json()
    assert len(info['image_reading']['suggested_regions'])==4
    assert info['image_reading']['max_dimension']==3000
    for params in [dict(region=[0,0,1]),dict(rotation=13),dict(max_dimension=6001)]:
        assert client.get(url+'/preview',params=params).status_code in (400,422)
