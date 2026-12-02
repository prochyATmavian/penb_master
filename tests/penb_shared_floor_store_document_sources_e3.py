"""E3/F: explicit consolidation of existing fictional identity/area sources.

No measurement, source norm, numerical operand, document-data value or name
is changed. The new paper F explicitly adopts the existing facts before
this successor case produces any output; exact per-input source contracts
remain in force rather than being widened to subset matching.
"""
from copy import deepcopy
import hashlib
import json

from backend import penb,source_data,store
from penb_shared_floor_store_document_sources import ASSET as SOURCE_E,physical_intake,digest
from penb_shared_floor_store_document_sources_e2 import prepared_documented_shared_case_e2

SOURCE_F='F-consolidated-sourceE3-identity-area'
SOURCE_B7='B7-explicit-building-source'
SOURCE_D='B7-shared-H-TV-source-D'


def prepared_documented_shared_case_e3(tmp_path,monkeypatch):
    client,doc,body,prior=prepared_documented_shared_case_e2(tmp_path,monkeypatch)
    before=doc.model_dump(mode='json');records=deepcopy(list(penb.input_map(doc).values()))
    groups={row['key']:row for row in records};identity=groups['identity'];area=groups['reference_area']
    numeric_before=physical_intake(records)
    identity_value=deepcopy(identity['value']);area_value=deepcopy(area['value'])
    table=identity_value['calculation']['document_data']['zone_reference_areas_m2']
    assert area_value['value_m2']==area_value['calculation']['energy_reference_area_m2']==140.
    assert area_value['zone_external_areas_m2']==table=={'z':90.,'z2':50.}
    assets={row['id']:row for row in doc.evidence}
    assert all(aid in assets for aid in (SOURCE_B7,SOURCE_D,SOURCE_E))
    ledger=deepcopy(doc.source_data);oldfacts={f['id']:f for f in ledger['facts']}
    old_global=oldfacts['external-reference-area'];old_table=oldfacts['zone-external-reference-area-table']
    authored=dict(authored_hypothetical=True,successor='E3/F',
        no_real_building_or_product_authentication=True,
        declaration='This paper consolidates and explicitly adopts the current complete identity from authored sourcesD/E and the exact external-area facts from original sourceB7. It creates no new measurement and uses no calculated output to choose facts.',
        current_identity_FULL_value=identity_value,reference_area_FULL_value=area_value,
        zone_external_reference_areas_m2=deepcopy(table),
        B7_exact_original_asset_sha256=assets[SOURCE_B7]['sha256'],
        source_D_E_lineage=[dict(asset_id=aid,filename=assets[aid]['filename'],sha256=assets[aid]['sha256']) for aid in (SOURCE_D,SOURCE_E)],
        superseded_Input_source_refs=dict(identity=identity['source_refs'],reference_area=area['source_refs']),
        retained_original_area_facts=[old_global,old_table],
        preservation='All calculation groups, all DocumentData fields including their original source-basis values, rooms, settings, profiles, geometry, system efficiencies,30kW shared device,3.8kWp PV and both LED metadata records are retained unchanged; original sources and facts stay archived. Only the identity/reference_area Input provenance is consolidated.',
        prior_source_E2_receipt=prior)
    raw=('AUTHORED FICTIONAL CONSOLIDATED SOURCE F, BEFORE ANY E3 OUTPUT.\n'+
        json.dumps(authored,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
    source_sha=hashlib.sha256(raw).hexdigest()
    path=store.DATA/'evidence'/doc.id/SOURCE_F/'source.txt';path.parent.mkdir(parents=True,exist_ok=False);path.write_bytes(raw)
    doc.evidence.append(dict(id=SOURCE_F,filename='source.txt',kind='document',pages=1,sha256=source_sha))
    b7_input_ref=next(deepcopy(r) for r in identity['source_refs'] if r['asset_id']==SOURCE_B7 and r['page']==1)
    for row in (identity,area):
        row['source_refs']=[deepcopy(b7_input_ref),dict(asset_id=SOURCE_F,page=1)]
        row['source_note']+=(' E3/F explicitly consolidates the unchanged current identity and sourceB7 total/zone external-area values; originalD/E assets remain in the registry and are adopted byF. These exact values are not newly measured or fitted.')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=[identity,area]))
    positions={row['key']:n for n,row in enumerate(doc.penb['inputs'])}
    archived=[];fresh=[]
    for original,newid,pointer,locator in [
            (old_global,'F-E3-global-reference-area',f'/penb/inputs/{positions["reference_area"]}/value/value_m2','Explicit adoption of originalB7 global exterior reference area140m2'),
            (old_table,'F-E3-zone-reference-area-table',f'/penb/inputs/{positions["identity"]}/value/calculation/document_data/zone_reference_areas_m2','Explicit adoption of originalB7 exterior zone table z90m2/z2 50m2')]:
        archived_fact={key:deepcopy(original[key]) for key in source_data.Fact.model_fields if key in original}
        archived_fact.update(disposition='exclude',targets=[],note=original['note']+' Archived only in the E3 successor; exact original value and sources retained, replaced by explicit F consolidation.')
        archived.append(archived_fact)
        b7_fact_ref=next(deepcopy(r) for r in original['source_refs'] if r['asset_id']==SOURCE_B7 and r['page']==1)
        new={key:deepcopy(original[key]) for key in source_data.Fact.model_fields if key in original}
        new.update(id=newid,subject='Authored fictional E3 sourceF consolidation',targets=[pointer],
            source_refs=[b7_fact_ref,dict(asset_id=SOURCE_F,page=1,method='text',locator=locator)],
            note='Same exact originalB7 numerical value, explicitly adopted by sourceF before any E3 output; D/E metadata are separately adopted in the full identity paper. No new measurement, result fitting or acceptance flag.')
        fresh.append(new)
    prior_page=next(row for row in ledger['pages'] if row['asset_id']==SOURCE_B7 and row['page']==1)
    b7_page={key:deepcopy(prior_page[key]) for key in source_data.PageReview.model_fields if key in prior_page}
    b7_page['fact_ids']=[*b7_page['fact_ids'],*[f['id'] for f in fresh]]
    b7_page['note']+=' E3 sourceF explicitly adopts the same exact total and zone-area table; new factIDs are reviewed against these unchanged original bytes.'
    f_page=dict(asset_id=SOURCE_F,page=1,status='extracted',method='text',fact_ids=[f['id'] for f in fresh],
        note='Full current identity and exact B7 external-area140m2/zone90+50m2 values reviewed as the explicitly adopted E3 scenario, before output; originalD/E lineage and numerical facts retained.')
    doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=[*archived,*fresh],pages=[b7_page,f_page]))
    doc=store.save(doc,expected=doc.revision)
    after=doc.model_dump(mode='json');newgroups=penb.input_map(doc)
    assert physical_intake(list(newgroups.values()))==numeric_before
    assert newgroups['identity']['value']==identity_value and newgroups['reference_area']['value']==area_value
    for key in ('rooms','settings','name'):assert before[key]==after[key],key
    for aid,asset in assets.items():assert next(a for a in doc.evidence if a['id']==aid)==asset,aid
    for fid,original in oldfacts.items():
        found=next(f for f in doc.source_data['facts'] if f['id']==fid)
        if fid not in (old_global['id'],old_table['id']):assert found==original,fid
        else:
            assert found['value']==original['value'] and found['source_refs']==original['source_refs'] and found['source_hashes']==original['source_hashes']
    return client,doc,dict(body,revision=doc.revision),dict(prior,
        provenance_wrapper='E3/F-consolidated-identity-and-external-area',source_F_asset=SOURCE_F,source_F_sha256=source_sha,
        original_E2_document_revision=before['revision'],E3_document_revision=doc.revision,
        doc_name_unchanged=True,source_B7_D_E_assets_and_hashes_preserved=True,
        old_area_fact_values_and_provenance_archived=True,new_active_area_fact_ids=[f['id'] for f in fresh],
        identity_value_and_entire_DocumentData_exactly_preserved=True,
        physical_calculation_groups_exactly_preserved=True,physical_calculation_groups_sha256=digest(numeric_before),
        source_ref_equality_preserved_without_validator_change=True,annual_called=False,whole_PENB_accepted=False,can_issue=False)
