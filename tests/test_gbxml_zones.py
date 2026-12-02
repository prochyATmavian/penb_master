import hashlib
from pathlib import Path
import pytest
from lxml import etree as E
from fastapi.testclient import TestClient
from backend import gbxml_zones as g,store
from backend.models import Document,Room,Opening
from backend.penb_exchange import geometry_exchange,node,NS
from backend.zone_labels import labels,resolve
from backend.app import app


def fixture(tmp_path):
    d=Document(id='gbxml-import-test',name='Synthetic two-room source',rooms=[Room(id='a',name='Z01 · A',polygon=[(0,0),(3,0),(3,4),(0,4)],height=3,story=0,openings=[Opening(id='entry',kind='door',wall=1,offset=1,width=1,height=2,sill=0)]),Room(id='b',name='Z02 · B',polygon=[(3,0),(6,0),(6,4),(3,4)],height=3,story=0)])
    out=geometry_exchange(d);assert out['xml'],out['audit']
    root=E.fromstring(out['xml'].encode());n={'g':NS}
    building=root.find('g:Campus/g:Building',n);level=node(building,'BuildingStorey',id='level0');node(level,'Name','Ground');node(level,'Level','0')
    for s in building.findall('g:Space',n):s.set('buildingStoreyIdRef','level0')
    f=next(f for f in root.findall('g:Campus/g:Surface',n) if len(f.findall('g:AdjacentSpaceId',n))==2)
    f.set('surfaceType','Air')
    c=node(root,'Construction',id='construction_partition_unknown');node(c,'Name','Unknown partition')
    p=tmp_path/'source.gbxml';p.write_bytes(E.tostring(root,xml_declaration=True,encoding='utf-8'))
    d.building=dict(geometry_hash='synthetic-exterior',parts=[])
    d.site_context=dict(registration=dict(rotation_deg=0))
    r=g.Request(revision=d.revision,source_path=str(p),source_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),reference_building_sha256='synthetic-exterior',source_frame='east-north-up',solid_partition_pairs=[('Z01','Z02')],note='Synthetic explicit user partition change, no measured material or energy acceptance.')
    return d,r,p


def test_preview_is_closed_preserves_source_and_conserves_door(tmp_path):
    d,r,p=fixture(tmp_path);before=d.model_dump();source=p.read_bytes();out=g.preview(d,r)
    assert d.model_dump()==before and p.read_bytes()==source
    assert out['report']['closure']['closed'] and len(out['rooms'])==2
    assert out['report']['partition_changes'][0]['from_type']=='Air'
    imported=out['_draft'];book=imported.zoning['gbxml_geometry']
    source_opening=E.parse(str(p)).find('.//{'+NS+'}Opening')
    assert book['openings'][0]['id']==source_opening.get('id')
    assert len(book['adjacency'])>0
    assert all(x['kind']!='air' for x in book['adjacency'])
    assert len({x['id'] for x in book['openings']})==len(book['openings'])
    assert all(x['code'] in ('Z01','Z02') for x in labels(imported))
    assert g.validation(imported)['ready_for_calculation'] is False
    exported=E.fromstring(out['_xml'])
    assert not exported.findall('.//{'+NS+'}RectangularGeometry')


def test_stale_source_exterior_and_preview_are_rejected(tmp_path):
    d,r,p=fixture(tmp_path)
    with pytest.raises(ValueError,match='otisk'):g.preview(d,r.model_copy(update={'source_sha256':'0'*64}))
    with pytest.raises(ValueError,match='obálka'):g.preview(d,r.model_copy(update={'reference_building_sha256':'changed'}))
    with pytest.raises(ValueError,match='revizí'):g.preview(d,r.model_copy(update={'revision':d.revision-1}))
    with pytest.raises(ValueError,match='náhled'):g.apply(d,r.model_copy(update={'preview_sha256':'0'*64}))


def test_http_preview_apply_export_roundtrip(tmp_path,monkeypatch):
    d,r,p=fixture(tmp_path);monkeypatch.setattr(store,'DATA',tmp_path/'db');store.init();d=store.save(d);r.revision=d.revision
    old=d.model_dump();client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}/gbxml-zones'
    preview=client.post(url+'/preview',json=r.model_dump(mode='json'));assert preview.status_code==200,preview.text
    r.preview_sha256=preview.json()['preview_sha256'];saved=client.post(url+'/apply',json=r.model_dump(mode='json'));assert saved.status_code==200,saved.text
    new=store.get(d.id);assert new.revision==d.revision+1 and len(new.thermal_zones)==2
    for key in ('rooms','building','site_context','settings','reconstruction'):
        assert new.model_dump()[key]==old[key]
    assert new.approved_revision is None and new.thermal_zones[0].volume_override_m3==pytest.approx(36)
    export=client.get(url+'/export');assert export.status_code==200
    assert hashlib.sha256(export.content).hexdigest()==new.zoning['gbxml_geometry']['export_sha256']
    assert client.post(url+'/apply',json=r.model_dump(mode='json')).status_code==409
    assert client.get(f'/api/projects/{d.id}/thermal-zoning').status_code==200
