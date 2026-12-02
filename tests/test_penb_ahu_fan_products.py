"""Actual source functions72–75; independent pressure/efficiency hand cases."""
from copy import deepcopy
import pytest
from backend import penb_ahu_fan_products as fan,penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def curve(coefficients=(1.,)):
    return dict(source_basis=BASIS,function='source_declared_polynomial_ascending_powers',minimum_relative_flow=0.,maximum_relative_flow=2.,coefficients=list(coefficients))


def product(mode='NO_CTRL',**updates):
    r=dict(method=fan.METHOD,source_basis=BASIS,nominal_AHU_flow_m3_h=200.,nominal_efficiency=.5,
        efficiency_relative_function=curve(),pressure_and_control_basis=BASIS)
    if mode=='NO_CTRL':r.update(nominal_pressure_pa=100.,pressure_relative_function=curve((0.,0.,1.)))
    else:r.update(design_pressure_pa=200.)
    if mode in {'CONST_PRES','MIN_PRES'}:r['controlled_pressure_fraction']=.3
    r.update(updates);return r


def control(mode='NO_CTRL',system='MULTI_ZONE',design=None):
    d=dict(source_basis=BASIS,system_type=system,fan_control=mode,
        operating_point='printed_hour_mean_actual_unit_volume_already_time_weighted_by_Eq23_24',
        zero_flow_boundary='source_documented_fan_off_standby_in_separate_auxiliary_book',zero_flow_basis=BASIS)
    if mode=='MIN_PRES':d.update(terminal_design_maximum_supply_by_ventilation_zone_m3_h=design or dict(V1=20.,V2=60.),terminal_design_basis=BASIS)
    return d


@pytest.mark.parametrize('system,mode,pressure',[('SINGLE_ZONE','NO_CTRL',25.),('MULTI_ZONE','NO_CTRL',25.),('SINGLE_ZONE','DIRECT',50.),('MULTI_ZONE','CONST_PRES',95.),('MULTI_ZONE','MIN_PRES',73.4)])
def test_all_printed_controller_domains_match_independent_pressure_and_power(system,mode,pressure):
    p=fan.Product.model_validate(product(mode));c=fan.Control.model_validate(control(mode,system))
    r=fan.hour(p,c,actual_unit_flow_m3_h=100.,maximum_terminal_part_load=.8 if mode=='MIN_PRES'else None)
    assert r['pressure_difference_pa']==pytest.approx(pressure,abs=1e-12)
    assert r['efficiency']==.5
    assert r['electricity_kwh']==pytest.approx(100.*pressure/.5/3.6e6,abs=1e-14)
    assert not r['operation_fraction_multiplied_again']and not r['product_curve_extrapolated']


def test_own_tabular_and_polynomial_curves_are_not_default_guesses_or_extrapolations():
    p=product(efficiency_relative_function=curve((.5,.5)))
    a=fan.Product.model_validate(p);p['efficiency_relative_function']=dict(source_basis=BASIS,function='source_declared_piecewise_linear',
        minimum_relative_flow=0.,maximum_relative_flow=2.,points=[dict(relative_flow=0.,relative_factor=.5),dict(relative_flow=1.,relative_factor=1.),dict(relative_flow=2.,relative_factor=1.5)])
    b=fan.Product.model_validate(p);c=fan.Control.model_validate(control())
    assert fan.hour(a,c,actual_unit_flow_m3_h=100.)==fan.hour(b,c,actual_unit_flow_m3_h=100.)
    assert fan.hour(a,c,actual_unit_flow_m3_h=100.)['efficiency']==pytest.approx(.375)
    with pytest.raises(ValueError,match='extrapolace'):fan.hour(a,c,actual_unit_flow_m3_h=401.)


def test_zero_flow_is_sourced_off_not_divide_by_zero_or_invented_standby():
    p=fan.Product.model_validate(product(efficiency_relative_function=curve((0.,1.))))
    r=fan.hour(p,fan.Control.model_validate(control()),actual_unit_flow_m3_h=0.)
    assert r['electricity_kwh']==0. and r['efficiency']is None and r['zero_flow_fan_off']


def test_nonphysical_efficiency_and_unowned_pressure_inputs_are_rejected():
    p=fan.Product.model_validate(product(nominal_efficiency=.9,efficiency_relative_function=curve((.5,.5))))
    with pytest.raises(ValueError,match='Účinnost'):fan.hour(p,fan.Control.model_validate(control()),actual_unit_flow_m3_h=400.)
    p=fan.Product.model_validate(product(design_pressure_pa=100.))
    with pytest.raises(ValueError,match='NO_CTRL'):fan.hour(p,fan.Control.model_validate(control()),actual_unit_flow_m3_h=100.)
    with pytest.raises(ValueError):fan.Control.model_validate(control('MIN_PRES','SINGLE_ZONE'))
    with pytest.raises(ValueError):fan.Curve.model_validate(curve((.1,.8)))


def apply(raw,mode='NO_CTRL'):
    d=raw['devices'][0];d['fan_operating_control']=control(mode)
    if mode=='MIN_PRES':d['fan_operating_control']=control(mode,design={t['ventilation_zone_id']:20. if t['physical_terminal_id']=='T1'else 60. for t in d['network']['terminals']})
    for side in ['supply_fan','extract_fan']:
        d[side].pop('per_fan_specific_power_ws_m3')
        nominal=(d.get('documentary_rating')or {}).get('nominal_supply_flow_m3_h',100.)if side=='supply_fan'else 100.
        p=product(mode,nominal_AHU_flow_m3_h=nominal)
        if mode=='NO_CTRL':p['pressure_relative_function']=curve() # constant pressure100, eta.5 => actual SFP200
        d[side]['product_performance']=p
    return raw


def test_Eq11_uses_actual_terminal_volumes_and_own_design_maxima_not_yearly_peak():
    physical,p,s=source();raw=apply(p.model_dump(mode='json'),'MIN_PRES');p=models.AnnualDetailedAHU.model_validate(raw)
    d=p.devices[0];design=d.fan_operating_control.terminal_design_maximum_supply_by_ventilation_zone_m3_h
    assert fan.maximum_terminal_part_load(d.network,0,design)==pytest.approx(.5)
    raw=deepcopy(raw);raw['devices'][0]['network']['actual_supply_duct_inlet_m3_h']=[94.]*8760
    p=models.AnnualDetailedAHU.model_validate(raw);d=p.devices[0]
    assert fan.maximum_terminal_part_load(d.network,0,design)==pytest.approx(1.)
    prepared=core.Prepared(p,physical)
    actual=prepared.books['U1'][0]['terminals']
    assert max(t['actual_supply_m3_h']/design[next(x.ventilation_zone_id for x in d.network.terminals if x.physical_terminal_id==t['physical_terminal_id'])]for t in actual)==pytest.approx(1.)


@pytest.mark.parametrize('fault',['two_methods','no_controller','only_one_product','wrong_SYS_TYPE','missing_design_zone','fake_design_zone','nominal_conflict','actual_copied_to_reference'])
def test_source_ownership_and_whole_unit_controller_cannot_be_guessed(fault):
    cfg,compiled,active=context();raw=apply(active.ahu['actual'].model_dump(mode='json'),'MIN_PRES');d=raw['devices'][0]
    if fault=='two_methods':d['supply_fan']['per_fan_specific_power_ws_m3']=800.
    elif fault=='no_controller':d.pop('fan_operating_control')
    elif fault=='only_one_product':d['extract_fan'].pop('product_performance');d['extract_fan']['per_fan_specific_power_ws_m3']=800.
    elif fault=='wrong_SYS_TYPE':d['fan_operating_control']=control('DIRECT','SINGLE_ZONE')
    elif fault=='missing_design_zone':d['fan_operating_control']['terminal_design_maximum_supply_by_ventilation_zone_m3_h'].pop(next(iter(d['fan_operating_control']['terminal_design_maximum_supply_by_ventilation_zone_m3_h'])))
    elif fault=='fake_design_zone':d['fan_operating_control']['terminal_design_maximum_supply_by_ventilation_zone_m3_h']['FAKE']=10.
    elif fault=='nominal_conflict':d['supply_fan']['product_performance']['nominal_AHU_flow_m3_h']=91.
    elif fault=='actual_copied_to_reference':raw['role']='classification'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


def test_None_keeps_the_exact_before25_source_hour_and_SFP_operating_arithmetic():
    import importlib.util
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/before25-penb_detailed_ahu_core.py'
    spec=importlib.util.spec_from_file_location('backend._before25_core',path);old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    physical,p,s=source();args=dict(k=0,temperatures={'Z1':20.,'Z2':21.,'Z3':19.},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    assert core.hour(core.Prepared(p,physical),**args)==old.hour(old.Prepared(p,physical),**args)


@pytest.fixture(scope='module')
def executed():
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json')
    raw['ahu']['actual']=apply(raw['ahu']['actual']);raw['ahu']['actual']['devices'][0]['supply_fan_air_heat_fraction']=.5
    active=type(active).model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    result=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,result


def test_real_source_native_generator_and_electricity_use_product_budget_once(executed):
    cfg,compiled,active,r=executed
    unit0=1.204*47*.000279*10
    supply=47*100/.5/3.6e6;extract=48*100/.5/3.6e6
    expected=(unit0-supply*.5)*8760
    room=(10*1.204*.279*10+5*.34*10)*8.760
    assert r['systems']['end_uses']['ventilation']==pytest.approx((supply+extract)*8760,abs=1e-8)
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(expected,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((room+expected)/.95,abs=2e-6)
    assert r['thermal']['annual_heating_need_kwh']==pytest.approx(room,abs=2e-6)
    first=r['current_ahu_result']['detailed_device_records']['U1'][0]
    assert first['numeric_supply_temperature_c']==pytest.approx(20.)
    assert first['fan_product_operating_states']['SUP']['efficiency']==.5
    assert acceptance.evaluate(cfg,compiled,r)['verified']


def test_formal_G_effective_SFP_and_fresh_no_gain_keep_actual_product_source(executed):
    from backend import penb_detailed_ahu_services as services,penb_active_reporting as reporting
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed
    rows=services.formal_fan_rows(r['systems'])
    assert [v['system_sfp_ws_m3']for v in rows]==pytest.approx([200.,200.])
    assert all(v['fan_product_method']==fan.METHOD for v in rows)
    assert all(v['sfp_basis']=='actual_annual_electricity_over_actual_volume_not_product_nominal_SFP'for v in rows)
    t=reporting.systems_table(dict(cases={'actual':r}),closed())
    assert t['active_AHU'][0]['fan_product_operating_method']['actual_product_is_not_a_Czech_reference']
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)


def test_printed_hour_mean_fan_operating_point_does_not_multiply_operation_fraction_twice():
    from test_penb_ahu_flow_control import control as distribution_control
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['network']['operating_flow_control']=distribution_control('ON/OFF_CTRL',nominal_supply_flow_m3_h=94.,nominal_extract_flow_m3_h=96.,operation_fraction=[.5]*8760).model_dump(mode='json')
    for side,nom in [('supply_fan',94.),('extract_fan',96.)]:
        d[side]['product_performance']=product(nominal_AHU_flow_m3_h=nom)
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1']
    assert u['fan_product_operating_states']['SUP']['pressure_difference_pa']==pytest.approx(25.)
    assert u['supply_fan_electricity_kwh']==pytest.approx(47*25/.5/3.6e6,abs=1e-14)
    assert u['extract_fan_electricity_kwh']==pytest.approx(48*25/.5/3.6e6,abs=1e-14)
    assert u['operating_distribution_flow_control']['operation_fraction']==.5


def test_minimum_pressure_zero_request_sourced_branches_keep_actual_terminal_part_load():
    physical,p,s=source();raw=apply(p.model_dump(mode='json'),'MIN_PRES');net=raw['devices'][0]['network']
    for t in net['terminals']:
        t['requested_supply_flow_m3_h']=[0.]*8760;t['requested_extract_M5_signed_m3_h']=[0.]*8760
    from test_penb_ahu_outdoor_bypass import distribution
    net['zero_request_supply_branch_distribution']=distribution('supply')
    net['zero_request_extract_branch_distribution']=distribution('extract')
    p=models.AnnualDetailedAHU.model_validate(raw);d=p.devices[0];c=d.fan_operating_control
    result=fan.maximum_terminal_part_load(d.network,0,c.terminal_design_maximum_supply_by_ventilation_zone_m3_h)
    assert result==pytest.approx(.5)


@pytest.mark.parametrize('case',['physical_casing','normative_unit_loss'])
def test_product_power_uses_the_corrected_whole_unit_flow_and_same_coil_fan_heat(case):
    physical,p,s=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    d['supply_fan_air_heat_fraction']=.5
    if case=='physical_casing':
        from test_penb_ahu_unit_casing import envelope
        d['external_casing_leakage']=envelope()
    else:
        from test_penb_ahu_generation_loss import spec
        d['normative_generation_loss']=spec()
    p=models.AnnualDetailedAHU.model_validate(raw)
    r=core.hour(core.Prepared(p,physical),k=0,temperatures={z.zone_id:20. for z in p.zones},previous={'Z1':.006,'Z2':.008,'Z3':.005},weather=physical.zones[0].hours[744])
    u=r['units']['U1'];power=51.7*100/.5/3.6e6
    assert u['supply_fan_electricity_kwh']==pytest.approx(power,abs=1e-14)
    assert u['extract_fan_electricity_kwh']==pytest.approx(50.4*100/.5/3.6e6,abs=1e-14)
    assert u['served_heating_kwh']==pytest.approx(1.204*51.7*.000279*10-power*.5,abs=1e-13)
    assert u['numeric_supply_temperature_c']==pytest.approx(20.,abs=1e-13)
    assert abs(r['water']['global_balance_residual_kg'])<1e-12


def test_actual_http_schema_retains_product_functions_and_control_sources():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as c:
        r=c.get('/api/penb/pipeline/schema')
        assert r.status_code==200
        assert fan.METHOD in r.text and 'fan_operating_control'in r.text
        assert 'terminal_design_maximum_supply_by_ventilation_zone_m3_h'in r.text
        assert 'source_declared_polynomial_ascending_powers'in r.text


def test_positive_but_numerically_unrepresentable_power_is_rejected_without_replacement_efficiency():
    p=fan.Product.model_validate(product(nominal_efficiency=1e-320))
    with pytest.raises(ValueError,match='číselný rozsah'):fan.hour(p,fan.Control.model_validate(control()),actual_unit_flow_m3_h=100.)
