"""Independent annual room balance for active ventilation precooling."""

from copy import deepcopy

import pytest

from backend import epb_building, penb_active_composition as composition, penb_active_coupling as coupling
from backend import penb_active_systems, penb_section_e_outdoor_air
from test_penb_active_combinations import source


@pytest.fixture(scope='module')
def installed():
    cfg,compiled,active = source(dhw=False)
    base = compiled['actual']
    services = compiled['services']
    zone = base.zones[0]
    zone.cooling_capacity_w = 10000.
    zone.initial_temperature_c = 26.
    zone.thermal_bridges_w_k = 5.
    for i,hour in enumerate(zone.hours):
        hour.temperature_c = (10.,10.,30.,30.)[i%4]
        hour.cooling_enabled = True
        hour.internal_gains_w = 600.
    raw = active.model_dump(mode='json')
    profile = raw['ahu']['actual']
    profile['physical_input_sha256'] = composition.physical_sha(base)
    profile['zones'][0]['supply_target_temperature_c'] = [10.,24.,24.,24.]*2190
    active = penb_active_systems.ActiveSystems.model_validate(raw)
    actual = coupling.coupled_systems(base,services,cfg,active_systems=active,compiled=compiled)
    return cfg,services,active,actual


def test_active_unit_is_repredicted_and_used_heater_excluded_from_precooling(installed):
    from backend import penb_assessment_pdf as pdf, penb_section_e_acceptance as acceptance

    cfg,services,active,actual = installed
    original = actual['physical_input'].model_dump_json()
    source_book = penb_active_systems.digest(active.model_dump(mode='json'))
    report = penb_section_e_outdoor_air.calculate(actual,services,include_envelope=True,
        active_source=(cfg,active),cooling_reference_area_m2=50.)

    # Independent room circuit at 26 °C. The 100 m³/h air stream has
    # H=34 W/K and recovery gives supply 18, 18, 28, 28 °C before the heater.
    # The second hour is heated to 24 °C and is therefore kept in all cases.
    # Separate infiltration has H=3.4 W/K and is removable in both cold hours.
    # The 5 W/K exterior bridge loses 80 W in the cold and gains 20 W in the warm hours.
    def year(phases):
        return sum(phases)*2.190
    expected = year((193.6,397.6,701.6,701.6))
    assert report['actual_cooling_need_kwh'] == pytest.approx(expected)
    assert report['selected_hours'] == {'Z1':{'ventilation':2190,'infiltration':4380}}
    assert report['scenarios']['without_ventilation']['cooling_need_kwh'] == pytest.approx(
        year((465.6,397.6,701.6,701.6)))
    assert report['scenarios']['without_infiltration']['cooling_need_kwh'] == pytest.approx(
        year((248.,452.,701.6,701.6)))
    assert report['scenarios']['without_both']['cooling_need_kwh'] == pytest.approx(
        year((520.,452.,701.6,701.6)))
    assert report['effects_kwh'] == pytest.approx(dict(ventilation=272*2.19,infiltration=108.8*2.19,
        combined=380.8*2.19))
    assert report['envelope_after_removing_outdoor_air']
    assert report['envelope']['effect_kwh'] == pytest.approx(160*2.19)
    assert report['envelope']['selected_hours_by_bridge'] == {'zone':{'Z1':4380},'operative':{}}
    assert report['gains']['precooling_kwh'] == pytest.approx(540.8*2.19)
    assert report['gains']['total_gains_kwh'] == pytest.approx(year((600.,532.,701.6,701.6)))
    assert report['gains']['actual_cooling_need_kwh_m2'] == pytest.approx(expected/50.)
    # With all internal and solar gains removed, the served heater maintains
    # the 24 °C minimum supply in phase two. Solve the scalar free balance
    # for each step and clip air to the same 20–26 °C setpoints.
    air_capacity = 40*10000/3600
    previous = 26.
    other = 0.
    for hour in range(9504):
        phase = hour%4
        outdoor = (10.,10.,30.,30.)[phase]
        g_out = 8.4 if phase>=2 else 0.
        g_air = 0. if phase==0 else 34.
        rhs = air_capacity*previous+g_out*outdoor
        free = (rhs+.5*g_air*outdoor)/(air_capacity+g_out+.5*g_air)
        if .5*(free+outdoor)<24. and phase:
            free = (rhs+g_air*24.)/(air_capacity+g_out+g_air)
        demand = max(0.,rhs+g_air*(max(24.,.5*(26.+outdoor))-26.)-(air_capacity+g_out)*26.)
        if hour>=744:
            other += demand/1000
        previous = min(26.,max(20.,free))
    assert report['gains']['gains_kwh'] == pytest.approx(dict(
        internal=report['gains']['total_gains_kwh']-other,transmitted_solar=0.,other=other))
    rows = pdf._section_e_outdoor_air_rows(report,float)
    assert rows[-1][0] == 'Celkem'
    assert rows[-1][1] == pytest.approx(report['gains']['precooling_kwh']/1000)
    assert any('Chlad z chladicího registru' in note for note in pdf._section_e_precooling_notes(report))
    assert report['fresh_active_supply_in_each_variant']
    assert not report['counts_as_complete_cooling_balance']
    acceptance.verify_cooling_balance(actual,report,50.)
    damaged = deepcopy(report)
    damaged['actual_separate_ahu_coil_cooling_kwh']['cooling'] += 10.
    with pytest.raises(ValueError,match='chladiče VZT'):
        acceptance.verify_cooling_balance(actual,damaged,50.)
    assert actual['physical_input'].model_dump_json()==original
    assert penb_active_systems.digest(active.model_dump(mode='json'))==source_book


def test_changed_hourly_active_coil_ledger_cannot_authorize_a_new_cut(installed):
    cfg,services,active,actual = installed
    damaged = dict(actual,applied_ahu_result=deepcopy(actual['applied_ahu_result']))
    damaged['applied_ahu_result']['zones']['Z1']['hourly'][0]['served_heating_kwh']=0.01
    with pytest.raises(ValueError,match='fyzický přívod neodpovídá'):
        penb_section_e_outdoor_air.calculate(damaged,services,active_source=(cfg,active))


def test_ahu_rejects_a_result_computed_with_a_different_envelope_cut(installed):
    cfg,services,active,actual = installed
    physical = actual['physical_input']
    cuts = dict(exterior_bridge_cuts={'zone':{'Z1':[True,False]*4380}})
    thermal = epb_building.calculate(physical,include_hourly=True,**cuts)
    different = dict(exterior_bridge_cuts={'zone':{'Z1':[False,True]*4380}})
    with pytest.raises(ValueError,match='different thermal cut receipt'):
        composition.predict_ahu(active,cfg,services,physical,thermal,'actual',reporting_thermal_cuts=different)


def test_missing_fixed_point_is_reported_without_reusing_the_installed_supply(installed,monkeypatch):
    from backend import penb_active_variants

    cfg,services,active,actual = installed
    def fail(*args,**kwargs):
        raise penb_active_variants.CounterfactualConvergenceError
    monkeypatch.setattr(penb_active_variants,'thermal_counterfactual',fail)
    result = penb_section_e_outdoor_air.calculate(actual,services,active_source=(cfg,active))
    assert 'ustáleného hodinového přívodu' in result['air_unavailable_reason']
    assert 'effects_kwh' not in result


def test_measured_cold_supply_from_cooling_coil_is_not_free_cooling(installed):
    from backend import penb_section_e_active_air as active_air
    from test_penb_active_ahu_annual import coil

    cfg,services,active,actual = installed
    original = actual['active_normalized_base']
    raw = active.ahu['actual'].model_dump(mode='json')
    raw['zones'][0]['supply_target_temperature_c'] = [15.,24.,28.,28.]*2190
    raw['zones'][0]['cooling_coil'] = coil(minimum_fluid_inlet_c=[4.]*8760).model_dump(mode='json')
    profile = active_air.penb_active_ahu_annual.AnnualAHU.model_validate(raw)
    design = active.model_copy(update={'ahu':{'actual':profile}})
    unconstrained = epb_building.calculate(original,include_hourly=True)
    delivered = composition.predict_ahu(design,cfg,services,original,unconstrained,'actual')
    physical = composition.physical_with_ports(original,delivered,{'Z1':[0.]*8760},cfg)
    thermal = epb_building.calculate(physical,include_hourly=True)
    # The 600 W room gain holds the air at 26 °C even with the chiller.
    assert all(row['zones']['Z1']['air_temperature_c']==pytest.approx(26.) for row in thermal['hourly'])
    fresh = composition.predict_ahu(design,cfg,services,physical,thermal,'actual')
    physical = composition.physical_with_ports(original,fresh,{'Z1':[0.]*8760},cfg)
    thermal = epb_building.calculate(physical,include_hourly=True)
    selected = active_air._selected_streams(physical,thermal,fresh,profile,services)
    first = fresh['zones']['Z1']['hourly'][0]
    assert first['supply_temperature_c'] < first['before_coils_temperature_c'] < 26.
    assert first['served_cooling_kwh'] > 0.
    assert active_air._coil_cooling(fresh)['cooling']>0.
    assert selected['Z1']['ventilation'][0] is False
    assert selected['Z1']['infiltration'][0] is True


def _cool_room(zone):
    zone.cooling_capacity_w = 10000.
    zone.cooling_convective_fraction = 1.
    zone.initial_temperature_c = 26.
    zone.thermal_bridges_w_k = 5.
    for hour in zone.hours:
        hour.cooling_enabled = True
        hour.cooling_setpoint_c = 26.
        hour.internal_gains_w = 600.


def test_recirculated_precooling_cuts_only_its_fresh_sensible_share():
    from backend import penb_active_ahu_annual,penb_section_e_active_air,penb_section_e_acceptance
    from test_penb_active_recirculation_main import source as recirculation_source

    cfg,compiled,active = source(dhw=False)
    base,services = compiled['actual'],compiled['services']
    _cool_room(base.zones[0])
    services['zones']['Z1']['mechanical_flow_m3_h'] = [10.]*8760
    services['zones']['Z1']['outdoor_flow_m3_h'] = [10.]*8760
    for hour in base.zones[0].hours:
        hour.airflow_m3_h = 20.
    _,template,_ = recirculation_source()
    raw = active.ahu['actual'].model_dump(mode='json')
    group = template.central_groups[0].model_dump(mode='json')
    group.update(room_ids=['Z1'],equipment_owner_room_id='Z1',humidity_control='intersection_of_served_room_supply_limits',
        critical_room_id=None)
    group['recirculation'].update(recirculation_control='FIX',nominal_supply_flow_m3_h=40.,
        actual_supply_flow_by_zone={'Z1':[40.]*8760},design_required_outdoor_flow_by_zone={'Z1':10.})
    raw.update(central_groups=[group],moisture_network=template.moisture_network.model_dump(mode='json'),
        physical_input_sha256=composition.physical_sha(base),services_sha256=penb_active_systems.digest(services))
    raw['zones'][0].update(flow_scope=template.zones[0].flow_scope,supply_target_temperature_c=[20.]*8760,
        heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None)
    active = active.model_copy(update={'ahu':{'actual':penb_active_ahu_annual.AnnualAHU.model_validate(raw)}})
    compiled.update(pipeline_active_systems=active.model_dump(mode='json'),
        pipeline_active_original_services=deepcopy(services))
    actual = coupling.coupled_systems(base,services,cfg,active_systems=active,compiled=compiled)
    report = penb_section_e_outdoor_air.calculate(actual,services,active_source=(cfg,active),
        include_envelope=True,cooling_reference_area_m2=50.)
    assert report['method']==penb_section_e_active_air.SENSIBLE_METHOD
    assert report['selected_hours']=={'Z1':{'ventilation':8760,'infiltration':8760}}
    # At fixed room air26 °C the fresh air recovers half of its 16K difference
    # and is then mixed with three parts return air. The room sees 24 °C.
    # The native supply term for the retained return air still removes20.4 W.
    vent = 10*.34*(26.-24.)
    recirculated = 30*.34*(26.-24.)
    infiltration = 10*.34*(26.-10.)
    bridge = 5*(26.-10.)
    assert report['actual_cooling_need_kwh']==pytest.approx((600.-vent-recirculated-infiltration-bridge)*8.760)
    assert report['effects_kwh']==pytest.approx(dict(ventilation=vent*8.760,infiltration=infiltration*8.760,
        combined=(vent+infiltration)*8.760))
    assert report['envelope']['effect_kwh']==pytest.approx(bridge*8.760)
    penb_section_e_acceptance.verify_cooling_balance(actual,report,50.)


@pytest.mark.parametrize('engine',['simultaneous_research','annex_d_previous_surface'])
def test_detailed_precooling_keeps_the_infiltration_mass(engine):
    from backend import penb_detailed_ahu_models,penb_section_e_active_air
    from test_penb_detailed_ahu_core import source as detailed_source
    from test_epb_building import analytic_case

    cfg,_,_ = source(dhw=False)
    base,profile,services = detailed_source()
    for zone in base.zones:
        _cool_room(zone)
    partition = analytic_case().partitions[0]
    base.partitions = [partition,partition.model_copy(update={'id':'wall-2','zone_a':'Z2','zone_b':'Z3'})]
    base.partition_coupling = engine
    raw = profile.model_dump(mode='json')
    raw['physical_input_sha256'] = composition.physical_sha(base)
    raw['devices'][0].update(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None,
        supply_target_temperature_c=[10.]*8760)
    active = penb_active_systems.ActiveSystems(method=penb_active_systems.METHOD,
        ahu={'actual':penb_detailed_ahu_models.AnnualDetailedAHU.model_validate(raw)})
    book = composition.predict_ahu(active,cfg,services,base,epb_building.calculate(base,include_hourly=True),'actual')
    physical = composition.physical_with_ports(base,book,{z.id:[0.]*8760 for z in base.zones},cfg)
    thermal = epb_building.calculate(physical,include_hourly=True)
    assert all(abs(h['zones']['Z1']['air_temperature_c']-26.)<1e-7 for h in thermal['hourly'])
    selections = penb_section_e_active_air._advanced_streams(physical,thermal,book,active.ahu['actual'],services,{'Z1'})
    assert all(selections['Z1']['ventilation']) and all(selections['Z1']['infiltration'])
    cuts = penb_section_e_active_air._sensible_cuts(selections,('ventilation','infiltration'))
    result,_ = penb_section_e_active_air._sensible_variant(physical,active,cfg,services,book,cuts)
    # Z1 receives10 m³/h at10 °C and extracts20 m³/h. In this windless case
    # the 10 m³/h deficit must enter through the pressure paths.
    flow = 10.
    delta = 26.-10.
    expected = (flow*.34+flow*1.204*.279)*delta*8.760
    assert result['annual_cooling_need_kwh']-thermal['annual_cooling_need_kwh']==pytest.approx(expected)
    pressure = result['pressure_airflow_audit']['thermal_intervention']['Z1']
    assert pressure['incoming_mass_kg']==pytest.approx(flow*1.204*8760)
    applied = result['active_counterfactual_witness']['applied_ahu_result']
    assert applied['flow_recipe_sha256']==book['flow_recipe_sha256']
    assert applied['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-10


def test_mixed_detailed_precooling_separates_units_and_natural_ventilation():
    from backend import penb_detailed_ahu_models,penb_section_e_acceptance
    from test_penb_detailed_ahu_core import source as detailed_source
    from test_epb_building import analytic_case

    cfg,_,_ = source(dhw=False)
    base,profile,services = detailed_source()
    raw = profile.model_dump(mode='json')
    u1 = raw['devices'][0]
    u2 = deepcopy(u1)
    u1.update(heating_coil=None,heating_coil_position=None,heating_coil_position_basis=None,
        supply_target_temperature_c=[10.]*8760)
    u2.update(physical_device_id='U2',equipment_owner_room_id='Z2',supply_target_temperature_c=[60.]*8760)
    u2['heating_coil']['maximum_fluid_inlet_c'] = [80.]*8760
    u2['source']['zone_id'] = 'Z2'
    network = u2['network']
    network.update(physical_network_id='NET-U2',actual_supply_duct_inlet_m3_h=[23.5]*8760,
        actual_extract_duct_outlet_m3_h=[24.]*8760)
    for terminal in network['terminals']:
        terminal['physical_terminal_id'] += '-U2'
        for key in ('requested_supply_flow_m3_h','requested_extract_M5_signed_m3_h'):
            terminal[key] = [v/2 for v in terminal[key]]
        for path in terminal['supply_leak_locations']+terminal['extract_leak_locations']:
            path['leakage_path_id'] += '-U2'
    raw['devices'].append(u2)
    raw['zones'][0].update(balanced_outdoor_background_m3_h=[5.]*8760,
        additional_balanced_natural_ventilation=dict(source_basis=raw['zones'][0]['background_flow_basis'],
            flow_m3_h=[5.]*8760))
    raw['zones'].append(dict(deepcopy(raw['zones'][2]),zone_id='Z4',balanced_outdoor_background_m3_h=[3.]*8760))
    base.zones.append(base.zones[2].model_copy(deep=True,update={'id':'Z4'}))
    partition = analytic_case().partitions[0]
    base.partitions = [partition,*[partition.model_copy(update={
        'id':f'wall-{i}','zone_a':f'Z{i}','zone_b':f'Z{i+1}'}) for i in (2,3)]]
    for zid in ('Z1','Z2'):
        service = services['zones'][zid]
        for key in ('mechanical_flow_m3_h','outdoor_flow_m3_h'):
            service[key] = [1.5*q for q in service[key]]
    services['zones']['Z4'] = dict(deepcopy(services['zones']['Z3']),outdoor_flow_m3_h=[3.]*8760)
    for zone,room in zip(base.zones,raw['zones'],strict=True):
        _cool_room(zone)
        for surface in zone.surfaces:
            surface.id = f'{zone.id}-{surface.id}'
        for h in zone.hours:
            h.airflow_m3_h = services['zones'][zone.id]['mechanical_flow_m3_h'][0]+room['balanced_outdoor_background_m3_h'][0]
    raw.update(physical_input_sha256=composition.physical_sha(base),services_sha256=penb_active_systems.digest(services))
    active = penb_active_systems.ActiveSystems(method=penb_active_systems.METHOD,
        ahu={'actual':penb_detailed_ahu_models.AnnualDetailedAHU.model_validate(raw)})
    book = composition.predict_ahu(active,cfg,services,base,epb_building.calculate(base,include_hourly=True),'actual')
    physical = composition.physical_with_ports(base,book,{z.id:[0.]*8760 for z in base.zones},cfg)
    thermal = epb_building.calculate(physical,include_hourly=True)
    actual = dict(physical_input=physical,thermal=thermal,applied_ahu_result=book)
    assert physical.zones[0].active_ahu_supply.supply_temperature_c[0]>26.
    assert physical.zones[3].active_ahu_supply is None
    report = penb_section_e_outdoor_air.calculate(actual,services,active_source=(cfg,active),
        include_envelope=True,cooling_reference_area_m2=50.)
    # Only U1 carries free cooling. Its flows are10,30,1 and0 m³/h.
    # Independent natural flows are5,0,5 and3. U2 heats every hour.
    vent = (10.+30.+1.+5.+5.+3.)*.34*16.*8.760
    pressure = 15.*1.204*.279*16.*8.760
    assert report['effects_kwh']==pytest.approx(dict(ventilation=vent,infiltration=pressure,combined=vent+pressure))
    assert report['detailed_ventilation_selected_hours']['Z1']==dict(natural=8760,units={'U1':8760,'U2':0})
    assert report['detailed_ventilation_selected_hours']['Z4']==dict(natural=8760,units={})
    assert report['envelope']['effect_kwh']==pytest.approx(4*5.*16.*8.760)
    assert report['actual_separate_ahu_coil_cooling_kwh']==dict(cooling=0.,humidity=0.)
    penb_section_e_acceptance.verify_cooling_balance(actual,report,50.)
