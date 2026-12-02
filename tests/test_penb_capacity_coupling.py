"""Source-selected classes, independent adiabatic circuits, no mass fitting."""
import pytest
from backend import penb_capacity as cap,penb_zone_coupling as coupling,epb_building as b
from backend.penb_assessment_models import Construction
from test_epb_building import analytic_case,BASIS


@pytest.mark.parametrize('name,value',[('very_light',50000),('light',75000),('medium',110000),('heavy',175000),('very_heavy',250000)])
def test_cas_b14_selected_classes(name,value):
    c=cap.Capacity(method='iso52016_b14',source_basis=BASIS,mass_class='I',capacity_class=name)
    r=cap.calculate(c)
    assert r['capacity_j_m2k']==value
    assert r['nodal_capacity_j_m2k']==[0,0,0,0,value]
    assert not r['alternative_requires_validation'] and not r['can_issue']
    constructed=Construction(u_w_m2k=.3,capacity_input=c)
    assert constructed.capacity_j_m2k==value and constructed.mass_class=='I'
    with pytest.raises(ValueError,match='odporuje'):
        Construction(u_w_m2k=.3,capacity_j_m2k=value+1,capacity_input=c)


def test_physical_layers_are_not_effective_internal_capacity():
    c=cap.Capacity(method='physical_layers_alternative',source_basis=BASIS,mass_class='D',
        layers=[dict(id='concrete',thickness_m=.2,density_kg_m3=2400,specific_heat_j_kgk=1000,basis=BASIS)])
    r=cap.calculate(c)
    assert r['capacity_j_m2k']==480000
    assert r['alternative_requires_validation']
    assert r['effective_internal_zone_capacity_j_k'] is None


@pytest.mark.parametrize('cls,shares,halfclasses',[
    ('I',[0,1],['I','I']),('E',[1,0],['I','I']),('IE',[.5,.5],['I','I']),
    ('D',[.5,.5],['D','D']),('M',[.5,.5],['E','E'])])
def test_adiabatic_partition_cuts_preserve_physical_mass(cls,shares,halfclasses):
    c=analytic_case(wall_capacity=120000)
    c.partition_coupling='uncoupled_iso52016';c.partitions[0].mass_class=cls
    split,audit=coupling.prepare(c)
    assert split.partitions==[] and not split.air_links
    assert [z.surfaces[0].mass_class for z in split.zones]==halfclasses
    assert [z.surfaces[0].capacity_j_m2k/120000 for z in split.zones]==shares
    assert cap.inventory(split)['total_physical_j_k']==cap.inventory(c)['total_physical_j_k']
    assert not audit['physical_capacity_duplicated']
    assert all(z.surfaces[0].resistance_m2k_w==1 for z in split.zones)
    assert c.partitions[0].capacity_j_m2k==120000  # original is immutable


def test_uncoupled_zones_match_independent_adiabatic_steady_heat_balance():
    c=analytic_case();c.partition_coupling='uncoupled_iso52016'
    r=b.calculate(c,include_hourly=True)
    # An adiabatic face has no steady heat loss. Each room's load is solely
    # its independent 10 W/K outdoor air flow times its controlled temperature.
    for row in r['hourly']:
        assert row['zones']['Z1']['power_w']==pytest.approx(200,abs=1e-7)
        assert row['zones']['Z2']['power_w']==pytest.approx(160,abs=1e-7)
    assert r['annual_heating_need_kwh']==pytest.approx(360*8.760,abs=1e-7)
    assert r['maximum_whole_zone_balance_error_w']<1e-7
    assert r['coupling_audit']['method']=='uncoupled_iso52016'
    assert not r['coupling_audit']['annex_d_implemented']


def test_open_door_mixing_cannot_be_silently_dropped_in_uncoupled_method():
    raw=analytic_case().model_dump(mode='json');raw['partition_coupling']='uncoupled_iso52016'
    raw['air_links']=[dict(id='open-door',zone_a='Z1',zone_b='Z2',flow_m3_h=1,air_capacity_wh_m3k=.34,source_basis=BASIS)]
    with pytest.raises(ValueError,match='sloučit'):
        b.Building.model_validate(raw)
