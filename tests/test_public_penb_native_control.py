"""Real native-export component controls; no annual-consumption fitting."""
import copy
import math
from pathlib import Path

import pytest
from backend import penb_profiles
from backend.penb_normative import Basis
from scripts.validate_public_penb_native import read_export, series, lighting_component, comparison

ROOT=Path(__file__).resolve().parents[1]
EXPORT=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23/run-1007165-r2/data_hodnocena_budova_1007165 (1).xlsx'


def test_real_native_lighting_and_internal_gain_hours():
    data=read_export(EXPORT)
    profile=penb_profiles.expand('Obyt2')
    result=lighting_component(profile,Basis(title='Recorded input component comparison',edition='2026-10-23',
        sha256='a'*64,locator='MPO RD profile,163.64m2,LED FL.9,FOc.95,FC.9,MF.8,p.027'))
    for field,expected in [
        ('Phi_int_Oc_t',[163.64*h['people_sensible_w_m2'] for h in profile['hours']]),
        ('Phi_int_A_t',[163.64*h['equipment_w_m2'] for h in profile['hours']]),
        ('Phi_int_L_t',[h['internal_heat_wh'] for h in result['hourly']])]:
        assert comparison(field,expected,series(data,'Z1',field,'W'),'W',1e-8)['passed']
    assert comparison('LED',[h['total_wh'] for h in result['hourly']],
        series(data,'Z1-L1','Qel_item','W'),'W',1e-8)['passed']
    assert not result['can_issue']


def test_hourly_evidence_missing_value_and_unit_mismatch_fail_closed():
    data={'sheet':{'power':dict(unit='W',values=[None]*8760)}}
    with pytest.raises(ValueError,match='incomplete'):series(data,'sheet','power','W')
    data['sheet']['power']['values']=[1]*8760
    with pytest.raises(ValueError,match='unexpected unit'):series(data,'sheet','power','kWh')
    with pytest.raises(ValueError,match='exactly 8760'):comparison('truncated',[1]*8759,[1]*8759,'W',1)


@pytest.mark.parametrize('mutate', ['missing_hour','duplicate_hour','nan_power'])
def test_native_import_rejects_broken_export(monkeypatch,mutate):
    rows=[('hour','power'),('Yhour','P'),('-','W')]+[(n,1.) for n in range(1,8761)]
    if mutate=='missing_hour':rows.pop()
    if mutate=='duplicate_hour':rows[15]=(rows[14][0],1.)
    if mutate=='nan_power':rows[15]=(13,float('nan'))
    class Sheet:
        title='fixture'
        values=rows
    class Workbook:
        def __iter__(self):return iter([Sheet()])
        def close(self):pass
    import openpyxl
    monkeypatch.setattr(openpyxl,'load_workbook',lambda *a,**kw:Workbook())
    with pytest.raises(ValueError):read_export(Path('synthetic.xlsx'))


def test_declared_system_ledger_independent_anchor_and_invalid_year_rejection():
    from scripts.validate_public_penb_systems import declared_ledger
    result=declared_ledger([1000.]*8760)
    assert result['heat_gen_out_w'][0]==pytest.approx(1000/(.83*.92))
    assert result['hp_h_in_w'][0]==pytest.approx(1000*.94/(.83*.92*4.2))
    assert result['backup_h_in_w'][0]==pytest.approx(1000*.06/(.83*.92*.95))
    assert result['dhw_out_w'][0]==pytest.approx(58000*4180*50/3600/8760+2*1409.08/24)
    with pytest.raises(ValueError):declared_ledger([0.]*8759)
    with pytest.raises(ValueError):declared_ledger([float('nan')]*8760)


def test_reference_vendor_occupancy_variant_does_not_replace_legal_default():
    path=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23/run-1007186/data_referencni_budova_pozadavek_1007186.xlsx'
    data=read_export(path);profile=penb_profiles.expand('Obyt2')
    basis=Basis(title='Explicit reference lighting distinction',edition='2026-10-23',sha256='a'*64,
        locator='Legal reference Foc1 and observed retained actual control.95 remain distinct')
    legal=lighting_component(profile,basis,reference=True)
    diagnostic=lighting_component(profile,basis,reference=True,reference_occupancy_control=.95)
    native=series(data,'Z1-L1','Qel_item','W')
    assert not comparison('legal',[h['total_wh'] for h in legal['hourly']],native,'W',1e-7)['passed']
    assert comparison('diagnostic',[h['total_wh'] for h in diagnostic['hourly']],native,'W',1e-7)['passed']
    assert legal['total_kwh']-diagnostic['total_kwh']==pytest.approx(56.443232448,abs=1e-8)


def test_explicit_recovery_survives_actual_component_api_without_promoting_penb():
    from fastapi.testclient import TestClient
    from backend.app import app
    from test_epb_building import analytic_case,BASIS
    raw=analytic_case().model_dump(mode='json')
    for z in raw['zones']:
        z['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=.9,extract_temperature_basis='previous_hour_air')
        for h in z['hours']:
            h['mechanical_airflow_m3_h']=h['airflow_m3_h'];h['airflow_m3_h']=0
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post('/api/penb/epb/building',json=raw)
        assert response.status_code==200,response.text
        result=response.json()
        assert result['heat_recovery_audit']['Z1']['model']['extract_temperature_basis']=='previous_hour_air'
        assert result['heat_recovery_audit']['Z1']['operating_hours']==8760
        assert result['hourly'] is None and not result['can_issue']
        raw['zones'][0]['ventilation_heat_recovery']=None
        assert client.post('/api/penb/epb/building',json=raw).status_code==422
