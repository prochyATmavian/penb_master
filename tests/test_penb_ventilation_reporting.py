"""Actual ventilation operands in JSON/PDF G; no annual or method promotion."""
from copy import deepcopy
from pathlib import Path

import pytest

from backend import penb_protocol_acceptance as protocol
from backend.penb_assessment_models import ZoneUse
from backend.penb_assessment_pdf import ventilation_recovery_cell
from backend.penb_supply_air import PrescribedPassiveSupplyProfile
from test_penb_passive_heat_recovery import component,reference_settings,BASIS


def prescribed():
    return PrescribedPassiveSupplyProfile.model_validate(dict(method='externally_prescribed_passive_balanced_supply',
        source_basis=BASIS,applicability_basis=BASIS,role='actual',zone_id='Z1',climate_sha256='0'*64,
        calendar='hourly_nonleap_2001_no_DST',warmup='repeat_final_744_hours',supply_temperature_c=[10.]*8760,
        eligible_flow_m3_h=[60.]*8760,unrecovered_flow_m3_h=0.,passive_sensible_only=True,balanced_supply_extract=True,
        active_coils=False,humidity_treatment=False,adiabatic_cooling=False,recirculation=False,
        fan_heat_treatment='excluded_by_documented_boundary',duct_heat_transfer='none_documented',
        upstream_zone_temperature_coupling='external_prescribed_not_evaluated',applicability_scope='fixed_boundary_for_all_thermal_variants'))


def source(choice,scalar=0.):
    use=ZoneUse(profile_id='Adm1',mechanical_ventilation=True,heat_recovery_efficiency=scalar)
    if choice=='predictive':use.passive_balanced_heat_recovery=component(eta=.75)
    if choice=='prescribed':use.ventilation_supply_profile=prescribed()
    # Independent reference parameters are deliberately different; none is
    # the actual component's nominal efficiency or a source for its display.
    return dict(configuration=dict(zones={'Z1':use.model_dump(mode='json')},
        reference_passive_balanced_heat_recovery={'classification':{'Z1':reference_settings(eta=.25).model_dump(mode='json')},
                                                'requirement':{'Z1':reference_settings(eta=.5).model_dump(mode='json')}}))


@pytest.mark.parametrize('scalar',[0.,.42])
def test_legacy_keeps_its_scalar_including_a_real_zero(scalar):
    data=source('legacy',scalar);before=deepcopy(data);row=protocol.ventilation_rows(data)[0]
    assert row['heat_recovery_active_choice']=='legacy_scalar'
    assert row['declared_heat_recovery_efficiency']==scalar
    assert row['nominal_component_heat_recovery_efficiency'] is None
    assert row['ignored_legacy_heat_recovery_efficiency'] is None
    assert row['heat_recovery_source_basis'] is None
    assert ventilation_recovery_cell(row)==f'{scalar:.3f}'.replace('.',',')
    assert data==before


def test_passive_reports_actual_design_parameter_and_its_own_basis_not_legacy_or_reference():
    data=source('predictive');before=deepcopy(data);row=protocol.ventilation_rows(data)[0]
    assert row['heat_recovery_active_choice']=='predictive_passive_component'
    assert row['declared_heat_recovery_efficiency'] is None
    assert row['ignored_legacy_heat_recovery_efficiency']==0.
    assert row['nominal_component_heat_recovery_efficiency']==.75
    assert row['heat_recovery_source_basis']==data['configuration']['zones']['Z1']['passive_balanced_heat_recovery']['source_basis']
    assert row['heat_recovery_applicability_basis']==data['configuration']['zones']['Z1']['passive_balanced_heat_recovery']['applicability_basis']
    assert row['heat_recovery_parameter_label']=='Jmenovitá/návrhová η pasivní komponenty'
    assert ventilation_recovery_cell(row)=='Návrhová η komponenty: 0,750'
    changed=deepcopy(data);changed['configuration']['zones']['Z1']['passive_balanced_heat_recovery']['design_temperature_efficiency']=.6
    assert ventilation_recovery_cell(protocol.ventilation_rows(changed)[0])=='Návrhová η komponenty: 0,600'
    assert data==before


def test_prescribed_supply_keeps_eta_unknown_instead_of_reusing_unused_scalar():
    data=source('prescribed',.42);before=deepcopy(data);row=protocol.ventilation_rows(data)[0]
    assert row['heat_recovery_active_choice']=='externally_prescribed_supply'
    assert row['declared_heat_recovery_efficiency'] is None
    assert row['nominal_component_heat_recovery_efficiency'] is None
    assert row['ignored_legacy_heat_recovery_efficiency']==.42
    assert row['heat_recovery_source_basis']==prescribed().source_basis.model_dump(mode='json')
    assert ventilation_recovery_cell(row)=='Předepsaná Tsup; η nezadána'
    assert data==before


def test_systems_table_uses_the_same_selected_actual_ventilation_row():
    from test_penb_equipment_metadata import configuration,report
    cfg=configuration();zid=next(iter(cfg['zones']));cfg['zones'][zid]['mechanical_ventilation']=True
    cfg['zones'][zid]['passive_balanced_heat_recovery']=component(eta=.75).model_dump(mode='json')
    data=report(cfg);before=deepcopy(data);table=protocol.systems_table(data)
    row=next(r for r in table['ventilation'] if r['zone_id']==zid)
    assert row['nominal_component_heat_recovery_efficiency']==.75
    assert row['declared_heat_recovery_efficiency'] is None
    assert not table['calculation_methods_accepted'] and not table['can_issue']
    assert data==before


@pytest.mark.parametrize('mutation',['overlap','missing_basis','nan','wrong_prescribed_role','wrong_zone'])
def test_invalid_new_branch_context_is_not_rendered_as_a_legacy_zero(mutation):
    data=source('predictive' if mutation in ['overlap','missing_basis','nan'] else 'prescribed');use=data['configuration']['zones']['Z1']
    if mutation=='overlap':use['ventilation_supply_profile']=prescribed().model_dump(mode='json')
    if mutation=='missing_basis':del use['passive_balanced_heat_recovery']['source_basis']
    if mutation=='nan':use['passive_balanced_heat_recovery']['design_temperature_efficiency']=float('nan')
    if mutation=='wrong_prescribed_role':
        use['ventilation_supply_profile']['role']='classification_reference'
        use['ventilation_supply_profile']['reference_heating_recovery_efficiency']=.3
    if mutation=='wrong_zone':use['ventilation_supply_profile']['zone_id']='other'
    with pytest.raises(ValueError):protocol.ventilation_rows(data)


@pytest.mark.parametrize('choice,expected',[('legacy','0,000'),('predictive','Návrhová η komponenty: 0,750'),
    ('prescribed','Předepsaná Tsup; η nezadána')])
def test_selected_G_cell_actually_renders_with_its_numeric_or_unknown_meaning(tmp_path,choice,expected):
    import fitz
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Table
    data=source(choice);row=protocol.ventilation_rows(data)[0]
    # This is the exact cell formatter called by the full G renderer; no
    # calculation is rerun or faked to exercise typography/active selection.
    text=ventilation_recovery_cell(row);assert text==expected
    font='VentilationReportingTest';path=Path('/System/Library/Fonts/Supplemental/Arial.ttf')
    if font not in pdfmetrics.getRegisteredFontNames():pdfmetrics.registerFont(TTFont(font,str(path)))
    style=ParagraphStyle('cell',fontName=font,fontSize=8,leading=10)
    target=tmp_path/'G-ventilation.pdf'
    SimpleDocTemplate(str(target)).build([Table([[Paragraph('Účinnost ZZT / význam',style)],[Paragraph(text,style)]],colWidths=[120])])
    with fitz.open(target) as doc:
        rendered=' '.join(' '.join(p.get_text().split()) for p in doc)
    assert expected in rendered


def test_explicitly_disabled_mechanical_service_keeps_display_not_applicable():
    data=source('legacy',.42);data['configuration']['zones']['Z1']['mechanical_ventilation']=False
    row=protocol.ventilation_rows(data)[0]
    assert not row['present'] and ventilation_recovery_cell(row)=='—'
