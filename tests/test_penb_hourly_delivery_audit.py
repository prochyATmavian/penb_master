"""Independent reduced circuits for sky radiation and one shared wall mass.

These synthetic physical identities check implementation, not normative
acceptance. They do not read expected results or reuse production node builders.
"""
import math
import numpy as np
import pytest

from backend import epb_building,penb_hourly

BASIS=dict(title='Independent reduced circuits for hourly delivery audit',
    edition='Synthetic algebraic checks2026-10-25',sha256='c'*64,
    locator='One transparent face eliminates to scalarRC; one I/E partition eliminates to three states')
MONTHS=[12]*744+[m for m,n in enumerate([744,672,744,720,744,720,744,744,720,744,720,744],1) for _ in range(n)]


def sky_case(view):
    hours=[]
    for i,m in enumerate(MONTHS):
        ending=i%24+1
        hours.append(dict(month=m,hour_ending=ending,
            temperature_c=10 if i<744 else 10+5*math.sin(2*math.pi*(i-744)/24),
            irradiation_w_m2={'P':0},heating_setpoint_c=-40,cooling_setpoint_c=70,
            airflow_m3_h=0,internal_gains_w=120 if i>=744 and 9<=ending<=17 else 0))
    return penb_hourly.HourlyZone.model_validate(dict(name='Synthetic sky/transparent scalarRC',
        method='ISO-52016-1:2017-6.5-sensible',scope='single_zone_outdoor_sensible',
        source_basis=BASIS,solar_data_policy='nonnegative',floor_area_m2=10,
        air_furniture_capacity_j_m2k=10000,air_capacity_wh_m3k=.34,
        internal_convective_fraction=1,solar_convective_fraction=1,
        heating_convective_fraction=1,cooling_convective_fraction=1,
        heating_capacity_w=0,cooling_capacity_w=0,thermal_bridges_w_k=0,
        sky_temperature_difference_k=11,initial_temperature_c=15,warmup_hours=744,
        surfaces=[dict(id='one-window',kind='window',boundary='outdoors',area_m2=12,
            resistance_m2k_w=.16512064343163538,capacity_j_m2k=0,mass_class='I',
            solar_absorptance=0,window_solar_transmittance=0,solar_plane='P',
            hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=20,hre_w_m2k=4.14,sky_view=view)],hours=hours))


def scalar_sky_reference(case):
    """Massless window+two films eliminate exactly; the air is oneRC node."""
    s=case.surfaces[0];a=s.area_m2
    h=a/(1/s.hci_w_m2k+s.resistance_m2k_w+1/(s.hce_w_m2k+s.hre_w_m2k))
    cdt=case.floor_area_m2*case.air_furniture_capacity_j_m2k/3600
    old=case.initial_temperature_c;result=[]
    for i,hour in enumerate(case.hours):
        equivalent_outdoor=hour.temperature_c-s.sky_view*s.hre_w_m2k*case.sky_temperature_difference_k/(s.hce_w_m2k+s.hre_w_m2k)
        air=(cdt*old+h*equivalent_outdoor+hour.internal_gains_w)/(cdt+h)
        outward=h*(air-equivalent_outdoor)
        face=air-outward/(a*s.hci_w_m2k)
        if i>=744:result.append([air,face,(air+face)/2])
        old=air
    return np.array(result)


def building_from_single(single):
    raw=single.model_dump(mode='json')
    raw.update(id='Z',method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass')
    for h in raw['hours']:h.update(heating_enabled=False,cooling_enabled=False)
    return epb_building.Building.model_validate(dict(name='Synthetic sky building',
        method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',
        source_basis=BASIS,zones=[raw]))


def compare_sky(view):
    case=sky_case(view);expected=scalar_sky_reference(case)
    single=penb_hourly.calculate(case,include_hourly=True,trace_hours=[0,77,4300])
    building=epb_building.calculate(building_from_single(case),include_hourly=True)
    def values(rows):return np.array([[r['air_temperature_c'],r['radiant_temperature_c'],r['operative_temperature_c']] for r in rows])
    a=values(single['hourly']);b=values([r['zones']['Z'] for r in building['hourly']])
    annual_sky=-12*view*4.14*11*8.760
    return dict(view=view,
        single_maximum_temperature_difference_k=float(np.max(abs(a-expected))),
        building_maximum_temperature_difference_k=float(np.max(abs(b-expected))),
        expected_annual_sky_kwh=annual_sky,
        actual_annual_sky_kwh=building['boundary_flow_audit']['annual']['longwave_sky_net_kwh'],
        maximum_traced_node_balance_error_w=max(t['maximum_node_balance_error_w'] for t in single['nodal_trace']),
        maximum_interior_radiation_sum_w=max(abs(t['interior_radiation_sum_w']) for t in single['nodal_trace']),
        production_balance_error_w=building['maximum_whole_zone_balance_error_w'])


@pytest.mark.parametrize('view',[0,.5,1])
def test_sky_radiation_matches_scalar_rc_in_both_solvers_and_is_counted_once(view):
    r=compare_sky(view)
    assert r['single_maximum_temperature_difference_k']<1e-7
    assert r['building_maximum_temperature_difference_k']<1e-7
    assert r['actual_annual_sky_kwh']==pytest.approx(r['expected_annual_sky_kwh'],abs=1e-6)
    assert r['maximum_traced_node_balance_error_w']<1e-7
    assert r['maximum_interior_radiation_sum_w']<1e-7


def partition_case(mass_class,mode):
    zones=[]
    for j,(area,hve) in enumerate([(20,8),(30,12)]):
        hours=[]
        for i,m in enumerate(MONTHS):
            ending=i%24+1;n=i-744
            outside=10 if n<0 else 7+6*math.sin(2*math.pi*n/24)+4*math.sin(2*math.pi*n/168)
            gains=(100 if 9<=ending<=17 else 0) if j==0 else (40 if ending<=6 else 0)
            hours.append(dict(month=m,hour_ending=ending,temperature_c=outside,
                irradiation_w_m2={'P':0},heating_setpoint_c=-40,cooling_setpoint_c=70,
                heating_enabled=False,cooling_enabled=False,
                airflow_m3_h=hve/.34,internal_gains_w=0 if n<0 else gains))
        zones.append(dict(id=f'Z{j+1}',name='Synthetic free room',
            method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass',
            source_basis=BASIS,solar_data_policy='nonnegative',floor_area_m2=area,
            air_furniture_capacity_j_m2k=10000,air_capacity_wh_m3k=.34,
            internal_convective_fraction=1,solar_convective_fraction=1,
            heating_convective_fraction=1,cooling_convective_fraction=1,
            heating_capacity_w=0,cooling_capacity_w=0,thermal_bridges_w_k=0,
            sky_temperature_difference_k=0,initial_temperature_c=15,warmup_hours=744,
            surfaces=[],hours=hours))
    return epb_building.Building.model_validate(dict(name='One physical wall; independent three-state circuit',
        method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',
        source_basis=BASIS,partition_coupling=mode,zones=zones,
        partitions=[dict(id='one-wall',zone_a='Z1',zone_b='Z2',kind='opaque',area_m2=10,
            resistance_m2k_w=2,capacity_j_m2k=175000,mass_class=mass_class,
            hci_a_w_m2k=2.5,hri_a_w_m2k=5.13,hci_b_w_m2k=2.5,hri_b_w_m2k=5.13,
            source_basis=BASIS)]))


def partition_reference(case):
    """I/E wall has one physical mass; four massless nodes eliminate exactly."""
    p=case.partitions[0];a,b=case.zones
    ca=a.floor_area_m2*a.air_furniture_capacity_j_m2k
    cb=b.floor_area_m2*b.air_furniture_capacity_j_m2k
    cw=p.area_m2*p.capacity_j_m2k
    # I is the surface facing B; E is the surface facing A. The entire
    # physical wall resistance lies on the opposite side of that mass.
    ga=p.area_m2/(1/p.hci_a_w_m2k+(p.resistance_m2k_w if p.mass_class=='I' else 0))
    gb=p.area_m2/(1/p.hci_b_w_m2k+(p.resistance_m2k_w if p.mass_class=='E' else 0))
    cdt=np.array([ca,cb,cw])/3600;old=np.full(3,15.);rows=[]
    for i,(ha,hb) in enumerate(zip(a.hours,b.hours)):
        va=ha.airflow_m3_h*a.air_capacity_wh_m3k;vb=hb.airflow_m3_h*b.air_capacity_wh_m3k
        matrix=np.array([[cdt[0]+va+ga,0,-ga],[0,cdt[1]+vb+gb,-gb],[-ga,-gb,cdt[2]+ga+gb]])
        rhs=cdt*old+np.array([va*ha.temperature_c+ha.internal_gains_w,vb*hb.temperature_c+hb.internal_gains_w,0])
        now=np.linalg.solve(matrix,rhs)
        stored=cw*(now[2]-old[2])/3600
        if i>=744:rows.append([*now,stored])
        old=now
    return np.array(rows)


def compare_partition(mass_class,mode):
    case=partition_case(mass_class,mode);expected=partition_reference(case)
    result=epb_building.calculate(case,include_hourly=True)
    actual=np.array([[r['zones']['Z1']['air_temperature_c'],r['zones']['Z2']['air_temperature_c']] for r in result['hourly']])
    stored=np.array([r[0]['storage_change_w'] for r in result['partition_hourly']])
    mass=result['capacity_audit']['shared_constructions'][0]['capacity_j_k']
    return dict(mass_class=mass_class,mode=mode,
        maximum_air_temperature_difference_k=float(np.max(abs(actual-expected[:,:2]))),
        maximum_shared_storage_difference_w=float(np.max(abs(stored-expected[:,3]))),
        physical_shared_capacity_j_k=mass,expected_shared_capacity_j_k=1750000,
        maximum_partition_balance_error_w=result['maximum_partition_balance_error_w'],
        maximum_zone_balance_error_w=result['maximum_whole_zone_balance_error_w'],
        coupling_audit=result['coupling_audit'])


@pytest.mark.parametrize('mass_class',['I','E'])
@pytest.mark.parametrize('mode',['simultaneous_research','annex_d_iterated'])
def test_asymmetric_partition_matches_three_state_transient_and_counts_mass_once(mass_class,mode):
    r=compare_partition(mass_class,mode)
    assert r['maximum_air_temperature_difference_k']<1e-7
    assert r['maximum_shared_storage_difference_w']<1e-7
    assert r['physical_shared_capacity_j_k']==r['expected_shared_capacity_j_k']
    assert r['maximum_partition_balance_error_w']<1e-7
    assert r['maximum_zone_balance_error_w']<1e-7
    if mode=='annex_d_iterated':
        assert not r['coupling_audit']['annex_d_implemented']
        assert r['coupling_audit']['simultaneous_physical_equations_closed']


def compare_closed_pulse(mass_class,mode):
    case=partition_case(mass_class,mode)
    for j,z in enumerate(case.zones):
        for i,h in enumerate(z.hours):
            h.airflow_m3_h=0
            h.internal_gains_w=100 if j==0 and i==744+77 else 0
    result=epb_building.calculate(case,include_hourly=True)
    # One100W hour puts exactly360kJ into a closed passive system. The
    # terminal common temperature depends only on *physical* total capacity,
    # independent of the five-node arrangement or implementation matrices.
    heat_j=100*3600
    if mode=='uncoupled_iso52016':
        expected=[15+heat_j/(200000+1750000/2),15]
    else:
        expected=[15+heat_j/(200000+300000+1750000)]*2
    actual=[result['hourly'][-1]['zones'][key]['air_temperature_c'] for key in ['Z1','Z2']]
    return dict(mass_class=mass_class,mode=mode,heat_pulse_j=heat_j,
        expected_final_air_c=expected,actual_final_air_c=actual,
        maximum_final_temperature_difference_k=max(abs(a-b) for a,b in zip(actual,expected)),
        total_physical_capacity_j_k=result['capacity_audit']['total_physical_j_k'],
        maximum_partition_balance_error_w=result['maximum_partition_balance_error_w'],
        maximum_zone_balance_error_w=result['maximum_whole_zone_balance_error_w'],
        annual_heating_kwh=result['annual_heating_need_kwh'],
        annual_cooling_kwh=result['annual_cooling_need_kwh'])


@pytest.mark.parametrize('mass_class',['IE','D'])
@pytest.mark.parametrize('mode',['simultaneous_research','annex_d_iterated','uncoupled_iso52016'])
def test_closed_heat_pulse_checks_total_capacity_and_adiabatic_zone_cut(mass_class,mode):
    r=compare_closed_pulse(mass_class,mode)
    assert r['maximum_final_temperature_difference_k']<1e-7
    assert r['total_physical_capacity_j_k']==2250000
    assert r['annual_heating_kwh']==r['annual_cooling_kwh']==0
    assert r['maximum_partition_balance_error_w']<1e-7
    assert r['maximum_zone_balance_error_w']<1e-7
