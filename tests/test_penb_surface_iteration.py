"""Independent circuit equilibria and unchanged physical wall storage."""
import numpy as np
import pytest
from backend import penb_surface_iteration as it,epb_building
from test_epb_building import analytic_case as building


def test_iterated_surface_boundaries_solve_independent_two_node_resistor_network():
    # C/dt=1 per room, outside H=1, contact H=2; initial 20/10, outside=0.
    a=np.array([[4.,-2.],[-2.,4.]])
    op=np.eye(2);g=np.eye(2)
    p=it.prepare(a,np.array([0,1]),[],op,g,g)
    actual,power,n,error=it.solve(p,np.array([20.,10.]),np.array([20.,10.]),np.array([-50.,-50.]),np.array([80.,80.]),np.zeros(2),np.zeros(2))
    assert actual==pytest.approx([25/3,20/3],abs=1e-7)
    assert np.array_equal(power,[0,0]) and n>1 and error<=1e-7
    # Fix room 1 at 20 C: room 2 = (10+2*20)/4=12.5, Q1=4*20-2*12.5-20=35 W.
    actual,power,_,_=it.solve(p,np.array([20.,10.]),np.array([20.,10.]),np.array([20.,-50.]),np.array([80.,80.]),np.array([100.,0.]),np.zeros(2))
    assert actual==pytest.approx([20,12.5],abs=1e-7);assert power==pytest.approx([35,0],abs=1e-7)
    with pytest.raises(ArithmeticError,match='nekonvergovala'):
        it.solve(p,np.array([20.,10.]),np.array([20.,10.]),np.array([-50.,-50.]),np.array([80.,80.]),np.zeros(2),np.zeros(2),maximum_iterations=1)


def test_year_surface_iteration_converges_to_physical_solution_without_duplicate_capacity():
    c=building();direct=epb_building.calculate(c,include_hourly=False)
    c.partition_coupling='annex_d_iterated'
    result=epb_building.calculate(c,include_hourly=False)
    assert result['annual_heating_need_kwh']==pytest.approx(direct['annual_heating_need_kwh'],abs=1e-4)
    assert result['capacity_audit']==direct['capacity_audit']
    assert not result['coupling_audit']['annex_d_implemented']
    assert result['coupling_audit']['simultaneous_physical_equations_closed']
    assert result['coupling_audit']['previous_hour_surface_used_as_initial_guess']
    assert not result['coupling_audit']['annex_d_previous_hour_boundary_implemented']
    assert result['coupling_audit']['legacy_input_enum']=='annex_d_iterated'
    assert any('nepředstavuje předepsanou zpožděnou hranici' in w for w in result['warnings'])
    assert result['maximum_whole_zone_balance_error_w']<1e-5
    assert result['maximum_partition_balance_error_w']<1e-5


def test_dynamic_setback_and_unheated_neighbour_match_without_capacity_or_target_fitting():
    c=building(wall_capacity=120000,heat_b=0,cool_b=0)
    for z in c.zones:
        for n,h in enumerate(z.hours):
            h.temperature_c=5+8*np.sin(2*np.pi*(n%24)/24)
            if z.id=='Z1':h.heating_setpoint_c=20 if 8<=h.hour_ending<=21 else 12
    direct=epb_building.calculate(c,include_hourly=True);c.partition_coupling='annex_d_iterated'
    result=epb_building.calculate(c,include_hourly=True)
    assert result['annual_heating_need_kwh']==pytest.approx(direct['annual_heating_need_kwh'],abs=1e-4)
    for i in [0,7,19,73,2019,8759]:
        for z in ['Z1','Z2']:
            for key in ['power_w','air_temperature_c','operative_temperature_c']:
                assert result['hourly'][i]['zones'][z][key]==pytest.approx(direct['hourly'][i]['zones'][z][key],abs=1e-6)
