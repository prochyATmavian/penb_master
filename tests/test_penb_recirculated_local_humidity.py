"""Independent water and energy books for local treatment in a leaky AHU."""
import math

import pytest

from backend import penb_profiles
from backend.penb_active_ahu_models import digest
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems
from backend.penb_assessment_calc import classification
from backend.penb_future_fitout import FutureFitout
from test_penb_detailed_ahu_core import BASIS
from test_penb_multizone_ahu_cooling_humidity import _case, _return_flow, _with_actual_recirculation


def _local_context(tmp_path, monkeypatch, priority):
    cfg, compiled, active, _ = _case(tmp_path, monkeypatch)
    fitout = cfg.zones['Z1'].future_fitout.model_dump(mode='json')
    material = [.0005 if k%2 else -.0002 for k in range(8760)]
    design = dict(method='independent_room_moisture_no_sensible_exchange', source_basis=BASIS,
        initial_humidity_ratio_kg_kg=.006, humidification_carrier='gas',
        dehumidification_carrier='electricity', material_exchange='externally_calculated_material_exchange',
        material_absorption_kg_h=material)
    if priority in ('ahu','ahu_sensible'):
        design['active_ahu_priority_basis'] = BASIS
    else:
        design['room_first_priority'] = dict(source_basis=BASIS,
            baseline='attained_supply_with_sensible_control_only',
            available_water_kg_h=dict(humidification=.2, dehumidification=.5))
        if priority == 'schedule':
            design['room_first_priority']['local_priority_schedule'] = [k%2 == 0 for k in range(8760)]
    if priority == 'ahu_sensible':
        design.update(method='independent_room_moisture_with_sensible_exchange',room_effects_basis=BASIS,
            room_effects=dict(humidification=dict(convective_kwh_per_kg=-.04,radiant_kwh_per_kg=-.02),
                dehumidification=dict(convective_kwh_per_kg=.05,radiant_kwh_per_kg=.01)))
    fitout['services']['humidity'] = dict(status='unspecified', source_basis=BASIS, humidity_design=design)
    cfg.zones['Z1'].future_fitout = FutureFitout.model_validate(fitout)
    services = compiled['services']
    services['zones']['Z1']['future_fitout'] = cfg.zones['Z1'].future_fitout.model_dump(mode='json')
    profile = penb_profiles.expand('Adm1')['hours']
    raw = active.model_dump(mode='json')
    zone = next(z for z in raw['ahu']['actual']['zones'] if z['zone_id'] == 'Z1')
    zone['internal_water_kg_h'] = [h['moisture_g_h_m2']*.04 for h in profile]
    central_zone = next(z for z in raw['ahu']['actual']['zones'] if z['zone_id'] == 'Z2')
    # A lower central setpoint leaves a genuine residual humidification load
    # for Z1's local device (MPO Adm1 has a 30 % lower room limit).
    central_zone['minimum_zone_rh_percent'] = ([20.]*8+[0.]*16)*365
    raw['ahu']['actual']['services_sha256'] = digest(services)
    active = _with_actual_recirculation(compiled, ActiveSystems.model_validate(raw))
    compiled['configuration_sha256'] = digest(cfg.model_dump(mode='json'))
    return cfg, compiled, active, profile, material


def _ratio(temperature, relative):
    vapour = relative*611.2*math.exp(17.62*temperature/(243.12+temperature))
    return .622*vapour/(101325.-vapour)


@pytest.mark.parametrize('priority', ['ahu', 'room', 'schedule','ahu_sensible'])
def test_local_and_central_treatment_share_one_recirculated_year(tmp_path, monkeypatch, priority):
    cfg, compiled, active, profile, material = _local_context(tmp_path, monkeypatch, priority)
    result = coupled_systems(compiled['actual'], compiled['services'], cfg,
        active_systems=active, compiled=compiled)
    air, book = result['current_ahu_result'], result['systems']
    assert air['all_requested_states_met'], air['requirements'][:5]
    assert air['local_humidity_zone_ids'] == ['Z1']
    assert air['moisture_network_audit']['maximum_global_balance_residual_kg'] < 1e-11
    assert len(book['hourly']) == 8760
    previous = {'Z1':.006, 'Z2':.008, 'Z3':.005}
    generated_total = removed_total = 0.
    local_gas_total = local_electricity_total = 0.
    for n in range(-744, 8760):
        k = n%8760
        row = book['hourly'][k]
        temperatures = {zid:z['air_temperature_c'] for zid,z in result['thermal']['hourly'][k]['zones'].items()}
        mode = k%24//8
        outside, supply = (10.,30.,30.)[mode], (17.,22.,22.)[mode]
        xe = _ratio(outside, (.15,.30,.65)[mode])
        returned = _return_flow(k)
        return_c = (20.*temperatures['Z1']+24.*temperatures['Z2']+4.*outside)/48.
        return_x = (20.*previous['Z1']+24.*previous['Z2']+4.*xe)/48.
        inlet_c = ((47.-returned)*outside+returned*return_c)/47.
        inlet_x = ((47.-returned)*xe+returned*return_x)/47.
        pressure_profile = profile[k]
        production = pressure_profile['moisture_g_h_m2']*.04
        local_before_ahu = priority == 'room' or priority == 'schedule' and k%2 == 0

        # Baseline local priority includes the attained sensible-only coil.
        surface = (min(supply,inlet_c)-.1*inlet_c)/.9
        baseline_condensation = max(0., (inlet_x-math.exp(11.9083-4110.34/(surface+235.)))*.9)
        baseline_x = inlet_x-baseline_condensation
        other_water = 100.*previous['Z1']+10.*xe+(production-material[k])/1.204
        local_rhs = other_water+10.*baseline_x
        local_delta = 0.
        if local_before_ahu:
            local_delta = _local_water(pressure_profile, temperatures['Z1'], local_rhs/120.,
                120.*1.204, limited=True)

        # Z2 controls the central registers. Z1's local device enters Z1 only.
        low = max(0., (130.*_ratio(temperatures['Z2'],.2)-100.*previous['Z2'])/30.) if mode == 0 else 0.
        high = (130.*_ratio(temperatures['Z2'],.55)-100.*previous['Z2'])/30. if mode == 2 else .5
        after_x = min(baseline_x,high)
        supply_x = max(after_x,low)
        if not local_before_ahu:
            local_delta = _local_water(pressure_profile, temperatures['Z1'],
                (other_water+10.*supply_x)/120.,120.*1.204,limited=priority == 'schedule')
        previous = {
            'Z1':(other_water+10.*supply_x+local_delta/1.204)/120.,
            'Z2':(100.*previous['Z2']+30.*supply_x)/130.,
            'Z3':(100.*previous['Z3']+5.*xe+supply_x)/106.,
        }
        if n < 0:
            continue
        unit = air['detailed_device_records']['U1'][k]
        local = air['zones']['Z1']['hourly'][k]['actual_zone']['local_residual_humidity']
        assert unit['ducted_recirculation']['return_humidity_ratio_kg_kg'] == pytest.approx(return_x, abs=1e-10)
        assert unit['actual_supply_humidity_ratio_kg_kg'] == pytest.approx(supply_x, abs=1e-10)
        assert local['added_water_kg']-local['removed_water_kg'] == pytest.approx(local_delta, abs=1e-9)
        if priority in ('room','schedule'):
            assert local['control_priority'] == ('room_then_active_ahu' if local_before_ahu else 'active_ahu_then_room')
        for zid in previous:
            actual = air['zones'][zid]['hourly'][k]['actual_zone']
            assert actual['actual_humidity_ratio_kg_kg'] == pytest.approx(previous[zid],abs=1e-10)
        generated_total += max(local_delta,0.)
        removed_total += max(-local_delta,0.)
        # Local ISO 52016 latent constant and future-system efficiencies.
        local_gas = max(local_delta,0.)*2466000./3600000./.70
        local_electricity = max(-local_delta,0.)*2466000./3600000./.65
        local_gas_total += local_gas
        local_electricity_total += local_electricity
        port = row['ahu_cooling_humidity_by_unit']['U1']
        central_humidity = (port['steam_electricity_kwh']
            +port['shared_cooling_source']['coil_electricity_by_use_kwh']['humidity']
            +port['humidity_reheat_source_output_kwh']/.95)
        assert row['humidity_kwh'] == pytest.approx(central_humidity+local_gas+local_electricity,abs=1e-9)
        assert row['delivered_kwh'] == pytest.approx(sum(row[key] for key in
            ('heating_kwh','cooling_kwh','humidity_kwh','ventilation_kwh')),abs=1e-9)
        gas = row['heating_kwh']+port['humidity_reheat_source_output_kwh']/.95+local_gas
        assert row['nonrenewable_primary_kwh'] == pytest.approx(gas+2.1*(row['delivered_kwh']-gas),abs=1e-9)
        if priority == 'ahu_sensible':
            effects = air['local_humidity_room_heat']['Z1']
            expected_convective = -.04*max(local_delta,0.)+.05*max(-local_delta,0.)
            expected_radiant = -.02*max(local_delta,0.)+.01*max(-local_delta,0.)
            assert effects['convective_w'][k] == pytest.approx(1000.*expected_convective,abs=1e-8)
            assert effects['radiant_w'][k] == pytest.approx(1000.*expected_radiant,abs=1e-8)
    assert generated_total > 0.
    local_book = book['fitout_humidity_by_zone']['Z1']['directions']
    assert local_book['humidification']['local_water_kg'] == pytest.approx(generated_total)
    assert local_book['dehumidification']['local_water_kg'] == pytest.approx(removed_total)
    assert local_book['humidification']['delivered_kwh'] == pytest.approx(local_gas_total)
    assert local_book['dehumidification']['delivered_kwh'] == pytest.approx(local_electricity_total)
    if priority == 'ahu_sensible':
        applied = book['fitout_humidity_coupling']['applied_heat_ports']['Z1']
        assert book['fitout_humidity_coupling']['maximum_hourly_room_heat_difference_kwh'] < 1e-7
        assert applied['convective_kwh'] == pytest.approx(-.04*generated_total+.05*removed_total,abs=1e-7)
        assert applied['radiant_kwh'] == pytest.approx(-.02*generated_total+.01*removed_total,abs=1e-7)
    indicators = classification(book,dict(annual_delivered_kwh=10000.,
        end_uses={key:1000. for key in book['end_uses']},zones={z:dict(cooling_kwh=1000.) for z in previous}),
        compiled['energy_reference_area_m2'],reference_primary=14000.,mean_u_actual=.4,mean_u_reference=.3)
    assert indicators['humidity']['actual'] == pytest.approx(book['end_uses']['humidity']/compiled['energy_reference_area_m2'])


def _local_water(profile, temperature, initial, dry_mass, *, limited):
    water = 0.
    if profile['rh_min_percent'] is not None:
        water = max(0., dry_mass*(_ratio(temperature,profile['rh_min_percent']/100.)-initial))
    if not water and profile['rh_max_percent'] is not None:
        water = min(0., dry_mass*(_ratio(temperature,profile['rh_max_percent']/100.)-initial))
    return min(.2,max(-.5,water)) if limited else water


def test_local_dehumidification_changes_the_following_return_without_second_storage():
    """Two signed water steps cover removal and its lagged return explicitly."""
    from backend import penb_detailed_ahu_core as core
    from backend.penb_detailed_ahu_models import AnnualDetailedAHU, RECIRCULATION_BOUNDARY
    from backend.penb_fitout_active_humidity import Hour
    from backend.penb_humidity_path import MaterialAbsorption
    from test_penb_detailed_ahu_core import source

    case, profile, _ = source()
    raw = profile.model_dump(mode='json')
    raw['devices'][0].update(unit_air_boundary=RECIRCULATION_BOUNDARY,
        recirculation=dict(source_basis=BASIS, position=RECIRCULATION_BOUNDARY,
            extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
            return_reference_flow_m3_h=[12.]*8760))
    prepared = core.Prepared(AnnualDetailedAHU.model_validate(raw),case)
    previous = {'Z1':.012,'Z2':.008,'Z3':.005}
    outside = _ratio(10.,.50)
    target = _ratio(20.,.50)
    control = Hour(None,50.,MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.))
    for k in range(2):
        returned_x = (20.*previous['Z1']+24.*previous['Z2']+4.*outside)/48.
        supply_x = (35.*outside+12.*returned_x)/47.
        before = (100.*previous['Z1']+10.*outside+10.*supply_x)/120.
        removed = max(0.,1.204*120.*(before-target))
        assert (removed > 0.) == (k == 0)
        after = before-removed/(1.204*120.)
        result = core.hour(prepared,k=k,temperatures=dict.fromkeys(previous,20.),
            previous=previous,weather=case.zones[0].hours[744+k],local_humidity={'Z1':control})
        assert result['units']['U1']['ducted_recirculation']['return_humidity_ratio_kg_kg'] == pytest.approx(returned_x)
        assert result['rooms']['Z1']['local_residual_humidity']['removed_water_kg'] == pytest.approx(removed)
        assert result['rooms']['Z1']['actual_humidity_ratio_kg_kg'] == pytest.approx(after)
        assert result['water']['local_treatment_water_kg_h'] == pytest.approx(-removed)
        assert abs(result['water']['global_balance_residual_kg']) < 1e-11
        previous = {'Z1':after,'Z2':(100.*previous['Z2']+30.*supply_x)/130.,
            'Z3':(100.*previous['Z3']+5.*outside+supply_x)/106.}
        for zid,x in previous.items():
            assert result['rooms'][zid]['actual_humidity_ratio_kg_kg'] == pytest.approx(x)


@pytest.mark.parametrize('room_first',[False,True])
def test_local_device_reduces_its_own_critical_room_central_request(room_first):
    from backend import penb_detailed_ahu_core as core
    from backend.penb_detailed_ahu_models import AnnualDetailedAHU, RECIRCULATION_BOUNDARY
    from backend.penb_fitout_active_humidity import Hour
    from backend.penb_humidity_path import MaterialAbsorption
    from test_penb_detailed_ahu_core import source
    from test_penb_unit_treatment import steam_source
    from test_penb_active_ahu_annual import coil
    from test_penb_cooling_generation import interval

    case, profile, _ = source()
    raw = profile.model_dump(mode='json')
    raw['outdoor_relative_humidity_percent'] = [20.]*8760
    unit = raw['devices'][0]
    unit.update(unit_air_boundary=RECIRCULATION_BOUNDARY, supply_target_temperature_c=[24.]*8760,
        recirculation=dict(source_basis=BASIS,position=RECIRCULATION_BOUNDARY,
            extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
            return_reference_flow_m3_h=[12.]*8760),
        humidity_control='source_selected_critical_room',critical_room_id='Z1',
        cooling_coil=coil().model_dump(mode='json'),
        dehumidification_reheat_service='humidity',dehumidification_reheat_allocation_basis=BASIS,
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=1.,energy_carrier='electricity'),
        steam_generation=steam_source())
    unit['source'].update(cooling_method='EN16798-13-demand-following-air-compressor',
        cooling_source=interval()['compressor'])
    raw['zones'][0]['minimum_zone_rh_percent'] = [40.]*8760
    raw['humidity_dispatch_order'] = ['U1']
    prepared = core.Prepared(AnnualDetailedAHU.model_validate(raw),case)
    previous = dict.fromkeys(('Z1','Z2','Z3'),.006)
    outdoor = _ratio(22.,.20)
    returned = (44.*.006+4.*outdoor)/48.
    inlet = (35.*outdoor+12.*returned)/47.
    target = _ratio(20.,.40)
    rhs = 1.204*(100.*previous['Z1']+10.*outdoor)
    local = min(.02,max(0.,1.204*120.*target-rhs-1.204*10.*inlet)) if room_first else 0.
    requested_supply = (1.204*120.*target-rhs-local)/(1.204*10.)
    central = 1.204*47.*max(0.,requested_supply-inlet)
    assert central > 0.
    assert (local > 0.) == room_first
    result = core.hour(prepared,k=0,temperatures=dict.fromkeys(previous,20.),previous=previous,
        weather=case.zones[0].hours[744].model_copy(update={'temperature_c':22.}),
        local_humidity={'Z1':Hour(40.,None,MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.),
            (.02,0.) if room_first else None)})
    assert result['units']['U1']['requirements'] == []
    assert result['units']['U1']['generated_humidifier_water_kg'] == pytest.approx(central)
    assert result['rooms']['Z1']['local_residual_humidity']['added_water_kg'] == pytest.approx(local)
    assert result['rooms']['Z1']['actual_humidity_ratio_kg_kg'] == pytest.approx(target)
    assert abs(result['water']['global_balance_residual_kg']) < 1e-11
