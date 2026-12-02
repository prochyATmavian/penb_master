"""Independent literal §7 decisions, exact boundaries and API transport."""
import pytest
from fastapi.testclient import TestClient
from backend.app import app
from backend.penb_measures import Alternative,calculate
BASIS=dict(title='SYNTHETIC documented comparison',edition='2026 test',sha256='a'*64,locator='explicit case study')

def case(system='heat_pump',payback=10,lifetime=15):
 return dict(id='SYNTHETIC',system=system,technically_feasible=True,technical_basis=BASIS,
  economics=dict(comparison='non_alternative_replacement' if system=='district_heat' else 'alternative_investment',investment_czk=payback*10000,annual_saving_czk=10000,lifetime_years=lifetime,basis=BASIS),
  before_nonrenewable_primary_kwh=10000,after_nonrenewable_primary_kwh=10000,energy_calculation_basis=BASIS)

@pytest.mark.parametrize('system,payback,lifetime,expected',[
 ('heat_pump',10,15,True),('renewables',15,15,False),('cogeneration',20,15,False),
 ('district_heat',20,15,True),('district_heat',15,15,False),('district_heat',10,15,False)])
def test_ordinary_and_district_rules_have_opposite_strict_inequalities(system,payback,lifetime,expected):
 r=calculate(Alternative.model_validate(case(system,payback,lifetime)))
 assert r['economic'] is expected and r['ecological'] is True
 assert r['simple_payback_years']==payback and r['all_feasible'] is expected
 assert not r['can_issue'] and not r['full_czech_penb_validated']

def test_technical_failure_skips_later_checks_and_missing_is_not_false():
 raw=case();raw['technically_feasible']=False
 r=calculate(Alternative.model_validate(raw))
 assert r['economic'] is None and r['ecological'] is None and r['downstream_assessment']=='not_assessed'
 raw=case();raw.pop('economics');raw.pop('before_nonrenewable_primary_kwh');raw.pop('after_nonrenewable_primary_kwh')
 r=calculate(Alternative.model_validate(raw))
 assert r['status']=='incomplete' and r['all_feasible'] is None and len(r['unverified'])==2

def test_increasing_primary_energy_fails_and_wrong_comparison_is_not_relabelled():
 raw=case();raw['after_nonrenewable_primary_kwh']=10000.01
 assert calculate(Alternative.model_validate(raw))['ecological'] is False
 raw=case('district_heat');raw['economics']['comparison']='alternative_investment'
 with pytest.raises(ValueError,match='neodpovídá'):Alternative.model_validate(raw)

def test_registered_api_component_rejects_missing_energy_basis():
 with TestClient(app,base_url='http://127.0.0.1') as c:
  result=c.post('/api/penb/alternative',json=case());assert result.status_code==200 and result.json()['all_feasible']
  raw=case();raw.pop('energy_calculation_basis')
  assert c.post('/api/penb/alternative',json=raw).status_code==422
  assert 'alternative' in c.get('/api/penb/schema').json()
