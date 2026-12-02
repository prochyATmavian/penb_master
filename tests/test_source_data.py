import copy,hashlib
import fitz
import pytest
from fastapi.testclient import TestClient
from backend import source_data as sd,store,energy,app as api
from backend.models import demo_document


@pytest.fixture
def source(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path);store.init()
    doc=demo_document('source-check');folder=tmp_path/'evidence'/doc.id/'ep';folder.mkdir(parents=True)
    pdf=fitz.open()
    for text in ['Existing floor PDL-10: U = 3.000 W/m2K','Layers in an image table','Proposed construction state']:
        p=pdf.new_page();p.insert_text((50,50),text)
    # Even a text-rich page can have its ACTUAL table in an embedded image.
    from PIL import Image
    import io
    buf=io.BytesIO();Image.new('RGB',(40,40),'white').save(buf,format='PNG');pdf[1].insert_image(fitz.Rect(50,80,90,120),stream=buf.getvalue())
    raw=pdf.tobytes();(folder/'source.pdf').write_bytes(raw)
    doc.evidence=[dict(id='ep',filename='source.pdf',pages=3,kind='document',sha256=hashlib.sha256(raw).hexdigest())]
    return doc


def fact(**changes):
    return dict(id='floor-u',subject='Všechny podlahy na zemině',property='u_w_m2k',status='documented',value=3.,unit='W/m2K',
        state='existing',source_refs=[dict(asset_id='ep',page=1,locator='PDL-10',method='visual')],element_ids=[],
        targets=['/settings/floor_u'],scope='whole_building',note='Doložené U celé podlahy; vrstvy zdroj nerozepisuje.',**changes)


def test_pdf_inventory_detects_cad_graphics_without_expanding_vertices(tmp_path,monkeypatch):
    pdf=fitz.open()
    for _ in range(2):
        page=pdf.new_page()
        for row in range(6):page.insert_text((50,50+row*16),'Detailed source text with enough characters to avoid scan classification.')
    shape=pdf[1].new_shape()
    for edge in range(1000):shape.draw_line((50+edge%100,160+edge//100),(51+edge%100,161+edge//100))
    shape.finish();shape.commit()
    raw=pdf.tobytes();path=tmp_path/'cad.pdf';path.write_bytes(raw)
    def no_vertex_expansion(*args,**kwargs):raise AssertionError('Metadata must not expand all CAD vertices')
    monkeypatch.setattr(fitz.Page,'get_drawings',no_vertex_expansion)
    stat=path.stat();pages=sd.pdf_inventory(str(path),stat.st_size,stat.st_mtime_ns,hashlib.sha256(raw).hexdigest())
    assert len(pages)==2 and all(page['text_characters']>80 for page in pages)
    assert pages[0]['visual_required'] is False
    assert pages[1]['visual_required'] is True


def recorded(doc,**changes):return sd.record(doc,sd.Record(revision=doc.revision,facts=[fact(**changes)]))


def test_human_extraction_labels_roundtrip_without_claiming_numeric_transfer(source):
    extra=dict(label='Součinitel prostupu tepla podlahy',category='constructions',display_value='3 W/(m²·K)',next_action='Porovnat se skutečnou podlahou.',followup_steps=[dict(title='Ověřit podlahu',part='Syntetický suterén',instruction='Vyfotit dostupné provedení podlahy.')])
    out=recorded(source,**extra);item=sd.assess(out)['facts'][0]
    assert all(item[k]==v for k,v in extra.items())
    assert item['transfer_status']=='documented_unapplied'
    assert out.settings==source.settings and out.rooms==source.rooms
    # Legacy callers can still record the original schema without display fields.
    assert sd.Fact.model_validate(fact()).label==''


def test_penb_coverage_contains_every_input_family_and_retains_unmapped_requirements(source):
    from backend import penb_input_coverage as pc,penb,penb_workflow
    r=pc.report(source,[],[])
    assert {g['id'] for g in r['groups']}==set(penb.INDEX)
    assert {g['id']:g['calculation_fields'] for g in r['groups']}==penb_workflow.GROUP_FIELDS
    assert len(r['rows'])==len(pc.CATALOG) and all(g['total'] for g in r['groups'])
    assert not r['all_checklist_rows_documented'] and not r['data_completeness_verified']
    assert not r['can_generate_valid_penb']


def test_context_glazing_does_not_satisfy_window_uw_and_missing_rows_cannot_disappear(source):
    from backend import penb_input_coverage as pc
    f=fact();f.update(id='glass',subject='Všechna okna školní budovy',property='glazing',value='dvojsklo',targets=[],unit='popis',requirement_links=[dict(requirement_id='openings.windows',role='context')])
    out=sd.record(source,sd.Record(revision=source.revision,facts=[f]));r=pc.report(out,sd.assess(out)['facts'],[])
    row=next(x for x in r['rows'] if x['id']=='openings.windows')
    assert r['enabled'] and row['status']=='partial' and row['context_fact_ids']==['glass'] and not row['fact_ids']
    assert row['parts']==['Všechna okna školní budovy'] # Uses the exact stored target, never invents a model part.
    empty=pc.report(source,[],[])
    assert any(x['id']=='openings.windows' and x['status']=='missing' for x in empty['rows'])


def test_conditional_absence_needs_explicit_sourced_false_and_stale_absence_reopens(source):
    from backend import penb_input_coverage as pc
    f=fact();f.update(id='no-cooling',property='cooling_present',value=False,targets=[],unit='boolean',requirement_links=[dict(requirement_id='cooling.parameters',role='not_applicable')])
    for patch in [dict(status='missing',value=None),dict(value='ne'),dict(state='unknown'),dict(requirement_links=[dict(requirement_id='climate.dataset',role='not_applicable')])]:
        with pytest.raises(ValueError):sd.Fact.model_validate({**f,**patch})
    out=sd.record(source,sd.Record(revision=source.revision,facts=[f]));facts=sd.assess(out)['facts']
    assert next(x for x in pc.report(out,facts,[])['rows'] if x['id']=='cooling.parameters')['status']=='not_applicable'
    contradictory={**facts[0],'id':'cooling-yes','value':{'capacity_kw':5},'requirement_links':[dict(requirement_id='cooling.parameters',role='value')]}
    assert next(x for x in pc.report(out,[*facts,contradictory],[])['rows'] if x['id']=='cooling.parameters')['status']=='conflict'
    facts[0]['transfer_status']='stale'
    assert next(x for x in pc.report(out,facts,[])['rows'] if x['id']=='cooling.parameters')['status']=='conditional'
    with pytest.raises(ValueError,match='Neznámý požadavek'):sd.Fact.model_validate({**f,'requirement_links':[dict(requirement_id='invented')]})


def test_source_api_returns_requirements_without_running_physical_geometry(source):
    doc=store.save(source);client=TestClient(api.app,base_url='http://127.0.0.1:8765')
    result=client.get('/api/projects/'+doc.id+'/source-data')
    assert result.status_code==200,result.text
    coverage=result.json()['input_coverage']
    assert len(coverage['groups'])==20 and not coverage['can_generate_valid_penb']
    assert store.get(doc.id).model_dump()==doc.model_dump()


def all_pages(doc):
    return sd.record(doc,sd.Record(revision=doc.revision,pages=[
        dict(asset_id='ep',page=1,status='extracted',method='visual',note='Přečteno označení konstrukce a číslo U.',fact_ids=['floor-u']),
        dict(asset_id='ep',page=2,status='excluded',method='visual',note='Testovací obrázek bez skutečných materiálových hodnot.'),
        dict(asset_id='ep',page=3,status='excluded',method='visual',note='Samostatný návrhový stav, mimo tento model stávajícího stavu.')]))


def test_original_failure_known_value_is_not_used_just_because_it_is_recorded(source):
    doc=recorded(source);r=sd.assess(doc)
    assert r['page_counts']==dict(total=3,reviewed=0,unreviewed=3)
    assert r['facts'][0]['transfer_status']=='documented_unapplied'
    assert r['facts'][0]['actual_targets'][0]['current_value']==.8
    with pytest.raises(ValueError,match='Přenos podkladů'):sd.require_ready(doc)
    with pytest.raises(ValueError,match='Přenos podkladů'):energy.epjson(doc)


def test_calculation_receipt_does_not_reopen_source_ingestion_but_old_penb_input_does(source):
    source.evidence.append(dict(source.evidence[0],id='native-result',kind='penb_artifact',penb_role='protocol'))
    assert {p['asset_id'] for p in sd.inventory(source)}=={'ep'}
    # An ordinary supplied certificate is still INPUT evidence even if its
    # caller added a similar role string; only the artifact type is excluded.
    source.evidence.append(dict(source.evidence[0],id='old-penb',penb_role='protocol'))
    assert {p['asset_id'] for p in sd.inventory(source)}=={'ep','old-penb'}
    assert 'native-result' in sd.assets(source)


def test_preview_apply_actual_readback_and_later_manual_drift(source):
    doc=all_pages(recorded(source));request=sd.Selection(revision=doc.revision,fact_ids=['floor-u']);p=sd.preview(doc,request)
    assert p['changes']==[dict(path='/settings/floor_u',before=.8,after=3.)]
    with pytest.raises(ValueError,match='Náhled'):sd.apply(doc,sd.Apply(**request.model_dump(),preview_sha256='wrong'))
    changed=sd.apply(doc,sd.Apply(**request.model_dump(),preview_sha256=p['preview_sha256']))
    assert changed.settings.floor_u==3 and changed.rooms==source.rooms
    assert sd.require_ready(changed)['counts']['documented_used']==1
    changed.settings.floor_u=.7
    assert not sd.assess(changed)['ready']


def test_omitted_entries_retained_and_unseen_image_pages_cannot_be_text_reviewed(source):
    doc=recorded(source)
    doc=sd.record(doc,sd.Record(revision=1,facts=[]))
    assert len(doc.source_data['facts'])==1
    with pytest.raises(ValueError,match='grafiku'):
        sd.record(doc,sd.Record(revision=1,pages=[dict(asset_id='ep',page=2,status='no_model_data',method='text',note='Text neobsahuje žádné údaje, tabulku ignoruji.')]))
    with pytest.raises(ValueError,match='konkrétní údaje'):
        sd.record(doc,sd.Record(revision=1,pages=[dict(asset_id='ep',page=1,status='extracted',method='visual',note='Údaje jsem četl, ale nic jsem nezapsal.')]))


def test_invalid_page_units_local_to_global_and_proposed_baseline_rejected(source):
    for change in [dict(unit='mm'),dict(scope='elements')]:
        f=fact();f.update(change)
        with pytest.raises(ValueError):sd.record(source,sd.Record(revision=1,facts=[f]))
    f=fact();f['source_refs'][0]['page']=4
    with pytest.raises(ValueError,match='stránka'):sd.record(source,sd.Record(revision=1,facts=[f]))
    f=fact();f['state']='proposed'
    # State compatibility belongs to the actual document context, not to a
    # context-free Fact parser (which must also support a new-build design).
    with pytest.raises(ValueError,match='Návrhový'):sd.record(source,sd.Record(revision=1,facts=[f]))


def test_explicit_design_state_roundtrip_application_and_old_client_preservation(source):
    store.save(source);client=TestClient(api.app,base_url='http://127.0.0.1:8765');url='/api/projects/source-check/source-data'
    proposed=fact();proposed['state']='proposed';proposed['source_refs'][0]['page']=3
    context=dict(state='proposed',note='Explicit reconstruction of the proposed design, not the existing building.',source_refs=[dict(asset_id='ep',page=3,locator='Title: proposed construction',method='visual')])
    r=client.post(url,json=dict(revision=1,facts=[proposed],model_context=context));assert r.status_code==200,r.text
    assert r.json()['model_state']=='proposed' and r.json()['counts']['documented_unapplied']==1
    p=client.post(url+'/preview',json=dict(revision=2,fact_ids=['floor-u']));assert p.status_code==200,p.text
    r=client.post(url+'/apply',json=dict(revision=2,fact_ids=['floor-u'],preview_sha256=p.json()['preview_sha256']));assert r.status_code==200,r.text
    assert r.json()['counts']['documented_used']==1 and r.json()['model_state']=='proposed'
    doc=store.get(source.id);assert doc.settings.floor_u==3 and doc.source_data['facts'][0]['state']=='proposed'
    old=doc.model_copy(deep=True);old.source_data=None
    restored=store.save(old,expected=doc.revision)
    assert restored.source_data['model_context']==doc.source_data['model_context']
    assert sd.assess(store.get(source.id))['counts']['documented_used']==1
    # An existing-state observation cannot silently enter this design input.
    existing=fact();existing['id']='existing-floor'
    with pytest.raises(ValueError,match='modelovanému stavu'):sd.record(restored,sd.Record(revision=restored.revision,facts=[existing]))
    with pytest.raises(ValueError,match='Neznámý stav'):sd.Fact.model_validate(dict(proposed,state='unknown'))


def test_changed_design_context_source_blocks_even_an_unchanged_fact(source,tmp_path):
    original=tmp_path/'evidence'/source.id/'ep'/'source.pdf';folder=original.parent.parent/'context';folder.mkdir();(folder/'source.pdf').write_bytes(original.read_bytes())
    source.evidence.append(dict(source.evidence[0],id='context'))
    f=fact();f['state']='proposed'
    context=dict(state='proposed',note='This separate source establishes the intended proposed model state.',source_refs=[dict(asset_id='context',page=3,locator='Proposed model title',method='visual')])
    doc=sd.record(source,sd.Record(revision=1,facts=[f],model_context=context))
    doc.evidence[-1]['sha256']='f'*64
    r=sd.assess(doc)
    assert not r['ready'] and any(i['code']=='source_model_context_stale' for i in r['issues'])
    with pytest.raises(ValueError,match='modelovaného stavu se změnil'):sd.preview(doc,sd.Selection(revision=1,fact_ids=['floor-u']))


def test_changed_source_conflict_and_double_insulation_fail_closed(source):
    doc=recorded(source);doc.evidence[0]['sha256']='b'*64
    assert sd.assess(doc)['facts'][0]['transfer_status']=='stale'
    with pytest.raises(ValueError):sd.preview(doc,sd.Selection(revision=1,fact_ids=['floor-u']))
    doc=recorded(source);other=fact();other.update(id='floor-u-disagreement',value=1.2)
    with pytest.raises(ValueError,match='Rozporné'):sd.record(doc,sd.Record(revision=1,facts=[other]))
    doc.settings.floor_insulation_mm=100
    with pytest.raises(ValueError,match='dvakrát'):sd.preview(doc,sd.Selection(revision=1,fact_ids=['floor-u']))


def test_known_u_and_unknown_layers_are_separate_not_a_missing_construction(source):
    doc=recorded(source)
    missing=fact();missing.update(id='floor-layers',property='layers',status='missing',value=None,unit='layers',targets=[],scope='elements')
    doc=sd.record(doc,sd.Record(revision=1,facts=[missing]));r=sd.assess(doc)
    assert [f['transfer_status'] for f in r['facts']]==['documented_unapplied','missing']
    f=fact();f.update(id='roof-u',targets=[],scope='unassigned',subject='Pouze střecha haly')
    doc=sd.record(doc,sd.Record(revision=1,facts=[f]))
    assert sd.assess(doc)['counts']['documented_unapplied']==2


def test_all_approval_and_solver_entry_points_fail_before_jobs_even_accepting_assumptions(source):
    store.save(recorded(source));client=TestClient(api.app,base_url="http://127.0.0.1:8765")
    for path,body in [('/approve',dict(revision=1,accept_assumptions=True)),
        ('/simulate-model-test',dict(revision=1,acknowledge_test_assumptions=True)),
        ('/simulate-test',dict(revision=1,acknowledge_test_assumptions=True)),
        ('/energy-export/check',dict(revision=1,acknowledge_test_assumptions=True))]:
        r=client.post('/api/projects/source-check'+path,json=body)
        assert r.status_code==422,r.text
        assert 'Přenos podkladů' in r.json()['detail']
    assert store.jobs(source.id)==[] and store.get(source.id).approved_revision is None


def test_actual_api_sequence_and_revision_guard(source):
    store.save(source);client=TestClient(api.app,base_url="http://127.0.0.1:8765");url='/api/projects/source-check/source-data'
    r=client.post(url,json=dict(revision=1,facts=[fact()]));assert r.status_code==200,r.text
    assert r.json()['revision']==2 and r.json()['counts']['documented_unapplied']==1
    stale=client.post(url,json=dict(revision=1,facts=[]));assert stale.status_code==409
    p=client.post(url+'/preview',json=dict(revision=2,fact_ids=['floor-u'])).json()
    r=client.post(url+'/apply',json=dict(revision=2,fact_ids=['floor-u'],preview_sha256=p['preview_sha256']))
    assert r.status_code==200,r.text
    assert r.json()['counts']['documented_used']==1 and store.get(source.id).settings.floor_u==3.
    assert not r.json()['ready']  # Recording/applying one fact cannot close 3 pages.


def test_old_clients_and_restore_cannot_erase_known_facts(source):
    doc=store.save(recorded(source))
    old=source.model_copy(deep=True);old.source_data=None
    saved=store.save(old,expected=doc.revision)
    assert saved.source_data['facts'][0]['value']==3.
    f=fact();f.update(status='missing',value=None,targets=[])
    with pytest.raises(ValueError,match='Dříve doloženou'):
        sd.record(saved,sd.Record(revision=saved.revision,facts=[f]))


def test_a_few_inspected_pages_do_not_complete_the_workflow_step(source):
    from backend import reconstruction_review as review,workflow
    req=review.Request(revision=1,scope='Original source inspection contains only one actually viewed page.',
        inspected_pages=[dict(asset_id='ep',page=1)],items=[dict(id='floor',topic='materials',status='documented',
            description='Doložený tepelný parametr podlahy',value='U=3',basis='document',uncertainty='Skladba vrstev není uvedena.',
            next_action='Přenést konkrétní hodnotu do backendu.',source_refs=[dict(asset_id='ep',page=1)])])
    doc=review.save(source,req)
    plan=review.document_plan(doc,workflow.BuildingFacts())
    steps={s['id']:s for s in plan['steps']}
    assert steps['inspect']['status']!='done'
    assert steps['source_data_transfer']['required'] and steps['source_data_transfer']['status']=='needs_review'
