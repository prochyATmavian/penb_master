"""The equivalent emitter target cannot create another physical wet AHU."""
from copy import deepcopy
import math
import pytest
from backend import penb_emission_air_boundary as boundary,penb_active_coupling as coupled
from backend.penb_active_systems import ActiveSystems
from test_penb_detailed_ahu_core import BASIS


def selection():
    return dict(method=boundary.METHOD,source_basis=BASIS,
        thermal_correction_boundary='M2_heating_setpoint_only_not_a_second_physical_room_air_or_moisture_state')


def test_virtual_target_retains_physical_air_and_rejects_changed_adjusted_cut():
    source=boundary.Source.model_validate(selection())
    physical=dict(zones=[dict(id='Z1',active_ahu_supply={'supply_temperature_c':[17.]})])
    pair=dict(physical_inputs=dict(original=physical,adjusted=deepcopy(physical)))
    boundary.verify(source,pair,dict(bound_supply_by_zone={'Z1':{}}))
    assert not pair['active_air_coupling']['virtual_humidifier_or_duplicate_coil_generation_created']
    pair['physical_inputs']['adjusted']['zones'][0]['active_ahu_supply']['supply_temperature_c'][0]=18.
    with pytest.raises(ValueError,match='přívod'):boundary.verify(source,pair,dict(bound_supply_by_zone={'Z1':{}}))


def test_native_year_wet_ahu_and_detailed_emitters_have_one_real_source_book(tmp_path,monkeypatch,record_property):
    from test_penb_multizone_ahu_cooling_humidity import _case
    from test_penb_emission_main import configuration
    cfg,compiled,active,_=_case(tmp_path,monkeypatch)
    cfg.heating_emissions_by_zone={}
    for zone in compiled['actual'].zones:
        emission=configuration().heating_emission.model_copy(deep=True)
        emission.zone_id=zone.id;emission.nominal_useful_output_kw=zone.heating_capacity_w/1000
        emission.convective_fraction=zone.heating_convective_fraction
        emission.equivalent_temperature_control=zone.temperature_control
        emission.corrections.stratification_k=.5
        emission.corrections.control_accuracy_k=0.;emission.corrections.hydraulic_imbalance_k=0.
        emission.corrections.room_automation_k=0.;emission.corrections.embedded_k=.2
        cfg.zones[zone.id].heating_convective_fraction=zone.heating_convective_fraction
        cfg.heating_emissions_by_zone[zone.id]=emission
    raw=active.model_dump(mode='json');raw['emission_air_boundary']=selection()
    active=ActiveSystems.model_validate(raw)
    out=coupled.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    pair=out['heating_emission_pair'];ahu=out['current_ahu_result'];book=out['systems']
    assert pair['active_air_coupling']['fixed_attained_air_ports_in_both_M2_passes']
    assert ahu['all_requested_states_met'],ahu['requirements']
    coil=ahu['detailed_device_records']['U1'];gas=0.;wet_hours=0
    for k,hour in enumerate(book['hourly']):
        emitter=0.
        for zid,port in pair['emission']['by_zone'].items():
            z=next(z for z in compiled['actual'].zones if z.id==zid)
            adjusted=max(pair['thermal_results']['adjusted']['hourly'][k]['zones'][zid]['power_w'],0.)/1000
            target=z.hours[k+744].heating_setpoint_c+.5
            expected=adjusted*(1.+.2/(target-z.hours[k+744].temperature_c))if adjusted else 0.
            assert port['hourly'][k]['required_emission_input_kwh']==pytest.approx(expected,abs=1e-10)
            emitter+=expected
        air_heat=math.fsum(coil[k]['coil_useful_heat_by_service_kwh'].values())
        gas+=(emitter/.8+air_heat/.9)/.95
        assert abs(coil[k]['air_side_first_law_residual_kwh'])<1e-11
        wet_hours+=coil[k]['generated_humidifier_water_kg']>0. or coil[k]['condensed_coil_water_kg']>0.
    assert wet_hours>100
    assert book['carriers']['gas']==pytest.approx(gas,abs=1e-6)
    assert len(book['hourly'])==8760
    record_property('hours_checked',8760);record_property('wet_hours',wet_hours)
    record_property('gas_kwh',gas)
