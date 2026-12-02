import copy,hashlib,json,zipfile
from pathlib import Path
import pytest
from backend import penb_assessment as a
from scripts.package_penb_runtime import package


def result():return dict(source_hashes=copy.deepcopy(a.SOURCE_HASHES),runtime=a.RUNTIME,implementation_sha256=a.IMPLEMENTATION_SHA256)


def test_runtime_contains_exact_recorded_sources_and_no_building_files(tmp_path):
    r=package(result(),tmp_path);assert not r['house_data_included']
    with zipfile.ZipFile(r['path']) as z:
        manifest=json.loads(z.read('engine-manifest.json'))
        assert manifest['runtime']==a.RUNTIME
        assert all(not n.startswith(('data/','output/','artifacts/','validation/')) for n in z.namelist())
        for name,digest in manifest['files'].items():assert hashlib.sha256(z.read(name)).hexdigest()==digest
        for name,digest in a.SOURCE_HASHES.items():assert hashlib.sha256(z.read('backend/'+name)).hexdigest()==digest
        assert 'scripts/replay_penb_assessment.py' in z.namelist()


def test_changed_or_inconsistent_recorded_implementation_is_rejected(tmp_path):
    value=result();value['source_hashes']['penb_systems.py']='0'*64
    with pytest.raises(ValueError,match='se změnil'):package(value,tmp_path)
    value=result();value['implementation_sha256']='0'*64
    with pytest.raises(ValueError,match='Souhrnný'):package(value,tmp_path)
    assert not (tmp_path/'engine.zip').exists()


def test_repeated_export_preserves_archive_bytes_hash_and_timestamp(tmp_path):
    first=package(result(),tmp_path);p=Path(first['path']);before=p.read_bytes();stamp=p.stat().st_mtime_ns
    assert package(result(),tmp_path)==first
    assert p.read_bytes()==before and p.stat().st_mtime_ns==stamp


def test_existing_different_or_corrupt_archive_is_never_overwritten(tmp_path):
    p=Path(package(result(),tmp_path)['path'])
    with zipfile.ZipFile(p,'a') as z:z.writestr('unexpected.txt','Do not overwrite this archive.')
    before=p.read_bytes()
    with pytest.raises(ValueError,match='nesmí se přepsat'):package(result(),tmp_path)
    assert p.read_bytes()==before
    p.write_bytes(b'corrupt archive')
    with pytest.raises(ValueError,match='nečitelný'):package(result(),tmp_path)
    assert p.read_bytes()==b'corrupt archive'


def test_hourly_replay_compares_boolean_controls_without_truthy_string_coercion():
    from scripts.replay_penb_assessment import compare_csv_scalar
    compare_csv_scalar('True',True)
    compare_csv_scalar('False',False)
    compare_csv_scalar('1.25',1.25)
    for saved,actual in [('False',True),('True',False),('unknown',False),('1',True)]:
        with pytest.raises(ValueError,match='Logická hodnota'):compare_csv_scalar(saved,actual)
