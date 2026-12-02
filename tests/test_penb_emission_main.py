"""Selected paired annual port: analytic heat witness and adversarial binding.

Native M2 is real. A narrow service callback isolates fixed-point orchestration;
the root integration tests independently exercise the real full service ledger.
"""
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest

from backend import epb_building as m2, penb_emission_main as main, penb_systems
from test_penb_emission_m2 import request as analytic_request, BASIS


def configuration(**changes):
    request=analytic_request()
    spec=main.HeatingEmission(method=main.METHOD,source_basis=BASIS,
        zone_id='Z1',period_id='analytic-standard-year',corrections=request.emission.corrections,
        nominal_useful_output_kw=1.,convective_fraction=1.,convective_fraction_basis=BASIS,
        auxiliary_absence_basis=BASIS,reference_policy=main.REFERENCE_POLICY,
        reference_policy_basis=BASIS)
    zone=SimpleNamespace(heating_enabled=True,cooling_enabled=False,
        heating_convective_fraction=1.,pressure_infiltration=None,
        ventilation_supply_profile=None,passive_balanced_heat_recovery=None,
        heat_recovery_efficiency=0.)
    c=SimpleNamespace(heating_emission=spec,zones={'Z1':zone},
        heating=SimpleNamespace(kind='boiler',emission_efficiency=1.),
        pv=SimpleNamespace(thermal_preheater=None),directed_airflow=None,
        ground_slabs={},ground_assemblies={},ground_basements={},ground_hourly_interfaces={})
    for key,value in changes.items():setattr(c,key,value)
    return c


def recoverable_case(original,gains,configuration):
    raw=original.model_dump(mode='json')
    for z in raw['zones']:
        for i,h in enumerate(z['hours']):
            h['internal_gains_w']+=float(gains[z['id']][(i-744)%8760])*1000.
    return m2.Building.model_validate(raw)


def forbidden_legacy(*args,**kwargs):
    pytest.fail('The selected actual paired method must not fall back to the legacy eta calculation.')


@pytest.fixture(scope='module')
def native_pair():
    cfg=configuration();physical=analytic_request().physical
    request=main.prepare_request(physical,cfg)
    return cfg,physical,main._bind_pair(main.bridge.calculate(request),request,cfg,physical)


def test_true_native_service_port_matches_independent_operative_circuit(native_pair):
    cfg,physical,pair=native_pair
    before=deepcopy(pair)
    port=main.service_input(pair['thermal_results']['original'],cfg,pair)
    # H(Top)=100/13W/K; original20C, equivalent21.3C, embedded0.4K.
    expected_need=20.*100/13*8.760
    expected_input=21.7*100/13*8.760
    assert sum(port['emitter_input_kwh']['Z1'])==pytest.approx(expected_input,abs=1e-7)
    audit=port['audit']
    assert audit['original_need_kwh']==pytest.approx(expected_need,abs=1e-7)
    assert audit['required_emission_input_kwh']==pytest.approx(expected_input,abs=1e-7)
    assert audit['emission_loss_kwh']==pytest.approx(expected_input-expected_need,abs=1e-7)
    assert audit['equivalent_efficiency']==pytest.approx(20/21.7,abs=1e-10)
    assert audit['original_target_attainment']['hours']==0
    assert audit['adjusted_target_attainment']['hours']==0
    assert audit['legacy_eta_replaced'] and audit['native_pair_rows_recomputed']
    assert not audit['emission_loss_added_as_room_gain']
    assert not audit['whole_PENB_accepted'] and not audit['can_issue']
    assert pair==before


@pytest.mark.parametrize('mutation',[
    'configuration','physical','adjusted_physical','emission_row','emission_total',
    'original_native_power','adjusted_native_power','runtime','clock','binding','receipt','method'])
def test_port_rejects_changed_source_or_result_instead_of_accepting_a_scalar(native_pair,mutation):
    cfg,_,pair=native_pair;cfg=deepcopy(cfg);pair=deepcopy(pair)
    if mutation=='configuration':cfg.heating_emission.corrections.control_accuracy_k+=.1
    elif mutation=='physical':pair['physical_inputs']['original']['zones'][0]['hours'][744]['temperature_c']=1.
    elif mutation=='adjusted_physical':pair['physical_inputs']['adjusted']['zones'][0]['hours'][744]['heating_setpoint_c']=22.
    elif mutation=='emission_row':pair['emission']['hourly'][0]['required_emission_input_kwh']+=.1
    elif mutation=='emission_total':pair['emission']['totals']['required_emission_input_kwh']+=.1
    elif mutation=='original_native_power':pair['thermal_results']['original']['hourly'][0]['zones']['Z1']['power_w']+=1.
    elif mutation=='adjusted_native_power':pair['thermal_results']['adjusted']['hourly'][0]['zones']['Z1']['power_w']+=1.
    elif mutation=='runtime':pair['thermal_results']['original']['implementation_sha256']='f'*64
    elif mutation=='clock':pair['physical_inputs']['original']['zones'][0]['hours'][744]['hour_ending']=2
    elif mutation=='receipt':pair['source_receipt']['native_M2_calls']=1
    elif mutation=='method':pair['method']='other-method'
    else:pair['project_binding']['configuration_emission_sha256']='f'*64
    with pytest.raises(ValueError):main.service_input(pair['thermal_results']['original'],cfg,pair)


def test_adjusted_M2_is_not_misreported_as_original_useful_need(native_pair):
    cfg,_,pair=native_pair
    with pytest.raises(ValueError,match='Canonical useful heating need'):
        main.service_input(pair['thermal_results']['adjusted'],cfg,pair)


@pytest.mark.parametrize('mutation',['eta','cooling','zone','ground','network','pressure','supply','passive','scalar_HR','mechanical','fraction','thermal_preheater'])
def test_unsupported_or_duplicate_inputs_fail_before_any_PDE(monkeypatch,mutation):
    cfg=configuration()
    if mutation=='eta':cfg.heating.emission_efficiency=.88
    elif mutation=='cooling':cfg.zones['Z1'].cooling_enabled=True
    elif mutation=='zone':cfg.zones['other']=cfg.zones['Z1']
    elif mutation=='ground':cfg.ground_basements={'Z1':object()}
    elif mutation=='network':cfg.directed_airflow=object()
    elif mutation=='pressure':cfg.zones['Z1'].pressure_infiltration=object()
    elif mutation=='supply':cfg.zones['Z1'].ventilation_supply_profile=object()
    elif mutation=='passive':cfg.zones['Z1'].passive_balanced_heat_recovery=object()
    elif mutation=='scalar_HR':cfg.zones['Z1'].heat_recovery_efficiency=.5
    elif mutation=='mechanical':cfg.zones['Z1'].mechanical_ventilation=True
    elif mutation=='fraction':cfg.zones['Z1'].heating_convective_fraction=.4
    else:cfg.pv.thermal_preheater=object()
    monkeypatch.setattr(m2,'calculate',lambda *a,**kw:pytest.fail('Invalid input must fail before native M2.'))
    with pytest.raises(ValueError):main.prepare_request(analytic_request().physical,cfg)


def test_reference_delegates_prescribed_independent_policy_without_actual_corrections():
    cfg=configuration();seen=[]
    def legacy(case,services,c,**kwargs):
        seen.append(kwargs);return dict(thermal={'unchanged':'legacy'},systems={'unchanged':'legacy'})
    for role in ('classification','requirement'):
        result=main.coupled_systems(object(),{},cfg,legacy_calculator=legacy,
            recoverable_case=None,recovery_audit=None,is_reference=True,reference_purpose=role)
        assert result['thermal']=={'unchanged':'legacy'}
        assert result['systems']['unchanged']=='legacy'
        policy=result['heating_emission_reference_policy']
        assert policy['prescribed_emission_efficiency']==.88
        assert policy['actual_corrections_applied'] is False
        assert policy['purpose']==role
        assert 'heating_emission_pair' not in result
    assert seen==[dict(is_reference=True,reference_purpose=r,progress=None) for r in ('classification','requirement')]


def test_absent_optin_preserves_exact_legacy_result_object():
    c=configuration(heating_emission=None);result={'unmodified':['sentinel']}
    out=main.coupled_systems(None,None,c,legacy_calculator=lambda *a,**kw:result,
        recoverable_case=None,recovery_audit=None)
    assert out is result


def test_air_emission_main_requires_own_temperature_semantics_and_attainment_uses_selected_variable():
    from backend.penb_temperature_control import TemperatureControl
    cfg=configuration();cfg.zones['Z1'].temperature_control=TemperatureControl(kind='air',source_basis=BASIS)
    physical=analytic_request().physical;physical.zones[0].temperature_control=cfg.zones['Z1'].temperature_control
    with pytest.raises(ValueError,match='equivalent_temperature_control'):
        main.prepare_request(physical,cfg)
    cfg.heating_emission.equivalent_temperature_control=TemperatureControl(kind='operative',source_basis=BASIS)
    with pytest.raises(ValueError,match='different meanings'):
        main.prepare_request(physical,cfg)
    cfg.heating_emission.equivalent_temperature_control=cfg.zones['Z1'].temperature_control
    request=main.prepare_request(physical,cfg);pair=main._bind_pair(main.bridge.calculate(request),request,cfg,physical)
    port=main.service_input(pair['thermal_results']['original'],cfg,pair)
    assert port['audit']['original_need_kwh']==pytest.approx(20.*20/3*8.760,abs=1e-7)
    assert port['audit']['required_emission_input_kwh']==pytest.approx(21.7*20/3*8.760,abs=1e-7)
    assert port['audit']['original_target_attainment']['hours']==0
    assert port['audit']['adjusted_target_attainment']['hours']==0
    assert port['audit']['original_target_attainment']['attained_air_temperature_used']


def test_feedback_cannot_change_the_original_physical_source(monkeypatch):
    cfg=configuration();physical=analytic_request().physical
    def wrong(original,gains,c):
        raw=original.model_dump(mode='json')
        raw['zones'][0]['thermal_bridges_w_k']+=1.
        return m2.Building.model_validate(raw)
    monkeypatch.setattr(m2,'calculate',lambda *a,**kw:pytest.fail('Wrong physical recovery must precede native M2.'))
    with pytest.raises(ValueError,match='non-recovery physical'):
        main.coupled_systems(physical,{},cfg,legacy_calculator=forbidden_legacy,
            recoverable_case=wrong,recovery_audit=None)


@pytest.mark.parametrize('exterior',[21.3,22.])
def test_nonzero_embedded_main_domain_rejects_equal_or_warmer_active_hour_before_PDE(monkeypatch,exterior):
    cfg=configuration();raw=analytic_request().physical.model_dump(mode='json')
    raw['zones'][0]['hours'][744]['temperature_c']=exterior
    physical=m2.Building.model_validate(raw)
    monkeypatch.setattr(m2,'calculate',lambda *a,**kw:pytest.fail('Unsupported Eq20 annual domain must reject before native M2.'))
    with pytest.raises(ValueError,match='Nonzero embedded Eq20 outside currently supported main annual domain'):
        main.prepare_request(physical,cfg)


def test_explicit_zero_embedded_or_inactive_warm_hour_does_not_require_an_Eq20_denominator(monkeypatch):
    cfg=configuration();raw=analytic_request().physical.model_dump(mode='json')
    raw['zones'][0]['hours'][744]['temperature_c']=22.
    physical=m2.Building.model_validate(raw)
    monkeypatch.setattr(m2,'calculate',lambda *a,**kw:pytest.fail('Domain preflight never runs native M2.'))
    cfg.heating_emission.corrections.embedded_k=0.
    assert main.prepare_request(physical,cfg).emission.corrections.embedded_k==0.
    cfg.heating_emission.corrections.embedded_k=.4
    raw['zones'][0]['hours'][744]['heating_enabled']=False
    assert main.prepare_request(m2.Building.model_validate(raw),cfg).emission.corrections.embedded_k==.4


def test_fixed_point_recomputes_both_native_passes_with_identical_current_gains(monkeypatch):
    cfg=configuration();physical=analytic_request().physical;seen=[]
    calculate=main.bridge.calculate
    def paired(request):
        out=calculate(request)
        seen.append(([h.internal_gains_w for h in request.physical.zones[0].hours],out))
        return out
    monkeypatch.setattr(main.bridge,'calculate',paired)
    calls=[]
    def services(thermal,source,c,**kwargs):
        port=main.service_input(thermal,c,kwargs['heating_emission'])
        calls.append(port)
        return dict(recoverable_zone_kwh={'Z1':[.001]*8760})
    monkeypatch.setattr(penb_systems,'calculate',services)
    result=main.coupled_systems(physical,{},cfg,legacy_calculator=forbidden_legacy,
        recoverable_case=recoverable_case,recovery_audit=lambda a,b,g:dict(test_mix='declared'))
    assert result['recoverable_loss_iterations']==2
    assert len(seen)==2 and len(calls)==2
    assert set(seen[0][0])=={0.}
    assert set(seen[1][0])=={1.}
    assert result['applied_recoveries_kwh']=={'Z1':[.001]*8760}
    assert result['thermal'] is result['heating_emission_pair']['thermal_results']['original']
    assert [h.internal_gains_w for h in result['physical_input'].zones[0].hours]==[1.]*9504
    assert result['maximum_recoverable_iteration_difference_kwh']==0
    assert result['internal_gain_recovery_audit']==dict(test_mix='declared')
    # For every iteration the bridge proves the only physical delta is the
    # heating setpoint; all service gains are present in BOTH native passes.
    assert all(pair['source_receipt']['only_heating_setpoints_changed'] for _,pair in seen)
