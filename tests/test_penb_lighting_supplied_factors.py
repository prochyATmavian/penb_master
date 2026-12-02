"""Source-bound hourly daylight accounting, not a geometric daylight oracle."""
from copy import deepcopy
from hashlib import sha256

import pytest

from backend import penb_climate, penb_profiles, penb_lighting as light
from backend import penb_lighting_acceptance as review
from backend import penb_reference_calculation as reference
from backend.models import Document, Room
from backend.penb_normative import Basis
from backend.penb_project_adapter import compile_project
from backend.penb_requirements import Route
from penb_examples import candidate


BASIS=Basis(title='SYNTHETIC externally supplied hourly daylight operands',
    edition='2026-10-28',sha256='a'*64,
    locator='Whole-zone area-weighted working-plane factor operands; no as-built or validated source generator claim')


@pytest.fixture(scope='module')
def operands():
    profile=penb_profiles.expand('Obyt2')
    weather=penb_climate.hourly()
    factors=light.SuppliedDaylightFactors(method='EN15193-1+A1:2021-supplied-hourly-FDS-FDC',
        purpose='actual',input_definition='daylight_portion_supply_factor_FDS_before_FDC_and_tD',
        external_daylight_method='EN15193-1+A1:2021-F9-ray-tracing',external_method_source_basis=BASIS,
        control_point=light.DaylightControlPoint(source_basis=BASIS,source_point_id='z-artificial-light-controller-01',point_role='artificial_light_control_reference_point_on_workplane',coordinate_frame='project_model_xy_m',x_m=5.,y_m=4.,height_m=.8),
        source_basis=BASIS,control_source_basis=BASIS,shading_source_basis=BASIS,
        time_basis='EN15193-Eq10-operating-times-before-FD-FO-FC',operating_time_source_basis=BASIS,
        source_zone_id='z',evaluated_area_m2=80.,working_plane_height_m=.8,
        spatial_basis='single_uniform_control_zone',climate_sha256=penb_climate.EXPECTED_SHA256,
        profile_sha256=profile['source']['profile_sha256'],
        calendar_sha256=profile['source']['calendar_sha256'],clock='MPO-2001-hour-ending-UTC+1-no-DST',
        hours=[light.DaylightFactorHour(month=int(w['month']),day=int(w['day']),hour_ending=int(w['hour_end']),
            daylight_supply_factor=.6 if w['illuminance_lx']>0 else 0.,
            daylight_control_factor=.8,daylight_time_fraction=.5 if w['illuminance_lx']>0 else 0.,
            night_time_fraction=.5 if w['illuminance_lx']>0 else 1.,
            required_illuminance_lx=float((h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0)))
            for h,w in zip(profile['hours'],weather)])
    parameters=light.Parameters(source_basis=BASIS,specific_power_w_m2_lx=.02,
        light_source_factor=1.2,maintenance_factor=.8,constant_illuminance_factor=.9,
        occupancy_control_factor=.8,occupancy_dependency='forced_one',daylight_method='declared_factors',
        controls_standby_power_w=0,emergency_charging_power_w=0)
    ref_factors=deepcopy(factors)
    ref_factors.purpose='reference'
    ref_factors.source_basis=BASIS.model_copy(update={'locator':'Independent common reference daylight calculation with prescribed reference optics and blind states'})
    for h in ref_factors.hours:
        if h.daylight_supply_factor:h.daylight_supply_factor=.4
    spec=light.ProjectLighting(parameters=parameters,daylight_basis=BASIS,daylight_factors=factors,reference_daylight_factors=ref_factors,
        absence_method='constant',constant_absence_factor=0)
    return spec,profile,weather


def test_distinct_FDS_FDC_and_day_fraction_are_applied_exactly_once(operands):
    spec,profile,weather=operands
    actual=light.project(spec,profile,weather,80.,.7)
    expected=[]
    for h,w in zip(profile['hours'],weather):
        required=(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0)
        remaining=.76 if w['illuminance_lx']>0 else 1.
        expected.append(80*.02*required*1.2*.9*remaining)
    assert [r['total_wh'] for r in actual['hourly']]==pytest.approx(expected,rel=2e-14,abs=1e-12)
    assert [r['internal_heat_wh'] for r in actual['hourly']]==pytest.approx([.7*x for x in expected])
    assert actual['supplied_daylight_factors']['external_daylight_algorithm_executed_by_this_engine'] is False
    assert actual['supplied_daylight_factors']['generated_daylight_geometry'] is False
    assert not actual['full_daylight_model_executed']


def test_hourly_reference_does_not_mistake_monthly_FD_for_FDC(operands):
    spec,profile,weather=operands
    actual=light.project(spec,profile,weather,80.,.7)
    ref=light.project(spec,profile,weather,80.,.8,reference=True,residential=True)
    assert [r['daylight_control_factor'] for r in spec.reference_daylight_factors.model_dump()['hours']]==[
        r['daylight_control_factor'] for r in spec.daylight_factors.model_dump()['hours']]
    for i,(h,w) in enumerate(zip(profile['hours'],weather)):
        required=(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0)
        assert ref['hourly'][i]['total_wh']==pytest.approx(80*.032*required*1.7*(.84 if w['illuminance_lx']>0 else 1.))


def test_reference_only_daylight_uses_one_source_without_actual_equipment(operands):
    spec,profile,weather=operands
    raw=spec.model_dump(mode='json',exclude={'daylight_factors'})
    raw['parameters']=dict(mode='assessed_as_reference',**spec.parameters.model_dump(exclude={
        'specific_power_w_m2_lx','light_source_factor','constant_illuminance_factor','occupancy_control_factor'}))
    selected=light.ProjectLighting.model_validate(raw)
    with pytest.raises(ValueError,match='vyžaduje referenční výpočet'):
        light.project(selected,profile,weather,80.,.8)
    result=light.project(selected,profile,weather,80.,.8,reference=True,residential=True)
    expected=light.project(spec,profile,weather,80.,.8,reference=True,residential=True)
    assert result['hourly']==expected['hourly']
    assert result['supplied_daylight_factors']['purpose']=='reference'
    raw['reference_daylight_factors']['purpose']='actual'
    with pytest.raises(ValueError,match='samostatně přiřazený účel'):
        light.ProjectLighting.model_validate(raw)


@pytest.mark.parametrize('field,value',[
    ('daylight_supply_factor',True),('daylight_supply_factor',float('nan')),
    ('daylight_supply_factor',1.01),('daylight_control_factor',-.1),
    ('daylight_time_fraction',1.1),('night_time_fraction',True),
    ('night_time_fraction',float('inf')),('month',True),('day',31.1)])
def test_factor_rows_reject_nonphysical_or_coerced_operands(operands,field,value):
    row=operands[0].daylight_factors.hours[0].model_dump()
    row[field]=value
    with pytest.raises(ValueError):light.DaylightFactorHour.model_validate(row)


@pytest.mark.parametrize('change',['short','duplicate','order','leap','operating_overlap'])
def test_time_axis_is_complete_ordered_nonleap_and_consistent(operands,change):
    raw=operands[0].daylight_factors.model_dump(mode='json')
    if change=='short':raw['hours'].pop()
    elif change=='duplicate':raw['hours'][1]=deepcopy(raw['hours'][0])
    elif change=='order':raw['hours'][6],raw['hours'][7]=raw['hours'][7],raw['hours'][6]
    elif change=='leap':raw['hours'][100]['month']=2;raw['hours'][100]['day']=29
    else:raw['hours'][0].update(daylight_time_fraction=.6,night_time_fraction=.6)
    with pytest.raises(ValueError):light.SuppliedDaylightFactors.model_validate(raw)


@pytest.mark.parametrize('change',['D','shading','missing','wrong_method'])
def test_factor_profile_cannot_be_combined_with_a_second_daylight_operator(operands,change):
    raw=operands[0].model_dump(mode='json')
    if change=='D':raw['unshaded_daylight_factor_percent']=1
    elif change=='shading':raw['shading_multiplier']=.5
    elif change=='missing':raw.pop('daylight_factors')
    else:raw['parameters']['daylight_method']='explicit_indoor_lux_shortfall'
    with pytest.raises(ValueError):light.ProjectLighting.model_validate(raw)


@pytest.mark.parametrize('change',['area','lux','source_clock','climate_night'])
def test_project_rejects_factors_from_a_different_physical_hour_or_requirement(operands,change):
    spec,profile,weather=deepcopy(operands)
    if change=='area':spec.daylight_factors.evaluated_area_m2=79.
    elif change=='lux':spec.daylight_factors.hours[0].required_illuminance_lx+=1.
    elif change=='source_clock':profile['hours'][0]['hour_ending']=2
    else:
        n=next(i for i,w in enumerate(weather) if w['illuminance_lx']==0)
        spec.daylight_factors.hours[n].daylight_supply_factor=.6
        spec.daylight_factors.hours[n].daylight_time_fraction=1.
    with pytest.raises(ValueError):light.project(spec,profile,weather,80.,.8)


def test_legacy_D0_serialization_does_not_gain_new_null_daylight_fields(operands):
    p=operands[0].parameters.model_copy(update={'daylight_method':'explicit_indoor_lux_shortfall'})
    spec=light.ProjectLighting(parameters=p,daylight_basis=BASIS,
        unshaded_daylight_factor_percent=0,shading_multiplier=1,
        absence_method='constant',constant_absence_factor=0)
    raw=spec.model_dump(mode='json')
    assert 'daylight_factors' not in raw
    assert 'reference_daylight_factors' not in raw
    assert raw['unshaded_daylight_factor_percent']==0
    assert raw['shading_multiplier']==1


@pytest.mark.parametrize('day,night,expected',[(0.,0.,0.),(.3,.2,.356),(.3,0.,.156),(0.,.2,.2)])
def test_explicit_off_time_is_not_silently_reclassified_as_night(operands,day,night,expected):
    spec,profile,weather=deepcopy(operands)
    n=next(i for i,(h,w) in enumerate(zip(profile['hours'],weather))
        if w['illuminance_lx']>0 and h['illuminance_lx'] and h['lighting_usage'])
    for factor_source in [spec.daylight_factors,spec.reference_daylight_factors]:
        factor_source.hours[n].daylight_time_fraction=day
        factor_source.hours[n].night_time_fraction=night
    result=light.project(spec,profile,weather,80.,.7)
    hour=result['hourly'][n]
    required=(profile['hours'][n]['illuminance_lx'] or 0)*(profile['hours'][n]['lighting_usage'] or 0)
    assert hour['whole_hour_daylight_factor']==pytest.approx(expected)
    assert hour['total_wh']==pytest.approx(80*.02*required*1.2*.9*expected)
    ref=light.project(spec,profile,weather,80.,.8,reference=True,residential=True)
    ref_coefficient=day*(1-.4*.8)+night
    assert ref['hourly'][n]['whole_hour_daylight_factor']==pytest.approx(ref_coefficient)
    assert ref['hourly'][n]['total_wh']==pytest.approx(80*.032*required*1.7*ref_coefficient)
    if day==night==0:
        assert spec.daylight_factors.hours[n].daylight_supply_factor==.6
        assert hour['total_wh']==hour['internal_heat_wh']==0


def test_explicit_night_duration_is_required_for_new_source_profile(operands):
    raw=operands[0].daylight_factors.model_dump(mode='json')
    raw['hours'][0].pop('night_time_fraction')
    with pytest.raises(ValueError):light.SuppliedDaylightFactors.model_validate(raw)


@pytest.mark.parametrize('change',['basis','missing_time_source','reference_day','reference_night'])
def test_operating_clock_definition_and_reference_inheritance_are_explicit(operands,change):
    raw=operands[0].model_dump(mode='json')
    if change=='basis':raw['daylight_factors']['time_basis']='native_post_daylight_response_status'
    elif change=='missing_time_source':raw['daylight_factors'].pop('operating_time_source_basis')
    else:
        i=next(n for n,h in enumerate(raw['reference_daylight_factors']['hours']) if h['daylight_time_fraction']>0)
        key='daylight_time_fraction' if change=='reference_day' else 'night_time_fraction'
        raw['reference_daylight_factors']['hours'][i][key]=.4
    with pytest.raises(ValueError):light.ProjectLighting.model_validate(raw)


def test_standalone_legacy_declared_factors_keep_implicit_night_behavior(operands):
    p=operands[0].parameters
    legacy=light.Hour(required_illuminance_lx=100,absence_factor=0,
        daylight_dependency_factor=.52,daylight_time_fraction=.3)
    assert 'night_time_fraction' not in legacy.model_dump(mode='json')
    request=light.Request(parameters=p,floor_area_m2=80,lighting_heat_fraction=.7,
        required_lux_includes_usage_and_area_factor_confirmed=True,hours=[legacy])
    assert light.calculate(request)['hourly'][0]['whole_hour_daylight_factor']==pytest.approx(.856)


def test_explicit_standalone_times_cannot_exceed_hour_or_mix_with_lux_approximation(operands):
    p=operands[0].parameters
    h=light.Hour(required_illuminance_lx=100,absence_factor=0,
        daylight_dependency_factor=.52,daylight_time_fraction=.6,night_time_fraction=.6)
    with pytest.raises(ValueError):light.Request(parameters=p,floor_area_m2=80,lighting_heat_fraction=.7,
        required_lux_includes_usage_and_area_factor_confirmed=True,hours=[h])
    p=p.model_copy(update={'daylight_method':'explicit_indoor_lux_shortfall'})
    h=light.Hour(required_illuminance_lx=100,absence_factor=0,indoor_daylight_lx=0,
        night_time_fraction=0)
    with pytest.raises(ValueError):light.Request(parameters=p,floor_area_m2=80,lighting_heat_fraction=.7,
        required_lux_includes_usage_and_area_factor_confirmed=True,hours=[h])


@pytest.mark.parametrize('change',['missing_reference','reference_purpose','monthly_FD_as_reference_control','wholehour_FDS','independent_spatial_means','missing_point','different_point','wrong_workplane','point_role','missing_external_method','caller_approval'])
def test_explicit_semantics_and_separate_reference_source_are_required(operands,change):
    raw=operands[0].model_dump(mode='json')
    if change=='missing_reference':raw.pop('reference_daylight_factors')
    elif change=='reference_purpose':raw['reference_daylight_factors']['purpose']='actual'
    elif change=='monthly_FD_as_reference_control':raw['reference_daylight_factors']['hours'][0]['daylight_control_factor']=1.
    elif change=='wholehour_FDS':raw['daylight_factors']['input_definition']='whole_hour_already_integrated_FDS'
    elif change=='independent_spatial_means':raw['daylight_factors']['spatial_basis']='independent_FDS_FDC_averages'
    elif change=='missing_point':raw['daylight_factors'].pop('control_point')
    elif change=='different_point':raw['reference_daylight_factors']['control_point']['x_m']=6.
    elif change=='wrong_workplane':raw['daylight_factors']['working_plane_height_m']=1.
    elif change=='point_role':raw['daylight_factors']['control_point']['point_role']='unrelated_window_DF_average'
    elif change=='missing_external_method':raw['daylight_factors'].pop('external_daylight_method')
    else:raw['daylight_factors']['normative_approved']=True
    with pytest.raises(ValueError):light.ProjectLighting.model_validate(raw)


@pytest.mark.parametrize('reference_only',[False,True])
def test_compiler_and_references_transfer_imported_factors_with_explicit_generator_limits(
        operands,reference_only,monkeypatch,tmp_path):
    spec,_,_=deepcopy(operands)
    doc=Document(id='supplied-lighting',name='SYNTHETIC external lighting result',
        rooms=[Room(id='z',name='SYNTHETIC opaque zone',polygon=[(0,0),(10,0),(10,8),(0,8)],
            height=2.7,floor_boundary='outdoors')])
    cfg=candidate(doc)
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='new_building_from_2022',exemptions_claimed=False)
    if reference_only:
        from backend import store
        original=b'{"lighting_project":null,"lighting_technical_specification":null,"zone":"z"}'
        basis=BASIS.model_copy(update={'sha256':sha256(original).hexdigest()})
        cfg.zones['z'].lighting_new_building_no_spec_basis=basis
        raw=spec.parameters.model_dump(exclude={
            'specific_power_w_m2_lx','light_source_factor','constant_illuminance_factor','occupancy_control_factor'})
        spec.parameters=light.ReferenceOnlyParameters(mode='assessed_as_reference',**raw)
        spec.daylight_factors=None
        doc.evidence=[dict(id='design-schedule',filename='design.json',kind='document',sha256=basis.sha256)]
        asset=tmp_path/'evidence'/doc.id/'design-schedule'/'design.json'
        asset.parent.mkdir(parents=True)
        asset.write_bytes(original)
        monkeypatch.setattr(store,'DATA',tmp_path)
    cfg.zones['z'].lighting_hourly=spec
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='nzeb_2022')
    audit=review.evaluate(cfg,compiled,refs)
    assert audit['scope']==review.SUPPLIED_FACTOR_SCOPE
    assert audit['zones'][0]['reasons']==[],audit
    assert audit['zones'][0]['actual_comparison']['first_different_hour'] is None
    assert audit['zones'][0]['reference_comparison']['first_different_hour'] is None
    assert audit['normative_reasons']==[]
    assert audit['selected_lighting_component_verified'], audit
    if reference_only:
        service=compiled['services']['zones']['z']
        assert service['lighting_kwh']==service['reference_lighting_kwh']
        assert audit['zones'][0]['supplied_daylight_source']['purpose']=='reference'
        from backend.penb_protocol_acceptance import lighting_rows
        row,=lighting_rows(dict(configuration=cfg.model_dump(mode='json')))
        assert row['supplied_daylight_factors']['purpose']=='reference'
        assert row['light_source_type']=='Referenční osvětlovací soustava dle vyhlášky'
    assert not audit['normative_no_daylight_component_verified']
    assert not audit['generated_daylight_geometry_verified']
    assert not audit['can_issue']


@pytest.mark.parametrize('change',['zone','climate','profile','calendar','reference_zone','reference_climate','reference_profile','reference_calendar'])
def test_source_identity_is_not_inferred_from_equal_annual_sums(operands,change):
    spec,_,_=deepcopy(operands)
    target=spec.reference_daylight_factors if change.startswith('reference_') else spec.daylight_factors
    field=change.replace('reference_','')
    if field=='zone':target.source_zone_id='another-zone'
    else:setattr(target,field+'_sha256','f'*64)
    doc=Document(id='supplied-source-binding',name='SYNTHETIC wrong daylight source identity',
        rooms=[Room(id='z',name='SYNTHETIC opaque zone',polygon=[(0,0),(10,0),(10,8),(0,8)],
            height=2.7,floor_boundary='outdoors')])
    cfg=candidate(doc)
    cfg.requirement_route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='new_building_from_2022',exemptions_claimed=False)
    cfg.zones['z'].lighting_hourly=spec
    compiled=compile_project(doc,cfg)
    refs=reference.build_references(compiled,cfg,requirement_regime='nzeb_2022')
    audit=review.evaluate(cfg,compiled,refs)
    assert not audit['supplied_hourly_daylight_accounting_verified']
    assert any('supplied_daylight_' in r for r in audit['zones'][0]['reasons'])

