"""Prepared operands use real intake, ordinary compilation and source checks."""
from copy import deepcopy
import pytest
from fastapi.testclient import TestClient

from backend import penb_construction_preparation as p, penb, penb_workflow as w
from backend.penb_assessment_models import Assessment,Construction
from backend.penb_project_adapter import compile_project
from backend.models import demo_document
from backend.app import app
from test_penb_construction_boundaries import BASIS, assembly, ventilation
from test_penb_opening_transmittance import opening
from test_penb_workflow import supplied


def request():
    return dict(id='wall',kind='wall',source=dict(method='ISO6946-assembly',assembly=assembly()),
        capacity=dict(source_basis=BASIS,value_j_m2k=35000,mass_class='D'),
        absorptance=dict(value=.6,source_basis=BASIS),zone_ids=['living'],opening_ids=[],
        uncertainty='Explicit synthetic operands; no actual building or claimed specialist approval.')


def with_window(r):
    r.update(id='window',kind='window',zone_ids=[],opening_ids=['window_real'],
        source=dict(method='ISO10077-component-sum',calculation=opening()),
        capacity=dict(source_basis=BASIS,value_j_m2k=0,mass_class='D'),
        window_application=dict(source_basis=BASIS,declaration='installed_inclination',tilt_deg=90))
    return r


def test_prepared_assembly_is_recomputed_by_real_model_and_intake():
    r=request();before=deepcopy(r);result=p.prepare(r)
    assert result['construction']['u_w_m2k']==pytest.approx(1/.7)
    assert result['source_fact']['u_w_m2k']==result['construction']['u_w_m2k']
    actual=penb.Input.model_validate(result['input_entry'])
    assert actual.value['calculation']['constructions']['wall']==result['construction']
    assert actual.value['constructions'][0]['source_basis']==BASIS
    assert r==before
    assert not result['independent_full_method_validation'] and not result['whole_PENB_accepted']


def test_three_routes_return_the_same_real_construction_schema():
    r=request();vented=deepcopy(r)
    vented['source']=dict(method='ISO6946-ventilated-assembly',calculation=ventilation(1000))
    vr=p.prepare(vented)
    assert vr['construction']['u_w_m2k']==pytest.approx(1/.58)
    declared=deepcopy(r)
    declared['source']=dict(method='documented_whole_element_U',source_basis=BASIS,u_w_m2k=.18,
        scope='whole_element_air_to_air_including_surface_films',installation_bridge_included=False,glazing_presence='none')
    assert p.prepare(declared)['construction']['u_w_m2k']==.18
    assert vr['ordinary_compiler_operand'] and vr['real_intake_model_checked']


def test_unknown_g_never_reaches_global_compiler_defaults():
    r=with_window(request())
    with pytest.raises(ValueError,match='všechna g'):p.prepare(r)
    r['source']['calculation']['infills'][0].update(solar_factor=.6,solar_factor_basis=BASIS)
    r['source']['calculation']['solar_factor_definition']='normal_incidence'
    with pytest.raises(ValueError,match='všechna g'):p.prepare(r)
    r['source']['calculation'].update(incidence_correction_factor=.9,incidence_correction_basis=BASIS)
    result=p.prepare(r)
    assert result['construction']['effective_solar_transmittance']==pytest.approx(
        result['calculation']['glazing_fraction']*.6*.9)
    assert result['construction']['capacity_j_m2k']==0
    assert result['source_fact']['g_value']>0
    assert result['source_fact']['g_value_definition']=='already_angle_corrected'


def test_actual_inclination_is_kept_in_the_consumed_U_and_source_fact():
    r=with_window(request())
    r['source']['calculation']['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    r['source']['calculation']['solar_factor_definition']='already_angle_corrected'
    r['window_application'].update(declaration='vertical_double_glazing',tilt_deg=45)
    result=p.prepare(r)
    assert result['construction']['u_w_m2k']==pytest.approx(result['calculation']['u_w_m2k']+.3)
    assert result['source_fact']['u_w_m2k']==result['construction']['u_w_m2k']
    r['window_application']['tilt_deg']=120
    with pytest.raises(ValueError,match='převrácené'):p.prepare(r)


def test_glazed_pedestrian_door_keeps_glass_identity_in_the_main_compiler():
    r=with_window(request());r.update(id='door',kind='door',window_application=None)
    r['source']['calculation']=opening(.8,2.)
    r['source']['calculation'].update(kind='door',door_use='pedestrian',solar_factor_definition='already_angle_corrected')
    r['source']['calculation']['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    prepared=p.prepare(r)
    assert prepared['construction']['glazing_optics']['glazing_fraction']>0
    doc=demo_document('SYNTHETIC glazed pedestrian door transfer')
    doc.rooms[0].openings[0].kind='door'
    doc.rooms[0].openings[0].width=.8;doc.rooms[0].openings[0].height=2.;doc.rooms[0].openings[0].sill=0
    from penb_examples import candidate
    cfg=candidate(doc);cfg.constructions['door']=Construction.model_validate(prepared['construction'])
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'))
    compiled=compile_project(doc,cfg)
    door_ids={x['id'] for x in compiled['envelope'] if x['construction']=='door'}
    doors=[s for z in compiled['actual'].zones for s in z.surfaces if s.id in door_ids]
    assert doors and all(s.window_solar_transmittance==pytest.approx(
        prepared['construction']['effective_solar_transmittance']*cfg.fixed_shading_factor) for s in doors)


def test_merging_cannot_hide_unknown_groups_or_overwrite_another_input_group():
    doc=supplied(demo_document('SYNTHETIC incompatible intake group'))
    r=request();r['existing_input_entry']=penb.input_map(doc)['openings']
    with pytest.raises(ValueError,match='stejnou skupinou'):p.prepare(r)
    r['existing_input_entry']=deepcopy(penb.input_map(doc)['opaque'])
    r['existing_input_entry'].update(status='unknown',value=None,basis='unknown')
    with pytest.raises(ValueError,match='Neznámou'):p.prepare(r)


def test_source_bound_preparation_enters_existing_workflow_and_compiler_without_fork():
    doc=supplied(demo_document('SYNTHETIC source-to-U module transport'))
    r=request();r['zone_ids']=[x.id for x in doc.rooms]
    row=deepcopy(penb.input_map(doc)['opaque'])
    r['existing_input_entry']=row;prepared=p.prepare(r)
    merged=prepared['input_entry']
    assert merged['source_note']==row['source_note'] and merged['source_refs']==row['source_refs']
    assert set(merged['value']['calculation']['constructions'])==set(row['value']['calculation']['constructions'])
    for key,value in row['value']['calculation']['constructions'].items():
        if key!='wall':assert merged['value']['calculation']['constructions'][key]==value
    again=p.prepare({**r,'existing_input_entry':merged})
    assert again['input_sha256']==prepared['input_sha256'] and again['input_entry']==merged
    original=doc.model_dump_json()
    new=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[merged]))
    cfg=w.configuration(new)
    assert isinstance(cfg,Assessment)
    assert cfg.constructions['wall'].u_w_m2k==pytest.approx(1/.7)
    compiled=compile_project(new,cfg)
    assert all(x['u_w_m2k']==pytest.approx(1/.7) for x in compiled['envelope'] if x['construction']=='wall')
    assert doc.model_dump_json()==original
    # A changed result is caught twice: native assembly validation and the
    # independent source fact check. Neither trusts a preparation PASS flag.
    tampered=deepcopy(prepared['construction']);tampered['u_w_m2k']=.2
    with pytest.raises(ValueError):
        Assessment.model_validate({**cfg.model_dump(mode='json'),
            'constructions':{**cfg.model_dump(mode='json')['constructions'],'wall':tampered}})


def test_prepared_window_saves_through_the_real_source_gate_for_every_opening():
    doc=supplied(demo_document('SYNTHETIC complete prepared window group'))
    r=with_window(request())
    r['opening_ids']=[o.id for room in doc.rooms for o in room.openings]
    r['source']['calculation']['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    r['source']['calculation']['solar_factor_definition']='already_angle_corrected'
    r['existing_input_entry']=penb.input_map(doc)['openings']
    prepared=p.prepare(r)
    new=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[prepared['input_entry']]))
    cfg=w.configuration(new)
    assert cfg.constructions['window'].glazing_optics is not None
    assert cfg.constructions['window'].u_w_m2k==prepared['construction']['u_w_m2k']


def test_attic_ceiling_uses_the_native_source_kind_and_preserves_its_calculation_kind():
    r=request();r.update(id='attic-ceiling',kind='attic-ceiling')
    prepared=p.prepare(r)
    assert prepared['source_fact']['kind']=='ceiling'
    assert prepared['construction']['kind']=='attic-ceiling'


@pytest.mark.parametrize('mutation',[
    lambda r:r['capacity'].update(value_j_m2k=None),
    lambda r:r.update(zone_ids=[]),
    lambda r:r.update(opening_ids=['unexpected']),
    lambda r:r['capacity'].update(mass_class=None),
    lambda r:r.update(window_application=dict(source_basis=BASIS,declaration='installed_inclination',tilt_deg=90)),
    lambda r:r['source']['assembly']['corrections'][0].update(status='unknown'),
])
def test_incomplete_physical_scope_is_rejected_without_fallback(mutation):
    r=request();mutation(r)
    with pytest.raises(ValueError):p.prepare(r)


def test_public_API_exports_a_valid_intake_entry_and_no_live_project_mutation(tmp_path,monkeypatch):
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-construction-preparation')
    with TestClient(app,base_url='http://127.0.0.1') as client:
        r=request()
        reply=client.post('/api/penb/extended-methods/calculate',json=dict(operation='construction_prepare_input',payload=r))
        assert reply.status_code==200
        assert reply.json()==p.prepare(r)
        assert penb.Input.model_validate(reply.json()['input_entry']).key=='opaque'
