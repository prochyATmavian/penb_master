import copy
import json

import pytest

from backend import energy,ground,store,calculation_review
from backend.models import demo_document


def test_pending_temperatures_are_derived_tasks_not_missing_documents():
    d=demo_document('pending-derived-ground')
    d.settings.ground_mode='seasonal-foundation'
    r=calculation_review.report(d)
    assert not r['ready'] and r['ready_for_preparation']
    assert r['input_counts']['derived_pending']==4
    assert all(b['category']=='derived_pending' and b['required_from_user'] is False for b in r['blockers'])
    task=r['preparation_tasks'][0]
    assert task['tool']=='prepare_ground_model' and task['arguments']['baseline_only'] is False
    assert set(task['scenario_ids'])=={'baseline','insulation'}
    assert not any(i['basis']=='missing' and i['subject']=='Zemina' for i in r['inputs'])


def test_failed_reference_never_changes_project_or_creates_soil_profile(monkeypatch,tmp_path):
    monkeypatch.setattr(store,'DATA',tmp_path)
    store.init()
    d=store.save(demo_document('failed-reference'))
    original=d.model_dump()
    def fail(job,doc):
        job.update(status='failed',error='Native reference test failure')
        store.put_job(job)
    monkeypatch.setattr(energy,'compare',fail)
    parent=store.new_job(d.id,'ground-model',d.revision)
    ground.prepare(parent,d)
    assert parent['status']=='failed' and 'reference' in parent['error']
    assert store.get(d.id).model_dump()==original
    assert not list((tmp_path/'ground').glob('*/ground-model.json'))


def test_native_reference_then_slab_all_variants_and_actual_seasonal_comparison(monkeypatch,tmp_path):
    monkeypatch.setattr(store,'DATA',tmp_path)
    monkeypatch.setattr(energy,'DATA',tmp_path)
    store.init()
    d=demo_document('automatic-native-ground')
    d.settings.ground_mode='seasonal-foundation'
    d=store.save(d)
    original=d.model_dump()
    job=store.new_job(d.id,'ground-model',d.revision)
    ground.prepare(job,d)
    assert job['status']=='complete',job.get('error')
    saved=store.get(d.id)
    assert saved.revision==original['revision']+1 and saved.approved_revision is None
    assert saved.model_dump()['rooms']==original['rooms']
    assert saved.model_dump()['variants']==original['variants']
    assert saved.model_dump()['settings']==original['settings']
    gm=saved.ground_model
    assert set(gm['profiles'])=={'baseline','insulation'}
    assert gm['baseline_only'] is False
    assert gm['provenance']['temperature_basis']=='derived'
    assert gm['provenance']['requires_user_temperature_data'] is False
    reference=store.get_job(gm['reference_job_id'])
    assert reference['kind']=='ground-reference' and reference['parent_job_id']==job['id']
    assert reference['status']=='complete' and reference['test_mode'] is True
    ref_doc=json.loads((tmp_path/'runs'/reference['id']/'project.json').read_text())
    assert ref_doc['settings']['ground_mode']=='constant' and ref_doc['ground_model'] is None
    for v in [None,*saved.variants]:
        key=v.id if v else 'baseline'
        profile=gm['profiles'][key]
        assert profile['converged'] and len(profile['floor_monthly_c'])==12
        assert len(profile['indoor_monthly_c'])==12
        model,weather=energy.epjson(saved,v)
        assert 'foundation-floor' in model['SurfaceProperty:OtherSideCoefficients']
    reviewed=calculation_review.report(saved)
    assert reviewed['ready'] and not reviewed['preparation_tasks']
    assert all(s['ground_ready'] for s in reviewed['scenarios'])
    comparison=store.new_job(saved.id,'simulation',saved.revision)
    calculation_review.save_snapshot(comparison,reviewed)
    energy.compare(comparison,saved)
    assert comparison['status']=='complete',comparison.get('error')
    assert len(comparison['result']['variants'])==2
    assert set(v['id'] for v in comparison['result']['ground_comparison']['variants'])=={'baseline','insulation'}
    assert comparison['result']['ground_model']['provenance']['temperature_basis']=='derived'
