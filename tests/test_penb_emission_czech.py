"""Current A24 exact floor/control row with unchanged native8760 need and PV."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend import epb_building as m2
from backend import penb_emission_czech as floor
from backend import penb_assessment_calc,penb_systems
from test_penb_emission_period_acceptance import input_case
from test_penb_emission_m2 import BASIS


def evidence(**updates):
    return dict(method=floor.METHOD,source_basis=BASIS,selection_basis=dict(BASIS,
        title='Current ČSN730331-1:2020 selected A24 wet-floor/reference-room row',
        edition='2020',locator='A.1.4 printed21; TableA24 printed22'),
        served_zone_ids=['Z1'],emitter='wet_hydronic_floor',controller='reference_room',**updates)


def source_case():
    cfg,compiled=input_case()
    cfg.heating_emission=None
    cfg.heating.emission_efficiency=.83
    cfg.heating.auxiliary_active_w=13.6
    cfg.heating_emission_factor=floor.FloorEmissionEvidence.model_validate(evidence())
    cfg.pv.capacity_kwp=3.8
    return cfg,compiled


@pytest.fixture(scope='module')
def case():
    cfg,compiled=source_case();physical=compiled['actual'];services=compiled['services']
    cases={'actual':penb_assessment_calc.coupled_systems(physical,services,cfg)}
    for key,role in [('reference','classification'),('reference_requirement','requirement')]:
        cases[key]=penb_assessment_calc.coupled_systems(physical,services,cfg,
            is_reference=True,reference_purpose=role)
    return cfg,compiled,cases


def test_exact_current_floor_row_uses_native_hourly_need_and_allows_PV(case,monkeypatch):
    def forbidden(*a,**k):pytest.fail('Independent review must not call a thermal/service solver.')
    monkeypatch.setattr(m2,'calculate',forbidden)
    monkeypatch.setattr(penb_systems,'calculate',forbidden)
    r=floor.evaluate(*case)
    assert r['source_bound_hourly_factor_verified'],r['reasons']
    assert r['scope']=='CSN730331_2020_A24_wet_floor_reference_room_hourly_factor'
    assert r['actual_transfer']['efficiency']==.83
    assert r['actual_transfer']['annual_gas_input_kwh']==pytest.approx(20*100/13*8.760/.83/.9/.9,abs=1e-7)
    assert r['actual_transfer']['annual_auxiliary_electricity_kwh']==pytest.approx(.0136*8760)
    assert r['references']['classification']['efficiency']==.88
    assert r['references']['requirement']['efficiency']==.88
    assert r['native_hourly_need_preserved'] and not r['monthly_disaggregation_used']
    assert not r['literal_EN15316_2_hourly_Eq20_used']
    assert not r['PV_method_accepted'] and not r['whole_PENB_accepted'] and not r['can_issue']
    assert not r['actual_transfer']['auxiliary_source_or_reference_normative_acceptance']
    assert case[0].pv.capacity_kwp==3.8
    assert all('heating_emission_pair' not in row for row in case[2].values())


def test_source_preview_never_accepts_an_uncomputed_factor(case,monkeypatch):
    monkeypatch.setattr(m2,'calculate',lambda *a,**k:pytest.fail('No PDE in preview.'))
    r=floor.evaluate(*case[:2])
    assert r['input_binding_verified'] and r['source_row_and_configuration_verified']
    assert not r['source_bound_hourly_factor_verified'] and r['phase']=='input'


@pytest.mark.parametrize('change',['eta','emitter','controller','missing_controller','duplicate_zone','missing_zone','unknown_zone'])
def test_source_row_requires_exact_declared_physical_and_control_conditions(change):
    cfg,_=source_case();raw=evidence()
    if change=='eta':cfg.heating.emission_efficiency=.88
    elif change=='emitter':raw['emitter']='dry_floor'
    elif change=='controller':raw['controller']='room_PI'
    elif change=='missing_controller':raw.pop('controller')
    elif change=='duplicate_zone':raw['served_zone_ids']=['Z1','Z1']
    elif change=='missing_zone':raw['served_zone_ids']=[]
    elif change=='unknown_zone':raw['served_zone_ids']=['another-zone']
    with pytest.raises((ValueError,ValidationError)):
        cfg.heating_emission_factor=floor.FloorEmissionEvidence.model_validate(raw)
        floor.validate_configuration(cfg)


@pytest.mark.parametrize('change',['detailed','heatpump','recovery','circuits','supply'])
def test_duplicate_or_different_source_method_is_rejected(change):
    cfg,_=source_case()
    if change=='detailed':cfg.heating_emission=SimpleNamespace(method='duplicate')
    elif change=='heatpump':cfg.heating.kind='heat_pump'
    elif change=='recovery':cfg.heating.recoverable_distribution_fraction=.1
    elif change=='circuits':cfg.heating_circuits=[SimpleNamespace(id='detailed')]
    else:cfg.heating_supply=SimpleNamespace(id='detailed-plant')
    with pytest.raises(ValueError):floor.validate_configuration(cfg)


@pytest.mark.parametrize('mutation',['native_hash','native_total','origin_setpoint','thermal_clock',
    'hour_heat','annual_gas','zone_gas','monthly_gas','auxiliary','reference_heat',
    'reference_eta','reference_setpoint','missing_requirement','duplicate_correction'])
def test_changed_input_or_actual_reference_port_cannot_pass(case,mutation):
    cfg,compiled,cases=deepcopy(case);a=cases['actual']
    if mutation=='native_hash':a['thermal']['input_sha256']='f'*64
    elif mutation=='native_total':a['thermal']['annual_heating_need_kwh']+=1.
    elif mutation=='origin_setpoint':compiled['actual'].zones[0].hours[744].heating_setpoint_c+=.1
    elif mutation=='thermal_clock':a['thermal']['hours_calculated']=24
    elif mutation=='hour_heat':a['systems']['hourly'][0]['heating_kwh']+=.1
    elif mutation=='annual_gas':a['systems']['carrier_end_uses_kwh']['gas']['heating']+=1.
    elif mutation=='zone_gas':a['systems']['zones']['Z1']['heating_generator_input_kwh']+=1.
    elif mutation=='monthly_gas':a['systems']['monthly'][0]['carrier_end_uses_kwh']['gas']['heating']+=1.
    elif mutation=='auxiliary':a['systems']['auxiliary_by_end_use_kwh']['heating']+=1.
    elif mutation=='reference_heat':cases['reference']['systems']['hourly'][0]['heating_kwh']+=.1
    elif mutation=='reference_eta':
        # Wrong inherited0.83 has a genuine energy signature, irrespective
        # of any friendly reference label or caller approval field.
        cases['reference']['systems']['carrier_end_uses_kwh']['gas']['heating']*=.88/.83
    elif mutation=='reference_setpoint':cases['reference']['physical_input'].zones[0].hours[744].heating_setpoint_c+=.1
    elif mutation=='missing_requirement':cases.pop('reference_requirement')
    else:a['heating_emission_pair']={'method':'duplicate'}
    r=floor.evaluate(cfg,compiled,cases)
    assert not r['source_bound_hourly_factor_verified'],mutation
    assert r['reasons'] and not r['can_issue']


def test_resealed_nonattainment_cannot_be_accepted(case):
    cfg,compiled,cases=deepcopy(case)
    cases['actual']['thermal']['hourly'][0]['zones']['Z1']['operative_temperature_c']=19.9
    r=floor.evaluate(cfg,compiled,cases)
    assert r['actual_hourly_gas_transfer_verified'],r['reasons']
    assert not r['actual_original_target_attained'] and not r['source_bound_hourly_factor_verified']


def test_absent_source_evidence_preserves_legacy_nonapplicable_shape():
    assert floor.validate_configuration(SimpleNamespace(heating_emission_factor=None)) is None
    assert floor.evaluate(SimpleNamespace(heating_emission_factor=None),{})==dict(
        applicable=False,not_applicable=True,phase='not_applicable',reasons=[],can_issue=False)
