"""Documented site elevation: independent arithmetic and real project inputs.

These synthetic checks establish implementation behavior, not complete Czech
normative acceptance or a newly accepted vendor comparison tolerance.
"""
from decimal import Decimal,localcontext

import pytest

from backend import epb_building,penb_air_properties as air,penb_reference_calculation as refs
from backend.models import demo_document
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from penb_examples import candidate


BASIS=dict(title='Synthetic surveyed building-site elevation',edition='Independent test2026',
    sha256='a'*64,locator='Declared building site, not the weather-station elevation')


def declared(height):
    return air.SiteAirProperties(method=air.METHOD,altitude_m=height,source_basis=BASIS)


def independent_density(height):
    with localcontext() as context:
        context.prec=50
        density=Decimal('1.204')*(Decimal(1)-Decimal('0.00651')*Decimal(height)/Decimal(288))**Decimal('4.255')
        return float(density),float(density*Decimal(1006)/Decimal(3600))


@pytest.mark.parametrize('height',[-500,0,300,600,9000])
def test_density_and_unrounded_heat_capacity_against_decimal_arithmetic(height):
    density,capacity=independent_density(height)
    result=air.calculate(declared(height))
    assert result['density_kg_m3']==pytest.approx(density,rel=2e-15)
    assert result['air_capacity_wh_m3k']==pytest.approx(capacity,rel=2e-15)
    assert result['specific_heat_j_kgk']==1006
    assert result['source_basis']==BASIS
    assert not result['bounds_are_normative']
    assert not result['volumetric_flows_rescaled']
    assert not result['weather_station_altitude_used']
    assert not result['full_normative_acceptance']


def test_unknown_altitude_is_not_a_declared_zero_site():
    missing=air.calculate(None);zero=air.calculate(declared(0))
    assert missing['air_capacity_wh_m3k']==zero['air_capacity_wh_m3k']==.3364511111111111
    assert missing['altitude_m'] is None and missing['source_basis'] is None
    assert not missing['site_altitude_declared'] and zero['site_altitude_declared']
    assert 'not established' in missing['limitation']


def test_missing_source_wrong_method_and_nonphysical_or_coerced_values_fail():
    raw=declared(300).model_dump(mode='json')
    for field in ['method','source_basis']:
        bad=dict(raw);bad.pop(field)
        with pytest.raises(ValueError):air.SiteAirProperties.model_validate(bad)
    for height in [-500.01,9000.01,float('nan'),float('inf'),'300',True]:
        with pytest.raises(ValueError):air.SiteAirProperties.model_validate(dict(raw,altitude_m=height))
    with pytest.raises(ValueError):air.SiteAirProperties.model_validate(dict(raw,method='EN16798-7:2017-table-11-altitude'))
    with pytest.raises(ValueError):air.SiteAirProperties.model_validate(dict(raw,weather_station_altitude_m=300))
    changed=declared(300);changed.altitude_m=10000
    with pytest.raises(ValueError):air.calculate(changed)


@pytest.fixture(scope='module')
def compiled_cases():
    doc=demo_document('site-altitude-thermal-properties')
    cfg=candidate(doc)
    # Include both natural and mechanical background ventilation. Heat
    # recovery is already represented by the compiler, independently of rho.
    first=next(iter(cfg.zones.values()))
    first.mechanical_ventilation=True;first.heat_recovery_efficiency=.6
    legacy=compile_project(doc,cfg)
    changed=cfg.model_copy(deep=True);changed.air_properties=declared(600)
    high=compile_project(doc,changed)
    return doc,cfg,legacy,changed,high


def test_compiler_changes_all_zone_coefficients_without_changing_physical_flow(compiled_cases):
    _,_,legacy,_,high=compiled_cases
    expected=independent_density(600)[1]
    assert high['services']==legacy['services']
    for before,after in zip(legacy['actual'].zones,high['actual'].zones):
        assert before.air_capacity_wh_m3k==air.LEGACY_AIR_CAPACITY_WH_M3K
        assert after.air_capacity_wh_m3k==pytest.approx(expected,rel=2e-15)
        assert before.hours==after.hours
    audit=high['air_properties_audit']
    assert set(audit['applied_zone_ids'])=={z.id for z in high['actual'].zones}
    assert audit['source_basis']==BASIS and audit['altitude_m']==600
    assert audit['separate_pressure_network_unchanged']
    assert not audit['volumetric_flows_rescaled']
    assert not legacy['air_properties_audit']['site_altitude_declared']


def test_both_independent_references_inherit_site_property_once(compiled_cases):
    _,cfg,legacy,changed,high=compiled_cases
    before_actual=high['actual'].model_dump_json()
    old=refs.build_references(legacy,cfg,requirement_regime='nzeb_2022')
    new=refs.build_references(high,changed,requirement_regime='nzeb_2022')
    assert set(new)=={'classification','requirement'}
    assert new['classification']['case'] is not new['requirement']['case']
    for purpose,row in new.items():
        assert row['case'].zones[0] is not high['actual'].zones[0]
        for a,b in zip(old[purpose]['case'].zones,row['case'].zones):
            assert b.air_capacity_wh_m3k==high['actual'].zones[0].air_capacity_wh_m3k
            assert a.hours==b.hours
        assert [x.flow_m3_h for x in row['case'].air_links]==[x.flow_m3_h for x in old[purpose]['case'].air_links]
    assert high['actual'].model_dump_json()==before_actual


def test_zero_altitude_keeps_legacy_coefficient_and_hourly_payload(compiled_cases):
    doc,cfg,legacy,_,_=compiled_cases
    zero=cfg.model_copy(deep=True);zero.air_properties=declared(0)
    result=compile_project(doc,zero)
    for a,b in zip(legacy['actual'].zones,result['actual'].zones):
        assert a.air_capacity_wh_m3k==b.air_capacity_wh_m3k
        assert a.hours==b.hours
    restored=Assessment.model_validate_json(cfg.model_dump_json())
    assert restored.air_properties is None
    assert compile_project(doc,restored)['actual'].model_dump_json()==legacy['actual'].model_dump_json()


def test_real_open_passage_uses_same_capacity_without_rescaling_mixing(compiled_cases):
    doc,cfg,_,_,_=compiled_cases
    opened=doc.model_copy(deep=True)
    opened.zoning=dict(virtual_boundaries=[dict(id='declared-air-passage',status='air',
        zone_ids=['living','bedroom'],points=[(6,0),(6,4)])])
    before=compile_project(opened,cfg)
    high=cfg.model_copy(deep=True);high.air_properties=declared(600)
    after=compile_project(opened,high)
    assert len(after['actual'].air_links)==1
    link=after['actual'].air_links[0]
    assert link.flow_m3_h==before['actual'].air_links[0].flow_m3_h
    assert link.air_capacity_wh_m3k==air.calculate(high.air_properties)['air_capacity_wh_m3k']
    for row in refs.build_references(after,high,requirement_regime='nzeb_2022').values():
        assert row['case'].air_links==after['actual'].air_links


def network(cfg,capacity):
    ids=list(cfg.zones);a,b=ids[:2]
    return dict(method='iso52016_one_way_airflow',source_basis=BASIS,air_capacity_wh_m3k=capacity,
        transfers=[dict(id='physical-transfer',source_zone=a,target_zone=b,flow_m3_h=30)],
        outdoor_supply_m3_h={z:30 if z==a else 0 for z in ids},
        outdoor_exhaust_m3_h={z:30 if z==b else 0 for z in ids})


def test_directed_network_retains_its_independent_source_and_requires_consistency(compiled_cases):
    doc,cfg,_,changed,_=compiled_cases
    raw=changed.model_dump(mode='json')
    raw['directed_airflow']=network(cfg,.33)
    with pytest.raises(ValueError,match='samostatně deklarovat shodnou'):Assessment.model_validate(raw)
    capacity=independent_density(600)[1]
    raw['directed_airflow']=network(cfg,capacity)
    matched=Assessment.model_validate(raw)
    result=compile_project(doc,matched)
    assert result['actual'].directed_airflow.model_dump(mode='json')==raw['directed_airflow']
    audit=result['air_properties_audit']['directed_airflow']
    assert audit['consistency_checked'] and not audit['declared_coefficient_overwritten']
    # Both references retain the explicit network and coefficient; no hidden
    # source-height scaling of its transferred, supply or exhaust volumes.
    for ref in refs.build_references(result,matched,requirement_regime='nzeb_2022').values():
        assert ref['case'].directed_airflow==result['actual'].directed_airflow
    raw['air_properties']=None
    raw['directed_airflow']=network(cfg,.33)
    assert Assessment.model_validate(raw).directed_airflow.air_capacity_wh_m3k==.33
    # In-process mutation cannot evade the compiler's validation boundary.
    matched.directed_airflow.air_capacity_wh_m3k=.33
    with pytest.raises(ValueError,match='samostatně deklarovat shodnou'):compile_project(doc,matched)


def test_pressure_combination_is_explicitly_unresolved_and_legacy_branch_stays_available(compiled_cases):
    from backend.penb_pressure_airflow import reference_density,Envelope
    from test_penb_pressure_density import altitude,case
    _,_,_,changed,_=compiled_cases
    pressure=altitude(case(),600)['envelope']
    raw=changed.model_dump(mode='json');z=next(iter(raw['zones'].values()))
    z['infiltration_air_changes']=0
    z['pressure_infiltration']=dict(envelope=pressure,wind_speed_multiplier=1,wind_basis=BASIS,
        balanced_background_flows_only_confirmed=True)
    with pytest.raises(ValueError,match='ISO52016 /288 a EN16798 /293'):Assessment.model_validate(raw)
    raw['air_properties']=None
    preserved=Assessment.model_validate(raw)
    assert preserved.zones[next(iter(preserved.zones))].pressure_infiltration.envelope.altitude_density.altitude_m==600
    # The separate pressure calculation retains its source /293 equation.
    assert reference_density(Envelope.model_validate(pressure))==1.204*(1-.00651*600/293)**4.255


def test_independent_ventilation_only_operator_zero_to_600m():
    from test_epb_building import analytic_case
    powers=[]
    for height in [0,600]:
        case=analytic_case()
        for z in case.zones:
            z.air_capacity_wh_m3k=air.calculate(declared(height))['air_capacity_wh_m3k']
            for h in z.hours:h.airflow_m3_h=100;h.heating_setpoint_c=20
        # Both zones are at20°C and the only external heat transfer is the
        # declared100m³/h ventilation against0°C. The common wall has no flux.
        result=epb_building.calculate(case,include_hourly=True)
        expected=100*20*independent_density(height)[1]
        assert all(row['zones']['Z1']['power_w']==pytest.approx(expected,abs=1e-7) for row in result['hourly'])
        assert result['annual_heating_need_kwh']==pytest.approx(2*expected*8.760,abs=1e-7)
        assert result['maximum_whole_zone_balance_error_w']<1e-7
        powers.append(result['hourly'][-1]['zones']['Z1']['power_w'])
    assert powers[1]/powers[0]==pytest.approx(independent_density(600)[0]/independent_density(0)[0],abs=1e-12)


def test_source_audit_reaches_preview_normal_calculate_and_compact(compiled_cases):
    from backend import penb_assessment as workflow,penb_assessment_calc as calc
    from backend.penb_assessment_models import PreviewRequest
    doc,_,_,changed,_=compiled_cases
    cfg=changed.model_copy(deep=True)
    cfg.include_sensitivity=False;cfg.include_gain_attribution=False
    compiled=compile_project(doc,cfg)
    expected=compiled['air_properties_audit']
    schema=workflow.schema()['configuration']
    assert schema['properties']['air_properties']['default'] is None
    assert set(schema['$defs']['SiteAirProperties']['required'])=={'method','altitude_m','source_basis'}
    preview=workflow.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))
    assert preview['air_properties_audit']==expected
    assert preview['configuration']['air_properties']==cfg.air_properties.model_dump(mode='json')
    # Real thermal/system calculation and existing compact transport; no
    # project persistence, vendor target or acceptance switch is involved.
    result=calc.calculate(compiled,cfg)
    assert result['air_properties_audit']==expected
    assert workflow.compact(result)['air_properties_audit']==expected
    for row in result['cases'].values():
        assert all(z.air_capacity_wh_m3k==expected['air_capacity_wh_m3k'] for z in row['physical_input'].zones)
