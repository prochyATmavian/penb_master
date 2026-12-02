"""Ground-interface diagnostics do not promote a resistor identity to acceptance."""
import numpy as np
import pytest

from backend import epb_ground,penb_ground_allocation,penb_ground_basement
from test_penb_ground import slab,basement
from test_penb_ground_allocation import allocation


def independently_solve_resistor_chain(row,rsi):
    """Five-node steady balance assembled from individual series lengths."""
    r=row['nodal_floor_resistance_m2k_w']
    rg=row['half_metre_ground_resistance_m2k_w']
    # Soil half-cells, then construction quarter/half/quarter; virtual and
    # internal film are boundary conductances. No declared U is an operand.
    rs=[row['virtual_layer_resistance_m2k_w'],rg/2,
        rg/2+r/4,r/2,r/4,rsi]
    conduct=1/np.array(rs)
    matrix=np.zeros((5,5));rhs=np.zeros(5)
    matrix[0,0]+=conduct[0];rhs[0]+=conduct[0]*10
    matrix[-1,-1]+=conduct[-1];rhs[-1]+=conduct[-1]*20
    for i,g in enumerate(conduct[1:-1]):
        matrix[i,i]+=g;matrix[i+1,i+1]+=g
        matrix[i,i+1]-=g;matrix[i+1,i]-=g
    nodes=np.linalg.solve(matrix,rhs)
    return conduct[0]*(nodes[0]-10)/10


def test_whole_slab_audit_matches_independent_nodal_elimination_but_stays_unaccepted():
    c=slab(perimeter_bridge_w_mk=0)
    row=epb_ground.calculate(c);audit=row['hourly_resistance_audit']
    independent=independently_solve_resistor_chain(row,c.interior_surface_resistance_m2k_w)
    assert audit['actual_series_u_w_m2k']==pytest.approx(independent,abs=1e-10)
    assert independent==pytest.approx(row['u_ground_w_m2k'],abs=1e-10)
    assert not audit['normative_mapping_verified']
    literal=audit['literal_effective_R_with_unchanged_F1']
    assert literal['series_u_w_m2k']<independent
    assert literal['extra_series_resistance_m2k_w']==pytest.approx(
        row['half_metre_ground_resistance_m2k_w']+row['virtual_layer_resistance_m2k_w'])
    assert not literal['used_as_solver_operand'] and not literal['accepted_normative_method']


def test_basement_audit_distinguishes_aggregate_and_approximate_component_areas():
    c=basement(perimeter_bridge_w_mk=0)
    aggregate=penb_ground_basement.calculate(c)
    elements=[penb_ground_basement.element(c,role) for role in ['floor','wall']]
    total=0
    for role,row in zip(['floor','wall'],elements):
        ri=penb_ground_basement.interior_resistance(c,role,hourly=True)
        independent=independently_solve_resistor_chain(row,ri)
        total+=row['area_m2']*independent
        assert row['hourly_resistance_audit']['actual_series_u_w_m2k']==pytest.approx(independent,abs=1e-10)
        assert not row['component_split_normative_mapping_verified']
        assert row['whole_basement_effective_u_area_m2']==c.area_m2+c.exposed_perimeter_m*c.basement_depth_m
        assert row['whole_basement_effective_u_w_m2k']==aggregate['heated_effective_u_w_m2k']
    assert total==pytest.approx(aggregate['heated_steady_coefficient_w_k'],abs=1e-10)
    # Applying the aggregate U to the floor area alone loses a real area term.
    assert c.area_m2*aggregate['heated_effective_u_w_m2k']<total


def test_room_allocation_audits_keep_one_whole_physical_slab_and_preserve_total_h():
    c=allocation();result=penb_ground_allocation.calculate(c)
    independent_total=sum(row['area_m2']*independently_solve_resistor_chain(
        row,c.slab.interior_surface_resistance_m2k_w) for row in result['rooms'].values())
    assert independent_total==pytest.approx(result['whole_slab']['steady_coefficient_w_k'],abs=1e-10)
    for row in result['rooms'].values():
        audit=row['hourly_resistance_audit']
        assert audit['u_scope']=='annex_E_allocated_room_of_one_uniform_slab'
        assert not audit['normative_mapping_verified']


def test_separate_hourly_film_is_used_once_in_diagnostic_and_actual_series_path():
    c=slab(perimeter_bridge_w_mk=0,hourly_interior_surface_resistance_m2k_w=1/5.83)
    row=epb_ground.calculate(c);a=row['hourly_resistance_audit']
    assert a['eq20_F1_interior_surface_resistance_m2k_w']==.17
    assert a['hourly_solver_interior_surface_resistance_m2k_w']==1/5.83
    assert independently_solve_resistor_chain(row,.17)==pytest.approx(row['u_ground_w_m2k'],abs=1e-10)
    expected_actual=1/(1/row['u_ground_w_m2k']+1/5.83-.17)
    assert independently_solve_resistor_chain(row,1/5.83)==pytest.approx(expected_actual,abs=1e-10)
    assert a['actual_series_u_w_m2k']==pytest.approx(expected_actual,abs=1e-10)
    assert row['surface_resistance_audit']['equivalent_thickness_rsi_m2k_w']==.17


def test_negative_virtual_layer_is_not_repaired_by_the_diagnostic():
    c=basement(perimeter_bridge_w_mk=0,wall_thickness_m=0,
        floor_resistance_m2k_w=.001,wall_resistance_m2k_w=.1,
        basement_depth_m=0.01,area_m2=1,exposed_perimeter_m=100,
        ground_conductivity_w_mk=.1,periodic_penetration_depth_m=None)
    with pytest.raises(ValueError,match='virtuální'):
        penb_ground_basement.element(c,'floor')
