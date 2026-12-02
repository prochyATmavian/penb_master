"""Independent current-hour room-port oracles; no annual PDE or product proof.

Authored collapsed room: Cstore/dt1,Henv10,Hinf5,Helig20W/K.  Its
declared Cair1/3 is synthetic, not a replacement norm-default policy.
"""
from functools import lru_cache
from fractions import Fraction as F
import hashlib
from datetime import datetime,timedelta
from copy import deepcopy
import math
import json

import numpy as np
import pytest

from backend import epb_building as building
from backend import penb_passive_heat_recovery as passive
from backend import penb_ventilation_standard as csn
from backend import penb_actual_ventilation_acceptance as actual_accept
from test_penb_supply_air import synthetic_case


@lru_cache(maxsize=2)
def _compiled_actual_fixture(standard='EN13141-7_unit'):
    """Only typed compilation; the declared annual profile is design or off.

    The deliberately broad dry/frost-free source boundary is an authored
    synthetic constraint, never a claim about real product performance.
    """
    from backend.models import demo_document
    from penb_examples import candidate
    from backend.penb_assessment_models import Assessment
    from backend.penb_declared_profiles import Profile
    from backend import penb_project_adapter as adapter
    doc=demo_document('Actual-VZT-independent-source-test');doc.rooms=doc.rooms[:1]
    cfg=candidate(doc);cfg.include_gain_attribution=False;cfg.include_sensitivity=False
    cfg.zone_coupling='uncoupled_iso52016'
    cfg.hot_water.enabled=False
    hours=[]
    for i in range(8760):
        date=datetime(2001,1,1)+timedelta(hours=i)
        hours.append(dict(month=date.month,day=date.day,hour_ending=date.hour+1,
            heating_c=20.,cooling_c=None,air_changes_h=0. if i%4==3 else 1.,
            people_sensible_w_m2=0.,equipment_w_m2=0.,lighting_usage=0.,illuminance_lx=0.))
    for use in cfg.zones.values():
        use.residential=True;use.mechanical_ventilation=True;use.cooling_enabled=False
        use.heat_recovery_efficiency=0.;use.infiltration_air_changes=.1
        use.fan_count=2;use.fan_sfp_ws_m3=600.
        use.profile_id='DECLARED:actual-VZT-design-or-off'
        use.declared_profile=Profile(id=use.profile_id,label='Authored dry design/off actual-VZT boundary',
            purpose='controlled_validation',source_basis=BASIS,design_occupancy_m2_unit=40.,hours=hours)
    base=adapter.compile_project(doc,cfg)
    for zid,use in cfg.zones.items():
        component=_component(standard)
        component.design_flow_m3_h=max(base['services']['zones'][zid]['mechanical_flow_m3_h'])
        domain=component.frost_free_domain
        domain.minimum_outdoor_c=-80.;domain.maximum_outdoor_c=80.
        domain.minimum_return_air_c=-80.;domain.maximum_return_air_c=80.
        use.passive_balanced_heat_recovery=component
    cfg=Assessment.model_validate(cfg.model_dump(mode='python'))
    return doc,cfg,adapter.compile_project(doc,cfg)

BASIS = dict(title="Authored actual-VZT single-room oracle",edition="2026-10-27",
    sha256=hashlib.sha256(b"actualVZT-C1/3-Henv10-q60-inf15-20261027").hexdigest(),
    locator="Synthetic design/off; EN16798 Eq30/31/39a/72/77, ISO52016 Eq61; not product certification.")


def _component(standard="EN308_core",eta=.75):
    unit=standard in ("EN13141-7_unit","EN13141-8_unit")
    return passive.PassiveBalancedHeatRecovery.model_validate(dict(method=csn.METHOD,
        source_basis=BASIS,applicability_basis=BASIS,design_flow_m3_h=60.,
        design_temperature_efficiency=eta,efficiency_test_standard=standard,
        choices_basis=BASIS,zero_other_treatments_basis=BASIS,
        frost_free_domain=dict(source_basis=BASIS,minimum_outdoor_c=5.,maximum_outdoor_c=35.,
            minimum_return_air_c=15.,maximum_return_air_c=40.,
            dry_sensible_no_condensation_confirmed=True,frost_free_confirmed=True),
        fan_heat_allocation=dict(source_basis=BASIS,downstream_supply_fraction=0. if unit else .4,
            upstream_extract_fraction=0. if unit else .1,
            remaining_heat_boundary="included_in_unit_test_efficiency" if unit else "outdoors_or_downstream_extract")))


@lru_cache(maxsize=1)
def _base_case():
    c=synthetic_case('uncoupled_iso52016',external=False);z=c.zones[0];z.initial_temperature_c=20.
    for n,h in enumerate(z.hours):
        h.airflow_m3_h=(0. if (n-744)%4==3 else 60.)+15.
        h.temperature_c=5.;h.cooling_enabled=False
    return building.Building.model_validate(c.model_dump(mode="python"))


def _case(standard="EN308_core",eta=.75):
    c=_base_case().model_copy(deep=True);z=c.zones[0]
    z.passive_balanced_heat_recovery=passive.bind(_component(standard,eta),zone_id=z.id,
        role="actual",eligible_flow=[60.,60.,60.,0.]*2190,unrecovered_flow=15.,
        hours=z.hours[744:],service=dict(fan_sfp_ws_m3=600.,fan_count=2))
    passive.validate_zone(z)
    return c


def _oracle(unit=False,on=True,eta=F(3,4),previous=F(20),outdoor=F(5),heating_convective=F(1)):
    q=F(60) if on else F(0);H=q/3;P=q*600*2/3600
    fs,fe=(F(0),F(0)) if unit else (F(2,5),F(1,10))
    extra=(eta*fe+fs)*P;total_H=10+5+(1-eta)*H
    A=1+total_H;rhs=previous+total_H*outdoor+extra;free=rhs/A
    # One massless adiabatic face: Ts=Ta+(1-f)*Q/(Aface*hci).
    # Top=.5Ta+.5Ts and Ta=(rhs+Q)/A, so no production matrix is used
    # to derive the controlled response or the radiative heater fraction.
    response=1/A+F(1,2)*(1-heating_convective)/(1*F(5,2))
    power=max(F(0),(20-free)/response)
    air=(rhs+power)/A;surface=air+(1-heating_convective)*power/F(5,2)
    ret=air+fe*P/H if H else air
    sup=outdoor+eta*(ret-outdoor)+fs*P/H if H else outdoor
    return dict(H=H,P=P,extra=extra,A=A,rhs=rhs,air=air,power=power,
        surface=surface,operative=(air+surface)/2,operative_response=response,
        ret=ret,supply=sup,eligible_net=H*(sup-air),infiltration_net=5*(outdoor-air))


@pytest.mark.parametrize("standard,unit",[("EN308_core",False),("EN13141-7_unit",True),("EN13141-8_unit",True)])
@pytest.mark.parametrize("on",[True,False])
def test_room_H_current_air_fan_boundary_and_unrecovered_infiltration(standard,unit,on):
    z=_case(standard).zones[0];n=744 if on else 747;e=_oracle(unit,on)
    reduction,extra=passive.coefficients(z,z.hours[n],n)
    H=z.hours[n].airflow_m3_h*z.air_capacity_wh_m3k-reduction
    A=1+10+H;rhs=20+(10+H)*5+extra
    assert A==pytest.approx(float(e['A']),abs=1e-12)
    assert rhs==pytest.approx(float(e['rhs']),abs=1e-12)
    # The real local thermostat primitive uses the independently authored
    # collapsed room response: no annual/multi-node RC proof is asserted.
    power,temp,_=building.thermostat(np.array([rhs/A]),np.array([[1/A]]),np.array([[1/A]]),
        np.array([20.]),np.array([80.]),np.array([10000.]),np.array([0.]))
    assert power[0]==pytest.approx(float(e['power']),abs=1e-10)
    assert temp[0]==pytest.approx(float(e['air']),abs=1e-12)
    row=passive.step(z,z.hours[n],n,float(e['air']))
    for field,key in [('supply_c','supply'),('return_hr_c','ret'),('eligible_net_heat_w','eligible_net'),
                      ('unrecovered_net_heat_w','infiltration_net'),('fan_electric_power_w','P')]:
        assert row[field]==pytest.approx(float(e[key]),abs=1e-10)
    assert power[0]==pytest.approx(float((e['air']-20)+10*(e['air']-5)-e['eligible_net']-e['infiltration_net']),abs=1e-10)
    if unit:
        assert extra==0
        assert row['fan_electric_power_w']==(20 if on else 0)
        audit=passive.audit_rows([z])[z.id]['selected_standard']
        assert audit['temperature_balance_scope']=='normalized_test_efficiency_boundary_not_complete_AHU_first_law'


@pytest.mark.parametrize("standard",['EN308_core','EN13141-7_unit'])
def test_current_air_supply_has_no_previous_state_or_heating_power_gate(standard):
    z=_case(standard).zones[0]
    a=passive.step(z,z.hours[744],744,20.);b=passive.step(z,z.hours[744],744,24.)
    assert b['supply_c']-a['supply_c']==pytest.approx(3.)
    h=z.hours[744].model_copy(update={'temperature_c':30.,'heating_enabled':False})
    summer=passive.step(z,h,744,24.)
    assert summer['heat_recovery_power_w']<0 and summer['supply_c']>24
    assert summer['fan_electric_power_w']==20


@pytest.mark.parametrize("eta",[0.,1.])
@pytest.mark.parametrize("standard,unit",[('EN308_core',False),('EN13141-7_unit',True)])
def test_efficiency_limits_keep_electricity_and_physical_airflow(eta,standard,unit):
    z=_case(standard,eta).zones[0];e=_oracle(unit,eta=F(str(eta)))
    row=passive.step(z,z.hours[744],744,20.)
    assert row['fan_electric_power_w']==20
    assert row['supply_c']==pytest.approx(float(e['supply']),abs=1e-11)
    assert z.hours[744].airflow_m3_h==75 and row['unrecovered_conductance_w_k']==5


@pytest.mark.parametrize("standard",['EN308_core','EN13141-7_unit'])
def test_four_component_hours_have_one_electrical_ledger_and_no_coil_energy(standard):
    z=_case(standard).zones[0];audit=passive.audit_rows([z])[z.id]
    for n in range(744,748):passive.accumulate(audit,z,z.hours[n],n,20.)
    assert audit['hours']==4 and audit['eligible_annual_volume_m3']==180
    assert audit['fan_electricity_kwh']==pytest.approx(.06,abs=1e-13)
    assert audit['fan_energy_owner']=='existing_ventilation_service_once'
    assert audit['active_coil_energy_added'] is False and audit['forcing_is_internal_gain'] is False


@pytest.mark.parametrize("standard,unit,on,previous,fraction",[
    ('EN308_core',False,True,20.,1.),('EN308_core',False,True,24.,1.),
    ('EN308_core',False,False,20.,1.),('EN13141-7_unit',True,True,20.,1.),
    ('EN13141-7_unit',True,True,24.,1.),('EN13141-7_unit',True,False,20.,1.),
    ('EN308_core',False,True,20.,.4),('EN13141-7_unit',True,True,20.,.4),
    ('EN308_core',False,False,20.,.4)])
def test_first_real_kernel_matrix_rhs_and_thermostat_against_exact_room_oracle(monkeypatch,standard,unit,on,previous,fraction):
    """Abort at the first real post-thermostat port, before a second hour.

    This inspects the actual six-node matrix with a massless adiabatic shell.
    Its five shell nodes eliminate algebraically; the independent one-node
    expected A/RHS is not derived from any production component helper.
    """
    c=_case(standard);z=c.zones[0];z.initial_temperature_c=previous
    z.heating_convective_fraction=fraction
    # This authored tiny one-face room can control Top20 with Ta below15;
    # explicitly broaden its synthetic return boundary before evaluation.
    z.passive_balanced_heat_recovery.component.frost_free_domain.minimum_return_air_c=0.
    if not on:
        for h in z.hours:h.airflow_m3_h=15.
        z.passive_balanced_heat_recovery=passive.bind(_component(standard),zone_id=z.id,
            role='actual',eligible_flow=[0.]*8760,unrecovered_flow=15.,
            hours=z.hours[744:],service=dict(fan_sfp_ws_m3=600.,fan_count=2))
        z.passive_balanced_heat_recovery.component.frost_free_domain.minimum_return_air_c=0.
    expected=_oracle(unit,on,previous=F(str(previous)),heating_convective=F(str(fraction)))
    capture={};original_lu=building.splu;original_thermostat=building.thermostat
    original_step=passive.step

    class FirstStepFinished(Exception):pass

    def capture_lu(matrix):
        assert 'matrix' not in capture,'Only the first matrix is allowed in this bounded test'
        capture['matrix']=matrix.toarray().copy()
        factor=original_lu(matrix)
        class Factor:
            def solve(self,rhs):
                if np.asarray(rhs).ndim==1:capture['rhs']=rhs.copy()
                return factor.solve(rhs)
        return Factor()

    def capture_thermostat(*args,**kwargs):
        power,temperature,iterations=original_thermostat(*args,**kwargs)
        capture['power']=power.copy();capture['temperature']=temperature.copy()
        capture['free']=args[0].copy();capture['response_h']=args[1].copy()
        return power,temperature,iterations

    def capture_step(zone,h,n,air):
        capture['current_air']=air
        capture['port']=original_step(zone,h,n,air)
        raise FirstStepFinished

    monkeypatch.setattr(building,'splu',capture_lu)
    monkeypatch.setattr(building,'thermostat',capture_thermostat)
    monkeypatch.setattr(passive,'step',capture_step)
    with pytest.raises(FirstStepFinished):building.calculate(c,include_hourly=True)
    matrix=capture['matrix'];rhs=capture['rhs']
    assert matrix.shape==(6,6)
    # Eliminate the five zero-storage, no-outside-source shell nodes; inspect
    # independently expected assembled coefficients rather than matching any
    # production solve residual or a reused passive.coefficients output.
    effective_A=matrix[0,0]-matrix[0,1:]@np.linalg.solve(matrix[1:,1:],matrix[1:,0])
    effective_rhs=rhs[0]-matrix[0,1:]@np.linalg.solve(matrix[1:,1:],rhs[1:])
    assert effective_A==pytest.approx(float(expected['A']),abs=1e-11)
    assert effective_rhs==pytest.approx(float(expected['rhs']),abs=1e-11)
    assert capture['free'][0]==pytest.approx(float(expected['rhs']/expected['A']),abs=1e-11)
    assert capture['response_h'][0,0]==pytest.approx(float(expected['operative_response']),abs=1e-11)
    assert capture['power'][0]==pytest.approx(float(expected['power']),abs=1e-9)
    assert capture['temperature'][0]==pytest.approx(float(expected['operative']),abs=1e-11)
    assert capture['current_air']==pytest.approx(float(expected['air']),abs=1e-11)
    assert capture['port']['supply_c']==pytest.approx(float(expected['supply']),abs=1e-11)


def _context(standard='EN13141-7_unit'):
    doc,cfg,compiled=_compiled_actual_fixture(standard)
    return doc.model_copy(deep=True),cfg.model_copy(deep=True),deepcopy(compiled)


def _cfg_hash(cfg):
    return hashlib.sha256(json.dumps(cfg.model_dump(mode='json'),ensure_ascii=False,
        sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def test_analytical_basement_replay_gate_rejects_unreviewed_ports_and_source(monkeypatch):
    from backend import penb_ground_hourly
    from test_penb_ground_hourly import BASIS, case

    _, _, compiled = _context()
    physical = compiled['actual']
    assert actual_accept._basement_replay_scope(physical) is None
    zone = physical.zones[0].model_copy(update={
        'ground': case(),
        'ground_hourly_interface': penb_ground_hourly.Selection(
            method=penb_ground_hourly.METHOD, source_basis=BASIS),
    })
    # This test exercises only the gate. The annual test supplies the
    # independently validated geometry and the native result rows.
    basement = physical.model_copy(update={'zones': [zone]})
    assert actual_accept._basement_replay_scope(basement) == actual_accept.BASEMENT_REPLAY_SHA256
    for field in ('active_ground_airflow_seed', 'active_ahu_supply', 'signed_room_system_heat',
                  'ground_source_packages', 'temperature_control'):
        unsupported = zone.model_copy(update={field: object()})
        assert actual_accept._basement_replay_scope(
            basement.model_copy(update={'zones': [unsupported]})) is None
    monkeypatch.setattr(actual_accept, 'BASEMENT_REPLAY_SHA256', '0' * 64)
    assert actual_accept._basement_replay_scope(basement) is None


def test_current_outdoor_replay_checks_boundary_and_exact_source_revision(monkeypatch):
    _, _, compiled = _context()
    physical = compiled['actual']
    assert actual_accept._outdoor_replay_scope(physical) == actual_accept.OUTDOOR_REPLAY_SHA256
    zone = physical.zones[0]
    for field in ('ground', 'active_ground_airflow_seed', 'active_ahu_supply', 'signed_room_system_heat',
                  'ground_source_packages', 'temperature_control', 'pressure_infiltration'):
        changed = zone.model_copy(update={field: object()})
        assert actual_accept._outdoor_replay_scope(physical.model_copy(update={'zones': [changed]})) is None
    monkeypatch.setattr(actual_accept, 'OUTDOOR_REPLAY_SHA256', '0' * 64)
    assert actual_accept._outdoor_replay_scope(physical) is None


@lru_cache(maxsize=2)
def _authored_result_context(standard='EN13141-7_unit'):
    """Authored Ta20/power0 rows exercise ONLY port/report transport.

    These are not a thermally solved building. All port/energy expectations
    below come from rational source arithmetic, not passive.step/coefficients.
    The actual cheap service ledger performs no PDE thermal calculation.
    """
    from backend import penb_systems
    _,cfg,compiled=_context(standard);physical=compiled['actual'].model_copy(deep=True)
    z=physical.zones[0];bound=z.passive_balanced_heat_recovery;component=bound.component
    zid=z.id;fan=component.fan_heat_allocation
    audit=passive.audit_rows([z])[zid]  # Source metadata only; all numbers below are independent.
    sums={k:[] for k in ['fan_electricity_kwh','recovered_heat_kwh','signed_supply_forcing_kwh',
        'eligible_ventilation_net_heat_kwh','unrecovered_ventilation_net_heat_kwh']}
    month=[dict(month=m,net=[],modes={k:[] for k in ['heating','free','cooling']}) for m in range(1,13)]
    hours=[]
    for n,h in enumerate(z.hours[744:]):
        q=F(str(bound.eligible_flow_m3_h[n]));C=F(str(z.air_capacity_wh_m3k));H=q*C
        U=F(str(bound.unrecovered_flow_m3_h))*C;eta=F(str(component.design_temperature_efficiency))
        P=q*F(str(bound.fan_sfp_ws_m3))*2/3600;air=F(20);outdoor=F(str(h.temperature_c))
        fs=F(str(fan.downstream_supply_fraction));fe=F(str(fan.upstream_extract_fraction))
        ret=air+fe*P/H if H else air
        supply=outdoor+eta*(ret-outdoor)+fs*P/H if H else outdoor
        rec=H*eta*(ret-outdoor);forcing=H*(supply-outdoor)
        eligible=H*(supply-air);unrecovered=U*(outdoor-air);net=(eligible+unrecovered)/1000
        vals=dict(fan_electricity_kwh=P/1000,recovered_heat_kwh=rec/1000,
            signed_supply_forcing_kwh=forcing/1000,eligible_ventilation_net_heat_kwh=eligible/1000,
            unrecovered_ventilation_net_heat_kwh=unrecovered/1000)
        for k,v in vals.items():sums[k].append(float(v))
        m=month[h.month-1];m['net'].append(float(net));m['modes']['free'].append(-float(net))
        hours.append(dict(zones={zid:dict(power_w=0.,air_temperature_c=20.,
            operative_temperature_c=20.,passive_supply_temperature_c=float(supply),
            passive_return_hr_temperature_c=float(ret))}))
    for k,values in sums.items():audit[k]=math.fsum(values)
    audit['hours']=8760;audit['eligible_annual_volume_m3']=math.fsum(bound.eligible_flow_m3_h)
    thermal=dict(input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
        engine=building.VERSION,implementation_sha256=building.IMPLEMENTATION_SHA256,
        hours_calculated=8760,warmup_hours=744,hourly=hours,passive_heat_recovery_audit={zid:audit},
        boundary_flow_audit=dict(monthly=[dict(month=r['month'],ventilation_net_kwh=math.fsum(r['net'])) for r in month],
            annual=dict(ventilation_net_kwh=math.fsum(math.fsum(r['net']) for r in month))),
        monthly_zone_balance=dict(zones={zid:[dict(month=r['month'],ventilation_loss_kwh=-math.fsum(r['net']),
            modes={mode:dict(ventilation_loss_kwh=math.fsum(values)) for mode,values in r['modes'].items()}) for r in month]}))
    ledger=penb_systems.calculate(thermal,compiled['services'],cfg,reference=False)
    assert all(v==0 for v in ledger['recoverable_zone_kwh'][zid])
    cases=dict(actual=dict(physical_input=physical,thermal=thermal,systems=ledger,
        applied_recoveries_kwh={zid:[0.]*8760}))
    return cfg,compiled,cases


@pytest.mark.parametrize('standard',['EN308_core','EN13141-7_unit'])
def test_fresh_actual_input_proof_does_not_claim_full_room_AHU_or_product(standard):
    _,cfg,compiled=_context(standard)
    before=compiled['actual'].model_dump(mode='json')
    review=actual_accept.evaluate(cfg,compiled)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    assert review['phase']=='inputs_and_operator_only'
    assert review['actual_ventilation_operator_verified'] and review['current_hour_matrix_addition_verified']
    assert review['actual_fans_verified'] and not review['fan_results_checked']
    assert not review['whole_room_solver_verified'] and not review['whole_AHU_method_accepted']
    assert not review['actual_product_verification'] and not review['can_issue']
    assert compiled['actual'].model_dump(mode='json')==before


@pytest.mark.parametrize('standard',['EN308_core','EN13141-7_unit'])
def test_authored_port_report_and_service_binding_is_accepted_without_thermal_prediction_claim(standard):
    cfg,compiled,cases=deepcopy(_authored_result_context(standard))
    review=actual_accept.evaluate(cfg,compiled,cases)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    for flag in ['fan_results_checked','room_boundary_results_checked','operating_domain_checked',
                 'quality_report_checked','coupled_gain_binding_verified']:
        assert review[flag] is True
    assert review['whole_room_solver_verified'] is False
    assert cases['actual']['systems']['end_uses']['ventilation']==pytest.approx(248.346,abs=1e-8)


def test_nonnegative_grid_and_onsite_fan_electricity_may_share_one_closed_electric_ledger():
    cfg,c,cases=deepcopy(_authored_result_context());s=cases['actual']['systems'];total=s['end_uses']['ventilation']
    s['carrier_end_uses_kwh']['electricity']['ventilation']=total-25.
    s['carrier_end_uses_kwh'].setdefault('onsite_solar',{})['ventilation']=25.
    review=actual_accept.evaluate(cfg,c,cases)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    assert review['whole_AHU_method_accepted'] is False


def test_numpy_float64_monthly_boundary_and_carrier_reports_preserve_real_kernel_values():
    """Real accumulated monthly reports may retain NumPy scalar types.

    JSON roundtrip would hide this integration bug; leave legitimate in-memory
    numeric scalars intact while the raw hour clock remains strict Python int.
    """
    cfg,c,cases=deepcopy(_authored_result_context())
    baseline=actual_accept.evaluate(cfg,c,cases)
    assert baseline['status']=='verified_component_for_declared_scope',baseline['reasons']
    row=cases['actual'];zid=row['physical_input'].zones[0].id;t=row['thermal'];s=row['systems']
    for month in t['boundary_flow_audit']['monthly']:
        month['ventilation_net_kwh']=np.float64(month['ventilation_net_kwh'])
    t['boundary_flow_audit']['annual']['ventilation_net_kwh']=np.float64(t['boundary_flow_audit']['annual']['ventilation_net_kwh'])
    for month in t['monthly_zone_balance']['zones'][zid]:
        month['ventilation_loss_kwh']=np.float64(month['ventilation_loss_kwh'])
        for mode in month['modes'].values():
            mode['ventilation_loss_kwh']=np.float64(mode['ventilation_loss_kwh'])
    s['end_uses']['ventilation']=np.float64(s['end_uses']['ventilation'])
    for uses in s['carrier_end_uses_kwh'].values():
        if 'ventilation' in uses:uses['ventilation']=np.float64(uses['ventilation'])
    observed=actual_accept.evaluate(cfg,c,cases)
    assert observed['status']=='verified_component_for_declared_scope',observed['reasons']
    assert observed['accepted_scope_sha256']==baseline['accepted_scope_sha256']


@pytest.mark.parametrize('invalid',[True,float('nan'),float('inf'),np.float64('nan'),np.float64('inf')])
def test_nonfinite_or_bool_report_scalars_are_not_legal_numpy_numeric_reports(invalid):
    cfg,c,cases=deepcopy(_authored_result_context())
    cases['actual']['thermal']['boundary_flow_audit']['monthly'][0]['ventilation_net_kwh']=invalid
    observed=actual_accept.evaluate(cfg,c,cases)
    assert observed['status']!='verified_component_for_declared_scope'


def test_explicit_applied_and_returned_gains_can_close_without_dropping_source_base_or_adding_fan_heat_again():
    cfg,c,cases=deepcopy(_authored_result_context());row=cases['actual'];z=row['physical_input'].zones[0]
    base=c['actual'].zones[0];zid=z.id
    assert base.internal_convective_fraction==.4
    applied=[.001]*8760  # Authored additional1W, not a new H/TV system-method proof.
    row['applied_recoveries_kwh'][zid]=applied
    row['systems']['recoverable_zone_kwh'][zid]=applied.copy()
    for source,final in zip(base.hours,z.hours):
        final.internal_gains_w=source.internal_gains_w+1.
        if source.internal_convective_fraction is not None:
            final.internal_convective_fraction=(source.internal_gains_w*source.internal_convective_fraction+.4)/(source.internal_gains_w+1.)
    row['thermal']['input_sha256']=hashlib.sha256(row['physical_input'].model_dump_json().encode()).hexdigest()
    review=actual_accept.evaluate(cfg,c,cases)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    assert review['coupled_gain_binding_verified'] is True
    assert review['whole_room_solver_verified'] is False


@pytest.mark.parametrize('mutation',['physical_source','component_eta','role','clock_bool','clock_float',
    'warmup_float','missing_hour','climate','physical_flow','flow_order','C','fan_count','fan_SFP',
    'missing_component','legacy_method','core_impossible_heat','nonres_unit','unit_extra_fan_heat',
    'missing_zero_treatment_source'])
def test_stale_or_unsupported_actual_context_cannot_be_overridden_by_cached_approval(mutation):
    standard='EN308_core' if mutation=='core_impossible_heat' else 'EN13141-7_unit'
    _,cfg,c=_context(standard);z=c['actual'].zones[0];zid=z.id;s=c['services']['zones'][zid]
    if mutation=='physical_source':z.passive_balanced_heat_recovery.component.source_basis.sha256='0'*64
    if mutation=='component_eta':z.passive_balanced_heat_recovery.component.design_temperature_efficiency=.5
    if mutation=='role':z.passive_balanced_heat_recovery.role='classification_reference'
    if mutation=='clock_bool':z.hours[744].month=True
    if mutation=='clock_float':z.hours[744].hour_ending=1.0
    if mutation=='warmup_float':z.warmup_hours=744.0
    if mutation=='missing_hour':z.hours.pop()
    if mutation=='climate':z.hours[744].temperature_c+=1
    if mutation=='physical_flow':z.hours[744].airflow_m3_h+=1
    if mutation=='flow_order':s['mechanical_flow_m3_h'][0],s['mechanical_flow_m3_h'][3]=s['mechanical_flow_m3_h'][3],s['mechanical_flow_m3_h'][0]
    if mutation=='C':z.air_capacity_wh_m3k=.33
    if mutation=='fan_count':s['fan_count']=1
    if mutation=='fan_SFP':s['fan_sfp_ws_m3']+=1
    if mutation=='missing_component':z.passive_balanced_heat_recovery=None
    if mutation=='legacy_method':
        cfg.zones[zid].passive_balanced_heat_recovery.method=passive.METHOD
        z.passive_balanced_heat_recovery.component.method=passive.METHOD
        c['configuration_sha256']=_cfg_hash(cfg)
    if mutation=='core_impossible_heat':
        for component in [cfg.zones[zid].passive_balanced_heat_recovery,z.passive_balanced_heat_recovery.component]:
            component.fan_heat_allocation.downstream_supply_fraction=.6
        c['configuration_sha256']=_cfg_hash(cfg)
    if mutation=='nonres_unit':
        cfg.zones[zid].residential=False;s['residential']=False;c['configuration_sha256']=_cfg_hash(cfg)
    if mutation=='unit_extra_fan_heat':
        for component in [cfg.zones[zid].passive_balanced_heat_recovery,z.passive_balanced_heat_recovery.component]:
            component.fan_heat_allocation.downstream_supply_fraction=.1
        c['configuration_sha256']=_cfg_hash(cfg)
    if mutation=='missing_zero_treatment_source':
        cfg.zones[zid].passive_balanced_heat_recovery.zero_other_treatments_basis=None
        c['configuration_sha256']=_cfg_hash(cfg)
    c['actual_ventilation_accepted']=True;c['current_AHU_source_reviewed']=True
    review=actual_accept.evaluate(cfg,c)
    assert review['status']!='verified_component_for_declared_scope',(mutation,review)


@pytest.mark.parametrize('mutation',['result_hash','implementation','physical_source','temperature','supply',
    'fan_same_total_wrong_hour','fan_count','carrier','negative_carrier_compensation',
    'negative_numpy_carrier_compensation','annual_only',
    'missing_hour','bool_clock','monthly','mode','quality','gain_amount','gain_mixture','recovery_closure'])
def test_stale_or_unbalanced_results_reject_even_equal_annual_totals(mutation):
    cfg,c,cases=deepcopy(_authored_result_context());row=cases['actual'];zid=row['physical_input'].zones[0].id
    t=row['thermal'];s=row['systems'];audit=t['passive_heat_recovery_audit'][zid]
    if mutation=='result_hash':t['input_sha256']='0'*64
    if mutation=='implementation':t['implementation_sha256']='0'*64
    if mutation=='physical_source':row['physical_input'].source_basis.sha256='0'*64
    if mutation=='temperature':t['hourly'][0]['zones'][zid]['air_temperature_c']=float('nan')
    if mutation=='supply':t['hourly'][0]['zones'][zid]['passive_supply_temperature_c']+=1
    if mutation=='fan_same_total_wrong_hour':s['hourly'][0]['ventilation_kwh'],s['hourly'][3]['ventilation_kwh']=s['hourly'][3]['ventilation_kwh'],s['hourly'][0]['ventilation_kwh']
    if mutation=='fan_count':audit['fan_ledger_context']['fan_count']=1
    if mutation=='carrier':s['carrier_end_uses_kwh']['gas']['ventilation']=1.
    if mutation=='negative_carrier_compensation':
        total=s['end_uses']['ventilation'];s['carrier_end_uses_kwh']['electricity']['ventilation']=-1.
        s['carrier_end_uses_kwh'].setdefault('onsite_solar',{})['ventilation']=total+1.
    if mutation=='negative_numpy_carrier_compensation':
        total=s['end_uses']['ventilation'];s['carrier_end_uses_kwh']['electricity']['ventilation']=np.float64(-1.)
        s['carrier_end_uses_kwh'].setdefault('onsite_solar',{})['ventilation']=np.float64(total+1.)
    if mutation=='annual_only':s['end_uses']['ventilation']+=1
    if mutation=='missing_hour':s['hourly'].pop()
    if mutation=='bool_clock':s['hourly'][0]['hour_of_year']=True
    if mutation=='monthly':t['boundary_flow_audit']['monthly'][0]['ventilation_net_kwh']+=1
    if mutation=='mode':t['monthly_zone_balance']['zones'][zid][0]['modes']['heating']['ventilation_loss_kwh']=1.
    if mutation=='quality':audit['selected_standard']['quality_control']['duct_heat_loss_kwh']=None
    if mutation=='gain_amount':row['physical_input'].zones[0].hours[744].internal_gains_w+=1
    if mutation=='gain_mixture':row['physical_input'].zones[0].hours[744].internal_convective_fraction=.9
    if mutation in ('gain_amount','gain_mixture'):
        t['input_sha256']=hashlib.sha256(row['physical_input'].model_dump_json().encode()).hexdigest()
    if mutation=='recovery_closure':s['recoverable_zone_kwh'][zid][0]=.01
    review=actual_accept.evaluate(cfg,c,cases)
    assert review['status']!='verified_component_for_declared_scope',(mutation,review)
