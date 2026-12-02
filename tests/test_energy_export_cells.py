import copy,json,zipfile
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from shapely.ops import unary_union
from backend.models import Document,Room,Opening
from backend import energy,energy_surfaces as cells,energy_export as flow,store,replay
from backend.geometry import validate,room_volume
from backend.app import app
from test_composite_zones import compound_fixture
from scripts.replay_energy_export import verify


def room(id,x0,x1,z,h,**kw):return Room(id=id,name=id,polygon=[(x0,0),(x1,0),(x1,4),(x0,4)],elevation=z,height=h,**kw)


def model(parts,others=()):
    union=unary_union([Polygon(r.polygon,r.holes) for r in parts]);first=parts[0]
    zone=first.model_copy(deep=True);zone.id='joined';zone.name='Joined';zone.polygon=list(union.exterior.coords)[:-1];zone.holes=[list(r.coords)[:-1] for r in union.interiors];zone.elevation=min(r.elevation for r in parts);zone.height=max(r.elevation+r.height for r in parts)-zone.elevation;zone.openings=[];zone.volume_override_m3=sum(Polygon(r.polygon,r.holes).area*r.height for r in parts)
    return Document(id='cells-test',name='Cells',rooms=[zone,*others],zoning=dict(composite_zones=[dict(zone_id=zone.id)],merge_groups=[dict(id=zone.id,member_ids=[r.id for r in parts])],base_zones=[r.model_dump(mode='json') for r in parts]))


@pytest.mark.parametrize('z,h',[(0,2.6),(1.35,2.6),(1,2)])
def test_true_step_envelope_volume_and_floor(z,h):
    doc=model([room('a',0,3,0,3.2),room('b',3,5,z,h)])
    before=doc.model_dump();compiled=cells.compile_surfaces(doc);audit=cells.enclosure(doc,compiled)
    assert audit['zones'][0]['geometric_volume_m3']==pytest.approx(12*3.2+8*h)
    assert audit['boundary_edges']==audit['nonmanifold_edges']==0
    assert all(not f['adjacent'] for f in compiled['walls'])
    assert sum(Polygon([p[:2] for p in f['vertices']]).area for f in compiled['horizontal'] if f['kind']=='Floor')==pytest.approx(20)
    assert {f['vertices'][0][2] for f in compiled['horizontal'] if f['kind']=='Floor'}=={0,z}
    assert doc.model_dump()==before
    p,_=energy.epjson(doc);assert len(p['Zone'])==1
    assert p['Zone']['joined']['volume']==pytest.approx(12*3.2+8*h)
    assert energy.geometry_audit(doc,p)['projected_area_change_m2']==0


def test_opening_crosses_floor_and_ceiling_cuts_and_retains_exposed_piece():
    a=room('a',0,3,0,3.2,openings=[Opening(id='old-door',wall=1,offset=1,width=1,height=2,sill=.5)])
    doc=model([a,room('b',3,5,1.35,2.6)])
    c=cells.compile_surfaces(doc);audit=c['opening_audit']['old-door']
    assert audit['source_area_m2']==2
    assert audit['exterior_area_m2']==pytest.approx(.85)
    assert audit['within_zone_area_m2']==pytest.approx(1.15)
    assert audit['residual_m2']==0
    assert sum(m['area_one_side_m2'] for m in c['internal_mass'])==pytest.approx(4*1.85-1.15)
    ep,_=energy.epjson(doc);assert len(ep['FenestrationSurface:Detailed'])==1
    assert list(ep['FenestrationSurface:Detailed'].values())[0]['surface_type']=='Window'


def test_reciprocal_apertures_for_partial_height_neighbour_and_stacked_floor():
    a=room('a',0,3,0,3.2);b=room('b',3,5,1.35,2.6)
    neighbour=room('other',5,7,0,3.2,openings=[Opening(id='window',wall=3,offset=1,width=1,height=2,sill=.5)])
    upper=room('upper',0,3,3.2,3.2)
    doc=model([a,b],[neighbour,upper]);c=cells.compile_surfaces(doc);ep,_=energy.epjson(doc)
    assert len(ep['Zone'])==3
    assert cells.enclosure(doc,c)['paired_interfaces']>0
    surfaces=ep['BuildingSurface:Detailed']
    for name,f in surfaces.items():
        if f['outside_boundary_condition']=='Surface':
            peer=surfaces[f['outside_boundary_condition_object']]
            assert peer['zone_name']!=f['zone_name']
            assert peer['outside_boundary_condition_object']==name
    fen=ep['FenestrationSurface:Detailed'];assert len(fen)>=3
    for name,f in fen.items():
        if f.get('outside_boundary_condition_object'):
            assert fen[f['outside_boundary_condition_object']]['outside_boundary_condition_object']==name
    assert c['opening_audit']['window']['residual_m2']==0
    assert c['opening_audit']['window']['exterior_area_m2']==pytest.approx(.85)


def test_holes_and_diagonal_walls_close_without_moving_nodes():
    a=Room(id='a',name='Courtyard',polygon=[(0,0),(5,0),(5,5),(0,5)],holes=[[(1,1),(1,2),(2,2),(2,1)]],height=3.2)
    b=Room(id='b',name='Triangle',polygon=[(5,0),(8,0),(5,5)],elevation=1,height=2.6)
    doc=model([a,b]);ep,_=energy.epjson(doc)
    assert cells.enclosure(doc)['zones'][0]['geometric_volume_m3']==pytest.approx(24*3.2+7.5*2.6)
    assert ep.mesh_repair['max_node_displacement_m']==0
    assert energy.geometry_audit(doc,ep)['projected_area_change_m2']==0


def test_stale_aggregate_volume_and_missing_cells_are_rejected():
    doc=model([room('a',0,3,0,3.2),room('b',3,5,1,2.6)])
    doc.rooms[0].volume_override_m3+=1
    assert not validate(doc)['valid']
    with pytest.raises(ValueError,match='Agregovaná'):energy.epjson(doc)
    doc.zoning['base_zones'].pop()
    assert not validate(doc)['valid']


def test_guarded_workflow_preserves_source_and_replays(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=store.save(compound_fixture(tmp_path));doc=store.get(doc.id);before=doc.model_dump()
    client=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{doc.id}/energy-export'
    assert client.post(url+'/export',json=dict(revision=doc.revision)).status_code==422
    preview=client.post(url+'/preview',json=dict(revision=doc.revision));assert preview.status_code==200,preview.text
    p=preview.json();assert p['valid'] and store.get(doc.id).model_dump()==before
    assert client.post(url+'/prepare',json=dict(revision=doc.revision,preview_sha256='wrong')).status_code==409
    prepared=client.post(url+'/prepare',json=dict(revision=doc.revision,preview_sha256=p['preview_sha256']));assert prepared.status_code==200,prepared.text
    saved=store.get(doc.id);assert saved.revision==doc.revision+1 and saved.approved_revision is None
    assert saved.rooms==doc.rooms and saved.building==doc.building and saved.settings==doc.settings
    assert client.post(url+'/prepare',json=dict(revision=doc.revision,preview_sha256=p['preview_sha256'])).status_code==409
    out=client.post(url+'/export',json=dict(revision=saved.revision));assert out.status_code==200,out.text
    result=out.json();archive=client.get(result['files']['bundle.zip']);assert archive.status_code==200
    path=tmp_path/'unpacked';path.mkdir()
    import io
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:z.extractall(path)
    assert verify(path)['verified']
    assert json.loads((path/'building.epJSON').read_text())['Zone']
    (path/'weather.epw').write_text('corrupted')
    with pytest.raises(ValueError,match='Changed input'):verify(path)
    assert client.post(url+'/check',json=dict(revision=saved.revision)).status_code==422
    saved.settings.air_changes+=.1
    assert not flow.current(saved)


def test_catalog_only_lists_registered_functions():
    import asyncio
    from integrations import mcp_server as bridge
    registered=asyncio.run(bridge.mcp.list_tools());names={t.name for t in registered}
    catalog=asyncio.run(bridge.get_rebuild_operations(['preview_energy_export','prepare_energy_export']))
    assert {o['name'] for o in catalog['operations']}=={'preview_energy_export','prepare_energy_export'}
    for step in flow.operation_plan(compound_fixture())['steps']:assert step['tool'] in names
    with pytest.raises(ValueError,match='Neimplementované'):asyncio.run(bridge.get_rebuild_operations(['imaginary_step']))


@pytest.mark.skipif(not energy.binary().is_file() or not energy.weather_catalog(),reason='Installed EnergyPlus and EPW required')
def test_real_energyplus_multilevel_zone_export_check(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=compound_fixture(tmp_path)
    from backend.zone_editing import merge
    doc=merge(doc,['Z01','Z02'],'Common','Explicit test common temperature.',True)
    inspected=flow.preview(doc);doc=flow.prepare(doc,inspected['preview_sha256'])
    job=store.new_job(doc.id,'energy-export-check',doc.revision);flow.run_check(job,doc,period="two-days")
    assert job['status']=='complete',job.get('error')
    assert job['result']['severe_errors']==0 and job['result']['days']==2
    assert job['result']['hourly_temperature_rows']>=48
    assert job['result']['geometry_audit']['enclosure']['closed']
    assert job['result']['annual_result'] is False
    assert (tmp_path/'energy-checks'/job['id']/'check.zip').is_file()


def test_ifc_space_retains_multilevel_boundary_volume(tmp_path):
    from backend.ifc import export_ifc
    import ifcopenshell,ifcopenshell.geom,ifcopenshell.util.shape
    doc=model([room('a',0,3,0,3.2),room('b',3,5,1.35,2.6)])
    path=tmp_path/'compound.ifc';export_ifc(doc,path)
    f=ifcopenshell.open(str(path));spaces=f.by_type('IfcSpace');assert len(spaces)==1
    shape=ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(),spaces[0])
    assert ifcopenshell.util.shape.get_volume(shape.geometry)==pytest.approx(12*3.2+8*2.6)


def test_legacy_composite_snapshot_can_be_prepared_without_losing_replay(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    from backend import zone_editing as edits
    doc=compound_fixture(tmp_path);doc=edits.merge(doc,['Z01','Z02'],'Common','Same assumed air temperature.',True)
    groups=copy.deepcopy(doc.zoning['merge_groups'])
    for g in groups:g.pop('surface_export_version',None)
    doc=edits.compose(doc,[Room.model_validate(r) for r in doc.zoning['base_zones']],groups)
    assert not doc.zoning['composite_zones'][0]['energy_export_supported']
    assert replay.verify_thermal_zoning(doc)['geometry_matches']
    p=flow.preview(doc);prepared=flow.prepare(doc,p['preview_sha256'])
    assert prepared.zoning['composite_zones'][0]['energy_export_supported']
    assert replay.verify_thermal_zoning(prepared)['geometry_matches']
    assert prepared.zoning['base_zones']==doc.zoning['base_zones']
    assert prepared.zoning['zone_codes']==doc.zoning['zone_codes']


def test_independent_aperture_containment_rejects_leaks_and_overlap():
    a=room('a',0,3,0,3.2,openings=[Opening(id='edge-window',wall=1,offset=1,width=1,height=2,sill=.5)])
    doc=model([a,room('b',3,5,1.35,2.6)]);p,_=energy.epjson(doc)
    audit=cells.audit_apertures(p);assert audit['max_outside_parent_area_m2']==0 and audit['touching_parent_edges']>0
    bad=copy.deepcopy(p);opening=next(iter(bad['FenestrationSurface:Detailed'].values()))
    for i in range(1,5):opening[f'vertex_{i}_y_coordinate']+=100
    with pytest.raises(ValueError,match='přesahuje'):cells.audit_apertures(bad)
    bad=copy.deepcopy(p);bad['FenestrationSurface:Detailed']['duplicate']=copy.deepcopy(next(iter(bad['FenestrationSurface:Detailed'].values())))
    with pytest.raises(ValueError,match='Překrývající'):cells.audit_apertures(bad)
