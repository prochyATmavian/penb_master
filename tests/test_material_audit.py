import copy
import pytest
from backend import material_audit as m,drawing_workspace as w,document_building as db,building_completion as bc,physical_integrity
from test_document_building import fixture

def model():
    d,r=fixture();d=db.save(d,r);d.building=bc.build(d);return d

def edit(d,op,payload):
    state=w.state(d)
    return w.change(d,w.Change(revision=d.revision,workspace_sha256=state['workspace_sha256'],operation=op,payload=payload))

def fill(d,basis='manual',assignment='manual',**props):
    entries=[dict(feature_id=f['id'],properties=dict(material='Explicit synthetic material',basis=basis,assignment_basis=assignment,state='existing',source_note='Authored source for this functional test.',**props)) for f in w.state(d)['workspace']['features']]
    return edit(d,'set_properties_batch',{'entries':entries})

def test_meshes_colours_and_global_u_do_not_supply_missing_materials():
    d=model();d.settings.wall_u=.5;before=d.model_dump();r=m.assess(d)
    assert not r['complete'] and r['counts']['missing']==r['total'] and r['total']>0
    assert {g['kind'] for g in r['groups']} >= {'wall','floor_ceiling','door','window','roof','partition'}
    assert d.model_dump()==before
    assert not physical_integrity.gate(d)['materials']['complete']

def test_each_native_part_requires_its_own_assignment_and_manual_is_explicit():
    d=fill(model());r=m.assess(d)
    assert r['complete'] and r['identified']==len(d.building['parts']) and not r['assembly_complete']
    assert not r['energy_inputs_applied']
    d=edit(d,'set_properties',dict(feature_id='w1',properties={}))
    r=m.assess(d);assert not r['complete'] and r['unresolved_parts']==['w1']

def test_documented_material_requires_source_and_explicit_spatial_assignment():
    d=fill(model(),basis='documented',assignment='documented')
    assert m.assess(d)['counts']['unverified']==len(d.building['parts'])
    refs=[dict(asset_id='plan',page=1,locator='Explicit material schedule',method='text')]
    d=fill(model(),basis='documented',assignment='inferred',source_refs=refs)
    assert not m.assess(d)['complete'] and m.assess(d)['counts']['inferred']>0
    d=fill(model(),basis='documented',assignment='documented',source_refs=refs)
    assert m.assess(d)['complete'] and m.assess(d)['counts']['documented']==len(d.building['parts'])

def test_changed_sources_geometry_and_wrong_state_cannot_retain_completion():
    d=fill(model());stale=d.model_copy(deep=True);stale.building['parts'][0]['vertices'][0][0]+=.1
    assert m.assess(stale)['counts']['stale']==len(stale.building['parts'])
    stale=d.model_copy(deep=True);stale.evidence[0]['sha256']='changed'
    assert m.assess(stale)['counts']['stale']>0
    d=edit(d,'set_properties',dict(feature_id='w1',properties=dict(material='PVC',basis='manual',state='proposed',source_note='Different proposed state.')))
    assert next(r for r in m.assess(d)['parts'] if r['part_id']=='w1')['status']=='conflict'

def test_batch_preserves_manual_edits_and_invalid_source_is_rejected_atomically():
    d=fill(model());before=d.model_dump()
    with pytest.raises(ValueError,match='ručně'):fill(d,basis='estimated',assignment='inferred')
    assert before==d.model_dump()
    with pytest.raises(ValueError,match='neexistující podklad'):edit(d,'set_properties',dict(feature_id='w1',properties=dict(material='PVC',basis='documented',source_refs=[dict(asset_id='bad',page=1,locator='Missing source',method='text')])))

def test_visual_fragments_are_excluded_and_complete_assembly_is_separate():
    d=fill(model());part=copy.deepcopy(d.building['parts'][0]);part.update(id='fragment',kind='frame',details={'visual_only':True})
    d.building['parts'].append(part)
    r=m.assess(d);assert r['excluded_visual_parts'][0]['part_id']=='fragment' and r['total']==len(d.building['parts'])-1


def test_source_geometry_batch_is_atomic_and_preserves_manual_corrections():
    d=model();ws=w.state(d)['workspace'];v=ws['views'][0]['id']
    first=dict(id='a',name='Source outline',kind='outline',view_id=v,points=[[100,100],[200,100]],origin='ai')
    d=edit(d,'upsert_features_batch',{'features':[first]})
    assert any(f['id']=='a' for f in w.state(d)['workspace']['features'])
    manual={**first,'id':'manual','origin':'manual'};d=edit(d,'upsert_feature',{'feature':manual});before=d.model_dump()
    with pytest.raises(ValueError,match='ručně'):edit(d,'upsert_features_batch',{'features':[{**first,'id':'b'},{**manual,'origin':'ai'}]})
    assert before==d.model_dump()
    with pytest.raises(ValueError,match='různých'):edit(d,'upsert_features_batch',{'features':[first,first]})


def test_unmodeled_openings_and_exposed_roof_cannot_disappear_from_material_completion():
    d=fill(model());v=w.state(d)['workspace']['views'][0]['id']
    d=edit(d,'upsert_feature',{'feature':dict(id='missing-opening',name='Measured source-only window',kind='window',view_id=v,points=[[100,100],[150,100]],model_use='source_only')})
    audit=m.assess(d)
    assert audit['native_parts_materials_complete'] and not audit['complete']
    assert audit['source_only_openings'][0]['feature_id']=='missing-opening'
    d.building['drawing_audit']={'roof_coverage':[dict(block_id='top',uncovered_area_m2=10)]}
    audit=m.assess(d)
    assert audit['unmodeled_construction_gaps'][0]['block_id']=='top' and not audit['assembly_complete']
