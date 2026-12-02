"""Independent9504-step source -> actual native room pressure/heat witness.

An authored component network, not a real-property or whole-PENB campaign.
"""
import hashlib
from copy import deepcopy
import pytest
from backend import epb_building as b,penb_detailed_ahu_models as models,penb_detailed_ahu_annual as annual
from backend.penb_active_ahu_models import digest
from test_penb_detailed_ahu_core import source


def attach(case,result):
    raw=case.model_dump(mode='json')
    for z in raw['zones']:
        p=result['bound_supply_by_zone'].get(z['id'])
        if p is None:continue
        z['active_ahu_supply']=p.model_dump(mode='json')
        for n,h in enumerate(z['hours']):
            k=(n-744)%8760;h['airflow_m3_h']=p.eligible_flow_m3_h[k]+p.unrecovered_flow_m3_h[k]
    return b.Building.model_validate(raw)


@pytest.fixture(scope='module')
def executed():
    physical,p,s=source();before=physical.model_dump_json(),p.model_dump_json(),deepcopy(s)
    thermal=b.calculate(physical,include_hourly=True)
    first=annual.calculate(p,case=physical,thermal=thermal,services=s,role='actual')
    applied=attach(physical,first);actual=b.calculate(applied,include_hourly=True)
    raw=p.model_dump(mode='json');raw['physical_input_sha256']=hashlib.sha256(applied.model_dump_json().encode()).hexdigest()
    current=annual.calculate(models.AnnualDetailedAHU.model_validate(raw),case=applied,thermal=actual,services=s,role='actual',source_origin_profile_sha256=digest(p.model_dump(mode='json')))
    assert (physical.model_dump_json(),p.model_dump_json(),s)==before
    return physical,p,s,first,applied,actual,current


def test_actual_native_year_has_real_makeup_heat_and_retains_passive_background(executed):
    physical,p,s,first,applied,thermal,current=executed
    expected=10*1.204*.279*10.+5*.34*10.
    assert thermal['annual_heating_need_kwh']==pytest.approx(expected*8.760,abs=2e-6)
    for row in thermal['hourly']:
        assert row['zones']['Z1']['power_w']==pytest.approx(10*1.204*.279*10.,abs=1e-7)
        assert row['zones']['Z2']['power_w']==pytest.approx(0.,abs=1e-7)
        assert row['zones']['Z3']['power_w']==pytest.approx(5*.34*10.,abs=1e-7)
    assert applied.zones[2].active_ahu_supply.eligible_flow_m3_h[0]==pytest.approx(1.)
    assert applied.zones[2].active_ahu_supply.unrecovered_flow_m3_h[0]==5.
    assert not s['zones']['Z3']['mechanical_ventilation']and s['zones']['Z3']['fan_count']==0
    assert thermal['maximum_whole_zone_balance_error_w']<1e-7
    assert current['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-12


def test_annual_source_and_fans_use_the_actual_unit_flow_once_including_external_leak(executed):
    physical,p,s,first,applied,thermal,r=executed
    actual=r['detailed_device_records']['U1']
    assert len(actual)==8760
    assert sum(u['served_heating_kwh']for u in actual)==pytest.approx(1.204*47*.000279*10.*8760,abs=1e-6)
    assert sum(r['fan_electricity_by_zone_kwh']['Z1'])==pytest.approx((47+48)*800/3600000*8760,abs=1e-7)
    assert all(v==0. for v in r['fan_electricity_by_zone_kwh']['Z2']+r['fan_electricity_by_zone_kwh']['Z3'])
    assert r['zones']['Z1']['annual']['served_heating_kwh']==pytest.approx(1.204*47*.000279*10.*8760,abs=1e-7)
    assert r['zones']['Z2']['annual']['served_heating_kwh']==r['zones']['Z3']['annual']['served_heating_kwh']==0.
    assert r['zones']['Z1']['room_state_does_not_duplicate_physical_device']
    assert r['all_requested_states_met']and r['requirements']==[]
    assert not r['can_issue']


def test_every_hour_matches_independent_frozen_previous_room_water_recurrences(executed):
    physical,p,s,first,applied,thermal,r=executed
    old={'Z1':.006,'Z2':.008,'Z3':.005}
    for n in range(9504):
        k=(n-744)%8760;row=r['zones']['Z1']['hourly'][k]
        xe=row['actual_zone']['outdoor_humidity_ratio_kg_kg']
        new={'Z1':(100*old['Z1']+20*xe)/120.,'Z2':(100*old['Z2']+30*xe)/130.,'Z3':(100*old['Z3']+6*xe)/106.}
        if n>=744:
            for zid,x in new.items():assert r['zones'][zid]['hourly'][k]['actual_zone']['actual_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-12)
        old=new
    assert all(z['moisture_steps']==9504 for z in r['zones'].values())


@pytest.mark.parametrize('fault',['role','weather','volume','missing_background','fake_flow_port','wrong_source','terminal_requirement','false_mechanical_flag'])
def test_current_source_context_cannot_be_replaced_or_guessed(executed,fault):
    physical,p,s,first,applied,thermal,current=executed;raw=p.model_dump(mode='json');c=applied;meta=deepcopy(s);role='actual'
    raw['physical_input_sha256']=hashlib.sha256(c.model_dump_json().encode()).hexdigest()
    if fault=='role':role='classification'
    elif fault=='weather':t=dict(thermal,input_sha256='d'*64)
    elif fault=='volume':raw['zones'][0]['air_volume_m3']=101.
    elif fault=='missing_background':raw['zones'][2]['balanced_outdoor_background_m3_h']=[0.]*8760
    elif fault=='fake_flow_port':
        pr=c.model_dump(mode='json');pr['zones'][0]['active_ahu_supply']['duct_pressure_airflow']['hourly_flow_recipe_sha256']='d'*64
        c=b.Building.model_validate(pr);raw['physical_input_sha256']=hashlib.sha256(c.model_dump_json().encode()).hexdigest();t=dict(thermal,input_sha256=raw['physical_input_sha256'])
    elif fault=='wrong_source':raw['services_sha256']='d'*64
    elif fault=='terminal_requirement':raw['devices'][0]['network']['terminals'][0]['requested_supply_flow_m3_h']=[11.]*8760
    elif fault=='false_mechanical_flag':meta['zones']['Z1']['mechanical_ventilation']=1
    if fault not in {'weather','fake_flow_port'}:t=thermal
    with pytest.raises(ValueError):annual.calculate(models.AnnualDetailedAHU.model_validate(raw),case=c,thermal=t,services=meta,role=role,source_origin_profile_sha256=digest(p.model_dump(mode='json')))
