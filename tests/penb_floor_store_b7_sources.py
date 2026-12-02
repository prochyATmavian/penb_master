"""Distinct source-authored B.7 case; never retags the research witness001."""
from copy import deepcopy
import hashlib
import json

from backend import penb,source_data,store,penb_workflow
from backend import penb_zone_delineation as zoning
from backend import penb_useful_area_binding as useful
from backend import penb_reference_area_binding as external
from backend.models import Document
from backend.penb_document import DocumentData
from test_penb_floor_store_pipeline import prepared_api_case as research_case,BASIS


def prepared_api_case(tmp_path,monkeypatch):
    """Real source ledger+bytes, explicitly hypothetical geometry/system facts."""
    client,doc,body=research_case(tmp_path,monkeypatch)
    cfg=penb_workflow.configuration(doc)
    records=deepcopy(list(penb.input_map(doc).values()));rows={r['key']:r for r in records}
    selected=dict(method='uncoupled_iso52016',
        source='ČSN EN ISO52016-1:2019+Opr1:2023 §6.4.7/B.7; Czech foreword p3 subject to national overrides',
        applicability='Authored separately controlled heated rooms, same typical residential profile and setpoint clock; selected uncoupled calculation neglects cross-zone transfer and retains each physical partition half at its adiabatic mid-plane. This is the explicitly selected normative calculation route, not vendor fitting or a predicted interzone exchange.',
        source_owned_building_facts=True,external_building_authentication=False)
    delineation=dict(version=1,rooms=[zoning.RoomAssignment(room_id=r.id,zone_id=r.id,
        profile_id=cfg.zones[r.id].profile_id,residential=cfg.zones[r.id].residential,
        conditioned=True,technical_solution_id='authored-wet-floor-master-room-gas-natural',
        services=zoning.service_snapshot(cfg.zones[r.id]),space_role='ordinary').model_dump(mode='json')
        for r in doc.rooms],stair_inventory=dict(presence='none',stair_part_ids=[]),stairs=[])
    rows['zones']['value']['delineation']=delineation
    rows['zones']['value']['method_selection']=selected
    rows['zones']['value']['calculation']['zone_coupling']='uncoupled_iso52016'
    # The hypothetical source explicitly supplies each exterior area; these
    #90/50 entries are NOT assigned by proportional division of128m² net.
    areas={'z':90.,'z2':50.}
    document=DocumentData(source_basis=BASIS,municipality='SYNTHETIC fictional municipality',
        municipality_part='',street='SYNTHETIC',house_number='TEST-B7',postal_code='00000',
        cadastral_territory='SYNTHETIC test territory',parcel_numbers=['SYNTHETIC-PLOT'],
        predominant_use='Hypothetical residential test',construction_period='Authored2026 scenario',
        building_heritage_protected=False,territory_heritage_protected=False,
        building_description='Authored two-zone ordinary building. Source-owned normative B7 selection; current floor/DHW/PV/water-store composition. No realbuilding certification.',
        external_conditioned_volume_m3=378.,zone_reference_areas_m2=areas,
        part_of_project_documentation=False)
    rows['identity']['value']['calculation']['document_data']=document.model_dump(mode='json')
    rows['reference_area']['value']['zone_external_areas_m2']=areas
    source=dict(hypothetical=True,case='B7-source-case002',selection=selected,
        rooms=[r.model_dump(mode='json') for r in doc.rooms],delineation=delineation,
        external_reference_area_m2=140.,zone_external_reference_areas_m2=areas,
        external_conditioned_volume_m3=378.)
    raw=('AUTHORED HYPOTHETICAL PREPARED BUILDING SOURCE; no realbuilding authentication.\n'+
        json.dumps(source,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
    asset='B7-explicit-building-source'
    path=store.DATA/'evidence'/doc.id/asset/'source.txt';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
    doc.evidence.append(dict(id=asset,filename='source.txt',kind='document',pages=1,
        sha256=hashlib.sha256(raw).hexdigest()))
    # Record every metadata row at the actual current evidence signature;
    # adding the source file does not silently refresh earlier declarations.
    for row in records:
        if row['key'] in ['zones','reference_area','identity']:
            row.update(source_refs=[dict(asset_id=asset,page=1)],basis='document',status='documented',
                source_note='Authored hypothetical B7 building source; exact facts recorded before any calculation.')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=records))
    positions={r['key']:i for i,r in enumerate(doc.penb['inputs'])}
    facts=[]
    def fact(ident,property_,value,unit,target,ids=(),scope='elements'):
        facts.append(dict(id=ident,subject='Authored hypothetical building B7 source',property=property_,
            status='documented',value=value,unit=unit,scope=scope,element_ids=list(ids),
            targets=[target],disposition='use',source_refs=[dict(asset_id=asset,page=1,method='text',
                locator='Explicit source record '+ident)],note='Source-authored test data, no semantic or realbuilding authentication.'))
    for i,room in enumerate(doc.rooms):
        for field,property_ in [('polygon',useful.POLYGON_PROPERTY),('holes',useful.HOLES_PROPERTY)]:
            fact(room.id+'-'+field,property_,room.model_dump(mode='json')[field],'m',f'/rooms/{i}/{field}',[room.id])
        fact(room.id+'-zone-delineation',zoning.PROPERTY,delineation['rooms'][i],zoning.UNIT,
            f'/penb/inputs/{positions["zones"]}/value/delineation/rooms/{i}',[room.id])
    fact('no-stair-inventory',zoning.PROPERTY,delineation['stair_inventory'],zoning.UNIT,
        f'/penb/inputs/{positions["zones"]}/value/delineation/stair_inventory',scope='whole_building')
    fact('selected-B7-operator','penb.multizone_method_selection',selected,'enum',
        f'/penb/inputs/{positions["zones"]}/value/method_selection',scope='whole_building')
    fact('external-reference-area',external.PROPERTY,140.,'m2',
        f'/penb/inputs/{positions["reference_area"]}/value/value_m2',scope='whole_building')
    fact('zone-external-reference-area-table','external_zone_energy_reference_areas_m2',areas,'m2',
        f'/penb/inputs/{positions["identity"]}/value/calculation/document_data/zone_reference_areas_m2',
        ids=['z','z2'])
    doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,pages=[dict(
        asset_id=asset,page=1,status='extracted',method='text',fact_ids=[f['id'] for f in facts],
        note='Every authored source room, useful area, technical use and absent staircase reviewed; B7 method selection distinguished from test001 research route.')]))
    doc=store.save(doc,expected=doc.revision)
    return client,doc,{**body,'revision':doc.revision}


def prepared_completed_BC_case(tmp_path,monkeypatch):
    """New authored source version: 2025 U selection and explicit solar facts.

The actual optical input .5 is disaggregated into glass .625×frame .8×Fw1.
Actual absorptances and climate/time inputs stay unchanged.  Correct source
selection does not accept the currently single-zone solar proof for B7.
"""
    from backend import penb_project_adapter
    from backend.penb_assessment_models import GlazingOptics,ReferenceGlazingOptics
    from backend.penb_solar_acceptance import SolarEvidence
    from backend.penb_envelope import DesignConditions
    client,doc,body=prepared_api_case(tmp_path,monkeypatch)
    before=penb_workflow.configuration(doc)
    before_compiled=penb_project_adapter.compile_project(doc,before)
    records=deepcopy(list(penb.input_map(doc).values()));rows={r['key']:r for r in records}
    basis={**BASIS,'title':'Authored B7 exterior construction/optics source, versionBC',
        'locator':'Explicit unchanged actual effectiveg=.5=.625glass*.8glazingfraction*1incidence; unchanged opaquealpha=.6, opaque door0 nativeabsorptance; independent referencegR.5,Fw.9. Current2025U rows selected from actual construction boundaries/designT20/20,-12outside; not a vendor-output fit.'}
    source=dict(authored_hypothetical=True,case='B7-source-case-BC-complete',
        reference_U=dict(standard='ČSN73 0540-2:2025',catalogue=520674,policy='source_checked_geometry',
            design_temperatures_c={'z':20.,'z2':20.},outdoor_temperature_c=-12.),
        actual_window=dict(glass_g_normal=.625,glazing_fraction=.8,incidence_correction=1.,effective_g=.5),
        reference_window=dict(glass_g_normal=.5,incidence_correction=.9,frame_fraction_from_same_source_geometry=.8),
        shading=dict(method='cz264_annex5_c5_simplified',fixed_total_factor=.75,
            source='264/2020 amended222/2024 Annex5 C5(a) aggregate option'),
        opaque_absorptances={k:(0. if k=='door' else v.absorptance) for k,v in before.constructions.items() if k!='window'})
    optics=GlazingOptics(source_basis=basis,glass_solar_transmittance=.625,glazing_fraction=.8,
        glass_g_basis='normal_incidence',incidence_correction_factor=1.,incidence_correction_basis=basis)
    reference=ReferenceGlazingOptics(source_basis=basis,solar_factor_basis='normal_incidence',incidence_correction_factor=.9)
    solar=SolarEvidence(method='cz264_annex5_c5_simplified',fixed_shading_factor=dict(value=.75,source_basis=basis),
        opaque_absorptance_by_construction={k:dict(value=v,source_basis=basis) for k,v in source['opaque_absorptances'].items()})
    opaque=rows['opaque']['value']['calculation']
    opaque['reference_selection_policy']='source_checked_geometry'
    opaque['reference_values_basis']='ČSN73 0540-2:2025 Tables1a/1b, catalogue520674; actual source categories, exact tilts and explicit design temperatures, no legacy U assignment.'
    window=rows['openings']['value']['calculation']['constructions']['window']
    window.update(glazing_optics=optics.model_dump(mode='json'),effective_solar_transmittance=.5)
    rows['openings']['value']['calculation']['constructions']['door']['absorptance']=0.
    for typ in rows['openings']['value']['types']:
        if typ['id']=='window':typ.update(g_value=.625,method='Authored normal-incidenceglassg.625; effectivewholewindow.5 after .8frame, not another g correction.')
    rows['openings']['value']['calculation']['reference_glazing_optics']=reference.model_dump(mode='json')
    rows['shading']['value']['calculation']['solar_evidence']=solar.model_dump(mode='json')
    rows['boundaries']['value']['calculation']['envelope_design']=DesignConditions(
        source_basis=basis,outdoor_temperature_c=-12.,zone_temperatures_c={'z':20.,'z2':20.}).model_dump(mode='json')
    # Make the already supplied source solar record name the CURRENT planes;
    #the compiler otherwise ignores contradictory source plane metadata.
    rows['climate']['value']['calculation']['solar_perez']['planes']=deepcopy(before_compiled['plane_definitions'])
    source['current_plane_definitions']=deepcopy(before_compiled['plane_definitions'])
    raw=('AUTHORED HYPOTHETICAL B7 reference/optics source BC; not a realproduct or vendor output.\n'+
        json.dumps(source,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
    asset='B7-2025U-and-optics-source';path=store.DATA/'evidence'/doc.id/asset/'source.txt'
    path.parent.mkdir(parents=True);path.write_bytes(raw)
    doc.evidence.append(dict(id=asset,filename='source.txt',kind='document',pages=1,sha256=hashlib.sha256(raw).hexdigest()))
    for key in ['opaque','openings','shading','boundaries','climate']:
        row=rows[key]
        oldrefs=row.get('source_refs',[])
        row.update(status='documented' if key not in ['climate'] else 'normative',
            basis='document' if key not in ['climate'] else 'norm',
            source_refs=[*oldrefs,dict(asset_id=asset,page=1)],
            source_note='Authored current B7 source BC with explicit reference U category/design conditions and unchanged actual solar operands.')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=records))
    positions={r['key']:i for i,r in enumerate(doc.penb['inputs'])}
    claims=[('reference-policy','reference_U_selection_policy','enum','opaque','reference_selection_policy'),
        ('design-temperatures','envelope_design_conditions','record','boundaries','envelope_design'),
        ('actual-optics','window_glazing_optics','record','openings','constructions/window/glazing_optics'),
        ('reference-optics','reference_glazing_optics','record','openings','reference_glazing_optics'),
        ('solar-route','solar_evidence','record','shading','solar_evidence'),
        ('solar-planes','solar_plane_definitions','record','climate','solar_perez/planes')]
    facts=[]
    for ident,property_,unit,group,key in claims:
        value=rows[group]['value']['calculation']
        for piece in key.split('/'):value=value[piece]
        facts.append(dict(id=ident,subject='Authored B7 reference/optical source BC',property=property_,status='documented',
            value=value,unit=unit,scope='whole_building',element_ids=[],targets=[
                f'/penb/inputs/{positions[group]}/value/calculation/'+key],disposition='use',
            source_refs=[dict(asset_id=asset,page=1,method='text',locator='Explicit source BC '+ident)],
            note='Prepared source facts only; no multizone solar method acceptance or product authentication claimed.'))
    doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,pages=[dict(
        asset_id=asset,page=1,status='extracted',method='text',fact_ids=[f['id'] for f in facts],
        note='Declared source BC optics,2025referencecategories, design temperatures and current plane identities reviewed before any annual calculation.')]))
    doc=store.save(doc,expected=doc.revision)
    after=penb_workflow.configuration(doc);after_compiled=penb_project_adapter.compile_project(doc,after)
    def physical_operands(case):
        value=case.model_dump(mode='json')
        def clean(v):
            if isinstance(v,dict):return {k:clean(x) for k,x in v.items() if k!='source_basis'}
            if isinstance(v,list):return [clean(x) for x in v]
            return v
        return clean(value)
    if physical_operands(before_compiled['actual'])!=physical_operands(after_compiled['actual']):
        raise AssertionError('Source BC completion changed actual physical operands; no annual may start.')
    return client,doc,{**body,'revision':doc.revision},dict(actual_physical_operands_exactly_preserved=True,
        actual_before_sha256=hashlib.sha256(before_compiled['actual'].model_dump_json().encode()).hexdigest(),
        actual_after_sha256=hashlib.sha256(after_compiled['actual'].model_dump_json().encode()).hexdigest(),
        reference_policy_changed_from_explicitly_unverified_legacy_to_source_checked_2025=True,
        reference_optics_replaced_by_independent_source_gR_point5_Fw_point9=True,
        actual_useful_need_not_computed_or_fitted=True,source_case_research001_not_modified=True)
