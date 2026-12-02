import json
from backend import store,scan_stairs
from backend.models import Document,Room


def fixture(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    d=Document(id='stairs',name='Stairs',rooms=[Room(id='room-1',name='Lower',polygon=[(0,0),(5,0),(5,5),(0,5)],story=0),Room(id='room-2',name='Upper',polygon=[(0,0),(5,0),(5,5),(0,5)],story=1,elevation=3)])
    main=dict(identifier='main',category={'stairs':{}},dimensions=[1,2,3],confidence={'high':{}},transform=[1,0,0,0,0,1,0,0,0,0,1,0,2,1.2,-2,1])
    turn=dict(main,identifier='turn',dimensions=[1,.8,1],confidence={'low':{}},transform=[0,0,-1,0,0,1,0,0,1,0,0,0,2,.4,-3.5,1])
    thin=dict(turn,identifier='thin',dimensions=[1,.7,.033])
    raw={'rooms':[{'objects':[main,turn,thin],'coreModel':'opaque'},{'objects':[]}]}
    folder=tmp_path/'evidence'/d.id/'source';folder.mkdir(parents=True);(folder/'source.json').write_text(json.dumps(raw))
    d.evidence=[dict(id='source',filename='source.json',kind='roomplan',sha256='source-hash')];d.reconstruction={'source_ids':['source'],'roomplan_report':{'source_surfaces':[]}}
    return d


def test_stair_boxes_keep_ambiguity_and_degenerate_detections(tmp_path,monkeypatch):
    d=fixture(tmp_path,monkeypatch);before=d.model_dump_json();a=scan_stairs.analyse(d)
    assert a['detected_count']==3 and a['high_confidence_count']==1
    assert a['connections'][0]['shape_from_scan']=='unresolved'
    assert a['connections'][0]['box_height_coverage']==2/3
    assert a['connections'][0]['possible_turns']==[dict(identifier='turn',angle_deg=90.,low_confidence=True)]
    assert not a['detections'][2]['usable_box'] and a['detections'][2]['flags']
    assert a['encoded_core_models']==1 and not a['encoded_core_model_decoded']
    assert not a['individual_steps_available'] and not a['automatic_full_stair_reconstruction']
    assert d.model_dump_json()==before


def test_absent_stair_source_returns_a_read_only_empty_audit():
    a=scan_stairs.analyse(Document(id='empty',name='Empty'))
    assert a['detected_count']==0 and a['source_id'] is None


def test_scan_with_a_document_envelope_still_uses_original_scan_stairs(tmp_path,monkeypatch):
    d=fixture(tmp_path,monkeypatch);d.reconstruction['method']='registered-scan-thermal'
    d.reconstruction['document_recipe']={'parameters':{'scope':'Envelope only, not a floor plan'}}
    a=scan_stairs.analyse(d)
    assert a['detected_count']==3 and a['source_id']=='source'
