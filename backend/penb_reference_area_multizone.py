"""Source-bound exterior reference-area table for conditioned multi-zone cases.

The specialist/extractor supplies the total outer-dimension EVP AND each
zone's outer-dimension area in an authenticated source table.  No division
of useful floor area, perimeter allocation, or new geometry formula is used.
This proof is input binding only; it does not accept thermal/system methods.
"""
from copy import deepcopy
import hashlib
import math

from .models import Document
from .penb_useful_area_binding import digest,document_identity

VERSION='multizone-external-energy-reference-area-binding-1'
SCOPE='explicit_source_total_and_zone_external_area_table_all_conditioned'
TABLE_PROPERTY='external_zone_energy_reference_areas_m2'
SUM_ABSOLUTE_TOLERANCE_M2=1e-8


def _positive(v):return type(v) in (int,float) and math.isfinite(v) and v>0


def _numeric_table(value,ids):
    return isinstance(value,dict) and set(value)==set(ids) and all(_positive(v) for v in value.values())


def _read_relevant_source_bytes(doc):
    """Do not mistake inventory's path/size/mtime LRU for fresh byte reads."""
    from . import source_data,store
    from . import penb_useful_area_binding as useful,penb_zone_delineation as zoning
    from .penb_reference_area_binding import PROPERTY
    properties={PROPERTY,TABLE_PROPERTY,useful.POLYGON_PROPERTY,useful.HOLES_PROPERTY,zoning.PROPERTY}
    ledger=doc.source_data or {};needed=set()
    for fact in ledger.get('facts',[]):
        if fact.get('property') in properties:
            needed.update(r['asset_id'] for r in fact.get('source_refs',[]))
    for row in (doc.penb or {}).get('inputs',[]):
        if row.get('key') in ('reference_area','identity','zones'):
            needed.update(r['asset_id'] for r in row.get('source_refs',[]))
    needed.update(r['asset_id'] for r in (ledger.get('model_context') or {}).get('source_refs',[]))
    assets=source_data.assets(doc);observed={}
    root=(store.DATA/'evidence'/doc.id).resolve()
    for aid in sorted(needed):
        asset=assets.get(aid)
        if asset is None:raise ValueError('Referenced area/zoning source asset is missing: '+aid)
        base=(root/aid).resolve();path=(base/asset['filename']).resolve()
        if not base.is_relative_to(root) or not path.is_relative_to(base):
            raise ValueError('Referenced area/zoning source escapes its evidence directory.')
        hasher=hashlib.sha256();size=0
        with path.open('rb') as stream:
            while True:
                block=stream.read(1024*1024)
                if not block:break
                size+=len(block);hasher.update(block)
        actual=hasher.hexdigest()
        if actual!=asset['sha256']:
            raise ValueError('Fresh source byte hash differs from registered evidence: '+aid)
        observed[aid]=dict(filename=asset['filename'],bytes_read=size,sha256=actual)
    return observed


def _table_fact(report,doc,*,pointer,value,ids,input_refs):
    """Exact ledger/page/target reconciliation; a metadata dictionary is not proof."""
    ledger=doc.source_data or {}
    stored={f['id']:f for f in ledger.get('facts',[])}
    stored_pages={(p['asset_id'],p['page']):p for p in ledger.get('pages',[])}
    pages={(p['asset_id'],p['page']):p for p in report.get('pages',[])}
    for f in report.get('facts',[]):
        original=stored.get(f.get('id'))
        if not original or any(f.get(k)!=v for k,v in original.items()):continue
        supplied=f.get('value')
        if not _numeric_table(supplied,ids):continue
        if not (f.get('property')==TABLE_PROPERTY and f.get('unit')=='m2' and
                f.get('scope')=='elements' and len(f.get('element_ids',[]))==len(ids) and
                sorted(f.get('element_ids',[]))==ids and
                f.get('value')==value and f.get('targets')==[pointer] and
                f.get('status')=='documented' and f.get('disposition')=='use' and
                f.get('transfer_status') in ('documented_registered','documented_used')):continue
        targets=f.get('actual_targets',[])
        if not (len(targets)==1 and targets[0].get('path')==pointer and
                _numeric_table(targets[0].get('current_value'),ids) and
                _numeric_table(targets[0].get('effective_value'),ids) and
                targets[0].get('matches') is True and targets[0].get('current_value')==value and
                targets[0].get('effective_value')==value):continue
        refs=f.get('source_refs',[])
        if not refs or {(r['asset_id'],r['page']) for r in refs}!=input_refs or set(
                f.get('source_hashes',{}))!={r['asset_id'] for r in refs}:continue
        checked=[]
        for ref in refs:
            page=pages.get((ref['asset_id'],ref['page']));review=(page or {}).get('review') or {}
            if not (page and not page.get('read_error') and page.get('status')=='extracted' and
                    review.get('status')=='extracted' and f['id'] in review.get('fact_ids',[]) and
                    review.get('sha256')==page.get('sha256')==f['source_hashes'][ref['asset_id']] and
                    review==stored_pages.get((ref['asset_id'],ref['page'])) and
                    (not page.get('visual_required') or ref.get('method')==review.get('method')=='visual')):break
            checked.append(dict(asset_id=ref['asset_id'],page=ref['page'],locator=ref['locator'],
                method=ref['method'],sha256=page['sha256']))
        else:return dict(fact_id=f['id'],property=TABLE_PROPERTY,pointer=pointer,value_m2=deepcopy(value),
            source_refs=checked,original_transfer_status=f['transfer_status'],
            compiler_consumed_by_model=True,consumed_operand='configuration.document_data.zone_reference_areas_m2')
    return None


def observe(source_document,compiled,configuration):
    """Fresh file-backed observation, including zoning and useful-area sources."""
    from .epb_building import Building
    from .penb_assessment_models import Assessment
    from .penb import Input,binding as input_binding
    from . import source_data,penb_zone_delineation,penb_useful_area_binding
    from . import penb_reference_area_binding as one
    doc=source_document if isinstance(source_document,Document) else None
    cfg=configuration if isinstance(configuration,Assessment) else None
    actual=compiled.get('actual');typed=isinstance(actual,Building) and cfg is not None
    reasons=[];binding=[];facts=[];zoning={};useful={};source=None;source_error=None;byte_reads={}
    ids=sorted(z.id for z in actual.zones) if isinstance(actual,Building) else []
    identity=document_identity(doc) if doc is not None else None
    bound=bool(identity and compiled.get('source_document_identity')==identity)
    areas=cfg.document_data.zone_reference_areas_m2 if cfg and cfg.document_data else None
    total=cfg.energy_reference_area_m2 if cfg else None
    compiled_total=compiled.get('energy_reference_area_m2')
    if not typed or len(ids)<2 or len(ids)!=len(set(ids)):
        binding.append('typed_multiple_unique_actual_zones_and_configuration_required')
    if not bound:binding.append('compiler_source_document_identity_missing_or_mismatch')
    if typed:
        if compiled.get('configuration_sha256')!=digest(cfg.model_dump(mode='json')):
            binding.append('compiler_configuration_identity_mismatch')
        if (set(cfg.zones)!=set(ids) or actual.external_unconditioned or any(
                z.unconditioned or not(z.heating_capacity_w>0 or z.cooling_capacity_w>0) or
                z.id not in cfg.zones or not(cfg.zones[z.id].heating_enabled or cfg.zones[z.id].cooling_enabled)
                for z in actual.zones)):
            binding.append('exact_all_conditioned_zone_inventory_required')
    geometry=compiled.get('geometry_audit') or {};xml=compiled.get('geometry_xml')
    quantities=compiled.get('quantities',[]);gquantities=geometry.get('zone_quantities',[])
    if not (geometry.get('schema_valid') is True and (geometry.get('enclosure') or {}).get('closed') is True and
            set(geometry.get('space_map',{}))==set(ids) and isinstance(xml,str) and
            geometry.get('xml_sha256')==hashlib.sha256(xml.encode()).hexdigest() and
            len(quantities)==len(gquantities)==len(ids) and
            {q.get('zone_id') for q in quantities}=={q.get('zone_id') for q in gquantities}==set(ids)):
        binding.append('valid_closed_unique_compiler_geometry_required')
    elif typed:
        q={r['zone_id']:r for r in quantities};g={r['zone_id']:r for r in gquantities}
        if any(not _positive(z.floor_area_m2) or q[z.id].get('area_m2')!=z.floor_area_m2 or
                g[z.id].get('internal_floor_area_m2')!=z.floor_area_m2 for z in actual.zones):
            binding.append('current_zone_useful_area_geometry_mismatch')
    if not (_positive(total) and compiled_total==total and _numeric_table(areas,ids)):
        binding.append('explicit_positive_total_and_exact_zone_external_area_table_required')
    elif abs(math.fsum(areas.values())-total)>SUM_ABSOLUTE_TOLERANCE_M2:
        binding.append('zone_external_area_sum_differs_from_whole_EVP')
    records=(doc.penb or {}).get('inputs',[]) if doc else []
    selected={key:[(i,r) for i,r in enumerate(records) if isinstance(r,dict) and r.get('key')==key]
        for key in ['reference_area','identity']}
    total_pointer=table_pointer=None;total_input=table_input=None
    try:
        if any(len(v)!=1 for v in selected.values()):raise ValueError('unique reference_area and identity inputs required')
        i,raw=selected['reference_area'][0];total_input=Input.model_validate(raw)
        total_pointer=f'/penb/inputs/{i}/value/value_m2'
        j,raw_identity=selected['identity'][0];table_input=Input.model_validate(raw_identity)
        table_pointer=f'/penb/inputs/{j}/value/calculation/document_data/zone_reference_areas_m2'
        for key,raw,current in [('reference_area',raw,total_input),('identity',raw_identity,table_input)]:
            if current.status not in ('documented','normative') or not current.source_refs or not isinstance(current.value,dict):
                raise ValueError('documented source metadata and references required: '+key)
            if (doc.penb or {}).get('input_bindings',{}).get(key)!=input_binding(doc,raw):
                raise ValueError('current public metadata binding required: '+key)
        meta=total_input.value
        if meta.get('value_m2')!=total or not isinstance(meta.get('method'),str) or not meta['method'].strip():
            raise ValueError('whole external area metadata differs or lacks dimensional convention')
        if 'calculation' in meta and (not isinstance(meta['calculation'],dict) or
                meta['calculation'].get('energy_reference_area_m2',total)!=total):
            raise ValueError('whole metadata calculation area conflict')
        if 'zone_external_areas_m2' in meta and (not _numeric_table(meta['zone_external_areas_m2'],ids) or
                meta['zone_external_areas_m2']!=areas):
            raise ValueError('source external-zone table conflicts with current document table')
        raw_table=table_input.value.get('calculation',{}).get('document_data',{}).get('zone_reference_areas_m2')
        if not _numeric_table(raw_table,ids) or raw_table!=areas:
            raise ValueError('source document table differs from typed current table')
    except (ValueError,KeyError,TypeError,AttributeError) as error:
        reasons.append('explicit_current_external_area_source_metadata_required:'+str(error))
    if doc is None:reasons.append('source_document_not_supplied')
    else:
        try:
            byte_reads=_read_relevant_source_bytes(doc)
            source=source_data.assess(doc,include_inventory=True)
            if any(r.get('code')=='source_model_context_stale' for r in source.get('issues',[])):
                reasons.append('source_model_context_stale')
            zoning=penb_zone_delineation.evaluate(cfg,compiled,source_document=doc)
            useful=penb_useful_area_binding.compiler_observation(doc,compiled)
            if not(zoning.get('data_binding_verified') and zoning.get('selected_zoning_criteria_verified')):
                binding.append('current_source_bound_zone_delineation_required')
            if not(useful.get('model_compiler_binding_verified') and useful.get('useful_internal_area_source_verified')):
                binding.append('current_source_bound_useful_geometry_required')
            if total_input is not None and table_input is not None and not reasons:
                whole=one._source_fact(source,total_pointer,total,
                    {(r.asset_id,r.page) for r in total_input.source_refs},doc.source_data or {})
                table=_table_fact(source,doc,pointer=table_pointer,value=areas,ids=ids,
                    input_refs={(r.asset_id,r.page) for r in table_input.source_refs})
                if whole is None:reasons.append('current_documented_whole_external_EVP_fact_required')
                else:facts.append(whole)
                if table is None:reasons.append('current_documented_exact_zone_external_area_table_fact_required')
                else:facts.append(table)
        except (ValueError,TypeError,KeyError,OSError,RuntimeError) as error:
            source_error=type(error).__name__+': '+str(error);reasons.append('current_source_inventory_unavailable')
    verified=bool(typed and not reasons and not binding and len(facts)==2)
    result=dict(method=VERSION,scope=SCOPE,status='verified_component_for_declared_scope' if verified else 'input_context_missing',
        energy_reference_area_verified=verified,energy_reference_area_source_verified=verified,
        model_compiler_binding_verified=bool(typed and not binding),compiler_source_document_identity_verified=bound,
        source_document_identity=identity,configuration_sha256=digest(cfg.model_dump(mode='json')) if cfg else None,
        actual_physical_input_sha256=digest(actual.model_dump(mode='json')) if isinstance(actual,Building) else None,
        zone_ids=ids,zone_id=None,useful_internal_area_m2=math.fsum(z.floor_area_m2 for z in actual.zones) if typed else None,
        energy_reference_area_m2=compiled_total,configured_energy_reference_area_m2=total,
        zone_external_reference_areas_m2=deepcopy(areas),zone_area_sum_absolute_tolerance_m2=SUM_ABSOLUTE_TOLERANCE_M2,
        geometry_xml_sha256=geometry.get('xml_sha256'),source_facts=facts,
        zone_delineation_review=zoning,useful_internal_area_review=useful,
        binding_reasons=binding,reasons=reasons,source_inventory_observed=source is not None,source_inventory_error=source_error,
        source_bytes_reauthenticated=byte_reads,source_files_rehashed_from_bytes=bool(byte_reads),
        source_witness=deepcopy(source),all_zones_conditioned_required=True,
        EVP_may_differ_from_Ause=True,reference_area_never_inferred_from_useful_area=True,
        zone_areas_never_proportionally_allocated_from_net_area=True,
        semantic_extraction_certified=False,global_input_completeness_accepted=False,
        full_czech_penb_validated=False,can_issue=False)
    result['observation_sha256']=digest(result)
    return result


def reproduce_recorded(recorded,source_document,compiled,configuration):
    """New multi-zone scope reauthenticates restored source bytes explicitly.

Unlike the legacy one-zone historical method, the source zoning validator
currently has no file-free reproduction API.  Do not substitute saved PASS
flags; require the actual source bytes and state that they were read again.
"""
    if not isinstance(recorded,dict) or recorded.get('method')!=VERSION:
        raise ValueError('Recorded multi-zone external-area witness required.')
    if recorded.get('energy_reference_area_source_verified') is not True:
        raise ValueError('Only a source-verified multi-zone external-area witness can be reproduced as authenticated.')
    expected=dict(recorded)
    if expected.pop('observation_sha256',None)!=digest(expected):
        raise ValueError('Recorded multi-zone area observation digest differs.')
    if recorded.get('source_document_identity')!=document_identity(source_document):
        raise ValueError('Recorded multi-zone area source document differs.')
    fresh=observe(source_document,compiled,configuration)
    if fresh!=recorded or not fresh.get('source_bytes_reauthenticated'):
        raise ValueError('Recorded multi-zone source/area table cannot be reproduced from current bytes.')
    return dict(status='source_reauthenticated_multizone_external_reference_area_witness_reproduced',
        observation_sha256=recorded['observation_sha256'],source_files_reread=True,
        no_new_source_authentication=False,external_certification=False)
