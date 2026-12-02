"""Actual recirculation thermal conductance, distinct fresh-air/source books."""
import ast,hashlib
from copy import deepcopy
from pathlib import Path
import pytest
from backend import epb_building as b,penb_active_ahu_models as p
from test_penb_active_ahu_annual import native,basis
from test_penb_active_ahu_D2 import bound


def case(mode='uncoupled_iso52016',supply=10.,outside=-10.):
    original,_=native();raw=original.model_dump(mode='json');raw['partition_coupling']=mode
    for z in raw['zones']:
        z['temperature_control']=dict(kind='air',source_basis=basis('analytical-air-thermostat'))
        for h in z['hours']:h.update(airflow_m3_h=25.,temperature_c=outside)
    original=b.Building.model_validate(raw);raw=original.model_dump(mode='json')
    x=bound(original.zones[0],supply,0.);x.update(eligible_flow_m3_h=[25.]*8760,
        recirculated_flow_m3_h=[75.]*8760,recirculation_basis=basis('actual-return-stream'),recirculation_device_id='one-AHU')
    raw['zones'][0]['active_ahu_supply']=x
    return b.Building.model_validate(raw)


@pytest.mark.parametrize('mode',['uncoupled_iso52016','annex_d_previous_surface'])
@pytest.mark.parametrize('supply',[10.,20.])
def test_total_supply_not_fresh_flow_drives_actual_room_heat_exchange(mode,supply):
    c=case(mode,supply);before=c.model_dump_json();out=b.calculate(c,include_hourly=True)
    expected=100*.34*(20-supply)
    assert out['annual_heating_need_kwh']==pytest.approx(expected*8.760,abs=1e-6)
    assert all(h.airflow_m3_h==25. for h in c.zones[0].hours) # original actual outdoor flow
    for h in out['hourly']:assert h['zones']['Z1']['power_w']==pytest.approx(expected,abs=1e-7)
    audit=out['active_ahu_supply_audit']['Z1']
    assert audit['eligible_ventilation_net_heat_kwh']==pytest.approx(25*.34*(supply-20)*8.760,abs=1e-6)
    assert audit['recirculation']['net_room_heat_kwh']==pytest.approx(75*.34*(supply-20)*8.760,abs=1e-6)
    assert not audit['recirculation']['outdoor_airflow_increased']
    assert out['maximum_whole_zone_balance_error_w']<1e-7
    assert c.model_dump_json()==before


def test_no_selected_recirculation_preserves_original_supplied_flow_and_serialization():
    c=case();raw=c.model_dump(mode='json');x=raw['zones'][0]['active_ahu_supply']
    for key in ('recirculated_flow_m3_h','recirculation_basis','recirculation_device_id'):x.pop(key)
    old=b.Building.model_validate(raw);out=b.calculate(old)
    assert out['annual_heating_need_kwh']==pytest.approx(25*.34*10*8.760,abs=1e-7)
    assert 'recirculation' not in out['active_ahu_supply_audit']['Z1']
    assert 'recirculated_flow_m3_h' not in old.zones[0].active_ahu_supply.model_dump(mode='json')


def projected_source(name,source):
    # Preserve the earlier recirculation proof while independently removing
    # only the later exact, separately reviewed unbalanced-duct additions.
    from test_penb_duct_native import strip_leaky_native
    source=ast.unparse(strip_leaky_native(name,source)[0])
    snippets={
        'epb_building.py':"if any(z.active_ahu_supply is not None and z.active_ahu_supply.recirculated_flow_m3_h is not None for z in zones):\n    background+=np.array([penb_active_ahu_models.recirculation_conductance(z,n) if z.active_ahu_supply is not None and z.active_ahu_supply.recirculated_flow_m3_h is not None else 0. for z in zones])",
        'penb_surface_lag.py':"if z.active_ahu_supply is not None and z.active_ahu_supply.recirculated_flow_m3_h is not None:\n    background+=penb_active_ahu_models.recirculation_conductance(z,n)"}
    expected=ast.dump(ast.parse(snippets[name]).body[0],include_attributes=False)
    class Projection(ast.NodeTransformer):
        removed=0
        def visit_If(self,node):
            if ast.dump(node,include_attributes=False)==expected:
                self.removed+=1;return None
            return self.generic_visit(node)
    project=Projection();tree=project.visit(ast.parse(source))
    return ast.dump(tree,include_attributes=False),project.removed


def test_entire_prior_native_AST_is_recovered_by_removing_only_new_conditional_conductance():
    root=Path(__file__).resolve().parents[1]
    expected={'epb_building.py':'59e636c6b1918f0ba9f43b75d1cdb5dae6c517b8753e09e3eecd0e5c0ca0f277',
        'penb_surface_lag.py':'3012308c67f45b7e0986f076e2a76947eebf58145cd800008e69fd4bd9a41a1b'}
    for name,sha in expected.items():
        baseline=(root/'artifacts/penb-functional-continuation-2026-11-01'/(name[:-3]+'-before-recirculated-sensible.py')).read_bytes()
        assert hashlib.sha256(baseline).hexdigest()==sha
        got,removed=projected_source(name,(root/'backend'/name).read_text())
        assert removed==1
        assert got==ast.dump(ast.parse(baseline.decode()),include_attributes=False)


def test_extra_thermal_or_selected_flow_multiplier_is_not_hidden_by_preservation_projection():
    root=Path(__file__).resolve().parents[1];s=(root/'backend/epb_building.py').read_text()
    old=(root/'artifacts/penb-functional-continuation-2026-11-01/epb_building-before-recirculated-sensible.py').read_text()
    baseline=ast.dump(ast.parse(old),include_attributes=False)
    assert projected_source('epb_building.py',s)[0]==baseline
    for before,after in [('dt*old+hour_gint@internal+gsol@solar','dt*old+2*hour_gint@internal+gsol@solar'),
        ('background+=np.array([penb_active_ahu_models.recirculation_conductance','background+=2*np.array([penb_active_ahu_models.recirculation_conductance')]:
        assert s.count(before)==1
        assert projected_source('epb_building.py',s.replace(before,after))[0]!=baseline


def test_flow_source_identity_is_required_and_total_flow_is_not_silently_capped():
    raw=case().zones[0].active_ahu_supply.model_dump(mode='json')
    wrong=deepcopy(raw);wrong.pop('recirculation_basis')
    with pytest.raises(ValueError):p.BoundActiveSupply.model_validate(wrong)
    wrong=deepcopy(raw);wrong['recirculated_flow_m3_h'][0]=1e7
    with pytest.raises(ValueError):p.BoundActiveSupply.model_validate(wrong)
