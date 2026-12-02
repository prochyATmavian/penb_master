from copy import deepcopy
import pytest
from backend.models import demo_document
from backend.penb_normative import Basis
from backend.penb_project_adapter import preflight,compile_project
from backend import penb_exchange
from penb_examples import candidate

def fixture():
    doc=demo_document('cut-boundary')
    doc=type(doc).model_validate_json(doc.model_dump_json())
    cfg=candidate(doc)
    audit=penb_exchange.geometry_exchange(doc)['audit']
    face=next(f for f in audit['surfaces'] if f['boundary']=='Outdoors' and f['construction']=='wall' and f['opening_area_m2']==0)
    cfg.adiabatic_surface_boundaries={face['source_surface']:Basis(title='Explicit test cut assumption',edition='working test',sha256='a'*64,locator='Heated adjacent building model-centre cut')}
    return doc,cfg,face,audit

def test_cut_retains_geometry_area_and_source_and_removes_outdoor_flux():
    doc,cfg,face,audit=fixture()
    before=deepcopy(doc.model_dump(mode='json'))
    exchange,_=preflight(doc,cfg)
    changed=next(f for f in exchange['audit']['surfaces'] if f['source_surface']==face['source_surface'])
    assert changed['boundary']=='Adiabatic' and changed['original_boundary']=='Outdoors'
    assert changed['gross_area_m2']==face['gross_area_m2']
    assert exchange['xml']==penb_exchange.geometry_exchange(doc)['xml']
    compiled=compile_project(doc,cfg)
    row=next(e for e in compiled['envelope'] if face['source_surface'] in e['source_ids'])
    s=next(s for z in compiled['actual'].zones for s in z.surfaces if s.id==row['id'])
    assert s.boundary=='adiabatic' and s.hce_w_m2k==0 and s.hre_w_m2k==0
    assert s.window_solar_transmittance==0 and s.solar_absorptance==0
    assert doc.model_dump(mode='json')==before

@pytest.mark.parametrize('bad',['missing','opening','shared','roof'])
def test_cut_rejects_unknown_ids_and_inapplicable_faces(bad):
    doc,cfg,face,audit=fixture()
    key='missing' if bad=='missing' else next(f['source_surface'] for f in audit['surfaces'] if
        (f['opening_area_m2']>0 if bad=='opening' else bool(f['peer_surface']) if bad=='shared' else f['construction']=='roof'))
    cfg.adiabatic_surface_boundaries={key:next(iter(cfg.adiabatic_surface_boundaries.values()))}
    with pytest.raises(ValueError,match='Adiabatická|adiabatický'):preflight(doc,cfg)

def test_declared_clear_air_volume_does_not_change_gross_shell():
    from backend.geometry import area
    doc,cfg,_,original=fixture()
    zone=doc.rooms[0];clear_volume=area(zone)*2.4
    doc.zoning={'thermal_conditions':{zone.id:{'heating_setpoint_c':20,'air_volume_components':[
        {'source_room':zone.id,'floor_area_m2':area(zone),'clear_height_m':2.4}]}}}
    compiled=compile_project(doc,cfg)
    quantity=next(x for x in compiled['geometry_audit']['zone_quantities']if x['zone_id']==zone.id)
    prior=next(x for x in original['zone_quantities']if x['zone_id']==zone.id)
    assert quantity['air_volume_m3']==pytest.approx(clear_volume)
    assert quantity['analytical_shell_volume_m3']==prior['analytical_shell_volume_m3']
    assert compiled['services']['zones'][zone.id]['volume_m3']==pytest.approx(clear_volume)
