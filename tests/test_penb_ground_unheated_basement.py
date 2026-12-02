"""Whole unheated basement generation and role-specific main compilation."""
from copy import deepcopy
import pytest
from backend import penb_ground_unheated_basement as u,penb_project_adapter as a,penb_reference_calculation as r
from backend import penb_ground_basement,penb_ground_property_package as p
from backend.penb_assessment_models import Assessment
from backend.models import demo_document
from penb_examples import candidate
from test_penb_ground import basement
from test_penb_ground_property_package import BASIS


def fixture():
    d=demo_document('SYNTHETIC norm unheated basement');d.rooms=d.rooms[:1]
    c=candidate(d);c.stair_mixing_air_changes=0;c.zone_coupling='uncoupled_iso52016'
    c.heating.recoverable_distribution_fraction=0;c.hot_water.recoverable_loss_fraction=0
    c.reference_selection_policy='source_checked_geometry'
    compiled=a.compile_project(d,c);floor=next(e for e in compiled['envelope'] if e['boundary']=='Ground')
    b=basement(operation='unheated',area_m2=floor['area_m2'],exposed_perimeter_m=18.,
        ceiling_u_w_m2k=floor['u_w_m2k'],above_ground_wall_height_m=.5,above_ground_wall_u_w_m2k=.6,
        basement_volume_m3=floor['area_m2']*2.5,basement_air_changes_h=.3,ventilation_air_capacity_wh_m3k=.34,
        perimeter_bridge_w_mk=0.,thickness_internal_resistance_m2k_w=None)
    films=dict(own_m2k_w=.17,basement_side_m2k_w=.17,source_basis=BASIS)
    item=u.Input(id='whole-unheated-basement',zone_id=floor['zone_id'],surface_id=floor['id'],
        source_basis=BASIS,geometry_basis=BASIS,basement=b,actual_ceiling_films=films,
        reference_ceiling_films={'classification':films,'requirement':films})
    return d,c,item


def test_prepares_actual_and_reference_Uub_C4_F2_and_compiles_main_path():
    d,c,item=fixture();before=d.model_dump_json();result=u.prepare(d,c,[item])
    assert result['annual_solver_calls']==result['numerical_field_solver_calls']==0
    assert d.model_dump_json()==before and not result['current_document_modified']
    raw=c.model_dump(mode='json');raw.update(result['configuration_fragment']);cfg=Assessment.model_validate(raw)
    compiled=a.compile_project(d,cfg);case=compiled['actual'];zone=case.zones[0]
    assert len([s for s in zone.surfaces if s.boundary=='ground'])==1
    assert zone.ground.ground_property_method=='ISO13370-7.4-unheated-basement'
    element=next(e for e in compiled['reference_elements'] if e['id']==item.surface_id)
    assert element['boundary']=='IndirectGround' and element['adjacent']=='unheated_external'
    assert r.geometry_selections(compiled,cfg)[item.surface_id].adjacent=='unheated_external'
    p.build_for_zone(zone,calculation_role='actual')
    from backend.penb_assessment_calc import reference as build_main_reference
    reference_case,reference_limits=build_main_reference(compiled,cfg)
    reference=dict(case=reference_case,limits=reference_limits)
    p.build_for_zone(reference['case'].zones[0],calculation_role='classification')
    actual=result['source_audit_by_role']['actual'][item.zone_id]
    other=result['source_audit_by_role']['classification'][item.zone_id]
    assert actual['source_input']['ceiling_u_w_m2k']==item.basement.ceiling_u_w_m2k
    assert other['source_input']['ceiling_u_w_m2k']==reference['limits'][item.surface_id]
    assert actual['Uub_w_m2k']!=other['Uub_w_m2k']
    pkg=zone.ground_source_packages[0]
    # Independent equation19 resistor network; the basement is in series
    # with its one ceiling, never an extra parallel U on every wall.
    steady=actual['steady'];hi=item.basement.area_m2*item.basement.ceiling_u_w_m2k
    he=sum(steady[k] for k in ['floor_ground_w_k','wall_ground_w_k','wall_outdoor_w_k','ventilation_w_k'])
    expected_H=1/(1/hi+1/he)
    assert pkg.area_m2*pkg.u_ground_w_m2k==pytest.approx(expected_H)
    source=penb_ground_basement.calculate(penb_ground_basement.Basement.model_validate(actual['source_input']))
    for row,expected in zip(pkg.monthly,source['monthly']):
        assert row.whole_scope_ground_heat_flow_w==expected['heat_flow_w']
        assert row.virtual_temperature_c==pytest.approx(row.internal_temperature_c-expected['heat_flow_w']/expected_H)
    assert not actual['aggregate_Uub_assigned_to_basement_walls']
    assert not result['whole_PENB_accepted']


@pytest.mark.parametrize('damage',['wrong_area','wrong_ceiling_U','heated_operation','duplicate_domain','legacy_reference'])
def test_mismatched_or_aggregate_reuse_fails(damage):
    d,c,item=fixture();items=[item]
    if damage=='wrong_area':item.basement.area_m2+=1
    elif damage=='wrong_ceiling_U':item.basement.ceiling_u_w_m2k+=.1
    elif damage=='heated_operation':item.basement.operation='heated'
    elif damage=='duplicate_domain':items.append(item.model_copy(deep=True))
    elif damage=='legacy_reference':c.reference_selection_policy='declared_legacy'
    with pytest.raises(ValueError):u.prepare(d,c,items)
