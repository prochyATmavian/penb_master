"""Analytical controls, independent published fasteners, Czech boundaries."""
import copy,hashlib,json
from pathlib import Path
import pytest
from pydantic import ValidationError
from backend import penb_constructions as c,penb_validation
from backend.penb_assessment_models import Construction,Assessment,ZoneUse
from penb_examples import candidate
from backend.models import demo_document

BASIS=dict(title='Independent analytical control specified in test source',edition='2026-10-18',sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),locator='Manually selected R1=4, other R=.8, films=.2; not a building or published material property.')


def base():
    return dict(name='Analytical control',scope='opaque_plane_air_to_air',source_basis=BASIS,input_status='assumed',layout_note='One explicit homogeneous path; independently chosen rational resistances.',
        surface_resistance_inside_m2k_w=.1,surface_resistance_outside_m2k_w=.1,surface_resistance_basis=BASIS,
        layers=[dict(id='insulation',name='Insulation',thickness_m=.16),dict(id='backing',name='Backing')],
        sections=[dict(id='uniform',area_fraction=1,materials=dict(insulation=dict(name='Control insulation',kind='solid_nonmetal',conductivity_w_mk=.04,basis=BASIS),backing=dict(name='Control resistance',kind='declared_resistance',resistance_m2k_w=.8,basis=BASIS)))],
        corrections=[dict(kind=k,status='not_applicable',note='Explicit analytical boundary of the test.') for k in ['air_voids','mechanical_fasteners','inverted_roof']],correction_policy='apply_all')


def put(v,kind,calculation):
    next(x for x in v['corrections'] if x['kind']==kind).update(status='calculated',basis=BASIS,calculation=calculation)


def result(v):return c.calculate(c.Assembly.model_validate(v))


def fastener():
    return dict(method='fasteners_full_f3_2',penetration='full_perpendicular',insulation_layer_id='insulation',homogeneous_reference_section_id='uniform',conductivity_w_mk=50,cross_section_m2=.00001,density_per_m2=5,counted_in_base_model=False,both_ends_touch_metal_cladding=False,only_crosses_unfilled_cavity=False)


def inverted():
    return dict(method='inverted_xps_f4',insulation_material='XPS',season='heating',insulation_layer_id='insulation',rainfall_mm_day=2,rainfall_basis=BASIS,water_factor_w_day_m2k_mm=.04,water_factor_basis=BASIS)


@pytest.mark.parametrize('level,expected',[(0,0),(1,.0064),(2,.0256)])
def test_air_void_levels_with_independent_rational_network(level,expected):
    v=base();put(v,'air_voids',dict(method='air_voids_f2',installation_level=level,insulation_layer_id='insulation',homogeneous_reference_section_id='uniform'))
    r=result(v);assert r['calculated_correction_sum_w_m2k']==pytest.approx(expected,abs=1e-14)
    assert r['corrected_u_w_m2k']==pytest.approx(.2+expected,abs=1e-14)
    assert r['correction_calculations'][0]['reference_resistance_m2k_w']==5
    assert not r['can_issue']


def test_correction_reference_path_is_not_the_combined_mean_resistance():
    v=base();v['sections'][0]['area_fraction']=.5
    other=copy.deepcopy(v['sections'][0]);other.update(id='bridge',area_fraction=.5);other['materials']['insulation']['conductivity_w_mk']=.16
    v['sections'].append(other)
    put(v,'air_voids',dict(method='air_voids_f2',installation_level=1,insulation_layer_id='insulation',homogeneous_reference_section_id='uniform'))
    r=result(v);assert r['total_resistance_m2k_w']<3
    assert r['calculated_correction_sum_w_m2k']==pytest.approx(.0064)


def test_point_and_full_through_fasteners_units_and_no_double_counting():
    v=base();put(v,'mechanical_fasteners',dict(method='fasteners_point_f3_1',density_per_m2=5,point_transmittance_w_k=.002,counted_in_base_model=False))
    assert result(v)['calculated_correction_sum_w_m2k']==pytest.approx(.01)
    v=base();put(v,'mechanical_fasteners',fastener())
    # 0.8 * 50 * 0.00001 * 5 / 0.16 * (4/5)^2 = 0.008.
    assert result(v)['calculated_correction_sum_w_m2k']==pytest.approx(.008,abs=1e-14)
    v['corrections'][1]['calculation']['counted_in_base_model']=True
    with pytest.raises(ValidationError):result(v)


@pytest.mark.parametrize('case',['cavity','low_lambda'])
def test_explicit_fastener_exclusions(case):
    v=base();p=fastener()
    if case=='cavity':p['only_crosses_unfilled_cavity']=True
    else:p['conductivity_w_mk']=.5
    put(v,'mechanical_fasteners',p)
    assert result(v)['calculated_correction_sum_w_m2k']==0


@pytest.mark.parametrize('case',['both_metal','recessed','missing_thickness','missing_path','missing_layer','method_kind'])
def test_unsupported_fasteners_and_bad_references_do_not_fall_back(case):
    v=base();p=fastener()
    if case=='both_metal':p['both_ends_touch_metal_cladding']=True
    elif case=='recessed':p['penetration']='recessed'
    elif case=='missing_thickness':v['layers'][0].pop('thickness_m');v['sections'][0]['materials']['insulation'].pop('conductivity_w_mk');v['sections'][0]['materials']['insulation']['resistance_m2k_w']=4
    elif case=='missing_path':p['homogeneous_reference_section_id']='missing'
    elif case=='missing_layer':p['insulation_layer_id']='missing'
    put(v,'air_voids' if case=='method_kind' else 'mechanical_fasteners',p)
    with pytest.raises(ValueError):result(v)


def test_inverted_roof_requires_local_rain_and_heating_xps_and_has_no_weather_default():
    v=base();put(v,'inverted_roof',inverted());r=result(v)
    assert r['calculated_correction_sum_w_m2k']==pytest.approx(.0512,abs=1e-14)
    assert r['corrected_u_w_m2k']==pytest.approx(.2512,abs=1e-14)
    for field in ['rainfall_basis','rainfall_mm_day','water_factor_basis']:
        bad=copy.deepcopy(v);bad['corrections'][2]['calculation'].pop(field)
        with pytest.raises(ValidationError):result(bad)
    for field,value in [('insulation_material','EPS'),('season','cooling'),('water_factor_w_day_m2k_mm',.05)]:
        bad=copy.deepcopy(v);bad['corrections'][2]['calculation'][field]=value
        with pytest.raises(ValidationError):result(bad)
    cfg=candidate(demo_document('season-control'));cfg.constructions['roof']=Construction(assembly=v,capacity_j_m2k=20000)
    cfg.zones={'control':ZoneUse(profile_id='Obyt2',cooling_enabled=True)}
    with pytest.raises(ValidationError,match='otopnou sezónu'):Assessment.model_validate(cfg.model_dump(mode='json'))


def test_inverted_xps_layer_must_be_homogeneous():
    v=base();v['sections'][0]['area_fraction']=.5;other=copy.deepcopy(v['sections'][0]);other.update(id='other',area_fraction=.5);other['materials']['insulation']['conductivity_w_mk']=.08;v['sections'].append(other)
    put(v,'inverted_roof',inverted())
    with pytest.raises(ValueError,match='homogenní'):result(v)


@pytest.mark.parametrize('direction,ri',[('upward',.1),('horizontal',.13),('downward',.17)])
@pytest.mark.parametrize('boundary',['outside_air','well_ventilated_cavity','inside_or_unheated'])
def test_conventional_films_respect_boundary_and_heat_flow(direction,ri,boundary):
    v=base();v.update(surface_boundary=boundary,heat_flow=direction,surface_resistance_inside_m2k_w=ri,surface_resistance_outside_m2k_w=.04 if boundary=='outside_air' else ri,layers_outside_ventilation_excluded=True if boundary=='well_ventilated_cavity' else None)
    r=result(v);assert r['surface_convention_checked'] and r['surface_boundary']==boundary
    bad=copy.deepcopy(v);bad['surface_resistance_outside_m2k_w']=.07
    with pytest.raises(ValidationError,match='Povrchové odpory'):result(bad)
    if boundary=='well_ventilated_cavity':
        bad=copy.deepcopy(v);bad['layers_outside_ventilation_excluded']=False
        with pytest.raises(ValidationError,match='vyloučení'):result(bad)


def test_czech_requirement_limit_is_stricter_than_general_iso_limit():
    v=base();v['layers']=[dict(id='one',name='One'),dict(id='two',name='Two')]
    def mat(r):return dict(name='Analytical resistance',kind='declared_resistance',resistance_m2k_w=r,basis=BASIS)
    v['sections']=[dict(id='one',area_fraction=.5,materials=dict(one=mat(3),two=mat(1))),dict(id='two',area_fraction=.5,materials=dict(one=mat(1),two=mat(3)))]
    r=result(v);assert r['upper_lower_ratio']==pytest.approx(1.3125) and not r['czech_requirement_method_applicable']
    with pytest.raises(ValidationError,match='1,25'):Construction(assembly=v,capacity_j_m2k=20000)
    v['surface_resistance_inside_m2k_w']=.5;v['surface_resistance_outside_m2k_w']=.5
    assert result(v)['upper_lower_ratio']==1.25 and result(v)['czech_requirement_method_applicable']


@pytest.mark.parametrize('policy',['omit_when_below_three_percent','omit_when_not_exceeding_three_percent'])
def test_exact_three_percent_is_included_without_prerounding_base_u(policy):
    v=base();v['correction_policy']=policy;v['corrections'][1].update(status='calculated',basis=BASIS,delta_u_w_m2k=.006)
    assert result(v)['applied_correction_w_m2k']==.006
    v['corrections'][1]['delta_u_w_m2k']=.005999999
    assert result(v)['applied_correction_w_m2k']==0


@pytest.mark.parametrize('n,expected',[(.199,'0.20'),(.999,'1.0'),(.009999,'0.010'),(1.234,'1.2')])
def test_reported_significant_digits_do_not_round_internal_calculation(n,expected):
    assert c.significant(n)==expected
    r=result(base());assert r['reported']['u_w_m2k_two_significant_digits']=='0.20'
    assert r['total_resistance_m2k_w']==5


def test_published_fastener_values_and_source_rounding_discrepancy_remain_visible():
    fixtures=json.loads((Path(__file__).resolve().parents[1]/'validation/penb/constructions/corrections-cases.json').read_text())
    rows={f['id']:penb_validation.construction_case(f) for f in fixtures}
    galvanised=rows['ISO6946-TGD2022-A1-calculated-galvanised'];assert galvanised['status']=='pass'
    stainless=rows['ISO6946-TGD2022-A1-calculated-stainless']
    assert stainless['status']=='fail' and stainless['checks'][0]['status']=='pass' and stainless['checks'][1]['status']=='fail'
    assert stainless['reason'] and not stainless['full_case_validated']


def test_api_computes_correction_parameters_and_identifies_both_source_modules(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import app
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.DATA.mkdir();store.init()
    v=base();put(v,'mechanical_fasteners',fastener())
    with TestClient(app,base_url='http://127.0.0.1') as client:
        r=client.post('/api/penb/construction',json=v);assert r.status_code==200,r.text
        data=r.json();assert data['calculated_correction_sum_w_m2k']==pytest.approx(.008)
        assert set(data['source_hashes'])=={'penb_constructions.py','penb_construction_corrections.py','penb_tapered.py'}
        v['corrections'][1]['calculation']['both_ends_touch_metal_cladding']=True
        assert client.post('/api/penb/construction',json=v).status_code==422
