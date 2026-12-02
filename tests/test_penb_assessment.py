"""Independent conservation, calendars, circuits and the actual document path."""
import copy,gzip,json,math,sqlite3,zipfile,subprocess,sys
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_profiles,penb_solar,penb_climate,penb_systems as systems,penb_assessment as assess,store,epb_building as b
from penb_examples import candidate
from backend.penb_project_adapter import compile_project
from backend.penb_assessment_models import Photovoltaic,PreviewRequest,RunRequest,HotWater,Generator
from backend.models import demo_document
from backend.app import app
from scripts.replay_penb_assessment import replay
from test_epb_building import analytic_case,BASIS


def test_all_mpo_profiles_use_full_named_calendar_and_preserve_source_anomalies():
    data=penb_profiles.load();assert len(data)==46
    for key,p in data.items():
        assert len(p['hours'])==8760 and len(p['days'])==365
        assert [h['hour_ending'] for h in p['hours']]==list(range(1,25))*365
        assert {d['month'] for d in p['days']}==set(range(1,13))
        assert p['central_calendar_verified'] or key=='Obch2'
    assert data['Obyt2']['profile_number']!=data['Obyt2']['central_calendar_number']
    assert data['Obyt2']['central_calendar_verified'] and data['Obyt2']['anomalies']
    p=penb_profiles.expand('Obyt2');p['hours'][0]['heating_c']=999
    assert penb_profiles.expand('Obyt2')['hours'][0]['heating_c']!=999


def test_noaa_solar_vectors_unit_length_and_horizontal_energy_identity():
    rows=[dict(hour_end=i+1,beam_horizontal_w_m2=0,diffuse_horizontal_w_m2=12,global_horizontal_w_m2=12) for i in range(24)]
    vectors=penb_solar.sun_vectors(rows)
    assert np.max(abs(np.linalg.norm(vectors,axis=2)-1))<1e-14
    r=penb_solar.irradiation(rows,dict(up=dict(azimuth_deg=0,tilt_deg=0),down=dict(azimuth_deg=0,tilt_deg=180)))
    assert r['planes']['up']==pytest.approx([12]*24,abs=1e-12)
    assert r['planes']['down']==pytest.approx([2.4]*24,abs=1e-12)
    actual=penb_climate.hourly();r=penb_solar.irradiation(actual,dict(H=dict(azimuth_deg=0,tilt_deg=0)))
    assert r['planes']['H']==pytest.approx([h['beam_horizontal_w_m2']+h['diffuse_horizontal_w_m2'] for h in actual],abs=1e-9)


def test_pv_periodic_storage_no_grid_charging_and_independent_year_balance():
    reg=np.array([1,1,1,1]*365);other=np.array([.5,0,.5,0]*365);need=np.array([1,0,1,0]*365);sun=np.array([0,1500,0,0]*365)
    cfg=Photovoltaic(capacity_kwp=4,performance_ratio=1,battery_kwh=3,immersion_kw=2,preheat_capacity_kwh=4)
    r=systems.photovoltaic_dispatch(reg,other,need,sun,cfg);t=r['totals']
    assert r['initial_battery_kwh']==pytest.approx(r['final_battery_kwh'],abs=1e-8)
    assert r['initial_preheat_kwh']==pytest.approx(r['final_preheat_kwh'],abs=1e-8)
    assert t['pv_kwh']+t['grid_all_kwh']==pytest.approx(float(sum(reg+other))+t['immersion_kwh']+t['export_kwh']+t['battery_loss_kwh'],abs=1e-7)
    assert t['immersion_kwh']==pytest.approx(t['preheat_delivered_kwh']+t['preheat_loss_kwh'],abs=1e-7)
    for h in r['hourly']:
        assert h['battery_charge_kwh']<=h['pv_kwh']+1e-12
        assert 0<=h['battery_soc_kwh']<=cfg.battery_kwh
        assert h['grid_regulated_kwh']>=-1e-12
    none=systems.photovoltaic_dispatch([1]*24,[0]*24,[0]*24,[0]*24,cfg)
    assert none['totals']['battery_discharge_kwh']==0 and none['totals']['grid_all_kwh']==24
    with pytest.raises(ValueError):systems.photovoltaic_dispatch([],[],[],[],cfg)
    with pytest.raises(ValueError):systems.photovoltaic_dispatch([-1],[0],[0],[0],cfg)


def service_fixture():
    cfg=candidate(demo_document('system-test'));cfg.pv=Photovoltaic();cfg.hot_water.enabled=False
    cfg.heating=Generator(kind='heat_pump',carrier='electricity',performance=4,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0)
    meta=dict(mechanical_flow_m3_h=[0]*8760,lighting_kwh=[0]*8760,reference_lighting_kwh=[0]*8760,dhw_l=[0]*8760,
        fan_sfp_ws_m3=1500,fan_count=2,residential=True)
    services=dict(zones={'z':meta},other_electricity_kwh=[0]*8760,pv_irradiation_w_m2=[0]*8760)
    thermal=dict(hourly=[dict(zones={'z':dict(power_w=1000)}) for _ in range(8760)])
    return cfg,services,thermal


def test_heat_pump_ambient_heat_closes_delivered_energy_not_just_grid():
    cfg,s,t=service_fixture();r=systems.calculate(t,s,cfg)
    assert r['carriers']['electricity']==pytest.approx(2190)
    assert r['carriers']['ambient']==pytest.approx(6570)
    assert r['end_uses']['heating']==pytest.approx(8760)
    assert r['annual_nonrenewable_primary_kwh']==pytest.approx(4599)
    assert r['annual_delivered_kwh']==pytest.approx(sum(r['end_uses'].values()))
    assert r['zones']['z']['heating_kwh']==pytest.approx(8760)


def test_dhw_energy_units_global_losses_once_and_pv_preheat_displaces_fuel():
    cfg,s,t=service_fixture();cfg.heating=Generator(auxiliary_active_w=0,performance=1,distribution_efficiency=1,emission_efficiency=1)
    for h in t['hourly']:h['zones']['z']['power_w']=0
    cfg.hot_water=HotWater(storage_l=100,storage_loss_wh_l_day=2,pipe_length_m=0,generator=Generator(distribution_efficiency=1,emission_efficiency=1,performance=1,auxiliary_active_w=0))
    s['zones']['z']['dhw_l']=[1]*8760
    r=systems.calculate(t,s,cfg)
    assert r['end_uses']['dhw']==pytest.approx(8760*4.18*50/3600+73)
    cfg.pv=Photovoltaic(capacity_kwp=4,performance_ratio=1,immersion_kw=2,preheat_capacity_kwh=8)
    s['pv_irradiation_w_m2']=[500 if i%24==12 else 0 for i in range(8760)]
    p=systems.calculate(t,s,cfg)
    assert r['carriers']['gas']-p['carriers']['gas']==pytest.approx(p['storage']['totals']['preheat_delivered_kwh'])
    assert p['maximum_carrier_use_balance_error_kwh']<1e-10
    cfg.hot_water.generator=Generator(kind='resistance',carrier='electricity',performance=1,distribution_efficiency=1,emission_efficiency=1)
    with pytest.raises(ValueError,match='propojené řízení'):systems.calculate(t,s,cfg)


def test_balanced_air_link_analytic_circuit_and_disabled_hvac():
    c=analytic_case();c.partitions=[]
    template=analytic_case().partitions[0].model_dump(mode='json')
    c.internal_masses=[b.Partition.model_validate(dict(template,id='mass'+z.id,zone_a=z.id,zone_b=z.id)) for z in c.zones]
    c.air_links=[b.AirLink(id='mix',zone_a='Z1',zone_b='Z2',flow_m3_h=5/.34,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    # Surface-free operative node is air; Hve=10 each, mixing H=5 W/K.
    r=b.calculate(c,include_hourly=True)
    assert r['hourly'][0]['zones']['Z1']['power_w']==pytest.approx(220,abs=1e-7)
    assert r['hourly'][0]['zones']['Z2']['power_w']==pytest.approx(140,abs=1e-7)
    for z in c.zones:
        for h in z.hours:h.heating_enabled=False;h.cooling_enabled=False
    r=b.calculate(c,include_hourly=True)
    assert r['annual_heating_need_kwh']==0 and r['annual_cooling_need_kwh']==0
    assert all(z['unmet_heating_hours']==0 for z in r['zones'])


def test_prescribed_boundary_and_adiabatic_surface_independent_resistance():
    c=analytic_case();c.zones=c.zones[:1];c.partitions=[]
    for h in c.zones[0].hours:h.airflow_m3_h=0
    surf=dict(id='ground',kind='opaque',boundary='prescribed',area_m2=10,resistance_m2k_w=2,capacity_j_m2k=0,mass_class='D',solar_absorptance=0,
        window_solar_transmittance=0,solar_plane='dummy',hci_w_m2k=2.5,hri_w_m2k=5.13,hce_w_m2k=1,hre_w_m2k=0,sky_view=0,
        monthly_boundary_c=[10]*12,boundary_basis=BASIS)
    c.zones[0].surfaces=[b.Surface.model_validate(surf)]
    r=b.calculate(c,include_hourly=True)
    # Operative20 = (Tair+Tface)/2 and P=25*(Tair-Tface), external R=3/10 K/W.
    assert r['hourly'][0]['zones']['Z1']['power_w']==pytest.approx(10/(.3+.02),abs=1e-7)
    surf.update(boundary='adiabatic',hce_w_m2k=0,monthly_boundary_c=None,boundary_basis=None)
    c.zones[0].surfaces=[b.Surface.model_validate(surf)]
    r=b.calculate(c);assert r['annual_heating_need_kwh']==pytest.approx(0,abs=1e-7)


@pytest.fixture
def isolated(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'DATA',tmp_path/'data');store.DATA.mkdir();store.init();return tmp_path


def test_project_preview_strict_hash_api_worker_pdf_and_replay(isolated):
    draft=demo_document('complete-penb-path')
    draft.settings.setpoint=25
    draft.settings.parameter_note='STARÝ PROVOZ: GPU a 25 °C nejsou normovým zadáním.'
    doc=store.save(draft)
    before=doc.model_dump_json()
    cfg=candidate(doc)
    assembly=json.loads((Path(__file__).resolve().parents[1]/'validation/penb/constructions/cases.json').read_text())[2]['input']
    assembly['input_status']='mixed'
    assembly['corrections'][0].update(status='calculated',basis=assembly['source_basis'],calculation=dict(method='air_voids_f2',installation_level=1,insulation_layer_id='joists',homogeneous_reference_section_id='wool'))
    assembly['correction_policy']='apply_all'
    expected_u=.15799501901613716+.01*(2.5/6.642)**2
    from backend.penb_assessment_models import Construction,ReferenceGlazingOptics
    cfg.constructions['roof']=Construction(assembly=assembly,capacity_j_m2k=20000)
    cfg.constructions['window']=Construction(kind='window',capacity_j_m2k=0,
        glazing_u_input=dict(declared_u_w_m2k=1.1,declaration='installed_inclination',tilt_deg=90,source_basis=BASIS),
        glazing_optics=dict(source_basis=BASIS,glass_solar_transmittance=.55,glazing_fraction=.7,
            glass_g_basis='normal_incidence',incidence_correction_factor=.9,incidence_correction_basis=BASIS))
    cfg.reference_glazing_optics=ReferenceGlazingOptics(source_basis=BASIS,solar_factor_basis='normal_incidence',incidence_correction_factor=.9)
    # Declared groundwater operating point and an explicit bivalent rule;
    # small loads go to a real backup, never a hidden constant-COP fallback.
    from backend.penb_assessment_models import HeatingSupply,HeatingSource
    from test_penb_heat_pump import source as heat_pump_source
    cfg.heating.performance=1
    cfg.heating_supply=HeatingSupply(dispatch='priority',source_basis=BASIS,
        common_auxiliary_basis='heating.auxiliary_active_w_is_distribution_only',sources=[heat_pump_source(),
            HeatingSource(id='backup-gas',source_basis=BASIS,dedicated_to_heating=True,kind='boiler',carrier='gas',
                performance=.9,performance_basis='net_calorific_value',available_power_kw=100,auxiliary_active_w=0,
                auxiliary_operation='continuous_modulation_when_supplying')],
        below_minimum_heat_pump_control='use_following_sources',minimum_load_control_basis=BASIS)
    configuration=cfg.model_dump(mode='json')
    with TestClient(app,base_url='http://127.0.0.1') as client:
        p=client.post(f'/api/projects/{doc.id}/penb/assessment/preview',json={'revision':doc.revision,'configuration':configuration})
        assert p.status_code==200,p.text
        preview=p.json();assert preview['geometry']['schema_valid'] and not preview['can_issue']
        assert preview['construction_calculations']['roof']['corrected_u_w_m2k']==pytest.approx(expected_u)
        assert preview['construction_calculations']['roof']['correction_calculations'][0]['method']=='air_voids_f2'
        assert preview['configuration']['constructions']['roof']['assembly']==configuration['constructions']['roof']['assembly']
        assert preview['glazing_u_audit']['window']['installed_u_w_m2k']==1.1
        assert all(z['heating_convective_fraction']==.4 and z['cooling_convective_fraction']==.4 for z in preview['hvac_gain_fraction_audit'].values())
        body=dict(revision=doc.revision,configuration=configuration,preview_sha256='0'*64,acknowledgement='unsigned_working_draft')
        assert client.post(f'/api/projects/{doc.id}/penb/assessment/run',json=body).status_code==422
        body.update(preview_sha256=preview['preview_sha256'])
        job=store.new_job(doc.id,'penb-assessment',doc.revision)
        assess.worker(job,doc,RunRequest.model_validate(body),preview)
        saved=store.get_job(job['id']);assert saved['status']=='complete',saved.get('error')
        result=saved['result'];assert not result['can_issue'] and not result['full_czech_penb_validated'] and not result['energyplus_used']
        assert result['construction_calculations']==preview['construction_calculations']
        assert result['glazing_u_audit']==preview['glazing_u_audit']
        assert result['hvac_gain_fraction_audit']==preview['hvac_gain_fraction_audit']
        assert result['reference_glazing_optics_audit']
        assert all(r['effective_before_active_shading']==pytest.approx(.5*.9*.7*cfg.fixed_shading_factor) for r in result['reference_glazing_optics_audit'])
        roofs=[e for e in result['envelope_actual']['elements'] if e['construction']=='roof']
        assert roofs and all(e['u_w_m2k']==pytest.approx(expected_u) for e in roofs)
        assert all(not value for value in result['signature_block'].values())
        assert len(result['cases'])==4 and len(result['verification'])>=15
        import fitz
        pdf=client.get(result['files']['report.pdf']);assert pdf.status_code==200
        pages=fitz.open(stream=pdf.content,filetype='pdf');text=''.join(p.get_text() for p in pages)
        assert len(pages)>=7 and 'NEOVĚŘENÝ PRACOVNÍ' in text and 'Podpis' in text
        assert 'STARÝ PROVOZ' not in text
        assert 'mez odporu' in text
        assert 'Konvektivní podíl' in text and 'U okna window' in text
        assert 'Optika referenčního zasklení' in text
        assert 'Tepelné čerpadlo - nepřetržitá modulace' in text
        dispatch=result['cases']['actual']['systems']['heating_source_dispatch']
        assert dispatch['sources'][0]['equipment_calculation']['annual_electricity_kwh']>0
        assert dispatch['sources'][0]['below_minimum_load_skipped_hours']>0
        destination=store.DATA/'penb-assessments'/doc.id/job['id']
        native=json.loads(gzip.decompress((destination/'actual-input.json.gz').read_bytes()))
        expected=max(h['heating_c'] for h in penb_profiles.expand('Obyt2')['hours'] if h['heating_c'] is not None)
        assert all(h['heating_setpoint_c']==expected for z in native['zones'] for h in z['hours'] if h['heating_enabled'])
        assert 'STARÝ PROVOZ' in (destination/'project.json').read_text()
        from scripts.package_penb_runtime import package
        runtime=package(result,isolated/'runtime')
        engine=isolated/'standalone-engine'
        with zipfile.ZipFile(runtime['path']) as z:z.extractall(engine)
        repeated=subprocess.run([sys.executable,str(engine/'scripts/replay_penb_assessment.py'),str(destination/'replay.zip')],cwd=engine,capture_output=True,text=True,timeout=120)
        assert repeated.returncode==0,repeated.stderr+repeated.stdout
        assert json.loads(repeated.stdout)['status']=='reproduced'
        assert client.get(f'/api/projects/wrong/penb/assessment/files/{job["id"]}/report.pdf').status_code==404
        assert store.get(doc.id).model_dump_json()==before
