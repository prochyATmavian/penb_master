"""Source flow preparation and analytical unbalanced native pressure/heat."""
import ast,hashlib
from copy import deepcopy
from pathlib import Path
import pytest
from backend import epb_building as b,penb_duct_native as duct
from backend import penb_active_moisture_network as network
from test_penb_active_ahu_annual import native,basis
from test_penb_active_ahu_D2 import bound
from test_penb_duct_pressure import envelope
from test_penb_duct_leakage_flow import request as flow_request


def case(mode='uncoupled_iso52016',supply=50.,extract=100.,temperature=20.):
    c,_=native();raw=c.model_dump(mode='json');raw['partition_coupling']=mode
    z=raw['zones'][0];z['temperature_control']=dict(kind='air',source_basis=basis('air-control'))
    z['pressure_infiltration']=dict(envelope=envelope(),wind_speed_multiplier=1.,wind_basis=basis('site-wind'),
        balanced_background_flows_only_confirmed=True)
    for h in z['hours']:h.update(airflow_m3_h=float(supply),wind_speed_m_s=0.)
    c=b.Building.model_validate(raw);x=bound(c.zones[0],temperature,0.)
    x['eligible_flow_m3_h']=[float(supply)]*8760;x['moisture_network_sha256']=network.topology_sha(c)
    d=duct.Bound(method=duct.METHOD,source_basis=basis('actual-duct-derived-flow'),role=x['role'],zone_id='Z1',physical_network_id='one-duct-network',
        climate_sha256=x['climate_sha256'],source_profile_sha256=x['source_profile_sha256'],hourly_flow_recipe_sha256='c'*64,
        source_flow_boundary='M5_Table27_common_reference_volume_and_density',site_altitude_m=0.,reference_density_kg_m3=1.204,
        actual_room_supply_reference_m3_h=[float(supply)]*8760,actual_room_extract_reference_m3_h=[float(extract)]*8760)
    x['duct_pressure_airflow']=d.model_dump(mode='json');raw=c.model_dump(mode='json');raw['zones'][0]['active_ahu_supply']=x
    return b.Building.model_validate(raw)


@pytest.mark.parametrize('mode',['uncoupled_iso52016','annex_d_previous_surface'])
@pytest.mark.parametrize('sup,eta,temperature',[(50.,100.,20.),(100.,50.,20.),(50.,100.,10.)])
def test_unbalanced_known_flow_drives_actual_pressure_and_its_own_native_heat(mode,sup,eta,temperature):
    c=case(mode,sup,eta,temperature);before=c.model_dump_json();r=b.calculate(c,include_hourly=True)
    # The one-path pressure boundary admits exactly the missing dry mass.
    # Retained M2 supply cp .34 and M5 infiltration rho*cp .335916 remain
    # separate prescribed conventions, never fitted to each other.
    expected=sup*.34*(20.-temperature)+max(eta-sup,0.)*1.204*.279*10.
    assert r['annual_heating_need_kwh']==pytest.approx(expected*8.760,abs=2e-6)
    assert all(h['zones']['Z1']['power_w']==pytest.approx(expected,abs=1e-7)for h in r['hourly'])
    assert r['pressure_airflow_audit']['maximum_mass_balance_error_kg_h']<1e-7
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    audit=r['pressure_airflow_audit']['known_duct_airflow']['Z1']
    assert audit['actual_known_flow_is_not_guessed_makeup']and not audit['second_sensible_room_gain_added']
    assert c.model_dump_json()==before and not r['can_issue']


def test_ordinary_balanced_native_source_retains_its_old_serialization_and_math():
    c=case(supply=50.,extract=50.);raw=c.model_dump(mode='json');raw['zones'][0]['active_ahu_supply'].pop('duct_pressure_airflow')
    old=b.Building.model_validate(raw);r=b.calculate(old)
    assert r['annual_heating_need_kwh']==pytest.approx(0.,abs=1e-8)
    assert 'known_duct_airflow'not in r['pressure_airflow_audit']
    assert 'duct_pressure_airflow'not in old.zones[0].active_ahu_supply.model_dump(mode='json')


def test_old_balanced_annual_water_route_cannot_silently_consume_new_unbalanced_pressure():
    from test_penb_active_ahu_annual import profile
    c=case();_,services=native();p=profile(c,services)
    with pytest.raises(ValueError,match='společnou roční vodní'):
        network.validate(p,c,services)


@pytest.mark.parametrize('fault',['missing_pressure','wrong_zone','wrong_role','wrong_climate','wrong_profile','wrong_supply','wrong_density','recirculation'])
def test_native_pressure_port_cannot_borrow_another_flow_or_context(fault):
    raw=case().model_dump(mode='json');z=raw['zones'][0];p=z['active_ahu_supply'];d=p['duct_pressure_airflow']
    if fault=='missing_pressure':z['pressure_infiltration']=None
    elif fault=='wrong_zone':d['zone_id']='somewhere-else'
    elif fault=='wrong_role':d['role']='requirement'
    elif fault=='wrong_climate':d['climate_sha256']='d'*64
    elif fault=='wrong_profile':d['source_profile_sha256']='d'*64
    elif fault=='wrong_supply':d['actual_room_supply_reference_m3_h'][0]+=1.
    elif fault=='wrong_density':d['reference_density_kg_m3']=1.2
    elif fault=='recirculation':p.update(recirculated_flow_m3_h=[1.]*8760,recirculation_basis=basis('return'),recirculation_device_id='one-device')
    with pytest.raises(ValueError):b.Building.model_validate(raw)


def annual_flow_request():
    requests=[]
    for k in range(8760):
        q=flow_request();q['hour_of_year']=k+1
        if k%2:q['actual_supply_duct_inlet_m3_h']/=2.;q['actual_extract_duct_outlet_m3_h']/=2.
        requests.append(q)
    return dict(method='prepare-native-detailed-duct-pressure-v1',source_basis=basis('flow-preparation'),role='actual',
        climate_sha256='a'*64,source_profile_sha256='b'*64,hourly_requests=requests)


def test_real_flow_preparation_counts_terminal_and_conditioned_leak_once():
    r=duct.prepare(annual_flow_request());z=r['bound_by_zone']
    assert set(z)=={'Z1','Z2','Z3'}
    for zid,sup,eta in [('Z1',10.,20.),('Z2',30.,24.),('Z3',1.,0.)]:
        d=z[zid]
        assert d['actual_room_supply_reference_m3_h']==pytest.approx([sup,sup/2.]*4380)
        assert d['actual_room_extract_reference_m3_h']==pytest.approx([eta,eta/2.]*4380)
        assert d['source_profile_sha256']=='b'*64
        assert d['hourly_flow_recipe_sha256']==z['Z1']['hourly_flow_recipe_sha256']
    assert not r['actual_AHU_water_coils_and_fans_calculated']and not r['can_issue']


def test_extended_actual_preparation_retains_one_recipe_for_all_true_room_ports():
    from backend import penb_extended_methods as ext
    r=ext.calculate(dict(operation='native_duct_pressure_prepare',payload=annual_flow_request()))
    assert r['bound_by_zone']['Z3']['actual_room_supply_reference_m3_h'][0]==pytest.approx(1.)
    assert not ext.contract()['native_duct_pressure']['annual_AHU_source_integration_complete']


@pytest.mark.parametrize('fault',['clock','role','network','density','inventory'])
def test_preparation_rejects_mixed_source_contexts_before_calculating(fault):
    v=annual_flow_request();q=v['hourly_requests'][-1]
    if fault=='clock':q['hour_of_year']=1
    elif fault=='role':q['role']='classification'
    elif fault=='network':q['physical_network_id']='other'
    elif fault=='density':q['site_altitude_m']=10.
    elif fault=='inventory':q['physical_thermal_zone_ids'].append('other')
    with pytest.raises(ValueError):duct.prepare(v)


SNIPPETS={
    'epb_building.py':[
        "if any(penb_duct_native.selected(z) for z in zones):\n    pressure_audit['known_duct_airflow']=penb_duct_native.audit(zones)",
        "if any(penb_duct_native.selected(zones[i]) for i in pressure_solvers):\n    return {i:penb_duct_native.solve_hour(zones[i],hs[i],n,air[i],solve) for i,solve in pressure_solvers.items()}"],
    'penb_surface_lag.py':[
        "if penb_duct_native.selected(z):\n    return penb_duct_native.solve_hour(z,h,n,t,l['pressure_solver'])",
        "if any(penb_duct_native.selected(z) for z in case.zones):\n    pressure_audit['known_duct_airflow']=penb_duct_native.audit(case.zones)"],
    'penb_active_ahu_models.py':[
        "if p.duct_pressure_airflow is not None:\n    penb_duct_native.validate(zone,p)",
        "duct_pressure_airflow:penb_duct_native.Bound | None=Field(default=None,exclude_if=lambda v:v is None)"]}


def strip_leaky_native(name,source):
    expected={ast.dump(ast.parse(s).body[0],include_attributes=False)for s in SNIPPETS[name]}
    counts=dict(imports=0,clauses=0,dependencies=0)
    class Projection(ast.NodeTransformer):
        def visit_ImportFrom(self,node):
            if ast.dump(node,include_attributes=False)==ast.dump(ast.parse('from . import penb_duct_native').body[0],include_attributes=False):
                counts['imports']+=1;return None
            return node
        def visit_If(self,node):
            if ast.dump(node,include_attributes=False)in expected:counts['clauses']+=1;return None
            return self.generic_visit(node)
        def visit_AnnAssign(self,node):
            if ast.dump(node,include_attributes=False)in expected:counts['clauses']+=1;return None
            return self.generic_visit(node)
        def visit_Assign(self,node):
            if name=='epb_building.py'and any(isinstance(t,ast.Name)and t.id=='IMPLEMENTATION_SHA256'for t in node.targets):
                class Dependency(ast.NodeTransformer):
                    def visit_List(self,n):
                        before=len(n.elts);n.elts=[e for e in n.elts if not(isinstance(e,ast.Constant)and e.value=='penb_duct_native.py')]
                        counts['dependencies']+=before-len(n.elts)
                        return self.generic_visit(n)
                return Dependency().visit(node)
            return self.generic_visit(node)
    tree=Projection().visit(ast.parse(source));return tree,counts


def test_exact_projection_recovers_all_previous_native_source_not_a_wildcard():
    root=Path(__file__).resolve().parents[1]
    pins={'epb_building.py':'a85351297fac469ac6923566cea666b8b7d924152e8e5d3c706a8bc86af025ea',
        'penb_surface_lag.py':'3b2a65d0815c7f4f66177cdf7dbfea15f8178a5330023ce20035239c39ee6ff9',
        'penb_active_ahu_models.py':'22c421fe676f888c1ad95a1cd8c0a7ed5e09fdb5dcd4f2c10f90e150e700984b'}
    for name,sha in pins.items():
        baseline=(root/'artifacts/penb-functional-continuation-2026-11-01'/(name[:-3]+'-before-leaky-native.py')).read_bytes()
        assert hashlib.sha256(baseline).hexdigest()==sha
        projected,counts=strip_leaky_native(name,(root/'backend'/name).read_text())
        assert counts==dict(imports=1,clauses=2,dependencies=int(name=='epb_building.py'))
        assert ast.dump(projected,include_attributes=False)==ast.dump(ast.parse(baseline.decode()),include_attributes=False)


def test_selected_flow_or_ordinary_gain_mutation_cannot_hide_in_source_projection():
    root=Path(__file__).resolve().parents[1];source=(root/'backend/epb_building.py').read_text()
    baseline=ast.dump(ast.parse((root/'artifacts/penb-functional-continuation-2026-11-01/epb_building-before-leaky-native.py').read_text()),include_attributes=False)
    for before,after in [('hs[i],n,air[i],solve','hs[i],n,2*air[i],solve'),
        ('dt*old+hour_gint@internal+gsol@solar','dt*old+2*hour_gint@internal+gsol@solar')]:
        assert source.count(before)==1
        assert ast.dump(strip_leaky_native('epb_building.py',source.replace(before,after))[0],include_attributes=False)!=baseline
