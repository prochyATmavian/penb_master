"""Control-adjusted measurements must not be regulated a second time."""
import pytest
from backend.penb_auxiliary import Auxiliary, evaluate

BASIS=dict(title='Synthetic average-power control audit',edition='2026-10-22',
    sha256='a'*64,locator='Declared average and its actual control factor')


def test_variable_speed_average_is_preserved_for_same_reference_control():
    c=Auxiliary(source_basis=BASIS,pump_rated_power_w=13.6,
        pump_power_basis='control_adjusted_average',pump_control_factor=.54,
        regulation_power_w=0,other_power_w=0,operating_fraction=1,
        operation='when_service_demand')
    actual,a=evaluate(c,[0,1,2]);ref,r=evaluate(c,[0,1,2],reference=True)
    assert actual.tolist()==pytest.approx([0,.0136,.0136])
    assert ref.tolist()==pytest.approx(actual.tolist())
    assert r['unregulated_equivalent_power_w']==pytest.approx(13.6/.54)
    assert a['operating_hours']==2


def test_reference_replaces_actual_control_of_an_average_without_touching_other_loads():
    c=Auxiliary(source_basis=BASIS,pump_rated_power_w=8.3,
        pump_power_basis='control_adjusted_average',pump_control_factor=.83,
        regulation_power_w=2,other_power_w=3,operating_fraction=.5,
        operation='continuous')
    actual,_=evaluate(c,[0,1]);ref,r=evaluate(c,[0,1],reference=True)
    assert actual.tolist()==pytest.approx([.00665,.00665])
    assert ref.tolist()==pytest.approx([.0052,.0052])
    assert r['operating_hours']==1


def test_rated_and_already_controlled_descriptions_of_same_pump_have_identical_energy():
    c=Auxiliary(source_basis=BASIS,pump_rated_power_w=10,pump_control_factor=.54,
        regulation_power_w=2,other_power_w=3,operating_fraction=.7,
        operation='when_service_demand')
    average=c.model_copy(update=dict(pump_rated_power_w=5.4,pump_power_basis='control_adjusted_average'))
    for reference in [False,True]:
        x,_=evaluate(c,[0,4,2,0,1],reference=reference)
        y,_=evaluate(average,[0,4,2,0,1],reference=reference)
        assert y.tolist()==pytest.approx(x.tolist())


def test_explicit_reference_capacity_preserves_actual_B17_and_physical_envelope():
    from test_penb_surface_assignments import fixture
    from backend.penb_capacity import InternalCapacity
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_calc import reference
    doc,cfg=fixture()
    for use in cfg.zones.values():
        use.internal_capacity=InternalCapacity(source_basis=BASIS,method='air_furniture_only',
            capacity_j_m2k=10000,separately_modelled_internal_mass_excluded=True)
        use.reference_internal_capacity=InternalCapacity(source_basis=BASIS,method='declared_aggregate_internal',
            capacity_j_m2k=165000,separately_modelled_internal_mass_excluded=True)
    compiled=compile_project(doc,cfg);ref,_=reference(compiled,cfg)
    for actual,r in zip(compiled['actual'].zones,ref.zones):
        assert actual.air_furniture_capacity_j_m2k==10000
        assert r.air_furniture_capacity_j_m2k==165000
        assert [s.capacity_j_m2k for s in actual.surfaces]==[s.capacity_j_m2k for s in r.surfaces]
    assert all(r['explicitly_declared'] for r in compiled['reference_capacity_audit']['aggregate_internal_inputs'])
    assert not compiled['reference_capacity_audit']['reference_effective_capacity_verified']


def test_reference_rejects_actual_capacity_mislabelled_as_Czech_reference():
    from test_penb_surface_assignments import fixture
    from backend.penb_capacity import InternalCapacity
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_calc import reference
    doc,cfg=fixture()
    for use in cfg.zones.values():
        use.reference_internal_capacity=InternalCapacity(source_basis=BASIS,method='air_furniture_only',
            capacity_j_m2k=10000,separately_modelled_internal_mass_excluded=True)
    with pytest.raises(ValueError,match='165000'):
        reference(compile_project(doc,cfg),cfg)


def test_legal_reference_capacity_is_automatic_and_not_inherited_from_actual_b17():
    from test_penb_surface_assignments import fixture
    from backend.penb_project_adapter import compile_project
    from backend.penb_assessment_calc import reference
    doc,cfg=fixture()
    assert all(use.reference_internal_capacity is None for use in cfg.zones.values())
    compiled=compile_project(doc,cfg)
    actual=compiled['actual'].model_dump(mode='json')
    ref,_=reference(compiled,cfg)
    assert compiled['actual'].model_dump(mode='json')==actual
    for a,r in zip(compiled['actual'].zones,ref.zones):
        assert a.air_furniture_capacity_j_m2k==10000
        assert r.air_furniture_capacity_j_m2k==165000
        assert [(s.capacity_j_m2k,s.mass_class) for s in a.surfaces]==[(s.capacity_j_m2k,s.mass_class) for s in r.surfaces]
    audit=compiled['reference_capacity_audit']
    assert all(row['automatically_applied_legal_reference'] for row in audit['aggregate_internal_inputs'])
    assert all(row['reference_area_basis']=='internal_floor_area' for row in audit['aggregate_internal_inputs'])
    assert audit['parameter_convention_supported'] and not audit['reference_effective_capacity_verified']


def test_open_hall_without_an_emitter_uses_conditioned_reference_capacity():
    from backend.models import demo_document
    from backend.penb_assessment_models import Assessment, Basis
    from backend.penb_project_adapter import candidate, compile_project
    from backend.penb_reference_calculation import build_reference
    doc=demo_document('indirect-hall')
    doc.zoning=dict(virtual_boundaries=[dict(id='open-hall',status='air',
        zone_ids=['living','bedroom'],points=[(6,0),(6,4)])])
    from test_penb_workflow import supplied
    doc=supplied(doc)
    cfg=candidate(doc)
    hall=cfg.zones['bedroom']
    hall.heating_enabled=False
    hall.cooling_enabled=False
    hall.indirect_heating_basis=Basis(title='Connection to heated living room',edition='2026',
        sha256='c'*64,locator='Measured opening between living room and hall')
    cfg=Assessment.model_validate(cfg.model_dump(mode='json'))
    compiled=compile_project(doc,cfg)
    zone=next(z for z in compiled['actual'].zones if z.id=='bedroom')
    assert zone.indirectly_heated and zone.heating_capacity_w==zone.cooling_capacity_w==0
    assert len(compiled['actual'].air_links)==1
    for purpose in ['classification','requirement']:
        ref=build_reference(compiled,cfg,purpose=purpose,selection_policy=cfg.reference_selection_policy)
        target=next(z for z in ref['case'].zones if z.id==zone.id)
        assert target.air_furniture_capacity_j_m2k==165000
        assert {row['zone_id'] for row in ref['audit']['reference_capacity_audit']['aggregate_internal_inputs']} >= {zone.id}
        assert zone.air_furniture_capacity_j_m2k==10000
