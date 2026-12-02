"""Transport/recovery checks, not annual or normative acceptance evidence."""
from copy import deepcopy
import gzip
import hashlib
import json
import struct

import numpy as np
import pytest
from pydantic import BaseModel

from backend import penb_pipeline_checkpoint as checkpoint
from test_epb_building import analytic_case
from test_penb_active_exports import typed_supply

ENGINE=dict(sha256='a'*64,files={'math.py':'b'*64},runtime={'python':'test'})


def test_replay_archive_preserves_previous_file_on_write_failure(tmp_path, monkeypatch):
    import zipfile
    from backend import penb_pipeline

    dest = tmp_path/'job'
    dest.mkdir()
    (dest/'manifest.json').write_text('{}')
    (dest/'result.json').write_text('{"result": 1}')
    (dest/'old-extra.txt').write_text('not in manifest')
    (dest/'replay.zip').write_bytes(b'previous archive')
    with monkeypatch.context() as patch:
        def interrupted(*args, **kwargs):
            raise OSError('interrupted ZIP write')
        patch.setattr(zipfile.ZipFile, 'write', interrupted)
        with pytest.raises(OSError, match='interrupted ZIP write'):
            penb_pipeline._write_replay_archive(dest, {'result.json': 'digest'})
    assert (dest/'replay.zip').read_bytes() == b'previous archive'
    assert not list(tmp_path.glob('.replay-*'))
    penb_pipeline._write_replay_archive(dest, {'result.json': 'digest'})
    with zipfile.ZipFile(dest/'replay.zip') as archive:
        assert archive.namelist() == ['manifest.json', 'result.json']
        assert archive.read('result.json') == b'{"result": 1}'


def test_complete_typed_payload_roundtrips_without_a_solver(tmp_path,typed_supply,monkeypatch):
    from backend import epb_building
    monkeypatch.setattr(epb_building,'calculate',lambda *a,**k:pytest.fail('Transport must not solve.'))
    model=analytic_case()
    raw=dict(compiled={'actual':model},calculated={'cases':{'actual':{
        'physical_input':model,'applied_ahu_result':{'bound_supply_by_zone':{'Z1':typed_supply}},
        'thermal':{'hourly':[{'power_w':-0.,'temp':1.2345678901234567}]},
        'arrays':np.array([[1.,-0.],[1e-200,1e200]]),'scalar':np.float32(-0.),
        'tuple':('explicit',False,2**70),'map':{checkpoint.TAG:'user text'}}}})
    receipt=checkpoint.write(tmp_path,raw,implementation=ENGINE)
    decoded=checkpoint.load(tmp_path,implementation=ENGINE)
    row=decoded['calculated']['cases']['actual'];before=raw['calculated']['cases']['actual']
    assert decoded['compiled']['actual'].model_dump_json()==model.model_dump_json()
    assert row['physical_input'].model_dump_json()==model.model_dump_json()
    assert row['applied_ahu_result']['bound_supply_by_zone']['Z1'].model_dump_json()==typed_supply.model_dump_json()
    assert type(row['arrays']) is np.ndarray and row['arrays'].dtype==before['arrays'].dtype
    assert row['arrays'].tobytes()==before['arrays'].tobytes()
    assert type(row['scalar']) is np.float32 and row['scalar'].tobytes()==before['scalar'].tobytes()
    assert row['tuple']==before['tuple'] and type(row['tuple']) is tuple
    assert row['map']==before['map']
    assert struct.pack('!d',row['thermal']['hourly'][0]['power_w'])==struct.pack('!d',-0.)
    assert receipt['method_acceptance_cached'] is False and receipt['can_issue'] is False


@pytest.mark.parametrize('mutation',['bytes','engine','runtime','source','envelope','model','dtype','shape','tag'])
def test_corrupt_or_different_engine_checkpoint_cannot_be_reused(tmp_path,mutation):
    checkpoint.write(tmp_path,{'model':analytic_case(),'array':np.array([1.,2.])},implementation=ENGINE)
    engine=deepcopy(ENGINE);target=tmp_path/'calculated.json.gz'
    if mutation=='bytes':target.write_bytes(target.read_bytes()+b'x')
    elif mutation=='engine':engine['sha256']='c'*64
    elif mutation=='runtime':engine['runtime']['python']='changed'
    elif mutation=='source':engine['files']['math.py']='d'*64
    else:
        envelope=json.loads(gzip.decompress(target.read_bytes()))
        if mutation=='envelope':envelope['method_acceptance_cached']=True
        if mutation=='model':envelope['payload']['model']['name']='os.system'
        if mutation=='dtype':envelope['payload']['array']['dtype']='O'
        if mutation=='shape':envelope['payload']['array']['shape']=[999999999]
        if mutation=='tag':envelope['payload']['array'][checkpoint.TAG]='execute'
        raw=gzip.compress(json.dumps(envelope).encode(),mtime=0);target.write_bytes(raw)
        receipt=json.loads((tmp_path/'calculated-receipt.json').read_text())
        receipt.update(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
        (tmp_path/'calculated-receipt.json').write_text(json.dumps(receipt))
    with pytest.raises((ValueError,TypeError)):
        checkpoint.load(tmp_path,implementation=engine)


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),np.array([float('inf')]),object()])
def test_invalid_new_checkpoint_does_not_replace_last_good_commit(tmp_path,bad):
    checkpoint.write(tmp_path,{'power_w':7.},implementation=ENGINE)
    before={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises((ValueError,TypeError)):
        checkpoint.write(tmp_path,{'bad':bad},implementation=ENGINE)
    assert {p.name:p.read_bytes() for p in tmp_path.iterdir()}==before
    assert checkpoint.load(tmp_path,implementation=ENGINE)=={'power_w':7.}


def test_unknown_pydantic_type_is_never_stringified_or_imported(tmp_path):
    class Unregistered(BaseModel):
        value:int
    with pytest.raises(TypeError,match='Unregistered'):
        checkpoint.write(tmp_path,{'model':Unregistered(value=1)},implementation=ENGINE)


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),float('-inf')])
@pytest.mark.parametrize('location',['native_building','nested_typed_supply'])
def test_nonfinite_constructed_typed_fields_cannot_silently_become_null(tmp_path,typed_supply,bad,location):
    checkpoint.write(tmp_path,{'retained':7.},implementation=ENGINE)
    before={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    model=analytic_case()
    if location=='native_building':
        model.zones[0].hours[0].temperature_c=bad
        payload={'physical_input':model}
    else:
        raw={name:getattr(typed_supply,name) for name in type(typed_supply).model_fields}
        raw['supply_temperature_c']=list(raw['supply_temperature_c'])
        raw['supply_temperature_c'][4]=bad
        malformed=type(typed_supply).model_construct(**raw)
        payload={'case':{'applied_ahu_result':{'bound_supply_by_zone':{'Z1':malformed}}}}
    with pytest.raises(ValueError,match='finite'):
        checkpoint.write(tmp_path,payload,implementation=ENGINE)
    assert {p.name:p.read_bytes() for p in tmp_path.iterdir()}==before


@pytest.mark.parametrize('token',['1e400','-1e400','NaN','Infinity','-Infinity'])
def test_overflow_json_tokens_rejected_even_with_consistent_local_receipt(tmp_path,token):
    checkpoint.write(tmp_path,{'power':1.},implementation=ENGINE)
    target=tmp_path/'calculated.json.gz'
    payload=gzip.decompress(target.read_bytes()).replace(b'"power":1.0',b'"power":'+token.encode())
    raw=gzip.compress(payload,mtime=0);target.write_bytes(raw)
    receipt=json.loads((tmp_path/'calculated-receipt.json').read_text())
    receipt.update(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
    (tmp_path/'calculated-receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='Nonfinite'):
        checkpoint.load(tmp_path,implementation=ENGINE)


def test_worker_persists_every_annual_operand_before_document_failure(tmp_path,monkeypatch):
    from backend import store,penb_pipeline as pipeline,penb_pipeline_calculation,penb_document
    from backend.models import demo_document
    from backend.penb_assessment_models import Assessment
    from backend import penb_workflow,penb_project_adapter,penb_active_systems
    from test_penb_workflow import supplied
    from test_penb_legal_scope import request
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=supplied(demo_document('Checkpoint synthetic transport test'),profile='Obyt1',residential=True)
    cfg=penb_workflow.configuration(doc)
    legal=request(area=90);legal['building_id']=doc.id
    body=pipeline.RunRequest(revision=doc.revision,legal_scope=legal,preview_sha256='e'*64)
    inspected=dict(configuration=cfg.model_dump(mode='json'),preview_sha256=body.preview_sha256,
        ready_to_calculate=True,implementation_sha256=ENGINE['sha256'],evidence_workflow={},
        assessment_preview={'evidence_workflow':{'features':{'prepared':True}}})
    model=analytic_case();compiled={'actual':model,'services':{'zones':{}},'configuration_sha256':'f'*64}
    references={'classification':{'case':analytic_case()},'requirement':None}
    calculated={'cases':{'actual':{'physical_input':model,'thermal':{'hourly':[{'power_w':-0.}]},
        'systems':{'hourly':[{'delivered':.123456789}]}}}}
    monkeypatch.setattr(pipeline,'_prepare_run',lambda *a,**k:(deepcopy(inspected),compiled,references))
    monkeypatch.setattr(pipeline,'implementation',lambda:deepcopy(ENGINE))
    def redundant(*a,**k):pytest.fail('The worker must reuse its freshly prepared inputs.')
    monkeypatch.setattr(penb_workflow,'report',redundant)
    monkeypatch.setattr(penb_project_adapter,'compile_project',redundant)
    monkeypatch.setattr(penb_active_systems,'selection',lambda *a,**k:(None,None))
    def calculate(prepared,*a,prepared_references,**k):
        assert prepared is compiled and prepared_references is references
        assert prepared['pipeline_input_features']=={'prepared':True}
        return deepcopy(calculated)
    monkeypatch.setattr(penb_pipeline_calculation,'calculate',calculate)
    def fail_prepare(*a,**k):raise RuntimeError('Deliberate document failure after completed physics')
    monkeypatch.setattr(penb_document,'prepare',fail_prepare)
    # The failure can also happen in compact before document.prepare. Either
    # failure must retain the same full calculation, not only a compact table.
    monkeypatch.setattr(pipeline.penb_assessment,'compact',fail_prepare)
    job=store.new_job(doc.id,'penb-pipeline',doc.revision)
    pipeline.worker(job,doc,body)
    saved=store.get_job(job['id'])
    assert saved['status']=='failed' and 'Deliberate document failure' in saved['error']
    folder=tmp_path/'penb-checkpoints'/doc.id/job['id']
    payload=checkpoint.load(folder,implementation=ENGINE)
    assert payload['calculated']['cases']['actual']['physical_input'].model_dump_json()==model.model_dump_json()
    assert payload['calculated']['cases']['actual']['systems']['hourly']==calculated['cases']['actual']['systems']['hourly']
    assert payload['request_native_json']==body.model_dump_json()
    assert payload['document'].model_dump_json()==doc.model_dump_json()
    assert saved['calculation_checkpoint']['method_acceptance_cached'] is False
    assert not (tmp_path/'penb-pipeline'/doc.id/job['id']/'penb.pdf').exists()


@pytest.mark.parametrize('attack',[None,'project','preview','configuration','engine','receipt','completed','no_checkpoint'])
def test_export_recovery_requires_exact_engine_source_and_fresh_preview(tmp_path,monkeypatch,attack):
    from backend import store,penb_pipeline as pipeline,penb_workflow,epb_building
    from backend.models import demo_document
    from test_penb_workflow import supplied
    from test_penb_legal_scope import request
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=supplied(demo_document('Synthetic recovery contract'),profile='Obyt1',residential=True)
    cfg=penb_workflow.configuration(doc);legal=request(area=90);legal['building_id']=doc.id
    body=pipeline.RunRequest(revision=doc.revision,legal_scope=legal,preview_sha256='e'*64)
    inspected=dict(configuration=cfg.model_dump(mode='json'),preview_sha256=body.preview_sha256,
        ready_to_calculate=True,implementation_sha256=ENGINE['sha256'],evidence_workflow={})
    job=store.new_job(doc.id,'penb-pipeline',doc.revision)
    payload=dict(document=doc,configuration=cfg,request_native_json=body.model_dump_json(),
        compiled={'actual':analytic_case()},calculated={'cases':{'actual':{'physical_input':analytic_case()}}},
        inspected=inspected,original_services={},calculation_elapsed_seconds=12.)
    directory=tmp_path/'penb-checkpoints'/doc.id/job['id']
    receipt=checkpoint.write(directory,payload,implementation=ENGINE)
    job.update(status='failed',calculation_checkpoint=receipt)
    if attack=='completed':job['status']='complete'
    if attack=='no_checkpoint':job.pop('calculation_checkpoint')
    if attack=='receipt':job['calculation_checkpoint']['sha256']='0'*64
    store.put_job(job)
    current=deepcopy(ENGINE)
    if attack=='engine':current['files']['math.py']='0'*64
    monkeypatch.setattr(pipeline,'implementation',lambda:current)
    changed=doc.model_copy(deep=True)
    if attack=='project':changed.name='Changed source revision'
    monkeypatch.setattr(store,'get',lambda key:changed)
    seen=[]
    def fresh_preview(*args,**kwargs):
        seen.append('fresh_preview')
        value=deepcopy(inspected)
        if attack=='preview':value['ready_to_calculate']=False
        if attack=='configuration':value['configuration']['address']='Changed configuration'
        return value
    monkeypatch.setattr(pipeline,'preview',fresh_preview)
    monkeypatch.setattr(epb_building,'calculate',lambda *a,**k:pytest.fail('Recovery cannot call a solver.'))
    def finish(j,d,b,c,compiled,calculated,checked,original,before,started,progress):
        seen.append('fresh_export_gates')
        assert checked==inspected and calculated['cases']['actual']['physical_input'].model_dump_json()==analytic_case().model_dump_json()
        assert j['export_recovery']['method_approval_reused'] is False
        assert store.get_job(j['id'])['status'] == 'running'
        with pytest.raises(ValueError, match='Pouze neúspěšný výstup'):
            pipeline.resume_exports(j['id'])
        with pytest.raises(ValueError, match='Stav úlohy se změnil'):
            store.claim_penb_export_recovery(job, j['export_recovery'])
        j.update(status='complete');store.put_job(j)
    monkeypatch.setattr(pipeline,'_finish_calculated',finish)
    if attack:
        with pytest.raises(ValueError):pipeline.resume_exports(job['id'])
        assert 'fresh_export_gates' not in seen
    else:
        result=pipeline.resume_exports(job['id'])
        assert result['status']=='complete' and seen==['fresh_preview','fresh_export_gates']
        assert result['export_recovery']['implementation_sha256']==ENGINE['sha256']
        assert result['export_recovery']['reused_annual_calculation'] is True
