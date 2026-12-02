import json
import copy
import pytest
import jsonschema
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from backend import thermal_zoning as z,zone_editing as edit,energy,store,replay
from backend.models import Document,Room
from backend.geometry import validate
from backend.app import app
from test_thermal_zoning import fixture,apply_preview


def test_merge_preserves_sources_external_openings_area_mass_and_undo():
    original=apply_preview(fixture([((4,0),(4,6))]),infer_doorways=False);before=original.model_dump()
    merged=edit.merge(original,[r.id for r in original.thermal_zones],'One heating loop','Explicit same-temperature modelling assumption.')
    assert original.model_dump()==before
    assert len(merged.thermal_zones)==1 and merged.rooms==original.rooms
    room=merged.thermal_zones[0]
    assert Polygon(room.polygon).area==48
    assert sum(o.width*o.height for o in room.openings)==2
    assert sum(m['area_one_side_m2'] for m in merged.zoning['internal_mass'])==18
    assert validate(merged)['valid'],validate(merged)
    ep,_=energy.epjson(merged,resolved_weather=dict(latitude=49,longitude=17,elevation=200))
    assert len(ep['Zone'])==1 and len(ep['FenestrationSurface:Detailed'])==2
    im=next(iter(ep['InternalMass'].values()))
    assert im['surface_area']==36
    material=ep['Material']['merged-internal-mass']
    assert material['thickness']*im['surface_area']==pytest.approx(.2*18)
    schema=json.loads((energy.binary().parent/'Energy+.schema.epJSON').read_text())
    jsonschema.validate(ep['InternalMass'],schema['properties']['InternalMass'])
    assert replay.verify_thermal_zoning(merged)['geometry_matches']
    restored=edit.split(merged,room.id)
    assert restored.thermal_zones==original.thermal_zones and not restored.zoning['internal_mass']
    assert restored.zoning['virtual_boundaries']==original.zoning['virtual_boundaries']


def test_rejects_disconnected_or_incompatible_rooms():
    doc=apply_preview(fixture([((4,0),(4,6)),((0,3),(8,3))]),infer_doorways=False)
    rooms=doc.thermal_zones
    diagonal=[rooms[0].id,next(r.id for r in rooms if Polygon(r.polygon).distance(Polygon(rooms[0].polygon))==0 and Polygon(r.polygon).boundary.intersection(Polygon(rooms[0].polygon).boundary).length==0)]
    with pytest.raises(ValueError,match='soused'):edit.merge(doc,diagonal,'Bad','Test incompatible geometry.')
    doc.thermal_zones[1].height+=1
    with pytest.raises(ValueError,match='výšky'):edit.merge(doc,[rooms[0].id,rooms[1].id],'Bad','Different heights must not merge.')
    with pytest.raises(ValueError,match='různé'):edit.merge(doc,[rooms[0].id,rooms[0].id],'Bad','Duplicate ids must not merge.')


def test_document_partitions_generate_actual_cells_and_unique_names():
    from test_document_building import fixture as drawing_fixture
    from backend import document_building as drawing
    doc,recipe=drawing_fixture()
    # Closed short side of the L, 4x4 + remainder: actual line in the source sheet.
    recipe.partitions=[drawing.Partition(id='p',block_id='ground',trace=dict(sheet_id='ground',points=[(.3,.9),(.3,.7)]),reference=recipe.blocks[0].reference)]
    doc=drawing.save(doc,recipe);doc.building=drawing.build(doc);before=doc.model_dump()
    result=z.preview(doc,infer_doorways=False)
    assert doc.model_dump()==before and len(result['zones'])==2
    assert len({r['name'] for r in result['zones']})==2
    assert {r['origin'] for r in result['zones']}=={'documents'}
    assert sum(Polygon(r['polygon'],r['holes']).area for r in result['zones'])==64


def test_merge_http_revision_and_roundtrip(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=store.save(apply_preview(fixture([((4,0),(4,6))]),infer_doorways=False))
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{doc.id}/thermal-zoning'
    body=dict(revision=doc.revision,zone_ids=[r.id for r in doc.thermal_zones],name='Shared loop',reason='User-selected common control assumption.')
    preview=client.post(url+'/merge-preview',json=body);assert preview.status_code==200,preview.text
    assert store.get(doc.id).revision==doc.revision
    response=client.post(url+'/merge',json=body);assert response.status_code==200,response.text
    saved=response.json();assert saved['rooms']==doc.model_dump(mode='json')['rooms'] and saved['approved_revision'] is None
    assert client.post(url+'/merge',json=body).status_code==409
    undo=client.post(url+'/unmerge',json=dict(revision=saved['revision'],zone_id=saved['thermal_zones'][0]['id']));assert undo.status_code==200,undo.text
    assert len(undo.json()['thermal_zones'])==2
