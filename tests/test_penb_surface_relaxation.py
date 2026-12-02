"""Strong-interaction fixed points against independent closed-form circuits.

Numeric bounds are solver accuracy, not a normative acceptance tolerance.
"""
from copy import deepcopy
import numpy as np
import pytest
from backend import penb_surface_relaxation as r,epb_building as b
from backend import penb_surface_lag as lag
from test_epb_building import BASIS,analytic_case


def control(**kwargs):
    return r.Control.model_validate(dict(method='d2_relaxed_local_surface_fixed_point',
        source_basis=BASIS,relaxation=.5,maximum_iterations=2000,
        maximum_surface_mismatch_k=1e-9,maximum_boundary_mismatch_w=1e-7,**kwargs))


def test_negative_eigenmode_cycle_relaxes_to_independent_exact_solution():
    # Undamped x[n+1]=A*x[n]+b has an exact two-cycle at eigenvalue -1.
    # The fixed point is solved independently, without an iterative oracle.
    a=np.array([[0.,-1.],[-1.,0.]])
    # Use the invariant eigenmode (1,1); eigenvalue +1 has no forcing.
    force=np.array([10.,10.]);expected=np.array([5.,5.])
    raw=np.zeros(2)
    for _ in range(8):raw=a@raw+force
    assert np.array_equal(raw,np.zeros(2))
    result,audit=r.solve([0,0],[100,100],lambda x:(a@x+force,a@x+force),control())
    assert np.max(abs(result-expected))<1e-10
    assert audit['iterations']==2 and not audit['solver_accuracy_is_normative_acceptance_tolerance']


def test_convergence_uses_unrelaxed_defect_and_rejects_false_small_step():
    c=control().model_copy(update={'relaxation':1e-12,'maximum_iterations':2})
    with pytest.raises(ArithmeticError,match='nekonvergovala'):
        r.solve([0],[1],lambda x:([10],None),c)


def test_high_conductance_requires_power_not_only_temperature_convergence():
    c=control().model_copy(update={'maximum_surface_mismatch_k':1e-5,'maximum_boundary_mismatch_w':1e-9})
    result,a=r.solve([0],[1e6],lambda x:([1e-7],x.copy()),c)
    assert a['iterations']>20 and a['maximum_boundary_mismatch_w']<=1e-9


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),-1,0,1.1])
def test_bad_numerical_relaxation_is_rejected(bad):
    raw=control().model_dump(mode='json');raw['relaxation']=bad
    with pytest.raises(ValueError):r.Control.model_validate(raw)


def test_nonfinite_states_and_incompatible_vectors_are_not_silently_accepted():
    with pytest.raises(ValueError):r.solve([0],[0],lambda x:(x,None),control())
    with pytest.raises(ArithmeticError):r.solve([0],[1],lambda x:([float('nan')],None),control())


def stabilized(case):
    raw=case.model_dump(mode='json');raw['partition_coupling']=lag.METHOD
    raw['surface_boundary_iteration']=control().model_dump(mode='json')
    return b.Building.model_validate(raw)


def test_stabilized_main_branch_matches_independent_two_room_steady_circuit():
    c=stabilized(analytic_case());before=c.model_dump_json()
    result=b.calculate(c,include_hourly=True)
    for row in result['hourly']:
        assert row['zones']['Z1']['power_w']==pytest.approx(220,abs=2e-7)
        assert row['zones']['Z2']['power_w']==pytest.approx(140,abs=2e-7)
    assert result['annual_heating_need_kwh']==pytest.approx(360*8.760,abs=2e-6)
    assert c.model_dump_json()==before
    assert result['maximum_local_zone_balance_error_w']<1e-7
    audit=result['coupling_audit']
    assert audit['strong_interaction_relaxation_implemented']
    assert audit['maximum_surface_iterations']>1
    assert audit['maximum_boundary_mismatch_w']<=1e-7
    assert not audit['simultaneous_physical_equations_closed']
    assert not audit['annex_d_previous_hour_boundary_implemented']
    assert 'previous_neighbour_surface_c' not in result['partition_hourly'][0][0]['copies'][0]
    assert 'iterated_neighbour_surface_c' in result['partition_hourly'][0][0]['copies'][0]
    assert not result['can_issue']


def test_main_compiler_retains_source_bound_control_on_actual_and_reference():
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from penb_examples import candidate
    d=demo_document('SYNTHETIC source-bound iteration wiring');cfg=candidate(d)
    cfg.zone_coupling=lag.METHOD;cfg.stair_mixing_air_changes=0
    cfg.surface_boundary_iteration=control()
    compiled=compile_project(d,cfg)
    assert compiled['actual'].surface_boundary_iteration==cfg.surface_boundary_iteration
    assert not compiled['zone_method_input_report']['choice_documentation_complete']
    cfg.zone_coupling_basis=BASIS
    compiled=compile_project(d,cfg)
    assert compiled['zone_method_input_report']['choice_documentation_complete']
    assert not compiled['zone_method_input_report']['source_authenticity_verified']
    assert not compiled['zone_method_input_report']['selected_default_B7']
    # The reference builder clones the source physical case before replacing
    # its reference construction/profile parameters; the option is not dropped.
    raw=compiled['actual'].model_dump(mode='json')
    assert b.Building.model_validate(raw).surface_boundary_iteration==control()


def test_orphan_iteration_configuration_rejected_and_absent_field_preserved():
    c=analytic_case();raw=c.model_dump(mode='json')
    assert 'surface_boundary_iteration' not in raw
    raw['surface_boundary_iteration']=control().model_dump(mode='json')
    with pytest.raises(ValueError,match='pouze'):b.Building.model_validate(raw)


@pytest.mark.parametrize('junction',[0.,1.2])
@pytest.mark.parametrize('iteration',[False,True])
def test_external_unconditioned_source_and_junction_match_existing_independent_circuit(junction,iteration):
    from test_penb_unconditioned import building as buffer_building
    original,_=buffer_building(junction)
    baseline=b.calculate(original,include_hourly=True)
    case=stabilized(original) if iteration else original.model_copy(deep=True)
    case.partition_coupling=lag.METHOD
    result=b.calculate(case,include_hourly=True)
    for expected,observed in zip(baseline['hourly'],result['hourly']):
        assert observed['zones']['Z1']['power_w']==pytest.approx(expected['zones']['Z1']['power_w'],abs=1e-7)
        assert observed['external_unconditioned']['attic']['temperature_c']==pytest.approx(expected['external_unconditioned']['attic']['temperature_c'],abs=1e-8)
    assert result['maximum_local_zone_balance_error_w']<1e-7
    assert result['external_unconditioned_audit']['attic']['maximum_algebraic_balance_error_w']<1e-7


@pytest.mark.parametrize('controlled',[False,True])
def test_pressure_thermal_coupling_retains_independent_two_path_wind_solution(controlled):
    from scipy.optimize import brentq
    from test_penb_pressure_density import case as pressure_source
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    raw['partition_coupling']=lag.METHOD;z=raw['zones'][0];z['thermal_bridges_w_k']=10.
    z['surfaces']=[dict(id='adiabatic-surface',kind='opaque',boundary='adiabatic',area_m2=10.,
        resistance_m2k_w=2.,capacity_j_m2k=0.,mass_class='D',hci_w_m2k=2.5,hri_w_m2k=5.13,
        hce_w_m2k=0.,hre_w_m2k=0.,solar_absorptance=0.,window_solar_transmittance=0.,sky_view=0.,solar_plane='dummy')]
    z['pressure_infiltration']=dict(envelope=pressure_source()['envelope'],wind_speed_multiplier=1.,
        wind_basis=BASIS,balanced_background_flows_only_confirmed=True)
    for h in z['hours']:h.update(wind_speed_m_s=4.,airflow_m3_h=0.,internal_gains_w=0. if controlled else 100.,
        heating_enabled=controlled,cooling_enabled=False)
    re=1.204*293.15/273.15;pressure=.5*re*16.;exponent=2/3;coefficient=.6*200/50**exponent
    def conductance(t):
        ri=1.204*293.15/(t+273.15);ratio=(re/ri)**(1/exponent)
        return re*.279*coefficient/2*(2*pressure/(ratio+1))**exponent
    expected_t=20. if controlled else brentq(lambda t:(10+conductance(t))*t-100.,0.,20.)
    expected_q=(10+conductance(20.))*20. if controlled else 0.
    result=b.calculate(b.Building.model_validate(raw),include_hourly=True)
    for row in result['hourly']:
        assert row['zones']['Z1']['air_temperature_c']==pytest.approx(expected_t,abs=1e-7)
        assert row['zones']['Z1']['power_w']==pytest.approx(expected_q,abs=2e-6)
    audit=result['pressure_airflow_audit']
    assert audit['thermal_feedback_integrated'] and not audit['full_normative_validation']
    assert audit['maximum_temperature_iteration_error_k']<1e-7
    assert audit['maximum_flow_heat_iteration_error_w']<1e-6
    assert audit['maximum_mass_balance_error_kg_h']<1e-7


@pytest.mark.parametrize('iterate',[False,True])
def test_two_node_interzone_opening_conduction_matches_scalar_rc_recurrence(iterate):
    from test_penb_surface_lag import reference
    c=reference.synthetic_case('IE');p=c.partitions[0]
    p.kind='window';p.capacity_j_m2k=0.
    # ISO52016 6.5.7.4 eq51/52: two massless faces; no added film on
    # the prescribed remote surface. Optical gains are independent inputs.
    case=stabilized(c) if iterate else c.model_copy(deep=True)
    case.partition_coupling=lag.METHOD
    result=b.calculate(case,include_hourly=True)
    old_air=[15.,15.];old_face=[15.,15.];expected=[]
    storage=[200000/3600,300000/3600];ve=[8.,12.]
    hc=[p.area_m2*p.hci_a_w_m2k,p.area_m2*p.hci_b_w_m2k]
    conduct=p.area_m2/p.resistance_m2k_w
    total_g=1/(1/hc[0]+1/conduct+1/hc[1])
    for n,hs in enumerate(zip(c.zones[0].hours,c.zones[1].hours)):
        forcing=[storage[j]*old_air[j]+ve[j]*hs[j].temperature_c+hs[j].internal_gains_w for j in range(2)]
        if iterate:
            a=[storage[j]+ve[j]+total_g for j in range(2)]
            determinant=a[0]*a[1]-total_g**2
            air=[(a[1]*forcing[0]+total_g*forcing[1])/determinant,
                 (a[0]*forcing[1]+total_g*forcing[0])/determinant]
            q=total_g*(air[1]-air[0]);face=[air[0]+q/hc[0],air[1]-q/hc[1]]
        else:
            air=[];face=[]
            for j in range(2):
                a=storage[j]+ve[j]+hc[j];d=hc[j]+conduct
                far=conduct*old_face[1-j];determinant=a*d-hc[j]**2
                air.append((d*forcing[j]+hc[j]*far)/determinant)
                face.append((a*far+hc[j]*forcing[j])/determinant)
        if n>=744:expected.append(air)
        old_air=air;old_face=face
    actual=np.array([[h['zones'][z.id]['air_temperature_c'] for z in c.zones] for h in result['hourly']])
    assert np.max(abs(actual-np.array(expected)))<2e-8
    assert result['capacity_audit']['shared_constructions'][0]['capacity_j_k']==0.
    assert result['maximum_local_zone_balance_error_w']<1e-7
