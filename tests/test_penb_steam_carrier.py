"""Actual steam carrier82, separate product ratio and one calorific conversion."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from backend import penb_steam_carrier as steam,penb_unit_treatment as unit
from backend import penb_detailed_ahu_models as models,penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_unit_treatment import request as unit_request
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def ratio(value=.9):
    return dict(method='source-declared-EN-vapour-output-to-non-electric-carrier-input-ratio',useful_output_definition='EN16798-produced-steam-vapour-energy',
        input_definition='generator_carrier_input_on_declared_energy_basis_including_thermal_losses_excluding_existing_electric_auxiliaries',
        effective_output_input_ratio=value,operating_domain='documented_constant_effective_ratio_for_all_selected_operating_hours',definition_basis=BASIS)


def spec(carrier='gas',**updates):
    r=dict(method=steam.METHOD,role='actual',source_basis=BASIS,physical_generator_id='S1',energy_carrier=carrier,carrier_selection_basis=BASIS,
        input_energy_basis='final_imported_heat'if carrier.startswith('district_')else 'net_calorific_value',input_basis_source=BASIS,
        energy_method=dict(method='EN16798-Eq82-direct-delivered-steam-input'),maximum_generator_input_kw=.5,rating_basis=BASIS,
        operation_fraction=1.,runtime_basis=BASIS,source_boundary='one_standalone_generator_for_this_AHU_not_shared_with_H_TV_CHP_solar_or_other_units',
        thermal_loss_boundary='source_declared_generator_losses_outside_conditioned_air_and_rooms_no_unowned_gain',loss_boundary_basis=BASIS,
        electric_auxiliary_boundary='generator_electric_auxiliaries_already_in_existing_unit_auxiliary87_91_not_added_here',electric_auxiliary_ownership_basis=BASIS)
    r.update(updates);return r


def request(sg=None):
    sg=sg or spec()
    return unit_request(humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=1.,energy_carrier=sg['energy_carrier']),steam_generation=sg,
        required_minimum_supply_humidity_ratio_kg_kg=.006,heating_coil_position='before_humidifier')


@pytest.mark.parametrize('carrier',['gas','coal','lpg','fuel_oil','pellets','wood','district_renewable_over_80','district_efficient_other','district_other','other'])
def test_direct82_is_already_one_delivered_input_on_the_actual_carrier(carrier):
    r=unit.calculate(request(spec(carrier)));water=1.204*47*(.006-.002);expected=water*.680
    assert r['generated_humidifier_water_kg']==pytest.approx(water,abs=1e-13)
    assert r['steam_non_electric_carrier_inputs_kwh']=={carrier:pytest.approx(expected)}
    assert r['steam_electricity_kwh']==r['humidifier_pump_electricity_kwh']==0.
    assert r['steam_generation_receipt']['direct82_divided_by_efficiency_again']is False
    assert r['actual_supply_temperature_c']==20. and abs(r['air_side_first_law_residual_kwh'])<1e-12
    assert not r['requirements']and not r['can_issue']


@pytest.mark.parametrize('basis,eta,hhv',[('net_calorific_value',.9,None),('gross_calorific_value',.81,1.11),('net_calorific_value',1.05,1.11)])
def test_source_ratio_and_calorific_basis_are_distinct_and_each_applied_once(basis,eta,hhv):
    sg=spec(input_energy_basis=basis,energy_method=ratio(eta))
    if hhv is not None:sg['fuel_hhv_lhv_ratio']=hhv
    r=unit.calculate(request(sg));water=1.204*47*.004;raw=water*.680/eta;final=raw/(hhv if basis=='gross_calorific_value'else 1.)
    assert r['steam_non_electric_carrier_inputs_kwh']['gas']==pytest.approx(final)
    rec=r['steam_generation_receipt'];assert rec['raw_generator_input_on_declared_basis_kwh']==pytest.approx(raw)
    assert rec['fuel_conversion_to_net_applied']==(basis=='gross_calorific_value')
    assert rec['product_ratio_applied']and r['steam_electricity_kwh']==0.


@pytest.mark.parametrize('power,fraction',[(.02,1.),(.5,0.),(.02,.5)])
def test_generator_power_and_same_runtime_limit_water_BEFORE_room_delivery(power,fraction):
    r=unit.calculate(request(spec(maximum_generator_input_kw=power,operation_fraction=fraction)));water=power*fraction/.680
    assert r['generated_humidifier_water_kg']==pytest.approx(water)
    assert r['steam_non_electric_carrier_inputs_kwh']['gas']==pytest.approx(power*fraction)
    assert r['unmet_humidification_water_kg']>0 and 'actual_unit_humidification_target_unmet'in r['requirements']
    assert abs(r['air_side_first_law_residual_kwh'])<1e-12


@pytest.mark.parametrize('fault',['gross_without_ratio','gross_direct82','HHV_above_one','net_above_one_without_basis','district_as_fuel','fuel_as_heat','wrong_carrier','solar_without_producer','ambient','reference_copy','missing_aux_boundary','bool_rating'])
def test_unsupported_or_ambiguous_source_cannot_silently_enter_the_ledger(fault):
    sg=spec();r=request(sg)
    if fault=='gross_without_ratio':sg.update(input_energy_basis='gross_calorific_value',energy_method=ratio(.8))
    elif fault=='gross_direct82':sg.update(input_energy_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.11)
    elif fault=='HHV_above_one':sg.update(input_energy_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.11,energy_method=ratio(1.05))
    elif fault=='net_above_one_without_basis':sg['energy_method']=ratio(1.05)
    elif fault=='district_as_fuel':sg['energy_carrier']='district_other';r['humidifier']['energy_carrier']='district_other'
    elif fault=='fuel_as_heat':sg['input_energy_basis']='final_imported_heat'
    elif fault=='wrong_carrier':r['humidifier']['energy_carrier']='coal'
    elif fault=='solar_without_producer':sg['energy_carrier']='onsite_solar_thermal';r['humidifier']['energy_carrier']='onsite_solar_thermal'
    elif fault=='ambient':sg['energy_carrier']='ambient';r['humidifier']['energy_carrier']='ambient'
    elif fault=='reference_copy':r['role']='classification'
    elif fault=='missing_aux_boundary':sg.pop('electric_auxiliary_ownership_basis')
    else:sg['maximum_generator_input_kw']=True
    with pytest.raises(ValueError):unit.calculate(r)


def test_off_source_keeps_no_fake_attained_state_or_fuel_and_old_default_output_is_exact():
    r=request();r['actual_unit_supply_flow_m3_h']=0.;out=unit.calculate(r)
    assert out['actual_supply_temperature_c']is None and out['generated_humidifier_water_kg']==0.
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before35-penb_unit_treatment.py')
    sp=importlib.util.spec_from_file_location('backend._before35_unit',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=unit_request();assert unit.calculate(raw)==old.calculate(raw)
    from test_penb_unit_treatment import steam_source
    raw=unit_request(required_minimum_supply_humidity_ratio_kg_kg=.008,
        humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=.002,energy_carrier='electricity'),steam_generation=steam_source())
    assert unit.calculate(raw)==old.calculate(raw)


def test_component_API_and_source_schema_transport_real_carrier_without_project_write():
    from fastapi.testclient import TestClient
    from backend.app import app
    with TestClient(app,base_url='http://127.0.0.1:8765')as client:
        schema=client.get('/api/penb/pipeline/schema');assert schema.status_code==200
        assert steam.METHOD in schema.text and 'electric_auxiliary_ownership_basis'in schema.text
        response=client.post('/api/penb/extended-methods/calculate',json=dict(operation='central_unit_treatment',payload=request()))
        assert response.status_code==200,response.text
    r=response.json();assert r['steam_non_electric_carrier_inputs_kwh']['gas']==pytest.approx(1.204*47*.004*.680)
    assert r['steam_electricity_kwh']==0. and not r['can_issue']


def test_PV_offsets_only_existing_electricity_and_never_purchased_steam_fuel():
    from backend import penb_pv_accounting as pv
    from backend.penb_normative import CZ_NREN
    fuel=unit.calculate(request())['steam_non_electric_carrier_inputs_kwh']['gas']
    r=pv.calculate(pv.Request(method=pv.METHOD,source_basis=BASIS,epb_electricity_kwh={'ventilation':[.01,.02,0.]},
        non_epb_electricity_kwh=[0.]*3,pv_net_production_kwh=[1.]*3,other_carriers_kwh={'gas':{'humidity':[fuel]*3}}))
    assert r['period_totals']['grid_epb_kwh']==0.
    assert r['service_pv_kwh']['ventilation']==[.01,.02,0.]
    assert r['period_totals']['nonrenewable_primary_kwh']==pytest.approx(3*fuel*CZ_NREN['gas'])
    assert r['period_totals']['delivered_kwh']==pytest.approx(.03+3*fuel)


def apply(raw,sg=None):
    d=raw['devices'][0];sg=sg or spec();d.update(humidifier=dict(kind='steam',source_basis=BASIS,maximum_water_kg_h=1.,energy_carrier=sg['energy_carrier']),
        steam_generation=sg,heating_coil_position='before_humidifier',humidity_control='intersection_of_served_room_supply_limits',
        auxiliary_ventilation_electricity_kwh=[.01]*8760)
    if d.get('documentary_rating'):d['documentary_rating']['nominal_humidifier_input_kw']=sg['maximum_generator_input_kw']
    raw['humidity_dispatch_order']=['U1']
    for z in raw['zones']:
        z['minimum_zone_rh_percent']=[40. if z['zone_id']in('Z1','Z2')else 0.]*8760
        z['maximum_zone_rh_percent']=[70. if z['zone_id']in('Z1','Z2')else 100.]*8760
    return raw


@pytest.mark.parametrize('fault',['duplicate_generator','runtime','rating','reference','carrier'])
def test_actual_annual_inventory_protects_role_runtime_rating_and_one_physical_generator(fault):
    _,p,_=source();raw=apply(p.model_dump(mode='json'));d=raw['devices'][0]
    if fault=='duplicate_generator':
        two=deepcopy(d);two['physical_device_id']='U2';two['network']['physical_network_id']='N2';raw['devices'].append(two);raw['humidity_dispatch_order'].append('U2')
    elif fault=='runtime':d['steam_generation']['operation_fraction']=.5
    elif fault=='rating':d['documentary_rating']=dict(physical_device_id='U1',source_basis=BASIS,origin='documented',nominal_supply_flow_m3_h=90.,nominal_humidifier_input_kw=1.)
    elif fault=='reference':raw['role']='classification'
    else:d['humidifier']['energy_carrier']='coal'
    with pytest.raises(ValueError):models.AnnualDetailedAHU.model_validate(raw)


@pytest.fixture(scope='module',params=['direct','gross_ratio'])
def executed(request):
    from backend.penb_active_systems import ActiveSystems
    cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');sg=spec()
    if request.param=='gross_ratio':sg.update(input_energy_basis='gross_calorific_value',fuel_hhv_lhv_ratio=1.11,energy_method=ratio(.81))
    apply(raw['ahu']['actual'],sg);active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
    r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    return cfg,compiled,active,r


def test_actual_year_steam_goes_to_gas_humidity_not_boiler_heat_or_electricity(executed):
    cfg,compiled,active,r=executed;sg=active.ahu['actual'].devices[0].steam_generation
    rows=r['current_ahu_result']['detailed_device_records']['U1'];water=sum(h['generated_humidifier_water_kg']for h in rows)
    expected=water*.680/steam.ratio(sg)/(sg.fuel_hhv_lhv_ratio if sg.input_energy_basis=='gross_calorific_value'else 1.)
    assert expected>0
    assert r['systems']['carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(expected,abs=1e-7)
    assert r['systems']['carrier_end_uses_kwh']['electricity']['humidity']==0.
    from backend.penb_normative import CZ_NREN
    assert r['systems']['primary_carrier_end_uses_kwh']['gas']['humidity']==pytest.approx(expected*CZ_NREN['gas'],abs=1e-7)
    assert r['systems']['active_systems_source_ports']['humidity_non_electric_carrier_inputs_kwh']['gas']==pytest.approx(expected,abs=1e-7)
    heat=r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+heat)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx((95*800/3600000+.01)*8760,abs=1e-7)
    proof=acceptance.evaluate(cfg,compiled,r);assert proof['verified'],proof
    assert not proof['source_methods_accepted']and not proof['can_issue']


def test_actual_G_PDF_names_real_generator_and_fresh_no_gain_keeps_carrier(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    p=row['steam_carrier_source'];assert p['source']['physical_generator_id']=='S1'and p['source']['energy_carrier']=='gas'
    assert row['nominal_humidifier_input_kw']==.5
    assert 'Samostatný parní zdroj S1'in pdf.active_ahu_steam_carrier_note(row)
    bad=deepcopy(row);bad['steam_carrier_source']['annual']['carrier_input_kwh']*=2
    with pytest.raises(ValueError):pdf.active_ahu_steam_carrier_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)
