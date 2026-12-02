"""Project preparation binds source results to the current calculation geometry."""
from copy import deepcopy
import hashlib
import math
import os
from pathlib import Path
import shutil

import pytest
from fastapi.testclient import TestClient

from backend import penb_bridge_coupling_project as project, source_data, store
from backend.app import app
from backend.models import Document, Opening, Room
from backend.penb_exchange import geometry_exchange
from penb_examples import candidate
from test_penb_bridge_coupling import request as numerical_request
from test_penb_construction_boundaries import BASIS
from test_penb_declared_profiles import profile
from test_penb_thermal_bridge_inventory import inventory


@pytest.fixture
def detail(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(source_data, 'inventory', lambda _: [])
    doc = Document(id='synthetic-junction', name='Adjacent rooms with a façade junction', rooms=[
        Room(id='a', name='A', polygon=[(0,0),(5,0),(5,5),(0,5)], height=3.),
        Room(id='b', name='B', polygon=[(5,0),(10,0),(10,5),(5,5)], height=3.)])
    payload = b'Synthetic report for the heat flow fixture with one checked numerical state.'
    asset = tmp_path/'evidence'/doc.id/'original'/'detail.txt'
    asset.parent.mkdir(parents=True)
    asset.write_bytes(payload)
    basis = dict(BASIS, sha256=hashlib.sha256(payload).hexdigest())
    doc.evidence = [dict(id='original',filename=asset.name,kind='document',pages=1,sha256=basis['sha256'])]
    faces = geometry_exchange(doc)['audit']['surfaces']
    exterior = {zone:next(face['source_surface'] for face in faces
        if face['space_ids']==[zone] and face['boundary']=='Outdoors' and face['construction']=='wall')
        for zone in ('a','b')}
    partition = next(face['source_surface'] for face in faces if set(face['space_ids'])=={'a','b'})
    cfg = candidate(doc)
    raw = dict(revision=doc.revision, configuration=cfg.model_dump(mode='json'), dimension_system='external',
        exterior_boundary='out', zone_by_boundary={'a':'a','b':'b'}, area_paths=[
            dict(id='first-wall',source_surface_id=exterior['a'],area_m2=2.),
            dict(id='second-wall',source_surface_id=exterior['b'],area_m2=3.),
            dict(id='partition',source_surface_id=partition,area_m2=1.5)])
    return doc, raw, basis, asset


def _source_result(preview, basis):
    numerical = numerical_request()
    for key in ('source_basis','numerical_model_validation_basis','geometry_and_boundary_basis',
            'tolerance_source_basis','accounted_paths_basis'):
        numerical[key] = basis
    for run in numerical['runs'] + numerical['check_runs']:
        run['source_basis'] = basis
    numerical['accounted_paths'] = [dict(id=key, boundaries=row['boundaries'],
        conductance_w_k=row['conductance_w_k'], source_basis=basis)
        for key, row in preview['context']['area_paths'].items()]
    return numerical


def test_api_binds_area_products_and_verifies_original_bytes(detail):
    doc, raw, basis, asset = detail
    store.init()
    store.save(doc)
    raw['revision'] = doc.revision
    api = f'/api/projects/{doc.id}/penb/bridge-coupling'
    with TestClient(app, base_url='http://127.0.0.1') as client:
        schema = client.get('/api/penb/bridge-coupling/schema')
        assert schema.status_code == 200
        response = client.post(api+'/context', json=raw)
        assert response.status_code == 200,response.text
        preview = response.json()
        paths = preview['context']['area_paths']
        assert {k:v['conductance_w_k'] for k,v in paths.items()} == pytest.approx(
            {'first-wall':1.6,'second-wall':2.4,'partition':3.})
        assert paths['partition']['boundaries'] == ['a','b']
        numerical = _source_result(preview, basis)
        body = dict(raw, context_sha256=preview['context_sha256'], numerical=numerical)
        response = client.post(api+'/prepare',json=body)
        assert response.status_code == 200,response.text
        result = response.json()
        assert result['geometric_paths_bound'] and result['existing_area_paths_verified']
        assert result['original_assets_by_sha256'][basis['sha256']][0]['asset_id'] == 'original'
        assert not result['base_accounting_unambiguous'] and not result['main_assessment_integrated']
        assert result['context']['accounting_blockers'][0]['code'] == 'unallocated_area_surcharge'
        refused = client.post(api+'/simulate',json=body)
        assert refused.status_code == 422 and 'unallocated_area_surcharge' in refused.json()['detail']
        values = {tuple(row['boundaries']):row['incremental_conductance_w_k']
            for row in result['numerical_result']['pair_conductances']}
        assert values == pytest.approx({('a','b'):1.,('a','out'):4.4,('b','out'):9.6})
        asset.write_bytes(b'Altered source')
        response = client.post(api+'/prepare',json=body)
        assert response.status_code == 422 and 'differ' in response.json()['detail']


def test_project_simulates_only_bound_nonoverlapping_paths(detail):
    doc, raw, basis, _ = detail
    store.init()
    store.save(doc)
    raw['revision'] = doc.revision
    raw['configuration'].update(thermal_bridge_delta_u=0.,controlled_bridge_input_basis=basis)
    use_profile = profile()
    for use in raw['configuration']['zones'].values():
        use.update(profile_id=use_profile['id'],declared_profile=deepcopy(use_profile))
    api = f'/api/projects/{doc.id}/penb/bridge-coupling'
    with TestClient(app, base_url='http://127.0.0.1') as client:
        response = client.post(api+'/context',json=raw)
        assert response.status_code == 200,response.text
        preview = response.json()
        numerical = _source_result(preview,basis)
        body = dict(raw, context_sha256=preview['context_sha256'], numerical=numerical)
        response = client.post(api+'/simulate',json=body)
        assert response.status_code == 200,response.text
        result = response.json()
        assert result['actual_hourly_solver_integrated'] and result['base_accounting_unambiguous']
        assert not result['main_assessment_integrated'] and not result['can_issue']
        assert not result['reference_building_calculated'] and not result['source_document_modified']
        thermal = result['thermal']
        assert thermal['hours_calculated'] == 8760 and thermal['maximum_whole_zone_balance_error_w'] < 1e-7
        assert thermal['monthly_zone_balance']['maximum_hourly_balance_error_w'] < 1e-7
        audit = thermal['operative_bridge_audit']['links']
        assert {(row['zone_a'],row['zone_b']):row['incremental_conductance_w_k'] for row in audit} == pytest.approx(
            {('a','b'):1.,('a',None):4.4,('b',None):9.6})
        assert thermal['boundary_flow_audit']['annual']['thermal_bridges_net_kwh'] == pytest.approx(
            -sum(row['annual_heat_from_zone_a_kwh'] for row in audit if row['zone_b'] is None))
        fitted = numerical['runs'][0]
        numerical['check_runs'] = [dict(fitted, id='scaled-copy',
            boundary_temperature_c={k:2*v-7 for k,v in fitted['boundary_temperature_c'].items()},
            heat_flow_into_detail={k:2*v for k,v in fitted['heat_flow_into_detail'].items()})]
        response = client.post(api+'/simulate',json=body)
        assert response.status_code == 422 and 'jiným poměrem' in response.json()['detail']
        numerical['check_runs'] = []
        response = client.post(api+'/simulate',json=body)
        assert response.status_code == 422 and 'nezávislý kontrolní stav' in response.json()['detail']


def test_stale_context_and_perturbed_base_path_fail(detail):
    doc, raw, basis, _ = detail
    preview = project.context(doc, project.ContextRequest.model_validate(raw))
    body = dict(raw, context_sha256=preview['context_sha256'], numerical=_source_result(preview,basis))
    changed = deepcopy(body)
    changed['configuration']['constructions']['wall']['u_w_m2k'] = .9
    with pytest.raises(ValueError, match='Změnila se geometrie, konfigurace'):
        project.prepare(doc, project.PrepareRequest.model_validate(changed))
    moved = doc.model_copy(deep=True)
    for room in moved.rooms:
        room.polygon = [(x,y+3) for x,y in room.polygon]
    with pytest.raises(ValueError, match='Změnila se geometrie, konfigurace|kanonická'):
        project.prepare(moved, project.PrepareRequest.model_validate(body))
    body['numerical']['accounted_paths'][0]['conductance_w_k'] += .2
    with pytest.raises(ValueError, match='aktuálnímu U × A'):
        project.prepare(doc, project.PrepareRequest.model_validate(body))
    body['numerical']['dimension_system'] = 'internal'
    with pytest.raises(ValueError, match='Rozměrová konvence'):
        project.prepare(doc, project.PrepareRequest.model_validate(body))


def test_existing_detail_overlap_and_duplicate_area_are_detected(detail):
    doc, raw, basis, _ = detail
    target = raw['area_paths'][0]['source_surface_id']
    bridge_inventory = inventory(surface=target,zone='a')
    bridge_inventory['details'] = [bridge_inventory['details'][0]]
    bridge = bridge_inventory['details'][0]
    bridge['source'] = dict(method='documented-linear-psi', source_basis=basis,
        dimension_system='internal', psi_w_mk=.1)
    bridge['element_u_bindings'] = {}
    raw['dimension_system'] = 'internal'
    raw['configuration'].update(thermal_bridge_delta_u=0., detailed_thermal_bridges=bridge_inventory)
    context = project.context(doc, project.ContextRequest.model_validate(raw))['context']
    assert [(row['code'], row['detail_ids']) for row in context['accounting_blockers']] == [
        ('overlapping_exterior_bridges',['lintel'])]
    path = raw['area_paths'][0]
    raw['area_paths'].append(dict(path,id='same-surface-second-share',
        area_m2=context['area_paths'][path['id']]['net_source_area_m2']))
    with pytest.raises(ValueError, match='přesahuje čistou plochu'):
        project.context(doc, project.ContextRequest.model_validate(raw))


def test_coupled_detail_from_project_to_penb_pdf(tmp_path, monkeypatch):
    import fitz
    from backend import penb, penb_climate, penb_pipeline, penb_workflow
    from backend.penb_document import DocumentData
    from backend.penb_envelope import DesignConditions
    from backend.weather_selection import sync
    from test_penb import complete
    from test_penb_document_data import metadata
    from test_penb_legal_scope import request as legal_request
    from test_penb_special_envelope_e2e import source

    monkeypatch.setattr(store, 'DATA', tmp_path/'data')
    store.init()
    doc = Document(id='synthetic-penb-coupled-bridge', name='Kontrolní dvouzónový tepelný most', rooms=[
        Room(id='a', name='Byt', polygon=[(0,0),(5,0),(5,8),(0,8)], height=3., floor_boundary='outdoors'),
        Room(id='b', name='Chodba', polygon=[(5,0),(10,0),(10,8),(5,8)], height=3., floor_boundary='outdoors',
            openings=[Opening(id='hall-window', wall=1, offset=2., width=1., height=1.)])])
    doc.settings.north = 20.
    basis = source(doc, 'junction', 'Syntetická kontrola. Vnější plocha podlahy 80 m², plocha obálky 268 m². '
        'Návrhové teploty 20, 16 a −12 °C. Vodivosti hvězdy numerického detailu 3, 6 a 9 W/(m K), '
        'délka 4 m. Vnější vymezené plochy 2 a 3 m², příčka 1,5 m². Celý soupis zahrnuje jeden detail.')
    sync(doc)
    doc = complete(doc)
    cfg = candidate(doc)
    cfg.address = 'Syntetická 1'
    cfg.zones['b'].profile_id = 'Obyt3'
    cfg.hot_water.enabled = False
    cfg.include_sensitivity = False
    cfg.energy_reference_area_m2 = 80.
    cfg.reference_selection_policy = 'source_checked_geometry'
    cfg.envelope_design = DesignConditions(source_basis=basis, outdoor_temperature_c=-12.,
        zone_temperatures_c={'a':20., 'b':16.})
    cfg.document_data = DocumentData.model_validate(metadata(list(cfg.zones)) | dict(
        zone_reference_areas_m2={'a':40.,'b':40.}, external_conditioned_volume_m3=240.))
    geometry_only = doc.model_copy(update={'evidence': []})
    exchange = geometry_exchange(geometry_only)['audit']
    assert exchange['schema_valid'], exchange.get('errors')
    faces = exchange['surfaces']
    exterior = {zone:next(face['source_surface'] for face in faces
        if face['space_ids']==[zone] and face['boundary']=='Outdoors' and face['construction']=='wall') for zone in ('a','b')}
    partition = next(face['source_surface'] for face in faces if set(face['space_ids'])=={'a','b'})
    context = dict(revision=doc.revision, configuration=cfg, dimension_system='external', exterior_boundary='out',
        zone_by_boundary={'a':'a','b':'b'}, area_paths=[
            dict(id='first-wall',source_surface_id=exterior['a'],area_m2=2.),
            dict(id='second-wall',source_surface_id=exterior['b'],area_m2=3.),
            dict(id='partition',source_surface_id=partition,area_m2=1.5)])
    base = project.context(geometry_only, project.ContextRequest.model_validate(context))
    numerical = _source_result(base,basis)
    cfg = project.Assessment.model_validate(cfg.model_dump(mode='json') | dict(thermal_bridge_delta_u=0.,
        coupled_thermal_bridges=dict(geometry_sha256=base['context']['geometry_sha256'],
            complete_exterior_detail_survey_basis=basis, details={'junction-A':dict(
                exterior_boundary='out', zone_by_boundary=context['zone_by_boundary'],
                area_paths=context['area_paths'], numerical=numerical)})))
    records = penb.input_map(doc)
    records['identity']['value']['address'] = cfg.address
    records['zones']['value']['assignments'] = [dict(zone_id=zid,profile_id=use.profile_id,residential=True,
        conditioned=True) for zid,use in cfg.zones.items()]
    records['climate']['value']['sha256'] = penb_climate.EXPECTED_SHA256
    records['profiles']['value']['profile_ids'] = ['Obyt2','Obyt3']
    records['dhw']['value'] = dict(installed=False)
    for item in records['opaque']['value']['constructions']:
        item['u_w_m2k'] = cfg.constructions[item['id']].u_w_m2k
    raw = cfg.model_dump(mode='json')
    for group,fields in penb_workflow.GROUP_FIELDS.items():
        records[group]['value']['calculation'] = {key:raw[key] for key in fields if key in raw}
    for field in ('constructions','reference_un20'):
        records['opaque']['value']['calculation'][field] = {k:v for k,v in raw[field].items() if k not in ('door','window')}
        records['openings']['value']['calculation'][field] = {k:raw[field][k] for k in ('door','window')}
    reference = dict(asset_id='junction',page=1,locator='Kontrolní geometrie a vazba',method='text')
    records['reference_area'].update(value=records['reference_area']['value'] | dict(value_m2=80.),
        source_refs=[dict(asset_id='junction',page=1)])
    doc = penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    index = {row['key']:i for i,row in enumerate(doc.penb['inputs'])}
    facts = [dict(id='evp',subject='Vnější vztažná plocha',property='external_energy_reference_area_m2',
        status='documented',value=80.,unit='m2',scope='whole_building',
        targets=[f"/penb/inputs/{index['reference_area']}/value/value_m2"],source_refs=[reference],
        note='Dvě zóny v obálce 10 × 8 m podle zdrojového zadání.'),
        dict(id='bridge',subject='Numerický detail',property='bridge_inventory',status='documented',
            value=raw['coupled_thermal_bridges'],unit='JSON',scope='elements',source_refs=[reference],
            note='Úplný soupis s jedním víceprostředím a nezávislým kontrolním stavem.',
            targets=[f"/penb/inputs/{index['bridges']}/value/calculation/coupled_thermal_bridges"])]
    doc = source_data.record(doc,source_data.Record(revision=doc.revision,facts=facts,pages=[dict(
        asset_id='junction',page=1,status='extracted',method='text',fact_ids=['evp','bridge'],
        note='Kontrolní dokument vnější geometrie a podrobného prostupu.')]))
    doc = store.save(doc)
    assert 'coupled_thermal_bridges' in penb.monthly_unsupported_systems(doc)
    scope = legal_request('major_change',area=80) | dict(building_id=doc.id)
    scope['change'].update(final_envelope_area_m2=268.,changed_envelope_area_m2=90.)
    body = dict(revision=doc.revision,legal_scope=scope)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response = client.post(f'/api/projects/{doc.id}/penb/pipeline/preview', json=body)
        assert response.status_code == 200, response.text
        preview = response.json()
        if not preview['ready_to_calculate']:
            pytest.fail(str((preview['blockers'],preview['questions'])))
        job = store.new_job(doc.id,'penb-pipeline',doc.revision)
        penb_pipeline.worker(job,doc,penb_pipeline.RunRequest.model_validate(body |
            dict(preview_sha256=preview['preview_sha256'])))
        job = store.get_job(job['id'])
        assert job['status']=='complete', job.get('error')
        result = job['result']
        pdf = client.get(result['files']['penb.pdf'])
        assert pdf.status_code == 200
    review = result['pipeline_readiness']['method_review']
    assert review['coupled_thermal_bridge_review']['verified'], review['blockers']
    part_f = result['protocol']['envelope_table']
    assert part_f['area_m2'] == pytest.approx(268.)
    assert part_f['mean_u_w_m2k'] == pytest.approx((107*.8 + 1.1 + 80*.5 + 80*.3 + 14.)/268.)
    assert part_f['thermal_bridges_w_k'] == pytest.approx(14.)
    assert part_f['reference_thermal_bridges_w_k_by_purpose'] == pytest.approx(
        {'classification':268.*.014,'requirement':268.*.02})
    paths = {(row['zone_a'],row['zone_b']):row for row in part_f['coupled_thermal_bridge_paths']}
    assert paths['a','b']['design_heat_from_a_w'] == pytest.approx(4.)
    assert paths['a','b']['envelope_conductance_w_k'] == 0.
    assert [paths[z,None]['design_heat_from_a_w'] for z in ('a','b')] == pytest.approx([140.8,268.8])
    thermal = result['cases']['actual']['thermal']
    internal = next(row for row in thermal['operative_bridge_audit']['links'] if row['zone_b'] is not None)
    assert abs(internal['annual_heat_from_zone_a_kwh']) > 1.
    assert math.isclose(thermal['boundary_flow_audit']['annual']['thermal_bridges_net_kwh'], -sum(
        row['annual_heat_from_zone_a_kwh'] for row in thermal['operative_bridge_audit']['links'] if row['zone_b'] is None))
    with fitz.open(stream=pdf.content,filetype='pdf') as report:
        text = ' '.join(page.get_text().replace('\xa0',' ') for page in report)
        assert all(label in text for label in ('Tepelná vazba / směr','junction-A','Klasifikační reference','Požadavková reference'))
    if destination := os.environ.get('REBUILD_COUPLED_BRIDGE_REPORTS'):
        output = Path(destination)
        output.mkdir(parents=True,exist_ok=True)
        source_files = store.DATA/'penb-pipeline'/doc.id/job['id']
        for name in ('penb.pdf','protocol-data.json','pipeline-readiness.json'):
            shutil.copyfile(source_files/name,output/name)
