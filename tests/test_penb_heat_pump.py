"""Current continuous-modulation branch, explicit limits and whole ledger."""
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_heat_pump as hp,penb_systems
from backend.penb_assessment_models import HeatingSource,HeatingSupply
from backend.app import app
from test_penb_assessment import service_fixture

BASIS=dict(title='Synthetic controlled operating points',edition='2026 test of reviewed2017equations',sha256='a'*64,
    locator='CurrentČSN509871 equations18–24,31–32; numerical check, not a normative published case')


def profile(**changes):
    point=dict(source_inlet_c=7.,condenser_outlet_c=35.,full_load_output_kw=6.,full_load_cop=3.,
        minimum_continuous_load_ratio=.25,included_auxiliary_kw=.1,powered=True)
    point.update(changes)
    return hp.Profile(method='EN15316-4-2:2017-A-continuous-electric-18-24-31-32',
        scope='dedicated_heating_continuous_modulation_no_cycling_no_storage',source_basis=BASIS,
        performance_at_actual_conditions_basis=BASIS,no_additional_generation_losses_confirmed=True,
        no_external_auxiliary_inside_this_profile_confirmed=True,idle_losses_outside_conditioned_zones_confirmed=True,points=point)


@pytest.mark.parametrize('load,expected',[(6,2),(1.5,.5),(3,17/18)])
def test_independent_rational_modulation_anchors_and_first_law(load,expected):
    r=hp.evaluate(profile(),[load])
    assert r['electricity_input_kwh'][0]==pytest.approx(expected,abs=1e-12)
    assert r['source_heat_kwh'][0]+r['electricity_input_kwh'][0]==pytest.approx(load)
    assert r['included_auxiliary_electricity_kwh'][0]==.1
    assert r['maximum_energy_balance_error_kwh']<1e-12
    assert r['auxiliary_is_nonadditive_part_of_electricity'] and not r['can_issue']


def test_zero_load_powered_is_a_real_loss_and_disconnected_uses_zero():
    a=hp.evaluate(profile(),[0]);b=hp.evaluate(profile(powered=False),[0])
    assert a['electricity_input_kwh'][0]==a['generation_loss_kwh'][0]==.1
    assert a['source_heat_kwh'][0]==0 and a['modes']==['powered_idle']
    assert b['electricity_input_kwh'][0]==0 and b['modes']==['off']


@pytest.mark.parametrize('changes,load,match',[
    ({},.5,'cyklování'),({},6.01,'doložený výkon'),({'powered':False},3,'Vypnuté'),
    ({'included_auxiliary_kw':.6},3,'Rovnice19'),({'source_inlet_c':40},3,'teplotní zdvih')])
def test_no_clipping_or_constant_cop_fallback_for_unsupported_states(changes,load,match):
    with pytest.raises(ValueError,match=match):hp.evaluate(profile(**changes),[load])


def source():
    return HeatingSource(id='hp',source_basis=BASIS,dedicated_to_heating=True,kind='heat_pump',carrier='electricity',
        performance_basis='cop',performance=None,available_power_kw=6,auxiliary_active_w=0,
        auxiliary_operation='heat_pump_continuous_included_auxiliary',heat_pump_profile=profile())


def test_complete_annual_system_ledger_counts_included_auxiliary_only_once():
    cfg,services,thermal=service_fixture();cfg.heating.distribution_efficiency=1;cfg.heating.emission_efficiency=1
    cfg.heating.auxiliary_active_w=0
    cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source()])
    for hour in thermal['hourly']:hour['zones']['z']['power_w']=3000
    result=penb_systems.calculate(thermal,services,cfg)
    assert result['carriers']['electricity']==pytest.approx(8760*17/18)
    assert result['carriers']['ambient']==pytest.approx(8760*(3-17/18))
    assert result['annual_delivered_kwh']==pytest.approx(8760*3)
    detail=result['heating_source_dispatch']['sources'][0]['equipment_calculation']
    assert detail['included_nonadditive_auxiliary_kwh']==pytest.approx(876)
    assert not detail['complete_standard_accepted']


def test_wrong_source_kind_double_auxiliary_and_profile_axis_are_rejected():
    raw=source().model_dump(mode='json');raw['auxiliary_active_w']=10
    with pytest.raises(ValueError,match='podruhé'):HeatingSource.model_validate(raw)
    raw=source().model_dump(mode='json');raw['kind']='boiler'
    with pytest.raises(ValueError,match='elektrické tepelné'):HeatingSource.model_validate(raw)
    raw=source().model_dump(mode='json');raw['available_power_kw']=7
    with pytest.raises(ValueError,match='Dostupný výkon'):HeatingSource.model_validate(raw)
    raw=profile().model_dump(mode='json');raw['points']=[raw['points']]*2
    with pytest.raises(ValueError,match='8760'):hp.Profile.model_validate(raw)


def test_documented_hybrid_control_serves_small_loads_with_next_real_source():
    backup=HeatingSource(id='backup',source_basis=BASIS,dedicated_to_heating=True,kind='resistance',carrier='electricity',
        performance=1,performance_basis='delivered_heat_ratio',available_power_kw=10,auxiliary_active_w=0,
        auxiliary_operation='continuous_modulation_when_supplying')
    cfg=HeatingSupply(dispatch='priority',source_basis=BASIS,common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',
        sources=[source(),backup],below_minimum_heat_pump_control='use_following_sources',minimum_load_control_basis=BASIS)
    r=penb_systems.heating_supply(np.array([.5,3,7.]),cfg)
    assert [s['useful_output_kwh'] for s in r['sources']]==pytest.approx([9,1.5])
    assert r['carriers']['electricity'].sum()==pytest.approx(.1+.5+17/18+2+1)
    assert r['ambient'].sum()+r['generator_input'].sum()==pytest.approx(10.5+.1)
    assert r['sources'][0]['below_minimum_load_skipped_hours']==1
    assert r['maximum_unmet_kwh']==0
    cfg.sources=[source()]
    with pytest.raises(ValueError,match='nepokryjí'):penb_systems.heating_supply(np.array([.5]),cfg)


def test_minimum_load_dispatch_needs_an_actual_declared_priority_rule():
    raw=HeatingSupply(dispatch='priority',source_basis=BASIS,common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[source()]).model_dump(mode='json')
    raw['below_minimum_heat_pump_control']='use_following_sources'
    with pytest.raises(ValueError,match='doložené prioritní'):HeatingSupply.model_validate(raw)


def test_component_api_reports_scope_without_promoting_full_penb():
    body=dict(profile=profile().model_dump(mode='json'),required_output_kwh=[3,6,0])
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post('/api/penb/heat-pump/continuous',json=body)
        assert response.status_code==200,response.text
        r=response.json()
        assert r['period_totals_kwh']['electricity_input_kwh']==pytest.approx(17/18+2+.1)
        assert not r['part_load_cycling_implemented'] and not r['full_czech_penb_validated']


def test_short_intervals_scale_capacity_and_charge_powered_idle_once():
    point=profile().at(0)
    active=hp.evaluate_operating_interval(point,1.5,.5,0)
    idle=hp.evaluate_operating_interval(point,0.,.5,0)
    assert active[0]==pytest.approx((17/18)/2)
    assert active[1]==idle[1]==pytest.approx(.05)
    assert idle[0]==idle[3]==pytest.approx(.05)
    assert active[0]+active[2]==pytest.approx(1.5)
    with pytest.raises(ValueError,match='doložený výkon'):
        hp.evaluate_operating_interval(point,3.1,.5,0)
