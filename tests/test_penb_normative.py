"""Real public reference reproductions and scope/validation contracts."""
import ast
import copy
import json
import math
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import penb_normative as calc,penb_validation as reference,penb_climate
from backend.app import app


ROOT=Path(__file__).resolve().parents[1]


def fixture(name='BEST600'):return json.loads((ROOT/f'validation/penb/epb-2026/{name}.json').read_text())


@pytest.mark.parametrize('name,annual',[('BEST600',3017.2915082546715),('BEST940',1764.872044248423)])
def test_real_iso52016_epb_center_monthly_example_all_months_and_intermediates(name,annual):
    f=fixture(name);r=reference.epb_case(f)
    assert r['status']=='pass',r
    assert r['monthly_heating_scope_validated'] and not r['full_case_validated']
    assert len(r['checks'])==4+12*6
    value=calc.monthly_heating(calc.MonthlyZone.model_validate(f['input']))
    assert value['annual_heating_need_kwh']==pytest.approx(annual,abs=1e-7)
    assert not value['energyplus_used'] and not value['can_issue']


def test_public_mpo_components_strict_zero_percent_and_visible_unresolved_totals():
    fixtures=json.loads((ROOT/'validation/penb/mpo-2014/cases.json').read_text())
    a,b,c=[reference.mpo_case(f) for f in fixtures]
    assert a['status']==b['status']=='pass'
    assert c['status']=='fail'
    failures=[x for x in c['checks'] if x['status']=='fail']
    assert {x['metric'] for x in failures}=={'total_delivered_kwh','nonrenewable_primary_kwh'}
    assert all(x['tolerance_percent']==0 and x['input_rounding_diagnostic']['published_result_interval_overlaps'] for x in failures)
    assert all(not x['full_case_validated'] for x in [a,b,c])
    assert c['supplied_boundary_inputs']==['heating_need_kwh','cooling_need_kwh']


def test_changed_input_changes_calculation_without_reading_reference_outputs():
    f=fixture();case=calc.MonthlyZone.model_validate(f['input']);r=calc.monthly_heating(case)
    changed=case.model_copy(update={'heating_setpoint_c':22})
    out=calc.monthly_heating(changed)
    assert out['annual_heating_need_kwh']>r['annual_heating_need_kwh']
    assert out['input_sha256']!=r['input_sha256']
    tree=ast.parse((ROOT/'backend/penb_normative.py').read_text())
    imported=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
    assert 'penb_validation' not in imported and not any('energy'==x for x in imported)


@pytest.mark.parametrize('change',[{'surfaces':[]},{'climate':[]},{'scope':'whole_penb'},
    {'heating_setpoint_c':float('nan')},{'pv_kwp':3.8},{'utilization_tau0_h':0},
    {'airflow_m3_h':-1},{'heating_setpoint_c':50}])
def test_unsupported_or_invalid_inputs_are_rejected(change):
    with pytest.raises(ValidationError):calc.MonthlyZone.model_validate({**fixture()['input'],**change})


def test_ground_is_not_silently_outdoors_and_climate_has_no_epw_fallback():
    data=fixture()['input'];data['surfaces'][0]['boundary']='ground'
    with pytest.raises(ValidationError):calc.MonthlyZone.model_validate(data)
    data=fixture()['input'];data['climate'][1]['month']=1
    with pytest.raises(ValidationError):calc.MonthlyZone.model_validate(data)
    data=fixture()['input'];data['climate'][0]['irradiation_kwh_m2'].pop('SV')
    with pytest.raises(ValidationError):calc.MonthlyZone.model_validate(data)
    data=fixture()['input'];data['climate'][1]['hours']=696
    with pytest.raises(ValidationError):calc.MonthlyZone.model_validate(data)


def test_gain_utilization_edge_cases_and_current_vs_historical_accounting():
    assert calc.gain_utilization(100,100,2)==pytest.approx(2/3)
    assert calc.gain_utilization(0,100,2)==1
    assert math.isfinite(calc.gain_utilization(1e20,1,1000))
    assert calc.gain_utilization(-10,100,2)==1
    assert calc.primary_energy({'gas':1000,'electricity':100},calc.CZ_NREN)==1210
    assert calc.primary_energy({'gas':1000,'electricity':100},{'gas':1.1,'electricity':3})==1400
    assert calc.reference_primary_energy({'heating':1000,'lighting':100})==1210
    with pytest.raises(ValueError):calc.primary_energy({'missing':1},calc.CZ_NREN)
    with pytest.raises(ValueError):calc.primary_energy({'electricity':-100},calc.CZ_NREN)
    assert calc.classify('nonrenewable_primary',160,100)['energy_class']=='C'
    assert calc.classify('mean_u',.48,.4)['energy_class']=='C'
    assert calc.classify('mean_u',0,0)['energy_class'] is None


def test_mpo_hourly_dataset_retains_fixed_timezone_and_horizontal_beam():
    rows=penb_climate.hourly();m=penb_climate.catalogue()
    assert len(rows)==8760 and rows[0]['temperature_c']==-.9
    assert rows[-1]['day']==31 and rows[-1]['month']==12 and rows[-1]['hour_end']==24
    assert m['status']=='verified' and not m['daylight_saving'] and m['utc_offset_hours']==1
    assert m['hourly_solver_implemented'] and not m['mpo_to_hourly_solver_pipeline_verified']
    assert 'not direct-normal' in m['radiation']


def test_original_source_tampering_is_blocked(tmp_path,monkeypatch):
    p=tmp_path/penb_climate.CLIMATE;p.write_text('modified')
    monkeypatch.setattr(penb_climate,'ROOT',tmp_path)
    assert penb_climate.catalogue()['status']=='blocked'
    with pytest.raises(ValueError,match='změnila'):penb_climate.hourly()


def test_api_exposes_real_execution_and_no_fake_issuance():
    c=TestClient(app,base_url='http://127.0.0.1:8765')
    r=c.post('/api/penb/monthly-zone',json=fixture()['input']);assert r.status_code==200,r.text
    assert not r.json()['can_issue'] and r.json()['annual_heating_need_kwh']>3000
    capability=c.get('/api/penb/normative').json()
    assert not capability['complete_czech_penb'] and not capability['energyplus_used']
    report=c.post('/api/penb/reference-tests',json={}).json()
    assert report['summary']['failed_checks']==3 and not report['full_czech_penb_validated']
    assert report['validation_policy']=='current_editions_only' and not report['historical_drafts_executed']
    assert not any(x['id'].endswith('-hourly') for x in report['cases'])
    assert len(report['required_hourly_acceptance_tests'])==6
    html=c.get('/api/penb/reference-report')
    assert html.status_code==200 and 'MPO-2014-03' not in html.text and 'Přezkum původních 14 neshod' in html.text
