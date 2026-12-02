"""Presentation arithmetic and reporting boundaries, not a PENB acceptance."""
from copy import deepcopy
import pytest

from backend import penb_protocol_acceptance as protocol


def result():
    uses = dict(heating=1200., cooling=0., ventilation=120., humidity=0., dhw=600., lighting=480.)
    matrix = dict(electricity={**uses, 'auxiliary': 0.})
    monthly = [dict(month=m, delivered_kwh=200., nonrenewable_primary_kwh=420.,
                    carriers=dict(electricity=200.), end_uses={k: v / 12 for k, v in uses.items()},
                    carrier_end_uses_kwh=dict(electricity={k: v / 12 for k, v in matrix['electricity'].items()}))
               for m in range(1, 13)]
    indicators = {k: dict(actual=1., reference=2., energy_class='A')
                  for k in ('nonrenewable_primary', 'mean_u', 'delivered') + protocol.END_USES}
    indicators['nonrenewable_primary'] = dict(actual=50.4, reference=40., energy_class='C')
    indicators['cooling'] = dict(actual=0., reference=10., energy_class=None, reason='§9(7): obytné zóny')
    systems = dict(carrier_end_uses_kwh=matrix,
                   primary_carrier_end_uses_kwh=dict(electricity={k: v * 2.1 for k, v in matrix['electricity'].items()}),
                   annual_delivered_kwh=2400., annual_nonrenewable_primary_kwh=5040.,
                   annual_primary_before_export_kwh=5040., export_credit_kwh=0.,
                   carriers=dict(electricity=2400.), end_uses=uses, monthly=monthly)
    return dict(energy_reference_area_m2=100., cases=dict(actual=dict(systems=systems,
                 thermal=dict(annual_heating_need_kwh=1000.))), indicators=dict(actual=indicators),
                 protocol=dict(requirement_assessment=dict(applicable=False, all_applicable_requirements_satisfied=None)))


def thermal():
    # One hand-balanced reporting dataset; no solver or normative fixture is
    # substituted.  The free/cooling modes have zero hours in this dataset.
    months = []
    for m, h in enumerate(protocol.MONTH_HOURS, 1):
        values = dict(transmission_loss_kwh=100., ventilation_loss_kwh=20.,
                      thermal_bridges_loss_kwh=10., internal_gains_kwh=15., solar_gains_kwh=5.,
                      air_furniture_storage_kwh=-2., heating_kwh=108., cooling_kwh=0.)
        zero = {k: 0. for k in values}
        months.append(dict(month=m, hours=h, **values, modes=dict(
            heating=dict(hours=h, **values), cooling=dict(hours=0, **zero), free=dict(hours=0, **zero))))
    return dict(annual_heating_need_kwh=1296., annual_cooling_need_kwh=0.,
                monthly_zone_balance=dict(zones=dict(zone=months)))


def test_bcd_map_units_totals_and_monthly_series_without_mutation():
    source = result()
    original = deepcopy(source)
    mapped = protocol.energy_tables(source)
    assert mapped['B']['total_mwh'] == pytest.approx(2.4)
    assert mapped['B']['total_kwh_m2_year'] == pytest.approx(24.)
    assert mapped['B']['matrix_mwh']['electricity']['dhw'] == pytest.approx(.6)
    assert mapped['B']['carrier_percent']['electricity'] == pytest.approx(100.)
    assert mapped['C']['net_total_mwh'] == pytest.approx(5.04)
    assert mapped['C']['net_total_kwh_m2_year'] == pytest.approx(50.4)
    assert mapped['D']['monthly'][0]['total_mwh'] == pytest.approx(.2)
    assert sum(m['total_mwh'] for m in mapped['D']['monthly']) == pytest.approx(mapped['B']['total_mwh'])
    assert mapped['data_available'] == dict(B=True, C=True, D=True)
    assert mapped['rendered'] is False
    assert mapped['calculation_methods_accepted'] is False
    assert source == original


def test_export_credit_is_retained_without_inventing_use_allocation():
    source = result()
    source['cases']['actual']['systems'].update(export_credit_kwh=100., annual_nonrenewable_primary_kwh=4940.)
    mapped = protocol.energy_tables(source)
    assert mapped['C']['total_mwh'] == pytest.approx(5.04)
    assert mapped['C']['net_total_mwh'] == pytest.approx(4.94)
    assert mapped['C']['export_credit_mwh'] == pytest.approx(.1)
    assert mapped['data_available']['C'] is False
    assert mapped['C']['net_carrier_and_use_allocation_required'] is True
    assert mapped['C']['net_pie_charts_available'] is False


@pytest.mark.parametrize('change', ['annual', 'month', 'duplicate', 'missing', 'auxiliary', 'nan'])
def test_inconsistent_or_missing_energy_values_are_rejected(change):
    source = result()
    s = source['cases']['actual']['systems']
    if change == 'annual':
        s['annual_delivered_kwh'] += 1
    elif change == 'month':
        s['monthly'][0]['carrier_end_uses_kwh']['electricity']['heating'] += 1
    elif change == 'duplicate':
        s['monthly'][-1]['month'] = 11
    elif change == 'missing':
        del s['carrier_end_uses_kwh']['electricity']['dhw']
    elif change == 'auxiliary':
        s['carrier_end_uses_kwh']['electricity']['auxiliary'] = 10
    else:
        s['carrier_end_uses_kwh']['electricity']['dhw'] = float('nan')
    with pytest.raises(ValueError):
        protocol.energy_tables(source)


def test_graphic_uses_classification_reference_and_preserves_absent_cooling_class():
    source = result()
    source['requirement_indicators'] = dict(nonrenewable_primary=dict(reference=500.))
    mapped = protocol.graphic_data(source)
    assert mapped['indicators']['nonrenewable_primary']['upper_bounds']['A'] == pytest.approx(32.)
    assert mapped['indicators']['nonrenewable_primary']['energy_class'] == 'C'
    assert mapped['indicators']['heating_need']['value'] == 10.
    assert mapped['indicators']['cooling']['energy_class'] is None
    assert '§9(7)' in mapped['indicators']['cooling']['reason']
    assert mapped['carrier_mwh']['electricity'] == 2.4
    assert mapped['photograph_required_only_if_available'] is True
    assert 'signature' in mapped['specialist_fields_to_leave_blank']
    assert mapped['can_issue'] is False


def test_no_fake_percentages_for_zero_total():
    source = result()
    s = source['cases']['actual']['systems']
    for field in ('carrier_end_uses_kwh', 'primary_carrier_end_uses_kwh'):
        s[field] = {k: {u: 0. for u in row} for k, row in s[field].items()}
    for field in ('annual_delivered_kwh', 'annual_nonrenewable_primary_kwh', 'annual_primary_before_export_kwh'):
        s[field] = 0.
    s['carriers'] = dict(electricity=0.)
    s['end_uses'] = {k: 0. for k in s['end_uses']}
    for month in s['monthly']:
        month.update(delivered_kwh=0., nonrenewable_primary_kwh=0., carriers=dict(electricity=0.),
                     end_uses={k: 0. for k in s['end_uses']}, carrier_end_uses_kwh=deepcopy(s['carrier_end_uses_kwh']))
    assert protocol.energy_tables(source)['B']['carrier_percent']['electricity'] is None
    assert protocol.graphic_data(source)['carrier_percent']['electricity'] is None


def test_active_mode_balances_retain_storage_instead_of_reclassifying_it_as_gain():
    source = thermal()
    original = deepcopy(source)
    mapped = protocol.active_mode_balance(source, 100.)
    assert mapped['annual']['heating']['air_furniture_storage_kwh'] == -24.
    assert mapped['annual']['heating']['internal_gains_kwh'] == 180.
    assert mapped['annual']['heating']['heating_kwh'] == 1296.
    assert mapped['heating_need_kwh_m2_year'] == 12.96
    assert mapped['monthly']['heating'][0]['zone_hours'] == 744
    assert mapped['storage_reassigned_to_gains'] is False
    assert mapped['utilized_gain_factors_computed'] is False
    assert mapped['counterfactual_run_required_by_this_helper'] is False
    assert source == original


@pytest.mark.parametrize('change', ['storage', 'annual', 'missing_mode', 'month', 'hours', 'nonfinite'])
def test_active_mode_corruption_or_incomplete_year_cannot_pass(change):
    source = thermal()
    m = source['monthly_zone_balance']['zones']['zone'][0]
    if change == 'storage':
        m['modes']['heating']['air_furniture_storage_kwh'] = 0.
    elif change == 'annual':
        source['annual_heating_need_kwh'] += 1
    elif change == 'missing_mode':
        del m['modes']['free']
    elif change == 'month':
        source['monthly_zone_balance']['zones']['zone'][-1]['month'] = 11
    elif change == 'hours':
        m['modes']['heating']['hours'] -= 1
    else:
        m['modes']['heating']['solar_gains_kwh'] = float('inf')
    with pytest.raises(ValueError):
        protocol.active_mode_balance(source, 100.)


def test_mode_sums_are_zone_hours_not_elapsed_building_hours():
    source = thermal()
    source['monthly_zone_balance']['zones']['second'] = deepcopy(source['monthly_zone_balance']['zones']['zone'])
    source['annual_heating_need_kwh'] *= 2
    mapped = protocol.active_mode_balance(source, 200.)
    assert mapped['monthly']['heating'][0]['zone_hours'] == 1488
    assert mapped['heating_need_kwh_m2_year'] == 12.96


def test_two_graphic_pages_are_actual_data_with_units_and_blank_specialist(tmp_path):
    import fitz
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, PageBreak
    from reportlab.lib.pagesizes import A4
    from pathlib import Path
    from backend.penb_assessment_pdf import GraphicSummary

    fonts = Path('/System/Library/Fonts/Supplemental')
    for name, filename in [('Rebuild', 'Arial.ttf'), ('RebuildBold', 'Arial Bold.ttf')]:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(fonts / filename)))
    data = result()
    data.update(project_name='Ověření grafických stran', configuration=dict(address='Testovací budova'))
    tables = protocol.energy_tables(data)
    graphic = protocol.graphic_data(data)
    target = tmp_path / 'graphics.pdf'
    width = A4[0] - 92
    SimpleDocTemplate(str(target), pagesize=A4, leftMargin=46, rightMargin=46,
                      topMargin=44, bottomMargin=58).build([
                          GraphicSummary(data, graphic, tables, 1, width), PageBreak(),
                          GraphicSummary(data, graphic, tables, 2, width)])
    with fitz.open(target) as document:
        assert len(document) == 2
        text = '\n'.join(page.get_text() for page in document)
        assert 'PRACOVNÍ GRAFICKÝ SOUHRN PENB' in text
        assert '50,4 kWh/(m²·rok)' in text
        assert '2,400 MWh/rok' in text
        assert 'B / dle účelu' in text
        assert 'C / dle energonositele' in text
        assert 'Pracovní třída: C' in text
        assert 'Evidence: ____________________' in text
        assert 'nelze vydat jako ověřený PENB' in text
        assert '78/2013' not in text
        for page in document:
            assert page.rect.width == pytest.approx(A4[0])
            assert page.rect.height == pytest.approx(A4[1])
            # Actual text must remain within the symmetric A4 content frame.
            for block in page.get_text('blocks'):
                assert block[0] >= 46 - .1
                assert block[2] <= A4[0] - 46 + .1
                assert block[1] >= 44 - .1
                assert block[3] <= A4[1] - 58 + .1


def test_f_preserves_whole_window_u_and_separates_ground_equivalent():
    source=dict(configuration=dict(constructions=dict(window=dict(u_w_m2k=1.1),floor=dict(u_w_m2k=.3)),
        reference_un20=dict(window=1.5,floor=.45),thermal_bridge_delta_u=.02),
        envelope_actual=dict(area_m2=12,mean_u_w_m2k=.5,elements=[
            dict(id='window',zone_id='z',construction='window',boundary='Outdoors',area_m2=2,u_assessed_w_m2k=1.1),
            dict(id='floor',zone_id='z',construction='floor',boundary='Ground',area_m2=10,u_assessed_w_m2k=.15)]),
        envelope_reference=dict(elements=[dict(id='window',u_assessed_w_m2k=1.05),dict(id='floor',u_assessed_w_m2k=.12)]))
    rows=protocol.envelope_table(source)['rows']
    assert rows[0]['construction_u_w_m2k']==1.1
    assert rows[0]['reference_construction_u_w_m2k']==1.05
    assert rows[0]['design_indoor_temperature_c'] is None
    assert rows[1]['construction_u_w_m2k']==.3
    assert rows[1]['coupled_equivalent_u_w_m2k']==.15
    assert rows[1]['reference_construction_u_w_m2k'] is None
    assert rows[1]['ratio_actual_to_reference'] is None


def test_lighting_presentation_selects_the_parameters_that_produced_hourly_energy():
    from backend import penb_lighting
    basis=dict(title='Explicit lighting control regression operands',edition='2026-10-25',
               sha256='0'*64,locator='Independent one-hour lighting energy boundary')
    explicit=penb_lighting.ProjectLighting.model_validate(dict(parameters=dict(source_basis=basis,
        specific_power_w_m2_lx=.032,light_source_factor=1.1,maintenance_factor=.9,
        constant_illuminance_factor=.95,occupancy_control_factor=.9,occupancy_dependency='standard_piecewise',
        daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0.,emergency_charging_power_w=0.),
        daylight_basis=basis,unshaded_daylight_factor_percent=2.,shading_multiplier=.5,
        absence_method='profile_occupancy',constant_absence_factor=None))
    actual=penb_lighting.calculate(penb_lighting.Request(parameters=explicit.parameters,floor_area_m2=100.,
        lighting_heat_fraction=.8,required_lux_includes_usage_and_area_factor_confirmed=True,
        hours=[penb_lighting.Hour(required_illuminance_lx=500.,absence_factor=.3,indoor_daylight_lx=100.)]))
    expected_wh=100*.032*500*1.1*(.8/.9)*.95*.8*.8
    assert actual['hourly'][0]['total_wh']==pytest.approx(expected_wh)
    use=dict(lighting_w_m2_lx=.9,lighting_source_factor=9.,lighting_daylight_factor=.123,
             lighting_hourly=explicit.model_dump(mode='json'))
    source=dict(configuration=dict(zones=dict(Z1=use)),lighting_audit=dict(Z1=dict(actual=actual)))
    original=deepcopy(source)
    row=protocol.lighting_rows(source)[0]
    assert row['active_choice']=='explicit_hourly'
    assert row['lighting_w_m2_lx']==.032
    assert row['source_factor']==1.1
    assert row['maintenance_factor']==.9
    assert row['constant_illuminance_factor']==.95
    assert row['occupancy_control_factor']==.9
    assert row['occupancy_dependency']=='standard_piecewise'
    assert row['absence_method']=='profile_occupancy'
    assert row['unshaded_daylight_factor_percent']==2.
    assert row['shading_multiplier']==.5
    assert row['daylight_factor'] is None
    assert row['ignored_legacy_inputs']['lighting_source_factor']==9.
    # The displayed active controls reproduce the actual component energy;
    # conflicting stored legacy values cannot be presented as its operands.
    displayed_wh=100*row['lighting_w_m2_lx']*500*row['source_factor']*(.8/row['maintenance_factor'])*row['constant_illuminance_factor']*.8*.8
    assert displayed_wh==pytest.approx(actual['hourly'][0]['total_wh'])
    use.update(lighting_w_m2_lx=.8,lighting_source_factor=8.,lighting_daylight_factor=.456)
    changed=protocol.lighting_rows(source)[0]
    assert {k:v for k,v in row.items() if k!='ignored_legacy_inputs'}=={k:v for k,v in changed.items() if k!='ignored_legacy_inputs'}
    assert original['configuration']['zones']['Z1']['lighting_source_factor']==9.


def test_legacy_lighting_presentation_keeps_its_used_constant_branch():
    source=dict(configuration=dict(zones=dict(Z1=dict(lighting_w_m2_lx=.032,
        lighting_source_factor=1.7,lighting_daylight_factor=.8,lighting_hourly=None))))
    row=protocol.lighting_rows(source)[0]
    assert row['active_choice']=='legacy_constant'
    assert row['source_factor']==1.7
    assert row['lighting_w_m2_lx']==.032
    assert row['daylight_method']=='constant_multiplier'
    assert row['daylight_factor']==.8
    assert row['unshaded_daylight_factor_percent'] is None
    assert row['occupancy_dependency'] is None
    assert row['maintenance_factor'] is None
