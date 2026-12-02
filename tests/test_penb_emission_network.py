"""Whole-network emission against an independent two-room resistor circuit.

No vendor outputs or original ISO targets are adjusted. These component
checks exercise the actual native hourly solver and service energy book.
"""
from copy import deepcopy
import math
from types import SimpleNamespace
import pytest
from backend import epb_building as m2,penb_emission_network as network
from backend import penb_emission_main as single,penb_systems
from backend.models import Document,Room
from backend.penb_project_adapter import compile_project
from penb_examples import candidate
from test_epb_building import analytic_case,BASIS
from test_penb_emission_main import configuration as single_configuration


def source_configuration():
    doc=Document(id='network-emission-component',name='Synthetic two-room service port',rooms=[
        Room(id='Z1',name='Room1',floor_boundary='outdoors',polygon=[(0,0),(5,0),(5,4),(0,4)]),
        Room(id='Z2',name='Room2',floor_boundary='outdoors',polygon=[(5,0),(10,0),(10,4),(5,4)])])
    c=candidate(doc);c.stair_mixing_air_changes=0.
    c.heating.emission_efficiency=1.;c.heating.distribution_efficiency=.8;c.heating.performance=.9
    c.heating.auxiliary_active_w=0.;c.heating.recoverable_distribution_fraction=0.;c.hot_water.enabled=False
    values={}
    for zid,delta,embedded in [('Z1',1.,.4),('Z2',2.,.2)]:
        c.zones[zid].cooling_enabled=False;c.zones[zid].heating_convective_fraction=1.
        from backend.penb_normative import Basis
        c.zones[zid].hvac_gain_fraction_basis=Basis.model_validate(BASIS)
        s=single_configuration().heating_emission.model_copy(deep=True)
        s.zone_id=zid;s.nominal_useful_output_kw=10.
        s.corrections.stratification_k=delta;s.corrections.control_accuracy_k=0.
        s.corrections.hydraulic_imbalance_k=0.;s.corrections.room_automation_k=0.;s.corrections.embedded_k=embedded
        values[zid]=s
    c.heating_emissions_by_zone=values
    return doc,c


def physical():
    raw=analytic_case(cool_b=0.).model_dump(mode='json')
    raw['partition_coupling']='annex_d_previous_surface'
    for z in raw['zones']:
        z['cooling_capacity_w']=0.
        for h in z['hours']:h['cooling_enabled']=False
    return m2.Building.model_validate(raw)


@pytest.fixture(scope='module')
def completed():
    doc,c=source_configuration();case=physical();before=case.model_dump_json()
    pair=network.calculate(case,c)
    assert case.model_dump_json()==before
    return doc,c,case,pair


def test_all_targets_change_on_one_retained_network_and_each_hour_matches_independent_circuit(completed):
    _,c,case,pair=completed
    # With this one-face-per-room circuit, operative targets TA/TB imply
    # qA=10*TA+5*(TA-TB); qB=10*TB-5*(TA-TB). This reduction is independent
    # of the production nodal assembler and of the EN15316 component.
    for h in pair['thermal_results']['original']['hourly']:
        assert h['zones']['Z1']['power_w']==pytest.approx(220.,abs=1e-7)
        assert h['zones']['Z2']['power_w']==pytest.approx(140.,abs=1e-7)
    for h in pair['thermal_results']['adjusted']['hourly']:
        assert h['zones']['Z1']['power_w']==pytest.approx(225.,abs=1e-7)
        assert h['zones']['Z2']['power_w']==pytest.approx(165.,abs=1e-7)
    port=network.service_input(pair['thermal_results']['original'],c,pair)
    assert sum(port['emitter_input_kwh']['Z1'])==pytest.approx(.225*(1+.4/21)*8760,abs=1e-7)
    assert sum(port['emitter_input_kwh']['Z2'])==pytest.approx(.165*(1+.2/18)*8760,abs=1e-7)
    assert pair['physical_inputs']['adjusted']['partitions']==case.model_dump(mode='json')['partitions']
    assert port['audit']['full_network_retained'] and port['audit']['simultaneous_zone_target_changes']
    assert not port['audit']['can_issue']


@pytest.mark.parametrize('mutation',['source','original','adjusted','native','component','binding'])
def test_network_rejects_a_changed_port_or_different_zone_source(completed,mutation):
    _,cfg,_,original=completed;c=cfg.model_copy(deep=True);p=deepcopy(original)
    if mutation=='source':c.heating_emissions_by_zone['Z2'].corrections.stratification_k+=.1
    elif mutation in ['original','adjusted']:p['physical_inputs'][mutation]['zones'][0]['hours'][744]['heating_setpoint_c']+=.1
    elif mutation=='native':p['thermal_results']['original']['hourly'][0]['zones']['Z1']['power_w']+=1.
    elif mutation=='component':p['emission']['by_zone']['Z1']['totals']['required_emission_input_kwh']+=1.
    else:p['binding']['native_M2_calls']=1
    with pytest.raises(ValueError):network.service_input(p['thermal_results']['original'],c,p)


def test_real_service_book_consumes_each_emitter_input_once_before_distribution_and_generation(completed):
    doc,c,_,pair=completed;services=compile_project(doc,c)['services']
    for z in services['zones'].values():
        z['lighting_kwh']=[0.]*8760;z['reference_lighting_kwh']=[0.]*8760
    result=penb_systems.calculate(pair['thermal_results']['original'],services,c,heating_emission=pair)
    emitter=(.225*(1+.4/21)+.165*(1+.2/18))*8760
    assert result['end_uses']['heating']==pytest.approx(emitter/.8/.9,abs=1e-7)
    assert result['carriers']['gas']==pytest.approx(emitter/.8/.9,abs=1e-7)
    assert result['heating_emission_audit']['totals']['original_M2_output_kwh']==pytest.approx(.360*8760,abs=1e-7)
    assert result['hourly'][0]['heating_adjusted_M2_output_kwh']==pytest.approx(.390,abs=1e-10)


def test_main_compiler_binds_each_finite_emitter_and_stored_group_has_new_field():
    from backend.penb_workflow import OWNERS
    from backend.penb_assessment_models import Assessment
    doc,c=source_configuration();before=c.model_dump_json()
    compiled=compile_project(doc,c)
    assert {z.id:z.heating_capacity_w for z in compiled['actual'].zones}==dict(Z1=10000.,Z2=10000.)
    assert OWNERS['heating_emissions_by_zone']=='heating'
    assert Assessment.model_validate(c.model_dump(mode='json')).heating_emissions_by_zone==c.heating_emissions_by_zone
    assert c.model_dump_json()==before


def test_annual_dispatch_cannot_bypass_zone_emitters_when_active_ahu_is_selected():
    from backend import penb_pipeline_calculation
    from test_penb_detailed_ahu_main import context as detailed_ahu_context

    _, configuration = source_configuration()
    _, compiled, active = detailed_ahu_context()
    with pytest.raises(ValueError, match='Hodinové sdílení EN 15316-2 s aktivní VZT'):
        penb_pipeline_calculation.calculate(compiled, configuration, active_systems=active)


def test_active_register_and_zonal_emitters_share_one_hourly_source_through_module6():
    from backend import penb_pipeline_calculation, penb_reference_calculation, penb_recovery_binding
    from backend.penb_document import DocumentData
    from test_penb_active_ahu_annual import basis
    from test_penb_reference_hvac import active_profiles

    doc, cfg = source_configuration()
    cfg.zones['Z1'].mechanical_ventilation = True
    cfg.zones['Z1'].fan_count = 2
    cfg.heating.auxiliary_active_w = 12.
    cfg.heating.recoverable_distribution_fraction = .1
    for emission in cfg.heating_emissions_by_zone.values():
        emission.corrections.embedded_k = 0.
    cfg.requirement_reference_regime = 'nzeb_2022'
    cfg.energy_reference_area_m2 = 40.
    cfg.document_data = DocumentData(source_basis=basis('source boundary'), municipality='Test',
        municipality_part='', street='', house_number='1', cadastral_territory='Test', parcel_numbers=['1'],
        predominant_use='Residential', construction_period='Test', building_heritage_protected=False,
        territory_heritage_protected=False, building_description='Two zones, one AHU heater and boiler',
        external_conditioned_volume_m3=108., zone_reference_areas_m2={'Z1':20., 'Z2':20.},
        part_of_project_documentation=False)
    compiled = compile_project(doc, cfg)
    refs = penb_reference_calculation.build_references(compiled, cfg, requirement_regime='nzeb_2022')
    active = active_profiles(cfg, compiled, {})
    active.ahu['actual'].zones[0].supply_target_temperature_c = [17.] * 8760
    active.ahu['actual'].zones[0].sensible_recovery_efficiency = 0.
    active.coil_supplies['actual'][0].heating_distribution_efficiency = .95

    result = penb_pipeline_calculation.calculate(compiled, cfg, active_systems=active, prepared_references=refs)
    case = result['cases']['actual']
    book = case['systems']
    pair = case['heating_emission_pair']
    loads = pair['thermal_results']['adjusted']['hourly']
    outdoor = compiled['actual'].zones[0].hours[744:]
    flows = compiled['pipeline_active_original_services']['zones']['Z1']['mechanical_flow_m3_h']
    zone = case['physical_input'].zones[0]
    attained = zone.active_ahu_supply
    assert len(book['hourly']) == 8760
    simultaneous_hours = 0
    fuel_total = 0.
    room_forcing_total = 0.
    for i, row in enumerate(book['hourly']):
        outside = outdoor[i].temperature_c
        coil = flows[i] * 1.204 * .000279 * max(0., 17. - outside)
        if flows[i]:
            assert attained.supply_temperature_c[i] == pytest.approx(max(17., outside), abs=1e-7)
        room_forcing_total += flows[i] * zone.air_capacity_wh_m3k * (attained.supply_temperature_c[i] - outside) / 1000.
        room = sum(max(0., r['power_w']) for r in case['thermal']['hourly'][i]['zones'].values()) / 1000.
        emitter = sum(max(0., zone['power_w']) for zone in loads[i]['zones'].values()) / 1000.
        source = emitter / .8 + coil / .95
        fuel = source / .9
        simultaneous_hours += coil > 0. and room > 0.
        fuel_total += fuel
        assert row['heating_ahu_coil_output_kwh'] == pytest.approx(coil, abs=1e-10)
        assert row['heating_room_need_kwh'] == pytest.approx(room, abs=1e-10)
        assert row['heating_room_emission_input_kwh'] == pytest.approx(emitter, abs=1e-10)
        assert row['heating_shared_generator_output_kwh'] == pytest.approx(source, abs=1e-10)
        assert row['heating_shared_generator_input_kwh'] == pytest.approx(fuel, abs=1e-10)
        assert row['heating_kwh'] == pytest.approx(fuel + (.012 if source > 1e-9 else 0.), abs=1e-10)
        for zid in cfg.zones:
            zone_emitter = pair['emission']['by_zone'][zid]['hourly'][i]['required_emission_input_kwh']
            assert book['recoverable_zone_kwh'][zid][i] == pytest.approx(zone_emitter * (.8**-1 - 1) * .1)
    assert simultaneous_hours > 100
    assert case['thermal']['active_ahu_supply_audit']['Z1']['signed_supply_forcing_kwh'] == pytest.approx(room_forcing_total)
    assert book['carriers']['gas'] == pytest.approx(fuel_total)
    assert book['shared_heating_plant']['generator_input_kwh'] == pytest.approx(fuel_total)
    assert penb_recovery_binding.evaluate(cfg, compiled, case)['verified']
    indicators = result['indicators']['actual']
    assert indicators['heating']['actual'] == pytest.approx(math.fsum(row['heating_kwh'] for row in book['hourly']) / 40.)
    assert indicators['delivered']['actual'] == pytest.approx(math.fsum(row['delivered_kwh'] for row in book['hourly']) / 40.)
    from backend.penb_systems import CZ_NREN
    primary = math.fsum(value * CZ_NREN[carrier] for carrier, value in book['carriers'].items())
    assert indicators['nonrenewable_primary']['actual'] == pytest.approx(primary / 40.)
    for key, indicator in (('reference', indicators), ('reference_requirement', result['requirement_indicators'])):
        reference_book = result['cases'][key]['systems']
        assert 'heating_emission_audit' not in reference_book
        assert indicator['delivered']['reference'] == pytest.approx(reference_book['annual_delivered_kwh'] / 40.)


@pytest.mark.parametrize('bad',['missing_zone','wrong_zone','eta','single','period','fraction'])
def test_inconsistent_source_inventory_fails_before_any_native_solve(monkeypatch,bad):
    _,c=source_configuration()
    if bad=='missing_zone':c.heating_emissions_by_zone.pop('Z2')
    elif bad=='wrong_zone':c.heating_emissions_by_zone['Z2'].zone_id='Z1'
    elif bad=='eta':c.heating.emission_efficiency=.88
    elif bad=='single':c.heating_emission=single_configuration().heating_emission
    elif bad=='period':c.heating_emissions_by_zone['Z2'].method=single.PERIOD_METHOD
    else:c.zones['Z2'].heating_convective_fraction=.4
    monkeypatch.setattr(m2,'calculate',lambda *a,**kw:pytest.fail('Invalid input must precede M2 work'))
    with pytest.raises(ValueError):network.calculate(physical(),c)


def test_prescribed_reference_does_not_inherit_actual_network_corrections():
    _,c=source_configuration();sentinel={'thermal':{},'systems':{}}
    out=network.coupled_systems(None,None,c,is_reference=True,reference_purpose='classification',
        legacy_calculator=lambda *a,**kw:sentinel,recoverable_case=None,recovery_audit=None)
    assert out is sentinel
    assert out['heating_emission_reference_policy']['prescribed_emission_efficiency']==.88
    assert not out['heating_emission_reference_policy']['actual_corrections_applied']


def test_zero_heating_in_warm_hours_does_not_create_false_embedded_singularity():
    _,c=source_configuration();case=physical().model_copy(deep=True)
    for z in case.zones:
        for h in z.hours:h.temperature_c=30.
    pair=network.calculate(case,c)
    assert pair['emission']['totals']['required_emission_input_kwh']==0.
    assert pair['emission']['totals']['embedded_loss_kwh']==0.
    # No cooling or outdoor-temperature clipping was introduced to get zero.
    assert all(h['temperature_c']==30. for z in pair['physical_inputs']['adjusted']['zones'] for h in z['hours'])


def test_production_fixed_point_keeps_original_need_and_uses_real_shared_service_book(completed):
    from backend import penb_assessment_calc as main
    doc,c,case,_=completed;services=compile_project(doc,c)['services']
    for z in services['zones'].values():
        z['lighting_kwh']=[0.]*8760;z['reference_lighting_kwh']=[0.]*8760
    result=main.coupled_systems(case,services,c)
    emitter=(.225*(1+.4/21)+.165*(1+.2/18))*8760
    assert result['recoverable_loss_iterations']==1
    assert result['thermal']['annual_heating_need_kwh']==pytest.approx(.360*8760,abs=1e-7)
    assert result['systems']['end_uses']['heating']==pytest.approx(emitter/.8/.9,abs=1e-7)
    assert result['heating_emission_audit']['full_network_retained']
