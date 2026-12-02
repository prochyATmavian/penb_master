import copy
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from shapely.geometry import Polygon

from backend import public_geodata as g, public_sources as s, store, document_building, replay
from backend.app import app
from backend.models import Document


@pytest.fixture
def patch(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    bid=str(uuid4());out=store.DATA/'map-context'/bid;out.mkdir(parents=True)
    ox,oy=-596450.,-1147940.;n=24
    xx,yy=np.meshgrid(np.arange(n)-11.5,11.5-np.arange(n))
    footprint=[[-5,-5],[5,-5],[5,5],[-5,5]]
    terrain=np.full((n,n),440.);roof=450-.4*abs(yy-.5)+.01*xx
    surface=np.where((abs(xx)<5)&(abs(yy)<5),roof,terrain)
    surface[9,10]+=4;surface[10,14]+=3 # Local equipment / outliers, not another roof.
    np.savez(out/'dmr5g.npz',heights_bpv_m=terrain)
    np.savez(out/'dmp.npz',heights_bpv_m=surface)
    buildings=[dict(id='synthetic-target',name='Synthetic test building',polygon=[[ox+x,oy+y] for x,y in footprint],holes=[],area_m2=100,multipart_omitted=0)]
    (out/'buildings.json').write_text(json.dumps(buildings))
    Image.new('RGB',(120,120),'#99aa88').save(out/'ortho.png')
    extent=dict(xmin=ox-12,xmax=ox+12,ymin=oy-12,ymax=oy+12)
    meta=dict(bundle_id=bid,origin=dict(x=ox,y=oy),radius_m=12,datasets=dict(terrain=dict(extent=extent),surface=dict(extent=extent)),
              files_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()},fetched_at='2026 synthetic',acquisition_date='Synthetic fixture')
    (out/'manifest.json').write_text(json.dumps(meta))
    doc=Document(id='synthetic-public',name='Synthetic public-data workflow',evidence=[dict(id='ortho',filename='ortho.png',kind='floorplan',pages=1,sha256=meta['files_sha256']['ortho.png'])])
    dest=store.DATA/'evidence'/doc.id/'ortho';dest.mkdir(parents=True);(dest/'ortho.png').write_bytes((out/'ortho.png').read_bytes())
    return doc,bid,out


def request(bid):
    ref=dict(asset_id='ortho',page=1,observation='Synthetic official-source fixture with known metric raster extent.',
             uncertainty='Synthetic test, not a real building or field measurement.',basis='inferred')
    return g.BuildingRequest(bundle_id=bid,target_id='synthetic-target',frame_angle_deg=0,revision=1,
        address='Synthetic test street 1',state_date='Synthetic 2026',outline_reference=ref,
        ground_sample_local=(-8,0),ground_note='Synthetic open ground outside the test footprint; floor datum is a declared assumption.',
        regions=[dict(id='whole',name='Synthetic mass',roof_kind='gable',ridge_axis='x',reference=ref)])


def test_metric_frame_actual_raster_robust_fit_and_uncertainty(patch):
    doc,bid,out=patch
    info=g.inspect(g.Selection(bundle_id=bid,target_id='synthetic-target',frame_angle_deg=0))
    assert info['area_m2']==pytest.approx(100)
    assert Polygon(info['polygon_local']).area==pytest.approx(100)
    result=g.fit_roof(g.RoofRequest(bundle_id=bid,target_id='synthetic-target',frame_angle_deg=0,roof_kind='gable'))
    assert result['ridge_bpv_m']==pytest.approx(450,abs=.12)
    assert result['ridge_transverse_local_m']==pytest.approx(.5,abs=.25)
    assert result['slopes']==pytest.approx([.4,.4],abs=.05)
    assert result['inlier_samples']<result['samples']
    assert result['rmse_m']<.15 and not result['accuracy_verified']
    assert result['input_hashes']['dmp.npz']
    rotated=g.inspect(g.Selection(bundle_id=bid,target_id='synthetic-target',frame_angle_deg=33))
    assert Polygon(rotated['polygon_local']).area==pytest.approx(100)
    with pytest.raises(ValueError,match='Nedostatek|Příčný|alespoň|úzká'):
        g.fit_roof(g.RoofRequest(bundle_id=bid,target_id='synthetic-target',frame_angle_deg=0,roof_kind='gable',polygon_local=[[-5,-5],[-4,-5],[-4,5],[-5,5]]))


def test_readonly_preview_real_outline_no_fabricated_openings_or_missing_wings(patch):
    doc,bid,out=patch;before=doc.model_dump()
    draft,p=g.preview(doc,request(bid))
    assert doc.model_dump()==before
    assert p['building']['footprint_area_m2']==pytest.approx(100,abs=.001)
    assert not draft.rooms[0].openings and not draft.approved_revision
    assert draft.site_context and not p['energy_ready']
    assert p['public_geodata']['ground']['floor_datum_bpv_m']==440
    assert not p['public_geodata']['ground']['verified']
    assert all(part['closure']['boundary_edges']==part['closure']['nonmanifold_edges']==0 for part in draft.building['parts'])
    rotated=request(bid);rotated.frame_angle_deg=33;rotated.regions[0].roof_kind='none';rotated.regions[0].eave_bpv_m=449
    rotated_draft,_=g.preview(doc,rotated)
    expected=g.inspect(g.Selection(bundle_id=bid,target_id='synthetic-target',frame_angle_deg=33))['polygon_local']
    assert Polygon(rotated_draft.rooms[0].polygon).symmetric_difference(Polygon(expected)).area<.0001
    bad=request(bid);bad.regions[0].polygon_local=[[-5,-5],[0,-5],[0,5],[-5,5]]
    with pytest.raises(ValueError,match='nepokrývají'):g.preview(doc,bad)
    bad=request(bid);bad.ground_sample_local=(0,0)
    with pytest.raises(ValueError,match='otevřeném'):g.preview(doc,bad)
    bad=request(bid);bad.ground_sample_local=(-30,0)
    with pytest.raises(ValueError,match='mimo rastr'):g.preview(doc,bad)


def coverage(doc,bid):
    west=next(f for f in s.facades(doc) if f['direction']=='západ')
    source=dict(id='front-photo',kind='photo',asset_ids=['ortho'],urls=['https://example.org/public-photo.jpg'],publisher='Synthetic municipality',
        captured=None,retrieved='2026 test',license='Test fixture; no actual photography.',identity_basis='Synthetic identity selected explicitly for this test.',use='geometry',note='Example observation, not an actual building.')
    return s.Request(revision=doc.revision,sources=[source],facades=[dict(face_id=west['id'],visibility='partial',openings='partial',source_ids=['front-photo'],observation='Front photo partly occluded by people.',uncertainty='Other facades are unseen; no implied absence of windows.',next_action='Find an actual side view before adding windows.')],known_gaps=['User reports additional windows but did not locate them.'])


def test_facade_inventory_omissions_rejections_and_staleness(patch):
    doc,bid,_=patch;doc,_=g.preview(doc,request(bid));body=coverage(doc,bid)
    before=copy.deepcopy(doc.building);draft=s.save(doc,body);state=s.state(draft)
    assert state['current'] and not state['complete_opening_inventory']
    assert len(state['facades'])==4 and state['incomplete_facades']==4
    assert sum(f['visibility']=='unseen' for f in state['facades'])==3
    assert state['known_gaps'] and draft.building==before
    bad=body.model_copy(deep=True);bad.facades[0].openings='complete'
    with pytest.raises(ValueError):s.Request.model_validate(bad.model_dump())
    bad=body.model_copy(deep=True);bad.sources[0].kind='dmp'
    with pytest.raises(ValueError,match='Ortofoto'):s.save(doc,bad)
    bad=body.model_copy(deep=True);bad.sources[0].use='rejected'
    with pytest.raises(ValueError,match='Odmítnutý'):s.save(doc,bad)
    draft.rooms[0].height+=.1
    assert not s.state(draft)['current']
    draft=s.save(doc,body);draft.evidence[0]['sha256']='new-photo'
    assert not s.state(draft)['current']


def test_real_api_revision_guards_and_portable_sources(patch,tmp_path):
    doc,bid,_=patch;doc=store.save(doc);body=request(bid);body.revision=doc.revision
    with TestClient(app,base_url='http://127.0.0.1:8765') as c:
        base='/api/projects/'+doc.id
        before=c.get(base).json();r=c.post(base+'/public-building/preview',json=body.model_dump());assert r.status_code==200,r.text
        assert c.get(base).json()==before
        r=c.post(base+'/public-building/apply',json=body.model_dump());assert r.status_code==200,r.text
        assert not r.json()['approved_revision']
        assert c.post(base+'/public-building/apply',json=body.model_dump()).status_code==409
        current=store.get(doc.id);audit=coverage(current,bid)
        r=c.post(base+'/source-coverage',json=audit.model_dump());assert r.status_code==200,r.text
        assert c.get(base+'/source-coverage').json()['current']
        assert c.get(base+'/reconstruction-report').json()['source_coverage']['known_gaps']
        saved=store.get(doc.id);dest=tmp_path/'replay.zip';manifest=replay.export_bundle(saved,dest)
        import zipfile
        with zipfile.ZipFile(dest) as z:
            assert 'source-coverage.json' in z.namelist()
            assert f'data/map-context/{bid}/dmp.npz' in z.namelist()
            assert 'backend/public_geodata.py' in z.namelist()
        assert 'pyproj' in manifest['dependencies']
        assert replay.shape_signature(document_building.build(saved))==manifest['geometry_sha256']
