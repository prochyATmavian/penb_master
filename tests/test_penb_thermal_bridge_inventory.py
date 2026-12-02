"""Focused source/schema, compiler and design-H checks; no annual E2E run."""
from copy import deepcopy
import math
import pytest
from backend import penb_thermal_bridge_inventory as b
from backend import penb_assessment_calc as calc, penb, penb_protocol_acceptance, penb_workflow
from backend.penb_assessment_models import Assessment
from backend.penb_project_adapter import compile_project
from backend.penb_reference_calculation import build_reference
from backend.penb_envelope import aggregate
from backend.models import demo_document
from penb_examples import candidate
from test_penb_bridge_results import linear_input, point_input, BASIS
from test_penb_workflow import supplied


def test_omissions_change_the_actual_envelope_and_hourly_input_without_changing_reference():
    doc=demo_document('SYNTHETIC complete exterior envelope for the 2% check')
    doc.rooms=doc.rooms[:1]
    doc.rooms[0].floor_boundary='outdoors'
    baseline=candidate(doc)
    prepared=compile_project(doc,baseline)
    source=next(e['source_ids'][0] for e in prepared['envelope']
        if e['zone_id']=='living' and e['boundary']=='Outdoors' and e['construction_kind']=='wall')
    raw=baseline.model_dump(mode='json')
    details=inventory(source)
    linear,point=details['details']
    linear.update(source=dict(method='documented-linear-psi',source_basis=BASIS,
        dimension_system='internal',psi_w_mk=.2),element_u_bindings={})
    point.update(source=dict(method='documented-point-chi',source_basis=BASIS,
        dimension_system='internal',chi_w_k=.005),element_u_bindings={})
    raw.update(thermal_bridge_delta_u=0.,detailed_thermal_bridges=details,
        envelope_design=dict(source_basis=BASIS,outdoor_temperature_c=-15,zone_temperatures_c={'living':20.}))
    full=Assessment.model_validate(raw)
    full_model=compile_project(doc,full)
    full_actual=calc.envelope_indicator(full_model,full_model['actual'],configuration=full)
    details['omitted_detail_ids']=['isolated-intersection']
    reduced=Assessment.model_validate(raw)
    reduced_model=compile_project(doc,reduced)
    reduced_actual=calc.envelope_indicator(reduced_model,reduced_model['actual'],configuration=reduced)
    assert full_model['actual'].zones[0].thermal_bridges_w_k==pytest.approx(.61)
    assert reduced_model['actual'].zones[0].thermal_bridges_w_k==pytest.approx(.60)
    assert full_actual['htr_w_k']-reduced_actual['htr_w_k']==pytest.approx(.01)
    assert full_actual['mean_u_w_m2k']-reduced_actual['mean_u_w_m2k']==pytest.approx(.01/full_actual['area_m2'])
    audit=reduced_actual['thermal_bridge_omission_audit']
    assert audit['assessed_htr_before_omission_w_k']==pytest.approx(full_actual['htr_w_k'])
    assert audit['absolute_impact_fraction']==pytest.approx(.01/full_actual['htr_w_k'])
    assert audit['omitted_detail_ids']==['isolated-intersection']
    for purpose in ('classification','requirement'):
        full_ref=build_reference(full_model,full,purpose=purpose)
        reduced_ref=build_reference(reduced_model,reduced,purpose=purpose)
        assert full_ref['case'].zones[0].thermal_bridges_w_k==reduced_ref['case'].zones[0].thermal_bridges_w_k
        full_env=calc.envelope_indicator(full_model,full_ref['case'],reference_u=full_ref['limits'],configuration=full)
        reduced_env=calc.envelope_indicator(reduced_model,reduced_ref['case'],reference_u=reduced_ref['limits'],configuration=reduced)
        assert full_env==reduced_env
    section_f=penb_protocol_acceptance.envelope_table(dict(configuration=reduced.model_dump(mode='json'),
        envelope_actual=reduced_actual,envelope_reference=reduced_env))
    assert section_f['thermal_bridges_w_k']==pytest.approx(.60)
    assert section_f['thermal_bridge_omission_audit']==audit

    missing_design=dict(raw,envelope_design=None)
    with pytest.raises(ValueError,match='návrhové okrajové podmínky'):
        compile_project(doc,Assessment.model_validate(missing_design))
    point['source']['chi_w_k']=100.
    with pytest.raises(ValueError,match='pod 2 %'):
        compile_project(doc,Assessment.model_validate(raw))


@pytest.mark.parametrize(('values','retained_h','valid'), [
    ([1.99],98.01,True), ([2.],98.,False), ([2.01],97.99,False),
    ([.8,-.7],100.,True), ([1.1,-1.1],100.,False), ([1.1,1.1],97.8,False),
])
def test_omission_threshold_is_strict_and_applies_to_the_combined_absolute_impact(values,retained_h,valid):
    inventory=dict(terms=[dict(id=str(i),conductance_w_k=value,included_in_model=False,
        zone_id='z',source_surface_ids=['face']) for i,value in enumerate(values)])
    envelope=dict(htr_w_k=retained_h,elements=[dict(zone_id='z',boundary='Outdoors',
        included_in_area=True,source_ids=['face'])])
    if valid:
        result=b.verify_omissions(inventory,envelope)
        assert result['absolute_omitted_w_k']==pytest.approx(math.fsum(map(abs,values)))
    else:
        with pytest.raises(ValueError,match='pod 2 %'):
            b.verify_omissions(inventory,envelope)


def inventory(surface='wall-source',zone='living'):
    return dict(method='source-bound-exterior-psi-chi-inventory',source_basis=BASIS,
        dimension_system='internal',model_dimension_convention_basis=BASIS,
        complete_exterior_detail_survey_basis=BASIS,no_duplicate_ground_or_element_corrections_basis=BASIS,
        details=[dict(id='lintel',kind='linear',zone_id=zone,source_surface_ids=[surface],
            actual_geometry_applicability_basis=BASIS,boundary='outdoors',
            counted_in_element_U_or_other_detail=False,length_m=3.,source=linear_input(),element_u_bindings={'wall':surface}),
            dict(id='isolated-intersection',kind='point',zone_id=zone,source_surface_ids=[surface],
                actual_geometry_applicability_basis=BASIS,boundary='outdoors',
                counted_in_element_U_or_other_detail=False,count=2,source=point_input(),element_u_bindings={'wall':surface})])


def configured():
    doc=demo_document('SYNTHETIC exterior detail transfer, not a building acceptance')
    cfg=candidate(doc);compiled=compile_project(doc,cfg)
    exterior=next(e for e in compiled['envelope'] if e['zone_id']=='living' and e['boundary']=='Outdoors' and e['construction_kind']=='wall')
    raw=cfg.model_dump(mode='json')
    raw.update(thermal_bridge_delta_u=0.,detailed_thermal_bridges=inventory(exterior['source_ids'][0]))
    for detail in raw['detailed_thermal_bridges']['details']:
        source=detail['source']
        if detail['kind']=='linear':
            source['sections'][0]['u_w_m2k']=.8;source['l2d_w_mk']=1.8
        else:
            source['areas'][0]['u_w_m2k']=.8;source['l3d_w_k']=1.11
    return doc,Assessment.model_validate(raw)


def test_exact_residual_inventory_uses_metres_and_point_counts_once():
    raw=inventory();before=deepcopy(raw);result=b.calculate(raw)
    # L2D .8 - .3*2 = .2 W/(m K); L3D 1.31 - 1*1 - .1*3 = .01 W/K.
    assert result['thermal_bridges_w_k']==pytest.approx(.2*3+.01*2)
    assert result['conductance_by_zone_w_k']==pytest.approx({'living':.62})
    assert raw==before and not result['negative_terms_clamped']


def test_declared_values_and_negative_residuals_have_no_silent_clamp():
    raw=inventory()
    raw['details'][0]['source']=dict(method='documented-linear-psi',source_basis=BASIS,
        dimension_system='internal',psi_w_mk=-.1)
    raw['details'][0]['element_u_bindings']={}
    raw['details'][1]['source']=dict(method='documented-point-chi',source_basis=BASIS,
        dimension_system='internal',chi_w_k=.03)
    raw['details'][1]['element_u_bindings']={}
    assert b.calculate(raw)['thermal_bridges_w_k']==pytest.approx(-.24)


@pytest.mark.parametrize('mutation',[
    lambda r:r['details'].append(deepcopy(r['details'][0])),
    lambda r:r['details'][0]['source'].update(dimension_system='external'),
    lambda r:r['details'][0].update(boundary='ground'),
    lambda r:r['details'][0].update(counted_in_element_U_or_other_detail=True),
    lambda r:r['details'][1].update(count=1.5),
    lambda r:r['details'][1].update(count=True),
    lambda r:r['details'][1].update(count=0),
    lambda r:r['details'][0].update(source_surface_ids=['duplicate','duplicate']),
    lambda r:r.pop('complete_exterior_detail_survey_basis'),
    lambda r:r.update(omitted_detail_ids=['not-surveyed']),
    lambda r:r.update(omitted_detail_ids=['lintel','lintel']),
    lambda r:r.update(details=[]),
])
def test_bad_inventory_is_not_relabelled_as_a_complete_detail_survey(mutation):
    r=inventory();mutation(r)
    with pytest.raises(ValueError):b.calculate(r)


def test_bound_bridge_terms_reach_actual_nodal_input_and_reference_is_independent():
    doc,cfg=configured();compiled=compile_project(doc,cfg)
    actual=compiled['actual']
    assert {z.id:z.thermal_bridges_w_k for z in actual.zones}==pytest.approx(
        {'living':.62,'bedroom':0.,'study':0.})
    assert compiled['actual_thermal_bridge_inventory']['actual_source_faces_checked']
    ref=build_reference(compiled,cfg,purpose='classification')
    for zone in ref['case'].zones:
        expected=.014*math.fsum(s.area_m2 for s in zone.surfaces if s.boundary!='adiabatic')
        assert zone.thermal_bridges_w_k==pytest.approx(expected)
        assert zone.thermal_bridges_basis is None
    assert {z.id:z.thermal_bridges_w_k for z in actual.zones}['living']==pytest.approx(.62)
    indicator=calc.envelope_indicator(compiled,actual,configuration=cfg)
    assert indicator['thermal_bridges_w_k']==pytest.approx(.62)
    assert indicator['htr_w_k']==pytest.approx(indicator['htr_constructions_w_k']+.62)
    assert indicator['delta_U_is_equivalent_for_reporting_only']


@pytest.mark.parametrize('bad_target',['unknown','ground','wrong_zone'])
def test_missing_wrong_or_ground_faces_cannot_enter_the_outdoor_air_port(bad_target):
    doc,cfg=configured();raw=cfg.model_dump(mode='json')
    base=compile_project(doc,candidate(doc))
    entry=raw['detailed_thermal_bridges']['details'][0]
    if bad_target=='unknown':entry['source_surface_ids']=['not-in-this-revision']
    elif bad_target=='ground':entry['source_surface_ids']=[next(e for e in base['envelope'] if e['boundary']=='Ground')['source_ids'][0]]
    else:entry['zone_id']='bedroom'
    entry['element_u_bindings']={k:entry['source_surface_ids'][0] for k in entry['element_u_bindings']}
    with pytest.raises(ValueError,match='venkovní|neznámou'):compile_project(doc,Assessment.model_validate(raw))


def test_signed_total_requires_sourced_dimensions_and_positive_complete_transmission():
    doc,cfg=configured();raw=cfg.model_dump(mode='json')
    row=raw['detailed_thermal_bridges']['details'][0]
    row['source']=dict(method='documented-linear-psi',source_basis=BASIS,
        dimension_system='internal',psi_w_mk=-.1)
    row['element_u_bindings']={}
    actual=compile_project(doc,Assessment.model_validate(raw))['actual']
    zone=next(z for z in actual.zones if z.id=='living')
    assert zone.thermal_bridges_w_k==pytest.approx(-.28)
    unbound=zone.model_dump(mode='json');unbound.pop('thermal_bridges_basis')
    with pytest.raises(ValueError,match='Záporný'):type(zone).model_validate(unbound)
    row['source']['psi_w_mk']=-1000
    with pytest.raises(ValueError,match='nekladný'):compile_project(doc,Assessment.model_validate(raw))


def test_design_H_and_mean_U_use_signed_details_rather_than_zero_area_allowance():
    elements=[dict(area_m2=20.,u_assessed_w_m2k=.3,reduction_b=1.)]
    result=aggregate(elements,0.,detailed_bridge_conductance_w_k=-.4)
    assert result['htr_w_k']==pytest.approx(5.6)
    assert result['mean_u_w_m2k']==pytest.approx(.28)
    assert result['thermal_bridge_delta_u']==pytest.approx(-.02)
    with pytest.raises(ValueError):aggregate(elements,.05,detailed_bridge_conductance_w_k=.4)


def test_detail_inventory_and_legacy_delta_U_cannot_double_count():
    doc,cfg=configured();raw=cfg.model_dump(mode='json');raw['thermal_bridge_delta_u']=.05
    with pytest.raises(ValueError,match='nahrazuje'):Assessment.model_validate(raw)


def test_prepared_inventory_is_saved_by_the_ordinary_revision_checked_intake():
    doc=supplied(demo_document('SYNTHETIC source-bound detailed bridge intake'))
    cfg=penb_workflow.configuration(doc);baseline=compile_project(doc,cfg)
    source=next(e['source_ids'][0] for e in baseline['envelope'] if e['zone_id']=='living' and e['boundary']=='Outdoors')
    bridge=inventory(source)
    assigned=next(e for e in baseline['envelope'] if source in e['source_ids'])['u_w_m2k']
    bridge['details'][0]['source'].update(l2d_w_mk=2*assigned+.2)
    bridge['details'][0]['source']['sections'][0]['u_w_m2k']=assigned
    bridge['details'][1]['source'].update(l3d_w_k=assigned+.31)
    bridge['details'][1]['source']['areas'][0]['u_w_m2k']=assigned
    prepared=b.prepare_input(bridge)
    entry=penb.Input.model_validate(prepared['input_entry'])
    before=doc.model_dump_json()
    updated=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[entry]))
    cfg=penb_workflow.configuration(updated)
    assert cfg.thermal_bridge_delta_u==0 and cfg.detailed_thermal_bridges is not None
    assert compile_project(updated,cfg)['actual'].zones[0].thermal_bridges_w_k==pytest.approx(.62)
    assert doc.model_dump_json()==before


def test_changed_wall_does_not_silently_keep_the_old_numerical_detail():
    doc,cfg=configured();raw=cfg.model_dump(mode='json');raw['constructions']['wall']['u_w_m2k']=.15
    with pytest.raises(ValueError,match='jiné U'):compile_project(doc,Assessment.model_validate(raw))
