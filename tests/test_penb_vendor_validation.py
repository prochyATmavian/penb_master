"""Current vendor targets, scope guards and the independent annual ledger."""
import copy
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import penb_site_balance as ledger
from backend import penb_reference_values as values,penb_assessment_calc as calc
from backend.app import app
from test_penb_reference_values import selected_fixture,BASIS

BASE=Path(__file__).resolve().parents[1]/'validation/penb/vendor-current-2026-10-21'


def source_case():return json.loads((BASE/'dek-annex7-input.json').read_text())


def test_vendor_cached_targets_are_reproduced_without_reading_them_by_solver():
    r=ledger.calculate(ledger.Balance.model_validate(source_case()))
    expected=json.loads((BASE/'dek-annex7-expected.json').read_text())
    for t in expected['targets']:
        actual=r
        for key in t['metric'].split('.'):actual=actual[int(key)] if isinstance(actual,list) else actual[key]
        assert actual==pytest.approx(t['expected'],abs=1e-9,rel=0),t['cell']
    assert r['total_generated_mwh']==1035 and r['assessed_total_use_mwh']==194.8
    assert not r['hourly_allocation_verified'] and not r['legal_eligibility_verified'] and not r['can_issue']


def test_nonzero_assessed_free_generation_is_conserved_despite_vendor_template_omission():
    from backend.penb_vendor_validation import run
    c=source_case();c['assessed_generation_mwh']+=10;c['assessed_free_mwh']+=10
    r=ledger.calculate(ledger.Balance.model_validate(c))
    assert r['total_generated_mwh']==1045 and r['total_available_mwh']==574.7
    assert abs(r['balance_error_mwh'])<1e-9
    anomaly=run()['source_anomalies'][0]
    assert anomaly['source_formula_balance_gap_mwh']==pytest.approx(10)
    assert not anomaly['published_original_modified']


@pytest.mark.parametrize('mutation',[
    lambda c:c['buildings'][0].update(allocated_to_assessed_mwh=355),
    lambda c:c['buildings'][0].update(generated_mwh=500),
    lambda c:c.update(assessed_free_mwh=1),
    lambda c:c['buildings'][1].update(id=c['buildings'][0]['id']),
    lambda c:c['off_building_producers'][0].update(used_on_producer_mwh=1,generated_mwh=381),
    lambda c:c['buildings'][0].update(allocated_to_assessed_mwh=-1),
])
def test_no_double_counting_missing_balance_negative_energy_or_duplicate_producer(mutation):
    c=source_case();mutation(c)
    with pytest.raises(ValueError):ledger.Balance.model_validate(c)


@pytest.mark.parametrize('tilt',[120.001,135,180])
def test_reference_window_selection_rejects_downward_tilts_outside_its_scope(tilt):
    with pytest.raises(ValueError,match='o více než 30°'):
        values.Selection(element='window',adjacent='outdoors',tilt_deg=tilt,source_basis=BASIS)


@pytest.mark.parametrize('tilts',[[135],[180],[90,135],[]])
def test_actual_source_window_tilts_are_checked_even_if_selection_omits_angle(tilts):
    _,cfg,compiled=selected_fixture()
    window=next(e for e in compiled['reference_elements'] if e['element_kind']=='window')
    window['exact_source_tilts_deg']=tilts
    with pytest.raises(ValueError,match='o více než 30°|zdrojový sklon'):
        calc.reference_value_audit(compiled,cfg)


def test_api_uses_same_cached_reference_and_accepts_planar_roof_window():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    response=client.post('/api/penb/site-balance',json=source_case())
    assert response.status_code==200 and response.json()['total_used_mwh']==470.3
    c=source_case();c['buildings'][0]['allocated_to_assessed_mwh']=400
    assert client.post('/api/penb/site-balance',json=c).status_code==422
    window=dict(element='window',adjacent='outdoors',tilt_deg=45,source_basis=BASIS)
    response=client.post('/api/penb/reference/value',json=window)
    assert response.status_code==200 and response.json()['required_un20_w_m2k']==1.50
    assert client.post('/api/penb/reference/value',json={**window,'tilt_deg':135}).status_code==422
    assert 'site_balance' in client.get('/api/penb/schema').json()
    evidence=client.get('/api/penb/vendor-evidence').json()
    assert evidence['summary']['published_cells_matching']==15
    assert evidence['complete_vendor_building_comparisons']==0


def test_complete_validation_cli_cannot_succeed_from_green_components_alone():
    from scripts.validate_penb import validation_exit_code
    report=dict(status='incomplete',cases=[dict(status='pass')],full_czech_penb_validated=False,
        hourly_verification_suite=dict(all_cases_accepted=False))
    assert validation_exit_code(report)==2
    report['status']='fail'
    assert validation_exit_code(report)==1
    complete=dict(status='pass',cases=[dict(status='pass')],full_czech_penb_validated=True,
        hourly_verification_suite=dict(all_cases_accepted=True),required_hourly_acceptance_tests=[dict(status='pass')])
    assert validation_exit_code(complete)==0
    complete['required_hourly_acceptance_tests'][0]['status']='executed_not_accepted'
    assert validation_exit_code(complete)==2


def test_reference_registry_rejects_changed_source_and_keeps_vendor_truth_separate(tmp_path,monkeypatch):
    from backend import penb_vendor_validation as vendor
    from shutil import copytree
    copytree(BASE,tmp_path/'sources')
    monkeypatch.setattr(vendor,'BASE',tmp_path/'sources')
    r=vendor.run()
    assert r['summary']['published_cells_matching']==15 and not r['full_czech_penb_validated']
    (tmp_path/'sources/dek-annex7.xlsx').write_bytes(b'changed source')
    with pytest.raises(ValueError,match='Otisk'):vendor.run()
