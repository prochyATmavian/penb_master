"""Exercise real local CLI artifacts; no DEKSOFT account or solver is used."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

import pytest

from integrations.deksoft import cli
from integrations.deksoft.gbxml import export_gbxml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'integrations/deksoft/examples'


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False))
    return path


def inputs(tmp_path):
    prepared = read(EXAMPLES / 'prepared-synthetic.json')
    bindings = read(EXAMPLES / 'bindings-synthetic.json')
    write(tmp_path/'prepared.json', prepared)
    write(tmp_path/'bindings.json', bindings)
    return prepared, bindings


def prepare_args(tmp_path, out='record', *, geometry=False):
    args=['prepare','--input',str(tmp_path/'prepared.json'),'--bindings',str(tmp_path/'bindings.json'),
          '--output',str(tmp_path/out)]
    if geometry: args += ['--geometry', str(tmp_path/'geometry.json')]
    return args


def geometry(case_id='SYNTHETIC-LOCAL-FORMAT-EXAMPLE', state='proposed'):
    return dict(schema_version='rebuild.deksoft.geometry.v1', case_id=case_id, model_state=state,
        zones=[dict(id='z1',name='Synthetic zone',condition_type='Heated',energy_reference_area_m2=80,
                    gross_volume_m3=216,source_ids=['synthetic'])],
        constructions=[dict(id='wall',name='Synthetic wall',mode='u_value',u_value_w_m2k=.4,source_ids=['synthetic'])],
        window_types=[dict(id='win',name='Synthetic window',u_value_w_m2k=1.1,source_ids=['synthetic'])],
        surfaces=[dict(id='s1',name='Synthetic south wall',surface_type='ExteriorWall',construction_id='wall',
            zone_ids=['z1'],gross_area_m2=24,azimuth_deg_from_north=180,tilt_deg=90,source_ids=['synthetic'],
            openings=[dict(id='o1',name='Synthetic window1',opening_type='OperableWindow',window_type_id='win',
                           area_m2=4,source_ids=['synthetic'])])])


def readback(plan):
    fields=[{k: x[k] for k in ['key','section','object_id','selector','label','control','value','unit','choice_label']} for x in plan['expected_fields']]
    return dict(schema_version='deksoft-readback/v1',plan_sha256=plan['plan_sha256'],target_case_id=plan['target_case_id'],
        vendor_version=plan['vendor_version'],form_version=plan['form_version'],registry_version=plan['registry_version'],
        current_stage='reopened', observed_at='2026-10-28T18:03:00+01:00',
        events=[dict(stage=s,timestamp=t,evidence_id='synthetic-evidence-'+s,
                     plan_sha256=plan['plan_sha256'],target_case_id=plan['target_case_id']) for s,t in [
            ('applied','2026-10-28T18:00:00+01:00'),('saved','2026-10-28T18:01:00+01:00'),('reopened','2026-10-28T18:02:00+01:00')]],
        fields=fields, objects=plan['expected_objects'],relations=plan['expected_relations'])


def assert_manifest(out):
    manifest=read(out/'manifest.json')
    for name, evidence in manifest['files'].items():
        data=(out/name).read_bytes()
        assert len(data)==evidence['bytes']
        assert hashlib.sha256(data).hexdigest()==evidence['sha256']
    assert not manifest['live_vendor_verified']
    assert not manifest['vendor_calculation_performed']
    assert not manifest['automated_vendor_action']
    assert not manifest['normative_parity_verified'] and not manifest['can_issue']
    return manifest


def test_schema_emits_all_three_strict_models(capsys):
    assert cli.main(['schema'])==0
    data=json.loads(capsys.readouterr().out)
    assert {'PreparedCase','BindingRegistry','Capture'} <= data.keys()
    assert data['PreparedCase']['additionalProperties'] is False
    assert data['Capture']['properties']['schema_version']['const']=='deksoft-readback/v1'


def test_schema_can_be_saved_only_to_new_record(tmp_path,capsys):
    out=tmp_path/'schemas'
    assert cli.main(['schema','--output',str(out)])==0
    assert {'PreparedCase','BindingRegistry','Capture'} <= read(out/'schemas.json').keys()
    assert_manifest(out)
    original=(out/'manifest.json').read_bytes()
    assert cli.main(['schema','--output',str(out)])==2
    assert (out/'manifest.json').read_bytes()==original


def test_prepare_preserves_original_bytes_without_live_or_numeric_claim(tmp_path,capsys):
    inputs(tmp_path)
    raw=b'\xef\xbb\xbf\n  '+(tmp_path/'prepared.json').read_bytes()+b'\n\t'
    (tmp_path/'prepared.json').write_bytes(raw)
    assert cli.main(prepare_args(tmp_path))==0
    out=tmp_path/'record'
    assert (out/'prepared-input.json').read_bytes()==raw
    assert (out/'bindings.json').read_bytes()==(tmp_path/'bindings.json').read_bytes()
    assert read(out/'plan.json')['status']=='prepared'
    assert not (out/'import.xml').exists()
    manifest=assert_manifest(out)
    assert not manifest['geometry_supplied']
    assert manifest['executable_plan_created']


def test_prepare_geometry_creates_checked_xml_only_for_same_case(tmp_path,capsys):
    inputs(tmp_path); g=geometry(); write(tmp_path/'geometry.json',g)
    assert cli.main(prepare_args(tmp_path,geometry=True))==0
    out=tmp_path/'record'
    assert (out/'import.xml').read_text().startswith("<?xml")
    assert read(out/'geometry-transfer.json')['content_verification']['matches']
    assert not read(out/'geometry-transfer.json')['vendor_import_verified']
    assert_manifest(out)


@pytest.mark.parametrize('mutation', ['case_id','model_state','bad_geometry'])
def test_different_case_or_invalid_geometry_never_publishes_ui_plan(tmp_path,capsys,mutation):
    inputs(tmp_path); g=geometry()
    if mutation=='case_id': g['case_id']='other-source-case'
    elif mutation=='model_state': g['model_state']='existing'
    else: g['surfaces'][0]['gross_area_m2']=2
    write(tmp_path/'geometry.json',g)
    assert cli.main(prepare_args(tmp_path,geometry=True))==2
    out=tmp_path/'record'
    assert not (out/'plan.json').exists() and not (out/'import.xml').exists()
    assert read(out/'preflight.json')['status']=='blocked'
    assert_manifest(out)


def test_missing_data_blocked_record_is_not_an_executable_ui_plan(tmp_path,capsys):
    p,b=inputs(tmp_path); p['fields'][1].update(value=None,status='missing')
    write(tmp_path/'prepared.json',p); write(tmp_path/'geometry.json',geometry())
    assert cli.main(prepare_args(tmp_path,geometry=True))==2
    out=tmp_path/'record'; preflight=read(out/'preflight.json')
    assert any(x['code']=='field.missing' for x in preflight['blockers'])
    assert 'actions' not in preflight and not preflight['executable_plan_created']
    assert not (out/'plan.json').exists() and not (out/'import.xml').exists()
    assert_manifest(out)


@pytest.mark.parametrize('bad', [b'{broken',b'{"duplicate":1,"duplicate":2}',b'{"bad":NaN}',b'{"bad":Infinity}',b'\xff'])
def test_invalid_json_is_recorded_without_partial_executable_output(tmp_path,capsys,bad):
    inputs(tmp_path); (tmp_path/'prepared.json').write_bytes(bad)
    assert cli.main(prepare_args(tmp_path))==2
    out=tmp_path/'record'
    assert (out/'prepared-input.json').read_bytes()==bad
    assert read(out/'preflight.json')['status']=='blocked'
    assert not (out/'plan.json').exists()
    assert_manifest(out)


def test_refuses_to_reuse_any_existing_output_even_an_empty_directory(tmp_path,capsys):
    inputs(tmp_path); out=tmp_path/'record'; out.mkdir()
    sentinel=out/'keep.txt'; sentinel.write_bytes(b'old record remains intact')
    assert cli.main(prepare_args(tmp_path))==2
    assert list(out.iterdir())==[sentinel]
    assert sentinel.read_bytes()==b'old record remains intact'


def test_refuses_existing_symlink_output_without_creating_its_target(tmp_path,capsys):
    inputs(tmp_path); target=tmp_path/'target'; (tmp_path/'record').symlink_to(target,target_is_directory=True)
    assert cli.main(prepare_args(tmp_path))==2
    assert not target.exists()


def test_verify_creates_separate_saved_readback_receipt(tmp_path,capsys):
    inputs(tmp_path); assert cli.main(prepare_args(tmp_path))==0
    plan=read(tmp_path/'record/plan.json'); write(tmp_path/'capture.json',readback(plan))
    args=['verify','--plan',str(tmp_path/'record/plan.json'),'--capture',str(tmp_path/'capture.json'),'--output',str(tmp_path/'verified')]
    assert cli.main(args)==0
    result=read(tmp_path/'verified/verification.json')
    assert result['status']=='verified' and not result['normative_parity_verified']
    assert result['evidence_authenticity']=='caller_supplied_not_independently_authenticated'
    assert assert_manifest(tmp_path/'verified')['persistence_consistency_verified']
    original=(tmp_path/'verified/manifest.json').read_bytes()
    assert cli.main(args)==2
    assert (tmp_path/'verified/manifest.json').read_bytes()==original


@pytest.mark.parametrize('mutation', ['not_reopened','stale_plan','wrong_case','lost_field'])
def test_verify_silent_persistence_failure_exits2_with_concrete_blockers(tmp_path,capsys,mutation):
    inputs(tmp_path); assert cli.main(prepare_args(tmp_path))==0
    plan=read(tmp_path/'record/plan.json'); c=readback(plan)
    if mutation=='not_reopened': c['events'].pop(); c['current_stage']='saved'
    elif mutation=='stale_plan': c['plan_sha256']='0'*64
    elif mutation=='wrong_case': c['target_case_id']='other-native-copy'
    else: c['fields'].pop()
    write(tmp_path/'capture.json',c)
    assert cli.main(['verify','--plan',str(tmp_path/'record/plan.json'),'--capture',str(tmp_path/'capture.json'),'--output',str(tmp_path/'failed')])==2
    assert read(tmp_path/'failed/verification.json')['blockers']
    assert not assert_manifest(tmp_path/'failed')['persistence_consistency_verified']


def test_verify_geometry_stdout_and_optional_record_are_interchange_only(tmp_path,capsys):
    g=geometry(); write(tmp_path/'geometry.json',g)
    (tmp_path/'import.xml').write_text(export_gbxml(g)['xml'])
    args=['verify-geometry','--geometry',str(tmp_path/'geometry.json'),'--xml',str(tmp_path/'import.xml')]
    assert cli.main(args)==0
    result=json.loads(capsys.readouterr().out)
    assert result['status']=='verified' and result['matches']
    assert not result['vendor_import_verified']
    assert cli.main(args+['--output',str(tmp_path/'geometry-check')])==0
    assert_manifest(tmp_path/'geometry-check')


def test_verify_geometry_detects_tampered_u_and_refuses_entities(tmp_path,capsys):
    g=geometry(); write(tmp_path/'geometry.json',g)
    raw=export_gbxml(g)['xml']; (tmp_path/'import.xml').write_text(raw.replace('>0.4<','>0.8<'))
    args=['verify-geometry','--geometry',str(tmp_path/'geometry.json'),'--xml',str(tmp_path/'import.xml')]
    assert cli.main(args)==2
    result=json.loads(capsys.readouterr().out)
    assert result['mismatches'] and not result['vendor_import_verified']
    (tmp_path/'import.xml').write_text('<!DOCTYPE x [<!ENTITY z SYSTEM "file:///etc/passwd">]><x>&z;</x>')
    assert cli.main(args)==2
    assert json.loads(capsys.readouterr().out)['blockers']


def test_entrypoint_runs_with_no_backend_network_or_browser_imports():
    run=subprocess.run([sys.executable,'-m','integrations.deksoft','schema'],cwd=ROOT,capture_output=True,text=True,timeout=20)
    assert run.returncode==0,run.stderr
    assert 'PreparedCase' in json.loads(run.stdout)
    code='import sys; from integrations.deksoft import cli; assert not any(x=="backend" or x.startswith("backend.") for x in sys.modules); assert not any(x.startswith(("requests", "httpx", "playwright", "selenium")) for x in sys.modules)'
    run=subprocess.run([sys.executable,'-c',code],cwd=ROOT,capture_output=True,text=True,timeout=20)
    assert run.returncode==0,run.stderr
