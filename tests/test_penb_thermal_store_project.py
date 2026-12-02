"""Source/room/book adapter checks; prescribed thermal demand, no annual PDE.

The temporary PV subtype exercises the isolated adapter before the shared
public intake hook is added. It is not a claim of public source intake.
"""
from copy import deepcopy
from types import SimpleNamespace
import math
import pytest
from pydantic import Field,ValidationError

from backend import penb_thermal_store_project as project,penb_thermal_store15316 as core

BASIS=dict(title='Authored thermal preheater adapter fixture',edition='2026-10-28',
    sha256='e'*64,locator='Prescribed source operands; not a real product, a national default or equipment authentication')


def spec(**changes):
    store=dict(**{key:BASIS for key in ['source_basis','volume_basis','thermal_properties_basis','loss_basis',
        'connection_basis','method_selection_basis','recoverable_basis']},volume_l=160.,density_kg_m3=1000.,
        specific_heat_wh_kg_k=1.16,heat_loss_w_k=1.,connection_factor=1.,additional_connection_loss_w_k=0.,
        connection_method='declared_aggregate',recoverable_fraction=1.)
    raw=dict(method=core.METHOD,**{key:BASIS for key in ['source_basis','availability_basis','boundary_basis',
        'placement_basis','electricity_basis']},store=store,
        heater=dict(source_basis=BASIS,control_basis=BASIS,thermal_power_kw=2.,on_c=80.,off_c=80.),
        heater_ac_power_kw=2.,electricity_to_heat_efficiency=1.,zone_id='Z1',
        placement='inside_conditioned_zone_direct_room_boundary',
        ambient_temperature_source='current_thermal_zone_air_temperature',state_boundary='periodic_temperature',
        PV_availability_priority='after_actual_EPB_nonEPB_and_battery')
    raw.update(changes)
    return project.PreheaterSpec.model_validate(raw)


@pytest.mark.parametrize('field',['source_basis','placement_basis','electricity_basis','availability_basis'])
def test_no_source_fact_is_silently_replaced_by_approval_or_default(field):
    raw=spec().model_dump(mode='json');raw.pop(field)
    with pytest.raises(ValidationError):project.PreheaterSpec.model_validate(raw)
    raw=spec().model_dump(mode='json');raw['accepted']=True
    with pytest.raises(ValidationError):project.PreheaterSpec.model_validate(raw)


def test_direct_immersion_power_frame_and_full_room_boundary_are_explicit():
    s=spec();s.heater.thermal_power_kw=1.
    with pytest.raises(ValidationError):project.PreheaterSpec.model_validate(s.model_dump(mode='json'))
    raw=spec().model_dump(mode='json');raw['store']['recoverable_fraction']=.5
    with pytest.raises(ValidationError):project.PreheaterSpec.model_validate(raw)
    with pytest.raises(ValidationError):spec(electricity_to_heat_efficiency=.9)


def test_build_uses_available_heat_not_a_fictitious_used_electricity_input():
    r=project.build(spec(),[.5]*8760,[20.]*8760,[10.]*8760,10.,60.)
    assert r.available_heater_heat_kwh==[2.]*8760
    assert r.required_dhw_heat_kwh==[.5]*8760
    assert r.store.volume_l==160 and r.heater.off_c==80
    assert r.store.specific_heat_wh_kg_k==1.16


def test_component_wrapper_maps_actual_AC_heat_and_signed_room_ports():
    r=project.calculate(spec(),[.5]*8760,[20.]*8760,[10.]*8760,10.,60.)
    # At the recurring equilibrium every draw is supplied, water is charged
    # to80, and H=1W/K releases60Wh to its room: actualAC=.5+.06kWh.
    assert r['totals']['heater_ac_kwh']==pytest.approx(.56*8760)
    assert r['totals']['preheat_delivered_kwh']==pytest.approx(.5*8760)
    assert r['totals']['recoverable_to_room_kwh']==pytest.approx(.06*8760)
    assert r['totals']['export_after_preheater_kwh']==pytest.approx(9.44*8760)
    assert r['totals']['conversion_loss_kwh']==0.
    assert sum(m['heater_ac_kwh'] for m in r['monthly'])==pytest.approx(r['totals']['heater_ac_kwh'])
    assert r['ambient_heat_is_internal_room_transfer_not_PV_generation']
    assert not r['upstream_service_method_accepted'] and not r['can_issue']


def test_current_named_zone_temperature_cannot_be_replaced_by_climate_or_missing_zone():
    thermal=dict(hourly=[dict(zones={'Z1':dict(air_temperature_c=21.),'other':dict(air_temperature_c=5.)}) for _ in range(8760)])
    assert project.ambient_profile(spec(),thermal)==[21.]*8760
    with pytest.raises(ValueError):project.ambient_profile(spec(zone_id='missing'),thermal)
    thermal['hourly'].pop()
    with pytest.raises(ValueError):project.ambient_profile(spec(),thermal)


def virtual_configuration(operation='continuous'):
    return SimpleNamespace(hot_water=SimpleNamespace(pipe_loss_operation=operation,
        recoverable_loss_fraction=0.,hot_c=60.,cold_c=10.),dhw_distribution=None)


def test_shadow_litres_encode_signed_residual_heat_and_never_overwrite_actual_water():
    services=dict(zones={'a':dict(dhw_l=[1.]*8760),'b':dict(dhw_l=[3.]*8760)},other='retained')
    original=deepcopy(services);factor=4.18*50/3600
    useful={'a':[factor]*8760,'b':[3*factor]*8760}
    output=[2*factor,-factor]+[0.]*8758
    shadow,audit=project.residual_draw_services(services,useful,output,virtual_configuration())
    assert shadow['zones']['a']['dhw_l'][:2]==pytest.approx([.5,1.25],rel=1e-14)
    assert shadow['zones']['b']['dhw_l'][:2]==pytest.approx([1.5,3.75],rel=1e-14)
    assert services==original and not audit['actual_water_consumption_changed']
    assert not audit['source_method_accepted']


def test_full_preheat_does_not_allow_drawing_clock_to_erase_pipe_losses():
    factor=4.18*50/3600;services=dict(zones={'a':dict(dhw_l=[1.]*8760)})
    with pytest.raises(ValueError,match='trvalý'):
        project.residual_draw_services(services,{'a':[factor]*8760},[factor]*8760,virtual_configuration('draw_hours'))
    shadow,audit=project.residual_draw_services(services,{'a':[factor]*8760},[factor]*8760,virtual_configuration())
    assert shadow['zones']['a']['dhw_l']==[0.]*8760
    assert services['zones']['a']['dhw_l']==[1.]*8760
    assert audit['actual_main_tapping_clock_must_remain_original']


def test_same_annual_electricity_cannot_hide_changed_night_pump_clock():
    before={'dhw':[.02]*8760};after=deepcopy(before)
    after['dhw'][0]=0.;after['dhw'][1]=.04
    assert math.fsum(after['dhw'])==math.fsum(before['dhw'])
    with pytest.raises(ValueError,match='Source electricity changed'):
        project.unchanged_upstream_electricity(before,after)
    assert project.unchanged_upstream_electricity(before,before)['hours_checked']==8760


def test_actual_draw_shares_own_central_losses_when_virtual_zone_draw_disappears():
    factor=4.18*50/3600
    draws={'a':[1.,0.]*4380,'b':[0.,3.]*4380}
    useful={'a':[factor,0.]*4380,'b':[0.,3*factor]*4380}
    residual=dict(zones={'a':dict(dhw_l=[0.]*8760),'b':dict(dhw_l=draws['b'])})
    water=SimpleNamespace(storage_l=100.,storage_loss_wh_l_day=2.,pipe_length_m=5.,pipe_loss_wh_m_day=50.)
    configuration=SimpleNamespace(hot_water=water)
    loss=(100*2+5*50)/24000
    source_gas=[loss/.9,(3*factor+loss)/.9]*4380
    source=dict(other_carriers_kwh={'gas':{'dhw':source_gas}})
    result=dict(zones={'a':dict(dhw_generator_input_kwh=-1.,heating_kwh=9.),
        'b':dict(dhw_generator_input_kwh=-2.,heating_kwh=11.)},
        carrier_end_uses_kwh={'gas':{'dhw':math.fsum(source_gas)}},unchanged='same parent ledger')
    before=project.digest({k:v for k,v in result.items() if k!='zones'})
    audit=project._actual_dhw_source_ownership(result,draws,useful,residual,source,configuration)
    assert audit['retained_central_loss_weights']=={'a':.25,'b':.75}
    assert audit['virtual_residual_annual_l_by_zone']['a']==0.
    assert result['zones']['a']['dhw_generator_input_kwh']==pytest.approx(.25*loss/.9*8760)
    assert result['zones']['b']['dhw_generator_input_kwh']==pytest.approx((3*factor*4380+.75*loss*8760)/.9)
    assert math.fsum(row['dhw_generator_input_kwh'] for row in result['zones'].values())==pytest.approx(math.fsum(source_gas))
    assert project.digest({k:v for k,v in result.items() if k!='zones'})==before
    assert result['zones']['a']['heating_kwh']==9. and result['zones']['b']['heating_kwh']==11.
    assert not audit['aggregate_source_and_energy_books_changed'] and not audit['source_method_accepted']


def main_context(battery=False):
    from test_penb_battery_project import selected_context
    from backend import penb_systems
    from backend.penb_assessment_models import Photovoltaic
    class IsolatedPV(Photovoltaic):
        thermal_preheater:project.PreheaterSpec|None=Field(default=None,exclude_if=lambda value:value is None)
    c,compiled,cases=deepcopy(selected_context())
    c.shared_heating_dhw_supply=None;c.shared_constant_gas_evidence=None;c.document_data=None
    c.hot_water.generator.performance=.9;c.hot_water.generator.fuel_energy_basis='net_calorific_value'
    raw=c.pv.model_dump(mode='json')
    if not battery:raw.pop('battery_subsystem',None)
    raw['thermal_preheater']=spec().model_dump(mode='json')
    c.pv=IsolatedPV.model_validate(raw)
    t=cases['actual']['thermal']
    for row in t['hourly']:
        for z in row['zones'].values():z['air_temperature_c']=20.
    return c,compiled['services'],t,penb_systems.calculate


@pytest.mark.parametrize('battery',[False,True])
def test_main_recalculates_residual_gas_keeps_water_and_posts_actual_heater_once(battery):
    c,services,thermal,calculator=main_context(battery)
    original=project.digest(services)
    r,context=project.calculate_main(thermal,services,c,calculator,with_context=True)
    record=r['photovoltaic_thermal_store'];b=context['baseline_systems']
    delivered=record['totals']['preheat_delivered_kwh'];AC=record['totals']['heater_ac_kwh']
    assert delivered>0 and AC>0
    assert b['carrier_end_uses_kwh']['gas']['dhw']-r['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx(delivered/.9)
    assert r['carrier_end_uses_kwh']['onsite_solar']['dhw']-b['carrier_end_uses_kwh']['onsite_solar']['dhw']==pytest.approx(AC)
    assert r['annual_delivered_kwh']-b['annual_delivered_kwh']==pytest.approx(AC-delivered/.9)
    for n,h in enumerate(r['hourly']):
        assert b['hourly'][n]['export_kwh']-h['export_kwh']==pytest.approx(record['hourly'][n]['heater_ac_kwh'])
    assert project.digest(services)==original
    assert record['actual_dhw_l']=={z:row['dhw_l'] for z,row in services['zones'].items()}
    assert record['actual_water_profiles_unchanged'] and not record['upstream_service_methods_accepted_by_this_record']
    assert sum(m['delivered_kwh'] for m in r['monthly'])==pytest.approx(r['annual_delivered_kwh'])
    expected=[a+h['recoverable_to_room_kwh'] for a,h in zip(context['residual_parent_systems']['recoverable_zone_kwh']['Z1'],record['hourly'])]
    assert r['recoverable_zone_kwh']['Z1']==expected
    if battery:
        for key in ['annual_charge_input_kwh','annual_terminal_battery_output_kwh','annual_battery_loss_kwh']:
            assert r['photovoltaic_battery_subsystem']['calculation'][key]==pytest.approx(b['photovoltaic_battery_subsystem']['calculation'][key])
        assert record['upstream_electricity_guard']['hours_checked']==8760


def test_main_two_zone_out_of_phase_actual_water_retains_central_loss_ownership():
    c,services,thermal,calculator=main_context(False)
    c.zones['Z2']=deepcopy(c.zones['Z1'])
    services['zones']['Z2']=deepcopy(services['zones']['Z1'])
    # Deliberately prescribed square-wave plane input and an ideal insulated
    # tank isolate ownership. This is not a source-transposition/PDE test.
    services['pv_irradiation_w_m2']=([0.]*7+[1000.]*12+[0.]*5)*365
    services['zones']['Z1']['dhw_l']=([0.]*5+[10.]+[0.]*18)*365
    services['zones']['Z2']['dhw_l']=([0.]*23+[30.])*365
    c.pv.thermal_preheater.store.heat_loss_w_k=0.
    for hour in thermal['hourly']:hour['zones']['Z2']=dict(power_w=0.,air_temperature_c=20.)
    r,context=project.calculate_main(thermal,services,c,calculator,with_context=True)
    record=r['photovoltaic_thermal_store'];audit=record['actual_dhw_zone_source_allocation']
    assert audit['retained_central_loss_weights']=={'Z1':.25,'Z2':.75}
    assert math.fsum(record['residual_virtual_dhw_l']['Z1'])==0.
    assert math.fsum(record['residual_virtual_dhw_l']['Z2'])==0.
    gas=r['carrier_end_uses_kwh']['gas']['dhw']
    assert r['zones']['Z1']['dhw_generator_input_kwh']==pytest.approx(gas*.25)
    assert r['zones']['Z2']['dhw_generator_input_kwh']==pytest.approx(gas*.75)
    assert context['residual_parent_systems']['zones']['Z1']['dhw_generator_input_kwh']==pytest.approx(gas*.5)
    assert context['residual_parent_systems']['zones']['Z2']['dhw_generator_input_kwh']==pytest.approx(gas*.5)
    assert record['actual_dhw_l']['Z1']==services['zones']['Z1']['dhw_l']
    assert record['actual_dhw_l']['Z2']==services['zones']['Z2']['dhw_l']
    assert not audit['aggregate_source_and_energy_books_changed']

