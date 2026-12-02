"""Independent harmonic heat-equation checks and explicit source-domain guards."""
from copy import deepcopy
import cmath
import math
import numpy as np
import pytest

from backend import penb_material_dynamics as dyn

BASIS = dict(title='Independent synthetic plane-layer verification fixture', edition='2026-10-29',
             sha256='9663817566736aa27b5aaa03b974b666c21ee9820ae2196a6ad5d4f7dc8aa705',
             locator='vendor-wall-predeclared001.json; explicit custom material and film operands')


def fixture():
    return dict(method='ISO13786:2017-plane-homogeneous-layers', name='Predeclared two-layer synthetic wall',
        source_basis=BASIS, input_status='synthetic_control', component_use='envelope', area_m2=1.,
        period_s=86400., layer_order='inside_to_outside', surface_resistance_inside_m2k_w=.13,
        surface_resistance_outside_m2k_w=.04, surface_resistance_basis=BASIS,
        layers=[dict(kind='solid',id='L1',name='Synthetic concrete',thickness_m=.2,conductivity_w_mk=1.7,density_kg_m3=2300.,specific_heat_j_kgk=1000.),
                dict(kind='solid',id='L2',name='Synthetic insulation',thickness_m=.12,conductivity_w_mk=.04,density_kg_m3=20.,specific_heat_j_kgk=1450.)])


def unpack(value):
    return complex(value['real'],value['imag'])


def finite_volume_admittance(source, cells_per_layer):
    """Independent cell-centred frequency-domain conservation, no transfer matrices.

    i*omega*rho*c*dx*T = q_left+q_right. Two distinct imposed boundary
    experiments recover all admittance entries; no thermostat/annual PDE.
    """
    widths, conductivities, storages = [], [], []
    for layer in source['layers']:
        widths += [layer['thickness_m']/cells_per_layer]*cells_per_layer
        conductivities += [layer['conductivity_w_mk']]*cells_per_layer
        storages += [layer['density_kg_m3']*layer['specific_heat_j_kgk']*layer['thickness_m']/cells_per_layer]*cells_per_layer
    widths, conductivities, storages = map(np.array,(widths,conductivities,storages))
    n = len(widths)
    edges = 1/(widths[:-1]/(2*conductivities[:-1])+widths[1:]/(2*conductivities[1:]))
    gi = 1/(source['surface_resistance_inside_m2k_w']+widths[0]/(2*conductivities[0]))
    ge = 1/(source['surface_resistance_outside_m2k_w']+widths[-1]/(2*conductivities[-1]))
    matrix = np.diag(1j*(2*math.pi/source['period_s'])*storages)
    for k,g in enumerate(edges):
        matrix[k,k] += g;matrix[k+1,k+1] += g
        matrix[k,k+1] -= g;matrix[k+1,k] -= g
    matrix[0,0] += gi;matrix[-1,-1] += ge
    forcing = np.zeros((n,2),dtype=complex);forcing[0,0]=gi;forcing[-1,1]=ge
    temperature = np.linalg.solve(matrix,forcing)
    return dict(Y11=gi*(1-temperature[0,0]),Y22=ge*(1-temperature[-1,1]),
                Y12=gi*temperature[0,1],Y21=ge*temperature[-1,0])


@pytest.mark.parametrize('period',[3600.,86400.,604800.])
def test_independent_harmonic_energy_equation_converges(period):
    source=fixture();source['period_s']=period
    result=dyn.calculate(dyn.Request.model_validate(source))
    targets=dict(Y11=unpack(result['inside_admittance']),Y22=unpack(result['outside_admittance']),
                 Y12=unpack(result['periodic_thermal_transmittance']))
    errors=[]
    for cells in (80,160,320):
        values=finite_volume_admittance(source,cells)
        err=max(abs(values[k]-target)/max(abs(target),1e-15) for k,target in targets.items())
        errors.append(err)
        assert abs(values['Y12']-values['Y21'])<1e-9
    assert errors[2]<errors[1]<errors[0]
    # A predeclared numerical convergence criterion, not a CSN acceptance limit.
    assert errors[-1]<.001


def test_independent_semi_infinite_analytic_limit():
    source=fixture();source.update(surface_resistance_inside_m2k_w=0.,surface_resistance_outside_m2k_w=0.)
    source['layers']=source['layers'][:1];source['layers'][0]['thickness_m']=2.
    result=dyn.calculate(dyn.Request.model_validate(source))
    layer=source['layers'][0]
    gamma=cmath.sqrt(1j*2*math.pi/source['period_s']*layer['density_kg_m3']*layer['specific_heat_j_kgk']/layer['conductivity_w_mk'])
    expected_halfspace=layer['conductivity_w_mk']*gamma
    assert unpack(result['inside_admittance'])==pytest.approx(expected_halfspace,rel=1e-11)


def test_steady_material_storage_and_reversal_inventory():
    source=fixture();result=dyn.calculate(dyn.Request.model_validate(source))
    assert result['steady_u_w_m2k']==pytest.approx(1/(.13+.2/1.7+.12/.04+.04),rel=1e-14)
    assert result['total_physical_material_capacity_j_m2k']==463480.
    reverse=deepcopy(source);reverse['layers'].reverse()
    actual=dyn.calculate(dyn.Request.model_validate(reverse))
    assert actual['environment_to_environment_matrix']==result['reversed_layers_same_boundary_films_matrix']
    assert actual['inside_areal_heat_capacity_j_m2k']!=pytest.approx(result['inside_areal_heat_capacity_j_m2k'])
    assert result['report_scope']['reference_CR165_or_ISO52016_air_capacity_modified'] is False


def test_phase_namespaces_preserve_literal_source_and_response():
    result=dyn.calculate(dyn.Request.model_validate(fixture()))
    phases=result['phases'];period=result['period_s']
    printed=phases['source_literal_eq26_Z12_shift_s'];physical=phases['physical_Y12_response_shift_s']
    assert -period<=printed<=0 and -period<=physical<=0
    # Y12=-1/Z12; their wrapped phases are distinct, not silently interchangeable.
    z12=unpack(result['environment_to_environment_matrix'][0][1])
    assert unpack(result['periodic_thermal_transmittance'])==pytest.approx(-1/z12,rel=1e-14)
    assert printed!=pytest.approx(physical)


def test_explicit_massless_cavity_has_no_storage():
    source=fixture();source['layers'].insert(1,dict(kind='massless_resistance',id='air',name='Explicit cavity R',resistance_m2k_w=.18))
    result=dyn.calculate(dyn.Request.model_validate(source))
    assert result['layer_audit'][1]['storage_j_m2k']==0
    assert result['total_physical_material_capacity_j_m2k']==463480.


def test_annex_C_effective_thickness_and_corrected_C5():
    source=fixture()
    req=dyn.EffectiveThicknessRequest.model_validate(dict(source_basis=BASIS,
        method='ISO13786:2017-C2.4-effective-thickness',period_s=86400,
        layers_from_side_of_interest=source['layers'],first_thermal_insulation_layer_id='L2',
        insulation_inventory_basis=BASIS,excluded_noncomponent_coatings_confirmed=True,
        surface_resistance_m2k_w=0.,overlying_negligible_mass_resistance_m2k_w=0.))
    result=dyn.simplified_capacity(req)
    assert result['effective_thickness_m']==.1
    assert result['uncorrected_areal_capacity_j_m2k']==230000.
    assert result['surface_corrected_areal_capacity_j_m2k']==230000.
    req=req.model_copy(update={'surface_resistance_m2k_w':.13})
    corrected=dyn.simplified_capacity(req)
    # Independent RC sinusoidal modulus: c_eff=1/|1/c + j*omega*R|.
    assert corrected['surface_corrected_areal_capacity_j_m2k']==pytest.approx(1/abs(1/230000+1j*(2*math.pi/86400)*.13),rel=1e-14)


def test_fail_closed_invalid_geometry_and_attenuation():
    source=fixture();source['layers'][1]['id']='L1'
    with pytest.raises(ValueError):dyn.Request.model_validate(source)
    source=fixture();source['period_s']=1e-5
    with pytest.raises(ValueError,match='attenuation'):dyn.calculate(dyn.Request.model_validate(source))
