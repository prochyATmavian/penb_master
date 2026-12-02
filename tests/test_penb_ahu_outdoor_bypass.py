"""Source-owned zero-demand outdoor routes, never guessed leak/room flow."""
from copy import deepcopy
import pytest
from backend import penb_duct_leakage_flow as ducts,penb_leaky_duct_states as air,penb_leaky_duct_water as water
from backend import epb_building,penb_active_composition as composition,penb_active_coupling as coupling
from backend import penb_active_acceptance as acceptance
from test_penb_leaky_duct_water import request as water_request
from test_penb_ahu_flow_control import control
from test_penb_detailed_ahu_main import context
from test_penb_detailed_ahu_core import BASIS


@pytest.mark.parametrize('supply,extract,zero_requested',[(47.,48.,False),(23.5,24.,False),(0.,0.,False),(0.,0.,True)])
def test_omitted_bypass_is_exactly_identical_to_independently_frozen_previous_operator(supply,extract,zero_requested):
    import hashlib,json,sys,types
    from pathlib import Path
    path=Path(__file__).resolve().parents[1]/'artifacts/penb-functional-continuation-2026-11-01/penb_duct_leakage_flow-before-zero-demand-bypass.py'
    source=path.read_bytes();assert hashlib.sha256(source).hexdigest()=='e250e0fc9f618259022d80d67214b7169df691127df5a7addf559f2b2da04c7f'
    name='backend._frozen_duct_flow_before_bypass';module=types.ModuleType(name);module.__package__='backend';sys.modules[name]=module
    try:
        exec(compile(source,str(path),'exec'),module.__dict__)
        from test_penb_duct_leakage_flow import request as flow_request
        r=flow_request(actual_supply_duct_inlet_m3_h=supply,actual_extract_duct_outlet_m3_h=extract)
        if zero_requested:
            for t in r['terminals']:t['requested_supply_flow_m3_h']=t['requested_extract_M5_signed_m3_h']=0.
        assert json.dumps(ducts.calculate(r),sort_keys=True,allow_nan=False)==json.dumps(module.calculate(r),sort_keys=True,allow_nan=False)
    finally:sys.modules.pop(name,None)


def route(side):
    return dict(physical_path_id='outdoor-bypass-'+side,source_basis=BASIS,
        boundary='source_declared_outdoor_route_only_when_all_terminal_requests_zero_no_recirculation_or_recovery')


def request():
    r=water_request();f=r['air']['flow']
    f.update(zero_request_supply_outdoor_bypass=route('supply'),zero_request_extract_outdoor_bypass=route('extract'))
    for t in f['terminals']:t['requested_supply_flow_m3_h']=t['requested_extract_M5_signed_m3_h']=0.
    return r


def distribution(side):
    return dict(method='source_declared_fixed_branch_inlet_flow_shares_at_zero_total_terminal_request',source_basis=BASIS,
        shares_by_physical_terminal_id={'T1':11/47,'T2':36/47}if side=='supply'else {'T1':.5,'T2':.5})


def test_documented_zero_demand_branch_shares_deliver_real_room_air_instead_of_forcing_a_bypass():
    f=request()['air']['flow'];f.pop('zero_request_supply_outdoor_bypass');f.pop('zero_request_extract_outdoor_bypass')
    f.update(zero_request_supply_branch_distribution=distribution('supply'),zero_request_extract_branch_distribution=distribution('extract'))
    r=ducts.calculate(f)
    assert [x['actual_supply_m3_h']for x in r['terminals']]==pytest.approx([10.,30.])
    assert [x['actual_extract_m3_h']for x in r['terminals']]==pytest.approx([20.,20.])
    assert r['outside_supply_duct_leak_m3_h']==pytest.approx(6.)
    assert r['rooms']['Z3']['supply_leak_into_room_m3_h']==pytest.approx(1.)
    assert r['zero_request_source_branch_distribution_used']==dict(supply=True,extract=True)
    assert abs(r['network_mass_balance_error_kg_h'])<1e-12
    assert 'outside_supply_bypass_m3_h'not in r


@pytest.mark.parametrize('fault',['sum','missing_branch','extra_branch','same_flow_bypass','boolean'])
def test_zero_demand_branch_shares_require_whole_sourced_physical_distribution(fault):
    f=request()['air']['flow'];f.pop('zero_request_supply_outdoor_bypass');f['zero_request_supply_branch_distribution']=distribution('supply')
    p=f['zero_request_supply_branch_distribution']['shares_by_physical_terminal_id']
    if fault=='sum':p['T1']=.1
    elif fault=='missing_branch':p.pop('T2')
    elif fault=='extra_branch':p['FAKE']=0.
    elif fault=='same_flow_bypass':f['zero_request_supply_outdoor_bypass']=route('supply')
    elif fault=='boolean':p['T1']=True
    with pytest.raises(ValueError):ducts.calculate(f)


def test_hourly_zero_demand_valve_distribution_is_not_cached_as_one_unmoving_room_flow():
    from test_penb_detailed_ahu_core import source
    from backend import penb_detailed_ahu_models as models,penb_detailed_ahu_core as core
    physical,p,services=source();raw=p.model_dump(mode='json');net=raw['devices'][0]['network']
    for t in net['terminals']:t['requested_supply_flow_m3_h']=t['requested_extract_M5_signed_m3_h']=[0.]*8760
    net['zero_request_supply_branch_distribution']=distribution('supply')
    net['zero_request_supply_branch_distribution']['shares_by_physical_terminal_id']={'T1':[11/47]+[0.]*8759,'T2':[36/47]+[1.]*8759}
    net['zero_request_extract_branch_distribution']=distribution('extract')
    p=models.AnnualDetailedAHU.model_validate(raw);prepared=core.Prepared(p,physical)
    assert prepared.supply['Z1'][0]==pytest.approx(10.)and prepared.supply['Z1'][1]==0.
    assert prepared.supply['Z2'][0]==pytest.approx(30.)and prepared.supply['Z2'][1]==pytest.approx(47/1.2)


def test_explicit_outdoor_bypass_has_own_air_path_without_terminal_or_leak_flow():
    r=request();book=ducts.calculate(r['air']['flow'])
    assert book['outside_supply_bypass_m3_h']==47. and book['outside_extract_bypass_m3_h']==48.
    assert book['outside_supply_duct_leak_m3_h']==book['outside_extract_duct_intake_m3_h']==0.
    assert book['network_volume_balance_error_m3_h']==0.
    assert all(all(v==0. for v in room.values())for room in book['rooms'].values())
    assert not book['requirements']
    assert book['zero_request_bypass_not_an_Eq6_7_or_duct_leak_substitution']


@pytest.mark.parametrize('interpretation',['printed_Eq20','source_declared_normalized_mass_mixing'])
def test_bypass_carries_actual_supply_heat_water_and_outdoor_extract_with_no_fake_room_stock(interpretation):
    r=request();r['air']['extract_water_interpretation']=interpretation;before=deepcopy(r)
    state=air.calculate(r['air'])
    assert state['actual_extract_outlet_temperature_c']==pytest.approx(20.)
    assert state['selected_extract_outlet_humidity_ratio_kg_kg']==pytest.approx(.002)
    assert state['physical_state_usable']and abs(state['supply_sensible_balance_error_kwh'])<1e-12
    a=water.calculate(r)
    assert [z['actual_humidity_ratio_kg_kg']for z in a['rooms']]==pytest.approx([.006,.008,.005],abs=1e-12)
    assert a['actual_source_treatment_water_kg_h']==pytest.approx(1.204*47*(.004-.002),abs=1e-12)
    assert a['external_air_water_kg_h']==pytest.approx(-a['actual_source_treatment_water_kg_h'],abs=1e-12)
    assert abs(a['total_storage_change_water_kg'])<1e-12 and abs(a['global_water_balance_residual_kg'])<1e-12
    assert r==before


@pytest.mark.parametrize('fault',['supply_missing','extract_missing','duplicate','fake_room','terminal_collision'])
def test_bypass_destination_and_identity_cannot_be_invented_or_shared(fault):
    r=request();f=r['air']['flow']
    if fault=='supply_missing':f.pop('zero_request_supply_outdoor_bypass')
    elif fault=='extract_missing':f.pop('zero_request_extract_outdoor_bypass')
    elif fault=='duplicate':f['zero_request_extract_outdoor_bypass']['physical_path_id']=f['zero_request_supply_outdoor_bypass']['physical_path_id']
    elif fault=='fake_room':f['zero_request_supply_outdoor_bypass']['thermal_zone_id']='FAKE'
    elif fault=='terminal_collision':f['zero_request_supply_outdoor_bypass']['physical_path_id']=f['terminals'][0]['physical_terminal_id']
    with pytest.raises(ValueError):ducts.calculate(f)


@pytest.mark.parametrize('routing',['outdoor_bypass','fixed_real_room_branches'])
def test_real_continuous_annual_source_retains_its_zero_request_distribution_and_energy(routing):
    cfg,compiled,active=context(isolated_passive=True);services=compiled['services'];native=compiled['actual'].model_dump(mode='json')
    for z in native['zones'][:2]:
        for h in z['hours']:h['airflow_m3_h']=0.
        services['zones'][z['id']]['mechanical_flow_m3_h']=[0.]*8760;services['zones'][z['id']]['outdoor_flow_m3_h']=[0.]*8760
    physical=epb_building.Building.model_validate(native);raw=active.model_dump(mode='json');p=raw['ahu']['actual'];net=p['devices'][0]['network']
    p['devices'][0]['documentary_rating']['nominal_supply_flow_m3_h']=47.
    for t in net['terminals']:t['requested_supply_flow_m3_h']=t['requested_extract_M5_signed_m3_h']=[0.]*8760
    net.pop('actual_supply_duct_inlet_m3_h');net.pop('actual_extract_duct_outlet_m3_h')
    net.update(operating_flow_control=control('NO_CTRL',nominal_supply_flow_m3_h=47.,nominal_extract_flow_m3_h=48.).model_dump(mode='json'),
        zero_request_supply_outdoor_bypass=route('supply'),zero_request_extract_outdoor_bypass=route('extract'))
    if routing=='fixed_real_room_branches':
        net.pop('zero_request_supply_outdoor_bypass');net.pop('zero_request_extract_outdoor_bypass')
        net.update(zero_request_supply_branch_distribution=distribution('supply'),zero_request_extract_branch_distribution=distribution('extract'))
    p.update(physical_input_sha256=composition.physical_sha(physical),services_sha256=acceptance.digest(services))
    active=type(active).model_validate(raw)
    compiled.update(actual=physical,pipeline_active_systems=active.model_dump(mode='json'),pipeline_active_original_services=deepcopy(services))
    result=coupling.coupled_systems(physical,services,cfg,active_systems=active,compiled=compiled)
    unit_heat=1.204*47*.000279*10*8760;room_heat=(5*.34*10+(10*1.204*.279*10 if routing=='fixed_real_room_branches'else 0.))*8.760
    assert result['thermal']['annual_heating_need_kwh']==pytest.approx(room_heat,abs=2e-6)
    assert result['systems']['end_uses']['heating']==pytest.approx((unit_heat+room_heat)/.95,abs=2e-6)
    assert result['systems']['end_uses']['ventilation']==pytest.approx((47+48)*800/3600000*8760,abs=1e-7)
    source=result['current_ahu_result'];assert source['all_requested_states_met']and not source['requirements']
    assert source['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-11
    summary=result['systems']['active_systems_source_ports']['active_AHU']['detailed_distribution']['devices'][0]
    if routing=='outdoor_bypass':
        assert summary['unconditioned_supply_leak_m3']==summary['unconditioned_extract_intake_m3']==0.
        assert summary['outside_supply_bypass_m3']==47.*8760 and summary['outside_extract_bypass_m3']==48.*8760
        assert all(not any(p.eligible_flow_m3_h)for p in source['bound_supply_by_zone'].values())
    else:
        assert summary['unconditioned_supply_leak_m3']==pytest.approx(7.*8760,abs=1e-7)
        assert summary['unconditioned_extract_intake_m3']==pytest.approx(4.*8760,abs=1e-7)
        assert source['bound_supply_by_zone']['Z1'].eligible_flow_m3_h[0]==pytest.approx(10.)
    proof=acceptance.evaluate(cfg,compiled,result);assert proof['verified'],proof
    assert not proof['can_issue']
