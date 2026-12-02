"""Current ISO 6946 Annex E against independent area integration and API use."""
import copy,math
import pytest
from scipy.integrate import quad,dblquad
from fastapi.testclient import TestClient
from backend import penb_tapered as t,penb_constructions as c
from backend.penb_assessment_models import Construction
from backend.app import app

BASIS=dict(title='Authored geometry and design conductivity for integration test',edition='2026',sha256='a'*64,locator='Synthetic geometry, not a published PENB')


def layer(geometry):
    return t.Tapered(method='iso6946_2017_annex_e',id='taper',name='Explicit tapered solid insulation',
        design_conductivity_w_mk=.04,source_basis=BASIS,geometry_basis=BASIS,
        parts=[dict(id='part',geometry=geometry)])


@pytest.mark.parametrize('ds,clause',[
    ([0,.1],'E.1'),([.1,.1],'uniform_limit'),([0,0,.1],'E.2'),
    ([0,.1,.1],'E.3'),([0,.04,.1],'E.4'),([.1,.14,.2],'E.4'),
    ([.1,.1+1e-12,.1+2e-12],'E.4'),
])
def test_all_annex_e_shapes_match_independent_geometrical_integration(ds,clause):
    base=2.15;lam=.04
    if len(ds)==2:
        geometry=dict(shape='rectangle',length_along_fall_m=10,width_m=6,thickness_start_m=ds[0],thickness_end_m=ds[1])
        expected=quad(lambda x:1/(base+(ds[0]+(ds[1]-ds[0])*x)/lam),0,1,epsabs=1e-12)[0]
    else:
        geometry=dict(shape='triangle',vertices_m=[(0,0,ds[0]),(10,0,ds[1]),(0,10,ds[2])])
        expected=2*dblquad(lambda y,x:1/(base+(ds[0]+(ds[1]-ds[0])*x+(ds[2]-ds[0])*y)/lam),0,1,lambda x:0,lambda x:1-x,epsabs=1e-12,epsrel=1e-12)[0]
    r=t.calculate(layer(geometry),base)
    assert r['parts'][0]['clause']==clause
    assert r['uncorrected_u_w_m2k']==pytest.approx(expected,rel=1e-11)
    assert r['films_counted_once'] and not r['average_thickness_substituted'] and not r['can_issue']


def test_area_weighting_and_subdivision_preserve_same_roof():
    c=layer(dict(shape='rectangle',length_along_fall_m=10,width_m=6,thickness_start_m=.1,thickness_end_m=.2))
    single=t.calculate(c,2)
    raw=c.model_dump(mode='json')
    raw['parts']=[dict(id='left',geometry=dict(shape='triangle',vertices_m=[(0,0,.1),(10,0,.2),(0,6,.1)])),
        dict(id='right',geometry=dict(shape='triangle',vertices_m=[(10,0,.2),(10,6,.2),(0,6,.1)]))]
    split=t.calculate(t.Tapered.model_validate(raw),2)
    assert single['area_m2']==split['area_m2']==60
    assert split['uncorrected_u_w_m2k']==pytest.approx(single['uncorrected_u_w_m2k'],abs=1e-13)
    assert single['uncorrected_u_w_m2k']>single['parts'][0]['average_thickness_shortcut_u_w_m2k']


@pytest.mark.parametrize('geometry',[
    dict(shape='rectangle',length_along_fall_m=1,width_m=5,thickness_start_m=0,thickness_end_m=.05001),
    dict(shape='triangle',vertices_m=[(0,0,0),(1,0,.04),(0,1,.04)]),
    dict(shape='triangle',vertices_m=[(0,0,0),(1,1,.01),(2,2,.02)]),
    dict(shape='triangle',vertices_m=[(0,0,-.01),(1,0,0),(0,1,0)]),
])
def test_inapplicable_slope_and_invalid_geometry_are_rejected(geometry):
    with pytest.raises(ValueError):layer(geometry)


def assembly():
    return dict(name='Synthetic roof with explicit tapered insulation',scope='opaque_plane_air_to_air',
        source_basis=BASIS,input_status='documented',layout_note='Base excludes the separate tapered insulation.',
        surface_resistance_inside_m2k_w=.1,surface_resistance_outside_m2k_w=.04,surface_resistance_basis=BASIS,
        layers=[dict(id='deck',name='Base deck',thickness_m=.2)],
        sections=[dict(id='base',area_fraction=1,materials=dict(deck=dict(name='Deck',kind='solid_nonmetal',conductivity_w_mk=.1,basis=BASIS)))],
        tapered_layer=layer(dict(shape='rectangle',length_along_fall_m=10,width_m=6,thickness_start_m=.1,thickness_end_m=.2)).model_dump(mode='json'),
        corrections=[dict(kind=k,status='not_applicable',note='Explicit synthetic absence, not a guessed building input.') for k in ['air_voids','mechanical_fasteners','inverted_roof']],correction_policy='apply_all')


def test_existing_api_and_whole_building_construction_use_tapered_result():
    raw=assembly();before=copy.deepcopy(raw)
    r=TestClient(app,base_url='http://127.0.0.1:8765').post('/api/penb/construction',json=raw)
    assert r.status_code==200,r.text
    result=r.json();expected=math.log((2.14+.2/.04)/(2.14+.1/.04))/(.1/.04)
    assert result['corrected_u_w_m2k']==pytest.approx(expected,abs=1e-13)
    assert result['lower_resistance_m2k_w']<=result['total_resistance_m2k_w']<=result['upper_resistance_m2k_w']
    assert Construction(assembly=raw,capacity_j_m2k=110000).u_w_m2k==pytest.approx(expected)
    assert raw==before and not result['can_issue']
    raw['corrections'][0]['status']='unknown'
    assert c.calculate(c.Assembly.model_validate(raw))['corrected_u_w_m2k'] is None


def test_taper_is_not_counted_twice_or_used_with_wrong_correction_denominator():
    raw=assembly();raw['tapered_layer']['id']='deck'
    with pytest.raises(ValueError,match='zároveň'):c.Assembly.model_validate(raw)
    raw=assembly();raw['corrections'][0].update(status='calculated',basis=BASIS,
        calculation=dict(method='air_voids_f2',installation_level=1,insulation_layer_id='deck',homogeneous_reference_section_id='base'))
    with pytest.raises(ValueError,match='samostatné doložené'):c.Assembly.model_validate(raw)
