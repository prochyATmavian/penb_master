"""Independent published examples, unsupported cases and real configuration use."""
import json
from pathlib import Path
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
from backend import penb_constructions as c,penb_validation,store
from backend.penb_assessment_models import Construction,Assessment
from penb_examples import candidate
from backend.models import demo_document
from backend.app import app

FIXTURES=Path(__file__).resolve().parents[1]/'validation/penb/constructions/cases.json'


def fixture(index=2):return json.loads(FIXTURES.read_text())[index]['input']


@pytest.mark.parametrize('index',[0,1,2])
def test_published_government_outputs_match_without_fitted_expected_values(index):
    f=json.loads(FIXTURES.read_text())[index]
    result=penb_validation.construction_case(f)
    assert result['status']=='pass' and not result['full_case_validated']
    assert all(v['status']=='pass' for v in result['checks'])
    result=c.calculate(c.Assembly.model_validate(f['input']))
    assert result['lower_resistance_m2k_w']<=result['total_resistance_m2k_w']<=result['upper_resistance_m2k_w']
    assert not result['can_issue'] and not result['full_czech_penb_validated']


def test_lambda_conversion_and_actual_layout_are_not_independent_fraction_products():
    v=fixture();v['layers']=[dict(id='one',name='First',thickness_m=.1),dict(id='two',name='Second',thickness_m=.1)]
    basis=v['source_basis']
    def solid(name,value):return dict(name=name,kind='solid_nonmetal',conductivity_w_mk=value,basis=basis)
    wood=solid('Timber',.13);wool=solid('Wool',.04)
    v['sections']=[dict(id='wood',area_fraction=.5,materials=dict(one=wood,two=wood)),dict(id='wool',area_fraction=.5,materials=dict(one=wool,two=wool))]
    aligned=c.calculate(c.Assembly.model_validate(v))
    v['sections'][0]['materials']['two']=wool;v['sections'][1]['materials']['two']=wood
    staggered=c.calculate(c.Assembly.model_validate(v))
    # Fully staggered equal lanes each contain exactly the same series R.
    exact=.14+.1/.13+.1/.04
    assert staggered['upper_resistance_m2k_w']==pytest.approx(exact,abs=1e-12)
    assert staggered['upper_resistance_m2k_w']>aligned['upper_resistance_m2k_w']
    assert staggered['lower_resistance_m2k_w']==pytest.approx(aligned['lower_resistance_m2k_w'])
    assert staggered['input_sha256']!=aligned['input_sha256']


def test_unknown_correction_is_not_zero_and_cannot_drive_whole_building():
    v=fixture();v['corrections'][0].update(status='unknown',note='installation gaps have not been checked')
    r=c.calculate(c.Assembly.model_validate(v))
    assert r['corrected_u_w_m2k'] is None and r['applied_correction_w_m2k'] is None
    assert not r['all_corrections_resolved'] and len(r['unverified'])==1
    with pytest.raises(ValidationError,match='posouzení všech korekcí'):
        Construction(assembly=v,capacity_j_m2k=35000)


def test_correction_threshold_and_apply_all_policy_are_explicit():
    v=fixture(0)
    for row in v['corrections']:row.update(status='not_applicable')
    u=c.calculate(c.Assembly.model_validate(v))['uncorrected_u_w_m2k']
    correction=v['corrections'][1];correction.update(status='calculated',delta_u_w_m2k=.03*u,basis=v['source_basis'])
    r=c.calculate(c.Assembly.model_validate(v));assert r['applied_correction_w_m2k']==pytest.approx(.03*u)
    correction['delta_u_w_m2k']=.030001*u
    r=c.calculate(c.Assembly.model_validate(v));assert r['applied_correction_w_m2k']==pytest.approx(.030001*u)
    correction['delta_u_w_m2k']=.001;v['correction_policy']='apply_all'
    assert c.calculate(c.Assembly.model_validate(v))['corrected_u_w_m2k']==pytest.approx(u+.001)


@pytest.mark.parametrize('bad',['fraction','missing_layer','duplicate_layer','duplicate_correction','missing_thickness','both_r_lambda','zero_r','nan','ground'])
def test_invalid_or_unsupported_input_never_falls_back(bad):
    v=fixture();m=v['sections'][0]['materials']['continuous']
    if bad=='fraction':v['sections'][0]['area_fraction']=.8
    elif bad=='missing_layer':m=v['sections'][0]['materials'].pop('continuous')
    elif bad=='duplicate_layer':v['layers'][0]['id']=v['layers'][1]['id']
    elif bad=='duplicate_correction':v['corrections'][0]['kind']=v['corrections'][1]['kind']
    elif bad=='missing_thickness':m.pop('resistance_m2k_w');m.update(kind='solid_nonmetal',conductivity_w_mk=.04)
    elif bad=='both_r_lambda':m['conductivity_w_mk']=.04
    elif bad=='zero_r':m['resistance_m2k_w']=0
    elif bad=='nan':v['surface_resistance_inside_m2k_w']=float('nan')
    elif bad=='ground':v['scope']='ground'
    with pytest.raises(ValidationError):c.Assembly.model_validate(v)


def test_metal_bridges_and_excessive_bound_ratio_require_detailed_calculation():
    v=fixture();v['sections'][1]['materials']['joists']['kind']='solid_metal'
    with pytest.raises(ValueError,match='ISO 10211'):c.calculate(c.Assembly.model_validate(v))
    v=fixture();v['surface_resistance_inside_m2k_w']=.01;v['surface_resistance_outside_m2k_w']=.01
    for s in v['sections']:
        for m in s['materials'].values():m['resistance_m2k_w']=.001
    v['sections'][0]['area_fraction']=.5;v['sections'][1]['area_fraction']=.5
    v['sections'][0]['materials']['continuous']['resistance_m2k_w']=100
    v['sections'][1]['materials']['joists']['resistance_m2k_w']=100
    with pytest.raises(ValueError,match='1,5'):c.calculate(c.Assembly.model_validate(v))


def test_assembly_derived_u_is_used_and_conflicting_override_or_glazing_is_rejected():
    v=fixture();r=c.calculate(c.Assembly.model_validate(v))
    x=Construction(assembly=v,capacity_j_m2k=35000)
    assert x.u_w_m2k==r['corrected_u_w_m2k']
    with pytest.raises(ValidationError,match='neodpovídá'):Construction(assembly=v,u_w_m2k=.99,capacity_j_m2k=35000)
    cfg=candidate(demo_document('assembly-input'));cfg.constructions['window']=x
    with pytest.raises(ValidationError,match='oken a dveří'):Assessment.model_validate(cfg.model_dump(mode='json'))


def test_assumed_assembly_keeps_a_concrete_one_sentence_gap():
    from backend.penb_assessment_calc import verification_gaps
    cfg=candidate(demo_document('assembly-gap'));v=fixture();v['input_status']='mixed'
    cfg.constructions['roof']=Construction(assembly=v,capacity_j_m2k=35000)
    gaps={g['id']:g['reason'] for g in verification_gaps(cfg,{'solar':{'verification_gap':'Neověřeno, protože jde o pracovní převod.'}})}
    assert gaps['construction_inputs'].count('.')==1 and 'označené předpoklady' in gaps['construction_inputs']


def test_pure_api_schema_and_calculation_preserve_project_data(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.DATA.mkdir();store.init()
    doc=store.save(demo_document('construction-api'));before=doc.model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        schema=client.get('/api/penb/construction-schema');assert schema.status_code==200
        assert schema.json()['assembly']['properties']['sections']
        r=client.post('/api/penb/construction',json=fixture());assert r.status_code==200,r.text
        assert r.json()['corrected_u_w_m2k']==pytest.approx(.15799501901613716)
        bad=fixture();bad['sections'][0]['area_fraction']=.2
        assert client.post('/api/penb/construction',json=bad).status_code==422
    assert store.get(doc.id).model_dump_json()==before
