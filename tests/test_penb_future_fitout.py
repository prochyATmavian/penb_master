"""Source-bound § 4(9)(f) checks, without a building-wide annual solve."""
from copy import deepcopy
import math

import pytest

from backend import penb, penb_assessment_models, penb_protocol_acceptance, penb_systems, penb_workflow
from backend.models import demo_document
from backend.penb_future_fitout import FutureFitout
from backend.penb_project_adapter import compile_project
from backend.penb_reference_calculation import build_references
from test_penb_declared_profiles import register_profile_source
from test_penb_workflow import supplied


def scope(basis, **services):
    return dict(method='CZ264-4-9-f-post-completion-fitout', intended_profile_id='Adm1', use_basis=basis,
        services={service:dict(source_basis=basis,**fields) for service,fields in services.items()})


def test_fitout_lighting_and_ventilation_in_main_workflow(tmp_path,monkeypatch):
    original=demo_document('fitout-future-lighting');original.rooms=original.rooms[:1]
    doc=supplied(original)
    basis,asset=register_profile_source(doc,tmp_path,monkeypatch)
    records=penb.input_map(doc)
    zid=doc.rooms[0].id
    zone=records['zones']['value']['calculation']['zones'][zid]
    fan=dict(nominal_flow_m3_h=1000.,fan_count=1,source_basis=basis)
    zone.update(mechanical_ventilation=True, future_fitout=scope(basis,
        heating=dict(status='specified'), ventilation=dict(status='unspecified',fan_design=fan),
        lighting=dict(status='unspecified')))
    for key in ('lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor','lighting_heat_fraction',
                'fan_count','fan_sfp_ws_m3','heat_recovery_efficiency'):
        zone.pop(key)
    zone['lighting_hourly']=dict(parameters=dict(mode='assessed_as_reference',source_basis=basis,
        maintenance_factor=.8,occupancy_dependency='forced_one',daylight_method='explicit_indoor_lux_shortfall',
        controls_standby_power_w=0.,emergency_charging_power_w=0.),
        daylight_basis=basis,unshaded_daylight_factor_percent=0.,shading_multiplier=1.,
        absence_method='constant',constant_absence_factor=0.)
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    review=penb_workflow.report(doc)
    assert review['calculation']['ready_for_working_preview'],review['building_inputs']
    assert 'future_fitout' not in penb.monthly_unsupported_systems(doc)
    cfg=penb_assessment_models.Assessment.model_validate(review['calculation']['configuration'])
    compiled=compile_project(doc,cfg)
    service=compiled['services']['zones'][zid]
    future=compiled['quantities'][0]['future_fitout']
    assert future['services']['heating']['status']=='specified'
    assert future['original_assets'][0]['sha256']==basis['sha256']
    assert service['lighting_kwh']==service['reference_lighting_kwh']
    assert service['hourly_gain_sources_w']['lighting']==pytest.approx([kwh*800 for kwh in service['lighting_kwh']])
    zone=compiled['actual'].zones[0]
    assert zone.reference_ventilation_recovery.coefficient_evidence.purpose=='assessed_fitout'
    assert zone.reference_ventilation_recovery.sensible_efficiency==.3
    assert [h.reference_ventilation_airflow_m3_h for h in zone.hours[744:]]==service['outdoor_flow_m3_h']
    from backend.penb_reference_ventilation import adjustment
    hour=next(h for h in zone.hours if h.reference_ventilation_airflow_m3_h>0)
    removed,source=adjustment(zone,hour,19.)
    assert removed==pytest.approx(.3*hour.reference_ventilation_airflow_m3_h*zone.air_capacity_wh_m3k)
    assert source==0.
    refs=build_references(compiled,cfg,requirement_regime='nzeb_2022')
    assert {case['case'].zones[0].reference_ventilation_recovery.coefficient_evidence.purpose for case in refs.values()}=={'classification','requirement'}
    service_flow=service['mechanical_flow_m3_h']
    thermal=dict(hourly=[dict(zones={zid:dict(power_w=0.)})]*8760)
    result=penb_systems.calculate(thermal,compiled['services'],cfg)
    expected=0.
    for flow in service_flow:
        r=flow/1000.
        expected+=max(0.,min(1.,1.0547-2.5576*r+3.6314*r**2-1.1285*r**3))*1500*flow/3600000
    assert result['end_uses']['ventilation']==pytest.approx(expected)
    raw=dict(configuration=cfg.model_dump(mode='json'))
    lighting,=penb_protocol_acceptance.lighting_rows(raw)
    ventilation,=penb_protocol_acceptance.ventilation_rows(raw)
    assert lighting['future_fitout_source_basis']==basis
    assert ventilation['nominal_flow_m3_h']==1000. and ventilation['fan_count']==1
    asset.write_bytes(b'changed project original')
    with pytest.raises(ValueError,match='původní podklad'):
        compile_project(doc,cfg)


def test_fitout_cooling_is_local_and_requires_hourly_accounting(tmp_path,monkeypatch):
    doc=supplied(demo_document('fitout-cooling'))
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    review=penb_workflow.report(doc)
    raw=deepcopy(review['calculation']['configuration'])
    ids=list(raw['zones'])
    raw['zones'][ids[0]].update(cooling_enabled=True,future_fitout=scope(basis,
        cooling=dict(status='distribution_only',cooling_distribution_boundary='outside')))
    raw['zones'][ids[1]]['cooling_enabled']=True
    raw.update(cooling_eer=4.,cooling_distribution=.8,cooling_emission=.9)
    cfg=penb_assessment_models.Assessment.model_validate(raw)
    compiled=compile_project(doc,cfg)
    thermal=dict(hourly=[dict(zones={zid:dict(power_w=-1000. if i<2 else 0.) for i,zid in enumerate(ids)})]*8760)
    actual=penb_systems.calculate(thermal,compiled['services'],cfg)
    a,b=actual['zones'][ids[0]],actual['zones'][ids[1]]
    assert a['cooling_kwh']==pytest.approx(8760/(2.7*.85))
    assert b['cooling_kwh']==pytest.approx(8760/(4*.8*.9))
    assert actual['end_uses']['cooling']==pytest.approx(a['cooling_kwh']+b['cooling_kwh'])
    reference=penb_systems.calculate(thermal,compiled['services'],cfg,reference=True,reference_purpose='classification')
    assert reference['zones'][ids[0]]['cooling_kwh']==pytest.approx(a['cooling_kwh'])
    assert reference['zones'][ids[1]]['cooling_kwh']==pytest.approx(8760/(2.7*.85*.85))
    table=penb_protocol_acceptance.systems_table(dict(configuration=cfg.model_dump(mode='json'),
        cases=dict(actual=dict(systems=actual,thermal=dict(annual_heating_need_kwh=0.,annual_cooling_need_kwh=17520.)))))
    row=next(row for row in table['services'] if row['service']=='cooling')
    assert row['fitout_cooling_by_zone'][ids[0]]['distribution_efficiency']==1.
    assert row['fitout_cooling_by_zone'][ids[0]]['useful_need_kwh']==pytest.approx(8760.)
    assert row['generation_factor']==4.
    records=penb.input_map(doc)
    records['zones']['value']['calculation']['zones']=raw['zones']
    records['cooling']['value']['calculation']=dict(cooling_eer=4.,cooling_distribution=.8,cooling_emission=.9)
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    assert penb.hourly_timestep_reasons(doc)['cooling']=='assessed_future_fitout_service'
    checks=penb_workflow.report(doc)
    assert any(row['path']=='zones.'+ids[1] and 'označené za nepřítomné' in row['reason']
        for row in checks['building_inputs']['conflicts'])
    records=penb.input_map(doc)
    records['cooling']['value'].update(installed=True,source='Synthetic installed chiller in the second zone')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    checks=penb_workflow.report(doc)
    assert checks['calculation']['ready_for_working_preview'],checks['building_inputs']


def test_active_ahu_and_future_fitout_handoff_keep_zonal_services_separate(tmp_path, monkeypatch):
    from backend import penb_pipeline_calculation, penb_reference_hvac
    from backend.models import Document, Room
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference

    doc = Document(id='fitout-beside-active-ahu', name='Two independent offices', rooms=[
        Room(id=zid, name=zid, height=2.7, floor_boundary='outdoors',
             polygon=[(x, 0), (x+10, 0), (x+10, 8), (x, 8)])
        for zid, x in [('Z1', 0), ('Z2', 10)]
    ])
    basis, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    for zid, use in cfg.zones.items():
        cfg.zones[zid] = use.model_copy(update=dict(profile_id='Adm1', residential=False,
            mechanical_ventilation=zid == 'Z1', cooling_enabled=zid == 'Z2'))
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    future = FutureFitout.model_validate(scope(basis,
        heating=dict(status='distribution_only', heating_design=dict(carrier='pellets', auxiliary=auxiliary,
            distribution_boundary='inside', indoor_distribution_recovery_fraction=.1)),
        dhw=dict(status='unspecified', dhw_design=dict(carrier='electricity', auxiliary=auxiliary,
            hot_c=55., cold_c=10., storage_l=100., pipe_inside_m=0., pipe_outside_m=0.,
            pipe_operation='draw_hours', storage_recovery_fraction=.2, indoor_pipe_recovery_fraction=0.)),
        cooling=dict(status='unspecified', cooling_distribution_boundary='outside')))
    cfg.zones['Z2'].future_fitout = future
    cfg.requirement_reference_regime = 'nzeb_2022'
    from backend.penb_document import DocumentData
    cfg.energy_reference_area_m2 = 160.
    cfg.document_data = DocumentData(source_basis=basis, municipality='Test', municipality_part='', street='',
        house_number='1', cadastral_territory='Test', parcel_numbers=['1'], predominant_use='Office',
        construction_period='Test', building_heritage_protected=False, territory_heritage_protected=False,
        building_description='Two office zones', external_conditioned_volume_m3=432.,
        zone_reference_areas_m2={'Z1': 80., 'Z2': 80.}, part_of_project_documentation=False)
    attach_hourly_reference(cfg, ['classification', 'requirement'])
    for role, facts in cfg.reference_ventilation_convention.references.items():
        facts['Z2'] = facts['Z1'].model_copy(update=dict(zone_id='Z2', fan_design=None,
            combined_hourly_air_treatment_basis=None))
    compiled = compile_project(doc, cfg)
    refs = build_references(compiled, cfg, requirement_regime='nzeb_2022')
    active = active_profiles(cfg, compiled, refs)
    clash = deepcopy(compiled)
    clash['services']['zones']['Z1']['future_fitout'] = future.model_dump(mode='json')
    with pytest.raises(ValueError, match='Z1: budoucí služba'):
        penb_reference_hvac.prepare(clash, refs, active_systems=active)

    result = penb_pipeline_calculation.calculate(compiled, cfg, active_systems=active, prepared_references=refs)
    delivered_by_case = {}
    for case_key, heat_carrier, water_carrier in (
        ('actual', 'pellets', 'electricity'), ('reference', 'gas', 'gas'), ('reference_requirement', 'gas', 'gas')
    ):
        case = result['cases'][case_key]
        book = case['systems']
        fitout = book['fitout_heat_water_by_zone']
        assert set(book['active_systems_source_ports']['active_AHU']['zones']) == {'Z1'}
        assert set(fitout) == {'Z2'}
        need = sum(max(0., h['zones']['Z2']['power_w']) / 1000 for h in case['thermal']['hourly'])
        cool = sum(max(0., -h['zones']['Z2']['power_w']) / 1000 for h in case['thermal']['hourly'])
        draws = sum(compiled['services']['zones']['Z2']['dhw_l'])
        assert need > 0 and cool > 0 and draws > 0
        assert fitout['Z2']['heating']['carrier'] == heat_carrier
        assert fitout['Z2']['dhw']['carrier'] == water_carrier
        assert book['zones']['Z2']['heating_generator_input_kwh'] == pytest.approx(need/(.88*.90*.92))
        assert book['zones']['Z2']['dhw_generator_input_kwh'] == pytest.approx((draws*4.18*45/3600 + 100*7*365/1000)/.88)
        assert book['zones']['Z2']['cooling_kwh'] == pytest.approx(cool/(2.7*.85))
        assert book['end_uses']['ventilation'] > 0
        assert sum(book['end_uses'].values()) == pytest.approx(sum(book['carriers'].values()))
        expected_recovery = [
            max(hour['zones']['Z2']['power_w'], 0.) / 1000 / .88 * (1 / .90 - 1) * .1
            + 100. * 7. / 24000 * .2
            for hour in case['thermal']['hourly']
        ]
        assert book['recoverable_zone_kwh']['Z2'] == pytest.approx(expected_recovery, abs=1e-9)
        assert case['applied_recoveries_kwh']['Z2'] == pytest.approx(expected_recovery, abs=1e-6)
        delivered_by_case[case_key] = sum(hour['delivered_kwh'] for hour in book['hourly']) / 160.
    indicators = result['indicators']['actual']
    assert indicators['delivered']['actual'] == pytest.approx(delivered_by_case['actual'])
    assert indicators['delivered']['reference'] == pytest.approx(delivered_by_case['reference'])
    assert result['requirement_indicators']['delivered']['reference'] == pytest.approx(
        delivered_by_case['reference_requirement'])
    for service in ('heating', 'cooling', 'dhw', 'ventilation'):
        for indicator_side, case_key in (('actual', 'actual'), ('reference', 'reference')):
            hourly = result['cases'][case_key]['systems']['hourly']
            assert indicators[service][indicator_side] == pytest.approx(
                sum(hour[f'{service}_kwh'] for hour in hourly) / 160.)


def test_dedicated_future_room_heating_with_active_supply_in_same_zone(tmp_path, monkeypatch):
    from backend import (penb_active_composition, penb_active_coupling, penb_active_systems,
        penb_pipeline_services, penb_reference_hvac)
    from backend.models import Document, Room
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference

    doc = Document(id='fitout-separate-terminal', name='Office with independent supply heater and future radiators',
        rooms=[Room(id='Z1', name='Office', height=2.7, floor_boundary='outdoors',
            polygon=[(0, 0), (10, 0), (10, 8), (0, 8)])])
    basis, source = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    cfg.zones['Z1'] = cfg.zones['Z1'].model_copy(update=dict(profile_id='Adm1',
        residential=False, mechanical_ventilation=True, cooling_enabled=True))
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    heating = dict(status='distribution_only', heating_design=dict(carrier='pellets', auxiliary=auxiliary,
        distribution_boundary='inside', indoor_distribution_recovery_fraction=0.))
    cfg.zones['Z1'].future_fitout = FutureFitout.model_validate(scope(basis,
        heating=heating, cooling=dict(status='unspecified', cooling_distribution_boundary='outside')))
    attach_hourly_reference(cfg, ['classification', 'requirement'])
    for status in cfg.zones['Z1'].future_fitout.services.values():
        status.separate_ahu_terminal_basis = cfg.zones['Z1'].future_fitout.use_basis
    compiled = compile_project(doc, cfg)
    refs = build_references(compiled, cfg, requirement_regime='nzeb_2022')
    active = active_profiles(cfg, compiled, refs)
    with pytest.raises(ValueError, match='vyhrazený pro VZT'):
        penb_reference_hvac.prepare(compiled, refs)
    incomplete = deepcopy(compiled)
    del incomplete['services']['zones']['Z1']['future_fitout']['services']['heating']['separate_ahu_terminal_basis']
    with pytest.raises(ValueError, match='doložené rozdělení'):
        penb_reference_hvac.prepare(incomplete, refs, active_systems=active)
    prepared = penb_reference_hvac.prepare(compiled, refs, active_systems=active)
    # Module 5 gets one residual thermal load and a separate useful air-coil port.
    # Exercise the real hourly service ledger with an independently fixed test
    # balance, as the air-coil and room solvers have their own annual checks.
    thermal = dict(hourly=[dict(zones={'Z1': dict(power_w=1000.)})] +
        [dict(zones={'Z1': dict(power_w=-750.)})] +
        [dict(zones={'Z1': dict(power_w=0.)})] * 8758)
    heat_hour = dict(coil_useful_heat_by_service_kwh={'heating': .25, 'humidity': 0.},
        steam_electricity_kwh=0., humidifier_pump_electricity_kwh=0.,
        auxiliary_ventilation_electricity_kwh=0., coil_cooling_by_service_kwh={'cooling': 0., 'humidity': 0.})
    cold_hour = dict(heat_hour, coil_useful_heat_by_service_kwh={'heating': 0., 'humidity': 0.},
        coil_cooling_by_service_kwh={'cooling': .2, 'humidity': 0.})
    idle = dict(cold_hour, coil_cooling_by_service_kwh={'cooling': 0., 'humidity': 0.})
    raw = active.model_dump(mode='json')
    for role in ('classification', 'requirement'):
        raw['coil_supplies'][role][0].update(cooling_method='CZ-reference-constant-EER', reference_seasonal_eer=2.7)
    ledger_profiles = penb_active_systems.ActiveSystems.model_validate(raw)
    for role, handoff in prepared.items():
        assignments = handoff.zone_rules['Z1']['future_terminals_with_active_ahu']
        assert set(assignments) == {'heating', 'cooling'}
        assert {value['terminal_scope'] for value in assignments.values()} == {'residual_room_load'}
        assert assignments['heating']['source_basis'] == basis
        penb_active_composition.validate_origin(active, cfg, compiled, role, handoff.case)
        # The production actual-coil model requires a device-specific cooling
        # source. Use its normal absent-cooling route for actual, while the
        # references exercise the prescribed constant EER on both ports.
        actual = role == 'actual'
        design = active.ahu[role] if actual else ledger_profiles.ahu[role]
        air_balance = dict(system_id=design.system_id, source_profile_sha256=penb_active_systems.digest(
            design.model_dump(mode='json')), effective_profile_sha256='a'*64, all_requested_states_met=True,
            requirements={}, zones={'Z1': dict(annual={}, unmet_hours=0,
                hourly=[heat_hour, idle if actual else cold_hour] + [idle] * 8758)})
        systems = penb_pipeline_services.calculate(thermal, compiled['services'], cfg, case=handoff.case,
            active_systems=active if actual else ledger_profiles, ahu_result=air_balance,
            reference=not actual, reference_purpose=None if actual else role)
        audit = systems['fitout_heat_water_by_zone']['Z1']['heating']
        assert audit['useful_need_kwh'] == pytest.approx(1.)
        terminal_input = 1 / (.88 * .90 * .92)
        assert systems['zones']['Z1']['heating_generator_input_kwh'] == pytest.approx(
            terminal_input + .25 / (cfg.heating.performance if actual else .92))
        assert systems['end_uses']['cooling'] == pytest.approx(.75 / (2.7 * .85) + (0 if actual else .2 / 2.7))
    actual_handoff = prepared['actual']
    annual = penb_active_coupling.coupled_systems(actual_handoff.case, compiled['services'], cfg,
        active_systems=active, compiled=compiled)
    heating = annual['thermal']['annual_heating_need_kwh']
    cooling = annual['thermal']['annual_cooling_need_kwh']
    coil_heat = annual['current_ahu_result']['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']['heating']
    assert len(annual['thermal']['hourly']) == 8760
    assert heating > 0 and cooling > 0 and coil_heat > 0
    systems = annual['systems']
    assert systems['fitout_heat_water_by_zone']['Z1']['heating']['useful_need_kwh'] == pytest.approx(heating)
    assert systems['zones']['Z1']['heating_generator_input_kwh'] == pytest.approx(
        heating / (.88 * .90 * .92) + coil_heat / cfg.heating.performance)
    assert systems['end_uses']['cooling'] == pytest.approx(cooling / (2.7 * .85))
    source.write_bytes(b'Invalidated fitout control evidence')
    with pytest.raises(ValueError, match='původní podklad'):
        compile_project(doc, cfg)


def test_shared_cooling_only_terminal_and_standby_and_capacity():
    from types import SimpleNamespace

    import numpy as np

    from backend.penb_active_composition import WARMUP, _coil_cooling_source
    from backend.penb_coil_source_models import CoilSupply
    from backend.penb_fitout_shared_cooling import SharedCooling
    from test_penb_cooling_generation import basis, interval

    b = basis('hydronic cooling topology')
    config = scope(b, cooling=dict(status='distribution_only', cooling_distribution_boundary='inside'))
    config['services']['cooling']['shared_ahu_cooling'] = dict(source_basis=b, generator_supply_c=7., source_ids={'actual': 'z'},
        network_boundary='constant_water_supply_branch_control_no_storage_or_separate_distribution_auxiliary')
    assignment = dict(source_boundary='shared_hydronic_cooling_plant', cooling_source_id='z', generator_supply_c=7., source_basis=b)
    args = {'z': {'future_fitout': config}}, {'z': {'cooling': assignment}}
    supply = CoilSupply(zone_id='z', source_basis=b, heating_distribution_efficiency=1., heating_distribution_basis=b,
        heating_source='building_heating_plant', cooling_method='EN16798-13-demand-following-air-compressor',
        cooling_source=interval()['compressor'], cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',
        cooling_control_basis=b, cooling_distribution_efficiency=.9, cooling_emission_efficiency=1., cooling_network_basis=b,
        external_cooling_controls=interval()['auxiliary'])
    weather = SimpleNamespace(zones=[SimpleNamespace(hours=[SimpleNamespace(temperature_c=35.)]*(WARMUP+3))])
    active = SimpleNamespace(ahu={'actual': SimpleNamespace(period_id='fixed-hour-test', calendar='hourly_nonleap_local_standard_time_no_DST')})

    def run(plant, hour, *, coil=0., fluid=None):
        return plant.source(_coil_cooling_source, supply, zid='z', n=hour, active=active, physical=weather,
            role='actual', h=dict(cooling_request_details=dict(actual_fluid_inlet_c=fluid),
                coil_cooling_by_service_kwh=dict(cooling=coil, humidity=0.)), total=coil, source_need=coil/.9,
            current_physical_sha='a'*64, current_services_sha='b'*64)

    p = SharedCooling(*args, np.array([[.85*.85*2., 0., 0.]]), role='actual')
    coil, gen = run(p, 0)
    assert coil == 0. and gen['removed_heat_kwh'] == pytest.approx(2.)
    assert p.electricity[0, 0] == pytest.approx(2./3+.02)
    coil, gen = run(p, 1)
    assert coil == pytest.approx(.02) and gen['removed_heat_kwh'] == 0.
    assert p.electricity[0, 1] == 0.
    coil, gen = run(p, 2, coil=.9, fluid=12.)
    assert coil == pytest.approx(1./3+.02) and gen['removed_heat_kwh'] == 1.
    assert p.summary()['z']['generator_extraction_kwh'] == pytest.approx(3.)

    over = SharedCooling(*args, np.array([[.85*.85*6.]]), role='actual')
    with pytest.raises(ValueError, match='Eq9a capacity'):
        run(over, 0, coil=.9*6., fluid=7.)
    with pytest.raises(ValueError, match='nedokáže zajistit dosaženou teplotu'):
        run(over, 0, coil=.9, fluid=6.)

    config['services']['cooling']['shared_ahu_cooling']['actual_generation'] = dict(
        method='EN16798-13-method1-sequential-priority-air-compressors', source_basis=b,
        sources_in_priority_order=[dict(source_id=sid, enabled=enabled, product=interval()['compressor'],
            external_controls=interval()['auxiliary']) for sid, enabled in [('first', True), ('second', False)]])
    supply = supply.model_copy(update=dict(cooling_method='shared_hydronic_generation_dispatch', cooling_source=None,
        external_cooling_controls=supply.external_cooling_controls.model_copy(update={'control_powers_kw': []})))
    multi = SharedCooling(*args, np.array([[.85*.85*2., 0.]]), role='actual')
    coil, gen = run(multi, 0)
    assert coil == 0. and gen['source_records']['second']['removed_heat_kwh'] == 0.
    assert multi.electricity[0, 0] == pytest.approx(2./3 + .04)
    coil, gen = run(multi, 1)
    assert coil == pytest.approx(.04) and gen['removed_heat_kwh'] == 0.
    assert multi.summary()['z']['generation_sources']['second']['total_electricity_kwh'] == pytest.approx(.04)
    unavailable = SharedCooling(*args, np.array([[.85*.85*12.]]), role='actual')
    with pytest.raises(ValueError, match='chladicí zdroje nepokryjí odběr v hodině 1'):
        run(unavailable, 0)


@pytest.mark.parametrize('dispatch', ['single', 'priority', 'parallel', 'dhw_first', 'heating_first',
    'residential_priority', 'residential_dhw_first', 'solar_single', 'solar_dhw_first', 'solar_residential_priority',
    'solar_integrated_dhw_first', 'solar_residential_integrated_dhw_first'])
def test_shared_future_heating_terminal_and_ahu_use_one_plant_in_all_roles(tmp_path, monkeypatch, dispatch):
    from backend import (penb_active_coupling, penb_active_systems, penb_document_contract, penb_fitout_heat_water,
        penb_pipeline_document_inputs, penb_reference_hvac)
    from backend.models import Document, Room
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference

    doc = Document(id='fitout-shared-heating', name='Office with common heater', rooms=[Room(
        id='Z1', name='Office', height=2.7, floor_boundary='outdoors', polygon=[(0, 0), (10, 0), (10, 8), (0, 8)])])
    basis, source = register_profile_source(doc, tmp_path, monkeypatch)
    use_solar = dispatch.startswith('solar_')
    if use_solar:
        dispatch=dispatch.removeprefix('solar_')
    cfg = candidate(doc)
    cfg.heating.performance = .95
    cfg.heating.auxiliary_active_w = 30.
    residential_case = dispatch.startswith('residential_')
    if residential_case:
        dispatch = dispatch.removeprefix('residential_')
    integrated_solar=dispatch.startswith('integrated_')
    if integrated_solar:
        dispatch=dispatch.removeprefix('integrated_')
        cfg.hot_water.hot_c=55.
    mixed_residential = integrated_solar and residential_case
    shared_water = dispatch in ('dhw_first', 'heating_first')
    multiple = dispatch != 'single'
    if multiple:
        source_ids = ['lead', 'reserve']
        plant_sources = [dict(id='lead', kind='boiler', carrier='gas', source_basis=basis,
                              performance_basis='net_calorific_value'),
                         dict(id='reserve', kind='resistance', carrier='electricity', source_basis=basis,
                              performance_basis='delivered_heat_ratio')]
        cfg.heating.performance = 1.
        cfg.heating.auxiliary_active_w = 0.
        if shared_water:
            from backend.penb_shared_supply import Supply
            cfg.hot_water.enabled = True
            cfg.hot_water.storage_l = cfg.hot_water.pipe_length_m = 0.
            if mixed_residential:
                cfg.hot_water.pipe_length_m = 2.
                cfg.hot_water.pipe_loss_wh_m_day = 150.
            cfg.hot_water.generator.performance = 1.
            cfg.hot_water.generator.auxiliary_active_w = 0.
            shared_sources = [dict(item, heating_performance=factor, dhw_performance=factor,
                heating_available_kw=capacity, dhw_available_kw=capacity, available_hours=1.,
                auxiliary_active_w=aux, auxiliary_standby_w=0., standby_heating_fraction=.5)
                for item, factor, capacity, aux in zip(plant_sources, [.95, 1.], [.75, 50.], [30., 10.], strict=True)]
            if dispatch == 'heating_first':
                shared_sources[1].update(dhw_available_kw=0., standby_heating_fraction=1.)
                shared_sources.append(dict(shared_sources[1], id='water_only',
                    heating_available_kw=0., dhw_available_kw=50., standby_heating_fraction=0.))
            cfg.shared_heating_dhw_supply = Supply.model_validate(dict(
                method='declared_performance_shared_time_budget', source_basis=basis, service_priority=dispatch,
                sources=shared_sources))
        else:
            cfg.heating_supply = penb_assessment_models.HeatingSupply.model_validate(dict(
                dispatch=dispatch, source_basis=basis, common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',
                sources=[dict(item, performance=factor, available_power_kw=capacity,
                    dedicated_to_heating=True, auxiliary_active_w=aux, auxiliary_operation='continuous_modulation_when_supplying')
                    for item, factor, capacity, aux in zip(plant_sources, [.95, 1.], [.75, 50.], [30., 10.], strict=True)]))
    use = cfg.zones['Z1']
    use.profile_id = 'Obyt2' if residential_case else 'Adm1'
    use.residential = residential_case
    use.mechanical_ventilation = use.cooling_enabled = True
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    fitout = scope(basis, heating=dict(status='distribution_only',
        shared_ahu_heating_basis=basis, shared_ahu_heating_source_ids=source_ids if multiple else None,
        heating_design=dict(carrier='gas', auxiliary=auxiliary,
            distribution_boundary='inside', indoor_distribution_recovery_fraction=0.)))
    use.future_fitout = FutureFitout.model_validate(dict(fitout, intended_profile_id=use.profile_id))
    if residential_case:
        from backend.penb_future_fitout import ResidentialHeatCoverage, ResidentialSharedDHWCoverage
        water_coverage = (ResidentialSharedDHWCoverage(
            method='CSN730331-1-A1-other-combined-dhw-runtime-and-power', source_basis=basis, primary_source_id='lead',
            common_supply_boundary='fully_mixed_common_header_all_connected_sources') if shared_water else None)
        cfg.shared_ahu_residential_heating = ResidentialHeatCoverage(
            method='CSN730331-1-A1-central-sources-runtime-and-power', source_basis=basis, residential_zone_ids=['Z1'],
            primary_source_id='lead', supplemental_source_ids=['reserve'],
            common_supply_boundary='fully_mixed_common_header_all_connected_sources', shared_dhw=water_coverage)
    attach_hourly_reference(cfg, ['classification', 'requirement'])
    invalid = cfg.model_copy(deep=True)
    invalid.zones['Z1'].future_fitout.services['heating'].heating_design.carrier = 'pellets'
    with pytest.raises(ValueError, match='shodným energonositelem'):
        compile_project(doc, invalid)
    if multiple:
        missing_source = cfg.model_copy(deep=True)
        missing_source.zones['Z1'].future_fitout.services['heating'].shared_ahu_heating_source_ids = ['lead']
        with pytest.raises(ValueError, match='doložit všechny zdroje'):
            compile_project(doc, missing_source)
        residential = cfg.model_copy(deep=True)
        residential.zones['Z1'].residential = True
        residential.shared_ahu_residential_heating = None
        with pytest.raises(ValueError, match='doplňkových zdrojů po zónách'):
            penb_fitout_heat_water.bind(residential)
    compiled = compile_project(doc, cfg)
    refs = build_references(compiled, cfg, requirement_regime='nzeb_2022')
    raw = active_profiles(cfg, compiled, refs).model_dump(mode='json')
    for role in raw['ahu']:
        raw['coil_supplies'][role][0]['heating_distribution_efficiency'] = .82 if role == 'actual' else .9
    active = penb_active_systems.ActiveSystems.model_validate(raw)
    solar_context=None
    if use_solar:
        from backend import penb_solar_thermal_main
        from backend.penb_solar_thermal_hourly import System
        from test_penb import declaration
        from test_penb_solar_reporting import reporting
        from test_penb_solar_shared_store import system
        from test_penb_solar_thermal_hourly import spec

        solar=spec(serve_dhw=False,reporting=reporting(),
            project_connections=dict(source_basis=basis,heating=['Z1']))
        if integrated_solar:
            solar_raw=system(8760).model_dump(mode='json')
            solar_raw['collector']['area_m2']=.5
            solar_raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA',
                reporting=dict(reporting(),collector_count=1,total_aperture_area_m2=.45),
                project_connections=dict(source_basis=basis,heating=['Z1'],dhw=['Z1']))
            tank=solar_raw['method_a_store']; heater_id='one physical resistance'
            tank['available_fractions_hourly'][heater_id]=[.004]*8760
            tank['heater_conversion']='declared_fixed_output_carrier_conversion'
            tank['layout']['heating_minimum_c']=solar_raw['heating_minimum_c']
            tank['layout']['heaters_in_priority_order'][0]['serves_heating']=True
            tank['source_conversions']={heater_id:dict(source_basis=basis,carrier='electricity',
                efficiency_to_store_ports=1.,external_active_auxiliary_w=0.,
                input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
                runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
            modes=(['heating']*12+['dhw']*12)*365
            tank['alternate_source_control']=dict(basis=basis,service_by_source_hourly={heater_id:modes},
                collector_service_hourly=modes)
            solar=System.model_validate(solar_raw)
        renewables=declaration('renewables',dict(installed=True,produces_electricity=False,
            solar_thermal=solar.model_dump(mode='json')))
        doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[renewables]))
        solar=penb_solar_thermal_main.selection(doc,solar)
        solar_context=penb_solar_thermal_main.context(cfg,solar)
        compiled['pipeline_solar_thermal']=solar.model_dump(mode='json')
    with pytest.raises(ValueError, match='vyžaduje doložený aktivní ohřívač'):
        penb_reference_hvac.prepare(compiled, refs)
    missing_coil = deepcopy(raw)
    missing_coil['ahu']['actual']['zones'][0].update(
        heating_coil=None, heating_coil_position=None, heating_coil_position_basis=None)
    with pytest.raises(ValueError, match='vyžaduje ohřívač přívodu'):
        penb_reference_hvac.prepare(compiled, refs, active_systems=penb_active_systems.ActiveSystems.model_validate(missing_coil))

    for role, prepared in penb_reference_hvac.prepare(compiled, refs, active_systems=active).items():
        handoff = prepared.zone_rules['Z1']['future_terminals_with_active_ahu']['heating']
        assert handoff['source_boundary'] == 'building_heating_plant' and handoff['source_basis'] == basis
        is_reference = role != 'actual'
        assert handoff.get('heating_source_ids') == (source_ids if multiple and not is_reference else None)
        coverage_handoff = prepared.zone_rules['Z1'].get('residential_heat_source_coverage')
        assert coverage_handoff == (cfg.shared_ahu_residential_heating.model_dump(mode='json')
                                    if residential_case and not is_reference else None)
        assert prepared.services.get('shared_ahu_residential_heating') == coverage_handoff
        result = penb_active_coupling.coupled_systems(prepared.case, compiled['services'], cfg,
            active_systems=active, compiled=compiled, is_reference=is_reference,
            reference_purpose=role if is_reference else None,
            solar_context=None if is_reference else solar_context)
        thermal = result['thermal']
        systems = result['systems']
        assert len(thermal['hourly']) == 8760
        terminal = thermal['annual_heating_need_kwh']
        coil = result['current_ahu_result']['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']['heating']
        assert terminal > 0 and coil > 0
        source_heat = terminal / (.88 * .9) + coil / (.9 if is_reference else .82)
        plant = systems['fitout_shared_ahu_heating_plant']
        solar_delivery=[0.]*8760
        solar_water=[0.]*8760
        if use_solar and not is_reference:
            book=systems['solar_thermal']
            solar_delivery=[hour['heating_kwh'] for hour in book['hourly']]
            solar_water=[hour['dhw_kwh'] for hour in book['hourly']]
            room_storage=plant['room_storage']
            assert 0.<sum(solar_delivery)<terminal/(.88*.9)
            assert room_storage['applied_before_AHU_coil']
            assert room_storage['by_zone']['Z1']['store_output_kwh']==pytest.approx(sum(solar_delivery))
            assert room_storage['by_zone']['Z1']['central_backup_output_kwh']==pytest.approx(
                terminal/(.88*.9)-sum(solar_delivery))
            assert room_storage['useful_heat_from_store_kwh']==pytest.approx(sum(solar_delivery)*.88*.9)
        else:
            assert 'room_storage' not in plant and 'solar_thermal' not in systems
            if integrated_solar:
                assert systems['reference_physical_storage_audit']['annual_reference_tank_loss_kwh']==pytest.approx(
                    300.*7.*365./1000.)
        assert plant['generator_output_need_kwh'] == pytest.approx(source_heat-sum(solar_delivery))
        assert 'heating' not in systems['fitout_heat_water_by_zone'].get('Z1', {})
        assert plant['emission_efficiency'] == pytest.approx((terminal+coil)/(terminal/.88+coil))
        assert plant['distribution_efficiency'] == pytest.approx((terminal/.88+coil)/source_heat)
        coil_hours = result['current_ahu_result']['zones']['Z1']['hourly']
        demand = [max(0., row['zones']['Z1']['power_w'])/1000/(.88*.9) - solar_output +
            h['coil_useful_heat_by_service_kwh']['heating'] / (.9 if is_reference else .82)
            for row, h, solar_output in zip(thermal['hourly'],coil_hours,solar_delivery,strict=True)]
        assert all(q+1e-9>=h['coil_useful_heat_by_service_kwh']['heating']/(.9 if is_reference else .82)
                   for q,h in zip(demand,coil_hours,strict=True))
        lead = demand
        reserve = [0.] * 8760
        water_pipe_loss = cfg.hot_water.pipe_length_m*cfg.hot_water.pipe_loss_wh_m_day/24000.
        if multiple and not is_reference:
            if shared_water:
                useful_draw = [litres * 4.18 * (cfg.hot_water.hot_c - cfg.hot_water.cold_c) / 3600
                         for litres in compiled['services']['zones']['Z1']['dhw_l']]
                water=[q+water_pipe_loss for q in useful_draw]
                water=[max(0.,needed-delivered) for needed,delivered in zip(water,solar_water,strict=True)]
                assert any(q > 0 and w > 0 for q, w in zip(demand, water, strict=True))
                lead = [min(q, max(0., .75 - w)) if dispatch == 'dhw_first' else min(q, .75)
                        for q, w in zip(demand, water, strict=True)]
                water_lead = [min(w, .75 - h) for w, h in zip(water, lead, strict=True)]
                water_reserve = [w - h for w, h in zip(water, water_lead, strict=True)]
                water_dispatch = [row for row in systems['dhw_source_dispatch']['sources'] if row['id'] !=
                                  ('reserve' if dispatch == 'heating_first' else '')]
                assert [row['useful_output_kwh'] for row in water_dispatch] == pytest.approx(
                    [sum(water_lead), sum(water_reserve)])
                assert [row['carrier_input_kwh'] for row in water_dispatch] == pytest.approx(
                    [sum(water_lead) / .95, sum(water_reserve)])
                collector_water_aux=(math.fsum(h['pump_kwh']+h['controller_kwh']
                    for mode,h in zip(modes,systems['solar_thermal']['hourly'],strict=True) if mode=='dhw')
                    if integrated_solar else 0.)
                assert systems['auxiliary_by_end_use_kwh']['dhw'] == pytest.approx(
                    sum(water_lead) / .75 * .030 + sum(water_reserve) / 50 * .010 + collector_water_aux)
                assert systems['shared_heating_dhw_dispatch']['shared_device_time_counted_once']
                for device in systems['shared_heating_dhw_dispatch']['sources']:
                    assert device['maximum_hourly_runtime'] <= 1.+1e-12
            else:
                lead = [min(q, .75) if dispatch == 'priority' else q * .75 / 50.75 for q in demand]
            reserve = [q - h for q, h in zip(demand, lead, strict=True)]
            assert sum(lead) > 0 and sum(reserve) > 0
            source_dispatch = [row for row in systems['heating_source_dispatch']['sources'] if row['id'] != 'water_only']
            assert [row['id'] for row in source_dispatch] == source_ids
            assert [row['useful_output_kwh'] for row in source_dispatch] == pytest.approx([sum(lead), sum(reserve)])
            assert [row['carrier_input_kwh'] for row in source_dispatch] == pytest.approx([sum(lead) / .95, sum(reserve)])
        else:
            assert systems['heating_source_dispatch'] is None
            if shared_water:
                water = sum(compiled['services']['zones']['Z1']['dhw_l']) * 4.18 * (
                    cfg.hot_water.hot_c - cfg.hot_water.cold_c) / 3600
                assert systems['dhw_source_dispatch'] is None
                reference_loss=300.*7.*365./1000. if integrated_solar else 0.
                assert systems['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx((water+reference_loss+8760*water_pipe_loss)/.88)
        gas = sum(lead) / (.92 if is_reference else .95)
        input_kwh = gas + sum(reserve)
        assert plant['generator_input_kwh'] == pytest.approx(input_kwh)
        assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(gas)
        assert systems['zones']['Z1']['heating_generator_input_kwh'] == pytest.approx(input_kwh)
        if shared_water and not is_reference:
            expected_aux = sum(lead) / .75 * .030 + sum(reserve) / 50 * .010
        else:
            lead_w = 0. if multiple and is_reference else .030 * (.54 if is_reference else 1.)
            expected_aux = sum(q > 1e-9 for q in lead) * lead_w + sum(q > 1e-9 for q in reserve) * .010
        heater_electricity=0.
        if use_solar and not is_reference:
            for i,(demand_hour,lead_hour,reserve_hour,collector,meter) in enumerate(zip(
                    demand,lead,reserve,systems['solar_thermal']['hourly'],systems['hourly'],strict=True)):
                plant_aux=(lead_hour/.75*.030+reserve_hour/50*.010 if shared_water else
                    .030*(lead_hour>1e-9)+.010*(reserve_hour>1e-9))
                collector_aux=collector['pump_kwh']+collector['controller_kwh']
                collector_heat=collector['heating_kwh']
                heater_input=0.
                if integrated_solar:
                    serving_heat=modes[i]=='heating'
                    collector_aux*=serving_heat
                    collector_heat=collector['accepted_solar_kwh']*serving_heat
                    heater_input=collector['source_carrier_accounting'][heater_id]['carrier_input_kwh']*serving_heat
                expected_aux+=collector_aux
                heater_electricity+=heater_input
                assert demand_hour==pytest.approx(lead_hour+reserve_hour)
                assert meter['heating_kwh']==pytest.approx(lead_hour/.95+reserve_hour+plant_aux+
                    collector_heat+collector_aux+heater_input)
        assert systems['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(expected_aux)
        assert systems['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(
            sum(reserve)+expected_aux+heater_electricity)
        if not is_reference:
            raw_cfg = cfg.model_dump(mode='json')
            document = dict(configuration=raw_cfg, cases={'actual': result},
                document_operands=penb_pipeline_document_inputs.build(compiled, cfg))
            table = penb_protocol_acceptance.systems_table(document)
            heating = next(row for row in table['services'] if row['service'] == 'heating')
            assert [row['source_id'] for row in table['equipment_sources'] if 'heating' in row['services']] == (
                source_ids if multiple else [None])
            assert heating['fitout_shared_ahu_heating_plant'] == plant
            assert heating['unit_input_allocated_to_zones_mwh'] == pytest.approx(input_kwh/1000)
            assert heating['generation_factor'] == (None if multiple else .95) and not heating.get('fitout_thermal_by_zone')
            presentation={'systems':table}
            if integrated_solar:
                presentation['metadata']=dict(template_facts=dict(dhw_distribution_storage_efficiency=
                    dict(value=.8,source_basis=basis)))
            sections, errors = penb_document_contract.formal_data(document, raw_cfg, presentation)
            assert sections['G']['services'], errors
            rows = [row for row in sections['G']['services'] if row['service'] == 'heating']
            if integrated_solar:
                heater_row=rows.pop()
                assert heater_row['id']==heater_id
                assert heater_row['generator_input_kwh']==pytest.approx(heater_electricity)
                assert all(row['coverage_percent'] is None for row in rows+[heater_row])
                assert sum(row['useful_need_kwh'] for row in rows)==pytest.approx(terminal+coil-sum(solar_delivery)*.88*.9)
            elif use_solar:
                solar_row,*rows=rows
                assert solar_row['id']=='solar_thermal'
                assert solar_row['generator_input_kwh']==pytest.approx(sum(solar_delivery))
                assert solar_row['useful_need_kwh']==pytest.approx(sum(solar_delivery)*.88*.9)
            assert [row['id'] for row in rows] == (source_ids if multiple else ['heating'])
            assert [row['generator_input_kwh'] for row in rows] == pytest.approx([gas, sum(reserve)] if multiple else [gas])
            if not integrated_solar:
                covered=math.fsum(row['coverage_percent'] for row in rows)
                assert covered+(solar_row['coverage_percent'] if use_solar else 0.) == pytest.approx(100.)
            if residential_case:
                covered = [0., 0.]
                for q, lead_hour, reserve_hour, room, air,solar_hour in zip(
                        demand,lead,reserve,thermal['hourly'],coil_hours,solar_delivery,strict=True):
                    useful = (max(0.,room['zones']['Z1']['power_w'])/1000 +
                        air['coil_useful_heat_by_service_kwh']['heating']-solar_hour*.88*.9)
                    if q:
                        covered[0] += useful * lead_hour / q
                        covered[1] += useful * reserve_hour / q
                record = plant['residential_coverage']
                assert [entry['useful_need_kwh'] for entry in rows] == pytest.approx(covered)
                if not integrated_solar:
                    assert [entry['coverage_percent'] for entry in rows] == pytest.approx([100 * q / (terminal + coil) for q in covered])
                for sid, q in zip(source_ids, [sum(lead), sum(reserve)], strict=True):
                    source_record = record['sources'][sid]
                    assert source_record['equivalent_active_hours'] * source_record['mean_output_kw'] == pytest.approx(q)
                assert record['by_zone']['Z1']['useful_heat_kwh'] == pytest.approx(
                    terminal+coil-sum(solar_delivery)*.88*.9)
            if shared_water:
                if integrated_solar:
                    dhw,=sections['G']['dhw_systems'].values()
                    sources={row['source_id']:row for row in dhw['generation_sources']}
                    assert sources['lead']['annual_carrier_input_kwh']==pytest.approx(sum(water_lead)/.95)
                    assert sources['reserve']['annual_carrier_input_kwh']==pytest.approx(sum(water_reserve))
                    if mixed_residential:
                        from backend.penb_assessment_pdf import _dhw_heat_port_tables

                        stored_useful=lead_useful=reserve_useful=0.
                        for i,(draw,stored,h1,h2) in enumerate(zip(useful_draw,solar_water,water_lead,water_reserve,strict=True)):
                            total=draw+water_pipe_loss
                            stored_useful+=stored*draw/total
                            lead_useful+=h1*draw/total
                            reserve_useful+=h2*draw/total
                            row=systems['solar_thermal']['hourly'][i]
                            own_source=row['source_carrier_accounting'][heater_id]['carrier_input_kwh']
                            water_mode=modes[i]=='dhw'
                            aux=h1/.75*.030+h2/50*.010+(row['pump_kwh']+row['controller_kwh'])*water_mode
                            assert systems['hourly'][i]['dhw_kwh']==pytest.approx(
                                h1/.95+h2+aux+(row['accepted_solar_kwh']+own_source)*water_mode), i
                        assert stored_useful>0. and lead_useful>0. and reserve_useful>0.
                        mixed=plant['residential_dhw_coverage']['integrated_store']
                        assert mixed['useful_heat_kwh']==pytest.approx(stored_useful)
                        assert mixed['thermal_output_kwh']==pytest.approx(sum(solar_water))
                        assert [row['source_id'] for row in dhw['useful_need_coverage']]==[mixed['physical_store_id'],'lead','reserve']
                        assert [row['useful_need_kwh'] for row in dhw['useful_need_coverage']]==pytest.approx(
                            [stored_useful,lead_useful,reserve_useful])
                        assert sum(row['coverage_percent'] for row in dhw['useful_need_coverage'])==pytest.approx(100.)
                        assert sum(row['annual_carrier_input_kwh'] for row in dhw['generation_sources'] if row['source_id']==heater_id)>0.
                        assert dhw['useful_need_coverage'][0]['scope']=='mixed_store_outlet'
                        assert _dhw_heat_port_tables(dhw)[-1][0][0]=='Pokrytí užitečného odběru TV'
                        with monkeypatch.context() as patch:
                            patch.setitem(mixed,'thermal_output_kwh',mixed['thermal_output_kwh']+1.)
                            with pytest.raises(ValueError,match='Roční podíl zásobníku'):
                                penb_protocol_acceptance.systems_table(document)
                    continue
                rows = [row for row in sections['G']['services'] if row['service'] == 'dhw']
                assert [row['id'] for row in rows] == ['lead', 'water_only' if dispatch == 'heating_first' else 'reserve']
                assert [row['generator_input_kwh'] for row in rows] == pytest.approx([sum(water_lead) / .95, sum(water_reserve)])
                assert sum(row['coverage_percent'] for row in rows) == pytest.approx(100.)
                if residential_case:
                    water_source_book = plant['residential_dhw_coverage']['sources']
                    assert [row['useful_need_kwh'] for row in rows] == pytest.approx([sum(water_lead), sum(water_reserve)])
                    assert water_source_book['lead']['equivalent_active_hours'] == pytest.approx(sum(water_lead) / .75)
    source.write_bytes(b'Invalidated shared heating source evidence')
    with pytest.raises(ValueError, match='původní podklad'):
        compile_project(doc, cfg)


def test_residential_common_header_weights_useful_energy_by_zone_and_hour():
    import numpy as np
    from backend.penb_fitout_heat_water import residential_source_book
    from backend.penb_future_fitout import ResidentialHeatCoverage
    from test_epb_building import BASIS

    design = ResidentialHeatCoverage(method='CSN730331-1-A1-central-sources-runtime-and-power',
        source_basis=BASIS, residential_zone_ids=['A', 'B'], primary_source_id='main',
        supplemental_source_ids=['backup'], common_supply_boundary='fully_mixed_common_header_all_connected_sources')
    hourly_sources = {
        'main': dict(output=np.array([10., 5.]), carrier_input=np.array([12., 6.]),
                     operating_hours=np.array([1., .5]), available_power_kw=np.array([10., 10.])),
        'backup': dict(output=np.array([0., 5.]), carrier_input=np.array([0., 5.]),
                       operating_hours=np.array([0., 1.]), available_power_kw=np.array([0., 5.])),
    }
    room_heat = np.array([[8., 0.], [0., 6.]])
    service_fraction = np.array([1., .8])
    result = residential_source_book(design, ['A', 'B'], room_heat, hourly_sources, service_fraction)
    assert result['by_zone']['A']['coverage_percent_by_source'] == {'main': 100., 'backup': 0.}
    assert result['by_zone']['B']['coverage_percent_by_source'] == {'main': 50., 'backup': 50.}
    assert result['sources']['backup']['generator_input_kwh'] == pytest.approx(4.)
    hourly_sources['backup']['operating_hours'][1] = .5
    with pytest.raises(ValueError, match='provozní doba nepokrývají'):
        residential_source_book(design, ['A', 'B'], room_heat, hourly_sources, service_fraction)


def exchanger_design(basis, receivers, nominal_water):
    return dict(method='CSN-EN15316-4-8-8.3-room-led-hydronic-terminals', source_basis=basis,
        nominal_water_output_kw=nominal_water, combustion_efficiency_lhv=.8, burner_auxiliary_kw=.012,
        blower_auxiliary_kw=.005, standby_auxiliary_kw=.002, dispatch_priority=1,
        boundary='shared_terminal_header_no_storage_no_forced_ventilation_no_useful_auxiliary_heat',
        water_fraction_by_zone=receivers)


def stove_buffer_design(basis, *, external_rejection=True):
    return dict(source_basis=basis,ambient_basis=basis,declared_ambient_c=20.,charge_supply_c=65.,
        delivery_power_kw=.4,delivery_pump_kw=.025,charge_pump_kw=.03,
        surplus_control='documented_external_heat_rejection' if external_rejection else 'limit_firing_to_available_charge',
        external_rejection_kw=.6 if external_rejection else 0.,external_rejection_basis=basis if external_rejection else None,
        external_rejection_auxiliary_kw=.018 if external_rejection else 0.,
        layout=dict(method='CSN-EN15316-5:2026-MethodA-one-physical-water-store-v1',source_basis=basis,control_basis=basis,
            withdrawal_order='DHW_circulation_then_heating',simultaneous_dhw='report_shortfall_no_concurrent_backup',
            cold_c=10.,required_dhw_c=40.,heating_minimum_c=35.,heating_connection_layer=1,solar_connection_layer=1,
            store=dict(physical_store_id='buffer-stove',source_basis=basis,method_selection_basis=basis,
                connection_basis=basis,recoverable_basis=basis,density_kg_m3=1000.,specific_heat_wh_kg_k=1.16,
                layers_bottom_to_top=[dict(volume_l=100.,loss_w_k=1.,connection_factor=1.,additional_connection_loss_w_k=0.)],
                connection_method='declared_aggregate',recoverable_fraction=0.,maximum_c=55.),
            heaters_in_priority_order=[dict(physical_source_id='stove',source_basis=basis,control_basis=basis,layer=1,
                thermal_power_kw=.6,on_c=42.,off_c=50.,serves_heating=True,serves_dhw=False,connection='direct')]))


def test_stove_buffer_firing_limit_rejection_capacity_and_indoor_exchange():
    from backend.penb_fitout_stove_buffer import Buffer, _interval
    from test_epb_building import BASIS

    layout = stove_buffer_design(BASIS,external_rejection=False)
    design = Buffer.model_validate(layout)
    row,rejected,air,_ = _interval(design,[50.],20.,.3,.2,.5,.8,.75)
    assert row['heating_output_kwh'] == pytest.approx(.2)
    assert row['heater_input_kwh'] == rejected == air == 0.

    row,rejected,air,room = _interval(design,[40.],20.,.3,.4,.45,.8,.75)
    assert row['heater_input_kwh'] == pytest.approx(.3)
    assert row['heating_output_kwh'] == pytest.approx((.45-.4)/.8,abs=1e-9)
    assert room == pytest.approx(.45,abs=1e-9)

    indoor = stove_buffer_design(BASIS)
    indoor.update(declared_ambient_c=None,ambient_zone_id='Z1',external_rejection_kw=.2)
    indoor['layout']['store']['recoverable_fraction'] = .8
    indoor['layout']['heaters_in_priority_order'][0]['off_c'] = 42.5
    design = Buffer.model_validate(indoor)
    row,rejected,air,_ = _interval(design,[42.],20.,.3,0.,.5,0.,.75)
    assert row['heater_input_kwh'] == pytest.approx(.5*.116)
    assert rejected == pytest.approx(.2*(air/.8))
    assert row['recoverable_to_room_kwh'] == pytest.approx(.8*.001*(42.5-20.))

    event_design = Buffer.model_validate(dict(layout,charge_control_resolution='thermostat_event_uniform_within_hour'))
    initial,ambient,time_to_switch = 42.8,20.,.5
    capacity = .116
    fraction = .001*time_to_switch/capacity
    temperature_before_first_loss = (42.-ambient*fraction)/(1.-fraction)
    water_need = (initial-temperature_before_first_loss)*capacity/time_to_switch
    row,rejected,air,_ = _interval(event_design,[initial],ambient,.3,water_need,.5,0.,.75)
    assert [part['duration_h'] for part in row['subintervals']] == pytest.approx([.5,.5])
    assert row['subintervals'][0]['heater_input_kwh'] == 0.
    assert row['heater_input_kwh'] == pytest.approx(.15)
    assert row['heating_output_kwh'] == pytest.approx(water_need)
    assert air == pytest.approx(.2) and rejected == 0.


@pytest.mark.parametrize('hydronic', [False, True, 'buffer', 'indoor_buffer'],
    ids=['direct', 'water_exchanger', 'water_exchanger_buffer', 'water_exchanger_indoor_buffer'])
def test_local_supplemental_room_heater_passes_from_module3_to_annual_services_and_section_g(tmp_path, monkeypatch, hydronic):
    from backend import (penb_active_coupling, penb_active_systems, penb_document_contract,
        penb_pipeline_document_inputs, penb_reference_hvac)
    from backend.geometry import room_volume
    from backend.models import Document, Room
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference

    indoor_buffer = hydronic == 'indoor_buffer'
    buffered = indoor_buffer or hydronic == 'buffer'
    recovery_fraction = .2 if indoor_buffer else 0.

    room = Room(id='Z1', name='Dwelling', height=2.7, floor_boundary='outdoors',
        polygon=[(0, 0), (10, 0), (10, 8), (0, 8)])
    doc = Document(id='fitout-local-supplement', name='Dwelling with supplementary stove', rooms=[room])
    basis, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    cfg.heating.performance = .95
    cfg.heating.auxiliary_active_w = 0.
    use = cfg.zones['Z1']
    use.profile_id = 'Obyt2'
    use.residential = use.mechanical_ventilation = use.cooling_enabled = True
    availability = [0. if hour % 24 < 8 else .5 for hour in range(8760)]
    zero_auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    stove = dict(id='stove', source_basis=basis, carrier='wood', nominal_room_output_kw=.8, available_fraction=availability)
    if hydronic:
        stove.update(category='manual_water_exchanger', water_exchanger=exchanger_design(basis, {'Z1':1.}, .6))
        if buffered:
            buffer = stove_buffer_design(basis)
            if indoor_buffer:
                buffer.update(declared_ambient_c=None,ambient_zone_id='Z1',
                    charge_control_resolution='thermostat_event_uniform_within_hour')
                buffer['layout']['store']['recoverable_fraction'] = recovery_fraction
            stove['water_exchanger'].update(method='CSN-EN15316-4-8-8.3-room-led-hydronic-buffer',
                boundary='shared_terminal_header_via_buffer_no_forced_ventilation_no_useful_auxiliary_heat',
                buffer=buffer)
    else:
        stove.update(category='manual_storage_large_room', seasonal_efficiency_lhv=.8,
            room_volume_m3=.70 * room_volume(doc, room),
            auxiliary=dict(zero_auxiliary, regulation_power_w=12., operating_fraction=availability))
    fitout = scope(basis, heating=dict(status='distribution_only', shared_ahu_heating_basis=basis,
        heating_design=dict(carrier='gas', auxiliary=zero_auxiliary, distribution_boundary='inside',
            indoor_distribution_recovery_fraction=0.), local_supplemental_heating=[stove]))
    use.future_fitout = FutureFitout.model_validate(dict(fitout, intended_profile_id=use.profile_id))
    attach_hourly_reference(cfg, ['classification', 'requirement'])
    invalid = cfg.model_copy(deep=True)
    wrong_stove = invalid.zones['Z1'].future_fitout.services['heating'].local_supplemental_heating[0]
    if hydronic:
        wrong_stove.water_exchanger.water_fraction_by_zone = {'missing':1.}
    else:
        wrong_stove.room_volume_m3 *= .99
    with pytest.raises(ValueError, match='obytnou větev' if hydronic else 'nejméně 70 %'):
        compile_project(doc, invalid)
    compiled = compile_project(doc, cfg)
    refs = build_references(compiled, cfg, requirement_regime='nzeb_2022')
    raw = active_profiles(cfg, compiled, refs).model_dump(mode='json')
    for role in raw['ahu']:
        raw['coil_supplies'][role][0]['heating_distribution_efficiency'] = .9
    active = penb_active_systems.ActiveSystems.model_validate(raw)
    for role, prepared in penb_reference_hvac.prepare(compiled, refs, active_systems=active).items():
        reference = role != 'actual'
        assignment = prepared.zone_rules['Z1']['future_terminals_with_active_ahu']['heating']
        assert assignment.get('local_supplemental_heating') == (None if reference else
            [use.future_fitout.services['heating'].local_supplemental_heating[0].model_dump(mode='json')])
        result = penb_active_coupling.coupled_systems(prepared.case, compiled['services'], cfg,
            active_systems=active, compiled=compiled, is_reference=reference,
            reference_purpose=role if reference else None)
        room_needs = [max(0., row['zones']['Z1']['power_w']) / 1000 for row in result['thermal']['hourly']]
        maximum = .35 if hydronic else .50
        water_to_air = .6 / .8 if hydronic else 0.
        room_eff = .88 * .9
        useful_per_air = 1. + water_to_air * room_eff
        local_air = [min(maximum * need / useful_per_air, .8 * available)
            for need, available in zip(room_needs, availability, strict=True)]
        local_water = [q*water_to_air for q in local_air]
        if buffered:
            local_air = [min(maximum*need,.8*available) for need,available in zip(room_needs,availability,strict=True)]
            ambient = [row['zones']['Z1']['air_temperature_c'] for row in result['thermal']['hourly']] if indoor_buffer else [20.]*8760
            def solve_store(initial):
                temperature = initial
                flows = []
                for need,air,room_c in zip(room_needs,local_air,ambient,strict=True):
                    produced = air*water_to_air
                    demand = min(.4,(maximum*need-air)/room_eff)

                    def balance(start,duration,charge_allowed):
                        available = produced*duration if charge_allowed else 0.
                        taken = min(demand*duration,max(0.,(start-35.)*.116)+available)
                        remaining_stock = .116*start-taken
                        charged = min(available,50.*.116-remaining_stock) if remaining_stock<=42.*.116 else 0.
                        lost = .001*duration*((remaining_stock+charged)/.116-room_c)
                        return (remaining_stock+charged-lost)/.116,taken,charged,lost

                    if indoor_buffer and produced and temperature>42.:
                        end,taken,charged,lost = balance(temperature,1.,False)
                        if end<42.:
                            lo,hi = 0.,1.
                            for _ in range(35):
                                mid = (lo+hi)/2.
                                if balance(temperature,mid,False)[0]>42.:
                                    lo=mid
                                else:
                                    hi=mid
                            mid_temp,first_draw,_,first_loss = balance(temperature,hi,False)
                            end,taken,charged,lost = balance(mid_temp,1.-hi,True)
                            taken += first_draw
                            lost += first_loss
                    else:
                        end,taken,charged,lost = balance(temperature,1.,True)
                    temperature = end
                    flows.append((taken,charged,produced-charged,lost))
                return temperature, flows

            initial = 50.
            for _ in range(12):
                end,flows = solve_store(initial)
                if abs(end-initial)<1e-8:
                    break
                initial = end
            assert abs(end-initial)<1e-8
            local_water, charged, rejected, storage_loss = zip(*flows)
        room_heat = sum(room_needs)
        local_heat = 0. if reference else sum(local_air) + sum(local_water)*room_eff
        local_fuel = 0. if reference else sum(local_air) * (1. + water_to_air) / .8
        coil_heat = result['current_ahu_result']['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']['heating']
        central_fuel = ((room_heat - local_heat) / (.88 * .9) + coil_heat / .9) / (.92 if reference else .95)
        systems = result['systems']
        assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(central_fuel)
        assert systems['zones']['Z1']['heating_generator_input_kwh'] == pytest.approx(central_fuel + local_fuel)
        if reference:
            assert 'fitout_local_supplemental_heating' not in systems
            assert 'wood' not in systems['carrier_end_uses_kwh']
            continue
        assert 0. < local_heat < maximum * room_heat
        assert systems['carrier_end_uses_kwh']['wood']['heating'] == pytest.approx(local_fuel)
        if hydronic:
            expected_aux = sum(.012 * q/.8 + .005 * available + .002 * (available - q/.8)
                for q, available in zip(local_air, availability, strict=True))
            ledger = systems['fitout_local_supplemental_heating']['Z1']['stove']
            assert ledger['room_heat_kwh'] == pytest.approx(sum(local_air))
            assert ledger['water_generator_output_kwh'] == pytest.approx(sum(local_air) * water_to_air)
            assert systems['fitout_shared_ahu_heating_plant']['terminals_by_zone']['Z1'][
                'local_water_generator_output_kwh'] == pytest.approx(sum(local_water))
            if buffered:
                assert any(q>0. and available==0. for q,available in zip(local_water,availability,strict=True))
                assert min(sum(charged),sum(rejected),sum(storage_loss))>0.
                expected_aux += .03/.6*sum(charged)+.025/.4*sum(local_water)+.018/.6*sum(rejected)
                storage = ledger['water_buffer']
                assert storage['charged_water_kwh'] == pytest.approx(sum(charged))
                assert storage['rejected_water_kwh'] == pytest.approx(sum(rejected))
                assert storage['signed_storage_loss_kwh'] == pytest.approx(sum(storage_loss))
                assert storage['delivered_water_kwh'] == pytest.approx(sum(local_water))
                assert storage['initial_layer_temperatures_c'] == pytest.approx([initial])
                assert storage['final_layer_temperatures_c'] == pytest.approx([end])
                assert storage['recoverable_loss_kwh'] == pytest.approx(recovery_fraction*sum(storage_loss))
                if indoor_buffer:
                    assert storage['hours_with_thermostat_substep'] > 0
                    assert min(storage_loss) < 0. < max(storage_loss)
                    assert result['applied_recoveries_kwh']['Z1'] == pytest.approx(
                        [recovery_fraction*q for q in storage_loss],abs=1e-6)
                    native = result['thermal']['signed_room_system_heat_audit']['Z1']
                    assert native['convective_kwh']+native['radiant_kwh'] == pytest.approx(
                        recovery_fraction*sum(min(0.,q) for q in storage_loss),abs=1e-4)
        else:
            expected_aux = sum(.012 * available for q, available in zip(local_air, availability, strict=True) if q > 1e-9)
        assert systems['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(expected_aux)
        assert systems['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(expected_aux)
        raw_cfg = cfg.model_dump(mode='json')
        document = dict(configuration=raw_cfg, cases={'actual': result},
            document_operands=penb_pipeline_document_inputs.build(compiled, cfg))
        table = penb_protocol_acceptance.systems_table(document)
        sections, errors = penb_document_contract.formal_data(document, raw_cfg, {'systems': table})
        rows = {row['id']: row for row in sections['G']['services'] if row['service'] == 'heating'}
        assert set(rows) == {'stove', 'heating'}, errors
        assert rows['stove']['useful_need_kwh'] == pytest.approx(local_heat)
        assert rows['stove']['generator_input_kwh'] == pytest.approx(local_fuel)
        assert rows['stove']['coverage_percent'] == pytest.approx(100 * local_heat / (room_heat + coil_heat))
        assert rows['heating']['coverage_percent'] + rows['stove']['coverage_percent'] == pytest.approx(100.)
        if hydronic:
            assert rows['stove']['nominal_output_kw'] == pytest.approx(1.4)
            assert rows['stove']['generation_factor'] == pytest.approx(.8)
            input_to_emitters = sum(local_air)+.9*sum(local_water)
            assert rows['stove']['distribution_storage_efficiency'] == pytest.approx(input_to_emitters/(sum(local_air)*(1.+water_to_air)))
            assert rows['stove']['emission_efficiency'] == pytest.approx(local_heat/input_to_emitters)
            if buffered:
                storage['rejected_water_kwh'] += 1.
                with pytest.raises(ValueError,match='odvedený přebytek'):
                    penb_protocol_acceptance.systems_table(document)


@pytest.mark.parametrize('category,expected_air', [('manual_water_exchanger', .35), ('automatic_water_exchanger', .25)])
def test_stove_water_follows_room_output_and_respects_automatic_load_limit(category, expected_air):
    import numpy as np
    from types import SimpleNamespace
    from backend.penb_fitout_heat_water import _local_heating_books
    from backend.penb_future_fitout import LocalSupplementalHeating
    from test_epb_building import BASIS

    stove = LocalSupplementalHeating(id='s', source_basis=BASIS, category=category, carrier='pellets',
        nominal_room_output_kw=1., available_fraction=.6,
        water_exchanger=exchanger_design(BASIS, {'B':.4, 'C':.6}, 4.))
    # Equation 81 with a 1 kWh host need gives a 0.25 h firing bound at 1+4 kW and eta=.8.
    # The second hour has no recipient B load. Both outlets must then stop.
    heat = np.array([[1., 1.], [8., 0.], [12., 12.]])
    design = SimpleNamespace(distribution_boundary='inside')
    zones = {zid:SimpleNamespace(local_supplemental_heating=[stove] if zid=='A' else [], heating_design=design)
        for zid in ('A','B','C')}
    assignments = {'A':{'heating':{'local_supplemental_heating':[stove.model_dump(mode='json')]}}}
    carriers, auxiliary = {}, np.zeros(2)
    residual, ports, audit = _local_heating_books(['A','B','C'], heat, zones, assignments, carriers, auxiliary)
    row = audit['A']['s']
    assert row['room_heat_kwh'] == pytest.approx(expected_air)
    assert ports['B'] == pytest.approx([.4 * 4 * expected_air, 0.])
    assert ports['C'] == pytest.approx([.6 * 4 * expected_air, 0.])
    assert residual['A'] == pytest.approx([1. - expected_air, 1.])
    assert residual['C'] == pytest.approx([12. - .6 * 4 * expected_air * .9 * .88, 12.])
    assert carriers['pellets'] == pytest.approx([expected_air * 5 / .8, 0.])
    assert auxiliary == pytest.approx([.012*expected_air + .005*.6 + .002*(.6-expected_air), .007*.6])


def test_local_heater_annual_cap_uses_actual_delivered_room_heat():
    import numpy as np

    from backend.penb_fitout_heat_water import _local_heat
    from backend.penb_future_fitout import LocalSupplementalHeating
    from test_epb_building import BASIS

    auxiliary = dict(source_basis=BASIS, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    common = dict(source_basis=BASIS, nominal_room_output_kw=10., seasonal_efficiency_lhv=.8,
        available_fraction=1., auxiliary=auxiliary)
    schedule = [1., 0.] * 4380
    room = np.array([1., 4.] * 4380)
    manual = LocalSupplementalHeating(id='manual', category='manual_no_storage', carrier='wood',
        requested_fraction=schedule, **common)
    unflued = LocalSupplementalHeating(id='unflued', category='without_flue', carrier='lpg', **common)
    pellet = LocalSupplementalHeating(id='pellet', category='automatic_no_storage', carrier='pellets', **common)
    carriers = {}
    left, audit = _local_heat([manual, unflued, pellet], room, 'Z', carriers, np.zeros(8760))
    assert left[:2].tolist() == pytest.approx([0., 2.8])
    assert audit['manual']['useful_need_kwh'] == 4380.
    assert audit['unflued']['generator_input_kwh'] == 0.
    assert audit['pellet']['useful_need_kwh'] == pytest.approx(1.2 * 4380)
    assert carriers['wood'].sum() == pytest.approx(4380. / .8)
    with pytest.raises(ValueError, match='roční podíl lokálního zdroje'):
        _local_heat([manual], room[::-1], 'Z', {}, np.zeros(8760))


@pytest.mark.parametrize('mode', ['heating', 'alternating_heating_and_water', 'simultaneous_heating_and_water',
    'modulating_simultaneous_heating_and_water'])
def test_residential_bivalent_curve_drives_ahu_and_terminal_heating_and_section_g(tmp_path, monkeypatch, mode):
    from backend import (penb_active_coupling, penb_active_systems, penb_climate, penb_document_contract,
        penb_pipeline_document_inputs, penb_pipeline_services, penb_reference_hvac)
    from backend.models import Document, Room
    from backend.penb_future_fitout import BIVALENT_CURVE_METHOD, BIVALENT_DHW_CURVE_METHOD, ResidentialHeatCoverage
    from backend.penb_shared_supply import Supply
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference
    shared_water = mode != 'heating'
    modulating_joint = mode == 'modulating_simultaneous_heating_and_water'
    joint_mode = modulating_joint or mode == 'simultaneous_heating_and_water'

    doc = Document(id='fitout-bivalent-heating', name='Dwelling with common header', rooms=[Room(
        id='Z1', name='Dwelling', height=2.7, floor_boundary='outdoors', polygon=[(0, 0), (10, 0), (10, 8), (0, 8)])])
    basis, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    use = cfg.zones['Z1']
    use.mechanical_ventilation = use.cooling_enabled = True
    cfg.heating.performance, cfg.heating.auxiliary_active_w = 1., 0.
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    source_ids = ['heat-pump', 'backup']
    use.future_fitout = FutureFitout.model_validate(dict(scope(basis, heating=dict(status='distribution_only',
        shared_ahu_heating_basis=basis, shared_ahu_heating_source_ids=source_ids,
        heating_design=dict(carrier='gas', auxiliary=auxiliary, distribution_boundary='inside',
                            indoor_distribution_recovery_fraction=0.))), intended_profile_id=use.profile_id))
    cfg.shared_ahu_residential_heating = ResidentialHeatCoverage(
        method=BIVALENT_CURVE_METHOD, source_basis=basis, bivalent_control_basis=basis,
        residential_zone_ids=['Z1'], primary_source_id='heat-pump', supplemental_source_ids=['backup'],
        shared_dhw=dict(method=BIVALENT_DHW_CURVE_METHOD, source_basis=basis, primary_source_id='heat-pump',
            common_supply_boundary='fully_mixed_common_header_all_connected_sources') if shared_water else None,
        common_supply_boundary='fully_mixed_common_header_all_connected_sources')

    temperatures = [hour['temperature_c'] for hour in penb_climate.hourly()]
    low, high = -40., 45.
    assert low < min(temperatures) < max(temperatures) < high
    low_power, high_power = .4, 2.1
    full_load = [low_power + (high_power - low_power) * (temp - low) / (high - low) for temp in temperatures]
    profile = dict(method='EN15316-4-2:2017-A-continuous-electric-18-24-31-32',
        scope='dedicated_heating_continuous_modulation_no_cycling_no_storage',
        source_basis=basis, performance_at_actual_conditions_basis=basis, no_additional_generation_losses_confirmed=True,
        no_external_auxiliary_inside_this_profile_confirmed=True, idle_losses_outside_conditioned_zones_confirmed=True,
        performance_map=dict(source_basis=basis, test_basis='EN14511_full_load',
            source_inlet_c=[low, high], condenser_outlet_c=[30., 45.],
            full_load_output_kw=[[low_power, high_power], [low_power, high_power]],
            full_load_cop=[[3., 3.], [3., 3.]]),
        operating_conditions=[dict(source_inlet_c=temp, condenser_outlet_c=35.,
            minimum_continuous_load_ratio=.2, included_auxiliary_kw=0., powered=temp > -8.) for temp in temperatures])
    heating_capacity = [q if t > -8. else 0. for t, q in zip(temperatures, full_load, strict=True)]
    water_capacity = [.6 * q if t > -5. else 0. for t, q in zip(temperatures, full_load, strict=True)]
    available = [.8 if i % 2 else 1. for i in range(8760)]
    joint_ratings = [(.5 * cap, .25 * cap) for cap in full_load]
    joint_powered = [joint_mode and i % 3 != 0 and t > -6. for i, t in enumerate(temperatures)]
    joint_cop = 2.9
    if shared_water:
        cfg.hot_water.enabled = True
        cfg.hot_water.storage_l = cfg.hot_water.pipe_length_m = 0.
        cfg.hot_water.generator.performance, cfg.hot_water.generator.auxiliary_active_w = 1., 0.
        water_profile = dict(profile, scope='alternating_heating_dhw_service_no_cycling',
            performance_map=dict(profile['performance_map'], condenser_outlet_c=[45., 60.],
                full_load_output_kw=[[.6 * low_power, .6 * high_power]] * 2, full_load_cop=[[2.4, 2.4]] * 2),
            operating_conditions=[dict(item, condenser_outlet_c=55., powered=item['source_inlet_c'] > -5.)
                for item in profile['operating_conditions']])
        heating_profile = dict(profile, scope='alternating_heating_dhw_service_no_cycling',
            operating_conditions=[dict(item, included_auxiliary_kw=.012) for item in profile['operating_conditions']])
        pump_profile = dict(method='EN15316-4-2-A-6.6.3-alternating-dhw-first', source_basis=basis,
            heating=heating_profile, dhw=water_profile, minimum_heating_load='use_following_sources')
        pump_key = 'alternating_heat_pump'
        if joint_mode:
            pump_key = 'simultaneous_heat_pump'
            pump_profile.update(method='EN15316-4-2-5.9-tested-simultaneous-full-load', joint_test_basis=basis,
                joint_operating_conditions_basis=basis, control='joint_full_load_first_then_dhw_then_heating',
                joint_points=[dict(source_inlet_c=temp, heating_outlet_c=35., dhw_outlet_c=55.,
                    heating_output_kw=ratings[0], dhw_output_kw=ratings[1], total_cop=joint_cop, powered=on)
                    for temp, ratings, on in zip(temperatures, joint_ratings, joint_powered, strict=True)])
        if modulating_joint:
            pump_profile.update(method='EN15316-4-2-5.9-tested-simultaneous-load-map', joint_control_basis=basis,
                control='joint_priority_within_tested_map_then_dhw_then_heating', joint_priority='dhw_first',
                interpolation_basis=basis, interpolation_cells=[(0,1)],
                joint_points=[dict(source_inlet_c=temp, heating_outlet_c=35., dhw_outlet_c=55., powered=on,
                    settings=[dict(heating_output_kw=h*cap,dhw_output_kw=w*cap,electricity_kw=(h/3.4+w/2.1)*cap)
                        for h,w in ((.2,.55),(.55,.2))])
                    for temp,cap,on in zip(temperatures,full_load,joint_powered,strict=True)])
        shared_fields = dict(source_basis=basis, auxiliary_active_w=0., auxiliary_standby_w=0.,
            available_hours=1., standby_heating_fraction=.6)
        sources = [
            dict(shared_fields, id='heat-pump', kind='heat_pump', carrier='electricity', performance_basis='cop',
                heating_performance=1., dhw_performance=1., heating_available_kw=heating_capacity,
                dhw_available_kw=water_capacity, available_hours=available, auxiliary_standby_w=8.,
                **{pump_key:pump_profile}),
            dict(shared_fields, id='backup', kind='boiler', carrier='gas', performance_basis='net_calorific_value',
                heating_performance=.95, dhw_performance=.95, heating_available_kw=50., dhw_available_kw=50.),
        ]
        cfg.shared_heating_dhw_supply = Supply(method='declared_performance_shared_time_budget', source_basis=basis,
            service_priority='dhw_first', sources=sources)
        with pytest.raises(ValueError, match='vyžaduje přednost TV'):
            Supply(method='declared_performance_shared_time_budget', source_basis=basis,
                service_priority='heating_first', sources=cfg.shared_heating_dhw_supply.sources)
    else:
        cfg.heating_supply = penb_assessment_models.HeatingSupply.model_validate(dict(
            dispatch='priority', source_basis=basis, common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',
            below_minimum_heat_pump_control='use_following_sources', minimum_load_control_basis=basis,
            sources=[
                dict(id='heat-pump', source_basis=basis, dedicated_to_heating=True, kind='heat_pump', carrier='electricity',
                     performance_basis='cop', available_power_kw=heating_capacity,
                     auxiliary_active_w=0., auxiliary_operation='heat_pump_continuous_included_auxiliary', heat_pump_profile=profile),
                dict(id='backup', source_basis=basis, dedicated_to_heating=True, kind='boiler', carrier='gas',
                     performance=.95, performance_basis='net_calorific_value', available_power_kw=50.,
                     auxiliary_active_w=0., auxiliary_operation='continuous_modulation_when_supplying')]))
    attach_hourly_reference(cfg, ['classification', 'requirement'])
    wrong_curve = cfg.model_copy(deep=True)
    if shared_water:
        wrong_curve.shared_heating_dhw_supply.sources[0].dhw_available_kw = [0.] * 8760
    else:
        wrong_curve.heating_supply.sources[0].available_power_kw = [0.] * 8760
    with pytest.raises(ValueError, match='odpovídat hodinové výkonové křivce'):
        compile_project(doc, wrong_curve)
    if joint_mode:
        wrong_temperature = cfg.model_copy(deep=True)
        wrong_temperature.shared_heating_dhw_supply.sources[0].simultaneous_heat_pump.joint_points[0].dhw_outlet_c = 52.
        with pytest.raises(ValueError, match='teplotám obou služeb'):
            compile_project(doc, wrong_temperature)
    compiled = compile_project(doc, cfg)
    refs = build_references(compiled, cfg, requirement_regime='nzeb_2022')
    active = active_profiles(cfg, compiled, refs)
    role_inputs = penb_reference_hvac.prepare(compiled, refs, active_systems=active)
    assert all(role_inputs[role].zone_rules['Z1'].get('residential_heat_source_coverage') is None for role in refs)
    assert role_inputs['actual'].zone_rules['Z1']['residential_heat_source_coverage']['method'] == BIVALENT_CURVE_METHOD
    if shared_water:
        handoffs = penb_reference_hvac.describe(role_inputs)['roles']
        assert handoffs['actual'][pump_key]['performance_maps'] == {'heating': basis, 'dhw': basis}
        assert all(pump_key not in handoffs[role] for role in refs)
        if joint_mode:
            assert handoffs['actual'][pump_key]['joint_test_basis'] == basis
        if modulating_joint:
            assert handoffs['actual'][pump_key]['joint_control_basis'] == basis
            assert handoffs['actual'][pump_key]['joint_interpolation_basis'] == basis
            assert handoffs['actual'][pump_key]['joint_priority'] == 'dhw_first'
        bad = {**compiled['services'], pump_key+'_handoff':{}}
        with pytest.raises(ValueError, match='shodný rozpočet času'):
            penb_pipeline_services.calculate({}, bad, cfg, active_systems=active)
    for role, prepared in role_inputs.items():
        is_reference = role != 'actual'
        result = penb_active_coupling.coupled_systems(prepared.case, compiled['services'], cfg,
            active_systems=active, compiled=compiled, is_reference=is_reference,
            reference_purpose=role if is_reference else None)
        systems = result['systems']
        plant = systems['fitout_shared_ahu_heating_plant']
        if is_reference:
            assert 'residential_coverage' not in plant
            assert systems['heating_source_dispatch'] is None
            assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(plant['generator_output_need_kwh'] / .92)
            if shared_water:
                assert systems['shared_heating_dhw_dispatch'] is None
                assert systems['dhw_source_dispatch'] is None
            continue
        thermal_hours = result['thermal']['hourly']
        coil_hours = result['current_ahu_result']['zones']['Z1']['hourly']
        pump = backup = covered_by_pump = 0.
        simultaneous = heating_below_cutoff = below_modulation = hours_both = 0
        pump_water = backup_water = standby = pump_electricity = water_electricity = 0.
        joint_heat = joint_water = joint_runtime = 0.
        joint_heat_electricity = joint_water_electricity = 0.
        joint_count = interpolated_hours = 0
        dhw_l = compiled['services']['zones']['Z1']['dhw_l']
        for i, (temp, cap, hour, air) in enumerate(zip(temperatures, full_load, thermal_hours, coil_hours, strict=True)):
            room_heat = max(0., hour['zones']['Z1']['power_w']) / 1000
            coil_heat = air['coil_useful_heat_by_service_kwh']['heating']
            requested = room_heat / (.88 * .9) + coil_heat
            duration = 1.
            q_joint_h = q_joint_w = e_joint_h = e_joint_w = 0.
            if shared_water:
                water_need = dhw_l[i] * 4.18 * (cfg.hot_water.hot_c-cfg.hot_water.cold_c)/3600
                duration = available[i]
                if joint_powered[i]:
                    if modulating_joint:
                        # Independent solution for this constant-sum line. For
                        # priority water, maximize water at minimum H/W, then
                        # maximize H within the time budget and maximum H/W.
                        lo, hi = .2*cap, .55*cap
                        q_joint_w = min(water_need, hi*duration, hi/lo*requested)
                        q_joint_h = min(requested, (lo+hi)*duration-q_joint_w, hi/lo*q_joint_w)
                        active_time = (q_joint_h+q_joint_w)/(lo+hi)
                        electricity = q_joint_h/3.4+q_joint_w/2.1
                        interpolated_hours += active_time > 1e-9 and lo+1e-8 < q_joint_h/active_time < hi-1e-8
                    else:
                        ph, pw = joint_ratings[i]
                        active_time = min(duration, requested/ph, water_need/pw)
                        q_joint_h, q_joint_w = active_time*ph, active_time*pw
                        electricity = (q_joint_h+q_joint_w)/joint_cop
                    if active_time:
                        e_joint_h = electricity*q_joint_h/(q_joint_h+q_joint_w)
                        e_joint_w = electricity-e_joint_h
                    joint_heat += q_joint_h
                    joint_water += q_joint_w
                    joint_heat_electricity += e_joint_h
                    joint_water_electricity += e_joint_w
                    joint_runtime += active_time
                    joint_count += active_time > 1e-9
                    duration -= active_time
                water_heat = min(max(0.,water_need-q_joint_w), water_capacity[i] * duration)
                water_time = water_heat / water_capacity[i] if water_capacity[i] else 0.
                duration = max(0., duration - water_time)
                pump_water += water_heat + q_joint_w
                water_electricity += water_heat/2.4 + e_joint_w
                backup_water += water_need - water_heat - q_joint_w
            remaining = max(0.,requested-q_joint_h)
            lead = min(remaining, cap * duration) if temp > -8. and remaining >= .2 * cap * duration else 0.
            covered = lead + q_joint_h
            pump += covered
            backup += requested - covered
            if shared_water:
                hours_both += lead > 1e-9 and water_time > 1e-9
                standby += .008 * duration if not lead else 0.
                pump_electricity += e_joint_h
                if lead:
                    ratio = lead / (cap * duration)
                    compressor_full = cap / 3 - .012
                    compressor_min = .20 * cap / 3 - .012
                    cop_full = cap / compressor_full
                    cop_min = .20 * cap / compressor_min
                    cop = cop_full + (cop_min - cop_full) * (1 - ratio) / .80
                    pump_electricity += lead / cop + .012 * duration
            else:
                pump_electricity += lead / 3
            if requested > 0.:
                covered_by_pump += (room_heat + coil_heat) * covered / requested
            simultaneous += covered > 1e-9 and requested - covered > 1e-9
            heating_below_cutoff += temp <= -8. and requested > 0.
            below_modulation += temp > -8. and 0. < remaining < .2 * cap * duration
        assert min(pump, backup, simultaneous, heating_below_cutoff, below_modulation) > 0
        witness = plant['residential_coverage']['bivalent_dispatch']
        assert witness['hours_checked'] == 8760 and witness['simultaneous_operation_hours'] == simultaneous
        assert systems['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(pump_electricity + .6 * standby)
        assert systems['carrier_end_uses_kwh']['ambient']['heating'] == pytest.approx(pump - pump_electricity)
        assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(backup / .95)
        raw = cfg.model_dump(mode='json')
        document = dict(configuration=raw, cases={'actual': result},
            document_operands=penb_pipeline_document_inputs.build(compiled, cfg))
        systems_table = penb_protocol_acceptance.systems_table(document)
        sections, errors = penb_document_contract.formal_data(document, raw, {'systems': systems_table})
        rows = [row for row in sections['G']['services'] if row['service'] == 'heating']
        assert [row['id'] for row in rows] == source_ids, errors
        assert rows[0]['generation_factor'] == pytest.approx(pump / pump_electricity)
        assert rows[0]['useful_need_kwh'] == pytest.approx(covered_by_pump)
        assert sum(row['coverage_percent'] for row in rows) == pytest.approx(100.)
        if shared_water:
            assert min(pump_water, backup_water, hours_both, standby) > 0.
            assert witness['hours_serving_both_in_sequence'] == hours_both
            assert witness['maximum_combined_hourly_runtime'] == pytest.approx(1.)
            assert systems['carrier_end_uses_kwh']['electricity']['dhw'] == pytest.approx(water_electricity + .4 * standby)
            assert systems['carrier_end_uses_kwh']['ambient']['dhw'] == pytest.approx(pump_water - water_electricity)
            assert systems['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(backup_water / .95)
            water_rows = [row for row in sections['G']['services'] if row['service'] == 'dhw']
            assert [row['id'] for row in water_rows] == source_ids, errors
            assert [row['generation_factor'] for row in water_rows] == pytest.approx([pump_water/water_electricity,.95])
            assert [row['useful_need_kwh'] for row in water_rows] == pytest.approx([pump_water,backup_water])
            assert sum(row['coverage_percent'] for row in water_rows) == pytest.approx(100.)
            if joint_mode:
                assert min(joint_heat,joint_water,joint_count) > 0.
                joint = systems['shared_heating_dhw_dispatch']['sources'][0]['joint_operation']
                assert joint['heat_by_service_kwh'] == pytest.approx(dict(heating=joint_heat,dhw=joint_water))
                assert joint['electricity_by_service_kwh'] == pytest.approx(dict(heating=joint_heat_electricity,dhw=joint_water_electricity))
                assert joint['electricity_kwh'] == pytest.approx(joint_heat_electricity+joint_water_electricity)
                assert joint['hours'] == pytest.approx(joint_runtime)
                assert witness['hours_with_joint_output'] == joint_count
                if modulating_joint:
                    assert interpolated_hours > 0
                    joint['joint_priority'] = 'heating_first'
                    with pytest.raises(ValueError,match='společný zkušební režim'):
                        penb_protocol_acceptance.systems_table(document)


def test_tabular_bivalence_limits_each_occupied_zone_on_its_annual_useful_heat():
    import numpy as np
    from backend.penb_fitout_heat_water import residential_source_book, tabular_heating_cap
    from backend.penb_future_fitout import BIVALENT_TABLE_METHOD, ResidentialHeatCoverage, TabularBivalentHeating
    from test_epb_building import BASIS

    with pytest.raises(ValueError,match='přesahuje mez'):
        TabularBivalentHeating(source_basis=BASIS,heat_pump_type='air_to_water',requested_fraction=.95)
    with pytest.raises(ValueError,match='8 760 hodin'):
        TabularBivalentHeating(source_basis=BASIS,heat_pump_type='air_to_water',requested_fraction=[.80,.97])
    coverage = ResidentialHeatCoverage(method=BIVALENT_TABLE_METHOD,source_basis=BASIS,residential_zone_ids=['A','B'],
        primary_source_id='pump',supplemental_source_ids=['backup'],
        common_supply_boundary='fully_mixed_common_header_all_connected_sources',
        tabular_bivalent=TabularBivalentHeating(source_basis=BASIS,heat_pump_type='air_to_water',
            requested_fraction=[.80,.97]+[0.]*8758))
    heat = np.array([10.,10.]+[0.]*8758)
    capped = tabular_heating_cap(coverage,heat)['pump']
    assert capped[:3] == pytest.approx([8.,9.7,0.])
    series = {key:dict(output=output,carrier_input=output,operating_hours=np.ones(8760),available_power_kw=heat)
              for key,output in [('pump',capped),('backup',heat-capped)]}
    accepted = residential_source_book(coverage,['A','B'],np.stack((.75*heat,.25*heat)),series,np.ones(8760))
    assert accepted['tabular_bivalent_witness']['annual_fraction_by_zone'] == pytest.approx({'A':.885,'B':.885})
    heat_a = heat.copy()
    heat_a[1] = 0.
    with pytest.raises(ValueError,match='B: roční pokrytí'):
        residential_source_book(coverage,['A','B'],np.stack((heat_a,heat-heat_a)),series,np.ones(8760))
    default = coverage.model_copy(update={'tabular_bivalent':coverage.tabular_bivalent.model_copy(
        update={'requested_fraction':None})})
    residual = np.zeros((2,8760))
    residual[:,:3] = [[2.,2.,0.],[8.,8.,10.]]
    stored = np.zeros_like(residual)
    stored[:,:3] = [[1.,1.,1.],[2.,0.,2.]]
    capped = tabular_heating_cap(default, [10.]*8760, useful_by_zone=residual,
        useful_from_store=stored)['pump']
    assert capped[:3] == pytest.approx([10.,9.4,10.])


@pytest.mark.parametrize('pump_type,maximum,shared_water,solar_heat', [
    ('air_to_water', .94, False, False), ('water_or_ground_to_water', .96, True, False),
    ('air_to_water', .94, False, True),
    ('water_or_ground_to_water', .96, True, True),
])
def test_tabular_bivalence_passes_source_bound_heating_to_balance_and_section_g(tmp_path, monkeypatch,
        pump_type, maximum, shared_water, solar_heat):
    from backend import (penb_active_coupling, penb_document_contract, penb_pipeline_document_inputs,
        penb_reference_hvac, penb_shared_supply)
    from backend.models import Document, Room
    from backend.penb_future_fitout import (BIVALENT_TABLE_METHOD, ResidentialHeatCoverage,
        ResidentialSharedDHWCoverage, TabularBivalentHeating)
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference

    doc = Document(id='fitout-tabular-bivalence', name='Dwelling with tabular bivalence', rooms=[Room(
        id='Z1', name='Dwelling', height=2.7, floor_boundary='outdoors', polygon=[(0, 0), (10, 0), (10, 8), (0, 8)])])
    basis, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    use = cfg.zones['Z1']
    use.mechanical_ventilation = use.cooling_enabled = True
    cfg.heating.performance, cfg.heating.auxiliary_active_w = 1., 0.
    cfg.hot_water.enabled = shared_water
    cfg.hot_water.storage_l = cfg.hot_water.pipe_length_m = cfg.hot_water.generator.auxiliary_active_w = 0.
    cfg.hot_water.generator.performance = 1.
    solar_water = solar_heat and shared_water
    if solar_water:
        cfg.hot_water.hot_c = 55.
        cfg.hot_water.pipe_length_m = 2.
        cfg.hot_water.pipe_loss_wh_m_day = 150.
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    source_ids = ['pump', 'backup']
    use.future_fitout = FutureFitout.model_validate(dict(scope(basis, heating=dict(status='distribution_only',
        shared_ahu_heating_basis=basis, shared_ahu_heating_source_ids=source_ids,
        heating_design=dict(carrier='gas', auxiliary=auxiliary, distribution_boundary='inside',
            indoor_distribution_recovery_fraction=0.))), intended_profile_id=use.profile_id))
    cfg.shared_ahu_residential_heating = ResidentialHeatCoverage(method=BIVALENT_TABLE_METHOD, source_basis=basis,
        residential_zone_ids=['Z1'], primary_source_id='pump', supplemental_source_ids=['backup'],
        common_supply_boundary='fully_mixed_common_header_all_connected_sources',
        tabular_bivalent=TabularBivalentHeating(source_basis=basis, heat_pump_type=pump_type),
        shared_dhw=ResidentialSharedDHWCoverage(method='CSN730331-1-A1-other-combined-dhw-runtime-and-power',
            source_basis=basis,primary_source_id='pump',common_supply_boundary='fully_mixed_common_header_all_connected_sources')
            if shared_water else None)
    devices = [dict(id='pump',kind='heat_pump',carrier='electricity',source_basis=basis,performance_basis='cop'),
        dict(id='backup',kind='boiler',carrier='gas',source_basis=basis,performance_basis='net_calorific_value')]
    water_capacity = [.10 if k%2 else .50 for k in range(8760)]
    if shared_water:
        cfg.shared_heating_dhw_supply = penb_shared_supply.Supply.model_validate(dict(
            method='declared_performance_shared_time_budget', source_basis=basis, service_priority='dhw_first',
            sources=[dict(devices[0],heating_performance=3.,dhw_performance=2.5,heating_available_kw=2.,
                    dhw_available_kw=water_capacity,available_hours=1.,auxiliary_active_w=0.,auxiliary_standby_w=0.,standby_heating_fraction=.5),
                dict(devices[1],heating_performance=.95,dhw_performance=.95,heating_available_kw=50.,
                    dhw_available_kw=50.,available_hours=1.,auxiliary_active_w=0.,auxiliary_standby_w=0.,standby_heating_fraction=.5)]))
    else:
        cfg.heating_supply = penb_assessment_models.HeatingSupply.model_validate(dict(
            dispatch='parallel', source_basis=basis, common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',
            sources=[dict(device,dedicated_to_heating=True,performance=efficiency,available_power_kw=capacity,
                auxiliary_active_w=0.,auxiliary_operation='continuous_modulation_when_supplying')
                for device,efficiency,capacity in zip(devices,[3.,.95],[2.,50.],strict=True)]))
    attach_hourly_reference(cfg, ['classification', 'requirement'])
    compiled = compile_project(doc, cfg)
    refs = build_references(compiled, cfg, requirement_regime='nzeb_2022')
    active = active_profiles(cfg, compiled, refs)
    solar_context = None
    if solar_heat:
        from backend import penb_solar_thermal_main
        from test_penb import declaration
        from test_penb_solar_reporting import reporting
        from test_penb_solar_thermal_hourly import spec

        solar = spec(serve_dhw=solar_water,reporting=reporting(),
            project_connections=dict(source_basis=basis,heating=['Z1'],dhw=['Z1'] if solar_water else []))
        renewables = declaration('renewables',dict(installed=True,produces_electricity=False,
            solar_thermal=solar.model_dump(mode='json')))
        doc = penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[renewables]))
        solar_context = penb_solar_thermal_main.context(cfg,penb_solar_thermal_main.selection(doc,solar))
        compiled['pipeline_solar_thermal'] = solar.model_dump(mode='json')
    role_inputs = penb_reference_hvac.prepare(compiled, refs, active_systems=active)
    assert all(role_inputs[role].zone_rules['Z1'].get('residential_heat_source_coverage') is None for role in refs)
    selected = role_inputs['actual'].zone_rules['Z1']['residential_heat_source_coverage']
    assert selected['method'] == BIVALENT_TABLE_METHOD and selected['tabular_bivalent']['heat_pump_type'] == pump_type
    result = penb_active_coupling.coupled_systems(role_inputs['actual'].case, compiled['services'], cfg,
        active_systems=active, compiled=compiled,solar_context=solar_context)
    systems = result['systems']
    plant = systems['fitout_shared_ahu_heating_plant']
    pump = backup = useful_pump = water_pump = water_backup = solar_useful = solar_water_useful = 0.
    useful_water_pump = useful_water_backup = 0.
    water_pipe_loss = cfg.hot_water.pipe_length_m*cfg.hot_water.pipe_loss_wh_m_day/24000.
    water = compiled['services']['zones']['Z1']['dhw_l'] if shared_water else [0.]*8760
    solar_book = systems.get('solar_thermal')
    solar_hours = solar_book['hourly'] if solar_heat else [{'heating_kwh':0.,'dhw_kwh':0.}]*8760
    collector_heating_share = solar_book['auxiliary_heating_fraction'] if solar_heat else 0.
    for index, (row, air, litres, capacity, stored) in enumerate(zip(result['thermal']['hourly'],
            result['current_ahu_result']['zones']['Z1']['hourly'],water,water_capacity,solar_hours,strict=True)):
        room_heat = max(0.,row['zones']['Z1']['power_w'])/1000
        coil = air['coil_useful_heat_by_service_kwh']['heating']
        residual_room_at_source = max(0.,room_heat/(.88*.9)-stored['heating_kwh'])
        request = residual_room_at_source+coil
        solar_hour_useful = room_heat-residual_room_at_source*.88*.9
        solar_useful += solar_hour_useful
        remaining_useful = residual_room_at_source*.88*.9+coil
        water_useful = litres*4.18*(cfg.hot_water.hot_c-cfg.hot_water.cold_c)/3600
        water_residual = max(0.,water_useful-stored['dhw_kwh'])
        solar_water_useful += water_useful-water_residual
        water_request = water_residual+water_pipe_loss
        water_lead = min(capacity,water_request)
        water_pump += water_lead
        water_backup += water_request-water_lead
        if water_request:
            useful_water_pump += water_residual*water_lead/water_request
            useful_water_backup += water_residual*(water_request-water_lead)/water_request
        fraction = min(1.,maximum*(room_heat+coil)/remaining_useful) if remaining_useful else 0.
        lead = min(fraction*request,2.*(1.-water_lead/capacity))
        pump += lead
        backup += request-lead
        if solar_heat:
            auxiliary = stored['pump_kwh']+stored['controller_kwh']
            assert systems['hourly'][index]['heating_kwh'] == pytest.approx(
                lead+(request-lead)/.95+stored['heating_kwh']+auxiliary*collector_heating_share), index
            if solar_water:
                assert systems['hourly'][index]['dhw_kwh'] == pytest.approx(water_lead+
                    (water_request-water_lead)/.95+stored['dhw_kwh']+auxiliary*(1.-collector_heating_share)), index
        if request:
            useful_pump += remaining_useful*lead/request
    assert min(pump,backup) > 0.
    collector_aux = sum(row['pump_kwh']+row['controller_kwh'] for row in solar_hours) if solar_heat else 0.
    assert plant['generator_output_need_kwh'] == pytest.approx(pump+backup)
    assert systems['auxiliary_by_end_use_kwh']['heating'] == pytest.approx(collector_aux*collector_heating_share)
    dispatch = systems['heating_source_dispatch']['sources']
    assert [row['useful_output_kwh'] for row in dispatch] == pytest.approx([pump,backup])
    assert systems['carrier_end_uses_kwh']['electricity']['heating'] == pytest.approx(pump/3.+collector_aux*collector_heating_share)
    assert systems['carrier_end_uses_kwh']['ambient']['heating'] == pytest.approx(pump*2./3.)
    assert systems['carrier_end_uses_kwh']['gas']['heating'] == pytest.approx(backup/.95)
    if shared_water:
        lead = systems['shared_heating_dhw_dispatch']['sources'][0]
        assert lead['maximum_hourly_runtime'] <= 1.
        assert min(water_pump,water_backup) > 0.
        assert lead['services']['dhw']['useful_output_kwh'] == pytest.approx(water_pump)
        assert systems['carrier_end_uses_kwh']['electricity']['dhw'] == pytest.approx(
            water_pump/2.5+collector_aux*(1.-collector_heating_share))
        assert systems['carrier_end_uses_kwh']['gas']['dhw'] == pytest.approx(water_backup/.95)
    witness = plant['residential_coverage']['tabular_bivalent_witness']
    assert witness['maximum_annual_fraction'] == maximum
    assert witness['annual_fraction_by_zone']['Z1'] == pytest.approx(useful_pump/plant['useful_heating_kwh'])
    if solar_heat:
        assert solar_useful>0.
        zone = plant['residential_coverage']['by_zone']['Z1']
        assert zone['useful_heat_from_store_kwh'] == pytest.approx(solar_useful)
        assert zone['total_service_useful_heat_kwh'] == pytest.approx(plant['useful_heating_kwh'])
    raw = cfg.model_dump(mode='json')
    document = dict(configuration=raw,cases={'actual':result},document_operands=penb_pipeline_document_inputs.build(compiled,cfg))
    table = penb_protocol_acceptance.systems_table(document)
    sections, errors = penb_document_contract.formal_data(document,raw,{'systems':table})
    rows = [row for row in sections['G']['services'] if row['service']=='heating']
    assert [row['id'] for row in rows] == (['solar_thermal']+source_ids if solar_heat else source_ids),errors
    pump_row = next(row for row in rows if row['id']=='pump')
    assert pump_row['generation_factor'] == pytest.approx(3.)
    assert pump_row['useful_need_kwh'] == pytest.approx(useful_pump)
    assert sum(row['coverage_percent'] for row in rows) == pytest.approx(100.)
    if shared_water:
        water_rows = [row for row in sections['G']['services'] if row['service']=='dhw']
        assert [row['id'] for row in water_rows] == (['solar_thermal']+source_ids if solar_water else source_ids),errors
        expected = [useful_water_pump,useful_water_backup]
        if solar_water:
            assert solar_water_useful>0.
            expected.insert(0,solar_water_useful)
            water_zone=plant['residential_dhw_coverage']['by_zone']['Z1']
            assert water_zone['total_service_useful_heat_kwh'] == pytest.approx(sum(expected))
            assert water_zone['useful_heat_from_store_kwh'] == pytest.approx(solar_water_useful)
            assert systems['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh'] == pytest.approx(water_pipe_loss*8760.)
            for row in water_rows[1:]:
                assert row['distribution_storage_efficiency'] == pytest.approx(
                    (sum(expected)-solar_water_useful)/(water_pump+water_backup))
        assert [row['useful_need_kwh'] for row in water_rows] == pytest.approx(expected)
        assert sum(row['coverage_percent'] for row in water_rows) == pytest.approx(100.)
    witness['maximum_annual_fraction'] = 1.
    with pytest.raises(ValueError,match='chybí ověřené roční pokrytí'):
        penb_protocol_acceptance.systems_table(document)


def assert_mixed_cold_storage_year(result, cfg, is_reference, multi_actual, source_data):
    from math import fsum
    from backend import penb_document_contract

    nominal, rated_eer, control_power = source_data
    thermal, systems = result['thermal'], result['systems']
    plant = systems['fitout_shared_ahu_cooling_plants']['ONE-real-plant']
    air = result['current_ahu_result']['zones']
    hours = []
    for t, a, b in zip(thermal['hourly'], air['Z1']['hourly'], air['Z2']['hourly'], strict=True):
        wet = a['coil_cooling_by_service_kwh']['humidity']/.9+b['coil_cooling_by_service_kwh']['humidity']/.8
        coil = a['served_cooling_kwh']/.9+b['served_cooling_kwh']/.8
        rooms = fsum(max(0.,-t['zones'][zid]['power_w'])/1000/(.85*factor)
            for zid, factor in (('Z1',1.),('Z2',.85)))
        hours.append((wet, coil+rooms))
    assert min(wet for wet,_ in hours) == 0.
    wet_header = fsum(wet for wet,_ in hours)
    header = fsum(load for _,load in hours)
    assert wet_header > 0.
    assert plant['generator_extraction_kwh'] == pytest.approx(header)
    if is_reference:
        assert 'storage_dispatch' not in plant
        assert systems['carrier_end_uses_kwh']['electricity']['humidity'] == pytest.approx(wet_header/.65)
        assert systems['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx((header-wet_header)/2.7)
        return

    # The store holds 1 kWh at 5 °C. Ambient heat consumes .025 kWh each
    # hour; the 7 °C header can use at most .175 kWh of the remaining stock.
    wet_stock = useful_stock = 0.
    wet_electricity = total_electricity = wet_generated = 0.
    saw_charging_for_future_humidity = False
    for cycle in range(2):
        for n in range(8759,-1,-1):
            wet, load = hours[n]
            draw = min(.175,load)
            direct = load-draw
            charge = .025+draw
            wet_share = wet/load if load else 0.
            future_wet = wet_stock/useful_stock if useful_stock else wet_header/header
            remaining_direct, remaining_charge = direct, charge
            wet_compressor = compressor = 0.
            for i, (power, eer) in enumerate(zip(nominal, rated_eer, strict=True)):
                capacity = power*32./27. if i>0 or n%2==0 or not multi_actual else 0.
                q_direct = min(remaining_direct,capacity)
                q_charge = min(remaining_charge,capacity-q_direct)
                remaining_direct -= q_direct
                remaining_charge -= q_charge
                compressor += (q_direct+q_charge)/(eer*30./25.)
                wet_compressor += (wet_share*q_direct+future_wet*q_charge)/(eer*30./25.)
            if cycle:
                wet_production = wet_share*direct+future_wet*charge
                controls = fsum(control_power)*.5
                wet_input = wet_compressor+wet_production*.2/50.+wet*.1/50.+controls*wet_header/header
                total_input = compressor+(direct+charge)*.2/50.+load*.1/50.+controls
                wet_electricity += wet_input
                total_electricity += total_input
                wet_generated += wet_production
                saw_charging_for_future_humidity |= not wet and wet_input>controls*wet_header/header
                reheat = fsum(z['hourly'][n]['coil_useful_heat_by_service_kwh']['humidity'] for z in air.values())
                assert systems['hourly'][n]['humidity_kwh'] == pytest.approx(wet_input+reheat/.95,abs=1e-10)
                assert systems['hourly'][n]['cooling_kwh'] == pytest.approx(total_input-wet_input,abs=1e-10)
            keep = .975-draw
            wet_stock, useful_stock = wet_share*draw+keep*wet_stock, draw+keep*useful_stock
    assert saw_charging_for_future_humidity
    audit = plant['storage_dispatch']
    assert audit['cyclic_state_closed']
    assert audit['service_allocation']['humidity_generation_kwh'] == pytest.approx(wet_generated)
    assert audit['service_allocation']['humidity_input_kwh'] == pytest.approx(wet_electricity)
    assert systems['carrier_end_uses_kwh']['electricity']['humidity'] == pytest.approx(wet_electricity)
    assert systems['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx(total_electricity-wet_electricity)
    raw_cfg = cfg.model_dump(mode='json')
    document = dict(configuration=raw_cfg, cases={'actual':result})
    table = penb_protocol_acceptance.systems_table(document)
    assert table['shared_cold_storage_humidity'][0]['humidity_input_kwh'] == pytest.approx(wet_electricity)
    assert table['shared_cold_storage_humidity'][0]['humidity_header_kwh'] == pytest.approx(wet_header)
    sections, _ = penb_document_contract.formal_data(document, raw_cfg, {'systems':table})
    assert sections['G']['shared_cold_storage_humidity'] == table['shared_cold_storage_humidity']
    cooling = next(row for row in table['services'] if row['service']=='cooling')
    rows = cooling['fitout_shared_ahu_cooling_rows']
    assert fsum(row['generator_input_kwh'] for row in rows) == pytest.approx(total_electricity-wet_electricity)


@pytest.mark.parametrize('service,recirculated', [('heating', False), ('cooling', False),
    ('heating', True), ('cooling', True), ('shared_cooling', False), ('shared_cooling_two', False),
    ('shared_cooling_storage', False), ('shared_cooling_storage_two', False),
    ('shared_cooling_storage_mixed', False), ('shared_cooling_storage_mixed_two', False)])
def test_dedicated_future_room_terminal_uses_central_supply_without_repeating_the_coil(service, recirculated):
    from backend import penb_active_ahu_annual, penb_active_coupling, penb_active_systems, penb_reference_hvac
    from backend.penb_active_composition import physical_sha
    from test_penb_active_central_ahu import source as central_source
    from test_penb_active_combinations import source as system_source
    from test_penb_assessment import service_fixture
    from test_penb_active_recirculation_main import source as recirculated_source
    from test_penb_cooling_generation import interval

    multi_cooling = service.endswith('_two')
    stored_cooling = service.startswith('shared_cooling_storage')
    shared_cooling = service.startswith('shared_cooling')
    mixed_cooling = service.startswith('shared_cooling_storage_mixed')
    if shared_cooling:
        service = 'cooling'
    case, profile, services = (recirculated_source if recirculated else central_source)(service)
    if recirculated:
        # Independent room gains/losses leave a genuine terminal load even
        # when the AHU fully attains its own supply temperature.
        if service == 'cooling':
            updates = [{'hours': [h.model_copy(update={'internal_gains_w': 400.}) for h in z.hours]}
                       for z in case.zones]
        else:
            updates = [{'thermal_bridges_w_k': 15.} for z in case.zones]
        case = case.model_copy(update={'zones': [z.model_copy(update=values)
            for z, values in zip(case.zones, updates, strict=True)]})
    cfg, _, _ = service_fixture()
    template = next(iter(cfg.zones.values()))
    cfg.zones = {z.id: template.model_copy(deep=True) for z in case.zones}
    cfg.heating = penb_assessment_models.Generator(kind='boiler', carrier='gas', performance=.95,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    raw = profile.model_dump(mode='json')
    if recirculated:
        raw['physical_input_sha256'] = physical_sha(case)
    owner, branch = raw['zones']
    basis = owner['source_basis']
    owner['auxiliary_electricity_kwh'] = [0.] * 8760
    if service == 'heating':
        owner['heating_coil']['available_useful_capacity_kw'] = [1.] * 8760
        owner['supply_target_temperature_c'] = [24. if recirculated else 18.] * 8760
    elif mixed_cooling:
        raw['outdoor_relative_humidity_percent'] = [60.] * 8760
        for zone in raw['zones']:
            zone['supply_target_temperature_c'] = [18.] * 8760
        owner['maximum_zone_rh_percent'] = [80. if n%4 >= 2 else 100. for n in range(8760)]
        owner.update(sensible_recovery_efficiency=.2, dehumidification_reheat_service='humidity',
            dehumidification_reheat_allocation_basis=basis)
        owner['cooling_coil']['available_useful_capacity_kw'] = [1.] * 8760
        owner['heating_coil']['available_useful_capacity_kw'] = [1.] * 8760
    else:
        owner.update(heating_coil=None, heating_coil_position=None, heating_coil_position_basis=None)
        if recirculated:
            owner['cooling_coil']['available_useful_capacity_kw'] = [1.] * 8760
            owner['supply_target_temperature_c'] = [18.] * 8760
            raw['outdoor_relative_humidity_percent'] = [25.] * 8760
    branch['control_basis'] = dict(branch['control_basis'], locator='Unused follower control')
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    generation = None
    storage = None
    if stored_cooling:
        from backend.penb_fitout_cold_storage import SharedColdWaterStorage
        from test_penb_local_cold_main import cold_design

        original = cold_design(case, services)
        storage = {key: original[key] for key in SharedColdWaterStorage.model_fields if key in original}
        storage.update(method='EN16798-15-shared-external-sensible-water-storage', compressor_id='CH-STORE')
        if mixed_cooling:
            storage['mixed_service_basis'] = basis
        storage['compressor'].update(rated_capacity_kw=11., rated_evaporator_outlet_c=5.)
        storage['product']['heat_loss_w_k'] = 1.
        if multi_cooling:
            storage.pop('compressor')
            storage.pop('compressor_id')
            storage['source_attribution_basis'] = basis
        for hour in storage['hourly']:
            hour.update(required_supply_temperature_c=7., generator_supply_temperature_c=5., charge_target_cooling_kwh=1.)
    if multi_cooling:
        nominal = [0.012, 11.]
        rated_eer = [4., 2.5]
        control_power = [.013, .006]
        source_ids = ['CH-1', 'CH-2']
        generation = dict(method='EN16798-13-method1-sequential-priority-air-compressors', source_basis=basis,
            sources_in_priority_order=[dict(source_id=sid, enabled=enabled, nameplate=dict(nominal_output_kw=power, source_basis=basis),
                product=dict(interval()['compressor'], rated_capacity_kw=power, rated_eer=eer,
                    rated_evaporator_outlet_c=5. if stored_cooling else 7., rated_condenser_inlet_c=35., minimum_condenser_inlet_c=10.,
                    minimum_outlet_c=5., capacity_correction_k=2., maximum_outlet_c=30.),
                external_controls=dict(interval()['auxiliary'], control_powers_kw=[controls], controls_operation_fraction=.5))
                for sid, power, eer, controls, enabled in zip(source_ids, nominal, rated_eer, control_power,
                    [[n % 2 == 0 for n in range(8760)], True], strict=True)])
    for zone_id, use in cfg.zones.items():
        use.infiltration_air_changes = 0.
        use.residential = False
        use.mechanical_ventilation = True
        if service == 'heating':
            future = dict(status='distribution_only',
                heating_design=dict(carrier='pellets', auxiliary=auxiliary,
                    distribution_boundary='inside', indoor_distribution_recovery_fraction=0.))
        else:
            use.cooling_enabled = True
            future = dict(status='unspecified', cooling_distribution_boundary='outside')
        topology = dict(separate_ahu_terminal_basis=basis)
        if shared_cooling:
            boundary = 'constant_water_supply_branch_control_no_storage_or_separate_distribution_auxiliary'
            if mixed_cooling:
                boundary = 'constant_water_supply_shared_storage_cooling_and_dehumidification'
            elif stored_cooling:
                boundary = 'constant_water_supply_shared_sensible_storage_sensible_cooling_only'
            topology = dict(shared_ahu_cooling=dict(source_basis=basis, generator_supply_c=7.,
                network_boundary=boundary,
                nameplate=None if multi_cooling else dict(nominal_output_kw=11., source_basis=basis),
                actual_generation=generation, actual_storage=storage,
                source_ids={role: 'ONE-real-plant' for role in ('actual','classification','requirement')}))
            if zone_id == 'Z2':
                future['cooling_distribution_boundary'] = 'inside'
        use.future_fitout = FutureFitout.model_validate(scope(basis, **{service: dict(future, **topology)}))
        services['zones'][zone_id].update(lighting_kwh=[0.] * 8760, reference_lighting_kwh=[0.] * 8760,
            dhw_l=[0.] * 8760, future_fitout=use.future_fitout.model_dump(mode='json'))
        if recirculated:
            zone_service = services['zones'][zone_id]
            zone_service['reference_outdoor_flow_m3_h'] = [flow / 2 for flow in zone_service['mechanical_flow_m3_h']]
    services.update(other_electricity_kwh=[0.] * 8760, pv_irradiation_w_m2=[0.] * 8760)
    if service == 'heating':
        services['fitout_ahu_heating_source_zones'] = ['Z1', 'Z2']
    raw['services_sha256'] = penb_active_ahu_annual.digest(services)
    _, _, baseline = system_source(dhw=False, infiltration=0.)
    supply = baseline.coil_supplies['actual'][0].model_dump(mode='json')
    coil_supplies = {role: [deepcopy(dict(supply, zone_id=z.id)) for z in case.zones]
        for role in ('actual', 'classification', 'requirement')}
    if service == 'cooling':
        compressor = dict(interval()['compressor'], maximum_outlet_c=30., validity_basis=basis)
        coil_supplies['actual'][0].update(cooling_method='EN16798-13-demand-following-air-compressor',
            cooling_source=compressor)
        for role in ('classification', 'requirement'):
            coil_supplies[role][0].update(cooling_method='CZ-reference-constant-EER', reference_seasonal_eer=2.7)
        if shared_cooling:
            for supplies in coil_supplies.values():
                supplies[0]['cooling_distribution_efficiency'] = .9
                supplies[1]['cooling_distribution_efficiency'] = .8
            coil_supplies['actual'][0]['external_cooling_controls'].update(
                control_powers_kw=[.013], controls_operation_fraction=.5)
            if multi_cooling or stored_cooling:
                coil_supplies['actual'][0].update(cooling_method='shared_hydronic_generation_dispatch', cooling_source=None)
                coil_supplies['actual'][0]['external_cooling_controls']['control_powers_kw'] = []
    reference_profiles = {}
    reference_cases = {}
    for role in ('classification', 'requirement'):
        ref = deepcopy(raw)
        ref['role'] = role
        group = ref['central_groups'][0]
        if recirculated:
            group['recirculation']['nominal_supply_flow_m3_h'] = 200. if role == 'classification' else 160.
            ref['zones'][0]['sensible_recovery_efficiency'] = .30
        else:
            group['reference_fan_design'] = dict(nominal_flow_m3_h=80., fan_count=2, source_basis=basis)
        recovery = {}
        for zone in ref['zones']:
            zone.update(reference_annual_heating_recovery_efficiency=.3,
                reference_annual_moisture_recovery_efficiency=.2,
                reference_recovery_parameter_basis=basis, reference_hourly_recovery_method_basis=basis)
            recovery[zone['zone_id']] = dict(mode='active_hourly_air_treatment', source_basis=basis,
                annual_heating_recovery_efficiency=.3, fan_design=None)
        reference_profiles[role] = ref
        reference_cases[role] = dict(case=case, audit=dict(reference_ventilation_recovery_audit=recovery))
    active = penb_active_systems.ActiveSystems(method=penb_active_systems.METHOD,
        ahu={'actual': raw, **reference_profiles}, coil_supplies=coil_supplies)
    compiled = dict(actual=case, services=services)
    handoff_input = compiled
    if service == 'heating':
        handoff_input = dict(compiled, services=dict(services, fitout_ahu_heating_source_zones=['Z2']))
    handoff = penb_reference_hvac.prepare(handoff_input, reference_cases, active_systems=active)
    if shared_cooling:
        with pytest.raises(ValueError, match='vyžaduje doložený aktivní chladič'):
            penb_reference_hvac.prepare(handoff_input, reference_cases)
        bad = deepcopy(handoff_input)
        bad['services']['zones']['Z2']['future_fitout']['services']['cooling']['shared_ahu_cooling']['source_ids']['actual'] = 'wrong'
        with pytest.raises(ValueError, match='vyžaduje identifikovaný chladič'):
            penb_reference_hvac.prepare(bad, reference_cases, active_systems=active)
        if multi_cooling:
            conflicting = deepcopy(handoff_input)
            conflicting['services']['zones']['Z2']['future_fitout']['services']['cooling']['shared_ahu_cooling'][
                'actual_generation']['sources_in_priority_order'].reverse()
            with pytest.raises(ValueError, match='stejné zapojení'):
                penb_reference_hvac.prepare(conflicting, reference_cases, active_systems=active)
            separate_port = active.model_copy(deep=True)
            separate_port.coil_supplies['actual'][0].cooling_method = 'absent_no_cooling_or_dehumidification'
            with pytest.raises(ValueError, match='předat odběr doložené společné výrobě'):
                penb_reference_hvac.prepare(handoff_input, reference_cases, active_systems=separate_port)
    for role, prepared in handoff.items():
        rule = prepared.zone_rules['Z2']['future_terminals_with_active_ahu'][service]
        assert rule['ahu_scope'] == 'shared_central_supply_air'
        assert rule['equipment_owner_zone_id'] == 'Z1'
        assert rule['physical_device_id'] == 'ONE-real-plant'
        assert rule['ahu_control_basis'] == owner['control_basis']
        assert rule['source_boundary'] == ('shared_hydronic_cooling_plant' if shared_cooling else 'independent_generator')

        is_reference = role != 'actual'
        multi_actual = multi_cooling and not is_reference
        storage_actual = stored_cooling and not is_reference
        if stored_cooling:
            assert rule.get('storage_dispatch', {}).get('compressor_id') == ('CH-STORE' if storage_actual and not multi_actual else None)
        if mixed_cooling:
            assert rule.get('storage_dispatch', {}).get('mixed_service_basis') == (basis if storage_actual else None)
        if multi_cooling:
            assert rule.get('generation_dispatch', {}).get('source_ids') == (source_ids if multi_actual else None)
        if recirculated:
            zone_rule = prepared.zone_rules['Z2']
            recirculation = zone_rule['central_recirculation']
            assert recirculation['physical_device_id'] == 'ONE-real-plant'
            assert recirculation['fan_flow_basis'] == 'total_supply_including_recirculation'
            expected_fresh = 15. if is_reference else 30.
            assert prepared.services['zones']['Z2']['mechanical_flow_m3_h'] == [expected_fresh] * 8760
            assert prepared.active_ahu.central_groups[0].recirculation.actual_supply_flow_by_zone['Z2'] == [120.] * 8760
            rated = 200. if role == 'classification' else 160.
            if is_reference:
                fan = zone_rule['reference_fan_design']
                assert fan['nominal_flow_m3_h'] == rated and fan['fan_count'] == 2
                assert fan['source_basis'] == raw['central_groups'][0]['recirculation']['fan_product_basis']
        result = penb_active_coupling.coupled_systems(prepared.case, services, cfg, active_systems=active, compiled=compiled,
            is_reference=is_reference, reference_purpose=role if is_reference else None)
        thermal, systems = result['thermal'], result['systems']
        assert len(thermal['hourly']) == 8760
        air = result['current_ahu_result']
        assert len(air['central_device_audit']['groups']) == 1
        if recirculated:
            assert air['all_requested_states_met'], air['requirements']
            for hour in air['zones']['Z2']['hourly']:
                assert hour['actual_fresh_flow_m3_h'] == pytest.approx(expected_fresh)
                assert hour['actual_recirculated_flow_m3_h'] == pytest.approx(120. - expected_fresh)
            # The decree's reference fan factor at 80% of rated flow is
            # 0.754924, while rated flow uses the full factor of one.
            sfp = 800.
            if is_reference:
                sfp = 1500. * (.754924 if rated == 200. else 1.)
            fan_energy = 8760 * 2 * 160. * sfp / 3600000
            assert systems['end_uses']['ventilation'] == pytest.approx(fan_energy)
            if is_reference:
                assert systems['reference_ventilation_fan_audit']['Z2']['annual_electricity_kwh'] == pytest.approx(fan_energy * .75)
        if service == 'cooling':
            room_need = thermal['annual_cooling_need_kwh']
            assert room_need > 0
            ports = systems['active_systems_source_ports']
            source = ports['central_cooling_sources']['ONE-real-plant']
            assert source['hours'] == 8760 and source['physical_source_count'] == (2 if multi_actual else 1)
            if mixed_cooling:
                assert_mixed_cold_storage_year(result, cfg, is_reference, multi_actual,
                    (nominal, rated_eer, control_power) if multi_actual else ([11.], [4.], [0.]))
                continue
            if shared_cooling:
                plant = systems['fitout_shared_ahu_cooling_plants']['ONE-real-plant']
                extraction = electricity = terminal_power = coil_power = 0.
                terminal_electricity = {'Z1': 0., 'Z2': 0.}
                source_extraction = [0., 0.]
                source_electricity = [0., 0.]
                source_useful = [0., 0.]
                storage_hours = []
                for n, (row, a, b) in enumerate(zip(thermal['hourly'], air['zones']['Z1']['hourly'],
                                                  air['zones']['Z2']['hourly'], strict=True)):
                    by_room = {zid: max(0., -row['zones'][zid]['power_w'])/1000/(.85 * factor)
                        for zid, factor in (('Z1', 1.), ('Z2', .85))}
                    coil = a['served_cooling_kwh']/.9 + b['served_cooling_kwh']/.8
                    load = coil + sum(by_room.values())
                    # At 30 °C ambient and 7 °C outlet, Eq. 20c reduces to the ratio of lifts.
                    if multi_actual and storage_actual:
                        removed = load+.025
                        lead = min(removed,nominal[0]*32./27.) if n%2==0 else 0.
                        generation_by_unit = (lead,removed-lead)
                        usable_from_stock = min(load,.175)
                        direct = load-usable_from_stock
                        useful = sum(max(0.,-row['zones'][zid]['power_w'])/1000 for zid in by_room)
                        useful += a['served_cooling_kwh']+b['served_cooling_kwh']
                        storage_hours.append((generation_by_unit,usable_from_stock,direct,load,useful))
                        current = sum(q/(eer*30./25.)+controls*.5
                            for q,eer,controls in zip(generation_by_unit,rated_eer,control_power,strict=True))
                        current += removed*.2/50.+load*.1/50.
                    elif multi_actual:
                        lead = min(load, nominal[0] * 30./25.) if n % 2 == 0 else 0.
                        currents = []
                        useful = sum(max(0., -row['zones'][zid]['power_w'])/1000 for zid in by_room)
                        useful += a['served_cooling_kwh'] + b['served_cooling_kwh']
                        for i, amount in enumerate((lead, load-lead)):
                            energy = amount/(rated_eer[i] * 28./23.) + control_power[i]*.5
                            source_extraction[i] += amount
                            source_electricity[i] += energy
                            source_useful[i] += useful * amount/load
                            currents.append(energy)
                        current = sum(currents)
                    elif storage_actual:
                        # The tank returns to 5 °C each hour at 30 °C ambient.
                        # The two circuits each move 50 kWh per pump operating hour.
                        current = (load + .025) * (1./(4.*30./25.) + .2/50.) + load*.1/50.
                    else:
                        current = load/(2.7 if is_reference else 3.*(35.-7.)/(30.-7.))
                        if not is_reference:
                            current += .013*.5
                    extraction += load
                    electricity += current
                    terminal_power += sum(by_room.values())
                    coil_power += current * coil/load
                    for zid, demand in by_room.items():
                        terminal_electricity[zid] += current * demand/load
                if multi_actual and storage_actual:
                    origin = [0.,1.]
                    source_compressor = [0.,0.]
                    for year in range(2):
                        for (lead,lag),draw,direct,load,useful in storage_hours:
                            direct_by_unit = [min(direct,lead),max(0.,direct-lead)]
                            for i, q in enumerate((lead,lag)):
                                contribution = origin[i]*draw+direct_by_unit[i]
                                origin[i] = origin[i]*(.975-draw)+q-direct_by_unit[i]
                                if year==1:
                                    source_extraction[i] += q
                                    compressor = q/(rated_eer[i]*30./25.)
                                    source_compressor[i] += compressor
                                    source_electricity[i] += compressor+control_power[i]*.5+q*.2/50.+contribution*.1/50.
                                    source_useful[i] += useful*contribution/load
                assert rule['generator_supply_c'] == 7.
                assert extraction > terminal_power > 0.
                assert plant['source_count'] == (2 if multi_actual else 1) and plant['hours'] == 8760
                assert plant['generator_extraction_kwh'] == pytest.approx(extraction)
                assert source['annual_source_extraction_kwh'] == pytest.approx(extraction)
                assert plant['electricity_kwh'] == pytest.approx(electricity)
                assert source['annual_electricity_kwh'] == pytest.approx(electricity)
                assert plant['ahu_cooling_input_kwh'] == pytest.approx(coil_power)
                assert ports['coil_cooling_electricity_kwh'] == pytest.approx(coil_power)
                assert systems['carrier_end_uses_kwh']['electricity']['cooling'] == pytest.approx(electricity)
                for zid, demand in terminal_electricity.items():
                    assert plant['terminals_by_zone'][zid]['electricity_kwh'] == pytest.approx(demand)
                if is_reference:
                    assert 'nameplate' not in plant and 'generation_sources' not in plant and 'storage_dispatch' not in plant
                else:
                    from backend import penb_document_contract
                    raw_cfg = cfg.model_dump(mode='json')
                    document_result = dict(configuration=raw_cfg, cases={'actual': result})
                    table = penb_protocol_acceptance.systems_table(document_result)
                    cooling = next(row for row in table['services'] if row['service'] == 'cooling')
                    equipment = [row for row in table['equipment_sources'] if 'cooling' in row['services']]
                    expected_ids = source_ids if multi_actual else ['CH-STORE' if storage_actual else 'ONE-real-plant']
                    assert [row['source_id'] for row in equipment] == expected_ids
                    assert [row['nominal_output_kw'] for row in equipment] == (nominal if multi_actual else [11.])
                    rows = cooling['fitout_shared_ahu_cooling_rows']
                    assert sum(g['coverage_percent'] for g in rows) == pytest.approx(100.)
                    generated = extraction + (.025*8760 if storage_actual else 0.)
                    expected_extraction = source_extraction if multi_actual else [generated]
                    expected_electricity = source_electricity if multi_actual else [electricity]
                    assert [g['generator_input_kwh'] for g in rows] == pytest.approx(expected_electricity)
                    if multi_actual:
                        assert min(source_extraction) > 0.
                        assert [g['useful_need_kwh'] for g in rows] == pytest.approx(source_useful)
                    if storage_actual:
                        audit = plant['storage_dispatch']
                        assert audit['cyclic_state_closed']
                        assert audit['initial_cooling_stock_kwh'] == pytest.approx(audit['terminal_cooling_stock_kwh'])
                        assert audit['extra_charging_kwh'] == pytest.approx(audit['storage_delivery_kwh'] + .025*8760)
                        assert 0 < audit['storage_delivery_kwh'] <= extraction + 1e-8
                        assert plant['header_delivered_cooling_kwh'] == pytest.approx(extraction)
                        assert plant['compressor_extraction_kwh'] == pytest.approx(generated)
                        compressor_input = sum(source_compressor) if multi_actual else generated/4.8
                        controls_input = sum(control_power)*.5*8760 if multi_actual else 0.
                        assert audit['annual_electricity_by_port_kwh'] == pytest.approx(dict(
                            compressor=compressor_input, generation_pump=generated*.2/50.,
                            distribution_pump=extraction*.1/50., external_controls=controls_input))
                        if multi_actual:
                            assert list(plant['generation_sources']) == source_ids
                            assert [plant['generation_sources'][sid]['compressor_electricity_kwh'] for sid in source_ids] == pytest.approx(source_compressor)
                    for g, q, e in zip(rows, expected_extraction, expected_electricity, strict=True):
                        assert g['generation_factor'] == pytest.approx(q/e)
                        assert g['generation_factor'] * g['distribution_storage_efficiency'] * g['emission_efficiency'] == pytest.approx(
                            g['useful_need_kwh'] / e)
                    sections, _ = penb_document_contract.formal_data(document_result, raw_cfg, {'systems': table})
                    assert [row for row in sections['G']['services'] if row['service'] == 'cooling'] == rows
                continue
            if recirculated:
                expected_coil_heat = 0.
                for hour in air['zones']['Z2']['hourly']:
                    assert hour['supply_temperature_c'] == pytest.approx(18.)
                    assert hour['before_coils_humidity_ratio_kg_kg'] == pytest.approx(hour['supply_humidity_ratio_kg_kg'])
                    expected_branch_heat = 120. * 1.204 * .000279 * (hour['before_coils_temperature_c'] - 18.)
                    assert hour['served_cooling_kwh'] == pytest.approx(expected_branch_heat)
                    expected_coil_heat += expected_branch_heat / .75
                assert source['annual_source_extraction_kwh'] == pytest.approx(expected_coil_heat)
            else:
                assert source['annual_source_extraction_kwh'] == pytest.approx(.03 * 8760)
                for hour in air['zones']['Z2']['hourly']:
                    assert hour['served_cooling_kwh'] == pytest.approx(.03 * .75)
            assert source['annual_electricity_kwh'] == pytest.approx(ports['coil_cooling_electricity_kwh'])
            if is_reference:
                assert source['annual_electricity_kwh'] == pytest.approx(source['annual_source_extraction_kwh'] / 2.7)
            assert systems['end_uses']['cooling'] == pytest.approx(
                room_need / (2.7 * .85) + source['annual_electricity_kwh'])
            continue
        room_need = thermal['annual_heating_need_kwh']
        assert room_need > 0
        assert sum(r['heating']['useful_need_kwh'] for r in systems['fitout_heat_water_by_zone'].values()) == pytest.approx(room_need)
        coil_heat = sum(z['annual']['served_heating_kwh'] for z in air['zones'].values())
        assert coil_heat > 0
        if recirculated:
            expected_coil_heat = 0.
            for hour in air['zones']['Z2']['hourly']:
                assert hour['supply_temperature_c'] == pytest.approx(24.)
                expected_branch_heat = 120. * 1.204 * .000279 * (24. - hour['before_coils_temperature_c'])
                assert hour['served_heating_kwh'] == pytest.approx(expected_branch_heat)
                expected_coil_heat += expected_branch_heat / .75
            assert coil_heat == pytest.approx(expected_coil_heat)
        book = systems['carrier_end_uses_kwh']
        terminal = room_need / (.88 * .90 * .92)
        if is_reference:
            assert book['gas']['heating'] == pytest.approx(terminal + coil_heat / .92)
        else:
            assert book['gas']['heating'] == pytest.approx(coil_heat / .95)
            assert book['pellets']['heating'] == pytest.approx(terminal)


@pytest.mark.parametrize(('service','error'),[
    ('lighting','Samotné rozvody'),('ventilation','návrhový průtok'),
])
def test_fitout_requires_service_specific_data(service,error):
    basis=dict(title='Synthetic design',edition='2026-11-04',sha256='b'*64,locator='Design and later selection')
    status='distribution_only' if service=='lighting' else 'unspecified'
    with pytest.raises(ValueError,match=error):
        FutureFitout.model_validate(scope(basis,**{service:dict(status=status)}))


@pytest.mark.parametrize(('volume', 'rate'), [(400., 7.), (450., 5.)])
def test_future_shared_water_storage_counts_one_tank_and_recovers_heat_in_its_location(tmp_path, monkeypatch, volume, rate):
    from backend import penb_fitout_heat_water
    from penb_examples import candidate

    doc = demo_document('future-shared-hot-water')
    doc.rooms = doc.rooms[:2]
    basis, _ = register_profile_source(doc, tmp_path, monkeypatch)
    cfg = candidate(doc)
    cfg.hot_water.enabled = False
    zone_ids = list(cfg.zones)
    location = zone_ids[1]
    auxiliary = dict(source_basis=basis, pump_rated_power_w=0., pump_control_factor=1.,
        regulation_power_w=0., other_power_w=0., operating_fraction=1., operation='when_service_demand')
    for zid, share in zip(zone_ids, (.25, .75), strict=True):
        cfg.zones[zid] = cfg.zones[zid].model_copy(update=dict(profile_id='Adm1', residential=False,
            future_fitout=FutureFitout.model_validate(scope(basis, dhw=dict(status='unspecified',
                dhw_design=dict(carrier='electricity', auxiliary=auxiliary, hot_c=55., cold_c=10.,
                    storage_l=volume, pipe_inside_m=0., pipe_outside_m=0., pipe_operation='draw_hours',
                    storage_recovery_fraction=.4, indoor_pipe_recovery_fraction=0.,
                    shared_storage=dict(id='one-common-tank', ambient_zone_id=location,
                        standing_loss_share=share, source_basis=basis)))))))
    compiled = compile_project(doc, cfg)
    services = compiled['services']
    thermal = dict(hourly=[dict(zones={zid: dict(power_w=0.) for zid in zone_ids})]*8760)
    standing = volume*rate*365/1000
    for role in (None, 'classification', 'requirement'):
        result = penb_systems.calculate(thermal, services, cfg, reference=role is not None, reference_purpose=role)
        audits = result['fitout_heat_water_by_zone']
        carrier = 'gas' if role else 'electricity'
        useful = sum(sum(services['zones'][zid]['dhw_l'])*4.18*45/3600 for zid in zone_ids)
        assert [audits[zid]['dhw']['tank_loss_kwh'] for zid in zone_ids] == pytest.approx([.25*standing, .75*standing])
        assert result['carrier_end_uses_kwh'][carrier]['dhw'] == pytest.approx((useful+standing)/.88)
        assert sum(result['recoverable_zone_kwh'][location]) == pytest.approx(.4*standing)
        assert not any(result['recoverable_zone_kwh'][zone_ids[0]])

    cfg.zones[location].future_fitout.services['dhw'].dhw_design.shared_storage.standing_loss_share = .70
    with pytest.raises(ValueError, match='součet podílů ztrát 1'):
        penb_fitout_heat_water.bind(cfg)


@pytest.mark.parametrize('mixed',[False,True])
def test_future_heating_and_water_replace_only_the_declared_zones(tmp_path,monkeypatch,mixed):
    from backend import penb_document_contract, penb_pipeline_document_inputs

    original=demo_document('future-heat-and-water')
    original.rooms=original.rooms[:2 if mixed else 1]
    doc=supplied(original)
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    records=penb.input_map(doc)
    zones=records['zones']['value']['calculation']['zones']
    zid=next(iter(zones))
    auxiliary=dict(source_basis=basis,pump_rated_power_w=100.,pump_control_factor=.8,
        regulation_power_w=10.,other_power_w=0.,operating_fraction=.5,operation='when_service_demand')
    heating=dict(carrier='pellets',auxiliary=auxiliary,distribution_boundary='inside_and_outside',
        indoor_distribution_recovery_fraction=.5)
    tank_l=450. if mixed else 400.
    water=dict(carrier='electricity',auxiliary=auxiliary,hot_c=55.,cold_c=10.,storage_l=tank_l,
        pipe_inside_m=9.,pipe_outside_m=30.,pipe_operation='draw_hours',storage_recovery_fraction=.2,
        indoor_pipe_recovery_fraction=.6)
    zones[zid]['future_fitout']=scope(basis,heating=dict(status='distribution_only',heating_design=heating),
        dhw=dict(status='unspecified',dhw_design=water))
    if mixed:
        ordinary=penb_assessment_models.HotWater(enabled=True,storage_l=100.,storage_loss_wh_l_day=7.,
            pipe_length_m=10.,pipe_loss_wh_m_day=100.,pipe_loss_operation='continuous')
        records['dhw']['value'].update(installed=True,source='Test: separate actual hot water source',
            calculation={'hot_water':ordinary.model_dump(mode='json')})
    else:
        records['heating']['value'].update(installed=False,calculation={})
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    reviewed=penb_workflow.report(doc)
    assert reviewed['calculation']['ready_for_working_preview'],reviewed['building_inputs']
    cfg=penb_assessment_models.Assessment.model_validate(reviewed['calculation']['configuration'])
    compiled=compile_project(doc,cfg)
    assert next(z for z in compiled['actual'].zones if z.id==zid).heating_capacity_w>0

    services=compiled['services']
    thermal=dict(annual_heating_need_kwh=150. if mixed else 100.,annual_cooling_need_kwh=0.,
        hourly=[dict(zones={zone:dict(power_w=(1000. if zone==zid else 500.) if hour<100 else 0.)
                            for zone in zones}) for hour in range(8760)])
    result=penb_systems.calculate(thermal,services,cfg)
    draws=services['zones'][zid]['dhw_l']
    assert math.fsum(draws)>0.
    water_need=math.fsum(draws)*4.18*45/3600
    storage=tank_l*(5. if mixed else 7.)*365/1000
    pipe=sum(v>0 for v in draws)*9*150/24000
    water_delivery=(water_need+storage+pipe)/.88
    heat_delivery=100/(.92*.90*.88)
    aux_hour=(100*.54+10)*.5/1000
    audit=result['fitout_heat_water_by_zone'][zid]
    assert audit['heating']['generator_input_kwh']==pytest.approx(heat_delivery)
    assert audit['dhw']['generator_input_kwh']==pytest.approx(water_delivery)
    assert audit['dhw']['outdoor_pipe_loss_kwh']==0.
    assert audit['dhw']['tank_loss_kwh']==pytest.approx(storage)
    assert result['carrier_end_uses_kwh']['pellets']['heating']==pytest.approx(heat_delivery)
    ordinary_dhw_aux=8760*cfg.hot_water.generator.auxiliary_active_w/1000 if mixed else 0.
    assert result['carrier_end_uses_kwh']['electricity']['dhw']==pytest.approx(water_delivery+8760*aux_hour+ordinary_dhw_aux)
    assert audit['heating']['auxiliary_electricity_kwh']==pytest.approx(100*aux_hour)
    assert audit['dhw']['auxiliary_electricity_kwh']==pytest.approx(8760*aux_hour)
    assert math.fsum(result['recoverable_zone_kwh'][zid])==pytest.approx(
        (100/.88/.9-100/.88)*.5+storage*.2+pipe*.6)
    if mixed:
        ordinary_need=50/(cfg.heating.performance*cfg.heating.distribution_efficiency*cfg.heating.emission_efficiency)
        assert result['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(ordinary_need)
        ordinary_id=next(zone for zone in zones if zone!=zid)
        ordinary_draw=math.fsum(services['zones'][ordinary_id]['dhw_l'])
        ordinary_water=(ordinary_draw*4.18*(cfg.hot_water.hot_c-cfg.hot_water.cold_c)/3600
            +(100*7+10*100)*365/1000)
        assert result['carrier_end_uses_kwh']['gas']['dhw']==pytest.approx(ordinary_water/cfg.hot_water.generator.performance)
    else:
        assert result['end_uses']['heating']==pytest.approx(heat_delivery+100*aux_hour)
        assert result['end_uses']['dhw']==pytest.approx(water_delivery+8760*aux_hour)
    for purpose in ('classification','requirement'):
        ref=penb_systems.calculate(thermal,services,cfg,reference=True,reference_purpose=purpose)
        assert ref['fitout_heat_water_by_zone'][zid]['dhw']['carrier']=='gas'
        assert ref['fitout_heat_water_by_zone'][zid]['heating']['generator_input_kwh']==pytest.approx(heat_delivery)
        assert ref['carrier_end_uses_kwh']['gas']['dhw']>=water_delivery-1e-8

    raw=cfg.model_dump(mode='json')
    outcome=dict(configuration=raw,cases=dict(actual=dict(systems=result,thermal=thermal)),
        document_operands=penb_pipeline_document_inputs.build(compiled,cfg))
    table=penb_protocol_acceptance.systems_table(outcome)
    formal,missing=penb_document_contract.formal_data(outcome,raw,dict(systems=table))
    g=formal['G']
    for service,carrier,expected in [('heating','pellets',heat_delivery),('dhw','electricity',water_delivery)]:
        rows=[row for row in g['services'] if row['service']==service]
        assert len(rows)==(2 if mixed else 1),missing
        virtual=next(row for row in rows if row['id']=='fitout:'+zid)
        assert virtual['nominal_output_kw'] is None and virtual['carrier']==carrier
        assert virtual['generator_input_kwh']==pytest.approx(expected)
        assert sum(row['coverage_percent'] for row in rows)==pytest.approx(100.)
    assert g['dhw_volume_m3']==pytest.approx(
        math.fsum(math.fsum(row['dhw_l']) for row in services['zones'].values())/1000)

    if not mixed:
        cfg.hot_water.enabled=True
        with pytest.raises(ValueError,match='společný zásobník'):
            compile_project(doc,cfg)


@pytest.mark.parametrize('altitude',[None,550.])
def test_local_future_humidity_uses_normative_hourly_bounds_and_books_delivery(tmp_path,monkeypatch,altitude):
    from backend import penb_climate, penb_document_contract, penb_pipeline_document_inputs, penb_profiles
    from backend.penb_assessment_pdf import _fitout_humidity_cells

    original=demo_document('future-local-humidity')
    original.rooms=original.rooms[:1]
    doc=supplied(original,profile='Obyt1',residential=True)
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    records=penb.input_map(doc)
    zid=doc.rooms[0].id
    design=dict(method='independent_room_moisture_no_sensible_exchange',source_basis=basis,
        humidification_carrier='gas',dehumidification_carrier='electricity',
        initial_humidity_ratio_kg_kg=.008,material_exchange='ISO52016-B20-default-zero')
    material=[0.]*8760
    density=1.204
    if altitude is not None:
        records['geometry']['value']['calculation']['air_properties']=dict(
            method='ISO52016-1:2017-table20-altitude',altitude_m=altitude,source_basis=basis)
        material=[.0001 if n%2==0 else -.0001 for n in range(8760)]
        design.update(material_exchange='externally_calculated_material_exchange',material_absorption_kg_h=material)
        density=1.204*(1-.00651*altitude/288)**4.255
    fitout=scope(basis,humidity=dict(status='unspecified',humidity_design=design))
    fitout['intended_profile_id']='Obyt1'
    records['zones']['value']['calculation']['zones'][zid].update(future_fitout=fitout,mechanical_ventilation=False)
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    review=penb_workflow.report(doc)
    assert review['calculation']['ready_for_working_preview'],review['building_inputs']
    assert review['features']['humidity']
    assert penb.hourly_timestep_reasons(doc)['humidity']=='assessed_future_fitout_service'
    cfg=penb_assessment_models.Assessment.model_validate(review['calculation']['configuration'])
    compiled=compile_project(doc,cfg)
    services=compiled['services']
    zone=services['zones'][zid]
    temperature=21.
    thermal=dict(annual_heating_need_kwh=0.,annual_cooling_need_kwh=0.,
        hourly=[dict(zones={zid:dict(power_w=0.,air_temperature_c=temperature)})]*8760)
    actual=penb_systems.calculate(thermal,services,cfg)

    def ratio(t,rh):
        vapour=611.2*math.exp(17.62*t/(243.12+t))*rh/100
        return .622*vapour/(101325-vapour)

    climate=penb_climate.hourly()
    profile=penb_profiles.expand('Obyt1')['hours']
    previous=.008
    expected_water=dict(humidification=0.,dehumidification=0.)
    room_mass=zone['volume_m3']*density
    for n in range(-744,8760):
        hour=profile[n]
        exchange=(zone['outdoor_flow_m3_h'][n]+zone['infiltration_flow_m3_h'])*density
        outside=climate[n]
        rhs=previous*room_mass+exchange*ratio(outside['temperature_c'],outside['relative_humidity_percent'])
        rhs+=hour['moisture_g_h_m2']*zone['area_m2']/1000-material[n]
        dry_mass=room_mass+exchange
        free=rhs/dry_mass
        selected=min(ratio(temperature,70.),max(ratio(temperature,30.),free))
        if n>=0:
            expected_water['humidification']+=max(selected-free,0.)*dry_mass
            expected_water['dehumidification']+=max(free-selected,0.)*dry_mass
        previous=selected
    audit=actual['fitout_humidity_by_zone'][zid]
    assert audit['maximum_moisture_balance_error_kg']<1e-10
    for mode,efficiency in [('humidification',.70),('dehumidification',.65)]:
        entry=audit['directions'][mode]
        assert expected_water[mode]>0.
        assert entry['useful_need_kwh']==pytest.approx(expected_water[mode]*2466000/3600000)
        assert entry['delivered_kwh']==pytest.approx(entry['useful_need_kwh']/efficiency)
        assert actual['carrier_end_uses_kwh'][entry['carrier']]['humidity']==pytest.approx(entry['delivered_kwh'])
    for purpose in ('classification','requirement'):
        reference=penb_systems.calculate(thermal,services,cfg,reference=True,reference_purpose=purpose)
        assert reference['carrier_end_uses_kwh']['electricity']['humidity']==pytest.approx(actual['end_uses']['humidity'])
        assert reference['reference_primary_accounting_kwh']['humidity']==pytest.approx(actual['end_uses']['humidity'])

    raw=cfg.model_dump(mode='json')
    outcome=dict(configuration=raw,cases=dict(actual=dict(systems=actual,thermal=thermal)),
        document_operands=penb_pipeline_document_inputs.build(compiled,cfg))
    table=penb_protocol_acceptance.systems_table(outcome)
    formal,_=penb_document_contract.formal_data(outcome,raw,dict(systems=table))
    row,=formal['G']['humidity']
    assert row['future_fitout'] and row['nominal_input_kw'] is None
    assert [cells[1] for cells in _fitout_humidity_cells(row)]==['Vlhčení','Odvlhčení']
    assert [cells[3] for cells in _fitout_humidity_cells(row)]==['70','65']
    cfg.zones[zid].mechanical_ventilation=True
    with pytest.raises(ValueError,match='přirozeným větráním'):
        compile_project(doc,cfg)


@pytest.mark.parametrize('selected_role, priority', [
    *((role, priority) for role in ('actual', 'classification', 'requirement') for priority in ('ahu', 'room')),
    ('actual', 'schedule'),
])
def test_active_ahu_and_future_local_humidity_close_one_annual_water_balance(selected_role, priority):
    from backend import (penb_active_acceptance, penb_active_coupling, penb_active_systems, penb_document_contract,
        penb_profiles, penb_recovery_binding, penb_reference_hvac, penb_section_e_humidity)
    from backend.penb_active_composition import physical_sha
    from test_penb_active_ahu_annual import native, profile
    from test_penb_active_combinations import source
    from test_penb_assessment import service_fixture
    from test_penb_reference_hvac import attach_hourly_reference

    case, services = native()
    cfg, _, _ = service_fixture()
    cfg.zones = {'Z1': next(iter(cfg.zones.values()))}
    use = cfg.zones['Z1']
    use.profile_id = 'Adm1'
    use.residential = False
    use.mechanical_ventilation = True
    use.infiltration_air_changes = .1
    basis = case.source_basis.model_dump(mode='json')
    material = [.0002 if k%2 else -.0001 for k in range(8760)]
    design = dict(method='independent_room_moisture_with_sensible_exchange', source_basis=basis,
        humidification_carrier='gas', dehumidification_carrier='electricity',
        initial_humidity_ratio_kg_kg=.004, material_exchange='externally_calculated_material_exchange',
        material_absorption_kg_h=material, active_ahu_priority_basis=basis, room_effects_basis=basis,
        room_effects=dict(humidification=dict(convective_kwh_per_kg=-.04,radiant_kwh_per_kg=-.02),
            dehumidification=dict(convective_kwh_per_kg=.05,radiant_kwh_per_kg=.01)))
    limited_local = priority != 'ahu'
    schedule = [k % 2 == 0 for k in range(8760)] if priority == 'schedule' else None
    if limited_local:
        design.pop('active_ahu_priority_basis')
        design['room_first_priority'] = dict(source_basis=basis, baseline='attained_supply_with_sensible_control_only',
            available_water_kg_h=dict(humidification=.04, dehumidification=.4))
        if schedule is not None:
            design['room_first_priority']['local_priority_schedule'] = schedule
    use.future_fitout = FutureFitout.model_validate(scope(basis,humidity=dict(status='unspecified',humidity_design=design)))
    zone = services['zones']['Z1']
    zone.update(area_m2=40., infiltration_flow_m3_h=10., future_fitout=use.future_fitout.model_dump(mode='json'), dhw_l=[0.]*8760,
        lighting_kwh=[0.]*8760,reference_lighting_kwh=[0.]*8760)
    services.update(pv_irradiation_w_m2=[0.]*8760,other_electricity_kwh=[0.]*8760)
    hours = penb_profiles.expand('Adm1')['hours']
    raw_case = case.model_dump(mode='json')
    for n, hour in enumerate(raw_case['zones'][0]['hours']):
        if (n-744)%8760 >= 4000:
            hour['temperature_c'] = 22.
    case = type(case).model_validate(raw_case)
    attach_hourly_reference(cfg, ['classification','requirement'])
    raw = profile(case,services,internal_water_kg_h=[h['moisture_g_h_m2']*.04 for h in hours],
        supply_target_temperature_c=[20.]*4000+[24.]*4760,
        minimum_zone_rh_percent=[(30. if limited_local else 20.) if h['rh_min_percent'] is not None else 0.
            for h in hours]).model_dump(mode='json')
    raw.update(physical_input_sha256=physical_sha(case),outdoor_relative_humidity_percent=[15.]*4000+[88.]*4760)
    raw['zones'][0].update(humidifier=dict(kind='steam',source_basis=basis,maximum_water_kg_h=1.,energy_carrier='electricity'),
        steam_generation=dict(source_basis=basis,performance=dict(method='CSN730331-A82-electric-electrode-resistance',
            role='actual',technology='electric_electrode_or_resistance_steam',applicability_basis=basis),
            energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input')))
    _, _, baseline = source(dhw=False, infiltration=0.)
    supply = baseline.coil_supplies['actual'][0].model_dump(mode='json')
    refs, profiles = {}, {'actual':raw}
    for role in ('classification','requirement'):
        template = deepcopy(raw);template['role'] = role
        convention = cfg.reference_ventilation_convention.references[role]['Z1']
        basis_ref = convention.combined_hourly_air_treatment_basis.model_dump(mode='json')
        z = template['zones'][0]
        z.update(reference_annual_heating_recovery_efficiency=.3,reference_annual_moisture_recovery_efficiency=.2,
            reference_recovery_parameter_basis=basis_ref,reference_hourly_recovery_method_basis=basis_ref)
        # Reuse the independently declared Annex 1 steam performance record.
        _, _, steam_example = source(steam=True,role=role)
        z['steam_generation'] = steam_example.ahu[role].zones[0].steam_generation.model_dump(mode='json')
        profiles[role]=template
        refs[role]=dict(case=case,audit=dict(reference_ventilation_recovery_audit={'Z1':dict(
            mode='active_hourly_air_treatment',source_basis=basis_ref,annual_heating_recovery_efficiency=.3,
            fan_design=convention.fan_design.model_dump(mode='json'))}))
    active = penb_active_systems.ActiveSystems(method=penb_active_systems.METHOD,ahu=profiles,
        coil_supplies={role:[supply] for role in profiles})
    compiled = dict(actual=case,services=services, configuration_sha256=penb_active_acceptance.digest(cfg.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),pipeline_active_original_services=services)
    with pytest.raises(ValueError,match='vyžaduje vlastní návrh aktivní VZT'):
        penb_reference_hvac.prepare(compiled,refs)

    def ratio(t,rh):
        pv=611.2*math.exp(17.62*t/(243.12+t))*rh/100.
        return .622*pv/(101325.-pv)

    for role, inputs in penb_reference_hvac.prepare(compiled,refs,active_systems=active).items():
        if role!=selected_role:
            continue
        handoff = inputs.zone_rules['Z1']['future_terminals_with_active_ahu']['humidity']
        assert handoff['control_priority'] == {'room': 'room_then_active_ahu', 'ahu': 'active_ahu_then_room',
            'schedule': 'hourly_source_declared_order'}[priority]
        if schedule is not None:
            assert handoff['local_capacity']['local_priority_schedule'] == schedule
        assert handoff['source_basis']==basis
        ref=role!='actual'
        result=penb_active_coupling.coupled_systems(inputs.case,services,cfg,active_systems=active,compiled=compiled,
            is_reference=ref,reference_purpose=role if ref else None)
        systems = result['systems'];thermal = result['thermal']
        zone_ahu = result['current_ahu_result']['zones']['Z1']
        previous = zone_ahu['post_warmup_humidity_ratio']; added=removed=0.
        both_humidifying = 0
        for k,(h, row) in enumerate(zip(zone_ahu['hourly'],thermal['hourly'],strict=True)):
            room_first = schedule[k] if schedule is not None else priority == 'room'
            t = row['zones']['Z1']['air_temperature_c']
            weather, rh = (10.,15.) if k<4000 else (22.,88.)
            outside = ratio(weather, rh)
            background = 1.204 * (100 * previous + 10 * outside) + hours[k]['moisture_g_h_m2']*.04 - material[k]
            water = background + 1.204 * 100 * h['supply_humidity_ratio_kg_kg']
            cap = 1.204*210
            free = (background + 1.204 * 100 * outside) / cap if room_first else water / cap
            delta = 0.
            if hours[k]['rh_min_percent'] is not None:
                delta = cap * (min(ratio(t,70.), max(ratio(t,30.), free)) - free)
                if limited_local:
                    delta = min(.04, max(-.4, delta))
            previous = (water + delta) / cap
            added += max(delta, 0.)
            removed += max(-delta, 0.)
            if limited_local:
                local = h['actual_zone']['local_residual_humidity']
                assert local['control_priority'] == ('room_then_active_ahu' if room_first else 'active_ahu_then_room')
                assert local['before_local_humidity_ratio_kg_kg'] == pytest.approx(free)
                assert local['added_water_kg'] - local['removed_water_kg'] == pytest.approx(delta)
                both_humidifying += room_first and delta > 0. and h['steam_electricity_kwh'] > 0.
            assert h['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(previous,abs=1e-11)
            assert abs(h['actual_zone']['water_balance_residual_kg']) < 1e-10
        entry=systems['fitout_humidity_by_zone']['Z1']
        assert added>0. and removed>0. and zone_ahu['annual']['steam_electricity_kwh']>0.
        if limited_local:
            assert both_humidifying > 0
        assert entry['directions']['humidification']['local_water_kg']==pytest.approx(added)
        assert entry['directions']['dehumidification']['local_water_kg']==pytest.approx(removed)
        e_add=added*2466000/3600000/.70;e_rem=removed*2466000/3600000/.65
        assert systems['carrier_end_uses_kwh']['electricity']['humidity']==pytest.approx(zone_ahu['annual']['steam_electricity_kwh']+e_rem+(e_add if ref else 0.))
        if not ref:
            assert systems['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(e_add)
            cfg_raw=cfg.model_dump(mode='json');document=dict(configuration=cfg_raw,cases={'actual':result})
            table=penb_protocol_acceptance.systems_table(document)
            g,_=penb_document_contract.formal_data(document,cfg_raw,{'systems':table})
            assert len(g['G']['humidity'])==2
            local_row = next(r for r in g['G']['humidity'] if r.get('future_fitout'))
            assert local_row['room_first_priority_basis' if limited_local else 'active_ahu_priority_basis'] == basis
            if limited_local:
                assert local_row['control_priority'] == handoff['control_priority']
            proof=penb_recovery_binding.evaluate(cfg,compiled,result)
            assert proof['verified'],proof
            mode_balance=penb_section_e_humidity.calculate(result)
            assert set(mode_balance['zones'])=={'Z1'}
        assert entry['room_effects']['convective_kwh']==pytest.approx(-.04*added+.05*removed)
        assert result['active_supply_iteration_difference']['direct_gain_w']<1e-6


def test_mixed_humidity_project_handoff_is_bound_separately_for_all_roles(tmp_path, monkeypatch):
    from backend import (penb_active_moisture_network, penb_active_systems, penb_pipeline_calculation,
        penb_profiles, penb_reference_hvac)
    from backend.models import Document, Room
    from backend.penb_airflow import DirectedNetwork
    from backend.penb_document import DocumentData
    from backend.penb_reference_ventilation import CurrentHeatingReferenceConvention
    from penb_examples import candidate
    from test_penb_reference_hvac import active_profiles, attach_hourly_reference

    doc = Document(id='mixed-humidity-handoff',name='Two separate humidity devices',rooms=[
        Room(id=f'Z{i}',name=f'Room {i}',height=2.5,floor_boundary='outdoors',
             polygon=[(10*i,0),(10*i+10,0),(10*i+10,4),(10*i,4)]) for i in (1,2)])
    cfg = candidate(doc)
    basis,_ = register_profile_source(doc,tmp_path,monkeypatch)
    cfg.requirement_reference_regime='nzeb_2022'
    cfg.energy_reference_area_m2=80.
    cfg.document_data=DocumentData(source_basis=basis,municipality='Test',municipality_part='',street='',house_number='1',
        cadastral_territory='Test',parcel_numbers=['1'],predominant_use='Office',construction_period='Test',
        building_heritage_protected=False,territory_heritage_protected=False,building_description='Two office zones',
        external_conditioned_volume_m3=200.,zone_reference_areas_m2={'Z1':40.,'Z2':40.},part_of_project_documentation=False)
    for zid,use in cfg.zones.items():
        use.profile_id='Adm1';use.residential=False;use.mechanical_ventilation=zid=='Z1'
    cfg.zones['Z2'].future_fitout=FutureFitout.model_validate(scope(basis,humidity=dict(status='unspecified',
        humidity_design=dict(method='independent_room_moisture_with_sensible_exchange',source_basis=basis,
            humidification_carrier='gas',initial_humidity_ratio_kg_kg=.004,material_exchange='ISO52016-B20-default-zero',
            room_effects_basis=basis,room_effects=dict(humidification=dict(convective_kwh_per_kg=.01,radiant_kwh_per_kg=.01))))))
    cfg.directed_airflow=DirectedNetwork.model_validate(dict(method='iso52016_one_way_airflow',source_basis=basis,
        air_capacity_wh_m3k=.34,transfers=[dict(id='A-B',source_zone='Z1',target_zone='Z2',flow_m3_h=10.)],
        outdoor_supply_m3_h={'Z1':10.,'Z2':0.},outdoor_exhaust_m3_h={'Z1':0.,'Z2':10.}))
    attach_hourly_reference(cfg,['classification','requirement'])
    convention=cfg.reference_ventilation_convention.model_dump(mode='json')
    for role, zones in convention['references'].items():
        zones['Z2']=dict(purpose=role,zone_id='Z2',residential=False,source_basis=basis)
    cfg.reference_ventilation_convention=CurrentHeatingReferenceConvention.model_validate(convention)
    compiled=compile_project(doc,cfg)
    assert compiled['services']['fitout_humidity_active_graph_required_zone_ids'] == ['Z2']
    refs=build_references(compiled,cfg,requirement_regime='nzeb_2022')
    raw=active_profiles(cfg,compiled,refs).model_dump(mode='json')
    with pytest.raises(ValueError,match='jedinou doloženou vodní bilanci'):
        penb_reference_hvac.prepare(compiled,refs,active_systems=penb_active_systems.ActiveSystems.model_validate(raw))
    physical={'actual':compiled['actual'],**{role:row['case'] for role,row in refs.items()}}
    area=compiled['services']['zones']['Z2']['area_m2']
    volume=compiled['services']['zones']['Z2']['volume_m3']
    generation=[h['moisture_g_h_m2']*area/1000 for h in penb_profiles.expand('Adm1')['hours']]
    for role,profile in raw['ahu'].items():
        native=next(z for z in physical[role].zones if z.id=='Z2')
        profile['moisture_network']=dict(method=penb_active_moisture_network.METHOD,source_basis=basis,
            adjacent_water_boundary='previous_hour_actual_donor_water_content',passive_zones=[dict(zone_id='Z2',
                source_basis=basis,air_volume_m3=volume,site_altitude_m=0.,initial_humidity_ratio_kg_kg=.004,
                initialization_basis=basis,minimum_zone_rh_percent=[0.]*8760,maximum_zone_rh_percent=[100.]*8760,
                internal_water_kg_h=generation,internal_water_basis=basis,unrecovered_flow_basis=basis,
                unrecovered_flow_m3_h=[hour.airflow_m3_h for hour in native.hours[744:]])])
    active=penb_active_systems.ActiveSystems.model_validate(raw)
    roles=penb_reference_hvac.prepare(compiled,refs,active_systems=active)
    assert set(roles) == set(physical)
    for role, prepared in roles.items():
        assert prepared.zone_rules['Z2']['local_humidity_water_balance'] == dict(owner='active_ahu_graph',source_basis=basis)
        assert prepared.zone_rules['Z1']['ventilation'] == 'active_hourly_air_treatment'
    result=penb_pipeline_calculation.calculate(compiled,cfg,active_systems=active,prepared_references=refs)
    for name,role,carrier in (('actual','actual','gas'),('reference','classification','electricity'),
            ('reference_requirement','requirement','electricity')):
        systems=result['cases'][name]['systems']
        assert systems['fitout_humidity_coupling']['role'] == role
        assert set(systems['fitout_humidity_coupling']['applied_heat_ports']) == {'Z2'}
        local=systems['fitout_humidity_by_zone']['Z2']['directions']['humidification']
        assert local['carrier'] == carrier and local['delivered_kwh'] > 0.


@pytest.mark.parametrize('linked', [False, True])
def test_local_humidity_and_other_zone_ahu_share_one_energy_ledger(linked, monkeypatch):
    from backend import (epb_building, penb_active_coupling, penb_active_systems, penb_document_contract,
        penb_fitout_humidity, penb_profiles, penb_recovery_binding, penb_reference_hvac, penb_section_e_humidity)
    from backend.penb_active_composition import physical_sha
    from test_penb_active_combinations import source as coil_source
    from test_penb_active_moisture_network import source
    from test_penb_assessment import service_fixture

    case, profile, services = source(passive=True)
    cfg, _, _ = service_fixture()
    use = next(iter(cfg.zones.values()))
    cfg.zones = {'Z1': use.model_copy(deep=True), 'Z2': use.model_copy(deep=True)}
    basis = case.source_basis.model_dump(mode='json')
    cfg.zones['Z1'].mechanical_ventilation = True
    cfg.zones['Z1'].infiltration_air_changes = 0.
    local = cfg.zones['Z2']
    local.profile_id = 'Adm1'
    local.residential = False
    local.mechanical_ventilation = False
    local.infiltration_air_changes = .05
    fitout = scope(basis, humidity=dict(status='unspecified', humidity_design=dict(
        method='independent_room_moisture_with_sensible_exchange', source_basis=basis,
        initial_humidity_ratio_kg_kg=.008, material_exchange='externally_calculated_material_exchange',
        material_absorption_kg_h=[.0001]*8760, humidification_carrier='gas',
        room_effects_basis=basis, room_effects=dict(humidification=dict(convective_kwh_per_kg=.04,radiant_kwh_per_kg=.02)))))
    local.future_fitout = FutureFitout.model_validate(fitout)
    service_zones = services['zones']
    for zid, row in service_zones.items():
        row.update(area_m2=40., residential=False, infiltration_flow_m3_h=0. if zid=='Z1' or linked else 5.,
            dhw_l=[0.]*8760, lighting_kwh=[0.]*8760, reference_lighting_kwh=[0.]*8760,
            fan_count=2 if zid=='Z1' else 0, fan_sfp_ws_m3=800. if zid=='Z1' else 0.)
    service_zones['Z2']['future_fitout'] = local.future_fitout.model_dump(mode='json')
    services.update(pv_irradiation_w_m2=[0.]*8760,other_electricity_kwh=[0.]*8760)
    raw_case = case.model_dump(mode='json')
    raw = profile.model_dump(mode='json')
    if not linked:
        raw.pop('moisture_network')
        raw_case['air_links'] = []
        for hour in raw_case['zones'][1]['hours']:
            hour['airflow_m3_h'] = 5.
    else:
        services['fitout_humidity_active_graph_required_zone_ids'] = ['Z2']
    case = epb_building.Building.model_validate(raw_case)
    cfg.zones['Z1'].profile_id = 'Adm1'
    cfg.zones['Z1'].residential = False
    rates = penb_profiles.expand('Adm1')['hours']
    if linked:
        passive = raw['moisture_network']['passive_zones'][0]
        passive.update(internal_water_kg_h=[r['moisture_g_h_m2']*.04 for r in rates])
    raw.update(services_sha256=penb_active_systems.digest(services),physical_input_sha256=physical_sha(case),
        outdoor_relative_humidity_percent=[30.]*8760)
    raw['zones'][0].update(minimum_zone_rh_percent=[28.]*8760, internal_water_kg_h=[0.]*8760,
        heating_coil_position='before_humidifier',
        humidifier=dict(kind='steam',source_basis=basis,maximum_water_kg_h=1.,energy_carrier='electricity'),
        steam_generation=dict(source_basis=basis,performance=dict(method='CSN730331-A82-electric-electrode-resistance',
            role='actual',technology='electric_electrode_or_resistance_steam',applicability_basis=basis),
            energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input')))
    _,_,template = coil_source(dhw=False, infiltration=0.)
    active = penb_active_systems.ActiveSystems(method=penb_active_systems.METHOD,ahu={'actual':raw},
        coil_supplies={'actual':template.coil_supplies['actual']})
    compiled = dict(actual=case,services=services, configuration_sha256=penb_active_systems.digest(cfg.model_dump(mode='json')),
        pipeline_active_systems=active.model_dump(mode='json'),pipeline_active_original_services=services)
    if linked:
        with pytest.raises(ValueError,match='potřebují společný návrh VZT'):
            penb_reference_hvac.prepare(compiled,{})
    handoff = penb_reference_hvac.prepare(compiled,{},active_systems=active)['actual']
    assert handoff.zone_rules['Z2']['local_humidity_water_balance']['owner'] == (
        'active_ahu_graph' if linked else 'standalone_room_or_local_network')
    monkeypatch.setattr(penb_fitout_humidity.penb_climate,'hourly',lambda: [
        dict(temperature_c=10.,relative_humidity_percent=30.)]*8760)
    result = penb_active_coupling.coupled_systems(case,services,cfg,active_systems=active,compiled=compiled)
    current = result['current_ahu_result']
    systems = result['systems']
    audits = systems['fitout_humidity_by_zone']
    assert set(audits) == {'Z2'}
    annual_steam = current['zones']['Z1']['annual']['steam_electricity_kwh']
    local_energy = audits['Z2']['directions']['humidification']['delivered_kwh']
    assert annual_steam > 0 and local_energy > 0
    assert systems['carrier_end_uses_kwh']['gas']['humidity'] == pytest.approx(local_energy)
    assert systems['carrier_end_uses_kwh']['electricity']['humidity'] == pytest.approx(annual_steam)
    if linked:
        assert current['moisture_network_audit']['maximum_global_balance_residual_kg'] < 1e-10
        zone = current['passive_moisture_zones']['Z2']
        donor = current['zones']['Z1']
        previous, previous_donor = zone['post_warmup_humidity_ratio'], donor['post_warmup_humidity_ratio']
        for k, (right, left) in enumerate(zip(zone['hourly'],donor['hourly'],strict=True)):
            actual = right['actual_zone']
            added = actual['local_residual_humidity']['added_water_kg']
            previous = (1.204*(100*previous+10*previous_donor)+rates[k]['moisture_g_h_m2']*.04-.0001+added)/(1.204*110)
            assert actual['actual_humidity_ratio_kg_kg'] == pytest.approx(previous,abs=1e-12)
            previous_donor = left['actual_zone']['actual_humidity_ratio_kg_kg']
    else:
        assert set(current['standalone_local_humidity']['audit']) == {'Z2'}
    assert set(penb_section_e_humidity.calculate(result)['zones']) == {'Z2'}
    document = dict(configuration=cfg.model_dump(mode='json'),cases={'actual':result})
    table = penb_protocol_acceptance.systems_table(document)
    formal,_ = penb_document_contract.formal_data(document,document['configuration'],{'systems':table})
    assert {row['zone_id'] for row in formal['G']['humidity']} == {'Z1','Z2'}
    evidence = penb_recovery_binding.evaluate(cfg,compiled,result)
    assert evidence['verified'], evidence


def test_missing_humidity_limit_leaves_direction_unregulated():
    from backend import penb_moisture
    basis=dict(title='Synthetic room moisture schedule',edition='2026-11-04',sha256='b'*64,locator='Test only')
    case=penb_moisture.Request(method='ISO52016-1:2017-6.5.14-one-zone-moisture',
        scope='untreated_air_balanced_dry_mass_no_surface_condensation',source_basis=basis,
        air_volume_m3=100.,initial_humidity_ratio_kg_kg=.001,control='ideal_room_humidity',
        hours=[dict(air_temperature_c=20.,minimum_relative_humidity_percent=minimum,
            maximum_relative_humidity_percent=None,internal_moisture_kg_h=0.,
            material_absorption_kg_h=0.,supplies=[]) for minimum in [None,30.]])
    free,regulated=penb_moisture.calculate(case)['hourly']
    assert free['humidity_ratio_kg_kg']==pytest.approx(.001)
    assert free['ideal_humidification_kwh']==0.
    assert regulated['relative_humidity_percent']==pytest.approx(30.)
    assert regulated['ideal_humidification_kwh']>0.


def test_future_humidity_sensible_effect_closes_native_room_balance(tmp_path,monkeypatch):
    from backend import (epb_building, penb_fitout_humidity, penb_fitout_humidity_coupling,
                         penb_profiles, penb_recovery_binding, penb_section_e_humidity)
    from test_penb_active_ahu_annual import native

    original=demo_document('future-humidity-sensible')
    original.rooms=original.rooms[:1]
    doc=supplied(original,profile='Obyt1',residential=True)
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    zid=doc.rooms[0].id
    records=penb.input_map(doc)
    design=dict(method='independent_room_moisture_with_sensible_exchange',source_basis=basis,
        humidification_carrier='gas',initial_humidity_ratio_kg_kg=.004,
        material_exchange='ISO52016-B20-default-zero',room_effects_basis=basis,
        room_effects=dict(humidification=dict(convective_kwh_per_kg=-.2,radiant_kwh_per_kg=.05)))
    fitout=scope(basis,humidity=dict(status='unspecified',humidity_design=design))
    fitout['intended_profile_id']='Obyt1'
    records['zones']['value']['calculation']['zones'][zid].update(future_fitout=fitout,mechanical_ventilation=False)
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    review=penb_workflow.report(doc)
    assert review['calculation']['ready_for_working_preview'],review['building_inputs']
    cfg=penb_assessment_models.Assessment.model_validate(review['calculation']['configuration'])
    compiled=compile_project(doc,cfg)
    services=compiled['services']
    services['zones'][zid].update(outdoor_flow_m3_h=[100.]*8760,infiltration_flow_m3_h=10.,area_m2=40.,volume_m3=100.)
    monkeypatch.setattr(penb_fitout_humidity.penb_climate,'hourly',lambda: [
        dict(temperature_c=10.,relative_humidity_percent=15.)]*8760)
    base=native()[0].model_dump(mode='json')
    base['zones'][0].update(id=zid,temperature_control=dict(kind='air',source_basis=basis))
    case=epb_building.Building.model_validate(base)
    without_room_effect=epb_building.calculate(case,include_hourly=True)
    with pytest.raises(ValueError,match='propojený hodinový výpočet'):
        penb_systems.calculate(without_room_effect,services,cfg)
    outcome=penb_fitout_humidity_coupling.coupled_systems(case,services,cfg)
    systems=outcome['systems'];result=outcome['thermal']

    def humidity_ratio(t,rh):
        pressure=611.2*math.exp(17.62*t/(243.12+t))*rh/100
        return .622*pressure/(101325-pressure)

    profile=penb_profiles.expand('Obyt1')['hours']
    water=8760*110*1.204*(humidity_ratio(20.,30.)-humidity_ratio(10.,15.))
    water-=math.fsum(row['moisture_g_h_m2']*40/1000 for row in profile)
    assert water>0
    useful=water*2466000/3600000
    expected_signed=-.15*water
    humidity=systems['fitout_humidity_by_zone'][zid]
    assert humidity['directions']['humidification']['useful_need_kwh']==pytest.approx(useful)
    assert systems['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(useful/.70)
    assert systems['end_uses']['humidity']==pytest.approx(useful/.70)
    assert humidity['room_effects']['residual_equipment_boundary_heat_kwh']==pytest.approx(useful/.70-useful-expected_signed)
    coupling=systems['fitout_humidity_coupling']
    assert coupling['iterations']>=2 and coupling['maximum_hourly_room_heat_difference_kwh']<1e-6
    assert coupling['applied_heat_ports'][zid]['convective_kwh']==pytest.approx(-.2*water)
    assert coupling['applied_heat_ports'][zid]['radiant_kwh']==pytest.approx(.05*water)
    assert result['boundary_flow_audit']['annual']['signed_room_system_heat_net_kwh']==pytest.approx(expected_signed)
    assert result['annual_heating_need_kwh']-without_room_effect['annual_heating_need_kwh']==pytest.approx(-expected_signed)
    section_e=penb_section_e_humidity.calculate(outcome,include_load_effect=True)
    assert section_e['by_mode']['heating']['zone_hours']==8760
    assert section_e['annual']['added_kwh']==pytest.approx(.05*water)
    assert section_e['annual']['removed_kwh']==pytest.approx(.2*water)
    assert section_e['annual']['net_kwh']==pytest.approx(expected_signed)
    effect=section_e['load_effect']
    assert effect['annual']==pytest.approx({'heating_kwh':-expected_signed,'cooling_kwh':0.})
    assert effect['baseline_input_sha256']==without_room_effect['input_sha256']
    assert outcome['physical_input'].zones[0].hours[744].internal_gains_w==0.
    assert outcome['physical_input'].zones[0].signed_room_system_heat.role=='actual'
    report,=penb_fitout_humidity.reporting_rows(cfg.model_dump(mode='json'),systems)
    assert report['room_effects']['convective_kwh']==pytest.approx(-.2*water)
    with pytest.raises(ValueError,match='uzavřený'):
        penb_fitout_humidity.reporting_rows(cfg.model_dump(mode='json'),
            {key:value for key,value in systems.items() if key!='fitout_humidity_coupling'})
    review_input=dict(compiled,actual=case)
    proof=penb_recovery_binding.evaluate(cfg,review_input,outcome)
    assert proof['verified'],proof
    saved_systems=dict(systems,annual_delivered_kwh=systems['annual_delivered_kwh']+1.)
    assert not penb_recovery_binding.evaluate(cfg,review_input,dict(outcome,systems=saved_systems))['verified']
    reference=penb_fitout_humidity_coupling.coupled_systems(case,services,cfg,
        is_reference=True,reference_purpose='classification')
    assert reference['physical_input'].zones[0].signed_room_system_heat.role=='classification'
    assert reference['systems']['carrier_end_uses_kwh']['electricity']['humidity']==pytest.approx(useful/.70)
    assert penb_recovery_binding.evaluate(cfg,review_input,reference,reference=True,purpose='classification')['verified']

    from backend import (penb_section_e_acceptance as acceptance, penb_section_e_heating_gains as heat,
        penb_section_e_outdoor_air as air)
    from test_penb_section_e_independent import source_services

    # One actual annual H+C calculation. Gains keep the room at 26 °C;
    # their removal brings it to 20 °C and changes the water requirement.
    raw=case.model_dump(mode='json')
    raw['zones'][0].update(cooling_capacity_w=10000.,initial_temperature_c=26.,thermal_bridges_w_k=2.)
    for hour in raw['zones'][0]['hours']:
        hour.update(cooling_enabled=True,cooling_setpoint_c=26.,internal_gains_w=900.)
    case=epb_building.Building.model_validate(raw)
    cfg=cfg.model_copy(deep=True)
    cfg.include_gain_attribution=True
    cfg.zones[zid].cooling_enabled=True
    services['zones'][zid]['hourly_gain_sources_w']=source_services([0.]*8760,
        equipment=[900.]*8760)['zones']['Z1']['hourly_gain_sources_w']
    actual=penb_fitout_humidity_coupling.coupled_systems(case,services,cfg)
    replay=penb_section_e_humidity.replay_for(actual,cfg,services)
    annual_heating=heat.calculate(actual,services,light_fractions=heat.lighting_fractions(cfg),humidity_replay=replay)
    annual_cooling=air.calculate(actual,services,include_envelope=True,cooling_reference_area_m2=40.,humidity_replay=replay)
    vapor26=8760*110*1.204*(humidity_ratio(26.,30.)-humidity_ratio(10.,15.))
    vapor26-=math.fsum(row['moisture_g_h_m2']*40/1000 for row in profile)
    assert annual_heating['humidity_replay_bound'] and annual_cooling['humidity_replay_bound']
    assert annual_heating['without_gains_heating_need_kwh']==pytest.approx((37.4+2.)*10.*8.76+.15*water)
    assert annual_heating['loss_audit']['room_system_exchange']['net_loss_kwh']==pytest.approx(.15*water)
    assert annual_cooling['actual_cooling_need_kwh']==pytest.approx((900.-(37.4+2.)*16.)*8.76-.15*vapor26)
    assert annual_cooling['gains']['precooling_kwh']==pytest.approx((37.4+2.)*16.*8.76)
    assert annual_cooling['gains']['scenarios']['with_all_gains']['input_sha256']==annual_cooling['envelope']['changed_input_sha256']
    section=dict(heating_annual_gains=annual_heating,cooling_outdoor_air=annual_cooling,
        humidity_sensible_balance=penb_section_e_humidity.calculate(actual,include_load_effect=True))
    combined=dict(section_E=section)
    compiled_view=dict(actual=case,services=services,energy_reference_area_m2=40.)
    report=acceptance.evaluate(actual,combined,configuration=cfg,compiled=compiled_view)
    assert report['reporting_convention_verified'],report


@pytest.mark.parametrize('directed',[False,True])
def test_fitout_humidity_follows_native_air_graph_with_passive_donor(tmp_path,monkeypatch,directed):
    from backend import epb_building, penb_fitout_humidity, penb_fitout_moisture_network, penb_profiles
    from backend.penb_future_fitout import PassiveRoomHumidity

    original=demo_document('fitout-humidity-network')
    original.rooms=original.rooms[:2]
    doc=supplied(original,profile='Obyt1',residential=True)
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    active,passive=[room.id for room in doc.rooms]
    records=penb.input_map(doc)
    inputs=records['zones']['value']['calculation']
    generation=[.04 if i%2==0 else .12 for i in range(8760)]
    neighbour=dict(source_basis=basis,initial_humidity_ratio_kg_kg=.002,
        material_exchange='ISO52016-B20-default-zero',internal_moisture_kg_h=generation)
    design=dict(method='independent_room_moisture_no_sensible_exchange',source_basis=basis,
        humidification_carrier='gas',initial_humidity_ratio_kg_kg=.004,
        material_exchange='ISO52016-B20-default-zero')
    if directed:
        design['adjacent_passive_zones']={passive:neighbour}
        inputs['directed_airflow']=dict(method='iso52016_one_way_airflow',source_basis=basis,
            air_capacity_wh_m3k=.3364511111111111,transfers=[
                dict(id='donor-flow',source_zone=passive,target_zone=active,flow_m3_h=50.)],
            outdoor_supply_m3_h={active:0.,passive:50.},outdoor_exhaust_m3_h={active:50.,passive:0.})
    fitout=scope(basis,humidity=dict(status='unspecified',humidity_design=design))
    fitout['intended_profile_id']='Obyt1'
    inputs['zones'][active].update(future_fitout=fitout,mechanical_ventilation=False)
    inputs['zones'][passive]['mechanical_ventilation']=False
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    review=penb_workflow.report(doc)
    assert review['calculation']['ready_for_working_preview'],review['building_inputs']
    cfg=penb_assessment_models.Assessment.model_validate(review['calculation']['configuration'])
    compiled=compile_project(doc,cfg)
    case=compiled['actual'];services=compiled['services']
    references=build_references(compiled,cfg,requirement_regime='nzeb_2022') if directed else {}
    if not directed:
        raw=case.model_dump(mode='json')
        raw['air_links']=[dict(id='stair-flow',zone_a=active,zone_b=passive,flow_m3_h=50.,
            air_capacity_wh_m3k=.3364511111111111,source_basis=basis)]
        case=epb_building.Building.model_validate(raw)
        selected=penb_fitout_humidity.selected(cfg)
        with pytest.raises(ValueError,match='Pasivní zóny'):
            penb_fitout_moisture_network.bind(cfg,case,selected)
        selected[active].humidity_design.adjacent_passive_zones={passive:
            PassiveRoomHumidity.model_validate(neighbour)}
        services['fitout_humidity_network']=penb_fitout_moisture_network.bind(cfg,case,selected)
    for zid,flow in [(active,80.),(passive,70.)]:
        services['zones'][zid].update(outdoor_flow_m3_h=[flow]*8760,infiltration_flow_m3_h=0.)
    monkeypatch.setattr(penb_fitout_humidity.penb_climate,'hourly',lambda: [
        dict(temperature_c=10.,relative_humidity_percent=15.)]*8760)
    thermal=dict(hourly=[dict(zones={zid:dict(power_w=0.,air_temperature_c=20.) for zid in [active,passive]})]*8760,
        air_links=[link.model_dump() for link in case.air_links],
        directed_airflow=case.directed_airflow.model_dump(mode='json') if directed else None)
    outcome=penb_systems.calculate(thermal,services,cfg)
    audit=outcome['fitout_humidity_by_zone'][active]

    def ratio(t,rh):
        p=611.2*math.exp(17.62*t/(243.12+t))*rh/100
        return .622*p/(101325-p)

    rho=1.204
    outside=ratio(10.,15.)
    limit=ratio(20.,30.)
    previous_active=.004
    previous_passive=.002
    expected_water=0.;expected_lag=0.;hourly_water=[]
    profile=penb_profiles.expand('Obyt1')['hours']
    active_area=services['zones'][active]['area_m2']
    va=services['zones'][active]['volume_m3']
    vp=services['zones'][passive]['volume_m3']
    for n in range(-744,8760):
        water_rhs=rho*(va*previous_active+80*outside+50*previous_passive)+profile[n]['moisture_g_h_m2']*active_area/1000
        required=max(0.,rho*(va+130)*limit-water_rhs)
        next_active=(water_rhs+required)/(rho*(va+130))
        donor_input=outside if directed else previous_active
        next_passive=(rho*(vp*previous_passive+70*outside+50*donor_input)+generation[n])/(rho*(vp+120))
        if n>=0:
            expected_water+=required
            hourly_water.append(required)
            expected_lag+=rho*50*(previous_passive-next_passive)
            if not directed:
                expected_lag+=rho*50*(previous_active-next_active)
        previous_active,previous_passive=next_active,next_passive
    assert expected_water>0.
    assert audit['annual_water_balance']['ideal_added_moisture_kg']==pytest.approx(expected_water)
    assert outcome['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(expected_water*2466000/3600000/.70)
    assert [row['humidity_kwh'] for row in outcome['hourly']]==pytest.approx(
        [value*2466000/3600000/.70 for value in hourly_water])
    network=audit['air_network']
    assert network['maximum_global_water_balance_error_kg']<1e-10
    assert network['annual_previous_donor_boundary_water_kg']==pytest.approx(expected_lag)
    assert network['final_humidity_ratio_kg_kg'][passive]==pytest.approx(previous_passive)
    assert network['passive_annual_water_balance'][passive]['ideal_added_moisture_kg']==0.
    assert network['passive_annual_water_balance'][passive]['ideal_removed_moisture_kg']==0.
    assert network['passive_source_basis'][passive]==basis
    with pytest.raises(ValueError,match='nemají shodné'):
        penb_systems.calculate(dict(thermal,air_links=None),services,cfg)
    changed=deepcopy(services['fitout_humidity_network'])
    changed['incoming'][active][passive]+=1
    with pytest.raises(ValueError,match='Přenášené průtoky'):
        penb_fitout_moisture_network.verify_topology(changed,thermal)
    for role,reference in references.items():
        physical=reference['case']
        reference_thermal=dict(thermal,air_links=[link.model_dump() for link in physical.air_links],
            directed_airflow=physical.directed_airflow.model_dump(mode='json'))
        calculated=penb_systems.calculate(reference_thermal,services,cfg,reference=True,reference_purpose=role)
        assert calculated['carrier_end_uses_kwh']['electricity']['humidity']==pytest.approx(
            expected_water*2466000/3600000/.70)


def test_forced_supply_recovers_only_eligible_water_in_all_three_roles(tmp_path,monkeypatch):
    from backend import penb_climate, penb_fitout_humidity, penb_profiles
    from backend.penb_future_fitout import MoistureSupplyProfile
    from test_penb_supply_air import profile

    original=demo_document('fitout-forced-moisture-supply')
    original.rooms=original.rooms[:1]
    doc=supplied(original,profile='Obyt1',residential=True)
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    zid=doc.rooms[0].id
    cfg=penb_assessment_models.Assessment.model_validate(penb_workflow.report(doc)['calculation']['configuration'])
    cfg.include_sensitivity=False
    baseline=compile_project(doc,cfg)
    zone=baseline['services']['zones'][zid]
    flow=zone['outdoor_flow_m3_h']
    use=cfg.zones[zid]
    use.mechanical_ventilation=True
    hours=baseline['actual'].zones[0].hours[744:]
    sensible={role:profile(hours,flow,zid=zid,role=role+'_reference' if role!='actual' else role,
        unrecovered=zone['infiltration_flow_m3_h'],eta=0. if role!='actual' else None,
        supply_temperature_c=[18.]*8760) for role in ('actual','classification','requirement')}
    use.ventilation_supply_profile=sensible['actual']
    cfg.reference_ventilation_supply_profiles={role:{zid:sensible[role]} for role in ('classification','requirement')}
    shared=dict(source_basis=basis,outdoor_climate_sha256=penb_climate.EXPECTED_SHA256,calendar='hourly_nonleap_2001_no_DST',
        eligible_flow_m3_h=flow,core_supply_outlet_c=[17.]*8760,
        core_extract_outlet_c=[16.]*8760,final_supply_temperature_c=[18.]*8760,
        boundary='balanced_outdoor_air_previous_room_extract_no_phase_change_or_active_moisture_in_ahu')
    actual_effectiveness=[.12,.29]*4380
    correction=[.5,1.]*4380
    recovery=dict(actual=dict(shared,method='EN16798-5-1-Eq44-declared-operating',
                              operating_effectiveness=actual_effectiveness))
    recovery['classification']=dict(shared,method='EN16798-5-1-Eq44-45-declared-nominal-and-corrections',
                                    nominal_effectiveness=.20,hourly_correction_product=correction)
    recovery['requirement']=dict(shared,method='EN16798-5-1-Eq44-declared-operating',
                                 operating_effectiveness=[.20]*8760)
    design=dict(method='independent_room_moisture_no_sensible_exchange',source_basis=basis,
        humidification_carrier='gas',initial_humidity_ratio_kg_kg=.003,
        material_exchange='ISO52016-B20-default-zero',ventilation_moisture=recovery)
    fitout=scope(basis,humidity=dict(status='unspecified',humidity_design=design))
    fitout['intended_profile_id']='Obyt1'
    use.future_fitout=FutureFitout.model_validate(fitout)
    compiled=compile_project(doc,cfg)
    services=compiled['services']
    network=services['fitout_humidity_network']
    assert not network['incoming'][zid]
    references=build_references(compiled,cfg,requirement_regime='nzeb_2022')
    assert all(record['case'].zones[0].ventilation_supply_profile is not None for record in references.values())
    monkeypatch.setattr(penb_fitout_humidity.penb_climate,'hourly',
        lambda: [dict(temperature_c=10.,relative_humidity_percent=15.)]*8760)
    thermal=dict(hourly=[dict(zones={zid:dict(power_w=0.,air_temperature_c=20.)})]*8760,
        air_links=[],directed_airflow=None)

    def ratio(t,rh):
        p=611.2*math.exp(17.62*t/(243.12+t))*rh/100
        return .622*p/(101325-p)

    xe=ratio(10.,15.);minimum=ratio(20.,30.)
    generation=penb_profiles.expand('Obyt1')['hours']
    for role,effectiveness in [('actual',actual_effectiveness),('classification',[.10,.20]*4380),('requirement',[.20]*8760)]:
        outcome=penb_systems.calculate(thermal,services,cfg,reference=role!='actual',
                                      reference_purpose=role if role!='actual' else None)
        previous=.003;transferred=[];expected=[];external=[];return_lag=[]
        for k in range(-744,8760):
            mass_room=zone['volume_m3']*1.204
            fresh_mass=(flow[k]+zone['infiltration_flow_m3_h'])*1.204
            recovered=1.204*flow[k]*effectiveness[k]*(previous-xe)
            rhs=mass_room*previous+fresh_mass*xe+recovered+generation[k]['moisture_g_h_m2']*zone['area_m2']/1000
            needed=max(0.,(mass_room+fresh_mass)*minimum-rhs)
            following=(rhs+needed)/(mass_room+fresh_mass)
            if k>=0:
                transferred.append(recovered)
                expected.append(needed*2466000/3600000/.70)
                exhaust_x=previous-effectiveness[k]*(previous-xe)
                external.append(1.204*(flow[k]*(xe-exhaust_x)+zone['infiltration_flow_m3_h']*(xe-following)))
                return_lag.append(1.204*flow[k]*(previous-following))
            previous=following
        assert [row['humidity_kwh'] for row in outcome['hourly']]==pytest.approx(expected)
        audit=outcome['fitout_humidity_by_zone'][zid]
        assert audit['air_network']['maximum_global_water_balance_error_kg']<1e-10
        assert audit['air_network']['annual_external_air_water_after_recovery_kg']==pytest.approx(math.fsum(external))
        assert audit['air_network']['annual_previous_mechanical_return_boundary_water_kg']==pytest.approx(math.fsum(return_lag))
        assert audit['moisture_supply']['annual_recovered_water_kg']==pytest.approx(math.fsum(transferred))
        assert audit['moisture_supply']['role']==role
        assert audit['moisture_supply']['nominal_effectiveness']==(.20 if role=='classification' else None)
        assert audit['moisture_supply']['statutory_reference_effectiveness']==(.20 if role!='actual' else None)
        assert outcome['end_uses']['ventilation']>0.
        if role=='actual':
            report,=penb_fitout_humidity.reporting_rows(cfg.model_dump(mode='json'),outcome)
            assert report['moisture_supply']==audit['moisture_supply']
    with pytest.raises(ValueError,match='20 %'):
        FutureFitout.model_validate(dict(fitout,services={'humidity':dict(status='unspecified',source_basis=basis,
            humidity_design=dict(design,ventilation_moisture=dict(recovery,
                classification=dict(recovery['classification'],nominal_effectiveness=.19))))}))
    profiles=cfg.zones[zid].future_fitout.services['humidity'].humidity_design.ventilation_moisture
    for mutation,error in [
        (dict(outdoor_climate_sha256='a'*64),'hodinovému klimatu'),
        (dict(eligible_flow_m3_h=[value+1. for value in flow]),'vlhkostní průtok'),
        (dict(final_supply_temperature_c=[19.]*8760),'nesouhlasí s teplotou'),
        (dict(core_supply_outlet_c=[-35.]*8760),'překračuje sytost'),
    ]:
        profiles['actual']=MoistureSupplyProfile.model_validate({**recovery['actual'],**mutation})
        with pytest.raises(ValueError,match=error):
            penb_systems.calculate(thermal,services,cfg)
