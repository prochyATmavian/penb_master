"""Analytical transmission networks plus the existing project/M6/PDF route."""
import copy
import math
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend import penb_monthly_balance as m, penb_monthly_boundaries as boundary, store
from backend.app import app
from test_penb_reviewed_monthly import zone, monthly_project_case, reviewed_monthly_body


def neighbour(basis, interfaces, he=100., gains=0.):
    return dict(method='ISO-52016-1-external-unconditioned-monthly-2-4-118-121-E10',
        source_basis=basis, outside_assessed_geometry_basis=basis, external_conductance_basis=basis,
        external_conductance_w_k=[he]*12, design_external_conductance_w_k=he,
        design_external_conductance_basis=basis, internal_gains_kwh=[gains]*12,
        solar_gains_kwh=[0.]*12, gains_basis=basis,
        interfaces={zid:dict(source_basis=basis, surface_ids=ids, junction_conductance_w_k=0.)
                    for zid,ids in interfaces.items()})


def building(count=1):
    raw = zone().model_dump(mode='json')
    raw['ground'] = None
    return dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',
        applicability_basis=raw['parameter_basis'],
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',
        zones={chr(97+i):copy.deepcopy(raw) for i in range(count)}, partitions=[])


def intermittent(raw, temperature=15.):
    raw['heating_intermittency'] = dict(method='ISO-52016-1-6.6.11.3-A', source_basis=raw['profile_basis'],
        boundary='nonoverlapping_weekly_periods_with_time_averaged_gains_and_airflow',
        periods=[dict(period='night', duration_h=8., repetitions_per_week=7, reduced_setpoint_c=temperature)])


def coupling(case):
    case['monthly_coupling'] = dict(method='ISO-52016-1-annex-D-monthly-iteration',
        source_basis=case['applicability_basis'], temperature_tolerance_k=1e-10)


@pytest.mark.parametrize('he', [0., 25., 100., 10000.])
def test_buffer_without_gains_is_the_exact_two_resistances_in_series(he):
    raw = building()
    raw['external_unconditioned'] = {'u':neighbour(raw['applicability_basis'], {'a':['wall']}, he=he)}
    if he == 0.:
        # Supply an anchored outdoor wall; an isolated adiabatic network has no
        # finite time constant or determined free temperature.
        raw['zones']['a']['surfaces'].append(dict(raw['zones']['a']['surfaces'][0], id='outside'))
    out = m.calculate_building(m.Building.model_validate(raw))
    h = 100*he/(100+he)
    assert out['annual_heating_need_kwh'] == pytest.approx((h+(100 if he == 0 else 0))*20*8760/1000)
    audit = out['monthly_boundary_audit']['states'][0]['neighbours']['u']
    assert audit['temperature_without_gains_c'] == pytest.approx(100*20/(100+he))
    assert audit['transmission_balance_residual_w'] == pytest.approx(0., abs=1e-10)
    assert out['zones']['a']['monthly'][0]['time_constant_h'] == pytest.approx(1e7/(3600*(h+(100 if he == 0 else 0))))


@pytest.mark.parametrize('gains', [50., 10000.])
def test_external_gains_do_not_change_boundary_temperature_and_are_limited_once(gains):
    raw = building()
    raw['external_unconditioned'] = {'u':neighbour(raw['applicability_basis'], {'a':['wall']}, gains=gains)}
    out = m.calculate_building(m.Building.model_validate(raw))
    audit = out['monthly_boundary_audit']['states'][0]['neighbours']['u']
    assert audit['temperature_without_gains_c'] == 10.
    expected = .5*min(gains, .5*100*20*744/1000)
    assert audit['distributed_gains']['a']['internal_kwh'] == pytest.approx(expected)
    row = out['zones']['a']['monthly'][0]
    assert row['declared_internal_kwh'] == pytest.approx(expected)
    assert row['unconditioned_internal_gain_kwh'] == pytest.approx(expected)
    assert row['gains_kwh'] == pytest.approx(expected)
    assert row['losses_kwh'] == pytest.approx(744.)


def test_shared_buffer_eliminates_into_symmetric_cross_couplings():
    raw = building(2)
    raw['zones']['b']['heating_setpoint_c'] = 10.
    raw['external_unconditioned'] = {'u':neighbour(raw['applicability_basis'], {'a':['wall'],'b':['wall']})}
    case = m.Building.model_validate(raw)
    context = boundary.Context(case)
    a = context.for_zone('a',0,None,False)
    b = context.for_zone('b',0,None,False)
    assert a['external_terms'][1][0] == pytest.approx(b['external_terms'][1][0])
    out = m.calculate_building(case)
    states = out['monthly_boundary_audit']['states'][0]['neighbours']['u']
    assert states['temperature_without_gains_c'] == pytest.approx(10.)
    assert states['transmission_balance_residual_w'] == pytest.approx(0.,abs=1e-8)


def test_coupled_setback_closes_temperatures_instead_of_using_comfort_setpoint_for_neighbour():
    raw = building(2)
    raw['zones']['b']['heating_setpoint_c'] = 18.
    intermittent(raw['zones']['a'])
    coupling(raw)
    raw['partitions'] = [dict(zone_a='a',zone_b='b',conductance_w_k=25.,source_basis=raw['applicability_basis'])]
    out = m.calculate_building(m.Building.model_validate(raw))
    a,b = (out['zones'][z]['monthly'][0] for z in ('a','b'))
    assert 15. < a['heating_calculation_temperature_c'] < 20.
    assert a['interzone_transmission_kwh'] == pytest.approx(-b['interzone_transmission_kwh'], abs=2e-9)
    assert b['interzone_transmission_kwh'] != pytest.approx(25*(18-20)*744/1000)
    assert out['monthly_boundary_audit']['closed']
    assert out['monthly_boundary_audit']['maximum_temperature_residual_k'] <= 1e-10
    from backend.penb_document import _monthly_heating_flow_summary
    assert _monthly_heating_flow_summary({z:o['monthly'] for z,o in out['zones'].items()})['annual_building_balance_checked']
    # Relabel/order cannot affect a simultaneous Jacobi solve.
    raw['zones'] = dict(reversed(list(raw['zones'].items())))
    permuted = m.calculate_building(m.Building.model_validate(raw))
    assert permuted['annual_heating_need_kwh'] == out['annual_heating_need_kwh']


def test_coupled_method_A_uses_exterior_decay_integral_then_adds_D1():
    raw=building(2)
    basis=raw['applicability_basis']
    intermittent(raw['zones']['a'],temperature=None)
    coupling(raw)
    raw['partitions']=[dict(zone_a='a',zone_b='b',conductance_w_k=25.,source_basis=basis)]
    out=m.calculate_building(m.Building.model_validate(raw))
    # Eq139 uses the exterior H, while D.1 is a separate energy term.
    # A general two-boundary RC decay is not the prescribed monthly method A.
    # Integrate exterior free decay independently, then add reciprocal D.1.
    ho,hp,cap=100.,25.,100.*100000.
    tau=cap/(3600.*ho)
    t=(16.*20.+20.*tau*(1.-math.exp(-8./tau)))/24.
    a,b=(out['zones'][z]['monthly'][0] for z in ('a','b'))
    assert a['actual_mean_temperature_c']==pytest.approx(t,abs=1e-9)
    q=hp*(t-20.)*744./1000.
    assert a['interzone_transmission_kwh']==pytest.approx(q,abs=1e-8)
    assert b['interzone_transmission_kwh']==pytest.approx(-q,abs=1e-8)
    assert a['heating_need_kwh']+b['heating_need_kwh']==pytest.approx(ho*(t+20.)*744./1000.,abs=1e-8)
    assert out['monthly_boundary_audit']['normative_acceptance'] is True
    assert out['monthly_boundary_audit']['whole_PENB_accepted'] is False
    # A different partition changes the two zonal ledgers, not the prescribed
    # exterior time constant or setback temperature (zero-gain control).
    raw['partitions'][0]['conductance_w_k']=250.
    changed=m.calculate_building(m.Building.model_validate(raw))
    assert changed['zones']['a']['monthly'][0]['time_constant_h']==a['time_constant_h']
    assert changed['zones']['a']['monthly'][0]['heating_calculation_temperature_c']==a['heating_calculation_temperature_c']
    assert changed['zones']['a']['monthly'][0]['interzone_transmission_kwh']==pytest.approx(10.*q)


def test_coupled_method_A_air_anchor_and_separate_annual_ground_loss():
    raw=building()
    ground=zone().model_dump(mode='json')['ground']
    ground['seasonal_adjusted_coupling_w_k']=ground['coupling_w_k']
    raw['zones']['a']['ground']=ground
    intermittent(raw['zones']['a'],temperature=None)
    coupling(raw)
    out=m.calculate_building(m.Building.model_validate(raw))
    # Eq140/146 use monthly outdoor AIR, not a weighted ground/air temperature.
    # Eq106 still uses annual outdoor temperature in the ground ENERGY term.
    h=110.;tau=1e7/(3600.*h)
    mean=(16.*20.+20.*tau*(-math.expm1(-8./tau)))/24.
    row=out['zones']['a']['monthly'][0]
    assert row['heating_calculation_temperature_c']==pytest.approx(mean)
    assert row['ground_transmission_kwh']==pytest.approx(10.*(mean-10.)*744./1000.)


def test_implicit_fixed_setpoint_path_remains_rejected_without_opt_in():
    raw = building(2)
    intermittent(raw['zones']['a'])
    raw['partitions'] = [dict(zone_a='a',zone_b='b',conductance_w_k=25.,source_basis=raw['applicability_basis'])]
    with pytest.raises(m.CoupledSetbackRequiresHourly):
        m.calculate_building(m.Building.model_validate(raw))


def test_bad_neighbour_surface_gain_and_nonconverged_iteration_are_rejected():
    raw = building()
    raw['external_unconditioned'] = {'u':neighbour(raw['applicability_basis'], {'a':['missing']})}
    with pytest.raises(ValueError,match='plocha'):
        m.Building.model_validate(raw)
    raw['external_unconditioned']['u']['interfaces']['a']['surface_ids'] = ['wall']
    raw['zones']['a']['surfaces'][0]['sky_loss_w'] = 10.
    with pytest.raises(ValueError,match='oblohové'):
        m.Building.model_validate(raw)
    raw = building(2)
    coupling(raw)
    raw['monthly_coupling']['maximum_iterations'] = 2
    intermittent(raw['zones']['a'])
    raw['partitions'] = [dict(zone_a='a',zone_b='b',conductance_w_k=25.,source_basis=raw['applicability_basis'])]
    # Heating-mode means are updated directly under6.6.11.6/D.3. With no
    # recovered gain feedback this case now closes in the prescribed2 steps.
    out=m.calculate_building(m.Building.model_validate(raw))
    assert out['monthly_boundary_audit']['iterations']==2
    # A shared buffer with temperature-dependent gain limiting adds genuine
    # feedback; an intentionally insufficient iteration budget must still fail.
    raw['external_unconditioned']={'u':neighbour(raw['applicability_basis'],{'a':['wall'],'b':['wall']},gains=10000.)}
    with pytest.raises(ValueError,match='kritérium'):
        m.calculate_building(m.Building.model_validate(raw))


def test_explicit_coupling_rejects_a_raised_setpoint_and_closes_coarse_tolerance():
    raw=building(2)
    coupling(raw)
    intermittent(raw['zones']['a'],temperature=21.)
    with pytest.raises(ValueError,match='Útlum'):
        m.Building.model_validate(raw)
    intermittent(raw['zones']['a'])
    raw['monthly_coupling']['temperature_tolerance_k']=.3
    raw['partitions']=[dict(zone_a='a',zone_b='b',conductance_w_k=50.,source_basis=raw['applicability_basis'])]
    out=m.calculate_building(m.Building.model_validate(raw))
    audit=out['monthly_boundary_audit']
    assert audit['requested_temperature_tolerance_k']==.3
    assert audit['maximum_temperature_residual_k']<=1e-10
    a,b=[out['zones'][z]['monthly'][0] for z in ('a','b')]
    assert a['interzone_transmission_kwh']==pytest.approx(-b['interzone_transmission_kwh'],abs=1e-8)


@pytest.mark.parametrize('kind', ['setback','neighbour','combined'])
def test_prepared_project_runs_through_both_references_m6_replay_and_pdf(monkeypatch,tmp_path,kind):
    from test_penb_declared_profiles import register_profile_source
    project,audit,_,comparison,_ = monthly_project_case('monthly-boundary-test')
    basis, source = register_profile_source(project,tmp_path,monkeypatch)
    source.rename(source.with_suffix('.txt'))
    project.evidence[-1].update(filename='design.txt',pages=1)
    for role in (comparison['actual'],comparison['classification']['building']):
        coupling(role)
        role['monthly_coupling']['source_basis'] = basis
        if kind in ('setback','combined'):
            intermittent(next(iter(role['zones'].values())))
        if kind in ('neighbour','combined'):
            zid=next(iter(role['zones']))
            sid=role['zones'][zid]['surfaces'][0]['id']
            role['external_unconditioned']={'u':neighbour(basis,{zid:[sid]})}
    comparison['requirement']=copy.deepcopy(comparison['classification'])
    comparison['requirement_regime']='existing_or_changed'
    project,body=reviewed_monthly_body(project,audit,comparison,basis)
    monkeypatch.setattr(store,'get',lambda project_id:project)
    url='/api/projects/monthly-boundary-test/penb/monthly-comparison'
    with TestClient(app,base_url='http://127.0.0.1:8765') as client:
        response=client.post(url,json=body)
        assert response.status_code == 200,response.text
        result=response.json()
        for book in (result['actual'],*(v['building'] for v in result['references'].values())):
            assert book['monthly_boundary_audit']['closed']
            assert book['delivered_energy']['annual_carrier_kwh_by_service']['heating']['gas'] > 0
        verification=client.post(url+'/verify',json=dict(request=body,protocol_sha256=result['protocol_sha256']))
        assert verification.status_code==200,verification.text
        assert verification.json()['protocol_reproduced']
        pdf=client.post(url+'/pdf',json=body)
        assert pdf.status_code==200,pdf.text
        assert len(PdfReader(BytesIO(pdf.content)).pages)>=2
        corrupt=copy.deepcopy(body)
        corrupt['comparison']['actual']['monthly_coupling']['source_basis']['sha256']='f'*64
        assert client.post(url,json=corrupt).status_code==422


def test_coupled_joint_vacancy_uses_the_complete_state_vector():
    raw=building(2)
    coupling(raw)
    intermittent(raw['zones']['a'])
    basis=raw['applicability_basis']
    raw['partitions']=[dict(zone_a='a',zone_b='b',conductance_w_k=25.,source_basis=basis)]
    raw['temperature_boundary']='documented_joint_occupancy_calendar'
    for zid,fraction in [('a',.5),('b',.25)]:
        zone_data=raw['zones'][zid]
        zone_data['unoccupied_months']=[dict(zone_data['operation'][0],fraction=fraction,
            heating_setpoint_c=12.,source_basis=basis,
            system_gain_boundary='same_monthly_average_lighting_and_recovered_system_heat_in_both_modes')]
    raw['occupancy_calendar']=[dict(month=1,source_basis=basis,states=[
        dict(fraction=.5,unoccupied_zones=[]),dict(fraction=.25,unoccupied_zones=['a']),
        dict(fraction=.25,unoccupied_zones=['a','b'])])]
    out=m.calculate_building(m.Building.model_validate(raw))
    for zid in ('a','b'):
        row=out['zones'][zid]['monthly'][0]
        assert row['heating_need_kwh']==pytest.approx(sum(s['fraction']*s['balance']['heating_need_kwh'] for s in row['occupancy_states']))
    assert len([s for s in out['monthly_boundary_audit']['states'] if s['month']==1])==3


def test_reference_rebuilds_b_from_its_own_U_and_cannot_change_neighbour_envelope():
    raw=building()
    raw['external_unconditioned']={'u':neighbour(raw['applicability_basis'],{'a':['wall']})}
    actual=m.Building.model_validate(raw)
    reference=actual.model_copy(deep=True)
    reference.zones['a'].surfaces[0].u_w_m2k=.3
    boundary.match_reference(actual,reference)
    assert boundary.design_reductions(actual)['wall']==.5
    assert boundary.design_reductions(reference)['wall']==pytest.approx(100/130)
    reference.external_unconditioned['u'].external_conductance_w_k[0]=200.
    with pytest.raises(ValueError,match='venkovní vazbu'):
        boundary.match_reference(actual,reference)


def test_three_zones_with_distinct_setbacks_and_cyclic_partitions_have_reciprocal_D1():
    from decimal import Decimal,localcontext
    raw=building(3)
    coupling(raw)
    expected={}
    with localcontext()as context:
        context.prec=40
        D=lambda x:Decimal(str(x))
        for zid,comfort,low,capacity,duration,repeats,period in (
                ('a',20.,15.,50000.,8.,7,'night'),
                ('b',18.,None,100000.,12.,3,'night'),
                ('c',22.,19.,200000.,48.,1,'weekend')):
            z=raw['zones'][zid]
            z.update(heating_setpoint_c=comfort,capacity_j_m2k=capacity)
            intermittent(z,temperature=low)
            z['heating_intermittency']['periods'][0].update(
                duration_h=duration,repetitions_per_week=repeats,period=period)
            # Direct clipped degree-hour integral, exterior0C/100W/K.
            tau=D(100)*D(capacity)/(3600*D(100));t=D(duration)
            crossing=min(t,tau*(D(comfort)/D(low)).ln())if low is not None else t
            integral=D(comfort)*tau*(1-(-crossing/tau).exp())
            if low is not None:integral+=D(low)*(t-crossing)
            expected[zid]=float(D(comfort)+(integral-t*D(comfort))*repeats/168)
    raw['partitions']=[dict(zone_a=a,zone_b=b,conductance_w_k=h,source_basis=raw['applicability_basis'])
        for a,b,h in [('a','b',7.),('b','c',11.),('c','a',5.)]]
    out=m.calculate_building(m.Building.model_validate(raw))
    for i,month in enumerate(raw['zones']['a']['climate']):
        partition=0.
        for zid,t in expected.items():
            row=out['zones'][zid]['monthly'][i]
            assert row['heating_calculation_temperature_c']==pytest.approx(t,abs=1e-11)
            partition+=row['interzone_transmission_kwh']
        assert partition==pytest.approx(0.,abs=1e-9)
        assert out['monthly'][i]['heating_need_kwh']==pytest.approx(
            sum(expected.values())*100.*month['hours']/1000.,abs=1e-8)


def test_warm_months_and_high_gains_remain_finite_without_artificial_heating():
    raw=building(2)
    coupling(raw)
    intermittent(raw['zones']['a'],temperature=None)
    raw['partitions']=[dict(zone_a='a',zone_b='b',conductance_w_k=25.,source_basis=raw['applicability_basis'])]
    for z in raw['zones'].values():
        z['climate'][0]['temperature_c']=25.
        z['operation'][0]['internal_gains_w']=500.
    out=m.calculate_building(m.Building.model_validate(raw))
    assert out['monthly'][0]['heating_need_kwh']==0.
    for z in out['zones'].values():
        row=z['monthly'][0]
        assert math.isfinite(row['actual_mean_temperature_c'])
        # Heating output of6.6.11.6; this is not a cooling/free-floating model.
        assert row['actual_mean_temperature_c']==row['heating_calculation_temperature_c']==20.
        assert row['interzone_calculation_to_mean_correction_kwh']==0.


@pytest.mark.parametrize('outside,gain,capacity,low', [
    (-10.,0.,10000.,18.), (0.,200.,100000.,15.),
    (5.,300.,250000.,None), (19.,500.,100000.,15.)])
def test_coupled_setback_matches_independent_clipped_trajectory(outside,gain,capacity,low):
    raw=building(2)
    coupling(raw)
    intermittent(raw['zones']['a'],temperature=low)
    raw['partitions']=[dict(zone_a='a',zone_b='b',conductance_w_k=50.,source_basis=raw['applicability_basis'])]
    for z in raw['zones'].values():
        z['capacity_j_m2k']=capacity
        for climate,operating in zip(z['climate'],z['operation']):
            climate['temperature_c']=outside
            operating['internal_gains_w']=gain
    # Simpson integration of the separately clipped free-decay trajectory;
    # do not call the production Eq140–150 helper or iterate temperatures here.
    tau=100.*capacity/(3600.*100.)
    floating=outside+gain/100.
    def trajectory(t):
        return min(20.,max(low if low is not None else -math.inf,
            floating+(20.-floating)*math.exp(-t/tau)))
    n=20000;step=8./n
    integral=step/3.*(trajectory(0.)+trajectory(8.)+
        sum((4. if i%2 else 2.)*trajectory(i*step) for i in range(1,n)))
    expected=(16.*20.+integral)/24.
    out=m.calculate_building(m.Building.model_validate(raw))
    a,b=[out['zones'][z]['monthly'][0] for z in ('a','b')]
    assert a['heating_calculation_temperature_c']==pytest.approx(expected,abs=2e-8)
    assert a['time_constant_h']==pytest.approx(tau)
    assert a['actual_mean_temperature_c']==a['heating_calculation_temperature_c']
    assert a['interzone_transmission_kwh']==pytest.approx(-b['interzone_transmission_kwh'],abs=2e-8)


def test_inside_project_unheated_zone_is_excluded_from_EVP_and_keeps_all_interfaces(monkeypatch,tmp_path):
    from backend import penb
    from test_penb_declared_profiles import register_profile_source
    project,audit,_,comparison,_=monthly_project_case('monthly-geometry-buffer')
    unheated=list(comparison['actual']['zones'])[-1]
    for room in project.rooms:
        if room.id==unheated:room.thermal_role='unconditioned'
    from backend import penb_exchange
    audit=penb_exchange.geometry_exchange(project)['audit']
    assert 'surfaces' in audit,audit
    records=penb.input_map(project)
    for item in records['zones']['value']['assignments']:
        if item['zone_id']==unheated:item['conditioned']=False
    records['reference_area']['value']['value_m2']=30.*(len(comparison['zones'])-1)
    project=penb.save_inputs(project,penb.Configuration(revision=project.revision,inputs=list(records.values())))
    basis,source=register_profile_source(project,tmp_path,monkeypatch)
    source.rename(source.with_suffix('.txt'));project.evidence[-1].update(filename='design.txt',pages=1)
    comparison['zones'].pop(unheated)
    for data in (comparison['actual'],comparison['classification']['building']):
        data['zones'].pop(unheated)
        interfaces={}
        for face in audit['surfaces']:
            if unheated not in face['space_ids'] or face['boundary']!='Surface':continue
            own=next(z for z in face['space_ids'] if z!=unheated)
            interfaces.setdefault(own,[]).append(face['source_surface'])
            data['zones'][own]['surfaces'].append(dict(data['zones'][own]['surfaces'][0],
                id=face['source_surface'],area_m2=face['opaque_area_m2']))
        data['partitions']=[p for p in data['partitions'] if unheated not in (p['zone_a'],p['zone_b'])]
        data['external_unconditioned']={'u':dict(neighbour(basis,interfaces),geometry_zone_id=unheated)}
    project,body=reviewed_monthly_body(project,audit,comparison,basis)
    monkeypatch.setattr(store,'get',lambda project_id:project)
    with TestClient(app,base_url='http://127.0.0.1:8765') as client:
        out=client.post('/api/projects/monthly-geometry-buffer/penb/monthly-comparison',json=body)
        assert out.status_code==200,out.text
        assert out.json()['energy_reference_area_m2']==60.
        assert unheated not in out.json()['actual']['zones']
