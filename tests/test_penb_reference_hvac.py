from copy import deepcopy

import pytest

from backend import epb_building, penb_active_ahu_annual, penb_active_composition, penb_active_systems, penb_pipeline_services
from backend import penb_reference_calculation, penb_reference_hvac
from backend.models import Document, Room
from backend.penb_project_adapter import compile_project
from backend.penb_reference_ventilation import CurrentHeatingReferenceConvention, CURRENT_METHOD
from penb_examples import candidate
from test_penb_active_ahu_annual import basis, coil, native, profile
from test_penb_assessment import service_fixture
from test_penb_pipeline_technologies import controls


@pytest.fixture(scope='module')
def office():
    doc = Document(id='synthetic-reference-office', name='Synthetic office with mechanical ventilation and cooling', rooms=[
        Room(id='Z1', name='Office', height=2.7,
             polygon=[(0, 0), (10, 0), (10, 8), (0, 8)], floor_boundary='outdoors'),
    ])
    cfg = candidate(doc)
    cfg.zones['Z1'] = cfg.zones['Z1'].model_copy(update=dict(profile_id='Adm1',
        residential=False, mechanical_ventilation=True, cooling_enabled=True))
    cfg.requirement_reference_regime = 'nzeb_2022'
    return doc, cfg


def attach_hourly_reference(cfg, purposes):
    cfg.reference_ventilation_convention = CurrentHeatingReferenceConvention.model_validate(dict(
        method=CURRENT_METHOD, references={role: {'Z1': dict(purpose=role, zone_id='Z1',
            residential=cfg.zones['Z1'].residential, source_basis=basis(role + '-typology'),
            fan_design=dict(nominal_flow_m3_h=500., fan_count=cfg.zones['Z1'].fan_count,
                source_basis=basis(role + '-fan-nameplate')),
            combined_hourly_air_treatment_basis=basis(role + '-independent-hourly-air-method'))}
            for role in purposes}))


def references(compiled, cfg, requirement=True):
    return penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022',
        requirement_applicable=requirement)


def active_profiles(cfg, compiled, refs):
    services = compiled['services']
    service = services['zones']['Z1']
    cases = {'actual': compiled['actual'], **{role: row['case'] for role, row in refs.items() if row}}
    raw_profiles = {}
    for role, case in cases.items():
        raw = profile(case, services, air_volume_m3=service['volume_m3'],
            unrecovered_flow_m3_h=[service['infiltration_flow_m3_h']] * 8760).model_dump(mode='json')
        raw['role'] = role
        if role != 'actual':
            facts = cfg.reference_ventilation_convention.references[role]['Z1']
            raw['zones'][0].update(reference_annual_heating_recovery_efficiency=0. if facts.residential else .3,
                reference_annual_moisture_recovery_efficiency=.2,
                reference_recovery_parameter_basis=basis(role + '-legal-parameters'),
                reference_hourly_recovery_method_basis=facts.combined_hourly_air_treatment_basis.model_dump(mode='json'))
        raw_profiles[role] = raw
    coil_source = dict(zone_id='Z1', source_basis=basis('coil-source'),
        heating_distribution_efficiency=1., heating_distribution_basis=basis('heater-only'),
        heating_source='building_heating_plant', cooling_method='absent_no_cooling_or_dehumidification',
        cooling_source=None,
        cooling_control='enabled_interval_request_following_f_op_1_no_heat_reuse',
        cooling_control_basis=basis('cooling-control'), cooling_distribution_efficiency=1.,
        cooling_emission_efficiency=1., cooling_network_basis=basis('coil-only'),
        external_cooling_controls={**controls(False), 'control_powers_kw': []})
    return penb_active_systems.ActiveSystems.model_validate(dict(method=penb_active_systems.METHOD,
        ahu=raw_profiles, coil_supplies={role: [coil_source] for role in raw_profiles}))


def test_combined_office_requires_and_hands_over_each_role_separately(office):
    doc, original = office
    cfg = original.model_copy(deep=True)
    compiled = compile_project(doc, cfg)
    before = compiled['actual'].model_dump_json()
    with pytest.raises(ValueError, match='annual_heating_only'):
        references(compiled, cfg)

    attach_hourly_reference(cfg, ['classification', 'requirement'])
    refs = references(compiled, cfg)
    with pytest.raises(ValueError, match='chybí vlastní hodinový návrh'):
        penb_reference_hvac.prepare(compiled, refs)

    active = active_profiles(cfg, compiled, refs)
    prepared = penb_reference_hvac.prepare(compiled, refs, active_systems=active)
    assert set(prepared) == {'actual', 'classification', 'requirement'}
    for role in ('classification', 'requirement'):
        inputs = prepared[role]
        assert inputs.case is refs[role]['case']
        assert inputs.active_ahu is active.ahu[role]
        assert inputs.zone_rules['Z1']['reference_cooling_rule'] == 'annex_1_table_1_if_used'
        assert inputs.zone_rules['Z1']['reference_fan_design']['nominal_flow_m3_h'] == 500.
        penb_active_composition.validate_origin(active, cfg, compiled, role, inputs.case)
        normalized = penb_active_composition.normalize_active_base(inputs.case, active, inputs.services, role)
        zone = normalized.zones[0]
        assert zone.reference_ventilation_recovery is None and zone.cooling_capacity_w > 0
        h = zone.hours[744]
        service = inputs.services['zones']['Z1']
        assert h.airflow_m3_h == service['outdoor_flow_m3_h'][0] + service['infiltration_flow_m3_h']
        assert h.reference_ventilation_airflow_m3_h == 0
    assert compiled['actual'].model_dump_json() == before
    assert prepared['classification'].case is not prepared['requirement'].case

    active.ahu['requirement'].zones[0].reference_hourly_recovery_method_basis = (
        active.ahu['classification'].zones[0].reference_hourly_recovery_method_basis)
    with pytest.raises(ValueError, match='Reference requirement, zóna Z1'):
        penb_reference_hvac.prepare(compiled, refs, active_systems=active)
    with pytest.raises(ValueError, match='nepoužité referenční roli'):
        references(compiled, cfg, requirement=False)


def test_combined_reference_runs_annual_active_air_and_cooling_balance(office):
    from backend import penb_active_coupling

    doc, original = office
    cfg = original.model_copy(deep=True)
    attach_hourly_reference(cfg, ['classification'])
    compiled = compile_project(doc, cfg)
    refs = references(compiled, cfg, requirement=False)
    active = active_profiles(cfg, compiled, refs)
    prepared = penb_reference_hvac.prepare(compiled, refs, active_systems=active)['classification']
    result = penb_active_coupling.coupled_systems(prepared.case, compiled['services'], cfg,
        active_systems=active, is_reference=True, reference_purpose=prepared.role, compiled=compiled)
    assert len(result['thermal']['hourly']) == 8760
    assert result['physical_input'].zones[0].reference_ventilation_recovery is None
    assert result['physical_input'].zones[0].active_ahu_supply.role == 'classification'
    cooling_need = result['thermal']['annual_cooling_need_kwh']
    assert cooling_need > 0
    assert result['systems']['end_uses']['cooling'] == pytest.approx(cooling_need / (2.7 * .85 * .85))
    assert result['systems']['end_uses']['ventilation'] > 0
    service = prepared.services['zones']['Z1']
    fan_electricity = 0.
    for flow in service['mechanical_flow_m3_h']:
        ratio = flow / 500.
        fraction = min(1., max(0., 1.0547 - 2.5576 * ratio + 3.6314 * ratio**2 - 1.1285 * ratio**3))
        fan_electricity += flow * 1500 * fraction * service['fan_count'] / 3_600_000
    assert result['systems']['reference_ventilation_fan_audit']['Z1']['annual_electricity_kwh'] == pytest.approx(fan_electricity)


def test_cooling_only_reference_omits_heating_coefficient(office):
    doc, original = office
    cfg = original.model_copy(deep=True)
    cfg.zones['Z1'].heating_enabled = False
    compiled = compile_project(doc, cfg)
    refs = references(compiled, cfg, requirement=False)
    prepared = penb_reference_hvac.prepare(compiled, refs)
    assert set(prepared) == {'actual', 'classification'}
    zone = prepared['classification'].case.zones[0]
    assert zone.cooling_capacity_w > 0 and zone.reference_ventilation_recovery is None
    assert any(prepared['classification'].services['zones']['Z1']['mechanical_flow_m3_h'])


def test_active_ledger_applies_residential_zero_only_to_cooling(monkeypatch):
    cfg, services, thermal = service_fixture()
    services['zones']['office'] = deepcopy(services['zones']['z'])
    services['zones']['office']['residential'] = False
    for hour in thermal['hourly']:
        hour['zones']['z']['power_w'] = -1000.
        hour['zones']['office'] = dict(power_w=-1000.)
    import numpy as np
    from backend.penb_active_composition import YEAR
    zero = np.zeros((2, YEAR))
    coils = dict(heating_need=zero, humidity_heat_need=zero,
        cooling_electricity=np.full((2, YEAR), .15), humidity_electricity=np.full((2, YEAR), .2),
        ventilation_electricity=np.full((2, YEAR), .05), source_records={})
    monkeypatch.setattr(penb_active_composition, 'coil_energy_ports', lambda *args: coils)
    active = penb_active_systems.ActiveSystems.model_construct(ahu={}, chp={})
    result = penb_pipeline_services._with_active_systems(thermal, services, cfg,
        cooling_result=None, reference=True, reference_purpose='classification', active_systems=active, case=native()[0])
    assert result['zones']['z']['cooling_kwh'] == 0.
    assert result['zones']['office']['cooling_kwh'] == pytest.approx(YEAR * (1 / (2.7 * .85 * .85) + .15))
    assert result['end_uses']['humidity'] == pytest.approx(2 * YEAR * .2)
    assert result['end_uses']['ventilation'] == pytest.approx(2 * YEAR * .05)


def test_annual_active_coils_against_independent_hourly_heat_balance():
    case, services = native()
    raw = case.model_dump(mode='json')
    hours = raw['zones'][0]['hours'][744:]
    for index, hour in enumerate(hours):
        outdoor, flow = ((8., 100.), (32., 60.), (24., 0.))[index % 3]
        hour.update(temperature_c=outdoor, airflow_m3_h=flow + 10.)
        services['zones']['Z1']['mechanical_flow_m3_h'][index] = flow
        services['zones']['Z1']['outdoor_flow_m3_h'][index] = flow
    raw['zones'][0]['hours'] = hours[-744:] + hours
    case = epb_building.Building.model_validate(raw)
    thermal = epb_building.calculate(case, include_hourly=True)
    source = profile(case, services, sensible_recovery_efficiency=.25,
        cooling_coil=coil().model_dump(mode='json')).model_dump(mode='json')
    source['role'] = 'classification'
    source['outdoor_relative_humidity_percent'] = [20.] * 8760
    source['zones'][0].update(reference_annual_heating_recovery_efficiency=.30,
        reference_annual_moisture_recovery_efficiency=.20,
        reference_recovery_parameter_basis=basis('Annex1-T1-annual-parameters'),
        reference_hourly_recovery_method_basis=basis('independent-hourly-effectiveness'))
    result = penb_active_ahu_annual.calculate(source, case=case, thermal=thermal,
        services=services, role='classification')
    annual = result['zones']['Z1']['hourly']
    assert len(annual) == 8760 and result['all_requested_states_met']

    # Independent air-side first law with fixed dry coils, no fan heating
    # and measured room return supplied by the upstream thermal result.
    totals = {'heat': 0., 'cool': 0.}
    for index, (hour, native_hour, row) in enumerate(zip(hours, thermal['hourly'], annual)):
        assert row['hour_of_year'] == index + 1
        outdoor = hour['temperature_c']
        flow = hour['airflow_m3_h'] - 10.
        return_air = native_hour['zones']['Z1']['air_temperature_c']
        recovered = (3. * outdoor + return_air) / 4.
        exchange = flow * 1.204 * 0.000279 * (20. - recovered)
        heat = max(exchange, 0.)
        cool = max(-exchange, 0.)
        assert row['supply_temperature_c'] == pytest.approx(20. if flow else outdoor, abs=1e-9)
        assert row['served_heating_kwh'] == pytest.approx(heat, abs=1e-10)
        assert row['served_cooling_kwh'] == pytest.approx(cool, abs=1e-10)
        assert row['coil_cooling_by_service_kwh']['humidity'] == pytest.approx(0., abs=1e-10)
        assert row['coil_useful_heat_by_service_kwh']['humidity'] == pytest.approx(0., abs=1e-10)
        totals['heat'] += heat
        totals['cool'] += cool
    assert totals['heat'] > 0. and totals['cool'] > 0.
    assert result['zones']['Z1']['annual']['served_heating_kwh'] == pytest.approx(totals['heat'])
    assert result['zones']['Z1']['annual']['served_cooling_kwh'] == pytest.approx(totals['cool'])


def test_epb_center_published_wet_hour_cooling_request_and_reheat():
    # Demo EN 16798-5-1 (2026-05-12), original cached Method_calculation
    # cells D45, D77, D79, D111, D113, D114, D121, D129, D131 and Method_input
    # E20, E146. Expected values are cached D158, D159, D165 and D132.
    density, flow = 1.158356364123981, 567.5318518518519
    cooling = penb_active_ahu_annual.cooling_purpose_requirements(flow_m3_h=flow,
        density_kg_m3=density, before_c=21.8, ahu_target_c=21.8, request_c=21.8,
        before_x=.013041111111111113, uncontrolled_dx=0., request_x=.011)
    assert cooling['total_coil_kwh'] == pytest.approx(.912447717859257, abs=1e-12)
    assert cooling['dehumidification_kwh'] == pytest.approx(.912447717859257, abs=1e-12)
    assert cooling['cooling_kwh'] == pytest.approx(0., abs=1e-12)

    heater = penb_active_ahu_annual.HeatingCoil(source_basis=basis('EPB-wet-hour'),
        fluid_boundary_basis=basis('EPB-D131'), temperature_efficiency=.8,
        maximum_fluid_inlet_c=[22.371747505239227] * 8760,
        available_useful_capacity_kw=[.3415318641178524] * 8760,
        controller='modulate_useful_heat_to_supply_target_with_documented_hot_limit')
    inlet = 19.51300997904309
    heating = penb_active_ahu_annual.heating_hour(heater, index=0, flow_m3_h=flow,
        density_kg_m3=density, cooled_c=inlet, humidity_temperature_drop_k=0., target_c=21.8)
    assert heating['requested_kwh'] == pytest.approx(.4194699966819175, abs=1e-12)
    assert heating['unmet_kwh'] > 0.
    attained = inlet + heating['served_kwh'] / (flow * density * .000279)
    assert attained == pytest.approx(21.37507394370045, abs=1e-12)
