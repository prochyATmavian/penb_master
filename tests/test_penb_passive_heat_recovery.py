"""Independent passive component/state oracles, not normative acceptance."""
from copy import deepcopy
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path

import pytest

from backend import epb_building as b,penb_passive_heat_recovery as passive
from backend.penb_assessment_models import Assessment
from test_penb_supply_air import synthetic_case

ROOT=Path(__file__).resolve().parents[1]
ART=ROOT/'artifacts/penb-seasonal-completion-2026-10-25/systems/predictive-passive-m5-6-implementation-014'
BASIS=dict(title='Synthetic passive014 independent first-law experiment',edition='authored2026-10-25',
    sha256=hashlib.sha256(b'passive014-synthetic-not-normative').hexdigest(),
    locator='Synthetic dry design-point experiment, no real product or accepted Czech method')


def component(eta=.75,flow=60.,supply=.4,extract=.1):
    return passive.PassiveBalancedHeatRecovery(method=passive.METHOD,source_basis=BASIS,applicability_basis=BASIS,
        design_flow_m3_h=flow,design_temperature_efficiency=eta,
        frost_free_domain=dict(source_basis=BASIS,minimum_outdoor_c=-80.,maximum_outdoor_c=80.,
            minimum_return_air_c=-80.,maximum_return_air_c=80.,
            dry_sensible_no_condensation_confirmed=True,frost_free_confirmed=True),
        fan_heat_allocation=dict(source_basis=BASIS,downstream_supply_fraction=supply,
            upstream_extract_fraction=extract,remaining_heat_boundary='outdoors_or_downstream_extract'))


def reference_settings(residential=False,eta=.3,flow=60.):
    return passive.ReferencePassiveBalancedHeatRecovery(component=component(eta=eta,flow=flow),
        annual_heating_recovery_efficiency=0. if residential else .3,
        reference_parameter_basis={**BASIS,'locator':'Declared separate synthetic legal H parameter0/.3'},
        component_to_annual_parameter_basis={**BASIS,'locator':'Explicit conditional synthetic reduction, not national normative acceptance'})


def bound_case(coupling='simultaneous_research',*,eta=.75,supply=.4,extract=.1):
    c=synthetic_case(coupling,external=False);z=c.zones[0]
    flow=[60.,60.,60.,0.]*2190
    z.passive_balanced_heat_recovery=passive.bind(component(eta=eta,supply=supply,extract=extract),
        zone_id=z.id,role='actual',eligible_flow=flow,unrecovered_flow=15.,hours=z.hours[744:],
        service=dict(fan_sfp_ws_m3=600.,fan_count=2))
    return b.Building.model_validate(c.model_dump(mode='json'))


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_full_year_current_hour_H_C_off_flow_infiltration_and_fan_first_law(coupling):
    c=bound_case(coupling);before=c.model_dump(mode='json');r=b.calculate(c,include_hourly=True)
    # Independent exact rational one-node balance: Henv10,Hinf5,Helig20,
    # C/dt1,eta3/4; fan total20W when on, heat fractions2/5 and1/10.
    # Free/control equation, without calling the production component.
    old=F(20);wanted=[];supply_wanted=[];fan_kwh=F(0);net=F(0)
    for n in range(9504):
        k=(n-744)%8760;out=F([0,30,30,-10][k%4]);H=F(20 if k%4!=3 else 0)
        eta=F(3,4);P=F(20 if H else 0);A=1+15+H*(1-eta)
        rhs=old+(15+H*(1-eta))*out+(eta*F(1,10)+F(2,5))*P
        free=rhs/A;air=min(F(26),max(F(20),free));power=A*air-rhs
        sup=out+eta*(air-out)+(eta*F(1,10)+F(2,5))*P/H if H else out
        if n>=744:
            wanted.append(float(power));supply_wanted.append(float(sup));fan_kwh+=P/1000
            net+=(5*(out-air)+H*(sup-air))/1000
        old=air
    assert [h['zones']['Z1']['power_w'] for h in r['hourly']]==pytest.approx(wanted,abs=1e-8)
    assert [h['zones']['Z1']['passive_supply_temperature_c'] for h in r['hourly']]==pytest.approx(supply_wanted,abs=1e-8)
    assert r['annual_heating_need_kwh']==pytest.approx(sum(max(0,v) for v in wanted)/1000,abs=1e-7)
    assert r['annual_cooling_need_kwh']==pytest.approx(sum(max(0,-v) for v in wanted)/1000,abs=1e-7)
    a=r['passive_heat_recovery_audit']['Z1']
    assert a['fan_electricity_kwh']==pytest.approx(float(fan_kwh),abs=1e-8)
    assert a['eligible_ventilation_net_heat_kwh']+a['unrecovered_ventilation_net_heat_kwh']==pytest.approx(float(net),abs=1e-7)
    assert r['boundary_flow_audit']['annual']['ventilation_net_kwh']==pytest.approx(float(net),abs=1e-7)
    assert a['maximum_component_first_law_error_w']<1e-9
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    assert r['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-7
    assert a['current_hour_air_coupled'] and a['predictive_within_declared_scope']
    assert not a['full_normative_validation'] and not a['forcing_is_internal_gain']
    assert c.model_dump(mode='json')==before


@pytest.mark.parametrize('eta',[0.,1.])
def test_component_limits_and_off_state_match_independent_energy_equations(eta):
    c=bound_case(eta=eta);z=c.zones[0]
    on=passive.step(z,z.hours[744],744,20.)
    # P20W, Helig20W/K; upstream fan heat2W, downstream8W.
    assert on['return_hr_c']==pytest.approx(20.1)
    assert on['supply_c']==pytest.approx(eta*20.1+.4)
    assert on['component_first_law_residual_w']==pytest.approx(0,abs=1e-10)
    off=passive.step(z,z.hours[747],747,20.)
    assert off['fan_electric_power_w']==off['signed_supply_forcing_w']==0
    assert off['supply_c']==z.hours[747].temperature_c
    assert off['eligible_net_heat_w']==0 and off['unrecovered_net_heat_w']==pytest.approx(-150)


def test_annual_all_off_keeps_positive_declared_design_but_zero_fan_ledger_and_heat():
    c=bound_case();z=c.zones[0];annual=z.hours[744:]
    z.passive_balanced_heat_recovery=passive.bind(component(),zone_id=z.id,role='actual',
        eligible_flow=[0.]*8760,unrecovered_flow=15.,hours=annual,
        service=dict(fan_sfp_ws_m3=600.,fan_count=2))
    for h in z.hours:h.airflow_m3_h=15.
    # A closed unit does not evaluate its inactive exchanger operating domain.
    z.passive_balanced_heat_recovery.component.frost_free_domain.minimum_outdoor_c=10.
    z.passive_balanced_heat_recovery.component.frost_free_domain.maximum_outdoor_c=20.
    c=b.Building.model_validate(c.model_dump(mode='json'))
    baseline=c.model_copy(deep=True);baseline.zones[0].passive_balanced_heat_recovery=None
    result=b.calculate(c,include_hourly=True);want=b.calculate(baseline,include_hourly=True)
    audit=result['passive_heat_recovery_audit']['Z1']
    assert audit['fan_electricity_kwh']==audit['signed_supply_forcing_kwh']==audit['eligible_ventilation_net_heat_kwh']==0
    assert audit['fan_ledger_context']['rated_flow_m3_h']==0
    assert c.zones[0].passive_balanced_heat_recovery.component.design_flow_m3_h==60
    assert [h['zones']['Z1']['power_w'] for h in result['hourly']]==[h['zones']['Z1']['power_w'] for h in want['hourly']]
    assert result['annual_heating_need_kwh']==want['annual_heating_need_kwh']
    assert result['annual_cooling_need_kwh']==want['annual_cooling_need_kwh']
    passive.validate_service_ledger(audit,dict(mechanical_flow_m3_h=[0.]*8760,fan_sfp_ws_m3=600.,fan_count=2),False)


@pytest.mark.parametrize('mutation',['flow','almost_off_flow','calendar','warmup','zone','outdoor_domain','profile','mechanical','reference'])
def test_stale_bindings_domains_and_duplicate_models_fail_closed(mutation):
    raw=bound_case().model_dump(mode='json');z=raw['zones'][0]
    if mutation=='flow':z['hours'][744]['airflow_m3_h']+=1
    if mutation=='almost_off_flow':
        z['passive_balanced_heat_recovery']['eligible_flow_m3_h'][0]=1e-13
        z['hours'][744]['airflow_m3_h']=15.+1e-13
    if mutation=='calendar':z['hours'][744]['hour_ending']=2
    if mutation=='warmup':z['hours'][0]['temperature_c']+=1
    if mutation=='zone':z['passive_balanced_heat_recovery']['zone_id']='stale'
    if mutation=='outdoor_domain':z['passive_balanced_heat_recovery']['component']['frost_free_domain']['minimum_outdoor_c']=5.
    if mutation=='profile':z['ventilation_supply_profile']=synthetic_case().zones[0].ventilation_supply_profile.model_dump(mode='json')
    if mutation=='mechanical':z['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=0,extract_temperature_basis='current_air')
    if mutation=='reference':z['reference_ventilation_recovery']=dict(source_basis=BASIS,calculation_regime='annual_heating_only',sensible_efficiency=0,extract_temperature_basis='current_air')
    with pytest.raises(ValueError):b.Building.model_validate(raw)


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_direct_building_preflight_rejects_valid_directed_network_with_passive_component(coupling):
    raw=bound_case(coupling).model_dump(mode='json')
    second=deepcopy(raw['zones'][0]);second['id']='Z2';second['passive_balanced_heat_recovery']=None
    raw['zones'].append(second)
    # This network has its own valid exact mass balance; rejection must be
    # the unsupported combined method at model creation, not a later solve.
    raw['directed_airflow']=dict(method='iso52016_one_way_airflow',source_basis=BASIS,
        air_capacity_wh_m3k=1/3,transfers=[dict(id='Z1-to-Z2',source_zone='Z1',target_zone='Z2',flow_m3_h=1.)],
        outdoor_supply_m3_h={'Z1':1.,'Z2':0.},outdoor_exhaust_m3_h={'Z1':0.,'Z2':1.})
    with pytest.raises(ValueError,match='jednosměrnou síť'):b.Building.model_validate(raw)


def test_design_point_domain_and_unsupported_control_are_not_silent_defaults():
    c=bound_case();raw=c.model_dump(mode='json')
    raw['zones'][0]['passive_balanced_heat_recovery']['component']['design_flow_m3_h']=61.
    with pytest.raises(ValueError,match='návrhov'):b.Building.model_validate(raw)
    raw=component().model_dump(mode='json');raw['heat_recovery_control']='bypass'
    with pytest.raises(ValueError):passive.PassiveBalancedHeatRecovery.model_validate(raw)
    raw=component().model_dump(mode='json');raw['fan_heat_allocation']['upstream_extract_fraction']=.9
    with pytest.raises(ValueError):passive.PassiveBalancedHeatRecovery.model_validate(raw)
    raw=component().model_dump(mode='json');raw['design_temperature_efficiency']=float('nan')
    with pytest.raises(ValueError):passive.PassiveBalancedHeatRecovery.model_validate(raw)
    c.zones[0].passive_balanced_heat_recovery.component.frost_free_domain.maximum_return_air_c=10.
    with pytest.raises(ValueError,match='Návratový'):b.calculate(c)


def test_same_hour_free_state_changes_for_counterfactual_and_envelope_without_saved_supply():
    c=bound_case();z=c.zones[0]
    z.air_furniture_capacity_j_m2k=36000.;z.thermal_bridges_w_k=50.;z.initial_temperature_c=20.
    z.passive_balanced_heat_recovery.component.design_flow_m3_h=300.
    z.passive_balanced_heat_recovery.eligible_flow_m3_h=[300.]*8760
    z.passive_balanced_heat_recovery.fan_rated_flow_m3_h=300.
    z.passive_balanced_heat_recovery.unrecovered_flow_m3_h=0.
    z.passive_balanced_heat_recovery.fan_sfp_ws_m3=0.
    for h in z.hours:h.airflow_m3_h=300.;h.temperature_c=0.;h.heating_enabled=h.cooling_enabled=False;h.internal_gains_w=500.
    z.passive_balanced_heat_recovery.climate_sha256=passive.climate_signature(z.hours[744:])
    z0=z.model_copy(deep=True)
    # First step oracle from the proposal; directly solve each changed case
    # rather than using final annual equilibrium to hide a one-hour delay.
    for bridge,gain,air in [(50.,500.,140/17),(100.,500.,140/27),(50.,0.,40/17)]:
        test=z0.model_copy(deep=True);test.thermal_bridges_w_k=bridge;test.hours[0].internal_gains_w=gain
        red,force=passive.coefficients(test,test.hours[0],0)
        actual=(10*20+gain+force)/(10+bridge+100-red)
        row=passive.step(test,test.hours[0],0,actual)
        assert actual==pytest.approx(air,abs=1e-12)
        assert row['supply_c']==pytest.approx(.75*air,abs=1e-12)


@pytest.mark.parametrize('coupling',['simultaneous_research','annex_d_iterated','annex_d_previous_surface'])
def test_no_gain_annual_counterfactual_recomputes_current_air_supply_in_every_solver(coupling):
    c=bound_case(coupling);z=c.zones[0]
    z.air_furniture_capacity_j_m2k=36000.;z.thermal_bridges_w_k=50.
    z.passive_balanced_heat_recovery=passive.bind(component(flow=300.,supply=0.,extract=0.),
        zone_id=z.id,role='actual',eligible_flow=[300.]*8760,unrecovered_flow=0.,
        hours=[{**h.model_dump(),'temperature_c':0.} for h in z.hours[744:]],
        service=dict(fan_sfp_ws_m3=0.,fan_count=2))
    for n,h in enumerate(z.hours):
        h.airflow_m3_h=300.;h.temperature_c=0.;h.internal_gains_w=500. if n%2==0 else 0.
        h.heating_enabled=h.cooling_enabled=False
    c=b.Building.model_validate(c.model_dump(mode='json'))
    without=c.model_copy(deep=True)
    for h in without.zones[0].hours:h.internal_gains_w=0.
    actual=b.calculate(c,include_hourly=True);counter=b.calculate(without,include_hourly=True)
    expected=[];old=20.
    for n in range(9504):
        # Independent current-hour air balance: (10+50+100*(1-.75))*T
        # =10*Tprevious+G. A previous-hour recovered temperature would give
        # a different alternating response even after the744h warmup.
        old=(10*old+(500. if n%2==0 else 0.))/85
        if n>=744:expected.append(old)
    assert [h['zones']['Z1']['air_temperature_c'] for h in actual['hourly']]==pytest.approx(expected,abs=1e-9)
    assert [h['zones']['Z1']['passive_supply_temperature_c'] for h in actual['hourly']]==pytest.approx([.75*t for t in expected],abs=1e-9)
    assert all(abs(h['zones']['Z1']['passive_supply_temperature_c'])<1e-9 for h in counter['hourly'])
    assert actual['passive_heat_recovery_audit']['Z1']['signed_supply_forcing_kwh']>0
    assert abs(counter['passive_heat_recovery_audit']['Z1']['signed_supply_forcing_kwh'])<1e-9


def test_original_013_physical_payload_is_unchanged_except_reviewed_absent_field_provenance():
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from backend.penb_reference_calculation import build_reference
    from penb_examples import candidate
    doc=demo_document('passive014-legacy');cfg=candidate(doc);cfg.include_sensitivity=False
    p=compile_project(doc,cfg)
    values=dict(configuration=cfg.model_dump(mode='json'),actual=p['actual'].model_dump(mode='json'),services=p['services'])
    values.update({k:build_reference(p,cfg,purpose=k,requirement_regime='existing_or_changed')['case'].model_dump(mode='json') for k in ['classification','requirement']})
    digest=lambda v:hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    # Two later OPTIONAL/UNUSED fields changed only JSON identity and hence
    # the authored source digest on each partition. Preserve the original
    # historical targets, and prove that this exact, bounded provenance delta
    # is the only difference. Never replace the expected physical digests.
    # Read-only audit: penb-vzt-reference-2026-10-27/systems001/legacy-digest-audit.
    original_config=deepcopy(values['configuration'])
    assert original_config.pop('ground_hourly_interfaces')=={}
    assert original_config.pop('shared_constant_gas_evidence') is None
    def working_digest(raw):
        raw=deepcopy(raw)
        if raw.get('air_properties') is None:raw.pop('air_properties',None)
        return digest(raw)
    current_basis=working_digest(values['configuration'])
    original_basis=working_digest(original_config)
    assert current_basis!=original_basis
    values['configuration']=original_config
    for key in ['actual','classification','requirement']:
        assert len(values[key]['partitions'])==3
        for partition in values[key]['partitions']:
            assert partition['source_basis']['sha256']==current_basis
            partition['source_basis']['sha256']=original_basis
    assert {k:digest(v) for k,v in values.items()}==json.loads((ART/'legacy-before.json').read_text())['digests']


def test_existing_positive_fan_arrays_preserve_original_operations_exactly():
    import numpy as np
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from backend.penb_ventilation_fans import per_fan_power_w
    from penb_examples import candidate
    doc=demo_document('passive014-fans-legacy');cfg=candidate(doc)
    for u in cfg.zones.values():u.mechanical_ventilation=True
    p=compile_project(doc,cfg);want=json.loads((ART/'legacy-fans-before.json').read_text())['fans']
    for zid,s in p['services']['zones'].items():
        flows=np.array(s['mechanical_flow_m3_h'])
        for ref,label in [(False,'actual'),(True,'reference')]:
            values=[float(per_fan_power_w(v,max(flows),s['fan_sfp_ws_m3'],reference=ref)*s['fan_count']/1000) for v in flows]
            assert hashlib.sha256(json.dumps(values,separators=(',',':')).encode()).hexdigest()==want[zid][label]


def test_stale_service_fan_binding_is_rejected_even_if_annual_flow_total_is_equal():
    c=bound_case();audit=passive.audit_rows(c.zones)['Z1']
    service=dict(mechanical_flow_m3_h=[60.,60.,0.,60.]*2190,fan_sfp_ws_m3=600.,fan_count=2)
    with pytest.raises(ValueError,match='ledger'):passive.validate_service_ledger(audit,service,False)


def test_working_schema_names_the_conditional_predictor_without_promoting_normative_acceptance():
    from backend.penb_assessment import schema
    contract=schema()['predictive_passive_heat_recovery']
    assert contract['compiled_field']=='Zone.passive_balanced_heat_recovery'
    assert contract['predictive_within_declared_scope'] and not contract['predictive_general_M5_6']
    assert not contract['full_czech_penb_validated'] and not contract['can_issue']
