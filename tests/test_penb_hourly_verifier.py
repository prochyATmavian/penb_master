"""Independent numerical equation checks never erase normative source errors."""
import ast
import json
from pathlib import Path

import numpy as np
import pytest

from backend import penb_hourly_verifier as verifier


def test_verifier_has_no_production_solver_or_expected_result_dependency():
    tree=ast.parse(Path(verifier.__file__).read_text())
    modules=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):modules.extend(x.name for x in node.names)
        if isinstance(node,ast.ImportFrom):modules.append(node.module)
    assert set(modules)=={'math','numpy'}


def test_thomas_elimination_matches_direct_residual_with_multiple_rhs():
    lo=np.array([-1.,-3.,-2.,-4.]);hi=np.array([-2.,-1.,-3.,-1.]);d=np.full(5,9.)
    matrix=np.diag(d)+np.diag(lo,-1)+np.diag(hi,1)
    rhs=np.array([[3.,-5.],[4.,9.],[1.,3.],[8.,2.],[-2.,7.]])
    result=verifier.tridiagonal(lo,d,hi,rhs)
    assert np.max(abs(matrix@result-rhs))<1e-12
    assert np.max(abs(rhs-np.array([[3.,-5.],[4.,9.],[1.,3.],[8.,2.],[-2.,7.]])))==0


def test_constant_no_solar_one_window_has_closed_scalar_equilibrium():
    case=dict(surfaces=[dict(id='window',kind='window',area_m2=8.,resistance_m2k_w=.8,
        hci_w_m2k=2.,hri_w_m2k=5.,hce_w_m2k=15.,hre_w_m2k=5.,sky_view=0.,
        solar_absorptance=0.,window_solar_transmittance=0.,solar_plane='S')],
        initial_temperature_c=20.,floor_area_m2=10.,air_furniture_capacity_j_m2k=10000.,
        air_capacity_wh_m3k=.33,thermal_bridges_w_k=3.,sky_temperature_difference_k=11.,
        internal_convective_fraction=1.,solar_convective_fraction=0.,heating_convective_fraction=1.,
        cooling_convective_fraction=1.,heating_capacity_w=1e6,cooling_capacity_w=0.,warmup_hours=0,
        hours=[dict(temperature_c=0.,internal_gains_w=0.,airflow_m3_h=20.,
            irradiation_w_m2={'S':0.},heating_setpoint_c=20.,cooling_setpoint_c=80.)]*3000)
    out=verifier.solve(case)
    # With one radiating surface, net interior radiation is identically zero;
    # the thermostat controls the mean of the air and surface temperatures.
    u_to_out=1/(.8+1/20.)
    surface_c=40/(2+u_to_out/2)
    air_c=40-surface_c
    expected=8*u_to_out*surface_c+(3+20*.33)*air_c
    assert out['hourly'][-1]['power_w']==pytest.approx(expected,abs=1e-8)
    assert out['maximum_reduced_balance_residual_w']<1e-8
    assert not out['can_issue'] and not out['expected_outputs_used']
