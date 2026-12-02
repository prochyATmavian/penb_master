"""Licensed-table selection checks and complete-building integration guards."""
import copy
import pytest
from fastapi.testclient import TestClient
from backend import penb_reference_values as values, penb_assessment_calc as calc
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from backend.app import app
from penb_examples import candidate

BASIS=dict(title='Synthetic geometry / explicit boundary classification',edition='2026 test',sha256='a'*64,locator='Hand declared geometry; source-checked table rows on 2026-10-19')


@pytest.mark.parametrize('element,adjacent,extra,required,recommended',[
    ('wall','outdoors',{},.30,None),
    ('roof','outdoors',{'tilt_deg':60},.24,.16),
    ('roof','outdoors',{'tilt_deg':60.0001},.30,.20),
    ('floor','outdoors',{},.24,.16),
    ('floor','ground',{},.45,.30),
    ('wall','ground',{},.45,.30),
    ('floor','ventilated_crawlspace',{},.30,.20),
    ('window','outdoors',{},1.50,1.20),
    ('window','outdoors',{'tilt_deg':0},1.50,1.20),
    ('window','outdoors',{'tilt_deg':59},1.50,1.20),
    ('window','outdoors',{'tilt_deg':60},1.50,1.20),
    ('window','outdoors',{'tilt_deg':61},1.50,1.20),
    ('window','outdoors',{'tilt_deg':120},1.50,1.20),
    ('door','outdoors',{},1.70,1.20),
    ('ceiling','unheated_attic_uninsulated_roof',{},.30,.20),
    ('wall','unheated_internal',{},.95,.60),
    ('ceiling','unheated_external',{},.30,.20),
    ('door','unheated_internal',{},3.00,2.30),
    ('window','unheated_external',{},1.70,1.20),
    ('wall','other_building',{},1.10,.70),
    ('wall','heated_space',{'design_temperature_difference_k':5},2.70,1.80),
    ('ceiling','heated_space',{'design_temperature_difference_k':5},2.20,1.50),
    ('wall','heated_space',{'design_temperature_difference_k':5.0001},1.30,.90),
    ('ceiling','heated_space',{'design_temperature_difference_k':10},1.10,.70),
])
def test_source_reviewed_table_rows_and_selection_edges(element,adjacent,extra,required,recommended):
    r=values.select(values.Selection(element=element,adjacent=adjacent,source_basis=BASIS,**extra))
    assert r['required_un20_w_m2k']==required
    assert r['recommended_u_w_m2k']==recommended
    assert r['catalogue_number']=='520674' and r['construction_only']
    assert not r['equivalent_ground_u'] and not r['can_issue']


@pytest.mark.parametrize('data',[
    dict(element='roof',adjacent='outdoors'),
    dict(element='ceiling',adjacent='heated_space'),
    dict(element='wall',adjacent='heated_space',design_temperature_difference_k=11),
    dict(element='door',adjacent='ground'),
    dict(element='window',adjacent='outdoors',tilt_deg=120.001),
    dict(element='roof',adjacent='unheated_internal'),
    dict(element='wall',adjacent='outdoors',design_temperature_difference_k=0),
])
def test_no_universal_substitute_for_unsupported_or_unknown_boundary(data):
    with pytest.raises(ValueError):values.select(values.Selection(source_basis=BASIS,**data))


def selected_fixture():
    doc=demo_document('source-checked-reference')
    cfg=candidate(doc);compiled=compile_project(doc,cfg)
    selections={}
    for e in compiled['reference_elements']:
        if e['boundary']=='Internal':
            data=dict(element='wall',adjacent='heated_space',design_temperature_difference_k=0)
        else:
            data=dict(element=e['element_kind'],adjacent=dict(Outdoors='outdoors',Ground='ground',Adiabatic='other_building')[e['boundary']])
            if data['element']=='roof':data['tilt_deg']=e['exact_source_tilts_deg'][0]
        selections[e['id']]=values.Selection(source_basis=BASIS,**data)
    cfg.reference_selections=selections
    return doc,cfg,compiled


def test_complete_element_mapping_uses_recommended_internal_u_and_preserves_actual():
    doc,cfg,compiled=selected_fixture()
    original=compiled['actual'].model_dump(mode='json')
    ref,limits=calc.reference(compiled,cfg)
    for p in ref.partitions:
        # Two conditioned spaces: recommended 1.8, not required 2.7 or f_R*U.
        assert p.resistance_m2k_w==pytest.approx(1/1.8-2/7.63)
    assert compiled['actual'].model_dump(mode='json')==original
    assert set(compiled['reference_value_audit'])==set(cfg.reference_selections)
    cfg.reference_selections['stale-surface']=next(iter(cfg.reference_selections.values()))
    with pytest.raises(ValueError,match='pokrýt'):compile_project(doc,cfg)


def test_wrong_geometrical_boundary_and_roof_branch_are_rejected():
    doc,cfg,compiled=selected_fixture()
    roof=next(e for e in compiled['reference_elements'] if e['element_kind']=='roof')
    cfg.reference_selections[roof['id']]=values.Selection(element='roof',adjacent='outdoors',tilt_deg=80,source_basis=BASIS)
    with pytest.raises(ValueError,match='60 stupňů'):calc.reference(compiled,cfg)
    floor=next(e for e in compiled['reference_elements'] if e['boundary']=='Ground')
    cfg.reference_selections[floor['id']]=values.Selection(element='floor',adjacent='outdoors',source_basis=BASIS)
    with pytest.raises(ValueError,match='prostředí'):calc.reference_value_audit(compiled,cfg)


def test_component_api_and_preview_catalogue_do_not_change_projects():
    from backend.penb_assessment import preview
    from backend.penb_assessment_models import PreviewRequest
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    data=dict(element='ceiling',adjacent='unheated_attic_uninsulated_roof',source_basis=BASIS)
    r=client.post('/api/penb/reference/value',json=data)
    assert r.status_code==200 and r.json()['required_un20_w_m2k']==.30
    assert 'reference_value_selection' in client.get('/api/penb/schema').json()
    doc=demo_document('reference-catalogue-preview');before=doc.model_dump(mode='json')
    p=preview(doc,PreviewRequest(revision=doc.revision,configuration=candidate(doc)))
    assert p['reference_elements'] and all(e['id'] and 'source_ids' in e for e in p['reference_elements'])
    assert doc.model_dump(mode='json')==before and not p['can_issue']
