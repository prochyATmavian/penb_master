import math
import pytest
from backend import penb_steam_room_loss as loss,penb_active_coupling as coupling
from backend.penb_active_systems import ActiveSystems
from test_penb_detailed_ahu_core import BASIS


def spec(**updates):
    v=dict(method=loss.METHOD,source_basis=BASIS,recipient_thermal_zone_id='Z3',sensible_loss_kwh_per_generated_kg=.05,
        quantity_boundary='documented_sensible_generator_loss_included_in_same_generation_input_not_steam_vapour_or_duct_loss',
        conservation_basis='electric_or_imported_heat_input_or_fuel_gross_if_documented_else_conservative_net',
        existing_auxiliary87_sensible_heat_kwh=.0005,auxiliary_ownership_basis=BASIS,
        auxiliary_boundary='declared_subset_of_existing_same_unit_auxiliary87_input_no_second_purchase',
        emission_boundary='actual_convective_room_heat_not_air_injection_not_latent_water')
    v.update(updates);return v


def test_product_room_loss_uses_only_owned_energy_and_cannot_create_free_heat():
    s=loss.Source.model_validate(spec())
    args=dict(k=0,water_kg=.2,generator_conservation_input_kwh=.2,EN_vapour_energy_kwh=.136,existing_auxiliary87_kwh=.001)
    r=loss.hour(s,**args)
    assert r['recipient_convective_heat_w']==pytest.approx(10.5)
    assert r['additional_purchased_energy_kwh']==0.
    assert not r['unowned_energy_residual_used_as_room_gain']
    with pytest.raises(ValueError,match='páry'):loss.hour(s,**dict(args,generator_conservation_input_kwh=.136))
    with pytest.raises(ValueError,match='příslušenství'):loss.hour(s,**dict(args,existing_auxiliary87_kwh=0.))


def test_native_year_source_loss_enters_actual_room_once_and_preserves_module6_carriers(tmp_path,monkeypatch,record_property):
    from test_penb_multizone_ahu_cooling_humidity import _case
    cfg,compiled,active,_=_case(tmp_path,monkeypatch)
    raw=active.model_dump(mode='json');d=raw['ahu']['actual']['devices'][0]
    d['steam_generation']['energy_method']=dict(method='source-declared-useful-output-to-electricity-input-ratio',
        useful_output_definition='EN16798-produced-steam-vapour-energy',
        input_definition='generator_electricity_including_declared_integrated_auxiliaries',definition_basis=BASIS)
    d['steam_generation']['performance']['generation_efficiency']=.8
    d['steam_generation']['room_loss']=spec()
    d['auxiliary_ventilation_electricity_kwh']=[.001]*8760
    active=ActiveSystems.model_validate(raw)
    out=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    ahu=out['current_ahu_result'];rows=ahu['detailed_device_records']['U1'];book=out['systems']
    heat=steam=0.
    for k,r in enumerate(rows):
        water=r['generated_humidifier_water_kg'];expected_loss=water*.05+.0005
        assert r['steam_electricity_kwh']==pytest.approx(water*.680/.8,abs=1e-12)
        assert r['steam_generator_room_loss']['recipient_convective_heat_w']==pytest.approx(1000*expected_loss)
        assert ahu['bound_supply_by_zone']['Z3'].additional_room_convective_gain_w[k]==pytest.approx(1000*expected_loss)
        assert ahu['bound_supply_by_zone']['Z1'].additional_room_convective_gain_w[k]==0.
        heat+=expected_loss;steam+=water*.680/.8
    assert heat>0. and steam>0.
    ports=book['active_systems_source_ports']
    assert ports['humidity_electricity_kwh']>=steam
    fans=(47.+48.)*800./3600000*8760
    terminal_cooling=math.fsum(z['electricity_kwh']for plant in book['fitout_shared_ahu_cooling_plants'].values()for z in plant['terminals_by_zone'].values())
    assert book['carriers']['electricity']==pytest.approx(fans+8.76+ports['humidity_electricity_kwh']+ports['coil_cooling_electricity_kwh']+terminal_cooling,abs=1e-6)
    gain=out['physical_input'].zones[2].active_ahu_supply
    assert gain.eligible_flow_m3_h[0]==pytest.approx(1.,abs=1e-12) # existing leak, no generator air stream
    record_property('hours_checked',8760);record_property('room_loss_kwh',heat)
    record_property('steam_electricity_kwh',steam)
