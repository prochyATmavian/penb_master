import pytest
from shapely.geometry import Polygon,Point
from fastapi.testclient import TestClient
from backend import zone_labels as labels,zone_editing as edit,thermal_zoning as z,store
from backend.models import Document,Room
from backend.app import app
from test_thermal_zoning import fixture,apply_preview


def test_codes_survive_merge_undo_and_do_not_refer_to_inactive_members():
    doc=apply_preview(fixture([((4,0),(4,6)),((0,3),(8,3))]),infer_doorways=False)
    before=doc.model_dump();initial=labels.codes(doc)
    a,b=next((a,b) for a in doc.thermal_zones for b in doc.thermal_zones if a.id!=b.id and Polygon(a.polygon).boundary.intersection(Polygon(b.polygon).boundary).length>0)
    merged=edit.merge(doc,[initial[a.id],initial[b.id]],'One loop','Explicit same-temperature modelling assumption.')
    group=merged.zoning['merge_groups'][0]['id'];new_code=labels.codes(merged)[group]
    assert new_code not in initial.values()
    assert all(labels.codes(merged)[i]==code for i,code in initial.items())
    with pytest.raises(ValueError,match='aktuálním'):labels.resolve(merged,initial[a.id])
    restored=edit.split(merged,new_code)
    assert labels.codes(restored)[a.id]==initial[a.id]
    assert labels.codes(restored)[b.id]==initial[b.id]
    again=edit.merge(restored,[initial[a.id],initial[b.id]],'Again','Same explicit modelling assumption.')
    assert labels.codes(again)[group]==new_code
    assert labels.resolve(doc,'z 0001')==doc.thermal_zones[0].id
    assert labels.resolve(doc,doc.thermal_zones[0].id)==doc.thermal_zones[0].id
    with pytest.raises(ValueError,match='různé'):edit.merge(doc,[a.id,initial[a.id]],'Bad','Duplicate aliases must not merge.')
    assert doc.model_dump()==before


def test_label_anchor_inside_concave_or_courtyard_zone_and_preserves_geometry():
    shapes=[([[0,0],[6,0],[6,1],[1,1],[1,6],[0,6]],[]),([[0,0],[8,0],[8,8],[0,8]],[[[2,2],[2,6],[6,6],[6,2]]])]
    doc=Document(id='labels',name='Labels',rooms=[],thermal_zones=[Room(id=f'r{i}',name=f'Room {i}',polygon=p,holes=h,height=3,elevation=2,openings=[],story=i) for i,(p,h) in enumerate(shapes)])
    before=doc.model_dump()
    for room,label in zip(doc.thermal_zones,labels.labels(doc)):
        assert Polygon(room.polygon,room.holes).contains(Point(label['point'][:2]))
        assert label['story']==room.story and label['point'][2]==pytest.approx(2.06)
    assert doc.model_dump()==before


def test_http_labels_match_merge_codes_and_revision_guard(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=store.save(apply_preview(fixture([((4,0),(4,6))]),infer_doorways=False))
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{doc.id}/thermal-zoning'
    state=client.get(url).json()
    assert state['project_id']==doc.id and state['revision']==doc.revision
    assert [l['code'] for l in state['labels']]==['Z01','Z02']
    body=dict(revision=doc.revision,zone_ids=['Z01','Z02'],name='Common loop',reason='Explicit user-selected same temperature.')
    preview=client.post(url+'/merge-preview',json=body);assert preview.status_code==200,preview.text
    assert store.get(doc.id).revision==doc.revision
    merged=client.post(url+'/merge',json=body);assert merged.status_code==200,merged.text
    assert client.get(url).json()['labels'][0]['code']=='Z03'
    assert client.post(url+'/merge',json=body).status_code==409
    undo=client.post(url+'/unmerge',json=dict(revision=merged.json()['revision'],zone_id='Z03'));assert undo.status_code==200,undo.text
    assert [l['code'] for l in client.get(url).json()['labels']]==['Z01','Z02']
