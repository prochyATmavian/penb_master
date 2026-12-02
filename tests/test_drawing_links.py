import copy
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from backend import drawing_links as dl,store
from backend.models import Document
from backend.app import app


def fixture():
    d=Document(id='link-test',name='Synthetic correspondence',evidence=[dict(id='pdf',sha256='a'*64,pages=2)])
    v=lambda id_,kind,page:dict(id=id_,asset_id='pdf',page=page,name=id_,kind=kind,state='existing',page_size=[100,100],image_extent=[100,100],crop=[0,0,100,100])
    registry=dl.Registry(title='Test',scope='One window',source_hashes={'pdf':'a'*64},
        views=[v('plan','plan',1),v('section','section',2)],relations=[dict(id='s1',plan_view_id='plan',section_view_id='section',name='Cut',explanation='Source mark',cut_points=[[0,50],[100,50]],office_bbox=[0,0,100,100],office_role='cut')],
        elements=[dict(id='W1',kind='window',plan_view_id='plan',points=[[10,10],[20,10],[20,12],[10,12]],dimensions=dict(width_m=1.5),status='inferred_fragment',reason_code='fragment',explanation='Only frame head remains',needed_evidence='Full existing elevation',links=[dict(view_id='section',bbox=[10,20,20,23],role='fragment',boundary='frame fragment')])])
    return d,registry


def test_source_binding_and_no_fabricated_height():
    d,r=fixture();original=d.model_dump()
    draft=dl.record(d,dl.Record(revision=d.revision,registry=r));assert d.model_dump()==original
    assert dl.state(draft)['current'] and draft.building is None
    r.source_hashes['pdf']='b'*64
    with pytest.raises(ValueError,match='Zdroj'):dl.record(d,dl.Record(revision=d.revision,registry=r))
    _,r=fixture();data=r.model_dump();data['elements'][0]['dimensions']['height_m']=1.8
    with pytest.raises(ValidationError,match='Neověřená výška'):dl.Registry.model_validate(data)


def test_confirmation_only_reviews_link_does_not_accept_dimension_or_approve():
    d,r=fixture();r.elements[0].links[0].measured_profile_height_m=.38
    d=dl.record(d,dl.Record(revision=d.revision,registry=r));info=dl.state(d)
    out=dl.review(d,dl.Review(revision=d.revision,registry_sha256=info['registry_sha256'],item_id='element:W1:section',decision='confirmed',note='Link visible; height still missing'))
    assert dl.state(out)['confirmed_count']==1
    assert out.reconstruction['drawing_links']['registry']['elements'][0]['dimensions']['height_m'] is None
    assert out.reconstruction['drawing_links']['registry']['elements'][0]['links'][0]['measured_profile_height_m']==.38
    assert out.approved_revision is None and out.building==d.building and out.rooms==d.rooms
    assert dl.state(d)['confirmed_count']==0


def test_height_ledger_keeps_explicit_and_scale_evidence_without_creating_geometry():
    d,r=fixture();before=d.model_dump()
    row=dict(id='source-h1',label='Visible frame',view_id='section',kind='window',
             quantity='profile_height',value_m=.38,bbox=[10,20,20,23],method='printed_scale',
             scale_denominator=125,boundary='Partial frame; not the full aperture',state='proposed variant 1',
             target_ids=['W1'],note='Measured from original PDF; transfer remains unresolved.')
    data=r.model_dump();data['height_measurements']=[row]
    r=dl.Registry.model_validate(data);saved=dl.record(d,dl.Record(revision=d.revision,registry=r))
    assert d.model_dump()==before and saved.building is None
    registry=dl.state(saved)['registry'];assert registry['height_measurements'][0]['value_m']==.38
    assert registry['elements'][0]['dimensions']['height_m'] is None
    for field,value in [('view_id','absent'),('scale_denominator',None),('target_ids',['absent']),('bbox',[0,0,101,100])]:
        bad=copy.deepcopy(data);bad['height_measurements'][0][field]=value
        with pytest.raises(ValidationError):dl.Registry.model_validate(bad)


def test_measured_profile_association_and_model_use_are_separate():
    d,r=fixture();data=r.model_dump()
    data['height_measurements']=[dict(id='profile',label='Visible frame',view_id='section',kind='window',
        quantity='profile_height',value_m=.38,bbox=[10,20,20,23],method='printed_scale',scale_denominator=125,
        boundary='Measured frame profile; existing rough aperture unresolved',state='proposed',
        target_ids=['W1'],note='Source geometry retained independently of transfer.')]
    resolution=dict(measurement='complete_profile',association='inferred',model_use='not_applied',
        measurement_ids=['profile'],model_part_ids=[],consensus_sha256='b'*64,
        note='Profile measurable; existing-state transfer not established.')
    data['elements'][0]['height_review']=resolution
    parsed=dl.Registry.model_validate(data);saved=dl.record(d,dl.Record(revision=d.revision,registry=parsed))
    e=dl.state(saved)['registry']['elements'][0]
    assert e['height_review']['measurement']=='complete_profile' and e['dimensions']['height_m'] is None
    assert saved.building is None and saved.approved_revision is None
    for patch in [dict(measurement_ids=['absent']),dict(measurement_ids=[]),
                  dict(model_use='aperture',model_part_ids=['W1']),dict(model_part_ids=['fake'])]:
        bad=copy.deepcopy(data);bad['elements'][0]['height_review'].update(patch)
        with pytest.raises(ValidationError):dl.Registry.model_validate(bad)
    bad=copy.deepcopy(data);bad['height_measurements'][0]['target_ids']=[]
    with pytest.raises(ValidationError):dl.Registry.model_validate(bad)


def test_native_use_receipt_checks_saved_height_and_visual_only_role():
    d,r=fixture();d.id='00000000-0000-0000-0000-000000000001';data=r.model_dump()
    data['native_model_project_id']=d.id
    data['height_measurements']=[dict(id='h',label='Visible profile',view_id='section',kind='window',
        quantity='profile_height',value_m=.38,bbox=[10,20,20,23],method='printed_scale',scale_denominator=125,
        boundary='Visible source range',state='proposed',target_ids=['W1'],note='Not a full rough opening')]
    data['elements'][0]['height_review']=dict(measurement='partial_profile',association='inferred',model_use='source_visual',
        measurement_ids=['h'],model_part_ids=['detail'],consensus_sha256='c'*64,note='Only measured source region shown')
    r=dl.Registry.model_validate(data)
    with pytest.raises(ValueError,match='není uložený'):dl.record(d,dl.Record(revision=d.revision,registry=r))
    d.building=dict(parts=[dict(id='detail',vertices=[[0,0,4],[1,0,4.38]],details=dict(visual_only=True,energy_applied=False))])
    assert dl.record(d,dl.Record(revision=d.revision,registry=r)).building==d.building
    d.building['parts'][0]['vertices'][1][2]=5
    with pytest.raises(ValueError,match='výška dílu'):dl.record(d,dl.Record(revision=d.revision,registry=r))
    d.building['parts'][0]['vertices'][1][2]=4.38;d.building['parts'][0]['details']['energy_applied']=True
    with pytest.raises(ValueError,match='tepelný otvor'):dl.record(d,dl.Record(revision=d.revision,registry=r))


def test_no_counterpart_cannot_be_confirmed():
    d,r=fixture();data=r.model_dump();e=data['elements'][0];e['links']=[];e['status']='missing'
    e['search_regions']=[dict(view_id='section',bbox=[10,20,20,80],note='Projected search strip, not opening edges')]
    r=dl.Registry.model_validate(data);d=dl.record(d,dl.Record(revision=d.revision,registry=r))
    with pytest.raises(ValueError,match='Bez doloženého'):
        dl.review(d,dl.Review(revision=d.revision,registry_sha256=dl.state(d)['registry_sha256'],item_id='element:W1:section',decision='confirmed'))
    e['search_regions'][0]['bbox']=[10,20,101,80]
    with pytest.raises(ValidationError,match='Hledaná oblast'):dl.Registry.model_validate(data)


def test_estimated_aperture_remains_distinct_from_measured_source_profile():
    d,r=fixture();d.id='00000000-0000-0000-0000-000000000001';data=r.model_dump()
    data['native_model_project_id']=d.id;e=data['elements'][0]
    e.update(status='estimated',reason_code='estimated',estimated_dimensions=['height_m','sill_m'],
        dimensions=dict(width_m=1.5,height_m=1.8,sill_m=.8),
        explanation='User authorized a working estimate transferred from a similar window; original whole profile unavailable.',
        height_review=dict(measurement='unavailable',association='inferred',model_use='estimated_aperture',
            measurement_ids=[],model_part_ids=['W1'],consensus_sha256='d'*64,
            note='Whole working aperture estimate; neither observed whole profile nor a fragment claimed as full.'))
    d.building=dict(parts=[dict(id='W1',kind='window',provenance='assumed',vertices=[[0,0,.8],[1.5,0,2.6]],
        details=dict(representation='aperture'))])
    saved=dl.record(d,dl.Record(revision=d.revision,registry=dl.Registry.model_validate(data)))
    result=dl.state(saved)['registry']['elements'][0]
    assert result['status']=='estimated' and result['height_review']['measurement']=='unavailable'
    assert saved.approved_revision is None
    for patch in [dict(estimated_dimensions=[]),dict(status='linked_retained_inferred'),dict(dimensions=dict(width_m=1.5,height_m=1.8,sill_m=-1))]:
        bad=copy.deepcopy(data);bad['elements'][0].update(patch)
        with pytest.raises(ValidationError):dl.Registry.model_validate(bad)
    for patch in [dict(provenance='inferred'),dict(kind='frame'),dict(details=dict(representation='frame_envelope'))]:
        bad=d.model_copy(deep=True);bad.building['parts'][0].update(patch)
        with pytest.raises(ValueError,match='Odhadovaný otvor'):dl.record(bad,dl.Record(revision=d.revision,registry=dl.Registry.model_validate(data)))
    bad=d.model_copy(deep=True);bad.building['parts'][0]['vertices'][1][2]=2.0
    with pytest.raises(ValueError,match='výška dílu'):dl.record(bad,dl.Record(revision=d.revision,registry=dl.Registry.model_validate(data)))


def test_compiler_pieces_must_form_a_whole_coplanar_contiguous_aperture():
    d,r=fixture();d.id='00000000-0000-0000-0000-000000000001';data=r.model_dump();data['native_model_project_id']=d.id
    e=data['elements'][0];e.update(status='estimated',reason_code='estimated',estimated_dimensions=['height_m','sill_m'],
        dimensions=dict(width_m=1.5,height_m=1.8,sill_m=.8),
        height_review=dict(measurement='unavailable',association='inferred',model_use='estimated_aperture',measurement_ids=[],model_part_ids=['W1-a','W1-b'],consensus_sha256='e'*64,note='Complete estimate across a split-level contact.'))
    def piece(id_,lo,hi):return dict(id=id_,kind='window',provenance='assumed',vertices=[[0,0,lo],[1.5,0,hi]],details=dict(representation='aperture',source_opening_id='W1',width_m=1.5))
    d.building=dict(parts=[piece('W1-a',.8,1.7),piece('W1-b',1.7,2.6)])
    parsed=dl.Registry.model_validate(data);dl.record(d,dl.Record(revision=d.revision,registry=parsed))
    bad=d.model_copy(deep=True);bad.building['parts'][1]['vertices'][0][2]=1.8
    with pytest.raises(ValueError,match='souvislý otvor'):dl.record(bad,dl.Record(revision=d.revision,registry=parsed))
    bad=d.model_copy(deep=True);bad.building['parts'][1]['vertices'][0][0]=.1
    with pytest.raises(ValueError,match='stejné polohy'):dl.record(bad,dl.Record(revision=d.revision,registry=parsed))


def test_geometry_change_stales_review_and_reimport_does_not_resurrect_it():
    d,r=fixture();d=dl.record(d,dl.Record(revision=d.revision,registry=r));d=dl.review(d,dl.Review(revision=d.revision,registry_sha256=dl.state(d)['registry_sha256'],item_id='section:s1',decision='confirmed'))
    d.building={'changed':'geometry'};assert not dl.state(d)['current'] and dl.state(d)['confirmed_count']==0
    d=dl.record(d,dl.Record(revision=d.revision,registry=r));assert dl.state(d)['current'] and dl.state(d)['confirmed_count']==0


def test_source_change_and_old_registry_hash_block_review():
    d,r=fixture();d=dl.record(d,dl.Record(revision=d.revision,registry=r));sha=dl.state(d)['registry_sha256'];d.evidence[0]['sha256']='b'*64
    assert not dl.state(d)['current']
    with pytest.raises(ValueError,match='změnily'):dl.review(d,dl.Review(revision=d.revision,registry_sha256=sha,item_id='section:s1',decision='confirmed'))


def test_persistent_api_revision_guards_and_immutable_review_history(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init();d,r=fixture();d=store.save(d)
    c=TestClient(app,base_url='http://127.0.0.1:8765');url=f'/api/projects/{d.id}/drawing-links'
    assert not c.get(url).json()['available']
    a=c.post(url,json=dict(revision=d.revision,registry=r.model_dump()));assert a.status_code==200,a.text
    d=store.get(d.id);info=c.get(url).json();body=dict(revision=d.revision,registry_sha256=info['registry_sha256'],item_id='element:W1:section',decision='confirmed',note='Only link')
    a=c.post(url+'/reviews',json=body);assert a.status_code==200,a.text
    assert c.post(url+'/reviews',json=body).status_code==409
    d=store.get(d.id);assert dl.state(d)['confirmed_count']==1
    changed=d.model_copy(deep=True);changed.reconstruction['drawing_links']['reviews'][0]['note']='silently rewritten'
    with pytest.raises(ValueError,match='Historii'):store.save(changed,expected=d.revision)
    # A model rebuild cannot erase the original source-review evidence.
    changed=d.model_copy(deep=True);changed.reconstruction={'method':'new model'};changed.building={'changed':'geometry'}
    new=store.save(changed,expected=d.revision)
    assert new.reconstruction['drawing_links']['reviews'] and not dl.state(new)['current']


def test_registry_rejects_out_of_page_missing_and_duplicate_views():
    _,r=fixture();data=r.model_dump();data['views'][0]['crop']=[0,0,101,100]
    with pytest.raises(ValidationError):dl.Registry.model_validate(data)
    data=r.model_dump();data['elements'][0]['links'][0]['view_id']='nonexistent'
    with pytest.raises(ValidationError):dl.Registry.model_validate(data)
    data=r.model_dump();data['views'].append(data['views'][0])
    with pytest.raises(ValidationError):dl.Registry.model_validate(data)
