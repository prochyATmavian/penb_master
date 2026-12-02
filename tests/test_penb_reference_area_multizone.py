"""Real source-byte/table bindings, no PDE, vendor or approved-input seam."""
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import shutil

import pytest

from backend import store,penb_workflow,penb_project_adapter,epb_building
from backend import penb_reference_area_multizone as multi
from backend import penb_reference_area_binding as public
from backend.penb_useful_area_binding import document_identity,digest
from penb_floor_store_b7_sources import prepared_api_case


@pytest.fixture(scope='module')
def original(tmp_path_factory):
    path=tmp_path_factory.mktemp('multizone-EVP-source')
    patch=pytest.MonkeyPatch()
    patch.setattr(epb_building,'calculate',lambda *a,**k:pytest.fail('No annual solver in source binding tests.'))
    client,doc,body=prepared_api_case(path,patch)
    cfg=penb_workflow.configuration(doc)
    compiled=penb_project_adapter.compile_project(doc,cfg)
    source=store.DATA/'evidence'/doc.id/'B7-explicit-building-source'/'source.txt'
    raw=source.read_bytes()
    yield doc,cfg,compiled,source,raw
    patch.undo()


@pytest.fixture
def case(original):
    original[3].write_bytes(original[4])
    return deepcopy(original[:3]),original[3]


def observe(case):
    (doc,cfg,compiled),_=case
    return multi.observe(doc,compiled,cfg)


def reseal_document_identity(doc,compiled):
    # Identity alone must not be a source approval; tests separately mutate
    #exact facts/pages/bytes after making this deliberately stronger challenge.
    compiled['source_document_identity']=document_identity(doc)


def test_explicit_total_and_source_owned_90_50_table_are_distinct_from_net80_48(case):
    row=observe(case)
    assert row['energy_reference_area_verified'],(row['binding_reasons'],row['reasons'])
    assert row['energy_reference_area_m2']==140.
    assert row['useful_internal_area_m2']==128.
    assert row['zone_external_reference_areas_m2']=={'z':90.,'z2':50.}
    assert row['zone_delineation_review']['data_binding_verified']
    assert row['useful_internal_area_review']['useful_internal_area_source_verified']
    assert len(row['source_facts'])==2
    assert {r['property'] for r in row['source_facts']}=={public.PROPERTY,multi.TABLE_PROPERTY}
    assert row['zone_areas_never_proportionally_allocated_from_net_area']
    assert not row['semantic_extraction_certified'] and not row['global_input_completeness_accepted']
    assert not row['full_czech_penb_validated'] and not row['can_issue']
    raw=dict(row);raw.pop('observation_sha256')
    assert digest(raw)==row['observation_sha256']


@pytest.mark.parametrize('mutation',['missing_whole','missing_table','table_scope','table_ids','table_unit',
    'table_target','table_status','table_disposition','page_review','page_fact_id','page_hash',
    'whole_value','table_value','metadata_table','missing_stair_fact'])
def test_stale_or_partial_source_table_cannot_be_approved_by_metadata(case,mutation):
    (doc,cfg,compiled),_=case
    facts=doc.source_data['facts'];whole=next(f for f in facts if f['property']==public.PROPERTY)
    table=next(f for f in facts if f['property']==multi.TABLE_PROPERTY)
    if mutation=='missing_whole':facts.remove(whole)
    elif mutation=='missing_table':facts.remove(table)
    elif mutation=='table_scope':table['scope']='whole_building'
    elif mutation=='table_ids':table['element_ids']=['z']
    elif mutation=='table_unit':table['unit']='m'
    elif mutation=='table_target':table['targets']=[table['targets'][0]+'/z']
    elif mutation=='table_status':table['status']='estimated'
    elif mutation=='table_disposition':table['disposition']='defer'
    elif mutation=='page_review':doc.source_data['pages']=[]
    elif mutation=='page_fact_id':doc.source_data['pages'][0]['fact_ids'].remove(table['id'])
    elif mutation=='page_hash':doc.source_data['pages'][0]['sha256']='0'*64
    elif mutation=='whole_value':whole['value']=140.01
    elif mutation=='table_value':table['value']['z']=90.01
    elif mutation=='metadata_table':
        row=next(r for r in doc.penb['inputs'] if r['key']=='reference_area')
        row['value']['zone_external_areas_m2']['z']=90.01
    else:doc.source_data['facts']=[f for f in facts if f['id']!='no-stair-inventory']
    reseal_document_identity(doc,compiled)
    row=multi.observe(doc,compiled,cfg)
    assert not row['energy_reference_area_verified'],mutation


@pytest.mark.parametrize('mutation',['source_bytes','physical_zone','config_zone','unconditioned',
    'external_unconditioned','ghost_table_zone','unknown_area','bool_area','total_0_01','allocation_0_01',
    'geometry_XML','geometry_closed','duplicate_quantity','source_shape','source_revision','cfg_hash',
    'missing_document_data','missing_model','missing_source','wrong_delineation','claimed_PASS'])
def test_current_typed_zone_geometry_and_all_conditioned_boundary_are_required(case,mutation):
    (doc,cfg,compiled),source=case
    if mutation=='source_bytes':source.write_text('CHANGED source bytes; old page/table are no longer authenticated.\n')
    elif mutation=='physical_zone':compiled['actual'].zones.pop()
    elif mutation=='config_zone':cfg.zones.pop('z2')
    elif mutation=='unconditioned':compiled['actual'].zones[1].unconditioned=True
    elif mutation=='external_unconditioned':compiled['actual'].external_unconditioned=[object()]
    elif mutation=='ghost_table_zone':cfg.document_data.zone_reference_areas_m2['ghost']=1.
    elif mutation=='unknown_area':cfg.document_data.zone_reference_areas_m2['z2']=None
    elif mutation=='bool_area':cfg.document_data.zone_reference_areas_m2['z2']=True
    elif mutation=='total_0_01':cfg.energy_reference_area_m2=140.01
    elif mutation=='allocation_0_01':cfg.document_data.zone_reference_areas_m2['z']=90.01
    elif mutation=='geometry_XML':compiled['geometry_xml']+=' '
    elif mutation=='geometry_closed':compiled['geometry_audit']['enclosure']['closed']=False
    elif mutation=='duplicate_quantity':compiled['quantities'].append(deepcopy(compiled['quantities'][0]))
    elif mutation=='source_shape':doc.rooms[0].polygon[0]=(.01,0.)
    elif mutation=='source_revision':doc.revision+=1
    elif mutation=='cfg_hash':compiled['configuration_sha256']='0'*64
    elif mutation=='missing_document_data':cfg.document_data=None
    elif mutation=='missing_model':compiled['actual']=compiled['actual'].model_dump(mode='json')
    elif mutation=='missing_source':doc=None
    elif mutation=='wrong_delineation':
        row=next(r for r in doc.penb['inputs'] if r['key']=='zones')
        row['value']['delineation']['rooms'][1]['technical_solution_id']='different-than-current-source'
    else:
        doc.source_data=None
        compiled['energy_reference_area_verified']=True
        compiled['area_binding_approved']=True
    try:row=multi.observe(doc,compiled,cfg)
    except (ValueError,TypeError,AttributeError):
        # Deliberately corrupted untyped Pydantic contents may fail at the
        #strict source identity boundary before a review object can be made.
        return
    assert not row['energy_reference_area_verified'],mutation


def test_fresh_reproduction_explicitly_reopens_sources_and_never_copies_saved_flags(case):
    (doc,cfg,compiled),source=case
    row=multi.observe(doc,compiled,cfg)
    proof=multi.reproduce_recorded(row,doc,compiled,cfg)
    assert proof['source_files_reread'] and not proof['no_new_source_authentication']
    assert not proof['external_certification']
    source.write_text('CHANGED after accepted binding.\n')
    with pytest.raises(ValueError,match='cannot be reproduced'):
        multi.reproduce_recorded(row,doc,compiled,cfg)


def test_rehashed_saved_approval_tampering_cannot_replace_rederived_source_facts(case):
    (doc,cfg,compiled),_=case
    row=multi.observe(doc,compiled,cfg)
    row['energy_reference_area_verified']=False
    raw=dict(row);raw.pop('observation_sha256');row['observation_sha256']=digest(raw)
    with pytest.raises(ValueError,match='cannot be reproduced'):
        multi.reproduce_recorded(row,doc,compiled,cfg)


def test_whole_zone_table_sum_uses_fixed_absolute_arithmetic_budget_not_net_proportion(case):
    (doc,cfg,compiled),_=case
    cfg.document_data.zone_reference_areas_m2={'z':90.01,'z2':50.}
    compiled['configuration_sha256']=digest(cfg.model_dump(mode='json'))
    row=multi.observe(doc,compiled,cfg)
    assert 'zone_external_area_sum_differs_from_whole_EVP' in row['binding_reasons']
    assert multi.SUM_ABSOLUTE_TOLERANCE_M2==1e-8


@pytest.mark.parametrize('port',['fact','current','effective'])
def test_source_table_bool_is_not_numeric_one_even_when_python_dictionary_equality_matches(case,port):
    from backend import source_data
    (doc,cfg,compiled),_=case
    report=source_data.assess(doc,include_inventory=True)
    f=next(r for r in report['facts'] if r['property']==multi.TABLE_PROPERTY)
    stored=next(r for r in doc.source_data['facts'] if r['property']==multi.TABLE_PROPERTY)
    expected={'z':139.,'z2':1.}
    f['value']=deepcopy(expected);stored['value']=deepcopy(expected)
    f['actual_targets'][0].update(current_value=deepcopy(expected),effective_value=deepcopy(expected))
    kwargs=dict(pointer=f['targets'][0],value=expected,ids=['z','z2'],
        input_refs={(r['asset_id'],r['page']) for r in f['source_refs']})
    assert multi._table_fact(report,doc,**kwargs) is not None
    if port=='fact':f['value']['z2']=True;stored['value']['z2']=True
    elif port=='current':f['actual_targets'][0]['current_value']['z2']=True
    else:f['actual_targets'][0]['effective_value']['z2']=True
    assert {'z':139.,'z2':True}==expected  # Python trap every numeric-table port rejects.
    assert not multi._numeric_table({'z':139.,'z2':True},['z','z2'])
    assert multi._table_fact(report,doc,**kwargs) is None


def test_same_size_same_mtime_image_mutation_cannot_borrow_inventory_LRU(case):
    from backend import source_data,penb,penb_useful_area_binding
    from PIL import Image
    (doc,cfg,compiled),source=case
    image=source.with_name('source.png');Image.new('RGB',(1,1),(12,34,56)).save(image)
    image_hash=hashlib.sha256(image.read_bytes()).hexdigest();aid=doc.evidence[0]['id']
    doc.evidence[0].update(filename='source.png',sha256=image_hash)
    for fact in doc.source_data['facts']:
        fact['source_hashes'][aid]=image_hash
        for ref in fact['source_refs']:ref['method']='visual'
    doc.source_data['pages'][0].update(sha256=image_hash,method='visual')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,
        inputs=list(penb.input_map(doc).values())))
    reseal_document_identity(doc,compiled)
    compiled['useful_internal_area_binding']=penb_useful_area_binding.observe(doc,compiled)
    original=multi.observe(doc,compiled,cfg)
    assert original['energy_reference_area_verified'],(original['binding_reasons'],original['reasons'])
    assert source_data.inventory(doc)[0]['sha256']==image_hash  # prime file_hash LRU
    stat=image.stat();raw=bytearray(image.read_bytes());raw[-1]^=1
    image.write_bytes(raw);os.utime(image,ns=(stat.st_atime_ns,stat.st_mtime_ns))
    assert image.stat().st_size==stat.st_size and image.stat().st_mtime_ns==stat.st_mtime_ns
    # The existing inventory deliberately demonstrates its cached path; the
    #new proof must independently read and hash actual bytes before using it.
    assert not source_data.inventory(doc)[0]['read_error']
    fresh=multi.observe(doc,compiled,cfg)
    assert not fresh['energy_reference_area_verified']
    assert 'Fresh source byte hash differs' in fresh['source_inventory_error']
    with pytest.raises(ValueError,match='cannot be reproduced'):
        multi.reproduce_recorded(original,doc,compiled,cfg)


def test_identical_restored_sources_in_a_new_runtime_root_are_read_and_reproduced(case,tmp_path,monkeypatch):
    (doc,cfg,compiled),source=case
    original=multi.observe(doc,compiled,cfg)
    new_root=tmp_path/'restored-runtime'
    restored=new_root/'evidence'/doc.id/doc.evidence[0]['id']/doc.evidence[0]['filename']
    restored.parent.mkdir(parents=True);shutil.copy2(source,restored)
    monkeypatch.setattr(store,'DATA',new_root)
    proof=multi.reproduce_recorded(original,doc,compiled,cfg)
    assert proof['source_files_reread'] and not proof['no_new_source_authentication']
    restored.unlink()
    with pytest.raises(ValueError,match='cannot be reproduced'):
        multi.reproduce_recorded(original,doc,compiled,cfg)


def test_negative_without_source_bytes_cannot_claim_authenticated_fresh_reproduction(case):
    (doc,cfg,compiled),_=case
    doc.source_data=None;doc.evidence=[]
    reseal_document_identity(doc,compiled)
    row=multi.observe(doc,compiled,cfg)
    assert not row['energy_reference_area_source_verified']
    with pytest.raises(ValueError,match='Only a source-verified'):
        multi.reproduce_recorded(row,doc,compiled,cfg)


def test_public_typed_multizone_dispatch_and_completed_compiler_binding(case):
    (doc,cfg,_),_=case
    compiled=penb_project_adapter.compile_project(doc,cfg)
    row=public.observe(doc,compiled,cfg)
    assert row['method']==multi.VERSION
    assert row==multi.observe(doc,compiled,cfg)
    assert row['energy_reference_area_verified'] and compiled['energy_reference_area_verified']
    assert compiled['energy_reference_area_binding']==row


def test_public_completion_reproduction_dispatch_keeps_new_fresh_byte_contract(case):
    (doc,cfg,compiled),_=case
    row=multi.observe(doc,compiled,cfg)
    proof=public.reproduce_recorded(row,doc,compiled,cfg)
    assert proof['source_files_reread'] and not proof['no_new_source_authentication']
