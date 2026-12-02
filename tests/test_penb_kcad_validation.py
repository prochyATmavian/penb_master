"""Current vendor method parameters and real pipeline propagation, not full PENB."""
import copy
import json
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend import penb_glazing_inclination as g,penb_systems
from backend.penb_assessment_models import Construction,ZoneUse,Photovoltaic
from backend.penb_project_adapter import compile_project
from backend.models import demo_document
from backend.app import app
from penb_examples import candidate

BASE=Path(__file__).resolve().parents[1]/'validation/penb/kcad-current-2026-10-21'
BASIS=dict(title='Energie2026.11 current public help',edition='Bundled documentation2026; explicit test declaration',
    sha256='0ed4a31e36b85aec0c2acb067b65cb76d26fbd2b1d3aceaa835f329acf89b1cd',locator='HelpIndex1010 and1019–1021; actual glazing product value and geometry are synthetic inputs')


@pytest.mark.parametrize('declaration,tilt,expected',[
    ('vertical_double_glazing',0,.5),('vertical_double_glazing',45,.3),('vertical_double_glazing',90,0),
    ('vertical_triple_glazing',0,.2),('vertical_triple_glazing',45,.1),('vertical_triple_glazing',90,0),
    ('vertical_double_glazing',22.5,.4),('vertical_double_glazing',67.5,.15),
    ('vertical_triple_glazing',22.5,.15),('vertical_triple_glazing',67.5,.05),
    ('installed_inclination',45,0),('vertical_double_glazing',135,0)])
def test_explicit_correction_anchors_interpolation_and_no_double_correction(declaration,tilt,expected):
    c=g.WindowU(declared_u_w_m2k=1,declaration=declaration,tilt_deg=tilt,source_basis=BASIS)
    r=g.calculate(c)
    assert r['delta_u_w_m2k']==pytest.approx(expected)
    assert r['installed_u_w_m2k']==pytest.approx(1+expected)
    assert not r['reference_window_selection_supported'] and not r['full_normative_acceptance']


def test_original_vendor_parameters_are_independent_of_production_constants():
    f=json.loads((BASE/'current-parameters.json').read_text())
    for row in f['correction_anchors']:
        r=g.calculate(g.WindowU(declared_u_w_m2k=1,source_basis=BASIS,**{k:row[k] for k in ['declaration','tilt_deg']}))
        assert r['delta_u_w_m2k']==pytest.approx(row['expected_delta_u_w_m2k'])
    use=ZoneUse(profile_id='Obyt2')
    assert use.heating_convective_fraction==f['hvac_default_fractions']['heating']
    assert use.cooling_convective_fraction==f['hvac_default_fractions']['cooling']


def test_zone_fractions_are_explicit_validated_and_reach_thermal_balance():
    doc=demo_document('KCAD default-fraction guard');cfg=candidate(doc)
    first=next(iter(cfg.zones))
    cfg.zones[first]=ZoneUse(profile_id='Obyt2',heating_convective_fraction=1,cooling_convective_fraction=0,hvac_gain_fraction_basis=BASIS)
    compiled=compile_project(doc,cfg)
    zone=next(z for z in compiled['actual'].zones if z.id==first)
    assert zone.heating_convective_fraction==1 and zone.cooling_convective_fraction==0
    assert compiled['hvac_gain_fraction_audit'][first]['source_basis']==BASIS
    for id,use in cfg.zones.items():
        if id!=first:assert compiled['hvac_gain_fraction_audit'][id]['heating_convective_fraction']==.4
    with pytest.raises(ValueError,match='doložený'):ZoneUse(profile_id='Obyt2',heating_convective_fraction=.5)
    with pytest.raises(ValueError):ZoneUse(profile_id='Obyt2',cooling_convective_fraction=1.1,hvac_gain_fraction_basis=BASIS)


def test_actual_geometry_and_u_declaration_must_agree_before_grouping_can_hide_tilt():
    doc=demo_document('KCAD installed-window guard');cfg=candidate(doc)
    c=dict(declared_u_w_m2k=1.1,declaration='installed_inclination',tilt_deg=90,source_basis=BASIS)
    cfg.constructions['window']=Construction(kind='window',glazing_u_input=c,capacity_j_m2k=0)
    compiled=compile_project(doc,cfg)
    assert compiled['glazing_u_audit']['window']['installed_u_w_m2k']==1.1
    cfg.constructions['window']=Construction(kind='window',glazing_u_input={**c,'tilt_deg':45},capacity_j_m2k=0)
    with pytest.raises(ValueError,match='původní ploše'):compile_project(doc,cfg)
    with pytest.raises(ValueError,match='dvakrát'):
        Construction(kind='window',glazing_u_input={**c,'declaration':'vertical_double_glazing','tilt_deg':45},u_w_m2k=1.1,capacity_j_m2k=0)
    with pytest.raises(ValueError):Construction(kind='wall',glazing_u_input=c,capacity_j_m2k=10000)


def dispatch(need,mode):
    n=len(need);p=Photovoltaic(capacity_kwp=2,performance_ratio=1,inverter_kw=2,battery_kwh=0,
        immersion_kw=2,preheat_capacity_kwh=4,preheat_standing_loss_kw=1,preheat_operation=mode)
    return penb_systems.photovoltaic_dispatch(np.zeros(n),np.zeros(n),need,np.full(n,1000),p)


def test_pv_preheater_does_not_turn_seasonal_absence_into_useful_dhw():
    absent=dispatch(np.zeros(96),'draw_within_24h')
    assert absent['totals']['immersion_kwh']==0 and absent['totals']['export_kwh']==192
    continuous=dispatch(np.zeros(96),'continuous')
    assert continuous['totals']['immersion_kwh']>0 and continuous['totals']['preheat_delivered_kwh']==0
    assert continuous['totals']['immersion_kwh']==pytest.approx(continuous['totals']['preheat_loss_kwh'],abs=1e-7)
    for r in [absent,continuous]:
        assert r['initial_preheat_kwh']==pytest.approx(r['final_preheat_kwh'],abs=1e-8)
        assert r['maximum_balance_error_kwh']<1e-8


def test_24h_boundary_is_local_in_time_and_wraps_the_year_without_free_energy():
    need=np.zeros(96);need[24]=1
    r=dispatch(need,'draw_within_24h')
    flags=[h['preheat_charging_permitted'] for h in r['hourly']]
    assert flags[0] and flags[24] and not flags[25] and not flags[95]
    need=np.zeros(96);need[0]=1;r=dispatch(need,'draw_within_24h')
    flags=[h['preheat_charging_permitted'] for h in r['hourly']]
    assert flags[72] and not flags[71] and flags[95]
    assert r['totals']['immersion_kwh']==pytest.approx(r['totals']['preheat_delivered_kwh']+r['totals']['preheat_loss_kwh'],abs=1e-7)


def test_schema_and_window_component_api_are_the_same_method():
    client=TestClient(app,base_url='http://127.0.0.1:8765')
    c=dict(declared_u_w_m2k=1,declaration='vertical_double_glazing',tilt_deg=45,source_basis=BASIS)
    r=client.post('/api/penb/constructions/window-inclination',json=c)
    assert r.status_code==200 and r.json()['installed_u_w_m2k']==1.3
    assert 'window_inclination_u' in client.get('/api/penb/schema').json()


def test_documentation_checks_remain_separate_from_annual_acceptance():
    from backend import penb_kcad_validation
    r=penb_kcad_validation.run()
    assert r['summary']['matching_parameters']==r['summary']['documented_parameters']==8
    assert r['summary']['matching_behavior_controls']==1
    assert r['legacy_help_rows_excluded']==33
    assert r['independent_vendor_annual_output_cases']==0
    assert not r['can_issue'] and not r['full_czech_penb_validated']


def test_changed_source_hash_blocks_evidence_instead_of_fabricating_pass(tmp_path,monkeypatch):
    import shutil
    from backend import penb_kcad_validation
    registry=json.loads((BASE/'source-registry.json').read_text())
    for name in ['source-registry.json']+[f['file'] for f in registry['files']]:
        shutil.copyfile(BASE/name,tmp_path/name)
    with (tmp_path/'help-export.csv').open('a') as f:f.write('\nchanged\n')
    monkeypatch.setattr(penb_kcad_validation,'BASE',tmp_path)
    with pytest.raises(ValueError,match='Otisk podkladu'):penb_kcad_validation.run()


def test_vendor_evidence_failure_cannot_make_validation_cli_green():
    from scripts.validate_penb import validation_exit_code
    green=dict(status='pass',cases=[],full_czech_penb_validated=True,
        hourly_verification_suite=dict(all_cases_accepted=True))
    assert validation_exit_code({**green,'kcad_evidence':dict(status='fail')})==1
    assert validation_exit_code({**green,'kcad_evidence':dict(status='blocked')})==2


def test_external_inclination_declaration_cannot_be_reused_for_shared_partition():
    doc=demo_document('KCAD partition guard');cfg=candidate(doc)
    cfg.constructions['internal']=Construction(kind='window',capacity_j_m2k=0,effective_solar_transmittance=.5,
        glazing_u_input=dict(declared_u_w_m2k=1,declaration='installed_inclination',tilt_deg=90,source_basis=BASIS))
    with pytest.raises(ValueError,match='Typ přiřazené konstrukce|vnitřní příčku'):compile_project(doc,cfg)


def test_useful_draw_rule_ignores_central_storage_losses():
    from test_penb_assessment import service_fixture
    cfg,services,thermal=service_fixture()
    for h in thermal['hourly']:h['zones']['z']['power_w']=0
    cfg.hot_water.enabled=True
    cfg.hot_water.storage_l=100
    cfg.hot_water.storage_loss_wh_l_day=2
    cfg.hot_water.pipe_length_m=0
    cfg.pv=Photovoltaic(capacity_kwp=2,performance_ratio=1,inverter_kw=2,immersion_kw=2,
        preheat_capacity_kwh=4,preheat_standing_loss_kw=1,preheat_operation='draw_within_24h')
    services['pv_irradiation_w_m2']=[1000]*8760
    r=penb_systems.calculate(thermal,services,cfg)
    assert r['end_uses']['dhw']>0
    assert r['storage']['totals']['immersion_kwh']==0
