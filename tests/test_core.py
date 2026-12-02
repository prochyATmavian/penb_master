import copy
import json
import math
from pathlib import Path
import ifcopenshell
import ifcopenshell.validate
import jsonschema
import numpy as np
import pytest
from backend.models import demo_document, Opening, Document
from backend.geometry import validate, segments, import_roomplan, align_points
from backend.energy import epjson, binary, weather_catalog, compare
from backend.ifc import export_ifc
from backend import store


def test_wall_splitting_and_energy_adjacency():
    doc=demo_document('geometry')
    faces=segments(doc)
    paired=[f for f in faces if f['adjacent']]
    assert len(paired)==6
    assert validate(doc)['area_m2']==70
    p,_=epjson(doc)
    for name,s in p['BuildingSurface:Detailed'].items():
        if s['outside_boundary_condition']=='Surface':
            peer=p['BuildingSurface:Detailed'][s['outside_boundary_condition_object']]
            assert peer['outside_boundary_condition_object']==name
            assert s['vertices']==list(reversed(peer['vertices'])) or {tuple(v.values()) for v in s['vertices']}=={tuple(v.values()) for v in peer['vertices']}
    assert len(p['FenestrationSurface:Detailed'])==4


def test_reject_overlap_and_outside_window():
    doc=demo_document('bad')
    doc.rooms[1].polygon=[(5,0),(10,0),(10,4),(5,4)]
    assert not validate(doc)['valid']
    doc=demo_document('bad')
    doc.rooms[0].openings[0].width=100
    assert not validate(doc)['valid']


def test_roomplan_preserves_measured_floor_and_windows():
    raw=json.loads((Path(__file__).parents[1]/'samples/demo-roomplan.json').read_text())
    rooms=import_roomplan(raw)
    doc=demo_document('native');doc.rooms=rooms
    report=validate(doc)
    assert report['valid'],report
    assert report['area_m2']==70
    assert report['openings']==4
    assert all(r.origin=='roomplan' for r in rooms)


def test_control_points_fit_and_reject_degeneracy():
    a=np.array([[0,0,0],[4,0,0],[0,5,2],[3,2,1]],float);angle=.3
    rot=np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]])
    b=np.column_stack([1.2*(a[:,:2]@rot.T)+[3,4],1.2*a[:,2]+2])
    fit=align_points(a,b)
    assert fit['alignment_rmse']<1e-10
    assert abs(fit['scale']-1.2)<1e-10
    import pytest
    with pytest.raises(ValueError):align_points([[0,0,0],[1,0,0],[2,0,0]],[[0,0,0],[1,0,0],[2,0,0]])


def test_single_measured_internal_door_is_mirrored_once(tmp_path):
    doc=demo_document('internal')
    doc.rooms[0].openings.append(Opening(id='internal-door',kind='door',wall=1,offset=1,width=.9,height=2,sill=0))
    assert validate(doc)['valid']
    p,_=epjson(doc)
    door=p['FenestrationSurface:Detailed']['internal-door']
    peer=p['FenestrationSurface:Detailed'][door['outside_boundary_condition_object']]
    assert peer['outside_boundary_condition_object']=='internal-door'
    path=tmp_path/'internal.ifc';export_ifc(doc,path)
    f=ifcopenshell.open(path)
    assert len(f.by_type('IfcDoor'))==1


def test_native_energyplus_schema():
    schema=binary().parent/'Energy+.schema.epJSON'
    if not schema.exists():
        import pytest;pytest.skip('EnergyPlus schema not installed')
    p,_=epjson(demo_document('schema'))
    jsonschema.Draft7Validator(json.loads(schema.read_text())).validate(p)


def test_ifc_semantics_and_openings(tmp_path):
    path=tmp_path/'building.ifc'
    export_ifc(demo_document('ifc'),path)
    f=ifcopenshell.open(path)
    assert len(f.by_type('IfcSpace'))==3
    assert len(f.by_type('IfcWindow'))==4
    assert len(f.by_type('IfcRelVoidsElement'))==4
    assert len(f.by_type('IfcRelFillsElement'))==4
    assert len(f.by_type('IfcRelSpaceBoundary'))>6
    assert len(f.by_type('IfcWall'))==len({s['key'] for s in segments(demo_document('ifc'))})
    logger=ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f,logger)
    assert not logger.statements


def test_real_annual_simulation_changes_demand_and_preserves_inputs(tmp_path,monkeypatch):
    if not binary().is_file() or not weather_catalog():
        import pytest;pytest.skip('EnergyPlus/EPW not installed')
    from backend import energy
    monkeypatch.setattr(store,'DATA',tmp_path);monkeypatch.setattr(energy,'DATA',tmp_path)
    store.init();doc=demo_document('solver')
    doc.rooms[0].openings.append(Opening(id='shared-door',kind='door',wall=1,offset=1,width=.9,height=2,sill=0))
    job=store.new_job(doc.id,'simulation',1)
    compare(job,doc)
    assert job['status']=='complete',job['error']
    base,variant=job['result']['variants']
    assert len(base['monthly'])==12
    assert 0<variant['heating_kwh']<base['heating_kwh']
    assert base['weather_sha256']==variant['weather_sha256']
    base_input=json.loads((tmp_path/'runs'/job['id']/'baseline/input.epJSON').read_text())
    variant_input=json.loads((tmp_path/'runs'/job['id']/'insulation/input.epJSON').read_text())
    for section in ['BuildingSurface:Detailed','FenestrationSurface:Detailed','Zone','Schedule:Constant']:
        assert base_input[section]==variant_input[section]


def test_ifc_import_millimetres_preserves_actual_metres_and_openings(tmp_path):
    import ifcopenshell
    import ifcopenshell.util.unit
    from backend.ifc_import import analyze_ifc
    from backend.ifc import export_ifc
    source=tmp_path/'metric.ifc';export_ifc(demo_document('import-check'),source)
    model=ifcopenshell.util.unit.convert_file_length_units(ifcopenshell.open(source),'MILLIMETER')
    model.write(str(source))
    result=analyze_ifc(source,tmp_path/'preview.glb','test-ifc-source')
    assert result['spaces']==3 and not result['failed_elements']
    rooms=result['storeys'][0]['rooms'];doc=Document(id='test',name='Imported',rooms=rooms)
    report=validate(doc)
    assert report['valid'] and report['area_m2']==pytest.approx(70,.001)
    assert report['volume_m3']==pytest.approx(189,.001) and report['openings']==4
    assert not result['unmapped_openings']
    assert (tmp_path/'preview.glb').read_bytes()[:4]==b'glTF'
    assert all(r['origin']=='ifc' and r['source_ids']==['test-ifc-source'] for r in rooms)


def test_ifc_without_spaces_keeps_visual_model_but_does_not_invent_zones(tmp_path):
    import ifcopenshell
    from backend.ifc_import import analyze_ifc
    from backend.ifc import export_ifc
    source=tmp_path/'walls-only.ifc';export_ifc(demo_document('import-check'),source)
    model=ifcopenshell.open(source)
    for space in model.by_type('IfcSpace'):
        model.remove(space)
    model.write(str(source))
    result=analyze_ifc(source,tmp_path/'walls.glb','test-source')
    assert result['products']>0 and result['spaces']==0 and result['storeys']==[]
    assert (tmp_path/'walls.glb').stat().st_size>1000
    assert any('nemá IfcSpace' in w for w in result['warnings'])
