"""Fresh main-ledger battery composition; prescribed loads, no heat prediction."""
from copy import deepcopy
import math
import pytest
from backend import penb_battery_project as project,penb_systems,penb_project_adapter as adapter
from backend import penb_verification_scope
from backend.penb_assessment_models import Photovoltaic
from test_penb_battery_book import spec


def selected_context():
    from test_penb_pv_accounting_disclosure import bound_operator_context
    from test_penb_solar_acceptance import _context
    cfg,_,cases=deepcopy(bound_operator_context())
    cfg.pv.battery_subsystem=spec()
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    compiled=adapter.compile_project(_context()[0],cfg)
    for role,row in cases.items():
        row['systems']=penb_systems.calculate(row['thermal'],compiled['services'],cfg,
            reference=role!='actual',reference_purpose=None if role=='actual' else
            'classification' if role=='reference' else 'requirement')
    return cfg,compiled,cases


@pytest.fixture(scope='module')
def context():return selected_context()


def test_actual_book_and_fresh_source_proof_cover_both_references(context):
    cfg,compiled,cases=context;s=cases['actual']['systems']
    r=s['photovoltaic_battery_subsystem']['calculation']
    assert r['annual_battery_loss_kwh']>0
    assert s['annual_delivered_kwh']==pytest.approx(r['annual']['delivered_kwh'])
    assert s['annual_nonrenewable_primary_kwh']==pytest.approx(r['annual']['nonrenewable_primary_kwh'])
    assert s['export_credit_kwh']==0
    assert math.fsum(r['annual_battery_input_by_slot_kwh'].values())==pytest.approx(r['annual_charge_input_kwh'])
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']=='verified_component_for_declared_scope',proof
    assert proof['results_checked'] and not proof['upstream_service_methods_accepted'] and not proof['can_issue']
    scope=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    for name in ['pv','storage']:
        assert next(c for c in scope['components'] if c['id']==name)['status']=='verified_component_for_declared_scope',scope
    assert not scope['can_issue']
    for role in ['reference','reference_requirement']:
        s=cases[role]['systems']
        assert 'photovoltaic_battery_subsystem' not in s
        assert s['storage']['initial_battery_kwh']==s['storage']['final_battery_kwh']==0.
        assert all(h['pv_kwh']==h['battery_charge_kwh']==h['battery_discharge_kwh']==0 for h in s['hourly'])


@pytest.mark.parametrize('changed',['year_service','year_carrier','factor','extra_service','extra_carrier',
    'month_service','month_carrier','month_matrix','hour_service','hour_loss','hour_grid','storage_total',
    'primary_before_export','record','compiled','reference','input'])
def test_changed_main_book_or_reference_cannot_borrow_fresh_upstream_projection(context,changed):
    cfg,compiled,cases=deepcopy(context);s=cases['actual']['systems']
    if changed=='year_service':s['end_uses']['heating']+=1.
    elif changed=='year_carrier':s['carriers']['electricity']+=1.
    elif changed=='factor':s['carrier_factors']['electricity']=1.
    elif changed=='extra_service':s['end_uses']['invented']=1.
    elif changed=='extra_carrier':s['carriers']['invented']=1.
    elif changed=='month_service':s['monthly'][0]['end_uses']['heating']+=1.
    elif changed=='month_carrier':s['monthly'][0]['carriers']['electricity']+=1.
    elif changed=='month_matrix':s['monthly'][0]['carrier_end_uses_kwh']['electricity']['heating']+=1.
    elif changed=='hour_service':s['hourly'][2]['heating_kwh']+=1.
    elif changed=='hour_loss':s['hourly'][2]['battery_loss_kwh']+=1.
    elif changed=='hour_grid':s['hourly'][2]['grid_regulated_kwh']+=1.
    elif changed=='storage_total':s['storage']['totals']['battery_loss_kwh']+=1.
    elif changed=='primary_before_export':s['annual_primary_before_export_kwh']+=1.
    elif changed=='record':s['photovoltaic_battery_subsystem']['upstream_service_methods_accepted_by_this_record']=True
    elif changed=='compiled':compiled['configuration_sha256']='0'*64
    elif changed=='reference':cases['reference']['systems']['photovoltaic_battery_subsystem']=s['photovoltaic_battery_subsystem']
    else:s['photovoltaic_battery_subsystem']['input']['physical']['pv_net_production_kwh'][0]+=1.
    proof=project.evaluate(cfg,compiled,system_cases=cases)
    assert proof['status']!='verified_component_for_declared_scope',proof
    assert not proof['results_checked']


def test_battery_source_intake_is_typed_and_cannot_hide_legacy_or_export_features(context):
    cfg,_,_=context
    raw=cfg.pv.model_dump(mode='json')
    assert Photovoltaic.model_validate(raw).battery_subsystem==spec()
    for field,value in [('battery_kwh',1.),('immersion_kw',1.),('export_credit',True),('accounting_evidence',None)]:
        bad=deepcopy(raw);bad[field]=value
        with pytest.raises(ValueError):Photovoltaic.model_validate(bad)
    bad=deepcopy(raw);bad['battery_subsystem']['approved']=True
    with pytest.raises(ValueError):Photovoltaic.model_validate(bad)


def test_ordinary_agent_source_intake_retains_the_declared_battery_spec(context):
    from backend.models import Document,Room,Opening
    from backend import penb_workflow
    from test_penb_workflow import supplied,replace
    cfg,_,_=context
    doc=Document(id='battery-source-intake',name='SYNTHETIC source-valued battery input',rooms=[
        Room(id='z',name='Source intake zone',height=2.7,polygon=[(0,0),(10,0),(10,8),(0,8)],floor_boundary='outdoors',
            openings=[Opening(id='intake-window',wall=0,offset=2.,width=1.5,height=1.2)])])
    doc=supplied(doc,profile='Obyt2',residential=True)
    raw=cfg.pv.model_dump(mode='json')
    doc=replace(doc,'renewables',lambda row:row.update(value=dict(installed=True,
        produces_electricity=True,details='SYNTHETIC PV-only declared battery subsystem',calculation=dict(pv=raw))))
    got=penb_workflow.configuration(doc)
    assert got.pv.model_dump(mode='json')==raw
    assert got.pv.battery_subsystem==cfg.pv.battery_subsystem
    assert 'accepted' not in raw and 'can_issue' not in raw


def test_upstream_view_keeps_physical_operands_and_restores_original_no_battery_books(context):
    from test_penb_pv_accounting_disclosure import bound_operator_context
    cfg,compiled,cases=context
    before=project.digest(cases['actual']['systems'])
    without,base_compiled,base_cases=project.upstream_view(cfg,compiled,cases)
    old_cfg,_,old_cases=bound_operator_context()
    assert without.model_dump(mode='json')==old_cfg.model_dump(mode='json')
    assert base_compiled['actual'] is compiled['actual']
    assert base_cases['actual']['thermal'] is cases['actual']['thermal']
    assert base_cases['actual']['systems']==old_cases['actual']['systems']
    assert project.digest(cases['actual']['systems'])==before


def test_HVAC_projection_preserves_original_source_audits_for_their_own_verifier(context):
    cfg,compiled,cases=deepcopy(context)
    cases['actual']['systems']['auxiliary_input_audit']['independent_mutation']='must remain observable'
    _,_,view=project.upstream_view(cfg,compiled,cases)
    assert view['actual']['systems']['auxiliary_input_audit']['independent_mutation']=='must remain observable'


@pytest.mark.parametrize('with_solar',[False,True])
def test_seasonal_HP_source_and_battery_books_receive_separate_fresh_composition(context,with_solar):
    from test_penb_seasonal_heat_pump_acceptance import configured_case
    from backend import penb_seasonal_heat_pump_acceptance as hp_proof
    from test_penb_solar_acceptance import _context
    cfg,_,cases=deepcopy(context)
    hp,evidence,_=configured_case()
    cfg.heating=hp.heating;cfg.hot_water=hp.hot_water
    cfg.shared_heating_dhw_supply=None;cfg.shared_constant_gas_evidence=None
    cfg.document_data=None  # The synthetic boiler nameplate is not an HP input.
    cfg.reference_heating_evidence=hp.reference_heating_evidence
    cfg.seasonal_heat_pump_evidence=evidence
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    compiled=adapter.compile_project(_context()[0],cfg)
    solar=None
    if with_solar:
        from test_penb_solar_thermal_hourly import spec
        from backend import penb_solar_thermal_main,penb_solar_thermal_services
        solar=spec(serve_heating=False,hot_water_c=cfg.hot_water.hot_c,cold_water_c=cfg.hot_water.cold_c)
        compiled['pipeline_solar_thermal']=solar.model_dump(mode='json')
    for role,row in cases.items():
        row['services']=compiled['services']
        if role=='actual' and solar is not None:
            row['systems']=penb_solar_thermal_services.calculate(row['thermal'],compiled['services'],cfg,
                solar_context=penb_solar_thermal_main.context(cfg,solar))
            continue
        row['systems']=penb_systems.calculate(row['thermal'],compiled['services'],cfg,
            reference=role!='actual',reference_purpose=None if role=='actual' else
            'classification' if role=='reference' else 'requirement')
    without,_,source_cases=project.upstream_view(cfg,compiled,cases,include_direct_PV=False)
    assert without.pv.capacity_kwp==0 and without.pv.normative_production is None
    assert hp_proof.review(without,source_cases,solar_system=solar)['combined']['status']=='verified_component_for_declared_scope'
    scope=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    assert scope['photovoltaic_accounting_acceptance']['results_checked']
    assert scope['seasonal_heat_pump_acceptance']['combined']['status']=='verified_component_for_declared_scope',scope
    assert scope['photovoltaic_services_composition']['combined_verified'],scope
    assert scope['photovoltaic_services_composition']['electrical_storage_used']
    assert not scope['can_issue']
    cases['actual']['systems']['seasonal_heat_pump_audit']['heating']['factor_audit']['effective_factor']+=.1
    damaged=penb_verification_scope.report(cfg,compiled,system_cases=cases)
    assert damaged['photovoltaic_accounting_acceptance']['results_checked']
    assert damaged['seasonal_heat_pump_acceptance']['actual']['status']!='verified_component_for_declared_scope'
    assert not damaged['photovoltaic_services_composition']['combined_verified']


def test_protocol_bcd_and_prepared_summary_use_allocated_input_once(context):
    from test_penb_protocol_acceptance import result
    from backend import penb_protocol_acceptance as protocol,penb_document
    cfg,_,cases=deepcopy(context);cfg.requirement_route=None
    s=cases['actual']['systems'];b=s['photovoltaic_battery_subsystem']['calculation']
    r=result();r.update(configuration=cfg.model_dump(mode='json'),cases=cases,
        envelope_actual=dict(area_m2=0.,elements=[]))
    for row in cases.values():row['thermal'].update(annual_heating_need_kwh=8760.,annual_cooling_need_kwh=0.)
    mapped=protocol.energy_tables(r)
    assert mapped['B']['total_mwh']*1000==pytest.approx(b['annual']['delivered_kwh'])
    assert mapped['C']['total_mwh']*1000==pytest.approx(b['annual']['nonrenewable_primary_kwh'])
    assert sum(m['total_mwh'] for m in mapped['D']['monthly'])*1000==pytest.approx(b['annual']['delivered_kwh'])
    data=penb_document.prepare(r,cfg)
    summary=data['photovoltaic_battery_subsystem_summary']
    assert summary['allocated_delivered_kwh']-summary['terminal_delivered_kwh']==pytest.approx(summary['EPB_battery_loss_kwh'])
    assert not summary['calculation_accepted_by_summary'] and not summary['CSN_SOC_equation_claimed']
    assert not data['can_issue']


def test_production_battery_disclosure_renders_without_claiming_a_prescribed_SOC(context,tmp_path):
    from pathlib import Path
    from xml.sax.saxutils import escape
    import fitz
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph,SimpleDocTemplate
    from backend.penb_assessment_pdf import battery_subsystem_paragraphs
    record=context[2]['actual']['systems']['photovoltaic_battery_subsystem']
    lines=battery_subsystem_paragraphs(record)
    assert any('včetně ostatní' in line for line in lines)
    if 'Rebuild' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('Rebuild','/System/Library/Fonts/Supplemental/Arial.ttf'))
    style=ParagraphStyle('battery-G',fontName='Rebuild',fontSize=9,leading=13,spaceAfter=9)
    target=tmp_path/'battery-disclosure-regression.pdf'
    SimpleDocTemplate(str(target),pagesize=A4,leftMargin=46,rightMargin=46,
        topMargin=44,bottomMargin=58).build([Paragraph(escape(line),style) for line in
        ['Bateriový subsystém — regresní výřez, není vyhotovený PENB',*lines]])
    with fitz.open(target) as document:
        assert len(document)==1
        text=' '.join(document[0].get_text().split())
        assert 'nikoli předepsanou rovnici ČSN pro SOC' in text
        assert 'vstupů není výrobou FVE' in text
        assert 'loss_allocation_basis' in text
        for block in document[0].get_text('blocks'):
            assert block[0]>=45.9 and block[2]<=A4[0]-45.9
            assert block[1]>=43.9 and block[3]<=A4[1]-57.9
        document[0].get_pixmap(matrix=fitz.Matrix(1.5,1.5)).save(tmp_path/'battery-disclosure-regression.png')

