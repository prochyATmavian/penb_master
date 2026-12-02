"""Independent reduced circuits, conservation, bounded control and real replay."""
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

from backend import epb_building as b, epb_workbench as work, store
from backend.app import app
from backend.models import demo_document

BASE=Path(__file__).resolve().parents[1]/'validation/penb/epb-2026'
BASIS=dict(title='Analytic two-room ventilation and shared-wall circuit',edition='independent steady-state reduction',locator='10 W/K ventilation each; 25 W/K internal convection; 5 W/K wall conduction')
BASIS['sha256']=hashlib.sha256(BASIS['locator'].encode()).hexdigest()


def analytic_case(*,outside=0,heat_b=10000,cool_b=10000,wall_capacity=0):
    months=[12]*744+[m for m,n in enumerate([744,672,744,720,744,720,744,744,720,744,720,744],1) for _ in range(n)]
    zones=[]
    for i,target in enumerate([20,16]):
        hours=[dict(month=m,hour_ending=n%24+1,temperature_c=outside,irradiation_w_m2={'dummy':0},
            heating_setpoint_c=target,cooling_setpoint_c=27,airflow_m3_h=10/.34,internal_gains_w=0) for n,m in enumerate(months)]
        zones.append(dict(id=f'Z{i+1}',name=f'Analytic room {i+1}',method='EPB-Center-3.00-research',
            scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=BASIS,solar_data_policy='nonnegative',
            floor_area_m2=20,air_furniture_capacity_j_m2k=10000,air_capacity_wh_m3k=.34,
            internal_convective_fraction=1,solar_convective_fraction=1,heating_convective_fraction=1,cooling_convective_fraction=1,
            heating_capacity_w=10000 if i==0 else heat_b,cooling_capacity_w=10000 if i==0 else cool_b,
            thermal_bridges_w_k=0,sky_temperature_difference_k=0,initial_temperature_c=20,warmup_hours=744,surfaces=[],hours=hours))
    return b.Building.model_validate(dict(name='Independent analytic two-room check',method='EPB-Center-3.00-coupled-research',
        scope='coupled_zones_shared_partitions',source_basis=BASIS,zones=zones,
        partitions=[dict(id='wall',zone_a='Z1',zone_b='Z2',area_m2=10,resistance_m2k_w=2,capacity_j_m2k=wall_capacity,
            mass_class='D',hci_a_w_m2k=2.5,hri_a_w_m2k=5.13,hci_b_w_m2k=2.5,hri_b_w_m2k=5.13,source_basis=BASIS)]))


def test_independent_steady_state_circuit_both_zones_and_every_hour():
    r=b.calculate(analytic_case(),include_hourly=True)
    # Closed form: face difference = 25/(25+5)*(20-16) = 10/3 K.
    # Faces 59/3 and 49/3 C; air 61/3 and 47/3 C.
    # P1 = 10*(61/3)+25*(2/3) = 220 W; P2 = 140 W.
    assert r['annual_heating_need_kwh']==pytest.approx(360*8.760,abs=1e-7)
    assert r['annual_cooling_need_kwh']==0
    for row in r['hourly']:
        a,c=row['zones']['Z1'],row['zones']['Z2']
        assert a['power_w']==pytest.approx(220,abs=1e-7)
        assert c['power_w']==pytest.approx(140,abs=1e-7)
        assert a['air_temperature_c']==pytest.approx(61/3,abs=1e-8)
        assert c['radiant_temperature_c']==pytest.approx(49/3,abs=1e-8)
    assert r['maximum_whole_zone_balance_error_w']<1e-7 and r['maximum_partition_balance_error_w']<1e-7
    boundary=r['boundary_flow_audit']
    assert boundary['annual']['ventilation_net_kwh']==pytest.approx(-360*8.760,abs=1e-7)
    assert sum(boundary['annual'].values())==pytest.approx(r['annual_balance']['external_boundary_net_kwh'],abs=1e-7)
    assert all(row['surface_conduction_net_kwh']==0 for row in boundary['monthly'])


@pytest.mark.parametrize('basis',['current_air','previous_hour_air'])
def test_zero_recovery_matches_unrecovered_flow(basis):
    original=analytic_case(wall_capacity=100000)
    raw=original.model_dump(mode='json')
    for z in raw['zones']:
        z['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=0,extract_temperature_basis=basis)
        for h in z['hours']:
            h['mechanical_airflow_m3_h']=h['airflow_m3_h'];h['airflow_m3_h']=0
    expected=b.calculate(original,include_hourly=True)
    result=b.calculate(b.Building.model_validate(raw),include_hourly=True)
    assert result['hourly']==expected['hourly']
    assert result['annual_balance']==expected['annual_balance']


def test_current_air_recovery_is_equivalent_to_reduced_outdoor_flow():
    original=analytic_case(wall_capacity=100000)
    raw=original.model_dump(mode='json')
    for z in raw['zones']:
        z['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=.8,extract_temperature_basis='current_air')
        for h in z['hours']:
            h['mechanical_airflow_m3_h']=h['airflow_m3_h']/(1-.8);h['airflow_m3_h']=0
    expected=b.calculate(original,include_hourly=True)
    result=b.calculate(b.Building.model_validate(raw),include_hourly=True)
    assert result['annual_heating_need_kwh']==pytest.approx(expected['annual_heating_need_kwh'],abs=1e-8)
    for a,e in zip(result['hourly'],expected['hourly']):
        for key in ['Z1','Z2']:
            assert a['zones'][key]['power_w']==pytest.approx(e['zones'][key]['power_w'],abs=1e-8)


def test_previous_air_recovery_matches_independent_causal_air_capacitance():
    raw=analytic_case().model_dump(mode='json')
    for z in raw['zones']:
        z['heating_capacity_w']=z['cooling_capacity_w']=0
        z['ventilation_heat_recovery']=dict(source_basis=BASIS,sensible_efficiency=.8,extract_temperature_basis='previous_hour_air')
        for n,h in enumerate(z['hours']):
            h['airflow_m3_h']=0;h['mechanical_airflow_m3_h']=10/.34
            h['temperature_c']=10 if n<744 else (0 if n%2 else 15)
    result=b.calculate(b.Building.model_validate(raw),include_hourly=True)
    temperature=20;capacity=20*10000/3600
    for n,h in enumerate(raw['zones'][0]['hours']):
        temperature=(capacity*temperature+10*(.8*temperature+.2*h['temperature_c']))/(capacity+10)
        if n>=744:
            for zone in result['hourly'][n-744]['zones'].values():
                assert zone['air_temperature_c']==pytest.approx(temperature,abs=1e-9)
    assert result['maximum_whole_zone_balance_error_w']<1e-7
    assert result['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-7
    assert sum(result['boundary_flow_audit']['annual'].values())==pytest.approx(result['annual_balance']['external_boundary_net_kwh'],abs=1e-7)
    assert result['heat_recovery_audit']['Z1']['operating_hours']==8760
    assert not result['heat_recovery_audit']['Z1']['full_normative_validation']


def test_mechanical_airflow_cannot_be_silently_dropped():
    raw=analytic_case().model_dump(mode='json')
    raw['zones'][0]['hours'][0]['mechanical_airflow_m3_h']=100
    with pytest.raises(ValidationError,match='Mechanické větrání'):b.Building.model_validate(raw)


@pytest.mark.parametrize('fraction',[0.,.4,1.])
def test_explicit_hourly_gain_split_matches_independent_symmetric_circuit(fraction):
    case=analytic_case()
    for z in case.zones:
        for h in z.hours:
            h.heating_setpoint_c=20
            h.internal_gains_w=100
            h.internal_convective_fraction=fraction
    result=b.calculate(case,include_hourly=True)
    # Symmetry removes wall conduction. Face-air=(1-f)*100/25 K,
    # air=20-(1-f)*100/50 C, P=10*air-100=80+20*f W.
    power=80+20*fraction
    assert result['annual_heating_need_kwh']==pytest.approx(2*power*8.760,abs=1e-7)
    assert all(row['zones']['Z1']['power_w']==pytest.approx(power,abs=1e-7) for row in result['hourly'])
    assert result['maximum_whole_zone_balance_error_w']<1e-7
    assert result['maximum_partition_balance_error_w']<1e-7


def test_hourly_gain_split_falls_back_per_hour_and_not_to_previous_override():
    case=analytic_case(wall_capacity=10000)
    for z in case.zones:
        for n,h in enumerate(z.hours):
            h.heating_setpoint_c=20;h.internal_gains_w=100
            h.internal_convective_fraction=0 if n%2 else None
    mixed=b.calculate(case,include_hourly=True)
    for z in case.zones:
        for n,h in enumerate(z.hours):h.internal_convective_fraction=0 if n%2 else 1
    explicit=b.calculate(case,include_hourly=True)
    assert mixed['annual_heating_need_kwh']==explicit['annual_heating_need_kwh']
    assert mixed['hourly']==explicit['hourly']
    assert mixed['maximum_whole_zone_balance_error_w']<1e-7


def test_two_node_internal_door_matches_independent_resistance_circuit():
    raw=analytic_case().model_dump(mode='json')
    raw['partitions'][0]['kind']='window'
    case=b.Building.model_validate(raw)
    result=b.calculate(case,include_hourly=True)
    # No stored energy: two surface nodes are the exact two-film circuit.
    assert result['annual_heating_need_kwh']==pytest.approx(360*8.760,abs=1e-7)
    assert all(row['zones']['Z1']['power_w']==pytest.approx(220,abs=1e-7) for row in result['hourly'])
    assert result['maximum_partition_balance_error_w']<1e-7
    raw['partitions'][0]['capacity_j_m2k']=100
    with pytest.raises(ValueError,match='nemá tepelnou kapacitu'):
        b.Building.model_validate(raw)


def test_unheated_room_is_solved_not_outdoor_and_receives_energy():
    r=b.calculate(analytic_case(heat_b=0,cool_b=0),include_hourly=True)
    # Reduced three resistors, not our five-node discretisation:
    # (2*25+5)*faceA-5*faceB=2*25*20
    # -5*faceA+(25*10/(25+10)+5)*faceB=0.
    face_a,face_b=np.linalg.solve([[55,-5],[-5,25*10/35+5]],[1000,0])
    air_b=25/35*face_b; air_a=40-face_a
    power=10*air_a+25*(air_a-face_a)
    for row,contact in zip(r['hourly'],r['partition_hourly']):
        assert row['zones']['Z2']['air_temperature_c']==pytest.approx(air_b,abs=1e-8)
        assert row['zones']['Z2']['power_w']==0
        assert row['zones']['Z1']['power_w']==pytest.approx(power,abs=1e-7)
        assert contact[0]['into_b_w']>0
    assert air_b>0 and r['zones'][1]['annual_heating_need_kwh']==0


def test_simultaneous_heating_and_cooling_do_not_cancel_the_energy_totals():
    c=analytic_case(outside=18)
    for h in c.zones[1].hours: h.heating_setpoint_c=10; h.cooling_setpoint_c=16
    r=b.calculate(c,include_hourly=True)
    assert r['annual_heating_need_kwh']==pytest.approx(40*8.760,abs=1e-7)
    assert r['annual_cooling_need_kwh']==pytest.approx(40*8.760,abs=1e-7)
    assert r['hourly'][0]['zones']['Z1']['power_w']==pytest.approx(40,abs=1e-7)
    assert r['hourly'][0]['zones']['Z2']['power_w']==pytest.approx(-40,abs=1e-7)


def test_capacity_shortfall_and_thermal_mass_balance_are_exposed():
    c=analytic_case(wall_capacity=100000)
    c.zones[0].heating_capacity_w=100
    for h in c.zones[1].hours:
        h.heating_setpoint_c=16 if h.hour_ending<12 else 12
    r=b.calculate(c,include_hourly=True)
    assert r['zones'][0]['unmet_heating_hours']>0
    assert r['zones'][0]['maximum_heating_shortfall_k']>1
    assert max(h['zones']['Z1']['power_w'] for h in r['hourly'])<=100+1e-7
    assert any(abs(cs[0]['storage_change_w'])>1 for cs in r['partition_hourly'])
    for cs in r['partition_hourly']:
        x=cs[0]
        assert x['into_a_w']+x['into_b_w']+x['storage_change_w']==pytest.approx(x['distributed_gains_w'],abs=1e-7)
    balance=r['annual_balance']
    assert balance['storage_change_kwh']==pytest.approx(balance['heating_kwh']-balance['cooling_kwh']+balance['internal_gains_kwh']+balance['transmitted_solar_kwh']+balance['external_boundary_net_kwh'],abs=1e-7)


def test_radiant_gains_and_reversed_partition_preserve_capacity_and_energy():
    case=analytic_case(wall_capacity=100000)
    for z in case.zones:
        z.internal_convective_fraction=.4; z.heating_convective_fraction=.5; z.cooling_convective_fraction=.7
        for h in z.hours: h.internal_gains_w=500 if h.hour_ending<12 else 0
    baseline=b.calculate(case,include_hourly=True)
    raw=case.model_dump(mode='json');p=raw['partitions'][0];p['zone_a'],p['zone_b']=p['zone_b'],p['zone_a']
    reverse=b.calculate(b.Building.model_validate(raw),include_hourly=True)
    assert baseline['annual_heating_need_kwh']==pytest.approx(reverse['annual_heating_need_kwh'],abs=1e-7)
    assert baseline['maximum_partition_balance_error_w']<1e-7
    assert any(cs[0]['distributed_gains_w']>100 for cs in baseline['partition_hourly'])
    for a,c in zip(baseline['partition_hourly'],reverse['partition_hourly']):
        assert a[0]['into_a_w']==pytest.approx(c[0]['into_b_w'],abs=1e-7)
        assert a[0]['storage_change_w']==pytest.approx(c[0]['storage_change_w'],abs=1e-7)


def test_slab_and_outdoor_boundaries_remain_distinct_in_coupled_solver():
    from backend import epb_research
    raw=json.loads(gzip.decompress((BASE/'SFHn-research-input.json.gz').read_bytes()))
    raw['surfaces']=[s for s in raw['surfaces'] if s['boundary']!='internal_mass']
    single=epb_research.calculate(epb_research.Zone.model_validate(raw))
    p=analytic_case().partitions[0].model_dump(mode='json');p['area_m2']=1e-7;p['mass_class']='D'
    # Vanishing contact area: two copies converge to the independently tested
    # single-zone ground+outdoor kernel, without changing its expected fixture.
    case=b.Building.model_validate(dict(name='Two weakly connected slab zones',method='EPB-Center-3.00-coupled-research',
        scope='coupled_zones_shared_partitions',source_basis=raw['source_basis'],
        zones=[dict(raw,id='Z1'),dict(raw,id='Z2')],partitions=[p]))
    result=b.calculate(case)
    assert result['annual_heating_need_kwh']==pytest.approx(2*single['annual_heating_need_kwh'],abs=.001)
    assert result['annual_cooling_need_kwh']==pytest.approx(2*single['annual_cooling_need_kwh'],abs=.001)
    assert set(result['grounds'])=={'Z1','Z2'}
    assert any('D28' in w for w in result['warnings'])
    boundary=result['boundary_flow_audit']
    assert sum(boundary['annual'].values())==pytest.approx(result['annual_balance']['external_boundary_net_kwh'],abs=1e-6)
    assert sum(s['conduction_net_kwh'] for s in boundary['surfaces'])==pytest.approx(boundary['annual']['surface_conduction_net_kwh'],abs=1e-6)
    assert sum(s['absorbed_solar_kwh'] for s in boundary['surfaces'])==pytest.approx(boundary['annual']['absorbed_solar_kwh'],abs=1e-6)
    assert any(s['boundary']=='ground' for s in boundary['surfaces'])
    assert all(s['net_kwh']==pytest.approx(s['conduction_net_kwh']+s['absorbed_solar_kwh']+s['longwave_sky_net_kwh'],abs=1e-6) for s in boundary['surfaces'])


@pytest.mark.parametrize('error',['self','missing','duplicate','weather','time','hri','airflow','part_same_zone'])
def test_invalid_contacts_and_unimplemented_physics_are_rejected(error):
    raw=analytic_case().model_dump(mode='json')
    if error=='self':raw['partitions'][0]['zone_b']='Z1'
    if error=='missing':raw['partitions'][0]['zone_b']='missing'
    if error=='duplicate':raw['zones'][1]['id']='Z1'
    if error=='weather':raw['zones'][1]['hours'][0]['temperature_c']=9
    if error=='time':raw['zones'][1]['hours'].pop()
    if error=='hri':raw['partitions'].append({**raw['partitions'][0],'id':'other wall','hri_b_w_m2k':4})
    if error=='airflow':raw['partitions'][0]['airflow_m3_h']=10
    if error=='part_same_zone':raw['zones'][0]['surfaces']=[dict(id='unsupported',kind='opaque',boundary='internal_mass',area_m2=1,resistance_m2k_w=1,
        capacity_j_m2k=10000,mass_class='D',solar_absorptance=0,window_solar_transmittance=0,solar_plane='dummy',hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=2.5,hre_w_m2k=5.13,sky_view=0)]
    with pytest.raises(ValidationError):b.Building.model_validate(raw)


def test_actual_epb_geometry_reference_differences_stay_diagnostic_and_unheated_zone_stays_off():
    case,source=work.load_case('MuZo')
    assert len(case.zones)==3 and len(case.partitions)==2
    assert source['comparison_kind']=='different_boundary_algorithm'
    r=work.compute(case)
    comparison=work.reference_comparison('MuZo',r)
    assert comparison['status']=='diagnostic' and len(comparison['differences'])==3
    assert abs(comparison['differences'][0]['annual_heating_need_kwh']['difference'])>1
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    changed=work.shifted(case,-2)
    assert changed.zones[2].model_dump_json()==case.zones[2].model_dump_json()
    scenario=work.compute(changed,include_hourly=False)
    assert scenario['annual_heating_need_kwh']<r['annual_heating_need_kwh']
    assert scenario['zones'][2]['annual_heating_need_kwh']==0
    assert not scenario['can_issue'] and not scenario['full_czech_penb_validated']


def test_api_async_export_and_replay_all_zone_temperatures_and_partition_flows(tmp_path,monkeypatch):
    import importlib
    module=importlib.import_module('backend.app')
    class Immediate:
        def submit(self,fn,*args):fn(*args)
    monkeypatch.setattr(module,'POOL',Immediate());monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    doc=store.save(demo_document('coupled-contract'));before=store.get(doc.id).model_dump_json()
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    case=analytic_case(wall_capacity=100000)
    response=client.post('/api/penb/epb/building',json=case.model_dump(mode='json'))
    assert response.status_code==200,response.text
    assert response.json()['hourly'] is None and not response.json()['can_issue']
    response=client.post(f'/api/projects/{doc.id}/penb/epb/run',json=dict(revision=doc.revision,case_id='custom',case=case.model_dump(mode='json'),
        heating_offset_k=-2,acknowledgement='research_not_penb'))
    assert response.status_code==200,response.text
    job=store.get_job(response.json()['id']);assert job['status']=='complete',job
    result=job['result'];assert len(result['scenario']['zones'])==2 and result['heating_change_kwh']<0
    assert store.get(doc.id).model_dump_json()==before
    bundle=client.get(result['files']['replay.zip']);assert bundle.status_code==200
    path=tmp_path/'replay.zip';path.write_bytes(bundle.content)
    from scripts.replay_epb_research import replay
    assert replay(path)['zones_per_case']==2
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as arc:
        assert len(list(csv.DictReader(io.StringIO(arc.read('hourly.csv').decode()))))==2*8760
        contacts=list(csv.DictReader(io.StringIO(arc.read('partitions.csv').decode())))
        assert len(contacts)==2*8760
        for n,digest in json.loads(arc.read('manifest.json'))['files'].items():assert hashlib.sha256(arc.read(n)).hexdigest()==digest
    assert client.get(result['files']['report.html']).status_code==200
    assert 'Místnosti' in client.get(result['files']['report.html']).text


def test_replay_rejects_nonfinite_values_and_missing_month_or_changed_zone_total():
    from scripts.replay_epb_research import compare_number,compare_tree
    with pytest.raises(ValueError):compare_number(float('nan'),1.)
    with pytest.raises(ValueError):compare_tree({'monthly':[]},{'monthly':[{'month':1}]})
    with pytest.raises(ValueError):compare_tree({'zones':[{'heating':1.}]},{'zones':[{'heating':2.}]})
