"""Independent heat/phase/mass witnesses for bounded cold-storage state ports."""
from copy import deepcopy
from fractions import Fraction as F
import math

import pytest

from backend import penb_cooling_storage_state as state
from backend import penb_cooling_storage16798 as legacy
from test_penb_cooling_storage16798 import case as cyclic_case

BASIS=dict(title='Source-labelled independent cold-storage state witness',edition='2026-10-29',
    sha256='c'*64,locator='Explicit synthetic product, thermal-port, phase and dimensional data')


def product(kind='STO_TYPE_CW', **changes):
    p=dict(id='test-product',kind=kind,source_basis=BASIS,property_definition_basis=BASIS,
        location_basis=BASIS,location='CLG_STO_LOC_EXT',volume_l=100.,heat_loss_w_k=1.,
        storage_liquid_density_kg_m3=1000.,liquid_specific_heat_kwh_kgk=.001)
    if kind!='STO_TYPE_CW':
        p.update(phase_change_temperature_c=0.,latent_heat_kwh_kg=.1,
            solid_specific_heat_kwh_kgk=.002,phase_liquid_density_kg_m3=1000.,
            solid_density_kg_m3=900.,crystallization_conductance_kw_k_m3=2.,
            melting_conductance_kw_k_m3=3.)
    if kind=='STO_TYPE_ICE':p['maximum_ice_thickness_m']=.02
    p.update(changes)
    return p


def exchanges(net):
    return [dict(hour=i+1,source_basis=BASIS,distribution_heat_removed_kwh=max(q,0.),
        generator_heat_removed_kwh=max(-q,0.),tank_environment_heat_gain_kwh=0.,
        generation_loop_environment_heat_gain_kwh=0.,distribution_loop_environment_heat_gain_kwh=0.)
        for i,q in enumerate(net)]


def request(kind='CW', net=(.1,-.3), **changes):
    states={
        'CW':dict(kind='cold_water_sensible',state_basis=BASIS,liquid_applicability_basis=BASIS,
            active_mass_kg=100.,temperature_c=10.,minimum_temperature_c=5.,maximum_temperature_c=15.),
        'ICE':dict(kind='ice_phase_constant_gradient',state_basis=BASIS,active_phase_mass_kg=60.,
            initial_solid_mass_kg=10.,pipe_geometry_basis=BASIS,pipe_outer_diameter_m=.1,
            active_pipe_length_m=5.,gradient_fluid_boundary_temperature_c=-10.),
        'PCM0':dict(kind='pcm_isothermal_zero_transition',state_basis=BASIS,
            active_phase_mass_kg=20.,initial_solid_mass_kg=10.),
        'PCMg':dict(kind='uniform_pcm_enthalpy_interpretation',state_basis=BASIS,
            interpretation_basis=BASIS,active_phase_mass_kg=20.,temperature_c=3.,liquid_fraction=0.,
            minimum_temperature_c=0.,maximum_temperature_c=10.)}
    p=product({'CW':'STO_TYPE_CW','ICE':'STO_TYPE_ICE','PCM0':'STO_TYPE_PCM','PCMg':'STO_TYPE_PCM'}[kind])
    if kind=='PCMg':p.update(phase_change_temperature_c=5.,liquid_specific_heat_kwh_kgk=.003)
    c=dict(method=state.METHOD,source_basis=BASIS,thermal_port_boundary_basis=BASIS,
        zone_id='Z1',role='actual',period_id='independent-test-intervals',clock='sequential_one_hour_intervals_no_DST',
        initial_state=states[kind],product=p,exchanges=exchanges(net),terminal_condition='report_prescribed_initial_state')
    c.update(changes)
    return c


def test_corrected_table5_6_parameters_keep_units_and_distinct_density_owners():
    p=product('STO_TYPE_PCM',storage_liquid_density_kg_m3=1020.,phase_liquid_density_kg_m3=950.)
    r=state.product_parameters(p)
    assert r['volume_m3']==.1
    assert r['product']['storage_liquid_density_kg_m3']==1020.
    assert r['product']['phase_liquid_density_kg_m3']==950.
    assert r['table5_required_state_parameters_missing']==[]
    assert r['source_review']['correction_original_photo_sha256']==state.PAGE15_CORRECTION_HEIC_SHA256
    assert r['source_review']['original_pdf_sha256']==legacy.SOURCE_SHA256
    assert not r['state_method_selected'] and not r['whole_storage_method_accepted']


def test_partial_phase_product_reports_missing_properties_without_inventing_defaults():
    p=product();p['kind']='STO_TYPE_ICE'
    r=state.product_parameters(p)
    assert 'latent_heat_kwh_kg' in r['table5_required_state_parameters_missing']
    assert 'maximum_ice_thickness_m' in r['table5_required_state_parameters_missing']
    c=request('ICE');c['product']=p
    with pytest.raises(ValueError,match='Missing applicable'):state.calculate_state_trajectory(c)


def test_cold_water_sensible_state_matches_independent_heat_capacity_table():
    c=request();before=deepcopy(c);r=state.calculate_state_trajectory(c)
    heat_capacity=F(100)*F(1,1000)
    expected=[F(10)+F(1,10)/heat_capacity,F(10)+(F(1,10)-F(3,10))/heat_capacity]
    assert [x['state']['temperature_c'] for x in r['hourly']]==pytest.approx(list(map(float,expected)))
    assert r['state_energy_change_kwh']==pytest.approx(float(-F(1,5)))
    assert r['net_heat_applied_kwh']==pytest.approx(-.2)
    assert r['maximum_balance_error_kwh']<1e-14
    assert r['requested_ports_all_attained']
    assert r['absolute_unapplied_heat_kwh']==0.
    assert all(not row['capacity_limit_applied'] for row in r['hourly'])
    assert r['energy_balance_within_roundoff_budget']
    assert r['maximum_balance_error_kwh']<=r['maximum_balance_roundoff_budget_kwh']
    assert c==before


def test_cold_water_limits_report_unapplied_heat_without_an_inferred_controller():
    c=request(net=(1.,-2.));c['initial_state']['temperature_c']=14.
    r=state.calculate_state_trajectory(c)
    assert [x['state']['temperature_c'] for x in r['hourly']]==pytest.approx([15.,5.])
    assert [x['net_heat_applied_to_state_kwh'] for x in r['hourly']]==pytest.approx([.1,-1.])
    assert [x['unapplied_net_heat_kwh'] for x in r['hourly']]==pytest.approx([.9,-1.])
    assert r['absolute_unapplied_heat_kwh']==pytest.approx(1.9)
    assert not r['requested_ports_all_attained']
    assert all(row['capacity_limit_applied'] for row in r['hourly'])
    assert not r['generator_dispatch_or_capacity_verified']


def test_signed_environmental_gains_and_separate_source_delivery_ports_close_first_law():
    c=request(net=(0.,));port=c['exchanges'][0]
    port.update(distribution_heat_removed_kwh=.3,generator_heat_removed_kwh=.2,
        tank_environment_heat_gain_kwh=-.04,generation_loop_environment_heat_gain_kwh=.01,
        distribution_loop_environment_heat_gain_kwh=.02)
    r=state.calculate_state_trajectory(c)
    expected=F(3,10)-F(1,5)-F(4,100)+F(1,100)+F(2,100)
    assert r['net_heat_applied_kwh']==pytest.approx(float(expected))
    assert r['terminal_state']['temperature_c']==pytest.approx(float(F(10)+expected/F(1,10)))


def test_ice_phase_eq12_and_annular_geometry_match_independent_mass_balance():
    r=state.calculate_state_trajectory(request('ICE',net=(.55,-1.1)))
    unit=F(1,10)+F(2,1000)*F(10,2)
    mass1=F(10)-F(55,100)/unit
    mass2=mass1+F(11,10)/unit
    assert [x['state']['solid_mass_kg'] for x in r['hourly']]==pytest.approx([float(mass1),float(mass2)])
    radius=.05
    expected_thickness=math.sqrt(radius**2+float(mass2)/(900*math.pi*5))-radius
    assert r['terminal_state']['ice_thickness_m']==pytest.approx(expected_thickness)
    assert r['state_method']['effective_heat_to_melt_one_kg_kwh']==float(unit)
    assert r['terminal_state']['ice_mean_temperature_c']==-5.
    assert r['state_energy_change_kwh']==pytest.approx(-.55)


def test_zero_ice_mass_has_zero_thickness_not_a_factor_two_root_error():
    c=request('ICE',net=(0.,));c['initial_state']['initial_solid_mass_kg']=0.
    r=state.calculate_state_trajectory(c)
    assert r['initial_state']['ice_thickness_m']==0.
    assert r['terminal_state']['solid_mass_kg']==0.


def test_ice_thickness_and_water_availability_limits_are_separate():
    c=request('ICE',net=(-100.,));r=state.calculate_state_trajectory(c)
    annular_mass=F(900)*math.pi*F(5)*(float(F(7,100)**2-F(5,100)**2))
    assert r['terminal_state']['solid_mass_kg']==pytest.approx(float(annular_mass))
    assert r['terminal_state']['ice_thickness_m']==pytest.approx(.02)
    assert r['hourly'][0]['unapplied_net_heat_kwh']<0
    c['initial_state']['active_phase_mass_kg']=20.
    r=state.calculate_state_trajectory(c)
    assert r['terminal_state']['solid_mass_kg']==pytest.approx(20.)
    assert r['terminal_state']['ice_thickness_m']<.02


def test_ice_melt_completion_does_not_silently_invent_all_liquid_sensible_state():
    r=state.calculate_state_trajectory(request('ICE',net=(100.,)))
    assert r['terminal_state']['solid_mass_kg']==0.
    assert r['terminal_state']['temperature_c']==0.
    assert r['hourly'][0]['net_heat_applied_to_state_kwh']==pytest.approx(1.1)
    assert r['hourly'][0]['unapplied_net_heat_kwh']==pytest.approx(98.9)
    assert not r['requested_ports_all_attained']


def test_zero_transition_pcm_latent_step_matches_melt_and_freeze_exact_energy():
    r=state.calculate_state_trajectory(request('PCM0',net=(.3,-.5)))
    assert [row['state']['solid_mass_kg'] for row in r['hourly']]==pytest.approx([7.,12.])
    assert r['state_energy_change_kwh']==pytest.approx(-.2)
    assert r['terminal_state']['liquid_fraction']==pytest.approx(.4)
    assert r['terminal_state']['temperature_c']==0.
    assert not r['state_method']['sensible_crossing_supported']
    assert not r['state_method']['literal_printed_PCM_direction_verified']
    assert 'sign conflict' in r['state_method']['source_limitation']


def test_zero_pcm_domain_rejects_general_transition_instead_of_misapplying_eq15():
    c=request('PCM0');c['product']['phase_change_temperature_c']=5.
    with pytest.raises(ValueError,match='restricted to transition0C'):state.calculate_state_trajectory(c)


def test_general_pcm_interpretation_crosses_solid_phase_plateau_and_liquid_conservatively():
    c=request('PCMg',net=(.08,1.,1.3));r=state.calculate_state_trajectory(c)
    assert [row['state']['temperature_c'] for row in r['hourly']]==pytest.approx([5.,5.,10.])
    assert [row['state']['liquid_fraction'] for row in r['hourly']]==pytest.approx([0.,.5,1.])
    expected=F(20)*F(2,1000)*(F(5)-F(3))+F(20)*F(1,10)+F(20)*F(3,1000)*(F(10)-F(5))
    assert r['net_heat_applied_kwh']==pytest.approx(float(expected))
    assert r['maximum_balance_error_kwh']<1e-14
    assert not r['state_method']['literal_printed_general_PCM_equations_verified']
    assert not r['whole_storage_method_accepted'] and not r['can_issue']


def test_pcm_interpretation_is_temperature_origin_invariant_not_absolute_Celsius_formula():
    a=request('PCMg',net=(.08,1.,1.3));b=deepcopy(a)
    b['product']['phase_change_temperature_c']+=10.
    for key in ['temperature_c','minimum_temperature_c','maximum_temperature_c']:
        b['initial_state'][key]+=10.
    x,y=state.calculate_state_trajectory(a),state.calculate_state_trajectory(b)
    assert x['net_heat_applied_kwh']==y['net_heat_applied_kwh']
    assert [r['state']['liquid_fraction'] for r in x['hourly']]==[r['state']['liquid_fraction'] for r in y['hourly']]
    assert [r['state']['temperature_c']+10. for r in x['hourly']]==[r['state']['temperature_c'] for r in y['hourly']]


def test_pcm_interpretation_periodic_thermal_ports_close_all_phase_states():
    c=request('PCMg',net=(.08,1.,1.3,-2.3,-.08))
    c['terminal_condition']='require_same_state_as_initial'
    r=state.calculate_state_trajectory(c)
    assert r['terminal_state_is_periodic']
    assert r['terminal_state']['temperature_c']==pytest.approx(3.)
    assert r['terminal_state']['solid_mass_kg']==pytest.approx(20.)
    assert r['state_energy_change_kwh']==pytest.approx(0.,abs=1e-14)


def test_nonclosing_cycle_is_not_fitted_to_free_initial_storage():
    c=request(net=(.1,));c['terminal_condition']='require_same_state_as_initial'
    with pytest.raises(ValueError,match='no free initial stock'):state.calculate_state_trajectory(c)


@pytest.mark.parametrize('mutation',['clock_duplicate','clock_gap','clock_float','wrong_role','caller_approval',
    'negative_cp','boolean_cp','text_cp','active_volume','phase_volume','wrong_product','nonzero_ice_transition',
    'ice_gradient_warm','initial_ice_over_geometry','general_pcm_fraction','general_pcm_bounds'])
def test_source_dimensions_phase_inventory_and_clock_fail_closed(mutation):
    c=request('ICE' if mutation in ['phase_volume','nonzero_ice_transition','ice_gradient_warm','initial_ice_over_geometry'] else 'PCMg' if mutation.startswith('general_pcm') else 'CW')
    if mutation=='clock_duplicate':c['exchanges'][1]['hour']=1
    elif mutation=='clock_gap':c['exchanges'][1]['hour']=3
    elif mutation=='clock_float':c['exchanges'][0]['hour']=1.
    elif mutation=='wrong_role':c['role']='some_other_building'
    elif mutation=='caller_approval':c['accepted']=True
    elif mutation=='negative_cp':c['product']['liquid_specific_heat_kwh_kgk']=-1.
    elif mutation=='boolean_cp':c['product']['liquid_specific_heat_kwh_kgk']=True
    elif mutation=='text_cp':c['product']['liquid_specific_heat_kwh_kgk']='.001'
    elif mutation=='active_volume':c['initial_state']['active_mass_kg']=101.
    elif mutation=='phase_volume':c['initial_state']['active_phase_mass_kg']=95.
    elif mutation=='wrong_product':c['product']['kind']='STO_TYPE_PCM'
    elif mutation=='nonzero_ice_transition':c['product']['phase_change_temperature_c']=1.
    elif mutation=='ice_gradient_warm':c['initial_state']['gradient_fluid_boundary_temperature_c']=1.
    elif mutation=='initial_ice_over_geometry':c['initial_state']['initial_solid_mass_kg']=50.
    elif mutation=='general_pcm_fraction':c['initial_state']['liquid_fraction']=.5
    else:c['initial_state']['minimum_temperature_c']=6.
    with pytest.raises(ValueError):state.calculate_state_trajectory(c)


def test_liquid_route_rejects_crossing_declared_freezing_limit():
    c=request();c['product']['phase_change_temperature_c']=6.
    with pytest.raises(ValueError,match='freezing transition'):state.calculate_state_trajectory(c)


def test_readable_Czech_Eq7_9_have_positive_loss_sign_and_distribution_supply_port():
    r=state.calculate_interval_losses(dict(source_basis=BASIS,product=product(),interval_hours=1.,
        ambient_temperature_c=20.,tank_temperature_c=0.,generation_supply_temperature_c=-5.,
        distribution_supply_temperature_c=5.,generation_loop_heat_loss_w_k=2.,distribution_loop_heat_loss_w_k=1.))
    assert r['heat_gain_to_tank_kwh']==.02
    assert r['heat_gain_to_generation_loop_kwh']==.05
    assert r['source_signed_Eq7_generation_loop_kwh']==.05
    assert r['heat_gain_to_distribution_loop_kwh']==.015
    assert r['total_heat_gain_kwh']==pytest.approx(.085)
    assert not r['state_updated'] and not r['room_heat_recovery_calculated']


def pump(**changes):
    p=dict(source_basis=BASIS,fluid_property_basis=BASIS,physical_owner='storage_distribution',
        electricity_boundary='separate_pump_not_already_counted_upstream',interval_hours=1.,
        heat_exchange_magnitude_kwh=2.,fluid_density_kg_m3=1000.,fluid_specific_heat_kwh_kgk=.001,
        volume_flow_m3_h=.5,positive_temperature_difference_k=10.,electric_power_kw=.2)
    p.update(changes)
    return p


def test_pump_runtime_matches_independent_volume_heat_capacity_equation():
    r=state.calculate_pump(pump())
    power=F(1000)*F(1,1000)*F(1,2)*10
    duration=F(2)/power
    assert r['fluid_thermal_capacity_kw']==float(power)
    assert r['pump_runtime_hours']==float(duration)
    assert r['separate_electricity_kwh']==pytest.approx(float(duration*F(1,5)))
    assert not r['generator_electricity_calculated']
    assert not r['heat_recovery_to_room_calculated']


@pytest.mark.parametrize('values',[{'volume_flow_m3_h':0.},{'positive_temperature_difference_k':0.},
    {'heat_exchange_magnitude_kwh':6.},{'electricity_boundary':'already_in_generator_EER'},
    {'fluid_specific_heat_kwh_kgk':-.001}])
def test_pump_zero_denominator_shortfall_and_double_accounting_rejected(values):
    with pytest.raises(ValueError):state.calculate_pump(pump(**values))


def test_zero_exchange_requires_no_pump_runtime_even_when_installed():
    r=state.calculate_pump(pump(heat_exchange_magnitude_kwh=0.,volume_flow_m3_h=0.,positive_temperature_difference_k=0.))
    assert r['pump_runtime_hours']==r['separate_electricity_kwh']==0.


def test_legacy_cyclic_monthly_method_remains_same_separate_energy_port_calculator():
    r=legacy.calculate(cyclic_case())
    assert r['method']==legacy.METHOD
    assert r['required_generator_extraction_kwh']==pytest.approx(1033.84)
    assert r['separate_pump_electricity_kwh']==20.
    assert r['stored_cooling_energy_change_kwh']==0.
    assert not r['whole_storage_method_accepted']
    assert legacy.state_contract()['original_cyclic_method_unchanged']
    assert legacy.calculate_state_trajectory is state.calculate_state_trajectory
