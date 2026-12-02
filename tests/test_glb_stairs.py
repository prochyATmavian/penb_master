import copy,hashlib
import numpy as np
import pytest
from shapely.geometry import Polygon
from backend import glb_stairs,scan_stairs,scan_thermal,scan_assembly,store,replay
from backend.models import Document
from test_scan_thermal import project
from test_glb_structure import fixture


def staircase_project(tmp_path,monkeypatch):
    d,req,c=project(tmp_path,monkeypatch)
    for j,aid in enumerate(['a','b']):
        _,path=scan_assembly.source(d,aid);fixture(path,stair=True,door=True,window=True)
        next(e for e in d.evidence if e['id']==aid)['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        d.scan_assembly['sources'][j]['placement']['translation']=[-10,0,3*j]
        req.scans[j].story=j
    d=Document.model_validate(scan_thermal.preview(d,req)['preview_document'])
    d=store.save(d,expected=d.revision)
    stair=glb_stairs.Stair(id='flight',name='Synthetic straight flight',asset_id='a',candidate_id='well-a',method='straight-estimate',lower_story=0,upper_story=1,start=[.3,2],end=[2.8,4.4],width_m=.45,risers=17,shape_basis='user',shape_note='Synthetic explicit straight shape, not inferred from floor count.',placement_note='Synthetic placement and step dimensions are explicit assumptions.',create_upper_opening=True,opening_note='Synthetic working display opening, not verified slab or air connection.')
    return d,stair,c


def test_tread_pattern_rejects_shelves_and_detects_raw_upward_surfaces():
    def part(shelves):
        vertices=[];faces=[]
        for k in range(8):
            x=0 if shelves else k*.27;z=.18*(k+1);i=len(vertices)
            vertices.extend([[x,0,z],[x+.27,0,z],[x+.27,1,z],[x,1,z]])
            faces.extend([[i,i+1,i+2],[i,i+2,i+3]])
        return dict(vertices=np.array(vertices),faces=np.array(faces))
    assert glb_stairs.tread_pattern(part(True)) is None
    p=glb_stairs.tread_pattern(part(False));assert p['tread_surfaces']==8 and p['riser_m']==pytest.approx(.18)
    assert p['tread_m']==pytest.approx(.27)


def test_registration_graph_records_only_explicit_links_not_nearby_poses():
    d=Document(id='graph',name='Synthetic graph',scan_assembly=dict(sources=[dict(asset_id=aid,filename=aid+'.glb',placement=dict(basis='estimated',note='Synthetic same positions do not prove matching.',translation=[0,0,0],opening_matches=([dict(source_name='Door0',target=dict(asset_id='a',part_name='Door1'),note='Synthetic explicit same physical door.')] if aid=='b' else []))) for aid in ['a','b','c']]))
    result=scan_assembly.registration_graph(d)
    assert result['scan_match_components']==[['a','b'],['c']]
    assert len(result['opening_links'])==1 and result['all_placements_estimated']


def test_multifloor_missing_connection_and_no_invented_steps(tmp_path,monkeypatch):
    d,stair,c=staircase_project(tmp_path,monkeypatch)
    audit=scan_stairs.analyse(d);candidate=next(x for x in audit['glb']['candidates'] if x['id']=='well-a')
    assert candidate['kind']=='high-wall-space' and candidate['pattern'] is None
    assert len(audit['missing_connections'])==1
    assert not any(p['kind']=='stair' for p in d.building['parts'])
    bad=stair.model_copy(update={'method':'source-mesh'})
    with pytest.raises(ValueError,match='Zdroj neobsahuje'):scan_stairs.preview(d,scan_stairs.Request(revision=d.revision,stairs=[bad]))
    bad=stair.model_copy(update={'end':[30,30]})
    with pytest.raises(ValueError,match='přesahuje'):scan_stairs.preview(d,scan_stairs.Request(revision=d.revision,stairs=[bad]))
    bad=stair.model_copy(update={'upper_story':2})
    with pytest.raises(ValueError,match='Neznámé podlaží'):scan_stairs.preview(d,scan_stairs.Request(revision=d.revision,stairs=[bad]))


def test_stair_preview_apply_floor_cut_replay_and_revision_guards(tmp_path,monkeypatch):
    d,stair,c=staircase_project(tmp_path,monkeypatch);before=d.model_dump(mode='json');req=scan_stairs.Request(revision=d.revision,stairs=[stair]);url=f'/api/projects/{d.id}/scan-stairs'
    assert c.get(url+'/schema').status_code==200
    response=c.post(url+'/preview',json=req.model_dump(mode='json'));assert response.status_code==200,response.text
    result=response.json();assert store.get(d.id).model_dump(mode='json')==before
    assert result['preview_sha256']==scan_stairs.preview(d,req)['preview_sha256']
    draft=Document.model_validate(result['preview_document']);part=next(p for p in draft.building['parts'] if p['kind']=='stair');details=part['details']
    assert not details['individual_steps_measured'] and details['shape_basis']=='user'
    assert part['closure']['boundary_edges']==part['closure']['nonmanifold_edges']==0
    assert details['riser_m']*details['steps']==pytest.approx(3)
    assert min(v[2] for v in part['vertices'])==0 and max(v[2] for v in part['vertices'])==3
    report=draft.zoning['vertical_circulation'];assert not report['missing_connections'] and not report['thermal_ready']
    assert any('Schodiště je pracovně' in e['message'] for e in result['validation']['errors'])
    expected_hole=Polygon(report['stair_openings'][0]['polygon']).area
    before_area=sum(Polygon(r.polygon,r.holes).area for r in draft.thermal_zones if r.story==1)
    display_area=sum(Polygon(q['polygon'],q['holes']).area for r in draft.thermal_zones if r.story==1 for q in draft.zoning['display_floor_regions'][r.id])
    assert before_area-display_area==pytest.approx(expected_hole,abs=.01)
    slabs=sum(p['closure']['volume_m3']/.1 for p in draft.building['parts'] if p['kind']=='slab' and p['room_ids'] and p['room_ids'][0] in {r.id for r in draft.thermal_zones if r.story==1})
    assert slabs==pytest.approx(display_area,abs=1e-5)
    assert draft.model_dump(mode='json')['scan_assembly']==before['scan_assembly']
    assert c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':'wrong'}).status_code==422
    applied=c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':result['preview_sha256']});assert applied.status_code==200,applied.text
    saved=Document.model_validate(applied.json());assert saved.approved_revision is None and saved.revision==d.revision+1
    assert replay.verify_thermal_zoning(saved)['physical_geometry_matches']
    assert c.post(url+'/apply',json={**req.model_dump(mode='json'),'preview_sha256':result['preview_sha256']}).status_code==409
    removed=scan_stairs.preview(saved,scan_stairs.Request(revision=saved.revision,stairs=[]))
    assert not any(p['kind']=='stair' for p in removed['preview_document']['building']['parts'])
    assert removed['report']['vertical_circulation']['missing_connections']
