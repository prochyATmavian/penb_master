"""Transport/integrity checks; mocked worker payloads never validate optics."""
from copy import deepcopy
import importlib.util,json
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from backend import store,app as application,penb_daylight_jobs as jobs,penb_daylight_project as p
from test_penb_daylight_project import document,request


@pytest.fixture
def source(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init();d=store.save(document())
    return d,p.Request.model_validate(request(d))


def test_schema_context_queue_ownership_and_no_mutation(source,monkeypatch):
    doc,q=source;before=doc.model_dump_json();submitted=[]
    monkeypatch.setattr(application.POOL,'submit',lambda *args:submitted.append(args))
    with TestClient(application.app,base_url='http://127.0.0.1')as client:
        schema=client.get('/api/penb/daylight/schema');assert schema.status_code==200
        assert schema.json()['input']['additionalProperties']is False
        base=f'/api/projects/{doc.id}/penb/daylight'
        ctx=client.post(base+'/context',json=dict(revision=doc.revision));assert ctx.status_code==200,ctx.text
        assert ctx.json()['geometry_source_sha256']==q.source_geometry_sha256
        queued=client.post(base+'/prepare',json=q.model_dump(mode='json'));assert queued.status_code==200,queued.text
        assert queued.json()['kind']==jobs.KIND and len(submitted)==1
        assert submitted[0][0]is jobs.worker and submitted[0][2].model_dump_json()==doc.model_dump_json()
        assert client.post(base+'/prepare',json=q.model_dump(mode='json')).status_code==422
    assert store.get(doc.id).model_dump_json()==before


@pytest.mark.parametrize('bad',['revision','geometry','approval','raw_program'])
def test_invalid_source_cannot_enqueue_a_native_process(source,monkeypatch,bad):
    d,q=source;raw=q.model_dump(mode='json')
    if bad=='revision':raw['revision']-=1
    elif bad=='geometry':raw['source_geometry_sha256']='f'*64
    elif bad=='approval':raw['can_issue']=True
    else:raw['raw_Radiance']='!a command'
    monkeypatch.setattr(application.POOL,'submit',lambda *args:pytest.fail('Invalid source must not enqueue a native calculation.'))
    with TestClient(application.app,base_url='http://127.0.0.1')as client:
        response=client.post(f'/api/projects/{d.id}/penb/daylight/prepare',json=raw)
        assert response.status_code in (409,422),response.text
    assert not store.jobs(d.id)


@pytest.mark.parametrize('entry',[application.working_penb_run,application.penb_pipeline_run])
def test_running_daylight_preparation_blocks_concurrent_source_energy_entry_points(source,entry):
    d,_=source;store.new_job(d.id,jobs.KIND,d.revision)
    with pytest.raises(ValueError,match='již běží'):entry(d.id,SimpleNamespace(revision=d.revision))


def test_worker_failed_preparation_keeps_source_without_invented_results(source,monkeypatch):
    d,q=source;before=d.model_dump_json()
    def fail(*a,**k):raise ArithmeticError('Synthetic expected native process failure')
    monkeypatch.setattr(p,'prepare',fail)
    job=store.new_job(d.id,jobs.KIND,d.revision);job['source_implementation']=jobs.implementation();jobs.worker(job,d,q)
    saved=store.get_job(job['id']);assert saved['status']=='failed' and saved['result']is None
    assert 'expected native process failure'in saved['error']
    root=store.DATA/'penb-daylight'/d.id/job['id']
    assert (root/'input.json').exists()and not(root/'configuration.json').exists()
    assert store.get(d.id).model_dump_json()==before


def test_worker_file_integrity_is_not_a_photometric_acceptance(source,monkeypatch):
    d,q=source;before=d.model_dump_json()
    # Deliberately minimal fake payload isolates only worker/file transport.
    # No assertion treats it as a daylight result or a validated PENB.
    def payload(*args,**kw):
        kw['progress'](0,8760)
        return dict(configuration=q.base_configuration,geometry_context_sha256=q.source_geometry_sha256,
            request_sha256='a'*64,prepared_zones={'a':{}},native_calculation={'traced_daylight_hours':0},
            synthetic_transport_double_not_optics=True,can_issue=False)
    monkeypatch.setattr(p,'prepare',payload)
    job=store.new_job(d.id,jobs.KIND,d.revision);job['source_implementation']=jobs.implementation();jobs.worker(job,d,q)
    saved=store.get_job(job['id']);assert saved['status']=='complete'and not saved['result']['can_issue']
    path=jobs.download(d.id,job['id'],'configuration.json');assert json.loads(path.read_text())==q.base_configuration
    with pytest.raises(KeyError):jobs.download(d.id,job['id'],'../configuration.json')
    path.write_text('{}')
    with pytest.raises(ValueError,match='checksum'):jobs.download(d.id,job['id'],'configuration.json')
    assert store.get(d.id).model_dump_json()==before


def test_MCP_uses_same_source_checked_API(monkeypatch):
    path=Path(__file__).resolve().parents[1]/'integrations/mcp_server.py'
    spec=importlib.util.spec_from_file_location('daylight_bridge',path);bridge=importlib.util.module_from_spec(spec);spec.loader.exec_module(bridge)
    monkeypatch.setattr(bridge,'call',lambda path,method='GET',body=None:dict(path=path,method=method,body=body))
    assert bridge.get_penb_daylight_schema()['path']=='/penb/daylight/schema'
    assert bridge.get_penb_daylight_geometry('p',7)['body']==dict(revision=7)
    response=bridge.prepare_penb_daylight('p',7,dict(revision=99,source_geometry_sha256='a'*64))
    assert response['path']=='/projects/p/penb/daylight/prepare'and response['body']['revision']==7
