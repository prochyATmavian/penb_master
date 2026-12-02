"""Exact Eq20/F1/F2/Eq48 operands and source/inventory rejection, no annual."""
from copy import deepcopy

import numpy as np
import pytest
from pydantic import ValidationError

from backend import penb_ground_property_package as ground


BASIS = dict(title='Synthetic complete ground property package', edition='2026-10-29',
    locator='Explicit area80 U0.2 Rsi0.17 Rf2 soilR0.25 soilC1e6; no vendor', sha256='b'*64)


def package():
    return dict(id='slab-package', calculation_role='actual', source_model_sha256='a'*64,
        source_basis=BASIS, scope='single_slab', ground_role='floor',
        member_face_ids=['left', 'right'], area_m2=80., u_ground_w_m2k=.2,
        static_interior_resistance_m2k_w=.17, physical_construction_resistance_m2k_w=2.,
        effective_resistance_m2k_w=4.83, half_metre_ground_resistance_m2k_w=.25,
        half_metre_ground_capacity_j_m2k=1_000_000.,
        virtual_layer_resistance_m2k_w=2.58, virtual_layer_capacity_j_m2k=0.,
        construction_capacity_j_m2k=110_000., mass_class='D',
        monthly=[dict(month=n, internal_temperature_c=20.,
            whole_scope_ground_heat_flow_w=160.+8*n,
            separately_removed_edge_heat_flow_w=16.,
            virtual_temperature_c=20.-(144.+8*n)/16.) for n in range(1,13)])


def faces():
    return [dict(id=key, ground_role='floor', area_m2=40., resistance_m2k_w=2.,
        capacity_j_m2k=110_000., mass_class='D', hci_w_m2k=.7, hri_w_m2k=5.13)
        for key in ['left','right']]


def build(p=None, fs=None, **kwargs):
    return ground.build([package() if p is None else p], faces() if fs is None else fs,
        calculation_role=kwargs.get('calculation_role','actual'),
        source_model_sha256=kwargs.get('source_model_sha256','a'*64))


def test_source_package_retains_effective_and_physical_resistances_and_original_F2_scope():
    result = build(); element = result['elements']['left']; rc = 5.-.17
    assert element['nodal_floor_resistance_m2k_w'] == 4.83
    assert element['physical_construction_resistance_m2k_w'] == 2.
    assert element['virtual_layer_resistance_m2k_w'] == 2.58
    assert element['inter_node_conductance_w_m2k'] == pytest.approx([8.,1/(rc/4+.125),2/rc,4/rc])
    assert element['node_capacity_j_m2k'] == [0.,1_000_000.,27_500.,55_000.,27_500.]
    assert element['monthly'][0]['virtual_temperature_c'] == 10.5
    assert element['static_rsi_m2k_w'] == .17
    assert element['hourly_rsi_m2k_w'] == 1/5.83
    assert element['no_solar_or_sky_forcing']
    audit = result['audit']
    assert audit['source_owned_property_equations_and_inventory_verified']
    assert not audit['whole_basement_to_face_allocation_derived']
    assert not audit['independent_ground_dynamic_validation_performed']
    assert not audit['whole_PENB_acceptance'] and not audit['can_issue']


def test_explicit_physical_f3_circuit_reproduces_declared_steady_conductance():
    p = package()
    p['physical_f3_circuit_basis'] = BASIS
    with pytest.raises(ValidationError, match='F.3'):
        build(p)
    p.update(scope='numerical_ground_component', allocation_basis=BASIS,
        allocation_description='One physical component divided between equal-area faces',
        numerical_hourly=dict(domain_id='soil', source_basis=BASIS,
            internal_temperatures_c=[20.] * 8760, ground_heat_flow_without_edge_w=[160.] * 8760))
    result = build(p)
    for element in result['elements'].values():
        total_r = (element['static_rsi_m2k_w'] + element['virtual_layer_resistance_m2k_w']
                   + sum(1 / h for h in element['inter_node_conductance_w_m2k']))
        assert 1 / total_r == pytest.approx(p['u_ground_w_m2k'])
        assert element['hourly_virtual_temperature_c'][0] == pytest.approx(10.)
    assert not result['audit']['packages'][0]['literal_local_Eq48_operator_verified']


@pytest.mark.parametrize('damage', ['effective_is_physical','F1_effective_instead_of_physical','F2_wrong_area','negative_virtual','nonzero_virtual_capacity','missing_month','duplicate_month','not_ordered'])
def test_incoherent_or_silently_repaired_property_package_fails(damage):
    p=package()
    if damage=='effective_is_physical': p['effective_resistance_m2k_w']=2.
    elif damage=='F1_effective_instead_of_physical': p['virtual_layer_resistance_m2k_w']=5.-.17-4.83-.25
    elif damage=='F2_wrong_area': p['area_m2']=160.
    elif damage=='negative_virtual': p['virtual_layer_resistance_m2k_w']=-.1
    elif damage=='nonzero_virtual_capacity': p['virtual_layer_capacity_j_m2k']=1.
    elif damage=='missing_month': p['monthly'].pop()
    elif damage=='duplicate_month': p['monthly'][1]['month']=1
    elif damage=='not_ordered': p['monthly'].reverse()
    with pytest.raises(ValidationError): build(p)


@pytest.mark.parametrize('damage', ['copied_actual_to_reference','different_model','different_R','different_C','different_mass_class','extra_area','missing_face','double_face','overlapping_packages'])
def test_current_actual_reference_and_physical_inventory_are_bound(damage):
    p=package(); fs=faces(); kw={}
    if damage=='copied_actual_to_reference': kw['calculation_role']='classification'
    elif damage=='different_model': kw['source_model_sha256']='c'*64
    elif damage=='different_R': fs[0]['resistance_m2k_w']=3.
    elif damage=='different_C': fs[0]['capacity_j_m2k']+=1.
    elif damage=='different_mass_class': fs[0]['mass_class']='I'
    elif damage=='extra_area': fs[0]['area_m2']+=1.
    elif damage=='missing_face': fs.pop()
    elif damage=='double_face': fs.append(deepcopy(fs[0]))
    elif damage=='overlapping_packages':
        q=deepcopy(p);q['id']='second'
        with pytest.raises(ValueError): ground.build([p,q],fs,calculation_role='actual',source_model_sha256='a'*64)
        return
    with pytest.raises(ValueError): build(p,fs,**kw)


def test_aggregate_heated_basement_cannot_be_instantiated_on_independent_faces():
    p=package();p.update(scope='heated_basement_whole',ground_role='whole_basement')
    with pytest.raises(ValueError,match='spatial mapping'): build(p)
    p['ground_role']='floor'
    with pytest.raises(ValidationError,match='relabelled'): build(p)


def test_component_allocation_requires_its_own_source_and_is_never_authenticated_by_a_flag():
    p=package();p['scope']='heated_basement_component'
    with pytest.raises(ValidationError,match='allocation'): build(p)
    p.update(allocation_description='Explicit declared component allocation for this synthetic test',allocation_basis=BASIS)
    result=build(p)
    assert not result['audit']['packages'][0]['allocation_source_claim_authenticated']
    p['allocation_verified']=True
    with pytest.raises(ValidationError): build(p)


def test_role_specific_rebuild_can_change_U_F1_Tv_without_changing_physical_R_or_capacity():
    actual=build(); p=package()
    p.update(calculation_role='classification',source_model_sha256='c'*64,
        u_ground_w_m2k=.25,effective_resistance_m2k_w=3.83,virtual_layer_resistance_m2k_w=1.58)
    for row in p['monthly']:
        row['virtual_temperature_c']=20.-(row['whole_scope_ground_heat_flow_w']-16.)/20.
    reference=build(p,calculation_role='classification',source_model_sha256='c'*64)
    a=actual['elements']['left'];r=reference['elements']['left']
    assert a['physical_construction_resistance_m2k_w']==r['physical_construction_resistance_m2k_w']==2.
    assert a['node_capacity_j_m2k']==r['node_capacity_j_m2k']
    assert a['monthly']!=r['monthly']
    assert a['inter_node_conductance_w_m2k']!=r['inter_node_conductance_w_m2k']


def test_independent_short_conservative_node_step_uses_exact_Eq48_capacities_and_films():
    e=build()['elements']['left'];area=40.; dt=3600.
    # Independently assemble the series network; this checks local matrix
    # consumption/conservation, not the missing basement spatial allocation.
    resistances=[.25/2,.25/2+4.83/4,4.83/2,4.83/4]
    C=np.array([0.,40_000_000.,1_100_000.,2_200_000.,1_100_000.])
    g=area/np.array(resistances);T=np.array([8.,9.,10.,11.,12.]);tv=7.;ti=20.
    A=np.diag(C/dt);rhs=C/dt*T
    for i,h in enumerate(g): A[i,i]+=h;A[i+1,i+1]+=h;A[i,i+1]-=h;A[i+1,i]-=h
    A[0,0]+=area/2.58;rhs[0]+=area/2.58*tv
    A[4,4]+=area*5.83;rhs[4]+=area*5.83*ti
    new=np.linalg.solve(A,rhs)
    qin=area*5.83*(ti-new[-1]);qout=area/2.58*(new[0]-tv)
    assert C==pytest.approx(np.array(e['node_capacity_j_m2k'])*area)
    assert g==pytest.approx(np.array(e['inter_node_conductance_w_m2k'])*area)
    assert (qin-qout)*dt==pytest.approx(float(C@(new-T)),abs=1e-6)


def test_build_preserves_input_and_separates_returned_face_lists():
    p=package();fs=faces();before=deepcopy((p,fs));result=build(p,fs)
    assert (p,fs)==before
    result['elements']['left']['node_capacity_j_m2k'][0]=999.
    assert result['elements']['right']['node_capacity_j_m2k'][0]==0.


def zone_context():
    fs=faces()
    for row in fs: row.update(boundary='ground',kind='opaque',window_solar_transmittance=0.)
    return dict(id='Z1',source_basis=dict(BASIS,locator='project revision0'),ground=dict(source_basis=BASIS,source='synthetic original 13370 source book',monthly_internal=[20.]*12,
        ground_conductivity_w_mk=2.,ground_volumetric_capacity_j_m3k=2_000_000.,interior_surface_resistance_m2k_w=.17),
        surfaces=fs,hours=[dict(month=1,temperature_c=0.,heating_setpoint_c=20.,solar_w_m2=0.)],
        floor_area_m2=80.,air_furniture_capacity_j_m2k=10000.)


def test_context_hash_binds_weather_and_temperature_calendar_not_only_ground_R_and_area():
    z=zone_context();before=ground.context_digest(calculation_role='actual',current_zone=z)
    z['hours'][0]['heating_setpoint_c']=21.
    assert ground.context_digest(calculation_role='actual',current_zone=z)!=before
    z=zone_context();z['hours'][0]['temperature_c']=1.
    assert ground.context_digest(calculation_role='actual',current_zone=z)!=before
    z=zone_context();z['ground_source_packages']=[dict(source_model_sha256='c'*64)]
    assert ground.context_digest(calculation_role='actual',current_zone=z)==before
    assert ground.context_digest(calculation_role='classification',current_zone=z)!=before


def test_zone_consumer_returns_existing_matrix_operands_and_rejects_other_ground_selector():
    z=zone_context();p=package()
    p['source_model_sha256']=ground.context_digest(calculation_role='actual',current_zone=z)
    z['ground_source_packages']=[p]
    result=ground.build_for_zone(z,calculation_role='actual')
    assert set(result['elements'])=={'left','right'}
    z['ground_hourly_interface']=dict(method='another selection')
    with pytest.raises(ValueError,match='mutually exclusive'): ground.build_for_zone(z,calculation_role='actual')
    z.pop('ground_hourly_interface');z['hours'][0]['temperature_c']=3.
    with pytest.raises(ValueError,match='different current'): ground.build_for_zone(z,calculation_role='actual')


def test_only_non_numeric_zone_revision_locator_is_omitted_without_mutating_sources():
    z=zone_context();before=deepcopy(z);digest=ground.context_digest(calculation_role='actual',current_zone=z)
    assert z==before
    z['source_basis']['locator']='project revision1 after recording prepared inputs'
    assert ground.context_digest(calculation_role='actual',current_zone=z)==digest
    z['source_basis']['sha256']='c'*64
    assert ground.context_digest(calculation_role='actual',current_zone=z)!=digest
    z=deepcopy(before);z['ground']['source_basis']=dict(BASIS,locator='different actual ground source locator')
    assert ground.context_digest(calculation_role='actual',current_zone=z)!=digest


@pytest.mark.parametrize('change',['role','area','physical_R','capacity','soil','source_sha','calendar','weather','gains'])
def test_every_selected_numeric_or_source_context_operand_change_invalidates_package(change):
    z=zone_context();before=ground.context_digest(calculation_role='actual',current_zone=z);role='actual'
    if change=='role': role='classification'
    elif change=='area': z['surfaces'][0]['area_m2']+=1.
    elif change=='physical_R': z['surfaces'][0]['resistance_m2k_w']+=1.
    elif change=='capacity': z['surfaces'][0]['capacity_j_m2k']+=1.
    elif change=='soil': z['ground']['ground_conductivity_w_mk']+=1.
    elif change=='source_sha': z['source_basis']['sha256']='c'*64
    elif change=='calendar': z['hours'][0]['heating_setpoint_c']+=1.
    elif change=='weather': z['hours'][0]['temperature_c']+=1.
    elif change=='gains': z['hours'][0]['internal_gains_w']=1.
    assert ground.context_digest(calculation_role=role,current_zone=z)!=before
