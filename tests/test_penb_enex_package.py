"""Local handoff, immutable XML hashes and provenance; no ENEX import claim."""
import hashlib,io,json,zipfile
from copy import deepcopy
import pytest
from fastapi.testclient import TestClient
from backend import penb_enex as enex,penb_enex_package as package
from test_penb_enex_export import result


def test_bundle_is_reproducible_and_accounts_for_every_exported_byte():
    xml,audit=enex.export(result());original=deepcopy(audit)
    data,manifest=package.build(xml,audit)
    assert data==package.build(xml,audit)[0]
    with zipfile.ZipFile(io.BytesIO(data))as z:
        assert z.read('enex-draft.xml')==xml
        assert json.loads(z.read('enex-export-audit.json'))==audit
        assert json.loads(z.read('manifest.json'))==manifest
        for name,sha in manifest['files'].items():assert hashlib.sha256(z.read(name)).hexdigest()==sha
        assert json.loads(z.read('missing-fields.json'))['omitted_fields']==audit['omitted_fields']
        assert b'TODO' in z.read('README.txt')
    assert not manifest['official_schema_verified'] and not manifest['can_submit']
    assert not manifest['source_payload_complete']
    assert audit==original


def test_other_XML_cannot_borrow_its_audit_or_schema_receipt():
    xml,audit=enex.export(result())
    with pytest.raises(ValueError,match='XML a audit'):package.build(xml+b' ',audit)
    audit['local_xsd_check']=dict(valid=True,xml_sha256='a'*64)
    with pytest.raises(ValueError,match='kontrola'):package.build(xml,audit)


def test_local_XSD_success_never_promotes_official_import():
    xml,audit=enex.export(result())
    xsd=b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="penb">
      <xs:complexType><xs:sequence><xs:any processContents="skip" minOccurs="0" maxOccurs="unbounded"/>
      </xs:sequence></xs:complexType></xs:element></xs:schema>'''
    audit['local_xsd_check']=enex.validate_local_xsd(xml,xsd)
    _,manifest=package.build(xml,audit)
    assert manifest['local_schema_checked'] and manifest['local_schema_valid']
    assert not manifest['official_schema_verified'] and not manifest['official_import_test_performed']


@pytest.fixture
def saved(tmp_path,monkeypatch):
    from backend import store
    from backend.app import app
    directory=tmp_path/'penb-pipeline'/'p'/'j';directory.mkdir(parents=True)
    xml,audit=enex.export(result())
    files={'enex-draft.xml':xml,'enex-export-audit.json':package.canonical(audit)}
    for name,data in files.items():(directory/name).write_bytes(data)
    (directory/'manifest.json').write_text(json.dumps(dict(files={n:hashlib.sha256(v).hexdigest()for n,v in files.items()})))
    job=dict(id='j',project_id='p',kind='penb-pipeline',status='complete')
    monkeypatch.setattr(store,'DATA',tmp_path)
    monkeypatch.setattr(store,'get',lambda id:dict(id=id))
    monkeypatch.setattr(store,'get_job',lambda id:job)
    return TestClient(app,base_url='http://127.0.0.1:8765'),directory,job


def test_API_download_uses_original_completed_bytes_and_writes_nothing(saved):
    client,directory,_=saved;before={p.name:p.read_bytes()for p in directory.iterdir()}
    response=client.get('/api/projects/p/penb/pipeline/j/enex-package')
    assert response.status_code==200 and response.headers['content-type']=='application/zip'
    with zipfile.ZipFile(io.BytesIO(response.content))as z:
        assert z.read('enex-draft.xml')==before['enex-draft.xml']
    assert {p.name:p.read_bytes()for p in directory.iterdir()}==before


@pytest.mark.parametrize('changed',['enex-draft.xml','enex-export-audit.json'])
def test_API_rejects_changed_saved_XML_or_audit(saved,changed):
    client,directory,_=saved
    path=directory/changed;path.write_bytes(path.read_bytes()+b' ')
    response=client.get('/api/projects/p/penb/pipeline/j/enex-package')
    assert response.status_code==422 and 'manifestu' in response.json()['detail']


@pytest.mark.parametrize('field,value',[('status','failed'),('project_id','other'),('kind','penb-assessment')])
def test_API_checks_job_owner_kind_and_completion(saved,field,value):
    client,_,job=saved;job[field]=value
    assert client.get('/api/projects/p/penb/pipeline/j/enex-package').status_code==404
