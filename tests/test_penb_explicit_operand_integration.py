"""Prepared typed data -> compiler/references -> real matrix, no annual run.

These packages are synthetic integration fixtures using the existing declared
component allocation; they are not an independent ground spatial benchmark.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import epb_building, penb_project_adapter as adapter
from backend import penb_reference_calculation as references, penb_assessment_calc as calc
from backend import penb_ground_basement as basement, penb_ground_property_package as package
from backend import penb_assessment, penb_workflow
from backend import store,penb
from backend.app import app
from backend.models import Document,demo_document
from backend.penb_assessment_models import Assessment, PreviewRequest


ROOT=Path(__file__).resolve().parents[1]
BASIS=dict(title='Synthetic explicit operand integration source',edition='2026-10-29',
    locator='Author component allocation is an integration fixture, not independent physics or mandatory national choice',sha256='d'*64)


def refs(cfg,compiled):
    plan=calc.reference_plan(compiled,cfg)
    return references.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)


@pytest.fixture(scope='module')
def base():
    p=ROOT/'artifacts/penb-ground-final-2026-10-26/fixture001'
    doc=Document.model_validate_json((p/'document.json').read_text())
    cfg=Assessment.model_validate_json((p/'configuration.json').read_text())
    cfg.ground_hourly_interfaces={}
    compiled=adapter.compile_project(doc,cfg)
    return doc,cfg,compiled,refs(cfg,compiled)


def source_packages(zone,role):
    result=[];g=zone.ground
    for face in zone.surfaces:
        if face.boundary!='ground': continue
        component=basement.element(g,face.ground_role)
        u=component['u_ground_w_m2k'];rg=.5/g.ground_conductivity_w_mk
        static=basement.interior_resistance(g,face.ground_role)
        fraction=face.area_m2/component['area_m2']
        monthly=[]
        for i,row in enumerate(component['monthly']):
            ti=basement.calculate(g)['monthly'][i]['internal_temperature_c']
            monthly.append(dict(month=row['month'],internal_temperature_c=ti,
                whole_scope_ground_heat_flow_w=row['heat_flow_w']*fraction,
                separately_removed_edge_heat_flow_w=0.,virtual_temperature_c=row['virtual_temperature_c']))
        result.append(dict(id='pkg-'+face.id,calculation_role=role,
            source_model_sha256=package.context_digest(calculation_role=role,current_zone=zone),
            source_basis=BASIS,scope='heated_basement_component',ground_role=face.ground_role,
            member_face_ids=[face.id],allocation_description='Synthetic source-declared component allocation; no normative allocation acceptance',allocation_basis=BASIS,
            area_m2=face.area_m2,u_ground_w_m2k=u,static_interior_resistance_m2k_w=static,
            physical_construction_resistance_m2k_w=face.resistance_m2k_w,effective_resistance_m2k_w=1/u-static,
            half_metre_ground_resistance_m2k_w=rg,half_metre_ground_capacity_j_m2k=.5*g.ground_volumetric_capacity_j_m3k,
            virtual_layer_resistance_m2k_w=1/u-static-face.resistance_m2k_w-rg,
            virtual_layer_capacity_j_m2k=0.,construction_capacity_j_m2k=face.capacity_j_m2k,mass_class=face.mass_class,monthly=monthly))
    return result


def configured(base):
    doc,cfg,compiled,r=base;raw=cfg.model_dump(mode='json')
    cases=dict(actual=compiled['actual'],**{role:item['case'] for role,item in r.items() if item})
    raw['ground_property_packages_by_role']={role:{z.id:source_packages(z,role) for z in case.zones}
        for role,case in cases.items()}
    cfg=Assessment.model_validate(raw);compiled=adapter.compile_project(doc,cfg)
    return doc,cfg,compiled,refs(cfg,compiled)


def test_legacy_configuration_and_all_three_inputs_remain_byte_identical():
    p=ROOT/'artifacts/penb-ground-final-2026-10-26/fixture001'
    doc=Document.model_validate_json((p/'document.json').read_text());cfg=Assessment.model_validate_json((p/'configuration.json').read_text())
    compiled=adapter.compile_project(doc,cfg);r=refs(cfg,compiled)
    rows=dict(configuration=cfg.model_dump(mode='json'),actual=compiled['actual'].model_dump(mode='json'),
        **{key:item['case'].model_dump(mode='json') if item else None for key,item in r.items()})
    before=(ROOT/'artifacts/penb-reference-inputs-2026-10-29/closure001/legacy-input-before.json').read_bytes()
    current=json.dumps(rows,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    assert current==before
    assert hashlib.sha256(current).hexdigest()=='a48c51e1d1c00a43e825e32474717756f4cdb3ba2586c59a0ebc87ae082bffbe'


def test_ground_package_is_consumed_by_real_typed_compiler_and_own_two_references(base):
    _,cfg,compiled,r=configured(base)
    assert compiled['source_ground_property_package_audit']['actual']['Z1']['source_owned_property_equations_and_inventory_verified']
    actual=compiled['actual'].zones[0]
    for role,item in r.items():
        zone=item['case'].zones[0]
        assert all(p.calculation_role==role for p in zone.ground_source_packages)
        assert zone.ground_source_packages[0].source_model_sha256!=actual.ground_source_packages[0].source_model_sha256
        assert not item['audit']['source_ground_property_package']['Z1']['whole_PENB_acceptance']
    assert cfg.model_dump(mode='json')['ground_property_packages_by_role']


@pytest.mark.parametrize('damage',['missing_reference','copied_actual','calendar_changed','physical_R_changed'])
def test_reference_or_calendar_or_physical_input_mutations_cannot_reuse_old_package(base,damage):
    doc,cfg,compiled,r=configured(base);raw=cfg.model_dump(mode='json')
    if damage=='missing_reference': raw['ground_property_packages_by_role'].pop('classification')
    elif damage=='copied_actual': raw['ground_property_packages_by_role']['classification']=deepcopy(raw['ground_property_packages_by_role']['actual'])
    elif damage=='calendar_changed': raw['zones']['Z1']['infiltration_air_changes']+=.01
    elif damage=='physical_R_changed': raw['constructions']['wall']['capacity_j_m2k']+=1.
    with pytest.raises(ValueError):
        cfg=Assessment.model_validate(raw);c=adapter.compile_project(doc,cfg);refs(cfg,c)


def test_source_package_matrix_first_assembly_matches_independent_Eq48_without_running_year(base,monkeypatch):
    _,_,compiled,_=configured(base);case=compiled['actual'];zone=case.zones[0]
    class StopBeforeFactorization(Exception): pass
    matrices=[]
    def capture(matrix):
        matrices.append(matrix.toarray());raise StopBeforeFactorization()
    monkeypatch.setattr(epb_building,'splu',capture)
    with pytest.raises(StopBeforeFactorization): epb_building.calculate(case)
    M=matrices[0];start=1
    packages={p.member_face_ids[0]:p for p in zone.ground_source_packages}
    for face in zone.surfaces:
        if face.boundary=='ground':
            p=packages[face.id];r=1/p.u_ground_w_m2k-p.static_interior_resistance_m2k_w;rg=.5/zone.ground.ground_conductivity_w_mk
            expected=face.area_m2*np.array([2/rg,1/(r/4+rg/2),2/r,4/r])
            for index,value in enumerate(expected): assert -M[start+index,start+index+1]==pytest.approx(value,abs=1e-9)
            # The virtual layer is massless and only has its outside/link diagonal.
            assert M[start,start]==pytest.approx(expected[0]+face.area_m2/p.virtual_layer_resistance_m2k_w,abs=1e-9)
        start+=2 if face.kind=='window' else 5


def test_nonzero_room_recovery_is_explicitly_unsupported_and_zero_does_not_rebind_source(base):
    _,cfg,compiled,_=configured(base);case=compiled['actual'];z=case.zones[0]
    assert calc.recoverable_case(case,{z.id:[0.]*8760},cfg) is case
    values=[0.]*8760;values[0]=1e-30
    with pytest.raises(ValueError,match='nonzero system-to-room'): calc.recoverable_case(case,{z.id:values},cfg)


def test_explicit_mass_inventory_is_transferred_actual_and_reference_without_boundary_changes(base):
    doc,original,compiled,r=base;raw=original.model_dump(mode='json')
    roles=dict(actual=compiled['actual'],**{key:item['case'] for key,item in r.items() if item})
    inventories={}
    for role,case in roles.items():
        z=case.zones[0];areal=15000. if role=='actual' else 165000.
        inventories[role]={z.id:dict(zone_id=z.id,useful_area_m2=z.floor_area_m2,useful_area_basis=BASIS,
            air_furniture_capacity_j_m2k=10000.,air_furniture_basis=BASIS,
            parts=[dict(id=role+'-accessible',zone_id=z.id,scope='intrazonal',capacity_j_k=(areal-10000.)*z.floor_area_m2,
                access_resistance_m2k_w=0.,storage_owner='environment_aggregate',source_basis=BASIS)],
            **(dict(selected_reference_budget_kj_m2k=165.,selected_reference_budget_basis=BASIS,
                selected_reference_representation='lumped_accessible_internal') if role!='actual' else {}))}
    raw['internal_mass_inventories_by_role']=inventories
    raw['zones']['Z1']['internal_capacity']=None
    cfg=Assessment.model_validate(raw);c=adapter.compile_project(doc,cfg);rr=refs(cfg,c)
    assert c['actual'].zones[0].air_furniture_capacity_j_m2k==15000.
    assert c['actual'].zones[0].surfaces==compiled['actual'].zones[0].surfaces
    assert all(item['case'].zones[0].air_furniture_capacity_j_m2k==165000. for item in rr.values())
    assert not c['explicit_internal_mass_inventory_audit']['actual']['Z1']['mandatory_Czech_CR165_embedding_proven']


def test_preparation_flag_public_preview_has_no_guessed_package_values_and_own_signature(base):
    doc,cfg,_,_=base
    plain=penb_assessment.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))
    extra=penb_assessment.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg,include_explicit_operand_contexts=True))
    assert 'explicit_operand_contexts' not in plain
    assert plain['preview_sha256']!=extra['preview_sha256']
    payload=extra['explicit_operand_contexts'];assert not payload['source_basis_or_missing_physical_values_invented']
    for role,zones in payload['ground']['contexts_by_role'].items():
        assert zones['Z1']['calculation_role']==role
        assert len(zones['Z1']['source_model_sha256'])==64
        assert 'monthly_virtual_temperatures' in zones['Z1']['missing_source_fields']
        assert 'monthly_virtual_temperatures' not in zones['Z1']
    assert penb_workflow.OWNERS['internal_mass_inventories_by_role']=='zones'
    assert penb_workflow.OWNERS['ground_property_packages_by_role']=='boundaries'


def test_http_preview_context_and_twenty_group_record_preserve_new_typed_data(base,tmp_path,monkeypatch):
    from test_penb import complete
    doc,cfg,_,_=base
    monkeypatch.setattr(store,'DATA',tmp_path/'runtime');store.init()
    doc=store.save(doc.model_copy(deep=True))
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    url=f'/api/projects/{doc.id}/penb'
    schema=client.get('/openapi.json')
    assert schema.status_code==200
    reference=schema.json()['paths']['/api/projects/{project_id}/penb/assessment/preview']['post']['requestBody']['content']['application/json']['schema']['$ref']
    assert 'include_explicit_operand_contexts' in schema.json()['components']['schemas'][reference.rsplit('/',1)[-1]]['properties']
    preview=client.post(url+'/assessment/preview',json=dict(revision=doc.revision,
        configuration=cfg.model_dump(mode='json'),include_explicit_operand_contexts=True))
    assert preview.status_code==200,preview.text
    preparation=preview.json()['explicit_operand_contexts']['ground']
    assert preparation['contexts_by_role']['actual']['Z1']['source_model_sha256']==package.context_digest(
        calculation_role='actual',current_zone=base[2]['actual'].zones[0])
    # Register all20 source groups through the real API. The source package
    # itself is not sent to a solver or declared normatively accepted here.
    documented=complete(demo_document('twenty-source-structure-template'))
    rows=list(penb.input_map(documented).values())
    assert len(rows)==20
    role_cases=dict(actual=base[2]['actual'],**{role:item['case'] for role,item in base[3].items() if item})
    packages={role:{z.id:source_packages(z,role) for z in case.zones} for role,case in role_cases.items()}
    mass=dict(actual={'Z1':dict(zone_id='Z1',useful_area_m2=base[2]['actual'].zones[0].floor_area_m2,
        useful_area_basis=BASIS,air_furniture_capacity_j_m2k=10000.,air_furniture_basis=BASIS,parts=[])})
    prepared_configuration=cfg.model_dump(mode='json')
    prepared_configuration.update(internal_mass_inventories_by_role=mass,ground_property_packages_by_role=packages)
    for row in rows:
        row['value']['calculation']={key:deepcopy(prepared_configuration[key]) for key in penb_workflow.GROUP_FIELDS[row['key']]
            if key in prepared_configuration}
        if row['key']=='zones':
            row['value']['assignments']=[dict(zone_id='Z1',profile_id=cfg.zones['Z1'].profile_id,
                residential=cfg.zones['Z1'].residential,conditioned=True)]
        elif row['key']=='openings': row.update(status='not_applicable',value=dict(reason='This synthetic closed ground control has no openings.'))
        elif row['key']=='opaque':
            for item in row['value']['constructions']:
                item.update(zone_ids=['Z1'],u_w_m2k=cfg.constructions[item['id']].u_w_m2k)
        elif row['key']=='profiles': row['value'].update(assignments=['Z1'],profile_ids=[cfg.zones['Z1'].profile_id])
        elif row['key']=='identity': row['value']['address']=cfg.address
        elif row['key']=='reference_area': row['value']['value_m2']=cfg.energy_reference_area_m2
        elif row['key']=='geometry': row['value']['north_deg']=doc.settings.north
    response=client.post(url+'/inputs',json=dict(revision=doc.revision,inputs=rows))
    assert response.status_code==200,response.text
    recorded=store.get(doc.id);values=penb.input_map(recorded)
    assert values['zones']['value']['calculation']['internal_mass_inventories_by_role']==mass
    assert values['boundaries']['value']['calculation']['ground_property_packages_by_role']==packages
    report=penb_workflow.report(recorded)
    assert report['calculation']['field_sources']['internal_mass_inventories_by_role']=='zones'
    assert report['calculation']['field_sources']['ground_property_packages_by_role']=='boundaries'
    # Recording advances document revision; the identical physical package
    # remains usable without changing its source hash or rebinding in a loop.
    cfg_after=Assessment.model_validate(prepared_configuration)
    current=adapter.compile_project(recorded,cfg_after)
    assert current['actual'].zones[0].ground_source_packages[0].source_model_sha256==packages['actual']['Z1'][0]['source_model_sha256']
    refs(cfg_after,current)
