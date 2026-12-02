import pytest
from backend import penb_renewable_dispatch as hub

BASIS=dict(title='Independent synthetic bus example',edition='2026-11-12',sha256='a'*64,
           locator='Explicit source/control operands, not a measured building')


def producer(id='pv', kind='pv', values=None, **kw):
    values=values or [4.,0.]
    raw=dict(id=id,kind=kind,source_basis=BASIS,electricity_kwh=values,
             electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,
             available_heat_kwh=[0.]*len(values),electricity_resource_factor=0.,heat_resource_factor=0.)
    raw.update(kw)
    if kind=='chp':
        f=raw['electricity_resource_factor']
        raw.update(fuel_carrier='gas',fuel_input_lhv_kwh=[3*v for v in values],
                   thermal_resource_fraction=1-f/3,available_heat_kwh=list(values),
                   heat_resource_factor=3-f,zero_output_heat_weights={'heating':1.})
    return raw


def request(producers=None, **kw):
    producers=producers or [producer()]
    n=len(producers[0]['electricity_kwh'])
    raw=dict(source_basis=BASIS,producers=producers,electricity_priority=[p['id']for p in producers],
             heat_priority=[p['id']for p in producers],electrical_loads_kwh={'lighting':[1.]*n},
             non_epb_load_kwh=[0.]*n)
    raw.update(kw)
    return raw


def battery(**kw):
    raw=dict(capacity_kwh=10.,charge_kw=10.,discharge_kw=10.,charge_efficiency=.8,
             discharge_efficiency=.9,ac_dc_efficiency=.95,dc_ac_efficiency=.96,
             self_discharge_per_hour=0.,boundary='prescribed',initial_kwh=0.,
             initial_resource_factor=0.,source_basis=BASIS)
    raw.update(kw)
    return raw


def test_hourly_iso_figure7_matching_has_separate_non_epb_and_grid_destinations():
    r=hub.calculate(request([producer(values=[198.])],electrical_loads_kwh={'lighting':[70.]},non_epb_load_kwh=[30.]))
    h=r['hourly'][0]
    assert h['physical_grid_export_kwh']==98
    assert h['producers']['pv']['direct_electricity_by_service_kwh']['lighting']==70
    assert h['producers']['pv']['direct_non_epb_kwh']==30
    assert h['grid_by_service_kwh']['lighting']==0


def test_source_priority_changes_origin_without_changing_total_balance():
    sources=[producer('pv',values=[2.]),producer('chp','chp',[2.],electricity_resource_factor=.7)]
    a=request(sources,electrical_loads_kwh={'lighting':[3.]})
    b={**a,'electricity_priority':['chp','pv']}
    x,y=hub.calculate(a)['hourly'][0],hub.calculate(b)['hourly'][0]
    assert x['producers']['chp']['direct_electricity_by_service_kwh']['lighting']==1
    assert y['producers']['chp']['direct_electricity_by_service_kwh']['lighting']==2
    assert x['physical_grid_export_kwh']==y['physical_grid_export_kwh']==1
    assert x['producers']['chp']['export_resource_kwh']==pytest.approx(.7)


@pytest.mark.parametrize('kind',['pv','chp','other_electric_renewable'])
def test_every_electrical_producer_can_charge_own_battery_with_conversion_losses(kind):
    p=producer(kind,kind,[5.,0.],battery=battery(),electricity_resource_factor=.7 if kind=='chp' else 0.)
    r=hub.calculate(request([p],electrical_loads_kwh={'lighting':[1.,2.]}))
    h0,h1=[h['producers'][kind]for h in r['hourly']]
    assert h0['storage_end_kwh']==pytest.approx(4*.8*.95)
    assert h1['battery_discharge_output_kwh']==2
    assert h1['storage_end_kwh']==pytest.approx(4*.8*.95-2/(.9*.96))
    if kind=='chp':
        assert h0['storage_end_resource_kwh']==pytest.approx(4*.7)
        assert h1['battery_delivered_resource_kwh']>0


def test_dc_direct_heat_bypasses_inverter_but_ac_output_does_not():
    p=producer(values=[10.],electricity_boundary='DC_before_inverter',inverter_efficiency=.8,
               direct_electric_heat=True,direct_heat_tap='DC_before_inverter',direct_heat_sinks=['W1','W2','H'],
               direct_heat_power_kw=8.,heat_position='before_electricity')
    sinks=[dict(id=k,service=s,required_kwh=[q],source_basis=BASIS)for k,s,q in [('W1','dhw',2.),('W2','dhw',4.),('H','heating',5.)]]
    r=hub.calculate(request([p],heat_sinks=sinks))
    h=r['hourly'][0]['producers']['pv']
    assert h['heat_by_sink_kwh']=={'W1':2.,'W2':4.,'H':2.}
    assert h['direct_electricity_by_service_kwh']['lighting']==1
    assert h['export_kwh']==pytest.approx(.6)
    assert h['conversion_loss_kwh']==pytest.approx(.4)
    assert r['residual_heat_by_sink_kwh']['H']==[3.]


def test_heat_priorities_cover_multiple_tv_proportionally_before_space_heating():
    p=producer('solar','solar_thermal',[0.],available_heat_kwh=[3.],direct_heat_sinks=['W1','W2','H'])
    p2=producer('waste','waste_heat',[0.],available_heat_kwh=[3.],direct_heat_sinks=['W1','W2','H'])
    sinks=[dict(id=k,service=s,required_kwh=[q],source_basis=BASIS)for k,s,q in [('W1','dhw',1.),('W2','dhw',3.),('H','heating',5.)]]
    a=hub.calculate(request([p,p2],heat_sinks=sinks))
    h=a['hourly'][0]['producers']
    assert h['solar']['heat_by_sink_kwh']=={'W1':.75,'W2':2.25,'H':0.}
    assert h['waste']['heat_by_sink_kwh']=={'W1':.25,'W2':.75,'H':2.}
    assert a['residual_heat_by_sink_kwh']['H']==[3.]


def test_periodic_battery_is_energy_and_resource_balanced_without_free_opening_stock():
    b=battery(boundary='periodic',initial_kwh=None,initial_resource_factor=None,
              charge_efficiency=1.,discharge_efficiency=1.,ac_dc_efficiency=1.,dc_ac_efficiency=1.)
    r=hub.calculate(request([producer('CHP','chp',[0.,4.],battery=b,electricity_resource_factor=.8)],
                            electrical_loads_kwh={'lighting':[2.,2.]}))
    assert r['producers']['CHP']['initial_stock_kwh']==2
    assert r['producers']['CHP']['final_stock_kwh']==2
    assert r['grid_by_service_kwh']['lighting']==0
    assert r['hourly'][0]['producers']['CHP']['battery_delivered_resource_kwh']==pytest.approx(1.6)


@pytest.mark.parametrize('change',['duplicate_source','missing_priority','unknown_sink','clock'])
def test_invalid_ownership_cannot_silently_pass(change):
    raw=request()
    if change=='duplicate_source':raw['producers']*=2
    if change=='missing_priority':raw['electricity_priority']=[]
    if change=='unknown_sink':raw['producers'][0]['direct_heat_sinks']=['ghost']
    if change=='clock':raw['electrical_loads_kwh']['lighting']=[1.]
    with pytest.raises(ValueError):hub.calculate(raw)


def test_shared_stratified_store_uses_one_norm_budget_for_DHW_and_heating():
    from test_penb_stratified_store15316 import layout,heater
    s=layout([heater('pv',kw=2)])
    p=producer(values=[2.],direct_electric_heat=True,direct_heat_power_kw=2.,
        thermal_store_id='one tank',heat_position='before_electricity')
    sinks=[dict(id=k,service=u,source_basis=BASIS,required_kwh=[q])for k,u,q in [('H','heating',2.),('W','dhw',1.5)]]
    store=dict(id='one tank',layout=s.model_dump(mode='json'),source_basis=BASIS,sink_ids=['H','W'],
        ambient_c=[10.],stage='before_electricity',boundary='prescribed_initial_temperatures',initial_c=[30.,30.])
    r=hub.calculate(request([p],electrical_loads_kwh={'lighting':[0.]},heat_sinks=sinks,thermal_stores=[store]))
    h=r['hourly'][0];store=h['thermal_stores']['one tank']['calculation']
    assert store['dhw_output_kwh']==pytest.approx(1.5)
    assert store['heating_output_kwh']==pytest.approx(.5)
    assert h['producers']['pv']['heat_to_store_kwh']==pytest.approx(2.)
    assert h['physical_grid_export_kwh']==0
    assert abs(store['balance_residual_kwh'])<1e-10
    assert r['residual_heat_by_sink_kwh']['H']==pytest.approx([1.5])


def test_periodic_electric_and_thermal_stocks_close_together():
    from test_penb_stratified_store15316 import layout,heater
    h=heater('pv',kw=5);h['on_c']=h['off_c']=60
    s=layout([h]);p=producer(values=[5.,0.],direct_electric_heat=True,direct_heat_power_kw=5.,
        thermal_store_id='one tank',heat_position='after_electricity',
        battery=battery(boundary='periodic',initial_kwh=None,initial_resource_factor=None))
    sinks=[dict(id='W',service='dhw',source_basis=BASIS,required_kwh=[.5,.5])]
    store=dict(id='one tank',layout=s.model_dump(mode='json'),source_basis=BASIS,sink_ids=['W'],
        ambient_c=[20.,20.],stage='after_electricity',boundary='periodic_temperatures')
    # A finite battery fills before the water heater. The remaining production
    # still supplies the two real water draws and closes both physical stocks.
    r=hub.calculate(request([p],electrical_loads_kwh={'lighting':[.1,.1]},heat_sinks=sinks,thermal_stores=[store]))
    assert r['thermal_stores']['one tank']['initial_temperatures_c']==pytest.approx(r['thermal_stores']['one tank']['final_temperatures_c'],abs=1e-8)
    assert r['producers']['pv']['initial_stock_kwh']==pytest.approx(r['producers']['pv']['final_stock_kwh'],abs=1e-8)
    assert sum(r['residual_heat_by_sink_kwh']['W'])==pytest.approx(0.,abs=1e-8)


def test_shared_hot_store_keeps_humidity_heat_as_its_own_service():
    from test_penb_stratified_store15316 import layout,heater
    s=layout([heater('pv',kw=3)])
    p=producer(values=[3.],direct_electric_heat=True,direct_heat_power_kw=3.,thermal_store_id='one tank',heat_position='before_electricity')
    sinks=[dict(id=k,service=u,source_basis=BASIS,required_kwh=[q])for k,u,q in [('H','heating',1.),('M','humidity',2.)]]
    store=dict(id='one tank',layout=s.model_dump(mode='json'),source_basis=BASIS,sink_ids=['H','M'],
        ambient_c=[10.],stage='before_electricity',boundary='prescribed_initial_temperatures',initial_c=[30.,30.])
    out=hub.calculate(request([p],electrical_loads_kwh={'lighting':[0.]},heat_sinks=sinks,thermal_stores=[store]))
    assert out['thermal_stores']['one tank']['output_by_sink_kwh']==pytest.approx({'H':1.,'M':2.})
    assert out['residual_heat_by_sink_kwh']['M']==pytest.approx([0.])
