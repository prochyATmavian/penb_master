"""Reviewed bounded ISO slab rules and independent conservation identities."""
from math import sqrt,pi,fsum
import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend.epb_ground import ISOSlab,calculate


def slab(**changes):
    values=dict(method='ISO-13370:2017-slab-no-edge-insulation',
        source_basis=dict(title='Synthetic uniform slab; explicit geometry and soil',edition='independent component checks',sha256='a'*64,locator='A100 P40 R4 lambda2 rhoC2e6'),
        area_m2=100,exposed_perimeter_m=40,wall_thickness_m=.4,floor_resistance_m2k_w=4,
        ground_conductivity_w_mk=2,ground_volumetric_capacity_j_m3k=2e6,
        interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
        perimeter_bridge_w_mk=.05,internal_mean_c=20,internal_amplitude_k=0,
        external_mean_c=10,external_amplitude_k=10,minimum_temperature_month=1)
    return ISOSlab.model_validate({**values,**changes})


def test_equivalent_thickness_and_independent_insulated_series_resistances():
    s=slab();r=calculate(s)
    assert s.periodic_penetration_depth_m==pytest.approx(sqrt(31.5/pi))
    assert r['equivalent_thickness_m']==pytest.approx(.4+2*(.17+4+.04))
    # Independent series expression ISO 13370 eq.(6), without reusing eq.(5).
    u=1/(.17+4+.04+.4/2+.457*5/2)
    assert r['u_ground_w_m2k']==pytest.approx(u)
    assert r['virtual_layer_resistance_m2k_w']+4+.25+.17==pytest.approx(1/u)
    assert r['nodal_floor_resistance_m2k_w']==4
    assert sum(m['heat_flow_w'] for m in r['monthly'])/12==pytest.approx((100*u+40*.05)*10)
    for m in r['monthly']:
        distributed=(20-m['virtual_temperature_c'])*100*u
        assert distributed+40*.05*10==pytest.approx(m['heat_flow_w'])
    assert not r['can_issue'] and not r['full_czech_penb_validated']


@pytest.mark.parametrize('changes',[
    dict(thickness_internal_resistance_m2k_w=0),dict(periodic_penetration_depth_m=2),
    dict(internal_lead_months=1),dict(external_lag_months=2),dict(edge_insulation_m=1)])
def test_inconsistent_or_unsupported_branches_are_rejected(changes):
    with pytest.raises(ValueError):slab(**changes)


def test_local_api_exposes_source_bound_component_schema_without_claiming_penb():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    assert 'normative_ground_slab' in client.get('/api/penb/schema').json()
    r=client.post('/api/penb/ground/slab',json=slab().model_dump(mode='json'))
    assert r.status_code==200,r.text
    assert r.json()['method']=='ISO-13370:2017-slab-no-edge-insulation'
    assert r.json()['reviewed_clause_scope'] and not r.json()['can_issue']


def basement(**changes):
    from backend.penb_ground_basement import Basement
    raw=slab().model_dump();raw.update(method='ISO-13370:2017-basement',basement_depth_m=2,
        wall_resistance_m2k_w=1,wall_interior_surface_resistance_m2k_w=.13,
        wall_exterior_surface_resistance_m2k_w=.04,operation='heated')
    return Basement.model_validate({**raw,**changes})


def unheated(**changes):
    return basement(operation='unheated',ceiling_u_w_m2k=.3,above_ground_wall_height_m=.5,
        above_ground_wall_u_w_m2k=1,basement_volume_m3=250,basement_air_changes_h=.3,
        ventilation_air_capacity_wh_m3k=.3364511111111111,**changes)


@pytest.mark.parametrize('resistance',[.1,4,10])
def test_zero_depth_heated_basement_reduces_to_independently_tested_whole_slab(resistance):
    from backend.penb_ground_basement import calculate as bc
    s=calculate(slab(floor_resistance_m2k_w=resistance))
    b=bc(basement(basement_depth_m=0,floor_resistance_m2k_w=resistance))
    assert b['basement_floor_u_w_m2k']==pytest.approx(s['u_ground_w_m2k'],abs=1e-13)
    assert b['steady_coefficient_w_k']==pytest.approx(s['steady_coefficient_w_k'],abs=1e-12)
    assert b['internal_periodic_coefficient_w_k']==pytest.approx(s['internal_periodic_coefficient_w_k'])
    assert b['external_periodic_coefficient_w_k']==pytest.approx(s['external_periodic_coefficient_w_k'])
    assert [m['heat_flow_w'] for m in b['monthly']]==pytest.approx([m['heat_flow_w'] for m in s['monthly']],abs=1e-10)


def test_unheated_basement_is_two_independently_balanced_series_paths_and_partial_is_area_weighted():
    from backend.penb_ground_basement import calculate as bc,Basement
    c=unheated();u=bc(c);p=u['unheated_series_path']
    # Solve the two-node steady heat balance, independently of the U formula.
    ti,te=20.,10.;tb=(ti*p['ceiling_w_k']+te*p['outside_total_w_k'])/(p['ceiling_w_k']+p['outside_total_w_k'])
    qin=p['ceiling_w_k']*(ti-tb)
    assert qin==pytest.approx(p['outside_total_w_k']*(tb-te))
    assert qin+c.exposed_perimeter_m*c.perimeter_bridge_w_mk*(ti-te)==pytest.approx(u['steady_coefficient_w_k']*(ti-te))
    raw=c.model_dump();raw.update(operation='partly_heated',heated_floor_fraction=.3)
    mixed=bc(Basement.model_validate(raw));h=bc(basement())
    for n in range(12):
        assert mixed['monthly'][n]['heat_flow_w']==pytest.approx(.3*h['monthly'][n]['heat_flow_w']+.7*u['monthly'][n]['heat_flow_w'])
    assert fsum(m['heat_flow_w'] for m in mixed['monthly'])/12==pytest.approx(mixed['steady_coefficient_w_k']*10)
    assert mixed['monthly_periodic_available'] and not mixed['can_issue']


def test_basement_wall_floor_substitution_is_local_and_a_different_wall_changes_the_combined_result():
    from backend.penb_ground_basement import calculate as bc
    c=basement();r=bc(c)
    assert r['equivalent_wall_thickness_m']<r['equivalent_floor_thickness_m']
    assert r['wall_formula_floor_thickness_m']==r['equivalent_wall_thickness_m']
    changed=bc(basement(wall_resistance_m2k_w=10))
    assert changed['basement_floor_u_w_m2k']==r['basement_floor_u_w_m2k']
    assert changed['basement_wall_u_w_m2k']<r['basement_wall_u_w_m2k']
    assert changed['steady_coefficient_w_k']<r['steady_coefficient_w_k']


def test_basement_api_requires_operating_data_and_keeps_separate_heated_and_unheated_coefficients():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    assert 'normative_ground_basement' in client.get('/api/penb/schema').json()
    response=client.post('/api/penb/ground/basement',json=unheated().model_dump(mode='json'))
    assert response.status_code==200,response.text
    result=response.json()
    assert result['unheated_internal_periodic_coefficient_w_k']!=result['heated_internal_periodic_coefficient_w_k']
    assert not result['independent_full_case_validated'] and not result['can_issue']
    raw=unheated().model_dump();raw.pop('basement_air_changes_h')
    assert client.post('/api/penb/ground/basement',json=raw).status_code==422


def apply_test_slab(doc):
    """Synthetic independent 6x7 m whole slab; no user building defaults."""
    from test_penb_workflow import replace
    g=slab(area_m2=42,exposed_perimeter_m=26,perimeter_bridge_w_mk=0,
        interior_surface_resistance_m2k_w=1/5.83,floor_resistance_m2k_w=2-1/5.83-.04,
        source_basis=dict(title='SYNTHETIC whole 6 x 7 m slab; explicit test inputs',edition='Independent workflow fixture, not a real building',
            sha256='a'*64,locator='A42 m2; P26 m; Ufloor0.5 W/m2K; Rsi1/5.83; Rse0.04; soil lambda2 rhoC2e6; synthetic annual Ti20 Te10 amplitude10 K'))
    def bind(row):
        row['value']['calculation']['ground_slabs']={'living':g.model_dump(mode='json')}
        for k in ['soil_conductivity_w_mk','soil_volumetric_capacity_j_m3k','ground_effective_depth_m']:
            row['value']['calculation'].pop(k,None)
    return replace(doc,'boundaries',bind)


def test_project_slab_uses_floor_layers_once_and_reference_recalculates_ground_instead_of_reusing_actual():
    from backend.models import demo_document
    from test_penb_workflow import supplied,replace
    from backend import penb_workflow,penb_assessment_calc
    from backend.penb_project_adapter import compile_project
    d=demo_document('whole-slab');d.rooms=d.rooms[:1];d=apply_test_slab(supplied(d))
    cfg=penb_workflow.configuration(d);compiled=compile_project(d,cfg)
    assert compiled['ground_model']['method']=='ISO-13370:2017-slab-no-edge-insulation'
    z=compiled['actual'].zones[0];s=next(s for s in z.surfaces if s.boundary=='ground');g=calculate(z.ground)
    r=s.resistance_m2k_w;rg=g['half_metre_ground_resistance_m2k_w']
    total=1/(s.hci_w_m2k+s.hri_w_m2k)+rg+r+g['virtual_layer_resistance_m2k_w']
    assert total==pytest.approx(1/g['u_ground_w_m2k'],abs=1e-12)
    reference,_=penb_assessment_calc.reference(compiled,cfg)
    assert reference.zones[0].ground.floor_resistance_m2k_w!=z.ground.floor_resistance_m2k_w
    assessed=penb_assessment_calc.envelope_indicator(compiled,compiled['actual'])
    ground=next(e for e in assessed['elements'] if e['boundary']=='Ground')
    assert ground['u_assessed_w_m2k']==g['u_ground_w_m2k'] and ground['reduction_b']==1
    d=replace(d,'boundaries',lambda row:row['value']['calculation']['ground_slabs']['living'].update(area_m2=41))
    with pytest.raises(ValueError,match='plocha celé desky'):compile_project(d,penb_workflow.configuration(d))


def test_seven_independent_public_bba_wall_targets_preserve_the_unrounded_difference():
    from backend.penb_validation import basement_wall_suite
    r=basement_wall_suite()
    assert r['compared_targets']==r['published_precision_matches']==7
    assert r['raw_target_exceedances']==1
    difference=next(x for x in r['checks'] if not x['unrounded_maximum_satisfied'])
    assert difference['published_maximum_target_u_w_m2k']==.17
    assert difference['calculated_u_w_m2k']>.17 and difference['calculated_rounded_to_publication']==.17
    assert not r['full_case_validated'] and not r['can_issue']
