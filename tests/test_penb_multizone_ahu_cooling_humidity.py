"""Year-long witness for one wet central register and one shared chiller."""
import math
from copy import deepcopy

import pytest

from backend import epb_building, penb_pipeline_calculation, penb_reference_calculation, penb_reference_ventilation
from backend import penb_cooling_generation as cooling_generation
from backend.models import Document, Room
from backend.penb_active_composition import physical_sha
from backend.penb_active_coupling import coupled_systems
from backend.penb_active_systems import ActiveSystems, METHOD
from backend.penb_assessment_calc import classification
from backend.penb_assessment_models import Generator
from backend.penb_active_ahu_models import digest
from backend.penb_detailed_ahu_models import (
    RECIRCULATION_BOUNDARY, RECIRCULATION_RECOVERY_BOUNDARY,
    RECIRCULATION_ROTARY_BOUNDARY, RECIRCULATION_LIQUID_BOUNDARY,
)
from backend.penb_document import DocumentData
from backend.penb_future_fitout import FutureFitout
from backend.penb_project_adapter import compile_project
from penb_examples import candidate
from test_penb_active_ahu_annual import basis, coil
from test_penb_ahu_frost_preheat import spec as preheater_spec
from test_penb_cooling_generation import interval
from test_penb_declared_profiles import register_profile_source
from test_penb_detailed_ahu_core import source, BASIS
from test_penb_detailed_heat_recovery import spec as plate_recovery
from test_penb_future_fitout import scope
from test_penb_other_heat_recovery import spec as moisture_recovery
from test_penb_liquid_loop_recovery import spec as liquid_recovery
from test_penb_liquid_loop_preheat45 import product as liquid_frost_recovery
from test_penb_rotary_heat_recovery import spec as rotary_recovery
from test_penb_rotary_indirect_preheat47 import product as rotary_frost_recovery
from test_penb_unit_treatment import steam_source


FROST_WINTER_C = (10., 10., 10., -15., -7., -10., -3., 10.)
FROST_WINTER_MINIMUM_RH = (30., 30., 30., 0., 0., 0., 0., 25.)


def _case(tmp_path, monkeypatch, *, reference_units=None, frost_weather=False, lower_winter_supply=False):
    native, profile, prescribed = source()
    ids = ('Z1', 'Z2', 'Z3')
    doc = Document(id='wet-ahu-shared-chiller', name='Wet AHU with zonal cooling', rooms=[
        Room(id=zid, name=zid, height=2.5, floor_boundary='outdoors',
            polygon=[(x, 0), (x+10, 0), (x+10, 4), (x, 4)])
        for zid, x in zip(ids, (0, 12, 24), strict=True)])
    cfg = candidate(doc)
    evidence, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg.zone_coupling = 'uncoupled_iso52016'
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=.95, distribution_efficiency=.8,
        emission_efficiency=1., auxiliary_active_w=0.)
    cfg.hot_water.enabled = False
    cfg.requirement_reference_regime = 'nzeb_2022'
    if reference_units:
        cfg.energy_reference_area_m2 = 120.
        cfg.document_data = DocumentData(source_basis=BASIS, municipality='Test', municipality_part='', street='',
            house_number='1', cadastral_territory='Test', parcel_numbers=['1'], predominant_use='Administrative',
            construction_period='Test', building_heritage_protected=False, territory_heritage_protected=False,
            building_description='Three zones of a synthetic office', external_conditioned_volume_m3=300.,
            zone_reference_areas_m2=dict.fromkeys(ids,40.), part_of_project_documentation=False)
    for zone in native.zones:
        use = cfg.zones[zone.id]
        use.profile_id = 'Adm1'
        use.residential = False
        use.cooling_enabled = zone.id != 'Z3'
        use.mechanical_ventilation = prescribed['zones'][zone.id]['mechanical_ventilation']
        use.temperature_control = zone.temperature_control
        if use.cooling_enabled:
            use.future_fitout = FutureFitout.model_validate(scope(evidence, cooling=dict(
                status='unspecified', cooling_distribution_boundary='inside' if zone.id == 'Z2' else 'outside',
                shared_ahu_cooling=dict(source_basis=evidence, generator_supply_c=7.,
                    source_ids={'actual':'U1', **(reference_units or {})},
                    network_boundary='constant_water_supply_branch_control_no_storage_or_separate_distribution_auxiliary'))))
    compiled = compile_project(doc, cfg)
    raw = native.model_dump(mode='json')
    areas = {}
    for z, original in zip(raw['zones'], compiled['actual'].zones, strict=True):
        witness = z['surfaces'][0]
        z['surfaces'] = [dict(witness, id=s.id, boundary='outdoors', area_m2=s.area_m2, hce_w_m2k=20.)
            for s in original.surfaces]
        areas[z['id']] = math.fsum(s.area_m2 for s in original.surfaces)
        cooled = z['id'] != 'Z3'
        z['cooling_capacity_w'] = 10000. if cooled else 0.
        for h in z['hours']:
            winter = h['hour_ending'] <= 8
            outside = FROST_WINTER_C[h['hour_ending']-1] if winter and frost_weather else (10. if winter else 30.)
            h.update(temperature_c=outside, heating_enabled=winter,
                cooling_enabled=cooled and not winter, internal_gains_w=0. if winter or not cooled else 500.)
    compiled['actual'] = epb_building.Building.model_validate(raw)
    services = compiled['services']
    for zid, operands in prescribed['zones'].items():
        meta = services['zones'][zid]
        meta.update({k:v for k,v in operands.items() if k != 'residential'})
        if reference_units:
            if operands['mechanical_ventilation']:
                meta['reference_outdoor_flow_m3_h'] = operands['outdoor_flow_m3_h']
            meta['reference_lighting_kwh'] = [0.]*8760
        gains = [500. if i%24 >= 8 and zid != 'Z3' else 0. for i in range(8760)]
        meta['lighting_kwh'] = [0.]*8760
        meta['base_internal_gains_w'] = gains
        meta['hourly_gain_sources_w'] = {key:[0.]*8760 for key in meta['hourly_gain_sources_w']}
        meta['hourly_gain_sources_w']['equipment'] = gains
    raw = profile.model_dump(mode='json')
    raw.update(physical_input_sha256=physical_sha(compiled['actual']), services_sha256=digest(services),
        outdoor_relative_humidity_percent=([15.]*8 + [30.]*8 + [65.]*8)*365, humidity_dispatch_order=['U1'])
    room = next(z for z in raw['zones'] if z['zone_id'] == 'Z2')
    # Steam injection is upstream of the heater. Enable it only in the mild
    # winter hours in this fixture, where the target can remain vapour.
    minimum_rh = list(FROST_WINTER_MINIMUM_RH) if frost_weather else ([25.]*8 if lower_winter_supply else [40.]*8)
    room.update(minimum_zone_rh_percent=(minimum_rh + [0.]*16)*365,
        maximum_zone_rh_percent=([100.]*16 + [55.]*8)*365)
    unit = raw['devices'][0]
    unit.update(supply_target_temperature_c=([12.7 if lower_winter_supply else 17.]*8 + [22.]*16)*365,
        humidity_control='source_selected_critical_room', critical_room_id='Z2',
        cooling_coil=coil().model_dump(mode='json'),
        humidifier=dict(kind='steam', source_basis=BASIS, maximum_water_kg_h=1., energy_carrier='electricity'),
        steam_generation=steam_source(), dehumidification_reheat_service='humidity', dehumidification_reheat_allocation_basis=BASIS)
    unit['source'].update(heating_distribution_efficiency=.9, cooling_distribution_efficiency=.85,
        cooling_method='EN16798-13-demand-following-air-compressor',
        cooling_source=dict(interval()['compressor'], rated_capacity_kw=20., rated_eer=4.,
            rated_evaporator_outlet_c=7., rated_condenser_inlet_c=35., minimum_outlet_c=7.))
    unit['source']['external_cooling_controls'].update(control_powers_kw=[.012], controls_operation_fraction=.5)
    active = ActiveSystems.model_validate(dict(method=METHOD, ahu={'actual':raw}))
    return cfg, compiled, active, areas


def _references(cfg, compiled, active, units):
    facts = {}
    for role in units:
        method = basis(role+' separate hourly wet reference')
        facts[role] = {zid:dict(purpose=role, zone_id=zid, residential=False, source_basis=method,
            **(dict(detailed_hourly_air_treatment_basis=method) if zid != 'Z3' else {})) for zid in cfg.zones}
    cfg.reference_ventilation_convention = penb_reference_ventilation.CurrentHeatingReferenceConvention.model_validate(
        dict(method=penb_reference_ventilation.CURRENT_METHOD, references=facts))
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022')
    profiles = active.model_dump(mode='json')['ahu']
    for role, unit_id in units.items():
        method = facts[role]['Z1']['source_basis']
        raw = deepcopy(profiles['actual'])
        raw.update(role=role, system_id=role+'-wet-AHU', humidity_dispatch_order=[unit_id],
            physical_input_sha256=physical_sha(refs[role]['case']))
        device = raw['devices'][0]
        device.update(physical_device_id=unit_id,
            supply_target_temperature_c=([17.]*8+[22. if role == 'classification' else 23.]*16)*365,
            reference_recovery_design=dict(method='CZ-reference-detailed-hourly-recovery-v1',
                role=role, source_basis=method, annual_heating_efficiency=.30),
            heat_recovery=moisture_recovery(source_basis=method, nominal_temperature_effectiveness=.30,
                velocity_factor_C2=(47./48.)**.4, nominal_moisture_effectiveness=.20),
            unit_air_boundary='all_outdoor_tight_OTHER_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater')
        for point in device['heat_recovery']['moisture_function']['points']:
            point['moisture_factor45b'] = 1.
        device['network']['physical_network_id'] = 'NET-'+unit_id
        device['steam_generation'].update(performance=dict(method='264-2020-Annex1-Table1-electric-steam-reference',
            role=role+'_reference', technology='electric_electrode_or_resistance_steam', carrier_selection_basis=method),
            energy_method=dict(method='source-declared-useful-output-to-electricity-input-ratio',
                useful_output_definition='ISO52016-produced-steam-latent-effect',
                input_definition='generator_electricity_including_declared_integrated_auxiliaries', definition_basis=method))
        device['source'].update(cooling_method='CZ-reference-constant-EER', cooling_source=None, reference_seasonal_eer=2.7)
        device['source']['external_cooling_controls']['control_powers_kw'] = []
        for side in ('supply_fan', 'extract_fan'):
            device[side].update(nominal_flow_m3_h=100. if role == 'classification' else 120.,
                per_fan_specific_power_ws_m3=1500.)
        profiles[role] = raw
    return refs, ActiveSystems.model_validate(dict(method=METHOD, ahu=profiles))


def test_wet_central_ahu_has_both_reference_books_through_module6(tmp_path, monkeypatch):
    units = {'classification':'U-class', 'requirement':'U-req'}
    cfg, compiled, actual, _ = _case(tmp_path, monkeypatch, reference_units=units)
    refs, active = _references(cfg, compiled, actual, units)
    active = _with_actual_recirculation(compiled, active, plate=True)
    result = penb_pipeline_calculation.calculate(compiled, cfg, active_systems=active, prepared_references=refs)
    actual_book = result['cases']['actual']['systems']
    assert all('recirculation_heat_recovery' in row['ahu_cooling_humidity_by_unit']['U1'] for row in actual_book['hourly'])
    actual_indicators = result['indicators']['actual']
    assert actual_indicators['delivered']['actual'] == pytest.approx(actual_book['annual_delivered_kwh']/120.)
    assert actual_indicators['nonrenewable_primary']['actual'] == pytest.approx(actual_book['annual_nonrenewable_primary_kwh']/120.)
    for role, key in [('classification','reference'), ('requirement','reference_requirement')]:
        case = result['cases'][key]
        air, book = case['current_ahu_result'], case['systems']
        assert air['all_requested_states_met'], air['requirements']
        assert book['active_systems_source_ports']['role'] == role
        assert len(book['hourly']) == 8760
        assert list(book['hourly'][0]['ahu_cooling_humidity_by_unit']) == [units[role]]
        delivered, primary = _assert_reference_hours(refs[role]['case'], case, units[role], role)
        area = compiled['energy_reference_area_m2']
        indicators = result['indicators']['actual'] if role == 'classification' else result['requirement_indicators']
        assert indicators['delivered']['reference'] == pytest.approx(delivered/area)
        assert indicators['nonrenewable_primary']['reference'] == pytest.approx(.60*primary/area)
    assert result['cases']['reference']['systems']['annual_delivered_kwh'] != pytest.approx(
        result['cases']['reference_requirement']['systems']['annual_delivered_kwh'])


def _humidity_ratio(temp, relative):
    partial = relative*611.2*math.exp(17.62*temp/(243.12+temp))
    return .622*partial/(101325.-partial)


def _assert_reference_hours(reference, case, unit_id, role):
    """Independent resistor, moisture recurrence and energy allocation."""
    air, book = case['current_ahu_result'], case['systems']
    assert air['moisture_network_audit']['maximum_global_balance_residual_kg'] < 1e-11
    flows = {'Z1':10., 'Z2':30., 'Z3':1.}
    background = {'Z1':10.*1.204*.279, 'Z2':0., 'Z3':5.*.34}
    temperature = {z.id:z.initial_temperature_c for z in reference.zones}
    previous_x = {'Z1':.006, 'Z2':.008, 'Z3':.005}
    conductance, capacity = {}, {}
    for zone in reference.zones:
        assert zone.internal_convective_fraction == 1.
        assert all(s.capacity_j_m2k == 0. and s.boundary == 'outdoors' for s in zone.surfaces)
        # Eliminate the massless surfaces with the shared radiant mean.
        # A unit indoor-outdoor difference yields the effective air-side H.
        faces = []
        for s in zone.surfaces:
            exterior = 1./(s.resistance_m2k_w+1./(s.hce_w_m2k+s.hre_w_m2k))
            faces.append((s.area_m2,s.hci_w_m2k,s.hri_w_m2k,s.hci_w_m2k+s.hri_w_m2k+exterior))
        radiant_mean = sum(a*hc/d for a,hc,hr,d in faces)/sum(a*(1.-hr/d) for a,hc,hr,d in faces)
        conductance[zone.id] = zone.thermal_bridges_w_k + sum(a*hc*(1.-(hc+hr*radiant_mean)/d)
            for a,hc,hr,d in faces)
        capacity[zone.id] = zone.floor_area_m2*165000./3600.
    rated = 100. if role == 'classification' else 120.
    fan = sum(1500.*q*(1.0547-2.5576*(q/rated)+3.6314*(q/rated)**2-1.1285*(q/rated)**3)/3600000.
        for q in (47.,48.))
    delivered = primary = 0.
    observed = set()
    for k in range(-744, 8760):
        mode = k%24//8
        outside = 30. if mode else 10.
        target = (22. if role == 'classification' else 23.) if mode else 17.
        xe = _humidity_ratio(outside, (.15,.30,.65)[mode])
        heat, cold = {}, {}
        for zone in reference.zones:
            zid = zone.id
            h = zone.hours[k+744]
            outdoor_loss = conductance[zid]+background[zid]
            supply_loss = flows[zid]*.34
            total = capacity[zid]+outdoor_loss+supply_loss
            rhs = capacity[zid]*temperature[zid]+outdoor_loss*outside+supply_loss*target+h.internal_gains_w
            heat[zid] = max(0.,total*h.heating_setpoint_c-rhs)/1000. if h.heating_enabled else 0.
            cold[zid] = max(0.,rhs-total*h.cooling_setpoint_c)/1000. if h.cooling_enabled else 0.
            temperature[zid] = (rhs+1000.*(heat[zid]-cold[zid]))/total
        return_c = (20.*temperature['Z1']+24.*temperature['Z2']+4.*outside)/48.
        return_x = (20.*previous_x['Z1']+24.*previous_x['Z2']+4.*xe)/48.
        inlet_c, inlet_x = .70*outside+.30*return_c, .80*xe+.20*return_x
        min_x = max(0., (130.*_humidity_ratio(temperature['Z2'],.40)-100.*previous_x['Z2'])/30.) if not mode else 0.
        max_x = (130.*_humidity_ratio(temperature['Z2'],.55)-100.*previous_x['Z2'])/30. if mode==2 else .5
        after_c = min(inlet_c,target)
        dry_surface = (after_c-.1*inlet_c)/.9
        dx = .9*max(0.,inlet_x-math.exp(11.9083-4110.34/(dry_surface+235.)))
        after_x = min(inlet_x-dx,max_x)
        if max_x < inlet_x:
            sat = (max_x-.1*inlet_x)/.9
            after_c = min(after_c,.1*inlet_c+.9*(4110.34/(11.9083-math.log(sat))-235.))
        supply_x = max(after_x,min_x)
        previous_x = {
            'Z1':(100.*previous_x['Z1']+10.*(xe+supply_x))/120.,
            'Z2':(100.*previous_x['Z2']+30.*supply_x)/130.,
            'Z3':(100.*previous_x['Z3']+5.*xe+supply_x)/106.,
        }
        if k < 0:
            continue
        mass = 47.*1.204
        cond = mass*(inlet_x-after_x)
        generated = mass*(supply_x-after_x)
        sensible = mass*(.000279*max(inlet_c-target,0.)+.680*dx)
        dehum = mass*(.000279*(min(inlet_c,target)-after_c)+.680*(inlet_x-dx-after_x))
        heater = mass*.000279*max(target-inlet_c,0.)
        reheat = mass*.000279*(min(target,inlet_c)-after_c)
        terminal_chill = {'Z1':cold['Z1']/.85, 'Z2':cold['Z2']/(.85*.85)}
        sensible_input = (sensible/.85+sum(terminal_chill.values()))/2.7
        dehum_input = dehum/(.85*.65)
        steam = generated*(2466000./3600000.)/.70
        heating_gas = (sum(heat.values())/(.88*.90)+heater/.90)/.92
        reheat_gas = reheat/(.90*.92)
        humidity = dehum_input+steam+reheat_gas
        delivered += heating_gas+sensible_input+humidity+fan
        primary += heating_gas+2.1*(sensible_input+humidity+fan)

        row = book['hourly'][k]
        port = row['ahu_cooling_humidity_by_unit'][unit_id]
        source = port['shared_cooling_source']
        unit = air['detailed_device_records'][unit_id][k]
        assert unit['heat_recovery']['selected_upstream_temperature_c'] == pytest.approx(inlet_c, abs=1e-7)
        assert unit['heat_recovery']['selected_upstream_humidity_ratio_kg_kg'] == pytest.approx(inlet_x, abs=1e-9)
        assert port['cooling_register_kwh'] == pytest.approx(dict(cooling=sensible,humidity=dehum), abs=1e-8)
        assert port['heating_register_kwh'] == pytest.approx(dict(heating=heater,humidity=reheat), abs=1e-8)
        assert port['condensed_water_kg'] == pytest.approx(cond, abs=1e-8)
        assert port['humidifier_water_kg'] == pytest.approx(generated, abs=1e-8)
        assert port['steam_electricity_kwh'] == pytest.approx(steam, abs=1e-8)
        assert source['source_count'] == 1
        assert source['source_extraction_kwh'] == pytest.approx((sensible+dehum)/.85+sum(terminal_chill.values()), abs=1e-8)
        assert source['source_electricity_kwh'] == pytest.approx(sensible_input+dehum_input, abs=1e-8)
        assert source['coil_electricity_by_use_kwh'] == pytest.approx(dict(cooling=sensible/.85/2.7,humidity=dehum_input), abs=1e-8)
        for zid in flows:
            assert row['ahu_cooling_humidity_room_needs'][zid] == pytest.approx(dict(heating_kwh=heat[zid],cooling_kwh=cold[zid]), abs=1e-8)
            assert air['zones'][zid]['hourly'][k]['actual_zone']['actual_humidity_ratio_kg_kg'] == pytest.approx(previous_x[zid], abs=1e-9)
            if zid in terminal_chill:
                assert source['terminals'][zid]['electricity_kwh'] == pytest.approx(terminal_chill[zid]/2.7, abs=1e-8)
        assert row['heating_kwh'] == pytest.approx(heating_gas, abs=1e-8)
        assert row['cooling_kwh'] == pytest.approx(sensible_input, abs=1e-8)
        assert row['humidity_kwh'] == pytest.approx(humidity, abs=1e-8)
        assert row['ventilation_kwh'] == pytest.approx(fan, abs=1e-9)
        assert row['delivered_kwh'] == pytest.approx(heating_gas+sensible_input+humidity+fan, abs=1e-8)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(
            heating_gas+reheat_gas+2.1*(sensible_input+dehum_input+steam+fan), abs=1e-8)
        if generated>0.:
            observed.add('steam')
        if sensible>0. and dehum>0. and reheat>0. and any(cold.values()):
            observed.add('wet_cooling_and_terminal_cooling')
    assert observed == {'steam','wet_cooling_and_terminal_cooling'}
    return delivered, primary


def _return_flow(hour):
    return (0., 12., 16., 12.)[hour%4]


def _with_actual_recirculation(compiled, active, *, plate=False, frost_method=None,
        rotary=False, rotor_speed=False, liquid=False, controlled_liquid=False):
    services = compiled['services']
    for zid, flow in {'Z1':6., 'Z2':19.}.items():
        services['zones'][zid].update(outdoor_flow_m3_h=[flow]*8760, mechanical_flow_m3_h=[flow]*8760)
    raw = active.model_dump(mode='json')
    services_sha = digest(services)
    for profile in raw['ahu'].values():
        profile['services_sha256'] = services_sha
    unit = raw['ahu']['actual']['devices'][0]
    boundary = RECIRCULATION_RECOVERY_BOUNDARY if plate else RECIRCULATION_BOUNDARY
    if rotary:
        boundary = RECIRCULATION_ROTARY_BOUNDARY
    if liquid:
        boundary = RECIRCULATION_LIQUID_BOUNDARY
    unit.update(unit_air_boundary=boundary, recirculation=dict(source_basis=BASIS,
        position=boundary, extract_fan_heat_boundary='source_declared_no_extract_fan_heat_to_air',
        return_reference_flow_m3_h=[_return_flow(n) for n in range(8760)]))
    if plate:
        unit['heat_recovery'] = plate_recovery(nominal_temperature_effectiveness=.22)
        if frost_method and frost_method != 'DIRECT':
            protection = dict(method=frost_method, source_basis=BASIS, minimum_exhaust_leaving_temperature_c=15.)
            if frost_method == 'INDIRECT_BYPASS':
                protection['indirect_limit_interpretation'] = 'printed48c'
            else:
                protection['preheater'] = preheater_spec(maximum_electric_input_kw=.5)
            unit['heat_recovery'] = plate_recovery(nominal_temperature_effectiveness=.22,
                heat_recovery_control='controlled_bypass', frost_protection=protection)
    if rotary:
        unit['heat_recovery'] = rotary_recovery(nominal_temperature_effectiveness=.22,
            nominal_moisture_effectiveness=.1 if frost_method else .2,
            rotor_operation_fraction=[0. if n%6 == 0 else 1. for n in range(8760)])
        if rotor_speed:
            unit['heat_recovery'].update(heat_recovery_control='SPEED_from_defining_D1',
                speed_solution='D1_defining_relation_real_root_source_review_required', speed_solution_basis=BASIS)
        if frost_method == 'INDIRECT_PREHEAT':
            unit['heat_recovery'] = rotary_frost_recovery(speed=rotor_speed,
                air_boundary=unit['heat_recovery']['air_boundary'],
                nominal_temperature_effectiveness=.22, nominal_moisture_effectiveness=.1,
                rotor_operation_fraction=unit['heat_recovery']['rotor_operation_fraction'])
            unit['heat_recovery']['frost_protection'].update(minimum_exhaust_leaving_temperature_c=10.,
                preheater=preheater_spec(maximum_electric_input_kw=.5))
    if frost_method == 'DIRECT':
        unit['heat_recovery']['frost_protection'] = dict(method='DIRECT', source_basis=BASIS,
            direct_lower_outdoor_limit_c=-10., direct_upper_outdoor_limit_c=-3.,
            direct_effectiveness_at_minus15=.08, direct_effectiveness_at_minus7=.12,
            minimum_exhaust_leaving_temperature_c=0.)
    if liquid:
        arguments = dict(nominal_temperature_effectiveness=.22, specific_pump_energy=.32,
            maximum_recovery_output_kw=.06, minimum_pump_part_load=.35,
            pump_enabled=[n%6 != 0 for n in range(8760)],
            heat_recovery_control='controlled_liquid_loop' if controlled_liquid else 'NO_CTRL')
        if frost_method == 'INDIRECT_PREHEAT':
            arguments.update(maximum_recovery_output_kw=.5, maximum_free_recovery_output_kw=.2)
            unit['heat_recovery'] = liquid_frost_recovery(**arguments)
            unit['heat_recovery']['frost_protection'].update(minimum_exhaust_leaving_temperature_c=15.,
                preheater=preheater_spec(maximum_electric_input_kw=.5))
        else:
            unit['heat_recovery'] = liquid_recovery(**arguments)
    return ActiveSystems.model_validate(raw)


@pytest.mark.parametrize(('air_path', 'frost_method'), [
    pytest.param('outdoor_air', None, id='outdoor_air'),
    pytest.param('recirculated', None, id='recirculated'),
    pytest.param('recirculated_plate', None, id='recirculated_plate'),
    pytest.param('recirculated_plate', 'DIRECT', id='recirculated_plate_direct_defrost'),
    pytest.param('recirculated_plate', 'INDIRECT_BYPASS', id='recirculated_plate_indirect_bypass'),
    pytest.param('recirculated_plate', 'INDIRECT_PREHEAT', id='recirculated_plate_indirect_preheat'),
    pytest.param('recirculated_rotary', None, id='recirculated_rotary'),
    pytest.param('recirculated_rotary_speed', None, id='recirculated_rotary_speed'),
    pytest.param('recirculated_rotary', 'DIRECT', id='recirculated_rotary_direct_defrost'),
    pytest.param('recirculated_rotary', 'INDIRECT_PREHEAT', id='recirculated_rotary_indirect_preheat'),
    pytest.param('recirculated_rotary_speed', 'INDIRECT_PREHEAT', id='recirculated_rotary_speed_indirect_preheat'),
    pytest.param('recirculated_liquid', None, id='recirculated_liquid'),
    pytest.param('recirculated_liquid_controlled', None, id='recirculated_liquid_controlled'),
    pytest.param('recirculated_liquid_controlled', 'INDIRECT_PREHEAT', id='recirculated_liquid_indirect_preheat'),
])
def test_wet_central_ahu_and_shared_sources_close_hourly_through_module6(tmp_path, monkeypatch, record_property, air_path, frost_method):
    direct_defrost = frost_method == 'DIRECT'
    bypass_frost = frost_method == 'INDIRECT_BYPASS'
    preheat_frost = frost_method == 'INDIRECT_PREHEAT'
    rotor_speed = air_path == 'recirculated_rotary_speed'
    liquid = air_path in ('recirculated_liquid', 'recirculated_liquid_controlled')
    controlled_liquid = air_path == 'recirculated_liquid_controlled'
    lower_winter_supply = rotor_speed or controlled_liquid
    cfg, compiled, active, areas = _case(tmp_path, monkeypatch,
        frost_weather=bool(frost_method), lower_winter_supply=lower_winter_supply)
    recirculated = air_path != 'outdoor_air'
    plate = air_path == 'recirculated_plate'
    rotary = air_path in ('recirculated_rotary', 'recirculated_rotary_speed')
    rotary_preheat = rotary and preheat_frost
    has_recovery = plate or rotary or liquid
    if recirculated:
        active = _with_actual_recirculation(compiled, active, plate=plate, frost_method=frost_method,
            rotary=rotary, rotor_speed=rotor_speed, liquid=liquid, controlled_liquid=controlled_liquid)
    # Count physical generation, not recipient copies or reporting records.
    # The existing loss-coupling passes each own one complete source book.
    source_calls = 0
    original_generation = cooling_generation.calculate
    def count_source(*args, **kwargs):
        nonlocal source_calls
        source_calls += 1
        return original_generation(*args, **kwargs)
    monkeypatch.setattr(cooling_generation, 'calculate', count_source)
    source_input = (active.model_dump_json(), cfg.model_dump_json(), deepcopy(compiled['services']))
    case = coupled_systems(compiled['actual'], compiled['services'], cfg, active_systems=active, compiled=compiled)
    air, book = case['current_ahu_result'], case['systems']
    assert source_calls == 8760*case['recoverable_loss_iterations']
    assert (active.model_dump_json(), cfg.model_dump_json(), compiled['services']) == source_input
    assert air['all_requested_states_met'], air['requirements']
    assert len(book['hourly']) == 8760
    assert air['moisture_network_audit']['maximum_global_balance_residual_kg'] < 1e-11

    def water_ratio(temp, relative):
        partial = relative * 611.2 * math.exp(17.62*temp/(243.12+temp))
        return .622*partial/(101325.-partial)

    flows = {'Z1': 10., 'Z2': 30., 'Z3': 1.}
    background = {'Z1': 10.*1.204*.279, 'Z2': 0., 'Z3': 5.*.34}
    # Zero envelope mass, with the sole sensible state at the air node.
    temperature = dict.fromkeys(flows, 20.)
    capacity_w_k = 40.*10000./3600.
    previous_water = {'Z1':.006, 'Z2':.008, 'Z3':.005}
    unit_mass = 47.*1.204
    gas_total = electricity_total = cooling_total = humidity_total = 0.
    boiler_heating_total = boiler_reheat_total = steam_total = ventilation_total = 0.
    observed_modes = set()
    recovery_directions = set()
    defrost_hours = dict.fromkeys((-15., -10., -7., -3.), 0)
    frost_active_hours = 0
    rotor_modes = set()
    rotary_water_directions = set()
    pump_modes = set()
    preheat_with_stopped_pump = 0
    for n in range(-744, 8760):
        mode = n%24//8
        outside = (10., 30., 30.)[mode]
        if frost_method and mode == 0:
            outside = FROST_WINTER_C[n%24]
        supply = (12.7 if lower_winter_supply else 17., 22., 22.)[mode]
        xe = water_ratio(outside, (.15, .30, .65)[mode])
        heat, cold = {}, {}
        for zid, flow in flows.items():
            conductance = areas[zid]/(1./2.5+1.+1./20.) + background[zid]
            ventilation = flow*.34
            gain = 500. if mode and zid != 'Z3' else 0.
            rhs = capacity_w_k*temperature[zid] + conductance*outside + ventilation*supply + gain
            total = capacity_w_k+conductance+ventilation
            heat[zid] = max(total*20.-rhs, 0.)/1000. if mode == 0 else 0.
            cold[zid] = max(rhs-total*26., 0.)/1000. if mode and zid != 'Z3' else 0.
            temperature[zid] = (rhs + 1000.*(heat[zid]-cold[zid]))/total

        returned = _return_flow(n) if recirculated else 0.
        fresh_fraction = (47.-returned)/47.
        return_c = (20.*temperature['Z1']+24.*temperature['Z2']+4.*outside)/48.
        return_x = (20.*previous_water['Z1']+24.*previous_water['Z2']+4.*xe)/48.
        fresh_flow, exhaust_flow = 47.-returned, 48.-returned
        fresh_after_plate = outside
        fresh_after_recovery_x = xe
        transferred_water = 0.
        rotor_electricity = 0.
        pump_electricity = 0.
        core_inlet = outside
        frost_electricity = 0.
        frost_limited = False
        if has_recovery:
            efficiency = .22*(exhaust_flow/fresh_flow)**.4
            if liquid:
                pump_enabled = n%6 != 0
                if not pump_enabled:
                    efficiency = 0.
            if rotary:
                rpm = 20. if n%6 else 0.
                rotation = 1.0182-.0352*(1.+.276)**(-2.7) if rpm else 0.
                if rotor_speed or rotary_preheat:
                    core_target = (47.*supply-returned*return_c)/fresh_flow
                    required_recovery_c = core_target
                    if rotary_preheat:
                        full_temperature = outside+efficiency*rotation*(return_c-outside)
                        if outside < return_c and outside < core_target:
                            required_recovery_c = min(core_target, full_temperature)
                        elif outside > return_c and outside > core_target:
                            required_recovery_c = max(core_target, full_temperature)
                        else:
                            required_recovery_c = outside
                if rotor_speed and rpm:
                    required_factor = ((required_recovery_c-outside)/(return_c-outside)/efficiency
                        if return_c != outside else 0.)
                    if required_factor <= 0.:
                        rpm = rotation = 0.
                    elif required_factor < rotation:
                        rpm = 20.*((.0352/(1.0182-required_factor))**(1./2.7)-.276)
                        rotation = required_factor
                efficiency *= rotation
                moisture_efficiency = 0.
                if rpm:
                    potential = max(0., 16.4*(return_x-water_ratio(outside, 1.))+.918)
                    flow_factor = 1.-.1*exhaust_flow/fresh_flow
                    velocity_factor = -.098*(2.*fresh_flow/100.-1.5)+1.
                    moisture_rotation = max(0., 1.0533-80000.*(rpm+15.)**(-4.))
                    nominal_moisture = .1 if frost_method else .2
                    moisture_efficiency = nominal_moisture*potential*flow_factor*velocity_factor*moisture_rotation
                fresh_after_recovery_x += moisture_efficiency*(return_x-xe)
                transferred_water = fresh_flow*1.204*(fresh_after_recovery_x-xe)
                rotor_electricity = .12*rpm/20.
            if direct_defrost:
                efficiency = {-15.:.08, -10.:.12, -7.:.12}.get(outside, efficiency)
                if rotary and not rpm:
                    efficiency = 0.
            if rotary_preheat:
                exhaust_allowance = max(0., return_c-10.)*fresh_flow/exhaust_flow
                requested_frost_c = required_recovery_c-exhaust_allowance
                core_inlet = max(outside, requested_frost_c)
                frost_electricity = fresh_flow*1.204*.000279*(core_inlet-outside)
                assert frost_electricity <= .5
                frost_limited = frost_electricity > 0.
                fresh_after_plate = core_inlet+efficiency*(return_c-core_inlet)
            elif bypass_frost or preheat_frost or controlled_liquid:
                core_target = (47.*supply-returned*return_c)/fresh_flow
                # Use the printed fresh/exhaust ratio in 47b and 48c.
                exhaust_allowance = max(0., return_c-15.)*fresh_flow/exhaust_flow
                if preheat_frost:
                    requested_frost_c = core_target-exhaust_allowance
                    core_inlet = max(outside, requested_frost_c)
                    frost_electricity = fresh_flow*1.204*.000279*(core_inlet-outside)
                    assert frost_electricity <= .5
                    frost_limited = frost_electricity > 0.
                full_exchange = core_inlet+efficiency*(return_c-core_inlet)
                if return_c > core_inlet:
                    allowed = max(core_inlet, core_target)
                    if bypass_frost:
                        frost_limited = core_inlet+exhaust_allowance < min(allowed, full_exchange)
                        allowed = min(allowed, core_inlet+exhaust_allowance)
                    fresh_after_plate = min(full_exchange, allowed)
                else:
                    fresh_after_plate = max(full_exchange, min(core_inlet, core_target))
            else:
                fresh_after_plate += efficiency*(return_c-outside)
            if liquid:
                free_heat = fresh_flow*1.204*.000279*(fresh_after_plate-core_inlet)
                formal_heat = free_heat+frost_electricity
                maximum_output = .5 if preheat_frost else .06
                pump_part_load = max(.35, formal_heat/maximum_output)
                pump_electricity = fresh_flow*.00032*pump_part_load**2.5 if pump_enabled else 0.
        inlet_c = fresh_fraction*fresh_after_plate + returned/47.*return_c
        inlet_x = fresh_fraction*fresh_after_recovery_x + returned/47.*return_x
        last_water = previous_water['Z2']
        min_rh = FROST_WINTER_MINIMUM_RH[n%24]/100. if frost_method and mode == 0 else (.25 if lower_winter_supply else .40)
        min_x = max(0., (130.*water_ratio(temperature['Z2'], min_rh)-100.*last_water)/30.) if mode == 0 else 0.
        max_x = (130.*water_ratio(temperature['Z2'], .55)-100.*last_water)/30. if mode == 2 else .5
        bypass = .1
        surface_dry = (min(supply,inlet_c)-bypass*inlet_c)/(1.-bypass)
        uncontrolled_dx = max(0., (inlet_x-math.exp(11.9083-4110.34/(surface_dry+235.)))*(1.-bypass))
        after_x = min(inlet_x-uncontrolled_dx, max_x)
        after_c = min(inlet_c, supply)
        if max_x < inlet_x:
            saturation_x = (max_x-bypass*inlet_x)/(1.-bypass)
            wet_surface = 4110.34/(11.9083-math.log(saturation_x))-235.
            after_c = min(after_c, bypass*inlet_c+(1.-bypass)*wet_surface)
        water_added = unit_mass*max(min_x-after_x, 0.)
        condensed = unit_mass*(inlet_x-after_x)
        supply_x = max(after_x, min_x)
        previous_water = {
            'Z1':(100.*previous_water['Z1']+10.*(xe+supply_x))/120.,
            'Z2':(100.*last_water+30.*supply_x)/130.,
            'Z3':(100.*previous_water['Z3']+5.*xe+supply_x)/106.,
        }
        if n < 0:
            continue

        sensible = unit_mass*(.000279*(inlet_c-min(supply, inlet_c)) + .680*uncontrolled_dx)
        humidity_cold = unit_mass*(.000279*(min(supply, inlet_c)-after_c) + .680*(inlet_x-uncontrolled_dx-after_x))
        heater = unit_mass*.000279*max(supply-inlet_c, 0.)
        reheat = unit_mass*.000279*max(min(supply, inlet_c)-after_c, 0.)
        coil_extraction = (sensible+humidity_cold)/.85
        terminal_extraction = {'Z1': cold['Z1']/.85, 'Z2': cold['Z2']/(.85*.85)}
        extraction = coil_extraction + sum(terminal_extraction.values())
        # Eq. 20c at 7 °C outlet, with the product's 20 °C condenser minimum.
        if outside < 7.:
            assert extraction == 0.
        electricity = extraction*(max(20., outside)-7.)/(4.*(35.-7.)) + .006
        latent_electricity = electricity*(humidity_cold/.85)/extraction if extraction else 0.
        steam = .680*water_added
        ventilation_electricity = (47.+48.)*800./3600000. + frost_electricity + rotor_electricity + pump_electricity
        room_gas = sum(heat.values())/(.8*.95)
        heat_gas = heater/(.9*.95)
        reheat_gas = reheat/(.9*.95)
        gas = room_gas+heat_gas+reheat_gas
        total_electricity = electricity+steam+ventilation_electricity
        gas_total += gas
        electricity_total += total_electricity
        cooling_total += electricity-latent_electricity
        humidity_total += latent_electricity+steam+reheat_gas
        boiler_heating_total += room_gas+heat_gas
        boiler_reheat_total += reheat_gas
        steam_total += steam
        ventilation_total += ventilation_electricity

        row = book['hourly'][n]
        port, = row['ahu_cooling_humidity_by_unit'].values()
        if recirculated:
            mixing = port['recirculation']
            assert mixing == pytest.approx(dict(outdoor_intake_m3_h=47.-returned, recirculated_m3_h=returned,
                exhaust_m3_h=48.-returned, outdoor_supply_fraction=fresh_fraction, mixed_temperature_c=inlet_c,
                mixed_humidity_ratio_kg_kg=inlet_x, return_temperature_c=return_c, return_humidity_ratio_kg_kg=return_x,
                supply_volume_balance_error_m3_h=0., extract_volume_balance_error_m3_h=0.), abs=1e-9)
            unit = air['detailed_device_records']['U1'][n]
            assert unit['actual_unit_supply_m3_h'] == pytest.approx(47.)
            assert unit['actual_unit_extract_m3_h'] == pytest.approx(48.)
            assert unit['air_distribution']['outside_supply_leak_m3_h'] == pytest.approx(6.)
            assert unit['air_distribution']['outside_extract_intake_m3_h'] == pytest.approx(4.)
            assert air['moisture_network_audit']['hourly'][n]['actual_source_treatment_water_kg_h'] == pytest.approx(
                water_added-condensed, abs=1e-9)
            if has_recovery:
                recovered = fresh_flow*1.204*.000279*(fresh_after_plate-core_inlet)
                exhaust_c = return_c-recovered/(exhaust_flow*1.204*.000279)
                recovery_port = dict(
                    actual_core_supply_m3_h=fresh_flow, actual_core_extract_m3_h=exhaust_flow,
                    selected_upstream_temperature_c=fresh_after_plate, extract_after_recovery_temperature_c=exhaust_c,
                    signed_recovered_sensible_heat_kwh=recovered+frost_electricity, water_transfer_kg_h=transferred_water)
                if preheat_frost:
                    recovery_port.update(actual_free_extract_recovery_sensible_heat_kwh=recovered,
                        frost_preheater_electricity90_kwh=frost_electricity)
                    heater_record = unit['heat_recovery']['frost_preheater']
                    assert heater_record['requested_frost_inlet_temperature_c'] == pytest.approx(requested_frost_c)
                    assert heater_record['actual_after_preheater_temperature_c'] == pytest.approx(core_inlet)
                if rotary:
                    recovery_port.update(rotor_auxiliary_electricity88a_kwh=rotor_electricity,
                        signed_recovered_latent_heat_kwh=.680*transferred_water)
                    rotor_modes.add('stopped' if not rpm else 'maximum' if rpm == 20. else 'modulating')
                    if abs(transferred_water) > 1e-10:
                        rotary_water_directions.add('extract_to_supply' if transferred_water > 0. else 'supply_to_extract')
                    assert unit['heat_recovery']['actual_rotor_speed_rpm'] == pytest.approx(rpm, abs=1e-10)
                    assert unit['heat_recovery']['water_exchange_residual_kg_h'] == pytest.approx(0., abs=1e-12)
                if liquid:
                    recovery_port.update(pump_auxiliary_electricity88b_kwh=pump_electricity,
                        actual_pump_part_load88b=pump_part_load)
                    pump_modes.add('off' if not pump_enabled else 'minimum' if pump_part_load == .35 else 'load')
                    assert unit['heat_recovery']['pump_enabled'] is pump_enabled
                    if preheat_frost:
                        preheat_with_stopped_pump += int(not pump_enabled and frost_electricity > 0.)
                        assert abs(recovered) <= .2
                        assert abs(recovered+frost_electricity) <= .5
                    else:
                        assert abs(recovered) <= .06
                assert port['recirculation_heat_recovery'] == pytest.approx(recovery_port, abs=1e-9)
                assert unit['heat_recovery']['selected_upstream_humidity_ratio_kg_kg'] == pytest.approx(fresh_after_recovery_x)
                exhaust_x = return_x-transferred_water/(exhaust_flow*1.204)
                assert unit['heat_recovery']['extract_after_recovery_humidity_ratio_kg_kg'] == pytest.approx(exhaust_x)
                assert unit['heat_recovery']['heat_exchange_residual_kwh'] == pytest.approx(0., abs=1e-12)
                if bypass_frost or preheat_frost:
                    assert exhaust_c >= (10. if rotary_preheat else 15.)-1e-9
                    assert unit['heat_recovery']['required_core_supply_temperature_c'] == pytest.approx(core_target)
                    frost_active_hours += int(frost_limited and returned > 0.)
                    if rotary_preheat:
                        request = unit['heat_recovery']['rotary_indirect_preheat_request34']['required34']
                        assert request['required_HR_supply_temperature_c'] == pytest.approx(required_recovery_c, abs=1e-10)
                        assert unit['heat_recovery']['rotary_indirect_preheat_control']['literal_D2_ODApreh_temperature_c'] == outside
                if direct_defrost:
                    assert unit['heat_recovery']['actual_temperature_effectiveness'] == pytest.approx(efficiency)
                    if outside in defrost_hours:
                        defrost_hours[outside] += 1
                if returned and abs(recovered)>1e-9:
                    recovery_directions.add('preheat' if recovered>0. else 'precool')
        assert set(port['recipient_zone_ids']) == set(row['ahu_cooling_humidity_room_needs']) == set(flows)
        chiller = port['shared_cooling_source']
        assert chiller['source_count'] == 1
        assert chiller['source_extraction_kwh'] == pytest.approx(extraction, abs=1e-9)
        assert chiller['source_electricity_kwh'] == pytest.approx(electricity, abs=1e-9)
        assert chiller['coil_extraction_kwh'] == pytest.approx(coil_extraction, abs=1e-9)
        assert chiller['coil_electricity_by_use_kwh']['humidity'] == pytest.approx(latent_electricity, abs=1e-9)
        assert port['cooling_register_kwh'] == pytest.approx(dict(cooling=sensible, humidity=humidity_cold), abs=1e-9)
        assert port['heating_register_kwh'] == pytest.approx(dict(heating=heater, humidity=reheat), abs=1e-9)
        assert port['humidity_reheat_source_output_kwh'] == pytest.approx(reheat/.9, abs=1e-9)
        assert port['humidifier_water_kg'] == pytest.approx(water_added, abs=1e-9)
        assert port['condensed_water_kg'] == pytest.approx(condensed, abs=1e-9)
        assert port['steam_electricity_kwh'] == pytest.approx(steam, abs=1e-9)
        for zid in flows:
            zone = case['thermal']['hourly'][n]['zones'][zid]
            assert zone['air_temperature_c'] == pytest.approx(temperature[zid], abs=1e-7)
            assert row['ahu_cooling_humidity_room_needs'][zid] == pytest.approx(dict(heating_kwh=heat[zid], cooling_kwh=cold[zid]), abs=1e-9)
            assert air['bound_supply_by_zone'][zid].eligible_flow_m3_h[n] == pytest.approx(flows[zid])
            if recirculated:
                room = air['zones'][zid]['hourly'][n]
                assert room['actual_fresh_flow_m3_h'] == pytest.approx(flows[zid]*fresh_fraction)
                assert room['actual_recirculated_flow_m3_h'] == pytest.approx(flows[zid]*returned/47.)
                assert room['actual_zone']['actual_humidity_ratio_kg_kg'] == pytest.approx(previous_water[zid], abs=1e-9)
            if zid in terminal_extraction:
                terminal = chiller['terminals'][zid]
                terminal_electricity = electricity*terminal_extraction[zid]/extraction if extraction else 0.
                assert terminal == pytest.approx(dict(source_extraction_kwh=terminal_extraction[zid],
                    electricity_kwh=terminal_electricity), abs=1e-9)
        assert row['heating_kwh'] == pytest.approx(room_gas+heat_gas, abs=1e-9)
        assert row['cooling_kwh'] == pytest.approx(electricity-latent_electricity, abs=1e-9)
        assert row['humidity_kwh'] == pytest.approx(latent_electricity+steam+reheat_gas, abs=1e-9)
        assert row['ventilation_kwh'] == pytest.approx(ventilation_electricity, abs=1e-10)
        assert row['delivered_kwh'] == pytest.approx(gas+total_electricity, abs=1e-9)
        assert row['nonrenewable_primary_kwh'] == pytest.approx(gas+2.1*total_electricity, abs=1e-9)
        if recirculated and not returned:
            continue
        if water_added > 0.:
            observed_modes.add('humidification')
        if sensible > 0. and humidity_cold == 0. and cold['Z2'] > 0.:
            observed_modes.add('dry_cooling')
        if sensible > 0. and humidity_cold > 0. and reheat > 0. and cold['Z2'] > 0.:
            observed_modes.add('wet_cooling_reheat')

    assert observed_modes == {'humidification', 'dry_cooling', 'wet_cooling_reheat'}
    if has_recovery:
        assert recovery_directions == {'preheat', 'precool'}
    if rotary:
        assert rotor_modes == ({'stopped', 'modulating', 'maximum'} if rotor_speed else {'stopped', 'maximum'})
        assert rotary_water_directions == {'extract_to_supply', 'supply_to_extract'}
    if liquid:
        assert pump_modes == {'off', 'minimum', 'load'}
        if preheat_frost:
            assert preheat_with_stopped_pump > 0
    if direct_defrost:
        assert defrost_hours == dict.fromkeys(defrost_hours, 365)
    if bypass_frost or preheat_frost:
        assert 0 < frost_active_hours < 8760
    assert book['carriers']['gas'] == pytest.approx(gas_total)
    assert book['carriers']['electricity'] == pytest.approx(electricity_total)
    # One boiler covers room heating, AHU heating and humidity reheat. There
    # is no second fuel charge in the humidity or recipient-zone ledgers.
    gas_uses = book['carrier_end_uses_kwh']['gas']
    assert gas_uses['heating'] == pytest.approx(boiler_heating_total, abs=1e-8)
    assert gas_uses['humidity'] == pytest.approx(boiler_reheat_total, abs=1e-8)
    assert math.fsum(gas_uses.values()) == pytest.approx(gas_total, abs=1e-8)
    electric_uses = book['carrier_end_uses_kwh']['electricity']
    assert electric_uses['cooling'] == pytest.approx(cooling_total, abs=1e-8)
    assert electric_uses['humidity'] == pytest.approx(humidity_total-boiler_reheat_total, abs=1e-8)
    assert electric_uses['ventilation'] == pytest.approx(ventilation_total, abs=1e-8)
    assert math.fsum(electric_uses.values()) == pytest.approx(electricity_total, abs=1e-8)
    assert book['maximum_carrier_use_balance_error_kwh'] < 1e-10
    assert sum(month['delivered_kwh'] for month in book['monthly']) == pytest.approx(gas_total+electricity_total)
    assert sum(month['nonrenewable_primary_kwh'] for month in book['monthly']) == pytest.approx(gas_total+2.1*electricity_total)
    area = compiled['energy_reference_area_m2']
    # Exercise the actual side of Module 6. The comparator is deliberately
    # a fixed synthetic scalar book, with no claim about reference design.
    comparator = dict(annual_delivered_kwh=10000., end_uses={use:1000. for use in book['end_uses']},
        zones={zid:dict(cooling_kwh=1000.) for zid in flows})
    indicators = classification(book, comparator, area, reference_primary=14000., mean_u_actual=.4, mean_u_reference=.3)
    assert indicators['cooling']['actual'] == pytest.approx(cooling_total/area)
    assert indicators['humidity']['actual'] == pytest.approx(humidity_total/area)
    assert indicators['delivered']['actual'] == pytest.approx((gas_total+electricity_total)/area)
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx((gas_total+2.1*electricity_total)/area)
    for key, value in dict(evaluated_hours=8760, warmup_hours=744,
            source_calls=source_calls, coupling_passes=case['recoverable_loss_iterations'],
            gas_kwh=gas_total, electricity_kwh=electricity_total,
            boiler_heating_kwh=boiler_heating_total, boiler_humidity_reheat_kwh=boiler_reheat_total,
            steam_electricity_kwh=steam_total, ventilation_electricity_kwh=ventilation_total,
            cooling_kwh=cooling_total, humidity_kwh=humidity_total,
            water_balance_max_residual_kg=air['moisture_network_audit']['maximum_global_balance_residual_kg'],
            delivered_kwh_m2=indicators['delivered']['actual'],
            primary_kwh_m2=indicators['nonrenewable_primary']['actual']).items():
        record_property(key, value)


@pytest.mark.parametrize('recovery_type', ['plate', 'rotary', 'liquid'])
def test_wet_recirculated_recovery_reports_insufficient_frost_preheater_power(tmp_path, monkeypatch, recovery_type):
    from backend import penb_detailed_ahu_core as core
    from backend.penb_detailed_ahu_models import AnnualDetailedAHU

    _, compiled, active, _ = _case(tmp_path, monkeypatch, frost_weather=True)
    active = _with_actual_recirculation(compiled, active, plate=recovery_type == 'plate',
        rotary=recovery_type == 'rotary', liquid=recovery_type == 'liquid',
        controlled_liquid=recovery_type == 'liquid', frost_method='INDIRECT_PREHEAT')
    raw = active.ahu['actual'].model_dump(mode='json')
    raw['devices'][0]['heat_recovery']['frost_protection']['preheater']['maximum_electric_input_kw'] = .001
    prepared = core.Prepared(AnnualDetailedAHU.model_validate(raw), compiled['actual'])
    result = core.hour(prepared, k=3, temperatures=dict.fromkeys(('Z1', 'Z2', 'Z3'), 20.),
        previous=dict.fromkeys(('Z1', 'Z2', 'Z3'), .001),
        weather=compiled['actual'].zones[0].hours[747])
    unit = result['units']['U1']
    heater = unit['heat_recovery']['frost_preheater']
    assert heater['actual_useful_heat_kwh'] == heater['electricity90_kwh'] == .001
    assert heater['unmet_useful_heat_kwh'] > 0.
    assert 'actual_frost_preheater_capacity_or_runtime_target_unmet' in unit['requirements']
    assert heater['preheater_air_electric_first_law_residual_kwh'] == pytest.approx(0., abs=1e-12)
    # The downstream heater supplies its remaining temperature rise. The frost
    # heater's electricity enters ventilation only once, even when undersized.
    assert unit['actual_supply_temperature_c'] == pytest.approx(17.)
    rotor_input = unit['heat_recovery'].get('rotor_auxiliary_electricity88a_kwh', 0.)
    pump_input = unit['heat_recovery'].get('pump_auxiliary_electricity88b_kwh', 0.)
    assert unit['auxiliary_ventilation_electricity_kwh'] == pytest.approx(.001+rotor_input+pump_input)


def test_wet_recirculated_rotor_rejects_supersaturated_inlet(tmp_path, monkeypatch):
    from backend import penb_detailed_ahu_core as core
    from backend.penb_detailed_ahu_models import AnnualDetailedAHU

    _, compiled, active, _ = _case(tmp_path, monkeypatch, frost_weather=True)
    active = _with_actual_recirculation(compiled, active, rotary=True, frost_method='DIRECT')
    raw = active.ahu['actual'].model_dump(mode='json')
    raw['devices'][0]['heat_recovery']['nominal_moisture_effectiveness'] = .9
    prepared = core.Prepared(AnnualDetailedAHU.model_validate(raw), compiled['actual'])
    with pytest.raises(ValueError, match='přesycený'):
        core.hour(prepared, k=3, temperatures=dict.fromkeys(('Z1', 'Z2', 'Z3'), 20.),
            previous=dict.fromkeys(('Z1', 'Z2', 'Z3'), .01),
            weather=compiled['actual'].zones[0].hours[747])
