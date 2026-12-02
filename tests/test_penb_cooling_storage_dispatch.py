"""Independent demand/power/phase witnesses for declared storage controls."""
from copy import deepcopy
from fractions import Fraction as F
import math

import pytest

from backend import penb_cooling_storage_dispatch as dispatch
from test_penb_cooling_storage_state import request as state_request, BASIS


def case(kind='CW', needs=(.4,0.), available=(0.,.4), **changes):
    selected=state_request(kind)
    initial=selected['initial_state']
    if kind=='CW':
        initial.update(minimum_temperature_c=0.,maximum_temperature_c=20.,temperature_c=10.)
        stock=1.;supply=0.
    elif kind=='ICE':stock=1.1;supply=-10.
    elif kind=='PCM0':stock=1.;supply=-5.
    else:
        initial.update(temperature_c=5.,liquid_fraction=.5)
        stock=1.3;supply=0.
    circuit=dict(source_basis=BASIS,rho_kg_m3=1000.,cp_kwh_kgk=.001,
        volume_flow_m3_h=10.,electric_power_kw=.2,heat_transfer_limit_kw=10.,
        positive_temperature_difference_k=5.)
    product=selected['product'];product['heat_loss_w_k']=0.
    rows=[dict(hour=i+1,source_basis=BASIS,cooling_need_kwh=need,required_supply_temperature_c=20.,
        ambient_temperature_c=30.,outdoor_temperature_c=15.,generator_supply_temperature_c=supply,
        generator_available_kw=available[i],generator_eer=4.,charge_allowed=(i>0),
        charge_target_cooling_kwh=stock,time_control_allowed=True,load_prediction_factor=1.)
        for i,need in enumerate(needs)]
    result=dict(method=dispatch.METHOD,source_basis=BASIS,system_boundary_basis=BASIS,
        control_strategy_basis=BASIS,generation_model_basis=BASIS,zone_id='Z1',role='actual',period_id='independent-cycle',
        clock='sequential_one_hour_intervals_no_DST',product=product,initial_state=initial,
        control='CONT',dispatch_priority='storage_first',generation_circuit=circuit,
        distribution_circuit={**circuit,'electric_power_kw':.1},generation_loop_heat_loss_w_k=0.,
        distribution_loop_heat_loss_w_k=0.,room_recovery_fraction=0.,pump_room_heat_fraction=0.,
        hourly=rows,terminal_condition='report_prescribed_initial_state')
    result.update(changes)
    return deepcopy(result)


def test_two_hour_CW_cycle_matches_independent_energy_and_pump_fraction_table():
    c=case(terminal_condition='require_same_state_as_initial');before=deepcopy(c)
    r=dispatch.calculate(c)
    assert [h['state']['temperature_c'] for h in r['hourly']]==pytest.approx([14.,10.])
    assert [h['required_generator_extraction_kwh'] for h in r['hourly']]==pytest.approx([0.,float(F(2,5))])
    assert r['totals']['generator_electricity_kwh']==pytest.approx(float(F(1,10)))
    # rho*cp*volume_flow*deltaT = 50kW; runtimes .4/50 each.
    assert r['totals']['distribution_pump_electricity_kwh']==pytest.approx(float(F(2,5)/F(50)*F(1,10)))
    assert r['totals']['generation_pump_electricity_kwh']==pytest.approx(float(F(2,5)/F(50)*F(1,5)))
    assert r['cyclic_state_closed'] and not r['cyclic_initial_state_solver_included']
    assert r['storage_state_domain_satisfied']
    assert not r['generator_model_computed_here'] and r['prescribed_M4_8_eer_interface_used']
    assert c==before


def test_priority_cold_generators_share_one_direct_and_charging_budget():
    c = case(needs=(.4,),available=(.6,),dispatch_priority='direct_source_first')
    hour = c['hourly'][0]
    hour.pop('generator_eer')
    hour.update(charge_allowed=True,charge_target_cooling_kwh=1.2,generators_by_priority=[
        dict(id='lead',available_kwh=.35,eer=4.),dict(id='lag',available_kwh=.45,eer=2.)])
    row = dispatch.calculate(c)['hourly'][0]
    assert row['generation_by_source']['lead'] == pytest.approx(dict(direct_kwh=.35,charge_kwh=0.,compressor_electricity_kwh=.0875))
    assert row['generation_by_source']['lag'] == pytest.approx(dict(direct_kwh=.05,charge_kwh=.2,compressor_electricity_kwh=.125))
    assert row['generator_electricity_kwh'] == pytest.approx(.2125)
    assert row['stored_cooling_after_kwh'] == pytest.approx(1.2)


def test_mixed_origin_periodic_delivery_keeps_surroundings_separate():
    from backend.penb_cold_stock_origins import deliveries

    def hour(n,before,after,exchange,draw,charges):
        return dict(hour=n,stored_cooling_before_kwh=before,stored_cooling_after_kwh=after,
            environmental_heat_gain_kwh=exchange,storage_supplied_cooling_kwh=draw,delivered_cooling_kwh=draw,
            extra_charging_heat_removed_kwh=sum(charges),generation_by_source={sid:dict(direct_kwh=0.,charge_kwh=q)
                for sid,q in zip(('A','B'),charges,strict=True)})

    outputs = deliveries([hour(1,1.,.5,.2,.5,(.2,0.)),hour(2,.5,1.,-.1,.2,(0.,.6))],['A','B'])
    assert outputs[0] == pytest.approx([1./12.,3./8.,1./24.])
    assert outputs[1] == pytest.approx([1./12.,.075,1./24.])


def test_charge_electricity_follows_future_service_without_shifting_meter_hour():
    from backend.penb_cold_storage_services import allocate

    def hour(before, after, draw, direct, charge, compressor, generation_pump, distribution_pump):
        return dict(stored_cooling_before_kwh=before, stored_cooling_after_kwh=after,
            environmental_heat_gain_kwh=0., storage_supplied_cooling_kwh=draw,
            delivered_cooling_kwh=draw+direct, direct_generator_supplied_cooling_kwh=direct,
            extra_charging_heat_removed_kwh=charge, required_generator_extraction_kwh=direct+charge,
            generator_electricity_kwh=compressor, generation_pump_electricity_kwh=generation_pump,
            distribution_pump_electricity_kwh=distribution_pump,
            pump_electricity_kwh=generation_pump+distribution_pump)

    # December's .8 kWh is used for January humidity; the .6 kWh
    # charged in hour 2 is used for sensible cooling in hour 3.
    january = hour(.8, 0., .8, 0., 0., 0., 0., .02)
    charging = hour(0., .6, 0., 0., .6, .15, .01, 0.)
    december = hour(.6, .8, .6, .4, .8, .5, .06, .03)
    december['generation_by_source'] = {
        'direct': dict(direct_kwh=.4, charge_kwh=0., compressor_electricity_kwh=.1),
        'store': dict(direct_kwh=0., charge_kwh=.8, compressor_electricity_kwh=.4),
    }
    split = allocate([january, charging, december], [.8, 0., 0.], [.02, .16, .68])
    assert [row['charge_humidity_fraction'] for row in split] == pytest.approx([.8/1.8, 0., 1.])
    assert [row['humidity_generation_kwh'] for row in split] == pytest.approx([0., 0., .8])
    assert [row['humidity_electricity_kwh'] for row in split] == pytest.approx([.02, 0., .48])


def test_explicit_dispatch_priorities_have_different_physical_port_books():
    a=case(needs=(.4,),available=(.5,));b=deepcopy(a);b['dispatch_priority']='direct_source_first'
    ar,br=dispatch.calculate(a),dispatch.calculate(b)
    assert ar['totals']['generator_electricity_kwh']==0.
    assert br['totals']['generator_electricity_kwh']==pytest.approx(.1)
    assert ar['terminal_cooling_stock_kwh']==pytest.approx(.6)
    assert br['terminal_cooling_stock_kwh']==pytest.approx(1.)
    assert ar['physical_sha256']!=br['physical_sha256']


def test_shared_distribution_capacity_and_actual_generator_capacity_limit_load():
    c=case(needs=(1.,),available=(10.,));c['dispatch_priority']='direct_source_first'
    c['generation_circuit'].update(volume_flow_m3_h=.1)  # .5kW
    c['distribution_circuit'].update(volume_flow_m3_h=.04)  # .2kW
    r=dispatch.calculate(c);h=r['hourly'][0]
    assert h['effective_generation_thermal_limit_kw']==pytest.approx(.5)
    assert h['distribution_thermal_limit_kw']==pytest.approx(.2)
    assert h['delivered_cooling_kwh']==pytest.approx(.2)
    assert h['unmet_cooling_kwh']==pytest.approx(.8)
    assert h['generation_pump_runtime_h']==pytest.approx(.4)
    assert h['distribution_pump_runtime_h']==pytest.approx(1.)
    assert h['limit_flags']['distribution_power'] and h['limit_flags']['source_thermal_power']


def test_store_and_generator_support_the_same_hour_without_counting_source_heat_twice():
    c=case(needs=(1.2,),available=(.5,));r=dispatch.calculate(c);h=r['hourly'][0]
    assert h['storage_supplied_cooling_kwh']==pytest.approx(1.)
    assert h['direct_generator_supplied_cooling_kwh']==pytest.approx(.2)
    assert h['required_generator_extraction_kwh']==pytest.approx(.2)
    assert h['delivered_cooling_kwh']==pytest.approx(1.2)
    assert h['net_storage_heat_kwh']==pytest.approx(1.)
    assert h['stored_cooling_after_kwh']==pytest.approx(0.)


@pytest.mark.parametrize('control,update,expected',[
    ('CONT',{},.4),('TIME',{'time_control_allowed':False},0.),
    ('TEMP',{'outdoor_temperature_c':9.},0.),('TEMP',{'outdoor_temperature_c':10.},.4),
    ('LOAD_PRED',{'load_prediction_factor':.25},.1),
])
def test_Eq5_6_factors_limit_requested_delivery_not_the_whole_stock(control,update,expected):
    c=case(needs=(.4,),available=(0.,));c.update(control=control,temperature_limit_c=10.)
    c['hourly'][0].update(update)
    r=dispatch.calculate(c)
    assert r['hourly'][0]['storage_supplied_cooling_kwh']==pytest.approx(expected)
    assert r['totals']['unmet_cooling_kwh']==pytest.approx(.4-expected)


def test_generator_too_warm_cannot_serve_cold_requirement_or_charge_another_store():
    c=case(needs=(.4,),available=(10.,));c['hourly'][0].update(required_supply_temperature_c=5.,
        generator_supply_temperature_c=15.,charge_allowed=True)
    r=dispatch.calculate(c);h=r['hourly'][0]
    assert h['delivered_cooling_kwh']==0.
    assert h['required_generator_extraction_kwh']==0.
    assert h['unmet_cooling_kwh']==.4
    assert h['limit_flags']['generator_temperature_for_direct']
    assert h['limit_flags']['generator_temperature_for_charge']


def test_Eq7_9_loss_units_and_physical_signed_room_and_pump_ports():
    c=case(needs=(.2,),available=(.2,));c['dispatch_priority']='direct_source_first'
    c['product'].update(heat_loss_w_k=1.,location='CLG_STO_LOC_CND')
    c.update(generation_loop_heat_loss_w_k=2.,distribution_loop_heat_loss_w_k=1.,
        room_recovery_fraction=.5,pump_room_heat_fraction=.75)
    legacy = dispatch.calculate(c)
    h=legacy['hourly'][0]
    # Independent W/K*K*h/1000: tank .02, source loop .06, distribution .01.
    gains=F(2,100)+F(6,100)+F(1,100)
    assert h['environmental_heat_gain_kwh']==pytest.approx(float(gains))
    assert h['raw_source_Eq7_generation_loop_kwh']==pytest.approx(.06)
    pumps=F(1,5)/F(50)*(F(1,5)+F(1,10))
    expected=-F(1,2)*gains+F(3,4)*pumps
    assert h['zone_heat_gain_kwh']==pytest.approx(float(expected))
    assert h['net_storage_heat_kwh']==pytest.approx(float(gains))
    assert h['generator_electricity_kwh']==pytest.approx(.05)
    assert abs(h['first_law_residual_kwh'])<=h['first_law_roundoff_budget_kwh']
    c['hourly'][0]['distribution_return_temperature_c'] = 25.
    with_return = dispatch.calculate(c)
    explicit = with_return['hourly'][0]
    assert explicit['distribution_return_temperature_c'] == 25.
    assert explicit['distribution_loop_environment_heat_gain_kwh'] == pytest.approx(.01)
    assert explicit['net_storage_heat_kwh'] == pytest.approx(.09)
    assert explicit['delivered_cooling_kwh'] == h['delivered_cooling_kwh']
    assert with_return['distribution_temperature_audit'] == legacy['distribution_temperature_audit']
    audit = legacy['distribution_temperature_audit']
    assert audit['cold_side_port'] == 'storage_to_distribution_supply'
    assert audit['documented_return_is_used_for_Eq8'] is False
    assert audit['hours_with_required_supply_boundary'] == 1
    assert audit['required_supply_boundary_heat_gain_kwh'] == pytest.approx(.01)


def test_colder_environment_conserves_signed_exchange_instead_of_zero_clipping():
    c=case(needs=(0.,),available=(0.,));c['product'].update(heat_loss_w_k=1.,location='CLG_STO_LOC_CND')
    c['hourly'][0]['ambient_temperature_c']=0.;c['room_recovery_fraction']=.5
    h=dispatch.calculate(c)['hourly'][0]
    assert h['environmental_heat_gain_kwh']==pytest.approx(-.01)
    assert h['state']['temperature_c']==pytest.approx(9.9)
    assert h['zone_heat_gain_kwh']==pytest.approx(.005)


def test_domain_excess_heat_is_visible_and_excludes_closed_thermal_path_claim():
    c=case(needs=(0.,),available=(0.,));c['initial_state']['temperature_c']=20.
    c['product']['heat_loss_w_k']=1000.;c['hourly'][0]['ambient_temperature_c']=100.
    r=dispatch.calculate(c);h=r['hourly'][0]
    assert h['storage_domain_unhandled_heat_kwh']==pytest.approx(80.)
    assert h['limit_flags']['state_domain']
    assert not r['storage_state_domain_satisfied']
    assert r['absolute_storage_domain_unhandled_heat_kwh']==pytest.approx(80.)
    assert abs(h['first_law_residual_kwh'])<=h['first_law_roundoff_budget_kwh']


def test_machine_endpoint_snap_remains_roundoff_instead_of_unhandled_capacity():
    c=case(needs=(0.,),available=(0.,));c['initial_state']['temperature_c']=20.
    c['product']['heat_loss_w_k']=1e-13
    r=dispatch.calculate(c);h=r['hourly'][0]
    assert r['storage_state_domain_satisfied']
    assert h['storage_domain_unhandled_heat_kwh']==0.
    assert abs(h['state_domain_boundary_roundoff_kwh'])<=h['first_law_roundoff_budget_kwh']
    assert abs(h['first_law_residual_kwh'])<=h['first_law_roundoff_budget_kwh']


@pytest.mark.parametrize('kind,heat,solid_after_first', [('ICE',.55,5.),('PCM0',.3,7.),('PCMg',.5,5.)])
def test_phase_store_round_trip_follows_independent_mass_and_latent_book(kind,heat,solid_after_first):
    c=case(kind,needs=(heat,0.),available=(0.,heat),terminal_condition='require_same_state_as_initial')
    r=dispatch.calculate(c)
    assert r['hourly'][0]['state']['solid_mass_kg']==pytest.approx(solid_after_first)
    assert r['terminal_state']['solid_mass_kg']==pytest.approx(c['initial_state'].get('initial_solid_mass_kg',10.))
    assert r['totals']['generator_electricity_kwh']==pytest.approx(heat/4.)
    assert r['cyclic_state_closed'] and r['storage_state_domain_satisfied']
    assert not r['full_storage_normative_method_accepted']


def test_general_PCM_controller_crosses_all_sensible_and_latent_branches_and_returns():
    c=case('PCMg',needs=(.08,1.,1.3,0.),available=(0.,0.,0.,2.38),terminal_condition='require_same_state_as_initial')
    c['initial_state'].update(temperature_c=3.,liquid_fraction=0.)
    for h in c['hourly']:h['charge_target_cooling_kwh']=2.38;h['charge_allowed']=(h['hour']==4)
    r=dispatch.calculate(c)
    assert [h['state']['temperature_c'] for h in r['hourly']]==pytest.approx([5.,5.,10.,3.])
    assert [h['state']['liquid_fraction'] for h in r['hourly']]==pytest.approx([0.,.5,1.,0.])
    assert r['totals']['generator_electricity_kwh']==pytest.approx(float(F(119,50)/4))
    assert not r['state_method']['literal_printed_general_PCM_equations_verified']
    assert r['cyclic_state_closed'] and r['storage_state_domain_satisfied']


@pytest.mark.parametrize('kind',['CW','ICE','PCM0','PCMg'])
def test_source_bounded_stock_domain_conversion_roundtrips_without_mutating_request(kind):
    c=case(kind);before=deepcopy(c);d=dispatch.state_domain(c)
    for stock in [0.,d['cooling_stock_maximum_kwh']/2,d['cooling_stock_maximum_kwh']]:
        changed=dispatch.with_initial_cooling_stock(c,stock)
        assert dispatch.state_domain(changed)['initial_cooling_stock_kwh']==pytest.approx(stock)
    assert c==before
    assert not d['cyclic_initial_state_solver_included']
    with pytest.raises(ValueError):dispatch.with_initial_cooling_stock(c,-.1)
    with pytest.raises(ValueError):dispatch.with_initial_cooling_stock(c,d['cooling_stock_maximum_kwh']+1.)


@pytest.mark.parametrize('mutation',['clock','bool_power','text_EER','zero_EER','negative_flow','missing_source',
    'missing_TEMP_limit','recovery_outside','stock_target','caller_acceptance','changed_ice_gradient'])
def test_invalid_boundary_data_and_fabricated_acceptance_fail_closed(mutation):
    c=case('ICE' if mutation=='changed_ice_gradient' else 'CW')
    if mutation=='clock':c['hourly'][1]['hour']=3
    elif mutation=='bool_power':c['hourly'][0]['generator_available_kw']=True
    elif mutation=='text_EER':c['hourly'][0]['generator_eer']='4'
    elif mutation=='zero_EER':c['hourly'][0]['generator_eer']=0.
    elif mutation=='negative_flow':c['generation_circuit']['volume_flow_m3_h']=-1.
    elif mutation=='missing_source':c['generation_model_basis']['sha256']='no-source'
    elif mutation=='missing_TEMP_limit':c['control']='TEMP'
    elif mutation=='recovery_outside':c['room_recovery_fraction']=.5
    elif mutation=='stock_target':c['hourly'][0]['charge_target_cooling_kwh']=1e10
    elif mutation=='caller_acceptance':c['full_storage_normative_method_accepted']=True
    else:c['hourly'][1]['generator_supply_temperature_c']=-5.
    with pytest.raises(ValueError):dispatch.calculate(c)


def test_nonperiodic_input_is_not_fitted_to_free_initial_energy():
    c=case(needs=(.4,),available=(0.,),terminal_condition='require_same_state_as_initial')
    with pytest.raises(ValueError,match='not periodic'):dispatch.calculate(c)
    c['terminal_condition']='report_prescribed_initial_state'
    r=dispatch.calculate(c)
    assert not r['cyclic_state_closed']
    assert r['initial_cooling_stock_kwh']==1.
    assert r['terminal_cooling_stock_kwh']==pytest.approx(.6)


def test_actual_and_both_reference_roles_keep_separate_physical_input_identity():
    cases=[case(role=role) for role in ['actual','classification','requirement']]
    results=[dispatch.calculate(c) for c in cases]
    assert [r['role'] for r in results]==['actual','classification','requirement']
    assert len({r['physical_sha256'] for r in results})==3
    assert all(not r['whole_PENB_accepted'] and not r['can_issue'] for r in results)
