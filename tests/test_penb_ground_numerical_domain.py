"""Nonuniform source-domain intake and real hourly operand binding.

Synthetic source values check adoption equations, not external FEM accuracy.
"""
from copy import deepcopy
import math
import pytest
from backend import penb_ground_numerical_domain as n,penb_ground_property_package as p
from backend import epb_building,penb_project_adapter as adapter,penb_reference_calculation as ref
from backend.models import demo_document
from backend.penb_assessment_models import Assessment
from penb_examples import candidate
from test_penb_ground_property_package import BASIS


def domain(case,role,limits,*,whole_area=None,zone_ids=None):
    result={}
    areas=sum(s.area_m2 for z in case.zones for s in z.surfaces if s.boundary=='prescribed')
    for z in case.zones:
        floors=[s for s in z.surfaces if s.boundary=='prescribed']
        declarations={s.id:dict(whole_construction_u_w_m2k=limits[s.id],
            declared_interior_film_m2k_w=.17,declared_exterior_film_m2k_w=0.,
            ground_role='floor',source_basis=BASIS) for s in floors}
        result[z.id]=n.Domain.model_validate(dict(method='ISO13370-source-numerical-ground-domain-1',
            id='one-whole-domain',source_basis=BASIS,geometry_and_materials_basis=BASIS,
            allocation_basis=BASIS,numerical_method='ISO10211-full-3D-actual-geometry',
            physical_domain_description='SYNTHETIC externally supplied nonuniform ground field; no numerical field run claimed.',
            ground_conductivity_w_mk=1.5,ground_volumetric_capacity_j_m3k=1.8e6,
            whole_domain_floor_area_m2=areas if whole_area is None else whole_area,
            whole_domain_exposed_perimeter_m=40.,participating_zone_ids=zone_ids or [zz.id for zz in case.zones],
            physical_declarations=declarations,
            standardized_components=[dict(member_face_ids=[s.id],area_m2=s.area_m2,
                u_ground_w_m2k=.27,ground_conductivity_w_mk=2.,source_basis=BASIS) for s in floors]))
    return result


def setup(two_zones=False):
    d=demo_document('SYNTHETIC external numerical-domain input');d.rooms=d.rooms[:2 if two_zones else 1]
    c=candidate(d);c.stair_mixing_air_changes=0;c.zone_coupling='uncoupled_iso52016'
    c.heating.recoverable_distribution_fraction=0;c.hot_water.recoverable_loss_fraction=0
    compiled=adapter.compile_project(d,c)
    if two_zones:
        from backend.penb_assessment_models import Construction
        c.constructions['floor_B']=Construction(kind='floor',u_w_m2k=.4,capacity_j_m2k=80000)
        c.reference_un20['floor_B']=.45
        last=d.rooms[-1].id
        for e in compiled['envelope']:
            if e['boundary']=='Ground' and e['zone_id']==last:
                for key in e['source_ids']:c.surface_constructions[key]='floor_B'
        compiled=adapter.compile_project(d,c)
    actual=compiled['actual'];limits={e['id']:e['u_w_m2k'] for e in compiled['envelope']}
    r=ref.build_reference(compiled,c)
    domains={'actual':domain(actual,'actual',limits),'classification':domain(r['case'],'classification',r['limits'])}
    return d,c,compiled,domains


def packages(prepared):
    result={}
    for role,zones in prepared['contexts_by_role'].items():
        result[role]={}
        for zid,entry in zones.items():
            z=entry['current_physical_zone'];items=[]
            for s in z['surfaces']:
                if s['boundary']!='ground':continue
                u=.2;ri=.17;rf=s['resistance_m2k_w'];rg=.5/z['ground']['ground_conductivity_w_mk']
                items.append(p.Package.model_validate(dict(id='source-'+s['id'],calculation_role=role,
                    source_model_sha256=entry['source_model_sha256'],source_basis=BASIS,
                    scope='numerical_ground_component',ground_role=s['ground_role'],member_face_ids=[s['id']],
                    allocation_description='SYNTHETIC independent source component allocation, explicit area and role.',allocation_basis=BASIS,
                    area_m2=s['area_m2'],u_ground_w_m2k=u,static_interior_resistance_m2k_w=ri,
                    physical_construction_resistance_m2k_w=rf,effective_resistance_m2k_w=1/u-ri,
                    half_metre_ground_resistance_m2k_w=rg,half_metre_ground_capacity_j_m2k=.5*z['ground']['ground_volumetric_capacity_j_m3k'],
                    virtual_layer_resistance_m2k_w=1/u-ri-rf-rg,virtual_layer_capacity_j_m2k=0.,
                    construction_capacity_j_m2k=s['capacity_j_m2k'],mass_class=s['mass_class'],
                    monthly=[dict(month=m,internal_temperature_c=20.,whole_scope_ground_heat_flow_w=s['area_m2']*u*(20-8),
                        separately_removed_edge_heat_flow_w=0.,virtual_temperature_c=8.) for m in range(1,13)])))
            result[role][zid]=items
    return result


def test_readonly_preparation_compiler_and_separate_reference_contexts():
    d,c,_,domains=setup();before=d.model_dump_json()
    prepared=n.prepare_contexts(d,c,domains,include_complete_physical_input=True)
    assert prepared['annual_solver_calls']==prepared['numerical_field_solver_calls']==0
    assert not prepared['current_document_modified'] and d.model_dump_json()==before
    raw=c.model_dump(mode='json');raw.update(numerical_ground_domains_by_role=prepared['numerical_ground_domains_by_role'],
        ground_property_packages_by_role=packages(prepared))
    cfg=Assessment.model_validate(raw);compiled=adapter.compile_project(d,cfg)
    source=compiled['actual'].zones[0]
    assert isinstance(source.ground,n.Domain)
    assert compiled['ground_model']['method']==source.ground.method
    audit=p.build_for_zone(source,calculation_role='actual')
    face=next(s for s in source.surfaces if s.boundary=='ground')
    assert face.resistance_m2k_w==pytest.approx(1/.5-.17)
    assert audit['elements'][face.id]['nodal_floor_resistance_m2k_w']==pytest.approx(1/.2-.17)
    reference=ref.build_reference(compiled,cfg)
    other=reference['case'].zones[0]
    assert p.context_digest(calculation_role='classification',current_zone=other)==prepared['contexts_by_role']['classification'][other.id]['source_model_sha256']
    assert other.ground.physical_declarations[face.id].whole_construction_u_w_m2k==reference['limits'][face.id]
    assert source.ground.physical_declarations[face.id].whole_construction_u_w_m2k==.5
    from backend.penb_assessment_calc import envelope_indicator
    indicator=envelope_indicator(compiled,compiled['actual'],configuration=cfg)
    ground=[e for e in indicator['elements'] if e['boundary']=='Ground']
    assert ground[0]['u_assessed_w_m2k']==.27
    assert ground[0]['ground_characterization_audit']['characterization_ground_conductivity_w_mk']==2.
    assert not audit['audit']['independent_ground_dynamic_validation_performed']


def test_multizone_whole_domain_and_B7_cuts_do_not_recreate_room_perimeters():
    d,c,_,domains=setup(True);prepared=n.prepare_contexts(d,c,domains,include_complete_physical_input=True)
    raw=c.model_dump(mode='json');raw.update(numerical_ground_domains_by_role=prepared['numerical_ground_domains_by_role'],
        ground_property_packages_by_role=packages(prepared))
    cfg=Assessment.model_validate(raw);compiled=adapter.compile_project(d,cfg)
    from backend.penb_zone_coupling import prepare
    cut,_=prepare(compiled['actual'])
    physical=[s.resistance_m2k_w for z in cut.zones for s in z.surfaces if s.boundary=='ground']
    assert len(set(round(r,8) for r in physical))==2
    capacities=[s.capacity_j_m2k for z in cut.zones for s in z.surfaces if s.boundary=='ground']
    assert set(capacities)=={80000.,150000.}
    for z in cut.zones:
        assert p.build_for_zone(z,calculation_role='actual')['elements']
        assert n.calculate(z)['characteristic_dimension_m']==pytest.approx(
            2*z.ground.whole_domain_floor_area_m2/40.)
    raw=compiled['actual'].model_dump(mode='json');raw['zones'].pop()
    with pytest.raises(ValueError,match='chybí některá část'):epb_building.Building.model_validate(raw)


@pytest.mark.parametrize('damage',['source_area','standard_area','physical_U','wrong_role','missing_reference','source_context','soil'])
def test_undeclared_repair_or_wrong_source_context_is_rejected(damage):
    d,c,_,domains=setup();prepared=n.prepare_contexts(d,c,domains,include_complete_physical_input=True)
    raw=c.model_dump(mode='json');raw.update(numerical_ground_domains_by_role=prepared['numerical_ground_domains_by_role'],
        ground_property_packages_by_role={r:{z:[p.model_dump(mode='json') for p in items] for z,items in zones.items()} for r,zones in packages(prepared).items()})
    zid=next(iter(domains['actual']));g=raw['numerical_ground_domains_by_role']['actual'][zid]
    key=next(iter(g['physical_declarations']))
    if damage=='source_area':g['whole_domain_floor_area_m2']+=1
    elif damage=='standard_area':g['standardized_components'][0]['area_m2']+=1
    elif damage=='physical_U':g['physical_declarations'][key]['whole_construction_u_w_m2k']=.6
    elif damage=='wrong_role':g['physical_declarations'][key]['ground_role']='wall'
    elif damage=='missing_reference':raw['numerical_ground_domains_by_role'].pop('classification')
    elif damage=='source_context':raw['ground_property_packages_by_role']['actual'][zid][0]['source_model_sha256']='0'*64
    elif damage=='soil':g['ground_conductivity_w_mk']=2.
    with pytest.raises(ValueError):
        cfg=Assessment.model_validate(raw);compiled=adapter.compile_project(d,cfg)
        ref.build_reference(compiled,cfg)


def test_numerical_source_fields_do_not_appear_in_old_configuration_serialization():
    _,c,_,_=setup()
    assert 'numerical_ground_domains_by_role' not in c.model_dump(mode='json')


def test_readonly_preparation_API_has_no_job_or_model_mutation(tmp_path,monkeypatch):
    from backend import store
    from backend.app import app
    from fastapi.testclient import TestClient
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    d,c,_,domains=setup();d=store.save(d);before=store.get(d.id).model_dump_json()
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post('/api/projects/'+d.id+'/penb/numerical-ground/prepare',json=dict(
            revision=d.revision,base_configuration=c.model_dump(mode='json'),
            domains_by_role={role:{z:g.model_dump(mode='json') for z,g in mapping.items()} for role,mapping in domains.items()}))
        assert response.status_code==200,response.text
        assert response.json()['annual_solver_calls']==0
        assert response.json()['numerical_field_solver_calls']==0
        assert all('current_physical_zone' not in row for role in response.json()['contexts_by_role'].values() for row in role.values())
    assert store.get(d.id).model_dump_json()==before and store.jobs(d.id)==[]


@pytest.mark.parametrize(("room_exchange_w","active_air"), [(0.,False),(-20.,False),(20.,False),(0.,True),(0.,"replace_passive"),(0.,"replace_reference")])
def test_nonuniform_hourly_consumer_matches_independent_full_node_recurrence(room_exchange_w,active_air):
    import numpy as np
    from scipy.linalg import lu_factor,lu_solve
    from test_epb_building import analytic_case
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    raw['partition_coupling']='uncoupled_iso52016';z=raw['zones'][0]
    for h in z['hours']:h.update(airflow_m3_h=0.,heating_setpoint_c=20.,cooling_enabled=False)
    if active_air == 'replace_passive':
        z['ventilation_heat_recovery'] = dict(source_basis=BASIS,
            sensible_efficiency=.7, extract_temperature_basis='current_air')
        for h in z['hours']:
            h['mechanical_airflow_m3_h'] = 40.
    role = 'classification' if active_air == 'replace_reference' else 'actual'
    if role == 'classification':
        z['reference_ventilation_recovery'] = dict(source_basis=BASIS,calculation_regime='annual_heating_only',
            sensible_efficiency=.3,extract_temperature_basis='previous_hour_air')
        for h in z['hours']:
            h['airflow_m3_h'] = 50.
            h['reference_ventilation_airflow_m3_h'] = 40.
    z['surfaces']=[];declarations={};standardized=[];specs=[]
    for ident,area,U,Ug,C,cls in [('left',8.,.5,.2,100000.,'D'),('right',12.,.4,.15,80000.,'M')]:
        declaration=n.PhysicalDeclaration(whole_construction_u_w_m2k=U,declared_interior_film_m2k_w=.17,
            declared_exterior_film_m2k_w=0.,ground_role='floor',source_basis=BASIS)
        declarations[ident]=declaration.model_dump(mode='json')
        standardized.append(dict(member_face_ids=[ident],area_m2=area,u_ground_w_m2k=Ug+0.03,
            ground_conductivity_w_mk=2.,source_basis=BASIS))
        z['surfaces'].append(dict(id=ident,kind='opaque',boundary='ground',ground_role='floor',
            area_m2=area,resistance_m2k_w=declaration.resistance_m2k_w,capacity_j_m2k=C,mass_class=cls,
            hci_w_m2k=.7,hri_w_m2k=5.13,hce_w_m2k=0.,hre_w_m2k=0.,
            solar_absorptance=0.,window_solar_transmittance=0.,sky_view=0.,solar_plane='dummy',
            buffer_id=None,monthly_boundary_c=None,boundary_basis=None))
        specs.append((area,Ug,C,cls,declaration.resistance_m2k_w))
    z['ground']=n.Domain(method='ISO13370-source-numerical-ground-domain-1',id='heterogeneous-floor',
        source_basis=BASIS,geometry_and_materials_basis=BASIS,allocation_basis=BASIS,
        numerical_method='ISO10211-full-3D-actual-geometry',physical_domain_description='SYNTHETIC independent two-column source allocation.',
        ground_conductivity_w_mk=1.5,ground_volumetric_capacity_j_m3k=1.8e6,
        whole_domain_floor_area_m2=20.,whole_domain_exposed_perimeter_m=18.,participating_zone_ids=[z['id']],
        standardized_components=standardized,physical_declarations=declarations).model_dump(mode='json')
    # Normalize all ordinary physical fields once; do not validate a domain
    # with a forged provisional source package merely to obtain its hash.
    original_surfaces=z['surfaces'];original_ground=z['ground']
    surrogate=deepcopy(z);surrogate['ground']=None
    for s in surrogate['surfaces']:
        s.update(boundary='prescribed',ground_role=None,hce_w_m2k=1.,monthly_boundary_c=[8.]*12,boundary_basis=BASIS)
    z=epb_building.Zone.model_validate(surrogate).model_dump(mode='json')
    for s,source in zip(z['surfaces'],original_surfaces):s.update(source)
    z['ground']=original_ground;raw['zones']=[z]
    prepared={'contexts_by_role':{role:{z['id']:dict(current_physical_zone=z,
        source_model_sha256=p.context_digest(calculation_role=role,current_zone=z))}}}
    ps=packages(prepared)[role][z['id']]
    # Each column has its own externally supplied U, R, C and local outline.
    for package,(_,Ug,_,_,rf) in zip(ps,specs):
        data=package.model_dump(mode='json');data.update(u_ground_w_m2k=Ug,
            effective_resistance_m2k_w=1/Ug-.17,virtual_layer_resistance_m2k_w=1/Ug-.17-rf-1/3)
        for row in data['monthly']:row['whole_scope_ground_heat_flow_w']=data['area_m2']*Ug*12.
        package_index=ps.index(package);ps[package_index]=p.Package.model_validate(data)
    z['ground_source_packages']=[item.model_dump(mode='json') for item in ps]
    case=epb_building.Building.model_validate(raw)
    if room_exchange_w:
        from backend import penb_solar_thermal_main
        from test_penb_solar_shared_store import system
        from test_penb_solar_electric_composition import prepared
        cfg, _, _ = prepared()
        selected = system(8760, indoor=True)
        selected.method_a_store.thermal_zone_id = z['id']
        base = case.zones[0]
        case = penb_solar_thermal_main.room_recovery_case(
            case,{z['id']:np.full(8760,room_exchange_w/1000)},cfg,selected)
        assert case.zones[0].ground_source_packages == base.ground_source_packages
        assert case.zones[0].hours == base.hours
        assert p.context_digest(calculation_role='actual',current_zone=case.zones[0]) == p.context_digest(
            calculation_role='actual',current_zone=base)
    if active_air:
        from backend import penb_active_acceptance, penb_active_composition, penb_active_coupling
        from test_penb_active_combinations import source
        cfg, compiled, active = source(dhw=False,role=role)
        base = case
        raw_active = active.model_dump(mode='json')
        raw_active['ahu'][role]['physical_input_sha256'] = penb_active_composition.physical_sha(base)
        active = type(active).model_validate(raw_active)
        compiled.update(actual=base, pipeline_active_systems=active.model_dump(mode='json'))
        purpose = role if role != 'actual' else None
        coupled = penb_active_coupling.coupled_systems(base,compiled['services'],cfg,
            active_systems=active,compiled=compiled,is_reference=purpose is not None,reference_purpose=purpose)
        case = coupled['physical_input']
        result = coupled['thermal']
        assert case.zones[0].ground_source_packages == base.zones[0].ground_source_packages
        assert case.zones[0].hours == base.zones[0].hours
        assert case.zones[0].ventilation_heat_recovery == base.zones[0].ventilation_heat_recovery
        assert case.zones[0].reference_ventilation_recovery == base.zones[0].reference_ventilation_recovery
        assert not result['heat_recovery_audit']
        assert not result['reference_ventilation_recovery_audit']
        supply = case.zones[0].active_ahu_supply
        assert supply.supply_temperature_c == pytest.approx([20.]*8760)
        assert supply.eligible_flow_m3_h == [100.]*8760
        assert supply.unrecovered_flow_m3_h == [10.]*8760
        proof = penb_active_acceptance.evaluate(cfg,compiled,coupled,reference=purpose is not None,purpose=purpose)
        assert proof['verified'],proof
        changed = case.model_dump(mode='json')
        changed['zones'][0]['hours'][744]['airflow_m3_h'] += 1.
        with pytest.raises(ValueError, match='different current'):
            epb_building.Building.model_validate(changed)
    else:
        result=epb_building.calculate(case,include_hourly=True)
    if room_exchange_w:
        assert result['boundary_flow_audit']['annual']['signed_room_system_heat_net_kwh'] == pytest.approx(
            room_exchange_w*8.76)
    # Independent BE circuit with the literal supplied Eq48/F1 operands.
    N=11;C=np.zeros(N);C[0]=20*10000.;K=np.zeros((N,N));force=np.zeros(N);faces=[]
    for i,(area,Ug,cap,cls,rf) in enumerate(specs):
        start=1+5*i;end=start+4;rc=1/Ug-.17;rg=1/3;rv=rc-rf-rg
        weights=np.array([.25,.5,.25]) if cls=='D' else np.array([0.,1.,0.])
        C[start:end+1]=area*np.r_[0.,900000.,weights*cap]
        resistance=[rg/2,rg/2+rc/4,rc/2,rc/4]
        for j,R in enumerate(resistance):
            a,b=start+j,start+j+1;g=area/R
            K[a,a]+=g;K[b,b]+=g;K[a,b]-=g;K[b,a]-=g
        K[start,start]+=area/rv;force[start]=area/rv*8.
        faces.append((end,area))
    mean_radiant=np.zeros(N)
    for node,area in faces:
        hc=.7*area;hr=5.13*area
        K[0,0]+=hc;K[0,node]-=hc;K[node,0]-=hc;K[node,node]+=hc+hr
        for other,other_area in faces:K[node,other]-=hr*other_area/20.
        mean_radiant[node]=area/20.
    if active_air:
        K[0,0] += 110*.34
        force[0] += 100*.34*20.
    force[0] += .4*room_exchange_w
    force += .6*room_exchange_w*mean_radiant
    operative=.5*mean_radiant;operative[0]=.5
    f=lu_factor(K+np.diag(C/3600));gain=np.eye(N)[0];response=lu_solve(f,gain)
    old=np.full(N,20.);error=0.
    for k in range(9504):
        free=lu_solve(f,C/3600*old+force);q=max(0.,(20-operative@free)/(operative@response))
        old=free+q*response
        if k>=744:
            row=result['hourly'][k-744]['zones'][z['id']]
            error=max(error,abs(q-row['power_w']),abs(old[0]-row['air_temperature_c']))
    assert error<1e-7
    assert result['maximum_whole_zone_balance_error_w']<1e-7
    assert result['grounds'][z['id']]['steady_coefficient_w_k']==pytest.approx(8*.2+12*.15)
    assert not result['grounds'][z['id']]['numerical_field_solver_executed']
    # With no adjacent partition the delegated zone-local consumer must be
    # exactly the same source-ground recurrence, not a fallback ground path.
    raw=case.model_dump(mode='json');raw['partition_coupling']='annex_d_previous_surface'
    local=epb_building.calculate(epb_building.Building.model_validate(raw),include_hourly=True)
    difference=max(abs(x['zones'][z['id']]['power_w']-y['zones'][z['id']]['power_w']) for x,y in zip(result['hourly'],local['hourly']))
    assert difference<1e-7


@pytest.mark.parametrize('method',['external_domain','unheated_basement'])
def test_sale_ground_preparation_requires_only_actual_and_classification(method):
    from backend.penb_ground_unheated_basement import prepare
    from backend.penb_requirements import Route
    from test_penb_ground_unheated_basement import fixture

    route = Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,
        purpose='existing_sale_or_rent',exemptions_claimed=False)
    if method == 'external_domain':
        doc, cfg, _, domains = setup()
        cfg.requirement_route = route
        cfg.requirement_reference_regime = None
        prepared = n.prepare_contexts(doc,cfg,domains)
        roles = prepared['contexts_by_role']
    else:
        doc, cfg, item = fixture()
        cfg.requirement_route = route
        cfg.requirement_reference_regime = None
        item.reference_ceiling_films.pop('requirement')
        prepared = prepare(doc,cfg,[item])
        roles = prepared['source_audit_by_role']
    assert set(roles) == {'actual','classification'}
    assert prepared['annual_solver_calls'] == 0
