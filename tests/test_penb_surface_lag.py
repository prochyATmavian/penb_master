"""Production D.2 lagged surfaces against independent isolated recurrences.

All numeric bounds below are internal algebraic accuracy checks, not new
normative/vendor tolerances. Original source inputs/targets are never edited.
"""
from functools import lru_cache
from pathlib import Path
import gzip,hashlib,importlib.util,json,os
import numpy as np
import pytest
from backend import epb_building as building,penb_surface_lag,penb_airflow,penb_pressure_airflow
from test_epb_building import analytic_case,BASIS
from test_penb_ground import basement

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('independent_annex_d_reference',ROOT/'artifacts/penb-delivery-2026-10-25/thermal/annex_d_prototype.py')
reference=importlib.util.module_from_spec(spec);spec.loader.exec_module(reference)
METRICS={}


def delayed(case):
    case=case.model_copy(deep=True);case.partition_coupling=penb_surface_lag.METHOD
    return building.calculate(case,include_hourly=True)


def endpoints(result):
    rows=[]
    for h,contacts in zip(result['hourly'],result['partition_hourly']):
        copies={c['zone_id']:c for c in contacts[0]['copies']}
        rows.append([h['zones']['Z1']['air_temperature_c'],h['zones']['Z2']['air_temperature_c'],
            copies['Z1']['own_surface_temperature_c'],copies['Z2']['own_surface_temperature_c'],
            h['zones']['Z1']['power_w'],h['zones']['Z2']['power_w'],
            copies['Z1']['previous_neighbour_surface_c'],copies['Z2']['previous_neighbour_surface_c']])
    return np.array(rows)


@lru_cache(maxsize=None)
def run(cls,controlled=False):
    case=reference.synthetic_case(cls,controlled=controlled);before=case.model_dump_json()
    result=delayed(case);values=endpoints(result)
    expected=reference.reduced_endpoint_reference(case) if cls in ['I','E','IE'] else reference.independent_ladder_reference(case)
    difference=np.max(abs(values-expected),axis=0)
    METRICS[cls+('_controlled' if controlled else '_free')]=dict(maximum_independent_difference_by_column=difference.tolist(),
        physical_partition_capacity_j_k=result['capacity_audit']['shared_constructions'][0]['capacity_j_k'],
        active_total_capacity_j_k=result['capacity_audit']['local_algorithm_states']['active_total_j_k'],
        maximum_local_balance_error_w=result['maximum_local_zone_balance_error_w'],
        maximum_copy_balance_error_w=result['maximum_partition_balance_error_w'],
        maximum_lagged_boundary_sum_w=result['maximum_lagged_partition_boundary_net_w'],
        annual_balance=result['annual_balance'],implementation_sha256=result['implementation_sha256'])
    assert case.model_dump_json()==before
    # Keep small immutable evidence, not hundreds of thousands of copied nodes.
    selected={k:result[k] for k in ['coupling_audit','capacity_audit','annual_balance','boundary_flow_audit',
        'maximum_matrix_residual_w','maximum_whole_zone_balance_error_w','maximum_partition_balance_error_w',
        'maximum_local_zone_balance_error_w','monthly_zone_balance','initial_state_audit','can_issue','full_czech_penb_validated']}
    return values,difference,selected


@pytest.fixture(scope='module',autouse=True)
def save_fresh_metrics(tmp_path_factory):
    yield
    qa_root=os.environ.get('REBUILD_PENB_QA_ROOT')
    destination=(Path(qa_root)/'surface-lag'/('pid-'+str(os.getpid())) if qa_root
                 else tmp_path_factory.mktemp('surface-lag-evidence'))
    destination.mkdir(parents=True,exist_ok=True)
    (destination/'independent-hourly-metrics.json').write_text(json.dumps(dict(
        scope='Fresh production executions against independent prototype references; not formal method acceptance',
        numeric_bounds='Internal algebraic accuracy only; no original target or tolerance changed',
        columns=['airA','airB','surfaceA','surfaceB','powerA','powerB','previousSurfaceB','previousSurfaceA'],
        runs=METRICS,normative_acceptance=False),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


@pytest.mark.parametrize('cls',['I','E','IE'])
@pytest.mark.parametrize('controlled',[False,True])
def test_production_full_year_matches_independent_endpoint_rc(cls,controlled,record_property):
    values,difference,result=run(cls,controlled)
    record_property('maximum_independent_difference',float(max(difference)))
    assert max(difference)<1e-7
    assert np.array_equal(values[1:,6],values[:-1,3])
    assert np.array_equal(values[1:,7],values[:-1,2])
    assert result['coupling_audit']['annex_d_previous_hour_boundary_implemented']
    assert not result['coupling_audit']['annex_d_implemented']
    assert not result['coupling_audit']['simultaneous_physical_equations_closed']
    assert not result['can_issue'] and not result['full_czech_penb_validated']


@pytest.mark.parametrize('cls',['D','M'])
def test_distributed_or_middle_capacity_matches_independent_ladder(cls,record_property):
    _,difference,_=run(cls)
    record_property('maximum_independent_difference',float(max(difference)))
    assert max(difference)<1e-7


@pytest.mark.parametrize('cls,ratio',[('I',1),('E',1),('IE',1),('D',1.75),('M',2)])
def test_physical_inventory_and_local_storage_are_distinct_and_balances_close(cls,ratio):
    _,_,r=run(cls);capacity=r['capacity_audit']
    assert capacity['total_physical_j_k']==2250000
    assert capacity['local_algorithm_states']['active_total_j_k']==500000+ratio*1750000
    assert sum(c['active_local_copy_capacity_j_k'] for c in r['coupling_audit']['local_copies'])==ratio*1750000
    for key in ['maximum_matrix_residual_w','maximum_whole_zone_balance_error_w','maximum_local_zone_balance_error_w','maximum_partition_balance_error_w']:
        assert r[key]<1e-7
    b=r['annual_balance'];f=r['boundary_flow_audit']['annual']
    assert b['storage_change_kwh']==pytest.approx(b['heating_kwh']-b['cooling_kwh']+b['internal_gains_kwh']+b['transmitted_solar_kwh']+b['external_boundary_net_kwh']+b['lagged_partition_boundary_net_kwh'],abs=1e-7)
    assert sum(f.values())==pytest.approx(b['external_boundary_net_kwh']+b['lagged_partition_boundary_net_kwh'],abs=1e-7)
    assert r['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-7


def test_order_independence_keeps_solid_boundaries_frozen():
    c=reference.synthetic_case('IE');expected=run('IE')[0]
    c.zones.reverse()
    actual=endpoints(delayed(c))
    assert np.array_equal(actual,expected)


def test_explicit_initial_air_and_mean_wall_states_provide_first_boundary():
    c=reference.synthetic_case('D');c.zones[0].initial_temperature_c=10;c.zones[1].initial_temperature_c=30
    r=delayed(c);a=r['initial_state_audit']
    assert a['air_temperature_c']==dict(Z1=10.,Z2=30.)
    assert all(row['active_node_temperatures_c']==[20.]*4 for row in a['local_copies'])
    assert all(row['temperature_c']==20 for row in a['first_prescribed_surfaces_c'])


def test_source940_multiface_radiation_solar_floor_exception_unchanged_without_d2_edge():
    path=ROOT/'validation/penb/iso52016-current-2026-10-19/940-input.json.gz'
    raw=json.loads(gzip.decompress(path.read_bytes()))
    zone=dict(raw,id='940',method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass')
    c=building.Building.model_validate(dict(name='Source940 no adjacent partition',method='EPB-Center-3.00-coupled-research',
        scope='coupled_zones_shared_partitions',source_basis=raw['source_basis'],zones=[zone]))
    base=building.calculate(c,include_hourly=True);new=delayed(c)
    keys=['power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c']
    a=np.array([[h['zones']['940'][k] for k in keys] for h in base['hourly']])
    b=np.array([[h['zones']['940'][k] for k in keys] for h in new['hourly']])
    assert np.max(abs(a-b))<1e-7
    assert b[77,0]==pytest.approx(402.53835221214956,abs=1e-7)
    assert new['annual_balance']['lagged_partition_boundary_net_kwh']==0
    assert new['annual_heating_need_kwh']==pytest.approx(base['annual_heating_need_kwh'],abs=1e-7)
    assert new['annual_cooling_need_kwh']==pytest.approx(base['annual_cooling_need_kwh'],abs=1e-7)
    METRICS['source940_no_edge']=dict(maximum_hourly_difference_by_column=np.max(abs(a-b),axis=0).tolist(),
        january04_hour06_power_w=float(b[77,0]),source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),normative_acceptance=False)


def basement_case():
    raw=analytic_case().model_dump(mode='json');raw['zones']=raw['zones'][:1];raw['partitions']=[]
    ground=basement(perimeter_bridge_w_mk=0,thickness_internal_resistance_m2k_w=None,
        interior_surface_resistance_m2k_w=1/5.83,wall_interior_surface_resistance_m2k_w=1/7.63)
    z=raw['zones'][0];z['floor_area_m2']=100;z['ground']=ground.model_dump(mode='json');z['surfaces']=[]
    for name,role,area,res,hci,boundary in [('floor','floor',100,4,.7,'ground'),('wall','wall',80,1,2.5,'ground'),('roof',None,100,4,5,'outdoors')]:
        z['surfaces'].append(dict(id=name,kind='opaque',ground_role=role,boundary=boundary,area_m2=area,
            resistance_m2k_w=res,capacity_j_m2k=110000,mass_class='D',solar_plane='dummy',solar_absorptance=0,
            window_solar_transmittance=0,sky_view=0,hci_w_m2k=hci,hri_w_m2k=5.13,
            hce_w_m2k=24.14 if boundary=='outdoors' else 0,hre_w_m2k=0))
    return building.Building.model_validate(raw)


def test_existing_ground_network_and_its_open_method_audit_are_preserved():
    c=basement_case();base=building.calculate(c,include_hourly=True);new=delayed(c)
    assert new['grounds']==base['grounds']
    assert new['annual_heating_need_kwh']==pytest.approx(base['annual_heating_need_kwh'],abs=1e-7)
    assert max(abs(a['zones']['Z1']['power_w']-b['zones']['Z1']['power_w']) for a,b in zip(base['hourly'],new['hourly']))<1e-7
    assert not new['grounds']['Z1']['hourly_elements']['floor']['hourly_resistance_audit']['normative_mapping_verified']


def test_directed_airflow_uses_current_donor_air_in_topological_order():
    c=reference.synthetic_case('IE');c.partitions[0].capacity_j_m2k=0
    c.directed_airflow=penb_airflow.DirectedNetwork(method='iso52016_one_way_airflow',source_basis=BASIS,
        air_capacity_wh_m3k=.34,transfers=[dict(id='air',source_zone='Z1',target_zone='Z2',flow_m3_h=30)],
        outdoor_supply_m3_h=dict(Z1=30,Z2=0),outdoor_exhaust_m3_h=dict(Z1=0,Z2=30))
    c.zones.reverse();r=delayed(c)
    # Independent scalar balances at each hour. Wall face resistance remains
    # fullR with last-hour opposite face; current donor air enters receiver.
    ca=[200000/3600,300000/3600];ve=[8.,12.];hc=25.;g=5.;cpflow=30*.34
    air=[15.,15.];face=[15.,15.];expected=[]
    zones={z.id:z for z in c.zones}
    for n in range(9504):
        nowair=[];nowface=[]
        for j,zid in enumerate(['Z1','Z2']):
            h=zones[zid].hours[n];a=ca[j]+ve[j]+cpflow+hc;d=hc+g
            forcing=ca[j]*air[j]+ve[j]*h.temperature_c+h.internal_gains_w
            forcing+=cpflow*(h.temperature_c if j==0 else nowair[0])
            b=g*face[1-j];det=a*d-hc*hc
            nowair.append((d*forcing+hc*b)/det);nowface.append((a*b+hc*forcing)/det)
        if n>=744:expected.append(nowair)
        air=nowair;face=nowface
    actual=np.array([[h['zones']['Z1']['air_temperature_c'],h['zones']['Z2']['air_temperature_c']] for h in r['hourly']])
    assert np.max(abs(actual-np.array(expected)))<1e-7
    assert r['directed_airflow_audit']['zone_order']==['Z1','Z2']
    assert r['maximum_local_zone_balance_error_w']<1e-7


@pytest.mark.parametrize('basis',['current_air','previous_hour_air'])
def test_zero_recovery_preserves_the_same_delayed_partition_system(basis):
    c=reference.synthetic_case('IE');expected=run('IE')[0]
    for z in c.zones:
        z.ventilation_heat_recovery=building.HeatRecovery(source_basis=BASIS,sensible_efficiency=0,extract_temperature_basis=basis)
        for h in z.hours:h.mechanical_airflow_m3_h=h.airflow_m3_h;h.airflow_m3_h=0
    assert np.max(abs(endpoints(delayed(c))-expected))<1e-7


@pytest.mark.parametrize('basis',['current_air','previous_hour_air'])
def test_nonzero_recovery_matches_independent_single_air_recurrence(basis):
    c=reference.synthetic_case('IE');c.zones=c.zones[:1];c.partitions=[]
    z=c.zones[0];z.surfaces=[building.Surface(id='adiabatic',kind='opaque',boundary='adiabatic',area_m2=10,
        resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',solar_absorptance=0,window_solar_transmittance=0,
        solar_plane='P',hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=0,hre_w_m2k=0,sky_view=0)]
    z.ventilation_heat_recovery=building.HeatRecovery(source_basis=BASIS,sensible_efficiency=.8,extract_temperature_basis=basis)
    for h in z.hours:h.mechanical_airflow_m3_h=50/.34;h.airflow_m3_h=10/.34
    r=delayed(c);old=15.;expected=[]
    for n,h in enumerate(z.hours):
        effective=10+50*(1-.8) if basis=='current_air' else 60
        previous_term=0 if basis=='current_air' else 50*.8*(old-h.temperature_c)
        now=(200000/3600*old+effective*h.temperature_c+previous_term+h.internal_gains_w)/(200000/3600+effective)
        if n>=744:expected.append(now)
        old=now
    assert max(abs(h['zones']['Z1']['air_temperature_c']-e) for h,e in zip(r['hourly'],expected))<1e-7


@pytest.mark.parametrize('kind',['air_links','thermal_links'])
def test_unverified_combinations_fail_explicitly_without_silent_substitution(kind):
    c=reference.synthetic_case('IE')
    if kind=='air_links':c.air_links=[building.AirLink(id='door',zone_a='Z1',zone_b='Z2',flow_m3_h=1,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    elif kind=='thermal_links':c.thermal_links=[building.ThermalLink(id='junction',zone_a='Z1',zone_b='Z2',conductance_w_k=1,source_basis=BASIS)]
    elif kind=='buffer':
        from test_penb_unconditioned import building as buffer_building
        c,_=buffer_building()
    else:
        from test_penb_pressure_density import case as pressure_case
        envelope=pressure_case()['envelope']
        c.zones[0].pressure_infiltration=penb_pressure_airflow.ThermalEnvelope(envelope=envelope,wind_speed_multiplier=1,wind_basis=BASIS,balanced_background_flows_only_confirmed=True)
        for z in c.zones:
            for h in z.hours:h.wind_speed_m_s=2
    raw=c.model_dump(mode='json');raw['partition_coupling']=penb_surface_lag.METHOD
    with pytest.raises(ValueError,match={'window':'kind=window','buffer':'external_unconditioned','pressure':'pressure_infiltration'}.get(kind,kind)):
        building.Building.model_validate(raw)


def test_multiple_partitions_and_internal_mass_reach_same_independent_static_limit():
    c=reference.synthetic_case('IE');third=c.zones[1].model_copy(deep=True);third.id='Z3';c.zones.append(third)
    second=c.partitions[0].model_copy(deep=True);second.id='P2';second.zone_a='Z2';second.zone_b='Z3';second.mass_class='D';c.partitions.append(second)
    mass=c.partitions[0].model_copy(deep=True);mass.id='furniture-slab';mass.zone_a=mass.zone_b='Z2';mass.area_m2=2;mass.capacity_j_m2k=70000;mass.mass_class='D';c.internal_masses=[mass]
    for j,z in enumerate(c.zones):
        z.internal_convective_fraction=.4
        for h in z.hours:h.temperature_c=10;h.internal_gains_w=[100,80,40][j]
    c=building.Building.model_validate(c.model_dump(mode='json'))
    direct=building.calculate(c,include_hourly=True);lag=delayed(c)
    for a,b in zip(direct['hourly'][-48:],lag['hourly'][-48:]):
        for zid in ['Z1','Z2','Z3']:
            for key in ['air_temperature_c','radiant_temperature_c','operative_temperature_c']:
                assert a['zones'][zid][key]==pytest.approx(b['zones'][zid][key],abs=1e-7)
    assert lag['capacity_audit']['total_physical_j_k']==direct['capacity_audit']['total_physical_j_k']
    assert len(lag['coupling_audit']['local_copies'])==4
    assert lag['maximum_partition_balance_error_w']<1e-7
    assert lag['monthly_zone_balance']['maximum_hourly_balance_error_w']<1e-7


def test_separate_components_are_permitted_only_by_the_new_explicit_mode():
    c=reference.synthetic_case('IE');c.partitions=[];c.partition_coupling=penb_surface_lag.METHOD
    for z in c.zones:
        z.surfaces=[building.Surface(id='own-adiabatic',kind='opaque',boundary='adiabatic',area_m2=10,
            resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',solar_absorptance=0,window_solar_transmittance=0,
            solar_plane='P',hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=0,hre_w_m2k=0,sky_view=0)]
    c=building.Building.model_validate(c.model_dump(mode='json'));r=building.calculate(c,include_hourly=True)
    assert r['coupling_audit']['local_copies']==[]
    for j,z in enumerate(c.zones):
        old=15.;expected=[];cdt=z.floor_area_m2*z.air_furniture_capacity_j_m2k/3600
        for n,h in enumerate(z.hours):
            ve=h.airflow_m3_h*z.air_capacity_wh_m3k;old=(cdt*old+ve*h.temperature_c+h.internal_gains_w)/(cdt+ve)
            if n>=744:expected.append(old)
        assert max(abs(h['zones'][z.id]['air_temperature_c']-e) for h,e in zip(r['hourly'],expected))<1e-7
    raw=c.model_dump(mode='json');raw['partition_coupling']='simultaneous_research'
    with pytest.raises(ValueError,match='souvislá'):building.Building.model_validate(raw)


def test_public_method_contract_is_stateless_and_does_not_claim_acceptance():
    first=penb_surface_lag.contract();first['supported']['mass_classes'].append('invented')
    second=penb_surface_lag.contract()
    assert second['method']=='annex_d_previous_surface'
    assert second['accounting_scope']==penb_surface_lag.ACCOUNTING
    assert second['supported']['mass_classes']==['I','E','IE','D','M']
    assert not second['normative_acceptance'] and not second['complete_annex_d_implemented']
    assert set(second['rejected'])=={'air_links','thermal_links'}


def test_adapter_and_assessment_preview_transport_enum_and_reject_air_mixing_before_job(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from backend import penb,penb_workflow as workflow,penb_assessment as assessment,penb_project_adapter as adapter,store
    from backend.app import app
    from backend.models import demo_document
    from backend.penb_assessment_models import PreviewRequest
    from test_penb_workflow import supplied
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    def no_annual_calculation(*args,**kwargs):raise AssertionError('Preflight must not execute annual physics.')
    monkeypatch.setattr(penb_surface_lag,'calculate',no_annual_calculation)
    plain=supplied(demo_document('d2-positive-transport'))
    cfg=workflow.configuration(plain);cfg.zone_coupling=penb_surface_lag.METHOD;cfg.stair_mixing_air_changes=0
    compiled=adapter.compile_project(plain,cfg)
    assert compiled['actual'].partition_coupling==penb_surface_lag.METHOD
    preview=assessment.preview(plain,PreviewRequest(revision=plain.revision,configuration=cfg))
    assert preview['configuration']['zone_coupling']==penb_surface_lag.METHOD
    # Real analytical geometry carries an explicit open passage along the
    # complete shared living/bedroom face. No annual result or compiler mocked.
    draft=demo_document('d2-air-mixing-preflight')
    draft.zoning=dict(virtual_boundaries=[dict(id='explicit-open-passage',status='air',
        zone_ids=['living','bedroom'],points=[(6,0),(6,4)])])
    doc=supplied(draft);cfg=workflow.configuration(doc);cfg.zone_coupling=penb_surface_lag.METHOD
    with pytest.raises(ValueError,match='air_links'):adapter.compile_project(doc,cfg)
    with pytest.raises(ValueError,match='air_links'):assessment.preview(doc,PreviewRequest(revision=doc.revision,configuration=cfg))
    # Exercise persisted evidence/workflow too: unsupported configuration
    # cannot advertise a ready preview before any job has been constructed.
    records=penb.input_map(doc)
    for group,fields in workflow.GROUP_FIELDS.items():
        if 'zone_coupling' in fields:records[group]['value'].setdefault('calculation',{})['zone_coupling']=penb_surface_lag.METHOD
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    state=workflow.report(doc)
    assert not state['calculation']['ready_for_working_preview']
    assert 'air_links' in json.dumps(state,ensure_ascii=False)
    saved=store.save(doc)
    with TestClient(app,base_url='http://127.0.0.1') as client:
        response=client.post(f'/api/projects/{saved.id}/penb/assessment/preview',json=dict(revision=saved.revision,configuration=cfg.model_dump(mode='json')))
    assert response.status_code==422,response.text
    assert 'air_links' in response.text
    assert store.jobs(saved.id)==[]


def test_helper_content_participates_in_epb_fingerprint_and_runtime_archive(tmp_path):
    import zipfile
    from backend import epb_research,penb_assessment
    from scripts.package_penb_runtime import package
    names=['epb_building.py','penb_zone_coupling.py','penb_capacity.py','penb_airflow.py','penb_pressure_airflow.py',
        'penb_surface_iteration.py','penb_surface_lag.py','penb_surface_relaxation.py','penb_ground_basement.py','penb_ground_hourly.py','penb_ground_property_package.py','penb_ground_numerical_domain.py','penb_unconditioned.py','penb_reference_ventilation.py','penb_supply_air.py',
        'penb_passive_heat_recovery.py','penb_active_ahu_models.py','penb_duct_native.py','penb_active_moisture_network.py',
        'penb_active_central_ahu.py','penb_signed_room_heat.py','penb_ventilation_fans.py','penb_czech.py','penb_window_shutters.py',
        'penb_operative_bridge.py','penb_boundary_intervention.py']
    contents={name:(ROOT/'backend'/name).read_bytes() for name in names}
    expected=hashlib.sha256(b''.join(contents[name] for name in names)+epb_research.IMPLEMENTATION_SHA256.encode()).hexdigest()
    assert building.IMPLEMENTATION_SHA256==expected
    helpers=['penb_surface_lag.py','penb_surface_relaxation.py','penb_supply_air.py','penb_passive_heat_recovery.py',
             'penb_ventilation_fans.py','penb_czech.py','penb_boundary_intervention.py']
    for helper in helpers:
        altered=dict(contents);altered[helper]+=b'\n# independent hash perturbation only; never written\n'
        assert hashlib.sha256(b''.join(altered[name] for name in names)+epb_research.IMPLEMENTATION_SHA256.encode()).hexdigest()!=expected
    recorded={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'backend').glob('*.py')}
    runtime=penb_assessment.RUNTIME
    canonical=json.dumps(dict(files=recorded,runtime=runtime),ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    result=dict(source_hashes=recorded,runtime=runtime,implementation_sha256=hashlib.sha256(canonical).hexdigest())
    archived=package(result,tmp_path/'runtime')
    with zipfile.ZipFile(archived['path']) as z:
        manifest=json.loads(z.read('engine-manifest.json'))
        for helper in helpers:
            assert z.read('backend/'+helper)==contents[helper]
            assert manifest['files']['backend/'+helper]==recorded[helper]


def test_standalone_epb_job_and_frozen_replay_execute_new_mode(tmp_path,monkeypatch):
    from backend import epb_workbench,store
    from backend.models import demo_document
    from scripts.replay_epb_research import replay
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.init()
    doc=store.save(demo_document('D2-standalone-replay'))
    case=reference.synthetic_case('D',controlled=True);case.partition_coupling=penb_surface_lag.METHOD
    body=epb_workbench.Run(revision=doc.revision,case_id='custom',case=case,acknowledgement='research_not_penb')
    job=store.new_job(doc.id,'epb-research',doc.revision);epb_workbench.worker(job,doc,body)
    saved=store.get_job(job['id']);assert saved['status']=='complete',saved.get('error')
    assert saved['result']['baseline']['coupling_audit']['method']==penb_surface_lag.METHOD
    assert saved['result']['baseline']['balance_accounting_scope']==penb_surface_lag.ACCOUNTING
    archive=store.DATA/'epb-research'/doc.id/job['id']/'replay.zip'
    result=replay(archive)
    assert result['status']=='reproduced' and result['hours_per_case']==8760 and result['zones_per_case']==2
    assert not result['full_czech_penb_validated']
    METRICS['standalone_frozen_replay']=dict(status=result['status'],hours_per_case=result['hours_per_case'],
        zones_per_case=result['zones_per_case'],archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        workbench_implementation_sha256=epb_workbench.IMPLEMENTATION_SHA256)
