"""Explicit ground resistance mappings preserve distinct source quantities."""
import pytest
from backend import epb_ground,penb_ground_basement
from test_penb_ground import slab,basement

BASIS=dict(title='Authorized ground-interface diagnostic',edition='ISO2017 adoption2019',
    sha256='d'*64,locator='52016Eq48 /13370Eq20,F1; no whole-method acceptance')


def test_method_selection_needs_its_source_and_legacy_input_omits_new_null_fields():
    legacy=slab(perimeter_bridge_w_mk=0)
    assert 'hourly_resistance_mapping' not in legacy.model_dump(mode='json')
    assert 'hourly_interface_basis' not in legacy.model_dump(mode='json')
    with pytest.raises(ValueError,match='zdroj'):
        slab(hourly_resistance_mapping='effective_iso52016_eq48')
    with pytest.raises(ValueError,match='zdroj'):
        slab(hourly_interface_basis=BASIS)


@pytest.mark.parametrize('role',['slab','floor','wall'])
def test_effective_Rc_is_an_explicit_nodal_operand_not_a_replacement_physical_construction(role):
    selected=dict(hourly_resistance_mapping='effective_iso52016_eq48',hourly_interface_basis=BASIS)
    if role=='slab':
        c=slab(perimeter_bridge_w_mk=0);a=epb_ground.calculate(c)
        b=epb_ground.calculate(slab(perimeter_bridge_w_mk=0,**selected))
    else:
        c=basement(perimeter_bridge_w_mk=0);a=penb_ground_basement.element(c,role)
        b=penb_ground_basement.element(basement(perimeter_bridge_w_mk=0,**selected),role)
    assert b['u_ground_w_m2k']==a['u_ground_w_m2k']
    assert b['virtual_layer_resistance_m2k_w']==a['virtual_layer_resistance_m2k_w']
    assert b['monthly']==a['monthly']
    audit=b['hourly_resistance_audit'];ri=audit['interior_surface_resistance_m2k_w']
    assert b['nodal_floor_resistance_m2k_w']==pytest.approx(1/b['u_ground_w_m2k']-ri)
    assert audit['physical_construction_resistance_m2k_w']==a['nodal_floor_resistance_m2k_w']
    # A different DC approximation is reported, never hidden by rewriting U.
    assert audit['actual_series_u_w_m2k']<b['u_ground_w_m2k']
    assert audit['literal_effective_R_with_unchanged_F1']['used_as_solver_operand']
    assert not audit['normative_mapping_verified'] and not b['can_issue']


def test_allocated_room_mapping_is_forwarded_and_does_not_recompute_the_whole_slab_geometry():
    from backend import penb_ground_allocation as a
    from test_penb_ground_allocation import allocation
    raw=allocation().model_dump(mode='json')
    raw['slab'].update(hourly_resistance_mapping='effective_iso52016_eq48',hourly_interface_basis=BASIS)
    result=a.calculate(a.Allocation.model_validate(raw))
    for row in result['rooms'].values():
        assert row['characteristic_dimension_m']==result['whole_slab']['characteristic_dimension_m']
        assert row['nodal_floor_resistance_m2k_w']==pytest.approx(row['effective_floor_resistance_m2k_w'])
        assert row['hourly_resistance_audit']['selection_explicit']


def test_effective_slab_mapping_validates_physical_surface_layers_in_both_zone_routes():
    from backend import epb_research,epb_building
    from test_epb_research import source_case
    # The existing author fixture supplies a complete calendar and source basis;
    # only the independent slab input and its physical face are replaced.
    raw=source_case().model_dump(mode='json')
    c=slab(area_m2=raw['ground']['area_m2'],perimeter_bridge_w_mk=0,
        hourly_resistance_mapping='effective_iso52016_eq48',hourly_interface_basis=BASIS)
    raw['ground']=c.model_dump(mode='json')
    surfaces=[s for s in raw['surfaces'] if s['boundary']=='ground']
    assert len(surfaces)==1
    surfaces[0]['resistance_m2k_w']=c.floor_resistance_m2k_w
    surfaces[0]['hci_w_m2k']=.7;surfaces[0]['hri_w_m2k']=5.13
    raw['ground']['hourly_interior_surface_resistance_m2k_w']=1/5.83
    single=epb_research.Zone.model_validate(raw)
    coupled=epb_building.Zone.model_validate({**raw,'id':'selected-slab',
        'surfaces':[s for s in raw['surfaces'] if s['boundary']!='internal_mass']})
    for zone in [single,coupled]:
        assert next(s for s in zone.surfaces if s.boundary=='ground').resistance_m2k_w==c.floor_resistance_m2k_w
    selected=epb_ground.calculate(coupled.ground)
    assert selected['nodal_floor_resistance_m2k_w']!=c.floor_resistance_m2k_w
    # Substituting an effective nodal quantity in the physical layer remains invalid.
    next(s for s in raw['surfaces'] if s['boundary']=='ground')['resistance_m2k_w']=selected['nodal_floor_resistance_m2k_w']
    with pytest.raises(ValueError,match='fyzické'):
        epb_research.Zone.model_validate(raw)


@pytest.mark.parametrize('role',['slab','floor','wall'])
def test_eq20_and_F1_keep_ISO6946_Rsi_separate_from_actual_hourly_surface_film(role):
    """The actual hourly film must not alter either ISO13370 source operand."""
    static=.13 if role=='wall' else .17
    hourly=1/(2.5+5.13) if role=='wall' else 1/(.7+5.13)
    selected=dict(hourly_resistance_mapping='effective_iso52016_eq48',hourly_interface_basis=BASIS)
    if role=='slab':
        c=slab(perimeter_bridge_w_mk=0,interior_surface_resistance_m2k_w=static,
            hourly_interior_surface_resistance_m2k_w=hourly,**selected)
        r=epb_ground.calculate(c)
        changed=epb_ground.calculate(c.model_copy(update={'hourly_interior_surface_resistance_m2k_w':hourly+.05}))
        physical=c.floor_resistance_m2k_w
    else:
        c=basement(perimeter_bridge_w_mk=0,interior_surface_resistance_m2k_w=.17,
            wall_interior_surface_resistance_m2k_w=.13,
            hourly_interior_surface_resistance_m2k_w=1/5.83,
            hourly_wall_interior_surface_resistance_m2k_w=1/7.63,**selected)
        r=penb_ground_basement.element(c,role)
        field='hourly_wall_interior_surface_resistance_m2k_w' if role=='wall' else 'hourly_interior_surface_resistance_m2k_w'
        changed=penb_ground_basement.element(c.model_copy(update={field:hourly+.05}),role)
        physical=c.wall_resistance_m2k_w if role=='wall' else c.floor_resistance_m2k_w
    u=r['u_ground_w_m2k'];rg=.5/c.ground_conductivity_w_mk
    expected_eq20=1/u-static
    expected_F1=1/u-static-physical-rg
    assert r['nodal_floor_resistance_m2k_w']==pytest.approx(expected_eq20,abs=1e-12)
    assert r['virtual_layer_resistance_m2k_w']==pytest.approx(expected_F1,abs=1e-12)
    assert changed['nodal_floor_resistance_m2k_w']==r['nodal_floor_resistance_m2k_w']
    assert changed['virtual_layer_resistance_m2k_w']==r['virtual_layer_resistance_m2k_w']
    assert changed['u_ground_w_m2k']==u and changed['monthly']==r['monthly']
    audit=r['hourly_resistance_audit']
    assert audit['eq20_F1_interior_surface_resistance_m2k_w']==static
    assert audit['hourly_solver_interior_surface_resistance_m2k_w']==pytest.approx(hourly)
    assert audit['solver_minus_F1_surface_resistance_m2k_w']==pytest.approx(hourly-static)
    # Its actual film remains visible in the assembled series. We must not
    # erase this difference by silently replacing the ISO13370 source Rsi.
    assert changed['hourly_resistance_audit']['actual_series_resistance_m2k_w']==pytest.approx(
        audit['actual_series_resistance_m2k_w']+.05)


def test_allocated_F1_and_eq20_use_static_Rsi_even_with_a_distinct_hourly_film():
    from backend import penb_ground_allocation as a
    from test_penb_ground_allocation import allocation
    raw=allocation().model_dump(mode='json')
    raw['slab'].update(hourly_interior_surface_resistance_m2k_w=1/5.83,
        hourly_resistance_mapping='effective_iso52016_eq48',hourly_interface_basis=BASIS)
    result=a.calculate(a.Allocation.model_validate(raw))
    s=raw['slab']
    for row in result['rooms'].values():
        expected=1/row['u_ground_w_m2k']-s['interior_surface_resistance_m2k_w']
        assert row['nodal_floor_resistance_m2k_w']==pytest.approx(expected)
        assert row['virtual_layer_resistance_m2k_w']==pytest.approx(
            expected-s['floor_resistance_m2k_w']-.5/s['ground_conductivity_w_mk'])
        assert row['hourly_resistance_audit']['hourly_solver_interior_surface_resistance_m2k_w']==pytest.approx(1/5.83)
