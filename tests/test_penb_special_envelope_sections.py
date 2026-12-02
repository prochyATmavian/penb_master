"""Source-owned E, G and H document regression for the two assembly witnesses."""
import json
import os
from pathlib import Path
import shutil

import fitz
import pytest
from fastapi.testclient import TestClient

from backend import penb, penb_cooling_source, penb_pipeline, penb_useful_area_binding, source_data, store
from backend.app import app
from test_penb_cooling_acceptance import average_evidence
from test_penb_cooling_source import LOCATOR, rebind_actual_source
from test_penb_legal_scope import request as legal_request
from test_penb_special_envelope_e2e import setup_case, source


EXCLUSIONS = {
    'cogeneration': 'Samostatná strojovna není k dispozici a v jediné místnosti není schválena instalace spalovacího motoru ani jeho spalinová cesta. Stávající kotel má vlastní jednoúčelovou spalinovou cestu.',
    'district_heat': 'V modelové lokalitě nevede soustava zásobování tepelnou energií a budova nemá technicky dostupný bod připojení.',
    'heat_pump': 'Pro variantu vytápění není k dispozici venkovní prostor pro jednotku ani prostor pro jímání tepla zemí nebo vodou. Stávající prostorové chlazení má nevratný oběh a nelze je přepojit pro vytápění.',
}
INSULATION = {'wall': .06, 'roof': .06, 'floor': .07}
PV_PEAK_KW = 1.92
PV_INVESTMENT_CZK = 36_000.
PV_LIFETIME_YEARS = 25.
GRID_BUY_CZK_KWH = 6.
GRID_SELL_CZK_KWH = 1.
PV_WITNESSES = Path(__file__).parent/'fixtures/penb/atypical-envelope-h-pv.json'


def _ref(asset, locator='Údaje kontrolního zadání'):
    return dict(asset_id=asset, page=1, locator=locator, method='text')


def reporting_inputs(doc):
    """Supply explicit synthetic equipment/design declarations, not result targets."""
    rows = penb.input_map(doc)
    zone, = rows['zones']['value']['calculation']['zones']
    tzb = source(doc, 'tzb', 'Syntetický výkaz zařízení: plynový kotel 15 kW, nevratný zdroj chladu 5 kW, '
        'mechanické větrání 500 m³/h, LED a požadovaná osvětlenost 150 lx.')
    cooling = source(doc, 'cooling-test', 'Syntetická provozní zkouška nevratného kompresoru: '
        'průměrný chladicí výkon 3 kW a příkon 1 kW v témže provozním období 1500 h se stejným vážením. '
        'Pomocné příkony A.26 jsou nulové mimo zdroj a vnitřní příkony jsou zahrnuty v 1 kW. '
        'Rozvod uvnitř hranice budovy a předání mají každý účinnost 0,85. Výhradně citelné chlazení místnosti.')
    survey = source(doc, 'option-study', 'Syntetické místní šetření pro KROK 4 po opatřeních 1–3.\n' +
        'Obnovitelné zdroje — na nekolizní části střechy je doložen prostor pro šest panelů po 0,32 kWp.\n' +
        '\n'.join(key + ' — ' + value for key, value in EXCLUSIONS.items()))
    kind = doc.id.removeprefix('SYNTHETIC-PENB-')
    container = 'thermal_zones' if doc.thermal_zones is not None else 'rooms'
    room, = getattr(doc, container)
    assert room.id == zone
    room_data = room.model_dump(mode='json')
    outline = {'polygon': [[0., 0.], [10., 0.], [10., 8.], [0., 8.]], 'holes': []}
    # Independently specified control dimensions, not the exterior EVP
    # observation. Zero wall thickness is intentional in this fixture.
    assert room_data['holes'] == outline['holes']
    assert sorted(tuple(x) for x in room_data['polygon']) == sorted(tuple(x) for x in outline['polygon'])
    source(doc, 'internal-floor', 'Syntetický půdorys: užitná vnitřní plocha je 10 × 8 m, bez otvorů. '
        'Nulová tloušťka stěny je zjednodušení kontrolního zadání. '
        + json.dumps({key: room_data[key] for key in outline}))
    witness = json.loads(PV_WITNESSES.read_text())[kind]
    pv_source = source(doc, 'pv-alternative', 'Syntetický zdroj: 6 panelů po 0,32 kWp, jih 35°, '
        'volně větraná zadní strana, bez místního stínění a akumulace. Přetoky na veřejné síti, '
        'výrobna patří výhradně této budově. Modelový ceník 6 Kč/kWh nákup a 1 Kč/kWh výkup; '
        'náklady 36 000 Kč, životnost 25 let, stejný stálý poplatek.\n' +
        json.dumps(witness, ensure_ascii=False, sort_keys=True))
    recommendation = source(doc, 'recommendation', 'Syntetický návrh silné souvislé izolace s novým '
        'projektovým posouzením prostupu: stěny a střecha 0,06, podlaha 0,07 W/(m² K). '
        'Účinnost osvětlení se zlepší na 0,014 W/(m² lx) před použitím ostatních činitelů; požadovaná osvětlenost se nemění. '
        'Celkový rozpočet 296 000 Kč včetně FVE. Realizaci a financování testovacího návrhu '
        'popisuje tento rozpočet a harmonogram.')
    identity = rows['identity']['value']['calculation']['document_data']
    identity.update(postal_code='100 00', equipment_metadata=dict(generators=[
            dict(branch='heating', kind='boiler', carrier='gas', nominal_output_kw=15., source_basis=tzb),
            dict(branch='cooling', kind='cooling', carrier='electricity', nominal_output_kw=5., source_basis=tzb)],
        ventilation={zone: dict(nominal_flow_m3_h=500., source_basis=tzb)},
        lighting={zone: dict(active_choice='legacy_constant', light_source_type='LED',
            average_required_illuminance_lx=150., source_basis=tzb)}),
        implementation_information_sources=[recommendation])
    evidence = average_evidence().model_dump(mode='json')
    rebind_actual_source(evidence, cooling['sha256'])
    for context in evidence['contexts'].values():
        context['zone_id'] = zone
    evidence['actual']['seasonal_eer'] = 3.
    evidence['losses'].update(distribution_efficiency=.85, emission_efficiency=.85)
    evidence['average_factor_A25'].update(average_cooling_output_kw=3., average_electric_input_kw=1.)
    for row in evidence['auxiliary_boundary_A26']['categories']:
        row.update(average_power_w=0., operating_hours=0.)
    cooling_row = rows['cooling']
    cooling_row['value']['component_evidence'] = evidence
    cooling_row['source_refs'] = [dict(asset_id='cooling-test', page=1)]
    alternatives = rows['alternatives']['value']['calculation']
    alternatives.update(include_gain_attribution=True, alternative_assessments=[
        dict(id=family, system=family, technically_feasible=False, technical_basis=survey)
        for family in EXCLUSIONS])
    alternatives['alternative_assessments'].append(dict(id='pv', system='renewables', technically_feasible=True,
        technical_basis=survey, economics=dict(comparison='alternative_investment',
            investment_czk=PV_INVESTMENT_CZK, lifetime_years=PV_LIFETIME_YEARS,
            annual_saving_czk=witness['annual_saving_czk'], basis=pv_source),
        before_nonrenewable_primary_kwh=witness['before_kwh'], after_nonrenewable_primary_kwh=witness['after_kwh'],
        energy_calculation_basis=pv_source))
    doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision,
        inputs=[rows[key] for key in ('identity', 'cooling', 'alternatives')]))
    indices = {row['key']:i for i,row in enumerate(doc.penb['inputs'])}
    base = lambda key: f"/penb/inputs/{indices[key]}/value"
    facts = [
        dict(id='fixture-g', subject='Jmenovité údaje zařízení', property='equipment_metadata', unit='mapping',
            value=identity['equipment_metadata'], scope='whole_building', targets=[base('identity')+'/calculation/document_data/equipment_metadata'],
            source_refs=[_ref('tzb')]),
        dict(id='fixture-cooling', subject='Provozní zkouška kompresoru', property=penb_cooling_source.PROPERTY,
            unit=penb_cooling_source.UNIT, value=evidence, scope='elements', element_ids=[zone],
            targets=[base('cooling')+'/component_evidence'], source_refs=[_ref('cooling-test', LOCATOR)]),
        dict(id='fixture-h', subject='Technická proveditelnost čtyř alternativ v modelové lokalitě',
            property='alternative_assessments', unit='mapping', value=alternatives['alternative_assessments'], scope='whole_building',
            targets=[base('alternatives')+'/calculation/alternative_assessments'], source_refs=[_ref('option-study'), _ref('pv-alternative')]),
        dict(id='fixture-j', subject='Návrh obálky, náklady a informace k realizaci',
            property='implementation_information_sources', unit='mapping', value=[recommendation], scope='whole_building',
            targets=[base('identity')+'/calculation/document_data/implementation_information_sources'], source_refs=[_ref('recommendation')]),
    ]
    floor_properties = {'polygon': penb_useful_area_binding.POLYGON_PROPERTY,
                        'holes': penb_useful_area_binding.HOLES_PROPERTY}
    for field, property_ in floor_properties.items():
        facts.append(dict(id='fixture-internal-' + field, subject='Vnitřní půdorys zóny', property=property_,
            value=room_data[field], unit='m', scope='elements', element_ids=[zone],
            targets=[f'/{container}/0/{field}'], source_refs=[_ref('internal-floor', field)]))
    for fact in facts:
        fact.update(status='documented', disposition='use', note='Výslovný syntetický kontrolní podklad.')
    pages = {}
    for fact in facts:
        for ref in fact['source_refs']:
            key = (ref['asset_id'], ref['page'])
            page = pages.setdefault(key, dict(asset_id=key[0], page=key[1], status='extracted', method='text',
                fact_ids=[], note='Syntetický technický podklad přenesen.'))
            page['fact_ids'].append(fact['id'])
    return source_data.record(doc, source_data.Record(revision=doc.revision, facts=facts, pages=list(pages.values())))


def package(doc):
    cfg = penb.input_map(doc)
    zone, = cfg['zones']['value']['calculation']['zones']
    basis, = cfg['identity']['value']['calculation']['document_data']['implementation_information_sources']
    changes = [
        (key, 'Zlepšení tepelné izolace ' + label, 'envelope', f'constructions.{key}.u_w_m2k', INSULATION[key])
        for key, label in [('wall','stěn'), ('roof','střechy'), ('floor','podlahy')]
    ]
    zonal_lighting = cfg['zones']['value']['calculation']['zones'][zone].get('lighting_hourly')
    light_path = 'lighting_hourly.parameters.specific_power_w_m2_lx' if zonal_lighting else 'lighting_w_m2_lx'
    changes.append(('lighting', 'Úsporné LED při stejné požadované osvětlenosti', 'systems',
                    f'zones.{zone}.{light_path}', .0112 if zonal_lighting else .014))
    pv_basis = next(row['energy_calculation_basis'] for row in
        cfg['alternatives']['value']['calculation']['alternative_assessments'] if row['id'] == 'pv')
    pv = dict(capacity_kwp=PV_PEAK_KW, azimuth_deg=180., tilt_deg=35.,
        normative_production=dict(method='EN15316-4-3:2019-method6', source_basis=pv_basis,
            peak_power=dict(peak_power_kw=PV_PEAK_KW, source_basis=pv_basis),
            performance=dict(method='hourly_free_rear', mounting='free_rear', source_basis=pv_basis),
            shading='documented_absent'),
        grid_export_evidence=dict(source_basis=pv_basis, grid_connection_basis=pv_basis,
            production_location='on_assessed_building', producer_allocation='only_assessed_building',
            connection='surplus_to_public_grid', surplus_handling='all_unconsumed_net_AC_production_exported_to_grid',
            non_epb_local_benefit='not_claimed'))
    changes.append(('pv-installation', 'Střešní fotovoltaika bez akumulace s povoleným přetokem', 'systems', 'pv', pv))
    return dict(id='test-combined-envelope-and-light', source_basis=basis,
        changes=[dict(id=ident, title=title, source_basis=basis, path=path, value=value)
                 for ident, title, _, path, value in changes],
        measures=[dict(id=ident, description=title, reporting_step=step, technical_feasibility_basis=basis)
                  for ident, title, step, _, _ in changes],
        included_alternative_ids=['pv'], alternative_measure_ids={'pv':['pv-installation']},
        alternatives_evaluation_basis=basis, indoor_environment_and_cost_effectiveness_basis=basis,
        investment_czk=296000.)


@pytest.mark.parametrize('kind', ['curtain-wall-door-active', 'skylight-services'])
def test_special_envelope_sections_through_real_pdf(kind, tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'DATA', tmp_path/'data')
    store.init()
    hourly_lighting = kind == 'skylight-services' and os.getenv('REBUILD_PENB_TEST_HOURLY_LIGHTING') == '1'
    def prepare(doc):
        doc = reporting_inputs(doc)
        return skylight_fan_inputs(hourly_lighting_inputs(doc)) if hourly_lighting else doc
    doc = store.save(setup_case(kind, prepare_reporting=prepare))
    body = dict(revision=doc.revision, legal_scope=legal_request('new_building', area=80) | dict(building_id=doc.id),
        measures_package=package(doc))
    with TestClient(app, base_url='http://127.0.0.1') as client:
        response = client.post(f'/api/projects/{doc.id}/penb/pipeline/preview', json=body)
        assert response.status_code == 200, response.text
        preview = response.json()
        assert preview['ready_to_calculate'], (preview['blockers'], preview['questions'])
        job = store.new_job(doc.id, 'penb-pipeline', doc.revision)
        request = penb_pipeline.RunRequest.model_validate(body | dict(preview_sha256=preview['preview_sha256']))
        penb_pipeline.worker(job, doc, request)
        job = store.get_job(job['id'])
        assert job['status'] == 'complete', job.get('error')
        dest = store.DATA/'penb-pipeline'/doc.id/job['id']
        root = Path(os.environ.get('REBUILD_PENB_SECTIONS_REPORTS', str(tmp_path/'out'))) / kind
        root.mkdir(parents=True, exist_ok=True)
        for name in ('penb.pdf', 'result.json', 'protocol-data.json', 'configuration.json', 'pipeline-readiness.json'):
            shutil.copyfile(dest/name, root/name)
        ready = json.loads((root/'pipeline-readiness.json').read_text())
        document = ready['document_contract']
        if hourly_lighting:
            assert not any(row['id'].split('.')[-1]=='lighting' for row in ready['blockers'])
            for role in ('reference', 'reference_requirement'):
                fan, = job['result']['cases'][role]['systems']['reference_ventilation_fan_audit'].values()
                assert fan['normalization_basis'] == 'source_declared_nominal_flow'
                assert (fan['nominal_flow_m3_h'], fan['profile_peak_flow_m3_h'], fan['fan_count']) == (500., 72., 2)
                ratio = 72. / 500.
                expected = 8760 * 2 * 72. * 1500. * (1.0547 - 2.5576*ratio + 3.6314*ratio**2 - 1.1285*ratio**3) / 3_600_000.
                assert fan['annual_electricity_kwh'] == pytest.approx(expected, abs=1e-8)
        missing = [row for row in document['blockers'] + document['template_blockers'] if row['section'] in ('A','E','G','H')]
        assert not missing, missing
        translucent, facade = (6., 108.) if kind == 'curtain-wall-door-active' else (4., 114.)
        assert document['presentation']['formal']['A']['translucent_vertical_share_percent'] == pytest.approx(
            100. * translucent / facade)
        with fitz.open(root/'penb.pdf') as pdf:
            text = ''.join(page.get_text() for page in pdf)
            for heading in ('E – Bilance tepelných toků','G – Technické systémy','H – Opatření'):
                assert heading in text
        result = job['result']
        assert result['pipeline_readiness']['method_review']['special_envelope_review']['thermal_and_part_f_verified']
        for variant in ('before_alternatives', 'recommended_package'):
            reviewed = ready['variant_method_review']['variants'][variant]
            proof = reviewed['special_envelope_review']
            assert proof['thermal_and_part_f_verified']
            assert set(proof['annual_solar_by_role']) == {'actual', 'reference', 'reference_requirement'}
            assert all(row['useful_internal_area_source_verified']
                       for row in reviewed['fresh_reviews']['reference_capacity_by_purpose'].values())
            assert not any(row['id'].split('.')[-1] in {
                'solar', 'reference_shading', 'solar_obstacle_operator_definition',
            } for row in reviewed['blockers'])
        assert len(document['presentation']['alternatives']) == 4
        assert document['presentation']['measures']['result_class'] == 'A'
        pv = next(row for row in document['presentation']['alternatives'] if row['id'] == 'pv')
        assert pv['all_feasible'] is True
        expected = json.loads(PV_WITNESSES.read_text())[kind]
        cases = result['cases']
        before, after = (cases[key]['systems'] for key in ('before_alternatives', 'recommended_package'))
        assert before['annual_nonrenewable_primary_kwh'] == pytest.approx(expected['before_kwh'], abs=1e-6)
        assert after['annual_nonrenewable_primary_kwh'] == pytest.approx(expected['after_kwh'], abs=1e-6)
        grid_before, grid_after = (item['storage']['totals'] for item in (before, after))
        assert grid_after['onsite_regulated_kwh'] == pytest.approx(expected['regulated_self_use_kwh'], abs=1e-6)
        assert grid_after['export_kwh'] == pytest.approx(expected['export_kwh'], abs=1e-6)
        saved = (grid_before['grid_all_kwh'] - grid_after['grid_all_kwh']) * GRID_BUY_CZK_KWH
        saved += grid_after['export_kwh'] * GRID_SELL_CZK_KWH
        assert saved == pytest.approx(expected['annual_saving_czk'], abs=1e-6)
        assert pv['simple_payback_years'] == pytest.approx(PV_INVESTMENT_CZK/saved)


def skylight_fan_inputs(doc):
    """Use the separately declared rated volume of the two balanced fans."""
    from backend.penb_reference_ventilation import CURRENT_METHOD

    rows = penb.input_map(doc)
    zone, = rows['zones']['value']['calculation']['zones']
    basis = source(doc, 'skylight-fan-design',
        'Syntetické upřesnění výkazu VZT světlíku: rovnotlaká jednotka 500 m³/h má jeden přívodní '
        'a jeden odvodní ventilátor. Každý je jmenovitě na 500 m³/h. Obě obytné reference '
        'přebírají jejich jmenovitý průtok a počet podle přílohy 1 odst. 2, 8 a 9 vyhlášky 264/2020 Sb. '
        'Provozní hodinový průtok dále určuje užívání zóny.')
    convention = dict(method=CURRENT_METHOD, references={
        role: {zone: dict(purpose=role, zone_id=zone, residential=True, source_basis=basis,
                         fan_design=dict(nominal_flow_m3_h=500., fan_count=2, source_basis=basis))}
        for role in ('classification', 'requirement')})
    row = rows['ventilation']
    row['value']['calculation']['reference_ventilation_convention'] = convention
    doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision, inputs=[row]))
    index = next(i for i, row in enumerate(doc.penb['inputs']) if row['key'] == 'ventilation')
    return source_data.record(doc, source_data.Record(revision=doc.revision, facts=[dict(
        id='skylight-fan-design', subject='Jmenovitý průtok vyvážené VZT', property='reference_ventilation_convention',
        value=convention, unit='mapping', scope='elements', element_ids=[zone],
        targets=[f'/penb/inputs/{index}/value/calculation/reference_ventilation_convention'],
        status='documented', disposition='use', source_refs=[_ref('skylight-fan-design')],
        note='Jmenovitý průtok je doložený zvlášť od provozního průtoku.')],
        pages=[dict(asset_id='skylight-fan-design', page=1, status='extracted', method='text',
                    fact_ids=['skylight-fan-design'], note='Výkaz obou ventilátorů přenesen do referencí.')]))


def hourly_lighting_inputs(doc):
    """Separate source scenario; not a reinterpretation of the archived baseline."""
    from backend.penb_lighting import ProjectLighting

    rows = penb.input_map(doc)
    zid, = rows['zones']['value']['calculation']['zones']
    basis = source(doc, 'diagnostic-hourly-lights',
        'Samostatná syntetická varianta: bez regulace podle denního světla, MF 0,8, žádný pohotovostní příkon. '
        'Měrný příkon 0,0256 W/(m² lx) před činitelem 1,7, po opatření 0,0112 W/(m² lx). '
        'Nejde o doklad dřívějšího provozu.')
    lighting = ProjectLighting(parameters=dict(source_basis=basis,
        specific_power_w_m2_lx=.0256, light_source_factor=1.7, maintenance_factor=.8,
        constant_illuminance_factor=1., occupancy_control_factor=1., occupancy_dependency='forced_one',
        daylight_method='explicit_indoor_lux_shortfall', controls_standby_power_w=0., emergency_charging_power_w=0.),
        daylight_basis=basis, unshaded_daylight_factor_percent=0., shading_multiplier=1.,
        absence_method='constant', constant_absence_factor=0.)
    rows['zones']['value']['calculation']['zones'][zid]['lighting_hourly'] = lighting.model_dump(mode='json')
    rows['identity']['value']['calculation']['document_data']['equipment_metadata']['lighting'][zid]['active_choice'] = 'explicit_hourly'
    doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision,
        inputs=[rows[key] for key in ('zones', 'identity')]))
    index = next(i for i,row in enumerate(doc.penb['inputs']) if row['key']=='zones')
    equipment_fact = next(row for row in doc.source_data['facts'] if row['id']=='fixture-g')
    equipment_fact = {key: equipment_fact[key] for key in source_data.Fact.model_fields if key in equipment_fact}
    equipment_fact['value'] = rows['identity']['value']['calculation']['document_data']['equipment_metadata']
    lighting_ref = _ref('diagnostic-hourly-lights', 'Jednostránkové zadání')
    equipment_fact['source_refs'] = [*equipment_fact['source_refs'], lighting_ref]
    return source_data.record(doc, source_data.Record(revision=doc.revision,
        facts=[equipment_fact, dict(id='hourly-light-control', subject='Hodinové řízení osvětlení bez vazby na denní světlo',
            property='lighting_control_basis', value=lighting.model_dump(mode='json'), unit='mapping',
            scope='elements', element_ids=[zid],
            targets=[f'/penb/inputs/{index}/value/calculation/zones/{zid}/lighting_hourly'],
            status='documented', disposition='use', source_refs=[lighting_ref], note='Samostatná syntetická varianta.')],
        pages=[dict(asset_id='diagnostic-hourly-lights', page=1, status='extracted', method='text',
            fact_ids=['fixture-g', 'hourly-light-control'], note='Přečteno zadání hodinového řízení.')]))


def test_skylight_hourly_lighting_requires_its_own_reference_energy(tmp_path, monkeypatch):
    import math
    from backend import penb_assessment_calc, penb_lighting_acceptance, penb_project_adapter, penb_reference_calculation
    from backend.penb_assessment_models import Assessment

    monkeypatch.setattr(store, 'DATA', tmp_path/'data')
    store.init()
    doc = store.save(setup_case('skylight-services', prepare_reporting=reporting_inputs))
    request = penb_pipeline.Request(revision=doc.revision,
        legal_scope=legal_request('new_building', area=80) | dict(building_id=doc.id))
    preview = penb_pipeline.preview(doc, request)
    cfg = Assessment.model_validate(preview['configuration'])
    old = penb_project_adapter.compile_project(doc, cfg)
    zid, = cfg.zones
    doc = hourly_lighting_inputs(doc)
    current = penb_pipeline.preview(doc, request)
    assert current['ready_to_calculate'], (current['blockers'], current['questions'])
    fresh_cfg = Assessment.model_validate(current['configuration'])
    compiled = penb_project_adapter.compile_project(doc, fresh_cfg)
    plan = penb_assessment_calc.reference_plan(compiled, fresh_cfg)
    refs = penb_reference_calculation.build_references(compiled, fresh_cfg,
        requirement_regime=plan['requirement_regime'], requirement_applicable=plan['requirement_applicable'],
        selection_policy=fresh_cfg.reference_selection_policy, boundary_contexts=fresh_cfg.reference_boundary_contexts)
    review = penb_lighting_acceptance.evaluate(fresh_cfg, compiled, refs)
    assert review['selected_lighting_component_verified'], review
    assert review['actual_and_both_reference_gain_transfer_verified']
    old_service, new_service = (c['services']['zones'][zid] for c in (old, compiled))
    assert new_service['lighting_kwh'] == pytest.approx(old_service['lighting_kwh'])
    assert math.fsum(new_service['reference_lighting_kwh']) == pytest.approx(1224.)
    assert math.fsum(old_service['reference_lighting_kwh']) == pytest.approx(979.2)
