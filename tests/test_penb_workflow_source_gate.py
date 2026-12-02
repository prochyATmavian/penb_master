"""Source page errors must be actionable input issues, never a surfaces crash."""
import hashlib
from backend import penb_workflow,source_data,store
from backend.models import demo_document
from test_penb_workflow import supplied


def fixture(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path)
    doc=supplied(demo_document('source-gate'),address='Synthetic source-gate address')
    content=b'Synthetic source-gate address; fixture only, not a real building.'
    asset=dict(id='original',kind='document',filename='source.txt',sha256=hashlib.sha256(content).hexdigest(),bytes=len(content))
    folder=tmp_path/'evidence'/doc.id/asset['id'];folder.mkdir(parents=True)
    (folder/asset['filename']).write_bytes(content);doc.evidence.append(asset)
    return doc,folder/asset['filename']


def test_unreviewed_page_returns_actionable_blocker_and_can_be_closed(tmp_path,monkeypatch):
    doc,path=fixture(tmp_path,monkeypatch)
    r=penb_workflow.report(doc)
    assert not r['building_inputs']['complete']
    assert not r['calculation']['ready_for_working_preview']
    assert r['source_data_review']['page_counts']['unreviewed']==1
    assert any(x['path']=='source_data' for x in r['building_inputs']['conflicts'])
    assert not any(x['path']=='source_data' for x in r['engine']['unsupported_inputs'])
    assert r['questions'][0]['tools']==['get_source_data','record_source_data']
    index=next(n for n,row in enumerate(doc.penb['inputs']) if row['key']=='identity')
    doc=source_data.record(doc,source_data.Record(revision=doc.revision,
        facts=[dict(id='address',subject='Address from synthetic fixture',property='address',status='documented',
            value='Synthetic source-gate address',unit='text',scope='whole_building',
            source_refs=[dict(asset_id='original',page=1,locator='First sentence of synthetic source',method='text')],
            targets=[f'/penb/inputs/{index}/value/address'],note='Literal software fixture address, no real building or AI extraction acceptance.')],
        pages=[dict(asset_id='original',page=1,status='extracted',method='text',fact_ids=['address'],
            note='The synthetic address is the only page fact in this targeted fixture.')]))
    accepted=penb_workflow.report(doc)
    assert accepted['source_data_review']['ready']
    assert accepted['calculation']['ready_for_working_preview']
    assert not accepted['can_issue']
    path.write_text('Changed source, without renewing its registered hash.')
    stale=penb_workflow.report(doc)
    assert not stale['calculation']['ready_for_working_preview']
    assert not stale['source_data_review']['ready']


def test_missing_file_is_reported_without_attempting_surface_assignments(tmp_path,monkeypatch):
    doc,path=fixture(tmp_path,monkeypatch);path.unlink()
    r=penb_workflow.report(doc)
    assert not r['calculation']['ready_for_working_preview']
    assert r['source_data_review']['issues'][0]['code']=='source_page_unreviewed'
    assert any('chyba čtení' in i['reason'] for i in r['building_inputs']['conflicts'])
