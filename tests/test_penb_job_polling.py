"""The model's progress poll must not repeatedly serialize annual PENB books."""
from copy import deepcopy

from fastapi.testclient import TestClient
from backend import store
from backend.app import app
from backend.models import demo_document


def test_lightweight_poll_preserves_progress_other_results_and_saved_jobs(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data')
    store.init()
    doc=store.save(demo_document('Job polling transport fixture; not a calculation'))
    expected={}
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        # Create the live-job fixture after normal startup recovery, which
        # correctly interrupts orphaned jobs left by an earlier process.
        for kind,status in [('penb-assessment','complete'),('penb-pipeline','running'),('simulation','complete')]:
            row=store.new_job(doc.id,kind,doc.revision)
            row.update(status=status,progress='Retained progress',result=dict(transport_test_only='x'*100000))
            store.put_job(row)
            expected[row['id']]=deepcopy(row)
        full=client.get(f'/api/projects/{doc.id}/jobs')
        light=client.get(f'/api/projects/{doc.id}/jobs?omit_penb_results=true')
        assert full.status_code==light.status_code==200
        assert len(light.content)<len(full.content)/2
        full_rows={row['id']:row for row in full.json()}
        for row in light.json():
            original=expected[row['id']]
            assert row['status']==original['status'] and row['progress']==original['progress']
            if row['kind'].startswith('penb-'):
                assert row.pop('result_omitted')is True and 'result'not in row
                assert row=={k:v for k,v in full_rows[row['id']].items()if k!='result'}
            else:
                assert row==full_rows[row['id']]
            assert store.get_job(row['id'])==original
        # Dedicated clients and exports still retrieve the exact complete result.
        row=next(r for r in expected.values()if r['kind']=='penb-assessment')
        assert client.get('/api/jobs/'+row['id']).json()['result']==row['result']
