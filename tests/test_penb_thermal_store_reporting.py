"""Conditional source-valued reporting, not main method or PENB acceptance.

160L/2kW/80C are declared fixture operands; Hsto=1W/K is AUTHORED and
explicitly not a measured/manufacturer parameter of the user's tank.
"""
from copy import deepcopy
import math
import pytest
from fastapi.testclient import TestClient
from backend import penb_document,penb_thermal_store_project as project
from backend.penb_assessment_pdf import (thermal_preheater_paragraphs,
    thermal_preheater_capacity_rows,photovoltaic_storage_scope_sentence,battery_subsystem_paragraphs)
from test_penb_thermal_store_project import spec,BASIS


@pytest.fixture(scope='module')
def record():
    r=project.calculate(spec(),[.5]*8760,[20.]*8760,[10.]*8760,10.,60.)
    factor=4.18*50/3600
    # Explicit original and residual source-proof clocks, not a new water use.
    r.update(actual_dhw_l={'Z1':[.5/factor]*8760},
        residual_virtual_dhw_l={'Z1':[0.]*8760},actual_water_profiles_unchanged=True)
    return r


def test_summary_distinguishes_AC_useful_heat_signed_room_and_water_clocks(record):
    original=deepcopy(record);s=penb_document.thermal_preheater_summary(record)
    assert s['volume_l']==160 and s['heater_ac_power_kw']==2 and s['heater_off_c']==80
    assert s['heat_loss_w_k']==1 and 'not a real product' in s['loss_basis']['locator']
    assert s['annual_heater_ac_input_kwh']==pytest.approx(.56*8760)
    assert s['annual_useful_preheat_kwh']==pytest.approx(.5*8760)
    assert s['annual_signed_water_to_room_kwh']==pytest.approx(.06*8760)
    assert s['actual_dhw_annual_l_by_zone']['Z1']>0
    assert s['residual_virtual_dhw_annual_l_by_zone']=={'Z1':0.}
    assert s['actual_dhw_profile_sha256']!=s['residual_virtual_dhw_profile_sha256']
    assert s['actual_water_profiles_unchanged']
    assert s['signed_room_heat_is_internal_transfer_not_PV_generation']
    assert s['residual_virtual_litres_are_not_actual_water_consumption']
    assert s['useful_preheat_is_not_a_PV_origin_energy_meter']
    assert not s['calculation_accepted_by_summary'] and not s['can_issue']
    assert record==original


def test_negative_room_transfer_is_preserved_without_PV_relabelling():
    r=project.calculate(spec(),[.5]*8760,[20.]*8760,[0.]*8760,10.,60.)
    s=penb_document.thermal_preheater_summary(r)
    assert s['annual_heater_ac_input_kwh']==0
    assert s['annual_room_to_water_gain_kwh']>0
    assert s['annual_signed_water_to_room_kwh']<0
    assert s['annual_recoverable_to_room_kwh']==s['annual_signed_water_to_room_kwh']
    assert s['signed_room_heat_is_internal_transfer_not_PV_generation']
    assert s['actual_dhw_annual_l_by_zone'] is None
    assert not s['actual_water_profiles_unchanged']


def test_actual_prepare_adds_only_selected_summary_and_keeps_incomplete_protocol(record,monkeypatch):
    from test_penb_document_envelope_gate import fixture
    result,cfg=fixture(monkeypatch,temperature=20.)
    unselected=penb_document.prepare(result,cfg)
    assert 'photovoltaic_thermal_preheater_summary' not in unselected
    result['cases']['actual']['systems']['photovoltaic_thermal_store']=record
    selected=penb_document.prepare(result,cfg)
    assert selected['photovoltaic_thermal_preheater_summary']==penb_document.thermal_preheater_summary(record)
    assert selected['annual_delivered_by_carrier_and_use_kwh']==unselected['annual_delivered_by_carrier_and_use_kwh']
    assert selected['sections']==unselected['sections']
    assert not selected['can_generate_complete_unsigned_penb'] and not selected['can_issue']


def test_selected_disclosure_never_says_preheater_unused(record):
    lines=thermal_preheater_paragraphs(record)
    text=' '.join(lines)
    for phrase in ['MethodB','Skutečný AC vstup','vnitřní tepelný přenos',
            'nikoli nová výroba FVE','Skutečný profil odběru vody','virtuální litry',
            'nepřijímá celý PENB','not a real product']:
        assert phrase in text
    selected=photovoltaic_storage_scope_sentence({'photovoltaic_thermal_store':record})
    assert 'zásobník TV má samostatnou bilanci' in selected
    assert 'předehřev nejsou' not in selected and 'předehřev se nepoužije' not in selected
    combined=photovoltaic_storage_scope_sentence(dict(photovoltaic_thermal_store=record,
        photovoltaic_battery_subsystem={'present':True}))
    assert 'Bateriový subsystém' in combined and 'zásobník TV' in combined
    battery=dict(input=dict(spec={key:BASIS for key in ['source_basis','dispatch_control_basis','loss_allocation_basis']}))
    assert 'přebytkový tepelný předehřev a benefit přetoků se v této větvi nepoužijí' not in ' '.join(
        battery_subsystem_paragraphs(battery,thermal_preheater_used=True))
    assert 'Baterie a přebytkový předehřev nejsou' in photovoltaic_storage_scope_sentence({})


@pytest.mark.parametrize('path',['/api/penb/schema','/api/penb/assessment-schema'])
def test_public_main_schema_uses_current_source_contract(path,monkeypatch):
    from backend.app import app
    from backend import store
    def noDB(*args,**kwargs):pytest.fail('Reporting schema must not enter a project DB')
    monkeypatch.setattr(store,'connect',noDB)
    response=TestClient(app,base_url='http://127.0.0.1:8765').get(path)
    assert response.status_code==200
    c=response.json()['photovoltaic_thermal_preheater']
    assert c==project.contract() and c['configuration_path']=='pv.thermal_preheater'
    assert c['residual_virtual_litres_are_not_actual_water_consumption']
    assert not c['can_issue']


def test_production_paragraphs_and_capacity_table_render_actual_regression_PDF(record,tmp_path):
    from pathlib import Path
    from xml.sax.saxutils import escape
    import fitz
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph,SimpleDocTemplate,Table,TableStyle,Spacer
    if 'Rebuild' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('Rebuild','/System/Library/Fonts/Supplemental/Arial.ttf'))
    style=ParagraphStyle('thermal-G',fontName='Rebuild',fontSize=9,leading=13,spaceAfter=9)
    shown=lambda value:f'{value:g}'.replace('.',',')
    capacity=thermal_preheater_capacity_rows(record,shown)
    assert ['Objem vody','160 l'] in capacity
    assert ['Skutečný jmenovitý AC příkon patrony','2 kW'] in capacity
    assert ['Ztrátový činitel zásobníku Hsto','1 W/K'] in capacity
    story=[Paragraph('Regresní výřez: předřazený zásobník - není vyhotovený PENB',style),
        Paragraph('160 l, 2 kW a 80 °C jsou testovací vstupy; Hsto=1 W/K je autorská testovací hodnota, nikoli doložený parametr skutečného výrobku.',style)]
    cells=[[Paragraph(escape(v),style) for v in row] for row in capacity]
    table=Table(cells,colWidths=[325,178]);table.setStyle(TableStyle([
        ('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),5),
        ('RIGHTPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),2)]))
    story.extend([table,Spacer(1,9)])
    story.extend(Paragraph(escape(line),style) for line in thermal_preheater_paragraphs(record))
    target=tmp_path/'thermal-preheater-disclosure-regression.pdf'
    SimpleDocTemplate(str(target),pagesize=A4,leftMargin=46,rightMargin=46,
        topMargin=44,bottomMargin=52).build(story)
    with fitz.open(target) as document:
        assert len(document)<=2
        text=' '.join(' '.join(page.get_text().split()) for page in document)
        for phrase in ['160 l','2 kW','80 °C','autorská testovací hodnota',
                'nikoli doložený parametr','nikoli nová výroba FVE','virtuální litry','not a real product']:
            assert phrase in text
        assert 'Baterie a přebytkový předehřev nejsou' not in text
        for n,page in enumerate(document):
            for block in page.get_text('blocks'):
                assert block[0]>=45.9 and block[2]<=A4[0]-45.9
                assert block[1]>=43.9 and block[3]<=A4[1]-51.9
            page.get_pixmap(matrix=fitz.Matrix(1.5,1.5)).save(tmp_path/f'thermal-preheater-disclosure-page{n+1}.png')
