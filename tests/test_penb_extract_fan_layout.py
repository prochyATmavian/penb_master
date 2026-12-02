"""Source31b downstream fan heat is in exhaust, not recovered supply."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from backend import penb_detailed_heat_recovery as plate,penb_rotary_heat_recovery as rotor,penb_liquid_loop_recovery as loop
from backend import penb_detailed_ahu_models as models,penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_heat_recovery import spec as plate_spec,single as plate_hour
from test_penb_rotary_heat_recovery import spec as rotor_spec,single as rotor_hour
from test_penb_liquid_loop_recovery import spec as loop_spec,single as loop_hour
from test_penb_normative_exhaust_boundary import BOUNDARIES
from test_penb_detailed_ahu_core import source
from test_penb_detailed_ahu_main import context

LAYOUT='SUP_fan_downstream_of_all_treatment_ETA_fan_downstream_of_recovery'


def apply(raw,fraction=.8):
    raw.update(fan_layout=LAYOUT,extract_upstream_fan_air_heat_fraction=0.,extract_downstream_fan_air_heat_fraction=fraction)
    return raw


@pytest.mark.parametrize('kind',['plate','rotor','loop'])
def test_same_downstream_fan_heat_never_changes_recovery_supply_or_motor(kind):
    spec,run={'plate':(plate_spec,plate_hour),'rotor':(rotor_spec,rotor_hour),'loop':(loop_spec,loop_hour)}[kind]
    raw=apply(spec());a=run(raw,extract_fan_electricity_kwh=.02);raw['extract_downstream_fan_air_heat_fraction']=0.;b=run(raw,extract_fan_electricity_kwh=.02)
    for key in ('selected_upstream_temperature_c','selected_upstream_humidity_ratio_kg_kg','signed_recovered_total_heat77_kwh','extract_before_recovery_temperature_c'):
        assert a[key]==b[key]
    for key in ('rotor_auxiliary_electricity88a_kwh','pump_auxiliary_electricity88b_kwh'):
        if key in a:assert a[key]==b[key]
    assert a['extract_upstream_fan_air_heat_kwh']==0.
    assert a['extract_downstream_fan_air_heat_kwh']==.016
    assert a['extract_after_downstream_fan_temperature_c']-b['extract_after_downstream_fan_temperature_c']==pytest.approx(.016/(1.204*100*.000279))
    assert abs(a['downstream_extract_fan_sensible_balance_residual_kwh'])<1e-12


@pytest.mark.parametrize('kind',['plate','rotor','loop'])
def test_modular_boundary_keeps_exterior_fan_temperature_as_diagnostic_not_attained(kind):
    spec,run={'plate':(plate_spec,plate_hour),'rotor':(rotor_spec,rotor_hour),'loop':(loop_spec,loop_hour)}[kind]
    raw=apply(spec());raw['air_boundary']=BOUNDARIES[kind];r=run(raw,extract_fan_electricity_kwh=.02)
    assert r['extract_after_downstream_fan_temperature_c']is None
    assert r['downstream_extract_fan_sensible_balance_residual_kwh']is None
    assert r['dry_reference_exhaust_after_downstream_fan_temperature_c']is not None
    assert abs(r['dry_reference_downstream_extract_fan_sensible_balance_residual_kwh'])<1e-12


def test_upstream_and_downstream_locations_recover_only_the_real_upstream_heat():
    raw=plate_spec(extract_upstream_fan_air_heat_fraction=.8);a=plate_hour(raw,extract_fan_electricity_kwh=.02)
    apply(raw);b=plate_hour(raw,extract_fan_electricity_kwh=.02)
    assert a['signed_recovered_total_heat77_kwh']-b['signed_recovered_total_heat77_kwh']==pytest.approx(.3*.016)
    assert a['extract_before_recovery_temperature_c']>b['extract_before_recovery_temperature_c']


@pytest.mark.parametrize('fault',['double_fraction','missing','orphan','bool','out_of_range'])
def test_real_source_layout_and_single_heat_partition_are_required(fault):
    raw=apply(plate_spec())
    if fault=='double_fraction':raw['extract_upstream_fan_air_heat_fraction']=.5
    elif fault=='missing':raw.pop('extract_downstream_fan_air_heat_fraction')
    elif fault=='orphan':raw['fan_layout']='SUP_fan_downstream_of_all_treatment_ETA_fan_upstream_of_recovery'
    elif fault=='bool':raw['extract_downstream_fan_air_heat_fraction']=True
    else:raw['extract_downstream_fan_air_heat_fraction']=1.01
    with pytest.raises(ValueError):plate.Source.model_validate(raw)


def test_no_exhaust_cannot_receive_declared_nonzero_fan_air_heat():
    raw=apply(plate_spec())
    with pytest.raises(ValueError,match='odpadního proudu'):
        plate_hour(raw,extract_m3_h=0.,return_temperature_c=None,return_x=None,extract_fan_electricity_kwh=.02)
    r=plate_hour(raw,extract_m3_h=0.,return_temperature_c=None,return_x=None,extract_fan_electricity_kwh=0.)
    assert r['extract_after_downstream_fan_temperature_c']is None
    assert r['extract_downstream_fan_air_heat_kwh']==0.


def test_unrepresentable_modular_dry_fan_temperature_is_not_returned_as_infinity():
    raw=apply(plate_spec());raw['air_boundary']=BOUNDARIES['plate']
    with pytest.raises(ValueError,match='reprezentovatelný'):
        plate_hour(raw,extract_m3_h=1e-320,extract_fan_electricity_kwh=.02)


def test_current_schema_exposes_paired_layout_and_separate_air_heat_fraction():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:r=client.get('/api/penb/pipeline/schema')
    assert r.status_code==200
    assert LAYOUT in r.text and 'extract_downstream_fan_air_heat_fraction'in r.text


@pytest.mark.parametrize('control',['NO_CTRL','controlled_bypass'])
def test_old_full_hour_and_old_serialized_source_are_exactly_preserved(control):
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before33-penb_detailed_heat_recovery.py')
    sp=importlib.util.spec_from_file_location('backend._before33_recovery',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=plate_spec(heat_recovery_control=control);s=plate.Source.model_validate(raw);prior=old.Source.model_validate(raw)
    assert s.model_dump(mode='json')==prior.model_dump(mode='json')
    args=dict(k=0,outdoor_c=0.,before_temperature_c=0.,before_x=.002,return_temperature_c=20.,return_x=.003,supply_m3_h=100.,extract_m3_h=100.,extract_fan_electricity_kwh=.02,rho_kg_m3=1.204,cp_kwh_kgk=.000279,required_upstream_c=20.)
    assert plate.hour(s,**args)==old.hour(prior,**args)


@pytest.fixture(scope='module')
def executed():
    from backend.penb_active_systems import ActiveSystems
    from backend.penb_active_composition import physical_sha
    from test_penb_ahu_frost_preheat import product
    from test_penb_source_temperature_control import apply as control_apply
    cfg,compiled,active=context(isolated_passive=True);physical=compiled['actual'].model_copy(deep=True)
    for z in physical.zones:
        for h in z.hours:h.temperature_c=-10.
    compiled['actual']=physical;raw=active.model_dump(mode='json');p=raw['ahu']['actual'];p['physical_input_sha256']=physical_sha(physical)
    control_apply(p,'CONST');d=p['devices'][0];d['heat_recovery']=apply(product());d['supply_fan_air_heat_fraction']=.6
    from test_penb_liquid_loop_recovery import allocation
    d['heat_recovery_fan_pressure_allocation']=allocation()
    d['unit_air_boundary']='all_outdoor_tight_plate_recovery_no_internal_leakage_recirculation_with_optional_source_ground_preheater'
    for z in p['zones']:z['minimum_zone_rh_percent']=[0.]*8760
    active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(physical,compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_year31b_with29_and47b_has_one_fan_and_correct_remaining_source_heat(executed):
    cfg,compiled,active,r=executed;tr=(44*20-4*10)/48;rise=(47*800/3600000*.6)/(1.204*47*.000279)
    target=20.-rise;fp=target-tr*47/48;eta=.7*(48/47)**.4;ts=fp+eta*(tr-fp)
    pre=1.204*47*.000279*(fp+10.)*8760;coil=1.204*47*.000279*(target-ts)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(coil,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+coil)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(95*800/3600000*8760+pre,abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_same_actual_G_PDF_and_no_gain_keep_downstream_heat_out_of_supply(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0];h=row['heat_recovery']
    assert h['annual']['extract_downstream_fan_air_heat_kwh']==pytest.approx(48*800/3600000*.8*8760,abs=1e-10)
    assert h['annual']['extract_upstream_fan_air_heat_kwh']==0.
    assert h['fan_pressure_allocation89']['annual_allocated_fan_electricity_kwh']==pytest.approx(95*800/3600000*8760*.3)
    assert h['fan_pressure_allocation89']['additional_purchased_electricity_kwh']==0.
    assert 'Odvodní ventilátor je za ZZT'in pdf.active_ahu_heat_recovery_note(row)
    bad=deepcopy(row);bad['heat_recovery']['annual']['extract_downstream_fan_air_heat_kwh']*=2.
    with pytest.raises(ValueError):pdf.active_ahu_heat_recovery_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
