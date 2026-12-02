"""Preserved native run, units, input/output separation and fail-closed evidence."""
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend import penb_energie_live as live
from backend.app import app
from scripts import validate_energie_lt_live as audit

BASE=Path(__file__).resolve().parents[1]/'validation/penb/energie-lt-current-2026-10-21'


def test_native_outputs_are_separate_from_inputs_and_reference_reduction():
    result=audit.completed_run(BASE)
    assert result['tables']==dict(inputs=8760,actual_outputs=8760,reference_outputs=8760)
    actual=result['outputs']['actual'];reference=result['outputs']['reference']
    assert actual['totals']['heating_need_kwh']==pytest.approx(4651.968151)
    assert reference['totals']['heating_need_kwh']==pytest.approx(6793.787126)
    assert all(c['status']=='match_printed_precision' for x in [actual,reference] for c in x['export_reconciliation'])
    assert reference['totals']['nonrenewable_primary_kwh']>13000
    assert not result['can_issue'] and not result['enex_import_verified']


def test_completed_output_cannot_be_mistaken_for_8760_input_rows():
    _,rows=audit.parse_hourly_inputs(BASE/'Demo LT 2026_HodinovaData_Zona01.csv')
    assert len(rows)==8760
    with pytest.raises(ValueError,match='exactly hours'):
        audit.parse_hourly_inputs(BASE/'run-001'/'Demo LT 2026_HodinovaData_Zona01.csv')


def test_current_assemblies_recompute_and_unsupported_floor_does_not_get_fake_film():
    checks=audit.construction_checks(BASE)
    matched=[c for c in checks if c['status']=='match']
    assert len(matched)==3 and sum(len(c['checks']) for c in matched)==6
    floor=next(c for c in checks if c['name']=='Podlaha na zemině')
    assert floor['status']=='outside_air_to_air_component_scope'
    for c in matched:
        assert all(x['status']=='unknown' for x in c['input']['corrections'])


def test_native_calendar_maps_midnight_without_fitting_outputs():
    result=audit.native_climate_check(BASE)
    assert result['matching_cells']==70080
    assert len(result['fields'])==8 and all(c['max_difference']==0 for c in result['fields'])


def test_tampered_preserved_result_cannot_be_reported_as_success(tmp_path,monkeypatch):
    (tmp_path/'manifest.json').write_bytes((BASE/'manifest.json').read_bytes())
    # Fail on the first declared source, before any current calculation.
    m=json.loads((BASE/'manifest.json').read_text());first=next(iter(m['files']))
    p=tmp_path/first;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'changed')
    monkeypatch.setattr(live,'BASE',tmp_path)
    with pytest.raises(ValueError,match='Otisk uloženého běhu'):live.read()


def test_real_run_and_partial_component_agreement_do_not_unlock_penb():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    result=client.get('/api/penb/energie-lt-live-evidence')
    assert result.status_code==200
    r=result.json()
    assert r['completed_native_runs']==1 and r['component_checks_matching']==6 and r['required_u_matching']==5
    assert r['independent_complete_building_comparisons']==0 and not r['can_issue']
    assert not r['proprietary_engine_executed_by_this_call']
    kcad=client.get('/api/penb/kcad-evidence').json()
    assert kcad['native_vendor_runs_completed']==1 and kcad['independent_vendor_annual_output_cases']==0
    report=client.get('/api/penb/energie-lt-live-report')
    assert report.status_code==200 and '4651.968' in report.text
    assert 'případ zatím není přijatý' in report.text
    enex=client.get('/api/penb/enex').json()
    assert enex['current_vendor_example']['available'] and not enex['can_submit']


def test_current_component_disagreement_is_not_hidden_by_documentation_matches(monkeypatch):
    from backend import penb_kcad_validation
    evidence=live.read()
    evidence['status']='component_difference'
    evidence['component_checks_matching']=5
    monkeypatch.setattr(live,'read',lambda:evidence)
    result=penb_kcad_validation.run()
    assert result['summary']['matching_parameters']==8
    assert result['status']=='fail' and not result['can_issue']
