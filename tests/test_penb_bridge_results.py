"""ISO10211 decomposition arithmetic; not the Annex C field-solver tests."""
from copy import deepcopy
import pytest
from fastapi.testclient import TestClient
from backend import penb_bridge_results as b, penb_construction_preparation as p
from backend.app import app
from test_penb_construction_boundaries import BASIS
from test_penb_construction_preparation import request


def context():
    return dict(source_basis=BASIS,dimension_system='internal',
        consistent_geometry_and_boundary_basis=BASIS,numerical_model_validation_basis=BASIS,
        environment_scope='one_declared_pair_of_environments_no_ground_interface',
        base_contributions_excluded_from_bridge=True)


def linear_input():
    return dict(**context(),method='ISO10211-linear-from-L2D',l2d_w_mk=.8,
        sections=[dict(id='wall',source_basis=BASIS,u_w_m2k=.3,section_length_m=2)])


def point_input():
    return dict(**context(),method='ISO10211-point-from-L3D',l3d_w_k=1.31,
        areas=[dict(id='wall',source_basis=BASIS,u_w_m2k=1,area_m2=1)],
        linear_contributions=[dict(id='corner',source_basis=BASIS,psi_w_mk=.1,length_m=3)],
        residual_scope='one_isolated_point_bridge_after_all_area_and_line_terms')


def test_linear_dimension_convention_changes_psi_but_preserves_total_flow():
    inside=linear_input();outside=deepcopy(inside)
    outside['dimension_system']='external';outside['sections'][0]['section_length_m']=3
    a,b_=b.linear(inside),b.linear(outside)
    assert a['psi_w_mk']==pytest.approx(.2)
    assert b_['psi_w_mk']==pytest.approx(-.1)
    assert a['reconstructed_l2d_w_mk']==pytest.approx(b_['reconstructed_l2d_w_mk'])
    assert not b_['negative_residual_clamped']


def test_point_residual_removes_both_UA_and_psi_length_once():
    r=point_input();original=deepcopy(r);result=b.point(r)
    assert result['chi_w_k']==pytest.approx(.01)
    assert result['base_conductance_w_k']==1
    assert result['line_conductance_w_k']==pytest.approx(.3)
    assert result['reconstructed_l3d_w_k']==pytest.approx(1.31)
    assert not result['numerical_field_solved_here'] and not result['supplied_numerical_model_validated_here']
    assert r==original


def test_isolated_chi_correction_reaches_actual_opaque_U_preparation():
    r=dict(source_basis=BASIS,point_result=point_input(),density_per_m2=6,
        applicability_to_the_actual_fastener_basis=BASIS,counted_in_base_model=False)
    answer=b.fastener(r)
    assert answer['delta_u_w_m2k']==pytest.approx(.06)
    assembly=request()
    assembly['source']['assembly']['corrections']=[answer['correction'] if c['kind']=='mechanical_fasteners' else c
        for c in assembly['source']['assembly']['corrections']]
    prepared=p.prepare(assembly)
    assert prepared['construction']['u_w_m2k']==pytest.approx(1/.7+.06)
    assert prepared['source_fact']['u_w_m2k']==prepared['construction']['u_w_m2k']
    r['point_result']['l3d_w_k']=1.2
    with pytest.raises(ValueError,match='záporný'):b.fastener(r)
    r['counted_in_base_model']=True
    with pytest.raises(ValueError):b.fastener(r)


@pytest.mark.parametrize('change',[
    lambda r:r.update(environment_scope='ground'),
    lambda r:r.pop('numerical_model_validation_basis'),
    lambda r:r.update(base_contributions_excluded_from_bridge=False),
    lambda r:r['areas'].append(deepcopy(r['areas'][0])),
    lambda r:r.update(residual_scope='sum_of_unknown_multiple_point_bridges'),
])
def test_unsupported_or_incomplete_interpretations_are_not_accepted(change):
    r=point_input();change(r)
    with pytest.raises(ValueError):b.point(r)


def test_postprocessing_operators_are_available_through_typed_API(tmp_path,monkeypatch):
    from backend import store
    monkeypatch.setattr(store,'DATA',tmp_path/'isolated-bridge-result-operators')
    inputs=[('thermal_bridge_linear_iso10211',linear_input()),
        ('thermal_bridge_point_iso10211',point_input()),
        ('construction_point_fastener_iso10211',dict(source_basis=BASIS,point_result=point_input(),
            density_per_m2=6,applicability_to_the_actual_fastener_basis=BASIS,counted_in_base_model=False))]
    with TestClient(app,base_url='http://127.0.0.1') as client:
        for name,r in inputs:
            response=client.post('/api/penb/extended-methods/calculate',json=dict(operation=name,payload=r))
            assert response.status_code==200,response.text
            assert response.json()==b.OPERATORS[name][1](r)
