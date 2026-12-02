"""Reference annual-H convention: keep q physical, recover only eligible q.

Synthetic analytic precision bounds are algebraic checks, not normative or
vendor acceptance tolerances. No native output is an input to these tests.
"""
import pytest
from backend import epb_building as b, penb_reference_ventilation as rv
from test_epb_building import analytic_case, BASIS


def reference_case(*, eta=.3, basis='previous_hour_air', coupling='simultaneous_research', cooling=False):
    raw=analytic_case(wall_capacity=10000).model_dump(mode='json')
    raw['partition_coupling']=coupling
    for z in raw['zones']:
        z['cooling_capacity_w']=10000 if cooling else 0
        z['reference_ventilation_recovery']=dict(source_basis=BASIS,calculation_regime='annual_heating_only',
            sensible_efficiency=eta,extract_temperature_basis=basis)
        for h in z['hours']:
            h['cooling_enabled']=cooling
            h['reference_ventilation_airflow_m3_h']=h['airflow_m3_h']*.8
    return b.Building.model_validate(raw)


@pytest.mark.parametrize('basis',['current_air','previous_hour_air'])
@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_eta_zero_is_identical_including_actual_heating_free_and_cooling(basis,coupling):
    case=reference_case(eta=0,basis=basis,coupling=coupling,cooling=True)
    for z in case.zones:
        for n,h in enumerate(z.hours):
            h.temperature_c=[0,23,40][(n//48)%3]
    baseline=case.model_copy(deep=True)
    for z in baseline.zones:
        z.reference_ventilation_recovery=None
        for h in z.hours:h.reference_ventilation_airflow_m3_h=0
    expected=b.calculate(baseline,include_hourly=True); result=b.calculate(case,include_hourly=True)
    assert result['hourly']==expected['hourly']
    assert result['annual_balance']==expected['annual_balance']
    modes={mode:sum(m['modes'][mode]['hours']for rows in result['monthly_zone_balance']['zones'].values()for m in rows)for mode in ['heating','free','cooling']}
    assert all(modes.values()),modes


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_current_air_equation_recovers_eligible_ventilation_once_and_excludes_infiltration(coupling):
    case=reference_case(basis='current_air',coupling=coupling)
    physical=[[h.airflow_m3_h for h in z.hours]for z in case.zones]
    expected=case.model_copy(deep=True)
    for z in expected.zones:
        z.reference_ventilation_recovery=None
        for h in z.hours:
            h.airflow_m3_h-=.3*h.reference_ventilation_airflow_m3_h
            h.reference_ventilation_airflow_m3_h=0
    e=b.calculate(expected,include_hourly=True); r=b.calculate(case,include_hourly=True)
    assert r['annual_heating_need_kwh']==pytest.approx(e['annual_heating_need_kwh'],abs=1e-8)
    for actual,want in zip(r['hourly'],e['hourly']):
        for zid in actual['zones']:
            assert actual['zones'][zid]['power_w']==pytest.approx(want['zones'][zid]['power_w'],abs=1e-7)
    assert physical==[[h.airflow_m3_h for h in z.hours]for z in case.zones]
    assert not r['heat_recovery_audit']
    for z in case.zones:
        audit=r['reference_ventilation_recovery_audit'][z.id]
        assert audit['eligible_annual_volume_m3']==pytest.approx(sum(h.reference_ventilation_airflow_m3_h for h in z.hours[744:]))
        assert not audit['physical_airflow_changed'] and not audit['mechanical_equipment_implied']
        assert not audit['infiltration_recovered'] and not audit['hourly_heating_power_gate']
    assert r['maximum_whole_zone_balance_error_w']<1e-6


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_previous_own_air_matches_independent_causal_air_balance_in_free_hours(coupling):
    raw=reference_case(coupling=coupling).model_dump(mode='json')
    raw['zones']=raw['zones'][:1];raw['partitions']=[]
    raw['zones'][0]['surfaces']=[dict(id='massless-adiabatic',kind='opaque',boundary='adiabatic',
        area_m2=10,resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',
        hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=0,hre_w_m2k=0,
        solar_absorptance=0,window_solar_transmittance=0,sky_view=0,solar_plane='dummy')]
    case=b.Building.model_validate(raw)
    for z in case.zones:
        z.heating_capacity_w=0
        for n,h in enumerate(z.hours):
            h.temperature_c=10 if n<744 else (0 if n%2 else 15)
            h.internal_gains_w=0
    # One zone, no boundary conduction or surface storage. Air C=200kJ/K,
    # total ventilation H=10W/K, eligible H=8W/K, eta=.3, unrecovered H=7.6.
    result=b.calculate(case,include_hourly=True)
    t=20.;c=20*10000/3600
    for n,h in enumerate(case.zones[0].hours):
        t=((c+8*.3)*t+(10-8*.3)*h.temperature_c)/(c+10)
        if n>=744:
            for zone in result['hourly'][n-744]['zones'].values():
                assert zone['air_temperature_c']==pytest.approx(t,abs=1e-8)
                assert zone['power_w']==0
    assert result['reference_ventilation_recovery_audit']['Z1']['recovered_heat_kwh']!=0
    assert result['maximum_whole_zone_balance_error_w']<1e-7


def test_only_nonzero_reference_annual_H_blocks_cooling_even_in_another_zone():
    with pytest.raises(ValueError,match='samostatný roční H'):
        reference_case(cooling=True)
    case=reference_case()
    case.zones[1].reference_ventilation_recovery=None
    for h in case.zones[1].hours:h.reference_ventilation_airflow_m3_h=0;h.cooling_enabled=True
    case.zones[1].cooling_capacity_w=10000
    with pytest.raises(ValueError,match='samostatný roční H'):b.calculate(case)


def test_eligible_stream_and_double_recovery_require_explicit_safe_contract():
    case=reference_case();raw=case.model_dump(mode='json')
    raw['zones'][0]['hours'][0]['reference_ventilation_airflow_m3_h']+=1000
    with pytest.raises(ValueError,match='část fyzického'):b.Building.model_validate(raw)
    raw=case.model_dump(mode='json');raw['zones'][0]['reference_ventilation_recovery']=None
    with pytest.raises(ValueError,match='výslovnou annual-H'):b.Building.model_validate(raw)
    raw=case.model_dump(mode='json');raw['zones'][0]['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=.8,extract_temperature_basis='current_air')
    with pytest.raises(ValueError,match='zdvojit'):b.Building.model_validate(raw)


@pytest.mark.parametrize('residential',[False,True])
@pytest.mark.parametrize('mechanical',[False,True])
def test_reference_compiler_preserves_physical_ventilation_and_infiltration_without_double_recovery(residential,mechanical):
    from test_penb_surface_assignments import fixture
    from backend.penb_project_adapter import compile_project
    from backend.penb_reference_calculation import build_reference
    doc,cfg=fixture()
    for use in cfg.zones.values():
        use.residential=residential;use.mechanical_ventilation=mechanical
        use.heat_recovery_efficiency=.85;use.infiltration_air_changes=.1
    compiled=compile_project(doc,cfg);before=compiled['actual'].model_dump_json()
    result=build_reference(compiled,cfg)
    assert compiled['actual'].model_dump_json()==before
    for z in result['case'].zones:
        service=compiled['services']['zones'][z.id]
        if mechanical:
            assert z.reference_ventilation_recovery.sensible_efficiency==(0 if residential else .3)
            assert z.reference_ventilation_recovery.extract_temperature_basis=='previous_hour_air'
        else:
            assert z.reference_ventilation_recovery is None
            assert result['audit']['reference_ventilation_recovery_audit'][z.id]['outdoor_supply_temperature']
        assert z.ventilation_heat_recovery is None
        for n,h in enumerate(z.hours):
            i=(n-744)%8760
            assert h.airflow_m3_h==service['outdoor_flow_m3_h'][i]+service['infiltration_flow_m3_h']
            assert h.reference_ventilation_airflow_m3_h==service['mechanical_flow_m3_h'][i]
            assert h.mechanical_airflow_m3_h==0
        if not mechanical:assert not any(service['mechanical_flow_m3_h'])
    assert result['audit']['reference_ventilation_recovery_audit']
    assert not result['full_czech_penb_validated'] and not result['can_issue']


def test_reference_extract_basis_is_required_and_not_target_selected():
    with pytest.raises(ValueError,match='extract_temperature_basis'):
        rv.AnnualHeatingReferenceRecovery(source_basis=BASIS,calculation_regime='annual_heating_only',sensible_efficiency=.3)
    assert rv.prescribed_rule(residential=False).extract_temperature_basis=='previous_hour_air'
    assert rv.prescribed_rule(residential=True).sensible_efficiency==0


def current_convention(cfg, purposes=('classification', 'requirement')):
    return dict(method=rv.CURRENT_METHOD, references={purpose: {zid: dict(
        purpose=purpose, zone_id=zid, residential=use.residential,
        source_basis={**BASIS, 'locator':'Authored zone-use source '+zid+'; '+purpose})
        for zid, use in cfg.zones.items()} for purpose in purposes})


def current_fixture(purposes=('classification', 'requirement'), *, mechanical=False):
    from test_penb_surface_assignments import fixture
    from backend.penb_assessment_models import Assessment
    doc, cfg = fixture()
    for use in cfg.zones.values():
        use.residential = False
        use.cooling_enabled = False
        use.mechanical_ventilation = mechanical
        use.heat_recovery_efficiency = .97  # not the regulatory coefficient
    raw = cfg.model_dump(mode='json')
    raw['reference_ventilation_convention'] = current_convention(cfg, purposes)
    return doc, Assessment.model_validate(raw)


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_iterated', 'annex_d_previous_surface'])
def test_current_coefficient_short_three_solver_independent_air_balance(monkeypatch, coupling):
    """Thirteen physical steps, not an annual simulation.

    Keep the validated annual input shape. In tests only, visit one warmup
    step and one step in each reporting month so monthly reducers remain
    defined. Neither solver equations nor temperature/forcing are patched.
    The reported annual totals/8760 metadata are intentionally not assessed.
    """
    from fractions import Fraction as F
    from backend import penb_surface_lag
    real_range = range
    starts = [744]
    for length in [744,672,744,720,744,720,744,744,720,744,720]:
        starts.append(starts[-1]+length)
    steps = [0]+starts
    def short_range(*args):
        return iter(steps) if args == (9504,) else real_range(*args)
    monkeypatch.setattr(b, 'range', short_range, raising=False)
    monkeypatch.setattr(penb_surface_lag, 'range', short_range, raising=False)
    raw = reference_case(basis='current_air', coupling=coupling).model_dump(mode='json')
    raw['zones'] = raw['zones'][:1]
    raw['partitions'] = []
    z = raw['zones'][0]
    z['heating_capacity_w'] = z['cooling_capacity_w'] = 0
    z['reference_ventilation_recovery'] = rv.current_heating_rule(
        rv.ReferenceVentilationZoneFacts(purpose='classification', zone_id='Z1',
            residential=False, source_basis=BASIS)).model_dump(mode='json')
    z['surfaces'] = [dict(id='massless-adiabatic', kind='opaque', boundary='adiabatic',
        area_m2=10,resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',
        hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=0,hre_w_m2k=0,
        solar_absorptance=0,window_solar_transmittance=0,sky_view=0,solar_plane='dummy')]
    for h in z['hours']:
        h.update(heating_enabled=False, cooling_enabled=False)
    # Warmup equilibrium followed by varying heat losses, free cooling and
    # zero eligible flow. Unrecovered air remains in the same physical10W/K.
    vector = [(20,8,0)]+[(to,he,gain) for to,he,gain in
        [(0,8,30),(12,0,0),(30,8,20),(5,4,0)]*3]
    for n,(to,he,gain) in zip(steps,vector):
        z['hours'][n].update(temperature_c=to, reference_ventilation_airflow_m3_h=he/.34,
            internal_gains_w=gain)
    case = b.Building.model_validate(raw)
    physical = [h.airflow_m3_h for h in case.zones[0].hours]
    result = b.calculate(case, include_hourly=True)
    assert len(result['hourly']) == 12
    t = F(20)
    capacity = F(20*10000,3600)
    for i,(to,he,gain) in enumerate(vector):
        conductance = F(10)-F(3,10)*he
        t = (capacity*t+conductance*to+gain)/(capacity+conductance)
        if i:
            row = result['hourly'][i-1]['zones']['Z1']
            assert row['air_temperature_c'] == pytest.approx(float(t),abs=1e-9)
            assert row['power_w'] == 0
    assert physical == [h.airflow_m3_h for h in case.zones[0].hours]
    audit = result['reference_ventilation_recovery_audit']['Z1']
    assert audit['current_H_coefficient_source_reviewed']
    assert 'vendor_method_locator' not in audit
    assert not audit['natural_ventilation_applicability_verified']
    assert not audit['whole_M5_6_accepted'] and not result['can_issue']


def test_current_coefficient_compiler_has_independent_purpose_sources_and_none_is_legacy():
    from backend.penb_project_adapter import compile_project
    from backend.penb_reference_calculation import build_reference
    doc,cfg = current_fixture(mechanical=True)
    compiled = compile_project(doc,cfg)
    before = compiled['actual'].model_dump_json()
    selected = {p:build_reference(compiled,cfg,purpose=p) for p in ['classification','requirement']}
    for p,item in selected.items():
        for z in item['case'].zones:
            model = z.reference_ventilation_recovery
            assert model.extract_temperature_basis == 'current_air' and model.sensible_efficiency == .3
            assert model.coefficient_evidence.purpose == p and model.coefficient_evidence.zone_id == z.id
            assert item['audit']['reference_ventilation_recovery_audit'][z.id]['current_H_coefficient_source_reviewed']
    for a,c in zip(selected['classification']['case'].zones,selected['requirement']['case'].zones):
        assert a.reference_ventilation_recovery.source_basis.sha256 != c.reference_ventilation_recovery.source_basis.sha256
    assert compiled['actual'].model_dump_json() == before
    from backend.penb_assessment_models import Assessment
    raw = cfg.model_dump(mode='json')
    raw.pop('reference_ventilation_convention')
    omitted = Assessment.model_validate(raw)
    explicit = Assessment.model_validate({**raw,'reference_ventilation_convention':None})
    assert omitted.model_dump_json() == explicit.model_dump_json()
    assert 'reference_ventilation_convention' not in explicit.model_dump(mode='json')
    old = build_reference(compiled,explicit)
    for z in old['case'].zones:
        assert z.reference_ventilation_recovery == rv.prescribed_rule(residential=False)
        assert 'coefficient_evidence' not in z.reference_ventilation_recovery.model_dump(mode='json')
        assert 'vendor_method_locator' in old['audit']['reference_ventilation_recovery_audit'][z.id]


def test_current_coefficient_unselected_requirement_remains_independent_legacy():
    from backend.penb_project_adapter import compile_project
    from backend.penb_reference_calculation import build_reference
    doc,cfg = current_fixture(('classification',),mechanical=True)
    r = build_reference(compile_project(doc,cfg),cfg,purpose='requirement')
    assert all(z.reference_ventilation_recovery.coefficient_evidence is None and
        z.reference_ventilation_recovery.extract_temperature_basis == 'previous_hour_air' for z in r['case'].zones)


@pytest.mark.parametrize('residential', [False,True])
def test_current_coefficient_fixed_law_value_and_no_previous_temperature_operand(residential):
    from types import SimpleNamespace
    facts = rv.ReferenceVentilationZoneFacts(purpose='requirement',zone_id='Z',
        residential=residential,source_basis=BASIS)
    model = rv.current_heating_rule(facts)
    zone = SimpleNamespace(reference_ventilation_recovery=model,air_capacity_wh_m3k=.34)
    hour = SimpleNamespace(reference_ventilation_airflow_m3_h=8/.34,temperature_c=0)
    assert model.sensible_efficiency == (0 if residential else .3)
    assert rv.adjustment(zone,hour,-30) == rv.adjustment(zone,hour,80)
    assert rv.adjustment(zone,hour,80) == pytest.approx((0 if residential else 2.4,0))


@pytest.mark.parametrize('error', ['purpose','zone','typology','empty','missing_zone','unknown_method','missing_basis'])
def test_current_coefficient_rejects_invalid_source_bound_configuration(error):
    from backend.penb_assessment_models import Assessment
    _,cfg = current_fixture(('classification',))
    raw = cfg.model_dump(mode='json')
    contract = raw['reference_ventilation_convention']
    rows = contract['references']['classification']
    zid = next(iter(rows))
    if error == 'purpose': rows[zid]['purpose'] = 'requirement'
    elif error == 'zone': rows[zid]['zone_id'] = 'stale-zone'
    elif error == 'typology': rows[zid]['residential'] = True
    elif error == 'empty': contract['references'] = {}
    elif error == 'missing_zone': rows.pop(zid)
    elif error == 'unknown_method': contract['method'] = 'user_accepted'
    elif error == 'missing_basis': rows[zid].pop('source_basis')
    with pytest.raises(ValueError): Assessment.model_validate(raw)


def test_current_coefficient_mutation_and_existing_cooling_directed_guards():
    facts = rv.ReferenceVentilationZoneFacts(purpose='classification',zone_id='Z1',residential=False,source_basis=BASIS)
    model = rv.current_heating_rule(facts)
    for field,value in [('sensible_efficiency',.97),('extract_temperature_basis','previous_hour_air'),
                        ('source_basis',BASIS)]:
        with pytest.raises(ValueError):
            rv.AnnualHeatingReferenceRecovery.model_validate({**model.model_dump(mode='json'),field:value})
    case = reference_case()
    case.zones[0].reference_ventilation_recovery = model
    case.zones[0].cooling_capacity_w = 1
    case.zones[0].hours[0].cooling_enabled = True
    with pytest.raises(ValueError,match='samostatný roční H'): rv.validate_case(case)
    case.zones[0].cooling_capacity_w = 0
    case.directed_airflow = object()  # reach the existing direct-case guard, no solve
    with pytest.raises(ValueError,match='jednosměrný'): rv.validate_case(case)
    case.zones[0].reference_ventilation_recovery.coefficient_evidence.zone_id = 'other'
    with pytest.raises(ValueError): rv.validate_zone(case.zones[0])


def test_current_coefficient_scope_recomputes_facts_and_does_not_promote_natural_reference():
    from backend.penb_project_adapter import compile_project
    from backend.penb_verification_scope import report
    doc,cfg = current_fixture(('classification',))
    compiled = compile_project(doc,cfg)
    r = report(cfg,compiled)
    review = r['reference_ventilation_coefficient_review']
    assert review['current_H_coefficient_source_reviewed']
    assert not review['natural_ventilation_applicability_verified']
    assert not r['calculation_methods_accepted'] and not r['can_issue']
    components = {x['id']:x for x in r['components']}
    assert components['reference_H_coefficient']['status'] == 'verified_component_for_declared_scope'
    assert components['reference_ventilation']['status'] == 'not_applicable'
    zid = next(iter(cfg.zones))
    compiled['services']['zones'][zid]['residential'] = True
    compiled['current_H_coefficient_source_reviewed'] = True  # ignored forged flag
    assert not rv.coefficient_source_review(cfg,compiled)['current_H_coefficient_source_reviewed']
    with pytest.raises(ValueError,match='Zkompilovaný charakter'):
        rv.selected_rule(cfg,purpose='classification',zone_id=zid,residential=True)
def test_area_based_mpo_flow_is_shared_by_actual_and_reference():
    from backend import penb_profiles
    from backend.models import demo_document
    from backend.penb_assessment_calc import reference
    from backend.penb_assessment_models import DhwProfileMeals, VentilationProfileArea
    from backend.penb_project_adapter import compile_project
    from penb_examples import candidate
    from test_epb_building import BASIS

    doc = demo_document('area-ventilation')
    cfg = candidate(doc)
    zone_id = next(iter(cfg.zones))
    use = cfg.zones[zone_id]
    use.profile_id = 'Vzd8'
    use.residential = False
    use.design_units = 7.
    with pytest.raises(ValueError, match='doložená plocha větrání'):
        compile_project(doc, cfg)
    use.ventilation_profile_area = VentilationProfileArea(area_m2=12., source_basis=BASIS)
    use.dhw_profile_meals = DhwProfileMeals(meals_per_operating_day=60., source_basis=BASIS)
    compiled = compile_project(doc, cfg)
    ventilation = compiled['services']['zones'][zone_id]
    expected = [1080. if day['day_type'] == 1 and 7 <= hour <= 15 else 0.
                for day in penb_profiles.expand('Vzd8')['days'] for hour in range(1, 25)]
    assert ventilation['outdoor_flow_m3_h'] == expected
    days = penb_profiles.expand('Vzd8')['days']
    assert [sum(ventilation['dhw_l'][index:index+24]) for index in range(0, 8760, 24)] == pytest.approx(
        [240. if day['day_type'] == 1 else 0. for day in days])
    assert ventilation['ventilation_profile_area']['profile_unit_locator'] == 'Vzd-8!D9:F10,G24'
    reference_building, _ = reference(compiled, cfg)
    for building in (compiled['actual'], reference_building):
        zone = next(zone for zone in building.zones if zone.id == zone_id)
        assert [hour.airflow_m3_h for hour in zone.hours[744:]] == expected


def test_hospital_mpo_flow_uses_declared_beds_and_hourly_occupancy():
    from backend import penb_profiles
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from penb_examples import candidate

    doc = demo_document('bed-ventilation')
    cfg = candidate(doc)
    zone_id = next(iter(cfg.zones))
    use = cfg.zones[zone_id]
    use.profile_id = 'Zdr1'
    use.residential = False
    with pytest.raises(ValueError, match='kladný počet lůžek'):
        compile_project(doc, cfg)
    use.design_units = 8.
    compiled = compile_project(doc, cfg)
    service = compiled['services']['zones'][zone_id]
    days = penb_profiles.expand('Zdr1')['days']
    expected = [150. if day['day_type'] == 1 and 7 <= hour <= 12 else 200.
                for day in days for hour in range(1, 25)]
    assert service['outdoor_flow_m3_h'] == pytest.approx(expected)
    assert service['ventilation_profile_beds']['design_beds'] == 8.
    assert [sum(service['dhw_l'][index:index+24]) for index in range(0, 8760, 24)] == pytest.approx(
        [448. if day['day_type'] == 1 else 320. for day in days])


def test_hourly_higher_mechanical_flow_preserves_both_reference_flows():
    from backend import penb_systems
    from backend.models import demo_document
    from backend.penb_assessment_models import HigherMechanicalAirflow
    from backend.penb_project_adapter import compile_project, reference_service_flows
    from backend.penb_reference_calculation import build_reference
    from penb_examples import candidate

    doc = demo_document('higher-mechanical-flow')
    cfg = candidate(doc)
    zid = next(iter(cfg.zones))
    cfg.zones[zid].mechanical_ventilation = True
    baseline = compile_project(doc, cfg)
    typical = baseline['services']['zones'][zid]['outdoor_flow_m3_h']
    supplied = [q+30. for q in typical]
    cfg.zones[zid].higher_mechanical_airflow = HigherMechanicalAirflow(
        source_basis=BASIS, outdoor_flow_m3_h=supplied)
    compiled = compile_project(doc, cfg)
    actual = next(zone for zone in compiled['actual'].zones if zone.id == zid)
    assert [h.airflow_m3_h for h in actual.hours[744:]] == supplied
    zones = {zone.id: {'power_w': 0., 'air_temperature_c': 20.} for zone in compiled['actual'].zones}
    thermal = {'hourly': [{'zones': zones}]*8760}
    for purpose in ('classification', 'requirement'):
        ref = build_reference(compiled, cfg, purpose=purpose)['case']
        zone = next(zone for zone in ref.zones if zone.id == zid)
        assert [h.airflow_m3_h for h in zone.hours[744:]] == typical
        systems = penb_systems.calculate(thermal, reference_service_flows(compiled['services']), cfg,
                                        reference=True, reference_purpose=purpose)
        assert systems['reference_ventilation_fan_audit'][zid]['profile_peak_flow_m3_h'] == max(typical)
