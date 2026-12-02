"""Independent air/operative thermostat circuits, not vendor fitted values."""
import copy

import pytest
from pydantic import ValidationError

from backend import epb_building as building, penb_hourly as hourly
from backend.penb_temperature_control import TemperatureControl
from test_epb_building import analytic_case, BASIS
from test_penb_hourly import case as outdoor_case


def selected(raw, kinds):
    for zone, kind in zip(raw['zones'], kinds):
        zone['temperature_control'] = dict(kind=kind, source_basis=BASIS)
    return building.Building.model_validate(raw)


@pytest.mark.parametrize('coupling', ['simultaneous_research', 'annex_d_iterated'])
def test_air_control_independent_two_room_resistance_network_every_hour(coupling):
    raw = analytic_case().model_dump(mode='json')
    raw['partition_coupling'] = coupling
    result = building.calculate(selected(raw, ['air', 'air']), include_hourly=True)
    # 25 W/K convection on each face, 5 W/K solid: wall R=0.28 K/W.
    # Heat across wall=(20-16)/0.28=100/7 W, distinct from operative control.
    for row in result['hourly']:
        a, b = (row['zones'][z] for z in ['Z1', 'Z2'])
        for actual, expected in [(a['power_w'], 1500/7), (b['power_w'], 1020/7),
                (a['air_temperature_c'], 20), (b['air_temperature_c'], 16),
                (a['radiant_temperature_c'], 136/7), (b['radiant_temperature_c'], 116/7),
                (a['operative_temperature_c'], 138/7), (b['operative_temperature_c'], 114/7),
                (a['controlled_temperature_c'], 20), (b['controlled_temperature_c'], 16)]:
            assert actual == pytest.approx(expected, abs=1e-7)
    assert result['maximum_whole_zone_balance_error_w'] < 1e-7
    assert result['maximum_partition_balance_error_w'] < 1e-7
    assert all(z['unmet_heating_hours'] == 0 for z in result['zones'])


def test_mixed_control_is_zone_specific_and_default_is_unchanged():
    raw = analytic_case().model_dump(mode='json')
    assert all('temperature_control' not in z for z in raw['zones'])
    before = building.calculate(building.Building.model_validate(raw), include_hourly=True)
    explicit = building.calculate(selected(copy.deepcopy(raw), ['operative', 'operative']), include_hourly=True)
    assert before['annual_balance'] == explicit['annual_balance']
    for old, new in zip(before['hourly'], explicit['hourly']):
        for zid in ['Z1', 'Z2']:
            assert old['zones'][zid] == {k:v for k,v in new['zones'][zid].items() if k!='controlled_temperature_c'}
    mixed = building.calculate(selected(copy.deepcopy(raw), ['air', 'operative']), include_hourly=True)
    for row in mixed['hourly']:
        assert row['zones']['Z1']['air_temperature_c'] == pytest.approx(20, abs=1e-8)
        assert row['zones']['Z2']['operative_temperature_c'] == pytest.approx(16, abs=1e-8)
        assert row['zones']['Z2']['air_temperature_c'] != pytest.approx(16)


def test_single_zone_air_control_and_cooling_report_physical_operative():
    raw = outdoor_case()
    raw['temperature_control'] = dict(kind='air', source_basis=BASIS)
    result = hourly.calculate(hourly.HourlyZone.model_validate(raw))
    powers = [h['power_w'] for h in result['hourly']]
    assert min(powers) < 0 < max(powers)
    for source, row in zip(raw['hours'][744:], result['hourly']):
        q = row['power_w']
        if 0 < q < raw['heating_capacity_w']:
            assert row['air_temperature_c'] == pytest.approx(source['heating_setpoint_c'], abs=1e-8)
        elif -raw['cooling_capacity_w'] < q < 0:
            assert row['air_temperature_c'] == pytest.approx(source['cooling_setpoint_c'], abs=1e-8)
        assert row['controlled_temperature_c'] == row['air_temperature_c']
        assert row['operative_temperature_c'] == pytest.approx((row['air_temperature_c']+row['radiant_temperature_c'])/2, abs=1e-12)
    assert result['maximum_whole_zone_balance_error_w'] < 1e-7


def test_selection_cannot_silently_omit_evidence_or_use_unknown_quantity():
    with pytest.raises(ValidationError):
        TemperatureControl(kind='air')
    with pytest.raises(ValidationError):
        TemperatureControl(kind='surface', source_basis=BASIS)


def test_project_compilation_and_both_reference_purposes_keep_declared_control():
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_models import Assessment
    from backend.penb_reference_calculation import build_reference
    from penb_examples import candidate
    document = demo_document('control-project-compile')
    cfg = candidate(document)
    zid = next(iter(cfg.zones))
    cfg.zones[zid].temperature_control = TemperatureControl(kind='air', source_basis=BASIS)
    cfg = Assessment.model_validate(cfg.model_dump(mode='python'))
    compiled = compile_project(document, cfg)
    actual = next(z for z in compiled['actual'].zones if z.id==zid)
    assert actual.temperature_control == cfg.zones[zid].temperature_control
    assert compiled['services']['zones'][zid]['temperature_control']['kind'] == 'air'
    for purpose in ['classification','requirement']:
        ref = build_reference(compiled,cfg,purpose=purpose,requirement_regime='nzeb_2022')
        zone = next(z for z in ref['case'].zones if z.id==zid)
        assert zone.temperature_control == actual.temperature_control
        assert zone.temperature_control is not actual.temperature_control
        assert [h.heating_setpoint_c for h in zone.hours] == [h.heating_setpoint_c for h in actual.hours]


def test_capacity_limited_air_shortfall_is_measured_against_air_not_operative():
    raw = analytic_case(heat_b=50).model_dump(mode='json')
    result = building.calculate(selected(raw,['air','air']),include_hourly=True)
    second = next(z for z in result['zones'] if z['id']=='Z2')
    assert second['unmet_heating_hours'] == 8760
    shortfall = max(16-row['zones']['Z2']['air_temperature_c'] for row in result['hourly'])
    assert second['maximum_heating_shortfall_k'] == pytest.approx(shortfall,abs=1e-9)


def test_previous_surface_branch_uses_selected_air_temperature():
    raw = analytic_case().model_dump(mode='json')
    raw['partition_coupling'] = 'annex_d_previous_surface'
    result = building.calculate(selected(raw,['air','air']),include_hourly=True)
    for row in result['hourly']:
        assert row['zones']['Z1']['controlled_temperature_c'] == pytest.approx(20,abs=1e-8)
        assert row['zones']['Z2']['controlled_temperature_c'] == pytest.approx(16,abs=1e-8)
    assert result['maximum_whole_zone_balance_error_w'] < 1e-7


def test_research_single_zone_secant_branch_controls_air_and_reports_operative():
    from backend import epb_research
    raw=outdoor_case();raw.update(method='EPB-Center-3.00-research',
        scope='single_zone_sensible_with_slab_and_internal_mass',
        temperature_control=dict(kind='air',source_basis=BASIS))
    result=epb_research.calculate(epb_research.Zone.model_validate(raw),include_hourly=True)
    for h,row in zip(raw['hours'][744:],result['hourly']):
        if 0 < row['power_w'] < raw['heating_capacity_w']:
            assert row['air_temperature_c']==pytest.approx(h['heating_setpoint_c'],abs=1e-7)
        assert row['operative_temperature_c']==pytest.approx((row['air_temperature_c']+row['radiant_temperature_c'])/2,abs=1e-12)
    assert result['maximum_whole_zone_balance_error_w']<1e-7


def test_new_active_air_choice_cannot_be_promoted_by_legacy_method_acceptance():
    from backend.models import demo_document
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_calc import verification_gaps
    from penb_examples import candidate
    doc=demo_document('control-readiness')
    cfg=candidate(doc);zid=next(iter(cfg.zones))
    cfg.zones[zid].temperature_control=TemperatureControl(kind='air',source_basis=BASIS)
    compiled=compile_project(doc,cfg)
    gaps=verification_gaps(cfg,compiled)
    row=next(g for g in gaps if g['id']=='temperature_control.'+zid)
    assert row['scope']=='engine' and row['status']=='unverified'
    cfg.zones[zid].heating_enabled=False;cfg.zones[zid].cooling_enabled=False
    assert not any(g['id'].startswith('temperature_control.') for g in verification_gaps(cfg,compile_project(doc,cfg)))
