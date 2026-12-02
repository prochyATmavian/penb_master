import copy
import pytest
from backend.energy_signature import signature
from backend import energy,energy_export,store
from test_composite_zones import compound_fixture


def test_physical_identity_ignores_only_harmless_context_reindexing():
    p,_=energy.epjson(compound_fixture())
    coords=[[0,-1,0],[5,-1,0],[10,-1,0],[10,-1,8],[0,-1,8]]
    p['Shading:Building:Detailed']={'tree-original':dict(transmittance_schedule_name='leaves',number_of_vertices=5,vertices=[{'vertex_'+a+'_coordinate':v for a,v in zip('xyz',point)} for point in coords])}
    changed=copy.deepcopy(p);raw=changed['Shading:Building:Detailed'].pop('tree-original');raw['vertices'].pop(1);raw['number_of_vertices']=4
    changed['Shading:Building:Detailed']['same-geometry-new-id']=raw
    changed['Output:Diagnostics']={'extra':{'diagnostics':[{'key':'DisplayExtraWarnings'}]}}
    assert signature(p)==signature(changed)
    for field in ['material','weather','schedule','geometry','shadow']:
        other=copy.deepcopy(changed)
        if field=='material':other['Material']['wall']['conductivity']+=.01
        if field=='weather':other['Site:Location']['location']['latitude']+=.001
        if field=='schedule':other['Schedule:Constant']['heating']['hourly_value']+=.1
        if field=='geometry':next(iter(other['BuildingSurface:Detailed'].values()))['vertices'][0]['vertex_z_coordinate']+=.01
        if field=='shadow':other['ShadowCalculation']={'context':{'shading_calculation_method':'PixelCounting'}}
        assert signature(p)!=signature(other)
    other=copy.deepcopy(changed);next(iter(other['Shading:Building:Detailed'].values()))['transmittance_schedule_name']='different'
    assert signature(p)!=signature(other)
    other=copy.deepcopy(changed);other['Output:Diagnostics']['extra']['diagnostics'].append({'key':'DoNotMirrorDetachedShading'})
    assert signature(p)!=signature(other)


def test_reuse_rejects_short_incomplete_or_other_project_results(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=compound_fixture()
    for status,annual,scope in [('running',True,'full'),('complete',False,'full'),('complete',True,'geometry')]:
        job=store.new_job(doc.id,'energy-export-check',doc.revision);job.update(status=status,result=dict(annual_result=annual,scope=scope));store.put_job(job)
        with pytest.raises(ValueError,match='původní dokončený'):energy_export.reuse_result(doc,job['id'])


def test_old_native_success_with_shadow_capacity_errors_is_rejected_without_rewriting_history():
    old=dict(kind='energy-export-check',status='complete',result={'diagnostics':'** Warning ** Too many figures [>=50000] in a shadow overlap'})
    checked=energy_export.assessed_job(old)
    assert checked['status']=='failed' and checked['native_execution_status']=='complete'
    assert old['status']=='complete' and 'kapacitu' in checked['error']


@pytest.mark.skipif(not energy.binary().is_file() or not energy.weather_catalog(),reason='Native EnergyPlus required')
def test_reuse_of_real_annual_run_preserves_origin_and_rejects_changed_u(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();doc=store.save(compound_fixture());doc=store.get(doc.id)
    inspected=energy_export.preview(doc);doc=store.save(energy_export.prepare(doc,inspected['preview_sha256']),expected=doc.revision)
    source=store.new_job(doc.id,'energy-export-check',doc.revision);energy_export.run_check(source,doc,scope='full',period='annual')
    assert source['status']=='complete',source.get('error')
    original_revision=doc.revision
    doc=store.save(doc.model_copy(deep=True),expected=doc.revision)
    reused=energy_export.reuse_result(doc,source['id'])
    assert reused['revision']==doc.revision and reused['result']['simulated_revision']==original_revision
    assert reused['result']['input_sha256']==source['result']['input_sha256']
    assert reused['result']['hourly_temperature_rows']==8760*len(doc.thermal_zones)
    import zipfile,json
    with zipfile.ZipFile(tmp_path/'energy-checks'/reused['id']/'check.zip') as z:
        assert 'original-native-run.zip' in z.namelist()
        receipt=json.loads(z.read('reuse-receipt.json'));assert receipt['simulated_revision']==original_revision
    doc.settings.wall_u+=.1
    inspected=energy_export.preview(doc);doc=energy_export.prepare(doc,inspected['preview_sha256'])
    with pytest.raises(ValueError,match='Fyzikální vstup'):energy_export.reuse_result(doc,source['id'])
