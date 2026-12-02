import pytest
from fastapi.testclient import TestClient
from backend import document_building as drawing,thermal_zoning as zoning,zone_editing as edit,zone_labels as labels,store,replay,energy
from backend.models import Document
from backend.geometry import validate,room_volume
from backend.app import app
from test_document_building import fixture


def compound_fixture(source_dir=None):
    doc,recipe=fixture();first=recipe.blocks[0];second=first.model_copy(deep=True)
    if source_dir is not None:
        import hashlib,fitz
        pdf=fitz.open()
        for _ in range(2):pdf.new_page().insert_text((40,40),'Synthetic mathematical geometry fixture; dimensions are explicitly specified by the test.')
        raw=pdf.tobytes();folder=source_dir/'evidence'/doc.id/'plan';folder.mkdir(parents=True,exist_ok=True);(folder/'plan.pdf').write_bytes(raw)
        doc.evidence[0].update(filename='plan.pdf',sha256=hashlib.sha256(raw).hexdigest())
        doc.source_data=dict(version=1,facts=[],pages=[dict(asset_id='plan',page=p,status='excluded',method='visual',fact_ids=[],
            note='Generated mathematical fixture, not uploaded construction evidence; explicit dimensions belong to test input.',sha256=doc.evidence[0]['sha256']) for p in (1,2)])
    first.trace.points=[(.1,.9),(.3,.9),(.3,.4),(.1,.4)]
    second.id='raised';second.name='Raised floor';second.trace.points=[(.3,.9),(.6,.9),(.6,.7),(.3,.7)];second.elevation=1.35;second.height=2.6;second.openings=[]
    recipe.blocks.append(second)
    # This synthetic split-level example has an intentionally OPEN contact,
    # not an omitted source wall. Record the semantics and exact Z interval.
    recipe.open_interfaces=[drawing.OpenInterface(id='open-step-contact',block_ids=(first.id,second.id),
        trace=drawing.Trace(sheet_id='ground',points=[(.3,.885),(.3,.715)]),elevation=1.35,height=1.65,
        reference=first.reference.model_copy(update=dict(basis='assumed',observation='Explicit open contact in the synthetic split-level fixture.')))]
    doc=drawing.save(doc,recipe);doc.building=drawing.build(doc)
    return Document.model_validate(zoning.preview(doc,infer_doorways=False)['preview_document'])


def test_preserves_cells_quantities_source_and_replay_and_restores_codes(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    doc=compound_fixture(tmp_path);before=doc.model_dump();ids=[r.id for r in doc.thermal_zones]
    with pytest.raises(ValueError,match='preserve_level_parts'):edit.merge(doc,ids,'One zone','Explicit requested thermal group.')
    merged=edit.merge(doc,ids,'One zone','Explicit requested thermal group.',True)
    assert doc.model_dump()==before and merged.rooms==doc.rooms and merged.building==doc.building
    assert len(merged.thermal_zones)==1
    room=merged.thermal_zones[0];assert room.elevation==0 and room.height==pytest.approx(3.95)
    assert room_volume(merged,room)==pytest.approx(sum(room_volume(doc,r) for r in doc.thermal_zones))
    assert room_volume(merged,room)==pytest.approx(182.4)
    assert sum(x['area_one_side_m2'] for x in merged.zoning['internal_mass'])==pytest.approx(6.6)
    assert merged.zoning['base_zones']==[r.model_dump(mode='json') for r in doc.thermal_zones]
    report=validate(merged);assert report['valid'] and report['rooms']==1
    assert report['volume_m3']==pytest.approx(validate(doc)['volume_m3'])
    ep,_=energy.epjson(merged)
    assert len(ep['Zone'])==1 and energy.geometry_audit(merged,ep)['enclosure']['closed']
    assert replay.verify_thermal_zoning(merged)['geometry_matches']
    state=labels.labels(merged)[0];assert state['code']=='Z03'
    assert sorted(p['point'][2] for p in state['parts'])==pytest.approx([.06,1.41])
    restored=edit.split(merged,'Z03');assert restored.thermal_zones==doc.thermal_zones
    assert not restored.zoning['composite_zones']
    assert [l['code'] for l in labels.labels(restored)]==['Z01','Z02']


def test_rejects_contact_only_in_footprint_and_different_thermal_roles():
    doc=compound_fixture();doc.thermal_zones[1].elevation=8
    with pytest.raises(ValueError,match='svislou plochou'):edit.merge(doc,['Z01','Z02'],'Bad','No vertical overlap.',True)
    doc.thermal_zones[1].thermal_role='unconditioned'
    with pytest.raises(ValueError,match='tepelného režimu'):edit.merge(doc,['Z01','Z02'],'Bad','Different thermal roles.',True)


def test_compound_merge_http_preview_revision_and_undo(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=store.save(compound_fixture())
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{doc.id}/thermal-zoning'
    body=dict(revision=doc.revision,zone_ids=['Z01','Z02'],name='Common zone',reason='Explicit user-selected temperature state.')
    assert client.post(url+'/merge-preview',json=body).status_code==422
    body['preserve_level_parts']=True
    preview=client.post(url+'/merge-preview',json=body);assert preview.status_code==200,preview.text
    assert preview.json()['composite_zones'][0]['energy_export_supported'] is True
    assert store.get(doc.id).revision==doc.revision
    saved=client.post(url+'/merge',json=body);assert saved.status_code==200,saved.text
    assert client.post(url+'/merge',json=body).status_code==409
    state=client.get(url).json();assert state['labels'][0]['code']=='Z03' and len(state['labels'][0]['parts'])==2
    undo=client.post(url+'/unmerge',json=dict(revision=saved.json()['revision'],zone_id='Z03'));assert undo.status_code==200,undo.text
    assert len(undo.json()['thermal_zones'])==2 and not undo.json()['zoning']['composite_zones']
