"""Purpose/carrier ledger closes before/after PV; residential cooling exemption."""
import copy
import pytest
from backend import penb_systems as s, penb_normative as n
from backend.penb_assessment_calc import classification
from backend.penb_assessment_models import Generator, Photovoltaic
from backend.penb_completion import _delivered_energy_consistent, _primary_energy_consistent
from test_penb_assessment import service_fixture


def test_auxiliaries_belong_to_heating_and_reference_primary_uses_electric_factor():
 cfg,services,thermal=service_fixture()
 cfg.heating=Generator(kind='boiler',carrier='gas',performance=1,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=100)
 r=s.calculate(thermal,services,cfg)
 assert _delivered_energy_consistent(r)
 assert _primary_energy_consistent(r)
 # Each hour: 1 kWh gas plus .1 kWh electrical pump, one purpose.
 assert r['end_uses']['heating']==pytest.approx(9636)
 assert r['end_uses']['auxiliary']==0
 assert r['auxiliary_by_end_use_kwh']['heating']==pytest.approx(876)
 assert r['carrier_end_uses_kwh']['gas']['heating']==pytest.approx(8760)
 assert r['carrier_end_uses_kwh']['electricity']['heating']==pytest.approx(876)
 assert r['annual_nonrenewable_primary_kwh']==pytest.approx(8760+876*2.1)
 assert n.reference_primary_energy(r['reference_primary_accounting_kwh'])==pytest.approx(8760+876*2.1)
 assert r['annual_delivered_kwh']==pytest.approx(sum(r['end_uses'].values()))
 for row in r['monthly']:
  assert row['delivered_kwh']==pytest.approx(sum(row['end_uses'].values()))
  assert row['delivered_kwh']==pytest.approx(sum(sum(v.values()) for v in row['carrier_end_uses_kwh'].values()))


def test_pv_allocated_to_each_purpose_without_changing_total_or_inventing_fuel():
 cfg,services,thermal=service_fixture()
 cfg.heating=Generator(kind='resistance',carrier='electricity',performance=1,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0)
 services['zones']['z']['lighting_kwh']=[1]*8760
 cfg.pv=Photovoltaic(capacity_kwp=1,performance_ratio=1)
 services['pv_irradiation_w_m2']=[1000]*8760
 r=s.calculate(thermal,services,cfg)
 assert _delivered_energy_consistent(r)
 assert _primary_energy_consistent(r)
 # 2 kWh simultaneous demand, 1 solar: each use gets half solar and grid.
 for use in ['heating','lighting']:
  assert r['carrier_end_uses_kwh']['onsite_solar'][use]==pytest.approx(4380)
  assert r['carrier_end_uses_kwh']['electricity'][use]==pytest.approx(4380)
  assert r['end_uses'][use]==pytest.approx(8760)
 assert r['annual_nonrenewable_primary_kwh']==pytest.approx(8760*2.1)
 assert sum(sum(row.values()) for row in r['primary_carrier_end_uses_kwh'].values())==pytest.approx(r['annual_primary_before_export_kwh'])
 assert sum(r['carriers'].values())==pytest.approx(r['annual_delivered_kwh'])


def classification_inputs(residential):
 def fixture(res_scale=1):
  return dict(annual_nonrenewable_primary_kwh=100,annual_delivered_kwh=100,
   end_uses={u:50 if u=='cooling' else 0 for u in s.USES},
   zones={k:dict(residential=isres,cooling_kwh=(100000*res_scale if isres else 30)) for k,isres in residential.items()})
 return fixture


def classify(a,r):return classification(a,r,100,reference_primary=100,mean_u_actual=.3,mean_u_reference=.3)


def test_residential_only_has_no_cooling_class_and_mixed_excludes_residential_energy():
 f=classification_inputs({'flat':True})
 assert classify(f(),f())['cooling']['energy_class'] is None
 f=classification_inputs({'flat':True,'office':False})
 a=f();r=f();r['zones']['office']['cooling_kwh']=10
 x=classify(a,r)['cooling']
 assert x['ratio']==3 and x['actual']==.3 and x['reference']==.1
 a['zones']['flat']['cooling_kwh']*=100
 assert classify(a,r)['cooling']==x
