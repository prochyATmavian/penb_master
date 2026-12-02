"""Published EPB house/slab, real variants, API/export and explicit limits."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import epb_ground,epb_research,epb_workbench,penb_validation,store
from backend.app import app
from backend.models import demo_document

BASE=Path(__file__).resolve().parents[1]/'validation/penb/epb-2026'


def source_case():
    return epb_research.Zone.model_validate(json.loads(gzip.decompress((BASE/'SFHn-research-input.json.gz').read_bytes())))


def test_published_slab_all_106_values_and_annual_house_all_8760_hours():
    case=source_case()
    expected=json.loads(gzip.decompress((BASE/'SFHn-research-expected.json.gz').read_bytes()))
    result=epb_research.calculate(case,include_hourly=True)
    assert len(result['hourly'])==8760 and len(result['monthly'])==12
    for key in ['annual_heating_need_kwh','annual_cooling_need_kwh']:
        assert result[key]==pytest.approx(expected['thermal'][key],abs=.0001)
    for key in expected['thermal']['hourly'][0]:
        # Regression envelope only; strict independent report stays separate.
        assert max(abs(a[key]-b[key]) for a,b in zip(result['hourly'],expected['thermal']['hourly']))<.001
    ground,hourly=penb_validation.epb_research_cases()
    assert ground['status']=='pass' and len(ground['checks'])==106
    assert hourly['status']=='pass' and all(c['status']=='pass' for c in hourly['checks'])
    assert hourly['arithmetic_policy']=='epb_vba_single'
    assert not hourly['full_case_validated'] and not result['can_issue']
    assert result['maximum_matrix_residual_w']<1e-7
    assert result['maximum_whole_zone_balance_error_w']<1e-7
    b=result['annual_balance']
    assert b['storage_change_kwh']==pytest.approx(b['heating_kwh']-b['cooling_kwh']+b['internal_gains_kwh']+
        b['transmitted_solar_kwh']+b['external_boundary_net_kwh']+b['internal_mass_boundary_net_kwh'],abs=1e-7)


def test_real_temperature_variant_changes_physics_and_hash_without_changing_baseline():
    case=source_case();before=case.model_dump_json()
    baseline=epb_research.calculate(case)
    scenario=epb_research.calculate(epb_workbench.shifted(case,-2))
    assert scenario['annual_heating_need_kwh']<baseline['annual_heating_need_kwh']-1000
    assert scenario['input_sha256']!=baseline['input_sha256']
    assert case.model_dump_json()==before
    assert not scenario['energyplus_used'] and not scenario['excel_or_vba_executed']


def test_ground_input_and_surface_resistance_must_agree_and_no_hidden_defaults():
    raw=source_case().model_dump(mode='json')
    raw['ground']['floor_resistance_m2k_w']*=2
    with pytest.raises(ValidationError,match='Odpor'):
        epb_research.Zone.model_validate(raw)
    ground=epb_ground.calculate(epb_ground.Slab.model_validate(raw['ground']))
    raw['surfaces'][0]['resistance_m2k_w']=ground['effective_floor_resistance_m2k_w']
    changed=epb_research.Zone.model_validate(raw)
    assert ground['u_ground_w_m2k']<epb_ground.calculate(source_case().ground)['u_ground_w_m2k']
    assert epb_research.calculate(changed)['annual_heating_need_kwh']<epb_research.calculate(source_case())['annual_heating_need_kwh']
    del raw['ground']['thickness_internal_resistance_m2k_w']
    with pytest.raises(ValidationError): epb_research.Zone.model_validate(raw)


@pytest.mark.parametrize('change',['basement','another_zone','nan','missing_hour','inconsistent_area','pv','crossed_setpoints'])
def test_unsupported_cases_never_silently_approximate(change):
    raw=source_case().model_dump(mode='json')
    if change=='basement':raw['ground']['method']='basement'
    if change=='another_zone':raw['surfaces'][1]['boundary']='adjacent_zone'
    if change=='nan':raw['ground']['external_mean_c']=float('nan')
    if change=='missing_hour':raw['hours'].pop()
    if change=='inconsistent_area':raw['ground']['area_m2']+=1
    if change=='pv':raw['pv_kwp']=3.8
    if change=='crossed_setpoints':raw['hours'][0]['heating_setpoint_c']=40
    with pytest.raises(ValidationError):epb_research.Zone.model_validate(raw)


def test_source_input_hash_failure_does_not_read_a_different_case(tmp_path,monkeypatch):
    manifest=json.loads((BASE/'SFHn-research.json').read_text())
    (tmp_path/'SFHn-research.json').write_text(json.dumps(manifest))
    (tmp_path/'demo.zip').symlink_to(BASE/'demo.zip')
    (tmp_path/manifest['input_file']).write_bytes(b'not original input')
    monkeypatch.setattr(epb_workbench,'DATA',tmp_path)
    with pytest.raises(ValueError,match='Otisk vstupů'):epb_workbench.load_case('SFHn')


def test_end_to_end_job_export_own_input_staleness_and_no_normative_mutation(tmp_path,monkeypatch):
    import importlib
    app_module=importlib.import_module('backend.app')
    class Immediate:
        def submit(self,fn,*args):fn(*args)
    monkeypatch.setattr(app_module,'POOL',Immediate())
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    doc=store.save(demo_document('epb-contract'));before=store.get(doc.id).model_dump_json()
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    state=client.get(f'/api/projects/{doc.id}/penb/epb').json()
    assert state['can_run_without_normative_intake'] and not state['can_issue']
    data=dict(revision=doc.revision,case_id='custom',case=source_case().model_dump(mode='json'),
        heating_offset_k=-2,acknowledgement='research_not_penb')
    response=client.post(f'/api/projects/{doc.id}/penb/epb/run',json=data)
    assert response.status_code==200,response.text
    job=store.get_job(response.json()['id']);assert job['status']=='complete',job
    result=job['result'];assert result['input_origin']=='custom' and result['heating_change_kwh']<0
    assert store.get(doc.id).model_dump_json()==before
    assert not store.get(doc.id).penb
    bundle=client.get(result['files']['replay.zip']);assert bundle.status_code==200
    saved_bundle=tmp_path/'research.zip';saved_bundle.write_bytes(bundle.content)
    from scripts.replay_epb_research import replay
    repeated=replay(saved_bundle)
    assert repeated['status']=='reproduced' and repeated['hours_per_case']==8760
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        manifest=json.loads(archive.read('manifest.json'))
        for name,digest in manifest['files'].items():assert hashlib.sha256(archive.read(name)).hexdigest()==digest
        assert len(archive.read('hourly.csv').decode().splitlines())==8761
        assert all(not n.endswith(('.xlsm','.xlsx')) for n in archive.namelist())
    page=client.get(result['files']['report.html']);assert page.status_code==200
    assert 'Nejde o PENB' in page.text and "default-src 'none'" in page.headers['content-security-policy']
    assert client.get(f'/api/projects/{doc.id}/penb/epb/files/{job["id"]}/unknown').status_code==404
    assert client.get(f'/api/projects/{doc.id}/penb/epb').json()['runs'][0]['current_model']
    doc.rooms[0].height+=.1
    store.save(doc,expected=doc.revision)
    assert not client.get(f'/api/projects/{doc.id}/penb/epb').json()['runs'][0]['current_model']
    assert client.post(f'/api/projects/{doc.id}/penb/epb/run',json=data).status_code==409


def test_custom_input_is_required_and_research_acknowledgement_is_explicit():
    with pytest.raises(ValidationError): epb_workbench.Run(revision=1,case_id='custom',acknowledgement='research_not_penb')
    with pytest.raises(ValidationError): epb_workbench.Run(revision=1,case_id='BEST600')
