import importlib.util
from pathlib import Path
from copy import deepcopy
import pytest
from test_penb_other_heat_recovery import spec as original_spec,operands
from test_penb_other_control_curve import source as grid_source

from backend import penb_other_heat_recovery as other,penb_detailed_heat_recovery as plate

def product():return original_spec(heat_recovery_control='controlled_bypass',controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required',controlled_moisture_function=grid_source())

@pytest.mark.parametrize('target,path,x',[(3.,.5,.0022),(-1.,0.,.002),(20.,1.,.0028)])
def test_same_selected39_branch_controls_owned45b_without_proportional_moisture_guess(target,path,x):
    r=other.hour(other.Source.model_validate(product()),**operands(required_upstream_c=target))
    assert r['actual_recovery_air_path_fraction']==pytest.approx(path,abs=1e-14)
    assert r['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(x,abs=1e-15)
    assert r['water_transfer_kg_h']==pytest.approx(1.204*100.*(x-.002),abs=1e-14)
    assert r['signed_recovered_latent_heat_kwh']==pytest.approx(.680*1.204*100.*(x-.002),abs=1e-14)
    assert abs(r['total_M5_water_balance_residual_kg_h'])<1e-13
    assert not r['proportional_thermal_to_moisture_bypass_inferred']

@pytest.mark.parametrize('fault',['missing_curve','unused_curve','wrong_full_curve','outside_state'])
def test_source_owned_joint_domain_is_not_inferred(fault):
    raw=product();args=operands()
    if fault=='missing_curve':raw.pop('controlled_moisture_function')
    elif fault=='unused_curve':raw['heat_recovery_control']='NO_CTRL';raw['controlled39_temperature_symbols']=None
    elif fault=='wrong_full_curve':raw['controlled_moisture_function']['slices'][-1]['points'][-1]['moisture_factor45b']=.7
    else:args['return_temperature_c']=55.
    with pytest.raises(ValueError):other.hour(other.Source.model_validate(raw),**args)


def test_unchanged_NOCTRL_source_and_complete_result():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before43-penb_other_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before43_OTHER',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=original_spec();a=other.Source.model_validate(raw);b=old.Source.model_validate(raw)
    assert a.model_dump(mode='json')==b.model_dump(mode='json')
    assert other.hour(a,**operands())==old.hour(b,**operands())


def test_joint_product_does_not_require_duplicate_full_curve_and_full_probe_uses_same_grid():
    raw=product();raw.pop('moisture_function');s=other.Source.model_validate(raw)
    actual=other.hour(s,**operands(required_upstream_c=3.))
    assert actual['effective_moisture_efficiency45b']==pytest.approx(.1,abs=1e-15)
    probe=s.model_copy(update=dict(heat_recovery_control='NO_CTRL',controlled39_temperature_symbols=None))
    full=other.hour(probe,**operands())
    assert full['effective_moisture_efficiency45b']==pytest.approx(.4,abs=1e-15)

@pytest.mark.parametrize('qs,qe',[(0.,0.),(0.,100.),(100.,0.)])
def test_off_product_has_no_invented_moisture_or_extra_path(qs,qe):
    r=other.hour(other.Source.model_validate(product()),**operands(supply_m3_h=qs,extract_m3_h=qe,return_temperature_c=20. if qe else None,return_x=.004 if qe else None))
    assert r['actual_recovery_air_path_fraction']==0.
    assert r['water_transfer_kg_h']==r['signed_recovered_latent_heat_kwh']==0.
    assert r['manufacturer_moisture_factor45b']is None


def test_nonpassive_joint_performance_is_rejected_before_main_run():
    raw=product();raw['nominal_moisture_effectiveness']=1.;raw['controlled_moisture_function']['slices'][1]['points'][0]['moisture_factor45b']=1.1
    with pytest.raises(ValueError):other.Source.model_validate(raw)


def apply(raw):
    from test_penb_controlled_recovery34 import apply_controlled
    from test_penb_detailed_ahu_core import BASIS
    apply_controlled(raw);d=raw['devices'][0];d['heat_recovery']=product();d['heat_recovery'].pop('moisture_function')
    c=d['recovery_flow_correction'];c['recovery_type']='OTHER';c['coefficients']=dict(selection='documented_product_correction_factors',source_basis=BASIS,
        supply_recovery_leakage_factor=1.03,extract_recovery_leakage_factor=1.02,outdoor_factor_after_recovery=.97,operating_domain_basis=BASIS)
    for z in raw['zones']:
        if z['zone_id']in('Z1','Z2'):z['internal_water_kg_h']=[.02]*8760
    return raw


def test_actual_main_selected_source_control_and_moisture_use_same_finite_product():
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    from test_penb_detailed_ahu_core import source as fixture
    physical,p,_=fixture();p=models.AnnualDetailedAHU.model_validate(apply(p.model_dump(mode='json')))
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={z.zone_id:.005 for z in p.zones},weather=physical.zones[0].hours[744]);u=r['units']['U1'];h=u['heat_recovery']
    assert u['actual_supply_temperature_c']==pytest.approx(11.,abs=1e-12)
    assert 0.<h['actual_recovery_air_path_fraction']<.5
    assert h['controlled_moisture_function45b_is_same_actual39_product']and not h['proportional_thermal_to_moisture_bypass_inferred']
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


@pytest.fixture(scope='module')
def executed():
    from backend import penb_active_coupling as coupling
    from backend.penb_active_systems import ActiveSystems
    from test_penb_detailed_ahu_main import context
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'])
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_native_year_owned45b_water_and_carrier_source_acceptance(executed):
    from backend import penb_active_acceptance as acceptance
    cfg,compiled,active,r=executed;rows=r['current_ahu_result']['detailed_device_records']['U1'];assert len(rows)==8760
    assert all(h['actual_supply_temperature_c']==pytest.approx(11.,abs=1e-9)for h in rows)
    assert sum(h['heat_recovery']['water_transfer_kg_h']for h in rows)>0
    assert all(h['heat_recovery']['controlled_moisture_function45b_is_same_actual39_product']for h in rows)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(sum(h['total_fan_electricity_kwh']for h in rows),abs=1e-7)
    assert r['current_ahu_result']['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-8
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_current_G_PDF_rejects_unowned_moisture_bypass_and_fresh_no_gain_recalculates(executed):
    import os,json
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    row=reporting.systems_table(dict(cases={'actual':executed[3]}),closed())['active_AHU'][0];h=row['heat_recovery']
    assert h['controlled_manufacturer45b_used']and h['same_actual39_product_for_moisture45b']
    assert 'skutečného obtoku39'in pdf.active_ahu_heat_recovery_note(row)
    for key,value in [('controlled_manufacturer45b_used',False),('same_actual39_product_for_moisture45b',False),('proportional_thermal_to_moisture_bypass_inferred',True),('actual_recovery_air_path_fraction_range',[-.1,1.])]:
        changed=deepcopy(row);changed['heat_recovery'][key]=value
        with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(changed)
    if os.environ.get('REBUILD_CAPTURE_OTHER43_G')=='1':
        Path('artifacts/penb-functional-continuation-2026-11-01/ahu-OTHER43-G-source.json').write_text(json.dumps(dict(authored_synthetic_fixture=True,native_8760_hours=True,whole_PENB_accepted=False,implementation_sha256=executed[3]['current_ahu_result']['implementation_sha256'],row=row),ensure_ascii=False,indent=2)+'\n')
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)


@pytest.mark.parametrize('controlled',[False,True])
@pytest.mark.parametrize('factor',[None,1.02])
def test_new_air_path_receipt_preserves_complete_before43_sensible_result(controlled,factor):
    from test_penb_detailed_heat_recovery import spec as plate_spec
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before43-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before43_sensible',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=plate_spec(heat_recovery_control='controlled_bypass'if controlled else 'NO_CTRL');s=plate.Source.model_validate(raw);o=old.Source.model_validate(raw)
    args=dict(operands(required_upstream_c=13.),_include_temperature_partials=True,**(dict(_minimum_outdoor_factor35=factor)if factor is not None else {}))
    r=plate.hour(s,**args)
    #44 adds the explicit quantity reference before frost. Existing sensible
    # states, derivatives and energies remain exact for this no-frost source.
    reference_keys={'quantity_reference_before_recovery_temperature_c','quantity_reference_before_recovery_humidity_ratio_kg_kg','quantity_reference_after_frost_preheat_temperature_c'}
    assert {k:v for k,v in r.items()if k not in reference_keys}==old.hour(o,**args)
    traced=plate.hour(s,**args,_include_recovery_air_path=True)
    assert {k:v for k,v in traced.items()if k not in('actual_recovery_air_path_fraction','air_path_fraction_from_same_selected39_branch_not_eta_x_guess')}==r


def test_public_schema_exposes_owned_joint45b_without_claiming_every_combination():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        r=client.get('/api/penb/pipeline/schema');assert r.status_code==200
        assert 'manufacturer_bilinear_OTHER45b_velocity_and_actual_recovery_air_path'in r.text
        assert r.json()['coverage']['controlled_OTHER45b']
        assert r.json()['coverage']['all_building_and_system_combinations_supported']is False
