"""Public intake/schema and fresh selected system proof; no annual solver."""
from copy import deepcopy

import pytest

from backend import penb, penb_assessment, penb_verification_scope, penb_workflow
from backend.penb_assessment_models import Assessment
from test_penb_seasonal_heat_pump_acceptance import configured_case
from test_penb_verification_scope import minimum
from test_penb_lighting_supplied_factors import operands


def selected_case():
    config, evidence, cases = configured_case()
    config.seasonal_heat_pump_evidence = evidence
    config = Assessment.model_validate(config.model_dump(mode='json'))
    _, compiled = minimum.__wrapped__()
    compiled = deepcopy(compiled)
    compiled['services'] = cases['actual']['services']
    return config, compiled, cases


def test_optional_HP_evidence_has_one_public_input_owner_and_full_typed_schema():
    config, _, _ = selected_case()
    assert penb_workflow.OWNERS['seasonal_heat_pump_evidence'] == 'heating'
    contract = penb_workflow.contract()
    assert 'seasonal_heat_pump_evidence' in contract['fields_by_group']['heating']
    data = penb.schema()['seasonal_heat_pump_verification']
    assert data['configuration_path'] == 'seasonal_heat_pump_evidence'
    assert data['result_path'] == 'verification_scope.seasonal_heat_pump_acceptance'
    assert data['source_facts_are_not_approval']
    assert data['reference_factors_independent']
    working = penb_assessment.schema()['seasonal_heat_pump']
    assert working['evidence_path'] == data['configuration_path']
    assert working['input_preview_is_not_result_acceptance']
    assert config.seasonal_heat_pump_evidence.method in str(data['evidence_schema'])


def test_main_scope_recomputes_three_H_TV_roles_without_inheriting_a_gas_receipt():
    config, compiled, cases = selected_case()
    result = penb_verification_scope.report(config, compiled, system_cases=cases)
    proof = result['seasonal_heat_pump_acceptance']
    assert proof['combined']['status'] == 'verified_component_for_declared_scope', proof
    assert 'shared_constant_gas_acceptance' not in result
    rows = {row['id']: row for row in result['components']}
    assert rows['systems']['status'] == 'verified_component_for_declared_scope'
    assert rows['systems_actual_heating']['status'] == 'verified_component_for_declared_scope'
    assert rows['systems_reference_classification_heating']['status'] == 'verified_component_for_declared_scope'
    assert rows['systems_reference_requirement_heating']['status'] == 'verified_component_for_declared_scope'
    assert result['systems_acceptance']['selected_method'] == 'source_declared_seasonal_electric_H_TV'
    assert not result['calculation_methods_accepted']
    assert not result['can_issue']


def test_preview_and_changed_output_do_not_turn_source_facts_into_result_acceptance():
    config, compiled, cases = selected_case()
    preview = penb_verification_scope.report(config, compiled)
    assert preview['seasonal_heat_pump_acceptance']['combined']['status'] != 'verified_component_for_declared_scope'
    cases['actual']['systems']['hourly'][5]['dhw_kwh'] += .1
    result = penb_verification_scope.report(config, compiled, system_cases=cases)
    assert result['seasonal_heat_pump_acceptance']['actual']['status'] == 'method_evidence_missing'
    assert result['systems_acceptance']['combined']['status'] == 'method_evidence_missing'


def test_unselected_HP_method_preserves_legacy_configuration_serialization():
    config, _ = minimum.__wrapped__()
    assert config.seasonal_heat_pump_evidence is None
    assert 'seasonal_heat_pump_evidence' not in config.model_dump(mode='json')
    assert 'seasonal_heat_pump_acceptance' not in penb_verification_scope.report(config, _)


def test_supplied_daylight_public_intake_and_reporting_keep_distinct_quantities(operands):
    from backend.models import Document, Room, Opening
    from backend import penb_protocol_acceptance, penb_project_adapter
    from test_penb_workflow import supplied, replace
    spec, _, _ = deepcopy(operands)
    doc=Document(id='step3-light-intake',name='SYNTHETIC source factor intake',rooms=[
        Room(id='z',name='Declared control zone',height=2.7,
            polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors',
            openings=[Opening(id='test-window',wall=0,offset=2.,width=1.5,height=1.2)])])
    doc=supplied(doc,profile='Obyt2',residential=True)
    doc=replace(doc,'zones',lambda row:row['value']['calculation']['zones']['z'].update(
        lighting_hourly=spec.model_dump(mode='json')))
    config=penb_workflow.configuration(doc)
    assert config.zones['z'].lighting_hourly.model_dump(mode='json') == spec.model_dump(mode='json')
    assert 'unshaded_daylight_factor_percent' not in config.zones['z'].lighting_hourly.model_dump(mode='json')
    compiled=penb_project_adapter.compile_project(doc,config)
    rows=penb_protocol_acceptance.lighting_rows(dict(configuration=config.model_dump(mode='json'),
        lighting_audit=compiled['lighting_audit']))
    assert len(rows)==1
    row=rows[0]
    assert row['daylight_method']=='declared_factors'
    assert row['unshaded_daylight_factor_percent'] is None and row['shading_multiplier'] is None
    assert row['supplied_daylight_factors']['purpose']=='actual'
    assert row['reference_supplied_daylight_factors']['purpose']=='reference'
    assert row['supplied_daylight_factors']['hours_count']==8760
    assert 'hours' not in row['supplied_daylight_factors']
    assert row['supplied_daylight_factors']['control_point']==spec.daylight_factors.control_point.model_dump(mode='json')
    assert 't_D×(1−F_D,S×F_D,C)+t_N' in row['daylight_quantity_definition']
    assert row['supplied_daylight_factors']['time_basis']=='EN15193-Eq10-operating-times-before-FD-FO-FC'


def test_supplied_daylight_scope_exposes_exact_method_and_preserves_other_method_debts(operands):
    from backend.models import Document, Room
    from backend import penb_project_adapter
    from backend.penb_requirements import Route
    from penb_examples import candidate
    spec, _, _ = deepcopy(operands)
    doc=Document(id='step3-light-scope',name='SYNTHETIC daylight scope',rooms=[
        Room(id='z',name='Declared control zone',height=2.7,
            polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors')])
    config=candidate(doc)
    config.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',
        source_basis=spec.daylight_basis,purpose='new_building_from_2022',exemptions_claimed=False)
    config.zones['z'].lighting_hourly=spec
    compiled=penb_project_adapter.compile_project(doc,config)
    result=penb_verification_scope.report(config,compiled)
    row=next(c for c in result['components'] if c['id']=='lighting')
    assert row['status']=='verified_component_for_declared_scope',result['lighting_acceptance']
    assert 'source_bound_hourly_FDS_FDC' in row['scope']
    assert 'FDS/FDC' in row['reason']
    assert result['systems_acceptance']['combined']['status']!='verified_component_for_declared_scope'
    assert not result['calculation_methods_accepted'] and not result['can_issue']


def test_http_schema_publishes_typed_fields_without_starting_a_thermal_solver(monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app import app
    from backend import epb_building, penb_hourly
    def forbidden(*args, **kwargs):
        pytest.fail('Schema discovery must not start an annual thermal calculation')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    monkeypatch.setattr(penb_hourly,'calculate',forbidden)
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    general=client.get('/api/penb/schema')
    assert general.status_code==200
    assert general.json()['lighting_project']['daylight_factor_percent_is_not_daylight_supply_factor']
    working=client.get('/api/penb/assessment-schema')
    assert working.status_code==200
    assert working.json()['seasonal_heat_pump']['independent_actual_and_reference_hourly_result_review']
    workflow=client.get('/api/penb/workflow-schema')
    assert workflow.status_code==200
    assert 'seasonal_heat_pump_evidence' in workflow.json()['fields_by_group']['heating']


def test_supplied_daylight_section_G_renders_the_real_typed_point_and_clock(operands,tmp_path):
    """Render the production G paragraphs; no annual result or whole-PENB claim."""
    from pathlib import Path
    from xml.sax.saxutils import escape
    import fitz
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph,SimpleDocTemplate
    from backend import penb_protocol_acceptance as protocol,penb_assessment_pdf as pdf
    spec,_,_=deepcopy(operands)
    cfg={'zones':{'z':dict(lighting_w_m2_lx=.032,lighting_source_factor=1.7,
        lighting_daylight_factor=.8,lighting_hourly=spec.model_dump(mode='json'))}}
    row=protocol.lighting_rows(dict(configuration=cfg))[0]
    paragraphs=pdf.supplied_daylight_paragraphs(row,lambda v:f'{v:.2f}'.replace('.',','))
    assert any('operating_time_source_basis' in p for p in paragraphs)
    assert any('height' not in p and 'x/y/výška' in p for p in paragraphs)
    if 'Rebuild' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('Rebuild',str(Path('/System/Library/Fonts/Supplemental/Arial.ttf'))))
    style=ParagraphStyle('step3-G',fontName='Rebuild',fontSize=9,leading=13,spaceAfter=8)
    target=tmp_path/'daylight-section-G-regression.pdf'
    SimpleDocTemplate(str(target),pagesize=A4,leftMargin=46,rightMargin=46,
        topMargin=44,bottomMargin=58).build([Paragraph(escape(v),style) for v in
        ['Výřez části G - regresní test; není vypočtený PENB',*paragraphs]])
    with fitz.open(target) as document:
        assert len(document)==1
        text=' '.join(document[0].get_text().split())
        assert 'tD × (1 − FDS × FDC) + tN' in text
        assert 'nikoli noční svícení' in text
        assert 'operating_time_source_basis' in text
        for block in document[0].get_text('blocks'):
            assert block[0]>=45.9 and block[2]<=A4[0]-45.9
            assert block[1]>=43.9 and block[3]<=A4[1]-57.9
        document[0].get_pixmap(matrix=fitz.Matrix(1.5,1.5)).save(tmp_path/'daylight-section-G-regression.png')

