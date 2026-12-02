"""Altitude changes pressure, donor mass and reference volumes consistently."""
import copy

import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend import penb_pressure_airflow as pressure


BASIS=dict(title='Synthetic pressure network',edition='Analytical conservation case',
    sha256='c'*64,locator='Symmetric equal-temperature wind paths; declared common reference density')


def case():
    return dict(envelope=dict(method='EN16798-7:2017-explicit-envelope-leaks',source_basis=BASIS,
        n50_air_changes_h=.6,air_volume_m3=200,exponent=2/3,
        paths=[dict(id='wind',fraction=.5,height_m=0,wind_pressure_coefficient=1),
            dict(id='lee',fraction=.5,height_m=0,wind_pressure_coefficient=-1)],
        other_pressure_dependent_paths_absent_confirmed=True),
        hours=[dict(outdoor_c=20,indoor_c=20,site_wind_m_s=4,
            other_supply_reference_m3_h=0,other_extract_reference_m3_h=0)])


def altitude(raw,height):
    changed=copy.deepcopy(raw)
    changed['envelope']['altitude_density']=dict(method='EN16798-7:2017-table-11-altitude',altitude_m=height,
        source_basis=BASIS,same_reference_density_for_known_flows_confirmed=True)
    return changed


def calculate(raw):return pressure.calculate(pressure.Request.model_validate(raw))


def test_zero_altitude_preserves_all_previous_physical_results():
    original=calculate(case());zero=calculate(altitude(case(),0))
    assert zero['reference_density_kg_m3']==original['reference_density_kg_m3']==1.204
    assert zero['hourly']==original['hourly']


def test_altitude_wind_flow_and_heat_follow_independent_power_scaling():
    sea=calculate(case());high=calculate(altitude(case(),300));h=high['hourly'][0]
    density_ratio=high['reference_density_kg_m3']/sea['reference_density_kg_m3']
    # Eliminate pressure by symmetry: q=C/2*(rho*v²/2)^(2/3).
    # Incoming MASS has one additional factor of rho; this distinguishes a
    # physically consistent implementation from only scaling the final flow.
    assert h['reference_pressure_pa']==pytest.approx(0,abs=1e-10)
    assert h['infiltration_m3_h']/sea['hourly'][0]['infiltration_m3_h']==pytest.approx(density_ratio**(2/3))
    assert h['infiltration_mass_kg_h']/sea['hourly'][0]['infiltration_mass_kg_h']==pytest.approx(density_ratio**(5/3))
    assert h['infiltration_heat_transfer_w_k']==pytest.approx(h['infiltration_mass_kg_h']*.279)
    assert h['infiltration_equivalent_reference_m3_h']==pytest.approx(h['infiltration_m3_h'])
    assert h['mass_balance_error_kg_h']<1e-8
    assert 1.17<high['reference_density_kg_m3']<1.171
    assert not high['can_issue']


def test_stack_and_known_flows_use_same_declared_reference_density():
    raw=altitude(case(),300)
    raw['envelope']['paths']=[dict(id='leak',fraction=1,height_m=0,wind_pressure_coefficient=0)]
    raw['hours'][0].update(outdoor_c=-10,other_supply_reference_m3_h=120)
    r=calculate(raw);h=r['hourly'][0]
    assert h['reference_pressure_pa']==pytest.approx(50,abs=1e-8)
    assert h['exfiltration_m3_h']==pytest.approx(120)
    assert h['exfiltration_mass_kg_h']==pytest.approx(120*r['reference_density_kg_m3'])
    assert h['mass_balance_error_kg_h']<1e-8


def test_api_requires_altitude_source_and_common_reference_flow_confirmation():
    client=TestClient(app,base_url='http://127.0.0.1')
    raw=altitude(case(),300)
    result=client.post('/api/penb/ventilation/pressure',json=raw)
    assert result.status_code==200,result.text
    assert result.json()==calculate(raw)
    del raw['envelope']['altitude_density']['same_reference_density_for_known_flows_confirmed']
    assert client.post('/api/penb/ventilation/pressure',json=raw).status_code==422
    raw=altitude(case(),300);del raw['envelope']['altitude_density']['source_basis']
    assert client.post('/api/penb/ventilation/pressure',json=raw).status_code==422


def test_rd1_airflow_adapter_uses_source_n50_and_preserves_unresolved_differences():
    from scripts import validate_penb_deksoft_airflow as replay
    source=replay.extract_inputs()
    # The selected radio contains "1"; its associated number contains n50=.6.
    assert source['n50_h']==.6
    assert sum(s['area_m2'] for s in source['facade'])==pytest.approx(151.8)
    assert sum(s['area_m2'] for s in source['roof'])==pytest.approx(122)
    base=replay.predict(replay.requests(source))
    double=copy.deepcopy(source);double['n50_h']*=2
    changed=replay.predict(replay.requests(double))
    for mode in base:
        for before,after in zip(base[mode]['hourly'],changed[mode]['hourly']):
            assert after['reference_pressure_pa']==pytest.approx(before['reference_pressure_pa'])
            assert after['infiltration_equivalent_reference_m3_h']==pytest.approx(2*before['infiltration_equivalent_reference_m3_h'])
    result=replay.run()
    assert result['first_divergence']['metric']=='pressure.month1'
    assert result['first_divergence']['strict_status']=='fail'
    assert abs(result['first_divergence']['difference'])>.03
    assert not result['altitude_sensitivity_300m']['accepted_as_case_input']
    assert not result['monthly_normative_method_validated'] and not result['can_issue']
