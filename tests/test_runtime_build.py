import copy,json,os,sqlite3
from pathlib import Path
import pytest
from backend import runtime_build,solver_runner,energy,store


def test_child_environment_cannot_leak_global_native_flag(tmp_path,monkeypatch):
    import sys
    monkeypatch.setenv('REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS','1')
    code='import os;print(os.environ.get("REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS","absent"))'
    a=solver_runner.run([sys.executable,'-c',code],tmp_path/'default',poll_seconds=.02)
    b=solver_runner.run([sys.executable,'-c',code],tmp_path/'explicit',extra_env={'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'0'},poll_seconds=.02)
    assert a['stdout'].strip()=='absent' and b['stdout'].strip()=='0'
    assert os.environ['REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS']=='1'


def test_runtime_cache_rechecks_changed_executable(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);root=runtime_build.folder();base=root/'build/Products';base.mkdir(parents=True)
    (base/'energyplus').write_text('fixture');(root/'native.patch').write_text('patch')
    manifest=dict(source_commit=runtime_build.COMMIT,patch=runtime_build.PATCH,patch_sha256=runtime_build.sha(root/'native.patch'),files={'energyplus':runtime_build.sha(base/'energyplus')})
    (root/'runtime.json').write_text(json.dumps(manifest));assert runtime_build.available()==manifest
    assert runtime_build.available()==manifest
    (base/'energyplus').write_text('tampered')
    with pytest.raises(ValueError,match='hash mismatch'):runtime_build.available()


@pytest.mark.parametrize('forbidden',['Generator:Photovoltaic','SolarCollector:FlatPlate:Water','Daylighting:Controls','ShadingProperty:Reflectance'])
def test_unused_context_filter_never_enabled_for_flux_consumers(monkeypatch,forbidden):
    monkeypatch.setattr(runtime_build,'available',lambda:{'fixture':True})
    p={'Building':{'building':{'solar_distribution':'FullExterior'}}}
    assert runtime_build.environment(p)=={'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'1'}
    p[forbidden]={}
    assert runtime_build.environment(p)=={'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'0'}
    p={'Building':{'building':{'solar_distribution':'FullExteriorWithReflections'}}}
    assert runtime_build.environment(p)=={'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'0'}


@pytest.mark.parametrize('seasonal',[False,True])
def test_patched_native_preserves_all_thermal_results_against_official(tmp_path,seasonal):
    from test_composite_zones import compound_fixture
    from test_shading_compiler import surface
    if not runtime_build.available():pytest.skip('Pinned compiled runtime required')
    stock=energy.SUNIO_RUNTIME/'energyplus/energyplus'
    if not stock.is_file():pytest.skip('Official comparison executable required')
    p,weather=energy.epjson(compound_fixture())
    p['Shading:Building:Detailed']={'neighbor':surface([[0,-1,0],[0,-1,8],[10,-1,8],[10,-1,0]],'leaves' if seasonal else '')}
    if seasonal:
        p['Schedule:Compact']={'leaves':dict(schedule_type_limits_name='fraction',data=[{'field':'Through: 4/30'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.7},{'field':'Through: 10/31'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.15},{'field':'Through: 12/31'},{'field':'For: AllDays'},{'field':'Until: 24:00'},{'field':.7}])}
    p['ShadowCalculation']={'context':dict(shading_calculation_method='PolygonClipping',polygon_clipping_algorithm='SutherlandHodgman',maximum_figures_in_shadow_overlap_calculations=200000)}
    # Several partially overlapping opaque and seasonal casters exercise
    # ordering and early full coverage, not merely the receiver skip.
    for i in range(4):
        x=-2+i*.7; y=-2-i*.4
        p['Shading:Building:Detailed']['opaque-'+str(i)]=surface([[x,y,0],[x,y,5+i*.4],[x+3,y,5+i*.4],[x+3,y,0]])
    outputs=[];temperatures=[]
    for name,binary,flag in [('official',stock,{}),('patched-unfiltered',runtime_build.binary(),{'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'0'}),('patched-filtered',runtime_build.binary(),{'REBUILD_SKIP_UNUSED_CONTEXT_RECEIVERS':'1'})]:
        out=tmp_path/name;out.mkdir();path=out/'input.epJSON';path.write_text(json.dumps(p))
        result=solver_runner.run([str(binary),'-w',weather['path'],'-d',str(out),str(path)],out,extra_env=flag,max_seconds=90,poll_seconds=.05)
        assert result['returncode']==0,(out/'eplusout.err').read_text()
        from backend.shading_compiler import diagnostic_audit
        assert diagnostic_audit(p,(out/'eplusout.err').read_text())['thermal_receivers_valid']
        if name=='patched-filtered':assert 'all thermal casters retained' in result['stdout']
        else:assert 'all thermal casters retained' not in result['stdout']
        outputs.append(energy.read_results(out/'eplusout.sql'))
        with sqlite3.connect(out/'eplusout.sql') as c:
            temperatures.append(c.execute("SELECT d.KeyValue,r.TimeIndex,r.Value FROM ReportData r JOIN ReportDataDictionary d USING(ReportDataDictionaryIndex) WHERE d.Name='Zone Mean Air Temperature' ORDER BY d.KeyValue,r.TimeIndex").fetchall())
    for values in outputs[1:]:
        for month,original in zip(values['monthly'],outputs[0]['monthly']):
            assert month==pytest.approx(original,abs=.001)
    assert len(temperatures[0])==8760*len(p['Zone'])
    for temperatures_other in temperatures[1:]:
        assert len(temperatures_other)==len(temperatures[0])
        for row,original in zip(temperatures_other,temperatures[0]):
            assert row[:2]==original[:2]
            assert row[2]==pytest.approx(original[2],abs=1e-7)


def test_runtime_preparation_is_a_registered_async_revision_guarded_operation(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend import app as application
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    client=TestClient(application.app,base_url="http://127.0.0.1")
    doc=client.post('/api/projects',json={'name':'Runtime guard'}).json();project=doc.get('document',doc)
    project_id=project['id'];revision=project['revision']
    calls=[]
    monkeypatch.setattr(application.POOL,'submit',lambda *args:calls.append(args))
    response=client.post(f'/api/projects/{project_id}/energy-export/prepare-runtime',json={'revision':revision})
    assert response.status_code==200,response.text
    job=response.json();assert job['kind']=='energyplus-runtime-build' and job['status']=='queued'
    assert calls[0][0]==runtime_build.build
    assert store.get(project_id).revision==revision
    bad=client.post(f'/api/projects/{project_id}/energy-export/prepare-runtime',json={'revision':revision-1})
    assert bad.status_code==409
    assert store.request_job_cancel(job['id'])['status']=='cancelled'
